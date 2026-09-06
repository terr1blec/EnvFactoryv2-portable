from pydantic import BaseModel, Field
from typing import Dict, List, Optional
import random
from datetime import date, datetime, timedelta

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants and deterministic helpers
# ---------------------------------------------------------------------------

SUBJECTS = ["math", "rla", "science", "social_studies"]
SUBJECT_ORDER = {s: i for i, s in enumerate(SUBJECTS)}
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_ORDER = {d: i for i, d in enumerate(DAYS)}
TEST_CENTER = "Laurel County Adult Education - London (103 S. Broad St.)"

ZONE_LABELS = {
    "red": "Not Likely to Pass (100-133)",
    "yellow": "Too Close to Call (134-144)",
    "green": "Likely to Pass (145-200)",
}
ZONE_MESSAGES = {
    "red": "You're not likely to pass yet. Focus only on what you need to learn and retake when ready.",
    "yellow": "You're almost ready, just a little more practice.",
    "green": "Great job! You're likely to pass. Schedule your official test soon.",
}

ID_PREFIXES = {
    "student": "STU-",
    "enrollment": "ENR-",
    "placement_test": "TBE-",
    "class_enrollment": "CE-",
    "ready_attempt": "RDY-",
    "voucher": "VCH-",
    "appointment": "APT-",
    "official_score": "OS-",
    "availability_block": "AV-",
    "study_block": "SB-",
    "study_plan": "PLN-",
}
ID_BASES = {
    "student": 1000,
    "enrollment": 3000,
    "placement_test": 200,
    "class_enrollment": 50,
    "ready_attempt": 500,
    "voucher": 40,
    "appointment": 700,
    "official_score": 80,
    "availability_block": 1,
    "study_block": 900,
    "study_plan": 1,
}


def _minutes(t: str) -> int:
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _fmt_minutes(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def _valid_time(t: str) -> bool:
    if not isinstance(t, str) or ":" not in t:
        return False
    try:
        h, m = t.split(":")
        return 0 <= int(h) <= 23 and 0 <= int(m) <= 59
    except ValueError:
        return False


def _overlaps(s1: str, e1: str, s2: str, e2: str) -> bool:
    return _minutes(s1) < _minutes(e2) and _minutes(s2) < _minutes(e1)


def _parse_date(s: str) -> date:
    return date.fromisoformat(s)


def _fmt_date(d: date) -> str:
    return d.isoformat()


def _parse_dt(s: str) -> datetime:
    return datetime.fromisoformat(s)


def _fmt_dt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def _today(current_time: str) -> date:
    return _parse_dt(current_time).date()


def _next_monday(d: date) -> date:
    delta = (7 - d.weekday()) % 7
    if delta == 0:
        delta = 7
    return d + timedelta(days=delta)


def _week_monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _day_name(d: date) -> str:
    return DAYS[d.weekday()]


def _age(dob: date, today: date) -> int:
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def _ability_from_ge(ge: float) -> float:
    return min(2.2, max(0.0, ge / 12.9 * 2.2))


def _zone(score: int) -> str:
    if score >= 145:
        return "green"
    if score >= 134:
        return "yellow"
    return "red"


def _band(score: int) -> str:
    if score >= 175:
        return "college_ready_credit"
    if score >= 165:
        return "college_ready"
    if score >= 145:
        return "passing"
    return "below_passing"


def _recommended_level(avg_ge: float) -> str:
    if avg_ge < 4.0:
        return "abe_beginner"
    if avg_ge < 6.0:
        return "abe_intermediate"
    if avg_ge < 8.0:
        return "abe_advanced"
    if avg_ge < 10.0:
        return "ged_prep"
    return "ged_ready_fast_track"


def _subtract(ranges, bs: int, be: int):
    out = []
    for s, e in ranges:
        if be <= s or bs >= e:
            out.append((s, e))
        else:
            if s < bs:
                out.append((s, bs))
            if be < e:
                out.append((be, e))
    return out


def _intersect(ranges, cs: int, ce: int):
    out = []
    for s, e in ranges:
        ns, ne = max(s, cs), min(e, ce)
        if ns < ne:
            out.append((ns, ne))
    return out


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Student(BaseModel):
    """Adult learner record at Laurel County Adult Education."""

    id: str = Field(..., description="Unique student id.")
    first_name: str = Field(..., description="Student's first name.")
    last_name: str = Field(..., description="Student's last name.")
    date_of_birth: str = Field(..., description="Birth date in YYYY-MM-DD.")
    age: int = Field(..., ge=0, description="Computed age from date_of_birth.")
    ky_resident: bool = Field(..., description="True when a Kentucky mailing address is on file.")
    address: str = Field(..., description="Kentucky mailing address.")
    phone: str = Field(..., description="Contact phone.")
    email: str = Field(..., description="Contact email.")
    education_status: str = Field(..., description="Under-19 eligibility status per 13 KAR 3:050.")
    withdrawal_form_on_file: bool = Field(default=False, description="Withdrawal form on file for under-19 testers.")
    first_time_tester: bool = Field(default=True, description="True until the first official GED score is recorded.")
    latent_abilities: Dict[str, float] = Field(default_factory=dict, description="Per-subject internal ability seeded from TABE.")
    study_progress: Dict[str, float] = Field(default_factory=dict, description="Per-subject study progress from completed study blocks.")


class Enrollment(BaseModel):
    """Kentucky Skills U program enrollment and lifecycle state machine."""

    id: str = Field(..., description="Unique enrollment id.")
    student_id: str = Field(..., description="Enrolled student id.")
    campus: str = Field(default="london", description="Laurel County campus: london or corbin.")
    status: str = Field(default="intake_complete", description="Enrollment lifecycle status.")
    intake_date: str = Field(..., description="Date the student enrolled with Laurel County.")
    staff_contact: str = Field(default="Ken Corso", description="Laurel County staff contact.")
    phone: str = Field(default="606-878-9134", description="Laurel County contact phone.")
    enrolled_in_kyae: bool = Field(default=False, description="True once placement is complete; required for Kentucky voucher eligibility.")


class OrientationSession(BaseModel):
    """Discoverable orientation appointment slot."""

    id: str = Field(..., description="Orientation session id.")
    campus: str = Field(..., description="Campus where orientation is held.")
    date: str = Field(..., description="Session date in YYYY-MM-DD.")
    start_time: str = Field(..., description="Start time in HH:MM.")
    end_time: str = Field(..., description="End time in HH:MM.")
    capacity: int = Field(..., ge=0, description="Total seat capacity.")
    booked: int = Field(default=0, ge=0, description="Seats already booked.")


class PlacementTest(BaseModel):
    """TABE placement test record."""

    id: str = Field(..., description="Placement test id.")
    student_id: str = Field(..., description="Student taking the TABE.")
    scheduled_at: str = Field(..., description="Scheduled datetime in ISO format.")
    status: str = Field(default="scheduled", description="scheduled or completed.")
    reading_ge: Optional[float] = Field(default=None, description="Reading grade equivalent, 0.0-12.9.")
    math_ge: Optional[float] = Field(default=None, description="Math grade equivalent, 0.0-12.9.")
    language_ge: Optional[float] = Field(default=None, description="Language grade equivalent, 0.0-12.9.")
    recommended_level: Optional[str] = Field(default=None, description="Derived class level from TABE mapping.")


class ClassSession(BaseModel):
    """Free GED prep class offering."""

    id: str = Field(..., description="Class session id.")
    campus: str = Field(..., description="london or corbin.")
    name: str = Field(..., description="Class name.")
    day_of_week: str = Field(..., description="mon through sun.")
    start_time: str = Field(..., description="Start time in HH:MM.")
    end_time: str = Field(..., description="End time in HH:MM.")
    format: str = Field(..., description="in_person, hyflex, or online.")
    subject_focus: str = Field(..., description="all, math, rla, science, or social_studies.")
    capacity: int = Field(..., ge=0, description="Total capacity.")
    booked: int = Field(default=0, ge=0, description="Seats booked.")


class ClassEnrollment(BaseModel):
    """Student registration in a free Laurel County class session."""

    id: str = Field(..., description="Class enrollment id.")
    student_id: str = Field(..., description="Enrolled student id.")
    class_session_id: str = Field(..., description="Class session id.")
    enrolled_at: str = Field(..., description="Enrollment timestamp in ISO format.")
    status: str = Field(default="active", description="active while enrolled.")


class SkillResult(BaseModel):
    """Skills to Improve checklist item from a GED Ready score report."""

    skill_name: str = Field(..., description="Specific skill flagged.")
    category: str = Field(..., description="Subject category.")
    status: str = Field(..., description="needs_work or mastered.")
    suggestion: Optional[str] = Field(default=None, description="Study suggestion; null when mastered.")


class ReadyAttempt(BaseModel):
    """Per-subject GED Ready official practice attempt."""

    id: str = Field(..., description="Ready test id.")
    student_id: str = Field(..., description="Student taking the practice test.")
    subject: str = Field(..., description="math, rla, science, or social_studies.")
    attempt_number: int = Field(..., ge=1, description="Per-subject practice attempt number.")
    score: Optional[int] = Field(default=None, description="GED Ready score 100-200; null until taken.")
    zone: Optional[str] = Field(default=None, description="red, yellow, or green; null until taken.")
    taken_at_center: bool = Field(default=True, description="True because Laurel County provides GED Ready free at the center.")
    taken_at: Optional[str] = Field(default=None, description="Datetime the practice test was taken; null until taken.")
    skills: List[SkillResult] = Field(default_factory=list, description="Skills to Improve checklist.")


class Voucher(BaseModel):
    """Kentucky free or discounted testing voucher."""

    id: str = Field(..., description="Voucher id.")
    student_id: str = Field(..., description="Student the voucher is issued to.")
    subject: str = Field(..., description="GED subject the voucher covers.")
    code: str = Field(..., description="KYFREEGED1 for first attempt, KYRETAKE for retake.")
    status: str = Field(default="issued", description="issued, then redeemed when used.")
    issued_at: str = Field(..., description="Datetime the voucher was issued.")
    expires_at: Optional[str] = Field(default=None, description="365 days after issue for KYRETAKE; null for KYFREEGED1.")
    applies_to: str = Field(..., description="first_attempt or retake.")


class TestAppointment(BaseModel):
    """Official GED test appointment at the Laurel County London test center."""

    id: str = Field(..., description="Appointment id.")
    student_id: str = Field(..., description="Student scheduled.")
    subject: str = Field(..., description="Single GED subject for the appointment.")
    test_center: str = Field(default=TEST_CENTER, description="Laurel County London test center.")
    scheduled_at: str = Field(..., description="Datetime in ISO format; must be Wednesday 12:00-20:00 ET.")
    status: str = Field(default="scheduled", description="scheduled, cancelled, or attended.")
    voucher_id: Optional[str] = Field(default=None, description="Voucher applied to this appointment, if any.")
    price_paid: int = Field(default=36, ge=0, description="0 with KYFREEGED1, 10 with KYRETAKE, 36 without a voucher.")
    attempt_number: int = Field(..., ge=1, description="Per-subject official attempt number.")
    accommodations: Optional[str] = Field(default=None, description="Optional accommodations note.")


class OfficialScore(BaseModel):
    """Official GED subject score."""

    id: str = Field(..., description="Official score id.")
    student_id: str = Field(..., description="Student who took the official test.")
    subject: str = Field(..., description="GED subject.")
    score: int = Field(..., ge=100, le=200, description="Official score 100-200.")
    passed: bool = Field(..., description="True when score is at least 145.")
    band: str = Field(..., description="below_passing, passing, college_ready, or college_ready_credit.")
    attempt_number: int = Field(..., ge=1, description="Per-subject attempt number.")
    taken_at: str = Field(..., description="Datetime the official test was taken.")


class AvailabilityBlock(BaseModel):
    """Recurring weekly commitment that constrains scheduling."""

    id: str = Field(..., description="Availability block id.")
    student_id: str = Field(..., description="Student the block belongs to.")
    day_of_week: str = Field(..., description="mon through sun.")
    start_time: str = Field(..., description="Start time in HH:MM.")
    end_time: str = Field(..., description="End time in HH:MM.")
    block_type: str = Field(..., description="work_shift, personal, or class.")
    label: str = Field(..., description="Human-readable label.")


class StudyBlock(BaseModel):
    """Planned study session allocated to a GED subject."""

    id: str = Field(..., description="Study block id.")
    student_id: str = Field(..., description="Student the block belongs to.")
    day_of_week: str = Field(..., description="mon through sun.")
    start_time: str = Field(..., description="Start time in HH:MM.")
    end_time: str = Field(..., description="End time in HH:MM.")
    subject: str = Field(..., description="GED subject being studied.")
    source: str = Field(..., description="generated or manual.")
    status: str = Field(default="planned", description="planned, completed, or skipped.")
    focus_skill: str = Field(..., description="Skill targeted from the subject's Skills to Improve checklist.")


class StudyPlan(BaseModel):
    """One generated week of study blocks (Monday through Sunday)."""

    id: str = Field(..., description="Study plan id.")
    student_id: str = Field(..., description="Student the plan is for.")
    week_start: str = Field(..., description="Monday date of the plan week in YYYY-MM-DD.")
    status: str = Field(default="active", description="active after generation.")
    target_minutes_per_week: int = Field(default=300, ge=0, description="Target study minutes per week.")
    blocks: List[str] = Field(default_factory=list, description="Study block ids included in the plan.")


class SkillCatalogItem(BaseModel):
    """Reference skill entry used to build Skills to Improve checklists."""

    skill_name: str = Field(..., description="Skill name.")
    category: str = Field(..., description="Subject category.")
    suggestion: str = Field(..., description="Study suggestion.")


# ---------------------------------------------------------------------------
# Seed data factories
# ---------------------------------------------------------------------------


def _default_orientation_sessions() -> Dict[str, OrientationSession]:
    return {
        "OR-101": OrientationSession(id="OR-101", campus="london", date="2025-06-09", start_time="09:00", end_time="10:30", capacity=12, booked=0),
        "OR-102": OrientationSession(id="OR-102", campus="london", date="2025-06-09", start_time="17:00", end_time="18:30", capacity=12, booked=0),
        "OR-103": OrientationSession(id="OR-103", campus="london", date="2025-06-11", start_time="09:00", end_time="10:30", capacity=12, booked=0),
        "OR-104": OrientationSession(id="OR-104", campus="london", date="2025-06-14", start_time="12:00", end_time="13:30", capacity=12, booked=0),
        "OR-201": OrientationSession(id="OR-201", campus="corbin", date="2025-06-10", start_time="09:00", end_time="10:30", capacity=10, booked=0),
        "OR-202": OrientationSession(id="OR-202", campus="corbin", date="2025-06-12", start_time="09:00", end_time="10:30", capacity=10, booked=0),
    }


def _default_class_sessions() -> Dict[str, ClassSession]:
    return {
        "CLS-1": ClassSession(id="CLS-1", campus="london", name="Morning GED Prep", day_of_week="mon", start_time="08:30", end_time="11:30", format="in_person", subject_focus="all", capacity=20, booked=0),
        "CLS-2": ClassSession(id="CLS-2", campus="london", name="Evening GED Prep", day_of_week="tue", start_time="17:00", end_time="20:00", format="in_person", subject_focus="all", capacity=20, booked=0),
        "CLS-3": ClassSession(id="CLS-3", campus="london", name="HyFlex GED Lab", day_of_week="wed", start_time="12:30", end_time="15:30", format="hyflex", subject_focus="all", capacity=16, booked=0),
        "CLS-4": ClassSession(id="CLS-4", campus="london", name="Math Focus", day_of_week="thu", start_time="17:30", end_time="19:30", format="in_person", subject_focus="math", capacity=12, booked=0),
        "CLS-5": ClassSession(id="CLS-5", campus="london", name="RLA & Writing", day_of_week="thu", start_time="17:30", end_time="19:30", format="in_person", subject_focus="rla", capacity=12, booked=0),
        "CLS-6": ClassSession(id="CLS-6", campus="london", name="Saturday GED Prep", day_of_week="sat", start_time="12:30", end_time="15:30", format="in_person", subject_focus="all", capacity=16, booked=0),
        "CLS-7": ClassSession(id="CLS-7", campus="corbin", name="Corbin GED Prep", day_of_week="mon", start_time="09:30", end_time="12:30", format="in_person", subject_focus="all", capacity=12, booked=0),
        "CLS-8": ClassSession(id="CLS-8", campus="corbin", name="Corbin Evening", day_of_week="tue", start_time="16:00", end_time="19:00", format="in_person", subject_focus="all", capacity=12, booked=0),
    }


def _default_skill_catalog() -> Dict[str, List[SkillCatalogItem]]:
    raw = {
        "math": [
            ("Fractions, decimals, and percents", "Basic Math", "Study Module: Basic Math, Lesson: Fractions and percents"),
            ("Ratio, proportion, and percent", "Basic Math", "Study Module: Basic Math, Lesson: Ratios and proportions"),
            ("Exponents and roots", "Basic Math", "Study Module: Basic Math, Lesson: Exponents and roots"),
            ("Order of operations", "Basic Math", "Study Module: Basic Math, Lesson: Order of operations"),
            ("Linear equations and inequalities", "Basic Algebra", "Study Module: Basic Algebra, Lesson: Solving linear equations"),
            ("Systems of equations", "Basic Algebra", "Study Module: Basic Algebra, Lesson: Systems of equations"),
            ("Polynomials and factoring", "Basic Algebra", "Study Module: Basic Algebra, Lesson: Factoring polynomials"),
            ("Quadratics", "Basic Algebra", "Study Module: Basic Algebra, Lesson: Quadratic equations"),
            ("Geometry basics (lines and angles)", "Geometry", "Study Module: Geometry, Lesson: Lines and angles"),
            ("Area, perimeter, and volume", "Geometry", "Study Module: Geometry, Lesson: Area and volume"),
            ("Coordinate plane and graphing", "Graphs and Functions", "Study Module: Graphs and Functions, Lesson: Coordinate plane"),
            ("Functions and patterns", "Graphs and Functions", "Study Module: Graphs and Functions, Lesson: Functions"),
            ("Data analysis and probability", "Data Analysis", "Study Module: Data Analysis, Lesson: Probability"),
            ("Word problems", "Problem Solving", "Study Module: Problem Solving, Lesson: Multi-step word problems"),
        ],
        "rla": [
            ("Main ideas and details", "Reading for Meaning", "Study Module: Reading for Meaning, Lesson: Main ideas and details"),
            ("Inference and interpretation", "Reading for Meaning", "Study Module: Reading for Meaning, Lesson: Making inferences"),
            ("Vocabulary in context", "Reading for Meaning", "Study Module: Reading for Meaning, Lesson: Vocabulary in context"),
            ("Author's purpose and point of view", "Reading for Meaning", "Study Module: Reading for Meaning, Lesson: Author's purpose and point of view"),
            ("Structure of text", "Reading for Meaning", "Study Module: Reading for Meaning, Lesson: Text structure"),
            ("Identifying and creating arguments", "Identifying and Creating Arguments", "Study Module: Identifying and Creating Arguments, Lesson: Claims and evidence"),
            ("Evaluating evidence", "Identifying and Creating Arguments", "Study Module: Identifying and Creating Arguments, Lesson: Evaluating evidence"),
            ("Organizing writing", "Writing", "Study Module: Writing, Lesson: Organization"),
            ("Sentence structure and grammar", "Writing", "Study Module: Writing, Lesson: Sentence structure and grammar"),
            ("Usage and mechanics", "Writing", "Study Module: Writing, Lesson: Usage and mechanics"),
            ("Extended response writing", "Writing", "Study Module: Writing, Lesson: Extended response"),
        ],
        "science": [
            ("Life science (cells and heredity)", "Life Science", "Study Module: Life Science, Lesson: Cells and heredity"),
            ("Human body systems", "Life Science", "Study Module: Life Science, Lesson: Body systems"),
            ("Physical science (force and motion)", "Physical Science", "Study Module: Physical Science, Lesson: Force and motion"),
            ("Energy", "Physical Science", "Study Module: Physical Science, Lesson: Energy"),
            ("Chemical reactions", "Physical Science", "Study Module: Physical Science, Lesson: Chemical reactions"),
            ("Earth and space science", "Earth and Space Science", "Study Module: Earth and Space Science, Lesson: Earth and space"),
            ("Scientific method", "Scientific Method", "Study Module: Scientific Method, Lesson: The scientific method"),
            ("Hypotheses and variables", "Scientific Method", "Study Module: Scientific Method, Lesson: Hypotheses and variables"),
            ("Designing and interpreting science experiments", "Scientific Method", "Study Module: Scientific Method, Lesson: Designing experiments"),
            ("Interpreting data tables and graphs", "Scientific Method", "Study Module: Scientific Method, Lesson: Interpreting data"),
        ],
        "social_studies": [
            ("Civics and government", "Civics and Government", "Study Module: Civics and Government, Lesson: Branches of government"),
            ("U.S. history", "U.S. History", "Study Module: U.S. History, Lesson: Key historical events"),
            ("Economics", "Economics", "Study Module: Economics, Lesson: Supply and demand"),
            ("Geography", "Geography", "Study Module: Geography, Lesson: Maps and regions"),
            ("Primary and secondary sources", "Analyzing Historical Events and Arguments", "Study Module: Analyzing Historical Events and Arguments, Lesson: Sources"),
            ("Analyzing historical arguments", "Analyzing Historical Events and Arguments", "Study Module: Analyzing Historical Events and Arguments, Lesson: Historical arguments"),
            ("Interpreting charts and graphs in social studies", "Using Numbers and Graphs in Social Studies", "Study Module: Using Numbers and Graphs in Social Studies, Lesson: Charts and graphs"),
        ],
    }
    return {
        subject: [SkillCatalogItem(skill_name=n, category=c, suggestion=s) for (n, c, s) in items]
        for subject, items in raw.items()
    }


def _default_id_counters() -> Dict[str, int]:
    return dict(ID_BASES)


class KentuckyLaurelAdultEdGEDPrepConfig(BaseModel):
    """Top-level scenario model holding the complete Laurel County GED prep state."""

    current_time: str = Field(default="2025-06-02T08:00:00", description="Current time as an ISO-8601 string.")
    students: Dict[str, Student] = Field(default_factory=dict, description="Students keyed by id.")
    enrollments: Dict[str, Enrollment] = Field(default_factory=dict, description="Enrollment records keyed by id.")
    orientation_sessions: Dict[str, OrientationSession] = Field(default_factory=_default_orientation_sessions, description="Orientation appointment slots.")
    placement_tests: Dict[str, PlacementTest] = Field(default_factory=dict, description="TABE placement tests keyed by id.")
    class_sessions: Dict[str, ClassSession] = Field(default_factory=_default_class_sessions, description="Free class session offerings.")
    class_enrollments: Dict[str, ClassEnrollment] = Field(default_factory=dict, description="Class registrations keyed by id.")
    ready_attempts: Dict[str, ReadyAttempt] = Field(default_factory=dict, description="GED Ready practice attempts keyed by id.")
    vouchers: Dict[str, Voucher] = Field(default_factory=dict, description="Kentucky testing vouchers keyed by id.")
    test_appointments: Dict[str, TestAppointment] = Field(default_factory=dict, description="Official GED test appointments keyed by id.")
    official_scores: Dict[str, OfficialScore] = Field(default_factory=dict, description="Official GED subject scores keyed by id.")
    availability_blocks: Dict[str, AvailabilityBlock] = Field(default_factory=dict, description="Recurring weekly commitments keyed by id.")
    study_blocks: Dict[str, StudyBlock] = Field(default_factory=dict, description="Planned study sessions keyed by id.")
    study_plans: Dict[str, StudyPlan] = Field(default_factory=dict, description="Weekly study plans keyed by id.")
    skill_catalog: Dict[str, List[SkillCatalogItem]] = Field(default_factory=_default_skill_catalog, description="Subject skill catalogs for Skills to Improve.")
    id_counters: Dict[str, int] = Field(default_factory=_default_id_counters, description="Deterministic id sequence counters.")


DATABASE_SCHEMA = [
    SkillResult,
    SkillCatalogItem,
    Student,
    Enrollment,
    OrientationSession,
    PlacementTest,
    ClassSession,
    ClassEnrollment,
    ReadyAttempt,
    Voucher,
    TestAppointment,
    OfficialScore,
    AvailabilityBlock,
    StudyBlock,
    StudyPlan,
    KentuckyLaurelAdultEdGEDPrepConfig,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class KentuckyLaurelAdultEdGEDPrep:
    """Kentucky Skills U adult education and GED preparation at Laurel County."""

    def __init__(self, config: dict):
        self.config = KentuckyLaurelAdultEdGEDPrepConfig(**config)

    # ---------------- helpers ----------------

    def _enrollment(self, student_id: str):
        for e in self.config.enrollments.values():
            if e.student_id == student_id:
                return e
        return None

    def _next_id(self, kind: str) -> str:
        counter = self.config.id_counters.get(kind, ID_BASES[kind])
        nid = f"{ID_PREFIXES[kind]}{counter}"
        self.config.id_counters[kind] = counter + 1
        return nid

    def _latest_ready(self, student_id: str, subject: str):
        scored = [r for r in self.config.ready_attempts.values()
                  if r.student_id == student_id and r.subject == subject and r.score is not None]
        if not scored:
            return None
        return max(scored, key=lambda r: r.attempt_number)

    def _voucher_eligible(self, student_id: str, subject: str) -> bool:
        student = self.config.students.get(student_id)
        if student is None:
            return False
        enrollment = self._enrollment(student_id)
        enrolled = enrollment is not None and enrollment.status in {"placement_complete", "active", "credential_earned"}
        official = [o for o in self.config.official_scores.values()
                    if o.student_id == student_id and o.subject == subject]
        first_time = student.first_time_tester and len(official) == 0
        latest = self._latest_ready(student_id, subject)
        green = latest is not None and latest.score is not None and latest.score >= 145
        return student.ky_resident and enrolled and first_time and green

    def _focus_skill(self, student_id: str, subject: str, idx: int) -> str:
        latest = self._latest_ready(student_id, subject)
        if latest is not None and latest.skills:
            needs = [s.skill_name for s in latest.skills if s.status == "needs_work"]
            if needs:
                return needs[idx % len(needs)]
        catalog = self.config.skill_catalog.get(subject, [])
        if catalog:
            return catalog[0].skill_name
        return "General GED subject review"

    def _build_skills(self, subject: str, score: int, rng):
        catalog = self.config.skill_catalog.get(subject, [])
        if score >= 145:
            n_needs = 1 if score >= 170 else 2
        elif score >= 134:
            n_needs = 3
        else:
            n_needs = 5
        n_needs = min(n_needs, len(catalog))
        if n_needs <= 0 or not catalog:
            return []
        idxs = rng.sample(range(len(catalog)), n_needs)
        results = []
        for i, item in enumerate(catalog):
            status = "needs_work" if i in idxs else "mastered"
            suggestion = item.suggestion if i in idxs else None
            results.append(SkillResult(
                skill_name=item.skill_name,
                category=item.category,
                status=status,
                suggestion=suggestion,
            ))
        return results

    def _subject_priority(self, student_id: str) -> List[str]:
        scheduled = [a.subject for a in self.config.test_appointments.values()
                     if a.student_id == student_id and a.status == "scheduled"]
        zones = {}
        for subject in SUBJECTS:
            latest = self._latest_ready(student_id, subject)
            if latest is not None and latest.zone:
                zones[subject] = latest.zone

        def rank(subject: str) -> int:
            if subject in scheduled:
                return 0
            z = zones.get(subject)
            if z == "red":
                return 1
            if z == "yellow":
                return 2
            if z == "green":
                return 3
            return 4

        return sorted(SUBJECTS, key=lambda s: (rank(s), SUBJECT_ORDER[s]))

    def _credential_summary(self, student_id: str):
        passed = [s for s in SUBJECTS if any(
            o.passed for o in self.config.official_scores.values()
            if o.student_id == student_id and o.subject == s)]
        remaining = [s for s in SUBJECTS if s not in passed]
        return passed, remaining

    # ---------------- tools ----------------

    @tool
    def enroll_student(self, first_name: str, last_name: str, date_of_birth: str, address: str,
                       phone: str, email: str, education_status: str,
                       withdrawal_form_on_file: bool = False) -> dict:
        """Create a Laurel County adult education student and intake-complete enrollment.

        Args:
            first_name: Student first name.
            last_name: Student last name.
            date_of_birth: Birth date YYYY-MM-DD.
            address: Kentucky mailing address.
            phone: Contact phone.
            email: Contact email.
            education_status: no_hs_diploma, withdrawn, alternative_program, correctional, job_corps, challenge, or state_agency_child.
            withdrawal_form_on_file: Required true for students under 19.

        Returns:
            The created student and enrollment with status intake_complete.
        """
        up = address.upper()
        if ", KY" not in up and "KENTUCKY" not in up:
            return {"error": "RESIDENCY_REQUIRED"}
        allowed_statuses = {"no_hs_diploma", "withdrawn", "alternative_program",
                            "correctional", "job_corps", "challenge", "state_agency_child"}
        if education_status not in allowed_statuses:
            return {"error": "INVALID_EDUCATION_STATUS"}
        for s in self.config.students.values():
            if (s.first_name.lower() == first_name.lower()
                    and s.last_name.lower() == last_name.lower()
                    and s.date_of_birth == date_of_birth):
                return {"error": "DUPLICATE_STUDENT"}
        try:
            dob = _parse_date(date_of_birth)
        except ValueError:
            return {"error": "INVALID_DATE_OF_BIRTH"}
        today = _today(self.config.current_time)
        if dob > today:
            return {"error": "INVALID_DATE_OF_BIRTH"}
        age = _age(dob, today)
        if age < 18:
            # Minors enroll only under a documented exception; adults need none
            if not (age == 17 and education_status == "state_agency_child"):
                return {"error": "UNDERAGE_NO_EXCEPTION"}
            if not withdrawal_form_on_file:
                return {"error": "WITHDRAWAL_FORM_REQUIRED"}

        student_id = self._next_id("student")
        student = Student(
            id=student_id,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=date_of_birth,
            age=age,
            ky_resident=True,
            address=address,
            phone=phone,
            email=email,
            education_status=education_status,
            withdrawal_form_on_file=withdrawal_form_on_file,
            first_time_tester=True,
        )
        self.config.students[student_id] = student
        enrollment_id = self._next_id("enrollment")
        enrollment = Enrollment(
            id=enrollment_id,
            student_id=student_id,
            campus="london",
            status="intake_complete",
            intake_date=_fmt_date(today),
            staff_contact="Ken Corso",
            phone="606-878-9134",
            enrolled_in_kyae=False,
        )
        self.config.enrollments[enrollment_id] = enrollment
        return {
            "student": {
                "id": student.id,
                "first_name": student.first_name,
                "last_name": student.last_name,
                "date_of_birth": student.date_of_birth,
                "age": student.age,
                "ky_resident": student.ky_resident,
                "address": student.address,
                "education_status": student.education_status,
                "first_time_tester": student.first_time_tester,
            },
            "enrollment": {
                "id": enrollment.id,
                "student_id": enrollment.student_id,
                "campus": enrollment.campus,
                "status": enrollment.status,
                "intake_date": enrollment.intake_date,
                "staff_contact": enrollment.staff_contact,
                "phone": enrollment.phone,
                "next_step": "Schedule orientation - call 606-878-9134 or book a session",
            },
        }

    @tool
    def list_orientation_sessions(self, campus: str = "london",
                                  from_date: Optional[str] = None) -> dict:
        """Discover available orientation slots at Laurel County.

        Args:
            campus: london or corbin; defaults to london.
            from_date: Return sessions on or after this date; defaults to today.

        Returns:
            Future orientation sessions for the requested campus.
        """
        today = _today(self.config.current_time)
        if from_date is None:
            fd = today
        else:
            try:
                fd = _parse_date(from_date)
            except ValueError:
                return {"error": "INVALID_DATE"}
        sessions = [s for s in self.config.orientation_sessions.values()
                    if s.campus == campus and _parse_date(s.date) >= fd]
        sessions.sort(key=lambda s: (_parse_date(s.date), _minutes(s.start_time)))
        return {"sessions": [s.model_dump() for s in sessions]}

    @tool
    def schedule_orientation(self, student_id: str, session_id: str) -> dict:
        """Book an orientation session and move the enrollment to orientation_scheduled.

        Args:
            student_id: Student booking orientation.
            session_id: Orientation session id from list_orientation_sessions.

        Returns:
            Updated enrollment and session confirmation.
        """
        enrollment = self._enrollment(student_id)
        if enrollment is None or enrollment.status != "intake_complete":
            return {"error": "NOT_ENROLLED"}
        session = self.config.orientation_sessions.get(session_id)
        if session is None:
            return {"error": "SESSION_NOT_FOUND"}
        if session.booked >= session.capacity:
            return {"error": "SESSION_FULL"}
        if _parse_date(session.date) < _today(self.config.current_time):
            return {"error": "SESSION_PAST"}
        session.booked += 1
        enrollment.status = "orientation_scheduled"
        return {
            "enrollment": {
                "id": enrollment.id,
                "student_id": enrollment.student_id,
                "status": enrollment.status,
                "staff_contact": enrollment.staff_contact,
            },
            "session": {
                "id": session.id,
                "date": session.date,
                "start_time": session.start_time,
                "end_time": session.end_time,
                "booked": session.booked,
                "capacity": session.capacity,
            },
        }

    @tool
    def complete_orientation(self, student_id: str) -> dict:
        """Mark orientation as attended and move the enrollment to orientation_complete.

        Args:
            student_id: Student completing orientation.

        Returns:
            Updated enrollment.
        """
        enrollment = self._enrollment(student_id)
        if enrollment is None or enrollment.status != "orientation_scheduled":
            return {"error": "NOT_SCHEDULED"}
        enrollment.status = "orientation_complete"
        return {
            "enrollment": {
                "id": enrollment.id,
                "student_id": enrollment.student_id,
                "status": enrollment.status,
                "staff_contact": enrollment.staff_contact,
            },
        }

    @tool
    def schedule_placement_test(self, student_id: str, scheduled_at: str) -> dict:
        """Book the TABE placement test after orientation.

        Args:
            student_id: Student scheduling the TABE.
            scheduled_at: Desired placement test datetime in ISO format.

        Returns:
            Created placement_test with status scheduled.
        """
        enrollment = self._enrollment(student_id)
        if enrollment is None or enrollment.status != "orientation_complete":
            return {"error": "ORIENTATION_REQUIRED"}
        for pt in self.config.placement_tests.values():
            if pt.student_id == student_id and pt.status == "scheduled":
                return {"error": "SLOT_CONFLICT"}
        try:
            _parse_dt(scheduled_at)
        except ValueError:
            return {"error": "INVALID_DATETIME"}
        pid = self._next_id("placement_test")
        placement = PlacementTest(id=pid, student_id=student_id, scheduled_at=scheduled_at, status="scheduled")
        self.config.placement_tests[pid] = placement
        enrollment.status = "placement_scheduled"
        return {
            "placement_test": {
                "id": placement.id,
                "student_id": placement.student_id,
                "scheduled_at": placement.scheduled_at,
                "status": placement.status,
            },
            "enrollment": {
                "id": enrollment.id,
                "student_id": enrollment.student_id,
                "status": enrollment.status,
            },
        }

    @tool
    def record_tabe_results(self, placement_test_id: str, reading_ge: float,
                            math_ge: float, language_ge: float) -> dict:
        """Enter TABE grade equivalents and complete program placement.

        Args:
            placement_test_id: Placement test id from schedule_placement_test.
            reading_ge: Reading grade equivalent.
            math_ge: Math grade equivalent.
            language_ge: Language grade equivalent.

        Returns:
            Completed placement_test with recommended_level and updated enrollment.
        """
        placement = self.config.placement_tests.get(placement_test_id)
        if placement is None or placement.status != "scheduled":
            return {"error": "NOT_SCHEDULED"}
        for v in (reading_ge, math_ge, language_ge):
            if v < 0.0 or v > 12.9:
                return {"error": "GE_OUT_OF_RANGE"}
        avg_ge = (reading_ge + math_ge + language_ge) / 3.0
        placement.status = "completed"
        placement.reading_ge = reading_ge
        placement.math_ge = math_ge
        placement.language_ge = language_ge
        placement.recommended_level = _recommended_level(avg_ge)
        enrollment = self._enrollment(placement.student_id)
        if enrollment is not None:
            enrollment.status = "placement_complete"
            enrollment.enrolled_in_kyae = True
        student = self.config.students.get(placement.student_id)
        if student is not None:
            student.latent_abilities = {
                "math": _ability_from_ge(math_ge),
                "rla": _ability_from_ge(reading_ge),
                "science": _ability_from_ge(reading_ge),
                "social_studies": _ability_from_ge(reading_ge),
            }
        return {
            "placement_test": placement.model_dump(),
            "enrollment": {
                "id": enrollment.id if enrollment else None,
                "student_id": placement.student_id,
                "status": enrollment.status if enrollment else None,
                "enrolled_in_kyae": enrollment.enrolled_in_kyae if enrollment else False,
            },
        }

    @tool
    def list_classes(self, campus: str = "london",
                     day_of_week: Optional[str] = None) -> dict:
        """Discover free Laurel County class sessions.

        Args:
            campus: london or corbin; defaults to london.
            day_of_week: Optional filter on mon through sun.

        Returns:
            Matching class sessions.
        """
        if day_of_week is not None and day_of_week not in DAY_ORDER:
            return {"error": "INVALID_DAY"}
        sessions = [c for c in self.config.class_sessions.values()
                    if c.campus == campus and (day_of_week is None or c.day_of_week == day_of_week)]
        sessions.sort(key=lambda c: (DAY_ORDER.get(c.day_of_week, 99), _minutes(c.start_time)))
        return {"sessions": [c.model_dump() for c in sessions]}

    @tool
    def enroll_in_class(self, student_id: str, class_session_id: str) -> dict:
        """Register a placement-complete student in a free Laurel County class session.

        Args:
            student_id: Student enrolling in class.
            class_session_id: Class session id from list_classes.

        Returns:
            Created class_enrollment.
        """
        enrollment = self._enrollment(student_id)
        if enrollment is None or enrollment.status not in {"placement_complete", "active", "credential_earned"}:
            return {"error": "PLACEMENT_REQUIRED"}
        cls = self.config.class_sessions.get(class_session_id)
        if cls is None:
            return {"error": "CLASS_NOT_FOUND"}
        if cls.booked >= cls.capacity:
            return {"error": "CLASS_FULL"}
        for av in self.config.availability_blocks.values():
            if (av.student_id == student_id and av.day_of_week == cls.day_of_week
                    and _overlaps(av.start_time, av.end_time, cls.start_time, cls.end_time)):
                return {"error": "CONFLICT_WITH_AVAILABILITY"}
        ce_id = self._next_id("class_enrollment")
        ce = ClassEnrollment(
            id=ce_id,
            student_id=student_id,
            class_session_id=class_session_id,
            enrolled_at=self.config.current_time,
            status="active",
        )
        self.config.class_enrollments[ce_id] = ce
        cls.booked += 1
        return {"class_enrollment": ce.model_dump()}

    @tool
    def purchase_ged_ready(self, student_id: str, subject: str) -> dict:
        """Start a free GED Ready practice test for a subject.

        Args:
            student_id: Student purchasing GED Ready.
            subject: math, rla, science, or social_studies.

        Returns:
            ready_test_id for take_ged_ready plus attempt details.
        """
        enrollment = self._enrollment(student_id)
        if enrollment is None or enrollment.status not in {"placement_complete", "active", "credential_earned"}:
            return {"error": "PLACEMENT_REQUIRED"}
        if subject not in SUBJECTS:
            return {"error": "INVALID_SUBJECT"}
        prior = [r for r in self.config.ready_attempts.values()
                 if r.student_id == student_id and r.subject == subject]
        attempt_number = len(prior) + 1
        rid = self._next_id("ready_attempt")
        ready = ReadyAttempt(
            id=rid,
            student_id=student_id,
            subject=subject,
            attempt_number=attempt_number,
        )
        self.config.ready_attempts[rid] = ready
        return {
            "ready_test_id": rid,
            "student_id": student_id,
            "subject": subject,
            "attempt_number": attempt_number,
            "taken_at_center": True,
            "message": "Your free GED Ready practice test is ready. It is half the length of the real test and timed.",
        }

    @tool
    def take_ged_ready(self, ready_test_id: str, simulate_pass: bool = False) -> dict:
        """Simulate completing a GED Ready attempt and return the score report.

        Args:
            ready_test_id: Ready test id from purchase_ged_ready.
            simulate_pass: When true, force a green GED Ready score for demonstrations.

        Returns:
            Full score report with zone and Skills to Improve checklist.
        """
        ready = self.config.ready_attempts.get(ready_test_id)
        if ready is None:
            return {"error": "NOT_PURCHASED"}
        if ready.score is not None:
            return {"error": "ALREADY_TAKEN"}
        student = self.config.students.get(ready.student_id)
        ability = 1.0
        progress = 0.0
        if student is not None:
            ability = student.latent_abilities.get(ready.subject, 1.0)
            progress = student.study_progress.get(ready.subject, 0.0)
        rng = random.Random(f"{ready.student_id}:{ready.subject}:{ready.attempt_number}")
        noise = rng.uniform(-6.0, 6.0)
        score = int(round(100 + ability * 35 + progress + noise))
        score = max(100, min(200, score))
        if simulate_pass and score < 150:
            score = 150
        zone = _zone(score)
        ready.score = score
        ready.zone = zone
        ready.taken_at = self.config.current_time
        ready.skills = self._build_skills(ready.subject, score, rng)
        return {
            "ready_attempt": {
                "id": ready.id,
                "student_id": ready.student_id,
                "subject": ready.subject,
                "attempt_number": ready.attempt_number,
                "score": ready.score,
                "zone": ready.zone,
                "zone_label": ZONE_LABELS[ready.zone],
                "message": ZONE_MESSAGES[ready.zone],
                "taken_at_center": ready.taken_at_center,
                "taken_at": ready.taken_at,
            },
            "skills_to_improve": [s.model_dump() for s in ready.skills],
            "custom_study_plan": "Points to exact chapters/pages in your preferred study tool",
        }

    @tool
    def get_ready_score_report(self, student_id: str, subject: str) -> dict:
        """Return the latest scored GED Ready report for a student and subject.

        Args:
            student_id: Student whose score report is requested.
            subject: GED subject.

        Returns:
            Latest attempt with zone and Skills to Improve checklist.
        """
        attempts = [r for r in self.config.ready_attempts.values()
                    if r.student_id == student_id and r.subject == subject and r.score is not None]
        if not attempts:
            return {"error": "NO_SCORE"}
        latest = max(attempts, key=lambda r: r.attempt_number)
        return {
            "latest_attempt": {
                "id": latest.id,
                "student_id": latest.student_id,
                "subject": latest.subject,
                "attempt_number": latest.attempt_number,
                "score": latest.score,
                "zone": latest.zone,
                "zone_label": ZONE_LABELS.get(latest.zone, ""),
                "taken_at": latest.taken_at,
            },
            "skills_to_improve": [s.model_dump() for s in latest.skills],
        }

    @tool
    def list_ready_scores(self, student_id: str) -> dict:
        """Provide the MyGED My Scores overview of latest GED Ready results.

        Args:
            student_id: Student's score overview.

        Returns:
            Per-subject latest score, zone, and date.
        """
        results = []
        for subject in SUBJECTS:
            attempts = [r for r in self.config.ready_attempts.values()
                        if r.student_id == student_id and r.subject == subject and r.score is not None]
            if attempts:
                latest = max(attempts, key=lambda r: r.attempt_number)
                results.append({
                    "subject": subject,
                    "latest_score": latest.score,
                    "zone": latest.zone,
                    "taken_at": latest.taken_at,
                })
        return {"results": results}

    @tool
    def check_voucher_eligibility(self, student_id: str, subject: str) -> dict:
        """Evaluate whether a student can receive the Kentucky KYFREEGED1 free first-attempt voucher.

        Args:
            student_id: Student to evaluate.
            subject: GED subject.

        Returns:
            Eligibility verdict, reasons, and applicable promo code.
        """
        student = self.config.students.get(student_id)
        if student is None:
            return {
                "student_id": student_id,
                "subject": subject,
                "eligible": False,
                "reasons": ["Student not found"],
                "promo_code": None,
                "instructions": "Pass GED Ready first, then enter promo code KYFREEGED1 during checkout at GED.com",
            }
        enrollment = self._enrollment(student_id)
        enrolled = enrollment is not None and enrollment.status in {"placement_complete", "active", "credential_earned"}
        official = [o for o in self.config.official_scores.values()
                    if o.student_id == student_id and o.subject == subject]
        first_time = student.first_time_tester and len(official) == 0
        latest = self._latest_ready(student_id, subject)
        green = latest is not None and latest.score is not None and latest.score >= 145
        reasons = []
        if student.ky_resident:
            reasons.append("KY resident")
        if enrolled:
            reasons.append("Enrolled in Kentucky Skills U at Laurel County")
        if first_time:
            reasons.append("First-time tester in this subject")
        if green:
            reasons.append("Passed GED Ready (green, score >= 145)")
        eligible = student.ky_resident and enrolled and first_time and green
        if not eligible:
            if not student.ky_resident:
                reasons.append("Not a Kentucky resident")
            if not enrolled:
                reasons.append("Not enrolled in Kentucky Skills U at Laurel County")
            if not first_time:
                reasons.append("Not a first-time tester in this subject (voucher is first-attempt only)")
            if not green:
                if latest is None:
                    reasons.append("No GED Ready score yet for this subject")
                else:
                    reasons.append(f"GED Ready not passed (latest score {latest.score}, needs >= 145)")
        return {
            "student_id": student_id,
            "subject": subject,
            "eligible": eligible,
            "reasons": reasons,
            "promo_code": "KYFREEGED1" if eligible else None,
            "instructions": "Pass GED Ready first, then enter promo code KYFREEGED1 during checkout at GED.com",
        }

    @tool
    def issue_voucher(self, student_id: str, subject: str) -> dict:
        """Issue a Kentucky voucher: KYFREEGED1 for a first attempt, KYRETAKE for a retake.

        Args:
            student_id: Student receiving the voucher.
            subject: GED subject.

        Returns:
            Issued voucher with code and expiration.
        """
        if subject not in SUBJECTS:
            return {"error": "INVALID_SUBJECT"}
        student = self.config.students.get(student_id)
        if student is None:
            return {"error": "STUDENT_NOT_FOUND"}
        for v in self.config.vouchers.values():
            if v.student_id == student_id and v.subject == subject and v.status == "issued":
                return {"error": "VOUCHER_EXISTS"}
        official = [o for o in self.config.official_scores.values()
                    if o.student_id == student_id and o.subject == subject]
        official.sort(key=lambda o: o.attempt_number)
        if not official:
            if not self._voucher_eligible(student_id, subject):
                return {"error": "NOT_ELIGIBLE"}
            code = "KYFREEGED1"
            applies_to = "first_attempt"
            expires_at = None
        else:
            last = official[-1]
            if last.passed:
                return {"error": "NOT_ELIGIBLE"}
            used_retake = any(v for v in self.config.vouchers.values()
                              if v.student_id == student_id and v.subject == subject
                              and v.code == "KYRETAKE" and v.status == "redeemed")
            if used_retake:
                return {"error": "NOT_ELIGIBLE"}
            enrollment = self._enrollment(student_id)
            if enrollment is None or enrollment.status not in {"placement_complete", "active", "credential_earned"}:
                return {"error": "NOT_ELIGIBLE"}
            code = "KYRETAKE"
            applies_to = "retake"
            expires_at = _fmt_date(_parse_dt(self.config.current_time).date() + timedelta(days=365))
        vid = self._next_id("voucher")
        voucher = Voucher(
            id=vid,
            student_id=student_id,
            subject=subject,
            code=code,
            status="issued",
            issued_at=self.config.current_time,
            expires_at=expires_at,
            applies_to=applies_to,
        )
        self.config.vouchers[vid] = voucher
        return {"voucher": voucher.model_dump()}

    @tool
    def list_test_appointments(self, from_date: Optional[str] = None,
                               subject: Optional[str] = None) -> dict:
        """Discover official GED test slots at the Laurel County London test center.

        Args:
            from_date: Return slots on or after this date; defaults to next Monday.
            subject: Optional subject context; slots are identical across subjects.

        Returns:
            Future Wednesday slots with the standard $36 fee.
        """
        today = _today(self.config.current_time)
        if from_date is None:
            fd = _next_monday(today)
        else:
            try:
                fd = _parse_date(from_date)
            except ValueError:
                return {"error": "INVALID_DATE"}
        d = fd
        while d.weekday() != 2:
            d += timedelta(days=1)
        slots = []
        for _ in range(4):
            if d >= today:
                for t in ("12:00", "14:00", "16:00"):
                    slots.append({
                        "datetime": f"{_fmt_date(d)}T{t}:00",
                        "test_center": TEST_CENTER,
                        "fee": 36,
                    })
            d += timedelta(days=7)
        slots.sort(key=lambda s: s["datetime"])
        return {"slots": slots}

    @tool
    def schedule_official_test(self, student_id: str, subject: str, slot_datetime: str,
                               voucher_id: Optional[str] = None) -> dict:
        """Book an official GED subject test at the Laurel County London center.

        Args:
            student_id: Student scheduling the test.
            subject: math, rla, science, or social_studies.
            slot_datetime: Appointment datetime from list_test_appointments.
            voucher_id: Optional issued voucher id.

        Returns:
            Scheduled test appointment with price and voucher details.
        """
        if subject not in SUBJECTS:
            return {"error": "INVALID_SUBJECT"}
        enrollment = self._enrollment(student_id)
        if enrollment is None or enrollment.status not in {"placement_complete", "active", "credential_earned"}:
            return {"error": "PLACEMENT_REQUIRED"}
        student = self.config.students.get(student_id)
        if student is None:
            return {"error": "STUDENT_NOT_FOUND"}
        latest = self._latest_ready(student_id, subject)
        if latest is None or latest.score is None or latest.score < 145:
            return {"error": "READY_NOT_PASSED"}
        if student.age < 18 and not student.withdrawal_form_on_file:
            return {"error": "UNDERAGE_MISSING_WITHDRAWAL"}
        try:
            dt = _parse_dt(slot_datetime)
        except ValueError:
            return {"error": "INVALID_DATETIME"}
        if dt.weekday() != 2 or dt.hour < 12 or dt.hour >= 20:
            return {"error": "CENTER_CLOSED"}
        if dt < _parse_dt(self.config.current_time):
            return {"error": "SLOT_IN_PAST"}
        official = [o for o in self.config.official_scores.values()
                    if o.student_id == student_id and o.subject == subject]
        attempt_number = len(official) + 1
        if len(official) >= 3:
            latest_official = max(official, key=lambda o: o.taken_at)
            latest_dt = _parse_dt(latest_official.taken_at)
            if dt < latest_dt + timedelta(days=60):
                return {"error": "RETAKE_WAIT_60_DAYS"}
        for apt in self.config.test_appointments.values():
            if apt.student_id == student_id and apt.status == "scheduled" and apt.scheduled_at == slot_datetime:
                return {"error": "CONFLICT"}
        applies = "first_attempt" if len(official) == 0 else "retake"
        price_paid = 36
        voucher_used = None
        if voucher_id is not None:
            v = self.config.vouchers.get(voucher_id)
            valid = (v is not None and v.status == "issued"
                     and v.student_id == student_id and v.subject == subject
                     and v.applies_to == applies)
            if valid and v.expires_at is not None:
                try:
                    if _today(self.config.current_time) > _parse_date(v.expires_at):
                        valid = False
                except ValueError:
                    valid = False
            if not valid:
                return {"error": "VOUCHER_INVALID"}
            if v.code == "KYFREEGED1":
                price_paid = 0
            elif v.code == "KYRETAKE":
                price_paid = 10
            v.status = "redeemed"
            voucher_used = v
        aid = self._next_id("appointment")
        apt = TestAppointment(
            id=aid,
            student_id=student_id,
            subject=subject,
            test_center=TEST_CENTER,
            scheduled_at=slot_datetime,
            status="scheduled",
            voucher_id=voucher_id,
            price_paid=price_paid,
            attempt_number=attempt_number,
        )
        self.config.test_appointments[aid] = apt
        appointment = {
            "id": apt.id,
            "student_id": apt.student_id,
            "subject": apt.subject,
            "test_center": apt.test_center,
            "scheduled_at": apt.scheduled_at,
            "status": apt.status,
            "attempt_number": apt.attempt_number,
            "price_paid": apt.price_paid,
        }
        if voucher_used is not None:
            appointment["voucher"] = {"code": voucher_used.code, "status": voucher_used.status}
        return {
            "appointment": appointment,
            "reminder": "Testing is offered every Wednesday 12:00 PM - 8:00 PM. Bring a government-issued photo ID.",
        }

    @tool
    def cancel_test_appointment(self, appointment_id: str) -> dict:
        """Cancel a scheduled official test appointment and release its voucher and slot.

        Args:
            appointment_id: Appointment id from schedule_official_test.

        Returns:
            Cancelled appointment with voucher restored to issued.
        """
        apt = self.config.test_appointments.get(appointment_id)
        if apt is None:
            return {"error": "NOT_SCHEDULED"}
        if apt.status == "attended":
            return {"error": "ALREADY_ATTENDED"}
        if apt.status != "scheduled":
            return {"error": "NOT_SCHEDULED"}
        apt.status = "cancelled"
        appointment = {
            "id": apt.id,
            "student_id": apt.student_id,
            "subject": apt.subject,
            "status": apt.status,
        }
        if apt.voucher_id:
            v = self.config.vouchers.get(apt.voucher_id)
            if v is not None:
                if v.status == "redeemed":
                    v.status = "issued"
                appointment["voucher"] = {"code": v.code, "status": v.status}
        return {"appointment": appointment}

    @tool
    def record_official_score(self, appointment_id: str) -> dict:
        """Record the official GED score after attendance and advance credential completion.

        Args:
            appointment_id: Appointment id from schedule_official_test.

        Returns:
            Official score and credential progress.
        """
        apt = self.config.test_appointments.get(appointment_id)
        if apt is None:
            return {"error": "NOT_ATTENDED"}
        if apt.status == "attended":
            return {"error": "ALREADY_SCORED"}
        if apt.status != "scheduled":
            return {"error": "NOT_ATTENDED"}
        apt.status = "attended"
        student = self.config.students.get(apt.student_id)
        ready = self._latest_ready(apt.student_id, apt.subject)
        ready_score = ready.score if ready is not None and ready.score is not None else 150
        rng = random.Random(f"{apt.student_id}:{apt.subject}:{apt.attempt_number}:official")
        # Widened negative noise so a borderline green Ready (145-149) can drop
        # below 145 on test day, making failed official attempts reachable and
        # allowing KYRETAKE to actually be issued after a failed attempt (G4/L1).
        noise = rng.uniform(-8.0, 6.0)
        score = int(round(ready_score + 4 + noise))
        score = max(100, min(200, score))
        passed = score >= 145
        os_id = self._next_id("official_score")
        taken_at = _fmt_dt(_parse_dt(apt.scheduled_at) + timedelta(minutes=45))
        official = OfficialScore(
            id=os_id,
            student_id=apt.student_id,
            subject=apt.subject,
            score=score,
            passed=passed,
            band=_band(score),
            attempt_number=apt.attempt_number,
            taken_at=taken_at,
        )
        self.config.official_scores[os_id] = official
        if student is not None and student.first_time_tester:
            student.first_time_tester = False
        passed_subjects, remaining = self._credential_summary(apt.student_id)
        if not remaining:
            enrollment = self._enrollment(apt.student_id)
            if enrollment is not None:
                enrollment.status = "credential_earned"
        return {
            "official_score": official.model_dump(),
            "credential_progress": {
                "passed_subjects": passed_subjects,
                "remaining_subjects": remaining,
            },
        }

    @tool
    def get_credential_progress(self, student_id: str) -> dict:
        """Summarize passed and remaining GED subjects and recommend the next action.

        Args:
            student_id: Student whose progress is requested.

        Returns:
            Per-subject status map and next recommended step.
        """
        subjects = {}
        for subject in SUBJECTS:
            official = [o for o in self.config.official_scores.values()
                        if o.student_id == student_id and o.subject == subject]
            if any(o.passed for o in official):
                subjects[subject] = "passed"
            elif official:
                subjects[subject] = "failed"
            else:
                subjects[subject] = "not_taken"
        failed = [s for s in SUBJECTS if subjects[s] == "failed"]
        not_taken = [s for s in SUBJECTS if subjects[s] == "not_taken"]
        if not failed and not not_taken:
            next_step = "Credential earned! All four GED subjects have been passed."
        elif failed:
            next_step = f"Issue a retake voucher for {failed[0]} (KYRETAKE) and schedule a retake before the 365-day expiration."
        else:
            next_step = f"Take GED Ready for {not_taken[0]}, then schedule the official test at Laurel County."
        return {
            "student_id": student_id,
            "subjects": subjects,
            "next_step": next_step,
        }

    @tool
    def set_availability(self, student_id: str, blocks: list) -> dict:
        """Record recurring weekly commitments that constrain class and study scheduling.

        Args:
            student_id: Student setting availability.
            blocks: List of objects with day_of_week, start_time, end_time, block_type, and label.

        Returns:
            Stored availability blocks.
        """
        if not isinstance(blocks, list) or not blocks:
            return {"error": "INVALID_RANGE"}
        if self.config.students.get(student_id) is None:
            return {"error": "STUDENT_NOT_FOUND"}
        parsed = []
        for b in blocks:
            if not isinstance(b, dict):
                return {"error": "INVALID_RANGE"}
            day = b.get("day_of_week")
            st = b.get("start_time")
            et = b.get("end_time")
            btype = b.get("block_type")
            label = b.get("label", "")
            if day not in DAY_ORDER or not _valid_time(st) or not _valid_time(et) \
                    or btype not in {"work_shift", "personal", "class"}:
                return {"error": "INVALID_RANGE"}
            if _minutes(st) >= _minutes(et):
                return {"error": "INVALID_RANGE"}
            for av in self.config.availability_blocks.values():
                if (av.student_id == student_id and av.day_of_week == day
                        and _overlaps(st, et, av.start_time, av.end_time)):
                    return {"error": "OVERLAPPING_BLOCKS"}
            for nb in parsed:
                if nb["day_of_week"] == day and _overlaps(st, et, nb["start_time"], nb["end_time"]):
                    return {"error": "OVERLAPPING_BLOCKS"}
            parsed.append({
                "day_of_week": day,
                "start_time": st,
                "end_time": et,
                "block_type": btype,
                "label": label,
            })
        created = []
        for nb in parsed:
            av_id = self._next_id("availability_block")
            av = AvailabilityBlock(id=av_id, student_id=student_id, **nb)
            self.config.availability_blocks[av_id] = av
            created.append(av.model_dump())
        return {"availability_blocks": created}

    @tool
    def generate_study_plan(self, student_id: str, week_start: str,
                            target_minutes_per_week: int = 300,
                            in_center_only: bool = False) -> dict:
        """Auto-generate a weekly study plan with subject-prioritized study blocks.

        Args:
            student_id: Student generating the plan.
            week_start: Monday date of the plan week in YYYY-MM-DD.
            target_minutes_per_week: Target study minutes per week.
            in_center_only: When true, only place blocks inside Laurel London center hours.

        Returns:
            Active study plan with generated blocks.
        """
        if self.config.students.get(student_id) is None:
            return {"error": "STUDENT_NOT_FOUND"}
        try:
            ws = _parse_date(week_start)
        except ValueError:
            return {"error": "INVALID_DATE"}
        week_str = _fmt_date(ws)
        for p in self.config.study_plans.values():
            if p.student_id == student_id and p.week_start == week_str and p.status == "active":
                p.status = "archived"
        blocked = {d: [] for d in DAYS}
        for av in self.config.availability_blocks.values():
            if av.student_id == student_id:
                blocked[av.day_of_week].append((_minutes(av.start_time), _minutes(av.end_time)))
        base_start, base_end = _minutes("08:00"), _minutes("22:00")
        center_hours = {"mon": (480, 1140), "tue": (480, 1140), "wed": (480, 1140),
                        "thu": (480, 1140), "sat": (720, 1140)}
        windows_by_day = {}
        for day in DAYS:
            ranges = [(base_start, base_end)]
            for bs, be in sorted(blocked[day]):
                ranges = _subtract(ranges, bs, be)
            if in_center_only:
                if day in center_hours:
                    ranges = _intersect(ranges, center_hours[day][0], center_hours[day][1])
                else:
                    ranges = []
            windows_by_day[day] = ranges
        priority = self._subject_priority(student_id)
        block_ids = []
        total_minutes = 0
        subject_count = {s: 0 for s in SUBJECTS}
        for day in DAYS:
            for ws_min, we_min in windows_by_day[day]:
                if total_minutes >= target_minutes_per_week:
                    break
                length = 90 if (we_min - ws_min) >= 90 else (60 if (we_min - ws_min) >= 60 else None)
                if length is None:
                    continue
                subject = priority[len(block_ids) % len(priority)]
                focus = self._focus_skill(student_id, subject, subject_count[subject])
                subject_count[subject] += 1
                sb_id = self._next_id("study_block")
                sb = StudyBlock(
                    id=sb_id,
                    student_id=student_id,
                    day_of_week=day,
                    start_time=_fmt_minutes(ws_min),
                    end_time=_fmt_minutes(ws_min + length),
                    subject=subject,
                    source="generated",
                    status="planned",
                    focus_skill=focus,
                )
                self.config.study_blocks[sb_id] = sb
                block_ids.append(sb_id)
                total_minutes += length
        if not block_ids:
            return {"error": "NO_AVAILABILITY"}
        plan_id = self._next_id("study_plan")
        plan = StudyPlan(
            id=plan_id,
            student_id=student_id,
            week_start=week_str,
            status="active",
            target_minutes_per_week=target_minutes_per_week,
            blocks=block_ids,
        )
        self.config.study_plans[plan_id] = plan
        plan_blocks = []
        for bid in block_ids:
            sb = self.config.study_blocks[bid]
            block_dict = {
                "day_of_week": sb.day_of_week,
                "start_time": sb.start_time,
                "end_time": sb.end_time,
                "subject": sb.subject,
                "source": sb.source,
                "focus_skill": sb.focus_skill,
            }
            if in_center_only:
                block_dict["note"] = "In-center study at Laurel County"
            plan_blocks.append(block_dict)
        return {
            "study_plan": {
                "id": plan.id,
                "student_id": plan.student_id,
                "week_start": plan.week_start,
                "target_minutes_per_week": plan.target_minutes_per_week,
                "status": plan.status,
                "blocks": plan_blocks,
            }
        }

    @tool
    def add_study_block(self, student_id: str, day_of_week: str, start_time: str,
                        end_time: str, subject: str,
                        focus_skill: Optional[str] = None) -> dict:
        """Manually add a study block to a student's weekly plan.

        Args:
            student_id: Student adding the block.
            day_of_week: mon through sun.
            start_time: Start time in HH:MM.
            end_time: End time in HH:MM.
            subject: GED subject.
            focus_skill: Optional skill from the subject's Skills to Improve checklist.

        Returns:
            Created manual study block.
        """
        if self.config.students.get(student_id) is None:
            return {"error": "STUDENT_NOT_FOUND"}
        if subject not in SUBJECTS:
            return {"error": "INVALID_SUBJECT"}
        if day_of_week not in DAY_ORDER or not _valid_time(start_time) or not _valid_time(end_time) \
                or _minutes(start_time) >= _minutes(end_time):
            return {"error": "INVALID_RANGE"}
        for av in self.config.availability_blocks.values():
            if (av.student_id == student_id and av.day_of_week == day_of_week
                    and _overlaps(start_time, end_time, av.start_time, av.end_time)):
                return {"error": "CONFLICT_WITH_SHIFT"}
        for sb in self.config.study_blocks.values():
            if (sb.student_id == student_id and sb.day_of_week == day_of_week
                    and _overlaps(start_time, end_time, sb.start_time, sb.end_time)):
                return {"error": "CONFLICT_WITH_BLOCK"}
        skill = focus_skill if focus_skill else self._focus_skill(student_id, subject, 0)
        sb_id = self._next_id("study_block")
        sb = StudyBlock(
            id=sb_id,
            student_id=student_id,
            day_of_week=day_of_week,
            start_time=start_time,
            end_time=end_time,
            subject=subject,
            source="manual",
            status="planned",
            focus_skill=skill,
        )
        self.config.study_blocks[sb_id] = sb
        return {"study_block": sb.model_dump()}

    @tool
    def list_study_plan(self, student_id: str,
                        week_start: Optional[str] = None) -> dict:
        """View a week's study blocks grouped by day with their current status.

        Args:
            student_id: Student whose plan is requested.
            week_start: Monday date of the plan week; defaults to the current week.

        Returns:
            Study plan with blocks sorted by day and time.
        """
        if week_start is None:
            ws = _week_monday(_today(self.config.current_time))
        else:
            try:
                ws = _parse_date(week_start)
            except ValueError:
                return {"error": "INVALID_DATE"}
        ws_str = _fmt_date(ws)
        plan = None
        for p in self.config.study_plans.values():
            if p.student_id == student_id and p.week_start == ws_str:
                plan = p
        if plan is None:
            return {
                "study_plan": {
                    "student_id": student_id,
                    "week_start": ws_str,
                    "status": None,
                    "blocks": [],
                }
            }
        blocks = [b for b in (self.config.study_blocks.get(bid) for bid in plan.blocks) if b is not None]
        blocks.sort(key=lambda b: (DAY_ORDER.get(b.day_of_week, 99), _minutes(b.start_time)))
        return {
            "study_plan": {
                "id": plan.id,
                "student_id": plan.student_id,
                "week_start": plan.week_start,
                "status": plan.status,
                "blocks": [b.model_dump() for b in blocks],
            }
        }

    @tool
    def mark_block_complete(self, study_block_id: str, status: str) -> dict:
        """Track study completion and add study progress that improves future GED Ready scores.

        Args:
            study_block_id: Study block id from generate_study_plan, add_study_block, or list_study_plan.
            status: completed or skipped.

        Returns:
            Updated study block and study progress.
        """
        sb = self.config.study_blocks.get(study_block_id)
        if sb is None:
            return {"error": "NOT_IN_PLAN"}
        if status not in {"completed", "skipped"}:
            return {"error": "INVALID_STATUS"}
        already_completed = sb.status == "completed"
        sb.status = status
        student = self.config.students.get(sb.student_id)
        if status == "completed" and not already_completed and student is not None:
            current = student.study_progress.get(sb.subject, 0.0)
            student.study_progress[sb.subject] = min(12.0, current + 0.5)
        progress_value = student.study_progress.get(sb.subject, 0.0) if student is not None else 0.0
        return {
            "study_block": sb.model_dump(),
            "study_progress": {sb.subject: progress_value},
        }


TOOL_CLASS = KentuckyLaurelAdultEdGEDPrep
