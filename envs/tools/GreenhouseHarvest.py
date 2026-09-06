"""Greenhouse Harvest API environment for Lighthouse Health's Regional Operations Director hiring process.

Reproduces the read/write surface of the Greenhouse Harvest REST API for a hiring team
reviewing the Regional Operations Director posting and prepping the VP interview round
with VP Marisol Rios. The environment exposes the live job post, the internal job
record, the interview process with drafted questions, candidate notes, and the
scheduling of VP interviews.
"""

from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# =====================================================================
# Database schema (Pydantic v2 models)
# =====================================================================

class UserRef(BaseModel):
    """Lightweight user object embedded across Harvest resources."""
    id: int = Field(..., ge=0, description="Unique user ID")
    first_name: str = Field(..., description="First name")
    last_name: str = Field(..., description="Last name")
    name: str = Field(..., description="Full display name")
    employee_id: Optional[str] = Field(default=None, description="Employee ID or null")


class HiringTeamMember(UserRef):
    """User embedded in a job's hiring team, with an optional responsible flag."""
    responsible: Optional[bool] = Field(default=None, description="Whether the member is the responsible recruiter/coordinator")


class Department(BaseModel):
    """A department record."""
    id: int = Field(..., ge=0, description="Unique department ID")
    name: str = Field(..., description="Department name")
    parent_id: Optional[int] = Field(default=None, description="Parent department ID or null")
    child_ids: List[int] = Field(default_factory=list, description="Child department IDs")
    external_id: Optional[str] = Field(default=None, description="External department ID or null")


class OfficeLocation(BaseModel):
    """Location display name for an office."""
    name: str = Field(..., description="Location display name")


class Office(BaseModel):
    """A clinic office in the Lighthouse Health footprint."""
    id: int = Field(..., ge=0, description="Unique office ID")
    name: str = Field(..., description="Office name")
    location: OfficeLocation = Field(..., description="Location object with name")
    primary_contact_user_id: Optional[int] = Field(default=None, description="Primary contact user ID or null")
    parent_id: Optional[int] = Field(default=None, description="Parent office ID or null")
    child_ids: List[int] = Field(default_factory=list, description="Child office IDs")
    parent_office_external_id: Optional[str] = Field(default=None, description="External ID of the parent office or null")
    child_office_external_ids: List[str] = Field(default_factory=list, description="External IDs of child offices")
    external_id: Optional[str] = Field(default=None, description="External office ID or null")


class SalaryRange(BaseModel):
    """A currency salary range."""
    min_value: int = Field(..., ge=0, description="Minimum value")
    max_value: int = Field(..., ge=0, description="Maximum value")
    unit: str = Field(..., description="Currency unit, e.g. USD")


class KeyedCustomField(BaseModel):
    """Custom-field metadata with name, type, and value."""
    name: str = Field(..., description="Display name of the custom field")
    type: str = Field(..., description="Custom-field type, e.g. short_text, number, currency_range")
    value: Union[str, int, SalaryRange] = Field(..., description="Custom-field value")


class HiringTeam(BaseModel):
    """Hiring team for a job."""
    hiring_managers: List[UserRef] = Field(default_factory=list, description="Hiring managers")
    recruiters: List[HiringTeamMember] = Field(default_factory=list, description="Recruiters with responsible flags")
    coordinators: List[HiringTeamMember] = Field(default_factory=list, description="Coordinators with responsible flags")
    sourcers: List[UserRef] = Field(default_factory=list, description="Sourcers")


class CloseReason(BaseModel):
    """Reason an opening was closed."""
    id: int = Field(..., ge=0, description="Close reason ID")
    name: str = Field(..., description="Close reason name")


class Opening(BaseModel):
    """An opening record on a job."""
    id: int = Field(..., ge=0, description="Opening ID")
    opening_id: Optional[str] = Field(default=None, description="External opening ID or null")
    status: str = Field(..., description="Opening status: open or closed")
    opened_at: Optional[str] = Field(default=None, description="ISO-8601 opened timestamp or null")
    closed_at: Optional[str] = Field(default=None, description="ISO-8601 closed timestamp or null")
    application_id: Optional[int] = Field(default=None, description="Linked application ID or null")
    close_reason: Optional[CloseReason] = Field(default=None, description="Close reason or null")


class Job(BaseModel):
    """Internal hiring-plan record."""
    id: int = Field(..., ge=0, description="Unique job ID")
    name: str = Field(..., description="Internal hiring-plan name")
    requisition_id: Optional[str] = Field(default=None, description="External requisition ID or null")
    notes: Optional[str] = Field(default=None, description="HTML notes on the hiring plan or null")
    confidential: bool = Field(default=False, description="Whether the job is confidential")
    status: str = Field(..., description="Job status: draft, open, or closed")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    opened_at: Optional[str] = Field(default=None, description="ISO-8601 opened timestamp or null")
    closed_at: Optional[str] = Field(default=None, description="ISO-8601 closed timestamp or null")
    updated_at: str = Field(..., description="ISO-8601 last update timestamp")
    departments: List[Department] = Field(default_factory=list, description="Department records")
    offices: List[Office] = Field(default_factory=list, description="Office records")
    custom_fields: Dict[str, Union[str, int, SalaryRange]] = Field(default_factory=dict, description="Requirement values keyed by field key")
    keyed_custom_fields: Dict[str, KeyedCustomField] = Field(default_factory=dict, description="Custom fields with name/type/value metadata")
    hiring_team: HiringTeam = Field(default_factory=HiringTeam, description="Hiring team")
    openings: List[Opening] = Field(default_factory=list, description="Openings on the job")


class JobPostLocationType(BaseModel):
    """Type of the job-post location."""
    id: int = Field(..., ge=0, description="Location type ID")
    name: str = Field(..., description="Location type name")


class JobPostLocation(BaseModel):
    """Location object on a job post."""
    id: int = Field(..., ge=0, description="Location ID")
    name: str = Field(..., description="Location display name")
    office_id: Optional[int] = Field(default=None, description="Linked office ID or null")
    job_post_custom_location_id: Optional[int] = Field(default=None, description="Custom location ID or null")
    job_post_location_type: Optional[JobPostLocationType] = Field(default=None, description="Location type or null")


class ApplicationQuestion(BaseModel):
    """An application question on a job post."""
    required: bool = Field(..., description="Whether the question is required")
    private: bool = Field(default=False, description="Whether the question is private")
    label: str = Field(..., description="Question label")
    name: str = Field(..., description="Question name")
    type: str = Field(..., description="Question type")
    values: List[str] = Field(default_factory=list, description="Allowed values")
    description: Optional[str] = Field(default=None, description="Question description or null")


class JobPost(BaseModel):
    """Public job-board posting."""
    id: int = Field(..., ge=0, description="Unique job post ID")
    title: str = Field(..., description="Title displayed on the job board")
    location: Optional[JobPostLocation] = Field(default=None, description="Location object")
    internal: bool = Field(default=False, description="Whether the post is on an internal board")
    external: bool = Field(default=False, description="Whether the post is on an external board")
    active: bool = Field(default=True, description="Whether the post is active (false means deleted)")
    live: bool = Field(default=False, description="Whether the post is live (published)")
    first_published_at: Optional[str] = Field(default=None, description="ISO-8601 first live timestamp or null")
    job_id: Optional[int] = Field(default=None, description="ID of the linked job or null")
    content: Optional[str] = Field(default=None, description="HTML external board body")
    internal_content: Optional[str] = Field(default=None, description="HTML internal board body or null")
    updated_at: str = Field(..., description="ISO-8601 last update timestamp")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    demographic_question_set_id: Optional[int] = Field(default=None, description="Demographic question set ID or null")
    questions: List[ApplicationQuestion] = Field(default_factory=list, description="Application questions")


class InterviewKitQuestion(BaseModel):
    """A drafted interview question in an interview kit."""
    id: int = Field(..., ge=0, description="Interview kit question ID")
    question: str = Field(..., description="Question text")


class InterviewKit(BaseModel):
    """Interview kit attached to an interview step."""
    id: int = Field(..., ge=0, description="Interview kit ID")
    content: Optional[str] = Field(default=None, description="HTML kit purpose/description")
    questions: List[InterviewKitQuestion] = Field(default_factory=list, description="Interview questions")


class InterviewStep(BaseModel):
    """An interview step inside a job stage."""
    id: int = Field(..., ge=0, description="Interview step ID")
    name: str = Field(..., description="Interview step name")
    schedulable: bool = Field(default=False, description="Whether the step can be scheduled")
    estimated_minutes: Optional[int] = Field(default=None, description="Estimated duration in minutes or null")
    default_interviewer_users: List[UserRef] = Field(default_factory=list, description="Default interviewers")
    interview_kit: Optional[InterviewKit] = Field(default=None, description="Interview kit or null")


class JobStage(BaseModel):
    """A stage in a job's interview process."""
    id: int = Field(..., ge=0, description="Stage ID")
    name: str = Field(..., description="Stage name")
    active: bool = Field(default=True, description="Whether the stage is active (false means deleted)")
    job_id: int = Field(..., ge=0, description="Owning job ID")
    priority: int = Field(..., ge=0, description="Stage ordering, lowest first")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    updated_at: str = Field(..., description="ISO-8601 last update timestamp")
    interviews: List[InterviewStep] = Field(default_factory=list, description="Interview steps")


class ContactValue(BaseModel):
    """A contact detail such as email, phone, or address."""
    value: str = Field(..., description="Contact value")
    type: str = Field(..., description="Contact type")


class Attachment(BaseModel):
    """A file attached to a candidate or application."""
    filename: str = Field(..., description="File name")
    url: str = Field(..., description="Signed URL")
    type: str = Field(..., description="Attachment type")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")


class EmbeddedApplication(BaseModel):
    """Minimal application object embedded in a candidate."""
    id: int = Field(..., ge=0, description="Application ID")
    job_id: Optional[int] = Field(default=None, description="Job ID or null")
    status: Optional[str] = Field(default=None, description="Application status or null")


class EducationEntry(BaseModel):
    """An education history entry."""
    id: Optional[int] = Field(default=None, description="Entry ID or null")
    school_name: Optional[str] = Field(default=None, description="School name or null")
    degree: Optional[str] = Field(default=None, description="Degree or null")
    discipline: Optional[str] = Field(default=None, description="Discipline or null")
    start_date: Optional[str] = Field(default=None, description="Start date or null")
    end_date: Optional[str] = Field(default=None, description="End date or null")


class EmploymentEntry(BaseModel):
    """An employment history entry."""
    id: Optional[int] = Field(default=None, description="Entry ID or null")
    company_name: Optional[str] = Field(default=None, description="Company name or null")
    title: Optional[str] = Field(default=None, description="Job title or null")
    start_date: Optional[str] = Field(default=None, description="Start date or null")
    end_date: Optional[str] = Field(default=None, description="End date or null")


class Candidate(BaseModel):
    """A person in the hiring pipeline."""
    id: int = Field(..., ge=0, description="Unique candidate ID")
    first_name: str = Field(..., description="First name")
    last_name: str = Field(..., description="Last name")
    company: Optional[str] = Field(default=None, description="Current company or null")
    title: Optional[str] = Field(default=None, description="Current title or null")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    updated_at: str = Field(..., description="ISO-8601 last update timestamp")
    last_activity: str = Field(..., description="ISO-8601 most recent activity timestamp")
    is_private: bool = Field(default=False, description="Whether the candidate profile is private")
    photo_url: Optional[str] = Field(default=None, description="Always null; kept for compatibility")
    attachments: List[Attachment] = Field(default_factory=list, description="Attachments")
    application_ids: List[int] = Field(default_factory=list, description="Application IDs for this candidate")
    email_addresses: List[ContactValue] = Field(default_factory=list, description="Email addresses")
    phone_numbers: List[ContactValue] = Field(default_factory=list, description="Phone numbers")
    addresses: List[ContactValue] = Field(default_factory=list, description="Addresses")
    website_addresses: List[ContactValue] = Field(default_factory=list, description="Website addresses")
    social_media_addresses: List[ContactValue] = Field(default_factory=list, description="Social media addresses")
    recruiter: Optional[UserRef] = Field(default=None, description="Assigned recruiter or null")
    coordinator: Optional[UserRef] = Field(default=None, description="Assigned coordinator or null")
    can_email: bool = Field(default=True, description="Whether the candidate can be emailed")
    tags: List[str] = Field(default_factory=list, description="Candidate tags")
    applications: List[EmbeddedApplication] = Field(default_factory=list, description="Embedded applications")
    educations: List[EducationEntry] = Field(default_factory=list, description="Education history")
    employments: List[EmploymentEntry] = Field(default_factory=list, description="Employment history")
    linked_user_ids: List[int] = Field(default_factory=list, description="Linked internal user IDs")
    custom_fields: Dict[str, Union[str, int, float, bool]] = Field(default_factory=dict, description="Custom fields keyed by field key")
    keyed_custom_fields: Dict[str, KeyedCustomField] = Field(default_factory=dict, description="Custom fields with metadata")


class Source(BaseModel):
    """Application source."""
    id: int = Field(..., ge=0, description="Source ID")
    public_name: str = Field(..., description="Public source name")


class LocationAnswer(BaseModel):
    """Answer to the job-post location question."""
    address: str = Field(..., description="Location address")


class JobRef(BaseModel):
    """Minimal job reference."""
    id: int = Field(..., ge=0, description="Job ID")
    name: str = Field(..., description="Job name")


class ApplicationAnswer(BaseModel):
    """An answer to a job-post application question."""
    question: str = Field(..., description="Question text")
    answer: str = Field(..., description="Answer text")


class RejectionReason(BaseModel):
    """Rejection reason reference."""
    id: int = Field(..., ge=0, description="Rejection reason ID")
    name: str = Field(..., description="Rejection reason name")


class RejectionDetails(BaseModel):
    """Rejection details reference."""
    id: Optional[int] = Field(default=None, description="Details ID or null")
    name: Optional[str] = Field(default=None, description="Details name or null")


class ProspectiveOffice(BaseModel):
    """Prospective office reference."""
    id: int = Field(..., ge=0, description="Office ID")
    name: str = Field(..., description="Office name")


class ProspectiveDepartment(BaseModel):
    """Prospective department reference."""
    id: int = Field(..., ge=0, description="Department ID")
    name: str = Field(..., description="Department name")


class StageRef(BaseModel):
    """Minimal job-stage reference."""
    id: int = Field(..., ge=0, description="Stage ID")
    name: str = Field(..., description="Stage name")


class Application(BaseModel):
    """Associates a candidate with a job and tracks pipeline state."""
    id: int = Field(..., ge=0, description="Unique application ID")
    candidate_id: int = Field(..., ge=0, description="Candidate who owns the application")
    prospect: bool = Field(default=False, description="Whether this is a prospect application")
    applied_at: Optional[str] = Field(default=None, description="ISO-8601 application timestamp or null")
    rejected_at: Optional[str] = Field(default=None, description="ISO-8601 rejection timestamp or null")
    last_activity_at: Optional[str] = Field(default=None, description="ISO-8601 last activity timestamp or null")
    location: Optional[LocationAnswer] = Field(default=None, description="Job-post location answer or null")
    source: Optional[Source] = Field(default=None, description="Source object or null")
    credited_to: Optional[UserRef] = Field(default=None, description="Credited user or null")
    recruiter: Optional[UserRef] = Field(default=None, description="Assigned recruiter or null")
    coordinator: Optional[UserRef] = Field(default=None, description="Assigned coordinator or null")
    rejection_reason: Optional[RejectionReason] = Field(default=None, description="Rejection reason or null")
    rejection_details: Optional[RejectionDetails] = Field(default=None, description="Rejection details or null")
    jobs: List[JobRef] = Field(default_factory=list, description="Jobs for this application (exactly one for candidate applications)")
    job_post_id: Optional[int] = Field(default=None, description="Job post through which the candidate applied or null")
    status: str = Field(..., description="Application status: active, rejected, hired, or converted")
    current_stage: Optional[StageRef] = Field(default=None, description="Current job stage or null when hired")
    answers: List[ApplicationAnswer] = Field(default_factory=list, description="Job-post application answers")
    prospective_office: Optional[ProspectiveOffice] = Field(default=None, description="Prospective office or null")
    prospective_department: Optional[ProspectiveDepartment] = Field(default=None, description="Prospective department or null")
    prospect_detail: Dict[str, Union[str, int, float, bool]] = Field(default_factory=dict, description="Prospect detail")
    custom_fields: Dict[str, Union[str, int, float, bool]] = Field(default_factory=dict, description="Custom fields keyed by field key")
    keyed_custom_fields: Dict[str, KeyedCustomField] = Field(default_factory=dict, description="Custom fields with metadata")
    attachments: List[Attachment] = Field(default_factory=list, description="Attachments")


class Note(BaseModel):
    """Activity-feed note on a candidate."""
    id: int = Field(..., ge=0, description="Unique note ID")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    body: str = Field(..., description="Note text")
    user: UserRef = Field(..., description="Author user object")
    private: bool = Field(default=False, description="Whether the note is private")
    visiblity: str = Field(..., description="Legacy typo alias for visibility")
    visibility: str = Field(..., description="One of admin_only, private, or public")


class User(BaseModel):
    """A Greenhouse user (interviewer, recruiter, coordinator, manager)."""
    id: int = Field(..., ge=0, description="Unique user ID")
    name: str = Field(..., description="Full display name")
    first_name: str = Field(..., description="First name")
    last_name: str = Field(..., description="Last name")
    primary_email_address: str = Field(..., description="Primary email address")
    updated_at: str = Field(..., description="ISO-8601 last update timestamp")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    disabled: bool = Field(default=False, description="Whether the user is disabled")
    site_admin: bool = Field(default=False, description="Whether the user is a site admin")
    emails: List[str] = Field(default_factory=list, description="All email addresses")
    employee_id: Optional[str] = Field(default=None, description="Employee ID or null")
    linked_candidate_ids: List[int] = Field(default_factory=list, description="Linked candidate IDs")
    offices: List[Office] = Field(default_factory=list, description="Assigned offices")
    departments: List[Department] = Field(default_factory=list, description="Assigned departments")
    custom_fields: Dict[str, Union[str, int, float, bool]] = Field(default_factory=dict, description="Custom fields keyed by field key")
    keyed_custom_fields: Dict[str, KeyedCustomField] = Field(default_factory=dict, description="Custom fields with metadata")


class DateTimeValue(BaseModel):
    """A datetime wrapped by the API as {date_time: ...}."""
    date_time: str = Field(..., description="ISO-8601 datetime")


class InterviewStepRef(BaseModel):
    """Minimal interview-step reference."""
    id: int = Field(..., ge=0, description="Interview step ID")
    name: str = Field(..., description="Interview step name")


class InterviewerEntry(BaseModel):
    """An interviewer on a scheduled interview."""
    id: int = Field(..., ge=0, description="User ID of the interviewer")
    employee_id: Optional[str] = Field(default=None, description="Employee ID or null")
    name: str = Field(..., description="Interviewer display name")
    email: str = Field(..., description="Interviewer email")
    response_status: str = Field(..., description="One of needs_action, declined, tentative, accepted")
    scorecard_id: Optional[int] = Field(default=None, description="Scorecard ID or null until submitted")


class ScheduledInterview(BaseModel):
    """An instantiated interview step for an application."""
    id: int = Field(..., ge=0, description="Unique scheduled interview ID")
    application_id: int = Field(..., ge=0, description="Application this interview is scheduled for")
    external_event_id: Optional[str] = Field(default=None, description="External calendar event ID or null")
    start: Optional[DateTimeValue] = Field(default=None, description="Start object")
    end: Optional[DateTimeValue] = Field(default=None, description="End object")
    location: Optional[str] = Field(default=None, description="Physical location or null")
    video_conferencing_url: Optional[str] = Field(default=None, description="Video conference URL or null")
    status: str = Field(..., description="One of scheduled, awaiting_feedback, complete")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    updated_at: str = Field(..., description="ISO-8601 last update timestamp")
    interview: InterviewStepRef = Field(..., description="Interview step from the job stage")
    organizer: UserRef = Field(..., description="Organizing user")
    interviewers: List[InterviewerEntry] = Field(default_factory=list, description="Interviewers")


class ScorecardAttribute(BaseModel):
    """An attribute rating on a scorecard."""
    name: str = Field(..., description="Attribute name")
    type: str = Field(..., description="Attribute type")
    note: Optional[str] = Field(default=None, description="Attribute note or null")
    rating: str = Field(..., description="Attribute rating")


class ScorecardRatings(BaseModel):
    """Attribute names grouped by rating."""
    definitely_not: List[str] = Field(default_factory=list, description="Attribute names rated definitely_not")
    no: List[str] = Field(default_factory=list, description="Attribute names rated no")
    mixed: List[str] = Field(default_factory=list, description="Attribute names rated mixed")
    yes: List[str] = Field(default_factory=list, description="Attribute names rated yes")
    strong_yes: List[str] = Field(default_factory=list, description="Attribute names rated strong_yes")


class ScorecardQuestion(BaseModel):
    """A question/answer pair on a scorecard."""
    id: Optional[int] = Field(default=None, description="Question ID or null for built-ins")
    question: str = Field(..., description="Question text")
    answer: str = Field(..., description="Answer text")


class Scorecard(BaseModel):
    """Completed interview feedback."""
    id: int = Field(..., ge=0, description="Unique scorecard ID")
    updated_at: str = Field(..., description="ISO-8601 last update timestamp")
    created_at: str = Field(..., description="ISO-8601 creation timestamp")
    interview: str = Field(..., description="Legacy name of the interview step")
    interview_step: StageRef = Field(..., description="Interview step object")
    candidate_id: int = Field(..., ge=0, description="Candidate the scorecard belongs to")
    application_id: int = Field(..., ge=0, description="Application the scorecard belongs to")
    interviewed_at: Optional[str] = Field(default=None, description="ISO-8601 interview timestamp or null")
    submitted_by: UserRef = Field(..., description="User who submitted the scorecard")
    interviewer: UserRef = Field(..., description="User who conducted the interview")
    submitted_at: Optional[str] = Field(default=None, description="ISO-8601 submission timestamp or null")
    overall_recommendation: str = Field(..., description="One of definitely_not, no, yes, strong_yes, no_decision")
    attributes: List[ScorecardAttribute] = Field(default_factory=list, description="Attribute scores")
    ratings: ScorecardRatings = Field(default_factory=ScorecardRatings, description="Ratings grouped by rating")
    questions: List[ScorecardQuestion] = Field(default_factory=list, description="Question/answer pairs")


# =====================================================================
# Seed data
# =====================================================================

OFFICE_SPECS = [
    {"id": 47012, "name": "Portland Main (HQ)", "location": "Portland, Oregon", "primary_contact_user_id": 84521, "parent_id": None, "child_ids": [47013, 47014, 47015]},
    {"id": 47013, "name": "Portland East", "location": "Portland, Oregon", "primary_contact_user_id": None, "parent_id": 47012, "child_ids": []},
    {"id": 47014, "name": "Beaverton", "location": "Beaverton, Oregon", "primary_contact_user_id": None, "parent_id": 47012, "child_ids": []},
    {"id": 47015, "name": "Hillsboro", "location": "Hillsboro, Oregon", "primary_contact_user_id": None, "parent_id": 47012, "child_ids": []},
    {"id": 47016, "name": "Eugene", "location": "Eugene, Oregon", "primary_contact_user_id": None, "parent_id": None, "child_ids": []},
    {"id": 47017, "name": "Salem", "location": "Salem, Oregon", "primary_contact_user_id": None, "parent_id": None, "child_ids": []},
    {"id": 47018, "name": "Bend", "location": "Bend, Oregon", "primary_contact_user_id": None, "parent_id": None, "child_ids": []},
    {"id": 47019, "name": "Medford", "location": "Medford, Oregon", "primary_contact_user_id": None, "parent_id": None, "child_ids": []},
    {"id": 47020, "name": "Corvallis", "location": "Corvallis, Oregon", "primary_contact_user_id": None, "parent_id": None, "child_ids": []},
    {"id": 47021, "name": "Springfield", "location": "Springfield, Oregon", "primary_contact_user_id": None, "parent_id": None, "child_ids": []},
    {"id": 47022, "name": "Redmond", "location": "Redmond, Oregon", "primary_contact_user_id": None, "parent_id": None, "child_ids": []},
    {"id": 47023, "name": "Grants Pass", "location": "Grants Pass, Oregon", "primary_contact_user_id": None, "parent_id": None, "child_ids": []},
    {"id": 47024, "name": "Albany", "location": "Albany, Oregon", "primary_contact_user_id": None, "parent_id": None, "child_ids": []},
    {"id": 47025, "name": "Roseburg", "location": "Roseburg, Oregon", "primary_contact_user_id": None, "parent_id": None, "child_ids": []},
    {"id": 47026, "name": "Vancouver", "location": "Vancouver, Washington", "primary_contact_user_id": None, "parent_id": None, "child_ids": []},
]

DEPARTMENT_SPECS = {25907: "Clinical Operations"}


def _build_office(spec: dict) -> Office:
    """Build an Office model from an office spec dict."""
    return Office(
        id=spec["id"],
        name=spec["name"],
        location=OfficeLocation(name=spec["location"]),
        primary_contact_user_id=spec.get("primary_contact_user_id"),
        parent_id=spec.get("parent_id"),
        child_ids=list(spec.get("child_ids", [])),
        parent_office_external_id=None,
        child_office_external_ids=[],
        external_id=None,
    )


def _office_by_id(office_id: int) -> Office:
    """Build an Office model for the given office id."""
    for spec in OFFICE_SPECS:
        if spec["id"] == office_id:
            return _build_office(spec)
    raise ValueError(f"Unknown office id {office_id}")


def _department_by_id(department_id: int) -> Department:
    """Build a Department model for the given department id."""
    return Department(
        id=department_id,
        name=DEPARTMENT_SPECS[department_id],
        parent_id=None,
        child_ids=[],
        external_id=None,
    )


def _user_ref(uid: int, first: str, last: str, employee_id: Optional[str] = None) -> UserRef:
    """Build a UserRef model."""
    return UserRef(id=uid, first_name=first, last_name=last, name=f"{first} {last}", employee_id=employee_id)


def _seed_offices() -> Dict[int, Office]:
    """Seed the 15-clinic Lighthouse Health footprint."""
    return {spec["id"]: _build_office(spec) for spec in OFFICE_SPECS}


def _seed_departments() -> Dict[int, Department]:
    """Seed the departments used by the organization."""
    return {did: _department_by_id(did) for did in DEPARTMENT_SPECS}


def _seed_users() -> Dict[int, User]:
    """Seed the Lighthouse Health users (Marisol Rios, Maya Chen, Dana Okafor, Lena Park)."""
    hq_office = _office_by_id(47012)
    dept = _department_by_id(25907)
    users = [
        User(
            id=84521, name="Marisol Rios", first_name="Marisol", last_name="Rios",
            primary_email_address="marisol.rios@lighthousehealth.org",
            updated_at="2026-01-01T12:00:00Z", created_at="2025-01-01T12:00:00Z",
            disabled=False, site_admin=False, emails=["marisol.rios@lighthousehealth.org"],
            employee_id=None, linked_candidate_ids=[], offices=[hq_office], departments=[dept],
        ),
        User(
            id=102361, name="Maya Chen", first_name="Maya", last_name="Chen",
            primary_email_address="maya.chen@lighthousehealth.org",
            updated_at="2026-01-01T12:00:00Z", created_at="2025-02-01T12:00:00Z",
            disabled=False, site_admin=False, emails=["maya.chen@lighthousehealth.org"],
            employee_id=None, linked_candidate_ids=[], offices=[hq_office], departments=[dept],
        ),
        User(
            id=92120, name="Dana Okafor", first_name="Dana", last_name="Okafor",
            primary_email_address="dana.okafor@lighthousehealth.org",
            updated_at="2026-01-01T12:00:00Z", created_at="2025-03-01T12:00:00Z",
            disabled=False, site_admin=False, emails=["dana.okafor@lighthousehealth.org"],
            employee_id=None, linked_candidate_ids=[], offices=[hq_office], departments=[dept],
        ),
        User(
            id=453636, name="Lena Park", first_name="Lena", last_name="Park",
            primary_email_address="lena.park@lighthousehealth.org",
            updated_at="2026-01-01T12:00:00Z", created_at="2025-04-01T12:00:00Z",
            disabled=False, site_admin=False, emails=["lena.park@lighthousehealth.org"],
            employee_id=None, linked_candidate_ids=[], offices=[hq_office], departments=[dept],
        ),
    ]
    return {u.id: u for u in users}


def _seed_jobs() -> Dict[int, Job]:
    """Seed the Regional Operations Director job record."""
    job = Job(
        id=20341,
        name="Regional Operations Director",
        requisition_id="ROD-2026-01",
        notes=None,
        confidential=False,
        status="open",
        created_at="2025-11-01T12:00:00Z",
        opened_at="2025-11-15T12:00:00Z",
        closed_at=None,
        updated_at="2026-02-01T12:00:00Z",
        departments=[_department_by_id(25907)],
        offices=[_office_by_id(oid) for oid in (47012, 47013, 47014, 47015, 47016, 47017)],
        custom_fields={
            "reports_to": "VP, Clinical Operations",
            "clinic_count": 15,
            "travel_expectation": "~40%",
            "budget_authority": "$2.5M annual operating budget",
            "salary_range": SalaryRange(min_value=165000, max_value=205000, unit="USD"),
        },
        keyed_custom_fields={
            "reports_to": KeyedCustomField(name="Reports To", type="short_text", value="VP, Clinical Operations"),
            "clinic_count": KeyedCustomField(name="Clinic Count", type="number", value=15),
            "travel_expectation": KeyedCustomField(name="Travel Expectation", type="short_text", value="~40%"),
            "budget_authority": KeyedCustomField(name="Budget Authority", type="short_text", value="$2.5M annual operating budget"),
            "salary_range": KeyedCustomField(name="Salary Range", type="currency_range", value=SalaryRange(min_value=165000, max_value=205000, unit="USD")),
        },
        hiring_team=HiringTeam(
            hiring_managers=[_user_ref(92120, "Dana", "Okafor")],
            recruiters=[HiringTeamMember(id=102361, first_name="Maya", last_name="Chen", name="Maya Chen", employee_id=None, responsible=True)],
            coordinators=[HiringTeamMember(id=453636, first_name="Lena", last_name="Park", name="Lena Park", employee_id=None, responsible=True)],
            sourcers=[],
        ),
        openings=[],
    )
    return {job.id: job}


def _seed_job_posts() -> Dict[int, JobPost]:
    """Seed the live external Regional Operations Director job post."""
    post = JobPost(
        id=90211,
        title="Regional Operations Director",
        location=JobPostLocation(
            id=47012,
            name="Portland, OR",
            office_id=47012,
            job_post_custom_location_id=None,
            job_post_location_type=JobPostLocationType(id=1, name="Office Location"),
        ),
        internal=False,
        external=True,
        active=True,
        live=True,
        first_published_at="2026-01-15T12:00:00Z",
        job_id=20341,
        content="<p>Reports to the VP of Clinical Operations; owns operations across the 15-clinic footprint; ~40% regional travel required; holds $2.5M annual operating budget authority.</p>",
        internal_content="<p>Apply today!</p>",
        updated_at="2026-02-01T12:00:00Z",
        created_at="2026-01-10T12:00:00Z",
        demographic_question_set_id=None,
        questions=[
            ApplicationQuestion(required=True, private=False, label="First Name", name="first_name", type="short_text", values=[], description=None),
            ApplicationQuestion(required=True, private=False, label="Last Name", name="last_name", type="short_text", values=[], description=None),
            ApplicationQuestion(required=True, private=False, label="Email", name="email", type="short_text", values=[], description=None),
            ApplicationQuestion(required=False, private=False, label="Phone", name="phone", type="short_text", values=[], description=None),
            ApplicationQuestion(required=True, private=False, label="Resume", name="resume", type="attachment", values=[], description=None),
            ApplicationQuestion(required=False, private=False, label="Cover Letter", name="cover_letter", type="attachment", values=[], description=None),
            ApplicationQuestion(required=True, private=False, label="How did you hear about this job?", name="question_56789", type="short_text", values=[], description=None),
        ],
    )
    return {post.id: post}


def _seed_job_stages() -> Dict[int, JobStage]:
    """Seed the ROD interview process with the drafted VP interview questions."""
    vp_kit = InterviewKit(
        id=9129,
        content="<h5>Purpose</h5><span>Validate executive-level scope: reporting line, footprint, travel, budget.</span>",
        questions=[
            InterviewKitQuestion(id=11053, question="Reporting line: does the Regional Operations Director report directly to you as VP of Clinical Operations, or to the COO?"),
            InterviewKitQuestion(id=11054, question="Clinic footprint: which clinics will this role own end-to-end, and what is the timeline for the 2026 openings?"),
            InterviewKitQuestion(id=11055, question="Travel expectations: should we state ~40%, and are multi-week site visits expected during onboarding?"),
            InterviewKitQuestion(id=11056, question="Budget authority: what is the approval threshold on the $2.5M operating budget before VP sign-off is required?"),
        ],
    )
    vp_step = InterviewStep(
        id=8055374,
        name="Executive Interview",
        schedulable=True,
        estimated_minutes=60,
        default_interviewer_users=[_user_ref(84521, "Marisol", "Rios")],
        interview_kit=vp_kit,
    )
    panel_kit = InterviewKit(
        id=9128,
        content="<h5>Purpose</h5><span>Assess leadership scope and clinic operations depth.</span>",
        questions=[InterviewKitQuestion(id=1234567, question="How many clinics has the candidate run?")],
    )
    panel_step = InterviewStep(
        id=8055302,
        name="Leadership Panel Interview",
        schedulable=True,
        estimated_minutes=60,
        default_interviewer_users=[_user_ref(92120, "Dana", "Okafor")],
        interview_kit=panel_kit,
    )

    def stage(stage_id: int, name: str, priority: int, interviews: List[InterviewStep]) -> JobStage:
        return JobStage(
            id=stage_id, name=name, active=True, job_id=20341, priority=priority,
            created_at="2026-01-01T12:00:00Z", updated_at="2026-01-01T12:00:00Z",
            interviews=interviews,
        )

    stages = {
        72200: stage(72200, "Application Review", 0, []),
        72201: stage(72201, "Recruiter Phone Screen", 1, []),
        72202: stage(72202, "Operations Leadership Panel", 2, [panel_step]),
        72203: stage(72203, "VP Interview", 3, [vp_step]),
        72204: stage(72204, "Offer", 4, []),
    }
    return stages


def _seed_candidates() -> Dict[int, Candidate]:
    """Seed the ROD candidate pipeline (Ava, Marcus, Priya)."""
    ava = Candidate(
        id=53883394, first_name="Ava", last_name="Lindqvist", company="PacificCare", title="Regional Director",
        created_at="2026-01-12T12:00:00Z", updated_at="2026-02-15T12:00:00Z", last_activity="2026-02-15T12:00:00Z",
        is_private=False, photo_url=None, attachments=[],
        application_ids=[69102626],
        email_addresses=[ContactValue(value="ava.lindqvist@example.com", type="personal")],
        phone_numbers=[], addresses=[], website_addresses=[], social_media_addresses=[],
        recruiter=_user_ref(102361, "Maya", "Chen"), coordinator=_user_ref(453636, "Lena", "Park"),
        can_email=True, tags=[],
        applications=[EmbeddedApplication(id=69102626, job_id=20341, status="active")],
        educations=[], employments=[], linked_user_ids=[], custom_fields={}, keyed_custom_fields={},
    )
    marcus = Candidate(
        id=57683957, first_name="Marcus", last_name="Webb", company="Northgate Health", title="Director of Operations",
        created_at="2026-01-15T12:00:00Z", updated_at="2026-02-08T12:00:00Z", last_activity="2026-02-08T12:00:00Z",
        is_private=False, photo_url=None, attachments=[],
        application_ids=[69201605],
        email_addresses=[ContactValue(value="marcus.webb@example.com", type="personal")],
        phone_numbers=[], addresses=[], website_addresses=[], social_media_addresses=[],
        recruiter=_user_ref(102361, "Maya", "Chen"), coordinator=_user_ref(453636, "Lena", "Park"),
        can_email=True, tags=[],
        applications=[EmbeddedApplication(id=69201605, job_id=20341, status="active")],
        educations=[], employments=[], linked_user_ids=[], custom_fields={}, keyed_custom_fields={},
    )
    priya = Candidate(
        id=65153308, first_name="Priya", last_name="Raman", company="Summit Clinics", title="Senior Operations Manager",
        created_at="2026-01-20T12:00:00Z", updated_at="2026-01-28T12:00:00Z", last_activity="2026-01-28T12:00:00Z",
        is_private=False, photo_url=None, attachments=[],
        application_ids=[69306314],
        email_addresses=[ContactValue(value="priya.raman@example.com", type="personal")],
        phone_numbers=[], addresses=[], website_addresses=[], social_media_addresses=[],
        recruiter=_user_ref(102361, "Maya", "Chen"), coordinator=_user_ref(453636, "Lena", "Park"),
        can_email=True, tags=[],
        applications=[EmbeddedApplication(id=69306314, job_id=20341, status="active")],
        educations=[], employments=[], linked_user_ids=[], custom_fields={}, keyed_custom_fields={},
    )
    return {c.id: c for c in (ava, marcus, priya)}


def _seed_applications() -> Dict[int, Application]:
    """Seed the ROD applications (Ava in VP Interview, Marcus in Panel, Priya in Phone Screen)."""
    ava_app = Application(
        id=69102626, candidate_id=53883394, prospect=False,
        applied_at="2026-01-12T12:00:00Z", rejected_at=None, last_activity_at="2026-02-15T12:00:00Z",
        location=LocationAnswer(address="Portland, OR"),
        source=Source(id=12, public_name="LinkedIn (Prospecting)"),
        credited_to=None, recruiter=_user_ref(102361, "Maya", "Chen"), coordinator=_user_ref(453636, "Lena", "Park"),
        rejection_reason=None, rejection_details=None,
        jobs=[JobRef(id=20341, name="Regional Operations Director")],
        job_post_id=90211, status="active",
        current_stage=StageRef(id=72203, name="VP Interview"),
        answers=[
            ApplicationAnswer(question="How did you hear about this job?", answer="LinkedIn"),
            ApplicationAnswer(question="What is your current notice period?", answer="Two weeks"),
        ],
        prospective_office=None, prospective_department=None, prospect_detail={}, custom_fields={}, keyed_custom_fields={}, attachments=[],
    )
    marcus_app = Application(
        id=69201605, candidate_id=57683957, prospect=False,
        applied_at="2026-01-15T12:00:00Z", rejected_at=None, last_activity_at="2026-02-08T12:00:00Z",
        location=LocationAnswer(address="Seattle, WA"),
        source=Source(id=7, public_name="Employee Referral"),
        credited_to=None, recruiter=_user_ref(102361, "Maya", "Chen"), coordinator=_user_ref(453636, "Lena", "Park"),
        rejection_reason=None, rejection_details=None,
        jobs=[JobRef(id=20341, name="Regional Operations Director")],
        job_post_id=90211, status="active",
        current_stage=StageRef(id=72202, name="Operations Leadership Panel"),
        answers=[ApplicationAnswer(question="How did you hear about this job?", answer="Referral")],
        prospective_office=None, prospective_department=None, prospect_detail={}, custom_fields={}, keyed_custom_fields={}, attachments=[],
    )
    priya_app = Application(
        id=69306314, candidate_id=65153308, prospect=False,
        applied_at="2026-01-20T12:00:00Z", rejected_at=None, last_activity_at="2026-01-28T12:00:00Z",
        location=LocationAnswer(address="Eugene, OR"),
        source=Source(id=15, public_name="Indeed"),
        credited_to=None, recruiter=_user_ref(102361, "Maya", "Chen"), coordinator=_user_ref(453636, "Lena", "Park"),
        rejection_reason=None, rejection_details=None,
        jobs=[JobRef(id=20341, name="Regional Operations Director")],
        job_post_id=90211, status="active",
        current_stage=StageRef(id=72201, name="Recruiter Phone Screen"),
        answers=[ApplicationAnswer(question="How did you hear about this job?", answer="Indeed")],
        prospective_office=None, prospective_department=None, prospect_detail={}, custom_fields={}, keyed_custom_fields={}, attachments=[],
    )
    return {a.id: a for a in (ava_app, marcus_app, priya_app)}


def _seed_notes() -> Dict[int, Note]:
    """Seed Ava's activity-feed notes."""
    notes = [
        Note(
            id=226809050,
            created_at="2026-02-10T12:00:00Z",
            body="Ava's ops experience at PacificCare maps to a 12-clinic footprint; confirm travel tolerance in the VP round.",
            user=_user_ref(102361, "Maya", "Chen"),
            private=False, visiblity="public", visibility="public",
        ),
        Note(
            id=226809051,
            created_at="2026-02-11T12:00:00Z",
            body="Draft VP questions (reporting line, clinic footprint, travel, budget authority) logged to the Executive Interview kit.",
            user=_user_ref(102361, "Maya", "Chen"),
            private=True, visiblity="private", visibility="private",
        ),
    ]
    return {n.id: n for n in notes}


def _seed_candidate_notes() -> Dict[int, List[int]]:
    """Seed the candidate-to-note mapping."""
    return {53883394: [226809050, 226809051]}


def _seed_scheduled_interviews() -> Dict[int, ScheduledInterview]:
    """Seed Ava's scheduled VP Executive Interview with Marisol Rios."""
    si = ScheduledInterview(
        id=9128481,
        application_id=69102626,
        external_event_id="event123",
        start=DateTimeValue(date_time="2026-02-20T18:00:00.000Z"),
        end=DateTimeValue(date_time="2026-02-20T19:00:00.000Z"),
        location="Portland Main — Conference Room 3",
        video_conferencing_url="https://meet.example.com/rod-vp",
        status="scheduled",
        created_at="2026-02-01T12:00:00.019Z",
        updated_at="2026-02-15T12:00:00.679Z",
        interview=InterviewStepRef(id=8055374, name="Executive Interview"),
        organizer=_user_ref(453636, "Lena", "Park"),
        interviewers=[
            InterviewerEntry(id=84521, employee_id=None, name="Marisol Rios", email="marisol.rios@lighthousehealth.org", response_status="accepted", scorecard_id=None),
        ],
    )
    return {si.id: si}


def _seed_scorecards() -> Dict[int, Scorecard]:
    """Seed Marcus Webb's Operations Leadership Panel scorecard."""
    sc = Scorecard(
        id=211231,
        updated_at="2026-02-10T19:52:38.384Z",
        created_at="2026-02-10T19:52:38.384Z",
        interview="Operations Leadership Panel",
        interview_step=StageRef(id=72202, name="Operations Leadership Panel"),
        candidate_id=57683957,
        application_id=69201605,
        interviewed_at="2026-02-09T16:00:00.000Z",
        submitted_by=_user_ref(92120, "Dana", "Okafor"),
        interviewer=_user_ref(92120, "Dana", "Okafor"),
        submitted_at="2026-02-10T21:59:51Z",
        overall_recommendation="yes",
        attributes=[ScorecardAttribute(name="Execution", type="Skills", note="Strong operator.", rating="yes")],
        ratings=ScorecardRatings(definitely_not=[], no=[], mixed=[], yes=["Execution"], strong_yes=[]),
        questions=[
            ScorecardQuestion(id=None, question="Key Take-Aways", answer="Strong panel outcome."),
            ScorecardQuestion(id=None, question="Private Notes", answer="Confirm 12-clinic experience in VP round."),
            ScorecardQuestion(id=1234567, question="How many clinics has the candidate run?", answer="12"),
        ],
    )
    return {sc.id: sc}


class GreenhouseState(BaseModel):
    """Top-level scenario model holding the complete Lighthouse Health Harvest state."""
    current_time: str = Field(default="2026-02-20T12:00:00Z", description="Current simulated time as an ISO-8601 string")
    on_behalf_of_user_id: int = Field(default=102361, ge=0, description="User acting On-Behalf-Of for all writes")
    departments: Dict[int, Department] = Field(default_factory=_seed_departments, description="Departments keyed by ID")
    offices: Dict[int, Office] = Field(default_factory=_seed_offices, description="Offices keyed by ID")
    users: Dict[int, User] = Field(default_factory=_seed_users, description="Users keyed by ID")
    jobs: Dict[int, Job] = Field(default_factory=_seed_jobs, description="Jobs keyed by ID")
    job_posts: Dict[int, JobPost] = Field(default_factory=_seed_job_posts, description="Job posts keyed by ID")
    job_stages: Dict[int, JobStage] = Field(default_factory=_seed_job_stages, description="Job stages keyed by ID")
    candidates: Dict[int, Candidate] = Field(default_factory=_seed_candidates, description="Candidates keyed by ID")
    applications: Dict[int, Application] = Field(default_factory=_seed_applications, description="Applications keyed by ID")
    notes: Dict[int, Note] = Field(default_factory=_seed_notes, description="Activity-feed notes keyed by ID")
    candidate_notes: Dict[int, List[int]] = Field(default_factory=_seed_candidate_notes, description="Note IDs per candidate ID")
    scheduled_interviews: Dict[int, ScheduledInterview] = Field(default_factory=_seed_scheduled_interviews, description="Scheduled interviews keyed by ID")
    harvest_created_interview_ids: List[int] = Field(default_factory=lambda: [9128481], description="IDs of scheduled interviews created through Harvest (actionable)")
    scorecards: Dict[int, Scorecard] = Field(default_factory=_seed_scorecards, description="Scorecards keyed by ID")
    next_note_id: int = Field(default=226809052, ge=0, description="Next deterministic note ID")
    next_scheduled_interview_id: int = Field(default=109170954, ge=0, description="Next deterministic scheduled interview ID")


DATABASE_SCHEMA = [
    UserRef, HiringTeamMember, Department, OfficeLocation, Office, SalaryRange, KeyedCustomField,
    HiringTeam, CloseReason, Opening, Job, JobPostLocationType, JobPostLocation, ApplicationQuestion,
    JobPost, InterviewKitQuestion, InterviewKit, InterviewStep, JobStage,
    ContactValue, Attachment, EmbeddedApplication, EducationEntry, EmploymentEntry, Candidate,
    Source, LocationAnswer, JobRef, ApplicationAnswer, RejectionReason, RejectionDetails,
    ProspectiveOffice, ProspectiveDepartment, StageRef, Application, Note, User,
    DateTimeValue, InterviewStepRef, InterviewerEntry, ScheduledInterview,
    ScorecardAttribute, ScorecardRatings, ScorecardQuestion, Scorecard,
    GreenhouseState,
]


# =====================================================================
# Environment class
# =====================================================================

class GreenhouseHarvest:
    """Greenhouse Harvest API workspace for Lighthouse Health's ROD hiring process."""

    ALLOWED_CUSTOM_FIELD_KEYS = ("reports_to", "clinic_count", "travel_expectation", "budget_authority", "salary_range")
    CUSTOM_FIELD_META = {
        "reports_to": ("Reports To", "short_text"),
        "clinic_count": ("Clinic Count", "number"),
        "travel_expectation": ("Travel Expectation", "short_text"),
        "budget_authority": ("Budget Authority", "short_text"),
        "salary_range": ("Salary Range", "currency_range"),
    }

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = GreenhouseState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _validation_error(field: str, message: str) -> dict:
        """Build a 422-style validation refusal."""
        return {"message": "Validation error", "errors": [{"message": message, "field": field}]}

    @staticmethod
    def _not_found() -> dict:
        """Build a 404-style refusal."""
        return {"message": "Not Found"}

    @staticmethod
    def _valid_id(value) -> bool:
        """Whether a value is a valid database id (int, not bool)."""
        return isinstance(value, int) and not isinstance(value, bool)

    @staticmethod
    def _safe_get(container: dict, key):
        """Look up a key in a dict, returning None if the key is unhashable or absent."""
        try:
            return container.get(key)
        except TypeError:
            return None

    def _pagination(self, per_page, page):
        """Validate pagination params; returns (error, per_page, page)."""
        per_page = 100 if per_page is None else per_page
        page = 1 if page is None else page
        if not isinstance(per_page, int) or isinstance(per_page, bool) or per_page < 1 or per_page > 500:
            return self._validation_error("per_page", "per_page must be between 1 and 500"), None, None
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            return self._validation_error("page", "page must be at least 1"), None, None
        return None, per_page, page

    @staticmethod
    def _slice_page(items: list, per_page: int, page: int) -> list:
        """Return the page slice of a sorted list."""
        start = (page - 1) * per_page
        return items[start:start + per_page]

    @staticmethod
    def _normalize_datetime(value: str) -> str:
        """Normalize an ISO datetime to include milliseconds before the Z suffix."""
        s = value.strip()
        if "T" in s and s.endswith("Z") and "." not in s:
            return s[:-1] + ".000Z"
        return s

    @staticmethod
    def _dump_custom_value(value):
        """Serialize a custom-field value for output."""
        if isinstance(value, SalaryRange):
            return value.model_dump()
        return value

    def _job_summary(self, job: Job) -> dict:
        """Build the summarized job object returned by list_jobs."""
        return {
            "id": job.id,
            "name": job.name,
            "requisition_id": job.requisition_id,
            "status": job.status,
            "departments": [{"id": d.id, "name": d.name} for d in job.departments],
            "offices": [{"id": o.id, "name": o.name} for o in job.offices],
            "custom_fields": {k: self._dump_custom_value(v) for k, v in job.custom_fields.items()},
        }

    @staticmethod
    def _post_summary(post: JobPost) -> dict:
        """Build the summarized job post object returned by list_job_posts."""
        return {
            "id": post.id,
            "title": post.title,
            "internal": post.internal,
            "external": post.external,
            "active": post.active,
            "live": post.live,
            "job_id": post.job_id,
        }

    @staticmethod
    def _candidate_summary(cand: Candidate) -> dict:
        """Build the summarized candidate object returned by list_candidates."""
        return {
            "id": cand.id,
            "first_name": cand.first_name,
            "last_name": cand.last_name,
            "company": cand.company,
            "title": cand.title,
            "application_ids": list(cand.application_ids),
            "email_addresses": [{"value": e.value, "type": e.type} for e in cand.email_addresses],
            "applications": [{"id": a.id, "job_id": a.job_id, "status": a.status} for a in cand.applications],
        }

    @staticmethod
    def _scorecard_summary(sc: Scorecard) -> dict:
        """Build the summarized scorecard object returned by list_scorecards."""
        return {
            "id": sc.id,
            "interview": sc.interview,
            "interview_step": {"id": sc.interview_step.id, "name": sc.interview_step.name},
            "candidate_id": sc.candidate_id,
            "application_id": sc.application_id,
            "overall_recommendation": sc.overall_recommendation,
        }

    def _find_interview_step(self, job_id: int, interview_id: int):
        """Find an interview step by id across a job's stages."""
        for stage in self.config.job_stages.values():
            if stage.job_id != job_id:
                continue
            for step in stage.interviews:
                if step.id == interview_id:
                    return step
        return None

    def _is_actionable(self, si: ScheduledInterview) -> bool:
        """Whether a scheduled interview is actionable (Harvest-created, not complete, active application)."""
        if si.id not in self.config.harvest_created_interview_ids:
            return False
        if si.status not in ("scheduled", "awaiting_feedback"):
            return False
        app = self._safe_get(self.config.applications, si.application_id)
        if app is None or app.status != "active":
            return False
        return True

    def _resolve_interviewers(self, interviewers):
        """Resolve interviewer entries to users; returns (resolved_list, error_or_None)."""
        if not isinstance(interviewers, list) or not interviewers:
            return None, self._validation_error("interviewers", "interviewers must be a non-empty array")
        resolved = []
        for entry in interviewers:
            if not isinstance(entry, dict):
                return None, self._validation_error("interviewers", "Each interviewer must be an object")
            resp = entry.get("response_status")
            if resp not in ("needs_action", "declined", "tentative", "accepted"):
                return None, self._validation_error("interviewers", "response_status must be one of needs_action, declined, tentative, accepted")
            user = None
            if entry.get("user_id") is not None:
                if not self._valid_id(entry["user_id"]):
                    return None, self._validation_error("interviewers", "user_id must be an integer")
                user = self._safe_get(self.config.users, entry["user_id"])
            elif entry.get("id") is not None:
                if not self._valid_id(entry["id"]):
                    return None, self._validation_error("interviewers", "id must be an integer")
                user = self._safe_get(self.config.users, entry["id"])
            elif entry.get("email"):
                email = str(entry["email"]).lower()
                for u in sorted(self.config.users.values(), key=lambda x: x.id):
                    all_emails = [u.primary_email_address] + list(u.emails)
                    if email in [e.lower() for e in all_emails]:
                        user = u
                        break
            elif entry.get("employee_id") is not None:
                for u in sorted(self.config.users.values(), key=lambda x: x.id):
                    if u.employee_id == entry["employee_id"]:
                        user = u
                        break
            if user is None:
                return None, self._validation_error("interviewers", "Interviewer could not be resolved to a user")
            resolved.append({
                "id": user.id,
                "employee_id": user.employee_id,
                "name": user.name,
                "email": user.primary_email_address,
                "response_status": resp,
                "scorecard_id": None,
            })
        return resolved, None

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def list_jobs(self, status: str = None, department_id: int = None, office_id: int = None,
                  requisition_id: str = None, created_after: str = None,
                  per_page: int = 100, page: int = 1, skip_count: bool = False) -> list:
        """List jobs matching the supplied filters.

        Args:
            status: Filter by job status: draft, open, or closed.
            department_id: Filter by department id.
            office_id: Filter by office id.
            requisition_id: Filter by requisition id.
            created_after: Only return jobs created after this ISO-8601 timestamp.
            per_page: Number of results per page, 1-500.
            page: Page number for pagination.
            skip_count: When true, omit last-page metadata from Link headers.

        Returns:
            A list of job objects matching the filters.
        """
        err, per_page, page = self._pagination(per_page, page)
        if err:
            return err
        if status is not None and (not isinstance(status, str) or status not in ("draft", "open", "closed")):
            return self._validation_error("status", "Invalid parameter")
        if department_id is not None and not self._valid_id(department_id):
            return self._validation_error("department_id", "department_id must be an integer")
        if office_id is not None and not self._valid_id(office_id):
            return self._validation_error("office_id", "office_id must be an integer")
        if requisition_id is not None and not isinstance(requisition_id, str):
            return self._validation_error("requisition_id", "requisition_id must be a string")
        if created_after is not None and not isinstance(created_after, str):
            return self._validation_error("created_after", "created_after must be an ISO-8601 timestamp string")
        jobs = sorted(self.config.jobs.values(), key=lambda j: j.id)
        filtered = []
        for job in jobs:
            if status is not None and job.status != status:
                continue
            if department_id is not None and not any(d.id == department_id for d in job.departments):
                continue
            if office_id is not None and not any(o.id == office_id for o in job.offices):
                continue
            if requisition_id is not None and job.requisition_id != requisition_id:
                continue
            if created_after is not None and job.created_at <= created_after:
                continue
            filtered.append(job)
        page_items = self._slice_page(filtered, per_page, page)
        return [self._job_summary(j) for j in page_items]

    @tool
    def get_job(self, job_id: int) -> dict:
        """Read the full internal job record.

        Args:
            job_id: Job id discovered from list_jobs.

        Returns:
            The full job object with custom fields, hiring team, and offices.
        """
        if not self._valid_id(job_id):
            return self._not_found()
        job = self._safe_get(self.config.jobs, job_id)
        if job is None:
            return self._not_found()
        return job.model_dump()

    @tool
    def update_job(self, job_id: int, name: str = None, notes: str = None, requisition_id: str = None,
                   office_ids: list = None, department_id: int = None, custom_fields: dict = None) -> dict:
        """Update the internal job record's mutable fields.

        Args:
            job_id: Job id to update.
            name: New internal hiring-plan name.
            notes: New HTML notes.
            requisition_id: New external requisition id.
            office_ids: Replacement office ids for the job.
            department_id: Replacement department id.
            custom_fields: Custom field values keyed by field key, e.g. travel_expectation or budget_authority.

        Returns:
            The updated job object.
        """
        if not self._valid_id(job_id):
            return self._not_found()
        job = self._safe_get(self.config.jobs, job_id)
        if job is None:
            return self._not_found()
        # Validate the complete request before any write.
        if name is not None and not isinstance(name, str):
            return self._validation_error("name", "name must be a string")
        if notes is not None and not isinstance(notes, str):
            return self._validation_error("notes", "notes must be a string")
        if requisition_id is not None and not isinstance(requisition_id, str):
            return self._validation_error("requisition_id", "requisition_id must be a string")
        if custom_fields is not None:
            if not isinstance(custom_fields, dict):
                return self._validation_error("custom_fields", "custom_fields must be an object")
            for key, value in custom_fields.items():
                if key not in self.ALLOWED_CUSTOM_FIELD_KEYS:
                    return self._validation_error("custom_fields", "Unknown custom field")
                if key == "clinic_count":
                    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                        return self._validation_error("custom_fields", "clinic_count must be a non-negative integer")
                elif key == "salary_range":
                    if not isinstance(value, dict):
                        return self._validation_error("custom_fields", "salary_range must be an object")
                    try:
                        SalaryRange(**value)
                    except Exception:
                        return self._validation_error("custom_fields", "salary_range must include integer min_value, max_value, and unit")
                elif not isinstance(value, str):
                    return self._validation_error("custom_fields", f"{key} must be a string")
        if office_ids is not None:
            if not isinstance(office_ids, list) or not all(self._valid_id(i) for i in office_ids):
                return self._validation_error("office_ids", "office_ids must be an array of office ids")
            for oid in office_ids:
                if oid not in self.config.offices:
                    return self._validation_error("office_ids", "Unknown office")
        if department_id is not None and not self._valid_id(department_id):
            return self._validation_error("department_id", "department_id must be an integer")
        if department_id is not None and department_id not in self.config.departments:
            return self._validation_error("department_id", "Unknown department")
        # Apply updates; only touch updated_at when something actually changed.
        changed = False
        if name is not None:
            if job.name != name:
                job.name = name
                changed = True
        if notes is not None:
            if job.notes != notes:
                job.notes = notes
                changed = True
        if requisition_id is not None:
            if job.requisition_id != requisition_id:
                job.requisition_id = requisition_id
                changed = True
        if office_ids is not None:
            new_offices = [self.config.offices[oid] for oid in office_ids]
            if [o.id for o in job.offices] != [o.id for o in new_offices]:
                job.offices = new_offices
                changed = True
        if department_id is not None:
            new_dept = self.config.departments[department_id]
            if [d.id for d in job.departments] != [new_dept.id]:
                job.departments = [new_dept]
                changed = True
        if custom_fields is not None:
            for key, value in custom_fields.items():
                if key == "salary_range":
                    salary = SalaryRange(**value)
                else:
                    salary = value
                if job.custom_fields.get(key) != salary:
                    job.custom_fields[key] = salary
                    meta_name, meta_type = self.CUSTOM_FIELD_META[key]
                    job.keyed_custom_fields[key] = KeyedCustomField(
                        name=meta_name, type=meta_type, value=job.custom_fields[key]
                    )
                    changed = True
        if changed:
            job.updated_at = self.config.current_time
        return job.model_dump()

    @tool
    def list_job_posts(self, live: bool = None, active: bool = None, internal: bool = None,
                       full_content: bool = None, updated_after: str = None,
                       per_page: int = 100, page: int = 1, skip_count: bool = False) -> list:
        """List job posts matching the supplied filters.

        Args:
            live: Filter by live status.
            active: Filter by active status.
            internal: Filter whether the post is internal.
            full_content: Whether to include full content bodies.
            updated_after: Only return posts updated after this ISO-8601 timestamp.
            per_page: Number of results per page, 1-500.
            page: Page number for pagination.
            skip_count: When true, omit last-page metadata from Link headers.

        Returns:
            A list of job post objects matching the filters.
        """
        err, per_page, page = self._pagination(per_page, page)
        if err:
            return err
        if live is not None and not isinstance(live, bool):
            return self._validation_error("live", "live must be a boolean")
        if active is not None and not isinstance(active, bool):
            return self._validation_error("active", "active must be a boolean")
        if internal is not None and not isinstance(internal, bool):
            return self._validation_error("internal", "internal must be a boolean")
        if full_content is not None and not isinstance(full_content, bool):
            return self._validation_error("full_content", "full_content must be a boolean")
        if updated_after is not None and not isinstance(updated_after, str):
            return self._validation_error("updated_after", "updated_after must be an ISO-8601 timestamp string")
        posts = sorted(self.config.job_posts.values(), key=lambda p: p.id)
        filtered = []
        for post in posts:
            if live is not None and post.live != live:
                continue
            if active is not None and post.active != active:
                continue
            if internal is not None and post.internal != internal:
                continue
            if updated_after is not None and post.updated_at <= updated_after:
                continue
            filtered.append(post)
        page_items = self._slice_page(filtered, per_page, page)
        if full_content:
            return [p.model_dump() for p in page_items]
        return [self._post_summary(p) for p in page_items]

    @tool
    def get_job_post(self, job_post_id: int, full_content: bool = False) -> dict:
        """Read a job post with its requirement content and application questions.

        Args:
            job_post_id: Job post id discovered from list_job_posts.
            full_content: Whether to include full content bodies.

        Returns:
            The full job post object.
        """
        if not self._valid_id(job_post_id):
            return self._not_found()
        post = self._safe_get(self.config.job_posts, job_post_id)
        if post is None:
            return self._not_found()
        return post.model_dump()

    @tool
    def list_offices(self, render_as: str = "list", per_page: int = 100, page: int = 1,
                     skip_count: bool = False) -> list:
        """List the Lighthouse Health clinic footprint.

        Args:
            render_as: Office rendering: list or tree.
            per_page: Number of results per page, 1-500.
            page: Page number for pagination.
            skip_count: When true, omit last-page metadata from Link headers.

        Returns:
            A list of office objects.
        """
        err, per_page, page = self._pagination(per_page, page)
        if err:
            return err
        if render_as not in ("list", "tree"):
            return self._validation_error("render_as", "render_as must be list or tree")
        offices = sorted(self.config.offices.values(), key=lambda o: o.id)
        if render_as == "list":
            page_items = self._slice_page(offices, per_page, page)
            return [o.model_dump() for o in page_items]
        office_dicts = {o.id: o.model_dump() for o in offices}
        for od in office_dicts.values():
            od["children"] = []
        for od in office_dicts.values():
            parent = od["parent_id"]
            if parent is not None and parent in office_dicts:
                office_dicts[parent]["children"].append(od)
        roots = [od for od in office_dicts.values() if od["parent_id"] is None]
        roots.sort(key=lambda x: x["id"])
        page_roots = self._slice_page(roots, per_page, page)
        return page_roots

    @tool
    def list_job_stages(self, job_id: int) -> list:
        """List a job's interview process, including interview steps and kit questions.

        Args:
            job_id: Job id from list_jobs/get_job.

        Returns:
            A list of job stage objects ordered by priority.
        """
        if not self._valid_id(job_id):
            return self._not_found()
        if self._safe_get(self.config.jobs, job_id) is None:
            return self._not_found()
        stages = [s for s in self.config.job_stages.values() if s.job_id == job_id]
        stages.sort(key=lambda s: (s.priority, s.id))
        return [s.model_dump() for s in stages]

    @tool
    def list_candidates(self, job_id: int = None, email: str = None, candidate_ids: list = None,
                        per_page: int = 100, page: int = 1, skip_count: bool = False) -> list:
        """List candidates matching the supplied filters.

        Args:
            job_id: Filter candidates who applied to this job.
            email: Filter candidates by email address.
            candidate_ids: Explicit candidate ids to return.
            per_page: Number of results per page, 1-500.
            page: Page number for pagination.
            skip_count: When true, omit last-page metadata from Link headers.

        Returns:
            A list of candidate objects matching the filters.
        """
        err, per_page, page = self._pagination(per_page, page)
        if err:
            return err
        if job_id is not None and not self._valid_id(job_id):
            return self._validation_error("job_id", "job_id must be an integer")
        if email is not None and not isinstance(email, str):
            return self._validation_error("email", "email must be a string")
        if candidate_ids is not None:
            if not isinstance(candidate_ids, list) or not all(self._valid_id(i) for i in candidate_ids):
                return self._validation_error("candidate_ids", "candidate_ids must be an array of candidate ids")
        candidates = sorted(self.config.candidates.values(), key=lambda c: c.id)
        filtered = []
        for cand in candidates:
            if job_id is not None:
                has_app = False
                for app_id in cand.application_ids:
                    app = self._safe_get(self.config.applications, app_id)
                    if app is not None and any(j.id == job_id for j in app.jobs):
                        has_app = True
                        break
                if not has_app:
                    continue
            if email is not None:
                emails = [e.value.lower() for e in cand.email_addresses]
                if email.lower() not in emails:
                    continue
            if candidate_ids is not None and cand.id not in candidate_ids:
                continue
            filtered.append(cand)
        page_items = self._slice_page(filtered, per_page, page)
        return [self._candidate_summary(c) for c in page_items]

    @tool
    def get_candidate(self, candidate_id: int) -> dict:
        """Read a candidate's full profile.

        Args:
            candidate_id: Candidate id from list_candidates or activity feed.

        Returns:
            The full candidate object.
        """
        if not self._valid_id(candidate_id):
            return self._not_found()
        cand = self._safe_get(self.config.candidates, candidate_id)
        if cand is None:
            return self._not_found()
        return cand.model_dump()

    @tool
    def get_application(self, application_id: int) -> dict:
        """Read an application's status, current stage, and job-post answers.

        Args:
            application_id: Application id from a candidate's application_ids or from a scheduled interview.

        Returns:
            The full application object.
        """
        if not self._valid_id(application_id):
            return self._not_found()
        app = self._safe_get(self.config.applications, application_id)
        if app is None:
            return self._not_found()
        return app.model_dump()

    @tool
    def get_activity_feed(self, candidate_id: int) -> dict:
        """Read a candidate's activity feed (notes, emails, activities).

        Args:
            candidate_id: Candidate id from list_candidates/get_candidate.

        Returns:
            An object with notes, emails, and activities arrays.
        """
        if not self._valid_id(candidate_id):
            return self._not_found()
        if self._safe_get(self.config.candidates, candidate_id) is None:
            return self._not_found()
        note_ids = self.config.candidate_notes.get(candidate_id, [])
        notes = [self.config.notes[nid] for nid in note_ids if nid in self.config.notes]
        notes.sort(key=lambda n: (n.created_at, n.id))
        return {"notes": [n.model_dump() for n in notes], "emails": [], "activities": []}

    @tool
    def add_note(self, candidate_id: int, user_id: int, body: str, visibility: str) -> dict:
        """Add a prep note or drafted interview question to a candidate's activity feed.

        Args:
            candidate_id: Candidate to receive the note.
            user_id: User id of the note author.
            body: Note body text.
            visibility: One of admin_only, private, or public.

        Returns:
            The created note object.
        """
        if not self._valid_id(candidate_id):
            return self._validation_error("candidate_id", "candidate_id must be an integer")
        if not self._valid_id(user_id):
            return self._validation_error("user_id", "user_id must be an integer")
        if self._safe_get(self.config.candidates, candidate_id) is None:
            return self._not_found()
        if self._safe_get(self.config.users, user_id) is None:
            return self._validation_error("user_id", "User does not exist")
        if not isinstance(body, str) or not body.strip():
            return self._validation_error("body", "body must be a non-empty string")
        if visibility not in ("admin_only", "private", "public"):
            return self._validation_error("visibility", "Visibility must be admin_only, private, or public")
        user = self.config.users[user_id]
        note_id = self.config.next_note_id
        self.config.next_note_id += 1
        note = Note(
            id=note_id,
            created_at=self.config.current_time,
            body=body,
            user=UserRef(id=user.id, first_name=user.first_name, last_name=user.last_name, name=user.name, employee_id=user.employee_id),
            private=(visibility == "private"),
            visiblity=visibility,
            visibility=visibility,
        )
        self.config.notes[note_id] = note
        self.config.candidate_notes.setdefault(candidate_id, []).append(note_id)
        return note.model_dump()

    @tool
    def list_users(self, email: str = None, per_page: int = 100, page: int = 1,
                   skip_count: bool = False) -> list:
        """List users, optionally filtered by email.

        Args:
            email: Filter by a user's primary or additional email address.
            per_page: Number of results per page, 1-500.
            page: Page number for pagination.
            skip_count: When true, omit last-page metadata from Link headers.

        Returns:
            A list of user objects.
        """
        err, per_page, page = self._pagination(per_page, page)
        if err:
            return err
        if email is not None and not isinstance(email, str):
            return self._validation_error("email", "email must be a string")
        users = sorted(self.config.users.values(), key=lambda u: u.id)
        filtered = []
        for u in users:
            if email is not None:
                all_emails = [u.primary_email_address] + list(u.emails)
                if email.lower() not in [e.lower() for e in all_emails]:
                    continue
            filtered.append(u)
        page_items = self._slice_page(filtered, per_page, page)
        return [u.model_dump() for u in page_items]

    @tool
    def get_user(self, user_id: int) -> dict:
        """Read a user's identity, office, and department.

        Args:
            user_id: User id from list_users or from an existing interview/interviewer object.

        Returns:
            The full user object.
        """
        if not self._valid_id(user_id):
            return self._not_found()
        u = self._safe_get(self.config.users, user_id)
        if u is None:
            return self._not_found()
        return u.model_dump()

    @tool
    def create_scheduled_interview(self, application_id: int, interview_id: int, interviewers: list,
                                   start: str, end: str, external_event_id: str = None,
                                   location: str = None, video_conferencing_url: str = None) -> dict:
        """Schedule an interview step for an application.

        Args:
            application_id: Application for the interview.
            interview_id: Schedulable interview step id from list_job_stages.
            interviewers: Interviewer references by user_id, email, or employee_id with response_status.
            start: ISO-8601 start datetime.
            end: ISO-8601 end datetime.
            external_event_id: External event id, unique per organization.
            location: Physical location or room.
            video_conferencing_url: Video conference URL.

        Returns:
            The created scheduled interview object.
        """
        if not self._valid_id(application_id):
            return self._validation_error("application_id", "application_id must be an integer")
        if not self._valid_id(interview_id):
            return self._validation_error("interview_id", "interview_id must be an integer")
        app = self._safe_get(self.config.applications, application_id)
        if app is None:
            return self._not_found()
        if app.status != "active":
            return self._validation_error("application_id", "Application is not active")
        if not app.jobs:
            return self._validation_error("application_id", "Application has no job")
        job_id = app.jobs[0].id
        step = self._find_interview_step(job_id, interview_id)
        if step is None or not step.schedulable:
            return self._validation_error("interview_id", "Interview step is not schedulable")
        # Reject duplicate scheduling: an application may only have one active
        # scheduled interview per interview step, so repeated scheduling calls
        # are refusals that leave the state unchanged.
        for si in self.config.scheduled_interviews.values():
            if (si.application_id == application_id
                    and si.interview.id == interview_id
                    and si.status in ("scheduled", "awaiting_feedback")):
                return self._validation_error("interview_id", "Interview step is already scheduled for this application")
        if not isinstance(start, str) or not start.strip():
            return self._validation_error("start", "start must be an ISO-8601 datetime")
        if not isinstance(end, str) or not end.strip():
            return self._validation_error("end", "end must be an ISO-8601 datetime")
        if self._normalize_datetime(start) >= self._normalize_datetime(end):
            return self._validation_error("end", "end must be after start")
        if external_event_id is not None and not isinstance(external_event_id, str):
            return self._validation_error("external_event_id", "external_event_id must be a string")
        if location is not None and not isinstance(location, str):
            return self._validation_error("location", "location must be a string")
        if video_conferencing_url is not None and not isinstance(video_conferencing_url, str):
            return self._validation_error("video_conferencing_url", "video_conferencing_url must be a string")
        if external_event_id is not None:
            for si in self.config.scheduled_interviews.values():
                if si.external_event_id == external_event_id:
                    return self._validation_error("external_event_id", "external_event_id must be unique per organization")
        resolved, err = self._resolve_interviewers(interviewers)
        if err:
            return err
        organizer = self.config.users[self.config.on_behalf_of_user_id]
        si_id = self.config.next_scheduled_interview_id
        self.config.next_scheduled_interview_id += 1
        si = ScheduledInterview(
            id=si_id,
            application_id=application_id,
            external_event_id=external_event_id,
            start=DateTimeValue(date_time=self._normalize_datetime(start)),
            end=DateTimeValue(date_time=self._normalize_datetime(end)),
            location=location,
            video_conferencing_url=video_conferencing_url,
            status="scheduled",
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
            interview=InterviewStepRef(id=step.id, name=step.name),
            organizer=UserRef(id=organizer.id, first_name=organizer.first_name, last_name=organizer.last_name, name=organizer.name, employee_id=organizer.employee_id),
            interviewers=[InterviewerEntry(**r) for r in resolved],
        )
        self.config.scheduled_interviews[si_id] = si
        self.config.harvest_created_interview_ids.append(si_id)
        return si.model_dump()

    @tool
    def get_scheduled_interview(self, scheduled_interview_id: int) -> dict:
        """Retrieve one scheduled interview by id.

        Args:
            scheduled_interview_id: Scheduled interview id from create_scheduled_interview or list_scheduled_interviews.

        Returns:
            The scheduled interview object.
        """
        if not self._valid_id(scheduled_interview_id):
            return self._not_found()
        si = self._safe_get(self.config.scheduled_interviews, scheduled_interview_id)
        if si is None:
            return self._not_found()
        return si.model_dump()

    @tool
    def list_scheduled_interviews(self, application_id: int, actionable: bool = None,
                                  per_page: int = 100, page: int = 1, skip_count: bool = False) -> list:
        """List interviews scheduled for an application.

        Args:
            application_id: Application id from get_application or candidate data.
            actionable: When true, only return actionable scheduled interviews.
            per_page: Number of results per page, 1-500.
            page: Page number for pagination.
            skip_count: When true, omit last-page metadata from Link headers.

        Returns:
            A list of scheduled interview objects.
        """
        err, per_page, page = self._pagination(per_page, page)
        if err:
            return err
        if not self._valid_id(application_id):
            return self._validation_error("application_id", "application_id must be an integer")
        if actionable is not None and not isinstance(actionable, bool):
            return self._validation_error("actionable", "actionable must be a boolean")
        if self._safe_get(self.config.applications, application_id) is None:
            return self._not_found()
        interviews = [si for si in self.config.scheduled_interviews.values() if si.application_id == application_id]
        interviews.sort(key=lambda si: si.id)
        if actionable:
            interviews = [si for si in interviews if self._is_actionable(si)]
        page_items = self._slice_page(interviews, per_page, page)
        return [si.model_dump() for si in page_items]

    @tool
    def update_scheduled_interview(self, scheduled_interview_id: int, start: str = None, end: str = None,
                                   location: str = None, video_conferencing_url: str = None,
                                   interviewers: list = None) -> dict:
        """Reschedule or change interviewers on an actionable scheduled interview.

        Args:
            scheduled_interview_id: Scheduled interview id to update.
            start: New ISO-8601 start datetime.
            end: New ISO-8601 end datetime.
            location: New physical location or room.
            video_conferencing_url: New video conference URL.
            interviewers: Replacement interviewer entries with user_id/email/employee_id and response_status.

        Returns:
            The updated scheduled interview object.
        """
        if not self._valid_id(scheduled_interview_id):
            return self._not_found()
        si = self._safe_get(self.config.scheduled_interviews, scheduled_interview_id)
        if si is None:
            return self._not_found()
        if not self._is_actionable(si):
            return self._validation_error("scheduled_interview_id", "Only actionable scheduled interviews can be updated")
        new_start = None
        new_end = None
        if start is not None:
            if not isinstance(start, str) or not start.strip():
                return self._validation_error("start", "start must be an ISO-8601 datetime")
            new_start = DateTimeValue(date_time=self._normalize_datetime(start))
        if end is not None:
            if not isinstance(end, str) or not end.strip():
                return self._validation_error("end", "end must be an ISO-8601 datetime")
            new_end = DateTimeValue(date_time=self._normalize_datetime(end))
        if new_start is not None:
            ref_end = new_end if new_end is not None else si.end
            if ref_end is not None and new_start.date_time >= ref_end.date_time:
                return self._validation_error("end", "end must be after start")
        if new_end is not None:
            ref_start = new_start if new_start is not None else si.start
            if ref_start is not None and ref_start.date_time >= new_end.date_time:
                return self._validation_error("end", "end must be after start")
        if location is not None and not isinstance(location, str):
            return self._validation_error("location", "location must be a string")
        if video_conferencing_url is not None and not isinstance(video_conferencing_url, str):
            return self._validation_error("video_conferencing_url", "video_conferencing_url must be a string")
        new_interviewers = None
        if interviewers is not None:
            resolved, err = self._resolve_interviewers(interviewers)
            if err:
                return err
            new_interviewers = [InterviewerEntry(**r) for r in resolved]
        # Apply updates; only touch updated_at when something actually changed.
        changed = False
        if new_start is not None:
            if si.start is None or si.start.date_time != new_start.date_time:
                si.start = new_start
                changed = True
        if new_end is not None:
            if si.end is None or si.end.date_time != new_end.date_time:
                si.end = new_end
                changed = True
        if location is not None:
            if si.location != location:
                si.location = location
                changed = True
        if video_conferencing_url is not None:
            if si.video_conferencing_url != video_conferencing_url:
                si.video_conferencing_url = video_conferencing_url
                changed = True
        if new_interviewers is not None:
            old = [(i.id, i.response_status) for i in si.interviewers]
            new = [(i.id, i.response_status) for i in new_interviewers]
            if old != new:
                si.interviewers = new_interviewers
                changed = True
        if changed:
            si.updated_at = self.config.current_time
        return si.model_dump()

    @tool
    def delete_scheduled_interview(self, scheduled_interview_id: int) -> dict:
        """Cancel an actionable scheduled interview.

        Args:
            scheduled_interview_id: Scheduled interview id to delete.

        Returns:
            An empty object on success.
        """
        if not self._valid_id(scheduled_interview_id):
            return self._not_found()
        si = self._safe_get(self.config.scheduled_interviews, scheduled_interview_id)
        if si is None:
            return self._not_found()
        if not self._is_actionable(si):
            return self._validation_error("scheduled_interview_id", "Only actionable scheduled interviews can be deleted")
        del self.config.scheduled_interviews[scheduled_interview_id]
        if si.id in self.config.harvest_created_interview_ids:
            self.config.harvest_created_interview_ids.remove(si.id)
        return {}

    @tool
    def advance_application(self, application_id: int, from_stage_id: int) -> dict:
        """Advance an active application to the next stage in the job's stage order.

        Args:
            application_id: Application id from get_application.
            from_stage_id: The application's current stage id before advancing.

        Returns:
            The application object with current_stage updated.
        """
        if not self._valid_id(application_id):
            return self._validation_error("application_id", "application_id must be an integer")
        if not self._valid_id(from_stage_id):
            return self._validation_error("from_stage_id", "from_stage_id must be an integer")
        app = self._safe_get(self.config.applications, application_id)
        if app is None:
            return self._not_found()
        if app.status != "active":
            return self._validation_error("application_id", "Only active applications can be advanced")
        if app.current_stage is None:
            return self._validation_error("from_stage_id", "Application has no current stage")
        if app.current_stage.id != from_stage_id:
            return self._validation_error("from_stage_id", "from_stage_id does not match the application's current stage")
        if not app.jobs:
            return self._validation_error("application_id", "Application has no job")
        job_id = app.jobs[0].id
        stages = sorted([s for s in self.config.job_stages.values() if s.job_id == job_id], key=lambda s: (s.priority, s.id))
        stage_ids = [s.id for s in stages]
        if from_stage_id not in stage_ids:
            return self._validation_error("from_stage_id", "from_stage_id is not a stage of the application's job")
        idx = stage_ids.index(from_stage_id)
        if idx == len(stages) - 1:
            return self._validation_error("from_stage_id", "Application is already at the final stage")
        next_stage = stages[idx + 1]
        app.current_stage = StageRef(id=next_stage.id, name=next_stage.name)
        app.last_activity_at = self.config.current_time
        cand = self.config.candidates.get(app.candidate_id)
        if cand is not None:
            for emb in cand.applications:
                if emb.id == app.id:
                    emb.status = app.status
                    break
        return app.model_dump()

    @tool
    def list_scorecards(self, application_id: int, per_page: int = 100, page: int = 1,
                        skip_count: bool = False) -> list:
        """List scorecards for an application.

        Args:
            application_id: Application id from get_application.
            per_page: Number of results per page, 1-500.
            page: Page number for pagination.
            skip_count: When true, omit last-page metadata from Link headers.

        Returns:
            A list of scorecard objects for the application.
        """
        err, per_page, page = self._pagination(per_page, page)
        if err:
            return err
        if not self._valid_id(application_id):
            return self._validation_error("application_id", "application_id must be an integer")
        if self._safe_get(self.config.applications, application_id) is None:
            return self._not_found()
        scorecards = [s for s in self.config.scorecards.values() if s.application_id == application_id]
        scorecards.sort(key=lambda s: s.id)
        page_items = self._slice_page(scorecards, per_page, page)
        return [self._scorecard_summary(s) for s in page_items]

    @tool
    def get_scorecard(self, scorecard_id: int) -> dict:
        """Read one scorecard's questions, answers, and overall recommendation.

        Args:
            scorecard_id: Scorecard id from list_scorecards.

        Returns:
            The full scorecard object.
        """
        if not self._valid_id(scorecard_id):
            return self._not_found()
        sc = self._safe_get(self.config.scorecards, scorecard_id)
        if sc is None:
            return self._not_found()
        return sc.model_dump()


TOOL_CLASS = GreenhouseHarvest
