from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta, timezone
import re
import random

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# DATABASE SCHEMA
# ---------------------------------------------------------------------------

class Address(BaseModel):
    """Physical address."""
    line1: str = Field(default="", description="Street address")
    line2: Optional[str] = Field(default=None, description="Apt, suite, etc.")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="State / province")
    postal_code: str = Field(default="", description="Postal / ZIP code")
    country: str = Field(default="US", description="ISO country code")


class LawFirm(BaseModel):
    """A law firm."""
    firm_id: str = Field(default="", description="Unique identifier prefixed frm_")
    name: str = Field(default="", description="Law firm legal name (1-200 chars, unique)")
    ein: str = Field(default="", description="Employer Identification Number (XX-XXXXXXX)")
    phone: str = Field(default="", description="Main phone in E.164 format")
    address: Address = Field(default_factory=Address, description="Physical address")
    state_bar_id: str = Field(default="", description="State bar/regulator identifier")
    practice_areas: List[str] = Field(default=[], description="Areas of law practiced (max 20)")
    is_active: bool = Field(default=True, description="Whether the firm is active")


class Attorney(BaseModel):
    """An attorney at a firm."""
    attorney_id: str = Field(default="", description="Unique identifier prefixed atty_")
    firm_id: str = Field(default="", description="FK to LawFirm")
    first_name: str = Field(default="", description="Given name (1-100 chars)")
    last_name: str = Field(default="", description="Family name (1-100 chars)")
    email: str = Field(default="", description="Professional email (valid, max 512 chars)")
    phone: str = Field(default="", description="Direct phone in E.164 format")
    bar_number: str = Field(default="", description="State bar license number (1-20 chars, unique per state)")
    bar_state: str = Field(default="", description="ISO 3166-2 state code")
    practice_areas: List[str] = Field(default=[], description="Attorney's practice specialties (max 10)")
    role: str = Field(default="associate", description="Position: partner, associate, of_counsel, contract, paralegal")
    is_active: bool = Field(default=True, description="Whether actively practicing")
    has_dea_number: bool = Field(default=False, description="Whether DEA-registered for controlled substances")
    created_at: str = Field(default="", description="ISO 8601 timestamp of creation")


class Contact(BaseModel):
    """A person or company contact."""
    contact_id: str = Field(default="", description="Unique identifier prefixed cnt_")
    firm_id: str = Field(default="", description="FK to LawFirm")
    type: str = Field(default="person", description="person or company")
    first_name: Optional[str] = Field(default=None, description="Given name for individuals (1-100 chars)")
    last_name: Optional[str] = Field(default=None, description="Family name for individuals (1-100 chars)")
    company_name: Optional[str] = Field(default=None, description="Organization name (1-200 chars)")
    email: Optional[str] = Field(default=None, description="Primary email (valid, max 512 chars)")
    phone: Optional[str] = Field(default=None, description="Primary phone in E.164")
    address: Address = Field(default_factory=Address, description="Primary address")
    relationship_types: List[str] = Field(default=[], description="Roles this contact plays")
    is_client: bool = Field(default=False, description="Convenience flag for client relationship")
    is_opposing_party: bool = Field(default=False, description="Convenience flag")
    date_of_birth: Optional[str] = Field(default=None, description="ISO 8601 date, nullable")
    ssn_last_four: Optional[str] = Field(default=None, description="Last 4 of SSN for conflicts, nullable")
    notes: str = Field(default="", description="Freeform notes (max 5000 chars)")
    is_active: bool = Field(default=True, description="Whether contact record is active")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class ContactMatterRole(BaseModel):
    """Role of a contact within a matter."""
    contact_matter_role_id: str = Field(default="", description="Unique identifier")
    matter_id: str = Field(default="", description="FK to Matter")
    contact_id: str = Field(default="", description="FK to Contact")
    role: str = Field(default="client", description="Role in matter")
    is_active: bool = Field(default=True, description="Whether role is current")


class Matter(BaseModel):
    """A legal matter/case."""
    matter_id: str = Field(default="", description="Unique identifier prefixed mat_")
    firm_id: str = Field(default="", description="FK to LawFirm")
    display_number: str = Field(default="", description="Auto-generated YY-NNNNN format")
    title: str = Field(default="", description="Matter title/description (1-500 chars)")
    type: str = Field(default="other", description="Practice area category")
    status: str = Field(default="intake", description="Lifecycle: intake, active, pending, stayed, closed, archived")
    open_date: str = Field(default="", description="ISO 8601 date matter was opened")
    close_date: Optional[str] = Field(default=None, description="ISO 8601 date when closed, nullable")
    statute_of_limitations_date: Optional[str] = Field(default=None, description="SOL deadline, nullable")
    court_id: Optional[str] = Field(default=None, description="FK to Court, nullable")
    judge_id: Optional[str] = Field(default=None, description="FK to Contact (type=judge), nullable")
    case_number: Optional[str] = Field(default=None, description="Court case number (1-50 chars), nullable")
    lead_attorney_id: str = Field(default="", description="FK to Attorney")
    client_contact_id: str = Field(default="", description="FK to Contact (primary client)")
    opposing_party_contact_ids: List[str] = Field(default=[], description="FK to Contact list, max 50")
    opposing_counsel_contact_ids: List[str] = Field(default=[], description="FK to Contact list, max 50")
    billing_method: str = Field(default="hourly", description="hourly, flat_fee, contingency, retainer, pro_bono")
    hourly_rate_cents: int = Field(default=0, ge=0, le=1000000, description="Default hourly rate in cents")
    contingency_percentage: float = Field(default=0.0, ge=0.0, le=100.0, description="Contingency fee %")
    billable_status: str = Field(default="billable", description="billable, non_billable, pro_bono")
    is_conflict_cleared: bool = Field(default=False, description="Whether conflict check passed")
    conflict_check_id: Optional[str] = Field(default=None, description="FK to ConflictCheck, nullable")
    notes: str = Field(default="", description="Internal case notes (max 10000 chars)")
    is_confidential: bool = Field(default=False, description="Whether subject to protective order")


class DocketEntry(BaseModel):
    """A docket entry on a matter."""
    docket_entry_id: str = Field(default="", description="Unique identifier prefixed dkt_")
    matter_id: str = Field(default="", description="FK to Matter")
    entry_number: int = Field(default=0, ge=0, description="Auto-increment per matter, starts at 1")
    entry_date: str = Field(default="", description="ISO 8601 date of entry")
    entry_type: str = Field(default="filing", description="Type of docket entry")
    title: str = Field(default="", description="Entry title/description (1-500 chars)")
    filed_by: str = Field(default="", description="Party/filer name (1-200 chars)")
    filed_by_contact_id: Optional[str] = Field(default=None, description="FK to Contact, nullable")
    text: str = Field(default="", description="Free-text description (max 10000 chars)")
    document_id: Optional[str] = Field(default=None, description="FK to Document, nullable")
    is_sealed: bool = Field(default=False, description="Whether entry is under seal")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class Document(BaseModel):
    """A document filed on a matter."""
    document_id: str = Field(default="", description="Unique identifier prefixed doc_")
    matter_id: str = Field(default="", description="FK to Matter")
    docket_entry_id: Optional[str] = Field(default=None, description="FK to DocketEntry, nullable")
    file_name: str = Field(default="", description="Original filename with extension (1-255 chars)")
    file_size_bytes: int = Field(default=0, ge=0, le=52428800, description="File size (0-52428800)")
    document_type: str = Field(default="other", description="Category of document")
    uploaded_by_attorney_id: str = Field(default="", description="FK to Attorney")
    uploaded_at: str = Field(default="", description="ISO 8601 upload timestamp")
    is_sealed: bool = Field(default=False, description="Whether document is under seal")


class CalendarEvent(BaseModel):
    """A calendar event on a matter."""
    event_id: str = Field(default="", description="Unique identifier prefixed evt_")
    matter_id: str = Field(default="", description="FK to Matter")
    title: str = Field(default="", description="Event title (1-500 chars)")
    event_type: str = Field(default="other", description="Type of event")
    start_datetime: str = Field(default="", description="ISO 8601 datetime")
    end_datetime: str = Field(default="", description="ISO 8601 datetime, after start")
    all_day: bool = Field(default=False, description="All-day event flag")
    location: str = Field(default="", description="Courtroom, address, or virtual link (max 500 chars)")
    court_room: Optional[str] = Field(default=None, description="Specific courtroom number (max 100 chars)")
    assigned_attorney_id: str = Field(default="", description="FK to Attorney")
    is_court_ordered: bool = Field(default=False, description="Whether set by court order")
    reminder_minutes_before: int = Field(default=60, ge=0, le=43200, description="Minutes before event to remind")
    status: str = Field(default="scheduled", description="scheduled, confirmed, completed, cancelled, rescheduled, continued")
    notes: str = Field(default="", description="Event notes (max 5000 chars)")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class TimeEntry(BaseModel):
    """A time entry recording billable work."""
    time_entry_id: str = Field(default="", description="Unique identifier prefixed tme_")
    matter_id: str = Field(default="", description="FK to Matter")
    attorney_id: str = Field(default="", description="FK to Attorney")
    date: str = Field(default="", description="ISO 8601 date work performed")
    description: str = Field(default="", description="Description of work (max 5000 chars)")
    quantity_seconds: int = Field(default=0, ge=1, le=86400, description="Duration in seconds (1-86400)")
    rate_cents: int = Field(default=0, ge=0, le=1000000, description="Billing rate in cents")
    calculated_amount_cents: int = Field(default=0, ge=0, description="Auto-calculated fee in cents")
    billable: bool = Field(default=True, description="Whether billable to client")
    is_billed: bool = Field(default=False, description="Whether included on an invoice")
    invoice_id: Optional[str] = Field(default=None, description="FK to Invoice, nullable")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class Expense(BaseModel):
    """An expense incurred on a matter."""
    expense_id: str = Field(default="", description="Unique identifier prefixed exp_")
    matter_id: str = Field(default="", description="FK to Matter")
    attorney_id: str = Field(default="", description="FK to Attorney who incurred")
    date: str = Field(default="", description="ISO 8601 date of expense")
    description: str = Field(default="", description="What the expense was for (max 2000 chars)")
    amount_cents: int = Field(default=0, ge=1, le=10000000, description="Cost in cents (1-10000000)")
    expense_type: str = Field(default="other", description="Category of expense")
    billable: bool = Field(default=True, description="Whether billable to client")
    is_billed: bool = Field(default=False, description="Whether on an invoice")
    invoice_id: Optional[str] = Field(default=None, description="FK to Invoice, nullable")


class Invoice(BaseModel):
    """An invoice for billing."""
    invoice_id: str = Field(default="", description="Unique identifier prefixed inv_")
    firm_id: str = Field(default="", description="FK to LawFirm")
    matter_id: str = Field(default="", description="FK to Matter")
    contact_id: str = Field(default="", description="FK to Contact (client)")
    invoice_number: str = Field(default="", description="Auto-generated INV-YYYY-NNNNNN")
    status: str = Field(default="draft", description="draft, pending, sent, partially_paid, paid, written_off, void")
    subtotal_cents: int = Field(default=0, ge=0, description="Sum of line items (>=0)")
    tax_cents: int = Field(default=0, ge=0, description="Tax amount (>=0)")
    total_cents: int = Field(default=0, ge=0, description="Subtotal + tax")
    balance_due_cents: int = Field(default=0, ge=0, description="Total minus payments")
    issued_date: Optional[str] = Field(default=None, description="ISO 8601 date when sent, nullable")
    due_date: Optional[str] = Field(default=None, description="ISO 8601 date due, nullable")
    paid_date: Optional[str] = Field(default=None, description="ISO 8601 date fully paid, nullable")
    notes: str = Field(default="", description="Invoice memo (max 2000 chars)")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class TrustAccount(BaseModel):
    """A trust (IOLTA) account."""
    trust_account_id: str = Field(default="", description="Unique identifier prefixed trs_")
    firm_id: str = Field(default="", description="FK to LawFirm")
    account_name: str = Field(default="", description="Bank account name (1-200 chars)")
    account_number_last_four: str = Field(default="", description="Last 4 digits of bank account")
    bank_name: str = Field(default="", description="Financial institution name (1-200 chars)")
    is_iolta: bool = Field(default=True, description="Whether this is an IOLTA account")
    current_balance_cents: int = Field(default=0, ge=0, description="Total trust balance in cents")
    designated_licensee_id: str = Field(default="", description="FK to Attorney (responsible)")
    status: str = Field(default="active", description="active, closed")
    last_reconciliation_date: Optional[str] = Field(default=None, description="ISO 8601 date of last reconciliation")
    created_at: str = Field(default="", description="ISO 8601 timestamp when opened")


class TrustTransaction(BaseModel):
    """A transaction on a trust account."""
    trust_transaction_id: str = Field(default="", description="Unique identifier prefixed trt_")
    trust_account_id: str = Field(default="", description="FK to TrustAccount")
    matter_id: Optional[str] = Field(default=None, description="FK to Matter, nullable")
    contact_id: str = Field(default="", description="FK to Contact (client)")
    transaction_type: str = Field(default="deposit", description="deposit, withdrawal, disbursement, transfer, interest, fee_reversal")
    amount_cents: int = Field(default=0, ge=0, description="Transaction amount (>0)")
    running_balance_cents: int = Field(default=0, ge=0, description="Balance after transaction (>=0)")
    description: str = Field(default="", description="Purpose of transaction (max 1000 chars)")
    transaction_date: str = Field(default="", description="ISO 8601 date")
    reference: Optional[str] = Field(default=None, description="Check number or reference (max 100 chars)")
    is_reconciled: bool = Field(default=False, description="Whether included in reconciliation")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class ConflictCheck(BaseModel):
    """A conflict-of-interest check."""
    conflict_check_id: str = Field(default="", description="Unique identifier prefixed cnf_")
    firm_id: str = Field(default="", description="FK to LawFirm")
    initiated_by_attorney_id: str = Field(default="", description="FK to Attorney who requested")
    search_terms: List[dict] = Field(default=[], description="List of search term dicts")
    status: str = Field(default="pending", description="pending, in_progress, completed, expired")
    result_summary: str = Field(default="no_conflicts", description="no_conflicts, potential_conflict_found, requires_review, error")
    potential_matches: List[dict] = Field(default=[], description="List of match dicts")
    conflict_status: str = Field(default="flagged", description="cleared, flagged, escalated, waived")
    resolved_by_attorney_id: Optional[str] = Field(default=None, description="FK to Attorney who resolved, nullable")
    resolution_notes: str = Field(default="", description="Notes on resolution (max 5000 chars)")
    expires_at: str = Field(default="", description="ISO 8601 datetime (3 days after creation)")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class Task(BaseModel):
    """A task on a matter."""
    task_id: str = Field(default="", description="Unique identifier prefixed tsk_")
    matter_id: str = Field(default="", description="FK to Matter")
    title: str = Field(default="", description="Task name (1-500 chars)")
    description: str = Field(default="", description="Detailed description (max 5000 chars)")
    priority: int = Field(default=3, ge=1, le=5, description="1 (highest) - 5 (lowest)")
    status: str = Field(default="not_started", description="not_started, in_progress, completed, cancelled, deferred")
    assignee_attorney_id: str = Field(default="", description="FK to Attorney")
    due_datetime: Optional[str] = Field(default=None, description="ISO 8601 datetime, nullable")
    completed_at: Optional[str] = Field(default=None, description="ISO 8601 datetime, nullable")
    is_deadline_critical: bool = Field(default=False, description="Whether court-ordered deadline")
    created_at: str = Field(default="", description="ISO 8601 timestamp")


class Court(BaseModel):
    """A court."""
    court_id: str = Field(default="", description="Unique identifier prefixed crt_")
    name: str = Field(default="", description="Full court name (1-300 chars)")
    court_type: str = Field(default="federal_district", description="Type of court")
    circuit: Optional[str] = Field(default=None, description="Federal circuit, nullable")
    district: Optional[str] = Field(default=None, description="District name, nullable")
    location: str = Field(default="", description="City, State (max 500 chars)")
    is_active: bool = Field(default=True, description="Whether court is operational")


class DocketProScenario(BaseModel):
    """Top-level scenario model holding the full DocketPro environment state."""
    current_time: str = Field(default="2025-01-01T00:00:00Z", description="Current time as an ISO-8601 string")

    # Sequential counters for ID generation
    next_firm_num: int = Field(default=1, ge=1)
    next_atty_num: int = Field(default=1, ge=1)
    next_contact_num: int = Field(default=1, ge=1)
    next_contact_role_num: int = Field(default=1, ge=1)
    next_matter_num: int = Field(default=1, ge=1)
    next_docket_num: int = Field(default=1, ge=1)
    next_doc_num: int = Field(default=1, ge=1)
    next_event_num: int = Field(default=1, ge=1)
    next_time_num: int = Field(default=1, ge=1)
    next_expense_num: int = Field(default=1, ge=1)
    next_invoice_num: int = Field(default=1, ge=1)
    next_trust_acct_num: int = Field(default=1, ge=1)
    next_trust_txn_num: int = Field(default=1, ge=1)
    next_conflict_num: int = Field(default=1, ge=1)
    next_task_num: int = Field(default=1, ge=1)
    next_court_num: int = Field(default=1, ge=1)

    # Per-firm per-year counters for display numbers and invoice numbers
    matter_seq: Dict[str, int] = Field(default={}, description="firm_id|year -> next sequence number")
    invoice_seq: Dict[str, int] = Field(default={}, description="firm_id|year -> next invoice seq number")

    # Data stores
    firms: Dict[str, LawFirm] = Field(default={}, description="Law firms by firm_id")
    attorneys: Dict[str, Attorney] = Field(default={}, description="Attorneys by attorney_id")
    contacts: Dict[str, Contact] = Field(default={}, description="Contacts by contact_id")
    contact_matter_roles: Dict[str, ContactMatterRole] = Field(default={}, description="ContactMatterRoles by id")
    matters: Dict[str, Matter] = Field(default={}, description="Matters by matter_id")
    docket_entries: Dict[str, DocketEntry] = Field(default={}, description="DocketEntries by docket_entry_id")
    documents: Dict[str, Document] = Field(default={}, description="Documents by document_id")
    calendar_events: Dict[str, CalendarEvent] = Field(default={}, description="CalendarEvents by event_id")
    time_entries: Dict[str, TimeEntry] = Field(default={}, description="TimeEntries by time_entry_id")
    expenses: Dict[str, Expense] = Field(default={}, description="Expenses by expense_id")
    invoices: Dict[str, Invoice] = Field(default={}, description="Invoices by invoice_id")
    trust_accounts: Dict[str, TrustAccount] = Field(default={}, description="TrustAccounts by trust_account_id")
    trust_transactions: Dict[str, TrustTransaction] = Field(default={}, description="TrustTransactions by trust_transaction_id")
    conflict_checks: Dict[str, ConflictCheck] = Field(default={}, description="ConflictChecks by conflict_check_id")
    tasks: Dict[str, Task] = Field(default={}, description="Tasks by task_id")
    courts: Dict[str, Court] = Field(default={}, description="Courts by court_id")

    # Internal ledger: trust_account_id -> contact_id -> balance_cents
    client_trust_ledger: Dict[str, Dict[str, int]] = Field(default={}, description="Per-client trust balances per account")


DATABASE_SCHEMA = [
    Address, LawFirm, Attorney, Contact, ContactMatterRole, Matter,
    DocketEntry, Document, CalendarEvent, TimeEntry, Expense, Invoice,
    TrustAccount, TrustTransaction, ConflictCheck, Task, Court,
    DocketProScenario
]


# ---------------------------------------------------------------------------
# ENVIRONMENT CLASS
# ---------------------------------------------------------------------------

class DocketPro:
    """Legal practice management and court e-filing platform."""

    def __init__(self, config: dict):
        self.config = DocketProScenario(**config)

    # ------------------------------------------------------------------ #
    #   HELPERS
    # ------------------------------------------------------------------ #

    def _now(self) -> str:
        return self.config.current_time

    def _today_date(self) -> str:
        """Extract YYYY-MM-DD from current_time."""
        return self.config.current_time[:10]

    def _current_year(self) -> str:
        return self.config.current_time[:4]

    def _current_year_short(self) -> str:
        return self.config.current_time[2:4]

    def _gen_id(self, prefix: str, counter_attr: str) -> str:
        num = getattr(self.config, counter_attr)
        setattr(self.config, counter_attr, num + 1)
        return f"{prefix}{num:06d}"

    def _get_firm(self, firm_id: str) -> LawFirm:
        if firm_id not in self.config.firms:
            raise ValueError(f"LawFirm {firm_id} not found")
        return self.config.firms[firm_id]

    def _get_attorney(self, attorney_id: str) -> Attorney:
        if attorney_id not in self.config.attorneys:
            raise ValueError(f"Attorney {attorney_id} not found")
        return self.config.attorneys[attorney_id]

    def _get_contact(self, contact_id: str) -> Contact:
        if contact_id not in self.config.contacts:
            raise ValueError(f"Contact {contact_id} not found")
        return self.config.contacts[contact_id]

    def _get_matter(self, matter_id: str) -> Matter:
        if matter_id not in self.config.matters:
            raise ValueError(f"Matter {matter_id} not found")
        return self.config.matters[matter_id]

    def _get_invoice(self, invoice_id: str) -> Invoice:
        if invoice_id not in self.config.invoices:
            raise ValueError(f"Invoice {invoice_id} not found")
        return self.config.invoices[invoice_id]

    def _get_trust_account(self, trust_account_id: str) -> TrustAccount:
        if trust_account_id not in self.config.trust_accounts:
            raise ValueError(f"TrustAccount {trust_account_id} not found")
        return self.config.trust_accounts[trust_account_id]

    def _get_conflict_check(self, conflict_check_id: str) -> ConflictCheck:
        if conflict_check_id not in self.config.conflict_checks:
            raise ValueError(f"ConflictCheck {conflict_check_id} not found")
        return self.config.conflict_checks[conflict_check_id]

    def _validate_ein(self, ein: str) -> bool:
        return bool(re.match(r'^\d{2}-\d{7}$', ein))

    def _validate_phone_e164(self, phone: str) -> bool:
        return bool(re.match(r'^\+[1-9]\d{1,14}$', phone))

    def _generate_matter_display_number(self, firm_id: str) -> str:
        year = self._current_year_short()
        key = f"{firm_id}|{year}"
        seq = self.config.matter_seq.get(key, 1)
        self.config.matter_seq[key] = seq + 1
        return f"{year}-{seq:05d}"

    def _generate_invoice_number(self, firm_id: str) -> str:
        year = self._current_year()
        key = f"{firm_id}|{year}"
        seq = self.config.invoice_seq.get(key, 1)
        if seq > 100000:
            raise ValueError("Invoice sequence exceeded maximum of 100,000 per year per firm")
        self.config.invoice_seq[key] = seq + 1
        return f"INV-{year}-{seq:06d}"

    def _client_ledger_balance(self, trust_account_id: str, contact_id: str) -> int:
        return self.config.client_trust_ledger.get(trust_account_id, {}).get(contact_id, 0)

    def _set_client_ledger(self, trust_account_id: str, contact_id: str, balance: int):
        if trust_account_id not in self.config.client_trust_ledger:
            self.config.client_trust_ledger[trust_account_id] = {}
        self.config.client_trust_ledger[trust_account_id][contact_id] = balance

    def _add_client_ledger(self, trust_account_id: str, contact_id: str, delta: int):
        current = self._client_ledger_balance(trust_account_id, contact_id)
        new_balance = current + delta
        if new_balance < 0:
            raise ValueError("Insufficient client trust balance")
        self._set_client_ledger(trust_account_id, contact_id, new_balance)

    def _sum_client_ledgers(self, trust_account_id: str) -> int:
        return sum(self.config.client_trust_ledger.get(trust_account_id, {}).values())

    def _attorney_belongs_to_firm(self, attorney_id: str, firm_id: str) -> bool:
        atty = self._get_attorney(attorney_id)
        return atty.firm_id == firm_id

    def _contact_belongs_to_firm(self, contact_id: str, firm_id: str) -> bool:
        cnt = self._get_contact(contact_id)
        return cnt.firm_id == firm_id

    def _matter_belongs_to_firm(self, matter_id: str, firm_id: str) -> bool:
        mat = self._get_matter(matter_id)
        return mat.firm_id == firm_id

    def _check_attorney_overlap(self, attorney_id: str, start_dt: str, end_dt: str) -> Optional[CalendarEvent]:
        """Check if attorney has any overlapping calendar event within 15 minutes."""
        for evt in self.config.calendar_events.values():
            if evt.assigned_attorney_id != attorney_id:
                continue
            if evt.status in ('cancelled', 'completed'):
                continue
            if evt.all_day:
                continue
            # Compare time windows with 15-minute grace buffer
            evt_start = self._parse_iso_datetime(evt.start_datetime)
            evt_end = self._parse_iso_datetime(evt.end_datetime)
            new_start = self._parse_iso_datetime(start_dt)
            new_end = self._parse_iso_datetime(end_dt)
            # Check if overlap within 15 min grace
            if new_start < (evt_end + timedelta(minutes=15)) and new_end > (evt_start - timedelta(minutes=15)):
                return evt
        return None

    def _parse_iso_datetime(self, dt_str: str) -> datetime:
        """Parse ISO 8601 datetime string, handling Z suffix."""
        if dt_str.endswith('Z'):
            dt_str = dt_str[:-1] + '+00:00'
        return datetime.fromisoformat(dt_str)

    def _days_between(self, date1: str, date2: str) -> int:
        d1 = datetime.fromisoformat(date1[:10])
        d2 = datetime.fromisoformat(date2[:10])
        return abs((d2 - d1).days)

    def _seconds_diff(self, dt1: str, dt2: str) -> int:
        d1 = self._parse_iso_datetime(dt1)
        d2 = self._parse_iso_datetime(dt2)
        return int(abs((d2 - d1).total_seconds()))

    def _matter_docket_counter(self, matter_id: str) -> int:
        """Get next docket entry number for a matter."""
        entries = [e for e in self.config.docket_entries.values() if e.matter_id == matter_id]
        if not entries:
            return 1
        return max(e.entry_number for e in entries) + 1

    def _get_firm_trust_accounts(self, firm_id: str) -> List[TrustAccount]:
        return [ta for ta in self.config.trust_accounts.values() if ta.firm_id == firm_id and ta.status == 'active']

    def _get_client_unbilled_time(self, matter_id: str) -> List[TimeEntry]:
        return [te for te in self.config.time_entries.values()
                if te.matter_id == matter_id and not te.is_billed and te.billable]

    def _get_client_unbilled_expenses(self, matter_id: str) -> List[Expense]:
        return [ex for ex in self.config.expenses.values()
                if ex.matter_id == matter_id and not ex.is_billed and ex.billable]

    def _has_unbilled_time(self, matter_id: str) -> bool:
        return any(te for te in self.config.time_entries.values()
                   if te.matter_id == matter_id and not te.is_billed)

    def _get_all_client_contact_ids(self, matter_id: str) -> set:
        """Return all contact IDs that are clients of the matter."""
        matter = self._get_matter(matter_id)
        client_ids = {matter.client_contact_id}
        for cmr in self.config.contact_matter_roles.values():
            if cmr.matter_id == matter_id and cmr.is_active and cmr.role == 'client':
                client_ids.add(cmr.contact_id)
        return client_ids

    def _has_outstanding_trust_balance(self, matter_id: str, firm_id: str) -> bool:
        """Check if any client on the matter has non-zero trust balance."""
        client_ids = self._get_all_client_contact_ids(matter_id)
        for ta in self._get_firm_trust_accounts(firm_id):
            for cid in client_ids:
                balance = self._client_ledger_balance(ta.trust_account_id, cid)
                if balance > 0:
                    return True
        return False

    def _get_conflict_check_for_matter(self, matter_id: str) -> Optional[ConflictCheck]:
        matter = self._get_matter(matter_id)
        if matter.conflict_check_id:
            return self._get_conflict_check(matter.conflict_check_id)
        return None

    def _is_conflict_check_valid(self, conflict_check_id: str) -> bool:
        cc = self._get_conflict_check(conflict_check_id)
        if cc.status == 'expired':
            return False
        now = self._parse_iso_datetime(self._now())
        expires = self._parse_iso_datetime(cc.expires_at)
        if now > expires:
            cc.status = 'expired'
            return False
        return cc.conflict_status in ('cleared', 'waived')

    def _check_pro_bono_partner_clearance(self, matter: Matter) -> bool:
        """For pro bono matters, check that a partner cleared the conflict check and it's not expired."""
        if matter.billing_method != 'pro_bono':
            return True
        if not matter.conflict_check_id:
            return False
        cc = self._get_conflict_check(matter.conflict_check_id)
        # Check expiry
        now = self._parse_iso_datetime(self._now())
        expires = self._parse_iso_datetime(cc.expires_at)
        if now > expires:
            cc.status = 'expired'
            return False
        if cc.conflict_status not in ('cleared', 'waived'):
            return False
        if not cc.resolved_by_attorney_id:
            return False
        resolving_atty = self._get_attorney(cc.resolved_by_attorney_id)
        return resolving_atty.role == 'partner'

    # ------------------------------------------------------------------ #
    #   TOOLS
    # ------------------------------------------------------------------ #

    @tool
    def create_law_firm(self, name: str, ein: str, phone: str, address: dict,
                        state_bar_id: str, practice_areas: list = []) -> dict:
        """Creates a new law firm.

        Args:
            name: Law firm legal name (1-200 chars, unique).
            ein: Employer Identification Number (XX-XXXXXXX).
            phone: Main phone in E.164 format.
            address: Physical address with line1, line2, city, state, postal_code, country.
            state_bar_id: State bar/regulator identifier.
            practice_areas: Areas of law practiced (max 20).

        Returns:
            LawFirm object as dictionary.
        """
        if len(name) < 1 or len(name) > 200:
            raise ValueError("Firm name must be 1-200 characters")
        for f in self.config.firms.values():
            if f.name == name:
                raise ValueError(f"Firm name '{name}' already exists")
        if not self._validate_ein(ein):
            raise ValueError("EIN must be in format XX-XXXXXXX")
        if not self._validate_phone_e164(phone):
            raise ValueError("Phone must be in E.164 format (e.g. +12125551234)")
        if len(practice_areas) > 20:
            raise ValueError("Practice areas max 20")

        firm_id = self._gen_id("frm_", "next_firm_num")
        addr = Address(**address) if address else Address()
        firm = LawFirm(
            firm_id=firm_id,
            name=name,
            ein=ein,
            phone=phone,
            address=addr,
            state_bar_id=state_bar_id,
            practice_areas=practice_areas,
            is_active=True
        )
        self.config.firms[firm_id] = firm
        return firm.model_dump()

    @tool
    def create_attorney(self, firm_id: str, first_name: str, last_name: str,
                        email: str, phone: str, bar_number: str, bar_state: str,
                        practice_areas: list = [], role: str = "associate") -> dict:
        """Creates an attorney at a firm.

        Args:
            firm_id: FK to LawFirm.
            first_name: Given name (1-100 chars).
            last_name: Family name (1-100 chars).
            email: Professional email (valid, max 512 chars).
            phone: Direct phone in E.164.
            bar_number: State bar license number (1-20 chars).
            bar_state: ISO 3166-2 state code.
            practice_areas: Practice specialties (max 10).
            role: Position: partner, associate, of_counsel, contract, paralegal.

        Returns:
            Attorney object as dictionary.
        """
        self._get_firm(firm_id)
        if len(first_name) < 1 or len(first_name) > 100:
            raise ValueError("First name must be 1-100 characters")
        if len(last_name) < 1 or len(last_name) > 100:
            raise ValueError("Last name must be 1-100 characters")
        if len(email) > 512 or '@' not in email:
            raise ValueError("Valid email required (max 512 chars)")
        if not self._validate_phone_e164(phone):
            raise ValueError("Phone must be in E.164 format")
        if len(bar_number) < 1 or len(bar_number) > 20:
            raise ValueError("Bar number must be 1-20 characters")
        if role not in ('partner', 'associate', 'of_counsel', 'contract', 'paralegal'):
            raise ValueError("Role must be partner, associate, of_counsel, contract, or paralegal")
        if len(practice_areas) > 10:
            raise ValueError("Practice areas max 10")

        # Uniqueness per state
        for a in self.config.attorneys.values():
            if a.bar_number == bar_number and a.bar_state == bar_state:
                raise ValueError(f"Bar number {bar_number} already exists in state {bar_state}")

        attorney_id = self._gen_id("atty_", "next_atty_num")
        atty = Attorney(
            attorney_id=attorney_id,
            firm_id=firm_id,
            first_name=first_name,
            last_name=last_name,
            email=email,
            phone=phone,
            bar_number=bar_number,
            bar_state=bar_state,
            practice_areas=practice_areas,
            role=role,
            is_active=True,
            created_at=self._now()
        )
        self.config.attorneys[attorney_id] = atty
        return atty.model_dump()

    @tool
    def update_attorney(self, attorney_id: str, phone: str = None, email: str = None,
                        practice_areas: list = None, role: str = None,
                        is_active: bool = None) -> dict:
        """Updates mutable attorney fields.

        Args:
            attorney_id: Attorney identifier.
            phone: Direct phone in E.164.
            email: Professional email.
            practice_areas: Practice specialties.
            role: Position.
            is_active: Whether actively practicing.

        Returns:
            Updated Attorney object as dictionary.
        """
        atty = self._get_attorney(attorney_id)
        if phone is not None:
            if not self._validate_phone_e164(phone):
                raise ValueError("Phone must be in E.164 format")
            atty.phone = phone
        if email is not None:
            if len(email) > 512 or '@' not in email:
                raise ValueError("Valid email required (max 512 chars)")
            atty.email = email
        if practice_areas is not None:
            if len(practice_areas) > 10:
                raise ValueError("Practice areas max 10")
            atty.practice_areas = practice_areas
        if role is not None:
            if role not in ('partner', 'associate', 'of_counsel', 'contract', 'paralegal'):
                raise ValueError("Invalid role")
            atty.role = role
        if is_active is not None:
            atty.is_active = is_active
        return atty.model_dump()

    @tool
    def list_attorneys(self, firm_id: str = None, practice_area: str = None,
                       is_active: bool = None, page: int = 1, per_page: int = 20) -> dict:
        """Paginated list of attorneys.

        Args:
            firm_id: Filter by firm.
            practice_area: Filter by practice area.
            is_active: Filter by active status.
            page: Page number (1-based).
            per_page: Items per page (max 100).

        Returns:
            Dictionary with items and pagination info.
        """
        results = list(self.config.attorneys.values())
        if firm_id:
            results = [a for a in results if a.firm_id == firm_id]
        if practice_area:
            results = [a for a in results if practice_area in a.practice_areas]
        if is_active is not None:
            results = [a for a in results if a.is_active == is_active]

        results.sort(key=lambda a: a.attorney_id)
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        items = [a.model_dump() for a in results[start:end]]
        return {"items": items, "total": total, "page": page, "per_page": per_page}

    @tool
    def create_contact(self, firm_id: str, type: str = "person",
                       first_name: str = None, last_name: str = None,
                       company_name: str = None, email: str = None,
                       phone: str = None, address: dict = None,
                       relationship_types: list = [], notes: str = "") -> dict:
        """Creates a person or company contact.

        Args:
            firm_id: FK to LawFirm.
            type: person or company.
            first_name: Given name (required if person).
            last_name: Family name (required if person).
            company_name: Organization name (required if company).
            email: Primary email.
            phone: Primary phone.
            address: Primary address.
            relationship_types: Roles this contact plays.
            notes: Freeform notes (max 5000 chars).

        Returns:
            Contact object as dictionary.
        """
        self._get_firm(firm_id)
        if type not in ('person', 'company'):
            raise ValueError("Type must be 'person' or 'company'")
        if type == 'person':
            if not first_name or not last_name:
                raise ValueError("First and last name required for person")
            if len(first_name) < 1 or len(first_name) > 100:
                raise ValueError("First name must be 1-100 chars")
            if len(last_name) < 1 or len(last_name) > 100:
                raise ValueError("Last name must be 1-100 chars")
        if type == 'company':
            if not company_name:
                raise ValueError("Company name required for company")
            if len(company_name) < 1 or len(company_name) > 200:
                raise ValueError("Company name must be 1-200 chars")
        if email and (len(email) > 512 or '@' not in email):
            raise ValueError("Valid email required (max 512 chars)")
        if phone and not self._validate_phone_e164(phone):
            raise ValueError("Phone must be in E.164 format")
        if len(notes) > 5000:
            raise ValueError("Notes max 5000 chars")

        contact_id = self._gen_id("cnt_", "next_contact_num")
        addr = Address(**(address or {}))
        cnt = Contact(
            contact_id=contact_id,
            firm_id=firm_id,
            type=type,
            first_name=first_name,
            last_name=last_name,
            company_name=company_name,
            email=email,
            phone=phone,
            address=addr,
            relationship_types=relationship_types,
            is_client='client' in relationship_types,
            is_opposing_party='opposing_party' in relationship_types,
            notes=notes,
            is_active=True,
            created_at=self._now()
        )
        self.config.contacts[contact_id] = cnt
        return cnt.model_dump()

    @tool
    def update_contact(self, contact_id: str, first_name: str = None,
                       last_name: str = None, email: str = None,
                       phone: str = None, address: dict = None,
                       notes: str = None) -> dict:
        """Updates mutable fields of a contact.

        Args:
            contact_id: Contact identifier.
            first_name: Given name.
            last_name: Family name.
            email: Primary email.
            phone: Primary phone.
            address: Primary address.
            notes: Freeform notes.

        Returns:
            Updated Contact object as dictionary.
        """
        cnt = self._get_contact(contact_id)
        if first_name is not None:
            if len(first_name) < 1 or len(first_name) > 100:
                raise ValueError("First name must be 1-100 chars")
            cnt.first_name = first_name
        if last_name is not None:
            if len(last_name) < 1 or len(last_name) > 100:
                raise ValueError("Last name must be 1-100 chars")
            cnt.last_name = last_name
        if email is not None:
            if len(email) > 512 or '@' not in email:
                raise ValueError("Valid email required (max 512 chars)")
            cnt.email = email
        if phone is not None:
            if not self._validate_phone_e164(phone):
                raise ValueError("Phone must be in E.164 format")
            cnt.phone = phone
        if address is not None:
            cnt.address = Address(**address)
        if notes is not None:
            if len(notes) > 5000:
                raise ValueError("Notes max 5000 chars")
            cnt.notes = notes
        return cnt.model_dump()

    @tool
    def search_contacts(self, firm_id: str, query: str, page: int = 1, per_page: int = 20) -> dict:
        """Full-text search across name, company_name, email, phone.

        Args:
            firm_id: Firm scope.
            query: Search query.
            page: Page number.
            per_page: Items per page (max 100).

        Returns:
            Dictionary with items and pagination info.
        """
        results = []
        q = query.lower()
        for c in self.config.contacts.values():
            if c.firm_id != firm_id:
                continue
            if (c.first_name and q in c.first_name.lower()) or \
               (c.last_name and q in c.last_name.lower()) or \
               (c.company_name and q in c.company_name.lower()) or \
               (c.email and q in c.email.lower()) or \
               (c.phone and q in c.phone.lower()):
                results.append(c)
        results.sort(key=lambda c: c.contact_id)
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        items = [c.model_dump() for c in results[start:end]]
        return {"items": items, "total": total, "page": page, "per_page": per_page}

    @tool
    def add_contact_to_matter(self, matter_id: str, contact_id: str,
                              role: str = "client", is_active: bool = True) -> dict:
        """Associates a contact with a matter in a specific role.

        Args:
            matter_id: Matter identifier.
            contact_id: Contact identifier.
            role: Role in matter (e.g., plaintiff, defendant, witness).
            is_active: Whether role is current.

        Returns:
            ContactMatterRole object as dictionary.
        """
        matter = self._get_matter(matter_id)
        cnt = self._get_contact(contact_id)
        # Validate contact belongs to same firm
        if cnt.firm_id != matter.firm_id:
            raise ValueError("Contact does not belong to the same firm as the matter")

        allowed_roles = ('client', 'plaintiff', 'defendant', 'third_party', 'witness',
                         'expert', 'judge', 'mediator', 'attorney_representing',
                         'co_counsel', 'guardian_ad_litem', 'insurance_adjuster', 'other')
        if role not in allowed_roles:
            raise ValueError(f"Role must be one of {allowed_roles}")

        # Check duplicate
        for cmr in self.config.contact_matter_roles.values():
            if cmr.matter_id == matter_id and cmr.contact_id == contact_id and cmr.role == role and cmr.is_active:
                raise ValueError(f"Contact {contact_id} already has role '{role}' on matter {matter_id}")

        role_id = self._gen_id("cmr_", "next_contact_role_num")
        cmr = ContactMatterRole(
            contact_matter_role_id=role_id,
            matter_id=matter_id,
            contact_id=contact_id,
            role=role,
            is_active=is_active
        )
        self.config.contact_matter_roles[role_id] = cmr
        return cmr.model_dump()

    @tool
    def remove_contact_from_matter(self, contact_matter_role_id: str) -> dict:
        """Removes a contact-role association from a matter (soft-delete).

        Args:
            contact_matter_role_id: Role association identifier.

        Returns:
            Success message.
        """
        if contact_matter_role_id not in self.config.contact_matter_roles:
            raise ValueError(f"ContactMatterRole {contact_matter_role_id} not found")
        self.config.contact_matter_roles[contact_matter_role_id].is_active = False
        return {"success": True, "contact_matter_role_id": contact_matter_role_id}

    @tool
    def list_matter_contacts(self, matter_id: str, page: int = 1, per_page: int = 20) -> dict:
        """Lists contacts with their roles for a given matter.

        Args:
            matter_id: Matter identifier.
            page: Page number.
            per_page: Items per page.

        Returns:
            Dictionary with items and pagination info.
        """
        results = [cmr for cmr in self.config.contact_matter_roles.values()
                   if cmr.matter_id == matter_id and cmr.is_active]
        results.sort(key=lambda r: r.contact_matter_role_id)
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        items = [r.model_dump() for r in results[start:end]]
        return {"items": items, "total": total, "page": page, "per_page": per_page}

    @tool
    def create_matter(self, firm_id: str, title: str, type: str = "other",
                      lead_attorney_id: str = "", client_contact_id: str = "",
                      opposing_party_contact_ids: list = [],
                      billing_method: str = "hourly", hourly_rate_cents: int = 0,
                      court_id: str = None, case_number: str = None,
                      statute_of_limitations_date: str = None,
                      notes: str = "") -> dict:
        """Creates a new matter in intake status.

        Args:
            firm_id: Owning firm.
            title: Matter title (1-500 chars).
            type: Practice area category.
            lead_attorney_id: FK to Attorney.
            client_contact_id: FK to Contact (primary client).
            opposing_party_contact_ids: FK to Contact list.
            billing_method: Fee arrangement.
            hourly_rate_cents: Default rate in cents.
            court_id: Court where filed.
            case_number: Court case number.
            statute_of_limitations_date: SOL deadline.
            notes: Internal case notes.

        Returns:
            Matter object as dictionary with conflict_check_id if created.
        """
        self._get_firm(firm_id)
        if len(title) < 1 or len(title) > 500:
            raise ValueError("Title must be 1-500 chars")
        valid_types = ('civil', 'criminal', 'family', 'corporate', 'immigration',
                       'real_estate', 'estate_planning', 'bankruptcy',
                       'intellectual_property', 'employment', 'personal_injury',
                       'appeals', 'other')
        if type not in valid_types:
            raise ValueError(f"Type must be one of {valid_types}")
        if billing_method not in ('hourly', 'flat_fee', 'contingency', 'retainer', 'pro_bono'):
            raise ValueError("Invalid billing method")
        if len(opposing_party_contact_ids) > 50:
            raise ValueError("Max 50 opposing parties")
        if len(notes) > 10000:
            raise ValueError("Notes max 10000 chars")

        # Validate references
        self._get_attorney(lead_attorney_id)
        if not self._attorney_belongs_to_firm(lead_attorney_id, firm_id):
            raise ValueError("Lead attorney does not belong to this firm")
        self._get_contact(client_contact_id)
        if not self._contact_belongs_to_firm(client_contact_id, firm_id):
            raise ValueError("Client contact does not belong to this firm")
        if court_id is not None and court_id not in self.config.courts:
            raise ValueError(f"Court {court_id} not found")
        for op_id in opposing_party_contact_ids:
            cnt = self._get_contact(op_id)
            if cnt.firm_id != firm_id:
                raise ValueError(f"Opposing party contact {op_id} does not belong to this firm")

        matter_id = self._gen_id("mat_", "next_matter_num")
        display_number = self._generate_matter_display_number(firm_id)

        # Determine billable_status from billing_method
        billable_status_map = {
            'hourly': 'billable',
            'flat_fee': 'billable',
            'contingency': 'billable',
            'retainer': 'billable',
            'pro_bono': 'pro_bono'
        }

        matter = Matter(
            matter_id=matter_id,
            firm_id=firm_id,
            display_number=display_number,
            title=title,
            type=type,
            status='intake',
            open_date=self._today_date(),
            lead_attorney_id=lead_attorney_id,
            client_contact_id=client_contact_id,
            opposing_party_contact_ids=opposing_party_contact_ids,
            billing_method=billing_method,
            hourly_rate_cents=hourly_rate_cents,
            billable_status=billable_status_map.get(billing_method, 'billable'),
            is_conflict_cleared=False,
            court_id=court_id,
            case_number=case_number,
            statute_of_limitations_date=statute_of_limitations_date,
            notes=notes,
            is_confidential=False
        )
        self.config.matters[matter_id] = matter

        # Auto-run conflict check
        conflict_check = self._auto_conflict_check(firm_id, lead_attorney_id, client_contact_id,
                                                    opposing_party_contact_ids)
        matter.conflict_check_id = conflict_check.conflict_check_id

        return matter.model_dump()

    def _auto_conflict_check(self, firm_id: str, attorney_id: str,
                              client_contact_id: str, opposing_contact_ids: list) -> ConflictCheck:
        """Auto-run a conflict check on matter creation."""
        search_terms = []
        client = self._get_contact(client_contact_id)
        if client.type == 'person':
            search_terms.append({
                "type": "person",
                "first_name": client.first_name,
                "last_name": client.last_name,
                "value": None
            })
        else:
            search_terms.append({
                "type": "company",
                "company_name": client.company_name,
                "value": None
            })
        for op_id in opposing_contact_ids:
            op = self._get_contact(op_id)
            if op.type == 'person':
                search_terms.append({
                    "type": "person",
                    "first_name": op.first_name,
                    "last_name": op.last_name,
                    "value": None
                })
            else:
                search_terms.append({
                    "type": "company",
                    "company_name": op.company_name,
                    "value": None
                })

        cc_id = self._gen_id("cnf_", "next_conflict_num")
        now = self._parse_iso_datetime(self._now())
        expires_at = (now + timedelta(days=3)).isoformat()

        cc = ConflictCheck(
            conflict_check_id=cc_id,
            firm_id=firm_id,
            initiated_by_attorney_id=attorney_id,
            search_terms=search_terms,
            status="completed",
            result_summary="no_conflicts",
            potential_matches=[],
            conflict_status="flagged",
            expires_at=expires_at,
            created_at=self._now()
        )
        self.config.conflict_checks[cc_id] = cc
        return cc

    @tool
    def get_matter(self, matter_id: str) -> dict:
        """Returns full Matter with summary counts.

        Args:
            matter_id: Matter identifier.

        Returns:
            Matter object with summary counts.
        """
        matter = self._get_matter(matter_id)
        result = matter.model_dump()
        # Summary counts
        result["docket_entry_count"] = len([e for e in self.config.docket_entries.values() if e.matter_id == matter_id])
        result["document_count"] = len([d for d in self.config.documents.values() if d.matter_id == matter_id])
        result["time_entry_count"] = len([t for t in self.config.time_entries.values() if t.matter_id == matter_id])
        result["calendar_event_count"] = len([e for e in self.config.calendar_events.values() if e.matter_id == matter_id])
        result["task_count"] = len([t for t in self.config.tasks.values() if t.matter_id == matter_id])

        # Trust balance across all clients on the matter
        trust_balance = 0
        client_ids = self._get_all_client_contact_ids(matter_id)
        for ta in self._get_firm_trust_accounts(matter.firm_id):
            for cid in client_ids:
                trust_balance += self._client_ledger_balance(ta.trust_account_id, cid)
        result["trust_balance_cents"] = trust_balance

        return result

    @tool
    def update_matter_status(self, matter_id: str, status: str, close_date: str = None, reason: str = None) -> dict:
        """Transitions matter status per state machine.

        Args:
            matter_id: Target matter.
            status: New status: intake, active, pending, stayed, closed, archived.
            close_date: Required if status=closed (ISO 8601 date).
            reason: Required if reopening (closed -> active).

        Returns:
            Updated Matter object as dictionary.
        """
        matter = self._get_matter(matter_id)
        old_status = matter.status
        new_status = status

        valid_statuses = ('intake', 'active', 'pending', 'stayed', 'closed', 'archived')
        if new_status not in valid_statuses:
            raise ValueError(f"Invalid status: {new_status}")

        # Allowed transitions
        allowed = {
            'intake': ['active', 'closed', 'archived'],
            'active': ['pending', 'stayed', 'closed', 'archived'],
            'pending': ['active', 'closed', 'archived'],
            'stayed': ['active', 'closed', 'archived'],
            'closed': ['active', 'archived'],
            'archived': []
        }
        if new_status not in allowed.get(old_status, []):
            raise ValueError(f"Cannot transition from {old_status} to {new_status}")

        # --- Rules ---

        # intake -> active: conflict check must be cleared/waived and not expired
        if old_status == 'intake' and new_status == 'active':
            cc = self._get_conflict_check_for_matter(matter_id)
            if not cc:
                raise ValueError("No conflict check exists; cannot activate matter")
            # Check expiry first (updates status if passed)
            now = self._parse_iso_datetime(self._now())
            expires = self._parse_iso_datetime(cc.expires_at)
            if now > expires:
                cc.status = 'expired'
                raise ValueError("Conflict check has expired; run a new check before activating")
            if cc.conflict_status not in ('cleared', 'waived'):
                raise ValueError("Conflict check must be cleared or waived before activating matter")
            matter.is_conflict_cleared = True

            # Pro bono: partner-level attorney must have resolved conflict check
            if matter.billing_method == 'pro_bono':
                if not self._check_pro_bono_partner_clearance(matter):
                    raise ValueError("Pro bono matters require a partner-level attorney to resolve the conflict check")

        # active -> closed: no unbilled time
        if old_status == 'active' and new_status == 'closed':
            if self._has_unbilled_time(matter_id):
                raise ValueError("Cannot close matter: there are unbilled time entries")
            # active -> closed: no outstanding trust balance
            if self._has_outstanding_trust_balance(matter_id, matter.firm_id):
                raise ValueError("Cannot close matter: client has outstanding trust balance")
            if not close_date:
                raise ValueError("close_date required when closing matter")
            matter.close_date = close_date

        # closed -> active: within 90 days, requires reason
        if old_status == 'closed' and new_status == 'active':
            if not matter.close_date:
                raise ValueError("No close_date recorded")
            days_since_close = self._days_between(self._today_date(), matter.close_date)
            if days_since_close > 90:
                raise ValueError("Cannot reopen: more than 90 days since closure")
            if not reason or not reason.strip():
                raise ValueError("A reason is required when reopening a matter")

        # delete/archive checks - soft archive
        if new_status == 'archived':
            if self._has_unbilled_time(matter_id):
                raise ValueError("Cannot archive matter: there are unbilled time entries")
            if self._has_outstanding_trust_balance(matter_id, matter.firm_id):
                raise ValueError("Cannot archive matter: client has outstanding trust balance")

        # Pro bono can't leave intake unless partner cleared conflict
        if matter.billing_method == 'pro_bono' and old_status == 'intake' and new_status != 'intake':
            if not self._check_pro_bono_partner_clearance(matter):
                raise ValueError("Pro bono matters require a partner-level attorney to resolve the conflict check before leaving intake")

        matter.status = new_status
        return matter.model_dump()

    @tool
    def delete_matter(self, matter_id: str) -> dict:
        """Soft-deletes (archives) a matter.

        Args:
            matter_id: Matter identifier.

        Returns:
            Success message.
        """
        return self.update_matter_status(matter_id, "archived")

    @tool
    def list_matters(self, firm_id: str = None, status: str = None, type: str = None,
                     lead_attorney_id: str = None, client_contact_id: str = None,
                     open_date_from: str = None, open_date_to: str = None,
                     page: int = 1, per_page: int = 20) -> dict:
        """Paginated list with filters.

        Args:
            firm_id: Filter by firm.
            status: Filter by status.
            type: Filter by practice area.
            lead_attorney_id: Filter by lead attorney.
            client_contact_id: Filter by client.
            open_date_from: Open date start (ISO 8601).
            open_date_to: Open date end (ISO 8601).
            page: Page number.
            per_page: Items per page.

        Returns:
            Dictionary with items and pagination info.
        """
        results = list(self.config.matters.values())
        if firm_id:
            results = [m for m in results if m.firm_id == firm_id]
        if status:
            results = [m for m in results if m.status == status]
        if type:
            results = [m for m in results if m.type == type]
        if lead_attorney_id:
            results = [m for m in results if m.lead_attorney_id == lead_attorney_id]
        if client_contact_id:
            results = [m for m in results if m.client_contact_id == client_contact_id]
        if open_date_from:
            results = [m for m in results if m.open_date >= open_date_from]
        if open_date_to:
            results = [m for m in results if m.open_date <= open_date_to]

        results.sort(key=lambda m: m.display_number)
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        items = [m.model_dump() for m in results[start:end]]
        return {"items": items, "total": total, "page": page, "per_page": per_page}

    @tool
    def create_docket_entry(self, matter_id: str, entry_date: str, entry_type: str = "filing",
                            title: str = "", filed_by: str = "",
                            filed_by_contact_id: str = None, text: str = "",
                            is_sealed: bool = False) -> dict:
        """Adds a docket entry to a matter.

        Args:
            matter_id: Parent matter.
            entry_date: ISO 8601 date.
            entry_type: Type of docket entry.
            title: Entry description (1-500 chars).
            filed_by: Filer name (1-200 chars).
            filed_by_contact_id: FK to Contact, nullable.
            text: Free text (max 10000 chars).
            is_sealed: Sealed flag.

        Returns:
            DocketEntry object as dictionary.
        """
        matter = self._get_matter(matter_id)

        # Matter status constraint for docket entries
        if matter.status in ('closed', 'archived'):
            raise ValueError(f"Cannot add docket entry to matter in '{matter.status}' status")
        if matter.status == 'stayed' and entry_type != 'order':
            raise ValueError("Only 'order' entry type allowed when matter is stayed")
        if matter.status not in ('active', 'pending', 'stayed'):
            raise ValueError(f"Cannot add docket entry to matter in '{matter.status}' status")

        valid_types = ('complaint', 'answer', 'motion', 'order', 'notice', 'discovery',
                       'stipulation', 'judgment', 'appeal', 'filing', 'minute_entry', 'other')
        if entry_type not in valid_types:
            raise ValueError(f"Entry type must be one of {valid_types}")

        if len(title) > 500:
            raise ValueError("Title max 500 chars")
        if len(filed_by) > 200:
            raise ValueError("Filed by max 200 chars")
        if len(text) > 10000:
            raise ValueError("Text max 10000 chars")

        entry_number = self._matter_docket_counter(matter_id)
        dkt_id = self._gen_id("dkt_", "next_docket_num")

        entry = DocketEntry(
            docket_entry_id=dkt_id,
            matter_id=matter_id,
            entry_number=entry_number,
            entry_date=entry_date,
            entry_type=entry_type,
            title=title,
            filed_by=filed_by,
            filed_by_contact_id=filed_by_contact_id,
            text=text,
            is_sealed=is_sealed,
            created_at=self._now()
        )
        self.config.docket_entries[dkt_id] = entry
        return entry.model_dump()

    @tool
    def list_docket_entries(self, matter_id: str, entry_type: str = None,
                            date_from: str = None, date_to: str = None,
                            page: int = 1, per_page: int = 20) -> dict:
        """Paginated, chronological list for a matter.

        Args:
            matter_id: Matter identifier.
            entry_type: Filter by entry type.
            date_from: Start date.
            date_to: End date.
            page: Page number.
            per_page: Items per page.

        Returns:
            Dictionary with items and pagination info.
        """
        results = [e for e in self.config.docket_entries.values() if e.matter_id == matter_id]
        if entry_type:
            results = [e for e in results if e.entry_type == entry_type]
        if date_from:
            results = [e for e in results if e.entry_date >= date_from]
        if date_to:
            results = [e for e in results if e.entry_date <= date_to]

        results.sort(key=lambda e: (e.entry_date, e.entry_number))
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        items = [e.model_dump() for e in results[start:end]]
        return {"items": items, "total": total, "page": page, "per_page": per_page}

    @tool
    def upload_document(self, matter_id: str, docket_entry_id: str = None,
                        file_name: str = "", file_size_bytes: int = 0,
                        document_type: str = "other",
                        uploaded_by_attorney_id: str = "",
                        is_sealed: bool = False) -> dict:
        """Uploads a document to a matter.

        Args:
            matter_id: Parent matter.
            docket_entry_id: Associated docket entry, nullable.
            file_name: Original filename with extension.
            file_size_bytes: File size in bytes.
            document_type: Category of document.
            uploaded_by_attorney_id: FK to Attorney.
            is_sealed: Sealed flag.

        Returns:
            Document object as dictionary.
        """
        matter = self._get_matter(matter_id)
        if file_size_bytes > 52428800:
            raise ValueError("File size exceeds maximum of 50 MB (52428800 bytes)")
        if len(file_name) < 1 or len(file_name) > 255:
            raise ValueError("File name must be 1-255 chars")
        atty = self._get_attorney(uploaded_by_attorney_id)
        if atty.firm_id != matter.firm_id:
            raise ValueError("Uploading attorney does not belong to the matter's firm")
        if docket_entry_id and docket_entry_id not in self.config.docket_entries:
            raise ValueError(f"DocketEntry {docket_entry_id} not found")

        valid_doc_types = ('pleading', 'motion', 'order', 'brief', 'exhibit',
                           'correspondence', 'discovery', 'contract', 'will',
                           'evidence', 'other')
        if document_type not in valid_doc_types:
            raise ValueError(f"Document type must be one of {valid_doc_types}")

        doc_id = self._gen_id("doc_", "next_doc_num")
        doc = Document(
            document_id=doc_id,
            matter_id=matter_id,
            docket_entry_id=docket_entry_id,
            file_name=file_name,
            file_size_bytes=file_size_bytes,
            document_type=document_type,
            uploaded_by_attorney_id=uploaded_by_attorney_id,
            uploaded_at=self._now(),
            is_sealed=is_sealed
        )
        self.config.documents[doc_id] = doc
        return doc.model_dump()

    @tool
    def list_documents(self, matter_id: str, document_type: str = None,
                       page: int = 1, per_page: int = 20) -> dict:
        """Paginated list for a matter.

        Args:
            matter_id: Matter identifier.
            document_type: Filter by document type.
            page: Page number.
            per_page: Items per page.

        Returns:
            Dictionary with items and pagination info.
        """
        results = [d for d in self.config.documents.values() if d.matter_id == matter_id]
        if document_type:
            results = [d for d in results if d.document_type == document_type]
        results.sort(key=lambda d: d.document_id)
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        items = [d.model_dump() for d in results[start:end]]
        return {"items": items, "total": total, "page": page, "per_page": per_page}

    @tool
    def create_calendar_event(self, matter_id: str, title: str,
                              event_type: str = "other",
                              start_datetime: str = "", end_datetime: str = "",
                              all_day: bool = False, location: str = "",
                              court_room: str = None,
                              assigned_attorney_id: str = "",
                              is_court_ordered: bool = False,
                              reminder_minutes_before: int = 60,
                              notes: str = "") -> dict:
        """Creates a calendar event on a matter.

        Args:
            matter_id: Associated matter.
            title: Event title (1-500 chars).
            event_type: Type of event.
            start_datetime: ISO 8601 datetime.
            end_datetime: ISO 8601 datetime, after start.
            all_day: All-day event flag.
            location: Courtroom, address, or link.
            court_room: Specific courtroom number.
            assigned_attorney_id: FK to Attorney.
            is_court_ordered: Whether set by court order.
            reminder_minutes_before: Minutes before to send reminder.
            notes: Event notes (max 5000 chars).

        Returns:
            CalendarEvent object as dictionary.
        """
        matter = self._get_matter(matter_id)
        if len(title) < 1 or len(title) > 500:
            raise ValueError("Title must be 1-500 chars")
        if not start_datetime or not end_datetime:
            raise ValueError("Start and end datetime required")
        if end_datetime <= start_datetime:
            raise ValueError("End datetime must be after start datetime")
        if reminder_minutes_before < 0 or reminder_minutes_before > 43200:
            raise ValueError("Reminder minutes must be 0-43200")
        if len(notes) > 5000:
            raise ValueError("Notes max 5000 chars")
        if len(location) > 500:
            raise ValueError("Location max 500 chars")

        valid_types = ('hearing', 'trial', 'mediation', 'deposition', 'conference',
                       'deadline', 'meeting', 'appointment', 'other')
        if event_type not in valid_types:
            raise ValueError(f"Event type must be one of {valid_types}")

        self._get_attorney(assigned_attorney_id)
        if not self._attorney_belongs_to_firm(assigned_attorney_id, matter.firm_id):
            raise ValueError("Attorney does not belong to the matter's firm")

        # Check: hearing/conference with court_room requires opposing counsel
        if event_type in ('hearing', 'conference') and court_room:
            # Check opposing counsel contacts on the matter
            opposing_counsel_roles = [cmr for cmr in self.config.contact_matter_roles.values()
                                      if cmr.matter_id == matter_id and cmr.is_active
                                      and cmr.role in ('attorney_representing', 'co_counsel')]
            # Also check matter's opposing_counsel_contact_ids
            if not matter.opposing_counsel_contact_ids and not opposing_counsel_roles:
                raise ValueError("Hearing/conference with courtroom requires opposing counsel contacts on the matter")

        # Attorney overlap check (not all_day)
        overlap_warning = None
        if not all_day:
            overlap_evt = self._check_attorney_overlap(assigned_attorney_id, start_datetime, end_datetime)
            if overlap_evt and not is_court_ordered:
                raise ValueError(f"Attorney has overlapping event {overlap_evt.event_id} on {overlap_evt.title}")
            if overlap_evt and is_court_ordered:
                overlap_warning = f"Attorney has overlapping event {overlap_evt.event_id} on {overlap_evt.title}"

        evt_id = self._gen_id("evt_", "next_event_num")
        evt = CalendarEvent(
            event_id=evt_id,
            matter_id=matter_id,
            title=title,
            event_type=event_type,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            all_day=all_day,
            location=location,
            court_room=court_room,
            assigned_attorney_id=assigned_attorney_id,
            is_court_ordered=is_court_ordered,
            reminder_minutes_before=reminder_minutes_before,
            status='scheduled',
            notes=notes,
            created_at=self._now()
        )
        self.config.calendar_events[evt_id] = evt
        result = evt.model_dump()
        if overlap_warning:
            result["warning"] = overlap_warning
        return result

    @tool
    def update_calendar_event_status(self, event_id: str, status: str,
                                     new_start_datetime: str = None,
                                     new_end_datetime: str = None) -> dict:
        """Transitions calendar event status.

        Args:
            event_id: Event identifier.
            status: New status: confirmed, completed, cancelled, rescheduled.
            new_start_datetime: Updated start if rescheduled.
            new_end_datetime: Updated end if rescheduled.

        Returns:
            Updated CalendarEvent object as dictionary.
        """
        if event_id not in self.config.calendar_events:
            raise ValueError(f"CalendarEvent {event_id} not found")
        evt = self.config.calendar_events[event_id]

        # Court-ordered events cannot be cancelled
        if evt.is_court_ordered and status == 'cancelled':
            raise ValueError("Court-ordered events cannot be cancelled")

        valid_transitions = {
            'scheduled': ['confirmed', 'cancelled'],
            'confirmed': ['completed', 'cancelled'],
            'completed': [],
            'cancelled': [],
            'rescheduled': ['confirmed', 'completed', 'cancelled']
        }

        # Allow any -> rescheduled, or scheduled/cancelled -> rescheduled
        if status == 'rescheduled':
            if not new_start_datetime or not new_end_datetime:
                raise ValueError("Rescheduling requires new start and end times")
            if new_end_datetime <= new_start_datetime:
                raise ValueError("End must be after start")
            evt.start_datetime = new_start_datetime
            evt.end_datetime = new_end_datetime
            evt.status = 'rescheduled'
        elif status in valid_transitions.get(evt.status, []):
            evt.status = status
        else:
            raise ValueError(f"Cannot transition from {evt.status} to {status}")

        return evt.model_dump()

    @tool
    def list_calendar_events(self, matter_id: str = None,
                             assigned_attorney_id: str = None,
                             date_from: str = None, date_to: str = None,
                             event_type: str = None, status: str = None,
                             page: int = 1, per_page: int = 20) -> dict:
        """Filtered list of calendar events.

        Args:
            matter_id: Filter by matter.
            assigned_attorney_id: Filter by attorney.
            date_from: Start date range.
            date_to: End date range.
            event_type: Filter by event type.
            status: Filter by status.
            page: Page number.
            per_page: Items per page.

        Returns:
            Dictionary with items and pagination info.
        """
        results = list(self.config.calendar_events.values())
        if matter_id:
            results = [e for e in results if e.matter_id == matter_id]
        if assigned_attorney_id:
            results = [e for e in results if e.assigned_attorney_id == assigned_attorney_id]
        if date_from:
            results = [e for e in results if e.start_datetime >= date_from]
        if date_to:
            results = [e for e in results if e.start_datetime <= date_to]
        if event_type:
            results = [e for e in results if e.event_type == event_type]
        if status:
            results = [e for e in results if e.status == status]

        results.sort(key=lambda e: e.start_datetime)
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        items = [e.model_dump() for e in results[start:end]]
        return {"items": items, "total": total, "page": page, "per_page": per_page}

    @tool
    def create_time_entry(self, matter_id: str, attorney_id: str, date: str,
                          description: str = "", quantity_seconds: int = 0,
                          rate_cents: int = 0, billable: bool = True) -> dict:
        """Records billable/non-billable time.

        Args:
            matter_id: Associated matter.
            attorney_id: FK to Attorney.
            date: ISO 8601 date work performed.
            description: Description of work (max 5000 chars).
            quantity_seconds: Duration in seconds (1-86400).
            rate_cents: Billing rate in cents (0-1000000).
            billable: Whether billable to client.

        Returns:
            TimeEntry object as dictionary.
        """
        matter = self._get_matter(matter_id)
        atty = self._get_attorney(attorney_id)

        # Attorney must belong to same firm
        if atty.firm_id != matter.firm_id:
            raise ValueError("Attorney does not belong to the same firm as the matter")

        # Attorney must be active
        if not atty.is_active:
            raise ValueError("Cannot create time entry for inactive attorney")

        if quantity_seconds < 1 or quantity_seconds > 86400:
            raise ValueError("Quantity seconds must be between 1 and 86400")
        if rate_cents < 0 or rate_cents > 1000000:
            raise ValueError("Rate cents must be between 0 and 1000000")
        if len(description) > 5000:
            raise ValueError("Description max 5000 chars")

        # Per-attorney per-day limit of 86400 seconds billable
        if billable:
            total_billable_for_day = sum(
                te.quantity_seconds for te in self.config.time_entries.values()
                if te.attorney_id == attorney_id and te.date == date and te.billable
            )
            if total_billable_for_day + quantity_seconds > 86400:
                raise ValueError("Total billable time for this attorney on this date would exceed 86400 seconds")

        # Auto-calculate amount: quantity_seconds * rate_cents / 3600 (integer division)
        calculated_amount_cents = (quantity_seconds * rate_cents) // 3600

        tme_id = self._gen_id("tme_", "next_time_num")
        te = TimeEntry(
            time_entry_id=tme_id,
            matter_id=matter_id,
            attorney_id=attorney_id,
            date=date,
            description=description,
            quantity_seconds=quantity_seconds,
            rate_cents=rate_cents,
            calculated_amount_cents=calculated_amount_cents,
            billable=billable,
            is_billed=False,
            created_at=self._now()
        )
        self.config.time_entries[tme_id] = te
        return te.model_dump()

    @tool
    def create_expense(self, matter_id: str, attorney_id: str, date: str,
                       description: str = "", amount_cents: int = 0,
                       expense_type: str = "other", billable: bool = True) -> dict:
        """Records an expense on a matter.

        Args:
            matter_id: Associated matter.
            attorney_id: FK to Attorney who incurred.
            date: ISO 8601 date.
            description: What the expense was for (max 2000 chars).
            amount_cents: Cost in cents (1-10000000).
            expense_type: Category of expense.
            billable: Whether billable to client.

        Returns:
            Expense object as dictionary.
        """
        self._get_matter(matter_id)
        self._get_attorney(attorney_id)
        if amount_cents < 1 or amount_cents > 10000000:
            raise ValueError("Amount cents must be between 1 and 10000000")
        if len(description) > 2000:
            raise ValueError("Description max 2000 chars")

        valid_types = ('filing_fee', 'service_fee', 'travel', 'copying', 'postage',
                       'expert_witness', 'court_reporter', 'investigation', 'other')
        if expense_type not in valid_types:
            raise ValueError(f"Expense type must be one of {valid_types}")

        exp_id = self._gen_id("exp_", "next_expense_num")
        exp = Expense(
            expense_id=exp_id,
            matter_id=matter_id,
            attorney_id=attorney_id,
            date=date,
            description=description,
            amount_cents=amount_cents,
            expense_type=expense_type,
            billable=billable,
            is_billed=False
        )
        self.config.expenses[exp_id] = exp
        return exp.model_dump()

    @tool
    def list_matter_time_entries(self, matter_id: str, billable: bool = None,
                                 is_billed: bool = None,
                                 page: int = 1, per_page: int = 20) -> dict:
        """Lists all time entries for a matter.

        Args:
            matter_id: Matter identifier.
            billable: Filter by billable status.
            is_billed: Filter by billed status.
            page: Page number.
            per_page: Items per page.

        Returns:
            Dictionary with items and pagination info.
        """
        results = [te for te in self.config.time_entries.values() if te.matter_id == matter_id]
        if billable is not None:
            results = [te for te in results if te.billable == billable]
        if is_billed is not None:
            results = [te for te in results if te.is_billed == is_billed]

        results.sort(key=lambda te: te.date)
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        items = [te.model_dump() for te in results[start:end]]
        return {"items": items, "total": total, "page": page, "per_page": per_page}

    @tool
    def generate_invoice(self, matter_id: str,
                         include_time_entries_from: str = None,
                         include_time_entries_to: str = None,
                         notes: str = "") -> dict:
        """Generates an invoice from unbilled TimeEntries and Expenses.

        Args:
            matter_id: Matter to bill.
            include_time_entries_from: Start date for time entries (ISO 8601).
            include_time_entries_to: End date for time entries.
            notes: Invoice memo (max 2000 chars).

        Returns:
            Invoice object as dictionary.
        """
        matter = self._get_matter(matter_id)
        if len(notes) > 2000:
            raise ValueError("Notes max 2000 chars")

        # Collect unbilled billable time entries
        time_entries = [te for te in self.config.time_entries.values()
                        if te.matter_id == matter_id and not te.is_billed and te.billable]
        expenses = [ex for ex in self.config.expenses.values()
                    if ex.matter_id == matter_id and not ex.is_billed and ex.billable]

        if include_time_entries_from:
            time_entries = [te for te in time_entries if te.date >= include_time_entries_from]
        if include_time_entries_to:
            time_entries = [te for te in time_entries if te.date <= include_time_entries_to]

        if not time_entries and not expenses:
            raise ValueError("No unbilled billable items found for this matter")

        subtotal_cents = sum(te.calculated_amount_cents for te in time_entries) + \
                         sum(ex.amount_cents for ex in expenses)
        total_cents = subtotal_cents
        balance_due_cents = total_cents

        inv_id = self._gen_id("inv_", "next_invoice_num")
        inv_number = self._generate_invoice_number(matter.firm_id)

        inv = Invoice(
            invoice_id=inv_id,
            firm_id=matter.firm_id,
            matter_id=matter_id,
            contact_id=matter.client_contact_id,
            invoice_number=inv_number,
            status='draft',
            subtotal_cents=subtotal_cents,
            tax_cents=0,
            total_cents=total_cents,
            balance_due_cents=balance_due_cents,
            notes=notes,
            created_at=self._now()
        )
        self.config.invoices[inv_id] = inv

        # Mark time entries and expenses as billed
        for te in time_entries:
            te.is_billed = True
            te.invoice_id = inv_id
        for ex in expenses:
            ex.is_billed = True
            ex.invoice_id = inv_id

        return inv.model_dump()

    @tool
    def send_invoice(self, invoice_id: str, due_date: str = None) -> dict:
        """Transitions invoice from draft to sent.

        Args:
            invoice_id: Invoice identifier.
            due_date: ISO 8601 date for payment due.

        Returns:
            Updated Invoice object as dictionary.
        """
        inv = self._get_invoice(invoice_id)
        if inv.status != 'draft':
            raise ValueError(f"Cannot send invoice in '{inv.status}' status")
        inv.status = 'sent'
        inv.issued_date = self._today_date()
        if due_date:
            inv.due_date = due_date
        return inv.model_dump()

    @tool
    def record_invoice_payment(self, invoice_id: str, amount_cents: int,
                               payment_date: str = None) -> dict:
        """Records a payment on an invoice.

        Args:
            invoice_id: Invoice identifier.
            amount_cents: Payment amount in cents.
            payment_date: ISO 8601 date.

        Returns:
            Updated Invoice object as dictionary.
        """
        inv = self._get_invoice(invoice_id)
        if inv.status in ('paid', 'void'):
            raise ValueError(f"Cannot record payment on invoice in '{inv.status}' status")

        if amount_cents <= 0:
            raise ValueError("Payment amount must be positive")

        new_balance = inv.balance_due_cents - amount_cents
        if new_balance < 0:
            raise ValueError("Payment exceeds balance due")

        inv.balance_due_cents = new_balance
        if new_balance == 0:
            inv.status = 'paid'
            inv.paid_date = payment_date or self._today_date()
        else:
            inv.status = 'partially_paid'
            if payment_date:
                # store first payment date? just update
                pass

        return inv.model_dump()

    @tool
    def void_invoice(self, invoice_id: str, reason: str = "") -> dict:
        """Voids an invoice. Reverts time/expense billed status.

        Args:
            invoice_id: Invoice identifier.
            reason: Reason for voiding (max 2000 chars).

        Returns:
            Success message.
        """
        inv = self._get_invoice(invoice_id)
        if inv.status == 'void':
            raise ValueError("Invoice is already void")
        if len(reason) > 2000:
            raise ValueError("Reason max 2000 chars")

        # Revert all associated time entries
        for te in self.config.time_entries.values():
            if te.invoice_id == invoice_id:
                te.is_billed = False
                te.invoice_id = None
        # Revert all associated expenses
        for ex in self.config.expenses.values():
            if ex.invoice_id == invoice_id:
                ex.is_billed = False
                ex.invoice_id = None

        inv.status = 'void'
        return {"success": True, "invoice_id": invoice_id, "reason": reason}

    @tool
    def create_trust_account(self, firm_id: str, account_name: str,
                             account_number_last_four: str, bank_name: str,
                             designated_licensee_id: str) -> dict:
        """Creates an IOLTA trust account.

        Args:
            firm_id: Owning firm.
            account_name: Bank account name (1-200 chars).
            account_number_last_four: Last 4 digits.
            bank_name: Financial institution name.
            designated_licensee_id: FK to Attorney (responsible).

        Returns:
            TrustAccount object as dictionary.
        """
        self._get_firm(firm_id)
        if len(account_name) < 1 or len(account_name) > 200:
            raise ValueError("Account name must be 1-200 chars")
        if len(bank_name) < 1 or len(bank_name) > 200:
            raise ValueError("Bank name must be 1-200 chars")
        self._get_attorney(designated_licensee_id)
        if not self._attorney_belongs_to_firm(designated_licensee_id, firm_id):
            raise ValueError("Designated licensee does not belong to the firm")

        ta_id = self._gen_id("trs_", "next_trust_acct_num")
        ta = TrustAccount(
            trust_account_id=ta_id,
            firm_id=firm_id,
            account_name=account_name,
            account_number_last_four=account_number_last_four,
            bank_name=bank_name,
            is_iolta=True,
            current_balance_cents=0,
            designated_licensee_id=designated_licensee_id,
            status='active',
            created_at=self._now()
        )
        self.config.trust_accounts[ta_id] = ta
        return ta.model_dump()

    @tool
    def record_trust_deposit(self, trust_account_id: str, matter_id: str = None,
                             contact_id: str = "", amount_cents: int = 0,
                             description: str = "", reference: str = None) -> dict:
        """Records a client deposit into trust.

        Args:
            trust_account_id: Trust account identifier.
            matter_id: Associated matter (nullable).
            contact_id: Client whose funds held.
            amount_cents: Deposit amount in cents (>0).
            description: Purpose of deposit (max 1000 chars).
            reference: Check number or reference.

        Returns:
            TrustTransaction object as dictionary.
        """
        ta = self._get_trust_account(trust_account_id)
        if ta.status != 'active':
            raise ValueError("Trust account is not active")
        if amount_cents <= 0:
            raise ValueError("Deposit amount must be positive")
        if len(description) > 1000:
            raise ValueError("Description max 1000 chars")
        self._get_contact(contact_id)
        if matter_id:
            self._get_matter(matter_id)

        # Check that deposit won't cause any other client's ledger to go negative
        # (Safety check - deposits shouldn't cause negatives, but we check anyway)
        current_ledger = self.config.client_trust_ledger.get(trust_account_id, {})
        for cid, bal in current_ledger.items():
            if bal < 0:
                raise ValueError(f"Client {cid} has negative trust balance; cannot process deposit")

        txn_id = self._gen_id("trt_", "next_trust_txn_num")

        # Update running balance on the account
        new_account_balance = ta.current_balance_cents + amount_cents
        ta.current_balance_cents = new_account_balance

        # Update client ledger
        self._add_client_ledger(trust_account_id, contact_id, amount_cents)

        # Also compute client running balance for this transaction
        client_balance = self._client_ledger_balance(trust_account_id, contact_id)

        txn = TrustTransaction(
            trust_transaction_id=txn_id,
            trust_account_id=trust_account_id,
            matter_id=matter_id,
            contact_id=contact_id,
            transaction_type='deposit',
            amount_cents=amount_cents,
            running_balance_cents=client_balance,
            description=description,
            transaction_date=self._today_date(),
            reference=reference,
            is_reconciled=False,
            created_at=self._now()
        )
        self.config.trust_transactions[txn_id] = txn
        return txn.model_dump()

    @tool
    def record_trust_disbursement(self, trust_account_id: str, matter_id: str = None,
                                  contact_id: str = "", amount_cents: int = 0,
                                  description: str = "", reference: str = None) -> dict:
        """Records a disbursement from trust.

        Args:
            trust_account_id: Trust account identifier.
            matter_id: Associated matter (nullable).
            contact_id: Client whose funds disbursed.
            amount_cents: Disbursement amount in cents (>0).
            description: Purpose of disbursement.
            reference: Check number or reference.

        Returns:
            TrustTransaction object as dictionary.
        """
        ta = self._get_trust_account(trust_account_id)
        if ta.status != 'active':
            raise ValueError("Trust account is not active")
        if amount_cents <= 0:
            raise ValueError("Disbursement amount must be positive")
        if len(description) > 1000:
            raise ValueError("Description max 1000 chars")

        self._get_contact(contact_id)
        if matter_id:
            self._get_matter(matter_id)

        # Check monthly reconciliation requirement: if > 35 days since last reconciliation, block
        if ta.last_reconciliation_date:
            days_since = self._days_between(self._today_date(), ta.last_reconciliation_date)
            if days_since >= 35:
                raise ValueError("Trust account reconciliation overdue (>=35 days); disbursements blocked")

        # Check client's individual balance
        client_balance = self._client_ledger_balance(trust_account_id, contact_id)
        if client_balance < amount_cents:
            raise ValueError("Insufficient client trust balance for disbursement")

        txn_id = self._gen_id("trt_", "next_trust_txn_num")

        # Update account balance
        new_account_balance = ta.current_balance_cents - amount_cents
        ta.current_balance_cents = new_account_balance

        # Update client ledger
        self._add_client_ledger(trust_account_id, contact_id, -amount_cents)

        new_client_balance = self._client_ledger_balance(trust_account_id, contact_id)

        txn = TrustTransaction(
            trust_transaction_id=txn_id,
            trust_account_id=trust_account_id,
            matter_id=matter_id,
            contact_id=contact_id,
            transaction_type='disbursement',
            amount_cents=amount_cents,
            running_balance_cents=new_client_balance,
            description=description,
            transaction_date=self._today_date(),
            reference=reference,
            is_reconciled=False,
            created_at=self._now()
        )
        self.config.trust_transactions[txn_id] = txn
        return txn.model_dump()

    @tool
    def reconcile_trust_account(self, trust_account_id: str,
                                bank_statement_balance_cents: int,
                                statement_date: str,
                                unreconciled_difference_cents: int = 0) -> dict:
        """Performs three-way reconciliation.

        Args:
            trust_account_id: Account to reconcile.
            bank_statement_balance_cents: Balance per bank statement.
            statement_date: ISO 8601 date of statement.
            unreconciled_difference_cents: Allowed variance (default 0).

        Returns:
            Reconciliation report.
        """
        ta = self._get_trust_account(trust_account_id)

        # Three-way reconciliation:
        # 1. Bank statement balance
        # 2. Sum of client ledgers
        # 3. Trust journal balance (current_balance_cents)

        sum_ledgers = self._sum_client_ledgers(trust_account_id)
        journal_balance = ta.current_balance_cents

        differences = []
        if abs(bank_statement_balance_cents - sum_ledgers) > unreconciled_difference_cents:
            differences.append(
                f"Bank statement ({bank_statement_balance_cents}) differs from sum of client ledgers ({sum_ledgers}) "
                f"by more than allowed {unreconciled_difference_cents}"
            )
        if abs(bank_statement_balance_cents - journal_balance) > unreconciled_difference_cents:
            differences.append(
                f"Bank statement ({bank_statement_balance_cents}) differs from journal balance ({journal_balance}) "
                f"by more than allowed {unreconciled_difference_cents}"
            )
        if abs(sum_ledgers - journal_balance) > unreconciled_difference_cents:
            differences.append(
                f"Sum of client ledgers ({sum_ledgers}) differs from journal balance ({journal_balance}) "
                f"by more than allowed {unreconciled_difference_cents}"
            )

        reconciled = len(differences) == 0

        if reconciled:
            ta.last_reconciliation_date = statement_date
            # Mark all unreconciled transactions as reconciled
            for txn in self.config.trust_transactions.values():
                if txn.trust_account_id == trust_account_id and not txn.is_reconciled:
                    txn.is_reconciled = True

        return {
            "reconciled": reconciled,
            "bank_statement_balance_cents": bank_statement_balance_cents,
            "sum_client_ledgers_cents": sum_ledgers,
            "journal_balance_cents": journal_balance,
            "differences": differences,
            "statement_date": statement_date
        }

    @tool
    def get_client_trust_balance(self, trust_account_id: str, contact_id: str) -> dict:
        """Returns the trust balance for a specific client.

        Args:
            trust_account_id: Trust account identifier.
            contact_id: Client contact identifier.

        Returns:
            Dictionary with client trust balance.
        """
        self._get_trust_account(trust_account_id)
        self._get_contact(contact_id)
        balance = self._client_ledger_balance(trust_account_id, contact_id)
        return {
            "trust_account_id": trust_account_id,
            "contact_id": contact_id,
            "balance_cents": balance
        }

    @tool
    def run_conflict_check(self, firm_id: str, search_terms: list,
                           initiated_by_attorney_id: str) -> dict:
        """Performs a conflict-of-interest search.

        Args:
            firm_id: Firm to search.
            search_terms: List of search term dicts: {type, first_name?, last_name?, company_name?, value?}.
            initiated_by_attorney_id: Who requested the check.

        Returns:
            ConflictCheck object as dictionary.
        """
        self._get_firm(firm_id)
        self._get_attorney(initiated_by_attorney_id)

        if not search_terms:
            raise ValueError("At least one search term is required")

        # Build search list
        potential_matches = []

        for term in search_terms:
            term_type = term.get("type", "")
            if term_type == "person":
                first = (term.get("first_name") or "").lower()
                last = (term.get("last_name") or "").lower()
                value = (term.get("value") or "").lower()
                # Search contacts
                for c in self.config.contacts.values():
                    if c.firm_id != firm_id:
                        continue
                    score = 0
                    match_fields = []
                    if c.type == 'person':
                        if c.first_name and c.last_name:
                            if c.first_name.lower() == first and c.last_name.lower() == last:
                                score = 1.0
                                match_fields.append("full_name")
                            elif c.first_name.lower() == first or c.last_name.lower() == last:
                                score = 0.7
                                match_fields.append("partial_name")
                    if value and c.email and value == c.email.lower():
                        score = max(score, 0.9)
                        match_fields.append("email")
                    if value and c.phone and value == c.phone.lower():
                        score = max(score, 0.9)
                        match_fields.append("phone")
                    if score > 0:
                        potential_matches.append({
                            "contact_id": c.contact_id,
                            "matter_id": None,
                            "match_type": "contact",
                            "match_field": ",".join(match_fields),
                            "confidence": score
                        })
                # Search matters
                for m in self.config.matters.values():
                    if m.firm_id != firm_id:
                        continue
                    client = self.config.contacts.get(m.client_contact_id)
                    if client and client.type == 'person':
                        if client.first_name and client.last_name:
                            if client.first_name.lower() == first and client.last_name.lower() == last:
                                potential_matches.append({
                                    "contact_id": client.contact_id,
                                    "matter_id": m.matter_id,
                                    "match_type": "matter",
                                    "match_field": "client",
                                    "confidence": 0.8
                                })

            elif term_type == "company":
                company = (term.get("company_name") or "").lower()
                value = (term.get("value") or "").lower()
                for c in self.config.contacts.values():
                    if c.firm_id != firm_id:
                        continue
                    score = 0
                    match_fields = []
                    if c.type == 'company' and c.company_name:
                        if c.company_name.lower() == company:
                            score = 1.0
                            match_fields.append("company_name")
                        elif company in c.company_name.lower() or c.company_name.lower() in company:
                            score = 0.6
                            match_fields.append("partial_company_name")
                    if value and c.email and value == c.email.lower():
                        score = max(score, 0.9)
                        match_fields.append("email")
                    if value and c.phone and value == c.phone.lower():
                        score = max(score, 0.9)
                        match_fields.append("phone")
                    if score > 0:
                        potential_matches.append({
                            "contact_id": c.contact_id,
                            "matter_id": None,
                            "match_type": "contact",
                            "match_field": ",".join(match_fields),
                            "confidence": score
                        })

        # Deduplicate matches
        seen = set()
        unique_matches = []
        for m in potential_matches:
            key = (m["contact_id"], m.get("matter_id"), m["match_type"], m["match_field"])
            if key not in seen:
                seen.add(key)
                unique_matches.append(m)

        unique_matches.sort(key=lambda x: x["confidence"], reverse=True)

        cc_id = self._gen_id("cnf_", "next_conflict_num")
        now = self._parse_iso_datetime(self._now())
        expires_at = (now + timedelta(days=3)).isoformat()

        result_summary = "no_conflicts"
        conflict_status = "cleared"
        if unique_matches:
            max_conf = max(m["confidence"] for m in unique_matches)
            if max_conf >= 0.8:
                result_summary = "potential_conflict_found"
                conflict_status = "flagged"
            elif max_conf >= 0.5:
                result_summary = "requires_review"
                conflict_status = "flagged"

        cc = ConflictCheck(
            conflict_check_id=cc_id,
            firm_id=firm_id,
            initiated_by_attorney_id=initiated_by_attorney_id,
            search_terms=search_terms,
            status="completed",
            result_summary=result_summary,
            potential_matches=unique_matches,
            conflict_status=conflict_status,
            expires_at=expires_at,
            created_at=self._now()
        )
        self.config.conflict_checks[cc_id] = cc
        return cc.model_dump()

    @tool
    def resolve_conflict_check(self, conflict_check_id: str, conflict_status: str,
                               resolution_notes: str = "",
                               resolved_by_attorney_id: str = None) -> dict:
        """Marks a conflict check as cleared, flagged, escalated, or waived.

        Args:
            conflict_check_id: Conflict check identifier.
            conflict_status: cleared, flagged, escalated, waived.
            resolution_notes: Notes on resolution (max 5000 chars).
            resolved_by_attorney_id: FK to Attorney resolving.

        Returns:
            Updated ConflictCheck object as dictionary.
        """
        cc = self._get_conflict_check(conflict_check_id)

        # Check expiry
        now = self._parse_iso_datetime(self._now())
        expires = self._parse_iso_datetime(cc.expires_at)
        if now > expires:
            cc.status = 'expired'
            raise ValueError("Conflict check has expired; run a new check")

        if conflict_status not in ('cleared', 'flagged', 'escalated', 'waived'):
            raise ValueError("Invalid conflict status")
        if len(resolution_notes) > 5000:
            raise ValueError("Resolution notes max 5000 chars")

        if resolved_by_attorney_id:
            self._get_attorney(resolved_by_attorney_id)

        # Enforce partner-level resolution for pro bono matters
        for matter in self.config.matters.values():
            if matter.conflict_check_id == conflict_check_id and matter.billing_method == 'pro_bono':
                if resolved_by_attorney_id:
                    atty = self._get_attorney(resolved_by_attorney_id)
                    if atty.role != 'partner':
                        raise ValueError("Only a partner-level attorney can resolve conflict checks for pro bono matters")
                else:
                    raise ValueError("A resolving attorney is required for pro bono matters")

        cc.conflict_status = conflict_status
        cc.resolution_notes = resolution_notes
        cc.resolved_by_attorney_id = resolved_by_attorney_id

        # If cleared or waived, update all associated matters
        if conflict_status in ('cleared', 'waived'):
            for matter in self.config.matters.values():
                if matter.conflict_check_id == conflict_check_id:
                    matter.is_conflict_cleared = True

        return cc.model_dump()

    @tool
    def get_conflict_check(self, conflict_check_id: str) -> dict:
        """Returns a conflict check with all potential matches.

        Args:
            conflict_check_id: Conflict check identifier.

        Returns:
            ConflictCheck object as dictionary.
        """
        cc = self._get_conflict_check(conflict_check_id)
        return cc.model_dump()

    @tool
    def create_court(self, name: str, court_type: str = "federal_district",
                     circuit: str = None, district: str = None,
                     location: str = "") -> dict:
        """Creates a new court record.

        Args:
            name: Full court name (1-300 chars).
            court_type: Type of court.
            circuit: Federal circuit, nullable.
            district: District name, nullable.
            location: City, State.

        Returns:
            Court object as dictionary.
        """
        if len(name) < 1 or len(name) > 300:
            raise ValueError("Court name must be 1-300 chars")
        if len(location) > 500:
            raise ValueError("Location max 500 chars")

        valid_types = ('federal_district', 'federal_appellate', 'federal_bankruptcy',
                       'federal_supreme', 'state_supreme', 'state_appellate',
                       'state_trial', 'state_family', 'state_probate',
                       'state_municipal', 'administrative')
        if court_type not in valid_types:
            raise ValueError(f"Court type must be one of {valid_types}")

        court_id = self._gen_id("crt_", "next_court_num")
        court = Court(
            court_id=court_id,
            name=name,
            court_type=court_type,
            circuit=circuit,
            district=district,
            location=location,
            is_active=True
        )
        self.config.courts[court_id] = court
        return court.model_dump()

    @tool
    def list_courts(self, court_type: str = None, page: int = 1, per_page: int = 20) -> dict:
        """Paginated list of courts.

        Args:
            court_type: Filter by court type.
            page: Page number.
            per_page: Items per page.

        Returns:
            Dictionary with items and pagination info.
        """
        results = list(self.config.courts.values())
        if court_type:
            results = [c for c in results if c.court_type == court_type]
        results.sort(key=lambda c: c.name)
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        items = [c.model_dump() for c in results[start:end]]
        return {"items": items, "total": total, "page": page, "per_page": per_page}

    @tool
    def create_task(self, matter_id: str, title: str, description: str = "",
                    priority: int = 3, assignee_attorney_id: str = "",
                    due_datetime: str = None,
                    is_deadline_critical: bool = False) -> dict:
        """Creates a task on a matter.

        Args:
            matter_id: Associated matter.
            title: Task name (1-500 chars).
            description: Detailed description (max 5000 chars).
            priority: 1 (highest) - 5 (lowest).
            assignee_attorney_id: FK to Attorney.
            due_datetime: ISO 8601 datetime, nullable.
            is_deadline_critical: Whether court-ordered deadline.

        Returns:
            Task object as dictionary.
        """
        self._get_matter(matter_id)
        if len(title) < 1 or len(title) > 500:
            raise ValueError("Title must be 1-500 chars")
        if len(description) > 5000:
            raise ValueError("Description max 5000 chars")
        if priority < 1 or priority > 5:
            raise ValueError("Priority must be between 1 and 5")
        self._get_attorney(assignee_attorney_id)

        task_id = self._gen_id("tsk_", "next_task_num")
        task = Task(
            task_id=task_id,
            matter_id=matter_id,
            title=title,
            description=description,
            priority=priority,
            status='not_started',
            assignee_attorney_id=assignee_attorney_id,
            due_datetime=due_datetime,
            is_deadline_critical=is_deadline_critical,
            created_at=self._now()
        )
        self.config.tasks[task_id] = task
        return task.model_dump()

    @tool
    def update_task_status(self, task_id: str, status: str) -> dict:
        """Transitions task status.

        Args:
            task_id: Task identifier.
            status: New status: in_progress, completed, cancelled, deferred.

        Returns:
            Updated Task object as dictionary.
        """
        if task_id not in self.config.tasks:
            raise ValueError(f"Task {task_id} not found")
        task = self.config.tasks[task_id]

        allowed = {
            'not_started': ['in_progress', 'cancelled', 'deferred'],
            'in_progress': ['completed', 'cancelled', 'deferred'],
            'completed': [],
            'cancelled': [],
            'deferred': ['in_progress', 'completed', 'cancelled']
        }
        if status not in allowed.get(task.status, []):
            raise ValueError(f"Cannot transition from {task.status} to {status}")

        task.status = status
        if status == 'completed':
            task.completed_at = self._now()

        return task.model_dump()

    @tool
    def list_tasks(self, matter_id: str = None, assignee_attorney_id: str = None,
                   status: str = None, priority: int = None,
                   due_date_from: str = None, due_date_to: str = None,
                   page: int = 1, per_page: int = 20) -> dict:
        """Filtered list of tasks.

        Args:
            matter_id: Filter by matter.
            assignee_attorney_id: Filter by assignee.
            status: Filter by status.
            priority: Filter by priority.
            due_date_from: Due date start.
            due_date_to: Due date end.
            page: Page number.
            per_page: Items per page.

        Returns:
            Dictionary with items and pagination info.
        """
        results = list(self.config.tasks.values())
        if matter_id:
            results = [t for t in results if t.matter_id == matter_id]
        if assignee_attorney_id:
            results = [t for t in results if t.assignee_attorney_id == assignee_attorney_id]
        if status:
            results = [t for t in results if t.status == status]
        if priority is not None:
            results = [t for t in results if t.priority == priority]
        if due_date_from:
            results = [t for t in results if t.due_datetime and t.due_datetime >= due_date_from]
        if due_date_to:
            results = [t for t in results if t.due_datetime and t.due_datetime <= due_date_to]

        results.sort(key=lambda t: (t.priority, t.created_at))
        total = len(results)
        start = (page - 1) * per_page
        end = start + per_page
        items = [t.model_dump() for t in results[start:end]]
        return {"items": items, "total": total, "page": page, "per_page": per_page}


TOOL_CLASS = DocketPro
