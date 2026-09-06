from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------


class Candidate(BaseModel):
    """The professional pursuing the CPPA designation on the Michigan track."""

    candidate_id: str = Field(default="C-5001", description="Immutable internal identifier, owner key on all records (e.g. C-5001).")
    full_name: str = Field(default="Pat Rivera", description="Candidate's full name.")
    email: str = Field(default="pat.rivera@example.com", pattern=r"[^@]+@[^@]+", description="Candidate's valid email address.")
    npn: str = Field(default="9876543", description="NIPR National Producer Number used as the key for license verification lookups.")
    napia_member_id: str = Field(default="NM-2001-8471", description="NAPIA membership number used by verify_napia_membership.")
    date_of_birth: str = Field(default="1985-04-12", description="ISO date of birth; candidate is at least 18.")


class NapiaMembership(BaseModel):
    """The real eligibility gate for the CPPA designation."""

    member_id: str = Field(default="NM-2001-8471", description="NAPIA membership number.")
    full_name: str = Field(default="Pat Rivera", description="Member name as shown in the NAPIA directory.")
    status: str = Field(default="active", description="Membership standing: active | lapsed | expired; only active satisfies eligibility.")
    member_since: str = Field(default="2020-06-15", description="ISO date the membership began.")
    expires_on: str = Field(default="2026-12-31", description="ISO date the membership expires; must be after the verification time for active standing.")


class MichiganLicense(BaseModel):
    """The Michigan DIFS 'Adjuster for the Insured' public-adjuster license."""

    license_number: Optional[str] = Field(default="MI-PA-11234", description="DIFS license number, e.g. MI-PA-11234; null before recovery activation.")
    license_type: str = Field(default="adjuster_for_the_insured", description="Fixed value adjuster_for_the_insured.")
    line_of_authority: str = Field(default="Fire and Other Hazards", description="Fixed value Fire and Other Hazards.")
    status: str = Field(default="AC", description="DIFS status code: AC active; AR active-retaliatory; IN inactive; RV revoked; SC suspended-complaint; SE suspended-expired; TE terminated; VS void-superseded.")
    status_effective_date: str = Field(default="2026-07-01", description="ISO date the current status became effective.")
    effective_date: str = Field(default="2021-04-15", description="ISO date the license became effective.")
    expiration_date: str = Field(default="2027-03-31", description="ISO annual expiration date (Mar 31); license standing requires this date in the future.")
    renewal_window_open: str = Field(default="2026-02-01", description="Derived annual renewal window open date (Feb 1); reference only.")
    renewal_window_close: str = Field(default="2026-03-31", description="Derived annual renewal window close date (Mar 31); reference only.")
    application_expires_at: Optional[str] = Field(default=None, description="ISO timestamp set by apply_for_michigan_license exactly 180 days after the NIPR application date; null once a license is active.")


class PdbRecord(BaseModel):
    """One NIPR Producer Database-style license record."""

    state: str = Field(description="State code, e.g. MI.")
    license_type: str = Field(description="License type shown in the PDB, e.g. Adjuster for the Insured.")
    line_of_authority: str = Field(description="Line of authority, e.g. Fire and Other Hazards.")
    status: str = Field(description="DIFS status code.")
    effective_date: str = Field(description="ISO effective date of the license.")
    expiration_date: str = Field(description="ISO expiration date of the license.")


class LicenseVerification(BaseModel):
    """NIPR PDB-style snapshot of the license lookup."""

    verification_id: str = Field(description="Snapshot identifier, e.g. VER-207.")
    candidate_id: str = Field(description="Owner candidate identifier.")
    npn: str = Field(description="NIPR number used for the lookup.")
    verified_at: str = Field(description="ISO timestamp of the lookup.")
    records: List[PdbRecord] = Field(default_factory=list, description="PDB records for the lookup.")
    verified_status: str = Field(description="active | not_active | not_found.")


class StateExam(BaseModel):
    """The Michigan PSI 'Adjuster for the Insured (Public Adjuster)' exam reservation."""

    exam_id: str = Field(description="PSI exam reservation identifier.")
    candidate_id: str = Field(description="Owner candidate identifier.")
    exam_name: str = Field(default="Adjuster for the Insured (Public Adjuster)", description="Fixed exam name.")
    total_questions: int = Field(default=100, description="Fixed 100.")
    time_limit_minutes: int = Field(default=120, description="Fixed 120.")
    passing_score_pct: int = Field(default=71, description="Fixed 71.")
    fee_usd: int = Field(default=41, description="Fixed $41.")
    test_center: str = Field(default="Virtual/PSI site", description="Default test center.")
    scheduled_at: str = Field(description="ISO future appointment time.")
    confirmation_number: str = Field(description="PSI-style confirmation number.")
    result: Optional[str] = Field(default=None, description="null until recorded; then pass | fail | no_show.")
    score_pct: Optional[float] = Field(default=None, description="null until recorded; exam score percentage.")
    taken_at: Optional[str] = Field(default=None, description="null until recorded; ISO completion timestamp.")


class ProgramEnrollment(BaseModel):
    """The candidate's NAPIA CPPA enrollment for the Fall 2026 administration."""

    enrollment_id: str = Field(description="Identifier, e.g. ENR-FA26-01.")
    candidate_id: str = Field(description="Owner candidate identifier.")
    target_designation: str = Field(default="CPPA", description="Fixed CPPA.")
    target_administration: str = Field(default="2026_Q4", description="Fixed 2026_Q4.")
    status: str = Field(default="enrolled", description="enrolled -> active (after first purchase) -> completed (on designation completion).")
    enrolled_at: str = Field(description="ISO enrollment timestamp.")
    lock_deadline: str = Field(default="2026-07-31T23:59:59-04:00", description="Fixed policy deadline 2026-07-31T23:59:59-04:00.")
    courses_required: int = Field(default=4, description="Fixed 4.")
    fall_exam_locked: bool = Field(default=False, description="false until lock_fall_exam_date creates the certificate; then true.")
    locked_exam_date: Optional[str] = Field(default=None, description="ISO exam date set by lock_fall_exam_date; null until then.")
    locked_at: Optional[str] = Field(default=None, description="ISO timestamp of lock_fall_exam_date; null until then.")
    credits_expire_on: Optional[str] = Field(default=None, description="null until designation completion; then completed_at + 10 years.")


class PrerequisiteChecklistItem(BaseModel):
    """One prerequisite checklist row whose status summarizes progress."""

    item_id: str = Field(description="One of napia_member, michigan_license_active, state_exam_passed, enrollment_complete, course_AINS_101, course_SPPA_300, course_AIC_304, course_ETHICS, fall_exam_locked.")
    category: str = Field(description="eligibility | license | enrollment | education | commitment.")
    label: str = Field(description="Human-readable checklist label.")
    required: bool = Field(default=True, description="Fixed true for all items.")
    status: str = Field(default="not_satisfied", description="not_satisfied | satisfied | in_progress | waived.")
    satisfied_at: Optional[str] = Field(default=None, description="ISO timestamp when the item became satisfied; null until then.")


class CourseAssignment(BaseModel):
    """One assignment in a course's syllabus."""

    assignment_number: int = Field(description="Assignment ordinal (1-7 on SPPA_300).")
    title: str = Field(description="Assignment title.")
    minutes: int = Field(description="Expected study minutes.")


class Course(BaseModel):
    """Read-only reference catalog entry for a The Institutes CPPA course."""

    course_code: str = Field(description="AINS_101 | SPPA_300 | AIC_304 | ETHICS.")
    title: str = Field(description="Course title.")
    materials_price_usd: int = Field(description="389 for paid courses, 0 for ETHICS.")
    exam_fee_standard_usd: int = Field(description="399 for paid courses, 0 for ETHICS.")
    exam_fee_early_usd: int = Field(description="319 for paid courses, 0 for ETHICS.")
    typical_weeks: str = Field(description="Typical study duration, e.g. 4-6 wks.")
    assignments: List[CourseAssignment] = Field(default_factory=list, description="Assignments; SPPA_300 has 7, others empty.")


class ExamAdministration(BaseModel):
    """A The Institutes quarterly testing window."""

    administration_id: str = Field(description="2026_Q1 ... 2026_Q4; 2027_Q2 is the Spring 2027 transfer target.")
    season: str = Field(description="Winter | Spring | Summer | Fall.")
    opens: str = Field(description="ISO date the window opens.")
    closes: str = Field(description="ISO date the window closes.")
    closes_at: str = Field(description="ISO timestamp at 23:59 ET; weekend closure extends to the next business day.")
    lock_deadline: Optional[str] = Field(default=None, description="ISO timestamp; only Fall 2026 has 2026-07-31T23:59:59-04:00.")
    open: bool = Field(default=False, description="Derived: true while the administration is open for registration.")


class ExamRegistration(BaseModel):
    """A paid The Institutes course exam in the Fall 2026 administration."""

    registration_id: str = Field(description="Identifier, e.g. REG-88412.")
    enrollment_id: str = Field(description="Owning enrollment identifier.")
    course_code: str = Field(description="Course registered (AINS_101 | SPPA_300 | AIC_304 | ETHICS).")
    administration_id: str = Field(description="2026_Q4 normally; 2027_Q2 after transfer.")
    fee_usd: int = Field(description="319 early | 399 standard | 0 ETHICS; fixed at registration time.")
    paid_at: str = Field(description="ISO payment timestamp; drives early-fee determination.")
    confirmation_number: str = Field(description="The Institutes-style confirmation, e.g. TI-482-99310.")
    status: str = Field(default="registered", description="registered -> scheduled -> passed | failed | expired; registered/scheduled -> transferred.")
    exam_date: Optional[str] = Field(default=None, description="ISO exam datetime set by schedule_fall_exam_date; null until scheduled.")
    exam_slot_id: Optional[str] = Field(default=None, description="Booked slot identifier; null until scheduled.")
    score_pct: Optional[float] = Field(default=None, description="null until record_exam_result; score percentage.")
    completed_at: Optional[str] = Field(default=None, description="null until result recorded; ISO completion timestamp.")
    attempt_number: int = Field(default=1, description="Attempt ordinal for this course including this registration.")
    attempts_in_12_months: int = Field(default=1, description="Rolling 12-month attempt count for this course including this registration; max 4.")


class ExamSlot(BaseModel):
    """Virtual proctored exam start time inside the Fall 2026 administration."""

    slot_id: str = Field(description="Identifier, e.g. SL-104.")
    administration_id: str = Field(default="2026_Q4", description="2026_Q4.")
    course_code: str = Field(description="Course the slot serves.")
    date: str = Field(description="ISO date within 2026-10-15 ... 2026-12-15.")
    start_time_et: str = Field(description="10:00 | 13:00 | 16:00 weekdays; 10:00 select Saturdays.")
    seats_total: int = Field(default=4, description="Fixed 4 per slot.")
    seats_available: int = Field(default=4, description="Remaining seats; scheduling decrements by 1.")
    status: str = Field(default="open", description="open while seats_available > 0; taken at 0.")


class StudyMaterial(BaseModel):
    """Per-course trackable courseware created by purchase."""

    material_id: str = Field(description="Material row identifier.")
    course_code: str = Field(description="Owning course.")
    material_type: str = Field(description="online_course | printable_study_outline | practice_quiz | mobile_app | flashcards | simulated_exam.")
    status: str = Field(default="not_started", description="not_started | in_progress | completed.")
    notes: Optional[str] = Field(default=None, description="Optional notes; null by default.")


class StudyActivity(BaseModel):
    """A logged study event that advances study-material status."""

    activity_id: str = Field(description="Activity identifier.")
    course_code: str = Field(description="Owning course.")
    activity_type: str = Field(description="assignment | practice_quiz | simulated_exam | flashcard_session.")
    assignment_number: Optional[int] = Field(default=None, description="1-7 for SPPA_300 assignments; null otherwise.")
    score_pct: Optional[float] = Field(default=None, description="Score for quizzes/simulated exams; null otherwise.")
    completed_at: str = Field(description="ISO timestamp the activity was logged.")


class FallLock(BaseModel):
    """Terminal commitment certificate proving a concrete Fall 2026 exam date was locked."""

    lock_id: str = Field(description="Identifier, e.g. LOCK-FA26-01.")
    candidate_id: str = Field(description="Owner candidate identifier.")
    locked: bool = Field(default=True, description="Always true on the certificate.")
    locked_at: str = Field(description="ISO timestamp of lock creation.")
    deadline: str = Field(default="2026-07-31T23:59:59-04:00", description="Fixed policy deadline.")
    exam_date: str = Field(description="ISO datetime copied from the scheduled registration.")
    course_code: str = Field(description="Course of the locked exam.")
    confirmation_number: str = Field(description="Registration confirmation copied to the certificate.")
    prerequisites_met: List[str] = Field(default_factory=list, description="Checklist item_ids satisfied at lock time.")


class Counters(BaseModel):
    """Deterministic identifier counters."""

    next_verification_number: int = Field(default=206, description="Next verification snapshot number (VER-207 first).")
    next_registration_number: int = Field(default=88411, description="Next registration number (REG-88412 first).")
    next_confirmation_number: int = Field(default=99309, description="Next The Institutes confirmation suffix (TI-482-99310 first).")
    next_material_number: int = Field(default=300, description="Next material number (MAT-301 first).")
    next_activity_number: int = Field(default=100, description="Next activity number (ACT-101 first).")
    next_state_exam_number: int = Field(default=77620, description="Next state exam number (PSI-77621 first).")
    next_psi_confirmation_number: int = Field(default=8841208, description="Next PSI confirmation number (PSI-8841209 first).")


def _default_checklist() -> List[PrerequisiteChecklistItem]:
    """Seed the nine prerequisite checklist rows."""
    return [
        PrerequisiteChecklistItem(item_id="napia_member", category="eligibility", label="Active NAPIA member", status="not_satisfied"),
        PrerequisiteChecklistItem(item_id="michigan_license_active", category="license", label="Active Michigan adjuster license", status="not_satisfied"),
        PrerequisiteChecklistItem(item_id="state_exam_passed", category="license", label="Michigan PSI exam passed", status="satisfied", satisfied_at="2021-04-15T11:20:00-04:00"),
        PrerequisiteChecklistItem(item_id="enrollment_complete", category="enrollment", label="CPPA program enrolled", status="not_satisfied"),
        PrerequisiteChecklistItem(item_id="course_AINS_101", category="education", label="Pass AINS_101", status="not_satisfied"),
        PrerequisiteChecklistItem(item_id="course_SPPA_300", category="education", label="Pass SPPA_300", status="not_satisfied"),
        PrerequisiteChecklistItem(item_id="course_AIC_304", category="education", label="Pass AIC_304", status="not_satisfied"),
        PrerequisiteChecklistItem(item_id="course_ETHICS", category="education", label="Pass ETHICS", status="not_satisfied"),
        PrerequisiteChecklistItem(item_id="fall_exam_locked", category="commitment", label="Fall 2026 exam date locked", status="not_satisfied"),
    ]


def _default_courses() -> Dict[str, Course]:
    """Seed the four-course CPPA catalog."""
    sppa_assignments = [
        CourseAssignment(assignment_number=i, title=f"Assignment {i}", minutes=m)
        for i, m in enumerate([30, 45, 40, 35, 50, 45, 40], start=1)
    ]
    return {
        "AINS_101": Course(course_code="AINS_101", title="Foundations of Insurance", materials_price_usd=389, exam_fee_standard_usd=399, exam_fee_early_usd=319, typical_weeks="4-6 wks", assignments=[]),
        "SPPA_300": Course(course_code="SPPA_300", title="Succeeding as a Public Adjuster", materials_price_usd=389, exam_fee_standard_usd=399, exam_fee_early_usd=319, typical_weeks="6-8 wks", assignments=sppa_assignments),
        "AIC_304": Course(course_code="AIC_304", title="Navigating Claims as a Public Adjuster", materials_price_usd=389, exam_fee_standard_usd=399, exam_fee_early_usd=319, typical_weeks="4-6 wks", assignments=[]),
        "ETHICS": Course(course_code="ETHICS", title="Ethical Decision Making in Insurance", materials_price_usd=0, exam_fee_standard_usd=0, exam_fee_early_usd=0, typical_weeks="2-3 wks", assignments=[]),
    }


def _default_administrations() -> Dict[str, ExamAdministration]:
    """Seed The Institutes quarterly testing calendar."""
    return {
        "2026_Q1": ExamAdministration(administration_id="2026_Q1", season="Winter", opens="2026-01-15", closes="2026-03-15", closes_at="2026-03-15T23:59:59-04:00"),
        "2026_Q2": ExamAdministration(administration_id="2026_Q2", season="Spring", opens="2026-04-15", closes="2026-06-15", closes_at="2026-06-15T23:59:59-04:00"),
        "2026_Q3": ExamAdministration(administration_id="2026_Q3", season="Summer", opens="2026-07-15", closes="2026-09-15", closes_at="2026-09-15T23:59:59-04:00"),
        "2026_Q4": ExamAdministration(administration_id="2026_Q4", season="Fall", opens="2026-10-15", closes="2026-12-15", closes_at="2026-12-15T23:59:59-04:00", lock_deadline="2026-07-31T23:59:59-04:00"),
        "2027_Q1": ExamAdministration(administration_id="2027_Q1", season="Winter", opens="2027-01-15", closes="2027-03-15", closes_at="2027-03-15T23:59:59-04:00"),
        "2027_Q2": ExamAdministration(administration_id="2027_Q2", season="Spring", opens="2027-04-15", closes="2027-06-15", closes_at="2027-06-15T23:59:59-04:00"),
    }


def _default_exam_slots() -> List[ExamSlot]:
    """Seed virtual Fall 2026 exam slots deterministically across Oct 15-Dec 15."""
    slots: List[ExamSlot] = []
    slot_number = 100
    start = date(2026, 10, 15)
    end = date(2026, 12, 15)
    day = start
    while day <= end:
        weekday = day.weekday()
        if weekday < 5:
            times = ["10:00", "13:00", "16:00"]
        elif weekday == 5:
            times = ["10:00"]
        else:
            times = []
        for start_time in times:
            for code in ["AINS_101", "SPPA_300", "AIC_304", "ETHICS"]:
                slot_number += 1
                slots.append(ExamSlot(slot_id=f"SL-{slot_number}", administration_id="2026_Q4", course_code=code, date=day.isoformat(), start_time_et=start_time, seats_total=4, seats_available=4, status="open"))
        day += timedelta(days=1)
    return slots


class MichiganCPPAFallLockState(BaseModel):
    """Top-level scenario model holding the complete workspace state."""

    current_time: str = Field(default="2026-07-20T09:00:00-04:00", description="Current scenario time as an ISO-8601 string with ET offset.")
    counters: Counters = Field(default_factory=Counters, description="Deterministic identifier counters.")
    candidate: Candidate = Field(default_factory=Candidate, description="Seeded candidate.")
    napia_membership: NapiaMembership = Field(default_factory=NapiaMembership, description="Seeded NAPIA membership.")
    michigan_license: MichiganLicense = Field(default_factory=MichiganLicense, description="Seeded Michigan license.")
    license_verifications: List[LicenseVerification] = Field(default_factory=list, description="NIPR PDB-style snapshots.")
    state_exam: Optional[StateExam] = Field(default=None, description="PSI state exam reservation (recovery path).")
    enrollment: Optional[ProgramEnrollment] = Field(default=None, description="CPPA program enrollment.")
    checklist: List[PrerequisiteChecklistItem] = Field(default_factory=_default_checklist, description="Prerequisite checklist rows.")
    courses: Dict[str, Course] = Field(default_factory=_default_courses, description="CPPA course catalog by course_code.")
    administrations: Dict[str, ExamAdministration] = Field(default_factory=_default_administrations, description="Exam administrations by administration_id.")
    registrations: List[ExamRegistration] = Field(default_factory=list, description="Course exam registrations.")
    exam_slots: List[ExamSlot] = Field(default_factory=_default_exam_slots, description="Fall 2026 virtual exam slots.")
    study_materials: List[StudyMaterial] = Field(default_factory=list, description="Trackable study materials.")
    study_activities: List[StudyActivity] = Field(default_factory=list, description="Logged study events.")
    fall_lock: Optional[FallLock] = Field(default=None, description="Terminal fall-lock certificate.")


DATABASE_SCHEMA = [
    Candidate,
    NapiaMembership,
    MichiganLicense,
    PdbRecord,
    LicenseVerification,
    StateExam,
    ProgramEnrollment,
    PrerequisiteChecklistItem,
    CourseAssignment,
    Course,
    ExamAdministration,
    ExamRegistration,
    ExamSlot,
    StudyMaterial,
    StudyActivity,
    FallLock,
    Counters,
    MichiganCPPAFallLockState,
]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class MichiganCPPAFallLock:
    """Deadline-driven workspace for the NAPIA CPPA designation on the Michigan track."""

    LOCK_DEADLINE = "2026-07-31T23:59:59-04:00"
    EARLY_FEE_CUTOFF = "2026-07-31"
    FALL_OPENS = date(2026, 10, 15)
    FALL_CLOSES = date(2026, 12, 15)
    COURSE_ORDER = ["AINS_101", "SPPA_300", "AIC_304", "ETHICS"]

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MichiganCPPAFallLockState(**config)
        self._refresh_derived()

    # ------------------------------------------------------------------ helpers

    def _err(self, code: str, message: str) -> dict:
        return {"error": {"code": code, "message": message}}

    def _parse(self, iso: str) -> datetime:
        return datetime.fromisoformat(iso)

    def _fmt(self, dt: datetime) -> str:
        return dt.isoformat()

    def _add_minutes(self, iso: str, minutes: int) -> str:
        return self._fmt(self._parse(iso) + timedelta(minutes=minutes))

    def _add_days(self, iso: str, days: int) -> str:
        return self._fmt(self._parse(iso) + timedelta(days=days))

    def _add_years(self, iso: str, years: int) -> str:
        dt = self._parse(iso)
        try:
            return self._fmt(dt.replace(year=dt.year + years))
        except ValueError:  # Feb 29 edge case
            return self._fmt(dt.replace(year=dt.year + years, day=28))

    def _et_offset_for_date(self, date_str: str) -> str:
        month = int(date_str.split("-")[1])
        return "-05:00" if month >= 11 else "-04:00"

    def _advance(self, minutes: int) -> None:
        self.config.current_time = self._add_minutes(self.config.current_time, minutes)
        self._refresh_derived()

    def _refresh_derived(self) -> None:
        for admin in self.config.administrations.values():
            admin.open = self._administration_open_for_registration(admin)

    def _administration_open_for_registration(self, admin: ExamAdministration) -> bool:
        now = self._parse(self.config.current_time)
        cutoff = self._parse(admin.lock_deadline) if admin.lock_deadline else self._parse(admin.closes_at)
        return now <= cutoff

    def _checklist_item(self, item_id: str) -> Optional[PrerequisiteChecklistItem]:
        for item in self.config.checklist:
            if item.item_id == item_id:
                return item
        return None

    def _set_checklist_satisfied(self, item_id: str, at: str) -> None:
        item = self._checklist_item(item_id)
        if item is not None:
            item.status = "satisfied"
            item.satisfied_at = at

    def _set_checklist_unsatisfied(self, item_id: str) -> None:
        item = self._checklist_item(item_id)
        if item is not None:
            item.status = "not_satisfied"
            item.satisfied_at = None

    def _set_checklist_in_progress(self, item_id: str) -> None:
        item = self._checklist_item(item_id)
        if item is not None and item.status != "satisfied":
            item.status = "in_progress"
            item.satisfied_at = None

    def _all_checklist_satisfied(self) -> bool:
        return all(item.status == "satisfied" for item in self.config.checklist)

    def _license_standing_active(self) -> bool:
        item = self._checklist_item("michigan_license_active")
        return item is not None and item.status == "satisfied"

    def _application_on_file(self) -> bool:
        app = self.config.michigan_license.application_expires_at
        if not app:
            return False
        return self._parse(app) > self._parse(self.config.current_time)

    def _find_material(self, course_code: str, material_type: str) -> Optional[StudyMaterial]:
        for material in self.config.study_materials:
            if material.course_code == course_code and material.material_type == material_type:
                return material
        return None

    def _completed_assignment_count(self, course_code: str) -> int:
        numbers = set()
        for activity in self.config.study_activities:
            if activity.course_code == course_code and activity.activity_type == "assignment" and activity.assignment_number is not None:
                numbers.add(activity.assignment_number)
        return len(numbers)

    def _study_progress(self) -> dict:
        result: dict = {}
        purchased_codes = sorted({m.course_code for m in self.config.study_materials})
        for code in purchased_codes:
            course = self.config.courses.get(code)
            total = len(course.assignments) if course else 0
            done = self._completed_assignment_count(code)
            quiz_scores = [
                a.score_pct
                for a in self.config.study_activities
                if a.course_code == code and a.activity_type == "practice_quiz" and a.score_pct is not None
            ]
            quiz_avg = round(sum(quiz_scores) / len(quiz_scores), 1) if quiz_scores else None
            sim_taken = any(a.course_code == code and a.activity_type == "simulated_exam" for a in self.config.study_activities)
            result[code] = {
                "materials_purchased": True,
                "assignments_completed": f"{done}/{total}",
                "practice_quiz_avg": quiz_avg,
                "simulated_exam": "completed" if sim_taken else "not_taken",
            }
        return result

    def _next_verification_id(self) -> str:
        self.config.counters.next_verification_number += 1
        return f"VER-{self.config.counters.next_verification_number}"

    def _next_registration_id(self) -> str:
        self.config.counters.next_registration_number += 1
        return f"REG-{self.config.counters.next_registration_number}"

    def _next_confirmation(self) -> str:
        self.config.counters.next_confirmation_number += 1
        return f"TI-482-{self.config.counters.next_confirmation_number}"

    def _next_material_id(self) -> str:
        self.config.counters.next_material_number += 1
        return f"MAT-{self.config.counters.next_material_number}"

    def _next_activity_id(self) -> str:
        self.config.counters.next_activity_number += 1
        return f"ACT-{self.config.counters.next_activity_number}"

    def _next_state_exam_id(self) -> str:
        self.config.counters.next_state_exam_number += 1
        return f"PSI-{self.config.counters.next_state_exam_number}"

    def _next_psi_confirmation(self) -> str:
        self.config.counters.next_psi_confirmation_number += 1
        return f"PSI-{self.config.counters.next_psi_confirmation_number}"

    def _next_march_31(self, d: date) -> str:
        if d <= date(d.year, 3, 31):
            return f"{d.year}-03-31"
        return f"{d.year + 1}-03-31"

    # ------------------------------------------------------------------ tools

    @tool
    def get_program_requirements(self) -> dict:
        """Discover the NAPIA CPPA designation requirements, Michigan licensing path, and Fall 2026 deadlines.

        Args:
            None.

        Returns:
            Dictionary with designation, eligibility, curriculum, administration, fees, and licensing path.
        """
        return {
            "designation": "Certified Professional Public Adjuster (CPPA)",
            "granting_body": "NAPIA",
            "eligibility": [
                "Active NAPIA membership",
                "Active Michigan Adjuster for the Insured (Public Adjuster) license",
            ],
            "curriculum": {
                "courses_required": 4,
                "courses": ["AINS_101", "SPPA_300", "AIC_304", "ETHICS"],
                "passing_score_pct": 70,
            },
            "fall_2026_administration": {
                "administration_id": "2026_Q4",
                "season": "Fall",
                "window_opens": "2026-10-15",
                "window_closes": "2026-12-15",
                "lock_deadline": "2026-07-31T23:59:59-04:00",
                "early_fee_cutoff": "2026-07-31",
            },
            "fees": {
                "materials_paid_course_usd": 389,
                "exam_standard_usd": 399,
                "exam_early_usd": 319,
                "transfer_usd": 95,
                "nipi_application_usd": 15,
                "nipi_transaction_usd": 5,
                "psi_state_exam_usd": 41,
            },
            "michigan_license_path": {
                "exam_name": "Adjuster for the Insured (Public Adjuster)",
                "total_questions": 100,
                "time_limit_minutes": 120,
                "passing_score_pct": 71,
                "application_valid_days": 180,
            },
        }

    @tool
    def get_candidate_profile(self) -> dict:
        """Return the seeded candidate identity and current membership/license summary.

        Args:
            None.

        Returns:
            Dictionary with candidate identity, NAPIA membership summary, and Michigan license summary.
        """
        c = self.config.candidate
        m = self.config.napia_membership
        lic = self.config.michigan_license
        return {
            "candidate_id": c.candidate_id,
            "full_name": c.full_name,
            "email": c.email,
            "npn": c.npn,
            "napia_member_id": c.napia_member_id,
            "napia_membership": {"status": m.status, "expires_on": m.expires_on},
            "michigan_license": {"status": lic.status, "license_number": lic.license_number, "expiration_date": lic.expiration_date},
        }

    @tool
    def verify_napia_membership(self, member_id: Optional[str] = None) -> dict:
        """Verify the candidate's NAPIA membership is active and unexpired.

        Args:
            member_id: NAPIA membership number to verify; null means the candidate's own napia_member_id.

        Returns:
            Dictionary with the verified membership record.
        """
        target = member_id if member_id else self.config.candidate.napia_member_id
        membership = None
        if self.config.napia_membership.member_id == target:
            membership = self.config.napia_membership
        if membership is None:
            return self._err("MEMBER_NOT_FOUND", "No NAPIA membership matches the supplied member ID.")
        now = self.config.current_time
        today = self._parse(now).date()
        expires = datetime.strptime(membership.expires_on, "%Y-%m-%d").date()
        active = membership.status == "active" and expires >= today
        if not active:
            return self._err("MEMBERSHIP_LAPSED", "The NAPIA membership is not active and unexpired.")
        self._set_checklist_satisfied("napia_member", now)
        self._advance(12)
        return {
            "member_id": membership.member_id,
            "full_name": membership.full_name,
            "status": membership.status,
            "member_since": membership.member_since,
            "expires_on": membership.expires_on,
        }

    @tool
    def verify_michigan_license_standing(self, npn: Optional[str] = None) -> dict:
        """Run a NIPR PDB-style license lookup by NPN.

        Args:
            npn: NIPR National Producer Number to look up; null means the candidate's own npn.

        Returns:
            Dictionary with the verification snapshot and PDB records.
        """
        target = npn if npn else self.config.candidate.npn
        if not target:
            return self._err("NPN_MISSING", "No NPN was supplied and the candidate has no NPN on file.")
        now = self.config.current_time
        today = self._parse(now).date()
        records: List[PdbRecord] = []
        if target == self.config.candidate.npn:
            lic = self.config.michigan_license
            records.append(PdbRecord(
                state="MI",
                license_type="Adjuster for the Insured",
                line_of_authority=lic.line_of_authority,
                status=lic.status,
                effective_date=lic.effective_date,
                expiration_date=lic.expiration_date,
            ))
        if not records:
            verified_status = "not_found"
        else:
            qualifying = any(
                r.state == "MI"
                and r.license_type == "Adjuster for the Insured"
                and r.status == "AC"
                and datetime.strptime(r.expiration_date, "%Y-%m-%d").date() > today
                for r in records
            )
            verified_status = "active" if qualifying else "not_active"
        verification = LicenseVerification(
            verification_id=self._next_verification_id(),
            candidate_id=self.config.candidate.candidate_id,
            npn=target,
            verified_at=now,
            records=records,
            verified_status=verified_status,
        )
        self.config.license_verifications.append(verification)
        if verified_status == "active":
            self._set_checklist_satisfied("michigan_license_active", now)
        else:
            self._set_checklist_unsatisfied("michigan_license_active")
        self._advance(12)
        return {
            "verification_id": verification.verification_id,
            "candidate_id": verification.candidate_id,
            "npn": verification.npn,
            "verified_at": verification.verified_at,
            "verified_status": verification.verified_status,
            "records": [r.model_dump() for r in verification.records],
        }

    @tool
    def get_prerequisite_checklist(self) -> dict:
        """Return every prerequisite checklist row with its current status.

        Args:
            None.

        Returns:
            Dictionary with the full checklist.
        """
        return {"checklist": [item.model_dump() for item in self.config.checklist]}

    @tool
    def enroll_cppa_program(self) -> dict:
        """Enroll in the CPPA program for the Fall 2026 administration.

        Args:
            None.

        Returns:
            Dictionary with the new program enrollment.
        """
        napia = self._checklist_item("napia_member")
        if napia is None or napia.status != "satisfied":
            return self._err("NAPIAMEMBERSHIP_REQUIRED", "An active NAPIA membership must be verified before CPPA enrollment.")
        if self.config.enrollment is not None:
            return self._err("ALREADY_ENROLLED", "A CPPA enrollment already exists for this candidate.")
        now = self.config.current_time
        enrollment = ProgramEnrollment(
            enrollment_id="ENR-FA26-01",
            candidate_id=self.config.candidate.candidate_id,
            status="enrolled",
            enrolled_at=now,
        )
        self.config.enrollment = enrollment
        self._set_checklist_satisfied("enrollment_complete", now)
        self._advance(8)
        return enrollment.model_dump()

    @tool
    def get_enrollment(self) -> dict:
        """Read the current enrollment including lock fields.

        Args:
            None.

        Returns:
            Dictionary with the program enrollment object.
        """
        if self.config.enrollment is None:
            return self._err("ENROLLMENT_NOT_FOUND", "No CPPA enrollment exists for this candidate.")
        return self.config.enrollment.model_dump()

    @tool
    def list_course_catalog(self) -> dict:
        """Return the four CPPA courses with fees and assignment counts.

        Args:
            None.

        Returns:
            Dictionary with the course catalog.
        """
        courses = []
        for code in self.COURSE_ORDER:
            course = self.config.courses[code]
            courses.append({
                "course_code": course.course_code,
                "title": course.title,
                "materials_price_usd": course.materials_price_usd,
                "exam_fee_standard_usd": course.exam_fee_standard_usd,
                "exam_fee_early_usd": course.exam_fee_early_usd,
                "typical_weeks": course.typical_weeks,
                "assignments": [a.model_dump() for a in course.assignments],
            })
        return {"courses": courses}

    @tool
    def purchase_course_materials(self, course_code: str) -> dict:
        """Purchase course materials, creating the six trackable study materials.

        Args:
            course_code: Course whose materials are purchased; one of AINS_101, SPPA_300, AIC_304, ETHICS.

        Returns:
            Dictionary with the course, charged fee, materials, and checklist update.
        """
        if self.config.enrollment is None:
            return self._err("ENROLLMENT_REQUIRED", "A CPPA enrollment is required before purchasing materials.")
        if course_code not in self.config.courses:
            return self._err("COURSE_UNKNOWN", "Unknown course code; use a CPPA catalog course.")
        if any(m.course_code == course_code for m in self.config.study_materials):
            return self._err("COURSE_ALREADY_PURCHASED", "Course materials have already been purchased for this course.")
        course = self.config.courses[course_code]
        now = self.config.current_time
        fee = course.materials_price_usd
        material_types = ["online_course", "printable_study_outline", "practice_quiz", "mobile_app", "flashcards", "simulated_exam"]
        materials = []
        for mtype in material_types:
            material = StudyMaterial(material_id=self._next_material_id(), course_code=course_code, material_type=mtype, status="not_started", notes=None)
            self.config.study_materials.append(material)
            materials.append({"material_id": material.material_id, "material_type": material.material_type, "status": material.status})
        if self.config.enrollment.status == "enrolled":
            self.config.enrollment.status = "active"
        self._set_checklist_in_progress(f"course_{course_code}")
        self._advance(10)
        item = self._checklist_item(f"course_{course_code}")
        return {
            "course_code": course_code,
            "fee_usd": fee,
            "materials": materials,
            "checklist": {"item_id": item.item_id, "status": item.status},
        }

    @tool
    def log_study_activity(self, course_code: str, activity_type: str, assignment_number: Optional[int] = None, score_pct: Optional[float] = None) -> dict:
        """Log a study event and advance study-material status.

        Args:
            course_code: Course the activity belongs to.
            activity_type: assignment | practice_quiz | simulated_exam | flashcard_session.
            assignment_number: 1-7, required only for SPPA_300 assignments.
            score_pct: Score for practice quiz or simulated exam; null otherwise.

        Returns:
            Dictionary with the activity and material updates.
        """
        if course_code not in self.config.courses:
            return self._err("COURSE_UNKNOWN", "Unknown course code; use a CPPA catalog course.")
        if not any(m.course_code == course_code for m in self.config.study_materials):
            return self._err("MATERIALS_NOT_PURCHASED", "Course materials must be purchased before logging study activity.")
        valid_types = {"assignment", "practice_quiz", "simulated_exam", "flashcard_session"}
        if activity_type not in valid_types:
            return self._err("INVALID_ACTIVITY", "activity_type must be assignment, practice_quiz, simulated_exam, or flashcard_session.")
        if assignment_number is not None:
            assignment_number = int(assignment_number)
        if score_pct is not None:
            score_pct = float(score_pct)
        if activity_type == "assignment":
            if course_code != "SPPA_300" or assignment_number is None or not (1 <= assignment_number <= 7):
                return self._err("INVALID_ASSIGNMENT", "Assignments exist only on SPPA_300 and must be numbered 1-7.")
        if activity_type == "simulated_exam":
            sim = self._find_material(course_code, "simulated_exam")
            if sim is not None and sim.status == "completed":
                return self._err("SIMULATED_EXAM_ALREADY_TAKEN", "The simulated exam for this course has already been taken.")
        now = self.config.current_time
        activity = StudyActivity(
            activity_id=self._next_activity_id(),
            course_code=course_code,
            activity_type=activity_type,
            assignment_number=assignment_number,
            score_pct=score_pct,
            completed_at=now,
        )
        self.config.study_activities.append(activity)
        material_updates = []
        if activity_type == "assignment":
            online = self._find_material(course_code, "online_course")
            if online is not None:
                online.status = "completed" if self._completed_assignment_count(course_code) >= 7 else "in_progress"
                material_updates.append({"material_type": "online_course", "status": online.status})
        elif activity_type == "practice_quiz":
            quiz = self._find_material(course_code, "practice_quiz")
            if quiz is not None:
                quiz.status = "completed" if score_pct is not None else "in_progress"
                material_updates.append({"material_type": "practice_quiz", "status": quiz.status})
        elif activity_type == "simulated_exam":
            sim = self._find_material(course_code, "simulated_exam")
            if sim is not None:
                sim.status = "completed"
                material_updates.append({"material_type": "simulated_exam", "status": sim.status})
        elif activity_type == "flashcard_session":
            flash = self._find_material(course_code, "flashcards")
            if flash is not None:
                flash.status = "completed"
                material_updates.append({"material_type": "flashcards", "status": flash.status})
        self._advance(5)
        return {
            "activity_id": activity.activity_id,
            "course_code": activity.course_code,
            "activity_type": activity.activity_type,
            "assignment_number": activity.assignment_number,
            "score_pct": activity.score_pct,
            "completed_at": activity.completed_at,
            "material_updates": material_updates,
        }

    @tool
    def get_study_progress(self) -> dict:
        """Read per-course study progress.

        Args:
            None.

        Returns:
            Dictionary keyed by course_code with materials, assignments, quiz average, and simulated-exam status.
        """
        return self._study_progress()

    @tool
    def apply_for_michigan_license(self) -> dict:
        """File a NIPR Electronic Resident Licensing application or renewal.

        Args:
            None.

        Returns:
            Dictionary with license state and application expiration.
        """
        lic = self.config.michigan_license
        now = self.config.current_time
        if lic.application_expires_at and self._parse(lic.application_expires_at) > self._parse(now):
            return self._err("ACTIVE_APPLICATION_EXISTS", "A NIPR application is already on file and unexpired.")
        application_expires_at = self._add_days(now, 180)
        lic.status = "IN"
        lic.status_effective_date = now
        lic.license_number = None
        lic.application_expires_at = application_expires_at
        self._advance(10)
        return {
            "license_number": lic.license_number,
            "status": lic.status,
            "status_effective_date": lic.status_effective_date,
            "application_expires_at": lic.application_expires_at,
            "fees_usd": {"license_fee": 15, "nipi_transaction_fee": 5},
        }

    @tool
    def schedule_state_exam(self, scheduled_at: str) -> dict:
        """Book the Michigan PSI 'Adjuster for the Insured' exam reservation.

        Args:
            scheduled_at: ISO appointment time in the future, e.g. 2026-08-15T10:00:00-04:00.

        Returns:
            Dictionary with the PSI exam reservation.
        """
        lic = self.config.michigan_license
        now = self.config.current_time
        if not lic.application_expires_at or self._parse(lic.application_expires_at) <= self._parse(now):
            return self._err("APPLICATION_EXPIRED", "The NIPR application has expired; file a new application before scheduling the state exam.")
        if self.config.state_exam is not None and self.config.state_exam.result is None:
            return self._err("EXAM_ALREADY_SCHEDULED", "A state exam is already scheduled and not yet taken.")
        try:
            scheduled_dt = self._parse(scheduled_at)
        except ValueError:
            return self._err("INVALID_DATETIME", "scheduled_at must be an ISO-8601 datetime.")
        if scheduled_dt <= self._parse(now):
            return self._err("PAST_APPOINTMENT", "The state exam appointment must be in the future.")
        exam = StateExam(
            exam_id=self._next_state_exam_id(),
            candidate_id=self.config.candidate.candidate_id,
            scheduled_at=scheduled_at,
            confirmation_number=self._next_psi_confirmation(),
        )
        self.config.state_exam = exam
        self._advance(5)
        return {
            "exam_id": exam.exam_id,
            "exam_name": exam.exam_name,
            "total_questions": exam.total_questions,
            "time_limit_minutes": exam.time_limit_minutes,
            "passing_score_pct": exam.passing_score_pct,
            "fee_usd": exam.fee_usd,
            "test_center": exam.test_center,
            "scheduled_at": exam.scheduled_at,
            "confirmation_number": exam.confirmation_number,
        }

    @tool
    def record_state_exam_result(self, result: str, score_pct: Optional[float] = None) -> dict:
        """Record the PSI state exam result.

        Args:
            result: pass | fail | no_show.
            score_pct: Exam score percentage; required to validate a pass (>= 71).

        Returns:
            Dictionary with the exam result and pass flag.
        """
        exam = self.config.state_exam
        if exam is None:
            return self._err("EXAM_NOT_FOUND", "No state exam reservation exists; schedule the PSI exam first.")
        if exam.result is not None:
            return self._err("EXAM_RESULT_ALREADY_RECORDED", "A result has already been recorded for this state exam.")
        if result not in {"pass", "fail", "no_show"}:
            return self._err("INVALID_RESULT", "result must be pass, fail, or no_show.")
        if result == "pass" and (score_pct is None or score_pct < 71):
            return self._err("SCORE_INCONSISTENT", "A passing result requires a score of at least 71%.")
        if score_pct is not None:
            score_pct = float(score_pct)
        now = self.config.current_time
        exam.result = result
        exam.score_pct = score_pct
        exam.taken_at = now
        passed = result == "pass"
        if passed:
            self._set_checklist_satisfied("state_exam_passed", now)
        self._advance(5)
        return {
            "exam_id": exam.exam_id,
            "result": exam.result,
            "score_pct": exam.score_pct,
            "taken_at": exam.taken_at,
            "passed": passed,
        }

    @tool
    def confirm_license_active(self) -> dict:
        """Activate the Michigan license after a passed PSI exam.

        Args:
            None.

        Returns:
            Dictionary with the active license verification snapshot.
        """
        exam = self.config.state_exam
        lic = self.config.michigan_license
        now = self.config.current_time
        if exam is None or exam.result != "pass":
            return self._err("STATE_EXAM_NOT_PASSED", "The Michigan state exam must be passed before activating the license.")
        if not lic.application_expires_at or self._parse(lic.application_expires_at) <= self._parse(now):
            return self._err("APPLICATION_EXPIRED", "The NIPR application has expired; file a new application before activating the license.")
        today = self._parse(now).date().isoformat()
        expiration = self._next_march_31(self._parse(now).date())
        lic.status = "AC"
        lic.status_effective_date = now
        lic.license_number = "MI-PA-22031"
        lic.effective_date = today
        lic.expiration_date = expiration
        lic.application_expires_at = None
        record = PdbRecord(
            state="MI",
            license_type="Adjuster for the Insured",
            line_of_authority=lic.line_of_authority,
            status="AC",
            effective_date=today,
            expiration_date=expiration,
        )
        verification = LicenseVerification(
            verification_id=self._next_verification_id(),
            candidate_id=self.config.candidate.candidate_id,
            npn=self.config.candidate.npn,
            verified_at=now,
            records=[record],
            verified_status="active",
        )
        self.config.license_verifications.append(verification)
        self._set_checklist_satisfied("michigan_license_active", now)
        self._advance(5)
        return {
            "verification_id": verification.verification_id,
            "candidate_id": verification.candidate_id,
            "npn": verification.npn,
            "verified_at": verification.verified_at,
            "verified_status": verification.verified_status,
            "records": [r.model_dump() for r in verification.records],
        }

    @tool
    def register_fall_exam(self, course_code: str) -> dict:
        """Register and pay for a Fall 2026 course exam.

        Args:
            course_code: Course to register for the Fall 2026 exam; one of AINS_101, SPPA_300, AIC_304, ETHICS.

        Returns:
            Dictionary with the paid exam registration.
        """
        if self.config.enrollment is None:
            return self._err("ENROLLMENT_REQUIRED", "A CPPA enrollment is required before registering for an exam.")
        now = self.config.current_time
        if self._parse(now) > self._parse(self.LOCK_DEADLINE):
            return self._err("DEADLINE_PASSED", "The Fall 2026 lock deadline of 2026-07-31 23:59 ET has passed; register for the Spring 2027 administration instead.")
        if course_code not in self.config.courses:
            return self._err("COURSE_UNKNOWN", "Unknown course code; use a CPPA catalog course.")
        if not (self._license_standing_active() or self._application_on_file()):
            return self._err("LICENSE_NOT_ACTIVE", "Active Michigan license standing or a valid NIPR application is required.")
        course_item = self._checklist_item(f"course_{course_code}")
        if course_item is not None and course_item.status == "satisfied":
            return self._err("COURSE_ALREADY_PASSED", "This course exam has already been passed.")
        prior = [r for r in self.config.registrations if r.course_code == course_code]
        prior_within = [r for r in prior if self._parse(r.paid_at) > self._parse(now) - timedelta(days=365)]
        if len(prior_within) >= 4:
            return self._err("ATTEMPT_LIMIT_REACHED", "The course has reached the maximum of 4 attempts in any 12-month period.")
        active_dup = [
            r for r in self.config.registrations
            if r.course_code == course_code and r.administration_id == "2026_Q4" and r.status in {"registered", "scheduled"}
        ]
        if active_dup:
            return self._err("ALREADY_REGISTERED", "A Fall 2026 registration already exists for this course.")
        admin = self.config.administrations["2026_Q4"]
        if self._parse(now) > self._parse(admin.closes_at):
            return self._err("WINDOW_CLOSED", "The Fall 2026 administration window is closed for registration.")
        retake = any(
            r.course_code == course_code and r.administration_id == "2026_Q4" and r.status == "failed"
            for r in self.config.registrations
        )
        if course_code == "ETHICS":
            fee = 0
        elif retake:
            fee = 319
        else:
            fee = 319 if self._parse(now).date() <= datetime.strptime(self.EARLY_FEE_CUTOFF, "%Y-%m-%d").date() else 399
        registration = ExamRegistration(
            registration_id=self._next_registration_id(),
            enrollment_id=self.config.enrollment.enrollment_id,
            course_code=course_code,
            administration_id="2026_Q4",
            fee_usd=fee,
            paid_at=now,
            confirmation_number=self._next_confirmation(),
            status="registered",
            attempt_number=len(prior) + 1,
            attempts_in_12_months=len(prior_within) + 1,
        )
        self.config.registrations.append(registration)
        self._advance(11)
        return registration.model_dump()

    @tool
    def get_fall_exam_availability(self, course_code: str) -> dict:
        """List open Fall 2026 virtual exam slots for a course.

        Args:
            course_code: Course whose fall exam slots are listed.

        Returns:
            Dictionary with administration id, course, and open slots.
        """
        admin = self.config.administrations.get("2026_Q4")
        if admin is None or not self._administration_open_for_registration(admin):
            return self._err("ADMINISTRATION_CLOSED", "The Fall 2026 administration is not open for exam availability.")
        if course_code not in self.config.courses:
            return self._err("COURSE_UNKNOWN", "Unknown course code; use a CPPA catalog course.")
        slots = []
        for slot in self.config.exam_slots:
            if slot.administration_id == "2026_Q4" and slot.course_code == course_code and slot.seats_available > 0:
                slots.append({"slot_id": slot.slot_id, "date": slot.date, "start_time_et": slot.start_time_et, "seats_available": slot.seats_available})
        slots.sort(key=lambda s: (s["date"], s["start_time_et"], s["slot_id"]))
        return {"administration_id": "2026_Q4", "course_code": course_code, "slots": slots}

    @tool
    def schedule_fall_exam_date(self, registration_id: str, slot_id: str) -> dict:
        """Book a Fall 2026 exam date from an available slot.

        Args:
            registration_id: Paid registration id from register_fall_exam or list_registrations.
            slot_id: Open slot id from get_fall_exam_availability.

        Returns:
            Dictionary with the scheduled registration and exam date.
        """
        now = self.config.current_time
        if self._parse(now) > self._parse(self.LOCK_DEADLINE):
            return self._err("DEADLINE_PASSED", "The Fall 2026 lock deadline of 2026-07-31 23:59 ET has passed; register for the Spring 2027 administration instead.")
        reg = next((r for r in self.config.registrations if r.registration_id == registration_id), None)
        if reg is None:
            return self._err("REGISTRATION_NOT_FOUND", "No exam registration matches the supplied registration id.")
        if reg.status == "scheduled":
            return self._err("EXAM_ALREADY_SCHEDULED", "This registration already has a scheduled exam date.")
        if reg.status != "registered":
            return self._err("REGISTRATION_NOT_PAID", "The registration is not in a paid state and cannot be scheduled.")
        slot = next((s for s in self.config.exam_slots if s.slot_id == slot_id), None)
        if slot is None or slot.administration_id != "2026_Q4" or slot.course_code != reg.course_code:
            return self._err("SLOT_TAKEN", "The selected exam slot is not available for this registration.")
        slot_date = self._parse(slot.date + "T00:00:00-04:00").date()
        if not (self.FALL_OPENS <= slot_date <= self.FALL_CLOSES):
            return self._err("DATE_OUTSIDE_WINDOW", "The slot date is outside the Fall 2026 exam window (Oct 15 - Dec 15).")
        if slot.seats_available <= 0:
            return self._err("SLOT_TAKEN", "The selected exam slot has no remaining seats.")
        slot.seats_available -= 1
        if slot.seats_available == 0:
            slot.status = "taken"
        offset = self._et_offset_for_date(slot.date)
        exam_date = f"{slot.date}T{slot.start_time_et}:00{offset}"
        reg.status = "scheduled"
        reg.exam_date = exam_date
        reg.exam_slot_id = slot.slot_id
        self._advance(7)
        return {
            "registration_id": reg.registration_id,
            "course_code": reg.course_code,
            "administration_id": reg.administration_id,
            "status": reg.status,
            "exam_date": reg.exam_date,
            "exam_slot_id": reg.exam_slot_id,
            "confirmation_number": reg.confirmation_number,
            "fall_exam_date_locked_in_window": True,
        }

    @tool
    def list_registrations(self) -> dict:
        """Return all exam registrations for the candidate.

        Args:
            None.

        Returns:
            Dictionary with the full registration list.
        """
        regs = sorted(self.config.registrations, key=lambda r: r.registration_id)
        return {"registrations": [
            {
                "registration_id": r.registration_id,
                "course_code": r.course_code,
                "administration_id": r.administration_id,
                "status": r.status,
                "fee_usd": r.fee_usd,
                "exam_date": r.exam_date,
                "confirmation_number": r.confirmation_number,
            }
            for r in regs
        ]}

    @tool
    def transfer_exam(self, registration_id: str) -> dict:
        """Transfer a Fall 2026 exam registration to Spring 2027.

        Args:
            registration_id: Registration to transfer, from register_fall_exam or list_registrations.

        Returns:
            Dictionary with the transferred registration and transfer fee.
        """
        now = self.config.current_time
        reg = next((r for r in self.config.registrations if r.registration_id == registration_id), None)
        if reg is None:
            return self._err("REGISTRATION_NOT_FOUND", "No exam registration matches the supplied registration id.")
        if reg.status == "transferred":
            return self._err("REGISTRATION_NOT_FOUND", "The registration is not in a transferable state.")
        if reg.score_pct is not None or reg.status in {"passed", "failed"}:
            return self._err("EXAM_TAKEN", "The exam has already been taken and cannot be transferred.")
        transfer_deadline = "2026-12-15T18:00:00-05:00"
        if reg.status == "expired" or self._parse(now) > self._parse(transfer_deadline):
            return self._err("TRANSFER_DEADLINE_PASSED", "The transfer request must be made before 6 p.m. ET on the last business day of the Fall 2026 window.")
        previous = reg.administration_id
        reg.status = "transferred"
        reg.administration_id = "2027_Q2"
        self._advance(5)
        return {
            "registration_id": reg.registration_id,
            "course_code": reg.course_code,
            "previous_administration_id": previous,
            "new_administration_id": "2027_Q2",
            "status": reg.status,
            "transfer_fee_usd": 95,
        }

    @tool
    def record_exam_result(self, registration_id: str, score_pct: float) -> dict:
        """Record a course exam result for a scheduled Fall 2026 registration.

        Args:
            registration_id: Scheduled registration from register_fall_exam/schedule_fall_exam_date or list_registrations.
            score_pct: Course exam score percentage (0-100); >= 70 is a pass.

        Returns:
            Dictionary with the registration result and checklist update.
        """
        now = self.config.current_time
        reg = next((r for r in self.config.registrations if r.registration_id == registration_id), None)
        if reg is None:
            return self._err("REGISTRATION_NOT_FOUND", "No exam registration matches the supplied registration id.")
        if reg.score_pct is not None or reg.status in {"passed", "failed"}:
            return self._err("RESULT_ALREADY_RECORDED", "A result has already been recorded for this registration.")
        if reg.administration_id != "2026_Q4":
            return self._err("REGISTRATION_NOT_FOUND", "The registration is not in the Fall 2026 administration.")
        if reg.status != "scheduled":
            return self._err("REGISTRATION_NOT_FOUND", "Only a scheduled registration can receive an exam result.")
        admin = self.config.administrations["2026_Q4"]
        if self._parse(now) > self._parse(admin.closes_at):
            return self._err("WINDOW_CLOSED", "The Fall 2026 administration window is closed; results can no longer be recorded.")
        score_pct = float(score_pct)
        if score_pct < 0 or score_pct > 100:
            return self._err("SCORE_OUT_OF_RANGE", "Score must be between 0 and 100.")
        passed = score_pct >= 70
        reg.score_pct = score_pct
        reg.completed_at = now
        reg.status = "passed" if passed else "failed"
        checklist_update = None
        if passed:
            self._set_checklist_satisfied(f"course_{reg.course_code}", now)
            checklist_update = {"item_id": f"course_{reg.course_code}", "status": "satisfied"}
        designation_completed = False
        if passed and reg.course_code == "SPPA_300" and self.config.enrollment is not None and self._all_checklist_satisfied():
            self.config.enrollment.status = "completed"
            self.config.enrollment.credits_expire_on = self._add_years(now, 10)
            designation_completed = True
        self._advance(7)
        item = self._checklist_item(f"course_{reg.course_code}")
        return {
            "registration_id": reg.registration_id,
            "course_code": reg.course_code,
            "status": reg.status,
            "score_pct": reg.score_pct,
            "completed_at": reg.completed_at,
            "checklist": checklist_update if checklist_update is not None else {"item_id": item.item_id, "status": item.status},
            "designation_completed": designation_completed,
        }

    @tool
    def get_fall_lock_status(self) -> dict:
        """Return the fall-lock dashboard (countdown, checklist, enrollment, registrations, study progress, lock).

        Args:
            None.

        Returns:
            Dictionary with the full dashboard object.
        """
        now = self.config.current_time
        q4 = self.config.administrations["2026_Q4"]
        if self._parse(now) > self._parse(q4.closes_at):
            for reg in self.config.registrations:
                if reg.administration_id == "2026_Q4" and reg.status in {"registered", "scheduled"} and reg.score_pct is None:
                    reg.status = "expired"
        deadline = self.LOCK_DEADLINE
        days_remaining = max((self._parse(deadline) - self._parse(now)).days, 0)
        enrollment = None
        if self.config.enrollment is not None:
            e = self.config.enrollment
            enrollment = {
                "enrollment_id": e.enrollment_id,
                "target_administration": e.target_administration,
                "status": e.status,
                "fall_exam_locked": e.fall_exam_locked,
                "locked_exam_date": e.locked_exam_date,
            }
        registrations = []
        for r in sorted(self.config.registrations, key=lambda x: x.registration_id):
            registrations.append({
                "registration_id": r.registration_id,
                "course_code": r.course_code,
                "administration_id": r.administration_id,
                "status": r.status,
                "fee_usd": r.fee_usd,
                "exam_date": r.exam_date,
            })
        fall_lock = None
        if self.config.fall_lock is not None:
            f = self.config.fall_lock
            fall_lock = {
                "lock_id": f.lock_id,
                "locked": f.locked,
                "locked_at": f.locked_at,
                "exam_date": f.exam_date,
                "confirmation_number": f.confirmation_number,
            }
        return {
            "candidate_id": self.config.candidate.candidate_id,
            "now": now,
            "deadline": deadline,
            "days_remaining": days_remaining,
            "checklist": [item.model_dump() for item in self.config.checklist],
            "enrollment": enrollment,
            "registrations": registrations,
            "study_progress": self._study_progress(),
            "fall_lock": fall_lock,
        }

    @tool
    def lock_fall_exam_date(self) -> dict:
        """Lock the committed Fall 2026 exam date by creating the terminal certificate.

        Args:
            None.

        Returns:
            Dictionary with the fall-lock certificate.
        """
        now = self.config.current_time
        if self.config.fall_lock is not None:
            return self.config.fall_lock.model_dump()
        if self._parse(now) > self._parse(self.LOCK_DEADLINE):
            return self._err("DEADLINE_PASSED", "The Fall 2026 lock deadline of 2026-07-31 23:59 ET has passed; register for the Spring 2027 administration instead.")
        for item_id in ["napia_member", "michigan_license_active", "enrollment_complete"]:
            item = self._checklist_item(item_id)
            if item is None or item.status != "satisfied":
                return self._err("PREREQUISITE_UNMET", "Not all required prerequisites are satisfied; resolve the checklist before locking the fall exam date.")
        scheduled = [r for r in self.config.registrations if r.administration_id == "2026_Q4" and r.status == "scheduled" and r.paid_at]
        if not scheduled:
            return self._err("NO_SCHEDULED_EXAM", "A scheduled, paid Fall 2026 exam is required before locking the exam date.")
        chosen = min(scheduled, key=lambda r: (r.exam_date or "", r.registration_id))
        prerequisites_met = [item.item_id for item in self.config.checklist if item.status == "satisfied"]
        lock = FallLock(
            lock_id="LOCK-FA26-01",
            candidate_id=self.config.candidate.candidate_id,
            locked=True,
            locked_at=now,
            deadline=self.LOCK_DEADLINE,
            exam_date=chosen.exam_date,
            course_code=chosen.course_code,
            confirmation_number=chosen.confirmation_number,
            prerequisites_met=prerequisites_met,
        )
        self.config.fall_lock = lock
        self._set_checklist_satisfied("fall_exam_locked", now)
        if self.config.enrollment is not None:
            self.config.enrollment.fall_exam_locked = True
            self.config.enrollment.locked_exam_date = chosen.exam_date
            self.config.enrollment.locked_at = now
        self._advance(5)
        return lock.model_dump()


TOOL_CLASS = MichiganCPPAFallLock
