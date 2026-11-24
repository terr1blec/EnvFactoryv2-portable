"""Community Mediation Case & Session Portal.

A county Community Dispute Resolution Program's court-annexed ADR API: court and
self referrals are reviewed and accepted into mediation cases; a qualified neutral
is assigned from the Rule 114 roster; a session is booked from the six-week slot
calendar; parties exchange evidence bundles before the deadline; and any settlement
is circulated as a signature envelope and reported back to the court.
"""

from __future__ import annotations

import hashlib
import random
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (Rule 114 and program tables)
# ---------------------------------------------------------------------------

REFERRAL_SOURCES = [
    "county_district_court_civil",
    "county_district_court_family",
    "county_small_claims",
    "county_housing_court",
    "justice_of_the_peace_court",
    "probation_juvenile_services",
    "county_human_services",
    "city_attorney",
    "school_district",
    "legal_aid_referral",
    "self_referral",
    "other_agency",
]

CASE_TYPES = [
    "small_claims_consumer_debt",
    "landlord_tenant_eviction",
    "neighbor_nuisance",
    "homeowner_association",
    "condominium_dispute",
    "family_parenting_time",
    "family_property_division",
    "family_child_support",
    "elder_caregiving",
    "workplace_employment",
    "business_contract",
    "special_education",
    "foreclosure",
    "home_repair_contractor",
    "code_enforcement",
    "personal_injury_property_damage",
    "agricultural_farm",
    "interpersonal_community",
]

ADR_PROCESSES = [
    "mediation",
    "arbitration_binding",
    "arbitration_non_binding",
    "consensual_special_magistrate",
    "summary_jury_trial",
    "early_neutral_evaluation",
    "non_binding_advisory_opinion",
    "neutral_fact_finding",
    "mini_trial",
    "med_arb",
    "arb_med",
    "moderated_settlement_conference",
    "parenting_time_expediting",
    "parenting_consulting",
    "other_written_agreement",
]

DECLINE_REASONS = [
    "outside_service_area",
    "dv_screening_flag",
    "conflict_of_interest",
    "not_subject_to_adr",
    "party_unable_to_pay_no_free_service",
    "prior_mediation_same_dispute",
    "jurisdiction_outside_county",
    "duplicate_referral",
    "no_qualified_neutral_available",
    "matter_in_litigation_stay",
    "party_declined_services",
]

ROSTER_CATEGORIES = [
    "civil_facilitative_hybrid",
    "civil_adjudicative_evaluative",
    "family_facilitative_hybrid",
    "family_hybrid_parenting_time_expeditor",
    "family_hybrid_parenting_consultant",
    "family_evaluative_hybrid_sene",
    "family_evaluative_hybrid_fene",
    "family_evaluative_hybrid_msc",
    "family_adjudicative",
    "cdrp_organization",
]

COUNTIES = [
    "Hennepin",
    "Ramsey",
    "Dakota",
    "Anoka",
    "Washington",
    "Scott",
    "Carver",
    "Wright",
    "Stearns",
    "Olmsted",
    "St. Louis",
    "Blue Earth",
    "Clay",
    "Rice",
    "Nobles",
]

LANGUAGES = ["en", "es", "so", "hmn", "vi", "ru", "ar", "fr", "am", "om", "zh", "ko", "sw", "asl"]

FEE_SCALE_TIERS = ["tier_0_waiver", "tier_25", "tier_50", "tier_75", "tier_100", "tier_court_ordered"]

DOCUMENT_TYPES = [
    "photograph",
    "video_recording",
    "audio_recording",
    "invoice",
    "receipt",
    "lease_agreement",
    "contract",
    "text_message_thread",
    "email_thread",
    "police_report",
    "repair_estimate",
    "medical_record",
    "bank_statement",
    "affidavit",
    "inspection_report",
    "correspondence",
]

CONTENT_TYPES = [
    "application/pdf",
    "image/jpeg",
    "image/png",
    "audio/mpeg",
    "video/mp4",
    "text/plain",
]

DEADLINE_TYPES = [
    "referral_response",
    "party_confirmation",
    "evidence_exchange",
    "session_completion",
    "settlement_signature",
    "mediation_report_to_court",
    "neutral_fee_payment",
    "file_settlement_with_court",
]

SESSION_MODES = ["in_person", "video", "phone", "hybrid"]
SESSION_OUTCOMES = ["settled", "partially_settled", "impasse", "not_held", "withdrawn", "rescheduled"]
SESSION_STATUSES = ["proposed", "held_open", "confirmed", "completed", "cancelled", "rescheduled", "no_show"]
ENVELOPE_STATUSES = [
    "created",
    "sent",
    "delivered",
    "signed",
    "completed",
    "declined",
    "correct",
    "deleted",
    "template",
    "timedout",
    "voided",
]
CASE_DISPOSITIONS = ["Open", "Closed", "Incomplete Intake", "Pending", "Rejected", "Prescreen"]
CASE_STATUSES = [
    "intake",
    "awaiting_party_response",
    "scheduled",
    "in_session",
    "settled",
    "impasse",
    "withdrawn",
    "closed",
]
REFERRAL_STATUSES = ["received", "under_review", "accepted", "declined"]
FILING_TYPES = ["intake_survey", "statement_of_position", "response"]
FILING_STATUSES = ["draft", "submitted", "accepted_with_defects", "rejected"]
PARTY_ROLES = ["requesting_party", "responding_party", "counsel", "third_party"]
PARTICIPATION_STATUSES = ["invited", "responded", "confirmed", "declined", "no_show"]
UPLOAD_STATUSES = ["pending", "verified", "rejected"]
BUNDLE_STATUSES = ["open", "locked", "exchanging", "exchanged"]
DEADLINE_STATUSES = ["pending", "met", "missed", "extended", "waived"]
ROSTER_STATUSES = ["active", "suspended_license", "expired_ce", "removed", "pending"]
APPOINTMENT_TYPES = ["agreed_by_parties", "court_appointed"]
SIGNER_ROLES = ["signer", "cc", "in_person_signer"]
REMOVAL_GROUNDS = ["as_of_right", "motion_showing_prejudice"]

MAX_UPLOAD_BYTES = 26214400
WINDOW_DAYS = 42
CONFIDENTIALITY_NOTICE = (
    "Statements made in mediation are confidential and inadmissible as provided by "
    "Minn. Gen. R. Prac. 114.07-114.08."
)

_DEADLINE_SOURCES = {
    "referral_response": "N.D. Ill. L. ADR R. 16.3 / Minn. Gen. R. Prac. 114.04(b)",
    "party_confirmation": "Community mediation program standard (10 days from acceptance)",
    "evidence_exchange": "Minn. Gen. R. Prac. 114.09(b)(2)(i)",
    "session_completion": "Cook County Law Division Mediation (8 weeks from referral order)",
    "settlement_signature": "Docusign envelope expiration",
    "mediation_report_to_court": "Minn. Gen. R. Prac. 114.05 / 114.10(d)",
    "neutral_fee_payment": "Minn. Gen. R. Prac. 114.11",
    "file_settlement_with_court": "Minn. Gen. R. Prac. 114.05",
}


# ---------------------------------------------------------------------------
# Time and id helpers
# ---------------------------------------------------------------------------

class _Missing:
    """Sentinel used when diffing two authoring states."""


_MISSING = _Missing()


def _parse_dt(value: str) -> datetime:
    """Parse an ISO-8601 datetime, tolerating a trailing Z."""
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _fmt_dt(value: datetime) -> str:
    """Render a datetime as an ISO-8601 string in UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _parse_date(value: str) -> date:
    """Parse an ISO date, accepting a full datetime string as well."""
    text = str(value).strip()
    if "T" in text:
        return _parse_dt(text).date()
    return date.fromisoformat(text)


def _end_of_day(value: datetime) -> datetime:
    """Return the same instant with the clock set to 23:59:59."""
    return value.replace(hour=23, minute=59, second=59, microsecond=0)


def _end_of_day_date(value: date) -> str:
    """Render a date as an end-of-day ISO string."""
    return _fmt_dt(datetime.combine(value, time(23, 59, 59), timezone.utc))


def _det_uuid(seed: str) -> str:
    """Derive a stable UUID-shaped identifier from a seed string."""
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return f"{digest[0:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"


def _slug(value: str) -> str:
    """Lowercase alphanumeric slug used for derived contact addresses."""
    return "".join(ch for ch in str(value).lower() if ch.isalnum())


def _split_name(full_name: str):
    """Split a display name into (first, last)."""
    tokens = [t for t in str(full_name).split() if t]
    if not tokens:
        return full_name, ""
    if len(tokens) == 1:
        return tokens[0], tokens[0]
    return tokens[0], " ".join(tokens[1:])


# ---------------------------------------------------------------------------
# Nested value objects
# ---------------------------------------------------------------------------

class CourtReference(BaseModel):
    """Organization reference for a referring court."""

    court_id: int = Field(default=0, ge=0, description="Numeric organization identifier")
    court_uuid: str = Field(default="", description="Organization uuid")
    court_name: str = Field(default="", description="Organization display name")


class UserReference(BaseModel):
    """User reference (LegalServer user shape)."""

    user_id: str = Field(default="", description="User identifier")
    user_uuid: str = Field(default="", description="User uuid")
    user_name: str = Field(default="", description="User display name")


class SurveyAnswer(BaseModel):
    """A single intake-survey answer."""

    question_code: str = Field(default="", description="One of the 16 intake question codes")
    question_text: str = Field(default="", description="Prompt copied from the reference table")
    answer: str = Field(default="", description="Party-supplied answer")
    answer_scale: Optional[int] = Field(default=None, description="Numeric scale answer when applicable")


class Survey(BaseModel):
    """The intake survey filed with a filing."""

    survey_id: str = Field(default="", description="Survey identifier in the form SRV-NNNNNN")
    completed_at: str = Field(default="", description="When the survey was completed")
    answers: List[SurveyAnswer] = Field(default_factory=list, description="Validated answers")


class SettlementTerm(BaseModel):
    """A single obligation in the mediated agreement."""

    term_no: int = Field(default=1, ge=1, description="Sequential term number")
    obligation: str = Field(default="", description="What the responsible party must do")
    responsible_party_id: str = Field(default="", description="Party bound by the term")
    due_date: Optional[str] = Field(default=None, description="ISO date the term is due")
    amount_cents: int = Field(default=0, ge=0, description="Monetary amount in cents")


class Signature(BaseModel):
    """Per-recipient envelope status."""

    recipient_id: str = Field(default="", description="Docusign recipient id")
    party_id: str = Field(default="", description="Party on the case")
    role: str = Field(default="signer", description="signer, cc or in_person_signer")
    status: str = Field(default="sent", description="Recipient status")
    signed_at: Optional[str] = Field(default=None, description="When the recipient signed")
    ip_address: Optional[str] = Field(default=None, description="Signing IP address")


class Attendance(BaseModel):
    """One party's attendance at a session."""

    party_id: str = Field(default="", description="Party on the case")
    attended: Optional[str] = Field(default=None, description="attended, late or no_show")
    joined_at: Optional[str] = Field(default=None, description="When the party joined")


class SurveyQuestion(BaseModel):
    """Internal reference row for one intake-survey question."""

    question_code: str = Field(default="", description="One of the 16 codes")
    question_text: str = Field(default="", description="Prompt shown to the party")
    answer_type: str = Field(default="text", description="text, number, boolean or scale")


# ---------------------------------------------------------------------------
# Entity models
# ---------------------------------------------------------------------------

class Referral(BaseModel):
    """A court's or agency's request that the center mediate a dispute."""

    referral_id: str = Field(default="", pattern=r"^REF-\d{4}-\d{5}$", description="Referral number REF-YYYY-NNNNN")
    source: str = Field(default="county_district_court_civil", description="One of referral_source")
    referring_court: CourtReference = Field(default_factory=CourtReference, description="Referring organization")
    court_case_number: str = Field(default="", description="Docket/cause number")
    case_caption: str = Field(default="", description="Case style")
    case_type: str = Field(default="", description="One of case_type")
    ordered_process: str = Field(default="mediation", description="One of adr_process")
    order_date: str = Field(default="", description="ISO date of the Order of Referral")
    referral_received_at: str = Field(default="", description="When the center received the referral")
    response_due_at: str = Field(default="", description="Derived: referral_received_at plus 14 days")
    process_completion_due_at: str = Field(default="", description="Derived: order_date plus 56 days")
    referring_judge: str = Field(default="", description="Signing judicial officer")
    local_rule_citation: str = Field(default="Minn. Gen. R. Prac. 114.04(b)", description="Controlling local rule")
    inability_to_pay: bool = Field(default=False, description="Rule 114.01(c) fee-waiver flag")
    county: str = Field(default="", description="Program county of the referring court")
    status: str = Field(default="received", description="received, under_review, accepted or declined")
    decline_reason: Optional[str] = Field(default=None, description="One of decline_reason; null while unresolved")
    decline_note: Optional[str] = Field(default=None, description="Free-text note recorded on decline")
    external_id: Optional[str] = Field(default=None, description="Third-party alignment key")


class Case(BaseModel):
    """The center's own mediation matter."""

    case_id: str = Field(default="", description="Internal uuid primary key")
    case_number: str = Field(default="", pattern=r"^CMC-\d{4}-\d{4}$", description="Case file number CMC-YYYY-NNNN")
    referral_id: str = Field(default="", description="Originating referral")
    case_disposition: str = Field(default="Open", description="LegalServer disposition")
    status: str = Field(default="intake", description="Portal lifecycle status")
    case_type: str = Field(default="", description="Copied from the referral")
    county: str = Field(default="", description="Service county")
    program: str = Field(default="community_mediation", description="Program code")
    assigned_mediator_id: Optional[str] = Field(default=None, description="Assigned neutral; null until assigned")
    next_session_id: Optional[str] = Field(default=None, description="Convenience pointer to the current session")
    assigned_coordinator: Optional[str] = Field(default=None, description="Coordinator user name")
    appointment_type: Optional[str] = Field(default=None, description="agreed_by_parties or court_appointed")
    order_of_appointment_url: Optional[str] = Field(default=None, description="Link to the appointment order")
    mediator_assigned_at: Optional[str] = Field(default=None, description="When the neutral was bound")
    removal_count: int = Field(default=0, ge=0, description="Number of neutral removals exercised")
    prev_removal_at: Optional[str] = Field(default=None, description="When the last removal occurred")
    dv_screening: str = Field(default="cleared", description="cleared, flagged or screened_out")
    fee_scale_tier: str = Field(default="tier_100", description="Sliding-scale band")
    fee_per_party_per_session_cents: int = Field(default=0, ge=0, description="Fee assessed per party per session")
    fee_waived: bool = Field(default=False, description="Rule 114.01(c) waiver")
    language: str = Field(default="en", description="Proceeding language")
    accommodations: List[str] = Field(default_factory=list, description="Interpreter/accessibility needs")
    confidentiality_notice: str = Field(default=CONFIDENTIALITY_NOTICE, description="Read-only notice from Rules 114.07-114.08")
    opened_at: str = Field(default="", description="When the case was opened")
    closed_at: Optional[str] = Field(default=None, description="When the disposition closed the case")
    closed_by: Optional[UserReference] = Field(default=None, description="Closer reference; null until closed")
    external_id: Optional[str] = Field(default=None, description="Third-party alignment key")


class Party(BaseModel):
    """One side of the dispute."""

    party_id: str = Field(default="", pattern=r"^PTY-\d{6}$", description="Party identifier PTY-NNNNNN")
    case_id: str = Field(default="", description="FK to the case")
    role: str = Field(default="requesting_party", description="requesting_party, responding_party, counsel or third_party")
    full_name: str = Field(default="", description="Display name")
    first: str = Field(default="", description="Given name")
    last: str = Field(default="", description="Family name")
    is_represented: bool = Field(default=False, description="Whether counsel appears")
    counsel_name: Optional[str] = Field(default=None, description="Counsel display name")
    counsel_bar_number: Optional[str] = Field(default=None, description="Counsel bar number")
    email: str = Field(default="", description="Contact email")
    phone: str = Field(default="", description="Contact phone")
    phone_safe: bool = Field(default=True, description="Privacy flag mirroring LegalServer phone_safe")
    preferred_contact: str = Field(default="email", description="email, phone or sms")
    participation_status: str = Field(default="invited", description="invited, responded, confirmed, declined or no_show")
    has_settlement_authority: bool = Field(default=True, description="Rule 114.06(d) settlement authority")
    inability_to_pay: bool = Field(default=False, description="Fee-waiver input")
    external_id: Optional[str] = Field(default=None, description="Third-party alignment key")


class Filing(BaseModel):
    """A party's submission to the case."""

    filing_id: str = Field(default="", pattern=r"^FIL-\d{6}$", description="Filing identifier FIL-NNNNNN")
    case_id: str = Field(default="", description="FK to the case")
    party_id: str = Field(default="", description="FK to the filing party")
    filing_type: str = Field(default="statement_of_position", description="One of filing_type")
    title: str = Field(default="", description="Filing title (max 200 chars)")
    body_text: str = Field(default="", description="Narrative (max 20000 chars)")
    survey: Optional[Survey] = Field(default=None, description="Intake survey, when filed")
    exhibit_ids: List[str] = Field(default_factory=list, description="Exhibits auto-linked at creation")
    status: str = Field(default="submitted", description="draft, submitted, accepted_with_defects or rejected")
    defects: List[str] = Field(default_factory=list, description="Defect reasons")
    submitted_at: str = Field(default="", description="When the filing was submitted")
    hash: str = Field(default="", description="sha256 tamper-evidence digest")


class Exhibit(BaseModel):
    """A single piece of confidential evidence in a party's bundle."""

    exhibit_id: str = Field(default="", pattern=r"^EXH-\d{6}$", description="Exhibit identifier EXH-NNNNNN")
    case_id: str = Field(default="", description="FK to the case")
    party_id: str = Field(default="", description="FK to the submitting party")
    bundle_id: str = Field(default="", description="FK to the party's evidence bundle")
    exhibit_label: Optional[str] = Field(default=None, description="Label A-N / R-N assigned at registration")
    title: str = Field(default="", description="Exhibit title (max 200 chars)")
    document_type: str = Field(default="other", description="One of the 16 document_type categories")
    file_name: str = Field(default="", description="Uploaded object file name")
    content_type: str = Field(default="application/pdf", description="One of the accepted content types")
    size_bytes: int = Field(default=1, ge=1, le=26214400, description="Object size, 1 to 26214400 bytes")
    page_count: int = Field(default=1, ge=1, description="Page count, at least 1")
    checksum_sha256: str = Field(default="", description="64 hex character sha256 digest")
    storage_key: str = Field(default="", description="Read-only opaque object key")
    upload_status: str = Field(default="pending", description="pending, verified or rejected")
    uploaded_at: Optional[str] = Field(default=None, description="Timestamp confirmed at verification")
    late_upload: bool = Field(default=False, description="Derived: uploaded after the exchange deadline")
    exchanged_at: Optional[str] = Field(default=None, description="Set when the bundle exchange completes")
    admitted: bool = Field(default=True, description="Whether the exhibit is admitted")
    created_at: str = Field(default="", description="When the pending row was reserved")
    upload_expires_at: Optional[str] = Field(default=None, description="Presigned URL expiry")


class EvidenceBundle(BaseModel):
    """The bundle one party must exchange by the evidence deadline."""

    bundle_id: str = Field(default="", pattern=r"^BND-\d{6}$", description="Bundle identifier BND-NNNNNN")
    case_id: str = Field(default="", description="FK to the case")
    party_id: str = Field(default="", description="FK to the owning party")
    deadline_id: Optional[str] = Field(default=None, description="FK to the governing evidence_exchange deadline")
    status: str = Field(default="open", description="open, locked, exchanging or exchanged")
    exhibit_count: int = Field(default=0, ge=0, description="Verified exhibits in the bundle")
    total_pages: int = Field(default=0, ge=0, description="Page sum of verified exhibits")
    total_bytes: int = Field(default=0, ge=0, description="Byte sum of verified exhibits")
    submitted_at: Optional[str] = Field(default=None, description="When the party marked the bundle complete")
    exchanged_at: Optional[str] = Field(default=None, description="Set by mark_bundle_exchanged")
    served_on: List[str] = Field(default_factory=list, description="Counterparty party_ids served")
    receipt_confirmed: bool = Field(default=False, description="Whether service was receipted")


class Deadline(BaseModel):
    """A tracked due date on a case."""

    deadline_id: str = Field(default="", pattern=r"^DDL-\d{6}$", description="Deadline identifier DDL-NNNNNN")
    case_id: str = Field(default="", description="FK to the case")
    deadline_type: str = Field(default="", description="One of the 8 deadline_type values")
    due_at: str = Field(default="", description="Effective due date/time")
    status: str = Field(default="pending", description="pending, met, missed, extended or waived")
    source: str = Field(default="", description="Rule or order citation for the date")
    extension_count: int = Field(default=0, ge=0, le=2, description="Number of extensions granted, 0 to 2")
    extended_to: Optional[str] = Field(default=None, description="New due date after an extension")
    external_id: Optional[str] = Field(default=None, description="Third-party alignment key")


class Mediator(BaseModel):
    """A qualified neutral on the Rule 114 roster."""

    mediator_id: str = Field(default="", pattern=r"^MED-\d{5}$", description="Mediator identifier MED-NNNNN")
    full_name: str = Field(default="", description="Display name")
    first: str = Field(default="", description="Given name")
    last: str = Field(default="", description="Family name")
    roster_category: str = Field(default="civil_facilitative_hybrid", description="Rule 114.12 subd. 2(a) category")
    roster_status: str = Field(default="active", description="active, suspended_license, expired_ce, removed or pending")
    roster_expires_at: str = Field(default="", description="Roster expiration date")
    classroom_training_hours: float = Field(default=0.0, ge=0.0, description="Classroom training hours")
    experiential_hours: float = Field(default=0.0, ge=0.0, description="Experiential training hours")
    ce_hours_completed: float = Field(default=0.0, ge=0.0, description="Continuing-education hours completed")
    ce_period_end: str = Field(default="", description="End of the current CE period")
    service_counties: List[str] = Field(default_factory=list, description="Counties served")
    languages: List[str] = Field(default_factory=lambda: ["en"], description="Languages spoken")
    subject_matter: List[str] = Field(default_factory=list, description="Accepted case_type values")
    years_of_experience: float = Field(default=0.0, ge=0.0, description="Years of practice")
    licensed_professional: bool = Field(default=False, description="Whether the neutral holds a professional license")
    license_type: Optional[str] = Field(default=None, description="License category")
    bar_number: Optional[str] = Field(default=None, description="Bar number when licensed")
    session_rate_cents: int = Field(default=0, ge=0, description="Per-session rate under Rule 114.11(a)")
    hourly_rate_cents: int = Field(default=0, ge=0, description="Hourly rate under Rule 114.11(a)")
    accepts_court_appointments: bool = Field(default=True, description="Accepts court appointments")
    accepts_community_cases: bool = Field(default=True, description="Accepts community cases")
    sliding_scale_available: bool = Field(default=False, description="Whether a sliding scale is offered")
    is_cdrp_staff: bool = Field(default=False, description="Rule 114.12 subd. 3(b) CDRP roster entry")
    recused_case_ids: List[str] = Field(default_factory=list, description="Cases the neutral is conflicted out of")
    insurance_carrier: str = Field(default="", description="Professional liability carrier")
    insurance_expires_at: str = Field(default="", description="Insurance expiration date")
    bio: str = Field(default="", description="Neutral biography (max 2000 chars)")
    photo_url: str = Field(default="", description="Headshot URL")


class Session(BaseModel):
    """A booked mediation session."""

    session_id: str = Field(default="", pattern=r"^SES-\d{6}$", description="Session identifier SES-NNNNNN")
    case_id: str = Field(default="", description="FK to the case")
    mediator_id: str = Field(default="", description="FK to the assigned neutral")
    slot_id: str = Field(default="", description="FK to the calendar slot booked")
    starts_at: str = Field(default="", description="Session start")
    ends_at: str = Field(default="", description="Session end")
    duration_minutes: int = Field(default=120, ge=60, le=480, description="Session duration, 60 to 480 minutes")
    mode: str = Field(default="in_person", description="in_person, video, phone or hybrid")
    location: str = Field(default="", description="Room or join URL")
    status: str = Field(default="confirmed", description="proposed, held_open, confirmed, completed, cancelled, rescheduled or no_show")
    attendance: List[Attendance] = Field(default_factory=list, description="Per-party attendance record")
    outcome: Optional[str] = Field(default=None, description="Session outcome; null until completed")
    outcome_summary: Optional[str] = Field(default=None, description="Reportable statement, no mediator comment")
    caucus_used: bool = Field(default=False, description="Whether caucus was used")
    interpreter_language: Optional[str] = Field(default=None, description="Interpreter language")
    fee_assessed_cents: int = Field(default=0, ge=0, description="Session fee assessed")
    additional_session_needed: bool = Field(default=False, description="Whether a further session was requested")
    created_at: str = Field(default="", description="When the session was booked")


class Slot(BaseModel):
    """A unit of mediator availability in the six-week calendar."""

    slot_id: str = Field(default="", pattern=r"^SLT-\d{7}$", description="Slot identifier SLT-NNNNNNN")
    mediator_id: str = Field(default="", description="FK to the owning neutral")
    starts_at: str = Field(default="", description="Slot start within the six-week window")
    ends_at: str = Field(default="", description="Slot end within the six-week window")
    duration_minutes: int = Field(default=120, ge=60, le=240, description="Slot duration, 60 to 240 minutes")
    mode: str = Field(default="in_person", description="in_person, video, phone or hybrid")
    room: str = Field(default="", description="Room or link label")
    status: str = Field(default="available", description="available, held, booked or blocked")
    hold_token: Optional[str] = Field(default=None, description="Present only while held")
    hold_expires_at: Optional[str] = Field(default=None, description="Hold TTL expiry")
    held_for_case_id: Optional[str] = Field(default=None, description="Case the hold belongs to")
    series_id: Optional[str] = Field(default=None, description="Recurring-availability group")


class Settlement(BaseModel):
    """The mediated agreement, circulated as a signature envelope."""

    settlement_id: str = Field(default="", pattern=r"^STL-\d{6}$", description="Settlement identifier STL-NNNNNN")
    case_id: str = Field(default="", description="FK to the case")
    session_id: str = Field(default="", description="FK to the settled session")
    title: str = Field(default="Mediation Agreement", description="Agreement title")
    version: int = Field(default=1, ge=1, description="Agreement version")
    terms: List[SettlementTerm] = Field(default_factory=list, description="Agreement terms")
    drafted_by: str = Field(default="parties", description="mediator, parties or joint")
    envelope_id: Optional[str] = Field(default=None, description="Docusign envelope GUID")
    status: str = Field(default="draft", description="Docusign envelope status code")
    sent_at: Optional[str] = Field(default=None, description="When the envelope was sent")
    completed_at: Optional[str] = Field(default=None, description="When all signers completed")
    signatures: List[Signature] = Field(default_factory=list, description="Per-recipient envelope status")
    report_to_court: bool = Field(default=True, description="Rule 114.05 prompt-notice flag")
    filed_with_court_at: Optional[str] = Field(default=None, description="When the agreement was filed with the court")
    document_url: Optional[str] = Field(default=None, description="Rendered agreement document")
    envelope_expires_at: Optional[str] = Field(default=None, description="Envelope expiration timestamp")


# ---------------------------------------------------------------------------
# Seed fixtures
# ---------------------------------------------------------------------------

def _seed_survey_questions() -> Dict[str, SurveyQuestion]:
    """Build the 16-row intake survey question reference table."""
    rows = [
        ("DISPUTE_SUMMARY", "Summarize the dispute.", "text"),
        ("DESIRED_OUTCOME", "What outcome do you want?", "text"),
        ("RELATIONSHIP_TO_PARTY", "How are you related to the other party?", "text"),
        ("DISPUTE_DURATION", "How long has the dispute lasted?", "text"),
        ("PRIOR_CONTACT", "Describe prior contact with the other party.", "text"),
        ("SAFETY_CONCERNS", "Do you have any safety concerns?", "boolean"),
        ("DV_HISTORY", "Is there a history of domestic violence?", "boolean"),
        ("SUBSTANCE_ABUSE_CONCERN", "Is substance abuse a concern?", "boolean"),
        ("POWER_IMBALANCE", "Rate the power balance between the parties.", "scale"),
        ("PROPERTY_AT_ISSUE", "What property is at issue?", "text"),
        ("AMOUNT_IN_CONTROVERSY", "Amount in controversy.", "number"),
        ("WITNESSES", "List any witnesses.", "text"),
        ("PRIOR_MEDIATION", "Has this dispute been mediated before?", "boolean"),
        ("ATTORNEY_REPRESENTED", "Are you represented by an attorney?", "boolean"),
        ("INTERPRETER_NEEDED", "Do you need an interpreter?", "boolean"),
        ("ACCESSIBILITY_NEEDED", "Do you need accessibility accommodations?", "boolean"),
    ]
    return {
        code: SurveyQuestion(question_code=code, question_text=text, answer_type=atype)
        for code, text, atype in rows
    }


def _seed_referrals() -> Dict[str, Referral]:
    """Build the referral queue awaiting review."""
    rows = [
        dict(
            referral_id="REF-2026-01184",
            source="county_district_court_civil",
            referring_court=CourtReference(
                court_id=11,
                court_uuid=_det_uuid("court-11"),
                court_name="Hennepin County District Court - Civil Division",
            ),
            court_case_number="27-CV-26-4412",
            case_caption="Nguyen v. Brightwater Property LLC",
            case_type="landlord_tenant_eviction",
            ordered_process="mediation",
            order_date="2026-02-09",
            referral_received_at="2026-02-11T09:14:00+00:00",
            response_due_at="2026-02-25T23:59:59+00:00",
            process_completion_due_at="2026-04-06T23:59:59+00:00",
            referring_judge="Hon. A. Lindqvist",
            local_rule_citation="Minn. Gen. R. Prac. 114.04(b)",
            inability_to_pay=False,
            county="Hennepin",
            status="received",
            external_id="LS-MATTER-88231",
        ),
        dict(
            referral_id="REF-2026-01185",
            source="county_small_claims",
            referring_court=CourtReference(
                court_id=12,
                court_uuid=_det_uuid("court-12"),
                court_name="Ramsey County Small Claims Court",
            ),
            court_case_number="62-SC-26-0311",
            case_caption="Okafor v. Summit Auto Repair",
            case_type="small_claims_consumer_debt",
            ordered_process="mediation",
            order_date="2026-02-05",
            referral_received_at="2026-02-06T15:20:00+00:00",
            response_due_at="2026-02-20T23:59:59+00:00",
            process_completion_due_at="2026-04-02T23:59:59+00:00",
            referring_judge="Hon. R. Pettigrew",
            local_rule_citation="Minn. Gen. R. Prac. 114.04(b)",
            inability_to_pay=True,
            county="Ramsey",
            status="received",
            external_id="LS-MATTER-88302",
        ),
        dict(
            referral_id="REF-2026-01186",
            source="county_district_court_family",
            referring_court=CourtReference(
                court_id=13,
                court_uuid=_det_uuid("court-13"),
                court_name="Dakota County District Court - Family Division",
            ),
            court_case_number="19-FA-26-0771",
            case_caption="Alvarez v. Petrov",
            case_type="family_parenting_time",
            ordered_process="mediation",
            order_date="2026-02-01",
            referral_received_at="2026-02-03T08:30:00+00:00",
            response_due_at="2026-02-17T23:59:59+00:00",
            process_completion_due_at="2026-03-29T23:59:59+00:00",
            referring_judge="Hon. M. Osei",
            local_rule_citation="Minn. Gen. R. Prac. 114.04(b)",
            inability_to_pay=False,
            county="Dakota",
            status="received",
            external_id=None,
        ),
        dict(
            referral_id="REF-2026-01187",
            source="self_referral",
            referring_court=CourtReference(
                court_id=0,
                court_uuid=_det_uuid("court-0"),
                court_name="Self-referred party",
            ),
            court_case_number="N/A",
            case_caption="Bakken v. Lindgren",
            case_type="neighbor_nuisance",
            ordered_process="mediation",
            order_date="2026-02-07",
            referral_received_at="2026-02-08T11:45:00+00:00",
            response_due_at="2026-02-22T23:59:59+00:00",
            process_completion_due_at="2026-04-04T23:59:59+00:00",
            referring_judge="",
            local_rule_citation="Minn. Gen. R. Prac. 114.04(b)",
            inability_to_pay=False,
            county="Hennepin",
            status="under_review",
            external_id=None,
        ),
    ]
    return {row["referral_id"]: Referral(**row) for row in rows}


def _seed_mediators() -> Dict[str, Mediator]:
    """Build the qualified-neutral roster."""
    rows = [
        dict(
            mediator_id="MED-00193",
            full_name="Dana Whitfield",
            first="Dana",
            last="Whitfield",
            roster_category="civil_facilitative_hybrid",
            roster_status="active",
            roster_expires_at="2027-06-30",
            classroom_training_hours=32.0,
            experiential_hours=14.0,
            ce_hours_completed=18.0,
            ce_period_end="2026-12-31",
            service_counties=["Hennepin", "Ramsey"],
            languages=["en", "es"],
            subject_matter=["landlord_tenant_eviction", "neighbor_nuisance", "small_claims_consumer_debt"],
            years_of_experience=9.0,
            licensed_professional=True,
            license_type="attorney",
            bar_number="MN-0391842",
            session_rate_cents=6000,
            hourly_rate_cents=24000,
            accepts_court_appointments=True,
            accepts_community_cases=True,
            sliding_scale_available=True,
            is_cdrp_staff=False,
            recused_case_ids=[],
            insurance_carrier="Mutual Assurance",
            insurance_expires_at="2026-09-01",
            bio="Civil facilitative hybrid neutral focusing on housing and neighborhood disputes.",
            photo_url="https://cmc.example.gov/mediators/MED-00193.jpg",
        ),
        dict(
            mediator_id="MED-00194",
            full_name="Aaron Fields",
            first="Aaron",
            last="Fields",
            roster_category="civil_adjudicative_evaluative",
            roster_status="active",
            roster_expires_at="2027-03-31",
            classroom_training_hours=8.0,
            experiential_hours=20.0,
            ce_hours_completed=12.0,
            ce_period_end="2027-01-31",
            service_counties=["Hennepin", "Anoka"],
            languages=["en"],
            subject_matter=["business_contract", "home_repair_contractor", "agricultural_farm"],
            years_of_experience=12.0,
            licensed_professional=True,
            license_type="attorney",
            bar_number="MN-0301774",
            session_rate_cents=9000,
            hourly_rate_cents=30000,
            accepts_court_appointments=True,
            accepts_community_cases=True,
            sliding_scale_available=False,
            is_cdrp_staff=False,
            recused_case_ids=[],
            insurance_carrier="Northwind Casualty",
            insurance_expires_at="2026-11-15",
            bio="Adjudicative evaluative neutral for commercial and contractor matters.",
            photo_url="https://cmc.example.gov/mediators/MED-00194.jpg",
        ),
        dict(
            mediator_id="MED-00195",
            full_name="Sofia Mendez",
            first="Sofia",
            last="Mendez",
            roster_category="family_facilitative_hybrid",
            roster_status="active",
            roster_expires_at="2027-08-31",
            classroom_training_hours=42.0,
            experiential_hours=18.0,
            ce_hours_completed=20.0,
            ce_period_end="2026-10-31",
            service_counties=["Dakota", "Scott", "Hennepin"],
            languages=["en", "es"],
            subject_matter=["family_parenting_time", "family_property_division", "family_child_support"],
            years_of_experience=8.0,
            licensed_professional=True,
            license_type="attorney",
            bar_number="MN-0381200",
            session_rate_cents=7500,
            hourly_rate_cents=25000,
            accepts_court_appointments=True,
            accepts_community_cases=True,
            sliding_scale_available=True,
            is_cdrp_staff=False,
            recused_case_ids=[],
            insurance_carrier="Mutual Assurance",
            insurance_expires_at="2026-12-01",
            bio="Family facilitative hybrid neutral certified in parenting-time mediation.",
            photo_url="https://cmc.example.gov/mediators/MED-00195.jpg",
        ),
        dict(
            mediator_id="MED-00196",
            full_name="Grace Larsen",
            first="Grace",
            last="Larsen",
            roster_category="family_evaluative_hybrid_sene",
            roster_status="suspended_license",
            roster_expires_at="2027-01-31",
            classroom_training_hours=40.0,
            experiential_hours=30.0,
            ce_hours_completed=18.0,
            ce_period_end="2026-09-30",
            service_counties=["Hennepin"],
            languages=["en"],
            subject_matter=["family_child_support"],
            years_of_experience=15.0,
            licensed_professional=True,
            license_type="attorney",
            bar_number="MN-0219987",
            session_rate_cents=10000,
            hourly_rate_cents=32000,
            accepts_court_appointments=False,
            accepts_community_cases=False,
            sliding_scale_available=False,
            is_cdrp_staff=False,
            recused_case_ids=[],
            insurance_carrier="Lakeview Indemnity",
            insurance_expires_at="2026-07-01",
            bio="Special evaluative neutral; roster standing currently suspended.",
            photo_url="https://cmc.example.gov/mediators/MED-00196.jpg",
        ),
        dict(
            mediator_id="MED-00197",
            full_name="Kenji Tanaka",
            first="Kenji",
            last="Tanaka",
            roster_category="civil_facilitative_hybrid",
            roster_status="active",
            roster_expires_at="2028-02-28",
            classroom_training_hours=34.0,
            experiential_hours=10.0,
            ce_hours_completed=18.0,
            ce_period_end="2027-05-31",
            service_counties=["Ramsey", "Washington"],
            languages=["en", "hmn"],
            subject_matter=["small_claims_consumer_debt", "landlord_tenant_eviction", "interpersonal_community"],
            years_of_experience=5.0,
            licensed_professional=False,
            license_type=None,
            bar_number=None,
            session_rate_cents=5000,
            hourly_rate_cents=20000,
            accepts_court_appointments=True,
            accepts_community_cases=True,
            sliding_scale_available=True,
            is_cdrp_staff=False,
            recused_case_ids=[],
            insurance_carrier="Mutual Assurance",
            insurance_expires_at="2027-01-15",
            bio="Community civil neutral serving Ramsey and Washington counties.",
            photo_url="https://cmc.example.gov/mediators/MED-00197.jpg",
        ),
        dict(
            mediator_id="MED-00198",
            full_name="Priya Raman",
            first="Priya",
            last="Raman",
            roster_category="civil_facilitative_hybrid",
            roster_status="expired_ce",
            roster_expires_at="2026-06-30",
            classroom_training_hours=30.0,
            experiential_hours=12.0,
            ce_hours_completed=6.0,
            ce_period_end="2026-02-01",
            service_counties=["Hennepin"],
            languages=["en", "vi"],
            subject_matter=["neighbor_nuisance", "condominium_dispute"],
            years_of_experience=7.0,
            licensed_professional=False,
            license_type=None,
            bar_number=None,
            session_rate_cents=6000,
            hourly_rate_cents=22000,
            accepts_court_appointments=True,
            accepts_community_cases=True,
            sliding_scale_available=False,
            is_cdrp_staff=False,
            recused_case_ids=[],
            insurance_carrier="Northwind Casualty",
            insurance_expires_at="2026-10-01",
            bio="Civil neutral whose continuing-education period has lapsed.",
            photo_url="https://cmc.example.gov/mediators/MED-00198.jpg",
        ),
    ]
    return {row["mediator_id"]: Mediator(**row) for row in rows}


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------

class CommunityMediationState(BaseModel):
    """Complete state of the community mediation portal."""

    current_time: str = Field(default="2026-02-12T10:00:00+00:00", description="Current time as an ISO-8601 string")
    referrals: Dict[str, Referral] = Field(default_factory=_seed_referrals, description="Referrals keyed by referral_id")
    mediators: Dict[str, Mediator] = Field(default_factory=_seed_mediators, description="Roster keyed by mediator_id")
    survey_questions: Dict[str, SurveyQuestion] = Field(
        default_factory=_seed_survey_questions, description="Intake survey question reference table"
    )
    cases: Dict[str, Case] = Field(default_factory=dict, description="Cases keyed by case_id")
    parties: Dict[str, Party] = Field(default_factory=dict, description="Parties keyed by party_id")
    filings: Dict[str, Filing] = Field(default_factory=dict, description="Filings keyed by filing_id")
    exhibits: Dict[str, Exhibit] = Field(default_factory=dict, description="Exhibits keyed by exhibit_id")
    bundles: Dict[str, EvidenceBundle] = Field(default_factory=dict, description="Evidence bundles keyed by bundle_id")
    deadlines: Dict[str, Deadline] = Field(default_factory=dict, description="Deadlines keyed by deadline_id")
    sessions: Dict[str, Session] = Field(default_factory=dict, description="Sessions keyed by session_id")
    slots: Dict[str, Slot] = Field(default_factory=dict, description="Calendar slots keyed by slot_id")
    settlements: Dict[str, Settlement] = Field(default_factory=dict, description="Settlements keyed by settlement_id")
    counters: Dict[str, int] = Field(
        default_factory=lambda: {
            "referral": 0,
            "party": 0,
            "filing": 0,
            "exhibit": 0,
            "bundle": 0,
            "deadline": 0,
            "session": 0,
            "settlement": 0,
            "slot": 0,
        },
        description="Runtime-owned ID counters",
    )


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/referrals",
        "/mediators",
        "/survey_questions",
        "/cases",
        "/parties",
        "/filings",
        "/exhibits",
        "/bundles",
        "/deadlines",
        "/sessions",
        "/settlements",
        "/slots",
    ],
    "advance": [
        "/referrals",
        "/mediators",
        "/parties",
    ],
    "protected": [
        "/current_time",
        "/counters",
        "/mediators/*/mediator_id",
    ],
    "collections": {
        "/referrals": {"key": "referral_id", "counter": "/counters/referral"},
        "/cases": {"key": "case_id"},
        "/parties": {"key": "party_id", "counter": "/counters/party"},
        "/filings": {"key": "filing_id", "counter": "/counters/filing"},
        "/exhibits": {"key": "exhibit_id", "counter": "/counters/exhibit"},
        "/bundles": {"key": "bundle_id", "counter": "/counters/bundle"},
        "/deadlines": {"key": "deadline_id", "counter": "/counters/deadline"},
        "/sessions": {"key": "session_id", "counter": "/counters/session"},
        "/settlements": {"key": "settlement_id", "counter": "/counters/settlement"},
        "/slots": {"key": "slot_id", "counter": "/counters/slot"},
        "/mediators": {"key": "mediator_id"},
        "/survey_questions": {"key": "question_code"},
    },
}


def _flatten_authoring(value, prefix=""):
    """Flatten a JSON-like value into pointer -> leaf value."""
    flat = {}
    if isinstance(value, dict):
        for key in sorted(value.keys(), key=str):
            flat.update(_flatten_authoring(value[key], f"{prefix}/{key}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            flat.update(_flatten_authoring(item, f"{prefix}/{index}"))
    else:
        flat[prefix] = value
    return flat


def _ptr_matches(pattern: str, pointer: str) -> bool:
    """Return True when a policy prefix (with '*' wildcards) covers a pointer."""
    pat = [seg for seg in pattern.split("/") if seg != ""]
    ptr = [seg for seg in pointer.split("/") if seg != ""]
    if len(pat) > len(ptr):
        return False
    for pat_seg, ptr_seg in zip(pat, ptr):
        if pat_seg == "*":
            continue
        if pat_seg != ptr_seg:
            return False
    return True


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a Seed/Advance authoring edit; raises ValueError when invalid."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode '{mode}'")

    before = before or {}
    after = after or {}
    before_flat = _flatten_authoring(before)
    after_flat = _flatten_authoring(after)

    changed = []
    for pointer in sorted(set(before_flat) | set(after_flat)):
        if before_flat.get(pointer, _MISSING) != after_flat.get(pointer, _MISSING):
            changed.append(pointer)

    for pointer in changed:
        if pointer not in before_flat:
            continue
        if any(
            _ptr_matches(pattern, pointer)
            for pattern in (
                "/referrals/*/referral_id",
                "/referrals/*/court_case_number",
                "/referrals/*/referral_received_at",
                "/referrals/*/order_date",
                "/mediators/*/mediator_id",
            )
        ):
            raise ValueError(f"existing record identity cannot be modified: {pointer}")

    referrals = after.get("referrals") or {}
    cases = after.get("cases") or {}
    parties = after.get("parties") or {}
    filings = after.get("filings") or {}
    exhibits = after.get("exhibits") or {}
    bundles = after.get("bundles") or {}
    deadlines = after.get("deadlines") or {}
    sessions = after.get("sessions") or {}
    settlements = after.get("settlements") or {}
    mediators = after.get("mediators") or {}

    for case_id, case in cases.items():
        referral = referrals.get(case.get("referral_id"))
        if referral is None:
            raise ValueError(f"case {case_id} references unknown referral {case.get('referral_id')}")
        if referral.get("status") != "accepted":
            raise ValueError(f"case {case_id} exists while referral {referral.get('referral_id')} is {referral.get('status')}")
        if referral.get("case_type") != case.get("case_type"):
            raise ValueError(f"case {case_id} case_type conflicts with its referral")
        if case.get("assigned_mediator_id") and case["assigned_mediator_id"] not in mediators:
            raise ValueError(f"case {case_id} references unknown mediator {case['assigned_mediator_id']}")

    for case_id, case in cases.items():
        if case.get("referral_id") in referrals and referrals[case["referral_id"]].get("status") == "accepted":
            member_parties = [p for p in parties.values() if p.get("case_id") == case_id]
            member_bundles = [b for b in bundles.values() if b.get("case_id") == case_id]
            member_deadlines = [d for d in deadlines.values() if d.get("case_id") == case_id]
            if len(member_parties) < 2 or len(member_bundles) < 2 or len(member_deadlines) < 3:
                raise ValueError(f"case {case_id} is missing the intake party/bundle/deadline set")

    for party_id, party in parties.items():
        if party.get("case_id") not in cases:
            raise ValueError(f"party {party_id} references unknown case {party.get('case_id')}")
        if party.get("party_id") != party_id:
            raise ValueError(f"party key {party_id} does not match party_id {party.get('party_id')}")

    for filing_id, filing in filings.items():
        if filing.get("case_id") not in cases:
            raise ValueError(f"filing {filing_id} references unknown case")
        if filing.get("party_id") not in parties:
            raise ValueError(f"filing {filing_id} references unknown party")

    for exhibit_id, exhibit in exhibits.items():
        if exhibit.get("case_id") not in cases:
            raise ValueError(f"exhibit {exhibit_id} references unknown case")
        if exhibit.get("bundle_id") not in bundles:
            raise ValueError(f"exhibit {exhibit_id} references unknown bundle")

    for bundle_id, bundle in bundles.items():
        if bundle.get("case_id") not in cases:
            raise ValueError(f"bundle {bundle_id} references unknown case")
        if bundle.get("party_id") not in parties:
            raise ValueError(f"bundle {bundle_id} references unknown party")
        if bundle.get("deadline_id") and bundle["deadline_id"] not in deadlines:
            raise ValueError(f"bundle {bundle_id} references unknown deadline")

    for deadline_id, deadline in deadlines.items():
        if deadline.get("case_id") not in cases:
            raise ValueError(f"deadline {deadline_id} references unknown case")
        if deadline.get("deadline_type") not in DEADLINE_TYPES:
            raise ValueError(f"deadline {deadline_id} has unknown deadline_type")

    for session_id, session in sessions.items():
        if session.get("case_id") not in cases:
            raise ValueError(f"session {session_id} references unknown case")
        if session.get("mediator_id") not in mediators:
            raise ValueError(f"session {session_id} references unknown mediator")

    for settlement_id, settlement in settlements.items():
        if settlement.get("case_id") not in cases:
            raise ValueError(f"settlement {settlement_id} references unknown case")
        if settlement.get("session_id") not in sessions:
            raise ValueError(f"settlement {settlement_id} references unknown session")

    seen_external = {}
    for collection_name, rows, field in (
        ("referrals", referrals, "external_id"),
        ("cases", cases, "external_id"),
        ("parties", parties, "external_id"),
        ("deadlines", deadlines, "external_id"),
    ):
        for row_id, row in rows.items():
            value = row.get(field)
            if not value:
                continue
            key = (field, value)
            if key in seen_external and seen_external[key] != (collection_name, row_id):
                raise ValueError(f"duplicate external_id {value} across authoring state")
            seen_external[key] = (collection_name, row_id)

    seen_case_numbers = {}
    for case_id, case in cases.items():
        number = case.get("case_number")
        if not number:
            continue
        if number in seen_case_numbers and seen_case_numbers[number] != case_id:
            raise ValueError(f"duplicate case_number {number}")
        seen_case_numbers[number] = case_id

    if mode == "advance":
        for referral_id, referral_after in referrals.items():
            referral_before = (before.get("referrals") or {}).get(referral_id)
            if not referral_before:
                continue
            if referral_before.get("status") in ("accepted", "declined"):
                if referral_after.get("status") != referral_before.get("status"):
                    raise ValueError(f"committed referral {referral_id} history was changed")


DATABASE_SCHEMA = [
    CourtReference,
    UserReference,
    SurveyAnswer,
    Survey,
    SettlementTerm,
    Signature,
    Attendance,
    SurveyQuestion,
    Referral,
    Case,
    Party,
    Filing,
    Exhibit,
    EvidenceBundle,
    Deadline,
    Mediator,
    Session,
    Slot,
    Settlement,
    CommunityMediationState,
]


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class CommunityMediationPortal:
    """County Community Dispute Resolution Program mediation portal."""

    def __init__(self, config: dict):
        """Initialize the environment; all state lives in self.config."""
        self.config = CommunityMediationState(**config)

    # -- private helpers ----------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_dt(self.config.current_time)

    def _today(self) -> date:
        return self._now_dt().date()

    def _err(self, code: str, message: str, status: int, details: Optional[dict] = None) -> dict:
        return {
            "error": {
                "code": code,
                "message": message,
                "status": status,
                "details": details or {},
                "documentation_url": f"https://cmc.example.gov/docs/errors/{code}",
            }
        }

    def _next_id(self, key: str, prefix: str, width: int) -> str:
        seq = int(self.config.counters.get(key, 0)) + 1
        self.config.counters[key] = seq
        return f"{prefix}-{seq:0{width}d}"

    def _case(self, case_id: Optional[str]) -> Optional[Case]:
        if not case_id:
            return None
        return self.config.cases.get(case_id)

    def _party(self, party_id: Optional[str]) -> Optional[Party]:
        if not party_id:
            return None
        return self.config.parties.get(party_id)

    def _bundle_for(self, case_id: str, party_id: str) -> Optional[EvidenceBundle]:
        for bundle in sorted(self.config.bundles.values(), key=lambda b: b.bundle_id):
            if bundle.case_id == case_id and bundle.party_id == party_id:
                return bundle
        return None

    def _parties_on(self, case_id: str) -> List[Party]:
        return sorted(
            [p for p in self.config.parties.values() if p.case_id == case_id],
            key=lambda p: p.party_id,
        )

    def _main_parties(self, case_id: str) -> List[Party]:
        return [p for p in self._parties_on(case_id) if p.role in ("requesting_party", "responding_party")]

    def _deadlines_for(self, case_id: str) -> List[Deadline]:
        return sorted(
            [d for d in self.config.deadlines.values() if d.case_id == case_id],
            key=lambda d: d.deadline_id,
        )

    def _deadline_of_type(self, case_id: str, deadline_type: str) -> Optional[Deadline]:
        for deadline in self._deadlines_for(case_id):
            if deadline.deadline_type == deadline_type:
                return deadline
        return None

    def _effective_deadline_status(self, deadline: Deadline) -> str:
        if deadline.status in ("met", "waived"):
            return deadline.status
        if deadline.status == "missed":
            return "missed"
        if _parse_dt(deadline.due_at) < self._now_dt():
            return "missed"
        return deadline.status

    def _make_deadline(self, case_id: str, deadline_type: str, due_at: str,
                       external_id: Optional[str] = None) -> Deadline:
        deadline_id = self._next_id("deadline", "DDL", 6)
        status = "missed" if _parse_dt(due_at) < self._now_dt() else "pending"
        deadline = Deadline(
            deadline_id=deadline_id,
            case_id=case_id,
            deadline_type=deadline_type,
            due_at=due_at,
            status=status,
            source=_DEADLINE_SOURCES.get(deadline_type, ""),
            external_id=external_id,
        )
        self.config.deadlines[deadline_id] = deadline
        return deadline

    def _bundle_summary(self, bundle: EvidenceBundle) -> dict:
        return {
            "bundle_id": bundle.bundle_id,
            "status": bundle.status,
            "exhibit_count": bundle.exhibit_count,
            "total_pages": bundle.total_pages,
            "total_bytes": bundle.total_bytes,
            "served_on": list(bundle.served_on),
            "receipt_confirmed": bundle.receipt_confirmed,
        }

    def _recalc_bundle(self, bundle: EvidenceBundle) -> None:
        verified = [
            e for e in self.config.exhibits.values()
            if e.bundle_id == bundle.bundle_id and e.upload_status == "verified"
        ]
        bundle.exhibit_count = len(verified)
        bundle.total_pages = sum(e.page_count for e in verified)
        bundle.total_bytes = sum(e.size_bytes for e in verified)

    def _active_sessions(self, case_id: str) -> List[Session]:
        return [
            s for s in self.config.sessions.values()
            if s.case_id == case_id and s.status in ("proposed", "held_open", "confirmed")
        ]

    def _release_slot(self, slot: Slot) -> None:
        slot.status = "available"
        slot.hold_token = None
        slot.hold_expires_at = None
        slot.held_for_case_id = None

    def _slot_is_free(self, slot: Slot) -> bool:
        if slot.status == "available":
            return True
        if slot.status == "held":
            if slot.hold_expires_at and _parse_dt(slot.hold_expires_at) <= self._now_dt():
                return True
        return False

    def _close_case(self, case: Case, closer: Optional[UserReference] = None) -> None:
        case.case_disposition = "Closed"
        case.status = "closed"
        case.closed_at = self._now()
        case.closed_by = closer or UserReference(
            user_id="SYS-0001",
            user_uuid=_det_uuid("system:coordinator"),
            user_name="Mediation Program Coordinator",
        )

    def _is_terminal_case(self, case: Case) -> bool:
        """Return True when a case is closed/withdrawn and accepts no changes."""
        return case.status in ("closed", "withdrawn") or case.case_disposition == "Closed"

    def _terminal_refusal(self, case: Case) -> dict:
        """Build the standard refusal for an operation on a terminal case."""
        return self._err(
            "CASE_CLOSED",
            f"Case {case.case_number} is {case.status} with disposition {case.case_disposition} "
            "and no longer accepts this operation.",
            409,
            {"case_id": case.case_id, "status": case.status, "case_disposition": case.case_disposition},
        )

    def _mediator_windows(self, mediator_id: str):
        """Deterministic six-week availability windows for a neutral."""
        today = self._today()
        seed = int(hashlib.sha256(mediator_id.encode("utf-8")).hexdigest()[:12], 16)
        rng = random.Random(seed)
        windows = []
        for week in range(6):
            for weekday in range(7):
                if rng.random() >= 0.5:
                    continue
                day = today + timedelta(days=week * 7 + weekday)
                hour = rng.choice([9, 10, 13, 14, 16])
                duration = rng.choice([60, 120, 180])
                mode = rng.choice(SESSION_MODES)
                room = rng.choice(["Room 1", "Room 2", "Room 3", "Zoom A", "Zoom B"])
                start = datetime.combine(day, time(hour, 0), timezone.utc)
                end = start + timedelta(minutes=duration)
                windows.append((start, end, mode, room, f"SER-{seed % 100000:05d}"))
        return windows

    def _ensure_slots(self, mediator_id: str) -> List[str]:
        """Create any missing calendar slots for a neutral; idempotent."""
        if mediator_id not in self.config.mediators:
            return []
        existing = {
            s.starts_at for s in self.config.slots.values() if s.mediator_id == mediator_id
        }
        created = []
        for start, end, mode, room, series in self._mediator_windows(mediator_id):
            key = _fmt_dt(start)
            if key in existing:
                continue
            slot_id = self._next_id("slot", "SLT", 7)
            self.config.slots[slot_id] = Slot(
                slot_id=slot_id,
                mediator_id=mediator_id,
                starts_at=key,
                ends_at=_fmt_dt(end),
                duration_minutes=int((end - start).total_seconds() // 60),
                mode=mode,
                room=room,
                series_id=series,
            )
            created.append(slot_id)
        return created

    def _available_slots_for(self, mediator_id: str) -> List[Slot]:
        now = self._now_dt()
        return sorted(
            [
                s for s in self.config.slots.values()
                if s.mediator_id == mediator_id
                and s.status == "available"
                and _parse_dt(s.ends_at) > now
            ],
            key=lambda s: (s.starts_at, s.slot_id),
        )

    def _category_matches_case(self, category: str, case_type: str) -> bool:
        if category == "cdrp_organization":
            return True
        family_case = case_type.startswith("family_")
        family_category = category.startswith("family_")
        return family_case == family_category

    # -- Referral intake ----------------------------------------------------

    @tool
    def list_referrals(
        self,
        status: Optional[str] = "received",
        source: Optional[str] = None,
        county: Optional[str] = None,
        case_type: Optional[str] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        page_number: int = 1,
        page_size: int = 20,
        sort: str = "asc",
    ) -> dict:
        """Search the referral queue awaiting review.

        Args:
            status: Filter by referral status; defaults to received.
            source: Filter by referral_source.
            county: Filter by the program county of the referring court.
            case_type: Filter by case_type.
            received_from: Earliest referral_received_at date (inclusive).
            received_to: Latest referral_received_at date (inclusive).
            page_number: Page to return, at least 1.
            page_size: Records per page, 1 to 100.
            sort: asc or desc ordering by referral_id.

        Returns:
            Paginated envelope with referral summaries.
        """
        if status not in (None, "") and status not in REFERRAL_STATUSES:
            return self._err(
                "INVALID_FILTER",
                f"Unknown referral status '{status}'. status must be one of {REFERRAL_STATUSES}.",
                400,
                {"status": status, "valid_statuses": list(REFERRAL_STATUSES)},
            )
        if source not in (None, "") and source not in REFERRAL_SOURCES:
            return self._err("INVALID_FILTER", f"Unknown referral_source value '{source}'.", 400, {"source": source})
        if county not in (None, "") and county not in COUNTIES:
            return self._err("INVALID_FILTER", f"Unknown county '{county}'.", 400, {"county": county})
        if case_type not in (None, "") and case_type not in CASE_TYPES:
            return self._err("INVALID_FILTER", f"Unknown case_type '{case_type}'.", 400, {"case_type": case_type})
        if sort not in ("asc", "desc"):
            return self._err("INVALID_FILTER", "sort must be 'asc' or 'desc'.", 400, {"sort": sort})
        if not isinstance(page_number, int) or page_number < 1:
            return self._err("INVALID_FILTER", "page_number must be at least 1.", 400, {"page_number": page_number})
        if not isinstance(page_size, int) or page_size < 1 or page_size > 100:
            return self._err("INVALID_FILTER", "page_size must be between 1 and 100.", 400, {"page_size": page_size})

        from_date = None
        to_date = None
        try:
            if received_from not in (None, ""):
                from_date = _parse_date(received_from)
            if received_to not in (None, ""):
                to_date = _parse_date(received_to)
        except ValueError:
            return self._err("INVALID_FILTER", "received_from/received_to must be ISO dates.", 400, {})

        rows = []
        for referral in self.config.referrals.values():
            if status not in (None, "") and referral.status != status:
                continue
            if source not in (None, "") and referral.source != source:
                continue
            if county not in (None, "") and referral.county != county:
                continue
            if case_type not in (None, "") and referral.case_type != case_type:
                continue
            received = _parse_dt(referral.referral_received_at).date()
            if from_date is not None and received < from_date:
                continue
            if to_date is not None and received > to_date:
                continue
            rows.append(referral)

        rows.sort(key=lambda r: r.referral_id, reverse=(sort == "desc"))
        total = len(rows)
        total_pages = (total + page_size - 1) // page_size
        start = (page_number - 1) * page_size
        page_rows = rows[start:start + page_size]

        data = [
            {
                "referral_id": r.referral_id,
                "source": r.source,
                "referring_court": r.referring_court.model_dump(),
                "court_case_number": r.court_case_number,
                "case_caption": r.case_caption,
                "case_type": r.case_type,
                "county": r.county,
                "status": r.status,
                "referral_received_at": r.referral_received_at,
                "response_due_at": r.response_due_at,
            }
            for r in page_rows
        ]
        return {
            "page_number": page_number,
            "page_size": page_size,
            "total_number_of_pages": total_pages,
            "total_records": total,
            "data": data,
        }

    @tool
    def get_referral(self, referral_id: Optional[str] = None) -> dict:
        """Review one referral in full, including derived deadlines and rule citation.

        Args:
            referral_id: Referral number from list_referrals.

        Returns:
            The full referral record.
        """
        referral = self.config.referrals.get(referral_id) if referral_id else None
        if referral is None:
            return self._err("REFERRAL_NOT_FOUND", "No referral matches the supplied referral_id.", 404,
                             {"referral_id": referral_id})
        return referral.model_dump()

    @tool
    def accept_referral(
        self,
        referral_id: Optional[str] = None,
        county: Optional[str] = None,
        program: str = "community_mediation",
        assigned_coordinator: Optional[str] = None,
        overrides: Optional[dict] = None,
    ) -> dict:
        """Accept a referral and, in one transaction, open the mediation case.

        Args:
            referral_id: Referral to accept, from list_referrals/get_referral.
            county: Service county set on the new case.
            program: Program code on the new case.
            assigned_coordinator: Coordinator user name recorded on the case.
            overrides: Optional object, e.g. {"response_due_at": "..."} replacing derived dates.

        Returns:
            Object with the updated referral and the new case.
        """
        referral = self.config.referrals.get(referral_id) if referral_id else None
        if referral is None:
            return self._err("REFERRAL_NOT_FOUND", "No referral matches the supplied referral_id.", 404,
                             {"referral_id": referral_id})
        if referral.status not in ("received", "under_review"):
            return self._err("REFERRAL_ALREADY_RESOLVED",
                             f"Referral {referral.referral_id} is already {referral.status}.", 409,
                             {"referral_id": referral.referral_id, "status": referral.status})
        if not county or county not in COUNTIES:
            return self._err("MISSING_REQUIRED_FIELD",
                             "county is required and must be one of the 15 program counties.", 422,
                             {"field": "county"})

        override_values = overrides if overrides is not None else {}
        if not isinstance(override_values, dict):
            return self._err("INVALID_FIELD_VALUE", "overrides must be an object.", 422, {"field": "overrides"})

        received_dt = _parse_dt(referral.referral_received_at)
        response_due = _end_of_day(received_dt + timedelta(days=14))
        override_due = override_values.get("response_due_at")
        if override_due:
            try:
                response_due = _parse_dt(str(override_due))
            except ValueError:
                return self._err("INVALID_FIELD_VALUE",
                                 "overrides.response_due_at must be an ISO-8601 datetime.", 422,
                                 {"field": "overrides.response_due_at"})

        try:
            order_date = _parse_date(referral.order_date)
        except ValueError:
            return self._err("MISSING_REQUIRED_FIELD", "The referral has no valid order_date.", 422,
                             {"field": "order_date"})

        year = self._today().year
        counter_key = f"case_no_{year}"
        prefix = f"CMC-{year}-"
        existing_sequences = [
            int(case.case_number[len(prefix):])
            for case in self.config.cases.values()
            if case.case_number.startswith(prefix)
            and case.case_number[len(prefix):].isdigit()
        ]
        case_seq = max(
            [int(self.config.counters.get(counter_key, 0)), *existing_sequences]
        ) + 1
        self.config.counters[counter_key] = case_seq
        case_number = f"CMC-{year}-{case_seq:04d}"
        case_id = _det_uuid(case_number)

        if referral.inability_to_pay:
            fee_cents = 0
            fee_waived = True
            fee_tier = "tier_0_waiver"
        else:
            fee_cents = 6000
            fee_waived = False
            fee_tier = "tier_100"

        caption_parts = [p.strip() for p in referral.case_caption.split(" v. ")]
        if len(caption_parts) != 2:
            caption_parts = [referral.case_caption or "Requesting Party", "Responding Party"]

        case = Case(
            case_id=case_id,
            case_number=case_number,
            referral_id=referral.referral_id,
            case_disposition="Open",
            status="intake",
            case_type=referral.case_type,
            county=county,
            program=program or "community_mediation",
            assigned_coordinator=assigned_coordinator,
            fee_scale_tier=fee_tier,
            fee_per_party_per_session_cents=fee_cents,
            fee_waived=fee_waived,
            opened_at=self._now(),
            external_id=referral.external_id,
        )
        self.config.cases[case_id] = case

        party_specs = [
            ("requesting_party", caption_parts[0]),
            ("responding_party", caption_parts[1]),
        ]
        party_ids = []
        for role, name in party_specs:
            party_id = self._next_id("party", "PTY", 6)
            first, last = _split_name(name)
            party = Party(
                party_id=party_id,
                case_id=case_id,
                role=role,
                full_name=name,
                first=first,
                last=last,
                email=f"{_slug(first)}.{_slug(last)}@example.com",
                phone=f"+1-612-555-{int(party_id.split('-')[1]) % 10000:04d}",
                participation_status="confirmed",
                inability_to_pay=referral.inability_to_pay,
            )
            self.config.parties[party_id] = party
            party_ids.append(party_id)

            bundle_id = self._next_id("bundle", "BND", 6)
            self.config.bundles[bundle_id] = EvidenceBundle(
                bundle_id=bundle_id,
                case_id=case_id,
                party_id=party_id,
            )

        self._make_deadline(case_id, "referral_response", _fmt_dt(response_due))
        self._make_deadline(case_id, "party_confirmation", _fmt_dt(self._now_dt() + timedelta(days=10)))
        self._make_deadline(case_id, "session_completion", _end_of_day_date(order_date + timedelta(days=56)))

        referral.status = "accepted"
        referral.response_due_at = _fmt_dt(response_due)

        return {"referral": referral.model_dump(), "case": case.model_dump()}

    @tool
    def decline_referral(
        self,
        referral_id: Optional[str] = None,
        decline_reason: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Decline a referral the program cannot serve, recording the ground.

        Args:
            referral_id: Referral to decline, from list_referrals/get_referral.
            decline_reason: One of the 11 decline_reason codes.
            note: Free-text note, at most 1000 chars.

        Returns:
            Object with the referral id, new status, reason and note.
        """
        referral = self.config.referrals.get(referral_id) if referral_id else None
        if referral is None:
            return self._err("REFERRAL_NOT_FOUND", "No referral matches the supplied referral_id.", 404,
                             {"referral_id": referral_id})
        if referral.status not in ("received", "under_review"):
            return self._err("REFERRAL_ALREADY_RESOLVED",
                             f"Referral {referral.referral_id} was already {referral.status}.", 409,
                             {"referral_id": referral.referral_id, "status": referral.status})
        if not decline_reason or decline_reason not in DECLINE_REASONS:
            return self._err("MISSING_REQUIRED_FIELD",
                             "decline_reason is required and must be one of the 11 decline_reason codes.", 422,
                             {"field": "decline_reason", "decline_reason": decline_reason})
        if note is not None and len(str(note)) > 1000:
            return self._err("INVALID_FIELD_VALUE", "note must be at most 1000 characters.", 422,
                             {"field": "note"})

        referral.status = "declined"
        referral.decline_reason = decline_reason
        referral.decline_note = note

        return {
            "referral_id": referral.referral_id,
            "status": referral.status,
            "decline_reason": referral.decline_reason,
            "note": referral.decline_note,
        }

    # -- Case file ----------------------------------------------------------

    @tool
    def get_case(self, case_id: Optional[str] = None) -> dict:
        """Load the whole case file with parties, filings, exhibits and deadlines.

        Args:
            case_id: Case uuid from accept_referral.

        Returns:
            Object with the case, its parties, filings, exhibits, deadlines, mediator,
            current session and settlement summary.
        """
        case = self._case(case_id)
        if case is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})

        parties = self._parties_on(case.case_id)
        filings = sorted([f for f in self.config.filings.values() if f.case_id == case.case_id],
                         key=lambda f: f.filing_id)
        exhibits = sorted([e for e in self.config.exhibits.values() if e.case_id == case.case_id],
                          key=lambda e: e.exhibit_id)
        deadlines = self._deadlines_for(case.case_id)
        mediator = self.config.mediators.get(case.assigned_mediator_id) if case.assigned_mediator_id else None
        session = self.config.sessions.get(case.next_session_id) if case.next_session_id else None
        settlement = None
        for candidate in sorted(self.config.settlements.values(), key=lambda s: s.settlement_id):
            if candidate.case_id == case.case_id:
                settlement = candidate
                break
        bundles = sorted([b for b in self.config.bundles.values() if b.case_id == case.case_id],
                         key=lambda b: b.bundle_id)

        return {
            "case": case.model_dump(),
            "parties": [p.model_dump() for p in parties],
            "filings": [f.model_dump() for f in filings],
            "exhibits": [e.model_dump() for e in exhibits],
            "deadlines": [d.model_dump() for d in deadlines],
            "bundles": [self._bundle_summary(b) for b in bundles],
            "mediator": mediator.model_dump() if mediator else None,
            "session": session.model_dump() if session else None,
            "settlement": settlement.model_dump() if settlement else None,
        }

    @tool
    def list_parties(
        self,
        case_id: Optional[str] = None,
        role: Optional[str] = None,
        participation_status: Optional[str] = None,
    ) -> dict:
        """List the parties on a case, optionally filtered.

        Args:
            case_id: Case uuid.
            role: Filter by party role.
            participation_status: Filter by participation_status.

        Returns:
            Object whose data list holds the matching parties.
        """
        case = self._case(case_id)
        if case is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})
        if role not in (None, "") and role not in PARTY_ROLES:
            return self._err("INVALID_FILTER", f"Unknown party role '{role}'.", 400, {"role": role})
        if participation_status not in (None, "") and participation_status not in PARTICIPATION_STATUSES:
            return self._err("INVALID_FILTER",
                             f"Unknown participation_status '{participation_status}'.", 400,
                             {"participation_status": participation_status})

        rows = []
        for party in self._parties_on(case.case_id):
            if role not in (None, "") and party.role != role:
                continue
            if participation_status not in (None, "") and party.participation_status != participation_status:
                continue
            rows.append(party)
        return {"data": [p.model_dump() for p in rows]}

    @tool
    def create_filing(
        self,
        case_id: Optional[str] = None,
        party_id: Optional[str] = None,
        filing_type: str = "statement_of_position",
        title: Optional[str] = None,
        body_text: Optional[str] = None,
        survey: Optional[dict] = None,
    ) -> dict:
        """File a party's submission and intake survey, auto-linking open exhibits.

        Args:
            case_id: Case uuid.
            party_id: Filing party, from list_parties.
            filing_type: One of filing_type.
            title: Filing title, at most 200 chars.
            body_text: Narrative, at most 20000 chars.
            survey: Optional object {"answers": [{"question_code", "answer", "answer_scale"}]}.

        Returns:
            The created filing.
        """
        case = self._case(case_id)
        if case is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})
        party = self._party(party_id)
        if party is None or party.case_id != case.case_id:
            return self._err("PARTY_NOT_ON_CASE", "The party is not on the supplied case.", 409,
                             {"case_id": case_id, "party_id": party_id})
        if filing_type not in FILING_TYPES:
            return self._err("MISSING_REQUIRED_FIELD", f"Unknown filing_type '{filing_type}'.", 422,
                             {"field": "filing_type"})
        if not title:
            return self._err("MISSING_REQUIRED_FIELD", "title is required.", 422, {"field": "title"})
        if len(str(title)) > 200:
            return self._err("INVALID_FIELD_VALUE", "title must be at most 200 characters.", 422, {"field": "title"})
        if body_text is not None and len(str(body_text)) > 20000:
            return self._err("INVALID_FIELD_VALUE", "body_text must be at most 20000 characters.", 422,
                             {"field": "body_text"})
        if case.status in ("closed", "withdrawn"):
            return self._err("FILING_WINDOW_CLOSED",
                             f"Case {case.case_number} is {case.status} and no longer accepts filings.", 422,
                             {"case_id": case.case_id, "status": case.status})

        parsed_answers = []
        if survey is not None:
            if not isinstance(survey, dict):
                return self._err("INVALID_FIELD_VALUE", "survey must be an object.", 422, {"field": "survey"})
            raw_answers = survey.get("answers")
            if raw_answers is None:
                raw_answers = []
            if not isinstance(raw_answers, list):
                return self._err("INVALID_FIELD_VALUE", "survey.answers must be a list.", 422,
                                 {"field": "survey.answers"})
            for raw in raw_answers:
                if not isinstance(raw, dict):
                    return self._err("INVALID_FIELD_VALUE", "Each survey answer must be an object.", 422,
                                     {"field": "survey.answers"})
                code = raw.get("question_code")
                question = self.config.survey_questions.get(code) if code else None
                if question is None:
                    return self._err("UNKNOWN_QUESTION_CODE",
                                     f"Survey answer code '{code}' is not a defined intake question.", 422,
                                     {"question_code": code})
                scale = raw.get("answer_scale")
                if scale is not None and not isinstance(scale, int):
                    return self._err("INVALID_FIELD_VALUE", "answer_scale must be an integer.", 422,
                                     {"field": "survey.answers.answer_scale"})
                parsed_answers.append({
                    "question_code": code,
                    "question_text": question.question_text,
                    "answer": "" if raw.get("answer") is None else str(raw.get("answer")),
                    "answer_scale": scale,
                })

        survey_model = None
        if parsed_answers:
            survey_id = self._next_id("survey", "SRV", 6)
            survey_model = Survey(
                survey_id=survey_id,
                completed_at=self._now(),
                answers=[SurveyAnswer(**a) for a in parsed_answers],
            )

        linked = sorted(
            e.exhibit_id for e in self.config.exhibits.values()
            if e.case_id == case.case_id and e.party_id == party.party_id and e.upload_status == "verified"
        )

        filing_id = self._next_id("filing", "FIL", 6)
        submitted_at = self._now()
        payload = f"{case.case_id}|{party.party_id}|{filing_type}|{title}|{body_text}|{submitted_at}"
        filing = Filing(
            filing_id=filing_id,
            case_id=case.case_id,
            party_id=party.party_id,
            filing_type=filing_type,
            title=title,
            body_text=body_text or "",
            survey=survey_model,
            exhibit_ids=linked,
            status="submitted",
            submitted_at=submitted_at,
            hash=hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        )
        self.config.filings[filing_id] = filing
        return filing.model_dump()

    # -- Evidence bundles ---------------------------------------------------

    @tool
    def create_upload_url(
        self,
        case_id: Optional[str] = None,
        party_id: Optional[str] = None,
        file_name: Optional[str] = None,
        content_type: str = "application/pdf",
        size_bytes: Optional[int] = None,
        checksum_sha256: Optional[str] = None,
    ) -> dict:
        """Reserve a pending exhibit and issue a scoped presigned PUT URL.

        Args:
            case_id: Case uuid.
            party_id: Uploading party, from list_parties.
            file_name: Object file name.
            content_type: One of the accepted content types.
            size_bytes: Intended object size, 1 to 26214400.
            checksum_sha256: Client-computed sha256 of the object, 64 hex chars.

        Returns:
            Object with the pending exhibit id, upload URL, method, headers, expiry and cap.
        """
        case = self._case(case_id)
        if case is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})
        party = self._party(party_id)
        if party is None or party.case_id != case.case_id:
            return self._err("PARTY_NOT_ON_CASE", "The party is not on the supplied case.", 409,
                             {"case_id": case_id, "party_id": party_id})
        bundle = self._bundle_for(case.case_id, party.party_id)
        if bundle is None:
            return self._err("BUNDLE_NOT_FOUND", "The party has no evidence bundle on this case.", 404,
                             {"case_id": case_id, "party_id": party_id})
        if bundle.status in ("locked", "exchanged"):
            return self._err("BUNDLE_LOCKED",
                             f"Bundle {bundle.bundle_id} is {bundle.status} and no longer accepts uploads.", 409,
                             {"bundle_id": bundle.bundle_id, "status": bundle.status})
        if not file_name:
            return self._err("MISSING_REQUIRED_FIELD", "file_name is required.", 422, {"field": "file_name"})
        if content_type not in CONTENT_TYPES:
            return self._err("UNSUPPORTED_CONTENT_TYPE",
                             f"content_type '{content_type}' is not accepted.", 422,
                             {"content_type": content_type})
        if not isinstance(size_bytes, int) or size_bytes < 1:
            return self._err("INVALID_FIELD_VALUE", "size_bytes must be a positive integer.", 422,
                             {"field": "size_bytes"})
        if size_bytes > MAX_UPLOAD_BYTES:
            return self._err("FILE_TOO_LARGE",
                             f"size_bytes {size_bytes} exceeds the {MAX_UPLOAD_BYTES} byte cap.", 413,
                             {"size_bytes": size_bytes, "max_bytes": MAX_UPLOAD_BYTES})
        if not checksum_sha256 or len(str(checksum_sha256)) != 64:
            return self._err("INVALID_FIELD_VALUE",
                             "checksum_sha256 must be a 64 character hex digest.", 422,
                             {"field": "checksum_sha256"})

        exhibit_id = self._next_id("exhibit", "EXH", 6)
        storage_key = f"cases/{case.case_id}/{party.party_id}/{file_name}"
        created_at = self._now()
        expires_at = _fmt_dt(self._now_dt() + timedelta(minutes=15))
        exhibit = Exhibit(
            exhibit_id=exhibit_id,
            case_id=case.case_id,
            party_id=party.party_id,
            bundle_id=bundle.bundle_id,
            title="",
            file_name=file_name,
            content_type=content_type,
            size_bytes=size_bytes,
            page_count=1,
            checksum_sha256=str(checksum_sha256),
            storage_key=storage_key,
            upload_status="pending",
            created_at=created_at,
            upload_expires_at=expires_at,
        )
        self.config.exhibits[exhibit_id] = exhibit

        signature = hashlib.sha256(f"{exhibit_id}:{storage_key}:{expires_at}".encode("utf-8")).hexdigest()
        upload_url = (
            "https://cmc-evidence.s3.us-east-2.amazonaws.com/"
            f"{storage_key}?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Expires=900"
            f"&X-Amz-Signature={signature[:32]}"
        )
        return {
            "exhibit_id": exhibit_id,
            "upload_url": upload_url,
            "method": "PUT",
            "headers": {
                "Content-Type": content_type,
                "x-amz-checksum-sha256": str(checksum_sha256),
            },
            "expires_at": expires_at,
            "max_bytes": MAX_UPLOAD_BYTES,
        }

    @tool
    def register_exhibit(
        self,
        exhibit_id: Optional[str] = None,
        exhibit_label: Optional[str] = None,
        title: Optional[str] = None,
        document_type: str = "other",
        page_count: Optional[int] = None,
        checksum_sha256: Optional[str] = None,
    ) -> dict:
        """Confirm an uploaded object against its reservation and label it.

        Args:
            exhibit_id: Pending exhibit from create_upload_url.
            exhibit_label: Label of the form A-N or R-N.
            title: Exhibit title, at most 200 chars.
            document_type: One of the 16 document_type categories.
            page_count: Page count, at least 1.
            checksum_sha256: sha256 recomputed over the uploaded object.

        Returns:
            Object with the verified exhibit and the updated bundle summary.
        """
        exhibit = self.config.exhibits.get(exhibit_id) if exhibit_id else None
        if exhibit is None:
            return self._err("EXHIBIT_NOT_FOUND", "No exhibit matches the supplied exhibit_id.", 404,
                             {"exhibit_id": exhibit_id})
        if exhibit.upload_status != "pending":
            return self._err("EXHIBIT_ALREADY_REGISTERED",
                             f"Exhibit {exhibit.exhibit_id} is already {exhibit.upload_status}.", 409,
                             {"exhibit_id": exhibit.exhibit_id, "upload_status": exhibit.upload_status})
        if not checksum_sha256 or str(checksum_sha256) != exhibit.checksum_sha256:
            return self._err("CHECKSUM_MISMATCH",
                             "The uploaded object's sha256 does not match the reserved checksum.", 400,
                             {"exhibit_id": exhibit.exhibit_id, "expected": exhibit.checksum_sha256,
                              "actual": checksum_sha256})
        if not exhibit_label:
            return self._err("MISSING_REQUIRED_FIELD", "exhibit_label is required.", 422,
                             {"field": "exhibit_label"})
        label = str(exhibit_label)
        parts = label.split("-")
        if len(parts) != 2 or parts[0] not in ("A", "R") or not parts[1].isdigit() or not (1 <= len(parts[1]) <= 3):
            return self._err("INVALID_FIELD_VALUE",
                             "exhibit_label must be of the form A-N or R-N.", 422, {"field": "exhibit_label"})
        party = self._party(exhibit.party_id)
        expected_prefix = "A" if (party is not None and party.role == "requesting_party") else "R"
        if parts[0] != expected_prefix:
            return self._err("INVALID_FIELD_VALUE",
                             f"exhibit_label prefix '{parts[0]}' does not match the party role.", 422,
                             {"field": "exhibit_label", "expected_prefix": expected_prefix})
        for other in self.config.exhibits.values():
            if other.case_id == exhibit.case_id and other.exhibit_id != exhibit.exhibit_id \
                    and other.exhibit_label == label:
                return self._err("EXHIBIT_LABEL_TAKEN",
                                 f"Exhibit label {label} is already used on this case.", 409,
                                 {"exhibit_label": label, "case_id": exhibit.case_id})
        if document_type not in DOCUMENT_TYPES:
            return self._err("INVALID_FIELD_VALUE", f"Unknown document_type '{document_type}'.", 422,
                             {"field": "document_type"})
        if not isinstance(page_count, int) or page_count < 1:
            return self._err("INVALID_FIELD_VALUE", "page_count must be an integer of at least 1.", 422,
                             {"field": "page_count"})
        if title is not None and len(str(title)) > 200:
            return self._err("INVALID_FIELD_VALUE", "title must be at most 200 characters.", 422,
                             {"field": "title"})

        bundle = self.config.bundles.get(exhibit.bundle_id)
        late = False
        if bundle is not None and bundle.deadline_id:
            deadline = self.config.deadlines.get(bundle.deadline_id)
            if deadline is not None and _parse_dt(deadline.due_at) < self._now_dt():
                late = True

        exhibit.exhibit_label = label
        exhibit.title = title or exhibit.file_name
        exhibit.document_type = document_type
        exhibit.page_count = page_count
        exhibit.upload_status = "verified"
        exhibit.uploaded_at = self._now()
        exhibit.late_upload = late

        if bundle is not None:
            self._recalc_bundle(bundle)

        return {
            "exhibit": exhibit.model_dump(),
            "bundle_summary": self._bundle_summary(bundle) if bundle else None,
        }

    @tool
    def list_exhibits(
        self,
        case_id: Optional[str] = None,
        party_id: Optional[str] = None,
        bundle_id: Optional[str] = None,
        upload_status: Optional[str] = None,
    ) -> dict:
        """List exhibits on a case, filtered by party, bundle or upload status.

        Args:
            case_id: Case uuid.
            party_id: Filter to one party's exhibits.
            bundle_id: Filter to one bundle.
            upload_status: pending, verified or rejected.

        Returns:
            Object whose data list holds the matching exhibits and the bundle summary.
        """
        case = self._case(case_id)
        if case_id and case is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})
        bundle = None
        if bundle_id:
            bundle = self.config.bundles.get(bundle_id)
            if bundle is None:
                return self._err("BUNDLE_NOT_FOUND", "No bundle matches the supplied bundle_id.", 404,
                                 {"bundle_id": bundle_id})
            if case is not None and bundle.case_id != case.case_id:
                return self._err("BUNDLE_NOT_FOUND", "The bundle is not on the supplied case.", 404,
                                 {"bundle_id": bundle_id, "case_id": case.case_id})
            case_id = bundle.case_id
            case = self.config.cases.get(case_id)
        elif case_id and party_id:
            bundle = self._bundle_for(case_id, party_id)
            if bundle is None:
                return self._err("BUNDLE_NOT_FOUND", "The party has no bundle on this case.", 404,
                                 {"case_id": case_id, "party_id": party_id})
        if upload_status not in (None, "") and upload_status not in UPLOAD_STATUSES:
            return self._err("INVALID_FILTER", f"Unknown upload_status '{upload_status}'.", 400,
                             {"upload_status": upload_status})

        rows = []
        for exhibit in sorted(self.config.exhibits.values(), key=lambda e: e.exhibit_id):
            if case_id and exhibit.case_id != case_id:
                continue
            if bundle_id and exhibit.bundle_id != bundle_id:
                continue
            if party_id and exhibit.party_id != party_id:
                continue
            if upload_status not in (None, "") and exhibit.upload_status != upload_status:
                continue
            rows.append(exhibit)
        return {
            "data": [e.model_dump() for e in rows],
            "bundle": self._bundle_summary(bundle) if bundle else None,
        }

    @tool
    def mark_bundle_exchanged(
        self,
        bundle_id: Optional[str] = None,
        served_on: Optional[List[str]] = None,
    ) -> dict:
        """Complete the pre-session documentary exchange and record service.

        Args:
            bundle_id: Bundle to exchange, from get_case or list_exhibits.
            served_on: Counterparty party_ids served; defaults to all other parties.

        Returns:
            The exchanged evidence bundle.
        """
        bundle = self.config.bundles.get(bundle_id) if bundle_id else None
        if bundle is None:
            return self._err("BUNDLE_NOT_FOUND", "No bundle matches the supplied bundle_id.", 404,
                             {"bundle_id": bundle_id})
        if bundle.status == "exchanged":
            return bundle.model_dump()
        if bundle.exhibit_count == 0:
            return self._err("BUNDLE_EMPTY", f"Bundle {bundle.bundle_id} has no verified exhibits.", 409,
                             {"bundle_id": bundle.bundle_id, "exhibit_count": bundle.exhibit_count})

        deadline = self.config.deadlines.get(bundle.deadline_id) if bundle.deadline_id else None
        if deadline is not None and self._effective_deadline_status(deadline) == "missed":
            return self._err(
                "DEADLINE_MISSED",
                f"The evidence exchange deadline ({deadline.deadline_id}) passed at {deadline.due_at}. "
                "Request an extension or mark the bundle late.",
                409,
                {"deadline_id": deadline.deadline_id, "deadline_type": deadline.deadline_type,
                 "due_at": deadline.due_at},
            )

        others = [p.party_id for p in self._parties_on(bundle.case_id) if p.party_id != bundle.party_id]
        if served_on is None:
            target_parties = others
        else:
            if not isinstance(served_on, list):
                return self._err("INVALID_FIELD_VALUE", "served_on must be a list of party_ids.", 422,
                                 {"field": "served_on"})
            target_parties = []
            for pid in served_on:
                if pid not in others:
                    return self._err("INVALID_FIELD_VALUE",
                                     f"Party {pid} is not a counterparty on this case.", 422,
                                     {"field": "served_on", "party_id": pid})
                target_parties.append(pid)

        now = self._now()
        bundle.status = "exchanged"
        bundle.submitted_at = bundle.submitted_at or now
        bundle.exchanged_at = now
        bundle.served_on = sorted(target_parties)
        bundle.receipt_confirmed = True

        for exhibit in self.config.exhibits.values():
            if exhibit.bundle_id == bundle.bundle_id:
                exhibit.exchanged_at = now

        if deadline is not None:
            deadline.status = "met"

        return bundle.model_dump()

    # -- Deadlines ----------------------------------------------------------

    @tool
    def list_deadlines(
        self,
        case_id: Optional[str] = None,
        deadline_type: Optional[str] = None,
        status: Optional[str] = None,
        due_before: Optional[str] = None,
    ) -> dict:
        """List a case's deadlines with rule citations and remaining time.

        Args:
            case_id: Case uuid.
            deadline_type: One of the 8 deadline_type values.
            status: pending, met, missed, extended or waived.
            due_before: Only deadlines due before this datetime.

        Returns:
            Object whose data list holds the matching deadlines.
        """
        case = self._case(case_id)
        if case is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})
        if deadline_type not in (None, "") and deadline_type not in DEADLINE_TYPES:
            return self._err("INVALID_FILTER", f"Unknown deadline_type '{deadline_type}'.", 400,
                             {"deadline_type": deadline_type})
        if status not in (None, "") and status not in DEADLINE_STATUSES:
            return self._err("INVALID_FILTER", f"Unknown deadline status '{status}'.", 400, {"status": status})
        before = None
        if due_before not in (None, ""):
            try:
                before = _parse_dt(due_before)
            except ValueError:
                return self._err("INVALID_FILTER", "due_before must be an ISO-8601 datetime.", 400,
                                 {"due_before": due_before})

        now = self._now_dt()
        rows = []
        for deadline in self._deadlines_for(case.case_id):
            effective = self._effective_deadline_status(deadline)
            if deadline_type not in (None, "") and deadline.deadline_type != deadline_type:
                continue
            if status not in (None, "") and effective != status:
                continue
            if before is not None and _parse_dt(deadline.due_at) >= before:
                continue
            row = deadline.model_dump()
            row["status"] = effective
            row["remaining_seconds"] = int((_parse_dt(deadline.due_at) - now).total_seconds())
            rows.append(row)
        return {"data": rows}

    @tool
    def request_deadline_extension(
        self,
        deadline_id: Optional[str] = None,
        requested_due_at: Optional[str] = None,
        reason: Optional[str] = None,
        requested_by: Optional[str] = None,
        coordinator_approval: bool = False,
    ) -> dict:
        """Extend a deadline, subject to the program's extension caps.

        Args:
            deadline_id: Deadline from list_deadlines.
            requested_due_at: New due date requested.
            reason: Why the extension is needed.
            requested_by: Requesting party_id.
            coordinator_approval: Required true for a second extension.

        Returns:
            The updated deadline.
        """
        deadline = self.config.deadlines.get(deadline_id) if deadline_id else None
        if deadline is None:
            return self._err("DEADLINE_NOT_FOUND", "No deadline matches the supplied deadline_id.", 404,
                             {"deadline_id": deadline_id})
        if not requested_due_at:
            return self._err("MISSING_REQUIRED_FIELD", "requested_due_at is required.", 422,
                             {"field": "requested_due_at"})
        effective = self._effective_deadline_status(deadline)
        if effective in ("met", "waived"):
            return self._err("INVALID_EXTENSION_TARGET",
                             f"Deadline {deadline.deadline_id} is {effective} and cannot be extended.", 422,
                             {"deadline_id": deadline.deadline_id, "status": effective})
        if deadline.extension_count >= 2:
            return self._err("EXTENSION_LIMIT_REACHED",
                             f"Deadline {deadline.deadline_id} has already been extended twice.", 409,
                             {"deadline_id": deadline.deadline_id, "extension_count": deadline.extension_count})
        if deadline.extension_count >= 1 and not coordinator_approval:
            return self._err("COORDINATOR_APPROVAL_REQUIRED",
                             "A second extension requires coordinator_approval true.", 409,
                             {"deadline_id": deadline.deadline_id, "extension_count": deadline.extension_count})

        try:
            target = _parse_dt(requested_due_at)
        except ValueError:
            return self._err("INVALID_EXTENSION_TARGET", "requested_due_at must be an ISO-8601 datetime.", 422,
                             {"deadline_id": deadline.deadline_id})
        current_due = _parse_dt(deadline.due_at)
        if target <= current_due:
            return self._err("INVALID_EXTENSION_TARGET",
                             "requested_due_at must be later than the current due date.", 422,
                             {"deadline_id": deadline.deadline_id, "due_at": deadline.due_at})
        if target > current_due + timedelta(days=14):
            return self._err("EXTENSION_TOO_LONG",
                             "An extension may move a deadline by at most 14 days.", 422,
                             {"deadline_id": deadline.deadline_id, "due_at": deadline.due_at})

        party = self._party(requested_by)
        if requested_by not in (None, "") and (party is None or party.case_id != deadline.case_id):
            return self._err("PARTY_NOT_ON_CASE", "requested_by is not a party on this case.", 409,
                             {"party_id": requested_by, "case_id": deadline.case_id})

        if deadline.deadline_type == "evidence_exchange":
            case = self.config.cases.get(deadline.case_id)
            session = self.config.sessions.get(case.next_session_id) if case and case.next_session_id else None
            if session is not None:
                cap = _parse_dt(session.starts_at) - timedelta(days=3)
                if target > cap:
                    return self._err("INVALID_EXTENSION_TARGET",
                                     "An evidence_exchange extension is capped at session start minus 3 days.", 422,
                                     {"deadline_id": deadline.deadline_id, "cap": _fmt_dt(cap)})

        deadline.due_at = _fmt_dt(target)
        deadline.extended_to = _fmt_dt(target)
        deadline.extension_count += 1
        deadline.status = "extended"
        return deadline.model_dump()

    # -- Mediator roster ----------------------------------------------------

    @tool
    def search_mediators(
        self,
        roster_category: Optional[str] = None,
        county: Optional[str] = None,
        language: Optional[str] = None,
        case_type: Optional[str] = None,
        roster_status: Optional[str] = "active",
        available_from: Optional[str] = None,
        available_to: Optional[str] = None,
        max_rate_cents: Optional[int] = None,
        accepts_community_cases: Optional[bool] = None,
        case_id: Optional[str] = None,
    ) -> dict:
        """Search the qualified-neutral roster for an assignable mediator.

        Args:
            roster_category: Filter by Rule 114.12 category.
            county: Filter by service county.
            language: Filter by spoken language.
            case_type: Filter by subject_matter acceptance.
            roster_status: Roster standing filter, default active.
            available_from: Earliest availability date.
            available_to: Latest availability date.
            max_rate_cents: Ceiling on session_rate_cents.
            accepts_community_cases: Require community-case acceptance.
            case_id: Exclude mediators recused for this case.

        Returns:
            Object whose data list holds the matching mediator summaries.
        """
        if roster_category not in (None, "") and roster_category not in ROSTER_CATEGORIES:
            return self._err("INVALID_FILTER",
                             f"roster_category '{roster_category}' is not a Rule 114.12 category.", 400,
                             {"roster_category": roster_category})
        if county not in (None, "") and county not in COUNTIES:
            return self._err("INVALID_FILTER", f"Unknown county '{county}'.", 400, {"county": county})
        if language not in (None, "") and language not in LANGUAGES:
            return self._err("INVALID_FILTER", f"Unknown language '{language}'.", 400, {"language": language})
        if case_type not in (None, "") and case_type not in CASE_TYPES:
            return self._err("INVALID_FILTER", f"Unknown case_type '{case_type}'.", 400, {"case_type": case_type})
        if roster_status not in (None, "") and roster_status not in ROSTER_STATUSES:
            return self._err("INVALID_FILTER", f"Unknown roster_status '{roster_status}'.", 400,
                             {"roster_status": roster_status})
        if max_rate_cents is not None and (not isinstance(max_rate_cents, int) or max_rate_cents < 0):
            return self._err("INVALID_FILTER", "max_rate_cents must be a non-negative integer.", 400,
                             {"max_rate_cents": max_rate_cents})
        if case_id not in (None, "") and self._case(case_id) is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})

        from_date = None
        to_date = None
        try:
            if available_from not in (None, ""):
                from_date = _parse_date(available_from)
            if available_to not in (None, ""):
                to_date = _parse_date(available_to)
        except ValueError:
            return self._err("INVALID_FILTER", "available_from/available_to must be ISO dates.", 400, {})

        rows = []
        for mediator in sorted(self.config.mediators.values(), key=lambda m: m.mediator_id):
            if roster_status not in (None, "") and mediator.roster_status != roster_status:
                continue
            if roster_category not in (None, "") and mediator.roster_category != roster_category:
                continue
            if county not in (None, "") and county not in mediator.service_counties:
                continue
            if language not in (None, "") and language not in mediator.languages:
                continue
            if case_type not in (None, "") and case_type not in mediator.subject_matter:
                continue
            if max_rate_cents is not None and mediator.session_rate_cents > max_rate_cents:
                continue
            if accepts_community_cases is not None and mediator.accepts_community_cases != accepts_community_cases:
                continue
            if case_id not in (None, "") and case_id in mediator.recused_case_ids:
                continue
            if from_date is not None or to_date is not None:
                windows = self._mediator_windows(mediator.mediator_id)
                if not any(
                    (from_date is None or start.date() >= from_date)
                    and (to_date is None or start.date() <= to_date)
                    for start, _end, _mode, _room, _series in windows
                ):
                    continue
            rows.append(mediator)

        return {
            "data": [
                {
                    "mediator_id": m.mediator_id,
                    "full_name": m.full_name,
                    "roster_category": m.roster_category,
                    "roster_status": m.roster_status,
                    "service_counties": list(m.service_counties),
                    "languages": list(m.languages),
                    "subject_matter": list(m.subject_matter),
                    "years_of_experience": m.years_of_experience,
                    "session_rate_cents": m.session_rate_cents,
                    "accepts_community_cases": m.accepts_community_cases,
                    "sliding_scale_available": m.sliding_scale_available,
                }
                for m in rows
            ]
        }

    @tool
    def get_mediator(self, mediator_id: Optional[str] = None) -> dict:
        """Review a neutral's roster qualifications, rates and availability windows.

        Args:
            mediator_id: Mediator from search_mediators.

        Returns:
            The full mediator record with availability windows.
        """
        mediator = self.config.mediators.get(mediator_id) if mediator_id else None
        if mediator is None:
            return self._err("MEDIATOR_NOT_FOUND", "No mediator matches the supplied mediator_id.", 404,
                             {"mediator_id": mediator_id})
        data = mediator.model_dump()
        data["availability_windows"] = [
            {"starts_at": _fmt_dt(start), "ends_at": _fmt_dt(end), "mode": mode, "room": room, "series_id": series}
            for start, end, mode, room, series in self._mediator_windows(mediator.mediator_id)
        ]
        return data

    @tool
    def assign_mediator(
        self,
        case_id: Optional[str] = None,
        mediator_id: Optional[str] = None,
        appointment_type: Optional[str] = None,
        order_of_appointment_url: Optional[str] = None,
    ) -> dict:
        """Bind a qualified neutral to the case and generate bookable slots.

        Args:
            case_id: Case uuid.
            mediator_id: Mediator from search_mediators/get_mediator.
            appointment_type: agreed_by_parties or court_appointed.
            order_of_appointment_url: Optional link to the appointment order.

        Returns:
            Object with the updated case, the mediator and the available slot count.
        """
        case = self._case(case_id)
        if case is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})
        if self._is_terminal_case(case):
            return self._terminal_refusal(case)
        mediator = self.config.mediators.get(mediator_id) if mediator_id else None
        if mediator is None:
            return self._err("MEDIATOR_NOT_FOUND", "No mediator matches the supplied mediator_id.", 404,
                             {"mediator_id": mediator_id})
        if mediator.roster_status != "active":
            return self._err("MEDIATOR_NOT_ACTIVE",
                             f"Mediator {mediator.mediator_id} has roster_status {mediator.roster_status} "
                             "and cannot be assigned.", 409,
                             {"mediator_id": mediator.mediator_id, "roster_status": mediator.roster_status})
        if case.case_id in mediator.recused_case_ids:
            return self._err("CONFLICT_OF_INTEREST",
                             f"Mediator {mediator.mediator_id} is recused from case {case.case_id}.", 409,
                             {"mediator_id": mediator.mediator_id, "case_id": case.case_id})
        if not self._category_matches_case(mediator.roster_category, case.case_type):
            return self._err("ROSTER_CATEGORY_MISMATCH",
                             f"Roster category {mediator.roster_category} does not match case type {case.case_type}.",
                             422,
                             {"mediator_id": mediator.mediator_id, "roster_category": mediator.roster_category,
                              "case_type": case.case_type})
        if appointment_type not in (None, "") and appointment_type not in APPOINTMENT_TYPES:
            return self._err("INVALID_FIELD_VALUE",
                             f"appointment_type must be one of {APPOINTMENT_TYPES}.", 422,
                             {"field": "appointment_type"})

        case.assigned_mediator_id = mediator.mediator_id
        case.appointment_type = appointment_type or "court_appointed"
        case.order_of_appointment_url = order_of_appointment_url
        case.mediator_assigned_at = self._now()
        if case.status == "intake":
            case.status = "awaiting_party_response"

        if self._deadline_of_type(case.case_id, "session_completion") is None:
            referral = self.config.referrals.get(case.referral_id)
            try:
                order_date = _parse_date(referral.order_date) if referral else self._today()
            except ValueError:
                order_date = self._today()
            self._make_deadline(case.case_id, "session_completion",
                                _end_of_day_date(order_date + timedelta(days=56)))

        self._ensure_slots(mediator.mediator_id)
        available = self._available_slots_for(mediator.mediator_id)

        return {
            "case": case.model_dump(),
            "mediator": {
                "mediator_id": mediator.mediator_id,
                "full_name": mediator.full_name,
                "roster_status": mediator.roster_status,
                "roster_category": mediator.roster_category,
            },
            "available_slot_count": len(available),
        }

    @tool
    def remove_mediator(
        self,
        case_id: Optional[str] = None,
        party_id: Optional[str] = None,
        ground: Optional[str] = None,
        notice_text: Optional[str] = None,
    ) -> dict:
        """Exercise a party's statutory removal right against the assigned neutral.

        Args:
            case_id: Case uuid.
            party_id: Removing party, from list_parties.
            ground: as_of_right or motion_showing_prejudice.
            notice_text: Notice text served on the neutral and parties.

        Returns:
            Object with the updated case, the removed mediator id and the reassignment flag.
        """
        case = self._case(case_id)
        if case is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})
        if not case.assigned_mediator_id:
            return self._err("MEDIATOR_NOT_ASSIGNED", "The case has no assigned mediator to remove.", 409,
                             {"case_id": case.case_id})
        party = self._party(party_id)
        if party is None or party.case_id != case.case_id:
            return self._err("PARTY_NOT_ON_CASE", "The party is not on the supplied case.", 409,
                             {"case_id": case_id, "party_id": party_id})
        if ground not in REMOVAL_GROUNDS:
            return self._err("MISSING_REQUIRED_FIELD",
                             f"ground must be one of {REMOVAL_GROUNDS}.", 422, {"field": "ground"})
        if notice_text is not None and len(str(notice_text)) > 2000:
            return self._err("INVALID_FIELD_VALUE", "notice_text must be at most 2000 characters.", 422,
                             {"field": "notice_text"})

        now = self._now_dt()
        assigned_at = _parse_dt(case.mediator_assigned_at) if case.mediator_assigned_at else now
        if ground == "as_of_right":
            if case.removal_count >= 1:
                return self._err("SECOND_REMOVAL_REQUIRES_MOTION",
                                 "A second removal requires a motion showing prejudice.", 409,
                                 {"case_id": case.case_id, "removal_count": case.removal_count})
            if now > assigned_at + timedelta(days=7):
                return self._err("REMOVAL_WINDOW_EXPIRED",
                                 f"The 7-day as-of-right removal window closed on "
                                 f"{_fmt_dt(assigned_at + timedelta(days=7))}.", 409,
                                 {"case_id": case.case_id,
                                  "notice_expired_at": _fmt_dt(assigned_at + timedelta(days=7))})
        else:
            if case.removal_count >= 1 and case.prev_removal_at:
                prev = _parse_dt(case.prev_removal_at)
                if now > prev + timedelta(days=7):
                    return self._err("REMOVAL_WINDOW_EXPIRED",
                                     f"The 7-day motion window closed on {_fmt_dt(prev + timedelta(days=7))}.", 409,
                                     {"case_id": case.case_id,
                                      "notice_expired_at": _fmt_dt(prev + timedelta(days=7))})

        removed_id = case.assigned_mediator_id
        for session in self._active_sessions(case.case_id):
            slot = self.config.slots.get(session.slot_id)
            if slot is not None:
                self._release_slot(slot)
            session.status = "cancelled"
        case.next_session_id = None
        case.assigned_mediator_id = None
        case.appointment_type = None
        case.order_of_appointment_url = None
        case.removal_count += 1
        case.prev_removal_at = self._now()
        if case.status == "scheduled":
            case.status = "awaiting_party_response"

        return {
            "case": case.model_dump(),
            "removed_mediator_id": removed_id,
            "reassignment_required": True,
        }

    # -- Session calendar ---------------------------------------------------

    @tool
    def list_available_slots(
        self,
        case_id: Optional[str] = None,
        mediator_id: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        duration_minutes: int = 120,
        mode: Optional[str] = None,
        party_availability: Optional[Dict[str, List[dict]]] = None,
    ) -> dict:
        """List bookable slots inside the six-week calendar window.

        Args:
            case_id: Case uuid; requires an assigned mediator.
            mediator_id: Mediator to query directly.
            date_from: Window start date; defaults to today.
            date_to: Window end date; defaults to today plus 42 days.
            duration_minutes: Minimum slot duration.
            mode: Filter by session_mode.
            party_availability: Optional {party_id: [{starts_at, ends_at}]} intersected across parties.

        Returns:
            Object with the calendar window and the matching slots.
        """
        today = self._today()
        window_to = today + timedelta(days=WINDOW_DAYS)

        target_mediator_id = mediator_id
        if case_id not in (None, ""):
            case = self._case(case_id)
            if case is None:
                return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})
            if not case.assigned_mediator_id:
                return self._err("MEDIATOR_NOT_ASSIGNED",
                                 "The case has no assigned mediator; assign one before booking.", 409,
                                 {"case_id": case.case_id})
            target_mediator_id = case.assigned_mediator_id
        if not target_mediator_id:
            return self._err("INVALID_FILTER", "Either case_id or mediator_id is required.", 400, {})
        if target_mediator_id not in self.config.mediators:
            return self._err("MEDIATOR_NOT_FOUND", "No mediator matches the supplied mediator_id.", 404,
                             {"mediator_id": target_mediator_id})
        if mode not in (None, "") and mode not in SESSION_MODES:
            return self._err("INVALID_FILTER", f"Unknown session mode '{mode}'.", 400, {"mode": mode})
        if not isinstance(duration_minutes, int) or duration_minutes < 60 or duration_minutes > 480:
            return self._err("INVALID_FILTER", "duration_minutes must be between 60 and 480.", 400,
                             {"duration_minutes": duration_minutes})

        start_date = today
        end_date = window_to
        try:
            if date_from not in (None, ""):
                start_date = _parse_date(date_from)
            if date_to not in (None, ""):
                end_date = _parse_date(date_to)
        except ValueError:
            return self._err("INVALID_FILTER", "date_from/date_to must be ISO dates.", 400, {})
        if start_date < today or end_date > window_to:
            return self._err("DATE_RANGE_OUTSIDE_WINDOW",
                             f"The booking window is {today.isoformat()} to {window_to.isoformat()}.", 422,
                             {"window_from": today.isoformat(), "window_to": window_to.isoformat()})
        if end_date < start_date:
            return self._err("INVALID_FILTER", "date_to must not precede date_from.", 400, {})

        availability = None
        if party_availability is not None:
            if not isinstance(party_availability, dict):
                return self._err("INVALID_FILTER", "party_availability must be an object.", 400, {})
            availability = {}
            for pid, windows in party_availability.items():
                if self._party(pid) is None:
                    return self._err("INVALID_FILTER", f"Unknown party_id '{pid}'.", 400, {"party_id": pid})
                if not isinstance(windows, list):
                    return self._err("INVALID_FILTER", "Each party availability value must be a list.", 400,
                                     {"party_id": pid})
                parsed = []
                for window in windows:
                    try:
                        if isinstance(window, dict):
                            parsed.append((_parse_dt(window.get("starts_at")),
                                           _parse_dt(window.get("ends_at"))))
                        elif isinstance(window, (list, tuple)) and len(window) == 2:
                            parsed.append((_parse_dt(window[0]), _parse_dt(window[1])))
                        else:
                            raise ValueError("bad window")
                    except (ValueError, TypeError, AttributeError):
                        return self._err("INVALID_FILTER",
                                         "Each availability window must be {starts_at, ends_at}.", 400,
                                         {"party_id": pid})
                availability[pid] = parsed

        self._ensure_slots(target_mediator_id)
        mediator = self.config.mediators[target_mediator_id]
        recused = case_id in mediator.recused_case_ids if case_id else False
        now = self._now_dt()

        rows = []
        if not recused:
            for slot in sorted(self.config.slots.values(), key=lambda s: (s.starts_at, s.slot_id)):
                if slot.mediator_id != target_mediator_id:
                    continue
                if not self._slot_is_free(slot):
                    continue
                start = _parse_dt(slot.starts_at)
                end = _parse_dt(slot.ends_at)
                if end <= now:
                    continue
                if start.date() < start_date or start.date() > end_date:
                    continue
                if slot.duration_minutes < duration_minutes:
                    continue
                if mode not in (None, "") and slot.mode != mode:
                    continue
                if availability:
                    blocked = False
                    for windows in availability.values():
                        if not any(w_start <= start and end <= w_end for w_start, w_end in windows):
                            blocked = True
                            break
                    if blocked:
                        continue
                rows.append(slot)

        return {
            "window": {"from": start_date.isoformat(), "to": end_date.isoformat()},
            "data": [s.model_dump() for s in rows],
        }

    @tool
    def hold_slot(
        self,
        slot_id: Optional[str] = None,
        case_id: Optional[str] = None,
        hold_minutes: int = 15,
    ) -> dict:
        """Temporarily reserve a slot while the parties confirm.

        Args:
            slot_id: Slot from list_available_slots.
            case_id: Case the hold is for.
            hold_minutes: Hold TTL in minutes, 5 to 30.

        Returns:
            The held slot with its hold token and expiry.
        """
        slot = self.config.slots.get(slot_id) if slot_id else None
        if slot is None:
            return self._err("SLOT_NOT_FOUND", "No slot matches the supplied slot_id.", 404, {"slot_id": slot_id})
        case = self._case(case_id)
        if case is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})
        if self._is_terminal_case(case):
            return self._terminal_refusal(case)
        if not isinstance(hold_minutes, int) or hold_minutes < 5 or hold_minutes > 30:
            return self._err("INVALID_FIELD_VALUE", "hold_minutes must be between 5 and 30.", 422,
                             {"field": "hold_minutes"})
        if self._active_sessions(case.case_id):
            return self._err("CASE_ALREADY_HAS_CONFIRMED_SESSION",
                             f"Case {case.case_number} already has a confirmed session.", 409,
                             {"case_id": case.case_id})
        if not self._slot_is_free(slot):
            return self._err("SLOT_NOT_AVAILABLE",
                             f"Slot {slot.slot_id} is currently {slot.status}.", 409,
                             {"slot_id": slot.slot_id, "status": slot.status})

        token = "hld_" + hashlib.sha256(
            f"{slot.slot_id}:{case.case_id}:{self._now()}".encode("utf-8")
        ).hexdigest()[:10]
        slot.status = "held"
        slot.hold_token = token
        slot.hold_expires_at = _fmt_dt(self._now_dt() + timedelta(minutes=hold_minutes))
        slot.held_for_case_id = case.case_id
        return slot.model_dump()

    @tool
    def book_session(
        self,
        slot_id: Optional[str] = None,
        case_id: Optional[str] = None,
        hold_token: Optional[str] = None,
        mode: str = "in_person",
        location: Optional[str] = None,
        interpreter_language: Optional[str] = None,
        attendees: Optional[List[str]] = None,
    ) -> dict:
        """Confirm a mediation session and schedule the case.

        Args:
            slot_id: Slot from list_available_slots.
            case_id: Case uuid.
            hold_token: Token from hold_slot; required when the slot is held.
            mode: One of session_mode.
            location: Room or join URL.
            interpreter_language: Interpreter language if needed.
            attendees: party_ids expected to attend.

        Returns:
            The confirmed session.
        """
        case = self._case(case_id)
        if case is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})
        if self._is_terminal_case(case):
            return self._terminal_refusal(case)
        slot = self.config.slots.get(slot_id) if slot_id else None
        if slot is None:
            return self._err("SLOT_NOT_FOUND", "No slot matches the supplied slot_id.", 404, {"slot_id": slot_id})
        if not case.assigned_mediator_id:
            return self._err("MEDIATOR_NOT_ASSIGNED",
                             "The case has no assigned mediator; assign one before booking.", 409,
                             {"case_id": case.case_id})
        if slot.mediator_id != case.assigned_mediator_id:
            return self._err("MEDIATOR_NOT_ASSIGNED",
                             "The slot belongs to a different mediator than the one assigned to the case.", 409,
                             {"case_id": case.case_id, "assigned_mediator_id": case.assigned_mediator_id,
                              "slot_mediator_id": slot.mediator_id})
        if mode not in SESSION_MODES:
            return self._err("INVALID_FIELD_VALUE", f"Unknown session mode '{mode}'.", 422, {"field": "mode"})
        if interpreter_language not in (None, "") and interpreter_language not in LANGUAGES:
            return self._err("INVALID_FIELD_VALUE", f"Unknown language '{interpreter_language}'.", 422,
                             {"field": "interpreter_language"})
        if self._active_sessions(case.case_id):
            return self._err("CASE_ALREADY_HAS_CONFIRMED_SESSION",
                             f"Case {case.case_number} already has an active session; "
                             "use reschedule_session to move it.", 409,
                             {"case_id": case.case_id})

        main_parties = self._main_parties(case.case_id)
        unconfirmed = [p.party_id for p in main_parties if p.participation_status != "confirmed"]
        if unconfirmed:
            return self._err("PARTIES_NOT_CONFIRMED",
                             "Both parties must have participation_status confirmed before booking.", 409,
                             {"party_ids": unconfirmed})
        if case.case_type.startswith("family_") and case.dv_screening == "flagged":
            return self._err("DV_SCREENING_BLOCKED",
                             "A flagged domestic-abuse screening blocks booking until a safe protocol is recorded.",
                             409, {"case_id": case.case_id, "dv_screening": case.dv_screening})

        if slot.status == "held":
            expired = slot.hold_expires_at is not None and _parse_dt(slot.hold_expires_at) <= self._now_dt()
            if expired or slot.held_for_case_id != case.case_id or not hold_token or slot.hold_token != hold_token:
                return self._err("SLOT_NOT_AVAILABLE",
                                 f"Slot {slot.slot_id} is held by another reservation.", 409,
                                 {"slot_id": slot.slot_id, "status": slot.status})
        elif slot.status != "available":
            return self._err("SLOT_NOT_AVAILABLE",
                             f"Slot {slot.slot_id} is {slot.status}.", 409,
                             {"slot_id": slot.slot_id, "status": slot.status})

        today = self._today()
        window_to = today + timedelta(days=WINDOW_DAYS)
        start = _parse_dt(slot.starts_at)
        end = _parse_dt(slot.ends_at)
        if start.date() < today or end.date() > window_to:
            return self._err("BOOKING_OUTSIDE_WINDOW",
                             f"Slot {slot.slot_id} falls outside the six-week booking window.", 422,
                             {"slot_id": slot.slot_id, "window_from": today.isoformat(),
                              "window_to": window_to.isoformat()})

        for existing in self.config.sessions.values():
            if existing.mediator_id != slot.mediator_id:
                continue
            if existing.status not in ("proposed", "held_open", "confirmed"):
                continue
            other_start = _parse_dt(existing.starts_at)
            other_end = _parse_dt(existing.ends_at)
            if start < other_end and other_start < end:
                return self._err("MEDIATOR_DOUBLE_BOOKED",
                                 f"Mediator {slot.mediator_id} is already booked for an overlapping session.", 409,
                                 {"mediator_id": slot.mediator_id, "session_id": existing.session_id})

        if attendees is not None:
            if not isinstance(attendees, list):
                return self._err("INVALID_FIELD_VALUE", "attendees must be a list of party_ids.", 422,
                                 {"field": "attendees"})
            known = {p.party_id for p in self._parties_on(case.case_id)}
            for pid in attendees:
                if pid not in known:
                    return self._err("PARTY_NOT_ON_CASE", f"Party {pid} is not on this case.", 409,
                                     {"party_id": pid})
            attendee_ids = list(attendees)
        else:
            attendee_ids = [p.party_id for p in main_parties]

        session_id = self._next_id("session", "SES", 6)
        session = Session(
            session_id=session_id,
            case_id=case.case_id,
            mediator_id=slot.mediator_id,
            slot_id=slot.slot_id,
            starts_at=slot.starts_at,
            ends_at=slot.ends_at,
            duration_minutes=slot.duration_minutes,
            mode=mode,
            location=location or slot.room,
            status="confirmed",
            attendance=[Attendance(party_id=pid) for pid in attendee_ids],
            interpreter_language=interpreter_language,
            fee_assessed_cents=case.fee_per_party_per_session_cents,
            created_at=self._now(),
        )
        self.config.sessions[session_id] = session

        slot.status = "booked"
        slot.hold_token = None
        slot.hold_expires_at = None
        slot.held_for_case_id = None

        case.status = "scheduled"
        case.next_session_id = session_id

        evidence_due = start - timedelta(days=14)
        existing_deadline = self._deadline_of_type(case.case_id, "evidence_exchange")
        if existing_deadline is None:
            existing_deadline = self._make_deadline(case.case_id, "evidence_exchange", _fmt_dt(evidence_due))
        else:
            existing_deadline.due_at = _fmt_dt(evidence_due)
            if existing_deadline.status not in ("met", "waived", "missed"):
                existing_deadline.status = "pending"
        for bundle in self.config.bundles.values():
            if bundle.case_id == case.case_id:
                bundle.deadline_id = existing_deadline.deadline_id

        return session.model_dump()

    @tool
    def get_session(self, session_id: Optional[str] = None) -> dict:
        """Return a session with its attendance, outcome and linked bundle status.

        Args:
            session_id: Session from book_session/reschedule_session.

        Returns:
            The session with a list of the case's bundle summaries.
        """
        session = self.config.sessions.get(session_id) if session_id else None
        if session is None:
            return self._err("SESSION_NOT_FOUND", "No session matches the supplied session_id.", 404,
                             {"session_id": session_id})
        data = session.model_dump()
        data["bundles"] = [
            {"party_id": b.party_id, "bundle_id": b.bundle_id, "status": b.status}
            for b in sorted(self.config.bundles.values(), key=lambda b: b.bundle_id)
            if b.case_id == session.case_id
        ]
        return data

    @tool
    def reschedule_session(
        self,
        session_id: Optional[str] = None,
        new_slot_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> dict:
        """Move a session to a new slot and realign the evidence deadline.

        Args:
            session_id: Session to move, from book_session/get_session.
            new_slot_id: Replacement slot from list_available_slots.
            reason: Reason for the change.

        Returns:
            Object with the previous session, the new session and the shifted deadline.
        """
        session = self.config.sessions.get(session_id) if session_id else None
        if session is None:
            return self._err("SESSION_NOT_FOUND", "No session matches the supplied session_id.", 404,
                             {"session_id": session_id})
        if session.status == "completed":
            return self._err("SESSION_ALREADY_COMPLETED",
                             f"Session {session.session_id} has already been completed.", 409,
                             {"session_id": session.session_id, "status": session.status})
        if session.status in ("cancelled", "rescheduled"):
            return self._err("SESSION_NOT_ACTIVE",
                             f"Session {session.session_id} is {session.status} and cannot be moved.", 409,
                             {"session_id": session.session_id, "status": session.status})
        new_slot = self.config.slots.get(new_slot_id) if new_slot_id else None
        if new_slot is None:
            return self._err("SLOT_NOT_FOUND", "No slot matches the supplied new_slot_id.", 404,
                             {"slot_id": new_slot_id})
        case = self.config.cases.get(session.case_id)

        if new_slot.status == "held":
            expired = new_slot.hold_expires_at is not None and _parse_dt(new_slot.hold_expires_at) <= self._now_dt()
            if expired or new_slot.held_for_case_id != session.case_id:
                return self._err("SLOT_NOT_AVAILABLE",
                                 f"Slot {new_slot.slot_id} is held by another reservation.", 409,
                                 {"slot_id": new_slot.slot_id, "status": new_slot.status})
        elif new_slot.status != "available":
            return self._err("SLOT_NOT_AVAILABLE", f"Slot {new_slot.slot_id} is {new_slot.status}.", 409,
                             {"slot_id": new_slot.slot_id, "status": new_slot.status})
        if new_slot.mediator_id != session.mediator_id:
            return self._err("SLOT_NOT_AVAILABLE",
                             "The new slot belongs to a different mediator.", 409,
                             {"slot_id": new_slot.slot_id})

        today = self._today()
        window_to = today + timedelta(days=WINDOW_DAYS)
        start = _parse_dt(new_slot.starts_at)
        end = _parse_dt(new_slot.ends_at)
        if start.date() < today or end.date() > window_to:
            return self._err("BOOKING_OUTSIDE_WINDOW",
                             f"Slot {new_slot.slot_id} falls outside the six-week booking window.", 422,
                             {"slot_id": new_slot.slot_id, "window_from": today.isoformat(),
                              "window_to": window_to.isoformat()})

        for existing in self.config.sessions.values():
            if existing.session_id == session.session_id:
                continue
            if existing.mediator_id != session.mediator_id:
                continue
            if existing.status not in ("proposed", "held_open", "confirmed"):
                continue
            other_start = _parse_dt(existing.starts_at)
            other_end = _parse_dt(existing.ends_at)
            if start < other_end and other_start < end:
                return self._err("MEDIATOR_DOUBLE_BOOKED",
                                 f"Mediator {session.mediator_id} is already booked for an overlapping session.", 409,
                                 {"mediator_id": session.mediator_id, "session_id": existing.session_id})

        previous = session.model_copy()
        old_slot = self.config.slots.get(session.slot_id)
        if old_slot is not None:
            self._release_slot(old_slot)
        session.status = "rescheduled"

        new_session_id = self._next_id("session", "SES", 6)
        new_session = Session(
            session_id=new_session_id,
            case_id=session.case_id,
            mediator_id=session.mediator_id,
            slot_id=new_slot.slot_id,
            starts_at=new_slot.starts_at,
            ends_at=new_slot.ends_at,
            duration_minutes=new_slot.duration_minutes,
            mode=session.mode,
            location=session.location,
            status="confirmed",
            attendance=[Attendance(**a.model_dump()) for a in session.attendance],
            interpreter_language=session.interpreter_language,
            fee_assessed_cents=session.fee_assessed_cents,
            created_at=self._now(),
        )
        self.config.sessions[new_session_id] = new_session
        new_slot.status = "booked"
        new_slot.hold_token = None
        new_slot.hold_expires_at = None
        new_slot.held_for_case_id = None

        if case is not None:
            case.next_session_id = new_session_id
            case.status = "scheduled"

        evidence_due = start - timedelta(days=14)
        deadline = self._deadline_of_type(session.case_id, "evidence_exchange")
        if deadline is None:
            deadline = self._make_deadline(session.case_id, "evidence_exchange", _fmt_dt(evidence_due))
        else:
            deadline.due_at = _fmt_dt(evidence_due)
            deadline.status = "pending"
        for bundle in self.config.bundles.values():
            if bundle.case_id == session.case_id:
                bundle.deadline_id = deadline.deadline_id

        return {
            "previous_session": {
                "session_id": previous.session_id,
                "status": previous.status,
                "slot_id": previous.slot_id,
                "starts_at": previous.starts_at,
            },
            "session": new_session.model_dump(),
            "evidence_exchange_due_at": deadline.due_at,
        }

    @tool
    def cancel_session(
        self,
        session_id: Optional[str] = None,
        cancelled_by: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> dict:
        """Call off a booked session, releasing the slot.

        Args:
            session_id: Session to cancel.
            cancelled_by: party_id or coordinator identifier.
            reason: Reason for cancelling.

        Returns:
            The cancelled session.
        """
        session = self.config.sessions.get(session_id) if session_id else None
        if session is None:
            return self._err("SESSION_NOT_FOUND", "No session matches the supplied session_id.", 404,
                             {"session_id": session_id})
        if session.status == "completed":
            return self._err("SESSION_ALREADY_COMPLETED",
                             f"Session {session.session_id} has already been completed and cannot be cancelled.", 409,
                             {"session_id": session.session_id, "status": session.status})
        if session.status in ("cancelled", "rescheduled"):
            return session.model_dump()

        slot = self.config.slots.get(session.slot_id)
        if slot is not None:
            self._release_slot(slot)
        session.status = "cancelled"

        case = self.config.cases.get(session.case_id)
        if case is not None:
            if case.next_session_id == session.session_id:
                case.next_session_id = None
            if not self._active_sessions(case.case_id):
                case.status = "withdrawn"
        return session.model_dump()

    @tool
    def record_session_outcome(
        self,
        session_id: Optional[str] = None,
        outcome: Optional[str] = None,
        attendance: Optional[List[dict]] = None,
        outcome_summary: Optional[str] = None,
        caucus_used: bool = False,
        additional_session_needed: bool = False,
    ) -> dict:
        """Close out a held session and emit the court-reportable statement.

        Args:
            session_id: Session being closed, from get_session.
            outcome: settled, partially_settled or impasse.
            attendance: List of {party_id, attended, joined_at} records.
            outcome_summary: Reportable statement without comment, at most 2000 chars.
            caucus_used: Whether caucus was used.
            additional_session_needed: Whether a further session is requested.

        Returns:
            Object with the completed session and the Rule 114.10(d) court report.
        """
        session = self.config.sessions.get(session_id) if session_id else None
        if session is None:
            return self._err("SESSION_NOT_FOUND", "No session matches the supplied session_id.", 404,
                             {"session_id": session_id})
        if session.status not in ("confirmed", "held_open", "proposed"):
            return self._err("SESSION_NOT_HELD",
                             f"Session {session.session_id} is {session.status} and has not been held.", 409,
                             {"session_id": session.session_id, "status": session.status})
        if outcome not in ("settled", "partially_settled", "impasse"):
            return self._err("OUTCOME_REQUIRES_SETTLED_OR_IMPASSE",
                             "outcome must be settled, partially_settled or impasse.", 422,
                             {"field": "outcome", "outcome": outcome})
        if outcome_summary is not None and len(str(outcome_summary)) > 2000:
            return self._err("INVALID_FIELD_VALUE", "outcome_summary must be at most 2000 characters.", 422,
                             {"field": "outcome_summary"})

        case = self.config.cases.get(session.case_id)
        known_parties = {p.party_id for p in self._parties_on(session.case_id)}
        records = []
        if attendance is not None:
            if not isinstance(attendance, list):
                return self._err("INVALID_FIELD_VALUE", "attendance must be a list.", 422, {"field": "attendance"})
            for raw in attendance:
                if not isinstance(raw, dict):
                    return self._err("INVALID_FIELD_VALUE", "Each attendance entry must be an object.", 422,
                                     {"field": "attendance"})
                pid = raw.get("party_id")
                if pid not in known_parties:
                    return self._err("PARTY_NOT_ON_CASE", f"Party {pid} is not on this case.", 409,
                                     {"party_id": pid})
                attended = raw.get("attended")
                if attended is not None and attended not in ("attended", "late", "no_show"):
                    return self._err("INVALID_FIELD_VALUE",
                                     "attended must be attended, late or no_show.", 422,
                                     {"field": "attendance.attended"})
                joined_at = raw.get("joined_at")
                if joined_at is not None:
                    try:
                        _parse_dt(joined_at)
                    except ValueError:
                        return self._err("INVALID_FIELD_VALUE",
                                         "joined_at must be an ISO-8601 datetime.", 422,
                                         {"field": "attendance.joined_at"})
                records.append(Attendance(party_id=pid, attended=attended, joined_at=joined_at))
        else:
            for existing in session.attendance:
                records.append(Attendance(**existing.model_dump()))

        session.status = "completed"
        session.outcome = outcome
        session.outcome_summary = outcome_summary
        session.caucus_used = bool(caucus_used)
        session.additional_session_needed = bool(additional_session_needed)
        session.attendance = records

        settled = outcome in ("settled", "partially_settled")
        if case is not None:
            case.status = "settled" if settled else "impasse"

        self._make_deadline(session.case_id, "mediation_report_to_court",
                            _fmt_dt(_parse_dt(session.ends_at) + timedelta(days=3)))
        for deadline in self._deadlines_for(session.case_id):
            if deadline.deadline_type == "mediation_report_to_court":
                deadline.status = "met"

        if not settled and case is not None:
            self._close_case(case)

        referral = self.config.referrals.get(case.referral_id) if case is not None else None
        statements = [
            {"code": "ADR_PROCESS_CONDUCTED", "text": "The case has undergone an ADR process.",
             "resolved": True},
            {"code": "CASE_SETTLED",
             "text": "The case has been settled; a copy of the written agreement is attached."
             if settled else None},
            {"code": "CASE_IMPASSE",
             "text": "The case was not settled and the ADR process is concluded." if not settled else None},
            {"code": "FEES_UNPAID", "text": None},
            {"code": "ADDITIONAL_TIME_REQUESTED",
             "text": "The parties requested additional time." if additional_session_needed else None},
        ]

        return {
            "session": session.model_dump(),
            "court_report": {
                "case_number": case.case_number if case is not None else None,
                "court_case_number": referral.court_case_number if referral is not None else None,
                "reportable_statements": statements,
                "rule_citation": "Minn. Gen. R. Prac. 114.10(d)",
            },
        }

    # -- Settlement ---------------------------------------------------------

    @tool
    def create_settlement(
        self,
        case_id: Optional[str] = None,
        session_id: Optional[str] = None,
        title: str = "Mediation Agreement",
        terms: Optional[List[dict]] = None,
        drafted_by: str = "parties",
    ) -> dict:
        """Draft the mediated agreement from a settled session.

        Args:
            case_id: Case uuid.
            session_id: Settled session from get_session.
            title: Agreement title.
            terms: List of {obligation, responsible_party_id, due_date, amount_cents, term_no}.
            drafted_by: mediator, parties or joint.

        Returns:
            The created settlement draft.
        """
        case = self._case(case_id)
        if case is None:
            return self._err("CASE_NOT_FOUND", "No case matches the supplied case_id.", 404, {"case_id": case_id})
        session = self.config.sessions.get(session_id) if session_id else None
        if session is None:
            return self._err("SESSION_NOT_FOUND", "No session matches the supplied session_id.", 404,
                             {"session_id": session_id})
        if session.case_id != case.case_id:
            return self._err("INVALID_FIELD_VALUE", "The session is not on the supplied case.", 422,
                             {"field": "session_id"})
        if session.outcome not in ("settled", "partially_settled"):
            return self._err("NO_SETTLED_SESSION",
                             f"Session {session.session_id} has outcome '{session.outcome}'; "
                             "no settlement can be drafted.", 409,
                             {"session_id": session.session_id, "outcome": session.outcome})
        for existing in self.config.settlements.values():
            if existing.session_id == session.session_id:
                return self._err("SETTLEMENT_ALREADY_EXISTS",
                                 f"Settlement {existing.settlement_id} already exists for this session.", 409,
                                 {"session_id": session.session_id, "settlement_id": existing.settlement_id})
        if drafted_by not in ("mediator", "parties", "joint"):
            return self._err("INVALID_FIELD_VALUE", "drafted_by must be mediator, parties or joint.", 422,
                             {"field": "drafted_by"})
        if not terms or not isinstance(terms, list):
            return self._err("MISSING_REQUIRED_FIELD", "terms must be a non-empty list.", 422, {"field": "terms"})

        party_ids = {p.party_id for p in self._parties_on(case.case_id)}
        parsed_terms = []
        for index, raw in enumerate(terms):
            if not isinstance(raw, dict):
                return self._err("INVALID_FIELD_VALUE", "Each term must be an object.", 422, {"field": "terms"})
            responsible = raw.get("responsible_party_id")
            if responsible not in party_ids:
                return self._err("TERM_MISSING_PARTY",
                                 f"Term {index + 1} has no responsible party on this case.", 422,
                                 {"term_no": index + 1, "responsible_party_id": responsible})
            due_date = raw.get("due_date")
            if due_date:
                try:
                    _parse_date(due_date)
                except ValueError:
                    return self._err("INVALID_FIELD_VALUE", "due_date must be an ISO date.", 422,
                                     {"field": "terms.due_date"})
            amount = raw.get("amount_cents", 0)
            if not isinstance(amount, int) or amount < 0:
                return self._err("INVALID_FIELD_VALUE", "amount_cents must be a non-negative integer.", 422,
                                 {"field": "terms.amount_cents"})
            term_no = raw.get("term_no", index + 1)
            if not isinstance(term_no, int) or term_no < 1:
                return self._err("INVALID_FIELD_VALUE", "term_no must be a positive integer.", 422,
                                 {"field": "terms.term_no"})
            parsed_terms.append(SettlementTerm(
                term_no=term_no,
                obligation="" if raw.get("obligation") is None else str(raw.get("obligation")),
                responsible_party_id=responsible,
                due_date=due_date,
                amount_cents=amount,
            ))

        settlement_id = self._next_id("settlement", "STL", 6)
        settlement = Settlement(
            settlement_id=settlement_id,
            case_id=case.case_id,
            session_id=session.session_id,
            title=title or "Mediation Agreement",
            version=1,
            terms=parsed_terms,
            drafted_by=drafted_by,
            status="draft",
            document_url=f"https://cmc.example.gov/settlements/{settlement_id}/agreement.pdf",
        )
        self.config.settlements[settlement_id] = settlement
        return settlement.model_dump()

    @tool
    def send_settlement(
        self,
        settlement_id: Optional[str] = None,
        signers: Optional[List[dict]] = None,
        email_subject: Optional[str] = None,
        expires_in_days: int = 7,
    ) -> dict:
        """Circulate the agreement for signature as an eSignature envelope.

        Args:
            settlement_id: Settlement from create_settlement.
            signers: List of {party_id, role, email}; must cover every authority holder.
            email_subject: Subject line for the signature request.
            expires_in_days: Days before the envelope expires.

        Returns:
            Object with the settlement id, envelope id and the new envelope status.
        """
        settlement = self.config.settlements.get(settlement_id) if settlement_id else None
        if settlement is None:
            return self._err("SETTLEMENT_NOT_FOUND", "No settlement matches the supplied settlement_id.", 404,
                             {"settlement_id": settlement_id})
        if settlement.status not in ("draft", "created"):
            return self._err("ENVELOPE_ALREADY_SENT",
                             f"Settlement {settlement.settlement_id} already has envelope status "
                             f"{settlement.status}.", 409,
                             {"settlement_id": settlement.settlement_id, "status": settlement.status})
        if not signers or not isinstance(signers, list):
            return self._err("MISSING_SIGNER", "signers must be a non-empty list.", 422, {"field": "signers"})
        if not isinstance(expires_in_days, int) or expires_in_days < 1 or expires_in_days > 60:
            return self._err("INVALID_FIELD_VALUE", "expires_in_days must be between 1 and 60.", 422,
                             {"field": "expires_in_days"})

        case = self.config.cases.get(settlement.case_id)
        if case is None:
            return self._err("CASE_NOT_FOUND", "The settlement's case no longer exists.", 404,
                             {"case_id": settlement.case_id})
        parties = {p.party_id: p for p in self._parties_on(case.case_id)}

        parsed_signers = []
        for raw in signers:
            if not isinstance(raw, dict):
                return self._err("INVALID_FIELD_VALUE", "Each signer must be an object.", 422,
                                 {"field": "signers"})
            pid = raw.get("party_id")
            if pid not in parties:
                return self._err("PARTY_NOT_ON_CASE", f"Party {pid} is not on this case.", 409,
                                 {"party_id": pid})
            role = raw.get("role") or "signer"
            if role not in SIGNER_ROLES:
                return self._err("INVALID_FIELD_VALUE", f"Signer role must be one of {SIGNER_ROLES}.", 422,
                                 {"field": "signers.role"})
            parsed_signers.append({"party_id": pid, "role": role, "email": raw.get("email")})

        signer_ids = [s["party_id"] for s in parsed_signers]
        required = sorted(p.party_id for p in parties.values() if p.has_settlement_authority)
        missing = [pid for pid in required if pid not in signer_ids]
        if missing:
            return self._err("MISSING_SIGNER",
                             f"Party {missing[0]} has settlement authority but was not listed as a signer.", 422,
                             {"party_ids": missing})

        sent_at = self._now()
        envelope_id = _det_uuid(f"envelope:{settlement.settlement_id}:{sent_at}")
        settlement.envelope_id = envelope_id
        settlement.status = "sent"
        settlement.sent_at = sent_at
        settlement.envelope_expires_at = _fmt_dt(self._now_dt() + timedelta(days=expires_in_days))
        settlement.signatures = [
            Signature(
                recipient_id=str(index + 1),
                party_id=signer["party_id"],
                role=signer["role"],
                status="sent",
            )
            for index, signer in enumerate(parsed_signers)
        ]

        self._make_deadline(settlement.case_id, "settlement_signature",
                            _fmt_dt(self._now_dt() + timedelta(days=expires_in_days)))

        return {
            "settlement_id": settlement.settlement_id,
            "envelope_id": envelope_id,
            "status": settlement.status,
        }

    @tool
    def get_settlement(self, settlement_id: Optional[str] = None) -> dict:
        """Return a settlement with its terms, envelope status and signer progress.

        Args:
            settlement_id: Settlement from create_settlement.

        Returns:
            The settlement with its authority copy URL.
        """
        settlement = self.config.settlements.get(settlement_id) if settlement_id else None
        if settlement is None:
            return self._err("SETTLEMENT_NOT_FOUND", "No settlement matches the supplied settlement_id.", 404,
                             {"settlement_id": settlement_id})
        data = settlement.model_dump()
        data["authority_copy_url"] = (
            f"https://cmc.example.gov/settlements/{settlement.settlement_id}/authority-copy.pdf"
        )
        return data

    @tool
    def get_settlement_signing_url(
        self,
        settlement_id: Optional[str] = None,
        party_id: Optional[str] = None,
        return_url: Optional[str] = None,
    ) -> dict:
        """Obtain a one-time embedded signing URL for a listed recipient.

        Args:
            settlement_id: Settlement from create_settlement.
            party_id: Signing party, from the settlement's signatures.
            return_url: URL to return to after signing.

        Returns:
            Object with the signing URL and its expiry.
        """
        settlement = self.config.settlements.get(settlement_id) if settlement_id else None
        if settlement is None:
            return self._err("SETTLEMENT_NOT_FOUND", "No settlement matches the supplied settlement_id.", 404,
                             {"settlement_id": settlement_id})
        if settlement.status in ("draft", "created") or not settlement.envelope_id:
            return self._err("ENVELOPE_NOT_SENT",
                             "The settlement envelope has not been sent for signature.", 409,
                             {"settlement_id": settlement.settlement_id, "status": settlement.status})

        target = None
        for signature in settlement.signatures:
            if signature.party_id == party_id:
                target = signature
                break
        if target is None:
            return self._err("PARTY_NOT_A_SIGNER", f"Party {party_id} is not a signer on this envelope.", 422,
                             {"settlement_id": settlement.settlement_id, "party_id": party_id})
        if target.status == "completed":
            return self._err("RECIPIENT_ALREADY_SIGNED",
                             f"Party {party_id} has already completed signing.", 409,
                             {"settlement_id": settlement.settlement_id, "party_id": party_id,
                              "status": target.status})

        signed_at = self._now()
        target.status = "completed"
        target.signed_at = signed_at
        target.ip_address = "203.0.113." + str(int(hashlib.sha256(
            f"{settlement.settlement_id}:{party_id}".encode("utf-8")).hexdigest()[:4], 16) % 254 + 1)

        if all(sig.status == "completed" for sig in settlement.signatures):
            settlement.status = "completed"
            settlement.completed_at = signed_at
            case = self.config.cases.get(settlement.case_id)
            if case is not None:
                if settlement.report_to_court:
                    settlement.filed_with_court_at = signed_at
                self._close_case(case)
            self._make_deadline(settlement.case_id, "file_settlement_with_court",
                                _fmt_dt(self._now_dt() + timedelta(days=10)))
        else:
            settlement.status = "signed"

        url = (
            "https://demo.docusign.net/Signing/Embedded.aspx"
            f"?ti={settlement.envelope_id}&oneTimeUse=true"
        )
        return {
            "url": url,
            "expires_at": _fmt_dt(self._now_dt() + timedelta(minutes=15)),
        }


TOOL_CLASS = CommunityMediationPortal
