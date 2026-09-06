from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference constants
# ---------------------------------------------------------------------------
VALID_STATUS_CODES = {"AC", "AR", "IN", "RV", "SC", "SE", "TE", "VS"}
VALID_ACTIVITY_TYPES = {"assignment", "practice_quiz", "simulated_exam", "flashcard_session"}
MATERIAL_TYPES = [
    "online_course",
    "printable_study_outline",
    "practice_quiz",
    "mobile_app",
    "flashcards",
    "simulated_exam",
]
CHECKLIST_TEMPLATE = [
    ("license_active", "license", "Michigan Adjuster for the Insured license active (AC)"),
    ("state_exam_passed", "exam", "Michigan Public Adjuster state exam passed (71%)"),
    ("enrollment_complete", "enrollment", "Enrolled in the NAPIA/The Institutes CPPA program"),
    ("course_AIC_304", "education", "AIC 304 course credit earned"),
    ("course_AINS_101", "education", "AINS 101 course credit earned"),
    ("course_ETHICS", "education", "Ethics course credit earned"),
    ("course_SPPA_300", "education", "SPPA 300 course credit earned (awards CPPA)"),
]
CHECKLIST_ORDER = [item[0] for item in CHECKLIST_TEMPLATE]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
NPN_RE = re.compile(r"^\d{6,7}$")
SYSTEM_ID_RE = re.compile(r"^\d{7}$")
INSTITUTES_PASSING = 70


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------
class Assignment(BaseModel):
    """A single SPPA 300 assignment entry."""
    assignment_number: int = Field(..., ge=1, description="SPPA 300 assignment number (1-7)")
    title: str = Field(..., description="Assignment title")
    minutes: int = Field(..., ge=0, description="Estimated minutes to complete the assignment")


class Candidate(BaseModel):
    """The person pursuing the CPPA designation."""
    candidate_id: str = Field(..., description="Internal candidate ID")
    full_name: str = Field(..., description="Legal name used on NIPR, PSI, and The Institutes records")
    date_of_birth: str = Field(..., description="ISO date of birth; must show age at least 18 at creation")
    npn: Optional[str] = Field(default=None, description="National Producer Number from NIPR (6-7 digits)")
    michigan_system_id: Optional[str] = Field(default=None, description="Seven-digit Michigan System ID")
    email: str = Field(..., description="Valid contact email")
    license_id: Optional[str] = Field(default=None, description="Linked Michigan license record ID")


class MichiganLicense(BaseModel):
    """The Michigan public-adjuster license that is the CPPA prerequisite."""
    license_id: str = Field(..., description="Internal license record ID")
    candidate_id: str = Field(..., description="Owning candidate ID")
    application_id: Optional[str] = Field(default=None, description="NIPR Electronic Resident Licensing application ID")
    license_number: Optional[str] = Field(default=None, description="State license number; null before issuance")
    license_type: str = Field(default="adjuster_for_the_insured", description="Fixed license type: public adjuster")
    line_of_authority: str = Field(default="Fire and other hazards", description="Fixed line of authority")
    status: str = Field(default="IN", description="DIFS status code: AC, AR, IN, RV, SC, SE, TE, or VS")
    status_effective_date: Optional[str] = Field(default=None, description="Date/time the current status took effect")
    effective_date: Optional[str] = Field(default=None, description="License effective date")
    expiration_date: Optional[str] = Field(default=None, description="Annual expiration date; always March 31")
    application_expires_at: Optional[str] = Field(default=None, description="NIPR application expiry; 180 days after entry")
    application_date: Optional[str] = Field(default=None, description="NIPR ERL application date")
    renewal_window_open: Optional[str] = Field(default=None, description="Derived annual renewal open date, February 1")
    renewal_window_close: Optional[str] = Field(default=None, description="Derived annual renewal close date, March 31")


class LicenseRecord(BaseModel):
    """A single license record returned by a NIPR PDB-style lookup."""
    state: str = Field(default="MI", description="State code")
    license_type: str = Field(default="Adjuster for the Insured", description="License type name")
    status: str = Field(..., description="DIFS status code")
    effective_date: str = Field(..., description="License effective date")
    expiration_date: str = Field(..., description="License expiration date")


class LicenseVerification(BaseModel):
    """A snapshot of a NIPR PDB-style license lookup."""
    verification_id: str = Field(..., description="Internal snapshot ID")
    candidate_id: str = Field(..., description="Owning candidate ID")
    npn: str = Field(..., description="NPN used as the lookup key")
    verified_at: str = Field(..., description="When the lookup ran")
    records: List[LicenseRecord] = Field(default_factory=list, description="License records returned by the lookup")
    verified_status: str = Field(..., description="active, not_active, or not_found")


class TargetWindow(BaseModel):
    """Snapshot of an assigned quarterly testing window on an enrollment."""
    window_id: str = Field(..., description="e.g. 2026_Q1")
    quarter: str = Field(..., description="Q1, Q2, Q3, or Q4")
    opens: str = Field(..., description="Window open date")
    closes: str = Field(..., description="Window nominal close date")
    closes_at: str = Field(..., description="Window close timestamp (ET, weekend-extended)")


class ProgramEnrollment(BaseModel):
    """Enrollment in the four-course NAPIA/The Institutes CPPA program."""
    enrollment_id: str = Field(..., description="Internal enrollment ID")
    candidate_id: str = Field(..., description="Owning candidate ID")
    target_designation: str = Field(default="CPPA", description="Target designation")
    status: str = Field(default="enrolled", description="enrolled, active, completed, draft, or expired")
    enrolled_at: str = Field(..., description="Timestamp when enrollment was finalized")
    target_window: Optional[TargetWindow] = Field(default=None, description="Assigned quarterly exam window snapshot")
    enrollment_cutoff: str = Field(..., description="Month-end enrollment cutoff date (last day of month before window opens)")
    early_purchase_eligible: bool = Field(default=False, description="Whether exam early pricing applies to this enrollment")
    courses_required: int = Field(default=4, description="Number of courses required for CPPA")
    credits_expire_on: Optional[str] = Field(default=None, description="Credits expiry date (10 years after exam completion, for credits on/after 2026-07-01)")
    purchased_courses: List[str] = Field(default_factory=list, description="Course codes whose materials were purchased for this enrollment")


class Course(BaseModel):
    """Static catalog entry for one CPPA course."""
    course_code: str = Field(..., description="AIC_304, AINS_101, SPPA_300, or ETHICS")
    title: str = Field(..., description="Course title")
    materials_price_usd: int = Field(..., ge=0, description="Materials price in USD")
    exam_fee_standard_usd: int = Field(..., ge=0, description="Standard exam fee in USD")
    exam_fee_early_usd: int = Field(..., ge=0, description="Early exam fee in USD (standard minus 80)")
    typical_weeks: str = Field(..., description="Typical course duration")
    required_for: List[str] = Field(default_factory=list, description="Designations the course credits toward")
    assignments: List[Assignment] = Field(default_factory=list, description="SPPA 300 assignment entries; empty for other courses")


class ExamWindow(BaseModel):
    """A The Institutes quarterly virtual testing window."""
    window_id: str = Field(..., description="e.g. 2026_Q1")
    quarter: str = Field(..., description="Q1, Q2, Q3, or Q4")
    opens: str = Field(..., description="Window open date")
    closes: str = Field(..., description="Window nominal close date")
    closes_at: str = Field(..., description="Window close timestamp 23:59 ET; weekend closures extend to next business day")
    open: bool = Field(default=False, description="Whether now is between opens and closes_at")


class StateExam(BaseModel):
    """The Michigan public-adjuster exam scheduled through PSI."""
    exam_id: str = Field(..., description="Internal exam record ID")
    candidate_id: str = Field(..., description="Owning candidate ID")
    exam_name: str = Field(default="Adjuster for the Insured (Public Adjuster)", description="Fixed DIFS exam line")
    total_questions: int = Field(default=100, description="Fixed question count")
    time_limit_minutes: int = Field(default=120, description="Fixed time limit in minutes")
    passing_score_pct: int = Field(default=71, description="Fixed passing score percentage")
    fee_usd: int = Field(default=41, description="PSI exam fee in USD")
    test_center: str = Field(default="Virtual/PSI site", description="PSI site or virtual location")
    scheduled_at: str = Field(..., description="PSI reservation time")
    confirmation_number: str = Field(..., description="PSI-style confirmation number")
    result: Optional[str] = Field(default=None, description="pass, fail, no_show, or null before taken")
    score_pct: Optional[float] = Field(default=None, description="Raw score percentage; null until recorded")
    taken_at: Optional[str] = Field(default=None, description="When the result was recorded")


class InstitutesExam(BaseModel):
    """A registered The Institutes virtual exam for one course in one window."""
    registration_id: str = Field(..., description="Internal registration ID")
    enrollment_id: str = Field(..., description="Owning enrollment ID")
    course_code: str = Field(..., description="Course being examined")
    window_id: str = Field(..., description="Testing window it is registered in")
    purchased_at: Optional[str] = Field(default=None, description="Purchase timestamp; null when unpaid")
    purchased_before_window: Optional[bool] = Field(default=None, description="Whether purchased before the window opened")
    fee_usd: Optional[int] = Field(default=None, description="Exam fee paid; null when unpaid")
    transfer_fee_usd: Optional[int] = Field(default=None, description="Non-refundable transfer fee paid")
    status: str = Field(default="registered", description="registered, transferred, passed, failed, or expired")
    attempt_number: int = Field(default=1, description="Current attempt number for the course in the last 12 months")
    attempts_in_12_months: int = Field(default=1, description="Total attempts for the course in the last 12 months including this registration")
    score_pct: Optional[float] = Field(default=None, description="Exam score percentage; null until recorded")
    completed_at: Optional[str] = Field(default=None, description="When the exam was completed; null until recorded")


class StudyMaterial(BaseModel):
    """A tracked study asset per course."""
    material_id: str = Field(..., description="Internal material ID")
    enrollment_id: str = Field(..., description="Owning enrollment ID")
    course_code: str = Field(..., description="Owning course")
    material_type: str = Field(..., description="Material type")
    status: str = Field(default="not_started", description="not_started, in_progress, or completed")
    notes: Optional[str] = Field(default=None, description="Optional user notes; null otherwise")


class StudyActivity(BaseModel):
    """A logged study event such as an assignment, practice quiz, simulated exam, or flashcard session."""
    activity_id: str = Field(..., description="Internal activity ID")
    enrollment_id: str = Field(..., description="Owning enrollment ID")
    course_code: str = Field(..., description="Course the activity belongs to")
    activity_type: str = Field(..., description="assignment, practice_quiz, simulated_exam, or flashcard_session")
    assignment_number: Optional[int] = Field(default=None, description="SPPA 300 assignment number 1-7; null otherwise")
    score_pct: Optional[float] = Field(default=None, description="Quiz or simulated exam score; null otherwise")
    completed_at: str = Field(..., description="When the study event was logged")


class ChecklistItem(BaseModel):
    """A prerequisite-checklist row."""
    item_id: str = Field(..., description="Checklist item ID")
    category: str = Field(..., description="license, education, exam, or enrollment")
    label: str = Field(..., description="Human-readable requirement")
    required: bool = Field(default=True, description="Whether the item is required")
    status: str = Field(default="not_satisfied", description="not_satisfied, satisfied, waived, or in_progress")
    satisfied_at: Optional[str] = Field(default=None, description="Timestamp when satisfied; null otherwise")


class CPPAWorkspaceState(BaseModel):
    """Top-level state model holding the complete Michigan CPPA workspace."""
    current_time: str = Field(default="2025-12-20T09:14:00Z", description="Current time as an ISO-8601 string")
    id_counter: int = Field(default=1000, ge=0, description="Deterministic ID counter for generated identifiers")
    candidates: Dict[str, Candidate] = Field(default_factory=dict, description="Candidates keyed by candidate_id")
    licenses: Dict[str, MichiganLicense] = Field(default_factory=dict, description="Michigan licenses keyed by license_id")
    verifications: Dict[str, LicenseVerification] = Field(default_factory=dict, description="License verification snapshots keyed by verification_id")
    enrollments: Dict[str, ProgramEnrollment] = Field(default_factory=dict, description="Program enrollments keyed by enrollment_id")
    courses: Dict[str, Course] = Field(default_factory=dict, description="Static course catalog keyed by course_code")
    exam_windows: Dict[str, ExamWindow] = Field(default_factory=dict, description="Quarterly exam windows keyed by window_id")
    state_exams: Dict[str, StateExam] = Field(default_factory=dict, description="State exams keyed by exam_id")
    institutes_exams: Dict[str, InstitutesExam] = Field(default_factory=dict, description="Institutes exam registrations keyed by registration_id")
    study_materials: Dict[str, StudyMaterial] = Field(default_factory=dict, description="Study materials keyed by material_id")
    study_activities: Dict[str, StudyActivity] = Field(default_factory=dict, description="Study activities keyed by activity_id")
    checklists: Dict[str, Dict[str, ChecklistItem]] = Field(default_factory=dict, description="Checklist items keyed by candidate_id then item_id")


DATABASE_SCHEMA = [
    Assignment,
    Candidate,
    MichiganLicense,
    LicenseRecord,
    LicenseVerification,
    TargetWindow,
    ProgramEnrollment,
    Course,
    ExamWindow,
    StateExam,
    InstitutesExam,
    StudyMaterial,
    StudyActivity,
    ChecklistItem,
    CPPAWorkspaceState,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------
class MichiganCPPAWorkspace:
    """Career-development workspace for the CPPA designation on the Michigan track."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CPPAWorkspaceState(**config)
        if not self.config.courses:
            self.config.courses = self._build_courses()
        if not self.config.exam_windows:
            self.config.exam_windows = self._build_windows()
        self._refresh_window_open()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _error(self, code: str, message: str) -> dict:
        return {"error": {"code": code, "message": message}}

    def _now(self) -> str:
        return self.config.current_time

    def _parse_dt(self, s: str) -> datetime:
        if not isinstance(s, str):
            raise ValueError("datetime value must be a string")
        s = s.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            try:
                dt = datetime.fromisoformat(s + "T00:00:00")
            except ValueError:
                raise ValueError(f"Invalid datetime: {s}")
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    def _parse_date(self, s: str) -> date:
        return self._parse_dt(s).date()

    def _today(self) -> date:
        return self._parse_date(self._now())

    def _fmt_dt(self, dt: datetime) -> str:
        if dt.tzinfo is not None and dt.utcoffset() is not None and dt.utcoffset().total_seconds() == 0:
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        return dt.isoformat()

    def _next_id(self, prefix: str) -> str:
        n = self.config.id_counter
        self.config.id_counter += 1
        return f"{prefix}-{n}"

    def _next_seq(self) -> int:
        n = self.config.id_counter
        self.config.id_counter += 1
        return n

    def _get_candidate(self, candidate_id: str) -> Optional[Candidate]:
        return self.config.candidates.get(candidate_id)

    def _get_license(self, candidate_id: str) -> Optional[MichiganLicense]:
        candidate = self.config.candidates.get(candidate_id)
        if candidate is not None and candidate.license_id:
            lic = self.config.licenses.get(candidate.license_id)
            if lic is not None:
                return lic
        for lid in sorted(self.config.licenses.keys()):
            lic = self.config.licenses[lid]
            if lic.candidate_id == candidate_id:
                return lic
        return None

    def _ensure_checklist(self, candidate_id: str) -> None:
        if candidate_id not in self.config.checklists:
            self.config.checklists[candidate_id] = {}
        items = self.config.checklists[candidate_id]
        if not items:
            for item_id, category, label in CHECKLIST_TEMPLATE:
                items[item_id] = ChecklistItem(item_id=item_id, category=category, label=label)

    def _checklist_status(self, candidate_id: str, item_id: str) -> str:
        items = self.config.checklists.get(candidate_id)
        if not items:
            return "not_satisfied"
        item = items.get(item_id)
        return item.status if item is not None else "not_satisfied"

    def _set_checklist(self, candidate_id: Optional[str], item_id: str, status: str, satisfied_at: Optional[str]) -> None:
        if candidate_id is None:
            return
        self._ensure_checklist(candidate_id)
        item = self.config.checklists[candidate_id][item_id]
        item.status = status
        item.satisfied_at = satisfied_at

    def _nth_weekday(self, year: int, month: int, weekday: int, n: int) -> date:
        first = date(year, month, 1)
        first_weekday = (weekday - first.weekday()) % 7
        return first + timedelta(days=first_weekday + (n - 1) * 7)

    def _et_offset(self, d: date) -> str:
        second_sun_mar = self._nth_weekday(d.year, 3, 6, 2)
        first_sun_nov = self._nth_weekday(d.year, 11, 6, 1)
        if second_sun_mar <= d < first_sun_nov:
            return "-04:00"
        return "-05:00"

    def _is_window_open(self, opens: str, closes_at: str, now_dt: datetime) -> bool:
        return self._parse_dt(opens) <= now_dt <= self._parse_dt(closes_at)

    def _refresh_window_open(self) -> None:
        now_dt = self._parse_dt(self._now())
        for w in self.config.exam_windows.values():
            w.open = self._is_window_open(w.opens, w.closes_at, now_dt)

    def _build_courses(self) -> Dict[str, Course]:
        sppa_assignments = [
            Assignment(assignment_number=1, title="The Evolving Role of the Claims Professional", minutes=30),
            Assignment(assignment_number=2, title="Assessing, Investigating, and Documenting Claims", minutes=35),
            Assignment(assignment_number=3, title="Making Final Claims Determinations", minutes=20),
            Assignment(assignment_number=4, title="Settling, Negotiating, and Litigating Claims", minutes=30),
            Assignment(assignment_number=5, title="Leveraging Claims Data", minutes=25),
            Assignment(assignment_number=6, title="Confronting Insurance Fraud", minutes=15),
            Assignment(assignment_number=7, title="Making Ethical Claims Decisions", minutes=30),
        ]
        return {
            "AIC_304": Course(
                course_code="AIC_304",
                title="Successfully Evaluating Property Claims",
                materials_price_usd=389,
                exam_fee_standard_usd=399,
                exam_fee_early_usd=319,
                typical_weeks="4-6",
                required_for=["CPPA"],
            ),
            "AINS_101": Course(
                course_code="AINS_101",
                title="Increasing Your Insurance IQ",
                materials_price_usd=389,
                exam_fee_standard_usd=399,
                exam_fee_early_usd=319,
                typical_weeks="4-6",
                required_for=["CPPA"],
            ),
            "SPPA_300": Course(
                course_code="SPPA_300",
                title="Navigating Claims as a Public Adjuster",
                materials_price_usd=389,
                exam_fee_standard_usd=399,
                exam_fee_early_usd=319,
                typical_weeks="4-6",
                required_for=["CPPA"],
                assignments=sppa_assignments,
            ),
            "ETHICS": Course(
                course_code="ETHICS",
                title="Ethical Decision Making in Risk and Insurance",
                materials_price_usd=0,
                exam_fee_standard_usd=0,
                exam_fee_early_usd=0,
                typical_weeks="1-2",
                required_for=["CPPA"],
            ),
        }

    def _build_windows(self) -> Dict[str, ExamWindow]:
        year = self._parse_dt(self._now()).year
        windows: Dict[str, ExamWindow] = {}
        quarters = [
            ("Q1", 1, 15, 3, 15),
            ("Q2", 4, 15, 6, 15),
            ("Q3", 7, 15, 9, 15),
            ("Q4", 10, 15, 12, 15),
        ]
        for y in range(year - 1, year + 6):
            for q, open_m, open_d, close_m, close_d in quarters:
                opens = date(y, open_m, open_d)
                closes = date(y, close_m, close_d)
                close_actual = closes
                if close_actual.weekday() >= 5:
                    close_actual += timedelta(days=7 - close_actual.weekday())
                closes_at = f"{close_actual.isoformat()}T23:59:00{self._et_offset(close_actual)}"
                window_id = f"{y}_{q}"
                windows[window_id] = ExamWindow(
                    window_id=window_id,
                    quarter=q,
                    opens=opens.isoformat(),
                    closes=closes.isoformat(),
                    closes_at=closes_at,
                    open=False,
                )
        return windows

    def _cutoff_for_window(self, w: ExamWindow) -> str:
        opens = self._parse_date(w.opens)
        if opens.month == 1:
            cutoff = date(opens.year - 1, 12, 31)
        else:
            cutoff = date(opens.year, opens.month, 1) - timedelta(days=1)
        return cutoff.isoformat()

    def _next_march31_after(self, d: date) -> date:
        mar31 = date(d.year, 3, 31)
        if d < mar31:
            return mar31
        return date(d.year + 1, 3, 31)

    def _license_dict(self, lic: MichiganLicense) -> dict:
        return {
            "license_id": lic.license_id,
            "license_number": lic.license_number,
            "license_type": lic.license_type,
            "line_of_authority": lic.line_of_authority,
            "status": lic.status,
            "status_effective_date": lic.status_effective_date,
            "effective_date": lic.effective_date,
            "expiration_date": lic.expiration_date,
            "application_expires_at": lic.application_expires_at,
            "renewal_window_open": lic.renewal_window_open,
            "renewal_window_close": lic.renewal_window_close,
        }

    def _count_attempts_12mo(self, enrollment_id: str, course_code: str) -> int:
        now_dt = self._parse_dt(self._now())
        cutoff = now_dt - timedelta(days=365)
        count = 0
        for reg in self.config.institutes_exams.values():
            if reg.enrollment_id == enrollment_id and reg.course_code == course_code and reg.status in ("passed", "failed") and reg.completed_at:
                if self._parse_dt(reg.completed_at) >= cutoff:
                    count += 1
        return count

    def _count_attempts_window(self, enrollment_id: str, course_code: str, window_id: str) -> int:
        count = 0
        for reg in self.config.institutes_exams.values():
            if reg.enrollment_id == enrollment_id and reg.course_code == course_code and reg.window_id == window_id and reg.status in ("passed", "failed"):
                count += 1
        return count

    def _distinct_courses_in_window(self, window_id: str) -> set:
        courses = set()
        for reg in self.config.institutes_exams.values():
            if reg.window_id == window_id and reg.status in ("registered", "transferred", "passed", "failed"):
                courses.add(reg.course_code)
        return courses

    def _fee_for_course(self, course_code: str, early: bool) -> int:
        course = self.config.courses[course_code]
        return course.exam_fee_early_usd if early else course.exam_fee_standard_usd

    def _registration_dict(self, reg: InstitutesExam) -> dict:
        result = {
            "registration_id": reg.registration_id,
            "enrollment_id": reg.enrollment_id,
            "course_code": reg.course_code,
            "window_id": reg.window_id,
            "purchased_at": reg.purchased_at,
            "purchased_before_window": reg.purchased_before_window,
            "fee_usd": reg.fee_usd,
            "status": reg.status,
            "attempt_number": reg.attempt_number,
            "attempts_in_12_months": reg.attempts_in_12_months,
        }
        if reg.transfer_fee_usd is not None:
            result["transfer_fee_usd"] = reg.transfer_fee_usd
        return result

    def _next_window(self, window_id: str) -> Optional[ExamWindow]:
        current = self.config.exam_windows.get(window_id)
        if current is None:
            return None
        current_opens = self._parse_date(current.opens)
        ordered = sorted(self.config.exam_windows.values(), key=lambda w: (self._parse_date(w.opens), w.window_id))
        for w in ordered:
            if self._parse_date(w.opens) > current_opens:
                return w
        return None

    def _transfer_deadline(self, w: ExamWindow) -> datetime:
        close_date = self._parse_date(w.closes_at)
        deadline_str = f"{close_date.isoformat()}T18:00:00{self._et_offset(close_date)}"
        return self._parse_dt(deadline_str)

    def _material_for(self, enrollment_id: str, course_code: str, material_type: str) -> Optional[StudyMaterial]:
        for mat in self.config.study_materials.values():
            if mat.enrollment_id == enrollment_id and mat.course_code == course_code and mat.material_type == material_type:
                return mat
        return None

    def _material_type_for(self, activity_type: str) -> str:
        if activity_type == "assignment":
            return "online_course"
        if activity_type == "practice_quiz":
            return "practice_quiz"
        if activity_type == "simulated_exam":
            return "simulated_exam"
        return "flashcards"

    def _count_completed_assignments(self, enrollment_id: str, course_code: str) -> int:
        nums = set()
        for act in self.config.study_activities.values():
            if act.enrollment_id == enrollment_id and act.course_code == course_code and act.activity_type == "assignment" and act.assignment_number is not None:
                nums.add(act.assignment_number)
        return len(nums)

    def _practice_quiz_avg(self, enrollment_id: str, course_code: str) -> Optional[float]:
        scores = []
        for act in self.config.study_activities.values():
            if act.enrollment_id == enrollment_id and act.course_code == course_code and act.activity_type == "practice_quiz" and act.score_pct is not None:
                scores.append(act.score_pct)
        if not scores:
            return None
        return float(round(sum(scores) / len(scores)))

    def _simulated_exam_status(self, enrollment_id: str, course_code: str) -> dict:
        count = 0
        for act in self.config.study_activities.values():
            if act.enrollment_id == enrollment_id and act.course_code == course_code and act.activity_type == "simulated_exam":
                count += 1
        return {"status": "taken" if count > 0 else "not_taken", "attempts_used": count}

    def _all_cppa_prereqs_satisfied(self, candidate_id: str) -> bool:
        for item_id in ["license_active", "state_exam_passed", "enrollment_complete",
                        "course_AIC_304", "course_AINS_101", "course_ETHICS", "course_SPPA_300"]:
            if self._checklist_status(candidate_id, item_id) != "satisfied":
                return False
        return True

    def _date_plus_years(self, d: date, years: int) -> date:
        try:
            return date(d.year + years, d.month, d.day)
        except ValueError:
            return date(d.year + years, d.month, 28)

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------
    @tool
    def create_candidate(self, full_name: str, date_of_birth: str, email: str, npn: str = None, michigan_system_id: str = None) -> dict:
        """Create a candidate for the CPPA Michigan track.

        Args:
            full_name: Legal name on credentialing records.
            date_of_birth: ISO date; must be at least 18 years before today.
            email: Valid contact email.
            npn: Optional National Producer Number (6-7 digits).
            michigan_system_id: Optional seven-digit Michigan System ID.

        Returns:
            The created candidate object.
        """
        if not full_name or not str(full_name).strip():
            return self._error("INVALID_FULL_NAME", "full_name is required.")
        if not EMAIL_RE.match(email or ""):
            return self._error("INVALID_EMAIL", "A valid email address is required.")
        try:
            dob = self._parse_date(date_of_birth)
        except Exception:
            return self._error("INVALID_DATE_OF_BIRTH", "date_of_birth must be a valid ISO date.")
        today = self._today()
        age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
        if age < 18:
            return self._error("CANDIDATE_UNDER_AGE", "Applicant must be at least 18 years old.")
        if npn is not None and not NPN_RE.match(npn):
            return self._error("INVALID_NPN", "NPN must be 6 or 7 digits.")
        if michigan_system_id is not None and not SYSTEM_ID_RE.match(michigan_system_id):
            return self._error("INVALID_SYSTEM_ID", "Michigan System ID must be 7 digits.")
        candidate_id = self._next_id("C")
        candidate = Candidate(
            candidate_id=candidate_id,
            full_name=str(full_name).strip(),
            date_of_birth=dob.isoformat(),
            email=str(email).strip(),
            npn=npn,
            michigan_system_id=michigan_system_id,
        )
        self.config.candidates[candidate_id] = candidate
        self._ensure_checklist(candidate_id)
        return {
            "candidate_id": candidate.candidate_id,
            "full_name": candidate.full_name,
            "date_of_birth": candidate.date_of_birth,
            "email": candidate.email,
            "npn": candidate.npn,
            "michigan_system_id": candidate.michigan_system_id,
        }

    @tool
    def enroll_program(self, candidate_id: str, target_window: str = None) -> dict:
        """Enroll a candidate in the CPPA designation program and assign a quarterly window.

        Args:
            candidate_id: Existing candidate from create_candidate.
            target_window: Optional window_id override; must be a future window.

        Returns:
            The created enrollment with assigned window, cutoff, and early-purchase flag.
        """
        candidate = self._get_candidate(candidate_id)
        if candidate is None:
            return self._error("CANDIDATE_NOT_FOUND", "No candidate exists for candidate_id.")
        today = self._today()
        future_windows = [w for w in self.config.exam_windows.values() if self._parse_date(w.opens) > today]
        future_windows.sort(key=lambda w: (self._parse_date(w.opens), w.window_id))
        if target_window is not None:
            w = self.config.exam_windows.get(target_window)
            if w is None:
                return self._error("INVALID_WINDOW", f"Unknown testing window: {target_window}")
            if self._parse_date(w.opens) <= today:
                return self._error("TARGET_WINDOW_ALREADY_OPEN",
                                   "Choose a future testing window; enroll before the month-end cutoff to keep early pricing.")
            chosen = w
            cutoff = self._cutoff_for_window(chosen)
            early = today <= self._parse_date(cutoff)
        else:
            if not future_windows:
                return self._error("NO_WINDOW_AVAILABLE", "No future testing windows are available.")
            first = future_windows[0]
            first_cutoff = self._cutoff_for_window(first)
            if today <= self._parse_date(first_cutoff):
                chosen = first
                cutoff = first_cutoff
                early = True
            else:
                chosen = future_windows[1] if len(future_windows) > 1 else first
                cutoff = self._cutoff_for_window(chosen)
                early = False
        enrollment_id = self._next_id("ENR")
        target = TargetWindow(
            window_id=chosen.window_id,
            quarter=chosen.quarter,
            opens=chosen.opens,
            closes=chosen.closes,
            closes_at=chosen.closes_at,
        )
        enrollment = ProgramEnrollment(
            enrollment_id=enrollment_id,
            candidate_id=candidate_id,
            target_designation="CPPA",
            status="enrolled",
            enrolled_at=self._now(),
            target_window=target,
            enrollment_cutoff=cutoff,
            early_purchase_eligible=early,
            courses_required=4,
            credits_expire_on=None,
        )
        self.config.enrollments[enrollment_id] = enrollment
        self._set_checklist(candidate_id, "enrollment_complete", "satisfied", self._now())
        return {
            "enrollment_id": enrollment_id,
            "candidate_id": candidate_id,
            "target_designation": "CPPA",
            "status": "enrolled",
            "enrolled_at": self._now(),
            "target_window": target.model_dump(),
            "enrollment_cutoff": cutoff,
            "early_purchase_eligible": early,
            "courses_required": 4,
            "credits_expire_on": None,
        }

    @tool
    def purchase_course_materials(self, enrollment_id: str, course_code: str) -> dict:
        """Buy study materials for one CPPA course and materialize the six trackable rows.

        Args:
            enrollment_id: Enrollment returned by enroll_program.
            course_code: AIC_304, AINS_101, SPPA_300, or ETHICS.

        Returns:
            The materials manifest.
        """
        enrollment = self.config.enrollments.get(enrollment_id)
        if enrollment is None:
            return self._error("ENROLLMENT_NOT_FOUND", "No enrollment exists for enrollment_id.")
        if course_code not in self.config.courses:
            return self._error("INVALID_COURSE", f"Unknown course code: {course_code}")
        if enrollment.status not in ("enrolled", "active"):
            return self._error("ENROLLMENT_NOT_ACTIVE", "Enrollment must be enrolled or active to purchase materials.")
        if course_code in enrollment.purchased_courses:
            return self._error("COURSE_ALREADY_PURCHASED",
                               "Materials for this course have already been purchased for this enrollment.")
        course = self.config.courses[course_code]
        for mt in MATERIAL_TYPES:
            material_id = self._next_id("MAT")
            self.config.study_materials[material_id] = StudyMaterial(
                material_id=material_id,
                enrollment_id=enrollment_id,
                course_code=course_code,
                material_type=mt,
                status="not_started",
                notes=None,
            )
        enrollment.purchased_courses.append(course_code)
        enrollment.status = "active"
        self._set_checklist(enrollment.candidate_id, f"course_{course_code}", "in_progress", None)
        return {
            "enrollment_id": enrollment_id,
            "course_code": course_code,
            "materials_price_usd": course.materials_price_usd,
            "status": "purchased",
            "materials": [{"material_type": mt, "status": "not_started"} for mt in MATERIAL_TYPES],
        }

    @tool
    def verify_license_standing(self, candidate_id: str) -> dict:
        """Run a NIPR PDB-style license lookup by NPN and produce a verification snapshot.

        Args:
            candidate_id: Existing candidate with an NPN.

        Returns:
            The license verification snapshot.
        """
        candidate = self._get_candidate(candidate_id)
        if candidate is None:
            return self._error("CANDIDATE_NOT_FOUND", "No candidate exists for candidate_id.")
        if not candidate.npn:
            return self._error("NPN_MISSING", "Candidate must have an NPN before license standing can be verified.")
        lic = self._get_license(candidate_id)
        verified_at = self._now()
        records: List[LicenseRecord] = []
        if lic is not None and lic.expiration_date:
            records.append(LicenseRecord(
                state="MI",
                license_type="Adjuster for the Insured",
                status=lic.status,
                effective_date=lic.effective_date or self._today().isoformat(),
                expiration_date=lic.expiration_date,
            ))
        verified_at_date = self._parse_date(verified_at)
        if not records:
            verified_status = "not_found"
        elif any(r.status == "AC" and self._parse_date(r.expiration_date) > verified_at_date for r in records):
            verified_status = "active"
        else:
            verified_status = "not_active"
        verification_id = self._next_id("VER")
        verification = LicenseVerification(
            verification_id=verification_id,
            candidate_id=candidate_id,
            npn=candidate.npn,
            verified_at=verified_at,
            records=records,
            verified_status=verified_status,
        )
        self.config.verifications[verification_id] = verification
        if verified_status == "active":
            self._set_checklist(candidate_id, "license_active", "satisfied", verified_at)
        else:
            self._set_checklist(candidate_id, "license_active", "not_satisfied", None)
        return {
            "verification_id": verification_id,
            "candidate_id": candidate_id,
            "npn": candidate.npn,
            "verified_at": verified_at,
            "verified_status": verified_status,
            "records": [r.model_dump() for r in records],
        }

    @tool
    def update_license(self, candidate_id: str, license_number: str, status: str, effective_date: str, expiration_date: str, application_expires_at: str = None, michigan_system_id: str = None) -> dict:
        """Record or correct the candidate's Michigan license attributes.

        Args:
            candidate_id: Existing candidate.
            license_number: State license number.
            status: DIFS status code.
            effective_date: License effective date.
            expiration_date: License expiration date.
            application_expires_at: Optional NIPR application expiry.
            michigan_system_id: Optional seven-digit Michigan System ID.

        Returns:
            The updated michigan_license.
        """
        candidate = self._get_candidate(candidate_id)
        if candidate is None:
            return self._error("CANDIDATE_NOT_FOUND", "No candidate exists for candidate_id.")
        if status not in VALID_STATUS_CODES:
            return self._error("INVALID_STATUS_CODE", "status must be one of AC, AR, IN, RV, SC, SE, TE, VS.")
        try:
            eff = self._parse_date(effective_date)
            exp = self._parse_date(expiration_date)
        except Exception:
            return self._error("INVALID_DATE", "effective_date and expiration_date must be valid ISO dates.")
        if michigan_system_id is not None:
            if not SYSTEM_ID_RE.match(michigan_system_id):
                return self._error("INVALID_SYSTEM_ID", "Michigan System ID must be 7 digits.")
            candidate.michigan_system_id = michigan_system_id
        lic = self._get_license(candidate_id)
        if lic is None:
            license_id = self._next_id("LIC")
            lic = MichiganLicense(license_id=license_id, candidate_id=candidate_id)
            self.config.licenses[license_id] = lic
            candidate.license_id = license_id
        old_status = lic.status
        old_expiration = lic.expiration_date
        lic.license_number = license_number
        lic.status = status
        lic.status_effective_date = self._now()
        lic.effective_date = eff.isoformat()
        lic.expiration_date = exp.isoformat()
        lic.application_expires_at = application_expires_at
        lic.renewal_window_open = f"{exp.year}-02-01"
        lic.renewal_window_close = f"{exp.year}-03-31"
        if lic.status != old_status or lic.expiration_date != old_expiration:
            self._set_checklist(candidate_id, "license_active", "not_satisfied", None)
        return self._license_dict(lic)

    @tool
    def apply_for_license(self, candidate_id: str, application_date: str = None) -> dict:
        """Simulate the NIPR Electronic Resident Licensing application that starts the 180-day clock.

        Args:
            candidate_id: Existing candidate.
            application_date: ISO datetime; defaults to now.

        Returns:
            The application record.
        """
        candidate = self._get_candidate(candidate_id)
        if candidate is None:
            return self._error("CANDIDATE_NOT_FOUND", "No candidate exists for candidate_id.")
        app_date_str = application_date or self._now()
        try:
            app_dt = self._parse_dt(app_date_str)
        except Exception:
            return self._error("INVALID_APPLICATION_DATE", "application_date must be a valid ISO datetime.")
        lic = self._get_license(candidate_id)
        if lic is not None and lic.status == "AC":
            return self._error("LICENSE_ALREADY_ACTIVE", "The candidate already holds an active Michigan license.")
        if lic is not None and lic.application_expires_at:
            if self._parse_dt(lic.application_expires_at) > self._parse_dt(self._now()):
                return self._error("ACTIVE_APPLICATION_EXISTS", "A license application is already active for this candidate.")
        expires_at = self._fmt_dt(app_dt + timedelta(days=180))
        if lic is None:
            license_id = self._next_id("LIC")
            lic = MichiganLicense(license_id=license_id, candidate_id=candidate_id)
            self.config.licenses[license_id] = lic
            candidate.license_id = license_id
        application_id = self._next_id("APP")
        lic.application_id = application_id
        lic.application_date = self._fmt_dt(app_dt)
        lic.application_expires_at = expires_at
        lic.status = "IN"
        lic.status_effective_date = self._now()
        lic.effective_date = None
        lic.expiration_date = None
        lic.renewal_window_open = None
        lic.renewal_window_close = None
        self._set_checklist(candidate_id, "license_active", "not_satisfied", None)
        return {
            "application_id": application_id,
            "candidate_id": candidate_id,
            "application_date": self._fmt_dt(app_dt),
            "application_expires_at": expires_at,
            "license_fee_usd": 15,
            "transaction_fee_usd": 5,
            "status": "pending_exam",
        }

    @tool
    def renew_license(self, candidate_id: str) -> dict:
        """Renew an active Michigan adjuster license through the annual renewal window.

        Args:
            candidate_id: Existing candidate with an AC Michigan license.

        Returns:
            The updated michigan_license.
        """
        candidate = self._get_candidate(candidate_id)
        if candidate is None:
            return self._error("CANDIDATE_NOT_FOUND", "No candidate exists for candidate_id.")
        lic = self._get_license(candidate_id)
        if lic is None:
            return self._error("LICENSE_NOT_FOUND", "No Michigan license record exists for this candidate.")
        if lic.status != "AC":
            return self._error("LICENSE_NOT_RENEWABLE", "Only an active (AC) Michigan license can be renewed.")
        if not lic.renewal_window_open or not lic.renewal_window_close:
            return self._error("OUTSIDE_RENEWAL_WINDOW", "Michigan adjuster licenses renew only between February 1 and March 31.")
        today = self._today()
        if not (self._parse_date(lic.renewal_window_open) <= today <= self._parse_date(lic.renewal_window_close)):
            return self._error("OUTSIDE_RENEWAL_WINDOW", "Michigan adjuster licenses renew only between February 1 and March 31.")
        cur_exp = self._parse_date(lic.expiration_date)
        new_exp = self._next_march31_after(cur_exp)
        lic.status_effective_date = self._now()
        lic.expiration_date = new_exp.isoformat()
        lic.renewal_window_open = f"{new_exp.year}-02-01"
        lic.renewal_window_close = f"{new_exp.year}-03-31"
        return self._license_dict(lic)

    @tool
    def advance_time(self, new_time: str) -> dict:
        """Advance the workspace clock to a target ISO-8601 datetime.

        Args:
            new_time: Target datetime; must not be earlier than current_time.

        Returns:
            The new current_time and the testing windows open at that time.
        """
        try:
            new_dt = self._parse_dt(new_time)
        except Exception:
            return self._error("INVALID_TIME", "new_time must be a valid ISO datetime.")
        if new_dt < self._parse_dt(self._now()):
            return self._error("TIME_MOVED_BACKWARD", "new_time must not be earlier than current_time.")
        self.config.current_time = self._fmt_dt(new_dt)
        self._refresh_window_open()
        open_windows = sorted(w.window_id for w in self.config.exam_windows.values() if w.open)
        return {"current_time": self.config.current_time, "open_windows": open_windows}

    @tool
    def schedule_state_exam(self, candidate_id: str, scheduled_at: str, test_center: str = "Virtual/PSI site") -> dict:
        """Book a PSI reservation for the Michigan public-adjuster exam.

        Args:
            candidate_id: Existing candidate with an active application.
            scheduled_at: PSI appointment time; must be in the future.
            test_center: PSI site or virtual location.

        Returns:
            The state exam reservation.
        """
        candidate = self._get_candidate(candidate_id)
        if candidate is None:
            return self._error("CANDIDATE_NOT_FOUND", "No candidate exists for candidate_id.")
        lic = self._get_license(candidate_id)
        if lic is None or not lic.application_expires_at:
            return self._error("APPLICATION_NOT_FOUND", "A NIPR license application is required before scheduling the state exam.")
        if self._parse_dt(lic.application_expires_at) <= self._parse_dt(self._now()):
            return self._error("APPLICATION_EXPIRED", "The NIPR application has expired; a new application and fee are required before scheduling.")
        try:
            sched_dt = self._parse_dt(scheduled_at)
        except Exception:
            return self._error("INVALID_SCHEDULED_AT", "scheduled_at must be a valid ISO datetime.")
        if sched_dt <= self._parse_dt(self._now()):
            return self._error("PAST_APPOINTMENT", "The PSI appointment must be scheduled in the future.")
        existing = [e for e in self.config.state_exams.values() if e.candidate_id == candidate_id and e.result is None]
        if existing:
            return self._error("EXAM_ALREADY_SCHEDULED", "A state exam is already scheduled for this candidate; record its result before scheduling another.")
        exam_id = self._next_id("SE")
        confirmation = f"MI-{self._next_seq()}"
        exam = StateExam(
            exam_id=exam_id,
            candidate_id=candidate_id,
            test_center=test_center,
            scheduled_at=scheduled_at,
            confirmation_number=confirmation,
        )
        self.config.state_exams[exam_id] = exam
        return exam.model_dump()

    @tool
    def record_state_exam_result(self, state_exam_id: str, result: str, score_pct: float = None) -> dict:
        """Record the immediate Michigan state-exam pass/fail score report.

        Args:
            state_exam_id: Exam returned by schedule_state_exam.
            result: pass, fail, or no_show.
            score_pct: Score percentage; required for pass/fail, null for no_show.

        Returns:
            The completed state exam.
        """
        exam = self.config.state_exams.get(state_exam_id)
        if exam is None:
            return self._error("STATE_EXAM_NOT_FOUND", "No state exam exists for state_exam_id.")
        if exam.result is not None:
            return self._error("EXAM_RESULT_ALREADY_RECORDED", "A result has already been recorded for this state exam.")
        if result not in ("pass", "fail", "no_show"):
            return self._error("INVALID_RESULT", "result must be pass, fail, or no_show.")
        if result == "no_show":
            if score_pct is not None:
                return self._error("INVALID_SCORE", "score_pct must be null for a no_show result.")
        else:
            if score_pct is None:
                return self._error("SCORE_REQUIRED", "score_pct is required for pass or fail results.")
            if score_pct < 0 or score_pct > 100:
                return self._error("SCORE_OUT_OF_RANGE", "score_pct must be between 0 and 100.")
            if result == "pass" and score_pct < exam.passing_score_pct:
                return self._error("SCORE_BELOW_PASSING", f"pass requires score_pct of at least {exam.passing_score_pct}.")
            if result == "fail" and score_pct >= exam.passing_score_pct:
                return self._error("SCORE_ABOVE_FAILING", f"fail requires score_pct below {exam.passing_score_pct}.")
        exam.result = result
        exam.score_pct = score_pct
        exam.taken_at = self._now()
        if result == "pass":
            self._set_checklist(exam.candidate_id, "state_exam_passed", "satisfied", self._now())
        else:
            self._set_checklist(exam.candidate_id, "state_exam_passed", "not_satisfied", None)
        return exam.model_dump()

    @tool
    def confirm_license_active(self, candidate_id: str, license_number: str, effective_date: str, expiration_date: str = None) -> dict:
        """After a passed state exam and valid application, transition the license to AC.

        Args:
            candidate_id: Existing candidate with a passed state exam.
            license_number: State license number to record.
            effective_date: License effective date.
            expiration_date: License expiration date; defaults to next March 31.

        Returns:
            The updated license and active verification snapshot.
        """
        candidate = self._get_candidate(candidate_id)
        if candidate is None:
            return self._error("CANDIDATE_NOT_FOUND", "No candidate exists for candidate_id.")
        state_exams = [e for e in self.config.state_exams.values() if e.candidate_id == candidate_id and e.result == "pass"]
        if not state_exams:
            return self._error("STATE_EXAM_NOT_PASSED", "The license cannot become active until a Michigan state exam result of pass is recorded.")
        lic = self._get_license(candidate_id)
        if lic is None or not lic.application_expires_at:
            return self._error("APPLICATION_NOT_FOUND", "A valid NIPR license application is required before the license can be confirmed active.")
        if self._parse_dt(lic.application_expires_at) <= self._parse_dt(self._now()):
            return self._error("APPLICATION_EXPIRED", "The NIPR application has expired; a new application and fee are required.")
        try:
            eff = self._parse_date(effective_date)
        except Exception:
            return self._error("INVALID_DATE", "effective_date must be a valid ISO date.")
        exp_str = expiration_date or self._next_march31_after(self._today()).isoformat()
        exp = self._parse_date(exp_str)
        if lic is None:
            license_id = self._next_id("LIC")
            lic = MichiganLicense(license_id=license_id, candidate_id=candidate_id)
            self.config.licenses[license_id] = lic
            candidate.license_id = license_id
        lic.license_number = license_number
        lic.status = "AC"
        lic.status_effective_date = self._now()
        lic.effective_date = eff.isoformat()
        lic.expiration_date = exp.isoformat()
        lic.application_expires_at = None
        lic.renewal_window_open = f"{exp.year}-02-01"
        lic.renewal_window_close = f"{exp.year}-03-31"
        self._set_checklist(candidate_id, "license_active", "satisfied", self._now())
        verification_id = self._next_id("VER")
        rec = LicenseRecord(
            state="MI",
            license_type="Adjuster for the Insured",
            status="AC",
            effective_date=eff.isoformat(),
            expiration_date=exp.isoformat(),
        )
        verification = LicenseVerification(
            verification_id=verification_id,
            candidate_id=candidate_id,
            npn=candidate.npn or "",
            verified_at=self._now(),
            records=[rec],
            verified_status="active",
        )
        self.config.verifications[verification_id] = verification
        return {"license": self._license_dict(lic), "verification": verification.model_dump()}

    @tool
    def register_institutes_exam(self, enrollment_id: str, course_code: str, window_id: str, purchase_now: bool = True) -> dict:
        """Register a The Institutes virtual course exam in a quarterly window.

        Args:
            enrollment_id: Enrollment returned by enroll_program.
            course_code: Course to examine.
            window_id: Window returned by enroll_program or from reference data.
            purchase_now: True charges the fee and finalizes purchased_at; False reserves without payment.

        Returns:
            The exam registration.
        """
        enrollment = self.config.enrollments.get(enrollment_id)
        if enrollment is None:
            return self._error("ENROLLMENT_NOT_FOUND", "No enrollment exists for enrollment_id.")
        if enrollment.status not in ("enrolled", "active"):
            return self._error("ENROLLMENT_NOT_ACTIVE", "Enrollment must be enrolled or active to register an exam.")
        if course_code not in self.config.courses:
            return self._error("INVALID_COURSE", f"Unknown course code: {course_code}")
        w = self.config.exam_windows.get(window_id)
        if w is None:
            return self._error("INVALID_WINDOW", f"Unknown testing window: {window_id}")
        now_dt = self._parse_dt(self._now())
        if now_dt > self._parse_dt(w.closes_at):
            return self._error("WINDOW_CLOSED", "The testing window has closed; the exam must be registered in a future window.")
        for reg in self.config.institutes_exams.values():
            if reg.enrollment_id == enrollment_id and reg.course_code == course_code and reg.status == "passed":
                return self._error("COURSE_ALREADY_PASSED", f"The {course_code} exam has already been passed for this enrollment.")
        attempts_12 = self._count_attempts_12mo(enrollment_id, course_code)
        if attempts_12 >= 4:
            return self._error("ATTEMPT_CAP_EXCEEDED", "This course has reached the maximum of 4 exam attempts in 12 months.")
        attempts_window = self._count_attempts_window(enrollment_id, course_code, window_id)
        if attempts_window >= 2:
            return self._error("ATTEMPT_CAP_EXCEEDED", "This course has reached the maximum of 2 exam attempts in this testing window.")
        distinct = self._distinct_courses_in_window(window_id)
        if course_code not in distinct and len(distinct) >= 4:
            return self._error("WINDOW_COURSE_LIMIT", "A maximum of 4 unique exams may be registered per testing window.")
        existing = None
        for reg in self.config.institutes_exams.values():
            if reg.enrollment_id == enrollment_id and reg.course_code == course_code and reg.window_id == window_id and reg.status in ("registered", "transferred"):
                existing = reg
                break
        warnings = []
        if course_code not in enrollment.purchased_courses:
            warnings.append(f"Course materials have not been purchased for {course_code}; purchasing is recommended but not required.")
        if existing is not None:
            if existing.purchased_at is None and purchase_now:
                purchased_before = now_dt < self._parse_dt(w.opens)
                existing.purchased_at = self._now()
                existing.purchased_before_window = purchased_before
                existing.fee_usd = self._fee_for_course(course_code, enrollment.early_purchase_eligible and purchased_before)
                existing.status = "registered"
            result = self._registration_dict(existing)
            if warnings:
                result["warnings"] = warnings
            return result
        registration_id = self._next_id("REG")
        reg = InstitutesExam(
            registration_id=registration_id,
            enrollment_id=enrollment_id,
            course_code=course_code,
            window_id=window_id,
        )
        if purchase_now:
            purchased_before = now_dt < self._parse_dt(w.opens)
            reg.purchased_at = self._now()
            reg.purchased_before_window = purchased_before
            reg.fee_usd = self._fee_for_course(course_code, enrollment.early_purchase_eligible and purchased_before)
        reg.attempt_number = attempts_12 + 1
        reg.attempts_in_12_months = attempts_12 + 1
        self.config.institutes_exams[registration_id] = reg
        result = self._registration_dict(reg)
        if warnings:
            result["warnings"] = warnings
        return result

    @tool
    def transfer_institutes_exam(self, registration_id: str) -> dict:
        """Move a registered The Institutes exam to the next quarterly window.

        Args:
            registration_id: Registration returned by register_institutes_exam.

        Returns:
            The updated registration with the new window.
        """
        reg = self.config.institutes_exams.get(registration_id)
        if reg is None:
            return self._error("REGISTRATION_NOT_FOUND", "No exam registration exists for registration_id.")
        if reg.status not in ("registered", "transferred"):
            return self._error("EXAM_ALREADY_TAKEN", "Only registered or transferred exams can be transferred.")
        if reg.purchased_at is None:
            return self._error("EXAM_NOT_PURCHASED", "The exam must be purchased before it can be transferred.")
        w = self.config.exam_windows.get(reg.window_id)
        if w is None:
            return self._error("INVALID_WINDOW", "The registration references an unknown testing window.")
        if self._parse_dt(self._now()) > self._transfer_deadline(w):
            return self._error("TRANSFER_DEADLINE_PASSED",
                               "Transfers must be requested before 6 p.m. ET on the last business day of the testing window.")
        next_w = self._next_window(reg.window_id)
        if next_w is None:
            return self._error("NO_WINDOW_AVAILABLE", "No future testing window is available for the transfer.")
        reg.window_id = next_w.window_id
        reg.status = "transferred"
        reg.transfer_fee_usd = 95
        return self._registration_dict(reg)

    @tool
    def record_institutes_exam_result(self, registration_id: str, score_pct: float, completed_at: str = None) -> dict:
        """Record a The Institutes exam score, award credit on pass, and unlock retakes on fail.

        Args:
            registration_id: Registration returned by register_institutes_exam or transfer_institutes_exam.
            score_pct: Score percentage from the immediate exam notification.
            completed_at: Exam completion time; defaults to now.

        Returns:
            The result record with course-credit and retake details.
        """
        reg = self.config.institutes_exams.get(registration_id)
        if reg is None:
            return self._error("REGISTRATION_NOT_FOUND", "No exam registration exists for registration_id.")
        if reg.status in ("passed", "failed"):
            return self._error("RESULT_ALREADY_RECORDED", "A result has already been recorded for this registration.")
        if reg.status == "expired":
            return self._error("EXAM_EXPIRED", "The exam window closed before the exam was completed; register and pay for a new exam.")
        if reg.status not in ("registered", "transferred"):
            return self._error("EXAM_NOT_REGISTERED", "The registration is not in a state that can record a result.")
        if reg.purchased_at is None:
            return self._error("EXAM_NOT_PURCHASED", "The exam must be purchased before a result can be recorded.")
        if score_pct is None or score_pct < 0 or score_pct > 100:
            return self._error("SCORE_OUT_OF_RANGE", "score_pct must be between 0 and 100.")
        completed_str = completed_at or self._now()
        try:
            completed_dt = self._parse_dt(completed_str)
        except Exception:
            return self._error("INVALID_COMPLETED_AT", "completed_at must be a valid ISO datetime.")
        w = self.config.exam_windows.get(reg.window_id)
        if w is None:
            return self._error("INVALID_WINDOW", "The registration references an unknown testing window.")
        if self._parse_dt(self._now()) > self._parse_dt(w.closes_at):
            return self._error("EXAM_EXPIRED", "The exam window closed before the exam was completed; register and pay for a new exam.")
        if completed_dt > self._parse_dt(w.closes_at):
            return self._error("WINDOW_CLOSED", "The exam cannot be completed after the testing window has closed.")
        passed = score_pct >= INSTITUTES_PASSING
        reg.score_pct = score_pct
        reg.completed_at = completed_str
        reg.status = "passed" if passed else "failed"
        enrollment = self.config.enrollments.get(reg.enrollment_id)
        candidate_id = enrollment.candidate_id if enrollment else None
        if passed:
            self._set_checklist(candidate_id, f"course_{reg.course_code}", "satisfied", completed_str)
            cppa = False
            if reg.course_code == "SPPA_300" and candidate_id is not None and self._all_cppa_prereqs_satisfied(candidate_id):
                cppa = True
                if enrollment is not None:
                    enrollment.status = "completed"
                    if self._parse_dt(completed_str) >= self._parse_dt("2026-07-01T00:00:00Z"):
                        enrollment.credits_expire_on = self._date_plus_years(completed_dt.date(), 10).isoformat()
            return {
                "registration_id": reg.registration_id,
                "course_code": reg.course_code,
                "score_pct": score_pct,
                "passed": True,
                "completed_at": completed_str,
                "course_credit_earned": True,
                "cppa_designation_earned": cppa,
                "student_record_update": "within 48 hours",
                "retake_available": False,
            }
        attempts_window = self._count_attempts_window(reg.enrollment_id, reg.course_code, reg.window_id)
        attempts_12 = self._count_attempts_12mo(reg.enrollment_id, reg.course_code)
        remaining_window = max(0, 2 - attempts_window)
        remaining_12 = max(0, 4 - attempts_12)
        retake_available = remaining_window > 0 and remaining_12 > 0
        course = self.config.courses[reg.course_code]
        retake_fee = max(0, course.exam_fee_standard_usd - 80)
        return {
            "registration_id": reg.registration_id,
            "course_code": reg.course_code,
            "score_pct": score_pct,
            "passed": False,
            "completed_at": completed_str,
            "retake_available": retake_available,
            "retake_same_window_fee_usd": retake_fee,
            "attempts_remaining_this_window": remaining_window,
            "attempts_remaining_12_months": remaining_12,
        }

    @tool
    def record_study_progress(self, enrollment_id: str, course_code: str, activity_type: str, assignment_number: int = None, score_pct: float = None) -> dict:
        """Log study activity and advance the course study-material statuses.

        Args:
            enrollment_id: Enrollment with purchased course materials.
            course_code: Course being studied.
            activity_type: assignment, practice_quiz, simulated_exam, or flashcard_session.
            assignment_number: SPPA 300 assignment number 1-7; required only for assignments.
            score_pct: Practice-quiz or simulated-exam score; null for assignments and flashcards.

        Returns:
            The activity plus material updates.
        """
        enrollment = self.config.enrollments.get(enrollment_id)
        if enrollment is None:
            return self._error("ENROLLMENT_NOT_FOUND", "No enrollment exists for enrollment_id.")
        if course_code not in self.config.courses:
            return self._error("INVALID_COURSE", f"Unknown course code: {course_code}")
        if course_code not in enrollment.purchased_courses:
            return self._error("MATERIALS_NOT_PURCHASED", "Course materials must be purchased before study progress can be recorded.")
        if activity_type not in VALID_ACTIVITY_TYPES:
            return self._error("INVALID_ACTIVITY_TYPE", "activity_type must be assignment, practice_quiz, simulated_exam, or flashcard_session.")
        if activity_type == "assignment":
            if course_code != "SPPA_300":
                return self._error("INVALID_ASSIGNMENT", "Assignments are tracked only for SPPA_300.")
            if assignment_number is None or assignment_number < 1 or assignment_number > 7:
                return self._error("INVALID_ASSIGNMENT", "assignment_number must be between 1 and 7 for SPPA_300.")
            if score_pct is not None:
                return self._error("INVALID_SCORE", "score_pct must be null for assignment activities.")
            for act in self.config.study_activities.values():
                if act.enrollment_id == enrollment_id and act.course_code == course_code and act.activity_type == "assignment" and act.assignment_number == assignment_number:
                    return self._error("ASSIGNMENT_ALREADY_LOGGED", f"Assignment {assignment_number} has already been logged for this course.")
        elif activity_type in ("practice_quiz", "simulated_exam"):
            if assignment_number is not None:
                return self._error("INVALID_ASSIGNMENT", "assignment_number is only valid for assignment activities.")
            if score_pct is None or score_pct < 0 or score_pct > 100:
                return self._error("SCORE_OUT_OF_RANGE", "score_pct must be between 0 and 100 for quiz or simulated exam activities.")
            if activity_type == "simulated_exam":
                for act in self.config.study_activities.values():
                    if act.enrollment_id == enrollment_id and act.course_code == course_code and act.activity_type == "simulated_exam":
                        return self._error("SIMULATED_EXAM_ALREADY_TAKEN", "The simulated exam is timed and may be taken only once per course.")
        else:
            if assignment_number is not None:
                return self._error("INVALID_ASSIGNMENT", "assignment_number is only valid for assignment activities.")
            if score_pct is not None:
                return self._error("INVALID_SCORE", "score_pct must be null for flashcard sessions.")
        activity_id = self._next_id("ACT")
        activity = StudyActivity(
            activity_id=activity_id,
            enrollment_id=enrollment_id,
            course_code=course_code,
            activity_type=activity_type,
            assignment_number=assignment_number if activity_type == "assignment" else None,
            score_pct=score_pct if activity_type in ("practice_quiz", "simulated_exam") else None,
            completed_at=self._now(),
        )
        self.config.study_activities[activity_id] = activity
        updates = []
        material = self._material_for(enrollment_id, course_code, self._material_type_for(activity_type))
        if material is not None:
            if activity_type == "assignment":
                completed = self._count_completed_assignments(enrollment_id, course_code)
                material.status = "completed" if completed >= 7 else "in_progress"
            else:
                material.status = "completed"
            updates.append({"material_type": material.material_type, "status": material.status})
        result = {
            "activity_id": activity_id,
            "enrollment_id": enrollment_id,
            "course_code": course_code,
            "activity_type": activity_type,
            "assignment_number": activity.assignment_number,
            "score_pct": activity.score_pct,
            "completed_at": activity.completed_at,
            "material_updates": updates,
        }
        if activity_type == "assignment":
            result["assignment_summary"] = f"{self._count_completed_assignments(enrollment_id, course_code)}/7"
        return result

    @tool
    def get_progress_dashboard(self, candidate_id: str) -> dict:
        """Return the candidate's full licensing, enrollment, checklist, exam, and study status.

        Args:
            candidate_id: Existing candidate.

        Returns:
            The dashboard object.
        """
        candidate = self._get_candidate(candidate_id)
        if candidate is None:
            return self._error("CANDIDATE_NOT_FOUND", "No candidate exists for candidate_id.")
        now_dt = self._parse_dt(self._now())
        for reg in self.config.institutes_exams.values():
            if reg.status in ("registered", "transferred") and reg.score_pct is None:
                w = self.config.exam_windows.get(reg.window_id)
                if w is not None and self._parse_dt(w.closes_at) < now_dt:
                    reg.status = "expired"
        self._ensure_checklist(candidate_id)
        lic = self._get_license(candidate_id)
        license_block = None
        if lic is not None:
            license_block = {
                "npn": candidate.npn,
                "license_number": lic.license_number,
                "status": lic.status,
                "expiration_date": lic.expiration_date,
                "renewal_window": {
                    "opens": lic.renewal_window_open,
                    "closes": lic.renewal_window_close,
                } if lic.renewal_window_open else None,
            }
        enrollments = [e for e in self.config.enrollments.values() if e.candidate_id == candidate_id]
        enrollments.sort(key=lambda e: (e.enrolled_at, e.enrollment_id), reverse=True)
        enrollment_block = None
        if enrollments:
            e = enrollments[0]
            enrollment_block = {
                "enrollment_id": e.enrollment_id,
                "target_designation": e.target_designation,
                "status": e.status,
                "target_window": e.target_window.window_id if e.target_window else None,
                "cutoff": e.enrollment_cutoff,
            }
        checklist = []
        items = self.config.checklists.get(candidate_id, {})
        for item_id in CHECKLIST_ORDER:
            item = items.get(item_id)
            if item is not None:
                checklist.append({
                    "item_id": item.item_id,
                    "category": item.category,
                    "status": item.status,
                    "satisfied_at": item.satisfied_at,
                })
        exams = []
        state_exams = [e for e in self.config.state_exams.values() if e.candidate_id == candidate_id]
        state_exams.sort(key=lambda e: (e.scheduled_at, e.exam_id))
        for e in state_exams:
            exams.append({
                "type": "state",
                "exam_id": e.exam_id,
                "exam_name": e.exam_name,
                "scheduled_at": e.scheduled_at,
                "result": e.result,
                "score_pct": e.score_pct,
            })
        enrollment_ids = [e.enrollment_id for e in enrollments]
        inst_exams = [r for r in self.config.institutes_exams.values() if r.enrollment_id in enrollment_ids]
        inst_exams.sort(key=lambda r: (r.window_id, r.course_code, r.registration_id))
        for r in inst_exams:
            exams.append({
                "type": "institutes",
                "registration_id": r.registration_id,
                "course_code": r.course_code,
                "window_id": r.window_id,
                "status": r.status,
                "score_pct": r.score_pct,
            })
        study_progress = {}
        for e in enrollments:
            for course_code in sorted(e.purchased_courses):
                prog = {
                    "materials_purchased": True,
                    "practice_quiz_avg": self._practice_quiz_avg(e.enrollment_id, course_code),
                    "simulated_exam": self._simulated_exam_status(e.enrollment_id, course_code),
                }
                if course_code == "SPPA_300":
                    prog["assignments_completed"] = f"{self._count_completed_assignments(e.enrollment_id, course_code)}/7"
                study_progress[course_code] = prog
        return {
            "candidate_id": candidate_id,
            "license": license_block,
            "enrollment": enrollment_block,
            "checklist": checklist,
            "exams": exams,
            "study_progress": study_progress,
        }


TOOL_CLASS = MichiganCPPAWorkspace
