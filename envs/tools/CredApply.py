"""CredApply — Cal State Apply-style credential application portal and CalAPA registration environment.

The environment combines a Cal State Apply-style CAS applicant portal (program selection,
section completion, materials upload, recommendations, fee payment, submission), a CalAPA
educator-leadership assessment registration portal, and a small WebAdMIT API console.  A
simulated day-tick clock advances deadlines; all state lives in the Pydantic main model.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

VALID_APPLICANT_TYPES = [
    "Freshman",
    "Transfer",
    "Returning",
    "Graduate",
    "International",
    "Teaching Credential",
]

VALID_SECTIONS = [
    "personal_information",
    "academic_history",
    "supporting_information",
    "program_materials",
]

DOC_TYPE_NORMALIZATION = {
    "Resume/CV": "Resume",
    "Resume": "Resume",
    "Personal Statement": "Personal Statement",
    "Unofficial Transcript": "Unofficial Transcript",
    "Transcript": "Unofficial Transcript",
    "Test Score Report": "Test Score Report",
    "Other": "Other",
}

REFERENCE_TERMS = [
    {
        "term_id": "trm_2027F",
        "name": "Fall 2027",
        "application_opens_at": "2026-10-01",
        "application_closes_at": "2027-06-30",
        "filing_deadline": "2026-11-30",
    }
]

REFERENCE_PROGRAMS = [
    {
        "program_id": "prg_001",
        "campus": "San José State University",
        "name": "Multiple Subject Teaching Credential",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Face-to-face",
        "deadline": "2026-11-30T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Personal Statement", "Unofficial Transcript"],
        "recommendations_required": 3,
        "recommendation_rule": "at_least_one_academic",
        "eop_program": False,
    },
    {
        "program_id": "prg_002",
        "campus": "San José State University",
        "name": "Single Subject: Mathematics",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Face-to-face",
        "deadline": "2026-11-30T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Personal Statement", "Unofficial Transcript"],
        "recommendations_required": 3,
        "recommendation_rule": "at_least_one_academic",
        "eop_program": False,
    },
    {
        "program_id": "prg_003",
        "campus": "San Francisco State University",
        "name": "Education Specialist: Mild/Moderate",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Hybrid",
        "deadline": "2026-12-15T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Personal Statement", "Unofficial Transcript"],
        "recommendations_required": 3,
        "recommendation_rule": "at_least_one_academic",
        "eop_program": False,
    },
    {
        "program_id": "prg_004",
        "campus": "Cal State LA",
        "name": "Multiple Subject Teaching Credential",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Face-to-face",
        "deadline": "2026-11-30T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Personal Statement"],
        "recommendations_required": 3,
        "recommendation_rule": "at_least_one_academic",
        "eop_program": False,
    },
    {
        "program_id": "prg_005",
        "campus": "Cal State Fullerton",
        "name": "Single Subject: English",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Online",
        "deadline": "2027-01-15T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Personal Statement", "Unofficial Transcript"],
        "recommendations_required": 3,
        "recommendation_rule": "at_least_one_work_experience",
        "eop_program": False,
    },
    {
        "program_id": "prg_006",
        "campus": "Cal State Long Beach",
        "name": "Education Specialist: Extensive Support Needs",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Face-to-face",
        "deadline": "2026-12-15T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Personal Statement"],
        "recommendations_required": 3,
        "recommendation_rule": "field_liaison_required",
        "eop_program": False,
    },
    {
        "program_id": "prg_007",
        "campus": "Sacramento State",
        "name": "Multiple Subject Teaching Credential (EOP)",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Face-to-face",
        "deadline": "2027-01-15T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Personal Statement", "Unofficial Transcript"],
        "recommendations_required": 2,
        "recommendation_rule": "eop_two_with_one_academic",
        "eop_program": True,
    },
    {
        "program_id": "prg_008",
        "campus": "Cal Poly Pomona",
        "name": "Single Subject: Science",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Hybrid",
        "deadline": "2026-12-15T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Unofficial Transcript"],
        "recommendations_required": 3,
        "recommendation_rule": "at_least_one_academic",
        "eop_program": False,
    },
    {
        "program_id": "prg_009",
        "campus": "CSU San Marcos",
        "name": "Education Specialist Credential",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Online",
        "deadline": "2027-01-15T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Personal Statement"],
        "recommendations_required": 3,
        "recommendation_rule": "at_least_one_academic",
        "eop_program": False,
    },
    {
        "program_id": "prg_010",
        "campus": "CSU East Bay",
        "name": "Multiple Subject Teaching Credential",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Face-to-face",
        "deadline": "2026-11-30T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Personal Statement", "Unofficial Transcript"],
        "recommendations_required": 3,
        "recommendation_rule": "at_least_one_academic",
        "eop_program": False,
    },
    {
        "program_id": "prg_011",
        "campus": "Cal State Northridge",
        "name": "Preliminary Administrative Services Credential",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Hybrid",
        "deadline": "2027-02-01T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Personal Statement"],
        "recommendations_required": 3,
        "recommendation_rule": "at_least_one_work_experience",
        "eop_program": False,
    },
    {
        "program_id": "prg_012",
        "campus": "San Diego State",
        "name": "Multiple Subject Teaching Credential",
        "applicant_type": "Teaching Credential",
        "term_id": "trm_2027F",
        "delivery_type": "Face-to-face",
        "deadline": "2026-12-15T23:59:00-08:00",
        "application_fee": 70.0,
        "accepts_fee_waiver": True,
        "required_documents": ["Resume", "Personal Statement", "Unofficial Transcript"],
        "recommendations_required": 3,
        "recommendation_rule": "at_least_one_academic",
        "eop_program": False,
    },
]

REFERENCE_COUPONS = [
    {
        "code": "SJSU-FALL27-100",
        "value": 70.0,
        "expiration_date": "2026-11-30",
        "used": False,
        "used_at": None,
        "campus": "San José State University",
    },
    {
        "code": "CSLA-F27-70",
        "value": 70.0,
        "expiration_date": "2026-11-30",
        "used": False,
        "used_at": None,
        "campus": "Cal State LA",
    },
    {
        "code": "CSUF-ONLINE-70",
        "value": 70.0,
        "expiration_date": "2027-01-15",
        "used": False,
        "used_at": None,
        "campus": "Cal State Fullerton",
    },
    {
        "code": "SDSU-WAIVER-70",
        "value": 70.0,
        "expiration_date": "2026-12-15",
        "used": False,
        "used_at": None,
        "campus": "San Diego State",
    },
]

REFERENCE_CYCLES = [
    {
        "cycle_number": 1,
        "name": "Leadership Cycle 1: Analyzing Data to Inform School Improvement and Promote Equity",
        "registration_fee": 125.0,
        "rubric_count": 8,
        "passing_score": 15,
        "score_verification_fee": 80.0,
        "materials_version": "Version 09",
    },
    {
        "cycle_number": 2,
        "name": "Leadership Cycle 2: Facilitating Communities of Practice",
        "registration_fee": 150.0,
        "rubric_count": 7,
        "passing_score": 14,
        "score_verification_fee": 100.0,
        "materials_version": "Version 09",
    },
    {
        "cycle_number": 3,
        "name": "Leadership Cycle 3: Supporting Teacher Growth",
        "registration_fee": 150.0,
        "rubric_count": 7,
        "passing_score": 14,
        "score_verification_fee": 100.0,
        "materials_version": "Version 09",
    },
]

REFERENCE_WINDOWS = [
    {"reporting_date": "2026-09-17", "submit_by": "2026-08-27T23:59:00-07:00", "program_year": "2026-27"},
    {"reporting_date": "2026-10-01", "submit_by": "2026-09-10T23:59:00-07:00", "program_year": "2026-27"},
    {"reporting_date": "2026-10-29", "submit_by": "2026-10-08T23:59:00-07:00", "program_year": "2026-27"},
    {"reporting_date": "2026-12-10", "submit_by": "2026-11-19T23:59:00-08:00", "program_year": "2026-27"},
    {"reporting_date": "2026-12-23", "submit_by": "2026-12-03T23:59:00-08:00", "program_year": "2026-27"},
    {"reporting_date": "2027-02-04", "submit_by": "2027-01-14T23:59:00-08:00", "program_year": "2026-27"},
    {"reporting_date": "2027-03-11", "submit_by": "2027-02-18T23:59:00-08:00", "program_year": "2026-27"},
    {"reporting_date": "2027-04-01", "submit_by": "2027-03-11T23:59:00-08:00", "program_year": "2026-27"},
    {"reporting_date": "2027-04-29", "submit_by": "2027-04-08T23:59:00-07:00", "program_year": "2026-27"},
    {"reporting_date": "2027-06-03", "submit_by": "2027-05-13T23:59:00-07:00", "program_year": "2026-27"},
    {"reporting_date": "2027-07-01", "submit_by": "2027-06-10T23:59:00-07:00", "program_year": "2026-27"},
    {"reporting_date": "2027-07-22", "submit_by": "2027-07-01T23:59:00-07:00", "program_year": "2026-27"},
]


def _default_sections() -> Dict[str, bool]:
    """Return a fresh all-false section state dict."""
    return {
        "personal_information": False,
        "academic_history": False,
        "supporting_information": False,
        "program_materials": False,
    }


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------


class Applicant(BaseModel):
    """The single applicant identity / extended profile used in both portals."""

    applicant_id: str = Field(..., description="Auto-generated 9-digit CAS ID string, e.g. 123456789.")
    first_name: str = Field(..., min_length=1, max_length=50, description="First name, 1 to 50 characters.")
    last_name: str = Field(..., min_length=1, max_length=50, description="Last name, 1 to 50 characters.")
    email: str = Field(..., description="Unique login email for the CAS portal.")
    applicant_type: str = Field(..., description="One of the valid applicant types; determines visible programs.")
    citizenship_status: str = Field(..., description="Citizenship status; affects fee-waiver eligibility.")
    residency_years: int = Field(..., ge=0, description="Years as a California resident.")
    permanent_home_state: str = Field(..., description="Permanent home state; must not be 'none' for fee waivers.")
    dependent_status: str = Field(..., description="Dependent or Independent.")
    family_size: int = Field(..., ge=1, description="Family size, at least 1.")
    adjusted_gross_income: float = Field(..., ge=0, description="Adjusted gross income, >= 0.")
    untaxed_income: float = Field(..., ge=0, description="Untaxed income, >= 0.")
    eop_interest: bool = Field(default=False, description="Whether the applicant is interested in EOP programs.")
    ferpa_consent_preference: Optional[str] = Field(
        default=None, description="FERPA waiver preference retained for convenience; null until a request is created."
    )


class Term(BaseModel):
    """An application term; fee waivers are per-term and non-transferable."""

    term_id: str = Field(..., description="Internal term ID with trm_ prefix.")
    name: str = Field(..., description="Human-readable term name, e.g. Fall 2027.")
    application_opens_at: str = Field(..., description="ISO date the portal opens.")
    application_closes_at: str = Field(..., description="ISO date the portal closes.")
    filing_deadline: str = Field(..., description="Priority application deadline for the term.")


class Program(BaseModel):
    """A CSU campus + credential program (a CAS 'designation')."""

    program_id: str = Field(..., description="Internal program ID with prg_ prefix.")
    campus: str = Field(..., description="CSU campus name.")
    name: str = Field(..., description="Credential program name.")
    applicant_type: str = Field(..., description="Applicant type that can view and apply to this program.")
    term_id: str = Field(..., description="Foreign key to the Term this program belongs to.")
    delivery_type: str = Field(..., description="One of Face-to-face, Online, Hybrid.")
    deadline: str = Field(..., description="ISO datetime program-specific filing deadline.")
    application_fee: float = Field(default=70.0, ge=0, description="Fee to apply to this program.")
    accepts_fee_waiver: bool = Field(default=True, description="Whether the program can accept fee waivers.")
    required_documents: List[str] = Field(default_factory=list, description="Document types required for this program.")
    recommendations_required: int = Field(..., ge=0, description="Number of recommendation forms required.")
    recommendation_rule: str = Field(..., description="Category rule for accepted recommendations.")
    eop_program: bool = Field(default=False, description="Whether the program participates in EOP.")
    application_status: str = Field(
        default="In Progress", description="Per-applicant computed status: In Progress, Received, or Completed."
    )


class Application(BaseModel):
    """One CAS application record for one selected program."""

    application_id: str = Field(..., description="Internal application ID with app_ prefix.")
    applicant_id: str = Field(..., description="Foreign key to the Applicant.")
    program_id: str = Field(..., description="Foreign key to the selected Program.")
    status: str = Field(default="In Progress", description="Lifecycle status: In Progress -> Received -> Completed.")
    section_states: Dict[str, bool] = Field(
        default_factory=_default_sections, description="Four booleans for the four application sections."
    )
    submitted_at: Optional[str] = Field(default=None, description="ISO datetime when the application was submitted.")
    completed_at: Optional[str] = Field(default=None, description="ISO datetime when payment was processed.")
    eop_applied: bool = Field(default=False, description="True when EOP interest and an EOP program are matched.")
    deadline_reminder_sent: bool = Field(default=False, description="Internal flag for deadline reminder notifications.")
    deadline_passed_notified: bool = Field(default=False, description="Internal flag for deadline-passed notifications.")


class Document(BaseModel):
    """An applicant-uploaded program material."""

    document_id: str = Field(..., description="Internal document ID with doc_ prefix.")
    application_id: str = Field(..., description="Foreign key to the Application.")
    document_type: str = Field(..., description="Resume/CV, Personal Statement, Unofficial Transcript, Test Score Report, or Other.")
    filename: str = Field(..., description="Uploaded filename; must end in .pdf.")
    status: str = Field(default="Uploaded", description="Uploaded or Received.")
    uploaded_at: str = Field(..., description="ISO datetime of upload.")
    received_at: Optional[str] = Field(default=None, description="ISO datetime when processed as received; null until then.")


class AcademicRecord(BaseModel):
    """Transcript / foreign-evaluation receipt status per college."""

    academic_record_id: str = Field(..., description="Internal academic record ID with are_ prefix.")
    applicant_id: str = Field(..., description="Foreign key to the Applicant.")
    institution: str = Field(..., description="College or university name.")
    status: str = Field(default="Ordered", description="Ordered or Received.")
    ordered_at: str = Field(..., description="ISO datetime when ordered.")
    received_at: Optional[str] = Field(default=None, description="ISO datetime when received; null until then.")


class RecommendationRequest(BaseModel):
    """An evaluation request sent to an evaluator."""

    request_id: str = Field(..., description="Internal request ID with req_ prefix.")
    application_id: str = Field(..., description="Foreign key to the Application.")
    evaluator_full_name: str = Field(..., description="Full name of the evaluator.")
    evaluator_email: str = Field(..., description="Email of the evaluator; request is sent immediately.")
    evaluator_category: str = Field(..., description="Academic, Work Experience, or Field Liaison.")
    relationship: str = Field(..., description="Relationship to the applicant; Family Member is ineligible.")
    due_date: str = Field(..., description="Applicant-assigned ISO due date.")
    personal_message: str = Field(..., description="Required message included in the email body.")
    ferpa_waiver: bool = Field(..., description="Required, binding, immutable waiver decision.")
    permission_contact: bool = Field(..., description="Permission to contact the recommender/reference.")
    permission_programs_contact: bool = Field(..., description="Permission for schools to contact the recommender/reference.")
    status: str = Field(default="Requested", description="Requested, Accepted, Completed, Declined, or Expired.")
    complete_date: Optional[str] = Field(default=None, description="ISO datetime when the recommendation was submitted.")
    submitted_filename: Optional[str] = Field(default=None, description="PDF letter uploaded by the evaluator.")
    response_delay_days: int = Field(default=3, ge=0, description="Simulated days until the evaluator accepts/declines.")
    completion_delay_days: int = Field(default=4, ge=0, description="Simulated days from acceptance to completion.")
    will_accept: bool = Field(default=True, description="Deterministic flag for whether the evaluator accepts.")
    reminder_count: int = Field(default=0, ge=0, description="Number of reminders sent to the evaluator.")


class Payment(BaseModel):
    """An application fee payment."""

    payment_id: str = Field(..., description="Internal payment ID with pay_ prefix.")
    application_id: str = Field(..., description="Foreign key to the Application being paid for.")
    amount: float = Field(..., ge=0, description="Amount actually charged after coupon and fee waiver.")
    method: str = Field(..., description="Credit Card, PayPal, or Pre-paid Card.")
    card_brand: Optional[str] = Field(default=None, description="Visa, Mastercard, American Express, or Discover.")
    coupon_code_id: Optional[str] = Field(default=None, description="Foreign key to the CouponCode applied, if any.")
    fee_waiver_used: bool = Field(default=False, description="True when a fee waiver was applied.")
    status: str = Field(default="Paid", description="Paid or Refunded; refunds are never issued.")
    paid_at: str = Field(..., description="ISO datetime the payment was processed.")


class CouponCode(BaseModel):
    """A campus-issued single-use coupon code."""

    code: str = Field(..., description="Unique coupon code string.")
    value: float = Field(..., ge=0, description="Dollar amount the coupon covers.")
    expiration_date: str = Field(..., description="ISO date after which the coupon cannot be used.")
    used: bool = Field(default=False, description="Single-use flag; true once redeemed.")
    used_at: Optional[str] = Field(default=None, description="ISO datetime when redeemed; null until used.")
    campus: str = Field(..., description="Campus the coupon applies to.")


class FeeWaiver(BaseModel):
    """Auto-calculated application fee waiver for one term."""

    waiver_id: str = Field(..., description="Internal fee waiver ID with fwa_ prefix.")
    applicant_id: str = Field(..., description="Foreign key to the Applicant.")
    term_id: str = Field(..., description="Foreign key to the Term.")
    eligible: bool = Field(default=False, description="Computed from profile when all four sections are green.")
    waivers_remaining: int = Field(default=0, ge=0, description="Eligible applicants receive four per term.")
    denial_reason: Optional[str] = Field(default=None, description="Silent-denial cause, if not eligible.")
    waivers_used: int = Field(default=0, ge=0, description="Internal counter of waivers consumed this term.")


class CalAPACycle(BaseModel):
    """One of the three CalAPA leadership cycles."""

    cycle_number: int = Field(..., ge=1, le=3, description="1, 2, or 3.")
    name: str = Field(..., description="Official cycle name.")
    registration_fee: float = Field(..., ge=0, description="Cycle 1 is 125.00; Cycles 2 and 3 are 150.00.")
    rubric_count: int = Field(..., ge=0, description="Number of rubrics: 8 for Cycle 1, 7 for Cycles 2 and 3.")
    passing_score: int = Field(..., ge=0, description="Passing standard: 15 for Cycle 1, 14 for Cycles 2 and 3.")
    score_verification_fee: float = Field(..., ge=0, description="Score verification fee.")
    materials_version: str = Field(..., description="Materials version, e.g. Version 09.")


class CalAPAResult(BaseModel):
    """A reported CalAPA cycle result."""

    score: int = Field(..., ge=0, description="Reported score.")
    passed: bool = Field(..., description="Whether the score meets the passing standard.")
    rubrics: List[str] = Field(default_factory=list, description="Rubric-level scores.")
    reported_at: str = Field(..., description="ISO datetime the results were reported (10 p.m. Pacific).")


class CalAPARegistration(BaseModel):
    """A candidate's registration for one CalAPA cycle."""

    registration_id: str = Field(..., description="Internal registration ID with cpa_ prefix.")
    applicant_id: str = Field(..., description="Foreign key to the Applicant.")
    cycle_number: int = Field(..., ge=1, le=3, description="Foreign key to CalAPACycle.")
    status: str = Field(default="Registered", description="Registered, Submitted, Reported, Withdrawn, or Expired.")
    registered_at: str = Field(..., description="ISO datetime of registration.")
    valid_until: str = Field(..., description="ISO datetime equal to registered_at plus one year.")
    score_report_by_email: bool = Field(default=False, description="Whether results should be sent by email.")
    background_answers: Dict[str, str] = Field(default_factory=dict, description="Identity/background answers.")
    fee_paid: bool = Field(default=True, description="True once the registration fee has been paid.")
    submitted_at: Optional[str] = Field(default=None, description="ISO datetime the cycle was submitted for scoring.")
    submission_deadline: Optional[str] = Field(default=None, description="Submit-by deadline for the chosen window.")
    reporting_date: Optional[str] = Field(default=None, description="ISO date results are reported.")
    result: Optional[CalAPAResult] = Field(default=None, description="Reported result; null until reported.")


class CalAPASubmissionWindow(BaseModel):
    """A submission-deadline to reporting-date pair."""

    reporting_date: str = Field(..., description="ISO date results are reported.")
    submit_by: str = Field(..., description="ISO datetime the cycle must be submitted by (11:59 p.m. Pacific).")
    program_year: str = Field(..., description="Program year, e.g. 2026-27.")


class Notification(BaseModel):
    """A dashboard notification or critical alert."""

    notification_id: str = Field(..., description="Internal notification ID with ntf_ prefix.")
    applicant_id: str = Field(..., description="Foreign key to the Applicant.")
    type: str = Field(..., description="Notification type, e.g. Application Confirmation, Deadline Reminder.")
    message: str = Field(..., description="Human-readable notification text.")
    created_at: str = Field(..., description="ISO datetime when the notification was created.")
    read: bool = Field(default=False, description="False until the applicant reads the notification.")


class ExportFile(BaseModel):
    """A WebAdMIT API export file record."""

    id: int = Field(..., ge=0, description="Export file ID.")
    href: str = Field(..., description="API href for the export file.")
    export_id: int = Field(..., ge=0, description="Export template ID.")
    status: str = Field(..., description="Export-file status, e.g. Available.")
    download_url: Optional[str] = Field(default=None, description="Download URL when status is Available.")


class CredApplyScenario(BaseModel):
    """Top-level scenario model holding the complete CredApply state."""

    current_time: str = Field(default="2026-10-01T08:00:00Z", description="Simulated clock as an ISO-8601 UTC string.")
    id_counters: Dict[str, int] = Field(default_factory=dict, description="Deterministic ID generation counters.")
    applicant: Optional[Applicant] = Field(default=None, description="The single applicant account; null until created.")
    terms: Dict[str, Term] = Field(
        default_factory=lambda: {t["term_id"]: Term(**t) for t in REFERENCE_TERMS},
        description="Application terms keyed by term_id.",
    )
    programs: Dict[str, Program] = Field(
        default_factory=lambda: {p["program_id"]: Program(**p) for p in REFERENCE_PROGRAMS},
        description="CSU credential programs keyed by program_id.",
    )
    applications: Dict[str, Application] = Field(default_factory=dict, description="CAS applications keyed by application_id.")
    documents: Dict[str, Document] = Field(default_factory=dict, description="Uploaded documents keyed by document_id.")
    academic_records: Dict[str, AcademicRecord] = Field(
        default_factory=dict, description="Academic records keyed by academic_record_id."
    )
    recommendations: Dict[str, RecommendationRequest] = Field(
        default_factory=dict, description="Recommendation requests keyed by request_id."
    )
    payments: Dict[str, Payment] = Field(default_factory=dict, description="Payments keyed by payment_id.")
    coupon_codes: Dict[str, CouponCode] = Field(
        default_factory=lambda: {c["code"]: CouponCode(**c) for c in REFERENCE_COUPONS},
        description="Coupon codes keyed by code.",
    )
    fee_waivers: Dict[str, FeeWaiver] = Field(default_factory=dict, description="Fee waivers keyed by term_id.")
    calapa_cycles: Dict[int, CalAPACycle] = Field(
        default_factory=lambda: {c["cycle_number"]: CalAPACycle(**c) for c in REFERENCE_CYCLES},
        description="CalAPA cycles keyed by cycle_number.",
    )
    calapa_registrations: Dict[str, CalAPARegistration] = Field(
        default_factory=dict, description="CalAPA registrations keyed by registration_id."
    )
    calapa_windows: List[CalAPASubmissionWindow] = Field(
        default_factory=lambda: [CalAPASubmissionWindow(**w) for w in REFERENCE_WINDOWS],
        description="CalAPA submission-deadline to reporting-date windows.",
    )
    notifications: List[Notification] = Field(default_factory=list, description="Notifications for the applicant.")
    export_files: Dict[int, ExportFile] = Field(default_factory=dict, description="WebAdMIT export files keyed by file id.")
    eop_application_deadline: str = Field(default="2027-01-15", description="EOP application deadline.")
    eop_recommendations_due: str = Field(default="2027-01-31", description="EOP recommendation completion deadline.")


DATABASE_SCHEMA = [
    Applicant,
    Term,
    Program,
    Application,
    Document,
    AcademicRecord,
    RecommendationRequest,
    Payment,
    CouponCode,
    FeeWaiver,
    CalAPACycle,
    CalAPAResult,
    CalAPARegistration,
    CalAPASubmissionWindow,
    Notification,
    ExportFile,
    CredApplyScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class CredApply:
    """CredApply — Cal State Apply-style credential application portal + CalAPA registration."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CredApplyScenario(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _parse_dt(self, value: str) -> datetime:
        """Parse an ISO datetime string (accepting Z suffix) into an aware datetime."""
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    def _parse_date(self, value: str) -> date:
        """Parse an ISO date string into a date object."""
        return datetime.strptime(value, "%Y-%m-%d").date()

    def _fmt_dt(self, value: datetime) -> str:
        """Format an aware UTC datetime as an ISO string with Z suffix."""
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _current_dt(self) -> datetime:
        """Return the current simulated time as an aware datetime."""
        return self._parse_dt(self.config.current_time)

    def _next_id(self, prefix: str) -> str:
        """Deterministically generate the next entity ID for a prefix."""
        key = f"{prefix}_counter"
        n = self.config.id_counters.get(key, 0) + 1
        self.config.id_counters[key] = n
        return f"{prefix}_{n:04d}"

    def _next_cas_id(self) -> str:
        """Deterministically generate the next 9-digit CAS ID."""
        key = "cas_counter"
        n = self.config.id_counters.get(key, 123456788) + 1
        self.config.id_counters[key] = n
        return str(n)

    def _next_export_id(self) -> int:
        """Deterministically generate the next WebAdMIT export file ID."""
        key = "export_file_counter"
        n = self.config.id_counters.get(key, 74779) + 1
        self.config.id_counters[key] = n
        return n

    def _valid_email(self, email: str) -> bool:
        """Basic email shape validation."""
        return bool(isinstance(email, str) and re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email))

    def _notify(self, ntype: str, message: str) -> None:
        """Append a notification for the current applicant."""
        if self.config.applicant is None:
            return
        nid = self._next_id("ntf")
        self.config.notifications.append(
            Notification(
                notification_id=nid,
                applicant_id=self.config.applicant.applicant_id,
                type=ntype,
                message=message,
                created_at=self.config.current_time,
                read=False,
            )
        )

    def _program_label(self, program_id: str) -> str:
        """Human-readable 'campus — name' label for a program."""
        prog = self.config.programs.get(program_id)
        if prog is None:
            return program_id
        return f"{prog.campus} — {prog.name}"

    def _application_for_program(self, program_id: str) -> Optional[Application]:
        """Return the single application for a program, if any."""
        for app in self.config.applications.values():
            if app.program_id == program_id:
                return app
        return None

    def _sync_program_status(self, program_id: str, status: str) -> None:
        """Keep Program.application_status in sync with the current application."""
        if program_id in self.config.programs:
            self.config.programs[program_id].application_status = status

    def _sync_eop_flags(self) -> None:
        """Recompute eop_applied for all applications from current profile/program state."""
        if self.config.applicant is None:
            return
        for app in self.config.applications.values():
            prog = self.config.programs.get(app.program_id)
            app.eop_applied = bool(self.config.applicant.eop_interest and prog is not None and prog.eop_program)

    def _normalize_doc_type(self, document_type: str) -> str:
        """Map a document type to its canonical required-document name."""
        return DOC_TYPE_NORMALIZATION.get(document_type, document_type)

    def _pacific_offset(self, d: date) -> str:
        """Return the Pacific timezone offset (-07:00 or -08:00) for a date."""
        if d.year == 2026:
            start, end = date(2026, 3, 8), date(2026, 11, 1)
        elif d.year == 2027:
            start, end = date(2027, 3, 14), date(2027, 11, 7)
        elif d.year == 2028:
            start, end = date(2028, 3, 12), date(2028, 11, 5)
        else:
            start, end = date(d.year, 3, 8), date(d.year, 11, 1)
        return "-07:00" if start <= d < end else "-08:00"

    def _reporting_dt(self, reporting_date: str) -> datetime:
        """Return the 10 p.m. Pacific reporting datetime for a reporting date."""
        d = self._parse_date(reporting_date)
        return self._parse_dt(f"{reporting_date}T22:00:00{self._pacific_offset(d)}")

    def _fmt_reporting(self, reporting_date: str) -> str:
        """Format the 10 p.m. Pacific reporting datetime string."""
        d = self._parse_date(reporting_date)
        return f"{reporting_date}T22:00:00{self._pacific_offset(d)}"

    def _business_days_after(self, iso: str, days: int) -> datetime:
        """Return the midnight-UTC datetime N business days after an ISO datetime."""
        d = self._parse_dt(iso).date()
        count = 0
        while count < days:
            d += timedelta(days=1)
            if d.weekday() < 5:
                count += 1
        return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)

    def _rec_expiry(self, prog: Optional[Program]) -> Optional[str]:
        """Return the recommendation expiry datetime for a program."""
        if prog is None:
            return None
        if prog.eop_program:
            return "2027-01-31T23:59:00-08:00"
        return prog.deadline

    def _compute_eligibility(self) -> tuple:
        """Compute (eligible, denial_reason) from the current applicant profile."""
        applicant = self.config.applicant
        if applicant is None:
            return False, None
        if applicant.permanent_home_state == "none":
            return False, "permanent_home_state must not be 'none'"
        if applicant.dependent_status == "Dependent" and applicant.family_size == 1:
            return False, "dependent_status 'Dependent' with family_size 1"
        if applicant.adjusted_gross_income == applicant.untaxed_income:
            return False, "adjusted_gross_income must differ from untaxed_income"
        if applicant.residency_years <= 1:
            return False, "residency_years must be greater than 1"
        if applicant.citizenship_status not in ("US Citizen", "AB540 Non-Resident Tuition Exception"):
            return False, "citizenship_status must be US Citizen or AB540 Non-Resident Tuition Exception"
        return True, None

    def _recompute_fee_waiver(self, term_id: str) -> None:
        """Refresh a fee-waiver record's eligibility from the current profile."""
        waiver = self.config.fee_waivers.get(term_id)
        if waiver is None:
            return
        eligible, reason = self._compute_eligibility()
        waiver.eligible = eligible
        waiver.denial_reason = reason
        if eligible:
            waiver.waivers_remaining = max(0, 4 - waiver.waivers_used)
        else:
            waiver.waivers_remaining = 0

    def _ensure_fee_waiver(self, term_id: str) -> tuple:
        """Create (if needed) and refresh the fee-waiver record for a term; return (waiver, created)."""
        waiver = self.config.fee_waivers.get(term_id)
        created = waiver is None
        if created:
            waiver = FeeWaiver(
                waiver_id=self._next_id("fwa"),
                applicant_id=self.config.applicant.applicant_id,
                term_id=term_id,
                eligible=False,
                waivers_remaining=0,
                denial_reason=None,
                waivers_used=0,
            )
            self.config.fee_waivers[term_id] = waiver
        self._recompute_fee_waiver(term_id)
        return self.config.fee_waivers[term_id], created

    def _is_eligible_for_term(self, term_id: str) -> bool:
        """Return whether the applicant currently has an eligible waiver for a term."""
        waiver = self.config.fee_waivers.get(term_id)
        return bool(waiver is not None and waiver.eligible)

    def _waiver_eligibility(self, term_id: str) -> tuple:
        """Return (eligible, waivers_remaining) for a term without creating a record."""
        eligible, _ = self._compute_eligibility()
        if not eligible:
            return False, 0
        existing = self.config.fee_waivers.get(term_id)
        used = existing.waivers_used if existing is not None else 0
        return True, max(0, 4 - used)

    def _card_error(self, method, card_brand, card_number, expiration_month, expiration_year) -> Optional[str]:
        """Validate card inputs; return an error name or None."""
        if method not in ("Credit Card", "PayPal", "Pre-paid Card"):
            return "InvalidCard"
        if method == "Credit Card":
            if card_brand not in ("Visa", "Mastercard", "American Express", "Discover"):
                return "InvalidCard"
            if not card_number or len(str(card_number)) < 4:
                return "InvalidCard"
            if expiration_month is None or expiration_year is None:
                return "InvalidCard"
            now = self._current_dt()
            if (expiration_year, expiration_month) < (now.year, now.month):
                return "CardExpired"
        elif method == "Pre-paid Card":
            if not card_number or len(str(card_number)) < 4:
                return "InvalidCard"
        return None

    def _plan_payment(self, app, method, card_brand, card_number, expiration_month, expiration_year,
                      coupon_code, use_fee_waiver, planned_waiver_uses=None):
        """Validate payment inputs and compute payment fields without side effects.

        Returns (error_name, plan_or_None).  The returned plan is pure: coupon
        usage, waiver counters, and payment IDs are only applied in commit.
        """
        card_error = self._card_error(method, card_brand, card_number, expiration_month, expiration_year)
        if card_error:
            return card_error, None
        prog = self.config.programs[app.program_id]
        amount = float(prog.application_fee)
        applied_coupon = None
        if coupon_code:
            coupon = self.config.coupon_codes.get(coupon_code)
            if coupon is None:
                return "CouponCodeInvalid", None
            if coupon.used:
                return "CouponCodeUsed", None
            if self._parse_date(coupon.expiration_date) < self._current_dt().date():
                return "CouponCodeExpired", None
            if coupon.campus != prog.campus:
                return "CouponCodeWrongCampus", None
            applied_coupon = coupon
            amount = max(0.0, amount - coupon.value)
        fee_waiver_used = False
        if use_fee_waiver:
            if not prog.accepts_fee_waiver:
                return "FeeWaiverNotEligible", None
            eligible, remaining = self._waiver_eligibility(prog.term_id)
            if not eligible:
                return "FeeWaiverNotEligible", None
            planned_uses = (planned_waiver_uses or {}).get(prog.term_id, 0)
            if remaining <= planned_uses:
                return "FeeWaiverExhausted", None
            if amount > 0:
                amount = 0.0
                fee_waiver_used = True
        plan = {
            "amount": round(amount, 2),
            "method": method,
            "card_brand": card_brand if method == "Credit Card" else (card_brand or None),
            "coupon": applied_coupon,
            "fee_waiver_used": fee_waiver_used,
            "term_id": prog.term_id if use_fee_waiver else None,
        }
        return None, plan

    def _commit_payment_plan(self, app, plan):
        """Apply coupon/waiver side effects and store the planned payment."""
        coupon = plan["coupon"]
        if coupon is not None:
            coupon.used = True
            coupon.used_at = self.config.current_time
        if plan["fee_waiver_used"]:
            waiver, _ = self._ensure_fee_waiver(plan["term_id"])
            waiver.waivers_used += 1
            self._recompute_fee_waiver(plan["term_id"])
        pay_id = self._next_id("pay")
        payment = Payment(
            payment_id=pay_id,
            application_id=app.application_id,
            amount=plan["amount"],
            method=plan["method"],
            card_brand=plan["card_brand"],
            coupon_code_id=plan["coupon"].code if plan["coupon"] is not None else None,
            fee_waiver_used=plan["fee_waiver_used"],
            status="Paid",
            paid_at=self.config.current_time,
        )
        self.config.payments[pay_id] = payment
        return payment

    def _find_coupon_for_app(self, app, coupon_codes, planned_coupons=None):
        """Find a usable coupon for an application; returns (error_name, coupon).

        planned_coupons lists coupon codes already claimed by earlier payment
        plans in the same submit; they count as used for single-use semantics.
        """
        if not coupon_codes:
            return None, None
        planned_coupons = planned_coupons or []
        prog = self.config.programs[app.program_id]
        for code in coupon_codes:
            coupon = self.config.coupon_codes.get(code)
            if coupon is None:
                return "CouponCodeInvalid", None
            if coupon.campus != prog.campus:
                continue
            if coupon.used or coupon.code in planned_coupons:
                return "CouponCodeUsed", None
            if self._parse_date(coupon.expiration_date) < self._current_dt().date():
                return "CouponCodeExpired", None
            return None, coupon
        return None, None

    def _report_registration(self, reg: CalAPARegistration) -> None:
        """Populate a deterministic result and mark a registration Reported."""
        num = int(reg.registration_id.split("_")[1])
        cycle = self.config.calapa_cycles[reg.cycle_number]
        score = max(0, cycle.passing_score + (num % 3) - 1)
        passed = score >= cycle.passing_score
        rubrics = [f"Rubric {i}" for i in range(1, cycle.rubric_count + 1)]
        reg.result = CalAPAResult(
            score=score,
            passed=passed,
            rubrics=rubrics,
            reported_at=self._fmt_reporting(reg.reporting_date),
        )
        reg.status = "Reported"
        self._notify("CalAPA Results Available", f"CalAPA cycle {reg.cycle_number} results are available.")

    def _submission_summary(self, app: Application) -> dict:
        """Build a submission summary dict for an application."""
        prog = self.config.programs[app.program_id]
        return {
            "application_id": app.application_id,
            "program": f"{prog.campus} — {prog.name}",
            "status": app.status,
            "submitted_at": app.submitted_at,
            "completed_at": app.completed_at,
        }

    def _process_day(self) -> tuple:
        """Advance simulation events for one day; return (events, notifications_created)."""
        events = []
        before = len(self.config.notifications)
        now = self._current_dt()

        # Recommendation lifecycle events
        for req_id in sorted(self.config.recommendations.keys()):
            req = self.config.recommendations[req_id]
            app = self.config.applications.get(req.application_id)
            prog = self.config.programs.get(app.program_id) if app else None
            expiry = self._rec_expiry(prog)
            if expiry and now > self._parse_dt(expiry) and req.status in ("Requested", "Accepted"):
                req.status = "Expired"
                events.append(f"Recommendation {req_id} expired.")
                continue
            if req.status == "Requested":
                req.response_delay_days -= 1
                if req.response_delay_days <= 0:
                    if req.will_accept:
                        req.status = "Accepted"
                        self._notify(
                            "Recommendation Accepted",
                            f"{req.evaluator_full_name} accepted the recommendation request for {self._program_label(app.program_id) if app else 'the program'}.",
                        )
                        events.append(f"{req.evaluator_full_name} accepted the recommendation request.")
                    else:
                        req.status = "Declined"
                        self._notify(
                            "Recommendation Declined",
                            f"{req.evaluator_full_name} declined the recommendation request for {self._program_label(app.program_id) if app else 'the program'}.",
                        )
                        events.append(f"{req.evaluator_full_name} declined the recommendation request.")
            elif req.status == "Accepted":
                req.completion_delay_days -= 1
                if req.completion_delay_days <= 0:
                    req.status = "Completed"
                    req.complete_date = self.config.current_time
                    req.submitted_filename = f"recommendation_{req_id}.pdf"
                    self._notify(
                        "Recommendation Completed",
                        f"{req.evaluator_full_name} submitted a recommendation for {self._program_label(app.program_id) if app else 'the program'}.",
                    )
                    events.append(f"{req.evaluator_full_name} submitted a recommendation.")

        # Academic record postings (~5 business days)
        for are_id in sorted(self.config.academic_records.keys()):
            rec = self.config.academic_records[are_id]
            if rec.status == "Ordered" and now >= self._business_days_after(rec.ordered_at, 5):
                rec.status = "Received"
                rec.received_at = self.config.current_time
                events.append(f"Academic record {are_id} received.")

        # Uploaded document processing (~1 day)
        for doc_id in sorted(self.config.documents.keys()):
            doc = self.config.documents[doc_id]
            if doc.status == "Uploaded" and now >= self._parse_dt(doc.uploaded_at) + timedelta(days=1):
                doc.status = "Received"
                doc.received_at = self.config.current_time
                events.append(f"Document {doc_id} received.")

        # CalAPA result reporting at 10 p.m. Pacific on reporting dates
        for reg_id in sorted(self.config.calapa_registrations.keys()):
            reg = self.config.calapa_registrations[reg_id]
            if reg.status == "Submitted" and reg.reporting_date and now >= self._reporting_dt(reg.reporting_date):
                self._report_registration(reg)
                events.append(f"CalAPA cycle {reg.cycle_number} results reported.")

        # CalAPA registration expiry one year after registration
        for reg_id in sorted(self.config.calapa_registrations.keys()):
            reg = self.config.calapa_registrations[reg_id]
            if reg.status == "Registered" and now >= self._parse_dt(reg.valid_until):
                reg.status = "Expired"
                self._notify("CalAPA Registration Expired", f"Your CalAPA cycle {reg.cycle_number} registration expired.")
                events.append(f"CalAPA cycle {reg.cycle_number} registration expired.")

        # Deadline reminders and passed-deadline notifications
        for app_id in sorted(self.config.applications.keys()):
            app = self.config.applications[app_id]
            if app.status != "In Progress":
                continue
            prog = self.config.programs.get(app.program_id)
            if prog is None:
                continue
            deadline = self._parse_dt(prog.deadline)
            if now >= deadline:
                if not app.deadline_passed_notified:
                    app.deadline_passed_notified = True
                    self._notify("Deadline Passed", f"The deadline for {self._program_label(prog.program_id)} has passed.")
                    events.append(f"Deadline passed for {self._program_label(prog.program_id)}.")
            elif (deadline - now) <= timedelta(days=7) and not app.deadline_reminder_sent:
                app.deadline_reminder_sent = True
                self._notify("Deadline Reminder", f"The deadline for {self._program_label(prog.program_id)} is {prog.deadline}.")
                events.append(f"Deadline reminder for {self._program_label(prog.program_id)}.")

        return events, len(self.config.notifications) - before

    # ------------------------------------------------------------------
    # Applicant / CAS portal tools
    # ------------------------------------------------------------------

    @tool
    def create_account(
        self,
        first_name: str,
        last_name: str,
        email: str,
        applicant_type: str,
        citizenship_status: str,
        residency_years: int,
        permanent_home_state: str,
        dependent_status: str,
        family_size: int,
        adjusted_gross_income: float,
        untaxed_income: float,
        eop_interest: bool = False,
    ) -> dict:
        """Create the CAS account and Extended Profile for the applicant.

        Args:
            first_name: Applicant first name, 1 to 50 chars.
            last_name: Applicant last name, 1 to 50 chars.
            email: Unique login email.
            applicant_type: One of the valid applicant types.
            citizenship_status: Citizenship status.
            residency_years: Years as a California resident.
            permanent_home_state: Permanent home state.
            dependent_status: Dependent or Independent.
            family_size: Family size, at least 1.
            adjusted_gross_income: Adjusted gross income.
            untaxed_income: Untaxed income.
            eop_interest: Whether the applicant is interested in EOP programs.

        Returns:
            The created Applicant object, or an error dict.
        """
        if self.config.applicant is not None:
            if self.config.applicant.email == email:
                return {"error": "EmailAlreadyExists"}
            return {"error": "AccountAlreadyExists"}
        if not first_name or not str(first_name).strip() or not last_name or not str(last_name).strip():
            return {"error": "MissingField"}
        if not self._valid_email(email):
            return {"error": "InvalidEmail"}
        if applicant_type not in VALID_APPLICANT_TYPES:
            return {"error": "InvalidApplicantType"}
        applicant = Applicant(
            applicant_id=self._next_cas_id(),
            first_name=first_name,
            last_name=last_name,
            email=email,
            applicant_type=applicant_type,
            citizenship_status=citizenship_status,
            residency_years=residency_years,
            permanent_home_state=permanent_home_state,
            dependent_status=dependent_status,
            family_size=family_size,
            adjusted_gross_income=adjusted_gross_income,
            untaxed_income=untaxed_income,
            eop_interest=eop_interest,
        )
        self.config.applicant = applicant
        return applicant.model_dump()

    @tool
    def get_account(self) -> dict:
        """Return the current Applicant with the extended profile.

        Args:
            None.

        Returns:
            The Applicant object, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        return self.config.applicant.model_dump()

    @tool
    def update_extended_profile(
        self,
        applicant_type: Optional[str] = None,
        citizenship_status: Optional[str] = None,
        residency_years: Optional[int] = None,
        permanent_home_state: Optional[str] = None,
        dependent_status: Optional[str] = None,
        family_size: Optional[int] = None,
        adjusted_gross_income: Optional[float] = None,
        untaxed_income: Optional[float] = None,
        eop_interest: Optional[bool] = None,
    ) -> dict:
        """Update Extended Profile fields before any application is submitted.

        Args:
            applicant_type: New applicant type.
            citizenship_status: New citizenship status.
            residency_years: New California residency years.
            permanent_home_state: New permanent home state.
            dependent_status: New dependent status.
            family_size: New family size.
            adjusted_gross_income: New adjusted gross income.
            untaxed_income: New untaxed income.
            eop_interest: New EOP interest flag.

        Returns:
            The updated Applicant object, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if any(app.status != "In Progress" for app in self.config.applications.values()):
            return {"error": "ApplicationSubmittedReadOnly"}
        if applicant_type is not None:
            if applicant_type not in VALID_APPLICANT_TYPES:
                return {"error": "InvalidApplicantType"}
            self.config.applicant.applicant_type = applicant_type
        if citizenship_status is not None:
            self.config.applicant.citizenship_status = citizenship_status
        if residency_years is not None:
            self.config.applicant.residency_years = residency_years
        if permanent_home_state is not None:
            self.config.applicant.permanent_home_state = permanent_home_state
        if dependent_status is not None:
            self.config.applicant.dependent_status = dependent_status
        if family_size is not None:
            self.config.applicant.family_size = family_size
        if adjusted_gross_income is not None:
            self.config.applicant.adjusted_gross_income = adjusted_gross_income
        if untaxed_income is not None:
            self.config.applicant.untaxed_income = untaxed_income
        if eop_interest is not None:
            self.config.applicant.eop_interest = eop_interest
        self._sync_eop_flags()
        return self.config.applicant.model_dump()

    @tool
    def list_programs(self, term_id: Optional[str] = None, applicant_type: Optional[str] = None, eop_only: bool = False) -> dict:
        """List programs open at the current time and matching the Extended Profile.

        Args:
            term_id: Optional term filter.
            applicant_type: Optional applicant type filter.
            eop_only: If true, only EOP programs are returned.

        Returns:
            A dict with a programs list, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if term_id is not None and term_id not in self.config.terms:
            return {"error": "TermNotFound"}
        profile_type = applicant_type or self.config.applicant.applicant_type
        now = self._current_dt()
        results = []
        for pid in sorted(self.config.programs.keys()):
            prog = self.config.programs[pid]
            if prog.applicant_type != profile_type:
                continue
            if term_id is not None and prog.term_id != term_id:
                continue
            if eop_only and not prog.eop_program:
                continue
            if now >= self._parse_dt(prog.deadline):
                continue
            term = self.config.terms.get(prog.term_id)
            if term is not None and now.date() < self._parse_date(term.application_opens_at):
                continue
            results.append(
                {
                    "program_id": prog.program_id,
                    "campus": prog.campus,
                    "name": prog.name,
                    "delivery_type": prog.delivery_type,
                    "deadline": prog.deadline,
                    "application_fee": prog.application_fee,
                }
            )
        return {"programs": results}

    @tool
    def add_program(self, program_id: str) -> dict:
        """Select a program and create an In Progress Application.

        Args:
            program_id: Program to add as a designation.

        Returns:
            The created Application, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if program_id not in self.config.programs:
            return {"error": "ProgramNotFound"}
        prog = self.config.programs[program_id]
        if prog.term_id not in self.config.terms:
            return {"error": "TermMismatch"}
        if prog.applicant_type != self.config.applicant.applicant_type:
            return {"error": "ProgramNotAvailableForApplicantType"}
        now = self._current_dt()
        if now >= self._parse_dt(prog.deadline):
            return {"error": "ProgramClosed"}
        term = self.config.terms[prog.term_id]
        if now.date() < self._parse_date(term.application_opens_at):
            return {"error": "ProgramClosed"}
        for app in self.config.applications.values():
            other = self.config.programs.get(app.program_id)
            if other is not None and other.campus == prog.campus and other.term_id == prog.term_id:
                return {"error": "DuplicateCampusProgram"}
        app_id = self._next_id("app")
        app = Application(
            application_id=app_id,
            applicant_id=self.config.applicant.applicant_id,
            program_id=program_id,
            status="In Progress",
            section_states=_default_sections(),
            eop_applied=self.config.applicant.eop_interest and prog.eop_program,
        )
        self.config.applications[app_id] = app
        self._sync_program_status(program_id, "In Progress")
        return app.model_dump()

    @tool
    def remove_program(self, application_id: str) -> dict:
        """Remove a selected program and its Application.

        Args:
            application_id: Application to remove.

        Returns:
            A removal confirmation, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if application_id not in self.config.applications:
            return {"error": "ApplicationNotFound"}
        app = self.config.applications[application_id]
        if app.status != "In Progress":
            return {"error": "ApplicationSubmittedReadOnly"}
        if len(self.config.applications) == 1:
            return {"error": "LastProgramRemoved"}
        prog_id = app.program_id
        for doc_id in [k for k, v in self.config.documents.items() if v.application_id == application_id]:
            del self.config.documents[doc_id]
        for req_id in [k for k, v in self.config.recommendations.items() if v.application_id == application_id]:
            del self.config.recommendations[req_id]
        for pay_id in [k for k, v in self.config.payments.items() if v.application_id == application_id]:
            del self.config.payments[pay_id]
        del self.config.applications[application_id]
        self._sync_program_status(prog_id, "In Progress")
        return {"removed": True, "application_id": application_id}

    @tool
    def get_program(self, program_id: str) -> dict:
        """Return full program details and current application status.

        Args:
            program_id: Program to inspect.

        Returns:
            Program details, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if program_id not in self.config.programs:
            return {"error": "ProgramNotFound"}
        prog = self.config.programs[program_id]
        app = self._application_for_program(program_id)
        status = app.status if app else prog.application_status
        return {
            "program_id": prog.program_id,
            "campus": prog.campus,
            "name": prog.name,
            "delivery_type": prog.delivery_type,
            "deadline": prog.deadline,
            "application_fee": prog.application_fee,
            "required_documents": list(prog.required_documents),
            "recommendations_required": prog.recommendations_required,
            "recommendation_rule": prog.recommendation_rule,
            "accepts_fee_waiver": prog.accepts_fee_waiver,
            "eop_program": prog.eop_program,
            "application_status": status,
        }

    @tool
    def complete_section(self, application_id: str, section: str, answers: Optional[dict] = None) -> dict:
        """Complete one of the four application sections.

        Args:
            application_id: Application whose section is being completed.
            section: One of personal_information, academic_history, supporting_information, program_materials.
            answers: Section answers as a dict; specific keys depend on the section.

        Returns:
            Updated section state, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if application_id not in self.config.applications:
            return {"error": "ApplicationNotFound"}
        app = self.config.applications[application_id]
        if app.status != "In Progress":
            return {"error": "ApplicationSubmittedReadOnly"}
        if section not in VALID_SECTIONS:
            return {"error": "InvalidSection"}
        answers = answers or {}
        was_all = all(app.section_states.values())
        app.section_states[section] = True
        if section == "academic_history":
            institutions = answers.get("institutions") or []
            if isinstance(institutions, str):
                institutions = [institutions]
            for inst in institutions:
                if isinstance(inst, str) and inst.strip():
                    are_id = self._next_id("are")
                    self.config.academic_records[are_id] = AcademicRecord(
                        academic_record_id=are_id,
                        applicant_id=self.config.applicant.applicant_id,
                        institution=inst,
                        status="Ordered",
                        ordered_at=self.config.current_time,
                    )
        now_all = all(app.section_states.values())
        if now_all and not was_all:
            prog = self.config.programs[app.program_id]
            waiver, created = self._ensure_fee_waiver(prog.term_id)
            if created and waiver.eligible:
                term_name = self.config.terms[prog.term_id].name
                self._notify("Fee Waiver Available", f"You are eligible for application fee waivers for {term_name}.")
        return {
            "application_id": app.application_id,
            "status": app.status,
            "section_states": dict(app.section_states),
            "fee_waiver_eligible": self._is_eligible_for_term(self.config.programs[app.program_id].term_id),
        }

    @tool
    def get_application(self, application_id: str) -> dict:
        """Return application detail: status, sections, materials, recommendations, payments.

        Args:
            application_id: Application to inspect.

        Returns:
            Application detail, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if application_id not in self.config.applications:
            return {"error": "ApplicationNotFound"}
        app = self.config.applications[application_id]
        prog = self.config.programs[app.program_id]
        recs = [r for r in self.config.recommendations.values() if r.application_id == application_id]
        recs.sort(key=lambda r: r.request_id)
        pays = [p for p in self.config.payments.values() if p.application_id == application_id]
        pays.sort(key=lambda p: p.payment_id)
        return {
            "application_id": app.application_id,
            "program": f"{prog.campus} — {prog.name}",
            "status": app.status,
            "section_states": dict(app.section_states),
            "required_documents": list(prog.required_documents),
            "recommendations": [
                {"request_id": r.request_id, "evaluator": r.evaluator_full_name, "status": r.status, "complete_date": r.complete_date}
                for r in recs
            ],
            "payments": [
                {"payment_id": p.payment_id, "amount": p.amount, "method": p.method, "status": p.status} for p in pays
            ],
        }

    @tool
    def upload_document(self, application_id: str, document_type: str, filename: str) -> dict:
        """Upload a program material for an application.

        Args:
            application_id: Application the document is for.
            document_type: Resume/CV, Personal Statement, Unofficial Transcript, Test Score Report, or Other.
            filename: PDF filename to upload.

        Returns:
            The created Document, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if application_id not in self.config.applications:
            return {"error": "ApplicationNotFound"}
        if not filename.lower().endswith(".pdf"):
            return {"error": "InvalidFileType"}
        app = self.config.applications[application_id]
        prog = self.config.programs[app.program_id]
        normalized = self._normalize_doc_type(document_type)
        if normalized not in prog.required_documents and normalized not in ("Test Score Report", "Other"):
            return {"error": "DocumentTypeNotAccepted"}
        doc_id = self._next_id("doc")
        doc = Document(
            document_id=doc_id,
            application_id=application_id,
            document_type=document_type,
            filename=filename,
            status="Uploaded",
            uploaded_at=self.config.current_time,
            received_at=None,
        )
        self.config.documents[doc_id] = doc
        return doc.model_dump()

    @tool
    def list_documents(self, application_id: Optional[str] = None) -> dict:
        """List uploaded documents and their Uploaded/Received status.

        Args:
            application_id: Optional application filter.

        Returns:
            A dict with a documents list.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        docs = [d for d in self.config.documents.values() if application_id is None or d.application_id == application_id]
        docs.sort(key=lambda d: d.document_id)
        return {"documents": [d.model_dump() for d in docs]}

    @tool
    def create_recommendation_request(
        self,
        application_id: str,
        evaluator_full_name: str,
        evaluator_email: str,
        evaluator_category: str,
        relationship: str,
        due_date: str,
        personal_message: str,
        ferpa_waiver: bool,
        permission_contact: bool,
        permission_programs_contact: bool,
    ) -> dict:
        """Create an Evaluation Request and immediately email the evaluator.

        Args:
            application_id: Application the evaluation is for.
            evaluator_full_name: Evaluator full name.
            evaluator_email: Evaluator email.
            evaluator_category: Academic, Work Experience, or Field Liaison.
            relationship: Relationship to applicant; Family Member is ineligible.
            due_date: Applicant-assigned due date.
            personal_message: Required message included in the email body.
            ferpa_waiver: Required, binding, immutable waiver decision.
            permission_contact: Permission to contact the evaluator/reference.
            permission_programs_contact: Permission for schools to contact the evaluator/reference.

        Returns:
            The request object, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if application_id not in self.config.applications:
            return {"error": "ApplicationNotFound"}
        if not ferpa_waiver:
            return {"error": "FerpaWaiverRequired"}
        required = [evaluator_full_name, evaluator_email, evaluator_category, relationship, due_date, personal_message]
        if any(not v or not str(v).strip() for v in required):
            return {"error": "MissingField"}
        if relationship == "Family Member":
            return {"error": "IneligibleEvaluator"}
        app = self.config.applications[application_id]
        prog = self.config.programs[app.program_id]
        active = [
            r for r in self.config.recommendations.values()
            if r.application_id == application_id and r.status in ("Requested", "Accepted", "Completed")
        ]
        if len(active) >= prog.recommendations_required:
            return {"error": "RequestLimitExceeded"}
        req_id = self._next_id("req")
        num = int(req_id.split("_")[1])
        will_accept = (num % 4) != 0
        response_delay = 2 + (num % 5)
        completion_delay = 3 + (num % 4)
        req = RecommendationRequest(
            request_id=req_id,
            application_id=application_id,
            evaluator_full_name=evaluator_full_name,
            evaluator_email=evaluator_email,
            evaluator_category=evaluator_category,
            relationship=relationship,
            due_date=due_date,
            personal_message=personal_message,
            ferpa_waiver=ferpa_waiver,
            permission_contact=permission_contact,
            permission_programs_contact=permission_programs_contact,
            status="Requested",
            complete_date=None,
            submitted_filename=None,
            response_delay_days=response_delay,
            completion_delay_days=completion_delay,
            will_accept=will_accept,
            reminder_count=0,
        )
        self.config.recommendations[req_id] = req
        self.config.applicant.ferpa_consent_preference = str(ferpa_waiver)
        return {
            "request_id": req_id,
            "status": "Requested",
            "evaluator_email": evaluator_email,
            "ferpa_waiver": ferpa_waiver,
            "email_sent_to_evaluator": True,
            "message": "An email request with the recommendation form was sent to the recommender immediately.",
        }

    @tool
    def update_recommendation_request(
        self,
        request_id: str,
        due_date: Optional[str] = None,
        personal_message: Optional[str] = None,
        ferpa_waiver: Optional[bool] = None,
    ) -> dict:
        """Update a recommendation request's due date or personal message.

        Args:
            request_id: Recommendation request to update.
            due_date: New due date.
            personal_message: New personal message.
            ferpa_waiver: FERPA waiver cannot be changed; providing a different value is refused.

        Returns:
            The updated request, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if request_id not in self.config.recommendations:
            return {"error": "RequestNotFound"}
        req = self.config.recommendations[request_id]
        if req.status in ("Completed", "Declined", "Expired"):
            return {"error": "RequestAlreadyCompleted"}
        if ferpa_waiver is not None and ferpa_waiver != req.ferpa_waiver:
            return {"error": "FerpaWaiverImmutable"}
        if due_date is not None:
            req.due_date = due_date
        if personal_message is not None:
            req.personal_message = personal_message
        return req.model_dump()

    @tool
    def delete_recommendation_request(self, request_id: str) -> dict:
        """Delete a recommendation request (for example, after a wrong evaluator email).

        Args:
            request_id: Recommendation request to delete.

        Returns:
            A deletion confirmation, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if request_id not in self.config.recommendations:
            return {"error": "RequestNotFound"}
        req = self.config.recommendations[request_id]
        if req.status == "Completed":
            return {"error": "RequestAlreadyCompleted"}
        del self.config.recommendations[request_id]
        return {"deleted": True, "request_id": request_id}

    @tool
    def check_recommendation_status(self, application_id: str) -> dict:
        """Return recommendation statuses for an application.

        Args:
            application_id: Application whose recommendations are checked.

        Returns:
            A dict with a recommendations list, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if application_id not in self.config.applications:
            return {"error": "ApplicationNotFound"}
        recs = [r for r in self.config.recommendations.values() if r.application_id == application_id]
        recs.sort(key=lambda r: r.request_id)
        return {
            "application_id": application_id,
            "recommendations": [
                {"evaluator": r.evaluator_full_name, "status": r.status, "complete_date": r.complete_date} for r in recs
            ],
        }

    @tool
    def send_recommendation_reminder(self, request_id: str) -> dict:
        """Re-email an evaluator whose request is still Requested or Accepted.

        Args:
            request_id: Recommendation request to remind.

        Returns:
            A reminder confirmation, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if request_id not in self.config.recommendations:
            return {"error": "RequestNotFound"}
        req = self.config.recommendations[request_id]
        if req.status not in ("Requested", "Accepted"):
            return {"error": "RequestNotActionable"}
        req.reminder_count += 1
        if req.status == "Requested":
            req.response_delay_days = max(1, req.response_delay_days - 2)
        else:
            req.completion_delay_days = max(1, req.completion_delay_days - 2)
        return {
            "request_id": req.request_id,
            "status": req.status,
            "reminder_sent": True,
            "response_delay_shortened": True,
        }

    @tool
    def check_fee_waiver_status(self, application_id: str) -> dict:
        """Return fee-waiver eligibility and waivers remaining for an application's term.

        Args:
            application_id: Application used to determine fee-waiver eligibility for its term.

        Returns:
            A dict with eligibility info, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if application_id not in self.config.applications:
            return {"error": "ApplicationNotFound"}
        app = self.config.applications[application_id]
        if not all(app.section_states.values()):
            return {"error": "ApplicationIncomplete"}
        term_id = self.config.programs[app.program_id].term_id
        waiver, _ = self._ensure_fee_waiver(term_id)
        result = {
            "applicant_id": self.config.applicant.applicant_id,
            "eligible": waiver.eligible,
            "waivers_remaining": waiver.waivers_remaining,
        }
        if not waiver.eligible and waiver.denial_reason:
            result["denial_reason"] = waiver.denial_reason
        return result

    @tool
    def pay_application_fee(
        self,
        application_id: str,
        method: str,
        card_brand: Optional[str] = None,
        card_number: Optional[str] = None,
        expiration_month: Optional[int] = None,
        expiration_year: Optional[int] = None,
        coupon_code: Optional[str] = None,
        use_fee_waiver: bool = False,
    ) -> dict:
        """Pay the program application fee via credit card or PayPal.

        Args:
            application_id: Application to pay for.
            method: Credit Card, PayPal, or Pre-paid Card.
            card_brand: Required when method is Credit Card.
            card_number: Card number; only the last four digits are stored.
            expiration_month: Card expiration month.
            expiration_year: Card expiration year.
            coupon_code: Optional single-use campus coupon.
            use_fee_waiver: Whether to apply an eligible fee waiver.

        Returns:
            The Payment object, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if application_id not in self.config.applications:
            return {"error": "ApplicationNotFound"}
        app = self.config.applications[application_id]
        if any(p.status == "Paid" for p in self.config.payments.values() if p.application_id == application_id):
            return {"error": "PaymentAlreadyProcessed"}
        error, plan = self._plan_payment(
            app,
            method,
            card_brand,
            card_number,
            expiration_month,
            expiration_year,
            coupon_code,
            use_fee_waiver,
        )
        if error:
            return {"error": error}
        payment = self._commit_payment_plan(app, plan)
        return {
            "payment_id": payment.payment_id,
            "application_id": payment.application_id,
            "amount": payment.amount,
            "method": payment.method,
            "card_brand": payment.card_brand,
            "coupon_code": coupon_code,
            "fee_waiver_used": payment.fee_waiver_used,
            "status": payment.status,
            "paid_at": payment.paid_at,
        }

    @tool
    def submit_application(
        self,
        application_ids: List[str],
        payment: Optional[dict] = None,
        coupon_codes: Optional[List[str]] = None,
    ) -> dict:
        """Submit one or more selected programs.

        Args:
            application_ids: Applications to submit.
            payment: Payment details used for applications without an existing Paid payment.
            coupon_codes: Optional coupon codes to apply at submission.

        Returns:
            Submitted application summaries and notifications, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if not isinstance(application_ids, list) or not application_ids:
            return {"error": "ApplicationNotFound"}
        for aid in application_ids:
            if aid not in self.config.applications:
                return {"error": "ApplicationNotFound"}
        apps = [self.config.applications[aid] for aid in application_ids]

        # Validate every application before mutating anything.
        for app in apps:
            if app.status != "In Progress":
                continue
            prog = self.config.programs[app.program_id]
            if not all(app.section_states.values()):
                return {"error": "ApplicationIncomplete"}
            normalized_uploaded = [
                self._normalize_doc_type(d.document_type)
                for d in self.config.documents.values()
                if d.application_id == app.application_id
            ]
            for req_doc in prog.required_documents:
                if req_doc not in normalized_uploaded:
                    return {"error": "MissingRequiredDocuments"}
            active = [
                r for r in self.config.recommendations.values()
                if r.application_id == app.application_id and r.status in ("Requested", "Accepted", "Completed")
            ]
            if len(active) < prog.recommendations_required:
                return {"error": "MissingRequiredRecommendations"}
            if self._current_dt() >= self._parse_dt(prog.deadline):
                return {"error": "DeadlinePassed"}

        # Plan payments for applications that are not yet paid (no side effects).
        planned = []
        planned_coupon_codes = []
        planned_waiver_uses = {}
        for app in apps:
            if app.status != "In Progress":
                continue
            existing = [
                p for p in self.config.payments.values()
                if p.application_id == app.application_id and p.status == "Paid"
            ]
            if existing:
                continue
            if not payment or not isinstance(payment, dict):
                return {"error": "PaymentRequired"}
            coupon_error, coupon = self._find_coupon_for_app(app, coupon_codes or [], planned_coupon_codes)
            if coupon_error:
                return {"error": coupon_error}
            error, plan = self._plan_payment(
                app,
                payment.get("method", "Credit Card"),
                payment.get("card_brand"),
                payment.get("card_number"),
                payment.get("expiration_month"),
                payment.get("expiration_year"),
                coupon.code if coupon is not None else None,
                payment.get("use_fee_waiver", False),
                planned_waiver_uses,
            )
            if error:
                return {"error": error}
            if plan["coupon"] is not None:
                planned_coupon_codes.append(plan["coupon"].code)
            if plan["fee_waiver_used"]:
                tid = plan["term_id"]
                planned_waiver_uses[tid] = planned_waiver_uses.get(tid, 0) + 1
            planned.append((app, plan))

        # Commit all planned payments atomically once every plan succeeded.
        for app, plan in planned:
            self._commit_payment_plan(app, plan)

        # Mark applications Received then Completed.
        submitted = []
        for app in apps:
            if app.status != "In Progress":
                submitted.append(self._submission_summary(app))
                continue
            prog = self.config.programs[app.program_id]
            app.status = "Received"
            app.submitted_at = self.config.current_time
            app.status = "Completed"
            app.completed_at = self.config.current_time
            self._sync_program_status(app.program_id, "Completed")
            self._notify(
                "Application Confirmation",
                "Your application payment has been successfully submitted and your application is available to your programs.",
            )
            submitted.append(self._submission_summary(app))

        notifs = sorted(
            (n for n in self.config.notifications if n.type == "Application Confirmation"),
            key=lambda n: n.notification_id,
        )
        return {
            "submitted_applications": submitted,
            "notifications": [{"type": n.type, "message": n.message, "read": n.read} for n in notifs],
        }

    @tool
    def check_application_status(self, applicant_id: Optional[str] = None) -> dict:
        """Return per-program status, sections, recommendations, records, and notifications.

        Args:
            applicant_id: Optional applicant ID; defaults to the current account.

        Returns:
            A status summary, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "ApplicantNotFound"}
        if applicant_id is not None and applicant_id != self.config.applicant.applicant_id:
            return {"error": "ApplicantNotFound"}
        app_list = []
        for app in sorted(self.config.applications.values(), key=lambda a: a.application_id):
            prog = self.config.programs[app.program_id]
            recs = [r for r in self.config.recommendations.values() if r.application_id == app.application_id]
            recs.sort(key=lambda r: r.request_id)
            ares = [r for r in self.config.academic_records.values() if r.applicant_id == self.config.applicant.applicant_id]
            ares.sort(key=lambda r: r.academic_record_id)
            entry = {
                "application_id": app.application_id,
                "program": f"{prog.campus} — {prog.name}",
                "status": app.status,
                "submitted_at": app.submitted_at,
                "completed_at": app.completed_at,
                "sections": dict(app.section_states),
                "recommendations": [
                    {"evaluator": r.evaluator_full_name, "status": r.status, "complete_date": r.complete_date} for r in recs
                ],
                "academic_records": [{"institution": r.institution, "status": r.status} for r in ares],
            }
            if prog.term_id in self.config.fee_waivers:
                w = self.config.fee_waivers[prog.term_id]
                entry["fee_waiver"] = {"eligible": w.eligible, "waivers_remaining": w.waivers_remaining}
            app_list.append(entry)
        notifs = sorted(self.config.notifications, key=lambda n: n.notification_id)
        return {
            "applicant_id": self.config.applicant.applicant_id,
            "applications": app_list,
            "notifications": [{"type": n.type, "message": n.message, "read": n.read} for n in notifs],
        }

    @tool
    def get_deadlines(self, term_id: Optional[str] = None) -> dict:
        """Return Application Dates and Deadlines for a term.

        Args:
            term_id: Optional term to inspect.

        Returns:
            A deadlines summary; unknown optional terms return an empty dict.
        """
        tid = term_id if term_id is not None else "trm_2027F"
        if tid not in self.config.terms:
            return {}
        term = self.config.terms[tid]
        program_deadlines = [
            {"program_id": p.program_id, "campus": p.campus, "deadline": p.deadline}
            for p in self.config.programs.values()
            if p.term_id == tid
        ]
        program_deadlines.sort(key=lambda x: (x["deadline"], x["program_id"]))
        return {
            "term_id": term.term_id,
            "name": term.name,
            "application_opens_at": term.application_opens_at,
            "application_closes_at": term.application_closes_at,
            "filing_deadline": term.filing_deadline,
            "program_deadlines": program_deadlines,
            "eop_deadlines": {
                "application_deadline": self.config.eop_application_deadline,
                "recommendations_due": self.config.eop_recommendations_due,
            },
            "final_recommendation_request_date": self.config.eop_application_deadline,
            "final_recommendation_completion_date": self.config.eop_recommendations_due,
        }

    @tool
    def advance_time(self, days: int) -> dict:
        """Advance the simulated day-tick clock by whole days.

        Args:
            days: Number of whole days to advance, 1 to 30.

        Returns:
            A summary of the new date, events, and notifications created, or an error dict.
        """
        if not isinstance(days, int) or isinstance(days, bool) or days < 1 or days > 30:
            return {"error": "InvalidAdvance"}
        all_events = []
        total_notifs = 0
        for _ in range(days):
            self.config.current_time = self._fmt_dt(self._current_dt() + timedelta(days=1))
            day_events, day_notifs = self._process_day()
            all_events.extend(day_events)
            total_notifs += day_notifs
        return {
            "current_date": self._current_dt().date().isoformat(),
            "events": all_events,
            "notifications_created": total_notifs,
        }

    # ------------------------------------------------------------------
    # CalAPA portal tools
    # ------------------------------------------------------------------

    @tool
    def list_calapa_cycles(self) -> dict:
        """Return the three CalAPA leadership cycles.

        Args:
            None.

        Returns:
            A dict with a cycles list.
        """
        cycles = sorted(self.config.calapa_cycles.values(), key=lambda c: c.cycle_number)
        return {"cycles": [c.model_dump() for c in cycles]}

    @tool
    def register_calapa_cycle(
        self,
        cycle_number: int,
        score_report_by_email: bool = False,
        background_answers: Optional[dict] = None,
        payment: Optional[dict] = None,
    ) -> dict:
        """Register the applicant for one CalAPA cycle.

        Args:
            cycle_number: CalAPA cycle number 1, 2, or 3.
            score_report_by_email: Whether results should be received by email.
            background_answers: Identity/background question answers.
            payment: Credit/debit/check card payment details.

        Returns:
            The registration object, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "IdentityNotConfirmed"}
        if cycle_number not in self.config.calapa_cycles:
            return {"error": "CycleNotFound"}
        for reg in self.config.calapa_registrations.values():
            if reg.cycle_number == cycle_number and reg.status in ("Registered", "Submitted", "Reported"):
                return {"error": "AlreadyRegisteredForCycle"}
        if not payment or not isinstance(payment, dict) or not payment.get("card_number"):
            return {"error": "PaymentDeclined"}
        cycle = self.config.calapa_cycles[cycle_number]
        reg_id = self._next_id("cpa")
        registered_at = self.config.current_time
        registered_dt = self._parse_dt(registered_at)
        try:
            valid_dt = registered_dt.replace(year=registered_dt.year + 1)
        except ValueError:
            valid_dt = registered_dt.replace(year=registered_dt.year + 1, day=28)
        reg = CalAPARegistration(
            registration_id=reg_id,
            applicant_id=self.config.applicant.applicant_id,
            cycle_number=cycle_number,
            status="Registered",
            registered_at=registered_at,
            valid_until=self._fmt_dt(valid_dt),
            score_report_by_email=score_report_by_email,
            background_answers=dict(background_answers or {}),
            fee_paid=True,
            submitted_at=None,
            submission_deadline=None,
            reporting_date=None,
            result=None,
        )
        self.config.calapa_registrations[reg_id] = reg
        return {
            "registration_id": reg.registration_id,
            "cycle_number": reg.cycle_number,
            "cycle_name": cycle.name,
            "status": reg.status,
            "registered_at": reg.registered_at,
            "valid_until": reg.valid_until,
            "fee_paid": reg.fee_paid,
            "score_report_by_email": reg.score_report_by_email,
            "background_answers": dict(reg.background_answers),
        }

    @tool
    def withdraw_calapa_registration(self, registration_id: str) -> dict:
        """Withdraw a CalAPA registration before the cycle is submitted.

        Args:
            registration_id: CalAPA registration to withdraw.

        Returns:
            A withdrawal confirmation, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "RegistrationNotFound"}
        reg = self.config.calapa_registrations.get(registration_id)
        if reg is None:
            return {"error": "RegistrationNotFound"}
        if reg.status in ("Submitted", "Reported"):
            return {"error": "AlreadySubmitted"}
        if reg.status == "Expired":
            return {"error": "RegistrationExpired"}
        if reg.status == "Withdrawn":
            return {
                "registration_id": reg.registration_id,
                "cycle_number": reg.cycle_number,
                "status": "Withdrawn",
                "refunded": False,
                "refund_amount": 0.0,
            }
        if self._current_dt() > self._parse_dt(reg.valid_until):
            reg.status = "Expired"
            return {"error": "RegistrationExpired"}
        cycle = self.config.calapa_cycles[reg.cycle_number]
        reg.status = "Withdrawn"
        return {
            "registration_id": reg.registration_id,
            "cycle_number": reg.cycle_number,
            "status": "Withdrawn",
            "refunded": True,
            "refund_amount": cycle.registration_fee,
        }

    @tool
    def check_calapa_deadlines(self) -> dict:
        """Return the CalAPA submission-deadline to reporting-date table.

        Args:
            None.

        Returns:
            A dict with the program year and future windows.
        """
        now = self._current_dt()
        windows = [w for w in self.config.calapa_windows if now < self._parse_dt(w.submit_by)]
        windows.sort(key=lambda w: w.reporting_date)
        return {
            "program_year": "2026-27",
            "windows": [{"reporting_date": w.reporting_date, "submit_by": w.submit_by} for w in windows],
        }

    @tool
    def submit_calapa_cycle(self, registration_id: str, submission_window: str) -> dict:
        """Submit a registered CalAPA cycle for scoring.

        Args:
            registration_id: CalAPA registration to submit.
            submission_window: The reporting_date of the window whose submit_by deadline applies.

        Returns:
            The updated registration, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "RegistrationNotFound"}
        reg = self.config.calapa_registrations.get(registration_id)
        if reg is None:
            return {"error": "RegistrationNotFound"}
        if reg.status in ("Submitted", "Reported"):
            return {"error": "AlreadySubmitted"}
        if reg.status == "Expired":
            return {"error": "RegistrationExpired"}
        if reg.status == "Withdrawn":
            return {"error": "RegistrationNotFound"}
        if self._current_dt() > self._parse_dt(reg.valid_until):
            reg.status = "Expired"
            return {"error": "RegistrationExpired"}
        window = None
        for w in self.config.calapa_windows:
            if w.reporting_date == submission_window:
                window = w
                break
        if window is None:
            return {"error": "DeadlinePassed"}
        if self._current_dt() > self._parse_dt(window.submit_by):
            return {"error": "DeadlinePassed"}
        reg.status = "Submitted"
        reg.submitted_at = self.config.current_time
        reg.submission_deadline = window.submit_by
        reg.reporting_date = window.reporting_date
        return {
            "registration_id": reg.registration_id,
            "cycle_number": reg.cycle_number,
            "status": reg.status,
            "submitted_at": reg.submitted_at,
            "submission_deadline": reg.submission_deadline,
            "reporting_date": reg.reporting_date,
        }

    @tool
    def get_calapa_results(self, registration_id: str) -> dict:
        """Return CalAPA results for a submitted registration on or after its reporting date.

        Args:
            registration_id: CalAPA registration whose results are requested.

        Returns:
            The result object, or an error dict.
        """
        if self.config.applicant is None:
            return {"error": "RegistrationNotFound"}
        reg = self.config.calapa_registrations.get(registration_id)
        if reg is None:
            return {"error": "RegistrationNotFound"}
        if reg.status in ("Registered", "Withdrawn", "Expired"):
            return {"error": "NotYetReported"}
        if reg.status == "Submitted":
            if not reg.reporting_date or self._current_dt() < self._reporting_dt(reg.reporting_date):
                return {"error": "NotYetReported"}
            self._report_registration(reg)
        cycle = self.config.calapa_cycles[reg.cycle_number]
        return {
            "registration_id": reg.registration_id,
            "cycle_number": reg.cycle_number,
            "status": reg.status,
            "score": reg.result.score,
            "passed": reg.result.passed,
            "passing_score": cycle.passing_score,
            "rubric_count": cycle.rubric_count,
            "reported_at": reg.result.reported_at,
        }

    # ------------------------------------------------------------------
    # WebAdMIT API console tools
    # ------------------------------------------------------------------

    @tool
    def get_user_identities(self) -> dict:
        """Return the WebAdMIT user identity for the CAS cycle.

        Args:
            None.

        Returns:
            The verbatim user_identities API envelope, or a Not Found message.
        """
        if self.config.applicant is None:
            return {"message": "Not Found"}
        return {
            "href": "/api/v1/user_identities",
            "user_identities": [
                {
                    "id": 42,
                    "type": "Admissions User",
                    "association": "SOPHAS",
                    "institution": "Demo University",
                    "organization": "Demo University School of Public Health",
                    "cycle": "2026 - 2027",
                }
            ],
        }

    @tool
    def list_exports(self, user_identity_id: int) -> dict:
        """List export templates available for a WebAdMIT user identity.

        Args:
            user_identity_id: User identity ID from get_user_identities.

        Returns:
            The verbatim exports API envelope, or a Not Found message.
        """
        if user_identity_id != 42:
            return {"message": f"User identity '{user_identity_id}' not found."}
        return {
            "href": f"/api/v1/user_identities/{user_identity_id}/exports",
            "exports": [
                {
                    "id": 29897,
                    "name": "Nightly Banner Export",
                    "list_type": "all",
                    "format": "Comma-Separated Values",
                    "mime_type": "text/csv;charset=iso-8859-1",
                }
            ],
        }

    @tool
    def run_export(self, user_identity_id: int, export_id: int) -> dict:
        """Initiate background generation of an export file.

        Args:
            user_identity_id: User identity ID.
            export_id: Export template ID from list_exports.

        Returns:
            The verbatim export_files API envelope, or a Not Found message.
        """
        if user_identity_id != 42:
            return {"message": f"User identity '{user_identity_id}' not found."}
        if export_id != 29897:
            return {"message": f"Export '{export_id}' not found."}
        file_id = self._next_export_id()
        href = f"/api/v1/exports/{export_id}/export_files/{file_id}"
        export_file = ExportFile(id=file_id, href=href, export_id=export_id, status="Available", download_url=None)
        self.config.export_files[file_id] = export_file
        return {
            "export_files": {
                "id": file_id,
                "href": href,
                "export_id": export_id,
                "status": "Available",
            }
        }

    @tool
    def check_export_file(self, export_id: int, export_file_id: int) -> dict:
        """Poll an export file's status and download URL.

        Args:
            export_id: Export template ID.
            export_file_id: Export file ID from run_export.

        Returns:
            The verbatim export_files API envelope, or a Not Found message.
        """
        export_file = self.config.export_files.get(export_file_id)
        if export_file is None:
            return {"message": "Not Found"}
        response = {
            "id": export_file.id,
            "href": export_file.href,
            "export_id": export_file.export_id,
            "status": export_file.status,
        }
        if export_file.status == "Available":
            response["download_url"] = f"{export_file.href}/download"
        return {"export_files": response}


TOOL_CLASS = CredApply
