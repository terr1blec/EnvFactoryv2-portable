from datetime import datetime, timedelta
from typing import Dict, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Fixed environment constants (America/New_York)
# ---------------------------------------------------------------------------
EARLY_DEADLINE = "2027-03-15T23:59:59-04:00"
APPLICATION_DEADLINE = "2027-03-20T23:59:59-04:00"
PAPERWORK_DEADLINE = "2027-04-13T23:59:59-04:00"
CLASS_START = "2027-04-27T00:00:00-04:00"
CLINICAL_START = "2027-06-01T00:00:00-04:00"
CLASS_END = "2027-06-22T00:00:00-04:00"
HEALTH_EXAM_MIN_DATE = "2026-06-01"


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------
class Institution(BaseModel):
    """Sponsoring institution for the program."""
    name: str = Field(..., description="Institution name")
    phone: str = Field(..., description="Main phone line")


class Hours(BaseModel):
    """Program training-hour breakdown."""
    total: int = Field(..., ge=0, description="Total training hours")
    theory: int = Field(..., ge=0, description="Theory hours")
    clinical: int = Field(..., ge=0, description="Clinical hours")


class Contact(BaseModel):
    """Program contact person."""
    name: str = Field(..., description="Contact name")
    role: str = Field(..., description="Contact role")
    phone: str = Field(..., description="Contact phone")
    email: str = Field(..., description="Contact email")


class Program(BaseModel):
    """Read-only reference record for the SCC NAA 100 program."""
    id: str = Field(..., description="Program id")
    name: str = Field(..., description="Course name")
    institution: Institution = Field(..., description="Sponsoring institution")
    campus: str = Field(..., description="Campus/site")
    city: str = Field(..., description="Program city")
    county: str = Field(..., description="Program county")
    hours: Hours = Field(..., description="Training hours breakdown")
    length_weeks: int = Field(..., ge=0, description="Program length in weeks")
    format: str = Field(..., description="Delivery format")
    clinical_setting: str = Field(..., description="Clinical placement setting")
    state_approved: bool = Field(..., description="Kentucky state approval flag")
    contact: Contact = Field(..., description="Program contact")
    source: str = Field(..., description="Citation for program facts")


class Cohort(BaseModel):
    """Spring 2027 cohort carrying deadlines, pricing, and seats."""
    id: str = Field(..., description="Cohort id")
    program_id: str = Field(..., description="Owning program id")
    label: str = Field(..., description="Cohort label")
    start_date: str = Field(..., description="Class start date (YYYY-MM-DD)")
    end_date: str = Field(..., description="Class end date (YYYY-MM-DD)")
    clinical_start_date: str = Field(..., description="Clinical rotation start date (YYYY-MM-DD)")
    application_deadline: str = Field(..., description="Hard application deadline date (YYYY-MM-DD)")
    early_registration_deadline: str = Field(..., description="Early-registration discount deadline date (YYYY-MM-DD)")
    paperwork_deadline: str = Field(..., description="All-paperwork deadline date (YYYY-MM-DD)")
    seats_capacity: int = Field(..., ge=0, description="Total cohort seats")
    seats_remaining: int = Field(..., ge=0, description="Available seats")
    status: Literal["open", "waitlist", "full", "started", "completed"] = Field(..., description="Cohort status")
    tuition: int = Field(..., ge=0, description="Course tuition")
    early_discount_amount: int = Field(..., ge=0, description="Early-registration discount amount")
    meeting_pattern: str = Field(..., description="Class meeting cadence")
    notes: Optional[str] = Field(default=None, description="Cohort notes")


class Applicant(BaseModel):
    """The person applying."""
    id: str = Field(..., description="Applicant id")
    first_name: str = Field(..., description="Legal first name")
    last_name: str = Field(..., description="Legal last name")
    date_of_birth: str = Field(..., description="Date of birth (YYYY-MM-DD)")
    age: int = Field(..., ge=0, description="Derived age")
    ky_resident: bool = Field(..., description="Whether the mailing address is in Kentucky")
    address: str = Field(..., description="Mailing address")
    phone: str = Field(..., description="Contact phone")
    email: str = Field(..., description="Contact email")
    education_status: Literal["hs_diploma", "ged", "none"] = Field(..., description="Education status")
    created_at: str = Field(..., description="Creation timestamp (America/New_York)")


class Application(BaseModel):
    """Admission record owning discount, payment, and decision state."""
    id: str = Field(..., description="Application id")
    applicant_id: str = Field(..., description="Owning applicant id")
    cohort_id: str = Field(..., description="Target cohort id")
    status: Literal["draft", "submitted", "under_review", "accepted", "waitlisted", "denied", "withdrawn", "enrolled"] = Field(..., description="Lifecycle status")
    submitted_at: Optional[str] = Field(default=None, description="Submission timestamp")
    early_registration_qualified: bool = Field(default=False, description="Early-registration discount qualification")
    discount_applied: int = Field(default=0, ge=0, description="Applied discount amount")
    total_due: int = Field(default=750, ge=0, description="Total amount due")
    total_paid: int = Field(default=0, ge=0, description="Total amount paid")
    payment_status: Literal["unpaid", "partial", "paid_in_full"] = Field(default="unpaid", description="Derived payment status")
    decision_date: Optional[str] = Field(default=None, description="Admission decision timestamp")
    decision_notes: Optional[str] = Field(default=None, description="Admission decision notes")
    notes: Optional[str] = Field(default=None, description="Free text")


class Requirement(BaseModel):
    """Seeded clinical paperwork requirement definition."""
    id: str = Field(..., description="Requirement id")
    category: Literal["health_screening", "background_check"] = Field(..., description="Requirement category")
    name: str = Field(..., description="Short name")
    description: str = Field(..., description="Full verbatim wording")
    source: str = Field(..., description="Citation")
    required: bool = Field(..., description="Always required")
    deadline_role: str = Field(..., description="Deadline bucket")
    sort_order: int = Field(..., ge=1, description="Display order")


class PaperworkItem(BaseModel):
    """Per-applicant tracking record for one requirement."""
    id: str = Field(..., description="Item id")
    applicant_id: str = Field(..., description="Owning applicant id")
    requirement_id: str = Field(..., description="Requirement being tracked")
    status: Literal["not_started", "in_progress", "submitted", "approved", "flagged"] = Field(..., description="Lifecycle status")
    submitted_at: Optional[str] = Field(default=None, description="Submission timestamp")
    approved_at: Optional[str] = Field(default=None, description="Approval timestamp")
    flagged_reason: Optional[str] = Field(default=None, description="Flag reason")
    exam_date: Optional[str] = Field(default=None, description="Physical exam date (health item)")
    tb_step1_at: Optional[str] = Field(default=None, description="TB step-1 placement date (YYYY-MM-DD)")
    tb_step1_result: Optional[str] = Field(default=None, description="TB step-1 result")
    tb_step2_at: Optional[str] = Field(default=None, description="TB step-2 read date (YYYY-MM-DD)")
    tb_step2_result: Optional[str] = Field(default=None, description="TB step-2 result")
    chest_xray_required: bool = Field(default=False, description="Chest x-ray required after a positive PPD step")
    chest_xray_result: Optional[str] = Field(default=None, description="Chest x-ray result")
    notes: Optional[str] = Field(default=None, description="Free text")
    updated_at: str = Field(..., description="Last change timestamp (America/New_York)")


class Appointment(BaseModel):
    """Booked clinical appointment advancing a paperwork item."""
    id: str = Field(..., description="Appointment id")
    applicant_id: str = Field(..., description="Owning applicant id")
    paperwork_item_id: str = Field(..., description="Paperwork item advanced")
    type: Literal["physical_exam", "tb_test_step1", "tb_test_step2", "chest_xray"] = Field(..., description="Appointment kind")
    provider_id: str = Field(..., description="Provider id")
    scheduled_at: str = Field(..., description="Scheduled datetime (America/New_York)")
    status: Literal["scheduled", "completed", "cancelled"] = Field(..., description="Appointment status")
    result: Optional[str] = Field(default=None, description="Recorded result")
    notes: Optional[str] = Field(default=None, description="Free text")


class BackgroundCheckRequest(BaseModel):
    """Background-check request lifecycle."""
    id: str = Field(..., description="Request id")
    applicant_id: str = Field(..., description="Owning applicant id")
    paperwork_item_id: str = Field(..., description="The req-bg paperwork item")
    agency: str = Field(..., description="Check scope")
    requested_at: str = Field(..., description="Initiation timestamp")
    status: Literal["requested", "clear", "flagged"] = Field(..., description="Outcome")
    report_reference: Optional[str] = Field(default=None, description="Report/control number")
    fee: int = Field(default=0, ge=0, description="Fee (0 in this environment)")


class Payment(BaseModel):
    """Tuition payment against an application."""
    id: str = Field(..., description="Payment id")
    application_id: str = Field(..., description="Owning application id")
    amount: int = Field(..., gt=0, description="Amount paid in USD")
    paid_at: str = Field(..., description="Payment timestamp (America/New_York)")
    method: Literal["card", "check", "cash", "scholarship"] = Field(..., description="Payment method")
    kind: Literal["tuition"] = Field(default="tuition", description="Payment kind")
    receipt_id: str = Field(..., description="Receipt number")


class Provider(BaseModel):
    """Regional appointment provider directory entry."""
    id: str = Field(..., description="Provider id")
    name: str = Field(..., description="Facility name")
    city: str = Field(..., description="City")
    type: Literal["tb_testing", "physical_exam", "both"] = Field(..., description="Services offered")


class Counters(BaseModel):
    """Deterministic id counters."""
    applicant_seq: int = Field(default=0, ge=0, description="Applicant id counter")
    application_seq: int = Field(default=0, ge=0, description="Application id counter")
    paperwork_seq: int = Field(default=0, ge=0, description="Paperwork item id counter")
    appointment_seq: int = Field(default=0, ge=0, description="Appointment id counter")
    background_request_seq: int = Field(default=0, ge=0, description="Background request id counter")
    payment_seq: int = Field(default=0, ge=0, description="Payment id counter")


def _default_program() -> Program:
    return Program(
        id="scc-naa100-laurel-south",
        name="NAA 100 – Nursing Assistant Skills I",
        institution=Institution(name="Somerset Community College", phone="(877) 629-9722"),
        campus="Laurel Campus South",
        city="London",
        county="Laurel",
        hours=Hours(total=75, theory=59, clinical=16),
        length_weeks=8,
        format="hybrid",
        clinical_setting="Area nursing homes",
        state_approved=True,
        contact=Contact(
            name="Christy Crabtree",
            role="Nurse Aide Instructor",
            phone="606-451-6841",
            email="christy.crabtree@kctcs.edu",
        ),
        source="SCC program page; caregiverlist.com – SCC Laurel Campus South",
    )


def _default_cohort() -> Cohort:
    return Cohort(
        id="scc-naa100-spring2027",
        program_id="scc-naa100-laurel-south",
        label="Spring 2027 8-week AM/PM",
        start_date="2027-04-27",
        end_date="2027-06-22",
        clinical_start_date="2027-06-01",
        application_deadline="2027-03-20",
        early_registration_deadline="2027-03-15",
        paperwork_deadline="2027-04-13",
        seats_capacity=10,
        seats_remaining=10,
        status="open",
        tuition=750,
        early_discount_amount=50,
        meeting_pattern="Meets one day a week",
        notes=None,
    )


def _default_requirements() -> Dict[str, Requirement]:
    reqs = [
        Requirement(
            id="req-health-form",
            category="health_screening",
            name="Health form & physical exam",
            description="Complete the SCC Nurse Aide Health Form and physical examination by a licensed healthcare provider (physician, APRN, or PA). Physical must be within 12 months of the clinical start date. Document conditions affecting clinical duties.",
            source="Scenario spec; SCC Health Sciences Division standard",
            required=True,
            deadline_role="paperwork",
            sort_order=1,
        ),
        Requirement(
            id="req-tb",
            category="health_screening",
            name="TB test (2-step)",
            description="2-step TB skin test (PPD) required: step 2 must be read 1–3 weeks after step 1; a TB blood test (IGRA) may substitute. If PPD is positive, chest x-ray and symptom screening are required.",
            source="SCC program page",
            required=True,
            deadline_role="paperwork",
            sort_order=2,
        ),
        Requirement(
            id="req-bg",
            category="background_check",
            name="Background check / drug screen",
            description="Background check/drug screen required: KY State Police criminal records check plus KY Nurse Aide Abuse Registry / Adult Caregiver Misconduct Registry (KRS 216.789).",
            source="SCC program page; KRS 216.789",
            required=True,
            deadline_role="paperwork",
            sort_order=3,
        ),
    ]
    return {r.id: r for r in reqs}


def _default_providers() -> Dict[str, Provider]:
    providers = [
        Provider(id="prov-pulaski-hd", name="Pulaski County Health Department", city="Somerset", type="tb_testing"),
        Provider(id="prov-laurel-hd", name="Laurel County Health Department", city="London", type="tb_testing"),
        Provider(id="prov-lcr-occ", name="Lake Cumberland Regional Hospital – Occupational Health", city="Somerset", type="physical_exam"),
        Provider(id="prov-sjl-occ", name="Saint Joseph London – Occupational Health", city="London", type="physical_exam"),
        Provider(id="prov-cfm", name="Cumberland Family Medical", city="Somerset / London", type="both"),
        Provider(id="prov-somerset-uc", name="MedExpress Urgent Care", city="Somerset", type="both"),
    ]
    return {p.id: p for p in providers}


class SCCNaa100State(BaseModel):
    """Top-level scenario model holding the full tracker state."""
    current_time: str = Field(default="2027-03-10T09:00:00-04:00", description="Fixed environment clock (America/New_York)")
    program: Program = Field(default_factory=_default_program, description="Program reference record")
    cohort: Cohort = Field(default_factory=_default_cohort, description="Spring 2027 cohort")
    requirements: Dict[str, Requirement] = Field(default_factory=_default_requirements, description="Seeded requirements keyed by id")
    providers: Dict[str, Provider] = Field(default_factory=_default_providers, description="Provider directory keyed by id")
    applicants: Dict[str, Applicant] = Field(default_factory=dict, description="Applicants keyed by id")
    applications: Dict[str, Application] = Field(default_factory=dict, description="Applications keyed by id")
    paperwork_items: Dict[str, PaperworkItem] = Field(default_factory=dict, description="Paperwork items keyed by id")
    appointments: Dict[str, Appointment] = Field(default_factory=dict, description="Appointments keyed by id")
    background_requests: Dict[str, BackgroundCheckRequest] = Field(default_factory=dict, description="Background requests keyed by id")
    payments: Dict[str, Payment] = Field(default_factory=dict, description="Payments keyed by id")
    counters: Counters = Field(default_factory=Counters, description="Deterministic id counters")


DATABASE_SCHEMA = [
    Institution,
    Hours,
    Contact,
    Program,
    Cohort,
    Applicant,
    Application,
    Requirement,
    PaperworkItem,
    Appointment,
    BackgroundCheckRequest,
    Payment,
    Provider,
    Counters,
    SCCNaa100State,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------
class SCCNaa100Tracker:
    """Single-applicant tracker for the SCC NAA 100 Spring 2027 cohort."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = SCCNaa100State(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_dt(value: str) -> datetime:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            raise ValueError("datetime must include a timezone offset")
        return dt

    @staticmethod
    def _parse_date(value: str):
        if isinstance(value, datetime):
            return value.date()
        try:
            return datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            return datetime.fromisoformat(value).date()

    def _now_dt(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time)

    def _days_until(self, cutoff: str) -> int:
        now = self._now_dt()
        return (datetime.fromisoformat(cutoff).date() - now.date()).days

    def _date_str(self, iso: str) -> str:
        return datetime.fromisoformat(iso).date().isoformat()

    @staticmethod
    def _num_suffix(value: str) -> int:
        return int(value.rsplit("-", 1)[-1])

    def _age(self, dob) -> int:
        today = self._now_dt().date()
        return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))

    def _ky_resident(self, address: str) -> bool:
        upper = address.upper()
        tokens = [t.strip(".") for t in upper.replace(",", " ").split()]
        return "KY" in tokens or "KENTUCKY" in upper

    def _cohort_status(self) -> str:
        now = self._now_dt()
        cohort = self.config.cohort
        if now >= self._parse_dt(CLASS_END):
            return "completed"
        if now >= self._parse_dt(CLASS_START):
            return "started"
        if cohort.seats_remaining <= 0:
            return "waitlist"
        return "open"

    def _payments_for(self, application_id: str):
        return sorted(
            [p for p in self.config.payments.values() if p.application_id == application_id],
            key=lambda p: self._num_suffix(p.id),
        )

    def _paperwork_for(self, applicant_id: str):
        return sorted(
            [p for p in self.config.paperwork_items.values() if p.applicant_id == applicant_id],
            key=lambda p: (self.config.requirements[p.requirement_id].sort_order, self._num_suffix(p.id)),
        )

    def _bg_requests_for(self, item_id: str):
        return sorted(
            [r for r in self.config.background_requests.values() if r.paperwork_item_id == item_id],
            key=lambda r: self._num_suffix(r.id),
        )

    def _recompute_finances(self, app: Application) -> None:
        cohort = self.config.cohort
        early_dt = self._parse_dt(EARLY_DEADLINE)
        submitted_ok = app.submitted_at is not None and self._parse_dt(app.submitted_at) <= early_dt
        paid_ok = any(self._parse_dt(p.paid_at) <= early_dt for p in self._payments_for(app.id))
        qualified = submitted_ok and paid_ok
        app.early_registration_qualified = qualified
        app.discount_applied = cohort.early_discount_amount if qualified else 0
        app.total_due = cohort.tuition - app.discount_applied
        app.total_paid = sum(p.amount for p in self._payments_for(app.id))
        if app.total_paid <= 0:
            app.payment_status = "unpaid"
        elif app.total_paid >= app.total_due:
            app.payment_status = "paid_in_full"
        else:
            app.payment_status = "partial"

    def _posture(self, item: PaperworkItem) -> str:
        if item.status != "approved" and self._now_dt() > self._parse_dt(PAPERWORK_DEADLINE):
            return "overdue"
        if item.status in ("approved", "submitted", "in_progress"):
            return "on_track"
        if item.status == "not_started":
            return "due_soon"
        if item.status == "flagged":
            return "at_risk"
        return "on_track"

    def _all_paperwork_approved(self, applicant_id: str) -> bool:
        items = self._paperwork_for(applicant_id)
        return len(items) == 3 and all(i.status == "approved" for i in items)

    def _tb_next_step(self, item: PaperworkItem) -> str:
        step1 = self._parse_date(item.tb_step1_at)
        lo = (step1 + timedelta(days=7)).isoformat()
        hi = (step1 + timedelta(days=21)).isoformat()
        return f"Schedule tb_test_step2 between {lo} and {hi} (7–21 days after step 1)."

    def _tb_steps_complete(self, item: PaperworkItem) -> str:
        if item.tb_step1_at is None:
            return "not started"
        if item.tb_step2_at is None:
            return f"1 of 2 {item.tb_step1_result}"
        return f"2 of 2 (step1 {item.tb_step1_result}, step2 {item.tb_step2_result})"

    def _health_next_action(self, item: PaperworkItem) -> str:
        if item.status == "approved":
            return "Complete"
        if item.status == "submitted":
            return "Awaiting program approval"
        if item.status == "flagged":
            return "Resolve the flag and re-submit the health form"
        if item.status == "not_started":
            return "Schedule a physical exam appointment"
        if item.exam_date:
            return "Submit the completed health form to SCC"
        return "Schedule a physical exam appointment"

    def _tb_next_action(self, item: PaperworkItem) -> str:
        if item.status == "approved":
            return "Complete"
        if item.status == "submitted":
            return "Awaiting program approval"
        if item.status == "not_started":
            return "Schedule TB test step 1"
        if item.status == "flagged":
            if item.chest_xray_result == "active_tb":
                return "Active TB on chest x-ray; cannot be approved — contact SCC Health Sciences"
            if item.chest_xray_required and not item.chest_xray_result:
                return "Schedule a chest x-ray (required after positive PPD)"
            if item.chest_xray_result == "no_active_tb":
                return "Submit TB results to SCC"
            return "Resolve the TB flag and re-submit"
        # in_progress
        if item.chest_xray_result == "no_active_tb":
            return "Submit TB results to SCC"
        if item.tb_step1_at is None:
            return "Schedule TB test step 1"
        if item.tb_step2_at is None:
            return "Schedule tb_test_step2 read 7–21 days after step 1"
        if item.tb_step1_result == "negative" and item.tb_step2_result == "negative":
            return "Submit TB results to SCC"
        return "Resolve the TB flag and re-submit"

    def _bg_next_action(self, item: PaperworkItem) -> str:
        if item.status == "approved":
            return "Complete"
        if item.status == "submitted":
            return "Awaiting program approval"
        if item.status == "flagged":
            return "Contact SCC Health Sciences; re-initiate background check after resolution"
        if item.status == "not_started":
            return "Initiate the background check"
        if any(r.status == "clear" for r in self._bg_requests_for(item.id)):
            return "Submit background check clearance to SCC"
        if any(r.status == "requested" for r in self._bg_requests_for(item.id)):
            return "Awaiting background check result"
        return "Initiate the background check"

    # ------------------------------------------------------------------
    # Reference & discovery tools
    # ------------------------------------------------------------------
    @tool
    def get_program_overview(self) -> dict:
        """Return the program, the Spring 2027 cohort, and days until the key deadlines.

        Returns:
            Dictionary with program, cohort, now, and deadline day counts.
        """
        cohort = self.config.cohort
        return {
            "program": self.config.program.model_dump(),
            "cohort": {
                "id": cohort.id,
                "label": cohort.label,
                "start_date": cohort.start_date,
                "end_date": cohort.end_date,
                "clinical_start_date": cohort.clinical_start_date,
                "application_deadline": cohort.application_deadline,
                "early_registration_deadline": cohort.early_registration_deadline,
                "paperwork_deadline": cohort.paperwork_deadline,
                "seats_remaining": cohort.seats_remaining,
                "status": self._cohort_status(),
                "tuition": cohort.tuition,
                "early_discount_amount": cohort.early_discount_amount,
            },
            "now": self.config.current_time,
            "days_until_early_deadline": self._days_until(EARLY_DEADLINE),
            "days_until_application_deadline": self._days_until(APPLICATION_DEADLINE),
        }

    @tool
    def list_requirements(self) -> dict:
        """List the seeded paperwork checklist and the shared paperwork deadline.

        Returns:
            Dictionary with the paperwork deadline and the requirement list.
        """
        reqs = sorted(self.config.requirements.values(), key=lambda r: r.sort_order)
        return {
            "paperwork_deadline": self.config.cohort.paperwork_deadline,
            "requirements": [r.model_dump() for r in reqs],
        }

    @tool
    def get_requirement(self, requirement_id: str) -> dict:
        """Return one seeded requirement with its full wording and source.

        Args:
            requirement_id: One of req-health-form, req-tb, or req-bg.

        Returns:
            Dictionary with the requirement, or a not_found refusal.
        """
        req = self.config.requirements.get(requirement_id)
        if req is None:
            return {"error": "not_found", "message": "Requirement not found."}
        return {"requirement": req.model_dump()}

    @tool
    def get_cohort(self) -> dict:
        """Return the current Spring 2027 cohort snapshot with live seats and status.

        Returns:
            Dictionary with the cohort and the fixed environment time.
        """
        cohort = self.config.cohort
        return {
            "cohort": {
                "id": cohort.id,
                "program_id": cohort.program_id,
                "label": cohort.label,
                "start_date": cohort.start_date,
                "end_date": cohort.end_date,
                "clinical_start_date": cohort.clinical_start_date,
                "application_deadline": cohort.application_deadline,
                "early_registration_deadline": cohort.early_registration_deadline,
                "paperwork_deadline": cohort.paperwork_deadline,
                "seats_capacity": cohort.seats_capacity,
                "seats_remaining": cohort.seats_remaining,
                "status": self._cohort_status(),
                "tuition": cohort.tuition,
                "early_discount_amount": cohort.early_discount_amount,
                "meeting_pattern": cohort.meeting_pattern,
                "notes": cohort.notes,
            },
            "now": self.config.current_time,
        }

    @tool
    def get_cost_summary(self, application_id: Optional[str] = None) -> dict:
        """Return tuition, early-discount totals, payment status, and SCC exam fees.

        Args:
            application_id: Optional application id; defaults to the most recent application.

        Returns:
            Dictionary with cost summary and exam fee schedule, or a not_found refusal.
        """
        app = None
        if application_id is not None:
            app = self.config.applications.get(application_id)
            if app is None:
                return {"error": "not_found", "message": "Application not found."}
        elif self.config.applications:
            app = max(self.config.applications.values(), key=lambda a: self._num_suffix(a.id))
        return {
            "tuition": self.config.cohort.tuition,
            "early_discount_amount": self.config.cohort.early_discount_amount,
            "early_registration_total": self.config.cohort.tuition - self.config.cohort.early_discount_amount,
            "standard_total": self.config.cohort.tuition,
            "application_id": app.id if app else None,
            "payment_status": app.payment_status if app else "unpaid",
            "exam_fees": {
                "full_srna": 95,
                "written_only": 40,
                "oral_written": 55,
                "scheduling_contact": "nurseaidetesting@kctcs.edu",
            },
        }

    @tool
    def list_appointment_providers(self) -> dict:
        """List the regional provider directory used for booking appointments.

        Returns:
            Dictionary with the static provider roster.
        """
        providers = sorted(self.config.providers.values(), key=lambda p: p.id)
        return {"providers": [p.model_dump() for p in providers]}

    # ------------------------------------------------------------------
    # Application setup & submission tools
    # ------------------------------------------------------------------
    @tool
    def create_application(
        self,
        first_name: str,
        last_name: str,
        date_of_birth: str,
        address: str,
        phone: str,
        email: str,
        education_status: str,
    ) -> dict:
        """Create the applicant, draft application, and three not_started paperwork items.

        Args:
            first_name: Legal first name.
            last_name: Legal last name.
            date_of_birth: YYYY-MM-DD; age must be at least 16.
            address: Mailing address; KY residency is derived from it.
            phone: Contact phone.
            email: Contact email.
            education_status: hs_diploma, ged, or none.

        Returns:
            Dictionary with the application, applicant, and seeded paperwork list.
        """
        if education_status not in ("hs_diploma", "ged", "none"):
            return {"error": "INVALID_EDUCATION_STATUS", "message": "education_status must be one of hs_diploma, ged, or none."}
        try:
            dob = datetime.strptime(date_of_birth, "%Y-%m-%d").date()
        except ValueError:
            return {"error": "INVALID_DATE_OF_BIRTH", "message": "date_of_birth must be in YYYY-MM-DD format."}
        age = self._age(dob)
        if age < 16:
            return {"error": "UNDERAGE", "message": "Applicant must be at least 16 years old for the Kentucky nurse aide pre-requisite."}
        for existing in self.config.applicants.values():
            if (
                existing.first_name.lower() == first_name.lower()
                and existing.last_name.lower() == last_name.lower()
                and existing.date_of_birth == date_of_birth
            ):
                return {"error": "DUPLICATE_APPLICANT", "message": "An applicant with this name and date of birth already exists."}

        applicant_seq = self.config.counters.applicant_seq + 1
        self.config.counters.applicant_seq = applicant_seq
        applicant_id = f"APP-A{applicant_seq}"
        applicant = Applicant(
            id=applicant_id,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=date_of_birth,
            age=age,
            ky_resident=self._ky_resident(address),
            address=address,
            phone=phone,
            email=email,
            education_status=education_status,
            created_at=self.config.current_time,
        )
        self.config.applicants[applicant_id] = applicant

        app_seq = self.config.counters.application_seq + 1
        self.config.counters.application_seq = app_seq
        application_id = f"APP-2027-{app_seq:03d}"
        application = Application(
            id=application_id,
            applicant_id=applicant_id,
            cohort_id=self.config.cohort.id,
            status="draft",
            submitted_at=None,
            early_registration_qualified=False,
            discount_applied=0,
            total_due=self.config.cohort.tuition,
            total_paid=0,
            payment_status="unpaid",
            decision_date=None,
            decision_notes=None,
            notes=None,
        )
        self.config.applications[application_id] = application

        paperwork = []
        for req_id in ("req-health-form", "req-tb", "req-bg"):
            item_seq = self.config.counters.paperwork_seq + 1
            self.config.counters.paperwork_seq = item_seq
            item_id = f"PI-{item_seq}"
            item = PaperworkItem(
                id=item_id,
                applicant_id=applicant_id,
                requirement_id=req_id,
                status="not_started",
                submitted_at=None,
                approved_at=None,
                flagged_reason=None,
                exam_date=None,
                tb_step1_at=None,
                tb_step1_result=None,
                tb_step2_at=None,
                tb_step2_result=None,
                chest_xray_required=False,
                chest_xray_result=None,
                notes=None,
                updated_at=self.config.current_time,
            )
            self.config.paperwork_items[item_id] = item
            paperwork.append({"paperwork_item_id": item_id, "requirement_id": req_id, "status": "not_started"})

        return {
            "application": {
                "id": application.id,
                "applicant_id": application.applicant_id,
                "cohort_id": application.cohort_id,
                "status": application.status,
                "submitted_at": application.submitted_at,
                "early_registration_qualified": application.early_registration_qualified,
                "discount_applied": application.discount_applied,
                "total_due": application.total_due,
                "total_paid": application.total_paid,
                "payment_status": application.payment_status,
            },
            "applicant": applicant.model_dump(),
            "paperwork": paperwork,
        }

    @tool
    def submit_application(self, application_id: str, submitted_at: Optional[str] = None) -> dict:
        """Submit the draft application, consume a seat, and expose discount guidance.

        Args:
            application_id: Application id from create_application.
            submitted_at: Optional submission timestamp; defaults to now.

        Returns:
            Dictionary with the updated application, cohort_after, and discount hint.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "not_found", "message": "Application not found."}
        if app.status != "draft":
            return {"error": "ALREADY_SUBMITTED", "message": "This application has already been submitted."}
        applicant = self.config.applicants[app.applicant_id]
        if applicant.education_status not in ("hs_diploma", "ged"):
            return {"error": "EDUCATION_REQUIRED", "message": "A high school diploma or G.E.D. is required to submit the application."}
        cohort = self.config.cohort
        if cohort.seats_remaining <= 0:
            return {"error": "COHORT_FULL", "message": "The Spring 2027 cohort is full; the application was not submitted."}
        if submitted_at is None:
            submitted_at = self.config.current_time
        try:
            submitted_dt = self._parse_dt(submitted_at)
        except ValueError:
            return {"error": "INVALID_DATETIME", "message": "submitted_at must be a valid America/New_York ISO-8601 timestamp."}

        late = submitted_dt > self._parse_dt(APPLICATION_DEADLINE)
        app.submitted_at = submitted_at
        app.status = "waitlisted" if late else "submitted"
        cohort.seats_remaining -= 1
        cohort.status = self._cohort_status()
        self._recompute_finances(app)

        result = {
            "application": {
                "id": app.id,
                "status": app.status,
                "submitted_at": app.submitted_at,
                "early_registration_qualified": app.early_registration_qualified,
                "total_due": app.total_due,
            },
            "cohort_after": {
                "id": cohort.id,
                "seats_remaining": cohort.seats_remaining,
                "status": cohort.status,
            },
        }
        if late:
            result["waitlisted_reason"] = "Submitted after the 2027-03-20 application deadline."
            result["discount_hint"] = (
                "The early-registration discount deadline (2027-03-15T23:59:59-04:00) has passed; "
                "the standard $750 tuition applies."
            )
        else:
            result["discount_hint"] = (
                "Pay any tuition amount by 2027-03-15T23:59:59-04:00 to lock in the $50 "
                "early-registration discount (total due drops to $700)."
            )
        return result

    @tool
    def quote_early_registration(self, application_id: str) -> dict:
        """Quote the current early-registration discount qualification.

        Args:
            application_id: Application id.

        Returns:
            Dictionary with qualification, discount, deadline, and amount still saved.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "not_found", "message": "Application not found."}
        early_dt = self._parse_dt(EARLY_DEADLINE)
        submitted_ok = app.submitted_at is not None and self._parse_dt(app.submitted_at) <= early_dt
        paid_ok = any(self._parse_dt(p.paid_at) <= early_dt for p in self._payments_for(app.id))
        qualified = submitted_ok and paid_ok
        now = self._now_dt()
        if qualified:
            amount_still_saved = 0
        elif now <= early_dt and (app.submitted_at is None or submitted_ok):
            amount_still_saved = self.config.cohort.early_discount_amount
        else:
            amount_still_saved = 0
        return {
            "application_id": app.id,
            "early_registration_qualified": qualified,
            "discount_applied": app.discount_applied,
            "deadline": EARLY_DEADLINE,
            "amount_still_saved": amount_still_saved,
            "total_due": app.total_due,
        }

    @tool
    def pay_registration_fee(self, application_id: str, amount: int, method: str, paid_at: Optional[str] = None) -> dict:
        """Record a tuition payment and re-derive the application finances.

        Args:
            application_id: Application id.
            amount: Positive payment amount in USD.
            method: card, check, cash, or scholarship.
            paid_at: Optional payment timestamp; defaults to now.

        Returns:
            Dictionary with the payment and updated application finances.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "not_found", "message": "Application not found."}
        if amount <= 0:
            return {"error": "INVALID_AMOUNT", "message": "Payment amount must be greater than zero."}
        if method not in ("card", "check", "cash", "scholarship"):
            return {"error": "INVALID_METHOD", "message": "method must be one of card, check, cash, or scholarship."}
        if paid_at is None:
            paid_at = self.config.current_time
        try:
            self._parse_dt(paid_at)
        except ValueError:
            return {"error": "INVALID_DATETIME", "message": "paid_at must be a valid America/New_York ISO-8601 timestamp."}

        payment_seq = self.config.counters.payment_seq + 1
        self.config.counters.payment_seq = payment_seq
        payment = Payment(
            id=f"PAY-{payment_seq}",
            application_id=app.id,
            amount=amount,
            paid_at=paid_at,
            method=method,
            kind="tuition",
            receipt_id=f"RCPT-{8820 + payment_seq}",
        )
        self.config.payments[payment.id] = payment
        self._recompute_finances(app)

        return {
            "payment": payment.model_dump(),
            "application": {
                "id": app.id,
                "early_registration_qualified": app.early_registration_qualified,
                "discount_applied": app.discount_applied,
                "total_due": app.total_due,
                "total_paid": app.total_paid,
                "payment_status": app.payment_status,
            },
        }

    @tool
    def get_application(self, application_id: str) -> dict:
        """Read the complete application state.

        Args:
            application_id: Application id.

        Returns:
            Dictionary with application, applicant, cohort, paperwork, and payments.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "not_found", "message": "Application not found."}
        applicant = self.config.applicants[app.applicant_id]
        cohort = self.config.cohort

        paperwork = []
        for item in self._paperwork_for(app.applicant_id):
            entry = {
                "paperwork_item_id": item.id,
                "requirement_id": item.requirement_id,
                "status": item.status,
                "submitted_at": item.submitted_at,
                "approved_at": item.approved_at,
            }
            if item.exam_date:
                entry["exam_date"] = item.exam_date
            if item.requirement_id == "req-tb":
                entry["tb_step1_at"] = item.tb_step1_at
                entry["tb_step1_result"] = item.tb_step1_result
                entry["tb_step2_at"] = item.tb_step2_at
                entry["tb_step2_result"] = item.tb_step2_result
                entry["chest_xray_required"] = item.chest_xray_required
            if item.flagged_reason:
                entry["flagged_reason"] = item.flagged_reason
            paperwork.append(entry)

        return {
            "application": {
                "id": app.id,
                "applicant_id": app.applicant_id,
                "cohort_id": app.cohort_id,
                "status": app.status,
                "submitted_at": app.submitted_at,
                "early_registration_qualified": app.early_registration_qualified,
                "discount_applied": app.discount_applied,
                "total_due": app.total_due,
                "total_paid": app.total_paid,
                "payment_status": app.payment_status,
                "decision_date": app.decision_date,
                "decision_notes": app.decision_notes,
                "notes": app.notes,
            },
            "applicant": {
                "id": applicant.id,
                "first_name": applicant.first_name,
                "last_name": applicant.last_name,
                "age": applicant.age,
                "ky_resident": applicant.ky_resident,
                "education_status": applicant.education_status,
            },
            "cohort": {
                "id": cohort.id,
                "application_deadline": cohort.application_deadline,
                "early_registration_deadline": cohort.early_registration_deadline,
                "paperwork_deadline": cohort.paperwork_deadline,
                "seats_remaining": cohort.seats_remaining,
                "status": self._cohort_status(),
                "tuition": cohort.tuition,
                "early_discount_amount": cohort.early_discount_amount,
            },
            "paperwork": paperwork,
            "payments": [p.model_dump() for p in self._payments_for(app.id)],
        }

    @tool
    def update_application_status(
        self,
        application_id: str,
        status: str,
        decision_date: Optional[str] = None,
        decision_notes: Optional[str] = None,
    ) -> dict:
        """Record a program-side admission decision on an application.

        Args:
            application_id: Application id.
            status: Target status (under_review, accepted, waitlisted, denied, withdrawn, enrolled).
            decision_date: Optional decision timestamp; defaults to now.
            decision_notes: Optional decision notes.

        Returns:
            Dictionary with the updated application, or a refusal.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "not_found", "message": "Application not found."}
        if decision_date is None:
            decision_date = self.config.current_time
        try:
            self._parse_dt(decision_date)
        except ValueError:
            return {"error": "INVALID_DATETIME", "message": "decision_date must be a valid America/New_York ISO-8601 timestamp."}

        current = app.status
        allowed = {
            "submitted": {"under_review", "waitlisted", "denied", "withdrawn"},
            "under_review": {"accepted", "waitlisted", "denied", "withdrawn"},
            "accepted": {"enrolled"},
        }
        if status not in allowed.get(current, set()):
            return {"error": "invalid_transition", "message": f"Cannot transition application from {current} to {status}."}

        if status == "accepted":
            if not self._all_paperwork_approved(app.applicant_id):
                return {"error": "PAPERWORK_INCOMPLETE", "message": "All three paperwork items must be approved before acceptance."}
        if status == "enrolled":
            if self._now_dt() < self._parse_dt(CLASS_START):
                return {"error": "invalid_transition", "message": "Enrollment is only available on or after the class start date (2027-04-27)."}

        app.status = status
        if status in ("accepted", "denied", "waitlisted"):
            app.decision_date = decision_date
            app.decision_notes = decision_notes

        return {
            "application": {
                "id": app.id,
                "status": app.status,
                "decision_date": app.decision_date,
                "decision_notes": app.decision_notes,
            }
        }

    @tool
    def withdraw_application(self, application_id: str) -> dict:
        """Withdraw a draft/in-review application and restore a consumed seat.

        Args:
            application_id: Application id.

        Returns:
            Dictionary with the withdrawn application and cohort_after.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "not_found", "message": "Application not found."}
        if app.status not in ("draft", "submitted", "under_review"):
            return {"error": "NOT_WITHDRAWABLE", "message": "This application cannot be withdrawn from its current status."}
        consumed_seat = app.status in ("submitted", "under_review")
        app.status = "withdrawn"
        app.decision_date = self.config.current_time
        if consumed_seat:
            cohort = self.config.cohort
            cohort.seats_remaining = min(cohort.seats_capacity, cohort.seats_remaining + 1)
            cohort.status = self._cohort_status()
        return {
            "application": {"id": app.id, "status": app.status, "decision_date": app.decision_date},
            "cohort_after": {
                "id": self.config.cohort.id,
                "seats_remaining": self.config.cohort.seats_remaining,
                "status": self.config.cohort.status,
            },
        }

    # ------------------------------------------------------------------
    # Paperwork tracking tools
    # ------------------------------------------------------------------
    @tool
    def list_paperwork(self, application_id: str) -> dict:
        """List every tracked paperwork item for an application with deadline posture.

        Args:
            application_id: Application id.

        Returns:
            Dictionary with the paperwork list (empty for an unknown application).
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"application_id": application_id, "paperwork": []}
        paperwork = []
        for item in self._paperwork_for(app.applicant_id):
            entry = {
                "paperwork_item_id": item.id,
                "requirement_id": item.requirement_id,
                "status": item.status,
                "submitted_at": item.submitted_at,
                "approved_at": item.approved_at,
                "deadline_posture": self._posture(item),
            }
            if item.flagged_reason:
                entry["flagged_reason"] = item.flagged_reason
            paperwork.append(entry)
        return {"application_id": application_id, "paperwork": paperwork}

    @tool
    def get_paperwork(self, paperwork_item_id: str) -> dict:
        """Return one tracked paperwork item with all type-specific fields.

        Args:
            paperwork_item_id: Paperwork item id.

        Returns:
            Dictionary with the paperwork item, or a not_found refusal.
        """
        item = self.config.paperwork_items.get(paperwork_item_id)
        if item is None:
            return {"error": "not_found", "message": "Paperwork item not found."}
        return {
            "paperwork_item": {
                "paperwork_item_id": item.id,
                "requirement_id": item.requirement_id,
                "applicant_id": item.applicant_id,
                "status": item.status,
                "submitted_at": item.submitted_at,
                "approved_at": item.approved_at,
                "flagged_reason": item.flagged_reason,
                "exam_date": item.exam_date,
                "tb_step1_at": item.tb_step1_at,
                "tb_step1_result": item.tb_step1_result,
                "tb_step2_at": item.tb_step2_at,
                "tb_step2_result": item.tb_step2_result,
                "chest_xray_required": item.chest_xray_required,
                "chest_xray_result": item.chest_xray_result,
                "notes": item.notes,
                "updated_at": item.updated_at,
            }
        }

    @tool
    def schedule_appointment(self, paperwork_item_id: str, type: str, provider_id: str, scheduled_at: str) -> dict:
        """Book an appointment for a paperwork item and advance it to in_progress.

        Args:
            paperwork_item_id: Paperwork item id.
            type: physical_exam, tb_test_step1, tb_test_step2, or chest_xray.
            provider_id: Provider id from list_appointment_providers.
            scheduled_at: Future appointment datetime (America/New_York).

        Returns:
            Dictionary with the booked appointment.
        """
        item = self.config.paperwork_items.get(paperwork_item_id)
        if item is None:
            return {"error": "not_found", "message": "Paperwork item not found."}
        valid_types = {
            "req-health-form": {"physical_exam"},
            "req-tb": {"tb_test_step1", "tb_test_step2", "chest_xray"},
            "req-bg": set(),
        }
        if type not in valid_types.get(item.requirement_id, set()):
            return {"error": "TYPE_MISMATCH", "message": "The appointment type does not match this paperwork item's requirement."}
        if provider_id not in self.config.providers:
            return {"error": "PROVIDER_NOT_FOUND", "message": "The appointment provider was not found."}
        try:
            scheduled_dt = self._parse_dt(scheduled_at)
        except ValueError:
            return {"error": "INVALID_DATETIME", "message": "scheduled_at must be a valid America/New_York ISO-8601 timestamp."}
        if scheduled_dt <= self._now_dt():
            return {"error": "PAST_APPOINTMENT", "message": "Appointment must be scheduled in the future."}
        if item.status in ("submitted", "approved"):
            return {"error": "ITEM_NOT_SCHEDULABLE", "message": "This paperwork item has already been submitted or approved."}
        if type == "tb_test_step2":
            if item.tb_step1_at is None:
                return {"error": "TB_STEP1_REQUIRED", "message": "TB test step 1 must be completed before scheduling step 2."}
            gap = (scheduled_dt.date() - self._parse_date(item.tb_step1_at)).days
            if gap < 7 or gap > 21:
                return {"error": "TB_WINDOW_VIOLATION", "message": "Step 2 of the 2-step TB test must be read 7–21 days after step 1."}
        if type == "chest_xray":
            if not item.chest_xray_required:
                return {"error": "CHEST_XRAY_NOT_REQUIRED", "message": "A chest x-ray is only required after a positive TB skin test."}
            if item.chest_xray_result == "active_tb":
                return {"error": "ACTIVE_TB_TERMINAL", "message": "Active TB on chest x-ray is terminal; the item cannot be cleared."}

        apt_seq = self.config.counters.appointment_seq + 1
        self.config.counters.appointment_seq = apt_seq
        appointment = Appointment(
            id=f"APT-{apt_seq}",
            applicant_id=item.applicant_id,
            paperwork_item_id=item.id,
            type=type,
            provider_id=provider_id,
            scheduled_at=scheduled_at,
            status="scheduled",
            result=None,
            notes=None,
        )
        self.config.appointments[appointment.id] = appointment
        if item.status == "not_started":
            item.status = "in_progress"
        item.updated_at = self.config.current_time
        return {"appointment": appointment.model_dump()}

    @tool
    def record_appointment_result(self, appointment_id: str, result: str, notes: Optional[str] = None) -> dict:
        """Apply a completed appointment result to the paperwork item.

        Args:
            appointment_id: Appointment id from schedule_appointment.
            result: Type-specific result (cleared, negative, positive, no_active_tb, active_tb, igra_negative).
            notes: Optional notes.

        Returns:
            Dictionary with the completed appointment and updated paperwork item.
        """
        apt = self.config.appointments.get(appointment_id)
        if apt is None:
            return {"error": "not_found", "message": "Appointment not found."}
        if apt.status == "completed":
            return {"error": "ALREADY_RECORDED", "message": "This appointment already has a recorded result."}
        if apt.status == "cancelled":
            return {"error": "APPOINTMENT_CANCELLED", "message": "This appointment was cancelled and cannot be recorded."}
        item = self.config.paperwork_items[apt.paperwork_item_id]
        apt_type = apt.type

        if apt_type == "physical_exam":
            if result != "cleared":
                return {"error": "INVALID_RESULT", "message": "Result is not valid for this appointment type."}
            item.exam_date = self._date_str(apt.scheduled_at)
        elif apt_type == "tb_test_step1":
            if result not in ("negative", "positive", "igra_negative"):
                return {"error": "INVALID_RESULT", "message": "Result is not valid for this appointment type."}
            item.tb_step1_at = self._date_str(apt.scheduled_at)
            if result == "igra_negative":
                item.tb_step1_result = "negative"
                item.tb_step2_at = self._date_str(apt.scheduled_at)
                item.tb_step2_result = "negative"
                item.chest_xray_required = False
                item.status = "in_progress"
                item.flagged_reason = None
            else:
                item.tb_step1_result = result
                if result == "positive":
                    item.chest_xray_required = True
                    item.status = "flagged"
                    item.flagged_reason = "Positive PPD; chest x-ray required."
                else:
                    item.status = "in_progress"
        elif apt_type == "tb_test_step2":
            if item.tb_step1_at is None:
                return {"error": "TB_STEP1_REQUIRED", "message": "TB test step 1 must be completed before recording step 2."}
            if result not in ("negative", "positive"):
                return {"error": "INVALID_RESULT", "message": "Result is not valid for this appointment type."}
            gap = (datetime.fromisoformat(apt.scheduled_at).date() - self._parse_date(item.tb_step1_at)).days
            if gap < 7 or gap > 21:
                return {"error": "TB_WINDOW_VIOLATION", "message": "Step 2 of the 2-step TB test must be read 7–21 days after step 1."}
            item.tb_step2_at = self._date_str(apt.scheduled_at)
            item.tb_step2_result = result
            if item.tb_step1_result == "positive" or result == "positive":
                item.chest_xray_required = True
                item.status = "flagged"
                item.flagged_reason = "Positive PPD; chest x-ray required."
            else:
                item.status = "in_progress"
        elif apt_type == "chest_xray":
            if result not in ("no_active_tb", "active_tb"):
                return {"error": "INVALID_RESULT", "message": "Result is not valid for this appointment type."}
            item.chest_xray_result = result
            if result == "no_active_tb":
                item.status = "in_progress"
                item.flagged_reason = None
            else:
                item.status = "flagged"
                item.flagged_reason = "Active TB on chest x-ray; cannot be approved."
        else:
            return {"error": "INVALID_RESULT", "message": "Result is not valid for this appointment type."}

        apt.status = "completed"
        apt.result = result
        if notes is not None:
            apt.notes = notes
        item.updated_at = self.config.current_time

        pi = {
            "paperwork_item_id": item.id,
            "requirement_id": item.requirement_id,
            "status": item.status,
        }
        if item.flagged_reason:
            pi["flagged_reason"] = item.flagged_reason
        if apt_type == "physical_exam":
            pi["exam_date"] = item.exam_date
        elif apt_type in ("tb_test_step1", "tb_test_step2"):
            pi["tb_step1_at"] = item.tb_step1_at
            pi["tb_step1_result"] = item.tb_step1_result
            pi["tb_step2_at"] = item.tb_step2_at
            pi["tb_step2_result"] = item.tb_step2_result
            pi["chest_xray_required"] = item.chest_xray_required
            if apt_type == "tb_test_step1" and item.tb_step2_at is None and item.tb_step1_result == "negative":
                pi["next_step"] = self._tb_next_step(item)
        elif apt_type == "chest_xray":
            pi["chest_xray_required"] = item.chest_xray_required
            pi["chest_xray_result"] = item.chest_xray_result

        return {
            "appointment": {"id": apt.id, "status": apt.status, "result": apt.result},
            "paperwork_item": pi,
        }

    @tool
    def submit_paperwork(self, paperwork_item_id: str, notes: Optional[str] = None) -> dict:
        """Mark a paperwork item as submitted to SCC before the paperwork deadline.

        Args:
            paperwork_item_id: Paperwork item id.
            notes: Optional submission notes.

        Returns:
            Dictionary with the submitted item and deadline status.
        """
        item = self.config.paperwork_items.get(paperwork_item_id)
        if item is None:
            return {"error": "not_found", "message": "Paperwork item not found."}
        if item.status not in ("in_progress", "flagged"):
            return {"error": "NOT_SUBMITTABLE", "message": "This paperwork item is not ready to submit."}
        if item.requirement_id == "req-health-form":
            if not item.exam_date:
                return {"error": "NOT_SUBMITTABLE", "message": "The health form requires a cleared physical exam before submission."}
        elif item.requirement_id == "req-tb":
            both_negative = item.tb_step1_result == "negative" and item.tb_step2_result == "negative"
            xray_cleared = item.chest_xray_result == "no_active_tb"
            if not (both_negative or xray_cleared):
                return {"error": "NOT_SUBMITTABLE", "message": "The TB item requires two negative PPD steps or a cleared chest x-ray."}
        elif item.requirement_id == "req-bg":
            if not any(r.status == "clear" for r in self._bg_requests_for(item.id)):
                return {"error": "NOT_SUBMITTABLE", "message": "The background check must be cleared before submission."}
        if self._now_dt() > self._parse_dt(PAPERWORK_DEADLINE):
            return {
                "error": "PAPERWORK_DEADLINE_PASSED",
                "message": "All paperwork must be submitted by 2027-04-13T23:59:59-04:00; contact Christy Crabtree (606-451-6841) about late submission.",
            }

        item.status = "submitted"
        item.submitted_at = self.config.current_time
        item.flagged_reason = None
        if notes is not None:
            item.notes = notes
        item.updated_at = self.config.current_time

        return {
            "paperwork_item": {
                "paperwork_item_id": item.id,
                "requirement_id": item.requirement_id,
                "status": item.status,
                "exam_date": item.exam_date,
                "submitted_at": item.submitted_at,
                "notes": item.notes,
            },
            "deadline_status": {
                "paperwork_deadline": self.config.cohort.paperwork_deadline,
                "days_remaining": self._days_until(PAPERWORK_DEADLINE),
                "status": "on_track",
            },
        }

    @tool
    def approve_paperwork(self, paperwork_item_id: str) -> dict:
        """Program-side verification that a submitted paperwork item is cleared.

        Args:
            paperwork_item_id: Paperwork item id.

        Returns:
            Dictionary with the approved item, or a refusal.
        """
        item = self.config.paperwork_items.get(paperwork_item_id)
        if item is None:
            return {"error": "not_found", "message": "Paperwork item not found."}
        if item.status != "submitted":
            return {"error": "NOT_SUBMITTED", "message": "Only submitted paperwork can be approved."}
        if item.requirement_id == "req-health-form":
            if item.exam_date is None or self._parse_date(item.exam_date) < self._parse_date(HEALTH_EXAM_MIN_DATE):
                return {"error": "EXPIRED_EXAM", "message": "The physical exam must be within 12 months of the clinical start date (2027-06-01)."}
        item.status = "approved"
        item.approved_at = self.config.current_time
        item.updated_at = self.config.current_time
        return {
            "paperwork_item": {
                "paperwork_item_id": item.id,
                "requirement_id": item.requirement_id,
                "status": item.status,
                "exam_date": item.exam_date,
                "submitted_at": item.submitted_at,
                "approved_at": item.approved_at,
            }
        }

    @tool
    def flag_paperwork(self, paperwork_item_id: str, reason: str) -> dict:
        """Program-side flag on an in-progress or submitted paperwork item.

        Args:
            paperwork_item_id: Paperwork item id.
            reason: Free-text flag reason.

        Returns:
            Dictionary with the flagged item.
        """
        item = self.config.paperwork_items.get(paperwork_item_id)
        if item is None:
            return {"error": "not_found", "message": "Paperwork item not found."}
        if item.status not in ("in_progress", "submitted"):
            return {"error": "NOT_FLAGGABLE", "message": "Only in-progress or submitted paperwork can be flagged."}
        item.status = "flagged"
        item.flagged_reason = reason
        item.updated_at = self.config.current_time
        return {
            "paperwork_item": {
                "paperwork_item_id": item.id,
                "requirement_id": item.requirement_id,
                "status": item.status,
                "flagged_reason": item.flagged_reason,
            }
        }

    @tool
    def initiate_background_check(self, paperwork_item_id: str) -> dict:
        """Start a KY State Police + KBN registries background check on the req-bg item.

        Args:
            paperwork_item_id: The req-bg paperwork item id.

        Returns:
            Dictionary with the background check request and updated item.
        """
        item = self.config.paperwork_items.get(paperwork_item_id)
        if item is None:
            return {"error": "not_found", "message": "Paperwork item not found."}
        if item.requirement_id != "req-bg":
            return {"error": "NOT_INITIATABLE", "message": "The background check can only be initiated on the req-bg paperwork item."}
        if item.status not in ("not_started", "in_progress", "flagged"):
            return {"error": "NOT_INITIATABLE", "message": "The background check cannot be initiated from this item state."}

        req_seq = self.config.counters.background_request_seq + 1
        self.config.counters.background_request_seq = req_seq
        request = BackgroundCheckRequest(
            id=f"BCR-{req_seq}",
            applicant_id=item.applicant_id,
            paperwork_item_id=item.id,
            agency="KY State Police + KBN registries (KRS 216.789)",
            requested_at=self.config.current_time,
            status="requested",
            report_reference=None,
            fee=0,
        )
        self.config.background_requests[request.id] = request
        item.status = "in_progress"
        item.flagged_reason = None
        item.updated_at = self.config.current_time
        return {
            "background_check_request": request.model_dump(),
            "paperwork_item": {
                "paperwork_item_id": item.id,
                "requirement_id": item.requirement_id,
                "status": item.status,
            },
        }

    @tool
    def record_background_result(self, request_id: str, result: str) -> dict:
        """Record the outcome of a background check request.

        Args:
            request_id: Background check request id.
            result: clear or flagged.

        Returns:
            Dictionary with the request and updated paperwork item.
        """
        req = self.config.background_requests.get(request_id)
        if req is None:
            return {"error": "not_found", "message": "Background check request not found."}
        if req.status != "requested":
            return {"error": "ALREADY_RECORDED", "message": "This background check request already has a result."}
        if result not in ("clear", "flagged"):
            return {"error": "INVALID_RESULT", "message": "result must be clear or flagged."}
        item = self.config.paperwork_items[req.paperwork_item_id]
        if result == "clear":
            req.status = "clear"
            req.report_reference = f"KBN-2027-{8820 + self._num_suffix(req.id)}"
            item.status = "in_progress"
            item.flagged_reason = None
        else:
            req.status = "flagged"
            item.status = "flagged"
            item.flagged_reason = "Adult Caregiver Misconduct Registry discrepancy under review"
        item.updated_at = self.config.current_time
        return {
            "background_check_request": {
                "id": req.id,
                "status": req.status,
                "report_reference": req.report_reference,
            },
            "paperwork_item": {
                "paperwork_item_id": item.id,
                "requirement_id": item.requirement_id,
                "status": item.status,
                "flagged_reason": item.flagged_reason,
            },
        }

    # ------------------------------------------------------------------
    # Verification tools
    # ------------------------------------------------------------------
    @tool
    def check_readiness(self, application_id: str) -> dict:
        """Return overall pipeline readiness for an application.

        Args:
            application_id: Application id.

        Returns:
            Dictionary with readiness, per-requirement posture, and summary.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return {"error": "not_found", "message": "Application not found."}
        items = self._paperwork_for(app.applicant_id)
        all_approved = len(items) == 3 and all(i.status == "approved" for i in items)
        cleared = sum(1 for i in items if i.status not in ("flagged", "not_started"))

        paperwork = []
        for item in items:
            entry = {
                "requirement_id": item.requirement_id,
                "status": item.status,
                "deadline_posture": self._posture(item),
            }
            if item.requirement_id == "req-tb":
                entry["tb_steps_complete"] = self._tb_steps_complete(item)
                entry["next_action"] = self._tb_next_action(item)
            elif item.requirement_id == "req-health-form":
                entry["next_action"] = self._health_next_action(item)
            else:
                entry["next_action"] = self._bg_next_action(item)
            if item.flagged_reason:
                entry["flagged_reason"] = item.flagged_reason
            paperwork.append(entry)

        if all_approved:
            summary = "All 3 paperwork items cleared; ready for clinical rotation on 2027-06-01."
        else:
            flagged_item = next((i for i in items if i.status == "flagged"), None)
            if flagged_item is not None:
                if flagged_item.requirement_id == "req-bg":
                    summary = f"{cleared} of 3 paperwork items cleared; address the background check flag before 2027-04-13."
                elif flagged_item.requirement_id == "req-tb":
                    summary = f"{cleared} of 3 paperwork items cleared; address the TB test flag before 2027-04-13."
                else:
                    summary = f"{cleared} of 3 paperwork items cleared; address the health form flag before 2027-04-13."
            else:
                first = next((i for i in items if i.status != "approved"), None)
                if first is not None:
                    if first.requirement_id == "req-tb":
                        summary = f"{cleared} of 3 paperwork items cleared; finish the 2-step TB test before 2027-04-13."
                    elif first.requirement_id == "req-bg":
                        summary = f"{cleared} of 3 paperwork items cleared; initiate or complete the background check before 2027-04-13."
                    else:
                        summary = f"{cleared} of 3 paperwork items cleared; complete the health form before 2027-04-13."
                else:
                    summary = f"{cleared} of 3 paperwork items cleared."

        return {
            "application_id": app.id,
            "application_status": app.status,
            "early_registration_qualified": app.early_registration_qualified,
            "payment_status": app.payment_status,
            "paperwork": paperwork,
            "ready_for_clinicals": all_approved,
            "summary": summary,
        }

    @tool
    def get_deadline_status(self) -> dict:
        """Return the deadline calendar with days remaining and status for each milestone.

        Returns:
            Dictionary with now and the deadline list.
        """
        milestones = [
            ("early_registration", EARLY_DEADLINE),
            ("application", APPLICATION_DEADLINE),
            ("paperwork", PAPERWORK_DEADLINE),
            ("class_start", CLASS_START),
            ("clinical_start", CLINICAL_START),
            ("class_end", CLASS_END),
        ]
        now = self._now_dt()
        deadlines = []
        for name, cutoff in milestones:
            days = self._days_until(cutoff)
            if now > self._parse_dt(cutoff):
                status = "passed"
            elif days <= 3:
                status = "closing_soon"
            else:
                status = "open"
            deadlines.append({"milestone": name, "datetime": cutoff, "days_remaining": days, "status": status})
        return {"now": self.config.current_time, "deadlines": deadlines}

    @tool
    def set_current_time(self, current_time: str) -> dict:
        """Set the environment clock to a new America/New_York timestamp.

        The tracker uses a fixed clock so all deadline checks are deterministic;
        use this tool to simulate time passing (for example, to exercise a
        post-deadline refusal such as PAPERWORK_DEADLINE_PASSED).

        Args:
            current_time: New environment time as a full America/New_York ISO-8601
                timestamp with timezone offset (e.g. 2027-04-14T09:00:00-04:00).

        Returns:
            Dictionary with the new time and the derived deadline posture.
        """
        try:
            self._parse_dt(current_time)
        except ValueError:
            return {
                "error": "INVALID_DATETIME",
                "message": "current_time must be a valid America/New_York ISO-8601 timestamp with timezone offset.",
            }
        self.config.current_time = current_time
        self.config.cohort.status = self._cohort_status()
        return {
            "now": self.config.current_time,
            "cohort_status": self.config.cohort.status,
            "days_until_early_deadline": self._days_until(EARLY_DEADLINE),
            "days_until_application_deadline": self._days_until(APPLICATION_DEADLINE),
            "days_until_paperwork_deadline": self._days_until(PAPERWORK_DEADLINE),
        }


TOOL_CLASS = SCCNaa100Tracker
