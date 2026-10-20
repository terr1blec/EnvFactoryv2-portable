"""TradeFinanceDesk environment.

A bank trade-services / documentary letter-of-credit (LC) operations desk that
reproduces the SWIFT MT7xx documentary-credit message model (MT700 issuance,
MT707 amendment) and the credit owed under UCP 600 / ISBP 745 examination
lifecycle, plus standby drawings under ISP98.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Controlled vocabularies
# ---------------------------------------------------------------------------

FORMS_OF_CREDIT = ["IRREVOCABLE", "IRREVOCABLE_TRANSFERABLE", "IRREVOCABLE_STANDBY"]
AVAILABLE_BY = ["BY_PAYMENT", "BY_ACCEPTANCE", "BY_NEGOTIATION", "BY_DEF_PAYMENT"]
CONFIRMATION_INSTRUCTIONS = ["CONFIRM", "MAY_ADD", "WITHOUT"]
ALLOWED_NOT_ALLOWED = ["ALLOWED", "NOT_ALLOWED"]
DOCUMENT_KINDS = [
    "COMMERCIAL_INVOICE", "BILL_OF_LADING", "OCEAN_BL",
    "MULTIMODAL_TRANSPORT_DOCUMENT", "AIR_WAYBILL", "RAIL_WAYBILL",
    "PACKING_LIST", "WEIGHT_LIST", "INSURANCE_DOCUMENT", "CERTIFICATE_OF_ORIGIN",
    "CERTIFICATE_OF_QUALITY", "INSPECTION_CERTIFICATE", "DRAFT",
    "DRAWN_UNDER_CREDIT", "STAND_BY_DEMAND", "TRANSPORT_DOCUMENT", "OTHER",
]
DISCREPANCY_CATEGORIES = [
    "AMOUNT", "DATE", "TRANSPORT", "INSURANCE", "INVOICE", "DESCRIPTION",
    "BENEFICIARY_CONSIGNEE", "DOCUMENT", "ENDORSEMENT", "OTHER",
]
TENORS = [
    "AT_SIGHT", "DAYS_AFTER_SIGHT", "DAYS_AFTER_SHIPMENT_DATE",
    "DAYS_AFTER_BL_DATE", "DAYS_AFTER_DOCUMENT_PRESENTATION",
]
LC_STATUSES = [
    "ISSUED", "ADVISED", "AMENDED", "EXPIRED", "CLOSED", "CANCELLED",
    "STANDBY_ISSUED",
]
PRESENTATION_STATUSES = [
    "PENDING", "COMPLYING", "DISCREPANT", "REFUSED", "WAIVED", "PAID",
    "ACCEPTED", "RELEASED", "CLOSED",
]
CURRENCIES = [
    "USD", "EUR", "GBP", "JPY", "CNY", "CAD", "AUD", "CHF", "HKD", "SGD",
    "SEK", "NOK", "KRW", "INR", "BRL", "MXN", "ZAR", "TRY", "AED", "NGN",
]
COUNTRIES = [
    "US", "CA", "MX", "BR", "DE", "FR", "GB", "NL", "BE", "CH", "IT", "ES",
    "CN", "JP", "IN", "SG", "HK", "KR", "AU", "ZA",
]
ISBP_DISCREPANCY_TEMPLATES = [
    "INVOICE_AMOUNT_EXCEEDS_CREDIT", "SHIPMENT_AFTER_LATEST_DATE",
    "ON_BOARD_NOTATION_MISSING", "INSURANCE_COVER_BELOW_110PCT",
    "DRAFT_AMOUNT_DIFFERS", "PRESENTATION_AFTER_EXPIRY",
    "TRANSSHIPMENT_PROHIBITED", "BENEFICIARY_NAME_MISMATCH",
]

CUSTOMER_TYPES = ["APPLICANT", "BENEFICIARY", "BOTH"]
CUSTOMER_STATUSES = ["ACTIVE", "INACTIVE"]

REFERENCE_TABLES = {
    "forms_of_credit": FORMS_OF_CREDIT,
    "available_by": AVAILABLE_BY,
    "confirmation_instructions": CONFIRMATION_INSTRUCTIONS,
    "allowed_not_allowed": ALLOWED_NOT_ALLOWED,
    "document_kinds": DOCUMENT_KINDS,
    "discrepancy_categories": DISCREPANCY_CATEGORIES,
    "tenors": TENORS,
    "lc_statuses": LC_STATUSES,
    "presentation_statuses": PRESENTATION_STATUSES,
    "currencies": CURRENCIES,
    "countries": COUNTRIES,
    "isbp_discrepancy_templates": ISBP_DISCREPANCY_TEMPLATES,
}

EXAMINATION_DUE_CONSEQUENCE = (
    "Precluded from asserting discrepancies (UCP 600 art. 16)"
)
EXPIRY_CONSEQUENCE = (
    "Credit expires and is no longer payable after its 31D date (UCP 600 art. 6)"
)
LATEST_SHIPMENT_CONSEQUENCE = (
    "Goods shipped after the 44C date are discrepant (UCP 600 art. 14)"
)
PRESENTATION_PERIOD_CONSEQUENCE = (
    "Presentation after the period for presentation is refused (UCP 600 art. 14(c))"
)
MATURITY_CONSEQUENCE = (
    "Deferred-payment/acceptance obligation falls due at maturity"
)


# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _fmt_date(d: date) -> str:
    return d.isoformat()


def _next_banking_day(start: date, holidays: List[str]) -> date:
    """Return the next banking day on/after start (skip weekends and holidays)."""
    holidays_set = set(holidays)
    d = start
    while True:
        if d.weekday() < 5 and _fmt_date(d) not in holidays_set:
            return d
        d += timedelta(days=1)


def _add_banking_days(start: date, days: int, holidays: List[str]) -> date:
    """Advance `days` banking days forward from `start` (inclusive start as zero)."""
    holidays_set = set(holidays)
    d = start
    count = 0
    while count < days:
        d += timedelta(days=1)
        if d.weekday() < 5 and _fmt_date(d) not in holidays_set:
            count += 1
    return d


def _add_calendar_days(start: date, days: int) -> date:
    return start + timedelta(days=days)


def _days_between(a: date, b: date) -> int:
    return (b - a).days


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Address(BaseModel):
    street1: str = Field(default="", description="Street line 1")
    street2: str = Field(default="", description="Street line 2")
    city: str = Field(default="", description="City")
    state_province: str = Field(default="", description="State/province")
    postal_code: str = Field(default="", description="Postal code")
    country_code: str = Field(default="", description="ISO 3166 country code")


class PolicyWindows(BaseModel):
    examination_banking_days: int = Field(default=5, ge=0, description="Banking days to examine")
    default_presentation_days: int = Field(default=21, ge=0, description="Default 48 presentation period in calendar days")
    advice_days: int = Field(default=2, ge=0, description="Advice window in calendar days")
    standby_drawing_days: int = Field(default=5, ge=0, description="Banking days to examine a standby drawing")


class DeskProfile(BaseModel):
    desk_id: str = Field(default="trade_desk_01", description="Bank desk identifier")
    bank_name: str = Field(default="TRADE BANK", description="Bank legal name")
    swift_bic: str = Field(default="TRBKUS33", description="8/11-char SWIFT BIC")
    swift_lt_address: str = Field(default="TRBKUS33 TRADE BANK", description="LT address for field 78")
    default_currency: str = Field(default="USD", description="Default ISO 4217 currency")
    applicant_customer_id: str = Field(default="cus_imp_1001", description="Acting importer customer id")
    charging_basis: str = Field(default="FULL_OF_CREDIT", description="FULL_OF_CREDIT | PER_CENT | PERIOD")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Temporal policy windows")
    holiday_calendar: List[str] = Field(default_factory=lambda: ["2026-07-04"], description="Banking holidays")


class Customer(BaseModel):
    customer_id: str = Field(..., description="Unique customer id")
    customer_name: str = Field(..., description="Legal name")
    customer_type: str = Field(..., description="APPLICANT | BENEFICIARY | BOTH")
    address: Address = Field(default_factory=Address, description="Physical address")
    swift_bic: Optional[str] = Field(default=None, description="SWIFT BIC")
    correspondent_bank: Optional[str] = Field(default=None, description="Correspondent bank")
    email: str = Field(default="", description="Contact email")
    phone: str = Field(default="", description="Contact phone")
    sanctioned: bool = Field(default=False, description="True blocks LC issuance participation")
    status: str = Field(default="ACTIVE", description="ACTIVE | INACTIVE")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last-update timestamp")


class DocumentRequirement(BaseModel):
    document_kind: str = Field(..., description="Document kind enum (46A)")
    issuing_party: str = Field(default="BENEFICIARY", description="Issuing party (46A)")
    clauses: str = Field(default="", description="Document clauses (46A)")


class Expiry(BaseModel):
    date: str = Field(..., description="Expiry date YYYY-MM-DD (31D)")
    place: str = Field(default="", description="Expiry place (31D)")


class LcAmendment(BaseModel):
    amendment_id: str = Field(..., description="Unique amendment id")
    lc_number: str = Field(..., description="Referenced LC number")
    amendment_number: int = Field(..., ge=0, description="Sequential per LC")
    issued_at: str = Field(default="", description="ISO-8601 creation timestamp")
    issued_to_advising_at: str = Field(default="", description="ISO-8601 sent-to-advising timestamp")
    advised_at: Optional[str] = Field(default=None, description="ISO-8601 advised timestamp")
    accepted_by_beneficiary: Optional[bool] = Field(default=None, description="Null until accepted/rejected")
    accepted_at: Optional[str] = Field(default=None, description="ISO-8601 accepted timestamp")
    fields_changed: Dict[str, object] = Field(default_factory=dict, description="Changed MT700 fields")
    changed_amount_minor: Optional[int] = Field(default=None, description="New amount if 32B changed")
    changed_expiry: Optional[str] = Field(default=None, description="New expiry date if 31D changed")
    changed_latest_shipment: Optional[str] = Field(default=None, description="New shipment date if 44C changed")
    status: str = Field(default="ISSUED", description="ISSUED | ADVISED | ACCEPTED | DECLINED | WITHDRAWN")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last-update timestamp")


class PresentationLineItem(BaseModel):
    line_id: str = Field(..., description="Unique line id")
    presentation_id: str = Field(..., description="Referenced presentation id")
    description: str = Field(default="", description="Goods description")
    quantity: float = Field(default=0.0, ge=0, description="Quantity")
    unit_of_measure: str = Field(default="", description="Unit of measure")
    unit_price_minor: int = Field(default=0, ge=0, description="Unit price in minor units")
    amount_minor: int = Field(default=0, ge=0, description="Line amount in minor units")
    hs_code: Optional[str] = Field(default=None, description="HS code")
    country_of_origin: Optional[str] = Field(default=None, description="Country code")


class Document(BaseModel):
    document_id: str = Field(..., description="Unique document id")
    presentation_id: str = Field(..., description="Referenced presentation id")
    document_kind: str = Field(..., description="Document kind enum")
    issuer: str = Field(default="", description="Issuing party name")
    document_number: str = Field(default="", description="Document reference number")
    issue_date: str = Field(default="", description="Issue date YYYY-MM-DD")
    on_board_date: Optional[str] = Field(default=None, description="Shipment evidence date")
    amount_minor: Optional[int] = Field(default=None, ge=0, description="Document amount in minor units")
    currency_code: Optional[str] = Field(default=None, description="ISO 4217 currency")
    consignee: str = Field(default="", description="Consignee name")
    notify_party: str = Field(default="", description="Notify party name")
    description: str = Field(default="", description="Goods description text")
    presented_at: str = Field(default="", description="Tender date YYYY-MM-DD")
    content_ref: str = Field(default="", description="Opaque content reference")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")


class Discrepancy(BaseModel):
    discrepancy_id: str = Field(..., description="Unique discrepancy id")
    presentation_id: str = Field(..., description="Referenced presentation id")
    category: str = Field(..., description="Discrepancy category enum")
    document_id: Optional[str] = Field(default=None, description="Referenced document id or null")
    description: str = Field(default="", description="ISBP-745 style wording")
    resolution_status: str = Field(default="OPEN", description="OPEN | CORRECTED | WAIVED")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    resolved_at: Optional[str] = Field(default=None, description="ISO-8601 resolution timestamp")


class Settlement(BaseModel):
    type: Optional[str] = Field(default=None, description="PAYMENT | ACCEPTANCE | NEGOTIATION")
    maturity_date: Optional[str] = Field(default=None, description="Maturity date for tenor")
    paid_at: Optional[str] = Field(default=None, description="Payment date")
    release_at: Optional[str] = Field(default=None, description="ISO-8601 release timestamp")
    negotiated_amount_minor: Optional[int] = Field(default=None, ge=0, description="Negotiated amount (NEGOTIATION)")
    negotiation_discount_minor: Optional[int] = Field(default=None, ge=0, description="Negotiation discount (NEGOTIATION)")


class Presentation(BaseModel):
    presentation_id: str = Field(..., description="Unique presentation id")
    lc_number: str = Field(..., description="Referenced LC")
    presentation_number: int = Field(..., ge=0, description="Per-LC sequential count")
    presented_at: str = Field(..., description="Tender date YYYY-MM-DD")
    presenting_bank: Optional[str] = Field(default=None, description="Presenting bank")
    is_negotiation: bool = Field(default=False, description="True for negotiating bank")
    currency_code: str = Field(default="USD", description="ISO 4217 currency")
    amount_requested_minor: int = Field(..., ge=0, description="Drawn amount in minor units")
    documents: List[Document] = Field(default_factory=list, description="Presented documents")
    line_items: List[PresentationLineItem] = Field(default_factory=list, description="Invoice line items")
    examine_start_banking_day: str = Field(default="", description="First banking day of examination")
    examination_due_date: str = Field(default="", description="Close of 5th banking day")
    examination_status: str = Field(default="PENDING", description="Examination status enum")
    discrepancies: List[Discrepancy] = Field(default_factory=list, description="Examination findings")
    notice_of_refusal_sent_at: Optional[str] = Field(default=None, description="ISO-8601 refusal notice timestamp")
    waiver_requested_at: Optional[str] = Field(default=None, description="ISO-8601 waiver request timestamp")
    waiver_granted_at: Optional[str] = Field(default=None, description="ISO-8601 waiver grant timestamp")
    drawn_amount_minor: int = Field(default=0, ge=0, description="Amount actually settled")
    settlement: Settlement = Field(default_factory=Settlement, description="Settlement details")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last-update timestamp")


class StandbyDrawing(BaseModel):
    drawing_id: str = Field(..., description="Unique drawing id")
    lc_number: str = Field(..., description="Referenced standby LC")
    presented_at: str = Field(..., description="Demand date YYYY-MM-DD")
    drawing_number: int = Field(..., ge=0, description="Sequential per LC")
    demand_amount_minor: int = Field(..., ge=0, description="Demand amount in minor units")
    presenter: str = Field(default="", description="Presenter name")
    statements: Dict[str, object] = Field(default_factory=dict, description="Demand statement clauses")
    status: str = Field(default="PENDING", description="PENDING | COMPLYING | DISCREPANT | HONOURED | REJECTED")
    examination_due_date: str = Field(default="", description="Due date from policy window")
    honoured_at: Optional[str] = Field(default=None, description="ISO-8601 honour timestamp")
    rejected_at: Optional[str] = Field(default=None, description="ISO-8601 reject timestamp")
    reasons: List[str] = Field(default_factory=list, description="Rejection reasons")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last-update timestamp")


class LetterOfCredit(BaseModel):
    lc_number: str = Field(..., description="Branch-prefixed LC number (field 20)")
    documentary_credit_number: str = Field(..., description="Field 20 documentary credit number")
    status: str = Field(default="ISSUED", description="LC status enum")
    sequence_of_total: str = Field(default="1/1", description="Field 27")
    form_of_credit: str = Field(..., description="Field 40A")
    date_of_issue: str = Field(..., description="Field 31C")
    expiry: Expiry = Field(..., description="Field 31D")
    currency_code: str = Field(..., description="Field 32B currency")
    amount_minor: int = Field(..., ge=0, description="Field 32B amount in minor units")
    percentage_tolerance: Optional[str] = Field(default=None, description="Field 39A")
    maximum_amount_minor: Optional[int] = Field(default=None, ge=0, description="Field 39B")
    additional_amounts_covered: Optional[str] = Field(default=None, description="Field 39C")
    available_with: str = Field(default="ANY", description="Field 41a nominated bank")
    available_by: str = Field(..., description="Field 41a available by enum")
    drafts_at: str = Field(default="AT SIGHT", description="Field 42C tenor")
    drawee: str = Field(default="", description="Field 42a drawee")
    deferred_payment_details: Optional[str] = Field(default=None, description="Field 42P")
    partial_shipments: str = Field(default="ALLOWED", description="Field 43P")
    transshipment: str = Field(default="ALLOWED", description="Field 43T")
    loading_on_board_from: str = Field(default="", description="Field 44A")
    for_transportation_to: str = Field(default="", description="Field 44E")
    latest_date_of_shipment: str = Field(..., description="Field 44C")
    shipment_period: Optional[str] = Field(default=None, description="Field 44D")
    description_of_goods: str = Field(default="", description="Field 45A")
    documents_required: List[DocumentRequirement] = Field(default_factory=list, description="Field 46A")
    additional_conditions: List[str] = Field(default_factory=list, description="Field 47A")
    period_for_presentation: str = Field(default="21 DAYS", description="Field 48")
    confirmation_instructions: str = Field(default="WITHOUT", description="Field 49")
    applicant_customer_id: str = Field(..., description="Field 50")
    beneficiary_customer_id: str = Field(..., description="Field 59")
    reimbursing_bank: Optional[str] = Field(default=None, description="Field 53a")
    advising_bank: str = Field(default="", description="Field 57a")
    charges: str = Field(default="", description="Field 71B")
    sender_to_receiver_info: Optional[str] = Field(default=None, description="Field 72")
    instructions_to_paying_bank: str = Field(default="", description="Field 78")
    issued_to_advising_at: str = Field(default="", description="ISO-8601 MT700 sent timestamp")
    advised_at: Optional[str] = Field(default=None, description="ISO-8601 advised timestamp")
    standby: bool = Field(default=False, description="True for standby credit")
    standby_draw_terms: Optional[str] = Field(default=None, description="Standby demand clause")
    amendments: List[LcAmendment] = Field(default_factory=list, description="MT707 amendments")
    presentations: List[Presentation] = Field(default_factory=list, description="Presentations")
    original_documents_released: bool = Field(default=False, description="Originals released flag")
    closed_at: Optional[str] = Field(default=None, description="ISO-8601 close timestamp")
    created_at: str = Field(default="", description="ISO-8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 last-update timestamp")


class DeskEvent(BaseModel):
    event_id: str = Field(..., description="Unique event id")
    kind: str = Field(..., description="Event kind")
    subject_type: str = Field(..., description="LC | PRESENTATION | LcAmendment | StandbyDrawing")
    subject_id: str = Field(..., description="Referenced subject id")
    created_at: str = Field(default="", description="ISO-8601 event timestamp")
    payload: Dict[str, object] = Field(default_factory=dict, description="State-change details")


class TradeFinanceState(BaseModel):
    """Top-level scenario model holding the complete desk state."""
    current_time: str = Field(default="2026-06-15T00:00:00Z", description="ISO-8601 current datetime (the environment clock)")
    profile: DeskProfile = Field(default_factory=DeskProfile, description="Singleton desk profile")
    customers: Dict[str, Customer] = Field(default={}, description="Counterparty master keyed by customer_id")
    letters_of_credit: Dict[str, LetterOfCredit] = Field(default={}, description="LCS keyed by lc_number")
    presentations: Dict[str, Presentation] = Field(default={}, description="Presentations keyed by presentation_id")
    amendments: Dict[str, LcAmendment] = Field(default={}, description="Amendments keyed by amendment_id")
    drawings: Dict[str, StandbyDrawing] = Field(default={}, description="Standby drawings keyed by drawing_id")
    discrepancies: Dict[str, Discrepancy] = Field(default={}, description="Discrepancies keyed by discrepancy_id")
    documents: Dict[str, Document] = Field(default={}, description="Documents keyed by document_id")
    events: List[DeskEvent] = Field(default_factory=list, description="Append-only audit ledger")
    lc_seq: int = Field(default=0, description="Per-desk LC number sequence")
    amd_seq: int = Field(default=0, description="Per-desk amendment number sequence")
    pres_seq: int = Field(default=0, description="Per-desk presentation id sequence")
    draw_seq: int = Field(default=0, description="Per-desk drawing id sequence")
    doc_seq: int = Field(default=0, description="Per-desk document id sequence")
    disc_seq: int = Field(default=0, description="Per-desk discrepancy id sequence")
    event_seq: int = Field(default=0, description="Per-desk event id sequence")


DATABASE_SCHEMA = [
    Address, PolicyWindows, DeskProfile, Customer, DocumentRequirement, Expiry,
    LcAmendment, PresentationLineItem, Document, Discrepancy, Settlement,
    Presentation, StandbyDrawing, LetterOfCredit, DeskEvent, TradeFinanceState,
]


AUTHORING_POLICY = {
    "seed": ["/profile", "/customers", "/letters_of_credit", "/presentations",
             "/amendments", "/drawings", "/documents", "/discrepancies",
             "/events", "/lc_seq", "/amd_seq", "/pres_seq", "/draw_seq",
             "/doc_seq", "/disc_seq", "/event_seq"],
    "advance": [
        "/letters_of_credit", "/presentations", "/amendments",
        "/drawings", "/events", "/documents", "/discrepancies", "/lc_seq",
        "/amd_seq", "/pres_seq", "/draw_seq", "/doc_seq", "/disc_seq",
        "/event_seq",
    ],
    "protected": [
        "/letters_of_credit/*/lc_number",
        "/letters_of_credit/*/documentary_credit_number",
        "/letters_of_credit/*/applicant_customer_id",
        "/letters_of_credit/*/beneficiary_customer_id",
        "/customers/*/customer_id",
        "/presentations/*/presentation_id",
        "/amendments/*/amendment_id",
        "/drawings/*/drawing_id",
        "/documents/*/document_id",
    ],
    "collections": {
        "/customers": {"key": "customer_id"},
        "/letters_of_credit": {"key": "lc_number", "counter": "/lc_seq"},
        "/presentations": {"key": "presentation_id", "counter": "/pres_seq"},
        "/amendments": {"key": "amendment_id", "counter": "/amd_seq"},
        "/drawings": {"key": "drawing_id", "counter": "/draw_seq"},
        "/documents": {"key": "document_id", "counter": "/doc_seq"},
        "/discrepancies": {"key": "discrepancy_id", "counter": "/disc_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for author-inspection edits.

    Args:
        before: state dict before edits.
        after: state dict after edits.
        mode: "seed" or "advance".

    Raises:
        ValueError: when a domain invariant is violated.
    """
    before_customers = {c: (b.get("customer_id"), b.get("customer_name"))
                        for c, b in before.get("customers", {}).items()}
    after_customers = {c: (b.get("customer_id"), b.get("customer_name"))
                       for c, b in after.get("customers", {}).items()}
    if before_customers != after_customers:
        raise ValueError("Customer identity or names are immutable in authoring edits")

    for lc_num, lc in after.get("letters_of_credit", {}).items():
        app = lc.get("applicant_customer_id")
        ben = lc.get("beneficiary_customer_id")
        if app and app not in after.get("customers", {}):
            raise ValueError(
                f"LC {lc_num} applicant {app} does not exist in customers"
            )
        if ben and ben not in after.get("customers", {}):
            raise ValueError(
                f"LC {lc_num} beneficiary {ben} does not exist in customers"
            )


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class TradeFinanceDesk:
    """Bank trade-services desk managing a documentary LC portfolio."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TradeFinanceState(**config)
        if not self.config.customers:
            self._seed_defaults()

    # -- internal helpers ---------------------------------------------------

    def _seed_defaults(self) -> None:
        """Seed the reference counterparty master and a small realistic fixture."""
        app = Customer(
            customer_id="cus_imp_1001",
            customer_name="IMPORTCO INC",
            customer_type="APPLICANT",
            address=Address(
                street1="1 MARKET ST", city="CHICAGO", state_province="IL",
                postal_code="60601", country_code="US",
            ),
            swift_bic="IMPCOUS33", email="ap@importco.com",
            phone="+1-312-555-0100", sanctioned=False, status="ACTIVE",
            created_at="2026-01-01T00:00:00Z", updated_at="2026-01-01T00:00:00Z",
        )
        ben = Customer(
            customer_id="cus_exp_2002",
            customer_name="ACME EXPORTS GMBH",
            customer_type="BENEFICIARY",
            address=Address(
                street1="2 HAFENSTR", city="HAMBURG", country_code="DE",
            ),
            swift_bic="ACMEDEHH", email="sales@acme.de",
            phone="+49-40-555-0100", sanctioned=False, status="ACTIVE",
            created_at="2026-01-01T00:00:00Z", updated_at="2026-01-01T00:00:00Z",
        )
        self.config.customers = {app.customer_id: app, ben.customer_id: ben}

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        return self.config.current_time[:10]

    def _validate_dateish(self, value: str, field: str) -> Optional[dict]:
        """Refuse a value that looks like a date but is an invalid calendar date."""
        if value and re.match(r"^\d{4}-\d{2}-\d{2}$", value):
            try:
                date.fromisoformat(value)
            except ValueError:
                return self._error("validation_error", "validation_error",
                                   f"Invalid date supplied for {field}.", field)
        return None

    def _holidays(self) -> List[str]:
        return self.config.profile.holiday_calendar

    def _error(self, etype: str, code: str, message: str, param: str = None,
               subject_id: str = None) -> dict:
        body = {"type": etype, "code": code, "message": message}
        if param:
            body["param"] = param
        if subject_id:
            body["subject_id"] = subject_id
        return {"error": body}

    def _read_lc(self, lc_number: str) -> Optional[LetterOfCredit]:
        lc = self.config.letters_of_credit.get(lc_number)
        if lc is None:
            for other in self.config.letters_of_credit.values():
                if other.documentary_credit_number == lc_number:
                    return other
        return lc

    def _next_lc_number(self) -> str:
        n = self.config.lc_seq + 1
        self.config.lc_seq = n
        return f"IM{n:07d}"

    def _next_id(self, seq_attr: str, prefix: str) -> str:
        n = getattr(self.config, seq_attr) + 1
        setattr(self.config, seq_attr, n)
        return f"{prefix}{n:03d}"

    def _append_event(self, kind: str, subject_type: str, subject_id: str,
                      payload: dict) -> None:
        self.config.event_seq += 1
        event = DeskEvent(
            event_id=f"evt_{self.config.event_seq:05d}",
            kind=kind, subject_type=subject_type, subject_id=subject_id,
            created_at=self._now(), payload=payload,
        )
        self.config.events.append(event)

    def _get_presentation(self, presentation_id: str) -> Optional[Presentation]:
        return self.config.presentations.get(presentation_id)

    def _update(self, obj: BaseModel) -> None:
        obj.updated_at = self._now()

    def _effective_amount(self, lc: LetterOfCredit) -> int:
        """Available credit amount after percentage_tolerance / maximum_amount."""
        amount = lc.amount_minor
        if lc.percentage_tolerance:
            m = re.match(r"^(\d{2})/(\d{2})$", lc.percentage_tolerance)
            if m:
                pct_plus = int(m.group(2))
                amount = int(amount * (100 + pct_plus) / 100)
        if lc.maximum_amount_minor is not None:
            amount = min(amount, lc.maximum_amount_minor)
        return amount

    def _presentation_period_days(self, lc: LetterOfCredit) -> int:
        txt = lc.period_for_presentation or ""
        m = re.search(r"(\d+)\s*DAYS", txt.upper())
        if m:
            return int(m.group(1))
        return self.config.profile.policy_windows.default_presentation_days

    def _presentation_deadline(self, lc: LetterOfCredit,
                               shipment_date: date) -> date:
        """Latest calendar date for presentation = shipment + presentation period."""
        return _add_calendar_days(shipment_date, self._presentation_period_days(lc))

    def _lc_latest_shipment(self, lc: LetterOfCredit) -> date:
        return _parse_date(lc.latest_date_of_shipment)

    def _eligible_lc_statuses(self) -> List[str]:
        return ["ISSUED", "AMENDED", "ADVISED", "STANDBY_ISSUED"]

    # -- public tools -------------------------------------------------------

    @tool
    def get_desk_profile(self) -> dict:
        """Read the desk identity, policy windows, holiday calendar, and today.

        Returns:
            The singleton DeskProfile record.
        """
        p = self.config.profile
        return {
            "desk_id": p.desk_id,
            "bank_name": p.bank_name,
            "swift_bic": p.swift_bic,
            "swift_lt_address": p.swift_lt_address,
            "default_currency": p.default_currency,
            "applicant_customer_id": p.applicant_customer_id,
            "charging_basis": p.charging_basis,
            "policy_windows": {
                "examination_banking_days": p.policy_windows.examination_banking_days,
                "default_presentation_days": p.policy_windows.default_presentation_days,
                "advice_days": p.policy_windows.advice_days,
                "standby_drawing_days": p.policy_windows.standby_drawing_days,
            },
            "holiday_calendar": list(p.holiday_calendar),
            "today": self.config.current_time[:10],
        }

    @tool
    def get_reference_data(self, table: str, query: str = None,
                           limit: int = 20) -> dict:
        """Discover every controlled code table before a write.

        Args:
            table: ReferenceTable name.
            query: Optional substring filter on row value.
            limit: Max rows returned.

        Returns:
            List envelope of matching rows.
        """
        rows = REFERENCE_TABLES.get(table)
        if rows is None:
            return self._error("invalid_table", "invalid_table",
                               f"Unknown reference table '{table}'.", "table")
        data = list(rows)
        if query:
            q = query.lower()
            data = [r for r in data if q in r.lower()]
        data = data[:limit]
        return {
            "object": "list", "table": table,
            "has_more": limit < len(data), "data": data,
        }

    @tool
    def search_customers(self, name_contains: str = None,
                         country_code: str = None, customer_type: str = None,
                         limit: int = 20) -> dict:
        """Find counterparties to obtain customer_id.

        Args:
            name_contains: Case-insensitive substring on customer_name.
            country_code: ISO 3166 country code filter.
            customer_type: APPLICANT | BENEFICIARY | BOTH.
            limit: Max rows returned (default 20).

        Returns:
            List envelope of matching Customers.
        """
        results = []
        for cust in self.config.customers.values():
            if name_contains and name_contains.lower() not in cust.customer_name.lower():
                continue
            if country_code and cust.address.country_code != country_code:
                continue
            if customer_type and cust.customer_type != customer_type:
                continue
            results.append(cust)
        results = sorted(results, key=lambda c: c.customer_id)
        results = results[:limit]
        data = [
            {
                "customer_id": c.customer_id,
                "customer_name": c.customer_name,
                "customer_type": c.customer_type,
                "address": {
                    "city": c.address.city,
                    "country_code": c.address.country_code,
                },
                "swift_bic": c.swift_bic,
                "sanctioned": c.sanctioned,
                "status": c.status,
            }
            for c in results
        ]
        return {"object": "list", "has_more": False, "data": data}

    @tool
    def get_customer(self, customer_id: str) -> dict:
        """Read one Customer by customer_id.

        Args:
            customer_id: Customer id from create_customer or search_customers.

        Returns:
            The Customer record.
        """
        cust = self.config.customers.get(customer_id)
        if cust is None:
            return self._error("not_found", "not_found", "Customer not found.",
                               "customer_id", customer_id)
        return cust.model_dump()

    @tool
    def create_customer(self, customer_name: str, customer_type: str,
                        address: dict, swift_bic: str = None, email: str = "",
                        phone: str = "", sanctioned: bool = False) -> dict:
        """Onboard a new applicant/beneficiary counterparty.

        Args:
            customer_name: Legal name.
            customer_type: APPLICANT | BENEFICIARY | BOTH.
            address: street1, street2, city, state_province, postal_code, country_code.
            swift_bic: Optional SWIFT BIC.
            email: Contact email.
            phone: Contact phone.
            sanctioned: True blocks future LC issuance.

        Returns:
            The created Customer.
        """
        if customer_type not in CUSTOMER_TYPES:
            return self._error("validation_error", "validation_error",
                               "Invalid customer_type.", "customer_type")
        addr = Address(**{k: address.get(k, "") for k in [
            "street1", "street2", "city", "state_province", "postal_code",
            "country_code"]})
        if not addr.country_code or addr.country_code not in COUNTRIES:
            return self._error("validation_error", "validation_error",
                               "Invalid country_code.", "address.country_code")
        if swift_bic:
            for cust in self.config.customers.values():
                if cust.swift_bic and cust.swift_bic == swift_bic and \
                        cust.customer_name == customer_name:
                    return self._error(
                        "dup_external_identifier", "dup_external_identifier",
                        "Customer with this SWIFT BIC and name already exists.",
                        "swift_bic", cust.customer_id)
        cid = "cus_" + self._allocate_customer_id()
        now = self._now()
        cust = Customer(
            customer_id=cid, customer_name=customer_name,
            customer_type=customer_type, address=addr, swift_bic=swift_bic,
            email=email, phone=phone, sanctioned=sanctioned, status="ACTIVE",
            created_at=now, updated_at=now,
        )
        self.config.customers[cid] = cust
        self._append_event("customer", "CUSTOMER", cid, {"created": True})
        return cust.model_dump()

    def _allocate_customer_id(self) -> str:
        """Allocate a deterministic customer id not present in state."""
        customer_seq = 1
        while True:
            cid = f"cus_{customer_seq:04d}"
            if cid not in self.config.customers:
                return cid
            customer_seq += 1

    @tool
    def create_letter_of_credit(
        self, form_of_credit: str, expiry: dict, currency_code: str,
        amount_minor: int, available_with: str, available_by: str,
        applicant_customer_id: str, beneficiary_customer_id: str,
        latest_date_of_shipment: str, loading_on_board_from: str = "",
        for_transportation_to: str = "", description_of_goods: str = "",
        documents_required: list = None, additional_conditions: list = None,
        period_for_presentation: str = None, confirmation_instructions: str = "WITHOUT",
        partial_shipments: str = "ALLOWED", transshipment: str = "ALLOWED",
        drafts_at: str = "AT SIGHT", drawee: str = "", deferred_payment_details: str = None,
        advising_bank: str = "", charges: str = "", reimbursing_bank: str = None,
        percentage_tolerance: str = None, maximum_amount_minor: int = None,
        standby_draw_terms: str = None) -> dict:
        """Issue a new MT700 documentary credit.

        Args:
            form_of_credit: Field 40A (IRREVOCABLE etc).
            expiry: {date, place} (31D).
            currency_code: ISO 4217 (32B).
            amount_minor: Credit amount in minor units (32B).
            available_with: Nominee bank or ANY (41a).
            available_by: 41a available-by enum.
            applicant_customer_id: Existing Customer id (50).
            beneficiary_customer_id: Existing Customer id (59).
            latest_date_of_shipment: 44C date.
            loading_on_board_from: 44A port of loading.
            for_transportation_to: 44E port of destination.
            description_of_goods: 45A goods clause.
            documents_required: Array of {document_kind, issuing_party, clauses}.
            additional_conditions: Array of strings (47A).
            period_for_presentation: Field 48, defaults to 21 DAYS.
            confirmation_instructions: Field 49.
            partial_shipments: Field 43P.
            transshipment: Field 43T.
            drafts_at: Field 42C tenor.
            drawee: Field 42a.
            deferred_payment_details: Field 42P.
            advising_bank: Field 57a.
            charges: Field 71B.
            reimbursing_bank: Field 53a.
            percentage_tolerance: Field 39A like 05/05.
            maximum_amount_minor: Field 39B.
            standby_draw_terms: Required for standby credits.

        Returns:
            The full LetterOfCredit.
        """
        # Validate controlled vocabularies
        if form_of_credit not in FORMS_OF_CREDIT:
            return self._error("validation_error", "validation_error",
                               "Invalid form_of_credit.", "form_of_credit")
        if available_by not in AVAILABLE_BY:
            return self._error("validation_error", "validation_error",
                               "Invalid available_by.", "available_by")
        if confirmation_instructions not in CONFIRMATION_INSTRUCTIONS:
            return self._error("validation_error", "validation_error",
                               "Invalid confirmation_instructions.",
                               "confirmation_instructions")
        if partial_shipments not in ALLOWED_NOT_ALLOWED:
            return self._error("validation_error", "validation_error",
                               "Invalid partial_shipments.", "partial_shipments")
        if transshipment not in ALLOWED_NOT_ALLOWED:
            return self._error("validation_error", "validation_error",
                               "Invalid transshipment.", "transshipment")
        if currency_code not in CURRENCIES:
            return self._error("validation_error", "validation_error",
                               "Invalid currency_code.", "currency_code")

        applicant = self.config.customers.get(applicant_customer_id)
        if applicant is None:
            return self._error("validation_error", "validation_error",
                               "Applicant not found.", "applicant_customer_id",
                               applicant_customer_id)
        beneficiary = self.config.customers.get(beneficiary_customer_id)
        if beneficiary is None:
            return self._error("validation_error", "validation_error",
                               "Beneficiary not found.", "beneficiary_customer_id",
                               beneficiary_customer_id)
        if applicant.sanctioned:
            return self._error("validation_error", "sanctioned_party",
                               "Applicant is sanctioned.", "applicant_customer_id",
                               applicant_customer_id)
        if beneficiary.sanctioned:
            return self._error("validation_error", "sanctioned_party",
                               "Beneficiary is sanctioned.",
                               "beneficiary_customer_id", beneficiary_customer_id)
        if applicant.status != "ACTIVE" or beneficiary.status != "ACTIVE":
            return self._error("validation_error", "validation_error",
                               "Parties must be ACTIVE.", "status")

        if not isinstance(expiry, dict) or not expiry.get("date"):
            return self._error("validation_error", "validation_error",
                               "Invalid expiry.", "expiry")
        try:
            expiry_date = _parse_date(expiry["date"])
        except ValueError:
            return self._error("validation_error", "validation_error",
                               "Invalid date supplied.", "expiry")
        try:
            ship_date = _parse_date(latest_date_of_shipment)
        except ValueError:
            return self._error("validation_error", "validation_error",
                               "Invalid latest_date_of_shipment.",
                               "latest_date_of_shipment")
        today = _parse_date(self._today())
        if expiry_date < ship_date:
            return self._error("validation_error", "validation_error",
                               "Expiry date must be on/after latest shipment date.",
                               "expiry")
        if ship_date < today:
            return self._error("validation_error", "validation_error",
                               "Latest shipment date cannot be before today.",
                               "latest_date_of_shipment")
        err = self._validate_dateish(loading_on_board_from,
                                     "loading_on_board_from")
        if err:
            return err
        err = self._validate_dateish(drafts_at, "drafts_at")
        if err:
            return err
        if amount_minor < 0:
            return self._error("validation_error", "validation_error",
                               "Amount must be non-negative.", "amount_minor")
        if maximum_amount_minor is not None and maximum_amount_minor < 0:
            return self._error("validation_error", "validation_error",
                               "Maximum amount must be non-negative.",
                               "maximum_amount_minor")

        standby = (form_of_credit == "IRREVOCABLE_STANDBY")
        if standby and not standby_draw_terms:
            return self._error("validation_error", "insufficient_terms",
                               "Standby draw terms are required for standby credit.",
                               "standby_draw_terms")

        if percentage_tolerance:
            m = re.match(r"^(\d{2})/(\d{2})$", percentage_tolerance)
            if not m:
                return self._error("validation_error", "validation_error",
                                   "percentage_tolerance must be like 05/05.",
                                   "percentage_tolerance")
            if amount_minor == 0 and int(m.group(1)) > 0:
                return self._error("validation_error", "validation_error",
                                   "Tolerance not applicable to zero amount.",
                                   "percentage_tolerance")

        req_docs = []
        if documents_required:
            for dr in documents_required:
                if not isinstance(dr, dict):
                    return self._error("validation_error", "validation_error",
                                       "Invalid document requirement.",
                                       "documents_required")
                kind = dr.get("document_kind")
                if kind not in DOCUMENT_KINDS:
                    return self._error("validation_error", "validation_error",
                                       f"Invalid document_kind '{kind}'.",
                                       "documents_required")
                req_docs.append(DocumentRequirement(
                    document_kind=kind,
                    issuing_party=dr.get("issuing_party", "BENEFICIARY"),
                    clauses=dr.get("clauses", ""),
                ))

        lc_number = self._next_lc_number()
        now = self._now()
        lc = LetterOfCredit(
            lc_number=lc_number, documentary_credit_number=lc_number,
            status="STANDBY_ISSUED" if standby else "ISSUED",
            form_of_credit=form_of_credit, date_of_issue=self._today(),
            expiry=Expiry(date=expiry["date"], place=expiry.get("place", "")),
            currency_code=currency_code, amount_minor=amount_minor,
            percentage_tolerance=percentage_tolerance,
            maximum_amount_minor=maximum_amount_minor,
            available_with=available_with, available_by=available_by,
            drafts_at=drafts_at, drawee=drawee,
            deferred_payment_details=deferred_payment_details,
            partial_shipments=partial_shipments, transshipment=transshipment,
            loading_on_board_from=loading_on_board_from,
            for_transportation_to=for_transportation_to,
            latest_date_of_shipment=latest_date_of_shipment,
            description_of_goods=description_of_goods,
            documents_required=req_docs,
            additional_conditions=list(additional_conditions or []),
            period_for_presentation=period_for_presentation or "21 DAYS",
            confirmation_instructions=confirmation_instructions,
            applicant_customer_id=applicant_customer_id,
            beneficiary_customer_id=beneficiary_customer_id,
            reimbursing_bank=reimbursing_bank, advising_bank=advising_bank,
            charges=charges,
            instructions_to_paying_bank=self.config.profile.swift_lt_address,
            issued_to_advising_at=now,
            standby=standby, standby_draw_terms=standby_draw_terms,
            created_at=now, updated_at=now,
        )
        self.config.letters_of_credit[lc_number] = lc
        self._append_event("issue", "LC", lc_number,
                           {"form_of_credit": form_of_credit,
                            "amount_minor": amount_minor})
        return lc.model_dump()

    @tool
    def get_letter_of_credit(self, lc_number: str) -> dict:
        """Read one LC by lc_number or documentary_credit_number.

        Args:
            lc_number: LC number or documentary credit number.

        Returns:
            The full LetterOfCredit with nested amendments and presentations.
        """
        lc = self._read_lc(lc_number)
        if lc is None:
            return self._error("not_found", "not_found",
                               "Letter of credit not found.", "lc_number",
                               lc_number)
        return lc.model_dump()

    @tool
    def list_letters_of_credit(
        self, status: str = None, form_of_credit: str = None,
        beneficiary_customer_id: str = None, expiry_from: str = None,
        expiry_to: str = None, limit: int = 20) -> dict:
        """Work/discovery queue of LCs with next open deadline attached.

        Args:
            status: LC status filter.
            form_of_credit: Form-of-credit filter.
            beneficiary_customer_id: Beneficiary filter.
            expiry_from: Inclusive lower bound on expiry.date.
            expiry_to: Inclusive upper bound on expiry.date.
            limit: Max rows.

        Returns:
            List envelope.
        """
        lcs = list(self.config.letters_of_credit.values())
        lcs = sorted(lcs, key=lambda l: l.lc_number)
        results = []
        today = _parse_date(self._today())
        for lc in lcs:
            if status and lc.status != status:
                continue
            if form_of_credit and lc.form_of_credit != form_of_credit:
                continue
            if beneficiary_customer_id and lc.beneficiary_customer_id != beneficiary_customer_id:
                continue
            exp_d = None
            try:
                exp_d = _parse_date(lc.expiry.date)
            except ValueError:
                pass
            if exp_d:
                if expiry_from and exp_d < _parse_date(expiry_from):
                    continue
                if expiry_to and exp_d > _parse_date(expiry_to):
                    continue
            nd = self._next_lc_deadline(lc)
            results.append((lc, nd))
            if len(results) >= limit:
                break
        data = []
        for lc, nd in results:
            row = {
                "lc_number": lc.lc_number,
                "status": lc.status,
                "expiry": {"date": lc.expiry.date, "place": lc.expiry.place},
                "amount_minor": lc.amount_minor,
                "currency_code": lc.currency_code,
                "form_of_credit": lc.form_of_credit,
                "beneficiary_customer_id": lc.beneficiary_customer_id,
            }
            if nd:
                row["next_deadline"] = {
                    "kind": nd["kind"], "due_date": nd["due_date"],
                    "days_remaining": nd["days_remaining"],
                    "status": nd["status"],
                }
            data.append(row)
        return {"object": "list", "has_more": False, "data": data}

    def _next_lc_deadline(self, lc: LetterOfCredit) -> Optional[dict]:
        """Derive the next open deadline (EXPIRY or LATEST_SHIPMENT) for an LC."""
        if lc.status in ("CLOSED", "CANCELLED", "EXPIRED"):
            return None
        today = _parse_date(self._today())
        candidates = []
        try:
            exp_d = _parse_date(lc.expiry.date)
            candidates.append(("EXPIRY", exp_d, "Credit expires on its 31D date"))
        except ValueError:
            pass
        try:
            ship_d = _parse_date(lc.latest_date_of_shipment)
            candidates.append(("LATEST_SHIPMENT", ship_d,
                               "Goods must be shipped by the 44C date"))
        except ValueError:
            pass
        # Only report deadlines that are still open (due >= today)
        valid = [c for c in candidates if c[1] >= today]
        if not valid:
            return None
        earliest = min(valid, key=lambda c: c[1])
        kind, due_d, obligation = earliest
        days_remaining = _days_between(today, due_d)
        if days_remaining == 0:
            status = "DUE_TODAY"
        elif days_remaining < 0:
            status = "OVERDUE"
        else:
            status = "OPEN"
        return {
            "kind": kind, "due_date": _fmt_date(due_d),
            "days_remaining": days_remaining, "status": status,
            "obligation": obligation,
        }

    @tool
    def amend_letter_of_credit(
        self, lc_number: str, amount_minor: int = None, expiry: dict = None,
        latest_date_of_shipment: str = None, documents_required: list = None,
        description_of_goods: str = None, additional_conditions: list = None,
        period_for_presentation: str = None, available_by: str = None) -> dict:
        """Create an MT707 amendment; not binding until accepted (art. 10).

        Args:
            lc_number: Target LC.
            amount_minor: New amount (32B).
            expiry: New expiry {date, place} (31D).
            latest_date_of_shipment: New shipment date (44C).
            documents_required: New 46A requirements.
            description_of_goods: New 45A description.
            additional_conditions: New 47A conditions.
            period_for_presentation: New 48 period.
            available_by: New 41a available-by.

        Returns:
            The LcAmendment.
        """
        lc = self._read_lc(lc_number)
        if lc is None:
            return self._error("not_found", "not_found",
                               "Letter of credit not found.", "lc_number",
                               lc_number)
        if lc.status not in self._eligible_lc_statuses():
            return self._error("validation_error", "not_issued",
                               "LC is not issued/amended.", "lc_number",
                               lc_number)
        if lc.status in ("CLOSED", "CANCELLED", "EXPIRED"):
            return self._error("validation_error", "not_issued",
                               "LC is closed/cancelled/expired.", "lc_number",
                               lc_number)

        if available_by is not None and available_by not in AVAILABLE_BY:
            return self._error("validation_error", "invalid_change",
                               "Invalid available_by.", "available_by")

        # Reject an empty amendment
        changed = {}
        if amount_minor is not None:
            if amount_minor < 0:
                return self._error("validation_error", "invalid_change",
                                   "Amount must be non-negative.", "amount_minor")
            changed["amount_minor"] = amount_minor
        if expiry is not None:
            if not isinstance(expiry, dict) or not expiry.get("date"):
                return self._error("validation_error", "invalid_change",
                                   "Invalid expiry.", "expiry")
            changed["expiry"] = {"date": expiry["date"],
                                 "place": expiry.get("place", "")}
        if latest_date_of_shipment is not None:
            changed["latest_date_of_shipment"] = latest_date_of_shipment
        if documents_required is not None:
            changed["documents_required"] = documents_required
        if description_of_goods is not None:
            changed["description_of_goods"] = description_of_goods
        if additional_conditions is not None:
            changed["additional_conditions"] = additional_conditions
        if period_for_presentation is not None:
            changed["period_for_presentation"] = period_for_presentation
        if available_by is not None:
            changed["available_by"] = available_by

        if not changed:
            return self._error("validation_error", "invalid_change",
                               "No fields to change.", "lc_number")

        # Validate new dates / consistency
        try:
            new_amount = changed.get("amount_minor", lc.amount_minor)
            new_expiry = changed.get("expiry", {"date": lc.expiry.date})
            new_ship = changed.get("latest_date_of_shipment",
                                   lc.latest_date_of_shipment)
            exp_d = _parse_date(new_expiry["date"])
            ship_d = _parse_date(new_ship)
            if exp_d < ship_d:
                return self._error("validation_error", "invalid_change",
                                   "New expiry before new shipment date.",
                                   "expiry")
            today = _parse_date(self._today())
            if ship_d < today:
                return self._error("validation_error", "invalid_change",
                                   "New shipment date before today.",
                                   "latest_date_of_shipment")
        except ValueError:
            return self._error("validation_error", "invalid_change",
                               "Invalid new date.", "expiry")

        # Conflict check: at most one pending (un-accepted/un-rejected) amendment
        for amd in lc.amendments:
            if amd.status in ("ISSUED", "ADVISED"):
                return self._error("amendment_conflict", "amendment_conflict",
                                   "A prior amendment is still pending acceptance.",
                                   "lc_number", lc_number)

        self.config.amd_seq += 1
        amd_id = f"amdt_{self.config.amd_seq:04d}"
        now = self._now()
        amd = LcAmendment(
            amendment_id=amd_id, lc_number=lc_number,
            amendment_number=len(lc.amendments) + 1,
            issued_at=now, issued_to_advising_at=now,
            fields_changed=changed,
            changed_amount_minor=changed.get("amount_minor"),
            changed_expiry=changed.get("expiry", {}).get("date")
            if isinstance(changed.get("expiry"), dict) else None,
            changed_latest_shipment=changed.get("latest_date_of_shipment"),
            status="ISSUED", created_at=now, updated_at=now,
        )
        lc.amendments.append(amd)
        self.config.amendments[amd_id] = amd
        self._update(lc)
        self._append_event("amend", "LcAmendment", amd_id,
                           {"fields_changed": changed})
        return amd.model_dump()

    @tool
    def accept_amendment(self, amendment_id: str) -> dict:
        """Accept a pending amendment, applying changed terms (art. 10).

        Args:
            amendment_id: Pending amendment id.

        Returns:
            The updated LetterOfCredit.
        """
        amd = self.config.amendments.get(amendment_id)
        if amd is None:
            return self._error("not_found", "not_found",
                               "Amendment not found.", "amendment_id",
                               amendment_id)
        if amd.status == "WITHDRAWN":
            return self._error("validation_error", "amendment_withdrawn",
                               "Amendment has been withdrawn.", "amendment_id",
                               amendment_id)
        if amd.status not in ("ISSUED", "ADVISED"):
            return self._error("validation_error", "not_pending",
                               "Amendment is not pending acceptance.",
                               "amendment_id", amendment_id)
        lc = self._read_lc(amd.lc_number)
        if lc is None:
            return self._error("not_found", "not_found",
                               "Letter of credit not found.", "lc_number",
                               amd.lc_number)
        now = self._now()
        # Apply changed fields
        changed = amd.fields_changed
        if "amount_minor" in changed:
            lc.amount_minor = changed["amount_minor"]
        if "expiry" in changed and isinstance(changed["expiry"], dict):
            lc.expiry.date = changed["expiry"]["date"]
            lc.expiry.place = changed["expiry"].get("place", lc.expiry.place)
        if "latest_date_of_shipment" in changed:
            lc.latest_date_of_shipment = changed["latest_date_of_shipment"]
        if "documents_required" in changed:
            req_docs = []
            for dr in changed["documents_required"]:
                req_docs.append(DocumentRequirement(
                    document_kind=dr["document_kind"],
                    issuing_party=dr.get("issuing_party", "BENEFICIARY"),
                    clauses=dr.get("clauses", ""),
                ))
            lc.documents_required = req_docs
        if "description_of_goods" in changed:
            lc.description_of_goods = changed["description_of_goods"]
        if "additional_conditions" in changed:
            lc.additional_conditions = list(changed["additional_conditions"])
        if "period_for_presentation" in changed:
            lc.period_for_presentation = changed["period_for_presentation"]
        if "available_by" in changed:
            lc.available_by = changed["available_by"]

        amd.accepted_by_beneficiary = True
        amd.accepted_at = now
        amd.status = "ACCEPTED"
        if lc.status != "STANDBY_ISSUED":
            lc.status = "AMENDED"
        amd.advised_at = now
        self._update(amd)
        self._update(lc)
        self._append_event("amend", "LcAmendment", amd.amendment_id,
                           {"accepted": True})
        return lc.model_dump()

    @tool
    def reject_amendment(self, amendment_id: str) -> dict:
        """Reject a pending amendment; original LC terms unchanged (art. 10).

        Args:
            amendment_id: Pending amendment id.

        Returns:
            The LcAmendment.
        """
        amd = self.config.amendments.get(amendment_id)
        if amd is None:
            return self._error("not_found", "not_found",
                               "Amendment not found.", "amendment_id",
                               amendment_id)
        if amd.status not in ("ISSUED", "ADVISED"):
            return self._error("validation_error", "not_pending",
                               "Amendment is not pending acceptance.",
                               "amendment_id", amendment_id)
        amd.accepted_by_beneficiary = False
        amd.status = "DECLINED"
        self._update(amd)
        self._append_event("amend", "LcAmendment", amd.amendment_id,
                           {"accepted": False})
        return amd.model_dump()

    @tool
    def cancel_letter_of_credit(self, lc_number: str) -> dict:
        """Withdraw a credit before any presentation.

        Args:
            lc_number: Target LC.

        Returns:
            The cancelled LetterOfCredit.
        """
        lc = self._read_lc(lc_number)
        if lc is None:
            return self._error("not_found", "not_found",
                               "Letter of credit not found.", "lc_number",
                               lc_number)
        if lc.status not in self._eligible_lc_statuses():
            return self._error("validation_error", "not_issued",
                               "LC is not issued/amended.", "lc_number",
                               lc_number)
        if lc.status in ("CLOSED", "CANCELLED", "EXPIRED"):
            return self._error("validation_error", "not_issued",
                               "LC is already closed/cancelled/expired.",
                               "lc_number", lc_number)
        if any(p.examination_status != "CLOSED" for p in lc.presentations):
            return self._error("validation_error", "presentation_pending",
                               "A presentation is pending.", "lc_number",
                               lc_number)
        if any(d.status == "PENDING" for d in self.config.drawings.values()
               if d.lc_number == lc_number):
            return self._error("validation_error", "presentation_pending",
                               "A standby drawing is pending.", "lc_number",
                               lc_number)
        lc.status = "CANCELLED"
        lc.closed_at = self._now()
        self._update(lc)
        self._append_event("close", "LC", lc_number, {"status": "CANCELLED"})
        return lc.model_dump()

    @tool
    def submit_presentation(
        self, lc_number: str, documents: list, amount_requested_minor: int,
        presented_at: str = None, presenting_bank: str = None,
        currency_code: str = None) -> dict:
        """Tender a batch of documents under an LC.

        Args:
            lc_number: Target LC.
            documents: Array of document fields.
            amount_requested_minor: Drawn amount in minor units.
            presented_at: Tender date; defaults to today.
            presenting_bank: Optional presenting bank.
            currency_code: ISO 4217 currency.

        Returns:
            The created Presentation.
        """
        lc = self._read_lc(lc_number)
        if lc is None:
            return self._error("not_found", "not_found",
                               "Letter of credit not found.", "lc_number",
                               lc_number)
        if lc.status not in self._eligible_lc_statuses():
            return self._error("validation_error", "not_issued",
                               "LC is not issued/amended.", "lc_number",
                               lc_number)
        if lc.status in ("CLOSED", "CANCELLED", "EXPIRED"):
            return self._error("validation_error", "expired",
                               "LC is closed/cancelled/expired.", "lc_number",
                               lc_number)

        tender = presented_at or self._today()
        try:
            tender_d = _parse_date(tender)
        except ValueError:
            return self._error("validation_error", "validation_error",
                               "Invalid presented_at.", "presented_at")
        today = _parse_date(self._today())

        if currency_code is None:
            currency_code = lc.currency_code
        if currency_code not in CURRENCIES:
            return self._error("validation_error", "validation_error",
                               "Invalid currency_code.", "currency_code")
        if currency_code != lc.currency_code:
            return self._error("validation_error", "validation_error",
                               "Presentation currency does not match LC.",
                               "currency_code")
        if amount_requested_minor < 0:
            return self._error("validation_error", "validation_error",
                               "Amount must be non-negative.",
                               "amount_requested_minor")

        # Effective amount check (art. 18(b) + tolerance)
        available = self._effective_amount(lc)
        if amount_requested_minor > available:
            return self._error("validation_error", "validation_error",
                               "Drawn amount exceeds available credit.",
                               "amount_requested_minor")

        expiry_d = _parse_date(lc.expiry.date)
        if tender_d > expiry_d:
            return self._error("validation_error", "late_presentation",
                               "Presentation received after the expiry date and "
                               "period for presentation under UCP 600 art. 6(d) "
                               "and 14(c).", "presented_at")
        # Within presentation period from shipment date
        ship_d = _parse_date(lc.latest_date_of_shipment)
        pres_deadline = self._presentation_deadline(lc, ship_d)
        if tender_d > pres_deadline:
            return self._error("validation_error", "late_presentation",
                               "Presentation received after the period for "
                               "presentation under UCP 600 art. 14(c).",
                               "presented_at", None)

        # Validate documents before writing
        doc_specs = []
        for d in documents:
            if not isinstance(d, dict):
                return self._error("validation_error", "validation_error",
                                   "Invalid document.", "documents")
            kind = d.get("document_kind")
            if kind not in DOCUMENT_KINDS:
                return self._error("validation_error", "validation_error",
                                   f"Invalid document_kind '{kind}'.",
                                   "documents")
            try:
                _parse_date(d.get("issue_date", self._today()))
            except ValueError:
                return self._error("validation_error", "validation_error",
                                   "Invalid issue_date in document.",
                                   "documents")
            if d.get("on_board_date"):
                try:
                    _parse_date(d["on_board_date"])
                except ValueError:
                    return self._error("validation_error", "validation_error",
                                       "Invalid on_board_date in document.",
                                       "documents")
            doc_specs.append(d)

        if not doc_specs:
            return self._error("validation_error", "validation_error",
                               "At least one document is required.", "documents")

        # Compute examination clock
        examine_start = _next_banking_day(tender_d, self._holidays())
        exam_days = self.config.profile.policy_windows.examination_banking_days
        due_date = _add_banking_days(examine_start, exam_days, self._holidays())

        self.config.pres_seq += 1
        pres_id = f"pres_{self.config.pres_seq:06d}"
        now = self._now()
        pres = Presentation(
            presentation_id=pres_id, lc_number=lc_number,
            presentation_number=len(lc.presentations) + 1,
            presented_at=_fmt_date(tender_d), presenting_bank=presenting_bank,
            currency_code=currency_code,
            amount_requested_minor=amount_requested_minor,
            examine_start_banking_day=_fmt_date(examine_start),
            examination_due_date=_fmt_date(due_date),
            examination_status="PENDING", created_at=now, updated_at=now,
        )

        # Build documents
        for spec in doc_specs:
            doc = self._make_document(pres_id, spec, tender)
            pres.documents.append(doc)
            self.config.documents[doc.document_id] = doc

        # Build line items from commercial invoice(s)
        invoice = next((d for d in doc_specs
                        if d.get("document_kind") == "COMMERCIAL_INVOICE"), None)
        if invoice and invoice.get("description"):
            pres.line_items.append(PresentationLineItem(
                line_id=f"line_{pres_id}_{1}",
                presentation_id=pres_id,
                description=invoice.get("description", ""),
                amount_minor=invoice.get("amount_minor", 0),
                unit_price_minor=0,
            ))

        lc.presentations.append(pres)
        self.config.presentations[pres_id] = pres
        self._update(lc)
        self._append_event("present", "PRESENTATION", pres_id,
                           {"amount": amount_requested_minor,
                            "presented_at": pres.presented_at})
        return pres.model_dump()

    def _make_document(self, pres_id: str, spec: dict, presented_at: str) -> Document:
        self.config.doc_seq += 1
        doc_id = f"doc_{self.config.doc_seq:03d}"
        now = self._now()
        return Document(
            document_id=doc_id, presentation_id=pres_id,
            document_kind=spec.get("document_kind", "OTHER"),
            issuer=spec.get("issuer", ""),
            document_number=spec.get("document_number", ""),
            issue_date=spec.get("issue_date", ""),
            on_board_date=spec.get("on_board_date"),
            amount_minor=spec.get("amount_minor"),
            currency_code=spec.get("currency_code"),
            description=spec.get("description", ""),
            presented_at=presented_at,
            content_ref=spec.get("content_ref", ""),
            created_at=now,
        )

    @tool
    def add_presented_document(
        self, presentation_id: str, document_kind: str,
        document_number: str = "", issue_date: str = "", on_board_date: str = None,
        amount_minor: int = None, currency_code: str = None, issuer: str = "",
        description: str = "", content_ref: str = "") -> dict:
        """Attach a further document to a still-unexamined presentation.

        Args:
            presentation_id: Target presentation.
            document_kind: Document kind enum.
            document_number: Document number.
            issue_date: Issue date.
            on_board_date: Optional for transport documents.
            amount_minor: Optional amount.
            currency_code: Optional currency.
            issuer: Issuer name.
            description: Description text.
            content_ref: Content reference.

        Returns:
            The updated Presentation.
        """
        pres = self._get_presentation(presentation_id)
        if pres is None:
            return self._error("not_found", "not_found",
                               "Presentation not found.", "presentation_id",
                               presentation_id)
        if pres.examination_status != "PENDING":
            return self._error("validation_error", "already_examined",
                               "Presentation already examined.",
                               "presentation_id", presentation_id)
        if document_kind not in DOCUMENT_KINDS:
            return self._error("validation_error", "validation_error",
                               "Invalid document_kind.", "document_kind")
        issue_d = issue_date or self._today()
        try:
            _parse_date(issue_d)
        except ValueError:
            return self._error("validation_error", "validation_error",
                               "Invalid issue_date.", "issue_date")
        if on_board_date:
            try:
                _parse_date(on_board_date)
            except ValueError:
                return self._error("validation_error", "validation_error",
                                   "Invalid on_board_date.", "on_board_date")
        if amount_minor is not None and amount_minor < 0:
            return self._error("validation_error", "validation_error",
                               "Amount must be non-negative.", "amount_minor")
        if currency_code is not None and currency_code not in CURRENCIES:
            return self._error("validation_error", "validation_error",
                               "Invalid currency_code.", "currency_code")
        doc = self._make_document(
            presentation_id,
            {"document_kind": document_kind, "document_number": document_number,
             "issue_date": issue_d, "on_board_date": on_board_date,
             "amount_minor": amount_minor, "currency_code": currency_code,
             "issuer": issuer, "description": description,
             "content_ref": content_ref},
            pres.presented_at,
        )
        pres.documents.append(doc)
        self.config.documents[doc.document_id] = doc
        self._update(pres)
        return pres.model_dump()

    @tool
    def get_presentation(self, presentation_id: str) -> dict:
        """Read one Presentation with nested documents, line items, discrepancies.

        Args:
            presentation_id: Presentation id.

        Returns:
            The full Presentation.
        """
        pres = self._get_presentation(presentation_id)
        if pres is None:
            return self._error("not_found", "not_found",
                               "Presentation not found.", "presentation_id",
                               presentation_id)
        return pres.model_dump()

    @tool
    def list_presentations(self, lc_number: str = None,
                           examination_status: str = None,
                           due_before: str = None, limit: int = 20) -> dict:
        """Queue of presentations by LC/status/due window.

        Args:
            lc_number: LC filter.
            examination_status: Examination status filter.
            due_before: Only presentations with due date <= this.
            limit: Max rows.

        Returns:
            List envelope.
        """
        results = []
        for pres in self.config.presentations.values():
            if lc_number and pres.lc_number != lc_number:
                continue
            if examination_status and pres.examination_status != examination_status:
                continue
            if due_before and pres.examination_due_date > due_before:
                continue
            results.append(pres)
        results = sorted(results, key=lambda p: (p.presented_at, p.presentation_id))
        results = results[:limit]
        data = [{
            "presentation_id": p.presentation_id,
            "lc_number": p.lc_number,
            "examination_status": p.examination_status,
            "examination_due_date": p.examination_due_date,
            "presented_at": p.presented_at,
            "amount_requested_minor": p.amount_requested_minor,
        } for p in results]
        return {"object": "list", "has_more": False, "data": data}

    # -- examination --------------------------------------------------------

    def _find_discrepancies(self, pres: Presentation,
                            lc: LetterOfCredit) -> List[dict]:
        """Examine documents on their face and return discrepancy descriptors."""
        disc = []
        now = self._now()
        exp_d = _parse_date(lc.expiry.date)
        present_d = _parse_date(pres.presented_at)
        shipment_d = _parse_date(lc.latest_date_of_shipment)

        # 1. Presentation within expiry and presentation period
        pres_deadline = self._presentation_deadline(lc, shipment_d)
        if present_d > exp_d or present_d > pres_deadline:
            disc.append({
                "category": "DATE",
                "document_id": None,
                "description": "PRESENTATION AFTER EXPIRY OR PERIOD FOR PRESENTATION "
                               "(art. 6(d)/14(c))",
            })

        invoice = None
        for d in pres.documents:
            if d.document_kind == "COMMERCIAL_INVOICE":
                invoice = self.config.documents.get(d.document_id)
                break

        # 2. Required 46A document kinds present
        required_kinds = [dr.document_kind for dr in lc.documents_required]
        present_kinds = [d.document_kind for d in pres.documents]
        for req in required_kinds:
            if req not in present_kinds:
                if req == "INSURANCE_DOCUMENT":
                    disc.append({
                        "category": "INSURANCE",
                        "document_id": None,
                        "description": "INSURANCE DOCUMENT ABSENT (46A REQUIRED) AND "
                                       "NO EVIDENCE OF 110 PCT COVER",
                    })
                else:
                    disc.append({
                        "category": "DOCUMENT",
                        "document_id": None,
                        "description": f"REQUIRED DOCUMENT {req} NOT PRESENTED (46A)",
                    })

        # 3. Invoice amount <= credit amount (art. 18(b))
        if invoice is not None and invoice.amount_minor is not None:
            available = self._effective_amount(lc)
            if invoice.amount_minor > available:
                disc.append({
                    "category": "AMOUNT",
                    "document_id": invoice.document_id,
                    "description": "INVOICE AMOUNT EXCEEDS CREDIT AMOUNT (art. 18(b))",
                })

        # 4. Shipment date (on-board) <= latest shipment (44C)
        for d in pres.documents:
            if d.on_board_date:
                try:
                    ob_d = _parse_date(d.on_board_date)
                    if ob_d > shipment_d:
                        disc.append({
                            "category": "TRANSPORT",
                            "document_id": d.document_id,
                            "description": "SHIPMENT AFTER LATEST DATE "
                                           "(SHIPMENT_AFTER_LATEST_DATE)",
                        })
                        break
                except ValueError:
                    pass

        # 5. Insurance cover: if INSURANCE_DOCUMENT presented, check amount coverage
        insurance = None
        for d in pres.documents:
            if d.document_kind == "INSURANCE_DOCUMENT":
                insurance = self.config.documents.get(d.document_id)
                break
        if insurance is not None and invoice is not None \
                and invoice.amount_minor is not None:
            cov = insurance.amount_minor if insurance.amount_minor is not None else 0
            need = int(invoice.amount_minor * 110 / 100)
            if cov < need:
                disc.append({
                    "category": "INSURANCE",
                    "document_id": insurance.document_id,
                    "description": "INSURANCE COVER BELOW 110 PCT OF INVOICE VALUE "
                                   "(INSURANCE_COVER_BELOW_110PCT)",
                })

        # 6. Transshipment prohibited but transport doc shows transshipment
        if lc.transshipment == "NOT_ALLOWED":
            for d in pres.documents:
                if d.document_kind in ("MULTIMODAL_TRANSPORT_DOCUMENT",):
                    if "TRANSSHIPMENT" in d.description.upper():
                        disc.append({
                            "category": "TRANSPORT",
                            "document_id": d.document_id,
                            "description": "TRANSSHIPMENT PROHIBITED (TRANSSHIPMENT_PROHIBITED)",
                        })
                        break

        # 7. On-board notation for transport documents (46A clause FULL SET CLEAN ON BOARD)
        for dr in lc.documents_required:
            if dr.document_kind in ("BILL_OF_LADING", "OCEAN_BL") and \
                    "CLEAN ON BOARD" in dr.clauses.upper():
                bl = next((d for d in pres.documents
                           if d.document_kind == dr.document_kind), None)
                if bl is not None and not bl.on_board_date:
                    disc.append({
                        "category": "TRANSPORT",
                        "document_id": bl.document_id,
                        "description": "ON-BOARD NOTATION MISSING (ON_BOARD_NOTATION_MISSING)",
                    })
                break

        # 8. Beneficiary/consignee consistency
        beneficiary = self.config.customers.get(lc.beneficiary_customer_id)
        if beneficiary is not None:
            for d in pres.documents:
                if d.document_kind == "BILL_OF_LADING" and d.consignee:
                    if beneficiary.customer_name and \
                            beneficiary.customer_name not in d.consignee.upper() and \
                            "TO ORDER" not in d.consignee.upper():
                        disc.append({
                            "category": "BENEFICIARY_CONSIGNEE",
                            "document_id": d.document_id,
                            "description": "BENEFICIARY/CONSIGNEE NAME MISMATCH "
                                           "(BENEFICIARY_NAME_MISMATCH)",
                        })
                        break

        # 9. Goods description reconciliation across documents (art. 14(d))
        if invoice is not None:
            for d in pres.documents:
                if d.document_id == invoice.document_id:
                    continue
                if d.description and invoice.description and \
                        d.description.upper() != invoice.description.upper() and \
                        len(d.description) > 0:
                    disc.append({
                        "category": "DESCRIPTION",
                        "document_id": d.document_id,
                        "description": "DOCUMENT DESCRIPTION CONFLICTS WITH INVOICE "
                                       "(art. 14(d))",
                    })
                    break

        return disc

    @tool
    def examine_presentation(self, presentation_id: str) -> dict:
        """Determine on the face of the documents whether the presentation complies.

        Args:
            presentation_id: Presentation id.

        Returns:
            The Presentation with verdict and discrepancies.
        """
        pres = self._get_presentation(presentation_id)
        if pres is None:
            return self._error("not_found", "not_found",
                               "Presentation not found.", "presentation_id",
                               presentation_id)
        if pres.examination_status != "PENDING":
            return self._error("validation_error", "validation_error",
                               "Presentation already examined.",
                               "presentation_id", presentation_id)
        if not pres.documents:
            return self._error("validation_error", "no_documents",
                               "Presentation has no documents to examine.",
                               "presentation_id", presentation_id)

        lc = self._read_lc(pres.lc_number)
        if lc is None:
            return self._error("not_found", "not_found",
                               "Letter of credit not found.", "lc_number",
                               pres.lc_number)
        disc_specs = self._find_discrepancies(pres, lc)

        now = self._now()
        for spec in disc_specs:
            self.config.disc_seq += 1
            disc_id = f"disc_{self.config.disc_seq:03d}"
            disc = Discrepancy(
                discrepancy_id=disc_id, presentation_id=pres.presentation_id,
                category=spec["category"], document_id=spec["document_id"],
                description=spec["description"], resolution_status="OPEN",
                created_at=now,
            )
            pres.discrepancies.append(disc)
            self.config.discrepancies[disc_id] = disc

        if disc_specs:
            pres.examination_status = "DISCREPANT"
        else:
            pres.examination_status = "COMPLYING"
        self._update(pres)

        # non-blocking overdue warning
        warning = None
        try:
            today = _parse_date(self._today())
            due = _parse_date(pres.examination_due_date)
            if today > due:
                warning = {"code": "examination_overdue",
                           "message": "Examination runs beyond the 5-banking-day window (art. 14(b))."}
        except ValueError:
            pass

        result = pres.model_dump()
        result["verdict"] = pres.examination_status
        if warning:
            result["warning"] = warning
        self._append_event("examine", "PRESENTATION", pres.presentation_id,
                           {"verdict": pres.examination_status,
                            "discrepancies": [d.discrepancy_id
                                              for d in pres.discrepancies]})
        return result

    @tool
    def issue_discrepancy_notice(self, presentation_id: str) -> dict:
        """Send the single art. 16 refusal notice listing every discrepancy.

        Args:
            presentation_id: Presentation id with examination_status DISCREPANT.

        Returns:
            The refusal notice with the discrepancy list.
        """
        pres = self._get_presentation(presentation_id)
        if pres is None:
            return self._error("not_found", "not_found",
                               "Presentation not found.", "presentation_id",
                               presentation_id)
        if pres.examination_status != "DISCREPANT":
            return self._error("validation_error", "complying",
                               "Presentation is not discrepant.", "presentation_id",
                               presentation_id)
        if pres.notice_of_refusal_sent_at:
            return self._error("validation_error", "complying",
                               "Refusal notice already sent.", "presentation_id",
                               presentation_id)
        try:
            today = _parse_date(self._today())
            due = _parse_date(pres.examination_due_date)
            if today > due:
                return self._error("validation_error", "notice_deadline_passed",
                                   "The 5-banking-day refusal deadline has passed.",
                                   "presentation_id", presentation_id)
        except ValueError:
            return self._error("validation_error", "notice_deadline_passed",
                               "The 5-banking-day refusal deadline has passed.",
                               "presentation_id", presentation_id)
        now = self._now()
        pres.examination_status = "REFUSED"
        pres.notice_of_refusal_sent_at = now
        self._update(pres)
        self._append_event("refuse", "PRESENTATION", pres.presentation_id,
                           {"discrepancies": [d.discrepancy_id
                                              for d in pres.discrepancies]})
        return {
            "presentation_id": pres.presentation_id,
            "lc_number": pres.lc_number,
            "examination_status": pres.examination_status,
            "notice_of_refusal_sent_at": pres.notice_of_refusal_sent_at,
            "discrepancies": [d.model_dump() for d in pres.discrepancies],
        }

    @tool
    def request_waiver(self, presentation_id: str) -> dict:
        """Applicant's request to accept discrepant documents after refusal.

        Args:
            presentation_id: Refused presentation id.

        Returns:
            The Presentation with waiver_requested_at set.
        """
        pres = self._get_presentation(presentation_id)
        if pres is None:
            return self._error("not_found", "not_found",
                               "Presentation not found.", "presentation_id",
                               presentation_id)
        if pres.examination_status != "REFUSED":
            return self._error("validation_error", "not_refused",
                               "Presentation is not refused.", "presentation_id",
                               presentation_id)
        pres.waiver_requested_at = self._now()
        self._update(pres)
        return {
            "presentation_id": pres.presentation_id,
            "examination_status": pres.examination_status,
            "waiver_requested_at": pres.waiver_requested_at,
        }

    @tool
    def waive_discrepancies(self, presentation_id: str) -> dict:
        """Applicant grants a waiver; discrepancies accepted and proceeds to honour.

        Args:
            presentation_id: Refused presentation id.

        Returns:
            The Presentation with WAIVED discrepancies.
        """
        pres = self._get_presentation(presentation_id)
        if pres is None:
            return self._error("not_found", "not_found",
                               "Presentation not found.", "presentation_id",
                               presentation_id)
        if pres.examination_status != "REFUSED":
            return self._error("validation_error", "not_refused",
                               "Presentation is not refused.", "presentation_id",
                               presentation_id)
        now = self._now()
        for d in pres.discrepancies:
            if d.resolution_status == "OPEN":
                d.resolution_status = "WAIVED"
                d.resolved_at = now
        pres.examination_status = "WAIVED"
        pres.waiver_granted_at = now
        self._update(pres)
        self._append_event("waive", "PRESENTATION", pres.presentation_id,
                           {"waived": True})
        return {
            "presentation_id": pres.presentation_id,
            "examination_status": pres.examination_status,
            "waiver_granted_at": pres.waiver_granted_at,
            "discrepancies": [{"discrepancy_id": d.discrepancy_id,
                               "resolution_status": d.resolution_status}
                              for d in pres.discrepancies],
        }

    # -- settlement ---------------------------------------------------------

    def _settle_checks(self, pres: Presentation) -> Optional[dict]:
        """Common checks for settlement tools; returns error dict or None."""
        lc = self._read_lc(pres.lc_number)
        if pres.examination_status not in ("COMPLYING", "WAIVED"):
            return self._error("validation_error", "not_compliant",
                               "Presentation is not complying or waived.",
                               "presentation_id", pres.presentation_id)
        if pres.settlement.type is not None:
            return self._error("validation_error", "already_settled",
                               "Presentation already settled.", "presentation_id",
                               pres.presentation_id)
        available = self._effective_amount(lc) if lc else pres.amount_requested_minor
        if pres.amount_requested_minor > available:
            return self._error("validation_error", "exceeds_credit",
                               "Drawn amount exceeds available credit.",
                               "amount_requested_minor", pres.presentation_id)
        return lc

    @tool
    def make_payment(self, presentation_id: str, paying_instrument: str = None,
                     paid_at: str = None) -> dict:
        """Sight settlement of a complying or waived presentation.

        Args:
            presentation_id: Complying/waived presentation id.
            paying_instrument: Optional instrument description.
            paid_at: Payment date; defaults to today.

        Returns:
            The Presentation with settlement.
        """
        pres = self._get_presentation(presentation_id)
        if pres is None:
            return self._error("not_found", "not_found",
                               "Presentation not found.", "presentation_id",
                               presentation_id)
        re_check = self._settle_checks(pres)
        if isinstance(re_check, dict):
            return re_check
        lc = re_check
        if lc.available_by in ("BY_ACCEPTANCE", "BY_DEF_PAYMENT", "BY_NEGOTIATION"):
            # Only a sight BY_PAYMENT credit may be settled via make_payment
            return self._error("validation_error", "not_compliant",
                               "Credit is not available by sight payment.",
                               "presentation_id", presentation_id)
        pay_d = paid_at or self._today()
        try:
            _parse_date(pay_d)
        except ValueError:
            return self._error("validation_error", "validation_error",
                               "Invalid paid_at.", "paid_at")
        now = self._now()
        pres.settlement.type = "PAYMENT"
        pres.settlement.paid_at = pay_d
        pres.drawn_amount_minor = pres.amount_requested_minor
        result = pres.model_dump()
        self._update(pres)
        self._update(lc)
        self._append_event("pay", "PRESENTATION", pres.presentation_id,
                           {"amount": pres.drawn_amount_minor, "type": "PAYMENT"})
        # settlement model may be newer; rebuild
        result["settlement"] = pres.settlement.model_dump()
        result["drawn_amount_minor"] = pres.drawn_amount_minor
        return result

    @tool
    def accept_for_deferred_payment(
        self, presentation_id: str, maturity_calculation: str, tenor_days: int,
        reference_date: str = None) -> dict:
        """Tenor settlement: compute maturity date for an acceptance/deferred credit.

        Args:
            presentation_id: Complying/waived presentation id.
            maturity_calculation: FROM_SIGHT | FROM_SHIPMENT_DATE.
            tenor_days: Days from reference date to maturity.
            reference_date: Optional YYYY-MM-DD.

        Returns:
            The Presentation with maturity.
        """
        pres = self._get_presentation(presentation_id)
        if pres is None:
            return self._error("not_found", "not_found",
                               "Presentation not found.", "presentation_id",
                               presentation_id)
        re_check = self._settle_checks(pres)
        if isinstance(re_check, dict):
            return re_check
        lc = re_check
        if lc.available_by not in ("BY_ACCEPTANCE", "BY_DEF_PAYMENT"):
            return self._error("validation_error", "tenor_required",
                               "LC is not available by acceptance or deferred payment.",
                               "presentation_id", presentation_id)
        if maturity_calculation not in ("FROM_SIGHT", "FROM_SHIPMENT_DATE"):
            return self._error("validation_error", "validation_error",
                               "Invalid maturity_calculation.", "maturity_calculation")
        if tenor_days < 0:
            return self._error("validation_error", "validation_error",
                               "tenor_days must be non-negative.", "tenor_days")

        if reference_date:
            try:
                base = _parse_date(reference_date)
            except ValueError:
                return self._error("validation_error", "validation_error",
                                   "Invalid reference_date.", "reference_date")
        elif maturity_calculation == "FROM_SIGHT":
            base = _parse_date(pres.presented_at)
        else:  # FROM_SHIPMENT_DATE
            ship = None
            for d in pres.documents:
                if d.on_board_date:
                    ship = d.on_board_date
                    break
            base = _parse_date(ship) if ship else _parse_date(pres.presented_at)

        maturity = _add_calendar_days(base, tenor_days)
        now = self._now()
        pres.settlement.type = "ACCEPTANCE"
        pres.settlement.maturity_date = _fmt_date(maturity)
        pres.settlement.paid_at = pres.presented_at
        pres.drawn_amount_minor = pres.amount_requested_minor
        result = pres.model_dump()
        result["settlement"] = pres.settlement.model_dump()
        self._update(pres)
        self._update(lc)
        self._append_event("accept", "PRESENTATION", pres.presentation_id,
                           {"maturity_date": _fmt_date(maturity)})
        return result

    @tool
    def record_negotiation(self, presentation_id: str,
                           negotiated_amount_minor: int,
                           negotiation_discount_minor: int = 0) -> dict:
        """Nominated-bank purchase of a complying presentation.

        Args:
            presentation_id: Complying/waived presentation id.
            negotiated_amount_minor: Amount the negotiating bank pays.
            negotiation_discount_minor: Optional discount deducted.

        Returns:
            The Presentation with settlement.
        """
        pres = self._get_presentation(presentation_id)
        if pres is None:
            return self._error("not_found", "not_found",
                               "Presentation not found.", "presentation_id",
                               presentation_id)
        re_check = self._settle_checks(pres)
        if isinstance(re_check, dict):
            return re_check
        lc = re_check
        if lc.available_by != "BY_NEGOTIATION":
            return self._error("validation_error", "not_negotiable",
                               "LC is not available by negotiation.",
                               "presentation_id", presentation_id)
        if negotiated_amount_minor != pres.amount_requested_minor:
            return self._error("validation_error", "amount_mismatch",
                               "Negotiated amount does not match drawn amount.",
                               "negotiated_amount_minor", presentation_id)
        if negotiation_discount_minor < 0:
            return self._error("validation_error", "validation_error",
                               "Discount must be non-negative.",
                               "negotiation_discount_minor")
        if negotiation_discount_minor > negotiated_amount_minor:
            return self._error("validation_error", "validation_error",
                               "Discount exceeds negotiated amount.",
                               "negotiation_discount_minor")
        now = self._now()
        pres.settlement.type = "NEGOTIATION"
        pres.settlement.paid_at = pres.presented_at
        pres.settlement.negotiated_amount_minor = negotiated_amount_minor
        pres.settlement.negotiation_discount_minor = negotiation_discount_minor
        pres.drawn_amount_minor = pres.amount_requested_minor
        result = pres.model_dump()
        result["settlement"] = pres.settlement.model_dump()
        self._update(pres)
        self._update(lc)
        self._append_event("pay", "PRESENTATION", pres.presentation_id,
                           {"type": "NEGOTIATION",
                            "negotiated": negotiated_amount_minor})
        return result

    @tool
    def release_documents(self, presentation_id: str) -> dict:
        """Hand the original documents to the applicant against settlement.

        Args:
            presentation_id: Presentation with an existing settlement.

        Returns:
            The Presentation with release confirmation.
        """
        pres = self._get_presentation(presentation_id)
        if pres is None:
            return self._error("not_found", "not_found",
                               "Presentation not found.", "presentation_id",
                               presentation_id)
        if pres.settlement.type is None:
            return self._error("validation_error", "unscheduled_release",
                               "No settlement exists to release documents against.",
                               "presentation_id", presentation_id)
        if pres.examination_status == "RELEASED" and pres.settlement.release_at:
            return self._error("validation_error", "already_released",
                               "Documents already released.", "presentation_id",
                               presentation_id)
        lc = self._read_lc(pres.lc_number)
        if lc is None:
            return self._error("not_found", "not_found",
                               "Letter of credit not found.", "lc_number",
                               pres.lc_number)
        now = self._now()
        if not lc.original_documents_released:
            lc.original_documents_released = True
        pres.examination_status = "RELEASED"
        pres.settlement.release_at = now
        self._update(pres)
        self._update(lc)
        self._append_event("release", "PRESENTATION", pres.presentation_id,
                           {"released": True})
        return {
            "presentation_id": pres.presentation_id,
            "lc_number": pres.lc_number,
            "examination_status": pres.examination_status,
            "settlement": pres.settlement.model_dump(),
            "lc": {"lc_number": lc.lc_number,
                   "original_documents_released": lc.original_documents_released},
        }

    # -- standby ------------------------------------------------------------

    @tool
    def present_standby_drawing(self, lc_number: str, demand_amount_minor: int,
                                statements: dict, presented_at: str = None) -> dict:
        """Tender a demand under a standby LC.

        Args:
            lc_number: Standby LC.
            demand_amount_minor: Demand amount in minor units.
            statements: Demand statement clauses drawn.
            presented_at: Demand date; defaults to today.

        Returns:
            The StandbyDrawing.
        """
        lc = self._read_lc(lc_number)
        if lc is None:
            return self._error("not_found", "not_found",
                               "Letter of credit not found.", "lc_number",
                               lc_number)
        if lc.form_of_credit != "IRREVOCABLE_STANDBY":
            return self._error("validation_error", "not_standby",
                               "LC is not a standby credit.", "lc_number",
                               lc_number)
        try:
            today = _parse_date(self._today())
            exp_d = _parse_date(lc.expiry.date)
            if today > exp_d:
                return self._error("validation_error", "expired",
                                   "Standby LC has expired.", "lc_number",
                                   lc_number)
        except ValueError:
            pass
        tender = presented_at or self._today()
        try:
            tender_d = _parse_date(tender)
        except ValueError:
            return self._error("validation_error", "validation_error",
                               "Invalid presented_at.", "presented_at")
        if demand_amount_minor < 0:
            return self._error("validation_error", "validation_error",
                               "Demand amount must be non-negative.",
                               "demand_amount_minor")
        if demand_amount_minor > self._effective_amount(lc):
            return self._error("validation_error", "validation_error",
                               "Demand exceeds available credit.", "demand_amount_minor")

        self.config.draw_seq += 1
        draw_id = f"draw_{self.config.draw_seq:04d}"
        standby_days = self.config.profile.policy_windows.standby_drawing_days
        days = max(standby_days, 0)
        due = _add_banking_days(tender_d, days, self._holidays())
        now = self._now()
        draw = StandbyDrawing(
            drawing_id=draw_id, lc_number=lc_number,
            presented_at=_fmt_date(tender_d),
            drawing_number=len([d for d in self.config.drawings.values()
                                if d.lc_number == lc_number]) + 1,
            demand_amount_minor=demand_amount_minor,
            statements=statements or {},
            examination_due_date=_fmt_date(due),
            status="PENDING", created_at=now, updated_at=now,
        )
        self.config.drawings[draw_id] = draw
        self._append_event("draw", "StandbyDrawing", draw_id,
                           {"demand": demand_amount_minor})
        return draw.model_dump()

    @tool
    def decide_standby_drawing(self, drawing_id: str, decision: str,
                               reasons: list = None) -> dict:
        """Examine and rule on a pending standby drawing.

        Args:
            drawing_id: Pending drawing id.
            decision: HONOUR | REJECT.
            reasons: Required on REJECT.

        Returns:
            The StandbyDrawing.
        """
        draw = self.config.drawings.get(drawing_id)
        if draw is None:
            return self._error("not_found", "not_found",
                               "Drawing not found.", "drawing_id", drawing_id)
        if draw.status != "PENDING":
            return self._error("validation_error", "not_pending",
                               "Drawing is not pending.", "drawing_id", drawing_id)
        if decision not in ("HONOUR", "REJECT"):
            return self._error("validation_error", "validation_error",
                               "Invalid decision.", "decision")
        lc = self._read_lc(draw.lc_number)
        now = self._now()
        if decision == "REJECT":
            if not reasons:
                return self._error("validation_error", "missing_reasons",
                                   "Reasons are required when rejecting a drawing.",
                                   "reasons", drawing_id)
            draw.status = "REJECTED"
            draw.rejected_at = now
            draw.reasons = list(reasons)
        else:
            draw.status = "HONOURED"
            draw.honoured_at = now
        draw.updated_at = now
        self._append_event("draw", "StandbyDrawing", drawing_id,
                           {"decision": decision})
        return draw.model_dump()

    @tool
    def get_standby_drawing(self, drawing_id: str) -> dict:
        """Read one standby drawing by drawing_id.

        Args:
            drawing_id: Drawing id.

        Returns:
            The StandbyDrawing.
        """
        draw = self.config.drawings.get(drawing_id)
        if draw is None:
            return self._error("not_found", "not_found",
                               "Drawing not found.", "drawing_id", drawing_id)
        return draw.model_dump()

    @tool
    def list_standby_drawings(self, lc_number: str = None,
                              status: str = None, limit: int = 20) -> dict:
        """Queue of standby drawings by LC / status.

        Args:
            lc_number: LC filter.
            status: Drawing status filter.
            limit: Max rows.

        Returns:
            List envelope.
        """
        results = []
        for draw in self.config.drawings.values():
            if lc_number and draw.lc_number != lc_number:
                continue
            if status and draw.status != status:
                continue
            results.append(draw)
        results = sorted(results, key=lambda d: (d.presented_at, d.drawing_id))
        results = results[:limit]
        data = [{
            "drawing_id": d.drawing_id,
            "lc_number": d.lc_number,
            "status": d.status,
            "presented_at": d.presented_at,
            "demand_amount_minor": d.demand_amount_minor,
            "examination_due_date": d.examination_due_date,
        } for d in results]
        return {"object": "list", "has_more": False, "data": data}

    # -- closure + deadlines + compliance -----------------------------------

    @tool
    def close_letter_of_credit(self, lc_number: str, reason: str) -> dict:
        """Close an LC after expiry or after all presentations settled.

        Args:
            lc_number: Target LC.
            reason: EXPIRED | FULLY_UTILIZED | APPLICANT_REQUEST.

        Returns:
            The LetterOfCredit.
        """
        lc = self._read_lc(lc_number)
        if lc is None:
            return self._error("not_found", "not_found",
                               "Letter of credit not found.", "lc_number",
                               lc_number)
        if lc.status in ("CLOSED", "CANCELLED", "EXPIRED"):
            return self._error("validation_error", "not_issued",
                               "LC is already closed/cancelled/expired.",
                               "lc_number", lc_number)
        if reason not in ("EXPIRED", "FULLY_UTILIZED", "APPLICANT_REQUEST"):
            return self._error("validation_error", "validation_error",
                               "Invalid reason.", "reason")
        if any(p.examination_status not in ("CLOSED", "RELEASED", "PAID",
                                            "ACCEPTED")
               for p in lc.presentations):
            return self._error("validation_error", "open_presentation",
                               "There are open presentations or drawings.",
                               "lc_number", lc_number)
        if any(d.status == "PENDING" for d in self.config.drawings.values()
               if d.lc_number == lc_number):
            return self._error("validation_error", "open_presentation",
                               "There are open presentations or drawings.",
                               "lc_number", lc_number)
        lc.status = "EXPIRED" if reason == "EXPIRED" else "CLOSED"
        lc.closed_at = self._now()
        self._update(lc)
        self._append_event("close", "LC", lc_number, {"reason": reason})
        return lc.model_dump()

    def _build_deadline(self, kind: str, subject_type: str, subject_id: str,
                        obligation: str, basis_date: str, due_date: str,
                        consequence: str) -> dict:
        today = _parse_date(self._today())
        due = _parse_date(due_date)
        days_remaining = _days_between(today, due)
        if days_remaining == 0:
            status = "DUE_TODAY"
        elif days_remaining < 0:
            status = "OVERDUE"
        else:
            status = "OPEN"
        deadline_id = f"dl_{kind.lower()}_{subject_id}"
        return {
            "deadline_id": deadline_id, "kind": kind,
            "subject_type": subject_type, "subject_id": subject_id,
            "obligation": obligation, "basis_date": basis_date,
            "due_date": due_date, "days_remaining": days_remaining,
            "status": status, "consequence": consequence,
        }

    def _compute_deadlines(self, kind: str = None, subject_id: str = None,
                           horizon_days: int = 30,
                           include_overdue: bool = True) -> List[dict]:
        today = _parse_date(self._today())
        deadlines = []
        for lc in self.config.letters_of_credit.values():
            if subject_id and subject_id not in (lc.lc_number,
                                                 lc.documentary_credit_number):
                continue
            if lc.status in ("CLOSED", "CANCELLED"):
                continue
            # EXPIRY
            if kind is None or kind == "EXPIRY":
                try:
                    exp_d = _parse_date(lc.expiry.date)
                    dl = self._build_deadline(
                        "EXPIRY", "LC", lc.lc_number,
                        "Credit must be presented by expiry date and place",
                        lc.date_of_issue, _fmt_date(exp_d), EXPIRY_CONSEQUENCE)
                    deadlines.append(dl)
                except ValueError:
                    pass
            # LATEST_SHIPMENT
            if kind is None or kind == "LATEST_SHIPMENT":
                try:
                    ship_d = _parse_date(lc.latest_date_of_shipment)
                    if lc.status not in ("EXPIRED",):
                        dl = self._build_deadline(
                            "LATEST_SHIPMENT", "LC", lc.lc_number,
                            "Goods must be shipped on or before latest shipment date",
                            lc.date_of_issue, _fmt_date(ship_d),
                            LATEST_SHIPMENT_CONSEQUENCE)
                        deadlines.append(dl)
                except ValueError:
                    pass
            # PRESENTATION_PERIOD
            if kind is None or kind == "PRESENTATION_PERIOD":
                try:
                    ship_d = _parse_date(lc.latest_date_of_shipment)
                    pres_dl = self._presentation_deadline(lc, ship_d)
                    dl = self._build_deadline(
                        "PRESENTATION_PERIOD", "LC", lc.lc_number,
                        "Presentation must be made within the period for presentation",
                        _fmt_date(ship_d), _fmt_date(pres_dl),
                        PRESENTATION_PERIOD_CONSEQUENCE)
                    deadlines.append(dl)
                except ValueError:
                    pass
            # AMENDMENT_ACCEPT for pending amendments
            if kind is None or kind == "AMENDMENT_ACCEPT":
                for amd in lc.amendments:
                    if amd.status in ("ISSUED", "ADVISED"):
                        dl = self._build_deadline(
                            "AMENDMENT_ACCEPT", "LcAmendment", amd.amendment_id,
                            "Beneficiary must accept or reject the proposed amendment "
                            "(UCP 600 art. 10)",
                            amd.issued_at[:10], amd.issued_at[:10],
                            "Unaccepted amendment does not bind the credit (art. 10)")
                        deadlines.append(dl)
        # Presentations
        for pres in self.config.presentations.values():
            if subject_id and subject_id != pres.presentation_id:
                continue
            if pres.examination_status == "CLOSED":
                continue
            if kind is None or kind == "EXAMINATION_DUE":
                dl = self._build_deadline(
                    "EXAMINATION_DUE", "PRESENTATION", pres.presentation_id,
                    "Examine presentation and issue refusal notice within 5 banking days",
                    pres.examine_start_banking_day, pres.examination_due_date,
                    EXAMINATION_DUE_CONSEQUENCE)
                deadlines.append(dl)
            if kind is None or kind == "MATURITY":
                if pres.settlement.maturity_date:
                    dl = self._build_deadline(
                        "MATURITY", "PRESENTATION", pres.presentation_id,
                        "Deferred-payment/acceptance obligation falls due",
                        pres.presented_at, pres.settlement.maturity_date,
                        MATURITY_CONSEQUENCE)
                    deadlines.append(dl)
        # Drawings
        for draw in self.config.drawings.values():
            if subject_id and subject_id != draw.drawing_id:
                continue
            if draw.status in ("HONOURED", "REJECTED"):
                continue
            if kind is None or kind == "STANDBY_DRAWING":
                dl = self._build_deadline(
                    "STANDBY_DRAWING", "StandbyDrawing", draw.drawing_id,
                    "Examine standby drawing within policy window (ISP98 rule 3.08)",
                    draw.presented_at, draw.examination_due_date,
                    "Precluded from rejecting a complying demand (ISP98 3.08)")
                deadlines.append(dl)
        # Filter by horizon / overdue
        if subject_id is None:
            res = []
            for dl in deadlines:
                if include_overdue and dl["status"] == "OVERDUE":
                    res.append(dl)
                elif dl["days_remaining"] <= horizon_days:
                    res.append(dl)
            deadlines = res
        deadlines.sort(key=lambda d: (d["due_date"], d["deadline_id"]))
        return deadlines

    @tool
    def list_deadlines(self, kind: str = None, subject_id: str = None,
                       horizon_days: int = 30, include_overdue: bool = True) -> dict:
        """The derived obligation inventory computed against today.

        Args:
            kind: Optional kind filter.
            subject_id: Optional subject filter.
            horizon_days: Days forward from today to include.
            include_overdue: Include overdue deadlines.

        Returns:
            List envelope of Deadline rows.
        """
        deadlines = self._compute_deadlines(kind, subject_id, horizon_days,
                                            include_overdue)
        return {"object": "list", "has_more": False, "data": deadlines}

    @tool
    def check_compliance(self, horizon_days: int = 30, lc_number: str = None) -> dict:
        """Recompute every clock and flag UCP/ISP violations.

        Args:
            horizon_days: Days forward to check.
            lc_number: Optional single-LC scope.

        Returns:
            List envelope of violations and warnings with citations.
        """
        today = _parse_date(self._today())
        violations = []
        warnings = []
        advice_days = self.config.profile.policy_windows.advice_days

        for lc in self.config.letters_of_credit.values():
            if lc_number and lc_number not in (lc.lc_number,
                                               lc.documentary_credit_number):
                continue
            if lc.status in ("CLOSED", "CANCELLED"):
                continue
            # un-advised / pending amendment past advice window
            for amd in lc.amendments:
                if amd.status in ("ISSUED", "ADVISED"):
                    issued_d = _parse_date(
                        amd.issued_at[:10] if "T" in amd.issued_at
                        else amd.issued_at)
                    expiry_d = _add_calendar_days(issued_d, advice_days)
                    if today > expiry_d:
                        violations.append({
                            "violation_id": f"v_{len(violations)+1:03d}",
                            "type": "unadvised_amendment",
                            "lc_number": lc.lc_number,
                            "subject_id": amd.amendment_id,
                            "detail": (f"Amendment {amd.amendment_id} was not "
                                       f"advised within {advice_days} days."),
                            "citation": "UCP 600 art. 10",
                        })

        for pres in self.config.presentations.values():
            lc = self._read_lc(pres.lc_number)
            if lc_number and lc_number not in (pres.lc_number,):
                if lc is None or lc_number not in (lc.lc_number,
                                                   lc.documentary_credit_number):
                    continue
            if pres.examination_status == "CLOSED":
                continue
            # missed examination deadline
            try:
                due = _parse_date(pres.examination_due_date)
            except ValueError:
                due = None
            if due is not None and today > due:
                settled = pres.examination_status in (
                    "COMPLYING", "WAIVED", "PAID", "ACCEPTED", "RELEASED")
                noticed = pres.notice_of_refusal_sent_at is not None
                if not settled and not noticed:
                    violations.append({
                        "violation_id": f"v_{len(violations)+1:03d}",
                        "type": "missed_examination_deadline",
                        "lc_number": pres.lc_number,
                        "subject_id": pres.presentation_id,
                        "detail": (f"Examination not completed by due date "
                                   f"{pres.examination_due_date}."),
                        "citation": "UCP 600 art. 14(b)/16(d)",
                    })
            # presentation beyond expiry/period
            if lc is not None:
                exp_d = _parse_date(lc.expiry.date)
                present_d = _parse_date(pres.presented_at)
                if present_d > exp_d:
                    violations.append({
                        "violation_id": f"v_{len(violations)+1:03d}",
                        "type": "late_presentation",
                        "lc_number": pres.lc_number,
                        "subject_id": pres.presentation_id,
                        "detail": "Presentation was submitted after the expiry date.",
                        "citation": "UCP 600 art. 6(d)",
                    })

        # unclosed fully-settled credits
        for lc in self.config.letters_of_credit.values():
            if lc_number and lc_number not in (lc.lc_number,
                                               lc.documentary_credit_number):
                continue
            if lc.status in ("CLOSED", "CANCELLED"):
                continue
            if lc.presentations and all(
                    p.examination_status in ("RELEASED", "CLOSED", "PAID",
                                             "ACCEPTED")
                    for p in lc.presentations):
                violations.append({
                    "violation_id": f"v_{len(violations)+1:03d}",
                    "type": "unclosed_settled_credit",
                    "lc_number": lc.lc_number,
                    "subject_id": lc.lc_number,
                    "detail": "Credit is fully settled but not marked for closure.",
                    "citation": "Desk policy",
                })

        data = violations + [
            {"violation_id": f"w_{i+1:03d}", "type": "warning",
             "lc_number": w.get("lc_number"), "subject_id": w.get("subject_id"),
             "detail": w.get("detail"), "citation": w.get("citation", "")}
            for i, w in enumerate(warnings)
        ]
        return {"object": "list", "has_more": False, "data": data}


TOOL_CLASS = TradeFinanceDesk