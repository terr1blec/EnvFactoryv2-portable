from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Date helpers (all deterministic; no wall clock)
# ---------------------------------------------------------------------------

WEEKDAYS = {"Mon", "Tue", "Wed", "Thu", "Fri"}


def _parse_date(s: str) -> date:
    """Parse a YYYY-MM-DD date string."""
    return date.fromisoformat(s)


def _parse_dt(s: str) -> datetime:
    """Parse an ISO-8601 timestamp (may include tz suffix)."""
    # Replace Z with +00:00 for fromisoformat
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _iso_dt(dt: datetime) -> str:
    """Format a datetime as ISO-8601 with Z suffix."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _today(config) -> str:
    """Derive ReportingProfile today from current_time."""
    return _parse_dt(config.current_time).date().isoformat()


def _add_calendar_days(d: date, n: int) -> date:
    return d + timedelta(days=n)


def _add_business_days(d: date, n: int) -> date:
    days = 0
    cur = d
    while days < n:
        cur = cur + timedelta(days=1)
        if cur.strftime("%a") in WEEKDAYS:
            days += 1
    return cur


def _fiscal_period_from_end(report_period_end: str) -> str:
    """Derive fiscal_period label from a period-end date."""
    d = _parse_date(report_period_end)
    if d.month == 12 and d.day == 31:
        return f"FY{d.year}"
    quarter = (d.month - 1) // 3 + 1
    return f"Q{quarter}-{d.year}"


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

SUBMISSION_TYPES = [
    {"submission_type": "10-K", "is_fee_bearing": False, "section": "Exchange Act §13(a)", "base_type": "10-K"},
    {"submission_type": "10-K/A", "is_fee_bearing": False, "section": "Exchange Act §13(a)", "base_type": "10-K"},
    {"submission_type": "10-Q", "is_fee_bearing": False, "section": "Exchange Act §13(a)", "base_type": "10-Q"},
    {"submission_type": "10-Q/A", "is_fee_bearing": False, "section": "Exchange Act §13(a)", "base_type": "10-Q"},
    {"submission_type": "8-K", "is_fee_bearing": False, "section": "Exchange Act §13(a)", "base_type": "8-K"},
    {"submission_type": "8-K/A", "is_fee_bearing": False, "section": "Exchange Act §13(a)", "base_type": "8-K"},
    {"submission_type": "DEF 14A", "is_fee_bearing": True, "section": "Exchange Act §14(a)", "base_type": "DEF 14A"},
    {"submission_type": "SC 13G", "is_fee_bearing": False, "section": "Exchange Act §13(d)", "base_type": "SC 13G"},
    {"submission_type": "3", "is_fee_bearing": False, "section": "Exchange Act §16(a)", "base_type": "3"},
    {"submission_type": "4", "is_fee_bearing": False, "section": "Exchange Act §16(a)", "base_type": "4"},
    {"submission_type": "5", "is_fee_bearing": False, "section": "Exchange Act §16(a)", "base_type": "5"},
    {"submission_type": "S-8", "is_fee_bearing": True, "section": "Securities Act §5", "base_type": "S-8"},
    {"submission_type": "S-4", "is_fee_bearing": True, "section": "Securities Act §5", "base_type": "S-4"},
    {"submission_type": "424B3", "is_fee_bearing": False, "section": "Securities Act §5", "base_type": "424B3"},
    {"submission_type": "144", "is_fee_bearing": False, "section": "Securities Act §4(a)(1)", "base_type": "144"},
]

EIGHTK_ITEMS = [
    {"item_code": "1.01", "label": "Entry into a Material Definitive Agreement", "filed_or_furnished": "filed"},
    {"item_code": "1.02", "label": "Termination of a Material Definitive Agreement", "filed_or_furnished": "filed"},
    {"item_code": "1.03", "label": "Bankruptcy or Receivership", "filed_or_furnished": "filed"},
    {"item_code": "2.01", "label": "Completion of Acquisition or Disposition of Assets", "filed_or_furnished": "filed"},
    {"item_code": "2.02", "label": "Results of Operations and Financial Condition", "filed_or_furnished": "furnished"},
    {"item_code": "2.03", "label": "Creation of a Direct Financial Obligation", "filed_or_furnished": "filed"},
    {"item_code": "2.04", "label": "Triggering Events That Accelerate or Increase Financial Obligations", "filed_or_furnished": "filed"},
    {"item_code": "3.01", "label": "Notice of Delisting or Failure to Satisfy Listing Rule", "filed_or_furnished": "filed"},
    {"item_code": "4.01", "label": "Changes in Registrant's Certifying Accountant", "filed_or_furnished": "filed"},
    {"item_code": "4.02", "label": "Non-Reliance on Previously Issued Financial Statements", "filed_or_furnished": "filed"},
    {"item_code": "5.02", "label": "Departure of Directors or Certain Officers; Election of Directors", "filed_or_furnished": "filed"},
    {"item_code": "5.03", "label": "Amendments to Articles or Bylaws; Change in Fiscal Year", "filed_or_furnished": "filed"},
    {"item_code": "5.05", "label": "Amendment to Registrant's Code of Ethics", "filed_or_furnished": "filed"},
    {"item_code": "5.07", "label": "Submission of Matters to a Vote of Security Holders", "filed_or_furnished": "filed"},
    {"item_code": "7.01", "label": "Regulation FD Disclosure", "filed_or_furnished": "furnished"},
    {"item_code": "9.01", "label": "Financial Statements and Exhibits", "filed_or_furnished": "filed"},
]

FILER_CATEGORIES = [
    {"filer_category": "large_accelerated", "min_public_float_usd": 700000000.0,
     "form_10_k_days": 60, "form_10_q_days": 40, "label": "Public float >= $700M"},
    {"filer_category": "accelerated", "min_public_float_usd": 75000000.0,
     "form_10_k_days": 75, "form_10_q_days": 40, "label": "Public float $75M-$700M"},
    {"filer_category": "non_accelerated", "min_public_float_usd": 0.0,
     "form_10_k_days": 90, "form_10_q_days": 45, "label": "Public float < $75M"},
    {"filer_category": "smaller_reporting_company", "min_public_float_usd": 0.0,
     "form_10_k_days": 90, "form_10_q_days": 45, "label": "SRC: <= $250M float or <= $100M revenue"},
]

INSIDER_TRANSACTION_CODES = [
    {"transaction_code": "P", "label": "Purchase", "category": "acquisition", "use_for_confidential": False},
    {"transaction_code": "S", "label": "Sale", "category": "disposition", "use_for_confidential": False},
    {"transaction_code": "G", "label": "Gift", "category": "transfer", "use_for_confidential": False},
    {"transaction_code": "A", "label": "Grant or other acquisition", "category": "acquisition", "use_for_confidential": True},
    {"transaction_code": "M", "label": "Exercise or conversion of derivative security", "category": "derivative", "use_for_confidential": True},
    {"transaction_code": "X", "label": "Exercise out-of-the-money derivative", "category": "derivative", "use_for_confidential": True},
    {"transaction_code": "D", "label": "Disposition to the issuer", "category": "disposition", "use_for_confidential": False},
    {"transaction_code": "F", "label": "Payment of exercise price or tax by delivering securities", "category": "disposition", "use_for_confidential": False},
    {"transaction_code": "C", "label": "Conversion of derivative security", "category": "derivative", "use_for_confidential": True},
    {"transaction_code": "L", "label": "Small acquisition under Rule 16a-6", "category": "acquisition", "use_for_confidential": False},
    {"transaction_code": "J", "label": "Other transaction", "category": "other", "use_for_confidential": False},
    {"transaction_code": "W", "label": "Disposition by will or intestate succession", "category": "disposition", "use_for_confidential": False},
]

DOCUMENT_FORMATS = [
    {"format": "html", "extensions": ["htm", "html"], "role": "cover_and_exhibits", "label": "HTML document"},
    {"format": "ascii", "extensions": ["htm"], "role": "cover_and_exhibits", "label": "Plain ASCII text"},
    {"format": "ixbrl", "extensions": ["htm"], "role": "cover_and_exhibits", "label": "Inline XBRL"},
    {"format": "xml", "extensions": ["xml"], "role": "xbrl_exhibits", "label": "XBRL exhibit (XML)"},
    {"format": "pdf", "extensions": ["pdf"], "role": "exhibits_only", "label": "PDF exhibit (not cover)"},
]

EDGAR_ERROR_CATEGORIES = [
    {"error_category": "header", "description": "Invalid accession number or filer field"},
    {"error_category": "document_format", "description": "Non-EDGAR-compliant HTML / cover formatting"},
    {"error_category": "fee", "description": "Missing or understated registration fee"},
    {"error_category": "xbrl_validation", "description": "Inline XBRL / XBRL exhibit errors"},
    {"error_category": "sequencing", "description": "Documents out of required submission order"},
]

EXCHANGES = [
    {"exchange": "NYSE", "label": "New York Stock Exchange"},
    {"exchange": "NASDAQ", "label": "NASDAQ Stock Market"},
]

DEADLINE_KINDS = [
    {"kind": "10-Q", "subject_type": "filing", "regulation_citation": "Reg. S-K / Form 10-Q Instruction"},
    {"kind": "10-K", "subject_type": "filing", "regulation_citation": "Reg. S-K / Form 10-K Instruction"},
    {"kind": "8-K", "subject_type": "corporate_event", "regulation_citation": "Form 8-K General Instruction"},
    {"kind": "form_3", "subject_type": "insider", "regulation_citation": "Exchange Act §16(a)"},
    {"kind": "form_4", "subject_type": "insider_transaction", "regulation_citation": "Exchange Act §16(a)"},
    {"kind": "form_5", "subject_type": "insider", "regulation_citation": "Exchange Act §16(a) / Form 5 General Instruction"},
    {"kind": "def_14a", "subject_type": "meeting", "regulation_citation": "Proxy Rules / Exchange Act §14(a)"},
    {"kind": "sc_13g", "subject_type": "insider", "regulation_citation": "Schedule 13G General Instruction C"},
]

REGISTRATION_FEE_RATES = [
    {"effective_from": "2024-10-01", "rate_per_million_usd": 147.60},
    {"effective_from": "2025-04-01", "rate_per_million_usd": 148.00},
    {"effective_from": "2025-10-01", "rate_per_million_usd": 147.60},
]

REFERENCE_TABLES = {
    "submission_type": SUBMISSION_TYPES,
    "eightk_item": EIGHTK_ITEMS,
    "filer_category": FILER_CATEGORIES,
    "insider_transaction_code": INSIDER_TRANSACTION_CODES,
    "document_format": DOCUMENT_FORMATS,
    "edgar_error_category": EDGAR_ERROR_CATEGORIES,
    "exchange": EXCHANGES,
    "deadline_kind": DEADLINE_KINDS,
    "registration_fee_rate": REGISTRATION_FEE_RATES,
}


def _ref_error(msg: str, code: str = "REF-001", status: int = 400) -> dict:
    return {"error": {"code": code, "message": msg, "status": status}}


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class PolicyWindows(BaseModel):
    form_10_k_days: Dict[str, int] = Field(default={
        "large_accelerated": 60, "accelerated": 75,
        "non_accelerated": 90, "smaller_reporting_company": 90,
    }, description="10-K due day counts by filer category")
    form_10_q_days: Dict[str, int] = Field(default={
        "large_accelerated": 40, "accelerated": 40,
        "non_accelerated": 45, "smaller_reporting_company": 45,
    }, description="10-Q due day counts by filer category")
    form_8_k_business_days: int = Field(default=4, ge=1, description="8-K business-day filing window")
    form_3_calendar_days: int = Field(default=10, ge=1, description="Form 3 calendar-day window")
    form_4_business_days: int = Field(default=2, ge=1, description="Form 4 business-day window")
    form_4_de_minimis_extension_days: int = Field(default=3, ge=0, description="Additional business days for scheduled 10b5-1 trades")
    form_5_days_after_fye: int = Field(default=45, ge=1, description="Form 5 days after fiscal year end")
    proxy_dissemination_calendar_days: int = Field(default=10, ge=1, description="Dissemination days before meeting")
    sc_13g_annual_days_after_cye: int = Field(default=45, ge=1, description="SC 13G days after calendar year end")


class ReportingProfile(BaseModel):
    desk_id: str = Field(default="sec_desk_01", description="Stable desk identifier")
    company_name: str = Field(default="Acme Corporation", description="Registrant legal name")
    cik: str = Field(default="0000320193", pattern=r"^\d{10}$", description="10-digit EDGAR CIK")
    ticker: str = Field(default="ACME", description="Trading symbol")
    exchange: str = Field(default="NYSE", description="NYSE or NASDAQ; header field only")
    sic_code: str = Field(default="3674", description="SIC industry code")
    filer_category: str = Field(default="large_accelerated",
                                pattern=r"^(large_accelerated|accelerated|non_accelerated|smaller_reporting_company)$",
                                description="Filer category determining 10-K/10-Q day counts")
    fiscal_year_end: str = Field(default="12-31", description="MM-DD fiscal year end")
    public_float_usd: float = Field(default=1200000000.0, ge=0, description="Public float dollar value")
    registration_fee_rate_usd: float = Field(default=147.6, ge=0, description="Fee rate per $1,000,000")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Deadline policy windows")


class Insider(BaseModel):
    insider_id: str = Field(..., description="Stable insider identifier")
    name: str = Field(..., description="Insider legal name")
    cik: str = Field(..., pattern=r"^\d{10}$", description="10-digit EDGAR CIK")
    role: str = Field(..., pattern=r"^(director|officer|ten_percent_holder|officer_and_director|director_by_deputization)$",
                      description="Section 16 role")
    officer_title: Optional[str] = Field(default=None, description="Title if officer role")
    form_3_due_date: Optional[str] = Field(default=None, description="Date Form 3 is due")
    form_3_filed: bool = Field(default=False, description="Whether initial Form 3 has been accepted")
    is_section_16: bool = Field(default=True, description="Whether subject to Section 16")
    is_institutional_10pct: bool = Field(default=False, description="Institutional 10% holder")
    signing_authority: bool = Field(default=False, description="Signing authority for filings")
    status: str = Field(default="active", pattern=r"^(active|former|deceased)$", description="Insider status")


class CorporateEvent(BaseModel):
    event_id: str = Field(..., description="Stable event identifier")
    event_type: str = Field(..., description="Category of triggering event")
    triggered_at: str = Field(..., description="ISO timestamp when event occurred")
    description: str = Field(..., description="Free-form description")
    reported_items: List[str] = Field(default=[], description="8-K item codes the event maps to")
    insider_ids: List[str] = Field(default=[], description="Affected insider IDs")
    material_amount_usd: Optional[float] = Field(default=None, ge=0, description="Material dollar amount")
    furnished_only: bool = Field(default=False, description="True if all items are furnished-not-filed")
    obligation_status: str = Field(default="open", pattern=r"^(open|filed)$", description="Obligation status")
    created_at: str = Field(..., description="ISO timestamp created")


class InsiderTransaction(BaseModel):
    txn_id: str = Field(..., description="Stable transaction identifier")
    insider_id: str = Field(..., description="Insider who executed")
    execution_date: str = Field(..., description="Trade execution date")
    settlement_date: str = Field(..., description="Settlement date")
    security_title: str = Field(..., description="Title of security traded")
    transaction_code: str = Field(..., pattern=r"^[PGSAMXDCFLJW]$", description="Form 4 transaction code")
    shares: int = Field(..., ge=0, description="Number of shares")
    price_per_share: float = Field(..., ge=0, description="Price per share")
    is_derivative: bool = Field(default=False, description="Whether derivative")
    is_10b5_1: bool = Field(default=False, description="Whether under 10b5-1 plan")
    discretionary: bool = Field(default=True, description="Whether discretionary")
    form_4_due_at: str = Field(..., description="Date Form 4 is due")
    form_4_obligation_status: str = Field(default="open", pattern=r"^(open|filed)$", description="Obligation status")


class FilingDocument(BaseModel):
    document_id: str = Field(..., description="Stable document identifier")
    filing_id: str = Field(..., description="Parent filing")
    doc_name: str = Field(..., description="EDGAR document name")
    document_type: str = Field(..., description="Document type")
    format: str = Field(..., pattern=r"^(html|ascii|ixbrl|xml|pdf)$", description="Document format")
    size_bytes: int = Field(..., ge=0, description="Size in bytes")
    is_signed: bool = Field(default=False, description="Whether signed")
    is_xbrl: bool = Field(default=False, description="Whether XBRL")
    sha256: str = Field(..., description="SHAR-256 hash of content")
    status: str = Field(default="attached", pattern=r"^(attached|rejected|corrected)$", description="Document status")


class Fee(BaseModel):
    fee_id: str = Field(..., description="Stable fee identifier")
    filing_id: str = Field(..., description="Parent filing")
    submission_type: str = Field(..., description="Form type the fee applies to")
    proposed_max_aggregate_offering_price_usd: float = Field(..., ge=0, description="Proposed offer price")
    fee_rate_usd: float = Field(..., ge=0, description="Rate per $1,000,000")
    fee_total_usd: float = Field(..., ge=0, description="Computed total fee")
    fee_table: List[dict] = Field(default=[], description="Per-tranche breakdown")
    computed_at: str = Field(..., description="ISO timestamp of computation")


class AccessionConfirmation(BaseModel):
    confirm_id: str = Field(..., description="Stable confirmation identifier")
    filing_id: str = Field(..., description="Parent filing")
    accession_number: str = Field(..., description="EDGAR accession number")
    edgar_status: str = Field(default="FILED", description="FILED")
    acceptance_datetime: str = Field(..., description="ISO timestamp of acceptance")
    returned_filer_cik: str = Field(..., description="CIK returned by EDGAR")
    document_errors: List[str] = Field(default=[], description="Per-document errors")


class SubmissionRejection(BaseModel):
    rejection_id: str = Field(..., description="Stable rejection identifier")
    filing_id: str = Field(..., description="Parent filing")
    error_code: str = Field(..., description="EDGAR error code")
    error_message: str = Field(..., description="Human-readable error")
    error_category: str = Field(..., pattern=r"^(header|document_format|fee|xbrl_validation|sequencing)$",
                                description="Error category")
    rejected_at: str = Field(..., description="ISO timestamp of rejection")
    correction_required: bool = Field(default=True, description="Whether correction required")


class ShareholderMeeting(BaseModel):
    meeting_id: str = Field(..., description="Stable meeting identifier")
    meeting_date: str = Field(..., description="Date of shareholder meeting")
    record_date: str = Field(..., description="Record date")
    def_14a_filed: bool = Field(default=False, description="Whether DEF 14A has been filed")
    meeting_type: str = Field(default="annual", pattern=r"^(annual|special)$", description="Meeting type")
    voting_items: List[str] = Field(default=[], description="List of voting matters")


class FilingEvent(BaseModel):
    event_id: str = Field(..., description="Stable event identifier")
    filing_id: str = Field(..., description="Parent filing")
    type: str = Field(..., description="Event type")
    origin: str = Field(..., description="Tool that produced the event")
    created_at: str = Field(..., description="ISO timestamp")
    payload_ref: Optional[str] = Field(default=None, description="Reference to associated payload")


class Filing(BaseModel):
    filing_id: str = Field(..., description="Stable filing identifier")
    accession_number: Optional[str] = Field(default=None, description="EDGAR accession number")
    submission_type: str = Field(..., description="Submission type")
    form_type: str = Field(..., description="Derived base form type")
    fiscal_period: Optional[str] = Field(default=None, description="Fiscal period label")
    event_items: List[str] = Field(default=[], description="8-K item codes covered")
    report_period_end: Optional[str] = Field(default=None, description="Fiscal period end date")
    filer_category: str = Field(..., description="Filer category snapshot")
    documents: List[FilingDocument] = Field(default=[], description="Attached documents")
    fee: Optional[Fee] = Field(default=None, description="Fee record if fee-bearing")
    is_amendment_of: Optional[str] = Field(default=None, description="Parent filing if amendment")
    amendment_number: Optional[int] = Field(default=None, ge=1, description="Amendment sequence number")
    submitted_at: Optional[str] = Field(default=None, description="ISO timestamp submitted")
    accepted_at: Optional[str] = Field(default=None, description="ISO timestamp accepted")
    filed_at: Optional[str] = Field(default=None, description="ISO timestamp filed")
    status: str = Field(default="draft", pattern=r"^(draft|ready|submitted|accepted|rejected|corrected|filed)$",
                        description="Submission status")
    edgar_status: Optional[str] = Field(default=None, pattern=r"^(PENDING|FILED|REJECTED)$", description="EDGAR status")
    error_code: Optional[str] = Field(default=None, description="EDGAR error code on rejection")
    error_message: Optional[str] = Field(default=None, description="EDGAR error message on rejection")
    error_category: Optional[str] = Field(default=None, description="EDGAR error category")
    correction_required: bool = Field(default=False, description="Whether correction required before resubmission")
    dispatch_mode: str = Field(default="test", pattern=r"^(test|live)$", description="Dispatch mode")
    insider_id: Optional[str] = Field(default=None, description="Insider for Section 16 forms")
    amendment_reason: Optional[str] = Field(default=None, description="Reason for amendment")
    created_at: str = Field(..., description="ISO timestamp created")
    updated_at: str = Field(..., description="ISO timestamp of last mutation")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-10-03T09:00:00Z", description="Current time as ISO-8601")
    profile: ReportingProfile = Field(default_factory=ReportingProfile, description="Registrant identity and policy")
    insiders: Dict[str, Insider] = Field(default={}, description="Insiders keyed by insider_id")
    corporate_events: Dict[str, CorporateEvent] = Field(default={}, description="Corporate events keyed by event_id")
    insider_transactions: Dict[str, InsiderTransaction] = Field(default={}, description="Insider transactions keyed by txn_id")
    filings: Dict[str, Filing] = Field(default={}, description="Filings keyed by filing_id")
    assessments: Dict[str, AccessionConfirmation] = Field(default={}, description="Acceptance confirmations by confirm_id")
    rejections: Dict[str, SubmissionRejection] = Field(default={}, description="Submission rejections by rejection_id")
    meetings: Dict[str, ShareholderMeeting] = Field(default={
        "mtg_0001": ShareholderMeeting(
            meeting_id="mtg_0001", meeting_date="2027-06-15", record_date="2027-05-15",
            def_14a_filed=False, meeting_type="annual",
            voting_items=["Election of Directors", "Ratification of Independent Auditors"],
        ),
    }, description="Shareholder meetings by meeting_id")
    filing_events: List[FilingEvent] = Field(default=[], description="Append-only audit ledger")
    # ID counters
    insider_seq: int = Field(default=1, ge=1, description="Next insider id sequence")
    txn_seq: int = Field(default=1, ge=1, description="Next transaction id sequence")
    event_seq: int = Field(default=1, ge=1, description="Next corporate event sequence")
    filing_seq: int = Field(default=1, ge=1, description="Next filing id sequence")
    doc_seq: int = Field(default=1, ge=1, description="Next document id sequence")
    fee_seq: int = Field(default=1, ge=1, description="Next fee id sequence")
    confirm_seq: int = Field(default=1, ge=1, description="Next confirmation sequence")
    rejection_seq: int = Field(default=1, ge=1, description="Next rejection sequence")
    eventlog_seq: int = Field(default=1, ge=1, description="Next filing-event sequence")
    accession_seq: int = Field(default=1, ge=1, description="Next accession sequence (6-digit)")
    meeting_seq: int = Field(default=2, ge=1, description="Next meeting id sequence")


DATABASE_SCHEMA = [
    PolicyWindows, ReportingProfile, Insider, CorporateEvent, InsiderTransaction,
    FilingDocument, Fee, AccessionConfirmation, SubmissionRejection, ShareholderMeeting,
    FilingEvent, Filing, MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/insiders", "/corporate_events", "/insider_transactions", "/filings",
        "/assessments", "/rejections", "/meetings", "/filing_events",
        "/current_time",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/insiders/*/insider_id", "/corporate_events/*/event_id",
        "/insider_transactions/*/txn_id", "/filings/*/filing_id",
        "/filings/*/accession_number",
    ],
    "collections": {
        "/insiders": {"key": "insider_id", "counter": "/insider_seq"},
        "/corporate_events": {"key": "event_id", "counter": "/event_seq"},
        "/insider_transactions": {"key": "txn_id", "counter": "/txn_seq"},
        "/filings": {"key": "filing_id", "counter": "/filing_seq"},
        "/meetings": {"key": "meeting_id", "counter": "/meeting_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for author inspection."""
    seen = set()
    for fid, filing in (after.get("filings") or {}).items():
        acc = (filing or {}).get("accession_number")
        if acc:
            if acc in seen:
                raise ValueError(
                    f"Filing {fid} reuses accession number {acc}; accession numbers must be globally unique.")
            seen.add(acc)
        if filing and filing.get("status") == "filed" and not acc:
            raise ValueError(
                f"Filing {fid} is marked filed but has no accession number; every filed report requires one.")
    return None


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class SecEdgarReportingDesk:
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # --------------------------- helpers ---------------------------

    def _now(self) -> str:
        return _iso_dt(_parse_dt(self.config.current_time))

    def _today(self) -> date:
        return _parse_dt(self.config.current_time).date()

    def _insider(self, insider_id: str) -> Optional[Insider]:
        return self.config.insiders.get(insider_id)

    def _filing(self, filing_id: str) -> Optional[Filing]:
        return self.config.filings.get(filing_id)

    def _append_event(self, filing_id: str, etype: str, origin: str, payload_ref: Optional[str] = None):
        idx = self.config.eventlog_seq
        self.config.eventlog_seq += 1
        ev = FilingEvent(
            event_id=f"evl_{idx:04d}",
            filing_id=filing_id,
            type=etype,
            origin=origin,
            created_at=self._now(),
            payload_ref=payload_ref,
        )
        self.config.filing_events.append(ev)

    def _allocation_error(self, message: str, code: str = "RES-409", status: int = 409) -> dict:
        return {"error": {"code": code, "message": message, "status": status}}

    def _fee_rate_for(self, as_of_date: str) -> float:
        """Latest rate <= as_of_date (or the earliest if none)."""
        d = _parse_date(as_of_date)
        applicable = [r for r in REGISTRATION_FEE_RATES if _parse_date(r["effective_from"]) <= d]
        if not applicable:
            return REGISTRATION_FEE_RATES[0]["rate_per_million_usd"]
        applicable.sort(key=lambda r: r["effective_from"])
        return applicable[-1]["rate_per_million_usd"]

    def _is_fee_bearing(self, submission_type: str) -> bool:
        for st in SUBMISSION_TYPES:
            if st["submission_type"] == submission_type:
                return st["is_fee_bearing"]
        return False

    def _base_type(self, submission_type: str) -> str:
        for st in SUBMISSION_TYPES:
            if st["submission_type"] == submission_type:
                return st["base_type"]
        return submission_type

    def _validate_document_format(self, doc_name: str, format: str, document_type: str) -> Optional[str]:
        """Return an error message if invalid, else None."""
        fmt_info = next((f for f in DOCUMENT_FORMATS if f["format"] == format), None)
        if fmt_info is None:
            return f"Unknown document format: {format}"
        ext = doc_name.split(".")[-1].lower() if "." in doc_name else ""
        allowed_exts = fmt_info["extensions"]
        if ext not in allowed_exts:
            return f"doc_name .{ext} does not match format {format} (expected extensions {allowed_exts})"
        if format == "pdf" and not document_type.startswith("EX-"):
            return f"doc_name .pdf uses format pdf but document_type {document_type} is not an exhibit-only type"
        return None

    def _filing_ready(self, filing: Filing) -> Optional[str]:
        """Validate the package is complete; return error message or None."""
        if filing.status not in ("draft", "ready"):
            return f"Filing {filing.filing_id} is in status {filing.status}; must be draft or ready to submit"
        if not filing.documents:
            return f"Filing {filing.filing_id} has no documents attached"
        # cover document required
        base = self._base_type(filing.submission_type)
        has_cover = any(d.document_type == base for d in filing.documents)
        if not has_cover:
            return f"Filing {filing.filing_id} is missing a {base} cover document"
        if self._is_fee_bearing(filing.submission_type) and filing.fee is None:
            return f"Filing {filing.filing_id} is fee-bearing ({filing.submission_type}) but has no computed fee"
        return None

    def _validate_package_for_submission(self, filing: Filing) -> Optional[dict]:
        """Deterministic EDGAR rejection simulation.

        Returns an error dict with error_code/category/message if the package is
        defective, else None.
        """
        # Scan documents for defects in deterministic order.
        for d in filing.documents:
            if d.format == "pdf" and d.document_type == self._base_type(filing.submission_type):
                return {
                    "error_code": "DOC-FMT-001",
                    "error_category": "document_format",
                    "error_message": (f"Submission is invalid because the {filing.form_type} cover document "
                                      f"is not in EDGAR-compliant HTML; correct the header format and resubmit."),
                }
            if d.format == "xml" and not d.is_xbrl:
                return {
                    "error_code": "DOC-XBRL-003",
                    "error_category": "xbrl_validation",
                    "error_message": "An XML document was submitted without inline XBRL validation metadata.",
                }
            if d.is_xbrl and d.format == "pdf":
                return {
                    "error_code": "DOC-XBRL-004",
                    "error_category": "xbrl_validation",
                    "error_message": "XBRL exhibit cannot be a PDF document.",
                }
        # sequencing: cover must be first
        base = self._base_type(filing.submission_type)
        cover_indices = [i for i, d in enumerate(filing.documents) if d.document_type == base]
        if cover_indices and cover_indices[0] != 0:
            return {
                "error_code": "SEQ-001",
                "error_category": "sequencing",
                "error_message": "The cover document must be the first document in the submission package.",
            }
        # fee
        if self._is_fee_bearing(filing.submission_type):
            if filing.fee is None:
                return {
                    "error_code": "FEE-002",
                    "error_category": "fee",
                    "error_message": f"Submission type {filing.submission_type} is fee-bearing but no fee was computed.",
                }
            # current rate check
            current_rate = self._fee_rate_for(self._today().isoformat())
            if abs(filing.fee.fee_rate_usd - current_rate) > 1e-9:
                return {
                    "error_code": "FEE-003",
                    "error_category": "fee",
                    "error_message": (f"The registration fee was computed at ${filing.fee.fee_rate_usd:.2f}/M "
                                      f"but the §6(b) rate in effect today is ${current_rate:.2f}/M; "
                                      f"recompute at the correct rate."),
                }
        return None

    def _register_filed(self, filing: Filing, origin: str):
        """Mark a filing as filed, returning confirmation."""
        accession = self._next_accession()
        now = self._now()
        filing.accession_number = accession
        filing.status = "filed"
        filing.edgar_status = "FILED"
        filing.accepted_at = now
        filing.filed_at = now
        filing.updated_at = now
        filing.error_code = None
        filing.error_message = None
        filing.error_category = None
        filing.correction_required = False
        idx = self.config.confirm_seq
        self.config.confirm_seq += 1
        cfm = AccessionConfirmation(
            confirm_id=f"cfm_{idx:04d}",
            filing_id=filing.filing_id,
            accession_number=accession,
            edgar_status="FILED",
            acceptance_datetime=now,
            returned_filer_cik=self.config.profile.cik,
            document_errors=[],
        )
        self.config.assessments[cfm.confirm_id] = cfm
        self._append_event(filing.filing_id, "accepted", origin, cfm.confirm_id)
        self._discharge_obligations(filing)
        return cfm

    def _next_accession(self) -> str:
        while True:
            seq = self.config.accession_seq
            self.config.accession_seq += 1
            this_year = self._today().year % 100
            cand = f"{self.config.profile.cik}-{this_year:02d}-{seq:06d}"
            # ensure uniqueness against all stored filings
            if not any(f.accession_number == cand for f in self.config.filings.values()):
                return cand

    def _reject(self, filing: Filing, error_code: str, error_category: str, error_message: str, origin: str):
        now = self._now()
        filing.status = "rejected"
        filing.edgar_status = "REJECTED"
        filing.accession_number = None
        filing.error_code = error_code
        filing.error_message = error_message
        filing.error_category = error_category
        filing.correction_required = True
        filing.updated_at = now
        idx = self.config.rejection_seq
        self.config.rejection_seq += 1
        rej = SubmissionRejection(
            rejection_id=f"rej_{idx:04d}",
            filing_id=filing.filing_id,
            error_code=error_code,
            error_message=error_message,
            error_category=error_category,
            rejected_at=now,
            correction_required=True,
        )
        self.config.rejections[rej.rejection_id] = rej
        # mark documents rejected
        for d in filing.documents:
            d.status = "rejected"
        filing.correction_required = True
        self._append_event(filing.filing_id, "rejected", origin, rej.rejection_id)
        return rej

    def _discharge_obligations(self, filing: Filing):
        """When a filing reaches filed, discharge covered obligations."""
        if filing.submission_type == "8-K" or filing.submission_type == "8-K/A":
            base = filing.submission_type.split("/")[0]
            if base == "8-K":
                self._discharge_8k(filing)
        elif filing.submission_type == "3":
            self._discharge_form3(filing)
        elif filing.submission_type == "4":
            self._discharge_form4(filing)
        elif filing.submission_type == "5":
            self._discharge_form5(filing)
        elif filing.submission_type in ("10-Q", "10-Q/A"):
            pass  # periodic deadlines computed from filing state directly
        elif filing.submission_type in ("10-K", "10-K/A"):
            pass
        elif filing.submission_type == "DEF 14A":
            self._discharge_proxy(filing)
        elif filing.submission_type == "SC 13G":
            self._discharge_sc13g(filing)

    def _discharge_8k(self, filing: Filing):
        covered = set(filing.event_items)
        for ev in self.config.corporate_events.values():
            if ev.obligation_status == "open" and set(ev.reported_items) <= covered:
                ev.obligation_status = "filed"

    def _discharge_form3(self, filing: Filing):
        if filing.insider_id:
            insider = self._insider(filing.insider_id)
            if insider:
                insider.form_3_filed = True

    def _discharge_form4(self, filing: Filing):
        if filing.insider_id:
            for txn in self.config.insider_transactions.values():
                if txn.insider_id == filing.insider_id and txn.form_4_obligation_status == "open":
                    txn.form_4_obligation_status = "filed"

    def _discharge_form5(self, filing: Filing):
        if filing.insider_id:
            pass

    def _discharge_proxy(self, filing: Filing):
        # filing.linked meeting
        for mtg in self.config.meetings.values():
            if not mtg.def_14a_filed:
                mtg.def_14a_filed = True
                return

    def _discharge_sc13g(self, filing: Filing):
        if filing.insider_id:
            insider = self._insider(filing.insider_id)
            if insider:
                insider.status = "active"  # no-op marker; 13G scored via filing existence

    def _periodic_open_for(self, submission_type: str, report_period_end: str, exclude: Optional[str] = None) -> bool:
        """True if a non-terminal filing of the same type/period exists (G2)."""
        base = submission_type.replace("/A", "")
        for fid, f in self.config.filings.items():
            if f.filing_id == exclude:
                continue
            if f.report_period_end != report_period_end:
                continue
            fbase = f.submission_type.replace("/A", "")
            if fbase != base:
                continue
            if f.status in ("draft", "ready", "submitted", "rejected"):
                return True
        return False

    def _corporate_event_item_obligation_status(self, event: CorporateEvent) -> str:
        """The event's 8-K obligation status considering all filed 8-K filings (G9)."""
        covered = set()
        for f in self.config.filings.values():
            if f.status == "filed" and (f.submission_type == "8-K" or f.submission_type == "8-K/A"):
                covered.update(f.event_items)
        return "filed" if set(event.reported_items) <= covered else "open"

    # --------------------------- Reference & profile ---------------------------

    @tool
    def get_reporting_profile(self) -> dict:
        """Retrieve the registrant's identity and policy configuration used to derive all deadlines and fees.

        Returns:
            The ReportingProfile with today derived from current_time.
        """
        p = self.config.profile
        return {
            "desk_id": p.desk_id,
            "company_name": p.company_name,
            "cik": p.cik,
            "ticker": p.ticker,
            "exchange": p.exchange,
            "sic_code": p.sic_code,
            "filer_category": p.filer_category,
            "fiscal_year_end": p.fiscal_year_end,
            "public_float_usd": p.public_float_usd,
            "registration_fee_rate_usd": p.registration_fee_rate_usd,
            "policy_windows": p.policy_windows.model_dump(),
            "today": self._today().isoformat(),
        }

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Discover valid controlled-vocabulary inputs for a reference table.

        Args:
            table: Reference table name.

        Returns:
            ReferenceTable with items and total_results.
        """
        if table not in REFERENCE_TABLES:
            valid_tables = [
                "submission_type", "eightk_item", "filer_category",
                "insider_transaction_code", "document_format", "edgar_error_category",
                "exchange", "deadline_kind", "registration_fee_rate",
            ]
            return _ref_error(
                f"Unknown reference table: {table}. Valid tables: {', '.join(valid_tables)}"
            )
        items = REFERENCE_TABLES[table]
        return {"table": table, "total_results": len(items), "items": items}

    # --------------------------- Obligations calendar ---------------------------

    def _build_deadlines(self) -> List[dict]:
        """Recompute all Deadline records from live state."""
        deadlines: List[dict] = []
        today = self._today()
        pw = self.config.profile.policy_windows

        # --- periodic 10-K/10-Q ---
        filed_10k = {f.report_period_end for f in self.config.filings.values()
                     if f.status == "filed" and f.submission_type in ("10-K", "10-K/A")}
        filed_10q = {f.report_period_end for f in self.config.filings.values()
                     if f.status == "filed" and f.submission_type in ("10-Q", "10-Q/A")}
        # iterate over all filings to derive due dates for open periods
        for f in self.config.filings.values():
            if not f.report_period_end:
                continue
            if f.status == "filed":
                continue
            d = _parse_date(f.report_period_end)
            if f.submission_type in ("10-K", "10-K/A"):
                days = pw.form_10_k_days.get(self.config.profile.filer_category, 60)
                due = _add_calendar_days(d, days)
                deadlines.append({
                    "deadline_id": f"dl_10k_{f.filing_id}",
                    "kind": "10-K",
                    "subject_type": "filing",
                    "subject_id": f.filing_id,
                    "fiscal_period": f.fiscal_period,
                    "basis_date": f.report_period_end,
                    "due_at": due.isoformat(),
                    "days_remaining": (due - today).days,
                    "status": "overdue" if due < today else "open",
                    "consequence": "late-filed if not EDGAR-accepted by 5:30 p.m. ET on due date",
                    "regulation_citation": "Reg. S-K / Form 10-K Instruction",
                })
            elif f.submission_type in ("10-Q", "10-Q/A"):
                days = pw.form_10_q_days.get(self.config.profile.filer_category, 40)
                due = _add_calendar_days(d, days)
                deadlines.append({
                    "deadline_id": f"dl_10q_{f.filing_id}",
                    "kind": "10-Q",
                    "subject_type": "filing",
                    "subject_id": f.filing_id,
                    "fiscal_period": f.fiscal_period,
                    "basis_date": f.report_period_end,
                    "due_at": due.isoformat(),
                    "days_remaining": (due - today).days,
                    "status": "overdue" if due < today else "open",
                    "consequence": "late-filed if not EDGAR-accepted by 5:30 p.m. ET on due date",
                    "regulation_citation": "Reg. S-K / Form 10-Q Instruction",
                })

        # --- 8-K: one deadline per open CorporateEvent (G9), earliest remaining item ---
        for ev in self.config.corporate_events.values():
            ev_status = self._corporate_event_item_obligation_status(ev)
            # also consider open non-filed 8-K drafts covering items
            open_drafts = any(
                (f.status in ("draft", "ready", "submitted", "rejected") and f.submission_type == "8-K"
                 and set(f.event_items).intersection(set(ev.reported_items)))
                for f in self.config.filings.values()
            )
            if ev_status != "filed" or open_drafts:
                triggered_d = _parse_dt(ev.triggered_at).date()
                due = _add_business_days(triggered_d, pw.form_8_k_business_days)
                deadlines.append({
                    "deadline_id": f"dl_8k_{ev.event_id}",
                    "kind": "8-K",
                    "subject_type": "corporate_event",
                    "subject_id": ev.event_id,
                    "event_type": ev.event_type,
                    "basis_date": triggered_d.isoformat(),
                    "due_at": due.isoformat(),
                    "days_remaining": (due - today).days,
                    "status": "overdue" if due < today else "open",
                    "consequence": "late-filed if not EDGAR-accepted within 4 business days of the event",
                    "regulation_citation": "Form 8-K General Instruction",
                })

        # --- Form 3: insiders with unfiled, due Form 3 ---
        for ins in self.config.insiders.values():
            if ins.form_3_due_date and not ins.form_3_filed:
                due = _parse_date(ins.form_3_due_date)
                deadlines.append({
                    "deadline_id": f"dl_f3_{ins.insider_id}",
                    "kind": "form_3",
                    "subject_type": "insider",
                    "subject_id": ins.insider_id,
                    "insider": ins.insider_id,
                    "basis_date": ins.form_3_due_date,
                    "due_at": due.isoformat(),
                    "days_remaining": (due - today).days,
                    "status": "overdue" if due < today else "open",
                    "consequence": "Exchange Act §16(a) liability if Form 3 not accepted within 10 calendar days",
                    "regulation_citation": "Exchange Act §16(a)",
                })

        # --- Form 4: open transactions (G6 reads persisted form_4_due_at) ---
        for txn in self.config.insider_transactions.values():
            if txn.form_4_obligation_status != "open":
                continue
            due = _parse_date(txn.form_4_due_at)
            deadlines.append({
                "deadline_id": f"dl_f4_{txn.txn_id}",
                "kind": "form_4",
                "subject_type": "insider_transaction",
                "subject_id": txn.txn_id,
                "insider": txn.insider_id,
                "transaction_code": txn.transaction_code,
                "basis_date": txn.execution_date,
                "due_at": due.isoformat(),
                "days_remaining": (due - today).days,
                "status": "overdue" if due < today else "open",
                "consequence": "Exchange Act §16(b) liability if Form 4 not accepted within 2 business days",
                "regulation_citation": "Exchange Act §16(a)",
            })

        # --- Form 5: insiders eligible for annual filing, not yet filed ---
        # Form 5 due 45 days after FYE for annual aggregation. We create one per
        # current fiscal year for each active insider who has not yet filed a Form 5.
        fye = self.config.profile.fiscal_year_end  # "12-31"
        fye_month, fye_day = fye.split("-")
        # current fiscal year based on today
        fy = today.year if (today.month, today.day) >= (int(fye_month), int(fye_day)) else today.year - 1
        fye_date = date(fy, int(fye_month), int(fye_day))
        due = _add_calendar_days(fye_date, pw.form_5_days_after_fye)
        for ins in self.config.insiders.values():
            if ins.status == "former":
                continue
            # Form 5 obligation exists for active insiders who had transactions
            had_txns = any(t.insider_id == ins.insider_id for t in self.config.insider_transactions.values())
            if not had_txns:
                continue
            form5_filed = any(
                f.status == "filed" and f.submission_type == "5"
                and f.fiscal_period == f"FY{fy}" and f.insider_id == ins.insider_id
                for f in self.config.filings.values()
            )
            if form5_filed:
                continue
            deadlines.append({
                "deadline_id": f"dl_f5_{ins.insider_id}_{fy}",
                "kind": "form_5",
                "subject_type": "insider",
                "subject_id": ins.insider_id,
                "insider": ins.insider_id,
                "basis_date": fye_date.isoformat(),
                "due_at": due.isoformat(),
                "days_remaining": (due - today).days,
                "status": "overdue" if due < today else "open",
                "consequence": "Exchange Act §16(a) liability if Form 5 not accepted within 45 days after fiscal year end",
                "regulation_citation": "Exchange Act §16(a) / Form 5 General Instruction",
            })

        # --- Proxy DEF 14A ---
        for mtg in self.config.meetings.values():
            meeting_d = _parse_date(mtg.meeting_date)
            dissemination = _add_calendar_days(meeting_d, -pw.proxy_dissemination_calendar_days)
            due = dissemination
            filed = self._proxy_filed(mtg.meeting_id)
            deadlines.append({
                "deadline_id": f"dl_px_{mtg.meeting_id}",
                "kind": "def_14a",
                "subject_type": "meeting",
                "subject_id": mtg.meeting_id,
                "basis_date": mtg.meeting_date,
                "due_at": due.isoformat(),
                "days_remaining": (due - today).days,
                "status": "filed" if filed else ("overdue" if due < today else "open"),
                "consequence": "DEF 14A must be filed at or before dissemination, which is 10 calendar days before the meeting",
                "regulation_citation": "Proxy Rules / Exchange Act §14(a)",
            })

        # --- SC 13G annual ---
        cye = date(today.year, 12, 31)
        due = _add_calendar_days(cye, pw.sc_13g_annual_days_after_cye)
        for ins in self.config.insiders.values():
            if not ins.is_institutional_10pct:
                continue
            sc13g_filed = any(
                f.status == "filed" and f.submission_type == "SC 13G" and f.insider_id == ins.insider_id
                and f.fiscal_period == f"CY{today.year}"
                for f in self.config.filings.values()
            )
            if sc13g_filed:
                continue
            deadlines.append({
                "deadline_id": f"dl_g13_{ins.insider_id}_{today.year}",
                "kind": "sc_13g",
                "subject_type": "insider",
                "subject_id": ins.insider_id,
                "insider": ins.insider_id,
                "basis_date": cye.isoformat(),
                "due_at": due.isoformat(),
                "days_remaining": (due - today).days,
                "status": "overdue" if due < today else "open",
                "consequence": "Schedule 13G annual beneficial ownership report due within 45 days after calendar year end",
                "regulation_citation": "Schedule 13G General Instruction C",
            })

        return deadlines

    def _proxy_filed(self, meeting_id: str) -> bool:
        for f in self.config.filings.values():
            if f.status == "filed" and f.submission_type == "DEF 14A":
                return True
        return self.config.meetings.get(meeting_id, ShareholderMeeting(meeting_id="x", meeting_date="2050-01-01", record_date="2050-01-01")).def_14a_filed

    @tool
    def list_obligations(self, kind: Optional[str] = None, horizon_days: int = 90,
                         include_overdue: bool = True, insider_id: Optional[str] = None) -> dict:
        """Show what is due next by deadline kind — the desk's disclosure calendar.

        Args:
            kind: Deadline kind filter (10-Q, 10-K, 8-K, form_3, form_4, form_5, def_14a, sc_13g); null for all.
            horizon_days: Look-ahead window in days from today.
            include_overdue: Whether to include overdue obligations.
            insider_id: If set, restrict to this insider's obligations.

        Returns:
            Deadline rows with total_results.
        """
        if kind is not None:
            known = {k["kind"] for k in DEADLINE_KINDS}
            if kind not in known:
                return _ref_error(f"Unknown deadline kind: {kind}", code="REF-002")
        today = self._today()
        rows = self._build_deadlines()
        out = []
        for row in rows:
            if kind and row["kind"] != kind:
                continue
            if insider_id and row.get("insider") != insider_id:
                continue
            if row["status"] == "overdue" and not include_overdue:
                continue
            dr = row["days_remaining"]
            if dr > horizon_days:
                continue
            if row["status"] == "overdue" and not include_overdue:
                continue
            out.append(row)
        # sort deterministically
        out.sort(key=lambda r: (r["due_at"], r["deadline_id"]))
        result = {
            "deadlines": out,
            "total_results": len(out),
        }
        return result

    # --------------------------- Insiders ---------------------------

    @tool
    def list_insiders(self, role: Optional[str] = None, status: Optional[str] = None,
                      form_3_pending_only: bool = False) -> dict:
        """List Section 16 filers and their obligation status.

        Args:
            role: Filter by role.
            status: Filter by status.
            form_3_pending_only: Only insiders with an unfiled, due Form 3.

        Returns:
            Insider records with total_results.
        """
        valid_roles = {"director", "officer", "ten_percent_holder", "officer_and_director", "director_by_deputization"}
        if role is not None and role not in valid_roles:
            return _ref_error(f"Invalid role: {role}", code="INSIDER-VAL-002")
        valid_status = {"active", "former", "deceased"}
        if status is not None and status not in valid_status:
            return _ref_error(f"Invalid status: {status}", code="INSIDER-VAL-003")
        today = self._today()
        out = []
        for ins in self.config.insiders.values():
            if role and ins.role != role:
                continue
            if status and ins.status != status:
                continue
            if form_3_pending_only:
                if ins.form_3_filed:
                    continue
                if ins.form_3_due_date and _parse_date(ins.form_3_due_date) < today:
                    pass
                else:
                    continue
            out.append(self._insider_payload(ins))
        out.sort(key=lambda r: r["insider_id"])
        return {"insiders": out, "total_results": len(out)}

    def _insider_payload(self, ins: Insider) -> dict:
        return {
            "insider_id": ins.insider_id,
            "name": ins.name,
            "cik": ins.cik,
            "role": ins.role,
            "officer_title": ins.officer_title,
            "form_3_due_date": ins.form_3_due_date,
            "form_3_filed": ins.form_3_filed,
            "is_section_16": ins.is_section_16,
            "is_institutional_10pct": ins.is_institutional_10pct,
            "signing_authority": ins.signing_authority,
            "status": ins.status,
        }

    @tool
    def get_insider(self, insider_id: str) -> dict:
        """Retrieve detailed Insider state including their transactions and open Form obligations.

        Args:
            insider_id: Insider to retrieve.

        Returns:
            Insider record with transactions and open_obligations.
        """
        ins = self._insider(insider_id)
        if ins is None:
            return {"error": {"code": "INSIDER-404", "message": f"Insider not found: {insider_id}", "status": 404}}
        payload = self._insider_payload(ins)
        txns = [t for t in self.config.insider_transactions.values() if t.insider_id == insider_id]
        txns.sort(key=lambda t: t.txn_id)
        payload["transactions"] = [
            {
                "txn_id": t.txn_id,
                "execution_date": t.execution_date,
                "security_title": t.security_title,
                "transaction_code": t.transaction_code,
                "shares": t.shares,
                "price_per_share": t.price_per_share,
                "is_derivative": t.is_derivative,
                "is_10b5_1": t.is_10b5_1,
                "discretionary": t.discretionary,
                "form_4_due_at": t.form_4_due_at,
                "form_4_obligation_status": t.form_4_obligation_status,
            }
            for t in txns
        ]
        # open obligations
        today = self._today()
        open_obs = []
        if ins.form_3_due_date and not ins.form_3_filed:
            due = _parse_date(ins.form_3_due_date)
            open_obs.append({
                "kind": "form_3", "subject_id": ins.insider_id,
                "due_at": due.isoformat(), "days_remaining": (due - today).days,
                "status": "overdue" if due < today else "open",
            })
        for t in txns:
            if t.form_4_obligation_status == "open":
                due = _parse_date(t.form_4_due_at)
                open_obs.append({
                    "kind": "form_4", "subject_id": t.txn_id,
                    "due_at": due.isoformat(), "days_remaining": (due - today).days,
                    "status": "overdue" if due < today else "open",
                })
        payload["open_obligations"] = open_obs
        return payload

    @tool
    def record_insider(self, name: str, role: str, officer_title: Optional[str] = None,
                       became_insider_date: Optional[str] = None, is_section_16: bool = True,
                       is_institutional_10pct: bool = False) -> dict:
        """Onboard a Section 16 filer and open their initial Form 3 obligation.

        Args:
            name: Insider legal name.
            role: director | officer | ten_percent_holder | officer_and_director | director_by_deputization.
            officer_title: Title if officer role.
            became_insider_date: Date the person became an insider; Form 3 due 10 days later.
            is_section_16: Whether subject to Section 16.
            is_institutional_10pct: Whether this is an institutional 10% holder.

        Returns:
            The created Insider.
        """
        valid_roles = {"director", "officer", "ten_percent_holder", "officer_and_director", "director_by_deputization"}
        if not name or not name.strip():
            return _ref_error("name must be a non-empty string", code="INSIDER-VAL-004")
        if role not in valid_roles:
            return {"error": {"code": "INSIDER-VAL-001", "message": f"Role '{role}' is not a valid Section 16 role", "status": 400}}
        if is_institutional_10pct:
            role = "ten_percent_holder"
        if not became_insider_date:
            became_insider_date = self._today().isoformat()
        try:
            became = _parse_date(became_insider_date)
        except ValueError:
            return _ref_error(f"Invalid became_insider_date: {became_insider_date}", code="INSIDER-VAL-005")
        if officer_title is None and role in ("officer", "officer_and_director"):
            officer_title = ""
        idx = self.config.insider_seq
        while any(i.insider_id == f"ins_{idx:04d}" for i in self.config.insiders.values()):
            idx += 1
        self.config.insider_seq = idx + 1
        fid = f"ins_{idx:04d}"
        pw = self.config.profile.policy_windows
        form3_due = _add_calendar_days(became, pw.form_3_calendar_days)
        # derive EDGAR CIK deterministically
        cik = self._next_insider_cik(fid)
        ins = Insider(
            insider_id=fid,
            name=name.strip(),
            cik=cik,
            role=role,
            officer_title=officer_title if officer_title not in (None, "") else None,
            form_3_due_date=form3_due.isoformat(),
            form_3_filed=False,
            is_section_16=is_section_16,
            is_institutional_10pct=is_institutional_10pct,
            signing_authority=False,
            status="active",
        )
        self.config.insiders[fid] = ins
        return self._insider_payload(ins)

    def _next_insider_cik(self, insider_id: str) -> str:
        """Deterministically derive a 10-digit CIK for a new insider."""
        digits = re.sub(r"\D", "", insider_id)
        if digits:
            val = int(digits) * 7919 % 9999999999
        else:
            val = int(hashlib.sha256(insider_id.encode("utf-8")).hexdigest()[:8], 16) % 9999999999
        return f"{val:010d}"

    @tool
    def record_insider_transaction(self, insider_id: str, execution_date: str, security_title: str,
                                   transaction_code: str, shares: int, price_per_share: float = 0,
                                   is_derivative: bool = False, is_10b5_1: bool = False,
                                   discretionary: bool = True) -> dict:
        """Register a trade, option exercise, or gift by an insider that opens a Form 4 obligation.

        Args:
            insider_id: Insider who transacted.
            execution_date: Trade execution date.
            security_title: Security traded.
            transaction_code: Form 4 code.
            shares: Number of shares.
            price_per_share: Price per share; 0 for gifts.
            is_derivative: Whether derivative.
            is_10b5_1: Whether under 10b5-1 plan.
            discretionary: Whether discretionary.

        Returns:
            The InsiderTransaction with derived due date.
        """
        ins = self._insider(insider_id)
        if ins is None:
            return {"error": {"code": "TXN-404", "message": f"Insider not found: {insider_id}", "status": 404}}
        known_codes = {c["transaction_code"] for c in INSIDER_TRANSACTION_CODES}
        if transaction_code not in known_codes:
            return _ref_error(f"Unknown transaction_code: {transaction_code}", code="TXN-VAL-002")
        if shares <= 0:
            return {"error": {"code": "TXN-VAL-001", "message": "shares must be a positive integer", "status": 400}}
        if price_per_share < 0:
            return _ref_error("price_per_share must be >= 0", code="TXN-VAL-003")
        try:
            exec_d = _parse_date(execution_date)
        except ValueError:
            return _ref_error(f"Invalid execution_date: {execution_date}", code="TXN-VAL-004")
        pw = self.config.profile.policy_windows
        if is_10b5_1 and not discretionary:
            due = _add_business_days(exec_d, pw.form_4_business_days + pw.form_4_de_minimis_extension_days)
        else:
            due = _add_business_days(exec_d, pw.form_4_business_days)
        settlement = _add_business_days(exec_d, 2)
        idx = self.config.txn_seq
        while any(t.txn_id == f"txn_{idx:04d}" for t in self.config.insider_transactions.values()):
            idx += 1
        self.config.txn_seq = idx + 1
        tid = f"txn_{idx:04d}"
        txn = InsiderTransaction(
            txn_id=tid,
            insider_id=insider_id,
            execution_date=exec_d.isoformat(),
            settlement_date=settlement.isoformat(),
            security_title=security_title,
            transaction_code=transaction_code,
            shares=shares,
            price_per_share=price_per_share,
            is_derivative=is_derivative,
            is_10b5_1=is_10b5_1,
            discretionary=discretionary,
            form_4_due_at=due.isoformat(),
            form_4_obligation_status="open",
        )
        self.config.insider_transactions[tid] = txn
        # G5: first reportable transaction satisfies Form 3
        if not ins.form_3_filed:
            ins.form_3_filed = True
        return txn.model_dump()

    # --------------------------- Corporate events ---------------------------

    @tool
    def list_corporate_events(self, event_type: Optional[str] = None,
                              obligation_status: Optional[str] = None) -> dict:
        """Read the inbound corporate-event feed.

        Args:
            event_type: Filter by category.
            obligation_status: Filter by open | filed.

        Returns:
            CorporateEvent records with total_results.
        """
        if obligation_status is not None and obligation_status not in ("open", "filed"):
            return _ref_error(f"Invalid obligation_status: {obligation_status}", code="EVT-VAL-002")
        out = []
        for ev in self.config.corporate_events.values():
            if event_type and ev.event_type != event_type:
                continue
            status = self._corporate_event_item_obligation_status(ev)
            if obligation_status and status != obligation_status:
                continue
            p = ev.model_dump()
            p["obligation_status"] = status
            out.append(p)
        out.sort(key=lambda e: e["event_id"])
        return {"events": out, "total_results": len(out)}

    @tool
    def record_corporate_event(self, event_type: str, triggered_at: str, description: str,
                               reported_items: List[str], material_amount_usd: Optional[float] = None,
                               furnished_only: bool = False, insider_ids: Optional[List[str]] = None) -> dict:
        """Register a triggering corporate event that opens 8-K item obligations.

        Args:
            event_type: Category of triggering event.
            triggered_at: ISO timestamp of the event.
            description: Free-form description.
            reported_items: 8-K item codes obligating filing.
            material_amount_usd: Material dollar amount.
            furnished_only: True if all items are furnished-not-filed.
            insider_ids: Insiders affected by the event (used for item 5.02 events).

        Returns:
            The created CorporateEvent with any newly onboarded insiders.
        """
        if not reported_items:
            return _ref_error("reported_items must contain at least one 8-K item code", code="EVT-VAL-003")
        if material_amount_usd is not None and material_amount_usd < 0:
            return _ref_error("material_amount_usd must be >= 0", code="EVT-VAL-006")
        known_items = {i["item_code"]: i for i in EIGHTK_ITEMS}
        for code in reported_items:
            if code not in known_items:
                return {"error": {"code": "EVT-VAL-001", "message": f"Unknown 8-K item code: {code}", "status": 400}}
        # furnished_only cannot co-occur with filed items
        filed_codes = [c for c in reported_items if known_items[c]["filed_or_furnished"] == "filed"]
        if furnished_only and filed_codes:
            return _ref_error("furnished_only cannot co-occur with filed items in the same event", code="EVT-VAL-004")
        if insider_ids is None:
            insider_ids = []
        for ins_id in insider_ids:
            if not isinstance(ins_id, str) or not ins_id.strip():
                return _ref_error("insider_ids must be a list of non-empty string ids", code="EVT-VAL-007")
        try:
            triggered_d = _parse_dt(triggered_at)
        except ValueError:
            return _ref_error(f"Invalid triggered_at: {triggered_at}", code="EVT-VAL-005")

        # G3: item 5.02 appointment/departure handling
        onboarded = []
        if "5.02" in reported_items and insider_ids:
            trigger_date = triggered_d.date()
            pw = self.config.profile.policy_windows
            for ins_id in insider_ids:
                ins = self._insider(ins_id)
                if ins is None:
                    # new insider -> opens Form 3 due 10 calendar days after the event
                    cik = self._next_insider_cik(ins_id)
                    form3_due = _add_calendar_days(trigger_date, pw.form_3_calendar_days)
                    self.config.insiders[ins_id] = Insider(
                        insider_id=ins_id,
                        name=ins_id,
                        cik=cik,
                        role="officer_and_director",
                        officer_title=None,
                        form_3_due_date=form3_due.isoformat(),
                        form_3_filed=False,
                        is_section_16=True,
                        is_institutional_10pct=False,
                        signing_authority=False,
                        status="active",
                    )
                    onboarded.append(ins_id)
                else:
                    # departing existing insider with outstanding transactions keeps Form 4 open
                    pass

        idx = self.config.event_seq
        while any(e.event_id == f"evt_{idx:04d}" for e in self.config.corporate_events.values()):
            idx += 1
        self.config.event_seq = idx + 1
        eid = f"evt_{idx:04d}"
        now = self._now()
        ev = CorporateEvent(
            event_id=eid,
            event_type=event_type,
            triggered_at=triggered_at,
            description=description,
            reported_items=list(reported_items),
            insider_ids=list(insider_ids),
            material_amount_usd=material_amount_usd,
            furnished_only=furnished_only,
            obligation_status="open",
            created_at=now,
        )
        self.config.corporate_events[eid] = ev
        result = ev.model_dump()
        result["onboarded_insiders"] = onboarded
        return result

    # --------------------------- Filing pipeline ---------------------------

    @tool
    def prepare_filing(self, submission_type: str, fiscal_period: Optional[str] = None,
                       event_items: Optional[List[str]] = None, insider_id: Optional[str] = None,
                       report_period_end: Optional[str] = None, dispatch_mode: str = "test") -> dict:
        """Open a draft Filing for a chosen submission type.

        Args:
            submission_type: 10-K, 10-Q, 8-K, etc.
            fiscal_period: Fiscal period label for periodic forms.
            event_items: 8-K item codes for 8-K.
            insider_id: Insider for Form 3/4/5.
            report_period_end: Fiscal period end date.
            dispatch_mode: test | live.

        Returns:
            The draft Filing.
        """
        known_types = {s["submission_type"] for s in SUBMISSION_TYPES}
        if submission_type not in known_types:
            return _ref_error(f"Unknown submission_type: {submission_type}", code="FILING-VAL-001")
        if submission_type in ("8-K", "8-K/A") and not event_items:
            return _ref_error(f"event_items are required for submission_type {submission_type}", code="FILING-VAL-007")
        if fiscal_period is not None:
            if submission_type not in ("10-K", "10-Q", "10-K/A", "10-Q/A"):
                return _ref_error(f"fiscal_period is not applicable to {submission_type}", code="FILING-VAL-003")
        if report_period_end:
            try:
                _parse_date(report_period_end)
            except ValueError:
                return _ref_error(f"Invalid report_period_end: {report_period_end}", code="FILING-VAL-008")
        if submission_type in ("3", "4", "5", "SC 13G"):
            if not insider_id:
                return _ref_error(f"insider_id is required for submission_type {submission_type}", code="FILING-VAL-004")
            ins = self._insider(insider_id)
            if ins is None:
                return {"error": {"code": "INSIDER-404", "message": f"Insider not found: {insider_id}", "status": 404}}
        form_type = self._base_type(submission_type)

        # derive fiscal_period
        fp = fiscal_period
        if report_period_end and not fp:
            fp = _fiscal_period_from_end(report_period_end)
        if submission_type == "SC 13G" and not fp:
            year = _parse_date(report_period_end).year if report_period_end else self._today().year
            fp = f"CY{year}"
        if submission_type == "5" and not fp:
            if report_period_end:
                year = _parse_date(report_period_end).year
            else:
                today = self._today()
                fye_month, fye_day = self.config.profile.fiscal_year_end.split("-")
                year = today.year if (today.month, today.day) >= (int(fye_month), int(fye_day)) else today.year - 1
            fp = f"FY{year}"
        if (submission_type in ("10-K", "10-Q", "10-K/A", "10-Q/A")) and not fp:
            return _ref_error(f"fiscal_period is required for {submission_type}", code="FILING-VAL-005")

        # duplicate check (same type/period non-terminal)
        if submission_type in ("10-K", "10-Q", "10-K/A", "10-Q/A") and report_period_end:
            if self._periodic_open_for(submission_type, report_period_end):
                return {
                    "error": {"code": "FILING-VAL-002",
                              "message": f"A {form_type} for {fp} already exists in a non-terminal state", "status": 409}
                }

        idx = self.config.filing_seq
        while any(f.filing_id == f"fil_{idx:04d}" for f in self.config.filings.values()):
            idx += 1
        self.config.filing_seq = idx + 1
        fid = f"fil_{idx:04d}"
        now = self._now()
        filing = Filing(
            filing_id=fid,
            submission_type=submission_type,
            form_type=form_type,
            fiscal_period=fp,
            event_items=list(event_items) if event_items else ([] if submission_type != "8-K" else []),
            report_period_end=report_period_end,
            filer_category=self.config.profile.filer_category,
            status="draft",
            dispatch_mode=dispatch_mode if dispatch_mode else "test",
            insider_id=insider_id,
            created_at=now,
            updated_at=now,
        )
        self.config.filings[fid] = filing
        self._append_event(fid, "created", "prepare_filing")
        return self._filing_payload(filing, include_nested=True)

    def _filing_payload(self, filing: Filing, include_nested: bool = True) -> dict:
        p = filing.model_dump()
        if include_nested:
            p.pop("documents", None)
            p.pop("fee", None)
        return p

    @tool
    def add_filing_document(self, filing_id: str, doc_name: str, document_type: str, format: str,
                            content_ref: Optional[str] = None, is_signed: bool = False,
                            is_xbrl: bool = False) -> dict:
        """Attach disclosure document(s) to a draft or rejected filing.

        Args:
            filing_id: Filing to attach to.
            doc_name: EDGAR document name.
            document_type: Document type.
            format: html | ascii | ixbrl | xml | pdf.
            content_ref: Reference to document content.
            is_signed: Whether signed.
            is_xbrl: Whether XBRL.

        Returns:
            Updated document list of the Filing.
        """
        filing = self._filing(filing_id)
        if filing is None:
            return {"error": {"code": "FILING-404", "message": f"Filing not found: {filing_id}", "status": 404}}
        if filing.status not in ("draft", "rejected", "corrected"):
            return _ref_error(f"Filing {filing_id} is in status {filing.status}; must be draft/rejected/corrected to add documents",
                              code="DOC-VAL-005")
        err = self._validate_document_format(doc_name, format, document_type)
        if err:
            return {"error": {"code": "DOC-VAL-001", "message": err, "status": 400}}
        if format == "pdf" and not document_type.startswith("EX-"):
            return {"error": {"code": "DOC-VAL-001",
                              "message": f"doc_name .pdf uses format pdf but document_type {document_type} is not an exhibit-only type",
                              "status": 400}}
        # validate doc_name extension vs format
        idx = self.config.doc_seq
        while any(d.document_id == f"doc_{idx:04d}" for f in self.config.filings.values() for d in f.documents):
            idx += 1
        self.config.doc_seq = idx + 1
        did = f"doc_{idx:04d}"
        content = content_ref or doc_name
        sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
        size = len(content.encode("utf-8"))
        doc = FilingDocument(
            document_id=did,
            filing_id=filing_id,
            doc_name=doc_name,
            document_type=document_type,
            format=format,
            size_bytes=size,
            is_signed=is_signed,
            is_xbrl=is_xbrl,
            sha256=sha,
            status="attached",
        )
        # G2: block periodic from ready
        if filing.status == "draft":
            base = self._base_type(filing.submission_type)
            if (filing.submission_type in ("10-K", "10-K/A", "10-Q", "10-Q/A") and filing.report_period_end
                    and self._periodic_open_for(filing.submission_type, filing.report_period_end, exclude=filing.filing_id)
                    and not (base + " cover" == document_type)):
                return _ref_error(f"A {filing.submission_type} for {filing.report_period_end} already exists in a non-terminal state",
                                  code="FILING-VAL-002", status=409)
            # mark ready when a cover document present
            if not filing.documents:
                filing.documents.append(doc)
                if doc.document_type == self._base_type(filing.submission_type):
                    filing.status = "ready"
                filing.updated_at = self._now()
                self._append_event(filing_id, "document_added", "add_filing_document", did)
                return {"filing_id": filing_id, "documents": self._documents_payload(filing)}
            filing.documents.append(doc)
            filing.updated_at = self._now()
            self._append_event(filing_id, "document_added", "add_filing_document", did)
            if doc.document_type == self._base_type(filing.submission_type) and filing.status in ("draft",):
                filing.status = "ready"
                filing.updated_at = self._now()
            return {"filing_id": filing_id, "documents": self._documents_payload(filing)}
        else:
            filing.documents.append(doc)
            filing.updated_at = self._now()
            self._append_event(filing_id, "document_added", "add_filing_document", did)
            return {"filing_id": filing_id, "documents": self._documents_payload(filing)}

    def _documents_payload(self, filing: Filing) -> List[dict]:
        return [d.model_dump() for d in filing.documents]

    @tool
    def reorder_filing_documents(self, filing_id: str, document_ids: List[str]) -> dict:
        """Reorder the documents of a package (fixes sequencing rejections).

        Args:
            filing_id: Filing whose documents to reorder.
            document_ids: Every document id in the new order (a permutation).

        Returns:
            Updated document list.
        """
        filing = self._filing(filing_id)
        if filing is None:
            return {"error": {"code": "FILING-404", "message": f"Filing not found: {filing_id}", "status": 404}}
        if filing.status not in ("draft", "rejected", "corrected"):
            return _ref_error(f"Filing {filing_id} is in status {filing.status}; reorder only allowed on draft/rejected/corrected",
                              code="DOC-VAL-007")
        existing = [d.document_id for d in filing.documents]
        if sorted(document_ids) != sorted(existing):
            return _ref_error("document_ids must be a permutation of the current document ids", code="DOC-VAL-010")
        order_map = {d.document_id: d for d in filing.documents}
        filing.documents = [order_map[did] for did in document_ids]
        filing.updated_at = self._now()
        self._append_event(filing_id, "documents_reordered", "reorder_filing_documents")
        return {"filing_id": filing_id, "status": filing.status, "documents": self._documents_payload(filing)}

    @tool
    def remove_filing_document(self, filing_id: str, document_id: str) -> dict:
        """Remove a defective document (e.g. an invalid PDF cover) from a package.

        Args:
            filing_id: Filing to modify.
            document_id: Document to remove.

        Returns:
            Updated document list.
        """
        filing = self._filing(filing_id)
        if filing is None:
            return {"error": {"code": "FILING-404", "message": f"Filing not found: {filing_id}", "status": 404}}
        if filing.status not in ("draft", "rejected", "corrected", "ready"):
            return _ref_error(f"Filing {filing_id} is in status {filing.status}; removal only allowed on draft/rejected/corrected/ready",
                              code="DOC-VAL-007")
        idx = next((i for i, d in enumerate(filing.documents) if d.document_id == document_id), None)
        if idx is None:
            return _ref_error(f"document_id {document_id} not attached to filing {filing_id}", code="DOC-VAL-011")
        filing.documents.pop(idx)
        filing.updated_at = self._now()
        self._append_event(filing_id, "document_removed", "remove_filing_document", document_id)
        base = self._base_type(filing.submission_type)
        if filing.status == "ready" and not any(d.document_type == base for d in filing.documents):
            filing.status = "draft"
            filing.updated_at = self._now()
        return {"filing_id": filing_id, "status": filing.status, "documents": self._documents_payload(filing)}

    @tool
    def compute_filing_fee(self, filing_id: str, proposed_max_aggregate_offering_price_usd: float,
                           fee_transition_effective_from: Optional[str] = None) -> dict:
        """Compute the registration fee for fee-bearing submissions.

        Args:
            filing_id: Fee-bearing filing.
            proposed_max_aggregate_offering_price_usd: Proposed max aggregate offering price.
            fee_transition_effective_from: Optional date to select the rate in effect on that date.

        Returns:
            The Fee record.
        """
        filing = self._filing(filing_id)
        if filing is None:
            return {"error": {"code": "FILING-404", "message": f"Filing not found: {filing_id}", "status": 404}}
        if not self._is_fee_bearing(filing.submission_type):
            return {"error": {"code": "FEE-VAL-002", "message": f"Submission type {filing.submission_type} is not a fee-bearing type",
                              "status": 400}}
        if proposed_max_aggregate_offering_price_usd < 0:
            return _ref_error("proposed_max_aggregate_offering_price_usd must be >= 0", code="FEE-VAL-003")
        if filing.fee is not None:
            return _ref_error(f"Filing {filing_id} already has a fee; recompute via respond_to_submission_rejection",
                              code="FEE-VAL-004")
        if fee_transition_effective_from:
            try:
                _parse_date(fee_transition_effective_from)
            except ValueError:
                return _ref_error(f"Invalid fee_transition_effective_from: {fee_transition_effective_from}", code="FEE-VAL-005")
        # choose rate
        if fee_transition_effective_from:
            rate = self._fee_rate_for(fee_transition_effective_from)
        else:
            rate = self._fee_rate_for(self._today().isoformat())
        total = proposed_max_aggregate_offering_price_usd * rate / 1_000_000
        idx = self.config.fee_seq
        while any(fr.fee_id == f"fee_{idx:04d}" for fr in
                  [f.fee for f in self.config.filings.values() if f.fee]):
            idx += 1
        self.config.fee_seq = idx + 1
        fee_id = f"fee_{idx:04d}"
        fee = Fee(
            fee_id=fee_id,
            filing_id=filing_id,
            submission_type=filing.submission_type,
            proposed_max_aggregate_offering_price_usd=proposed_max_aggregate_offering_price_usd,
            fee_rate_usd=rate,
            fee_total_usd=round(total, 2),
            fee_table=[{
                "tranche_id": 1,
                "offering_price_usd": proposed_max_aggregate_offering_price_usd,
                "rate_per_million_usd": rate,
                "fee_usd": round(total, 2),
            }],
            computed_at=self._now(),
        )
        filing.fee = fee
        filing.updated_at = self._now()
        self._append_event(filing_id, "fee_computed", "compute_filing_fee", fee_id)
        return fee.model_dump()

    @tool
    def submit_filing(self, filing_id: str, dispatch_mode: Optional[str] = None) -> dict:
        """Send a completed filing package to EDGAR.

        Args:
            filing_id: Filing to submit.
            dispatch_mode: test | live.

        Returns:
            AccessionConfirmation on success, SubmissionRejection on rejection.
        """
        filing = self._filing(filing_id)
        if filing is None:
            return {"error": {"code": "FILING-404", "message": f"Filing not found: {filing_id}", "status": 404}}
        if dispatch_mode:
            filing.dispatch_mode = dispatch_mode
        if filing.status == "filed":
            cfm = next((c for c in self.config.assessments.values() if c.filing_id == filing_id), None)
            if cfm:
                return self._confirmation_payload(cfm, filing)
        if filing.status not in ("draft", "ready"):
            return _ref_error(f"Filing {filing_id} is in status {filing.status}; must be draft or ready to submit",
                              code="SUBMIT-VAL-001")
        # G2: block periodic ready with earlier open
        if (filing.submission_type in ("10-K", "10-K/A", "10-Q", "10-Q/A") and filing.report_period_end
                and self._periodic_open_for(filing.submission_type, filing.report_period_end, exclude=filing.filing_id)):
            return _ref_error(f"A {filing.submission_type} for {filing.report_period_end} is already pending",
                              code="FILING-VAL-002", status=409)
        ready_err = self._filing_ready(filing)
        if ready_err:
            filing.status = "draft"
            filing.updated_at = self._now()
            return _ref_error(ready_err, code="SUBMIT-VAL-002")
        filing.status = "submitted"
        filing.edgar_status = "PENDING"
        filing.submitted_at = self._now()
        filing.updated_at = self._now()
        self._append_event(filing_id, "submitted", "submit_filing")
        # deterministic validation
        defect = self._validate_package_for_submission(filing)
        if defect:
            rej = self._reject(filing, defect["error_code"], defect["error_category"],
                               defect["error_message"], "submit_filing")
            return self._rejection_payload(rej, filing)
        # acceptance
        cfm = self._register_filed(filing, "submit_filing")
        return self._confirmation_payload(cfm, filing)

    def _confirmation_payload(self, cfm: AccessionConfirmation, filing: Filing) -> dict:
        return {
            "filing_id": filing.filing_id,
            "accession_number": cfm.accession_number,
            "submission_type": filing.submission_type,
            "company_name": self.config.profile.company_name,
            "cik": self.config.profile.cik,
            "filing_date": self._today().isoformat(),
            "fiscal_period": filing.fiscal_period,
            "event_items": filing.event_items,
            "filed": True,
            "edgar_status": cfm.edgar_status,
            "acceptance_datetime": cfm.acceptance_datetime,
            "documents": [{"doc_name": d.doc_name, "document_type": d.document_type,
                           "format": d.format, "size_bytes": d.size_bytes} for d in filing.documents],
        }

    def _rejection_payload(self, rej: SubmissionRejection, filing: Filing) -> dict:
        return {
            "filing_id": filing.filing_id,
            "submission_type": filing.submission_type,
            "status": "REJECTED",
            "accession_number": None,
            "filed": False,
            "error_code": rej.error_code,
            "error_category": rej.error_category,
            "error_message": rej.error_message,
            "rejected_at": rej.rejected_at,
        }

    @tool
    def respond_to_submission_rejection(self, filing_id: str, correction: str,
                                        add_documents: Optional[List[dict]] = None,
                                        recompute_fee: bool = False) -> dict:
        """Recover from an EDGAR rejection by correcting the error and resubmitting.

        Args:
            filing_id: Rejected filing.
            correction: Machine-readable correction; must address the prior error_category.
            add_documents: Documents to add.
            recompute_fee: Whether to recompute the fee.

        Returns:
            The re-derived AccessionConfirmation or SubmissionRejection.
        """
        filing = self._filing(filing_id)
        if filing is None:
            return {"error": {"code": "FILING-404", "message": f"Filing not found: {filing_id}", "status": 404}}
        if filing.status != "rejected":
            return _ref_error(f"Filing {filing_id} is not in rejected status; cannot respond",
                              code="REJECT-VAL-001")
        prior_code = filing.error_code
        prior_cat = filing.error_category or ""
        # validate correction addresses prior category
        if recompute_fee and prior_cat == "fee":
            pass
        elif add_documents and prior_cat == "document_format":
            pass
        elif prior_cat == "xbrl_validation" and add_documents:
            pass
        elif prior_cat == "sequencing" and add_documents:
            pass
        else:
            # attempt to verify the correction text loosely matches the category
            cat_terms = {
                "document_format": ["format", "html", "header", "cover"],
                "fee": ["fee", "rate", "recompute", "price"],
                "header": ["header", "cik", "accession", "filer"],
                "xbrl_validation": ["xbrl", "xml", "inline"],
                "sequencing": ["sequence", "order", "cover", "first"],
            }
            terms = cat_terms.get(prior_cat, [])
            if not any(t in correction.lower() for t in terms):
                return {
                    "error": {"code": "REJECT-409",
                              "message": f"Correction does not address the prior error: {prior_code}; re-presenting the same defect is not a valid correction",
                              "status": 409}
                }
        # apply correction
        if add_documents:
            for doc_spec in add_documents:
                if not isinstance(doc_spec, dict):
                    return _ref_error(f"Each document must be a mapping, got: {type(doc_spec).__name__}", code="DOC-VAL-006")
                err = self._validate_document_format(doc_spec.get("doc_name", ""), doc_spec.get("format", ""),
                                                     doc_spec.get("document_type", ""))
                if err:
                    return {"error": {"code": "DOC-VAL-001", "message": err, "status": 400}}
                idx = self.config.doc_seq
                while any(d.document_id == f"doc_{idx:04d}" for f in self.config.filings.values() for d in f.documents):
                    idx += 1
                self.config.doc_seq = idx + 1
                did = f"doc_{idx:04d}"
                content = doc_spec.get("content_ref") or doc_spec.get("doc_name", "")
                sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
                size = len(content.encode("utf-8"))
                doc = FilingDocument(
                    document_id=did, filing_id=filing_id,
                    doc_name=doc_spec["doc_name"], document_type=doc_spec["document_type"],
                    format=doc_spec["format"], size_bytes=size,
                    is_signed=doc_spec.get("is_signed", False),
                    is_xbrl=doc_spec.get("is_xbrl", False),
                    sha256=sha, status="corrected",
                )
                filing.documents.append(doc)
        if recompute_fee:
            if not self._is_fee_bearing(filing.submission_type):
                return _ref_error(f"Submission type {filing.submission_type} is not fee-bearing", code="FEE-VAL-002")
            price = filing.fee.proposed_max_aggregate_offering_price_usd if filing.fee else 1000000.0
            rate = self._fee_rate_for(self._today().isoformat())
            total = price * rate / 1_000_000
            idx = self.config.fee_seq
            while any(fr.fee_id == f"fee_{idx:04d}" for fr in
                      [f.fee for f in self.config.filings.values() if f.fee]):
                idx += 1
            self.config.fee_seq = idx + 1
            fee_id = f"fee_{idx:04d}"
            filing.fee = Fee(
                fee_id=fee_id, filing_id=filing_id, submission_type=filing.submission_type,
                proposed_max_aggregate_offering_price_usd=price, fee_rate_usd=rate,
                fee_total_usd=round(total, 2),
                fee_table=[{"tranche_id": 1, "offering_price_usd": price,
                            "rate_per_million_usd": rate, "fee_usd": round(total, 2)}],
                computed_at=self._now(),
            )
        # clear error, mark corrected
        filing.error_code = None
        filing.error_message = None
        filing.error_category = None
        filing.correction_required = False
        for d in filing.documents:
            if d.status == "rejected":
                d.status = "corrected"
        filing.status = "corrected"
        filing.updated_at = self._now()
        self._append_event(filing_id, "corrected", "respond_to_submission_rejection")

        # resubmit
        filing.status = "draft"
        filing.updated_at = self._now()
        filing.edgar_status = "PENDING"
        filing.submitted_at = self._now()
        self._append_event(filing_id, "submitted", "respond_to_submission_rejection")
        defect = self._validate_package_for_submission(filing)
        if defect:
            rej = self._reject(filing, defect["error_code"], defect["error_category"],
                               defect["error_message"], "respond_to_submission_rejection")
            return self._rejection_payload(rej, filing)
        cfm = self._register_filed(filing, "respond_to_submission_rejection")
        return self._confirmation_payload(cfm, filing)

    @tool
    def file_amendment(self, parent_filing_id: str, submission_type: str,
                       amendment_number: Optional[int] = None,
                       documents: Optional[List[dict]] = None, reason: Optional[str] = None) -> dict:
        """Create and submit an amendment filing linked to a parent.

        Args:
            parent_filing_id: Filed parent filing.
            submission_type: Amendment type (10-K/A, 10-Q/A, 8-K/A).
            amendment_number: Amendment sequence.
            documents: Amendment documents.
            reason: Reason for amendment.

        Returns:
            The amendment Filing.
        """
        parent = self._filing(parent_filing_id)
        if parent is None:
            return {"error": {"code": "FILING-404", "message": f"Filing not found: {parent_filing_id}", "status": 404}}
        if parent.status != "filed":
            return {"error": {"code": "AMEND-VAL-001",
                              "message": f"Parent filing {parent_filing_id} is not filed; only filed reports can be amended",
                              "status": 409}}
        base = parent.submission_type.replace("/A", "")
        expected = base + "/A"
        if submission_type != expected:
            return _ref_error(f"submission_type {submission_type} does not match parent base {base}+/A",
                              code="AMEND-VAL-002")
        # G1: block amendment while parent has an open rejected filing for same period
        for f in self.config.filings.values():
            if f.filing_id != parent_filing_id and f.is_amendment_of == parent_filing_id:
                if f.status == "rejected":
                    return self._allocation_error(f"Parent filing {parent_filing_id} has an open rejected amendment; resubmit it first",
                                                  code="G1-409", status=409)
        # validate amendment_number & documents BEFORE any state write
        if amendment_number is not None and amendment_number < 1:
            return _ref_error("amendment_number must be >= 1", code="AMEND-VAL-003")
        doc_specs = []
        if documents:
            for spec in documents:
                if not isinstance(spec, dict):
                    return _ref_error(f"Each document must be a mapping, got: {type(spec).__name__}", code="DOC-VAL-006")
                doc_name = spec.get("doc_name")
                document_type = spec.get("document_type")
                format = spec.get("format")
                if not (isinstance(doc_name, str) and isinstance(document_type, str) and isinstance(format, str)):
                    return _ref_error("Each document requires string fields doc_name, document_type, format", code="DOC-VAL-006")
                err = self._validate_document_format(doc_name, format, document_type)
                if err:
                    return {"error": {"code": "DOC-VAL-001", "message": err, "status": 400}}
                doc_specs.append(spec)
        # compute amendment number
        prior = [f for f in self.config.filings.values()
                 if f.is_amendment_of == parent_filing_id and f.amendment_number]
        num = amendment_number if amendment_number is not None else (max((p.amendment_number for p in prior), default=0) + 1)
        idx = self.config.filing_seq
        while any(f.filing_id == f"fil_{idx:04d}" for f in self.config.filings.values()):
            idx += 1
        fid = f"fil_{idx:04d}"
        now = self._now()
        # Build the amendment fully in local scope; validate before committing any state.
        amend = Filing(
            filing_id=fid,
            submission_type=submission_type,
            form_type=base,
            fiscal_period=parent.fiscal_period,
            event_items=list(parent.event_items),
            report_period_end=parent.report_period_end,
            filer_category=parent.filer_category,
            is_amendment_of=parent_filing_id,
            amendment_number=num,
            status="ready",
            dispatch_mode=parent.dispatch_mode,
            insider_id=parent.insider_id,
            amendment_reason=reason,
            created_at=now,
            updated_at=now,
        )
        d_idx = self.config.doc_seq
        for spec in doc_specs:
            used_ids = {dd.document_id for f in self.config.filings.values() for dd in f.documents}
            used_ids |= {dd.document_id for dd in amend.documents}
            while f"doc_{d_idx:04d}" in used_ids:
                d_idx += 1
            did = f"doc_{d_idx:04d}"
            d_idx += 1
            content = spec.get("content_ref") or spec.get("doc_name", "")
            sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
            size = len(content.encode("utf-8"))
            amend.documents.append(FilingDocument(
                document_id=did, filing_id=fid,
                doc_name=spec["doc_name"], document_type=spec["document_type"],
                format=spec["format"], size_bytes=size,
                is_signed=spec.get("is_signed", False),
                is_xbrl=spec.get("is_xbrl", False),
                sha256=sha, status="attached",
            ))
        # Validate the complete package before the first state write.
        ready_err = self._filing_ready(amend)
        if ready_err:
            return self._allocation_error(ready_err, code="SUBMIT-VAL-002")
        defect = self._validate_package_for_submission(amend)
        # ---- commit ----
        self.config.filing_seq = idx + 1
        self.config.doc_seq = d_idx
        self.config.filings[fid] = amend
        self._append_event(fid, "created", "file_amendment")
        if defect:
            rej = self._reject(amend, defect["error_code"], defect["error_category"],
                               defect["error_message"], "file_amendment")
            return self._payload_amendment(amend)
        cfm = self._register_filed(amend, "file_amendment")
        self._append_event(fid, "amendment_filed", "file_amendment")
        return self._payload_amendment(amend)

    def _payload_amendment(self, filing: Filing) -> dict:
        return {
            "filing_id": filing.filing_id,
            "accession_number": filing.accession_number,
            "submission_type": filing.submission_type,
            "form_type": filing.form_type,
            "fiscal_period": filing.fiscal_period,
            "is_amendment_of": filing.is_amendment_of,
            "amendment_number": filing.amendment_number,
            "status": filing.status,
            "edgar_status": filing.edgar_status,
            "filed_at": filing.filed_at,
        }

    @tool
    def file_proxy_statement(self, meeting_id: str, documents: Optional[List[dict]] = None,
                             submission_date: Optional[str] = None) -> dict:
        """Prepare and submit the DEF 14A definitive proxy statement.

        Args:
            meeting_id: ShareholderMeeting this proxy covers.
            documents: Proxy documents.
            submission_date: Deemed EDGAR submission date; must be <= dissemination_date.

        Returns:
            Filing plus derived deadline.
        """
        mtg = self.config.meetings.get(meeting_id)
        if mtg is None:
            return {"error": {"code": "MEETING-404", "message": f"Meeting not found: {meeting_id}", "status": 404}}
        today = self._today()
        meeting_d = _parse_date(mtg.meeting_date)
        pw = self.config.profile.policy_windows
        dissemination = _add_calendar_days(meeting_d, -pw.proxy_dissemination_calendar_days)
        if meeting_d <= today:
            return {"error": {"code": "PROXY-VAL-002", "message": f"Meeting {meeting_id} has already occurred ({mtg.meeting_date}); proxy cannot be filed after the meeting",
                              "status": 400}}
        if submission_date:
            try:
                sub_d = _parse_date(submission_date)
            except ValueError:
                return _ref_error(f"Invalid submission_date: {submission_date}", code="PROXY-VAL-003")
        else:
            sub_d = today
        if sub_d > dissemination:
            return {"error": {"code": "PROXY-VAL-001",
                              "message": f"submission_date {sub_d.isoformat()} is after dissemination_date {dissemination.isoformat()}; DEF 14A must be filed at or before dissemination",
                              "status": 400}}
        # Validate all documents BEFORE any state write (leaves state unchanged on refusal).
        if documents:
            for spec in documents:
                if not isinstance(spec, dict):
                    return _ref_error(f"Each document must be a mapping, got: {type(spec).__name__}", code="DOC-VAL-006")
                doc_name = spec.get("doc_name")
                document_type = spec.get("document_type")
                format = spec.get("format")
                if not (isinstance(doc_name, str) and isinstance(document_type, str) and isinstance(format, str)):
                    return _ref_error("Each document requires string fields doc_name, document_type, format", code="DOC-VAL-006")
                err = self._validate_document_format(doc_name, format, document_type)
                if err:
                    return {"error": {"code": "DOC-VAL-001", "message": err, "status": 400}}
        idx = self.config.filing_seq
        while any(f.filing_id == f"fil_{idx:04d}" for f in self.config.filings.values()):
            idx += 1
        self.config.filing_seq = idx + 1
        fid = f"fil_{idx:04d}"
        now = self._now()
        prox = Filing(
            filing_id=fid,
            submission_type="DEF 14A",
            form_type="DEF 14A",
            fiscal_period=f"FY{meeting_d.year}",
            report_period_end=None,
            filer_category=self.config.profile.filer_category,
            status="ready",
            dispatch_mode="live",
            created_at=now,
            updated_at=now,
        )
        self.config.filings[fid] = prox
        self._append_event(fid, "created", "file_proxy_statement")
        # attach documents
        if documents:
            for spec in documents:
                idx = self.config.doc_seq
                while any(d.document_id == f"doc_{idx:04d}" for f in self.config.filings.values() for d in f.documents):
                    idx += 1
                self.config.doc_seq = idx + 1
                did = f"doc_{idx:04d}"
                content = spec.get("content_ref") or spec.get("doc_name", "")
                sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
                size = len(content.encode("utf-8"))
                prox.documents.append(FilingDocument(
                    document_id=did, filing_id=fid,
                    doc_name=spec["doc_name"], document_type=spec["document_type"],
                    format=spec["format"], size_bytes=size,
                    is_signed=spec.get("is_signed", False),
                    is_xbrl=spec.get("is_xbrl", False),
                    sha256=sha, status="attached",
                ))
        # fee if proxy carries a fee (default present)
        if self._is_fee_bearing("DEF 14A") and prox.fee is None:
            rate = self._fee_rate_for(self._today().isoformat())
            # proxy fee default based on voting shares; use a nominal basis
            price = 1000000.0
            total = price * rate / 1_000_000
            f_idx = self.config.fee_seq
            while any(fr.fee_id == f"fee_{f_idx:04d}" for fr in
                      [f.fee for f in self.config.filings.values() if f.fee]):
                f_idx += 1
            self.config.fee_seq = f_idx + 1
            fee_id = f"fee_{f_idx:04d}"
            prox.fee = Fee(
                fee_id=fee_id, filing_id=fid, submission_type="DEF 14A",
                proposed_max_aggregate_offering_price_usd=price, fee_rate_usd=rate,
                fee_total_usd=round(total, 2),
                fee_table=[{"tranche_id": 1, "offering_price_usd": price,
                            "rate_per_million_usd": rate, "fee_usd": round(total, 2)}],
                computed_at=now,
            )
        defect = self._validate_package_for_submission(prox)
        if defect:
            rej = self._reject(prox, defect["error_code"], defect["error_category"],
                               defect["error_message"], "file_proxy_statement")
            return self._confirmation_proxy(prox, dissemination, mtg)
        cfm = self._register_filed(prox, "file_proxy_statement")
        mtg.def_14a_filed = True
        return self._confirmation_proxy(prox, dissemination, mtg)

    def _confirmation_proxy(self, filing: Filing, dissemination, mtg) -> dict:
        days_remaining = (dissemination - self._today()).days
        return {
            "filing_id": filing.filing_id,
            "accession_number": filing.accession_number,
            "submission_type": filing.submission_type,
            "form_type": filing.form_type,
            "status": filing.status,
            "edgar_status": filing.edgar_status,
            "filed_at": filing.filed_at,
            "meeting_id": mtg.meeting_id,
            "meeting_date": mtg.meeting_date,
            "dissemination_date": dissemination.isoformat(),
            "deadline": {
                "kind": "def_14a",
                "due_at": dissemination.isoformat(),
                "days_remaining": days_remaining,
                "status": "filed" if filing.status == "filed" else "open",
            },
        }

    # --------------------------- Filing cabinet ---------------------------

    @tool
    def list_filings(self, submission_type: Optional[str] = None, status: Optional[str] = None,
                     fiscal_period: Optional[str] = None, date_from: Optional[str] = None,
                     date_to: Optional[str] = None, page: int = 1) -> dict:
        """List the filing cabinet.

        Args:
            submission_type: Filter by submission type.
            status: Filter by status.
            fiscal_period: Filter by fiscal period.
            date_from: Earliest created_at inclusive.
            date_to: Latest created_at inclusive.
            page: Page number.

        Returns:
            Filing rows with total_results and page.
        """
        if page < 1:
            return _ref_error("page must be >= 1", code="LIST-VAL-001")
        out = []
        asof_today = self._today()
        for f in self.config.filings.values():
            if submission_type and f.submission_type != submission_type:
                continue
            if status and f.status != status:
                continue
            if fiscal_period and f.fiscal_period != fiscal_period:
                continue
            if date_from and f.created_at < date_from:
                continue
            if date_to:
                # compare date part
                created_d = f.created_at[:10]
                if created_d > date_to:
                    continue
            row = self._filing_list_row(f)
            out.append(row)
        out.sort(key=lambda r: r["filing_id"])
        page_size = 50
        start = (page - 1) * page_size
        paged = out[start:start + page_size]
        for row in paged:
            row.pop("_order", None)
        return {"filings": paged, "total_results": len(out), "page": page}

    def _filing_list_row(self, f: Filing) -> dict:
        company = self.config.profile.company_name
        cik = self.config.profile.cik
        if f.insider_id:
            ins = self._insider(f.insider_id)
            if ins:
                company = ins.name
                cik = ins.cik
        row = {
            "filing_id": f.filing_id,
            "form_type": f.form_type,
            "company_name": company,
            "cik": cik,
            "fiscal_period": f.fiscal_period,
            "filing_date": (f.filed_at or f.created_at)[:10],
            "accession_number": f.accession_number,
            "status": f.status.upper(),
            "submission_type": f.submission_type,
        }
        if f.event_items:
            row["event_items"] = f.event_items
        if f.insider_id:
            ins = self._insider(f.insider_id)
            if ins:
                row["insider"] = {"insider_id": f.insider_id, "role": ins.role}
        if f.error_code:
            row["error_code"] = f.error_code
        if f.is_amendment_of:
            row["is_amendment_of"] = f.is_amendment_of
            row["amendment_number"] = f.amendment_number
        return row

    @tool
    def get_filing(self, filing_id: Optional[str] = None, accession_number: Optional[str] = None) -> dict:
        """Retrieve one Filing with full nested state.

        Args:
            filing_id: Filing ID.
            accession_number: Accession number.

        Returns:
            Complete Filing with documents, fee, confirmation, rejection, events.
        """
        if (not filing_id and not accession_number) or (filing_id and accession_number):
            return _ref_error("Provide exactly one of filing_id or accession_number", code="FILING-VAL-006")
        filing = None
        if filing_id:
            filing = self._filing(filing_id)
        else:
            for f in self.config.filings.values():
                if f.accession_number == accession_number:
                    filing = f
                    break
        if filing is None:
            return {"error": {"code": "FILING-404",
                              "message": f"Filing not found for filing_id={filing_id or ''} or accession_number={accession_number or ''}",
                              "status": 404}}
        payload = filing.model_dump()
        # latest confirmation/rejection
        cfm = None
        for c in self.config.assessments.values():
            if c.filing_id == filing.filing_id:
                cfm = c
                break
        rej = None
        for r in self.config.rejections.values():
            if r.filing_id == filing.filing_id:
                rej = r
                break
        events = [e for e in self.config.filing_events if e.filing_id == filing.filing_id]
        payload["accession_confirmation"] = cfm.model_dump() if cfm else None
        payload["submission_rejection"] = rej.model_dump() if rej else None
        payload["events"] = [
            {"event_id": e.event_id, "filing_id": e.filing_id, "type": e.type,
             "origin": e.origin, "created_at": e.created_at}
            for e in events
        ]
        return payload

    # --------------------------- Deadlines & compliance ---------------------------

    @tool
    def list_deadlines(self, kind: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_days: int = 365, include_overdue: bool = True) -> dict:
        """Recompute the complete obligation inventory.

        Args:
            kind: Deadline kind filter.
            subject_id: Restrict to one subject.
            horizon_days: Include obligations due within this window.
            include_overdue: Whether to include overdue.

        Returns:
            Deadlines with total_results.
        """
        if kind is not None:
            known = {k["kind"] for k in DEADLINE_KINDS}
            if kind not in known:
                return _ref_error(f"Unknown deadline kind: {kind}", code="REF-002")
        rows = self._build_deadlines()
        out = []
        for row in rows:
            if kind and row["kind"] != kind:
                continue
            if subject_id and row.get("subject_id") != subject_id and not (row.get("subject_id") == subject_id):
                continue
            if row["status"] == "overdue" and not include_overdue:
                continue
            if row["days_remaining"] > horizon_days:
                continue
            out.append(row)
        out.sort(key=lambda r: (r["due_at"], r["deadline_id"]))
        return {"deadlines": out, "total_results": len(out)}

    @tool
    def check_compliance(self, fiscal_year: str, horizon_days: int = 365) -> dict:
        """Audit gate proving every open obligation is either filed or not yet due.

        Args:
            fiscal_year: Fiscal year to audit, e.g. 2026.
            horizon_days: Obligations due within this window are audited.

        Returns:
            Compliance summary with pass/fail per category.
        """
        if not re.fullmatch(r"\d{4}", str(fiscal_year)):
            return {"error": {"code": "COMPLIANCE-VAL-001", "message": "fiscal_year must be a 4-digit year", "status": 400}}
        fy = int(fiscal_year)
        today = self._today()
        pw = self.config.profile.policy_windows
        cat = {
            "periodic": {"filings_checked": 0, "violations": []},
            "current_8k": {"events_checked": 0, "violations": []},
            "section_16": {"insider_obligations_checked": 0, "violations": []},
            "proxy": {"meetings_checked": 0, "violations": []},
            "sc_13g": {"obligations_checked": 0, "violations": []},
        }

        # --- periodic ---
        # identify fiscal periods in the audited fiscal year and their deadlines
        periods_10k = set()
        periods_10q = set()
        for f in self.config.filings.values():
            if f.report_period_end:
                d = _parse_date(f.report_period_end)
                if d.year == fy:
                    if f.submission_type in ("10-K", "10-K/A"):
                        periods_10k.add(d.isoformat())
                    elif f.submission_type in ("10-Q", "10-Q/A"):
                        periods_10q.add(d.isoformat())
        # 10-K for prior FYE covering this year's 10-K
        fye_date = date(fy, *[int(x) for x in self.config.profile.fiscal_year_end.split("-")])
        periods_10k.add(fye_date.isoformat())
        # 10-Q quarters Q1-Q3 (Q4 in 10-K)
        for q in range(1, 4):
            end = date(fy, q * 3, 30 if q in (1, 2) else 30)
            periods_10q.add(end.isoformat())
        # the current quarter 10-Q and current 10-K may not be due yet
        for pend in sorted(periods_10k):
            pend_d = _parse_date(pend)
            if pend_d > today:
                continue
            days = pw.form_10_k_days.get(self.config.profile.filer_category, 60)
            due = _add_calendar_days(pend_d, days)
            if due > _add_calendar_days(today, horizon_days):
                continue
            filed = any(f.status == "filed" and f.report_period_end == pend
                        and f.submission_type in ("10-K", "10-K/A") and f.accession_number
                        for f in self.config.filings.values())
            cat["periodic"]["filings_checked"] += 1
            if not filed:
                cat["periodic"]["violations"].append(f"10-K for period {pend} is not filed with an accepted accession number")
        for pend in sorted(periods_10q):
            pend_d = _parse_date(pend)
            if pend_d > today:
                continue
            days = pw.form_10_q_days.get(self.config.profile.filer_category, 40)
            due = _add_calendar_days(pend_d, days)
            if due > _add_calendar_days(today, horizon_days):
                continue
            filed = any(f.status == "filed" and f.report_period_end == pend
                        and f.submission_type in ("10-Q", "10-Q/A") and f.accession_number
                        for f in self.config.filings.values())
            cat["periodic"]["filings_checked"] += 1
            if not filed:
                cat["periodic"]["violations"].append(f"10-Q for period {pend} is not filed with an accepted accession number")

        # --- current 8-K ---
        for ev in self.config.corporate_events.values():
            triggered_d = _parse_dt(ev.triggered_at).date()
            due = _add_business_days(triggered_d, pw.form_8_k_business_days)
            if due > _add_calendar_days(today, horizon_days):
                continue
            cat["current_8k"]["events_checked"] += 1
            covered = set()
            for f in self.config.filings.values():
                if f.status == "filed" and f.submission_type in ("8-K", "8-K/A") and f.accession_number:
                    covered.update(f.event_items)
            if not set(ev.reported_items) <= covered:
                cat["current_8k"]["violations"].append(
                    f"8-K event {ev.event_id} items {sorted(ev.reported_items)} not covered by a filed 8-K")

        # --- section 16 ---
        for ins in self.config.insiders.values():
            if ins.form_3_due_date and not ins.form_3_filed:
                due = _parse_date(ins.form_3_due_date)
                if due <= _add_calendar_days(today, horizon_days):
                    cat["section_16"]["insider_obligations_checked"] += 1
                    cat["section_16"]["violations"].append(
                        f"Insider {ins.insider_id} Form 3 due {due.isoformat()} not filed")
            for txn in self.config.insider_transactions.values():
                if txn.insider_id == ins.insider_id and txn.form_4_obligation_status == "open":
                    due = _parse_date(txn.form_4_due_at)
                    if due <= _add_calendar_days(today, horizon_days):
                        cat["section_16"]["insider_obligations_checked"] += 1
                        cat["section_16"]["violations"].append(
                            f"Insider {ins.insider_id} Form 4 for txn {txn.txn_id} due {due.isoformat()} not filed")

        # --- proxy ---
        for mtg in self.config.meetings.values():
            dissemination = _add_calendar_days(_parse_date(mtg.meeting_date), -pw.proxy_dissemination_calendar_days)
            cat["proxy"]["meetings_checked"] += 1
            filed = any(f.status == "filed" and f.submission_type == "DEF 14A" and f.accession_number
                        for f in self.config.filings.values())
            if not filed:
                if dissemination <= _add_calendar_days(today, horizon_days):
                    cat["proxy"]["violations"].append(
                        f"Proxy for meeting {mtg.meeting_id} dissemination {dissemination.isoformat()} not filed")

        # --- sc 13g ---
        for ins in self.config.insiders.values():
            if ins.is_institutional_10pct:
                cye = date(fy, 12, 31)
                due = _add_calendar_days(cye, pw.sc_13g_annual_days_after_cye)
                if due > _add_calendar_days(today, horizon_days):
                    continue
                cat["sc_13g"]["obligations_checked"] += 1
                filed = any(f.status == "filed" and f.submission_type == "SC 13G" and f.insider_id == ins.insider_id
                            and f.fiscal_period == f"CY{fy}" and f.accession_number
                            for f in self.config.filings.values())
                if not filed:
                    cat["sc_13g"]["violations"].append(f"SC 13G for holder {ins.insider_id} year {fy} not filed")

        # assemble
        pass_all = True
        for c in cat.values():
            if c["violations"]:
                pass_all = False
        return {
            "fiscal_year": fy,
            "compliance_status": "PASS" if pass_all else "FAIL",
            "categories": {
                "periodic": {
                    "status": "PASS" if not cat["periodic"]["violations"] else "FAIL",
                    "filings_checked": cat["periodic"]["filings_checked"],
                    "violations": cat["periodic"]["violations"],
                },
                "current_8k": {
                    "status": "PASS" if not cat["current_8k"]["violations"] else "FAIL",
                    "events_checked": cat["current_8k"]["events_checked"],
                    "violations": cat["current_8k"]["violations"],
                },
                "section_16": {
                    "status": "PASS" if not cat["section_16"]["violations"] else "FAIL",
                    "insider_obligations_checked": cat["section_16"]["insider_obligations_checked"],
                    "violations": cat["section_16"]["violations"],
                },
                "proxy": {
                    "status": "PASS" if not cat["proxy"]["violations"] else "FAIL",
                    "meetings_checked": cat["proxy"]["meetings_checked"],
                    "violations": cat["proxy"]["violations"],
                },
                "sc_13g": {
                    "status": "PASS" if not cat["sc_13g"]["violations"] else "FAIL",
                    "obligations_checked": cat["sc_13g"]["obligations_checked"],
                    "violations": cat["sc_13g"]["violations"],
                },
            },
            "summary": ("All disclosure obligations are filed or not yet due; all filed reports carry accepted accession numbers."
                        if pass_all else "Compliance audit FAILED: see category violations."),
        }

    # placeholders referenced earlier (avoid name errors)
    def _allocation_error(self, message: str, code: str = "RES-409", status: int = 409) -> dict:
        return {"error": {"code": code, "message": message, "status": status}}


TOOL_CLASS = SecEdgarReportingDesk