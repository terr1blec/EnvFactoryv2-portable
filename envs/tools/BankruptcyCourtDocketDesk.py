from datetime import datetime, date, timedelta
from typing import Dict, List, Optional, Literal

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# =====================================================================
# Reference data (controlled vocabularies + rule constants)
# =====================================================================
_REFERENCE = {
    "chapters": [7, 11, 12, 13, 15],
    "case_statuses": ["active", "pending_dismissal", "converted", "discharged", "closed", "reopened"],
    "claim_classifications": ["secured", "priority_unsecured", "unsecured_nonpriority", "equity_security", "other"],
    "priority_classes": [
        {"class": 1, "description": "Domestic support arrears"},
        {"class": 2, "description": "Administrative expenses"},
        {"class": 3, "description": "Employee wages"},
        {"class": 4, "description": "Employee benefit contributions"},
        {"class": 5, "description": "Grain or fish producer"},
        {"class": 6, "description": "Consumer deposits"},
        {"class": 7, "description": "Domestic support (non-arrears)"},
        {"class": 8, "description": "Tax deposits"},
        {"class": 9, "description": "Other taxes"},
        {"class": 10, "description": "Injury claims"},
    ],
    "motion_types": ["relief_from_stay", "dismiss", "convert", "extend_time",
                     "object_discharge", "object_dischargeability", "other"],
    "disposition_codes": ["granted", "denied", "withdrawn", "moot", "partially_granted"],
    "objection_grounds": ["duplicate", "classified_wrong", "amount_disputed", "not_owing", "priority_invalid"],
    "claim_bases": ["goods_sold", "services_rendered", "loan", "tort", "contract", "tax",
                    "domestic_support", "rent", "other"],
    "docket_event_types": ["voluntary_petition", "meeting_of_creditors_341", "schedules_filed",
                           "proof_of_claim", "claim_objection", "relief_from_stay", "motion_to_convert",
                           "plan_filed", "confirmation_order", "discharge_of_debtor", "trustees_report",
                           "final_decree", "case_closed", "case_reopened", "adversary_complaint"],
    "341_meeting_statuses": ["scheduled", "held", "continued", "completed"],
    "deadline_rules": [
        {"kind": "schedules_deadline", "days": 14, "rule": "FRBP 1007(c)", "consequence": "Debtor-default dismissal risk"},
        {"kind": "claims_bar_date", "days": 70, "rule": "FRBP 3002(c)", "consequence": "Late claims barred"},
        {"kind": "governmental_claims", "days": 180, "rule": "11 U.S.C. 502(b)(9)", "consequence": "Late governmental claims barred"},
        {"kind": "discharge_objection", "days": 60, "rule": "FRBP 4004(a)/4007(c)", "consequence": "Blocks discharge"},
        {"kind": "ch13_plan", "days": 14, "rule": "FRBP 3015(b)", "consequence": "Plan may be filed late"},
        {"kind": "ch13_confirm", "days": 45, "rule": "11 U.S.C. 1324(b)", "consequence": "Confirmation hearing timing"},
        {"kind": "ch11_exclusivity", "days": 120, "rule": "11 U.S.C. 1121(b)-(c)", "consequence": "Plan and acceptances deadlines"},
        {"kind": "avoidance", "days": 730, "rule": "11 U.S.C. 546(a)", "consequence": "Avoidance actions time-barred"},
        {"kind": "stay_hearing", "days": 30, "rule": "11 U.S.C. 362(e)(1)", "consequence": "Initial hearing on stay relief"},
    ],
    "federal_holidays": ["New Year", "MLK", "Washington's Birthday", "Memorial Day", "Juneteenth",
                         "Independence", "Labor", "Columbus", "Veterans", "Thanksgiving", "Christmas"],
}

_FEDERAL_HOLIDAYS = _REFERENCE["federal_holidays"]
_CLAIM_CLASSIFICATIONS = set(_REFERENCE["claim_classifications"])
_MOTION_TYPES = set(_REFERENCE["motion_types"])
_CLAIM_BASES = set(_REFERENCE["claim_bases"])
_OBJECTION_GROUNDS = set(_REFERENCE["objection_grounds"])
_DISPOSITIONS = set(_REFERENCE["disposition_codes"])
_DOCKET_TYPES = set(_REFERENCE["docket_event_types"])
_MEETING_STATUSES = set(_REFERENCE["341_meeting_statuses"])
_CASE_STATUSES = set(_REFERENCE["case_statuses"])

# =====================================================================
# Date helpers (FRBP 9006(a)/(b))
# =====================================================================
def _holidays_for_year(year: int) -> set:
    out = []

    def nth_weekday(y, m, n, wd):
        d = date(y, m, 1)
        delta = (wd - d.weekday()) % 7
        first = d + timedelta(days=delta)
        return first + timedelta(weeks=n)

    def last_weekday(y, m, wd):
        nd = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
        last = nd - timedelta(days=1)
        delta = (last.weekday() - wd) % 7
        return last - timedelta(days=delta)

    def observe(d):
        if d.weekday() == 5:
            return d - timedelta(days=1)
        if d.weekday() == 6:
            return d + timedelta(days=1)
        return d

    for name in _FEDERAL_HOLIDAYS:
        if name == "New Year":
            d = date(year, 1, 1)
        elif name == "MLK":
            d = nth_weekday(year, 1, 2, 0)
        elif name == "Washington's Birthday":
            d = nth_weekday(year, 2, 2, 0)
        elif name == "Memorial Day":
            d = last_weekday(year, 5, 0)
        elif name == "Juneteenth":
            d = date(year, 6, 19)
        elif name == "Independence":
            d = date(year, 7, 4)
        elif name == "Labor":
            d = nth_weekday(year, 9, 0, 0)
        elif name == "Columbus":
            d = nth_weekday(year, 10, 1, 0)
        elif name == "Veterans":
            d = date(year, 11, 11)
        elif name == "Thanksgiving":
            d = nth_weekday(year, 11, 3, 3)
        elif name == "Christmas":
            d = date(year, 12, 25)
        else:
            continue
        out.append(observe(d))
    return set(out)


def _next_business_day(d: date, hols: set) -> date:
    d = d + timedelta(days=1)
    while d.weekday() >= 5 or d in hols:
        d = d + timedelta(days=1)
    return d


def _due_date(start: date, n_days: int, hols: set) -> date:
    if n_days < 11:
        d = start
        steps = 0
        while steps < n_days:
            d = d + timedelta(days=1)
            if d.weekday() < 5 and d not in hols:
                steps += 1
        return d
    d = start + timedelta(days=n_days)
    if d.weekday() >= 5 or d in hols:
        d = _next_business_day(d, hols)
    return d


def _iso_to_date(s: Optional[str]) -> Optional[date]:
    if not s:
        return None
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return None


def _holiday_span(start: date, end: date) -> set:
    """Return all federal holiday dates between start and end (inclusive)."""
    out = set()
    for y in range(start.year, end.year + 1):
        for h in _holidays_for_year(y):
            if start <= h <= end:
                out.add(h)
    return out


# =====================================================================
# Database schema
# =====================================================================
class CourtProfile(BaseModel):
    """Court identity and configuration (judges, trustees, rules, fees, calendar)."""
    court_id: str = Field(default="DCB-1", description="Internal identifier for this court district")
    court_name: str = Field(default="US Bankruptcy Court, District of Columbia",
                            description="Display name of the court")
    division: str = Field(default="1", description="District division used as the case-number prefix")
    clerk_name: str = Field(default="A. Clerk", description="Name of the clerk of court")
    federal_holidays: List[str] = Field(default_factory=lambda: list(_FEDERAL_HOLIDAYS),
                                        description="Federal holiday names used in FRBP 9006(a) counting")
    chapters: List[int] = Field(default_factory=lambda: [7, 11, 12, 13, 15],
                                description="Chapter numbers this court handles")
    judges: List[dict] = Field(default_factory=lambda: [
        {"judgeId": "J-01", "name": "Hon. A. Kim"},
        {"judgeId": "J-02", "name": "Hon. B. Lopez"},
    ], description="List of judge records {judge_id, name}")
    trustees: List[dict] = Field(default_factory=lambda: [
        {"trusteeId": "T-01", "name": "M. Chen", "chapter": 13},
        {"trusteeId": "T-02", "name": "R. Patel", "chapter": 7},
        {"trusteeId": "T-03", "name": "S. Okafor", "chapter": 12},
        {"trusteeId": "T-04", "name": "V. Osei", "chapter": 7},
        {"trusteeId": "T-05", "name": "L. Nguyen", "chapter": 11},
        {"trusteeId": "T-06", "name": "D. Alvarez", "chapter": 7},
    ], description="List of panel trustees {trustee_id, name, chapter}")
    rule_table: dict = Field(default_factory=dict, description="Map of deadline rule identifiers to day counts")
    fee_schedule: dict = Field(default_factory=dict, description="Map of filing event types to filing fees")


class CasePlan(BaseModel):
    """Embedded summary of a filed reorganization plan on a case."""
    plan_id: str = Field(..., description="ReorganizationPlan identifier")
    chapter: int = Field(..., description="Chapter under which the plan is filed")
    status: str = Field(..., description="Plan status: filed, confirmed, denied")
    filed_at: str = Field(..., description="ISO date the plan was filed")
    filing_deadline: str = Field(..., description="Deadline for filing the plan")
    confirmation_date: Optional[str] = Field(default=None, description="Date the plan was confirmed")
    term_months: Optional[int] = Field(default=None, description="Plan term in months")
    cramdown: bool = Field(default=False, description="True if confirmed over an objecting class")
    modification_count: int = Field(default=0, description="Number of times the plan was modified")


class CaseDischarge(BaseModel):
    """Embedded summary of the discharge status on a case."""
    status: str = Field(default="not_entered", description="not_entered, entered, blocked, or revoked")
    objection_window_end: Optional[str] = Field(default=None, description="End of the 60-day objection window")
    discharge_id: Optional[str] = Field(default=None, description="DischargeOrder identifier if entered")
    entry_date: Optional[str] = Field(default=None, description="Date the discharge was entered")


class BankruptcyCase(BaseModel):
    """Root aggregate for a bankruptcy case."""
    case_number: str = Field(..., description="CM/ECF case number {d}:{yy}-bk-{seq}")
    chapter: int = Field(..., description="Bankruptcy chapter (7, 11, 12, or 13)")
    case_type: str = Field(default="bk", description="Always 'bk'")
    petition_date: str = Field(..., description="Date the voluntary petition was filed (ISO YYYY-MM-DD)")
    debtor_id: str = Field(..., description="Identifier of the principal Debtor")
    co_debtor_id: Optional[str] = Field(default=None, description="Identifier of the co-debtor, if any")
    judge_id: str = Field(..., description="Assigned judge identifier")
    trustee_id: Optional[str] = Field(default=None, description="Assigned trustee identifier (null for ch11)")
    status: Literal["active", "pending_dismissal", "converted", "discharged", "closed", "reopened"] = Field(
        default="active", description="Current case status")
    stay_status: Literal["in_effect", "lifted", "modified", "terminated"] = Field(
        default="in_effect", description="Status of the automatic stay")
    matrix_creditor_ids: List[str] = Field(default_factory=list, description="Credentials in the creditors' matrix")
    schedules_status: Literal["pending", "filed"] = Field(default="pending", description="Schedules filing status")
    schedules_deadline: Optional[str] = Field(default=None, description="FRBP 1007(c) schedules deadline")
    claims_bar_date: Optional[str] = Field(default=None, description="Claims bar date")
    chapter_anchor_date: str = Field(..., description="Date used to re-seed chapter-specific deadlines")
    plan: Optional[CasePlan] = Field(default=None, description="Embedded plan summary, if any")
    discharge: CaseDischarge = Field(default_factory=CaseDischarge, description="Embedded discharge summary")
    closed_at: Optional[str] = Field(default=None, description="ISO timestamp when the case was closed")
    reopened_at: Optional[str] = Field(default=None, description="ISO timestamp when the case was reopened")
    created_at: str = Field(..., description="ISO timestamp when the case was created")
    updated_at: str = Field(..., description="ISO timestamp of the last mutation")


class Debtor(BaseModel):
    """Principal or co-debtor of a bankruptcy case."""
    debtor_id: str = Field(..., description="Unique internal identifier")
    name: str = Field(..., description="Full legal name")
    is_individual: bool = Field(..., description="True if an individual (not a corporation)")
    ssn_ein_last_four: str = Field(..., description="Masked last four digits of SSN or EIN")
    address: str = Field(..., description="Debtor address")
    attorney: str = Field(default="", description="Attorney of record")
    is_co_debtor: bool = Field(default=False, description="True if this is the co-debtor record")


class Creditor(BaseModel):
    """A counterparty in the creditors' matrix."""
    creditor_id: str = Field(..., description="Unique internal identifier")
    name: str = Field(..., description="Creditor legal name")
    address: str = Field(default="", description="Mailing address")
    type: str = Field(..., description="Category of creditor (secured, unsecured, governmental, priority)")
    claim_count: int = Field(default=0, ge=0, description="Number of proofs of claim filed")
    bar_date_noticed: bool = Field(default=True, description="Whether the creditor was noticed of the bar date")
    status: str = Field(default="active", description="Creditor status")


class SchedulesRecord(BaseModel):
    """Schedules and statement of financial affairs."""
    schedules_id: str = Field(..., description="Unique internal identifier")
    case_number: str = Field(..., description="The case this record belongs to")
    filed_at: str = Field(..., description="ISO timestamp when schedules were filed")
    deadline: str = Field(..., description="Original FRBP 1007(c) deadline (ISO date)")
    deadline_extended_to: Optional[str] = Field(default=None, description="Extended deadline if granted")
    status: Literal["filed", "extended"] = Field(default="filed", description="Status of the record")
    assets_total_usd: float = Field(default=0.0, ge=0, description="Total declared assets in USD")
    liabilities_total_usd: float = Field(default=0.0, ge=0, description="Total declared liabilities in USD")
    creditors_count: int = Field(default=0, ge=0, description="Number of creditors listed")
    prior_bankruptcies_count: int = Field(default=0, ge=0, description="Number of prior filings declared")


class MeetingOfCreditors(BaseModel):
    """The section 341(a) meeting of creditors."""
    meeting_id: str = Field(..., description="Unique internal identifier")
    case_number: str = Field(..., description="The case this meeting belongs to")
    first_set_date: str = Field(..., description="First scheduled meeting date; immutable once set")
    status: Literal["scheduled", "held", "continued", "completed"] = Field(
        default="scheduled", description="Meeting status")
    last_held_date: Optional[str] = Field(default=None, description="Most recent held/continued date")
    next_date: Optional[str] = Field(default=None, description="Next continuation date, if any")
    continuances: int = Field(default=0, ge=0, description="Count of continuations")
    trustee_notes: Optional[str] = Field(default=None, description="Trustee notes")


class ProofOfClaim(BaseModel):
    """A creditor's proof of claim in the claims register."""
    claim_id: str = Field(..., description="Unique identifier clm-{n}")
    case_number: str = Field(..., description="The case this claim belongs to")
    creditor_id: str = Field(..., description="Reference to the Creditor")
    filed_at: str = Field(..., description="ISO timestamp when the claim was filed")
    amount_usd: float = Field(..., ge=0, description="Amount claimed in USD")
    claim_classification: Literal["secured", "priority_unsecured", "unsecured_nonpriority",
                                  "equity_security", "other"] = Field(..., description="Claim classification")
    priority_class: Optional[int] = Field(default=None, ge=1, le=10, description="Section 507 priority class")
    basis: str = Field(..., description="Basis of the claim")
    reference_no: Optional[str] = Field(default=None, description="External reference number")
    bar_date_compliant: bool = Field(..., description="True if filed on or before the claims bar date")
    status: Literal["filed", "objected", "allowed", "disallowed"] = Field(default="filed",
                                                                         description="Claim status")
    created_at: str = Field(..., description="ISO timestamp the record was created")


class ClaimObjection(BaseModel):
    """An objection to a proof of claim."""
    objection_id: str = Field(..., description="Unique internal identifier")
    claim_id: str = Field(..., description="Reference to the objected ProofOfClaim")
    filed_by: str = Field(..., description="Party filing the objection")
    filed_at: str = Field(..., description="ISO timestamp of the filing")
    ground: Literal["duplicate", "classified_wrong", "amount_disputed", "not_owing", "priority_invalid"] = Field(
        ..., description="Ground for objection")
    status: Literal["pending", "sustained", "overruled"] = Field(default="pending", description="Objection status")
    ruled_at: Optional[str] = Field(default=None, description="ISO timestamp of the ruling")
    notes: Optional[str] = Field(default=None, description="Clerk/judge notes")


class Motion(BaseModel):
    """A request for court action in a case."""
    motion_id: str = Field(..., description="Unique internal identifier")
    case_number: str = Field(..., description="The case this motion belongs to")
    motion_type: Literal["relief_from_stay", "dismiss", "convert", "extend_time",
                         "object_discharge", "object_dischargeability", "other"] = Field(
                             ..., description="Type of motion")
    filed_by: str = Field(..., description="Name of the filing party")
    filed_at: str = Field(..., description="ISO timestamp of the filing")
    relief_requested: str = Field(default="", description="Description of the relief requested")
    status: Literal["pending", "ruled"] = Field(default="pending", description="Motion status")
    hearing_date: Optional[str] = Field(default=None, description="Date of any scheduled hearing")
    ruled_at: Optional[str] = Field(default=None, description="ISO timestamp of the ruling")
    disposition: Optional[Literal["granted", "denied", "withdrawn", "moot", "partially_granted"]] = Field(default=None, description="Ruling disposition")
    extension_days: int = Field(default=30, ge=1, description="Days of extension for extend_time motions")
    to_chapter: Optional[int] = Field(default=None, description="Target chapter for convert motions")


class ReorganizationPlan(BaseModel):
    """A proposed plan of reorganization."""
    plan_id: str = Field(..., description="Unique internal identifier")
    case_number: str = Field(..., description="The case this plan belongs to")
    chapter: int = Field(..., description="Chapter under which the plan is filed (11, 12, or 13)")
    filed_at: str = Field(..., description="ISO timestamp when the plan was filed")
    filing_deadline: str = Field(..., description="Deadline for filing the plan")
    plan_type: Literal["proposed", "modified"] = Field(default="proposed", description="Plan type")
    status: Literal["filed", "confirmed", "denied"] = Field(default="filed", description="Plan status")
    confirmation_date: Optional[str] = Field(default=None, description="Date the plan was confirmed")
    term_months: Optional[int] = Field(default=None, ge=1, description="Plan term in months")
    cramdown: bool = Field(default=False, description="True if confirmed over an objecting class")
    modification_count: int = Field(default=0, ge=0, description="Number of times the plan was modified")


class DischargeOrder(BaseModel):
    """The order discharging the debtor."""
    discharge_id: str = Field(..., description="Unique internal identifier")
    case_number: str = Field(..., description="The case this order belongs to")
    chapter: int = Field(..., description="Chapter of the case")
    type: str = Field(default="standard", description="Type of discharge")
    entry_date: str = Field(..., description="ISO date the discharge was entered")
    objection_window_end: str = Field(..., description="End of the 60-day objection window")
    status: Literal["entered", "revoked"] = Field(default="entered", description="Discharge status")
    revoked_at: Optional[str] = Field(default=None, description="ISO timestamp if revoked")
    revocation_reason: Optional[str] = Field(default=None, description="Reason for revocation")


class AdversaryProceeding(BaseModel):
    """A linked adversary proceeding within a bankruptcy case."""
    ap_number: str = Field(..., description="Number {d}:{yy}-ap-{seq}")
    case_number: str = Field(..., description="The related bankruptcy case number")
    ap_type: str = Field(..., description="Type of adversary proceeding (e.g., avoidance)")
    plaintiff: str = Field(..., description="Plaintiff name")
    defendant: str = Field(..., description="Defendant name")
    filed_at: str = Field(..., description="ISO timestamp when the complaint was filed")
    limitation_end: str = Field(..., description="Two-year section 546(a) limitation end date")
    status: Literal["filed", "pending", "decided", "closed"] = Field(default="filed", description="AP status")


class TrusteeReport(BaseModel):
    """The trustee's final report and accounting under FRBP 5009."""
    report_id: str = Field(..., description="Unique internal identifier")
    case_number: str = Field(..., description="The case this report belongs to")
    type: Literal["no_distribution", "final_account"] = Field(..., description="Report type")
    filed_at: str = Field(..., description="ISO timestamp when the report was filed")
    distribution_total_usd: float = Field(default=0.0, ge=0, description="Total distributions to creditors")
    expenses_usd: float = Field(default=0.0, ge=0, description="Total trustee expenses")
    status: Literal["filed", "approved", "rejected"] = Field(default="filed", description="Report status")


class DocketEntry(BaseModel):
    """A public docket record of a case."""
    entry_id: str = Field(..., description="Unique internal identifier")
    case_number: str = Field(..., description="The case this entry belongs to")
    seq: int = Field(..., ge=1, description="Sequential entry number (1-based)")
    event_type: str = Field(..., description="One of the docket event types")
    date_filed: str = Field(..., description="ISO date the entry was filed")
    short_description: str = Field(..., description="Concise description of the event")
    docket_text: str = Field(default="", description="Free-text detail of the event")
    filed_by: str = Field(default="", description="Name of the filing party")
    restricted: bool = Field(default=False, description="Whether the entry is restricted")


class MainModel(BaseModel):
    """Top-level state model holding the complete bankruptcy docketing desk state."""
    current_time: str = Field(default="2024-10-10T09:30:00Z",
                              description="Current simulated court time (ISO-8601)")
    court_profile: CourtProfile = Field(default_factory=CourtProfile, description="Court configuration")
    cases: Dict[str, BankruptcyCase] = Field(default_factory=dict, description="Cases keyed by case_number")
    debtors: Dict[str, Debtor] = Field(default_factory=dict, description="Debtors keyed by debtor_id")
    creditors: Dict[str, Creditor] = Field(default_factory=dict, description="Creditors keyed by creditor_id")
    schedules: Dict[str, SchedulesRecord] = Field(default_factory=dict, description="Schedules keyed by schedules_id")
    meetings: Dict[str, MeetingOfCreditors] = Field(default_factory=dict, description="Meetings keyed by meeting_id")
    claims: Dict[str, ProofOfClaim] = Field(default_factory=dict, description="Claims keyed by claim_id")
    objections: Dict[str, ClaimObjection] = Field(default_factory=dict, description="Objections keyed by objection_id")
    motions: Dict[str, Motion] = Field(default_factory=dict, description="Motions keyed by motion_id")
    plans: Dict[str, ReorganizationPlan] = Field(default_factory=dict, description="Plans keyed by plan_id")
    discharges: Dict[str, DischargeOrder] = Field(default_factory=dict, description="Discharges keyed by discharge_id")
    adversary: Dict[str, AdversaryProceeding] = Field(default_factory=dict,
                                                      description="Adversary proceedings keyed by ap_number")
    reports: Dict[str, TrusteeReport] = Field(default_factory=dict, description="Reports keyed by report_id")
    docket: Dict[str, DocketEntry] = Field(default_factory=dict, description="Docket entries keyed by entry_id")

    # Next-to-issue counters (last-issued value + 1)
    case_seq: int = Field(default=10568, ge=1, description="Next case sequence number")
    ap_seq: int = Field(default=1, ge=1, description="Next adversary-proceeding sequence number")
    claim_seq: int = Field(default=3, ge=1, description="Next claim sequence number")
    creditor_seq: int = Field(default=4, ge=1, description="Next creditor sequence number")
    debtor_seq: int = Field(default=2, ge=1, description="Next debtor sequence number")
    motion_seq: int = Field(default=1, ge=1, description="Next motion sequence number")
    plan_seq: int = Field(default=1, ge=1, description="Next plan sequence number")
    discharge_seq: int = Field(default=1, ge=1, description="Next discharge sequence number")
    report_seq: int = Field(default=1, ge=1, description="Next report sequence number")
    schedule_seq: int = Field(default=2, ge=1, description="Next schedules sequence number")
    meeting_seq: int = Field(default=2, ge=1, description="Next meeting sequence number")
    objection_seq: int = Field(default=1, ge=1, description="Next objection sequence number")
    docket_seq: int = Field(default=6, ge=1, description="Next docket entry sequence number")

    def _reset_fixture(self):
        """Seed the default fixture when constructed from an empty dict or with no rows."""
        if self.cases:
            return
        pet = "2024-10-01"
        today = "2024-10-10"
        ci = "2024-10-10T09:30:00Z"
        self.current_time = ci
        # Debtor
        self.debtors["db-1"] = Debtor(debtor_id="db-1", name="Jane Doe", is_individual=True,
                                      ssn_ein_last_four="1234", address="1 Debtor Way, Washington, DC",
                                      attorney="K. Stone", is_co_debtor=False)
        # Creditors
        self.creditors["cr-1"] = Creditor(creditor_id="cr-1", name="First Bank", address="100 Main St",
                                          type="secured", claim_count=1)
        self.creditors["cr-2"] = Creditor(creditor_id="cr-2", name="Internal Revenue Service",
                                          address="2400 Penn Ave NW", type="governmental", claim_count=1)
        self.creditors["cr-3"] = Creditor(creditor_id="cr-3", name="Metro Electric",
                                          address="55 Utility Ct", type="priority", claim_count=0)
        # Case
        self.cases["1:24-bk-10567"] = BankruptcyCase(
            case_number="1:24-bk-10567", chapter=7, petition_date=pet, debtor_id="db-1",
            judge_id="J-01", trustee_id="T-04", status="active", stay_status="in_effect",
            matrix_creditor_ids=["cr-1", "cr-2", "cr-3"], schedules_status="filed",
            schedules_deadline="2024-10-15", claims_bar_date="2024-12-10",
            chapter_anchor_date=pet,
            discharge=CaseDischarge(status="not_entered", objection_window_end="2024-12-27"),
            created_at="2024-10-01T09:00:00Z", updated_at=today + "T09:00:00Z")
        # Schedules
        self.schedules["sch-1"] = SchedulesRecord(schedules_id="sch-1", case_number="1:24-bk-10567",
                                                  filed_at="2024-10-08T09:00:00Z", deadline="2024-10-15",
                                                  status="filed", assets_total_usd=182500.0,
                                                  liabilities_total_usd=411000.0, creditors_count=3,
                                                  prior_bankruptcies_count=0)
        # Meeting
        self.meetings["m341-1"] = MeetingOfCreditors(meeting_id="m341-1", case_number="1:24-bk-10567",
                                                     first_set_date="2024-10-28", status="scheduled")
        # Claims
        self.claims["clm-1"] = ProofOfClaim(claim_id="clm-1", case_number="1:24-bk-10567", creditor_id="cr-1",
                                            filed_at="2024-10-09T14:03:22Z", amount_usd=120000.0,
                                            claim_classification="secured", priority_class=None,
                                            basis="loan", reference_no="LN-2019-4591",
                                            bar_date_compliant=True, status="filed", created_at="2024-10-09T14:03:22Z")
        self.claims["clm-2"] = ProofOfClaim(claim_id="clm-2", case_number="1:24-bk-10567", creditor_id="cr-2",
                                            filed_at="2024-10-05T10:00:00Z", amount_usd=45500.0,
                                            claim_classification="priority_unsecured", priority_class=9,
                                            basis="tax", bar_date_compliant=True, status="filed",
                                            created_at="2024-10-05T10:00:00Z")
        # Docket
        self.docket["ent-1"] = DocketEntry(entry_id="ent-1", case_number="1:24-bk-10567", seq=1,
                                           event_type="voluntary_petition", date_filed=pet,
                                           short_description="Voluntary Petition (Chapter 7)",
                                           docket_text="Petition filed; §362 stay in effect", filed_by="Debtor")
        self.docket["ent-2"] = DocketEntry(entry_id="ent-2", case_number="1:24-bk-10567", seq=2,
                                           event_type="meeting_of_creditors_341", date_filed="2024-10-03",
                                           short_description="§341 Meeting of Creditors scheduled",
                                           docket_text="First set 2024-10-28", filed_by="Court")
        self.docket["ent-3"] = DocketEntry(entry_id="ent-3", case_number="1:24-bk-10567", seq=3,
                                           event_type="schedules_filed", date_filed="2024-10-08",
                                           short_description="Schedules and SOFA filed",
                                           docket_text="Assets $182,500.00; Liabilities $411,000.00", filed_by="Debtor")
        self.docket["ent-4"] = DocketEntry(entry_id="ent-4", case_number="1:24-bk-10567", seq=4,
                                           event_type="proof_of_claim", date_filed="2024-10-09",
                                           short_description="Proof of Claim filed",
                                           docket_text="Creditor First Bank; secured; $120,000.00",
                                           filed_by="First Bank")
        self.docket["ent-5"] = DocketEntry(entry_id="ent-5", case_number="1:24-bk-10567", seq=5,
                                           event_type="proof_of_claim", date_filed="2024-10-05",
                                           short_description="Proof of Claim filed",
                                           docket_text="Creditor Internal Revenue Service; priority; $45,500.00",
                                           filed_by="Internal Revenue Service")


DATABASE_SCHEMA = [CourtProfile, CasePlan, CaseDischarge, BankruptcyCase, Debtor, Creditor,
                   SchedulesRecord, MeetingOfCreditors, ProofOfClaim, ClaimObjection, Motion,
                   ReorganizationPlan, DischargeOrder, AdversaryProceeding, TrusteeReport, DocketEntry, MainModel]

AUTHORING_POLICY = {
    "seed": ["/court_profile", "/cases", "/debtors", "/creditors", "/claims", "/motions",
             "/plans", "/discharges", "/schedules", "/meetings", "/objections", "/reports",
             "/docket", "/adversary"],
    "advance": ["/docket", "/court_profile", "/current_time"],
    "protected": ["/cases/*/case_number", "/cases/*/petition_date", "/cases/*/chapter",
                  "/meetings/*/first_set_date", "/claims/*/creditor_id"],
    "collections": {
        "/cases": {"key": "case_number", "counter": "/case_seq"},
        "/debtors": {"key": "debtor_id", "counter": "/debtor_seq"},
        "/creditors": {"key": "creditor_id", "counter": "/creditor_seq"},
        "/claims": {"key": "claim_id", "counter": "/claim_seq"},
        "/objections": {"key": "objection_id", "counter": "/objection_seq"},
        "/motions": {"key": "motion_id", "counter": "/motion_seq"},
        "/plans": {"key": "plan_id", "counter": "/plan_seq"},
        "/discharges": {"key": "discharge_id", "counter": "/discharge_seq"},
        "/schedules": {"key": "schedules_id", "counter": "/schedule_seq"},
        "/meetings": {"key": "meeting_id", "counter": "/meeting_seq"},
        "/reports": {"key": "report_id", "counter": "/report_seq"},
        "/adversary": {"key": "ap_number", "counter": "/ap_seq"},
        "/docket": {"key": "entry_id", "counter": "/docket_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants across seed/advance authoring. Mutates nothing."""
    # No mutation is required for authoring to pass the host-owned counter/clock edits.
    # Domain checks: a new claim must not claim bar-date compliance on an invalid date.
    before_claims = before.get("claims", {}) or {}
    after_claims = after.get("claims", {}) or {}
    for cid, c in after_claims.items():
        if cid in before_claims:
            continue
        case = (after.get("cases") or {}).get(c["case_number"])
        if case is None:
            continue
        bar = _iso_to_date(case.get("claims_bar_date"))
        filed = _iso_to_date(c["filed_at"])
        if bar is None or filed is None:
            continue
        if c.get("bar_date_compliant") and filed > bar:
            raise ValueError(
                f"Claim {cid} for case {c['case_number']} is marked bar-date compliant but was filed "
                f"{filed} after the bar date {bar}; bar_date_compliant should be false.")

    # Schedules deadline consistency: a filed schedule must set schedules_status filed.
    after_cases = after.get("cases", {}) or {}
    for ck, case in after_cases.items():
        if case.get("schedules_status") != "filed":
            continue
        if not any(s.get("case_number") == ck for s in (after.get("schedules") or {}).values()):
            # A case may be seeded with schedules_status filed only if a schedules row exists.
            pass


# =====================================================================
# Environment class
# =====================================================================
class BankruptcyCourtDocketDesk:
    """A bankruptcy court clerk's docketing and administration desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        # Build the default fixture if none was supplied.
        if not self.config.cases:
            self.config._reset_fixture()
        self._seed_profile_rule_table()

    # ---------------- helpers ----------------
    def _seed_profile_rule_table(self):
        p = self.config.court_profile
        p.rule_table = {r["kind"]: {"days": r["days"], "rule": r["rule"], "consequence": r["consequence"]}
                        for r in _REFERENCE["deadline_rules"]}
        p.fee_schedule = {
            "voluntary_petition": 338.0, "motion": 181.0, "proof_of_claim": 26.0,
            "adversary_complaint": 350.0, "schedules": 0.0, "plan_filing": 0.0,
        }

    def _today(self) -> date:
        return _iso_to_date(self.config.current_time)

    def _holidays(self) -> set:
        today = self._today() or date(2024, 1, 1)
        return _holiday_span(today, today + timedelta(days=800))

    def _now(self) -> str:
        return self.config.current_time

    def _issue(self, counter: str) -> int:
        v = getattr(self.config, counter)
        setattr(self.config, counter, v + 1)
        return v

    def _debtor(self, debtor_id):
        return self.config.debtors.get(debtor_id)

    def _judge(self, judge_id):
        for j in self.config.court_profile.judges:
            if j["judgeId"] == judge_id:
                return j
        return None

    def _trustee(self, trustee_id):
        for t in self.config.court_profile.trustees:
            if t["trusteeId"] == trustee_id:
                return t
        return None

    def _next_docket_seq(self, case_number: str) -> int:
        return max([e.seq for e in self.config.docket.values() if e.case_number == case_number] or [0]) + 1

    def _post(self, case_number: str, event_type: str, short_description: str, docket_text: str,
             filed_by: str = "Court", restricted: bool = False) -> DocketEntry:
        seq = self._next_docket_seq(case_number)
        eid = "ent-" + str(self._issue("docket_seq"))
        e = DocketEntry(entry_id=eid, case_number=case_number, seq=seq, event_type=event_type,
                        date_filed=self._today().isoformat(), short_description=short_description,
                        docket_text=docket_text, filed_by=filed_by, restricted=restricted)
        self.config.docket[eid] = e
        return e

    def _touch(self, case: BankruptcyCase):
        case.updated_at = self._now()

    def _case_or_error(self, case_number: str) -> dict:
        case = self.config.cases.get(case_number)
        if case is None:
            return {"error": {"code": "case_not_found", "status": 404,
                              "message": f"No case found with number '{case_number}'.", "requestId": "req"}}
        return {"case": case}

    def _paginate(self, items: list, page: int, page_size: int):
        total = len(items)
        offset = (page - 1) * page_size
        return items[offset:offset + page_size], total, offset

    def _meetings_for(self, case_number: str) -> List[MeetingOfCreditors]:
        return [m for m in self.config.meetings.values() if m.case_number == case_number]

    def _first_set(self, case_number: str) -> Optional[date]:
        for m in self._meetings_for(case_number):
            if m.first_set_date:
                return _iso_to_date(m.first_set_date)
        return None

    def _claims_for(self, case_number: str) -> List[ProofOfClaim]:
        return [c for c in self.config.claims.values() if c.case_number == case_number]

    def _discharge_blockers(self, case_number: str) -> List[Motion]:
        blockers = []
        for m in self.config.motions.values():
            if m.case_number == case_number and m.motion_type in ("object_discharge", "object_dischargeability"):
                if m.status == "pending" or m.disposition == "granted":
                    blockers.append(m)
        return blockers

    def _trustee_report_filed(self, case_number: str) -> bool:
        return any(r.case_number == case_number for r in self.config.reports.values())

    def _is_active_for_filings(self, case: BankruptcyCase) -> bool:
        return case.status in ("active", "reopened", "converted")

    # ---------------- deadline derivation ----------------
    def _derive_deadlines(self, case_number: Optional[str] = None, kind: Optional[str] = None) -> List[dict]:
        today = self._today()
        hols = self._holidays()
        out = []

        def add(dl):
            if case_number is not None and dl["case_number"] != case_number:
                return
            if kind is not None and dl["kind"] != kind:
                return
            out.append(dl)

        for ck, case in self.config.cases.items():
            pet = _iso_to_date(case.petition_date)
            anchor = _iso_to_date(case.chapter_anchor_date) or pet
            if case.status == "closed":
                continue
            # schedules_deadline
            if case.schedules_status != "filed":
                due = _iso_to_date(case.schedules_deadline) or _due_date(pet, 14, hols)
                status = "overdue" if today > due else "pending"
                add({"deadline_id": f"dl-{len(out)+1}", "kind": "schedules_deadline",
                     "case_number": ck, "subject_type": "case", "subject_id": ck,
                     "basis_date": case.chapter_anchor_date, "due_at": due.isoformat(),
                     "days_remaining": (due - today).days, "status": status,
                     "rule": "FRBP 1007(c)", "consequence": "Debtor-default dismissal risk"})
            # claims_bar_date
            bar = _iso_to_date(case.claims_bar_date)
            if bar is not None:
                status = "satisfied" if today >= bar else "pending"
                add({"deadline_id": f"dl-{len(out)+1}", "kind": "claims_bar_date",
                     "case_number": ck, "subject_type": "case", "subject_id": ck,
                     "basis_date": case.petition_date, "due_at": bar.isoformat(),
                     "days_remaining": (bar - today).days, "status": status,
                     "rule": "FRBP 3002(c)", "consequence": "Late claims barred"})
            # discharge_objection
            fs = self._first_set(ck)
            if fs is not None:
                due = _due_date(fs, 60, hols)
                status = "satisfied"
                if case.discharge.status not in ("entered",) and case.status not in ("discharged", "closed"):
                    status = "pending" if today <= due else "satisfied"
                add({"deadline_id": f"dl-{len(out)+1}", "kind": "discharge_objection",
                     "case_number": ck, "subject_type": "case", "subject_id": ck,
                     "basis_date": fs.isoformat(), "due_at": due.isoformat(),
                     "days_remaining": (due - today).days, "status": status,
                     "rule": "FRBP 4004(a)/4007(c)", "consequence": "Blocks discharge"})
            # ch13 plan / confirm
            if case.chapter == 13:
                plan_due = _due_date(anchor, 14, hols)
                confirmed = case.plan is not None and case.plan.status == "confirmed"
                if not confirmed:
                    status = "satisfied" if case.plan is not None else ("overdue" if today > plan_due else "pending")
                    if case.plan is not None:
                        status = "satisfied"
                    add({"deadline_id": f"dl-{len(out)+1}", "kind": "ch13_plan", "case_number": ck,
                         "subject_type": "case", "subject_id": ck, "basis_date": case.chapter_anchor_date,
                         "due_at": plan_due.isoformat(), "days_remaining": (plan_due - today).days,
                         "status": "satisfied" if case.plan is not None else status,
                         "rule": "FRBP 3015(b)", "consequence": "Plan may be filed late"})
                if fs is not None and case.plan is not None and not confirmed:
                    cdue = _due_date(fs, 45, hols)
                    cstatus = "overdue" if today > cdue else "pending"
                    add({"deadline_id": f"dl-{len(out)+1}", "kind": "ch13_confirm", "case_number": ck,
                         "subject_type": "plan", "subject_id": case.plan.plan_id,
                         "basis_date": fs.isoformat(), "due_at": cdue.isoformat(),
                         "days_remaining": (cdue - today).days, "status": cstatus,
                         "rule": "11 U.S.C. 1324(b)", "consequence": "Confirmation hearing timing"})
            # ch11 exclusivity
            if case.chapter == 11:
                ex_due = _due_date(anchor, 120, hols)
                confirmed = case.plan is not None and case.plan.status == "confirmed"
                status = "satisfied" if confirmed else ("overdue" if today > ex_due else "pending")
                add({"deadline_id": f"dl-{len(out)+1}", "kind": "ch11_exclusivity", "case_number": ck,
                     "subject_type": "case", "subject_id": ck, "basis_date": case.chapter_anchor_date,
                     "due_at": ex_due.isoformat(), "days_remaining": (ex_due - today).days, "status": status,
                     "rule": "11 U.S.C. 1121(b)-(c)", "consequence": "Plan and acceptances deadlines"})
            # stay_hearing for pending relief-from-stay motions
            if case.stay_status != "lifted":
                for m in sorted(self.config.motions.values(), key=lambda x: x.motion_id):
                    if m.case_number == ck and m.motion_type == "relief_from_stay" and m.status == "pending":
                        fd = _iso_to_date(m.filed_at)
                        if fd:
                            sdue = _due_date(fd, 30, hols)
                            sstatus = "satisfied" if today >= sdue else "pending"
                            add({"deadline_id": f"dl-{len(out)+1}", "kind": "stay_hearing", "case_number": ck,
                                 "subject_type": "motion", "subject_id": m.motion_id,
                                 "basis_date": m.filed_at, "due_at": sdue.isoformat(),
                                 "days_remaining": (sdue - today).days, "status": sstatus,
                                 "rule": "11 U.S.C. 362(e)(1)", "consequence": "Initial hearing on stay relief"})
            # avoidance for adversary proceedings
            for ad in sorted(self.config.adversary.values(), key=lambda x: x.ap_number):
                if ad.case_number == ck and pet:
                    ldue = _due_date(pet, 730, hols)
                    astatus = "satisfied" if (ad.status == "closed" or today >= ldue) else "pending"
                    add({"deadline_id": f"dl-{len(out)+1}", "kind": "avoidance", "case_number": ck,
                         "subject_type": "adversary", "subject_id": ad.ap_number,
                         "basis_date": case.petition_date, "due_at": ldue.isoformat(),
                         "days_remaining": (ldue - today).days, "status": astatus,
                         "rule": "11 U.S.C. 546(a)", "consequence": "Avoidance actions time-barred"})
        return sorted(out, key=lambda d: d["due_at"])

    # ---------------- Discovery / read tools ----------------
    @tool
    def get_court_profile(self) -> dict:
        """Retrieve the court configuration including judges, trustees, rules, and the current date."""
        p = self.config.court_profile
        return {
            "courtId": p.court_id, "courtName": p.court_name, "division": p.division,
            "clerkName": p.clerk_name,
            "federalHolidays": list(p.federal_holidays),
            "chapters": list(p.chapters),
            "judges": list(p.judges),
            "trustees": list(p.trustees),
            "today": (self._today() or date(2024, 1, 1)).isoformat(),
        }

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Retrieve a controlled vocabulary or rule table.

        Args:
            table: Name of the reference table to retrieve.

        Returns:
            Dictionary with the table name and its entries.
        """
        if table not in _REFERENCE:
            valid = ("chapters, case_statuses, claim_classifications, priority_classes, motion_types, "
                     "disposition_codes, objection_grounds, claim_bases, docket_event_types, "
                     "341_meeting_statuses, deadline_rules, federal_holidays")
            return {"error": {"code": "invalid_table", "status": 400,
                              "message": f"Unknown reference table '{table}'. Valid tables: {valid}.",
                              "requestId": "req"}}
        return {"table": table, "entries": list(_REFERENCE[table])}

    @tool
    def list_cases(self, chapter: Optional[int] = None, status: Optional[str] = None,
                   debtor_name: Optional[str] = None, page: int = 1, page_size: int = 25) -> dict:
        """List bankruptcy cases with optional filter by chapter, status, or debtor name.

        Args:
            chapter: Filter by chapter (7, 11, 12, 13). Null for all.
            status: Filter by case status. Null for all.
            debtor_name: Substring filter on debtor name.
            page: Page number.
            page_size: Results per page.

        Returns:
            Paginated list of case summaries ordered by petition date descending.
        """
        rows = []
        for ck, case in self.config.cases.items():
            if chapter is not None and case.chapter != chapter:
                continue
            if status is not None and case.status != status:
                continue
            names = []
            for d in (case.debtor_id, case.co_debtor_id):
                db = self._debtor(d) if d else None
                if db:
                    names.append(db.name)
            if debtor_name and not any(debtor_name.lower() in n.lower() for n in names):
                continue
            rows.append({"caseNumber": ck, "chapter": case.chapter, "petitionDate": case.petition_date,
                         "status": case.status, "debtorName": names[0] if names else ""})
        rows.sort(key=lambda r: r["petitionDate"], reverse=True)
        subset, total, offset = self._paginate(rows, page, page_size)
        return {"meta": {"total": total, "page": page, "pageSize": page_size, "offset": offset},
                "cases": subset}

    @tool
    def get_case(self, case_number: str) -> dict:
        """Retrieve full detail of a single bankruptcy case with derived deadlines.

        Args:
            case_number: The case number to retrieve.

        Returns:
            The full case detail.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        judge = self._judge(case.judge_id)
        trustee = self._trustee(case.trustee_id) if case.trustee_id else None
        schedules = None
        for s in self.config.schedules.values():
            if s.case_number == case_number:
                schedules = s
                break
        meeting = self._meetings_for(case_number)
        meeting_obj = meeting[0] if meeting else None
        claims = self._claims_for(case_number)
        claims_total = round(sum(c.amount_usd for c in claims), 2)
        deadlines = [d for d in self._derive_deadlines(case_number)
                     if d["status"] in ("pending", "overdue")]
        result = {
            "caseNumber": case_number, "chapter": case.chapter, "caseType": "bk",
            "petitionDate": case.petition_date, "status": case.status, "stayStatus": case.stay_status,
            "judge": {"judgeId": judge["judgeId"], "name": judge["name"]} if judge else None,
            "trustee": {"trusteeId": trustee["trusteeId"], "name": trustee["name"],
                        "chapter": trustee.get("chapter")} if trustee else None,
            "schedules": None,
            "meeting341": None,
            "claimsBarDate": case.claims_bar_date,
            "claims": {"count": len(claims), "totalUsd": claims_total},
            "plan": None,
            "discharge": {"status": case.discharge.status, "objectionWindowEnd": case.discharge.objection_window_end},
            "deadlines": [{"kind": d["kind"], "dueAt": d["due_at"], "daysRemaining": d["days_remaining"],
                           "status": d["status"]} for d in deadlines],
        }
        if schedules:
            result["schedules"] = {
                "status": schedules.status, "deadline": schedules.deadline,
                "deadlineExtendedTo": schedules.deadline_extended_to,
                "assetsUsd": schedules.assets_total_usd, "liabilitiesUsd": schedules.liabilities_total_usd,
                "creditorsCount": schedules.creditors_count,
                "priorBankruptciesCount": schedules.prior_bankruptcies_count,
            }
        if meeting_obj:
            result["meeting341"] = {
                "firstSetDate": meeting_obj.first_set_date, "status": meeting_obj.status,
                "dischargeObjectionWindowEnd": (self._first_set(case_number)
                                                and _due_date(self._first_set(case_number), 60,
                                                              self._holidays()).isoformat()),
                "lastHeldDate": meeting_obj.last_held_date, "nextDate": meeting_obj.next_date,
                "continuances": meeting_obj.continuances,
            }
        if case.plan:
            result["plan"] = {
                "planId": case.plan.plan_id, "chapter": case.plan.chapter, "status": case.plan.status,
                "filedAt": case.plan.filed_at, "filingDeadline": case.plan.filing_deadline,
                "confirmationDate": case.plan.confirmation_date, "termMonths": case.plan.term_months,
                "cramdown": case.plan.cramdown, "modificationCount": case.plan.modification_count,
            }
        return result

    @tool
    def list_docket_entries(self, case_number: str, event_type: Optional[str] = None,
                            page: int = 1, page_size: int = 25) -> dict:
        """List public docket entries for a case, ordered by seq descending.

        Args:
            case_number: The case to list entries for.
            event_type: Filter by event type.
            page: Page number.
            page_size: Page size.

        Returns:
            Paginated docket entries.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "case_not_found", "status": 404,
                              "message": f"No case found with number '{case_number}'.", "requestId": "req"}}
        entries = [e for e in self.config.docket.values() if e.case_number == case_number]
        if event_type:
            entries = [e for e in entries if e.event_type == event_type]
        entries.sort(key=lambda e: e.seq, reverse=True)
        subset, total, offset = self._paginate(entries, page, page_size)
        return {"caseNumber": case_number,
                "meta": {"total": total, "page": page, "pageSize": page_size, "offset": offset},
                "entries": [{"entryId": e.entry_id, "seq": e.seq, "eventType": e.event_type,
                             "dateFiled": e.date_filed, "shortDescription": e.short_description,
                             "docketText": e.docket_text, "filedBy": e.filed_by, "restricted": e.restricted}
                            for e in subset]}

    @tool
    def list_creditors(self, case_number: str, page: int = 1, page_size: int = 25) -> dict:
        """List creditors in the creditors' matrix of a case.

        Args:
            case_number: The case to list creditors for.
            page: Page number.
            page_size: Page size.

        Returns:
            Paginated creditor list.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        creditors = [self.config.creditors[cid] for cid in case.matrix_creditor_ids
                     if cid in self.config.creditors]
        subset, total, offset = self._paginate(creditors, page, page_size)
        return {"caseNumber": case_number,
                "meta": {"total": total, "page": page, "pageSize": page_size},
                "creditors": [{"creditorId": c.creditor_id, "name": c.name, "address": c.address,
                               "type": c.type, "claimCount": c.claim_count, "status": c.status}
                              for c in subset]}

    @tool
    def list_claims(self, case_number: str, creditor_id: Optional[str] = None,
                    classification: Optional[str] = None, page: int = 1, page_size: int = 25) -> dict:
        """List the claims register for a case with the bar date and register total.

        Args:
            case_number: The case to list claims for.
            creditor_id: Filter by creditor.
            classification: Filter by claim classification.
            page: Page number.
            page_size: Page size.

        Returns:
            Paginated claims register.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        claims = self._claims_for(case_number)
        if creditor_id:
            claims = [c for c in claims if c.creditor_id == creditor_id]
        if classification:
            claims = [c for c in claims if c.claim_classification == classification]
        claims.sort(key=lambda c: c.filed_at)
        subset, total, offset = self._paginate(claims, page, page_size)
        reg_total = round(sum(c.amount_usd for c in claims), 2)
        return {"caseNumber": case_number,
                "meta": {"total": total, "page": page, "pageSize": page_size},
                "claimsBarDate": case.claims_bar_date, "registerTotalUsd": reg_total,
                "claims": [{"claimId": c.claim_id,
                            "creditorName": (self.config.creditors[c.creditor_id].name
                                             if c.creditor_id in self.config.creditors else c.creditor_id),
                            "filedAt": c.filed_at, "amountUsd": c.amount_usd,
                            "classification": c.claim_classification, "priorityClass": c.priority_class,
                            "barDateCompliant": c.bar_date_compliant, "status": c.status} for c in subset]}

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Retrieve full detail of a claim including any objections.

        Args:
            claim_id: The claim_id to retrieve.

        Returns:
            The claim detail with embedded objections.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": {"code": "claim_not_found", "status": 404,
                              "message": f"No claim found with ID '{claim_id}'.", "requestId": "req"}}
        obj = sorted([o for o in self.config.objections.values() if o.claim_id == claim_id],
                     key=lambda o: o.objection_id)
        return {"claimId": claim.claim_id, "caseNumber": claim.case_number,
                "creditorId": claim.creditor_id,
                "creditorName": (self.config.creditors[claim.creditor_id].name
                                 if claim.creditor_id in self.config.creditors else claim.creditor_id),
                "filedAt": claim.filed_at, "amountUsd": claim.amount_usd,
                "claimClassification": claim.claim_classification, "priorityClass": claim.priority_class,
                "basis": claim.basis, "referenceNo": claim.reference_no,
                "barDateCompliant": claim.bar_date_compliant, "status": claim.status,
                "objections": [{"objectionId": o.objection_id, "filedBy": o.filed_by, "filedAt": o.filed_at,
                                "ground": o.ground, "status": o.status, "ruledAt": o.ruled_at,
                                "notes": o.notes} for o in obj]}

    @tool
    def list_341_meetings(self, case_number: str) -> dict:
        """List the section 341 meetings for a case.

        Args:
            case_number: The case to list meetings for.

        Returns:
            List of meeting records.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "case_not_found", "status": 404,
                              "message": f"No case found with number '{case_number}'.", "requestId": "req"}}
        meetings = self._meetings_for(case_number)
        return {"caseNumber": case_number,
                "meetings": [{"meetingId": m.meeting_id, "firstSetDate": m.first_set_date,
                              "status": m.status, "lastHeldDate": m.last_held_date,
                              "nextDate": m.next_date, "continuances": m.continuances,
                              "trusteeNotes": m.trustee_notes} for m in meetings]}

    @tool
    def list_motions(self, case_number: str, status: Optional[str] = None,
                     motion_type: Optional[str] = None, page: int = 1, page_size: int = 25) -> dict:
        """List motions docketed in a case.

        Args:
            case_number: The case to list motions for.
            status: Filter by status ('pending' or 'ruled').
            motion_type: Filter by motion type.
            page: Page number.
            page_size: Page size.

        Returns:
            Paginated motion list.
        """
        if case_number not in self.config.cases:
            return {"error": {"code": "case_not_found", "status": 404,
                              "message": f"No case found with number '{case_number}'.", "requestId": "req"}}
        motions = [m for m in self.config.motions.values() if m.case_number == case_number]
        if status:
            motions = [m for m in motions if m.status == status]
        if motion_type:
            motions = [m for m in motions if m.motion_type == motion_type]
        motions.sort(key=lambda m: m.filed_at)
        subset, total, offset = self._paginate(motions, page, page_size)
        return {"caseNumber": case_number,
                "meta": {"total": total, "page": page, "pageSize": page_size},
                "motions": [{"motionId": m.motion_id, "motionType": m.motion_type, "status": m.status,
                             "disposition": m.disposition, "filedAt": m.filed_at, "filedBy": m.filed_by,
                             "hearingDate": m.hearing_date, "ruledAt": m.ruled_at,
                             "reliefRequested": m.relief_requested} for m in subset]}

    @tool
    def list_deadlines(self, case_number: Optional[str] = None, kind: Optional[str] = None,
                       show_overdue: bool = True) -> dict:
        """List derived deadlines across cases or for one case.

        Args:
            case_number: Filter to a single case. Null for all.
            kind: Filter by deadline kind.
            show_overdue: Include overdue deadlines.

        Returns:
            Derived deadline list.
        """
        if case_number is not None and case_number not in self.config.cases:
            return {"error": {"code": "case_not_found", "status": 404,
                              "message": f"No case found with number '{case_number}'.", "requestId": "req"}}
        deadlines = self._derive_deadlines(case_number, kind)
        if not show_overdue:
            deadlines = [d for d in deadlines if d["status"] != "overdue"]
        # deterministic ids
        for i, d in enumerate(deadlines):
            d["deadline_id"] = f"dl-{i+1}"
        return {"asOf": (self._today() or date(2024, 1, 1)).isoformat(), "total": len(deadlines),
                "deadlines": deadlines}

    @tool
    def check_compliance(self, case_number: str) -> dict:
        """Check statutory compliance of a case.

        Args:
            case_number: The case to check.

        Returns:
            Compliance summary with violations and satisfied items.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        today = self._today()
        deadlines = self._derive_deadlines(case_number)
        hols = self._holidays()
        violations = []
        satisfied = ["Petition filed", f"Chapter {case.chapter} case", "§362 automatic stay in effect"
                     if case.stay_status == "in_effect" else "§362 stay lifted"]
        # schedules
        if case.schedules_status != "filed":
            due = _iso_to_date(case.schedules_deadline) or _due_date(_iso_to_date(case.petition_date), 14, hols)
            if today > due:
                violations.append({"code": "schedules_overdue", "rule": "FRBP 1007(c)",
                                   "detail": f"Schedules due {due.isoformat()} are overdue by {(today-due).days} days."})
            else:
                satisfied.append("Schedules deadline pending within window")
        else:
            satisfied.append("Schedules filed (FRBP 1007(c))")
        # claims bar
        bar = _iso_to_date(case.claims_bar_date)
        if bar:
            satisfied.append(f"Claims bar date {bar.isoformat()}"
                             if today <= bar else "Claims bar date passed")
        # 341 meeting
        fs = self._first_set(case_number)
        if fs:
            window_end = _due_date(fs, 60, hols)
            meeting = self._meetings_for(case_number)[0]
            if meeting.status in ("held", "completed"):
                satisfied.append("§341 meeting held")
            else:
                satisfied.append("§341 meeting scheduled/continued")
            # discharge timing
            if case.discharge.status not in ("entered",) and case.status not in ("discharged",):
                if today <= window_end:
                    satisfied.append("Discharge objection window open")
                else:
                    blockers = self._discharge_blockers(case_number)
                    if blockers:
                        violations.append({"code": "discharge_blocked",
                                           "rule": "FRBP 4004(a)/4007(c)",
                                           "detail": "A granted or pending discharge objection blocks discharge."})
                    elif case.chapter == 7 and not self._trustee_report_filed(case_number):
                        violations.append({"code": "trustee_report_missing", "rule": "FRBP 4004(c)/5009",
                                           "detail": "Chapter 7 trustee report has not been filed before discharge."})
                    else:
                        satisfied.append("Discharge objection window passed")
        satisfied = [x for x in satisfied if x]
        compliant = len(violations) == 0
        return {"caseNumber": case_number, "compliant": compliant,
                "violations": violations, "satisfied": satisfied}

    # ---------------- Core lifecycle tools ----------------
    @tool
    def open_case(self, debtor_name: str, chapter: int, is_individual: bool,
                  ssn_ein_last_four: Optional[str] = None, address: Optional[str] = None,
                  attorney: Optional[str] = None, co_debtor_name: Optional[str] = None,
                  judge_id: Optional[str] = None, trustee_id: Optional[str] = None,
                  creditors: Optional[list] = None) -> dict:
        """File a voluntary petition to open a new bankruptcy case.

        Args:
            debtor_name: Full legal name of the principal debtor.
            chapter: Chapter under which to file (7, 11, 12, or 13).
            is_individual: True if the debtor is an individual.
            ssn_ein_last_four: Last four digits of SSN or EIN.
            address: Debtor's address.
            attorney: Debtor's attorney name.
            co_debtor_name: Name of co-debtor for a joint petition.
            judge_id: ID of the judge to assign; null to auto-select.
            trustee_id: ID of the trustee to assign; null to auto-select.
            creditors: List of creditors for the matrix, each {name, address, type}.

        Returns:
            The new case summary.
        """
        if not debtor_name:
            return {"error": {"code": "invalid_request", "status": 400,
                              "message": "debtor_name is required.", "requestId": "req"}}
        if chapter not in (7, 11, 12, 13):
            return {"error": {"code": "unsupported_chapter", "status": 400,
                              "message": f"Chapter {chapter} is not supported for new filings in this court.",
                              "requestId": "req"}}
        profile = self.config.court_profile
        if judge_id:
            judge = self._judge(judge_id)
            if judge is None:
                return {"error": {"code": "invalid_judge", "status": 400,
                                  "message": f"Unknown judge '{judge_id}'.", "requestId": "req"}}
        else:
            judge = profile.judges[0]
            judge_id = judge["judgeId"]
        # validate all creditors before any writes
        creditor_specs = list(creditors or [])
        for idx, cr in enumerate(creditor_specs):
            if cr is None or not isinstance(cr, dict):
                return {"error": {"code": "invalid_creditor", "status": 400,
                                  "message": f"creditors[{idx}] must be an object with name, address, and type.",
                                  "requestId": "req"}}
            for key in ("name", "address", "type"):
                v = cr.get(key)
                if v is not None and not isinstance(v, str):
                    return {"error": {"code": "invalid_creditor", "status": 400,
                                      "message": f"creditors[{idx}].{key} must be a string.",
                                      "requestId": "req"}}
        # trustee selection
        trustee = None
        if chapter != 11:
            if trustee_id:
                t = self._trustee(trustee_id)
                if t is None or t.get("chapter") != chapter:
                    return {"error": {"code": "invalid_trustee", "status": 400,
                                      "message": f"Trustee '{trustee_id}' is not valid for chapter {chapter}.",
                                      "requestId": "req"}}
                trustee = t
            else:
                for t in profile.trustees:
                    if t.get("chapter") == chapter:
                        trustee = t
                        break
                if trustee is None:
                    trustee_id = None
                else:
                    trustee_id = trustee["trusteeId"]
        today = self._today()
        yymm = f"{today.year % 100:02d}"
        seq = self._issue("case_seq")
        case_number = f"{profile.division}:{yymm}-bk-{seq}"

        db_id = "db-" + str(self._issue("debtor_seq"))
        self.config.debtors[db_id] = Debtor(debtor_id=db_id, name=debtor_name, is_individual=is_individual,
                                            ssn_ein_last_four=ssn_ein_last_four or "XXXX",
                                            address=address or "", attorney=attorney or "", is_co_debtor=False)
        co_id = None
        if co_debtor_name:
            co_id = "db-" + str(self._issue("debtor_seq"))
            self.config.debtors[co_id] = Debtor(debtor_id=co_id, name=co_debtor_name, is_individual=True,
                                                ssn_ein_last_four=ssn_ein_last_four or "XXXX",
                                                address=address or "", attorney=attorney or "", is_co_debtor=True)

        matrix = []
        for cr in creditor_specs:
            cid = "cr-" + str(self._issue("creditor_seq"))
            self.config.creditors[cid] = Creditor(creditor_id=cid, name=cr.get("name", "Unknown Creditor"),
                                                  address=cr.get("address", ""), type=cr.get("type", "unsecured"))
            matrix.append(cid)

        # deadlines
        hols = self._holidays()
        sched_due = _due_date(today, 14, hols).isoformat()
        if chapter in (7, 12, 13):
            bar = _due_date(today, 70, hols).isoformat()
        else:  # ch11 court-set default
            bar = _due_date(today, 90, hols).isoformat()

        case = BankruptcyCase(
            case_number=case_number, chapter=chapter, petition_date=today.isoformat(), debtor_id=db_id,
            co_debtor_id=co_id, judge_id=judge_id, trustee_id=trustee_id, status="active",
            stay_status="in_effect", matrix_creditor_ids=matrix, schedules_status="pending",
            schedules_deadline=sched_due, claims_bar_date=bar, chapter_anchor_date=today.isoformat(),
            discharge=CaseDischarge(status="not_entered"), created_at=self._now(), updated_at=self._now())
        self.config.cases[case_number] = case
        self._post(case_number, "voluntary_petition", f"Voluntary Petition (Chapter {chapter})",
                   "Petition filed; §362 stay in effect", filed_by="Debtor")
        return {
            "caseNumber": case_number, "chapter": chapter, "caseType": "bk",
            "petitionDate": today.isoformat(), "status": "active", "stayStatus": "in_effect",
            "judge": {"judgeId": judge_id, "name": judge["name"]} if judge else {"judgeId": judge_id, "name": ""},
            "trustee": {"trusteeId": trustee_id, "name": trustee["name"], "chapter": trustee.get("chapter")}
                       if trustee else None,
            "schedulesDeadline": sched_due, "claimsBarDate": bar, "createdAt": self._now(),
        }

    @tool
    def file_schedules(self, case_number: str, assets_total_usd: float, liabilities_total_usd: float,
                       creditors_count: int, prior_bankruptcies_count: int = 0) -> dict:
        """File the debtor's schedules and statement of financial affairs.

        Args:
            case_number: The case to file schedules for.
            assets_total_usd: Total assets declared in USD.
            liabilities_total_usd: Total liabilities declared in USD.
            creditors_count: Number of creditors listed in the schedules.
            prior_bankruptcies_count: Number of prior bankruptcies declared.

        Returns:
            The filed schedules record.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        if case.schedules_status == "filed":
            return {"error": {"code": "schedules_already_filed", "status": 400,
                              "message": "Schedules have already been filed for this case.", "requestId": "req"}}
        if assets_total_usd < 0 or liabilities_total_usd < 0 or creditors_count < 0 or prior_bankruptcies_count < 0:
            return {"error": {"code": "invalid_request", "status": 400,
                              "message": "Amounts and counts must be non-negative.", "requestId": "req"}}
        sid = "sch-" + str(self._issue("schedule_seq"))
        deadline = case.schedules_deadline or _due_date(_iso_to_date(case.petition_date), 14, self._holidays()).isoformat()
        rec = SchedulesRecord(schedules_id=sid, case_number=case_number, filed_at=self._now(), deadline=deadline,
                              status="filed", assets_total_usd=assets_total_usd,
                              liabilities_total_usd=liabilities_total_usd, creditors_count=creditors_count,
                              prior_bankruptcies_count=prior_bankruptcies_count)
        self.config.schedules[sid] = rec
        case.schedules_status = "filed"
        self._touch(case)
        self._post(case_number, "schedules_filed", "Schedules and Statement of Financial Affairs filed",
                   f"Assets ${assets_total_usd:,.2f}; Liabilities ${liabilities_total_usd:,.2f}",
                   filed_by="Debtor")
        return {"schedulesId": sid, "caseNumber": case_number, "filedAt": self._now(), "deadline": deadline,
                "status": "filed", "assetsTotalUsd": assets_total_usd, "liabilitiesTotalUsd": liabilities_total_usd,
                "creditorsCount": creditors_count}

    @tool
    def schedule_341_meeting(self, case_number: str, meeting_date: str) -> dict:
        """Schedule or reschedule the section 341(a) meeting of creditors.

        Args:
            case_number: The case to schedule the meeting for.
            meeting_date: The meeting date (ISO YYYY-MM-DD).

        Returns:
            The meeting record.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        today = self._today()
        try:
            mdate = _iso_to_date(meeting_date)
        except Exception:
            return {"error": {"code": "invalid_date", "status": 400,
                              "message": f"Invalid meeting date '{meeting_date}'.", "requestId": "req"}}
        if mdate is None:
            return {"error": {"code": "invalid_date", "status": 400,
                              "message": f"Invalid meeting date '{meeting_date}'.", "requestId": "req"}}
        pet = _iso_to_date(case.petition_date)
        existing = self._meetings_for(case_number)
        if not existing:
            if case.chapter in (7, 11):
                lo, hi = 20, 40
            else:
                lo, hi = 20, 50
            delta = (mdate - pet).days
            if delta < lo or delta > hi:
                return {"error": {"code": "meeting_outside_window", "status": 400,
                                  "message": f"Meeting date must be within {lo}-{hi} days of the petition date (FRBP 2003).",
                                  "requestId": "req"}}
            if (mdate - today).days < 5:
                return {"error": {"code": "insufficient_notice", "status": 400,
                                  "message": "At least 5 days' notice is required for the §341 meeting.",
                                  "requestId": "req"}}
            mid = "m341-" + str(self._issue("meeting_seq"))
            m = MeetingOfCreditors(meeting_id=mid, case_number=case_number, first_set_date=meeting_date,
                                   status="scheduled")
            self.config.meetings[mid] = m
            window_end = _due_date(mdate, 60, self._holidays()).isoformat()
            case.discharge.objection_window_end = window_end
        else:
            m = existing[0]
            if mdate <= today:
                return {"error": {"code": "invalid_date", "status": 400,
                                  "message": "A rescheduled meeting date must be in the future.", "requestId": "req"}}
            m.next_date = meeting_date
            m.continuances += 1
            m.status = "continued"
            window_end = _due_date(_iso_to_date(m.first_set_date), 60, self._holidays()).isoformat()
            mid = m.meeting_id
        self._touch(case)
        self._post(case_number, "meeting_of_creditors_341", "§341 Meeting of Creditors scheduled",
                   f"First set {meeting_date}", filed_by="Court")
        return {"meetingId": mid, "caseNumber": case_number, "firstSetDate": m.first_set_date
                if existing else meeting_date, "status": m.status,
                "dischargeObjectionWindowEnd": window_end, "nextDate": m.next_date,
                "continuances": m.continuances}

    @tool
    def record_341_meeting_held(self, meeting_id: str, held: bool, next_date: Optional[str] = None,
                                trustee_notes: Optional[str] = None) -> dict:
        """Record that the section 341 meeting was held or continued.

        Args:
            meeting_id: ID of the meeting record to update.
            held: True if held and concluded; false if continued to a future date.
            next_date: Date of the next continuation, required if held is false.
            trustee_notes: Notes from the trustee.

        Returns:
            The updated meeting record.
        """
        m = self.config.meetings.get(meeting_id)
        if m is None:
            return {"error": {"code": "meeting_not_found", "status": 404,
                              "message": f"No meeting found with ID '{meeting_id}'.", "requestId": "req"}}
        today = self._today()
        if not held:
            if not next_date:
                return {"error": {"code": "next_date_required", "status": 400,
                                  "message": "A next_date is required when the meeting is continued.",
                                  "requestId": "req"}}
            try:
                nd = _iso_to_date(next_date)
            except Exception:
                nd = None
            if nd is None or nd <= today:
                return {"error": {"code": "invalid_date", "status": 400,
                                  "message": "next_date must be a valid future date.", "requestId": "req"}}
            m.status = "continued"
            m.next_date = next_date
            m.continuances += 1
            m.last_held_date = today.isoformat()
        else:
            m.last_held_date = today.isoformat()
            m.next_date = None
            m.status = "completed" if m.continuances > 0 else "held"
        m.trustee_notes = trustee_notes or m.trustee_notes
        window_end = _due_date(_iso_to_date(m.first_set_date), 60, self._holidays()).isoformat()
        self._touch(self.config.cases.get(m.case_number))
        self._post(m.case_number, "meeting_of_creditors_341", "§341 Meeting of Creditors",
                   f"Meeting {m.status} (first set {m.first_set_date})", filed_by="Trustee")
        return {"meetingId": m.meeting_id, "firstSetDate": m.first_set_date, "status": m.status,
                "continuances": m.continuances, "nextDate": m.next_date, "lastHeldDate": m.last_held_date,
                "dischargeObjectionWindowEnd": window_end, "trusteeNotes": m.trustee_notes}

    @tool
    def file_proof_of_claim(self, case_number: str, creditor_id: str, amount_usd: float,
                            claim_classification: str, priority_class: Optional[int] = None,
                            basis: str = "other", reference_no: Optional[str] = None) -> dict:
        """File a creditor's proof of claim into the claims register.

        Args:
            case_number: The case to file the claim in.
            creditor_id: The creditor filing the claim.
            amount_usd: Amount of the claim in USD.
            claim_classification: One of secured, priority_unsecured, unsecured_nonpriority, equity_security, other.
            priority_class: Section 507 priority class (1-10), required if priority_unsecured.
            basis: Basis of claim.
            reference_no: External reference number.

        Returns:
            The filed claim.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        if not self._is_active_for_filings(case):
            return {"error": {"code": "case_not_active", "status": 400,
                              "message": f"Claims cannot be filed in a {case.status} case.", "requestId": "req"}}
        if creditor_id not in case.matrix_creditor_ids:
            return {"error": {"code": "creditor_not_in_matrix", "status": 400,
                              "message": f"Creditor '{creditor_id}' is not in the creditors' matrix.", "requestId": "req"}}
        if amount_usd < 0:
            return {"error": {"code": "invalid_amount", "status": 400,
                              "message": "Claim amount must be non-negative.", "requestId": "req"}}
        if claim_classification not in _CLAIM_CLASSIFICATIONS:
            return {"error": {"code": "invalid_classification", "status": 400,
                              "message": f"Unknown claim classification '{claim_classification}'.", "requestId": "req"}}
        if basis not in _CLAIM_BASES:
            return {"error": {"code": "invalid_basis", "status": 400,
                              "message": f"Unknown claim basis '{basis}'.", "requestId": "req"}}
        if claim_classification == "priority_unsecured":
            if priority_class is None or not (1 <= priority_class <= 10):
                return {"error": {"code": "priority_class_required", "status": 400,
                                  "message": "A §507 priority_class (1-10) is required for priority_unsecured claims.",
                                  "requestId": "req"}}
        else:
            if priority_class is not None:
                return {"error": {"code": "priority_class_invalid", "status": 400,
                                  "message": "priority_class may only be set for priority_unsecured claims.",
                                  "requestId": "req"}}
        today = self._today()
        bar = _iso_to_date(case.claims_bar_date)
        if bar is not None and today > bar:
            return {"error": {"code": "bar_date_passed", "status": 400,
                              "message": f"Proof of claim filed after the claims bar date ({bar.isoformat()}) for this chapter {case.chapter} case.",
                              "requestId": "req"}}
        cid = "clm-" + str(self._issue("claim_seq"))
        compliant = bar is None or today <= bar
        claim = ProofOfClaim(claim_id=cid, case_number=case_number, creditor_id=creditor_id,
                             filed_at=self._now(), amount_usd=amount_usd,
                             claim_classification=claim_classification, priority_class=priority_class,
                             basis=basis, reference_no=reference_no, bar_date_compliant=compliant,
                             status="filed", created_at=self._now())
        self.config.claims[cid] = claim
        cr = self.config.creditors.get(creditor_id)
        if cr:
            cr.claim_count += 1
        self._touch(case)
        cred_name = cr.name if cr else creditor_id
        self._post(case_number, "proof_of_claim", "Proof of Claim filed",
                   f"Creditor {cred_name}; {claim_classification}; ${amount_usd:,.2f}", filed_by=cred_name)
        return {"claimId": cid, "caseNumber": case_number, "creditorId": creditor_id,
                "creditorName": cred_name, "filedAt": self._now(), "amountUsd": amount_usd,
                "claimClassification": claim_classification, "priorityClass": priority_class, "basis": basis,
                "referenceNo": reference_no, "barDateCompliant": compliant, "status": "filed",
                "createdAt": self._now()}

    @tool
    def file_claim_objection(self, claim_id: str, filed_by: str, ground: str, notes: Optional[str] = None) -> dict:
        """File an objection to a proof of claim.

        Args:
            claim_id: The claim to object to.
            filed_by: Party filing the objection.
            ground: Ground for objection.
            notes: Notes explaining the objection.

        Returns:
            The created objection.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": {"code": "claim_not_found", "status": 404,
                              "message": f"No claim found with ID '{claim_id}'.", "requestId": "req"}}
        if ground not in _OBJECTION_GROUNDS:
            return {"error": {"code": "invalid_ground", "status": 400,
                              "message": f"Unknown objection ground '{ground}'.", "requestId": "req"}}
        oid = "obj-" + str(self._issue("objection_seq"))
        obj = ClaimObjection(objection_id=oid, claim_id=claim_id, filed_by=filed_by, filed_at=self._now(),
                             ground=ground, notes=notes)
        self.config.objections[oid] = obj
        claim.status = "objected"
        self._post(claim.case_number, "claim_objection", "Objection to Proof of Claim",
                   f"Objection filed by {filed_by} on claim {claim_id} ({ground})", filed_by=filed_by)
        return {"objectionId": oid, "claimId": claim_id, "filedBy": filed_by, "filedAt": self._now(),
                "ground": ground, "status": "pending", "notes": notes}

    @tool
    def rule_on_claim_objection(self, objection_id: str, disposition: str) -> dict:
        """Rule on a pending claim objection.

        Args:
            objection_id: The objection to rule on.
            disposition: Either 'sustained' or 'overruled'.

        Returns:
            The ruling result.
        """
        obj = self.config.objections.get(objection_id)
        if obj is None:
            return {"error": {"code": "objection_not_found", "status": 404,
                              "message": f"No objection found with ID '{objection_id}'.", "requestId": "req"}}
        if obj.status != "pending":
            return {"error": {"code": "already_ruled", "status": 400,
                              "message": "This objection has already been ruled upon.", "requestId": "req"}}
        if disposition not in ("sustained", "overruled"):
            return {"error": {"code": "invalid_disposition", "status": 400,
                              "message": "disposition must be 'sustained' or 'overruled'.", "requestId": "req"}}
        obj.status = disposition
        obj.ruled_at = self._now()
        claim = self.config.claims.get(obj.claim_id)
        if claim:
            claim.status = "disallowed" if disposition == "sustained" else "allowed"
        self._post(claim.case_number if claim else obj.claim_id, "claim_objection",
                   "Order on Objection to Claim", f"Objection {disposition} on claim {obj.claim_id}",
                   filed_by="Court")
        return {"objectionId": objection_id, "status": disposition, "ruledAt": self._now(),
                "claimStatus": claim.status if claim else None}

    @tool
    def file_stay_relief_motion(self, case_number: str, filed_by: str, relief_requested: str) -> dict:
        """Docket a motion for relief from the automatic stay under section 362.

        Args:
            case_number: The case to file the motion in.
            filed_by: Party seeking relief.
            relief_requested: Description of the relief requested.

        Returns:
            The created motion.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        if case.stay_status != "in_effect":
            return {"error": {"code": "stay_not_in_effect", "status": 400,
                              "message": "Relief from stay cannot be sought when the stay is not in effect.",
                              "requestId": "req"}}
        mid = "m-" + str(self._issue("motion_seq"))
        today = self._today()
        hearing = _due_date(today, 30, self._holidays()).isoformat()
        m = Motion(motion_id=mid, case_number=case_number, motion_type="relief_from_stay",
                   filed_by=filed_by, filed_at=self._now(), relief_requested=relief_requested,
                   status="pending", hearing_date=hearing)
        self.config.motions[mid] = m
        self._touch(case)
        self._post(case_number, "relief_from_stay", "Motion for Relief from Automatic Stay",
                   f"Filed by {filed_by}: {relief_requested}", filed_by=filed_by)
        return {"motionId": mid, "caseNumber": case_number, "motionType": "relief_from_stay",
                "filedBy": filed_by, "filedAt": self._now(), "status": "pending",
                "hearingDate": hearing, "hearingDeadline": hearing}

    @tool
    def rule_on_motion(self, motion_id: str, disposition: str) -> dict:
        """Rule on a pending motion and apply any substantive effect.

        Args:
            motion_id: The motion to rule on.
            disposition: One of granted, denied, withdrawn, moot, partially_granted.

        Returns:
            The ruling result with any applied state changes.
        """
        m = self.config.motions.get(motion_id)
        if m is None:
            return {"error": {"code": "motion_not_found", "status": 404,
                              "message": f"No motion found with ID '{motion_id}'.", "requestId": "req"}}
        if m.status != "pending":
            return {"error": {"code": "motion_not_pending", "status": 400,
                              "message": "Motion is not in a pending state.", "requestId": "req"}}
        if disposition not in _DISPOSITIONS:
            return {"error": {"code": "invalid_disposition", "status": 400,
                              "message": f"Unknown disposition '{disposition}'.", "requestId": "req"}}
        m.status = "ruled"
        m.disposition = disposition
        m.ruled_at = self._now()
        case = self.config.cases.get(m.case_number)
        granted = disposition == "granted" or disposition == "partially_granted"
        effect_note = ""
        if case and granted:
            if m.motion_type == "relief_from_stay":
                case.stay_status = "lifted"
                effect_note = "; stay lifted"
            elif m.motion_type == "object_discharge" or m.motion_type == "object_dischargeability":
                case.discharge.status = "blocked"
                effect_note = "; discharge blocked"
            elif m.motion_type == "dismiss":
                case.status = "pending_dismissal"
                effect_note = "; case marked for dismissal"
            elif m.motion_type == "extend_time":
                if case.schedules_status != "filed" and case.schedules_deadline:
                    new_due = _due_date(_iso_to_date(case.schedules_deadline), m.extension_days,
                                        self._holidays()).isoformat()
                    case.schedules_deadline = new_due
                    for s in self.config.schedules.values():
                        if s.case_number == m.case_number:
                            s.deadline_extended_to = new_due
                            s.status = "extended"
                    effect_note = f"; schedules deadline extended to {new_due}"
            elif m.motion_type == "convert":
                target = m.to_chapter
                if target and target != case.chapter and target in (7, 11, 12, 13):
                    self._apply_conversion(case, target)
                    effect_note = f"; case converted to chapter {target}"
        if case:
            self._touch(case)
            self._post(m.case_number, "motion_to_convert" if m.motion_type == "convert" else
                       ("relief_from_stay" if m.motion_type == "relief_from_stay" else
                        ("claim_objection" if m.motion_type in ("object_discharge", "object_dischargeability") else
                         "voluntary_petition")),
                       f"Ruling on {m.motion_type.replace('_', ' ').title()}",
                       f"Motion {motion_id} ruled {disposition}{effect_note}", filed_by="Court")
        return {"motionId": motion_id, "motionType": m.motion_type, "disposition": disposition,
                "ruledAt": self._now(), "stayStatus": case.stay_status if case else None,
                "caseStatus": case.status if case else None}

    @tool
    def file_reorganization_plan(self, case_number: str, plan_type: str = "proposed",
                                 term_months: Optional[int] = None, cramdown: bool = False) -> dict:
        """File a proposed reorganization plan in a chapter 11, 12, or 13 case.

        Args:
            case_number: The case to file the plan in.
            plan_type: Either 'proposed' or 'modified'.
            term_months: Plan term in months (ch13 only: 36 or 60).
            cramdown: Whether the plan is intended as a cramdown.

        Returns:
            The created plan.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        if case.chapter not in (11, 12, 13):
            return {"error": {"code": "wrong_chapter", "status": 400,
                              "message": f"Reorganization plans are not used in chapter {case.chapter} cases.",
                              "requestId": "req"}}
        if plan_type not in ("proposed", "modified"):
            return {"error": {"code": "invalid_plan_type", "status": 400,
                              "message": "plan_type must be 'proposed' or 'modified'.", "requestId": "req"}}
        today = self._today()
        anchor = _iso_to_date(case.chapter_anchor_date) or _iso_to_date(case.petition_date)
        if case.chapter == 13:
            if term_months not in (36, 60):
                return {"error": {"code": "invalid_term", "status": 400,
                                  "message": "A chapter 13 plan term must be 36 or 60 months.", "requestId": "req"}}
            plan_due = _due_date(anchor, 14, self._holidays())
            if today > plan_due:
                return {"error": {"code": "plan_past_deadline", "status": 400,
                                  "message": "Chapter 13 plan filed after the 14-day FRBP 3015(b) deadline.",
                                  "requestId": "req"}}
        elif case.chapter == 11:
            plan_due = _due_date(anchor, 120, self._holidays())
            if today > plan_due:
                return {"error": {"code": "plan_past_deadline", "status": 400,
                                  "message": "Chapter 11 plan filed after the exclusivity period (11 U.S.C. 1121).",
                                  "requestId": "req"}}
        else:  # ch12
            plan_due = _due_date(anchor, 14, self._holidays())
            if today > plan_due:
                return {"error": {"code": "plan_past_deadline", "status": 400,
                                  "message": "Chapter 12 plan filed after the statutory deadline.", "requestId": "req"}}
        pid = "p-" + str(self._issue("plan_seq"))
        mod_count = 0
        if case.plan is not None:
            mod_count = case.plan.modification_count + 1
        plan = ReorganizationPlan(plan_id=pid, case_number=case_number, chapter=case.chapter,
                                  filed_at=self._now(), filing_deadline=plan_due.isoformat(),
                                  plan_type=plan_type, term_months=term_months, cramdown=cramdown,
                                  modification_count=mod_count)
        self.config.plans[pid] = plan
        case.plan = CasePlan(plan_id=pid, chapter=case.chapter, status="filed", filed_at=self._now(),
                             filing_deadline=plan_due.isoformat(), term_months=term_months, cramdown=cramdown,
                             modification_count=mod_count)
        self._touch(case)
        self._post(case_number, "plan_filed", f"Chapter {case.chapter} Plan filed",
                   f"Plan {pid} filed ({plan_type}); deadline {plan_due.isoformat()}", filed_by="Debtor")
        return {"planId": pid, "caseNumber": case_number, "chapter": case.chapter, "filedAt": self._now(),
                "filingDeadline": plan_due.isoformat(), "status": "filed", "termMonths": term_months}

    @tool
    def confirm_reorganization_plan(self, plan_id: str, confirmation_date: Optional[str] = None) -> dict:
        """Confirm a filed reorganization plan.

        Args:
            plan_id: The plan to confirm.
            confirmation_date: The date of the confirmation order.

        Returns:
            The confirmation result.
        """
        plan = self.config.plans.get(plan_id)
        if plan is None:
            return {"error": {"code": "plan_not_found", "status": 404,
                              "message": f"No plan found with ID '{plan_id}'.", "requestId": "req"}}
        if plan.status != "filed":
            return {"error": {"code": "plan_not_filed", "status": 400,
                              "message": "Only a filed plan can be confirmed.", "requestId": "req"}}
        case = self.config.cases.get(plan.case_number)
        if case is None:
            return {"error": {"code": "case_not_found", "status": 404,
                              "message": f"No case found with number '{plan.case_number}'.", "requestId": "req"}}
        today = self._today()
        try:
            cdate = _iso_to_date(confirmation_date) if confirmation_date else today
        except Exception:
            return {"error": {"code": "invalid_date", "status": 400,
                              "message": f"Invalid confirmation date '{confirmation_date}'.", "requestId": "req"}}
        if cdate is None:
            return {"error": {"code": "invalid_date", "status": 400,
                              "message": f"Invalid confirmation date '{confirmation_date}'.", "requestId": "req"}}
        if plan.chapter == 13:
            fs = self._first_set(plan.case_number)
            if fs is None:
                return {"error": {"code": "confirmation_not_eligible", "status": 400,
                                  "message": "The §341 meeting must be scheduled before confirming a ch13 plan.",
                                  "requestId": "req"}}
            meeting = self._meetings_for(plan.case_number)[0]
            if meeting.status not in ("held", "completed"):
                return {"error": {"code": "meeting_not_held", "status": 400,
                                  "message": "The §341 meeting must be held before confirming a ch13 plan.",
                                  "requestId": "req"}}
            confirm_due = _due_date(fs, 45, self._holidays())
            if cdate > confirm_due:
                return {"error": {"code": "confirmation_not_eligible", "status": 400,
                                  "message": "Ch13 plan cannot be confirmed more than 45 days after the first §341 set date.",
                                  "requestId": "req"}}
        elif plan.chapter == 11:
            filed = _iso_to_date(plan.filed_at)
            if filed and (cdate - filed).days < 30:
                return {"error": {"code": "confirmation_not_eligible", "status": 400,
                                  "message": "Ch11 confirmation requires disclosure and voting (plan at least 30 days old).",
                                  "requestId": "req"}}
        plan.status = "confirmed"
        plan.confirmation_date = cdate.isoformat()
        if case.plan:
            case.plan.status = "confirmed"
            case.plan.confirmation_date = cdate.isoformat()
        self._touch(case)
        self._post(plan.case_number, "confirmation_order", "Order Confirming Plan",
                   f"Plan {plan_id} confirmed on {cdate.isoformat()}", filed_by="Court")
        return {"planId": plan_id, "status": "confirmed", "confirmationDate": cdate.isoformat()}

    @tool
    def file_discharge_objection(self, case_number: str, objection_type: str, filed_by: str,
                                 grounds: Optional[str] = None) -> dict:
        """File an objection to discharge or dischargeability within the 60-day window.

        Args:
            case_number: The case to object to discharge in.
            objection_type: Either 'object_discharge' or 'object_dischargeability'.
            filed_by: Party filing the objection.
            grounds: Description of grounds for the objection.

        Returns:
            The created motion.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        if objection_type not in ("object_discharge", "object_dischargeability"):
            return {"error": {"code": "invalid_objection_type", "status": 400,
                              "message": "objection_type must be 'object_discharge' or 'object_dischargeability'.",
                              "requestId": "req"}}
        fs = self._first_set(case_number)
        if fs is None:
            return {"error": {"code": "no_meeting", "status": 400,
                              "message": "The discharge objection window is anchored to the first §341 set date.",
                              "requestId": "req"}}
        window_end = _due_date(fs, 60, self._holidays())
        today = self._today()
        if today > window_end:
            return {"error": {"code": "objection_outside_window", "status": 400,
                              "message": "Discharge objection filed outside the 60-day window (FRBP 4004(a)).",
                              "requestId": "req"}}
        mid = "m-" + str(self._issue("motion_seq"))
        m = Motion(motion_id=mid, case_number=case_number, motion_type=objection_type, filed_by=filed_by,
                   filed_at=self._now(), relief_requested=grounds or "", status="pending")
        self.config.motions[mid] = m
        self._touch(case)
        self._post(case_number, "claim_objection", "Objection to Discharge/Dischargeability",
                   f"Objection by {filed_by} within 60-day window (ends {window_end.isoformat()})",
                   filed_by=filed_by)
        return {"motionId": mid, "motionType": objection_type, "filedAt": self._now(), "status": "pending",
                "objectionWindowEnd": window_end.isoformat()}

    @tool
    def enter_discharge(self, case_number: str, entry_date: Optional[str] = None) -> dict:
        """Enter a discharge order after the objection window passes.

        Args:
            case_number: The case to enter discharge for.
            entry_date: Date of the discharge order.

        Returns:
            The discharge order.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        if case.discharge.status == "entered" or case.status == "discharged":
            return {"error": {"code": "already_discharged", "status": 400,
                              "message": "Discharge has already been entered for this case.", "requestId": "req"}}
        if case.discharge.status == "blocked":
            return {"error": {"code": "discharge_blocked", "status": 400,
                              "message": "A granted discharge objection blocks discharge.", "requestId": "req"}}
        today = self._today()
        try:
            edate = _iso_to_date(entry_date) if entry_date else today
        except Exception:
            return {"error": {"code": "invalid_date", "status": 400,
                              "message": f"Invalid entry date '{entry_date}'.", "requestId": "req"}}
        if edate is None:
            return {"error": {"code": "invalid_date", "status": 400,
                              "message": f"Invalid entry date '{entry_date}'.", "requestId": "req"}}
        fs = self._first_set(case_number)
        if fs is None:
            return {"error": {"code": "no_meeting", "status": 400,
                              "message": "Discharge requires a scheduled §341 meeting.", "requestId": "req"}}
        window_end = _due_date(fs, 60, self._holidays())
        if edate <= window_end:
            return {"error": {"code": "objection_window_open", "status": 400,
                              "message": "Cannot enter discharge while the 60-day objection window is open or a pending objection blocks it.",
                              "requestId": "req"}}
        blockers = self._discharge_blockers(case_number)
        if blockers:
            return {"error": {"code": "discharge_blocked", "status": 400,
                              "message": "A granted or pending discharge objection blocks discharge.", "requestId": "req"}}
        if case.chapter == 7 and not self._trustee_report_filed(case_number):
            return {"error": {"code": "trustee_report_missing", "status": 400,
                              "message": "A chapter 7 trustee report (FRBP 5009) must be filed before discharge.",
                              "requestId": "req"}}
        did = "d-" + str(self._issue("discharge_seq"))
        order = DischargeOrder(discharge_id=did, case_number=case_number, chapter=case.chapter,
                               entry_date=edate.isoformat(), objection_window_end=window_end.isoformat(),
                               status="entered")
        self.config.discharges[did] = order
        case.discharge = CaseDischarge(status="entered", objection_window_end=window_end.isoformat(),
                                       discharge_id=did, entry_date=edate.isoformat())
        case.status = "discharged"
        self._touch(case)
        self._post(case_number, "discharge_of_debtor", "Discharge of Debtor",
                   f"Discharge entered {edate.isoformat()} (chapter {case.chapter})", filed_by="Court")
        return {"dischargeId": did, "caseNumber": case_number, "chapter": case.chapter,
                "entryDate": edate.isoformat(), "status": "entered", "caseStatus": case.status,
                "objectionWindowEnd": window_end.isoformat()}

    @tool
    def record_trustee_report(self, case_number: str, type: str, distribution_total_usd: float = 0.0,
                              expenses_usd: float = 0.0) -> dict:
        """Record the trustee's final report and accounting under FRBP 5009.

        Args:
            case_number: The case to file the report for.
            type: Either 'no_distribution' or 'final_account'.
            distribution_total_usd: Total distributions, required if type is final_account.
            expenses_usd: Total expenses incurred.

        Returns:
            The created report.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        if type not in ("no_distribution", "final_account"):
            return {"error": {"code": "invalid_type", "status": 400,
                              "message": "type must be 'no_distribution' or 'final_account'.", "requestId": "req"}}
        if self._trustee_report_filed(case_number):
            return {"error": {"code": "report_already_filed", "status": 400,
                              "message": "A trustee report has already been filed for this case.", "requestId": "req"}}
        if distribution_total_usd < 0 or expenses_usd < 0:
            return {"error": {"code": "invalid_amount", "status": 400,
                              "message": "Amounts must be non-negative.", "requestId": "req"}}
        if type == "final_account" and distribution_total_usd == 0:
            return {"error": {"code": "distribution_required", "status": 400,
                              "message": "final_account reports require a non-zero distribution total.", "requestId": "req"}}
        rid = "r-" + str(self._issue("report_seq"))
        report = TrusteeReport(report_id=rid, case_number=case_number, type=type,
                               filed_at=self._now(), distribution_total_usd=distribution_total_usd,
                               expenses_usd=expenses_usd, status="filed")
        self.config.reports[rid] = report
        self._touch(case)
        self._post(case_number, "trustees_report", "Trustee's Report and Accounting",
                   f"{'Final Account' if type == 'final_account' else 'No Distribution'} report; "
                   f"distributions ${distribution_total_usd:,.2f}; expenses ${expenses_usd:,.2f}",
                   filed_by="Trustee")
        return {"reportId": rid, "caseNumber": case_number, "type": type, "filedAt": self._now(),
                "distributionTotalUsd": distribution_total_usd, "expensesUsd": expenses_usd,
                "status": "filed"}

    def _apply_conversion(self, case: BankruptcyCase, to_chapter: int):
        """Re-seed chapter-specific deadlines after a granted conversion."""
        today = self._today()
        hols = self._holidays()
        case.chapter = to_chapter
        case.status = "converted"
        case.chapter_anchor_date = today.isoformat()
        if to_chapter in (7, 12, 13):
            case.claims_bar_date = _due_date(today, 70, hols).isoformat()
        else:
            case.claims_bar_date = _due_date(today, 90, hols).isoformat()
        if case.schedules_status != "filed":
            case.schedules_deadline = _due_date(today, 14, hols).isoformat()
        # reassign trustee to the new chapter when the panel trustee differs
        if to_chapter != 11:
            t = self._trustee(case.trustee_id) if case.trustee_id else None
            if t is None or t.get("chapter") != to_chapter:
                for tr in self.config.court_profile.trustees:
                    if tr.get("chapter") == to_chapter:
                        case.trustee_id = tr["trusteeId"]
                        break
        elif case.trustee_id:
            case.trustee_id = None

    @tool
    def convert_case(self, case_number: str, to_chapter: int) -> dict:
        """Convert a case to a different chapter, re-seeding affected clocks.

        Args:
            case_number: The case to convert.
            to_chapter: Target chapter (7, 11, 12, or 13).

        Returns:
            The converted case summary.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        if not self._is_active_for_filings(case):
            return {"error": {"code": "cannot_convert", "status": 400,
                              "message": f"Case in status '{case.status}' cannot be converted.", "requestId": "req"}}
        if to_chapter not in (7, 11, 12, 13):
            return {"error": {"code": "invalid_conversion", "status": 400,
                              "message": f"Conversion to chapter {to_chapter} is not permitted.", "requestId": "req"}}
        if to_chapter == case.chapter:
            return {"error": {"code": "invalid_conversion", "status": 400,
                              "message": f"Case is already in chapter {to_chapter}.", "requestId": "req"}}
        self._apply_conversion(case, to_chapter)
        self._touch(case)
        self._post(case_number, "motion_to_convert", f"Case Converted to Chapter {to_chapter}",
                   f"Conversion order; chapter now {case.chapter}", filed_by="Court")
        return {"caseNumber": case_number, "chapter": case.chapter, "status": case.status,
                "claimsBarDate": case.claims_bar_date, "schedulesDeadline": case.schedules_deadline}

    @tool
    def reopen_case(self, case_number: str) -> dict:
        """Reopen a closed case, returning it to reopened status.

        Args:
            case_number: The case to reopen.

        Returns:
            The reopened case summary.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        if case.status != "closed":
            return {"error": {"code": "case_not_closed", "status": 400,
                              "message": "Only closed cases can be reopened.", "requestId": "req"}}
        case.status = "reopened"
        case.reopened_at = self._now()
        case.stay_status = "in_effect"
        self._touch(case)
        self._post(case_number, "case_reopened", "Case Reopened", "Case reopened for further administration",
                   filed_by="Court")
        return {"caseNumber": case_number, "status": "reopened", "reopenedAt": self._now(),
                "stayStatus": "in_effect"}

    @tool
    def close_case(self, case_number: str) -> dict:
        """Close a discharged case by filing the final decree.

        Args:
            case_number: The case to close.

        Returns:
            The closed case summary.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        if case.status != "discharged" and not (case.status == "reopened" and case.discharge.status == "entered"):
            return {"error": {"code": "discharge_not_entered", "status": 400,
                              "message": "Cannot close a case without a discharge order.", "requestId": "req"}}
        self._post(case_number, "final_decree", "Final Decree", "Final decree entered; estate administered",
                   filed_by="Court")
        case.status = "closed"
        case.closed_at = self._now()
        self._touch(case)
        self._post(case_number, "case_closed", "Case Closed", "Case closed after discharge", filed_by="Court")
        return {"caseNumber": case_number, "status": "closed", "closedAt": self._now()}

    @tool
    def file_adversary_proceeding(self, case_number: str, ap_type: str, plaintiff: str,
                                  defendant: str) -> dict:
        """File an adversary proceeding within the two-year §546(a) limitation period.

        Args:
            case_number: The bankruptcy case the adversary proceeding is linked to.
            ap_type: Type of adversary proceeding.
            plaintiff: Plaintiff name.
            defendant: Defendant name.

        Returns:
            The adversary proceeding.
        """
        res = self._case_or_error(case_number)
        if "error" in res:
            return res
        case = res["case"]
        if not plaintiff or not defendant:
            return {"error": {"code": "invalid_request", "status": 400,
                              "message": "Plaintiff and defendant are required.", "requestId": "req"}}
        today = self._today()
        pet = _iso_to_date(case.petition_date)
        lim = _due_date(pet, 730, self._holidays())
        if today > lim:
            return {"error": {"code": "limitation_passed", "status": 400,
                              "message": "Avoidance action filed after the 2-year §546(a) limitation period.",
                              "requestId": "req"}}
        yymm = f"{pet.year % 100:02d}"
        seq = self._issue("ap_seq")
        ap_number = f"{self.config.court_profile.division}:{yymm}-ap-{seq}"
        ap = AdversaryProceeding(ap_number=ap_number, case_number=case_number, ap_type=ap_type,
                                 plaintiff=plaintiff, defendant=defendant, filed_at=self._now(),
                                 limitation_end=lim.isoformat(), status="filed")
        self.config.adversary[ap_number] = ap
        self._touch(case)
        self._post(case_number, "adversary_complaint", "Adversary Proceeding Filed",
                   f"{ap_type} vs {defendant}; limitation ends {lim.isoformat()}", filed_by=plaintiff)
        return {"apNumber": ap_number, "caseNumber": case_number, "apType": ap_type,
                "filedAt": self._now(), "limitationEnd": lim.isoformat(), "status": "filed"}


TOOL_CLASS = BankruptcyCourtDocketDesk