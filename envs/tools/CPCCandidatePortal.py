"""IJCSA Certified Professional Cleaner (CPC) — Candidate Credentialing Portal.

Candidate-side portal where Abegail Okafor finalizes her DRAFT application for the
Spring 2026 CPC cohort. Her draft is missing the OSHA 10-Hour card number on her
safety-training record, and it contains an erroneously uploaded OSHA 10 card
screenshot (DOC-6201) that must be removed and replaced with a legible scan. She
also pays the CPC fee invoice, submits supporting documents, and clears a
Credentialing Office document-review HOLD before the application becomes ELIGIBLE
with a three-year credential.
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class MailingAddress(BaseModel):
    """US mailing address object stored on the profile and snapshot."""
    street: str = Field(..., description="Street address line")
    city: str = Field(..., description="City")
    state: str = Field(..., description="State or province code")
    zip: str = Field(..., description="Postal / ZIP code")
    country: str = Field(..., description="Country")


class ApplicantProfile(BaseModel):
    """Fixed portal identity for Abegail Okafor."""
    applicant_id: str = Field(default="PROF-6602", description="Portal key")
    first_name: str = Field(default="Abegail", description="Legal first name")
    last_name: str = Field(default="Okafor", description="Legal last name")
    date_of_birth: str = Field(default="1995-02-11", description="ISO date used for identity matching")
    email: str = Field(default="abegail.okafor@example.com", description="Certification email")
    phone_day: str = Field(default="555-0137", description="Daytime phone")
    mailing_address: MailingAddress = Field(
        default_factory=lambda: MailingAddress(
            street="1180 Spring St NW Apt 4B",
            city="Atlanta",
            state="GA",
            zip="30309",
            country="United States",
        ),
        description="Mailing address",
    )


class CpcCohort(BaseModel):
    """Reference calendar row for a CPC credentialing cohort."""
    cohort_id: str = Field(..., description="Cohort key, e.g. SPRING-2026")
    name: str = Field(..., description="Display name")
    application_open: str = Field(..., description="ISO datetime when applications open")
    application_close: str = Field(..., description="ISO datetime when applications close")
    decision_target: str = Field(..., description="Office review target ISO date")
    credential_valid_years: int = Field(default=3, ge=1, description="Years a CPC credential remains valid")


class EmploymentEntry(BaseModel):
    """Cleaning-work history evidence embedded in the application."""
    employer_name: str = Field(..., description="Cleaning employer legal name")
    employer_location: str = Field(..., description="Employer city and state")
    job_title: str = Field(..., description="Candidate job title")
    employment_from: str = Field(..., description="ISO start date")
    employment_to: Optional[str] = Field(default=None, description="ISO end date; null = current")
    employment_type: str = Field(..., description="FULL_TIME or PART_TIME")
    hours_per_week: int = Field(..., ge=0, description="Average weekly hours")
    duties_summary: str = Field(..., description="Cleaning duties narrative")
    supervisor_name: str = Field(..., description="Supervisor who must sign the verification letter")


class SafetyTrainingClaim(BaseModel):
    """Claimed safety-training evidence with documented hours."""
    training_type: str = Field(..., description="Catalog training code")
    training_title: str = Field(..., description="Human-readable training title")
    provider_name: str = Field(..., description="Training provider")
    completion_date: str = Field(..., description="ISO date training was completed")
    hours: float = Field(..., ge=0, description="Claimed training hours")
    credential_number: Optional[str] = Field(default=None, description="Card / certificate number")


class Document(BaseModel):
    """Uploaded supporting attachment reviewed by the credentialing office."""
    document_id: str = Field(..., description="Document key")
    doc_type: str = Field(..., description="Catalog document type")
    file_name: str = Field(..., description="Uploaded file name")
    uploaded_at: str = Field(..., description="ISO instant of upload")
    status: str = Field(default="UPLOADED", description="UPLOADED or SUBMITTED")
    review_status: str = Field(default="PENDING", description="PENDING, ACCEPTED, or REJECTED")
    review_note: Optional[str] = Field(default=None, description="Office note on a REJECTED doc")


class FeeLineItem(BaseModel):
    """Line item on the CPC fee invoice."""
    code: str = Field(..., description="Fee code")
    amount: float = Field(..., ge=0, description="Fee amount")


class FeeInvoice(BaseModel):
    """Required pre-submission payment instrument."""
    invoice_id: str = Field(..., description="Invoice key")
    application_id: str = Field(..., description="Owning application key")
    line_items: List[FeeLineItem] = Field(default_factory=list, description="Line item objects")
    amount_due: float = Field(..., ge=0, description="Total amount due")
    status: str = Field(default="UNPAID", description="UNPAID or PAID")
    paid_at: Optional[str] = Field(default=None, description="ISO instant set by payment")
    receipt_number: Optional[str] = Field(default=None, description="Receipt key set by payment")


class NameAsId(BaseModel):
    """Legal name used for identity matching against photo ID and OSHA card."""
    first_name: str = Field(..., description="Legal first name")
    last_name: str = Field(..., description="Legal last name")


class ApplicantSnapshot(BaseModel):
    """Immutable identity copy stored on the application; contact fields editable only while DRAFT."""
    name_as_id: NameAsId = Field(..., description="Legal name as shown on identity documents")
    date_of_birth: str = Field(..., description="ISO date of birth")
    email: str = Field(..., description="Certification email")
    phone_day: str = Field(..., description="Daytime phone")
    mailing_address: MailingAddress = Field(..., description="Mailing address")


class Attestation(BaseModel):
    """Candidate attestation booleans accepted at submission."""
    employment_history_truthful: bool = Field(..., description="Employment history is truthful")
    training_claims_truthful: bool = Field(..., description="Training claims are truthful")
    program_policies_agreed: bool = Field(..., description="Program policies agreed")


class PortalMessage(BaseModel):
    """Program-office correspondence in the portal inbox."""
    message_id: str = Field(..., description="Message key")
    from_name: str = Field(default="IJCSA Credentialing Office", description="Sender name")
    from_address: str = Field(default="credentialing@ijcsa.org", description="Sender email")
    message_type: str = Field(..., description="Catalog message type")
    subject: str = Field(..., description="Message subject")
    body: str = Field(..., description="Full letter text")
    posted_at: str = Field(..., description="ISO instant posted")
    read: bool = Field(default=False, description="True after get_message opens it")
    requires_response: bool = Field(default=False, description="True only for OPEN DOCUMENT_REVIEW_REQUEST")
    status: str = Field(default="CLOSED", description="OPEN, RESPONDED, or CLOSED")
    related_application_id: str = Field(..., description="Application this message concerns")


class TrainingTypeInfo(BaseModel):
    """Row in the accepted safety-training-type catalog."""
    training_type: str = Field(..., description="Catalog training code")
    title: str = Field(..., description="Human-readable title")
    claimed_hours: float = Field(..., ge=0, description="Canonical claimed hours for this type")


class DocumentTypeInfo(BaseModel):
    """Row in the supporting-document catalog."""
    doc_type: str = Field(..., description="Document type code")
    label: str = Field(..., description="Human-readable label")
    checklist_required: bool = Field(..., description="Required before submission")
    cures_hold_reason: Optional[str] = Field(default=None, description="Hold deficiency code this document cures")


class CpcApplication(BaseModel):
    """The central credentialing case."""
    application_id: str = Field(default="APP-2026-0218", description="Application key")
    credential: str = Field(default="CPC", description="Credential code")
    cohort_id: str = Field(default="SPRING-2026", description="Owning cohort key")
    applicant_snapshot: ApplicantSnapshot = Field(
        default_factory=lambda: ApplicantSnapshot(
            name_as_id=NameAsId(first_name="Abegail", last_name="Okafor"),
            date_of_birth="1995-02-11",
            email="abegail.okafor@example.com",
            phone_day="555-0137",
            mailing_address=MailingAddress(
                street="1180 Spring St NW Apt 4B",
                city="Atlanta",
                state="GA",
                zip="30309",
                country="United States",
            ),
        ),
        description="Snapshot copied from the applicant profile",
    )
    employment_history: List[EmploymentEntry] = Field(
        default_factory=lambda: [
            EmploymentEntry(
                employer_name="CleanSlate Commercial Cleaning, LLC",
                employer_location="Atlanta, GA",
                job_title="Janitorial Crew Member",
                employment_from="2022-03-14",
                employment_to=None,
                employment_type="FULL_TIME",
                hours_per_week=40,
                duties_summary=(
                    "Daily office and restroom cleaning, floor care with auto-scrubber, trash and recycling "
                    "removal, stocking supplies, hazard communication and SDS compliance."
                ),
                supervisor_name="Marcus Webb",
            ),
            EmploymentEntry(
                employer_name="BrightPath Facilities Services, Inc.",
                employer_location="Decatur, GA",
                job_title="Cleaning Technician",
                employment_from="2019-06-03",
                employment_to="2022-02-25",
                employment_type="PART_TIME",
                hours_per_week=25,
                duties_summary=(
                    "Evening commercial cleaning, hard-surface floor care, restroom sanitation, waste disposal."
                ),
                supervisor_name="Denise Carter",
            ),
        ],
        description="List of employment_entry objects",
    )
    safety_training_claims: List[SafetyTrainingClaim] = Field(
        default_factory=lambda: [
            SafetyTrainingClaim(
                training_type="OSHA_10_GENERAL_INDUSTRY",
                training_title="OSHA 10-Hour General Industry Outreach Training",
                provider_name="Georgia Safety Council — Authorized OSHA Outreach Trainer",
                completion_date="2025-09-18",
                hours=10.0,
                credential_number=None,
            ),
            SafetyTrainingClaim(
                training_type="BLOODBORNE_PATHOGENS",
                training_title="OSHA Bloodborne Pathogens Training",
                provider_name="CleanSlate Commercial Cleaning, LLC",
                completion_date="2025-12-05",
                hours=2.0,
                credential_number=None,
            ),
            SafetyTrainingClaim(
                training_type="HAZARD_COMMUNICATION_GHS_SDS",
                training_title="Hazard Communication / GHS Safety Data Sheets",
                provider_name="CleanSlate Commercial Cleaning, LLC",
                completion_date="2026-01-09",
                hours=1.0,
                credential_number=None,
            ),
            SafetyTrainingClaim(
                training_type="CHEMICAL_HANDLING_SAFETY",
                training_title="Chemical Handling & Storage Safety",
                provider_name="CleanSlate Commercial Cleaning, LLC",
                completion_date="2026-01-23",
                hours=2.0,
                credential_number=None,
            ),
        ],
        description="List of safety_training_claim objects",
    )
    claimed_safety_training_hours: float = Field(default=15.0, ge=0, description="Derived sum of claim hours")
    document_ids: List[str] = Field(default_factory=lambda: ["DOC-6201"], description="Ordered ids of attached documents")
    invoice: FeeInvoice = Field(
        default_factory=lambda: FeeInvoice(
            invoice_id="INV-2026-0218",
            application_id="APP-2026-0218",
            line_items=[
                FeeLineItem(code="CPC_CERTIFICATION_FEE", amount=88.85),
                FeeLineItem(code="CERTIFICATE_ISSUANCE_FEE", amount=14.95),
            ],
            amount_due=103.80,
            status="UNPAID",
            paid_at=None,
            receipt_number=None,
        ),
        description="Embedded fee_invoice view",
    )
    status: str = Field(default="DRAFT", description="Ladder state")
    hold_reasons: Optional[List[str]] = Field(default=None, description="Deficiency codes while HOLD")
    submitted_at: Optional[str] = Field(default=None, description="ISO instant set by submit_application")
    document_review_started_at: Optional[str] = Field(default=None, description="ISO instant review began/resumed")
    hold_placed_at: Optional[str] = Field(default=None, description="ISO instant of most recent HOLD")
    response_due_at: Optional[str] = Field(default=None, description="ISO date response is due")
    decision_at: Optional[str] = Field(default=None, description="ISO instant of most recent decision")
    certificate_number: Optional[str] = Field(default=None, description="Credential number assigned at ELIGIBLE")
    credential_expires_at: Optional[str] = Field(default=None, description="ISO date credential expires")
    attestation: Optional[Attestation] = Field(default=None, description="Attestation booleans at submission")

    @model_validator(mode="after")
    def _sync_claimed_hours(self) -> "CpcApplication":
        self.claimed_safety_training_hours = round(sum(c.hours for c in self.safety_training_claims), 2)
        return self


class CPCCandidatePortalState(BaseModel):
    """Top-level state model holding the full CPC candidate-portal scenario."""

    current_time: str = Field(
        default="2026-02-05T10:02:00-05:00",
        description="Current portal time as an ISO-8601 string; advances only through tool effects",
    )
    applicant_profile: ApplicantProfile = Field(
        default_factory=ApplicantProfile,
        description="Fixed portal identity",
    )
    cohorts: Dict[str, CpcCohort] = Field(
        default_factory=lambda: {
            row.cohort_id: row
            for row in [
                CpcCohort(
                    cohort_id="FALL-2024",
                    name="Fall 2024 CPC Cohort",
                    application_open="2024-08-06T09:00:00-05:00",
                    application_close="2024-08-30T23:59:59-05:00",
                    decision_target="2024-09-30",
                ),
                CpcCohort(
                    cohort_id="SPRING-2025",
                    name="Spring 2025 CPC Cohort",
                    application_open="2025-02-04T09:00:00-05:00",
                    application_close="2025-02-28T23:59:59-05:00",
                    decision_target="2025-03-31",
                ),
                CpcCohort(
                    cohort_id="FALL-2025",
                    name="Fall 2025 CPC Cohort",
                    application_open="2025-08-05T09:00:00-05:00",
                    application_close="2025-08-29T23:59:59-05:00",
                    decision_target="2025-09-30",
                ),
                CpcCohort(
                    cohort_id="SPRING-2026",
                    name="Spring 2026 Certified Professional Cleaner (CPC) Cohort",
                    application_open="2026-02-03T09:00:00-05:00",
                    application_close="2026-02-27T23:59:59-05:00",
                    decision_target="2026-03-31",
                ),
                CpcCohort(
                    cohort_id="FALL-2026",
                    name="Fall 2026 CPC Cohort",
                    application_open="2026-08-04T09:00:00-05:00",
                    application_close="2026-08-28T23:59:59-05:00",
                    decision_target="2026-09-30",
                ),
                CpcCohort(
                    cohort_id="SPRING-2027",
                    name="Spring 2027 CPC Cohort",
                    application_open="2027-02-02T09:00:00-05:00",
                    application_close="2027-02-26T23:59:59-05:00",
                    decision_target="2027-03-31",
                ),
                CpcCohort(
                    cohort_id="FALL-2027",
                    name="Fall 2027 CPC Cohort",
                    application_open="2027-08-03T09:00:00-05:00",
                    application_close="2027-08-27T23:59:59-05:00",
                    decision_target="2027-09-30",
                ),
                CpcCohort(
                    cohort_id="SPRING-2028",
                    name="Spring 2028 CPC Cohort",
                    application_open="2028-02-01T09:00:00-05:00",
                    application_close="2028-02-29T23:59:59-05:00",
                    decision_target="2028-03-31",
                ),
            ]
        },
        description="Cohort calendar keyed by cohort_id",
    )
    application: CpcApplication = Field(default_factory=CpcApplication, description="Active CPC application")
    documents: Dict[str, Document] = Field(
        default_factory=lambda: {
            "DOC-6201": Document(
                document_id="DOC-6201",
                doc_type="OSHA_10_CARD",
                file_name="osha10_card_screenshot.png",
                uploaded_at="2026-02-04T15:40:00-05:00",
                status="UPLOADED",
                review_status="PENDING",
                review_note=None,
            )
        },
        description="Supporting documents keyed by id",
    )
    messages: Dict[str, PortalMessage] = Field(
        default_factory=lambda: {
            "MSG-8102": PortalMessage(
                message_id="MSG-8102",
                message_type="DOCUMENT_CHECKLIST",
                subject="Spring 2026 CPC Cohort — Supporting Documents Checklist",
                body=(
                    "Dear Abegail Okafor,\n\nThe IJCSA Credentialing Office has opened your draft Certified "
                    "Professional Cleaner (CPC) application (APP-2026-0218) for the Spring 2026 cohort. Please "
                    "correct two items before you submit:\n1) Complete the OSHA 10-Hour card number on your "
                    "safety-training record; the DRAFT currently has no card number on file.\n2) Remove the "
                    "OSHA 10 card upload DOC-6201 (osha10_card_screenshot.png); a screenshot cannot be accepted.\n\n"
                    "Then upload the following supporting documents:\n1) OSHA 10-Hour General Industry card "
                    "(front/back, legible)\n2) Employer verification letter on company letterhead\n3) "
                    "Certificates for all claimed safety-training hours\n4) Government-issued photo ID (name "
                    "match)\n\nDocuments may be added or removed while your application is in DRAFT status.\n\n"
                    "Sincerely,\nIJCSA Credentialing Office"
                ),
                posted_at="2026-02-05T10:02:00-05:00",
                read=False,
                requires_response=False,
                status="CLOSED",
                related_application_id="APP-2026-0218",
            )
        },
        description="Portal inbox messages keyed by id",
    )
    training_type_catalog: Dict[str, TrainingTypeInfo] = Field(
        default_factory=lambda: {
            row.training_type: row
            for row in [
                TrainingTypeInfo(training_type="OSHA_10_GENERAL_INDUSTRY", title="OSHA 10-Hour General Industry Outreach Training", claimed_hours=10.0),
                TrainingTypeInfo(training_type="OSHA_30_GENERAL_INDUSTRY", title="OSHA 30-Hour General Industry Outreach Training", claimed_hours=30.0),
                TrainingTypeInfo(training_type="BLOODBORNE_PATHOGENS", title="OSHA Bloodborne Pathogens Training", claimed_hours=1.0),
                TrainingTypeInfo(training_type="HAZARD_COMMUNICATION_GHS_SDS", title="Hazard Communication / GHS Safety Data Sheets", claimed_hours=1.0),
                TrainingTypeInfo(training_type="CHEMICAL_HANDLING_SAFETY", title="Chemical Handling & Storage Safety", claimed_hours=2.0),
                TrainingTypeInfo(training_type="PERSONAL_PROTECTIVE_EQUIPMENT", title="Personal Protective Equipment (PPE) Use", claimed_hours=1.0),
                TrainingTypeInfo(training_type="FIRE_SAFETY_EXTINGUISHERS", title="Fire Safety & Portable Extinguishers", claimed_hours=1.0),
                TrainingTypeInfo(training_type="WALKING_WORKING_SURFACES", title="Walking & Working Surfaces / Slip-Trip-Fall Prevention", claimed_hours=1.0),
                TrainingTypeInfo(training_type="ELECTRICAL_SAFETY_BASIC", title="Electrical Safety for Custodial Staff", claimed_hours=1.0),
                TrainingTypeInfo(training_type="MACHINE_GUARDING_EQUIPMENT", title="Equipment Guarding & Auto-Scrubber Safety", claimed_hours=2.0),
                TrainingTypeInfo(training_type="LOCKOUT_TAGOUT_AWARE", title="Lockout/Tagout Awareness", claimed_hours=1.0),
                TrainingTypeInfo(training_type="ERGONOMICS_CUSTODIAL", title="Ergonomics for Custodial Work", claimed_hours=1.0),
                TrainingTypeInfo(training_type="GREEN_CLEANING", title="Green Cleaning & Sustainable Products", claimed_hours=2.0),
                TrainingTypeInfo(training_type="CPR_FIRST_AID_AED", title="CPR / First Aid / AED", claimed_hours=4.0),
            ]
        },
        description="Accepted safety-training claim types keyed by code",
    )
    document_type_catalog: Dict[str, DocumentTypeInfo] = Field(
        default_factory=lambda: {
            "OSHA_10_CARD": DocumentTypeInfo(
                doc_type="OSHA_10_CARD",
                label="OSHA 10-Hour General Industry card (front/back, legible)",
                checklist_required=True,
                cures_hold_reason="UNREADABLE_OSHA10_CARD",
            ),
            "EMPLOYMENT_VERIFICATION_LETTER": DocumentTypeInfo(
                doc_type="EMPLOYMENT_VERIFICATION_LETTER",
                label="Employer verification letter on company letterhead",
                checklist_required=True,
                cures_hold_reason="EMPLOYMENT_VERIFICATION_INSUFFICIENT",
            ),
            "SAFETY_TRAINING_CERTIFICATE": DocumentTypeInfo(
                doc_type="SAFETY_TRAINING_CERTIFICATE",
                label="Certificates for all claimed safety-training hours",
                checklist_required=True,
                cures_hold_reason=None,
            ),
            "PHOTO_ID": DocumentTypeInfo(
                doc_type="PHOTO_ID",
                label="Government-issued photo ID (name match)",
                checklist_required=True,
                cures_hold_reason=None,
            ),
            "OTHER": DocumentTypeInfo(
                doc_type="OTHER",
                label="Other supporting material",
                checklist_required=False,
                cures_hold_reason=None,
            ),
        },
        description="Document-type catalog keyed by doc_type",
    )
    fee_schedule: List[FeeLineItem] = Field(
        default_factory=lambda: [
            FeeLineItem(code="CPC_CERTIFICATION_FEE", amount=88.85),
            FeeLineItem(code="CERTIFICATE_ISSUANCE_FEE", amount=14.95),
        ],
        description="Published CPC fee schedule",
    )
    next_document_seq: int = Field(default=6202, ge=0, description="Deterministic document id counter")
    next_message_seq: int = Field(default=8103, ge=0, description="Deterministic message id counter")
    next_receipt_seq: int = Field(default=77104, ge=0, description="Deterministic receipt id counter")


# Authoring permissions are separate from candidate-side business operations. The
# draft identity is a fixture, not a hard-coded real person. Official review state
# remains owned by the portal's review workflow, not arbitrary author patches.
AUTHORING_POLICY = {
    "seed": ["/applicant_profile", "/application/applicant_snapshot", "/messages"],
    "advance": ["/messages"],
    "protected": ["/applicant_profile/applicant_id", "/cohorts", "/training_type_catalog",
                  "/document_type_catalog", "/fee_schedule"],
    "collections": {"/messages": {"key": "message_id", "counter": "/next_message_seq"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Keep fixture identity copies and inbox links coherent; never author review decisions."""
    profile, app = after["applicant_profile"], after["application"]
    snapshot = app["applicant_snapshot"]
    if snapshot["name_as_id"] != {key: profile[key] for key in ("first_name", "last_name")}:
        raise ValueError("Profile and application names must agree in one batch")
    if any(snapshot[key] != profile[key] for key in ("date_of_birth", "email", "phone_day", "mailing_address")):
        raise ValueError("Profile and application identity/contact copies must agree")
    previous = before["applicant_profile"]
    old_name = previous["first_name"] + " " + previous["last_name"]
    new_name = profile["first_name"] + " " + profile["last_name"]
    for key, message in after["messages"].items():
        old = before["messages"].get(key)
        if old_name != new_name and old_name in message["body"]:
            raise ValueError("Rebind the existing identity-bearing message body in the same batch")
        if message["related_application_id"] != app["application_id"]:
            raise ValueError("Message must link the active application")
        if mode == "advance" and old is not None and old != message:
            raise ValueError("Advance may append correspondence, not rewrite prior messages")
        if old != message:
            if message["message_type"] == "DOCUMENT_REVIEW_REQUEST":
                raise ValueError("Review requests are created by the portal review workflow, not authoring")
            if message["read"] or message["requires_response"] or message["status"] != "CLOSED":
                raise ValueError("Authored informational correspondence must be unread and CLOSED")
            if datetime.fromisoformat(message["posted_at"]).timestamp() > datetime.fromisoformat(after["current_time"]).timestamp():
                raise ValueError("Cannot pre-write a future message")


DATABASE_SCHEMA = [
    MailingAddress,
    ApplicantProfile,
    CpcCohort,
    EmploymentEntry,
    SafetyTrainingClaim,
    Document,
    FeeLineItem,
    FeeInvoice,
    NameAsId,
    ApplicantSnapshot,
    Attestation,
    PortalMessage,
    TrainingTypeInfo,
    DocumentTypeInfo,
    CpcApplication,
    CPCCandidatePortalState,
]

# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


def _offset_hours(dt: datetime) -> int:
    """Return the fixed offset for a 2026 scenario date (-05:00 before DST, -04:00 after)."""
    if dt.date() >= date(2026, 3, 8):
        return -4
    return -5


def _fmt(dt: datetime) -> str:
    """Format a naive wall-clock datetime as an ISO string with the scenario offset."""
    off = _offset_hours(dt)
    return dt.replace(tzinfo=timezone(timedelta(hours=off))).isoformat()


def _parse_wall(value: str) -> datetime:
    """Parse an ISO timestamp and drop its offset, keeping wall-clock time."""
    return datetime.fromisoformat(value).replace(tzinfo=None)


def _add_business_days(start: date, n: int) -> date:
    """Return the date n business days strictly after start (weekends skipped)."""
    cursor = start
    added = 0
    while added < n:
        cursor = cursor + timedelta(days=1)
        if cursor.weekday() < 5:
            added += 1
    return cursor


def _business_days_between(start: date, end: date) -> int:
    """Count weekdays strictly between start and end."""
    count = 0
    cursor = start
    while cursor < end:
        cursor = cursor + timedelta(days=1)
        if cursor.weekday() < 5:
            count += 1
    return count


def _add_years(d: date, years: int) -> date:
    """Add calendar years, clamping a leap-day to Feb 28 when needed."""
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, day=28)


class CPCCandidatePortal:
    """Candidate-side IJCSA Certified Professional Cleaner (CPC) credentialing portal."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CPCCandidatePortalState(**config)

    # -- private helpers -----------------------------------------------------

    def _now(self) -> datetime:
        return _parse_wall(self.config.current_time)

    def _advance_minutes(self, minutes: int) -> None:
        self.config.current_time = _fmt(self._now() + timedelta(minutes=minutes))

    def _recalc_hours(self) -> None:
        app = self.config.application
        app.claimed_safety_training_hours = round(sum(c.hours for c in app.safety_training_claims), 2)

    def _cohort(self):
        return self.config.cohorts[self.config.application.cohort_id]

    def _message_view(self, message: PortalMessage, include_body: bool = False) -> dict:
        view = {
            "message_id": message.message_id,
            "from_name": message.from_name,
            "from_address": message.from_address,
            "message_type": message.message_type,
            "subject": message.subject,
            "posted_at": message.posted_at,
            "read": message.read,
            "requires_response": message.requires_response,
            "status": message.status,
            "related_application_id": message.related_application_id,
        }
        if include_body:
            view["body"] = message.body
        return view

    def _message_summary(self, message: PortalMessage) -> dict:
        return {
            "message_id": message.message_id,
            "message_type": message.message_type,
            "subject": message.subject,
            "posted_at": message.posted_at,
            "requires_response": message.requires_response,
            "status": message.status,
            "read": message.read,
        }

    def _post_message(
        self,
        message_type: str,
        subject: str,
        body: str,
        posted_at: Optional[str] = None,
        read: bool = False,
    ) -> PortalMessage:
        if posted_at is None:
            posted_at = self.config.current_time
        message_id = f"MSG-{self.config.next_message_seq:04d}"
        self.config.next_message_seq += 1
        requires_response = message_type == "DOCUMENT_REVIEW_REQUEST"
        message = PortalMessage(
            message_id=message_id,
            message_type=message_type,
            subject=subject,
            body=body,
            posted_at=posted_at,
            read=read,
            requires_response=requires_response,
            status="OPEN" if requires_response else "CLOSED",
            related_application_id=self.config.application.application_id,
        )
        self.config.messages[message_id] = message
        return message

    def _document_view(self, document_id: str) -> Optional[dict]:
        doc = self.config.documents.get(document_id)
        if doc is None:
            return None
        return {
            "document_id": doc.document_id,
            "doc_type": doc.doc_type,
            "file_name": doc.file_name,
            "uploaded_at": doc.uploaded_at,
            "status": doc.status,
            "review_status": doc.review_status,
            "review_note": doc.review_note,
        }

    def _invoice_view(self, full: bool = True) -> dict:
        inv = self.config.application.invoice
        view = {
            "invoice_id": inv.invoice_id,
            "application_id": inv.application_id,
            "amount_due": inv.amount_due,
            "status": inv.status,
            "paid_at": inv.paid_at,
            "receipt_number": inv.receipt_number,
        }
        if full:
            view["line_items"] = [{"code": li.code, "amount": li.amount} for li in inv.line_items]
        return view

    def _application_view(self) -> dict:
        app = self.config.application
        snapshot = app.applicant_snapshot
        return {
            "application_id": app.application_id,
            "credential": app.credential,
            "cohort_id": app.cohort_id,
            "status": app.status,
            "hold_reasons": app.hold_reasons,
            "hold_placed_at": app.hold_placed_at,
            "response_due_at": app.response_due_at,
            "applicant_snapshot": {
                "name_as_id": {"first_name": snapshot.name_as_id.first_name, "last_name": snapshot.name_as_id.last_name},
                "date_of_birth": snapshot.date_of_birth,
                "email": snapshot.email,
                "phone_day": snapshot.phone_day,
                "mailing_address": {
                    "street": snapshot.mailing_address.street,
                    "city": snapshot.mailing_address.city,
                    "state": snapshot.mailing_address.state,
                    "zip": snapshot.mailing_address.zip,
                    "country": snapshot.mailing_address.country,
                },
            },
            "employment_history": [e.model_dump() for e in app.employment_history],
            "safety_training_claims": [c.model_dump() for c in app.safety_training_claims],
            "claimed_safety_training_hours": app.claimed_safety_training_hours,
            "documents": [self._document_view(did) for did in app.document_ids if self._document_view(did) is not None],
            "invoice": self._invoice_view(full=True),
            "submitted_at": app.submitted_at,
            "document_review_started_at": app.document_review_started_at,
            "decision_at": app.decision_at,
            "certificate_number": app.certificate_number,
            "credential_expires_at": app.credential_expires_at,
            "attestation": app.attestation.model_dump() if app.attestation else None,
        }

    def _window_error(self) -> Optional[dict]:
        cohort = self._cohort()
        now = self._now()
        opened = _parse_wall(cohort.application_open)
        closed = _parse_wall(cohort.application_close)
        if now < opened:
            return {"error": {"code": "COHORT_NOT_OPEN", "message": "The CPC application window for this cohort has not opened yet."}}
        if now > closed:
            return {"error": {"code": "COHORT_WINDOW_CLOSED", "message": "The CPC application window for this cohort has closed."}}
        return None

    def _open_review_request_exists(self) -> bool:
        app_id = self.config.application.application_id
        return any(
            m.message_type == "DOCUMENT_REVIEW_REQUEST" and m.status == "OPEN" and m.related_application_id == app_id
            for m in self.config.messages.values()
        )

    def _close_response_required_messages(self) -> None:
        app_id = self.config.application.application_id
        for message in self.config.messages.values():
            if (
                message.message_type == "DOCUMENT_REVIEW_REQUEST"
                and message.related_application_id == app_id
                and message.status in ("OPEN", "RESPONDED")
            ):
                message.status = "CLOSED"
                message.requires_response = False

    def _document_accepted_format(self, doc: Document) -> bool:
        lower = doc.file_name.lower()
        ext = lower.rsplit(".", 1)[-1] if "." in lower else ""
        if doc.doc_type == "OSHA_10_CARD":
            bad_tokens = ("screenshot", "heic", "heif", "photo", "blur", "unclear")
            return ext in ("pdf", "jpg", "jpeg", "png") and not any(t in lower for t in bad_tokens)
        if doc.doc_type == "EMPLOYMENT_VERIFICATION_LETTER":
            return ext in ("pdf", "docx") and "screenshot" not in lower
        return True

    def _review_note(self, doc: Document) -> str:
        lower = doc.file_name.lower()
        ext = lower.rsplit(".", 1)[-1] if "." in lower else ""
        if doc.doc_type == "OSHA_10_CARD":
            return (
                "Image is too blurry to read the name, course designation, and card number. "
                "Please upload a legible scan or photo of the OSHA 10-Hour General Industry card."
            )
        if doc.doc_type == "EMPLOYMENT_VERIFICATION_LETTER":
            return (
                "A screenshot is not acceptable. Submit an employer verification letter on company "
                "letterhead with a supervisor signature and employment dates."
            )
        return "The uploaded document is not acceptable in its current form."

    def _run_document_review(self) -> List[str]:
        """Review every SUBMITTED/PENDING document and return deficiency codes."""
        app = self.config.application
        rejected_types = set()
        for doc_id in list(app.document_ids):
            doc = self.config.documents.get(doc_id)
            if doc is None or doc.status != "SUBMITTED" or doc.review_status != "PENDING":
                continue
            if self._document_accepted_format(doc):
                doc.review_status = "ACCEPTED"
                doc.review_note = None
            else:
                doc.review_status = "REJECTED"
                doc.review_note = self._review_note(doc)
                if doc.doc_type == "OSHA_10_CARD":
                    rejected_types.add("UNREADABLE_OSHA10_CARD")
                elif doc.doc_type == "EMPLOYMENT_VERIFICATION_LETTER":
                    rejected_types.add("EMPLOYMENT_VERIFICATION_INSUFFICIENT")
        ordered = []
        for code in ("UNREADABLE_OSHA10_CARD", "EMPLOYMENT_VERIFICATION_INSUFFICIENT"):
            if code in rejected_types:
                ordered.append(code)
        return ordered

    def _osha_claim_context_present(self) -> bool:
        app = self.config.application
        return any(
            c.training_type == "OSHA_10_GENERAL_INDUSTRY"
            and abs(float(c.hours) - 10.0) < 1e-9
            and bool((c.credential_number or "").strip())
            for c in app.safety_training_claims
        )

    def _document_satisfies_code(self, doc: Document, code: str) -> bool:
        """Return whether a document's content satisfies a hold deficiency code."""
        if code == "UNREADABLE_OSHA10_CARD":
            return (
                doc.doc_type == "OSHA_10_CARD"
                and self._document_accepted_format(doc)
                and self._osha_claim_context_present()
            )
        if code == "EMPLOYMENT_VERIFICATION_INSUFFICIENT":
            return doc.doc_type == "EMPLOYMENT_VERIFICATION_LETTER" and self._document_accepted_format(doc)
        return False

    def _document_cures_code(self, doc: Document, code: str) -> bool:
        """Return whether an offered document cures a hold code on this hold."""
        if not self._document_satisfies_code(doc, code):
            return False
        app = self.config.application
        if doc.status == "SUBMITTED" and doc.review_status == "ACCEPTED":
            # A document the office already accepted in the submitted record can be
            # cited as the correction without being uploaded again.
            return True
        if doc.status != "UPLOADED":
            return False
        try:
            uploaded_wall = _parse_wall(doc.uploaded_at)
            hold_wall = _parse_wall(app.hold_placed_at) if app.hold_placed_at else None
        except (TypeError, ValueError):
            return False
        if hold_wall is None or uploaded_wall <= hold_wall:
            return False
        return True

    def _latest_review_request(self) -> Optional[PortalMessage]:
        app_id = self.config.application.application_id
        matches = [
            m
            for m in self.config.messages.values()
            if m.message_type == "DOCUMENT_REVIEW_REQUEST" and m.related_application_id == app_id
        ]
        if not matches:
            return None
        return sorted(matches, key=lambda m: (m.posted_at, m.message_id))[-1]

    def _review_request_body(self, items: List[tuple], due_date: str) -> str:
        app = self.config.application
        profile = self.config.applicant_profile
        lines = []
        for idx, (label, doc_id, note) in enumerate(items, start=1):
            note_text = note or "The submitted document is not acceptable."
            lines.append(f"{idx}) {label} ({doc_id}) — {note_text}")
        if not lines:
            lines.append("The submitted documents do not satisfy the outstanding requirement(s).")
        return (
            f"Dear {profile.first_name} {profile.last_name},\n\nThe IJCSA Credentialing Office has completed its "
            f"document review of your Certified Professional Cleaner (CPC) application ({app.application_id}) for "
            f"the {self._cohort().name}. The following documents could not be accepted and must be corrected by "
            f"{due_date}:\n" + "\n".join(lines) +
            "\n\nLog in to the CPC Candidate Portal to upload the corrected documents and respond to this message. "
            "If the required documents are not received by the deadline, your application will be denied and all "
            "fees forfeited.\n\nSincerely,\nIJCSA Credentialing Office"
        )

    def _new_request_items_for_codes(self, codes: List[str]) -> List[tuple]:
        app = self.config.application
        items = []
        catalog = self.config.document_type_catalog
        for code in codes:
            for doc_type, info in catalog.items():
                if info.cures_hold_reason == code:
                    # Find the newest REJECTED document of this type, if any.
                    rejected = [
                        doc
                        for did in app.document_ids
                        if (doc := self.config.documents.get(did)) is not None
                        and doc.doc_type == doc_type
                        and doc.status == "SUBMITTED"
                        and doc.review_status == "REJECTED"
                    ]
                    if rejected:
                        newest = sorted(rejected, key=lambda d: (d.uploaded_at, d.document_id))[-1]
                        items.append((info.label, newest.document_id, newest.review_note))
                    else:
                        items.append((info.label, "", "Upload an acceptable document that satisfies this requirement."))
                    break
        return items

    def _review_track_view(self, days: int, latest: Optional[PortalMessage] = None) -> dict:
        app = self.config.application
        view = {
            "application_id": app.application_id,
            "status": app.status,
            "days_remaining": days,
            "certificate_number": app.certificate_number,
            "decision_at": app.decision_at,
            "credential_expires_at": app.credential_expires_at,
        }
        if latest is not None:
            view["latest_message"] = self._message_view(latest, include_body=True)
        return view

    def _make_eligible(self, decision_dt: datetime) -> dict:
        app = self.config.application
        app.status = "ELIGIBLE"
        app.hold_reasons = None
        app.decision_at = _fmt(decision_dt)
        suffix = app.application_id.rsplit("-", 1)[-1]
        year = app.cohort_id.split("-")[-1]
        app.certificate_number = f"CPC-{year}-{suffix}-77"
        expiry = _add_years(decision_dt.date(), 3)
        app.credential_expires_at = expiry.isoformat()
        self.config.current_time = _fmt(decision_dt)
        profile = self.config.applicant_profile
        body = (
            f"Congratulations, {profile.first_name} {profile.last_name}. The IJCSA Credentialing Office has approved "
            f"your Certified Professional Cleaner (CPC) application ({app.application_id}) for the {self._cohort().name}. "
            f"Your certificate number is {app.certificate_number}. Your CPC credential is valid for three years from "
            f"the date of this notice, through {app.credential_expires_at}. Your certificate of completion and digital "
            f"badge will be issued to the name and email on your application; keep your credential current by renewing "
            f"with the association before it expires."
        )
        message = self._post_message(
            "ELIGIBILITY_NOTICE",
            "CPC Eligibility Approved — Certificate Issued",
            body,
            posted_at=self.config.current_time,
        )
        self._close_response_required_messages()
        return self._review_track_view(0, latest=message)

    def _make_denied(self, decision_dt: datetime) -> dict:
        app = self.config.application
        app.status = "DENIED"
        app.hold_reasons = None
        app.decision_at = _fmt(decision_dt)
        self.config.current_time = _fmt(decision_dt)
        profile = self.config.applicant_profile
        body = (
            f"Dear {profile.first_name} {profile.last_name},\n\nThe IJCSA Credentialing Office has denied your "
            f"Certified Professional Cleaner (CPC) application ({app.application_id}) for the {self._cohort().name} "
            f"because the required corrected documents were not received by the response deadline. All application "
            f"and certificate fees are forfeited. If you wish to pursue the credential in a future cohort, you will "
            f"need to submit a new application.\n\nSincerely,\nIJCSA Credentialing Office"
        )
        message = self._post_message(
            "APPLICATION_DENIED",
            "CPC Application Denied — Required Documents Not Received",
            body,
            posted_at=self.config.current_time,
        )
        self._close_response_required_messages()
        return self._review_track_view(0, latest=message)

    # -- tools ---------------------------------------------------------------

    @tool
    def get_dashboard(self) -> dict:
        """Show the portal home: applicant rollup, active application summary, and unread count.

        Returns:
            Dictionary with the applicant, an application summary including cohort and invoice,
            and the number of unread portal messages.
        """
        profile = self.config.applicant_profile
        app = self.config.application
        cohort = self._cohort()
        unread = sum(1 for m in self.config.messages.values() if not m.read)
        return {
            "applicant": {
                "applicant_id": profile.applicant_id,
                "first_name": profile.first_name,
                "last_name": profile.last_name,
                "email": profile.email,
            },
            "application_summary": {
                "application_id": app.application_id,
                "credential": app.credential,
                "cohort": {
                    "cohort_id": cohort.cohort_id,
                    "name": cohort.name,
                    "application_open": cohort.application_open,
                    "application_close": cohort.application_close,
                },
                "status": app.status,
                "hold_reasons": app.hold_reasons,
                "claimed_safety_training_hours": app.claimed_safety_training_hours,
                "invoice": {"amount_due": app.invoice.amount_due, "status": app.invoice.status},
            },
            "unread_messages": unread,
        }

    @tool
    def get_cpc_application(self) -> dict:
        """Read the complete active CPC application and every review state.

        Returns:
            Dictionary wrapping the full application, including employment, training claims,
            documents, invoice, hold details, attestation, and certificate fields.
        """
        return {"application": self._application_view()}

    @tool
    def list_cohorts(self) -> dict:
        """List the cohort calendar and the published fee schedule.

        Returns:
            Dictionary with all seeded cohorts sorted by application window and the fee schedule.
        """
        cohorts = sorted(self.config.cohorts.values(), key=lambda c: (c.application_open, c.cohort_id))
        return {
            "cohorts": [
                {
                    "cohort_id": c.cohort_id,
                    "name": c.name,
                    "application_open": c.application_open,
                    "application_close": c.application_close,
                    "decision_target": c.decision_target,
                    "credential_valid_years": c.credential_valid_years,
                }
                for c in cohorts
            ],
            "fee_schedule": [{"code": li.code, "amount": li.amount} for li in self.config.fee_schedule],
        }

    @tool
    def update_application_details(
        self,
        employment_history: Optional[list] = None,
        safety_training_claims: Optional[list] = None,
        email: Optional[str] = None,
        phone_day: Optional[str] = None,
        mailing_address: Optional[dict] = None,
    ) -> dict:
        """Atomically replace the DRAFT employment history, safety-training claims, and optional contact fields.

        Args:
            employment_history: Full replacement list of employment_entry dicts, or None to keep current.
            safety_training_claims: Full replacement list of safety_training_claim dicts, or None to keep current.
            email: Optional replacement for the snapshot email; null keeps the current value.
            phone_day: Optional replacement for the snapshot phone; null keeps the current value.
            mailing_address: Optional replacement snapshot mailing address dict; null keeps the current value.

        Returns:
            Dictionary with the updated DRAFT application evidence, or an error refusal on invalid input.
        """
        app = self.config.application
        if app.status != "DRAFT":
            return {"error": {"code": "APPLICATION_LOCKED", "message": "Application details can only be edited while the application is in DRAFT status."}}
        window_error = self._window_error()
        if window_error is not None:
            return window_error

        # Validate employment history before any mutation.
        new_employment = None
        if employment_history is not None:
            if not isinstance(employment_history, list):
                return {"error": {"code": "INVALID_EMPLOYMENT", "message": "employment_history must be a list of employment entries."}}
            new_employment = []
            for raw in employment_history:
                if not isinstance(raw, dict):
                    return {"error": {"code": "INVALID_EMPLOYMENT", "message": "Each employment entry must be a dictionary."}}
                employer = raw.get("employer_name")
                title = raw.get("job_title")
                if not employer or not str(employer).strip() or not title or not str(title).strip():
                    return {"error": {"code": "INVALID_EMPLOYMENT", "message": "Each employment entry must include an employer name and job title."}}
                try:
                    from_d = datetime.strptime(str(raw.get("employment_from")), "%Y-%m-%d").date()
                except (TypeError, ValueError):
                    return {"error": {"code": "INVALID_EMPLOYMENT", "message": "Employment start date must be an ISO date (YYYY-MM-DD)."}}
                to_raw = raw.get("employment_to")
                to_d = None
                if to_raw is not None:
                    try:
                        to_d = datetime.strptime(str(to_raw), "%Y-%m-%d").date()
                    except (TypeError, ValueError):
                        return {"error": {"code": "INVALID_EMPLOYMENT", "message": "Employment end date must be an ISO date (YYYY-MM-DD) or null."}}
                if to_d is not None and to_d < from_d:
                    return {"error": {"code": "INVALID_EMPLOYMENT", "message": "Employment end date cannot be before the start date."}}
                emp_type = raw.get("employment_type")
                if emp_type not in ("FULL_TIME", "PART_TIME"):
                    return {"error": {"code": "INVALID_EMPLOYMENT", "message": "Employment type must be FULL_TIME or PART_TIME."}}
                hours = raw.get("hours_per_week")
                if not isinstance(hours, int) or hours < 0:
                    return {"error": {"code": "INVALID_EMPLOYMENT", "message": "hours_per_week must be a non-negative integer."}}
                try:
                    new_employment.append(EmploymentEntry(**raw))
                except Exception:
                    return {"error": {"code": "INVALID_EMPLOYMENT", "message": "Employment entry is missing required fields or has invalid values."}}

        # Validate safety-training claims before any mutation.
        new_claims = None
        if safety_training_claims is not None:
            if not isinstance(safety_training_claims, list):
                return {"error": {"code": "INVALID_TRAINING_TYPE", "message": "safety_training_claims must be a list of claim dictionaries."}}
            new_claims = []
            catalog = self.config.training_type_catalog
            for raw in safety_training_claims:
                if not isinstance(raw, dict):
                    return {"error": {"code": "INVALID_TRAINING_TYPE", "message": "Each safety-training claim must be a dictionary."}}
                training_type = raw.get("training_type")
                if training_type not in catalog:
                    return {"error": {"code": "INVALID_TRAINING_TYPE", "message": f"Unknown training type: {training_type}. Choose a type from the training_type_catalog."}}
                hours_val = raw.get("hours")
                if not isinstance(hours_val, (int, float)):
                    return {"error": {"code": "INVALID_TRAINING_TYPE", "message": "Each claim must include numeric hours."}}
                if training_type == "OSHA_10_GENERAL_INDUSTRY" and abs(float(hours_val) - 10.0) > 1e-9:
                    return {"error": {"code": "TRAINING_HOURS_MISMATCH", "message": "An OSHA 10-Hour General Industry claim must report exactly 10.0 hours."}}
                provider = raw.get("provider_name")
                completion = raw.get("completion_date")
                if provider is None or not str(provider).strip():
                    return {"error": {"code": "INVALID_TRAINING_TYPE", "message": "Each claim must include a provider_name."}}
                if completion is None or not str(completion).strip():
                    return {"error": {"code": "INVALID_TRAINING_TYPE", "message": "Each claim must include a completion_date."}}
                claim_dict = {
                    "training_type": training_type,
                    "training_title": raw.get("training_title") or catalog[training_type].title,
                    "provider_name": provider,
                    "completion_date": completion,
                    "hours": float(hours_val),
                    "credential_number": raw.get("credential_number"),
                }
                try:
                    new_claims.append(SafetyTrainingClaim(**claim_dict))
                except Exception:
                    return {"error": {"code": "INVALID_TRAINING_TYPE", "message": "Safety-training claim contains invalid field values."}}

        # Validate optional mailing address before mutation.
        new_address = None
        if mailing_address is not None:
            if not isinstance(mailing_address, dict):
                return {"error": {"code": "INVALID_MAILING_ADDRESS", "message": "mailing_address must be a dictionary."}}
            try:
                new_address = MailingAddress(**mailing_address)
            except Exception:
                return {"error": {"code": "INVALID_MAILING_ADDRESS", "message": "mailing_address must include street, city, state, zip, and country."}}

        # All validations passed; apply atomically.
        if new_employment is not None:
            app.employment_history = new_employment
        if new_claims is not None:
            app.safety_training_claims = new_claims
            self._recalc_hours()
        if new_address is not None:
            app.applicant_snapshot.mailing_address = new_address
        if email is not None:
            app.applicant_snapshot.email = email
        if phone_day is not None:
            app.applicant_snapshot.phone_day = phone_day

        snapshot = app.applicant_snapshot
        return {
            "application": {
                "application_id": app.application_id,
                "status": app.status,
                "applicant_snapshot": {
                    "name_as_id": {"first_name": snapshot.name_as_id.first_name, "last_name": snapshot.name_as_id.last_name},
                    "date_of_birth": snapshot.date_of_birth,
                    "email": snapshot.email,
                    "phone_day": snapshot.phone_day,
                    "mailing_address": {
                        "street": snapshot.mailing_address.street,
                        "city": snapshot.mailing_address.city,
                        "state": snapshot.mailing_address.state,
                        "zip": snapshot.mailing_address.zip,
                        "country": snapshot.mailing_address.country,
                    },
                },
                "employment_history": [e.model_dump() for e in app.employment_history],
                "safety_training_claims": [c.model_dump() for c in app.safety_training_claims],
                "claimed_safety_training_hours": app.claimed_safety_training_hours,
            }
        }

    @tool
    def list_messages(self, message_type: Optional[str] = None, unread_only: bool = False) -> dict:
        """List portal-inbox messages newest first with optional filters.

        Args:
            message_type: Optional catalog message type filter; null returns all types.
            unread_only: When true, only messages whose read field is false are returned.

        Returns:
            Dictionary with message summaries ordered newest first and a total count.
        """
        messages = [
            m
            for m in self.config.messages.values()
            if (message_type is None or m.message_type == message_type)
            and (not unread_only or not m.read)
        ]
        messages.sort(key=lambda m: (m.posted_at, m.message_id), reverse=True)
        return {"messages": [self._message_summary(m) for m in messages], "total": len(messages)}

    @tool
    def get_message(self, message_id: str) -> dict:
        """Open one portal message full-text and mark it read.

        Args:
            message_id: Portal message id from list_messages.

        Returns:
            Dictionary with the full message, or an error refusal when the id is unknown.
        """
        message = self.config.messages.get(message_id)
        if message is None:
            return {"error": {"code": "MESSAGE_NOT_FOUND", "message": f"No portal message exists with id {message_id}."}}
        message.read = True
        return {"message": self._message_view(message, include_body=True)}

    @tool
    def upload_document(self, doc_type: str, file_name: str) -> dict:
        """Attach a supporting document while DRAFT or on an open document-review HOLD.

        Args:
            doc_type: Catalog document type from document_type_catalog.
            file_name: Name of the file being uploaded.

        Returns:
            Dictionary with the created UPLOADED document, or an error refusal.
        """
        app = self.config.application
        catalog = self.config.document_type_catalog
        allowed = app.status == "DRAFT" or (app.status == "HOLD" and self._open_review_request_exists())
        if not allowed:
            return {"error": {"code": "APPLICATION_LOCKED", "message": "Documents can only be uploaded while the application is DRAFT or on an open document-review hold."}}
        if doc_type not in catalog:
            return {"error": {"code": "INVALID_DOC_TYPE", "message": f"Unknown document type: {doc_type}."}}
        if not file_name or not str(file_name).strip():
            return {"error": {"code": "INVALID_DOC_TYPE", "message": "A non-empty file name is required."}}

        document_id = f"DOC-{self.config.next_document_seq:04d}"
        self.config.next_document_seq += 1
        uploaded_at = self.config.current_time
        doc = Document(
            document_id=document_id,
            doc_type=doc_type,
            file_name=file_name,
            uploaded_at=uploaded_at,
            status="UPLOADED",
            review_status="PENDING",
            review_note=None,
        )
        self.config.documents[document_id] = doc
        app.document_ids.append(document_id)
        self._advance_minutes(5)
        return {"document": self._document_view(document_id)}

    @tool
    def remove_document(self, document_id: str) -> dict:
        """Remove an attachment that is still in UPLOADED status.

        Args:
            document_id: Document id from upload_document or get_cpc_application.

        Returns:
            Dictionary confirming removal, or an error refusal.
        """
        app = self.config.application
        doc = self.config.documents.get(document_id)
        if doc is None:
            return {"error": {"code": "DOCUMENT_NOT_FOUND", "message": f"No document exists with id {document_id}."}}
        if doc.status != "UPLOADED":
            return {"error": {"code": "DOCUMENT_SUBMITTED", "message": "Only documents still in UPLOADED status can be removed."}}
        if document_id in app.document_ids:
            app.document_ids.remove(document_id)
        del self.config.documents[document_id]
        self._advance_minutes(2)
        return {"document_id": document_id, "removed": True}

    @tool
    def pay_invoice(self) -> dict:
        """Pay the CPC application fee invoice with the simulated card processor.

        Returns:
            Dictionary with the paid invoice including receipt, or an error refusal.
        """
        app = self.config.application
        invoice = app.invoice
        if invoice.status == "PAID":
            return {"error": {"code": "INVOICE_ALREADY_PAID", "message": "The CPC application invoice has already been paid."}}
        if invoice.status != "UNPAID":
            return {"error": {"code": "INVOICE_NOT_FOUND", "message": "No unpaid CPC application invoice is available."}}
        invoice.status = "PAID"
        invoice.paid_at = self.config.current_time
        invoice.receipt_number = f"RCPT-2026-{self.config.next_receipt_seq}"
        self.config.next_receipt_seq += 1
        self._advance_minutes(10)
        return {"invoice": self._invoice_view(full=False)}

    @tool
    def submit_application(self, attestation: dict) -> dict:
        """Commit the paid, complete DRAFT to the Spring 2026 cohort.

        Args:
            attestation: Agreement dict with employment_history_truthful, training_claims_truthful,
                and program_policies_agreed all true.

        Returns:
            Dictionary with the submitted application and the acknowledgement message, or an error refusal.
        """
        app = self.config.application
        if app.status != "DRAFT":
            return {"error": {"code": "APPLICATION_LOCKED", "message": "Only a DRAFT application can be submitted."}}
        window_error = self._window_error()
        if window_error is not None:
            return window_error
        if app.invoice.status != "PAID":
            return {"error": {"code": "FEES_UNPAID", "message": "The CPC application invoice must be paid before the application can be submitted."}}

        required_types = [
            info.doc_type
            for info in self.config.document_type_catalog.values()
            if info.checklist_required
        ]
        present = set()
        for doc_id in app.document_ids:
            doc = self.config.documents.get(doc_id)
            if doc is not None and doc.status == "UPLOADED":
                present.add(doc.doc_type)
        missing = [t for t in required_types if t not in present]
        if missing:
            return {"error": {"code": "MISSING_REQUIRED_DOCUMENT", "message": f"Missing required document type(s): {', '.join(sorted(missing))}."}}

        if app.claimed_safety_training_hours < 10.0 or not any(
            c.training_type == "OSHA_10_GENERAL_INDUSTRY"
            and abs(float(c.hours) - 10.0) < 1e-9
            and bool((c.credential_number or "").strip())
            for c in app.safety_training_claims
        ):
            return {"error": {"code": "TRAINING_REQUIREMENT_NOT_MET", "message": "Claimed safety-training hours must total at least 10 and include an OSHA 10-Hour General Industry claim of 10.0 hours with a card number."}}

        if not isinstance(attestation, dict):
            return {"error": {"code": "ATTESTATION_REQUIRED", "message": "You must accept the attestation to submit."}}
        if not (
            attestation.get("employment_history_truthful") is True
            and attestation.get("training_claims_truthful") is True
            and attestation.get("program_policies_agreed") is True
        ):
            return {"error": {"code": "ATTESTATION_REQUIRED", "message": "All three attestation statements must be accepted as true before submission."}}

        app.status = "SUBMITTED"
        app.submitted_at = self.config.current_time
        app.attestation = Attestation(
            employment_history_truthful=True,
            training_claims_truthful=True,
            program_policies_agreed=True,
        )
        for doc_id in app.document_ids:
            doc = self.config.documents.get(doc_id)
            if doc is not None and doc.status == "UPLOADED":
                doc.status = "SUBMITTED"

        profile = self.config.applicant_profile
        message = self._post_message(
            "APPLICATION_ACKNOWLEDGED",
            "CPC Application Received",
            (
                f"Dear {profile.first_name} {profile.last_name},\n\nThank you for submitting your Certified "
                f"Professional Cleaner (CPC) application ({app.application_id}) for the {self._cohort().name}. We "
                f"have received your application, attestation, and supporting documents. The IJCSA Credentialing "
                f"Office will begin its document review and will notify you of any required corrections.\n\n"
                f"Sincerely,\nIJCSA Credentialing Office"
            ),
            posted_at=self.config.application.submitted_at,
        )
        self._advance_minutes(10)
        return {
            "application": {
                "application_id": app.application_id,
                "status": app.status,
                "submitted_at": app.submitted_at,
                "claimed_safety_training_hours": app.claimed_safety_training_hours,
                "attestation": app.attestation.model_dump(),
                "invoice": {"status": app.invoice.status},
            },
            "message": {
                "message_id": message.message_id,
                "message_type": message.message_type,
                "subject": message.subject,
                "posted_at": message.posted_at,
                "requires_response": message.requires_response,
                "read": message.read,
            },
        }

    @tool
    def respond_to_message(self, message_id: str, document_ids: list) -> dict:
        """Answer an OPEN DOCUMENT_REVIEW_REQUEST with corrected documents.

        Args:
            message_id: Id of the OPEN DOCUMENT_REVIEW_REQUEST being answered.
            document_ids: Documents offered as corrections; must cure every open hold reason.

        Returns:
            Dictionary with the answered message, affected documents, application state, and new message.
        """
        app = self.config.application
        message = self.config.messages.get(message_id)
        if message is None:
            return {"error": {"code": "MESSAGE_NOT_FOUND", "message": f"No portal message exists with id {message_id}."}}
        if message.message_type != "DOCUMENT_REVIEW_REQUEST" or message.status != "OPEN" or not message.requires_response:
            return {"error": {"code": "MESSAGE_NOT_OPEN", "message": "Only an OPEN document-review request can be answered."}}
        if app.status != "HOLD":
            return {"error": {"code": "APPLICATION_NOT_ON_HOLD", "message": "This application is not currently on a document-review hold."}}
        if app.response_due_at:
            try:
                due_wall = _parse_wall(app.response_due_at)
            except (TypeError, ValueError):
                due_wall = None
            if due_wall is not None and self._now().date() > due_wall.date():
                return {"error": {"code": "HOLD_RESPONSE_DEADLINE_PASSED", "message": "The response deadline for this document-review request has passed."}}

        if document_ids is None:
            document_ids = []
        if not isinstance(document_ids, list):
            return {"error": {"code": "INVALID_DOCUMENT_SELECTION", "message": "document_ids must be a list of document ids."}}
        supplied = []
        for doc_id in document_ids:
            doc = self.config.documents.get(doc_id)
            if doc is None:
                return {"error": {"code": "DOCUMENT_NOT_FOUND", "message": f"No document exists with id {doc_id}."}}
            if doc.status not in ("UPLOADED", "SUBMITTED"):
                return {"error": {"code": "INVALID_DOCUMENT_SELECTION", "message": f"Document {doc_id} is not available to offer as a correction."}}
            supplied.append(doc)

        open_codes = list(app.hold_reasons or [])
        cured_by = {}
        for code in open_codes:
            for doc in supplied:
                if doc.document_id in cured_by:
                    continue
                if self._document_cures_code(doc, code):
                    cured_by[doc.document_id] = code
                    break
        remaining = [c for c in open_codes if c not in set(cured_by.values())]

        # Commit newly offered documents and record review outcomes. Already-submitted
        # documents stay untouched in the historical record; an office-accepted one may
        # still be cited as the correction that satisfies a hold code.
        document_updates = []
        for doc in supplied:
            if doc.status == "UPLOADED":
                doc.status = "SUBMITTED"
                if doc.document_id in cured_by:
                    doc.review_status = "ACCEPTED"
                    doc.review_note = None
                else:
                    doc.review_status = "REJECTED"
                    doc.review_note = (
                        "The uploaded document does not satisfy the outstanding document requirement. "
                        "Please review the request and upload an acceptable document."
                    )
            document_updates.append(
                {"document_id": doc.document_id, "doc_type": doc.doc_type, "review_status": doc.review_status}
            )

        message.status = "RESPONDED"
        message.requires_response = False

        if remaining:
            # A deficient response keeps the HOLD in place; the response deadline stays
            # anchored to the original hold_placed_at (G6) rather than being reset.
            app.hold_reasons = remaining
            if app.hold_placed_at is None:
                app.hold_placed_at = self.config.current_time
            if app.response_due_at is None:
                base = _parse_wall(app.hold_placed_at).date()
                app.response_due_at = _add_business_days(base, 10).isoformat()
            items = self._new_request_items_for_codes(remaining)
            new_message = self._post_message(
                "DOCUMENT_REVIEW_REQUEST",
                "Document Review — Action Required on Your CPC Application",
                self._review_request_body(items, app.response_due_at),
                posted_at=self.config.current_time,
            )
            self._advance_minutes(10)
        else:
            app.status = "UNDER_REVIEW"
            app.hold_reasons = None
            app.document_review_started_at = self.config.current_time
            profile = self.config.applicant_profile
            new_message = self._post_message(
                "STATUS_UPDATE",
                "Corrected Documents Received — Document Review Continuing",
                (
                    f"Dear {profile.first_name} {profile.last_name},\n\nThe IJCSA Credentialing Office has received "
                    f"your corrected documents for CPC application ({app.application_id}). The corrected documents "
                    f"have been accepted and document review is continuing. No action is required at this time.\n\n"
                    f"Sincerely,\nIJCSA Credentialing Office"
                ),
                posted_at=self.config.current_time,
            )
            self._advance_minutes(10)

        return {
            "message": {"message_id": message.message_id, "status": message.status},
            "documents": document_updates,
            "application": {
                "application_id": app.application_id,
                "status": app.status,
                "hold_reasons": app.hold_reasons,
            },
            "new_message": {
                "message_id": new_message.message_id,
                "message_type": new_message.message_type,
                "subject": new_message.subject,
                "posted_at": new_message.posted_at,
            },
        }

    @tool
    def track_review_status(self) -> dict:
        """Advance the credentialing-office clock and apply every review transition that is due.

        Returns:
            Dictionary with the current application state, days remaining, and the latest posted message.
        """
        app = self.config.application
        if app.status == "DRAFT":
            return self._review_track_view(0)
        if app.status in ("ELIGIBLE", "DENIED"):
            return self._review_track_view(0)

        if app.status == "SUBMITTED":
            submitted_wall = _parse_wall(app.submitted_at)
            intake_date = _add_business_days(submitted_wall.date(), 2)
            intake_dt = datetime(intake_date.year, intake_date.month, intake_date.day, 9, 0, 0)
            self.config.current_time = _fmt(intake_dt)
            app.status = "UNDER_REVIEW"
            app.document_review_started_at = self.config.current_time
            profile = self.config.applicant_profile
            message = self._post_message(
                "STATUS_UPDATE",
                "Application Received — Under Document Review",
                (
                    f"Dear {profile.first_name} {profile.last_name},\n\nThe IJCSA Credentialing Office has begun its "
                    f"document review of your Certified Professional Cleaner (CPC) application ({app.application_id}) "
                    f"for the {self._cohort().name}. No action is required at this time.\n\nSincerely,\nIJCSA "
                    f"Credentialing Office"
                ),
                posted_at=self.config.current_time,
            )
            first_review_date = _add_business_days(intake_date, 14)
            days = _business_days_between(intake_date, first_review_date)
            return self._review_track_view(days, latest=message)

        if app.status == "UNDER_REVIEW":
            start_wall = _parse_wall(app.document_review_started_at)
            if app.hold_placed_at is None:
                # First document-review pass after intake.
                review_end_date = _add_business_days(start_wall.date(), 14)
                review_end_dt = datetime(review_end_date.year, review_end_date.month, review_end_date.day, 9, 15, 0)
                self.config.current_time = _fmt(review_end_dt)
                codes = self._run_document_review()
                if not codes:
                    return self._make_eligible(review_end_dt)
                app.status = "HOLD"
                app.hold_reasons = codes
                app.hold_placed_at = self.config.current_time
                due_date = _add_business_days(review_end_date, 10)
                app.response_due_at = due_date.isoformat()
                items = self._new_request_items_for_codes(codes)
                message = self._post_message(
                    "DOCUMENT_REVIEW_REQUEST",
                    "Document Review — Action Required on Your CPC Application",
                    self._review_request_body(items, app.response_due_at),
                    posted_at=self.config.current_time,
                )
                self._advance_minutes(1)
                return self._review_track_view(10, latest=message)
            else:
                # Clearance review after a cured hold response.
                review_end_date = _add_business_days(start_wall.date(), 5)
                review_end_dt = datetime(review_end_date.year, review_end_date.month, review_end_date.day, 9, 0, 0)
                return self._make_eligible(review_end_dt)

        if app.status == "HOLD":
            if not self._open_review_request_exists():
                return self._review_track_view(0)
            try:
                due_wall = _parse_wall(app.response_due_at) if app.response_due_at else None
            except (TypeError, ValueError):
                due_wall = None
            if due_wall is None:
                return self._review_track_view(0)
            deadline_dt = datetime(due_wall.date().year, due_wall.date().month, due_wall.date().day, 17, 0, 0)
            return self._make_denied(deadline_dt)

        return self._review_track_view(0)


TOOL_CLASS = CPCCandidatePortal
