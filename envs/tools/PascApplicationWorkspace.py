"""PASC Application Workspace environment.

A single-applicant workspace for assembling, tracking, and submitting a
Fall 2026 Preliminary Administrative Services Credential (PASC) application
to either the CSUN or Cal State LA program.  The workspace owns the
application record, official transcripts, recommendation letters, versioned
personal statement drafts, CalAPA exam registrations, experience
verification, and a deadline-driven task list, and exposes a readiness
dashboard that applies the same checks as submission.
"""

from datetime import date
from typing import Dict, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

PROGRAM_PROMPTS = {
    "letter_of_intent": (
        "CSUN Letter of Intent: Describe your professional background, leadership "
        "experiences, and goals for completing the Preliminary Administrative "
        "Services Credential program."
    ),
    "statement_of_purpose": (
        "Cal State LA Statement of Purpose: Describe your academic and professional "
        "background, reasons for pursuing the Preliminary Administrative Services "
        "Credential, and your career goals in educational administration."
    ),
}

STATEMENT_LABELS = {
    "letter_of_intent": "Letter of Intent",
    "statement_of_purpose": "Statement of Purpose",
}

CALAPA_CYCLES = {
    1: {
        "cycle_name": "Analyzing Data to Inform School Improvement and Promote Equity",
        "rubrics": 8,
        "cut_score": 15,
        "fee": 125.0,
    },
    2: {
        "cycle_name": "Facilitating Communities of Practice",
        "rubrics": 7,
        "cut_score": 14,
        "fee": 150.0,
    },
    3: {
        "cycle_name": "Supporting Teacher Growth",
        "rubrics": 7,
        "cut_score": 14,
        "fee": 150.0,
    },
}

EDITABLE_APPLICATION_FIELDS = (
    "gpa_last_60_units",
    "holds_clear_ca_credential",
    "has_english_learner_authorization",
    "writing_proficiency_met",
    "applicant_first_name",
    "applicant_last_name",
    "applicant_email",
)

EDITABLE_TRANSCRIPT_FIELDS = (
    "institution_name",
    "city",
    "state",
    "degree",
    "major",
    "degree_conferred",
    "gpa",
    "is_foreign",
    "evaluation_agency",
    "evaluation_status",
    "notes",
)

FAMILY_RELATIONSHIP_KEYWORDS = (
    "family",
    "friend",
    "relative",
    "mother",
    "father",
    "parent",
    "sister",
    "brother",
    "sibling",
    "spouse",
    "wife",
    "husband",
    "son",
    "daughter",
    "cousin",
    "aunt",
    "uncle",
    "grandparent",
)


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Program(BaseModel):
    """Per-campus admission configuration used to validate deadlines and fees."""

    program_id: str = Field(..., description="Campus program key; csun_pasc or csula_pasc.")
    campus: str = Field(default="", description="Campus name.")
    program_name: str = Field(
        default="Preliminary Administrative Services Credential Program",
        description="Display name of the program.",
    )
    application_opens: str = Field(
        default="2025-10-01",
        description="Date (YYYY-MM-DD) the Cal State Apply filing window opens.",
    )
    application_deadline_fall_2026: str = Field(
        ...,
        description="Hard application deadline for Fall 2026 (YYYY-MM-DD).",
    )
    application_fee: float = Field(..., ge=0, description="Nonrefundable application fee in USD.")
    application_service_fee: float = Field(
        default=0.0,
        ge=0,
        description="Service fee charged in addition to the application fee, if any.",
    )
    recommendation_count: int = Field(
        default=3,
        ge=1,
        description="Number of recommendation slots seeded per application.",
    )
    min_gpa: float = Field(default=2.8, ge=0, le=4.0, description="Minimum GPA required for readiness.")
    min_experience_years: int = Field(
        default=4,
        ge=1,
        description="Minimum full-time K-12 teaching/service years required.",
    )
    statement_type: str = Field(
        default="letter_of_intent",
        description="Essay format the program requires: letter_of_intent or statement_of_purpose.",
    )


def _default_programs() -> Dict[str, Program]:
    """Return the built-in campus program reference data as Program models."""
    return {
        "csun_pasc": Program(
            program_id="csun_pasc",
            campus="California State University, Northridge",
            program_name="Preliminary Administrative Services Credential Program",
            application_opens="2025-10-01",
            application_deadline_fall_2026="2026-07-01",
            application_fee=50.0,
            application_service_fee=1.38,
            recommendation_count=2,
            min_gpa=2.8,
            min_experience_years=4,
            statement_type="letter_of_intent",
        ),
        "csula_pasc": Program(
            program_id="csula_pasc",
            campus="California State University, Los Angeles",
            program_name="Preliminary Administrative Services Credential Program",
            application_opens="2025-10-01",
            application_deadline_fall_2026="2026-04-15",
            application_fee=70.0,
            application_service_fee=0.0,
            recommendation_count=3,
            min_gpa=2.75,
            min_experience_years=4,
            statement_type="statement_of_purpose",
        ),
    }


class Application(BaseModel):
    """Aggregate root representing the applicant's Fall 2026 application."""

    application_id: str = Field(..., description="UUID primary key assigned at creation.")
    program_id: str = Field(..., description="Foreign key to Program; fixed after creation.")
    term: str = Field(default="Fall 2026", description="Admission term; always Fall 2026.")
    applicant_first_name: str = Field(default="", description="Applicant legal first name.")
    applicant_last_name: str = Field(default="", description="Applicant legal last name.")
    applicant_email: str = Field(default="", description="Email used for official communication.")
    status: str = Field(
        default="draft",
        description="Lifecycle status: draft, submitted, under_review, admitted, denied, or withdrawn.",
    )
    application_fee: float = Field(
        default=0.0,
        ge=0,
        description="USD amount copied from the program at creation.",
    )
    fee_paid: bool = Field(default=False, description="Whether the application fee is paid.")
    submitted_at: Optional[str] = Field(default=None, description="Timestamp when submit_application succeeded.")
    decision: Optional[str] = Field(default=None, description="Admission decision: admitted or denied.")
    decision_at: Optional[str] = Field(default=None, description="Timestamp of the admission decision.")
    holds_clear_ca_credential: bool = Field(
        default=False,
        description="Whether the applicant holds a valid clear California teaching or services credential.",
    )
    has_english_learner_authorization: bool = Field(
        default=False,
        description="Whether the applicant has an English Learner authorization.",
    )
    gpa_last_60_units: Optional[float] = Field(
        default=None,
        ge=0,
        le=4.0,
        description="Applicant GPA on the 0-4.0 scale; null until entered.",
    )
    writing_proficiency_met: bool = Field(
        default=False,
        description="Whether Cal State LA writing proficiency (WPE/UNIV 400 or equivalent) is met.",
    )
    created_at: str = Field(default="", description="Creation timestamp.")
    updated_at: str = Field(default="", description="Timestamp of the last update.")


class Transcript(BaseModel):
    """One official transcript record per institution attended."""

    transcript_id: str = Field(..., description="UUID primary key.")
    application_id: str = Field(..., description="Foreign key to the owning Application.")
    institution_name: str = Field(..., description="Name of the institution attended.")
    city: str = Field(default="", description="City of the institution.")
    state: str = Field(default="", description="State of the institution.")
    degree: str = Field(default="", description="Degree earned, e.g., Bachelor of Arts.")
    major: str = Field(default="", description="Field of study.")
    degree_conferred: Optional[str] = Field(
        default=None,
        description="Date the degree was conferred (YYYY-MM-DD); null until known.",
    )
    gpa: Optional[float] = Field(default=None, ge=0, le=4.0, description="Institutional GPA on the 0-4.0 scale.")
    is_foreign: bool = Field(
        default=False,
        description="True for foreign transcripts requiring a CTC-approved evaluation.",
    )
    status: str = Field(
        default="not_submitted",
        description="Submission status: not_submitted, requested, received, or verified.",
    )
    evaluation_agency: Optional[str] = Field(
        default=None,
        description="CTC-approved evaluation agency for foreign transcripts (e.g., WES, ECE).",
    )
    evaluation_status: str = Field(
        default="not_required",
        description="Evaluation status: not_required, pending, or received.",
    )
    official_received_at: Optional[str] = Field(
        default=None,
        description="Timestamp when the official transcript was received.",
    )
    verified_at: Optional[str] = Field(default=None, description="Timestamp when verification completed.")
    notes: str = Field(default="", description="Free-form notes.")


class RecommendationLetter(BaseModel):
    """Per-recommender request tracked from entry through letter completion."""

    recommendation_id: str = Field(..., description="UUID primary key.")
    application_id: str = Field(..., description="Foreign key to the owning Application.")
    recommender_name: str = Field(default="", description="Full name of the recommender.")
    recommender_email: str = Field(default="", description="Email that receives the secure request.")
    recommender_title: str = Field(default="", description="Job title of the recommender.")
    is_practicing_administrator: bool = Field(
        default=False,
        description="True when the recommender is a practicing school administrator.",
    )
    relationship: str = Field(
        default="",
        description="Relationship to the applicant; cannot be family or friend.",
    )
    status: str = Field(
        default="pending",
        description="Flow status: pending, requested, accepted, or completed.",
    )
    requested_at: Optional[str] = Field(default=None, description="Timestamp when the request was sent.")
    accepted_at: Optional[str] = Field(default=None, description="Timestamp when the recommender accepted.")
    completed_at: Optional[str] = Field(default=None, description="Timestamp when the letter was completed.")
    recommendation_deadline: str = Field(
        default="",
        description="Date by which letters should be completed; defaults to the program deadline.",
    )
    letter_file_url: Optional[str] = Field(default=None, description="URL of the uploaded letter.")
    notes: str = Field(default="", description="Free-form notes.")


class PersonalStatement(BaseModel):
    """The essay requirement: CSUN's Letter of Intent or Cal State LA's Statement of Purpose."""

    personal_statement_id: str = Field(..., description="UUID primary key.")
    application_id: str = Field(..., description="Foreign key to the owning Application.")
    statement_type: str = Field(
        default="letter_of_intent",
        description="letter_of_intent or statement_of_purpose; copied from the program.",
    )
    prompt: str = Field(default="", description="Program-provided prompt text.")
    status: str = Field(
        default="drafting",
        description="drafting, in_review, or submitted; after submission the statement is locked.",
    )
    current_draft_id: Optional[str] = Field(
        default=None,
        description="Draft id of the current editable version; null until a draft exists.",
    )
    submitted_at: Optional[str] = Field(default=None, description="Timestamp when the statement was submitted.")
    formatting_notes: str = Field(
        default=(
            "1-2 pages, single-spaced, 12-point font; "
            ".doc/.docx/.pdf/.rtf/.txt/.jpg/.jpeg/.png; at most 15MB; no passcode."
        ),
        description="Upload constraints for the essay document.",
    )


class PersonalStatementDraft(BaseModel):
    """A versioned edit of the personal statement."""

    draft_id: str = Field(..., description="UUID primary key.")
    personal_statement_id: str = Field(..., description="Foreign key to the owning PersonalStatement.")
    version: int = Field(..., ge=1, description="Version number starting at 1, unique per statement.")
    content: str = Field(default="", description="Essay text; the only editable field on the current draft.")
    word_count: int = Field(default=0, ge=0, description="Computed word count of content.")
    is_current: bool = Field(
        default=True,
        description="True for exactly one draft per statement; only the current draft is editable.",
    )
    submitted: bool = Field(
        default=False,
        description="True if this draft was the one locked at statement submission.",
    )
    created_at: str = Field(default="", description="Creation timestamp.")
    updated_at: str = Field(default="", description="Timestamp of the last update.")


class CalAPARegistration(BaseModel):
    """One registration per CalAPA leadership cycle."""

    registration_id: str = Field(..., description="UUID primary key.")
    application_id: str = Field(..., description="Foreign key to the owning Application.")
    cycle: int = Field(..., ge=1, le=3, description="CalAPA leadership cycle: 1, 2, or 3.")
    cycle_name: str = Field(default="", description="Derived cycle title.")
    status: str = Field(
        default="not_registered",
        description="Cycle state: not_registered, registered, submitted, passed, not_passed, or condition_codes.",
    )
    registration_date: Optional[str] = Field(default=None, description="Timestamp when the registration was created.")
    confirmation_code: Optional[str] = Field(default=None, description="Generated confirmation code.")
    fee: float = Field(default=0.0, ge=0, description="Registration fee in USD by cycle.")
    fee_paid: bool = Field(default=False, description="Whether the registration fee is paid.")
    materials_version: str = Field(
        default="V09",
        description="Version of CalAPA materials used; V09 for the 2026-27 program year.",
    )
    submission_deadline: str = Field(
        default="",
        description="Date by which the cycle must be submitted (YYYY-MM-DD).",
    )
    reporting_date: str = Field(
        default="",
        description="Date scores publish at 10 p.m. Pacific time (YYYY-MM-DD).",
    )
    rubrics: int = Field(default=7, ge=0, description="Number of rubrics for the cycle.")
    passing_cut_score: int = Field(default=14, ge=0, description="Passing cut score for the cycle.")
    score: Optional[int] = Field(default=None, ge=0, le=28, description="Cycle score on the 0-28 scale.")
    score_received_at: Optional[str] = Field(default=None, description="Timestamp when the score was recorded.")
    retake_of: Optional[str] = Field(
        default=None,
        description="Registration id of the original registration when this is a retake.",
    )
    submitted_at: Optional[str] = Field(default=None, description="Timestamp when the cycle was marked submitted.")


class ExperienceVerification(BaseModel):
    """Evidence of the minimum full-time teaching/service requirement signed by district HR."""

    verification_id: str = Field(..., description="UUID primary key.")
    application_id: str = Field(..., description="Foreign key to the owning Application.")
    employer_name: str = Field(..., description="School district or employing agency.")
    employer_contact: str = Field(default="", description="Contact at the employer.")
    years_full_time: float = Field(..., gt=0, description="Full-time K-12 teaching/service years.")
    form_type: str = Field(
        default="ctc_verification_form",
        description="ctc_verification_form or district_letterhead_form.",
    )
    status: str = Field(default="pending", description="pending, submitted, or verified.")
    signed_by: str = Field(default="", description="District HR signer.")
    submitted_at: Optional[str] = Field(default=None, description="Timestamp when the form was submitted.")
    verified_at: Optional[str] = Field(default=None, description="Timestamp when verification completed.")


class Task(BaseModel):
    """A deadline reminder driving the workspace."""

    task_id: str = Field(..., description="UUID primary key.")
    application_id: str = Field(..., description="Foreign key to the owning Application.")
    title: str = Field(..., description="Short deadline reminder.")
    description: str = Field(default="", description="Optional detail for the task.")
    category: str = Field(
        default="application",
        description="One of application, transcripts, recommendations, statement, calapa, or experience.",
    )
    due_date: str = Field(default="", description="Date the task is due (YYYY-MM-DD).")
    status: str = Field(default="open", description="open, in_progress, or completed.")
    completed_at: Optional[str] = Field(default=None, description="Timestamp when the task was completed.")


class PascApplicationWorkspaceState(BaseModel):
    """Top-level state model holding the complete PASC application workspace."""

    current_time: str = Field(
        default="2026-01-15T18:30:00Z",
        description="Current workspace clock as an ISO-8601 string; advanced only by tools.",
    )
    programs: Dict[str, Program] = Field(
        default_factory=_default_programs,
        description="Reference data for campus programs, keyed by program_id.",
    )
    applications: Dict[str, Application] = Field(
        default={},
        description="Applications keyed by application_id.",
    )
    transcripts: Dict[str, Transcript] = Field(
        default={},
        description="Transcripts keyed by transcript_id.",
    )
    recommendations: Dict[str, RecommendationLetter] = Field(
        default={},
        description="Recommendation letters keyed by recommendation_id.",
    )
    personal_statements: Dict[str, PersonalStatement] = Field(
        default={},
        description="Personal statements keyed by personal_statement_id.",
    )
    personal_statement_drafts: Dict[str, PersonalStatementDraft] = Field(
        default={},
        description="Personal statement drafts keyed by draft_id.",
    )
    calapa_registrations: Dict[str, CalAPARegistration] = Field(
        default={},
        description="CalAPA registrations keyed by registration_id.",
    )
    experience_verifications: Dict[str, ExperienceVerification] = Field(
        default={},
        description="Experience verifications keyed by verification_id.",
    )
    tasks: Dict[str, Task] = Field(default={}, description="Tasks keyed by task_id.")
    next_application_seq: int = Field(default=1, ge=1, description="Sequence counter for application ids.")
    next_transcript_seq: int = Field(default=1, ge=1, description="Sequence counter for transcript ids.")
    next_recommendation_seq: int = Field(default=1, ge=1, description="Sequence counter for recommendation ids.")
    next_personal_statement_seq: int = Field(
        default=1,
        ge=1,
        description="Sequence counter for personal statement ids.",
    )
    next_draft_seq: int = Field(default=1, ge=1, description="Sequence counter for draft ids.")
    next_registration_seq: int = Field(default=1, ge=1, description="Sequence counter for registration ids.")
    next_verification_seq: int = Field(default=1, ge=1, description="Sequence counter for verification ids.")
    next_task_seq: int = Field(default=1, ge=1, description="Sequence counter for task ids.")


DATABASE_SCHEMA = [
    Program,
    Application,
    Transcript,
    RecommendationLetter,
    PersonalStatement,
    PersonalStatementDraft,
    CalAPARegistration,
    ExperienceVerification,
    Task,
    PascApplicationWorkspaceState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class PascApplicationWorkspace:
    """A workspace for assembling, tracking, and submitting a Fall 2026 PASC application."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PascApplicationWorkspaceState(**config)

    # -- helpers ------------------------------------------------------------

    def _error(self, code: str, message: str) -> dict:
        return {"error": {"code": code, "message": message}}

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> date:
        return date.fromisoformat(self.config.current_time[:10])

    def _find_application(self, application_id: str):
        return self.config.applications.get(application_id)

    def _transcripts_for(self, application_id: str):
        return [t for t in self.config.transcripts.values() if t.application_id == application_id]

    def _recommendations_for(self, application_id: str):
        return [r for r in self.config.recommendations.values() if r.application_id == application_id]

    def _tasks_for(self, application_id: str):
        return [t for t in self.config.tasks.values() if t.application_id == application_id]

    def _statement_for(self, application_id: str):
        for s in self.config.personal_statements.values():
            if s.application_id == application_id:
                return s
        return None

    def _drafts_for(self, personal_statement_id: str):
        return [
            d
            for d in self.config.personal_statement_drafts.values()
            if d.personal_statement_id == personal_statement_id
        ]

    def _registrations_for(self, application_id: str):
        return [r for r in self.config.calapa_registrations.values() if r.application_id == application_id]

    def _verifications_for(self, application_id: str):
        return [
            v for v in self.config.experience_verifications.values() if v.application_id == application_id
        ]

    def _active_or_passed_registration(self, application_id: str, cycle: int):
        """Return an active (registered/submitted) or passed registration for a cycle, if any."""
        regs = [r for r in self._registrations_for(application_id) if r.cycle == cycle]
        for reg in sorted(regs, key=lambda x: x.registration_id):
            if reg.status in ("registered", "submitted", "passed"):
                return reg
        return None

    def _word_count(self, content: str) -> int:
        return len(content.split())

    def _add_task(
        self,
        application_id: str,
        title: str,
        description: str,
        category: str,
        due_date: str,
    ) -> Task:
        task_id = f"task-{self.config.next_task_seq}"
        self.config.next_task_seq += 1
        task = Task(
            task_id=task_id,
            application_id=application_id,
            title=title,
            description=description,
            category=category,
            due_date=due_date,
        )
        self.config.tasks[task_id] = task
        return task

    def _missing_submission_documents(self, app: Application, program: Program) -> list:
        missing = []
        transcripts = self._transcripts_for(app.application_id)
        if any(t.status != "verified" for t in transcripts):
            missing.append("transcripts")
        recommendations = self._recommendations_for(app.application_id)
        completed = sum(1 for r in recommendations if r.status == "completed")
        if completed < program.recommendation_count:
            missing.append("recommendations")
        statement = self._statement_for(app.application_id)
        if statement is None or statement.status != "submitted":
            missing.append("statement")
        return missing

    # -- application tools --------------------------------------------------

    @tool
    def create_application(
        self,
        program_id: str,
        applicant_first_name: str,
        applicant_last_name: str,
        applicant_email: str,
        term: str = "Fall 2026",
    ) -> dict:
        """Create a Fall 2026 application for a PASC program.

        Args:
            program_id: Campus program key (csun_pasc or csula_pasc).
            applicant_first_name: Applicant legal first name.
            applicant_last_name: Applicant legal last name.
            applicant_email: Email used for official communication.
            term: Admission term; defaults to Fall 2026.

        Returns:
            Dictionary describing the created application, its seeded
            recommendation slots, and its default tasks.
        """
        program = self.config.programs.get(program_id)
        if program is None:
            return self._error(
                "PROGRAM_NOT_FOUND",
                "Unknown program_id; valid values are csun_pasc and csula_pasc.",
            )
        now = self._now()
        app_id = f"app-{self.config.next_application_seq}"
        self.config.next_application_seq += 1

        application = Application(
            application_id=app_id,
            program_id=program_id,
            term=term,
            applicant_first_name=applicant_first_name,
            applicant_last_name=applicant_last_name,
            applicant_email=applicant_email,
            application_fee=program.application_fee,
            created_at=now,
            updated_at=now,
        )
        self.config.applications[app_id] = application

        # Seed recommendation slots.
        slots = []
        for _ in range(program.recommendation_count):
            rec_id = f"rec-{self.config.next_recommendation_seq}"
            self.config.next_recommendation_seq += 1
            rec = RecommendationLetter(
                recommendation_id=rec_id,
                application_id=app_id,
                recommendation_deadline=program.application_deadline_fall_2026,
            )
            self.config.recommendations[rec_id] = rec
            slots.append(
                {
                    "recommendation_id": rec_id,
                    "status": rec.status,
                    "is_practicing_administrator": rec.is_practicing_administrator,
                }
            )

        # Seed the personal statement.
        ps_id = f"ps-{self.config.next_personal_statement_seq}"
        self.config.next_personal_statement_seq += 1
        ps = PersonalStatement(
            personal_statement_id=ps_id,
            application_id=app_id,
            statement_type=program.statement_type,
            prompt=PROGRAM_PROMPTS.get(program.statement_type, ""),
        )
        self.config.personal_statements[ps_id] = ps

        # Seed default tasks.
        deadline = program.application_deadline_fall_2026
        label = STATEMENT_LABELS.get(program.statement_type, "Personal Statement")
        self._add_task(
            app_id,
            "Submit credential program application",
            "Submit the PASC application before the program deadline.",
            "application",
            deadline,
        )
        self._add_task(
            app_id,
            f"Submit {label}",
            f"Complete and submit the {label} before the program deadline.",
            "statement",
            deadline,
        )
        self._add_task(
            app_id,
            "Complete recommendation letters",
            f"Ensure {program.recommendation_count} recommendation letters are completed.",
            "recommendations",
            deadline,
        )

        tasks = [
            {"task_id": t.task_id, "title": t.title, "due_date": t.due_date, "status": t.status}
            for t in sorted(self._tasks_for(app_id), key=lambda x: x.task_id)
        ]

        return {
            "application_id": app_id,
            "program_id": program_id,
            "term": term,
            "status": "draft",
            "applicant_first_name": applicant_first_name,
            "applicant_last_name": applicant_last_name,
            "applicant_email": applicant_email,
            "application_fee": program.application_fee,
            "fee_paid": False,
            "application_deadline": deadline,
            "recommendation_slots": slots,
            "tasks": tasks,
            "created_at": now,
        }

    @tool
    def update_application(self, application_id: str, fields: dict) -> dict:
        """Update editable fields on an existing draft application.

        Args:
            application_id: UUID of the application to update.
            fields: Map of editable field names to new values.

        Returns:
            Dictionary with the updated application details.
        """
        app = self._find_application(application_id)
        if app is None:
            return self._error("NOT_FOUND", "Application not found.")
        if app.status != "draft":
            return self._error(
                "APPLICATION_ALREADY_SUBMITTED",
                "Your application cannot be changed after submission.",
            )
        new_data = app.model_dump()
        for key, value in fields.items():
            if key in EDITABLE_APPLICATION_FIELDS:
                new_data[key] = value
        try:
            updated = Application(**new_data)
        except ValidationError:
            return self._error("INVALID_FIELD_VALUE", "One or more field values are invalid.")
        updated.updated_at = self._now()
        self.config.applications[application_id] = updated
        program = self.config.programs[updated.program_id]
        return {
            "application_id": updated.application_id,
            "program_id": updated.program_id,
            "term": updated.term,
            "status": updated.status,
            "applicant_first_name": updated.applicant_first_name,
            "applicant_last_name": updated.applicant_last_name,
            "applicant_email": updated.applicant_email,
            "application_fee": updated.application_fee,
            "fee_paid": updated.fee_paid,
            "application_deadline": program.application_deadline_fall_2026,
            "gpa_last_60_units": updated.gpa_last_60_units,
            "holds_clear_ca_credential": updated.holds_clear_ca_credential,
            "has_english_learner_authorization": updated.has_english_learner_authorization,
            "writing_proficiency_met": updated.writing_proficiency_met,
            "created_at": updated.created_at,
            "updated_at": updated.updated_at,
        }

    @tool
    def submit_application(self, application_id: str) -> dict:
        """Submit the application.

        Args:
            application_id: UUID of the application to submit.

        Returns:
            Dictionary with the submitted application details.
        """
        app = self._find_application(application_id)
        if app is None:
            return self._error("NOT_FOUND", "Application not found.")
        if app.status != "draft":
            return self._error(
                "APPLICATION_ALREADY_SUBMITTED",
                "Your application cannot be changed after submission.",
            )
        if not app.fee_paid:
            return self._error(
                "APPLICATION_FEE_REQUIRED",
                "The application fee must be paid before submission.",
            )
        program = self.config.programs[app.program_id]
        if self._today() > date.fromisoformat(program.application_deadline_fall_2026):
            return self._error(
                "APPLICATION_DEADLINE_PASSED",
                f"The Fall 2026 application deadline for {program.program_id} was "
                f"{program.application_deadline_fall_2026} and has passed.",
            )
        if self._missing_submission_documents(app, program):
            return self._error(
                "REQUIRED_DOCUMENTS_MISSING",
                "All transcripts must be verified, the required recommendation letters must "
                "be completed, and the personal statement must be submitted.",
            )
        app.status = "submitted"
        app.submitted_at = self._now()
        app.updated_at = self._now()
        return {
            "application_id": app.application_id,
            "program_id": app.program_id,
            "term": app.term,
            "status": app.status,
            "application_fee": app.application_fee,
            "fee_paid": app.fee_paid,
            "application_deadline": program.application_deadline_fall_2026,
            "submitted_at": app.submitted_at,
        }

    @tool
    def pay_application_fee(self, application_id: str) -> dict:
        """Mark the application fee as paid.

        Args:
            application_id: UUID of the application whose fee is paid.

        Returns:
            Dictionary with the application's payment status.
        """
        app = self._find_application(application_id)
        if app is None:
            return self._error("NOT_FOUND", "Application not found.")
        if app.status != "draft":
            return self._error(
                "APPLICATION_ALREADY_SUBMITTED",
                "Your application cannot be changed after submission.",
            )
        app.fee_paid = True
        app.updated_at = self._now()
        program = self.config.programs[app.program_id]
        return {
            "application_id": app.application_id,
            "program_id": app.program_id,
            "status": app.status,
            "application_fee": app.application_fee,
            "fee_paid": app.fee_paid,
            "application_deadline": program.application_deadline_fall_2026,
        }

    @tool
    def get_application(self, application_id: str) -> dict:
        """Return the application with all child records.

        Args:
            application_id: UUID of the application to fetch.

        Returns:
            Dictionary with the application and its transcripts, recommendations,
            personal statement, CalAPA registrations, experience verifications, and tasks.
        """
        app = self._find_application(application_id)
        if app is None:
            return self._error("NOT_FOUND", "Application not found.")
        program = self.config.programs[app.program_id]
        transcripts = [
            t.model_dump() for t in sorted(self._transcripts_for(application_id), key=lambda x: x.transcript_id)
        ]
        recommendations = [
            r.model_dump()
            for r in sorted(self._recommendations_for(application_id), key=lambda x: x.recommendation_id)
        ]
        statement = self._statement_for(application_id)
        statement_payload = None
        if statement is not None:
            drafts = [
                d.model_dump()
                for d in sorted(
                    self._drafts_for(statement.personal_statement_id), key=lambda x: x.draft_id
                )
            ]
            statement_payload = {"status": statement.status, "drafts": drafts}
        registrations = [
            r.model_dump()
            for r in sorted(self._registrations_for(application_id), key=lambda x: x.registration_id)
        ]
        verifications = [
            v.model_dump()
            for v in sorted(self._verifications_for(application_id), key=lambda x: x.verification_id)
        ]
        tasks = [
            t.model_dump() for t in sorted(self._tasks_for(application_id), key=lambda x: x.task_id)
        ]
        return {
            "application_id": app.application_id,
            "program_id": app.program_id,
            "status": app.status,
            "application_deadline": program.application_deadline_fall_2026,
            "transcripts": transcripts,
            "recommendations": recommendations,
            "personal_statement": statement_payload,
            "calapa_registrations": registrations,
            "experience_verifications": verifications,
            "tasks": tasks,
        }

    # -- transcript tools ---------------------------------------------------

    @tool
    def add_transcript(
        self,
        application_id: str,
        institution_name: str,
        city: str = "",
        state: str = "",
        degree: str = "",
        major: str = "",
        degree_conferred: Optional[str] = None,
        gpa: Optional[float] = None,
        is_foreign: bool = False,
        evaluation_agency: Optional[str] = None,
    ) -> dict:
        """Add a transcript record for the application.

        Args:
            application_id: UUID of the owning application.
            institution_name: Name of the institution attended.
            city: City of the institution.
            state: State of the institution.
            degree: Degree earned, e.g., Bachelor of Arts.
            major: Field of study.
            degree_conferred: Date the degree was conferred (YYYY-MM-DD).
            gpa: Institutional GPA on the 0-4.0 scale.
            is_foreign: True for a foreign transcript requiring a CTC-approved evaluation.
            evaluation_agency: CTC-approved evaluation agency, e.g., WES or ECE.

        Returns:
            Dictionary with the created transcript.
        """
        app = self._find_application(application_id)
        if app is None:
            return self._error("NOT_FOUND", "Application not found.")
        transcript_id = f"tr-{self.config.next_transcript_seq}"
        self.config.next_transcript_seq += 1
        evaluation_status = "pending" if is_foreign else "not_required"
        transcript = Transcript(
            transcript_id=transcript_id,
            application_id=application_id,
            institution_name=institution_name,
            city=city,
            state=state,
            degree=degree,
            major=major,
            degree_conferred=degree_conferred,
            gpa=gpa,
            is_foreign=is_foreign,
            evaluation_status=evaluation_status,
            evaluation_agency=evaluation_agency,
        )
        self.config.transcripts[transcript_id] = transcript
        if is_foreign and not evaluation_agency:
            program = self.config.programs[app.program_id]
            self._add_task(
                application_id,
                "Obtain CTC-approved evaluation",
                "Foreign transcripts require a detailed evaluation from a CTC-approved agency (e.g., WES, ECE).",
                "transcripts",
                program.application_deadline_fall_2026,
            )
        return {
            "transcript_id": transcript.transcript_id,
            "application_id": transcript.application_id,
            "institution_name": transcript.institution_name,
            "status": transcript.status,
            "is_foreign": transcript.is_foreign,
            "evaluation_status": transcript.evaluation_status,
            "evaluation_agency": transcript.evaluation_agency,
        }

    @tool
    def update_transcript(self, transcript_id: str, fields: dict) -> dict:
        """Update editable fields of a transcript.

        Args:
            transcript_id: UUID of the transcript to update.
            fields: Map of editable field names to new values.

        Returns:
            Dictionary with the updated transcript.
        """
        transcript = self.config.transcripts.get(transcript_id)
        if transcript is None:
            return self._error("NOT_FOUND", "Transcript not found.")
        if transcript.status == "verified":
            return self._error(
                "TRANSCRIPT_ALREADY_VERIFIED",
                "Verified transcripts can no longer be edited.",
            )
        new_data = transcript.model_dump()
        for key, value in fields.items():
            if key in EDITABLE_TRANSCRIPT_FIELDS:
                new_data[key] = value
        if new_data.get("is_foreign"):
            if new_data.get("evaluation_status") == "not_required":
                new_data["evaluation_status"] = "pending"
        else:
            new_data["evaluation_status"] = "not_required"
        try:
            updated = Transcript(**new_data)
        except ValidationError:
            return self._error("INVALID_FIELD_VALUE", "One or more field values are invalid.")
        self.config.transcripts[transcript_id] = updated
        return {
            "transcript_id": updated.transcript_id,
            "institution_name": updated.institution_name,
            "gpa": updated.gpa,
            "status": updated.status,
            "is_foreign": updated.is_foreign,
            "evaluation_status": updated.evaluation_status,
        }

    @tool
    def mark_transcript_received(self, transcript_id: str, official_received_at: str) -> dict:
        """Mark an official transcript as received.

        Args:
            transcript_id: UUID of the transcript.
            official_received_at: Timestamp the official transcript arrived.

        Returns:
            Dictionary with the transcript's received status.
        """
        transcript = self.config.transcripts.get(transcript_id)
        if transcript is None:
            return self._error("NOT_FOUND", "Transcript not found.")
        if transcript.status in ("received", "verified"):
            return self._error(
                "TRANSCRIPT_ALREADY_RECEIVED",
                "This transcript is already marked received.",
            )
        transcript.status = "received"
        transcript.official_received_at = official_received_at
        return {
            "transcript_id": transcript.transcript_id,
            "status": transcript.status,
            "official_received_at": transcript.official_received_at,
            "is_foreign": transcript.is_foreign,
            "evaluation_status": transcript.evaluation_status,
        }

    @tool
    def mark_transcript_verified(self, transcript_id: str) -> dict:
        """Verify a received transcript.

        Args:
            transcript_id: UUID of the transcript.

        Returns:
            Dictionary with the transcript's verified status.
        """
        transcript = self.config.transcripts.get(transcript_id)
        if transcript is None:
            return self._error("NOT_FOUND", "Transcript not found.")
        if transcript.status != "received":
            return self._error(
                "TRANSCRIPT_NOT_RECEIVED",
                "The official transcript must be marked received before it can be verified.",
            )
        if transcript.is_foreign and transcript.evaluation_status != "received":
            return self._error(
                "FOREIGN_TRANSCRIPT_EVALUATION_REQUIRED",
                "Foreign transcripts must have a detailed evaluation from a CTC-approved agency "
                "(e.g., WES, ECE) before verification.",
            )
        transcript.status = "verified"
        transcript.verified_at = self._now()
        return {
            "transcript_id": transcript.transcript_id,
            "status": transcript.status,
            "verified_at": transcript.verified_at,
            "is_foreign": transcript.is_foreign,
            "evaluation_status": transcript.evaluation_status,
        }

    # -- recommendation tools -----------------------------------------------

    @tool
    def update_recommender(
        self,
        recommendation_id: str,
        recommender_name: Optional[str] = None,
        recommender_email: Optional[str] = None,
        recommender_title: Optional[str] = None,
        is_practicing_administrator: Optional[bool] = None,
        relationship: Optional[str] = None,
    ) -> dict:
        """Update recommender details on an existing recommendation.

        Args:
            recommendation_id: UUID of the recommendation.
            recommender_name: Full name of the recommender.
            recommender_email: Email receiving the secure request.
            recommender_title: Job title, e.g., Principal.
            is_practicing_administrator: True when the recommender is a practicing administrator.
            relationship: Relationship to the applicant; cannot be family or friend.

        Returns:
            Dictionary with the updated recommendation details.
        """
        rec = self.config.recommendations.get(recommendation_id)
        if rec is None:
            return self._error("NOT_FOUND", "Recommendation not found.")
        if rec.status == "completed":
            return self._error(
                "RECOMMENDATION_ALREADY_COMPLETED",
                "Once completed, the recommendation can no longer be edited.",
            )
        if relationship is not None:
            lower = relationship.lower()
            if any(keyword in lower for keyword in FAMILY_RELATIONSHIP_KEYWORDS):
                return self._error(
                    "RECOMMENDER_IS_FAMILY",
                    "Recommendations from family members and friends are not acceptable.",
                )
        if recommender_name is not None:
            rec.recommender_name = recommender_name
        if recommender_email is not None:
            rec.recommender_email = recommender_email
        if recommender_title is not None:
            rec.recommender_title = recommender_title
        if is_practicing_administrator is not None:
            rec.is_practicing_administrator = is_practicing_administrator
        if relationship is not None:
            rec.relationship = relationship
        return {
            "recommendation_id": rec.recommendation_id,
            "recommender_name": rec.recommender_name,
            "recommender_email": rec.recommender_email,
            "recommender_title": rec.recommender_title,
            "is_practicing_administrator": rec.is_practicing_administrator,
            "relationship": rec.relationship,
            "status": rec.status,
        }

    @tool
    def send_recommendation_request(self, recommendation_id: str) -> dict:
        """Send the secure email request to the recommender.

        Args:
            recommendation_id: UUID of the recommendation.

        Returns:
            Dictionary with the recommendation's requested status.
        """
        rec = self.config.recommendations.get(recommendation_id)
        if rec is None:
            return self._error("NOT_FOUND", "Recommendation not found.")
        if rec.status != "pending":
            return self._error(
                "RECOMMENDATION_ALREADY_REQUESTED",
                "This recommendation request has already been sent.",
            )
        app = self._find_application(rec.application_id)
        program = self.config.programs[app.program_id]
        if program.program_id == "csun_pasc":
            if app.status != "submitted" or not app.fee_paid:
                return self._error(
                    "RECOMMENDATION_REQUEST_REQUIRES_SUBMISSION",
                    "Recommendation requests are sent only after the credential application is "
                    "submitted and the application fee is paid.",
                )
        rec.status = "requested"
        rec.requested_at = self._now()
        return {
            "recommendation_id": rec.recommendation_id,
            "status": rec.status,
            "requested_at": rec.requested_at,
            "is_practicing_administrator": rec.is_practicing_administrator,
        }

    @tool
    def update_recommendation_status(self, recommendation_id: str, status: str) -> dict:
        """Advance a recommendation letter status to accepted or completed.

        Args:
            recommendation_id: UUID of the recommendation.
            status: Target status: accepted or completed.

        Returns:
            Dictionary with the recommendation's updated status.
        """
        rec = self.config.recommendations.get(recommendation_id)
        if rec is None:
            return self._error("NOT_FOUND", "Recommendation not found.")
        now = self._now()
        if status == "accepted" and rec.status == "requested":
            rec.status = "accepted"
            rec.accepted_at = now
        elif status == "completed" and rec.status == "accepted":
            rec.status = "completed"
            rec.completed_at = now
        else:
            return self._error(
                "INVALID_STATUS_TRANSITION",
                "Recommendation status must advance pending -> requested -> accepted -> completed.",
            )
        return {
            "recommendation_id": rec.recommendation_id,
            "status": rec.status,
            "accepted_at": rec.accepted_at,
            "completed_at": rec.completed_at,
        }

    @tool
    def record_recommendation(self, recommendation_id: str, letter_file_url: str) -> dict:
        """Record the completed letter.

        Args:
            recommendation_id: UUID of the recommendation.
            letter_file_url: URL of the uploaded letter.

        Returns:
            Dictionary with the recommendation's completed status.
        """
        rec = self.config.recommendations.get(recommendation_id)
        if rec is None:
            return self._error("NOT_FOUND", "Recommendation not found.")
        if rec.status == "completed":
            return self._error(
                "RECOMMENDATION_ALREADY_COMPLETED",
                "Once completed, the recommendation can no longer be edited.",
            )
        rec.status = "completed"
        rec.completed_at = self._now()
        rec.letter_file_url = letter_file_url
        return {
            "recommendation_id": rec.recommendation_id,
            "status": rec.status,
            "completed_at": rec.completed_at,
            "letter_file_url": rec.letter_file_url,
        }

    # -- statement tools ----------------------------------------------------

    @tool
    def create_personal_statement_draft(self, personal_statement_id: str, content: str) -> dict:
        """Create the next version of a personal statement draft.

        Args:
            personal_statement_id: UUID of the personal statement.
            content: Full text of the new draft.

        Returns:
            Dictionary with the created draft.
        """
        statement = self.config.personal_statements.get(personal_statement_id)
        if statement is None:
            return self._error("NOT_FOUND", "Personal statement not found.")
        if statement.status == "submitted":
            return self._error(
                "PERSONAL_STATEMENT_ALREADY_SUBMITTED",
                "A submitted personal statement is locked and cannot create new drafts.",
            )
        now = self._now()
        drafts = self._drafts_for(personal_statement_id)
        next_version = max([d.version for d in drafts], default=0) + 1
        for draft in drafts:
            if draft.is_current:
                draft.is_current = False
        draft_id = f"draft-{self.config.next_draft_seq}"
        self.config.next_draft_seq += 1
        draft = PersonalStatementDraft(
            draft_id=draft_id,
            personal_statement_id=personal_statement_id,
            version=next_version,
            content=content,
            word_count=self._word_count(content),
            is_current=True,
            created_at=now,
            updated_at=now,
        )
        self.config.personal_statement_drafts[draft_id] = draft
        statement.current_draft_id = draft_id
        return {
            "draft_id": draft.draft_id,
            "personal_statement_id": draft.personal_statement_id,
            "version": draft.version,
            "content": draft.content,
            "word_count": draft.word_count,
            "is_current": draft.is_current,
            "submitted": draft.submitted,
        }

    @tool
    def update_personal_statement_draft(self, draft_id: str, content: str) -> dict:
        """Update the content of the current draft and recompute word count.

        Args:
            draft_id: UUID of the draft to edit.
            content: New full text of the draft.

        Returns:
            Dictionary with the updated draft.
        """
        draft = self.config.personal_statement_drafts.get(draft_id)
        if draft is None:
            return self._error("NOT_FOUND", "Draft not found.")
        statement = self.config.personal_statements.get(draft.personal_statement_id)
        if statement is not None and statement.status == "submitted":
            return self._error(
                "PERSONAL_STATEMENT_ALREADY_SUBMITTED",
                "A submitted personal statement is locked and cannot edit drafts.",
            )
        if not draft.is_current:
            return self._error("DRAFT_NOT_CURRENT", "Only the current draft is editable.")
        draft.content = content
        draft.word_count = self._word_count(content)
        draft.updated_at = self._now()
        return {
            "draft_id": draft.draft_id,
            "version": draft.version,
            "content": draft.content,
            "word_count": draft.word_count,
            "is_current": draft.is_current,
            "submitted": draft.submitted,
        }

    @tool
    def submit_personal_statement(self, personal_statement_id: str) -> dict:
        """Submit the personal statement.

        Args:
            personal_statement_id: UUID of the personal statement.

        Returns:
            Dictionary with the submitted statement details.
        """
        statement = self.config.personal_statements.get(personal_statement_id)
        if statement is None:
            return self._error("NOT_FOUND", "Personal statement not found.")
        if statement.status == "submitted":
            return self._error(
                "PERSONAL_STATEMENT_ALREADY_SUBMITTED",
                "A submitted personal statement is locked and cannot be submitted again.",
            )
        if statement.current_draft_id is None or statement.current_draft_id not in self.config.personal_statement_drafts:
            return self._error(
                "NO_DRAFT",
                "Create a current draft before submitting the personal statement.",
            )
        draft = self.config.personal_statement_drafts[statement.current_draft_id]
        if not draft.is_current:
            return self._error(
                "NO_DRAFT",
                "Create a current draft before submitting the personal statement.",
            )
        statement.status = "submitted"
        statement.submitted_at = self._now()
        draft.submitted = True
        return {
            "personal_statement_id": statement.personal_statement_id,
            "status": statement.status,
            "submitted_at": statement.submitted_at,
            "current_draft_id": statement.current_draft_id,
        }

    # -- CalAPA tools -------------------------------------------------------

    @tool
    def register_calapa_cycle(
        self,
        application_id: str,
        cycle: int,
        submission_deadline: str,
        reporting_date: str,
    ) -> dict:
        """Register one CalAPA leadership cycle for the application.

        Args:
            application_id: UUID of the owning application.
            cycle: CalAPA leadership cycle: 1, 2, or 3.
            submission_deadline: Date by which the cycle must be submitted (YYYY-MM-DD).
            reporting_date: Date scores publish (YYYY-MM-DD).

        Returns:
            Dictionary with the created registration.
        """
        app = self._find_application(application_id)
        if app is None:
            return self._error("NOT_FOUND", "Application not found.")
        if cycle not in CALAPA_CYCLES:
            return self._error("INVALID_CYCLE", "CalAPA cycle must be 1, 2, or 3.")
        if self._active_or_passed_registration(application_id, cycle) is not None:
            return self._error(
                "CYCLE_ALREADY_REGISTERED",
                "An active registration already exists for this CalAPA cycle.",
            )
        if date.fromisoformat(submission_deadline) < self._today():
            return self._error(
                "CYCLE_DEADLINE_PASSED",
                "The submission deadline for this CalAPA cycle has passed.",
            )
        data = CALAPA_CYCLES[cycle]
        reg_id = f"calapa-{self.config.next_registration_seq}"
        self.config.next_registration_seq += 1
        reg = CalAPARegistration(
            registration_id=reg_id,
            application_id=application_id,
            cycle=cycle,
            cycle_name=data["cycle_name"],
            status="registered",
            registration_date=self._now(),
            confirmation_code=f"CALAPA-{cycle}-{10000 + self.config.next_registration_seq - 1}",
            fee=data["fee"],
            materials_version="V09",
            rubrics=data["rubrics"],
            passing_cut_score=data["cut_score"],
            submission_deadline=submission_deadline,
            reporting_date=reporting_date,
        )
        self.config.calapa_registrations[reg_id] = reg
        return {
            "registration_id": reg.registration_id,
            "application_id": reg.application_id,
            "cycle": reg.cycle,
            "cycle_name": reg.cycle_name,
            "status": reg.status,
            "fee": reg.fee,
            "fee_paid": reg.fee_paid,
            "materials_version": reg.materials_version,
            "rubrics": reg.rubrics,
            "passing_cut_score": reg.passing_cut_score,
            "submission_deadline": reg.submission_deadline,
            "reporting_date": reg.reporting_date,
            "confirmation_code": reg.confirmation_code,
            "registration_date": reg.registration_date,
        }

    @tool
    def mark_calapa_submitted(self, registration_id: str) -> dict:
        """Mark a registered cycle submission complete.

        Args:
            registration_id: UUID of the registration.

        Returns:
            Dictionary with the registration's submitted status.
        """
        reg = self.config.calapa_registrations.get(registration_id)
        if reg is None:
            return self._error("NOT_FOUND", "Registration not found.")
        if reg.status != "registered":
            return self._error("NOT_REGISTERED", "This CalAPA cycle is not registered.")
        if self._today() > date.fromisoformat(reg.submission_deadline):
            return self._error(
                "CYCLE_DEADLINE_PASSED",
                "The submission deadline for this CalAPA cycle has passed.",
            )
        reg.status = "submitted"
        reg.submitted_at = self._now()
        return {
            "registration_id": reg.registration_id,
            "cycle": reg.cycle,
            "status": reg.status,
            "submitted_at": reg.submitted_at,
            "submission_deadline": reg.submission_deadline,
        }

    @tool
    def record_calapa_score(self, registration_id: str, score: int) -> dict:
        """Record the CalAPA score.

        Args:
            registration_id: UUID of the registration.
            score: Cycle score on the 0-28 scale; a negative value marks an
                unscorable submission that receives condition codes.

        Returns:
            Dictionary with the recorded score and resulting status.
        """
        reg = self.config.calapa_registrations.get(registration_id)
        if reg is None:
            return self._error("NOT_FOUND", "Registration not found.")
        if reg.status != "submitted":
            return self._error(
                "NOT_SUBMITTED",
                "A cycle must be submitted before a score can be recorded.",
            )
        if reg.score is not None:
            return self._error(
                "SCORE_ALREADY_RECORDED",
                "A score has already been recorded for this registration.",
            )
        now = self._now()
        if score < 0:
            reg.status = "condition_codes"
            reg.score_received_at = now
            return {
                "registration_id": reg.registration_id,
                "cycle": reg.cycle,
                "status": reg.status,
                "score": None,
                "passing_cut_score": reg.passing_cut_score,
                "rubrics": reg.rubrics,
                "score_received_at": now,
                "result_note": "The submission was unscorable and received condition codes.",
            }
        if score > 28:
            return self._error("INVALID_SCORE", "CalAPA scores range from 0 to 28.")
        reg.score = score
        reg.score_received_at = now
        reg.status = "passed" if score >= reg.passing_cut_score else "not_passed"
        return {
            "registration_id": reg.registration_id,
            "cycle": reg.cycle,
            "status": reg.status,
            "score": reg.score,
            "passing_cut_score": reg.passing_cut_score,
            "rubrics": reg.rubrics,
            "score_received_at": now,
            "result_note": "Scores are available at 10 p.m. Pacific time on the results reporting dates",
        }

    @tool
    def schedule_calapa_retake(
        self,
        registration_id: str,
        new_submission_deadline: str,
        new_reporting_date: str,
    ) -> dict:
        """Create a retake registration for a previously scored cycle.

        Args:
            registration_id: UUID of the original registration being retaken.
            new_submission_deadline: Submission deadline for the retake (YYYY-MM-DD).
            new_reporting_date: Reporting date for the retake (YYYY-MM-DD).

        Returns:
            Dictionary with the created retake registration.
        """
        original = self.config.calapa_registrations.get(registration_id)
        if original is None:
            return self._error("NOT_FOUND", "Registration not found.")
        if original.score is None:
            return self._error(
                "RETAKE_BEFORE_SCORE_RECEIVED",
                "Candidates must wait to receive scores from the earlier submission before "
                "registering to retake a cycle.",
            )
        if original.status == "passed":
            return self._error(
                "SCORE_ALREADY_PASSED",
                "A retake is not allowed for a cycle that has already been passed.",
            )
        data = CALAPA_CYCLES[original.cycle]
        reg_id = f"calapa-{self.config.next_registration_seq}"
        self.config.next_registration_seq += 1
        reg = CalAPARegistration(
            registration_id=reg_id,
            application_id=original.application_id,
            cycle=original.cycle,
            cycle_name=data["cycle_name"],
            status="registered",
            registration_date=self._now(),
            confirmation_code=f"CALAPA-{original.cycle}-{10000 + self.config.next_registration_seq - 1}",
            fee=data["fee"],
            materials_version="V09",
            rubrics=data["rubrics"],
            passing_cut_score=data["cut_score"],
            submission_deadline=new_submission_deadline,
            reporting_date=new_reporting_date,
            retake_of=original.registration_id,
        )
        self.config.calapa_registrations[reg_id] = reg
        return {
            "registration_id": reg.registration_id,
            "application_id": reg.application_id,
            "cycle": reg.cycle,
            "cycle_name": reg.cycle_name,
            "status": reg.status,
            "fee": reg.fee,
            "fee_paid": reg.fee_paid,
            "materials_version": reg.materials_version,
            "rubrics": reg.rubrics,
            "passing_cut_score": reg.passing_cut_score,
            "retake_of": reg.retake_of,
            "submission_deadline": reg.submission_deadline,
            "reporting_date": reg.reporting_date,
        }

    # -- experience tools ---------------------------------------------------

    @tool
    def add_experience_verification(
        self,
        application_id: str,
        employer_name: str,
        employer_contact: str = "",
        years_full_time: float = 4.0,
        form_type: str = "ctc_verification_form",
    ) -> dict:
        """Add an experience verification for the application.

        Args:
            application_id: UUID of the owning application.
            employer_name: School district or employing agency.
            employer_contact: Contact at the employer.
            years_full_time: Full-time K-12 teaching/service years, greater than 0.
            form_type: ctc_verification_form or district_letterhead_form.

        Returns:
            Dictionary with the created experience verification.
        """
        app = self._find_application(application_id)
        if app is None:
            return self._error("NOT_FOUND", "Application not found.")
        verification_id = f"exp-{self.config.next_verification_seq}"
        self.config.next_verification_seq += 1
        verification = ExperienceVerification(
            verification_id=verification_id,
            application_id=application_id,
            employer_name=employer_name,
            employer_contact=employer_contact,
            years_full_time=years_full_time,
            form_type=form_type,
        )
        self.config.experience_verifications[verification_id] = verification
        return {
            "verification_id": verification.verification_id,
            "application_id": verification.application_id,
            "employer_name": verification.employer_name,
            "years_full_time": verification.years_full_time,
            "form_type": verification.form_type,
            "status": verification.status,
        }

    @tool
    def verify_experience(self, verification_id: str, signed_by: str) -> dict:
        """Verify an experience verification.

        Args:
            verification_id: UUID of the experience verification.
            signed_by: District HR signer, e.g., Director of Human Resources.

        Returns:
            Dictionary with the verified experience record.
        """
        verification = self.config.experience_verifications.get(verification_id)
        if verification is None:
            return self._error("NOT_FOUND", "Experience verification not found.")
        if verification.status not in ("pending", "submitted"):
            return self._error(
                "EXPERIENCE_NOT_SUBMITTED",
                "The experience verification must be pending or submitted before it can be verified.",
            )
        app = self._find_application(verification.application_id)
        program = self.config.programs[app.program_id]
        if verification.years_full_time < program.min_experience_years:
            return self._error(
                "EXPERIENCE_YEARS_BELOW_MINIMUM",
                f"A minimum of {program.min_experience_years} years full-time K-12 teaching or "
                "service experience is required.",
            )
        verification.status = "verified"
        verification.signed_by = signed_by
        verification.verified_at = self._now()
        return {
            "verification_id": verification.verification_id,
            "employer_name": verification.employer_name,
            "years_full_time": verification.years_full_time,
            "status": verification.status,
            "signed_by": verification.signed_by,
            "verified_at": verification.verified_at,
        }

    # -- workspace tools ----------------------------------------------------

    @tool
    def add_task(
        self,
        application_id: str,
        title: str,
        description: str = "",
        category: str = "application",
        due_date: str = "",
    ) -> dict:
        """Add a custom task to the application.

        Args:
            application_id: UUID of the owning application.
            title: Short deadline reminder.
            description: Optional detail.
            category: One of application, transcripts, recommendations, statement, calapa, or experience.
            due_date: Date the task is due (YYYY-MM-DD).

        Returns:
            Dictionary with the created task.
        """
        app = self._find_application(application_id)
        if app is None:
            return self._error("NOT_FOUND", "Application not found.")
        task = self._add_task(application_id, title, description, category, due_date)
        return {
            "task_id": task.task_id,
            "application_id": task.application_id,
            "title": task.title,
            "description": task.description,
            "category": task.category,
            "due_date": task.due_date,
            "status": task.status,
        }

    @tool
    def complete_task(self, task_id: str) -> dict:
        """Mark a task completed.

        Args:
            task_id: UUID of the task.

        Returns:
            Dictionary with the completed task.
        """
        task = self.config.tasks.get(task_id)
        if task is None:
            return self._error("NOT_FOUND", "Task not found.")
        task.status = "completed"
        task.completed_at = self._now()
        return {
            "task_id": task.task_id,
            "title": task.title,
            "category": task.category,
            "due_date": task.due_date,
            "status": task.status,
            "completed_at": task.completed_at,
        }

    @tool
    def get_readiness_dashboard(self, application_id: str) -> dict:
        """Compute the readiness dashboard for the application.

        Args:
            application_id: UUID of the application.

        Returns:
            Dictionary with per-section completeness, days-to-deadline, warnings,
            and the ready_to_submit flag.
        """
        app = self._find_application(application_id)
        if app is None:
            return self._error("NOT_FOUND", "Application not found.")
        program = self.config.programs[app.program_id]
        deadline = program.application_deadline_fall_2026
        today = self._today()
        days_to_deadline = (date.fromisoformat(deadline) - today).days

        # Application section.
        fee_paid = app.fee_paid
        if fee_paid:
            app_detail = f"Application fee paid (${program.application_fee:.2f})"
        elif program.application_service_fee > 0:
            app_detail = (
                f"Application fee not paid (${program.application_fee:.2f} + "
                f"${program.application_service_fee:.2f} service fee)"
            )
        else:
            app_detail = f"Application fee not paid (${program.application_fee:.2f})"

        # Transcripts section.
        transcripts = sorted(self._transcripts_for(application_id), key=lambda x: x.transcript_id)
        total = len(transcripts)
        verified_count = sum(1 for t in transcripts if t.status == "verified")
        transcripts_complete = verified_count == total
        if not transcripts:
            transcripts_detail = "No transcripts added"
        else:
            parts = []
            for t in transcripts:
                if t.status == "verified":
                    parts.append(f"{t.institution_name} verified")
                elif t.status == "received":
                    if t.is_foreign and t.evaluation_status != "received":
                        parts.append(
                            f"foreign transcript ({t.institution_name}) awaiting CTC-approved evaluation"
                        )
                    else:
                        parts.append(f"{t.institution_name} received")
                elif t.status == "not_submitted":
                    parts.append(f"{t.institution_name} pending")
                else:
                    parts.append(f"{t.institution_name} {t.status}")
            transcripts_detail = "; ".join(parts)

        # Recommendations section.
        recommendations = sorted(
            self._recommendations_for(application_id), key=lambda x: x.recommendation_id
        )
        required = program.recommendation_count
        completed_count = sum(1 for r in recommendations if r.status == "completed")
        recommendations_complete = completed_count >= required
        rec_parts = []
        for r in recommendations:
            who = r.recommender_title if r.recommender_title else "Recommendation"
            if r.status == "completed":
                rec_parts.append(f"{who} letter completed")
            elif r.status == "requested":
                rec_parts.append(f"{who} request sent")
            elif r.status == "accepted":
                rec_parts.append(f"{who} accepted")
            elif program.program_id == "csun_pasc" and (app.status != "submitted" or not fee_paid):
                rec_parts.append(f"{who} request not yet sent (submit + pay fee first)")
            else:
                rec_parts.append(f"{who} request not yet sent")
        recommendations_detail = "; ".join(rec_parts) if rec_parts else "No recommendation slots"

        # Statement section.
        statement = self._statement_for(application_id)
        statement_complete = statement is not None and statement.status == "submitted"
        label = STATEMENT_LABELS.get(program.statement_type, "Personal Statement")
        drafts = self._drafts_for(statement.personal_statement_id) if statement is not None else []
        current_version = max([d.version for d in drafts], default=0)
        current_draft = next((d for d in drafts if d.is_current), None)
        word_count = current_draft.word_count if current_draft is not None else 0
        if statement_complete:
            statement_detail = f"{label} submitted on {statement.submitted_at}"
        else:
            statement_detail = f"{label} in draft; submit before {deadline}"

        # Experience section.
        verifications = sorted(
            self._verifications_for(application_id), key=lambda x: x.verification_id
        )
        verified_verification = next((v for v in verifications if v.status == "verified"), None)
        experience_complete = verified_verification is not None
        if verified_verification is not None:
            form_label = (
                "CTC Verification of Experience Form"
                if verified_verification.form_type == "ctc_verification_form"
                else "district letterhead form"
            )
            experience_detail = (
                f"{verified_verification.years_full_time:g} years verified by district HR on {form_label}"
            )
        elif verifications:
            experience_detail = "Experience verification pending"
        else:
            experience_detail = "No experience verification added"

        # CalAPA section.
        calapa_complete = all(
            self._active_or_passed_registration(application_id, c) is not None for c in (1, 2, 3)
        )
        cycle_parts = []
        for c in (1, 2, 3):
            reg = self._active_or_passed_registration(application_id, c)
            if reg is not None and reg.status == "passed":
                cycle_parts.append(f"Cycle {c} passed (score {reg.score})")
            elif reg is not None:
                cycle_parts.append(f"Cycle {c} registered (submission deadline {reg.submission_deadline})")
            else:
                cycle_parts.append(f"Cycle {c} not registered")
        calapa_detail = "; ".join(cycle_parts)

        sections = {
            "application": {"complete": fee_paid, "detail": app_detail},
            "transcripts": {
                "complete": transcripts_complete,
                "complete_count": verified_count,
                "total": total,
                "detail": transcripts_detail,
            },
            "recommendations": {
                "complete": recommendations_complete,
                "completed_count": completed_count,
                "required": required,
                "detail": recommendations_detail,
            },
            "statement": {
                "complete": statement_complete,
                "current_version": current_version,
                "word_count": word_count,
                "detail": statement_detail,
            },
            "experience": {"complete": experience_complete, "detail": experience_detail},
            "calapa": {"complete": calapa_complete, "detail": calapa_detail},
        }

        # ready_to_submit uses the same conditions as submit_application.
        ready = (
            fee_paid
            and today <= date.fromisoformat(deadline)
            and verified_count == total
            and recommendations_complete
            and statement_complete
        )

        warnings = []
        if app.gpa_last_60_units is not None and app.gpa_last_60_units < program.min_gpa:
            warnings.append(
                f"GPA {app.gpa_last_60_units} is below the {program.min_gpa} program minimum"
            )
        if not app.holds_clear_ca_credential or not app.has_english_learner_authorization:
            clear_cred = "yes" if app.holds_clear_ca_credential else "no"
            el_auth = "yes" if app.has_english_learner_authorization else "no"
            warnings.append(
                f"Hold valid clear credential: {clear_cred}; English Learner Authorization: {el_auth}"
            )

        return {
            "application_id": app.application_id,
            "program_id": app.program_id,
            "application_deadline": deadline,
            "days_to_deadline": days_to_deadline,
            "ready_to_submit": ready,
            "sections": sections,
            "warnings": warnings,
        }

    # -- clock utility ------------------------------------------------------

    @tool
    def set_current_time(self, current_time: str) -> dict:
        """Set the workspace clock to the given ISO-8601 timestamp.

        Args:
            current_time: New workspace clock value as an ISO-8601 string.

        Returns:
            Dictionary with the updated current_time.
        """
        try:
            date.fromisoformat(current_time[:10])
        except ValueError:
            return self._error("INVALID_TIMESTAMP", "current_time must be an ISO-8601 timestamp.")
        self.config.current_time = current_time
        return {"current_time": self.config.current_time}


TOOL_CLASS = PascApplicationWorkspace
