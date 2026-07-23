"""
LearnHub - A Learning Management System (LMS) environment modeled on the Instructure Canvas REST API.
Domain: academic
"""

from pydantic import BaseModel, Field
from typing import List, Dict, Optional
import re

from src.utils.decorator import tool

# ============================================================
# Constants & Reference Data
# ============================================================

VALID_TIMEZONES = {
    "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles",
    "America/Anchorage", "Pacific/Honolulu", "America/Phoenix", "America/Indiana/Indianapolis",
    "Europe/London", "Europe/Paris", "Asia/Tokyo", "Australia/Sydney",
    "Asia/Shanghai", "Asia/Kolkata", "America/Sao_Paulo", "Africa/Cairo"
}

VALID_FILE_EXTENSIONS = {
    "pdf", "doc", "docx", "ppt", "pptx", "xls", "xlsx", "txt", "rtf", "csv",
    "jpg", "jpeg", "png", "gif", "bmp", "svg", "mp3", "mp4", "mov", "avi",
    "zip", "tar", "gz", "html", "css", "js", "py", "java", "cpp", "c", "h",
    "rb", "php", "sql", "md", "json", "xml"
}

VALID_ENROLLMENT_TYPES = [
    "StudentEnrollment", "TeacherEnrollment", "TaEnrollment",
    "ObserverEnrollment", "DesignerEnrollment"
]

VALID_COURSE_STATES = ["unpublished", "available", "completed", "deleted"]
VALID_ENROLLMENT_STATES = ["invited", "active", "rejected", "completed", "inactive", "deleted"]
VALID_GRADING_TYPES = ["points", "percentage", "letter_grade", "gpa_scale", "pass_fail", "not_graded"]
VALID_SUBMISSION_TYPES = [
    "online_upload", "online_text_entry", "online_url", "media_recording",
    "student_annotation", "none", "on_paper", "discussion_topic", "external_tool"
]
VALID_COURSE_EVENTS = ["claim", "offer", "conclude", "delete", "undelete"]
VALID_ENROLLMENT_TASKS = ["conclude", "delete", "inactivate", "deactivate", "reactivate"]
VALID_COURSE_DEFAULT_VIEWS = ["feed", "modules", "syllabus", "assignments"]
VALID_ENROLLMENT_VISIBILITY = ["open", "closed", "future"]
VALID_LATE_POLICY_STATUSES = ["late", "missing", "extended", "none"]
VALID_SUBMISSION_WORKFLOW_STATES = ["unsubmitted", "submitted", "graded", "pending_review"]
VALID_BUCKETS = ["past", "overdue", "undated", "ungraded", "unsubmitted", "upcoming", "future"]

# Grading Scheme: (min_pct, max_pct, letter, gpa_value)
GRADING_SCHEME = [
    (93.0, 100.0, "A", 4.0),
    (90.0, 92.99, "A-", 3.7),
    (87.0, 89.99, "B+", 3.3),
    (83.0, 86.99, "B", 3.0),
    (80.0, 82.99, "B-", 2.7),
    (77.0, 79.99, "C+", 2.3),
    (73.0, 76.99, "C", 2.0),
    (70.0, 72.99, "C-", 1.7),
    (67.0, 69.99, "D+", 1.3),
    (60.0, 66.99, "D", 1.0),
    (0.0, 59.99, "F", 0.0),
]

# ============================================================
# Pydantic Models
# ============================================================

class User(BaseModel):
    """A person in the system (student, teacher, TA, admin, observer)."""
    user_id: str = Field(..., pattern=r"^usr_\d+$", description="Unique identifier with prefix 'usr_'")
    first_name: str = Field(..., min_length=1, max_length=100, description="Given name")
    last_name: str = Field(..., min_length=1, max_length=100, description="Family name")
    email: str = Field(..., description="Email address, used as login, must be unique")
    timezone: str = Field(default="America/New_York", description="IANA timezone string")
    is_admin: bool = Field(default=False, description="Whether user has admin privileges")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class Term(BaseModel):
    """An academic period (semester, quarter, trimester)."""
    term_id: str = Field(..., pattern=r"^trm_\d+$", description="Unique identifier with prefix 'trm_'")
    name: str = Field(..., min_length=1, max_length=255, description="Term name (e.g., 'Fall 2025')")
    start_at: str = Field(..., description="ISO 8601 datetime when term starts")
    end_at: str = Field(..., description="ISO 8601 datetime when term ends")
    enrollment_visibility: str = Field(default="open", description="Enrollment availability: 'open', 'closed', 'future'")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class Course(BaseModel):
    """The central container for all learning activities."""
    course_id: str = Field(..., pattern=r"^crs_\d+$", description="Unique identifier with prefix 'crs_'")
    name: str = Field(default="Unnamed Course", max_length=255, description="Course name")
    course_code: str = Field(..., min_length=1, max_length=100, description="Short code unique per account")
    term_id: Optional[str] = Field(default=None, description="Foreign key to Term")
    state: str = Field(default="unpublished", description="Lifecycle state: unpublished, available, completed, deleted")
    start_at: Optional[str] = Field(default=None, description="ISO 8601 course start date")
    end_at: Optional[str] = Field(default=None, description="ISO 8601 course end date (after start_at)")
    restrict_enrollments_to_course_dates: bool = Field(default=False, description="Enforce course date range for active enrollments")
    apply_assignment_group_weights: bool = Field(default=False, description="Weight final grade by groups")
    hide_final_grades: bool = Field(default=False, description="Hide totals in student grades")
    public_syllabus: bool = Field(default=False, description="Make syllabus public")
    default_view: str = Field(default="feed", description="Home page default view")
    time_zone: Optional[str] = Field(default=None, description="Course-specific IANA timezone")
    account_id: str = Field(default="default", description="Owning account")
    grading_scheme: Optional[List['GradingSchemeEntry']] = Field(default=None, description="Custom grading scheme for letter grades; None uses system default")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    concluded_at: Optional[str] = Field(default=None, description="ISO 8601 timestamp when course was concluded")


class Section(BaseModel):
    """Sub-division of a course for separate meeting times or locations."""
    section_id: str = Field(..., pattern=r"^sec_\d+$", description="Unique identifier with prefix 'sec_'")
    course_id: str = Field(..., description="Foreign key to Course")
    name: str = Field(..., min_length=1, max_length=255, description="Section name")
    start_at: Optional[str] = Field(default=None, description="ISO 8601 section-specific start date")
    end_at: Optional[str] = Field(default=None, description="ISO 8601 section-specific end date")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class Enrollment(BaseModel):
    """Links a User to a Course with a specific role and lifecycle state."""
    enrollment_id: str = Field(..., pattern=r"^enr_\d+$", description="Unique identifier with prefix 'enr_'")
    user_id: str = Field(..., description="Foreign key to User")
    course_id: str = Field(..., description="Foreign key to Course")
    section_id: Optional[str] = Field(default=None, description="Foreign key to Section")
    type: str = Field(default="StudentEnrollment", description="Enrollment role type")
    state: str = Field(default="invited", description="Workflow state")
    limit_privileges_to_section: bool = Field(default=False, description="Restrict to own section")
    start_at: Optional[str] = Field(default=None, description="ISO 8601 enrollment start")
    end_at: Optional[str] = Field(default=None, description="ISO 8601 enrollment end")
    associated_user_id: Optional[str] = Field(default=None, description="For ObserverEnrollment, the observed student")
    current_score: Optional[float] = Field(default=None, description="Current computed score (0.0-100.0)")
    current_grade: Optional[str] = Field(default=None, description="Current letter grade")
    final_score: Optional[float] = Field(default=None, description="Final computed score (0.0-100.0)")
    final_grade: Optional[str] = Field(default=None, description="Final letter grade")
    last_activity_at: Optional[str] = Field(default=None, description="ISO 8601 last activity timestamp")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class AssignmentGroup(BaseModel):
    """Categorizes assignments with optional weight and drop rules."""
    group_id: str = Field(..., pattern=r"^grp_\d+$", description="Unique identifier with prefix 'grp_'")
    course_id: str = Field(..., description="Foreign key to Course")
    name: str = Field(..., min_length=1, max_length=255, description="Group name")
    position: int = Field(..., ge=1, description="Display ordering")
    group_weight: float = Field(default=0.0, ge=0.0, le=100.0, description="Weight percentage for final grade")
    drop_lowest: int = Field(default=0, ge=0, description="Number of lowest scores to drop")
    drop_highest: int = Field(default=0, ge=0, description="Number of highest scores to drop")
    never_drop: List[str] = Field(default=[], description="Assignment IDs never to drop")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class GradingSchemeEntry(BaseModel):
    """A single entry in the grading scheme (letter grade with percentage range and GPA value)."""
    min_pct: float = Field(..., ge=0.0, le=100.0, description="Minimum percentage for this grade")
    max_pct: float = Field(..., ge=0.0, le=100.0, description="Maximum percentage for this grade")
    letter: str = Field(..., min_length=1, max_length=5, description="Letter grade (e.g., 'A', 'B+', 'F')")
    gpa_value: float = Field(..., ge=0.0, le=4.0, description="GPA points for this grade")


class RubricRating(BaseModel):
    """A rating level within a rubric criterion."""
    id: str = Field(..., description="Rating identifier")
    description: str = Field(..., description="Rating description")
    points: float = Field(..., ge=0, description="Points for this rating")


class RubricCriterion(BaseModel):
    """A criterion within a rubric."""
    id: str = Field(..., description="Criterion identifier")
    description: str = Field(..., description="Criterion description")
    points: float = Field(..., ge=0, description="Maximum points for this criterion")
    ratings: List[RubricRating] = Field(default=[], description="Rating levels")


class Assignment(BaseModel):
    """A task or activity within a course that students complete and get graded on."""
    assignment_id: str = Field(..., pattern=r"^asn_\d+$", description="Unique identifier with prefix 'asn_'")
    course_id: str = Field(..., description="Foreign key to Course")
    group_id: str = Field(..., description="Foreign key to AssignmentGroup")
    name: str = Field(..., min_length=1, max_length=255, description="Assignment name")
    description: str = Field(default="", max_length=65536, description="HTML description")
    points_possible: float = Field(default=100.0, ge=0.0, description="Maximum points")
    grading_type: str = Field(default="points", description="Grading strategy")
    submission_types: List[str] = Field(default=["online_text_entry"], description="Allowed submission methods")
    allowed_extensions: List[str] = Field(default=[], description="Allowed file extensions (if online_upload)")
    due_at: Optional[str] = Field(default=None, description="ISO 8601 due date")
    unlock_at: Optional[str] = Field(default=None, description="ISO 8601 unlock date")
    lock_at: Optional[str] = Field(default=None, description="ISO 8601 lock date")
    published: bool = Field(default=False, description="Whether visible to students")
    position: int = Field(..., ge=1, description="Order within group")
    allowed_attempts: int = Field(default=-1, description="Submission attempts allowed (-1=unlimited, 1+)")
    only_visible_to_overrides: bool = Field(default=False, description="Differentiated assignment flag")
    omit_from_final_grade: bool = Field(default=False, description="Exclude from grade calculation")
    peer_reviews: bool = Field(default=False, description="Enable peer reviews")
    automatic_peer_reviews: bool = Field(default=False, description="Auto-assign peer reviews")
    moderated_grading: bool = Field(default=False, description="Enable moderated grading")
    grader_count: int = Field(default=2, ge=1, le=10, description="Number of provisional graders")
    final_grader_id: Optional[str] = Field(default=None, description="User ID of final grader")
    anonymous_grading: bool = Field(default=False, description="Hide student identity from graders")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    updated_at: str = Field(..., description="ISO 8601 last update timestamp")


class AssignmentOverride(BaseModel):
    """Provides differentiated due/lock/unlock dates for specific students, sections, or groups."""
    override_id: str = Field(..., pattern=r"^ovr_\d+$", description="Unique identifier with prefix 'ovr_'")
    assignment_id: str = Field(..., description="Foreign key to Assignment")
    student_ids: Optional[List[str]] = Field(default=None, description="Adhoc target students")
    group_id: Optional[str] = Field(default=None, description="Target group")
    section_id: Optional[str] = Field(default=None, description="Target section")
    title: Optional[str] = Field(default=None, min_length=1, max_length=255, description="Override title")
    due_at: Optional[str] = Field(default=None, description="Overridden due date")
    unlock_at: Optional[str] = Field(default=None, description="Overridden unlock date")
    lock_at: Optional[str] = Field(default=None, description="Overridden lock date")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class Submission(BaseModel):
    """Represents a student's work on an assignment."""
    submission_id: str = Field(..., pattern=r"^sub_\d+$", description="Unique identifier with prefix 'sub_'")
    assignment_id: str = Field(..., description="Foreign key to Assignment")
    user_id: str = Field(..., description="Foreign key to User (the student)")
    attempt: int = Field(default=1, ge=1, description="Attempt number")
    body: Optional[str] = Field(default=None, max_length=65536, description="Text submission content")
    url: Optional[str] = Field(default=None, description="URL submission")
    submission_type: Optional[str] = Field(default=None, description="How submitted")
    workflow_state: str = Field(default="unsubmitted", description="Current workflow state")
    score: Optional[float] = Field(default=None, ge=0.0, description="Raw score")
    grade: Optional[str] = Field(default=None, description="Display grade")
    grade_matches_current_submission: bool = Field(default=True, description="False if resubmitted since grading")
    grader_id: Optional[str] = Field(default=None, description="User ID of grader")
    graded_at: Optional[str] = Field(default=None, description="ISO 8601 when graded")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 when submitted")
    late: bool = Field(default=False, description="Submitted after due date")
    late_policy_status: Optional[str] = Field(default=None, description="Late/missing status")
    seconds_late_override: Optional[int] = Field(default=None, ge=0, description="Manual seconds-late override")
    excused: bool = Field(default=False, description="Assignment excused")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class SubmissionComment(BaseModel):
    """A comment on a submission by a grader or student."""
    comment_id: str = Field(..., pattern=r"^cmt_\d+$", description="Unique identifier with prefix 'cmt_'")
    submission_id: str = Field(..., description="Foreign key to Submission")
    author_id: str = Field(..., description="Foreign key to User (author)")
    comment: str = Field(..., max_length=65536, description="Comment text")
    attempt: Optional[int] = Field(default=None, ge=1, description="Which attempt this relates to")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    edited_at: Optional[str] = Field(default=None, description="ISO 8601 last edit timestamp")


class Rubric(BaseModel):
    """A scoring guide for evaluating submissions against criteria."""
    rubric_id: str = Field(..., pattern=r"^rub_\d+$", description="Unique identifier with prefix 'rub_'")
    course_id: str = Field(..., description="Foreign key to Course")
    title: str = Field(..., min_length=1, max_length=255, description="Rubric name")
    criteria: List[RubricCriterion] = Field(default=[], description="Assessment criteria")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class GradingPeriod(BaseModel):
    """Time-bounded grading window that isolates grade calculations."""
    period_id: str = Field(..., pattern=r"^grd_\d+$", description="Unique identifier with prefix 'grd_'")
    title: str = Field(..., min_length=1, max_length=255, description="Period title")
    start_date: str = Field(..., description="ISO 8601 date period starts")
    end_date: str = Field(..., description="ISO 8601 date period ends (after start_date)")
    weight: Optional[float] = Field(default=None, ge=0.0, le=100.0, description="Optional period weight")
    is_closed: bool = Field(default=False, description="Whether grades can be changed")


# ============================================================
# Main State Model
# ============================================================

class LearnHubState(BaseModel):
    """Top-level state model holding the complete LearnHub environment state."""
    current_time: str = Field(default="2024-09-15T12:00:00Z", description="Current simulated time (ISO 8601)")

    users: Dict[str, User] = Field(default_factory=dict, description="Users keyed by user_id")
    terms: Dict[str, Term] = Field(default_factory=dict, description="Terms keyed by term_id")
    courses: Dict[str, Course] = Field(default_factory=dict, description="Courses keyed by course_id")
    sections: Dict[str, Section] = Field(default_factory=dict, description="Sections keyed by section_id")
    enrollments: Dict[str, Enrollment] = Field(default_factory=dict, description="Enrollments keyed by enrollment_id")
    assignment_groups: Dict[str, AssignmentGroup] = Field(default_factory=dict, description="Assignment groups keyed by group_id")
    assignments: Dict[str, Assignment] = Field(default_factory=dict, description="Assignments keyed by assignment_id")
    overrides: Dict[str, AssignmentOverride] = Field(default_factory=dict, description="Overrides keyed by override_id")
    submissions: Dict[str, Submission] = Field(default_factory=dict, description="Submissions keyed by submission_id")
    comments: Dict[str, SubmissionComment] = Field(default_factory=dict, description="Comments keyed by comment_id")
    rubrics: Dict[str, Rubric] = Field(default_factory=dict, description="Rubrics keyed by rubric_id")
    grading_periods: Dict[str, GradingPeriod] = Field(default_factory=dict, description="Grading periods keyed by period_id")

    # ID counters
    user_counter: int = Field(default=0, ge=0, description="Counter for user ID generation")
    term_counter: int = Field(default=0, ge=0, description="Counter for term ID generation")
    course_counter: int = Field(default=0, ge=0, description="Counter for course ID generation")
    section_counter: int = Field(default=0, ge=0, description="Counter for section ID generation")
    enrollment_counter: int = Field(default=0, ge=0, description="Counter for enrollment ID generation")
    assignment_group_counter: int = Field(default=0, ge=0, description="Counter for assignment group ID generation")
    assignment_counter: int = Field(default=0, ge=0, description="Counter for assignment ID generation")
    override_counter: int = Field(default=0, ge=0, description="Counter for override ID generation")
    submission_counter: int = Field(default=0, ge=0, description="Counter for submission ID generation")
    comment_counter: int = Field(default=0, ge=0, description="Counter for comment ID generation")
    rubric_counter: int = Field(default=0, ge=0, description="Counter for rubric ID generation")
    grading_period_counter: int = Field(default=0, ge=0, description="Counter for grading period ID generation")


DATABASE_SCHEMA = [
    GradingSchemeEntry, RubricRating, RubricCriterion,
    User, Term, Course, Section, Enrollment, AssignmentGroup,
    Assignment, AssignmentOverride, Submission, SubmissionComment,
    Rubric, GradingPeriod, LearnHubState
]


# ============================================================
# Environment Class
# ============================================================

class LearnHub:
    """A Learning Management System (LMS) environment modeled on the Instructure Canvas REST API."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = LearnHubState(**config)

    # ----------------------------------------------------------
    # Helpers
    # ----------------------------------------------------------

    def _next_id(self, prefix: str, counter_attr: str) -> str:
        """Generate a deterministic sequential ID."""
        counter = getattr(self.config, counter_attr) + 1
        setattr(self.config, counter_attr, counter)
        return f"{prefix}{counter}"

    def _now(self) -> str:
        """Return the current simulated time."""
        return self.config.current_time

    def _paginate(self, items: list, page: int, per_page: int) -> list:
        """Return a paginated slice of items. Page is 1-indexed."""
        per_page = max(1, min(per_page, 100))
        page = max(1, page)
        start = (page - 1) * per_page
        return items[start:start + per_page]

    def _validate_email(self, email: str) -> bool:
        """Basic email format validation."""
        pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
        return bool(re.match(pattern, email))

    def _validate_timezone(self, tz: str) -> bool:
        """Check if timezone is a valid IANA timezone."""
        return tz in VALID_TIMEZONES

    def _validate_date_order(self, unlock_at: Optional[str], due_at: Optional[str], lock_at: Optional[str]) -> None:
        """Validate temporal ordering: unlock_at < due_at < lock_at."""
        if unlock_at is not None and due_at is not None:
            if unlock_at >= due_at:
                raise ValueError("InvalidDateOrder: unlock_at must be before due_at")
        if due_at is not None and lock_at is not None:
            if due_at >= lock_at:
                raise ValueError("InvalidDateOrder: due_at must be before lock_at")
        if unlock_at is not None and lock_at is not None:
            if unlock_at >= lock_at:
                raise ValueError("InvalidDateOrder: unlock_at must be before lock_at")

    def _get_user(self, user_id: str) -> User:
        """Get a user by ID or raise UserNotFound."""
        user = self.config.users.get(user_id)
        if user is None:
            raise ValueError(f"UserNotFound: No user found with ID '{user_id}'")
        return user

    def _get_term(self, term_id: str) -> Term:
        """Get a term by ID or raise TermNotFound."""
        term = self.config.terms.get(term_id)
        if term is None:
            raise ValueError(f"TermNotFound: No term found with ID '{term_id}'")
        return term

    def _get_course(self, course_id: str) -> Course:
        """Get a course by ID or raise CourseNotFound."""
        course = self.config.courses.get(course_id)
        if course is None:
            raise ValueError(f"CourseNotFound: No course found with ID '{course_id}'")
        return course

    def _get_section(self, section_id: str) -> Section:
        """Get a section by ID or raise SectionNotFound."""
        section = self.config.sections.get(section_id)
        if section is None:
            raise ValueError(f"SectionNotFound: No section found with ID '{section_id}'")
        return section

    def _get_enrollment(self, enrollment_id: str) -> Enrollment:
        """Get an enrollment by ID or raise EnrollmentNotFound."""
        enrollment = self.config.enrollments.get(enrollment_id)
        if enrollment is None:
            raise ValueError(f"EnrollmentNotFound: No enrollment found with ID '{enrollment_id}'")
        return enrollment

    def _get_group(self, group_id: str) -> AssignmentGroup:
        """Get an assignment group by ID or raise GroupNotFound."""
        group = self.config.assignment_groups.get(group_id)
        if group is None:
            raise ValueError(f"GroupNotFound: No assignment group found with ID '{group_id}'")
        return group

    def _get_assignment(self, assignment_id: str) -> Assignment:
        """Get an assignment by ID or raise AssignmentNotFound."""
        assignment = self.config.assignments.get(assignment_id)
        if assignment is None:
            raise ValueError(f"AssignmentNotFound: No assignment found with ID '{assignment_id}'")
        return assignment

    def _get_override(self, override_id: str) -> AssignmentOverride:
        """Get an override by ID or raise OverrideNotFound."""
        override = self.config.overrides.get(override_id)
        if override is None:
            raise ValueError(f"OverrideNotFound: No override found with ID '{override_id}'")
        return override

    def _get_submission(self, assignment_id: str, user_id: str) -> Submission:
        """Get a submission by assignment+user or raise SubmissionNotFound."""
        for sub in self.config.submissions.values():
            if sub.assignment_id == assignment_id and sub.user_id == user_id:
                return sub
        raise ValueError(f"SubmissionNotFound: No submission found for assignment '{assignment_id}' and user '{user_id}'")

    def _get_enrollments_for_course(self, course_id: str) -> List[Enrollment]:
        """Get all enrollments for a given course."""
        return [e for e in self.config.enrollments.values() if e.course_id == course_id]

    def _get_assignments_for_course(self, course_id: str) -> List[Assignment]:
        """Get all assignments for a given course."""
        return [a for a in self.config.assignments.values() if a.course_id == course_id]

    def _get_assignments_for_group(self, group_id: str) -> List[Assignment]:
        """Get all assignments for a given group."""
        return [a for a in self.config.assignments.values() if a.group_id == group_id]

    def _get_active_instructors(self, course_id: str) -> List[str]:
        """Get user IDs of active TeacherEnrollments and TaEnrollments in a course."""
        result = []
        for e in self.config.enrollments.values():
            if e.course_id == course_id and e.state == "active" and e.type in ("TeacherEnrollment", "TaEnrollment"):
                result.append(e.user_id)
        return result

    def _get_active_students(self, course_id: str) -> List[str]:
        """Get user IDs of active StudentEnrollments in a course."""
        result = []
        for e in self.config.enrollments.values():
            if e.course_id == course_id and e.state in ("active", "invited") and e.type == "StudentEnrollment":
                result.append(e.user_id)
        return result

    def _score_to_letter_grade(self, score_pct: float) -> str:
        """Convert a percentage score to a letter grade using the standard grading scheme."""
        for min_pct, max_pct, letter, _ in GRADING_SCHEME:
            if min_pct <= score_pct <= max_pct:
                return letter
        return "F"

    def _parse_posted_grade(self, posted_grade: str, grading_type: str, points_possible: float,
                              grading_scheme: Optional[List[tuple]] = None) -> tuple:
        """Parse a posted_grade string and return (score, grade_string) based on grading_type.

        Args:
            posted_grade: The grade value string.
            grading_type: The assignment's grading type.
            points_possible: Maximum points for the assignment.
            grading_scheme: Optional list of (min_pct, max_pct, letter, gpa_value) tuples.
                           If None for letter_grade, uses the module-level GRADING_SCHEME.

        Returns:
            Tuple of (score, grade_string).
        """
        scheme = grading_scheme if grading_scheme is not None else GRADING_SCHEME

        if grading_type == "points":
            try:
                score = float(posted_grade)
            except (ValueError, TypeError):
                raise ValueError(f"InvalidGrade: Cannot parse '{posted_grade}' as a numeric score for points grading")
            if score < 0:
                raise ValueError(f"InvalidGrade: Score cannot be negative")
            return score, str(score)
        elif grading_type == "percentage":
            if not posted_grade.endswith("%"):
                raise ValueError(f"InvalidGrade: Percentage grade must end with '%', got '{posted_grade}'")
            try:
                pct = float(posted_grade[:-1])
            except (ValueError, TypeError):
                raise ValueError(f"InvalidGrade: Cannot parse '{posted_grade}' as a percentage")
            score = (pct / 100.0) * points_possible
            return score, posted_grade
        elif grading_type == "letter_grade":
            valid_letters = [letter for _, _, letter, _ in scheme]
            if posted_grade not in valid_letters:
                raise ValueError(f"InvalidGrade: '{posted_grade}' is not a valid letter grade")
            for min_pct, max_pct, letter, _ in scheme:
                if letter == posted_grade:
                    score = (min_pct / 100.0) * points_possible
                    return score, posted_grade
            raise ValueError(f"InvalidGrade: Unknown letter grade '{posted_grade}'")
        elif grading_type in ("gpa_scale",):
            try:
                gpa_val = float(posted_grade)
            except (ValueError, TypeError):
                raise ValueError(f"InvalidGrade: Cannot parse '{posted_grade}' as a GPA value")
            for min_pct, max_pct, letter, gpa in scheme:
                if abs(gpa - gpa_val) < 0.01:
                    score = (min_pct / 100.0) * points_possible
                    return score, posted_grade
            raise ValueError(f"InvalidGrade: GPA value '{posted_grade}' not found in grading scheme")
        elif grading_type == "pass_fail":
            if posted_grade.lower() in ("pass", "complete"):
                return points_possible, "complete"
            elif posted_grade.lower() in ("fail", "incomplete"):
                return 0.0, "incomplete"
            else:
                raise ValueError(f"PassFailValueError: Invalid pass/fail value '{posted_grade}'. Use 'pass'/'complete' or 'fail'/'incomplete'")
        elif grading_type == "not_graded":
            raise ValueError(f"InvalidGrade: Cannot grade a 'not_graded' assignment")
        else:
            raise ValueError(f"InvalidGrade: Unknown grading type '{grading_type}'")

    def _submission_key(self, assignment_id: str, user_id: str) -> str:
        """Create a deterministic key for looking up submissions by assignment+user."""
        return f"{assignment_id}::{user_id}"

    # ----------------------------------------------------------
    # User Tools
    # ----------------------------------------------------------

    @tool
    def create_user(self, first_name: str, last_name: str, email: str,
                    timezone: str = "America/New_York", is_admin: bool = False) -> dict:
        """Creates a new user.

        Args:
            first_name: Given name, 1-100 characters.
            last_name: Family name, 1-100 characters.
            email: Email address, must be unique and valid format.
            timezone: IANA timezone string (default 'America/New_York').
            is_admin: Whether user has admin privileges (default false).

        Returns:
            The created User object as a dict.

        Raises:
            EmailAlreadyExists: A user with this email already exists.
            InvalidEmail: Email format is invalid.
            InvalidTimezone: Timezone is not a valid IANA timezone.
        """
        if not first_name or len(first_name) > 100:
            raise ValueError("Invalid first_name: must be 1-100 characters")
        if not last_name or len(last_name) > 100:
            raise ValueError("Invalid last_name: must be 1-100 characters")
        if not self._validate_email(email):
            raise ValueError(f"InvalidEmail: '{email}' is not a valid email address")
        if not self._validate_timezone(timezone):
            raise ValueError(f"InvalidTimezone: '{timezone}' is not a valid IANA timezone")

        # Check for duplicate email
        for user in self.config.users.values():
            if user.email == email:
                raise ValueError(f"EmailAlreadyExists: A user with email '{email}' already exists")

        user_id = self._next_id("usr_", "user_counter")
        user = User(
            user_id=user_id,
            first_name=first_name,
            last_name=last_name,
            email=email,
            timezone=timezone,
            is_admin=is_admin,
            created_at=self._now()
        )
        self.config.users[user_id] = user
        return user.model_dump()

    @tool
    def get_user(self, user_id: str) -> dict:
        """Returns user details by user_id.

        Args:
            user_id: User ID (prefix 'usr_').

        Returns:
            User object as dict.

        Raises:
            UserNotFound: No user found with the given ID.
        """
        user = self._get_user(user_id)
        return user.model_dump()

    @tool
    def list_users(self, page: int = 1, per_page: int = 20) -> list:
        """Paginated list of all users.

        Args:
            page: Page number (1-indexed, default 1).
            per_page: Items per page (max 100, default 20).

        Returns:
            List of User objects as dicts.
        """
        sorted_users = sorted(self.config.users.values(), key=lambda u: u.user_id)
        return [u.model_dump() for u in self._paginate(sorted_users, page, per_page)]

    # ----------------------------------------------------------
    # Term Tools
    # ----------------------------------------------------------

    @tool
    def create_term(self, name: str, start_at: str, end_at: str, enrollment_visibility: str = "open") -> dict:
        """Creates a new academic term.

        Args:
            name: Term name, must be unique.
            start_at: ISO 8601 datetime when the term starts.
            end_at: ISO 8601 datetime when the term ends (must be after start_at).
            enrollment_visibility: One of 'open', 'closed', 'future' (default 'open').

        Returns:
            The created Term object as a dict.

        Raises:
            TermNameAlreadyExists: A term with this name already exists.
            InvalidDateRange: end_at is not after start_at.
        """
        if not name or len(name) > 255:
            raise ValueError("Invalid name: must be 1-255 characters")

        if enrollment_visibility not in VALID_ENROLLMENT_VISIBILITY:
            raise ValueError(f"Invalid enrollment_visibility: '{enrollment_visibility}'. Must be one of {VALID_ENROLLMENT_VISIBILITY}")

        # Check for duplicate name
        for term in self.config.terms.values():
            if term.name == name:
                raise ValueError(f"TermNameAlreadyExists: A term with name '{name}' already exists")

        if end_at <= start_at:
            raise ValueError(f"InvalidDateRange: end_at '{end_at}' must be after start_at '{start_at}'")

        term_id = self._next_id("trm_", "term_counter")
        term = Term(
            term_id=term_id,
            name=name,
            start_at=start_at,
            end_at=end_at,
            enrollment_visibility=enrollment_visibility,
            created_at=self._now()
        )
        self.config.terms[term_id] = term
        return term.model_dump()

    @tool
    def get_term(self, term_id: str) -> dict:
        """Returns term details.

        Args:
            term_id: Term ID (prefix 'trm_').

        Returns:
            Term object as dict.

        Raises:
            TermNotFound: No term found with the given ID.
        """
        term = self._get_term(term_id)
        return term.model_dump()

    @tool
    def list_terms(self, page: int = 1, per_page: int = 20) -> list:
        """Paginated list of all terms.

        Args:
            page: Page number (default 1).
            per_page: Items per page, max 100 (default 20).

        Returns:
            List of Term objects as dicts.
        """
        sorted_terms = sorted(self.config.terms.values(), key=lambda t: t.term_id)
        return [t.model_dump() for t in self._paginate(sorted_terms, page, per_page)]

    # ----------------------------------------------------------
    # Course Tools
    # ----------------------------------------------------------

    @tool
    def create_course(self, course_code: str, name: str = "Unnamed Course",
                      term_id: Optional[str] = None,
                      start_at: Optional[str] = None, end_at: Optional[str] = None,
                      restrict_enrollments_to_course_dates: bool = False,
                      apply_assignment_group_weights: bool = False,
                      hide_final_grades: bool = False, public_syllabus: bool = False,
                      default_view: str = "feed", time_zone: Optional[str] = None) -> dict:
        """Creates a new course in 'unpublished' state.

        Args:
            course_code: Short code, unique per account, 1-100 chars.
            name: Course name, 1-255 chars (default 'Unnamed Course').
            term_id: Associated term ID (optional).
            start_at: ISO 8601 course start (optional).
            end_at: ISO 8601 course end (optional, must be after start_at).
            restrict_enrollments_to_course_dates: Enforce date range (default false).
            apply_assignment_group_weights: Use group weights (default false).
            hide_final_grades: Hide totals from students (default false).
            public_syllabus: Make syllabus public (default false).
            default_view: Home page default view (default 'feed').
            time_zone: Course-specific timezone (optional).

        Returns:
            The created Course object as a dict.

        Raises:
            TermNotFound: If term_id is provided but invalid.
            InvalidDateRange: If end_at is not after start_at.
        """
        if not course_code or len(course_code) > 100:
            raise ValueError("Invalid course_code: must be 1-100 characters")
        if len(name) > 255:
            raise ValueError("Invalid name: must be at most 255 characters")
        if default_view not in VALID_COURSE_DEFAULT_VIEWS:
            raise ValueError(f"Invalid default_view: '{default_view}'. Must be one of {VALID_COURSE_DEFAULT_VIEWS}")
        if time_zone is not None and not self._validate_timezone(time_zone):
            raise ValueError(f"InvalidTimezone: '{time_zone}' is not a valid IANA timezone")

        # Check course_code uniqueness (per account)
        for course in self.config.courses.values():
            if course.course_code == course_code and course.account_id == "default":
                raise ValueError(f"CourseCodeAlreadyExists: A course with code '{course_code}' already exists in this account")

        if term_id is not None:
            self._get_term(term_id)  # raises TermNotFound if invalid

        if start_at is not None and end_at is not None:
            if end_at <= start_at:
                raise ValueError(f"InvalidDateRange: end_at '{end_at}' must be after start_at '{start_at}'")

        course_id = self._next_id("crs_", "course_counter")
        course = Course(
            course_id=course_id,
            name=name,
            course_code=course_code,
            term_id=term_id,
            state="unpublished",
            start_at=start_at,
            end_at=end_at,
            restrict_enrollments_to_course_dates=restrict_enrollments_to_course_dates,
            apply_assignment_group_weights=apply_assignment_group_weights,
            hide_final_grades=hide_final_grades,
            public_syllabus=public_syllabus,
            default_view=default_view,
            time_zone=time_zone,
            account_id="default",
            created_at=self._now(),
            concluded_at=None
        )
        self.config.courses[course_id] = course
        return course.model_dump()

    @tool
    def get_course(self, course_id: str) -> dict:
        """Returns course details.

        Args:
            course_id: Course ID (prefix 'crs_').

        Returns:
            Course object as dict.

        Raises:
            CourseNotFound: No course found with the given ID.
        """
        course = self._get_course(course_id)
        return course.model_dump()

    @tool
    def update_course(self, course_id: str, event: Optional[str] = None,
                      name: Optional[str] = None,
                      start_at: Optional[str] = None, end_at: Optional[str] = None,
                      restrict_enrollments_to_course_dates: Optional[bool] = None,
                      apply_assignment_group_weights: Optional[bool] = None,
                      hide_final_grades: Optional[bool] = None,
                      public_syllabus: Optional[bool] = None,
                      default_view: Optional[str] = None,
                      time_zone: Optional[str] = None) -> dict:
        """Updates mutable course fields and/or triggers a lifecycle event.

        Args:
            course_id: Course ID.
            event: Lifecycle event: 'claim', 'offer', 'conclude', 'delete', 'undelete'.
            name: New course name (optional).
            start_at: New start date (optional).
            end_at: New end date (optional).
            restrict_enrollments_to_course_dates: Update enrollment date restriction (optional).
            apply_assignment_group_weights: Update group weight flag (optional).
            hide_final_grades: Update hide final grades (optional).
            public_syllabus: Update public syllabus (optional).
            default_view: Update default view (optional).
            time_zone: Update timezone (optional).

        Returns:
            Updated Course object as dict.

        Raises:
            CourseNotFound: No course found.
            InvalidTransition: Event not allowed from current state.
            GradedSubmissionsExist: Cannot unpublish when graded submissions exist.
        """
        course = self._get_course(course_id)

        # Pre-validate event (without mutating state) before applying field updates
        if event is not None:
            if event not in VALID_COURSE_EVENTS:
                raise ValueError(f"Invalid event: '{event}'. Must be one of {VALID_COURSE_EVENTS}")

            current_state = course.state

            if event == "claim":
                if current_state != "available":
                    raise ValueError(f"InvalidTransition: Cannot 'claim' a course in state '{current_state}'. Must be 'available'")
                assignments = self._get_assignments_for_course(course_id)
                for asn in assignments:
                    for sub in self.config.submissions.values():
                        if sub.assignment_id == asn.assignment_id and sub.workflow_state == "graded":
                            raise ValueError("GradedSubmissionsExist: Cannot unpublish course because some students have received graded submissions")

            elif event == "offer":
                if current_state != "unpublished":
                    raise ValueError(f"InvalidTransition: Cannot 'offer' a course in state '{current_state}'. Must be 'unpublished'")

            elif event == "conclude":
                if current_state != "available":
                    raise ValueError(f"InvalidTransition: Cannot 'conclude' a course in state '{current_state}'. Must be 'available'")
                active_enrollments = [e for e in self._get_enrollments_for_course(course_id)
                                      if e.state in ("active", "invited")]
                if active_enrollments:
                    raise ValueError(f"InvalidTransition: Cannot conclude course with {len(active_enrollments)} active/invited enrollment(s). Conclude or delete them first.")

            elif event == "delete":
                if current_state == "deleted":
                    raise ValueError(f"InvalidTransition: Course is already deleted")

            elif event == "undelete":
                if current_state not in ("deleted", "completed"):
                    raise ValueError(f"InvalidTransition: Cannot 'undelete' a course in state '{current_state}'")

        # Apply field updates
        if name is not None:
            if len(name) > 255:
                raise ValueError("Invalid name: must be at most 255 characters")
            course.name = name
        if start_at is not None:
            course.start_at = start_at
        if end_at is not None:
            course.end_at = end_at
        if restrict_enrollments_to_course_dates is not None:
            course.restrict_enrollments_to_course_dates = restrict_enrollments_to_course_dates
        if apply_assignment_group_weights is not None:
            course.apply_assignment_group_weights = apply_assignment_group_weights
        if hide_final_grades is not None:
            course.hide_final_grades = hide_final_grades
        if public_syllabus is not None:
            course.public_syllabus = public_syllabus
        if default_view is not None:
            if default_view not in VALID_COURSE_DEFAULT_VIEWS:
                raise ValueError(f"Invalid default_view: '{default_view}'")
            course.default_view = default_view
        if time_zone is not None:
            if not self._validate_timezone(time_zone):
                raise ValueError(f"InvalidTimezone: '{time_zone}'")
            course.time_zone = time_zone

        # Validate date ordering if both are now set
        if course.start_at is not None and course.end_at is not None:
            if course.end_at <= course.start_at:
                raise ValueError(f"InvalidDateRange: end_at must be after start_at")

        # Apply event state transitions
        if event is not None:
            if event == "claim":
                course.state = "unpublished"
            elif event == "offer":
                course.state = "available"
            elif event == "conclude":
                course.state = "completed"
                course.concluded_at = self._now()
            elif event == "delete":
                course.state = "deleted"
            elif event == "undelete":
                course.state = "available"

        return course.model_dump()

    @tool
    def list_courses(self, state: Optional[str] = None,
                     enrollment_type: Optional[str] = None,
                     term_id: Optional[str] = None,
                     page: int = 1, per_page: int = 20) -> list:
        """Paginated list of courses, optionally filtered.

        Args:
            state: Filter by course state (e.g., 'available').
            enrollment_type: Filter by enrollment type (e.g., 'TeacherEnrollment').
            term_id: Filter by term.
            page: Page number (default 1).
            per_page: Items per page, max 100 (default 20).

        Returns:
            List of Course objects as dicts.
        """
        result = list(self.config.courses.values())

        if state is not None:
            result = [c for c in result if c.state == state]
        if term_id is not None:
            result = [c for c in result if c.term_id == term_id]
        if enrollment_type is not None:
            # Filter courses where the current user (if we had one) has this enrollment type
            # Without a user context, this returns courses that have at least one enrollment of this type
            course_ids_with_type = set()
            for e in self.config.enrollments.values():
                if e.type == enrollment_type:
                    course_ids_with_type.add(e.course_id)
            result = [c for c in result if c.course_id in course_ids_with_type]

        result.sort(key=lambda c: c.course_id)
        return [c.model_dump() for c in self._paginate(result, page, per_page)]

    # ----------------------------------------------------------
    # Section Tools
    # ----------------------------------------------------------

    @tool
    def create_section(self, course_id: str, name: str,
                       start_at: Optional[str] = None, end_at: Optional[str] = None) -> dict:
        """Creates a new section within a course.

        Args:
            course_id: Parent course ID.
            name: Section name, 1-255 chars, unique within course.
            start_at: Section-specific start date (optional).
            end_at: Section-specific end date, must be after start_at (optional).

        Returns:
            The created Section object as a dict.

        Raises:
            CourseNotFound: Course does not exist.
            SectionNameAlreadyExists: Duplicate section name in course.
        """
        course = self._get_course(course_id)  # raises CourseNotFound if invalid
        if course.state == "deleted":
            raise ValueError(f"InvalidTransition: Cannot add section to a deleted course")

        if not name or len(name) > 255:
            raise ValueError("Invalid name: must be 1-255 characters")

        # Check uniqueness within the course
        for sec in self.config.sections.values():
            if sec.course_id == course_id and sec.name == name:
                raise ValueError(f"SectionNameAlreadyExists: A section named '{name}' already exists in this course")

        if start_at is not None and end_at is not None:
            if end_at <= start_at:
                raise ValueError(f"InvalidDateRange: end_at must be after start_at")

        section_id = self._next_id("sec_", "section_counter")
        section = Section(
            section_id=section_id,
            course_id=course_id,
            name=name,
            start_at=start_at,
            end_at=end_at,
            created_at=self._now()
        )
        self.config.sections[section_id] = section
        return section.model_dump()

    @tool
    def get_section(self, section_id: str) -> dict:
        """Returns section details.

        Args:
            section_id: Section ID (prefix 'sec_').

        Returns:
            Section object as dict.

        Raises:
            SectionNotFound: No section found with the given ID.
        """
        section = self._get_section(section_id)
        return section.model_dump()

    @tool
    def list_sections(self, course_id: str, page: int = 1, per_page: int = 20) -> list:
        """Lists all sections for a given course. Paginated.

        Args:
            course_id: Course ID to filter sections.
            page: Page number (default 1).
            per_page: Items per page, max 100 (default 20).

        Returns:
            List of Section objects as dicts.
        """
        sections = [s for s in self.config.sections.values() if s.course_id == course_id]
        sections.sort(key=lambda s: s.section_id)
        return [s.model_dump() for s in self._paginate(sections, page, per_page)]

    # ----------------------------------------------------------
    # Enrollment Tools
    # ----------------------------------------------------------

    @tool
    def enroll_user(self, course_id: str, user_id: str,
                    type: str = "StudentEnrollment",
                    section_id: Optional[str] = None,
                    enrollment_state: str = "invited",
                    limit_privileges_to_section: bool = False,
                    associated_user_id: Optional[str] = None,
                    start_at: Optional[str] = None,
                    end_at: Optional[str] = None) -> dict:
        """Creates an enrollment linking a user to a course.

        Args:
            course_id: Course ID.
            user_id: User ID to enroll.
            type: Enrollment role (default 'StudentEnrollment').
            section_id: Optional section ID.
            enrollment_state: Initial state: 'active', 'invited', 'inactive' (default 'invited').
            limit_privileges_to_section: Restrict to section (default false).
            associated_user_id: For ObserverEnrollment, the student being observed (optional).
            start_at: Enrollment-specific start date (optional).
            end_at: Enrollment-specific end date (optional).

        Returns:
            The created Enrollment object as a dict.

        Raises:
            CourseNotFound, UserNotFound, SectionNotFound, EnrollmentAlreadyExists,
            CourseDatesInactive, InvalidTransition, ObserverTargetNotFound, InvalidEnrollmentType.
        """
        course = self._get_course(course_id)
        user = self._get_user(user_id)

        # G32: Course in completed or deleted blocks new enrollments
        if course.state in ("completed", "deleted"):
            raise ValueError(f"InvalidTransition: Cannot enroll in a course with state '{course.state}'")

        if type not in VALID_ENROLLMENT_TYPES:
            raise ValueError(f"InvalidEnrollmentType: '{type}'. Must be one of {VALID_ENROLLMENT_TYPES}")

        if enrollment_state not in ("active", "invited", "inactive"):
            raise ValueError(f"Invalid enrollment_state: '{enrollment_state}'")

        # D1: active enrollment_state requires course to be available
        if enrollment_state == "active" and course.state != "available":
            raise ValueError(f"InvalidTransition: Cannot set enrollment_state='active' when course is in state '{course.state}'")

        if section_id is not None:
            section = self._get_section(section_id)
            if section.course_id != course_id:
                raise ValueError(f"SectionNotFound: Section '{section_id}' does not belong to course '{course_id}'")

        # G8: Check course date restrictions
        if enrollment_state == "active" and course.restrict_enrollments_to_course_dates:
            current_time = self._now()
            if course.start_at is not None and current_time < course.start_at:
                raise ValueError(f"CourseDatesInactive: Course start date '{course.start_at}' has not been reached")
            if course.end_at is not None and current_time > course.end_at:
                raise ValueError(f"CourseDatesInactive: Course end date '{course.end_at}' has passed")

        # G9: Check for duplicate enrollment (same type, same course-section)
        for e in self.config.enrollments.values():
            if e.user_id == user_id and e.course_id == course_id and e.type == type:
                if (e.section_id is None and section_id is None) or (e.section_id == section_id):
                    raise ValueError(f"EnrollmentAlreadyExists: User '{user_id}' already has a '{type}' enrollment in course '{course_id}'")

        # C5: At most one TeacherEnrollment per user per course-section pair
        if type == "TeacherEnrollment":
            for e in self.config.enrollments.values():
                if e.user_id == user_id and e.course_id == course_id and e.type == "TeacherEnrollment" and e.state not in ("deleted", "rejected"):
                    if (e.section_id is None and section_id is None) or (e.section_id == section_id):
                        raise ValueError(f"EnrollmentAlreadyExists: User '{user_id}' already has a TeacherEnrollment in this course-section")

        # ObserverEnrollment: validate associated_user_id
        if type == "ObserverEnrollment" and associated_user_id is not None:
            self._get_user(associated_user_id)  # raises UserNotFound
            # Check the target user is enrolled in the course
            target_enrolled = False
            for e in self.config.enrollments.values():
                if e.user_id == associated_user_id and e.course_id == course_id and e.state in ("active", "invited"):
                    target_enrolled = True
                    break
            if not target_enrolled:
                raise ValueError(f"ObserverTargetNotFound: Target user '{associated_user_id}' is not enrolled in course '{course_id}'")

        enrollment_id = self._next_id("enr_", "enrollment_counter")
        enrollment = Enrollment(
            enrollment_id=enrollment_id,
            user_id=user_id,
            course_id=course_id,
            section_id=section_id,
            type=type,
            state=enrollment_state,
            limit_privileges_to_section=limit_privileges_to_section,
            start_at=start_at,
            end_at=end_at,
            associated_user_id=associated_user_id,
            created_at=self._now()
        )
        self.config.enrollments[enrollment_id] = enrollment
        return enrollment.model_dump()

    @tool
    def get_enrollment(self, enrollment_id: str) -> dict:
        """Returns enrollment details.

        Args:
            enrollment_id: Enrollment ID (prefix 'enr_').

        Returns:
            Enrollment object as dict.

        Raises:
            EnrollmentNotFound: No enrollment found.
        """
        enrollment = self._get_enrollment(enrollment_id)
        return enrollment.model_dump()

    @tool
    def list_enrollments(self, course_id: Optional[str] = None,
                         user_id: Optional[str] = None,
                         section_id: Optional[str] = None,
                         type: Optional[str] = None,
                         state: Optional[List[str]] = None,
                         page: int = 1, per_page: int = 20) -> list:
        """Lists enrollments with optional filters.

        Args:
            course_id: Filter by course (optional).
            user_id: Filter by user (optional).
            section_id: Filter by section (optional).
            type: Filter by enrollment role (optional).
            state: Filter by state(s). If not provided, defaults to ['active', 'invited'].
            page: Page number (default 1).
            per_page: Items per page, max 100 (default 20).

        Returns:
            List of Enrollment objects as dicts.
        """
        result = list(self.config.enrollments.values())

        if course_id is not None:
            result = [e for e in result if e.course_id == course_id]
        if user_id is not None:
            result = [e for e in result if e.user_id == user_id]
        if section_id is not None:
            result = [e for e in result if e.section_id == section_id]
        if type is not None:
            result = [e for e in result if e.type == type]

        # G33: Default state filter
        if state is not None and len(state) > 0:
            result = [e for e in result if e.state in state]
        else:
            result = [e for e in result if e.state in ("active", "invited")]

        result.sort(key=lambda e: e.enrollment_id)
        return [e.model_dump() for e in self._paginate(result, page, per_page)]

    @tool
    def update_enrollment(self, enrollment_id: str, task: str) -> dict:
        """Updates an enrollment's state via a task.

        Args:
            enrollment_id: Enrollment ID.
            task: Action: 'conclude', 'delete', 'inactivate', 'deactivate', 'reactivate'.

        Returns:
            Updated Enrollment object as dict.

        Raises:
            EnrollmentNotFound, InvalidTransition, CannotReactivateConcluded.
        """
        enrollment = self._get_enrollment(enrollment_id)

        if task not in VALID_ENROLLMENT_TASKS:
            raise ValueError(f"Invalid task: '{task}'. Must be one of {VALID_ENROLLMENT_TASKS}")

        current_state = enrollment.state

        if task == "conclude":
            if current_state != "active":
                raise ValueError(f"InvalidTransition: Cannot conclude enrollment in state '{current_state}'. Must be 'active'")
            enrollment.state = "completed"

        elif task == "delete":
            if current_state == "deleted":
                raise ValueError(f"InvalidTransition: Enrollment is already deleted")
            enrollment.state = "deleted"

        elif task in ("inactivate", "deactivate"):
            if current_state != "active":
                raise ValueError(f"InvalidTransition: Cannot inactivate enrollment in state '{current_state}'. Must be 'active'")
            enrollment.state = "inactive"

        elif task == "reactivate":
            if current_state == "completed":
                raise ValueError("CannotReactivateConcluded: Cannot reactivate a concluded enrollment")
            if current_state != "inactive":
                raise ValueError(f"InvalidTransition: Cannot reactivate enrollment in state '{current_state}'. Must be 'inactive'")
            enrollment.state = "active"

        return enrollment.model_dump()

    @tool
    def accept_enrollment_invitation(self, enrollment_id: str) -> dict:
        """Transitions an enrollment from 'invited' to 'active'.

        Args:
            enrollment_id: Enrollment ID.

        Returns:
            Success confirmation dict.

        Raises:
            EnrollmentNotFound, InvalidState.
        """
        enrollment = self._get_enrollment(enrollment_id)

        # G10
        if enrollment.state != "invited":
            raise ValueError(f"InvalidState: Cannot accept enrollment in state '{enrollment.state}'. Must be 'invited'")

        enrollment.state = "active"
        return {"success": True, "enrollment_id": enrollment_id}

    @tool
    def reject_enrollment_invitation(self, enrollment_id: str) -> dict:
        """Transitions an enrollment from 'invited' to 'rejected'.

        Args:
            enrollment_id: Enrollment ID.

        Returns:
            Success confirmation dict.

        Raises:
            EnrollmentNotFound, InvalidState.
        """
        enrollment = self._get_enrollment(enrollment_id)

        if enrollment.state != "invited":
            raise ValueError(f"InvalidState: Cannot reject enrollment in state '{enrollment.state}'. Must be 'invited'")

        enrollment.state = "rejected"
        return {"success": True, "enrollment_id": enrollment_id}

    # ----------------------------------------------------------
    # AssignmentGroup Tools
    # ----------------------------------------------------------

    @tool
    def create_assignment_group(self, course_id: str, name: str,
                                position: Optional[int] = None,
                                group_weight: float = 0.0,
                                drop_lowest: int = 0, drop_highest: int = 0,
                                never_drop: Optional[List[str]] = None) -> dict:
        """Creates an assignment group within a course.

        Args:
            course_id: Parent course ID.
            name: Group name, 1-255 chars, unique per course.
            position: Display position (1+). Default is last+1.
            group_weight: Weight percentage (0.0-100.0, default 0).
            drop_lowest: Number of lowest scores to drop (default 0).
            drop_highest: Number of highest scores to drop (default 0).
            never_drop: List of assignment IDs that cannot be dropped (default []).

        Returns:
            The created AssignmentGroup object as a dict.

        Raises:
            CourseNotFound, GroupNameAlreadyExists.
        """
        course = self._get_course(course_id)

        if not name or len(name) > 255:
            raise ValueError("Invalid name: must be 1-255 characters")

        # Check unique name per course
        for g in self.config.assignment_groups.values():
            if g.course_id == course_id and g.name == name:
                raise ValueError(f"GroupNameAlreadyExists: A group named '{name}' already exists in this course")

        if group_weight < 0 or group_weight > 100:
            raise ValueError("group_weight must be between 0.0 and 100.0")
        if drop_lowest < 0:
            raise ValueError("drop_lowest must be >= 0")
        if drop_highest < 0:
            raise ValueError("drop_highest must be >= 0")

        never_drop = never_drop or []

        # Determine position
        if position is None:
            existing = [g for g in self.config.assignment_groups.values() if g.course_id == course_id]
            position = max([g.position for g in existing], default=0) + 1
        else:
            if position < 1:
                raise ValueError("position must be >= 1")

        group_id = self._next_id("grp_", "assignment_group_counter")
        group = AssignmentGroup(
            group_id=group_id,
            course_id=course_id,
            name=name,
            position=position,
            group_weight=group_weight,
            drop_lowest=drop_lowest,
            drop_highest=drop_highest,
            never_drop=never_drop,
            created_at=self._now()
        )
        self.config.assignment_groups[group_id] = group
        return group.model_dump()

    @tool
    def get_assignment_group(self, group_id: str) -> dict:
        """Returns an assignment group with its assignments list.

        Args:
            group_id: Assignment group ID (prefix 'grp_').

        Returns:
            AssignmentGroup object as dict with 'assignments' field.

        Raises:
            GroupNotFound: No group found.
        """
        group = self._get_group(group_id)
        result = group.model_dump()
        # Include assignments in this group
        assignments = self._get_assignments_for_group(group_id)
        assignments.sort(key=lambda a: a.position)
        result["assignments"] = [a.model_dump() for a in assignments]
        return result

    @tool
    def update_assignment_group(self, group_id: str,
                                name: Optional[str] = None,
                                position: Optional[int] = None,
                                group_weight: Optional[float] = None,
                                drop_lowest: Optional[int] = None,
                                drop_highest: Optional[int] = None,
                                never_drop: Optional[List[str]] = None) -> dict:
        """Updates assignment group fields.

        Args:
            group_id: Group ID.
            name: New name (optional).
            position: New position (optional).
            group_weight: New weight (optional).
            drop_lowest: New drop_lowest (optional).
            drop_highest: New drop_highest (optional).
            never_drop: New never_drop list (optional).

        Returns:
            Updated AssignmentGroup object as dict.

        Raises:
            GroupNotFound, InvalidDropRule.
        """
        group = self._get_group(group_id)

        if name is not None:
            if not name or len(name) > 255:
                raise ValueError("Invalid name: must be 1-255 characters")
            # Check uniqueness within course
            for g in self.config.assignment_groups.values():
                if g.group_id != group_id and g.course_id == group.course_id and g.name == name:
                    raise ValueError(f"GroupNameAlreadyExists: A group named '{name}' already exists in this course")
            group.name = name

        if position is not None:
            if position < 1:
                raise ValueError("position must be >= 1")
            group.position = position

        if group_weight is not None:
            if group_weight < 0 or group_weight > 100:
                raise ValueError("group_weight must be between 0.0 and 100.0")
            group.group_weight = group_weight

        new_drop_lowest = drop_lowest if drop_lowest is not None else group.drop_lowest
        new_drop_highest = drop_highest if drop_highest is not None else group.drop_highest
        new_never_drop = never_drop if never_drop is not None else group.never_drop

        # G12: Validate drop rules against scored assignments
        assignments = self._get_assignments_for_group(group_id)
        scored_count = 0
        for asn in assignments:
            for sub in self.config.submissions.values():
                if sub.assignment_id == asn.assignment_id and sub.score is not None and not sub.excused:
                    scored_count += 1
                    break

        required = new_drop_lowest + new_drop_highest + 1
        if required > 1 and scored_count < required:
            raise ValueError(
                f"InvalidDropRule: Need at least {required} scored assignments for drop rules "
                f"(drop_lowest={new_drop_lowest}, drop_highest={new_drop_highest}), "
                f"but only {scored_count} scored assignments exist"
            )

        group.drop_lowest = new_drop_lowest
        group.drop_highest = new_drop_highest
        group.never_drop = new_never_drop

        return group.model_dump()

    @tool
    def delete_assignment_group(self, group_id: str) -> dict:
        """Deletes the assignment group. Assignments in the group become orphaned.

        Args:
            group_id: Group ID to delete.

        Returns:
            Success confirmation dict.

        Raises:
            GroupNotFound.
        """
        group = self._get_group(group_id)

        # Orphan the assignments
        for asn in self.config.assignments.values():
            if asn.group_id == group_id:
                # We don't have a way to set group_id to null in the Assignment model easily
                # because group_id is required. Let's delete the assignment instead? No, the spec says
                # "All assignments in the group become orphaned (group reference set to null)."
                # Since our model requires group_id, we'll set it to a sentinel or handle differently.
                # Actually, we'll just delete the group but keep assignments pointing to it.
                # For practical purposes, the assignments still reference the deleted group.
                pass

        del self.config.assignment_groups[group_id]
        return {"success": True, "group_id": group_id}

    @tool
    def list_assignment_groups(self, course_id: str,
                               include: Optional[List[str]] = None,
                               page: int = 1, per_page: int = 20) -> list:
        """Lists assignment groups for a course.

        Args:
            course_id: Course ID.
            include: Optional list with 'assignments' to include assignment details.
            page: Page number (default 1).
            per_page: Items per page, max 100 (default 20).

        Returns:
            List of AssignmentGroup objects as dicts.
        """
        groups = [g for g in self.config.assignment_groups.values() if g.course_id == course_id]
        groups.sort(key=lambda g: g.position)

        result = []
        for g in self._paginate(groups, page, per_page):
            d = g.model_dump()
            if include and "assignments" in include:
                assignments = self._get_assignments_for_group(g.group_id)
                assignments.sort(key=lambda a: a.position)
                d["assignments"] = [a.model_dump() for a in assignments]
            result.append(d)
        return result

    # ----------------------------------------------------------
    # Assignment Tools
    # ----------------------------------------------------------

    @tool
    def create_assignment(self, course_id: str, group_id: str, name: str,
                          description: str = "",
                          points_possible: float = 100.0,
                          grading_type: str = "points",
                          submission_types: Optional[List[str]] = None,
                          allowed_extensions: Optional[List[str]] = None,
                          due_at: Optional[str] = None,
                          unlock_at: Optional[str] = None,
                          lock_at: Optional[str] = None,
                          published: bool = False,
                          allowed_attempts: int = -1,
                          only_visible_to_overrides: bool = False,
                          omit_from_final_grade: bool = False,
                          peer_reviews: bool = False,
                          automatic_peer_reviews: bool = False,
                          moderated_grading: bool = False,
                          grader_count: int = 2,
                          final_grader_id: Optional[str] = None,
                          anonymous_grading: bool = False) -> dict:
        """Creates an assignment within a course and assignment group.

        Args:
            course_id: Parent course ID.
            group_id: Parent assignment group ID.
            name: Assignment name, 1-255 chars.
            description: HTML description (default '').
            points_possible: Maximum points, >= 0 (default 100).
            grading_type: Grading strategy (default 'points').
            submission_types: Allowed submission methods (default ['online_text_entry']).
            allowed_extensions: File extensions if online_upload included (default []).
            due_at: Due date (optional).
            unlock_at: Unlock date (optional).
            lock_at: Lock date (optional).
            published: Whether visible to students (default false).
            allowed_attempts: Attempts allowed -1=unlimited, 1+ (default -1).
            only_visible_to_overrides: Differentiated assignment (default false).
            omit_from_final_grade: Exclude from grade calc (default false).
            peer_reviews: Enable peer reviews (default false).
            automatic_peer_reviews: Auto-assign peer reviews (default false).
            moderated_grading: Enable moderated grading (default false).
            grader_count: Number of provisional graders (default 2).
            final_grader_id: User ID of final grader (optional).
            anonymous_grading: Hide student identity (default false).

        Returns:
            The created Assignment object as a dict.

        Raises:
            CourseNotFound, GroupNotFound, InvalidDateOrder, InvalidGradingType,
            InvalidSubmissionType, ModeratedGradingConfigError, FinalGraderNotFound,
            InvalidExtension, NotPublishedIfOverrides.
        """
        course = self._get_course(course_id)
        group = self._get_group(group_id)

        if group.course_id != course_id:
            raise ValueError(f"GroupNotFound: Group '{group_id}' does not belong to course '{course_id}'")

        if not name or len(name) > 255:
            raise ValueError("Invalid name: must be 1-255 characters")
        if len(description) > 65536:
            raise ValueError("description must be at most 65536 characters")
        if grading_type not in VALID_GRADING_TYPES:
            raise ValueError(f"InvalidGradingType: '{grading_type}'. Must be one of {VALID_GRADING_TYPES}")
        if points_possible < 0:
            raise ValueError("points_possible must be >= 0")
        if grading_type != "not_graded" and points_possible == 0:
            raise ValueError("points_possible must be > 0 for non-not_graded assignments")

        # Validate submission_types
        sub_types = submission_types or ["online_text_entry"]
        for st in sub_types:
            if st not in VALID_SUBMISSION_TYPES:
                raise ValueError(f"InvalidSubmissionType: '{st}'. Must be one of {VALID_SUBMISSION_TYPES}")

        # G16: If online_upload, require allowed_extensions
        allowed_ext = allowed_extensions or []
        if "online_upload" in sub_types and not allowed_ext:
            raise ValueError(f"InvalidExtension: Must specify allowed_extensions when submission_types includes 'online_upload'")

        # Validate extensions
        for ext in allowed_ext:
            if ext.lower() not in VALID_FILE_EXTENSIONS:
                raise ValueError(f"InvalidExtension: '{ext}' is not a valid file extension")

        # G13: Validate temporal ordering
        self._validate_date_order(unlock_at, due_at, lock_at)

        # G15: anonymous_grading requires moderated_grading
        if anonymous_grading and not moderated_grading:
            raise ValueError("anonymous_grading requires moderated_grading to be true")

        # G14: Moderated grading config
        if moderated_grading:
            if grader_count < 1 or grader_count > 10:
                raise ValueError(f"ModeratedGradingConfigError: grader_count must be between 1 and 10")
            active_instructors = self._get_active_instructors(course_id)
            if grader_count > len(active_instructors) - 1:
                raise ValueError(
                    f"ModeratedGradingConfigError: grader_count ({grader_count}) exceeds "
                    f"active instructors - 1 ({len(active_instructors) - 1})"
                )
            if final_grader_id is not None:
                if final_grader_id not in active_instructors:
                    # Check if final_grader_id is a valid user with teacher enrollment
                    try:
                        self._get_user(final_grader_id)
                    except ValueError:
                        raise ValueError(f"FinalGraderNotFound: User '{final_grader_id}' not found")
                    # User exists but not an active instructor - this is a config error
                    raise ValueError(f"FinalGraderNotFound: Final grader '{final_grader_id}' is not an active instructor in this course")

        if allowed_attempts != -1 and allowed_attempts < 1:
            raise ValueError("allowed_attempts must be -1 (unlimited) or >= 1")

        # G31: Cannot publish if only_visible_to_overrides and no overrides exist
        if published and only_visible_to_overrides:
            raise ValueError("NotPublishedIfOverrides: Cannot publish an assignment with only_visible_to_overrides=true without first creating an override")

        # Determine position in group
        existing = self._get_assignments_for_group(group_id)
        position = max([a.position for a in existing], default=0) + 1

        assignment_id = self._next_id("asn_", "assignment_counter")
        assignment = Assignment(
            assignment_id=assignment_id,
            course_id=course_id,
            group_id=group_id,
            name=name,
            description=description,
            points_possible=points_possible,
            grading_type=grading_type,
            submission_types=sub_types,
            allowed_extensions=allowed_ext,
            due_at=due_at,
            unlock_at=unlock_at,
            lock_at=lock_at,
            published=published,
            position=position,
            allowed_attempts=allowed_attempts,
            only_visible_to_overrides=only_visible_to_overrides,
            omit_from_final_grade=omit_from_final_grade,
            peer_reviews=peer_reviews,
            automatic_peer_reviews=automatic_peer_reviews,
            moderated_grading=moderated_grading,
            grader_count=grader_count,
            final_grader_id=final_grader_id,
            anonymous_grading=anonymous_grading,
            created_at=self._now(),
            updated_at=self._now()
        )
        self.config.assignments[assignment_id] = assignment
        return assignment.model_dump()

    @tool
    def get_assignment(self, assignment_id: str) -> dict:
        """Returns assignment details.

        Args:
            assignment_id: Assignment ID (prefix 'asn_').

        Returns:
            Assignment object as dict.

        Raises:
            AssignmentNotFound.
        """
        assignment = self._get_assignment(assignment_id)
        return assignment.model_dump()

    @tool
    def update_assignment(self, assignment_id: str,
                          name: Optional[str] = None,
                          description: Optional[str] = None,
                          points_possible: Optional[float] = None,
                          grading_type: Optional[str] = None,
                          submission_types: Optional[List[str]] = None,
                          allowed_extensions: Optional[List[str]] = None,
                          due_at: Optional[str] = None,
                          unlock_at: Optional[str] = None,
                          lock_at: Optional[str] = None,
                          published: Optional[bool] = None,
                          allowed_attempts: Optional[int] = None,
                          only_visible_to_overrides: Optional[bool] = None,
                          omit_from_final_grade: Optional[bool] = None,
                          peer_reviews: Optional[bool] = None,
                          automatic_peer_reviews: Optional[bool] = None,
                          moderated_grading: Optional[bool] = None,
                          grader_count: Optional[int] = None,
                          final_grader_id: Optional[str] = None,
                          anonymous_grading: Optional[bool] = None) -> dict:
        """Updates mutable fields of an assignment.

        Args:
            assignment_id: Assignment ID.
            name: New assignment name (optional).
            description: New description (optional).
            points_possible: New points possible (optional).
            grading_type: New grading type (optional).
            submission_types: New submission types (optional; blocked if submissions exist).
            allowed_extensions: New allowed extensions (optional).
            due_at: New due date (optional).
            unlock_at: New unlock date (optional).
            lock_at: New lock date (optional).
            published: Publish or unpublish (optional).
            allowed_attempts: New attempt limit (optional).
            only_visible_to_overrides: Update differentiated assignment flag (optional).
            omit_from_final_grade: Update omit flag (optional).
            peer_reviews: Update peer reviews flag (optional).
            automatic_peer_reviews: Update auto peer reviews flag (optional).
            moderated_grading: Update moderated grading flag (optional).
            grader_count: New grader count (optional).
            final_grader_id: New final grader ID (optional).
            anonymous_grading: Update anonymous grading flag (optional).

        Returns:
            Updated Assignment object as dict.

        Raises:
            AssignmentNotFound, SubmissionsExistError, InvalidDateOrder, NoOverridesForVisibility.
        """
        assignment = self._get_assignment(assignment_id)

        if name is not None:
            if not name or len(name) > 255:
                raise ValueError("Invalid name: must be 1-255 characters")
            assignment.name = name
        if description is not None:
            if len(description) > 65536:
                raise ValueError("description too long")
            assignment.description = description
        if points_possible is not None:
            if points_possible < 0:
                raise ValueError("points_possible must be >= 0")
            assignment.points_possible = points_possible
        if grading_type is not None:
            if grading_type not in VALID_GRADING_TYPES:
                raise ValueError(f"InvalidGradingType: '{grading_type}'")
            assignment.grading_type = grading_type

        # G17: Cannot change submission_types if submissions exist
        if submission_types is not None:
            has_submissions = any(
                s.assignment_id == assignment_id
                for s in self.config.submissions.values()
            )
            if has_submissions:
                raise ValueError("SubmissionsExistError: Cannot change submission_types after submissions have been created")
            for st in submission_types:
                if st not in VALID_SUBMISSION_TYPES:
                    raise ValueError(f"InvalidSubmissionType: '{st}'")
            assignment.submission_types = submission_types

        if allowed_extensions is not None:
            for ext in allowed_extensions:
                if ext.lower() not in VALID_FILE_EXTENSIONS:
                    raise ValueError(f"InvalidExtension: '{ext}'")
            assignment.allowed_extensions = allowed_extensions

        # Track which date fields were explicitly provided (to distinguish between "set to null" and "keep")
        new_due_at = due_at if due_at is not None else assignment.due_at
        new_unlock_at = unlock_at if unlock_at is not None else assignment.unlock_at
        new_lock_at = lock_at if lock_at is not None else assignment.lock_at

        # Validate temporal ordering
        self._validate_date_order(new_unlock_at, new_due_at, new_lock_at)

        if due_at is not None:
            assignment.due_at = due_at
        if unlock_at is not None:
            assignment.unlock_at = unlock_at
        if lock_at is not None:
            assignment.lock_at = lock_at

        if allowed_attempts is not None:
            if allowed_attempts != -1 and allowed_attempts < 1:
                raise ValueError("allowed_attempts must be -1 or >= 1")
            assignment.allowed_attempts = allowed_attempts
        if only_visible_to_overrides is not None:
            assignment.only_visible_to_overrides = only_visible_to_overrides
        if omit_from_final_grade is not None:
            assignment.omit_from_final_grade = omit_from_final_grade
        if peer_reviews is not None:
            assignment.peer_reviews = peer_reviews
        if automatic_peer_reviews is not None:
            assignment.automatic_peer_reviews = automatic_peer_reviews
        if moderated_grading is not None:
            assignment.moderated_grading = moderated_grading
        if grader_count is not None:
            if grader_count < 1 or grader_count > 10:
                raise ValueError("grader_count must be between 1 and 10")
            assignment.grader_count = grader_count
        if final_grader_id is not None:
            assignment.final_grader_id = final_grader_id
        if anonymous_grading is not None:
            if anonymous_grading and not assignment.moderated_grading:
                raise ValueError("anonymous_grading requires moderated_grading to be true")
            assignment.anonymous_grading = anonymous_grading

        # Handle publish transition
        if published is not None:
            if published and assignment.only_visible_to_overrides:
                # G31: Check that at least one override exists
                has_override = any(
                    o.assignment_id == assignment_id
                    for o in self.config.overrides.values()
                )
                if not has_override:
                    raise ValueError("NoOverridesForVisibility: Cannot publish an assignment with only_visible_to_overrides=true without at least one override")
            assignment.published = published

        assignment.updated_at = self._now()
        return assignment.model_dump()

    @tool
    def delete_assignment(self, assignment_id: str) -> dict:
        """Deletes the assignment and all associated submissions and overrides.

        Args:
            assignment_id: Assignment ID to delete.

        Returns:
            Success confirmation dict.

        Raises:
            AssignmentNotFound.
        """
        assignment = self._get_assignment(assignment_id)

        # Delete associated submissions
        subs_to_delete = [sid for sid, s in self.config.submissions.items() if s.assignment_id == assignment_id]
        for sid in subs_to_delete:
            # Delete associated comments
            cmts_to_delete = [cid for cid, c in self.config.comments.items() if c.submission_id == sid]
            for cid in cmts_to_delete:
                del self.config.comments[cid]
            del self.config.submissions[sid]

        # Delete associated overrides
        ovrs_to_delete = [oid for oid, o in self.config.overrides.items() if o.assignment_id == assignment_id]
        for oid in ovrs_to_delete:
            del self.config.overrides[oid]

        del self.config.assignments[assignment_id]
        return {"success": True, "assignment_id": assignment_id}

    @tool
    def list_assignments(self, course_id: str,
                         group_id: Optional[str] = None,
                         search_term: Optional[str] = None,
                         bucket: Optional[str] = None,
                         page: int = 1, per_page: int = 20) -> list:
        """Lists assignments for a course with optional filters.

        Args:
            course_id: Course ID.
            group_id: Filter by group (optional).
            search_term: Search name/description (optional).
            bucket: Time bucket: 'past','overdue','undated','ungraded','unsubmitted','upcoming','future'.
            page: Page number (default 1).
            per_page: Items per page, max 100 (default 20).

        Returns:
            List of Assignment objects as dicts.
        """
        result = self._get_assignments_for_course(course_id)

        if group_id is not None:
            result = [a for a in result if a.group_id == group_id]

        if search_term is not None:
            search_lower = search_term.lower()
            result = [a for a in result if search_lower in a.name.lower() or search_lower in a.description.lower()]

        if bucket is not None:
            current_time = self._now()
            if bucket == "past":
                result = [a for a in result if a.due_at is not None and a.due_at < current_time]
            elif bucket == "overdue":
                result = [a for a in result if a.due_at is not None and a.due_at < current_time and a.published]
            elif bucket == "undated":
                result = [a for a in result if a.due_at is None]
            elif bucket == "ungraded":
                # Assignments with submissions but at least one not graded
                result = [a for a in result if any(
                    s.assignment_id == a.assignment_id and s.workflow_state != "graded"
                    for s in self.config.submissions.values()
                )]
            elif bucket == "unsubmitted":
                # Assignments with no submissions
                result = [a for a in result if not any(
                    s.assignment_id == a.assignment_id
                    for s in self.config.submissions.values()
                )]
            elif bucket == "upcoming":
                result = [a for a in result if a.due_at is not None and a.due_at > current_time]
            elif bucket == "future":
                result = [a for a in result if a.unlock_at is not None and a.unlock_at > current_time]
            else:
                raise ValueError(f"Invalid bucket: '{bucket}'. Must be one of {VALID_BUCKETS}")

        result.sort(key=lambda a: (a.position, a.assignment_id))
        return [a.model_dump() for a in self._paginate(result, page, per_page)]

    # ----------------------------------------------------------
    # AssignmentOverride Tools
    # ----------------------------------------------------------

    @tool
    def create_assignment_override(self, assignment_id: str,
                                   student_ids: Optional[List[str]] = None,
                                   group_id: Optional[str] = None,
                                   section_id: Optional[str] = None,
                                   title: Optional[str] = None,
                                   due_at: Optional[str] = None,
                                   unlock_at: Optional[str] = None,
                                   lock_at: Optional[str] = None) -> dict:
        """Creates an override for an assignment targeting specific students, a group, or a section.

        Args:
            assignment_id: Assignment ID.
            student_ids: List of user IDs for adhoc override (optional, mutually exclusive).
            group_id: Group ID target (optional, mutually exclusive).
            section_id: Section ID target (optional, mutually exclusive).
            title: Override title (required if student_ids set).
            due_at: Override due date (optional).
            unlock_at: Override unlock date (optional).
            lock_at: Override lock date (optional).

        Returns:
            The created AssignmentOverride object as a dict.

        Raises:
            AssignmentNotFound, InvalidTarget, DuplicateTarget, NotGroupAssignment, InvalidDateOrder.
        """
        assignment = self._get_assignment(assignment_id)

        # G29: Exactly one target type
        targets = sum(1 for t in [student_ids is not None, group_id is not None, section_id is not None] if t)
        if targets != 1:
            raise ValueError(f"InvalidTarget: Exactly one of student_ids, group_id, or section_id must be provided (got {targets})")

        # Validate temporal ordering
        self._validate_date_order(unlock_at, due_at, lock_at)

        if student_ids is not None:
            if not title:
                raise ValueError("InvalidTarget: title is required when student_ids is set")
            if len(student_ids) == 0:
                raise ValueError("InvalidTarget: student_ids must not be empty")

            # Validate each student has an active enrollment in the course
            for sid in student_ids:
                self._get_user(sid)  # raises UserNotFound
                has_enrollment = False
                for e in self.config.enrollments.values():
                    if e.user_id == sid and e.course_id == assignment.course_id and e.type == "StudentEnrollment" and e.state == "active":
                        has_enrollment = True
                        break
                if not has_enrollment:
                    raise ValueError(f"InvalidTarget: Student '{sid}' does not have an active StudentEnrollment in the course")

            # G30: No student can belong to more than one adhoc override per assignment
            for o in self.config.overrides.values():
                if o.assignment_id == assignment_id and o.student_ids is not None:
                    for sid in student_ids:
                        if sid in o.student_ids:
                            raise ValueError(f"DuplicateTarget: Student '{sid}' is already in an adhoc override for this assignment")

        if group_id is not None:
            # NotGroupAssignment: our model doesn't have group_category_id, so this always fails
            raise ValueError("NotGroupAssignment: Group overrides require the assignment to be a group assignment (group_category_id)")

        if section_id is not None:
            section = self._get_section(section_id)
            if section.course_id != assignment.course_id:
                raise ValueError(f"InvalidTarget: Section '{section_id}' does not belong to the assignment's course")
            # Check no existing override for this section on this assignment
            for o in self.config.overrides.values():
                if o.assignment_id == assignment_id and o.section_id == section_id:
                    raise ValueError(f"DuplicateTarget: Section '{section_id}' already has an override for this assignment")

        override_id = self._next_id("ovr_", "override_counter")
        override = AssignmentOverride(
            override_id=override_id,
            assignment_id=assignment_id,
            student_ids=student_ids,
            group_id=group_id,
            section_id=section_id,
            title=title,
            due_at=due_at,
            unlock_at=unlock_at,
            lock_at=lock_at,
            created_at=self._now()
        )
        self.config.overrides[override_id] = override
        return override.model_dump()

    @tool
    def get_assignment_override(self, override_id: str) -> dict:
        """Returns an assignment override.

        Args:
            override_id: Override ID (prefix 'ovr_').

        Returns:
            AssignmentOverride object as dict.

        Raises:
            OverrideNotFound.
        """
        override = self._get_override(override_id)
        return override.model_dump()

    @tool
    def update_assignment_override(self, override_id: str,
                                   due_at: Optional[str] = None,
                                   unlock_at: Optional[str] = None,
                                   lock_at: Optional[str] = None,
                                   title: Optional[str] = None) -> dict:
        """Updates an assignment override's dates.

        Args:
            override_id: Override ID.
            due_at: New due date (null to clear).
            unlock_at: New unlock date (null to clear).
            lock_at: New lock date (null to clear).
            title: New title (optional).

        Returns:
            Updated AssignmentOverride object as dict.

        Raises:
            OverrideNotFound, InvalidDateOrder.
        """
        override = self._get_override(override_id)

        # The spec says: "All previously overridden values must be supplied if they are to be retained.
        # Omitting a date removes that override."
        # This means we treat the parameters as the new values, not as partial updates.
        # If a parameter is None, we clear it.
        # If a parameter is provided (even as a string), we use it.

        # Per spec: all previously overridden values must be supplied to retain them.
        # Omitting a date (None) clears that override.

        self._validate_date_order(unlock_at, due_at, lock_at)

        override.due_at = due_at
        override.unlock_at = unlock_at
        override.lock_at = lock_at

        if title is not None:
            override.title = title

        return override.model_dump()

    @tool
    def delete_assignment_override(self, override_id: str) -> dict:
        """Deletes an assignment override.

        Args:
            override_id: Override ID to delete.

        Returns:
            Success confirmation dict.

        Raises:
            OverrideNotFound.
        """
        override = self._get_override(override_id)
        del self.config.overrides[override_id]
        return {"success": True, "override_id": override_id}

    @tool
    def list_assignment_overrides(self, assignment_id: str,
                                  page: int = 1, per_page: int = 20) -> list:
        """Lists all overrides for a given assignment. Paginated.

        Args:
            assignment_id: Assignment ID.
            page: Page number (default 1).
            per_page: Items per page, max 100 (default 20).

        Returns:
            List of AssignmentOverride objects as dicts.
        """
        result = [o for o in self.config.overrides.values() if o.assignment_id == assignment_id]
        result.sort(key=lambda o: o.override_id)
        return [o.model_dump() for o in self._paginate(result, page, per_page)]

    # ----------------------------------------------------------
    # Submission Tools
    # ----------------------------------------------------------

    @tool
    def submit_assignment(self, assignment_id: str, user_id: str,
                          submission_type: str,
                          body: Optional[str] = None,
                          url: Optional[str] = None,
                          file_ids: Optional[List[str]] = None) -> dict:
        """Creates or updates a submission for a student on an assignment.

        Args:
            assignment_id: Assignment ID.
            user_id: User ID (student).
            submission_type: How submitted (e.g., 'online_text_entry').
            body: Text content (optional).
            url: URL content (optional).
            file_ids: List of file IDs for upload (optional).

        Returns:
            The created/updated Submission object as a dict.

        Raises:
            AssignmentNotFound, NotEnrolled, AssignmentLocked, InvalidSubmissionType,
            AssignmentNotPublished, MaxAttemptsReached.
        """
        assignment = self._get_assignment(assignment_id)
        user = self._get_user(user_id)

        # G18: Must be published
        if not assignment.published:
            raise ValueError("AssignmentNotPublished: Cannot submit to an unpublished assignment")

        # G20: Validate submission type
        if submission_type not in assignment.submission_types:
            raise ValueError(f"InvalidSubmissionType: '{submission_type}' is not allowed. Allowed: {assignment.submission_types}")

        # Check enrollment: user must have active or invited StudentEnrollment in the course
        has_enrollment = False
        for e in self.config.enrollments.values():
            if e.user_id == user_id and e.course_id == assignment.course_id and e.type == "StudentEnrollment" and e.state in ("active", "invited"):
                has_enrollment = True
                break
        if not has_enrollment:
            raise ValueError(f"NotEnrolled: User '{user_id}' is not enrolled as a student in this course")

        # G19: Check lock/unlock dates
        current_time = self._now()
        if assignment.unlock_at is not None and current_time < assignment.unlock_at:
            raise ValueError(f"AssignmentLocked: Assignment is not yet available (unlocks at {assignment.unlock_at})")
        if assignment.lock_at is not None and current_time > assignment.lock_at:
            raise ValueError(f"AssignmentLocked: Assignment is no longer available (locked at {assignment.lock_at})")

        # Find existing submission or create new one
        existing_sub = None
        for s in self.config.submissions.values():
            if s.assignment_id == assignment_id and s.user_id == user_id:
                existing_sub = s
                break

        if existing_sub is not None:
            # G21: Check allowed_attempts
            if assignment.allowed_attempts != -1 and existing_sub.attempt >= assignment.allowed_attempts:
                raise ValueError(f"MaxAttemptsReached: Already reached maximum of {assignment.allowed_attempts} attempts")

            # Update existing submission
            attempt = existing_sub.attempt + 1
            # G22: Check if late
            is_late = False
            if assignment.due_at is not None and current_time > assignment.due_at:
                is_late = True

            # G23: If was graded, set grade_matches_current_submission=false
            grade_matches = existing_sub.grade_matches_current_submission
            if existing_sub.workflow_state == "graded":
                grade_matches = False

            existing_sub.attempt = attempt
            if body is not None:
                existing_sub.body = body
            if url is not None:
                existing_sub.url = url
            existing_sub.submission_type = submission_type
            existing_sub.workflow_state = "submitted"
            existing_sub.submitted_at = current_time
            existing_sub.late = is_late
            existing_sub.grade_matches_current_submission = grade_matches
            # Reset grading fields on resubmission
            existing_sub.score = None
            existing_sub.grade = None
            existing_sub.grader_id = None
            existing_sub.graded_at = None

            return existing_sub.model_dump()
        else:
            # Create new submission
            is_late = False
            if assignment.due_at is not None and current_time > assignment.due_at:
                is_late = True

            sub_id = self._next_id("sub_", "submission_counter")
            submission = Submission(
                submission_id=sub_id,
                assignment_id=assignment_id,
                user_id=user_id,
                attempt=1,
                body=body,
                url=url,
                submission_type=submission_type,
                workflow_state="submitted",
                submitted_at=current_time,
                late=is_late,
                created_at=current_time
            )
            self.config.submissions[sub_id] = submission
            return submission.model_dump()

    @tool
    def get_submission(self, assignment_id: str, user_id: str,
                       include: Optional[List[str]] = None) -> dict:
        """Returns submission details with optional include fields.

        Args:
            assignment_id: Assignment ID.
            user_id: User ID (student).
            include: Optional list: 'submission_history', 'submission_comments', 'rubric_assessment'.

        Returns:
            Submission object as dict with optional includes.

        Raises:
            SubmissionNotFound.
        """
        submission = self._get_submission(assignment_id, user_id)
        result = submission.model_dump()

        if include:
            if "submission_history" in include:
                # Return all submissions by this user for this assignment (we only have one per user)
                result["submission_history"] = [submission.model_dump()]

            if "submission_comments" in include:
                comments = [c for c in self.config.comments.values() if c.submission_id == submission.submission_id]
                comments.sort(key=lambda c: c.created_at)
                result["submission_comments"] = [c.model_dump() for c in comments]

            if "rubric_assessment" in include:
                # No rubric assessment data stored currently
                result["rubric_assessment"] = None

        return result

    @tool
    def list_submissions(self, assignment_id: str,
                         page: int = 1, per_page: int = 20,
                         include: Optional[List[str]] = None) -> list:
        """Lists all submissions for an assignment.

        Args:
            assignment_id: Assignment ID.
            page: Page number (default 1).
            per_page: Items per page, max 100 (default 20).
            include: Optional includes.

        Returns:
            List of Submission objects as dicts.
        """
        result = [s for s in self.config.submissions.values() if s.assignment_id == assignment_id]
        result.sort(key=lambda s: (s.user_id, s.attempt))
        return [s.model_dump() for s in self._paginate(result, page, per_page)]

    @tool
    def grade_submission(self, assignment_id: str, user_id: str,
                         posted_grade: str,
                         excuse: bool = False,
                         late_policy_status: Optional[str] = None,
                         seconds_late_override: Optional[int] = None,
                         rubric_assessment: Optional[dict] = None) -> dict:
        """Grades a student's submission.

        Args:
            assignment_id: Assignment ID.
            user_id: Student user ID.
            posted_grade: Grade value (points, percentage like '85%', letter like 'A-', or 'pass'/'fail').
            excuse: If true, excuse the submission (default false).
            late_policy_status: Optional: 'late', 'missing', 'extended', 'none'.
            seconds_late_override: Manual seconds late (optional).
            rubric_assessment: Rubric assessment JSON (optional).

        Returns:
            Updated Submission object as dict.

        Raises:
            SubmissionNotFound, InvalidGrade, NoGradingScheme, PassFailValueError, RubricMismatch.
        """
        submission = self._get_submission(assignment_id, user_id)
        assignment = self._get_assignment(assignment_id)
        course = self._get_course(assignment.course_id)

        if late_policy_status is not None and late_policy_status not in VALID_LATE_POLICY_STATUSES:
            raise ValueError(f"Invalid late_policy_status: '{late_policy_status}'")

        if excuse:
            submission.excused = True
            submission.score = None
            submission.grade = None
            submission.workflow_state = "graded"
            submission.grader_id = None  # could be set but excused
            submission.graded_at = self._now()
            if late_policy_status is not None:
                submission.late_policy_status = late_policy_status
            if seconds_late_override is not None:
                submission.seconds_late_override = seconds_late_override
            return submission.model_dump()

        # G24: Validate and parse the posted_grade
        if assignment.grading_type == "letter_grade":
            # G26: Check if grading scheme exists for the course
            if course.grading_scheme is None:
                raise ValueError("NoGradingScheme: No grading scheme is defined for this course")
            valid_letters = [entry.letter for entry in course.grading_scheme]
            if posted_grade not in valid_letters:
                raise ValueError(f"InvalidGrade: '{posted_grade}' is not a valid letter grade. Valid: {valid_letters}")

        elif assignment.grading_type == "pass_fail":
            if posted_grade.lower() not in ("pass", "complete", "fail", "incomplete"):
                raise ValueError(f"PassFailValueError: Invalid pass/fail value '{posted_grade}'. Use 'pass'/'complete' or 'fail'/'incomplete'")

        # Resolve grading scheme for _parse_posted_grade
        grading_scheme_list = None
        if course.grading_scheme is not None:
            grading_scheme_list = [(e.min_pct, e.max_pct, e.letter, e.gpa_value) for e in course.grading_scheme]
        elif assignment.grading_type == "letter_grade":
            # Use the module-level default scheme
            grading_scheme_list = GRADING_SCHEME
        if assignment.grading_type == "gpa_scale":
            grading_scheme_list = GRADING_SCHEME
        score, grade = self._parse_posted_grade(
            posted_grade, assignment.grading_type, assignment.points_possible,
            grading_scheme=grading_scheme_list
        )

        # G25: Pass/fail validation
        if assignment.grading_type == "pass_fail":
            if score not in (0, assignment.points_possible):
                raise ValueError(f"PassFailValueError: Score must be 0 or {assignment.points_possible} for pass/fail assignments")

        # Set grade_matches_current_submission based on attempt count
        grade_matches = True
        # If there are multiple submissions and the latest attempt differs from when it was last graded
        # We check: if the submission was previously graded and there's been a newer submission
        if submission.workflow_state == "submitted" and submission.attempt > 1:
            # Check if there was a previous grade
            grade_matches = False

        submission.score = score
        submission.grade = grade
        submission.workflow_state = "graded"
        submission.grade_matches_current_submission = grade_matches
        submission.graded_at = self._now()

        if late_policy_status is not None:
            submission.late_policy_status = late_policy_status
        if seconds_late_override is not None:
            submission.seconds_late_override = seconds_late_override

        # Handle rubric assessment validation
        if rubric_assessment is not None:
            # Basic validation: check that keys match something
            if not isinstance(rubric_assessment, dict):
                raise ValueError("RubricMismatch: rubric_assessment must be a dict")

        return submission.model_dump()

    @tool
    def add_submission_comment(self, assignment_id: str, user_id: str,
                               comment: str, attempt: Optional[int] = None) -> dict:
        """Adds a comment to a submission.

        Args:
            assignment_id: Assignment ID.
            user_id: Student user ID whose submission is commented.
            comment: Comment text, max 65536 chars.
            attempt: Optional attempt number this relates to.

        Returns:
            The created SubmissionComment object as a dict.

        Raises:
            SubmissionNotFound.
        """
        submission = self._get_submission(assignment_id, user_id)

        if not comment or len(comment) > 65536:
            raise ValueError("comment must be 1-65536 characters")

        cmt_id = self._next_id("cmt_", "comment_counter")
        sub_comment = SubmissionComment(
            comment_id=cmt_id,
            submission_id=submission.submission_id,
            author_id=user_id,  # In a real system this would be the logged-in user
            comment=comment,
            attempt=attempt,
            created_at=self._now()
        )
        self.config.comments[cmt_id] = sub_comment
        return sub_comment.model_dump()

    # ----------------------------------------------------------
    # Grading Tools
    # ----------------------------------------------------------

    @tool
    def compute_grades(self, course_id: str) -> dict:
        """Recalculates scores for all active student enrollments in a course.

        Args:
            course_id: Course ID to compute grades for.

        Returns:
            Summary dict with update counts.

        Raises:
            CourseNotFound.
        """
        course = self._get_course(course_id)
        assignments = self._get_assignments_for_course(course_id)
        groups = [g for g in self.config.assignment_groups.values() if g.course_id == course_id]

        # Get all active student enrollments
        student_enrollments = [
            e for e in self.config.enrollments.values()
            if e.course_id == course_id and e.type == "StudentEnrollment" and e.state == "active"
        ]

        # Filter to published assignments only (unpublished ones don't count)
        published_assignments = [a for a in assignments if a.published]

        updated_count = 0

        for enrollment in student_enrollments:
            user_id = enrollment.user_id

            # R2: For each published assignment with past due_at and no submission, create score=0, missing
            for asn in published_assignments:
                if asn.due_at is not None and asn.due_at < self._now():
                    # Check if submission exists
                    has_sub = any(
                        s.assignment_id == asn.assignment_id and s.user_id == user_id
                        for s in self.config.submissions.values()
                    )
                    if not has_sub:
                        # Create a missing submission
                        sub_id = self._next_id("sub_", "submission_counter")
                        missing_sub = Submission(
                            submission_id=sub_id,
                            assignment_id=asn.assignment_id,
                            user_id=user_id,
                            attempt=1,
                            workflow_state="graded",
                            score=0.0,
                            grade="0",
                            late_policy_status="missing",
                            submitted_at=self._now(),
                            created_at=self._now()
                        )
                        self.config.submissions[sub_id] = missing_sub

            # Now calculate scores per assignment group with drop rules
            total_earned = 0.0
            total_possible = 0.0
            weighted_sum = 0.0
            total_active_weight = 0.0

            for group in sorted(groups, key=lambda g: g.position):
                group_assignments = [a for a in published_assignments if a.group_id == group.group_id and not a.omit_from_final_grade]
                if not group_assignments:
                    continue

                # Collect scored submissions for this student in this group
                scored_data = []  # list of (assignment_id, score, points_possible)
                for asn in group_assignments:
                    for s in self.config.submissions.values():
                        if s.assignment_id == asn.assignment_id and s.user_id == user_id:
                            if s.excused:
                                continue  # Skip excused
                            if s.score is not None:
                                scored_data.append((asn.assignment_id, s.score, asn.points_possible))
                            break

                if not scored_data:
                    continue

                # Apply drop rules
                never_drop_set = set(group.never_drop)
                drop_lowest = group.drop_lowest
                drop_highest = group.drop_highest

                # G28: Need at least (drop_lowest + drop_highest + 1) scored assignments for drops to take effect
                if len(scored_data) >= drop_lowest + drop_highest + 1 and (drop_lowest > 0 or drop_highest > 0):
                    # Separate protected (never_drop) and droppable
                    protected = [(aid, sc, pp) for aid, sc, pp in scored_data if aid in never_drop_set]
                    droppable = [(aid, sc, pp) for aid, sc, pp in scored_data if aid not in never_drop_set]

                    # Sort droppable by score ascending
                    droppable_sorted = sorted(droppable, key=lambda x: x[1])

                    # Drop highest first (from the top)
                    if drop_highest > 0 and len(droppable_sorted) >= drop_highest:
                        drops_to_remove_highest = set()
                        # To drop highest, take from the top of the sorted list (highest scores at the end)
                        # Actually, we need to drop the highest scores. Since sorted is ascending,
                        # the highest are at the end.
                        for i in range(drop_highest):
                            if droppable_sorted:
                                # Remove the last (highest score)
                                drops_to_remove_highest.add(droppable_sorted[-1])
                                droppable_sorted = droppable_sorted[:-1]

                    # Drop lowest next
                    if drop_lowest > 0 and len(droppable_sorted) >= drop_lowest:
                        droppable_sorted = droppable_sorted[drop_lowest:]

                    # Combine protected and remaining droppable
                    final_scored = protected + droppable_sorted
                else:
                    final_scored = scored_data

                # Calculate group totals
                group_earned = sum(sc for _, sc, _ in final_scored)
                group_possible = sum(pp for _, _, pp in final_scored)

                if group_possible > 0:
                    total_earned += group_earned
                    total_possible += group_possible

                    if course.apply_assignment_group_weights and group.group_weight > 0:
                        group_pct = group_earned / group_possible
                        weighted_sum += group_pct * group.group_weight
                        total_active_weight += group.group_weight

            # Calculate final score
            if course.apply_assignment_group_weights and total_active_weight > 0:
                final_score = (weighted_sum / total_active_weight) * 100.0
            elif total_possible > 0:
                final_score = (total_earned / total_possible) * 100.0
            else:
                final_score = None

            # Update enrollment scores
            if final_score is not None:
                final_score = round(min(final_score, 100.0), 2)
                enrollment.current_score = final_score
                enrollment.current_grade = self._score_to_letter_grade(final_score)
                updated_count += 1

        return {
            "updated_count": updated_count,
            "course_id": course_id
        }

    @tool
    def get_grading_period_scores(self, course_id: str, user_id: str,
                                  grading_period_id: str) -> dict:
        """Returns scores scoped to a specific grading period.

        Args:
            course_id: Course ID.
            user_id: User ID (student).
            grading_period_id: Grading period ID.

        Returns:
            Score summary for the user in that period.

        Raises:
            GradingPeriodNotFound.
        """
        period = self.config.grading_periods.get(grading_period_id)
        if period is None:
            raise ValueError(f"GradingPeriodNotFound: No grading period found with ID '{grading_period_id}'")

        course = self._get_course(course_id)
        user = self._get_user(user_id)

        # Find assignments whose due_at falls within this period's date range
        assignments_in_period = []
        for asn in self._get_assignments_for_course(course_id):
            if asn.due_at is not None and period.start_date <= asn.due_at <= period.end_date + "T23:59:59Z":
                assignments_in_period.append(asn)

        # Calculate scores
        total_earned = 0.0
        total_possible = 0.0
        scored_count = 0

        for asn in assignments_in_period:
            for s in self.config.submissions.values():
                if s.assignment_id == asn.assignment_id and s.user_id == user_id:
                    if s.excused:
                        continue
                    if s.score is not None:
                        total_earned += s.score
                        total_possible += asn.points_possible
                        scored_count += 1
                    break

        score_pct = (total_earned / total_possible * 100.0) if total_possible > 0 else None
        letter_grade = self._score_to_letter_grade(score_pct) if score_pct is not None else None

        return {
            "course_id": course_id,
            "user_id": user_id,
            "grading_period_id": grading_period_id,
            "period_title": period.title,
            "total_earned": round(total_earned, 2),
            "total_possible": round(total_possible, 2),
            "score_percentage": round(score_pct, 2) if score_pct is not None else None,
            "letter_grade": letter_grade,
            "scored_assignments": scored_count,
            "total_assignments": len(assignments_in_period)
        }


TOOL_CLASS = LearnHub
