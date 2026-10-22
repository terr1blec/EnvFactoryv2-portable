"""ClinicalTrialSiteRegulatoryDesk.

A site-level clinical-trial regulatory ledger: the site's system of record for the study
protocol and its ClinicalTrials.gov projection, protocol amendments and their IRB
implementation gate, IRB submissions and determinations, informed-consent versions and
subject re-consent state, the subject enrollment ledger, the safety-event ledger with
expedited-reporting classification, and outbound registry submissions - all driven by
statutory clocks (21-day registration, annual verification, annual continuing review,
immediate / 7-day / 15-day safety reporting and the 5-working-day IRB windows).

All state lives in ``self.config`` (one Pydantic v2 model).  Time is the ``current_time``
string in state; every window is computed with pure calendar/working-day arithmetic.
"""

from __future__ import annotations

import re
from calendar import monthrange
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Date helpers (pure and deterministic - no wall clock is ever consulted)
# --------------------------------------------------------------------------------------

def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def _iso(value: date) -> str:
    return value.isoformat()


def _add_days(value: str, days: int) -> str:
    return _iso(_parse_date(value) + timedelta(days=days))


def _add_months(value: str, months: int) -> str:
    base = _parse_date(value)
    total = base.year * 12 + (base.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    day = min(base.day, monthrange(year, month)[1])
    return "%04d-%02d-%02d" % (year, month, day)


def _add_working_days(value: str, days: int) -> str:
    current = _parse_date(value)
    counted = 0
    while counted < days:
        current += timedelta(days=1)
        if current.weekday() < 5:
            counted += 1
    return _iso(current)


def _days_between(start: str, end: str) -> int:
    return (_parse_date(end) - _parse_date(start)).days


def _is_date(value: Optional[str]) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        _parse_date(value)
    except ValueError:
        return False
    return True


_CONSENT_VERSION_PATTERN = re.compile(r"^\d+\.\d+$")
_NCT_ID_PATTERN = re.compile(r"^NCT\d{8}$")


def _string_list(value: Optional[List[str]]) -> Optional[List[str]]:
    """Validate a list-of-strings argument, returning None when it is malformed."""
    if value is None:
        return []
    if not isinstance(value, (list, tuple)):
        return None
    items: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            return None
        items.append(item)
    return items


def _version_key(version_id: str) -> List[int]:
    raw = version_id[4:] if version_id.startswith("ICF-") else version_id
    keys: List[int] = []
    for chunk in raw.split("."):
        keys.append(int(chunk) if chunk.isdigit() else 0)
    return keys


def _classify(is_serious: bool, is_expected: bool, reasonable_possibility: bool,
              fatal_or_life_threatening: bool) -> str:
    if not is_serious:
        return "NONSERIOUS"
    if is_expected:
        return "SERIOUS_EXPECTED"
    if reasonable_possibility:
        if fatal_or_life_threatening:
            return "UNEXPECTED_FATAL_OR_LIFE_THREATENING_SUSPECTED"
        return "SERIOUS_UNEXPECTED_SUSPECTED"
    return "SERIOUS_UNRELATED"


def _compute_applicable_clinical_trial(study_type: str, phase: str, drug: bool, device: bool) -> bool:
    """42 CFR 11.22(b): interventional, non-phase-1 drug or a device, FDA-regulated product."""
    if study_type != "INTERVENTIONAL":
        return False
    if not (drug or device):
        return False
    if drug and not device and phase in ("EARLY_PHASE1", "PHASE1"):
        return False
    return True


# --------------------------------------------------------------------------------------
# Controlled vocabularies and the statutory deadline table
# --------------------------------------------------------------------------------------

REFERENCE_TABLES: Dict[str, List[str]] = {
    "study_type": ["INTERVENTIONAL", "OBSERVATIONAL", "EXPANDED_ACCESS"],
    "phase": ["EARLY_PHASE1", "PHASE1", "PHASE2", "PHASE3", "PHASE4", "NA"],
    "primary_purpose": [
        "TREATMENT", "PREVENTION", "DIAGNOSTIC", "SUPPORTIVE_CARE", "SCREENING",
        "HEALTH_SERVICES_RESEARCH", "BASIC_SCIENCE", "DEVICE_FEASIBILITY", "OTHER",
    ],
    "overall_recruitment_status": [
        "NOT_YET_RECRUITING", "RECRUITING", "ENROLLING_BY_INVITATION", "ACTIVE_NOT_RECRUITING",
        "SUSPENDED", "TERMINATED", "WITHDRAWN", "COMPLETED", "UNKNOWN",
    ],
    "intervention_type": [
        "DRUG", "DEVICE", "BIOLOGICAL", "COMBINATION_PRODUCT", "PROCEDURE", "RADIATION",
        "DIAGNOSTIC_TEST", "BEHAVIORAL", "GENETIC", "DIETARY_SUPPLEMENT", "OTHER",
    ],
    "study_site_status": ["NOT_ACTIVATED", "ACTIVE", "ENROLLMENT_PAUSED", "SUSPENDED", "CLOSED"],
    "responsible_party": ["SPONSOR", "PRINCIPAL_INVESTIGATOR", "SPONSOR_INVESTIGATOR"],
    "amendment_type": ["CHANGE_IN_PROTOCOL", "NEW_PROTOCOL", "NEW_INVESTIGATOR"],
    "amendment_status": [
        "DRAFT", "SUBMITTED", "IRB_PENDING", "APPROVED", "DEFERRED", "DISAPPROVED", "IMPLEMENTED",
        "IMPLEMENTED_UNDER_EMERGENCY_EXCEPTION", "WITHDRAWN",
    ],
    "amendment_change_category": [
        "DOSAGE_OR_EXPOSURE_INCREASE", "SUBJECT_NUMBER_INCREASE", "DESIGN_CHANGE",
        "NEW_MONITORING_TEST", "DROPPED_SAFETY_TEST", "ELIGIBILITY_CHANGE", "CONSENT_REVISION",
        "ADMINISTRATIVE",
    ],
    "irb_submission_type": [
        "INITIAL_REVIEW", "AMENDMENT", "AMENDMENT_REVIEW", "CONTINUING_REVIEW", "CONSENT_REVISION",
        "REPORTABLE_NEW_INFORMATION", "UNANTICIPATED_PROBLEM", "PROTOCOL_DEVIATION",
        "NONCOMPLIANCE", "SAFETY_REPORT_FORWARD", "STUDY_CLOSURE",
    ],
    "review_type": ["CONVENED", "EXPEDITED", "EXEMPT"],
    "determination": [
        "PENDING", "APPROVED", "APPROVED_WITH_MODIFICATIONS", "DEFERRED", "DISAPPROVED",
        "SUSPENDED", "TERMINATED",
    ],
    "consent_version_state": ["DRAFT", "SUBMITTED", "APPROVED", "ACTIVE", "SUPERSEDED", "WITHDRAWN"],
    "subject_status": [
        "SCREENING", "SCREEN_FAILURE", "ENROLLED", "ON_TREATMENT", "COMPLETED", "WITHDRAWN",
        "LOST_TO_FOLLOW_UP",
    ],
    "severity": ["MILD", "MODERATE", "SEVERE"],
    "seriousness_criteria": [
        "DEATH", "LIFE_THREATENING", "INPATIENT_HOSPITALIZATION", "PROLONGED_HOSPITALIZATION",
        "PERSISTENT_OR_SIGNIFICANT_DISABILITY", "CONGENITAL_ANOMALY", "IMPORTANT_MEDICAL_EVENT",
    ],
    "causality": [
        "NOT_RELATED", "UNLIKELY_RELATED", "POSSIBLY_RELATED", "PROBABLY_RELATED", "DEFINITELY_RELATED",
    ],
    "safety_classification": [
        "SERIOUS_UNEXPECTED_SUSPECTED", "UNEXPECTED_FATAL_OR_LIFE_THREATENING_SUSPECTED",
        "SERIOUS_EXPECTED", "SERIOUS_UNRELATED", "NONSERIOUS",
    ],
    "sponsor_ind_classification": ["7_CALENDAR_DAY", "15_CALENDAR_DAY", "NOT_REPORTABLE"],
    "registry_submission_type": ["REGISTRATION", "UPDATE", "RESULTS"],
    "registry_submission_status": ["PENDING_REVIEW", "PROBLEM", "RELEASED", "REJECTED"],
    "change_reason": [
        "SIGNIFICANT_STATUS_CHANGE", "PROTOCOL_AMENDMENT_APPROVED", "ANNUAL_VERIFICATION",
        "ENROLLMENT_UPDATE", "CORRECTION", "RESULTS_SUBMISSION",
    ],
    "delay_certification": ["NONE", "NEW_USE", "INITIAL_APPROVAL"],
    "deadline_category": [
        "REGISTRATION", "RESULTS", "RECORD_VERIFICATION", "IRB_CONTINUING_REVIEW",
        "AMENDMENT_IMPLEMENTATION", "CONSENT_RECONSENT", "SAFETY_REPORTING", "REGISTRY_UPDATE",
    ],
}

DEADLINE_RULES: List[Dict[str, str]] = [
    {"obligation": "Register applicable clinical trial", "window": "21 calendar days after first human subject enrolled",
     "basis": "first_enrollment_date", "regulation": "42 CFR 11.24(a), 11.22(a)(3)"},
    {"obligation": "Post registration information", "window": "<= 30 calendar days after submission",
     "basis": "submitted_date", "regulation": "42 CFR 11.35(a)"},
    {"obligation": "Submit results information", "window": "1 year after primary completion date",
     "basis": "primary_completion_date", "regulation": "42 CFR 11.44(a)"},
    {"obligation": "Certified delay limit", "window": "2 years after certification",
     "basis": "certification_submitted_date", "regulation": "42 CFR 11.44(b)(2), (c)(2)"},
    {"obligation": "Post results information", "window": "<= 30 calendar days after submission",
     "basis": "submitted_date", "regulation": "42 CFR 11.52"},
    {"obligation": "Report emergency use of a test article to IRB", "window": "5 working days",
     "basis": "use_date", "regulation": "21 CFR 56.104(c)"},
    {"obligation": "Notify sponsor of serious adverse event", "window": "immediately",
     "basis": "awareness_date", "regulation": "21 CFR 312.64(b)"},
    {"obligation": "IND safety report (serious + unexpected + suspected)", "window": "<= 15 calendar days after sponsor determination",
     "basis": "determination date", "regulation": "21 CFR 312.32(c)(1)"},
    {"obligation": "IND safety report (unexpected fatal/life-threatening suspected reaction)", "window": "<= 7 calendar days after initial receipt",
     "basis": "sponsor receipt date", "regulation": "21 CFR 312.32(c)(2)"},
    {"obligation": "IND safety report after reclassification", "window": "<= 15 calendar days after determination",
     "basis": "determination date", "regulation": "21 CFR 312.32(d)(3)"},
    {"obligation": "Notify FDA of new investigator", "window": "<= 30 days after investigator added",
     "basis": "new_investigator_added_date", "regulation": "21 CFR 312.30(c)"},
    {"obligation": "Continuing review", "window": "at least once per year",
     "basis": "irb_approval_expiration_date", "regulation": "21 CFR 56.109(f)"},
    {"obligation": "Registry record update after significant change", "window": "<= 30 calendar days",
     "basis": "change date", "regulation": "42 CFR 11.64(a)(1)(B)"},
    {"obligation": "Record verification", "window": "not less than every 12 months",
     "basis": "last_verification_date", "regulation": "42 CFR 11.64(a)(1)(A), (e)"},
    {"obligation": "Extension request for results", "window": "must precede the deadline",
     "basis": "results_due_date", "regulation": "42 CFR 11.44(e)(1)(i)"},
    {"obligation": "Appeal of denied extension/waiver", "window": "<= 30 calendar days after notification",
     "basis": "notification date", "regulation": "42 CFR 11.44(e)(3)(i), 11.54(b)(1)"},
]

SUBJECT_ENROLLED_STATUSES = ("ENROLLED", "ON_TREATMENT", "COMPLETED", "WITHDRAWN", "LOST_TO_FOLLOW_UP")
AMENDMENT_TERMINAL_STATUSES = ("IMPLEMENTED", "IMPLEMENTED_UNDER_EMERGENCY_EXCEPTION", "WITHDRAWN")
DETERMINATIONS = (
    "APPROVED", "APPROVED_WITH_MODIFICATIONS", "DEFERRED", "DISAPPROVED", "SUSPENDED", "TERMINATED",
)
DEADLINE_CATEGORIES = tuple(REFERENCE_TABLES["deadline_category"])


# --------------------------------------------------------------------------------------
# Database schema - Pydantic v2 models
# --------------------------------------------------------------------------------------

class Intervention(BaseModel):
    """One intervention listed in the registry record (11.28(a)(2)(i)(J)-(M))."""

    name: str = Field(default="", description="Name of the intervention")
    other_names: List[str] = Field(default_factory=list, description="Other names for the intervention")
    type: str = Field(default="OTHER", description="Intervention type from the intervention-type table")
    description: str = Field(default="", description="Description of the intervention")


class IrbOfRecord(BaseModel):
    """The reviewing IRB and its registration."""

    name: str = Field(default="", description="Name of the IRB of record")
    registration_number: str = Field(default="", description="OHRP/FDA IRB registration number")
    review_panels: List[str] = Field(default_factory=list, description="Review panels of the IRB")


class PrincipalInvestigator(BaseModel):
    """The site's principal investigator."""

    name: str = Field(default="", description="Principal investigator name")
    official_title: str = Field(default="", description="Official academic title")
    affiliation: str = Field(default="", description="Institutional affiliation")
    form_1572_on_file: bool = Field(default=False, description="Whether FDA Form 1572 is on file")


class PolicyWindows(BaseModel):
    """The site policy windows that parameterize every deadline computation."""

    sae_notification_window_hours: int = Field(default=24, ge=0, description="Site-to-sponsor SAE notification window in hours")
    irb_report_window_working_days: int = Field(default=5, ge=0, description="Site-to-IRB reporting window in working days")
    reconsent_window_days: int = Field(default=30, ge=0, description="Re-consent window in calendar days")
    record_update_window_days: int = Field(default=30, ge=0, description="Registry record update window in calendar days")
    results_year_months: int = Field(default=12, ge=0, description="Results deadline in months after primary completion")


class SiteProfile(BaseModel):
    """Institutional configuration, policy windows and the simulated clock (read-only)."""

    institution_name: str = Field(default="", description="Site institution name")
    fwa_number: str = Field(default="", description="OHRP Federalwide Assurance number")
    irb_of_record: IrbOfRecord = Field(default_factory=IrbOfRecord, description="The reviewing IRB")
    principal_investigator: PrincipalInvestigator = Field(default_factory=PrincipalInvestigator, description="The principal investigator")
    policy_windows: PolicyWindows = Field(default_factory=PolicyWindows, description="Site policy windows")
    today: str = Field(default="2026-03-02", description="Simulated current date (YYYY-MM-DD)")


class Study(BaseModel):
    """The site's protocol record and ClinicalTrials.gov projection, carrying the site clocks."""

    study_id: str = Field(default="", pattern=r"^STD-\d{4}-\d{3}$", description="Site record id, e.g. STD-2026-014")
    protocol_number: str = Field(default="", description="Unique protocol identification number (11.28(a)(2)(iv)(A))")
    nct_id: Optional[str] = Field(default=None, pattern=r"^NCT\d{8}$", description="Registry id, set when registration is released")
    brief_title: str = Field(default="", max_length=300, description="Brief title, at most 300 characters (11.28(a)(2)(i)(A))")
    official_title: str = Field(default="", description="Official title (11.28(a)(2)(i)(B))")
    brief_summary: str = Field(default="", description="Brief summary in CommonMark (11.28(a)(2)(i)(C))")
    study_type: str = Field(default="INTERVENTIONAL", description="INTERVENTIONAL | OBSERVATIONAL | EXPANDED_ACCESS")
    phase: str = Field(default="NA", description="EARLY_PHASE1 | PHASE1 | PHASE2 | PHASE3 | PHASE4 | NA")
    primary_purpose: str = Field(default="TREATMENT", description="Primary purpose (11.28(a)(2)(i)(D))")
    conditions: List[str] = Field(default_factory=list, description="Conditions studied, at least one (11.28(a)(2)(i)(I))")
    interventions: List[Intervention] = Field(default_factory=list, description="Interventions studied")
    studies_fda_regulated_drug: bool = Field(default=False, description="Whether the study uses an FDA-regulated drug")
    studies_fda_regulated_device: bool = Field(default=False, description="Whether the study uses an FDA-regulated device")
    ind_number: Optional[str] = Field(default=None, pattern=r"^(IND \d{6}, (CDER|CBER))$", description="IND number, or null")
    lead_sponsor_name: str = Field(default="", description="Lead sponsor name (11.28(a)(2)(iii)(A))")
    responsible_party: str = Field(default="SPONSOR", description="SPONSOR | PRINCIPAL_INVESTIGATOR | SPONSOR_INVESTIGATOR")
    site_status: str = Field(default="NOT_ACTIVATED", description="NOT_ACTIVATED | ACTIVE | ENROLLMENT_PAUSED | SUSPENDED | CLOSED")
    overall_recruitment_status: str = Field(default="NOT_YET_RECRUITING", description="Registry recruitment status")
    is_applicable_clinical_trial: bool = Field(default=False, description="Computed from 42 CFR 11.22(b)")
    irb_approval_expiration_date: Optional[str] = Field(default=None, description="Date the study IRB approval lapses (56.109(f))")
    first_enrollment_date: Optional[str] = Field(default=None, description="Set once, from the first enrolled subject")
    registration_due_date: Optional[str] = Field(default=None, description="first_enrollment_date plus 21 calendar days (11.24(a))")
    registration_released_date: Optional[str] = Field(default=None, description="Posting date of the registration (11.35(a))")
    primary_completion_date: Optional[str] = Field(default=None, description="Primary completion date (11.10(b))")
    completion_date: Optional[str] = Field(default=None, description="Study completion date (11.10(b))")
    results_due_date: Optional[str] = Field(default=None, description="primary_completion_date plus 1 year (11.44(a))")
    enrollment_actual: int = Field(default=0, ge=0, description="Recorded enrolled subject count")
    last_verification_date: Optional[str] = Field(default=None, description="Registry Record Verification Date")
    next_verification_due_date: Optional[str] = Field(default=None, description="last_verification_date plus 12 months (11.64(e))")


class ProtocolAmendment(BaseModel):
    """A change in the protocol requiring FDA and IRB handling before implementation (21 CFR 312.30)."""

    amendment_id: str = Field(default="", pattern=r"^AMD-\d{4}-\d{3}$", description="Site record id, e.g. AMD-2026-004")
    study_id: str = Field(default="", description="Owning study")
    amendment_number: int = Field(default=0, ge=0, description="Sequential per study, auto-assigned")
    amendment_type: str = Field(default="CHANGE_IN_PROTOCOL", description="CHANGE_IN_PROTOCOL | NEW_PROTOCOL | NEW_INVESTIGATOR")
    description: str = Field(default="", description="Brief description of the change (312.30(d)(1)(ii))")
    change_categories: List[str] = Field(default_factory=list, description="312.30(b)(1) change categories")
    significantly_affects_safety: bool = Field(default=False, description="312.30(b)(1) safety trigger")
    increases_risk_to_subjects: bool = Field(default=False, description="Drives mandatory re-consent")
    submitted_to_fda_date: Optional[str] = Field(default=None, description="FDA submission date (312.30(b)(2)(i)(a))")
    new_investigator_name: Optional[str] = Field(default=None, description="Required when amendment_type is NEW_INVESTIGATOR")
    new_investigator_added_date: Optional[str] = Field(default=None, description="Date the investigator was added (312.30(c))")
    fda_notification_due_date: Optional[str] = Field(default=None, description="new_investigator_added_date plus 30 days (312.30(c))")
    irb_submission_id: Optional[str] = Field(default=None, description="Linked IRB submission")
    irb_approval_date: Optional[str] = Field(default=None, description="IRB approval date (312.30(b)(2)(i)(b))")
    status: str = Field(default="DRAFT", description="Amendment lifecycle status")
    implementation_date: Optional[str] = Field(default=None, description="Date implemented")
    emergency_exception: bool = Field(default=False, description="Implemented to eliminate an apparent immediate hazard")
    irb_notification_date: Optional[str] = Field(default=None, description="IRB report date for emergency use (56.104(c))")


class IrbSubmission(BaseModel):
    """One submission to the reviewing IRB and its recorded determination (21 CFR 56)."""

    submission_id: str = Field(default="", pattern=r"^IRB-\d{4}-\d{4}$", description="Site record id, e.g. IRB-2026-0091")
    study_id: str = Field(default="", description="Owning study")
    amendment_id: Optional[str] = Field(default=None, description="Source amendment, when any")
    consent_version_id: Optional[str] = Field(default=None, description="Source consent version, when any")
    safety_event_id: Optional[str] = Field(default=None, description="Source safety event, when any")
    submission_type: str = Field(default="INITIAL_REVIEW", description="One of the irb_submission_type values")
    review_type: str = Field(default="CONVENED", description="CONVENED | EXPEDITED | EXEMPT")
    submitted_date: str = Field(default="", description="Date submitted to the IRB")
    determination: str = Field(default="PENDING", description="IRB determination")
    determination_date: Optional[str] = Field(default=None, description="Date of the determination")
    required_modifications: List[str] = Field(default_factory=list, description="Modifications required by the IRB (56.109(e))")
    approval_expiration_date: Optional[str] = Field(default=None, description="Lapse date (56.109(f))")
    next_continuing_review_due_date: Optional[str] = Field(default=None, description="Equal to approval_expiration_date")
    reported_to_fda_date: Optional[str] = Field(default=None, description="FDA report date (56.108(b))")
    reported_to_institutional_officials_date: Optional[str] = Field(default=None, description="Institutional-official report date (56.113)")


class ConsentVersion(BaseModel):
    """An IRB-approved informed-consent document version (21 CFR 50.25, 50.27)."""

    consent_version_id: str = Field(default="", pattern=r"^ICF-\d+\.\d+$", description="Site record id, e.g. ICF-3.0")
    study_id: str = Field(default="", description="Owning study")
    version: str = Field(default="", description="Version label, e.g. 3.0")
    version_date: str = Field(default="", description="Date of the version")
    irb_approval_date: Optional[str] = Field(default=None, description="IRB approval date")
    effective_date: Optional[str] = Field(default=None, description="Start of permitted use")
    superseded: bool = Field(default=False, description="Set when a newer version becomes effective")
    includes_registry_statement: bool = Field(default=False, description="50.25(c) registry statement present")
    amendment_id: Optional[str] = Field(default=None, description="Amendment that forced the revision")
    requires_reconsent: bool = Field(default=False, description="Whether enrolled subjects must re-consent")
    reconsent_due_date: Optional[str] = Field(default=None, description="effective_date plus the policy re-consent window")
    state: str = Field(default="DRAFT", description="DRAFT | SUBMITTED | APPROVED | ACTIVE | SUPERSEDED | WITHDRAWN")


class ConsentEvent(BaseModel):
    """One entry of a subject's consent history."""

    consent_version_id: str = Field(default="", description="Consent version signed")
    date: str = Field(default="", description="Date signed")


class Subject(BaseModel):
    """The site's enrollment and consent ledger."""

    subject_id: str = Field(default="", pattern=r"^STD-\d{4}-\d{3}-\d{4}$", description="Site screening number")
    study_id: str = Field(default="", description="Owning study")
    status: str = Field(default="SCREENING", description="Subject status")
    consented_version_id: str = Field(default="", description="Consent version signed at first consent")
    consented_date: str = Field(default="", description="Date the subject signed the ICF")
    current_consent_version_id: str = Field(default="", description="Version currently in force")
    consent_history: List[ConsentEvent] = Field(default_factory=list, description="Every consent signature recorded")
    reconsent_date: Optional[str] = Field(default=None, description="Date of the most recent re-consent")
    reconsent_required: bool = Field(default=False, description="Computed: an ACTIVE requiring version is newer")
    reconsent_due_date: Optional[str] = Field(default=None, description="Copied from the active version's due date")
    enrollment_date: Optional[str] = Field(default=None, description="Set when the subject becomes ENROLLED")
    arm: Optional[str] = Field(default=None, description="Registry arm label")
    withdrawal_reason: Optional[str] = Field(default=None, description="Required when status is WITHDRAWN")
    status_change_date: str = Field(default="", description="Date of the latest status change")


class SafetyReportEntry(BaseModel):
    """One IND safety report entry for a safety event (312.32(d)(2))."""

    report_type: str = Field(default="INITIAL", description="INITIAL | FOLLOW_UP")
    date: str = Field(default="", description="Date of the report")
    summary: str = Field(default="", description="Summary of the report")


class SafetyEvent(BaseModel):
    """The site's AE/SAE record with its classification and reporting chains."""

    safety_event_id: str = Field(default="", pattern=r"^SAE-\d{4}-\d{4}$", description="Site record id, e.g. SAE-2026-0031")
    study_id: str = Field(default="", description="Owning study")
    subject_id: str = Field(default="", description="Subject in whom the event occurred")
    event_term: str = Field(default="", description="Verbatim reported term")
    onset_date: str = Field(default="", description="Date of event onset")
    awareness_date: str = Field(default="", description="Site's first receipt of the information")
    severity: str = Field(default="MILD", description="MILD | MODERATE | SEVERE")
    is_serious: bool = Field(default=False, description="Whether the event meets the 312.32(a) serious definition")
    seriousness_criteria: List[str] = Field(default_factory=list, description="312.32(a) seriousness criteria")
    is_expected: bool = Field(default=True, description="Inverse of the 312.32(a) unexpected test")
    causality: str = Field(default="NOT_RELATED", description="Investigator causality assessment")
    has_reasonable_possibility: bool = Field(default=False, description="Computed reasonable possibility (312.32(a))")
    is_fatal_or_life_threatening: bool = Field(default=False, description="Computed from the seriousness criteria")
    classification: str = Field(default="NONSERIOUS", description="Computed reportability classification")
    sponsor_notification_required: bool = Field(default=False, description="Computed equal to is_serious (312.64(b))")
    sponsor_notification_date: Optional[str] = Field(default=None, description="Date the site notified the sponsor")
    sponsor_notification_due_date: Optional[str] = Field(default=None, description="awareness_date plus the policy window")
    sponsor_ind_report_received_date: Optional[str] = Field(default=None, description="Inbound IND safety report date")
    sponsor_ind_classification: Optional[str] = Field(default=None, description="7_CALENDAR_DAY | 15_CALENDAR_DAY | NOT_REPORTABLE")
    sponsor_fda_submission_date: Optional[str] = Field(default=None, description="Sponsor's FDA submission date")
    irb_forward_due_date: Optional[str] = Field(default=None, description="received date plus the IRB report window")
    irb_submission_id: Optional[str] = Field(default=None, description="IRB submission created by forwarding")
    reports: List[SafetyReportEntry] = Field(default_factory=list, description="IND safety report chain")


class ExtensionRequest(BaseModel):
    """A 42 CFR 11.44(e) good-cause extension request for the results deadline."""

    requested_date: str = Field(default="", description="Date the extension was requested")
    reason: str = Field(default="", description="Good-cause reason for the extension")
    estimate_submission_date: Optional[str] = Field(default=None, description="Anticipated results submission date")
    decision: str = Field(default="PENDING", description="PENDING | GRANTED | DENIED")
    new_deadline_date: Optional[str] = Field(default=None, description="Deadline after the decision")


class RegistrySubmission(BaseModel):
    """An outbound ClinicalTrials.gov record submission with its regulated deadline."""

    registry_submission_id: str = Field(default="", pattern=r"^RS-\d{4}-\d{4}$", description="Site record id, e.g. RS-2026-0021")
    study_id: str = Field(default="", description="Owning study")
    submission_type: str = Field(default="UPDATE", description="REGISTRATION | UPDATE | RESULTS")
    change_reason: str = Field(default="CORRECTION", description="11.64(a) change reason")
    trigger_date: Optional[str] = Field(default=None, description="Date of the change event; required for UPDATE")
    fields_changed: List[str] = Field(default_factory=list, description="Dotted protocolSection paths that changed")
    deadline_date: Optional[str] = Field(default=None, description="The regulated deadline for this submission")
    submitted_date: str = Field(default="", description="Date the submission was transmitted")
    status: str = Field(default="PENDING_REVIEW", description="PENDING_REVIEW | PROBLEM | RELEASED | REJECTED")
    released_date: Optional[str] = Field(default=None, description="Posting date (11.35(a), 11.52)")
    posting_due_date: Optional[str] = Field(default=None, description="submitted_date plus 30 calendar days")
    delay_certification: str = Field(default="NONE", description="NONE | NEW_USE | INITIAL_APPROVAL")
    certification_submitted_date: Optional[str] = Field(default=None, description="Required when a certification is filed")
    extension_request: Optional[ExtensionRequest] = Field(default=None, description="11.44(e) extension request, when any")
    on_time: bool = Field(default=True, description="Computed: submitted_date not after deadline_date")


# --------------------------------------------------------------------------------------
# Seed fixtures - deterministic starting state (identity + supporting history)
# --------------------------------------------------------------------------------------

def _seed_site_profile() -> SiteProfile:
    return SiteProfile(
        institution_name="Example University Medical Center",
        fwa_number="FWA00012345",
        irb_of_record=IrbOfRecord(
            name="Example IRB",
            registration_number="IRB00001234",
            review_panels=["Panel A", "Panel B"],
        ),
        principal_investigator=PrincipalInvestigator(
            name="Jane Doe, MD",
            official_title="Professor of Medicine",
            affiliation="Example University",
            form_1572_on_file=True,
        ),
        policy_windows=PolicyWindows(),
        today="2026-03-02",
    )


def _seed_studies() -> Dict[str, Study]:
    study_014 = Study(
        study_id="STD-2026-014",
        protocol_number="SITE-2026-014",
        nct_id="NCT06123456",
        brief_title="A Phase 3 Study of Drug X in Adults With Condition Y",
        official_title="A Randomized, Double-Blind, Placebo-Controlled Phase 3 Study of Drug X in Adults With Condition Y",
        brief_summary="This study compares Drug X with placebo in adults with Condition Y.",
        study_type="INTERVENTIONAL",
        phase="PHASE3",
        primary_purpose="TREATMENT",
        conditions=["Condition Y"],
        interventions=[Intervention(name="Drug X", other_names=["DX-101"], type="DRUG", description="Oral tablet, 50 mg")],
        studies_fda_regulated_drug=True,
        studies_fda_regulated_device=False,
        ind_number="IND 123456, CDER",
        lead_sponsor_name="Example Pharma, Inc.",
        responsible_party="SPONSOR",
        site_status="ACTIVE",
        overall_recruitment_status="RECRUITING",
        is_applicable_clinical_trial=True,
        irb_approval_expiration_date="2026-12-10",
        first_enrollment_date="2026-01-12",
        registration_due_date="2026-02-02",
        registration_released_date="2026-02-20",
        primary_completion_date="2027-06-30",
        completion_date="2027-12-31",
        results_due_date="2028-06-30",
        enrollment_actual=2,
        last_verification_date="2026-02-20",
        next_verification_due_date="2027-02-20",
    )
    study_021 = Study(
        study_id="STD-2026-021",
        protocol_number="SITE-2026-021",
        nct_id=None,
        brief_title="An Open-Label Study of Drug Z in Adults With Condition W",
        official_title="An Open-Label Phase 2 Study of Drug Z in Adults With Condition W",
        brief_summary="This study evaluates Drug Z in adults with Condition W.",
        study_type="INTERVENTIONAL",
        phase="PHASE2",
        primary_purpose="TREATMENT",
        conditions=["Condition W"],
        interventions=[Intervention(name="Drug Z", other_names=["DZ-201"], type="DRUG", description="Oral capsule, 25 mg")],
        studies_fda_regulated_drug=True,
        studies_fda_regulated_device=False,
        ind_number=None,
        lead_sponsor_name="Example Pharma, Inc.",
        responsible_party="SPONSOR",
        site_status="ACTIVE",
        overall_recruitment_status="NOT_YET_RECRUITING",
        is_applicable_clinical_trial=True,
        irb_approval_expiration_date="2027-01-28",
        primary_completion_date="2027-03-31",
        completion_date="2027-09-30",
        results_due_date="2028-03-31",
        enrollment_actual=0,
    )
    return {study_014.study_id: study_014, study_021.study_id: study_021}


def _seed_amendments() -> Dict[str, ProtocolAmendment]:
    amendment = ProtocolAmendment(
        amendment_id="AMD-2026-004",
        study_id="STD-2026-014",
        amendment_number=4,
        amendment_type="CHANGE_IN_PROTOCOL",
        description="Add a new monitoring laboratory test",
        change_categories=["NEW_MONITORING_TEST"],
        significantly_affects_safety=True,
        increases_risk_to_subjects=False,
        submitted_to_fda_date="2026-02-10",
        irb_submission_id="IRB-2026-0091",
        status="IRB_PENDING",
    )
    return {amendment.amendment_id: amendment}


def _seed_irb_submissions() -> Dict[str, IrbSubmission]:
    first = IrbSubmission(
        submission_id="IRB-2026-0030",
        study_id="STD-2026-014",
        consent_version_id="ICF-2.0",
        submission_type="INITIAL_REVIEW",
        review_type="CONVENED",
        submitted_date="2025-12-01",
        determination="APPROVED",
        determination_date="2025-12-10",
        approval_expiration_date="2026-12-10",
        next_continuing_review_due_date="2026-12-10",
    )
    second = IrbSubmission(
        submission_id="IRB-2026-0075",
        study_id="STD-2026-021",
        consent_version_id="ICF-1.0",
        submission_type="INITIAL_REVIEW",
        review_type="CONVENED",
        submitted_date="2026-01-10",
        determination="APPROVED",
        determination_date="2026-01-28",
        approval_expiration_date="2027-01-28",
        next_continuing_review_due_date="2027-01-28",
    )
    pending = IrbSubmission(
        submission_id="IRB-2026-0091",
        study_id="STD-2026-014",
        amendment_id="AMD-2026-004",
        submission_type="AMENDMENT",
        review_type="CONVENED",
        submitted_date="2026-02-05",
        determination="PENDING",
    )
    return {first.submission_id: first, second.submission_id: second, pending.submission_id: pending}


def _seed_consent_versions() -> Dict[str, ConsentVersion]:
    icf_2 = ConsentVersion(
        consent_version_id="ICF-2.0",
        study_id="STD-2026-014",
        version="2.0",
        version_date="2025-12-05",
        irb_approval_date="2025-12-10",
        effective_date="2025-12-10",
        superseded=False,
        includes_registry_statement=True,
        requires_reconsent=False,
        state="ACTIVE",
    )
    icf_1 = ConsentVersion(
        consent_version_id="ICF-1.0",
        study_id="STD-2026-021",
        version="1.0",
        version_date="2026-01-20",
        irb_approval_date="2026-01-28",
        effective_date="2026-02-01",
        superseded=False,
        includes_registry_statement=True,
        requires_reconsent=False,
        state="ACTIVE",
    )
    return {icf_2.consent_version_id: icf_2, icf_1.consent_version_id: icf_1}


def _seed_subjects() -> Dict[str, Subject]:
    first = Subject(
        subject_id="STD-2026-014-0001",
        study_id="STD-2026-014",
        status="ENROLLED",
        consented_version_id="ICF-2.0",
        consented_date="2026-01-12",
        current_consent_version_id="ICF-2.0",
        consent_history=[ConsentEvent(consent_version_id="ICF-2.0", date="2026-01-12")],
        enrollment_date="2026-01-12",
        arm="Drug X",
        status_change_date="2026-01-12",
    )
    second = Subject(
        subject_id="STD-2026-014-0002",
        study_id="STD-2026-014",
        status="ON_TREATMENT",
        consented_version_id="ICF-2.0",
        consented_date="2026-01-20",
        current_consent_version_id="ICF-2.0",
        consent_history=[ConsentEvent(consent_version_id="ICF-2.0", date="2026-01-20")],
        enrollment_date="2026-01-20",
        arm="Placebo",
        status_change_date="2026-01-27",
    )
    third = Subject(
        subject_id="STD-2026-014-0003",
        study_id="STD-2026-014",
        status="SCREEN_FAILURE",
        consented_version_id="ICF-2.0",
        consented_date="2026-02-01",
        current_consent_version_id="ICF-2.0",
        consent_history=[ConsentEvent(consent_version_id="ICF-2.0", date="2026-02-01")],
        status_change_date="2026-02-05",
    )
    return {first.subject_id: first, second.subject_id: second, third.subject_id: third}


def _seed_safety_events() -> Dict[str, SafetyEvent]:
    event = SafetyEvent(
        safety_event_id="SAE-2026-0031",
        study_id="STD-2026-014",
        subject_id="STD-2026-014-0002",
        event_term="Hepatic necrosis",
        onset_date="2026-02-20",
        awareness_date="2026-02-26",
        severity="SEVERE",
        is_serious=True,
        seriousness_criteria=["INPATIENT_HOSPITALIZATION", "IMPORTANT_MEDICAL_EVENT"],
        is_expected=False,
        causality="POSSIBLY_RELATED",
        has_reasonable_possibility=True,
        is_fatal_or_life_threatening=False,
        classification="SERIOUS_UNEXPECTED_SUSPECTED",
        sponsor_notification_required=True,
        sponsor_notification_date=None,
        sponsor_notification_due_date="2026-02-27",
        reports=[SafetyReportEntry(report_type="INITIAL", date="2026-02-26", summary="Initial notification")],
    )
    return {event.safety_event_id: event}


def _seed_registry_submissions() -> Dict[str, RegistrySubmission]:
    registration = RegistrySubmission(
        registry_submission_id="RS-2026-0021",
        study_id="STD-2026-014",
        submission_type="REGISTRATION",
        change_reason="SIGNIFICANT_STATUS_CHANGE",
        trigger_date=None,
        fields_changed=[],
        deadline_date="2026-02-02",
        submitted_date="2026-01-29",
        status="RELEASED",
        released_date="2026-02-20",
        posting_due_date="2026-02-28",
        delay_certification="NONE",
        on_time=True,
    )
    return {registration.registry_submission_id: registration}


# --------------------------------------------------------------------------------------
# Main state model
# --------------------------------------------------------------------------------------

class SiteRegulatoryState(BaseModel):
    """Complete state of the site regulatory desk (yields a valid state from an empty dict)."""

    current_time: str = Field(default="2026-03-02", description="Current time as an ISO-8601 string")
    site_profile: SiteProfile = Field(default_factory=_seed_site_profile, description="Institutional configuration and policy windows")
    studies: Dict[str, Study] = Field(default_factory=_seed_studies, description="Studies keyed by study id")
    amendments: Dict[str, ProtocolAmendment] = Field(default_factory=_seed_amendments, description="Protocol amendments keyed by amendment id")
    irb_submissions: Dict[str, IrbSubmission] = Field(default_factory=_seed_irb_submissions, description="IRB submissions keyed by submission id")
    consent_versions: Dict[str, ConsentVersion] = Field(default_factory=_seed_consent_versions, description="Consent versions keyed by consent version id")
    subjects: Dict[str, Subject] = Field(default_factory=_seed_subjects, description="Subjects keyed by subject id")
    safety_events: Dict[str, SafetyEvent] = Field(default_factory=_seed_safety_events, description="Safety events keyed by safety event id")
    registry_submissions: Dict[str, RegistrySubmission] = Field(default_factory=_seed_registry_submissions, description="Registry submissions keyed by registry submission id")
    amendment_id_counter: int = Field(default=4, ge=0, description="Last amendment id suffix issued")
    amendment_counters: Dict[str, int] = Field(default_factory=lambda: {"STD-2026-014": 4}, description="Last amendment number issued per study")
    irb_submission_counter: int = Field(default=91, ge=0, description="Last IRB submission id suffix issued")
    safety_event_counter: int = Field(default=31, ge=0, description="Last safety event id suffix issued")
    registry_submission_counter: int = Field(default=21, ge=0, description="Last registry submission id suffix issued")
    subject_counters: Dict[str, int] = Field(default_factory=lambda: {"STD-2026-014": 3}, description="Last subject sequence issued per study")


# --------------------------------------------------------------------------------------
# Authoring policy and domain invariants
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/site_profile",
        "/studies",
        "/amendments",
        "/irb_submissions",
        "/consent_versions",
        "/subjects",
        "/safety_events",
        "/registry_submissions",
        "/amendment_id_counter",
        "/amendment_counters",
        "/irb_submission_counter",
        "/safety_event_counter",
        "/registry_submission_counter",
        "/subject_counters",
    ],
    "advance": [
        "/registry_submissions",
        "/registry_submissions/*/status",
        "/registry_submissions/*/released_date",
        "/safety_events/*/sponsor_notification_date",
    ],
    "protected": [
        "/current_time",
    ],
    "collections": {
        "/studies": {"key": "study_id"},
        "/amendments": {
            "key": "amendment_id",
            "counter": "/amendment_id_counter",
            "counter_pattern": r"^AMD-\d{4}-(\d{3})$",
            "counter_offset": 0,
        },
        "/irb_submissions": {
            "key": "submission_id",
            "counter": "/irb_submission_counter",
            "counter_pattern": r"^IRB-\d{4}-(\d{4})$",
            "counter_offset": 0,
        },
        "/consent_versions": {"key": "consent_version_id"},
        "/subjects": {"key": "subject_id"},
        "/safety_events": {
            "key": "safety_event_id",
            "counter": "/safety_event_counter",
            "counter_pattern": r"^SAE-\d{4}-(\d{4})$",
            "counter_offset": 0,
        },
        "/registry_submissions": {
            "key": "registry_submission_id",
            "counter": "/registry_submission_counter",
            "counter_pattern": r"^RS-\d{4}-(\d{4})$",
            "counter_offset": 0,
        },
    },
}


def _collection(after: dict, name: str) -> Dict[str, dict]:
    value = after.get(name) or {}
    if not isinstance(value, dict):
        raise ValueError("%s must be a mapping keyed by id" % name)
    return value


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state (never mutates its inputs).

    Checks reference integrity, the derived statutory clocks, completed domain effects and
    (in advance mode) that committed history is neither deleted nor re-identified.
    """
    if mode not in ("seed", "advance"):
        raise ValueError("Unknown authoring mode %r" % (mode,))

    studies = _collection(after, "studies")
    amendments = _collection(after, "amendments")
    submissions = _collection(after, "irb_submissions")
    consents = _collection(after, "consent_versions")
    subjects = _collection(after, "subjects")
    events = _collection(after, "safety_events")
    registry = _collection(after, "registry_submissions")

    def _need(record_id: str, bucket: Dict[str, dict], where: str) -> None:
        if record_id not in bucket:
            raise ValueError("%s references missing %s" % (where, record_id))

    for amendment_id, amendment in amendments.items():
        _need(amendment.get("study_id", ""), studies, "amendment %s" % amendment_id)
        if amendment.get("status") in ("IMPLEMENTED", "IMPLEMENTED_UNDER_EMERGENCY_EXCEPTION"):
            if not amendment.get("implementation_date"):
                raise ValueError("amendment %s is implemented without an implementation_date" % amendment_id)
        if amendment.get("irb_submission_id"):
            _need(amendment["irb_submission_id"], submissions, "amendment %s" % amendment_id)

    for submission_id, submission in submissions.items():
        _need(submission.get("study_id", ""), studies, "submission %s" % submission_id)
        for link in ("amendment_id", "consent_version_id", "safety_event_id"):
            if submission.get(link):
                bucket = {"amendment_id": amendments, "consent_version_id": consents,
                          "safety_event_id": events}[link]
                _need(submission[link], bucket, "submission %s" % submission_id)
        if submission.get("determination", "PENDING") != "PENDING" and not submission.get("determination_date"):
            raise ValueError("submission %s has a determination without a determination_date" % submission_id)

    for consent_id, consent in consents.items():
        _need(consent.get("study_id", ""), studies, "consent version %s" % consent_id)
        if consent.get("state") in ("APPROVED", "ACTIVE", "SUPERSEDED"):
            if not consent.get("irb_approval_date") or not consent.get("effective_date"):
                raise ValueError("consent version %s is approved without approval/effective dates" % consent_id)
        if consent.get("amendment_id"):
            _need(consent["amendment_id"], amendments, "consent version %s" % consent_id)

    for subject_id, subject in subjects.items():
        study_id = subject.get("study_id", "")
        _need(study_id, studies, "subject %s" % subject_id)
        if subject_id.count("-") == 3 and not subject_id.startswith(study_id + "-"):
            raise ValueError("subject %s does not belong to study %s" % (subject_id, study_id))
        if subject.get("consented_version_id"):
            _need(subject["consented_version_id"], consents, "subject %s" % subject_id)
        if subject.get("current_consent_version_id"):
            _need(subject["current_consent_version_id"], consents, "subject %s" % subject_id)

    for event_id, event in events.items():
        _need(event.get("study_id", ""), studies, "safety event %s" % event_id)
        _need(event.get("subject_id", ""), subjects, "safety event %s" % event_id)
        owner = subjects[event["subject_id"]].get("study_id")
        if owner != event.get("study_id"):
            raise ValueError("safety event %s belongs to a subject of another study" % event_id)

    for row_id, row in registry.items():
        _need(row.get("study_id", ""), studies, "registry submission %s" % row_id)
        request = row.get("extension_request")
        if isinstance(request, dict) and request.get("decision") in ("GRANTED", "DENIED"):
            if not request.get("new_deadline_date"):
                raise ValueError("registry submission %s has a decided extension without a new deadline" % row_id)
        if row.get("status") == "RELEASED" and not row.get("released_date"):
            raise ValueError("registry submission %s is RELEASED without a released_date" % row_id)

    for study_id, study in studies.items():
        first = study.get("first_enrollment_date")
        due = study.get("registration_due_date")
        if first and due and due != _add_days(first, 21):
            raise ValueError("study %s registration_due_date is not first_enrollment_date + 21 days" % study_id)
        if study.get("primary_completion_date") and study.get("results_due_date"):
            if study["results_due_date"] != _add_months(study["primary_completion_date"], 12):
                raise ValueError("study %s results_due_date is not primary_completion_date + 1 year" % study_id)
        if study.get("last_verification_date") and study.get("next_verification_due_date"):
            if study["next_verification_due_date"] != _add_months(study["last_verification_date"], 12):
                raise ValueError("study %s next_verification_due_date is not last_verification_date + 12 months" % study_id)

    if mode == "advance":
        for pointer, key in (
            ("studies", "study_id"),
            ("amendments", "amendment_id"),
            ("irb_submissions", "submission_id"),
            ("consent_versions", "consent_version_id"),
            ("subjects", "subject_id"),
            ("safety_events", "safety_event_id"),
            ("registry_submissions", "registry_submission_id"),
        ):
            old = before.get(pointer) or {}
            new = after.get(pointer) or {}
            if not isinstance(old, dict):
                continue
            for record_id, record in old.items():
                if record_id not in new:
                    raise ValueError("committed %s %s cannot be removed in advance mode" % (pointer, record_id))
                if not isinstance(record, dict):
                    continue
                if record.get("study_id") != new[record_id].get("study_id"):
                    raise ValueError("committed %s %s cannot be re-identified in advance mode" % (pointer, record_id))
                if pointer in ("studies", "amendments", "irb_submissions", "consent_versions",
                               "subjects", "safety_events", "registry_submissions"):
                    if record.get(key) != new[record_id].get(key):
                        raise ValueError("committed %s %s cannot be re-keyed in advance mode" % (pointer, record_id))


DATABASE_SCHEMA = [
    Intervention,
    IrbOfRecord,
    PrincipalInvestigator,
    PolicyWindows,
    SiteProfile,
    Study,
    ProtocolAmendment,
    IrbSubmission,
    ConsentVersion,
    ConsentEvent,
    Subject,
    SafetyReportEntry,
    SafetyEvent,
    ExtensionRequest,
    RegistrySubmission,
    SiteRegulatoryState,
]


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class ClinicalTrialSiteRegulatoryDesk:
    """Site-level clinical-trial regulatory ledger and registry-compliance desk."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SiteRegulatoryState(**config)

    # ------------------------------------------------------------------ helpers

    def _today(self) -> str:
        """The simulated current date: the later of the two clock fields (host-owned)."""
        current = self.config.current_time[:10]
        profile = self.config.site_profile.today
        return current if current >= profile else profile

    @staticmethod
    def _error(code: int, error_type: str, message: str, regulation=None, details=None) -> dict:
        error = {"code": code, "type": error_type, "message": message}
        if regulation is not None:
            error["regulation"] = regulation
        if details is not None:
            error["details"] = details
        return {"error": error}

    def _windows(self) -> PolicyWindows:
        return self.config.site_profile.policy_windows

    def _study(self, study_id: Optional[str]) -> Optional[Study]:
        if not study_id:
            return None
        return self.config.studies.get(study_id)

    def _amendments_of(self, study_id: str) -> List[ProtocolAmendment]:
        return [self.config.amendments[key] for key in sorted(self.config.amendments)
                if self.config.amendments[key].study_id == study_id]

    def _submissions_of(self, study_id: str) -> List[IrbSubmission]:
        return [self.config.irb_submissions[key] for key in sorted(self.config.irb_submissions)
                if self.config.irb_submissions[key].study_id == study_id]

    def _consent_versions_of(self, study_id: str) -> List[ConsentVersion]:
        return [self.config.consent_versions[key] for key in sorted(self.config.consent_versions)
                if self.config.consent_versions[key].study_id == study_id]

    def _subjects_of(self, study_id: str) -> List[Subject]:
        return [self.config.subjects[key] for key in sorted(self.config.subjects)
                if self.config.subjects[key].study_id == study_id]

    def _events_of(self, study_id: str) -> List[SafetyEvent]:
        return [self.config.safety_events[key] for key in sorted(self.config.safety_events)
                if self.config.safety_events[key].study_id == study_id]

    def _registry_of(self, study_id: str) -> List[RegistrySubmission]:
        return [self.config.registry_submissions[key] for key in sorted(self.config.registry_submissions)
                if self.config.registry_submissions[key].study_id == study_id]

    def _real_registry_of(self, study_id: str) -> List[RegistrySubmission]:
        """Registry rows that represent a real transmission (extension placeholders excluded)."""
        return [row for row in self._registry_of(study_id) if row.extension_request is None]

    def _released_of(self, study_id: str) -> List[RegistrySubmission]:
        return [row for row in self._real_registry_of(study_id) if row.status == "RELEASED"]

    def _event_is_open(self, event: SafetyEvent) -> bool:
        if event.sponsor_notification_required and not event.sponsor_notification_date:
            return True
        if (event.sponsor_ind_report_received_date and not event.irb_submission_id
                and event.sponsor_ind_classification != "NOT_REPORTABLE"):
            return True
        return False

    def _subject_open_events(self, study_id: str, subject_id: str) -> int:
        return len([e for e in self._events_of(study_id)
                    if e.subject_id == subject_id and self._event_is_open(e)])

    def _reconsent_state(self, subject: Subject) -> Tuple[bool, Optional[str]]:
        """Pure derivation of a subject's re-consent obligation."""
        for key in sorted(self.config.consent_versions):
            version = self.config.consent_versions[key]
            if (version.study_id == subject.study_id and version.state == "ACTIVE"
                    and version.requires_reconsent
                    and version.consent_version_id != subject.current_consent_version_id):
                return True, version.reconsent_due_date
        return False, None

    def _sync_reconsent(self) -> None:
        for key in sorted(self.config.subjects):
            subject = self.config.subjects[key]
            required, due = self._reconsent_state(subject)
            subject.reconsent_required = required
            subject.reconsent_due_date = due

    def _recompute_enrollment_actual(self, study_id: str) -> int:
        study = self.config.studies[study_id]
        study.enrollment_actual = len([s for s in self._subjects_of(study_id) if s.enrollment_date])
        return study.enrollment_actual

    def _register_first_enrollment(self, study: Study, enrollment_date: str) -> Optional[dict]:
        """G1: the first ENROLLED subject starts the 21-day registration clock."""
        if study.first_enrollment_date is None or enrollment_date < study.first_enrollment_date:
            study.first_enrollment_date = enrollment_date
            study.registration_due_date = _add_days(enrollment_date, 21)
            registration_rows = [row for row in self._real_registry_of(study.study_id)
                                 if row.submission_type == "REGISTRATION"]
            if not any(row.submitted_date and row.submitted_date <= study.registration_due_date
                       for row in registration_rows):
                return {
                    "category": "REGISTRATION",
                    "obligation": "Register applicable clinical trial in ClinicalTrials.gov",
                    "due_date": study.registration_due_date,
                    "regulation": "42 CFR 11.24(a), 11.22(a)(3)",
                }
        return None

    def _results_obligation(self, study: Study) -> dict:
        """Compute the (possibly extended) results deadline and whether it is still open."""
        if not study.results_due_date:
            return {"due": None, "open": False}
        due = study.results_due_date
        for row in self._registry_of(study.study_id):
            if row.submission_type == "RESULTS" and row.extension_request is not None:
                if row.extension_request.new_deadline_date:
                    due = row.extension_request.new_deadline_date
        submitted = any(row.submission_type == "RESULTS" and row.submitted_date and row.submitted_date <= due
                        for row in self._real_registry_of(study.study_id))
        return {"due": due, "open": not submitted}

    @staticmethod
    def _deadline_row(study: Study, category: str, obligation: str, regulation: str,
                      basis_date: Optional[str], due_date: str, entity_ref: str, today: str) -> dict:
        remaining = _days_between(today, due_date)
        if remaining < 0:
            status = "OVERDUE"
        elif remaining == 0:
            status = "DUE_TODAY"
        elif remaining <= 7:
            status = "DUE_SOON"
        else:
            status = "SCHEDULED"
        return {
            "study_id": study.study_id,
            "category": category,
            "obligation": obligation,
            "regulation": regulation,
            "basis_date": basis_date,
            "due_date": due_date,
            "days_remaining": remaining,
            "status": status,
            "entity_ref": entity_ref,
        }

    def _deadline_rows(self, study: Study) -> List[dict]:
        """One row per open statutory obligation of a study."""
        today = self._today()
        windows = self._windows()
        rows: List[dict] = []

        # REGISTRATION (42 CFR 11.24(a))
        if study.is_applicable_clinical_trial and study.first_enrollment_date and study.registration_due_date:
            registration = [row for row in self._real_registry_of(study.study_id)
                            if row.submission_type == "REGISTRATION"]
            if not any(row.submitted_date and row.submitted_date <= study.registration_due_date
                       for row in registration):
                rows.append(self._deadline_row(
                    study, "REGISTRATION", "Register applicable clinical trial in ClinicalTrials.gov",
                    "42 CFR 11.24(a), 11.22(a)(3)", study.first_enrollment_date,
                    study.registration_due_date, study.study_id, today))

        # RESULTS (42 CFR 11.44(a))
        results = self._results_obligation(study)
        if results["open"] and results["due"]:
            rows.append(self._deadline_row(
                study, "RESULTS", "Submit results information to ClinicalTrials.gov",
                "42 CFR 11.44(a)", study.primary_completion_date, results["due"], study.study_id, today))

        # RECORD_VERIFICATION (42 CFR 11.64(a)(1)(A), (e))
        if study.next_verification_due_date:
            rows.append(self._deadline_row(
                study, "RECORD_VERIFICATION", "Verify the ClinicalTrials.gov record",
                "42 CFR 11.64(a)(1)(A), (e)", study.last_verification_date,
                study.next_verification_due_date, study.study_id, today))

        # IRB_CONTINUING_REVIEW (21 CFR 56.109(f))
        if study.irb_approval_expiration_date:
            rows.append(self._deadline_row(
                study, "IRB_CONTINUING_REVIEW", "Obtain IRB continuing review",
                "21 CFR 56.109(f)", study.irb_approval_expiration_date,
                study.irb_approval_expiration_date, study.study_id, today))

        # AMENDMENT_IMPLEMENTATION (21 CFR 312.30(c))
        for amendment in self._amendments_of(study.study_id):
            if (amendment.amendment_type == "NEW_INVESTIGATOR" and amendment.fda_notification_due_date
                    and amendment.status not in AMENDMENT_TERMINAL_STATUSES):
                rows.append(self._deadline_row(
                    study, "AMENDMENT_IMPLEMENTATION", "Notify FDA of new investigator %s" % amendment.amendment_id,
                    "21 CFR 312.30(c)", amendment.new_investigator_added_date,
                    amendment.fda_notification_due_date, amendment.amendment_id, today))

        # CONSENT_RECONSENT (21 CFR 50.25(b)(5); 56.108(a)(4))
        for subject in self._subjects_of(study.study_id):
            required, due = self._reconsent_state(subject)
            if required and due:
                rows.append(self._deadline_row(
                    study, "CONSENT_RECONSENT", "Re-consent subject %s" % subject.subject_id,
                    "21 CFR 50.25(b)(5); 56.108(a)(4)", None, due, subject.subject_id, today))

        # SAFETY_REPORTING (21 CFR 312.64(b), 56.108(b))
        for event in self._events_of(study.study_id):
            if (event.sponsor_notification_required and not event.sponsor_notification_date
                    and event.sponsor_notification_due_date):
                rows.append(self._deadline_row(
                    study, "SAFETY_REPORTING", "Notify sponsor of serious adverse event %s" % event.safety_event_id,
                    "21 CFR 312.64(b)", event.awareness_date, event.sponsor_notification_due_date,
                    event.safety_event_id, today))
            if (event.sponsor_ind_report_received_date and not event.irb_submission_id
                    and event.sponsor_ind_classification != "NOT_REPORTABLE" and event.irb_forward_due_date):
                rows.append(self._deadline_row(
                    study, "SAFETY_REPORTING",
                    "Forward sponsor IND safety report to IRB (unanticipated problem)",
                    "21 CFR 56.108(b)", event.sponsor_ind_report_received_date,
                    event.irb_forward_due_date, event.safety_event_id, today))

        # REGISTRY_UPDATE (42 CFR 11.64(a)(1)(B))
        released = self._released_of(study.study_id)
        for amendment in self._amendments_of(study.study_id):
            if amendment.status in ("IMPLEMENTED", "IMPLEMENTED_UNDER_EMERGENCY_EXCEPTION") and amendment.implementation_date:
                reflected = any(row.trigger_date and row.trigger_date >= amendment.implementation_date
                                for row in released)
                if not reflected:
                    rows.append(self._deadline_row(
                        study, "REGISTRY_UPDATE",
                        "Submit protocol-record update after amendment %s" % amendment.amendment_id,
                        "42 CFR 11.64(a)(1)(B)", amendment.implementation_date,
                        _add_days(amendment.implementation_date, windows.record_update_window_days),
                        amendment.amendment_id, today))
        return rows

    def _all_deadline_rows(self, study_ids: List[str]) -> List[dict]:
        rows: List[dict] = []
        for study_id in study_ids:
            rows.extend(self._deadline_rows(self.config.studies[study_id]))
        rows.sort(key=lambda row: (row["due_date"], row["study_id"], row["category"], row["entity_ref"]))
        for index, row in enumerate(rows, start=1):
            decorated = {"deadline_id": "DL-%04d" % index}
            decorated.update(row)
            rows[index - 1] = decorated
        return rows

    def _next_sequence(self, attribute: str) -> int:
        value = getattr(self.config, attribute) + 1
        setattr(self.config, attribute, value)
        return value

    def _year(self) -> str:
        return self.config.current_time[:4]

    def _next_nct_id(self) -> str:
        """Deterministically derive the next unused ClinicalTrials.gov identifier."""
        highest = 6123455
        for key in sorted(self.config.studies):
            value = self.config.studies[key].nct_id
            if value and _NCT_ID_PATTERN.match(value):
                highest = max(highest, int(value[3:]))
        return "NCT%08d" % (highest + 1)

    def _study_resource(self, study: Study) -> dict:
        released = self._released_of(study.study_id)
        last_update: Optional[str] = None
        for row in released:
            if row.released_date and (last_update is None or row.released_date > last_update):
                last_update = row.released_date
        if last_update is None:
            last_update = study.last_verification_date
        has_results = any(row.submission_type == "RESULTS" for row in released)
        statuses: Dict[str, int] = {}
        for subject in self._subjects_of(study.study_id):
            statuses[subject.status] = statuses.get(subject.status, 0) + 1
        active_version = None
        for version in self._consent_versions_of(study.study_id):
            if version.state == "ACTIVE":
                active_version = version.consent_version_id
                break
        resource = {
            "study_id": study.study_id,
            "protocolSection": {
                "identificationModule": {
                    "nctId": study.nct_id,
                    "orgStudyIdInfo": {"id": study.protocol_number},
                    "briefTitle": study.brief_title,
                    "officialTitle": study.official_title,
                    "acronym": study.protocol_number,
                },
                "statusModule": {
                    "overallStatus": study.overall_recruitment_status,
                    "siteStatus": study.site_status,
                    "startDateStruct": ({"date": study.first_enrollment_date, "type": "ACTUAL"}
                                        if study.first_enrollment_date else None),
                    "primaryCompletionDateStruct": ({"date": study.primary_completion_date, "type": "ESTIMATED"}
                                                    if study.primary_completion_date else None),
                    "completionDateStruct": ({"date": study.completion_date, "type": "ESTIMATED"}
                                             if study.completion_date else None),
                    "lastUpdatePostDateStruct": ({"date": last_update, "type": "ACTUAL"} if last_update else None),
                },
                "descriptionModule": {"briefSummary": study.brief_summary},
                "conditionsModule": {"conditions": list(study.conditions)},
                "designModule": {
                    "studyType": study.study_type,
                    "phases": [] if study.phase in ("", "NA") else [study.phase],
                    "primaryPurpose": study.primary_purpose,
                    "enrollmentInfo": {"count": study.enrollment_actual, "type": "ACTUAL"},
                },
                "armsInterventionsModule": {
                    "interventions": [
                        {"type": item.type, "name": item.name, "otherNames": list(item.other_names),
                         "description": item.description}
                        for item in study.interventions
                    ],
                },
                "sponsorCollaboratorsModule": {
                    "leadSponsor": {"name": study.lead_sponsor_name},
                    "responsibleParty": {"type": study.responsible_party},
                },
                "oversightModule": {
                    "isFdaRegulatedDrug": study.studies_fda_regulated_drug,
                    "isFdaRegulatedDevice": study.studies_fda_regulated_device,
                    "indNumber": study.ind_number,
                },
            },
            "derivedSection": {"miscInfoModule": {"versionHolder": last_update}},
            "resultsSection": None,
            "hasResults": has_results,
            "siteClocks": {
                "isApplicableClinicalTrial": study.is_applicable_clinical_trial,
                "indNumber": study.ind_number,
                "firstEnrollmentDate": study.first_enrollment_date,
                "registrationDueDate": study.registration_due_date,
                "registrationReleasedDate": study.registration_released_date,
                "irbApprovalExpirationDate": study.irb_approval_expiration_date,
                "resultsDueDate": study.results_due_date,
                "lastVerificationDate": study.last_verification_date,
                "nextVerificationDueDate": study.next_verification_due_date,
            },
            "counts": {
                "amendments": len(self._amendments_of(study.study_id)),
                "open_irb_submissions": len([s for s in self._submissions_of(study.study_id)
                                             if s.determination == "PENDING"]),
                "active_consent_version": active_version,
                "subjects_by_status": {key: statuses[key] for key in sorted(statuses)},
                "open_safety_events": len([e for e in self._events_of(study.study_id) if self._event_is_open(e)]),
                "pending_registry_submissions": len([r for r in self._registry_of(study.study_id)
                                                     if r.status in ("PENDING_REVIEW", "PROBLEM")]),
            },
        }
        return resource

    def _subject_view(self, subject: Subject) -> dict:
        required, due = self._reconsent_state(subject)
        return {
            "subject_id": subject.subject_id,
            "study_id": subject.study_id,
            "status": subject.status,
            "consented_version_id": subject.consented_version_id,
            "consented_date": subject.consented_date,
            "current_consent_version_id": subject.current_consent_version_id,
            "reconsent_date": subject.reconsent_date,
            "reconsent_required": required,
            "reconsent_due_date": due,
            "enrollment_date": subject.enrollment_date,
            "arm": subject.arm,
            "withdrawal_reason": subject.withdrawal_reason,
            "status_change_date": subject.status_change_date,
            "open_safety_event_count": self._subject_open_events(subject.study_id, subject.subject_id),
        }

    def _event_view(self, event: SafetyEvent) -> dict:
        rule, regulation = self._classification_rule(event)
        return {
            "safety_event_id": event.safety_event_id,
            "study_id": event.study_id,
            "subject_id": event.subject_id,
            "event_term": event.event_term,
            "onset_date": event.onset_date,
            "awareness_date": event.awareness_date,
            "severity": event.severity,
            "is_serious": event.is_serious,
            "seriousness_criteria": list(event.seriousness_criteria),
            "is_expected": event.is_expected,
            "causality": event.causality,
            "has_reasonable_possibility": event.has_reasonable_possibility,
            "is_fatal_or_life_threatening": event.is_fatal_or_life_threatening,
            "classification": event.classification,
            "classification_basis": "%s - %s" % (regulation, rule),
            "rule_applied": rule,
            "regulation": regulation,
            "sponsor_notification_required": event.sponsor_notification_required,
            "sponsor_notification_date": event.sponsor_notification_date,
            "sponsor_notification_due_date": event.sponsor_notification_due_date,
            "sponsor_ind_report_received_date": event.sponsor_ind_report_received_date,
            "sponsor_ind_classification": event.sponsor_ind_classification,
            "sponsor_fda_submission_date": event.sponsor_fda_submission_date,
            "irb_forward_due_date": event.irb_forward_due_date,
            "irb_submission_id": event.irb_submission_id,
            "reports": [entry.model_dump() for entry in event.reports],
        }

    @staticmethod
    def _classification_rule(event: SafetyEvent) -> Tuple[str, str]:
        if event.classification == "NONSERIOUS":
            return "not a serious adverse event", "21 CFR 312.32(a)"
        if event.classification == "SERIOUS_EXPECTED":
            return "serious but expected from the risk information", "21 CFR 312.32(a)"
        if event.classification == "SERIOUS_UNRELATED":
            return "serious and unexpected but without a reasonable possibility of causal relationship", "21 CFR 312.32(a)"
        if event.classification == "UNEXPECTED_FATAL_OR_LIFE_THREATENING_SUSPECTED":
            return "unexpected fatal or life-threatening suspected adverse reaction", "21 CFR 312.32(c)(2)"
        return "serious and unexpected with a reasonable possibility of causal relationship", "21 CFR 312.32(c)(1)"

    def _linked_entity(self, submission: IrbSubmission) -> Optional[dict]:
        if submission.amendment_id and submission.amendment_id in self.config.amendments:
            amendment = self.config.amendments[submission.amendment_id]
            return {
                "amendment_id": amendment.amendment_id,
                "status": amendment.status,
                "increases_risk_to_subjects": amendment.increases_risk_to_subjects,
                "significantly_affects_safety": amendment.significantly_affects_safety,
            }
        if submission.consent_version_id and submission.consent_version_id in self.config.consent_versions:
            version = self.config.consent_versions[submission.consent_version_id]
            return {
                "consent_version_id": version.consent_version_id,
                "state": version.state,
                "requires_reconsent": version.requires_reconsent,
            }
        if submission.safety_event_id and submission.safety_event_id in self.config.safety_events:
            event = self.config.safety_events[submission.safety_event_id]
            return {
                "safety_event_id": event.safety_event_id,
                "classification": event.classification,
                "is_serious": event.is_serious,
            }
        return None

    def _submission_view(self, submission: IrbSubmission) -> dict:
        view = submission.model_dump()
        view["expedited_disapproval_forbidden"] = submission.review_type == "EXPEDITED"
        return view

    # ------------------------------------------------------------------ tools

    @tool
    def get_site_profile(self) -> dict:
        """Return the site configuration, policy windows and the simulated clock.

        Args:
            None.

        Returns:
            Dictionary with the institution, FWA number, IRB of record, principal
            investigator, policy_windows and today.
        """
        profile = self.config.site_profile.model_dump()
        profile["today"] = self._today()
        return profile

    @tool
    def get_reference_data(self, table: Optional[str] = None) -> dict:
        """Return the controlled vocabularies and the statutory deadline rules table.

        Args:
            table: Name of a single lookup table, or "deadline_rules"; omit for all tables.

        Returns:
            Dictionary with the requested table and its values, or every table plus
            deadline_rules, or an UNKNOWN_TABLE refusal envelope.
        """
        if table is None:
            return {
                "tables": {name: list(REFERENCE_TABLES[name]) for name in sorted(REFERENCE_TABLES)},
                "deadline_rules": [dict(rule) for rule in DEADLINE_RULES],
            }
        if table == "deadline_rules":
            return {"table": "deadline_rules", "values": [dict(rule) for rule in DEADLINE_RULES]}
        if table in REFERENCE_TABLES:
            return {"table": table, "values": list(REFERENCE_TABLES[table])}
        return self._error(404, "UNKNOWN_TABLE", "No lookup table named %s exists." % table,
                           details={"table": table})

    @tool
    def list_studies(self, site_status: Optional[str] = None,
                     overall_recruitment_status: Optional[str] = None,
                     query: Optional[str] = None, has_open_deadlines: bool = False,
                     page_size: int = 20, page_token: Optional[str] = None) -> dict:
        """List the studies the site runs, with token pagination.

        Args:
            site_status: Restrict to one site_status value.
            overall_recruitment_status: Restrict to one registry recruitment status.
            query: Case-insensitive substring match on the brief or official title.
            has_open_deadlines: When true, return only studies with at least one open obligation.
            page_size: Rows per page, clamped to 1..100.
            page_token: Opaque token from a previous response's next_page_token.

        Returns:
            Dictionary with studies, total_count and next_page_token, or an INVALID_FILTER refusal.
        """
        if site_status is not None and site_status not in REFERENCE_TABLES["study_site_status"]:
            return self._error(400, "INVALID_FILTER", "Unknown site_status %s." % site_status,
                               details={"parameter": "site_status"})
        if (overall_recruitment_status is not None
                and overall_recruitment_status not in REFERENCE_TABLES["overall_recruitment_status"]):
            return self._error(400, "INVALID_FILTER",
                               "Unknown overall_recruitment_status %s." % overall_recruitment_status,
                               details={"parameter": "overall_recruitment_status"})
        if not isinstance(page_size, int) or page_size < 1:
            return self._error(400, "INVALID_FILTER", "page_size must be a positive integer.",
                               details={"parameter": "page_size"})
        size = min(page_size, 100)
        offset = 0
        if page_token is not None:
            if not str(page_token).isdigit():
                return self._error(400, "INVALID_FILTER", "Malformed page_token.",
                                   details={"parameter": "page_token"})
            offset = int(page_token)
        matches: List[Study] = []
        for key in sorted(self.config.studies):
            study = self.config.studies[key]
            if site_status is not None and study.site_status != site_status:
                continue
            if overall_recruitment_status is not None and study.overall_recruitment_status != overall_recruitment_status:
                continue
            if query:
                needle = query.lower()
                if needle not in study.brief_title.lower() and needle not in study.official_title.lower():
                    continue
            if has_open_deadlines and not self._deadline_rows(study):
                continue
            matches.append(study)
        page = matches[offset:offset + size]
        next_token = str(offset + size) if (offset + size) < len(matches) else None
        return {
            "studies": [
                {
                    "study_id": study.study_id,
                    "nct_id": study.nct_id,
                    "brief_title": study.brief_title,
                    "phase": study.phase,
                    "site_status": study.site_status,
                    "overall_recruitment_status": study.overall_recruitment_status,
                    "registration_due_date": study.registration_due_date,
                }
                for study in page
            ],
            "total_count": len(matches),
            "next_page_token": next_token,
        }

    @tool
    def get_study(self, study_id: Optional[str] = None, nct_id: Optional[str] = None) -> dict:
        """Read one study record with its ClinicalTrials.gov projection and nested counts.

        Args:
            study_id: Site record id, e.g. STD-2026-014.
            nct_id: Registry id, e.g. NCT06123456.

        Returns:
            The v2-shaped study resource, or an INVALID_IDENTIFIER / STUDY_NOT_FOUND envelope.
        """
        if study_id is None and nct_id is None:
            return self._error(400, "INVALID_IDENTIFIER", "Supply exactly one of study_id or nct_id.",
                               details={})
        if study_id is not None and nct_id is not None:
            return self._error(400, "INVALID_IDENTIFIER", "Supply exactly one of study_id or nct_id.",
                               details={"study_id": study_id, "nct_id": nct_id})
        study: Optional[Study] = None
        if study_id is not None:
            study = self.config.studies.get(study_id)
        else:
            for key in sorted(self.config.studies):
                if self.config.studies[key].nct_id == nct_id:
                    study = self.config.studies[key]
                    break
        if study is None:
            return self._error(404, "STUDY_NOT_FOUND", "No study matches the supplied identifier.",
                               details={"study_id": study_id, "nct_id": nct_id})
        return self._study_resource(study)

    @tool
    def list_deadlines(self, study_id: Optional[str] = None, horizon_days: int = 30,
                       include_overdue: bool = True, category: Optional[str] = None) -> dict:
        """List one row per open regulatory obligation, bucketed against the site clock.

        Args:
            study_id: Restrict to one study; omit for the whole site.
            horizon_days: Look-ahead window in calendar days.
            include_overdue: Include already-overdue obligations.
            category: Restrict to one deadline category.

        Returns:
            Dictionary with as_of, deadlines, overdue_count and due_soon_count, or a
            STUDY_NOT_FOUND / INVALID_FILTER refusal envelope.
        """
        if study_id is not None and study_id not in self.config.studies:
            return self._error(404, "STUDY_NOT_FOUND", "Cannot list deadlines: no such study.",
                               details={"study_id": study_id})
        if category is not None and category not in DEADLINE_CATEGORIES:
            return self._error(400, "INVALID_FILTER", "Unknown deadline category %s." % category,
                               details={"parameter": "category"})
        if not isinstance(horizon_days, int) or horizon_days < 0:
            return self._error(400, "INVALID_FILTER", "horizon_days must be a non-negative integer.",
                               details={"parameter": "horizon_days"})
        scope = [study_id] if study_id else sorted(self.config.studies)
        rows = self._all_deadline_rows(scope)
        selected = []
        for row in rows:
            if category is not None and row["category"] != category:
                continue
            if row["days_remaining"] < 0 and not include_overdue:
                continue
            if row["days_remaining"] > horizon_days:
                continue
            selected.append(row)
        return {
            "as_of": self._today(),
            "deadlines": selected,
            "overdue_count": len([row for row in selected if row["status"] == "OVERDUE"]),
            "due_soon_count": len([row for row in selected if row["status"] == "DUE_SOON"]),
        }

    @tool
    def create_protocol_amendment(self, study_id: Optional[str] = None,
                                  amendment_type: str = "CHANGE_IN_PROTOCOL",
                                  description: Optional[str] = None,
                                  change_categories: Optional[List[str]] = None,
                                  significantly_affects_safety: bool = False,
                                  increases_risk_to_subjects: bool = False,
                                  submitted_to_fda_date: Optional[str] = None,
                                  new_investigator_name: Optional[str] = None,
                                  new_investigator_added_date: Optional[str] = None) -> dict:
        """Open a protocol amendment record (21 CFR 312.30(b), (d), (e)).

        Args:
            study_id: Owning study.
            amendment_type: CHANGE_IN_PROTOCOL | NEW_PROTOCOL | NEW_INVESTIGATOR.
            description: Brief description of the change.
            change_categories: 312.30(b)(1) change categories.
            significantly_affects_safety: 312.30(b)(1) safety trigger.
            increases_risk_to_subjects: Forces re-consent on a linked consent version.
            submitted_to_fda_date: FDA submission date; omit to leave the amendment in DRAFT.
            new_investigator_name: Required when amendment_type is NEW_INVESTIGATOR.
            new_investigator_added_date: Required when amendment_type is NEW_INVESTIGATOR.

        Returns:
            The created amendment, or a refusal envelope.
        """
        if not study_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "study_id is required.", details={"field": "study_id"})
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error(404, "STUDY_NOT_FOUND", "No study with that id.", details={"study_id": study_id})
        if study.site_status == "CLOSED":
            return self._error(409, "STUDY_CLOSED", "Cannot create an amendment for a closed study.",
                               details={"study_id": study_id, "site_status": study.site_status})
        if amendment_type not in REFERENCE_TABLES["amendment_type"]:
            return self._error(422, "INVALID_AMENDMENT_TYPE", "Unknown amendment_type %s." % amendment_type,
                               details={"amendment_type": amendment_type})
        if not description:
            return self._error(422, "MISSING_REQUIRED_FIELD", "description is required.",
                               details={"field": "description"})
        categories = list(change_categories or [])
        for item in categories:
            if item not in REFERENCE_TABLES["amendment_change_category"]:
                return self._error(422, "INVALID_CHANGE_CATEGORY", "Unknown change category %s." % item,
                                   details={"change_categories": categories})
        for label, value in (("submitted_to_fda_date", submitted_to_fda_date),
                             ("new_investigator_added_date", new_investigator_added_date)):
            if value is not None and not _is_date(value):
                return self._error(422, "INVALID_ARGUMENT", "%s must be an ISO-8601 date." % label,
                                   details={"field": label, "value": value})
        if amendment_type == "NEW_INVESTIGATOR":
            if not new_investigator_name or not new_investigator_added_date:
                return self._error(422, "MISSING_INVESTIGATOR_FIELDS",
                                   "A NEW_INVESTIGATOR amendment requires new_investigator_name and "
                                   "new_investigator_added_date.",
                                   regulation="21 CFR 312.30(c)",
                                   details={"amendment_type": amendment_type})
        counter = self._next_sequence("amendment_id_counter")
        amendment_id = "AMD-%s-%03d" % (self._year(), counter)
        number = self.config.amendment_counters.get(study_id, 0) + 1
        self.config.amendment_counters[study_id] = number
        fda_due = None
        if amendment_type == "NEW_INVESTIGATOR":
            fda_due = _add_days(new_investigator_added_date, 30)
        amendment = ProtocolAmendment(
            amendment_id=amendment_id,
            study_id=study_id,
            amendment_number=number,
            amendment_type=amendment_type,
            description=description,
            change_categories=categories,
            significantly_affects_safety=significantly_affects_safety,
            increases_risk_to_subjects=increases_risk_to_subjects,
            submitted_to_fda_date=submitted_to_fda_date,
            new_investigator_name=new_investigator_name,
            new_investigator_added_date=new_investigator_added_date,
            fda_notification_due_date=fda_due,
            irb_submission_id=None,
            irb_approval_date=None,
            status="SUBMITTED" if submitted_to_fda_date else "DRAFT",
            implementation_date=None,
            emergency_exception=False,
            irb_notification_date=None,
        )
        self.config.amendments[amendment_id] = amendment
        return amendment.model_dump()

    @tool
    def list_amendments(self, study_id: Optional[str] = None, status: Optional[str] = None,
                        pending_implementation_only: bool = False) -> dict:
        """List a study's amendments with their IRB implementation gate.

        Args:
            study_id: Owning study.
            status: Restrict to one amendment status.
            pending_implementation_only: Only amendments not yet implemented or withdrawn.

        Returns:
            Dictionary with amendments and total_count, or a refusal envelope.
        """
        if not study_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "study_id is required.", details={"field": "study_id"})
        if study_id not in self.config.studies:
            return self._error(404, "STUDY_NOT_FOUND", "Cannot list amendments: no such study.",
                               details={"study_id": study_id})
        if status is not None and status not in REFERENCE_TABLES["amendment_status"]:
            return self._error(400, "INVALID_FILTER", "Unknown amendment status %s." % status,
                               details={"parameter": "status"})
        rows = []
        for amendment in self._amendments_of(study_id):
            if status is not None and amendment.status != status:
                continue
            if pending_implementation_only and amendment.status in AMENDMENT_TERMINAL_STATUSES:
                continue
            blocked = amendment.status in ("DRAFT", "SUBMITTED", "IRB_PENDING", "DEFERRED", "DISAPPROVED")
            if amendment.status == "APPROVED" or amendment.status in AMENDMENT_TERMINAL_STATUSES:
                blocked = False
            reason = None
            if blocked:
                if amendment.status in ("DEFERRED", "DISAPPROVED"):
                    reason = "IRB determination %s" % amendment.status
                else:
                    reason = "IRB approval required before implementation"
            rows.append({
                "amendment_id": amendment.amendment_id,
                "amendment_number": amendment.amendment_number,
                "amendment_type": amendment.amendment_type,
                "status": amendment.status,
                "irb_submission_id": amendment.irb_submission_id,
                "irb_approval_date": amendment.irb_approval_date,
                "implementation_blocked": blocked,
                "blocking_reason": reason,
            })
        return {"amendments": rows, "total_count": len(rows)}

    @tool
    def create_irb_submission(self, study_id: Optional[str] = None, submission_type: Optional[str] = None,
                              review_type: str = "CONVENED", submitted_date: Optional[str] = None,
                              amendment_id: Optional[str] = None, consent_version_id: Optional[str] = None,
                              safety_event_id: Optional[str] = None, description: Optional[str] = None) -> dict:
        """Open an IRB submission in PENDING state (21 CFR 56.108, 56.110).

        Args:
            study_id: Owning study.
            submission_type: One of the irb_submission_type values (e.g. INITIAL_REVIEW, AMENDMENT,
                AMENDMENT_REVIEW, CONTINUING_REVIEW, UNANTICIPATED_PROBLEM, SAFETY_REPORT_FORWARD).
            review_type: CONVENED | EXPEDITED | EXEMPT.
            submitted_date: Date submitted to the IRB.
            amendment_id: Source amendment.
            consent_version_id: Source consent version.
            safety_event_id: Source safety event.
            description: Free-text description when there is no linked source entity.

        Returns:
            Dictionary with the new submission id and next steps, or a refusal envelope.
        """
        if not study_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "study_id is required.", details={"field": "study_id"})
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error(404, "STUDY_NOT_FOUND", "No study with that id.", details={"study_id": study_id})
        if submission_type not in REFERENCE_TABLES["irb_submission_type"]:
            valid_types = list(REFERENCE_TABLES["irb_submission_type"])
            return self._error(422, "INVALID_SUBMISSION_TYPE",
                               "Unknown submission_type %s. Valid submission_type values: %s."
                               % (submission_type, ", ".join(valid_types)),
                               details={"submission_type": submission_type,
                                        "valid_submission_types": valid_types})
        if review_type not in REFERENCE_TABLES["review_type"]:
            return self._error(422, "INVALID_REVIEW_TYPE", "Unknown review_type %s." % review_type,
                               regulation="21 CFR 56.108(c), 56.110",
                               details={"review_type": review_type})
        if not submitted_date or not _is_date(submitted_date):
            return self._error(422, "MISSING_REQUIRED_FIELD", "submitted_date must be an ISO-8601 date.",
                               details={"field": "submitted_date"})
        sources = [amendment_id, consent_version_id, safety_event_id]
        if len([item for item in sources if item]) > 1:
            return self._error(422, "INVALID_ARGUMENT",
                               "Link at most one of amendment_id, consent_version_id or safety_event_id.",
                               details={"amendment_id": amendment_id, "consent_version_id": consent_version_id,
                                        "safety_event_id": safety_event_id})
        if amendment_id:
            amendment = self.config.amendments.get(amendment_id)
            if amendment is None or amendment.study_id != study_id:
                return self._error(404, "SOURCE_ENTITY_NOT_FOUND", "No amendment with that id on this study.",
                                   details={"amendment_id": amendment_id, "study_id": study_id})
        if consent_version_id:
            version = self.config.consent_versions.get(consent_version_id)
            if version is None or version.study_id != study_id:
                return self._error(404, "SOURCE_ENTITY_NOT_FOUND", "No consent version with that id on this study.",
                                   details={"consent_version_id": consent_version_id, "study_id": study_id})
        if safety_event_id:
            event = self.config.safety_events.get(safety_event_id)
            if event is None or event.study_id != study_id:
                return self._error(404, "SOURCE_ENTITY_NOT_FOUND", "No safety event with that id on this study.",
                                   details={"safety_event_id": safety_event_id, "study_id": study_id})
        for existing in self._submissions_of(study_id):
            if existing.determination != "PENDING" or existing.submission_type != submission_type:
                continue
            if (amendment_id and existing.amendment_id == amendment_id) or \
               (consent_version_id and existing.consent_version_id == consent_version_id) or \
               (safety_event_id and existing.safety_event_id == safety_event_id):
                return self._error(409, "DUPLICATE_OPEN_SUBMISSION",
                                   "An open %s submission already exists for this source." % submission_type,
                                   details={"open_submission_id": existing.submission_id})
        counter = self._next_sequence("irb_submission_counter")
        submission_id = "IRB-%s-%04d" % (self._year(), counter)
        submission = IrbSubmission(
            submission_id=submission_id,
            study_id=study_id,
            amendment_id=amendment_id,
            consent_version_id=consent_version_id,
            safety_event_id=safety_event_id,
            submission_type=submission_type,
            review_type=review_type,
            submitted_date=submitted_date,
            determination="PENDING",
            required_modifications=[],
        )
        self.config.irb_submissions[submission_id] = submission
        next_steps: List[str] = ["Record the IRB determination with record_irb_determination."]
        if amendment_id:
            amendment = self.config.amendments[amendment_id]
            amendment.irb_submission_id = submission_id
            amendment.status = "IRB_PENDING"
            next_steps.append("Implement the linked amendment %s after approval." % amendment_id)
        if consent_version_id:
            version = self.config.consent_versions[consent_version_id]
            if version.state == "DRAFT":
                version.state = "SUBMITTED"
            next_steps.append("Activate consent version %s through the IRB determination." % consent_version_id)
        if submission_type in ("UNANTICIPATED_PROBLEM", "NONCOMPLIANCE"):
            next_steps.append("Report the outcome to FDA under 21 CFR 56.108(b) and record the report date.")
        if safety_event_id:
            next_steps.append("Record the determination once the IRB has reviewed the forwarded report.")
        if description:
            next_steps.append("Free-text description recorded: %s" % description)
        return {
            "submission_id": submission_id,
            "study_id": study_id,
            "submission_type": submission_type,
            "review_type": review_type,
            "submitted_date": submitted_date,
            "determination": "PENDING",
            "expedited_disapproval_forbidden": review_type == "EXPEDITED",
            "next_steps": next_steps,
        }

    @tool
    def get_irb_submission(self, submission_id: Optional[str] = None) -> dict:
        """Read one IRB submission with its linked entity snapshot.

        Args:
            submission_id: IRB submission id, e.g. IRB-2026-0091.

        Returns:
            The submission record plus expedited_disapproval_forbidden, or SUBMISSION_NOT_FOUND.
        """
        if not submission_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "submission_id is required.",
                               details={"field": "submission_id"})
        submission = self.config.irb_submissions.get(submission_id)
        if submission is None:
            return self._error(404, "SUBMISSION_NOT_FOUND", "No IRB submission with that id.",
                               details={"submission_id": submission_id})
        view = self._submission_view(submission)
        view["linked_entity"] = self._linked_entity(submission)
        return view

    @tool
    def record_irb_determination(self, submission_id: Optional[str] = None, determination: Optional[str] = None,
                                 determination_date: Optional[str] = None,
                                 required_modifications: Optional[List[str]] = None,
                                 approval_expiration_date: Optional[str] = None,
                                 reported_to_fda_date: Optional[str] = None,
                                 reported_to_institutional_officials_date: Optional[str] = None) -> dict:
        """Record the IRB determination and propagate its consequences.

        Args:
            submission_id: IRB submission to decide.
            determination: APPROVED | APPROVED_WITH_MODIFICATIONS | DEFERRED | DISAPPROVED | SUSPENDED | TERMINATED.
            determination_date: Date of the determination.
            required_modifications: Modifications required by the IRB (56.109(e)).
            approval_expiration_date: Explicit lapse date; defaults to determination_date + 12 months.
            reported_to_fda_date: FDA report date for unanticipated problems and suspension.
            reported_to_institutional_officials_date: Institutional-official report date (56.113).

        Returns:
            The updated submission with side_effects and deadlines_created, or a refusal envelope.
        """
        if not submission_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "submission_id is required.",
                               details={"field": "submission_id"})
        submission = self.config.irb_submissions.get(submission_id)
        if submission is None:
            return self._error(404, "SUBMISSION_NOT_FOUND", "No IRB submission with that id.",
                               details={"submission_id": submission_id})
        if determination not in DETERMINATIONS:
            return self._error(422, "INVALID_ARGUMENT", "Unknown determination %s." % determination,
                               details={"determination": determination})
        if submission.determination != "PENDING":
            return self._error(409, "DETERMINATION_ALREADY_RECORDED",
                               "Submission %s already has determination %s."
                               % (submission_id, submission.determination),
                               details={"submission_id": submission_id, "determination": submission.determination})
        if submission.review_type == "EXPEDITED" and determination in ("DISAPPROVED", "DEFERRED"):
            return self._error(409, "EXPEDITED_DISAPPROVAL_NOT_ALLOWED",
                               "An expedited reviewer may not disapprove or defer a submission (56.110(b)).",
                               regulation="21 CFR 56.110(b)",
                               details={"submission_id": submission_id, "review_type": submission.review_type,
                                        "determination": determination})
        for label, value in (("determination_date", determination_date),
                             ("approval_expiration_date", approval_expiration_date),
                             ("reported_to_fda_date", reported_to_fda_date),
                             ("reported_to_institutional_officials_date", reported_to_institutional_officials_date)):
            if value is not None and not _is_date(value):
                return self._error(422, "INVALID_ARGUMENT", "%s must be an ISO-8601 date." % label,
                                   details={"field": label, "value": value})
        modifications = _string_list(required_modifications)
        if modifications is None:
            return self._error(422, "INVALID_ARGUMENT",
                               "required_modifications must be a list of non-empty strings.",
                               details={"field": "required_modifications"})
        approval = determination in ("APPROVED", "APPROVED_WITH_MODIFICATIONS")
        if approval and determination_date is None and approval_expiration_date is None:
            return self._error(422, "MISSING_EXPIRATION_DATE",
                               "An approval needs determination_date or approval_expiration_date (56.109(f)).",
                               regulation="21 CFR 56.109(f)", details={"submission_id": submission_id})
        if approval and determination_date is None:
            determination_date = _add_months(approval_expiration_date, -12)

        study = self.config.studies[submission.study_id]
        side_effects: List[dict] = []
        deadlines_created: List[dict] = []
        submission.determination = determination
        submission.determination_date = determination_date
        submission.required_modifications = modifications
        if reported_to_fda_date:
            submission.reported_to_fda_date = reported_to_fda_date
        if reported_to_institutional_officials_date:
            submission.reported_to_institutional_officials_date = reported_to_institutional_officials_date

        if approval:
            expiration = approval_expiration_date or _add_months(determination_date, 12)
            submission.approval_expiration_date = expiration
            submission.next_continuing_review_due_date = expiration
            if submission.submission_type == "CONTINUING_REVIEW":
                previous = study.irb_approval_expiration_date
                study.irb_approval_expiration_date = expiration
                side_effects.append({
                    "entity": study.study_id,
                    "field": "irb_approval_expiration_date",
                    "from": previous,
                    "to": expiration,
                    "regulation": "21 CFR 56.109(f)",
                })
                deadlines_created.append({
                    "category": "IRB_CONTINUING_REVIEW",
                    "obligation": "Obtain IRB continuing review",
                    "due_date": expiration,
                    "regulation": "21 CFR 56.109(f)",
                })
            if submission.amendment_id and submission.amendment_id in self.config.amendments:
                amendment = self.config.amendments[submission.amendment_id]
                previous_status = amendment.status
                amendment.irb_approval_date = determination_date
                amendment.status = "APPROVED"
                side_effects.append({
                    "entity": amendment.amendment_id,
                    "field": "status",
                    "from": previous_status,
                    "to": "APPROVED",
                    "regulation": "21 CFR 312.30(b)(2)(i)(b)",
                })
            if submission.consent_version_id and submission.consent_version_id in self.config.consent_versions:
                version = self.config.consent_versions[submission.consent_version_id]
                previous_state = version.state
                version.irb_approval_date = determination_date
                if version.effective_date is None:
                    version.effective_date = determination_date
                if version.state in ("DRAFT", "SUBMITTED", "APPROVED"):
                    version.state = "ACTIVE"
                    for other in self._consent_versions_of(version.study_id):
                        if other.consent_version_id != version.consent_version_id and other.state == "ACTIVE":
                            other.state = "SUPERSEDED"
                            other.superseded = True
                if version.requires_reconsent and version.effective_date and not version.reconsent_due_date:
                    version.reconsent_due_date = _add_days(
                        version.effective_date, self._windows().reconsent_window_days)
                side_effects.append({
                    "entity": version.consent_version_id,
                    "field": "state",
                    "from": previous_state,
                    "to": version.state,
                    "regulation": "21 CFR 56.109(b)",
                })
                if version.requires_reconsent and version.reconsent_due_date:
                    deadlines_created.append({
                        "category": "CONSENT_RECONSENT",
                        "obligation": "Re-consent enrolled subjects to %s" % version.consent_version_id,
                        "due_date": version.reconsent_due_date,
                        "regulation": "21 CFR 50.25(b)(5); 56.108(a)(4)",
                    })
                self._sync_reconsent()
        elif determination in ("DEFERRED", "DISAPPROVED"):
            if submission.amendment_id and submission.amendment_id in self.config.amendments:
                amendment = self.config.amendments[submission.amendment_id]
                previous_status = amendment.status
                if amendment.status in ("SUBMITTED", "IRB_PENDING", "DRAFT"):
                    amendment.status = determination
                    side_effects.append({
                        "entity": amendment.amendment_id,
                        "field": "status",
                        "from": previous_status,
                        "to": determination,
                        "regulation": "21 CFR 312.30(b)(2)(i)(b)",
                    })
            if submission.consent_version_id and submission.consent_version_id in self.config.consent_versions:
                version = self.config.consent_versions[submission.consent_version_id]
                if version.state in ("DRAFT", "SUBMITTED"):
                    version.state = "WITHDRAWN"
                    side_effects.append({
                        "entity": version.consent_version_id,
                        "field": "state",
                        "from": "SUBMITTED",
                        "to": "WITHDRAWN",
                        "regulation": "21 CFR 56.109(a)",
                    })
        elif determination in ("SUSPENDED", "TERMINATED"):
            previous_status = study.site_status
            study.site_status = "SUSPENDED"
            side_effects.append({
                "entity": study.study_id,
                "field": "site_status",
                "from": previous_status,
                "to": "SUSPENDED",
                "regulation": "21 CFR 56.113",
            })

        view = self._submission_view(submission)
        view["side_effects"] = side_effects
        view["deadlines_created"] = deadlines_created
        return view

    @tool
    def implement_amendment(self, amendment_id: Optional[str] = None, implementation_date: Optional[str] = None,
                            emergency_exception: bool = False, irb_notification_date: Optional[str] = None) -> dict:
        """Implement a protocol amendment once its IRB approval gate is satisfied (312.30(b)(2)).

        Args:
            amendment_id: Amendment to implement.
            implementation_date: Date the change takes effect.
            emergency_exception: Implement immediately to eliminate an apparent immediate hazard.
            irb_notification_date: IRB report date when emergency_exception is true (56.104(c)).

        Returns:
            Dictionary with the amendment status and deadlines_created, or a refusal envelope.
        """
        if not amendment_id or not implementation_date:
            return self._error(422, "MISSING_REQUIRED_FIELD",
                               "amendment_id and implementation_date are required.",
                               details={"amendment_id": amendment_id, "implementation_date": implementation_date})
        amendment = self.config.amendments.get(amendment_id)
        if amendment is None:
            return self._error(404, "AMENDMENT_NOT_FOUND", "No amendment with that id.",
                               details={"amendment_id": amendment_id})
        if not _is_date(implementation_date):
            return self._error(422, "INVALID_ARGUMENT", "implementation_date must be an ISO-8601 date.",
                               details={"field": "implementation_date"})
        if amendment.status in ("IMPLEMENTED", "IMPLEMENTED_UNDER_EMERGENCY_EXCEPTION"):
            return self._error(409, "ALREADY_IMPLEMENTED",
                               "Amendment %s was already implemented on %s."
                               % (amendment_id, amendment.implementation_date),
                               details={"amendment_id": amendment_id, "implementation_date": amendment.implementation_date})
        windows = self._windows()
        if emergency_exception:
            deadline = _add_working_days(implementation_date, windows.irb_report_window_working_days)
            if not irb_notification_date or not _is_date(irb_notification_date):
                return self._error(409, "EMERGENCY_NOTIFICATION_OVERDUE",
                                   "Emergency use must be reported to the IRB within 5 working days of "
                                   "implementation; irb_notification_date is required.",
                                   regulation="21 CFR 56.104(c)",
                                   details={"amendment_id": amendment_id, "implementation_date": implementation_date,
                                            "irb_notification_deadline": deadline})
            if _days_between(deadline, irb_notification_date) > 0:
                return self._error(409, "EMERGENCY_NOTIFICATION_OVERDUE",
                                   "The IRB notification is later than the 5-working-day emergency window.",
                                   regulation="21 CFR 56.104(c)",
                                   details={"amendment_id": amendment_id, "irb_notification_deadline": deadline,
                                            "irb_notification_date": irb_notification_date})
        else:
            submission = self.config.irb_submissions.get(amendment.irb_submission_id or "")
            if submission is None or submission.determination not in ("APPROVED", "APPROVED_WITH_MODIFICATIONS"):
                return self._error(409, "IRB_APPROVAL_REQUIRED",
                                   "Amendment %s cannot be implemented: no IRB approval recorded for %s."
                                   % (amendment_id, amendment.irb_submission_id),
                                   regulation="21 CFR 312.30(b)(2)(i)(b)",
                                   details={"amendment_id": amendment_id,
                                            "irb_submission_id": amendment.irb_submission_id,
                                            "determination": submission.determination if submission else None})
            if amendment.irb_approval_date and implementation_date < amendment.irb_approval_date:
                return self._error(409, "IRB_APPROVAL_REQUIRED",
                                   "The implementation date precedes the IRB approval date.",
                                   regulation="21 CFR 312.30(b)(2)(i)(b)",
                                   details={"amendment_id": amendment_id,
                                            "irb_approval_date": amendment.irb_approval_date,
                                            "implementation_date": implementation_date})
            if amendment.amendment_type == "CHANGE_IN_PROTOCOL" and amendment.significantly_affects_safety \
                    and not amendment.submitted_to_fda_date:
                return self._error(409, "FDA_SUBMISSION_REQUIRED",
                                   "A change in protocol that significantly affects safety must be submitted to FDA.",
                                   regulation="21 CFR 312.30(b)(2)(i)(a)",
                                   details={"amendment_id": amendment_id,
                                            "submitted_to_fda_date": amendment.submitted_to_fda_date})
        amendment.status = ("IMPLEMENTED_UNDER_EMERGENCY_EXCEPTION" if emergency_exception else "IMPLEMENTED")
        amendment.implementation_date = implementation_date
        amendment.emergency_exception = bool(emergency_exception)
        if emergency_exception:
            amendment.irb_notification_date = irb_notification_date
        due_date = _add_days(implementation_date, windows.record_update_window_days)
        return {
            "amendment_id": amendment_id,
            "study_id": amendment.study_id,
            "status": amendment.status,
            "implementation_date": implementation_date,
            "emergency_exception": amendment.emergency_exception,
            "irb_submission_id": amendment.irb_submission_id,
            "deadlines_created": [{
                "category": "REGISTRY_UPDATE",
                "obligation": "Submit protocol-record update after IRB-approved amendment %s" % amendment_id,
                "due_date": due_date,
                "regulation": "42 CFR 11.64(a)(1)(B)",
            }],
        }

    @tool
    def create_consent_version(self, study_id: Optional[str] = None, version: Optional[str] = None,
                               version_date: Optional[str] = None, amendment_id: Optional[str] = None,
                               includes_registry_statement: bool = True,
                               requires_reconsent: bool = False,
                               reconsent_due_date: Optional[str] = None) -> dict:
        """Open a consent-version draft (21 CFR 50.25, 50.27; 56.109(b)-(d)).

        Args:
            study_id: Owning study.
            version: Version label, e.g. 3.0.
            version_date: Date of the version.
            amendment_id: Amendment that forced the revision.
            includes_registry_statement: Whether the document carries the 50.25(c) registry statement.
            requires_reconsent: Whether enrolled subjects must re-consent.
            reconsent_due_date: Explicit re-consent due date; otherwise derived from the policy window.

        Returns:
            The created consent version, or a refusal envelope.
        """
        if not study_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "study_id is required.", details={"field": "study_id"})
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error(404, "STUDY_NOT_FOUND", "No study with that id.", details={"study_id": study_id})
        version_text = str(version).strip() if version is not None else ""
        if _CONSENT_VERSION_PATTERN.match(version_text) is None:
            return self._error(422, "INVALID_ARGUMENT",
                               "version must be a dotted number with exactly one decimal point, e.g. 3.0.",
                               details={"field": "version", "value": version})
        if not version_date or not _is_date(version_date):
            return self._error(422, "MISSING_REQUIRED_FIELD", "version_date must be an ISO-8601 date.",
                               details={"field": "version_date"})
        if reconsent_due_date is not None and not _is_date(reconsent_due_date):
            return self._error(422, "INVALID_ARGUMENT", "reconsent_due_date must be an ISO-8601 date.",
                               details={"field": "reconsent_due_date"})
        consent_version_id = "ICF-%s" % version_text
        if consent_version_id in self.config.consent_versions:
            return self._error(409, "VERSION_ALREADY_EXISTS",
                               "Consent version %s already exists." % consent_version_id,
                               details={"consent_version_id": consent_version_id})
        amendment = None
        if amendment_id:
            amendment = self.config.amendments.get(amendment_id)
            if amendment is None or amendment.study_id != study_id:
                return self._error(404, "SOURCE_ENTITY_NOT_FOUND", "No amendment with that id on this study.",
                                   details={"amendment_id": amendment_id, "study_id": study_id})
        if study.is_applicable_clinical_trial and not includes_registry_statement:
            return self._error(422, "REGISTRY_STATEMENT_REQUIRED",
                               "An applicable clinical trial consent document must include the 50.25(c) "
                               "registry statement.",
                               regulation="21 CFR 50.25(c)",
                               details={"study_id": study_id, "is_applicable_clinical_trial": True})
        forced = bool(amendment and amendment.increases_risk_to_subjects)
        effective_requires = requires_reconsent or forced
        created = ConsentVersion(
            consent_version_id=consent_version_id,
            study_id=study_id,
            version=version_text,
            version_date=version_date,
            irb_approval_date=None,
            effective_date=None,
            superseded=False,
            includes_registry_statement=includes_registry_statement,
            amendment_id=amendment_id,
            requires_reconsent=effective_requires,
            reconsent_due_date=reconsent_due_date,
            state="DRAFT",
        )
        self.config.consent_versions[consent_version_id] = created
        return created.model_dump()

    @tool
    def list_consent_versions(self, study_id: Optional[str] = None, state: Optional[str] = None,
                              active_only: bool = False) -> dict:
        """List a study's consent versions and how many subjects sit on each.

        Args:
            study_id: Owning study.
            state: Restrict to one consent-version state.
            active_only: Only versions currently effective.

        Returns:
            Dictionary with consent_versions and total_count, or a refusal envelope.
        """
        if not study_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "study_id is required.", details={"field": "study_id"})
        if study_id not in self.config.studies:
            return self._error(404, "STUDY_NOT_FOUND", "Cannot list consent versions: no such study.",
                               details={"study_id": study_id})
        if state is not None and state not in REFERENCE_TABLES["consent_version_state"]:
            return self._error(400, "INVALID_FILTER", "Unknown consent-version state %s." % state,
                               details={"parameter": "state"})
        rows = []
        for version in self._consent_versions_of(study_id):
            if state is not None and version.state != state:
                continue
            if active_only and version.state != "ACTIVE":
                continue
            on_version = len([s for s in self._subjects_of(study_id)
                              if s.current_consent_version_id == version.consent_version_id])
            rows.append({
                "consent_version_id": version.consent_version_id,
                "version": version.version,
                "state": version.state,
                "effective_date": version.effective_date,
                "requires_reconsent": version.requires_reconsent,
                "reconsent_due_date": version.reconsent_due_date,
                "subjects_on_version": on_version,
            })
        return {"consent_versions": rows, "total_count": len(rows)}

    @tool
    def list_subjects(self, study_id: Optional[str] = None, status: Optional[str] = None,
                      reconsent_required_only: bool = False, page_size: int = 20,
                      page_token: Optional[str] = None) -> dict:
        """List a study's subjects with their re-consent state.

        Args:
            study_id: Owning study.
            status: Restrict to one subject status.
            reconsent_required_only: Only subjects whose current version is outdated.
            page_size: Rows per page, clamped to 1..100.
            page_token: Opaque token from a previous response.

        Returns:
            Dictionary with subjects, total_count and next_page_token, or a refusal envelope.
        """
        if not study_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "study_id is required.", details={"field": "study_id"})
        if study_id not in self.config.studies:
            return self._error(404, "STUDY_NOT_FOUND", "Cannot list subjects: no such study.",
                               details={"study_id": study_id})
        if status is not None and status not in REFERENCE_TABLES["subject_status"]:
            return self._error(400, "INVALID_FILTER", "Unknown subject status %s." % status,
                               details={"parameter": "status"})
        if not isinstance(page_size, int) or page_size < 1:
            return self._error(400, "INVALID_FILTER", "page_size must be a positive integer.",
                               details={"parameter": "page_size"})
        size = min(page_size, 100)
        offset = 0
        if page_token is not None:
            if not str(page_token).isdigit():
                return self._error(400, "INVALID_FILTER", "Malformed page_token.",
                                   details={"parameter": "page_token"})
            offset = int(page_token)
        matches = []
        for subject in self._subjects_of(study_id):
            if status is not None and subject.status != status:
                continue
            required, _due = self._reconsent_state(subject)
            if reconsent_required_only and not required:
                continue
            matches.append(self._subject_view(subject))
        page = matches[offset:offset + size]
        next_token = str(offset + size) if (offset + size) < len(matches) else None
        return {"subjects": page, "total_count": len(matches), "next_page_token": next_token}

    @tool
    def get_subject(self, subject_id: Optional[str] = None) -> dict:
        """Read one subject with its consent history and linked safety events.

        Args:
            subject_id: Subject id, e.g. STD-2026-014-0007.

        Returns:
            The subject record plus consent_history and safety_events, or SUBJECT_NOT_FOUND.
        """
        if not subject_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "subject_id is required.",
                               details={"field": "subject_id"})
        subject = self.config.subjects.get(subject_id)
        if subject is None:
            return self._error(404, "SUBJECT_NOT_FOUND", "No subject with that id.",
                               details={"subject_id": subject_id})
        view = self._subject_view(subject)
        view["consent_history"] = [entry.model_dump() for entry in subject.consent_history]
        view["safety_events"] = [
            {
                "safety_event_id": event.safety_event_id,
                "event_term": event.event_term,
                "classification": event.classification,
            }
            for event in self._events_of(subject.study_id) if event.subject_id == subject_id
        ]
        return view

    @tool
    def record_subject_consent(self, study_id: Optional[str] = None, consented_version_id: Optional[str] = None,
                               consented_date: Optional[str] = None, subject_id: Optional[str] = None,
                               status: str = "SCREENING", enrollment_date: Optional[str] = None,
                               arm: Optional[str] = None) -> dict:
        """Record a subject consent; the first ENROLLED subject starts the 21-day registration clock.

        Args:
            study_id: Owning study.
            consented_version_id: Consent version signed.
            consented_date: Date the ICF was signed, not after today.
            subject_id: Pre-assigned screening number; omit to allocate.
            status: SCREENING | ENROLLED.
            enrollment_date: Enrollment date when status is ENROLLED.
            arm: Registry arm label.

        Returns:
            Dictionary with the subject, study_clocks and any deadline_created, or a refusal envelope.
        """
        if not study_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "study_id is required.", details={"field": "study_id"})
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error(404, "STUDY_NOT_FOUND", "No study with that id.", details={"study_id": study_id})
        if not consented_version_id or not consented_date:
            return self._error(422, "MISSING_REQUIRED_FIELD",
                               "consented_version_id and consented_date are required.",
                               details={"consented_version_id": consented_version_id,
                                        "consented_date": consented_date})
        version = self.config.consent_versions.get(consented_version_id)
        if version is None or version.study_id != study_id:
            return self._error(409, "CONSENT_VERSION_NOT_EFFECTIVE",
                               "Consent version %s is not usable for this study." % consented_version_id,
                               regulation="21 CFR 50.27; 56.109(b)",
                               details={"consent_version_id": consented_version_id, "study_id": study_id})
        if not _is_date(consented_date):
            return self._error(422, "INVALID_ARGUMENT", "consented_date must be an ISO-8601 date.",
                               details={"field": "consented_date"})
        if status not in ("SCREENING", "ENROLLED"):
            return self._error(422, "INVALID_ARGUMENT", "status must be SCREENING or ENROLLED.",
                               details={"status": status})
        if version.state not in ("APPROVED", "ACTIVE"):
            return self._error(409, "CONSENT_VERSION_NOT_EFFECTIVE",
                               "Consent version %s is in state %s and may not be used."
                               % (consented_version_id, version.state),
                               regulation="21 CFR 50.27; 56.109(b)",
                               details={"consent_version_id": consented_version_id, "state": version.state})
        if not version.effective_date or version.effective_date > consented_date:
            return self._error(409, "CONSENT_VERSION_NOT_EFFECTIVE",
                               "Consent version %s is not effective on %s."
                               % (consented_version_id, consented_date),
                               regulation="21 CFR 50.27; 56.109(b)",
                               details={"consent_version_id": consented_version_id,
                                        "effective_date": version.effective_date,
                                        "consented_date": consented_date})
        if consented_date > self._today():
            return self._error(422, "INVALID_ARGUMENT", "consented_date is after today.",
                               details={"consented_date": consented_date, "today": self._today()})
        if version.irb_approval_date and consented_date < version.irb_approval_date:
            return self._error(409, "CONSENT_BEFORE_IRB_APPROVAL",
                               "The subject consented before the IRB approved the version.",
                               regulation="21 CFR 56.109(a)",
                               details={"consent_version_id": consented_version_id,
                                        "irb_approval_date": version.irb_approval_date,
                                        "consented_date": consented_date})
        enroll_date: Optional[str] = None
        if status == "ENROLLED":
            enroll_date = enrollment_date or consented_date
            if not _is_date(enroll_date):
                return self._error(422, "INVALID_ARGUMENT", "enrollment_date must be an ISO-8601 date.",
                                   details={"field": "enrollment_date"})
            if enroll_date < consented_date:
                return self._error(422, "INVALID_ARGUMENT", "enrollment_date precedes consented_date.",
                                   details={"enrollment_date": enroll_date, "consented_date": consented_date})
            if study.site_status != "ACTIVE":
                return self._error(409, "STUDY_NOT_ACTIVE",
                                   "Cannot enroll: the site status is %s." % study.site_status,
                                   details={"study_id": study_id, "site_status": study.site_status})
            expiration = study.irb_approval_expiration_date
            if expiration and (expiration < enroll_date or expiration < self._today()):
                return self._error(409, "IRB_APPROVAL_LAPSED",
                                   "Cannot enroll: the IRB approval expired %s." % expiration,
                                   regulation="21 CFR 56.109(f)",
                                   details={"study_id": study_id, "irb_approval_expiration_date": expiration})
        elif enrollment_date is not None and not _is_date(enrollment_date):
            return self._error(422, "INVALID_ARGUMENT", "enrollment_date must be an ISO-8601 date.",
                               details={"field": "enrollment_date"})
        if subject_id is not None and subject_id in self.config.subjects:
            return self._error(409, "SUBJECT_ID_CONFLICT", "Subject id %s is already in use." % subject_id,
                               details={"subject_id": subject_id})
        if subject_id is not None and re.match(r"^%s-\d{4}$" % re.escape(study_id), subject_id) is None:
            return self._error(409, "SUBJECT_ID_CONFLICT",
                               "Subject id %s is not a screening number of study %s." % (subject_id, study_id),
                               details={"subject_id": subject_id, "study_id": study_id})
        if subject_id is None:
            sequence = self.config.subject_counters.get(study_id, 0) + 1
            self.config.subject_counters[study_id] = sequence
            subject_id = "%s-%04d" % (study_id, sequence)
        subject = Subject(
            subject_id=subject_id,
            study_id=study_id,
            status=status,
            consented_version_id=consented_version_id,
            consented_date=consented_date,
            current_consent_version_id=consented_version_id,
            consent_history=[ConsentEvent(consent_version_id=consented_version_id, date=consented_date)],
            reconsent_required=False,
            reconsent_due_date=None,
            enrollment_date=enroll_date if status == "ENROLLED" else None,
            arm=arm,
            withdrawal_reason=None,
            status_change_date=enroll_date if status == "ENROLLED" else consented_date,
        )
        self.config.subjects[subject_id] = subject
        self._sync_reconsent()
        deadline_created = None
        if status == "ENROLLED":
            deadline_created = self._register_first_enrollment(study, enroll_date or consented_date)
        self._recompute_enrollment_actual(study_id)
        return {
            "subject": self._subject_view(self.config.subjects[subject_id]),
            "study_clocks": {
                "first_enrollment_date": study.first_enrollment_date,
                "registration_due_date": study.registration_due_date,
                "enrollment_actual": study.enrollment_actual,
            },
            "deadline_created": deadline_created,
        }

    @tool
    def update_subject_status(self, subject_id: Optional[str] = None, status: Optional[str] = None,
                              status_change_date: Optional[str] = None,
                              withdrawal_reason: Optional[str] = None) -> dict:
        """Move a subject along the legal lifecycle and maintain the enrollment count.

        Args:
            subject_id: Subject to transition.
            status: Target status.
            status_change_date: Effective date of the change.
            withdrawal_reason: Required when status is WITHDRAWN.

        Returns:
            Dictionary with the updated subject and enrollment_actual, or a refusal envelope.
        """
        if not subject_id or not status or not status_change_date:
            return self._error(422, "MISSING_REQUIRED_FIELD",
                               "subject_id, status and status_change_date are required.",
                               details={"subject_id": subject_id, "status": status,
                                        "status_change_date": status_change_date})
        subject = self.config.subjects.get(subject_id)
        if subject is None:
            return self._error(404, "SUBJECT_NOT_FOUND", "No subject with that id.",
                               details={"subject_id": subject_id})
        if status not in REFERENCE_TABLES["subject_status"]:
            return self._error(422, "INVALID_ARGUMENT", "Unknown subject status %s." % status,
                               details={"status": status})
        if not _is_date(status_change_date):
            return self._error(422, "INVALID_ARGUMENT", "status_change_date must be an ISO-8601 date.",
                               details={"field": "status_change_date"})
        allowed = {
            "SCREENING": ("ENROLLED", "SCREEN_FAILURE", "WITHDRAWN"),
            "ENROLLED": ("ON_TREATMENT", "COMPLETED", "WITHDRAWN", "LOST_TO_FOLLOW_UP"),
            "ON_TREATMENT": ("COMPLETED", "WITHDRAWN", "LOST_TO_FOLLOW_UP"),
            "SCREEN_FAILURE": (),
            "COMPLETED": (),
            "WITHDRAWN": (),
            "LOST_TO_FOLLOW_UP": (),
        }
        if status not in allowed.get(subject.status, ()):
            return self._error(409, "INVALID_STATUS_TRANSITION",
                               "Cannot move a %s subject to %s." % (subject.status, status),
                               details={"subject_id": subject_id, "from": subject.status, "to": status})
        study = self.config.studies[subject.study_id]
        if status in ("ENROLLED", "ON_TREATMENT") and study.site_status in ("SUSPENDED", "ENROLLMENT_PAUSED"):
            return self._error(409, "STUDY_ENROLLMENT_BLOCKED",
                               "Enrollment is blocked while the site status is %s." % study.site_status,
                               regulation="21 CFR 56.113",
                               details={"study_id": study.study_id, "site_status": study.site_status,
                                        "subject_id": subject_id})
        if status == "WITHDRAWN" and not withdrawal_reason:
            return self._error(422, "WITHDRAWAL_REASON_REQUIRED",
                               "A withdrawal reason is required when a subject is WITHDRAWN.",
                               details={"subject_id": subject_id})
        if status == "WITHDRAWN":
            subject.withdrawal_reason = withdrawal_reason
        subject.status = status
        subject.status_change_date = status_change_date
        if status == "ENROLLED":
            if not subject.enrollment_date:
                subject.enrollment_date = status_change_date
            study = self.config.studies[subject.study_id]
            self._register_first_enrollment(study, subject.enrollment_date)
        self._recompute_enrollment_actual(subject.study_id)
        return {
            "subject_id": subject.subject_id,
            "study_id": subject.study_id,
            "status": subject.status,
            "status_change_date": subject.status_change_date,
            "enrollment_actual": study.enrollment_actual,
            "withdrawal_reason": subject.withdrawal_reason,
        }

    @tool
    def record_reconsent(self, subject_id: Optional[str] = None, consent_version_id: Optional[str] = None,
                         reconsent_date: Optional[str] = None) -> dict:
        """Record a subject's re-consent on a newer version and clear the obligation.

        Args:
            subject_id: Subject re-consenting.
            consent_version_id: Newer consent version signed.
            reconsent_date: Date signed.

        Returns:
            Dictionary with the subject's consent state and any warnings, or a refusal envelope.
        """
        if not subject_id or not consent_version_id or not reconsent_date:
            return self._error(422, "MISSING_REQUIRED_FIELD",
                               "subject_id, consent_version_id and reconsent_date are required.",
                               details={"subject_id": subject_id, "consent_version_id": consent_version_id,
                                        "reconsent_date": reconsent_date})
        subject = self.config.subjects.get(subject_id)
        if subject is None:
            return self._error(404, "SUBJECT_NOT_FOUND", "No subject with that id.",
                               details={"subject_id": subject_id})
        version = self.config.consent_versions.get(consent_version_id)
        if version is None or version.study_id != subject.study_id:
            return self._error(409, "CONSENT_VERSION_NOT_EFFECTIVE",
                               "Consent version %s is not usable for this subject." % consent_version_id,
                               regulation="21 CFR 50.27; 56.109(b)",
                               details={"consent_version_id": consent_version_id,
                                        "subject_id": subject_id})
        if not _is_date(reconsent_date):
            return self._error(422, "INVALID_ARGUMENT", "reconsent_date must be an ISO-8601 date.",
                               details={"field": "reconsent_date"})
        if version.state not in ("APPROVED", "ACTIVE"):
            return self._error(409, "CONSENT_VERSION_NOT_EFFECTIVE",
                               "Consent version %s is in state %s and may not be used."
                               % (consent_version_id, version.state),
                               regulation="21 CFR 50.27; 56.109(b)",
                               details={"consent_version_id": consent_version_id, "state": version.state})
        if not version.effective_date or version.effective_date > reconsent_date:
            return self._error(409, "CONSENT_VERSION_NOT_EFFECTIVE",
                               "Consent version %s is not effective on %s."
                               % (consent_version_id, reconsent_date),
                               regulation="21 CFR 50.27; 56.109(b)",
                               details={"consent_version_id": consent_version_id,
                                        "effective_date": version.effective_date,
                                        "reconsent_date": reconsent_date})
        if _version_key(consent_version_id) <= _version_key(subject.current_consent_version_id):
            return self._error(409, "VERSION_NOT_NEWER",
                               "%s is not newer than the subject's current version." % consent_version_id,
                               details={"subject_id": subject_id, "consent_version_id": consent_version_id,
                                        "current_consent_version_id": subject.current_consent_version_id})
        previous_due = subject.reconsent_due_date
        warnings: List[dict] = []
        if previous_due and reconsent_date > previous_due:
            warnings.append({
                "code": "RECONSENT_OVERDUE",
                "message": "Re-consent recorded after the due date %s." % previous_due,
                "regulation": "21 CFR 56.108(a)(4)",
            })
        subject.current_consent_version_id = consent_version_id
        subject.reconsent_date = reconsent_date
        subject.consent_history.append(ConsentEvent(consent_version_id=consent_version_id,
                                                    date=reconsent_date))
        self._sync_reconsent()
        view = self._subject_view(self.config.subjects[subject_id])
        view["consent_history"] = [entry.model_dump() for entry in self.config.subjects[subject_id].consent_history]
        view["warnings"] = warnings
        return view

    @tool
    def report_safety_event(self, study_id: Optional[str] = None, subject_id: Optional[str] = None,
                            event_term: Optional[str] = None, onset_date: Optional[str] = None,
                            awareness_date: Optional[str] = None, severity: str = "MILD",
                            is_serious: Optional[bool] = None, seriousness_criteria: Optional[List[str]] = None,
                            is_expected: Optional[bool] = None, causality: str = "NOT_RELATED",
                            report_type: str = "INITIAL") -> dict:
        """Record an AE/SAE, derive its classification and create the reporting obligations.

        Args:
            study_id: Owning study.
            subject_id: Subject experiencing the event.
            event_term: Verbatim reported term.
            onset_date: Onset date.
            awareness_date: Site's first receipt, not before onset_date.
            severity: MILD | MODERATE | SEVERE.
            is_serious: Whether the event is serious (312.32(a)).
            seriousness_criteria: 312.32(a) seriousness criteria.
            is_expected: Whether the event is expected from the risk information.
            causality: Investigator causality assessment.
            report_type: INITIAL | FOLLOW_UP.

        Returns:
            Dictionary with the event, its classification derivation and reporting_obligations,
            or a refusal envelope.
        """
        if not study_id or not subject_id or not event_term or not onset_date or not awareness_date:
            return self._error(422, "MISSING_REQUIRED_FIELD",
                               "study_id, subject_id, event_term, onset_date and awareness_date are required.",
                               details={"study_id": study_id, "subject_id": subject_id,
                                        "event_term": event_term, "onset_date": onset_date,
                                        "awareness_date": awareness_date})
        if study_id not in self.config.studies:
            return self._error(404, "STUDY_NOT_FOUND", "No study with that id.", details={"study_id": study_id})
        subject = self.config.subjects.get(subject_id)
        if subject is None or subject.study_id != study_id:
            return self._error(404, "SUBJECT_NOT_FOUND", "No such subject on this study.",
                               details={"subject_id": subject_id, "study_id": study_id})
        if not _is_date(onset_date) or not _is_date(awareness_date):
            return self._error(422, "INVALID_ARGUMENT", "onset_date and awareness_date must be ISO-8601 dates.",
                               details={"onset_date": onset_date, "awareness_date": awareness_date})
        if onset_date > awareness_date:
            return self._error(422, "ONSET_AFTER_AWARENESS", "The onset date is after the awareness date.",
                               details={"onset_date": onset_date, "awareness_date": awareness_date})
        if is_serious is None or is_expected is None:
            return self._error(422, "MISSING_REQUIRED_FIELD", "is_serious and is_expected are required.",
                               details={"is_serious": is_serious, "is_expected": is_expected})
        if severity not in REFERENCE_TABLES["severity"]:
            return self._error(422, "INVALID_ARGUMENT", "Unknown severity %s." % severity,
                               details={"severity": severity})
        if causality not in REFERENCE_TABLES["causality"]:
            return self._error(422, "INVALID_ARGUMENT", "Unknown causality %s." % causality,
                               details={"causality": causality})
        criteria = list(seriousness_criteria or [])
        for item in criteria:
            if item not in REFERENCE_TABLES["seriousness_criteria"]:
                return self._error(422, "INVALID_ARGUMENT", "Unknown seriousness criterion %s." % item,
                                   details={"seriousness_criteria": criteria})
        if is_serious and not criteria:
            return self._error(422, "SERIOUSNESS_CRITERIA_REQUIRED",
                               "A serious event requires at least one seriousness criterion.",
                               regulation="21 CFR 312.32(a)",
                               details={"is_serious": is_serious, "seriousness_criteria": []})
        if report_type not in ("INITIAL", "FOLLOW_UP"):
            return self._error(422, "INVALID_ARGUMENT", "report_type must be INITIAL or FOLLOW_UP.",
                               details={"report_type": report_type})
        reasonable = causality in ("POSSIBLY_RELATED", "PROBABLY_RELATED", "DEFINITELY_RELATED")
        fatal = "DEATH" in criteria or "LIFE_THREATENING" in criteria
        classification = _classify(is_serious, is_expected, reasonable, fatal)
        windows = self._windows()
        due_days = (windows.sae_notification_window_hours + 23) // 24
        communication_due = _add_days(awareness_date, due_days)
        counter = self._next_sequence("safety_event_counter")
        safety_event_id = "SAE-%s-%04d" % (self._year(), counter)
        event = SafetyEvent(
            safety_event_id=safety_event_id,
            study_id=study_id,
            subject_id=subject_id,
            event_term=event_term,
            onset_date=onset_date,
            awareness_date=awareness_date,
            severity=severity,
            is_serious=bool(is_serious),
            seriousness_criteria=criteria,
            is_expected=bool(is_expected),
            causality=causality,
            has_reasonable_possibility=reasonable,
            is_fatal_or_life_threatening=fatal,
            classification=classification,
            sponsor_notification_required=bool(is_serious),
            sponsor_notification_date=None,
            sponsor_notification_due_date=communication_due if is_serious else None,
            sponsor_ind_report_received_date=None,
            sponsor_ind_classification=None,
            sponsor_fda_submission_date=None,
            irb_forward_due_date=None,
            irb_submission_id=None,
            reports=[SafetyReportEntry(
                report_type=report_type,
                date=awareness_date,
                summary="%s notification" % ("Initial" if report_type == "INITIAL" else "Follow-up"),
            )],
        )
        self.config.safety_events[safety_event_id] = event
        obligations: List[dict] = []
        if is_serious:
            obligations.append({
                "obligation": "Notify sponsor of serious adverse event",
                "regulation": "21 CFR 312.64(b)",
                "window": "immediately",
                "due_date": communication_due,
                "status": "PENDING",
            })
        if classification in ("SERIOUS_UNEXPECTED_SUSPECTED", "UNEXPECTED_FATAL_OR_LIFE_THREATENING_SUSPECTED"):
            window = "7 calendar days" if classification == "UNEXPECTED_FATAL_OR_LIFE_THREATENING_SUSPECTED" else "15 calendar days"
            regulation = "21 CFR 312.32(c)(2)" if classification == "UNEXPECTED_FATAL_OR_LIFE_THREATENING_SUSPECTED" else "21 CFR 312.32(c)(1)"
            obligations.append({
                "obligation": "Sponsor IND safety report to FDA (%s)" % window,
                "regulation": regulation,
                "window": window,
                "basis": "sponsor determination date",
                "status": "SPONSOR_OWNED",
            })
        if report_type == "FOLLOW_UP":
            obligations.append({
                "obligation": "Followup IND safety report after reclassification",
                "regulation": "21 CFR 312.32(d)(3)",
                "window": "15 calendar days",
                "basis": "determination date",
                "status": "SPONSOR_OWNED",
            })
        view = self._event_view(event)
        view["reporting_obligations"] = obligations
        return view

    @tool
    def list_safety_events(self, study_id: Optional[str] = None, subject_id: Optional[str] = None,
                           classification: Optional[str] = None, reporting_overdue_only: bool = False,
                           page_size: int = 20, page_token: Optional[str] = None) -> dict:
        """List safety events with their pending sponsor and IRB reporting state.

        Args:
            study_id: Owning study.
            subject_id: Restrict to one subject.
            classification: Restrict to one classification value.
            reporting_overdue_only: Only events past a reporting due date.
            page_size: Rows per page, clamped to 1..100.
            page_token: Opaque token from a previous response.

        Returns:
            Dictionary with safety_events, total_count and next_page_token, or a refusal envelope.
        """
        if not study_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "study_id is required.", details={"field": "study_id"})
        if study_id not in self.config.studies:
            return self._error(404, "STUDY_NOT_FOUND", "Cannot list safety events: no such study.",
                               details={"study_id": study_id})
        if classification is not None and classification not in REFERENCE_TABLES["safety_classification"]:
            return self._error(400, "INVALID_FILTER", "Unknown classification %s." % classification,
                               details={"parameter": "classification"})
        if not isinstance(page_size, int) or page_size < 1:
            return self._error(400, "INVALID_FILTER", "page_size must be a positive integer.",
                               details={"parameter": "page_size"})
        size = min(page_size, 100)
        offset = 0
        if page_token is not None:
            if not str(page_token).isdigit():
                return self._error(400, "INVALID_FILTER", "Malformed page_token.",
                                   details={"parameter": "page_token"})
            offset = int(page_token)
        today = self._today()
        matches = []
        for event in self._events_of(study_id):
            if subject_id is not None and event.subject_id != subject_id:
                continue
            if classification is not None and event.classification != classification:
                continue
            sponsor_pending = bool(event.sponsor_notification_required and not event.sponsor_notification_date)
            irb_pending = bool(event.sponsor_ind_report_received_date and not event.irb_submission_id
                               and event.sponsor_ind_classification != "NOT_REPORTABLE")
            due_dates = []
            if sponsor_pending and event.sponsor_notification_due_date:
                due_dates.append(event.sponsor_notification_due_date)
            if irb_pending and event.irb_forward_due_date:
                due_dates.append(event.irb_forward_due_date)
            overdue = 0
            for due in due_dates:
                overdue = max(overdue, max(0, _days_between(due, today)))
            if reporting_overdue_only and overdue == 0:
                continue
            matches.append({
                "safety_event_id": event.safety_event_id,
                "study_id": event.study_id,
                "subject_id": event.subject_id,
                "event_term": event.event_term,
                "classification": event.classification,
                "is_serious": event.is_serious,
                "awareness_date": event.awareness_date,
                "sponsor_notification_pending": sponsor_pending,
                "irb_forward_pending": irb_pending,
                "days_overdue": overdue,
            })
        page = matches[offset:offset + size]
        next_token = str(offset + size) if (offset + size) < len(matches) else None
        return {"safety_events": page, "total_count": len(matches), "next_page_token": next_token}

    @tool
    def get_safety_event(self, safety_event_id: Optional[str] = None) -> dict:
        """Read one safety event with its classification derivation and report chain.

        Args:
            safety_event_id: Safety-event id, e.g. SAE-2026-0031.

        Returns:
            The event with the applied rule, regulation and linked IRB submission, or
            SAFETY_EVENT_NOT_FOUND.
        """
        if not safety_event_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "safety_event_id is required.",
                               details={"field": "safety_event_id"})
        event = self.config.safety_events.get(safety_event_id)
        if event is None:
            return self._error(404, "SAFETY_EVENT_NOT_FOUND", "No safety event with that id.",
                               details={"safety_event_id": safety_event_id})
        view = self._event_view(event)
        if event.irb_submission_id and event.irb_submission_id in self.config.irb_submissions:
            submission = self.config.irb_submissions[event.irb_submission_id]
            view["linked_irb_submission"] = {
                "submission_id": submission.submission_id,
                "submission_type": submission.submission_type,
                "determination": submission.determination,
                "submitted_date": submission.submitted_date,
            }
        else:
            view["linked_irb_submission"] = None
        return view

    @tool
    def notify_sponsor_of_safety_event(self, safety_event_id: Optional[str] = None,
                                       notification_date: Optional[str] = None,
                                       method: Optional[str] = None,
                                       narrative: Optional[str] = None) -> dict:
        """Record the investigator's immediate report of a serious adverse event to the sponsor.

        Args:
            safety_event_id: Event being reported.
            notification_date: Date of the site-to-sponsor notification.
            method: PHONE | FAX | EMAIL | PORTAL.
            narrative: Narrative of the notification.

        Returns:
            Dictionary with the notification dates and any warnings, or a refusal envelope.
        """
        if not safety_event_id or not notification_date:
            return self._error(422, "MISSING_REQUIRED_FIELD",
                               "safety_event_id and notification_date are required.",
                               details={"safety_event_id": safety_event_id,
                                        "notification_date": notification_date})
        event = self.config.safety_events.get(safety_event_id)
        if event is None:
            return self._error(404, "SAFETY_EVENT_NOT_FOUND", "No safety event with that id.",
                               details={"safety_event_id": safety_event_id})
        if not event.sponsor_notification_required:
            return self._error(409, "NOT_ALREADY_REPORTED",
                               "This event does not require sponsor notification.",
                               details={"safety_event_id": safety_event_id, "is_serious": event.is_serious})
        if not _is_date(notification_date):
            return self._error(422, "INVALID_ARGUMENT", "notification_date must be an ISO-8601 date.",
                               details={"field": "notification_date"})
        if notification_date < event.awareness_date:
            return self._error(409, "NOTIFICATION_DATE_BEFORE_AWARENESS",
                               "The notification date precedes the awareness date.",
                               details={"safety_event_id": safety_event_id,
                                        "awareness_date": event.awareness_date,
                                        "notification_date": notification_date})
        if method is not None and method not in ("PHONE", "FAX", "EMAIL", "PORTAL"):
            return self._error(422, "INVALID_ARGUMENT", "Unknown notification method %s." % method,
                               details={"method": method})
        event.sponsor_notification_date = notification_date
        warnings: List[dict] = []
        due = event.sponsor_notification_due_date
        if due and notification_date > due:
            late = _days_between(due, notification_date)
            warnings.append({
                "code": "SPONSOR_NOTIFICATION_LATE",
                "message": "Notification recorded %d day(s) after the due date %s." % (late, due),
                "regulation": "21 CFR 312.64(b)",
            })
        return {
            "safety_event_id": safety_event_id,
            "sponsor_notification_required": event.sponsor_notification_required,
            "sponsor_notification_date": event.sponsor_notification_date,
            "sponsor_notification_due_date": event.sponsor_notification_due_date,
            "method": method,
            "narrative": narrative,
            "warnings": warnings,
        }

    @tool
    def record_sponsor_safety_report(self, safety_event_id: Optional[str] = None,
                                     received_date: Optional[str] = None,
                                     classification: Optional[str] = None,
                                     sponsor_fda_submission_date: Optional[str] = None) -> dict:
        """Record the inbound sponsor IND safety report and start the IRB-forwarding clock.

        Args:
            safety_event_id: Event for which the IND report was received.
            received_date: Date the site received the sponsor's IND safety report.
            classification: 7_CALENDAR_DAY | 15_CALENDAR_DAY | NOT_REPORTABLE.
            sponsor_fda_submission_date: Sponsor's FDA submission date as reported.

        Returns:
            Dictionary with the forwarding deadline and deadlines_created, or a refusal envelope.
        """
        if not safety_event_id or not received_date or not classification:
            return self._error(422, "MISSING_REQUIRED_FIELD",
                               "safety_event_id, received_date and classification are required.",
                               details={"safety_event_id": safety_event_id, "received_date": received_date,
                                        "classification": classification})
        event = self.config.safety_events.get(safety_event_id)
        if event is None:
            return self._error(404, "SAFETY_EVENT_NOT_FOUND", "No safety event with that id.",
                               details={"safety_event_id": safety_event_id})
        if classification not in REFERENCE_TABLES["sponsor_ind_classification"]:
            return self._error(422, "INVALID_ARGUMENT", "Unknown sponsor Ind classification %s." % classification,
                               details={"classification": classification})
        if not _is_date(received_date):
            return self._error(422, "INVALID_ARGUMENT", "received_date must be an ISO-8601 date.",
                               details={"field": "received_date"})
        if sponsor_fda_submission_date is not None and not _is_date(sponsor_fda_submission_date):
            return self._error(422, "INVALID_ARGUMENT", "sponsor_fda_submission_date must be an ISO-8601 date.",
                               details={"field": "sponsor_fda_submission_date"})
        if classification == "7_CALENDAR_DAY" and event.classification != "UNEXPECTED_FATAL_OR_LIFE_THREATENING_SUSPECTED":
            return self._error(422, "INVALID_CLASSIFICATION_FOR_EVENT",
                               "7_CALENDAR_DAY applies only to unexpected fatal or life-threatening "
                               "suspected reactions.",
                               regulation="21 CFR 312.32(c)(2)",
                               details={"safety_event_id": safety_event_id,
                                        "classification": event.classification})
        if sponsor_fda_submission_date is not None and classification != "NOT_REPORTABLE":
            window = 7 if classification == "7_CALENDAR_DAY" else 15
            if _days_between(received_date, sponsor_fda_submission_date) > window:
                return self._error(422, "FDA_SUBMISSION_WINDOW_EXCEEDED",
                                   "The sponsor's FDA submission is later than the %d-day IND safety report window."
                                   % window,
                                   regulation="21 CFR 312.32(c)",
                                   details={"safety_event_id": safety_event_id,
                                            "received_date": received_date,
                                            "sponsor_fda_submission_date": sponsor_fda_submission_date,
                                            "window_days": window})
        forward_due = _add_working_days(received_date, self._windows().irb_report_window_working_days)
        event.sponsor_ind_report_received_date = received_date
        event.sponsor_ind_classification = classification
        event.sponsor_fda_submission_date = sponsor_fda_submission_date
        event.irb_forward_due_date = forward_due if classification != "NOT_REPORTABLE" else None
        deadlines_created = []
        if classification != "NOT_REPORTABLE":
            deadlines_created.append({
                "category": "SAFETY_REPORTING",
                "obligation": "Forward sponsor IND safety report to IRB (unanticipated problem)",
                "due_date": forward_due,
                "regulation": "21 CFR 56.108(b)",
            })
        return {
            "safety_event_id": safety_event_id,
            "sponsor_ind_report_received_date": received_date,
            "sponsor_ind_classification": classification,
            "sponsor_fda_submission_date": sponsor_fda_submission_date,
            "irb_forward_due_date": event.irb_forward_due_date,
            "deadlines_created": deadlines_created,
        }

    @tool
    def forward_safety_report_to_irb(self, safety_event_id: Optional[str] = None,
                                     submitted_date: Optional[str] = None,
                                     report_type: Optional[str] = None) -> dict:
        """Forward an inbound IND safety report to the IRB as an unanticipated problem.

        Args:
            safety_event_id: Event whose sponsor report is being forwarded.
            submitted_date: Date forwarded to the IRB.
            report_type: UNANTICIPATED_PROBLEM | SAFETY_REPORT_FORWARD | REPORTABLE_NEW_INFORMATION.

        Returns:
            Dictionary with the created submission id and any warnings, or a refusal envelope.
        """
        if not safety_event_id or not submitted_date or not report_type:
            return self._error(422, "MISSING_REQUIRED_FIELD",
                               "safety_event_id, submitted_date and report_type are required.",
                               details={"safety_event_id": safety_event_id, "submitted_date": submitted_date,
                                        "report_type": report_type})
        event = self.config.safety_events.get(safety_event_id)
        if event is None:
            return self._error(404, "SAFETY_EVENT_NOT_FOUND", "No safety event with that id.",
                               details={"safety_event_id": safety_event_id})
        if not event.sponsor_ind_report_received_date:
            return self._error(409, "SPONSOR_REPORT_NOT_RECORDED",
                               "Cannot forward: the sponsor IND safety report has not been recorded.",
                               regulation="21 CFR 56.108(b)",
                               details={"safety_event_id": safety_event_id,
                                        "sponsor_ind_report_received_date": None})
        if event.irb_submission_id:
            return self._error(409, "ALREADY_FORWARDED",
                               "The sponsor IND safety report was already forwarded as %s."
                               % event.irb_submission_id,
                               details={"safety_event_id": safety_event_id,
                                        "irb_submission_id": event.irb_submission_id})
        if report_type not in ("UNANTICIPATED_PROBLEM", "SAFETY_REPORT_FORWARD", "REPORTABLE_NEW_INFORMATION"):
            return self._error(422, "INVALID_ARGUMENT", "Unknown report_type %s." % report_type,
                               details={"report_type": report_type})
        if not _is_date(submitted_date):
            return self._error(422, "INVALID_ARGUMENT", "submitted_date must be an ISO-8601 date.",
                               details={"field": "submitted_date"})
        counter = self._next_sequence("irb_submission_counter")
        submission_id = "IRB-%s-%04d" % (self._year(), counter)
        submission = IrbSubmission(
            submission_id=submission_id,
            study_id=event.study_id,
            safety_event_id=safety_event_id,
            submission_type=report_type,
            review_type="CONVENED",
            submitted_date=submitted_date,
            determination="PENDING",
            required_modifications=[],
        )
        self.config.irb_submissions[submission_id] = submission
        event.irb_submission_id = submission_id
        warnings: List[dict] = []
        due = event.irb_forward_due_date
        if due and submitted_date > due:
            late = _days_between(due, submitted_date)
            warnings.append({
                "code": "IRB_FORWARD_LATE",
                "message": "Forwarded %d day(s) after the due date %s." % (late, due),
                "regulation": "21 CFR 56.108(b)",
            })
        return {
            "safety_event_id": safety_event_id,
            "irb_submission_id": submission_id,
            "report_type": report_type,
            "submitted_date": submitted_date,
            "irb_forward_due_date": due,
            "warnings": warnings,
        }

    @tool
    def create_registry_submission(self, study_id: Optional[str] = None, submission_type: Optional[str] = None,
                                   change_reason: Optional[str] = None, submitted_date: Optional[str] = None,
                                   trigger_date: Optional[str] = None, fields_changed: Optional[List[str]] = None,
                                   delay_certification: str = "NONE",
                                   certification_submitted_date: Optional[str] = None) -> dict:
        """Record an outbound registry submission with its deadline and posting window.

        Args:
            study_id: Owning study.
            submission_type: REGISTRATION | UPDATE | RESULTS.
            change_reason: One of the 11.64(a) change reasons.
            submitted_date: Date transmitted.
            trigger_date: Change event date; required for UPDATE.
            fields_changed: Dotted protocolSection paths that changed.
            delay_certification: NONE | NEW_USE | INITIAL_APPROVAL.
            certification_submitted_date: Required when a certification is filed.

        Returns:
            The created submission with deadline_status, or a refusal envelope.
        """
        if not study_id or not submission_type or not submitted_date:
            return self._error(422, "MISSING_REQUIRED_FIELD",
                               "study_id, submission_type and submitted_date are required.",
                               details={"study_id": study_id, "submission_type": submission_type,
                                        "submitted_date": submitted_date})
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error(404, "STUDY_NOT_FOUND", "No study with that id.", details={"study_id": study_id})
        if submission_type not in REFERENCE_TABLES["registry_submission_type"]:
            return self._error(422, "INVALID_ARGUMENT", "Unknown submission_type %s." % submission_type,
                               details={"submission_type": submission_type})
        if change_reason is not None and change_reason not in REFERENCE_TABLES["change_reason"]:
            return self._error(422, "INVALID_ARGUMENT", "Unknown change_reason %s." % change_reason,
                               details={"change_reason": change_reason})
        if delay_certification not in REFERENCE_TABLES["delay_certification"]:
            return self._error(422, "INVALID_CERTIFICATION", "Unknown delay_certification %s." % delay_certification,
                               regulation="42 CFR 11.44(b), (c)",
                               details={"delay_certification": delay_certification})
        if not _is_date(submitted_date):
            return self._error(422, "INVALID_ARGUMENT", "submitted_date must be an ISO-8601 date.",
                               details={"field": "submitted_date"})
        for label, value in (("trigger_date", trigger_date),
                             ("certification_submitted_date", certification_submitted_date)):
            if value is not None and not _is_date(value):
                return self._error(422, "INVALID_ARGUMENT", "%s must be an ISO-8601 date." % label,
                                   details={"field": label, "value": value})
        fields = _string_list(fields_changed)
        if fields is None:
            return self._error(422, "INVALID_ARGUMENT",
                               "fields_changed must be a list of non-empty strings.",
                               details={"field": "fields_changed"})
        if delay_certification != "NONE" and not certification_submitted_date:
            return self._error(422, "INVALID_CERTIFICATION",
                               "A delay certification requires certification_submitted_date.",
                               regulation="42 CFR 11.44(b)(1)",
                               details={"delay_certification": delay_certification})
        if submission_type == "UPDATE" and not trigger_date:
            return self._error(422, "TRIGGER_DATE_REQUIRED", "An UPDATE submission requires trigger_date.",
                               regulation="42 CFR 11.64(a)(1)(B)", details={"study_id": study_id})
        if submission_type == "REGISTRATION":
            existing = [row for row in self._real_registry_of(study_id) if row.submission_type == "REGISTRATION"]
            if existing:
                return self._error(409, "REGISTRATION_ALREADY_EXISTS",
                                   "Study %s already has a registration submission." % study_id,
                                   details={"study_id": study_id,
                                            "registry_submission_id": existing[0].registry_submission_id})
            missing = []
            if not study.protocol_number:
                missing.append("protocol_number")
            if not study.brief_title:
                missing.append("brief_title")
            if not study.official_title:
                missing.append("official_title")
            if not study.brief_summary:
                missing.append("brief_summary")
            if not study.study_type:
                missing.append("study_type")
            if not study.conditions:
                missing.append("conditions")
            if not study.interventions:
                missing.append("interventions")
            if not study.lead_sponsor_name:
                missing.append("lead_sponsor_name")
            if not study.responsible_party:
                missing.append("responsible_party")
            if study.is_applicable_clinical_trial and not study.primary_completion_date:
                missing.append("primary_completion_date")
            if missing:
                return self._error(422, "MISSING_REQUIRED_ELEMENTS",
                                   "Registration is missing required 11.28(a)(2) elements.",
                                   regulation="42 CFR 11.28(a)(2)",
                                   details={"missing_fields": missing})
        deadline = None
        if submission_type == "REGISTRATION":
            deadline = study.registration_due_date or submitted_date
        elif submission_type == "UPDATE":
            deadline = _add_days(trigger_date, 30)
        else:
            if not study.results_due_date or not study.primary_completion_date:
                return self._error(422, "RESULTS_NOT_DUE",
                                   "No results deadline exists for this study.",
                                   regulation="42 CFR 11.44(a)", details={"study_id": study_id})
            if submitted_date < study.primary_completion_date:
                return self._error(422, "RESULTS_NOT_DUE",
                                   "Results cannot be submitted before the primary completion date.",
                                   regulation="42 CFR 11.44(a)",
                                   details={"study_id": study_id,
                                            "primary_completion_date": study.primary_completion_date,
                                            "submitted_date": submitted_date})
            deadline = study.results_due_date
        counter = self._next_sequence("registry_submission_counter")
        registry_submission_id = "RS-%s-%04d" % (self._year(), counter)
        row = RegistrySubmission(
            registry_submission_id=registry_submission_id,
            study_id=study_id,
            submission_type=submission_type,
            change_reason=change_reason or ("RESULTS_SUBMISSION" if submission_type == "RESULTS"
                                            else "SIGNIFICANT_STATUS_CHANGE" if submission_type == "REGISTRATION"
                                            else "CORRECTION"),
            trigger_date=trigger_date,
            fields_changed=fields,
            deadline_date=deadline,
            submitted_date=submitted_date,
            status="PENDING_REVIEW",
            released_date=None,
            posting_due_date=_add_days(submitted_date, 30),
            delay_certification=delay_certification,
            certification_submitted_date=certification_submitted_date,
            extension_request=None,
            on_time=submitted_date <= deadline,
        )
        self.config.registry_submissions[registry_submission_id] = row
        view = row.model_dump()
        view["deadline_status"] = {"due_date": deadline, "status": "MET" if row.on_time else "LATE"}
        return view

    @tool
    def release_registry_submission(self, registry_submission_id: Optional[str] = None,
                                    released_date: Optional[str] = None,
                                    nct_id: Optional[str] = None) -> dict:
        """Record ClinicalTrials.gov's release of a submitted registry record (11.35(a), 11.52).

        Args:
            registry_submission_id: Submission that was reviewed and posted.
            released_date: Registry posting date; defaults to today.
            nct_id: Registry identifier to bind when a REGISTRATION submission is released.

        Returns:
            Dictionary with the released submission, the study's registry identifier, the
            REGISTRY_UPDATE obligations it clears and any posting warnings, or a refusal envelope.
        """
        if not registry_submission_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "registry_submission_id is required.",
                               details={"field": "registry_submission_id"})
        row = self.config.registry_submissions.get(registry_submission_id)
        if row is None:
            return self._error(404, "REGISTRY_SUBMISSION_NOT_FOUND", "No registry submission with that id.",
                               details={"registry_submission_id": registry_submission_id})
        if row.extension_request is not None:
            return self._error(409, "NOT_A_TRANSMISSION",
                               "Submission %s is an extension-request placeholder, not a transmission."
                               % registry_submission_id,
                               regulation="42 CFR 11.44(e)",
                               details={"registry_submission_id": registry_submission_id})
        if row.status == "RELEASED":
            return self._error(409, "ALREADY_RELEASED",
                               "Submission %s was already released on %s."
                               % (registry_submission_id, row.released_date),
                               details={"registry_submission_id": registry_submission_id,
                                        "released_date": row.released_date})
        if released_date is None:
            released_date = self._today()
        if not _is_date(released_date):
            return self._error(422, "INVALID_ARGUMENT", "released_date must be an ISO-8601 date.",
                               details={"field": "released_date", "value": released_date})
        if released_date < row.submitted_date:
            return self._error(409, "RELEASE_BEFORE_SUBMISSION",
                               "The release date precedes the submission date.",
                               details={"registry_submission_id": registry_submission_id,
                                        "submitted_date": row.submitted_date,
                                        "released_date": released_date})
        study = self.config.studies[row.study_id]
        bound_nct_id: Optional[str] = None
        if row.submission_type == "REGISTRATION":
            if nct_id is not None:
                if not isinstance(nct_id, str) or _NCT_ID_PATTERN.match(nct_id) is None:
                    return self._error(422, "INVALID_ARGUMENT", "nct_id must look like NCT########.",
                                       details={"field": "nct_id", "value": nct_id})
                for other_id in sorted(self.config.studies):
                    other = self.config.studies[other_id]
                    if other.nct_id == nct_id and other.study_id != row.study_id:
                        return self._error(409, "NCT_ID_CONFLICT",
                                           "Registry id %s already belongs to study %s."
                                           % (nct_id, other.study_id),
                                           details={"nct_id": nct_id, "study_id": other.study_id})
            bound_nct_id = nct_id or study.nct_id or self._next_nct_id()
        elif nct_id is not None:
            return self._error(422, "INVALID_ARGUMENT",
                               "nct_id may only be supplied when releasing a REGISTRATION submission.",
                               details={"field": "nct_id", "submission_type": row.submission_type})
        before_open = [item["entity_ref"] for item in self._deadline_rows(study)
                       if item["category"] == "REGISTRY_UPDATE"]
        row.status = "RELEASED"
        row.released_date = released_date
        if row.submission_type == "REGISTRATION":
            study.nct_id = bound_nct_id
            study.registration_released_date = released_date
        after_open = [item["entity_ref"] for item in self._deadline_rows(study)
                      if item["category"] == "REGISTRY_UPDATE"]
        cleared = [ref for ref in before_open if ref not in after_open]
        warnings: List[dict] = []
        if row.posting_due_date and released_date > row.posting_due_date:
            late = _days_between(row.posting_due_date, released_date)
            warnings.append({
                "code": "POSTING_LATE",
                "message": "The record was posted %d day(s) after the posting window (%s)."
                           % (late, row.posting_due_date),
                "regulation": "42 CFR 11.35(a)" if row.submission_type != "RESULTS" else "42 CFR 11.52",
            })
        return {
            "registry_submission_id": row.registry_submission_id,
            "study_id": row.study_id,
            "submission_type": row.submission_type,
            "status": row.status,
            "submitted_date": row.submitted_date,
            "released_date": row.released_date,
            "posting_due_date": row.posting_due_date,
            "on_time": row.on_time,
            "nct_id": study.nct_id,
            "deadlines_cleared": [{
                "category": "REGISTRY_UPDATE",
                "entity_ref": ref,
                "regulation": "42 CFR 11.64(a)(1)(B)",
            } for ref in cleared],
            "warnings": warnings,
        }

    @tool
    def get_registry_record(self, study_id: Optional[str] = None) -> dict:
        """Return the released ClinicalTrials.gov projection and any field-sync warnings.

        Args:
            study_id: Study whose registry record to inspect.

        Returns:
            The released record in ClinicalTrials.gov v2 shape plus field_sync_warnings, or a
            STUDY_NOT_FOUND / RECORD_NOT_RELEASED refusal envelope.
        """
        if not study_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "study_id is required.", details={"field": "study_id"})
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error(404, "STUDY_NOT_FOUND", "No study with that id.", details={"study_id": study_id})
        released = self._released_of(study_id)
        if not released:
            return self._error(409, "RECORD_NOT_RELEASED",
                               "No released registry record exists for this study yet.",
                               details={"study_id": study_id})
        latest = released[0]
        for row in released:
            key = (row.released_date or row.submitted_date, row.registry_submission_id)
            latest_key = (latest.released_date or latest.submitted_date, latest.registry_submission_id)
            if key > latest_key:
                latest = row
        has_results = any(row.submission_type == "RESULTS" for row in released)
        warnings: List[dict] = []
        for amendment in self._amendments_of(study_id):
            if amendment.status in ("IMPLEMENTED", "IMPLEMENTED_UNDER_EMERGENCY_EXCEPTION") \
                    and amendment.implementation_date and amendment.implementation_date > latest.submitted_date:
                warnings.append({
                    "field": "protocolSection.armsInterventionsModule.interventions",
                    "message": "Amendment %s implemented %s has not been submitted to the registry."
                               % (amendment.amendment_id, amendment.implementation_date),
                    "regulation": "42 CFR 11.64(a)(1)(B)",
                })
        return {
            "study_id": study_id,
            "protocolSection": {
                "identificationModule": {
                    "nctId": study.nct_id,
                    "briefTitle": study.brief_title,
                    "officialTitle": study.official_title,
                },
                "statusModule": {
                    "overallStatus": study.overall_recruitment_status,
                    "lastUpdatePostDateStruct": ({"date": latest.released_date, "type": "ACTUAL"}
                                                 if latest.released_date else None),
                },
                "designModule": {
                    "studyType": study.study_type,
                    "phases": [] if study.phase in ("", "NA") else [study.phase],
                    "primaryPurpose": study.primary_purpose,
                    "enrollmentInfo": {"count": study.enrollment_actual, "type": "ACTUAL"},
                },
                "armsInterventionsModule": {
                    "interventions": [
                        {"type": item.type, "name": item.name, "otherNames": list(item.other_names)}
                        for item in study.interventions
                    ],
                },
                "sponsorCollaboratorsModule": {"leadSponsor": {"name": study.lead_sponsor_name}},
            },
            "derivedSection": {"miscInfoModule": {"versionHolder": latest.released_date or latest.submitted_date}},
            "resultsSection": None if not has_results else {"resultsSubmitted": True},
            "hasResults": has_results,
            "recordVerificationDate": study.last_verification_date,
            "lastReleases": [{
                "registry_submission_id": row.registry_submission_id,
                "submission_type": row.submission_type,
                "released_date": row.released_date,
            } for row in released],
            "field_sync_warnings": warnings,
        }

    @tool
    def verify_registry_record(self, study_id: Optional[str] = None, verification_date: Optional[str] = None,
                               changed_fields: Optional[List[str]] = None,
                               reason: Optional[str] = None) -> dict:
        """Perform the annual registry record verification and reset the 12-month clock.

        Args:
            study_id: Study being verified.
            verification_date: Date the responsible party reviewed the record.
            changed_fields: Dotted paths changed during verification.
            reason: Justification when verifying more than 12 months after the previous verification.

        Returns:
            Dictionary with the new verification dates and deadlines_created, or a refusal envelope.
        """
        if not study_id or not verification_date:
            return self._error(422, "MISSING_REQUIRED_FIELD",
                               "study_id and verification_date are required.",
                               details={"study_id": study_id, "verification_date": verification_date})
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error(404, "STUDY_NOT_FOUND", "No study with that id.", details={"study_id": study_id})
        if not _is_date(verification_date):
            return self._error(422, "INVALID_ARGUMENT", "verification_date must be an ISO-8601 date.",
                               details={"field": "verification_date"})
        previous = study.last_verification_date
        if previous and verification_date < previous:
            return self._error(409, "VERIFICATION_BEFORE_LAST",
                               "The verification date precedes the previous verification.",
                               details={"study_id": study_id, "last_verification_date": previous,
                                        "verification_date": verification_date})
        warnings: List[dict] = []
        if previous and verification_date > _add_months(previous, 12):
            if not reason:
                return self._error(409, "VERIFICATION_WINDOW_EXCEEDED",
                                   "Verification is more than 12 months after the previous one; supply a reason.",
                                   regulation="42 CFR 11.64(e)",
                                   details={"study_id": study_id, "last_verification_date": previous,
                                            "verification_date": verification_date})
            warnings.append({
                "code": "VERIFICATION_WINDOW_EXCEEDED",
                "message": "Verification occurred more than 12 months after the previous one.",
                "regulation": "42 CFR 11.64(e)",
            })
        fields = _string_list(changed_fields)
        if fields is None:
            return self._error(422, "INVALID_ARGUMENT",
                               "changed_fields must be a list of non-empty strings.",
                               details={"field": "changed_fields"})
        study.last_verification_date = verification_date
        study.next_verification_due_date = _add_months(verification_date, 12)
        deadlines_created: List[dict] = []
        if fields:
            due = _add_days(verification_date, self._windows().record_update_window_days)
            deadlines_created.append({
                "category": "REGISTRY_UPDATE",
                "obligation": "Submit record update after verification",
                "due_date": due,
                "regulation": "42 CFR 11.64(a)(1)(B)",
            })
        return {
            "study_id": study_id,
            "last_verification_date": study.last_verification_date,
            "next_verification_due_date": study.next_verification_due_date,
            "changed_fields": fields,
            "deadlines_created": deadlines_created,
            "warnings": warnings,
        }

    @tool
    def request_results_deadline_extension(self, study_id: Optional[str] = None, reason: Optional[str] = None,
                                           estimate_submission_date: Optional[str] = None,
                                           requested_date: Optional[str] = None,
                                           decision: Optional[str] = None) -> dict:
        """Record or resolve a 42 CFR 11.44(e) good-cause extension of the results deadline.

        Args:
            study_id: Study whose results deadline is extended.
            reason: Good-cause reason for the extension.
            estimate_submission_date: Anticipated results submission date.
            requested_date: Date the extension is requested; must precede results_due_date.
            decision: GRANTED | DENIED, applied to a pending request.

        Returns:
            Dictionary with the extension_request, or a refusal envelope.
        """
        if not study_id:
            return self._error(422, "MISSING_REQUIRED_FIELD", "study_id is required.", details={"field": "study_id"})
        study = self.config.studies.get(study_id)
        if study is None:
            return self._error(404, "STUDY_NOT_FOUND", "No study with that id.", details={"study_id": study_id})
        placeholder: Optional[RegistrySubmission] = None
        for row in self._registry_of(study_id):
            if row.submission_type == "RESULTS" and row.extension_request is not None:
                placeholder = row
        if decision is None:
            obligation = self._results_obligation(study)
            if not obligation["open"] or not obligation["due"]:
                return self._error(404, "RESULTS_OBLIGATION_NOT_FOUND",
                                   "No open RESULTS obligation exists for this study.",
                                   regulation="42 CFR 11.44(e)",
                                   details={"study_id": study_id})
            if not requested_date:
                return self._error(422, "MISSING_REQUIRED_FIELD", "requested_date is required.",
                                   details={"field": "requested_date"})
            if not _is_date(requested_date) or (estimate_submission_date is not None
                                                and not _is_date(estimate_submission_date)):
                return self._error(422, "INVALID_ARGUMENT",
                                   "requested_date and estimate_submission_date must be ISO-8601 dates.",
                                   details={"requested_date": requested_date,
                                            "estimate_submission_date": estimate_submission_date})
            if requested_date >= obligation["due"]:
                return self._error(409, "EXTENSION_REQUEST_LATE",
                                   "The extension request must precede the results deadline.",
                                   regulation="42 CFR 11.44(e)(1)(i)",
                                   details={"requested_date": requested_date,
                                            "results_due_date": obligation["due"]})
            if placeholder is not None and placeholder.extension_request is not None \
                    and placeholder.extension_request.decision == "PENDING":
                return self._error(409, "EXTENSION_ALREADY_PENDING",
                                   "An extension request is already pending for this study.",
                                   regulation="42 CFR 11.44(e)",
                                   details={"study_id": study_id,
                                            "registry_submission_id": placeholder.registry_submission_id})
            request = ExtensionRequest(requested_date=requested_date, reason=reason or "",
                                       estimate_submission_date=estimate_submission_date,
                                       decision="PENDING", new_deadline_date=None)
            if placeholder is None:
                counter = self._next_sequence("registry_submission_counter")
                registry_submission_id = "RS-%s-%04d" % (self._year(), counter)
                placeholder = RegistrySubmission(
                    registry_submission_id=registry_submission_id,
                    study_id=study_id,
                    submission_type="RESULTS",
                    change_reason="RESULTS_SUBMISSION",
                    trigger_date=None,
                    fields_changed=[],
                    deadline_date=obligation["due"],
                    submitted_date=requested_date,
                    status="PENDING_REVIEW",
                    released_date=None,
                    posting_due_date=_add_days(requested_date, 30),
                    delay_certification="NONE",
                    certification_submitted_date=None,
                    extension_request=request,
                    on_time=True,
                )
                self.config.registry_submissions[registry_submission_id] = placeholder
            else:
                placeholder.extension_request = request
            return {"study_id": study_id, "extension_request": request.model_dump()}
        if decision not in ("GRANTED", "DENIED"):
            return self._error(422, "INVALID_ARGUMENT", "decision must be GRANTED or DENIED.",
                               details={"decision": decision})
        if placeholder is None or placeholder.extension_request is None:
            return self._error(404, "EXTENSION_REQUEST_NOT_FOUND",
                               "No extension request has been recorded for this study.",
                               regulation="42 CFR 11.44(e)",
                               details={"study_id": study_id})
        request = placeholder.extension_request
        if request.decision != "PENDING":
            return self._error(409, "EXTENSION_ALREADY_PENDING",
                               "The extension request has already been decided (%s)." % request.decision,
                               details={"study_id": study_id, "decision": request.decision})
        if decision == "GRANTED":
            new_deadline = request.estimate_submission_date or _add_days(study.results_due_date, 180)
        else:
            new_deadline = max(study.results_due_date, _add_days(self._today(), 30))
        request.decision = decision
        request.new_deadline_date = new_deadline
        placeholder.deadline_date = new_deadline
        return {"study_id": study_id, "extension_request": request.model_dump()}

    @tool
    def check_compliance(self, study_id: Optional[str] = None) -> dict:
        """Audit studies against the statutory clocks and report violations and warnings.

        Args:
            study_id: Restrict the audit to one study; omit for the whole site.

        Returns:
            Dictionary with as_of, scope, violations and warnings, or a STUDY_NOT_FOUND envelope.
        """
        if study_id is not None:
            if study_id not in self.config.studies:
                return self._error(404, "STUDY_NOT_FOUND", "Cannot check compliance: no such study.",
                                   details={"study_id": study_id})
            studies = [self.config.studies[study_id]]
        else:
            studies = [self.config.studies[key] for key in sorted(self.config.studies)]
        today = self._today()
        windows = self._windows()
        violations: List[dict] = []
        warnings: List[dict] = []

        for study in studies:
            expiration = study.irb_approval_expiration_date

            for subject in self._subjects_of(study.study_id):
                if expiration and subject.enrollment_date and subject.enrollment_date > expiration:
                    violations.append({
                        "code": "IRB_APPROVAL_LAPSED_ENROLLMENT",
                        "message": "Subject %s enrolled on %s after the IRB approval expired %s."
                                   % (subject.subject_id, subject.enrollment_date, expiration),
                        "regulation": "21 CFR 56.109(f)",
                        "entity_ref": subject.subject_id,
                    })
                version = self.config.consent_versions.get(subject.consented_version_id)
                if version is None:
                    violations.append({
                        "code": "UNAPPROVED_CONSENT_USED",
                        "message": "Subject %s consented on unknown version %s."
                                   % (subject.subject_id, subject.consented_version_id),
                        "regulation": "21 CFR 50.25; 56.109(b)",
                        "entity_ref": subject.subject_id,
                    })
                elif (version.state in ("DRAFT", "SUBMITTED", "WITHDRAWN")
                      or not version.effective_date
                      or version.effective_date > subject.consented_date
                      or (version.irb_approval_date and version.irb_approval_date > subject.consented_date)):
                    violations.append({
                        "code": "UNAPPROVED_CONSENT_USED",
                        "message": "Subject %s consented on %s which was not approved and effective on %s."
                                   % (subject.subject_id, version.consent_version_id, subject.consented_date),
                        "regulation": "21 CFR 50.25; 56.109(b)",
                        "entity_ref": subject.subject_id,
                    })
                required, due = self._reconsent_state(subject)
                if required and due and due < today:
                    warnings.append({
                        "code": "RECONSENT_OVERDUE",
                        "message": "Subject %s is past the re-consent window (%s)." % (subject.subject_id, due),
                        "regulation": "21 CFR 56.108(a)(4)",
                        "entity_ref": subject.subject_id,
                    })

            for amendment in self._amendments_of(study.study_id):
                if amendment.status == "IMPLEMENTED":
                    if (not amendment.irb_approval_date
                            or (amendment.implementation_date and amendment.implementation_date < amendment.irb_approval_date)):
                        violations.append({
                            "code": "AMENDMENT_IMPLEMENTED_WITHOUT_IRB",
                            "message": "Amendment %s was implemented without IRB approval."
                                       % amendment.amendment_id,
                            "regulation": "21 CFR 312.30(b)(2)(i)(b)",
                            "entity_ref": amendment.amendment_id,
                        })
                if amendment.emergency_exception and amendment.implementation_date:
                    deadline = _add_working_days(amendment.implementation_date,
                                                 windows.irb_report_window_working_days)
                    if not amendment.irb_notification_date or amendment.irb_notification_date > deadline:
                        violations.append({
                            "code": "EMERGENCY_IRB_NOTIFICATION_OVERDUE",
                            "message": "Emergency use implemented on %s was not reported to the IRB within "
                                       "5 working days." % amendment.implementation_date,
                            "regulation": "21 CFR 56.104(c)",
                            "entity_ref": amendment.amendment_id,
                        })

            for event in self._events_of(study.study_id):
                if event.sponsor_notification_required and not event.sponsor_notification_date:
                    violations.append({
                        "code": "SAE_NOT_REPORTED_TO_SPONSOR",
                        "message": "Serious adverse event %s has not been reported to the sponsor."
                                   % event.safety_event_id,
                        "regulation": "21 CFR 312.64(b)",
                        "entity_ref": event.safety_event_id,
                    })
                if (event.sponsor_ind_report_received_date and not event.irb_submission_id
                        and event.sponsor_ind_classification != "NOT_REPORTABLE"):
                    violations.append({
                        "code": "SAFETY_REPORT_NOT_FORWARDED_TO_IRB",
                        "message": "Sponsor IND safety report received %s has not been reported to the IRB."
                                   % event.sponsor_ind_report_received_date,
                        "regulation": "21 CFR 56.108(b)",
                        "entity_ref": event.safety_event_id,
                    })

            for row in self._deadline_rows(study):
                if row["days_remaining"] >= 0:
                    continue
                code = {
                    "REGISTRATION": ("REGISTRATION_OVERDUE", "42 CFR 11.24(a)"),
                    "RESULTS": ("RESULTS_OVERDUE", "42 CFR 11.44(a)"),
                    "RECORD_VERIFICATION": ("VERIFICATION_OVERDUE", "42 CFR 11.64(a)(1)(A), (e)"),
                    "REGISTRY_UPDATE": ("RECORD_UPDATE_OVERDUE", "42 CFR 11.64(a)(1)(B)"),
                }.get(row["category"])
                if code is None:
                    continue
                violations.append({
                    "code": code[0],
                    "message": "%s was due %s." % (row["obligation"], row["due_date"]),
                    "regulation": code[1],
                    "entity_ref": row["entity_ref"],
                })

        violations.sort(key=lambda item: (item["code"], item["entity_ref"]))
        warnings.sort(key=lambda item: (item["code"], item.get("entity_ref", "")))
        return {
            "as_of": today,
            "scope": {"study_id": study_id},
            "violations": violations,
            "warnings": warnings,
        }


TOOL_CLASS = ClinicalTrialSiteRegulatoryDesk
