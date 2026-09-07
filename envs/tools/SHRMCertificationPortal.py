"""
SHRM Certification Application Portal — single-candidate reproduction.

Ralph Sorrentino finalizes his saved SHRM-CP early-bird DRAFT, pays the $350
member invoice, submits the application, and follows the SHRM credentialing
decision ladder (review, random audit, Authorization to Test) via portal
messages delivered to his certification-portal inbox.
"""

import re
from datetime import date, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

ACTIVE_APPLICATION_ID = "APP-2026-0441"

EDT_NINE_AM = "09:00:00-04:00"
EDT_TEN_AM = "10:00:00-04:00"

DOC_TYPES = ("OFFICIAL_TRANSCRIPT", "EMPLOYER_VERIFICATION_LETTER", "RESUME")
REQUIRED_AUDIT_TYPES = ("OFFICIAL_TRANSCRIPT", "EMPLOYER_VERIFICATION_LETTER", "RESUME")
MESSAGE_TYPES = (
    "APPLICATION_ACKNOWLEDGED",
    "STATUS_UPDATE",
    "AUDIT_NOTIFICATION",
    "ATT_LETTER",
    "APPLICATION_DENIED",
)
DEGREE_LEVELS = ("Associate's degree", "Bachelor's degree", "Master's degree", "Doctoral degree")

_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)


# ---------------------------------------------------------------------------
# Time / date helpers (all timestamps are Eastern Time strings, never wall clock)
# ---------------------------------------------------------------------------
def _parse_date(value: Optional[str]) -> Optional[date]:
    """Parse the leading YYYY-MM-DD portion of an ISO value."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _add_business_days(start: date, n: int) -> date:
    """Add n business days (Mon-Fri), skipping weekends."""
    d = start
    remaining = abs(n)
    step = 1 if n >= 0 else -1
    while remaining > 0:
        d += timedelta(days=step)
        if d.weekday() < 5:
            remaining -= 1
    return d


def _next_business_day_at(base_iso: str, time_part: str = EDT_NINE_AM) -> str:
    """Return base_iso's next business day at the given fixed time-of-day."""
    base = _parse_date(base_iso) or date(2026, 1, 1)
    return f"{_add_business_days(base, 1).isoformat()}T{time_part}"


def _window_label(testing_start: str, testing_end: str) -> str:
    """Human label such as 'May 1 - July 15, 2026'."""
    d1 = _parse_date(testing_start)
    d2 = _parse_date(testing_end)
    if d1 is None or d2 is None:
        return "the testing window"
    if d1.year == d2.year:
        return f"{_MONTHS[d1.month - 1]} {d1.day} - {_MONTHS[d2.month - 1]} {d2.day}, {d2.year}"
    return (
        f"{_MONTHS[d1.month - 1]} {d1.day}, {d1.year} - "
        f"{_MONTHS[d2.month - 1]} {d2.day}, {d2.year}"
    )


def _degree_family(degree_type: Optional[str]) -> Optional[str]:
    """Map a written degree type to a SHRM highest-degree family."""
    if not degree_type:
        return None
    s = degree_type.lower()
    if "doctor" in s or "phd" in s or "dba" in s or "jd" in s:
        return "Doctoral degree"
    if "master" in s or "mba" in s:
        return "Master's degree"
    if "bachelor" in s or "bs" == s or "ba" == s:
        return "Bachelor's degree"
    if "associate" in s:
        return "Associate's degree"
    return None


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class MailingAddress(BaseModel):
    """Postal address maintained on the certification record."""

    street: str = Field(..., description="Street address line.")
    city: str = Field(..., description="City.")
    state: str = Field(..., description="State or province code.")
    zip: str = Field(..., description="Postal / ZIP code.")
    country: str = Field(..., description="Country name.")


class NameAsID(BaseModel):
    """Name exactly as it appears on the government-issued ID."""

    first_name: str = Field(..., description="First name as printed on the ID.")
    middle_initial: Optional[str] = Field(default=None, description="Middle initial, if any.")
    last_name: str = Field(..., description="Last name as printed on the ID.")


class ApplicantSnapshot(BaseModel):
    """Immutable-on-submission applicant data filed with the application."""

    name_as_id: NameAsID = Field(..., description="Name as shown on government-issued ID.")
    date_of_birth: str = Field(..., description="Date of birth used for identity.")
    certification_email: str = Field(..., description="Certification correspondence email.")
    phone_day: str = Field(..., description="Daytime phone number.")
    mailing_address: MailingAddress = Field(..., description="Filed mailing address.")


class Eligibility(BaseModel):
    """Eligibility section of the SHRM application form."""

    highest_degree: str = Field(default="Bachelor's degree", description="Claimed highest degree.")
    years_of_hr_experience: int = Field(default=4, ge=0, description="Claimed years of HR experience.")
    student_applicant: bool = Field(default=False, description="True for a student applicant.")


class EducationEntry(BaseModel):
    """One degree/education history entry claimed on the application."""

    institution_name: str = Field(..., description="Degree-granting institution.")
    institution_location: str = Field(default="", description="Institution location.")
    degree_type: str = Field(..., description="Type of degree earned, e.g. Bachelor of Science.")
    major: str = Field(default="", description="Field of study / major.")
    graduation_date: str = Field(..., description="Degree graduation date (ISO date).")
    official_transcript_available: bool = Field(
        default=True,
        description="True when an official school transcript can substantiate the degree.",
    )


class WorkExperienceEntry(BaseModel):
    """One HR job entry claimed on the application's work history."""

    employer_name: str = Field(..., description="Employer name.")
    job_title: str = Field(..., description="Job title held.")
    employment_from: str = Field(..., description="Employment start date (ISO date).")
    employment_to: Optional[str] = Field(default=None, description="End date; null means current role.")
    employment_type: str = Field(default="FULL_TIME", description="FULL_TIME, PART_TIME, or OTHER.")
    hr_duties_percentage: int = Field(default=90, ge=0, le=100, description="Share of duties that are HR.")
    duties_description: str = Field(default="", description="Narrative of HR responsibilities.")
    hours_per_calendar_year: int = Field(default=2080, ge=0, description="Approximate hours per year.")


class TestingWindow(BaseModel):
    """The chosen SHRM testing window and its application period."""

    code: str = Field(..., description="Window code, e.g. W1-2026.")
    name: str = Field(..., description="Human-readable window name.")
    testing_start: str = Field(..., description="First test date (ISO date).")
    testing_end: str = Field(..., description="Last test date (ISO date).")
    application_period: str = Field(..., description="EARLY_BIRD or STANDARD.")
    application_deadline: str = Field(..., description="Application deadline (ISO datetime, ET).")


class LineItem(BaseModel):
    """A single fee-invoice line item."""

    code: str = Field(..., description="Line item code.")
    amount: float = Field(..., ge=0, description="Line item amount.")


class FeeInvoice(BaseModel):
    """The SHRM Store exam invoice that gates application submission."""

    invoice_id: str = Field(..., description="Invoice key, e.g. INV-2026-0441.")
    application_id: str = Field(..., description="Owning application id.")
    line_items: List[LineItem] = Field(default_factory=list, description="Invoice line items.")
    amount_due: float = Field(..., ge=0, description="Total amount due.")
    status: str = Field(default="UNPAID", description="UNPAID until payment succeeds, then PAID.")
    paid_at: Optional[str] = Field(default=None, description="ISO payment time.")
    receipt_number: Optional[str] = Field(default=None, description="Receipt issued on payment.")


class Document(BaseModel):
    """Supporting proof uploaded to the certification record."""

    document_id: str = Field(..., description="Document key, e.g. DOC-3301.")
    doc_type: str = Field(..., description="OFFICIAL_TRANSCRIPT, EMPLOYER_VERIFICATION_LETTER, or RESUME.")
    file_name: str = Field(..., description="Uploaded file name.")
    uploaded_at: str = Field(..., description="ISO datetime of upload.")
    status: str = Field(default="UPLOADED", description="UPLOADED, then SUBMITTED once committed.")
    review_status: str = Field(default="PENDING", description="PENDING, ACCEPTED, or REJECTED.")
    review_note: Optional[str] = Field(default=None, description="Ladder note for a REJECTED document.")


class Attestation(BaseModel):
    """Affirmation signed at submission."""

    code_of_ethics_accepted: bool = Field(..., description="SHRM Code of Ethics accepted.")
    policies_agreed: bool = Field(..., description="SHRM certification policies agreed.")


class ExamApplication(BaseModel):
    """The central SHRM-CP certification application case."""

    application_id: str = Field(..., description="Application/order key.")
    exam_level: str = Field(default="SHRM-CP", description="Exam level chosen at Add To Cart.")
    testing_window: TestingWindow = Field(..., description="Chosen testing window.")
    applicant_snapshot: ApplicantSnapshot = Field(..., description="Immutable applicant data as filed.")
    eligibility: Eligibility = Field(..., description="Eligibility section.")
    education: List[EducationEntry] = Field(default_factory=list, description="Education history claimed.")
    work_history: List[WorkExperienceEntry] = Field(default_factory=list, description="Job history claimed.")
    demographics: Dict[str, str] = Field(default_factory=dict, description="Optional research demographics.")
    documents: List[Document] = Field(default_factory=list, description="Supporting attachments.")
    invoice: FeeInvoice = Field(..., description="Embedded exam invoice.")
    status: str = Field(default="DRAFT", description="DRAFT, SUBMITTED, UNDER_REVIEW, AUDIT, APPROVED, DENIED.")
    submitted_at: Optional[str] = Field(default=None, description="ISO submission instant.")
    audit_notified_at: Optional[str] = Field(default=None, description="ISO time the audit notice posted.")
    audit_due_at: Optional[str] = Field(default=None, description="Audit response deadline (ISO date).")
    decision_at: Optional[str] = Field(default=None, description="ISO time of the most recent decision.")
    eligibility_id: Optional[str] = Field(default=None, description="Eligibility ID from the ATT letter.")
    attestation: Optional[Attestation] = Field(default=None, description="Submission affirmation.")
    denial_reasons: Optional[List[str]] = Field(default=None, description="Reasons when DENIED.")


class MemberProfile(BaseModel):
    """The signed-in SHRM member identity that authorizes member pricing."""

    profile_id: str = Field(..., description="Certification portal profile key.")
    my_shrm_email: str = Field(..., description="mySHRM SSO login email.")
    membership_number: str = Field(..., description="Eight-digit SHRM membership number.")
    member_type: str = Field(..., description="SHRM membership type.")
    membership_status: str = Field(..., description="ACTIVE while eligible for member rates.")
    membership_expires_at: str = Field(..., description="Membership renewal date.")
    first_name: str = Field(..., description="First name exactly as on the ID.")
    last_name: str = Field(..., description="Last name exactly as on the ID.")
    date_of_birth: str = Field(..., description="Date of birth used for identity.")
    certification_email: str = Field(..., description="Certification correspondence email.")
    phone_day: str = Field(..., description="Daytime phone number.")
    mailing_address: MailingAddress = Field(..., description="Certification-record mailing address.")


class PortalMessage(BaseModel):
    """In-portal rendering of SHRM credentialing correspondence."""

    message_id: str = Field(..., description="Message key.")
    from_name: str = Field(default="SHRM Certification", description="Sender display name.")
    from_address: str = Field(default="shrmcertification@shrm.org", description="Sender address.")
    message_type: str = Field(..., description="One of the SHRM message types.")
    subject: str = Field(..., description="Message subject.")
    body: str = Field(..., description="Full letter text.")
    posted_at: str = Field(..., description="ISO datetime the message arrived.")
    read: bool = Field(default=False, description="False until opened by get_message.")
    requires_response: bool = Field(default=False, description="True only for an open audit notice.")
    status: str = Field(default="OPEN", description="OPEN, RESPONDED, or CLOSED.")
    related_application_id: str = Field(..., description="Application the message concerns.")


# ---------------------------------------------------------------------------
# Seed builders
# ---------------------------------------------------------------------------
def _seed_mailing_address() -> MailingAddress:
    return MailingAddress(
        street="240 River Road",
        city="Johnstown",
        state="PA",
        zip="15904",
        country="United States",
    )


def _seed_member_profile() -> MemberProfile:
    return MemberProfile(
        profile_id="PROF-4021",
        my_shrm_email="ralph.sorrentino@example.com",
        membership_number="00427891",
        member_type="PROFESSIONAL_MEMBER",
        membership_status="ACTIVE",
        membership_expires_at="2026-12-31",
        first_name="Ralph",
        last_name="Sorrentino",
        date_of_birth="1995-08-23",
        certification_email="ralph.sorrentino@example.com",
        phone_day="555-0142",
        mailing_address=_seed_mailing_address(),
    )


def _seed_snapshot(profile: MemberProfile) -> ApplicantSnapshot:
    return ApplicantSnapshot(
        name_as_id=NameAsID(first_name=profile.first_name, middle_initial=None, last_name=profile.last_name),
        date_of_birth=profile.date_of_birth,
        certification_email=profile.certification_email,
        phone_day=profile.phone_day,
        mailing_address=MailingAddress(
            street=profile.mailing_address.street,
            city=profile.mailing_address.city,
            state=profile.mailing_address.state,
            zip=profile.mailing_address.zip,
            country=profile.mailing_address.country,
        ),
    )


def _seed_testing_window() -> TestingWindow:
    return TestingWindow(
        code="W1-2026",
        name="First Test Window 2026 (May 1 - July 15)",
        testing_start="2026-05-01",
        testing_end="2026-07-15",
        application_period="EARLY_BIRD",
        application_deadline="2026-04-30T23:59:00-04:00",
    )


def _seed_education() -> List[EducationEntry]:
    return [
        EducationEntry(
            institution_name="Indiana University of Pennsylvania",
            institution_location="Indiana, PA, USA",
            degree_type="Bachelor of Science",
            major="Human Resource Management",
            graduation_date="2018-05-12",
            official_transcript_available=True,
        )
    ]


def _seed_work_history() -> List[WorkExperienceEntry]:
    return [
        WorkExperienceEntry(
            employer_name="Stonycreek Manufacturing Co.",
            job_title="HR Generalist",
            employment_from="2021-06-14",
            employment_to=None,
            employment_type="FULL_TIME",
            hr_duties_percentage=90,
            duties_description=(
                "Recruiting and onboarding; benefits administration; employee relations; "
                "HRIS administration; compliance support across U.S. employment law areas."
            ),
            hours_per_calendar_year=2080,
        )
    ]


def _seed_invoice() -> FeeInvoice:
    return FeeInvoice(
        invoice_id="INV-2026-0441",
        application_id=ACTIVE_APPLICATION_ID,
        line_items=[
            LineItem(code="EXAM_FEE_SHRMCP_EARLY_BIRD_MEMBER", amount=300.0),
            LineItem(code="APPLICATION_FEE", amount=50.0),
        ],
        amount_due=350.0,
        status="UNPAID",
        paid_at=None,
        receipt_number=None,
    )


def _seed_exam_application() -> ExamApplication:
    profile = _seed_member_profile()
    return ExamApplication(
        application_id=ACTIVE_APPLICATION_ID,
        exam_level="SHRM-CP",
        testing_window=_seed_testing_window(),
        applicant_snapshot=_seed_snapshot(profile),
        eligibility=Eligibility(
            highest_degree="Bachelor's degree",
            years_of_hr_experience=4,
            student_applicant=False,
        ),
        education=_seed_education(),
        work_history=_seed_work_history(),
        demographics={},
        documents=[],
        invoice=_seed_invoice(),
        status="DRAFT",
        submitted_at=None,
        audit_notified_at=None,
        audit_due_at=None,
        decision_at=None,
        eligibility_id=None,
        attestation=None,
        denial_reasons=None,
    )


def _seed_applications() -> Dict[str, ExamApplication]:
    return {ACTIVE_APPLICATION_ID: _seed_exam_application()}


class SHRMCertificationState(BaseModel):
    """Top-level scenario model holding the full portal state."""

    current_time: str = Field(
        default="2026-04-07T09:00:00-04:00",
        description="Current portal time as an ISO-8601 string (Eastern Time).",
    )
    member_profile: MemberProfile = Field(default_factory=_seed_member_profile, description="Member identity.")
    applications: Dict[str, ExamApplication] = Field(
        default_factory=_seed_applications,
        description="Certification applications keyed by application id.",
    )
    messages: Dict[str, PortalMessage] = Field(
        default_factory=dict,
        description="Portal messages keyed by message id.",
    )
    document_sequence: int = Field(default=3300, ge=0, description="Deterministic document-id counter.")
    message_sequence: int = Field(default=4987, ge=0, description="Deterministic message-id counter.")
    receipt_sequence: int = Field(default=88422, ge=0, description="Deterministic receipt counter.")


DATABASE_SCHEMA = [
    MailingAddress,
    NameAsID,
    ApplicantSnapshot,
    Eligibility,
    EducationEntry,
    WorkExperienceEntry,
    TestingWindow,
    LineItem,
    FeeInvoice,
    Document,
    Attestation,
    ExamApplication,
    MemberProfile,
    PortalMessage,
    SHRMCertificationState,
]


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class SHRMCertificationPortal:
    """Single-candidate reproduction of the SHRM certification portal."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SHRMCertificationState(**config)

    # ----- helpers ---------------------------------------------------------
    def _resolve_app_id(self, application_id: Optional[str]) -> str:
        return application_id or ACTIVE_APPLICATION_ID

    def _application(self, application_id: Optional[str]) -> Optional[ExamApplication]:
        key = self._resolve_app_id(application_id)
        return self.config.applications.get(key)

    def _active_application(self) -> ExamApplication:
        key = ACTIVE_APPLICATION_ID
        if key in self.config.applications:
            return self.config.applications[key]
        first = sorted(self.config.applications.keys())[0]
        return self.config.applications[first]

    def _err(self, code: str, message: str) -> dict:
        return {"error": {"code": code, "message": message}}

    def _sorted_messages(self) -> List[PortalMessage]:
        return sorted(self.config.messages.values(), key=lambda m: (m.posted_at, m.message_id))

    def _next_message_id(self) -> str:
        self.config.message_sequence += 1
        return f"MSG-{self.config.message_sequence}"

    def _next_document_id(self) -> str:
        self.config.document_sequence += 1
        return f"DOC-{self.config.document_sequence:04d}"

    def _next_receipt_number(self) -> str:
        self.config.receipt_sequence += 1
        return f"RCPT-2026-{self.config.receipt_sequence:05d}"

    def _post_message(
        self,
        message_type: str,
        subject: str,
        body: str,
        related_application_id: str,
        requires_response: bool = False,
        status: str = "OPEN",
        posted_at: Optional[str] = None,
    ) -> PortalMessage:
        msg = PortalMessage(
            message_id=self._next_message_id(),
            message_type=message_type,
            subject=subject,
            body=body,
            posted_at=posted_at or self.config.current_time,
            read=False,
            requires_response=requires_response,
            status=status,
            related_application_id=related_application_id,
        )
        self.config.messages[msg.message_id] = msg
        return msg

    def _latest_message(self, app_id: str, message_type: str) -> Optional[PortalMessage]:
        matches = [
            m for m in self.config.messages.values()
            if m.related_application_id == app_id and m.message_type == message_type
        ]
        matches.sort(key=lambda m: (m.posted_at, m.message_id))
        return matches[-1] if matches else None

    def _track_message_summary(self, m: PortalMessage) -> dict:
        return {
            "message_id": m.message_id,
            "message_type": m.message_type,
            "subject": m.subject,
            "posted_at": m.posted_at,
            "requires_response": m.requires_response,
            "body": m.body,
        }

    def _message_summary(self, m: PortalMessage) -> dict:
        return {
            "message_id": m.message_id,
            "message_type": m.message_type,
            "subject": m.subject,
            "posted_at": m.posted_at,
            "requires_response": m.requires_response,
            "read": m.read,
        }

    def _card_valid(self, card_last4: Optional[str], card_expiry: Optional[str]) -> bool:
        if not card_last4 or not re.fullmatch(r"\d{4}", card_last4):
            return False
        if card_last4 == "0000":
            return False
        if not card_expiry or not re.fullmatch(r"(0[1-9]|1[0-2])/\d{2}", card_expiry):
            return False
        month = int(card_expiry[:2])
        year = 2000 + int(card_expiry[3:5])
        now = _parse_date(self.config.current_time)
        # Expiry is good through the end of its month.
        if year < now.year or (year == now.year and month < now.month):
            return False
        return True

    def _effective_hr_years(self, app: ExamApplication) -> float:
        today = _parse_date(self.config.current_time) or date(2026, 4, 7)
        total = 0.0
        for w in app.work_history:
            d0 = _parse_date(w.employment_from)
            d1 = _parse_date(w.employment_to) if w.employment_to else today
            if d0 is None or d1 is None or d1 < d0:
                continue
            years = (d1 - d0).days / 365.25
            total += years * (max(0, min(100, w.hr_duties_percentage)) / 100.0)
        return total

    def _mismatch_reason(self, app: ExamApplication) -> Optional[str]:
        """Return an ELIGIBILITY_MISMATCH reason, or None when consistent."""
        el = app.eligibility
        edu = app.education
        work = app.work_history
        if el.highest_degree in DEGREE_LEVELS:
            if not edu:
                return "The claimed highest degree is not supported by any education history."
            if not any(_degree_family(e.degree_type) == el.highest_degree for e in edu):
                return "The education history does not support the claimed highest degree."
        effective = self._effective_hr_years(app)
        if el.years_of_hr_experience > effective + 1.0:
            return (
                "The claimed years of HR experience exceed the work history recorded "
                "on the application."
            )
        return None

    def _validate_work_entry(self, item: dict) -> Optional[str]:
        try:
            w = WorkExperienceEntry.model_validate(item)
        except ValidationError:
            return "A work-history entry is missing required employer, title, or dates, or has invalid values."
        if not w.employer_name or not w.job_title or not w.employment_from:
            return "A work-history entry is missing the employer, job title, or start date."
        if not w.employment_type:
            return "A work-history entry is missing the employment type."
        d0 = _parse_date(w.employment_from)
        if d0 is None:
            return "A work-history entry has an invalid start date."
        if w.employment_to is not None:
            d1 = _parse_date(w.employment_to)
            if d1 is None:
                return "A work-history entry has an invalid end date."
            if d1 < d0:
                return "A work-history entry has an end date before its start date."
        return None

    def _validate_education_entry(self, item: dict) -> Optional[str]:
        try:
            e = EducationEntry.model_validate(item)
        except ValidationError:
            return "An education entry is missing the institution or degree data."
        if not e.institution_name or not e.degree_type or not e.graduation_date:
            return "An education entry is missing the institution, degree type, or graduation date."
        if _parse_date(e.graduation_date) is None:
            return "An education entry has an invalid graduation date."
        return None

    def _completeness_error(self, app: ExamApplication) -> Optional[str]:
        snap = app.applicant_snapshot
        if (
            not snap.name_as_id.first_name
            or not snap.name_as_id.last_name
            or not snap.date_of_birth
            or not snap.certification_email
            or not snap.phone_day
            or not snap.mailing_address.street
            or not snap.mailing_address.city
            or not snap.mailing_address.state
            or not snap.mailing_address.zip
        ):
            return "Applicant identification or contact information is incomplete."
        if not app.eligibility.highest_degree:
            return "Eligibility information is incomplete."
        if not app.education:
            return "Education history is required."
        if not app.work_history:
            return "Work history is required."
        return None

    # ----- tools -----------------------------------------------------------
    @tool
    def get_dashboard(self) -> dict:
        """View the member footprint, active application summary, and unread messages.

        Returns:
            Dictionary with member_profile, application_summary, and unread_messages.
        """
        profile = self.config.member_profile
        app = self._active_application()
        unread = sum(1 for m in self.config.messages.values() if not m.read)
        return {
            "member_profile": {
                "profile_id": profile.profile_id,
                "first_name": profile.first_name,
                "last_name": profile.last_name,
                "my_shrm_email": profile.my_shrm_email,
                "membership_number": profile.membership_number,
                "member_type": profile.member_type,
                "membership_status": profile.membership_status,
                "membership_expires_at": profile.membership_expires_at,
            },
            "application_summary": {
                "application_id": app.application_id,
                "exam_level": app.exam_level,
                "testing_window": {
                    "code": app.testing_window.code,
                    "name": app.testing_window.name,
                    "application_period": app.testing_window.application_period,
                    "application_deadline": app.testing_window.application_deadline,
                },
                "status": app.status,
                "invoice": {"amount_due": app.invoice.amount_due, "status": app.invoice.status},
            },
            "unread_messages": unread,
        }

    @tool
    def get_exam_application(self, application_id: str = ACTIVE_APPLICATION_ID) -> dict:
        """Read the full saved application.

        Args:
            application_id: Application to fetch; defaults to the active application.

        Returns:
            Dictionary with the full application object.
        """
        app = self._application(application_id)
        if app is None:
            return self._err("APPLICATION_NOT_FOUND", "No application exists with that application_id.")
        return {"application": app.model_dump()}

    @tool
    def update_application_details(
        self,
        application_id: str = ACTIVE_APPLICATION_ID,
        certification_email: Optional[str] = None,
        phone_day: Optional[str] = None,
        mailing_address: Optional[dict] = None,
        eligibility: Optional[dict] = None,
        education: Optional[list] = None,
        work_history: Optional[list] = None,
        demographics: Optional[dict] = None,
    ) -> dict:
        """Finalize or correct a DRAFT's content before submission.

        Args:
            application_id: Application to edit; defaults to the active application.
            certification_email: Replacement certification contact email.
            phone_day: Replacement daytime phone.
            mailing_address: Replacement mailing address dict {street, city, state, zip, country}.
            eligibility: Replacement eligibility dict {highest_degree, years_of_hr_experience, student_applicant}.
            education: Replacement education_entry list.
            work_history: Replacement work_experience_entry list.
            demographics: Optional demographics dict to store.

        Returns:
            Dictionary with the updated application object.
        """
        app = self._application(application_id)
        if app is None:
            return self._err("APPLICATION_NOT_FOUND", "No application exists with that application_id.")
        if app.status != "DRAFT":
            return self._err("APPLICATION_LOCKED", "The application is no longer a DRAFT and its details cannot be edited.")

        if mailing_address is not None:
            try:
                mailing_address = MailingAddress.model_validate(mailing_address)
            except ValidationError:
                return self._err(
                    "INVALID_MAILING_ADDRESS",
                    "The mailing address must include street, city, state, zip, and country.",
                )
        if demographics is not None and not isinstance(demographics, dict):
            return self._err("INVALID_DEMOGRAPHICS", "Demographics must be a dictionary.")

        # Validate eligibility (merge omitted keys from the current section).
        eligibility_dict = app.eligibility.model_dump()
        if eligibility is not None:
            if not isinstance(eligibility, dict):
                return self._err("INVALID_ELIGIBILITY", "The eligibility section must be a dictionary.")
            merged = {**eligibility_dict, **eligibility}
            try:
                new_eligibility = Eligibility.model_validate(merged)
            except ValidationError:
                return self._err(
                    "INVALID_ELIGIBILITY",
                    "Eligibility requires a highest degree and a non-negative number of years of HR experience.",
                )
        else:
            new_eligibility = app.eligibility

        new_education = app.education
        if education is not None:
            if not isinstance(education, list):
                return self._err("INVALID_EDUCATION", "Education must be a list of education entries.")
            new_education = []
            for item in education:
                reason = self._validate_education_entry(item)
                if reason is not None:
                    return self._err("INVALID_EDUCATION", reason)
                new_education.append(EducationEntry.model_validate(item))

        new_work = app.work_history
        if work_history is not None:
            if not isinstance(work_history, list):
                return self._err("INVALID_WORK_HISTORY", "Work history must be a list of work-experience entries.")
            new_work = []
            for item in work_history:
                reason = self._validate_work_entry(item)
                if reason is not None:
                    return self._err("INVALID_WORK_HISTORY", reason)
                new_work.append(WorkExperienceEntry.model_validate(item))

        # Cross-section consistency check before any write.
        prospective = ExamApplication(
            application_id=app.application_id,
            exam_level=app.exam_level,
            testing_window=app.testing_window,
            applicant_snapshot=app.applicant_snapshot,
            eligibility=new_eligibility,
            education=new_education,
            work_history=new_work,
            demographics=app.demographics,
            documents=app.documents,
            invoice=app.invoice,
            status=app.status,
            submitted_at=app.submitted_at,
            audit_notified_at=app.audit_notified_at,
            audit_due_at=app.audit_due_at,
            decision_at=app.decision_at,
            eligibility_id=app.eligibility_id,
            attestation=app.attestation,
            denial_reasons=app.denial_reasons,
        )
        mismatch = self._mismatch_reason(prospective)
        if mismatch is not None:
            return self._err("ELIGIBILITY_MISMATCH", mismatch)

        # Apply atomically.
        if certification_email is not None:
            app.applicant_snapshot.certification_email = certification_email
        if phone_day is not None:
            app.applicant_snapshot.phone_day = phone_day
        if mailing_address is not None:
            app.applicant_snapshot.mailing_address = mailing_address
        if eligibility is not None:
            app.eligibility = new_eligibility
        if education is not None:
            app.education = new_education
        if work_history is not None:
            app.work_history = new_work
        if demographics is not None:
            app.demographics = demographics

        return {"application": app.model_dump()}

    @tool
    def upload_document(
        self,
        application_id: str = ACTIVE_APPLICATION_ID,
        doc_type: Optional[str] = None,
        file_name: Optional[str] = None,
    ) -> dict:
        """Attach supporting proof to the application.

        Args:
            application_id: Application to attach to; defaults to the active application.
            doc_type: OFFICIAL_TRANSCRIPT, EMPLOYER_VERIFICATION_LETTER, or RESUME.
            file_name: File name of the attachment.

        Returns:
            Dictionary with the stored document object.
        """
        app = self._application(application_id)
        if app is None:
            return self._err("APPLICATION_NOT_FOUND", "No application exists with that application_id.")
        if app.status not in ("DRAFT", "AUDIT"):
            return self._err(
                "APPLICATION_LOCKED",
                "Documents can be uploaded only while the application is DRAFT or under an open audit.",
            )
        if doc_type not in DOC_TYPES:
            return self._err("INVALID_DOC_TYPE", "doc_type must be OFFICIAL_TRANSCRIPT, EMPLOYER_VERIFICATION_LETTER, or RESUME.")
        if not file_name or not isinstance(file_name, str) or not file_name.strip():
            return self._err("INVALID_FILE_NAME", "A non-empty file_name is required.")

        document = Document(
            document_id=self._next_document_id(),
            doc_type=doc_type,
            file_name=file_name.strip(),
            uploaded_at=self.config.current_time,
            status="UPLOADED",
            review_status="PENDING",
            review_note=None,
        )
        app.documents.append(document)
        return {"document": document.model_dump()}

    @tool
    def remove_document(self, document_id: Optional[str] = None) -> dict:
        """Drop an attachment that has not yet been committed.

        Args:
            document_id: document_id returned by upload_document or shown in application.documents.

        Returns:
            Dictionary with the removed document id and owning application id.
        """
        if not document_id:
            return self._err("DOCUMENT_NOT_FOUND", "No document exists with that document_id.")
        for key in sorted(self.config.applications.keys()):
            app = self.config.applications[key]
            for doc in app.documents:
                if doc.document_id == document_id:
                    if doc.status != "UPLOADED":
                        return self._err("DOCUMENT_SUBMITTED", "A SUBMITTED document cannot be removed.")
                    app.documents = [d for d in app.documents if d.document_id != document_id]
                    return {"removed_document_id": document_id, "application_id": app.application_id}
        return self._err("DOCUMENT_NOT_FOUND", "No document exists with that document_id.")

    @tool
    def pay_invoice(
        self,
        invoice_id: Optional[str] = None,
        card_last4: Optional[str] = None,
        card_expiry: Optional[str] = None,
    ) -> dict:
        """Pay the early-bird member exam invoice with a simulated card.

        Args:
            invoice_id: fee_invoice.invoice_id from the application.
            card_last4: Simulated credit card last four digits.
            card_expiry: Simulated MM/YY expiry.

        Returns:
            Dictionary with the paid invoice object.
        """
        target = None
        for key in sorted(self.config.applications.keys()):
            candidate = self.config.applications[key]
            if candidate.invoice.invoice_id == invoice_id:
                target = candidate
                break
        if target is None:
            return self._err("INVOICE_NOT_FOUND", "No invoice exists with that invoice_id.")
        invoice = target.invoice
        if invoice.status == "PAID":
            return self._err("INVOICE_ALREADY_PAID", "This invoice has already been paid.")
        if self.config.member_profile.membership_status != "ACTIVE":
            return self._err(
                "MEMBER_PRICE_INELIGIBLE",
                "Member pricing requires an ACTIVE SHRM membership at the time of application.",
            )
        if not self._card_valid(card_last4, card_expiry):
            return self._err("PAYMENT_DECLINED", "The card was declined; the invoice remains unpaid.")

        invoice.status = "PAID"
        invoice.paid_at = self.config.current_time
        invoice.receipt_number = self._next_receipt_number()
        return {
            "invoice": {
                "invoice_id": invoice.invoice_id,
                "application_id": invoice.application_id,
                "amount_due": invoice.amount_due,
                "status": invoice.status,
                "paid_at": invoice.paid_at,
                "receipt_number": invoice.receipt_number,
            }
        }

    @tool
    def submit_application(
        self,
        application_id: str = ACTIVE_APPLICATION_ID,
        code_of_ethics_accepted: Optional[bool] = None,
    ) -> dict:
        """Submit the complete, paid application for credentialing review.

        Args:
            application_id: Application to submit; defaults to the active application.
            code_of_ethics_accepted: Affirmation of the SHRM Code of Ethics; must be true.

        Returns:
            Dictionary with the submitted application and acknowledgement message.
        """
        app = self._application(application_id)
        if app is None:
            return self._err("APPLICATION_NOT_FOUND", "No application exists with that application_id.")
        if app.status != "DRAFT":
            return self._err("APPLICATION_NOT_DRAFT", "Only a DRAFT application can be submitted.")
        if app.invoice.status != "PAID":
            return self._err("FEES_UNPAID", "The exam invoice must be paid before the application can be submitted.")
        if code_of_ethics_accepted is not True:
            return self._err(
                "CODE_OF_ETHICS_REQUIRED",
                "Acceptance of the SHRM Code of Ethics and certification policies is required to submit.",
            )
        if self.config.current_time > app.testing_window.application_deadline:
            return self._err(
                "APPLICATION_WINDOW_CLOSED",
                "The application period for this testing window has closed.",
            )
        incomplete = self._completeness_error(app)
        if incomplete is not None:
            return self._err("APPLICATION_INCOMPLETE", incomplete)

        app.status = "SUBMITTED"
        app.submitted_at = self.config.current_time
        app.attestation = Attestation(code_of_ethics_accepted=True, policies_agreed=True)
        for doc in app.documents:
            if doc.status == "UPLOADED":
                doc.status = "SUBMITTED"

        msg = self._post_message(
            message_type="APPLICATION_ACKNOWLEDGED",
            subject="SHRM Certification Application Received",
            body=(
                f"Thank you for submitting your SHRM-CP certification application "
                f"({app.application_id}) for {app.testing_window.name}. Your payment has been "
                "received. SHRM will verify your eligibility, and if your application is selected "
                "for audit you will receive a separate notification with instructions. You will "
                "receive your Authorization to Test within 10 business days after your eligibility "
                "is verified."
            ),
            related_application_id=app.application_id,
            requires_response=False,
            status="OPEN",
            posted_at=self.config.current_time,
        )

        return {
            "application": {
                "application_id": app.application_id,
                "status": app.status,
                "submitted_at": app.submitted_at,
                "attestation": app.attestation.model_dump() if app.attestation else None,
                "invoice": {"status": app.invoice.status},
            },
            "message": self._message_summary(msg),
        }

    @tool
    def list_messages(
        self,
        message_type: Optional[str] = None,
        unread_only: bool = False,
    ) -> dict:
        """List SHRM credentialing correspondence.

        Args:
            message_type: Optional message_type filter.
            unread_only: When true, return only unread messages.

        Returns:
            Dictionary with message summaries.
        """
        result = []
        for m in self._sorted_messages():
            if message_type and m.message_type != message_type:
                continue
            if unread_only and m.read:
                continue
            result.append(self._message_summary(m))
        return {"messages": result}

    @tool
    def get_message(self, message_id: Optional[str] = None) -> dict:
        """Open a portal message in full and mark it read.

        Args:
            message_id: message_id from list_messages or a previous tool result.

        Returns:
            Dictionary with the full message object.
        """
        if not message_id or message_id not in self.config.messages:
            return self._err("MESSAGE_NOT_FOUND", "No message exists with that message_id.")
        message = self.config.messages[message_id]
        message.read = True
        return {"message": message.model_dump()}

    def _audit_letter_body(self, app: ExamApplication) -> str:
        return (
            "SHRM randomly audits a percentage of applications during each testing window. "
            f"Your application ({app.application_id}) has been selected for audit. You must "
            "respond within 10 business days and provide supporting documentation to verify your "
            "years of HR experience and the degree obtained on your application. SHRM does not "
            "contact employers or educational institutions on your behalf. Upload the requested "
            "documentation to the Certification Portal. Failure to comply with the audit, or "
            "falsification or misrepresentation of requested information, will result in denial of "
            "the application and forfeiture of all fees."
        )

    def _validate_document(self, app: ExamApplication, doc: Document) -> tuple:
        """Return (ok, review_note) for a supplied audit document against the claims."""
        if doc.doc_type == "OFFICIAL_TRANSCRIPT":
            if any(
                e.official_transcript_available and bool(e.graduation_date)
                for e in app.education
            ):
                return True, None
            return False, (
                "The transcript does not verify the degree and graduation date claimed on the "
                "application. An official, school-issued transcript is required."
            )
        if doc.doc_type == "EMPLOYER_VERIFICATION_LETTER":
            if any(
                w.employer_name and w.job_title and w.hours_per_calendar_year >= 1000
                and w.hr_duties_percentage >= 50
                for w in app.work_history
            ):
                return True, None
            return False, (
                "The employer verification letter does not verify the employer, HR role, employment "
                "dates, and 1,000+ hours per calendar year in an HR role. A letter on company "
                "letterhead from a supervisor, HR representative, or business owner is required."
            )
        if doc.doc_type == "RESUME":
            if (
                app.eligibility.years_of_hr_experience >= 1
                and any(w.duties_description for w in app.work_history)
            ):
                return True, None
            return False, (
                "The resume does not document years of HR experience and HR responsibilities "
                "matching the application."
            )
        return False, "This document type does not substantiate the audit claims."

    @tool
    def respond_to_message(
        self,
        message_id: Optional[str] = None,
        document_ids: Optional[list] = None,
        response_note: Optional[str] = None,
    ) -> dict:
        """Answer the audit notification with uploaded supporting documents.

        Args:
            message_id: message_id of the OPEN AUDIT_NOTIFICATION.
            document_ids: document_ids returned by upload_document.
            response_note: Optional note accompanying the audit response.

        Returns:
            Dictionary with the responded message, document review outcomes, and new status update.
        """
        if not message_id or message_id not in self.config.messages:
            return self._err("MESSAGE_NOT_FOUND", "No message exists with that message_id.")
        message = self.config.messages[message_id]
        app = self.config.applications.get(message.related_application_id)
        respondable = (
            message.message_type == "AUDIT_NOTIFICATION"
            and message.requires_response
            and message.status == "OPEN"
            and app is not None
            and app.status == "AUDIT"
            and app.audit_due_at is not None
        )
        if not respondable:
            return self._err(
                "MESSAGE_NOT_RESPONDABLE",
                "This message is not an open audit notification awaiting a response.",
            )
        if not document_ids:
            return self._err("NO_DOCUMENTS", "At least one document_id is required in the audit response.")
        now = _parse_date(self.config.current_time)
        due = _parse_date(app.audit_due_at)
        if now is not None and due is not None and now > due:
            return self._err(
                "AUDIT_DEADLINE_PASSED",
                "The 10-business-day audit response deadline has passed.",
            )

        # Resolve all supplied documents before any write.
        supplied = []
        by_id = {d.document_id: d for d in app.documents}
        for doc_id in document_ids:
            if doc_id not in by_id:
                return self._err("DOCUMENT_NOT_FOUND", f"No document exists with document_id {doc_id}.")
            supplied.append(by_id[doc_id])

        # Validate each supplied document; duplicates collapse to one outcome per type.
        accepted_types = set()
        outcomes = []
        for doc in supplied:
            ok, note = self._validate_document(app, doc)
            if ok:
                accepted_types.add(doc.doc_type)
            outcomes.append({"doc": doc, "ok": ok, "note": note})

        complete = all(t in accepted_types for t in REQUIRED_AUDIT_TYPES)

        # Commit the response at the message level.
        message.status = "RESPONDED"
        for outcome in outcomes:
            outcome["doc"].status = "SUBMITTED"
            outcome["doc"].review_status = "ACCEPTED" if outcome["ok"] else "REJECTED"
            outcome["doc"].review_note = outcome["note"]

        if complete:
            app.status = "UNDER_REVIEW"
            subject = "Audit Documentation Received and Under Review"
            body = (
                f"Your audit response for application {app.application_id} has been received. SHRM "
                "will issue your Authorization to Test within 10 business days of successful "
                "eligibility verification."
            )
        else:
            missing = [t for t in REQUIRED_AUDIT_TYPES if t not in accepted_types]
            subject = "Audit Documentation Incomplete"
            lines = [
                f"Your audit response for application {app.application_id} is incomplete and "
                "remains under audit."
            ]
            if missing:
                lines.append("Still missing: " + ", ".join(missing) + ".")
            rejected = [
                o for o in outcomes if not o["ok"] and o["note"]
            ]
            for o in rejected:
                lines.append(
                    f"{o['doc'].doc_type} ({o['doc'].document_id}) was rejected: {o['note']}"
                )
            lines.append(
                "Because the audit notice has been answered, no further response to this notice "
                "can be submitted. The application will be denied if the required documentation is "
                "not on file by the audit deadline."
            )
            body = " ".join(lines)

        new_msg = self._post_message(
            message_type="STATUS_UPDATE",
            subject=subject,
            body=body,
            related_application_id=app.application_id,
            requires_response=False,
            status="OPEN",
            posted_at=self.config.current_time,
        )

        return {
            "message": {"message_id": message.message_id, "status": message.status},
            "documents": [
                {
                    "document_id": o["doc"].document_id,
                    "doc_type": o["doc"].doc_type,
                    "review_status": o["doc"].review_status,
                }
                for o in outcomes
            ],
            "application": {"application_id": app.application_id, "status": app.status},
            "new_message": {
                "message_id": new_msg.message_id,
                "message_type": new_msg.message_type,
                "subject": new_msg.subject,
            },
        }

    @tool
    def track_review_status(self, application_id: str = ACTIVE_APPLICATION_ID) -> dict:
        """Advance the SHRM credentialing clock and surface ladder decisions.

        Args:
            application_id: Application whose review status to advance.

        Returns:
            Dictionary describing the latest status and any posted ladder message.
        """
        app = self._application(application_id)
        if app is None:
            return self._err("APPLICATION_NOT_FOUND", "No application exists with that application_id.")

        if app.status == "DRAFT":
            return self._err("APPLICATION_NOT_SUBMITTED", "The review ladder starts only after the application is submitted.")

        if app.status == "SUBMITTED":
            # Review interval has elapsed: the random audit is selected.
            notified_at = _next_business_day_at(app.submitted_at or self.config.current_time, EDT_NINE_AM)
            self.config.current_time = notified_at
            app.audit_notified_at = notified_at
            notified_date = _parse_date(notified_at)
            # The 10-business-day response window runs from the day after the notice
            # posts (the posting day is not counted as a full response day), so the
            # enforced deadline is 10 business days after the notification date and
            # matches the letter's "within 10 business days" promise.
            app.audit_due_at = _add_business_days(notified_date, 10).isoformat()
            app.status = "AUDIT"
            audit_msg = self._post_message(
                message_type="AUDIT_NOTIFICATION",
                subject="Your SHRM-CP Exam Application Has Been Selected for Audit",
                body=self._audit_letter_body(app),
                related_application_id=app.application_id,
                requires_response=True,
                status="OPEN",
                posted_at=notified_at,
            )
            return {
                "application_id": app.application_id,
                "status": app.status,
                "audit_notified_at": app.audit_notified_at,
                "audit_due_at": app.audit_due_at,
                "latest_message": self._track_message_summary(audit_msg),
            }

        if app.status == "AUDIT":
            # One business day passes; deny only once the deadline is behind us.
            advanced = _add_business_days(_parse_date(self.config.current_time), 1)
            advanced_at = f"{advanced.isoformat()}T{EDT_NINE_AM}"
            self.config.current_time = advanced_at
            due = _parse_date(app.audit_due_at)
            if due is not None and advanced > due:
                return self._deny_application(app)
            audit_msg = self._latest_message(app.application_id, "AUDIT_NOTIFICATION")
            return {
                "application_id": app.application_id,
                "status": app.status,
                "audit_notified_at": app.audit_notified_at,
                "audit_due_at": app.audit_due_at,
                "latest_message": self._track_message_summary(audit_msg) if audit_msg else None,
            }

        if app.status == "UNDER_REVIEW":
            # Successful audit review: issue the Authorization to Test.
            decision_at = f"{_add_business_days(_parse_date(self.config.current_time), 1).isoformat()}T{EDT_TEN_AM}"
            self.config.current_time = decision_at
            app.status = "APPROVED"
            app.decision_at = decision_at
            app.eligibility_id = "SHRM-2026-0441-77"
            window = app.testing_window
            label = _window_label(window.testing_start, window.testing_end)
            att_msg = self._post_message(
                message_type="ATT_LETTER",
                subject="Authorization to Test - SHRM-CP",
                body=(
                    "Your SHRM-CP certification application has been approved. You are authorized "
                    f"to test during the {label} testing window. Your Eligibility ID is "
                    f"{app.eligibility_id} and is listed at the top of this letter. You will need "
                    "your Eligibility ID when you contact Prometric to schedule your exam "
                    "appointment at prometric.com/shrm or 888.736.0134. The first and last name on "
                    "the government-issued ID you present on test day must match the name on this "
                    "application."
                ),
                related_application_id=app.application_id,
                requires_response=False,
                status="CLOSED",
                posted_at=decision_at,
            )
            return {
                "application_id": app.application_id,
                "status": app.status,
                "eligibility_id": app.eligibility_id,
                "decision_at": app.decision_at,
                "eligibility_window": {
                    "testing_start": window.testing_start,
                    "testing_end": window.testing_end,
                },
                "latest_message": self._track_message_summary(att_msg),
            }

        if app.status == "APPROVED":
            window = app.testing_window
            att_msg = self._latest_message(app.application_id, "ATT_LETTER")
            return {
                "application_id": app.application_id,
                "status": app.status,
                "eligibility_id": app.eligibility_id,
                "decision_at": app.decision_at,
                "eligibility_window": {
                    "testing_start": window.testing_start,
                    "testing_end": window.testing_end,
                },
                "latest_message": self._track_message_summary(att_msg) if att_msg else None,
            }

        if app.status == "DENIED":
            deny_msg = self._latest_message(app.application_id, "APPLICATION_DENIED")
            return {
                "application_id": app.application_id,
                "status": app.status,
                "denial_reasons": app.denial_reasons,
                "decision_at": app.decision_at,
                "latest_message": self._track_message_summary(deny_msg) if deny_msg else None,
            }

        return self._err("APPLICATION_NOT_SUBMITTED", "The review ladder starts only after the application is submitted.")

    def _deny_application(self, app: ExamApplication) -> dict:
        """Deny an AUDIT application for noncompliance; fees are forfeited."""
        decision_at = self.config.current_time
        app.status = "DENIED"
        app.decision_at = decision_at
        app.denial_reasons = ["AUDIT_NONCOMPLIANCE"]
        # Invoice intentionally remains PAID: all fees are forfeited.
        window = app.testing_window
        label = _window_label(window.testing_start, window.testing_end)
        deny_msg = self._post_message(
            message_type="APPLICATION_DENIED",
            subject="Application Denied - Audit Noncompliance",
            body=(
                f"Your SHRM-CP certification application was denied because the required audit "
                "documentation was not provided within the 10-business-day deadline. All fees paid "
                "for this application are forfeited and nonrefundable. You are not authorized to "
                f"test during the {label} testing window."
            ),
            related_application_id=app.application_id,
            requires_response=False,
            status="CLOSED",
            posted_at=decision_at,
        )
        return {
            "application_id": app.application_id,
            "status": app.status,
            "denial_reasons": app.denial_reasons,
            "decision_at": app.decision_at,
            "latest_message": self._track_message_summary(deny_msg),
        }

    @tool
    def list_testing_windows(self, year: int = 2026) -> dict:
        """List the official testing windows and fee schedule for a year.

        Args:
            year: Calendar year to list windows for.

        Returns:
            Dictionary with windows and the published fee schedule.
        """
        if year != 2026:
            return {"windows": [], "fee_schedule": {}}
        return {
            "windows": [
                {
                    "code": "W1-2026",
                    "name": "First Test Window 2026 (May 1 - July 15)",
                    "testing_start": "2026-05-01",
                    "testing_end": "2026-07-15",
                    "periods": [
                        {
                            "period": "EARLY_BIRD",
                            "application_start": "2026-01-05",
                            "application_deadline": "2026-04-30T23:59:00-04:00",
                        },
                        {
                            "period": "STANDARD",
                            "application_start": "2026-05-01",
                            "application_deadline": "2026-05-29T23:59:00-04:00",
                        },
                    ],
                },
                {
                    "code": "W2-2026",
                    "name": "Second Test Window 2026 (Dec 1, 2026 - Feb 15, 2027)",
                    "testing_start": "2026-12-01",
                    "testing_end": "2027-02-15",
                    "periods": [
                        {
                            "period": "EARLY_BIRD",
                            "application_start": "2026-06-03",
                            "application_deadline": "2026-08-31T23:59:00-04:00",
                        },
                        {
                            "period": "STANDARD",
                            "application_start": "2026-09-01",
                            "application_deadline": "2026-12-24T23:59:00-04:00",
                        },
                    ],
                },
            ],
            "fee_schedule": {
                "SHRM_CP_SCP_MEMBER_EARLY_BIRD": 350.0,
                "SHRM_CP_SCP_MEMBER_STANDARD": 399.0,
                "SHRM_CP_SCP_NONMEMBER_EARLY_BIRD": 450.0,
                "SHRM_CP_SCP_NONMEMBER_STANDARD": 499.0,
            },
        }


TOOL_CLASS = SHRMCertificationPortal
