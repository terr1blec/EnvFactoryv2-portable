from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
import re
import copy
from datetime import datetime

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class User(BaseModel):
    """A system user (student, teacher, admin, etc.)."""
    user_id: str = Field(default="", description="Unique identifier, auto-generated prefix usr_")
    first_name: str = Field(default="", min_length=1, max_length=100, description="Given name, 1-100 chars")
    last_name: str = Field(default="", min_length=1, max_length=100, description="Family name, 1-100 chars")
    email: str = Field(default="", description="Unique email address, used as login")
    timezone: str = Field(default="America/New_York", description="Valid IANA timezone, default America/New_York")
    is_admin: bool = Field(default=False, description="Admin privileges flag, default false")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class Term(BaseModel):
    """An academic term (semester, quarter, etc.)."""
    term_id: str = Field(default="", description="Unique identifier, prefix trm_")
    name: str = Field(default="", min_length=1, max_length=255, description="Term name, unique, 1-255 chars")
    start_at: str = Field(default="", description="ISO 8601 datetime, term start")
    end_at: str = Field(default="", description="ISO 8601 datetime, after start_at")
    enrollment_visibility: str = Field(default="open", description="open/closed/future, default open")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class Course(BaseModel):
    """A course within the LMS."""
    course_id: str = Field(default="", description="Unique identifier, prefix crs_")
    name: str = Field(default="Unnamed Course", max_length=255, description="Course name, 1-255 chars, default Unnamed Course")
    course_code: str = Field(default="", min_length=1, max_length=100, description="Short code, unique per account, 1-100 chars")
    term_id: Optional[str] = Field(default=None, description="FK to Term, nullable")
    state: str = Field(default="unpublished", description="unpublished/available/completed/deleted, default unpublished")
    start_at: Optional[str] = Field(default=None, description="ISO 8601, nullable")
    end_at: Optional[str] = Field(default=None, description="ISO 8601, after start_at, nullable")
    restrict_enrollments_to_course_dates: bool = Field(default=False, description="Whether enrollments respect course dates, default false")
    apply_assignment_group_weights: bool = Field(default=False, description="Enable weighted grades, default false")
    hide_final_grades: bool = Field(default=False, description="Hide totals from students, default false")
    public_syllabus: bool = Field(default=False, description="Make syllabus public, default false")
    default_view: str = Field(default="feed", description="feed/modules/syllabus/assignments, default feed")
    time_zone: Optional[str] = Field(default=None, description="IANA timezone, nullable")
    account_id: str = Field(default="default", description="Owning account, default default")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")
    concluded_at: Optional[str] = Field(default=None, description="ISO 8601, nullable")


class Section(BaseModel):
    """A section within a course."""
    section_id: str = Field(default="", description="Unique identifier, prefix sec_")
    course_id: str = Field(default="", description="FK to Course")
    name: str = Field(default="", min_length=1, max_length=255, description="Section name, unique within course, 1-255 chars")
    start_at: Optional[str] = Field(default=None, description="ISO 8601, nullable")
    end_at: Optional[str] = Field(default=None, description="ISO 8601, nullable")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class Enrollment(BaseModel):
    """A user's enrollment in a course with a role."""
    enrollment_id: str = Field(default="", description="Unique identifier, prefix enr_")
    user_id: str = Field(default="", description="FK to User")
    course_id: str = Field(default="", description="FK to Course")
    section_id: Optional[str] = Field(default=None, description="FK to Section, nullable")
    type: str = Field(default="StudentEnrollment", description="StudentEnrollment/TeacherEnrollment/TaEnrollment/ObserverEnrollment/DesignerEnrollment, default StudentEnrollment")
    state: str = Field(default="invited", description="invited/active/rejected/completed/inactive/deleted, default invited")
    limit_privileges_to_section: bool = Field(default=False, description="Restrict to own section, default false")
    start_at: Optional[str] = Field(default=None, description="ISO 8601, nullable")
    end_at: Optional[str] = Field(default=None, description="ISO 8601, nullable")
    associated_user_id: Optional[str] = Field(default=None, description="For Observer, FK to User, nullable")
    current_score: Optional[float] = Field(default=None, ge=0, le=100, description="Computed current score, 0-100")
    current_grade: Optional[str] = Field(default=None, description="Letter grade from grading scheme")
    final_score: Optional[float] = Field(default=None, description="Computed final score")
    final_grade: Optional[str] = Field(default=None, description="Final letter grade")
    last_activity_at: Optional[str] = Field(default=None, description="ISO 8601, auto")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class AssignmentGroup(BaseModel):
    """A group of assignments within a course."""
    group_id: str = Field(default="", description="Unique identifier, prefix grp_")
    course_id: str = Field(default="", description="FK to Course")
    name: str = Field(default="", min_length=1, max_length=255, description="Group name, unique per course, 1-255 chars")
    position: int = Field(default=1, ge=1, description="Display ordering, 1+")
    group_weight: float = Field(default=0, ge=0, le=100, description="Weight percentage, 0-100, default 0")
    drop_lowest: int = Field(default=0, ge=0, description="Number of lowest scores to drop, default 0")
    drop_highest: int = Field(default=0, ge=0, description="Number of highest scores to drop, default 0")
    never_drop: List[str] = Field(default=[], description="List of assignment IDs never to drop, default []")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class Assignment(BaseModel):
    """A graded activity within a course."""
    assignment_id: str = Field(default="", description="Unique identifier, prefix asn_")
    course_id: str = Field(default="", description="FK to Course")
    group_id: Optional[str] = Field(default=None, description="FK to AssignmentGroup")
    name: str = Field(default="", min_length=1, max_length=255, description="Assignment name, 1-255 chars")
    description: str = Field(default="", max_length=65536, description="HTML description, max 65536 chars, default empty")
    points_possible: float = Field(default=100, ge=0, description="Maximum points")
    grading_type: str = Field(default="points", description="points/percentage/letter_grade/gpa_scale/pass_fail/not_graded, default points")
    submission_types: List[str] = Field(default=["online_text_entry"], description="Allowed submission types, default [online_text_entry]")
    allowed_extensions: List[str] = Field(default=[], description="File extensions for online_upload, default []")
    due_at: Optional[str] = Field(default=None, description="ISO 8601 due date, nullable")
    unlock_at: Optional[str] = Field(default=None, description="ISO 8601 unlock date, nullable")
    lock_at: Optional[str] = Field(default=None, description="ISO 8601 lock date, after due_at, nullable")
    published: bool = Field(default=False, description="Whether visible to students, default false")
    position: int = Field(default=1, ge=1, description="Order within group, 1+")
    allowed_attempts: int = Field(default=-1, description="-1 unlimited or 1+, default -1")
    only_visible_to_overrides: bool = Field(default=False, description="Use differentiated assignments, default false")
    omit_from_final_grade: bool = Field(default=False, description="Exclude from grade calculation, default false")
    peer_reviews: bool = Field(default=False, description="Enable peer reviews, default false")
    automatic_peer_reviews: bool = Field(default=False, description="Auto-assign peer reviews, default false")
    moderated_grading: bool = Field(default=False, description="Enable moderated grading, default false")
    grader_count: int = Field(default=2, ge=1, le=10, description="Number of provisional graders, 1-10, default 2")
    final_grader_id: Optional[str] = Field(default=None, description="FK to User, required if moderated, nullable")
    anonymous_grading: bool = Field(default=False, description="Hide student identity from graders, default false")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")
    updated_at: str = Field(default="", description="ISO 8601 last update timestamp")


class AssignmentOverride(BaseModel):
    """Per-student or per-section override of assignment dates."""
    override_id: str = Field(default="", description="Unique identifier, prefix ovr_")
    assignment_id: str = Field(default="", description="FK to Assignment")
    student_ids: Optional[List[str]] = Field(default=None, description="List of User IDs for adhoc")
    group_id: Optional[str] = Field(default=None, description="FK to group set, nullable")
    section_id: Optional[str] = Field(default=None, description="FK to Section, nullable")
    title: Optional[str] = Field(default=None, min_length=1, max_length=255, description="Override title, required if student_ids set, 1-255 chars")
    due_at: Optional[str] = Field(default=None, description="Overridden due date, nullable")
    unlock_at: Optional[str] = Field(default=None, description="Overridden unlock date, nullable")
    lock_at: Optional[str] = Field(default=None, description="Overridden lock date, nullable")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class Submission(BaseModel):
    """A student's submission for an assignment."""
    submission_id: str = Field(default="", description="Unique identifier, prefix sub_")
    assignment_id: str = Field(default="", description="FK to Assignment")
    user_id: str = Field(default="", description="FK to User (student)")
    attempt: int = Field(default=1, ge=1, description="Attempt number, 1+, default 1")
    body: Optional[str] = Field(default=None, max_length=65536, description="Text submission content, max 65536 chars")
    url: Optional[str] = Field(default=None, description="URL submission")
    submission_type: Optional[str] = Field(default=None, description="online_text_entry/online_url/online_upload/media_recording/student_annotation")
    workflow_state: str = Field(default="unsubmitted", description="unsubmitted/submitted/graded/pending_review, default unsubmitted")
    score: Optional[float] = Field(default=None, ge=0, description="Raw score, 0 to points_possible, nullable")
    grade: Optional[str] = Field(default=None, description="Display grade (letter/percentage)")
    grade_matches_current_submission: bool = Field(default=True, description="False if resubmitted since grading, default true")
    grader_id: Optional[str] = Field(default=None, description="FK to User, nullable")
    graded_at: Optional[str] = Field(default=None, description="ISO 8601, nullable")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601, nullable")
    late: bool = Field(default=False, description="Submitted after due date, default false")
    late_policy_status: Optional[str] = Field(default=None, description="late/missing/extended/none/null")
    seconds_late_override: Optional[int] = Field(default=None, description="Manual seconds-late override")
    excused: bool = Field(default=False, description="Assignment excused, default false")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class SubmissionComment(BaseModel):
    """A comment on a submission."""
    comment_id: str = Field(default="", description="Unique identifier, prefix cmt_")
    submission_id: str = Field(default="", description="FK to Submission")
    author_id: str = Field(default="", description="FK to User")
    comment: str = Field(default="", max_length=65536, description="Comment text, max 65536 chars")
    attempt: Optional[int] = Field(default=None, ge=1, description="Related attempt number, nullable")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")
    edited_at: Optional[str] = Field(default=None, description="ISO 8601 last edit timestamp, nullable")


class Rubric(BaseModel):
    """A grading rubric associated with a course."""
    rubric_id: str = Field(default="", description="Unique identifier, prefix rub_")
    course_id: str = Field(default="", description="FK to Course")
    title: str = Field(default="", min_length=1, max_length=255, description="Rubric name, 1-255 chars")
    criteria: List[dict] = Field(default=[], description="JSON list of criteria objects with id, description, points, ratings[]")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class GradingPeriod(BaseModel):
    """A grading period within a course."""
    period_id: str = Field(default="", description="Unique identifier, prefix grd_")
    course_id: str = Field(default="", description="FK to Course")
    title: str = Field(default="", min_length=1, max_length=255, description="Period name, 1-255 chars")
    start_date: str = Field(default="", description="ISO 8601 date")
    end_date: str = Field(default="", description="ISO 8601 date, after start_date")
    weight: Optional[float] = Field(default=None, ge=0, le=100, description="Optional period weight, 0-100")
    is_closed: bool = Field(default=False, description="Whether grades can be changed, default false")


class ProvisionalGrade(BaseModel):
    """A provisional grade for a moderated assignment."""
    grade_id: str = Field(default="", description="Unique identifier, prefix pgr_")
    assignment_id: str = Field(default="", description="FK to Assignment")
    user_id: str = Field(default="", description="FK to User (student)")
    grader_id: str = Field(default="", description="FK to User (grader)")
    score: Optional[float] = Field(default=None, ge=0, description="Provisional score for the student")
    grade: Optional[str] = Field(default=None, description="Provisional grade display string")
    graded_at: str = Field(default="", description="ISO 8601 timestamp when graded")
    final: bool = Field(default=False, description="Whether this grade has been selected as final by the final grader")
    created_at: str = Field(default="", description="ISO 8601 creation timestamp")


class LearnHubScenario(BaseModel):
    """Top-level scenario model holding the full LMS state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string")
    users: Dict[str, User] = Field(default={}, description="Users keyed by user_id")
    terms: Dict[str, Term] = Field(default={}, description="Terms keyed by term_id")
    courses: Dict[str, Course] = Field(default={}, description="Courses keyed by course_id")
    sections: Dict[str, Section] = Field(default={}, description="Sections keyed by section_id")
    enrollments: Dict[str, Enrollment] = Field(default={}, description="Enrollments keyed by enrollment_id")
    assignment_groups: Dict[str, AssignmentGroup] = Field(default={}, description="Assignment groups keyed by group_id")
    assignments: Dict[str, Assignment] = Field(default={}, description="Assignments keyed by assignment_id")
    assignment_overrides: Dict[str, AssignmentOverride] = Field(default={}, description="Assignment overrides keyed by override_id")
    submissions: Dict[str, Submission] = Field(default={}, description="Submissions keyed by submission_id")
    submission_comments: Dict[str, SubmissionComment] = Field(default={}, description="Submission comments keyed by comment_id")
    rubrics: Dict[str, Rubric] = Field(default={}, description="Rubrics keyed by rubric_id")
    grading_periods: Dict[str, GradingPeriod] = Field(default={}, description="Grading periods keyed by period_id")
    provisional_grades: Dict[str, ProvisionalGrade] = Field(default={}, description="Provisional grades keyed by grade_id")


DATABASE_SCHEMA = [
    User, Term, Course, Section, Enrollment, AssignmentGroup,
    Assignment, AssignmentOverride, Submission, SubmissionComment,
    Rubric, GradingPeriod, ProvisionalGrade, LearnHubScenario
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

def _generate_id(prefix: str, existing: Dict[str, Any]) -> str:
    """Generate a unique ID with the given prefix."""
    i = 1
    while f"{prefix}{i}" in existing:
        i += 1
    return f"{prefix}{i}"


def _parse_iso(dt_str: Optional[str]) -> Optional[datetime]:
    """Parse an ISO 8601 string to datetime, or None."""
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _now_str() -> str:
    """Return current_time placeholder. Will be overridden by config."""
    return "2024-01-01T00:00:00Z"


class LearnHub:
    """Learning Management System modeled on Instructure Canvas REST API."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = LearnHubScenario(**config)

    # -----------------------------------------------------------------------
    # Private helpers
    # -----------------------------------------------------------------------

    def _now(self) -> Optional[datetime]:
        return _parse_iso(self.config.current_time)

    def _ts(self) -> str:
        return self.config.current_time

    def _get_course(self, course_id: str) -> Course:
        if course_id not in self.config.courses:
            raise ValueError(f"Course not found: {course_id}")
        return self.config.courses[course_id]

    def _get_user(self, user_id: str) -> User:
        if user_id not in self.config.users:
            raise ValueError(f"User not found: {user_id}")
        return self.config.users[user_id]

    def _get_section(self, section_id: str) -> Section:
        if section_id not in self.config.sections:
            raise ValueError(f"Section not found: {section_id}")
        return self.config.sections[section_id]

    def _get_assignment(self, assignment_id: str) -> Assignment:
        if assignment_id not in self.config.assignments:
            raise ValueError(f"Assignment not found: {assignment_id}")
        return self.config.assignments[assignment_id]

    def _get_enrollment(self, enrollment_id: str) -> Enrollment:
        if enrollment_id not in self.config.enrollments:
            raise ValueError(f"Enrollment not found: {enrollment_id}")
        enrollment = self.config.enrollments[enrollment_id]
        # Auto-conclude expired enrollments for the relevant course
        self._auto_conclude_expired_enrollments(enrollment.course_id)
        return self.config.enrollments[enrollment_id]

    def _get_assignment_group(self, group_id: str) -> AssignmentGroup:
        if group_id not in self.config.assignment_groups:
            raise ValueError(f"Assignment group not found: {group_id}")
        return self.config.assignment_groups[group_id]

    def _get_override(self, override_id: str) -> AssignmentOverride:
        if override_id not in self.config.assignment_overrides:
            raise ValueError(f"Assignment override not found: {override_id}")
        return self.config.assignment_overrides[override_id]

    def _get_grading_period(self, period_id: str) -> GradingPeriod:
        if period_id not in self.config.grading_periods:
            raise ValueError(f"Grading period not found: {period_id}")
        return self.config.grading_periods[period_id]

    def _get_provisional_grade(self, grade_id: str) -> ProvisionalGrade:
        if grade_id not in self.config.provisional_grades:
            raise ValueError(f"Provisional grade not found: {grade_id}")
        return self.config.provisional_grades[grade_id]

    def _active_teacher_enrollments_for_course(self, course_id: str) -> List[Enrollment]:
        """Return active teacher/TA enrollments for a course."""
        result = []
        for enr in self.config.enrollments.values():
            if enr.course_id == course_id and enr.state == "active":
                if enr.type in ("TeacherEnrollment", "TaEnrollment"):
                    result.append(enr)
        return result

    def _active_student_enrollments_for_course(self, course_id: str) -> List[Enrollment]:
        """Return active (or invited) student enrollments for a course."""
        result = []
        for enr in self.config.enrollments.values():
            if enr.course_id == course_id and enr.type == "StudentEnrollment":
                if enr.state in ("active", "invited"):
                    result.append(enr)
        return result

    def _submission_key(self, assignment_id: str, user_id: str) -> str:
        return f"{assignment_id}::{user_id}"

    def _get_submission(self, assignment_id: str, user_id: str) -> Optional[Submission]:
        key = self._submission_key(assignment_id, user_id)
        return self.config.submissions.get(key)

    def _course_state_transition(self, course: Course, event: str):
        """Apply a state transition to a course. Returns (success, error_message)."""
        state = course.state
        valid = {
            "unpublished": {"offer": "available"},
            "available": {"claim": "unpublished", "conclude": "completed", "delete": "deleted"},
            "completed": {"delete": "deleted", "undelete": "available"},
            "deleted": {"undelete": "unpublished"},
        }
        if state not in valid or event not in valid[state]:
            return False, f"Cannot transition course from {state} via event {event}"
        new_state = valid[state][event]
        course.state = new_state
        if new_state == "completed":
            course.concluded_at = self._ts()
        return True, None

    def _enrollment_state_transition(self, enrollment: Enrollment, task: str) -> tuple:
        """Apply a state transition to enrollment via task. Returns (success, error_message)."""
        state = enrollment.state
        transitions = {
            "invited": {"accept": "active", "reject": "rejected"},
            "active": {"conclude": "completed", "inactivate": "inactive", "deactivate": "inactive"},
            "inactive": {"reactivate": "active"},
        }
        if state not in transitions or task not in transitions[state]:
            return False, f"Cannot transition enrollment from {state} via {task}"
        new_state = transitions[state][task]
        enrollment.state = new_state
        return True, None

    def _is_past_due(self, assignment: Assignment, user_id: str = None) -> bool:
        """Check if the assignment is past due for a given user (considering overrides)."""
        due = self._effective_due_at(assignment, user_id)
        if not due:
            return False
        due_dt = _parse_iso(due)
        now = self._now()
        if due_dt and now and now > due_dt:
            return True
        return False

    def _effective_due_at(self, assignment: Assignment, user_id: Optional[str] = None) -> Optional[str]:
        """Resolve the effective due_at for a user, considering overrides."""
        if user_id:
            override = self._find_override(assignment.assignment_id, user_id)
            if override and override.due_at is not None:
                return override.due_at
        return assignment.due_at

    def _effective_unlock_at(self, assignment: Assignment, user_id: Optional[str] = None) -> Optional[str]:
        if user_id:
            override = self._find_override(assignment.assignment_id, user_id)
            if override and override.unlock_at is not None:
                return override.unlock_at
        return assignment.unlock_at

    def _effective_lock_at(self, assignment: Assignment, user_id: Optional[str] = None) -> Optional[str]:
        if user_id:
            override = self._find_override(assignment.assignment_id, user_id)
            if override and override.lock_at is not None:
                return override.lock_at
        return assignment.lock_at

    def _find_override(self, assignment_id: str, user_id: str) -> Optional[AssignmentOverride]:
        """Find the applicable override for a user on an assignment."""
        for ovr in self.config.assignment_overrides.values():
            if ovr.assignment_id != assignment_id:
                continue
            # Check adhoc student list
            if ovr.student_ids and user_id in ovr.student_ids:
                return ovr
            # Check section membership
            if ovr.section_id:
                for enr in self.config.enrollments.values():
                    if enr.user_id == user_id and enr.section_id == ovr.section_id and enr.course_id == self._get_assignment(assignment_id).course_id:
                        return ovr
            # Check group membership (simplified: group_id just matches the override)
            if ovr.group_id:
                pass
        return None

    def _check_temporal_ordering(self, unlock_at: Optional[str], due_at: Optional[str], lock_at: Optional[str]) -> Optional[str]:
        """Validate unlock < due < lock ordering. Returns error message or None."""
        unlock_dt = _parse_iso(unlock_at)
        due_dt = _parse_iso(due_at)
        lock_dt = _parse_iso(lock_at)
        if unlock_dt and due_dt and unlock_dt >= due_dt:
            return "unlock_at must be before due_at"
        if due_dt and lock_dt and due_dt >= lock_dt:
            return "due_at must be before lock_at"
        if unlock_dt and lock_dt and unlock_dt >= lock_dt:
            return "unlock_at must be before lock_at"
        return None

    def _grade_to_score(self, posted_grade: str, grading_type: str, points_possible: float) -> Optional[float]:
        """Convert a posted_grade string to a numeric score based on grading type."""
        if grading_type == "not_graded":
            return None
        if grading_type == "pass_fail":
            pg = posted_grade.strip().lower()
            if pg in ("pass", "complete", "1"):
                return points_possible
            elif pg in ("fail", "incomplete", "0"):
                return 0.0
            else:
                raise ValueError(f"Invalid pass_fail grade: {posted_grade}")
        if grading_type == "points":
            return float(posted_grade)
        if grading_type == "percentage":
            pct = float(posted_grade.rstrip("%"))
            return (pct / 100.0) * points_possible
        if grading_type == "letter_grade":
            # Simple mapping
            grade_map = {
                "A": 93, "A-": 90, "B+": 87, "B": 83, "B-": 80,
                "C+": 77, "C": 73, "C-": 70, "D+": 67, "D": 63,
                "D-": 60, "F": 0
            }
            pct = grade_map.get(posted_grade.upper(), 0)
            return (pct / 100.0) * points_possible
        if grading_type == "gpa_scale":
            gpa_map = {
                "4.0": 93, "3.7": 90, "3.3": 87, "3.0": 83,
                "2.7": 80, "2.3": 77, "2.0": 73, "1.7": 70,
                "1.3": 67, "1.0": 63, "0.0": 0
            }
            pct = gpa_map.get(posted_grade, 0)
            return (pct / 100.0) * points_possible
        return None

    def _score_to_grade(self, score: float, points_possible: float, grading_type: str) -> Optional[str]:
        """Convert a numeric score to a display grade string."""
        if grading_type == "not_graded":
            return None
        if grading_type == "pass_fail":
            return "complete" if score >= points_possible else "incomplete"
        if grading_type == "points":
            return str(score)
        if grading_type == "percentage":
            pct = (score / points_possible * 100) if points_possible > 0 else 0
            return f"{pct:.2f}%"
        if grading_type in ("letter_grade", "gpa_scale"):
            pct = (score / points_possible * 100) if points_possible > 0 else 0
            if pct >= 93:
                return "A"
            elif pct >= 90:
                return "A-"
            elif pct >= 87:
                return "B+"
            elif pct >= 83:
                return "B"
            elif pct >= 80:
                return "B-"
            elif pct >= 77:
                return "C+"
            elif pct >= 73:
                return "C"
            elif pct >= 70:
                return "C-"
            elif pct >= 67:
                return "D+"
            elif pct >= 63:
                return "D"
            elif pct >= 60:
                return "D-"
            else:
                return "F"
        return None

    def _update_enrollment_grades(self, enrollment: Enrollment):
        """Recalculate current_score and current_grade for a single student enrollment."""
        course = self._get_course(enrollment.course_id)
        if course.state != "available":
            return

        # Gather all non-omitted, non-excused submissions for this student in this course
        total_earned = 0.0
        total_possible = 0.0
        has_graded = False

        # Group assignments by group for weighted calculation
        group_scores: Dict[str, List[dict]] = {}
        for asn in self.config.assignments.values():
            if asn.course_id != course.course_id:
                continue
            if not asn.published:
                continue
            if asn.omit_from_final_grade:
                continue
            if asn.grading_type == "not_graded":
                continue

            sub = self._get_submission(asn.assignment_id, enrollment.user_id)
            if sub and sub.excused:
                continue

            # Determine if missing (past due, no submission)
            is_missing = False
            if not sub or sub.workflow_state == "unsubmitted":
                if asn.published and self._is_past_due(asn, enrollment.user_id):
                    is_missing = True

            if is_missing:
                score = 0.0
            elif sub and sub.score is not None:
                score = sub.score
            else:
                # Not graded yet, skip
                continue

            has_graded = True
            gid = asn.group_id or "__nogroup__"

            if gid not in group_scores:
                group_scores[gid] = []
            group_scores[gid].append({
                "assignment_id": asn.assignment_id,
                "score": score,
                "points_possible": asn.points_possible,
                "group_id": gid,
            })
            total_earned += score
            total_possible += asn.points_possible

        if not has_graded or total_possible == 0:
            enrollment.current_score = None
            enrollment.current_grade = None
            return

        if course.apply_assignment_group_weights:
            # Weighted calculation with proportional redistribution
            # Groups that have no scored items have their weight redistributed
            # proportionally among groups that do have scored items.
            weighted_sum = 0.0
            total_scored_weight = 0.0
            active_groups = [g for g in self.config.assignment_groups.values() if g.course_id == course.course_id]

            for grp in active_groups:
                gid = grp.group_id
                scores = group_scores.get(gid, [])
                if not scores:
                    continue
                # Apply drop rules
                scores = self._apply_drop_rules(scores, grp)
                grp_earned = sum(s["score"] for s in scores)
                grp_possible = sum(s["points_possible"] for s in scores)
                if grp_possible == 0:
                    continue
                grp_score = (grp_earned / grp_possible) * 100.0
                weighted_sum += grp_score * grp.group_weight
                total_scored_weight += grp.group_weight

            if total_scored_weight == 0:
                # Fallback: no groups have scored items, use overall ratio
                current_score = (total_earned / total_possible) * 100.0 if total_possible > 0 else 0.0
            else:
                # Redistribute: weights of groups with no scored items are
                # proportionally assigned to groups that do have scored items.
                current_score = weighted_sum / total_scored_weight
                current_score = min(100, max(0, current_score))
        else:
            # Unweighted calculation with per-group drop rules
            total_earned = 0.0
            total_possible = 0.0
            active_groups = [g for g in self.config.assignment_groups.values() if g.course_id == course.course_id]
            for grp in active_groups:
                gid = grp.group_id
                scores = group_scores.get(gid, [])
                if not scores:
                    continue
                scores = self._apply_drop_rules(scores, grp)
                grp_earned = sum(s["score"] for s in scores)
                grp_possible = sum(s["points_possible"] for s in scores)
                total_earned += grp_earned
                total_possible += grp_possible
            # Add nogroup assignments (no drop rules)
            nogroup_scores = group_scores.get("__nogroup__", [])
            for s in nogroup_scores:
                total_earned += s["score"]
                total_possible += s["points_possible"]
            current_score = (total_earned / total_possible) * 100.0 if total_possible > 0 else 0.0

        enrollment.current_score = round(current_score, 2)
        enrollment.current_grade = self._score_to_letter_grade(current_score)

    def _score_to_letter_grade(self, score: float) -> str:
        if score is None:
            return "N/A"
        if score >= 93:
            return "A"
        elif score >= 90:
            return "A-"
        elif score >= 87:
            return "B+"
        elif score >= 83:
            return "B"
        elif score >= 80:
            return "B-"
        elif score >= 77:
            return "C+"
        elif score >= 73:
            return "C"
        elif score >= 70:
            return "C-"
        elif score >= 67:
            return "D+"
        elif score >= 63:
            return "D"
        elif score >= 60:
            return "D-"
        else:
            return "F"

    def _apply_drop_rules(self, scores: List[dict], group: AssignmentGroup) -> List[dict]:
        """Apply drop_lowest and drop_highest rules to a list of scored assignments."""
        if not scores:
            return scores

        # Never drop these IDs
        never_drop_ids = set(group.never_drop or [])

        # Separate never-drop and droppable
        never_drop = [s for s in scores if s["assignment_id"] in never_drop_ids]
        droppable = [s for s in scores if s["assignment_id"] not in never_drop_ids]

        # Only apply drops if there are enough droppable assignments
        required = group.drop_lowest + group.drop_highest + 1
        if len(droppable) >= required:
            droppable_sorted = sorted(droppable, key=lambda x: x["score"])
            if group.drop_lowest > 0:
                droppable_sorted = droppable_sorted[group.drop_lowest:]
            if group.drop_highest > 0:
                droppable_sorted = sorted(droppable_sorted, key=lambda x: x["score"], reverse=True)
                droppable_sorted = droppable_sorted[group.drop_highest:]
        else:
            droppable_sorted = droppable  # do not drop

        return never_drop + droppable_sorted

    def _auto_conclude_expired_enrollments(self, course_id: Optional[str] = None) -> int:
        """Auto-conclude active student enrollments for courses with restrict_enrollments_to_course_dates=True
        whose end_at has passed.

        Args:
            course_id: If provided, only check this course; otherwise check all.

        Returns:
            Number of enrollments auto-concluded.
        """
        now = self._now()
        concluded = 0
        courses_to_check = []
        if course_id:
            courses_to_check = [self._get_course(course_id)]
        else:
            courses_to_check = list(self.config.courses.values())

        for course in courses_to_check:
            if not course.restrict_enrollments_to_course_dates:
                continue
            if not course.end_at:
                continue
            end_dt = _parse_iso(course.end_at)
            if not end_dt or not now or now < end_dt:
                continue

            for enr in self.config.enrollments.values():
                if enr.course_id == course.course_id and enr.state == "active" and enr.type == "StudentEnrollment":
                    enr.state = "completed"
                    concluded += 1

        return concluded

    def _paginate(self, items: list, page: int, per_page: int) -> list:
        start = (page - 1) * per_page
        end = start + per_page
        return items[start:end]

    def _count_scored_assignments_in_group(self, group_id: str) -> int:
        """Count assignments in a group that have at least one non-excused submission with a non-null score."""
        count = 0
        for asn in self.config.assignments.values():
            if asn.group_id != group_id:
                continue
            # Check if any submission for this assignment has a non-null score (excluding excused)
            has_scored = any(
                s.assignment_id == asn.assignment_id
                and s.score is not None
                and not s.excused
                for s in self.config.submissions.values()
            )
            if has_scored:
                count += 1
        return count

    # -----------------------------------------------------------------------
    # Tools: Users
    # -----------------------------------------------------------------------

    @tool
    def create_user(self, first_name: str, last_name: str, email: str, timezone: str = "America/New_York", is_admin: bool = False) -> dict:
        """Creates a new user with unique email.

        Args:
            first_name: Given name, 1-100 chars.
            last_name: Family name, 1-100 chars.
            email: Unique email address.
            timezone: IANA timezone, default America/New_York.
            is_admin: Admin flag.

        Returns:
            User object as a dictionary.
        """
        # Validate email uniqueness
        for u in self.config.users.values():
            if u.email == email:
                raise ValueError(f"Email already in use: {email}")

        user_id = _generate_id("usr_", self.config.users)
        user = User(
            user_id=user_id,
            first_name=first_name,
            last_name=last_name,
            email=email,
            timezone=timezone,
            is_admin=is_admin,
            created_at=self._ts(),
        )
        self.config.users[user_id] = user
        return user.model_dump()

    @tool
    def get_user(self, user_id: str) -> dict:
        """Returns user details by user_id.

        Args:
            user_id: User ID.

        Returns:
            User object as a dictionary.
        """
        user = self._get_user(user_id)
        return user.model_dump()

    @tool
    def list_users(self, page: int = 1, per_page: int = 20) -> dict:
        """Paginated list of all users.

        Args:
            page: Page number, default 1.
            per_page: Items per page, default 20, max 100.

        Returns:
            Dictionary with users list and pagination info.
        """
        per_page = min(per_page, 100)
        all_users = list(self.config.users.values())
        all_users.sort(key=lambda u: u.created_at)
        items = self._paginate(all_users, page, per_page)
        return {"users": [u.model_dump() for u in items], "page": page, "per_page": per_page, "total": len(all_users)}

    # -----------------------------------------------------------------------
    # Tools: Terms
    # -----------------------------------------------------------------------

    @tool
    def create_term(self, name: str, start_at: str, end_at: str, enrollment_visibility: str = "open") -> dict:
        """Creates an academic term with unique name.

        Args:
            name: Term name, unique, 1-255 chars.
            start_at: ISO 8601 term start.
            end_at: ISO 8601 term end, after start_at.
            enrollment_visibility: open/closed/future, default open.

        Returns:
            Term object as a dictionary.
        """
        # Validate name uniqueness
        for t in self.config.terms.values():
            if t.name == name:
                raise ValueError(f"Term name already exists: {name}")

        # Validate dates
        start_dt = _parse_iso(start_at)
        end_dt = _parse_iso(end_at)
        if start_dt and end_dt and start_dt >= end_dt:
            raise ValueError("start_at must be before end_at")

        if enrollment_visibility not in ("open", "closed", "future"):
            raise ValueError("enrollment_visibility must be open/closed/future")

        term_id = _generate_id("trm_", self.config.terms)
        term = Term(
            term_id=term_id,
            name=name,
            start_at=start_at,
            end_at=end_at,
            enrollment_visibility=enrollment_visibility,
            created_at=self._ts(),
        )
        self.config.terms[term_id] = term
        return term.model_dump()

    @tool
    def get_term(self, term_id: str) -> dict:
        """Returns term details by term_id.

        Args:
            term_id: Term ID.

        Returns:
            Term object as a dictionary.
        """
        if term_id not in self.config.terms:
            raise ValueError(f"Term not found: {term_id}")
        return self.config.terms[term_id].model_dump()

    @tool
    def list_terms(self, page: int = 1, per_page: int = 20) -> dict:
        """Paginated list of all terms.

        Args:
            page: Page number, default 1.
            per_page: Items per page, default 20, max 100.

        Returns:
            Dictionary with terms list and pagination info.
        """
        per_page = min(per_page, 100)
        all_terms = list(self.config.terms.values())
        all_terms.sort(key=lambda t: t.created_at)
        items = self._paginate(all_terms, page, per_page)
        return {"terms": [t.model_dump() for t in items], "page": page, "per_page": per_page, "total": len(all_terms)}

    # -----------------------------------------------------------------------
    # Tools: Courses
    # -----------------------------------------------------------------------

    @tool
    def create_course(self, name: str = "Unnamed Course", course_code: str = None, term_id: str = None,
                      start_at: str = None, end_at: str = None,
                      restrict_enrollments_to_course_dates: bool = False,
                      apply_assignment_group_weights: bool = False,
                      hide_final_grades: bool = False,
                      public_syllabus: bool = False,
                      default_view: str = "feed",
                      time_zone: str = None) -> dict:
        """Creates a course in unpublished state. Validates term if provided.

        Args:
            name: Course name, default Unnamed Course.
            course_code: Short code, unique per account, 1-100 chars.
            term_id: Term ID (optional).
            start_at: ISO 8601 course start.
            end_at: ISO 8601 course end.
            restrict_enrollments_to_course_dates: Enrollments respect course dates.
            apply_assignment_group_weights: Enable weighted grades.
            hide_final_grades: Hide totals from students.
            public_syllabus: Make syllabus public.
            default_view: feed/modules/syllabus/assignments.
            time_zone: IANA timezone (optional).

        Returns:
            Course object as a dictionary.
        """
        # Validate term if provided
        if term_id and term_id not in self.config.terms:
            raise ValueError(f"Term not found: {term_id}")

        # Validate course_code uniqueness
        if course_code:
            for c in self.config.courses.values():
                if c.course_code == course_code:
                    raise ValueError(f"Course code already exists: {course_code}")

        if default_view not in ("feed", "modules", "syllabus", "assignments"):
            raise ValueError("default_view must be feed/modules/syllabus/assignments")

        # Validate course dates
        if start_at and end_at:
            start_dt = _parse_iso(start_at)
            end_dt = _parse_iso(end_at)
            if start_dt and end_dt and start_dt >= end_dt:
                raise ValueError("start_at must be before end_at")

        course_id = _generate_id("crs_", self.config.courses)
        course = Course(
            course_id=course_id,
            name=name,
            course_code=course_code or "",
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
            created_at=self._ts(),
        )
        self.config.courses[course_id] = course
        return course.model_dump()

    @tool
    def get_course(self, course_id: str) -> dict:
        """Returns course details by course_id.

        Args:
            course_id: Course ID.

        Returns:
            Course object as a dictionary.
        """
        return self._get_course(course_id).model_dump()

    @tool
    def update_course(self, course_id: str, name: str = None, course_code: str = None,
                      term_id: str = None, start_at: str = None, end_at: str = None,
                      restrict_enrollments_to_course_dates: bool = None,
                      apply_assignment_group_weights: bool = None,
                      hide_final_grades: bool = None,
                      public_syllabus: bool = None,
                      default_view: str = None,
                      time_zone: str = None,
                      event: str = None) -> dict:
        """Updates course fields or performs state transition via event parameter.

        Args:
            course_id: Course ID.
            name: New name.
            course_code: New course code.
            term_id: New term ID.
            start_at: New start date.
            end_at: New end date.
            restrict_enrollments_to_course_dates: Update restriction flag.
            apply_assignment_group_weights: Update weighting flag.
            hide_final_grades: Update hide grades flag.
            public_syllabus: Update public syllabus flag.
            default_view: Update default view.
            time_zone: Update timezone.
            event: State transition: claim/offer/conclude/delete/undelete.

        Returns:
            Updated Course object as a dictionary.
        """
        course = self._get_course(course_id)

        # Handle state transition via event
        if event is not None:
            # Special validation: claim from available requires no graded submissions
            if event == "claim" and course.state == "available":
                for sub in self.config.submissions.values():
                    asn = self.config.assignments.get(sub.assignment_id)
                    if asn and asn.course_id == course_id and sub.workflow_state == "graded":
                        raise ValueError("Cannot unpublish course with graded submissions")

            # Conclude requires no active enrollments or unposted grades
            if event == "conclude" and course.state == "available":
                for enr in self.config.enrollments.values():
                    if enr.course_id == course_id and enr.state == "active":
                        raise ValueError("Cannot conclude course with active enrollments")
                # Check for unposted grades
                for sub in self.config.submissions.values():
                    asn = self.config.assignments.get(sub.assignment_id)
                    if asn and asn.course_id == course_id and sub.workflow_state == "submitted":
                        raise ValueError("Cannot conclude course with ungraded submissions")

            success, err = self._course_state_transition(course, event)
            if not success:
                raise ValueError(err)

            # Cascade: when course is deleted, mark all associated enrollments as deleted
            if event == "delete" and course.state == "deleted":
                for enr in self.config.enrollments.values():
                    if enr.course_id == course_id:
                        enr.state = "deleted"
                # Cascade to all assignments (which cascade to submissions, overrides, comments, provisional grades)
                for asn in list(self.config.assignments.values()):
                    if asn.course_id == course_id:
                        self.delete_assignment(asn.assignment_id)
                # Delete assignment groups
                for grp in list(self.config.assignment_groups.values()):
                    if grp.course_id == course_id:
                        del self.config.assignment_groups[grp.group_id]
                # Delete rubrics
                for rub in list(self.config.rubrics.values()):
                    if rub.course_id == course_id:
                        del self.config.rubrics[rub.rubric_id]
                # Delete grading periods
                for gp in list(self.config.grading_periods.values()):
                    if gp.course_id == course_id:
                        del self.config.grading_periods[gp.period_id]

        # Update scalar fields
        if name is not None:
            course.name = name
        if course_code is not None:
            for c in self.config.courses.values():
                if c.course_id != course_id and c.course_code == course_code:
                    raise ValueError(f"Course code already exists: {course_code}")
            course.course_code = course_code
        if term_id is not None:
            if term_id not in self.config.terms:
                raise ValueError(f"Term not found: {term_id}")
            course.term_id = term_id
        if start_at is not None:
            course.start_at = start_at
            # Re-validate active enrollments if restrict_enrollments is on and start_at is now in the future
            if course.restrict_enrollments_to_course_dates:
                now = self._now()
                start_dt = _parse_iso(course.start_at)
                if start_dt and now and now < start_dt:
                    for enr in self.config.enrollments.values():
                        if enr.course_id == course_id and enr.state == "active" and enr.type == "StudentEnrollment":
                            enr.state = "invited"
        if end_at is not None:
            course.end_at = end_at
            # Auto-conclude expired enrollments if end_at is now in the past
            if course.restrict_enrollments_to_course_dates:
                self._auto_conclude_expired_enrollments(course_id)
        if restrict_enrollments_to_course_dates is not None:
            course.restrict_enrollments_to_course_dates = restrict_enrollments_to_course_dates
        if apply_assignment_group_weights is not None:
            course.apply_assignment_group_weights = apply_assignment_group_weights
        if hide_final_grades is not None:
            course.hide_final_grades = hide_final_grades
        if public_syllabus is not None:
            course.public_syllabus = public_syllabus
        if default_view is not None:
            if default_view not in ("feed", "modules", "syllabus", "assignments"):
                raise ValueError("default_view must be feed/modules/syllabus/assignments")
            course.default_view = default_view
        if time_zone is not None:
            course.time_zone = time_zone

        return course.model_dump()

    @tool
    def list_courses(self, state: str = None, enrollment_type: str = None,
                     term_id: str = None, page: int = 1, per_page: int = 20) -> dict:
        """Paginated list of courses, optionally filtered by state, enrollment_type, term_id.

        Args:
            state: Filter by state.
            enrollment_type: Filter by enrollment type.
            term_id: Filter by term.
            page: Page number, default 1.
            per_page: Items per page, default 20, max 100.

        Returns:
            Dictionary with courses list and pagination info.
        """
        per_page = min(per_page, 100)
        results = []
        for c in self.config.courses.values():
            if state and c.state != state:
                continue
            if term_id and c.term_id != term_id:
                continue
            if enrollment_type:
                # Check if course has enrollments of the given type
                has_type = any(
                    e.course_id == c.course_id and e.type == enrollment_type
                    for e in self.config.enrollments.values()
                )
                if not has_type:
                    continue
            results.append(c)

        results.sort(key=lambda c: c.created_at)
        items = self._paginate(results, page, per_page)
        return {"courses": [c.model_dump() for c in items], "page": page, "per_page": per_page, "total": len(results)}

    # -----------------------------------------------------------------------
    # Tools: Sections
    # -----------------------------------------------------------------------

    @tool
    def create_section(self, course_id: str, name: str, start_at: str = None, end_at: str = None) -> dict:
        """Creates a section within a course. Name must be unique per course.

        Args:
            course_id: Parent course ID.
            name: Section name, 1-255 chars.
            start_at: ISO 8601 section start.
            end_at: ISO 8601 section end.

        Returns:
            Section object as a dictionary.
        """
        course = self._get_course(course_id)

        # Check name uniqueness within course
        for s in self.config.sections.values():
            if s.course_id == course_id and s.name == name:
                raise ValueError(f"Section name '{name}' already exists in course {course_id}")

        section_id = _generate_id("sec_", self.config.sections)
        section = Section(
            section_id=section_id,
            course_id=course_id,
            name=name,
            start_at=start_at,
            end_at=end_at,
            created_at=self._ts(),
        )
        self.config.sections[section_id] = section
        return section.model_dump()

    @tool
    def get_section(self, section_id: str) -> dict:
        """Returns section details by section_id.

        Args:
            section_id: Section ID.

        Returns:
            Section object as a dictionary.
        """
        section = self._get_section(section_id)
        return section.model_dump()

    @tool
    def list_sections(self, course_id: str, page: int = 1, per_page: int = 20) -> dict:
        """Lists sections for a given course.

        Args:
            course_id: Course ID.
            page: Page number, default 1.
            per_page: Items per page, default 20, max 100.

        Returns:
            Dictionary with sections list and pagination info.
        """
        per_page = min(per_page, 100)
        results = [s for s in self.config.sections.values() if s.course_id == course_id]
        results.sort(key=lambda s: s.created_at)
        items = self._paginate(results, page, per_page)
        return {"sections": [s.model_dump() for s in items], "page": page, "per_page": per_page, "total": len(results)}

    # -----------------------------------------------------------------------
    # Tools: Enrollments
    # -----------------------------------------------------------------------

    @tool
    def enroll_user(self, course_id: str, user_id: str, type: str = "StudentEnrollment",
                    section_id: str = None, enrollment_state: str = "invited",
                    limit_privileges_to_section: bool = False,
                    associated_user_id: str = None,
                    start_at: str = None, end_at: str = None) -> dict:
        """Creates an enrollment linking a user to a course with a role and state.

        Args:
            course_id: Course ID.
            user_id: User ID.
            type: Enrollment role, default StudentEnrollment.
            section_id: Section ID (optional).
            enrollment_state: invited/active/inactive, default invited.
            limit_privileges_to_section: Restrict to section.
            associated_user_id: For Observer only.
            start_at: Enrollment start (optional).
            end_at: Enrollment end (optional).

        Returns:
            Enrollment object as a dictionary.
        """
        # Validate user and course exist
        user = self._get_user(user_id)
        course = self._get_course(course_id)

        # Validate enrollment type
        valid_types = ("StudentEnrollment", "TeacherEnrollment", "TaEnrollment",
                       "ObserverEnrollment", "DesignerEnrollment")
        if type not in valid_types:
            raise ValueError(f"Invalid enrollment type: {type}")

        # Validate enrollment state
        if enrollment_state not in ("invited", "active", "inactive"):
            raise ValueError("enrollment_state must be invited/active/inactive")

        # If enrolling with active state, course must be available
        if enrollment_state == "active" and course.state != "available":
            raise ValueError(f"Cannot enroll as active: course is in '{course.state}' state")

        # Validate section if provided
        if section_id:
            section = self._get_section(section_id)
            if section.course_id != course_id:
                raise ValueError(f"Section {section_id} does not belong to course {course_id}")

        # Validate associated_user_id for observers
        if type == "ObserverEnrollment" and associated_user_id:
            self._get_user(associated_user_id)

        # Check for duplicate active enrollment
        for enr in self.config.enrollments.values():
            if enr.user_id == user_id and enr.course_id == course_id and enr.type == type:
                if enr.state in ("active", "invited"):
                    raise ValueError(f"User {user_id} already has an active/invited {type} in course {course_id}")

        # Check date restrictions if restrict_enrollments_to_course_dates is true
        if course.restrict_enrollments_to_course_dates:
            now = self._now()
            if course.start_at and enrollment_state == "active":
                start_dt = _parse_iso(course.start_at)
                if start_dt and now and now < start_dt:
                    raise ValueError("Cannot enroll as active: course has not started yet (restrict_enrollments_to_course_dates is true)")
            if course.end_at and enrollment_state == "active":
                end_dt = _parse_iso(course.end_at)
                if end_dt and now and now >= end_dt:
                    raise ValueError("Cannot enroll as active: course has ended (restrict_enrollments_to_course_dates is true)")

        enrollment_id = _generate_id("enr_", self.config.enrollments)
        enrollment = Enrollment(
            enrollment_id=enrollment_id,
            user_id=user_id,
            course_id=course_id,
            section_id=section_id,
            type=type,
            state=enrollment_state,
            limit_privileges_to_section=limit_privileges_to_section,
            associated_user_id=associated_user_id,
            start_at=start_at,
            end_at=end_at,
            last_activity_at=self._ts(),
            created_at=self._ts(),
        )
        self.config.enrollments[enrollment_id] = enrollment
        return enrollment.model_dump()

    @tool
    def get_enrollment(self, enrollment_id: str) -> dict:
        """Returns enrollment details by enrollment_id.

        Args:
            enrollment_id: Enrollment ID.

        Returns:
            Enrollment object as a dictionary.
        """
        return self._get_enrollment(enrollment_id).model_dump()

    @tool
    def list_enrollments(self, course_id: str = None, user_id: str = None,
                         section_id: str = None, type: str = None,
                         state: List[str] = None,
                         page: int = 1, per_page: int = 20) -> dict:
        """Lists enrollments with optional filters. Default returns active+invited.

        Args:
            course_id: Filter by course.
            user_id: Filter by user.
            section_id: Filter by section.
            type: Filter by role type.
            state: Filter by states, list of strings.
            page: Page number, default 1.
            per_page: Items per page, default 20, max 100.

        Returns:
            Dictionary with enrollments list and pagination info.
        """
        per_page = min(per_page, 100)
        # Auto-conclude expired enrollments before listing
        if course_id:
            self._auto_conclude_expired_enrollments(course_id)
        else:
            for c in self.config.courses.values():
                self._auto_conclude_expired_enrollments(c.course_id)

        results = []
        for enr in self.config.enrollments.values():
            if course_id and enr.course_id != course_id:
                continue
            if user_id and enr.user_id != user_id:
                continue
            if section_id and enr.section_id != section_id:
                continue
            if type and enr.type != type:
                continue
            if state is not None:
                if enr.state not in state:
                    continue
            else:
                # Default: active + invited
                if enr.state not in ("active", "invited"):
                    continue
            results.append(enr)

        results.sort(key=lambda e: e.created_at)
        items = self._paginate(results, page, per_page)
        return {"enrollments": [e.model_dump() for e in items], "page": page, "per_page": per_page, "total": len(results)}

    @tool
    def update_enrollment(self, enrollment_id: str, task: str) -> dict:
        """Updates enrollment state via task.

        Args:
            enrollment_id: Enrollment ID.
            task: conclude/delete/inactivate/deactivate/reactivate.

        Returns:
            Updated Enrollment object as a dictionary.
        """
        enrollment = self._get_enrollment(enrollment_id)
        # Auto-conclude expired enrollments before processing
        self._auto_conclude_expired_enrollments(enrollment.course_id)

        if task == "conclude" and enrollment.state == "active":
            enrollment.state = "completed"
        elif task == "delete":
            enrollment.state = "deleted"
        elif task in ("inactivate", "deactivate") and enrollment.state == "active":
            enrollment.state = "inactive"
        elif task == "reactivate" and enrollment.state == "inactive":
            enrollment.state = "active"
        else:
            success, err = self._enrollment_state_transition(enrollment, task)
            if not success:
                raise ValueError(err)

        return enrollment.model_dump()

    @tool
    def accept_enrollment_invitation(self, enrollment_id: str) -> dict:
        """Transitions enrollment from invited to active.

        Args:
            enrollment_id: Enrollment ID.

        Returns:
            Success confirmation.
        """
        enrollment = self._get_enrollment(enrollment_id)
        # Auto-conclude expired enrollments before processing
        self._auto_conclude_expired_enrollments(enrollment.course_id)
        if enrollment.state != "invited":
            raise ValueError(f"Cannot accept: enrollment is in '{enrollment.state}' state")

        # Check course state
        course = self._get_course(enrollment.course_id)
        if course.state != "available":
            raise ValueError(f"Cannot accept: course is in '{course.state}' state")

        # Check date restrictions
        if course.restrict_enrollments_to_course_dates:
            now = self._now()
            if course.start_at:
                start_dt = _parse_iso(course.start_at)
                if start_dt and now and now < start_dt:
                    raise ValueError("Cannot accept: course has not started yet")
            if course.end_at:
                end_dt = _parse_iso(course.end_at)
                if end_dt and now and now >= end_dt:
                    raise ValueError("Cannot accept: course has already ended")

        enrollment.state = "active"
        enrollment.last_activity_at = self._ts()
        return {"success": True, "enrollment_id": enrollment_id, "state": "active"}

    @tool
    def reject_enrollment_invitation(self, enrollment_id: str) -> dict:
        """Transitions enrollment from invited to rejected.

        Args:
            enrollment_id: Enrollment ID.

        Returns:
            Success confirmation.
        """
        enrollment = self._get_enrollment(enrollment_id)
        # Auto-conclude expired enrollments before processing
        self._auto_conclude_expired_enrollments(enrollment.course_id)
        if enrollment.state != "invited":
            raise ValueError(f"Cannot reject: enrollment is in '{enrollment.state}' state")
        enrollment.state = "rejected"
        return {"success": True, "enrollment_id": enrollment_id, "state": "rejected"}

    # -----------------------------------------------------------------------
    # Tools: Assignment Groups
    # -----------------------------------------------------------------------

    @tool
    def create_assignment_group(self, course_id: str, name: str, position: int = None,
                                group_weight: float = 0, drop_lowest: int = 0,
                                drop_highest: int = 0, never_drop: List[str] = []) -> dict:
        """Creates an assignment group in a course.

        Args:
            course_id: Course ID.
            name: Group name, 1-255 chars.
            position: Display order, default last+1.
            group_weight: Weight percentage, 0-100, default 0.
            drop_lowest: Number of lowest scores to drop, default 0.
            drop_highest: Number of highest scores to drop, default 0.
            never_drop: Assignment IDs never to drop, default [].

        Returns:
            AssignmentGroup object as a dictionary.
        """
        course = self._get_course(course_id)

        # Name uniqueness within course
        for g in self.config.assignment_groups.values():
            if g.course_id == course_id and g.name == name:
                raise ValueError(f"Assignment group name '{name}' already exists in course {course_id}")

        # never_drop IDs may reference assignments that will exist later
        pass

        # Position
        if position is None:
            existing = [g for g in self.config.assignment_groups.values() if g.course_id == course_id]
            position = max([g.position for g in existing], default=0) + 1

        group_id = _generate_id("grp_", self.config.assignment_groups)
        group = AssignmentGroup(
            group_id=group_id,
            course_id=course_id,
            name=name,
            position=position,
            group_weight=group_weight,
            drop_lowest=drop_lowest,
            drop_highest=drop_highest,
            never_drop=never_drop or [],
            created_at=self._ts(),
        )
        self.config.assignment_groups[group_id] = group
        return group.model_dump()

    @tool
    def get_assignment_group(self, group_id: str) -> dict:
        """Returns assignment group with its assignments.

        Args:
            group_id: Group ID.

        Returns:
            AssignmentGroup object as a dictionary with assignments.
        """
        group = self._get_assignment_group(group_id)
        result = group.model_dump()
        assignments = [a.model_dump() for a in self.config.assignments.values()
                       if a.group_id == group_id]
        result["assignments"] = assignments
        return result

    @tool
    def update_assignment_group(self, group_id: str, name: str = None,
                                position: int = None, group_weight: float = None,
                                drop_lowest: int = None, drop_highest: int = None,
                                never_drop: List[str] = None) -> dict:
        """Updates assignment group fields.

        Args:
            group_id: Group ID.
            name: New name.
            position: New position.
            group_weight: New weight.
            drop_lowest: New drop lowest.
            drop_highest: New drop highest.
            never_drop: New never-drop list.

        Returns:
            Updated AssignmentGroup object as a dictionary.
        """
        group = self._get_assignment_group(group_id)

        if name is not None:
            for g in self.config.assignment_groups.values():
                if g.group_id != group_id and g.course_id == group.course_id and g.name == name:
                    raise ValueError(f"Assignment group name '{name}' already exists in course")
            group.name = name

        if position is not None:
            group.position = position
        if group_weight is not None:
            group.group_weight = group_weight

        if drop_lowest is not None:
            group.drop_lowest = drop_lowest
        if drop_highest is not None:
            group.drop_highest = drop_highest
        if never_drop is not None:
            # never_drop IDs may reference assignments that will exist later
            for asn_id in never_drop:
                if asn_id in self.config.assignments:               # only validate if it exists
                    asn = self.config.assignments[asn_id]
                    if asn.group_id != group_id:
                        raise ValueError(
                            f"never_drop assignment {asn_id} does not belong to group {group_id}"
                        )
                # If the assignment does not exist yet, allow it (will exist later).
            group.never_drop = never_drop

        return group.model_dump()

    @tool
    def delete_assignment_group(self, group_id: str) -> dict:
        """Deletes group; assignments become orphaned (group_id set to null).

        Args:
            group_id: Group ID.

        Returns:
            Success confirmation.
        """
        group = self._get_assignment_group(group_id)

        # Orphan assignments in this group
        for asn in self.config.assignments.values():
            if asn.group_id == group_id:
                asn.group_id = None

        del self.config.assignment_groups[group_id]
        return {"success": True, "deleted_group_id": group_id}

    @tool
    def list_assignment_groups(self, course_id: str, include: List[str] = None,
                               page: int = 1, per_page: int = 20) -> dict:
        """Lists assignment groups for a course, optionally including assignments.

        Args:
            course_id: Course ID.
            include: Optional includes, e.g. ['assignments'].
            page: Page number, default 1.
            per_page: Items per page, default 20, max 100.

        Returns:
            Dictionary with assignment groups list and pagination info.
        """
        per_page = min(per_page, 100)
        results = [g for g in self.config.assignment_groups.values() if g.course_id == course_id]
        results.sort(key=lambda g: g.position)

        data = []
        for g in results:
            item = g.model_dump()
            if include and "assignments" in include:
                item["assignments"] = [a.model_dump() for a in self.config.assignments.values()
                                       if a.group_id == g.group_id]
            data.append(item)

        items = self._paginate(data, page, per_page)
        return {"assignment_groups": items, "page": page, "per_page": per_page, "total": len(results)}

    # -----------------------------------------------------------------------
    # Tools: Assignments
    # -----------------------------------------------------------------------

    @tool
    def create_assignment(self, course_id: str, group_id: str, name: str,
                          description: str = "", points_possible: float = 100,
                          grading_type: str = "points",
                          submission_types: List[str] = ["online_text_entry"],
                          allowed_extensions: List[str] = [],
                          due_at: str = None, unlock_at: str = None,
                          lock_at: str = None, published: bool = False,
                          allowed_attempts: int = -1,
                          only_visible_to_overrides: bool = False,
                          omit_from_final_grade: bool = False,
                          peer_reviews: bool = False,
                          automatic_peer_reviews: bool = False,
                          moderated_grading: bool = False,
                          grader_count: int = 2,
                          final_grader_id: str = None,
                          anonymous_grading: bool = False) -> dict:
        """Creates an assignment in a course under an assignment group.

        Args:
            course_id: Course ID.
            group_id: Assignment group ID.
            name: Assignment name, 1-255 chars.
            description: HTML description.
            points_possible: Maximum points, default 100.
            grading_type: points/percentage/letter_grade/gpa_scale/pass_fail/not_graded.
            submission_types: Allowed submission types, default [online_text_entry].
            allowed_extensions: File extensions for online_upload, default [].
            due_at: ISO 8601 due date.
            unlock_at: ISO 8601 unlock date.
            lock_at: ISO 8601 lock date.
            published: Whether published, default false.
            allowed_attempts: -1 unlimited or 1+, default -1.
            only_visible_to_overrides: Differentiated assignment, default false.
            omit_from_final_grade: Exclude from grade, default false.
            peer_reviews: Enable peer reviews, default false.
            automatic_peer_reviews: Auto-assign peer reviews, default false.
            moderated_grading: Enable moderated grading, default false.
            grader_count: Number of provisional graders, default 2.
            final_grader_id: Final grader user ID.
            anonymous_grading: Hide student identity, default false.

        Returns:
            Assignment object as a dictionary.
        """
        course = self._get_course(course_id)

        # Validate group belongs to course
        group = self._get_assignment_group(group_id)
        if group.course_id != course_id:
            raise ValueError(f"Assignment group {group_id} does not belong to course {course_id}")

        # Validate grading type
        valid_grading_types = ("points", "percentage", "letter_grade", "gpa_scale", "pass_fail", "not_graded")
        if grading_type not in valid_grading_types:
            raise ValueError(f"Invalid grading_type: {grading_type}")

        # Validate submission types
        valid_submission_types = ("online_text_entry", "online_url", "online_upload", "media_recording", "student_annotation")
        for st in submission_types:
            if st not in valid_submission_types:
                raise ValueError(f"Invalid submission_type: {st}")

        # Temporal ordering
        err = self._check_temporal_ordering(unlock_at, due_at, lock_at)
        if err:
            raise ValueError(err)

        # allowed_attempts validation
        if allowed_attempts != -1 and allowed_attempts < 1:
            raise ValueError("allowed_attempts must be -1 (unlimited) or >= 1")

        # Moderated grading config
        if moderated_grading:
            if grader_count < 1 or grader_count > 10:
                raise ValueError("grader_count must be between 1 and 10")
            if not final_grader_id:
                raise ValueError("final_grader_id is required when moderated_grading is enabled")
            final_grader = self._get_user(final_grader_id)

            # Validate grader_count <= (active instructors - 1) because the final grader
            # cannot also be a provisional grader
            active_instructors = self._active_teacher_enrollments_for_course(course_id)
            # The final_grader must be among the active instructors
            if final_grader_id not in [e.user_id for e in active_instructors]:
                raise ValueError(f"final_grader {final_grader_id} must have an active teacher/TA enrollment in the course")
            # Count available graders besides the final grader
            other_graders = [e for e in active_instructors if e.user_id != final_grader_id]
            if len(other_graders) < grader_count:
                raise ValueError(
                    f"Not enough active instructors available for moderated grading: "
                    f"need {grader_count} graders besides final grader, "
                    f"only {len(other_graders)} available"
                )

        # points_possible required if grading_type != not_graded
        if grading_type != "not_graded" and points_possible <= 0:
            raise ValueError("points_possible must be > 0 for this grading type")

        assignment_id = _generate_id("asn_", self.config.assignments)

        # Position: auto-assign
        existing = [a for a in self.config.assignments.values()
                    if a.course_id == course_id and a.group_id == group_id]
        position = max([a.position for a in existing], default=0) + 1

        assignment = Assignment(
            assignment_id=assignment_id,
            course_id=course_id,
            group_id=group_id,
            name=name,
            description=description,
            points_possible=points_possible,
            grading_type=grading_type,
            submission_types=submission_types,
            allowed_extensions=allowed_extensions,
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
            created_at=self._ts(),
            updated_at=self._ts(),
        )
        self.config.assignments[assignment_id] = assignment
        return assignment.model_dump()

    @tool
    def get_assignment(self, assignment_id: str) -> dict:
        """Returns assignment details with computed score statistics.

        Args:
            assignment_id: Assignment ID.

        Returns:
            Assignment object as a dictionary with score statistics.
        """
        assignment = self._get_assignment(assignment_id)
        result = assignment.model_dump()

        # Compute score statistics
        scores = []
        for sub in self.config.submissions.values():
            if sub.assignment_id == assignment_id and sub.score is not None:
                scores.append(sub.score)

        if scores:
            result["score_statistics"] = {
                "min": min(scores),
                "max": max(scores),
                "mean": sum(scores) / len(scores),
                "count": len(scores),
            }
        else:
            result["score_statistics"] = {"min": None, "max": None, "mean": None, "count": 0}

        return result

    @tool
    def update_assignment(self, assignment_id: str, name: str = None,
                          description: str = None, points_possible: float = None,
                          grading_type: str = None,
                          submission_types: List[str] = None,
                          allowed_extensions: List[str] = None,
                          due_at: str = None, unlock_at: str = None,
                          lock_at: str = None, published: bool = None,
                          allowed_attempts: int = None,
                          only_visible_to_overrides: bool = None,
                          omit_from_final_grade: bool = None,
                          peer_reviews: bool = None,
                          automatic_peer_reviews: bool = None,
                          moderated_grading: bool = None,
                          grader_count: int = None,
                          final_grader_id: str = None,
                          anonymous_grading: bool = None) -> dict:
        """Updates assignment fields.

        Args:
            assignment_id: Assignment ID.
            name: New name.
            description: New description.
            points_possible: New points possible.
            grading_type: New grading type.
            submission_types: New submission types.
            allowed_extensions: New allowed extensions.
            due_at: New due date.
            unlock_at: New unlock date.
            lock_at: New lock date.
            published: Publishing status.
            allowed_attempts: New allowed attempts.
            only_visible_to_overrides: Differentiated assignment flag.
            omit_from_final_grade: Exclude from grade.
            peer_reviews: Peer reviews flag.
            automatic_peer_reviews: Auto-assign flag.
            moderated_grading: Moderated grading flag.
            grader_count: Grader count.
            final_grader_id: Final grader ID.
            anonymous_grading: Anonymous grading flag.

        Returns:
            Updated Assignment object as a dictionary.
        """
        assignment = self._get_assignment(assignment_id)

        # Cannot change submission_types if submissions exist
        if submission_types is not None:
            has_subs = any(
                s.assignment_id == assignment_id and s.workflow_state == "submitted"
                for s in self.config.submissions.values()
            )
            if has_subs:
                raise ValueError("Cannot change submission_types after submissions exist")
            assignment.submission_types = submission_types

        if name is not None:
            assignment.name = name
        if description is not None:
            assignment.description = description
        if points_possible is not None:
            assignment.points_possible = points_possible
        if grading_type is not None:
            valid_grading_types = ("points", "percentage", "letter_grade", "gpa_scale", "pass_fail", "not_graded")
            if grading_type not in valid_grading_types:
                raise ValueError(f"Invalid grading_type: {grading_type}")
            assignment.grading_type = grading_type
        if allowed_extensions is not None:
            assignment.allowed_extensions = allowed_extensions

        # Temporal ordering validation
        new_unlock = unlock_at if unlock_at is not None else assignment.unlock_at
        new_due = due_at if due_at is not None else assignment.due_at
        new_lock = lock_at if lock_at is not None else assignment.lock_at
        err = self._check_temporal_ordering(new_unlock, new_due, new_lock)
        if err:
            raise ValueError(err)

        if due_at is not None:
            assignment.due_at = due_at
        if unlock_at is not None:
            assignment.unlock_at = unlock_at
        if lock_at is not None:
            assignment.lock_at = lock_at

        if published is not None:
            # Publishing requires overrides if only_visible_to_overrides is true
            if published and assignment.only_visible_to_overrides:
                has_overrides = any(
                    ovr.assignment_id == assignment_id
                    for ovr in self.config.assignment_overrides.values()
                )
                if not has_overrides:
                    raise ValueError("Cannot publish: assignment is only_visible_to_overrides but has no overrides")
            assignment.published = published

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
            self._get_user(final_grader_id)
            assignment.final_grader_id = final_grader_id
        if anonymous_grading is not None:
            assignment.anonymous_grading = anonymous_grading

        assignment.updated_at = self._ts()
        return assignment.model_dump()

    @tool
    def delete_assignment(self, assignment_id: str) -> dict:
        """Deletes assignment and all associated submissions and overrides.

        Args:
            assignment_id: Assignment ID.

        Returns:
            Success confirmation.
        """
        self._get_assignment(assignment_id)

        # Delete associated provisional grades
        to_delete_pgr = [pk for pk, p in self.config.provisional_grades.items()
                         if p.assignment_id == assignment_id]
        for pk in to_delete_pgr:
            del self.config.provisional_grades[pk]

        # Delete associated submissions
        to_delete_subs = [k for k, s in self.config.submissions.items() if s.assignment_id == assignment_id]
        for k in to_delete_subs:
            # Delete associated comments
            to_delete_cmts = [ck for ck, c in self.config.submission_comments.items()
                              if c.submission_id == self.config.submissions[k].submission_id]
            for ck in to_delete_cmts:
                del self.config.submission_comments[ck]
            del self.config.submissions[k]

        # Delete associated overrides
        to_delete_ovrs = [ok for ok, o in self.config.assignment_overrides.items()
                          if o.assignment_id == assignment_id]
        for ok in to_delete_ovrs:
            del self.config.assignment_overrides[ok]

        del self.config.assignments[assignment_id]
        return {"success": True, "deleted_assignment_id": assignment_id}

    @tool
    def list_assignments(self, course_id: str, group_id: str = None,
                         search_term: str = None, bucket: str = None,
                         page: int = 1, per_page: int = 20) -> dict:
        """Lists assignments for a course with optional filters.

        Args:
            course_id: Course ID.
            group_id: Filter by group.
            search_term: Search term.
            bucket: past/overdue/undated/ungraded/unsubmitted/upcoming/future.
            page: Page number, default 1.
            per_page: Items per page, default 20, max 100.

        Returns:
            Dictionary with assignments list and pagination info.
        """
        per_page = min(per_page, 100)
        now = self._now()
        results = []

        for asn in self.config.assignments.values():
            if asn.course_id != course_id:
                continue
            if group_id and asn.group_id != group_id:
                continue
            if search_term and search_term.lower() not in asn.name.lower():
                continue

            # Bucket filtering
            if bucket:
                due_dt = _parse_iso(asn.due_at)
                if bucket == "past":
                    if not (due_dt and now and due_dt < now):
                        continue
                elif bucket == "overdue":
                    if not (due_dt and now and due_dt < now and asn.published):
                        continue
                elif bucket == "undated":
                    if asn.due_at is not None:
                        continue
                elif bucket == "ungraded":
                    # Has submissions with workflow_state=submitted
                    has_ungraded = any(
                        s.assignment_id == asn.assignment_id and s.workflow_state == "submitted"
                        for s in self.config.submissions.values()
                    )
                    if not has_ungraded:
                        continue
                elif bucket == "unsubmitted":
                    pass
                elif bucket == "upcoming":
                    if not (due_dt and now and due_dt > now):
                        continue
                elif bucket == "future":
                    unlock_dt = _parse_iso(asn.unlock_at)
                    if not (unlock_dt and now and unlock_dt > now):
                        continue

            results.append(asn)

        results.sort(key=lambda a: (a.position, a.created_at))
        items = self._paginate(results, page, per_page)
        return {"assignments": [a.model_dump() for a in items], "page": page,
                "per_page": per_page, "total": len(results)}

    # -----------------------------------------------------------------------
    # Tools: Assignment Overrides
    # -----------------------------------------------------------------------

    @tool
    def create_assignment_override(self, assignment_id: str, student_ids: List[str] = None,
                                   group_id: str = None, section_id: str = None,
                                   title: str = None, due_at: str = None,
                                   unlock_at: str = None, lock_at: str = None) -> dict:
        """Creates an override for an assignment targeting students, a section, or a group.

        Args:
            assignment_id: Assignment ID.
            student_ids: List of student user IDs.
            group_id: Group ID for group override.
            section_id: Section ID for section override.
            title: Override title, required if student_ids.
            due_at: Overridden due date.
            unlock_at: Overridden unlock date.
            lock_at: Overridden lock date.

        Returns:
            AssignmentOverride object as a dictionary.
        """
        assignment = self._get_assignment(assignment_id)
        self._auto_conclude_expired_enrollments(assignment.course_id)
        course_id = assignment.course_id

        # Exactly one target type must be set
        target_count = sum([
            1 if student_ids is not None else 0,
            1 if group_id is not None else 0,
            1 if section_id is not None else 0,
        ])
        if target_count != 1:
            raise ValueError("Exactly one of student_ids, group_id, or section_id must be provided")

        # Validate target types
        if student_ids is not None:
            if not title:
                raise ValueError("title is required when student_ids is set")
            # Validate each student has active enrollment in the course
            for uid in student_ids:
                self._get_user(uid)
                has_enr = any(
                    e.user_id == uid and e.course_id == course_id and e.type == "StudentEnrollment"
                    and e.state in ("active", "invited")
                    for e in self.config.enrollments.values()
                )
                if not has_enr:
                    raise ValueError(f"User {uid} does not have an active student enrollment in course {course_id}")

            # Check no student is in multiple adhoc overrides for this assignment
            for ovr in self.config.assignment_overrides.values():
                if ovr.assignment_id == assignment_id and ovr.student_ids:
                    for uid in student_ids:
                        if uid in ovr.student_ids:
                            raise ValueError(f"Student {uid} already has an override for assignment {assignment_id}")

        if section_id is not None:
            section = self._get_section(section_id)
            if section.course_id != course_id:
                raise ValueError(f"Section {section_id} does not belong to course {course_id}")
            # Check no other override targets this section for this assignment
            for ovr in self.config.assignment_overrides.values():
                if ovr.assignment_id == assignment_id and ovr.section_id == section_id:
                    raise ValueError(f"Section {section_id} already has an override for assignment {assignment_id}")

        if group_id is not None:
            # Check no other override targets this group for this assignment
            for ovr in self.config.assignment_overrides.values():
                if ovr.assignment_id == assignment_id and ovr.group_id == group_id:
                    raise ValueError(f"Group {group_id} already has an override for assignment {assignment_id}")

        # Temporal ordering for override dates
        err = self._check_temporal_ordering(unlock_at, due_at, lock_at)
        if err:
            raise ValueError(err)

        override_id = _generate_id("ovr_", self.config.assignment_overrides)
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
            created_at=self._ts(),
        )
        self.config.assignment_overrides[override_id] = override
        return override.model_dump()

    @tool
    def get_assignment_override(self, override_id: str) -> dict:
        """Returns assignment override by override_id.

        Args:
            override_id: Override ID.

        Returns:
            AssignmentOverride object as a dictionary.
        """
        return self._get_override(override_id).model_dump()

    @tool
    def update_assignment_override(self, override_id: str, student_ids: List[str] = None,
                                   title: Optional[str] = None, due_at: str = None,
                                   unlock_at: str = None, lock_at: str = None,
                                   clear_due_at: bool = False,
                                   clear_unlock_at: bool = False,
                                   clear_lock_at: bool = False) -> dict:
        """Updates an existing override.

        Args:
            override_id: Override ID.
            student_ids: Updated student list (only if adhoc).
            title: New title.
            due_at: New due date (only used if clear_due_at is False; pass a value to set, or leave None to keep current).
            unlock_at: New unlock date.
            lock_at: New lock date.
            clear_due_at: Set to True to clear (nullify) the due date.
            clear_unlock_at: Set to True to clear the unlock date.
            clear_lock_at: Set to True to clear the lock date.

        Returns:
            Updated AssignmentOverride object as a dictionary.
        """
        override = self._get_override(override_id)
        assignment = self._get_assignment(override.assignment_id)
        self._auto_conclude_expired_enrollments(assignment.course_id)

        # If student_ids is provided, must be an adhoc override
        if student_ids is not None:
            if override.student_ids is None:
                raise ValueError("Cannot change target type of a non-adhoc override")
            # Validate students
            assignment = self._get_assignment(override.assignment_id)
            for uid in student_ids:
                self._get_user(uid)
                has_enr = any(
                    e.user_id == uid and e.course_id == assignment.course_id
                    and e.type == "StudentEnrollment" and e.state in ("active", "invited")
                    for e in self.config.enrollments.values()
                )
                if not has_enr:
                    raise ValueError(f"User {uid} does not have an active student enrollment")
            override.student_ids = student_ids
            if title is None:
                raise ValueError("Title is required for adhoc overrides")

        if title is not None:
            override.title = title

        # If student_ids was updated, validate no student is in multiple adhoc overrides
        if student_ids is not None and override.student_ids is not None:
            for ovr in self.config.assignment_overrides.values():
                if ovr.override_id == override_id:
                    continue
                if ovr.assignment_id == override.assignment_id and ovr.student_ids:
                    for uid in override.student_ids:
                        if uid in ovr.student_ids:
                            raise ValueError(f"Student {uid} already has an override for assignment {override.assignment_id}")

        # Apply date updates
        if clear_due_at:
            override.due_at = None
        elif due_at is not None:
            override.due_at = due_at

        if clear_unlock_at:
            override.unlock_at = None
        elif unlock_at is not None:
            override.unlock_at = unlock_at

        if clear_lock_at:
            override.lock_at = None
        elif lock_at is not None:
            override.lock_at = lock_at

        # Validate temporal ordering for any pair of dates that are set
        err = self._check_temporal_ordering(override.unlock_at, override.due_at, override.lock_at)
        if err:
            raise ValueError(err)

        return override.model_dump()

    @tool
    def delete_assignment_override(self, override_id: str) -> dict:
        """Deletes the override.

        Args:
            override_id: Override ID.

        Returns:
            Success confirmation.
        """
        self._get_override(override_id)
        del self.config.assignment_overrides[override_id]
        return {"success": True, "deleted_override_id": override_id}

    @tool
    def list_assignment_overrides(self, assignment_id: str, page: int = 1, per_page: int = 20) -> dict:
        """Lists overrides for an assignment.

        Args:
            assignment_id: Assignment ID.
            page: Page number, default 1.
            per_page: Items per page, default 20, max 100.

        Returns:
            Dictionary with overrides list and pagination info.
        """
        per_page = min(per_page, 100)
        results = [o for o in self.config.assignment_overrides.values()
                   if o.assignment_id == assignment_id]
        results.sort(key=lambda o: o.created_at)
        items = self._paginate(results, page, per_page)
        return {"overrides": [o.model_dump() for o in items], "page": page,
                "per_page": per_page, "total": len(results)}

    # -----------------------------------------------------------------------
    # Tools: Submissions
    # -----------------------------------------------------------------------

    @tool
    def submit_assignment(self, assignment_id: str, user_id: str,
                          submission_type: str, body: str = None,
                          url: str = None, file_ids: List[str] = None) -> dict:
        """Creates or updates a submission for a student.

        Args:
            assignment_id: Assignment ID.
            user_id: Student user ID.
            submission_type: online_text_entry/online_url/online_upload/media_recording/student_annotation.
            body: Text content for text entry.
            url: URL for online_url.
            file_ids: File IDs for online_upload.

        Returns:
            Submission object as a dictionary.
        """
        assignment = self._get_assignment(assignment_id)
        self._auto_conclude_expired_enrollments(assignment.course_id)
        user = self._get_user(user_id)

        # Validate submission type is allowed
        if submission_type not in assignment.submission_types:
            raise ValueError(f"Submission type '{submission_type}' not allowed for this assignment")

        # Validate student has active enrollment in the course
        has_enr = any(
            e.user_id == user_id and e.course_id == assignment.course_id
            and e.type == "StudentEnrollment" and e.state in ("active", "invited")
            for e in self.config.enrollments.values()
        )
        if not has_enr:
            raise ValueError(f"User {user_id} does not have an active student enrollment in this course")

        # Check assignment is published
        if not assignment.published:
            raise ValueError("Cannot submit to an unpublished assignment")

        # Check lock/unlock dates using effective dates (considering overrides)
        now = self._now()
        eff_unlock = self._effective_unlock_at(assignment, user_id)
        eff_lock = self._effective_lock_at(assignment, user_id)

        if eff_unlock:
            unlock_dt = _parse_iso(eff_unlock)
            if unlock_dt and now and now < unlock_dt:
                raise ValueError(f"Assignment is locked until {eff_unlock}")

        if eff_lock:
            lock_dt = _parse_iso(eff_lock)
            if lock_dt and now and now > lock_dt:
                raise ValueError(f"Assignment was locked at {eff_lock}")

        # Check attempts cap
        existing_sub = self._get_submission(assignment_id, user_id)
        if existing_sub:
            if assignment.allowed_attempts != -1 and existing_sub.attempt >= assignment.allowed_attempts:
                raise ValueError(f"Maximum attempts ({assignment.allowed_attempts}) reached")

        # Validate file extensions for online_upload
        if submission_type == "online_upload" and file_ids and assignment.allowed_extensions:
            pass

        sub_key = self._submission_key(assignment_id, user_id)

        # Determine late status
        eff_due = self._effective_due_at(assignment, user_id)
        is_late = False
        if eff_due:
            due_dt = _parse_iso(eff_due)
            if due_dt and now and now > due_dt:
                is_late = True

        if existing_sub:
            # Resubmission
            existing_sub.attempt += 1
            existing_sub.body = body
            existing_sub.url = url
            existing_sub.submission_type = submission_type
            existing_sub.workflow_state = "submitted"
            existing_sub.submitted_at = self._ts()
            existing_sub.late = is_late
            existing_sub.grade_matches_current_submission = False
            existing_sub.grader_id = None
            existing_sub.graded_at = None
            existing_sub.score = None
            existing_sub.grade = None
            sub = existing_sub
        else:
            sub = Submission(
                submission_id=sub_key,
                assignment_id=assignment_id,
                user_id=user_id,
                attempt=1,
                body=body,
                url=url,
                submission_type=submission_type,
                workflow_state="submitted",
                submitted_at=self._ts(),
                late=is_late,
                created_at=self._ts(),
            )
            self.config.submissions[sub_key] = sub

        return sub.model_dump()

    @tool
    def get_submission(self, assignment_id: str, user_id: str,
                       include: List[str] = None) -> dict:
        """Returns submission for a specific assignment and user.

        Args:
            assignment_id: Assignment ID.
            user_id: User ID.
            include: Optional includes, e.g. ['submission_history', 'submission_comments'].

        Returns:
            Submission object as a dictionary with optional includes.
        """
        sub = self._get_submission(assignment_id, user_id)
        if sub is None:
            raise ValueError(f"No submission found for assignment {assignment_id} and user {user_id}")

        result = sub.model_dump()

        if include:
            if "submission_comments" in include:
                comments = [c.model_dump() for c in self.config.submission_comments.values()
                            if c.submission_id == sub.submission_id]
                result["submission_comments"] = comments
            if "submission_history" in include:
                result["submission_history"] = [sub.model_dump()]

        return result

    @tool
    def list_submissions(self, assignment_id: str, page: int = 1,
                         per_page: int = 20, include: List[str] = None) -> dict:
        """Lists all submissions for an assignment.

        Args:
            assignment_id: Assignment ID.
            page: Page number, default 1.
            per_page: Items per page, default 20, max 100.
            include: Optional includes.

        Returns:
            Dictionary with submissions list and pagination info.
        """
        per_page = min(per_page, 100)
        results = [s for s in self.config.submissions.values()
                   if s.assignment_id == assignment_id]
        results.sort(key=lambda s: s.created_at)
        items = self._paginate(results, page, per_page)

        data = []
        for s in items:
            item = s.model_dump()
            if include:
                if "submission_comments" in include:
                    comments = [c.model_dump() for c in self.config.submission_comments.values()
                                if c.submission_id == s.submission_id]
                    item["submission_comments"] = comments
            data.append(item)

        return {"submissions": data, "page": page, "per_page": per_page, "total": len(results)}

    @tool
    def grade_submission(self, assignment_id: str, user_id: str,
                         posted_grade: str = None, excuse: bool = False,
                         late_policy_status: str = None,
                         seconds_late_override: int = None,
                         rubric_assessment: dict = None) -> dict:
        """Grades a submission. For moderated assignments, only the final grader
        may set the definitive grade; other graders must use grade_provisionally.

        Args:
            assignment_id: Assignment ID.
            user_id: Student user ID.
            posted_grade: Grade value (points/percentage/letter/pass_fail).
            excuse: Excuse the assignment, default false.
            late_policy_status: late/missing/extended/none.
            seconds_late_override: Manual seconds late.
            rubric_assessment: Rubric assessment JSON.

        Returns:
            Submission object as a dictionary.
        """
        assignment = self._get_assignment(assignment_id)
        self._auto_conclude_expired_enrollments(assignment.course_id)
        user = self._get_user(user_id)

        # If the assignment is moderated, only the final grader can use grade_submission
        if assignment.moderated_grading:
            # The caller's identity is passed as grader context; for simplicity,
            # we treat the user calling this tool as acting on behalf of a grader.
            # Since we don't have a "who is calling" parameter, we check if
            # the final_grader_id is set and require that this grade call is
            # made by the final grader. We'll use the user_id parameter to
            # determine the grader (the grader grades a student submission).
            # In practice, the grader_id should be an explicit parameter.
            # We'll add a grader_id parameter defaulting to None and if moderated,
            # require it to match final_grader_id.
            raise ValueError(
                "Assignment uses moderated grading. Use grade_provisionally for "
                "provisional grading, or select_provisional_grade for final grading."
            )

        sub_key = self._submission_key(assignment_id, user_id)
        sub = self.config.submissions.get(sub_key)
        if sub is None:
            # Create a placeholder submission
            sub = Submission(
                submission_id=sub_key,
                assignment_id=assignment_id,
                user_id=user_id,
                attempt=1,
                workflow_state="submitted",
                created_at=self._ts(),
            )
            self.config.submissions[sub_key] = sub

        if excuse:
            sub.excused = True
            sub.score = None
            sub.grade = None
            sub.workflow_state = "graded"
            sub.graded_at = self._ts()
            sub.grader_id = None
            result = sub.model_dump()

            # Update enrollment grade
            for enr in self.config.enrollments.values():
                if enr.user_id == user_id and enr.course_id == assignment.course_id and enr.type == "StudentEnrollment":
                    self._update_enrollment_grades(enr)

            return result

        if posted_grade is None:
            raise ValueError("posted_grade is required when not excusing")

        # Convert posted_grade to score
        score = self._grade_to_score(posted_grade, assignment.grading_type, assignment.points_possible)
        if score is not None:
            if score < 0 or score > assignment.points_possible:
                raise ValueError(f"Score {score} out of range [0, {assignment.points_possible}]")

        # Pass/fail validation
        if assignment.grading_type == "pass_fail":
            if score != 0 and score != assignment.points_possible:
                raise ValueError(f"Pass/fail grades must be 0 or {assignment.points_possible}")

        sub.score = score
        sub.grade = self._score_to_grade(score, assignment.points_possible, assignment.grading_type) if score is not None else None
        sub.workflow_state = "graded"
        sub.graded_at = self._ts()
        sub.grade_matches_current_submission = True

        if late_policy_status is not None:
            sub.late_policy_status = late_policy_status
        if seconds_late_override is not None:
            sub.seconds_late_override = seconds_late_override

        result = sub.model_dump()

        # Update enrollment grade
        for enr in self.config.enrollments.values():
            if enr.user_id == user_id and enr.course_id == assignment.course_id and enr.type == "StudentEnrollment":
                self._update_enrollment_grades(enr)

        return result

    # -----------------------------------------------------------------------
    # Tools: Provisional Grading (Moderated Grading Workflow)
    # -----------------------------------------------------------------------

    @tool
    def grade_provisionally(self, assignment_id: str, user_id: str, grader_id: str,
                            posted_grade: str) -> dict:
        """Submits a provisional grade for a moderated assignment. The final grader
        can also submit a provisional grade; their grade counts toward the
        grader_count requirement.

        Args:
            assignment_id: Assignment ID.
            user_id: Student user ID.
            grader_id: Grader user ID (must be an active teacher/TA).
            posted_grade: Grade value (points/percentage/letter/pass_fail).

        Returns:
            ProvisionalGrade object as a dictionary.
        """
        assignment = self._get_assignment(assignment_id)
        if not assignment.moderated_grading:
            raise ValueError("Assignment does not use moderated grading")

        # Validate grader exists and is an active teacher/TA
        grader = self._get_user(grader_id)
        is_active_instructor = any(
            e.user_id == grader_id and e.course_id == assignment.course_id
            and e.state == "active" and e.type in ("TeacherEnrollment", "TaEnrollment")
            for e in self.config.enrollments.values()
        )
        if not is_active_instructor:
            raise ValueError(f"Grader {grader_id} does not have an active teacher/TA enrollment in this course")

        # Final grader is allowed to submit a provisional grade too; their grade
        # counts toward the grader_count requirement as well.

        # Validate student exists and has active enrollment
        student = self._get_user(user_id)
        is_active_student = any(
            e.user_id == user_id and e.course_id == assignment.course_id
            and e.state in ("active", "invited") and e.type == "StudentEnrollment"
            for e in self.config.enrollments.values()
        )
        if not is_active_student:
            raise ValueError(f"User {user_id} does not have an active student enrollment in this course")

        # Convert posted_grade to score
        score = self._grade_to_score(posted_grade, assignment.grading_type, assignment.points_possible)
        if score is not None:
            if score < 0 or score > assignment.points_possible:
                raise ValueError(f"Score {score} out of range [0, {assignment.points_possible}]")

        if assignment.grading_type == "pass_fail":
            if score != 0 and score != assignment.points_possible:
                raise ValueError(f"Pass/fail grades must be 0 or {assignment.points_possible}")

        grade_display = self._score_to_grade(score, assignment.points_possible, assignment.grading_type) if score is not None else None

        # Check if this grader already submitted a provisional grade for this student
        existing_pg_id = None
        for pg_id, pg in self.config.provisional_grades.items():
            if pg.assignment_id == assignment_id and pg.user_id == user_id and pg.grader_id == grader_id and not pg.final:
                existing_pg_id = pg_id
                break

        if existing_pg_id:
            # Update existing provisional grade
            pg = self.config.provisional_grades[existing_pg_id]
            pg.score = score
            pg.grade = grade_display
            pg.graded_at = self._ts()
            result = pg.model_dump()
        else:
            grade_id = _generate_id("pgr_", self.config.provisional_grades)
            pg = ProvisionalGrade(
                grade_id=grade_id,
                assignment_id=assignment_id,
                user_id=user_id,
                grader_id=grader_id,
                score=score,
                grade=grade_display,
                graded_at=self._ts(),
                final=False,
                created_at=self._ts(),
            )
            self.config.provisional_grades[grade_id] = pg
            result = pg.model_dump()

        return result

    @tool
    def select_provisional_grade(self, assignment_id: str, user_id: str,
                                 as_user_id: str,
                                 provisional_grade_id: str = None,
                                 posted_grade: str = None) -> dict:
        """Allows the final grader to select a provisional grade and publish it as the
        definitive grade, or set a new grade directly. This also reveals grader identities
        if anonymous_grading was set.

        Args:
            assignment_id: Assignment ID.
            user_id: Student user ID.
            as_user_id: The user ID of the caller; must match the final_grader_id.
            provisional_grade_id: The provisional grade to select as final (optional if posted_grade provided).
            posted_grade: A new grade to set directly as the final grade (optional if provisional_grade_id provided).

        Returns:
            Dictionary with the final submission and the selected provisional grade details.
        """
        # Only the final grader may select a provisional grade or set a final grade
        assignment = self._get_assignment(assignment_id)
        if as_user_id != assignment.final_grader_id:
            raise ValueError("Only the final grader can select a provisional grade")
        if not assignment.moderated_grading:
            raise ValueError("Assignment does not use moderated grading")

        if not assignment.final_grader_id:
            raise ValueError("Assignment has no final grader configured")

        # Validate that exactly one of provisional_grade_id or posted_grade is provided
        if provisional_grade_id is None and posted_grade is None:
            raise ValueError("Either provisional_grade_id or posted_grade must be provided")

        if provisional_grade_id is not None:
            # Existing behavior: select an existing provisional grade
            pg = self._get_provisional_grade(provisional_grade_id)
            if pg.assignment_id != assignment_id:
                raise ValueError(f"Provisional grade {provisional_grade_id} does not belong to assignment {assignment_id}")
            if pg.user_id != user_id:
                raise ValueError(f"Provisional grade {provisional_grade_id} does not belong to user {user_id}")

            # Check that enough provisional grades exist: need at least grader_count submissions
            all_pgs = [
                p for p in self.config.provisional_grades.values()
                if p.assignment_id == assignment_id and p.user_id == user_id and not p.final
            ]
            # Count unique graders excluding the final grader
            other_graders = set(p.grader_id for p in all_pgs if p.grader_id != assignment.final_grader_id)
            if len(other_graders) < assignment.grader_count:
                raise ValueError(
                    f"Need at least {assignment.grader_count} provisional graders besides the final grader; "
                    f"only {len(other_graders)} have submitted"
                )

            # Mark the selected provisional grade as final
            pg.final = True
            score = pg.score
            grade = pg.grade
            grader_id = pg.grader_id
        else:
            # posted_grade is provided: final grader sets a new grade directly
            # Check that enough provisional grades exist
            all_pgs = [
                p for p in self.config.provisional_grades.values()
                if p.assignment_id == assignment_id and p.user_id == user_id and not p.final
            ]
            # Count unique graders excluding the final grader
            other_graders = set(p.grader_id for p in all_pgs if p.grader_id != assignment.final_grader_id)
            if len(other_graders) < assignment.grader_count:
                raise ValueError(
                    f"Need at least {assignment.grader_count} provisional graders besides the final grader; "
                    f"only {len(other_graders)} have submitted"
                )

            # Convert posted_grade to score
            score_val = self._grade_to_score(posted_grade, assignment.grading_type, assignment.points_possible)
            if score_val is not None:
                if score_val < 0 or score_val > assignment.points_possible:
                    raise ValueError(f"Score {score_val} out of range [0, {assignment.points_possible}]")

            if assignment.grading_type == "pass_fail":
                if score_val != 0 and score_val != assignment.points_possible:
                    raise ValueError(f"Pass/fail grades must be 0 or {assignment.points_possible}")

            grade_display = self._score_to_grade(score_val, assignment.points_possible, assignment.grading_type) if score_val is not None else None
            score = score_val
            grade = grade_display
            grader_id = as_user_id

            # Create a new provisional grade for the final grader, marked as final
            pg_id = _generate_id("pgr_", self.config.provisional_grades)
            pg = ProvisionalGrade(
                grade_id=pg_id,
                assignment_id=assignment_id,
                user_id=user_id,
                grader_id=grader_id,
                score=score,
                grade=grade,
                graded_at=self._ts(),
                final=True,
                created_at=self._ts(),
            )
            self.config.provisional_grades[pg_id] = pg

        # Create/update the actual submission with the selected/new grade
        sub_key = self._submission_key(assignment_id, user_id)
        sub = self.config.submissions.get(sub_key)
        if sub is None:
            sub = Submission(
                submission_id=sub_key,
                assignment_id=assignment_id,
                user_id=user_id,
                attempt=1,
                workflow_state="graded",
                score=score,
                grade=grade,
                grader_id=grader_id,
                graded_at=self._ts(),
                created_at=self._ts(),
            )
            self.config.submissions[sub_key] = sub
        else:
            sub.score = score
            sub.grade = grade
            sub.grader_id = grader_id
            sub.graded_at = self._ts()
            sub.workflow_state = "graded"
            sub.grade_matches_current_submission = True

        # Update enrollment grade
        for enr in self.config.enrollments.values():
            if enr.user_id == user_id and enr.course_id == assignment.course_id and enr.type == "StudentEnrollment":
                self._update_enrollment_grades(enr)

        # Return result
        result = sub.model_dump()
        pg_dump = pg.model_dump()
        result["selected_provisional_grade"] = pg_dump
        result["anonymous_grading"] = assignment.anonymous_grading
        if assignment.anonymous_grading:
            result["graders_revealed"] = True

        return result

    @tool
    def list_provisional_grades(self, assignment_id: str, user_id: str = None,
                                as_user_id: str = None,
                                page: int = 1, per_page: int = 20) -> dict:
        """Lists provisional grades for an assignment, optionally filtered by student.

        Args:
            assignment_id: Assignment ID.
            user_id: Filter by student user ID (optional).
            as_user_id: The user ID of the person making the request (for access control).
            page: Page number, default 1.
            per_page: Items per page, default 20, max 100.

        Returns:
            Dictionary with provisional grades list and pagination info.
        """
        per_page = min(per_page, 100)
        assignment = self._get_assignment(assignment_id)

        # Access control: students cannot see provisional grades before publication
        if as_user_id is not None:
            is_student = any(
                e.user_id == as_user_id and e.course_id == assignment.course_id
                and e.type == "StudentEnrollment" and e.state in ("active", "invited")
                for e in self.config.enrollments.values()
            )
            is_instructor = any(
                e.user_id == as_user_id and e.course_id == assignment.course_id
                and e.state == "active" and e.type in ("TeacherEnrollment", "TaEnrollment")
                for e in self.config.enrollments.values()
            )
            is_final_grader = as_user_id == assignment.final_grader_id

            # Students (non-instructors) cannot see any provisional grades before final grade is posted
            if is_student and not is_instructor and not is_final_grader:
                # Check if a final grade has been posted for this student
                final_posted = any(
                    p.assignment_id == assignment_id and p.user_id == user_id and p.final
                    for p in self.config.provisional_grades.values()
                ) if user_id else any(
                    p.assignment_id == assignment_id and p.final
                    for p in self.config.provisional_grades.values()
                )
                if not final_posted:
                    return {"provisional_grades": [], "page": page,
                            "per_page": per_page, "total": 0}

        results = []
        for pg in self.config.provisional_grades.values():
            if pg.assignment_id != assignment_id:
                continue
            if user_id and pg.user_id != user_id:
                continue
            results.append(pg)

        results.sort(key=lambda p: p.created_at)
        items = self._paginate(results, page, per_page)

        # Conditionally hide grader_id when anonymous_grading is true and final grade not posted
        data = []
        for pg in items:
            item = pg.model_dump()
            if assignment.anonymous_grading:
                # Check if final grade has been posted for this student
                final_posted = any(
                    p.assignment_id == assignment_id and p.user_id == pg.user_id and p.final
                    for p in self.config.provisional_grades.values()
                )
                if not final_posted:
                    # Hide grader identity
                    item.pop("grader_id", None)
            data.append(item)

        return {"provisional_grades": data, "page": page,
                "per_page": per_page, "total": len(results)}

    # -----------------------------------------------------------------------
    # Tools: Submission Comments
    # -----------------------------------------------------------------------

    @tool
    def add_submission_comment(self, assignment_id: str, user_id: str,
                               comment: str, attempt: int = None) -> dict:
        """Adds a comment to a submission.

        Args:
            assignment_id: Assignment ID.
            user_id: Student user ID.
            comment: Comment text, max 65536 chars.
            attempt: Related attempt number (optional).

        Returns:
            SubmissionComment object as a dictionary.
        """
        assignment = self._get_assignment(assignment_id)
        self._auto_conclude_expired_enrollments(assignment.course_id)
        sub = self._get_submission(assignment_id, user_id)
        if sub is None:
            raise ValueError(f"No submission found for assignment {assignment_id} and user {user_id}")

        comment_id = _generate_id("cmt_", self.config.submission_comments)
        sc = SubmissionComment(
            comment_id=comment_id,
            submission_id=sub.submission_id,
            author_id=user_id,
            comment=comment,
            attempt=attempt,
            created_at=self._ts(),
        )
        self.config.submission_comments[comment_id] = sc
        return sc.model_dump()

    # -----------------------------------------------------------------------
    # Tools: Grade Computation
    # -----------------------------------------------------------------------

    @tool
    def compute_grades(self, course_id: str) -> dict:
        """Recalculates scores for all active student enrollments in a course.

        Args:
            course_id: Course ID.

        Returns:
            Summary dictionary.
        """
        course = self._get_course(course_id)

        # Auto-conclude expired enrollments if restrict_enrollments_to_course_dates is true
        auto_concluded = self._auto_conclude_expired_enrollments(course_id)

        # Auto-grade missing submissions
        for asn in self.config.assignments.values():
            if asn.course_id != course_id:
                continue
            if not asn.published:
                continue
            if asn.grading_type == "not_graded":
                continue

            # For each active student enrollment
            for enr in self._active_student_enrollments_for_course(course_id):
                sub = self._get_submission(asn.assignment_id, enr.user_id)
                if sub and sub.workflow_state != "unsubmitted":
                    continue
                if sub and sub.excused:
                    continue

                # Check if past due
                if self._is_past_due(asn, enr.user_id):
                    sub_key = self._submission_key(asn.assignment_id, enr.user_id)
                    if sub is None:
                        sub = Submission(
                            submission_id=sub_key,
                            assignment_id=asn.assignment_id,
                            user_id=enr.user_id,
                            attempt=1,
                            workflow_state="submitted",
                            score=0.0,
                            grade="0",
                            submitted_at=self._ts(),
                            late=True,
                            created_at=self._ts(),
                        )
                        self.config.submissions[sub_key] = sub
                    else:
                        sub.score = 0.0
                        sub.grade = "0"
                        sub.workflow_state = "submitted"

        # Recalculate all student enrollments
        updated = 0
        for enr in self.config.enrollments.values():
            if enr.course_id == course_id and enr.type == "StudentEnrollment" and enr.state in ("active", "invited"):
                self._update_enrollment_grades(enr)
                updated += 1

        return {
            "success": True,
            "course_id": course_id,
            "enrollments_updated": updated,
            "enrollments_auto_concluded": auto_concluded,
        }

    @tool
    def create_grading_period(self, course_id: str, title: str,
                              start_date: str, end_date: str,
                              weight: float = None, is_closed: bool = False) -> dict:
        """Creates a grading period within a course.

        Args:
            course_id: Course ID.
            title: Period name, 1-255 chars.
            start_date: ISO 8601 date, start of period.
            end_date: ISO 8601 date, after start_date.
            weight: Optional period weight, 0-100.
            is_closed: Whether grades can be changed, default false.

        Returns:
            GradingPeriod object as a dictionary.
        """
        course = self._get_course(course_id)

        # Validate dates
        start_dt = _parse_iso(start_date + "T00:00:00Z")
        end_dt = _parse_iso(end_date + "T00:00:00Z")
        if start_dt and end_dt and start_dt >= end_dt:
            raise ValueError("start_date must be before end_date")

        # Optional: title uniqueness within course
        for gp in self.config.grading_periods.values():
            if gp.course_id == course_id and gp.title == title:
                raise ValueError(f"Grading period title '{title}' already exists in course {course_id}")

        if weight is not None and (weight < 0 or weight > 100):
            raise ValueError("weight must be between 0 and 100")

        period_id = _generate_id("grd_", self.config.grading_periods)
        period = GradingPeriod(
            period_id=period_id,
            course_id=course_id,
            title=title,
            start_date=start_date,
            end_date=end_date,
            weight=weight,
            is_closed=is_closed,
        )
        self.config.grading_periods[period_id] = period
        return period.model_dump()

    @tool
    def get_grading_period_scores(self, course_id: str, user_id: str,
                                  grading_period_id: str) -> dict:
        """Returns scores scoped to a specific grading period for a student in a course.

        Args:
            course_id: Course ID.
            user_id: User ID.
            grading_period_id: Grading period ID.

        Returns:
            Dictionary with period scores.
        """
        course = self._get_course(course_id)
        user = self._get_user(user_id)
        period = self._get_grading_period(grading_period_id)

        period_start = _parse_iso(period.start_date + "T00:00:00Z")
        period_end = _parse_iso(period.end_date + "T00:00:00Z")

        if not period_start or not period_end:
            raise ValueError("Grading period must have valid start_date and end_date")

        total_earned = 0.0
        total_possible = 0.0
        assignment_scores = []

        for asn in self.config.assignments.values():
            if asn.course_id != course_id:
                continue
            if asn.omit_from_final_grade:
                continue

            # Check if assignment's due_at falls within the grading period
            due_dt = _parse_iso(asn.due_at)
            if not due_dt:
                continue
            if due_dt < period_start or due_dt > period_end:
                continue

            sub = self._get_submission(asn.assignment_id, user_id)
            if sub and sub.excused:
                continue

            score = None
            if sub and sub.score is not None:
                score = sub.score
            elif asn.published and self._is_past_due(asn, user_id):
                score = 0.0

            if score is not None:
                total_earned += score
                total_possible += asn.points_possible
                assignment_scores.append({
                    "assignment_id": asn.assignment_id,
                    "name": asn.name,
                    "score": score,
                    "points_possible": asn.points_possible,
                })

        current_score = (total_earned / total_possible * 100) if total_possible > 0 else None

        return {
            "grading_period_id": grading_period_id,
            "title": period.title,
            "user_id": user_id,
            "course_id": course_id,
            "current_score": round(current_score, 2) if current_score is not None else None,
            "current_grade": self._score_to_letter_grade(current_score) if current_score is not None else None,
            "total_earned": total_earned,
            "total_possible": total_possible,
            "assignments": assignment_scores,
        }


TOOL_CLASS = LearnHub
