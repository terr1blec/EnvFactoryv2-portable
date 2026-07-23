"""
DocketPro — Legal Practice Management & E-Filing Platform

A comprehensive environment bridging law-firm operations (matters, clients,
time/billing, calendars, documents, trust accounting) with court case
management (docketing, e-filing, case lifecycle).

References: Clio Manage API v4, PACER/CM-ECF, Elite 3E, IOLTA trust rules,
FRCP deadline computation, state bar conflict-checking requirements.
"""

import re
from typing import Dict, List, Optional, Union, Any
from datetime import datetime, timedelta

from pydantic import BaseModel, Field, field_validator, model_validator
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helper: ISO date / datetime utilities for deterministic time
# ---------------------------------------------------------------------------

def _parse_date(s: str) -> datetime:
    """Parse an ISO-8601 date or datetime string, returning a datetime."""
    if "T" in s:
        return datetime.fromisoformat(s)
    return datetime.fromisoformat(s + "T00:00:00")

def _date_from_iso(s: str) -> str:
    """Extract just the YYYY-MM-DD part of an ISO string."""
    return s[:10]

def _today_str(current_time: str) -> str:
    """Return today's date string (YYYY-MM-DD) from the system current_time."""
    return _date_from_iso(current_time)

def _now_str(current_time: str) -> str:
    """Return the full ISO-8601 datetime string."""
    return current_time

def _days_between(d1: str, d2: str) -> int:
    """Return the number of calendar days between d1 and d2 (d2 - d1)."""
    dt1 = _parse_date(d1)
    dt2 = _parse_date(d2)
    return (dt2.date() - dt1.date()).days

def _is_expired(expires_at: str, current_time: str) -> bool:
    """Check if the expires_at datetime has passed relative to current_time."""
    return _parse_date(expires_at) <= _parse_date(current_time)

def _year_from_time(current_time: str) -> int:
    """Extract the year from the current_time string."""
    return _parse_date(current_time).year

# ---------------------------------------------------------------------------
# Allowed file extensions for document upload
# ---------------------------------------------------------------------------
ALLOWED_DOC_EXTENSIONS = {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx",
    ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".txt",
}
MAX_FILE_SIZE_BYTES = 52_428_800  # 50 MB

# ---------------------------------------------------------------------------
# Valid roles and types
# ---------------------------------------------------------------------------
VALID_ATTORNEY_ROLES = {"partner", "associate", "of_counsel", "contract", "paralegal"}
VALID_MATTER_TYPES = {
    "civil", "criminal", "family", "corporate", "immigration",
    "real_estate", "estate_planning", "bankruptcy", "intellectual_property",
    "employment", "personal_injury", "appeals", "other",
}
VALID_MATTER_STATUSES = {"intake", "active", "pending", "stayed", "closed", "archived"}
VALID_BILLING_METHODS = {"hourly", "flat_fee", "contingency", "retainer", "pro_bono"}
VALID_BILLABLE_STATUSES = {"billable", "non_billable", "pro_bono"}
VALID_CONTACT_TYPES = {"person", "company"}
VALID_CONTACT_RELATIONSHIP_TYPES = {
    "client", "opposing_party", "witness", "expert", "judge", "court",
    "co_counsel", "vendor", "insurance", "other",
}
VALID_CMR_ROLES = {
    "client", "plaintiff", "defendant", "third_party", "witness", "expert",
    "judge", "mediator", "attorney_representing", "co_counsel",
    "guardian_ad_litem", "insurance_adjuster", "opposing_party", "other",
}
VALID_DOCKET_ENTRY_TYPES = {
    "complaint", "answer", "motion", "order", "notice", "discovery",
    "stipulation", "judgment", "appeal", "filing", "minute_entry", "other",
}
VALID_DOCUMENT_TYPES = {
    "pleading", "motion", "order", "brief", "exhibit", "correspondence",
    "discovery", "contract", "will", "evidence", "other",
}
VALID_EVENT_TYPES = {
    "hearing", "trial", "mediation", "deposition", "conference",
    "deadline", "meeting", "appointment", "other",
}
VALID_EVENT_STATUSES = {
    "scheduled", "confirmed", "completed", "cancelled", "rescheduled", "continued",
}
VALID_TRUST_TRANSACTION_TYPES = {
    "deposit", "withdrawal", "disbursement", "transfer", "interest", "fee_reversal",
}
VALID_CONFLICT_STATUSES = {"pending", "in_progress", "completed", "expired"}
VALID_CONFLICT_RESOLUTIONS = {"cleared", "flagged", "escalated", "waived"}
VALID_TASK_STATUSES = {
    "not_started", "in_progress", "completed", "cancelled", "deferred",
}
VALID_COURT_TYPES = {
    "federal_district", "federal_appellate", "federal_bankruptcy",
    "federal_supreme", "state_supreme", "state_appellate", "state_trial",
    "state_family", "state_probate", "state_municipal", "administrative",
}
VALID_EXPENSE_TYPES = {
    "filing_fee", "service_fee", "travel", "copying", "postage",
    "expert_witness", "court_reporter", "investigation", "other",
}
VALID_INVOICE_STATUSES = {
    "draft", "pending", "sent", "partially_paid", "paid", "written_off", "void",
}
VALID_TRUST_ACCOUNT_STATUSES = {"active", "closed"}

# ---------------------------------------------------------------------------
# EIN pattern: XX-XXXXXXX
# ---------------------------------------------------------------------------
EIN_PATTERN = re.compile(r"^\d{2}-\d{7}$")

# ---------------------------------------------------------------------------
# Pydantic Models (Entities)
# ---------------------------------------------------------------------------

class LawFirm(BaseModel):
    """A law firm organization."""
    firm_id: str = Field(..., description="Auto-generated unique identifier, prefix 'frm_'.")
    name: str = Field(..., description="Legal name of the firm, 1-200 chars, unique.")
    ein: str = Field(..., description="Employer Identification Number, format XX-XXXXXXX.")
    phone: str = Field(..., description="Main phone number, E.164 format, max 20 chars.")
    address: Dict[str, str] = Field(..., description="Physical address: line1, line2, city, state, postal_code, country.")
    state_bar_id: str = Field(..., description="State bar or regulator identifier, 1-50 chars.")
    practice_areas: List[str] = Field(default=[], description="Areas of law practiced, max 20.")
    is_active: bool = Field(default=True, description="Whether firm is operational.")

class Attorney(BaseModel):
    """A lawyer employed at a law firm."""
    attorney_id: str = Field(..., description="Auto-generated unique identifier, prefix 'atty_'.")
    firm_id: str = Field(..., description="Foreign key to the employing LawFirm.")
    first_name: str = Field(..., description="Given name, 1-100 chars.")
    last_name: str = Field(..., description="Family name, 1-100 chars.")
    email: str = Field(..., description="Professional email, max 512 chars.")
    phone: str = Field(..., description="Direct phone line, E.164 format.")
    bar_number: str = Field(..., description="State bar license number, 1-20 chars.")
    bar_state: str = Field(..., description="ISO 3166-2 state code.")
    practice_areas: List[str] = Field(default=[], description="Practice specialties, max 10.")
    role: str = Field(default="associate", description="Position at firm.")
    is_active: bool = Field(default=True, description="Whether actively practicing.")
    has_dea_number: bool = Field(default=False, description="DEA-registered flag.")
    created_at: str = Field(..., description="ISO 8601 timestamp of creation.")

class Contact(BaseModel):
    """A person or organization related to legal matters."""
    contact_id: str = Field(..., description="Auto-generated unique identifier, prefix 'cnt_'.")
    firm_id: str = Field(..., description="Foreign key to owning LawFirm.")
    type: str = Field(default="person", description="'person' or 'company'.")
    first_name: Optional[str] = Field(default=None, description="Given name, 1-100 chars (required if person).")
    last_name: Optional[str] = Field(default=None, description="Family name, 1-100 chars (required if person).")
    company_name: Optional[str] = Field(default=None, description="Organization name, 1-200 chars (required if company).")
    email: Optional[str] = Field(default=None, description="Primary email, max 512 chars.")
    phone: Optional[str] = Field(default=None, description="Primary phone, E.164 format.")
    address: Optional[Dict[str, str]] = Field(default=None, description="Primary address.")
    relationship_types: List[str] = Field(default=[], description="Roles this contact plays.")
    is_client: bool = Field(default=False, description="Convenience flag.")
    is_opposing_party: bool = Field(default=False, description="Convenience flag.")
    date_of_birth: Optional[str] = Field(default=None, description="ISO 8601 date for individuals.")
    ssn_last_four: Optional[str] = Field(default=None, description="Last 4 digits of SSN.")
    notes: str = Field(default="", description="Freeform notes, max 5000 chars.")
    is_active: bool = Field(default=True, description="Whether contact record is active.")
    created_at: str = Field(..., description="ISO 8601 timestamp of creation.")

    @model_validator(mode="after")
    def _validate_name_fields(self) -> "Contact":
        if self.type == "person":
            if not self.last_name:
                raise ValueError("last_name is required for person contacts")
        elif self.type == "company":
            if not self.company_name:
                raise ValueError("company_name is required for company contacts")
        return self

class Matter(BaseModel):
    """The central entity — a legal case, engagement, or file."""
    matter_id: str = Field(..., description="Auto-generated unique identifier, prefix 'mat_'.")
    firm_id: str = Field(..., description="Foreign key to owning LawFirm.")
    display_number: str = Field(..., description="Client-facing number YY-NNNNN, unique per firm per year.")
    title: str = Field(..., description="Matter title, 1-500 chars.")
    type: str = Field(default="other", description="Practice area category.")
    status: str = Field(default="intake", description="Lifecycle state.")
    open_date: str = Field(..., description="ISO 8601 date when opened.")
    close_date: Optional[str] = Field(default=None, description="ISO 8601 date when closed.")
    statute_of_limitations_date: Optional[str] = Field(default=None, description="SOL deadline ISO date.")
    court_id: Optional[str] = Field(default=None, description="FK to Court.")
    judge_id: Optional[str] = Field(default=None, description="FK to Contact type=judge.")
    case_number: Optional[str] = Field(default=None, description="Court case number.")
    lead_attorney_id: str = Field(..., description="FK to Attorney, primary responsible.")
    client_contact_id: str = Field(..., description="FK to Contact, primary client.")
    opposing_party_contact_ids: List[str] = Field(default=[], description="Opposing party Contact IDs, max 50.")
    opposing_counsel_contact_ids: List[str] = Field(default=[], description="Opposing counsel Contact IDs, max 50.")
    billing_method: str = Field(default="hourly", description="Fee arrangement.")
    hourly_rate_cents: int = Field(default=0, ge=0, le=1_000_000, description="Default hourly rate in cents.")
    contingency_percentage: float = Field(default=0.0, ge=0.0, le=100.0, description="Contingency fee %.")
    billable_status: str = Field(default="billable", description="Default billing status.")
    is_conflict_cleared: bool = Field(default=False, description="Whether conflict check passed.")
    conflict_check_id: Optional[str] = Field(default=None, description="FK to last ConflictCheck.")
    notes: str = Field(default="", description="Internal case notes, max 10000 chars.")
    is_confidential: bool = Field(default=False, description="Subject to protective order.")
    created_at: str = Field(..., description="ISO 8601 timestamp of creation.")
    updated_at: str = Field(..., description="ISO 8601 timestamp of last modification.")

class ContactMatterRole(BaseModel):
    """Junction table — assigns contacts to matters with specific roles."""
    contact_matter_role_id: str = Field(..., description="Auto-generated unique identifier.")
    matter_id: str = Field(..., description="FK to Matter.")
    contact_id: str = Field(..., description="FK to Contact.")
    role: str = Field(default="client", description="Contact's role in this matter.")
    is_active: bool = Field(default=True, description="Whether role is current.")

class DocketEntry(BaseModel):
    """A chronological entry on a case docket — mirroring PACER/CM-ECF."""
    docket_entry_id: str = Field(..., description="Auto-generated unique identifier, prefix 'dkt_'.")
    matter_id: str = Field(..., description="FK to parent Matter.")
    entry_number: int = Field(..., ge=1, description="Sequential entry number per matter.")
    entry_date: str = Field(..., description="ISO 8601 date of the entry.")
    entry_type: str = Field(default="filing", description="Type of docket entry.")
    title: str = Field(..., description="Entry title, 1-500 chars.")
    filed_by: str = Field(default="", description="Party/filer name, 1-200 chars.")
    filed_by_contact_id: Optional[str] = Field(default=None, description="FK to Contact (filer).")
    text: str = Field(default="", description="Free-text description, max 10000 chars.")
    document_id: Optional[str] = Field(default=None, description="FK to attached Document.")
    is_sealed: bool = Field(default=False, description="Whether entry is under seal.")
    created_at: str = Field(..., description="ISO 8601 timestamp of entry creation.")

class Document(BaseModel):
    """A filed document associated with a docket entry or matter."""
    document_id: str = Field(..., description="Auto-generated unique identifier, prefix 'doc_'.")
    matter_id: str = Field(..., description="FK to parent Matter.")
    docket_entry_id: Optional[str] = Field(default=None, description="FK to associated DocketEntry.")
    file_name: str = Field(..., description="Original filename with extension, 1-255 chars.")
    file_size_bytes: int = Field(..., ge=0, le=MAX_FILE_SIZE_BYTES, description="File size in bytes.")
    document_type: str = Field(default="other", description="Category of document.")
    uploaded_by_attorney_id: str = Field(..., description="FK to Attorney who uploaded.")
    uploaded_at: str = Field(..., description="ISO 8601 timestamp of upload.")
    is_sealed: bool = Field(default=False, description="Whether under seal.")

class CalendarEvent(BaseModel):
    """Court appearances, deadlines, meetings, and other calendar items."""
    event_id: str = Field(..., description="Auto-generated unique identifier, prefix 'evt_'.")
    matter_id: str = Field(..., description="FK to associated Matter.")
    title: str = Field(..., description="Event title, 1-500 chars.")
    event_type: str = Field(default="other", description="Type of event.")
    start_datetime: str = Field(..., description="ISO 8601 datetime when event starts.")
    end_datetime: str = Field(..., description="ISO 8601 datetime when event ends.")
    all_day: bool = Field(default=False, description="All-day event flag.")
    location: Optional[str] = Field(default=None, description="Courtroom, address, or virtual link.")
    court_room: Optional[str] = Field(default=None, description="Specific courtroom number.")
    assigned_attorney_id: str = Field(..., description="FK to attorney responsible.")
    is_court_ordered: bool = Field(default=False, description="Whether set by court order.")
    reminder_minutes_before: int = Field(default=60, ge=0, le=43200, description="Minutes before to send reminder.")
    status: str = Field(default="scheduled", description="Calendar status.")
    notes: str = Field(default="", description="Event notes, max 5000 chars.")
    created_at: str = Field(..., description="ISO 8601 timestamp of creation.")

class TimeEntry(BaseModel):
    """Billable or non-billable time recorded against a matter."""
    time_entry_id: str = Field(..., description="Auto-generated unique identifier, prefix 'tme_'.")
    matter_id: str = Field(..., description="FK to associated Matter.")
    attorney_id: str = Field(..., description="FK to timekeeper Attorney.")
    date: str = Field(..., description="ISO 8601 date work was performed.")
    description: str = Field(default="", description="Description of work, max 5000 chars.")
    quantity_seconds: int = Field(..., ge=1, le=86400, description="Duration in seconds.")
    rate_cents: int = Field(..., ge=0, le=1_000_000, description="Billing rate in cents.")
    calculated_amount_cents: int = Field(..., ge=0, description="Computed fee in cents (qty * rate / 3600).")
    billable: bool = Field(default=True, description="Whether billable to client.")
    is_billed: bool = Field(default=False, description="Whether included on an invoice.")
    invoice_id: Optional[str] = Field(default=None, description="FK to Invoice.")
    created_at: str = Field(..., description="ISO 8601 timestamp of creation.")

class Expense(BaseModel):
    """Out-of-pocket costs incurred on a matter."""
    expense_id: str = Field(..., description="Auto-generated unique identifier, prefix 'exp_'.")
    matter_id: str = Field(..., description="FK to associated Matter.")
    attorney_id: str = Field(..., description="FK to Attorney who incurred.")
    date: str = Field(..., description="ISO 8601 date of expense.")
    description: str = Field(default="", description="What expense was for, max 2000 chars.")
    amount_cents: int = Field(..., ge=1, le=10_000_000, description="Cost in cents.")
    expense_type: str = Field(default="other", description="Category of expense.")
    billable: bool = Field(default=True, description="Whether billable to client.")
    is_billed: bool = Field(default=False, description="Whether on an invoice.")
    invoice_id: Optional[str] = Field(default=None, description="FK to Invoice.")

class Invoice(BaseModel):
    """A bill sent to a client for legal services and expenses."""
    invoice_id: str = Field(..., description="Auto-generated unique identifier, prefix 'inv_'.")
    firm_id: str = Field(..., description="FK to billing LawFirm.")
    matter_id: str = Field(..., description="FK to Matter billed.")
    contact_id: str = Field(..., description="FK to client Contact.")
    invoice_number: str = Field(..., description="Display number INV-YYYY-NNNNNN.")
    status: str = Field(default="draft", description="Lifecycle state.")
    subtotal_cents: int = Field(default=0, ge=0, description="Sum of all line items.")
    tax_cents: int = Field(default=0, ge=0, description="Tax amount.")
    total_cents: int = Field(default=0, ge=0, description="Total invoice amount.")
    balance_due_cents: int = Field(default=0, ge=0, description="Outstanding balance.")
    issued_date: Optional[str] = Field(default=None, description="ISO 8601 date when sent.")
    due_date: Optional[str] = Field(default=None, description="ISO 8601 payment due date.")
    paid_date: Optional[str] = Field(default=None, description="ISO 8601 date fully paid.")
    notes: str = Field(default="", description="Invoice memo, max 2000 chars.")
    created_at: str = Field(..., description="ISO 8601 timestamp of creation.")

class TrustAccount(BaseModel):
    """A bank account holding client funds in trust (IOLTA)."""
    trust_account_id: str = Field(..., description="Auto-generated unique identifier, prefix 'trs_'.")
    firm_id: str = Field(..., description="FK to owning LawFirm.")
    account_name: str = Field(..., description="Bank account name, 1-200 chars.")
    account_number_last_four: str = Field(..., description="Last 4 digits.")
    bank_name: str = Field(..., description="Financial institution name, 1-200 chars.")
    is_iolta: bool = Field(default=True, description="Whether this is an IOLTA account.")
    current_balance_cents: int = Field(default=0, ge=0, description="Total trust balance in cents.")
    designated_licensee_id: str = Field(..., description="FK to responsible Attorney.")
    status: str = Field(default="active", description="active or closed.")
    last_reconciliation_date: Optional[str] = Field(default=None, description="Last three-way reconciliation date.")
    created_at: str = Field(..., description="ISO 8601 timestamp of creation.")

class TrustTransaction(BaseModel):
    """Individual entry in a trust account ledger."""
    trust_transaction_id: str = Field(..., description="Auto-generated unique identifier, prefix 'trt_'.")
    trust_account_id: str = Field(..., description="FK to parent TrustAccount.")
    matter_id: Optional[str] = Field(default=None, description="FK to Matter (client's matter).")
    contact_id: str = Field(..., description="FK to client Contact whose funds are held.")
    transaction_type: str = Field(default="deposit", description="Direction of funds.")
    amount_cents: int = Field(..., gt=0, description="Transaction amount in cents.")
    running_balance_cents: int = Field(..., ge=0, description="Client's balance after transaction.")
    description: str = Field(default="", description="Description, max 1000 chars.")
    transaction_date: str = Field(..., description="ISO 8601 date of transaction.")
    reference: Optional[str] = Field(default=None, description="Check number or reference.")
    is_reconciled: bool = Field(default=False, description="Whether included in reconciliation.")
    created_at: str = Field(..., description="ISO 8601 timestamp of recording.")

class ConflictCheck(BaseModel):
    """A conflict-of-interest search against all firm contacts and matters."""
    conflict_check_id: str = Field(..., description="Auto-generated unique identifier, prefix 'cnf_'.")
    firm_id: str = Field(..., description="FK to firm running the check.")
    initiated_by_attorney_id: str = Field(..., description="FK to Attorney who requested.")
    search_terms: List[Dict[str, Any]] = Field(..., description="Search term objects.")
    status: str = Field(default="pending", description="Check lifecycle.")
    result_summary: Optional[str] = Field(default=None, description="Overall outcome.")
    potential_matches: List[Dict[str, Any]] = Field(default=[], description="Matches found.")
    conflict_status: Optional[str] = Field(default=None, description="Resolution status.")
    resolved_by_attorney_id: Optional[str] = Field(default=None, description="FK to resolving Attorney.")
    approving_attorney_id: Optional[str] = Field(default=None, description="FK to partner Attorney who approved (required for pro bono matters).")
    resolution_notes: str = Field(default="", description="Notes on resolution.")
    expires_at: str = Field(..., description="ISO 8601 datetime when check auto-expires (3 days).")
    created_at: str = Field(..., description="ISO 8601 timestamp of creation.")

class Task(BaseModel):
    """A to-do item on a matter."""
    task_id: str = Field(..., description="Auto-generated unique identifier, prefix 'tsk_'.")
    matter_id: str = Field(..., description="FK to associated Matter.")
    title: str = Field(..., description="Task name, 1-500 chars.")
    description: str = Field(default="", description="Detailed description, max 5000 chars.")
    priority: int = Field(default=3, ge=1, le=5, description="Urgency 1 (highest) - 5 (lowest).")
    status: str = Field(default="not_started", description="Completion state.")
    assignee_attorney_id: str = Field(..., description="FK to responsible Attorney.")
    due_datetime: Optional[str] = Field(default=None, description="ISO 8601 datetime deadline.")
    completed_at: Optional[str] = Field(default=None, description="ISO 8601 datetime when completed.")
    is_deadline_critical: bool = Field(default=False, description="Court-ordered deadline flag.")
    created_at: str = Field(..., description="ISO 8601 timestamp of creation.")

class Court(BaseModel):
    """A court where cases are filed and heard."""
    court_id: str = Field(..., description="Auto-generated unique identifier, prefix 'crt_'.")
    name: str = Field(..., description="Full court name, 1-300 chars.")
    court_type: str = Field(default="federal_district", description="Jurisdiction type.")
    circuit: Optional[str] = Field(default=None, description="Federal circuit.")
    district: Optional[str] = Field(default=None, description="District name.")
    location: Optional[str] = Field(default=None, description="City, State, max 500 chars.")
    is_active: bool = Field(default=True, description="Whether court is operational.")

# ---------------------------------------------------------------------------
# Main Configuration Model (complete state)
# ---------------------------------------------------------------------------

class DocketProConfig(BaseModel):
    """Top-level scenario holding the complete platform state."""
    current_time: str = Field(
        default="2024-01-15T09:00:00Z",
        description="System current time as ISO-8601 datetime string.",
    )
    id_counters: Dict[str, int] = Field(
        default_factory=lambda: {
            "frm": 0, "atty": 0, "cnt": 0, "mat": 0, "cmr": 0,
            "dkt": 0, "doc": 0, "evt": 0, "tme": 0, "exp": 0,
            "inv": 0, "trs": 0, "trt": 0, "cnf": 0, "tsk": 0, "crt": 0,
        },
        description="Auto-increment counters for ID generation.",
    )
    year_counters: Dict[str, Dict[str, int]] = Field(
        default_factory=lambda: {
            "display_number": {},
            "invoice_number": {},
        },
        description="Year-based counters: {scope: {year_str: counter}}.",
    )

    # --- Collections ---
    law_firms: Dict[str, LawFirm] = Field(default={})
    attorneys: Dict[str, Attorney] = Field(default={})
    contacts: Dict[str, Contact] = Field(default={})
    matters: Dict[str, Matter] = Field(default={})
    contact_matter_roles: Dict[str, ContactMatterRole] = Field(default={})
    docket_entries: Dict[str, DocketEntry] = Field(default={})
    documents: Dict[str, Document] = Field(default={})
    calendar_events: Dict[str, CalendarEvent] = Field(default={})
    time_entries: Dict[str, TimeEntry] = Field(default={})
    expenses: Dict[str, Expense] = Field(default={})
    invoices: Dict[str, Invoice] = Field(default={})
    trust_accounts: Dict[str, TrustAccount] = Field(default={})
    trust_transactions: Dict[str, TrustTransaction] = Field(default={})
    conflict_checks: Dict[str, ConflictCheck] = Field(default={})
    tasks: Dict[str, Task] = Field(default={})
    courts: Dict[str, Court] = Field(default={})

    # --- Per-matter docket entry counters ---
    matter_docket_counters: Dict[str, int] = Field(
        default={},
        description="Per-matter counters for docket entry numbers.",
    )

    # --- Invoice payment tracking (per invoice, running sum of payments) ---
    invoice_payments: Dict[str, int] = Field(
        default={},
        description="Running sum of payments received per invoice in cents.",
    )

    # --- Overdue SOL alerts ---
    overdue_sol_alerts: Dict[str, bool] = Field(
        default={},
        description="Matters flagged with overdue_sol alert.",
    )


DATABASE_SCHEMA = [
    LawFirm, Attorney, Contact, Matter, ContactMatterRole,
    DocketEntry, Document, CalendarEvent, TimeEntry, Expense,
    Invoice, TrustAccount, TrustTransaction, ConflictCheck, Task, Court,
    DocketProConfig,
]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class DocketPro:
    """Legal Practice Management & E-Filing Platform.

    All state lives in self.config (a DocketProConfig instance).
    Tools mutate self.config and return dicts.
    """

    def __init__(self, config: dict):
        self.config = DocketProConfig(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _next_id(self, prefix: str) -> str:
        """Generate the next deterministic ID for a given prefix."""
        self.config.id_counters[prefix] = self.config.id_counters.get(prefix, 0) + 1
        return f"{prefix}_{self.config.id_counters[prefix]}"

    def _next_display_number(self, firm_id: str) -> str:
        """Generate a unique display number YY-NNNNN for a firm's year."""
        year = _year_from_time(self.config.current_time)
        year_str = str(year)
        key = f"{firm_id}_{year_str}"
        cnt = self.config.year_counters["display_number"].get(key, 0) + 1
        self.config.year_counters["display_number"][key] = cnt
        yy = year_str[-2:]
        return f"{yy}-{cnt:05d}"

    def _next_invoice_number(self, firm_id: str) -> str:
        """Generate a unique invoice number INV-YYYY-NNNNNN for a firm's year."""
        year = _year_from_time(self.config.current_time)
        year_str = str(year)
        key = f"{firm_id}_{year_str}"
        cnt = self.config.year_counters["invoice_number"].get(key, 0) + 1
        if cnt > 100_000:
            raise ValueError("Maximum 100,000 invoices per firm per year exceeded")
        self.config.year_counters["invoice_number"][key] = cnt
        return f"INV-{year_str}-{cnt:06d}"

    def _now_iso(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        return _today_str(self.config.current_time)

    def _get_firm(self, firm_id: str) -> LawFirm:
        if firm_id not in self.config.law_firms:
            raise ValueError(f"Law firm '{firm_id}' not found")
        return self.config.law_firms[firm_id]

    def _get_attorney(self, attorney_id: str) -> Attorney:
        if attorney_id not in self.config.attorneys:
            raise ValueError(f"Attorney '{attorney_id}' not found")
        return self.config.attorneys[attorney_id]

    def _get_contact(self, contact_id: str) -> Contact:
        if contact_id not in self.config.contacts:
            raise ValueError(f"Contact '{contact_id}' not found")
        return self.config.contacts[contact_id]

    def _get_matter(self, matter_id: str) -> Matter:
        if matter_id not in self.config.matters:
            raise ValueError(f"Matter '{matter_id}' not found")
        return self.config.matters[matter_id]

    def _get_invoice(self, invoice_id: str) -> Invoice:
        if invoice_id not in self.config.invoices:
            raise ValueError(f"Invoice '{invoice_id}' not found")
        return self.config.invoices[invoice_id]

    def _get_trust_account(self, trust_account_id: str) -> TrustAccount:
        if trust_account_id not in self.config.trust_accounts:
            raise ValueError(f"Trust account '{trust_account_id}' not found")
        return self.config.trust_accounts[trust_account_id]

    def _get_conflict_check(self, conflict_check_id: str) -> ConflictCheck:
        if conflict_check_id not in self.config.conflict_checks:
            raise ValueError(f"Conflict check '{conflict_check_id}' not found")
        return self.config.conflict_checks[conflict_check_id]

    def _get_court(self, court_id: str) -> Court:
        if court_id not in self.config.courts:
            raise ValueError(f"Court '{court_id}' not found")
        return self.config.courts[court_id]

    def _get_task(self, task_id: str) -> Task:
        if task_id not in self.config.tasks:
            raise ValueError(f"Task '{task_id}' not found")
        return self.config.tasks[task_id]

    def _get_calendar_event(self, event_id: str) -> CalendarEvent:
        if event_id not in self.config.calendar_events:
            raise ValueError(f"Calendar event '{event_id}' not found")
        return self.config.calendar_events[event_id]

    def _check_firm_attorney(self, firm_id: str, attorney_id: str) -> Attorney:
        """Validate an attorney exists and belongs to the given firm. Return the attorney."""
        atty = self._get_attorney(attorney_id)
        if atty.firm_id != firm_id:
            raise ValueError(f"Attorney '{attorney_id}' does not belong to firm '{firm_id}'")
        return atty

    def _check_firm_contact(self, firm_id: str, contact_id: str) -> Contact:
        """Validate a contact exists and belongs to the firm."""
        cnt = self._get_contact(contact_id)
        if cnt.firm_id != firm_id:
            raise ValueError(f"Contact '{contact_id}' does not belong to firm '{firm_id}'")
        return cnt

    def _client_trust_balance(self, trust_account_id: str, contact_id: str) -> int:
        """Compute the trust balance for a specific client on a specific account."""
        balance = 0
        for trt in self.config.trust_transactions.values():
            if trt.trust_account_id == trust_account_id and trt.contact_id == contact_id:
                if trt.transaction_type in ("deposit", "interest", "fee_reversal"):
                    balance += trt.amount_cents
                elif trt.transaction_type in ("withdrawal", "disbursement", "transfer"):
                    balance -= trt.amount_cents
        return max(0, balance)

    def _get_matter_clients(self, matter_id: str) -> List[str]:
        """Get all client contact IDs associated with a matter via ContactMatterRole."""
        clients = []
        for cmr in self.config.contact_matter_roles.values():
            if cmr.matter_id == matter_id and cmr.role == "client" and cmr.is_active:
                if cmr.contact_id not in clients:
                    clients.append(cmr.contact_id)
        return clients

    def _check_sol_guard(self, matter: Matter) -> Optional[str]:
        """Check SOL guard. Returns a warning if within 30 days, or raises if overdue."""
        if not matter.statute_of_limitations_date:
            return None
        sol = matter.statute_of_limitations_date
        today = self._today()
        days_until = _days_between(today, sol)
        if days_until < 0:
            # SOL has passed
            if matter.status not in ("closed", "archived"):
                self.config.overdue_sol_alerts[matter.matter_id] = True
                raise ValueError(
                    f"Statute of limitations has passed for matter '{matter.matter_id}'. "
                    f"SOL was {sol}. Matter has overdue_sol alert."
                )
        elif days_until <= 30:
            return (
                f"WARNING: Statute of limitations ({sol}) is within {days_until} days "
                f"for matter '{matter.matter_id}'."
            )
        return None

    def _paginate(self, items: list, page: int, per_page: int) -> dict:
        """Return a paginated result dict."""
        total = len(items)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = items[start:end]
        return {
            "items": page_items,
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": (total + per_page - 1) // per_page if per_page > 0 else 0,
        }

    def _get_next_docket_number(self, matter_id: str) -> int:
        """Get the next docket entry number for a matter."""
        cur = self.config.matter_docket_counters.get(matter_id, 0)
        nxt = cur + 1
        self.config.matter_docket_counters[matter_id] = nxt
        return nxt

    # ------------------------------------------------------------------
    # TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_law_firm(
        self,
        name: str,
        ein: str,
        phone: str,
        address: dict,
        state_bar_id: str,
        practice_areas: Optional[list] = None,
    ) -> dict:
        """Create a new law firm.

        Args:
            name: Firm legal name, 1-200 chars, unique.
            ein: Employer Identification Number, format XX-XXXXXXX.
            phone: Main phone, E.164 format.
            address: Physical address object with line1, line2, city, state, postal_code, country.
            state_bar_id: State bar identifier.
            practice_areas: List of practice areas, max 20.

        Returns:
            The created LawFirm object as a dict.
        """
        if not EIN_PATTERN.match(ein):
            raise ValueError(f"EIN '{ein}' does not match required format XX-XXXXXXX")
        for f in self.config.law_firms.values():
            if f.name == name:
                raise ValueError(f"A law firm with name '{name}' already exists")
        if practice_areas is None:
            practice_areas = []
        if len(practice_areas) > 20:
            raise ValueError("Practice areas list exceeds maximum of 20")
        firm_id = self._next_id("frm")
        firm = LawFirm(
            firm_id=firm_id,
            name=name,
            ein=ein,
            phone=phone,
            address=address,
            state_bar_id=state_bar_id,
            practice_areas=practice_areas,
            is_active=True,
        )
        self.config.law_firms[firm_id] = firm
        return firm.model_dump()

    @tool
    def create_attorney(
        self,
        firm_id: str,
        first_name: str,
        last_name: str,
        email: str,
        phone: str,
        bar_number: str,
        bar_state: str,
        practice_areas: Optional[list] = None,
        role: str = "associate",
        has_dea_number: bool = False,
    ) -> dict:
        """Create an attorney at a firm.

        Args:
            firm_id: FK to LawFirm.
            first_name: Given name, 1-100 chars.
            last_name: Family name, 1-100 chars.
            email: Professional email, valid format.
            phone: Direct phone, E.164 format.
            bar_number: State bar license number, 1-20 chars.
            bar_state: ISO 3166-2 state code.
            practice_areas: Practice specialties, max 10.
            role: Position at firm.
            has_dea_number: Whether DEA-registered.

        Returns:
            The created Attorney object.
        """
        self._get_firm(firm_id)  # validate firm exists
        if role not in VALID_ATTORNEY_ROLES:
            raise ValueError(f"Invalid role '{role}'. Must be one of {VALID_ATTORNEY_ROLES}")
        if practice_areas is None:
            practice_areas = []
        if len(practice_areas) > 10:
            raise ValueError("Practice areas list exceeds maximum of 10")
        # Check bar_number uniqueness per bar_state
        for a in self.config.attorneys.values():
            if a.bar_number == bar_number and a.bar_state == bar_state:
                raise ValueError(
                    f"Bar number '{bar_number}' already exists for state '{bar_state}'"
                )
        attorney_id = self._next_id("atty")
        now = self._now_iso()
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
            has_dea_number=has_dea_number,
            created_at=now,
        )
        self.config.attorneys[attorney_id] = atty
        return atty.model_dump()

    @tool
    def update_attorney(
        self,
        attorney_id: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        practice_areas: Optional[list] = None,
        role: Optional[str] = None,
        is_active: Optional[bool] = None,
        has_dea_number: Optional[bool] = None,
    ) -> dict:
        """Update mutable fields of an attorney.

        Args:
            attorney_id: Attorney to update.
            first_name: New first name.
            last_name: New last name.
            email: New email.
            phone: New phone.
            practice_areas: New list.
            role: New role.
            is_active: Set active status.
            has_dea_number: Set DEA indicator.

        Returns:
            Updated Attorney object.
        """
        atty = self._get_attorney(attorney_id)
        if first_name is not None:
            atty.first_name = first_name
        if last_name is not None:
            atty.last_name = last_name
        if email is not None:
            atty.email = email
        if phone is not None:
            atty.phone = phone
        if practice_areas is not None:
            if len(practice_areas) > 10:
                raise ValueError("Practice areas list exceeds maximum of 10")
            atty.practice_areas = practice_areas
        if role is not None:
            if role not in VALID_ATTORNEY_ROLES:
                raise ValueError(f"Invalid role '{role}'")
            atty.role = role
        if is_active is not None:
            atty.is_active = is_active
        if has_dea_number is not None:
            atty.has_dea_number = has_dea_number
        self.config.attorneys[attorney_id] = atty
        return atty.model_dump()

    @tool
    def list_attorneys(
        self,
        firm_id: str,
        practice_area: Optional[str] = None,
        is_active: Optional[bool] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Return a paginated list of attorneys for a firm.

        Args:
            firm_id: Firm to list attorneys for.
            practice_area: Optional filter by practice area.
            is_active: Optional filter by active status.
            page: Page number.
            per_page: Items per page.

        Returns:
            Paginated result with items list.
        """
        self._get_firm(firm_id)
        results = []
        for a in self.config.attorneys.values():
            if a.firm_id != firm_id:
                continue
            if practice_area is not None and practice_area not in a.practice_areas:
                continue
            if is_active is not None and a.is_active != is_active:
                continue
            results.append(a.model_dump())
        # Sort deterministically
        results.sort(key=lambda x: x["attorney_id"])
        return self._paginate(results, page, per_page)

    @tool
    def create_contact(
        self,
        firm_id: str,
        type: str = "person",
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        company_name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        address: Optional[dict] = None,
        relationship_types: Optional[list] = None,
        date_of_birth: Optional[str] = None,
        ssn_last_four: Optional[str] = None,
        notes: str = "",
    ) -> dict:
        """Create a person or company contact.

        Args:
            firm_id: Owning firm.
            type: 'person' or 'company'.
            first_name: Given name (required if person).
            last_name: Family name (required if person).
            company_name: Organization name (required if company).
            email: Primary email.
            phone: Primary phone.
            address: Primary address dict.
            relationship_types: Roles for this contact.
            date_of_birth: DOB for individuals.
            ssn_last_four: Last 4 SSN digits.
            notes: Freeform notes.

        Returns:
            The created Contact object.
        """
        self._get_firm(firm_id)
        if type not in VALID_CONTACT_TYPES:
            raise ValueError(f"Invalid type '{type}'. Must be 'person' or 'company'.")
        if relationship_types is None:
            relationship_types = []
        if type == "person":
            if not last_name:
                raise ValueError("last_name is required for person contacts")
        elif type == "company":
            if not company_name:
                raise ValueError("company_name is required for company contacts")
        contact_id = self._next_id("cnt")
        now = self._now_iso()
        is_client = "client" in relationship_types
        is_opposing = "opposing_party" in relationship_types
        contact = Contact(
            contact_id=contact_id,
            firm_id=firm_id,
            type=type,
            first_name=first_name,
            last_name=last_name,
            company_name=company_name,
            email=email,
            phone=phone,
            address=address,
            relationship_types=relationship_types,
            is_client=is_client,
            is_opposing_party=is_opposing,
            date_of_birth=date_of_birth,
            ssn_last_four=ssn_last_four,
            notes=notes,
            is_active=True,
            created_at=now,
        )
        self.config.contacts[contact_id] = contact
        return contact.model_dump()

    @tool
    def update_contact(
        self,
        contact_id: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        company_name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        address: Optional[dict] = None,
        relationship_types: Optional[list] = None,
        date_of_birth: Optional[str] = None,
        ssn_last_four: Optional[str] = None,
        notes: Optional[str] = None,
        is_active: Optional[bool] = None,
    ) -> dict:
        """Update mutable fields of a contact.

        Args:
            contact_id: Contact to update.
            first_name: New first name.
            last_name: New last name.
            company_name: New company name.
            email: New email.
            phone: New phone.
            address: New address.
            relationship_types: New relationship types.
            date_of_birth: New DOB.
            ssn_last_four: New SSN last four.
            notes: New notes.
            is_active: Set active status.

        Returns:
            Updated Contact object.
        """
        cnt = self._get_contact(contact_id)
        # Cannot change type
        if first_name is not None:
            cnt.first_name = first_name
        if last_name is not None:
            cnt.last_name = last_name
        if company_name is not None:
            cnt.company_name = company_name
        if email is not None:
            cnt.email = email
        if phone is not None:
            cnt.phone = phone
        if address is not None:
            cnt.address = address
        if relationship_types is not None:
            cnt.relationship_types = relationship_types
            cnt.is_client = "client" in relationship_types
            cnt.is_opposing_party = "opposing_party" in relationship_types
        if date_of_birth is not None:
            cnt.date_of_birth = date_of_birth
        if ssn_last_four is not None:
            cnt.ssn_last_four = ssn_last_four
        if notes is not None:
            cnt.notes = notes
        if is_active is not None:
            cnt.is_active = is_active
        self.config.contacts[contact_id] = cnt
        return cnt.model_dump()

    @tool
    def search_contacts(
        self,
        firm_id: str,
        query: str,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Full-text search across name, company_name, email, phone for a firm.

        Args:
            firm_id: Firm to search within.
            query: Search string.
            page: Page number.
            per_page: Items per page.

        Returns:
            Paginated list of matching Contact objects.
        """
        self._get_firm(firm_id)
        q = query.lower()
        results = []
        for c in self.config.contacts.values():
            if c.firm_id != firm_id:
                continue
            fields = [
                c.first_name or "", c.last_name or "", c.company_name or "",
                c.email or "", c.phone or "",
            ]
            if any(q in f.lower() for f in fields):
                results.append(c.model_dump())
        results.sort(key=lambda x: x["contact_id"])
        return self._paginate(results, page, per_page)

    @tool
    def list_matter_contacts(
        self,
        matter_id: str,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List contacts with their roles for a given matter.

        Args:
            matter_id: Matter to list contacts for.
            page: Page number.
            per_page: Items per page.

        Returns:
            Paginated list of ContactMatterRole objects with contact details.
        """
        self._get_matter(matter_id)
        results = []
        for cmr in self.config.contact_matter_roles.values():
            if cmr.matter_id == matter_id:
                entry = cmr.model_dump()
                # Embed contact details
                if cmr.contact_id in self.config.contacts:
                    entry["contact"] = self.config.contacts[cmr.contact_id].model_dump()
                results.append(entry)
        results.sort(key=lambda x: x["contact_matter_role_id"])
        return self._paginate(results, page, per_page)

    @tool
    def add_contact_to_matter(
        self,
        matter_id: str,
        contact_id: str,
        role: str = "client",
    ) -> dict:
        """Associate a contact with a matter in a specific role.

        Args:
            matter_id: Matter.
            contact_id: Contact.
            role: Role in this matter.

        Returns:
            The created ContactMatterRole object.
        """
        matter = self._get_matter(matter_id)
        cnt = self._get_contact(contact_id)
        # Must belong to same firm
        if matter.firm_id != cnt.firm_id:
            raise ValueError("Contact and matter must belong to the same firm")
        if role not in VALID_CMR_ROLES:
            raise ValueError(f"Invalid role '{role}'")
        # Check for duplicate active role
        for cmr in self.config.contact_matter_roles.values():
            if (cmr.matter_id == matter_id and cmr.contact_id == contact_id
                    and cmr.role == role and cmr.is_active):
                raise ValueError(
                    f"Contact '{contact_id}' already has active role '{role}' on matter '{matter_id}'"
                )
        cmr_id = self._next_id("cmr")
        cmr = ContactMatterRole(
            contact_matter_role_id=cmr_id,
            matter_id=matter_id,
            contact_id=contact_id,
            role=role,
            is_active=True,
        )
        self.config.contact_matter_roles[cmr_id] = cmr
        return cmr.model_dump()

    @tool
    def remove_contact_from_matter(
        self,
        matter_id: str,
        contact_id: str,
        role: str = "client",
    ) -> dict:
        """Remove a contact-role association from a matter (soft: set is_active=false).

        Args:
            matter_id: Matter.
            contact_id: Contact.
            role: Role to remove.

        Returns:
            The updated ContactMatterRole.
        """
        # Find the active role
        target = None
        for cmr in self.config.contact_matter_roles.values():
            if (cmr.matter_id == matter_id and cmr.contact_id == contact_id
                    and cmr.role == role and cmr.is_active):
                target = cmr
                break
        if target is None:
            raise ValueError(
                f"No active role '{role}' for contact '{contact_id}' on matter '{matter_id}'"
            )
        target.is_active = False
        self.config.contact_matter_roles[target.contact_matter_role_id] = target
        return target.model_dump()

    @tool
    def create_matter(
        self,
        firm_id: str,
        title: str,
        type: str = "other",
        lead_attorney_id: str = None,
        client_contact_id: str = None,
        opposing_party_contact_ids: Optional[list] = None,
        billing_method: str = "hourly",
        hourly_rate_cents: int = 0,
        court_id: Optional[str] = None,
        case_number: Optional[str] = None,
        statute_of_limitations_date: Optional[str] = None,
        notes: str = "",
    ) -> dict:
        """Create a new matter in 'intake' status.

        Args:
            firm_id: Owning firm.
            title: Matter title, 1-500 chars.
            type: Practice area category.
            lead_attorney_id: Primary responsible attorney.
            client_contact_id: Primary client contact.
            opposing_party_contact_ids: Opposing parties.
            billing_method: Fee arrangement.
            hourly_rate_cents: Default rate.
            court_id: Court where filed.
            case_number: Court case number.
            statute_of_limitations_date: SOL deadline.
            notes: Internal notes.

        Returns:
            The created Matter object.
        """
        if type not in VALID_MATTER_TYPES:
            raise ValueError(f"Invalid matter type '{type}'")
        if billing_method not in VALID_BILLING_METHODS:
            raise ValueError(f"Invalid billing method '{billing_method}'")
        if billing_method == "flat_fee" and hourly_rate_cents > 100_000_000:
            raise ValueError("Flat fee matters have a maximum of $1,000,000 (100,000,000 cents)")
        if opponent_ids := (opposing_party_contact_ids or []):
            if len(opponent_ids) > 50:
                raise ValueError("Opposing party contact IDs exceed maximum of 50")

        self._get_firm(firm_id)
        lead = self._check_firm_attorney(firm_id, lead_attorney_id)
        client = self._check_firm_contact(firm_id, client_contact_id)

        # Check SOL guard for lead attorney change warning
        sol_warning = None
        if statute_of_limitations_date:
            days_until = _days_between(self._today(), statute_of_limitations_date)
            if 0 <= days_until <= 30:
                sol_warning = (
                    f"WARNING: Statute of limitations ({statute_of_limitations_date}) "
                    f"is within {days_until} days."
                )

        matter_id = self._next_id("mat")
        display_number = self._next_display_number(firm_id)
        now = self._now_iso()
        today = self._today()

        matter = Matter(
            matter_id=matter_id,
            firm_id=firm_id,
            display_number=display_number,
            title=title,
            type=type,
            status="intake",
            open_date=today,
            close_date=None,
            statute_of_limitations_date=statute_of_limitations_date,
            court_id=court_id,
            judge_id=None,
            case_number=case_number,
            lead_attorney_id=lead_attorney_id,
            client_contact_id=client_contact_id,
            opposing_party_contact_ids=opponent_ids or [],
            opposing_counsel_contact_ids=[],
            billing_method=billing_method,
            hourly_rate_cents=hourly_rate_cents,
            contingency_percentage=0.0,
            billable_status="billable",
            is_conflict_cleared=False,
            conflict_check_id=None,
            notes=notes,
            is_confidential=False,
            created_at=now,
            updated_at=now,
        )
        self.config.matters[matter_id] = matter

        # G36 — Check SOL alert on creation (set flag silently, don't block creation)
        if matter.statute_of_limitations_date and matter.status not in ("closed", "archived"):
            days_until = _days_between(self._today(), matter.statute_of_limitations_date)
            if days_until < 0:
                self.config.overdue_sol_alerts[matter.matter_id] = True
            elif days_until <= 30:
                sol_warning = (
                    f"WARNING: Statute of limitations ({matter.statute_of_limitations_date}) "
                    f"is within {days_until} days for matter '{matter.matter_id}'."
                )

        # Auto-add client as ContactMatterRole (G43)
        cmr_id = self._next_id("cmr")
        cmr = ContactMatterRole(
            contact_matter_role_id=cmr_id,
            matter_id=matter_id,
            contact_id=client_contact_id,
            role="client",
            is_active=True,
        )
        self.config.contact_matter_roles[cmr_id] = cmr

        # Auto-trigger conflict check if not cleared (G6)
        if not matter.is_conflict_cleared:
            search_terms = []
            # Search terms from client
            if client.first_name or client.last_name:
                search_terms.append({
                    "type": "person",
                    "first_name": client.first_name or "",
                    "last_name": client.last_name or "",
                    "company_name": None,
                    "value": f"{client.first_name or ''} {client.last_name or ''}".strip(),
                })
            if client.company_name:
                search_terms.append({
                    "type": "company",
                    "first_name": None,
                    "last_name": None,
                    "company_name": client.company_name,
                    "value": client.company_name,
                })
            if client.email:
                search_terms.append({
                    "type": "person",
                    "first_name": None, "last_name": None,
                    "company_name": None, "value": client.email,
                })
            # Also from opposing parties
            for op_id in (opposing_party_contact_ids or []):
                if op_id in self.config.contacts:
                    op = self.config.contacts[op_id]
                    if op.first_name or op.last_name:
                        search_terms.append({
                            "type": "person",
                            "first_name": op.first_name or "",
                            "last_name": op.last_name or "",
                            "company_name": None,
                            "value": f"{op.first_name or ''} {op.last_name or ''}".strip(),
                        })
                    if op.company_name:
                        search_terms.append({
                            "type": "company",
                            "first_name": None, "last_name": None,
                            "company_name": op.company_name, "value": op.company_name,
                        })

            # Deduplicate
            seen = set()
            unique_terms = []
            for t in search_terms:
                key = (t.get("type",""), t.get("value",""))
                if key not in seen:
                    seen.add(key)
                    unique_terms.append(t)

            if unique_terms:
                cc = self._run_conflict_check_internal(
                    firm_id=firm_id,
                    search_terms=unique_terms,
                    initiated_by_attorney_id=lead_attorney_id,
                )
                matter.conflict_check_id = cc.conflict_check_id
                self.config.matters[matter_id] = matter

        result = matter.model_dump()
        if sol_warning:
            result["_warning"] = sol_warning
        return result

    @tool
    def get_attorney(self, attorney_id: str) -> dict:
        """Return a single attorney record.

        Args:
            attorney_id: Attorney ID.

        Returns:
            The Attorney object.
        """
        atty = self._get_attorney(attorney_id)
        return atty.model_dump()

    @tool
    def get_contact(self, contact_id: str) -> dict:
        """Return a single contact record.

        Args:
            contact_id: Contact ID.

        Returns:
            The Contact object.
        """
        cnt = self._get_contact(contact_id)
        return cnt.model_dump()

    @tool
    def get_court(self, court_id: str) -> dict:
        """Return a single court record.

        Args:
            court_id: Court ID.

        Returns:
            The Court object.
        """
        crt = self._get_court(court_id)
        return crt.model_dump()

    @tool
    def get_trust_account(self, trust_account_id: str) -> dict:
        """Return a single trust account record.

        Args:
            trust_account_id: Trust account ID.

        Returns:
            The TrustAccount object.
        """
        ta = self._get_trust_account(trust_account_id)
        return ta.model_dump()

    @tool
    def get_matter(self, matter_id: str) -> dict:
        """Return full Matter with summary counts.

        Args:
            matter_id: Target matter.

        Returns:
            Matter object with extra computed fields.
        """
        matter = self._get_matter(matter_id)
        result = matter.model_dump()

        # Summary counts
        docket_count = sum(1 for d in self.config.docket_entries.values()
                          if d.matter_id == matter_id)
        doc_count = sum(1 for d in self.config.documents.values()
                       if d.matter_id == matter_id)
        te_count = sum(1 for t in self.config.time_entries.values()
                      if t.matter_id == matter_id)
        cal_count = sum(1 for e in self.config.calendar_events.values()
                       if e.matter_id == matter_id)
        task_count = sum(1 for t in self.config.tasks.values()
                        if t.matter_id == matter_id)

        # Trust balance for clients on this matter
        trust_balance = 0
        clients = self._get_matter_clients(matter_id)
        for ta in self.config.trust_accounts.values():
            for cid in clients:
                trust_balance += self._client_trust_balance(ta.trust_account_id, cid)

        result["summary"] = {
            "docket_entries": docket_count,
            "documents": doc_count,
            "time_entries": te_count,
            "calendar_events": cal_count,
            "tasks": task_count,
            "trust_balance_cents": trust_balance,
        }

        # SOL alert
        if matter.matter_id in self.config.overdue_sol_alerts:
            result["overdue_sol"] = True

        return result

    @tool
    def update_matter_status(
        self,
        matter_id: str,
        status: str,
        close_date: Optional[str] = None,
    ) -> dict:
        """Transition matter status per state machine.

        Args:
            matter_id: Target matter.
            status: New status.
            close_date: Required if status=closed.

        Returns:
            Updated Matter object.
        """
        matter = self._get_matter(matter_id)
        old_status = matter.status
        new_status = status

        if new_status not in VALID_MATTER_STATUSES:
            raise ValueError(f"Invalid status '{new_status}'")

        now = self._now_iso()
        today = self._today()

        # --- Define valid transitions ---
        valid_transitions = {
            "intake": {"active", "archived"},
            "active": {"closed", "pending", "stayed"},
            "pending": {"active"},
            "stayed": {"active"},
            "closed": {"active", "archived"},
            "archived": set(),
        }

        if new_status not in valid_transitions.get(old_status, set()):
            raise ValueError(
                f"Cannot transition from '{old_status}' to '{new_status}'. "
                f"Allowed from '{old_status}': {valid_transitions.get(old_status, set())}"
            )

        # --- Precondition checks ---

        # intake -> active: conflict must be cleared (G7), pro bono requires partner approval (G34)
        if old_status == "intake" and new_status == "active":
            if not matter.is_conflict_cleared:
                cc = None
                if matter.conflict_check_id:
                    cc = self._get_conflict_check(matter.conflict_check_id)
                if cc is None or cc.conflict_status not in ("cleared", "waived"):
                    raise ValueError(
                        "Cannot activate matter: conflict check must be cleared or waived"
                    )
            # At least one client contact must exist
            clients = self._get_matter_clients(matter_id)
            if not clients:
                raise ValueError("Cannot activate matter: at least one client Contact must exist")
            # Pro bono check (G34)
            if matter.billing_method == "pro_bono":
                if matter.conflict_check_id:
                    cc = self._get_conflict_check(matter.conflict_check_id)
                    if not cc.approving_attorney_id:
                        raise ValueError(
                            "Pro bono matter requires a partner-level attorney "
                            "approval (approving_attorney_id) in the conflict check resolution"
                        )
                    approving_atty = self._get_attorney(cc.approving_attorney_id)
                    if approving_atty.role != "partner":
                        raise ValueError(
                            "Pro bono matter requires a partner-level attorney approval"
                        )

        # intake -> archived: no time entries, no trust balance (G8)
        if old_status == "intake" and new_status == "archived":
            for te in self.config.time_entries.values():
                if te.matter_id == matter_id:
                    raise ValueError("Cannot archive matter: time entries exist")
            clients = self._get_matter_clients(matter_id)
            for cid in clients:
                for ta in self.config.trust_accounts.values():
                    if self._client_trust_balance(ta.trust_account_id, cid) > 0:
                        raise ValueError(
                            f"Cannot archive matter: client '{cid}' has non-zero trust balance"
                        )

        # active -> closed: all time entries billed, trust balance zero (G9)
        if old_status == "active" and new_status == "closed":
            for te in self.config.time_entries.values():
                if te.matter_id == matter_id and not te.is_billed:
                    raise ValueError(
                        "Cannot close matter: not all time entries are billed"
                    )
            if not close_date:
                raise ValueError("close_date is required when closing a matter")
            clients = self._get_matter_clients(matter_id)
            for cid in clients:
                for ta in self.config.trust_accounts.values():
                    bal = self._client_trust_balance(ta.trust_account_id, cid)
                    if bal > 0:
                        raise ValueError(
                            f"Cannot close matter: client '{cid}' has outstanding "
                            f"trust balance of {bal} cents. Suggest refund disbursement."
                        )

        # active -> stayed: must have court_id and case_number (G10)
        if old_status == "active" and new_status == "stayed":
            if not matter.court_id or not matter.case_number:
                raise ValueError(
                    "Cannot stay matter: court_id and case_number must both be set"
                )

        # closed -> active: within 90 days (G11)
        if old_status == "closed" and new_status == "active":
            if matter.close_date:
                days_since_close = _days_between(matter.close_date, today)
                if days_since_close > 90:
                    raise ValueError(
                        f"Cannot reopen matter: {days_since_close} days since close, "
                        "exceeds 90-day limit"
                    )

        # closed -> archived: at least 90 days since close (G12)
        if old_status == "closed" and new_status == "archived":
            if matter.close_date:
                days_since_close = _days_between(matter.close_date, today)
                if days_since_close < 90:
                    raise ValueError(
                        f"Cannot archive matter: only {days_since_close} days since close, "
                        "must be at least 90 days"
                    )
            else:
                raise ValueError("Cannot archive matter: no close_date set")

        # G36 — Check SOL alert when activating a matter
        if new_status == "active":
            self._check_sol_guard(matter)

        # --- Execute transition ---
        matter.status = new_status
        matter.updated_at = now

        if new_status == "closed":
            matter.close_date = close_date

        self.config.matters[matter_id] = matter
        return matter.model_dump()

    @tool
    def list_matters(
        self,
        firm_id: str,
        status: Optional[str] = None,
        type: Optional[str] = None,
        lead_attorney_id: Optional[str] = None,
        client_contact_id: Optional[str] = None,
        open_date_from: Optional[str] = None,
        open_date_to: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Return paginated list of matters with filters.

        Args:
            firm_id: Firm.
            status: Filter by status.
            type: Filter by matter type.
            lead_attorney_id: Filter by lead attorney.
            client_contact_id: Filter by client.
            open_date_from: Open date range start.
            open_date_to: Open date range end.
            page: Page number.
            per_page: Items per page.

        Returns:
            Paginated list of Matter objects.
        """
        self._get_firm(firm_id)
        results = []
        for m in self.config.matters.values():
            if m.firm_id != firm_id:
                continue
            if status and m.status != status:
                continue
            if type and m.type != type:
                continue
            if lead_attorney_id and m.lead_attorney_id != lead_attorney_id:
                continue
            if client_contact_id and m.client_contact_id != client_contact_id:
                continue
            if open_date_from and m.open_date < open_date_from:
                continue
            if open_date_to and m.open_date > open_date_to:
                continue
            results.append(m.model_dump())
        results.sort(key=lambda x: x["matter_id"])
        return self._paginate(results, page, per_page)

    @tool
    def delete_matter(self, matter_id: str) -> dict:
        """Soft-delete (archive) a matter.

        Args:
            matter_id: Matter to delete/archive.

        Returns:
            Updated Matter with status='archived'.
        """
        matter = self._get_matter(matter_id)
        if matter.status not in ("intake", "active"):
            raise ValueError(
                f"Cannot delete matter in '{matter.status}' status. "
                "Only intake or active matters can be deleted."
            )
        # Check unbilled time entries
        for te in self.config.time_entries.values():
            if te.matter_id == matter_id and not te.is_billed:
                raise ValueError("Cannot delete matter: unbilled time entries exist")
        # Check trust balances
        clients = self._get_matter_clients(matter_id)
        for cid in clients:
            for ta in self.config.trust_accounts.values():
                if self._client_trust_balance(ta.trust_account_id, cid) > 0:
                    raise ValueError(
                        f"Cannot delete matter: client '{cid}' has outstanding trust balance"
                    )
        matter.status = "archived"
        matter.updated_at = self._now_iso()
        self.config.matters[matter_id] = matter
        return matter.model_dump()

    @tool
    def create_docket_entry(
        self,
        matter_id: str,
        entry_date: str,
        entry_type: str = "filing",
        title: str = None,
        filed_by: str = "",
        filed_by_contact_id: Optional[str] = None,
        text: str = "",
        is_sealed: bool = False,
    ) -> dict:
        """Add a docket entry to a matter.

        Args:
            matter_id: Parent matter.
            entry_date: Date of entry (ISO date).
            entry_type: Type of docket entry.
            title: Entry description.
            filed_by: Filer name.
            filed_by_contact_id: Filer contact reference.
            text: Free text.
            is_sealed: Sealed flag.

        Returns:
            The created DocketEntry object.
        """
        matter = self._get_matter(matter_id)

        # Check SOL overdue (G36)
        if matter.matter_id in self.config.overdue_sol_alerts:
            raise ValueError(
                f"Cannot create docket entry: matter has overdue_sol alert. "
                f"Statute of limitations has passed."
            )

        # Matter status check (D2)
        if matter.status not in ("active", "pending", "stayed"):
            raise ValueError(
                f"Cannot create docket entry: matter is in '{matter.status}' status. "
                "Must be active, pending, or stayed."
            )
        # intake check (G14)
        if matter.status == "intake":
            raise ValueError("Cannot create docket entry: matter is in intake status")
        # stayed: only 'order' type allowed (G13)
        if matter.status == "stayed" and entry_type != "order":
            raise ValueError(
                "Cannot create docket entry: matter is stayed. Only 'order' type entries allowed."
            )

        if entry_type not in VALID_DOCKET_ENTRY_TYPES:
            raise ValueError(f"Invalid entry_type '{entry_type}'")

        entry_number = self._get_next_docket_number(matter_id)
        now = self._now_iso()
        dkt_id = self._next_id("dkt")

        de = DocketEntry(
            docket_entry_id=dkt_id,
            matter_id=matter_id,
            entry_number=entry_number,
            entry_date=entry_date,
            entry_type=entry_type,
            title=title or "",
            filed_by=filed_by,
            filed_by_contact_id=filed_by_contact_id,
            text=text,
            document_id=None,
            is_sealed=is_sealed,
            created_at=now,
        )
        self.config.docket_entries[dkt_id] = de
        return de.model_dump()

    @tool
    def list_docket_entries(
        self,
        matter_id: str,
        entry_type: Optional[str] = None,
        entry_date_from: Optional[str] = None,
        entry_date_to: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Return chronological list of docket entries for a matter.

        Args:
            matter_id: Matter.
            entry_type: Filter by type.
            entry_date_from: Filter date start.
            entry_date_to: Filter date end.
            page: Page number.
            per_page: Items per page.

        Returns:
            Paginated list of DocketEntry objects.
        """
        self._get_matter(matter_id)
        results = []
        for de in self.config.docket_entries.values():
            if de.matter_id != matter_id:
                continue
            if entry_type and de.entry_type != entry_type:
                continue
            if entry_date_from and de.entry_date < entry_date_from:
                continue
            if entry_date_to and de.entry_date > entry_date_to:
                continue
            results.append(de.model_dump())
        # Sort by entry_number ascending (chronological)
        results.sort(key=lambda x: x["entry_number"])
        return self._paginate(results, page, per_page)

    @tool
    def upload_document(
        self,
        matter_id: str,
        file_name: str,
        file_size_bytes: int,
        document_type: str = "other",
        uploaded_by_attorney_id: str = None,
        docket_entry_id: Optional[str] = None,
    ) -> dict:
        """Upload a document to a matter, optionally linked to a docket entry.

        Args:
            matter_id: Parent matter.
            file_name: Original filename with extension.
            file_size_bytes: File size in bytes.
            document_type: Category.
            uploaded_by_attorney_id: Attorney uploading.
            docket_entry_id: Link to existing docket entry (optional).

        Returns:
            The created Document object.
        """
        self._get_matter(matter_id)

        # Validate file size (G15)
        if file_size_bytes > MAX_FILE_SIZE_BYTES:
            raise ValueError(
                f"File size {file_size_bytes} exceeds maximum of {MAX_FILE_SIZE_BYTES} bytes (50 MB)"
            )

        # Validate extension (G15)
        ext = file_name.lower()
        dot_idx = ext.rfind(".")
        if dot_idx == -1 or ext[dot_idx:] not in ALLOWED_DOC_EXTENSIONS:
            raise ValueError(
                f"File extension '{ext[dot_idx:] if dot_idx >= 0 else 'none'}' not supported. "
                f"Allowed: {sorted(ALLOWED_DOC_EXTENSIONS)}"
            )

        if document_type not in VALID_DOCUMENT_TYPES:
            raise ValueError(f"Invalid document_type '{document_type}'")

        # Validate attorney
        atty = self._get_attorney(uploaded_by_attorney_id)

        # If linking to a docket entry, validate it exists and has no document (G16)
        if docket_entry_id:
            if docket_entry_id not in self.config.docket_entries:
                raise ValueError(f"Docket entry '{docket_entry_id}' not found")
            de = self.config.docket_entries[docket_entry_id]
            if de.document_id is not None:
                raise ValueError(
                    f"Docket entry '{docket_entry_id}' already has a document attached"
                )

        now = self._now_iso()
        doc_id = self._next_id("doc")

        doc = Document(
            document_id=doc_id,
            matter_id=matter_id,
            docket_entry_id=docket_entry_id,
            file_name=file_name,
            file_size_bytes=file_size_bytes,
            document_type=document_type,
            uploaded_by_attorney_id=uploaded_by_attorney_id,
            uploaded_at=now,
            is_sealed=False,
        )
        self.config.documents[doc_id] = doc

        # Link back from docket entry
        if docket_entry_id:
            de = self.config.docket_entries[docket_entry_id]
            de.document_id = doc_id
            self.config.docket_entries[docket_entry_id] = de

        return doc.model_dump()

    @tool
    def list_documents(
        self,
        matter_id: str,
        document_type: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Return paginated list of documents for a matter.

        Args:
            matter_id: Matter.
            document_type: Filter by type.
            page: Page number.
            per_page: Items per page.

        Returns:
            Paginated list of Document objects.
        """
        self._get_matter(matter_id)
        results = []
        for d in self.config.documents.values():
            if d.matter_id != matter_id:
                continue
            if document_type and d.document_type != document_type:
                continue
            results.append(d.model_dump())
        results.sort(key=lambda x: x["document_id"])
        return self._paginate(results, page, per_page)

    @tool
    def create_calendar_event(
        self,
        matter_id: str,
        title: str,
        event_type: str = "other",
        start_datetime: str = None,
        end_datetime: str = None,
        all_day: bool = False,
        location: Optional[str] = None,
        court_room: Optional[str] = None,
        assigned_attorney_id: str = None,
        is_court_ordered: bool = False,
        reminder_minutes_before: int = 60,
        notes: str = "",
    ) -> dict:
        """Create a calendar event on a matter.

        Args:
            matter_id: Associated matter.
            title: Event title.
            event_type: Type of event.
            start_datetime: Start datetime (ISO 8601).
            end_datetime: End datetime (ISO 8601).
            all_day: All-day flag.
            location: Location.
            court_room: Courtroom number.
            assigned_attorney_id: Attorney responsible.
            is_court_ordered: Whether court-ordered.
            reminder_minutes_before: Minutes before reminder.
            notes: Event notes.

        Returns:
            The created CalendarEvent object.
        """
        matter = self._get_matter(matter_id)
        if event_type not in VALID_EVENT_TYPES:
            raise ValueError(f"Invalid event_type '{event_type}'")
        if start_datetime >= end_datetime:
            raise ValueError("start_datetime must be before end_datetime")

        atty = self._check_firm_attorney(matter.firm_id, assigned_attorney_id)

        # Hearing/conference with court_room: require opposing counsel (G18)
        if event_type in ("hearing", "conference") and court_room:
            if not matter.opposing_counsel_contact_ids:
                raise ValueError(
                    "Cannot create hearing/conference with court_room: "
                    "matter must have at least one opposing counsel contact"
                )

        # Overlap check (G17)
        warning = None
        if not all_day:
            for evt in self.config.calendar_events.values():
                if (evt.assigned_attorney_id == assigned_attorney_id
                        and evt.event_id != "" and not evt.all_day
                        and evt.status not in ("cancelled",)):
                    # Check within 15 minutes
                    evt_start = _parse_date(evt.start_datetime)
                    evt_end = _parse_date(evt.end_datetime)
                    new_start = _parse_date(start_datetime)
                    new_end = _parse_date(end_datetime)

                    # 15-minute buffer
                    buffer = timedelta(minutes=15)
                    if (new_start < evt_end + buffer and new_end > evt_start - buffer):
                        if is_court_ordered:
                            warning = (
                                f"WARNING: Court-ordered event overlaps with existing "
                                f"event '{evt.title}' for attorney '{assigned_attorney_id}'"
                            )
                        else:
                            raise ValueError(
                                f"Overlap conflict: attorney '{assigned_attorney_id}' already has "
                                f"an event '{evt.title}' from {evt.start_datetime} to {evt.end_datetime}"
                            )

        now = self._now_iso()
        evt_id = self._next_id("evt")
        event = CalendarEvent(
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
            status="scheduled",
            notes=notes,
            created_at=now,
        )
        self.config.calendar_events[evt_id] = event
        result = event.model_dump()
        if warning:
            result["_warning"] = warning
        return result

    @tool
    def update_calendar_event_status(
        self,
        event_id: str,
        status: str,
        new_start_datetime: Optional[str] = None,
        new_end_datetime: Optional[str] = None,
    ) -> dict:
        """Transition calendar event status.

        Args:
            event_id: Event to update.
            status: New status.
            new_start_datetime: New start if rescheduled.
            new_end_datetime: New end if rescheduled.

        Returns:
            Updated CalendarEvent object.
        """
        evt = self._get_calendar_event(event_id)

        allowed = {
            "scheduled": {"confirmed", "cancelled", "rescheduled"},
            "confirmed": {"completed", "cancelled", "rescheduled"},
            "rescheduled": {"confirmed", "cancelled"},
            "completed": set(),
            "cancelled": set(),
            "continued": {"completed"},
        }

        if status not in allowed.get(evt.status, set()):
            raise ValueError(
                f"Cannot transition from '{evt.status}' to '{status}'. "
                f"Allowed: {allowed.get(evt.status, set())}"
            )

        # Court-ordered: cannot cancel (G19)
        if evt.is_court_ordered and status == "cancelled":
            raise ValueError(
                "Cannot cancel a court-ordered event. Use 'rescheduled' instead."
            )

        if status == "rescheduled":
            if not new_start_datetime or not new_end_datetime:
                raise ValueError("Rescheduled events require new_start_datetime and new_end_datetime")
            if new_start_datetime >= new_end_datetime:
                raise ValueError("new_start_datetime must be before new_end_datetime")
            evt.start_datetime = new_start_datetime
            evt.end_datetime = new_end_datetime

        evt.status = status
        self.config.calendar_events[event_id] = evt
        return evt.model_dump()

    @tool
    def list_calendar_events(
        self,
        matter_id: Optional[str] = None,
        assigned_attorney_id: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        event_type: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Return paginated list of calendar events.

        Args:
            matter_id: Filter by matter.
            assigned_attorney_id: Filter by attorney.
            date_from: Start date range.
            date_to: End date range.
            event_type: Filter by type.
            status: Filter by status.
            page: Page number.
            per_page: Items per page.

        Returns:
            Paginated list of CalendarEvent objects.
        """
        if matter_id:
            self._get_matter(matter_id)
        results = []
        for evt in self.config.calendar_events.values():
            if matter_id and evt.matter_id != matter_id:
                continue
            if assigned_attorney_id and evt.assigned_attorney_id != assigned_attorney_id:
                continue
            if event_type and evt.event_type != event_type:
                continue
            if status and evt.status != status:
                continue
            if date_from and evt.start_datetime[:10] < date_from:
                continue
            if date_to and evt.start_datetime[:10] > date_to:
                continue
            results.append(evt.model_dump())
        results.sort(key=lambda x: x["start_datetime"])
        return self._paginate(results, page, per_page)

    @tool
    def create_time_entry(
        self,
        matter_id: str,
        attorney_id: str,
        date: str,
        description: str = "",
        quantity_seconds: int = None,
        rate_cents: int = 0,
        billable: bool = True,
    ) -> dict:
        """Record billable/non-billable time.

        Args:
            matter_id: Associated matter.
            attorney_id: Timekeeper attorney.
            date: Date work performed (ISO date).
            description: Description of work.
            quantity_seconds: Duration in seconds.
            rate_cents: Billing rate in cents.
            billable: Whether billable.

        Returns:
            The created TimeEntry object.
        """
        matter = self._get_matter(matter_id)
        atty = self._get_attorney(attorney_id)

        # Must belong to same firm (D3)
        if atty.firm_id != matter.firm_id:
            raise ValueError(f"Attorney '{attorney_id}' does not belong to matter's firm")
        # Must be active (G20)
        if not atty.is_active:
            raise ValueError(f"Attorney '{attorney_id}' is not active and cannot log time")
        if quantity_seconds < 1 or quantity_seconds > 86400:
            raise ValueError("quantity_seconds must be between 1 and 86400")
        if rate_cents < 0 or rate_cents > 1_000_000:
            raise ValueError("rate_cents must be between 0 and 1,000,000")

        # Daily limit check (G21, G37) — across all matters
        total_seconds_on_date = 0
        for te in self.config.time_entries.values():
            if te.attorney_id == attorney_id and te.date == date and te.billable:
                total_seconds_on_date += te.quantity_seconds
        if total_seconds_on_date + quantity_seconds > 86400:
            raise ValueError(
                f"Attorney '{attorney_id}' already has {total_seconds_on_date} billable seconds "
                f"logged on {date}. Adding {quantity_seconds} would exceed the 86400 daily limit."
            )

        calculated_amount = (quantity_seconds * rate_cents) // 3600
        now = self._now_iso()
        tme_id = self._next_id("tme")

        te = TimeEntry(
            time_entry_id=tme_id,
            matter_id=matter_id,
            attorney_id=attorney_id,
            date=date,
            description=description,
            quantity_seconds=quantity_seconds,
            rate_cents=rate_cents,
            calculated_amount_cents=calculated_amount,
            billable=billable,
            is_billed=False,
            invoice_id=None,
            created_at=now,
        )
        self.config.time_entries[tme_id] = te
        return te.model_dump()

    @tool
    def create_expense(
        self,
        matter_id: str,
        attorney_id: str,
        date: str,
        description: str = "",
        amount_cents: int = None,
        expense_type: str = "other",
        billable: bool = True,
    ) -> dict:
        """Record an expense on a matter.

        Args:
            matter_id: Associated matter.
            attorney_id: Attorney who incurred.
            date: Date of expense.
            description: What expense was for.
            amount_cents: Cost in cents.
            expense_type: Category.
            billable: Whether billable.

        Returns:
            The created Expense object.
        """
        matter = self._get_matter(matter_id)
        atty = self._get_attorney(attorney_id)
        if atty.firm_id != matter.firm_id:
            raise ValueError(f"Attorney '{attorney_id}' does not belong to matter's firm")
        if amount_cents < 1 or amount_cents > 10_000_000:
            raise ValueError("amount_cents must be between 1 and 10,000,000")
        if expense_type not in VALID_EXPENSE_TYPES:
            raise ValueError(f"Invalid expense_type '{expense_type}'")

        exp_id = self._next_id("exp")
        exp = Expense(
            expense_id=exp_id,
            matter_id=matter_id,
            attorney_id=attorney_id,
            date=date,
            description=description,
            amount_cents=amount_cents,
            expense_type=expense_type,
            billable=billable,
            is_billed=False,
            invoice_id=None,
        )
        self.config.expenses[exp_id] = exp
        return exp.model_dump()

    @tool
    def list_matter_time_entries(
        self,
        matter_id: str,
        billable: Optional[bool] = None,
        is_billed: Optional[bool] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List all time entries for a matter.

        Args:
            matter_id: Matter.
            billable: Filter by billable flag.
            is_billed: Filter by billed status.
            page: Page number.
            per_page: Items per page.

        Returns:
            Paginated list of TimeEntry objects.
        """
        self._get_matter(matter_id)
        results = []
        for te in self.config.time_entries.values():
            if te.matter_id != matter_id:
                continue
            if billable is not None and te.billable != billable:
                continue
            if is_billed is not None and te.is_billed != is_billed:
                continue
            results.append(te.model_dump())
        results.sort(key=lambda x: x["time_entry_id"])
        return self._paginate(results, page, per_page)

    @tool
    def generate_invoice(
        self,
        matter_id: str,
        include_time_entries_from: Optional[str] = None,
        include_time_entries_to: Optional[str] = None,
        notes: str = "",
    ) -> dict:
        """Generate an invoice from unbilled, billable TimeEntries and Expenses.

        Args:
            matter_id: Matter to bill.
            include_time_entries_from: Start date for time entries.
            include_time_entries_to: End date for time entries.
            notes: Invoice memo.

        Returns:
            The created Invoice object.
        """
        matter = self._get_matter(matter_id)

        # Collect unbilled, billable time entries (G22)
        selected_time_entries = []
        for te in self.config.time_entries.values():
            if te.matter_id != matter_id:
                continue
            if te.is_billed:
                continue
            if not te.billable:
                continue
            if include_time_entries_from and te.date < include_time_entries_from:
                continue
            if include_time_entries_to and te.date > include_time_entries_to:
                continue
            selected_time_entries.append(te)

        # Collect unbilled, billable expenses
        selected_expenses = []
        for exp in self.config.expenses.values():
            if exp.matter_id != matter_id:
                continue
            if exp.is_billed:
                continue
            if not exp.billable:
                continue
            selected_expenses.append(exp)

        if not selected_time_entries and not selected_expenses:
            raise ValueError("No unbilled, billable time entries or expenses found for this matter")

        # Calculate subtotal
        time_subtotal = sum(te.calculated_amount_cents for te in selected_time_entries)
        expense_subtotal = sum(exp.amount_cents for exp in selected_expenses)
        subtotal = time_subtotal + expense_subtotal

        # Create invoice
        inv_id = self._next_id("inv")
        inv_number = self._next_invoice_number(matter.firm_id)
        now = self._now_iso()

        invoice = Invoice(
            invoice_id=inv_id,
            firm_id=matter.firm_id,
            matter_id=matter_id,
            contact_id=matter.client_contact_id,
            invoice_number=inv_number,
            status="draft",
            subtotal_cents=subtotal,
            tax_cents=0,
            total_cents=subtotal,
            balance_due_cents=subtotal,
            issued_date=None,
            due_date=None,
            paid_date=None,
            notes=notes,
            created_at=now,
        )
        self.config.invoices[inv_id] = invoice

        # Mark time entries as billed (G22)
        for te in selected_time_entries:
            te.is_billed = True
            te.invoice_id = inv_id
            self.config.time_entries[te.time_entry_id] = te

        # Mark expenses as billed (G22)
        for exp in selected_expenses:
            exp.is_billed = True
            exp.invoice_id = inv_id
            self.config.expenses[exp.expense_id] = exp

        return invoice.model_dump()

    @tool
    def send_invoice(self, invoice_id: str) -> dict:
        """Transition invoice from 'draft' to 'sent'.

        Args:
            invoice_id: Invoice to send.

        Returns:
            Updated Invoice object.
        """
        inv = self._get_invoice(invoice_id)
        if inv.status != "draft":
            raise ValueError(f"Cannot send invoice in '{inv.status}' status. Must be 'draft'.")
        inv.status = "sent"
        inv.issued_date = self._today()
        self.config.invoices[invoice_id] = inv
        return inv.model_dump()

    @tool
    def record_invoice_payment(
        self,
        invoice_id: str,
        payment_amount_cents: int,
    ) -> dict:
        """Record a payment on an invoice.

        Args:
            invoice_id: Invoice.
            payment_amount_cents: Payment amount in cents.

        Returns:
            Updated Invoice object.
        """
        inv = self._get_invoice(invoice_id)
        if inv.status in ("paid", "void"):
            raise ValueError(f"Cannot record payment on invoice with status '{inv.status}'")
        if payment_amount_cents <= 0:
            raise ValueError("Payment amount must be positive")

        # Track payments
        current_payments = self.config.invoice_payments.get(invoice_id, 0)
        if payment_amount_cents > inv.balance_due_cents:
            raise ValueError(
                f"Payment of {payment_amount_cents} exceeds balance due of {inv.balance_due_cents}"
            )

        new_payments = current_payments + payment_amount_cents
        self.config.invoice_payments[invoice_id] = new_payments
        new_balance = inv.total_cents - new_payments

        inv.balance_due_cents = max(0, new_balance)

        if new_balance == 0:
            inv.status = "paid"
            inv.paid_date = self._today()
        elif new_balance < inv.total_cents:
            inv.status = "partially_paid"

        self.config.invoices[invoice_id] = inv
        return inv.model_dump()

    @tool
    def void_invoice(self, invoice_id: str) -> dict:
        """Void an invoice, resetting associated time entries and expenses.

        Args:
            invoice_id: Invoice to void.

        Returns:
            Updated Invoice object with status='void'.
        """
        inv = self._get_invoice(invoice_id)
        if inv.status == "paid":
            raise ValueError("Cannot void an invoice that has been paid")
        if inv.status == "void":
            raise ValueError("Invoice is already void")

        # Reset all associated time entries (G25)
        for te_id, te in list(self.config.time_entries.items()):
            if te.invoice_id == invoice_id:
                te.is_billed = False
                te.invoice_id = None
                self.config.time_entries[te_id] = te

        # Reset all associated expenses (G25)
        for exp_id, exp in list(self.config.expenses.items()):
            if exp.invoice_id == invoice_id:
                exp.is_billed = False
                exp.invoice_id = None
                self.config.expenses[exp_id] = exp

        inv.status = "void"
        self.config.invoices[invoice_id] = inv
        return inv.model_dump()

    @tool
    def create_trust_account(
        self,
        firm_id: str,
        account_name: str,
        account_number_last_four: str,
        bank_name: str,
        is_iolta: bool = True,
        designated_licensee_id: str = None,
    ) -> dict:
        """Create an IOLTA trust account.

        Args:
            firm_id: Owning firm.
            account_name: Bank account name.
            account_number_last_four: Last 4 digits.
            bank_name: Financial institution.
            is_iolta: IOLTA flag.
            designated_licensee_id: Responsible attorney.

        Returns:
            The created TrustAccount object.
        """
        self._get_firm(firm_id)
        self._check_firm_attorney(firm_id, designated_licensee_id)

        trs_id = self._next_id("trs")
        now = self._now_iso()

        ta = TrustAccount(
            trust_account_id=trs_id,
            firm_id=firm_id,
            account_name=account_name,
            account_number_last_four=account_number_last_four,
            bank_name=bank_name,
            is_iolta=is_iolta,
            current_balance_cents=0,
            designated_licensee_id=designated_licensee_id,
            status="active",
            last_reconciliation_date=None,
            created_at=now,
        )
        self.config.trust_accounts[trs_id] = ta
        return ta.model_dump()

    @tool
    def record_trust_deposit(
        self,
        trust_account_id: str,
        contact_id: str,
        matter_id: Optional[str] = None,
        amount_cents: int = None,
        description: str = "",
        transaction_date: str = None,
        reference: Optional[str] = None,
    ) -> dict:
        """Record a client deposit into trust.

        Args:
            trust_account_id: Account.
            contact_id: Client whose funds.
            matter_id: Associated matter (optional).
            amount_cents: Deposit amount in cents.
            description: Description.
            transaction_date: Date of transaction.
            reference: Reference number.

        Returns:
            The created TrustTransaction object.
        """
        ta = self._get_trust_account(trust_account_id)
        if ta.status != "active":
            raise ValueError(f"Trust account '{trust_account_id}' is not active")
        if amount_cents <= 0:
            raise ValueError("Deposit amount must be positive")
        self._get_contact(contact_id)

        # Calculate new client balance
        current_client_balance = self._client_trust_balance(trust_account_id, contact_id)
        new_client_balance = current_client_balance + amount_cents

        now = self._now_iso()
        trt_id = self._next_id("trt")

        trt = TrustTransaction(
            trust_transaction_id=trt_id,
            trust_account_id=trust_account_id,
            matter_id=matter_id,
            contact_id=contact_id,
            transaction_type="deposit",
            amount_cents=amount_cents,
            running_balance_cents=new_client_balance,
            description=description,
            transaction_date=transaction_date or self._today(),
            reference=reference,
            is_reconciled=False,
            created_at=now,
        )
        self.config.trust_transactions[trt_id] = trt

        # Update account total balance
        ta.current_balance_cents += amount_cents
        self.config.trust_accounts[trust_account_id] = ta

        return trt.model_dump()

    @tool
    def record_trust_disbursement(
        self,
        trust_account_id: str,
        contact_id: str,
        matter_id: Optional[str] = None,
        amount_cents: int = None,
        description: str = "",
        transaction_date: str = None,
        reference: Optional[str] = None,
    ) -> dict:
        """Record a disbursement from trust.

        Args:
            trust_account_id: Account.
            contact_id: Client.
            matter_id: Associated matter (optional).
            amount_cents: Disbursement amount in cents.
            description: Description.
            transaction_date: Date of transaction.
            reference: Reference number.

        Returns:
            The created TrustTransaction object.
        """
        ta = self._get_trust_account(trust_account_id)
        if ta.status != "active":
            raise ValueError(f"Trust account '{trust_account_id}' is not active")
        if amount_cents <= 0:
            raise ValueError("Disbursement amount must be positive")
        self._get_contact(contact_id)

        # Check reconciliation recency (G29)
        if ta.last_reconciliation_date:
            days_since = _days_between(ta.last_reconciliation_date, self._today())
            if days_since >= 35:
                raise ValueError(
                    f"Trust account has not been reconciled in {days_since} days "
                    f"(last: {ta.last_reconciliation_date}). Reconciliation required before disbursement."
                )
        else:
            # If never reconciled and more than 35 days since creation
            days_since_create = _days_between(_date_from_iso(ta.created_at), self._today())
            if days_since_create >= 35:
                raise ValueError(
                    "Trust account has never been reconciled and was created more than 35 days ago. "
                    "Reconciliation required before disbursement."
                )

        # Client fund segregation (G28, G35)
        client_balance = self._client_trust_balance(trust_account_id, contact_id)
        if client_balance < amount_cents:
            raise ValueError(
                f"Insufficient funds: client '{contact_id}' has trust balance of "
                f"{client_balance} cents but disbursement of {amount_cents} cents requested"
            )

        new_client_balance = client_balance - amount_cents
        now = self._now_iso()
        trt_id = self._next_id("trt")

        trt = TrustTransaction(
            trust_transaction_id=trt_id,
            trust_account_id=trust_account_id,
            matter_id=matter_id,
            contact_id=contact_id,
            transaction_type="disbursement",
            amount_cents=amount_cents,
            running_balance_cents=new_client_balance,
            description=description,
            transaction_date=transaction_date or self._today(),
            reference=reference,
            is_reconciled=False,
            created_at=now,
        )
        self.config.trust_transactions[trt_id] = trt

        # Update account total balance
        ta.current_balance_cents -= amount_cents
        self.config.trust_accounts[trust_account_id] = ta

        return trt.model_dump()

    @tool
    def reconcile_trust_account(
        self,
        trust_account_id: str,
        bank_statement_balance_cents: int,
        statement_date: str,
        unreconciled_difference_cents: int = 0,
    ) -> dict:
        """Perform three-way reconciliation of a trust account.

        Args:
            trust_account_id: Account.
            bank_statement_balance_cents: Balance per bank statement.
            statement_date: Statement date.
            unreconciled_difference_cents: Allowed variance (for timing).

        Returns:
            Reconciliation report.
        """
        ta = self._get_trust_account(trust_account_id)

        # Compute sum of client ledger balances
        client_balances = {}
        for trt in self.config.trust_transactions.values():
            if trt.trust_account_id != trust_account_id:
                continue
            cid = trt.contact_id
            if cid not in client_balances:
                client_balances[cid] = 0
            if trt.transaction_type in ("deposit", "interest", "fee_reversal"):
                client_balances[cid] += trt.amount_cents
            elif trt.transaction_type in ("withdrawal", "disbursement", "transfer"):
                client_balances[cid] -= trt.amount_cents

        sum_client_ledgers = sum(max(0, bal) for bal in client_balances.values())
        trust_journal_balance = ta.current_balance_cents
        bank_balance = bank_statement_balance_cents

        # Check discrepancies (G30)
        diff1 = abs(bank_balance - sum_client_ledgers)
        diff2 = abs(bank_balance - trust_journal_balance)
        diff3 = abs(sum_client_ledgers - trust_journal_balance)

        max_diff = max(diff1, diff2, diff3)
        effective_diff = max(0, max_diff - unreconciled_difference_cents)

        if effective_diff > 100:
            return {
                "success": False,
                "trust_account_id": trust_account_id,
                "bank_statement_balance_cents": bank_balance,
                "sum_client_ledgers_cents": sum_client_ledgers,
                "trust_journal_balance_cents": trust_journal_balance,
                "max_discrepancy_cents": max_diff,
                "unreconciled_difference_cents": unreconciled_difference_cents,
                "effective_discrepancy_cents": effective_diff,
                "message": (
                    f"Reconciliation failed: discrepancy of {effective_diff} cents "
                    f"exceeds maximum allowed 100 cents (after accounting for "
                    f"unreconciled_difference of {unreconciled_difference_cents} cents)."
                ),
            }

        # Success — update last_reconciliation_date
        ta.last_reconciliation_date = statement_date
        self.config.trust_accounts[trust_account_id] = ta

        return {
            "success": True,
            "trust_account_id": trust_account_id,
            "bank_statement_balance_cents": bank_balance,
            "sum_client_ledgers_cents": sum_client_ledgers,
            "trust_journal_balance_cents": trust_journal_balance,
            "max_discrepancy_cents": max_diff,
            "unreconciled_difference_cents": unreconciled_difference_cents,
            "effective_discrepancy_cents": effective_diff,
            "last_reconciliation_date": statement_date,
            "message": "Three-way reconciliation successful.",
        }

    @tool
    def get_client_trust_balance(
        self,
        trust_account_id: str,
        contact_id: str,
    ) -> dict:
        """Return the trust balance for a specific client on a specific account.

        Args:
            trust_account_id: Account.
            contact_id: Client contact.

        Returns:
            Dict with balance_cents.
        """
        self._get_trust_account(trust_account_id)
        self._get_contact(contact_id)
        balance = self._client_trust_balance(trust_account_id, contact_id)
        return {
            "trust_account_id": trust_account_id,
            "contact_id": contact_id,
            "balance_cents": balance,
        }

    def _run_conflict_check_internal(
        self,
        firm_id: str,
        search_terms: list,
        initiated_by_attorney_id: str,
    ) -> ConflictCheck:
        """Internal method to run a conflict check and return the ConflictCheck record."""
        now = self._now_iso()
        cnf_id = self._next_id("cnf")
        expires_at_dt = _parse_date(now) + timedelta(days=3)
        expires_at = expires_at_dt.isoformat()

        cc = ConflictCheck(
            conflict_check_id=cnf_id,
            firm_id=firm_id,
            initiated_by_attorney_id=initiated_by_attorney_id,
            search_terms=search_terms,
            status="completed",
            result_summary="no_conflicts",
            potential_matches=[],
            conflict_status=None,
            resolved_by_attorney_id=None,
            approving_attorney_id=None,
            resolution_notes="",
            expires_at=expires_at,
            created_at=now,
        )

        # Search all contacts in the firm for matches
        matches = []
        for c in self.config.contacts.values():
            if c.firm_id != firm_id:
                continue
            c_data = c.model_dump()
            for term in search_terms:
                ttype = term.get("type", "")
                tvalue = term.get("value", "").lower().strip()
                if not tvalue:
                    continue

                match_info = None

                # Person name match
                if ttype == "person":
                    full_name = f"{c.first_name or ''} {c.last_name or ''}".lower().strip()
                    if tvalue and tvalue in full_name:
                        match_info = {
                            "contact_id": c.contact_id,
                            "matter_id": None,
                            "match_type": "name",
                            "match_field": "full_name",
                            "confidence": 0.9,
                        }
                    elif tvalue and c.last_name and tvalue == c.last_name.lower():
                        match_info = {
                            "contact_id": c.contact_id,
                            "matter_id": None,
                            "match_type": "name",
                            "match_field": "last_name",
                            "confidence": 0.7,
                        }
                # Company name match
                if ttype == "company" and c.company_name:
                    if tvalue and tvalue == c.company_name.lower():
                        match_info = {
                            "contact_id": c.contact_id,
                            "matter_id": None,
                            "match_type": "company",
                            "match_field": "company_name",
                            "confidence": 0.95,
                        }
                    elif tvalue and tvalue in c.company_name.lower():
                        match_info = {
                            "contact_id": c.contact_id,
                            "matter_id": None,
                            "match_type": "company",
                            "match_field": "company_name",
                            "confidence": 0.8,
                        }

                # Email match
                if c.email and tvalue and tvalue == c.email.lower():
                    match_info = {
                        "contact_id": c.contact_id,
                        "matter_id": None,
                        "match_type": "email",
                        "match_field": "email",
                        "confidence": 1.0,
                    }

                # Phone match
                if c.phone and tvalue and tvalue == c.phone.lower():
                    match_info = {
                        "contact_id": c.contact_id,
                        "matter_id": None,
                        "match_type": "phone",
                        "match_field": "phone",
                        "confidence": 1.0,
                    }

                if match_info:
                    # Also find matters this contact is associated with
                    for cmr in self.config.contact_matter_roles.values():
                        if cmr.contact_id == c.contact_id and cmr.is_active:
                            match_info["matter_id"] = cmr.matter_id
                            break
                    matches.append(match_info)

        # Also do indirect matching (D5) - find contacts sharing company_name, phone, or email
        indirect_matches = []
        for term in search_terms:
            tvalue = term.get("value", "").lower().strip()
            if not tvalue:
                continue
            # Find contacts that match the term directly
            matched_contact_ids = set()
            for m in matches:
                matched_contact_ids.add(m["contact_id"])

            # For each matched contact, find others sharing company_name, phone, email
            for cid in list(matched_contact_ids):
                if cid not in self.config.contacts:
                    continue
                c = self.config.contacts[cid]
                # Find other contacts sharing company_name
                if c.company_name:
                    for c2 in self.config.contacts.values():
                        if c2.contact_id == cid or c2.firm_id != firm_id:
                            continue
                        if c2.company_name and c2.company_name.lower() == c.company_name.lower():
                            indirect_matches.append({
                                "contact_id": c2.contact_id,
                                "matter_id": None,
                                "match_type": "indirect_company",
                                "match_field": "company_name",
                                "confidence": 0.6,
                            })
                        if c2.phone and c.phone and c2.phone == c.phone:
                            indirect_matches.append({
                                "contact_id": c2.contact_id,
                                "matter_id": None,
                                "match_type": "indirect_phone",
                                "match_field": "phone",
                                "confidence": 0.6,
                            })
                        if c2.email and c.email and c2.email.lower() == c.email.lower():
                            indirect_matches.append({
                                "contact_id": c2.contact_id,
                                "matter_id": None,
                                "match_type": "indirect_email",
                                "match_field": "email",
                                "confidence": 0.6,
                            })

        # Deduplicate matches by contact_id
        seen_contacts = set()
        all_matches = []
        for m in matches + indirect_matches:
            cid = m["contact_id"]
            if cid not in seen_contacts:
                seen_contacts.add(cid)
                all_matches.append(m)

        if all_matches:
            cc.result_summary = "potential_conflict_found"
            cc.potential_matches = all_matches

        self.config.conflict_checks[cnf_id] = cc
        return cc

    @tool
    def run_conflict_check(
        self,
        firm_id: str,
        search_terms: list,
        initiated_by_attorney_id: str,
    ) -> dict:
        """Perform a conflict-of-interest search across all contacts and matters.

        Args:
            firm_id: Firm to search.
            search_terms: List of search term objects with type, first_name, last_name, company_name, value.
            initiated_by_attorney_id: Attorney requesting.

        Returns:
            The created ConflictCheck object.
        """
        self._get_firm(firm_id)
        self._get_attorney(initiated_by_attorney_id)
        if not search_terms:
            raise ValueError("At least one search term is required")

        cc = self._run_conflict_check_internal(firm_id, search_terms, initiated_by_attorney_id)
        return cc.model_dump()

    @tool
    def resolve_conflict_check(
        self,
        conflict_check_id: str,
        conflict_status: str,
        resolved_by_attorney_id: str,
        resolution_notes: str = "",
        approving_attorney_id: Optional[str] = None,
    ) -> dict:
        """Mark a conflict check as cleared, flagged, escalated, or waived.

        Args:
            conflict_check_id: Conflict check to resolve.
            conflict_status: Resolution: cleared, flagged, escalated, waived.
            resolved_by_attorney_id: Attorney resolving.
            resolution_notes: Notes.
            approving_attorney_id: Partner approval for pro bono matters.

        Returns:
            Updated ConflictCheck object.
        """
        cc = self._get_conflict_check(conflict_check_id)
        if cc.status != "completed":
            raise ValueError(f"Conflict check status is '{cc.status}', must be 'completed'")
        if cc.conflict_status is not None:
            raise ValueError("Conflict check has already been resolved")

        # Check expiry (G32)
        if _is_expired(cc.expires_at, self._now_iso()):
            raise ValueError(
                f"Conflict check '{conflict_check_id}' expired on {cc.expires_at}. "
                "Run a new conflict check."
            )

        if conflict_status not in VALID_CONFLICT_RESOLUTIONS:
            raise ValueError(f"Invalid conflict_status '{conflict_status}'")

        self._get_attorney(resolved_by_attorney_id)
        cc.conflict_status = conflict_status
        cc.resolved_by_attorney_id = resolved_by_attorney_id
        cc.resolution_notes = resolution_notes

        # If cleared, update all associated matters (G33)
        if conflict_status == "cleared":
            for m_id, matter in self.config.matters.items():
                if matter.conflict_check_id == conflict_check_id:
                    matter.is_conflict_cleared = True
                    self.config.matters[m_id] = matter

        # Pro bono partner approval check (G34) — done at resolve time, store on record
        if approving_attorney_id:
            approving_atty = self._get_attorney(approving_attorney_id)
            if approving_atty.role != "partner":
                raise ValueError(
                    f"Approving attorney '{approving_attorney_id}' must have role 'partner'"
                )
            cc.approving_attorney_id = approving_attorney_id

        self.config.conflict_checks[conflict_check_id] = cc
        return cc.model_dump()

    @tool
    def get_conflict_check(
        self,
        conflict_check_id: str,
    ) -> dict:
        """Return a conflict check with all potential matches.

        Args:
            conflict_check_id: Conflict check ID.

        Returns:
            Full ConflictCheck object.
        """
        cc = self._get_conflict_check(conflict_check_id)
        return cc.model_dump()

    @tool
    def create_court(
        self,
        name: str,
        court_type: str = "federal_district",
        circuit: Optional[str] = None,
        district: Optional[str] = None,
        location: Optional[str] = None,
    ) -> dict:
        """Create a new court record.

        Args:
            name: Full court name.
            court_type: Jurisdiction type.
            circuit: Federal circuit.
            district: District name.
            location: City, State.

        Returns:
            The created Court object.
        """
        for c in self.config.courts.values():
            if c.name == name:
                raise ValueError(f"A court with name '{name}' already exists")
        if court_type not in VALID_COURT_TYPES:
            raise ValueError(f"Invalid court_type '{court_type}'")

        crt_id = self._next_id("crt")
        court = Court(
            court_id=crt_id,
            name=name,
            court_type=court_type,
            circuit=circuit,
            district=district,
            location=location,
            is_active=True,
        )
        self.config.courts[crt_id] = court
        return court.model_dump()

    @tool
    def list_courts(
        self,
        court_type: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Return paginated list of courts.

        Args:
            court_type: Filter by court type.
            page: Page number.
            per_page: Items per page.

        Returns:
            Paginated list of Court objects.
        """
        results = []
        for c in self.config.courts.values():
            if court_type and c.court_type != court_type:
                continue
            results.append(c.model_dump())
        results.sort(key=lambda x: x["court_id"])
        return self._paginate(results, page, per_page)

    @tool
    def create_task(
        self,
        matter_id: str,
        title: str,
        description: str = "",
        priority: int = 3,
        assignee_attorney_id: str = None,
        due_datetime: Optional[str] = None,
        is_deadline_critical: bool = False,
    ) -> dict:
        """Create a task on a matter.

        Args:
            matter_id: Associated matter.
            title: Task name.
            description: Description.
            priority: 1-5.
            assignee_attorney_id: Responsible attorney.
            due_datetime: Deadline.
            is_deadline_critical: Court-ordered deadline flag.

        Returns:
            The created Task object.
        """
        matter = self._get_matter(matter_id)
        self._check_firm_attorney(matter.firm_id, assignee_attorney_id)

        now = self._now_iso()
        tsk_id = self._next_id("tsk")

        task = Task(
            task_id=tsk_id,
            matter_id=matter_id,
            title=title,
            description=description,
            priority=priority,
            status="not_started",
            assignee_attorney_id=assignee_attorney_id,
            due_datetime=due_datetime,
            completed_at=None,
            is_deadline_critical=is_deadline_critical,
            created_at=now,
        )
        self.config.tasks[tsk_id] = task
        return task.model_dump()

    @tool
    def update_task_status(
        self,
        task_id: str,
        status: str,
    ) -> dict:
        """Transition task status.

        Args:
            task_id: Task to update.
            status: New status.

        Returns:
            Updated Task object.
        """
        task = self._get_task(task_id)

        allowed = {
            "not_started": {"in_progress", "cancelled"},
            "in_progress": {"completed", "cancelled"},
            "completed": set(),
            "cancelled": set(),
            "deferred": {"not_started", "cancelled"},
        }

        if status not in allowed.get(task.status, set()):
            raise ValueError(
                f"Cannot transition from '{task.status}' to '{status}'. "
                f"Allowed: {allowed.get(task.status, set())}"
            )

        task.status = status
        if status == "completed":
            task.completed_at = self._now_iso()

        self.config.tasks[task_id] = task
        return task.model_dump()

    @tool
    def list_tasks(
        self,
        matter_id: Optional[str] = None,
        assignee_attorney_id: Optional[str] = None,
        status: Optional[str] = None,
        priority: Optional[int] = None,
        due_date_from: Optional[str] = None,
        due_date_to: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Return paginated list of tasks.

        Args:
            matter_id: Filter by matter.
            assignee_attorney_id: Filter by assignee.
            status: Filter by status.
            priority: Filter by priority.
            due_date_from: Due date range start.
            due_date_to: Due date range end.
            page: Page number.
            per_page: Items per page.

        Returns:
            Paginated list of Task objects.
        """
        if matter_id:
            self._get_matter(matter_id)
        results = []
        for t in self.config.tasks.values():
            if matter_id and t.matter_id != matter_id:
                continue
            if assignee_attorney_id and t.assignee_attorney_id != assignee_attorney_id:
                continue
            if status and t.status != status:
                continue
            if priority is not None and t.priority != priority:
                continue
            if due_date_from and (not t.due_datetime or t.due_datetime[:10] < due_date_from):
                continue
            if due_date_to and (not t.due_datetime or t.due_datetime[:10] > due_date_to):
                continue
            results.append(t.model_dump())
        results.sort(key=lambda x: x["task_id"])
        return self._paginate(results, page, per_page)


TOOL_CLASS = DocketPro
