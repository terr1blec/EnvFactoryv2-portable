from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Date helpers (deterministic, driven off state, no real clock)
# ---------------------------------------------------------------------------
def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _add_months(d: date, months: int) -> date:
    """Add months to a date, clamping the day to month length."""
    month_index = d.month - 1 + months
    year = d.year + month_index // 12
    month = month_index % 12 + 1
    day = min(d.day, _days_in_month(year, month))
    return date(year, month, day)


def _days_in_month(y: int, m: int) -> int:
    if m == 12:
        return 31
    next_month = date(y, m + 1, 1)
    last_day = date(y, m, 1).replace(month=next_month.month, year=next_month.year) - timedelta(days=1)
    return last_day.day


def _add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, day=28)


def _add_days(d: date, days: int) -> date:
    return d + timedelta(days=days)


def _days_between(a: date, b: date) -> int:
    return (b - a).days


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------
class AttorneyRecord(BaseModel):
    """Attorney of record map."""
    name: str = Field(..., description="Attorney name")
    registration_number: str = Field(..., description="USPTO registration number")


class PolicyWindows(BaseModel):
    """Statutory/administrative windows enforced by the desk."""
    officeActionDefaultMonths: int = Field(default=3, ge=1, description="Default office action response window (months)")
    officeActionMaxMonths: int = Field(default=6, ge=1, description="Hard cap on office action response (months)")
    issueFeeMonths: int = Field(default=3, ge=1, description="Issue fee due period (months)")


class PracticeProfile(BaseModel):
    """Seed identity and temporal anchor."""
    practice_id: str = Field(default="P-100", description="Firm handle")
    firm_name: str = Field(default="Lovelace & Turing LLP", description="Practice name")
    customer_number: str = Field(default="98765", description="USPTO Customer Number")
    correspondence_address: str = Field(default="1 Patent Plaza, Alexandria, VA 22314", description="Firm address")
    docketing_email: str = Field(default="docket@ltllp.com", description="Docketing contact email")
    attorneys_of_record: List[AttorneyRecord] = Field(default_factory=lambda: [
        AttorneyRecord(name="Ada Lovelace", registration_number="40,001")
    ], description="Attorneys of record")
    entity_size_default: str = Field(default="SMALL", description="Default fee tier")
    fee_schedule: Dict[str, Dict[str, float]] = Field(default_factory=dict, description="Fee schedule keyed by fee code + entity size")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Statutory windows")


class PriorityClaim(BaseModel):
    """A claimed benefit/priority to an earlier application."""
    priority_claim_id: str = Field(..., description="Internal id")
    application_id: str = Field(..., description="Owning application")
    claim_type: str = Field(..., description="FOREIGN_119|DOMESTIC_120|PCT_NATIONAL_365")
    relation: str = Field(..., description="nonprovisional_of_provisional|continuation|divisional|continuation_in_part|national_stage")
    priority_application_number: str = Field(..., description="Priority application number")
    priority_filing_date: str = Field(..., description="Priority filing date")
    certified_copy_required: bool = Field(default=False, description="Certified copy required")
    status: str = Field(default="RECORDED", description="RECORDED|VERIFIED|LAPSED")
    lapsed_reason: Optional[str] = Field(default=None, description="Lapse reason")


class ClaimSet(BaseModel):
    """Claims as filed/amended with fee-relevant counts."""
    claim_set_id: str = Field(..., description="Internal id")
    application_id: str = Field(..., description="Owning application")
    version: int = Field(default=1, ge=1, description="Version, incremented on amendment")
    total_claims: int = Field(..., ge=1, description="Total claims (>20 triggers excess fee)")
    independent_claims: int = Field(..., ge=1, description="Independent claims (>3 triggers excess fee)")
    status: str = Field(default="AS_FILED", description="AS_FILED|AMENDED|CANCELLED")
    amended_at: Optional[str] = Field(default=None, description="Amendment date")


class Rejection(BaseModel):
    """A rejection ground."""
    ground: str = Field(..., description="e.g. 102, 103, 112")
    cited_references: List[str] = Field(default_factory=list, description="Cited references")


class RestrictionRequirement(BaseModel):
    """Restriction requirement payload."""
    groups: List[str] = Field(default_factory=list, description="Invention groups")
    election_due_date: str = Field(default="", description="Election due date")


class OfficeAction(BaseModel):
    """An inbound examiner document opening a response clock."""
    office_action_id: str = Field(..., description="Internal id")
    application_id: str = Field(..., description="Owning application")
    document_code: str = Field(..., description="CTNF|CTFR|NTCAL|NTC.NONCOMPLIANT|REQ.RESTRICTION|EX.QAYLE|NTC.INCOMPLETE")
    action_type: str = Field(..., description="Action type")
    mail_date: str = Field(..., description="Day 0 of response window")
    default_response_window_months: int = Field(default=3, ge=1, description="Default response window (months)")
    response_due_date: str = Field(..., description="mail_date + window")
    extended_due_date: str = Field(..., description="Cap at mail_date + 6 months")
    extension_months_used: int = Field(default=0, ge=0, description="Extension months used")
    examiner: str = Field(default="", description="Examiner name")
    rejections: List[Rejection] = Field(default_factory=list, description="Rejection grounds")
    restriction_requirement: Optional[RestrictionRequirement] = Field(default=None, description="Restriction requirement")
    response_filed_id: Optional[str] = Field(default=None, description="FilingRecord that discharges it")
    response_received_date: Optional[str] = Field(default=None, description="Response filing date")
    status: str = Field(default="OPEN", description="OPEN|EXTENDED|RESPONDED|STALE")

    @field_validator("action_type", "document_code", "status")
    @classmethod
    def _validate_codes(cls, v: str) -> str:
        return v


class FilingRecord(BaseModel):
    """Append-only outbound ledger of transmissions."""
    filing_id: str = Field(..., description="Internal id")
    application_id: str = Field(..., description="Owning application")
    filing_type: str = Field(..., description="Filing type")
    submission_method: str = Field(default="PATENT_CENTER", description="PATENT_CENTER|EFS_WEB|PAPER")
    filed_date: str = Field(..., description="Transmission date")
    fee_codes: List[str] = Field(default_factory=list, description="Fee codes charged")
    fee_total: Dict[str, Union[float, str]] = Field(default_factory=lambda: {"amount": 0, "currency": "USD"}, description="Computed fee total")
    document_codes: List[str] = Field(default_factory=list, description="Documents transmitted")
    amended_claim_status: Optional[Dict[str, int]] = Field(default=None, description="ClaimSet snapshot at filing")
    references_to_ids: List[str] = Field(default_factory=list, description="IDS citations")
    received_by_uspto: bool = Field(default=True, description="USPTO acknowledged receipt")
    status: str = Field(default="RECEIVED", description="CREATED|TRANSMITTED|RECEIVED|REJECTED")
    rejection_errors: Optional[str] = Field(default=None, description="Set when REJECTED")


class AppealProceeding(BaseModel):
    """PTAB appeal state machine."""
    appeal_id: str = Field(..., description="Internal id")
    application_id: str = Field(..., description="Owning application")
    proceeding_number: str = Field(..., description="PTAB docket")
    status: str = Field(default="BRIEF_DUE", description="Appeal status")
    notice_of_appeal_date: str = Field(..., description="Notice of appeal date")
    appeal_brief_due_date: str = Field(..., description="2 months after docketing")
    appeal_brief_filed_date: Optional[str] = Field(default=None, description="Brief filed date")
    examiner_answer_date: Optional[str] = Field(default=None, description="Examiner answer date")
    reply_brief_due_date: Optional[str] = Field(default=None, description="2 months after answer")
    reply_brief_filed_date: Optional[str] = Field(default=None, description="Reply brief filed date")
    board_decision_date: Optional[str] = Field(default=None, description="Board decision date")
    board_decision: Optional[str] = Field(default=None, description="Board decision outcome")
    new_grounds: bool = Field(default=False, description="New grounds raised in examiner answer")


class MaintenanceObligation(BaseModel):
    """Post-grant fee obligation."""
    maintenance_id: str = Field(..., description="Internal id")
    patent_number: str = Field(..., description="Owning patent")
    application_id: str = Field(..., description="Owning application")
    stage: str = Field(..., description="FEE_1|FEE_2|FEE_3")
    fee_due_date: str = Field(..., description="issue + 3.5/7.5/11.5 years")
    fee_window_opens: str = Field(..., description="fee_due_date - 6 months")
    grace_period_end: str = Field(..., description="fee_due_date + 6 months")
    base_fee: Dict[str, Union[float, str]] = Field(..., description="Entity-size fee")
    grace_surcharge: Dict[str, Union[float, str]] = Field(..., description="Late-payment surcharge")
    payment_date: Optional[str] = Field(default=None, description="Payment date")
    surrogate_filing: bool = Field(default=False, description="Surrogate/agent paid")
    status: str = Field(default="OPEN", description="OPEN|PAID|LATE_PAID|EXPIRED")


class AssignmentRecord(BaseModel):
    """Recorded ownership transfer."""
    assignment_id: str = Field(..., description="Internal id")
    reel_frame: str = Field(..., description="Reel/frame")
    conveyance_type: str = Field(..., description="Conveyance type")
    execution_date: str = Field(..., description="Execution date")
    recorded_date: str = Field(..., description="Recorded date")
    assignors: List[str] = Field(default_factory=list, description="Assignors")
    assignees: List[str] = Field(default_factory=list, description="Assignees")
    property_numbers: List[str] = Field(default_factory=list, description="Applications/patents covered")
    status: str = Field(default="RECORDED", description="RECORDED|PENDING|REJECTED")


class FileWrapperEvent(BaseModel):
    """Append-only prosecution-history projection."""
    event_id: str = Field(..., description="Internal id")
    application_id: str = Field(..., description="Owning application")
    event_date: str = Field(..., description="Event date")
    document_code: str = Field(..., description="Document code")
    document_description: str = Field(..., description="Description")
    category: str = Field(..., description="Category")
    source: str = Field(..., description="EXAMINER|APPLICANT|BOARD")
    filing_id: Optional[str] = Field(default=None, description="Producing FilingRecord")


class FirstNamedInventor(BaseModel):
    """First named inventor map."""
    name: str = Field(..., description="Inventor name")
    residence_country_code: str = Field(default="US", description="Country code")


class ApplicantOwner(BaseModel):
    """Applicant/owner map."""
    name: str = Field(..., description="Name")
    type: str = Field(default="applicant", description="customer|assignee|applicant")
    country: str = Field(default="US", description="Country")


class Application(BaseModel):
    """Root aggregate: one patent application."""
    application_id: str = Field(..., description="Internal id")
    application_number: str = Field(..., description="8-digit USPTO-style number")
    application_number_text: str = Field(..., description="Display form")
    confirmation_number: str = Field(..., description="Confirmation number")
    application_type: str = Field(..., description="utility|provisional|design|plant|national_stage|reissue")
    internal_docket_number: str = Field(..., description="Practice docket number")
    filing_date: str = Field(..., description="Filing date")
    title_of_invention: str = Field(..., description="Title")
    first_named_inventor: FirstNamedInventor = Field(..., description="First named inventor")
    inventor_list: List[str] = Field(default_factory=list, description="Inventors")
    applicants_owners: List[ApplicantOwner] = Field(default_factory=list, description="Applicants/owners")
    entity_size_status: str = Field(..., description="LARGE|SMALL|MICRO")
    foreign_filing_license: Dict[str, Union[str, bool]] = Field(
        default_factory=lambda: {"required": False, "status": "NOT_REQUIRED"},
        description="Section 184 license state",
    )
    prosecution_status: str = Field(default="PENDING", description="PENDING|ALLOWED|ABANDONED|PATENTED|EXPIRED")
    status_code: str = Field(default="PG05", description="Patent Center status code")
    status_description: str = Field(default="DOCKETED NEW CASE - READY FOR EXAMINATION", description="Status description")
    status_date: str = Field(..., description="Status entry date")
    earliest_priority_date: str = Field(..., description="Derived priority basis")
    parent_applications: List[str] = Field(default_factory=list, description="Ancestor ids")
    child_applications: List[str] = Field(default_factory=list, description="Descendant ids")
    publication_date: Optional[str] = Field(default=None, description="Publication date")
    publication_number: Optional[str] = Field(default=None, description="Publication number")
    allowance_notice_date: Optional[str] = Field(default=None, description="Notice of allowance date")
    issue_fee_due: Optional[str] = Field(default=None, description="Issue fee due date")
    issue_fee_paid_date: Optional[str] = Field(default=None, description="Issue fee payment date")
    patent_number: Optional[str] = Field(default=None, description="Patent number")
    issue_date: Optional[str] = Field(default=None, description="Issue date")
    patent_term_adjustment_days: Optional[int] = Field(default=None, ge=0, description="Section 154(b) PTA")
    deemed_expiration_date: Optional[str] = Field(default=None, description="20 years + PTA")
    abandonment_date: Optional[str] = Field(default=None, description="Abandonment date")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")


class ReferenceTable(BaseModel):
    """Shipped controlled vocabulary row."""
    table: str = Field(..., description="Table name")
    code: str = Field(..., description="Code value")
    description: str = Field(..., description="Description")
    attributes: Dict[str, Union[str, int, bool, float]] = Field(default_factory=dict, description="Attributes")
    is_terminal: bool = Field(default=False, description="Terminal flag")


class PatentProsecutionDeskState(BaseModel):
    """Top-level main model holding full environment state."""
    current_time: str = Field(default="2026-07-14T00:00:00Z", description="ISO-8601 current timestamp")
    practice_profile: PracticeProfile = Field(default_factory=PracticeProfile, description="Seed profile")
    applications: Dict[str, Application] = Field(default_factory=dict, description="Applications keyed by id")
    claims: Dict[str, ClaimSet] = Field(default_factory=dict, description="Claim sets keyed by id")
    priority_claims: Dict[str, PriorityClaim] = Field(default_factory=dict, description="Priority claims keyed by id")
    office_actions: Dict[str, OfficeAction] = Field(default_factory=dict, description="Office actions keyed by id")
    filings: Dict[str, FilingRecord] = Field(default_factory=dict, description="Filing records keyed by id")
    appeals: Dict[str, AppealProceeding] = Field(default_factory=dict, description="Appeals keyed by id")
    maintenance_obligations: Dict[str, MaintenanceObligation] = Field(default_factory=dict, description="Maintenance obligations keyed by id")
    assignments: Dict[str, AssignmentRecord] = Field(default_factory=dict, description="Assignments keyed by id")
    file_wrapper: Dict[str, FileWrapperEvent] = Field(default_factory=dict, description="File wrapper events keyed by id")
    reference_tables: Dict[str, List[ReferenceTable]] = Field(default_factory=dict, description="Controlled vocabularies")
    seq_application: int = Field(default=0, ge=0, description="Application id sequence")
    seq_claim: int = Field(default=0, ge=0, description="Claim set id sequence")
    seq_priority: int = Field(default=0, ge=0, description="Priority claim id sequence")
    seq_office: int = Field(default=0, ge=0, description="Office action id sequence")
    seq_filing: int = Field(default=0, ge=0, description="Filing id sequence")
    seq_appeal: int = Field(default=0, ge=0, description="Appeal id sequence")
    seq_maintenance: int = Field(default=0, ge=0, description="Maintenance id sequence")
    seq_assignment: int = Field(default=0, ge=0, description="Assignment id sequence")
    seq_event: int = Field(default=0, ge=0, description="File wrapper event id sequence")
    seq_app_number: int = Field(default=17200000, ge=0, description="Application number allocator")


def _default_fee_schedule() -> Dict[str, Dict[str, float]]:
    schema = {
        "UTILITY_FILING": {"LARGE": 300, "SMALL": 150, "MICRO": 75},
        "UTILITY_SEARCH": {"LARGE": 660, "SMALL": 330, "MICRO": 165},
        "UTILITY_EXAMINATION": {"LARGE": 760, "SMALL": 380, "MICRO": 190},
        "EXCESS_CLAIM_PER_CLAIM": {"LARGE": 100, "SMALL": 50, "MICRO": 25},
        "INDEPENDENT_CLAIM_OVER3": {"LARGE": 460, "SMALL": 230, "MICRO": 115},
        "RCE": {"LARGE": 2600, "SMALL": 1300, "MICRO": 650},
        "EXTENSION_1MONTH": {"LARGE": 220, "SMALL": 110, "MICRO": 55},
        "EXTENSION_2MONTH": {"LARGE": 650, "SMALL": 325, "MICRO": 162.5},
        "EXTENSION_3MONTH": {"LARGE": 1500, "SMALL": 750, "MICRO": 375},
        "ISSUE_FEE": {"LARGE": 1200, "SMALL": 600, "MICRO": 300},
        "NOTICE_OF_APPEAL": {"LARGE": 800, "SMALL": 400, "MICRO": 200},
        "APPEAL_FORWARDING": {"LARGE": 600, "SMALL": 300, "MICRO": 150},
        "MAINTENANCE_1": {"LARGE": 2000, "SMALL": 1000, "MICRO": 500},
        "MAINTENANCE_2": {"LARGE": 3760, "SMALL": 1880, "MICRO": 940},
        "MAINTENANCE_3": {"LARGE": 7700, "SMALL": 3850, "MICRO": 1925},
        "MAINTENANCE_SURCHARGE": {"LARGE": 500, "SMALL": 250, "MICRO": 125},
    }
    return schema


def _default_reference_tables() -> Dict[str, List[ReferenceTable]]:
    app_types = [
        ("utility", "Nonprovisional utility application (examined)", {"actionType": "utility"}, False),
        ("provisional", "Provisional application, not examined", {"actionType": "provisional"}, False),
        ("design", "Design application", {"actionType": "design"}, False),
        ("plant", "Plant application", {"actionType": "plant"}, False),
        ("national_stage", "National stage of PCT application", {"actionType": "national_stage"}, False),
        ("reissue", "Reissue application", {"actionType": "reissue"}, False),
    ]
    office_action_types = [
        ("CTNF", "Non-Final Rejection", {"actionType": "non_final_rejection", "defaultWindowMonths": 3}, False),
        ("CTFR", "Final Rejection", {"actionType": "final_rejection", "defaultWindowMonths": 3}, True),
        ("NTC.NONCOMPLIANT", "Notice of Non-Compliant Amendment", {"actionType": "notice_of_noncompliant", "defaultWindowMonths": 2}, False),
        ("REQ.RESTRICTION", "Restriction Requirement", {"actionType": "restriction_requirement", "defaultWindowMonths": 2}, False),
        ("NTCAL", "Notice of Allowance", {"actionType": "notice_of_allowance", "defaultWindowMonths": 3}, False),
        ("EX.QAYLE", "Ex Parte Quayle Action", {"actionType": "quayle", "defaultWindowMonths": 2}, False),
        ("NTC.INCOMPLETE", "Notice of Incomplete Application", {"actionType": "notice_of_incomplete", "defaultWindowMonths": 2}, False),
    ]
    filing_types = [
        ("PROVISIONAL_FILING", "Provisional application filing", {}, False),
        ("NONPROVISIONAL_FILING", "Nonprovisional application filing", {}, False),
        ("OFFICE_ACTION_RESPONSE", "Response to office action", {}, False),
        ("AMENDMENT", "Amendment", {}, False),
        ("REQUEST_FOR_CONTINUED_EXAMINATION", "Request for Continued Examination", {}, False),
        ("CONTINUATION_FILING", "Continuation filing", {}, False),
        ("DIVISIONAL_FILING", "Divisional filing", {}, False),
        ("CONTINUATION_IN_PART_FILING", "Continuation-in-Part filing", {}, False),
        ("ISSUE_FEE_PAYMENT", "Issue fee payment", {}, False),
        ("NOTICE_OF_APPEAL", "Notice of Appeal", {}, False),
        ("APPEAL_BRIEF", "Appeal brief", {}, False),
        ("REPLY_BRIEF", "Reply brief", {}, False),
        ("INFORMATION_DISCLOSURE_STATEMENT", "Information Disclosure Statement", {}, False),
        ("PETITION", "Petition", {}, False),
    ]
    appeal_states = [
        ("APPEAL_PENDING", "Notice of appeal filed", {}, False),
        ("BRIEF_DUE", "Appeal brief due", {}, False),
        ("BRIEF_FILED", "Awaiting examiner", {}, False),
        ("EXAMINER_ANSWER", "Examiner answer received", {}, False),
        ("REPLY_BRIEF_DUE", "Reply brief due", {}, False),
        ("READY_FOR_BOARD", "Matter with the Board", {}, False),
        ("DECIDED", "Board decision entered", {}, True),
    ]
    relations = [
        ("nonprovisional_of_provisional", "Nonprovisional claims benefit of provisional", {}, False),
        ("continuation", "Continuation of parent", {}, False),
        ("divisional", "Divisional of parent", {}, False),
        ("continuation_in_part", "Continuation-in-Part (adds new matter)", {}, False),
        ("national_stage", "National stage of PCT", {}, False),
    ]
    conveyances = [
        ("assignment/transfer of full interest", "Assignment of full interest", {}, False),
        ("assignment of Part interest", "Assignment of partial interest", {}, False),
        ("security agreement", "Security agreement", {}, False),
        ("license", "License", {}, False),
        ("name change/correction", "Name change or correction", {}, False),
        ("government interest", "Government interest", {}, False),
    ]
    submission_methods = [
        ("PATENT_CENTER", "Electronic filing via Patent Center", {"electronic": True}, False),
        ("EFS_WEB", "Legacy electronic filing", {"electronic": True}, False),
        ("PAPER", "Paper filing", {"electronic": False}, False),
    ]
    statuses = [
        ("PENDING", "Application pending", {"prosecutionStatus": "PENDING"}, False),
        ("ALLOWED", "Application allowed", {"prosecutionStatus": "ALLOWED"}, False),
        ("ABANDONED", "Application abandoned", {"prosecutionStatus": "ABANDONED"}, True),
        ("PATENTED", "Patent issued", {"prosecutionStatus": "PATENTED"}, True),
        ("EXPIRED", "Patent expired", {"prosecutionStatus": "EXPIRED"}, True),
    ]
    entity_sizes = [
        ("LARGE", "Large entity (x1.00)", {"multiplier": 1.0}, False),
        ("SMALL", "Small entity (x0.50)", {"multiplier": 0.5}, False),
        ("MICRO", "Micro entity (x0.25)", {"multiplier": 0.25}, False),
    ]
    fee_codes = [
        (code, code + " fee", {}, False) for code in _default_fee_schedule()
    ]

    tables = {
        "application_types": app_types,
        "office_action_types": office_action_types,
        "filing_types": filing_types,
        "appeal_states": appeal_states,
        "continuing_relations": relations,
        "conveyance_types": conveyances,
        "submission_methods": submission_methods,
        "prosecution_statuses": statuses,
        "entity_sizes": entity_sizes,
        "fee_codes": fee_codes,
    }
    return {
        name: [ReferenceTable(table=name, code=code, description=desc, attributes=attrs, is_terminal=term)
               for (code, desc, attrs, term) in rows]
        for name, rows in tables.items()
    }


DATABASE_SCHEMA = [
    AttorneyRecord, PolicyWindows, PracticeProfile, PriorityClaim, ClaimSet,
    Rejection, RestrictionRequirement, OfficeAction, FilingRecord, AppealProceeding,
    MaintenanceObligation, AssignmentRecord, FileWrapperEvent, FirstNamedInventor,
    ApplicantOwner, Application, ReferenceTable, PatentProsecutionDeskState,
]

AUTHORING_POLICY = {
    "seed": [
        "/practice_profile", "/applications", "/claims", "/priority_claims",
        "/office_actions", "/filings", "/appeals", "/maintenance_obligations",
        "/assignments", "/file_wrapper", "/reference_tables",
    ],
    "advance": [
        "/seq_application", "/seq_claim", "/seq_priority", "/seq_office",
        "/seq_filing", "/seq_appeal", "/seq_maintenance", "/seq_assignment",
        "/seq_event", "/seq_app_number",
    ],
    "protected": [
        "/applications/*/application_id", "/applications/*/application_number",
        "/applications/*/application_number_text", "/applications/*/confirmation_number",
        "/applications/*/created_at", "/applications/*/parent_applications",
        "/applications/*/child_applications", "/priority_claims/*/priority_claim_id",
        "/claims/*/claim_set_id", "/office_actions/*/office_action_id",
        "/filings/*/filing_id", "/appeals/*/appeal_id",
        "/maintenance_obligations/*/maintenance_id", "/assignments/*/assignment_id",
        "/file_wrapper/*/event_id",
    ],
    "collections": {
        "/applications": {"key": "application_id", "counter": "/seq_application"},
        "/claims": {"key": "claim_set_id", "counter": "/seq_claim"},
        "/priority_claims": {"key": "priority_claim_id", "counter": "/seq_priority"},
        "/office_actions": {"key": "office_action_id", "counter": "/seq_office"},
        "/filings": {"key": "filing_id", "counter": "/seq_filing"},
        "/appeals": {"key": "appeal_id", "counter": "/seq_appeal"},
        "/maintenance_obligations": {"key": "maintenance_id", "counter": "/seq_maintenance"},
        "/assignments": {"key": "assignment_id", "counter": "/seq_assignment"},
        "/file_wrapper": {"key": "event_id", "counter": "/seq_event"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants across author writes."""
    if mode not in ("seed", "advance"):
        return
    b_apps = before.get("applications", {})
    a_apps = after.get("applications", {})
    for app_id, a_app in a_apps.items():
        if app_id not in b_apps:
            continue
        b_app = b_apps[app_id]
        # Identity fields immutable
        for f in ("application_id", "application_number", "application_number_text",
                  "confirmation_number", "created_at", "parent_applications", "child_applications"):
            if a_app.get(f) != b_app.get(f):
                raise ValueError(
                    f"application {app_id}: field {f} is immutable; got {a_app.get(f)!r}, expected {b_app.get(f)!r}"
                )


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class PatentProsecutionDesk:
    def __init__(self, config: dict):
        cfg = dict(config)
        profile = cfg.pop("practice_profile", None)
        if isinstance(profile, dict):
            pf = PracticeProfile(**profile)
            pf.fee_schedule = pf.fee_schedule or _default_fee_schedule()
            cfg.setdefault("practice_profile", pf)
        # Ensure fee schedule default even when profile omitted
        self.config = PatentProsecutionDeskState(**cfg)
        if not self.config.practice_profile.fee_schedule:
            self.config.practice_profile.fee_schedule = _default_fee_schedule()
        if not self.config.reference_tables:
            self.config.reference_tables = _default_reference_tables()
        self._ensure_fixture()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _today(self) -> date:
        return _parse_date(self.config.current_time[:10])

    def _today_iso(self) -> str:
        return self.config.current_time[:10]

    def _ensure_fixture(self):
        """Ship a small realistic fixture so default world is useful."""
        if self.config.applications:
            return
        today = self._today_iso()
        # Operator's own pending utility application (no public tool created it yet)
        self._new_application(
            app_id="app_default",
            app_number="17234567",
            app_number_text="17/234,567",
            confirmation="1234",
            app_type="utility",
            docket="A-1223-US",
            filing_date="2026-03-02",
            title="Battery thermal management system",
            inventor={"name": "Ada Lovelace", "residence_country_code": "US"},
            inventors=["Ada Lovelace"],
            applicants=[{"name": "Ada Lovelace", "type": "applicant", "country": "US"}],
            entity="SMALL",
            earliest="2026-03-02",
            status_date=today,
        )
        self._new_claim_set("cs_default", "app_default", total=18, independent=2, version=1, status="AS_FILED")

    def _new_application(self, app_id, app_number, app_number_text, confirmation, app_type,
                         docket, filing_date, title, inventor, inventors, applicants,
                         entity, earliest, status_date, status="PENDING", status_code="PG05",
                         status_desc="DOCKETED NEW CASE - READY FOR EXAMINATION",
                         parent=None, license_required=False):
        app = Application(
            application_id=app_id,
            application_number=app_number,
            application_number_text=app_number_text,
            confirmation_number=confirmation,
            application_type=app_type,
            internal_docket_number=docket,
            filing_date=filing_date,
            title_of_invention=title,
            first_named_inventor=FirstNamedInventor(**inventor),
            inventor_list=inventors,
            applicants_owners=[ApplicantOwner(**ao) for ao in applicants],
            entity_size_status=entity,
            foreign_filing_license={"required": license_required, "status": "REQUIRED" if license_required else "NOT_REQUIRED"},
            prosecution_status=status,
            status_code=status_code,
            status_description=status_desc,
            status_date=status_date,
            earliest_priority_date=earliest,
            parent_applications=[parent] if parent else [],
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        self.config.applications[app_id] = app
        if parent:
            self.config.applications[parent].child_applications.append(app_id)
        return app

    def _new_claim_set(self, claim_id, app_id, total, independent, version, status, amended_at=None):
        cs = ClaimSet(
            claim_set_id=claim_id,
            application_id=app_id,
            version=version,
            total_claims=total,
            independent_claims=independent,
            status=status,
            amended_at=amended_at,
        )
        self.config.claims[claim_id] = cs
        return cs

    def _next_id(self, prefix: str, seq_attr: str) -> str:
        cur = getattr(self.config, seq_attr)
        setattr(self.config, seq_attr, cur + 1)
        return f"{prefix}{cur + 1:05d}"

    def _next_app_number(self) -> str:
        cur = self.config.seq_app_number
        self.config.seq_app_number = cur + 1
        return str(cur + 1)

    def _application(self, app_id: str) -> Optional[Application]:
        return self.config.applications.get(app_id)

    def _err(self, status, title, detail, pointer):
        return {"errors": [{"status": str(status), "title": title, "detail": detail, "source": {"pointer": pointer}}]}

    def _fee_amount(self, fee_code: str, entity: str) -> float:
        sch = self.config.practice_profile.fee_schedule
        code_row = sch.get(fee_code)
        if not code_row:
            return 0.0
        return float(code_row.get(entity, code_row.get("SMALL", 0.0)))

    def _append_event(self, app_id, event_date, doc_code, desc, category, source, filing_id=None):
        event_id = self._next_id("evt_", "seq_event")
        ev = FileWrapperEvent(
            event_id=event_id,
            application_id=app_id,
            event_date=event_date,
            document_code=doc_code,
            document_description=desc,
            category=category,
            source=source,
            filing_id=filing_id,
        )
        self.config.file_wrapper[event_id] = ev
        return ev

    def _record_filing(self, app_id, filing_type, filed_date, fee_codes, submission_method,
                       amended_claim_status=None, references=None, fee_total=None,
                       document_codes=None):
        filing_id = self._next_id("fr_", "seq_filing")
        total = fee_total if fee_total else {"amount": 0, "currency": "USD"}
        fr = FilingRecord(
            filing_id=filing_id,
            application_id=app_id,
            filing_type=filing_type,
            submission_method=submission_method,
            filed_date=filed_date,
            fee_codes=fee_codes or [],
            fee_total=total,
            document_codes=document_codes or [],
            amended_claim_status=amended_claim_status,
            references_to_ids=references or [],
            received_by_uspto=True,
            status="RECEIVED",
        )
        self.config.filings[filing_id] = fr
        return fr

    def _touch(self, app: Application):
        app.updated_at = self.config.current_time

    def _set_priority_date(self, app: Application):
        """Recompute earliest_priority_date as min across priority claims."""
        dates = [pc.priority_filing_date for pc in self._claims_for(app.application_id)
                 if pc.status == "RECORDED"]
        if dates:
            app.earliest_priority_date = min(dates)
        else:
            app.earliest_priority_date = app.filing_date

    def _claims_for(self, app_id: str) -> List[PriorityClaim]:
        return [pc for pc in self.config.priority_claims.values() if pc.application_id == app_id]

    def _office_actions_for(self, app_id: str) -> List[OfficeAction]:
        return [oa for oa in self.config.office_actions.values() if oa.application_id == app_id]

    def _active_office_action(self, app_id: str) -> Optional[OfficeAction]:
        for oa in self._office_actions_for(app_id):
            if oa.status in ("OPEN", "EXTENDED"):
                return oa
        return None

    def _final_rejection(self, app_id: str) -> Optional[OfficeAction]:
        for oa in self._office_actions_for(app_id):
            if oa.document_code == "CTFR" and oa.status in ("OPEN", "EXTENDED"):
                return oa
        return None

    def _continuation_eligible(self, app: Application) -> bool:
        return app.prosecution_status == "PENDING"

    # ----- Deadlines derivation (G1) -----
    def _deadlines_for(self, app: Application) -> List[dict]:
        today = self._today()
        app_id = app.application_id
        rows = []
        app_number = app.application_number

        # priority deadline (provisional lapse / continuation window)
        for pc in self._claims_for(app_id):
            if pc.claim_type == "DOMESTIC_120" and pc.relation == "nonprovisional_of_provisional":
                prov_date = _parse_date(pc.priority_filing_date)
                lapse_date = _add_months(prov_date, 12)
                g = _deadline_row(
                    app_id, app_number, "priority", f"Priority claim to provisional {pc.priority_application_number}",
                    "37 CFR 1.78", lapse_date, prov_date, None,
                    "Provisional lapses at 12 months; benefit claim lost",
                )
                rows.append(g)
        # office action response
        if app.prosecution_status in ("PENDING", "ALLOWED"):
            for oa in self._office_actions_for(app_id):
                if oa.status in ("OPEN", "EXTENDED"):
                    if oa.document_code == "NTCAL":
                        continue
                    desc = f"Response to {_oa_description(oa.document_code)} ({oa.document_code})"
                    due = _parse_date(oa.extended_due_date)
                    grace = due
                    rows.append(_deadline_row(
                        app_id, app_number, "office_action_response", desc,
                        "37 CFR 1.134/1.136", due, _parse_date(oa.mail_date), grace,
                        "Abandonment on failure to respond",
                    ))
        # issue fee deadline
        if app.issue_fee_due and app.prosecution_status == "ALLOWED" and not app.issue_fee_paid_date:
            rows.append(_deadline_row(
                app_id, app_number, "issue_fee", "Payment of issue fee",
                "37 CFR 1.311", _parse_date(app.issue_fee_due), _parse_date(app.allowance_notice_date), None,
                "Abandonment on non-payment of issue fee",
            ))
        # appeal deadlines
        for ap in [a for a in self.config.appeals.values() if a.application_id == app_id]:
            if ap.status == "BRIEF_DUE" and not ap.appeal_brief_filed_date and ap.appeal_brief_due_date:
                rows.append(_deadline_row(
                    app_id, app_number, "appeal_brief", "Filing of appeal brief",
                    "37 CFR 1.192", _parse_date(ap.appeal_brief_due_date),
                    _parse_date(ap.notice_of_appeal_date), None,
                    "Appeal dismissed on failure to file brief",
                ))
            if ap.status == "REPLY_BRIEF_DUE" and not ap.reply_brief_filed_date and ap.reply_brief_due_date:
                rows.append(_deadline_row(
                    app_id, app_number, "reply_brief", "Filing of reply brief",
                    "37 CFR 1.192", _parse_date(ap.reply_brief_due_date),
                    _parse_date(ap.examiner_answer_date), None,
                    "Matter proceeds without reply brief",
                ))
        # maintenance fee deadline
        if app.prosecution_status in ("PATENTED", "EXPIRED"):
            for m in [m for m in self.config.maintenance_obligations.values() if m.application_id == app_id]:
                if m.status == "OPEN":
                    due = _parse_date(m.fee_due_date)
                    rows.append(_deadline_row(
                        app_id, app_number, "maintenance_fee", f"Maintenance fee {m.stage}",
                        "35 U.S.C. 41(b)", due, due, _parse_date(m.grace_period_end),
                        "Patent expirations on non-payment",
                    ))
        for row in rows:
            row["daysRemaining"] = _days_between(today, _parse_date(row["dueDate"]))
            if row["daysRemaining"] < 0:
                row["status"] = "overdue"
            elif row["daysRemaining"] <= 30:
                row["status"] = "due_soon"
            else:
                row["status"] = "future"
        rows.sort(key=lambda r: r["dueDate"])
        return rows

    def _next_deadline(self, app: Application) -> Optional[dict]:
        rows = self._deadlines_for(app)
        return min(rows, key=lambda r: (r["dueDate"], r["daysRemaining"])) if rows else None

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------
    @tool
    def get_practice_profile(self) -> dict:
        """Return the seed profile, fee schedule, policy windows, and today date.

        Args:
            None.

        Returns:
            Dictionary with the practice profile including computed today date.
        """
        pf = self.config.practice_profile
        profile = {
            "practiceId": pf.practice_id,
            "firmName": pf.firm_name,
            "customerNumber": pf.customer_number,
            "correspondenceAddress": pf.correspondence_address,
            "docketingEmail": pf.docketing_email,
            "attorneysOfRecord": [a.model_dump() for a in pf.attorneys_of_record],
            "entitySizeDefault": pf.entity_size_default,
            "feeSchedule": pf.fee_schedule,
            "policyWindows": pf.policy_windows.model_dump(),
            "today": self._today_iso(),
        }
        return profile

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None, limit: int = 50) -> dict:
        """Serve the controlled vocabularies to validate inputs and compute fees.

        Args:
            table: Reference table name.
            query: Substring filter on code or description.
            limit: Max rows to return.

        Returns:
            Dictionary with table rows, or an error for unknown table.
        """
        if not table or table not in self.config.reference_tables:
            valid = ", ".join([
                "application_types", "office_action_types", "filing_types", "appeal_states",
                "continuing_relations", "conveyance_types", "submission_methods",
                "prosecution_statuses", "entity_sizes", "fee_codes",
            ])
            return self._err(404, "Not Found",
                             f"Unknown reference table: {table}. Valid tables: {valid}.", "/reference")
        rows = self.config.reference_tables[table]
        if query:
            q = query.lower()
            rows = [r for r in rows if q in r.code.lower() or q in r.description.lower()]
        rows = rows[:max(0, limit)]
        return {
            "table": table,
            "totalRecords": len(rows),
            "records": [r.model_dump() for r in rows],
        }

    @tool
    def list_applications(self, status: Optional[str] = None, application_type: Optional[str] = None,
                          docket_number_contains: Optional[str] = None, due_before: Optional[str] = None,
                          overdue_only: bool = False, page_size: int = 10, page_token: Optional[str] = None) -> dict:
        """List the docket queue of applications with filters and pagination.

        Args:
            status: Filter by prosecution status.
            application_type: Filter by application type.
            docket_number_contains: Substring filter on docket number.
            due_before: Only applications with a next deadline before this date.
            overdue_only: Only applications with an overdue deadline.
            page_size: Records per page.
            page_token: Cursor for the next page.

        Returns:
            Paginated application records.
        """
        if page_token is not None:
            try:
                start = int(page_token)
            except ValueError:
                return self._err(400, "Bad Request", "Invalid page token.", "/applications")
        else:
            start = 0
        apps = list(self.config.applications.values())
        apps.sort(key=lambda a: a.application_number)
        filtered = []
        for app in apps:
            if status and app.prosecution_status != status:
                continue
            if application_type and app.application_type != application_type:
                continue
            if docket_number_contains and docket_number_contains not in app.internal_docket_number:
                continue
            nd = self._next_deadline(app)
            if due_before:
                if not nd or nd["dueDate"] > due_before:
                    continue
            if overdue_only:
                if not nd or nd["status"] != "overdue":
                    continue
            filtered.append((app, nd))
        total = len(filtered)
        page = filtered[start:start + page_size]
        records = []
        for app, nd in page:
            records.append({
                "applicationNumber": app.application_number,
                "applicationNumberText": app.application_number_text,
                "applicationType": app.application_type,
                "filingDate": app.filing_date,
                "titleOfInvention": app.title_of_invention,
                "prosecutionStatus": app.prosecution_status,
                "statusDescription": app.status_description,
                "applicationId": app.application_id,
                "nextDeadline": {"category": nd["category"], "dueDate": nd["dueDate"]} if nd else {"category": None, "dueDate": None},
            })
        return {
            "totalRecords": total,
            "startIndex": start,
            "pageSize": page_size,
            "records": records,
        }

    def _application_payload(self, app: Application) -> dict:
        app_id = app.application_id
        claims = [c for c in self.config.claims.values() if c.application_id == app_id]
        latest = max(claims, key=lambda c: c.version) if claims else None
        priority = self._claims_for(app_id)
        oas = self._office_actions_for(app_id)
        open_oas = [oa for oa in oas if oa.status in ("OPEN", "EXTENDED")]
        appeals = [a for a in self.config.appeals.values() if a.application_id == app_id]
        maintenance = [m for m in self.config.maintenance_obligations.values() if m.application_id == app_id]
        filings = [f for f in self.config.filings.values() if f.application_id == app_id]
        events = [e for e in self.config.file_wrapper.values() if e.application_id == app_id]
        deadlines = self._deadlines_for(app)
        return {
            "applicationId": app.application_id,
            "applicationNumber": app.application_number,
            "applicationNumberText": app.application_number_text,
            "applicationConfirmationNumber": app.confirmation_number,
            "applicationType": app.application_type,
            "filingDate": app.filing_date,
            "titleOfInvention": app.title_of_invention,
            "firstNamedInventor": app.first_named_inventor.model_dump(),
            "inventorList": app.inventor_list,
            "applicantsOwners": [ao.model_dump() for ao in app.applicants_owners],
            "customerNumber": self.config.practice_profile.customer_number,
            "docketNumber": app.internal_docket_number,
            "entitySizeStatus": app.entity_size_status,
            "prosecutionStatus": app.prosecution_status,
            "statusCode": app.status_code,
            "statusDescription": app.status_description,
            "statusDate": app.status_date,
            "earliestPriorityDate": app.earliest_priority_date,
            "parentApplications": app.parent_applications,
            "childApplications": app.child_applications,
            "foreignFilingLicense": app.foreign_filing_license,
            "claimSet": {
                "totalClaims": latest.total_claims if latest else 0,
                "independentClaims": latest.independent_claims if latest else 0,
                "version": latest.version if latest else 1,
            },
            "openOfficeActions": [oa.model_dump() for oa in open_oas],
            "priorityClaims": [pc.model_dump() for pc in priority],
            "appeal": appeals[0].model_dump() if appeals else None,
            "maintenanceObligations": [m.model_dump() for m in maintenance],
            "fileWrapper": [ev.model_dump() for ev in sorted(events, key=lambda e: e.event_date)],
            "deadlines": deadlines,
        }

    @tool
    def get_application(self, application_id: str) -> dict:
        """Return the full aggregate payload for one application.

        Args:
            application_id: Internal application id.

        Returns:
            Complete Application payload.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", f"/applications/{application_id}")
        return self._application_payload(app)

    @tool
    def create_application(self, application_type: str, title_of_invention: str, internal_docket_number: str,
                           filing_date: str, first_named_inventor: dict, inventor_list: list,
                           applicants_owners: list, entity_size_status: Optional[str] = None,
                           initial_claim_set: Optional[dict] = None, foreign_filing_license_required: bool = False,
                           parent_application_id: Optional[str] = None, relation: Optional[str] = None) -> dict:
        """Docket a new application, allocate a number, and optionally record priority.

        Args:
            application_type: utility|provisional|design|plant|national_stage|reissue.
            title_of_invention: Title.
            internal_docket_number: Docket number.
            filing_date: Filing date (ISO).
            first_named_inventor: Map {name, residence_country_code}.
            inventor_list: List of inventor names.
            applicants_owners: List of maps {name, type, country}.
            entity_size_status: LARGE|SMALL|MICRO.
            initial_claim_set: Map {total_claims, independent_claims}.
            foreign_filing_license_required: Whether a license is required.
            parent_application_id: Parent id for priority claim.
            relation: Relation to parent.

        Returns:
            The created application, or an error.
        """
        try:
            filing_d = _parse_date(filing_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid filing date: {filing_date}", "/applications")
        valid_types = {"utility", "provisional", "design", "plant", "national_stage", "reissue"}
        if application_type not in valid_types:
            return self._err(400, "Bad Request", f"Invalid application type: {application_type}", "/applications")
        entity = entity_size_status or self.config.practice_profile.entity_size_default
        if entity not in ("LARGE", "SMALL", "MICRO"):
            return self._err(400, "Bad Request", f"Invalid entity size: {entity}", "/applications")

        parent_claim = None
        if parent_application_id:
            parent = self._application(parent_application_id)
            if not parent:
                return self._err(409, "Conflict", f"Parent application {parent_application_id} not found.", "/applications")
            if parent.prosecution_status != "PENDING":
                return self._err(409, "Conflict",
                                 f"Cannot claim priority from {parent.prosecution_status} parent application {parent.application_number}.",
                                 "/applications")
            if not relation:
                return self._err(400, "Bad Request", "relation is required when a parent is given.", "/applications")
            valid_relations = {"nonprovisional_of_provisional", "continuation", "divisional", "continuation_in_part", "national_stage"}
            if relation not in valid_relations:
                return self._err(400, "Bad Request", f"Invalid relation: {relation}", "/applications")
            if relation == "nonprovisional_of_provisional" and parent.application_type != "provisional":
                return self._err(409, "Conflict", "nonprovisional_of_provisional requires a provisional parent.", "/applications")

        claims = {"total_claims": 20, "independent_claims": 3}
        if initial_claim_set:
            claims = initial_claim_set
        t = claims.get("total_claims")
        i = claims.get("independent_claims")
        if not isinstance(t, int) or t < 1 or not isinstance(i, int) or i < 1 or i > t:
            return self._err(400, "Bad Request", "Invalid initial claim set.", "/applications")

        # Validate nested request structures before any state write.
        if not isinstance(first_named_inventor, dict) or "name" not in first_named_inventor:
            return self._err(400, "Bad Request", "first_named_inventor must be a map with a 'name'.", "/applications")
        if not isinstance(inventor_list, list):
            return self._err(400, "Bad Request", "inventor_list must be a list.", "/applications")
        if not isinstance(applicants_owners, list):
            return self._err(400, "Bad Request", "applicants_owners must be a list.", "/applications")
        for _ao in applicants_owners:
            if not isinstance(_ao, dict) or "name" not in _ao:
                return self._err(400, "Bad Request", "Each applicant/owner must be a map with a 'name'.", "/applications")

        app_id = self._next_id("app_", "seq_application")
        app_number = self._next_app_number()
        app_number_text = f"{app_number[:2]}/{int(app_number[2:]):,}"
        confirmation = str((int(app_number) % 10000))

        earliest = filing_date
        if parent_application_id:
            parent = self._application(parent_application_id)
            if relation in ("continuation", "divisional"):
                earliest = parent.earliest_priority_date
            elif relation == "continuation_in_part":
                earliest = parent.earliest_priority_date
            elif relation == "nonprovisional_of_provisional":
                earliest = parent.filing_date
            else:
                earliest = filing_date

        app = self._new_application(
            app_id=app_id, app_number=app_number, app_number_text=app_number_text,
            confirmation=confirmation, app_type=application_type, docket=internal_docket_number,
            filing_date=filing_date, title=title_of_invention,
            inventor=first_named_inventor, inventors=inventor_list, applicants=applicants_owners,
            entity=entity, earliest=earliest, status_date=filing_date, parent=parent_application_id,
            license_required=foreign_filing_license_required,
        )
        claim_id = self._next_id("cs_", "seq_claim")
        self._new_claim_set(claim_id, app_id, total=t, independent=i, version=1, status="AS_FILED", amended_at=None)

        if parent_application_id:
            parent = self._application(parent_application_id)
            pc_id = self._next_id("pc_", "seq_priority")
            status = "RECORDED"
            lapsed = None
            priority_basis = parent.earliest_priority_date
            if relation == "nonprovisional_of_provisional":
                prov_filing = _parse_date(parent.filing_date)
                lapse = _add_months(prov_filing, 12)
                if _parse_date(filing_date) > lapse:
                    status = "LAPSED"
                    lapsed = "Provisionals lapse at 12 months; benefit claim lost"
                    earliest = filing_date
                    app.earliest_priority_date = earliest
                priority_basis = parent.filing_date
            pc = PriorityClaim(
                priority_claim_id=pc_id, application_id=app_id, claim_type="DOMESTIC_120",
                relation=relation, priority_application_number=parent.application_number,
                priority_filing_date=priority_basis,
                certified_copy_required=False, status=status, lapsed_reason=lapsed,
            )
            self.config.priority_claims[pc_id] = pc
            self.config.applications[app_id].earliest_priority_date = earliest

        self._append_event(app_id, filing_date, "ADCT", "Application filed and docketed",
                           "Correspondence", "APPLICANT")
        self._touch(app)
        return self._application_payload(app)

    @tool
    def claim_priority(self, application_id: str, claim_type: str, relation: str,
                       priority_application_number: str, priority_filing_date: str,
                       certified_copy_required: bool = False) -> dict:
        """Record a benefit/priority claim and set the derived earliest priority date.

        Args:
            application_id: Owning application id.
            claim_type: FOREIGN_119|DOMESTIC_120|PCT_NATIONAL_365.
            relation: Relation to the priority application.
            priority_application_number: Priority application number.
            priority_filing_date: Priority filing date.
            certified_copy_required: Whether a certified copy is required.

        Returns:
            The recorded PriorityClaim with updated earliest priority date.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", "/priority-claims")
        try:
            pf = _parse_date(priority_filing_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid priority filing date: {priority_filing_date}", "/priority-claims")
        valid_cl = {"FOREIGN_119", "DOMESTIC_120", "PCT_NATIONAL_365"}
        valid_rel = {"nonprovisional_of_provisional", "continuation", "divisional", "continuation_in_part", "national_stage"}
        if claim_type not in valid_cl or relation not in valid_rel:
            return self._err(400, "Bad Request", "Invalid claim type or relation.", "/priority-claims")

        status = "RECORDED"
        lapsed = None
        if relation == "nonprovisional_of_provisional":
            prov_filing = pf
            lapse = _add_months(prov_filing, 12)
            if _parse_date(app.filing_date) > lapse:
                status = "LAPSED"
                lapsed = "Provisional priority claim lapsing: more than 12 months elapsed since provisional filing"
            elif _parse_date(app.filing_date) < prov_filing:
                return self._err(400, "Bad Request", "Priority filing date cannot be after application filing date.", "/priority-claims")

        pc_id = self._next_id("pc_", "seq_priority")
        pc = PriorityClaim(
            priority_claim_id=pc_id, application_id=application_id, claim_type=claim_type,
            relation=relation, priority_application_number=priority_application_number,
            priority_filing_date=priority_filing_date, certified_copy_required=certified_copy_required,
            status=status, lapsed_reason=lapsed,
        )
        self.config.priority_claims[pc_id] = pc
        self._set_priority_date(app)
        self._touch(app)
        out = pc.model_dump()
        out["applicationNumber"] = app.application_number
        out["earliestPriorityDate"] = app.earliest_priority_date
        return out

    @tool
    def record_office_action(self, application_id: str, document_code: str, action_type: str,
                             mail_date: str, examiner: Optional[str] = None, rejections: Optional[list] = None,
                             restriction_requirement: Optional[dict] = None,
                             default_response_window_months: Optional[int] = None) -> dict:
        """Docket an examiner letter and open its response clock.

        Args:
            application_id: Owning application id.
            document_code: CTNF|CTFR|NTC.NONCOMPLIANT|REQ.RESTRICTION|EX.QAYLE|NTC.INCOMPLETE.
            action_type: The action type.
            mail_date: Day 0 of the response window.
            examiner: Examiner name.
            rejections: List of rejection maps.
            restriction_requirement: Restriction requirement map.
            default_response_window_months: Response window in months.

        Returns:
            The created OfficeAction.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", "/office-actions")
        if app.application_type == "provisional":
            return self._err(409, "Conflict", "Provisional applications are never examined.", "/office-actions")
        if app.prosecution_status != "PENDING":
            return self._err(409, "Conflict",
                             f"Application {app.application_number} is {app.prosecution_status} and cannot receive a new office action.",
                             "/office-actions")
        if document_code == "NTCAL":
            return self._err(400, "Bad Request", "NTCAL is handled by docket_allowance.", "/office-actions")
        try:
            mail = _parse_date(mail_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid mail date: {mail_date}", "/office-actions")

        valid_codes = {"CTNF", "CTFR", "NTC.NONCOMPLIANT", "REQ.RESTRICTION", "EX.QAYLE", "NTC.INCOMPLETE"}
        if document_code not in valid_codes:
            return self._err(400, "Bad Request", f"Invalid document code: {document_code}", "/office-actions")
        if document_code == "REQ.RESTRICTION" and not restriction_requirement:
            return self._err(400, "Bad Request", "restriction_requirement required for REQ.RESTRICTION.", "/office-actions")

        # default window per action type
        window = default_response_window_months
        if window is None:
            window = 3 if document_code in ("CTNF", "CTFR") else 2
        if window < 1 or window > 6:
            return self._err(400, "Bad Request", "Response window must be 1-6 months.", "/office-actions")
        max_months = self.config.practice_profile.policy_windows.officeActionMaxMonths
        response_due = _add_months(mail, window)
        extended_due = _add_months(mail, max_months)

        if rejections is not None and not isinstance(rejections, list):
            return self._err(400, "Bad Request", "rejections must be a list.", "/office-actions")
        rej_models = []
        for rj in (rejections or []):
            if not isinstance(rj, dict):
                return self._err(400, "Bad Request", "Each rejection must be a map.", "/office-actions")
            rej_models.append(Rejection(ground=rj.get("ground", ""), cited_references=rj.get("cited_references", [])))
        oa_id = self._next_id("oa_", "seq_office")
        restriction = None
        if restriction_requirement:
            restriction = RestrictionRequirement(
                groups=restriction_requirement.get("groups", []),
                election_due_date=restriction_requirement.get("election_due_date", ""),
            )
        oa = OfficeAction(
            office_action_id=oa_id, application_id=application_id, document_code=document_code,
            action_type=action_type, mail_date=mail_date, default_response_window_months=window,
            response_due_date=response_due.isoformat(), extended_due_date=extended_due.isoformat(),
            extension_months_used=0, examiner=examiner or "", rejections=rej_models,
            restriction_requirement=restriction, status="OPEN",
        )
        self.config.office_actions[oa_id] = oa
        # status changes
        if action_type == "final_rejection":
            app.status_description = "FINAL REJECTION"
            app.status_code = "CTFR"
            app.status_date = mail_date
        else:
            app.status_description = "AWAITING EXAMINER"
            app.status_code = "PG05"
            app.status_date = mail_date
        self._append_event(application_id, mail_date, document_code, _oa_description(document_code),
                           "Office Actions", "EXAMINER")
        self._touch(app)
        out = oa.model_dump()
        out["applicationNumber"] = app.application_number
        out["documentDescription"] = _oa_description(document_code)
        return out

    @tool
    def list_office_actions(self, application_id: str, status: Optional[str] = None,
                            awaiting_response_only: bool = False) -> dict:
        """List office actions for an application.

        Args:
            application_id: Owning application id.
            status: Filter by OPEN|EXTENDED|RESPONDED|STALE.
            awaiting_response_only: Only actions in OPEN or EXTENDED status.

        Returns:
            Office actions for the application.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", "/office-actions")
        oas = self._office_actions_for(application_id)
        if status:
            oas = [oa for oa in oas if oa.status == status]
        if awaiting_response_only:
            oas = [oa for oa in oas if oa.status in ("OPEN", "EXTENDED")]
        oas.sort(key=lambda oa: oa.mail_date)
        if not oas:
            return self._err(404, "Not Found", f"No office actions found for application {app.application_number}.", "/office-actions")
        return {
            "applicationNumber": app.application_number,
            "totalRecords": len(oas),
            "officeActions": [oa.model_dump() for oa in oas],
        }

    @tool
    def file_office_action_response(self, office_action_id: str, filed_date: str, submission_method: str,
                                    amended_claim_set: Optional[dict] = None, references_to_ids: Optional[list] = None,
                                    fee_codes: Optional[list] = None) -> dict:
        """Transmit the response, discharge the clock, and append ledger/wrapper records.

        Args:
            office_action_id: Office action id to respond to.
            filed_date: Filing date of the response.
            submission_method: PATENT_CENTER|EFS_WEB|PAPER.
            amended_claim_set: Map {total_claims, independent_claims}.
            references_to_ids: IDS citations.
            fee_codes: Fee schedule codes.

        Returns:
            The created FilingRecord, or an error.
        """
        oa = self.config.office_actions.get(office_action_id)
        if not oa:
            return self._err(404, "Not Found", f"Office action {office_action_id} not found.", "/filings")
        if oa.status not in ("OPEN", "EXTENDED"):
            return self._err(409, "Conflict", f"Office action {office_action_id} is already {oa.status}.", "/filings")
        try:
            fd = _parse_date(filed_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid filed date: {filed_date}", "/filings")
        extended = _parse_date(oa.extended_due_date)
        if fd > extended:
            return self._err(409, "Conflict",
                             f"Office action {office_action_id} response is overdue (due {oa.extended_due_date}).",
                             "/filings")
        if fee_codes is not None and not isinstance(fee_codes, list):
            return self._err(400, "Bad Request", "fee_codes must be a list.", "/filings")
        if references_to_ids is not None and not isinstance(references_to_ids, list):
            return self._err(400, "Bad Request", "references_to_ids must be a list.", "/filings")
        app = self._application(oa.application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {oa.application_id} not found.", "/filings")

        entity = app.entity_size_status
        fee_total = {"amount": 0, "currency": "USD"}
        for code in (fee_codes or []):
            fee_total["amount"] = float(fee_total["amount"]) + self._fee_amount(code, entity)

        amended_snapshot = None
        if amended_claim_set:
            t = amended_claim_set.get("total_claims")
            i = amended_claim_set.get("independent_claims")
            if not isinstance(t, int) or t < 1 or not isinstance(i, int) or i < 1 or i > t:
                return self._err(400, "Bad Request", "Invalid amended claim set.", "/filings")
            current = max((c for c in self.config.claims.values() if c.application_id == app.application_id),
                          key=lambda c: c.version, default=None)
            if current:
                new_ver = current.version + 1
                new_id = self._next_id("cs_", "seq_claim")
                self._new_claim_set(new_id, app.application_id, total=t, independent=i,
                                    version=new_ver, status="AMENDED", amended_at=filed_date)
            amended_snapshot = {"total_claims": t, "independent_claims": i}
            # excess fees
            if t > 20:
                fee_total["amount"] = float(fee_total["amount"]) + self._fee_amount("EXCESS_CLAIM_PER_CLAIM", entity) * (t - 20)
            if i > 3:
                fee_total["amount"] = float(fee_total["amount"]) + self._fee_amount("INDEPENDENT_CLAIM_OVER3", entity) * (i - 3)

        fr = self._record_filing(
            app.application_id, "OFFICE_ACTION_RESPONSE", filed_date, fee_codes or [],
            submission_method, amended_claim_status=amended_snapshot,
            references=references_to_ids, fee_total=fee_total,
            document_codes=[oa.document_code],
        )
        oa.status = "RESPONDED"
        oa.response_filed_id = fr.filing_id
        oa.response_received_date = filed_date
        if app.prosecution_status == "PENDING":
            app.status_description = "AWAITING EXAMINER"
            app.status_code = "PG05"
            app.status_date = filed_date
        self._append_event(app.application_id, filed_date, "RESPONSE", "Response to office action filed",
                           "Correspondence", "APPLICANT", filing_id=fr.filing_id)
        self._touch(app)
        out = fr.model_dump()
        out["applicationNumber"] = app.application_number
        out["officeActionId"] = office_action_id
        return out

    @tool
    def extend_response_period(self, office_action_id: str, requested_date: str, extension_fee: Optional[dict] = None) -> dict:
        """Grant per-month extensions under 37 CFR 1.136(a) up to the 6-month cap.

        Args:
            office_action_id: Office action id to extend.
            requested_date: Date the response is postponed to.
            extension_fee: Map {fee_code, amount, currency}.

        Returns:
            The updated OfficeAction, or an error.
        """
        oa = self.config.office_actions.get(office_action_id)
        if not oa:
            return self._err(404, "Not Found", f"Office action {office_action_id} not found.", "/office-actions")
        if oa.status not in ("OPEN", "EXTENDED"):
            return self._err(409, "Conflict", f"Office action {office_action_id} is {oa.status}.", "/office-actions")
        try:
            req = _parse_date(requested_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid requested date: {requested_date}", "/office-actions")
        max_due = _parse_date(oa.extended_due_date)
        if req > max_due:
            return self._err(409, "Conflict",
                             f"Cannot extend beyond the 6-month statutory cap ({oa.extended_due_date}).",
                             "/office-actions/")
        used = oa.extension_months_used
        max_months = self.config.practice_profile.policy_windows.officeActionMaxMonths
        if used >= max_months:
            return self._err(409, "Conflict", "Already at the maximum extension.", "/office-actions")
        # extension_months_used counts months of extension beyond the default response window
        default_window = oa.default_response_window_months
        base = _parse_date(oa.mail_date)
        current_due = _add_months(base, default_window + used)
        if req <= current_due:
            return self._err(409, "Conflict", "Requested date does not require an extension.", "/office-actions")
        # smallest total months of extension s.t. mail + default_window + extra >= req, capped at 6
        extra = used
        while _add_months(base, default_window + extra) < req and extra < max_months:
            extra += 1
        if _add_months(base, default_window + extra) < req:
            return self._err(409, "Conflict",
                             f"Cannot extend beyond the 6-month statutory cap ({oa.extended_due_date}).", "/office-actions")
        if extra == used:
            return self._err(409, "Conflict", "Requested date does not require an extension.", "/office-actions")
        oa.extension_months_used = extra
        oa.status = "EXTENDED"
        # extension fee from schedule, escalating by total months used
        ext_fee_code = _extension_fee_code(extra)
        amount = extension_fee.get("amount") if extension_fee else None
        if amount is None:
            amount = self._fee_amount(ext_fee_code, self._application(oa.application_id).entity_size_status)
        out = oa.model_dump()
        out["applicationNumber"] = self._application(oa.application_id).application_number
        out["extensionFee"] = {"amount": float(amount), "currency": "USD"}
        return out

    @tool
    def file_continuation(self, parent_application_id: str, kind: str, title_of_invention: str, filing_date: str) -> dict:
        """Open a child nonprovisional while the parent is pending.

        Args:
            parent_application_id: Parent application id.
            kind: continuation|divisional|continuation_in_part.
            title_of_invention: Title of the child.
            filing_date: Filing date of the child.

        Returns:
            The created child application, or an error.
        """
        parent = self._application(parent_application_id)
        if not parent:
            return self._err(404, "Not Found", f"Parent application {parent_application_id} not found.", "/continuations")
        if parent.prosecution_status != "PENDING":
            return self._err(409, "Conflict",
                             f"Parent application {parent.application_number} is {parent.prosecution_status}; continuation cannot be filed.",
                             "/continuations")
        if kind not in ("continuation", "divisional", "continuation_in_part"):
            return self._err(400, "Bad Request", f"Invalid continuation kind: {kind}", "/continuations")
        try:
            fd = _parse_date(filing_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid filing date: {filing_date}", "/continuations")
        if kind == "divisional":
            has_restriction = any(
                oa.document_code == "REQ.RESTRICTION" for oa in self._office_actions_for(parent_application_id)
            )
            if not has_restriction:
                return self._err(409, "Conflict",
                                 "A divisional requires a prior restriction requirement on the parent.",
                                 "/continuations")

        title = title_of_invention
        if kind == "continuation":
            title = title
        app_id = self._next_id("app_", "seq_application")
        app_number = self._next_app_number()
        app_number_text = f"{app_number[:2]}/{int(app_number[2:]):,}"
        confirmation = str(int(app_number) % 10000)
        earliest = parent.earliest_priority_date

        app = self._new_application(
            app_id=app_id, app_number=app_number, app_number_text=app_number_text,
            confirmation=confirmation, app_type="utility", docket=parent.internal_docket_number + "C",
            filing_date=filing_date, title=title, inventor=parent.first_named_inventor.model_dump(),
            inventors=parent.inventor_list, applicants=[ao.model_dump() for ao in parent.applicants_owners],
            entity=parent.entity_size_status, earliest=earliest, status_date=filing_date,
            parent=parent_application_id,
        )
        claim_id = self._next_id("cs_", "seq_claim")
        self._new_claim_set(claim_id, app_id, total=20, independent=3, version=1, status="AS_FILED")
        pc_id = self._next_id("pc_", "seq_priority")
        pc = PriorityClaim(
            priority_claim_id=pc_id, application_id=app_id, claim_type="DOMESTIC_120",
            relation=kind, priority_application_number=parent.application_number,
            priority_filing_date=parent.earliest_priority_date, certified_copy_required=False,
            status="RECORDED",
        )
        self.config.priority_claims[pc_id] = pc
        self._set_priority_date(app)
        self._append_event(app_id, filing_date, "RETR.CONT", f"{kind.replace('_', ' ').title()} of parent", "Correspondence", "APPLICANT")
        self._touch(app)
        out = self._application_payload(app)
        out.update({
            "applicationNumber": app.application_number,
            "applicationNumberText": app.application_number_text,
            "applicationType": app.application_type,
            "filingDate": app.filing_date,
            "titleOfInvention": app.title_of_invention,
            "prosecutionStatus": app.prosecution_status,
            "parentApplications": app.parent_applications,
            "priorityClaims": [pc.model_dump()],
        })
        return out

    @tool
    def file_rce(self, application_id: str, filed_date: str, submission: str,
                 fee_codes: Optional[list] = None, amended_claim_set: Optional[dict] = None) -> dict:
        """File a Request for Continued Examination under section 1.114.

        Args:
            application_id: Owning application id.
            filed_date: Filing date of the RCE.
            submission: Amendment or argument.
            fee_codes: Fee codes (must include RCE).
            amended_claim_set: Map {total_claims, independent_claims}.

        Returns:
            The created FilingRecord, or an error.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", "/rce")
        if app.prosecution_status not in ("PENDING", "ALLOWED"):
            return self._err(409, "Conflict",
                             f"Application {app.application_number} is {app.prosecution_status}; RCE cannot be filed.",
                             "/rce")
        if app.prosecution_status == "ALLOWED" and app.issue_fee_paid_date:
            return self._err(409, "Conflict",
                             f"Application {app.application_number} is ALLOWED and cannot receive a Request for Continued Examination after the issue fee has been paid.",
                             "/rce")
        fr_oa = self._final_rejection(application_id)
        if not fr_oa:
            return self._err(409, "Conflict",
                             f"No final rejection on application {app.application_number}; RCE requires a final rejection.",
                             "/rce")
        try:
            fd = _parse_date(filed_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid filed date: {filed_date}", "/rce")
        if fd > _parse_date(fr_oa.extended_due_date):
            return self._err(409, "Conflict",
                             f"RCE must be filed within the 6-month response window (until {fr_oa.extended_due_date}).",
                             "/rce")
        if not submission:
            return self._err(400, "Bad Request", "RCE requires a submission (amendment or argument).", "/rce")
        if fee_codes is not None and not isinstance(fee_codes, list):
            return self._err(400, "Bad Request", "fee_codes must be a list.", "/rce")

        entity = app.entity_size_status
        codes = fee_codes or ["RCE"]
        fee_total = {"amount": 0, "currency": "USD"}
        for code in codes:
            fee_total["amount"] = float(fee_total["amount"]) + self._fee_amount(code, entity)

        amended_snapshot = None
        if amended_claim_set:
            t = amended_claim_set.get("total_claims")
            i = amended_claim_set.get("independent_claims")
            if not isinstance(t, int) or t < 1 or not isinstance(i, int) or i < 1 or i > t:
                return self._err(400, "Bad Request", "Invalid amended claim set.", "/rce")
            current = max((c for c in self.config.claims.values() if c.application_id == application_id),
                          key=lambda c: c.version, default=None)
            if current:
                new_id = self._next_id("cs_", "seq_claim")
                self._new_claim_set(new_id, application_id, total=t, independent=i,
                                    version=current.version + 1, status="AMENDED", amended_at=filed_date)
            amended_snapshot = {"total_claims": t, "independent_claims": i}

        fr = self._record_filing(application_id, "REQUEST_FOR_CONTINUED_EXAMINATION", filed_date,
                                 codes, "PATENT_CENTER", amended_claim_status=amended_snapshot,
                                 fee_total=fee_total, document_codes=["RCE"])
        fr_oa.status = "RESPONDED"
        fr_oa.response_filed_id = fr.filing_id
        fr_oa.response_received_date = filed_date
        app.prosecution_status = "PENDING"
        app.status_code = "PG05"
        app.status_description = "PENDING"
        app.status_date = filed_date
        self._append_event(application_id, filed_date, "RCE", "Request for Continued Examination filed",
                           "Correspondence", "APPLICANT", filing_id=fr.filing_id)
        self._touch(app)
        out = fr.model_dump()
        out["applicationNumber"] = app.application_number
        out["prosecutionStatus"] = app.prosecution_status
        return out

    @tool
    def docket_allowance(self, application_id: str, notice_date: str, issue_fee: Optional[dict] = None) -> dict:
        """Record the Notice of Allowance and open the 3-month issue-fee clock.

        Args:
            application_id: Owning application id.
            notice_date: Date of the Notice of Allowance.
            issue_fee: Map {fee_code, amount, currency}.

        Returns:
            The NTCAL OfficeAction, or an error.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", "/allowance")
        if app.application_type == "provisional":
            return self._err(409, "Conflict", "Provisional applications are never examined.", "/allowance")
        if app.prosecution_status == "ALLOWED":
            return self._err(409, "Conflict", f"Application {app.application_number} is already ALLOWED.", "/allowance")
        if app.prosecution_status != "PENDING":
            return self._err(409, "Conflict",
                             f"Application {app.application_number} is {app.prosecution_status} and cannot be allowed.",
                             "/allowance")
        try:
            nd = _parse_date(notice_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid notice date: {notice_date}", "/allowance")
        due = _add_months(nd, self.config.practice_profile.policy_windows.issueFeeMonths)

        oa_id = self._next_id("oa_", "seq_office")
        oa = OfficeAction(
            office_action_id=oa_id, application_id=application_id, document_code="NTCAL",
            action_type="notice_of_allowance", mail_date=notice_date, default_response_window_months=3,
            response_due_date=due.isoformat(), extended_due_date=due.isoformat(),
            extension_months_used=0, examiner="", rejections=[], status="OPEN",
        )
        self.config.office_actions[oa_id] = oa
        app.prosecution_status = "ALLOWED"
        app.status_code = "NTCAL"
        app.status_description = "NOTICE OF ALLOWANCE MAILED"
        app.status_date = notice_date
        app.allowance_notice_date = notice_date
        app.issue_fee_due = due.isoformat()
        self._append_event(application_id, notice_date, "NTCAL", "Notice of Allowance",
                           "Office Actions", "EXAMINER")
        self._touch(app)
        out = oa.model_dump()
        out["applicationNumber"] = app.application_number
        out["documentDescription"] = "Notice of Allowance"
        out["prosecutionStatus"] = "ALLOWED"
        out["allowanceNoticeDate"] = notice_date
        out["issueFeeDue"] = due.isoformat()
        return out

    @tool
    def pay_issue_fee(self, application_id: str, filed_date: str, fee_total: dict, submission_method: str) -> dict:
        """Pay the issue fee within 3 months, discharging the clock.

        Args:
            application_id: Owning application id.
            filed_date: Date of payment.
            fee_total: Map {amount, currency}.
            submission_method: PATENT_CENTER|EFS_WEB|PAPER.

        Returns:
            The FilingRecord, or an error.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", "/issue-fee")
        if app.prosecution_status != "ALLOWED":
            return self._err(409, "Conflict",
                             f"Application {app.application_number} is not ALLOWED; cannot pay issue fee.",
                             "/issue-fee")
        if app.issue_fee_paid_date:
            return self._err(409, "Conflict", "Issue fee already paid.", "/issue-fee")
        if not app.issue_fee_due:
            return self._err(409, "Conflict", "No issue-fee clock open on this application.", "/issue-fee")
        try:
            fd = _parse_date(filed_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid filed date: {filed_date}", "/issue-fee")
        if fd > _parse_date(app.issue_fee_due):
            return self._err(409, "Conflict",
                             f"Issue fee overdue (due {app.issue_fee_due}); use abandonment path.",
                             "/issue-fee")

        amount = fee_total.get("amount", 0)
        fr = self._record_filing(application_id, "ISSUE_FEE_PAYMENT", filed_date, ["ISSUE_FEE"],
                                 submission_method, fee_total={"amount": float(amount), "currency": fee_total.get("currency", "USD")},
                                 document_codes=["NTCAL"])
        oa = self._active_office_action(application_id)
        if oa and oa.document_code == "NTCAL":
            oa.status = "RESPONDED"
            oa.response_filed_id = fr.filing_id
            oa.response_received_date = filed_date
        app.issue_fee_paid_date = filed_date
        app.prosecution_status = "PATENTED"
        app.status_code = "PAT"
        app.status_description = "PATENTED CASE"
        app.status_date = filed_date
        self._append_event(application_id, filed_date, "ISSUE.FEE.PAY", "Issue fee paid",
                           "Correspondence", "APPLICANT", filing_id=fr.filing_id)
        self._touch(app)
        out = fr.model_dump()
        out["applicationNumber"] = app.application_number
        out["prosecutionStatus"] = "PATENTED"
        return out

    @tool
    def record_issuance(self, application_id: str, patent_number: str, issue_date: str,
                        patent_term_adjustment_days: int = 0) -> dict:
        """Issue the patent and create the three MaintenanceObligations.

        Args:
            application_id: Owning application id.
            patent_number: Patent number.
            issue_date: Issue date.
            patent_term_adjustment_days: Section 154(b) PTA in days.

        Returns:
            The patent and maintenance obligations, or an error.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", "/issuance")
        if app.prosecution_status != "PATENTED" or not app.issue_fee_paid_date:
            return self._err(409, "Conflict",
                             f"Issue fee not paid for application {app.application_number}; cannot record issuance.",
                             "/issuance")
        if app.patent_number:
            return self._err(409, "Conflict", f"Application {app.application_number} already issued as {app.patent_number}.", "/issuance")
        try:
            idate = _parse_date(issue_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid issue date: {issue_date}", "/issuance")

        app.patent_number = patent_number
        app.issue_date = issue_date
        app.patent_term_adjustment_days = patent_term_adjustment_days
        # deemed expiration = earliest priority + 20 years + PTA days
        base = _parse_date(app.earliest_priority_date)
        exp = _add_years(base, 20)
        exp = _add_days(exp, patent_term_adjustment_days)
        app.deemed_expiration_date = exp.isoformat()
        entity = app.entity_size_status

        mnts = []
        for stage, years in (("FEE_1", 3.5), ("FEE_2", 7.5), ("FEE_3", 11.5)):
            mnt_id = self._next_id("mnt_", "seq_maintenance")
            due = _add_months(idate, int(years * 12))
            window_opens = _add_months(due, -6)
            grace_end = _add_months(due, 6)
            base_fee_code = {"FEE_1": "MAINTENANCE_1", "FEE_2": "MAINTENANCE_2", "FEE_3": "MAINTENANCE_3"}[stage]
            base_amount = self._fee_amount(base_fee_code, entity)
            surcharge_amount = self._fee_amount("MAINTENANCE_SURCHARGE", entity)
            m = MaintenanceObligation(
                maintenance_id=mnt_id, patent_number=patent_number, application_id=application_id,
                stage=stage, fee_due_date=due.isoformat(), fee_window_opens=window_opens.isoformat(),
                grace_period_end=grace_end.isoformat(),
                base_fee={"amount": base_amount, "currency": "USD"},
                grace_surcharge={"amount": surcharge_amount, "currency": "USD"},
                status="OPEN",
            )
            self.config.maintenance_obligations[mnt_id] = m
            mnts.append(m)

        self._append_event(application_id, issue_date, "PAT.ISS", f"Patent {patent_number} issued",
                           "Correspondence", "APPLICANT")
        self._touch(app)
        out = {
            "applicationNumber": app.application_number,
            "patentNumber": patent_number,
            "issueDate": issue_date,
            "patentTermAdjustmentDays": patent_term_adjustment_days,
            "deemedExpirationDate": app.deemed_expiration_date,
            "prosecutionStatus": "PATENTED",
            "maintenanceObligations": [
                {"maintenanceId": m.maintenance_id, "stage": m.stage, "feeDueDate": m.fee_due_date,
                 "feeWindowOpens": m.fee_window_opens, "gracePeriodEnd": m.grace_period_end, "status": m.status}
                for m in mnts
            ],
        }
        return out

    @tool
    def file_notice_of_appeal(self, application_id: str, filed_date: str, fee_total: dict) -> dict:
        """File a Notice of Appeal and open the AppealProceeding.

        Args:
            application_id: Owning application id.
            filed_date: Date of notice of appeal.
            fee_total: Map {amount, currency}.

        Returns:
            The created AppealProceeding, or an error.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", "/appeals")
        fr_oa = self._final_rejection(application_id)
        if not fr_oa:
            return self._err(409, "Conflict",
                             f"No final rejection on application {app.application_number}; appeal cannot be filed.",
                             "/appeals")
        if fr_oa.status == "RESPONDED":
            return self._err(409, "Conflict", "The final rejection has already been discharged.", "/appeals")
        try:
            fd = _parse_date(filed_date)
            mail = _parse_date(fr_oa.mail_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid filed date: {filed_date}", "/appeals")
        # within 3 months of final rejection (or 6 with extension)
        notice_due = _add_months(mail, 3)
        ext_due = _add_months(mail, 6)
        if fd > ext_due:
            return self._err(409, "Conflict",
                             f"Notice of appeal must be filed within 6 months of the final rejection (until {ext_due.isoformat()}).",
                             "/appeals")
        if any(a for a in self.config.appeals.values() if a.application_id == application_id):
            return self._err(409, "Conflict", f"Appeal already pending for application {app.application_number}.", "/appeals")

        entity = app.entity_size_status
        amount = fee_total.get("amount", self._fee_amount("NOTICE_OF_APPEAL", entity) + self._fee_amount("APPEAL_FORWARDING", entity))
        fr = self._record_filing(application_id, "NOTICE_OF_APPEAL", filed_date,
                                 ["NOTICE_OF_APPEAL", "APPEAL_FORWARDING"], "PATENT_CENTER",
                                 fee_total={"amount": float(amount), "currency": "USD"},
                                 document_codes=["NOA"])
        fr_oa.status = "RESPONDED"
        fr_oa.response_filed_id = fr.filing_id
        fr_oa.response_received_date = filed_date

        appeal_id = self._next_id("ap_", "seq_appeal")
        brief_due = _add_months(fd, 2)
        proceeding = f"APPEAL {fd.year}-{fd.year % 100:02d}{(int(app.application_number) % 100000):04d}"
        appeal = AppealProceeding(
            appeal_id=appeal_id, application_id=application_id, proceeding_number=proceeding,
            status="BRIEF_DUE", notice_of_appeal_date=filed_date, appeal_brief_due_date=brief_due.isoformat(),
        )
        self.config.appeals[appeal_id] = appeal
        self._append_event(application_id, filed_date, "NOA", "Notice of Appeal filed",
                           "Appeal", "APPLICANT", filing_id=fr.filing_id)
        self._touch(app)
        out = appeal.model_dump()
        out["applicationNumber"] = app.application_number
        return out

    @tool
    def file_appeal_brief(self, appeal_id: str, filed_date: str, arguments: Optional[str] = None,
                          fee_total: Optional[dict] = None) -> dict:
        """File the appeal brief within 2 months of docketing.

        Args:
            appeal_id: Appeal proceeding id.
            filed_date: Date of brief filing.
            arguments: Brief arguments.
            fee_total: Map {amount, currency}.

        Returns:
            The FilingRecord, or an error.
        """
        appeal = self.config.appeals.get(appeal_id)
        if not appeal:
            return self._err(404, "Not Found", f"Appeal {appeal_id} not found.", "/appeals")
        if appeal.status != "BRIEF_DUE":
            return self._err(409, "Conflict", f"Appeal {appeal_id} is not in BRIEF_DUE status.", "/appeals")
        try:
            fd = _parse_date(filed_date)
            due = _parse_date(appeal.appeal_brief_due_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid filed date: {filed_date}", "/appeals")
        if fd > due:
            return self._err(409, "Conflict",
                             f"Appeal brief for {appeal_id} is overdue (due {appeal.appeal_brief_due_date}); no extension remaining.",
                             "/appeals")
        amount = fee_total.get("amount", 0) if fee_total else 0
        fr = self._record_filing(appeal.application_id, "APPEAL_BRIEF", filed_date, [],
                                 "PATENT_CENTER", fee_total={"amount": float(amount), "currency": "USD"},
                                 document_codes=["APP.BRIEF"])
        appeal.status = "BRIEF_FILED"
        appeal.appeal_brief_filed_date = filed_date
        self._append_event(appeal.application_id, filed_date, "APP.BRIEF", "Appeal brief filed",
                           "Appeal", "APPLICANT", filing_id=fr.filing_id)
        out = fr.model_dump()
        out["appealId"] = appeal_id
        out["proceedingNumber"] = appeal.proceeding_number
        out["appealStatus"] = "BRIEF_FILED"
        out["arguments"] = arguments
        return out

    @tool
    def record_examiner_answer(self, appeal_id: str, answer_date: str, new_grounds: bool = False) -> dict:
        """Record the examiner's answer and open the reply-brief clock.

        Args:
            appeal_id: Appeal proceeding id.
            answer_date: Date of the examiner's answer.
            new_grounds: Whether the answer raises new grounds.

        Returns:
            The updated AppealProceeding, or an error.
        """
        appeal = self.config.appeals.get(appeal_id)
        if not appeal:
            return self._err(404, "Not Found", f"Appeal {appeal_id} not found.", "/appeals")
        if appeal.status != "BRIEF_FILED":
            return self._err(409, "Conflict", f"Appeal {appeal_id} is not in BRIEF_FILED status; cannot record examiner's answer.", "/appeals")
        try:
            ad = _parse_date(answer_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid answer date: {answer_date}", "/appeals")
        reply_due = _add_months(ad, 2)
        appeal.status = "REPLY_BRIEF_DUE"
        appeal.examiner_answer_date = answer_date
        appeal.reply_brief_due_date = reply_due.isoformat()
        appeal.new_grounds = new_grounds
        self._append_event(appeal.application_id, answer_date, "EXAM.ANSWER", "Examiner's answer received",
                           "Appeal", "EXAMINER")
        self._touch(self._application(appeal.application_id))
        out = appeal.model_dump()
        out["proceedingNumber"] = appeal.proceeding_number
        out["examinerAnswerDate"] = answer_date
        out["replyBriefDueDate"] = reply_due.isoformat()
        out["status"] = "REPLY_BRIEF_DUE"
        out["newGrounds"] = new_grounds
        return out

    @tool
    def file_reply_brief(self, appeal_id: str, filed_date: str, arguments: Optional[str] = None) -> dict:
        """File the reply brief within 2 months, leaving the matter with the Board.

        Args:
            appeal_id: Appeal proceeding id.
            filed_date: Date of reply brief filing.
            arguments: Reply arguments.

        Returns:
            The FilingRecord, or an error.
        """
        appeal = self.config.appeals.get(appeal_id)
        if not appeal:
            return self._err(404, "Not Found", f"Appeal {appeal_id} not found.", "/appeals")
        if appeal.status != "REPLY_BRIEF_DUE":
            return self._err(409, "Conflict", f"Appeal {appeal_id} is not in REPLY_BRIEF_DUE status.", "/appeals")
        try:
            fd = _parse_date(filed_date)
            due = _parse_date(appeal.reply_brief_due_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid filed date: {filed_date}", "/appeals")
        if fd > due:
            return self._err(409, "Conflict",
                             f"Reply brief for {appeal_id} is overdue (due {appeal.reply_brief_due_date}).",
                             "/appeals")
        fr = self._record_filing(appeal.application_id, "REPLY_BRIEF", filed_date, [],
                                 "PATENT_CENTER", fee_total={"amount": 0, "currency": "USD"},
                                 document_codes=["REPLY.BRIEF"])
        appeal.status = "READY_FOR_BOARD"
        appeal.reply_brief_filed_date = filed_date
        self._append_event(appeal.application_id, filed_date, "REPLY.BRIEF", "Reply brief filed",
                           "Appeal", "APPLICANT", filing_id=fr.filing_id)
        self._touch(self._application(appeal.application_id))
        out = fr.model_dump()
        out["appealId"] = appeal_id
        out["proceedingNumber"] = appeal.proceeding_number
        out["appealStatus"] = "READY_FOR_BOARD"
        return out

    @tool
    def abandon_application(self, application_id: str, abandonment_date: str, reason: str,
                            express_filing: bool = False) -> dict:
        """Abandon pending prosecution and cancel open clocks.

        Args:
            application_id: Owning application id.
            abandonment_date: Date of abandonment.
            reason: express|failure_to_respond.
            express_filing: Whether express abandonment was filed.

        Returns:
            The abandoned application, or an error.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", "/abandonments")
        if app.prosecution_status in ("PATENTED", "ABANDONED", "EXPIRED"):
            return self._err(409, "Conflict",
                             f"Application {app.application_number} is {app.prosecution_status} and cannot be abandoned.",
                             "/abandonments")
        if reason not in ("express", "failure_to_respond"):
            return self._err(400, "Bad Request", f"Invalid abandonment reason: {reason}", "/abandonments")
        if reason == "express" and not express_filing:
            return self._err(400, "Bad Request", "express_filing must be true for express abandonment.", "/abandonments")
        if reason == "failure_to_respond":
            expr = False
        else:
            expr = True
        try:
            ab = _parse_date(abandonment_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid abandonment date: {abandonment_date}", "/abandonments")

        cancelled = []
        for oa in self._office_actions_for(application_id):
            if oa.status in ("OPEN", "EXTENDED"):
                oa.status = "STALE"
                cancelled.append({"officeActionId": oa.office_action_id, "status": "STALE"})

        app.prosecution_status = "ABANDONED"
        app.abandonment_date = abandonment_date
        if reason == "express":
            app.status_code = "ABAN.EXPRESS"
            app.status_description = "ABANDONED (EXPRESS)"
        else:
            app.status_code = "ABAN.FTRESP"
            app.status_description = "ABANDONED (FAILURE TO RESPOND)"
        app.status_date = abandonment_date
        self._append_event(application_id, abandonment_date, "ABAN", "Application abandoned",
                           "Correspondence", "APPLICANT")
        self._touch(app)
        out = {
            "applicationNumber": app.application_number,
            "prosecutionStatus": "ABANDONED",
            "statusCode": app.status_code,
            "statusDescription": app.status_description,
            "abandonmentDate": abandonment_date,
            "cancelledOfficeActions": cancelled,
            "continuationEligible": False,
        }
        return out

    @tool
    def record_assignment(self, application_id: str, conveyance_type: str, execution_date: str,
                          assignors: list, assignees: list, property_numbers: Optional[list] = None) -> dict:
        """Record a conveyance, allocate a reel/frame, and update ownership.

        Args:
            application_id: Application being assigned.
            conveyance_type: Conveyance type.
            execution_date: Execution date.
            assignors: Assignor names.
            assignees: Assignee names.
            property_numbers: Applications/patents covered.

        Returns:
            The AssignmentRecord, or an error.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", "/assignments")
        try:
            ed = _parse_date(execution_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid execution date: {execution_date}", "/assignments")
        valid_conv = {"assignment/transfer of full interest", "assignment of Part interest",
                      "security agreement", "license", "name change/correction", "government interest"}
        if conveyance_type not in valid_conv:
            return self._err(400, "Bad Request", f"Invalid conveyance type: {conveyance_type}", "/assignments")
        if not isinstance(assignees, list) or not assignees:
            return self._err(400, "Bad Request", "assignees must be a non-empty list.", "/assignments")
        if not isinstance(assignors, list):
            return self._err(400, "Bad Request", "assignors must be a list.", "/assignments")
        if property_numbers is not None and not isinstance(property_numbers, list):
            return self._err(400, "Bad Request", "property_numbers must be a list.", "/assignments")
        props = property_numbers or [app.application_number]

        asg_id = self._next_id("asg_", "seq_assignment")
        recorded_date = self._today_iso()
        # allocate reel-frame deterministically from assignment counter
        reel = self.config.seq_assignment
        reel_frame = f"{10000 + reel}-{reel + 678:04d}"
        asg = AssignmentRecord(
            assignment_id=asg_id, reel_frame=reel_frame, conveyance_type=conveyance_type,
            execution_date=execution_date, recorded_date=recorded_date,
            assignors=assignors, assignees=assignees, property_numbers=props,
            status="RECORDED",
        )
        self.config.assignments[asg_id] = asg
        for asg_name in assignees:
            if not any(ao.name == asg_name for ao in app.applicants_owners):
                app.applicants_owners.append(ApplicantOwner(name=asg_name, type="assignee", country="US"))
        self._append_event(application_id, recorded_date, "ASGN", "Assignment recorded",
                           "Assignment", "APPLICANT")
        self._touch(app)
        out = asg.model_dump()
        out["applicantsOwners"] = [ao.model_dump() for ao in app.applicants_owners]
        return out

    @tool
    def list_maintenance_obligations(self, patent_number: Optional[str] = None, status: Optional[str] = None,
                                     due_before: Optional[str] = None) -> dict:
        """List maintenance obligations filtered by patent, status, or due date.

        Args:
            patent_number: Patent number filter.
            status: OPEN|PAID|LATE_PAID|EXPIRED.
            due_before: Only obligations due before this date.

        Returns:
            Maintenance obligations.
        """
        mnts = list(self.config.maintenance_obligations.values())
        if patent_number:
            mnts = [m for m in mnts if m.patent_number == patent_number]
        if status:
            mnts = [m for m in mnts if m.status == status]
        if due_before:
            mnts = [m for m in mnts if m.fee_due_date <= due_before]
        mnts.sort(key=lambda m: m.fee_due_date)
        if not mnts:
            return self._err(404, "Not Found",
                             f"No maintenance obligations found for patent {patent_number or '?'}.", "/maintenance")
        out = []
        for m in mnts:
            app = self._application(m.application_id)
            out.append({
                "maintenanceId": m.maintenance_id,
                "patentNumber": m.patent_number,
                "applicationNumber": app.application_number if app else None,
                "stage": m.stage,
                "feeDueDate": m.fee_due_date,
                "feeWindowOpens": m.fee_window_opens,
                "gracePeriodEnd": m.grace_period_end,
                "baseFee": m.base_fee,
                "graceSurcharge": m.grace_surcharge,
                "status": m.status,
            })
        return {"totalRecords": len(out), "maintenanceObligations": out}

    @tool
    def pay_maintenance_fee(self, maintenance_id: str, payment_date: str, fee_total: dict,
                            grace_surcharge_paid: bool = False, surrogate_filing: bool = False) -> dict:
        """Pay a maintenance fee within the window or grace period.

        Args:
            maintenance_id: Maintenance obligation id.
            payment_date: Date of payment.
            fee_total: Map {amount, currency}.
            grace_surcharge_paid: Whether the late surcharge was included.
            surrogate_filing: Whether a surrogate/agent paid.

        Returns:
            The updated MaintenanceObligation, or an error.
        """
        m = self.config.maintenance_obligations.get(maintenance_id)
        if not m:
            return self._err(404, "Not Found", f"Maintenance fee {maintenance_id} not found.", "/maintenance")
        if m.status in ("PAID", "LATE_PAID"):
            return self._err(409, "Conflict", f"Maintenance fee {maintenance_id} already paid.", "/maintenance")
        if m.status == "EXPIRED":
            return self._err(409, "Conflict",
                             f"Maintenance fee {maintenance_id} is EXPIRED; payment window closed {m.grace_period_end}.",
                             "/maintenance")
        try:
            pd = _parse_date(payment_date)
        except ValueError:
            return self._err(400, "Bad Request", f"Invalid payment date: {payment_date}", "/maintenance")
        grace_end = _parse_date(m.grace_period_end)
        due = _parse_date(m.fee_due_date)
        if pd > grace_end:
            m.status = "EXPIRED"
            m.payment_date = payment_date
            m.surrogate_filing = surrogate_filing
            app = self._application(m.application_id)
            if app and app.prosecution_status in ("PATENTED",):
                app.prosecution_status = "EXPIRED"
            return {
                "maintenanceId": maintenance_id,
                "patentNumber": m.patent_number,
                "stage": m.stage,
                "paymentDate": payment_date,
                "feeTotal": {"amount": float(fee_total.get("amount", 0)), "currency": fee_total.get("currency", "USD")},
                "graceSurchargeApplied": False,
                "status": "EXPIRED",
                "prosecutionStatus": app.prosecution_status if app else None,
                "surrogateFiling": surrogate_filing,
            }
        late = pd > due
        m.payment_date = payment_date
        m.surrogate_filing = surrogate_filing
        if late:
            m.status = "LATE_PAID"
        else:
            m.status = "PAID"
        amount = fee_total.get("amount", 0)
        out = {
            "maintenanceId": maintenance_id,
            "patentNumber": m.patent_number,
            "stage": m.stage,
            "paymentDate": payment_date,
            "feeTotal": {"amount": float(amount), "currency": fee_total.get("currency", "USD")},
            "graceSurchargeApplied": late,
            "status": m.status,
            "surrogateFiling": surrogate_filing,
        }
        return out

    @tool
    def list_deadlines(self, application_id: Optional[str] = None, category: Optional[str] = None,
                       horizon_days: Optional[int] = None, include_overdue: bool = True) -> dict:
        """Return the derived obligation inventory across every clock.

        Args:
            application_id: Application filter.
            category: Deadline category filter.
            horizon_days: Only deadlines within this many days.
            include_overdue: Whether to include overdue deadlines.

        Returns:
            The deadline inventory with asOf date and totals.
        """
        valid_categories = {"priority", "office_action_response", "issue_fee", "appeal_notice",
                            "appeal_brief", "reply_brief", "maintenance_fee", "RCE_window", "continuation_window"}
        if category and category not in valid_categories:
            return self._err(400, "Bad Request", f"Invalid category: {category}.", "/deadlines")
        today = self._today()
        if application_id:
            app = self._application(application_id)
            if not app:
                return self._err(404, "Not Found", f"Application {application_id} not found.", "/deadlines")
            apps = [app]
        else:
            apps = list(self.config.applications.values())
        app_numbers = {a.application_id: a.application_number for a in apps}
        rows = []
        for app in apps:
            for row in self._deadlines_for(app):
                if category and row["category"] != category:
                    continue
                if horizon_days is not None and row["daysRemaining"] > horizon_days:
                    continue
                if not include_overdue and row["status"] == "overdue":
                    continue
                row["applicationNumber"] = app_numbers[app.application_id]
                row["deadlineId"] = f"dl_{row['dueDate'].replace('-', '')}_{app.application_id}"
                rows.append(row)

        def _cat_order_key(r):
            return _sort_order_by_category.get(r["category"], 99)

        def _sort_key(r):
            return (0 if r["status"] == "overdue" else 1, r["dueDate"], r["daysRemaining"])

        rows.sort(key=lambda r: (_sort_key(r), _cat_order_key(r)))
        total_overdue = sum(1 for r in rows if r["status"] == "overdue")
        return {
            "asOf": today.isoformat(),
            "totalOverdue": total_overdue,
            "deadlines": rows,
        }

    @tool
    def check_compliance(self, application_id: str, horizon_days: int = 365) -> dict:
        """Audit all clocks, priority-chain consistency, and entity-size fee correctness.

        Args:
            application_id: Application id to audit.
            horizon_days: Deadline horizon.

        Returns:
            Compliance report with violations, or an error.
        """
        app = self._application(application_id)
        if not app:
            return self._err(404, "Not Found", f"Application {application_id} not found.", "/compliance")
        today = self._today()
        violations = []
        deadlines = self._deadlines_for(app)
        for d in deadlines:
            if d["daysRemaining"] < 0:
                violations.append({
                    "regulation": d["regulation"],
                    "category": d["category"],
                    "detail": f"{d['obligation']} overdue by {-d['daysRemaining']} day(s) (due {d['dueDate']}).",
                })
        # priority chain entity size consistency (G10)
        for pc_app_id in self._all_chain_ids(app):
            if pc_app_id == app.application_id:
                continue
            other = self._application(pc_app_id)
            if other and other.entity_size_status != app.entity_size_status:
                violations.append({
                    "regulation": "37 CFR 1.78",
                    "category": "priority_chain",
                    "detail": f"Entity size mismatch: parent {other.entity_size_status}, child {app.entity_size_status}.",
                })
        # open clock must have due date (already derived)
        active_oa = self._active_office_action(app.application_id)
        if active_oa:
            d = _parse_date(active_oa.extended_due_date)
            if d < today:
                violations.append({
                    "regulation": "37 CFR 1.134",
                    "category": "office_action_response",
                    "detail": f"Response overdue by {(_days_between(d, today))} day(s).",
                })
        # maintenance obligations without base fee paid
        open_mnt = [m for m in self.config.maintenance_obligations.values() if m.application_id == application_id and m.status == "OPEN"]
        for m in open_mnt:
            if _parse_date(m.grace_period_end) < today:
                violations.append({
                    "regulation": "35 U.S.C. 41(b)",
                    "category": "maintenance_fee",
                    "detail": f"Maintenance fee {m.stage} expired (grace ended {m.grace_period_end}).",
                })
        open_count = len([d for d in deadlines if d["status"] in ("future", "due_soon")])
        overdue_count = len([d for d in deadlines if d["status"] == "overdue"])
        return {
            "applicationNumber": app.application_number,
            "asOf": today.isoformat(),
            "compliant": len(violations) == 0,
            "violations": violations,
            "openDeadlineCount": open_count,
            "overdueCount": overdue_count,
        }

    def _all_chain_ids(self, app: Application) -> List[str]:
        """Return all application ids in the priority chain of app (ancestors + descendants)."""
        visited = set()

        def walk(aid):
            if aid in visited:
                return
            visited.add(aid)
            a = self._application(aid)
            if a:
                for p in a.parent_applications:
                    walk(p)
                for c in a.child_applications:
                    walk(c)

        walk(app.application_id)
        return list(visited)


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------
def _oa_description(code: str) -> str:
    return {
        "CTNF": "Non-Final Rejection",
        "CTFR": "Final Rejection",
        "NTCAL": "Notice of Allowance",
        "NTC.NONCOMPLIANT": "Notice of Non-Compliant Amendment",
        "REQ.RESTRICTION": "Restriction Requirement",
        "EX.QAYLE": "Ex Parte Quayle Action",
        "NTC.INCOMPLETE": "Notice of Incomplete Application",
    }.get(code, code)


def _extension_fee_code(months: int) -> str:
    return f"EXTENSION_{months}MONTH"


def _months_difference(start: date, end: date, base: date) -> int:
    """Approximate number of month-installments from base needed to reach end."""
    d = 0
    probe = base
    while probe < end and d < 6:
        d += 1
        probe = _add_months(base, d)
    return d


def _deadline_row(app_id, app_number, category, obligation, regulation, due_date, basis_date, grace_end, consequence) -> dict:
    return {
        "applicationId": app_id,
        "category": category,
        "obligation": obligation,
        "regulation": regulation,
        "basisDate": basis_date.isoformat(),
        "dueDate": due_date.isoformat(),
        "graceEndDate": grace_end.isoformat() if grace_end else None,
        "daysRemaining": None,
        "status": None,
        "consequence": consequence,
    }


_sort_order_by_category = {
    "priority": 0,
    "office_action_response": 1,
    "issue_fee": 2,
    "appeal_notice": 3,
    "appeal_brief": 4,
    "reply_brief": 5,
    "maintenance_fee": 6,
    "RCE_window": 7,
    "continuation_window": 8,
}


TOOL_CLASS = PatentProsecutionDesk