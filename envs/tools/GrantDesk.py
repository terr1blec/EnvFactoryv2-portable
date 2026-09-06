"""GrantDesk — California ASES Universal Grant Application (ASSIST-style).

The environment reproduces the CDE ASES Universal Grant application workflow:
cover page and contacts, site requests by CDS code, an object-series budget with
auto-calculated indirect cost, a statutory local-match plan, a 12-section
program narrative, supporting documents (letters, MOUs, blue-ink Certified
Assurances), and an on-time packet submission. Hidden statutory rules (Intent to
Apply gate, facilities-match cap, 85/15 fiscal ratio, FRPM priority, training
requirement) determine whether the application is disqualified, complete, or
awarded after the notification date.
"""

from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------


class FundingCycle(BaseModel):
    """The RFA itself — immutable reference data the agent can read."""

    cycle_id: str = Field(default="ASES-2026-27", description="RFA identifier, e.g. ASES-2026-27; immutable reference data.")
    program_name: str = Field(default="After School Education and Safety (ASES) Universal Grant", description="Program name per CDE funding profile.")
    fy: str = Field(default="2026-27", description="Funded fiscal year; award funding begins July 1 of that FY.")
    date_available: str = Field(default="2026-01-14", description="RFA release date; the simulation clock starts on this date.")
    intent_to_apply_due: str = Field(default="2026-02-06", description="Deadline for the Intent to Apply; late submissions are flagged and not considered.")
    application_due: str = Field(default="2026-02-24T16:00:00", description="Electronic application due datetime; submission must occur by this time.")
    forms_disabled_at: str = Field(default="2026-02-24T16:30:00", description="30 minutes after application_due; ASSIST forms are disabled after this time.")
    notification_date: str = Field(default="2026-05-15", description="Award announcement date; review result is finalized on this date.")
    total_available: float = Field(default=540034000.0, ge=0, description="Total state funding available for the cycle in dollars.")
    daily_rate: float = Field(default=10.18, ge=0, description="Allocation rate, $10.18 per student per day.")
    elementary_max: float = Field(default=152612.13, ge=0, description="Maximum grant per elementary site, $152,612.13.")
    middle_max: float = Field(default=203482.84, ge=0, description="Maximum grant per middle school site, $203,482.84.")
    min_site_grant: float = Field(default=29484.0, ge=0, description="Minimum base after-school grant per site, $29,484.00.")
    large_school_threshold_elem: int = Field(default=600, ge=0, description="Elementary enrollment above this qualifies for the large-school adjustment.")
    large_school_threshold_mid: int = Field(default=900, ge=0, description="Middle enrollment above this qualifies for the large-school adjustment.")
    large_school_per_pupil: float = Field(default=113.0, ge=0, description="Additional $113 per pupil above the threshold for large schools.")
    match_fraction: float = Field(default=0.3333333333333333, ge=0, le=1, description="Required local match fraction of the grant, 1/3.")
    facilities_share_of_match: float = Field(default=0.25, ge=0, le=1, description="Facilities/space may satisfy at most 25% of the required local contribution.")
    indirect_cap: float = Field(default=0.05, ge=0, le=1, description="Indirect cost rate cap, 5% or the CDE-approved rate, whichever is less.")
    admin_cap: float = Field(default=0.15, ge=0, le=1, description="Administrative plus indirect costs may not exceed 15% of the grant; direct services must be at least 85%.")
    frpm_priority_threshold: float = Field(default=0.50, ge=0, le=1, description="Funding priority threshold, 50% of pupils FRPM-eligible.")
    sacs_resource_code: str = Field(default="6010 / 8590", description="State accounting resource/revenue codes.")


class ApplicantAgency(BaseModel):
    """The LEA (or co-applicant) applying for funds."""

    agency_id: str = Field(default="lea_01", description="Internal ID, prefix lea_; immutable.")
    name: str = Field(default="San Benito Valley Unified School District", description="LEA name.")
    agency_type: str = Field(default="school_district", description="school_district | county_office | direct_funded_charter | government_agency | nonprofit.")
    cd_code: str = Field(default="2764527", description="7-digit County-District code; required for LEA applicants.")
    fein: str = Field(default="951234567", description="9-digit Federal Employer Identification Number.")
    calpads_verified: bool = Field(default=True, description="Whether the LEA has verifiable prior-FY CALPADS data; hidden; required for consideration.")
    approved_indirect_rate: float = Field(default=0.05, ge=0, le=0.05, description="CDE-approved indirect cost rate used by the budget auto-calc, capped at 5%; hidden.")
    is_non_lea: bool = Field(default=False, description="True for nonprofit/government agencies; drives the Authorized-Agent requirement.")


class Application(BaseModel):
    """One ASSIST application; the AIN is printed at the top of the forms."""

    app_id: str = Field(default="", description="Application Identification Number (AIN), e.g. 27-64527-6010231-26.")
    cycle_id: str = Field(default="ASES-2026-27", description="FK to the FundingCycle.")
    agency_id: str = Field(default="lea_01", description="FK to the ApplicantAgency.")
    status: str = Field(default="draft", description="Lifecycle: draft -> in_progress -> assist_submitted -> packet_submitted -> under_review -> complete | awarded | disqualified.")
    created_at: Optional[str] = Field(default=None, description="Creation timestamp, set by start_application.")
    submitted_at: Optional[str] = Field(default=None, description="Set when submit_application succeeds; null before.")
    intent_to_apply_submitted: bool = Field(default=False, description="Whether the Intent to Apply was submitted.")
    intent_to_apply_late: bool = Field(default=False, description="True when the Intent to Apply was submitted after the deadline; causes disqualification.")
    training_completed: bool = Field(default=False, description="True after complete_training; required before submit_application succeeds.")
    current_day: str = Field(default="2026-01-14", description="Simulation clock date; starts at date_available and advances only via advance_time.")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool calls; when the limit is reached is_active becomes false.")
    is_active: bool = Field(default=True, description="False when awarded, disqualified, or the call limit is reached.")
    review: Optional[str] = Field(default=None, description="FK to ReviewOutcome; set when the application enters under_review.")


class Contact(BaseModel):
    """ASSIST Cover Page contact."""

    contact_id: str = Field(default="", description="Internal ID, prefix ctc_; immutable.")
    app_id: str = Field(default="", description="FK to the parent Application.")
    contact_type: str = Field(default="", description="authorized_agent | fiscal | program | co_applicant | superintendent | other | sub_contractor.")
    name: str = Field(default="", description="Full name; no abbreviated address words such as Rd. or St.")
    title: str = Field(default="", description="Job title.")
    phone: str = Field(default="", description="Contact phone number.")
    email: str = Field(default="", description="Contact email address.")
    address: str = Field(default="", description="Mailing address, non-abbreviated.")
    is_final: bool = Field(default=False, description="True once the Cover Page is Save as Final.")


class Partner(BaseModel):
    """Community partner backing the program."""

    partner_id: str = Field(default="", description="Internal ID, prefix prt_; immutable.")
    name: str = Field(default="", description="Organization name.")
    partner_type: str = Field(default="", description="city_agency | nonprofit | county_office | private | school.")
    role: str = Field(default="", description="co_applicant | subcontractor | in_kind_provider | supporter.")
    letter_of_support: Optional[str] = Field(default=None, description="FK to a SupportingDocument; documents cash donations and partnership commitments.")
    mou: Optional[str] = Field(default=None, description="Optional FK to an MOU SupportingDocument.")
    committed_in_kind: float = Field(default=0.0, ge=0, description="Dollar value of services the partner commits, usable in the MatchPlan.")


class SiteRequest(BaseModel):
    """A school added on the Grant Requests Page by 14-digit CDS code."""

    site_id: str = Field(default="", description="Internal ID, prefix sit_; immutable.")
    app_id: str = Field(default="", description="FK to the parent Application.")
    cds_code: str = Field(default="", description="14-digit County-District-School code; must exist in the school catalog.")
    school_name: str = Field(default="", description="Derived from the catalog.")
    school_type: str = Field(default="", description="elementary | middle; derived from grades served.")
    grades_served: str = Field(default="", description="Grade span, e.g. TK-5 or 6-8.")
    frpm_percent: float = Field(default=0.0, ge=0, le=1, description="Free/reduced-price meal fraction; drives FRPM funding priority (>= 50%).")
    enrollment: int = Field(default=0, ge=0, description="Total enrollment; >600 elementary / >900 middle enables the large-school adjustment.")
    proposed_days: int = Field(default=180, ge=1, description="Days the program operates per year.")
    proposed_daily_attendance: int = Field(default=0, ge=0, description="Proposed students served daily; 0 until funds are requested.")
    requested_amount: float = Field(default=0.0, ge=0, description="Computed as days x daily attendance x 10.18 plus large-school adjustment; capped per site type.")
    large_school_adjustment: float = Field(default=0.0, ge=0, description="max(0, enrollment - threshold) x 113 for large schools.")
    status: str = Field(default="draft", description="draft | final; final is set by finalize_grant_requests.")
    funding_type: str = Field(default="after_school_base", description="after_school_base, the only funding type for the ASES application.")


class BudgetLineItem(BaseModel):
    """One Budget-Core line item."""

    line_id: str = Field(default="", description="Internal ID, prefix bli_; immutable.")
    object_series: int = Field(default=0, description="California object series: 1000 | 2000 | 3000 | 4000 | 5000 | 5100 | 7300.")
    amount: float = Field(default=0.0, ge=0, description="Budgeted amount for the line.")
    description: str = Field(default="", description="Description for each budgeted line item.")
    indirect_amount: float = Field(default=0.0, ge=0, description="Auto-calculated indirect cost associated with the line.")
    is_auto: bool = Field(default=False, description="True for the 7300 indirect line.")


class Budget(BaseModel):
    """The ASSIST Budget-Core."""

    budget_id: str = Field(default="", description="Internal ID, prefix bdg_; immutable.")
    app_id: str = Field(default="", description="FK to the parent Application.")
    total_requested: float = Field(default=0.0, ge=0, description="Sum of site requested amounts; the Budget-Core total must equal this value.")
    is_final: bool = Field(default=False, description="True after Save as Final.")
    lines: List[BudgetLineItem] = Field(default_factory=list, description="BudgetLineItems; the 7300 line is auto-calculated.")


class MatchItem(BaseModel):
    """One local-match contribution tied to a specific site."""

    item_id: str = Field(default="", description="Internal ID, prefix mit_; immutable.")
    site_id: str = Field(default="", description="FK (match is site-specific).")
    category: str = Field(default="", description="cash_donation | in_kind_staff_time | usda_snack_supper | volunteer_time | lcap_funds | elop_funds | facilities_space | donated_materials.")
    amount: float = Field(default=0.0, ge=0, description="Dollar value of the contribution.")
    is_facilities: bool = Field(default=False, description="True when category = facilities_space; counts against facilities_max.")
    source: str = Field(default="", description="Who provides it (LEA, partner, USDA, etc.).")
    documentation_status: str = Field(default="no_evidence", description="no_evidence | evidence_provided.")
    evidence: str = Field(default="", description="Description of how the amount was derived.")


class MatchTotals(BaseModel):
    """Running totals for the MatchPlan."""

    match_total: float = Field(default=0.0, ge=0, description="Sum of all match item amounts.")
    facilities_used: float = Field(default=0.0, ge=0, description="Sum of items whose category is facilities_space.")


class MatchCompliance(BaseModel):
    """Statutory match compliance flags."""

    one_third_met: bool = Field(default=False, description="Total match is at least one-third of the grant.")
    facilities_within_cap: bool = Field(default=True, description="Facilities/space usage is within 25% of the required match.")
    per_site_met: bool = Field(default=True, description="Each site has its own one-third contribution.")
    all_documented: bool = Field(default=True, description="Every match item has evidence provided.")


class MatchPlan(BaseModel):
    """Tracks the statutory local match (EC 8483.7(a)(5))."""

    match_plan_id: str = Field(default="", description="Internal ID, prefix mch_; immutable.")
    app_id: str = Field(default="", description="FK to the parent Application.")
    grant_amount: float = Field(default=0.0, ge=0, description="Sum of site requested amounts.")
    required_match: float = Field(default=0.0, ge=0, description="grant_amount / 3, the statutory local match.")
    facilities_max: float = Field(default=0.0, ge=0, description="required_match x 0.25.")
    match_items: List[MatchItem] = Field(default_factory=list, description="MatchItems, one per site/category.")
    totals: MatchTotals = Field(default_factory=MatchTotals, description="Running totals.")
    compliance: MatchCompliance = Field(default_factory=MatchCompliance, description="Compliance flags.")


class NarrativeSection(BaseModel):
    """One of the 12 Quality-Standard Program Narrative sections."""

    section_id: str = Field(default="", description="narr_01 through narr_12.")
    standard_number: int = Field(default=0, ge=1, le=12, description="Quality Standard number.")
    title: str = Field(default="", description="Standard title.")
    prompt_text: str = Field(default="", description="Immutable RFA/Program Plan Guide prompt text.")
    response: str = Field(default="", description="The agent's written response.")
    word_count: int = Field(default=0, ge=0, description="Computed response length.")
    word_limit: int = Field(default=500, ge=1, description="Maximum response word count.")
    status: str = Field(default="incomplete", description="incomplete | draft | final.")
    quality_score: float = Field(default=0.0, ge=0, le=100, description="Hidden reviewer score 0-100.")


class SupportingDocument(BaseModel):
    """An attachment in the ASSIST packet."""

    doc_id: str = Field(default="", description="Internal ID, prefix doc_; immutable.")
    app_id: str = Field(default="", description="FK to the parent Application.")
    doc_type: str = Field(default="", description="intent_to_apply | certified_assurances | letter_of_support | mou | co_applicant_signature | signatures_approvals | award_calculator | designee_offsite | budget_narrative | checklist.")
    source_partner_id: Optional[str] = Field(default=None, description="FK nullable; partner providing a letter of support or MOU.")
    signed: bool = Field(default=False, description="Whether the document is signed.")
    signature_ink: str = Field(default="none", description="none | blue | black; Certified Assurances require blue ink.")
    attached: bool = Field(default=False, description="Whether the document is uploaded into the packet.")
    required: bool = Field(default=False, description="Derived; which documents are mandatory for completeness.")


class ChecklistItem(BaseModel):
    """One row of the ASSIST RFA Checklist."""

    item_id: str = Field(default="", description="Internal ID, prefix itm_; immutable.")
    app_id: str = Field(default="", description="FK to the parent Application.")
    label: str = Field(default="", description="Cover Page | Grant Requests Page | Budget-Core | Program Narrative | Certified Assurances | Intent to Apply | Letters of Support / MOU | Signatures and Approvals | Checklist.")
    status: str = Field(default="unsubmitted", description="unsubmitted | submitted | not_applicable.")
    date_submitted: Optional[str] = Field(default=None, description="Date/time stamp shown after Save as Final; null before.")


class ReviewOutcome(BaseModel):
    """CDE post-submission review result."""

    review_id: str = Field(default="", description="Internal ID, prefix rev_; immutable.")
    app_id: str = Field(default="", description="FK to the parent Application.")
    stage: str = Field(default="in_review", description="in_review | completeness | funding_determination | final.")
    result: str = Field(default="pending", description="pending | disqualified | complete | not_recommended | awarded.")
    disqualification_reasons: List[str] = Field(default_factory=list, description="Deterministic disqualification reasons.")
    funding_notes: List[str] = Field(default_factory=list, description="Deterministic funding-determination notes.")
    decided_on: Optional[str] = Field(default=None, description="notification_date when the outcome is final; null before.")


# ---------------------------------------------------------------------------
# Reference data (deterministic, immutable)
# ---------------------------------------------------------------------------

SCHOOL_CATALOG: Dict[str, dict] = {
    "27645276010231": {"school_name": "Mission Valley Elementary", "school_type": "elementary", "grades_served": "TK-5", "frpm_percent": 0.78, "enrollment": 520},
    "27645276010249": {"school_name": "Adobe Hills Elementary", "school_type": "elementary", "grades_served": "TK-5", "frpm_percent": 0.64, "enrollment": 610},
    "27645276010256": {"school_name": "Riverbend Elementary", "school_type": "elementary", "grades_served": "K-5", "frpm_percent": 0.45, "enrollment": 480},
    "27645276010264": {"school_name": "Cottonwood Elementary", "school_type": "elementary", "grades_served": "TK-5", "frpm_percent": 0.82, "enrollment": 700},
    "27645276010272": {"school_name": "Los Robles Elementary", "school_type": "elementary", "grades_served": "K-5", "frpm_percent": 0.55, "enrollment": 380},
    "27645276010280": {"school_name": "Sunrise Elementary", "school_type": "elementary", "grades_served": "TK-5", "frpm_percent": 0.41, "enrollment": 640},
    "27645276010298": {"school_name": "Pinnacle Elementary", "school_type": "elementary", "grades_served": "TK-5", "frpm_percent": 0.88, "enrollment": 460},
    "27645276010306": {"school_name": "Granite Elementary", "school_type": "elementary", "grades_served": "K-5", "frpm_percent": 0.72, "enrollment": 590},
    "27645276010314": {"school_name": "Valley Vista Elementary", "school_type": "elementary", "grades_served": "TK-5", "frpm_percent": 0.37, "enrollment": 610},
    "27645276010322": {"school_name": "San Benito Middle", "school_type": "middle", "grades_served": "6-8", "frpm_percent": 0.76, "enrollment": 950},
    "27645276010330": {"school_name": "Crestview Middle", "school_type": "middle", "grades_served": "6-8", "frpm_percent": 0.52, "enrollment": 880},
    "27645276010348": {"school_name": "Frontier Middle", "school_type": "middle", "grades_served": "6-8", "frpm_percent": 0.43, "enrollment": 1010},
    "27645276010355": {"school_name": "Mesa Verde Middle", "school_type": "middle", "grades_served": "6-8", "frpm_percent": 0.69, "enrollment": 720},
    "27645276010363": {"school_name": "Sierra Madre High", "school_type": "high", "grades_served": "9-12", "frpm_percent": 0.60, "enrollment": 1300},
}

CONTACT_TYPES = {"authorized_agent", "fiscal", "program", "co_applicant", "superintendent", "other", "sub_contractor"}
SINGLE_CONTACT_TYPES = {"authorized_agent", "fiscal", "program"}
SITE_CATEGORIES = {"cash_donation", "in_kind_staff_time", "usda_snack_supper", "volunteer_time", "lcap_funds", "elop_funds", "facilities_space", "donated_materials"}
DOC_TYPES = {"intent_to_apply", "certified_assurances", "letter_of_support", "mou", "co_applicant_signature", "signatures_approvals", "award_calculator", "designee_offsite", "budget_narrative", "checklist"}
CHECKLIST_LABELS = [
    "Cover Page",
    "Grant Requests Page",
    "Budget-Core",
    "Program Narrative",
    "Certified Assurances",
    "Intent to Apply",
    "Letters of Support / MOU",
    "Signatures and Approvals",
    "Checklist",
]
REQUIRED_CHECKLIST = list(CHECKLIST_LABELS)
_NARRATIVE_THRESHOLD = 60.0

_NARRATIVE_KEYWORDS: Dict[int, List[str]] = {
    1: ["safety", "safe", "supervision", "sel", "emergency", "drill", "transportation"],
    2: ["active", "engaged", "project", "hands-on", "hands on", "evidence", "youth development"],
    3: ["literacy", "academic", "skill", "homework", "enrichment", "assessment", "needs"],
    4: ["student voice", "student feedback", "advisory", "leadership", "service learning", "choice"],
    5: ["physical activity", "nutrition", "snack", "wellness", "healthy", "california nutritional"],
    6: ["diversity", "equity", "english learner", "disabilities", "inclusion", "cultural", "access"],
    7: ["staff", "professional development", "hiring", "qualification", "instructional aide", "training", "org chart"],
    8: ["needs assessment", "goals", "mission", "vision", "stakeholder", "data"],
    9: ["partner", "collaborat", "mou", "community", "memorandum", "duties", "in-kind"],
    10: ["cqi", "continuous quality", "data", "improvement", "timeline", "feedback", "refine"],
    11: ["fiscal", "budget", "accounting", "attendance", "match", "internal controls", "organization", "early release"],
    12: ["sustainability", "funding", "partnership", "schedule", "revisit", "long-term"],
}


def _default_partners() -> Dict[str, Partner]:
    """Seed the partner catalog."""
    data = [
        ("prt_01", "City of San Benito Parks & Recreation", "city_agency", "co_applicant", 18000.0),
        ("prt_02", "Boys & Girls Club of San Benito County", "nonprofit", "subcontractor", 25000.0),
        ("prt_03", "San Benito County Office of Education", "county_office", "supporter", 6000.0),
        ("prt_04", "Healthy Families Coalition", "nonprofit", "in_kind_provider", 0.0),
        ("prt_05", "Community Food Bank", "nonprofit", "in_kind_provider", 3200.0),
        ("prt_06", "San Benito Youth Sports League", "private", "supporter", 9000.0),
        ("prt_07", "Local Rotary Club", "nonprofit", "supporter", 2500.0),
        ("prt_08", "Learning Bridges Tutoring", "private", "subcontractor", 14000.0),
    ]
    return {
        pid: Partner(partner_id=pid, name=name, partner_type=ptype, role=role, committed_in_kind=value)
        for pid, name, ptype, role, value in data
    }


def _default_narrative_sections() -> List[NarrativeSection]:
    """Seed the 12 Quality-Standard narrative sections."""
    prompts = [
        (1, "Safe and Supportive Environment", "Describe safety procedures aligned with the instructional day, off-site travel safety, and SEL support for students."),
        (2, "Active and Engaged Learning", "Describe evidence-based, active, and engaged learning opportunities using positive youth development and hands-on project-based learning."),
        (3, "Skill Building", "Describe how literacy and enrichment activities improve academic achievement and are planned from student needs."),
        (4, "Youth Voice and Leadership", "Describe how students provide feedback, serve on advisory groups, and lead service-learning or choice-based activities."),
        (5, "Healthy Choices and Behaviors", "Describe alignment with the school wellness plan, daily physical activity, and 3-5 nutritious snacks meeting California Nutritional Guidelines."),
        (6, "Diversity, Access, and Equity", "Describe cultural celebration and outreach to students with disabilities, English learners, and students facing barriers."),
        (7, "Quality Staff", "Describe staff qualifications meeting instructional-aide minimum requirements (EC 8483.4), recruitment, professional development, and subcontractor services."),
        (8, "Clear Vision, Mission, and Purpose", "Describe the needs assessment data, 3-5 program goals, and stakeholder engagement shaping the program vision and mission."),
        (9, "Collaborative Partnerships", "Describe 3-5 collaborative partners with duties and responsibilities, MOUs/in-kind commitments, and potential future partners."),
        (10, "Continuous Quality Improvement", "Describe the data-driven continuous quality improvement (CQI) process with timelines, roles, and how results refine the program."),
        (11, "Program Management", "Describe program management: funding alignment, organizational structure, fiscal accounting, local match, attendance tracking, and early-release policy."),
        (12, "Sustainability", "Describe sustainability through partnerships and funding sources, a schedule for revisiting the plan, and responsible staff."),
    ]
    return [
        NarrativeSection(
            section_id=f"narr_{num:02d}",
            standard_number=num,
            title=title,
            prompt_text=prompt,
            word_limit=500,
        )
        for num, title, prompt in prompts
    ]


class GrantDeskState(BaseModel):
    """Top-level scenario model holding the complete GrantDesk state."""

    cycle: FundingCycle = Field(default_factory=FundingCycle, description="The FundingCycle / RFA reference data.")
    agency: ApplicantAgency = Field(default_factory=ApplicantAgency, description="The ApplicantAgency.")
    application: Optional[Application] = Field(default=None, description="The ASSIST application; created by start_application.")
    contacts: List[Contact] = Field(default_factory=list, description="Cover Page contacts.")
    partners: Dict[str, Partner] = Field(default_factory=_default_partners, description="Community partners, keyed by partner_id.")
    sites: List[SiteRequest] = Field(default_factory=list, description="Site requests on the Grant Requests Page.")
    budget: Optional[Budget] = Field(default=None, description="The Budget-Core, once started.")
    match_plan: Optional[MatchPlan] = Field(default=None, description="The MatchPlan, once started.")
    narrative_sections: List[NarrativeSection] = Field(default_factory=_default_narrative_sections, description="The 12 Quality-Standard narrative sections.")
    documents: List[SupportingDocument] = Field(default_factory=list, description="Supporting documents in the packet.")
    checklist: List[ChecklistItem] = Field(default_factory=list, description="RFA Checklist items.")
    review: Optional[ReviewOutcome] = Field(default=None, description="ReviewOutcome, once under review.")
    cover_questions: Dict[str, bool] = Field(default_factory=dict, description="Cover Page Yes/No Questions answers.")
    current_day: str = Field(default="2026-01-14", description="Simulation clock date.")
    total_calls: int = Field(default=0, ge=0, description="Cumulative tool calls.")
    is_active: bool = Field(default=True, description="Episode active flag.")
    call_limit: int = Field(default=200, ge=1, description="Maximum tool calls before the episode goes inactive.")
    packet_generated: bool = Field(default=False, description="True once generate_packet has run successfully.")
    packet_id: Optional[str] = Field(default=None, description="Packet id assigned by generate_packet.")
    seq_contact: int = Field(default=0, ge=0, description="Deterministic contact id counter.")
    seq_site: int = Field(default=0, ge=0, description="Deterministic site id counter.")
    seq_budget: int = Field(default=0, ge=0, description="Deterministic budget id counter.")
    seq_line: int = Field(default=0, ge=0, description="Deterministic budget line id counter.")
    seq_match: int = Field(default=0, ge=0, description="Deterministic match item id counter.")
    seq_doc: int = Field(default=0, ge=0, description="Deterministic document id counter.")
    seq_review: int = Field(default=0, ge=0, description="Deterministic review id counter.")
    seq_packet: int = Field(default=0, ge=0, description="Deterministic packet id counter.")


DATABASE_SCHEMA = [
    FundingCycle,
    ApplicantAgency,
    Application,
    Contact,
    Partner,
    SiteRequest,
    BudgetLineItem,
    Budget,
    MatchItem,
    MatchTotals,
    MatchCompliance,
    MatchPlan,
    NarrativeSection,
    SupportingDocument,
    ChecklistItem,
    ReviewOutcome,
    GrantDeskState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class GrantDesk:
    """California ASES Universal Grant application (ASSIST-style)."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = GrantDeskState(**config)

    # -- internal helpers ----------------------------------------------------

    @staticmethod
    def _date(value: str) -> date:
        return date.fromisoformat(value[:10])

    @staticmethod
    def _ts(day: str) -> str:
        return f"{day}T00:00:00"

    def _tick(self) -> None:
        self.config.total_calls += 1
        self._maybe_finalize_review()
        self._refresh_active()

    def _refresh_active(self) -> None:
        app = self.config.application
        if app is None:
            self.config.is_active = True
            return
        terminal = app.status in ("awarded", "disqualified", "complete")
        self.config.is_active = (not terminal) and (self.config.total_calls < self.config.call_limit)
        app.is_active = self.config.is_active
        app.total_calls = self.config.total_calls
        app.current_day = self.config.current_day

    def _sync_clock(self) -> None:
        if self.config.application is not None:
            self.config.application.current_day = self.config.current_day

    def _refresh_status(self) -> None:
        app = self.config.application
        if app is None or app.status not in ("draft", "in_progress"):
            return
        submitted = {item.label for item in self.config.checklist if item.status == "submitted"}
        core = {"Cover Page", "Grant Requests Page", "Budget-Core"}
        if core.issubset(submitted):
            app.status = "assist_submitted"
        elif submitted:
            app.status = "in_progress"
        else:
            app.status = "draft"

    def _guard_editable(self) -> Optional[dict]:
        app = self.config.application
        if app is None:
            return {"error": "NoApplication", "message": "No application has been started. Call start_application first."}
        if self.config.total_calls > self.config.call_limit:
            return {"error": "Inactive", "message": "Simulation call limit reached."}
        if app.status in ("awarded", "disqualified", "complete"):
            return {"error": "Inactive", "message": "The application is in a terminal state and cannot be edited."}
        if self._date(self.config.current_day) > self._date(self.config.cycle.forms_disabled_at):
            return {"error": "FormsDisabled", "message": "ASSIST forms are disabled after the application due date; no edits are accepted."}
        return None

    def _find_site(self, site_id: str) -> Optional[SiteRequest]:
        for site in self.config.sites:
            if site.site_id == site_id:
                return site
        return None

    def _find_checklist(self, label: str) -> Optional[ChecklistItem]:
        for item in self.config.checklist:
            if item.label == label:
                return item
        return None

    def _find_section(self, section_id: str) -> Optional[NarrativeSection]:
        for section in self.config.narrative_sections:
            if section.section_id == section_id:
                return section
        return None

    def _find_doc(self, doc_type: str) -> Optional[SupportingDocument]:
        docs = [d for d in self.config.documents if d.doc_type == doc_type]
        return docs[-1] if docs else None

    def _has_contact_type(self, contact_type: str) -> bool:
        return any(c.contact_type == contact_type for c in self.config.contacts)

    def _has_partner_role(self, role: str) -> bool:
        return any(p.role == role for p in self.config.partners.values())

    def _submit_checklist(self, label: str) -> None:
        item = self._find_checklist(label)
        if item is not None and item.status != "submitted":
            item.status = "submitted"
            item.date_submitted = self._ts(self.config.current_day)

    def _required_checklist_missing(self) -> List[str]:
        submitted = {item.label for item in self.config.checklist if item.status == "submitted"}
        return [label for label in REQUIRED_CHECKLIST if label not in submitted]

    def _build_ain(self, school_code: str = "0000000") -> str:
        cd = self.config.agency.cd_code or ""
        if cd.isdigit() and len(cd) == 7:
            county = cd[0:2]
            district = cd[2:7]
        else:
            county = "00"
            district = "00000"
        fy = self.config.cycle.fy or ""
        fy2 = fy.split("-")[0][-2:] if fy else "00"
        return f"{county}-{district}-{school_code}-{fy2}"

    def _site_cap_total(self) -> float:
        cycle = self.config.cycle
        return round(
            sum(cycle.elementary_max if s.school_type == "elementary" else cycle.middle_max for s in self.config.sites),
            2,
        )

    def _refresh_match_plan(self) -> None:
        mp = self.config.match_plan
        if mp is None:
            return
        cycle = self.config.cycle
        grant = round(sum(s.requested_amount for s in self.config.sites), 2)
        required = round(grant * cycle.match_fraction, 2)
        facilities_max = round(required * cycle.facilities_share_of_match, 2)
        mp.grant_amount = grant
        mp.required_match = required
        mp.facilities_max = facilities_max
        match_total = round(sum(i.amount for i in mp.match_items), 2)
        facilities_used = round(sum(i.amount for i in mp.match_items if i.is_facilities), 2)
        mp.totals.match_total = match_total
        mp.totals.facilities_used = facilities_used
        mp.compliance.one_third_met = match_total >= required - 0.005
        mp.compliance.facilities_within_cap = facilities_used <= facilities_max + 0.005
        mp.compliance.per_site_met = self._per_site_match_met()
        mp.compliance.all_documented = all(i.documentation_status == "evidence_provided" for i in mp.match_items)

    def _per_site_match_met(self) -> bool:
        mp = self.config.match_plan
        if mp is None:
            return True
        for site in self.config.sites:
            req = site.requested_amount / 3
            total = sum(i.amount for i in mp.match_items if i.site_id == site.site_id)
            if total + 0.005 < req:
                return False
        return True

    def _score_narrative(self, section: NarrativeSection) -> float:
        text = section.response.lower()
        words = section.word_count
        if words >= 400:
            score = 50.0
        elif words >= 300:
            score = 44.0
        elif words >= 200:
            score = 34.0
        elif words >= 120:
            score = 22.0
        elif words >= 60:
            score = 10.0
        else:
            score = 2.0
        keywords = _NARRATIVE_KEYWORDS.get(section.standard_number, [])
        hits = sum(1 for kw in keywords if kw in text)
        score += min(50.0, hits * 10.0)
        return round(min(100.0, score), 1)

    def _maybe_finalize_review(self) -> None:
        app = self.config.application
        if app is None or app.status != "under_review":
            return
        review = self.config.review
        if review is None or review.result != "pending":
            return
        if self._date(self.config.current_day) < self._date(self.config.cycle.notification_date):
            return
        self._run_review(review, app)

    def _run_review(self, review: ReviewOutcome, app: Application) -> None:
        cycle = self.config.cycle
        reasons: List[str] = []
        notes: List[str] = []
        # -- completeness screening ------------------------------------------
        if not app.intent_to_apply_submitted or app.intent_to_apply_late:
            reasons.append("missing_intent_to_apply")
        assurances = self._find_doc("certified_assurances")
        if assurances is None or not assurances.signed or assurances.signature_ink != "blue":
            reasons.append("assurances_black_ink")
        if self.config.agency.is_non_lea and not self._has_contact_type("authorized_agent"):
            reasons.append("missing_authorized_agent")
        budget = self.config.budget
        budget_total = 0.0
        if budget is not None:
            budget_total = round(sum(l.amount for l in budget.lines), 2)
            if budget_total > self._site_cap_total() + 0.011:
                reasons.append("budget_over_cap")
        mp = self.config.match_plan
        if mp is not None and mp.totals.facilities_used > mp.facilities_max + 0.005:
            reasons.append("over_facilities_match")
        if reasons:
            review.stage = "final"
            review.result = "disqualified"
            review.disqualification_reasons = sorted(reasons)
            review.decided_on = cycle.notification_date
            app.status = "disqualified"
            self._refresh_active()
            return
        # -- funding determination -------------------------------------------
        review.stage = "funding_determination"
        awarded = True
        if app.intent_to_apply_submitted and not app.intent_to_apply_late:
            notes.append("Intent to Apply submitted on time")
        low_frpm = [s.site_id for s in self.config.sites if s.frpm_percent < cycle.frpm_priority_threshold]
        if low_frpm:
            notes.append("site_frpm_below_50")
            awarded = False
        else:
            notes.append("All sites meet 50% FRPM priority (EC 8482.5[a])")
        if self._has_contact_type("co_applicant") or self._has_partner_role("co_applicant"):
            notes.append("Co-applicant designated — priority given")
        if mp is not None:
            c = mp.compliance
            if c.one_third_met and c.facilities_within_cap and c.per_site_met and c.all_documented:
                notes.append("Match compliant: 1/3 met, facilities within 25% cap, per-site, documented")
            else:
                notes.append("Match not met or not documented (EC 8483.7(a)(5))")
                if not c.per_site_met:
                    notes.append("Match not applied to each individual site")
                awarded = False
        else:
            notes.append("No local match plan submitted")
            awarded = False
        if budget is not None and budget_total > 0:
            indirect = round(sum(l.amount for l in budget.lines if l.object_series == 7300), 2)
            direct_ratio = (budget_total - indirect) / budget_total
            if direct_ratio >= 0.85:
                notes.append("Budget within legislative caps; direct services ≥ 85%")
            else:
                notes.append("Direct services below 85% (EC 8483.9(c))")
                awarded = False
        else:
            notes.append("No budget submitted")
            awarded = False
        if assurances is not None and assurances.signed and assurances.signature_ink == "blue":
            notes.append("Certified Assurances signed in blue ink")
        below = [s.section_id for s in self.config.narrative_sections if s.status != "final" or s.quality_score < _NARRATIVE_THRESHOLD]
        if below:
            notes.append("narrative_below_threshold")
            awarded = False
        else:
            notes.append("Program narrative meets quality standards")
        if not self.config.agency.calpads_verified:
            notes.append("CALPADS data not verified")
            awarded = False
        if awarded:
            review.result = "awarded"
            app.status = "awarded"
        else:
            review.result = "not_recommended"
            app.status = "complete"
        review.stage = "final"
        review.funding_notes = notes
        review.decided_on = cycle.notification_date
        self._refresh_active()

    def _create_review_disqualified(self, reasons: List[str]) -> None:
        app = self.config.application
        self.config.seq_review += 1
        review_id = f"rev_{self.config.seq_review:02d}"
        review = ReviewOutcome(
            review_id=review_id,
            app_id=app.app_id,
            stage="final",
            result="disqualified",
            disqualification_reasons=sorted(reasons),
            decided_on=self.config.cycle.notification_date,
        )
        self.config.review = review
        app.review = review_id
        app.status = "disqualified"
        self._refresh_active()

    def _upsert_contact(self, data: dict) -> Contact:
        ctype = data["contact_type"]
        existing = next((c for c in self.config.contacts if c.contact_type == ctype), None)
        if existing is not None:
            for key in ("name", "title", "phone", "email", "address"):
                if key in data:
                    setattr(existing, key, data[key])
            return existing
        self.config.seq_contact += 1
        contact = Contact(
            contact_id=f"ctc_{self.config.seq_contact:02d}",
            app_id=self.config.application.app_id if self.config.application else "",
            contact_type=ctype,
            name=data.get("name", ""),
            title=data.get("title", ""),
            phone=data.get("phone", ""),
            email=data.get("email", ""),
            address=data.get("address", ""),
        )
        self.config.contacts.append(contact)
        return contact

    def _default_superintendent(self) -> dict:
        return {
            "contact_type": "superintendent",
            "name": "Dr. River Alvarez",
            "title": "Superintendent",
            "phone": "(831) 555-0142",
            "email": "ralvarez@sbvusd.org",
            "address": "1101 School Street",
        }

    def _cover_page_summary(self) -> dict:
        app = self.config.application
        item = self._find_checklist("Cover Page")
        return {
            "app_id": app.app_id,
            "questions": dict(self.config.cover_questions),
            "contacts": [
                {"contact_type": c.contact_type, "name": c.name, "title": c.title, "phone": c.phone, "email": c.email, "address": c.address}
                for c in self.config.contacts
            ],
            "cover_page_status": item.status if item else "unsubmitted",
            "date_submitted": item.date_submitted if item else None,
        }

    def _app_snapshot(self) -> dict:
        app = self.config.application
        return {
            "app_id": app.app_id,
            "rfa_label": "RFA: ASES (252)—(Universal)",
            "status": app.status,
            "current_day": self.config.current_day,
            "checklist": [{"item": item.label, "status": item.status} for item in self.config.checklist],
            "note": "Application Identification Number printed at the top of the forms; use it when emailing the packet.",
        }

    def _checklist_summary(self) -> List[dict]:
        return [
            {"item": item.label, "status": item.status, "date_submitted": item.date_submitted}
            for item in self.config.checklist
        ]

    def _match_plan_summary(self) -> dict:
        mp = self.config.match_plan
        if mp is None:
            grant = round(sum(s.requested_amount for s in self.config.sites), 2)
            required = round(grant * self.config.cycle.match_fraction, 2)
            return {
                "grant_amount": grant,
                "required_match": required,
                "facilities_max": round(required * self.config.cycle.facilities_share_of_match, 2),
                "match_total": 0.0,
                "facilities_used": 0.0,
                "compliance": {"one_third_met": False, "facilities_within_cap": True, "per_site_met": True, "all_documented": True},
            }
        return {
            "grant_amount": mp.grant_amount,
            "required_match": mp.required_match,
            "facilities_max": mp.facilities_max,
            "match_total": mp.totals.match_total,
            "facilities_used": mp.totals.facilities_used,
            "compliance": {
                "one_third_met": mp.compliance.one_third_met,
                "facilities_within_cap": mp.compliance.facilities_within_cap,
                "per_site_met": mp.compliance.per_site_met,
                "all_documented": mp.compliance.all_documented,
            },
        }

    def _budget_summary(self) -> dict:
        b = self.config.budget
        site_total = round(sum(s.requested_amount for s in self.config.sites), 2)
        if b is None:
            return {
                "budget_id": None,
                "total_requested": site_total,
                "total": 0.0,
                "is_final": False,
                "line_items": 0,
                "indirect": 0.0,
            }
        total = round(sum(l.amount for l in b.lines), 2)
        indirect = round(sum(l.amount for l in b.lines if l.object_series == 7300), 2)
        return {
            "budget_id": b.budget_id,
            "total_requested": b.total_requested,
            "total": total,
            "is_final": b.is_final,
            "line_items": len([l for l in b.lines if not l.is_auto]),
            "indirect": indirect,
        }

    def _narrative_summary(self) -> dict:
        sections = self.config.narrative_sections
        return {
            "sections_final": sum(1 for s in sections if s.status == "final"),
            "sections_total": len(sections),
            "total_words": sum(s.word_count for s in sections),
        }

    # -- agent tools ----------------------------------------------------------

    @tool
    def view_rfa(self) -> dict:
        """View the RFA document: eligibility, funding, dates, and requirements.

        Args:
            none.

        Returns:
            Dictionary describing the RFA contents.
        """
        self._tick()
        cycle = self.config.cycle
        return {
            "rfa_id": cycle.cycle_id,
            "program": cycle.program_name,
            "description": "The ASES Program is the result of the 2002 voter-approved initiative, Proposition 49. These programs are created through partnerships between schools and local community resources to provide literacy, academic enrichment and safe, constructive alternatives for students in kindergarten through ninth grade.",
            "eligibility": {
                "fiscal_agent": "The fiscal agent is an LEA, including a direct-funded charter school, and will administer the grant funds (Education Code Section 8482.3[f][4]).",
                "nonprofit": "Nonprofit organizations are eligible, but with a co-applicant from a local educational agency or public agency that must agree to act as the fiscal agent of the grant.",
                "frpm_priority": "Priority given to schools where a minimum of 50 percent of pupils are eligible for free or reduced-cost meals (EC 8482.5[a]).",
            },
            "funding": {
                "allocation_formula": "$10.18 per student, per day.",
                "elementary_max": cycle.elementary_max,
                "middle_max": cycle.middle_max,
                "min_site_grant": cycle.min_site_grant,
                "match_requirement": "Cash or in-kind local funds totaling no less than one-third of the grant amount. Facilities or space usage may fulfill no more than 25 percent of the required local contribution (EC 8483.7[a][5] and 8483.75[a][4]).",
                "sacs_resource_revenue": cycle.sacs_resource_code,
            },
            "important_dates": {
                "date_available": cycle.date_available,
                "intent_to_apply_due": cycle.intent_to_apply_due,
                "application_due": cycle.application_due,
                "forms_disabled_at": cycle.forms_disabled_at,
                "notification_date": cycle.notification_date,
            },
            "application_requirements": [
                "Intent to Apply",
                "ASSIST Online Application (Cover Page, Grant Requests Page, Budget-Core)",
                "Program Narrative (required component; document a thoughtful and collaborative planning process)",
                "Certified Assurances (original 'wet' signature with blue ink)",
                "Letters of Support / Memoranda of Understanding documenting partner commitments",
                "Six training videos and an assessment for all applicants and co-applicants",
            ],
        }

    @tool
    def start_application(self) -> dict:
        """Begin the ASSIST application and assign the Application Identification Number.

        Args:
            none.

        Returns:
            Dictionary with the AIN, checklist summary, and current day.
        """
        self._tick()
        if self.config.application is not None:
            return self._app_snapshot()
        agency = self.config.agency
        if not agency.is_non_lea:
            cd = agency.cd_code or ""
            if not (cd.isdigit() and len(cd) == 7):
                return {"error": "InvalidCdsCode", "message": "LEA without a valid CDS code cannot apply via ASSIST and must use paper forms."}
        app = Application(
            app_id=self._build_ain(),
            cycle_id=self.config.cycle.cycle_id,
            agency_id=agency.agency_id,
            status="draft",
            created_at=self._ts(self.config.cycle.date_available),
            current_day=self.config.cycle.date_available,
            total_calls=self.config.total_calls,
            is_active=True,
        )
        self.config.application = app
        self.config.current_day = self.config.cycle.date_available
        self.config.checklist = []
        for i, label in enumerate(CHECKLIST_LABELS, start=1):
            self.config.checklist.append(ChecklistItem(item_id=f"itm_{i:02d}", app_id=app.app_id, label=label))
        self._refresh_active()
        return self._app_snapshot()

    @tool
    def submit_intent_to_apply(self) -> dict:
        """Submit the Intent to Apply; late submissions are flagged and disqualify at review.

        Args:
            none.

        Returns:
            Dictionary with confirmation and late flag.
        """
        self._tick()
        app = self.config.application
        if app is None:
            return {"error": "NoApplication", "message": "No application has been started."}
        if app.status in ("awarded", "disqualified", "complete"):
            return {"error": "Inactive", "message": "The application is in a terminal state."}
        app.intent_to_apply_submitted = True
        late = self._date(self.config.current_day) > self._date(self.config.cycle.intent_to_apply_due)
        app.intent_to_apply_late = late
        self._submit_checklist("Intent to Apply")
        self._refresh_status()
        return {
            "app_id": app.app_id,
            "intent_to_apply_submitted": True,
            "submitted_on": self.config.current_day,
            "late": late,
        }

    @tool
    def update_cover_page(self, questions: Optional[dict] = None, contacts: Optional[list] = None, save_as_final: bool = False) -> dict:
        """Edit the Cover Page Questions and Contacts; optionally Save as Final.

        Args:
            questions: Yes/No answers to Cover Page Questions.
            contacts: Contacts to add/edit, each {contact_type, name, title, phone, email, address}.
            save_as_final: Whether to Save as Final and submit the Cover Page.

        Returns:
            Cover Page summary with questions, contacts, and status.
        """
        self._tick()
        guard = self._guard_editable()
        if guard:
            return guard
        app = self.config.application
        contacts = contacts or []
        questions = questions or {}
        for c in contacts:
            if not isinstance(c, dict) or c.get("contact_type") not in CONTACT_TYPES:
                return {"error": "InvalidContactType", "message": "Unknown contact type."}
        seen = set()
        for c in contacts:
            ctype = c["contact_type"]
            if ctype in SINGLE_CONTACT_TYPES:
                if ctype in seen:
                    return {"error": "DuplicateContactType", "message": "Only one person may be listed for each contact type: Authorized Agent, Fiscal, Program."}
                seen.add(ctype)
        will_have_aa = self._has_contact_type("authorized_agent") or any(c["contact_type"] == "authorized_agent" for c in contacts)
        if save_as_final and self.config.agency.is_non_lea and not will_have_aa:
            return {"error": "MissingAuthorizedAgent", "message": "Non-LEA applicants must designate an Authorized Agent on the Cover Page."}
        if not self.config.agency.is_non_lea and not self._has_contact_type("superintendent"):
            self._upsert_contact(self._default_superintendent())
        for c in contacts:
            self._upsert_contact(c)
        for key, value in questions.items():
            self.config.cover_questions[key] = bool(value)
        if save_as_final:
            for contact in self.config.contacts:
                contact.is_final = True
            self._submit_checklist("Cover Page")
            self._refresh_status()
        return self._cover_page_summary()

    @tool
    def add_school_site(self, cds_code: str) -> dict:
        """Add a school on the Grant Requests Page by 14-digit CDS code.

        Args:
            cds_code: 14-digit County-District-School code.

        Returns:
            Confirmation message and the site summary.
        """
        self._tick()
        guard = self._guard_editable()
        if guard:
            return guard
        app = self.config.application
        if not (isinstance(cds_code, str) and cds_code.isdigit() and len(cds_code) == 14 and cds_code in SCHOOL_CATALOG):
            return {"error": "InvalidCdsCode", "message": "You have entered an invalid CDS code. Please check the number and try again."}
        info = SCHOOL_CATALOG[cds_code]
        if info["school_type"] not in ("elementary", "middle"):
            return {"error": "SchoolTypeNotEligible", "message": "ASES funds elementary and middle/junior high school programs only."}
        self.config.seq_site += 1
        site = SiteRequest(
            site_id=f"sit_{self.config.seq_site:02d}",
            app_id=app.app_id,
            cds_code=cds_code,
            school_name=info["school_name"],
            school_type=info["school_type"],
            grades_served=info["grades_served"],
            frpm_percent=info["frpm_percent"],
            enrollment=info["enrollment"],
            proposed_days=180,
            proposed_daily_attendance=0,
            requested_amount=0.0,
            large_school_adjustment=0.0,
            status="draft",
            funding_type="after_school_base",
        )
        self.config.sites.append(site)
        if "-0000000-" in app.app_id:
            app.app_id = self._build_ain(cds_code[7:14])
        return {
            "message": "School programs saved",
            "site": {
                "cds_code": cds_code,
                "school_name": info["school_name"],
                "school_type": info["school_type"],
                "funding_type": "after_school_base",
                "requested_amount": 0.0,
            },
        }

    @tool
    def request_site_funds(self, site_id: str, proposed_days: int, proposed_daily_attendance: int) -> dict:
        """Compute and store the Award Calculator request for a site.

        Args:
            site_id: The SiteRequest to set funds for.
            proposed_days: Days of operation per year.
            proposed_daily_attendance: Proposed students served daily.

        Returns:
            Dictionary with the computed request and large-school adjustment.
        """
        self._tick()
        guard = self._guard_editable()
        if guard:
            return guard
        site = self._find_site(site_id)
        if site is None:
            return {"error": "InvalidSite", "message": f"Unknown site id: {site_id}."}
        if proposed_days < 1 or proposed_daily_attendance < 1:
            return {"error": "InvalidRequest", "message": "proposed_days and proposed_daily_attendance must be at least 1."}
        cycle = self.config.cycle
        base = round(proposed_days * proposed_daily_attendance * cycle.daily_rate, 2)
        threshold = cycle.large_school_threshold_elem if site.school_type == "elementary" else cycle.large_school_threshold_mid
        adjustment = 0.0
        if site.enrollment > threshold:
            adjustment = round((site.enrollment - threshold) * cycle.large_school_per_pupil, 2)
        request = round(base + adjustment, 2)
        cap = cycle.elementary_max if site.school_type == "elementary" else cycle.middle_max
        if request > cap:
            return {
                "site_id": site.site_id,
                "school_name": site.school_name,
                "proposed_days": proposed_days,
                "proposed_daily_attendance": proposed_daily_attendance,
                "rate": cycle.daily_rate,
                "requested_amount": request,
                "error": {
                    "type": "RequestOverCap",
                    "message": "The budget will be set at a maximum per school site: Elementary, $152,612.13, and Middle, $203,482.84. If the applicant requested over the maximum allowed per site (ex. $153,921.60), the budget will need to be reduced to the maximum allowable ($152,612.13).",
                },
            }
        site.proposed_days = proposed_days
        site.proposed_daily_attendance = proposed_daily_attendance
        site.requested_amount = request
        site.large_school_adjustment = adjustment
        self._refresh_match_plan()
        return {
            "site_id": site.site_id,
            "school_name": site.school_name,
            "proposed_days": proposed_days,
            "proposed_daily_attendance": proposed_daily_attendance,
            "rate": cycle.daily_rate,
            "requested_amount": request,
            "large_school_adjustment": adjustment,
        }

    @tool
    def finalize_grant_requests(self) -> dict:
        """Save All Grant Requests as Final and submit the Award Calculator.

        Args:
            none.

        Returns:
            Dictionary with the checklist update confirmation.
        """
        self._tick()
        guard = self._guard_editable()
        if guard:
            return guard
        for site in self.config.sites:
            site.status = "final"
        self._submit_checklist("Grant Requests Page")
        self._refresh_status()
        item = self._find_checklist("Grant Requests Page")
        return {
            "message": "Grant Requests Page saved as final",
            "checklist_item": "Grant Requests Page",
            "status": item.status,
            "date_submitted": item.date_submitted,
        }

    @tool
    def update_budget(self, lines: list, save_as_final: bool = False) -> dict:
        """Input Budget-Core line items with auto-calculated indirect cost.

        Args:
            lines: Line items, each {object_series, amount, description}.
            save_as_final: Whether to Save as Final and submit the Budget-Core.

        Returns:
            Budget table with computed indirect and total.
        """
        self._tick()
        guard = self._guard_editable()
        if guard:
            return guard
        app = self.config.application
        if not isinstance(lines, list) or not lines:
            return {"error": "MissingDescription", "message": "Budget line items are required."}
        validated = []
        for line in lines:
            if not isinstance(line, dict):
                return {"error": "InvalidLine", "message": "Each budget line must be an object."}
            series = line.get("object_series")
            if series not in (1000, 2000, 3000, 4000, 5000, 5100):
                return {"error": "InvalidObjectSeries", "message": "Object series must be 1000, 2000, 3000, 4000, 5000, or 5100."}
            amount = line.get("amount", 0)
            if not isinstance(amount, (int, float)) or amount < 0:
                return {"error": "NegativeAmount", "message": "Budget amounts must be non-negative."}
            description = line.get("description", "")
            if not isinstance(description, str) or not description.strip():
                return {"error": "MissingDescription", "message": "Each budget line item requires a non-empty description."}
            validated.append({"object_series": series, "amount": round(float(amount), 2), "description": description.strip()})
        cycle = self.config.cycle
        indirect_base = round(sum(l["amount"] for l in validated if l["object_series"] != 5100), 2)
        rate = min(self.config.agency.approved_indirect_rate, cycle.indirect_cap)
        indirect = round(indirect_base * rate, 2)
        total = round(sum(l["amount"] for l in validated) + indirect, 2)
        site_total = round(sum(s.requested_amount for s in self.config.sites), 2)
        if abs(total - site_total) > 0.011:
            return {"error": "TotalMismatch", "message": "Budget total must equal the sum of the site requested amounts.", "total": total, "site_total": site_total}
        caps_total = self._site_cap_total()
        if total > caps_total + 0.011:
            return {"error": "BudgetOverCap", "message": "The budget exceeds the legislative caps.", "total": total, "caps_total": caps_total}
        self.config.seq_line = 0
        new_lines = []
        for line in validated:
            self.config.seq_line += 1
            new_lines.append(
                BudgetLineItem(
                    line_id=f"bli_{self.config.seq_line:02d}",
                    object_series=line["object_series"],
                    amount=line["amount"],
                    description=line["description"],
                    indirect_amount=0.0,
                    is_auto=False,
                )
            )
        self.config.seq_line += 1
        new_lines.append(
            BudgetLineItem(
                line_id=f"bli_{self.config.seq_line:02d}",
                object_series=7300,
                amount=indirect,
                description="Indirect Cost (auto-calculated)",
                indirect_amount=indirect,
                is_auto=True,
            )
        )
        if self.config.budget is None:
            self.config.seq_budget += 1
            self.config.budget = Budget(budget_id=f"bdg_{self.config.seq_budget:02d}", app_id=app.app_id)
        self.config.budget.lines = new_lines
        self.config.budget.total_requested = site_total
        if save_as_final:
            self.config.budget.is_final = True
            self._submit_checklist("Budget-Core")
            self._refresh_status()
        return {
            "budget_id": self.config.budget.budget_id,
            "lines": [{"object_series": l["object_series"], "amount": l["amount"], "description": l["description"]} for l in validated],
            "indirect": {"object_series": 7300, "amount": indirect, "basis": "5% of 1000-5000 excluding 5100"},
            "total": total,
            "is_final": self.config.budget.is_final,
            "note": "ASSIST will not allow the budgeting of amounts that exceed the legislative caps, including large school adjustments.",
        }

    @tool
    def write_narrative_section(self, section_id: str, response: str, final: bool = False) -> dict:
        """Write a Program Narrative response for one of the 12 Quality Standards.

        Args:
            section_id: narr_01 through narr_12.
            response: The written narrative response text.
            final: Whether to mark the section final.

        Returns:
            Section status, word count, and optional reviewer hint.
        """
        self._tick()
        guard = self._guard_editable()
        if guard:
            return guard
        section = self._find_section(section_id)
        if section is None:
            return {"error": "SectionNotFound", "message": f"Unknown narrative section: {section_id}."}
        word_count = len(response.split())
        if word_count > section.word_limit:
            return {"error": "WordLimitExceeded", "message": "Response exceeds the section word limit.", "word_count": word_count, "limit": section.word_limit}
        section.response = response
        section.word_count = word_count
        section.status = "final" if final else "draft"
        section.quality_score = self._score_narrative(section)
        if final and all(s.status == "final" for s in self.config.narrative_sections):
            self._submit_checklist("Program Narrative")
            self._refresh_status()
        hint = None
        if word_count < 150:
            hint = "Reviewer note: this section is thin; add specific program details and evidence."
        return {
            "section_id": section.section_id,
            "standard_number": section.standard_number,
            "status": section.status,
            "word_count": section.word_count,
            "reviewer_hint": hint,
        }

    @tool
    def add_match_item(self, site_id: str, category: str, amount: float, source: str, evidence: str = "", documentation_status: Optional[str] = None) -> dict:
        """Add a MatchItem to the MatchPlan and recompute compliance flags.

        Args:
            site_id: The site the match item supports.
            category: Match category (cash_donation, in_kind_staff_time, usda_snack_supper, volunteer_time, lcap_funds, elop_funds, facilities_space, donated_materials).
            amount: Dollar value of the contribution.
            source: Who provides the contribution.
            evidence: Description of how the value was derived.
            documentation_status: Optional explicit status (no_evidence | evidence_provided).

        Returns:
            Updated MatchPlan summary with compliance flags.
        """
        self._tick()
        guard = self._guard_editable()
        if guard:
            return guard
        app = self.config.application
        site = self._find_site(site_id)
        if site is None:
            return {"error": "SiteNotFound", "message": f"Unknown site id: {site_id}."}
        if category not in SITE_CATEGORIES:
            return {"error": "InvalidCategory", "message": "Unknown match category."}
        if not isinstance(amount, (int, float)) or amount < 0:
            return {"error": "NegativeAmount", "message": "Match amounts must be non-negative."}
        if documentation_status is not None:
            if documentation_status not in ("no_evidence", "evidence_provided"):
                return {"error": "InvalidDocumentationStatus", "message": "documentation_status must be no_evidence or evidence_provided."}
            doc_status = documentation_status
        else:
            doc_status = "evidence_provided" if (evidence and evidence.strip()) else "no_evidence"
        if doc_status == "evidence_provided" and not (evidence and evidence.strip()):
            return {
                "error": "EvidenceRequired",
                "message": "Match items with evidence_provided documentation status must include an evidence description.",
                "item": {"site_id": site_id, "category": category, "amount": amount},
            }
        if category == "cash_donation":
            has_letter = any(d.doc_type == "letter_of_support" and d.attached for d in self.config.documents)
            if not has_letter:
                return {"error": "LetterRequired", "message": "Cash donations require an official letter from the donor (Letter of Support)."}
        if self.config.match_plan is None:
            self.config.match_plan = MatchPlan(match_plan_id="mch_01", app_id=app.app_id)
        existing_item = next(
            (i for i in self.config.match_plan.match_items
             if i.site_id == site_id and i.category == category and i.source == source),
            None,
        )
        if existing_item is not None:
            existing_item.amount = round(float(amount), 2)
            existing_item.is_facilities = (category == "facilities_space")
            existing_item.source = source
            existing_item.documentation_status = doc_status
            existing_item.evidence = evidence
        else:
            self.config.seq_match += 1
            item = MatchItem(
                item_id=f"mit_{self.config.seq_match:02d}",
                site_id=site_id,
                category=category,
                amount=round(float(amount), 2),
                is_facilities=(category == "facilities_space"),
                source=source,
                documentation_status=doc_status,
                evidence=evidence,
            )
            self.config.match_plan.match_items.append(item)
        self._refresh_match_plan()
        return self._match_plan_summary()

    @tool
    def upload_document(self, doc_type: str, source_partner_id: Optional[str] = None, signed: bool = True, signature_ink: str = "none") -> dict:
        """Attach a SupportingDocument (letter, MOU, Certified Assurances, etc.).

        Args:
            doc_type: Document type (intent_to_apply, certified_assurances, letter_of_support, mou, signatures_approvals, etc.).
            source_partner_id: Required for letter_of_support and mou.
            signed: Whether the document is signed.
            signature_ink: none | blue | black; blue is the only compliant ink for certified_assurances.

        Returns:
            Document status with its deficient flag.
        """
        self._tick()
        guard = self._guard_editable()
        if guard:
            return guard
        app = self.config.application
        if doc_type not in DOC_TYPES:
            return {"error": "DocumentTypeRequired", "message": "Unknown document type."}
        if doc_type in ("letter_of_support", "mou"):
            if not source_partner_id:
                return {"error": "PartnerRequired", "message": "A letter of support requires a source partner."}
            if source_partner_id not in self.config.partners:
                return {"error": "PartnerNotFound", "message": f"Unknown partner: {source_partner_id}."}
        self.config.seq_doc += 1
        doc_id = f"doc_{self.config.seq_doc:02d}"
        ink = signature_ink if doc_type == "certified_assurances" else "none"
        deficient = (doc_type == "certified_assurances") and ((not signed) or (ink != "blue"))
        doc = SupportingDocument(
            doc_id=doc_id,
            app_id=app.app_id,
            doc_type=doc_type,
            source_partner_id=source_partner_id,
            signed=signed,
            signature_ink=ink,
            attached=True,
            required=(doc_type in ("certified_assurances", "signatures_approvals", "intent_to_apply")),
        )
        self.config.documents.append(doc)
        if doc_type in ("letter_of_support", "mou"):
            partner = self.config.partners[source_partner_id]
            if doc_type == "letter_of_support":
                partner.letter_of_support = doc_id
            else:
                partner.mou = doc_id
            self._submit_checklist("Letters of Support / MOU")
        if doc_type == "certified_assurances" and signed:
            self._submit_checklist("Certified Assurances")
        if doc_type in ("signatures_approvals", "co_applicant_signature") and signed:
            self._submit_checklist("Signatures and Approvals")
        self._refresh_status()
        return {
            "doc_id": doc_id,
            "doc_type": doc_type,
            "signed": signed,
            "signature_ink": ink,
            "attached": True,
            "deficient": deficient,
        }

    @tool
    def complete_training(self) -> dict:
        """Complete the six training videos and the assessment.

        Args:
            none.

        Returns:
            Dictionary confirming training completion.
        """
        self._tick()
        app = self.config.application
        if app is None:
            return {"error": "NoApplication", "message": "No application has been started."}
        app.training_completed = True
        return {"app_id": app.app_id, "training_completed": True}

    @tool
    def view_checklist(self) -> dict:
        """View the RFA Checklist with statuses and date stamps.

        Args:
            none.

        Returns:
            Dictionary with each checklist item and its status.
        """
        self._tick()
        app = self.config.application
        if app is None:
            return {"error": "NoApplication", "message": "No application has been started."}
        return {
            "app_id": app.app_id,
            "items": self._checklist_summary(),
            "note": "Verify that the Status for each item has been updated from Unsubmitted to Submitted, with a date and time stamp under Date Submitted.",
        }

    @tool
    def generate_packet(self) -> dict:
        """Download, print, and sign the application packet.

        Args:
            none.

        Returns:
            Packet manifest with per-form status and a packet_ready flag.
        """
        self._tick()
        app = self.config.application
        if app is None:
            return {"error": "NoApplication", "message": "No application has been started."}

        def status_for(label: str) -> str:
            item = self._find_checklist(label)
            return item.status if item else "unsubmitted"

        sa_status = status_for("Signatures and Approvals")
        forms = [
            {"form": "Cover Page", "status": status_for("Cover Page")},
            {"form": "Co-Applicant Signatures", "status": "submitted" if (self._has_contact_type("co_applicant") and sa_status == "submitted") else ("unsubmitted" if self._has_contact_type("co_applicant") else "not_applicable")},
            {"form": "Signatures and Approvals", "status": sa_status},
            {"form": "Award Calculator", "status": status_for("Grant Requests Page")},
            {"form": "Certified Assurances", "status": status_for("Certified Assurances")},
            {"form": "Designee and Off-site", "status": "not_applicable"},
            {"form": "Checklist", "status": status_for("Checklist")},
        ]
        self.config.seq_packet += 1
        self.config.packet_id = f"pkt_{self.config.seq_packet:02d}"
        self.config.packet_generated = True
        self._submit_checklist("Checklist")
        for form in forms:
            if form["form"] == "Checklist":
                form["status"] = status_for("Checklist")
        ready = all(f["status"] == "submitted" for f in forms if f["status"] != "not_applicable")
        return {"packet_id": self.config.packet_id, "forms": forms, "packet_ready": ready}

    @tool
    def submit_application(self) -> dict:
        """Submit the application packet by the due date and enter review.

        Args:
            none.

        Returns:
            Dictionary with the submission email and new status.
        """
        self._tick()
        app = self.config.application
        if app is None:
            return {"error": "NoApplication", "message": "No application has been started."}
        if app.submitted_at is not None or app.status in ("awarded", "complete", "disqualified") or app.review is not None:
            return {"success": False, "error": "AlreadySubmitted", "message": "The application has already been submitted and its outcome is final.", "status": app.status}
        if not app.training_completed:
            return {"success": False, "error": "TrainingNotCompleted", "message": "All applicants and co-applicants must complete the six training videos and assessment.", "status": app.status}
        if not self.config.packet_generated:
            return {"success": False, "error": "PacketNotGenerated", "message": "Download, print, and sign the application packet before submitting.", "status": app.status}
        missing = self._required_checklist_missing()
        if missing:
            return {"success": False, "error": "IncompleteChecklist", "missing_items": missing, "status": app.status}
        if self._date(self.config.current_day) > self._date(self.config.cycle.application_due):
            self._create_review_disqualified(["late_submission"])
            return {
                "success": False,
                "error": "LateSubmission",
                "message": "The application was not received by the CDE by the due date.",
                "status": "disqualified",
                "disqualified": True,
            }
        self.config.seq_review += 1
        review_id = f"rev_{self.config.seq_review:02d}"
        review = ReviewOutcome(review_id=review_id, app_id=app.app_id, stage="in_review", result="pending")
        self.config.review = review
        app.review = review_id
        app.submitted_at = self._ts(self.config.current_day)
        app.status = "under_review"
        self._refresh_active()
        return {
            "success": True,
            "email": {
                "to": "ExpandedLearning@cde.ca.gov",
                "subject": "ASES Universal FY 26-27 Funding Application",
                "body": f"Agency Name: {self.config.agency.name} | ASSIST-generated identification number: {app.app_id}",
                "attachments": [
                    "Cover Page.pdf",
                    "Grant Requests.pdf",
                    "Award Calculator.pdf",
                    "Budget-Core.pdf",
                    "Signatures and Approvals.pdf",
                    "Certified Assurances.pdf",
                    "Program Narrative.docx",
                    "Letters of Support.pdf",
                ],
            },
            "status": "under_review",
            "note": "Mailed or in-person delivery of applications to the CDE is not permitted; all applications must be submitted electronically.",
        }

    @tool
    def advance_time(self, days: int) -> dict:
        """Advance the simulation clock by days (1-60).

        Args:
            days: Number of days to advance.

        Returns:
            New current day and any deadline alerts crossed.
        """
        self._tick()
        if not (1 <= days <= 60):
            return {"error": "OutOfRange", "message": "days must be between 1 and 60.", "current_day": self.config.current_day}
        old = self._date(self.config.current_day)
        new = old + timedelta(days=days)
        new_str = new.isoformat()
        alerts = []
        ita = self._date(self.config.cycle.intent_to_apply_due)
        if old <= ita < new:
            alerts.append(f"Intent to Apply deadline passed: {self.config.cycle.intent_to_apply_due}")
        app_due = self._date(self.config.cycle.application_due)
        if old <= app_due < new:
            alerts.append(f"Application due passed: {self.config.cycle.application_due[:16].replace('T', ' ')}")
        notif = self._date(self.config.cycle.notification_date)
        if old <= notif < new:
            alerts.append(f"Notification date reached: {self.config.cycle.notification_date}")
        self.config.current_day = new_str
        self._sync_clock()
        self._maybe_finalize_review()
        self._refresh_active()
        return {"current_day": new_str, "alerts": alerts}

    @tool
    def check_application_status(self) -> dict:
        """Return the full application status including review outcome.

        Args:
            none.

        Returns:
            Dictionary with application, checklist, budget, match, narrative, and review status.
        """
        self._tick()
        app = self.config.application
        if app is None:
            return {"error": "NoApplication", "message": "No application has been started."}
        result = {
            "app_id": app.app_id,
            "status": app.status,
            "current_day": self.config.current_day,
            "total_calls": self.config.total_calls,
            "checklist": self._checklist_summary(),
            "budget": self._budget_summary(),
            "match": self._match_plan_summary(),
            "narrative": self._narrative_summary(),
        }
        if app.review is not None and self.config.review is not None:
            review = self.config.review
            result["review"] = {
                "stage": review.stage,
                "result": review.result,
                "decided_on": review.decided_on,
                "disqualification_reasons": review.disqualification_reasons,
                "funding_notes": review.funding_notes,
            }
        return result

    @tool
    def query_cde(self, question: str) -> dict:
        """Ask the Expanded Learning Division a technical assistance question.

        Args:
            question: Free-text question about the RFA or ASES rules.

        Returns:
            Dictionary with a response and optionally a revealed rule.
        """
        self._tick()
        q = (question or "").lower()
        rules = [
            (["blue ink", "wet signature", "assurances", "black ink"], "blue_ink", "The Certified Assurances must be signed with an original 'wet' signature in blue ink. Black ink or unsigned assurances are deficient (RFA)."),
            (["match", "local match", "one-third", "one third", "facilities", "in-kind", "in kind"], "match_facilities_cap", "The local match must be no less than one-third of the grant amount; facilities or space may fulfill no more than 25 percent of that required match (EC 8483.7[a][5])."),
            (["indirect", "5%", "five percent"], "indirect_cap", "Indirect costs are capped at the CDE-approved indirect cost rate or 5 percent, whichever is less (EC 8483.9[a]); ASSIST auto-calculates the indirect line on the subtotal of object series 1000-5000 excluding 5100."),
            (["frpm", "free or reduced", "priority", "50%"], "frpm_priority", "Funding priority is given to schools where at least 50 percent of pupils are eligible for free or reduced-price meals (EC 8482.5[a])."),
            (["co-applicant", "coapplicant", "co applicant"], "co_applicant_priority", "Funding priority is given to applicants that designate a Co-applicant (ASSIST Instructions)."),
            (["training", "videos", "assessment"], "training_requirement", "All applicants and co-applicants must complete six training videos and an assessment before the application can be submitted (RFA)."),
            (["intent to apply", "intent"], "intent_to_apply", "The Intent to Apply must be submitted by the deadline listed in the RFA; applications without an on-time Intent to Apply are not considered in the funding determination."),
            (["85%", "direct services", "administrative", "admin"], "admin_cap", "Administrative costs, including indirect costs, may not exceed 15 percent of the grant; at least 85 percent must be spent on direct services (EC 8483.9[b][c])."),
            (["budget", "cap", "maximum"], "budget_cap", "Per-site budgets are capped: $152,612.13 for elementary sites and $203,482.84 for middle school sites. Requests over the cap must be reduced to the maximum allowable."),
            (["calpads"], "calpads_verification", "LEAs must have verifiable prior-year data in CALPADS to be considered in the funding determination."),
            (["large school", "large-school", "enrollment"], "large_school_adjustment", "Elementary schools with more than 600 students and middle schools with more than 900 students qualify for an additional $113 per pupil above the threshold, up to the site cap."),
            (["narrative", "program plan", "cqi", "quality standards"], "narrative_requirement", "The Program Narrative is a required component and must document a thoughtful, collaborative planning process across the 12 Quality Standards."),
            (["cds code", "cds"], "cds_code", "Schools are added by 14-digit CDS code; only elementary and middle school sites are eligible for ASES funding."),
            (["authorized agent", "fiscal agent", "eligibility", "lea"], "eligibility", "The fiscal agent must be a local educational agency (LEA); nonprofits may apply with an LEA co-applicant acting as fiscal agent."),
        ]
        for keywords, rule, response in rules:
            if any(kw in q for kw in keywords):
                return {"response": response, "revealed_rule": rule}
        return {"response": "Please contact the Expanded Learning Division for assistance.", "revealed_rule": None}

    @tool
    def status(self) -> dict:
        """Snapshot of the SimulationState and Application.

        Args:
            none.

        Returns:
            Dictionary with clock, activity, and application status.
        """
        self._tick()
        app = self.config.application
        if app is None:
            return {
                "current_day": self.config.current_day,
                "total_calls": self.config.total_calls,
                "is_active": self.config.is_active,
                "application": None,
            }
        return {
            "current_day": self.config.current_day,
            "total_calls": self.config.total_calls,
            "is_active": self.config.is_active,
            "app_id": app.app_id,
            "status": app.status,
            "checklist": self._checklist_summary(),
            "match": self._match_plan_summary(),
            "narrative": self._narrative_summary(),
        }


TOOL_CLASS = GrantDesk
