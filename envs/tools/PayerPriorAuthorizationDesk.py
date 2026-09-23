"""Payer prior-authorization and utilization-management operations desk.

The payer side of the HL7 Da Vinci PAS ``Claim/$submit`` / ``Claim/$inquire``
contract: bundle validation, coverage and network verification, medical-policy
criteria application, nurse and medical-director review, peer-to-peer,
certification issuance, statutory decision notices, two-level internal appeals,
external review, the PAS subscription/notification path for pended results, and
a derived dated-obligation inventory.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------
# Constants and reference data
# --------------------------------------------------------------------------

PAS_TOPIC = "http://hl7.org/fhir/us/davinci-pas/SubscriptionTopic/prior-authorization-response"
PAS_BUNDLE_PROFILE = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/profile-pas-response-bundle"
CLAIMRESPONSE_PROFILE = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/profile-claimresponse"
REVIEW_ACTION_SYSTEM = "https://codesystem.x12.org/005010/306"
ADJUDICATION_SYSTEM = "http://terminology.hl7.org/CodeSystem/adjudication"
PROVIDER_TYPE_SYSTEM = "https://codesystem.x12.org/005010/98"
X12_1365_SYSTEM = "https://codesystem.x12.org/005010/1365"
TRACE_NUMBER_SYSTEM = "http://example.org/PATIENT_EVENT_TRACE_NUMBER"
SUBMITTER_TRANSACTION_SYSTEM = "http://example.org/SUBMITTER_TRANSACTION_IDENTIFIER"

REVIEW_ACTION_URL = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewAction"
REVIEW_ACTION_CODE_URL = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-reviewActionCode"
ADMIN_REFERENCE_URL = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-administrationReferenceNumber"
ITEM_REQUESTED_SERVICE_DATE_URL = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-itemRequestedServiceDate"
ITEM_PREAUTH_ISSUE_DATE_URL = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-itemPreAuthIssueDate"
ITEM_PREAUTH_PERIOD_URL = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-itemPreAuthPeriod"
ITEM_AUTHORIZED_DETAIL_URL = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-itemAuthorizedDetail"
ITEM_AUTHORIZED_PROVIDER_URL = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-itemAuthorizedProvider"
AUTHORIZED_PROVIDER_TYPE_URL = "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/extension-authorizedProviderType"

CERTIFIED_ACTIONS = ("A1", "A2", "A6")
FINAL_STATUSES = ("certified", "certified_partial", "not_certified", "cancelled", "withdrawn", "superseded")
TERMINAL_ACTIONS = ("cancelled", "withdrawn", "superseded")
ADVERSE_NOTICE_TYPES = ("partial_denial", "adverse_determination", "concurrent_reduction")
MEDICAL_JUDGMENT_REASONS = ("not_medically_necessary_per_policy", "criteria_elements_not_met")
GROUP_HEALTH_PLAN_TYPES = (
    "erisa_group_health",
    "self_funded_erisa",
    "fully_insured_group_commercial",
    "federal_employees",
)
AUTHORIZED_DETAIL_URL = ITEM_AUTHORIZED_DETAIL_URL

DECISION_STATUSES = FINAL_STATUSES
OPEN_STATUSES = ("received", "validated", "pended", "under_review")


def _rows(spec: str) -> List[Dict[str, str]]:
    """Build a list of ``{"code", "display"}`` rows from a ``|``-separated spec."""
    out: List[Dict[str, str]] = []
    for part in spec.split("|"):
        part = part.strip()
        if not part:
            continue
        if ":" in part:
            code, display = part.split(":", 1)
            out.append({"code": code.strip(), "display": display.strip()})
        else:
            out.append({"code": part})
    return out


PLAN_TYPE_ROWS = _rows(
    "erisa_group_health:ERISA group health plan|medicare_advantage:Medicare Advantage|"
    "medicaid_mco:Medicaid managed care organization|qhp_ffe:Qualified health plan on the FFE|"
    "medicare_part_d:Medicare Part D drug plan|federal_employees:Federal Employees Health Benefits|"
    "tricare:TRICARE|state_high_risk_pool:State high-risk pool|"
    "individual_market_off_exchange:Individual market off-exchange|self_funded_erisa:Self-funded ERISA plan|"
    "fully_insured_group_commercial:Fully insured group commercial|dual_snp:Dual eligible special needs plan|"
    "chip:Children's Health Insurance Program|dental_standalone:Standalone dental|vision_standalone:Standalone vision|"
    "expat_plan:Expatriate plan|stop_loss_reinsured:Stop-loss reinsured plan|workers_comp_group:Workers compensation group|"
    "short_term_limited_duration:Short-term limited-duration plan|long_term_care:Long-term care"
)

URGENCY_ROWS = _rows(
    "standard:Standard review|expedited:Expedited review - delay could seriously jeopardize life or health|"
    "emergency_dental:Emergency dental|emergent_maternity:Emergent maternity|acute_inpatient_extension:Acute inpatient extension|"
    "terminal_illness:Terminal illness|disability_accommodation:Disability accommodation|court_ordered_treatment:Court-ordered treatment|"
    "child_welfare_mandated:Child welfare mandated|experimental_trial_time_sensitive:Time-sensitive trial|"
    "hospice_election:Hospice election|active_dialysis_schedule:Active dialysis schedule|"
    "oncology_cycle_deadline:Oncology cycle deadline|transplant_window:Transplant window|"
    "military_deployment_related:Military deployment related|school_start_deadline:School start deadline|"
    "medication_run_out:Medication run out|post_surgical_complication:Post-surgical complication"
)

REVIEW_ACTION_ROWS = _rows(
    "A1:Certified in total|A2:Certified as modified|A3:Not certified|A4:Pending|A5:Cancelled by payer|"
    "A6:Modified|A7:Not certified - no prior authorization required|A8:Not certified - service not covered|"
    "A9:Not certified - other|B1:Informational second-level value set member|B2:Certified - partial|"
    "B3:Not certified - medical necessity|B4:Not certified - administrative|C1:Certified - conditional|"
    "C2:Certified - second opinion required|C3:Not certified - second opinion|D1:Pended - information required|"
    "D2:Pended - clinical review|D3:Pended - payer internal|E1:Modified - quantity|E2:Modified - place of service|"
    "F1:Modified - provider"
)
REVIEW_ACTION_DISPLAY = {r["code"]: r.get("display", r["code"]) for r in REVIEW_ACTION_ROWS}

ADJUDICATION_CATEGORY_ROWS = _rows(
    "submitted|copay|eligible|deductible|benefit|paid|coinsurance|noncovered|tax|priorperiod|adjustment|"
    "denied|network|allowed|out_of_network|authorized|processed|withheld|other"
)

REQUEST_CATEGORY_ROWS = [
    {"code": "pre_service", "x12_278_review_type": "HS", "display": "Health services review"},
    {"code": "admission", "x12_278_review_type": "AR", "display": "Admission review"},
    {"code": "concurrent", "x12_278_review_type": "HS", "display": "Concurrent review"},
    {"code": "retrospective", "x12_278_review_type": "HS", "display": "Retrospective review"},
    {"code": "referral", "x12_278_review_type": "SC", "display": "Specialty care referral"},
]
REQUEST_CATEGORY_ROWS += [{"code": c, "x12_278_review_type": "HS"} for c in (
    "pharmacy_non_drug", "dme", "home_health", "skilled_nursing", "inpatient_rehab", "long_term_acute",
    "outpatient_surgery", "advanced_imaging", "behavioral_health_aba", "transplant_evaluation",
    "genetic_testing", "bariatric_surgery", "sleep_study", "pain_management", "infusion_therapy",
)]

DENIAL_REASON_ROWS = _rows(
    "not_medically_necessary_per_policy|criteria_elements_not_met|service_not_a_covered_benefit|"
    "exclusion_experimental_investigational|site_of_care_change_required|quantity_limit_exceeded|"
    "step_therapy_not_completed|information_insufficient_after_request|provider_out_of_network_non_emergent|"
    "provider_not_credentialed_for_service|benefit_exhausted|duplicate_request|not_prior_authorizable_service|"
    "missing_referral|noncompliant_with_plan_medical_policy_version|age_gender_limitation|"
    "requested_not_in_benefit_package_year|requestor_not_ordering_or_rendering_provider|"
    "authorization_not_required|timely_filing_window_missed"
)
DENIAL_REASON_CODES = [r["code"] for r in DENIAL_REASON_ROWS]

PLACE_OF_SERVICE_ROWS = _rows(
    "01:Pharmacy|02:Telehealth other than in patient home|04:Homeless shelter|09:Prison|"
    "10:Telehealth in patient home|11:Office|12:Home|13:Assisted living facility|14:Group home|"
    "20:Urgent care facility|21:Inpatient hospital|22:Outpatient hospital|23:Emergency room|"
    "24:Ambulatory surgical center|31:Skilled nursing facility|32:Nursing facility|34:Hospice|"
    "41:Ambulance land|51:Inpatient psychiatric facility|62:Inpatient rehabilitation facility|"
    "81:Independent laboratory|99:Other"
)

DIAGNOSIS_ROWS = _rows(
    "M54.16:Radiculopathy lumbar region|M17.11:Unilateral primary osteoarthritis right knee|"
    "G47.33:Obstructive sleep apnea|I50.32:Chronic diastolic heart failure|K21.9:GERD without esophagitis|"
    "E11.9:Type 2 diabetes without complications|F32.1:Major depressive disorder single episode moderate|"
    "F84.0:Autistic disorder|N18.4:CKD stage 4|J44.1:COPD with acute exacerbation|"
    "S83.511A:Sprain of ACL right knee initial encounter|C50.911:Malignant neoplasm of right female breast|"
    "M79.671:Pain in right foot|G43.909:Migraine unspecified not intractable|R07.9:Chest pain unspecified|"
    "Z96.641:Presence of right artificial knee joint|I25.10:ASHD of native coronary artery|"
    "K57.30:Diverticulosis of large intestine|M48.06:Spinal stenosis lumbar region|"
    "E66.01:Morbid obesity due to excess calories"
)

SERVICE_CODE_ROWS = _rows(
    "J1745:Infliximab 10 mg|J2350:Ocrelizumab 10 mg|J0881:Darbepoetin alfa 1 mcg|J9299:Nivolumab 1 mg|"
    "E0470:Respiratory assist device bi-level|E0601:CPAP device|K0823:Power wheelchair group 2 standard|"
    "L1832:Knee orthosis adjustable joint|A4253:Blood glucose test strips|A4232:Insulin syringe|"
    "J3490:Unclassified drugs|99213:Established patient office visit|70553:MRI brain with and without contrast|"
    "72148:MRI lumbar spine without contrast|72158:MRI lumbar spine with and without contrast|"
    "73721:MRI lower extremity joint|97110:Therapeutic exercises|45378:Colonoscopy diagnostic|"
    "29881:Knee arthroscopy with meniscectomy|43239:Upper GI endoscopy with biopsy|"
    "not-applicable:No product or service code"
)
SHIPPED_SERVICE_CODES = {r["code"] for r in SERVICE_CODE_ROWS}
SERVICE_CODE_DISPLAY = {r["code"]: r.get("display", r["code"]) for r in SERVICE_CODE_ROWS}

PROVIDER_TYPE_ROWS = _rows(
    "PR:Payer|X3:Organization|P3:Physician primary care|1P:Pharmacist|2P:Pharmacy|3P:Physician specialist|"
    "FA:Facility|FP:Facility physician|GR:Group|NE:Nurse|NM:Nurse midwife|PE:Physical therapist|PT:Physical therapist|"
    "QA:QA organization|QN:Nurse practitioner|QR:Qualified rehabilitation|QT:Therapist|S1:Supplier|"
    "S2:Supplier|S3:Supplier"
)

APPEAL_LEVEL_ROWS = [
    {"code": "level_1_internal", "display": "First level internal appeal"},
    {"code": "level_2_internal", "display": "Second level internal appeal"},
    {"code": "external_review_state", "display": "External review - state process"},
    {"code": "external_review_federal", "display": "External review - federal process"},
]

APPEAL_RESOLUTION_ROWS = _rows(
    "overturn|uphold|partial_overturn|withdrawn|pending|deemed_approved_on_expiration"
)

NOTICE_CONTENT_ELEMENT_ROWS = _rows(
    "specific_reason|plan_provision_reference|additional_material_description|review_procedures_and_time_limits|"
    "civil_action_statement|criterion_reliance_statement|scientific_clinical_judgment_explanation|"
    "expedited_review_description|external_review_statement|documents_available_statement|"
    "contact_and_office_information|peer_to_peer_offer|state_department_of_insurance_contact|"
    "culturally_linguistically_appropriate_notice|voluntary_adr_statement"
)

DELIVERY_STATUS_ROWS = _rows(
    "queued|sending|delivered|failed|retrying|suppressed|undeliverable|returned_mail|expired_unclaimed|portal_viewed"
)

DECISION_CLOCK_ROWS = [
    {"plan_type": "erisa_group_health", "request_class": "expedited", "timeframe": "72 hours",
     "basis": "29 CFR 2560.503-1(f)(2)(i)"},
    {"plan_type": "erisa_group_health", "request_class": "urgent_insufficient_information",
     "timeframe": "notify within 24 hours; >=48 hours to reply; decide within 48 hours of receipt",
     "basis": "29 CFR 2560.503-1(f)(2)(i)"},
    {"plan_type": "erisa_group_health", "request_class": "pre_service_standard",
     "timeframe": "15 days + one 15-day extension", "basis": "29 CFR 2560.503-1(f)(2)(iii)(A)"},
    {"plan_type": "erisa_group_health", "request_class": "post_service",
     "timeframe": "30 days + one 15-day extension", "basis": "29 CFR 2560.503-1(f)(2)(iii)(B)"},
    {"plan_type": "erisa_group_health", "request_class": "concurrent_care_reduction",
     "timeframe": "notice early enough to appeal before the reduction",
     "basis": "29 CFR 2560.503-1(f)(2)(ii)(A)"},
    {"plan_type": "erisa_group_health", "request_class": "urgent_extension_of_course_of_treatment",
     "timeframe": "24 hours", "basis": "29 CFR 2560.503-1(f)(2)(ii)(B)"},
    {"plan_type": "erisa_group_health", "request_class": "improperly_filed_pre_service",
     "timeframe": "5 days (24 hours if urgent)", "basis": "29 CFR 2560.503-1(c)(1)(i)"},
    {"plan_type": "medicare_advantage", "request_class": "standard",
     "timeframe": "7 calendar days (extendable up to 14)", "basis": "42 CFR 422.568"},
    {"plan_type": "medicare_advantage", "request_class": "expedited", "timeframe": "72 hours",
     "basis": "42 CFR 422.572"},
    {"plan_type": "medicaid_mco", "request_class": "standard",
     "timeframe": "14 calendar days (7 under CMS-0057-F)", "basis": "42 CFR 438.210(d); CMS-0057-F"},
    {"plan_type": "medicaid_mco", "request_class": "expedited", "timeframe": "72 hours",
     "basis": "42 CFR 438.210(d)(2)"},
    {"plan_type": "qhp_ffe", "request_class": "standard", "timeframe": "7 calendar days", "basis": "CMS-0057-F"},
    {"plan_type": "qhp_ffe", "request_class": "expedited", "timeframe": "72 hours", "basis": "CMS-0057-F"},
    {"plan_type": "any_impacted_payer", "request_class": "denial",
     "timeframe": "a specific reason for the denial is required", "basis": "CMS-0057-F"},
]

APPEAL_CLOCK_ROWS = [
    {"request_class": "filing_window_group_health", "timeframe": "180 days",
     "basis": "29 CFR 2560.503-1(h)(3)(i)"},
    {"request_class": "filing_window_other", "timeframe": "60 days", "basis": "29 CFR 2560.503-1(h)(2)(i)"},
    {"request_class": "urgent_care", "timeframe": "72 hours", "basis": "29 CFR 2560.503-1(i)(2)(i)"},
    {"request_class": "pre_service_one_appeal", "timeframe": "30 days", "basis": "29 CFR 2560.503-1(i)(2)(ii)"},
    {"request_class": "pre_service_two_appeals", "timeframe": "15 days", "basis": "29 CFR 2560.503-1(i)(2)(ii)"},
    {"request_class": "post_service_one_appeal", "timeframe": "60 days", "basis": "29 CFR 2560.503-1(i)(2)(iii)(A)"},
    {"request_class": "post_service_two_appeals", "timeframe": "30 days", "basis": "29 CFR 2560.503-1(i)(2)(iii)(A)"},
    {"request_class": "external_review_request_window", "timeframe": "at least 4 months (120 days)",
     "basis": "45 CFR 147.136(d)"},
    {"request_class": "external_review_standard_decision", "timeframe": "45 days", "basis": "45 CFR 147.136(d)"},
    {"request_class": "external_review_expedited_decision", "timeframe": "72 hours", "basis": "45 CFR 147.136(d)"},
    {"request_class": "deemed_exhaustion", "timeframe": "on failure to follow the procedures",
     "basis": "29 CFR 2560.503-1(l)(1)"},
]

REFERENCE_TABLES: Dict[str, List[Dict[str, str]]] = {
    "plan_type": PLAN_TYPE_ROWS,
    "urgency": URGENCY_ROWS,
    "review_action_code": REVIEW_ACTION_ROWS,
    "adjudication_category": ADJUDICATION_CATEGORY_ROWS,
    "request_category": REQUEST_CATEGORY_ROWS,
    "denial_reason_code": DENIAL_REASON_ROWS,
    "place_of_service": PLACE_OF_SERVICE_ROWS,
    "diagnosis_code": DIAGNOSIS_ROWS,
    "service_code": SERVICE_CODE_ROWS,
    "provider_type_code": PROVIDER_TYPE_ROWS,
    "appeal_level": APPEAL_LEVEL_ROWS,
    "appeal_resolution": APPEAL_RESOLUTION_ROWS,
    "notice_content_element": NOTICE_CONTENT_ELEMENT_ROWS,
    "delivery_status": DELIVERY_STATUS_ROWS,
    "decision_clock": DECISION_CLOCK_ROWS,
    "appeal_clock": APPEAL_CLOCK_ROWS,
}
TABLE_NAMES = sorted(REFERENCE_TABLES)

URGENCY_CODES = [r["code"] for r in URGENCY_ROWS]
REQUEST_CATEGORY_CODES = [r["code"] for r in REQUEST_CATEGORY_ROWS]
PLACE_OF_SERVICE_CODES = [r["code"] for r in PLACE_OF_SERVICE_ROWS]

REQUIRED_NOTICE_ELEMENTS = (
    "specific_reason",
    "plan_provision_reference",
    "additional_material_description",
    "review_procedures_and_time_limits",
    "criterion_reliance_statement",
    "scientific_clinical_judgment_explanation",
    "expedited_review_description",
    "external_review_statement",
    "civil_action_statement",
)

# --------------------------------------------------------------------------
# Date / time helpers
# --------------------------------------------------------------------------


def _parse_dt(value: str) -> datetime:
    """Parse an ISO-8601 timestamp into a timezone-aware UTC datetime."""
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_dt(moment: datetime) -> str:
    """Render a datetime as a UTC ISO-8601 timestamp."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _add_days(value: str, days: float) -> str:
    """Add calendar days to an ISO-8601 timestamp."""
    return _fmt_dt(_parse_dt(value) + timedelta(days=days))


def _add_hours(value: str, hours: float) -> str:
    """Add hours to an ISO-8601 timestamp."""
    return _fmt_dt(_parse_dt(value) + timedelta(hours=hours))


def _safe_date(value: str) -> str:
    """Return the ``YYYY-MM-DD`` prefix of a timestamp or date string."""
    return str(value)[:10]


def _add_days_date(value: str, days: float) -> str:
    """Add calendar days to a ``YYYY-MM-DD`` date string."""
    return (date.fromisoformat(_safe_date(value)) + timedelta(days=days)).isoformat()


def _parse_date(value: str) -> date:
    """Parse a ``YYYY-MM-DD`` date string."""
    return date.fromisoformat(_safe_date(value))


def _safe_float(value, fallback: float = 0.0) -> float:
    """Convert a value to float, falling back when it is not numeric."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(fallback)


def _safe_int_list(value, fallback: List[int]) -> List[int]:
    """Convert a value to a list of integers, falling back when it is malformed."""
    if not isinstance(value, list) or not value:
        return list(fallback)
    out: List[int] = []
    for item in value:
        try:
            out.append(int(item))
        except (TypeError, ValueError):
            return list(fallback)
    return out


def _try_parse_dt(value: str) -> Optional[datetime]:
    """Return a datetime when parseable, else ``None``."""
    try:
        return _parse_dt(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------


class PersonName(BaseModel):
    """A human or organization name."""

    family: str = Field(default="", description="Family name or organization name")
    given: List[str] = Field(default_factory=list, description="Given names")


class PlanProduct(BaseModel):
    """One plan product sold by the payer; its plan_type selects the clock set."""

    plan_id: str = Field(default="", description="Plan product identifier")
    product_name: str = Field(default="", description="Marketing name of the plan product")
    plan_type: str = Field(default="", description="Plan type that fixes the decision clock set")
    state: str = Field(default="MD", description="Two-letter state of the product")
    external_review_process: str = Field(default="state", description="state or federal external review process")
    requires_pa_service_codes: List[str] = Field(
        default_factory=list,
        description="Service codes that require prior authorization under this product",
    )


class Reviewer(BaseModel):
    """A reviewer who may be assigned a case, an appeal or a consultation."""

    reviewer_id: str = Field(default="", description="Reviewer identifier")
    credentials: str = Field(default="RN", description="RN, MD, DO or PharmD")
    specialty: str = Field(default="", description="Clinical specialty")
    npi: str = Field(default="", description="Reviewer NPI when a physician")


class ExtensionPolicy(BaseModel):
    """The plan's rule for the single permitted decision-period extension."""

    max_extensions: int = Field(default=1, ge=0, description="Extensions permitted per request")
    notice_required_before_expiry: bool = Field(
        default=True, description="Whether the extension notice must precede expiry of the initial period"
    )


class PlanProfile(BaseModel):
    """The desk's own identity and the configuration that decides which clock applies."""

    payer_id: str = Field(default="MDCAP", description="Payer identifier used for endpoint discovery")
    payer_name: str = Field(default="Maryland Capital Insurance Company", description="Organization on the member's card")
    naic_company_code: str = Field(default="47012", description="State insurance-department company code")
    pas_base_url: str = Field(default="https://api.mdcap.example/fhir/R4", description="Base URL serving Claim/$submit and Claim/$inquire")
    isa06_sender_identifier: str = Field(default="9012345678", description="X12 interchange sender id used for subscription filtering")
    plan_products: List[PlanProduct] = Field(default_factory=list, description="Plan products the desk administers")
    medical_policy_set_version: str = Field(default="2026.1", description="Version of the shipped criteria set")
    medical_director_roster: List[Reviewer] = Field(default_factory=list, description="Physician reviewers (MD or DO)")
    clinical_reviewer_roster: List[Reviewer] = Field(default_factory=list, description="Nurse and other clinical reviewers")
    extension_policy: ExtensionPolicy = Field(default_factory=ExtensionPolicy, description="Extension policy")
    notification_channels: List[str] = Field(
        default_factory=lambda: ["rest-hook", "portal", "fax", "mail"],
        description="Delivery channels available for decision notices",
    )
    as_of_date: str = Field(default="2026-04-05", description="Date all clocks are computed against")


class Coverage(BaseModel):
    """A member's coverage under one plan product."""

    coverage_id: str = Field(default="", description="Coverage identifier")
    payer_id: str = Field(default="", description="Payer identifier")
    plan_id: str = Field(default="", description="Plan product identifier")
    plan_type: str = Field(default="", description="Plan type that fixes the decision clock")
    subscriber_id: str = Field(default="", description="Subscriber identifier")
    relationship: str = Field(default="self", description="Relationship of the member to the subscriber")
    network_status: str = Field(default="in_network", description="in_network, participating_with_conditions or out_of_network")
    effective_date: str = Field(default="", description="Coverage effective date")
    termination_date: Optional[str] = Field(default=None, description="Coverage termination date, or null")


class BenefitState(BaseModel):
    """The member's benefit accumulators copied from the plan."""

    deductible_met: float = Field(default=0.0, ge=0, description="Deductible satisfied to date")
    oop_max_met: bool = Field(default=False, description="Whether the out-of-pocket maximum is met")
    benefit_categories_remaining: Dict[str, int] = Field(
        default_factory=dict, description="Remaining units by benefit category"
    )


class OtherCoverage(BaseModel):
    """A coordination-of-benefits record applied before the plan's own liability."""

    payer_name: str = Field(default="", description="Name of the other payer")
    coverage_id: str = Field(default="", description="Other coverage identifier")
    order: int = Field(default=1, ge=1, description="Coordination order")
    allowed_amount: float = Field(default=0.0, ge=0, description="Amount the other payer allows")


class Member(BaseModel):
    """The patient/subscriber whose coverage and network status gate every request."""

    member_id: str = Field(default="", description="Member identifier carried on the Claim.patient")
    name: PersonName = Field(default_factory=PersonName, description="Member name")
    birth_date: str = Field(default="", description="Date of birth YYYY-MM-DD")
    gender: str = Field(default="unknown", description="male, female, other or unknown")
    coverage: Coverage = Field(default_factory=Coverage, description="Coverage details")
    benefit_state: BenefitState = Field(default_factory=BenefitState, description="Accumulators")
    pcp_npi: Optional[str] = Field(default=None, description="Assigned primary-care NPI, or null")
    other_coverage: List[OtherCoverage] = Field(default_factory=list, description="COB records")
    state: str = Field(default="", description="Two-letter state selecting the external-review process")
    military_status: Optional[str] = Field(default=None, description="militaryStatus extension value, or null")
    special_handling: List[str] = Field(default_factory=list, description="Handling flags such as sensitive_care")


class Provider(BaseModel):
    """The requesting, ordering or rendering practitioner/organization."""

    npi: str = Field(default="", description="Ten-digit National Provider Identifier")
    entity_type: str = Field(default="individual", description="individual or organization")
    name: PersonName = Field(default_factory=PersonName, description="Practitioner or organization name")
    taxonomy: str = Field(default="", description="Specialty or taxonomy")
    network_status: str = Field(default="in_network", description="in_network, participating_with_conditions or out_of_network")
    state_license: str = Field(default="", description="License number and state")
    delegated_um: bool = Field(default=False, description="Whether the entity runs delegated utilization management")
    subscription_org_identifier: Optional[str] = Field(
        default=None, description="The entity's ISA06-equivalent sending-system identifier, or null"
    )


class CriteriaElement(BaseModel):
    """One criterion element of a medical policy."""

    element_id: str = Field(default="", description="Element identifier")
    text: str = Field(default="", description="Element text")
    required_evidence: str = Field(default="", description="Evidence that satisfies the element")
    mandatory: bool = Field(default=True, description="Whether the element gates auto-certification")


class MedicalPolicy(BaseModel):
    """The clinical criteria the desk applies and must cite in an adverse notice."""

    policy_id: str = Field(default="", description="Policy identifier cited verbatim on notices")
    title: str = Field(default="", description="Policy title")
    service_codes: List[str] = Field(default_factory=list, description="Service codes covered by the policy")
    applies_to_plan_types: List[str] = Field(default_factory=list, description="Plan types the criterion governs")
    criteria_type: str = Field(default="medical_necessity", description="medical_necessity, site_of_care, experimental_investigational, quantity_limit, step_therapy or pa_required_only")
    version: str = Field(default="", description="Criterion version")
    effective_from: str = Field(default="", description="Start of the validity window")
    effective_to: Optional[str] = Field(default=None, description="End of the validity window, or null")
    criteria_elements: List[CriteriaElement] = Field(default_factory=list, description="Criterion elements")
    auto_certifiable: bool = Field(default=False, description="Whether all mandatory elements met permits certification without clinician review")
    expedited_capable: bool = Field(default=True, description="Whether the criterion can be applied within an expedited clock")
    citations: List[str] = Field(default_factory=list, description="Plan provisions supporting the criterion")


class Money(BaseModel):
    """An FHIR Money value."""

    value: float = Field(default=0.0, description="Decimal amount")
    currency: str = Field(default="USD", description="ISO 4217 currency")


class Quantity(BaseModel):
    """An FHIR Quantity value."""

    value: float = Field(default=0.0, description="Decimal quantity")


class Period(BaseModel):
    """An FHIR Period value."""

    start: str = Field(default="", description="Period start")
    end: Optional[str] = Field(default=None, description="Period end, or null")


class FhirCoding(BaseModel):
    """An FHIR coding."""

    system: str = Field(default="", description="Code system URI")
    code: str = Field(default="", description="Code value")
    display: Optional[str] = Field(default=None, description="Display text")


class FhirCodeableConcept(BaseModel):
    """An FHIR CodeableConcept."""

    coding: List[FhirCoding] = Field(default_factory=list, description="Coded values")


class FhirReference(BaseModel):
    """An FHIR reference."""

    reference: str = Field(default="", description="Reference string")


class FhirMeta(BaseModel):
    """An FHIR meta element."""

    profile: List[str] = Field(default_factory=list, description="Profile URLs")


class AssignedIdentifier(BaseModel):
    """The identifier assigned by the payer's user-assigned scheme."""

    system: str = Field(default="", description="Identifier system")
    value: str = Field(default="", description="Identifier value")


class IdentifierAssigner(BaseModel):
    """The assigner of a ClaimResponse identifier."""

    identifier: Optional[AssignedIdentifier] = Field(default=None, description="Assigner identifier")


class FhirIdentifier(BaseModel):
    """An FHIR identifier."""

    system: str = Field(default="", description="Identifier system")
    value: str = Field(default="", description="Identifier value")
    assigner: Optional[IdentifierAssigner] = Field(default=None, description="Identifier assigner")


class FhirExtension(BaseModel):
    """An FHIR extension with the value types used by the PAS bundle."""

    url: str = Field(default="", description="Extension URL")
    extension: List["FhirExtension"] = Field(default_factory=list, description="Nested extensions")
    valueString: Optional[str] = Field(default=None, description="String value")
    valueDate: Optional[str] = Field(default=None, description="Date value")
    valueBoolean: Optional[bool] = Field(default=None, description="Boolean value")
    valueMoney: Optional[Money] = Field(default=None, description="Money value")
    valueQuantity: Optional[Quantity] = Field(default=None, description="Quantity value")
    valueCodeableConcept: Optional[FhirCodeableConcept] = Field(default=None, description="CodeableConcept value")
    valuePeriod: Optional[Period] = Field(default=None, description="Period value")
    valueReference: Optional[FhirReference] = Field(default=None, description="Reference value")


FhirExtension.model_rebuild()


class ClaimAdjudication(BaseModel):
    """One adjudication entry on a ClaimResponse item."""

    extension: List[FhirExtension] = Field(default_factory=list, description="Adjudication extensions")
    category: FhirCodeableConcept = Field(default_factory=FhirCodeableConcept, description="Adjudication category")


class ClaimResponseItem(BaseModel):
    """A ClaimResponse item echoing one submitted Claim.item."""

    extension: List[FhirExtension] = Field(default_factory=list, description="Item extensions")
    itemSequence: int = Field(default=0, ge=0, description="The echoed Claim.item.sequence")
    adjudication: List[ClaimAdjudication] = Field(default_factory=list, description="Item adjudication")


class ClaimResponseAddItem(BaseModel):
    """An addItem carrying the authorized detail for a modified line."""

    itemSequence: List[int] = Field(default_factory=list, description="Requested item sequences this authorizes")
    extension: List[FhirExtension] = Field(default_factory=list, description="Authorized detail extensions")
    adjudication: List[ClaimAdjudication] = Field(default_factory=list, description="AddItem adjudication")


class ClaimResponseProcessNote(BaseModel):
    """A processNote carrying the specific reason for a denial."""

    number: int = Field(default=0, ge=0, description="Note sequence")
    type: str = Field(default="display", description="Note type")
    text: str = Field(default="", description="Note text")


class ClaimResponseError(BaseModel):
    """A business error carried inside the ClaimResponse."""

    code: FhirCodeableConcept = Field(default_factory=FhirCodeableConcept, description="Error code")
    detail: str = Field(default="", description="Error detail")


class ClaimResponseResource(BaseModel):
    """The PAS ClaimResponse projection."""

    resourceType: str = Field(default="ClaimResponse", description="FHIR resource type")
    id: str = Field(default="", description="Resource id")
    meta: Optional[FhirMeta] = Field(default=None, description="Resource meta")
    identifier: List[FhirIdentifier] = Field(default_factory=list, description="Payer trace numbers")
    status: str = Field(default="active", description="Resource status")
    type: FhirCodeableConcept = Field(default_factory=FhirCodeableConcept, description="Claim type")
    use: str = Field(default="preauthorization", description="Claim use")
    patient: FhirReference = Field(default_factory=FhirReference, description="Member reference")
    created: str = Field(default="", description="Creation timestamp")
    insurer: FhirReference = Field(default_factory=FhirReference, description="Insurer reference")
    requestor: FhirReference = Field(default_factory=FhirReference, description="Requestor reference")
    request: FhirReference = Field(default_factory=FhirReference, description="Originating Claim reference")
    outcome: str = Field(default="complete", description="queued, complete, error or partial")
    item: List[ClaimResponseItem] = Field(default_factory=list, description="Adjudicated items")
    addItem: List[ClaimResponseAddItem] = Field(default_factory=list, description="Added authorized items")
    processNote: List[ClaimResponseProcessNote] = Field(default_factory=list, description="Process notes")
    error: List[ClaimResponseError] = Field(default_factory=list, description="Business errors")


class BundleEntry(BaseModel):
    """One entry of the PAS response bundle."""

    fullUrl: str = Field(default="", description="Entry full URL")
    resource: ClaimResponseResource = Field(default_factory=ClaimResponseResource, description="Entry resource")


class BundleDesk(BaseModel):
    """The desk's summary block attached to a PAS response bundle."""

    request_id: Optional[str] = Field(default=None, description="Desk case identifier")
    status: Optional[str] = Field(default=None, description="Case status")
    decision_due_at: Optional[str] = Field(default=None, description="Derived decision deadline")
    clock_basis: Optional[str] = Field(default=None, description="Governing citation for the clock")
    decided_at: Optional[str] = Field(default=None, description="When the case was decided")
    authorization_number: Optional[str] = Field(default=None, description="Certification number")
    elapsed_hours: Optional[float] = Field(default=None, description="Hours elapsed against the clock")
    within_timeframe: Optional[bool] = Field(default=None, description="Whether the determination was inside the clock")
    pended_requires_subscription: Optional[bool] = Field(default=None, description="Whether a pended line still needs a subscription")
    required_action: Optional[str] = Field(default=None, description="Next required desk action")
    recommendation: Optional[str] = Field(default=None, description="Criteria-check recommendation")
    review_level: Optional[str] = Field(default=None, description="Review level applied")
    reviewer_id: Optional[str] = Field(default=None, description="Reviewer applied")
    matched_on: Optional[str] = Field(default=None, description="Inquiry match basis")
    superseded_identifiers: List[str] = Field(default_factory=list, description="Superseded identifiers for the inquiry")
    current: Optional[bool] = Field(default=None, description="Whether the result is current")
    warnings: List[str] = Field(default_factory=list, description="Non-fatal warnings")


class ResponseBundle(BaseModel):
    """The PAS response Bundle projection."""

    resourceType: str = Field(default="Bundle", description="FHIR resource type")
    id: str = Field(default="", description="Bundle id")
    meta: Optional[FhirMeta] = Field(default=None, description="Bundle meta")
    language: Optional[str] = Field(default=None, description="Bundle language")
    identifier: Optional[FhirIdentifier] = Field(default=None, description="Submitter transaction identifier")
    type: str = Field(default="collection", description="Bundle type")
    timestamp: Optional[str] = Field(default=None, description="Bundle timestamp")
    entry: List[BundleEntry] = Field(default_factory=list, description="Bundle entries")
    desk: BundleDesk = Field(default_factory=BundleDesk, description="Desk summary block")


class InfoRequest(BaseModel):
    """The pend / additional-information block on a case."""

    requested_at: str = Field(default="", description="When the information was requested")
    needed_items: List[str] = Field(default_factory=list, description="Specific items requested")
    respond_by: str = Field(default="", description="Response deadline")
    tolled_from: str = Field(default="", description="Start of the tolled interval")
    tolled_to: Optional[str] = Field(default=None, description="End of the tolled interval, or null")
    clinician_review_required: bool = Field(default=False, description="Whether the follow-up needs clinician review")


class Assignment(BaseModel):
    """A reviewer routing decision recorded on a case."""

    reviewer_id: str = Field(default="", description="Assigned reviewer")
    review_level: str = Field(default="", description="Review level assigned")
    note: Optional[str] = Field(default=None, description="Routing note")
    assigned_at: str = Field(default="", description="When the assignment was made")


class ChangeRecord(BaseModel):
    """A cancellation or modification recorded on a case."""

    action: str = Field(default="", description="cancel or modify")
    reason: Optional[str] = Field(default=None, description="Stated reason")
    at: str = Field(default="", description="When the change was applied")
    detail: List[str] = Field(default_factory=list, description="Detail lines about the change")


class SupplementalInfo(BaseModel):
    """Information received in answer to an information request."""

    reference: str = Field(default="", description="QuestionnaireResponse, DocumentReference or record id")
    received_at: str = Field(default="", description="When the information arrived")
    source: Optional[str] = Field(default=None, description="provider, member or plan")


class AuthorizedDetail(BaseModel):
    """What was actually authorized when it differs from the request."""

    product_or_service: str = Field(default="", description="Authorized product or service code")
    quantity: float = Field(default=0.0, description="Authorized units")
    place_of_service: Optional[str] = Field(default=None, description="Authorized place of service")
    provider_npi: Optional[str] = Field(default=None, description="Authorized provider NPI")
    provider_type: Optional[str] = Field(default=None, description="Authorized provider type code from X12 list 98")
    unit_price: Optional[Money] = Field(default=None, description="Authorized unit price")
    difference_reason: Optional[str] = Field(default=None, description="Why the authorized detail differs")


class ServiceLine(BaseModel):
    """One requested Claim.item and its per-line adjudication result."""

    sequence: int = Field(default=1, ge=1, description="Item tracing identifier unique within the request")
    product_or_service: str = Field(default="", description="HCPCS/CPT code or not-applicable")
    modifiers: List[str] = Field(default_factory=list, description="Procedure modifiers")
    quantity: float = Field(default=1.0, gt=0, description="Requested units")
    unit_price: Optional[Money] = Field(default=None, description="Requested unit price, or null")
    service_date: str = Field(default="", description="Requested service date or period")
    place_of_service: str = Field(default="", description="Per-line CMS place-of-service code")
    revenue_code: Optional[str] = Field(default=None, description="Institutional revenue code, or null")
    diagnosis_sequence: List[int] = Field(default_factory=lambda: [1], description="Pointers into the request's diagnosis_codes")
    authorization_state: str = Field(default="pended", description="certified, certified_modified, not_certified or pended")
    review_action_code: Optional[str] = Field(default=None, description="X12 code list 306 review action")
    review_action_number: Optional[str] = Field(default=None, description="Certification number or pend reference")
    adjudication_category: str = Field(default="submitted", description="FHIR adjudication category")
    authorized_detail: Optional[AuthorizedDetail] = Field(default=None, description="Authorized detail when it differs")
    authorization_issue_date: Optional[str] = Field(default=None, description="itemPreAuthIssueDate")
    authorization_period: Optional[Period] = Field(default=None, description="itemPreAuthPeriod")
    difference_reason: Optional[str] = Field(default=None, description="Why the authorized detail differs")
    denial_reason_code: Optional[str] = Field(default=None, description="Denial reason code carried in processNote")
    denial_rationale: Optional[str] = Field(default=None, description="Denial rationale carried in processNote")


class Requestor(BaseModel):
    """The entity that submitted the request."""

    npi: str = Field(default="", description="Requesting practitioner NPI")
    organization_npi: Optional[str] = Field(default=None, description="Requesting organization NPI, or null")
    practitioner_role: str = Field(default="ordering", description="Practitioner role of the requestor")


class SupportingInfo(BaseModel):
    """A Claim.supportingInfo attachment reference."""

    sequence: int = Field(default=1, ge=1, description="Supporting-info sequence, unique within the bundle")
    category: str = Field(default="", description="Supporting-info category")
    reference: str = Field(default="", description="Referenced resource")


class AuthorizationRequest(BaseModel):
    """The prior-authorization case (FHIR Claim, use=preauthorization)."""

    request_id: str = Field(default="", description="Generated desk case identifier")
    claim_id: str = Field(default="", description="FHIR Claim id echoed by ClaimResponse.request")
    transaction_identifier: FhirIdentifier = Field(default_factory=FhirIdentifier, description="Submitted Bundle.identifier")
    payer_trace_number: str = Field(default="", description="Generated trace number returned in ClaimResponse.identifier")
    member_id: str = Field(default="", description="Case subject")
    coverage_id: str = Field(default="", description="Coverage the case is adjudicated under")
    plan_id: str = Field(default="", description="Plan product of the coverage")
    plan_type: str = Field(default="", description="Plan type fixed at receipt")
    requestor: Requestor = Field(default_factory=Requestor, description="Requestor identity")
    ordering_provider_npi: str = Field(default="", description="Ordering practitioner NPI")
    rendering_provider_npi: Optional[str] = Field(default=None, description="Performing practitioner NPI, or null")
    review_type: str = Field(default="pre_service", description="pre_service, admission, concurrent, retrospective, referral or pharmacy")
    claim_type: str = Field(default="professional", description="professional or institutional")
    urgency: str = Field(default="standard", description="standard or expedited, fixed at receipt")
    place_of_service: str = Field(default="", description="CMS place-of-service code")
    requested_service_period: Period = Field(default_factory=Period, description="Requested service window")
    admission_date: Optional[str] = Field(default=None, description="Inpatient admission date, or null")
    discharge_date: Optional[str] = Field(default=None, description="Inpatient discharge date, or null")
    diagnosis_codes: List[str] = Field(default_factory=list, description="ICD-10-CM codes referenced by the lines")
    service_lines: List[ServiceLine] = Field(default_factory=list, description="The Claim.item set")
    supporting_info: List[SupportingInfo] = Field(default_factory=list, description="Claim.supportingInfo attachments")
    received_at: str = Field(default="", description="Clock anchor: when the request was filed")
    submission_channel: str = Field(default="pas_submit", description="pas_submit, portal, fax, mail or phone")
    extension_used: bool = Field(default=False, description="Whether the one permitted extension was taken")
    extension_notice_sent_at: Optional[str] = Field(default=None, description="When the extension notice was sent")
    info_request: Optional[InfoRequest] = Field(default=None, description="Pend / additional-information block")
    supplemental_information: List[SupplementalInfo] = Field(default_factory=list, description="Information received in answer to the pend")
    decision_due_at: str = Field(default="", description="Derived from plan_type plus urgency and review_type")
    clock_basis: str = Field(default="", description="Governing citation for the applied clock")
    status: str = Field(default="received", description="received, validated, pended, under_review, certified, certified_partial, not_certified, cancelled, withdrawn or superseded")
    assigned_reviewer_id: Optional[str] = Field(default=None, description="Nurse or medical director currently assigned")
    review_level: Optional[str] = Field(default=None, description="auto_adjudication, nurse_level_1 or medical_director_level_2")
    authorization_id: Optional[str] = Field(default=None, description="Set when any line is certified")
    notice_ids: List[str] = Field(default_factory=list, description="Notices issued on the case")
    pended_requires_subscription: bool = Field(default=False, description="True while an A4 line still needs a delivered notification")
    decided_at: Optional[str] = Field(default=None, description="When the case reached a final determination")
    assignments: List[Assignment] = Field(default_factory=list, description="Reviewer routing history")
    change_history: List[ChangeRecord] = Field(default_factory=list, description="Cancellation and modification history")


class Determination(BaseModel):
    """One per-line review determination."""

    sequence: int = Field(default=1, ge=1, description="The Claim.item.sequence determined")
    review_action_code: str = Field(default="", description="X12 code list 306 review action")
    denial_reason_code: Optional[str] = Field(default=None, description="Specific reason required on every denial")
    rationale: Optional[str] = Field(default=None, description="Stated rationale")
    authorized_detail: Optional[AuthorizedDetail] = Field(default=None, description="Authorized detail for a modified certification")


class CriteriaApplied(BaseModel):
    """The criteria applied during a review."""

    policy_id: str = Field(default="", description="Policy applied")
    version: str = Field(default="", description="Policy version applied")
    elements_met: List[str] = Field(default_factory=list, description="Elements met")
    elements_failed: List[str] = Field(default_factory=list, description="Elements not met")


class PeerToPeer(BaseModel):
    """A clinician-to-clinician discussion."""

    scheduled_for: str = Field(default="", description="When the discussion occurred or is scheduled")
    clinician_id: str = Field(default="", description="Reviewer clinician who took the discussion")
    outcome: str = Field(default="", description="upheld, reversed or modified")
    notes: Optional[str] = Field(default=None, description="Discussion notes")


class ClinicalReview(BaseModel):
    """A nurse or medical-director utilization determination record."""

    review_id: str = Field(default="", description="Generated review record id")
    request_id: str = Field(default="", description="Case under review")
    review_level: str = Field(default="", description="auto_adjudication, nurse_level_1 or medical_director_level_2")
    reviewer_id: str = Field(default="", description="Reviewer identifier")
    reviewer_credentials: str = Field(default="", description="RN, MD, DO or PharmD")
    criteria_applied: List[CriteriaApplied] = Field(default_factory=list, description="Criteria applied")
    determinations: List[Determination] = Field(default_factory=list, description="Per-line determinations")
    peer_to_peer_offered: bool = Field(default=False, description="Whether peer-to-peer was offered before non-certification")
    peer_to_peer: Optional[PeerToPeer] = Field(default=None, description="Recorded peer-to-peer discussion")
    information_reviewed: List[str] = Field(default_factory=list, description="Records actually considered")
    medical_director_attestation: Optional[str] = Field(default=None, description="Physician attestation for a denial")
    reviewed_at: str = Field(default="", description="When the review completed")
    elapsed_hours: float = Field(default=0.0, ge=0, description="Hours from the clock anchor")
    within_timeframe: bool = Field(default=True, description="Whether elapsed_hours is within the clock")


class AuthorizedLine(BaseModel):
    """One authorized line of a certification."""

    sequence: int = Field(default=1, ge=1, description="Requested item sequence")
    product_or_service: str = Field(default="", description="Authorized product or service code")
    quantity: float = Field(default=0.0, description="Authorized units")
    place_of_service: str = Field(default="", description="Authorized place of service")
    provider_npi: str = Field(default="", description="Authorized provider NPI")
    authorized_provider_type: str = Field(default="", description="Authorized provider type code from X12 list 98")


class Authorization(BaseModel):
    """The certification issued for certified lines."""

    authorization_id: str = Field(default="", description="Generated desk record id")
    authorization_number: str = Field(default="", description="preAuthRef / adjudication number")
    request_id: str = Field(default="", description="Originating case")
    member_id: str = Field(default="", description="Certified member")
    plan_id: str = Field(default="", description="Plan product of the certification")
    issue_date: str = Field(default="", description="itemPreAuthIssueDate")
    validity_period: Period = Field(default_factory=Period, description="itemPreAuthPeriod")
    authorized_lines: List[AuthorizedLine] = Field(default_factory=list, description="Certified lines")
    conditions: List[str] = Field(default_factory=list, description="Conditions attached to the certification")
    status: str = Field(default="active", description="active, expired, voided or superseded")
    superseded_by: Optional[str] = Field(default=None, description="Replacement authorization number, or null")
    created_by_review_id: str = Field(default="", description="Provenance review record")
    citations: List[str] = Field(default_factory=list, description="Governing basis")
    void_reason: Optional[str] = Field(default=None, description="Why the certification was withdrawn")
    voided_at: Optional[str] = Field(default=None, description="When the certification was withdrawn")


class NoticeContent(BaseModel):
    """The statutorily required content elements of a decision notice."""

    specific_reason: bool = Field(default=False, description="Specific reason for the determination")
    plan_provision_reference: bool = Field(default=False, description="Reference to the plan provision")
    additional_material_description: bool = Field(default=False, description="Description of additional material needed")
    review_procedures_and_time_limits: bool = Field(default=False, description="Review procedures and time limits")
    criterion_reliance_statement: bool = Field(default=False, description="Statement of reliance on a criterion")
    scientific_clinical_judgment_explanation: bool = Field(default=False, description="Explanation of the scientific or clinical judgment")
    expedited_review_description: bool = Field(default=False, description="Description of the expedited review process")
    external_review_statement: bool = Field(default=False, description="Statement of external review rights")
    civil_action_statement: bool = Field(default=False, description="Statement of the right to bring a civil action")


class AppealRights(BaseModel):
    """The appeal rights stated on a notice."""

    internal_appeal_days: int = Field(default=60, ge=0, description="Days to file an internal appeal")
    external_review_days: int = Field(default=120, ge=0, description="Days to request external review")
    expedited_appeal_available: bool = Field(default=True, description="Whether an expedited appeal is available")
    external_review_process: str = Field(default="state", description="state or federal external review process")


class DecisionNotice(BaseModel):
    """The benefit-determination notice and its required content."""

    notice_id: str = Field(default="", description="Generated notice record id")
    request_id: str = Field(default="", description="Case the notice belongs to")
    authorization_number: Optional[str] = Field(default=None, description="Certification cited on the notice, or null")
    notice_type: str = Field(default="approval", description="approval, partial_denial, adverse_determination, pended_info_request, extension_notice or concurrent_reduction")
    channel: str = Field(default="electronic", description="electronic, portal, fax, mail or oral_followed_by_written")
    issued_at: str = Field(default="", description="When the notice was issued")
    delivered_at: Optional[str] = Field(default=None, description="When delivery completed, or null")
    delivery_status: str = Field(default="queued", description="queued, delivered, failed or retrying")
    oral_notification_at: Optional[str] = Field(default=None, description="When an urgent adverse determination was given orally")
    content: NoticeContent = Field(default_factory=NoticeContent, description="Notice content elements")
    content_missing: List[str] = Field(default_factory=list, description="Required elements absent")
    appeal_rights: AppealRights = Field(default_factory=AppealRights, description="Appeal rights stated")
    response_bundle: ResponseBundle = Field(default_factory=ResponseBundle, description="PAS response Bundle delivered with the notice")
    within_timeframe: bool = Field(default=True, description="Whether the notice issued inside the applicable clock")
    citations: List[str] = Field(default_factory=list, description="Governing citations for the notice content")


class ExternalReview(BaseModel):
    """The external-review (IRO) block on an appeal."""

    iro_organization: Optional[str] = Field(default=None, description="Independent review organization")
    request_window_end: Optional[str] = Field(default=None, description="Last date the consumer may request external review")
    determination_due_at: Optional[str] = Field(default=None, description="IRO determination deadline")
    expedited: bool = Field(default=False, description="Whether the external review is expedited")
    process: str = Field(default="state", description="state or federal external review process")
    requested_at: Optional[str] = Field(default=None, description="When external review was requested")
    outcome: str = Field(default="pending", description="overturn, uphold, partial_overturn or pending")
    iro_determination_id: Optional[str] = Field(default=None, description="The IRO's determination identifier")
    determination_at: Optional[str] = Field(default=None, description="When the IRO issued the determination")
    rationale: Optional[str] = Field(default=None, description="The IRO's stated rationale")


class Appeal(BaseModel):
    """An internal or external challenge to an adverse determination."""

    appeal_id: str = Field(default="", description="Generated appeal record id")
    request_id: str = Field(default="", description="Case under appeal")
    notice_id: str = Field(default="", description="Adverse determination notice being appealed")
    level: str = Field(default="level_1_internal", description="level_1_internal, level_2_internal or external_review")
    filing_party: str = Field(default="member", description="member, provider or authorized_representative")
    type: str = Field(default="standard", description="standard or expedited")
    received_at: str = Field(default="", description="Appeal clock anchor")
    filing_window_days: int = Field(default=60, ge=0, description="180 for group health, 60 otherwise")
    filing_timely: bool = Field(default=True, description="Whether the appeal was filed inside the window")
    decision_due_at: str = Field(default="", description="Derived appeal decision deadline")
    clock_basis: str = Field(default="", description="Governing citation for the appeal clock")
    reviewer_id: str = Field(default="", description="Appeal reviewer")
    consulting_clinician_id: Optional[str] = Field(default=None, description="Consulting clinician, or null")
    original_reviewer_ids: List[str] = Field(default_factory=list, description="Reviewers who decided or advised the original determination")
    new_information_considered: bool = Field(default=False, description="Whether new information was considered")
    submitted_documents: List[str] = Field(default_factory=list, description="Documents filed with the appeal")
    resolution: str = Field(default="pending", description="overturn, uphold, partial_overturn, withdrawn or pending")
    rationale: Optional[str] = Field(default=None, description="Recorded basis for the decision")
    decision_at: Optional[str] = Field(default=None, description="When resolved, or null")
    within_timeframe: Optional[bool] = Field(default=None, description="Whether the decision landed inside the appeal clock")
    external_review: Optional[ExternalReview] = Field(default=None, description="External review block, or null")
    citations: List[str] = Field(default_factory=list, description="Governing appeal citations")


class Notification(BaseModel):
    """One delivered or attempted notification."""

    notification_id: str = Field(default="", description="Notification record id")
    request_id: str = Field(default="", description="Case whose result was delivered")
    event: str = Field(default="", description="pended, final, modified or cancelled")
    sent_at: str = Field(default="", description="When the notification was sent")
    http_status: int = Field(default=0, description="HTTP status returned by the endpoint")
    attempts: int = Field(default=1, ge=0, description="Delivery attempts")
    delivered_at: Optional[str] = Field(default=None, description="When delivery completed, or null")
    delivery_status: str = Field(default="queued", description="queued, delivered, failed or retrying")


class Subscription(BaseModel):
    """The PAS rest-hook subscription and notification ledger."""

    subscription_id: str = Field(default="", description="Generated subscription record id")
    org_identifier: str = Field(default="", description="The requestor's ISA06-equivalent sending-system identifier")
    channel_type: str = Field(default="rest-hook", description="Fixed rest-hook, the only supported channel")
    endpoint: str = Field(default="", description="Callback URL")
    topic: str = Field(default=PAS_TOPIC, description="The single PAS subscription topic")
    filter_criteria: str = Field(default="", description="org-identifier=<id> filter expression")
    status: str = Field(default="active", description="requested, active, error or off")
    notifications: List[Notification] = Field(default_factory=list, description="Notification ledger")
    created_at: str = Field(default="", description="When the subscription was created")


# --------------------------------------------------------------------------
# Seed fixtures (used as defaults so the desk loads from an empty dict)
# --------------------------------------------------------------------------


def _default_plan_profile() -> PlanProfile:
    """Build the seeded plan profile."""
    return PlanProfile(
        plan_products=[
            PlanProduct(
                plan_id="MDC-PPO-2026",
                product_name="Capital Choice PPO",
                plan_type="erisa_group_health",
                state="MD",
                external_review_process="state",
                requires_pa_service_codes=[
                    "72148", "72158", "70553", "73721", "29881", "43239", "45378",
                    "97110", "J1745", "E0601", "E0470", "K0823", "L1832",
                ],
            ),
            PlanProduct(
                plan_id="MDC-MA-2026-HMO",
                product_name="Capital Advantage HMO",
                plan_type="medicare_advantage",
                state="MD",
                external_review_process="federal",
                requires_pa_service_codes=["70553", "72148", "J9299", "K0823", "E0470"],
            ),
            PlanProduct(
                plan_id="MDC-MCO-2026",
                product_name="Capital Community MCO",
                plan_type="medicaid_mco",
                state="MD",
                external_review_process="state",
                requires_pa_service_codes=["72148", "29881", "97110", "J1745"],
            ),
        ],
        medical_director_roster=[
            Reviewer(reviewer_id="MD-2201", credentials="MD", specialty="cardiology", npi="1477889900"),
            Reviewer(reviewer_id="MD-3310", credentials="MD", specialty="orthopedics", npi="1477889901"),
            Reviewer(reviewer_id="MD-1188", credentials="DO", specialty="radiology", npi="1477889902"),
        ],
        clinical_reviewer_roster=[
            Reviewer(reviewer_id="RN-4412", credentials="RN", specialty="utilization_review", npi=""),
            Reviewer(reviewer_id="RN-5510", credentials="RN", specialty="medical_surgical", npi=""),
            Reviewer(reviewer_id="RN-7723", credentials="RN", specialty="behavioral_health", npi=""),
        ],
    )


def _default_members() -> Dict[str, Member]:
    """Build the seeded member population."""
    return {
        "12345678901": Member(
            member_id="12345678901",
            name=PersonName(family="SMITH", given=["JOE"]),
            birth_date="1974-06-02",
            gender="male",
            coverage=Coverage(
                coverage_id="COV-88213",
                payer_id="MDCAP",
                plan_id="MDC-PPO-2026",
                plan_type="erisa_group_health",
                subscriber_id="12345678901",
                relationship="self",
                network_status="in_network",
                effective_date="2026-01-01",
                termination_date=None,
            ),
            benefit_state=BenefitState(
                deductible_met=400.0, oop_max_met=False, benefit_categories_remaining={"imaging": 2}
            ),
            pcp_npi="1234567893",
            other_coverage=[],
            state="MD",
            military_status=None,
            special_handling=[],
        ),
        "22345678902": Member(
            member_id="22345678902",
            name=PersonName(family="NGUYEN", given=["LAN"]),
            birth_date="1981-03-15",
            gender="female",
            coverage=Coverage(
                coverage_id="COV-88214",
                payer_id="MDCAP",
                plan_id="MDC-MA-2026-HMO",
                plan_type="medicare_advantage",
                subscriber_id="22345678902",
                relationship="self",
                network_status="in_network",
                effective_date="2026-01-01",
                termination_date=None,
            ),
            benefit_state=BenefitState(
                deductible_met=0.0, oop_max_met=False, benefit_categories_remaining={"imaging": 1}
            ),
            pcp_npi="1477889900",
            other_coverage=[
                OtherCoverage(payer_name="Medicare Part B", coverage_id="MCR-2234", order=1, allowed_amount=0.0)
            ],
            state="MD",
            military_status=None,
            special_handling=[],
        ),
        "32345678903": Member(
            member_id="32345678903",
            name=PersonName(family="GARCIA", given=["MARIA"]),
            birth_date="1992-11-30",
            gender="female",
            coverage=Coverage(
                coverage_id="COV-88215",
                payer_id="MDCAP",
                plan_id="MDC-MCO-2026",
                plan_type="medicaid_mco",
                subscriber_id="32345678903",
                relationship="self",
                network_status="in_network",
                effective_date="2026-01-01",
                termination_date=None,
            ),
            benefit_state=BenefitState(
                deductible_met=0.0, oop_max_met=False, benefit_categories_remaining={"imaging": 1, "therapy": 12}
            ),
            pcp_npi="1234567893",
            other_coverage=[],
            state="MD",
            military_status=None,
            special_handling=["sensitive_care"],
        ),
    }


def _default_providers() -> Dict[str, Provider]:
    """Build the seeded provider directory."""
    return {
        "1234567893": Provider(
            npi="1234567893",
            entity_type="individual",
            name=PersonName(family="SMITH", given=["JOE"]),
            taxonomy="cardiology",
            network_status="in_network",
            state_license="MD-4471",
            delegated_um=False,
            subscription_org_identifier="9012345678",
        ),
        "1234567894": Provider(
            npi="1234567894",
            entity_type="individual",
            name=PersonName(family="LEE", given=["ANNA"]),
            taxonomy="radiology",
            network_status="in_network",
            state_license="MD-4472",
            delegated_um=False,
            subscription_org_identifier="9012345680",
        ),
        "1234567895": Provider(
            npi="1234567895",
            entity_type="individual",
            name=PersonName(family="OKAFOR", given=["SAMUEL"]),
            taxonomy="orthopedic_surgery",
            network_status="out_of_network",
            state_license="MD-4473",
            delegated_um=False,
            subscription_org_identifier=None,
        ),
        "8189991234": Provider(
            npi="8189991234",
            entity_type="organization",
            name=PersonName(family="DR. JOE SMITH CORPORATION", given=[]),
            taxonomy="multi_specialty_clinic",
            network_status="in_network",
            state_license="ORG-MD-9911",
            delegated_um=True,
            subscription_org_identifier="9012345679",
        ),
        "1477889900": Provider(
            npi="1477889900",
            entity_type="organization",
            name=PersonName(family="CAPITAL CARDIOLOGY ASSOCIATES", given=[]),
            taxonomy="cardiology",
            network_status="in_network",
            state_license="ORG-MD-8820",
            delegated_um=False,
            subscription_org_identifier=None,
        ),
    }


def _default_policies() -> Dict[str, MedicalPolicy]:
    """Build the seeded medical-policy set."""
    return {
        "MDL-118": MedicalPolicy(
            policy_id="MDL-118",
            title="Advanced Imaging - Lumbar Spine",
            service_codes=["72148", "72158"],
            applies_to_plan_types=["erisa_group_health", "medicare_advantage", "medicaid_mco"],
            criteria_type="medical_necessity",
            version="2026.1",
            effective_from="2026-01-01",
            effective_to=None,
            criteria_elements=[
                CriteriaElement(
                    element_id="E1",
                    text="Six weeks of conservative therapy documented",
                    required_evidence="conservative_therapy_notes",
                    mandatory=True,
                ),
                CriteriaElement(
                    element_id="E2",
                    text="Neurological deficit or radiculopathy documented",
                    required_evidence="neurological_exam",
                    mandatory=True,
                ),
            ],
            auto_certifiable=False,
            expedited_capable=True,
            citations=["Plan Medical Policy MDL-118 version 2026.1", "29 CFR 2560.503-1(g)(1)(v)(A)"],
        ),
        "MDL-330": MedicalPolicy(
            policy_id="MDL-330",
            title="Lumbar MRI Quantity Limit",
            service_codes=["72148", "72158"],
            applies_to_plan_types=["erisa_group_health", "medicare_advantage", "medicaid_mco"],
            criteria_type="quantity_limit",
            version="2026.1",
            effective_from="2026-01-01",
            effective_to=None,
            criteria_elements=[
                CriteriaElement(
                    element_id="Q1",
                    text="No prior lumbar MRI within twelve months",
                    required_evidence="prior_imaging_history",
                    mandatory=True,
                )
            ],
            auto_certifiable=False,
            expedited_capable=True,
            citations=["Plan Medical Policy MDL-330 version 2026.1"],
        ),
        "MDL-204": MedicalPolicy(
            policy_id="MDL-204",
            title="CPAP and BiPAP for Obstructive Sleep Apnea",
            service_codes=["E0601", "E0470"],
            applies_to_plan_types=["erisa_group_health", "medicare_advantage", "medicaid_mco"],
            criteria_type="medical_necessity",
            version="2026.1",
            effective_from="2026-01-01",
            effective_to=None,
            criteria_elements=[
                CriteriaElement(
                    element_id="S1",
                    text="Apnea-hypopnea index documented on a sleep study",
                    required_evidence="sleep_study_report",
                    mandatory=True,
                ),
                CriteriaElement(
                    element_id="S2",
                    text="Diagnosis of obstructive sleep apnea documented",
                    required_evidence="diagnosis_G47.33",
                    mandatory=True,
                ),
            ],
            auto_certifiable=True,
            expedited_capable=True,
            citations=["Plan Medical Policy MDL-204 version 2026.1"],
        ),
        "MDL-411": MedicalPolicy(
            policy_id="MDL-411",
            title="Advanced Imaging - Brain",
            service_codes=["70553"],
            applies_to_plan_types=["medicare_advantage"],
            criteria_type="medical_necessity",
            version="2026.1",
            effective_from="2026-01-01",
            effective_to=None,
            criteria_elements=[
                CriteriaElement(
                    element_id="B1",
                    text="Focal neurologic deficit documented",
                    required_evidence="neurological_exam",
                    mandatory=True,
                )
            ],
            auto_certifiable=False,
            expedited_capable=True,
            citations=["Plan Medical Policy MDL-411 version 2026.1"],
        ),
        "MDL-501": MedicalPolicy(
            policy_id="MDL-501",
            title="Knee Arthroscopy - Site of Care",
            service_codes=["29881", "73721"],
            applies_to_plan_types=["erisa_group_health", "medicaid_mco"],
            criteria_type="site_of_care",
            version="2026.1",
            effective_from="2026-01-01",
            effective_to=None,
            criteria_elements=[
                CriteriaElement(
                    element_id="C1",
                    text="Procedure performed in an ambulatory surgical center or outpatient hospital",
                    required_evidence="site_of_care_attestation",
                    mandatory=True,
                )
            ],
            auto_certifiable=False,
            expedited_capable=True,
            citations=["Plan Medical Policy MDL-501 version 2026.1"],
        ),
        "MDL-620": MedicalPolicy(
            policy_id="MDL-620",
            title="Infliximab Step Therapy",
            service_codes=["J1745"],
            applies_to_plan_types=["erisa_group_health", "medicaid_mco"],
            criteria_type="step_therapy",
            version="2026.1",
            effective_from="2026-01-01",
            effective_to=None,
            criteria_elements=[
                CriteriaElement(
                    element_id="T1",
                    text="Trial and failure of a conventional disease-modifying therapy",
                    required_evidence="step_therapy_history",
                    mandatory=True,
                )
            ],
            auto_certifiable=False,
            expedited_capable=False,
            citations=["Plan Medical Policy MDL-620 version 2026.1"],
        ),
        "MDL-700": MedicalPolicy(
            policy_id="MDL-700",
            title="Therapeutic Exercise - Prior Authorization Required",
            service_codes=["97110"],
            applies_to_plan_types=["erisa_group_health", "medicaid_mco"],
            criteria_type="pa_required_only",
            version="2026.1",
            effective_from="2026-01-01",
            effective_to=None,
            criteria_elements=[
                CriteriaElement(
                    element_id="P1",
                    text="Requesting provider is in network",
                    required_evidence="network_verification",
                    mandatory=True,
                )
            ],
            auto_certifiable=False,
            expedited_capable=True,
            citations=["Plan Medical Policy MDL-700 version 2026.1"],
        ),
    }


def _default_subscriptions() -> Dict[str, Subscription]:
    """Build the seeded subscription ledger."""
    return {
        "SUB-0001": Subscription(
            subscription_id="SUB-0001",
            org_identifier="9012345678",
            channel_type="rest-hook",
            endpoint="https://ehr.example/fhir/notification",
            topic=PAS_TOPIC,
            filter_criteria="org-identifier=9012345678",
            status="active",
            notifications=[],
            created_at="2026-01-02T09:00:00Z",
        )
    }


class MainModel(BaseModel):
    """Complete state of the payer prior-authorization desk."""

    current_time: str = Field(default="2026-04-05T09:00:00Z", description="Current desk time as an ISO-8601 string")
    plan_profile: PlanProfile = Field(default_factory=_default_plan_profile, description="Desk identity and configuration")
    members: Dict[str, Member] = Field(default_factory=_default_members, description="Members keyed by member_id")
    providers: Dict[str, Provider] = Field(default_factory=_default_providers, description="Providers keyed by NPI")
    policies: Dict[str, MedicalPolicy] = Field(default_factory=_default_policies, description="Medical policies keyed by policy_id")
    authorization_requests: Dict[str, AuthorizationRequest] = Field(default_factory=dict, description="Cases keyed by request_id")
    clinical_reviews: Dict[str, ClinicalReview] = Field(default_factory=dict, description="Reviews keyed by review_id")
    authorizations: Dict[str, Authorization] = Field(default_factory=dict, description="Certifications keyed by authorization_id")
    decision_notices: Dict[str, DecisionNotice] = Field(default_factory=dict, description="Notices keyed by notice_id")
    appeals: Dict[str, Appeal] = Field(default_factory=dict, description="Appeals keyed by appeal_id")
    subscriptions: Dict[str, Subscription] = Field(default_factory=_default_subscriptions, description="Subscriptions keyed by subscription_id")
    request_counter: int = Field(default=0, ge=0, description="Last issued case sequence number")
    review_counter: int = Field(default=0, ge=0, description="Last issued review sequence number")
    authorization_counter: int = Field(default=0, ge=0, description="Last issued authorization sequence number")
    notice_counter: int = Field(default=0, ge=0, description="Last issued notice sequence number")
    appeal_counter: int = Field(default=0, ge=0, description="Last issued appeal sequence number")
    subscription_counter: int = Field(default=1, ge=0, description="Last issued subscription sequence number")
    notification_counter: int = Field(default=0, ge=0, description="Last issued notification sequence number")
    pend_counter: int = Field(default=0, ge=0, description="Last issued pend reference sequence number")
    trace_counter: int = Field(default=111000, ge=0, description="Last issued payer trace number")


DATABASE_SCHEMA = [
    PersonName,
    PlanProduct,
    Reviewer,
    ExtensionPolicy,
    PlanProfile,
    Coverage,
    BenefitState,
    OtherCoverage,
    Member,
    Provider,
    CriteriaElement,
    MedicalPolicy,
    Money,
    Quantity,
    Period,
    FhirCoding,
    FhirCodeableConcept,
    FhirReference,
    FhirMeta,
    AssignedIdentifier,
    IdentifierAssigner,
    FhirIdentifier,
    FhirExtension,
    ClaimAdjudication,
    ClaimResponseItem,
    ClaimResponseAddItem,
    ClaimResponseProcessNote,
    ClaimResponseError,
    ClaimResponseResource,
    BundleEntry,
    BundleDesk,
    ResponseBundle,
    InfoRequest,
    Assignment,
    ChangeRecord,
    SupplementalInfo,
    AuthorizedDetail,
    ServiceLine,
    Requestor,
    SupportingInfo,
    AuthorizationRequest,
    Determination,
    CriteriaApplied,
    PeerToPeer,
    ClinicalReview,
    AuthorizedLine,
    Authorization,
    NoticeContent,
    AppealRights,
    DecisionNotice,
    ExternalReview,
    Appeal,
    Notification,
    Subscription,
    MainModel,
]

# --------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/plan_profile",
        "/members",
        "/providers",
        "/policies",
        "/subscriptions",
    ],
    "advance": [
        "/current_time",
    ],
    "protected": [
        "/authorization_requests",
        "/clinical_reviews",
        "/authorizations",
        "/decision_notices",
        "/appeals",
    ],
    "collections": {
        "/members": {"key": "member_id"},
        "/providers": {"key": "npi"},
        "/policies": {"key": "policy_id"},
        "/authorization_requests": {
            "key": "request_id",
            "counter": "/request_counter",
            "counter_offset": 0,
        },
        "/clinical_reviews": {
            "key": "review_id",
            "counter": "/review_counter",
            "counter_offset": 0,
        },
        "/authorizations": {
            "key": "authorization_id",
            "counter": "/authorization_counter",
            "counter_offset": 0,
        },
        "/decision_notices": {
            "key": "notice_id",
            "counter": "/notice_counter",
            "counter_offset": 0,
        },
        "/appeals": {
            "key": "appeal_id",
            "counter": "/appeal_counter",
            "counter_offset": 0,
        },
        "/subscriptions": {
            "key": "subscription_id",
            "counter": "/subscription_counter",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate links, identity copies and committed history for an authoring write.

    Args:
        before: The state before the authoring write.
        after: The state the authoring write would produce.
        mode: Either ``seed`` or ``advance``.

    Returns:
        None. Raises ValueError when the write is not permitted by domain rules.
    """
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode: {mode}")

    plan_profile = after.get("plan_profile") or {}
    products = {p.get("plan_id"): p for p in plan_profile.get("plan_products") or []}
    if not products:
        raise ValueError("plan_profile.plan_products must declare at least one plan product")

    members = after.get("members") or {}
    providers = after.get("providers") or {}
    requests = after.get("authorization_requests") or {}
    notices = after.get("decision_notices") or {}
    appeals = after.get("appeals") or {}
    authorizations = after.get("authorizations") or {}
    reviews = after.get("clinical_reviews") or {}
    subscriptions = after.get("subscriptions") or {}

    for member_id, member in sorted(members.items()):
        coverage = member.get("coverage") or {}
        plan_id = coverage.get("plan_id")
        if plan_id not in products:
            raise ValueError(f"member {member_id} is covered under unknown plan_id {plan_id}")
        if coverage.get("plan_type") != products[plan_id].get("plan_type"):
            raise ValueError(
                f"member {member_id} coverage plan_type conflicts with plan product {plan_id}"
            )

    for request_id, request in sorted(requests.items()):
        member_id = request.get("member_id")
        if member_id not in members:
            raise ValueError(f"request {request_id} references unknown member {member_id}")
        coverage = (members[member_id].get("coverage") or {})
        if request.get("coverage_id") != coverage.get("coverage_id"):
            raise ValueError(f"request {request_id} coverage_id does not match member {member_id}'s coverage")
        lines = request.get("service_lines") or []
        sequences = [line.get("sequence") for line in lines]
        if not sequences:
            raise ValueError(f"request {request_id} must carry at least one service line")
        if any(not isinstance(seq, int) or seq < 1 for seq in sequences):
            raise ValueError(f"request {request_id} service line sequences must be positive integers")
        if len(sequences) != len(set(sequences)):
            raise ValueError(f"request {request_id} service line sequences must be unique")
        authorization_id = request.get("authorization_id")
        if authorization_id and authorization_id not in authorizations:
            raise ValueError(f"request {request_id} references unknown authorization {authorization_id}")
        if request.get("status") in ("certified", "certified_partial") and not authorization_id:
            raise ValueError(f"request {request_id} is certified but carries no authorization")
        for notice_id in request.get("notice_ids") or []:
            if notice_id not in notices:
                raise ValueError(f"request {request_id} references unknown notice {notice_id}")

    for notice_id, notice in sorted(notices.items()):
        if notice.get("request_id") not in requests:
            raise ValueError(f"notice {notice_id} references unknown request {notice.get('request_id')}")
    for authorization_id, authorization in sorted(authorizations.items()):
        if authorization.get("request_id") not in requests:
            raise ValueError(
                f"authorization {authorization_id} references unknown request {authorization.get('request_id')}"
            )
    for review_id, review in sorted(reviews.items()):
        if review.get("request_id") not in requests:
            raise ValueError(f"review {review_id} references unknown request {review.get('request_id')}")
    for appeal_id, appeal in sorted(appeals.items()):
        if appeal.get("request_id") not in requests:
            raise ValueError(f"appeal {appeal_id} references unknown request {appeal.get('request_id')}")
        if appeal.get("notice_id") not in notices:
            raise ValueError(f"appeal {appeal_id} references unknown notice {appeal.get('notice_id')}")

    known_senders = {p.get("subscription_org_identifier") for p in providers.values()}
    known_senders.add(plan_profile.get("isa06_sender_identifier"))
    for subscription_id, subscription in sorted(subscriptions.items()):
        if subscription.get("org_identifier") not in known_senders:
            raise ValueError(
                f"subscription {subscription_id} uses an org_identifier that is not a registered sending system"
            )

    if mode == "advance" and before:
        for key in (
            "members",
            "providers",
            "policies",
            "authorization_requests",
            "clinical_reviews",
            "authorizations",
            "decision_notices",
            "appeals",
        ):
            if before.get(key, {}) != after.get(key, {}):
                raise ValueError(f"advance may not rewrite committed history: /{key}")
        old_profile = dict(before.get("plan_profile") or {})
        new_profile = dict(after.get("plan_profile") or {})
        old_profile.pop("as_of_date", None)
        new_profile.pop("as_of_date", None)
        if old_profile != new_profile:
            raise ValueError("advance may not rewrite the plan profile identity")


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------


class PayerPriorAuthorizationDesk:
    """A regional health plan's prior-authorization and utilization-management desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # -- private helpers ---------------------------------------------------

    def _now(self) -> str:
        """Return the desk's current time."""
        return self.config.current_time

    def _now_dt(self) -> datetime:
        """Return the desk's current time as a datetime."""
        return _parse_dt(self.config.current_time)

    def _refuse(self, error: str, message: str, **extra) -> dict:
        """Build a controlled refusal payload."""
        payload = {"error": error, "message": message}
        payload.update(extra)
        return payload

    def _outcome(self, code: str, diagnostics: str, expression: Optional[List[str]] = None) -> dict:
        """Build a single-issue OperationOutcome refusal."""
        issue = {
            "severity": "error",
            "code": "structure",
            "details": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/operation-outcome", "code": code}]},
            "diagnostics": diagnostics,
        }
        if expression:
            issue["expression"] = expression
        return {
            "resourceType": "OperationOutcome",
            "issue": [issue],
            "error": code,
            "message": diagnostics,
        }

    def _plan_product(self, plan_id: str) -> Optional[PlanProduct]:
        """Resolve a plan product by id."""
        for product in self.config.plan_profile.plan_products:
            if product.plan_id == plan_id:
                return product
        return None

    def _reviewer(self, reviewer_id: str) -> Optional[Reviewer]:
        """Resolve a reviewer from either roster."""
        for roster in (
            self.config.plan_profile.medical_director_roster,
            self.config.plan_profile.clinical_reviewer_roster,
        ):
            for reviewer in roster:
                if reviewer.reviewer_id == reviewer_id:
                    return reviewer
        return None

    def _credentials(self, reviewer_id: str) -> str:
        """Return a reviewer's credentials, or an empty string."""
        reviewer = self._reviewer(reviewer_id)
        return reviewer.credentials if reviewer else ""

    def _next_pend_ref(self) -> str:
        """Allocate the next pend reference."""
        self.config.pend_counter += 1
        return f"PEND{self.config.pend_counter:04d}"

    def _next_notification_ref(self) -> str:
        """Allocate the next notification id."""
        self.config.notification_counter += 1
        return f"NTF-{self.config.notification_counter:05d}"

    def _requestor_org_identifier(self, request: AuthorizationRequest) -> Optional[str]:
        """Resolve the requestor's sending-system identifier."""
        candidates: List[str] = []
        if request.requestor.organization_npi:
            candidates.append(request.requestor.organization_npi)
        if request.requestor.npi:
            candidates.append(request.requestor.npi)
        if request.ordering_provider_npi:
            candidates.append(request.ordering_provider_npi)
        for npi in candidates:
            provider = self.config.providers.get(npi)
            if provider is not None and provider.subscription_org_identifier:
                return provider.subscription_org_identifier
        return None

    def _active_subscription(self, org_identifier: Optional[str]) -> Optional[Subscription]:
        """Return the active subscription for a sending system, if any."""
        if not org_identifier:
            return None
        for subscription_id in sorted(self.config.subscriptions):
            subscription = self.config.subscriptions[subscription_id]
            if subscription.org_identifier == org_identifier and subscription.status == "active":
                return subscription
        return None

    def _delivered_notification(self, request_id: str, subscription: Subscription) -> Optional[Notification]:
        """Return a delivered notification for a case, if any."""
        for notification in subscription.notifications:
            if notification.request_id == request_id and notification.delivery_status == "delivered":
                return notification
        return None

    def _has_pended_lines(self, request: AuthorizationRequest) -> bool:
        """Whether any line is still adjudicated A4."""
        return any((line.review_action_code in (None, "", "A4")) for line in request.service_lines)

    def _refresh_pended_flag(self, request: AuthorizationRequest) -> None:
        """Recompute whether a pended case still needs a delivered notification."""
        if not self._has_pended_lines(request):
            request.pended_requires_subscription = False
            return
        org_identifier = self._requestor_org_identifier(request)
        subscription = self._active_subscription(org_identifier)
        if subscription is None:
            request.pended_requires_subscription = True
            return
        request.pended_requires_subscription = self._delivered_notification(request.request_id, subscription) is None

    def _is_urgent(self, urgency: str) -> bool:
        """Whether an urgency value is expedited/urgent."""
        return urgency != "standard"

    def _initial_clock(self, plan_type: str, urgency: str, review_type: str) -> Dict[str, str]:
        """Derive the initial decision clock from plan type, urgency and review type."""
        if self._is_urgent(urgency):
            if plan_type == "medicare_advantage":
                return {"basis": "42 CFR 422.572 (expedited 72 hours)", "class": "expedited"}
            if plan_type == "medicaid_mco":
                return {"basis": "42 CFR 438.210(d)(2) (expedited 72 hours)", "class": "expedited"}
            if plan_type == "erisa_group_health":
                return {"basis": "29 CFR 2560.503-1(f)(2)(i) (urgent care 72 hours)", "class": "expedited"}
            return {"basis": "CMS-0057-F (72 hours expedited)", "class": "expedited"}
        if plan_type == "erisa_group_health" and review_type == "retrospective":
            return {"basis": "29 CFR 2560.503-1(f)(2)(iii)(B) (30 days post-service)", "class": "post_service_standard"}
        if plan_type == "erisa_group_health":
            return {
                "basis": "29 CFR 2560.503-1(f)(2)(iii)(A) (15 days pre-service standard)",
                "class": "pre_service_standard",
            }
        if plan_type == "medicare_advantage":
            return {"basis": "42 CFR 422.568 (7 calendar days standard)", "class": "standard"}
        if plan_type == "medicaid_mco":
            return {"basis": "42 CFR 438.210(d) (14 calendar days standard)", "class": "standard"}
        return {"basis": "CMS-0057-F (7 calendar days standard)", "class": "standard"}

    def _clock_hours(self, plan_type: str, clock_class: str) -> float:
        """Number of hours/days-equivalent of the initial decision period."""
        if clock_class == "expedited":
            return 72.0
        if clock_class == "post_service_standard":
            return 30.0 * 24
        if clock_class == "pre_service_standard":
            return 15.0 * 24
        if plan_type == "medicare_advantage":
            return 7.0 * 24
        if plan_type == "medicaid_mco":
            return 14.0 * 24
        return 7.0 * 24

    def _deadline_from_clock(self, received_at: str, plan_type: str, clock_class: str) -> str:
        """Compute the decision due timestamp."""
        hours = self._clock_hours(plan_type, clock_class)
        if clock_class in ("pre_service_standard", "post_service_standard") or plan_type in (
            "medicare_advantage",
            "medicaid_mco",
        ):
            return _add_hours(received_at, hours) if clock_class == "expedited" else _add_days(received_at, hours / 24.0)
        return _add_hours(received_at, hours)

    def _select_policy(
        self, request: AuthorizationRequest, service_code: str, effective_on: str
    ) -> Optional[MedicalPolicy]:
        """Select the policy in force for a service code under the case's plan type."""
        candidates: List[MedicalPolicy] = []
        for policy_id in sorted(self.config.policies):
            policy = self.config.policies[policy_id]
            if service_code not in policy.service_codes:
                continue
            if request.plan_type and policy.applies_to_plan_types and request.plan_type not in policy.applies_to_plan_types:
                continue
            if policy.effective_from and _safe_date(policy.effective_from) > _safe_date(effective_on):
                continue
            if policy.effective_to and _safe_date(policy.effective_to) < _safe_date(effective_on):
                continue
            candidates.append(policy)
        if not candidates:
            return None
        candidates.sort(key=lambda p: p.policy_id)
        candidates.sort(key=lambda p: _safe_date(p.effective_from), reverse=True)
        return candidates[0]

    def _elements_satisfied(
        self, policy: MedicalPolicy, supporting_info: List[SupportingInfo], supplemental: List[SupplementalInfo]
    ) -> Dict[str, List[str]]:
        """Split a policy's elements into met and failed identifiers."""
        evidence: List[str] = []
        for info in supporting_info:
            evidence.append(f"{info.category} {info.reference}".lower())
        for item in supplemental:
            evidence.append(str(item.reference).lower())
        met: List[str] = []
        failed: List[str] = []
        for element in policy.criteria_elements:
            needed = str(element.required_evidence).lower().strip()
            found = False
            if not needed:
                found = True
            else:
                for blob in evidence:
                    if needed in blob or (blob.strip() and blob.strip() in needed):
                        found = True
                        break
            (met if found else failed).append(element.element_id)
        return {"met": met, "failed": failed}

    def _mandatory_failed(self, policy: MedicalPolicy, failed_ids: List[str]) -> List[str]:
        """Mandatory element ids that were not satisfied."""
        return [
            element.element_id
            for element in policy.criteria_elements
            if element.mandatory and element.element_id in failed_ids
        ]

    def _recompute_status(self, request: AuthorizationRequest) -> str:
        """Aggregate the case status from its line adjudication states."""
        lines = request.service_lines
        if not lines:
            return request.status
        if any((line.review_action_code in (None, "", "A4")) for line in lines):
            if request.info_request is not None and request.info_request.tolled_to is None:
                return "pended"
            return "under_review"
        codes = {line.review_action_code for line in lines}
        certified = codes & set(CERTIFIED_ACTIONS)
        denied = "A3" in codes
        if denied and certified:
            return "certified_partial"
        if denied:
            return "not_certified"
        if codes == {"A1"}:
            return "certified"
        return "certified_partial"

    def _provider_type_code(self, npi: Optional[str]) -> str:
        """Return the X12 list 98 provider type code for an NPI."""
        provider = self.config.providers.get(npi) if npi else None
        if provider is not None and provider.entity_type == "organization":
            return "X3"
        return "P3"

    def _authorized_line(self, request: AuthorizationRequest, line: ServiceLine) -> AuthorizedLine:
        """Project one certified line into the authorization ledger."""
        detail = line.authorized_detail
        provider_npi = (detail.provider_npi if detail and detail.provider_npi else None) or (
            request.rendering_provider_npi or request.ordering_provider_npi
        )
        return AuthorizedLine(
            sequence=line.sequence,
            product_or_service=(detail.product_or_service if detail and detail.product_or_service else line.product_or_service),
            quantity=(detail.quantity if detail and detail.quantity else line.quantity),
            place_of_service=(detail.place_of_service if detail and detail.place_of_service else line.place_of_service),
            provider_npi=provider_npi or "",
            authorized_provider_type=self._provider_type_code(provider_npi),
        )

    def _authorization_conditions(self, request: AuthorizationRequest) -> List[str]:
        """Collect the conditions implied by the criteria applied to the case."""
        conditions: List[str] = []
        for review_id in sorted(self.config.clinical_reviews):
            review = self.config.clinical_reviews[review_id]
            if review.request_id != request.request_id:
                continue
            for applied in review.criteria_applied:
                policy = self.config.policies.get(applied.policy_id)
                if policy is None:
                    continue
                if policy.criteria_type == "site_of_care" and "site_of_care" not in conditions:
                    conditions.append("site_of_care")
                if policy.criteria_type == "quantity_limit" and "quantity_limit" not in conditions:
                    conditions.append("quantity_limit")
                if policy.criteria_type == "step_therapy" and "step_therapy_completed" not in conditions:
                    conditions.append("step_therapy_completed")
        return conditions

    def _ensure_authorization(
        self, request: AuthorizationRequest, review_id: str, lines: List[ServiceLine], at: str
    ) -> Authorization:
        """Create or extend the certification for the given certified lines."""
        existing = self.config.authorizations.get(request.authorization_id or "")
        if existing is not None and existing.status == "active":
            have = {line.sequence for line in existing.authorized_lines}
            for line in lines:
                if line.sequence in have:
                    continue
                existing.authorized_lines.append(self._authorized_line(request, line))
            return existing

        self.config.authorization_counter += 1
        number = self.config.authorization_counter
        authorization_number = f"AUTH{number:04d}"
        authorization_id = f"AUTH-{number:04d}"
        start = request.requested_service_period.start or _safe_date(at)
        end = request.requested_service_period.end or _add_days_date(start, 90)
        citations: List[str] = []
        for review_id_ in sorted(self.config.clinical_reviews):
            review = self.config.clinical_reviews[review_id_]
            if review.request_id != request.request_id:
                continue
            for applied in review.criteria_applied:
                policy = self.config.policies.get(applied.policy_id)
                if policy is not None:
                    for citation in policy.citations:
                        if citation not in citations:
                            citations.append(citation)
        if not citations:
            citations.append(f"Plan Medical Policy Set {self.config.plan_profile.medical_policy_set_version}")
        authorization = Authorization(
            authorization_id=authorization_id,
            authorization_number=authorization_number,
            request_id=request.request_id,
            member_id=request.member_id,
            plan_id=request.plan_id,
            issue_date=_safe_date(at),
            validity_period=Period(start=start, end=end),
            authorized_lines=[self._authorized_line(request, line) for line in lines],
            conditions=self._authorization_conditions(request),
            status="active",
            created_by_review_id=review_id,
            citations=citations,
        )
        self.config.authorizations[authorization_id] = authorization
        request.authorization_id = authorization_id
        return authorization

    def _stamp_certified_lines(
        self, authorization: Authorization, lines: List[ServiceLine]
    ) -> None:
        """Write the certification number, issue date and period onto certified lines."""
        for line in lines:
            line.review_action_number = authorization.authorization_number
            line.authorization_issue_date = authorization.issue_date
            line.authorization_period = authorization.validity_period

    def _decision_anchor(self, request: AuthorizationRequest) -> str:
        """Return the anchor from which the decision clock is measured."""
        if request.info_request is not None and request.info_request.tolled_to:
            return request.info_request.tolled_to
        return request.received_at

    # -- response bundle projection ---------------------------------------

    def _authorized_detail_extensions(self, line: ServiceLine) -> List[FhirExtension]:
        """Build the itemAuthorizedDetail nested extensions for a line."""
        detail = line.authorized_detail
        if detail is None:
            return []
        nested: List[FhirExtension] = []
        if detail.product_or_service:
            nested.append(
                FhirExtension(
                    url="productOrServiceCode",
                    valueCodeableConcept=FhirCodeableConcept(
                        coding=[
                            FhirCoding(
                                system=X12_1365_SYSTEM,
                                code=detail.product_or_service,
                                display=SERVICE_CODE_DISPLAY.get(detail.product_or_service, detail.product_or_service),
                            )
                        ]
                    ),
                )
            )
        if detail.quantity:
            nested.append(FhirExtension(url="quantity", valueQuantity=Quantity(value=detail.quantity)))
        if detail.unit_price is not None:
            nested.append(FhirExtension(url="unitPrice", valueMoney=detail.unit_price))
        return nested

    def _response_item(self, request: AuthorizationRequest, line: ServiceLine) -> ClaimResponseItem:
        """Project one service line into a ClaimResponse item."""
        extensions: List[FhirExtension] = []
        if line.review_action_code in (None, "", "A4") and line.review_action_number:
            extensions.append(FhirExtension(url=ADMIN_REFERENCE_URL, valueString=line.review_action_number))
        extensions.append(
            FhirExtension(
                url=ITEM_REQUESTED_SERVICE_DATE_URL,
                valuePeriod=Period(
                    start=request.requested_service_period.start, end=request.requested_service_period.end
                ),
            )
        )
        if line.authorization_issue_date:
            extensions.append(FhirExtension(url=ITEM_PREAUTH_ISSUE_DATE_URL, valueDate=line.authorization_issue_date))
        if line.authorization_period is not None:
            extensions.append(FhirExtension(url=ITEM_PREAUTH_PERIOD_URL, valuePeriod=line.authorization_period))
        if line.authorized_detail is not None:
            extensions.append(
                FhirExtension(
                    url=ITEM_AUTHORIZED_DETAIL_URL,
                    extension=self._authorized_detail_extensions(line),
                )
            )
            provider_npi = line.authorized_detail.provider_npi or request.rendering_provider_npi or request.ordering_provider_npi
            extensions.append(
                FhirExtension(
                    url=ITEM_AUTHORIZED_PROVIDER_URL,
                    extension=[
                        FhirExtension(
                            url="provider",
                            valueReference=FhirReference(reference=f"Practitioner/{provider_npi or ''}"),
                        ),
                        FhirExtension(
                            url=AUTHORIZED_PROVIDER_TYPE_URL,
                            valueCodeableConcept=FhirCodeableConcept(
                                coding=[
                                    FhirCoding(
                                        system=PROVIDER_TYPE_SYSTEM,
                                        code=self._provider_type_code(provider_npi),
                                    )
                                ]
                            ),
                        ),
                    ],
                )
            )
        code = line.review_action_code or "A4"
        review_action_children: List[FhirExtension] = []
        if code in CERTIFIED_ACTIONS and line.review_action_number:
            review_action_children.append(FhirExtension(url="number", valueString=line.review_action_number))
        review_action_children.append(
            FhirExtension(
                url=REVIEW_ACTION_CODE_URL,
                valueCodeableConcept=FhirCodeableConcept(
                    coding=[
                        FhirCoding(
                            system=REVIEW_ACTION_SYSTEM,
                            code=code,
                            display=REVIEW_ACTION_DISPLAY.get(code, code),
                        )
                    ]
                ),
            )
        )
        adjudication = ClaimAdjudication(
            extension=[FhirExtension(url=REVIEW_ACTION_URL, extension=review_action_children)],
            category=FhirCodeableConcept(
                coding=[FhirCoding(system=ADJUDICATION_SYSTEM, code=line.adjudication_category or "submitted")]
            ),
        )
        return ClaimResponseItem(
            extension=extensions, itemSequence=line.sequence, adjudication=[adjudication]
        )

    def _response_add_item(self, line: ServiceLine) -> ClaimResponseAddItem:
        """Project a modified certification line into a ClaimResponse addItem."""
        adjudication = ClaimAdjudication(
            extension=[
                FhirExtension(
                    url=REVIEW_ACTION_URL,
                    extension=[
                        FhirExtension(
                            url=REVIEW_ACTION_CODE_URL,
                            valueCodeableConcept=FhirCodeableConcept(
                                coding=[
                                    FhirCoding(
                                        system=REVIEW_ACTION_SYSTEM,
                                        code="A1",
                                        display=REVIEW_ACTION_DISPLAY.get("A1", "Certified in total"),
                                    )
                                ]
                            ),
                        )
                    ],
                )
            ],
            category=FhirCodeableConcept(
                coding=[FhirCoding(system=ADJUDICATION_SYSTEM, code="authorized")]
            ),
        )
        return ClaimResponseAddItem(
            itemSequence=[line.sequence],
            extension=[
                FhirExtension(url=ITEM_AUTHORIZED_DETAIL_URL, extension=self._authorized_detail_extensions(line))
            ],
            adjudication=[adjudication],
        )

    def _build_response_bundle(
        self,
        request: AuthorizationRequest,
        outcome: str = "complete",
        errors: Optional[List[ClaimResponseError]] = None,
        warnings: Optional[List[str]] = None,
        recommendation: Optional[str] = None,
    ) -> ResponseBundle:
        """Project the case into a PAS response Bundle."""
        items = [self._response_item(request, line) for line in request.service_lines]
        add_items = [
            self._response_add_item(line)
            for line in request.service_lines
            if line.review_action_code == "A6" and line.authorized_detail is not None
        ]
        notes: List[ClaimResponseProcessNote] = []
        note_number = 0
        for line in sorted(request.service_lines, key=lambda item: item.sequence):
            if line.review_action_code != "A3":
                continue
            note_number += 1
            reason = line.denial_reason_code or "not_medically_necessary_per_policy"
            rationale = line.denial_rationale or "criteria not met"
            notes.append(
                ClaimResponseProcessNote(
                    number=note_number,
                    type="display",
                    text=(
                        f"Line {line.sequence} not certified: {reason}. {rationale} "
                        "A specific reason for this denial is provided per CMS-0057-F and "
                        "29 CFR 2560.503-1(g)(1)(i)."
                    ),
                )
            )
        authorization = self.config.authorizations.get(request.authorization_id or "")
        resource = ClaimResponseResource(
            resourceType="ClaimResponse",
            id=f"{request.claim_id or request.request_id}Response",
            meta=FhirMeta(profile=[CLAIMRESPONSE_PROFILE]),
            identifier=[
                FhirIdentifier(
                    system=TRACE_NUMBER_SYSTEM,
                    value=request.payer_trace_number,
                    assigner=IdentifierAssigner(
                        identifier=AssignedIdentifier(
                            system="http://example.org/USER_ASSIGNED",
                            value=self.config.plan_profile.isa06_sender_identifier,
                        )
                    ),
                )
            ],
            status="active",
            type=FhirCodeableConcept(
                coding=[FhirCoding(system="http://terminology.hl7.org/CodeSystem/claim-type", code=request.claim_type)]
            ),
            use="preauthorization",
            patient=FhirReference(reference=f"Patient/{request.member_id}"),
            created=request.received_at,
            insurer=FhirReference(reference=f"Organization/{self.config.plan_profile.payer_id}"),
            requestor=FhirReference(reference=f"Practitioner/{request.requestor.npi}"),
            request=FhirReference(reference=f"Claim/{request.claim_id}"),
            outcome=outcome,
            item=items,
            addItem=add_items,
            processNote=notes,
            error=errors or [],
        )
        elapsed: Optional[float] = None
        if request.decided_at:
            elapsed = round((_parse_dt(request.decided_at) - _parse_dt(self._decision_anchor(request))).total_seconds() / 3600.0, 2)
        desk = BundleDesk(
            request_id=request.request_id,
            status=request.status,
            decision_due_at=request.decision_due_at,
            clock_basis=request.clock_basis,
            decided_at=request.decided_at,
            authorization_number=authorization.authorization_number if authorization else None,
            elapsed_hours=elapsed,
            within_timeframe=self._within_timeframe(request),
            pended_requires_subscription=request.pended_requires_subscription,
            required_action=self._required_action(request),
            recommendation=recommendation,
            review_level=request.review_level,
            reviewer_id=request.assigned_reviewer_id,
            warnings=warnings or [],
        )
        return ResponseBundle(
            resourceType="Bundle",
            id=f"{request.request_id}-Response",
            meta=FhirMeta(profile=[PAS_BUNDLE_PROFILE]),
            language="en",
            identifier=FhirIdentifier(
                system=request.transaction_identifier.system or SUBMITTER_TRANSACTION_SYSTEM,
                value=request.transaction_identifier.value,
            ),
            type="collection",
            timestamp=request.received_at,
            entry=[
                BundleEntry(
                    fullUrl=f"http://example.org/fhir/ClaimResponse/{request.claim_id or request.request_id}",
                    resource=resource,
                )
            ],
            desk=desk,
        )

    def _within_timeframe(self, request: AuthorizationRequest) -> Optional[bool]:
        """Whether the case was decided inside its clock."""
        if not request.decided_at or not request.decision_due_at:
            return None
        return _parse_dt(request.decided_at) <= _parse_dt(request.decision_due_at)

    def _required_action(self, request: AuthorizationRequest) -> Optional[str]:
        """State the next action needed to close a pended case."""
        if not request.pended_requires_subscription:
            return None
        org_identifier = self._requestor_org_identifier(request) or "unknown"
        return (
            f"create_subscription for org-identifier={org_identifier}, then deliver_authorization_notification"
        )

    # -- request summaries -------------------------------------------------

    def _request_summary(self, request: AuthorizationRequest) -> dict:
        """Build a queue summary for one case."""
        due = _try_parse_dt(request.decision_due_at)
        hours_remaining: Optional[float] = None
        if due is not None:
            hours_remaining = round((due - self._now_dt()).total_seconds() / 3600.0, 1)
        return {
            "request_id": request.request_id,
            "member_id": request.member_id,
            "plan_id": request.plan_id,
            "plan_type": request.plan_type,
            "urgency": request.urgency,
            "review_type": request.review_type,
            "status": request.status,
            "assigned_reviewer_id": request.assigned_reviewer_id,
            "received_at": request.received_at,
            "decision_due_at": request.decision_due_at,
            "clock_basis": request.clock_basis,
            "hours_remaining": hours_remaining,
            "pended_requires_subscription": request.pended_requires_subscription,
        }

    def _case_detail(self, request: AuthorizationRequest, include_bundle: bool) -> dict:
        """Build the full case view."""
        member = self.config.members.get(request.member_id)
        reviews = [
            self.config.clinical_reviews[review_id]
            for review_id in sorted(self.config.clinical_reviews)
            if self.config.clinical_reviews[review_id].request_id == request.request_id
        ]
        notices = [
            self.config.decision_notices[notice_id]
            for notice_id in request.notice_ids
            if notice_id in self.config.decision_notices
        ]
        appeals = [
            self.config.appeals[appeal_id]
            for appeal_id in sorted(self.config.appeals)
            if self.config.appeals[appeal_id].request_id == request.request_id
        ]
        deliveries: List[dict] = []
        for subscription_id in sorted(self.config.subscriptions):
            subscription = self.config.subscriptions[subscription_id]
            for notification in subscription.notifications:
                if notification.request_id != request.request_id:
                    continue
                entry = notification.model_dump()
                entry["subscription_id"] = subscription.subscription_id
                deliveries.append(entry)
        authorization = self.config.authorizations.get(request.authorization_id or "")
        detail = {
            "request_id": request.request_id,
            "claim_id": request.claim_id,
            "transaction_identifier": request.transaction_identifier.model_dump(),
            "payer_trace_number": request.payer_trace_number,
            "member_id": request.member_id,
            "coverage": {
                "coverage_id": request.coverage_id,
                "plan_id": request.plan_id,
                "plan_type": request.plan_type,
                "network_status": member.coverage.network_status if member else None,
            },
            "requestor": {
                "npi": request.requestor.npi,
                "organization_npi": request.requestor.organization_npi,
                "practitioner_role": request.requestor.practitioner_role,
                "ordering_provider_npi": request.ordering_provider_npi,
                "rendering_provider_npi": request.rendering_provider_npi,
            },
            "review_type": request.review_type,
            "claim_type": request.claim_type,
            "urgency": request.urgency,
            "place_of_service": request.place_of_service,
            "received_at": request.received_at,
            "submission_channel": request.submission_channel,
            "status": request.status,
            "review_level": request.review_level,
            "assigned_reviewer_id": request.assigned_reviewer_id,
            "clock": {
                "decision_due_at": request.decision_due_at,
                "basis": request.clock_basis,
                "tolled": request.info_request is not None and request.info_request.tolled_to is None,
                "extension_used": request.extension_used,
                "extension_notice_sent_at": request.extension_notice_sent_at,
                "info_request": request.info_request.model_dump() if request.info_request else None,
            },
            "diagnosis_codes": list(request.diagnosis_codes),
            "service_lines": [line.model_dump() for line in request.service_lines],
            "supporting_info": [info.model_dump() for info in request.supporting_info],
            "supplemental_information": [item.model_dump() for item in request.supplemental_information],
            "clinical_reviews": [review.model_dump() for review in reviews],
            "authorization_id": request.authorization_id,
            "authorization": authorization.model_dump() if authorization else None,
            "notices": [notice.model_dump() for notice in notices],
            "appeals": [appeal.model_dump() for appeal in appeals],
            "assignments": [assignment.model_dump() for assignment in request.assignments],
            "change_history": [change.model_dump() for change in request.change_history],
            "subscription_required": request.pended_requires_subscription,
            "deliveries": deliveries,
            "decided_at": request.decided_at,
            "deadlines": self._deadlines_for_subject(request.request_id),
            "citations": self._case_citations(request),
        }
        if include_bundle:
            detail["response_bundle"] = self._build_response_bundle(request).model_dump()
        return detail

    def _case_citations(self, request: AuthorizationRequest) -> List[str]:
        """Collect the citations attached to a case."""
        citations = ["HL7 Da Vinci PAS IG v2.2.1"]
        if request.clock_basis:
            citations.append(request.clock_basis)
        return citations

    def _deadlines_for_subject(self, subject_id: str) -> List[dict]:
        """Return the deadline rows for a single subject."""
        return [row for row in self._all_deadlines() if row["subject_id"] == subject_id]

    # -- deadlines ---------------------------------------------------------

    def _deadline_status(self, due_at: str, now: datetime, met_at: Optional[str] = None) -> Dict[str, object]:
        """Evaluate a deadline against the desk clock."""
        due = _try_parse_dt(due_at)
        if due is None:
            return {"status": "upcoming", "days_late": 0.0, "hours_late": 0.0}
        if met_at:
            met = _try_parse_dt(met_at)
            if met is not None:
                if met <= due:
                    return {"status": "met", "days_late": 0.0, "hours_late": 0.0}
                late = met - due
                return {
                    "status": "missed",
                    "days_late": float(late.days),
                    "hours_late": round(late.total_seconds() / 3600.0, 1),
                }
        remaining = (due - now).total_seconds() / 3600.0
        if remaining < 0:
            late = now - due
            return {
                "status": "missed",
                "days_late": float(late.days),
                "hours_late": round(late.total_seconds() / 3600.0, 1),
            }
        if remaining <= 24.0:
            return {"status": "at_risk", "days_late": 0.0, "hours_late": 0.0}
        if remaining <= 72.0:
            return {"status": "due_soon", "days_late": 0.0, "hours_late": 0.0}
        return {"status": "upcoming", "days_late": 0.0, "hours_late": 0.0}

    def _missed_exposure(self, request: Optional[AuthorizationRequest]) -> str:
        """Return the exposure created by a missed decision clock."""
        if request is None:
            return "compliance_violation"
        if request.plan_type in GROUP_HEALTH_PLAN_TYPES:
            return "deemed_exhaustion"
        if self._is_urgent(request.urgency):
            return "expedited_approval"
        return "compliance_violation"

    def _all_deadlines(self) -> List[dict]:
        """Recompute every dated obligation from current state."""
        now = self._now_dt()
        rows: List[dict] = []
        for request_id in sorted(self.config.authorization_requests):
            request = self.config.authorization_requests[request_id]
            decided = request.decided_at
            if request.status in TERMINAL_ACTIONS and request.status == "cancelled":
                decided = decided or self._now()
            evaluation = self._deadline_status(request.decision_due_at, now, decided)
            rows.append(
                {
                    "kind": "initial_decision",
                    "subject_type": "authorization_request",
                    "subject_id": request_id,
                    "due_at": request.decision_due_at,
                    "basis": request.clock_basis,
                    "exposure": (
                        "none" if evaluation["status"] == "met" else self._missed_exposure(request)
                    ),
                    "days_late": evaluation["days_late"],
                    "hours_late": evaluation["hours_late"],
                    "status": evaluation["status"],
                }
            )
            info = request.info_request
            if info is not None:
                send_deadline = (
                    _add_hours(request.received_at, 24)
                    if self._is_urgent(request.urgency)
                    else _add_days(request.received_at, 5)
                )
                evaluation = self._deadline_status(send_deadline, now, info.requested_at)
                rows.append(
                    {
                        "kind": "info_request_notice",
                        "subject_type": "authorization_request",
                        "subject_id": request_id,
                        "due_at": send_deadline,
                        "basis": "29 CFR 2560.503-1(c)(1)(i)/(f)(2)(i)",
                        "exposure": "none" if evaluation["status"] == "met" else "compliance_violation",
                        "days_late": evaluation["days_late"],
                        "hours_late": evaluation["hours_late"],
                        "status": evaluation["status"],
                    }
                )
            if request.extension_used:
                evaluation = self._deadline_status(
                    request.decision_due_at, now, request.extension_notice_sent_at
                )
                rows.append(
                    {
                        "kind": "extension_notice",
                        "subject_type": "authorization_request",
                        "subject_id": request_id,
                        "due_at": request.decision_due_at,
                        "basis": "29 CFR 2560.503-1(f)(2)(iii)(A)",
                        "exposure": "none" if evaluation["status"] == "met" else "compliance_violation",
                        "days_late": evaluation["days_late"],
                        "hours_late": evaluation["hours_late"],
                        "status": evaluation["status"],
                    }
                )
            adverse_lines = [line for line in request.service_lines if line.review_action_code == "A3"]
            if adverse_lines:
                adverse_notice = None
                for notice_id in request.notice_ids:
                    notice = self.config.decision_notices.get(notice_id)
                    if notice is not None and notice.notice_type in ADVERSE_NOTICE_TYPES:
                        adverse_notice = notice
                        break
                evaluation = self._deadline_status(
                    request.decision_due_at,
                    now,
                    adverse_notice.issued_at if adverse_notice else None,
                )
                if adverse_notice is None and evaluation["status"] != "missed":
                    evaluation["status"] = "at_risk"
                rows.append(
                    {
                        "kind": "adverse_notice_delivery",
                        "subject_type": "authorization_request",
                        "subject_id": request_id,
                        "due_at": request.decision_due_at,
                        "basis": "29 CFR 2560.503-1(g)(1)",
                        "exposure": "none" if evaluation["status"] == "met" else "deemed_exhaustion",
                        "days_late": evaluation["days_late"],
                        "hours_late": evaluation["hours_late"],
                        "status": evaluation["status"],
                    }
                )
            for notice_id in request.notice_ids:
                notice = self.config.decision_notices.get(notice_id)
                if notice is None or not notice.oral_notification_at:
                    continue
                due = _add_days(notice.oral_notification_at, 3)
                evaluation = self._deadline_status(due, now, notice.delivered_at)
                rows.append(
                    {
                        "kind": "written_after_oral_notice",
                        "subject_type": "authorization_request",
                        "subject_id": request_id,
                        "due_at": due,
                        "basis": "29 CFR 2560.503-1(g)(2)",
                        "exposure": "none" if evaluation["status"] == "met" else "deemed_exhaustion",
                        "days_late": evaluation["days_late"],
                        "hours_late": evaluation["hours_late"],
                        "status": evaluation["status"],
                    }
                )
            if self._has_pended_lines(request):
                org_identifier = self._requestor_org_identifier(request)
                subscription = self._active_subscription(org_identifier)
                delivered = (
                    self._delivered_notification(request_id, subscription) if subscription is not None else None
                )
                if delivered is not None:
                    evaluation = {
                        "status": "met",
                        "days_late": 0.0,
                        "hours_late": 0.0,
                    }
                    due_at = delivered.delivered_at or delivered.sent_at
                else:
                    due_at = (
                        _add_hours(info.requested_at, 24)
                        if info is not None and info.requested_at
                        else request.decision_due_at
                    )
                    evaluation = self._deadline_status(due_at, now, None)
                rows.append(
                    {
                        "kind": "notification_delivery",
                        "subject_type": "subscription" if subscription is not None else "authorization_request",
                        "subject_id": subscription.subscription_id if subscription is not None else request_id,
                        "due_at": due_at,
                        "basis": "PAS IG §spec-51/§spec-54",
                        "exposure": "none" if evaluation["status"] == "met" else "pended_result_undelivered",
                        "days_late": evaluation["days_late"],
                        "hours_late": evaluation["hours_late"],
                        "status": evaluation["status"],
                    }
                )
        for appeal_id in sorted(self.config.appeals):
            appeal = self.config.appeals[appeal_id]
            request = self.config.authorization_requests.get(appeal.request_id)
            evaluation = self._deadline_status(appeal.decision_due_at, now, appeal.decision_at)
            rows.append(
                {
                    "kind": "appeal_decision",
                    "subject_type": "appeal",
                    "subject_id": appeal_id,
                    "due_at": appeal.decision_due_at,
                    "basis": appeal.clock_basis,
                    "exposure": "none" if evaluation["status"] == "met" else "deemed_exhaustion",
                    "days_late": evaluation["days_late"],
                    "hours_late": evaluation["hours_late"],
                    "status": evaluation["status"],
                }
            )
            external = appeal.external_review
            if external is not None and external.request_window_end:
                evaluation = self._deadline_status(external.request_window_end, now, external.requested_at)
                rows.append(
                    {
                        "kind": "external_review_request_window",
                        "subject_type": "appeal",
                        "subject_id": appeal_id,
                        "due_at": external.request_window_end,
                        "basis": "45 CFR 147.136(d)",
                        "exposure": "none" if evaluation["status"] == "met" else "external_review_right_lost",
                        "days_late": evaluation["days_late"],
                        "hours_late": evaluation["hours_late"],
                        "status": evaluation["status"],
                    }
                )
            if external is not None and external.determination_due_at and external.outcome == "pending":
                evaluation = self._deadline_status(external.determination_due_at, now, external.determination_at)
                rows.append(
                    {
                        "kind": "external_review_decision",
                        "subject_type": "appeal",
                        "subject_id": appeal_id,
                        "due_at": external.determination_due_at,
                        "basis": "45 CFR 147.136(d)",
                        "exposure": "none" if evaluation["status"] == "met" else "compliance_violation",
                        "days_late": evaluation["days_late"],
                        "hours_late": evaluation["hours_late"],
                        "status": evaluation["status"],
                    }
                )
        return rows

    def _sorted_deadlines(self) -> List[dict]:
        """Return every deadline, sorted and assigned deterministic row ids."""
        rows = self._all_deadlines()
        rows.sort(key=lambda row: (str(row["due_at"]), row["kind"], row["subject_type"], row["subject_id"]))
        for index, row in enumerate(rows, start=1):
            row["deadline_id"] = f"DL-{index:06d}"
        return rows

    # ------------------------------------------------------------------
    # 1. Discovery and verification
    # ------------------------------------------------------------------

    @tool
    def get_plan_profile(self) -> dict:
        """Return the desk's plan profile, products, rosters and extension policy.

        Returns:
            Dictionary with the plan profile: payer identity, plan products with
            plan_type/state/external_review_process, the medical-policy set
            version, the medical-director roster, the extension policy and the
            as_of_date all clocks are computed against.
        """
        return self.config.plan_profile.model_dump()

    @tool
    def get_reference_data(self, table: Optional[str] = None, filter: Optional[str] = None) -> dict:
        """Return the shipped reference tables used to resolve every enum.

        Args:
            table: Table name to return; None returns every shipped table.
            filter: Optional case-insensitive value filter applied to the rows.

        Returns:
            Dictionary with the requested table rows and the list of tables
            available, or a refusal when the table is not shipped.
        """
        if table is None:
            tables = {name: REFERENCE_TABLES[name] for name in TABLE_NAMES}
            if filter:
                needle = filter.lower()
                tables = {
                    name: [row for row in rows if any(needle in str(value).lower() for value in row.values())]
                    for name, rows in tables.items()
                }
            return {"tables": tables, "tables_available": TABLE_NAMES}
        if table not in REFERENCE_TABLES:
            return self._refuse(
                "unknown_table", "The requested reference table is not shipped by this desk."
            )
        rows = list(REFERENCE_TABLES[table])
        if filter:
            needle = filter.lower()
            rows = [row for row in rows if any(needle in str(value).lower() for value in row.values())]
        return {"table": table, "rows": rows, "tables_available": TABLE_NAMES}

    @tool
    def search_members(
        self,
        member_id: Optional[str] = None,
        name: Optional[str] = None,
        birth_date: Optional[str] = None,
        plan_id: Optional[str] = None,
        limit: int = 25,
    ) -> dict:
        """Find the member_id that every request and inquiry must carry.

        Args:
            member_id: Exact member identifier.
            name: Family and/or given name match.
            birth_date: Date of birth YYYY-MM-DD.
            plan_id: Restrict to members covered under this plan product.
            limit: Maximum summaries returned.

        Returns:
            Dictionary with member summaries (member_id, name, birth_date,
            coverage plan/plan_type/network_status) and the total matched, or a
            refusal when no identifier is supplied.
        """
        if not any([member_id, name, birth_date, plan_id]):
            return self._refuse(
                "invalid_search",
                "At least one of member_id, name, birth_date or plan_id is required.",
            )
        if limit is None or limit <= 0:
            limit = 25
        results: List[dict] = []
        for current_id in sorted(self.config.members):
            member = self.config.members[current_id]
            if member_id and member.member_id != member_id:
                continue
            if birth_date and member.birth_date != birth_date:
                continue
            if plan_id and member.coverage.plan_id != plan_id:
                continue
            if name:
                blob = f"{member.name.family} {' '.join(member.name.given)}".lower()
                if name.lower() not in blob:
                    continue
            results.append(
                {
                    "member_id": member.member_id,
                    "name": member.name.model_dump(),
                    "birth_date": member.birth_date,
                    "gender": member.gender,
                    "coverage": {
                        "coverage_id": member.coverage.coverage_id,
                        "plan_id": member.coverage.plan_id,
                        "plan_type": member.coverage.plan_type,
                        "network_status": member.coverage.network_status,
                        "effective_date": member.coverage.effective_date,
                        "termination_date": member.coverage.termination_date,
                    },
                    "state": member.state,
                    "special_handling": list(member.special_handling),
                }
            )
        return {"members": results[:limit], "total": len(results)}

    @tool
    def get_member(self, member_id: Optional[str] = None) -> dict:
        """Return one member with coverage, accumulators, COB and special handling.

        Args:
            member_id: Member identifier from search_members or a case.

        Returns:
            The full member record, or a refusal when the identifier is unknown.
        """
        if not member_id:
            return self._refuse("member_not_found", "No member matches the supplied member_id.")
        member = self.config.members.get(member_id)
        if member is None:
            return self._refuse("member_not_found", "No member matches the supplied member_id.")
        return member.model_dump()

    @tool
    def search_providers(
        self,
        npi: Optional[str] = None,
        name: Optional[str] = None,
        taxonomy: Optional[str] = None,
        network_status: Optional[str] = None,
        limit: int = 25,
    ) -> dict:
        """Verify a requestor/ordering/rendering NPI and its PAS subscription status.

        Args:
            npi: Ten-digit NPI to look up.
            name: Practitioner or organization name match.
            taxonomy: Specialty/taxonomy filter.
            network_status: in_network, participating_with_conditions or out_of_network.
            limit: Maximum records returned.

        Returns:
            Dictionary with provider records including any active subscription
            summary, or a refusal for a malformed NPI or an empty result set.
        """
        if npi is not None:
            if not (isinstance(npi, str) and len(npi) == 10 and npi.isdigit()):
                return self._refuse("invalid_npi", "An NPI must be exactly ten digits.")
        if limit is None or limit <= 0:
            limit = 25
        results: List[dict] = []
        for current_npi in sorted(self.config.providers):
            provider = self.config.providers[current_npi]
            if npi and provider.npi != npi:
                continue
            if taxonomy and taxonomy.lower() not in provider.taxonomy.lower():
                continue
            if network_status and provider.network_status != network_status:
                continue
            if name:
                blob = f"{provider.name.family} {' '.join(provider.name.given)}".lower()
                if name.lower() not in blob:
                    continue
            subscription = self._active_subscription(provider.subscription_org_identifier)
            summary = None
            if subscription is not None:
                summary = {
                    "subscription_id": subscription.subscription_id,
                    "status": subscription.status,
                    "endpoint": subscription.endpoint,
                    "org_identifier": subscription.org_identifier,
                }
            record = provider.model_dump()
            record["subscription"] = summary
            results.append(record)
        if not results:
            return self._refuse("provider_not_found", "No provider matches the supplied search criteria.")
        return {"providers": results[:limit], "total": len(results)}

    @tool
    def search_medical_policy(
        self,
        service_code: Optional[str] = None,
        plan_type: Optional[str] = None,
        criteria_type: Optional[str] = None,
        effective_on: Optional[str] = None,
        limit: int = 20,
    ) -> dict:
        """Find the criterion that governs a requested service code.

        Args:
            service_code: HCPCS/CPT code to find criteria for.
            plan_type: Restrict to criteria applying to this plan type.
            criteria_type: Restrict to one criteria type.
            effective_on: Date used to select the policy version in force.
            limit: Maximum policies returned.

        Returns:
            Dictionary with matching policies carrying criteria_elements,
            auto_certifiable, expedited_capable and the version in force on
            effective_on, or a refusal for a code outside the shipped value set.
        """
        if service_code is not None and service_code not in SHIPPED_SERVICE_CODES:
            covered = any(
                service_code in self.config.policies[policy_id].service_codes
                for policy_id in sorted(self.config.policies)
            )
            if not covered:
                return self._refuse(
                    "unknown_service_code", "The service code is not in the shipped service_code value set."
                )
        if limit is None or limit <= 0:
            limit = 20
        on_date = _safe_date(effective_on) if effective_on else _safe_date(self.config.plan_profile.as_of_date)
        results: List[dict] = []
        for policy_id in sorted(self.config.policies):
            policy = self.config.policies[policy_id]
            if service_code and service_code not in policy.service_codes:
                continue
            if plan_type and plan_type not in policy.applies_to_plan_types:
                continue
            if criteria_type and policy.criteria_type != criteria_type:
                continue
            if effective_on:
                if policy.effective_from and _safe_date(policy.effective_from) > on_date:
                    continue
                if policy.effective_to and _safe_date(policy.effective_to) < on_date:
                    continue
            results.append(policy.model_dump())
        return {"policies": results[:limit], "total": len(results), "effective_on": on_date}

    # ------------------------------------------------------------------
    # 2. Intake
    # ------------------------------------------------------------------

    @tool
    def submit_prior_authorization(
        self,
        member_id: Optional[str] = None,
        coverage_id: Optional[str] = None,
        requestor_npi: Optional[str] = None,
        ordering_provider_npi: Optional[str] = None,
        rendering_provider_npi: Optional[str] = None,
        claim_type: str = "professional",
        review_type: str = "pre_service",
        urgency: str = "standard",
        place_of_service: Optional[str] = None,
        requested_service_period: Optional[dict] = None,
        admission_date: Optional[str] = None,
        discharge_date: Optional[str] = None,
        diagnosis_codes: Optional[list] = None,
        service_lines: Optional[list] = None,
        supporting_info: Optional[list] = None,
        transaction_identifier: Optional[dict] = None,
        submission_channel: str = "pas_submit",
        received_at: Optional[str] = None,
    ) -> dict:
        """Accept a PAS Claim/$submit request, derive the clock and adjudicate it.

        Args:
            member_id: Case subject from search_members/get_member.
            coverage_id: Coverage to adjudicate under, from get_member.
            requestor_npi: Requesting practitioner NPI.
            ordering_provider_npi: Ordering practitioner NPI.
            rendering_provider_npi: Performing practitioner NPI when proposed.
            claim_type: professional or institutional.
            review_type: pre_service, admission, concurrent, retrospective,
                referral or pharmacy.
            urgency: standard or expedited; fixed at receipt.
            place_of_service: CMS place-of-service code.
            requested_service_period: {start, end} requested service window.
            admission_date: Inpatient admission date when applicable.
            discharge_date: Inpatient discharge date when applicable.
            diagnosis_codes: ICD-10-CM codes referenced by the lines.
            service_lines: Claim.item set with unique sequence, product_or_service,
                quantity, service_date, place_of_service and diagnosis_sequence.
            supporting_info: {sequence, category, reference} attachments.
            transaction_identifier: {system, value} submitter transaction identifier.
            submission_channel: pas_submit, portal, fax, mail or phone.
            received_at: Clock anchor; defaults to the desk's current time.

        Returns:
            The PAS response Bundle. An auto-certifiable case returns outcome
            complete with each item A1 and a certification number in the
            adjudication extension; otherwise the items are returned A4 with an
            administrationReferenceNumber and the case is queued as under_review.
            Structural refusals return a single OperationOutcome and leave no
            case behind; business refusals are carried inside the ClaimResponse.
        """
        member_id = str(member_id) if member_id is not None else None
        coverage_id = str(coverage_id) if coverage_id is not None else None
        requestor_npi = str(requestor_npi) if requestor_npi is not None else None
        ordering_provider_npi = (
            str(ordering_provider_npi) if ordering_provider_npi is not None else None
        )
        rendering_provider_npi = (
            str(rendering_provider_npi) if rendering_provider_npi is not None else None
        )
        place_of_service = str(place_of_service) if place_of_service is not None else None
        claim_type = str(claim_type) if claim_type is not None else claim_type
        review_type = str(review_type) if review_type is not None else review_type
        urgency = str(urgency) if urgency is not None else urgency
        submission_channel = (
            str(submission_channel) if submission_channel is not None else submission_channel
        )
        missing = [
            name
            for name, value in (
                ("member_id", member_id),
                ("requestor_npi", requestor_npi),
                ("ordering_provider_npi", ordering_provider_npi),
                ("place_of_service", place_of_service),
                ("requested_service_period", requested_service_period),
                ("diagnosis_codes", diagnosis_codes),
                ("service_lines", service_lines),
                ("transaction_identifier", transaction_identifier),
            )
            if value in (None, "", [], {})
        ]
        if missing:
            return self._outcome(
                "MSG_REQUIRED_FIELD_MISSING",
                "The submitted PAS request is missing required elements: " + ", ".join(missing) + ".",
                [f"Bundle.entry[0].resource.{name}" for name in missing],
            )
        if not isinstance(requested_service_period, dict) or not requested_service_period.get("start"):
            return self._outcome(
                "MSG_INVALID_SERVICE_PERIOD",
                "Claim.item.itemRequestedServiceDate requires a {start, end} period.",
                ["Bundle.entry[0].resource.item[0]"],
            )
        if not isinstance(transaction_identifier, dict) or not transaction_identifier.get("value"):
            return self._outcome(
                "MSG_INVALID_TRANSACTION_IDENTIFIER",
                "Bundle.identifier requires {system, value}; the submitter transaction identifier is mandatory.",
                ["Bundle.identifier"],
            )
        if claim_type not in ("professional", "institutional"):
            return self._outcome("MSG_INVALID_CLAIM_TYPE", f"Claim.type {claim_type} is not supported.", ["Bundle.entry[0].resource.type"])
        if review_type not in REQUEST_CATEGORY_CODES:
            return self._outcome("MSG_INVALID_REVIEW_TYPE", f"Review type {review_type} is not in the request_category table.", ["Bundle.entry[0].resource.item[0]"])
        if urgency not in URGENCY_CODES:
            return self._outcome("MSG_INVALID_URGENCY", f"Urgency {urgency} is not in the urgency table.", ["Bundle.entry[0].resource.item[0]"])
        if submission_channel not in ("pas_submit", "portal", "fax", "mail", "phone"):
            return self._outcome("MSG_INVALID_CHANNEL", f"Submission channel {submission_channel} is not supported.", ["Bundle.identifier"])
        if place_of_service not in PLACE_OF_SERVICE_CODES:
            return self._outcome(
                "MSG_INVALID_PLACE_OF_SERVICE",
                f"Place of service {place_of_service} is not a CMS place-of-service code.",
                ["Bundle.entry[0].resource.item[0].placeOfService"],
            )
        if not isinstance(service_lines, list) or not service_lines:
            return self._outcome("MSG_EMPTY_ITEM", "Claim.item SHALL carry at least one item.", ["Bundle.entry[0].resource.item"])
        if not isinstance(diagnosis_codes, list) or not diagnosis_codes:
            return self._outcome("MSG_EMPTY_DIAGNOSIS", "Claim.diagnosis SHALL carry at least one ICD-10-CM code.", ["Bundle.entry[0].resource.diagnosis"])
        if not isinstance(supporting_info, list):
            supporting_info = []

        sequences: List[int] = []
        parsed_lines: List[ServiceLine] = []
        for index, raw in enumerate(service_lines):
            expression = [f"Bundle.entry[0].resource.item[{index}].sequence"]
            if not isinstance(raw, dict):
                return self._outcome("MSG_INVALID_ITEM", "Each Claim.item must be a JSON object.", expression)
            sequence = raw.get("sequence")
            if not isinstance(sequence, int) or sequence < 1:
                return self._outcome("MSG_INVALID_ITEM_SEQUENCE", "Claim.item.sequence SHALL be a positive integer.", expression)
            if sequence in sequences:
                return self._outcome(
                    "MSG_DUPLICATE_ITEM_SEQUENCE",
                    f"Claim.item.sequence {sequence} is used by more than one item; sequences SHALL be unique within the Claim (PAS IG §spec-22 / §spec-34).",
                    expression,
                )
            sequences.append(sequence)
            product = raw.get("product_or_service")
            if not product:
                return self._outcome("MSG_MISSING_PRODUCT_OR_SERVICE", "Claim.item.productOrService is required.", expression)
            quantity = raw.get("quantity", 1)
            try:
                quantity_value = float(quantity)
            except (TypeError, ValueError):
                return self._outcome("MSG_INVALID_QUANTITY", "Claim.item.quantity must be a number greater than zero.", expression)
            if quantity_value <= 0:
                return self._outcome("MSG_INVALID_QUANTITY", "Claim.item.quantity must be a number greater than zero.", expression)
            diagnosis_sequence = raw.get("diagnosis_sequence") or [1]
            if not isinstance(diagnosis_sequence, list) or not diagnosis_sequence:
                return self._outcome("MSG_INVALID_DIAGNOSIS_SEQUENCE", "Claim.item.diagnosisSequence SHALL reference at least one diagnosis.", expression)
            for pointer in diagnosis_sequence:
                if not isinstance(pointer, int) or pointer < 1 or pointer > len(diagnosis_codes):
                    return self._outcome(
                        "MSG_INVALID_DIAGNOSIS_SEQUENCE",
                        f"Claim.item.diagnosisSequence {pointer} does not point into Claim.diagnosis.",
                        expression,
                    )
            line_place = raw.get("place_of_service") or place_of_service
            if line_place not in PLACE_OF_SERVICE_CODES:
                return self._outcome("MSG_INVALID_PLACE_OF_SERVICE", f"Place of service {line_place} is not a CMS place-of-service code.", expression)
            service_date = raw.get("service_date")
            if isinstance(service_date, dict):
                service_date = f"{service_date.get('start', '')}/{service_date.get('end', '')}"
            if not service_date:
                service_date = f"{requested_service_period.get('start', '')}/{requested_service_period.get('end', '')}"
            unit_price = raw.get("unit_price")
            money = None
            if isinstance(unit_price, dict):
                money = Money(
                    value=_safe_float(unit_price.get("value"), 0.0),
                    currency=str(unit_price.get("currency", "USD")),
                )
            parsed_lines.append(
                ServiceLine(
                    sequence=sequence,
                    product_or_service=str(product),
                    modifiers=[str(m) for m in raw.get("modifiers", []) or []],
                    quantity=quantity_value,
                    unit_price=money,
                    service_date=str(service_date),
                    place_of_service=str(line_place),
                    revenue_code=raw.get("revenue_code"),
                    diagnosis_sequence=[int(p) for p in diagnosis_sequence],
                    authorization_state="pended",
                    review_action_code="A4",
                    adjudication_category="submitted",
                )
            )

        info_sequences: List[int] = []
        parsed_info: List[SupportingInfo] = []
        for index, raw in enumerate(supporting_info):
            if not isinstance(raw, dict):
                return self._outcome("MSG_INVALID_SUPPORTING_INFO", "Each Claim.supportingInfo must be a JSON object.", [f"Bundle.entry[0].resource.supportingInfo[{index}]"])
            sequence = raw.get("sequence")
            if not isinstance(sequence, int) or sequence < 1:
                return self._outcome("MSG_INVALID_SUPPORTING_INFO", "Claim.supportingInfo.sequence SHALL be a positive integer.", [f"Bundle.entry[0].resource.supportingInfo[{index}]"])
            if sequence in info_sequences:
                return self._outcome(
                    "MSG_DUPLICATE_SUPPORTING_INFO",
                    f"Claim.supportingInfo.sequence {sequence} is duplicated; supportingInfo sequences SHALL be unique.",
                    [f"Bundle.entry[0].resource.supportingInfo[{index}]"],
                )
            info_sequences.append(sequence)
            parsed_info.append(
                SupportingInfo(sequence=sequence, category=str(raw.get("category", "")), reference=str(raw.get("reference", "")))
            )

        member = self.config.members.get(member_id)
        if member is None:
            return self._outcome("MSG_MEMBER_NOT_FOUND", "No member matches the submitted Claim.patient identifier.", ["Bundle.entry[0].resource.patient"])
        resolved_coverage = coverage_id or member.coverage.coverage_id
        if resolved_coverage != member.coverage.coverage_id:
            return self._outcome("MSG_COVERAGE_INACTIVE", "The submitted coverage is not active for this member.", ["Bundle.entry[0].resource.insurance[0].coverage"])
        if member.coverage.termination_date:
            if _safe_date(received_at or self._now()) > _safe_date(member.coverage.termination_date):
                return self._outcome("MSG_COVERAGE_INACTIVE", "The member's coverage terminated before the request was received.", ["Bundle.entry[0].resource.insurance[0].coverage"])
        if requestor_npi and requestor_npi not in self.config.providers:
            return self._outcome("MSG_PROVIDER_NOT_FOUND", f"Requestor NPI {requestor_npi} is not a registered provider.", ["Bundle.entry[0].resource.requestor"])
        if ordering_provider_npi not in self.config.providers:
            return self._outcome("MSG_PROVIDER_NOT_FOUND", f"Ordering provider NPI {ordering_provider_npi} is not a registered provider.", ["Bundle.entry[0].resource.item[0].careTeam"])
        if rendering_provider_npi and rendering_provider_npi not in self.config.providers:
            return self._outcome("MSG_PROVIDER_NOT_FOUND", f"Rendering provider NPI {rendering_provider_npi} is not a registered provider.", ["Bundle.entry[0].resource.item[0].careTeam"])
        if not _try_parse_dt(received_at or self._now()):
            return self._outcome("MSG_INVALID_TIMESTAMP", "received_at must be an ISO-8601 timestamp.", ["Bundle.timestamp"])

        anchor = received_at or self._now()
        plan_type = member.coverage.plan_type
        product = self._plan_product(member.coverage.plan_id)
        required_codes = set(product.requires_pa_service_codes) if product else set()

        for line in parsed_lines:
            policy = self._select_policy(
                AuthorizationRequest(plan_type=plan_type), line.product_or_service, _safe_date(anchor)
            )
            if policy is None and line.product_or_service not in required_codes:
                bundle = {
                    "resourceType": "Bundle",
                    "id": f"{transaction_identifier.get('value')}-Response",
                    "type": "collection",
                    "identifier": dict(transaction_identifier),
                    "entry": [
                        {
                            "fullUrl": "http://example.org/fhir/ClaimResponse/error",
                            "resource": {
                                "resourceType": "ClaimResponse",
                                "status": "active",
                                "use": "preauthorization",
                                "outcome": "error",
                                "error": [
                                    {
                                        "code": {
                                            "coding": [
                                                {
                                                    "system": ADJUDICATION_SYSTEM,
                                                    "code": "not_prior_authorizable_service",
                                                }
                                            ]
                                        },
                                        "detail": f"Service code {line.product_or_service} is not prior authorizable under plan {member.coverage.plan_id}.",
                                    }
                                ],
                            },
                        }
                    ],
                    "desk": {"status": "rejected", "warnings": ["pa_not_required_for_service"]},
                    "error": "pa_not_required_for_service",
                    "message": "The requested service does not require prior authorization under this plan product.",
                }
                return bundle

        clock = self._initial_clock(plan_type, urgency, review_type)
        self.config.request_counter += 1
        request_id = f"PA-{_safe_date(anchor)[:4]}-{self.config.request_counter:06d}"
        self.config.trace_counter += 1
        payer_trace_number = f"{self.config.trace_counter:06d}"

        request = AuthorizationRequest(
            request_id=request_id,
            claim_id=f"{transaction_identifier.get('value')}",
            transaction_identifier=FhirIdentifier(
                system=str(transaction_identifier.get("system", SUBMITTER_TRANSACTION_SYSTEM)),
                value=str(transaction_identifier.get("value", "")),
            ),
            payer_trace_number=payer_trace_number,
            member_id=member.member_id,
            coverage_id=member.coverage.coverage_id,
            plan_id=member.coverage.plan_id,
            plan_type=plan_type,
            requestor=Requestor(
                npi=requestor_npi or "",
                organization_npi=(
                    requestor_npi
                    if requestor_npi in self.config.providers
                    and self.config.providers[requestor_npi].entity_type == "organization"
                    else None
                ),
                practitioner_role="requestor",
            ),
            ordering_provider_npi=ordering_provider_npi,
            rendering_provider_npi=rendering_provider_npi,
            review_type=review_type,
            claim_type=claim_type,
            urgency=urgency,
            place_of_service=place_of_service,
            requested_service_period=Period(
                start=str(requested_service_period.get("start", "")),
                end=(
                    str(requested_service_period["end"])
                    if requested_service_period.get("end") is not None
                    else None
                ),
            ),
            admission_date=(str(admission_date) if admission_date is not None else None),
            discharge_date=(str(discharge_date) if discharge_date is not None else None),
            diagnosis_codes=[str(code) for code in diagnosis_codes],
            service_lines=parsed_lines,
            supporting_info=parsed_info,
            received_at=anchor,
            submission_channel=submission_channel,
            decision_due_at=self._deadline_from_clock(anchor, plan_type, clock["class"]),
            clock_basis=clock["basis"],
            status="under_review",
        )
        for line in request.service_lines:
            line.review_action_number = self._next_pend_ref()

        auto_certifiable = True
        for line in request.service_lines:
            policy = self._select_policy(request, line.product_or_service, _safe_date(anchor))
            if policy is None or not policy.auto_certifiable:
                auto_certifiable = False
                break
            satisfied = self._elements_satisfied(policy, request.supporting_info, request.supplemental_information)
            if self._mandatory_failed(policy, satisfied["failed"]):
                auto_certifiable = False
                break

        self.config.authorization_requests[request_id] = request

        if auto_certifiable:
            self.config.review_counter += 1
            review_id = f"REV-{self.config.review_counter:06d}"
            criteria: List[CriteriaApplied] = []
            for line in request.service_lines:
                policy = self._select_policy(request, line.product_or_service, _safe_date(anchor))
                if policy is None:
                    continue
                satisfied = self._elements_satisfied(policy, request.supporting_info, request.supplemental_information)
                criteria.append(
                    CriteriaApplied(
                        policy_id=policy.policy_id,
                        version=policy.version,
                        elements_met=satisfied["met"],
                        elements_failed=satisfied["failed"],
                    )
                )
            review = ClinicalReview(
                review_id=review_id,
                request_id=request_id,
                review_level="auto_adjudication",
                reviewer_id="AUTO-ADJUDICATION",
                reviewer_credentials="SYSTEM",
                criteria_applied=criteria,
                determinations=[
                    Determination(sequence=line.sequence, review_action_code="A1", rationale="All mandatory criteria elements met.")
                    for line in request.service_lines
                ],
                information_reviewed=[info.reference for info in request.supporting_info],
                reviewed_at=anchor,
                elapsed_hours=0.0,
                within_timeframe=True,
            )
            self.config.clinical_reviews[review_id] = review
            request.review_level = "auto_adjudication"
            authorization = self._ensure_authorization(request, review_id, list(request.service_lines), anchor)
            for line in request.service_lines:
                line.review_action_code = "A1"
                line.authorization_state = "certified"
                line.denial_reason_code = None
            self._stamp_certified_lines(authorization, list(request.service_lines))
            request.status = "certified"
            request.decided_at = anchor

        self._refresh_pended_flag(request)
        bundle = self._build_response_bundle(request)
        payload = bundle.model_dump()
        payload["request_id"] = request_id
        payload["status"] = request.status
        return payload

    @tool
    def list_authorization_requests(
        self,
        status: Optional[str] = None,
        plan_type: Optional[str] = None,
        urgency: Optional[str] = None,
        review_type: Optional[str] = None,
        assigned_reviewer_id: Optional[str] = None,
        due_before: Optional[str] = None,
        received_from: Optional[str] = None,
        limit: int = 25,
    ) -> dict:
        """Work the intake queue by clock risk.

        Args:
            status: Case status filter, e.g. pended or under_review.
            plan_type: Plan type of the member's coverage.
            urgency: standard or expedited.
            review_type: pre_service, admission, concurrent, retrospective,
                referral or pharmacy.
            assigned_reviewer_id: Reviewer the case is assigned to.
            due_before: Return cases whose decision_due_at falls before this timestamp.
            received_from: Return cases received on or after this timestamp.
            limit: Maximum summaries returned.

        Returns:
            Dictionary with case summaries carrying decision_due_at,
            hours_remaining and pended_requires_subscription, or a refusal for a
            filter value that is not valid for this queue.
        """
        valid_statuses = set(OPEN_STATUSES) | set(FINAL_STATUSES)
        if status is not None and status not in valid_statuses:
            return self._refuse("invalid_filter", "One or more filter values are not valid for this queue.")
        if urgency is not None and urgency not in URGENCY_CODES:
            return self._refuse("invalid_filter", "One or more filter values are not valid for this queue.")
        if review_type is not None and review_type not in REQUEST_CATEGORY_CODES:
            return self._refuse("invalid_filter", "One or more filter values are not valid for this queue.")
        due_before_dt = None
        if due_before is not None:
            due_before_dt = _try_parse_dt(due_before)
            if due_before_dt is None:
                return self._refuse("invalid_filter", "One or more filter values are not valid for this queue.")
        received_from_dt = None
        if received_from is not None:
            received_from_dt = _try_parse_dt(received_from)
            if received_from_dt is None:
                return self._refuse("invalid_filter", "One or more filter values are not valid for this queue.")
        if limit is None or limit <= 0:
            limit = 25
        results: List[dict] = []
        for request_id in sorted(self.config.authorization_requests):
            request = self.config.authorization_requests[request_id]
            if status and request.status != status:
                continue
            if plan_type and request.plan_type != plan_type:
                continue
            if urgency and request.urgency != urgency:
                continue
            if review_type and request.review_type != review_type:
                continue
            if assigned_reviewer_id and request.assigned_reviewer_id != assigned_reviewer_id:
                continue
            if due_before_dt is not None:
                due = _try_parse_dt(request.decision_due_at)
                if due is None or due >= due_before_dt:
                    continue
            if received_from_dt is not None:
                received = _try_parse_dt(request.received_at)
                if received is None or received < received_from_dt:
                    continue
            results.append(self._request_summary(request))
        results.sort(key=lambda row: (str(row["decision_due_at"]), row["request_id"]))
        return {"requests": results[:limit], "total": len(results)}

    @tool
    def get_authorization_request(self, request_id: Optional[str] = None, include_bundle: bool = True) -> dict:
        """Read the full case state before deciding it or answering an inquiry.

        Args:
            request_id: Case id from submit_prior_authorization or the queue.
            include_bundle: Include the projected PAS response bundle.

        Returns:
            The case with its clock block, admission state lines, clinical
            reviews, notices, authorization, appeal links, deadline rows and the
            notification delivery log, or a refusal when the id is unknown.
        """
        if not request_id:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        request = self.config.authorization_requests.get(request_id)
        if request is None:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        return self._case_detail(request, bool(include_bundle))

    @tool
    def update_authorization_request(
        self,
        request_id: Optional[str] = None,
        action: Optional[str] = None,
        service_lines: Optional[list] = None,
        urgency: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> dict:
        """Cancel or modify a case during the pend window.

        Args:
            request_id: Case to change.
            action: cancel or modify.
            service_lines: Replacement lines for a modify, keeping existing sequences.
            urgency: Replacement urgency for a modify.
            reason: Stated reason for the change.

        Returns:
            Dictionary with the request id, resulting status, re-derived clock
            and current lines, or a refusal when the case is final, is not open,
            or the replacement lines tamper with existing sequences.
        """
        request = self.config.authorization_requests.get(request_id or "")
        if request is None:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        if request.status in FINAL_STATUSES:
            return self._refuse(
                "request_already_final",
                "The case already carries a final determination; a cancelled or superseded case cannot be modified.",
            )
        if request.status not in OPEN_STATUSES:
            return self._refuse(
                "not_pending_or_under_review",
                "Cancellation or modification is only available while a case is pended or under review.",
            )
        if action not in ("cancel", "modify"):
            return self._refuse("invalid_action", "The action must be cancel or modify.")
        if action == "modify":
            existing = {line.sequence: line for line in request.service_lines}
            if service_lines is not None:
                if not isinstance(service_lines, list) or not service_lines:
                    return self._refuse("invalid_service_lines", "A modify requires at least one service line.")
                sequences: List[int] = []
                try:
                    for raw in service_lines:
                        if not isinstance(raw, dict):
                            return self._refuse("invalid_service_lines", "Each service line must be an object.")
                        sequence = raw.get("sequence")
                        if not isinstance(sequence, int) or sequence < 1:
                            return self._refuse("sequence_tampering", "Modification must preserve the submitted item sequences.")
                        if sequence in sequences:
                            return self._refuse("sequence_tampering", f"Claim.item.sequence {sequence} is duplicated.")
                        sequences.append(sequence)
                except (TypeError, ValueError):
                    return self._refuse("invalid_service_lines", "Each service line must be an object.")
                unknown = [seq for seq in sequences if seq not in existing]
                if unknown:
                    return self._refuse(
                        "sequence_tampering",
                        "Modification may not introduce a new Claim.item.sequence; sequences must stay continuous.",
                    )
            if urgency is not None and urgency not in URGENCY_CODES:
                return self._refuse("invalid_urgency", f"Urgency {urgency} is not in the urgency table.")

        at = self._now()
        reason = str(reason) if reason is not None else None
        if action == "cancel":
            request.status = "cancelled"
            request.decided_at = at
            for line in request.service_lines:
                line.authorization_state = "not_certified"
                line.review_action_code = "A5"
                line.denial_reason_code = line.denial_reason_code or "authorization_not_required"
            authorization = self.config.authorizations.get(request.authorization_id or "")
            if authorization is not None and authorization.status == "active":
                authorization.status = "voided"
                authorization.void_reason = reason or "Case cancelled by the requestor"
                authorization.voided_at = at
            request.change_history.append(
                ChangeRecord(action="cancel", reason=reason, at=at, detail=["Case cancelled; certification voided if any."])
            )
            self._refresh_pended_flag(request)
            return {
                "request_id": request.request_id,
                "status": request.status,
                "superseded_request_id": None,
                "voided_authorization_number": authorization.authorization_number if authorization else None,
                "decision_due_at": request.decision_due_at,
                "clock_basis": request.clock_basis,
                "service_lines": [
                    {
                        "sequence": line.sequence,
                        "product_or_service": line.product_or_service,
                        "quantity": line.quantity,
                        "authorization_state": line.authorization_state,
                    }
                    for line in sorted(request.service_lines, key=lambda item: item.sequence)
                ],
            }

        detail: List[str] = []
        if service_lines is not None:
            existing = {line.sequence: line for line in request.service_lines}
            rebuilt: List[ServiceLine] = []
            for raw in service_lines:
                sequence = int(raw["sequence"])
                prior = existing[sequence]
                rebuilt.append(
                    ServiceLine(
                        sequence=sequence,
                        product_or_service=str(raw.get("product_or_service") or prior.product_or_service),
                        modifiers=[str(m) for m in raw.get("modifiers", prior.modifiers) or []],
                        quantity=_safe_float(raw.get("quantity", prior.quantity), prior.quantity),
                        unit_price=prior.unit_price,
                        service_date=str(raw.get("service_date") or prior.service_date),
                        place_of_service=str(raw.get("place_of_service") or prior.place_of_service),
                        revenue_code=(
                            str(raw["revenue_code"])
                            if raw.get("revenue_code") is not None
                            else prior.revenue_code
                        ),
                        diagnosis_sequence=_safe_int_list(raw.get("diagnosis_sequence"), prior.diagnosis_sequence),
                        authorization_state="pended",
                        review_action_code="A4",
                        review_action_number=prior.review_action_number or self._next_pend_ref(),
                        adjudication_category="submitted",
                    )
                )
            request.service_lines = sorted(rebuilt, key=lambda item: item.sequence)
            detail.append("service_lines replaced")
        if urgency is not None:
            request.urgency = urgency
            detail.append(f"urgency set to {urgency}")
        clock = self._initial_clock(request.plan_type, request.urgency, request.review_type)
        request.clock_basis = clock["basis"]
        request.decision_due_at = self._deadline_from_clock(request.received_at, request.plan_type, clock["class"])
        if request.info_request is not None and request.info_request.tolled_to is None:
            request.decision_due_at = _add_hours(request.decision_due_at, 24)
        request.status = self._recompute_status(request)
        request.decided_at = None
        request.change_history.append(
            ChangeRecord(action="modify", reason=reason, at=at, detail=detail or ["clock re-derived"])
        )
        self._refresh_pended_flag(request)
        return {
            "request_id": request.request_id,
            "status": request.status,
            "superseded_request_id": None,
            "voided_authorization_number": None,
            "decision_due_at": request.decision_due_at,
            "clock_basis": request.clock_basis,
            "service_lines": [
                {
                    "sequence": line.sequence,
                    "product_or_service": line.product_or_service,
                    "quantity": line.quantity,
                    "authorization_state": line.authorization_state,
                    "review_action_code": line.review_action_code,
                }
                for line in sorted(request.service_lines, key=lambda item: item.sequence)
            ],
        }

    @tool
    def request_additional_information(
        self,
        request_id: Optional[str] = None,
        needed_items: Optional[list] = None,
        clinician_review_required: bool = False,
        respond_by: Optional[str] = None,
        sent_at: Optional[str] = None,
    ) -> dict:
        """Pend a case and ask for specific missing information.

        Args:
            request_id: Case to pend.
            needed_items: Specific items the requestor must supply.
            clinician_review_required: Whether the follow-up requires clinician review.
            respond_by: Response deadline; derived from urgency when omitted.
            sent_at: When the request is sent; defaults to the desk's current time.

        Returns:
            The temporary PAS response Bundle with each item A4 and an
            administrationReferenceNumber, plus the info-request block with
            tolled_from, the recomputed due date, the notify/appeal consequences
            and the required desk action; or a refusal when the case is already
            pended, has used its extension or is final.
        """
        request = self.config.authorization_requests.get(request_id or "")
        if request is None:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        if request.status in FINAL_STATUSES:
            return self._refuse("request_final", "The case already carries a final determination.")
        if request.info_request is not None and request.info_request.tolled_to is None:
            return self._refuse(
                "already_pended",
                "The case already has an open information request; the clock is tolled until the requestor responds.",
            )
        if request.extension_used:
            return self._refuse(
                "extension_already_used",
                "The single permitted extension has already been taken on this request.",
            )
        if not isinstance(needed_items, list) or not [item for item in needed_items if str(item).strip()]:
            return self._refuse(
                "missing_needed_items", "The information request must list the specific items the requestor must supply."
            )
        anchor = sent_at or self._now()
        if not _try_parse_dt(anchor):
            return self._refuse("invalid_timestamp", "sent_at must be an ISO-8601 timestamp.")
        urgent = self._is_urgent(request.urgency)
        if respond_by:
            if not _try_parse_dt(respond_by):
                return self._refuse("invalid_timestamp", "respond_by must be a date or ISO-8601 timestamp.")
            respond_by_value = _safe_date(respond_by)
        else:
            respond_by_value = _add_days_date(anchor, 2 if urgent else 45)

        request.info_request = InfoRequest(
            requested_at=anchor,
            needed_items=[str(item) for item in needed_items],
            respond_by=respond_by_value,
            tolled_from=anchor,
            tolled_to=None,
            clinician_review_required=bool(clinician_review_required),
        )
        request.status = "pended"
        for line in request.service_lines:
            if line.review_action_code in (None, "", "A4"):
                line.review_action_code = "A4"
                line.authorization_state = "pended"
                if not line.review_action_number:
                    line.review_action_number = self._next_pend_ref()
        request.clock_basis = f"{request.clock_basis} + (f)(4) tolling"
        self._refresh_pended_flag(request)
        bundle = self._build_response_bundle(request)
        payload = bundle.model_dump()
        payload["info_request"] = request.info_request.model_dump()
        payload["required_action"] = self._required_action(request)
        payload["appeal_loop"] = (
            "An adverse determination on any line after the pend requires issue_decision_notice within the clock; "
            "the requestor may then file an appeal."
        )
        payload["request_id"] = request.request_id
        payload["status"] = request.status
        return payload

    @tool
    def record_supplemental_information(
        self,
        request_id: Optional[str] = None,
        reference: Optional[str] = None,
        received_at: Optional[str] = None,
        source: Optional[str] = None,
    ) -> dict:
        """Resume the tolled decision clock when the requested information arrives.

        Args:
            request_id: Pended case being resumed.
            reference: QuestionnaireResponse, DocumentReference or record id supplied.
            received_at: When the information arrived; defaults to the desk's current time.
            source: provider, member or plan.

        Returns:
            Dictionary with the closed tolling interval, the recomputed
            decision_due_at, the clock basis and the case state, or a refusal
            when the case has no open information request.
        """
        request = self.config.authorization_requests.get(request_id or "")
        if request is None:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        info = request.info_request
        if info is None or info.tolled_to is not None:
            return self._refuse(
                "no_open_information_request", "The case has no open information request to close."
            )
        if not reference:
            return self._refuse("missing_reference", "The reference of the supplied information is required.")
        if source is not None and source not in ("provider", "member", "plan"):
            return self._refuse("invalid_source", "source must be provider, member or plan.")
        at = received_at or self._now()
        if not _try_parse_dt(at):
            return self._refuse("invalid_timestamp", "received_at must be an ISO-8601 timestamp.")

        info.tolled_to = at
        request.supplemental_information.append(
            SupplementalInfo(reference=str(reference), received_at=at, source=source)
        )
        if self._is_urgent(request.urgency):
            request.decision_due_at = _add_hours(at, 48)
            request.clock_basis = (
                f"{request.clock_basis.replace(' + (f)(4) tolling', '')} + (f)(4) "
                "(urgent: decision within 48 hours of receipt of the information)"
            )
        else:
            toll = _parse_dt(at) - _parse_dt(info.tolled_from)
            request.decision_due_at = _fmt_dt(_parse_dt(request.decision_due_at) + toll)
            request.clock_basis = request.clock_basis.replace(" + (f)(4) tolling", " + (f)(4)")
        request.status = self._recompute_status(request)
        self._refresh_pended_flag(request)
        return {
            "request_id": request.request_id,
            "status": request.status,
            "info_request": info.model_dump(),
            "decision_due_at": request.decision_due_at,
            "clock_basis": request.clock_basis,
            "information_reviewed": [item.reference for item in request.supplemental_information],
            "pended_requires_subscription": request.pended_requires_subscription,
        }

    # ------------------------------------------------------------------
    # 3. Adjudication
    # ------------------------------------------------------------------

    @tool
    def run_criteria_check(self, request_id: Optional[str] = None, policy_id: Optional[str] = None) -> dict:
        """Apply the governing medical policy line by line without changing state.

        Args:
            request_id: Open case to evaluate.
            policy_id: Policy to apply; auto-selected when omitted.

        Returns:
            Per-line {sequence, policy_id, version, elements_met, elements_failed,
            auto_certifiable} plus a recommendation, or a refusal when no policy
            applies to the requested service codes or the case is closed.
        """
        request = self.config.authorization_requests.get(request_id or "")
        if request is None:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        if request.status in FINAL_STATUSES and not self._has_pended_lines(request):
            return self._refuse("request_not_open", "The case is already final; there is nothing to evaluate.")
        if policy_id is not None and policy_id not in self.config.policies:
            return self._refuse("policy_not_applicable", f"Policy {policy_id} is not shipped by this desk.")

        lines: List[dict] = []
        applicable = 0
        all_auto = True
        for line in sorted(request.service_lines, key=lambda item: item.sequence):
            if policy_id is not None:
                policy = self.config.policies[policy_id]
                if line.product_or_service not in policy.service_codes:
                    return self._refuse(
                        "policy_not_applicable",
                        f"Policy {policy_id} does not cover service code {line.product_or_service}.",
                    )
            else:
                policy = self._select_policy(request, line.product_or_service, _safe_date(request.received_at))
            if policy is None:
                lines.append(
                    {
                        "sequence": line.sequence,
                        "policy_id": None,
                        "version": None,
                        "elements_met": [],
                        "elements_failed": ["no_applicable_policy"],
                        "auto_certifiable": False,
                    }
                )
                all_auto = False
                continue
            applicable += 1
            satisfied = self._elements_satisfied(policy, request.supporting_info, request.supplemental_information)
            mandatory_failed = self._mandatory_failed(policy, satisfied["failed"])
            line_auto = bool(policy.auto_certifiable) and not mandatory_failed
            all_auto = all_auto and line_auto
            lines.append(
                {
                    "sequence": line.sequence,
                    "policy_id": policy.policy_id,
                    "version": policy.version,
                    "elements_met": satisfied["met"],
                    "elements_failed": satisfied["failed"],
                    "mandatory_failed": mandatory_failed,
                    "auto_certifiable": line_auto,
                }
            )
        if applicable == 0:
            return self._refuse(
                "policy_not_applicable",
                "No medical policy applies to the requested service code under this plan type and date.",
            )
        recommendation = "auto_certify" if (all_auto and request.status != "pended") else "assign_clinical_reviewer"
        return {
            "request_id": request.request_id,
            "plan_type": request.plan_type,
            "lines": lines,
            "recommendation": recommendation,
            "auto_certifiable": bool(all_auto and request.status != "pended"),
        }

    @tool
    def assign_clinical_reviewer(
        self,
        request_id: Optional[str] = None,
        review_level: Optional[str] = None,
        reviewer_id: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Route a case to a nurse or medical director of the right level.

        Args:
            request_id: Open case to route.
            review_level: nurse_level_1 or medical_director_level_2.
            reviewer_id: Specific reviewer; least-loaded qualified when omitted.
            note: Routing note recorded on the case.

        Returns:
            Dictionary with the assigned reviewer, review level and case status,
            or a refusal for insufficient credentials, a reviewer who already
            decided the case at a lower level, or a final case.
        """
        request = self.config.authorization_requests.get(request_id or "")
        if request is None:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        if request.status in FINAL_STATUSES and not self._has_pended_lines(request):
            return self._refuse("request_final", "The case already carries a final determination.")
        level = review_level or ("medical_director_level_2" if self._is_urgent(request.urgency) else "nurse_level_1")
        if level not in ("nurse_level_1", "medical_director_level_2"):
            return self._refuse("invalid_review_level", "review_level must be nurse_level_1 or medical_director_level_2.")

        prior_reviewers = [
            self.config.clinical_reviews[review_id].reviewer_id
            for review_id in sorted(self.config.clinical_reviews)
            if self.config.clinical_reviews[review_id].request_id == request.request_id
        ]
        if level == "medical_director_level_2":
            roster = self.config.plan_profile.medical_director_roster
        else:
            roster = list(self.config.plan_profile.clinical_reviewer_roster) + list(
                self.config.plan_profile.medical_director_roster
            )
        if not roster:
            return self._refuse("reviewer_credentials_insufficient", "No qualified reviewer is on the roster.")

        if reviewer_id is not None:
            reviewer = self._reviewer(reviewer_id)
            if reviewer is None:
                return self._refuse("reviewer_credentials_insufficient", f"Reviewer {reviewer_id} is not on the roster.")
            if level == "medical_director_level_2" and reviewer.credentials not in ("MD", "DO"):
                return self._refuse(
                    "reviewer_credentials_insufficient",
                    "A medical_director_level_2 case requires a physician reviewer (MD or DO).",
                )
            if reviewer_id in prior_reviewers:
                return self._refuse(
                    "reviewer_conflict",
                    "A reviewer who already decided this case at a lower level may not review it again (29 CFR 2560.503-1(h)(3)(ii)).",
                )
        else:
            candidates = [
                r
                for r in roster
                if not (level == "medical_director_level_2" and r.credentials not in ("MD", "DO"))
                and r.reviewer_id not in prior_reviewers
            ]
            if not candidates:
                return self._refuse("reviewer_credentials_insufficient", "No qualified reviewer is available for this level.")
            loads = {}
            for candidate in candidates:
                loads[candidate.reviewer_id] = sum(
                    1
                    for review_id in sorted(self.config.clinical_reviews)
                    if self.config.clinical_reviews[review_id].reviewer_id == candidate.reviewer_id
                )
            candidates.sort(key=lambda r: (loads[r.reviewer_id], r.reviewer_id))
            reviewer_id = candidates[0].reviewer_id

        note = str(note) if note is not None else None
        request.assigned_reviewer_id = reviewer_id
        request.review_level = level
        if request.status in ("received", "validated", "pended"):
            request.status = "under_review"
        request.assignments.append(
            Assignment(reviewer_id=reviewer_id, review_level=level, note=note, assigned_at=self._now())
        )
        return {
            "request_id": request.request_id,
            "assigned_reviewer_id": reviewer_id,
            "review_level": level,
            "status": request.status,
            "note": note,
        }

    @tool
    def record_clinical_review(
        self,
        request_id: Optional[str] = None,
        determinations: Optional[list] = None,
        criteria_applied: Optional[list] = None,
        information_reviewed: Optional[list] = None,
        peer_to_peer_offered: bool = False,
        attestation: Optional[str] = None,
        reviewed_at: Optional[str] = None,
    ) -> dict:
        """Record the utilization determination and issue the response bundle.

        Args:
            request_id: Case under review.
            determinations: [{sequence, review_action_code, denial_reason_code,
                rationale, authorized_detail}] - one entry per open line.
            criteria_applied: [{policy_id, version, elements_met, elements_failed}].
            information_reviewed: Records and attachments actually considered.
            peer_to_peer_offered: Whether peer-to-peer was offered before a
                non-certification on medical-necessity grounds.
            attestation: Physician attestation when the reviewer issues a denial.
            reviewed_at: When the review completed; defaults to the desk's current time.

        Returns:
            Dictionary with the case status, the certification number, the
            ClaimResponse item/addItem/processNote projection, and the review
            block with elapsed_hours and within_timeframe, or a refusal for a
            final case, an unknown sequence, a missing denial reason or a
            non-physician issuing a medical-judgment denial.
        """
        request = self.config.authorization_requests.get(request_id or "")
        if request is None:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        open_lines = [line for line in request.service_lines if line.review_action_code in (None, "", "A4")]
        if request.status in FINAL_STATUSES or not open_lines:
            return self._refuse("request_final", "The case already carries a final determination on every line.")
        if not isinstance(determinations, list) or not determinations:
            return self._refuse("missing_determinations", "At least one per-line determination is required.")
        reviewer_id = request.assigned_reviewer_id
        if not reviewer_id:
            return self._refuse("reviewer_not_assigned", "Assign a clinical reviewer before recording a determination.")
        credentials = self._credentials(reviewer_id)

        try:
            reviewed = _parse_dt(reviewed_at or self._now())
        except (TypeError, ValueError):
            return self._refuse("invalid_timestamp", "reviewed_at must be an ISO-8601 timestamp.")
        reviewed_text = _fmt_dt(reviewed)

        open_sequences = {line.sequence for line in open_lines}
        parsed: List[dict] = []
        seen: List[int] = []
        for raw in determinations:
            if not isinstance(raw, dict):
                return self._refuse("invalid_determinations", "Each determination must be an object.")
            sequence = raw.get("sequence")
            code = raw.get("review_action_code")
            if not isinstance(sequence, int) or sequence not in open_sequences:
                return self._refuse(
                    "sequence_not_found",
                    f"Claim.item.sequence {sequence} is not an open line on this case.",
                )
            if sequence in seen:
                return self._refuse("duplicate_determination", f"Claim.item.sequence {sequence} is determined twice.")
            seen.append(sequence)
            if code not in CERTIFIED_ACTIONS + ("A3", "A4"):
                return self._refuse(
                    "invalid_action_code",
                    "review_action_code must be one of A1, A2, A3, A4 or A6.",
                )
            denial_reason = raw.get("denial_reason_code")
            rationale = raw.get("rationale")
            if denial_reason is not None:
                denial_reason = str(denial_reason)
            if rationale is not None:
                rationale = str(rationale)
            if code == "A3":
                if not denial_reason or not rationale:
                    return self._refuse(
                        "missing_denial_reason",
                        "Every denied line must carry a denial_reason_code and a rationale for the processNote.",
                    )
                if denial_reason not in DENIAL_REASON_CODES:
                    return self._refuse(
                        "invalid_denial_reason", f"Denial reason {denial_reason} is not in the shipped table."
                    )
            parsed.append(
                {
                    "sequence": sequence,
                    "code": code,
                    "denial_reason_code": denial_reason,
                    "rationale": rationale,
                    "authorized_detail": raw.get("authorized_detail"),
                }
            )
        if set(seen) != open_sequences:
            return self._refuse(
                "incomplete_determinations",
                "Every open Claim.item.sequence must be determined exactly once per response.",
            )
        medical_denial = any(
            item["code"] == "A3" and item["denial_reason_code"] in MEDICAL_JUDGMENT_REASONS for item in parsed
        )
        if medical_denial and credentials not in ("MD", "DO"):
            return self._refuse(
                "physician_reviewer_required",
                "An adverse determination based on medical judgment requires a physician reviewer (29 CFR 2560.503-1(h)(3)(iii)).",
            )

        self.config.review_counter += 1
        review_id = f"REV-{self.config.review_counter:06d}"
        applied: List[CriteriaApplied] = []
        if isinstance(criteria_applied, list):
            for raw in criteria_applied:
                if not isinstance(raw, dict):
                    continue
                applied.append(
                    CriteriaApplied(
                        policy_id=str(raw.get("policy_id", "")),
                        version=str(raw.get("version", "")),
                        elements_met=[str(x) for x in raw.get("elements_met", []) or []],
                        elements_failed=[str(x) for x in raw.get("elements_failed", []) or []],
                    )
                )
        if not applied:
            for line in sorted(request.service_lines, key=lambda item: item.sequence):
                policy = self._select_policy(request, line.product_or_service, _safe_date(request.received_at))
                if policy is None:
                    continue
                satisfied = self._elements_satisfied(policy, request.supporting_info, request.supplemental_information)
                applied.append(
                    CriteriaApplied(
                        policy_id=policy.policy_id,
                        version=policy.version,
                        elements_met=satisfied["met"],
                        elements_failed=satisfied["failed"],
                    )
                )

        review = ClinicalReview(
            review_id=review_id,
            request_id=request.request_id,
            review_level=request.review_level or "nurse_level_1",
            reviewer_id=reviewer_id,
            reviewer_credentials=credentials,
            criteria_applied=applied,
            determinations=[],
            peer_to_peer_offered=bool(peer_to_peer_offered),
            information_reviewed=[str(item) for item in (information_reviewed or [])]
            + [item.reference for item in request.supplemental_information],
            reviewed_at=reviewed_text,
        )

        certified_lines: List[ServiceLine] = []
        by_sequence = {line.sequence: line for line in request.service_lines}
        for item in sorted(parsed, key=lambda entry: entry["sequence"]):
            line = by_sequence[item["sequence"]]
            code = item["code"]
            if code == "A3":
                line.review_action_code = "A3"
                line.authorization_state = "not_certified"
                line.review_action_number = None
                line.denial_reason_code = item["denial_reason_code"]
                line.denial_rationale = item["rationale"]
            elif code == "A4":
                line.review_action_code = "A4"
                line.authorization_state = "pended"
                if not line.review_action_number:
                    line.review_action_number = self._next_pend_ref()
            else:
                line.review_action_code = code
                line.authorization_state = "certified" if code == "A1" else "certified_modified"
                line.denial_reason_code = None
                line.denial_rationale = None
                if code in ("A2", "A6"):
                    detail = item["authorized_detail"]
                    if isinstance(detail, dict):
                        unit_price = detail.get("unit_price")
                        money = None
                        if isinstance(unit_price, dict):
                            money = Money(
                                value=_safe_float(unit_price.get("value"), 0.0),
                                currency=str(unit_price.get("currency", "USD")),
                            )
                        line.authorized_detail = AuthorizedDetail(
                            product_or_service=str(detail.get("product_or_service") or line.product_or_service),
                            quantity=_safe_float(detail.get("quantity"), line.quantity),
                            place_of_service=(
                                str(detail["place_of_service"])
                                if detail.get("place_of_service")
                                else line.place_of_service
                            ),
                            provider_npi=(
                                str(detail["provider_npi"]) if detail.get("provider_npi") else None
                            ),
                            provider_type=(
                                str(detail["provider_type"]) if detail.get("provider_type") else None
                            ),
                            unit_price=money,
                            difference_reason=item["rationale"],
                        )
                    else:
                        line.authorized_detail = AuthorizedDetail(
                            product_or_service=line.product_or_service,
                            quantity=line.quantity,
                            place_of_service=line.place_of_service,
                            provider_npi=request.rendering_provider_npi or request.ordering_provider_npi,
                            provider_type=self._provider_type_code(
                                request.rendering_provider_npi or request.ordering_provider_npi
                            ),
                            difference_reason=item["rationale"],
                        )
                    line.difference_reason = item["rationale"]
                else:
                    line.authorized_detail = None
                certified_lines.append(line)
            review.determinations.append(
                Determination(
                    sequence=line.sequence,
                    review_action_code=code,
                    denial_reason_code=item["denial_reason_code"],
                    rationale=item["rationale"],
                    authorized_detail=line.authorized_detail,
                )
            )

        if any(item["code"] == "A3" for item in parsed):
            if credentials in ("MD", "DO"):
                review.medical_director_attestation = attestation or (
                    f"Attestation by {reviewer_id} ({credentials}): the adverse determination is based on the "
                    "criteria applied and the information reviewed, and a specific reason is stated for each denied line."
                )
            else:
                review.medical_director_attestation = attestation
        else:
            review.medical_director_attestation = attestation

        self.config.clinical_reviews[review_id] = review
        request.review_level = review.review_level

        if certified_lines:
            authorization = self._ensure_authorization(request, review_id, certified_lines, reviewed_text)
            self._stamp_certified_lines(authorization, certified_lines)

        anchor = self._decision_anchor(request)
        review.elapsed_hours = round(
            max(0.0, (reviewed - _parse_dt(anchor)).total_seconds() / 3600.0), 2
        )
        review.within_timeframe = reviewed <= _parse_dt(request.decision_due_at)
        request.status = self._recompute_status(request)
        request.decided_at = reviewed_text if request.status in FINAL_STATUSES else None
        self._refresh_pended_flag(request)

        bundle = self._build_response_bundle(request)
        authorization = self.config.authorizations.get(request.authorization_id or "")
        return {
            "request_id": request.request_id,
            "status": request.status,
            "authorization_number": authorization.authorization_number if authorization else None,
            "item": [item.model_dump() for item in bundle.entry[0].resource.item],
            "addItem": [item.model_dump() for item in bundle.entry[0].resource.addItem],
            "processNote": [note.model_dump() for note in bundle.entry[0].resource.processNote],
            "review": {
                "review_id": review.review_id,
                "review_level": review.review_level,
                "reviewer_id": review.reviewer_id,
                "reviewer_credentials": review.reviewer_credentials,
                "elapsed_hours": review.elapsed_hours,
                "within_timeframe": review.within_timeframe,
                "medical_director_attestation": review.medical_director_attestation,
            },
            "pended_requires_subscription": request.pended_requires_subscription,
            "response_bundle": bundle.model_dump(),
        }

    @tool
    def record_peer_to_peer(
        self,
        request_id: Optional[str] = None,
        sequence: Optional[int] = None,
        clinician_id: Optional[str] = None,
        scheduled_for: Optional[str] = None,
        outcome: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Record the clinician-to-clinician discussion that can reverse a denial.

        Args:
            request_id: Case holding the proposed non-certification.
            sequence: Affected line; all affected lines when omitted.
            clinician_id: Reviewer clinician who took the discussion.
            scheduled_for: When the discussion occurred or is scheduled.
            outcome: upheld, reversed or modified.
            notes: Discussion notes recorded on the review.

        Returns:
            Dictionary with the peer-to-peer block, the resulting status, the
            certification number and the affected lines, or a refusal when no
            non-certification is pending, peer-to-peer was not offered, the
            adverse notice already issued or a final case is presented.
        """
        request = self.config.authorization_requests.get(request_id or "")
        if request is None:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        adverse_issued = any(
            self.config.decision_notices[notice_id].notice_type in ADVERSE_NOTICE_TYPES
            for notice_id in request.notice_ids
            if notice_id in self.config.decision_notices
        )
        if adverse_issued:
            return self._refuse(
                "request_final",
                "The adverse determination notice has already issued; peer-to-peer may no longer change the determination.",
            )
        if outcome not in ("upheld", "reversed", "modified"):
            return self._refuse("invalid_outcome", "The peer-to-peer outcome must be upheld, reversed or modified.")
        review_ids = [
            review_id
            for review_id in sorted(self.config.clinical_reviews)
            if self.config.clinical_reviews[review_id].request_id == request.request_id
        ]
        if not review_ids:
            return self._refuse("no_pending_non_certification", "There is no proposed non-certification on this case.")
        review = self.config.clinical_reviews[review_ids[-1]]
        denied = [line for line in request.service_lines if line.review_action_code == "A3"]
        if not denied:
            return self._refuse(
                "no_pending_non_certification", "There is no proposed non-certification to resolve by peer-to-peer."
            )
        if not review.peer_to_peer_offered:
            return self._refuse(
                "peer_to_peer_not_offered",
                "Peer-to-peer was not offered before the proposed non-certification on this case.",
            )
        affected = [line for line in denied if sequence is None or line.sequence == sequence]
        if not affected:
            return self._refuse(
                "no_pending_non_certification",
                f"Claim.item.sequence {sequence} has no proposed non-certification to resolve.",
            )
        at = scheduled_for or self._now()
        if not _try_parse_dt(at):
            return self._refuse("invalid_timestamp", "scheduled_for must be an ISO-8601 timestamp.")
        notes = str(notes) if notes is not None else None
        review.peer_to_peer = PeerToPeer(
            scheduled_for=at,
            clinician_id=clinician_id or review.reviewer_id,
            outcome=outcome,
            notes=notes,
        )
        if outcome in ("reversed", "modified"):
            for line in affected:
                line.review_action_code = "A1" if outcome == "reversed" else "A2"
                line.authorization_state = "certified" if outcome == "reversed" else "certified_modified"
                line.denial_reason_code = None
                line.denial_rationale = None
                if outcome == "modified":
                    line.authorized_detail = AuthorizedDetail(
                        product_or_service=line.product_or_service,
                        quantity=line.quantity,
                        place_of_service=line.place_of_service,
                        provider_npi=request.rendering_provider_npi or request.ordering_provider_npi,
                        provider_type=self._provider_type_code(
                            request.rendering_provider_npi or request.ordering_provider_npi
                        ),
                        difference_reason=notes,
                    )
            authorization = self._ensure_authorization(request, review.review_id, affected, at)
            self._stamp_certified_lines(authorization, affected)
            request.status = self._recompute_status(request)
            if request.status in FINAL_STATUSES and not request.decided_at:
                request.decided_at = at
            self._refresh_pended_flag(request)

        authorization = self.config.authorizations.get(request.authorization_id or "")
        return {
            "request_id": request.request_id,
            "peer_to_peer": review.peer_to_peer.model_dump(),
            "status": request.status,
            "authorization_number": authorization.authorization_number if authorization else None,
            "service_lines": [
                {
                    "sequence": line.sequence,
                    "authorization_state": line.authorization_state,
                    "review_action_code": line.review_action_code,
                    "review_action_number": line.review_action_number,
                }
                for line in sorted(request.service_lines, key=lambda item: item.sequence)
            ],
        }

    @tool
    def issue_decision_notice(
        self,
        request_id: Optional[str] = None,
        notice_type: Optional[str] = None,
        channel: str = "electronic",
        oral_notification_at: Optional[str] = None,
        content: Optional[dict] = None,
    ) -> dict:
        """Issue and deliver the benefit-determination notice with its bundle.

        Args:
            request_id: Case the notice covers.
            notice_type: approval, partial_denial, adverse_determination,
                pended_info_request, extension_notice or concurrent_reduction;
                derived from the case when omitted.
            channel: electronic, portal, fax, mail or oral_followed_by_written.
            oral_notification_at: When an urgent adverse determination was given orally.
            content: Content-element booleans overriding the values built from the case.

        Returns:
            Dictionary with the notice, its content, content_missing, appeal
            rights, citations and the PAS response bundle delivered with it, or a
            refusal when the case carries no determination.
        """
        request = self.config.authorization_requests.get(request_id or "")
        if request is None:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        if channel not in ("electronic", "portal", "fax", "mail", "oral_followed_by_written"):
            return self._refuse("unsupported_channel", f"Delivery channel {channel} is not supported for notices.")
        if not request.service_lines:
            return self._refuse("determination_missing", "No determination exists on the case, so no notice can be issued.")
        decided = any(line.review_action_code in CERTIFIED_ACTIONS + ("A3",) for line in request.service_lines)
        adverse = any(line.review_action_code == "A3" for line in request.service_lines)
        if notice_type is None:
            if adverse and any(line.review_action_code in CERTIFIED_ACTIONS for line in request.service_lines):
                notice_type = "partial_denial"
            elif adverse:
                notice_type = "adverse_determination"
            elif any(line.review_action_code in (None, "", "A4") for line in request.service_lines):
                notice_type = "pended_info_request"
            else:
                notice_type = "approval"
        if notice_type not in (
            "approval",
            "partial_denial",
            "adverse_determination",
            "pended_info_request",
            "extension_notice",
            "concurrent_reduction",
        ):
            return self._refuse("invalid_notice_type", f"Notice type {notice_type} is not supported.")
        if not decided and notice_type in ("approval", "partial_denial", "adverse_determination", "concurrent_reduction"):
            return self._refuse("determination_missing", "No determination exists on the case, so no notice can be issued.")
        if notice_type in ADVERSE_NOTICE_TYPES and not adverse:
            return self._refuse(
                "no_adverse_determination_for_approval_notice",
                "No adverse determination exists on the case, so an adverse notice cannot be issued.",
            )

        issued_at = oral_notification_at or self._now()
        if not _try_parse_dt(issued_at):
            return self._refuse("invalid_timestamp", "issued_at must be an ISO-8601 timestamp.")
        if request.info_request is not None and request.info_request.tolled_to is None and notice_type != "pended_info_request":
            return self._refuse(
                "case_pended",
                "The case is pended for information; issue the pended_info_request notice or close the pend first.",
            )
        if notice_type == "extension_notice":
            if request.extension_used:
                return self._refuse("extension_already_used", "Only one extension is permitted per request (29 CFR 2560.503-1(f)(2)(iii)(A)).")
            if _parse_dt(issued_at) >= _parse_dt(request.decision_due_at):
                return self._refuse(
                    "extension_notice_untimely",
                    "The extension notice must be sent strictly before the initial decision period expires.",
                )
            request.extension_used = True
            request.extension_notice_sent_at = issued_at
            extra_days = 15.0 if request.plan_type in GROUP_HEALTH_PLAN_TYPES else 14.0
            if request.plan_type not in GROUP_HEALTH_PLAN_TYPES and request.plan_type != "medicare_advantage":
                extra_days = 7.0
            request.decision_due_at = _add_days(request.decision_due_at, extra_days)

        built = {
            "specific_reason": bool(adverse),
            "plan_provision_reference": bool(request.service_lines),
            "additional_material_description": bool(adverse),
            "review_procedures_and_time_limits": True,
            "criterion_reliance_statement": True,
            "scientific_clinical_judgment_explanation": bool(adverse),
            "expedited_review_description": True,
            "external_review_statement": True,
            "civil_action_statement": False,
        }
        if isinstance(content, dict):
            for key in list(built.keys()):
                if key in content:
                    built[key] = bool(content[key])
        notice_content = NoticeContent(**built)
        missing = [
            element
            for element in REQUIRED_NOTICE_ELEMENTS
            if getattr(notice_content, element) is False and notice_type in ADVERSE_NOTICE_TYPES
        ]

        member = self.config.members.get(request.member_id)
        product = self._plan_product(request.plan_id)
        appeal_days = 180 if request.plan_type in GROUP_HEALTH_PLAN_TYPES else 60
        process = product.external_review_process if product else (member.state if member else "state")
        authorization = self.config.authorizations.get(request.authorization_id or "")
        effective_channel = channel
        if oral_notification_at and channel == "electronic":
            effective_channel = "oral_followed_by_written"

        self.config.notice_counter += 1
        notice_id = f"NTC-{_safe_date(issued_at)[:4]}-{self.config.notice_counter:06d}"
        notice = DecisionNotice(
            notice_id=notice_id,
            request_id=request.request_id,
            authorization_number=authorization.authorization_number if authorization else None,
            notice_type=notice_type,
            channel=effective_channel,
            issued_at=issued_at,
            delivered_at=self._now(),
            delivery_status="delivered",
            oral_notification_at=oral_notification_at,
            content=notice_content,
            content_missing=missing,
            appeal_rights=AppealRights(
                internal_appeal_days=appeal_days,
                external_review_days=120,
                expedited_appeal_available=True,
                external_review_process=process or "state",
            ),
            response_bundle=self._build_response_bundle(request),
            within_timeframe=_parse_dt(issued_at) <= _parse_dt(request.decision_due_at),
            citations=[
                "29 CFR 2560.503-1(g)(1)(i)-(vi)",
                "29 CFR 2560.503-1(h)(3)(i)",
                "45 CFR 147.136(b)(2)",
                "45 CFR 147.136(d)",
                "CMS-0057-F",
            ],
        )
        self.config.decision_notices[notice_id] = notice
        request.notice_ids.append(notice_id)

        payload = notice.model_dump()
        if notice_type == "concurrent_reduction":
            period = authorization.validity_period.end if authorization else None
            if period and _safe_date(self._now()) >= _safe_date(period):
                payload["warnings"] = [
                    "concurrent_reduction notice issued after the approved course ended; "
                    "29 CFR 2560.503-1(f)(2)(ii)(A) requires notice early enough to appeal before the reduction."
                ]
        return payload

    @tool
    def query_authorizations(
        self,
        member_id: Optional[str] = None,
        ordering_provider_npi: Optional[str] = None,
        rendering_provider_npi: Optional[str] = None,
        request_id: Optional[str] = None,
        service_code: str = "not-applicable",
        date_range: Optional[str] = None,
    ) -> dict:
        """Run the PAS Claim/$inquire query-by-example for the current result.

        Args:
            member_id: Member identifier of the inquiry.
            ordering_provider_npi: Ordering provider NPI used for the match.
            rendering_provider_npi: Rendering provider NPI used for the match.
            request_id: Restrict to one known case.
            service_code: Service code queried; not-applicable means no code.
            date_range: Restrict results to a service-date range.

        Returns:
            Dictionary with the matching inquiry response bundles, each carrying
            the current adjudication state and the superseded identifier list,
            plus any suppression OperationOutcome warning; or a refusal when the
            member-plus-provider match is missing.
        """
        if not member_id or not ordering_provider_npi:
            return self._refuse(
                "member_provider_match_required",
                "Prior authorization inquiries require a match on the member/subscriber id plus the ordering or rendering provider identifier.",
            )
        if member_id not in self.config.members:
            return self._refuse("invalid_identifier", "No member matches the supplied member_id.")
        for npi in (ordering_provider_npi, rendering_provider_npi):
            if npi is not None and not (isinstance(npi, str) and len(npi) == 10 and npi.isdigit()):
                return self._refuse("invalid_identifier", "Provider identifiers must be ten-digit NPIs.")
        date_from = None
        date_to = None
        if date_range is not None:
            parts = str(date_range).split("/")
            if len(parts) != 2:
                return self._refuse("invalid_identifier", "date_range must be expressed as start/end.")
            try:
                date_from = _parse_date(parts[0])
                date_to = _parse_date(parts[1])
            except ValueError:
                return self._refuse("invalid_identifier", "date_range must contain valid dates.")
        member = self.config.members[member_id]
        if request_id is not None:
            target = self.config.authorization_requests.get(request_id)
            if target is None:
                return self._refuse("invalid_identifier", f"No authorization request matches {request_id}.")
            if target.member_id != member_id or ordering_provider_npi not in (
                target.ordering_provider_npi,
                target.rendering_provider_npi,
                target.requestor.npi,
                target.requestor.organization_npi,
            ):
                return self._refuse(
                    "member_provider_match_required",
                    "Prior authorization inquiries require a match on the member/subscriber id plus the ordering or rendering provider identifier.",
                )

        sensitive = "sensitive_care" in member.special_handling
        bundles: List[dict] = []
        suppressed = 0
        for current_id in sorted(self.config.authorization_requests):
            request = self.config.authorization_requests[current_id]
            if request.member_id != member_id:
                continue
            if request_id is not None and request.request_id != request_id:
                continue
            if ordering_provider_npi not in (
                request.ordering_provider_npi,
                request.rendering_provider_npi,
                request.requestor.npi,
                request.requestor.organization_npi,
            ) and (rendering_provider_npi is None or rendering_provider_npi not in (
                request.ordering_provider_npi,
                request.rendering_provider_npi,
            )):
                continue
            if service_code and service_code != "not-applicable":
                if not any(line.product_or_service == service_code for line in request.service_lines):
                    continue
            if date_from is not None:
                try:
                    start = _parse_date(request.requested_service_period.start)
                except (ValueError, TypeError):
                    continue
                if start < date_from or start > date_to:
                    continue
            unrelated = ordering_provider_npi not in (
                request.ordering_provider_npi,
                request.rendering_provider_npi,
            )
            if sensitive and unrelated:
                suppressed += 1
                continue
            superseded: List[str] = []
            for authorization_id in sorted(self.config.authorizations):
                authorization = self.config.authorizations[authorization_id]
                if authorization.request_id != request.request_id:
                    continue
                if authorization.status in ("voided", "superseded"):
                    superseded.append(authorization.authorization_number)
            bundle = self._build_response_bundle(request).model_dump()
            bundle["id"] = f"InquiryResponse-{request.request_id}"
            bundle["desk"] = {
                "request_id": request.request_id,
                "status": request.status,
                "matched_on": "member_id + ordering_provider_npi",
                "superseded_identifiers": superseded,
                "current": True,
            }
            bundles.append(bundle)
        outcome_warning = None
        if suppressed:
            outcome_warning = {
                "resourceType": "OperationOutcome",
                "issue": [
                    {
                        "severity": "warning",
                        "code": "suppressed",
                        "diagnostics": (
                            "One or more open prior authorizations for sensitive care were withheld because the "
                            "querying provider is neither the ordering nor the rendering provider. Call "
                            "1-800-555-0142 with the case identifier for further information."
                        ),
                    }
                ],
            }
        return {
            "operation": "Claim/$inquire",
            "matched": len(bundles),
            "suppressed": suppressed,
            "outcome_warning": outcome_warning,
            "bundles": bundles,
        }

    @tool
    def void_authorization(
        self,
        authorization_id: Optional[str] = None,
        reason: Optional[str] = None,
        superseded_by: Optional[str] = None,
        effective_at: Optional[str] = None,
    ) -> dict:
        """Withdraw a certification issued in error or replaced by a later review.

        Args:
            authorization_id: Authorization record (or number) to withdraw.
            reason: Why the certification is withdrawn.
            superseded_by: Replacement authorization number when replaced.
            effective_at: When the withdrawal takes effect; defaults to the desk's current time.

        Returns:
            The authorization with its new status, the reason and the notices and
            appeals preserved behind it, or a refusal when it is unknown or
            already voided.
        """
        authorization = self.config.authorizations.get(authorization_id or "")
        if authorization is None:
            for candidate_id in sorted(self.config.authorizations):
                if self.config.authorizations[candidate_id].authorization_number == authorization_id:
                    authorization = self.config.authorizations[candidate_id]
                    break
        if authorization is None:
            return self._refuse("authorization_not_found", "No authorization matches the supplied identifier.")
        if authorization.status in ("voided", "superseded"):
            return self._refuse("already_voided", "The authorization is already voided or superseded.")
        at = effective_at or self._now()
        if not _try_parse_dt(at):
            return self._refuse("invalid_timestamp", "effective_at must be an ISO-8601 timestamp.")
        reason = str(reason) if reason is not None else None
        superseded_by = str(superseded_by) if superseded_by is not None else None
        authorization.status = "superseded" if superseded_by else "voided"
        authorization.superseded_by = superseded_by
        authorization.void_reason = reason
        authorization.voided_at = at
        request = self.config.authorization_requests.get(authorization.request_id)
        notices_preserved = list(request.notice_ids) if request else []
        appeals_preserved = [
            appeal_id
            for appeal_id in sorted(self.config.appeals)
            if self.config.appeals[appeal_id].request_id == authorization.request_id
        ]
        return {
            "authorization_id": authorization.authorization_id,
            "authorization_number": authorization.authorization_number,
            "status": authorization.status,
            "superseded_by": authorization.superseded_by,
            "effective_at": at,
            "reason": reason,
            "notices_preserved": notices_preserved,
            "appeals_preserved": appeals_preserved,
        }

    # ------------------------------------------------------------------
    # 4. Notification path
    # ------------------------------------------------------------------

    @tool
    def create_subscription(
        self,
        org_identifier: Optional[str] = None,
        endpoint: Optional[str] = None,
        filter_criteria: Optional[str] = None,
        status: str = "requested",
    ) -> dict:
        """Register a requestor's sending system so pended results can be delivered.

        Args:
            org_identifier: The requestor's ISA06-equivalent sending-system identifier.
            endpoint: Callback URL receiving notifications.
            filter_criteria: Filter expression; defaults to org-identifier=<org_identifier>.
            status: Initial status, normally requested.

        Returns:
            The subscription record, idempotently reusing the existing record for
            the same org_identifier and endpoint, or a refusal when the sending
            system is not registered or the endpoint cannot carry a rest-hook.
        """
        if org_identifier is None or not str(org_identifier).strip():
            return self._refuse("org_identifier_mismatch", "An org_identifier is required.")
        org_identifier = str(org_identifier).strip()
        endpoint = str(endpoint) if endpoint is not None else ""
        registered = {
            provider.subscription_org_identifier
            for provider in self.config.providers.values()
            if provider.subscription_org_identifier
        }
        registered.add(self.config.plan_profile.isa06_sender_identifier)
        if org_identifier not in registered:
            return self._refuse(
                "org_identifier_mismatch",
                "A subscription may only be created by the sending system identified in org_identifier.",
            )
        if not endpoint or not endpoint.lower().startswith("http"):
            return self._refuse(
                "unsupported_channel_type",
                "Only the rest-hook channel is supported; the endpoint must be an HTTP callback URL.",
            )
        if status not in ("requested", "active", "error", "off"):
            return self._refuse("invalid_status", "status must be requested, active, error or off.")
        effective_status = "active" if status == "requested" else status
        criteria = str(filter_criteria) if filter_criteria else f"org-identifier={org_identifier}"
        for subscription_id in sorted(self.config.subscriptions):
            subscription = self.config.subscriptions[subscription_id]
            if subscription.org_identifier == org_identifier and subscription.endpoint == endpoint:
                subscription.filter_criteria = criteria
                subscription.status = effective_status
                return subscription.model_dump()
        next_number = self.config.subscription_counter + 1
        subscription_id = f"SUB-{next_number:04d}"
        subscription = Subscription(
            subscription_id=subscription_id,
            org_identifier=org_identifier,
            channel_type="rest-hook",
            endpoint=endpoint,
            topic=PAS_TOPIC,
            filter_criteria=criteria,
            status=effective_status,
            notifications=[],
            created_at=self._now(),
        )
        self.config.subscription_counter = next_number
        self.config.subscriptions[subscription_id] = subscription
        return subscription.model_dump()

    @tool
    def deliver_authorization_notification(
        self,
        request_id: Optional[str] = None,
        subscription_id: Optional[str] = None,
        event: Optional[str] = None,
        retry_failed: bool = False,
    ) -> dict:
        """Push the result to a subscribed endpoint and record the receipt.

        Args:
            request_id: Case whose result is delivered.
            subscription_id: Target subscription; all matching subscriptions when omitted.
            event: pended, final, modified or cancelled; derived from the case when omitted.
            retry_failed: Retry notifications currently in retrying.

        Returns:
            Dictionary with the delivery records, or a refusal when no active
            subscription belongs to the requestor, the subscription is not owned
            by the requestor, or the event was already delivered.
        """
        request = self.config.authorization_requests.get(request_id or "")
        if request is None:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        org_identifier = self._requestor_org_identifier(request)
        if subscription_id is not None:
            subscription = self.config.subscriptions.get(subscription_id)
            if subscription is None:
                return self._refuse("subscription_not_active", "No subscription matches the supplied subscription_id.")
            if org_identifier is None or subscription.org_identifier != org_identifier:
                return self._refuse(
                    "subscription_not_owner",
                    "The subscription does not belong to the requestor's sending system.",
                )
            targets = [subscription]
        else:
            targets = [
                self.config.subscriptions[sid]
                for sid in sorted(self.config.subscriptions)
                if org_identifier is not None and self.config.subscriptions[sid].org_identifier == org_identifier
            ]
        if not targets:
            return self._refuse(
                "subscription_not_active",
                "No active subscription exists for the requestor's sending system, so the result cannot be delivered.",
            )
        derived_event = event or self._event_for(request)
        if derived_event not in ("pended", "final", "modified", "cancelled"):
            return self._refuse("invalid_event", "event must be pended, final, modified or cancelled.")
        for candidate in targets:
            if candidate.status != "active":
                return self._refuse(
                    "subscription_not_active",
                    f"Subscription {candidate.subscription_id} is {candidate.status} and cannot receive notifications.",
                )
            for notification in candidate.notifications:
                if notification.request_id != request.request_id or notification.event != derived_event:
                    continue
                if notification.delivery_status == "delivered" or not retry_failed:
                    return self._refuse(
                        "notification_already_delivered",
                        "This event is already recorded for the subscription; delivery is idempotent.",
                    )
        deliveries: List[dict] = []
        for subscription in targets:
            if subscription.status != "active":
                return self._refuse(
                    "subscription_not_active",
                    f"Subscription {subscription.subscription_id} is {subscription.status} and cannot receive notifications.",
                )
            existing = None
            for notification in subscription.notifications:
                if notification.request_id == request.request_id and notification.event == derived_event:
                    existing = notification
                    break
            if existing is not None:
                if existing.delivery_status == "delivered":
                    return self._refuse(
                        "notification_already_delivered",
                        "This event has already been delivered to the subscription; delivery is idempotent.",
                    )
                if not retry_failed:
                    return self._refuse(
                        "notification_already_delivered",
                        "This event is already recorded for the subscription; pass retry_failed to retry it.",
                    )
                existing.attempts += 1
                existing.delivery_status = "delivered"
                existing.http_status = 202
                existing.delivered_at = self._now()
                deliveries.append({**existing.model_dump(), "subscription_id": subscription.subscription_id})
                continue
            notification = Notification(
                notification_id=self._next_notification_ref(),
                request_id=request.request_id,
                event=derived_event,
                sent_at=self._now(),
                http_status=202,
                attempts=1,
                delivered_at=self._now(),
                delivery_status="delivered",
            )
            subscription.notifications.append(notification)
            deliveries.append({**notification.model_dump(), "subscription_id": subscription.subscription_id})
        self._refresh_pended_flag(request)
        return {"deliveries": deliveries, "pended_requires_subscription": request.pended_requires_subscription}

    def _event_for(self, request: AuthorizationRequest) -> str:
        """Derive the notification event from the case status."""
        if request.status == "cancelled":
            return "cancelled"
        if request.status == "certified_partial":
            return "modified"
        if request.status in ("certified", "not_certified"):
            return "final"
        return "pended"

    # ------------------------------------------------------------------
    # 5. Appeals and external review
    # ------------------------------------------------------------------

    @tool
    def file_appeal(
        self,
        request_id: Optional[str] = None,
        notice_id: Optional[str] = None,
        level: str = "level_1_internal",
        filing_party: Optional[str] = None,
        type: str = "standard",
        submitted_documents: Optional[list] = None,
        received_at: Optional[str] = None,
    ) -> dict:
        """Open an internal appeal against an adverse determination and set its clock.

        Args:
            request_id: Case under appeal.
            notice_id: Adverse determination notice being appealed.
            level: level_1_internal or level_2_internal.
            filing_party: member, provider or authorized_representative.
            type: standard or expedited.
            submitted_documents: Documents filed with the appeal.
            received_at: Appeal clock anchor; defaults to the desk's current time.

        Returns:
            The appeal with its filing window and timeliness, decision clock,
            independent reviewer and citations, or a refusal when there is no
            adverse determination, the window expired, the appeals are exhausted
            or the appeal duplicates one already filed.
        """
        request = self.config.authorization_requests.get(request_id or "")
        if request is None:
            return self._refuse("request_not_found", "No authorization request matches the supplied request_id.")
        notice = self.config.decision_notices.get(notice_id or "")
        if notice is None or notice.request_id != request.request_id:
            return self._refuse("no_adverse_determination", "The cited notice does not belong to this case.")
        if notice.notice_type not in ADVERSE_NOTICE_TYPES:
            return self._refuse(
                "no_adverse_determination",
                "Only an adverse determination notice (or partial denial) may be appealed.",
            )
        if level not in ("level_1_internal", "level_2_internal"):
            return self._refuse("invalid_level", "level must be level_1_internal or level_2_internal.")
        if filing_party is not None and filing_party not in ("member", "provider", "authorized_representative"):
            return self._refuse("invalid_filing_party", "filing_party must be member, provider or authorized_representative.")
        if type not in ("standard", "expedited"):
            return self._refuse("invalid_type", "type must be standard or expedited.")
        existing = [
            self.config.appeals[appeal_id]
            for appeal_id in sorted(self.config.appeals)
            if self.config.appeals[appeal_id].request_id == request.request_id
        ]
        if any(appeal.level == level for appeal in existing):
            return self._refuse(
                "duplicate_appeal",
                f"An appeal at {level} already exists for this case.",
            )
        if level == "level_2_internal":
            level_one = [appeal for appeal in existing if appeal.level == "level_1_internal"]
            if not level_one or level_one[0].resolution == "pending":
                return self._refuse(
                    "appeals_exhausted",
                    "A level_2_internal appeal requires a completed level_1_internal appeal.",
                )
        at = received_at or self._now()
        if not _try_parse_dt(at):
            return self._refuse("invalid_timestamp", "received_at must be an ISO-8601 timestamp.")
        base = notice.issued_at
        window_days = 180 if request.plan_type in GROUP_HEALTH_PLAN_TYPES else 60
        if (_parse_dt(at) - _parse_dt(base)).days > window_days:
            return self._refuse("appeal_window_expired", "The filing window for this adverse determination has closed.")
        filing_timely = (_parse_dt(at) - _parse_dt(base)).days <= window_days

        original_reviewers: List[str] = []
        for review_id in sorted(self.config.clinical_reviews):
            review = self.config.clinical_reviews[review_id]
            if review.request_id == request.request_id and review.reviewer_id not in original_reviewers:
                original_reviewers.append(review.reviewer_id)
        if request.assigned_reviewer_id and request.assigned_reviewer_id not in original_reviewers:
            original_reviewers.append(request.assigned_reviewer_id)
        for appeal in existing:
            if appeal.reviewer_id and appeal.reviewer_id not in original_reviewers:
                original_reviewers.append(appeal.reviewer_id)
        if appeal_level_two := (level == "level_2_internal"):
            for appeal in existing:
                for clinician in (appeal.reviewer_id, appeal.consulting_clinician_id):
                    if clinician and clinician not in original_reviewers:
                        original_reviewers.append(clinician)

        roster = list(self.config.plan_profile.medical_director_roster) + list(
            self.config.plan_profile.clinical_reviewer_roster
        )
        eligible = [reviewer for reviewer in roster if reviewer.reviewer_id not in original_reviewers]
        if not eligible:
            eligible = list(roster)
        eligible.sort(key=lambda r: r.reviewer_id)
        reviewer_id = eligible[0].reviewer_id if eligible else ""
        consulting = None
        medical_judgment = any(
            line.denial_reason_code in MEDICAL_JUDGMENT_REASONS for line in request.service_lines
        )
        if medical_judgment:
            consultants = [
                reviewer
                for reviewer in roster
                if reviewer.credentials in ("MD", "DO")
                and reviewer.reviewer_id not in original_reviewers
                and reviewer.reviewer_id != reviewer_id
            ]
            consultants.sort(key=lambda r: r.reviewer_id)
            consulting = consultants[0].reviewer_id if consultants else None

        if type == "expedited":
            due = _add_hours(at, 72)
            basis = "29 CFR 2560.503-1(i)(2)(i) (urgent care 72 hours)"
        elif request.review_type == "retrospective":
            days = 60 if level == "level_1_internal" else 30
            due = _add_days(at, days)
            basis = "29 CFR 2560.503-1(i)(2)(iii)(A) (post-service appeal)"
        else:
            days = 30 if level == "level_1_internal" else 15
            due = _add_days(at, days)
            basis = "29 CFR 2560.503-1(i)(2)(ii) (pre-service appeal)"

        self.config.appeal_counter += 1
        appeal_id = f"APL-{_safe_date(at)[:4]}-{self.config.appeal_counter:06d}"
        appeal = Appeal(
            appeal_id=appeal_id,
            request_id=request.request_id,
            notice_id=notice.notice_id,
            level=level,
            filing_party=filing_party or "member",
            type=type,
            received_at=at,
            filing_window_days=window_days,
            filing_timely=filing_timely,
            decision_due_at=due,
            clock_basis=basis,
            reviewer_id=reviewer_id,
            consulting_clinician_id=consulting,
            original_reviewer_ids=original_reviewers,
            new_information_considered=False,
            submitted_documents=[str(item) for item in (submitted_documents or [])],
            resolution="pending",
            rationale=None,
            decision_at=None,
            within_timeframe=None,
            external_review=None,
            citations=[
                "29 CFR 2560.503-1(h)(3)(ii)",
                "29 CFR 2560.503-1(h)(3)(iii)",
                basis.split(" (")[0],
            ],
        )
        self.config.appeals[appeal_id] = appeal
        return {
            **appeal.model_dump(),
            "reviewer_independent": reviewer_id not in original_reviewers,
        }

    @tool
    def get_appeal(self, appeal_id: Optional[str] = None) -> dict:
        """Read one appeal with its reviewer, clock and external-review linkage.

        Args:
            appeal_id: Appeal id from file_appeal.

        Returns:
            The appeal with its filing facts, derived clock, reviewer and
            consultant, resolution, external review block and citations, or a
            refusal when the id is unknown.
        """
        appeal = self.config.appeals.get(appeal_id or "")
        if appeal is None:
            return self._refuse("appeal_not_found", "No appeal matches the supplied appeal_id.")
        payload = appeal.model_dump()
        payload["reviewer_independent"] = appeal.reviewer_id not in appeal.original_reviewer_ids
        request = self.config.authorization_requests.get(appeal.request_id)
        payload["plan_type"] = request.plan_type if request else None
        return payload

    @tool
    def record_appeal_decision(
        self,
        appeal_id: Optional[str] = None,
        resolution: Optional[str] = None,
        rationale: Optional[str] = None,
        reviewer_id: Optional[str] = None,
        consulting_clinician_id: Optional[str] = None,
        new_information_considered: bool = False,
        decided_at: Optional[str] = None,
    ) -> dict:
        """Resolve an internal appeal and set the external-review route on an uphold.

        Args:
            appeal_id: Open appeal being resolved.
            resolution: overturn, uphold or partial_overturn.
            rationale: Recorded basis for the decision.
            reviewer_id: Reviewing clinician, independent of the original decision.
            consulting_clinician_id: Consulting clinician when the appeal turns on
                medical judgment.
            new_information_considered: Whether new information was reviewed.
            decided_at: When resolved; defaults to the desk's current time.

        Returns:
            The appeal with its reviewer, resolution and clock result, the new
            authorization on an overturn and the updated request state, or a
            refusal for a closed appeal, a conflicted reviewer or a missing
            consultation when medical judgment is at issue.
        """
        appeal = self.config.appeals.get(appeal_id or "")
        if appeal is None:
            return self._refuse("appeal_not_found", "No appeal matches the supplied appeal_id.")
        if appeal.resolution != "pending":
            return self._refuse("appeal_not_open", "The appeal has already been decided.")
        if resolution not in ("overturn", "uphold", "partial_overturn"):
            return self._refuse("invalid_resolution", "resolution must be overturn, uphold or partial_overturn.")
        if not rationale:
            return self._refuse("rationale_required", "The appeal decision requires a recorded rationale.")
        if reviewer_id:
            if reviewer_id not in self.config.providers and self._reviewer(reviewer_id) is None:
                return self._refuse("reviewer_not_found", f"Reviewer {reviewer_id} is not on the roster.")
            if reviewer_id in appeal.original_reviewer_ids:
                return self._refuse(
                    "reviewer_conflict",
                    "The appeal reviewer must not be the original decision-maker or a subordinate who advised on the original determination.",
                )
        else:
            reviewer_id = appeal.reviewer_id
        request = self.config.authorization_requests.get(appeal.request_id)
        medical_judgment = bool(request) and any(
            line.denial_reason_code in MEDICAL_JUDGMENT_REASONS for line in request.service_lines
        )
        if medical_judgment:
            if not consulting_clinician_id:
                return self._refuse(
                    "consultation_required",
                    "An appeal turning on medical judgment requires consultation with a clinician of appropriate training and experience who was not consulted on the original determination.",
                )
            if consulting_clinician_id in appeal.original_reviewer_ids or consulting_clinician_id == reviewer_id:
                return self._refuse(
                    "consultation_required",
                    "The consulting clinician must not be the original reviewer, a subordinate adviser or the appeal reviewer.",
                )
        at = decided_at or self._now()
        if not _try_parse_dt(at):
            return self._refuse("invalid_timestamp", "decided_at must be an ISO-8601 timestamp.")
        rationale = str(rationale)
        consulting_clinician_id = (
            str(consulting_clinician_id) if consulting_clinician_id is not None else None
        )

        appeal.reviewer_id = reviewer_id or appeal.reviewer_id
        appeal.consulting_clinician_id = consulting_clinician_id
        appeal.new_information_considered = bool(new_information_considered)
        appeal.resolution = resolution
        appeal.rationale = rationale
        appeal.decision_at = at
        appeal.within_timeframe = _parse_dt(at) <= _parse_dt(appeal.decision_due_at)

        resulting_authorization = None
        request_state = None
        if request is not None:
            if resolution in ("overturn", "partial_overturn"):
                target_lines = [
                    line
                    for line in request.service_lines
                    if line.review_action_code == "A3"
                    or (resolution == "overturn" and line.review_action_code in (None, "", "A4"))
                ]
                for line in target_lines:
                    line.review_action_code = "A1"
                    line.authorization_state = "certified"
                    line.denial_reason_code = None
                    line.denial_rationale = None
                    line.authorized_detail = None
                if target_lines:
                    authorization = self._ensure_authorization(request, appeal.appeal_id, target_lines, at)
                    self._stamp_certified_lines(authorization, target_lines)
                    resulting_authorization = {
                        "authorization_id": authorization.authorization_id,
                        "authorization_number": authorization.authorization_number,
                        "validity_period": authorization.validity_period.model_dump(),
                    }
                request.status = self._recompute_status(request)
                request.decided_at = at
                self._refresh_pended_flag(request)
                request_state = {
                    "status": request.status,
                    "authorization_id": request.authorization_id,
                    "authorization_number": (
                        self.config.authorizations[request.authorization_id].authorization_number
                        if request.authorization_id in self.config.authorizations
                        else None
                    ),
                }
            else:
                appeal.external_review = ExternalReview(
                    iro_organization=None,
                    request_window_end=_add_days_date(at, 120),
                    determination_due_at=None,
                    expedited=appeal.type == "expedited",
                    process=(
                        self._plan_product(request.plan_id).external_review_process
                        if self._plan_product(request.plan_id)
                        else "state"
                    ),
                    requested_at=None,
                    outcome="pending",
                )
                request_state = {"status": request.status, "authorization_id": request.authorization_id}

        payload = {
            "appeal_id": appeal.appeal_id,
            "request_id": appeal.request_id,
            "level": appeal.level,
            "resolution": appeal.resolution,
            "decision_at": appeal.decision_at,
            "within_timeframe": appeal.within_timeframe,
            "reviewer_id": appeal.reviewer_id,
            "consulting_clinician_id": appeal.consulting_clinician_id,
            "reviewer_independent": appeal.reviewer_id not in appeal.original_reviewer_ids,
            "new_information_considered": appeal.new_information_considered,
            "rationale": appeal.rationale,
            "resulting_authorization": resulting_authorization,
            "external_review": appeal.external_review.model_dump() if appeal.external_review else None,
            "request_state": request_state,
            "citations": list(appeal.citations),
        }
        return payload

    @tool
    def refer_to_external_review(
        self,
        appeal_id: Optional[str] = None,
        process: Optional[str] = None,
        iro_organization: Optional[str] = None,
        expedited: bool = False,
        requested_at: Optional[str] = None,
    ) -> dict:
        """Move an upheld denial to independent external review.

        Args:
            appeal_id: Appeal bearing the upheld denial.
            process: state or federal; defaults from the plan profile.
            iro_organization: Independent review organization; assigned when omitted.
            expedited: Whether the external review is expedited.
            requested_at: When the consumer requested external review; defaults to now.

        Returns:
            The external-review block with its request window and determination
            clock plus a brief process note, or a refusal when internal appeals
            are not exhausted, the request window expired or no upheld denial
            exists.
        """
        appeal = self.config.appeals.get(appeal_id or "")
        if appeal is None:
            return self._refuse("appeal_not_found", "No appeal matches the supplied appeal_id.")
        if appeal.resolution != "uphold":
            return self._refuse("no_upheld_denial", "External review requires an upheld denial on the appeal.")
        open_appeals = [
            self.config.appeals[other]
            for other in sorted(self.config.appeals)
            if self.config.appeals[other].request_id == appeal.request_id
            and self.config.appeals[other].resolution == "pending"
        ]
        if open_appeals:
            return self._refuse(
                "internal_appeals_not_exhausted",
                "External review requires exhaustion of the plan's internal appeal remedies on an upheld denial.",
            )
        request = self.config.authorization_requests.get(appeal.request_id)
        at = requested_at or self._now()
        if not _try_parse_dt(at):
            return self._refuse("invalid_timestamp", "requested_at must be an ISO-8601 timestamp.")
        external = appeal.external_review or ExternalReview(
            request_window_end=_add_days_date(appeal.decision_at or at, 120),
        )
        window_end = external.request_window_end or _add_days_date(appeal.decision_at or at, 120)
        if (_parse_date(at) - _parse_date(window_end)).days > 0:
            return self._refuse(
                "external_review_window_expired",
                "The consumer's window to request external review has closed.",
            )
        product = self._plan_product(request.plan_id) if request else None
        resolved_process = process or (product.external_review_process if product else "state")
        if resolved_process not in ("state", "federal"):
            return self._refuse("invalid_process", "process must be state or federal.")
        member = self.config.members.get(request.member_id) if request else None
        iro = iro_organization or f"IRO-{(member.state if member else 'MD')}"
        external.iro_organization = iro
        external.process = resolved_process
        external.expedited = bool(expedited)
        external.requested_at = at
        external.request_window_end = window_end
        external.determination_due_at = _add_hours(at, 72) if expedited else _add_days_date(at, 45)
        external.outcome = "pending"
        appeal.external_review = external
        return {
            "appeal_id": appeal.appeal_id,
            "external_review": external.model_dump(),
            "process": resolved_process,
            "citations": ["45 CFR 147.136(d)", "29 CFR 2560.503-1(l)(1)"],
        }

    @tool
    def record_external_review_determination(
        self,
        appeal_id: Optional[str] = None,
        outcome: Optional[str] = None,
        determination_at: Optional[str] = None,
        iro_determination_id: Optional[str] = None,
        rationale: Optional[str] = None,
    ) -> dict:
        """Bind the IRO's binding decision back onto the case and the ledger.

        Args:
            appeal_id: Appeal with a pending external review.
            outcome: overturn, uphold or partial_overturn.
            determination_at: When the IRO issued the determination.
            iro_determination_id: The IRO's determination identifier.
            rationale: The IRO's stated rationale.

        Returns:
            The appeal, the external-review block, any authorization that must
            now issue, the compliance consequence of a reversed denial and the
            refreshed deadlines; a determination after the deadline is recorded
            and still accepted, flagged by late_determination plus a warning.
        """
        appeal = self.config.appeals.get(appeal_id or "")
        if appeal is None:
            return self._refuse("appeal_not_found", "No appeal matches the supplied appeal_id.")
        if appeal.external_review is None or appeal.external_review.outcome != "pending":
            return self._refuse("external_review_not_pending", "No external review is pending for this appeal.")
        if outcome not in ("overturn", "uphold", "partial_overturn"):
            return self._refuse("invalid_outcome", "outcome must be overturn, uphold or partial_overturn.")
        at = determination_at or self._now()
        if not _try_parse_dt(at):
            return self._refuse("invalid_timestamp", "determination_at must be an ISO-8601 timestamp.")
        external = appeal.external_review
        warnings: List[str] = []
        late = False
        if external.determination_due_at and _parse_dt(at) > _parse_dt(external.determination_due_at):
            late = True
            warnings.append(
                "determination_after_deadline: the IRO determination was issued after its clock; it is recorded and accepted."
            )
        external.outcome = outcome
        external.determination_at = at
        external.iro_determination_id = iro_determination_id
        external.rationale = rationale
        appeal.resolution = outcome
        appeal.decision_at = at
        appeal.within_timeframe = not late

        request = self.config.authorization_requests.get(appeal.request_id)
        resulting_authorization = None
        consequence = None
        if outcome in ("overturn", "partial_overturn") and request is not None:
            target_lines = [line for line in request.service_lines if line.review_action_code == "A3"]
            for line in target_lines:
                line.review_action_code = "A1" if outcome == "overturn" else "A2"
                line.authorization_state = "certified" if outcome == "overturn" else "certified_modified"
                line.denial_reason_code = None
                line.denial_rationale = None
            if target_lines:
                authorization = self._ensure_authorization(request, appeal.appeal_id, target_lines, at)
                self._stamp_certified_lines(authorization, target_lines)
                resulting_authorization = {
                    "authorization_id": authorization.authorization_id,
                    "authorization_number": authorization.authorization_number,
                    "validity_period": authorization.validity_period.model_dump(),
                }
                consequence = {
                    "code": "DENIAL_REVERSED_BY_IRO",
                    "exposure": "compliance_violation",
                    "remedy": f"honor {authorization.authorization_number} and reprocess affected claims",
                }
            request.status = self._recompute_status(request)
            request.decided_at = at
            self._refresh_pended_flag(request)

        deadlines = [
            {
                "deadline_id": row["deadline_id"],
                "kind": row["kind"],
                "status": row["status"],
                "due_at": row["due_at"],
                "basis": row["basis"],
            }
            for row in self._sorted_deadlines()
            if row["subject_id"] == appeal.appeal_id
        ]
        return {
            "appeal_id": appeal.appeal_id,
            "resolution": appeal.resolution,
            "external_review": external.model_dump(),
            "resulting_authorization": resulting_authorization,
            "compliance_consequence": consequence,
            "deadlines": deadlines,
            "late_determination": late,
            "warnings": warnings,
        }

    # ------------------------------------------------------------------
    # 6. Derived inventory
    # ------------------------------------------------------------------

    @tool
    def list_deadlines(
        self,
        kind: Optional[str] = None,
        due_from: Optional[str] = None,
        due_to: Optional[str] = None,
        status: Optional[str] = None,
        subject_id: Optional[str] = None,
        plan_type: Optional[str] = None,
        limit: int = 25,
    ) -> dict:
        """Recompute the dated obligation inventory across the desk.

        Args:
            kind: Deadline kind filter, e.g. initial_decision or appeal_decision.
            due_from: Earliest due_at included.
            due_to: Latest due_at included.
            status: upcoming, due_soon, met, missed or at_risk.
            subject_id: Restrict to one request, appeal or subscription.
            plan_type: Restrict to cases under this plan type.
            limit: Maximum rows returned.

        Returns:
            Dictionary with the as_of date and the matching deadline rows; never
            refuses and never writes state.
        """
        if limit is None or limit <= 0:
            limit = 25
        rows = self._sorted_deadlines()
        filtered: List[dict] = []
        for row in rows:
            if kind and row["kind"] != kind:
                continue
            if status and row["status"] != status:
                continue
            if subject_id and row["subject_id"] != subject_id:
                continue
            if due_from and str(row["due_at"]) < str(due_from):
                continue
            if due_to and str(row["due_at"]) > str(due_to):
                continue
            if plan_type:
                request = self.config.authorization_requests.get(row["subject_id"])
                if request is None:
                    appeal = self.config.appeals.get(row["subject_id"])
                    request = self.config.authorization_requests.get(appeal.request_id) if appeal else None
                if request is None or request.plan_type != plan_type:
                    continue
            filtered.append(row)
        return {"as_of_date": self.config.plan_profile.as_of_date, "deadlines": filtered[:limit]}

    @tool
    def check_compliance(
        self,
        as_of_date: Optional[str] = None,
        plan_type: Optional[str] = None,
        include_ok: bool = True,
    ) -> dict:
        """Sweep every entity for clock, content and delivery violations.

        Args:
            as_of_date: Date the sweep is computed against; defaults to the desk as_of_date.
            plan_type: Restrict the sweep to one plan type.
            include_ok: Include the checks that passed.

        Returns:
            Dictionary with violations carrying code, subject, message, citations,
            remedy and exposure, the checks that passed and the deadline totals;
            never refuses and never writes state.
        """
        as_of = _safe_date(as_of_date or self.config.plan_profile.as_of_date)
        now = _parse_dt(f"{as_of}T23:59:59Z")
        violations: List[dict] = []
        checks: Dict[str, bool] = {
            "decision_timeliness": True,
            "extension_notice_timeliness": True,
            "information_request_timeliness": True,
            "notice_content_completeness": True,
            "appeal_timeliness_and_independence": True,
            "external_review_completeness": True,
            "pended_subscription_and_delivery": True,
            "authorization_validity_cited": True,
            "urgent_clock_applied": True,
        }

        for request_id in sorted(self.config.authorization_requests):
            request = self.config.authorization_requests[request_id]
            if plan_type and request.plan_type != plan_type:
                continue
            due = _try_parse_dt(request.decision_due_at)
            if due is not None and request.decided_at is None and now > due:
                checks["decision_timeliness"] = False
                violations.append(
                    {
                        "code": "DECISION_CLOCK_MISSED",
                        "subject_id": request_id,
                        "message": (
                            f"The initial decision clock ({request.clock_basis}) expired without a determination on "
                            f"{request_id}."
                        ),
                        "citations": [request.clock_basis or "29 CFR 2560.503-1(f)(2)"],
                        "remedy": "decide the case immediately and document the reason for the delay",
                        "exposure": self._missed_exposure(request),
                    }
                )
            if request.extension_used:
                sent = request.extension_notice_sent_at
                if not sent:
                    checks["extension_notice_timeliness"] = False
                    violations.append(
                        {
                            "code": "EXTENSION_NOTICE_MISSING",
                            "subject_id": request_id,
                            "message": "An extension was taken without a notice stating the date the decision is expected.",
                            "citations": ["29 CFR 2560.503-1(f)(2)(iii)(A)"],
                            "remedy": "issue_decision_notice (extension_notice)",
                            "exposure": "compliance_violation",
                        }
                    )
                else:
                    clock = self._initial_clock(request.plan_type, request.urgency, request.review_type)
                    initial_due = self._deadline_from_clock(request.received_at, request.plan_type, clock["class"])
                    sent_dt = _try_parse_dt(sent)
                    if sent_dt is None or sent_dt >= _parse_dt(initial_due):
                        checks["extension_notice_timeliness"] = False
                        violations.append(
                            {
                                "code": "EXTENSION_NOTICE_UNTIMELY",
                                "subject_id": request_id,
                                "message": (
                                    "The extension notice was not sent strictly before the initial decision "
                                    "period expired."
                                ),
                                "citations": ["29 CFR 2560.503-1(f)(2)(iii)(A)"],
                                "remedy": "issue the extension notice before the initial period expires",
                                "exposure": "deemed_exhaustion",
                            }
                        )
            info = request.info_request
            if info is not None:
                limit_hours = 24.0 if self._is_urgent(request.urgency) else 120.0
                elapsed = (_parse_dt(info.requested_at) - _parse_dt(request.received_at)).total_seconds() / 3600.0
                if elapsed > limit_hours:
                    checks["information_request_timeliness"] = False
                    violations.append(
                        {
                            "code": "INFORMATION_REQUEST_LATE",
                            "subject_id": request_id,
                            "message": (
                                "The information request was sent more than 24 hours (urgent) or 5 days "
                                "(improperly filed pre-service claim) after receipt."
                            ),
                            "citations": ["29 CFR 2560.503-1(c)(1)(i)", "29 CFR 2560.503-1(f)(2)(i)"],
                            "remedy": "send the information request within the statutory window next time",
                            "exposure": "deemed_exhaustion",
                        }
                    )
            if request.urgency != "standard" and "day" in (request.clock_basis or "").lower():
                checks["urgent_clock_applied"] = False
                violations.append(
                    {
                        "code": "URGENT_DECIDED_ON_STANDARD_CLOCK",
                        "subject_id": request_id,
                        "message": "Case was recorded expedited but the decision clock applied was a standard day clock.",
                        "citations": ["29 CFR 2560.503-1(f)(2)(i)"],
                        "remedy": "list_deadlines / re-decide within 72 hours",
                        "exposure": "compliance_violation",
                    }
                )
            if self._has_pended_lines(request):
                org_identifier = self._requestor_org_identifier(request)
                subscription = self._active_subscription(org_identifier)
                delivered = (
                    self._delivered_notification(request_id, subscription) if subscription is not None else None
                )
                if subscription is None:
                    checks["pended_subscription_and_delivery"] = False
                    violations.append(
                        {
                            "code": "PENDED_WITHOUT_SUBSCRIPTION",
                            "subject_id": request_id,
                            "message": (
                                "Item is pended (A4) and the requestor's sending system has no active PAS "
                                "subscription, so the final result cannot be delivered."
                            ),
                            "citations": ["PAS IG §spec-51", "PAS IG §spec-58"],
                            "remedy": "create_subscription",
                            "exposure": "pended_result_undelivered",
                        }
                    )
                elif delivered is None:
                    checks["pended_subscription_and_delivery"] = False
                    violations.append(
                        {
                            "code": "PENDED_RESULT_UNDELIVERED",
                            "subject_id": request_id,
                            "message": "The pended result has no delivered subscription notification.",
                            "citations": ["PAS IG §spec-51", "PAS IG §spec-54"],
                            "remedy": "deliver_authorization_notification",
                            "exposure": "pended_result_undelivered",
                        }
                    )
            for notice_id in request.notice_ids:
                notice = self.config.decision_notices.get(notice_id)
                if notice is None:
                    continue
                if notice.notice_type in ADVERSE_NOTICE_TYPES and notice.content_missing:
                    checks["notice_content_completeness"] = False
                    violations.append(
                        {
                            "code": "NOTICE_CONTENT_INCOMPLETE",
                            "subject_id": notice.notice_id,
                            "message": (
                                "Adverse determination notice omits required content: "
                                + ", ".join(notice.content_missing)
                                + "."
                            ),
                            "citations": ["29 CFR 2560.503-1(g)(1)(i)-(vi)", "45 CFR 147.136(b)(2)"],
                            "remedy": "issue_decision_notice (corrected notice)",
                            "exposure": "deemed_exhaustion",
                        }
                    )
                if notice.oral_notification_at:
                    deadline = _add_days(notice.oral_notification_at, 3)
                    if notice.delivered_at and _parse_dt(notice.delivered_at) > _parse_dt(deadline):
                        checks["extension_notice_timeliness"] = False
                        violations.append(
                            {
                                "code": "ORAL_NOTICE_WRITTEN_LATE",
                                "subject_id": notice.notice_id,
                                "message": "The written notice did not follow the oral adverse determination within three days.",
                                "citations": ["29 CFR 2560.503-1(g)(2)"],
                                "remedy": "issue the written notice within three days of the oral notice",
                                "exposure": "deemed_exhaustion",
                            }
                        )
            authorization = self.config.authorizations.get(request.authorization_id or "")
            if authorization is not None:
                if authorization.status in ("voided", "superseded") and request.status in (
                    "certified",
                    "certified_partial",
                ):
                    checks["authorization_validity_cited"] = False
                    violations.append(
                        {
                            "code": "VOIDED_AUTHORIZATION_CITED",
                            "subject_id": request_id,
                            "message": f"Case still cites {authorization.authorization_number}, which is {authorization.status}.",
                            "citations": ["29 CFR 2560.503-1(b)(8)"],
                            "remedy": "void_authorization / re-issue the certification",
                            "exposure": "compliance_violation",
                        }
                    )
                end = authorization.validity_period.end
                if end and authorization.status == "active" and _safe_date(end) < as_of:
                    checks["authorization_validity_cited"] = False
                    violations.append(
                        {
                            "code": "EXPIRED_AUTHORIZATION_CITED",
                            "subject_id": authorization.authorization_id,
                            "message": f"Certification {authorization.authorization_number} expired on {end} and is still active.",
                            "citations": ["42 CFR 438.210(d)", "CMS-0057-F"],
                            "remedy": "void_authorization",
                            "exposure": "compliance_violation",
                        }
                    )

        for appeal_id in sorted(self.config.appeals):
            appeal = self.config.appeals[appeal_id]
            request = self.config.authorization_requests.get(appeal.request_id)
            if plan_type and request is not None and request.plan_type != plan_type:
                continue
            if appeal.decision_at is None:
                if now > _parse_dt(appeal.decision_due_at):
                    checks["appeal_timeliness_and_independence"] = False
                    violations.append(
                        {
                            "code": "APPEAL_CLOCK_MISSED",
                            "subject_id": appeal_id,
                            "message": f"The appeal decision clock ({appeal.clock_basis}) expired without a decision.",
                            "citations": [appeal.clock_basis],
                            "remedy": "record_appeal_decision",
                            "exposure": "deemed_exhaustion",
                        }
                    )
            elif appeal.within_timeframe is False:
                checks["appeal_timeliness_and_independence"] = False
                violations.append(
                    {
                        "code": "APPEAL_DECIDED_LATE",
                        "subject_id": appeal_id,
                        "message": "The appeal was decided outside its clock.",
                        "citations": [appeal.clock_basis],
                        "remedy": "re-decide within the appeal clock",
                        "exposure": "deemed_exhaustion",
                    }
                )
            if appeal.reviewer_id and appeal.reviewer_id in appeal.original_reviewer_ids:
                checks["appeal_timeliness_and_independence"] = False
                violations.append(
                    {
                        "code": "APPEAL_REVIEWER_NOT_INDEPENDENT",
                        "subject_id": appeal_id,
                        "message": "The appeal reviewer also decided or advised on the original determination.",
                        "citations": ["29 CFR 2560.503-1(h)(3)(ii)"],
                        "remedy": "reassign the appeal to an independent reviewer",
                        "exposure": "deemed_exhaustion",
                    }
                )
            medical_judgment = bool(request) and any(
                line.denial_reason_code in MEDICAL_JUDGMENT_REASONS for line in request.service_lines
            )
            if medical_judgment and appeal.decision_at and not appeal.consulting_clinician_id:
                checks["appeal_timeliness_and_independence"] = False
                violations.append(
                    {
                        "code": "APPEAL_CONSULTATION_MISSING",
                        "subject_id": appeal_id,
                        "message": "A medical-judgment appeal was decided without consulting an appropriate clinician.",
                        "citations": ["29 CFR 2560.503-1(h)(3)(iii)"],
                        "remedy": "record the consultation",
                        "exposure": "deemed_exhaustion",
                    }
                )
            if appeal.resolution == "uphold" and appeal.external_review is None:
                checks["external_review_completeness"] = False
                violations.append(
                    {
                        "code": "EXTERNAL_REVIEW_ROUTE_MISSING",
                        "subject_id": appeal_id,
                        "message": "An upheld denial carries no external-review request window or statement.",
                        "citations": ["45 CFR 147.136(d)"],
                        "remedy": "record_appeal_decision / refer_to_external_review",
                        "exposure": "external_review_right_lost",
                    }
                )
            external = appeal.external_review
            if external is not None and external.determination_due_at and external.outcome == "pending":
                if now > _parse_dt(external.determination_due_at):
                    checks["external_review_completeness"] = False
                    violations.append(
                        {
                            "code": "EXTERNAL_REVIEW_DECISION_MISSED",
                            "subject_id": appeal_id,
                            "message": "The IRO determination clock expired without a recorded determination.",
                            "citations": ["45 CFR 147.136(d)"],
                            "remedy": "record_external_review_determination",
                            "exposure": "compliance_violation",
                        }
                    )

        deadlines = self._sorted_deadlines()
        if plan_type:
            deadlines = [
                row
                for row in deadlines
                if row["kind"] != "initial_decision"
                or (
                    self.config.authorization_requests.get(row["subject_id"]) is not None
                    and self.config.authorization_requests[row["subject_id"]].plan_type == plan_type
                )
            ]
        exposures: Dict[str, int] = {}
        for row in deadlines:
            if row["status"] == "missed" and row["exposure"] != "none":
                exposures[row["exposure"]] = exposures.get(row["exposure"], 0) + 1
        totals = {
            "open_deadlines": len(deadlines),
            "at_risk": sum(1 for row in deadlines if row["status"] in ("at_risk", "due_soon")),
            "missed": sum(1 for row in deadlines if row["status"] == "missed"),
            "exposures": {key: exposures[key] for key in sorted(exposures)},
        }
        payload = {"as_of_date": as_of, "violations": violations, "totals": totals}
        if include_ok:
            payload["ok"] = sorted([name for name, passed in checks.items() if passed])
        return payload


TOOL_CLASS = PayerPriorAuthorizationDesk
