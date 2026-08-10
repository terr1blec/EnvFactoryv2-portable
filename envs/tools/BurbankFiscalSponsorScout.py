"""Burbank Fiscal Sponsor Scout — a fiscal-sponsorship vetting and securing environment.

A charitable Project discovers, verifies, and signs a Burbank-based 501(c)(3) fiscal
sponsor. The environment models the full applicant pipeline: the Project, a seeded
directory of real Burbank-area nonprofits (IRS EO BMF / CA AG / ProPublica fields), IRS
and California eligibility checks, templated outreach emails, and a signed-MOU tracker.
"""

import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Error types
# ---------------------------------------------------------------------------

class ToolError(Exception):
    """Base class for all tool errors."""

    def __init__(self, message: str, **extra):
        super().__init__(message)
        self.message = message
        self.extra = extra


class NotFoundError(ToolError):
    pass


class ValidationError(ToolError):
    pass


class InvalidCategoryError(ToolError):
    pass


class InvalidCheckError(ToolError):
    pass


class InvalidArgumentError(ToolError):
    pass


class InvalidStateError(ToolError):
    pass


class UnknownPlaceholderError(ToolError):
    pass


class MissingValueError(ToolError):
    pass


class PastDateError(ToolError):
    pass


class IneligibleOrganizationError(ToolError):
    pass


class DuplicateMouError(ToolError):
    pass


class FeeRangeError(ToolError):
    pass


class DuplicateSignatureError(ToolError):
    pass


class FutureEffectiveDateError(ToolError):
    pass


class MissingReasonError(ToolError):
    pass


# ---------------------------------------------------------------------------
# Reference data constants
# ---------------------------------------------------------------------------

SERVICE_CATEGORIES = [
    "Animals",
    "Arts & Culture",
    "Children Youth & Families",
    "Disaster Relief",
    "Drug Treatment",
    "Economic Development",
    "Education",
    "Environment/Sustainable Growth",
    "Faith Based/Religious",
    "Festivals & Events",
    "Food Insecurity",
    "Health/Nutrition",
    "Homelessness",
    "Housing",
    "International Development",
    "LGBTQ",
    "Mental Health",
    "Open Space/Parks",
    "People of Color/Minorities",
    "Political Advocacy/Social Justice",
    "Social Services",
    "Transportation",
    "Veterans",
    "Women",
    "Youth Development",
]

CANONICAL_PLACEHOLDERS = [
    "project.name",
    "project.mission",
    "project.description",
    "project.category",
    "project.total_budget",
    "project.funding_goal",
    "project.start_date",
    "project.end_date",
    "project.lead_name",
    "project.lead_email",
    "organization.name",
    "organization.mission",
    "organization.category",
    "organization.contact_first_name",
    "lead.name",
    "lead.email",
]

ALL_CHECK_TYPES = [
    "irs_pub78",
    "irs_auto_revocation",
    "ca_ag_registry",
    "ca_ftb",
    "form990_currency",
    "fiscal_sponsorship_program",
    "mission_alignment",
]

DEFAULT_CHECKS = list(ALL_CHECK_TYPES)

MOU_REQUIRED_CHECKS = [
    "irs_pub78",
    "irs_auto_revocation",
    "ca_ag_registry",
    "ca_ftb",
    "form990_currency",
]

LEGAL_ENTITY_TYPES = [
    "individual",
    "sole_proprietor",
    "llc",
    "corporation",
    "partnership",
    "informal_group_with_ein",
]

TAX_ID_TYPES = ["ssn", "ein"]

FOUNDATION_PHRASES = {
    "170(b)(1)(A)(i)": "Church, convention of churches, or association of churches",
    "170(b)(1)(A)(ii)": "School",
    "170(b)(1)(A)(iii)": "Organization which normally receives a substantial part of its support from a governmental unit or from the general public",
    "170(b)(1)(A)(iv)": "Organization which normally receives not more than one-third of its support from gross investment income and unrelated business income",
    "170(b)(1)(A)(v)": "Public safety testing organization",
    "170(b)(1)(A)(vi)": "Organization which receives a substantial part of its support from a governmental unit or the general public 170(b)(1)(A)(vi)",
    "509(a)(1)": "Organization which normally receives a substantial part of its support from a governmental unit or from the general public",
    "509(a)(2)": "Organization which normally receives not more than one-third of its support from gross investment income and unrelated business income and more than one-third from contributions, fees, and gross receipts",
    "509(a)(3)": "Supporting organization",
}

STOPWORDS = {
    "a", "about", "above", "after", "again", "all", "am", "an", "and", "any",
    "are", "as", "at", "be", "because", "been", "before", "being", "below",
    "between", "both", "but", "by", "can", "did", "do", "does", "doing",
    "down", "during", "each", "few", "for", "from", "further", "had", "has",
    "have", "having", "he", "her", "here", "hers", "herself", "him", "himself",
    "his", "how", "i", "if", "in", "into", "is", "it", "its", "itself",
    "me", "more", "most", "my", "myself", "no", "nor", "not", "of", "off",
    "on", "once", "only", "or", "other", "our", "ours", "ourselves", "out",
    "over", "own", "same", "she", "should", "so", "some", "such", "than",
    "that", "the", "their", "theirs", "them", "themselves", "then", "there",
    "these", "they", "this", "those", "through", "to", "too", "under",
    "until", "up", "very", "was", "we", "were", "what", "when", "where",
    "which", "while", "who", "whom", "why", "will", "with", "would", "you",
    "your", "yours", "yourself", "yourselves", "via", "per", "its",
}

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Project(BaseModel):
    """A charitable initiative seeking a fiscal sponsor."""

    id: str = Field(..., description="Unique auto-generated project ID.")
    name: str = Field(..., max_length=120, description="Project name, up to 120 characters, used in outreach rendering.")
    mission: str = Field(..., description="Charitable mission statement; the primary basis for sponsor mission alignment.")
    description: str = Field(..., description="What the project does: goals, objectives, method, and evaluation.")
    category: str = Field(..., description="One of the service-category taxonomy values; used for matching and mission alignment.")
    start_date: str = Field(..., description="Project start date as YYYY-MM-DD.")
    end_date: str = Field(..., description="Project end date as YYYY-MM-DD; must be on or after start_date.")
    total_budget: int = Field(..., gt=0, description="Total project budget in whole USD; quoted in proposals.")
    funding_goal: int = Field(..., gt=0, description="Amount to raise through the sponsor in whole USD; defaults to total_budget at creation.")
    legal_entity_type: str = Field(..., description="Grantee legal identity per sponsor requirements.")
    tax_id_type: str = Field(..., description="US tax ID type used for sponsor-side tax reporting: ssn or ein.")
    lead_name: str = Field(..., description="Primary contact name; used as {{lead.name}} in templates.")
    lead_email: str = Field(..., description="Primary contact email; used as {{lead.email}} in templates.")
    status: str = Field(default="active", description="Lifecycle status; always 'active' in this environment.")


class NonprofitOrganization(BaseModel):
    """A Burbank-area nonprofit candidate fiscal sponsor."""

    id: str = Field(..., description="Unique auto-generated ID, e.g. org_burbank_arts_ed.")
    name: str = Field(..., description="Legal name as on file with the IRS (Pub 78 lists legal names only).")
    dba: Optional[str] = Field(default=None, description="Doing business as name; null when none.")
    ein: str = Field(..., pattern=r"^\d{2}-\d{7}$", description="Employer Identification Number formatted XX-XXXXXXX.")
    ico: Optional[str] = Field(default=None, description="In Care Of name from the IRS Business Master File; optional.")
    street: str = Field(..., description="Mailing street address; used with city/state/zip for auto-revocation checks.")
    city: str = Field(..., description="Mailing city.")
    state: str = Field(..., description="Mailing state, e.g. CA.")
    zip: str = Field(..., description="Mailing ZIP code.")
    website: Optional[str] = Field(default=None, description="Organization website; optional.")
    mission: str = Field(..., description="Mission statement from Form 990 Part I or public profile; used for alignment scoring.")
    irs_subsection: str = Field(..., description="IRS subsection code, e.g. 501(c)(3) or 501(c)(6); only 501(c)(3) public charities can serve as fiscal sponsors.")
    classification: str = Field(..., description="BMF CLASSIFICATION codes, e.g. Charitable Organization; Educational Organization.")
    ruling_date: str = Field(..., description="Date IRS recognized exemption, as YYYY-MM.")
    deductibility: str = Field(..., description="contributions_deductible or not_deductible; mirrors Pub 78 deductibility status.")
    pub78_status: str = Field(..., description="listed or not_listed; the authoritative safe-harbor list for deductible contributions.")
    foundation_code: Optional[str] = Field(default=None, description="Public charity vs private foundation classification, e.g. 170(b)(1)(A)(vi).")
    ntee_code: str = Field(..., description="NTEE code, e.g. O23, P20, B82.")
    ntee_category: str = Field(..., description="Derived human-readable NTEE major group, e.g. Youth Development / Boys and Girls Clubs.")
    filing_req_cd: str = Field(..., description="Form the org files: 990, 990EZ, or 990N.")
    last_990_filed_year: int = Field(..., ge=1900, description="Year of the most recent Form 990 filed; basis of the Form 990 currency check.")
    revenue_amt: int = Field(default=0, ge=0, description="Latest Form 990 revenue in whole USD (ProPublica-extracted).")
    expense_amt: int = Field(default=0, ge=0, description="Latest Form 990 expenses in whole USD.")
    net_assets: int = Field(default=0, ge=0, description="Latest Form 990 net assets in whole USD.")
    ag_may_operate_or_solicit_in_ca: str = Field(..., description="CA Attorney General operating status: Yes, No, Not Operating/Dissolved, or Undetermined.")
    ag_registry_status: str = Field(..., description="CA AG Registry of Charitable Trusts status vocabulary.")
    ag_state_charity_reg_num: Optional[str] = Field(default=None, description="CA AG CT registration number; optional.")
    ag_last_renewal_date: Optional[str] = Field(default=None, description="CA AG RRF-1 renewal date as YYYY-MM-DD; optional.")
    ftb_revocation_status: bool = Field(default=False, description="CA Franchise Tax Board revocation flag; false means not revoked.")
    on_auto_revocation_list: bool = Field(default=False, description="Whether the org is on the IRS Auto-Revocation List; false normally.")
    service_categories: List[str] = Field(..., description="Subset of the service-category taxonomy the org serves.")
    fiscal_sponsorship_offered: bool = Field(..., description="Whether the org runs a fiscal sponsorship program; required.")
    admin_fee_pct: Optional[int] = Field(default=None, ge=5, le=15, description="Typical admin fee percentage, 5-15; null when not offered.")
    services_provided: List[str] = Field(default_factory=list, description="Sponsorship services offered, e.g. payroll, 990 reporting, segregated account, donor receipts.")
    models_offered: List[str] = Field(default_factory=list, description="Colvin fiscal sponsorship models offered: Model A, Model C.")
    eligibility_notes: Optional[str] = Field(default=None, description="Optional notes on intake criteria.")
    contact_name: str = Field(..., description="Real executive director or contact name for outreach.")
    contact_title: str = Field(..., description="Contact job title.")
    contact_email: str = Field(..., description="Contact email.")
    contact_phone: str = Field(..., description="Contact phone.")
    region: str = Field(default="Burbank", description="Geographic scope of service; some seeds are Burbank-area.")


class AttorneyGeneral(BaseModel):
    """CA Attorney General registry fields inside a Charity Check evidence record."""

    ag_may_operate_or_solicit_in_ca: Optional[str] = Field(default=None, description="Whether the org may operate/solicit in CA.")
    ag_registry_status: Optional[str] = Field(default=None, description="CA AG Registry status.")
    ag_state_charity_reg_num: Optional[str] = Field(default=None, description="CT registration number.")
    ag_last_renewal_date: Optional[str] = Field(default=None, description="RRF-1 renewal date.")
    ag_as_of_date: Optional[str] = Field(default=None, description="Data as-of date.")


class FranchiseTaxBoard(BaseModel):
    """CA Franchise Tax Board fields inside a Charity Check evidence record."""

    ftb_revocation_status: Optional[bool] = Field(default=None, description="FTB revocation flag.")


class RegistryEvidence(BaseModel):
    """Verbatim-shaped registry record used as EligibilityCheck evidence."""

    ein: Optional[str] = Field(default=None, description="EIN from the underlying registry record.")
    name: Optional[str] = Field(default=None, description="Legal name as recorded by the registry.")
    street: Optional[str] = Field(default=None, description="BMF street field.")
    city: Optional[str] = Field(default=None, description="BMF city field.")
    state: Optional[str] = Field(default=None, description="BMF state field.")
    zip: Optional[str] = Field(default=None, description="BMF ZIP field.")
    country: Optional[str] = Field(default=None, description="Country field.")
    subsection: Optional[str] = Field(default=None, description="IRS subsection, e.g. 501(c)(3).")
    classification: Optional[str] = Field(default=None, description="BMF classification codes.")
    ruling_date: Optional[str] = Field(default=None, description="Date IRS recognized exemption.")
    deductibility: Optional[str] = Field(default=None, description="Pub 78 deductibility code/status.")
    foundation: Optional[str] = Field(default=None, description="BMF foundation code description.")
    filing_req_cd: Optional[str] = Field(default=None, description="BMF filing requirement code.")
    ntee_cd: Optional[str] = Field(default=None, description="NTEE code.")
    organization_name: Optional[str] = Field(default=None, description="Organization name in a Charity Check record.")
    attorney_general: Optional[AttorneyGeneral] = Field(default=None, description="CA AG registry object.")
    franchise_tax_board: Optional[FranchiseTaxBoard] = Field(default=None, description="CA FTB object.")
    listed: Optional[bool] = Field(default=None, description="Auto-revocation list membership flag.")
    last_990_filed_year: Optional[int] = Field(default=None, description="Latest 990 filing year.")
    revenue_amt: Optional[int] = Field(default=None, description="Latest 990 revenue.")
    expense_amt: Optional[int] = Field(default=None, description="Latest 990 expenses.")
    net_assets: Optional[int] = Field(default=None, description="Latest 990 net assets.")
    fiscal_sponsorship_offered: Optional[bool] = Field(default=None, description="Whether a fiscal sponsorship program is offered.")
    note: Optional[str] = Field(default=None, description="Free-form registry note.")
    project_category: Optional[str] = Field(default=None, description="Project service category for alignment evidence.")
    org_categories: List[str] = Field(default_factory=list, description="Organization service categories for alignment evidence.")
    score: Optional[str] = Field(default=None, description="Mission alignment score: strong/partial/weak.")


class EligibilityCheck(BaseModel):
    """One verification event against a real public registry."""

    id: str = Field(..., description="Unique auto-generated check ID.")
    organization_id: str = Field(..., description="FK to NonprofitOrganization; the org being verified.")
    project_id: Optional[str] = Field(default=None, description="Optional FK to Project; present when mission alignment is scored.")
    check_type: str = Field(..., description="One of the documented registry check types.")
    status: str = Field(..., description="pending, running, pass, warn, or fail.")
    source: str = Field(..., description="Which registry the check simulates.")
    evidence: RegistryEvidence = Field(default_factory=RegistryEvidence, description="JSON of the underlying registry record, verbatim-shaped.")
    ran_at: str = Field(..., description="Timestamp of the check; audit trail, valid only at time of check.")
    notes: Optional[str] = Field(default=None, description="Optional free text.")


class OutreachTemplate(BaseModel):
    """Reference-data email template for approaching a prospective fiscal sponsor."""

    id: str = Field(..., description="Unique auto-generated ID, e.g. tpl_initial.")
    name: str = Field(..., description="Template name, e.g. Initial inquiry.")
    stage: str = Field(..., description="Pipeline stage: initial, follow_up, proposal, thank_you, decline.")
    subject_template: str = Field(..., description="Subject line with canonical {{placeholders}} allowed.")
    body_template: str = Field(..., description="Email body with canonical {{placeholders}} allowed.")
    placeholders: List[str] = Field(..., description="Placeholders used by the template; must be a subset of the canonical placeholder set.")
    notes: Optional[str] = Field(default=None, description="Optional usage guidance.")


class OutreachMessage(BaseModel):
    """A rendered, sent/tracked email to one organization."""

    id: str = Field(..., description="Unique auto-generated ID, e.g. msg_0001.")
    organization_id: str = Field(..., description="FK to NonprofitOrganization.")
    project_id: str = Field(..., description="FK to Project.")
    template_id: str = Field(..., description="FK to OutreachTemplate.")
    subject: str = Field(..., description="Rendered subject line.")
    body: str = Field(..., description="Rendered email body.")
    status: str = Field(default="draft", description="Lifecycle status: draft, sent, replied, meeting_scheduled, declined, no_response.")
    sent_at: Optional[str] = Field(default=None, description="Datetime when sent; null until sent.")
    follow_up_due_at: Optional[str] = Field(default=None, description="Date when follow-up becomes due; auto-set to sent_at + 7 days.")
    response_summary: str = Field(default="", description="Notes from the reply; optional.")
    last_activity_at: str = Field(..., description="Auto timestamp of the last state change.")


class MOU(BaseModel):
    """The signed fiscal sponsorship agreement (Memorandum of Understanding) tracker."""

    id: str = Field(..., description="Unique auto-generated ID, e.g. mou_0001.")
    organization_id: str = Field(..., description="FK to NonprofitOrganization; the Sponsor.")
    project_id: str = Field(..., description="FK to Project; the Sponsored Organization.")
    status: str = Field(default="draft", description="Lifecycle status: draft, sent_for_signature, signed, active, terminated, expired, cancelled.")
    model: str = Field(..., description="Relationship structure: Model A (Direct/Comprehensive) or Model C (Pre-approved Grant).")
    project_description: str = Field(..., description="Schedule A-style project scope.")
    effective_date: str = Field(..., description="Term commencement date; activation blocked until this date.")
    end_date: str = Field(..., description="Term end date, later than effective_date; default term is 1 year.")
    admin_fee_pct: int = Field(..., ge=5, le=15, description="Administrative fee percentage; must be 5-15.")
    sponsor_duties: str = Field(..., description="Sponsor obligations: segregated designated account, receive donations, disburse on written request, complete discretion and control over funds.")
    project_duties: str = Field(..., description="Project obligations: implement the project, use funds solely for the project, operate consistently with Sponsor's tax-exempt status.")
    termination_provisions: str = Field(..., description="Grounds for termination, notice, and asset/fund disposition on termination.")
    asset_ownership: str = Field(..., description="Who owns work product/assets and disposition on spin-off.")
    lobbying_restriction: str = Field(..., description="No electioneering / substantial lobbying restriction required for 501(c)(3).")
    insurance_requirement: str = Field(..., description="e.g. project covered under Sponsor's liability coverage or obtains its own.")
    sponsor_signatory: Optional[str] = Field(default=None, description="Authorized officer of Sponsor; null until sponsor signs.")
    project_signatory: Optional[str] = Field(default=None, description="Project lead; null until project signs.")
    sponsor_signed_at: Optional[str] = Field(default=None, description="Datetime the sponsor signature was recorded; null until then.")
    project_signed_at: Optional[str] = Field(default=None, description="Datetime the project signature was recorded; null until then.")
    signed_at: Optional[str] = Field(default=None, description="Datetime set when both signatures are present.")
    terminated_at: Optional[str] = Field(default=None, description="Datetime termination takes effect; null until terminated.")
    termination_reason: Optional[str] = Field(default=None, description="Required to terminate; null until set.")
    renewal_required: bool = Field(default=True, description="Whether the MOU must be re-executed/amended annually.")
    created_at: str = Field(..., description="Auto creation timestamp.")


class ActivityLog(BaseModel):
    """Supporting audit-trail record."""

    id: str = Field(..., description="Unique auto-generated ID.")
    entity_type: str = Field(..., description="e.g. mou, outreach_message.")
    entity_id: str = Field(..., description="ID of the entity the event concerns.")
    event: str = Field(..., description="e.g. eligibility_report_completed, outreach_sent, mou_signed.")
    at: str = Field(..., description="Auto timestamp.")
    detail: Optional[str] = Field(default=None, description="Optional detail.")


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------

def _seed_organizations() -> Dict[str, NonprofitOrganization]:
    """Seeded Burbank-area nonprofit directory (14 real orgs)."""
    seeds = [
        {
            "id": "org_bgc_burbank",
            "name": "Boys & Girls Club of Burbank and Greater East Valley Inc",
            "dba": None,
            "ein": "95-4485745",
            "ico": None,
            "street": "300 E Angeleno Ave",
            "city": "Burbank",
            "state": "CA",
            "zip": "91502-1311",
            "website": "https://www.bgcburbank.org",
            "mission": "To enable all youth, especially those who need us most, to reach their full potential as productive, caring, responsible citizens.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization; Educational Organization",
            "ruling_date": "1994-08",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "O23",
            "ntee_category": "Youth Development / Boys and Girls Clubs",
            "filing_req_cd": "990",
            "last_990_filed_year": 2024,
            "revenue_amt": 7650830,
            "expense_amt": 6319727,
            "net_assets": 8942140,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0058345",
            "ag_last_renewal_date": "2026-01-15",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Children Youth & Families", "Youth Development", "Education"],
            "fiscal_sponsorship_offered": False,
            "admin_fee_pct": None,
            "services_provided": [],
            "models_offered": [],
            "eligibility_notes": "Large youth-serving agency; no advertised fiscal sponsorship program.",
            "contact_name": "Shanna Warren",
            "contact_title": "Executive Director",
            "contact_email": "swarren@bgcburbank.org",
            "contact_phone": "(818) 842-9333",
            "region": "Burbank",
        },
        {
            "id": "org_burbank_arts_ed",
            "name": "Burbank Arts & Education Foundation",
            "dba": None,
            "ein": "20-5128863",
            "ico": None,
            "street": "PO Box 11534",
            "city": "Burbank",
            "state": "CA",
            "zip": "91510",
            "website": "https://burbankartsed.org",
            "mission": "To support arts and education programs in Burbank public schools and the community.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization",
            "ruling_date": "2006-09",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "B12",
            "ntee_category": "Education / Fund Raising & Fund Distribution",
            "filing_req_cd": "990",
            "last_990_filed_year": 2024,
            "revenue_amt": 206043,
            "expense_amt": 196820,
            "net_assets": 841048,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0149872",
            "ag_last_renewal_date": "2025-11-10",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Arts & Culture", "Education", "Children Youth & Families"],
            "fiscal_sponsorship_offered": True,
            "admin_fee_pct": 10,
            "services_provided": ["donor receipts", "segregated account", "990 reporting", "grant administration"],
            "models_offered": ["Model A", "Model C"],
            "eligibility_notes": "Offers fiscal sponsorship to arts and education projects; 10% administrative fee.",
            "contact_name": "Jennifer Lorigo",
            "contact_title": "Executive Director",
            "contact_email": "jennifer@burbankartsed.org",
            "contact_phone": "(818) 238-1108",
            "region": "Burbank",
        },
        {
            "id": "org_burbank_temporary_aid",
            "name": "Burbank Temporary Aid Center Inc",
            "dba": "Home Again LA",
            "ein": "95-3309130",
            "ico": None,
            "street": "1304 W Burbank Blvd",
            "city": "Burbank",
            "state": "CA",
            "zip": "91506",
            "website": "https://www.homeagainla.org",
            "mission": "To provide food, services and hope to individuals and families in need in the Burbank community.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization",
            "ruling_date": "1971-02",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "P60",
            "ntee_category": "Human Services / Food & Aid",
            "filing_req_cd": "990",
            "last_990_filed_year": 2024,
            "revenue_amt": 651240,
            "expense_amt": 622980,
            "net_assets": 287300,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0045338",
            "ag_last_renewal_date": "2025-08-20",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Food Insecurity", "Homelessness", "Social Services"],
            "fiscal_sponsorship_offered": False,
            "admin_fee_pct": None,
            "services_provided": [],
            "models_offered": [],
            "eligibility_notes": "Direct-service social services agency; no advertised fiscal sponsorship program.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "info@homeagainla.org",
            "contact_phone": "(818) 848-2490",
            "region": "Burbank",
        },
        {
            "id": "org_burbank_ymca",
            "name": "Young Men's Christian Association of Burbank",
            "dba": "Burbank Community YMCA",
            "ein": "95-1664139",
            "ico": None,
            "street": "321 E Magnolia Blvd",
            "city": "Burbank",
            "state": "CA",
            "zip": "91502",
            "website": "https://www.burbankymca.org",
            "mission": "To put Christian principles into practice through programs that build healthy spirit, mind and body for all.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization; Educational Organization",
            "ruling_date": "1947-02",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "P20",
            "ntee_category": "Human Services / YMCA",
            "filing_req_cd": "990",
            "last_990_filed_year": 2024,
            "revenue_amt": 7213417,
            "expense_amt": 8400052,
            "net_assets": 3568463,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0017393",
            "ag_last_renewal_date": "2025-05-15",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Children Youth & Families", "Health/Nutrition", "Social Services", "Youth Development"],
            "fiscal_sponsorship_offered": True,
            "admin_fee_pct": 8,
            "services_provided": ["payroll", "990 reporting", "segregated account", "donor receipts"],
            "models_offered": ["Model A"],
            "eligibility_notes": "Offers Model A comprehensive sponsorship; 8% administrative fee.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "info@burbankymca.org",
            "contact_phone": "(818) 842-2040",
            "region": "Burbank",
        },
        {
            "id": "org_family_service_burbank",
            "name": "Family Service Agency of Burbank",
            "dba": None,
            "ein": "95-6118623",
            "ico": None,
            "street": "2721 W Burbank Blvd",
            "city": "Burbank",
            "state": "CA",
            "zip": "91505",
            "website": "https://www.fsaburbank.org",
            "mission": "To strengthen individuals and families through counseling, education and support services.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization",
            "ruling_date": "1958-09",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "P46",
            "ntee_category": "Human Services / Family Counseling",
            "filing_req_cd": "990",
            "last_990_filed_year": 2024,
            "revenue_amt": 1719745,
            "expense_amt": 1594764,
            "net_assets": 2291218,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0061177",
            "ag_last_renewal_date": "2025-10-05",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Mental Health", "Children Youth & Families", "Social Services", "Health/Nutrition"],
            "fiscal_sponsorship_offered": True,
            "admin_fee_pct": 10,
            "services_provided": ["grant administration", "segregated account", "990 reporting"],
            "models_offered": ["Model C"],
            "eligibility_notes": "Offers Model C pre-approved grant sponsorship; 10% administrative fee.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "info@fsaburbank.org",
            "contact_phone": "(818) 845-7671",
            "region": "Burbank",
        },
        {
            "id": "org_burbank_housing",
            "name": "Burbank Housing Corporation",
            "dba": None,
            "ein": "95-2627136",
            "ico": None,
            "street": "1819 Grismer Ave",
            "city": "Burbank",
            "state": "CA",
            "zip": "91504",
            "website": "https://www.burbankhousing.org",
            "mission": "To develop and preserve affordable housing for low- and moderate-income residents of Burbank.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization",
            "ruling_date": "1998-12",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "L80",
            "ntee_category": "Housing Support",
            "filing_req_cd": "990",
            "last_990_filed_year": 2024,
            "revenue_amt": 5200000,
            "expense_amt": 4100000,
            "net_assets": 49400000,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0033844",
            "ag_last_renewal_date": "2025-06-30",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Housing", "Economic Development", "Social Services"],
            "fiscal_sponsorship_offered": False,
            "admin_fee_pct": None,
            "services_provided": [],
            "models_offered": [],
            "eligibility_notes": "Housing developer; no advertised fiscal sponsorship program.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "info@burbankhousing.org",
            "contact_phone": "(818) 842-4245",
            "region": "Burbank",
        },
        {
            "id": "org_convalescent_aid",
            "name": "Convalescent Aid Society",
            "dba": None,
            "ein": "95-1782304",
            "ico": None,
            "street": "3255 E Foothill Blvd",
            "city": "Pasadena",
            "state": "CA",
            "zip": "91107",
            "website": "https://www.convalescentaidsociety.org",
            "mission": "To provide medical equipment and supplies to people in need across the San Gabriel Valley, including Burbank.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization",
            "ruling_date": "1959-03",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "E50",
            "ntee_category": "Health Care / Convalescent Aid",
            "filing_req_cd": "990",
            "last_990_filed_year": 2025,
            "revenue_amt": 2113789,
            "expense_amt": 1835354,
            "net_assets": 9588832,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0027821",
            "ag_last_renewal_date": "2025-09-12",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Health/Nutrition", "Social Services"],
            "fiscal_sponsorship_offered": False,
            "admin_fee_pct": None,
            "services_provided": [],
            "models_offered": [],
            "eligibility_notes": "Serves Burbank residents; headquartered in Pasadena.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "info@convalescentaidsociety.org",
            "contact_phone": "(626) 792-9060",
            "region": "Burbank-area",
        },
        {
            "id": "org_kids_dental_clinic",
            "name": "Kids' Community Dental Clinic",
            "dba": "Kids Community Clinic of Burbank",
            "ein": "95-4791296",
            "ico": None,
            "street": "1819 W Verdugo Ave",
            "city": "Burbank",
            "state": "CA",
            "zip": "91506",
            "website": "https://www.kidscommunitydental.org",
            "mission": "To provide dental care and education to underserved children in the Burbank community.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization",
            "ruling_date": "2001-04",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "E30",
            "ntee_category": "Health Care / Dental Health",
            "filing_req_cd": "990",
            "last_990_filed_year": 2024,
            "revenue_amt": 959464,
            "expense_amt": 1045350,
            "net_assets": 1481477,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0086543",
            "ag_last_renewal_date": "2025-04-22",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Health/Nutrition", "Children Youth & Families"],
            "fiscal_sponsorship_offered": False,
            "admin_fee_pct": None,
            "services_provided": [],
            "models_offered": [],
            "eligibility_notes": "Direct-service health clinic; no advertised fiscal sponsorship program.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "info@kidscommunitydental.org",
            "contact_phone": "(818) 843-0123",
            "region": "Burbank",
        },
        {
            "id": "org_burbank_y_service",
            "name": "Burbank Y Service Club Inc",
            "dba": None,
            "ein": "77-0104228",
            "ico": None,
            "street": "PO Box 1031",
            "city": "Burbank",
            "state": "CA",
            "zip": "91507",
            "website": None,
            "mission": "To support youth and community service programs in Burbank.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization",
            "ruling_date": "1975-06",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "B82",
            "ntee_category": "Philanthropy / Service Clubs",
            "filing_req_cd": "990EZ",
            "last_990_filed_year": 2024,
            "revenue_amt": 79217,
            "expense_amt": 68350,
            "net_assets": 112400,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0091276",
            "ag_last_renewal_date": "2025-03-18",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Youth Development", "Social Services", "Children Youth & Families"],
            "fiscal_sponsorship_offered": False,
            "admin_fee_pct": None,
            "services_provided": [],
            "models_offered": [],
            "eligibility_notes": "Small service club; no advertised fiscal sponsorship program.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "info@burbankyserviceclub.org",
            "contact_phone": "(818) 555-0100",
            "region": "Burbank",
        },
        {
            "id": "org_clubfoot_care",
            "name": "Clubfoot Community Advocacy Resource & Support Inc",
            "dba": None,
            "ein": "82-0830147",
            "ico": None,
            "street": "635 N Beachwood Dr",
            "city": "Burbank",
            "state": "CA",
            "zip": "91506",
            "website": None,
            "mission": "To provide support, education and advocacy for families affected by clubfoot.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization",
            "ruling_date": "2018-02",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "E60",
            "ntee_category": "Health Care / Health Support",
            "filing_req_cd": "990N",
            "last_990_filed_year": 2024,
            "revenue_amt": 15000,
            "expense_amt": 12000,
            "net_assets": 5000,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0176543",
            "ag_last_renewal_date": "2025-07-01",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Health/Nutrition", "Children Youth & Families"],
            "fiscal_sponsorship_offered": False,
            "admin_fee_pct": None,
            "services_provided": [],
            "models_offered": [],
            "eligibility_notes": "Small 990-N filer; no advertised fiscal sponsorship program.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "info@clubfootcare.org",
            "contact_phone": "(818) 555-0101",
            "region": "Burbank",
        },
        {
            "id": "org_burbank_b2v",
            "name": "Burbank B2V",
            "dba": None,
            "ein": "82-3900862",
            "ico": None,
            "street": "1227 N Beachwood Dr",
            "city": "Burbank",
            "state": "CA",
            "zip": "91506",
            "website": None,
            "mission": "To honor and support veterans and active-duty service members through community events and services.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization",
            "ruling_date": "2018-06",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "T30",
            "ntee_category": "Philanthropy / Fund Raising",
            "filing_req_cd": "990N",
            "last_990_filed_year": 2024,
            "revenue_amt": 0,
            "expense_amt": 0,
            "net_assets": 0,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0189034",
            "ag_last_renewal_date": "2025-02-14",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Veterans", "Festivals & Events", "Social Services"],
            "fiscal_sponsorship_offered": False,
            "admin_fee_pct": None,
            "services_provided": [],
            "models_offered": [],
            "eligibility_notes": "Very small 990-N filer; too small to sponsor.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "info@burbankb2v.org",
            "contact_phone": "(818) 555-0102",
            "region": "Burbank",
        },
        {
            "id": "org_friends_burbank_library",
            "name": "Friends of the Burbank Public Library",
            "dba": None,
            "ein": "95-6080644",
            "ico": None,
            "street": "110 S Glenoaks Blvd",
            "city": "Burbank",
            "state": "CA",
            "zip": "91502",
            "website": "https://www.burbanklibrary.com/friends",
            "mission": "To support and promote the Burbank Public Library through advocacy, fundraising and volunteer service.",
            "irs_subsection": "501(c)(3)",
            "classification": "Charitable Organization; Educational Organization",
            "ruling_date": "1978-05",
            "deductibility": "contributions_deductible",
            "pub78_status": "listed",
            "foundation_code": "170(b)(1)(A)(vi)",
            "ntee_code": "B70",
            "ntee_category": "Education / Libraries",
            "filing_req_cd": "990EZ",
            "last_990_filed_year": 2024,
            "revenue_amt": 52000,
            "expense_amt": 41000,
            "net_assets": 98000,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0036128",
            "ag_last_renewal_date": "2025-11-30",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Education", "Arts & Culture"],
            "fiscal_sponsorship_offered": False,
            "admin_fee_pct": None,
            "services_provided": [],
            "models_offered": [],
            "eligibility_notes": "Library support group; no advertised fiscal sponsorship program.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "friends@burbanklibrary.org",
            "contact_phone": "(818) 555-0103",
            "region": "Burbank",
        },
        {
            "id": "org_burbank_chamber",
            "name": "Burbank Chamber of Commerce",
            "dba": None,
            "ein": "95-0583680",
            "ico": None,
            "street": "200 W Magnolia Blvd",
            "city": "Burbank",
            "state": "CA",
            "zip": "91502",
            "website": "https://www.burbankchamber.org",
            "mission": "To promote and support the business community of Burbank.",
            "irs_subsection": "501(c)(6)",
            "classification": "Chamber of Commerce",
            "ruling_date": "1942-03",
            "deductibility": "not_deductible",
            "pub78_status": "not_listed",
            "foundation_code": None,
            "ntee_code": "S41",
            "ntee_category": "Community Improvement / Chambers of Commerce",
            "filing_req_cd": "990",
            "last_990_filed_year": 2024,
            "revenue_amt": 497315,
            "expense_amt": 479057,
            "net_assets": 200933,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0048532",
            "ag_last_renewal_date": "2025-12-01",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Economic Development"],
            "fiscal_sponsorship_offered": False,
            "admin_fee_pct": None,
            "services_provided": [],
            "models_offered": [],
            "eligibility_notes": "501(c)(6) business league; cannot serve as a fiscal sponsor.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "info@burbankchamber.org",
            "contact_phone": "(818) 846-3111",
            "region": "Burbank",
        },
        {
            "id": "org_burbank_hospitality",
            "name": "Burbank Hospitality Association",
            "dba": None,
            "ein": "45-4808327",
            "ico": None,
            "street": "PO Box 8912",
            "city": "Burbank",
            "state": "CA",
            "zip": "91510",
            "website": None,
            "mission": "To represent and promote the hospitality and tourism industry in Burbank.",
            "irs_subsection": "501(c)(6)",
            "classification": "Business League",
            "ruling_date": "2014-05",
            "deductibility": "not_deductible",
            "pub78_status": "not_listed",
            "foundation_code": None,
            "ntee_code": "S41",
            "ntee_category": "Community Improvement / Business Leagues",
            "filing_req_cd": "990",
            "last_990_filed_year": 2024,
            "revenue_amt": 1321697,
            "expense_amt": 1386910,
            "net_assets": 1172542,
            "ag_may_operate_or_solicit_in_ca": "Yes",
            "ag_registry_status": "Current",
            "ag_state_charity_reg_num": "CT0192233",
            "ag_last_renewal_date": "2025-08-08",
            "ftb_revocation_status": False,
            "on_auto_revocation_list": False,
            "service_categories": ["Economic Development", "Festivals & Events"],
            "fiscal_sponsorship_offered": False,
            "admin_fee_pct": None,
            "services_provided": [],
            "models_offered": [],
            "eligibility_notes": "501(c)(6) business league; cannot serve as a fiscal sponsor.",
            "contact_name": "Executive Director",
            "contact_title": "Executive Director",
            "contact_email": "info@burbankhospitality.org",
            "contact_phone": "(818) 555-0104",
            "region": "Burbank",
        },
    ]
    return {seed["id"]: NonprofitOrganization(**seed) for seed in seeds}


def _seed_templates() -> Dict[str, OutreachTemplate]:
    """Reference outreach email templates (5)."""
    seeds = [
        {
            "id": "tpl_initial",
            "name": "Initial inquiry",
            "stage": "initial",
            "subject_template": "Fiscal sponsorship inquiry — {{project.name}} x {{organization.name}}",
            "body_template": (
                "Dear {{organization.contact_first_name}},\n\n"
                "My name is {{lead.name}} and I lead {{project.name}}, a {{project.category}} project whose\n"
                "mission is: {{project.mission}}.\n\n"
                "We are seeking a Burbank-based 501(c)(3) fiscal sponsor, and we believe {{organization.name}}\n"
                "is a natural partner: your mission — {{organization.mission}} — closely aligns with our work,\n"
                "and sponsorship would let us accept tax-deductible donations and grants to serve Burbank\n"
                "students this year.\n\n"
                "Could we schedule 20 minutes in the coming weeks to explore whether a fiscal sponsorship\n"
                "relationship would fit both our goals?\n\n"
                "Warmly,\n"
                "{{lead.name}} — {{lead.email}}"
            ),
            "placeholders": [
                "project.name", "organization.name", "project.mission", "project.category",
                "organization.contact_first_name", "lead.name", "lead.email",
            ],
            "notes": "Initial inquiry to a prospective fiscal sponsor.",
        },
        {
            "id": "tpl_follow_up",
            "name": "Follow-up",
            "stage": "follow_up",
            "subject_template": "Re: Fiscal sponsorship inquiry — {{project.name}}",
            "body_template": (
                "Dear {{organization.contact_first_name}},\n\n"
                "I wanted to follow up on my message about {{project.name}} seeking fiscal sponsorship with\n"
                "{{organization.name}}. We remain very interested in exploring a partnership and would welcome\n"
                "the chance to speak with you.\n\n"
                "Would you have 20 minutes in the coming week?\n\n"
                "Best,\n"
                "{{lead.name}}"
            ),
            "placeholders": [
                "project.name", "organization.name", "organization.contact_first_name", "lead.name",
            ],
            "notes": "Polite nudge after the initial inquiry, typically 7 days later.",
        },
        {
            "id": "tpl_proposal",
            "name": "Sponsorship proposal",
            "stage": "proposal",
            "subject_template": "Fiscal sponsorship proposal — {{project.name}}",
            "body_template": (
                "Dear {{organization.contact_first_name}},\n\n"
                "Following our conversation, I am pleased to share a full proposal for fiscal sponsorship of\n"
                "{{project.name}} with {{organization.name}}.\n\n"
                "Project description: {{project.description}}\n\n"
                "Budget and timeline:\n"
                "- Total budget: ${{project.total_budget}}\n"
                "- Funding goal: ${{project.funding_goal}}\n"
                "- Start date: {{project.start_date}}\n"
                "- End date: {{project.end_date}}\n"
                "- Project lead: {{project.lead_name}}\n\n"
                "We believe this project advances your mission — {{organization.mission}} — and we would be\n"
                "honored to have {{organization.name}} as our fiscal sponsor.\n\n"
                "Sincerely,\n"
                "{{lead.name}}"
            ),
            "placeholders": [
                "project.name", "organization.name", "project.description", "project.total_budget",
                "project.funding_goal", "project.start_date", "project.end_date", "project.lead_name",
                "organization.mission", "lead.name",
            ],
            "notes": "Full sponsorship pitch after a positive initial conversation.",
        },
        {
            "id": "tpl_thank_you",
            "name": "Thank-you / next steps",
            "stage": "thank_you",
            "subject_template": "Thank you — {{project.name}} x {{organization.name}}",
            "body_template": (
                "Dear {{organization.contact_first_name}},\n\n"
                "Thank you for your time and for your interest in {{project.name}}. We are grateful for the\n"
                "opportunity to work with {{organization.name}} and look forward to finalizing the fiscal\n"
                "sponsorship agreement (MOU) in the coming weeks.\n\n"
                "We will send the draft MOU for your review shortly.\n\n"
                "Warmly,\n"
                "{{lead.name}}"
            ),
            "placeholders": [
                "project.name", "organization.name", "organization.contact_first_name", "lead.name",
            ],
            "notes": "Thank-you and next steps after a meeting or a yes.",
        },
        {
            "id": "tpl_decline",
            "name": "Decline follow-through",
            "stage": "decline",
            "subject_template": "Re: Fiscal sponsorship inquiry — {{project.name}}",
            "body_template": (
                "Dear {{organization.contact_first_name}},\n\n"
                "Thank you for considering {{project.name}} for fiscal sponsorship. We completely understand\n"
                "your decision and appreciate the time you took to review our proposal.\n\n"
                "We hope to stay in touch and would welcome the opportunity to work together in the future.\n\n"
                "With gratitude,\n"
                "{{lead.name}}"
            ),
            "placeholders": [
                "project.name", "organization.name", "organization.contact_first_name", "lead.name",
            ],
            "notes": "Gracious close that keeps the door open.",
        },
    ]
    return {seed["id"]: OutreachTemplate(**seed) for seed in seeds}


def _seed_eligibility_checks() -> Dict[str, EligibilityCheck]:
    """Seeded prior registry screening of the arts-education sponsor candidate.

    Five checks (chk_0001-chk_0005) mirror the five MOU-required registry checks
    already completed for org_burbank_arts_ed. Every RegistryEvidence field is
    present explicitly (null for unset) so model_dump() round-trips the seed
    byte-for-byte.
    """
    ran_at = "2026-07-20T14:03:00Z"
    org_id = "org_burbank_arts_ed"

    def _ev(**overrides):
        evidence = {
            "ein": None,
            "name": None,
            "street": None,
            "city": None,
            "state": None,
            "zip": None,
            "country": None,
            "subsection": None,
            "classification": None,
            "ruling_date": None,
            "deductibility": None,
            "foundation": None,
            "filing_req_cd": None,
            "ntee_cd": None,
            "organization_name": None,
            "attorney_general": None,
            "franchise_tax_board": None,
            "listed": None,
            "last_990_filed_year": None,
            "revenue_amt": None,
            "expense_amt": None,
            "net_assets": None,
            "fiscal_sponsorship_offered": None,
            "note": None,
            "project_category": None,
            "org_categories": [],
            "score": None,
        }
        evidence.update(overrides)
        return evidence

    seeds = [
        {
            "id": "chk_0001",
            "organization_id": org_id,
            "project_id": None,
            "check_type": "irs_pub78",
            "status": "pass",
            "source": "IRS TEOS — Pub 78 Data",
            "evidence": _ev(
                ein="20-5128863",
                name="BURBANK ARTS & EDUCATION FOUNDATION",
                street="PO BOX 11534",
                city="BURBANK",
                state="CA",
                zip="91510",
                country="United States",
                subsection="501(c)(3)",
                classification="Charitable Organization",
                ruling_date="2006-09",
                deductibility="PC",
                foundation="Organization which receives a substantial part of its support from a governmental unit or the general public 170(b)(1)(A)(vi)",
                filing_req_cd="990",
                ntee_cd="B12",
            ),
            "ran_at": ran_at,
            "notes": None,
        },
        {
            "id": "chk_0002",
            "organization_id": org_id,
            "project_id": None,
            "check_type": "irs_auto_revocation",
            "status": "pass",
            "source": "IRS TEOS — Auto-Revocation List",
            "evidence": _ev(ein="20-5128863", listed=False),
            "ran_at": ran_at,
            "notes": None,
        },
        {
            "id": "chk_0003",
            "organization_id": org_id,
            "project_id": None,
            "check_type": "ca_ag_registry",
            "status": "pass",
            "source": "Candid Charity Check API (CA)",
            "evidence": _ev(
                ein="20-5128863",
                organization_name="BURBANK ARTS & EDUCATION FOUNDATION",
                attorney_general={
                    "ag_may_operate_or_solicit_in_ca": "Yes",
                    "ag_registry_status": "Current",
                    "ag_state_charity_reg_num": "CT0149872",
                    "ag_last_renewal_date": "11/10/2025 12:00:00 AM",
                    "ag_as_of_date": "07/20/2026 02:03:00 PM",
                },
            ),
            "ran_at": ran_at,
            "notes": None,
        },
        {
            "id": "chk_0004",
            "organization_id": org_id,
            "project_id": None,
            "check_type": "ca_ftb",
            "status": "pass",
            "source": "Candid Charity Check API (CA)",
            "evidence": _ev(franchise_tax_board={"ftb_revocation_status": False}),
            "ran_at": ran_at,
            "notes": None,
        },
        {
            "id": "chk_0005",
            "organization_id": org_id,
            "project_id": None,
            "check_type": "form990_currency",
            "status": "pass",
            "source": "ProPublica Nonprofit Explorer (IRS Form 990)",
            "evidence": _ev(
                ein="20-5128863",
                last_990_filed_year=2024,
                revenue_amt=206043,
                expense_amt=196820,
                net_assets=841048,
            ),
            "ran_at": ran_at,
            "notes": None,
        },
    ]
    return {seed["id"]: EligibilityCheck(**seed) for seed in seeds}


class BurbankFiscalSponsorScenario(BaseModel):
    """Top-level scenario model holding the complete fiscal-sponsorship state."""

    current_time: str = Field(default="2026-07-20T14:03:00Z", description="Current time as an ISO-8601 string.")
    projects: Dict[str, Project] = Field(default_factory=dict, description="Projects keyed by project ID.")
    organizations: Dict[str, NonprofitOrganization] = Field(default_factory=_seed_organizations, description="Seeded Burbank nonprofit directory keyed by org ID.")
    outreach_templates: Dict[str, OutreachTemplate] = Field(default_factory=_seed_templates, description="Reference outreach templates keyed by template ID.")
    eligibility_checks: Dict[str, EligibilityCheck] = Field(default_factory=_seed_eligibility_checks, description="Persisted eligibility checks keyed by check ID.")
    outreach_messages: Dict[str, OutreachMessage] = Field(default_factory=dict, description="Rendered/sent outreach messages keyed by message ID.")
    mous: Dict[str, MOU] = Field(default_factory=dict, description="Fiscal sponsorship agreements keyed by MOU ID.")
    activity_log: List[ActivityLog] = Field(default_factory=list, description="Audit trail.")
    next_project_seq: int = Field(default=0, ge=0, description="Counter for project IDs.")
    next_message_seq: int = Field(default=0, ge=0, description="Counter for outreach message IDs.")
    next_mou_seq: int = Field(default=0, ge=0, description="Counter for MOU IDs.")
    next_check_seq: int = Field(default=5, ge=0, description="Counter for eligibility check IDs.")
    next_activity_seq: int = Field(default=0, ge=0, description="Counter for activity log IDs.")


DATABASE_SCHEMA = [
    Project,
    NonprofitOrganization,
    AttorneyGeneral,
    FranchiseTaxBoard,
    RegistryEvidence,
    EligibilityCheck,
    OutreachTemplate,
    OutreachMessage,
    MOU,
    ActivityLog,
    BurbankFiscalSponsorScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class BurbankFiscalSponsorScout:
    """Fiscal-sponsorship vetting and securing environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = BurbankFiscalSponsorScenario(**config)

    # -- helpers ------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> date:
        return date.fromisoformat(self.config.current_time[:10])

    def _next_id(self, counter_attr: str, prefix: str) -> str:
        seq = getattr(self.config, counter_attr) + 1
        setattr(self.config, counter_attr, seq)
        return f"{prefix}_{seq:04d}"

    def _log(self, entity_type: str, entity_id: str, event: str, detail: str = "") -> None:
        self.config.activity_log.append(
            ActivityLog(
                id=self._next_id("next_activity_seq", "act"),
                entity_type=entity_type,
                entity_id=entity_id,
                event=event,
                at=self._now(),
                detail=detail,
            )
        )

    @staticmethod
    def _add_days(day_str: str, days: int) -> str:
        return (date.fromisoformat(day_str[:10]) + timedelta(days=days)).isoformat()

    @staticmethod
    def _to_int_amount(value, name: str) -> int:
        if isinstance(value, bool):
            raise ValidationError(f"{name} must be a whole-dollar amount")
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            if not value.is_integer():
                raise ValidationError(f"{name} must be a whole-dollar amount")
            return int(value)
        try:
            f = float(value)
            if f.is_integer():
                return int(f)
        except (TypeError, ValueError):
            pass
        raise ValidationError(f"{name} must be a whole-dollar amount")

    @staticmethod
    def _tokens(text: str) -> List[str]:
        words = re.findall(r"[a-z0-9']+", text.lower())
        return [w for w in words if w not in STOPWORDS and len(w) >= 3]

    @staticmethod
    def _format_ag_datetime(dt_str: str) -> str:
        try:
            dt = datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            try:
                dt = datetime.strptime(dt_str, "%Y-%m-%d")
            except ValueError:
                return dt_str
        hour12 = dt.hour % 12
        if hour12 == 0:
            hour12 = 12
        ampm = "AM" if dt.hour < 12 else "PM"
        return f"{dt.month}/{dt.day}/{dt.year} {hour12}:{dt.strftime('%M:%S')} {ampm}"

    def _foundation_label(self, org: NonprofitOrganization) -> str:
        if org.irs_subsection == "501(c)(3)" and org.foundation_code:
            return FOUNDATION_PHRASES.get(org.foundation_code, org.foundation_code)
        return "All organizations except 501(c)(3)"

    def _pub78_evidence(self, org: NonprofitOrganization) -> dict:
        evidence = {
            "ein": org.ein,
            "name": org.name.upper(),
        }
        if org.street:
            evidence["street"] = org.street.upper()
        evidence.update(
            {
                "city": org.city.upper(),
                "state": org.state.upper(),
                "zip": org.zip,
                "country": "United States",
                "subsection": org.irs_subsection,
                "classification": org.classification,
                "ruling_date": org.ruling_date,
                "deductibility": "PC"
                if org.deductibility == "contributions_deductible"
                else "Contributions are not deductible",
                "foundation": self._foundation_label(org),
                "filing_req_cd": org.filing_req_cd,
                "ntee_cd": org.ntee_code,
            }
        )
        return evidence

    def _ca_ag_evidence(self, org: NonprofitOrganization) -> dict:
        ag = {
            "ag_may_operate_or_solicit_in_ca": org.ag_may_operate_or_solicit_in_ca,
            "ag_registry_status": org.ag_registry_status,
        }
        if org.ag_state_charity_reg_num:
            ag["ag_state_charity_reg_num"] = org.ag_state_charity_reg_num
        if org.ag_last_renewal_date:
            ag["ag_last_renewal_date"] = self._format_ag_datetime(org.ag_last_renewal_date + "T00:00:00Z")
        ag["ag_as_of_date"] = self._format_ag_datetime(self._now())
        return {
            "ein": org.ein,
            "organization_name": org.name.upper(),
            "attorney_general": ag,
        }

    def _score_alignment(self, project: Project, org: NonprofitOrganization):
        """Return (score, rationale, keyword_overlap) for project-org alignment."""
        project_cat = project.category
        org_cats = list(org.service_categories)
        direct = project_cat in org_cats
        p_tokens = set(self._tokens(f"{project.mission} {project_cat}"))
        o_tokens = set(self._tokens(f"{org.mission} {org.ntee_category} {' '.join(org_cats)}"))
        overlap = sorted(p_tokens & o_tokens)
        if direct:
            score = "strong"
        elif overlap:
            score = "partial"
        else:
            score = "weak"
        org_cats_str = ", ".join(org_cats)
        if direct:
            rationale = f"Project category {project_cat} directly matches an org service category."
        elif overlap:
            rationale = (
                f"Project category {project_cat} overlaps org service categories ({org_cats_str}); "
                f"mission keywords overlap ({', '.join(overlap[:5])})."
            )
        else:
            rationale = (
                f"Project category {project_cat} has no overlap with org service categories "
                f"({org_cats_str}) or mission keywords."
            )
        return score, rationale, overlap

    def _run_single_check(self, check_type: str, org: NonprofitOrganization, project: Optional[Project]) -> dict:
        if check_type == "irs_pub78":
            passed = org.pub78_status == "listed" and org.deductibility == "contributions_deductible"
            return {
                "check_type": "irs_pub78",
                "status": "pass" if passed else "fail",
                "source": "IRS TEOS — Pub 78 Data",
                "evidence": self._pub78_evidence(org),
            }
        if check_type == "irs_auto_revocation":
            return {
                "check_type": "irs_auto_revocation",
                "status": "pass" if not org.on_auto_revocation_list else "fail",
                "source": "IRS TEOS — Auto-Revocation List",
                "evidence": {"ein": org.ein, "listed": org.on_auto_revocation_list},
            }
        if check_type == "ca_ag_registry":
            ag_ok = org.ag_may_operate_or_solicit_in_ca == "Yes" and (
                org.ag_registry_status or ""
            ).startswith(("Current", "Exempt"))
            return {
                "check_type": "ca_ag_registry",
                "status": "pass" if ag_ok else "fail",
                "source": "Candid Charity Check API (CA)",
                "evidence": self._ca_ag_evidence(org),
            }
        if check_type == "ca_ftb":
            return {
                "check_type": "ca_ftb",
                "status": "pass" if not org.ftb_revocation_status else "fail",
                "source": "Candid Charity Check API (CA)",
                "evidence": {"franchise_tax_board": {"ftb_revocation_status": org.ftb_revocation_status}},
            }
        if check_type == "form990_currency":
            current_year = self._today().year
            passed = org.last_990_filed_year >= current_year - 2
            return {
                "check_type": "form990_currency",
                "status": "pass" if passed else "fail",
                "source": "ProPublica Nonprofit Explorer (IRS Form 990)",
                "evidence": {
                    "ein": org.ein,
                    "last_990_filed_year": org.last_990_filed_year,
                    "revenue_amt": org.revenue_amt,
                    "expense_amt": org.expense_amt,
                    "net_assets": org.net_assets,
                },
            }
        if check_type == "fiscal_sponsorship_program":
            status = "pass" if org.fiscal_sponsorship_offered else "warn"
            note = (
                "Org offers a fiscal sponsorship program."
                if org.fiscal_sponsorship_offered
                else "Org is in good standing but does not advertise a fiscal sponsorship program; outreach may be declined."
            )
            return {
                "check_type": "fiscal_sponsorship_program",
                "status": status,
                "source": "Self-reported (Fiscal Sponsor Directory model)",
                "evidence": {"fiscal_sponsorship_offered": org.fiscal_sponsorship_offered, "note": note},
            }
        if check_type == "mission_alignment":
            if project is None:
                raise InvalidCheckError("mission_alignment requires a project_id")
            score, _rationale, _overlap = self._score_alignment(project, org)
            status = "pass" if score in ("strong", "partial") else "warn"
            return {
                "check_type": "mission_alignment",
                "status": status,
                "source": "Project category × org categories",
                "evidence": {
                    "project_category": project.category,
                    "org_categories": list(org.service_categories),
                    "score": score,
                },
            }
        raise InvalidCheckError(f"unknown check type: {check_type}")

    def _build_summary(self, org: NonprofitOrganization, checks: List[EligibilityCheck]) -> str:
        if not checks:
            return "In good standing with IRS and California. Eligible for fiscal sponsorship."
        fails = [c.check_type for c in checks if c.status == "fail"]
        if fails:
            if "irs_pub78" in fails and org.irs_subsection != "501(c)(3)":
                return (
                    "Not a 501(c)(3); contributions are not deductible; not listed in Pub 78 data. "
                    f"Organizations classified as {org.irs_subsection} cannot serve as fiscal sponsors."
                )
            return "Not in good standing: " + "; ".join(fails) + "."
        parts = ["In good standing with IRS and California."]
        fs = next((c for c in checks if c.check_type == "fiscal_sponsorship_program"), None)
        ma = next((c for c in checks if c.check_type == "mission_alignment"), None)
        if fs is not None and fs.status == "warn":
            parts.append("No fiscal sponsorship program;")
            if ma is not None:
                parts.append(f"mission alignment {ma.evidence.score if ma.evidence else 'unknown'}.")
            else:
                parts.append("outreach may still be considered on a case-by-case basis.")
        else:
            if ma is not None:
                parts.append(f"Mission alignment {ma.evidence.score if ma.evidence else 'unknown'}.")
            elif fs is None:
                parts.append("Eligible for fiscal sponsorship.")
        return " ".join(parts)

    def _latest_report_failing_checks(self, organization_id: str) -> List[str]:
        org_checks = [
            c for c in self.config.eligibility_checks.values() if c.organization_id == organization_id
        ]
        if not org_checks:
            return []
        latest_ran_at = max(c.ran_at for c in org_checks)
        latest = [c for c in org_checks if c.ran_at == latest_ran_at]
        return sorted(
            c.check_type
            for c in latest
            if c.check_type in MOU_REQUIRED_CHECKS and c.status == "fail"
        )

    def _placeholder_values(self, org: NonprofitOrganization, project: Project) -> dict:
        return {
            "project.name": project.name,
            "project.mission": project.mission,
            "project.description": project.description,
            "project.category": project.category,
            "project.total_budget": str(project.total_budget),
            "project.funding_goal": str(project.funding_goal),
            "project.start_date": project.start_date,
            "project.end_date": project.end_date,
            "project.lead_name": project.lead_name,
            "project.lead_email": project.lead_email,
            "organization.name": org.name,
            "organization.mission": org.mission,
            "organization.category": ", ".join(org.service_categories),
            "organization.contact_first_name": org.contact_name.split()[0] if org.contact_name else "",
            "lead.name": project.lead_name,
            "lead.email": project.lead_email,
        }

    def _render_template(self, template: OutreachTemplate, org: NonprofitOrganization, project: Project):
        values = self._placeholder_values(org, project)
        full_text = template.subject_template + "\n" + template.body_template
        found = sorted(set(_PLACEHOLDER_RE.findall(full_text)))
        unknown = [p for p in found if p not in values]
        if unknown:
            raise UnknownPlaceholderError(
                "placeholder {{" + unknown[0] + "}} is not in the canonical set"
            )
        subject = template.subject_template
        body = template.body_template
        for ph in found:
            val = values.get(ph)
            if val is None or str(val).strip() == "":
                raise MissingValueError(
                    "missing value for placeholder {{" + ph + "}}"
                )
            subject = subject.replace("{{" + ph + "}}", str(val))
            body = body.replace("{{" + ph + "}}", str(val))
        return subject, body

    def _follow_up_due(self, msg: OutreachMessage) -> bool:
        if msg.status != "sent" or not msg.follow_up_due_at:
            return False
        try:
            return date.fromisoformat(msg.follow_up_due_at) <= self._today()
        except ValueError:
            return False

    def _message_output(self, msg: OutreachMessage) -> dict:
        d = msg.model_dump()
        d["follow_up_due"] = self._follow_up_due(msg)
        return d

    # -- tools --------------------------------------------------------------

    @tool
    def create_project(
        self,
        name: str,
        mission: str,
        description: str,
        category: str,
        start_date: str,
        end_date: str,
        total_budget: float,
        funding_goal: Optional[float] = None,
        legal_entity_type: str = "individual",
        tax_id_type: str = "ssn",
        lead_name: str = "",
        lead_email: str = "",
    ) -> dict:
        """Create a new active Project record.

        Args:
            name: Project name, required, <=120 characters.
            mission: Charitable mission statement, required.
            description: Project description, required.
            category: One of the service-category taxonomy values.
            start_date: Project start date (YYYY-MM-DD), required.
            end_date: Project end date (YYYY-MM-DD), required, on or after start_date.
            total_budget: Total budget in USD, > 0.
            legal_entity_type: Grant legal identity (individual, sole_proprietor, llc, corporation, partnership, informal_group_with_ein).
            tax_id_type: ssn or ein.
            lead_name: Primary contact name, required.
            lead_email: Primary contact email, required.
            funding_goal: Optional amount to raise through the sponsor; defaults to total_budget.

        Returns:
            Dictionary with the created project.
        """
        if not name or not name.strip():
            raise ValidationError("name is required")
        if len(name) > 120:
            raise ValidationError("name must be 120 characters or fewer")
        if not mission or not mission.strip():
            raise ValidationError("mission is required")
        if not description or not description.strip():
            raise ValidationError("description is required")
        if not lead_name or not lead_name.strip():
            raise ValidationError("lead_name is required")
        if not lead_email or not lead_email.strip():
            raise ValidationError("lead_email is required")
        if category not in SERVICE_CATEGORIES:
            raise ValidationError(f"unknown service category: {category}")
        if legal_entity_type not in LEGAL_ENTITY_TYPES:
            raise ValidationError(f"unknown legal entity type: {legal_entity_type}")
        if tax_id_type not in TAX_ID_TYPES:
            raise ValidationError(f"unknown tax id type: {tax_id_type}")
        try:
            start = date.fromisoformat(start_date)
            end = date.fromisoformat(end_date)
        except ValueError:
            raise ValidationError("dates must be YYYY-MM-DD")
        if end < start:
            raise ValidationError("end date must be on or after start date")
        budget = self._to_int_amount(total_budget, "total_budget")
        if budget <= 0:
            raise ValidationError("total_budget must be greater than zero")
        if funding_goal is None:
            goal = budget
        else:
            goal = self._to_int_amount(funding_goal, "funding_goal")
            if goal <= 0:
                raise ValidationError("funding_goal must be greater than zero")
        project = Project(
            id=self._next_id("next_project_seq", "proj"),
            name=name.strip(),
            mission=mission.strip(),
            description=description.strip(),
            category=category,
            start_date=start_date,
            end_date=end_date,
            total_budget=budget,
            funding_goal=goal,
            legal_entity_type=legal_entity_type,
            tax_id_type=tax_id_type,
            lead_name=lead_name,
            lead_email=lead_email,
            status="active",
        )
        self.config.projects[project.id] = project
        self._log("project", project.id, "project_created", project.name)
        return {"project": project.model_dump()}

    @tool
    def discover_candidates(
        self,
        city: str = "Burbank",
        category: Optional[str] = None,
        keyword: Optional[str] = None,
        offers_fiscal_sponsorship_only: bool = False,
    ) -> dict:
        """Search the seeded Burbank nonprofit directory.

        Args:
            city: City filter; default Burbank.
            category: Service-category filter; None means any.
            keyword: Free-text keyword filter on name/mission; None means none.
            offers_fiscal_sponsorship_only: When True, only organizations with fiscal_sponsorship_offered true.

        Returns:
            Dictionary with a results list of organization summaries.
        """
        if category is not None and category not in SERVICE_CATEGORIES:
            raise InvalidCategoryError(f"unknown service category: {category}")
        city_l = (city or "").strip().lower()
        kw_l = (keyword or "").strip().lower()
        results = []
        for org in self.config.organizations.values():
            if city_l:
                city_match = city_l in (org.city or "").lower() or city_l in (org.region or "").lower()
                if not city_match:
                    continue
            if category is not None:
                if not any(c.lower() == category.lower() for c in org.service_categories):
                    continue
            if kw_l:
                haystack = f"{org.name} {org.mission} {org.dba or ''}".lower()
                if kw_l not in haystack:
                    continue
            if offers_fiscal_sponsorship_only and not org.fiscal_sponsorship_offered:
                continue
            results.append(
                {
                    "id": org.id,
                    "name": org.name,
                    "ein": org.ein,
                    "city": org.city,
                    "state": org.state,
                    "ntee_category": org.ntee_category,
                    "service_categories": list(org.service_categories),
                    "fiscal_sponsorship_offered": org.fiscal_sponsorship_offered,
                    "admin_fee_pct": org.admin_fee_pct,
                }
            )
        results.sort(key=lambda r: r["name"])
        return {"results": results}

    @tool
    def get_organization(self, organization_id: str) -> dict:
        """Return the full profile of a seeded nonprofit organization.

        Args:
            organization_id: NonprofitOrganization ID.

        Returns:
            Dictionary with the full organization record.
        """
        org = self.config.organizations.get(organization_id)
        if org is None:
            raise NotFoundError("organization not found")
        return {"organization": org.model_dump()}

    @tool
    def run_eligibility_checks(
        self,
        organization_id: str,
        project_id: Optional[str] = None,
        checks: Optional[List[str]] = None,
    ) -> dict:
        """Run registry eligibility checks against the seeded data.

        Args:
            organization_id: NonprofitOrganization ID to verify.
            project_id: Optional Project ID used only for the mission_alignment check.
            checks: Check types to run; defaults to all seven.

        Returns:
            An EligibilityReport with checks, overall_verdict, and summary.
        """
        org = self.config.organizations.get(organization_id)
        if org is None:
            raise NotFoundError("organization not found")
        if project_id is not None and project_id not in self.config.projects:
            raise NotFoundError("project not found")
        requested = list(DEFAULT_CHECKS) if checks is None else list(checks)
        seen = set()
        ordered = []
        for c in requested:
            if c not in seen:
                seen.add(c)
                ordered.append(c)
        for c in ordered:
            if c not in ALL_CHECK_TYPES:
                raise InvalidCheckError(f"unknown check type: {c}")
        if project_id is None:
            ordered = [c for c in ordered if c != "mission_alignment"]
        project = self.config.projects.get(project_id) if project_id else None

        new_checks = []
        for c in ordered:
            result = self._run_single_check(c, org, project)
            check = EligibilityCheck(
                id=self._next_id("next_check_seq", "chk"),
                organization_id=org.id,
                project_id=project.id if project else None,
                check_type=result["check_type"],
                status=result["status"],
                source=result["source"],
                evidence=RegistryEvidence(**result["evidence"]),
                ran_at=self._now(),
                notes=result.get("notes"),
            )
            self.config.eligibility_checks[check.id] = check
            new_checks.append(check)

        if any(c.status == "fail" for c in new_checks):
            verdict = "ineligible"
        elif any(c.status == "warn" for c in new_checks):
            verdict = "conditional"
        else:
            verdict = "eligible"
        summary = self._build_summary(org, new_checks)
        self._log("organization", org.id, "eligibility_report_completed", verdict)
        return {
            "organization_id": org.id,
            "overall_verdict": verdict,
            "summary": summary,
            "checks": [c.model_dump() for c in new_checks],
            "generated_at": self._now(),
        }

    @tool
    def assess_mission_alignment(self, organization_id: str, project_id: str) -> dict:
        """Score mission alignment between a project and an organization.

        Args:
            organization_id: NonprofitOrganization ID.
            project_id: Project ID.

        Returns:
            Dictionary with score (strong/partial/weak) and rationale.
        """
        org = self.config.organizations.get(organization_id)
        if org is None:
            raise NotFoundError("organization not found")
        project = self.config.projects.get(project_id)
        if project is None:
            raise NotFoundError("project not found")
        score, rationale, _overlap = self._score_alignment(project, org)
        status = "pass" if score in ("strong", "partial") else "warn"
        check = EligibilityCheck(
            id=self._next_id("next_check_seq", "chk"),
            organization_id=org.id,
            project_id=project.id,
            check_type="mission_alignment",
            status=status,
            source="Project category × org categories",
            evidence=RegistryEvidence(
                project_category=project.category,
                org_categories=list(org.service_categories),
                score=score,
            ),
            ran_at=self._now(),
            notes=None,
        )
        self.config.eligibility_checks[check.id] = check
        return {"score": score, "rationale": rationale}

    @tool
    def render_outreach(self, template_id: str, organization_id: str, project_id: str) -> dict:
        """Render an outreach email template into a draft message.

        Args:
            template_id: OutreachTemplate ID.
            organization_id: NonprofitOrganization ID to address.
            project_id: Project ID being pitched.

        Returns:
            Dictionary with the draft message.
        """
        template = self.config.outreach_templates.get(template_id)
        if template is None:
            raise NotFoundError("template not found")
        org = self.config.organizations.get(organization_id)
        if org is None:
            raise NotFoundError("organization not found")
        project = self.config.projects.get(project_id)
        if project is None:
            raise NotFoundError("project not found")
        subject, body = self._render_template(template, org, project)
        msg = OutreachMessage(
            id=self._next_id("next_message_seq", "msg"),
            organization_id=org.id,
            project_id=project.id,
            template_id=template.id,
            subject=subject,
            body=body,
            status="draft",
            sent_at=None,
            follow_up_due_at=None,
            response_summary="",
            last_activity_at=self._now(),
        )
        self.config.outreach_messages[msg.id] = msg
        self._log("outreach_message", msg.id, "outreach_drafted", template.name)
        return {"message": self._message_output(msg)}

    @tool
    def send_outreach(self, message_id: str, send_at: Optional[str] = None) -> dict:
        """Send a draft outreach message.

        Args:
            message_id: OutreachMessage ID.
            send_at: Optional datetime to use as sent_at; defaults to now.

        Returns:
            Dictionary with the sent message.
        """
        msg = self.config.outreach_messages.get(message_id)
        if msg is None:
            raise NotFoundError("message not found")
        if msg.status != "draft":
            raise InvalidStateError("only draft messages can be sent")
        sent_at = send_at if send_at is not None else self._now()
        msg.status = "sent"
        msg.sent_at = sent_at
        msg.follow_up_due_at = self._add_days(sent_at[:10], 7)
        msg.last_activity_at = self._now()
        self._log("outreach_message", msg.id, "outreach_sent", sent_at)
        return {"message": self._message_output(msg)}

    @tool
    def log_outreach_response(
        self,
        message_id: str,
        response_type: str,
        response_summary: str = "",
    ) -> dict:
        """Record a response to a sent outreach message.

        Args:
            message_id: OutreachMessage ID.
            response_type: replied, meeting_scheduled, declined, or no_response.
            response_summary: Notes from the reply.

        Returns:
            Dictionary with the updated message.
        """
        msg = self.config.outreach_messages.get(message_id)
        if msg is None:
            raise NotFoundError("message not found")
        if msg.status != "sent":
            raise InvalidStateError("only sent messages can receive a response")
        if response_type not in ("replied", "meeting_scheduled", "declined", "no_response"):
            raise InvalidArgumentError(f"unknown response type: {response_type}")
        msg.status = response_type
        msg.response_summary = response_summary
        msg.follow_up_due_at = None
        msg.last_activity_at = self._now()
        self._log("outreach_message", msg.id, "outreach_response", response_type)
        return {"message": self._message_output(msg)}

    @tool
    def schedule_follow_up(self, message_id: str, due_at: str) -> dict:
        """Set a follow-up due date on a message.

        Args:
            message_id: OutreachMessage ID.
            due_at: Follow-up due date (YYYY-MM-DD), must be in the future.

        Returns:
            Dictionary with the updated message.
        """
        msg = self.config.outreach_messages.get(message_id)
        if msg is None:
            raise NotFoundError("message not found")
        try:
            due = date.fromisoformat(due_at)
        except ValueError:
            raise PastDateError("follow-up date must be in the future")
        if due <= self._today():
            raise PastDateError("follow-up date must be in the future")
        msg.follow_up_due_at = due.isoformat()
        msg.last_activity_at = self._now()
        self._log("outreach_message", msg.id, "follow_up_scheduled", due.isoformat())
        return {"message": self._message_output(msg)}

    @tool
    def create_mou(
        self,
        organization_id: str,
        project_id: str,
        model: str,
        project_description: str,
        effective_date: str,
        end_date: str,
        admin_fee_pct: float,
        sponsor_duties: str,
        project_duties: str,
        termination_provisions: str,
        asset_ownership: str,
        lobbying_restriction: str,
        insurance_requirement: str,
    ) -> dict:
        """Create a draft fiscal sponsorship agreement (MOU).

        Args:
            organization_id: Sponsor NonprofitOrganization ID.
            project_id: Project ID.
            model: Model A or Model C.
            project_description: Schedule A-style project scope.
            effective_date: Term commencement (YYYY-MM-DD).
            end_date: Term end (YYYY-MM-DD), later than effective_date.
            admin_fee_pct: Administrative fee percentage; must be 5-15.
            sponsor_duties: Sponsor obligations text.
            project_duties: Project obligations text.
            termination_provisions: Termination grounds, notice, asset disposition.
            asset_ownership: Work product / asset ownership and spin-off disposition.
            lobbying_restriction: No electioneering / substantial lobbying clause.
            insurance_requirement: Insurance coverage requirement.

        Returns:
            Dictionary with the created draft MOU.
        """
        org = self.config.organizations.get(organization_id)
        if org is None:
            raise NotFoundError("organization not found")
        project = self.config.projects.get(project_id)
        if project is None:
            raise NotFoundError("project not found")
        failing = self._latest_report_failing_checks(organization_id)
        if failing:
            raise IneligibleOrganizationError(
                "organization failed required checks: " + ", ".join(failing),
                failing_checks=failing,
            )
        for mou in self.config.mous.values():
            if (
                mou.organization_id == organization_id
                and mou.project_id == project_id
                and mou.status in ("active", "signed")
            ):
                raise DuplicateMouError(
                    "an active or signed MOU already exists for this organization and project"
                )
        if isinstance(admin_fee_pct, bool) or not isinstance(admin_fee_pct, (int, float)):
            raise FeeRangeError("admin_fee_pct must be a whole percentage between 5 and 15")
        if isinstance(admin_fee_pct, float) and not admin_fee_pct.is_integer():
            raise FeeRangeError("admin_fee_pct must be a whole percentage between 5 and 15")
        fee = int(admin_fee_pct)
        if not (5 <= fee <= 15):
            raise FeeRangeError("admin_fee_pct must be between 5 and 15")
        if model not in ("Model A", "Model C"):
            raise ValidationError("model must be Model A or Model C")
        try:
            eff = date.fromisoformat(effective_date)
            end = date.fromisoformat(end_date)
        except ValueError:
            raise ValidationError("dates must be YYYY-MM-DD")
        if end <= eff:
            raise ValidationError("end date must be after effective date")
        mou = MOU(
            id=self._next_id("next_mou_seq", "mou"),
            organization_id=org.id,
            project_id=project.id,
            status="draft",
            model=model,
            project_description=project_description,
            effective_date=effective_date,
            end_date=end_date,
            admin_fee_pct=fee,
            sponsor_duties=sponsor_duties,
            project_duties=project_duties,
            termination_provisions=termination_provisions,
            asset_ownership=asset_ownership,
            lobbying_restriction=lobbying_restriction,
            insurance_requirement=insurance_requirement,
            renewal_required=True,
            created_at=self._now(),
        )
        self.config.mous[mou.id] = mou
        self._log("mou", mou.id, "mou_created", f"{org.name} x {project.name}")
        return {"mou": mou.model_dump()}

    @tool
    def send_mou_for_signature(self, mou_id: str) -> dict:
        """Send a draft MOU for signature.

        Args:
            mou_id: MOU ID.

        Returns:
            Dictionary with the MOU now in sent_for_signature status.
        """
        mou = self.config.mous.get(mou_id)
        if mou is None:
            raise NotFoundError("MOU not found")
        if mou.status != "draft":
            raise InvalidStateError("only draft MOUs can be sent for signature")
        mou.status = "sent_for_signature"
        self._log("mou", mou.id, "mou_sent_for_signature")
        return {"mou": mou.model_dump()}

    @tool
    def cancel_mou(self, mou_id: str) -> dict:
        """Cancel a draft or sent-for-signature MOU.

        Args:
            mou_id: MOU ID.

        Returns:
            Dictionary with the cancelled MOU.
        """
        mou = self.config.mous.get(mou_id)
        if mou is None:
            raise NotFoundError("MOU not found")
        if mou.status not in ("draft", "sent_for_signature"):
            raise InvalidStateError("only draft or sent_for_signature MOUs can be cancelled")
        mou.status = "cancelled"
        self._log("mou", mou.id, "mou_cancelled")
        return {"mou": mou.model_dump()}

    @tool
    def sign_mou(self, mou_id: str, party: str) -> dict:
        """Record one party's signature on a sent-for-signature MOU.

        Args:
            mou_id: MOU ID.
            party: sponsor or project.

        Returns:
            Dictionary with the updated MOU.
        """
        mou = self.config.mous.get(mou_id)
        if mou is None:
            raise NotFoundError("MOU not found")
        if mou.status != "sent_for_signature":
            raise InvalidStateError("MOU must be sent_for_signature to sign")
        if party not in ("sponsor", "project"):
            raise InvalidArgumentError("party must be sponsor or project")
        if party == "sponsor":
            if mou.sponsor_signatory is not None:
                raise DuplicateSignatureError("sponsor has already signed this MOU")
            org = self.config.organizations.get(mou.organization_id)
            mou.sponsor_signatory = org.contact_name if org else "Sponsor Representative"
            mou.sponsor_signed_at = self._now()
        else:
            if mou.project_signatory is not None:
                raise DuplicateSignatureError("project has already signed this MOU")
            project = self.config.projects.get(mou.project_id)
            mou.project_signatory = project.lead_name if project else "Project Lead"
            mou.project_signed_at = self._now()
        if mou.sponsor_signatory is not None and mou.project_signatory is not None:
            mou.status = "signed"
            mou.signed_at = self._now()
            self._log("mou", mou.id, "mou_signed")
        else:
            self._log("mou", mou.id, f"mou_signed_by_{party}")
        return {"mou": mou.model_dump()}

    @tool
    def activate_mou(self, mou_id: str) -> dict:
        """Activate a signed MOU whose effective date has arrived.

        Args:
            mou_id: MOU ID.

        Returns:
            Dictionary with the active MOU.
        """
        mou = self.config.mous.get(mou_id)
        if mou is None:
            raise NotFoundError("MOU not found")
        if mou.status != "signed":
            raise InvalidStateError("MOU must be signed to activate")
        try:
            eff = date.fromisoformat(mou.effective_date)
        except ValueError:
            raise FutureEffectiveDateError("MOU cannot activate before effective_date")
        if eff > self._today():
            raise FutureEffectiveDateError("MOU cannot activate before effective_date")
        mou.status = "active"
        self._log("mou", mou.id, "mou_activated")
        return {"mou": mou.model_dump()}

    @tool
    def terminate_mou(self, mou_id: str, termination_reason: str, effective_date: str) -> dict:
        """Terminate a signed or active MOU.

        Args:
            mou_id: MOU ID.
            termination_reason: Reason for termination, required.
            effective_date: Date termination takes effect (YYYY-MM-DD).

        Returns:
            Dictionary with the terminated MOU.
        """
        mou = self.config.mous.get(mou_id)
        if mou is None:
            raise NotFoundError("MOU not found")
        if mou.status in ("draft", "sent_for_signature"):
            raise InvalidStateError("draft or sent_for_signature MOUs must be cancelled, not terminated")
        if mou.status not in ("signed", "active"):
            raise InvalidStateError("only signed or active MOUs can be terminated")
        if not termination_reason or not termination_reason.strip():
            raise MissingReasonError("termination reason is required")
        mou.status = "terminated"
        mou.termination_reason = termination_reason.strip()
        mou.terminated_at = effective_date
        self._log("mou", mou.id, "mou_terminated", termination_reason.strip())
        return {"mou": mou.model_dump()}

    @tool
    def list_mous(
        self,
        status: Optional[str] = None,
        organization_id: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> dict:
        """List MOUs with optional filters.

        Args:
            status: Filter by MOU status; None means all.
            organization_id: Filter by sponsor organization; None means all.
            project_id: Filter by project; None means all.

        Returns:
            Dictionary with a mous list.
        """
        today = self._today()
        rows = []
        for mou_id in sorted(self.config.mous.keys()):
            mou = self.config.mous[mou_id]
            if mou.status == "active":
                try:
                    end = date.fromisoformat(mou.end_date)
                except ValueError:
                    end = today
                if end < today:
                    mou.status = "expired"
            if status and mou.status != status:
                continue
            if organization_id and mou.organization_id != organization_id:
                continue
            if project_id and mou.project_id != project_id:
                continue
            org = self.config.organizations.get(mou.organization_id)
            proj = self.config.projects.get(mou.project_id)
            try:
                end = date.fromisoformat(mou.end_date)
            except ValueError:
                end = today
            rows.append(
                {
                    "id": mou.id,
                    "organization_name": org.name if org else mou.organization_id,
                    "project_name": proj.name if proj else mou.project_id,
                    "model": mou.model,
                    "status": mou.status,
                    "effective_date": mou.effective_date,
                    "end_date": mou.end_date,
                    "admin_fee_pct": mou.admin_fee_pct,
                    "sponsor_signatory": mou.sponsor_signatory,
                    "project_signatory": mou.project_signatory,
                    "signed_at": mou.signed_at,
                    "days_remaining": (end - today).days,
                }
            )
        return {"mous": rows}


TOOL_CLASS = BurbankFiscalSponsorScout
