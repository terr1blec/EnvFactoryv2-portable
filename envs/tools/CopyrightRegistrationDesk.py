from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool


# ============================================================
# Database Schema
# ============================================================

class OfficeProfile(BaseModel):
    """Singleton identity for the desk."""
    office_id: str = Field(default="COPYREG-001", description="Desk identity")
    holiday_calendar: List[str] = Field(default_factory=lambda: [
        "2026-01-01", "2026-01-19", "2026-02-16", "2026-05-25", "2026-06-19",
        "2026-07-03", "2026-09-07", "2026-10-12", "2026-11-11", "2026-11-26",
        "2026-12-25",
    ], description="Federal holidays on which business-day clocks pause")
    fee_schedule: Dict[str, int] = Field(default_factory=lambda: {
        "single": 4500, "standard": 6500, "group": 6500, "pre_registration": 30000,
        "supplementary": 14000, "added_handling": 88000, "recordation_base": 12500,
        "recordation_per_additional_title": 2500, "reconsideration_first": 8000,
        "reconsideration_appeal": 1000, "certificate_additional": 2500,
    }, description="Map of fee_type to amount_cents")
    divisions: List[dict] = Field(default_factory=lambda: [
        {"code": "TX", "name": "Examining (Literary)"},
        {"code": "VIS", "name": "Examining (Visual)"},
        {"code": "MUS", "name": "Examining (Music)"},
        {"code": "MD/SD", "name": "Examining (Motion Pictures/Serials)"},
        {"code": "REC", "name": "Recordation"},
        {"code": "LIC", "name": "Licensing"},
    ], description="Counterparty divisions")
    retention_years: int = Field(default=25, description="How long records of registration must be kept")


class Claimant(BaseModel):
    """The party in whose name the copyright is claimed."""
    claimant_id: str = Field(..., description="Identifier, 'clm_' + ID")
    name: str = Field(..., description="Claimant name")
    claim_category: str = Field(..., pattern="^(author|work_for_hire|transferee_by_contract)$", description="author | work_for_hire | transferee_by_contract")
    citizenship: str = Field(default="US", description="ISO country code")
    domicile: str = Field(default="US", description="ISO country code")
    address: str = Field(default="", description="Postal address")
    email: str = Field(default="", description="Contact email")
    deceased: bool = Field(default=False, description="Whether the claimant is deceased")
    death_date: Optional[str] = Field(default=None, description="Date of death (ISO)")
    source_document: Optional[str] = Field(default=None, description="For transferees, reference to a recorded document")
    created_at: str = Field(default="", description="ISO timestamp")
    updated_at: str = Field(default="", description="ISO timestamp")


class Work(BaseModel):
    """The subject of a claim: the original authorship being registered."""
    work_id: str = Field(..., description="Identifier, 'wrk_' + ID")
    title: str = Field(..., description="Title of the work")
    work_type: str = Field(..., pattern="^(literary|musical|dramatic|pantomime_choreographic|pictorial_graphic_sculptural|motion_picture_audiovisual|sound_recording|architectural)$", description="One of the §102 categories")
    class_code: str = Field(..., pattern="^(TX|TXu|PA|PAu|VA|VAu|SR|SRu|SE|SEu|GR)$", description="Class prefix")
    authors: List[dict] = Field(default_factory=list, description="Authorship list")
    publication_status: str = Field(..., pattern="^(published|unpublished)$", description="published | unpublished")
    publication_date: Optional[str] = Field(default=None, description="First publication date (ISO)")
    year_of_creation: int = Field(default=0, ge=0, description="Year completed")
    nation_of_first_publication: Optional[str] = Field(default=None, description="Place of first publication")
    preregistration_eligible: bool = Field(default=False, description="Whether the work is in a §411(b) category")
    language: str = Field(default="", description="Language of the work")
    note: str = Field(default="", description="Free-text note")
    created_at: str = Field(default="", description="ISO timestamp")
    updated_at: str = Field(default="", description="ISO timestamp")
    claimed: bool = Field(default=False, description="Whether the work has ever had a claim filed (for conflict detection)")


class RegistrationApplication(BaseModel):
    """Aggregate root of the eCO claim state machine."""
    application_id: str = Field(..., description="Identifier, 'app_' + ID")
    application_type: str = Field(..., pattern="^(standard|single|group|pre_registration)$", description="Application type")
    claimant_id: str = Field(..., description="FK to Claimant")
    work_id: str = Field(..., description="FK to Work")
    title: str = Field(default="", description="Claim title")
    status: str = Field(default="submitted", pattern="^(draft|submitted|examining|requires_information|registrable|registered|refused|rejected|abandoned)$", description="Claim status")
    effective_date: Optional[str] = Field(default=None, description="Date Office received all three elements (§410(d))")
    registration_number: Optional[str] = Field(default=None, description="Certificate number")
    registration_date: Optional[str] = Field(default=None, description="Date certificate issued")
    certificate_status: Optional[str] = Field(default=None, description="issued | pending")
    examiner: Optional[str] = Field(default=None, description="Counterparty division/comparator")
    fee: Optional[dict] = Field(default=None, description="{fee_id, fee_type, amount_cents, status}")
    deposit: Optional[dict] = Field(default=None, description="{deposit_id, kind, received_at, acceptable}")
    added_handling: bool = Field(default=False, description="Whether $880 expedited handling was requested")
    requested_added_handling: bool = Field(default=False, description="Whether added handling was requested before registrable")
    correspondence_open: bool = Field(default=False, description="Whether examiner has an unanswered registration request")
    created_at: str = Field(default="", description="ISO timestamp")
    updated_at: str = Field(default="", description="ISO timestamp")
    group_members: List[str] = Field(default_factory=list, description="Member titles for group applications")
    authors_statement: str = Field(default="", description="Authorship statement")
    note: str = Field(default="", description="Free-text note on the claim")


class Deposit(BaseModel):
    """The copies or identifying material furnished as deposit for a claim."""
    deposit_id: str = Field(..., description="Identifier, 'dpt_' + ID")
    application_id: str = Field(..., description="FK to RegistrationApplication")
    kind: str = Field(..., pattern="^(electronic|physical|identifying_material|digital_file)$", description="Kind of deposit")
    best_edition: bool = Field(default=True, description="Whether copies are the best edition")
    received_at: Optional[str] = Field(default=None, description="ISO datetime received")
    acceptable: bool = Field(default=False, description="Whether the deposit satisfies the statutory requirement")
    acceptance_note: str = Field(default="", description="Note on acceptance")
    files: List[dict] = Field(default_factory=list, description="Uploaded file metadata")


class Fee(BaseModel):
    """Statutory fee charged for a claim, reconsideration, supplementary, etc."""
    fee_id: str = Field(..., description="Identifier, 'fee_' + ID")
    application_id: str = Field(default="", description="FK to associated application")
    amount_cents: int = Field(..., ge=0, description="Statutory fee in cents")
    fee_type: str = Field(..., pattern="^(single|standard|group|pre_registration|supplementary|added_handling|recordation|recordation_per_additional_title|certificate_additional|reconsideration_first|reconsideration_appeal)$", description="Fee type")
    status: str = Field(default="pending", pattern="^(pending|paid|refunded)$", description="Fee status")
    paid_at: Optional[str] = Field(default=None, description="ISO datetime when paid")
    receipt: Optional[str] = Field(default=None, description="Payment receipt reference")


class Correspondence(BaseModel):
    """Inbound examiner record carrying a business-day response deadline."""
    correspondence_id: str = Field(..., description="Identifier, 'cor_' + ID")
    application_id: str = Field(..., description="FK to RegistrationApplication")
    kind: str = Field(..., pattern="^(request_to_correct|request_for_information|notice_of_refusal_final|notice_of_refusal_nonfinal|reconsideration_decision|certificate_issuance_notice)$", description="Correspondence kind")
    received_at: Optional[str] = Field(default=None, description="ISO datetime received")
    due_at: Optional[str] = Field(default=None, description="Business-day response deadline")
    body: str = Field(default="", description="Examiner's message")
    status: str = Field(default="open", pattern="^(open|responded|overdue|resolved)$", description="Correspondence status")
    response: Optional[str] = Field(default=None, description="The applicant's reply")
    responded_at: Optional[str] = Field(default=None, description="ISO datetime of response")
    requested_action: Optional[str] = Field(default=None, description="submit_deposit | correct_claimant | furnish_information | elect_classification")


class ReconsiderationRequest(BaseModel):
    """Contest path after a final refusal."""
    reconsideration_id: str = Field(..., description="Identifier, 'rcn_' + ID")
    application_id: str = Field(..., description="FK to RegistrationApplication")
    refusal_correspondence_id: str = Field(default="", description="The final-refusal correspondence being contested")
    stage: str = Field(..., pattern="^(first|appeal)$", description="first | appeal")
    status: str = Field(default="filed", pattern="^(filed|under_review|granted|denied)$", description="Reconsideration status")
    arguments: str = Field(default="", description="Legal arguments")
    fee: Optional[dict] = Field(default=None, description="{fee_id, amount_cents, status}")
    filed_at: Optional[str] = Field(default=None, description="Date filed (ISO)")
    decided_at: Optional[str] = Field(default=None, description="Date decided (ISO)")
    decision: Optional[str] = Field(default=None, description="register | uphold_refusal")
    deciding_body: Optional[str] = Field(default=None, description="registration_program | board_of_review")


class Registration(BaseModel):
    """Closed record of a registered claim: the issued certificate."""
    registration_id: str = Field(..., description="Identifier, 'reg_' + ID")
    application_id: str = Field(..., description="FK to underlying claim")
    registration_number: str = Field(..., description="Certificate number")
    certificate_issued_at: str = Field(default="", description="Date certificate issued")
    effective_date: str = Field(default="", description="Equals the application's effective_date (§410(d))")
    class_: str = Field(default="", description="Class prefix")
    title: str = Field(default="", description="Denormalized title")
    author: str = Field(default="", description="Denormalized author")
    claimant: str = Field(default="", description="Denormalized claimant")
    is_preregistration: bool = Field(default=False, description="Whether this is a §411(b) pre-registration")
    supplementary_numbers: List[str] = Field(default_factory=list, description="Form CA '-S##' linked numbers")
    certificate_status: str = Field(default="issued", description="issued | pending")


class SupplementaryRegistration(BaseModel):
    """Form CA correction/amplification of a prior registration."""
    supplementary_id: str = Field(..., description="Identifier, 'sup_' + ID")
    base_registration_number: str = Field(..., description="The number being corrected")
    correction: dict = Field(default_factory=dict, description="{field_changed, from_value, to_value}")
    amplification: Optional[str] = Field(default=None, description="Additional info")
    status: str = Field(default="filed", pattern="^(filed|registered)$", description="Supplementary status")
    supplementary_number: Optional[str] = Field(default=None, description="e.g. 'TX0001234567-S1'")
    effective_date: Optional[str] = Field(default=None, description="ISO date")
    fee: Optional[dict] = Field(default=None, description="{fee_id, amount_cents, status}")


class Recordation(BaseModel):
    """Recorded transfer / exclusive license / security interest / other document."""
    recordation_id: str = Field(..., description="Identifier, 'rec_' + ID")
    recordation_number: str = Field(default="", description="Number assigned by the Recordation section")
    document_title: str = Field(default="", description="Title of the document")
    document_type: str = Field(..., pattern="^(assignment|exclusive_license|mortgage_security_interest|other)$", description="Document type")
    parties: List[dict] = Field(default_factory=list, description="[{role: grantor|grantee, name}]")
    titles: List[str] = Field(default_factory=list, description="The work titles the document covers")
    execution_date: str = Field(default="", description="Date executed (ISO)")
    recordation_date: str = Field(default="", description="Date recorded (ISO)")
    certificate_pages: Optional[str] = Field(default=None, description="Certificate page reference")
    fee: Optional[dict] = Field(default=None, description="{fee_type, amount_cents, status}")
    status: str = Field(default="recorded", pattern="^(draft|recorded|voided)$", description="Recordation status")
    conflicting_claim_flag: bool = Field(default=False, description="Whether a conflicting transfer claims earlier priority")
    executed_abroad: bool = Field(default=False, description="Whether executed outside the US (drives priority window)")


class TerminationNotice(BaseModel):
    """Notice of termination of transfer under §203/§304."""
    termination_id: str = Field(..., description="Identifier, 'trm_' + ID")
    statute: str = Field(..., pattern="^(203|304c|304d)$", description="203 | 304c | 304d")
    grant: dict = Field(default_factory=dict, description="{grantor, grantee, work_title, execution_date}")
    terminating_party: str = Field(default="", description="Grantor (or statutory heir)")
    effective_date: str = Field(default="", description="The set termination effective date")
    service_due_min: str = Field(default="", description="Earliest date notice may be served")
    service_due_max: str = Field(default="", description="Latest date notice may be served")
    served_at: Optional[str] = Field(default=None, description="Date notice was served")
    served_on: List[str] = Field(default_factory=list, description="Persons to whom notice served")
    recordation_status: str = Field(default="not_recorded", pattern="^(not_recorded|recorded)$", description="Recordation status")
    recorded_at: Optional[str] = Field(default=None, description="Date recorded")
    status: str = Field(default="draft", pattern="^(draft|served|recorded|effective)$", description="Termination status")


class MainModel(BaseModel):
    """Top-level scenario model holding the full desk state."""
    current_time: str = Field(default="2026-10-02T00:00:00Z", description="Current time as an ISO-8601 string")
    profile: OfficeProfile = Field(default_factory=OfficeProfile, description="Office profile singleton")
    claimants: Dict[str, Claimant] = Field(default={}, description="Claimants keyed by ID")
    works: Dict[str, Work] = Field(default={}, description="Works keyed by ID")
    applications: Dict[str, RegistrationApplication] = Field(default={}, description="Applications keyed by ID")
    deposits: Dict[str, Deposit] = Field(default={}, description="Deposits keyed by ID")
    fees: Dict[str, Fee] = Field(default={}, description="Fees keyed by ID")
    correspondence: Dict[str, Correspondence] = Field(default={}, description="Correspondence keyed by ID")
    reconsiderations: Dict[str, ReconsiderationRequest] = Field(default={}, description="Reconsiderations keyed by ID")
    registrations: Dict[str, Registration] = Field(default={}, description="Registrations keyed by ID")
    supplementary: Dict[str, SupplementaryRegistration] = Field(default={}, description="Supplementary registrations keyed by ID")
    recordations: Dict[str, Recordation] = Field(default={}, description="Recordations keyed by ID")
    terminations: Dict[str, TerminationNotice] = Field(default={}, description="Termination notices keyed by ID")
    # Counters
    counter_clm: int = Field(default=0, description="Claimant ID counter")
    counter_wrk: int = Field(default=0, description="Work ID counter")
    counter_app: int = Field(default=0, description="Application ID counter")
    counter_dpt: int = Field(default=0, description="Deposit ID counter")
    counter_fee: int = Field(default=0, description="Fee ID counter")
    counter_cor: int = Field(default=0, description="Correspondence ID counter")
    counter_rcn: int = Field(default=0, description="Reconsideration ID counter")
    counter_reg: int = Field(default=0, description="Registration ID counter")
    counter_sup: int = Field(default=0, description="Supplementary ID counter")
    counter_rec: int = Field(default=0, description="Recordation ID counter")
    counter_trm: int = Field(default=0, description="Termination ID counter")
    counter_req: int = Field(default=0, description="Request ID counter")
    pre_reg_counter: int = Field(default=0, description="Pre-registration number counter")


DATABASE_SCHEMA = [
    OfficeProfile, Claimant, Work, RegistrationApplication, Deposit, Fee,
    Correspondence, ReconsiderationRequest, Registration, SupplementaryRegistration,
    Recordation, TerminationNotice, MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/claimants", "/works", "/applications", "/deposits", "/fees",
             "/correspondence", "/reconsiderations", "/registrations",
             "/supplementary", "/recordations", "/terminations"],
    "advance": ["/profile", "/counter_clm", "/counter_wrk", "/counter_app",
                "/counter_dpt", "/counter_fee", "/counter_cor", "/counter_rcn",
                "/counter_reg", "/counter_sup", "/counter_rec", "/counter_trm",
                "/counter_req", "/pre_reg_counter"],
    "protected": [],
    "collections": {
        "/claimants": {"key": "claimant_id", "counter": "/counter_clm"},
        "/works": {"key": "work_id", "counter": "/counter_wrk"},
        "/applications": {"key": "application_id", "counter": "/counter_app"},
        "/deposits": {"key": "deposit_id", "counter": "/counter_dpt"},
        "/fees": {"key": "fee_id", "counter": "/counter_fee"},
        "/correspondence": {"key": "correspondence_id", "counter": "/counter_cor"},
        "/reconsiderations": {"key": "reconsideration_id", "counter": "/counter_rcn"},
        "/registrations": {"key": "registration_id", "counter": "/counter_reg"},
        "/supplementary": {"key": "supplementary_id", "counter": "/counter_sup"},
        "/recordations": {"key": "recordation_id", "counter": "/counter_rec"},
        "/terminations": {"key": "termination_id", "counter": "/counter_trm"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants on authoring edits."""
    if mode == "advance":
        return
    # Seed mode: validate that IDs do not collide with counters
    for coll, spec in AUTHORING_POLICY["collections"].items():
        key = spec["key"]
        path = coll.lstrip("/")
        new_rows = after.get(path, {})
        for _, row in new_rows.items():
            if key not in row:
                raise ValueError(f"{coll} row missing key '{key}'")


# ============================================================
# Reference tables
# ============================================================

WORK_TYPES = ["literary", "musical", "dramatic", "pantomime_choreographic",
              "pictorial_graphic_sculptural", "motion_picture_audiovisual",
              "sound_recording", "architectural"]

WORK_TYPE_CLASSES = {
    "literary": ["TX", "TXu"],
    "musical": ["PA", "PAu"],
    "dramatic": ["PA", "PAu"],
    "pantomime_choreographic": ["PA", "PAu"],
    "motion_picture_audiovisual": ["PA", "PAu"],
    "sound_recording": ["SR", "SRu"],
    "pictorial_graphic_sculptural": ["VA", "VAu"],
    "architectural": ["VA", "VAu"],
}

CLASS_CODES = ["TX", "TXu", "PA", "PAu", "VA", "VAu", "SR", "SRu", "SE", "SEu", "GR"]
APPLICATION_TYPES = ["standard", "single", "group", "pre_registration"]
CORRESPONDENCE_KINDS = ["request_to_correct", "request_for_information",
                        "notice_of_refusal_final", "notice_of_refusal_nonfinal",
                        "reconsideration_decision", "certificate_issuance_notice"]
RECONSIDERATION_STAGES = ["first", "appeal"]
RECORDATION_DOCUMENT_TYPES = ["assignment", "exclusive_license", "mortgage_security_interest", "other"]
TERMINATION_STATUTES = ["203", "304c", "304d"]
DEADLINE_TYPES = ["correspondence_response", "statutory_damages_deadline",
                  "recordation_priority_window", "termination_service_window",
                  "termination_recordation_before_effective", "prereg_registration_followup",
                  "reconsideration_response"]
PRE_REG_CATEGORIES = ["motion_picture", "sound_recording", "literary", "musical",
                      "computer_program", "advertising_or_marketing_photograph"]

REFERENCE_TABLES = {
    "work_types": [{"work_type": wt, "class_codes": WORK_TYPE_CLASSES[wt]} for wt in WORK_TYPES],
    "application_types": [{"application_type": at} for at in APPLICATION_TYPES],
    "class_codes": [{"class_code": cc} for cc in CLASS_CODES],
    "correspondence_kinds": [{"kind": k} for k in CORRESPONDENCE_KINDS],
    "reconsideration_stages": [{"stage": s} for s in RECONSIDERATION_STAGES],
    "recordation_document_types": [{"document_type": d} for d in RECORDATION_DOCUMENT_TYPES],
    "fees": [{"fee_type": ft, "amount_cents": amt} for ft, amt in sorted({
        "single": 4500, "standard": 6500, "group": 6500, "pre_registration": 30000,
        "supplementary": 14000, "added_handling": 88000, "recordation_base": 12500,
        "recordation_per_additional_title": 2500, "reconsideration_first": 8000,
        "reconsideration_appeal": 1000, "certificate_additional": 2500,
    }.items())],
    "deadline_types": [{"type": d} for d in DEADLINE_TYPES],
    "termination_statutes": [{"statute": s} for s in TERMINATION_STATUTES],
}


# ============================================================
# Environment Class
# ============================================================

class CopyrightRegistrationDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.claimants:
            self._seed_default_world()

    # ---------- helpers ----------

    def _seed_default_world(self):
        """Seed a realistic default world so every public tool can complete one call."""
        self.config.counter_clm = 1
        self.config.counter_wrk = 2
        self.config.counter_app = 0
        self.config.counter_dpt = 0
        self.config.counter_fee = 0
        self.config.counter_reg = 0

        now = self.config.current_time
        clm = Claimant(
            claimant_id="clm_1", name="Lisbeth Amaro", claim_category="author",
            citizenship="US", domicile="US", address="123 Harbor Way, Portland OR",
            email="lisbeth@example.com", deceased=False,
            created_at=now, updated_at=now,
        )
        self.config.claimants["clm_1"] = clm

        wrk = Work(
            work_id="wrk_1", title="A Field Guide to Coastal Grasses",
            work_type="literary", class_code="TX",
            authors=[{"name": "Lisbeth Amaro", "nationality": "US", "domicile": "US",
                      "work_for_hire": False, "contribution_desc": "Text and illustrations"}],
            publication_status="published", publication_date="2026-03-15",
            year_of_creation=2025, nation_of_first_publication="US",
            preregistration_eligible=False, language="English",
            created_at=now, updated_at=now, claimed=False,
        )
        self.config.works["wrk_1"] = wrk

        wrk2 = Work(
            work_id="wrk_2", title="The Sound of the Tides (unreleased)",
            work_type="sound_recording", class_code="SR",
            authors=[{"name": "Lisbeth Amaro", "nationality": "US", "domicile": "US",
                      "work_for_hire": False, "contribution_desc": "Composer/performer"}],
            publication_status="unpublished", publication_date=None,
            year_of_creation=2026, nation_of_first_publication=None,
            preregistration_eligible=True, language="English",
            created_at=now, updated_at=now, claimed=False,
        )
        self.config.works["wrk_2"] = wrk2

    @staticmethod
    def _err(code, message, field=None, reason=None):
        body = {"code": code, "message": message}
        if field is not None:
            body["details"] = [{"field": field, "reason": reason or code.lower()}]
        return {"error": body}

    def _next_id(self, prefix, counter_attr):
        """Allocate the next deterministic ID for the given prefix."""
        n = getattr(self.config, counter_attr) + 1
        setattr(self.config, counter_attr, n)
        return f"{prefix}_{n}"

    def _request_id(self):
        n = getattr(self.config, "counter_req") + 1
        setattr(self.config, "counter_req", n)
        return f"req_{n}"

    def _today(self):
        return self.config.current_time[:10]

    def _valid_date(self, s):
        """Return True if s is a valid ISO calendar date (strict)."""
        if not isinstance(s, str):
            return False
        from datetime import datetime
        try:
            datetime.strptime(s, "%Y-%m-%d")
            return True
        except ValueError:
            return False

    def _advance_business_days(self, start_date: str, n_days: int) -> str:
        """Return the date n_business business days after start_date (exclusive of start)."""
        from datetime import date, timedelta
        start = date.fromisoformat(start_date)
        holidays = {h for h in self.config.profile.holiday_calendar}
        d = start
        added = 0
        while added < n_days:
            d = d + timedelta(days=1)
            if d.isoweekday() >= 6:
                continue
            if d.isoformat() in holidays:
                continue
            added += 1
        return d.isoformat()

    def _add_months(self, date_str: str, months: int) -> str:
        """Add months to a date string, clamping day to month length."""
        from datetime import date
        from calendar import monthrange
        dt = date.fromisoformat(date_str)
        m2 = dt.month + months
        y2 = dt.year + (m2 - 1) // 12
        m2 = (m2 - 1) % 12 + 1
        d2 = min(dt.day, monthrange(y2, m2)[1])
        return date(y2, m2, d2).isoformat()

    def _today_dt(self):
        return f"{self._today()}T00:00:00Z"

    def _update(self, obj, field=None, val=None):
        if field is not None:
            setattr(obj, field, val)
        setattr(obj, "updated_at", self.config.current_time)

    @staticmethod
    def _find_app_by_id(app_id, applications):
        return applications.get(app_id)

    @staticmethod
    def _registration_class(number: str) -> Optional[str]:
        """Extract the class prefix from a registration number."""
        import re
        m = re.match(r"^([A-Za-z]+)(\d+)$", number)
        if m:
            return m.group(1)
        return None

    # ---------- internal helpers for deadline derivation ----------

    def _derive_deadlines(self):
        """Derive the deadline inventory from current state."""
        today = self._today()
        rows = []
        idx = 0

        for cor in sorted(self.config.correspondence.values(), key=lambda c: c.correspondence_id):
            if cor.kind == "certificate_issuance_notice":
                continue
            effective_due = cor.due_at or (cor.received_at[:10] if cor.received_at else today)
            status = "overdue"
            if cor.status in ("responded", "resolved"):
                status = "met"
            elif effective_due and effective_due >= today:
                status = "open"
            rows.append({
                "deadline_id": f"dln_{idx:03d}", "type": "correspondence_response",
                "subject_type": "correspondence", "subject_id": cor.correspondence_id,
                "due_min": None, "due_at": effective_due,
                "basis_citation": "17 U.S.C. § 410", "status": status,
            })
            idx += 1

        for wrk in sorted(self.config.works.values(), key=lambda w: w.work_id):
            if wrk.publication_status == "published" and wrk.publication_date:
                due = self._add_months(wrk.publication_date, 3)
                registered = any(
                    a.work_id == wrk.work_id and a.status == "registered"
                    for a in self.config.applications.values()
                )
                status = "met" if registered else ("overdue" if due < today else "open")
                rows.append({
                    "deadline_id": f"dln_{idx:03d}", "type": "statutory_damages_deadline",
                    "subject_type": "registration_application",
                    "subject_id": f"wrk_{wrk.work_id}",
                    "due_min": None, "due_at": due,
                    "basis_citation": "17 U.S.C. § 412", "status": status,
                })
                idx += 1

        for rec in sorted(self.config.recordations.values(), key=lambda r: r.recordation_id):
            if rec.recordation_date:
                from datetime import date
                ex = date.fromisoformat(rec.execution_date)
                months = 2 if rec.executed_abroad else 1
                due = self._add_months(ex.isoformat(), months)
                met = rec.recordation_date <= due and rec.recordation_date >= ex.isoformat()
                status = "met" if met else ("overdue" if rec.recordation_date > due else "open")
                rows.append({
                    "deadline_id": f"dln_{idx:03d}", "type": "recordation_priority_window",
                    "subject_type": "recordation", "subject_id": rec.recordation_id,
                    "due_min": ex.isoformat(), "due_at": due,
                    "basis_citation": "17 U.S.C. § 205(d)", "status": status,
                })
                idx += 1

        for trm in sorted(self.config.terminations.values(), key=lambda t: t.termination_id):
            if trm.served_at:
                within = trm.service_due_min <= trm.served_at <= trm.service_due_max
                status = "met" if within else "overdue"
                rows.append({
                    "deadline_id": f"dln_{idx:03d}", "type": "termination_service_window",
                    "subject_type": "termination_notice", "subject_id": trm.termination_id,
                    "due_min": trm.service_due_min, "due_at": trm.service_due_max,
                    "basis_citation": "17 U.S.C. § 203(a)(4)(A)", "status": status,
                })
                idx += 1
            if trm.served_at:
                rec_status = "met" if (trm.recorded_at and trm.recorded_at < trm.effective_date) else "open"
                rows.append({
                    "deadline_id": f"dln_{idx:03d}", "type": "termination_recordation_before_effective",
                    "subject_type": "termination_notice", "subject_id": trm.termination_id,
                    "due_min": None, "due_at": trm.effective_date,
                    "basis_citation": "17 U.S.C. § 203(b)(3)", "status": rec_status,
                })
                idx += 1

        for reg in sorted(self.config.registrations.values(), key=lambda r: r.registration_id):
            if reg.is_preregistration:
                app = self.config.applications.get(reg.application_id)
                if app:
                    wrk = self.config.works.get(app.work_id)
                    if wrk and wrk.publication_status == "published" and wrk.publication_date:
                        due = self._add_months(wrk.publication_date, 24)
                        later_registered = any(
                            a.work_id == app.work_id and a.status == "registered"
                            and a.application_id != reg.application_id
                            for a in self.config.applications.values()
                        )
                        status = "met" if later_registered else ("overdue" if due < today else "open")
                        rows.append({
                            "deadline_id": f"dln_{idx:03d}", "type": "prereg_registration_followup",
                            "subject_type": "registration_application",
                            "subject_id": reg.application_id,
                            "due_min": None, "due_at": due,
                            "basis_citation": "17 U.S.C. § 411(b)", "status": status,
                        })
                        idx += 1
                    elif wrk and wrk.publication_status == "unpublished":
                        rows.append({
                            "deadline_id": f"dln_{idx:03d}", "type": "prereg_registration_followup",
                            "subject_type": "registration_application",
                            "subject_id": reg.application_id,
                            "due_min": None, "due_at": None,
                            "basis_citation": "17 U.S.C. § 411(b)", "status": "open",
                        })
                        idx += 1

        for rcn in sorted(self.config.reconsiderations.values(), key=lambda r: r.reconsideration_id):
            if rcn.status in ("filed", "under_review"):
                due = self._advance_business_days(rcn.filed_at, 120)
                status = "open" if due >= today else "overdue"
                rows.append({
                    "deadline_id": f"dln_{idx:03d}", "type": "reconsideration_response",
                    "subject_type": "reconsideration_request", "subject_id": rcn.reconsideration_id,
                    "due_min": None, "due_at": due,
                    "basis_citation": "37 C.F.R. § 202.5", "status": status,
                })
                idx += 1

        return rows

    # ---------- Discovery & reference ----------

    @tool
    def get_office_profile(self) -> dict:
        """Read the OfficeProfile: today's date, fee schedule, holidays, and divisions.

        Args:
            None.

        Returns:
            The office profile with today, fee_schedule, holiday_calendar, and divisions.
        """
        prof = self.config.profile
        return {
            "office_id": prof.office_id,
            "today": self._today(),
            "holiday_calendar": prof.holiday_calendar,
            "fee_schedule": prof.fee_schedule,
            "divisions": prof.divisions,
            "retention_years": prof.retention_years,
        }

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Resolve closed enums and fee/class tables.

        Args:
            table: One of work_types, application_types, class_codes, correspondence_kinds,
                reconsideration_stages, recordation_document_types, fees, deadline_types,
                termination_statutes.

        Returns:
            The requested table with rows, or an INVALID_TABLE error.
        """
        if table not in REFERENCE_TABLES:
            return self._err("INVALID_TABLE", f"unknown table '{table}'", "table", "unknown_table")
        return {"table": table, "rows": REFERENCE_TABLES[table]}

    # ---------- Claimant & work masters ----------

    @tool
    def create_claimant(self, name: str, claim_category: str, citizenship: str = "US",
                        domicile: str = "US", address: str = "", email: str = "",
                        deceased: bool = False, death_date: str = None) -> dict:
        """Register a claimant (author, work-for-hire claimant, or full-rights transferee).

        Args:
            name: Claimant name.
            claim_category: author | work_for_hire | transferee_by_contract.
            citizenship: ISO country.
            domicile: ISO country.
            address: Postal address.
            email: Contact email.
            deceased: Whether the claimant is deceased.
            death_date: Date of death; required if deceased.

        Returns:
            The created claimant.
        """
        if not name:
            return self._err("VALIDATION", "name is required", "name", "required")
        if claim_category not in ("author", "work_for_hire", "transferee_by_contract"):
            return self._err("VALIDATION", f"claim_category '{claim_category}' is invalid", "claim_category", "invalid_category")
        if deceased and not death_date:
            return self._err("VALIDATION", "death_date is required when deceased", "death_date", "required")
        if death_date and not self._valid_date(death_date):
            return self._err("VALIDATION", f"death_date '{death_date}' is not a valid date", "death_date", "invalid_date")
        clm_id = self._next_id("clm", "counter_clm")
        now = self.config.current_time
        clm = Claimant(
            claimant_id=clm_id, name=name, claim_category=claim_category,
            citizenship=citizenship, domicile=domicile, address=address, email=email,
            deceased=deceased, death_date=death_date,
            created_at=now, updated_at=now,
        )
        self.config.claimants[clm_id] = clm
        return clm.model_dump()

    @tool
    def list_claimants(self, name_contains: str = None, claim_category: str = None,
                       limit: int = 20, offset: int = 0) -> dict:
        """List claimants with optional filters.

        Args:
            name_contains: Substring filter on claimant name.
            claim_category: Filter by category.
            limit: Max rows (default 20).
            offset: Pagination offset (default 0).

        Returns:
            {items, total, limit, offset}.
        """
        items = []
        for c in sorted(self.config.claimants.values(), key=lambda x: x.claimant_id):
            if name_contains and name_contains.lower() not in c.name.lower():
                continue
            if claim_category and c.claim_category != claim_category:
                continue
            items.append({
                "claimant_id": c.claimant_id, "name": c.name,
                "claim_category": c.claim_category,
            })
        total = len(items)
        page = items[offset:offset + limit] if offset < len(items) else []
        return {"items": page, "total": total, "limit": limit, "offset": offset}

    @tool
    def get_claimant(self, claimant_id: str) -> dict:
        """Read a claimant's full record.

        Args:
            claimant_id: Claimant ID.

        Returns:
            The claimant, or NOT_FOUND error.
        """
        clm = self.config.claimants.get(claimant_id)
        if clm is None:
            return self._err("NOT_FOUND", f"claimant {claimant_id} not found", "claimant_id", "not_found")
        return clm.model_dump()

    @tool
    def create_work(self, title: str, work_type: str, class_code: str, authors: list = None,
                    publication_status: str = "unpublished", publication_date: str = None,
                    year_of_creation: int = 0, nation_of_first_publication: str = None,
                    preregistration_eligible: bool = False, language: str = "") -> dict:
        """Register a work so file_application can claim it.

        Args:
            title: Work title.
            work_type: One of the §102 categories.
            class_code: TX, TXu, PA, PAu, VA, VAu, SR, SRu, SE, SEu, GR; must agree with work_type.
            authors: List of {name, nationality, domicile, work_for_hire, contribution_desc}.
            publication_status: published | unpublished.
            publication_date: First publication date; required if published.
            year_of_creation: Year completed.
            nation_of_first_publication: ISO country.
            preregistration_eligible: Whether in a §411(b) category.
            language: Language.

        Returns:
            The created work, or VALIDATION error.
        """
        if not title:
            return self._err("VALIDATION", "title is required", "title", "required")
        if work_type not in WORK_TYPE_CLASSES:
            return self._err("VALIDATION", f"work_type '{work_type}' is invalid", "work_type", "invalid_work_type")
        if class_code not in WORK_TYPE_CLASSES[work_type]:
            return self._err("VALIDATION", f"class_code '{class_code}' is invalid for work_type '{work_type}'",
                             "class_code", "work_type/class_code mismatch")
        if publication_status not in ("published", "unpublished"):
            return self._err("VALIDATION", f"publication_status '{publication_status}' is invalid", "publication_status", "invalid_status")
        if publication_status == "published" and not publication_date:
            return self._err("VALIDATION", "publication_date is required when published", "publication_date", "required")
        if publication_date and not self._valid_date(publication_date):
            return self._err("VALIDATION", f"publication_date '{publication_date}' is not a valid date", "publication_date", "invalid_date")
        if authors is not None and not isinstance(authors, list):
            return self._err("VALIDATION", "authors must be a list of author dicts", "authors", "invalid_type")
        if authors is not None and not all(isinstance(a, dict) for a in authors):
            return self._err("VALIDATION", "each author must be a dict {name, nationality, domicile, work_for_hire, contribution_desc}",
                             "authors", "invalid_type")
        if not isinstance(year_of_creation, int) or year_of_creation < 0:
            return self._err("VALIDATION", "year_of_creation must be a non-negative integer", "year_of_creation", "invalid_year")

        wrk_id = self._next_id("wrk", "counter_wrk")
        now = self.config.current_time
        wrk = Work(
            work_id=wrk_id, title=title, work_type=work_type, class_code=class_code,
            authors=authors or [], publication_status=publication_status,
            publication_date=publication_date, year_of_creation=year_of_creation,
            nation_of_first_publication=nation_of_first_publication,
            preregistration_eligible=preregistration_eligible, language=language,
            created_at=now, updated_at=now, claimed=False,
        )
        self.config.works[wrk_id] = wrk
        return wrk.model_dump()

    @tool
    def list_works(self, work_type: str = None, publication_status: str = None,
                   title_contains: str = None, limit: int = 20, offset: int = 0) -> dict:
        """List works with optional filters.

        Args:
            work_type: Filter by work type.
            publication_status: Filter by published/unpublished.
            title_contains: Substring filter on title.
            limit: Max rows (default 20).
            offset: Offset (default 0).

        Returns:
            {items, total, limit, offset}.
        """
        items = []
        for w in sorted(self.config.works.values(), key=lambda x: x.work_id):
            if work_type and w.work_type != work_type:
                continue
            if publication_status and w.publication_status != publication_status:
                continue
            if title_contains and title_contains.lower() not in w.title.lower():
                continue
            items.append({
                "work_id": w.work_id, "title": w.title, "work_type": w.work_type,
                "class_code": w.class_code, "publication_status": w.publication_status,
            })
        total = len(items)
        page = items[offset:offset + limit] if offset < len(items) else []
        return {"items": page, "total": total, "limit": limit, "offset": offset}

    @tool
    def get_work(self, work_id: str) -> dict:
        """Read a work's full record.

        Args:
            work_id: Work ID.

        Returns:
            The work, or NOT_FOUND error.
        """
        wrk = self.config.works.get(work_id)
        if wrk is None:
            return self._err("NOT_FOUND", f"work {work_id} not found", "work_id", "not_found")
        return wrk.model_dump()

    # ---------- File and manage a claim ----------

    @tool
    def file_application(self, claimant_id: str, work_id: str, application_type: str = "standard",
                         title: str = None, group_members: list = None,
                         added_handling: bool = False) -> dict:
        """Create a registration (or pre-registration) claim.

        Args:
            claimant_id: From create_claimant/list_claimants.
            work_id: From create_work/list_works.
            application_type: standard | single | group | pre_registration.
            title: Claim title (may differ from work title).
            group_members: Member titles for group applications.
            added_handling: Whether to request $880 expedited handling.

        Returns:
            The application with its fee, or a refusal error.
        """
        clm = self.config.claimants.get(claimant_id)
        if clm is None:
            return self._err("VALIDATION", f"claimant {claimant_id} not found", "claimant_id", "not_found")
        wrk = self.config.works.get(work_id)
        if wrk is None:
            return self._err("VALIDATION", f"work {work_id} not found", "work_id", "not_found")
        if application_type not in APPLICATION_TYPES:
            return self._err("VALIDATION", f"application_type '{application_type}' is invalid", "application_type", "invalid_type")
        if group_members is not None and not isinstance(group_members, list):
            return self._err("VALIDATION", "group_members must be a list of member titles", "group_members", "invalid_type")
        if title is not None and not isinstance(title, str):
            return self._err("VALIDATION", "title must be a string", "title", "invalid_type")
        if not isinstance(added_handling, bool):
            return self._err("VALIDATION", "added_handling must be a boolean", "added_handling", "invalid_type")

        pending = any(
            a.work_id == work_id and a.status not in ("registered", "refused", "rejected", "abandoned")
            for a in self.config.applications.values()
        )
        if pending:
            return self._err("CONFLICT", f"work {work_id} already has a pending claim", "work_id", "duplicate_pending_claim")

        if application_type == "single":
            if len(wrk.authors) != 1:
                return self._err("VALIDATION", "single application requires exactly one author", "application_type", "single_eligibility")
            author = wrk.authors[0]
            if author.get("work_for_hire"):
                return self._err("VALIDATION", "single application requires the author not to be made for hire", "application_type", "single_eligibility")
            if clm.claim_category != "author":
                return self._err("VALIDATION", "single application requires the claimant to be the author", "application_type", "single_eligibility")

        if application_type == "group" and not group_members:
            return self._err("VALIDATION", "group application requires group_members", "group_members", "required")

        if application_type == "pre_registration":
            if not wrk.preregistration_eligible:
                return self._err("ELIGIBILITY", f"work {work_id} is not in a pre-registration category", "work_id", "not_covered_category")
            if wrk.publication_status == "published":
                return self._err("VALIDATION", "pre-registration requires the work to be unpublished", "work_id", "must_be_unpublished")

        fee_type = application_type
        base_amount = self.config.profile.fee_schedule.get(fee_type, 6500)

        app_id = self._next_id("app", "counter_app")
        fee_id = self._next_id("fee", "counter_fee")
        now = self.config.current_time
        fee = Fee(
            fee_id=fee_id, application_id=app_id, amount_cents=base_amount,
            fee_type=fee_type, status="pending",
        )
        self.config.fees[fee_id] = fee

        app = RegistrationApplication(
            application_id=app_id, application_type=application_type,
            claimant_id=claimant_id, work_id=work_id,
            title=title or wrk.title, status="submitted",
            added_handling=added_handling, requested_added_handling=added_handling,
            correspondence_open=False, created_at=now, updated_at=now,
            group_members=group_members or [],
        )
        app.fee = {"fee_id": fee_id, "fee_type": fee_type, "amount_cents": base_amount, "status": "pending"}
        self.config.applications[app_id] = app
        wrk.claimed = True
        wrk.updated_at = now

        return {
            "application_id": app_id, "status": app.status, "application_type": app.application_type,
            "claim": {
                "claimant_id": claimant_id, "work_id": work_id, "title": app.title,
                "class_code": wrk.class_code,
                "authors": [{"name": a.get("name"), "work_for_hire": bool(a.get("work_for_hire"))} for a in wrk.authors],
                "publication_status": wrk.publication_status,
                "publication_date": wrk.publication_date,
            },
            "effective_date": None, "registration_number": None,
            "fee": {"fee_id": fee_id, "fee_type": fee_type, "amount_cents": base_amount, "status": "pending"},
            "deposit": None, "correspondence_open": False,
            "created_at": now, "updated_at": now,
        }

    @tool
    def get_application(self, application_id: str, include: list = None) -> dict:
        """Read a claim's full state including linked records.

        Args:
            application_id: From file_application or list_applications.
            include: Subresources: deposit, fee, correspondence, reconsiderations.

        Returns:
            The application with derived status and requested includes.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", f"application {application_id} not found", "application_id", "not_found")
        include = include or []
        result = app.model_dump()
        if "deposit" in include and app.deposit and app.deposit.get("deposit_id"):
            dpt = self.config.deposits.get(app.deposit["deposit_id"])
            if dpt:
                result["deposit"] = dpt.model_dump()
        if "fee" in include and app.fee and app.fee.get("fee_id"):
            fee = self.config.fees.get(app.fee["fee_id"])
            if fee:
                result["fee"] = fee.model_dump()
        if "correspondence" in include:
            cor = [c.model_dump() for c in sorted(self.config.correspondence.values(), key=lambda x: x.correspondence_id)
                   if c.application_id == application_id]
            result["correspondence"] = cor
        if "reconsiderations" in include:
            rcns = [r.model_dump() for r in sorted(self.config.reconsiderations.values(), key=lambda x: x.reconsideration_id)
                    if r.application_id == application_id]
            result["reconsiderations"] = rcns
        return result

    @tool
    def list_applications(self, status: str = None, application_type: str = None,
                          work_id: str = None, claimant_id: str = None,
                          filed_from: str = None, filed_to: str = None,
                          limit: int = 20, offset: int = 0) -> dict:
        """List applications with optional filters.

        Args:
            status: Filter by claim status.
            application_type: Filter by type.
            work_id: Filter by work.
            claimant_id: Filter by claimant.
            filed_from: Earliest filed date (ISO).
            filed_to: Latest filed date (ISO).
            limit: Max rows (default 20).
            offset: Offset (default 0).

        Returns:
            {items, total, limit, offset}.
        """
        items = []
        for a in sorted(self.config.applications.values(), key=lambda x: x.application_id):
            if status and a.status != status:
                continue
            if application_type and a.application_type != application_type:
                continue
            if work_id and a.work_id != work_id:
                continue
            if claimant_id and a.claimant_id != claimant_id:
                continue
            filed_date = a.created_at[:10] if a.created_at else ""
            if filed_from and filed_date < filed_from:
                continue
            if filed_to and filed_date > filed_to:
                continue
            items.append({
                "application_id": a.application_id, "status": a.status,
                "application_type": a.application_type, "title": a.title,
                "work_id": a.work_id, "claimant_id": a.claimant_id,
                "effective_date": a.effective_date, "registration_number": a.registration_number,
                "fee": {"status": (a.fee or {}).get("status"), "amount_cents": (a.fee or {}).get("amount_cents")},
                "correspondence_open": a.correspondence_open,
                "created_at": a.created_at,
            })
        total = len(items)
        page = items[offset:offset + limit] if offset < len(items) else []
        return {"items": page, "total": total, "limit": limit, "offset": offset}

    @tool
    def update_application(self, application_id: str, title: str = None,
                           authors_statement: str = None, note: str = None) -> dict:
        """Correct a claim's title/authorship while still under examination.

        Args:
            application_id: From file_application/list_applications.
            title: Corrected title.
            authors_statement: Revised authorship statement.
            note: Free-text note.

        Returns:
            The updated application, or a STATE/VALIDATION error.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", f"application {application_id} not found", "application_id", "not_found")
        # Validate the complete request before any write.
        if title is not None and not isinstance(title, str):
            return self._err("VALIDATION", "title must be a string", "title", "invalid_type")
        if authors_statement is not None and not isinstance(authors_statement, str):
            return self._err("VALIDATION", "authors_statement must be a string", "authors_statement", "invalid_type")
        if note is not None and not isinstance(note, str):
            return self._err("VALIDATION", "note must be a string", "note", "invalid_type")
        if app.status in ("registered", "refused", "rejected", "abandoned"):
            if app.status == "registered":
                return self._err("STATE", f"application {application_id} is 'registered'; a registered claim may not be amended in place — file a supplementary registration (Form CA).",
                                 "application_id", "state_transition_forbidden")
            return self._err("STATE", f"application {application_id} is '{app.status}'; it may not be amended", "application_id", "state_transition_forbidden")
        if title is not None:
            app.title = title
        if authors_statement is not None:
            app.authors_statement = authors_statement
        if note is not None:
            app.note = note
        self._update(app)
        return {
            "application_id": app.application_id, "status": app.status,
            "title": app.title, "updated_at": app.updated_at,
        }

    @tool
    def submit_deposit(self, application_id: str, kind: str, files: list = None) -> dict:
        """Furnish the deposit copies or identifying material for a claim.

        Args:
            application_id: From file_application/list_applications.
            kind: electronic | physical | identifying_material | digital_file.
            files: List of {name, checksum_sha256, size_bytes, pages}.

        Returns:
            The deposit and resulting status, or an error.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", f"application {application_id} not found", "application_id", "not_found")
        if app.status in ("registered", "refused", "rejected", "abandoned", "registrable"):
            return self._err("STATE", f"application {application_id} is '{app.status}'; deposit may not be furnished now", "application_id", "state_transition_forbidden")
        if kind not in ("electronic", "physical", "identifying_material", "digital_file"):
            return self._err("VALIDATION", f"kind '{kind}' is invalid", "kind", "invalid_kind")
        # validate files before any write
        if files is not None and not isinstance(files, list):
            return self._err("VALIDATION", "files must be a list of file dicts", "files", "invalid_type")
        if files is not None and not all(isinstance(f, dict) for f in files):
            return self._err("VALIDATION", "each file entry must be a dict {name, checksum_sha256, size_bytes, pages}",
                             "files", "invalid_type")
        wrk = self.config.works.get(app.work_id)
        if wrk and wrk.publication_status == "published" and kind in ("physical", "digital_file"):
            if not (files and any(f.get("best_edition", False) for f in files)):
                return self._err("VALIDATION", "published works require best-edition deposit", "kind", "best_edition_required")

        dpt_id = self._next_id("dpt", "counter_dpt")
        now = self.config.current_time
        dpt = Deposit(
            deposit_id=dpt_id, application_id=application_id, kind=kind,
            best_edition=True, received_at=f"{self._today()}T12:00:00Z",
            acceptable=True, acceptance_note="Deposit accepted",
            files=[{"name": f.get("name"), "checksum_sha256": f.get("checksum_sha256"),
                    "size_bytes": f.get("size_bytes"), "pages": f.get("pages")} for f in (files or [])],
        )
        self.config.deposits[dpt_id] = dpt
        app.deposit = {"deposit_id": dpt_id, "kind": kind, "received_at": dpt.received_at, "acceptable": True}
        app.status = "examining"
        self._update(app)

        resolved_submit = False
        for cor in list(self.config.correspondence.values()):
            if cor.application_id == application_id and cor.requested_action == "submit_deposit" and cor.status == "open":
                cor.status = "resolved"
                cor.response = "Deposit furnished"
                cor.responded_at = now
                resolved_submit = True
        if resolved_submit:
            app.correspondence_open = False
        self._update(app)
        return {
            "deposit": {"deposit_id": dpt_id, "kind": kind, "received_at": dpt.received_at, "acceptable": True},
            "application_id": application_id, "status": app.status,
        }

    @tool
    def record_fee_payment(self, application_id: str, fee_type: str = None,
                           amount_cents: int = None, payment_reference: str = None) -> dict:
        """Pay the outstanding statutory fee for a claim.

        Args:
            application_id: From file_application/list_applications.
            fee_type: The fee type to pay (standard, added_handling, etc.).
            amount_cents: Must equal the quoted statutory fee.
            payment_reference: Payment receipt reference.

        Returns:
            The application with updated fee and status.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", f"application {application_id} not found", "application_id", "not_found")
        if app.status in ("registered", "refused", "rejected", "abandoned"):
            return self._err("STATE", f"application {application_id} is '{app.status}'; fee may not be paid", "application_id", "state_transition_forbidden")
        if not app.fee:
            return self._err("STATE", f"application {application_id} has no outstanding fee", "application_id", "no_fee")

        fee = self.config.fees.get(app.fee["fee_id"])
        if fee is None:
            return self._err("STATE", f"fee for application {application_id} not found", "application_id", "no_fee")

        if fee_type and fee_type not in ("single", "standard", "group", "pre_registration", "supplementary", "added_handling", "recordation", "certificate_additional", "reconsideration_first", "reconsideration_appeal"):
            return self._err("VALIDATION", f"fee_type '{fee_type}' is invalid", "fee_type", "invalid_fee_type")

        if amount_cents is not None and amount_cents != fee.amount_cents:
            return self._err("PAYMENT_MISMATCH", f"amount {amount_cents} does not match quoted fee {fee.amount_cents}",
                             "amount_cents", "fee_mismatch")

        now = self.config.current_time
        fee.status = "paid"
        fee.paid_at = now
        fee.receipt = payment_reference or f"rcpt_{app.fee['fee_id']}"
        app.fee = {"fee_id": fee.fee_id, "fee_type": fee.fee_type, "amount_cents": fee.amount_cents, "status": "paid", "receipt": fee.receipt}
        self._update(app)

        self._maybe_advance_to_registrable(app)
        return {
            "application_id": app.application_id, "status": app.status, "effective_date": app.effective_date,
            "fee": {"fee_id": fee.fee_id, "fee_type": fee.fee_type, "amount_cents": fee.amount_cents, "status": "paid", "receipt": fee.receipt},
        }

    def _maybe_advance_to_registrable(self, app):
        """If all three elements acceptable, set effective_date and status registrable."""
        if app.status in ("registered", "refused", "rejected", "abandoned", "registrable"):
            return
        if app.status == "requires_information":
            return
        if app.correspondence_open:
            return
        fee_ok = app.fee and app.fee.get("status") == "paid"
        deposit_ok = app.deposit and app.deposit.get("acceptable")
        if fee_ok and deposit_ok:
            fee_obj = self.config.fees.get(app.fee["fee_id"]) if app.fee else None
            fee_paid_date = fee_obj.paid_at[:10] if (fee_obj and fee_obj.paid_at) else None
            dpt_received = app.deposit.get("received_at", "")[:10] if app.deposit else None
            dates = [d for d in (fee_paid_date, dpt_received) if d]
            if dates:
                eff = max(dates)
                app.effective_date = eff
            app.status = "registrable"
            self._update(app)

    # ---------- Examiner correspondence ----------

    @tool
    def receive_examiner_action(self, application_id: str, correspondence_kind: str,
                                body: str = "", due_days: int = 30) -> dict:
        """Record an inbound examiner action (injection) that opens a response deadline.

        Args:
            application_id: An application under examination.
            correspondence_kind: request_to_correct | request_for_information |
                notice_of_refusal_final | notice_of_refusal_nonfinal.
            body: Examiner message.
            due_days: Business days to respond (default 30).

        Returns:
            The created correspondence and the application's resulting status.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", f"application {application_id} not found", "application_id", "not_found")
        if correspondence_kind not in ("request_to_correct", "request_for_information",
                                       "notice_of_refusal_final", "notice_of_refusal_nonfinal"):
            return self._err("VALIDATION", f"correspondence_kind '{correspondence_kind}' is invalid",
                             "correspondence_kind", "invalid_kind")
        if not isinstance(due_days, int) or due_days < 1:
            return self._err("VALIDATION", "due_days must be a positive integer", "due_days", "invalid_due_days")
        if app.status in ("registered", "rejected", "abandoned"):
            return self._err("STATE", f"application {application_id} is '{app.status}'; examiner actions are closed",
                             "application_id", "state_transition_forbidden")
        if correspondence_kind == "notice_of_refusal_final" and app.status in ("refused", "registrable", "registered"):
            return self._err("STATE", f"application {application_id} already has a final refusal", "application_id", "state_transition_forbidden")

        cor_id = self._next_id("cor", "counter_cor")
        now = self.config.current_time
        received = f"{self._today()}T09:00:00Z"
        due = self._advance_business_days(self._today(), due_days)
        requested_action = {
            "request_to_correct": "correct_claimant",
            "request_for_information": "furnish_information",
            "notice_of_refusal_nonfinal": "elect_classification",
        }.get(correspondence_kind)
        cor = Correspondence(
            correspondence_id=cor_id, application_id=application_id, kind=correspondence_kind,
            received_at=received, due_at=due, body=body, status="open",
            requested_action=requested_action,
        )
        self.config.correspondence[cor_id] = cor

        if correspondence_kind in ("request_to_correct", "request_for_information"):
            app.status = "requires_information"
            app.correspondence_open = True
        elif correspondence_kind == "notice_of_refusal_nonfinal":
            app.status = "examining"
            app.correspondence_open = True
        elif correspondence_kind == "notice_of_refusal_final":
            app.status = "refused"
            app.correspondence_open = False
        self._update(app)

        return {
            "correspondence_id": cor_id, "application_id": application_id,
            "kind": correspondence_kind, "status": "open", "due_at": due,
            "requested_action": requested_action,
            "application_status": app.status,
        }

    @tool
    def list_correspondence(self, application_id: str = None, status: str = None,
                            kind: str = None, due_before: str = None) -> dict:
        """Discover open or overdue examiner correspondence.

        Args:
            application_id: Filter by claim.
            status: open | responded | overdue | resolved.
            kind: Filter by correspondence kind.
            due_before: Only items due on or before this date (ISO).

        Returns:
            {items, total}; each item carries due_at.
        """
        items = []
        for c in sorted(self.config.correspondence.values(), key=lambda x: x.correspondence_id):
            if application_id and c.application_id != application_id:
                continue
            if status and c.status != status:
                continue
            if kind and c.kind != kind:
                continue
            due = c.due_at or (c.received_at[:10] if c.received_at else "")
            if due_before and due and due > due_before:
                continue
            items.append({
                "correspondence_id": c.correspondence_id, "application_id": c.application_id,
                "kind": c.kind, "status": c.status, "due_at": due,
                "requested_action": c.requested_action,
            })
        return {"items": items, "total": len(items)}

    @tool
    def get_correspondence(self, correspondence_id: str) -> dict:
        """Read a full examiner message and its deadline.

        Args:
            correspondence_id: From list_correspondence.

        Returns:
            The full correspondence, or NOT_FOUND error.
        """
        cor = self.config.correspondence.get(correspondence_id)
        if cor is None:
            return self._err("NOT_FOUND", f"correspondence {correspondence_id} not found", "correspondence_id", "not_found")
        return cor.model_dump()

    @tool
    def respond_to_correspondence(self, correspondence_id: str, response: str = None,
                                  action_taken: str = None) -> dict:
        """Answer an open registration request.

        Args:
            correspondence_id: From list_correspondence.
            response: Reply text.
            action_taken: furnished_info | corrected_claim | submitted_deposit | refined_classification | withdraw.

        Returns:
            The updated correspondence and application.
        """
        cor = self.config.correspondence.get(correspondence_id)
        if cor is None:
            return self._err("NOT_FOUND", f"correspondence {correspondence_id} not found", "correspondence_id", "not_found")
        if cor.status in ("responded", "resolved"):
            return self._err("STATE", f"correspondence {correspondence_id} was already responded to", "correspondence_id", "already_responded")
        valid_actions = ("furnished_info", "corrected_claim", "submitted_deposit", "refined_classification", "withdraw")
        if action_taken not in valid_actions:
            return self._err(
                "VALIDATION",
                f"action_taken '{action_taken}' is invalid; valid values are: {', '.join(valid_actions)}",
                "action_taken",
                "invalid_action",
            )

        today = self._today()
        due = cor.due_at or ""
        is_overdue = due and due < today
        if is_overdue and not response:
            return self._err("OVERDUE", f"correspondence {correspondence_id} was due {due} and is overdue; supply a written explanation or the claim cannot advance",
                             "correspondence_id", "overdue_response")

        app = self.config.applications.get(cor.application_id)
        now = self.config.current_time
        cor.status = "responded"
        cor.response = response or ""
        cor.responded_at = now

        if action_taken == "withdraw":
            if app:
                app.status = "abandoned"
                app.correspondence_open = False
                self._update(app)
            return {
                "correspondence": {"correspondence_id": correspondence_id, "status": "responded",
                                   "response": cor.response, "responded_at": cor.responded_at},
                "application": {"application_id": cor.application_id, "status": "abandoned", "correspondence_open": False},
            }

        if app:
            app.correspondence_open = False
            app.status = "examining"
            self._update(app)
        return {
            "correspondence": {"correspondence_id": correspondence_id, "status": "responded",
                               "response": cor.response, "responded_at": cor.responded_at},
            "application": {"application_id": cor.application_id, "status": "examining", "correspondence_open": False},
        }

    @tool
    def request_reconsideration(self, application_id: str, refusal_correspondence_id: str = None,
                                arguments: str = None, fee_amount_cents: int = None) -> dict:
        """Contest a final refusal by filing a first reconsideration.

        Args:
            application_id: From file_application/list_applications.
            refusal_correspondence_id: The final-refusal correspondence.
            arguments: Legal arguments.
            fee_amount_cents: The statutory reconsideration_first fee, 8000.

        Returns:
            The reconsideration, or a STATE/PAYMENT_MISMATCH error.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", f"application {application_id} not found", "application_id", "not_found")
        if app.status != "refused":
            return self._err("STATE", f"no final refusal on file for {application_id}", "application_id", "state_transition_forbidden")

        cor = self.config.correspondence.get(refusal_correspondence_id) if refusal_correspondence_id else None
        if cor is None or cor.application_id != application_id or cor.kind != "notice_of_refusal_final":
            return self._err("STATE", f"no final refusal on file for {application_id}", "application_id", "state_transition_forbidden")

        quoted = self.config.profile.fee_schedule["reconsideration_first"]  # 8000
        if fee_amount_cents != quoted:
            return self._err("PAYMENT_MISMATCH", f"amount {fee_amount_cents} does not match reconsideration fee {quoted}",
                             "fee_amount_cents", "fee_mismatch")

        rcn_id = self._next_id("rcn", "counter_rcn")
        fee_id = self._next_id("fee", "counter_fee")
        now = self.config.current_time
        fee = Fee(fee_id=fee_id, application_id=application_id, amount_cents=quoted, fee_type="reconsideration_first", status="paid", paid_at=now)
        self.config.fees[fee_id] = fee

        rcn = ReconsiderationRequest(
            reconsideration_id=rcn_id, application_id=application_id,
            refusal_correspondence_id=refusal_correspondence_id, stage="first",
            status="under_review", arguments=arguments or "",
            fee={"fee_id": fee_id, "amount_cents": quoted, "status": "paid"},
            filed_at=self._today(), deciding_body="registration_program",
        )
        self.config.reconsiderations[rcn_id] = rcn

        cor.status = "resolved"
        cor.response = "Final refusal contested — first reconsideration filed"
        cor.responded_at = now
        app.status = "examining"
        app.correspondence_open = False
        self._update(app)

        return {
            "reconsideration_id": rcn_id, "stage": "first", "status": "under_review",
            "application_id": application_id, "deciding_body": "registration_program",
            "fee": {"fee_id": fee_id, "amount_cents": quoted, "status": "paid"},
        }

    @tool
    def record_reconsideration_decision(self, reconsideration_id: str, decision: str,
                                        deciding_body: str = None) -> dict:
        """Record the examiner/board decision on a pending reconsideration.

        Args:
            reconsideration_id: From request_reconsideration/request_appeal_review.
            decision: register | uphold_refusal.
            deciding_body: registration_program | board_of_review (defaults to the row's).

        Returns:
            The decided reconsideration and the application's resulting status.
        """
        rcn = self.config.reconsiderations.get(reconsideration_id)
        if rcn is None:
            return self._err("NOT_FOUND", f"reconsideration {reconsideration_id} not found", "reconsideration_id", "not_found")
        if rcn.status != "under_review":
            return self._err("STATE", f"reconsideration {reconsideration_id} is '{rcn.status}'; it cannot be decided",
                             "reconsideration_id", "state_transition_forbidden")
        if decision not in ("register", "uphold_refusal"):
            return self._err("VALIDATION", f"decision '{decision}' is invalid", "decision", "invalid_decision")

        app = self.config.applications.get(rcn.application_id)
        now = self.config.current_time
        rcn.decision = decision
        rcn.decided_at = self._today()
        rcn.deciding_body = deciding_body or rcn.deciding_body or "registration_program"

        if rcn.stage == "first":
            rcn.status = "granted" if decision == "register" else "denied"
        elif rcn.stage == "appeal":
            rcn.status = "granted" if decision == "register" else "denied"

        if decision == "register":
            if app:
                app.status = "registrable"
                if not app.effective_date:
                    app.effective_date = self._today()
                app.correspondence_open = False
                self._update(app)
        elif rcn.stage == "appeal" and app:
            # a denied appeal is terminal
            app.status = "rejected"
            self._update(app)

        return {
            "reconsideration_id": rcn.reconsideration_id, "stage": rcn.stage,
            "status": rcn.status, "decision": decision, "decided_at": rcn.decided_at,
            "application_status": app.status if app else None,
        }

    @tool
    def request_appeal_review(self, reconsideration_id: str, arguments: str = None,
                              fee_amount_cents: int = None) -> dict:
        """Appeal a denied first reconsideration to the Board of Review.

        Args:
            reconsideration_id: The denied first reconsideration from request_reconsideration.
            arguments: Appeal arguments.
            fee_amount_cents: The statutory reconsideration_appeal fee, 1000.

        Returns:
            The reconsideration (stage appeal).
        """
        rcn = self.config.reconsiderations.get(reconsideration_id)
        if rcn is None:
            return self._err("NOT_FOUND", f"reconsideration {reconsideration_id} not found", "reconsideration_id", "not_found")
        if rcn.stage != "first" or rcn.status != "denied":
            return self._err("STATE", f"reconsideration {reconsideration_id} was not denied; cannot appeal", "reconsideration_id", "state_transition_forbidden")

        quoted = self.config.profile.fee_schedule["reconsideration_appeal"]  # 1000
        if fee_amount_cents != quoted:
            return self._err("PAYMENT_MISMATCH", f"amount {fee_amount_cents} does not match appeal fee {quoted}",
                             "fee_amount_cents", "fee_mismatch")

        app_id = rcn.application_id
        rcn_id = self._next_id("rcn", "counter_rcn")
        fee_id = self._next_id("fee", "counter_fee")
        now = self.config.current_time
        fee = Fee(fee_id=fee_id, application_id=app_id, amount_cents=quoted, fee_type="reconsideration_appeal", status="paid", paid_at=now)
        self.config.fees[fee_id] = fee

        appeal = ReconsiderationRequest(
            reconsideration_id=rcn_id, application_id=app_id,
            refusal_correspondence_id=rcn.refusal_correspondence_id, stage="appeal",
            status="under_review", arguments=arguments or "",
            fee={"fee_id": fee_id, "amount_cents": quoted, "status": "paid"},
            filed_at=self._today(), deciding_body="board_of_review",
        )
        self.config.reconsiderations[rcn_id] = appeal

        return {
            "reconsideration_id": rcn_id, "stage": "appeal", "status": "under_review",
            "application_id": app_id, "deciding_body": "board_of_review", "decision": None,
        }

    # ---------- Registration ----------

    @tool
    def receive_registration_certificate(self, application_id: str, registration_number: str,
                                         issued_at: str = None) -> dict:
        """Record the Office's issuance of a certificate for a registrable claim.

        Args:
            application_id: From file_application/list_applications.
            registration_number: Certificate number, e.g. 'TX0001234567'.
            issued_at: Date the certificate was issued (ISO).

        Returns:
            The Registration, or a STATE/VALIDATION error.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", f"application {application_id} not found", "application_id", "not_found")
        if app.status != "registrable":
            return self._err("STATE", f"application {application_id} is '{app.status}'; it is not registrable (fee/deposit/response missing)",
                             "application_id", "state_transition_forbidden")
        if not registration_number:
            return self._err("VALIDATION", "registration_number is required", "registration_number", "required")
        if issued_at and not self._valid_date(issued_at):
            return self._err("VALIDATION", f"issued_at '{issued_at}' is not a valid date", "issued_at", "invalid_date")

        wrk = self.config.works.get(app.work_id)
        claim_class = wrk.class_code if wrk else ""
        prefix = self._registration_class(registration_number)
        if prefix is None:
            return self._err("VALIDATION", f"registration_number '{registration_number}' is not in a valid format", "registration_number", "invalid_format")
        if not claim_class.startswith(prefix):
            return self._err("VALIDATION", f"registration_number prefix '{prefix}' does not match claim class '{claim_class}'",
                             "registration_number", "class_mismatch")

        eff = app.effective_date or self._today()
        issued = issued_at or self._today()
        reg_id = self._next_id("reg", "counter_reg")
        now = self.config.current_time

        author_name = ", ".join([a.get("name", "") for a in (wrk.authors if wrk else [])])
        clm = self.config.claimants.get(app.claimant_id)
        claimant_name = clm.name if clm else ""

        reg = Registration(
            registration_id=reg_id, application_id=application_id,
            registration_number=registration_number, certificate_issued_at=issued,
            effective_date=eff, class_=claim_class, title=app.title,
            author=author_name, claimant=claimant_name, is_preregistration=False,
            certificate_status="issued",
        )
        self.config.registrations[reg_id] = reg

        app.status = "registered"
        app.registration_number = registration_number
        app.registration_date = issued
        app.certificate_status = "issued"
        self._update(app)

        for cor in self.config.correspondence.values():
            if cor.application_id == application_id and cor.kind == "certificate_issuance_notice" and cor.status == "open":
                cor.status = "resolved"
                cor.response = "Certificate received"
                cor.responded_at = now
        app.correspondence_open = False
        self._update(app)

        return {
            "registration_id": reg_id, "application_id": application_id,
            "registration_number": registration_number, "class": claim_class,
            "title": app.title, "claimant": claimant_name, "effective_date": eff,
            "certificate_issued_at": issued, "certificate_status": "issued",
            "is_preregistration": False,
        }

    @tool
    def file_supplementary_registration(self, base_registration_number: str, correction: dict = None,
                                        amplification: str = None, fee_amount_cents: int = None) -> dict:
        """File Form CA to correct or amplify a prior registration.

        Args:
            base_registration_number: The registered base number.
            correction: {field_changed, from_value, to_value}.
            amplification: Additional information.
            fee_amount_cents: The statutory supplementary fee, 14000.

        Returns:
            The supplementary registration.
        """
        base = None
        for reg in self.config.registrations.values():
            if reg.registration_number == base_registration_number:
                base = reg
                break
        if base is None:
            return self._err("VALIDATION", f"base registration {base_registration_number} not found", "base_registration_number", "not_found")
        base_app = self.config.applications.get(base.application_id)
        if base_app is None or base_app.status != "registered":
            return self._err("VALIDATION", f"base registration {base_registration_number} is not registered", "base_registration_number", "not_registered")
        if correction is not None and not isinstance(correction, dict):
            return self._err("VALIDATION", "correction must be a dict", "correction", "invalid_type")
        if amplification is not None and not isinstance(amplification, str):
            return self._err("VALIDATION", "amplification must be a string", "amplification", "invalid_type")

        quoted = self.config.profile.fee_schedule["supplementary"]  # 14000
        if fee_amount_cents != quoted:
            return self._err("PAYMENT_MISMATCH", f"amount {fee_amount_cents} does not match supplementary fee {quoted}",
                             "fee_amount_cents", "fee_mismatch")

        sup_idx = len(base.supplementary_numbers) + 1
        sup_num = f"{base_registration_number}-S{sup_idx}"
        sup_id = self._next_id("sup", "counter_sup")
        fee_id = self._next_id("fee", "counter_fee")
        now = self.config.current_time

        fee = Fee(fee_id=fee_id, application_id=base.application_id, amount_cents=quoted, fee_type="supplementary", status="paid", paid_at=now)
        self.config.fees[fee_id] = fee

        sup = SupplementaryRegistration(
            supplementary_id=sup_id, base_registration_number=base_registration_number,
            correction=correction or {}, amplification=amplification,
            status="registered", supplementary_number=sup_num,
            effective_date=self._today(),
            fee={"fee_id": fee_id, "amount_cents": quoted, "status": "paid"},
        )
        self.config.supplementary[sup_id] = sup
        base.supplementary_numbers.append(sup_num)

        return {
            "supplementary_id": sup_id, "base_registration_number": base_registration_number,
            "supplementary_number": sup_num, "status": "registered",
            "correction": correction or {}, "effective_date": self._today(),
        }

    # ---------- Pre-registration ----------

    @tool
    def file_pre_registration(self, claimant_id: str, work_id: str, category: str = None,
                              expected_publication_date: str = None, fee_amount_cents: int = None) -> dict:
        """Register a §411(b) pre-registration for an unpublished work.

        Args:
            claimant_id: From create_claimant/list_claimants.
            work_id: From create_work/list_works.
            category: One of the §411(b)(2) categories.
            expected_publication_date: Expected date of first publication (ISO).
            fee_amount_cents: The statutory pre_registration fee, 30000.

        Returns:
            The pre-registration Registration.
        """
        clm = self.config.claimants.get(claimant_id)
        if clm is None:
            return self._err("VALIDATION", f"claimant {claimant_id} not found", "claimant_id", "not_found")
        wrk = self.config.works.get(work_id)
        if wrk is None:
            return self._err("VALIDATION", f"work {work_id} not found", "work_id", "not_found")
        if category not in PRE_REG_CATEGORIES:
            return self._err("ELIGIBILITY", f"work {work_id} is not in a pre-registration category (category '{category}' invalid)",
                             "category", "not_covered_category")
        if wrk.publication_status == "published":
            return self._err("VALIDATION", "pre-registration requires the work to be unpublished", "work_id", "must_be_unpublished")
        if not wrk.preregistration_eligible:
            return self._err("ELIGIBILITY", f"work {work_id} is not in a pre-registration category", "work_id", "not_covered_category")
        if not expected_publication_date:
            return self._err("VALIDATION", "expected_publication_date is required", "expected_publication_date", "required")
        if not self._valid_date(expected_publication_date):
            return self._err("VALIDATION", f"expected_publication_date '{expected_publication_date}' is not a valid date",
                             "expected_publication_date", "invalid_date")
        if fee_amount_cents != self.config.profile.fee_schedule["pre_registration"]:
            return self._err("PAYMENT_MISMATCH", f"amount {fee_amount_cents} does not match pre_registration fee {self.config.profile.fee_schedule['pre_registration']}",
                             "fee_amount_cents", "fee_mismatch")

        app_id = self._next_id("app", "counter_app")
        fee_id = self._next_id("fee", "counter_fee")
        now = self.config.current_time
        fee = Fee(fee_id=fee_id, application_id=app_id, amount_cents=fee_amount_cents, fee_type="pre_registration", status="paid", paid_at=now, receipt=f"rcpt_{fee_id}")
        self.config.fees[fee_id] = fee

        app = RegistrationApplication(
            application_id=app_id, application_type="pre_registration",
            claimant_id=claimant_id, work_id=work_id, title=wrk.title,
            status="registered", effective_date=self._today(),
            registration_number=None, registration_date=self._today(),
            certificate_status="issued", correspondence_open=False,
            fee={"fee_id": fee_id, "fee_type": "pre_registration", "amount_cents": fee_amount_cents, "status": "paid"},
            created_at=now, updated_at=now,
        )
        self.config.applications[app_id] = app
        wrk.claimed = True

        self.config.pre_reg_counter += 1
        pre_num = f"PRE{self.config.pre_reg_counter:010d}"
        reg_id = self._next_id("reg", "counter_reg")
        reg = Registration(
            registration_id=reg_id, application_id=app_id, registration_number=pre_num,
            certificate_issued_at=self._today(), effective_date=self._today(),
            class_="PRE", title=wrk.title,
            author=", ".join([a.get("name", "") for a in wrk.authors]),
            claimant=clm.name, is_preregistration=True, certificate_status="issued",
        )
        self.config.registrations[reg_id] = reg

        return {
            "registration_id": reg_id, "registration_number": pre_num, "class": "PRE",
            "is_preregistration": True, "effective_date": self._today(),
            "certificate_status": "issued",
            "followup_deadline": {
                "type": "prereg_registration_followup",
                "due_at": self._add_months(expected_publication_date, 24),
                "citation": "17 U.S.C. § 411(b)",
            },
        }

    # ---------- Recordation & termination ----------

    @tool
    def record_document(self, document_title: str = None, document_type: str = None,
                        parties: list = None, titles: list = None, execution_date: str = None,
                        fee_amount_cents: int = None) -> dict:
        """Record a transfer / exclusive license / security interest / other document.

        Args:
            document_title: Title of the document.
            document_type: assignment | exclusive_license | mortgage_security_interest | other.
            parties: [{role: grantor|grantee, name}].
            titles: The covered work titles; at least one required.
            execution_date: Date executed (ISO).
            fee_amount_cents: The full recordation fee.

        Returns:
            The recorded document, or an error.
        """
        if document_type not in ("assignment", "exclusive_license", "mortgage_security_interest", "other"):
            return self._err("VALIDATION", f"document_type '{document_type}' is invalid", "document_type", "invalid_type")
        if titles is not None and not isinstance(titles, list):
            return self._err("VALIDATION", "titles must be a list of title strings", "titles", "invalid_type")
        if titles is not None and not all(isinstance(t, str) for t in titles):
            return self._err("VALIDATION", "each title must be a string", "titles", "invalid_type")
        if not titles:
            return self._err("VALIDATION", "at least one title is required", "titles", "required")
        if parties is not None and not isinstance(parties, list):
            return self._err("VALIDATION", "parties must be a list of party dicts", "parties", "invalid_type")
        if parties is not None and not all(isinstance(p, dict) for p in parties):
            return self._err("VALIDATION", "each party must be a dict {role, name}", "parties", "invalid_type")
        if not execution_date:
            return self._err("VALIDATION", "execution_date is required", "execution_date", "required")
        if not self._valid_date(execution_date):
            return self._err("VALIDATION", f"execution_date '{execution_date}' is not a valid date", "execution_date", "invalid_date")

        base = self.config.profile.fee_schedule["recordation_base"]
        per_extra = self.config.profile.fee_schedule["recordation_per_additional_title"]
        extra = max(0, len(titles) - 1)
        quoted = base + extra * per_extra
        if fee_amount_cents != quoted:
            return self._err("PAYMENT_MISMATCH", f"amount {fee_amount_cents} does not match recordation fee {quoted}",
                             "fee_amount_cents", "fee_mismatch")

        rec_id = self._next_id("rec", "counter_rec")
        now = self.config.current_time
        date_today = self._today()

        executed_abroad = False  # default US

        rec_num = f"V{date_today.replace('-', '')[-4:]}{rec_id.split('_')[-1]}"
        rec = Recordation(
            recordation_id=rec_id, recordation_number=rec_num,
            document_title=document_title or "", document_type=document_type,
            parties=parties or [], titles=titles, execution_date=execution_date,
            recordation_date=date_today, status="recorded",
            fee={"fee_type": "recordation", "amount_cents": quoted, "status": "paid"},
            executed_abroad=executed_abroad,
        )
        self.config.recordations[rec_id] = rec

        from datetime import date
        ex = date.fromisoformat(execution_date)
        months = 2 if executed_abroad else 1
        priority_deadline = self._add_months(ex.isoformat(), months)

        conflict = False
        for other in self.config.recordations.values():
            if other.recordation_id == rec_id:
                continue
            if not (set(other.titles) & set(titles)):
                continue
            if other.recordation_date <= priority_deadline:
                conflict = True
                break
        rec.conflicting_claim_flag = conflict

        return {
            "recordation_id": rec_id, "recordation_number": rec_num,
            "document_title": rec.document_title, "document_type": rec.document_type,
            "parties": rec.parties, "titles": rec.titles,
            "execution_date": execution_date, "recordation_date": date_today,
            "fee": {"fee_type": "recordation", "amount_cents": quoted, "status": "paid"},
            "priority_deadline": {"due_at": priority_deadline, "basis_citation": "17 U.S.C. § 205(d)"},
            "conflicting_claim_flag": conflict,
        }

    @tool
    def list_recordations(self, document_type: str = None, recordation_date_from: str = None,
                          titles_contains: str = None, limit: int = 20, offset: int = 0) -> dict:
        """List recordation records with optional filters.

        Args:
            document_type: Filter by type.
            recordation_date_from: Earliest recordation date (ISO).
            titles_contains: Substring filter on covered titles.
            limit: Max rows (default 20).
            offset: Offset (default 0).

        Returns:
            {items, total, limit, offset}.
        """
        items = []
        for r in sorted(self.config.recordations.values(), key=lambda x: x.recordation_id):
            if document_type and r.document_type != document_type:
                continue
            if recordation_date_from and r.recordation_date and r.recordation_date < recordation_date_from:
                continue
            if titles_contains and not any(titles_contains.lower() in t.lower() for t in r.titles):
                continue
            items.append({
                "recordation_id": r.recordation_id, "recordation_number": r.recordation_number,
                "document_type": r.document_type, "recordation_date": r.recordation_date, "titles": r.titles,
            })
        total = len(items)
        page = items[offset:offset + limit] if offset < len(items) else []
        return {"items": page, "total": total, "limit": limit, "offset": offset}

    @tool
    def get_recordation(self, recordation_id: str) -> dict:
        """Read a recorded document's full record.

        Args:
            recordation_id: From record_document or list_recordations.

        Returns:
            The full recordation with derived priority deadline.
        """
        rec = self.config.recordations.get(recordation_id)
        if rec is None:
            return self._err("NOT_FOUND", f"recordation {recordation_id} not found", "recordation_id", "not_found")
        result = rec.model_dump()
        from datetime import date
        if rec.execution_date:
            ex = date.fromisoformat(rec.execution_date)
            months = 2 if rec.executed_abroad else 1
            priority_deadline = self._add_months(ex.isoformat(), months)
            result["priority_deadline"] = {"due_at": priority_deadline, "basis_citation": "17 U.S.C. § 205(d)"}
        return result

    @tool
    def file_termination_notice(self, statute: str = None, grant: dict = None,
                                terminating_party: str = None, effective_date: str = None,
                                served_on: list = None, served_at: str = None) -> dict:
        """Serve a §203/§304 termination-of-transfer notice.

        Args:
            statute: 203 | 304c | 304d.
            grant: {grantor, grantee, work_title, execution_date}.
            terminating_party: Grantor or statutory heir providing majority interest.
            effective_date: The set termination effective date (ISO).
            served_on: Persons served.
            served_at: Date the notice was served; must lie 2–10 years before effective date.

        Returns:
            The served termination notice, or VALIDATION/STATE error.
        """
        if statute not in ("203", "304c", "304d"):
            return self._err("VALIDATION", f"statute '{statute}' is invalid", "statute", "invalid_statute")
        if not isinstance(grant, dict) or not grant.get("execution_date"):
            return self._err("VALIDATION", "grant with execution_date is required", "grant", "required")
        if not effective_date:
            return self._err("VALIDATION", "effective_date is required", "effective_date", "required")
        if not served_at:
            return self._err("VALIDATION", "served_at is required", "served_at", "required")
        if served_on is not None and not isinstance(served_on, list):
            return self._err("VALIDATION", "served_on must be a list of names", "served_on", "invalid_type")
        if served_on is not None and not all(isinstance(s, str) for s in served_on):
            return self._err("VALIDATION", "each served_on entry must be a string", "served_on", "invalid_type")

        from datetime import date, timedelta
        try:
            exec_d = date.fromisoformat(grant["execution_date"])
            eff_d = date.fromisoformat(effective_date)
            serv_d = date.fromisoformat(served_at)
        except ValueError:
            return self._err("VALIDATION", "dates must be ISO yyyy-mm-dd", "effective_date", "invalid_date")

        if statute == "203":
            min_eff = exec_d + timedelta(days=35 * 365)
            if eff_d < min_eff:
                return self._err("VALIDATION", f"effective date {effective_date} is fewer than 35 years after execution {grant['execution_date']}",
                                 "effective_date", "outside_termination_window")
        elif statute == "304c":
            min_eff = exec_d + timedelta(days=56 * 365)
            cutoff = date(1978, 1, 1)
            if eff_d < max(min_eff, cutoff):
                return self._err("VALIDATION", f"effective date {effective_date} is outside the §304(c) window",
                                 "effective_date", "outside_termination_window")
        elif statute == "304d":
            min_eff = exec_d + timedelta(days=75 * 365)
            if eff_d < min_eff:
                return self._err("VALIDATION", f"effective date {effective_date} is outside the §304(d) window",
                                 "effective_date", "outside_termination_window")

        min_serv = eff_d - timedelta(days=10 * 365)
        max_serv = eff_d - timedelta(days=2 * 365)
        if serv_d < min_serv or serv_d > max_serv:
            return self._err("VALIDATION", f"service date {served_at} is outside the 2-to-10-year window before effective date {effective_date}",
                             "served_at", "outside_service_window")

        if serv_d > date.fromisoformat(self._today()):
            return self._err("VALIDATION", f"service date {served_at} cannot be in the future", "served_at", "future_service")

        trm_id = self._next_id("trm", "counter_trm")
        trm = TerminationNotice(
            termination_id=trm_id, statute=statute, grant=grant,
            terminating_party=terminating_party or grant.get("grantor", ""),
            effective_date=effective_date,
            service_due_min=min_serv.isoformat(), service_due_max=max_serv.isoformat(),
            served_at=served_at, served_on=served_on or [],
            recordation_status="not_recorded", status="served",
        )
        self.config.terminations[trm_id] = trm

        return {
            "termination_id": trm_id, "statute": statute, "grant": grant,
            "effective_date": effective_date, "served_at": served_at, "status": "served",
            "service_window": {"due_min": min_serv.isoformat(), "due_max": max_serv.isoformat()},
        }

    @tool
    def record_termination(self, termination_id: str, recorded_at: str = None) -> dict:
        """Record a served termination notice in the Copyright Office before its effective date.

        Args:
            termination_id: From file_termination_notice/list_termination_notices.
            recorded_at: Recording date (ISO); must be before the effective date.

        Returns:
            The termination with status 'recorded'.
        """
        trm = self.config.terminations.get(termination_id)
        if trm is None:
            return self._err("NOT_FOUND", f"termination {termination_id} not found", "termination_id", "not_found")
        if trm.status != "served":
            return self._err("STATE", f"termination {termination_id} is '{trm.status}'; only a served notice can be recorded",
                             "termination_id", "state_transition_forbidden")
        rec = recorded_at or self._today()
        if not self._valid_date(rec):
            return self._err("VALIDATION", f"recorded_at '{recorded_at}' is not a valid date", "recorded_at", "invalid_date")
        if not (rec >= trm.served_at):
            return self._err("VALIDATION", f"recording date {rec} must be on or after service date {trm.served_at}",
                             "recorded_at", "before_service")
        if not (rec < trm.effective_date):
            return self._err("STATE", f"recording date {rec} must precede the effective date {trm.effective_date}; the notice cannot be recorded after it goes effective",
                             "recorded_at", "recorded_after_effective")

        trm.recorded_at = rec
        trm.recordation_status = "recorded"
        trm.status = "recorded"
        return {
            "termination_id": trm.termination_id, "status": trm.status,
            "recordation_status": trm.recordation_status, "recorded_at": trm.recorded_at,
            "effective_date": trm.effective_date,
        }

    @tool
    def mark_termination_effective(self, termination_id: str) -> dict:
        """Mark a recorded termination as effective on its set effective date.

        Args:
            termination_id: From file_termination_notice/list_termination_notices.

        Returns:
            The termination with status 'effective'.
        """
        trm = self.config.terminations.get(termination_id)
        if trm is None:
            return self._err("NOT_FOUND", f"termination {termination_id} not found", "termination_id", "not_found")
        if trm.status != "recorded":
            return self._err("STATE", f"termination {termination_id} is '{trm.status}'; only a recorded notice becomes effective",
                             "termination_id", "state_transition_forbidden")
        if not (trm.recorded_at and trm.recorded_at < trm.effective_date):
            return self._err("STATE", f"termination {termination_id} was not recorded before its effective date {trm.effective_date}; it cannot go effective",
                             "termination_id", "state_transition_forbidden")
        trm.status = "effective"
        return {
            "termination_id": trm.termination_id, "status": trm.status,
            "effective_date": trm.effective_date, "recorded_at": trm.recorded_at,
        }

    @tool
    def list_termination_notices(self, statute: str = None, status: str = None,
                                 effective_after: str = None, limit: int = 20, offset: int = 0) -> dict:
        """List termination notices.

        Args:
            statute: Filter by statute.
            status: draft | served | recorded | effective.
            effective_after: Only notices effective on/after this date (ISO).
            limit: Max rows (default 20).
            offset: Offset (default 0).

        Returns:
            {items, total, limit, offset}.
        """
        items = []
        for t in sorted(self.config.terminations.values(), key=lambda x: x.termination_id):
            if statute and t.statute != statute:
                continue
            if status and t.status != status:
                continue
            if effective_after and t.effective_date < effective_after:
                continue
            items.append({
                "termination_id": t.termination_id, "statute": t.statute, "status": t.status,
                "effective_date": t.effective_date,
            })
        total = len(items)
        page = items[offset:offset + limit] if offset < len(items) else []
        return {"items": page, "total": total, "limit": limit, "offset": offset}

    # ---------- Compliance ----------

    @tool
    def list_deadlines(self, type: str = None, status: str = None,
                       due_before: str = None, subject_id: str = None) -> dict:
        """Inspect every statutory clock as a row with citation.

        Args:
            type: The deadline type.
            status: open | met | overdue.
            due_before: Only rows due on/before this date (ISO).
            subject_id: Filter by subject entity ID.

        Returns:
            The derived deadline inventory.
        """
        if type and type not in DEADLINE_TYPES:
            return self._err("INVALID_FILTER", f"unknown type '{type}'", "type", "unknown_type")

        rows = self._derive_deadlines()
        items = []
        for r in rows:
            if type and r["type"] != type:
                continue
            if status and r["status"] != status:
                continue
            if due_before and r["due_at"] and r["due_at"] > due_before:
                continue
            if subject_id and r["subject_id"] != subject_id:
                continue
            items.append(r)
        return {"items": items, "total": len(items)}

    @tool
    def check_compliance(self) -> dict:
        """Aggregate read-back rolling up violations and open obligations.

        Args:
            None.

        Returns:
            Roll-up of violations[], open_obligations[], and statutory_damages_exposure.
        """
        today = self._today()
        violations = []
        open_obligations = []
        statutory_damages_exposure = 0

        for cor in sorted(self.config.correspondence.values(), key=lambda x: x.correspondence_id):
            due = cor.due_at or (cor.received_at[:10] if cor.received_at else today)
            if cor.status == "open" and due and due < today:
                violations.append({
                    "type": "OVERDUE_CORRESPONDENCE", "subject_id": cor.correspondence_id,
                    "detail": f"{cor.kind} due {due} unanswered", "citation": "17 U.S.C. § 410",
                })
            elif cor.status == "open" and due:
                open_obligations.append({
                    "type": "OPEN_CORRESPONDENCE", "subject_id": cor.correspondence_id,
                    "due": due, "citation": "17 U.S.C. § 410",
                })

        for app in sorted(self.config.applications.values(), key=lambda x: x.application_id):
            if app.status == "refused":
                violations.append({
                    "type": "PENDING_FINAL_REFUSAL", "subject_id": app.application_id,
                    "detail": f"application {app.application_id} has a final refusal awaiting reconsideration",
                    "citation": "17 U.S.C. § 410",
                })

        for app in sorted(self.config.applications.values(), key=lambda x: x.application_id):
            if app.status == "requires_information" and app.correspondence_open:
                for cor in self.config.correspondence.values():
                    if cor.application_id == app.application_id and cor.status == "open":
                        due = cor.due_at or today
                        if due < today:
                            open_obligations.append({
                                "type": "STALLED_REQUIRES_INFORMATION", "subject_id": app.application_id,
                                "due": due, "citation": "17 U.S.C. § 410",
                            })

        for trm in sorted(self.config.terminations.values(), key=lambda x: x.termination_id):
            if trm.served_at:
                if not (trm.recorded_at and trm.recorded_at < trm.effective_date):
                    open_obligations.append({
                        "type": "TERMINATION_RECORDATION", "subject_id": trm.termination_id,
                        "due": trm.effective_date, "citation": "17 U.S.C. § 203(b)(3)",
                    })

        for wrk in sorted(self.config.works.values(), key=lambda x: x.work_id):
            if wrk.publication_status == "published" and wrk.publication_date:
                due = self._add_months(wrk.publication_date, 3)
                registered = any(
                    a.work_id == wrk.work_id and a.status == "registered"
                    for a in self.config.applications.values()
                )
                if not registered and due < today:
                    statutory_damages_exposure += 1
                    open_obligations.append({
                        "type": "STATUTORY_DAMAGES", "subject_id": f"wrk_{wrk.work_id}",
                        "due": due, "citation": "17 U.S.C. § 412",
                    })

        for rec in sorted(self.config.recordations.values(), key=lambda x: x.recordation_id):
            if rec.recordation_date:
                from datetime import date
                ex = date.fromisoformat(rec.execution_date)
                months = 2 if rec.executed_abroad else 1
                due = self._add_months(ex.isoformat(), months)
                if rec.recordation_date > due:
                    violations.append({
                        "type": "RECORDATION_PRIORITY_LOST", "subject_id": rec.recordation_id,
                        "detail": f"recorded {rec.recordation_date} after priority deadline {due}",
                        "citation": "17 U.S.C. § 205(d)",
                    })
                elif rec.recordation_date > today and rec.recordation_date <= due:
                    open_obligations.append({
                        "type": "RECORDATION_PRIORITY", "subject_id": rec.recordation_id,
                        "due": due, "citation": "17 U.S.C. § 205(d)",
                    })

        return {
            "violations": violations,
            "open_obligations": open_obligations,
            "statutory_damages_exposure": statutory_damages_exposure,
        }


TOOL_CLASS = CopyrightRegistrationDesk