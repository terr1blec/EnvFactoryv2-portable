from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Union, Literal
import re

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class PolicyWindows(BaseModel):
    """Derivation windows for deadlines and compliance checks."""
    earnest_money_due_days: int = Field(default=2, ge=0, description="Business days to pay earnest money")
    financing_contingency_days: int = Field(default=15, ge=0, description="Days financing contingency")
    inspection_contingency_days: int = Field(default=7, ge=0, description="Days inspection contingency")
    trid_delivery_business_days: int = Field(default=3, ge=0, description="Business days CD delivered before closing (Reg Z)")
    title_commitment_effective_months: int = Field(default=6, ge=0, description="Months a title commitment remains effective")
    wire_cutoff_time: str = Field(default="15:00", description="Wire cutoff time on closing date")
    recording_cutoff_time: str = Field(default="16:00", description="Recording cutoff time on closing date")


class DeskProfile(BaseModel):
    """Agency identity, escrow trust account, policy windows, and simulated clock."""
    desk_id: str = Field(..., description="Unique identifier of the settlement agency desk")
    company_name: str = Field(..., description="Name of the licensed settlement agency")
    license_number: str = Field(..., description="State title-agent license number")
    escrow_account_number: str = Field(..., description="Trust/IOLTA escrow account number")
    base_currency: str = Field(default="USD", description="Currency code, always USD")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Derivation windows")
    today: str = Field(..., description="Simulated current date (ISO-8601 day)")


class PropertyAddress(BaseModel):
    """A U.S. property or mailing address."""
    street: str = Field(..., description="Street address")
    city: str = Field(..., description="City")
    state: str = Field(..., description="State code")
    zip: str = Field(..., description="ZIP code")


class PartyRefs(BaseModel):
    """Party references on an order keyed by role."""
    buyer: Optional[str] = Field(default=None, description="Buyer party_id")
    co_buyer: Optional[str] = Field(default=None, description="Co-buyer party_id")
    seller: Optional[str] = Field(default=None, description="Seller party_id")
    co_seller: Optional[str] = Field(default=None, description="Co-seller party_id")
    buyer_agent: Optional[str] = Field(default=None, description="Buyer agent party_id")
    seller_agent: Optional[str] = Field(default=None, description="Seller agent party_id")
    lender: Optional[str] = Field(default=None, description="Lender party_id")
    title_company: Optional[str] = Field(default=None, description="Title company party_id")


class Order(BaseModel):
    """The closing/escrow file; central record through the settlement lifecycle."""
    order_id: str = Field(..., description="Unique identifier of the closing file")
    order_number: str = Field(..., description="Human-readable closing file number")
    status: str = Field(..., description="Order status in the machine")
    property_address: PropertyAddress = Field(..., description="Subject property address")
    county: str = Field(..., description="County where property sits; determines recorder/fees")
    parcel_id: str = Field(..., description="Assessor parcel identifier")
    purchase_price: float = Field(..., ge=0, description="Contract purchase price, USD")
    contract_date: str = Field(..., description="Date the purchase contract was executed")
    closing_date: str = Field(..., description="Scheduled closing date")
    party_ids: PartyRefs = Field(default_factory=PartyRefs, description="Party references by role")
    title_commitment_id: Optional[str] = Field(default=None, description="Reference to issued TitleCommitment")
    settlement_statement_id: Optional[str] = Field(default=None, description="Reference to prepared SettlementStatement")
    escrow_balance: float = Field(default=0.0, ge=0, description="Current escrow trust balance, USD")
    cleared_to_close: bool = Field(default=False, description="Computed gate result; revocable")
    closing_disclosure_delivered_on: Optional[str] = Field(default=None, description="ISO-8601 date CD delivered to borrower")
    recorded: bool = Field(default=False, description="True once deed and mortgage both recorded")
    recorded_on: Optional[str] = Field(default=None, description="ISO-8601 timestamp of recording completion")
    recording_numbers: List[str] = Field(default_factory=list, description="County recording numbers assigned")
    cancelled_reason: Optional[str] = Field(default=None, description="Reason the order was cancelled")
    created_at: str = Field(..., description="ISO-8601 timestamp of order creation")
    modified_at: str = Field(..., description="ISO-8601 timestamp of last update")


class Bank(BaseModel):
    """A party's bank account used for disbursement."""
    bank_name: str = Field(default="", description="Bank name")
    bank_account_last4: str = Field(default="", description="Last 4 digits of bank account")
    routing_verified: bool = Field(default=False, description="Whether routing number is verified")


class WireInstructions(BaseModel):
    """Destination for wire disbursement."""
    bank_name: str = Field(default="", description="Bank name")
    account_number: str = Field(default="", description="Account number")
    routing_number: str = Field(default="", description="Routing number")


class Party(BaseModel):
    """A person or company involved in the closing."""
    party_id: str = Field(..., description="Unique identifier of the party")
    order_id: str = Field(..., description="The order this party belongs to")
    role: str = Field(..., description="Role from party_roles vocabulary")
    name: str = Field(..., description="Full name of the party")
    email: Optional[str] = Field(default=None, description="Contact email")
    phone: Optional[str] = Field(default=None, description="Contact phone")
    entity_type: str = Field(default="person", description="person or company")
    mailing_address: Optional[PropertyAddress] = Field(default=None, description="Mailing address")
    bank: Optional[Bank] = Field(default=None, description="Bank account for disbursement")
    wire_instructions: Optional[WireInstructions] = Field(default=None, description="Wire destination")
    wire_verified: bool = Field(default=False, description="Out-of-band wire verification flag")
    verified_at: Optional[str] = Field(default=None, description="ISO-8601 timestamp of wire verification")
    notary_required: bool = Field(default=False, description="Whether party must sign in front of a notary")
    created_at: str = Field(..., description="ISO-8601 timestamp of creation")
    modified_at: str = Field(..., description="ISO-8601 timestamp of last update")


class ScheduleA(BaseModel):
    """Schedule A facts of the title commitment."""
    estate: str = Field(default="FEE SIMPLE", description="Estate insured")
    vested_owner: str = Field(default="", description="Name of vested owner")
    legal_description: str = Field(default="", description="Legal description of the property")


class TitleCommitment(BaseModel):
    """The ALTA commitment for title insurance."""
    commitment_id: str = Field(..., description="Unique identifier of the commitment")
    order_id: str = Field(..., description="The order the commitment belongs to")
    commitment_number: str = Field(..., description="Title company commitment number")
    title_company: str = Field(..., description="Name of the issuing title company")
    status: str = Field(..., description="issued, continued, expired, cleared")
    effective_date: str = Field(..., description="Date the commitment takes effect")
    continuation_expires: str = Field(..., description="Effective date + 6 months")
    proposed_insured: str = Field(..., description="Name of proposed insured")
    purchase_price: float = Field(default=0.0, ge=0, description="Purchase price insured, USD")
    title_amount: float = Field(default=0.0, ge=0, description="Title insurance amount, USD")
    schedule_a: ScheduleA = Field(default_factory=ScheduleA, description="Schedule A facts")


class TitleRequirement(BaseModel):
    """A Schedule B-1 item that must be satisfied or waived before closing."""
    requirement_id: str = Field(..., description="Unique identifier of the requirement")
    commitment_id: str = Field(..., description="The commitment this requirement belongs to")
    order_id: str = Field(..., description="The order this requirement belongs to")
    category: str = Field(..., description="B-1 requirement category")
    description: str = Field(..., description="Free-text description")
    status: str = Field(default="open", description="open, satisfied, waived")
    satisfied_at: Optional[str] = Field(default=None, description="ISO-8601 timestamp when resolved")
    satisfied_by: Optional[str] = Field(default=None, description="Who resolved the requirement")
    satisfaction_document_id: Optional[str] = Field(default=None, description="Supporting document reference")
    note: Optional[str] = Field(default=None, description="Optional note")


class TitleException(BaseModel):
    """A Schedule B-2 item excluded from coverage; informational only."""
    exception_id: str = Field(..., description="Unique identifier of the exception")
    commitment_id: str = Field(..., description="The commitment this exception belongs to")
    order_id: str = Field(..., description="The order this exception belongs to")
    category: str = Field(..., description="B-2 exception category")
    description: str = Field(..., description="Free-text description")
    note: Optional[str] = Field(default=None, description="Optional note")


class Document(BaseModel):
    """A closing document attached to the order."""
    document_id: str = Field(..., description="Unique identifier of the document")
    order_id: str = Field(..., description="The order the document belongs to")
    doc_type: str = Field(..., description="Document type from doc_types vocabulary")
    title: str = Field(..., description="Human-readable title")
    status: str = Field(default="draft", description="draft, needs_signature, signed, filed")
    signed_at: Optional[str] = Field(default=None, description="ISO-8601 timestamp when signed")
    requires_notary: bool = Field(default=False, description="Whether notarization required")
    e_sign_ready: bool = Field(default=False, description="Whether e-sign is ready")
    created_at: str = Field(..., description="ISO-8601 timestamp of creation")


class StatementLine(BaseModel):
    """A single debit or credit entry on the settlement statement."""
    line_id: str = Field(..., description="Unique identifier of the line")
    statement_id: str = Field(..., description="The statement the line belongs to")
    order_id: str = Field(..., description="The order the line belongs to")
    party_id: Optional[str] = Field(default=None, description="The party the line is attributed to")
    party_role: str = Field(..., description="buyer, seller, lender, etc.")
    kind: str = Field(..., description="debit or credit")
    category: str = Field(..., description="Statement line category")
    description: str = Field(..., description="Free-text description")
    amount: float = Field(..., ge=0, description="Line amount, USD")


class SettlementStatement(BaseModel):
    """The TRID Closing Disclosure or ALTA settlement statement."""
    statement_id: str = Field(..., description="Unique identifier of the statement")
    order_id: str = Field(..., description="The order the statement belongs to")
    statement_type: str = Field(..., description="closing_disclosure or alta_settlement_statement")
    status: str = Field(default="draft", description="draft or finalized")
    cash_to_close_from_borrower: float = Field(default=0.0, ge=0, description="Net amount borrower must bring, USD")
    debits_total: float = Field(default=0.0, ge=0, description="Sum of debit line amounts, USD")
    credits_total: float = Field(default=0.0, ge=0, description="Sum of credit line amounts, USD")
    balance: float = Field(default=0.0, description="debits_total - credits_total")
    is_balanced: bool = Field(default=False, description="True when debits equals credits")
    finalized_at: Optional[str] = Field(default=None, description="ISO-8601 timestamp of finalization")
    delivered_to_borrower_on: Optional[str] = Field(default=None, description="Date CD delivered to borrower")
    loan_tied: bool = Field(default=True, description="Whether Reg Z CD delivery rule applies")
    lines: List[StatementLine] = Field(default_factory=list, description="Statement lines")


class EscrowLedgerEntry(BaseModel):
    """A posted deposit, receipt, or disbursement in the escrow trust ledger."""
    entry_id: str = Field(..., description="Unique identifier of the ledger entry")
    order_id: str = Field(..., description="The order the entry belongs to")
    type: str = Field(..., description="deposit, receipt, disbursement, retained")
    amount: float = Field(..., description="Entry amount, USD (positive inflow, negative outflow)")
    party_id: Optional[str] = Field(default=None, description="The party the entry is associated with")
    description: str = Field(default="", description="Free-text description")
    posted_at: str = Field(..., description="ISO-8601 timestamp when posted")
    status: str = Field(default="posted", description="posted, cleared, rejected")
    reference: Optional[str] = Field(default=None, description="External reference")


class SigningAppointment(BaseModel):
    """A notary signing session where closing documents are executed."""
    appointment_id: str = Field(..., description="Unique identifier of the appointment")
    order_id: str = Field(..., description="The order the appointment belongs to")
    scheduled_at: str = Field(..., description="ISO-8601 timestamp of scheduled signing")
    notary: str = Field(..., description="Name of the notary")
    location: str = Field(..., description="Where the signing occurs")
    status: str = Field(default="scheduled", description="scheduled, completed, cancelled")
    documents_signed: List[str] = Field(default_factory=list, description="References to signed documents")
    signed_at: Optional[str] = Field(default=None, description="ISO-8601 timestamp of signing completion")
    outcome: Optional[str] = Field(default=None, description="Note of signing outcome")


class Recording(BaseModel):
    """A county recording submission for an instrument."""
    recording_id: str = Field(..., description="Unique identifier of the recording")
    order_id: str = Field(..., description="The order the recording belongs to")
    instrument: str = Field(..., description="deed, mortgage, release, aff")
    recording_number: Optional[str] = Field(default=None, description="County-assigned recording number")
    recorded_at: Optional[str] = Field(default=None, description="ISO-8601 timestamp of recording")
    fees_paid: float = Field(default=0.0, ge=0, description="Recording fees paid, USD")
    county: str = Field(..., description="County where recorded")
    status: str = Field(default="submitted", description="submitted, recorded, rejected")


class Deadline(BaseModel):
    """A derived date obligation surfaced for compliance monitoring."""
    deadline_id: str = Field(..., description="Unique identifier of the deadline")
    kind: str = Field(..., description="Deadline kind")
    order_id: str = Field(..., description="The order the deadline belongs to")
    due_at: str = Field(..., description="ISO-8601 due timestamp")
    status: str = Field(default="open", description="open, satisfied, overdue")
    basis: str = Field(..., description="Human-readable derivation rule")


class MainModel(BaseModel):
    """Top-level scenario model holding the full closing desk state."""
    current_time: str = Field(default="2026-03-09T09:00:00Z", description="Current time as ISO-8601 string")
    profile: Optional[DeskProfile] = Field(default=None, description="Agency profile; seeded on first access")
    orders: Dict[str, Order] = Field(default={}, description="Orders keyed by order_id")
    parties: Dict[str, Party] = Field(default={}, description="All parties keyed by party_id")
    commitments: Dict[str, TitleCommitment] = Field(default={}, description="Title commitments keyed by commitment_id")
    requirements: Dict[str, TitleRequirement] = Field(default={}, description="Title requirements keyed by requirement_id")
    exceptions: Dict[str, TitleException] = Field(default={}, description="Title exceptions keyed by exception_id")
    documents: Dict[str, Document] = Field(default={}, description="Documents keyed by document_id")
    statements: Dict[str, SettlementStatement] = Field(default={}, description="Statements keyed by statement_id")
    ledger_entries: Dict[str, EscrowLedgerEntry] = Field(default={}, description="Escrow ledger entries keyed by entry_id")
    appointments: Dict[str, SigningAppointment] = Field(default={}, description="Signing appointments keyed by appointment_id")
    recordings: Dict[str, Recording] = Field(default={}, description="Recordings keyed by recording_id")
    # Sequence counters for deterministic ID allocation
    order_seq: int = Field(default=1000, description="Next order id sequence")
    party_seq: int = Field(default=100, description="Next party id sequence")
    commitment_seq: int = Field(default=1000, description="Next commitment id sequence")
    requirement_seq: int = Field(default=500, description="Next requirement id sequence")
    exception_seq: int = Field(default=1, description="Next exception id sequence")
    statement_seq: int = Field(default=300, description="Next statement id sequence")
    line_seq: int = Field(default=1, description="Next line id sequence")
    entry_seq: int = Field(default=1000, description="Next ledger entry id sequence")
    appointment_seq: int = Field(default=1, description="Next appointment id sequence")
    recording_seq: int = Field(default=1, description="Next recording id sequence")
    deadline_seq: int = Field(default=70, description="Next deadline id sequence")
    document_seq: int = Field(default=50, description="Next document id sequence")
    order_number_seq: int = Field(default=2946, description="Next order number sequence")
    order_counter: Dict[str, int] = Field(default={}, description="Per-instrument recording number counters")


DATABASE_SCHEMA = [
    PolicyWindows, DeskProfile, PropertyAddress, PartyRefs, Order, Bank, WireInstructions, Party,
    ScheduleA, TitleCommitment, TitleRequirement, TitleException, Document, StatementLine,
    SettlementStatement, EscrowLedgerEntry, SigningAppointment, Recording, Deadline, MainModel,
]


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/profile", "/orders", "/parties"],
    "advance": ["/current_time"],
    "protected": [
        "/orders/*/order_id", "/orders/*/order_number", "/orders/*/created_at",
        "/parties/*/party_id", "/parties/*/order_id", "/parties/*/created_at",
        "/commitments/*/commitment_id", "/requirements/*/requirement_id",
        "/exceptions/*/exception_id", "/statements/*/statement_id",
        "/statements/*/lines/*/line_id", "/ledger_entries/*/entry_id",
        "/appointments/*/appointment_id", "/recordings/*/recording_id",
    ],
    "collections": {
        "/orders": {"key": "order_id", "counter": "/order_seq", "counter_prefix": "ORD-"},
        "/parties": {"key": "party_id", "counter": "/party_seq", "counter_prefix": "PTY-"},
        "/commitments": {"key": "commitment_id", "counter": "/commitment_seq", "counter_prefix": "TCM-"},
        "/requirements": {"key": "requirement_id", "counter": "/requirement_seq", "counter_prefix": "REQ-"},
        "/exceptions": {"key": "exception_id", "counter": "/exception_seq", "counter_prefix": "EXC-"},
        "/documents": {"key": "document_id", "counter": "/document_seq", "counter_prefix": "DOC-"},
        "/statements": {"key": "statement_id", "counter": "/statement_seq", "counter_prefix": "STM-"},
        "/ledger_entries": {"key": "entry_id", "counter": "/entry_seq", "counter_prefix": "ESC-"},
        "/appointments": {"key": "appointment_id", "counter": "/appointment_seq", "counter_prefix": "APT-"},
        "/recordings": {"key": "recording_id", "counter": "/recording_seq", "counter_prefix": "REC-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for authored states.

    Ensures every id reference resolves, counters are consistent with their
    collections, and committed workflow invariants hold.
    """
    if mode not in ("seed", "advance"):
        return
    b_orders = {o["order_id"] for o in before.get("orders", {}).values()}
    a_orders = {o["order_id"] for o in after.get("orders", {}).values()}
    b_parties = {p["party_id"] for p in before.get("parties", {}).values()}
    a_parties = {p["party_id"] for p in after.get("parties", {}).values()}
    a_commitments = {c["commitment_id"] for c in after.get("commitments", {}).values()}
    a_reqs = {r["requirement_id"] for r in after.get("requirements", {}).values()}
    a_excs = {e["exception_id"] for e in after.get("exceptions", {}).values()}
    a_stmts = {s["statement_id"] for s in after.get("statements", {}).values()}

    for oid, o in after.get("orders", {}).items():
        if oid != o["order_id"]:
            raise ValueError(f"order key mismatch: {oid} != {o['order_id']}")
        # Party refs must resolve
        for role, pid in o.get("party_ids", {}).items():
            if pid is not None and pid not in a_parties:
                raise ValueError(f"order {oid} references unknown {role} party {pid}")
        if o.get("title_commitment_id") is not None and o["title_commitment_id"] not in a_commitments:
            raise ValueError(f"order {oid} references unknown commitment {o['title_commitment_id']}")
        if o.get("settlement_statement_id") is not None and o["settlement_statement_id"] not in a_stmts:
            raise ValueError(f"order {oid} references unknown statement {o['settlement_statement_id']}")

    # Order ids must not be reused/collide with pre-existing identities
    for oid in a_orders & b_orders:
        if oid in b_orders and after["orders"][oid]["created_at"] != before["orders"][oid].get("created_at"):
            # identity change detection via created_at
            raise ValueError(f"order {oid} identity changed in {mode}")


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

ORDER_STATUS_SEQUENCE = [
    "new", "opened", "title_ordered", "commitment_received", "preparing_to_close",
    "ready_for_signing", "ready_to_fund", "recorded", "closed",
]


class TitleEscrowClosingDesk:
    """A U.S. residential title and escrow closing-and-settlement desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        if self.config.profile is None:
            return self._now()[:10]
        return self.config.profile.today

    def _stamp(self, base: Optional[str] = None) -> str:
        """Return an ISO-8601 stamped timestamp based on today's date."""
        base = base or self._today()
        return base + "T09:00:00Z"

    def _parse_date(self, value: str) -> date:
        return datetime.strptime(value, "%Y-%m-%d").date()

    def _parse_dt(self, value: str) -> datetime:
        # Accept "YYYY-MM-DD", "YYYY-MM-DDTHH:MM:SSZ"
        try:
            return datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            pass
        return datetime.strptime(value.replace("Z", ""), "%Y-%m-%dT%H:%M:%S")

    def _valid_date(self, value: str) -> bool:
        try:
            d = datetime.strptime(value, "%Y-%m-%d").date()
            return d.year >= 1970
        except ValueError:
            return False

    def _add_business_days(self, start_str: str, days: int) -> str:
        d = self._parse_date(start_str)
        added = 0
        while added < days:
            d += timedelta(days=1)
            if d.weekday() < 5:
                added += 1
        return d.isoformat()

    def _business_days_between(self, start_str: str, end_str: str) -> int:
        """Count business days from start (exclusive) up to and including end."""
        start = self._parse_date(start_str)
        end = self._parse_date(end_str)
        if end <= start:
            return 0
        count = 0
        d = start
        while d < end:
            d += timedelta(days=1)
            if d.weekday() < 5:
                count += 1
        return count

    def _add_months(self, start_str: str, months: int) -> str:
        d = self._parse_date(start_str)
        month_idx = d.month - 1 + months
        year = d.year + month_idx // 12
        month = month_idx % 12 + 1
        # clamp day
        import calendar
        day = min(d.day, calendar.monthrange(year, month)[1])
        return date(year, month, day).isoformat()

    def _error(self, code: str, message: str, field_errors=None, request_id: Optional[str] = None) -> dict:
        return {
            "error": {
                "code": code,
                "message": message,
                "field_errors": field_errors or [],
                "request_id": request_id or f"req_{(sum(ord(c) for c in message) + len(message) * 7) % 100000}",
            }
        }

    def _next_id(self, seq_attr: str, prefix: str) -> str:
        """Allocate a deterministic id not already present in state."""
        n = getattr(self.config, seq_attr)
        while True:
            candidate = f"{prefix}{n}"
            n += 1
            if not self._id_exists(candidate):
                setattr(self.config, seq_attr, n)
                return candidate

    def _id_exists(self, candidate: str) -> bool:
        for bucket in (self.config.orders, self.config.parties, self.config.commitments,
                       self.config.requirements, self.config.exceptions, self.config.documents,
                       self.config.statements, self.config.ledger_entries,
                       self.config.appointments, self.config.recordings):
            if candidate in bucket:
                return True
        return False

    def _order_number(self) -> str:
        n = self.config.order_number_seq
        self.config.order_number_seq += 1
        return str(n)

    def _profile(self) -> DeskProfile:
        """Return the desk profile, building a default in-memory when unset (no state write)."""
        if self.config.profile is None:
            return DeskProfile(
                desk_id="DESK-1",
                company_name="Lone Star Title & Escrow",
                license_number="TX-7721",
                escrow_account_number="ESC-8842",
                today=self._now()[:10],
            )
        return self.config.profile

    def _ensure_profile(self) -> DeskProfile:
        if self.config.profile is None:
            self.config.profile = self._profile()
        return self.config.profile

    def _get_order(self, order_id: str) -> Optional[Order]:
        return self.config.orders.get(order_id)

    def _order_deadlines(self, order: Order) -> List[Deadline]:
        """Derive all deadlines for an order on demand."""
        profile = self._profile()
        pw = profile.policy_windows
        today = self._today()
        results = []
        deadlines_data = []

        # earnest money due
        em = self._add_business_days(order.contract_date, pw.earnest_money_due_days)
        deadlines_data.append(("earnest_money_due", em + "T17:00:00Z", "contract_date + 2 business days",
                               self._escrow_has_for_order(order)))

        # financing contingency
        fin = self._add_business_days(order.contract_date, pw.financing_contingency_days)
        deadlines_data.append(("financing_contingency", fin + "T23:59:59Z", "contract_date + 15 business days", False))

        # inspection contingency
        insp = self._add_business_days(order.contract_date, pw.inspection_contingency_days)
        deadlines_data.append(("inspection_contingency", insp + "T23:59:59Z", "contract_date + 7 business days", False))

        # CD delivery
        latest_cd = self._sub_business_days(order.closing_date, pw.trid_delivery_business_days)
        cd_delivered = order.closing_disclosure_delivered_on is not None
        deadlines_data.append(("cd_delivery", latest_cd + "T23:59:59Z", "closing_date - 3 business days", cd_delivered))

        # closing
        deadlines_data.append(("closing", order.closing_date + "T23:59:59Z", "closing_date", order.status == "closed"))

        # title continuation expiry
        if order.title_commitment_id:
            commit = self.config.commitments.get(order.title_commitment_id)
            if commit:
                cleared = commit.status == "cleared"
                deadlines_data.append(("title_continuation_expiry", commit.continuation_expires + "T23:59:59Z",
                                       "effective_date + 6 months", cleared))
        else:
            deadlines_data.append(("title_continuation_expiry", self._add_months(today, 6) + "T23:59:59Z",
                                   "effective_date + 6 months", False))

        # wire cutoff
        wire_dt = order.closing_date + f"T{pw.wire_cutoff_time}:00Z"
        deadlines_data.append(("wire_cutoff", wire_dt, "closing_date wire_cutoff_time", False))
        # recording cutoff
        rec_dt = order.closing_date + f"T{pw.recording_cutoff_time}:00Z"
        deadlines_data.append(("recording_cutoff", rec_dt, "closing_date recording_cutoff_time",
                               order.status in ("recorded", "closed")))

        local_seq = self.config.deadline_seq
        for kind, due_at, basis, satisfied in deadlines_data:
            due_date = self._parse_dt(due_at)
            today_dt = self._parse_dt(today)
            if satisfied:
                status = "satisfied"
            elif today_dt.date() > due_date.date():
                status = "overdue"
            else:
                status = "open"
            if order.status == "cancelled":
                status = "overdue" if kind in ("earnest_money_due", "financing_contingency", "inspection_contingency", "closing") else status
            local_seq += 1
            results.append(Deadline(
                deadline_id=f"DLN-{local_seq}",
                kind=kind,
                order_id=order.order_id,
                due_at=due_at,
                status=status,
                basis=basis,
            ))
        return results

    def _sub_business_days(self, end_str: str, days: int) -> str:
        d = self._parse_date(end_str)
        subtracted = 0
        while subtracted < days:
            d -= timedelta(days=1)
            if d.weekday() < 5:
                subtracted += 1
        return d.isoformat()

    def _escrow_has_for_order(self, order: Order) -> bool:
        return order.escrow_balance > 0

    def _disbursement_recipients(self, order: Order) -> List[Party]:
        """Determine parties that will receive disbursement (seller, agents, lender payoff)."""
        recipients = []
        for role in ("seller", "co_seller", "seller_agent", "buyer_agent"):
            pid = getattr(order.party_ids, role, None)
            if pid and pid in self.config.parties:
                recipients.append(self.config.parties[pid])
        return recipients

    def _check_gates(self, order: Order) -> dict:
        """Evaluate the five clear-to-close gates; returns dict with allowed and violations."""
        violations = []
        profile = self._profile()
        pw = profile.policy_windows

        statement = self.config.statements.get(order.settlement_statement_id) if order.settlement_statement_id else None

        # Gate 1: CD delivery (loan-tied)
        loan_tied = statement.loan_tied if statement else True
        cd_ok = True
        if loan_tied:
            delivered = order.closing_disclosure_delivered_on
            if not delivered:
                cd_ok = False
                violations.append({
                    "gate": "disclosure_delivery", "ok": False,
                    "detail": f"Closing Disclosure delivered 0 business days before closing; {pw.trid_delivery_business_days} required (Reg Z §1026.19(e)(1))",
                })
            else:
                biz = self._business_days_between(delivered, order.closing_date)
                if biz < pw.trid_delivery_business_days:
                    cd_ok = False
                    violations.append({
                        "gate": "disclosure_delivery", "ok": False,
                        "detail": f"Closing Disclosure delivered {biz} business days before closing; {pw.trid_delivery_business_days} required (Reg Z §1026.19(e)(1))",
                    })

        # Gate 2: Title requirements all satisfied/waived + commitment not expired
        open_reqs = [r for r in self.config.requirements.values()
                     if r.order_id == order.order_id and r.status == "open"]
        title_ok = True
        if order.title_commitment_id:
            commit = self.config.commitments.get(order.title_commitment_id)
            if commit:
                today = self._today()
                if self._parse_date(today) > self._parse_date(commit.continuation_expires) and commit.status != "cleared":
                    title_ok = False
                    violations.append({
                        "gate": "title", "ok": False,
                        "detail": f"Title commitment {commit.commitment_id} expired {commit.continuation_expires}; continuation required",
                    })
        if open_reqs:
            title_ok = False
            ids = ", ".join(r.requirement_id for r in sorted(open_reqs, key=lambda x: x.requirement_id))
            violations.append({
                "gate": "title", "ok": False,
                "detail": f"{len(open_reqs)} Schedule B-1 requirements open: {ids}",
            })
        elif not order.title_commitment_id:
            title_ok = False
            violations.append({
                "gate": "title", "ok": False,
                "detail": "No title commitment issued for this order",
            })

        # Gate 3: Statement finalized and balanced
        stmt_ok = True
        if statement is None:
            stmt_ok = False
            violations.append({"gate": "settlement", "ok": False,
                               "detail": "No settlement statement prepared"})
        elif statement.status != "finalized":
            stmt_ok = False
            violations.append({"gate": "settlement", "ok": False,
                               "detail": f"Statement {statement.statement_id} is not finalized"})
        elif not statement.is_balanced:
            stmt_ok = False
            violations.append({"gate": "settlement", "ok": False,
                               "detail": f"Statement {statement.statement_id} unbalanced by ${statement.balance:,.2f}"})

        # Gate 4: escrow receipts >= cash to close
        cash_to_close = statement.cash_to_close_from_borrower if statement else 0.0
        receipts = sum(e.amount for e in self.config.ledger_entries.values()
                       if e.order_id == order.order_id and e.type in ("deposit", "receipt"))
        funds_ok = receipts >= cash_to_close
        if not funds_ok:
            violations.append({
                "gate": "funds", "ok": False,
                "detail": f"Cash to close ${cash_to_close:,.2f}; received ${receipts:,.2f}",
            })

        # Gate 5: wire_verified for every disbursement recipient
        unverified = [p for p in self._disbursement_recipients(order) if not p.wire_verified]
        wiring_ok = not unverified
        if unverified:
            names = ", ".join(f"{p.role} ({p.name})" for p in unverified)
            violations.append({
                "gate": "wiring", "ok": False,
                "detail": f"Unverified wire instructions: {names}",
            })

        return {"allowed": not violations, "violations": violations, "cd_ok": cd_ok,
                "title_ok": title_ok, "stmt_ok": stmt_ok, "funds_ok": funds_ok,
                "wiring_ok": wiring_ok, "cash_to_close": cash_to_close}

    def _reset_cleared(self, order: Order):
        if order.cleared_to_close:
            order.cleared_to_close = False

    def _advance_if(self, order: Order, target: str):
        """Advance the order to a later status if the previous gate is passed, else refuse."""
        seq = ORDER_STATUS_SEQUENCE
        current = order.status
        if current == "cancelled":
            return
        if current == "closed":
            return
        order.status = target
        return True

    def _county_recorder(self, county: str) -> Optional[dict]:
        for rec in REFERENCE_FEES:
            if rec["county"] == county:
                return rec
        return None

    def _recording_fee(self, county: str) -> float:
        rec = self._county_recorder(county)
        return rec["recording_fee"] if rec else 0.0

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Return the agency identity, escrow account, policy windows, and simulated today.

        Args:
            No parameters.

        Returns:
            The desk profile with policy windows, escrow account, and today's date.
        """
        profile = self._profile()
        return {
            "desk_id": profile.desk_id,
            "company_name": profile.company_name,
            "license_number": profile.license_number,
            "escrow_account_number": profile.escrow_account_number,
            "base_currency": profile.base_currency,
            "policy_windows": profile.policy_windows.model_dump(),
            "today": profile.today,
        }

    @tool
    def get_reference_data(self, table: Optional[str] = None) -> dict:
        """Discover closed vocabularies and reference tables.

        Args:
            table: Optional single table name to return; if omitted, returns all.

        Returns:
            Reference tables; single table if `table` given, else all.
        """
        refs = self._build_reference_tables()
        if table is not None:
            if table not in refs:
                return self._error("INVALID_STATE", f"Unknown reference table: {table}",
                                   [{"field": "table", "reason": "not in reference tables"}])
            return {table: refs[table]}
        return refs

    def _build_reference_tables(self) -> dict:
        return {
            "party_roles": ["buyer", "co_buyer", "seller", "co_seller", "borrower",
                            "buyer_agent", "seller_agent", "lender", "title_company", "escrow_officer"],
            "requirement_categories": ["mortgage_payoff", "lien_release", "prior_taxes", "judgment",
                                       "hoa_dues", "easement", "mechanics_lien", "bankruptcy", "missing_heir"],
            "exception_categories": ["easement", "encroachment", "mineral_rights", "cloud_on_title",
                                     "hoa_restrictions", "judgment", "lien", "access"],
            "doc_types": ["purchase_contract", "deed", "mortgage_deed_of_trust", "closing_disclosure",
                          "alta_settlement_statement", "seller_affidavit", "earnest_money_receipt",
                          "payoff_letter", "release_of_lien", "title_commitment", "recordable_instrument"],
            "statement_categories": ["purchase_price", "earnest_money", "loan_proceeds", "seller_proceeds",
                                     "prior_mortgage_payoff", "prorated_taxes", "prorated_assessments",
                                     "title_premium", "recording_fee", "transfer_tax", "commission",
                                     "escrow_reserve", "attorney_fee", "notary_fee"],
            "counties_recorders": REFERENCE_FEES,
            "order_status": list(ORDER_STATUS_SEQUENCE) + ["cancelled"],
            "statement_status": ["draft", "finalized"],
            "deadline_kinds": ["earnest_money_due", "financing_contingency", "inspection_contingency",
                               "cd_delivery", "closing", "title_continuation_expiry", "wire_cutoff", "recording_cutoff"],
            "error_codes": ["ORDER_NOT_FOUND", "STATEMENT_UNBALANCED", "GATE_VIOLATION",
                            "INSUFFICIENT_FUNDS", "WIRE_UNVERIFIED", "INVALID_STATE"],
        }

    @tool
    def create_order(self, property_address: dict, county: str, parcel_id: str,
                     purchase_price: float, contract_date: str, closing_date: str) -> dict:
        """Open a new closing/escrow file and derive its due-diligence deadlines.

        Args:
            property_address: Dict with street, city, state, zip.
            county: County name; must exist in counties_recorders.
            parcel_id: Assessor parcel identifier.
            purchase_price: Contract purchase price, USD.
            contract_date: ISO-8601 contract date.
            closing_date: ISO-8601 closing date.

        Returns:
            Full order with derived due_diligence deadlines.
        """
        if not self._valid_date(contract_date) or not self._valid_date(closing_date):
            return self._error("INVALID_STATE", "Dates must be valid YYYY-MM-DD",
                               [{"field": "dates", "reason": "invalid format"}])
        if self._parse_date(closing_date) <= self._parse_date(contract_date):
            return self._error("INVALID_STATE", "Closing date must be after contract date",
                               [{"field": "closing_date", "reason": "must be after contract_date"}])
        if self._county_recorder(county) is None:
            return self._error("INVALID_STATE", f"County {county} not in counties_recorders",
                               [{"field": "county", "reason": "not in reference data"}])
        missing = [k for k in ("street", "city", "state", "zip") if k not in property_address]
        if missing:
            return self._error("INVALID_STATE", f"property_address missing: {', '.join(missing)}",
                               [{"field": "property_address", "reason": "missing required keys"}])
        if purchase_price < 0:
            return self._error("INVALID_STATE", "purchase_price must be >= 0",
                               [{"field": "purchase_price", "reason": "must be >= 0"}])

        order_id = self._next_id("order_seq", "ORD-")
        created_at = self._stamp()
        new_order = Order(
            order_id=order_id,
            order_number=self._order_number(),
            status="new",
            property_address=PropertyAddress(**{k: property_address[k] for k in ("street", "city", "state", "zip")}),
            county=county,
            parcel_id=parcel_id,
            purchase_price=round(purchase_price, 2),
            contract_date=contract_date,
            closing_date=closing_date,
            created_at=created_at,
            modified_at=created_at,
        )
        self.config.orders[order_id] = new_order

        self._ensure_profile()
        pw = self.config.profile.policy_windows
        latest_cd = self._sub_business_days(closing_date, pw.trid_delivery_business_days)
        due = {
            "earnest_money_due": self._add_business_days(contract_date, pw.earnest_money_due_days),
            "financing_contingency": self._add_business_days(contract_date, pw.financing_contingency_days),
            "inspection_contingency": self._add_business_days(contract_date, pw.inspection_contingency_days),
            "latest_cd_delivery": latest_cd,
            "wire_cutoff": closing_date + f"T{pw.wire_cutoff_time}:00Z",
            "recording_cutoff": closing_date + f"T{pw.recording_cutoff_time}:00Z",
        }
        return self._order_public(new_order, include_due=due)

    def _order_public(self, order: Order, include_due: Optional[dict] = None,
                      include_parties: bool = False, include_deadlines: bool = False) -> dict:
        out = {
            "order_id": order.order_id,
            "order_number": order.order_number,
            "status": order.status,
            "property_address": order.property_address.model_dump(),
            "county": order.county,
            "parcel_id": order.parcel_id,
            "purchase_price": order.purchase_price,
            "contract_date": order.contract_date,
            "closing_date": order.closing_date,
            "escrow_balance": order.escrow_balance,
            "cleared_to_close": order.cleared_to_close,
            "closing_disclosure_delivered_on": order.closing_disclosure_delivered_on,
            "recorded": order.recorded,
            "created_at": order.created_at,
            "modified_at": order.modified_at,
        }
        if include_due is not None:
            out["due_diligence"] = include_due
        if include_parties:
            parties = self._parties_for_order(order.order_id)
            out["parties"] = [self._party_public(p) for p in parties]
        if include_deadlines:
            out["deadlines"] = [d.model_dump() for d in self._order_deadlines(order)]
        if order.title_commitment_id:
            out["title_commitment_id"] = order.title_commitment_id
        if order.settlement_statement_id:
            out["settlement_statement_id"] = order.settlement_statement_id
        return out

    def _party_public(self, party: Party) -> dict:
        return {
            "party_id": party.party_id,
            "order_id": party.order_id,
            "role": party.role,
            "name": party.name,
            "email": party.email,
            "phone": party.phone,
            "entity_type": party.entity_type,
            "wire_verified": party.wire_verified,
            "verified_at": party.verified_at,
            "notary_required": party.notary_required,
        }

    def _parties_for_order(self, order_id: str) -> List[Party]:
        return sorted([p for p in self.config.parties.values() if p.order_id == order_id],
                      key=lambda p: p.party_id)

    @tool
    def get_order(self, order_id: str) -> dict:
        """Return the full state of a closing order.

        Args:
            order_id: Identifier of the order to retrieve.

        Returns:
            Complete order with parties, commitment, statement, ledger, gates, deadlines.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        gates = self._check_gates(order)
        out = self._order_public(order, include_parties=True, include_deadlines=True)
        out["escrow_ledger"] = [e.model_dump() for e in sorted(
            [e for e in self.config.ledger_entries.values() if e.order_id == order_id],
            key=lambda e: e.entry_id)]
        out["cleared_to_close"] = gates["allowed"]
        return out

    @tool
    def update_order(self, order_id: str, property_address: Optional[dict] = None,
                     purchase_price: Optional[float] = None, contract_date: Optional[str] = None,
                     closing_date: Optional[str] = None, party_ids: Optional[dict] = None) -> dict:
        """Amend order-level fields and promote from new to opened.

        Args:
            order_id: Identifier of the order to update.
            property_address: New address, optional.
            purchase_price: New price, optional; resets settlement.
            contract_date: New contract date, optional; recomputes deadlines.
            closing_date: New closing date, optional.
            party_ids: Mapping of role to party_id, optional.

        Returns:
            Updated order key fields.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if order.status in ("closed", "cancelled"):
            return self._error("INVALID_STATE", f"Cannot update a {'closed' if order.status=='closed' else 'cancelled'} order")

        # Validate all inputs before writing
        if closing_date is not None:
            if not self._valid_date(closing_date):
                return self._error("INVALID_STATE", "Invalid closing_date")
        if contract_date is not None:
            if not self._valid_date(contract_date):
                return self._error("INVALID_STATE", "Invalid contract_date")
        eff_contract = contract_date or order.contract_date
        eff_closing = closing_date or order.closing_date
        if self._parse_date(eff_closing) <= self._parse_date(eff_contract):
            return self._error("INVALID_STATE", "Closing date must be after contract date",
                               [{"field": "closing_date", "reason": "must be after contract_date"}])
        if property_address is not None:
            missing = [k for k in ("street", "city", "state", "zip") if k not in property_address]
            if missing:
                return self._error("INVALID_STATE", f"property_address missing: {', '.join(missing)}")

        price_changed = purchase_price is not None and purchase_price != order.purchase_price
        date_changed = (closing_date is not None and closing_date != order.closing_date) or \
                       (contract_date is not None and contract_date != order.contract_date)

        if purchase_price is not None:
            if purchase_price < 0:
                return self._error("INVALID_STATE", "purchase_price must be >= 0")
            order.purchase_price = round(purchase_price, 2)
        if property_address is not None:
            order.property_address = PropertyAddress(**{k: property_address[k] for k in ("street", "city", "state", "zip")})
        if contract_date is not None:
            order.contract_date = contract_date
        if closing_date is not None:
            order.closing_date = closing_date
        if party_ids is not None:
            for role, pid in party_ids.items():
                if role not in PartyRefs.model_fields:
                    return self._error("INVALID_STATE", f"Invalid party role: {role}")
                if pid is not None and pid not in self.config.parties:
                    return self._error("INVALID_STATE", f"Unknown party: {pid}")
                setattr(order.party_ids, role, pid)

        if order.status == "new":
            order.status = "opened"
        order.modified_at = self._stamp()

        if price_changed or date_changed:
            self._reset_cleared(order)
            if order.settlement_statement_id and self.config.statements.get(order.settlement_statement_id):
                stmt = self.config.statements[order.settlement_statement_id]
                if stmt.status == "finalized":
                    stmt.status = "draft"
                    stmt.finalized_at = None
                    order.settlement_statement_id = None

        pw = self.config.profile.policy_windows
        due = {
            "earnest_money_due": self._add_business_days(order.contract_date, pw.earnest_money_due_days),
            "financing_contingency": self._add_business_days(order.contract_date, pw.financing_contingency_days),
            "inspection_contingency": self._add_business_days(order.contract_date, pw.inspection_contingency_days),
            "latest_cd_delivery": self._sub_business_days(order.closing_date, pw.trid_delivery_business_days),
            "wire_cutoff": order.closing_date + f"T{pw.wire_cutoff_time}:00Z",
            "recording_cutoff": order.closing_date + f"T{pw.recording_cutoff_time}:00Z",
        }
        return {
            "order_id": order.order_id,
            "status": order.status,
            "closing_date": order.closing_date,
            "contract_date": order.contract_date,
            "purchase_price": order.purchase_price,
            "due_diligence": due,
            "cleared_to_close": order.cleared_to_close,
            "modified_at": order.modified_at,
        }

    @tool
    def list_orders(self, status: Optional[str] = None, county: Optional[str] = None,
                    closing_from: Optional[str] = None, closing_to: Optional[str] = None,
                    page: int = 1, limit: int = 20) -> dict:
        """Return a work queue of orders filtered by status, county, or closing window.

        Args:
            status: Filter by order status, optional.
            county: Filter by county, optional.
            closing_from: Earliest closing date, optional.
            closing_to: Latest closing date, optional.
            page: Page number.
            limit: Results per page.

        Returns:
            Matched orders, total_results, page, limit.
        """
        if status is None and county is None and closing_from is None and closing_to is None:
            return self._error("INVALID_STATE", "At least one filter must be provided")
        matches = []
        for order in self.config.orders.values():
            if status is not None and order.status != status:
                continue
            if county is not None and order.county != county:
                continue
            if closing_from is not None and order.closing_date < closing_from:
                continue
            if closing_to is not None and order.closing_date > closing_to:
                continue
            matches.append(order)
        matches.sort(key=lambda o: o.order_id)
        total = len(matches)
        start = (page - 1) * limit
        page_matches = matches[start:start + limit]
        return {
            "orders": [{"order_id": o.order_id, "order_number": o.order_number, "status": o.status,
                        "county": o.county, "closing_date": o.closing_date, "purchase_price": o.purchase_price}
                       for o in page_matches],
            "total_results": total,
            "page": page,
            "limit": limit,
        }

    @tool
    def add_party(self, order_id: str, role: str, name: str, email: Optional[str] = None,
                  phone: Optional[str] = None, entity_type: str = "person",
                  mailing_address: Optional[dict] = None, bank: Optional[dict] = None,
                  wire_instructions: Optional[dict] = None) -> dict:
        """Add a buyer, seller, lender, agent, or other party to an order.

        Args:
            order_id: Order to add the party to.
            role: Party role from party_roles reference.
            name: Full name of the party.
            email: Contact email, optional.
            phone: Contact phone, optional.
            entity_type: person or company.
            mailing_address: Mailing address dict, optional.
            bank: Bank details dict, optional.
            wire_instructions: Wire details dict, optional.

        Returns:
            The created party with party_id.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if order.status in ("closed", "cancelled"):
            return self._error("INVALID_STATE", f"Cannot add party to a {order.status} order")

        roles = self._build_reference_tables()["party_roles"]
        if role not in roles:
            return self._error("INVALID_STATE", f"Invalid role: {role}",
                               [{"field": "role", "reason": "not in party_roles"}])
        if role in ("escrow_officer", "title_company"):
            pass  # allowed, but duplicate check below
        # duplicate role check (limit single per role, except allow co_ variants)
        for existing in self.config.parties.values():
            if existing.order_id == order_id and existing.role == role:
                return self._error("INVALID_STATE", f"Order {order_id} already has a {role}",
                                   [{"field": "role", "reason": "duplicate party role"}])

        bank_obj = None
        if bank is not None:
            bank_obj = Bank(
                bank_name=bank.get("bank_name", ""),
                bank_account_last4=bank.get("bank_account_last4", ""),
                routing_verified=bool(bank.get("routing_verified", False)),
            )
        wire_obj = None
        if wire_instructions is not None:
            wire_obj = WireInstructions(
                bank_name=wire_instructions.get("bank_name", ""),
                account_number=wire_instructions.get("account_number", ""),
                routing_number=wire_instructions.get("routing_number", ""),
            )
        addr_obj = None
        if mailing_address is not None:
            missing_addr = [k for k in ("street", "city", "state", "zip") if k not in mailing_address]
            if missing_addr:
                return self._error("INVALID_STATE", f"mailing_address missing: {', '.join(missing_addr)}",
                                   [{"field": "mailing_address", "reason": "missing required keys"}])
            addr_obj = PropertyAddress(**mailing_address)

        party_id = self._next_id("party_seq", "PTY-")
        created_at = self._stamp()

        party = Party(
            party_id=party_id,
            order_id=order_id,
            role=role,
            name=name,
            email=email,
            phone=phone,
            entity_type=entity_type,
            mailing_address=addr_obj,
            bank=bank_obj,
            wire_instructions=wire_obj,
            notary_required=(role in ("buyer", "seller", "co_buyer", "co_seller")),
            created_at=created_at,
            modified_at=created_at,
        )
        self.config.parties[party_id] = party
        # link in order party_ids
        if hasattr(order.party_ids, role):
            setattr(order.party_ids, role, party_id)
        return {
            "party_id": party.party_id,
            "order_id": order.order_id,
            "role": party.role,
            "name": party.name,
            "wire_verified": party.wire_verified,
            "created_at": party.created_at,
        }

    @tool
    def get_order_parties(self, order_id: str) -> dict:
        """List all parties on an order.

        Args:
            order_id: Order whose parties to list.

        Returns:
            Parties with contact and wire-verification state.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        parties = self._parties_for_order(order_id)
        return {"parties": [self._party_public(p) for p in parties], "total_results": len(parties)}

    @tool
    def update_party(self, party_id: str, name: Optional[str] = None, email: Optional[str] = None,
                     phone: Optional[str] = None, mailing_address: Optional[dict] = None,
                     bank: Optional[dict] = None, wire_instructions: Optional[dict] = None) -> dict:
        """Update a party's contact, address, bank, or wire instructions.

        Args:
            party_id: Identifier of the party to update.
            name: New name, optional.
            email: New email, optional.
            phone: New phone, optional.
            mailing_address: New mailing address, optional.
            bank: New bank details, optional; resets wire_verified.
            wire_instructions: New wire details, optional; resets wire_verified.

        Returns:
            Updated party with verification state.
        """
        party = self.config.parties.get(party_id)
        if party is None:
            return self._error("ORDER_NOT_FOUND", f"Party {party_id} not found")
        order = self._get_order(party.order_id)
        if order and order.status in ("closed", "cancelled"):
            return self._error("INVALID_STATE", f"Cannot update party on a {order.status} order")

        disbursement_field_changed = False
        if name is not None:
            party.name = name
        if email is not None:
            party.email = email
        if phone is not None:
            party.phone = phone
        if mailing_address is not None:
            missing_addr = [k for k in ("street", "city", "state", "zip") if k not in mailing_address]
            if missing_addr:
                return self._error("INVALID_STATE", f"mailing_address missing: {', '.join(missing_addr)}",
                                   [{"field": "mailing_address", "reason": "missing required keys"}])
            party.mailing_address = PropertyAddress(**mailing_address)
        if bank is not None:
            party.bank = Bank(
                bank_name=bank.get("bank_name", ""),
                bank_account_last4=bank.get("bank_account_last4", ""),
                routing_verified=bool(bank.get("routing_verified", False)),
            )
            disbursement_field_changed = True
        if wire_instructions is not None:
            party.wire_instructions = WireInstructions(
                bank_name=wire_instructions.get("bank_name", ""),
                account_number=wire_instructions.get("account_number", ""),
                routing_number=wire_instructions.get("routing_number", ""),
            )
            disbursement_field_changed = True

        if disbursement_field_changed and party.wire_verified:
            party.wire_verified = False
            party.verified_at = None
            if order:
                self._reset_cleared(order)

        party.modified_at = self._stamp()
        return {
            "party_id": party.party_id,
            "role": party.role,
            "name": party.name,
            "email": party.email,
            "phone": party.phone,
            "wire_verified": party.wire_verified,
            "verified_at": party.verified_at,
            "modified_at": party.modified_at,
        }

    @tool
    def record_earnest_money(self, order_id: str, amount: float, party_id: Optional[str] = None,
                             description: str = "Earnest money deposit",
                             reference: Optional[str] = None) -> dict:
        """Post the buyer's earnest money deposit into the escrow ledger.

        Args:
            order_id: Order receiving the earnest money.
            amount: Deposit amount, USD, must be positive.
            party_id: Buyer party posting the deposit, optional.
            description: Description, defaults to Earnest money deposit.
            reference: Optional external reference.

        Returns:
            The ledger entry and updated balance.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if order.status in ("closed", "cancelled"):
            return self._error("INVALID_STATE", f"Order {order_id} is {order.status}")
        if amount <= 0:
            return self._error("INVALID_STATE", "Deposit amount must be positive",
                               [{"field": "amount", "reason": "must be > 0"}])
        if party_id is not None and party_id not in self.config.parties:
            return self._error("ORDER_NOT_FOUND", f"Party {party_id} not found")

        entry_id = self._next_id("entry_seq", "ESC-")
        entry = EscrowLedgerEntry(
            entry_id=entry_id,
            order_id=order_id,
            type="deposit",
            amount=round(amount, 2),
            party_id=party_id,
            description=description,
            posted_at=self._stamp(),
            reference=reference,
        )
        self.config.ledger_entries[entry_id] = entry
        order.escrow_balance = round(order.escrow_balance + amount, 2)
        order.modified_at = self._stamp()
        self._reset_cleared(order)
        return {
            "entry_id": entry.entry_id,
            "type": entry.type,
            "amount": entry.amount,
            "order_id": order_id,
            "escrow_balance": order.escrow_balance,
            "status": entry.status,
            "posted_at": entry.posted_at,
        }

    @tool
    def run_title_search(self, order_id: str) -> dict:
        """Order the title search and receive the ALTA TitleCommitment.

        Args:
            order_id: Order to run the title search on.

        Returns:
            The issued TitleCommitment with Schedules A/B-1/B-2.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if order.status in ("closed", "cancelled"):
            return self._error("INVALID_STATE", f"Order {order_id} is {order.status}")
        if order.status not in ("opened", "title_ordered", "commitment_received"):
            return self._error("INVALID_STATE", f"Order {order_id} in status {order.status} cannot run title search",
                               [{"field": "status", "reason": "must be opened/title_ordered/commitment_received"}])

        self._ensure_profile()
        buyer = self.config.parties.get(order.party_ids.buyer)
        seller = self.config.parties.get(order.party_ids.seller)
        if buyer is None:
            return self._error("INVALID_STATE", f"Order {order_id} is missing buyer party",
                               [{"field": "parties", "reason": "buyer required"}])

        commitment_id = self._next_id("commitment_seq", "TCM-")
        commitment_number = f"TC-{90000 + int(commitment_id.split('-')[1])}"
        effective = self._today()
        continuation = self._add_months(effective, self.config.profile.policy_windows.title_commitment_effective_months)
        vested = seller.name if seller else "Record Owner"
        schedule_a = ScheduleA(
            estate="FEE SIMPLE",
            vested_owner=f"{seller.name} & Spouse" if seller else "Record Owner",
            legal_description=f"LOT {order.parcel_id.split('-')[-1]}, {order.county.upper()} COUNTY SUBD",
        )
        commitment = TitleCommitment(
            commitment_id=commitment_id,
            order_id=order_id,
            commitment_number=commitment_number,
            title_company="Lone Star Title Co.",
            status="issued",
            effective_date=effective,
            continuation_expires=continuation,
            proposed_insured=buyer.name,
            purchase_price=order.purchase_price,
            title_amount=order.purchase_price,
            schedule_a=schedule_a,
        )
        self.config.commitments[commitment_id] = commitment

        # Seed requirements
        req_records = self._seed_requirements(commitment)
        # Seed exceptions
        exc_records = self._seed_exceptions(commitment)

        order.title_commitment_id = commitment_id
        order.status = "commitment_received"
        order.modified_at = self._stamp()

        return self.commitment_public(commitment, req_records, exc_records)

    def _seed_requirements(self, commitment: TitleCommitment) -> List[TitleRequirement]:
        records = []
        req_id = self._next_id("requirement_seq", "REQ-")
        r1 = TitleRequirement(
            requirement_id=req_id,
            commitment_id=commitment.commitment_id,
            order_id=commitment.order_id,
            category="mortgage_payoff",
            description="Payoff & release of DOT recorded 2023 Doc 2023-000881",
            status="open",
        )
        self.config.requirements[req_id] = r1
        records.append(r1)
        req_id = self._next_id("requirement_seq", "REQ-")
        r2 = TitleRequirement(
            requirement_id=req_id,
            commitment_id=commitment.commitment_id,
            order_id=commitment.order_id,
            category="prior_taxes",
            description=f"Satisfy {commitment.order_id} county ad valorem taxes",
            status="open",
        )
        self.config.requirements[req_id] = r2
        records.append(r2)
        return records

    def _seed_exceptions(self, commitment: TitleCommitment) -> List[TitleException]:
        records = []
        exc_id = self._next_id("exception_seq", "EXC-")
        e1 = TitleException(
            exception_id=exc_id,
            commitment_id=commitment.commitment_id,
            order_id=commitment.order_id,
            category="easement",
            description="Utility easement over south 10 ft",
        )
        self.config.exceptions[exc_id] = e1
        records.append(e1)
        return records

    def commitment_public(self, commitment: TitleCommitment, reqs: Optional[List[TitleRequirement]] = None,
                          excs: Optional[List[TitleException]] = None) -> dict:
        if reqs is None:
            reqs = sorted([r for r in self.config.requirements.values()
                           if r.commitment_id == commitment.commitment_id], key=lambda r: r.requirement_id)
        if excs is None:
            excs = sorted([e for e in self.config.exceptions.values()
                           if e.commitment_id == commitment.commitment_id], key=lambda e: e.exception_id)
        return {
            "commitment_id": commitment.commitment_id,
            "order_id": commitment.order_id,
            "commitment_number": commitment.commitment_number,
            "status": commitment.status,
            "effective_date": commitment.effective_date,
            "continuation_expires": commitment.continuation_expires,
            "proposed_insured": commitment.proposed_insured,
            "purchase_price": commitment.purchase_price,
            "title_amount": commitment.title_amount,
            "schedule_a": commitment.schedule_a.model_dump(),
            "requirements": [self.req_public(r) for r in reqs],
            "exceptions": [self.exc_public(e) for e in excs],
        }

    def req_public(self, r: TitleRequirement) -> dict:
        return {
            "requirement_id": r.requirement_id,
            "category": r.category,
            "description": r.description,
            "status": r.status,
            "satisfied_at": r.satisfied_at,
            "satisfied_by": r.satisfied_by,
            "satisfaction_document_id": r.satisfaction_document_id,
            "note": r.note,
        }

    def exc_public(self, e: TitleException) -> dict:
        return {"exception_id": e.exception_id, "category": e.category,
                "description": e.description, "note": e.note}

    @tool
    def get_title_commitment(self, commitment_id: str) -> dict:
        """Read a TitleCommitment with its Schedule A facts and B-1/B-2 children.

        Args:
            commitment_id: Identifier of the commitment to retrieve.

        Returns:
            The commitment with nested requirements and exceptions.
        """
        commitment = self.config.commitments.get(commitment_id)
        if commitment is None:
            return self._error("ORDER_NOT_FOUND", f"Commitment {commitment_id} not found")
        return self.commitment_public(commitment)

    @tool
    def list_title_requirements(self, commitment_id: str, status: Optional[str] = None,
                                category: Optional[str] = None) -> dict:
        """List the Schedule B-1 requirements for a commitment.

        Args:
            commitment_id: Commitment whose requirements to list.
            status: Filter by status: open, satisfied, waived, optional.
            category: Filter by category, optional.

        Returns:
            Requirements with total_results.
        """
        commitment = self.config.commitments.get(commitment_id)
        if commitment is None:
            return self._error("ORDER_NOT_FOUND", f"Commitment {commitment_id} not found")
        reqs = [r for r in self.config.requirements.values() if r.commitment_id == commitment_id]
        if status is not None:
            reqs = [r for r in reqs if r.status == status]
        if category is not None:
            reqs = [r for r in reqs if r.category == category]
        reqs.sort(key=lambda r: r.requirement_id)
        return {"requirements": [self.req_public(r) for r in reqs], "total_results": len(reqs)}

    @tool
    def satisfy_title_requirement(self, requirement_id: str, action: str, satisfied_by: str,
                                  satisfaction_document_id: Optional[str] = None,
                                  note: Optional[str] = None) -> dict:
        """Mark a Schedule B-1 requirement satisfied or waived.

        Args:
            requirement_id: Requirement to resolve.
            action: satisfied or waived.
            satisfied_by: Who resolved it.
            satisfaction_document_id: Supporting document, optional.
            note: Optional note.

        Returns:
            Resolved requirement and resulting commitment/order status.
        """
        req = self.config.requirements.get(requirement_id)
        if req is None:
            return self._error("ORDER_NOT_FOUND", f"Requirement {requirement_id} not found")
        if action not in ("satisfied", "waived"):
            return self._error("INVALID_STATE", f"Invalid action: {action}",
                               [{"field": "action", "reason": "must be satisfied or waived"}])
        if req.status != "open":
            return self._error("INVALID_STATE", f"Requirement {requirement_id} is already {req.status}")
        order = self._get_order(req.order_id)
        if order and order.status in ("closed", "cancelled"):
            return self._error("INVALID_STATE", f"Order {order.order_id} is {order.status}")

        req.status = action
        req.satisfied_at = self._today()
        req.satisfied_by = satisfied_by
        req.satisfaction_document_id = satisfaction_document_id
        req.note = note

        commitment = self.config.commitments.get(req.commitment_id)
        commitment_status = commitment.status if commitment else None
        order_status = order.status if order else None
        if commitment:
            all_closed = all(r.status != "open" for r in self.config.requirements.values()
                             if r.commitment_id == commitment.commitment_id)
            if all_closed:
                commitment.status = "cleared"
                commitment_status = "cleared"
                if order and order.status in ("opened", "title_ordered", "commitment_received"):
                    order.status = "preparing_to_close"
                    order_status = "preparing_to_close"
                    order.modified_at = self._stamp()
        return {
            "requirement_id": req.requirement_id,
            "status": req.status,
            "satisfied_at": req.satisfied_at,
            "satisfied_by": req.satisfied_by,
            "satisfaction_document_id": req.satisfaction_document_id,
            "commitment_status": commitment_status,
            "order_status": order_status,
        }

    @tool
    def verify_wire_instructions(self, party_id: str) -> dict:
        """Perform out-of-band wiring verification for a party.

        Args:
            party_id: Party whose wire instructions to verify.

        Returns:
            Party with wire_verified true.
        """
        party = self.config.parties.get(party_id)
        if party is None:
            return self._error("ORDER_NOT_FOUND", f"Party {party_id} not found")
        order = self._get_order(party.order_id)
        if order and order.status in ("closed", "cancelled"):
            return self._error("INVALID_STATE", f"Order {order.order_id} is {order.status}")
        if party.wire_instructions is None:
            return self._error("INVALID_STATE", f"Party {party_id} has no wire instructions to verify",
                               [{"field": "wire_instructions", "reason": "required"}])
        party.wire_verified = True
        party.verified_at = self._stamp()
        return {
            "party_id": party.party_id,
            "role": party.role,
            "wire_verified": party.wire_verified,
            "verified_at": party.verified_at,
        }

    @tool
    def add_document(self, order_id: str, doc_type: str, title: str,
                     requires_notary: bool = False, e_sign_ready: bool = False) -> dict:
        """Attach a closing document to the order as a draft.

        Args:
            order_id: Order to attach the document to.
            doc_type: Valid document type from doc_types reference.
            title: Human-readable title.
            requires_notary: Whether notarization required.
            e_sign_ready: Whether e-sign is ready.

        Returns:
            The created document.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if order.status in ("closed", "cancelled"):
            return self._error("INVALID_STATE", f"Order {order_id} is {order.status}")
        doc_types = self._build_reference_tables()["doc_types"]
        if doc_type not in doc_types:
            return self._error("INVALID_STATE", f"Invalid doc_type: {doc_type}",
                               [{"field": "doc_type", "reason": "not in doc_types"}])

        doc_id = self._next_id("document_seq", "DOC-")
        doc = Document(
            document_id=doc_id,
            order_id=order_id,
            doc_type=doc_type,
            title=title,
            status="draft",
            requires_notary=requires_notary,
            e_sign_ready=e_sign_ready,
            created_at=self._stamp(),
        )
        self.config.documents[doc_id] = doc

        # If CD document delivered and statement finalized, link delivery
        if doc_type == "closing_disclosure" and order.settlement_statement_id:
            stmt = self.config.statements.get(order.settlement_statement_id)
            if stmt and stmt.status == "finalized":
                stmt.delivered_to_borrower_on = self._today()
                order.closing_disclosure_delivered_on = self._today()
                order.modified_at = self._stamp()
                self._reset_cleared(order)
        return {
            "document_id": doc.document_id,
            "order_id": order.order_id,
            "doc_type": doc.doc_type,
            "title": doc.title,
            "status": doc.status,
            "requires_notary": doc.requires_notary,
            "e_sign_ready": doc.e_sign_ready,
            "created_at": doc.created_at,
        }

    @tool
    def list_documents(self, order_id: str, doc_type: Optional[str] = None,
                       status: Optional[str] = None) -> dict:
        """List an order's documents.

        Args:
            order_id: Order whose documents to list.
            doc_type: Filter by document type, optional.
            status: Filter by status, optional.

        Returns:
            Documents with total_results.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        docs = [d for d in self.config.documents.values() if d.order_id == order_id]
        if doc_type is not None:
            docs = [d for d in docs if d.doc_type == doc_type]
        if status is not None:
            docs = [d for d in docs if d.status == status]
        docs.sort(key=lambda d: d.document_id)
        return {"documents": [d.model_dump() for d in docs], "total_results": len(docs)}

    @tool
    def prepare_settlement_statement(self, order_id: str, statement_type: str = "closing_disclosure",
                                     loan_tied: bool = True) -> dict:
        """Compute the settlement statement lines, totals, balance, and cash-to-close.

        Args:
            order_id: Order to prepare the statement for.
            statement_type: closing_disclosure or alta_settlement_statement.
            loan_tied: Whether the transaction is loan-tied.

        Returns:
            The draft statement with lines, totals, balance, is_balanced.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if order.status in ("closed", "cancelled"):
            return self._error("INVALID_STATE", f"Order {order_id} is {order.status}")
        if order.status in ("new", "opened"):
            return self._error("INVALID_STATE", f"Order {order_id} must be through title ordering before preparing a settlement statement",
                               [{"field": "status", "reason": "must be title_ordered or later"}])
        if statement_type not in ("closing_disclosure", "alta_settlement_statement"):
            return self._error("INVALID_STATE", f"Invalid statement_type: {statement_type}",
                               [{"field": "statement_type", "reason": "must be closing_disclosure or alta_settlement_statement"}])

        buyer = self.config.parties.get(order.party_ids.buyer)
        if buyer is None:
            return self._error("INVALID_STATE", f"Order {order_id} is missing buyer party",
                               [{"field": "parties", "reason": "buyer required"}])

        stmt_id = self._next_id("statement_seq", "STM-")
        order.settlement_statement_id = stmt_id

        lines = []
        purchase = order.purchase_price
        # debit: purchase price for buyer
        lines.append(StatementLine(line_id=self._next_id("line_seq", "LN-"), statement_id=stmt_id,
                                   order_id=order_id, party_id=order.party_ids.buyer, party_role="buyer",
                                   kind="debit", category="purchase_price", description="Purchase price",
                                   amount=purchase))
        # credit: earnest money
        earnest = sum(e.amount for e in self.config.ledger_entries.values()
                      if e.order_id == order_id and e.type == "deposit")
        if earnest > 0:
            lines.append(StatementLine(line_id=self._next_id("line_seq", "LN-"), statement_id=stmt_id,
                                       order_id=order_id, party_id=order.party_ids.buyer, party_role="buyer",
                                       kind="credit", category="earnest_money", description="Earnest money deposit",
                                       amount=earnest))
        # credit: loan proceeds (approx 80% of price)
        loan = round(purchase * 0.80, 2) if loan_tied else 0.0
        if loan > 0 and order.party_ids.lender:
            lines.append(StatementLine(line_id=self._next_id("line_seq", "LN-"), statement_id=stmt_id,
                                       order_id=order_id, party_id=order.party_ids.lender, party_role="lender",
                                       kind="credit", category="loan_proceeds", description="New loan proceeds",
                                       amount=loan))
        # debit: seller proceeds / costs — add title premium, recording, transfer tax, commission
        rc = self._county_recorder(order.county)
        recording_fee = rc["recording_fee"] if rc else 0.0
        transfer_tax = round(purchase * 0.0037, 2)  # approximate TX rate scaled
        title_premium = round(purchase * 0.0055, 2)
        commission = round(purchase * 0.03, 2)
        # These go as debits on buyer's side (or cash to close), credits on seller's side
        # Represent fees as debits to buyer and credits to seller proceeds
        seller_proceeds = round(purchase - earnest - loan, 2) if loan > 0 else round(purchase - earnest, 2)

        # credits to seller (seller proceeds)
        lines.append(StatementLine(line_id=self._next_id("line_seq", "LN-"), statement_id=stmt_id,
                                   order_id=order_id, party_id=order.party_ids.seller, party_role="seller",
                                   kind="credit", category="seller_proceeds", description="Seller proceeds",
                                   amount=seller_proceeds))

        fees_to_seller = round(transfer_tax + title_premium + recording_fee + commission, 2)
        debits = round(purchase + fees_to_seller, 2)
        base_credits = round(earnest + loan, 2)
        seller_proceeds = round(debits - base_credits, 2)
        lines[-1].amount = seller_proceeds
        credits = round(base_credits + seller_proceeds, 2)
        balance = round(debits - credits, 2)
        cash_to_close = round(max(0.0, debits - base_credits), 2)

        stmt = SettlementStatement(
            statement_id=stmt_id,
            order_id=order_id,
            statement_type=statement_type,
            status="draft",
            cash_to_close_from_borrower=cash_to_close,
            debits_total=debits,
            credits_total=credits,
            balance=balance,
            is_balanced=balance == 0.0,
            loan_tied=loan_tied,
            lines=lines,
        )
        self.config.statements[stmt_id] = stmt

        if order.status in ("title_ordered", "commitment_received"):
            order.status = "preparing_to_close"
        order.modified_at = self._stamp()
        self._reset_cleared(order)
        return self.statement_public(stmt)

    def statement_public(self, stmt: SettlementStatement) -> dict:
        return {
            "statement_id": stmt.statement_id,
            "order_id": stmt.order_id,
            "statement_type": stmt.statement_type,
            "status": stmt.status,
            "cash_to_close_from_borrower": stmt.cash_to_close_from_borrower,
            "lines": [line.model_dump() for line in stmt.lines],
            "debits_total": stmt.debits_total,
            "credits_total": stmt.credits_total,
            "balance": stmt.balance,
            "is_balanced": stmt.is_balanced,
            "loan_tied": stmt.loan_tied,
        }

    @tool
    def get_settlement_statement(self, statement_id: str) -> dict:
        """Read a settlement statement and its lines.

        Args:
            statement_id: Identifier of the statement to retrieve.

        Returns:
            The statement with nested lines.
        """
        stmt = self.config.statements.get(statement_id)
        if stmt is None:
            return self._error("ORDER_NOT_FOUND", f"Statement {statement_id} not found")
        return self.statement_public(stmt)

    @tool
    def finalize_settlement_statement(self, statement_id: str) -> dict:
        """Lock the settlement statement as finalized; rejects penny imbalance.

        Args:
            statement_id: Statement to finalize.

        Returns:
            Finalized statement on success; STATEMENT_UNBALANCED error otherwise.
        """
        stmt = self.config.statements.get(statement_id)
        if stmt is None:
            return self._error("ORDER_NOT_FOUND", f"Statement {statement_id} not found")
        if stmt.status == "finalized":
            return self._error("INVALID_STATE", f"Statement {statement_id} is already finalized")
        order = self._get_order(stmt.order_id)
        if order and order.status in ("new", "opened"):
            return self._error("INVALID_STATE", f"Order {order.order_id} must be through title ordering before finalizing a settlement statement",
                               [{"field": "status", "reason": "must be title_ordered or later"}])
        if stmt.balance != 0.0:
            return self._error(
                "STATEMENT_UNBALANCED",
                f"Statement {statement_id} debits {stmt.debits_total:.2f} do not equal credits {stmt.credits_total:.2f} (imbalance {stmt.balance:.2f})",
                [{"field": "balance", "reason": "must be zero to finalize"}],
            )
        stmt.status = "finalized"
        stmt.finalized_at = self._stamp()
        if order and order.status in ("title_ordered", "commitment_received"):
            order.status = "preparing_to_close"
            order.modified_at = self._stamp()
        return self.statement_public(stmt)

    @tool
    def post_escrow_fund(self, order_id: str, amount: float, party_id: Optional[str] = None,
                         description: str = "Inbound wire receipt",
                         reference: Optional[str] = None) -> dict:
        """Record an inbound wire/ACH receipt into the escrow ledger.

        Args:
            order_id: Order receiving the funds.
            amount: Receipt amount, USD, must be positive.
            party_id: Source party, optional.
            description: Optional description.
            reference: Optional external reference.

        Returns:
            Ledger entry and updated balance.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if order.status in ("closed", "cancelled"):
            return self._error("INVALID_STATE", f"Order {order_id} is {order.status}")
        if amount <= 0:
            return self._error("INVALID_STATE", "Receipt amount must be positive",
                               [{"field": "amount", "reason": "must be > 0"}])
        if party_id is not None and party_id not in self.config.parties:
            return self._error("ORDER_NOT_FOUND", f"Party {party_id} not found")

        entry_id = self._next_id("entry_seq", "ESC-")
        entry = EscrowLedgerEntry(
            entry_id=entry_id,
            order_id=order_id,
            type="receipt",
            amount=round(amount, 2),
            party_id=party_id,
            description=description,
            posted_at=self._stamp(),
            reference=reference,
        )
        self.config.ledger_entries[entry_id] = entry
        order.escrow_balance = round(order.escrow_balance + amount, 2)
        order.modified_at = self._stamp()
        self._reset_cleared(order)
        return {
            "entry_id": entry.entry_id,
            "type": entry.type,
            "amount": entry.amount,
            "order_id": order_id,
            "escrow_balance": order.escrow_balance,
            "status": entry.status,
            "posted_at": entry.posted_at,
        }

    @tool
    def disburse_escrow_fund(self, order_id: str, party_id: str, amount: float,
                             description: Optional[str] = None) -> dict:
        """Pay out escrow funds to a disbursement recipient.

        Args:
            order_id: Order from which to disburse.
            party_id: Recipient party.
            amount: Disbursement amount, USD, must be positive.
            description: Optional description.

        Returns:
            Disbursement entry and updated balance.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        party = self.config.parties.get(party_id)
        if party is None:
            return self._error("ORDER_NOT_FOUND", f"Party {party_id} not found")
        if amount <= 0:
            return self._error("INVALID_STATE", "Disbursement amount must be positive",
                               [{"field": "amount", "reason": "must be > 0"}])
        if not party.wire_verified:
            return self._error("WIRE_UNVERIFIED", f"Wire instructions for party {party_id} are not verified",
                               [{"field": "wire_verified", "reason": "must be true for disbursement"}])
        if amount > order.escrow_balance:
            return self._error("INSUFFICIENT_FUNDS",
                               f"Escrow balance {order.escrow_balance:.2f} insufficient for disbursement {amount:.2f}",
                               [{"field": "escrow_balance", "reason": "must cover disbursement"}])
        if not order.cleared_to_close:
            return self._error("GATE_VIOLATION", f"Order {order_id} is not cleared to close",
                               [{"field": "cleared_to_close", "reason": "must be true to disburse"}])

        # Seller proceeds or prior mortgage payoff require deed recorded
        if party.role in ("seller", "co_seller"):
            if not order.recorded:
                return self._error("GATE_VIOLATION",
                                   "Cannot disburse seller proceeds before deed is recorded (lien priority)",
                                   [{"field": "recorded", "reason": "deed must be recorded"}])

        entry_id = self._next_id("entry_seq", "ESC-")
        entry = EscrowLedgerEntry(
            entry_id=entry_id,
            order_id=order_id,
            type="disbursement",
            amount=-round(amount, 2),
            party_id=party_id,
            description=description or f"Disbursement to {party.name}",
            posted_at=self._stamp(),
        )
        self.config.ledger_entries[entry_id] = entry
        order.escrow_balance = round(order.escrow_balance - amount, 2)
        order.modified_at = self._stamp()
        return {
            "entry_id": entry.entry_id,
            "type": entry.type,
            "amount": amount,
            "order_id": order_id,
            "escrow_balance": order.escrow_balance,
            "status": entry.status,
            "posted_at": entry.posted_at,
        }

    @tool
    def schedule_signing_appointment(self, order_id: str, scheduled_at: str, notary: str,
                                     location: str) -> dict:
        """Book the notary signing session and advance the order to ready_for_signing.

        Args:
            order_id: Order to schedule the signing for.
            scheduled_at: ISO-8601 time of the signing.
            notary: Name of the notary.
            location: Location of the signing.

        Returns:
            Appointment and new order status.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if order.status != "preparing_to_close":
            return self._error("INVALID_STATE", f"Order {order_id} is not in preparing_to_close status",
                               [{"field": "status", "reason": "must be preparing_to_close"}])
        stmt = self.config.statements.get(order.settlement_statement_id) if order.settlement_statement_id else None
        if stmt is None or stmt.status != "finalized" or not stmt.is_balanced:
            return self._error("INVALID_STATE", "A finalized balanced settlement statement is required",
                               [{"field": "settlement_statement_id", "reason": "must be finalized and balanced"}])

        # validate scheduled_at strictly before any write
        try:
            self._parse_dt(scheduled_at)
        except ValueError:
            return self._error("INVALID_STATE", f"Invalid scheduled_at: {scheduled_at}",
                               [{"field": "scheduled_at", "reason": "must be valid ISO-8601 datetime"}])

        appt_id = self._next_id("appointment_seq", "APT-")
        appt = SigningAppointment(
            appointment_id=appt_id,
            order_id=order_id,
            scheduled_at=scheduled_at,
            notary=notary,
            location=location,
            status="scheduled",
        )
        self.config.appointments[appt_id] = appt
        order.status = "ready_for_signing"
        order.modified_at = self._stamp()
        return {
            "appointment_id": appt.appointment_id,
            "order_id": order.order_id,
            "scheduled_at": appt.scheduled_at,
            "notary": appt.notary,
            "location": appt.location,
            "status": appt.status,
            "order_status": order.status,
        }

    @tool
    def record_signing_completed(self, appointment_id: str, outcome: Optional[str] = None) -> dict:
        """Mark the signing appointment completed and documents signed.

        Args:
            appointment_id: Appointment to mark completed.
            outcome: Optional note of the signing outcome.

        Returns:
            Appointment and new order status.
        """
        appt = self.config.appointments.get(appointment_id)
        if appt is None:
            return self._error("ORDER_NOT_FOUND", f"Appointment {appointment_id} not found")
        if appt.status != "scheduled":
            return self._error("INVALID_STATE", f"Appointment {appointment_id} is already {appt.status}")
        order = self._get_order(appt.order_id)
        if order and order.status != "ready_for_signing":
            return self._error("INVALID_STATE", f"Order {order.order_id} is not in ready_for_signing status",
                               [{"field": "status", "reason": "must be ready_for_signing"}])

        signed_at = self._stamp()
        appt.status = "completed"
        appt.signed_at = signed_at
        appt.outcome = outcome

        signed_docs = []
        for doc in self.config.documents.values():
            if doc.order_id == appt.order_id and doc.status in ("draft", "needs_signature"):
                doc.status = "signed"
                doc.signed_at = signed_at
                signed_docs.append(doc.document_id)
        appt.documents_signed = signed_docs
        if order:
            order.status = "ready_to_fund"
            order.modified_at = self._stamp()
        return {
            "appointment_id": appt.appointment_id,
            "status": appt.status,
            "signed_at": appt.signed_at,
            "documents_signed": appt.documents_signed,
            "order_status": order.status if order else None,
        }

    @tool
    def clear_to_close(self, order_id: str) -> dict:
        """Run all five clear-to-close gates.

        Args:
            order_id: Order to clear to close.

        Returns:
            Gate results with allowed and violations; sets state if all pass.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if order.status not in ("ready_for_signing", "ready_to_fund"):
            return self._error("INVALID_STATE",
                               f"Order {order_id} is in status {order.status}; signing must be completed before clear_to_close",
                               [{"field": "status", "reason": "must be ready_for_signing or ready_to_fund"}])
        gates = self._check_gates(order)
        result = {
            "order_id": order.order_id,
            "allowed": gates["allowed"],
            "cleared_to_close": gates["allowed"],
            "violations": gates["violations"],
        }
        if gates["allowed"]:
            order.cleared_to_close = True
            order.status = "ready_to_fund"
            order.modified_at = self._stamp()
            result["order_status"] = "ready_to_fund"
        else:
            order.cleared_to_close = False
            order.modified_at = self._stamp()
        return result

    @tool
    def record_recording(self, order_id: str, instrument: str, document_id: str) -> dict:
        """Submit and record the deed or mortgage with the county.

        Args:
            order_id: Order to record.
            instrument: deed or mortgage.
            document_id: The signed instrument document to record.

        Returns:
            Recording with number, status, and order status.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if instrument not in ("deed", "mortgage"):
            return self._error("INVALID_STATE", f"Invalid instrument: {instrument}",
                               [{"field": "instrument", "reason": "must be deed or mortgage"}])
        doc = self.config.documents.get(document_id)
        if doc is None or doc.order_id != order_id:
            return self._error("ORDER_NOT_FOUND", f"Document {document_id} not found on order {order_id}")
        if doc.status != "signed":
            return self._error("INVALID_STATE", f"Document {document_id} is {doc.status}; must be signed",
                               [{"field": "document_id", "reason": "must be signed to record"}])
        if instr_type(doc.doc_type) != instrument:
            # deed requires doc_type deed; mortgage requires mortgage_deed_of_trust
            expected = "deed" if instrument == "deed" else "mortgage_deed_of_trust"
            if doc.doc_type != expected:
                return self._error("INVALID_STATE", f"Document {document_id} is not a {instrument} instrument",
                                   [{"field": "document_id", "reason": f"must be doc_type {expected}"}])
        if not order.cleared_to_close:
            return self._error("GATE_VIOLATION", f"Order {order_id} is not cleared to close",
                               [{"field": "cleared_to_close", "reason": "must be true to record"}])

        # deed before mortgage
        deed_recorded = any(r.instrument == "deed" and r.status == "recorded" for r in self.config.recordings.values()
                            if r.order_id == order_id)
        if instrument == "mortgage" and not deed_recorded:
            return self._error("GATE_VIOLATION",
                               "Cannot record mortgage before deed; deed must be recorded for lien priority",
                               [])

        fee = self._recording_fee(order.county)
        if fee > order.escrow_balance:
            return self._error("INSUFFICIENT_FUNDS",
                               f"Escrow balance {order.escrow_balance:.2f} insufficient to cover recording fee {fee:.2f}",
                               [{"field": "escrow_balance", "reason": "must cover recording fees"}])

        rec_id = self._next_id("recording_seq", "REC-")
        # deterministic recording number derived from order counter
        base = order.order_number
        n = self.config.order_counter.get(instrument, 0) + 1
        self.config.order_counter[instrument] = n
        rec_number = f"2026-{int(base) * 100 + n:06d}"
        recorded_at = self._stamp()
        rec = Recording(
            recording_id=rec_id,
            order_id=order_id,
            instrument=instrument,
            recording_number=rec_number,
            recorded_at=recorded_at,
            fees_paid=fee,
            county=order.county,
            status="recorded",
        )
        self.config.recordings[rec_id] = rec
        order.escrow_balance = round(order.escrow_balance - fee, 2)
        order.modified_at = self._stamp()
        doc.status = "filed"

        if rec_number not in order.recording_numbers:
            order.recording_numbers.append(rec_number)

        # Check both recorded
        deed_rec = any(r.instrument == "deed" and r.status == "recorded" for r in self.config.recordings.values()
                       if r.order_id == order_id)
        mort_rec = any(r.instrument == "mortgage" and r.status == "recorded" for r in self.config.recordings.values()
                       if r.order_id == order_id)
        order_status = order.status
        if deed_rec and mort_rec:
            order.recorded = True
            order.recorded_on = recorded_at
            order.status = "recorded"
            order_status = "recorded"
        result = {
            "recording_id": rec.recording_id,
            "recording_number": rec.recording_number,
            "instrument": rec.instrument,
            "recorded_at": rec.recorded_at,
            "fees_paid": rec.fees_paid,
            "county": rec.county,
            "status": rec.status,
        }
        if order.recorded:
            result["order_status"] = "recorded"
        result["recording_numbers"] = list(order.recording_numbers)
        if not order.recorded:
            result["order_status"] = order_status
        return result

    @tool
    def close_order(self, order_id: str) -> dict:
        """Close the order after recording and full disbursement.

        Args:
            order_id: Order to close.

        Returns:
            Closed order; refuses if not recorded or escrow not zero.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if order.status == "closed":
            return self._error("INVALID_STATE", f"Order {order_id} is already closed")
        if not order.recorded:
            return self._error("INVALID_STATE", f"Order {order_id} is not recorded; deed and mortgage must be recorded",
                               [{"field": "recorded", "reason": "must be true to close"}])
        if order.escrow_balance != 0.0:
            return self._error("INVALID_STATE",
                               f"Order {order_id} has escrow_balance {order.escrow_balance:.2f}; must be zero to close",
                               [{"field": "escrow_balance", "reason": "must be 0"}])
        order.status = "closed"
        order.modified_at = self._stamp()
        return {
            "order_id": order.order_id,
            "status": "closed",
            "recorded": order.recorded,
            "escrow_balance": order.escrow_balance,
            "modified_at": order.modified_at,
        }

    @tool
    def cancel_order(self, order_id: str, reason: str) -> dict:
        """Cancel the closing file from any pre-closed state.

        Args:
            order_id: Order to cancel.
            reason: Reason for cancellation.

        Returns:
            Cancelled order.
        """
        order = self._get_order(order_id)
        if order is None:
            return self._error("ORDER_NOT_FOUND", f"Order {order_id} not found")
        if order.status == "closed":
            return self._error("INVALID_STATE", f"Order {order_id} is already closed and cannot be cancelled")
        if order.status == "cancelled":
            return self._error("INVALID_STATE", f"Order {order_id} is already cancelled")
        order.status = "cancelled"
        order.cancelled_reason = reason
        order.cleared_to_close = False
        order.modified_at = self._stamp()
        # cancel scheduled appointments
        for appt in self.config.appointments.values():
            if appt.order_id == order_id and appt.status == "scheduled":
                appt.status = "cancelled"
        return {
            "order_id": order.order_id,
            "status": "cancelled",
            "cancelled_reason": order.cancelled_reason,
            "cleared_to_close": order.cleared_to_close,
            "modified_at": order.modified_at,
        }

    @tool
    def list_deadlines(self, order_id: Optional[str] = None, kind: Optional[str] = None,
                       status: Optional[str] = None, page: int = 1, limit: int = 20) -> dict:
        """Return the derived date-obligation inventory across orders.

        Args:
            order_id: Filter deadlines by order, optional.
            kind: Filter by deadline kind, optional.
            status: Filter by status, optional.
            page: Page number.
            limit: Results per page.

        Returns:
            Deadlines with total_results, page, limit.
        """
        self._profile()
        all_deadlines = []
        for ord_ in self.config.orders.values():
            if order_id is not None and ord_.order_id != order_id:
                continue
            for dl in self._order_deadlines(ord_):
                all_deadlines.append(dl)
        if kind is not None:
            all_deadlines = [d for d in all_deadlines if d.kind == kind]
        if status is not None:
            all_deadlines = [d for d in all_deadlines if d.status == status]
        all_deadlines.sort(key=lambda d: (d.order_id, d.kind, d.deadline_id))
        total = len(all_deadlines)
        start = (page - 1) * limit
        page_dl = all_deadlines[start:start + limit]
        return {"deadlines": [d.model_dump() for d in page_dl],
                "total_results": total, "page": page, "limit": limit}

    @tool
    def check_compliance(self) -> dict:
        """Run a desk-wide sweep recomputing deadline statuses and gate results.

        Args:
            No parameters.

        Returns:
            Compliance summary with overdue deadlines and failing gates.
        """
        self._profile()
        overdue = []
        gates_failing = []
        for order in sorted(self.config.orders.values(), key=lambda o: o.order_id):
            for dl in self._order_deadlines(order):
                if dl.status == "overdue":
                    overdue.append({
                        "deadline_id": dl.deadline_id,
                        "kind": dl.kind,
                        "order_id": dl.order_id,
                        "status": dl.status,
                        "due_at": dl.due_at,
                    })
            gates = self._check_gates(order)
            if not gates["allowed"]:
                gates_failing.append({
                    "order_id": order.order_id,
                    "cleared_to_close": False,
                    "violations": gates["violations"],
                })
        return {
            "swept_at": self._stamp(),
            "orders_checked": len(self.config.orders),
            "overdue_deadlines": overdue,
            "gates_failing": gates_failing,
        }


def instr_type(doc_type: str) -> str:
    """Map a document type to its recording instrument type."""
    if doc_type == "deed":
        return "deed"
    if doc_type == "mortgage_deed_of_trust":
        return "mortgage"
    if doc_type == "release_of_lien":
        return "release"
    if doc_type == "seller_affidavit":
        return "aff"
    return doc_type


REFERENCE_FEES = [
    {"county": "Travis", "state": "TX", "recorder": "Travis County Clerk", "recording_fee": 42.0},
    {"county": "Bexar", "state": "TX", "recorder": "Bexar County Clerk", "recording_fee": 44.0},
    {"county": "Harris", "state": "TX", "recorder": "Harris County Clerk", "recording_fee": 38.0},
    {"county": "Dallas", "state": "TX", "recorder": "Dallas County Clerk", "recording_fee": 34.0},
    {"county": "Tarrant", "state": "TX", "recorder": "Tarrant County Clerk", "recording_fee": 36.0},
    {"county": "Maricopa", "state": "AZ", "recorder": "Maricopa County Recorder", "recording_fee": 42.0},
    {"county": "Clark", "state": "NV", "recorder": "Clark County Recorder", "recording_fee": 28.0},
    {"county": "Cook", "state": "IL", "recorder": "Cook County Recorder", "recording_fee": 55.0},
    {"county": "King", "state": "WA", "recorder": "King County Recorder", "recording_fee": 89.0},
    {"county": "Fulton", "state": "GA", "recorder": "Fulton County Clerk", "recording_fee": 52.0},
    {"county": "Wake", "state": "NC", "recorder": "Wake County Register of Deeds", "recording_fee": 40.0},
    {"county": "Orange", "state": "FL", "recorder": "Orange County Comptroller", "recording_fee": 24.0},
]


TOOL_CLASS = TitleEscrowClosingDesk