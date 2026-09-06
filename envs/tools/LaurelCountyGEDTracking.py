from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
SUBJECT_ORDER = ["math", "rla", "science", "social_studies"]
EDUCATION_STATUSES = [
    "no_hs_diploma",
    "withdrawn",
    "alternative_program",
    "correctional",
    "job_corps",
    "challenge",
    "state_agency_child",
]
SLOT_START_HOURS = list(range(12, 20))  # 12:00, 13:00, ..., 19:00 ET
ENV_DATE = "2027-02-28"

# Seed calendar: (date, {start_hour: booked})
SEED_DAYS = [
    ("2026-10-14", {14: 1}),
    ("2026-11-04", {14: 1}),
    ("2026-11-18", {14: 1}),
    ("2026-12-09", {14: 1}),
    ("2026-12-16", {14: 1}),
    ("2027-01-20", {14: 1, 15: 1}),
    ("2027-02-10", {14: 1}),
    ("2027-03-03", {}),
    ("2027-03-10", {}),
    ("2027-03-17", {}),
    ("2027-03-24", {}),
    ("2027-03-31", {}),
    ("2027-04-07", {}),
    ("2027-04-14", {}),
    ("2027-04-21", {}),
]


class _Refusal(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(code)
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class Candidate(BaseModel):
    """A tracked GED test taker at the Laurel County London center."""

    id: str = Field(..., description="Unique candidate identifier, e.g. CAN-0317")
    ged_id: Optional[str] = Field(default=None, description="GED.com test-taker ID when known; null when not assigned")
    first_name: str = Field(..., description="Candidate first name")
    last_name: str = Field(..., description="Candidate last name")
    date_of_birth: str = Field(..., description="Birth date YYYY-MM-DD; drives age gates")
    age: int = Field(..., ge=0, description="Derived integer age from date_of_birth at the environment date")
    ky_resident: bool = Field(..., description="True only with a Kentucky mailing address")
    address: str = Field(..., description="Kentucky mailing address")
    phone: str = Field(..., description="Contact phone")
    email: str = Field(..., description="Contact email")
    education_status: str = Field(default="no_hs_diploma", description="Enrollment descriptor from the candidate enum")
    withdrawal_form_on_file: bool = Field(default=False, description="School-withdrawal documentation on file; required true when age < 19")
    kyae_status: str = Field(default="enrolled_kyae", description="enrolled_kyae or not_enrolled")
    first_time_tester: bool = Field(default=True, description="Global true until the first official_score is recorded")
    credential_earned: bool = Field(default=False, description="True once all four subjects have official_score >= 145")
    created_at: str = Field(..., description="Intake timestamp")


class ReadyResult(BaseModel):
    """Per-subject GED Ready practice score; defines the green gate."""

    id: str = Field(..., description="Unique ready-result id, e.g. RDY-614")
    candidate_id: str = Field(..., description="Owning candidate id")
    subject: str = Field(..., description="One of math, rla, science, social_studies")
    score: int = Field(..., ge=100, le=200, description="GED Ready scaled score, 100-200")
    zone: str = Field(..., description="red 100-133, yellow 134-144, green 145-200")
    taken_at: str = Field(..., description="When the practice test was taken")
    latest: bool = Field(default=True, description="True only for the controlling ready result per candidate+subject")


class Voucher(BaseModel):
    """Kentucky per-subject testing voucher funding a first attempt or retake."""

    id: str = Field(..., description="Unique voucher id, e.g. VCH-221")
    candidate_id: str = Field(..., description="Owning candidate id")
    subject: str = Field(..., description="Covered GED subject")
    code: str = Field(..., description="KYFREEGED1 for a free first attempt or KYRETAKE for a retake")
    status: str = Field(default="issued", description="issued, redeemed, voided, or expired")
    applies_to: str = Field(..., description="first_attempt or retake; must match the appointment attempt type at redemption")
    issued_at: str = Field(..., description="Issue timestamp")
    expires_at: Optional[str] = Field(default=None, description="KYRETAKE expires 365 days after issue; KYFREEGED1 is null")
    redeemed_appointment_id: Optional[str] = Field(default=None, description="Appointment that consumed the voucher once redeemed")


class TestAppointment(BaseModel):
    """Official GED subject test booking at TC-LDN."""

    id: str = Field(..., description="Unique appointment id, e.g. APT-1187")
    candidate_id: str = Field(..., description="Test taker")
    subject: str = Field(..., description="One GED subject per appointment")
    test_center_id: str = Field(default="TC-LDN", description="Center id; TC-LDN for this environment")
    scheduled_at: str = Field(..., description="Wednesday 12:00-20:00 ET slot start time")
    slot_id: str = Field(..., description="The booked time slot on the testing day")
    status: str = Field(default="scheduled", description="scheduled, checked_in, attended, no_show, or cancelled")
    attempt_number: int = Field(..., ge=1, description="Derived as 1 + count of recorded official scores for the candidate+subject")
    voucher_id: Optional[str] = Field(default=None, description="Voucher applied at scheduling; null when unfunded")
    price_paid: int = Field(..., ge=0, description="0 with a voucher, 36 for an unfunded first attempt, 10 for an unfunded retake")
    checked_in_at: Optional[str] = Field(default=None, description="Set by check_in_appointment; null until checked in")
    taken_at: Optional[str] = Field(default=None, description="Set when the official score is recorded")


class OfficialScore(BaseModel):
    """Immutable official GED result."""

    id: str = Field(..., description="Unique score id, e.g. SCR-552")
    candidate_id: str = Field(..., description="Owning candidate id")
    appointment_id: str = Field(..., description="The attended appointment id")
    subject: str = Field(..., description="Subject tested")
    score: int = Field(..., ge=100, le=200, description="Official scaled score, 100-200")
    passed: bool = Field(..., description="True when score >= 145")
    band: str = Field(..., description="below_passing 100-144, passing 145-164, college_ready 165-174, college_ready_credit 175-200")
    band_label: str = Field(..., description="Human-readable band label")
    attempt_number: int = Field(..., ge=1, description="Per-subject attempt ordinal assigned by the appointment")
    taken_at: str = Field(..., description="Test date/time when the score was recorded")


class TestingDay(BaseModel):
    """Discoverable Wednesday test-day calendar date at the London center."""

    id: str = Field(..., description="Unique testing day id")
    date: str = Field(..., description="Must be a Wednesday")
    center_id: str = Field(default="TC-LDN", description="Center id, TC-LDN")
    status: str = Field(default="open", description="open, full, or past")
    open_slot_count: int = Field(default=8, ge=0, description="Derived count of slots still open on the testing day")


class TimeSlot(BaseModel):
    """Bookable hourly seat on a testing day."""

    id: str = Field(..., description="Unique slot id")
    testing_day_id: str = Field(..., description="Owning testing day")
    start_time: str = Field(..., description="Hourly start, 12:00-19:00 ET")
    end_time: str = Field(..., description="Hourly end, one hour after start")
    capacity: int = Field(default=6, ge=1, description="Default 6 seats")
    booked: int = Field(default=0, ge=0, description="Current number of consumed seats")
    status: str = Field(default="open", description="open when booked < capacity, full when booked >= capacity, past when the date is past")


class TestCenter(BaseModel):
    """The Laurel County London test center."""

    id: str = Field(..., description="TC-LDN")
    name: str = Field(..., description="Laurel County Adult Education - London")
    address: str = Field(..., description="103 S. Broad St., London, KY 40741")
    phone: str = Field(..., description="606-878-9134")
    testing_hours: str = Field(..., description="Wednesdays 12:00 PM - 8:00 PM ET")
    contact: str = Field(..., description="Center contact, Ken Corso")


class Subject(BaseModel):
    """GED subject catalog entry."""

    id: str = Field(..., description="Subject id")
    name: str = Field(..., description="Subject name")
    minutes: int = Field(..., ge=0, description="Test duration in minutes")
    notes: str = Field(default="", description="Calculator or content notes")


# ---------------------------------------------------------------------------
# Seed builders (deterministic)
# ---------------------------------------------------------------------------
def _day_id(date_str: str) -> str:
    return "TD-" + date_str.replace("-", "")


def _slot_id(day_id: str, start_hour: int) -> str:
    return "TS-" + day_id[3:] + "-" + f"{start_hour:02d}00"


def build_test_centers() -> Dict[str, TestCenter]:
    return {
        "TC-LDN": TestCenter(
            id="TC-LDN",
            name="Laurel County Adult Education - London",
            address="103 S. Broad St., London, KY 40741",
            phone="606-878-9134",
            testing_hours="Wednesdays 12:00 PM - 8:00 PM ET",
            contact="Ken Corso",
        )
    }


def build_subjects() -> Dict[str, Subject]:
    return {
        "math": Subject(id="math", name="Mathematical Reasoning", minutes=115, notes="On-screen calculator for Part 2; formula sheet provided"),
        "rla": Subject(id="rla", name="Reasoning Through Language Arts", minutes=150, notes="Includes extended response"),
        "science": Subject(id="science", name="Science", minutes=90, notes=""),
        "social_studies": Subject(id="social_studies", name="Social Studies", minutes=70, notes=""),
    }


def build_candidates() -> Dict[str, Candidate]:
    return {
        "CAN-0317": Candidate(
            id="CAN-0317",
            ged_id=None,
            first_name="Dana",
            last_name="Sizemore",
            date_of_birth="2000-01-15",
            age=27,
            ky_resident=True,
            address="90 Oak St, London, KY 40741",
            phone="555-0142",
            email="dana@example.com",
            education_status="no_hs_diploma",
            withdrawal_form_on_file=False,
            kyae_status="enrolled_kyae",
            first_time_tester=False,
            credential_earned=False,
            created_at="2027-01-10T09:00:00",
        ),
        "CAN-0322": Candidate(
            id="CAN-0322",
            ged_id=None,
            first_name="Marcus",
            last_name="Bowling",
            date_of_birth="1995-06-14",
            age=31,
            ky_resident=True,
            address="200 Main St, Corbin, KY 40701",
            phone="555-0188",
            email="marcus@example.com",
            education_status="no_hs_diploma",
            withdrawal_form_on_file=False,
            kyae_status="enrolled_kyae",
            first_time_tester=False,
            credential_earned=False,
            created_at="2026-09-15T09:00:00",
        ),
    }


def build_ready_results() -> Dict[str, ReadyResult]:
    return {
        "RDY-601": ReadyResult(id="RDY-601", candidate_id="CAN-0317", subject="math", score=148, zone="green", taken_at="2027-02-01T10:00:00", latest=True),
        "RDY-602": ReadyResult(id="RDY-602", candidate_id="CAN-0317", subject="rla", score=149, zone="green", taken_at="2027-02-08T10:00:00", latest=True),
        "RDY-603": ReadyResult(id="RDY-603", candidate_id="CAN-0317", subject="social_studies", score=150, zone="green", taken_at="2027-02-15T10:00:00", latest=True),
        "RDY-604": ReadyResult(id="RDY-604", candidate_id="CAN-0322", subject="social_studies", score=137, zone="yellow", taken_at="2026-10-20T10:00:00", latest=True),
    }


def build_vouchers() -> Dict[str, Voucher]:
    return {
        "VCH-221": Voucher(
            id="VCH-221",
            candidate_id="CAN-0317",
            subject="math",
            code="KYRETAKE",
            status="issued",
            applies_to="retake",
            issued_at="2027-02-10T10:00:00",
            expires_at="2028-02-10T10:00:00",
            redeemed_appointment_id=None,
        ),
        "VCH-224": Voucher(
            id="VCH-224",
            candidate_id="CAN-0317",
            subject="rla",
            code="KYFREEGED1",
            status="issued",
            applies_to="first_attempt",
            issued_at="2027-02-22T10:15:00",
            expires_at=None,
            redeemed_appointment_id=None,
        ),
    }


def build_appointments() -> Dict[str, TestAppointment]:
    return {
        "APT-1140": TestAppointment(id="APT-1140", candidate_id="CAN-0322", subject="math", test_center_id="TC-LDN", scheduled_at="2026-10-14T14:00:00", slot_id="TS-20261014-1400", status="attended", attempt_number=1, voucher_id=None, price_paid=36, checked_in_at="2026-10-14T13:55:00", taken_at="2026-10-14T15:30:00"),
        "APT-1141": TestAppointment(id="APT-1141", candidate_id="CAN-0322", subject="rla", test_center_id="TC-LDN", scheduled_at="2026-11-04T14:00:00", slot_id="TS-20261104-1400", status="attended", attempt_number=1, voucher_id=None, price_paid=36, checked_in_at="2026-11-04T13:55:00", taken_at="2026-11-04T15:30:00"),
        "APT-1142": TestAppointment(id="APT-1142", candidate_id="CAN-0322", subject="science", test_center_id="TC-LDN", scheduled_at="2026-12-09T14:00:00", slot_id="TS-20261209-1400", status="attended", attempt_number=1, voucher_id=None, price_paid=36, checked_in_at="2026-12-09T13:55:00", taken_at="2026-12-09T15:30:00"),
        "APT-1143": TestAppointment(id="APT-1143", candidate_id="CAN-0322", subject="social_studies", test_center_id="TC-LDN", scheduled_at="2026-11-18T14:00:00", slot_id="TS-20261118-1400", status="attended", attempt_number=1, voucher_id=None, price_paid=36, checked_in_at="2026-11-18T13:55:00", taken_at="2026-11-18T15:30:00"),
        "APT-1144": TestAppointment(id="APT-1144", candidate_id="CAN-0322", subject="social_studies", test_center_id="TC-LDN", scheduled_at="2026-12-16T14:00:00", slot_id="TS-20261216-1400", status="attended", attempt_number=2, voucher_id=None, price_paid=10, checked_in_at="2026-12-16T13:55:00", taken_at="2026-12-16T15:30:00"),
        "APT-1145": TestAppointment(id="APT-1145", candidate_id="CAN-0322", subject="social_studies", test_center_id="TC-LDN", scheduled_at="2027-01-20T15:00:00", slot_id="TS-20270120-1500", status="attended", attempt_number=3, voucher_id=None, price_paid=10, checked_in_at="2027-01-20T14:55:00", taken_at="2027-01-20T16:30:00"),
        "APT-1180": TestAppointment(id="APT-1180", candidate_id="CAN-0317", subject="science", test_center_id="TC-LDN", scheduled_at="2027-01-20T14:00:00", slot_id="TS-20270120-1400", status="attended", attempt_number=1, voucher_id=None, price_paid=36, checked_in_at="2027-01-20T13:55:00", taken_at="2027-01-20T15:30:00"),
        "APT-1181": TestAppointment(id="APT-1181", candidate_id="CAN-0317", subject="math", test_center_id="TC-LDN", scheduled_at="2027-02-10T14:00:00", slot_id="TS-20270210-1400", status="attended", attempt_number=1, voucher_id=None, price_paid=36, checked_in_at="2027-02-10T13:55:00", taken_at="2027-02-10T15:30:00"),
    }


def build_official_scores() -> Dict[str, OfficialScore]:
    return {
        "SCR-540": OfficialScore(id="SCR-540", candidate_id="CAN-0322", appointment_id="APT-1140", subject="math", score=147, passed=True, band="passing", band_label="Passing / High School Equivalency (145-164)", attempt_number=1, taken_at="2026-10-14T15:30:00"),
        "SCR-541": OfficialScore(id="SCR-541", candidate_id="CAN-0322", appointment_id="APT-1141", subject="rla", score=151, passed=True, band="passing", band_label="Passing / High School Equivalency (145-164)", attempt_number=1, taken_at="2026-11-04T15:30:00"),
        "SCR-542": OfficialScore(id="SCR-542", candidate_id="CAN-0322", appointment_id="APT-1142", subject="science", score=149, passed=True, band="passing", band_label="Passing / High School Equivalency (145-164)", attempt_number=1, taken_at="2026-12-09T15:30:00"),
        "SCR-543": OfficialScore(id="SCR-543", candidate_id="CAN-0322", appointment_id="APT-1143", subject="social_studies", score=132, passed=False, band="below_passing", band_label="Below Passing (100-144)", attempt_number=1, taken_at="2026-11-18T15:30:00"),
        "SCR-544": OfficialScore(id="SCR-544", candidate_id="CAN-0322", appointment_id="APT-1144", subject="social_studies", score=140, passed=False, band="below_passing", band_label="Below Passing (100-144)", attempt_number=2, taken_at="2026-12-16T15:30:00"),
        "SCR-545": OfficialScore(id="SCR-545", candidate_id="CAN-0322", appointment_id="APT-1145", subject="social_studies", score=138, passed=False, band="below_passing", band_label="Below Passing (100-144)", attempt_number=3, taken_at="2027-01-20T16:30:00"),
        "SCR-550": OfficialScore(id="SCR-550", candidate_id="CAN-0317", appointment_id="APT-1180", subject="science", score=152, passed=True, band="passing", band_label="Passing / High School Equivalency (145-164)", attempt_number=1, taken_at="2027-01-20T15:30:00"),
        "SCR-551": OfficialScore(id="SCR-551", candidate_id="CAN-0317", appointment_id="APT-1181", subject="math", score=138, passed=False, band="below_passing", band_label="Below Passing (100-144)", attempt_number=1, taken_at="2027-02-10T15:30:00"),
    }


def build_testing_days() -> Dict[str, TestingDay]:
    days: Dict[str, TestingDay] = {}
    for date_str, _ in SEED_DAYS:
        day_id = _day_id(date_str)
        status = "past" if date_str < ENV_DATE else "open"
        days[day_id] = TestingDay(id=day_id, date=date_str, center_id="TC-LDN", status=status, open_slot_count=8)
    return days


def build_time_slots() -> Dict[str, TimeSlot]:
    slots: Dict[str, TimeSlot] = {}
    for date_str, booked_map in SEED_DAYS:
        day_id = _day_id(date_str)
        for hour in SLOT_START_HOURS:
            slot_id = _slot_id(day_id, hour)
            start = f"{date_str}T{hour:02d}:00:00"
            end = f"{date_str}T{hour + 1:02d}:00:00"
            booked = booked_map.get(hour, 0)
            slots[slot_id] = TimeSlot(
                id=slot_id,
                testing_day_id=day_id,
                start_time=start,
                end_time=end,
                capacity=6,
                booked=booked,
                status="open",
            )
    return slots


class LaurelCountyGEDState(BaseModel):
    """Top-level state model holding the full Laurel County GED tracking environment."""

    current_time: str = Field(default="2027-02-28T09:00:00", description="Current environment time")
    next_candidate_number: int = Field(default=401, ge=0, description="Counter for candidate ids")
    next_ready_number: int = Field(default=614, ge=0, description="Counter for ready-result ids")
    next_voucher_number: int = Field(default=225, ge=0, description="Counter for voucher ids")
    next_appointment_number: int = Field(default=1187, ge=0, description="Counter for appointment ids")
    next_score_number: int = Field(default=552, ge=0, description="Counter for official-score ids")
    test_centers: Dict[str, TestCenter] = Field(default_factory=build_test_centers, description="Test centers by id")
    subjects: Dict[str, Subject] = Field(default_factory=build_subjects, description="GED subject catalog by id")
    candidates: Dict[str, Candidate] = Field(default_factory=build_candidates, description="Candidates by id")
    ready_results: Dict[str, ReadyResult] = Field(default_factory=build_ready_results, description="GED Ready results by id")
    vouchers: Dict[str, Voucher] = Field(default_factory=build_vouchers, description="Kentucky vouchers by id")
    appointments: Dict[str, TestAppointment] = Field(default_factory=build_appointments, description="Test appointments by id")
    official_scores: Dict[str, OfficialScore] = Field(default_factory=build_official_scores, description="Official scores by id")
    testing_days: Dict[str, TestingDay] = Field(default_factory=build_testing_days, description="Testing days by id")
    time_slots: Dict[str, TimeSlot] = Field(default_factory=build_time_slots, description="Time slots by id")


DATABASE_SCHEMA = [
    Candidate,
    ReadyResult,
    Voucher,
    TestAppointment,
    OfficialScore,
    TestingDay,
    TimeSlot,
    TestCenter,
    Subject,
    LaurelCountyGEDState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class LaurelCountyGEDTracking:
    """Back-office GED testing records environment for the Laurel County London center."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = LaurelCountyGEDState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------
    def _today(self) -> str:
        return self.config.current_time[:10]

    def _refuse(self, code: str, message: str):
        raise _Refusal(code, message)

    def _error(self, code: str, message: str) -> dict:
        return {"error": code, "message": message}

    def _candidate(self, candidate_id: str) -> Candidate:
        cand = self.config.candidates.get(candidate_id)
        if cand is None:
            self._refuse("CANDIDATE_NOT_FOUND", "Candidate not found.")
        return cand

    def _appointment(self, appointment_id: str) -> TestAppointment:
        apt = self.config.appointments.get(appointment_id)
        if apt is None:
            self._refuse("APPOINTMENT_NOT_FOUND", "Appointment not found.")
        return apt

    def _require_subject(self, subject: str):
        if subject not in self.config.subjects:
            self._refuse("INVALID_SUBJECT", "Unknown GED subject.")

    def _age(self, dob: str, today: str) -> int:
        d = date.fromisoformat(dob)
        t = date.fromisoformat(today)
        return t.year - d.year - ((t.month, t.day) < (d.month, d.day))

    def _zone(self, score: int) -> str:
        if score >= 145:
            return "green"
        if score >= 134:
            return "yellow"
        return "red"

    def _band(self, score: int):
        if score >= 175:
            return "college_ready_credit", "GED College Ready + College Credit (175-200)"
        if score >= 165:
            return "college_ready", "GED College Ready (165-174)"
        if score >= 145:
            return "passing", "Passing / High School Equivalency (145-164)"
        return "below_passing", "Below Passing (100-144)"

    def _date_add_days(self, date_str: str, days: int) -> str:
        return (date.fromisoformat(date_str) + timedelta(days=days)).isoformat()

    def _default_from_date(self) -> str:
        d = date.fromisoformat(self._today())
        days_until_monday = (7 - d.weekday()) % 7  # Monday == 0
        return (d + timedelta(days=days_until_monday)).isoformat()

    def _is_wednesday(self, date_str: str) -> bool:
        return date.fromisoformat(date_str).weekday() == 2

    def _within_testing_hours(self, dt_str: str) -> bool:
        return 12 <= datetime.fromisoformat(dt_str).hour <= 19

    def _scores_for_subject(self, candidate_id: str, subject: str) -> List[OfficialScore]:
        return [s for s in self.config.official_scores.values() if s.candidate_id == candidate_id and s.subject == subject]

    def _latest_ready(self, candidate_id: str, subject: str) -> Optional[ReadyResult]:
        matches = [r for r in self.config.ready_results.values() if r.candidate_id == candidate_id and r.subject == subject and r.latest]
        if not matches:
            return None
        return max(matches, key=lambda r: r.taken_at)

    def _ready_is_green(self, candidate_id: str, subject: str) -> bool:
        r = self._latest_ready(candidate_id, subject)
        return r is not None and r.score >= 145

    def _effective_voucher_status(self, v: Voucher) -> str:
        if v.status == "issued" and v.code == "KYRETAKE" and v.expires_at is not None:
            if v.expires_at < self.config.current_time:
                return "expired"
        return v.status

    def _active_voucher_for(self, candidate_id: str, subject: str, code: Optional[str] = None) -> Optional[Voucher]:
        for v in self.config.vouchers.values():
            if v.candidate_id != candidate_id or v.subject != subject:
                continue
            if code is not None and v.code != code:
                continue
            if self._effective_voucher_status(v) == "issued":
                return v
        return None

    def _retake_eligible_now(self, candidate_id: str, subject: str) -> bool:
        scores = self._scores_for_subject(candidate_id, subject)
        if not scores:
            return False
        latest = max(scores, key=lambda s: s.taken_at)
        if latest.passed:
            return False
        window_start = self._date_add_days(self._today(), -365)
        attempts_in_window = [s for s in scores if s.taken_at[:10] >= window_start]
        if len(attempts_in_window) >= 3:
            return False
        return True

    def _release_slot(self, slot_id: str):
        slot = self.config.time_slots.get(slot_id)
        if slot is not None and slot.booked > 0:
            slot.booked -= 1

    def _day_status(self, testing_day_id: str) -> str:
        day = self.config.testing_days[testing_day_id]
        if day.date < self._today():
            return "past"
        slots = [s for s in self.config.time_slots.values() if s.testing_day_id == testing_day_id]
        if slots and all(s.booked >= s.capacity for s in slots):
            return "full"
        return "open"

    def _open_slot_count(self, testing_day_id: str) -> int:
        return sum(1 for s in self.config.time_slots.values() if s.testing_day_id == testing_day_id and s.booked < s.capacity)

    def _slot_status(self, slot_id: str) -> str:
        slot = self.config.time_slots[slot_id]
        day = self.config.testing_days[slot.testing_day_id]
        if day.date < self._today():
            return "past"
        if slot.booked >= slot.capacity:
            return "full"
        return "open"

    def _all_subjects_passed(self, candidate_id: str) -> bool:
        for subj in SUBJECT_ORDER:
            scores = self._scores_for_subject(candidate_id, subj)
            if not scores:
                return False
            latest = max(scores, key=lambda s: s.taken_at)
            if not latest.passed:
                return False
        return True

    def _progress_summary(self, candidate_id: str) -> dict:
        passed = []
        remaining = []
        for subj in SUBJECT_ORDER:
            scores = self._scores_for_subject(candidate_id, subj)
            if scores:
                latest = max(scores, key=lambda s: s.taken_at)
                if latest.passed:
                    passed.append(subj)
                else:
                    remaining.append(subj)
            else:
                remaining.append(subj)
        status = "credential_earned" if not remaining else "in_progress"
        return {"passed_subjects": passed, "remaining_subjects": remaining, "credential_status": status}

    def _latest_ready_all(self, candidate_id: str) -> List[dict]:
        result = []
        for subj in SUBJECT_ORDER:
            r = self._latest_ready(candidate_id, subj)
            if r is not None:
                result.append(self._ready_detail(r))
        return result

    def _candidate_detail(self, c: Candidate) -> dict:
        return c.model_dump()

    def _ready_detail(self, r: ReadyResult) -> dict:
        return {
            "id": r.id,
            "candidate_id": r.candidate_id,
            "subject": r.subject,
            "score": r.score,
            "zone": r.zone,
            "taken_at": r.taken_at,
            "latest": r.latest,
        }

    def _voucher_ledger(self, v: Voucher, eff_status: Optional[str] = None) -> dict:
        if eff_status is None:
            eff_status = self._effective_voucher_status(v)
        return {
            "id": v.id,
            "candidate_id": v.candidate_id,
            "subject": v.subject,
            "code": v.code,
            "status": eff_status,
            "issued_at": v.issued_at,
            "expires_at": v.expires_at,
        }

    def _voucher_detail(self, v: Voucher) -> dict:
        d = self._voucher_ledger(v)
        d["applies_to"] = v.applies_to
        d["redeemed_appointment_id"] = v.redeemed_appointment_id
        if v.redeemed_appointment_id is not None:
            apt = self.config.appointments.get(v.redeemed_appointment_id)
            if apt is not None:
                d["redeemed_appointment"] = {
                    "id": apt.id,
                    "subject": apt.subject,
                    "scheduled_at": apt.scheduled_at,
                    "status": apt.status,
                }
        return d

    def _appointment_ledger(self, apt: TestAppointment) -> dict:
        return {
            "id": apt.id,
            "candidate_id": apt.candidate_id,
            "subject": apt.subject,
            "test_center_id": apt.test_center_id,
            "scheduled_at": apt.scheduled_at,
            "slot_id": apt.slot_id,
            "status": apt.status,
            "attempt_number": apt.attempt_number,
            "voucher_id": apt.voucher_id,
            "price_paid": apt.price_paid,
            "checked_in_at": apt.checked_in_at,
            "taken_at": apt.taken_at,
        }

    def _appointment_detail(self, apt: TestAppointment) -> dict:
        center = self.config.test_centers.get(apt.test_center_id)
        voucher = None
        if apt.voucher_id is not None:
            v = self.config.vouchers.get(apt.voucher_id)
            if v is not None:
                voucher = {"id": v.id, "code": v.code, "subject": v.subject, "status": self._effective_voucher_status(v)}
        return {
            "id": apt.id,
            "candidate_id": apt.candidate_id,
            "subject": apt.subject,
            "test_center": {
                "id": center.id,
                "name": center.name,
                "address": center.address,
            } if center else apt.test_center_id,
            "scheduled_at": apt.scheduled_at,
            "slot_id": apt.slot_id,
            "status": apt.status,
            "attempt_number": apt.attempt_number,
            "voucher": voucher,
            "price_paid": apt.price_paid,
            "checked_in_at": apt.checked_in_at,
            "taken_at": apt.taken_at,
        }

    def _score_detail(self, s: OfficialScore) -> dict:
        return {
            "id": s.id,
            "candidate_id": s.candidate_id,
            "appointment_id": s.appointment_id,
            "subject": s.subject,
            "score": s.score,
            "passed": s.passed,
            "band": s.band,
            "band_label": s.band_label,
            "attempt_number": s.attempt_number,
            "taken_at": s.taken_at,
        }

    def _next_steps(self, candidate_id: str, subjects: List[dict], remaining: List[str]) -> List[str]:
        steps = []
        for s in subjects:
            if s["status"] == "failed":
                steps.append(f"Retake {s['subject']} after retake eligibility is confirmed.")
        green_not_taken = [s["subject"] for s in subjects if s["status"] == "not_taken" and self._ready_is_green(candidate_id, s["subject"])]
        if green_not_taken:
            if len(green_not_taken) == 1:
                steps.append(f"Schedule first official attempt for {green_not_taken[0]} (green GED Ready on file).")
            else:
                steps.append(f"Schedule first official attempts for {' and '.join(green_not_taken)} (green GED Ready on file).")
        if remaining:
            steps.append("Take GED Ready for any red/yellow subjects before scheduling.")
        else:
            steps.append("Credential earned — all four GED subjects passed.")
        return steps

    # ------------------------------------------------------------------
    # Discovery / reference tools
    # ------------------------------------------------------------------
    @tool
    def list_test_centers(self) -> dict:
        """List the GED test centers on file (the London center).

        Returns:
            Dictionary with the test_centers list.
        """
        centers = []
        for c in self.config.test_centers.values():
            centers.append({"id": c.id, "name": c.name, "address": c.address, "phone": c.phone})
        centers.sort(key=lambda x: x["id"])
        return {"test_centers": centers}

    @tool
    def get_test_center(self, center_id: str) -> dict:
        """Return full detail for a test center.

        Args:
            center_id: Test center id from list_test_centers.

        Returns:
            Dictionary with the test_center detail.
        """
        center = self.config.test_centers.get(center_id)
        if center is None:
            return self._error("CENTER_NOT_FOUND", "Test center not found.")
        return {
            "test_center": {
                "id": center.id,
                "name": center.name,
                "address": center.address,
                "phone": center.phone,
                "testing_hours": center.testing_hours,
                "contact": center.contact,
            }
        }

    @tool
    def list_testing_days(self, from_date: Optional[str] = None, center_id: str = "TC-LDN") -> dict:
        """List upcoming Wednesday testing days with status and open-slot count.

        Args:
            from_date: Earliest date YYYY-MM-DD; defaults to the next Monday from the environment date.
            center_id: Test center id; defaults to TC-LDN.

        Returns:
            Dictionary with the testing_days list.
        """
        try:
            if center_id not in self.config.test_centers:
                self._refuse("CENTER_NOT_FOUND", "Test center not found.")
            if from_date is None:
                from_date = self._default_from_date()
            result = []
            for day in self.config.testing_days.values():
                if day.center_id != center_id:
                    continue
                if day.date < from_date:
                    continue
                result.append({
                    "id": day.id,
                    "date": day.date,
                    "center_id": day.center_id,
                    "status": self._day_status(day.id),
                    "open_slot_count": self._open_slot_count(day.id),
                })
            result.sort(key=lambda x: x["date"])
            return {"testing_days": result}
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def list_time_slots(self, testing_day_id: str) -> dict:
        """List bookable hourly slots for a testing day.

        Args:
            testing_day_id: Testing day id from list_testing_days.

        Returns:
            Dictionary with the time_slots list.
        """
        try:
            if testing_day_id not in self.config.testing_days:
                self._refuse("TESTING_DAY_NOT_FOUND", "Testing day not found.")
            result = []
            for slot in self.config.time_slots.values():
                if slot.testing_day_id != testing_day_id:
                    continue
                result.append({
                    "id": slot.id,
                    "testing_day_id": slot.testing_day_id,
                    "start_time": slot.start_time,
                    "end_time": slot.end_time,
                    "capacity": slot.capacity,
                    "booked": slot.booked,
                    "status": self._slot_status(slot.id),
                })
            result.sort(key=lambda x: x["start_time"])
            return {"time_slots": result}
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def list_subjects(self) -> dict:
        """Return the four GED subject identifiers.

        Returns:
            Dictionary with the subjects list.
        """
        return {
            "subjects": [
                {
                    "id": subj,
                    "name": self.config.subjects[subj].name,
                    "minutes": self.config.subjects[subj].minutes,
                    "notes": self.config.subjects[subj].notes,
                }
                for subj in SUBJECT_ORDER
            ]
        }

    # ------------------------------------------------------------------
    # Candidate & readiness tools
    # ------------------------------------------------------------------
    @tool
    def register_candidate(
        self,
        first_name: str,
        last_name: str,
        date_of_birth: str,
        ky_resident: bool,
        address: str,
        phone: str,
        email: str,
        education_status: str = "no_hs_diploma",
        withdrawal_form_on_file: bool = False,
        kyae_status: str = "enrolled_kyae",
    ) -> dict:
        """Register a candidate for GED testing.

        Args:
            first_name: Candidate first name.
            last_name: Candidate last name.
            date_of_birth: Birth date YYYY-MM-DD.
            ky_resident: True only with a Kentucky mailing address.
            address: Kentucky mailing address.
            phone: Contact phone.
            email: Contact email.
            education_status: Enrollment descriptor from the candidate enum.
            withdrawal_form_on_file: Required true when age < 19.
            kyae_status: enrolled_kyae or not_enrolled.

        Returns:
            Dictionary with the created candidate.
        """
        try:
            if not ky_resident:
                self._refuse("RESIDENCY_REQUIRED", "Candidates must be Kentucky residents.")
            if education_status not in EDUCATION_STATUSES:
                self._refuse("INVALID_EDUCATION_STATUS", "Unknown education status.")
            if kyae_status not in ("enrolled_kyae", "not_enrolled"):
                self._refuse("INVALID_KYAE_STATUS", "Unknown KYAE status.")
            age = self._age(date_of_birth, self._today())
            if age < 16:
                self._refuse("UNDERAGE_NO_EXCEPTION", "Candidate is under the minimum GED testing age.")
            if age < 19 and not withdrawal_form_on_file:
                self._refuse("WITHDRAWAL_FORM_REQUIRED", "Candidates under 19 must have a school-withdrawal form on file.")
            for c in self.config.candidates.values():
                if (
                    c.first_name.lower() == first_name.lower()
                    and c.last_name.lower() == last_name.lower()
                    and c.date_of_birth == date_of_birth
                ):
                    self._refuse("DUPLICATE_CANDIDATE", "A candidate with this name and date of birth already exists.")
            cand_id = f"CAN-{self.config.next_candidate_number:04d}"
            self.config.next_candidate_number += 1
            cand = Candidate(
                id=cand_id,
                ged_id=None,
                first_name=first_name,
                last_name=last_name,
                date_of_birth=date_of_birth,
                age=age,
                ky_resident=ky_resident,
                address=address,
                phone=phone,
                email=email,
                education_status=education_status,
                withdrawal_form_on_file=withdrawal_form_on_file,
                kyae_status=kyae_status,
                first_time_tester=True,
                credential_earned=False,
                created_at=self.config.current_time,
            )
            self.config.candidates[cand_id] = cand
            return {"candidate": self._candidate_detail(cand)}
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def get_candidate(self, candidate_id: str) -> dict:
        """Fetch a candidate with latest ready results and progress.

        Args:
            candidate_id: Candidate id.

        Returns:
            Dictionary with candidate, ready_results, and progress.
        """
        try:
            cand = self._candidate(candidate_id)
            return {
                "candidate": self._candidate_detail(cand),
                "ready_results": self._latest_ready_all(candidate_id),
                "progress": self._progress_summary(candidate_id),
            }
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def list_candidates(self, status: Optional[str] = None) -> dict:
        """List the candidate ledger, optionally filtered by kyae_status.

        Args:
            status: Optional filter by candidate.kyae_status.

        Returns:
            Dictionary with the candidates list.
        """
        result = []
        for c in self.config.candidates.values():
            if status is not None and c.kyae_status != status:
                continue
            result.append({"id": c.id, "first_name": c.first_name, "last_name": c.last_name, "kyae_status": c.kyae_status})
        result.sort(key=lambda x: x["id"])
        return {"candidates": result}

    @tool
    def record_ready_result(self, candidate_id: str, subject: str, score: int, taken_at: str) -> dict:
        """Record a GED Ready practice score in a subject.

        Args:
            candidate_id: Candidate id.
            subject: One of math, rla, science, social_studies.
            score: GED Ready scaled score, 100-200.
            taken_at: When the practice test was taken.

        Returns:
            Dictionary with the created ready_result.
        """
        try:
            self._candidate(candidate_id)
            self._require_subject(subject)
            if not (100 <= score <= 200):
                self._refuse("SCORE_OUT_OF_RANGE", "Score must be between 100 and 200.")
            for r in self.config.ready_results.values():
                if r.candidate_id == candidate_id and r.subject == subject and r.latest:
                    r.latest = False
            rid = f"RDY-{self.config.next_ready_number:03d}"
            self.config.next_ready_number += 1
            rr = ReadyResult(
                id=rid,
                candidate_id=candidate_id,
                subject=subject,
                score=score,
                zone=self._zone(score),
                taken_at=taken_at,
                latest=True,
            )
            self.config.ready_results[rid] = rr
            return {"ready_result": self._ready_detail(rr)}
        except _Refusal as r:
            return self._error(r.code, r.message)

    # ------------------------------------------------------------------
    # Voucher tools
    # ------------------------------------------------------------------
    @tool
    def check_voucher_eligibility(self, candidate_id: str, subject: str) -> dict:
        """Check which Kentucky voucher, if any, can fund the next attempt.

        Args:
            candidate_id: Candidate id.
            subject: GED subject id.

        Returns:
            Dictionary with eligibility verdict, code, and reasons.
        """
        try:
            cand = self._candidate(candidate_id)
            self._require_subject(subject)
            prior = self._scores_for_subject(candidate_id, subject)
            active = self._active_voucher_for(candidate_id, subject)
            if not prior:
                reasons = []
                eligible = True
                if cand.ky_resident:
                    reasons.append("Kentucky resident")
                else:
                    reasons.append("Not a Kentucky resident")
                    eligible = False
                if cand.kyae_status == "enrolled_kyae":
                    reasons.append("Enrolled in Kentucky Skills U (KYAE)")
                else:
                    reasons.append("Not enrolled in Kentucky Skills U (KYAE)")
                    eligible = False
                reasons.append("First-time tester in " + subject)
                ready = self._latest_ready(candidate_id, subject)
                if ready is not None and ready.score >= 145:
                    reasons.append(f"GED Ready green (score {ready.score} >= 145)")
                else:
                    reasons.append("GED Ready not green for " + subject)
                    eligible = False
                if active is None:
                    reasons.append("No active voucher on file")
                else:
                    reasons.append("Active voucher already issued")
                    eligible = False
                return {
                    "candidate_id": candidate_id,
                    "subject": subject,
                    "eligible": eligible,
                    "voucher_type": "first_attempt",
                    "code": "KYFREEGED1",
                    "fee_covered": 36,
                    "reasons": reasons,
                }
            else:
                latest = max(prior, key=lambda s: s.taken_at)
                reasons = []
                eligible = True
                if latest.passed:
                    reasons.append("Subject already passed")
                    eligible = False
                else:
                    reasons.append("Failed official score on file")
                if active is None:
                    reasons.append("No active retake voucher")
                else:
                    reasons.append("Active retake voucher already issued")
                    eligible = False
                if latest.passed:
                    pass
                elif self._retake_eligible_now(candidate_id, subject):
                    reasons.append("Retake eligible under GED Testing Service policy")
                else:
                    reasons.append("Retake currently blocked by GED Testing Service retake policy")
                    eligible = False
                return {
                    "candidate_id": candidate_id,
                    "subject": subject,
                    "eligible": eligible,
                    "voucher_type": "retake",
                    "code": "KYRETAKE",
                    "fee_covered": 10,
                    "reasons": reasons,
                }
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def issue_voucher(self, candidate_id: str, subject: str) -> dict:
        """Issue the Kentucky voucher (KYFREEGED1 or KYRETAKE) for a subject.

        Args:
            candidate_id: Candidate id.
            subject: GED subject id.

        Returns:
            Dictionary with the created voucher.
        """
        try:
            cand = self._candidate(candidate_id)
            self._require_subject(subject)
            prior = self._scores_for_subject(candidate_id, subject)
            active = self._active_voucher_for(candidate_id, subject)
            if active is not None:
                self._refuse("VOUCHER_EXISTS", "An active voucher already exists for this candidate and subject.")
            if not prior:
                if not cand.ky_resident or cand.kyae_status != "enrolled_kyae":
                    self._refuse("NOT_ELIGIBLE", "Candidate does not meet voucher eligibility for this subject.")
                ready = self._latest_ready(candidate_id, subject)
                if ready is None or ready.score < 145:
                    self._refuse("NOT_ELIGIBLE", "Candidate does not meet voucher eligibility for this subject.")
                code = "KYFREEGED1"
                applies_to = "first_attempt"
                expires_at = None
            else:
                latest = max(prior, key=lambda s: s.taken_at)
                if latest.passed:
                    self._refuse("NOT_ELIGIBLE", "Candidate does not meet voucher eligibility for this subject.")
                if not self._retake_eligible_now(candidate_id, subject):
                    self._refuse("NOT_ELIGIBLE", "Candidate does not meet voucher eligibility for this subject.")
                code = "KYRETAKE"
                applies_to = "retake"
                expires_at = (datetime.fromisoformat(self.config.current_time) + timedelta(days=365)).isoformat()
            vid = f"VCH-{self.config.next_voucher_number:03d}"
            self.config.next_voucher_number += 1
            voucher = Voucher(
                id=vid,
                candidate_id=candidate_id,
                subject=subject,
                code=code,
                status="issued",
                applies_to=applies_to,
                issued_at=self.config.current_time,
                expires_at=expires_at,
                redeemed_appointment_id=None,
            )
            self.config.vouchers[vid] = voucher
            return {"voucher": self._voucher_detail(voucher)}
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def list_vouchers(self, candidate_id: Optional[str] = None, subject: Optional[str] = None, status: Optional[str] = None) -> dict:
        """List the voucher ledger, optionally filtered.

        Args:
            candidate_id: Optional owner filter.
            subject: Optional subject filter.
            status: Optional status filter.

        Returns:
            Dictionary with the vouchers list.
        """
        result = []
        for v in self.config.vouchers.values():
            if candidate_id is not None and v.candidate_id != candidate_id:
                continue
            if subject is not None and v.subject != subject:
                continue
            eff = self._effective_voucher_status(v)
            if status is not None and eff != status:
                continue
            result.append(self._voucher_ledger(v, eff))
        result.sort(key=lambda x: x["id"])
        return {"vouchers": result}

    @tool
    def get_voucher(self, voucher_id: str) -> dict:
        """Fetch a single voucher with redemption details.

        Args:
            voucher_id: Voucher id.

        Returns:
            Dictionary with the voucher.
        """
        v = self.config.vouchers.get(voucher_id)
        if v is None:
            return self._error("VOUCHER_NOT_FOUND", "Voucher not found.")
        return {"voucher": self._voucher_detail(v)}

    @tool
    def void_voucher(self, voucher_id: str) -> dict:
        """Permanently void an issued voucher.

        Args:
            voucher_id: Voucher id.

        Returns:
            Dictionary with the voided voucher.
        """
        v = self.config.vouchers.get(voucher_id)
        if v is None:
            return self._error("VOUCHER_NOT_FOUND", "Voucher not found.")
        if self._effective_voucher_status(v) != "issued":
            return self._error("NOT_ISSUED", "Only an issued voucher can be voided.")
        v.status = "voided"
        return {"voucher": self._voucher_detail(v)}

    # ------------------------------------------------------------------
    # Appointment tools
    # ------------------------------------------------------------------
    @tool
    def schedule_test_appointment(self, candidate_id: str, subject: str, slot_id: str, voucher_id: Optional[str] = None) -> dict:
        """Book an official GED subject test on an open Wednesday slot.

        Args:
            candidate_id: Candidate id.
            subject: GED subject id.
            slot_id: Open future Wednesday slot id.
            voucher_id: Optional voucher id to redeem.

        Returns:
            Dictionary with the appointment and confirmation.
        """
        try:
            cand = self._candidate(candidate_id)
            self._require_subject(subject)
            slot = self.config.time_slots.get(slot_id)
            if slot is None:
                self._refuse("SLOT_NOT_FOUND", "Testing slot not found.")
            testing_day = self.config.testing_days.get(slot.testing_day_id)
            if testing_day is None:
                self._refuse("SLOT_NOT_FOUND", "Testing slot not found.")
            scheduled_at = slot.start_time
            if not self._is_wednesday(scheduled_at[:10]):
                self._refuse("CENTER_CLOSED", "Testing is offered only on Wednesdays 12:00 PM - 8:00 PM ET.")
            if not self._within_testing_hours(scheduled_at):
                self._refuse("CENTER_CLOSED", "Testing is offered only on Wednesdays 12:00 PM - 8:00 PM ET.")
            if testing_day.date < self._today():
                self._refuse("SLOT_PAST", "The selected testing slot is in the past.")
            if slot.booked >= slot.capacity:
                self._refuse("SLOT_FULL", "The selected testing slot is full.")
            if cand.age < 19 and not cand.withdrawal_form_on_file:
                self._refuse("UNDERAGE_MISSING_WITHDRAWAL", "Candidates under 19 must have a school-withdrawal form on file.")
            ready = self._latest_ready(candidate_id, subject)
            if ready is None or ready.score < 145:
                self._refuse("READY_NOT_PASSED", "A green GED Ready score of 145 or higher is required before scheduling an official attempt.")
            prior = self._scores_for_subject(candidate_id, subject)
            attempt_type = "retake" if prior else "first_attempt"
            if prior:
                latest = max(prior, key=lambda s: s.taken_at)
                if latest.passed:
                    self._refuse("SUBJECT_PASSED", "This subject has already been passed and may not be retaken.")
                window_start = self._date_add_days(self._today(), -365)
                attempts_in_window = [s for s in prior if s.taken_at[:10] >= window_start]
                if len(attempts_in_window) >= 3:
                    latest_in_window = max(attempts_in_window, key=lambda s: s.taken_at)
                    if not latest_in_window.passed:
                        next_eligible = self._date_add_days(latest_in_window.taken_at[:10], 60)
                        if self._today() < next_eligible:
                            self._refuse("RETAKE_WAIT_60_DAYS", "The next attempt is allowed 60 days after the latest attempt (GED Testing Service retake policy).")
                    self._refuse("ATTEMPT_LIMIT", "The candidate has reached 3 attempts in the rolling 365-day period.")
            for apt in self.config.appointments.values():
                if apt.candidate_id == candidate_id and apt.status in ("scheduled", "checked_in") and apt.scheduled_at == scheduled_at:
                    self._refuse("CONFLICT", "The candidate already has an appointment at this time.")
            price_paid = 10 if attempt_type == "retake" else 36
            voucher = None
            if voucher_id is not None:
                voucher = self.config.vouchers.get(voucher_id)
                if voucher is None:
                    self._refuse("VOUCHER_INVALID", "The voucher is not valid for this appointment.")
                if voucher.candidate_id != candidate_id or voucher.subject != subject:
                    self._refuse("VOUCHER_INVALID", "The voucher does not belong to this candidate and subject.")
                if self._effective_voucher_status(voucher) != "issued":
                    self._refuse("VOUCHER_INVALID", "The voucher is not currently issued.")
                if voucher.applies_to != attempt_type:
                    self._refuse("VOUCHER_INVALID", "The voucher does not apply to this attempt type.")
                price_paid = 0
            attempt_number = len(prior) + 1
            apt_id = f"APT-{self.config.next_appointment_number:04d}"
            self.config.next_appointment_number += 1
            apt = TestAppointment(
                id=apt_id,
                candidate_id=candidate_id,
                subject=subject,
                test_center_id="TC-LDN",
                scheduled_at=scheduled_at,
                slot_id=slot_id,
                status="scheduled",
                attempt_number=attempt_number,
                voucher_id=voucher_id,
                price_paid=price_paid,
                checked_in_at=None,
                taken_at=None,
            )
            self.config.appointments[apt_id] = apt
            if voucher is not None:
                voucher.status = "redeemed"
                voucher.redeemed_appointment_id = apt_id
            slot.booked += 1
            center = self.config.test_centers["TC-LDN"]
            voucher_out = None
            if voucher is not None:
                voucher_out = {"id": voucher.id, "code": voucher.code, "subject": voucher.subject, "status": voucher.status}
            return {
                "appointment": {
                    "id": apt.id,
                    "candidate_id": apt.candidate_id,
                    "subject": apt.subject,
                    "test_center": {"id": center.id, "name": center.name, "address": center.address},
                    "scheduled_at": apt.scheduled_at,
                    "status": apt.status,
                    "attempt_number": apt.attempt_number,
                    "price_paid": apt.price_paid,
                    "voucher": voucher_out,
                },
                "confirmation": "Appointment confirmed. Testing is offered every Wednesday 12:00 PM - 8:00 PM. Bring a government-issued photo ID.",
            }
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def get_retake_options(self, candidate_id: str) -> dict:
        """Return retake eligibility per failed subject.

        Args:
            candidate_id: Candidate id.

        Returns:
            Dictionary with the retake_options list.
        """
        try:
            self._candidate(candidate_id)
            options = []
            for subject in SUBJECT_ORDER:
                scores = self._scores_for_subject(candidate_id, subject)
                if not scores:
                    continue
                latest = max(scores, key=lambda s: s.taken_at)
                if latest.passed:
                    continue
                window_start = self._date_add_days(self._today(), -365)
                attempts_in_window = [s for s in scores if s.taken_at[:10] >= window_start]
                voucher_ready = self._active_voucher_for(candidate_id, subject, "KYRETAKE") is not None
                eligible_now = True
                next_eligible = None
                if len(attempts_in_window) >= 3:
                    latest_in_window = max(attempts_in_window, key=lambda s: s.taken_at)
                    next_eligible = self._date_add_days(latest_in_window.taken_at[:10], 60)
                    if self._today() < next_eligible:
                        eligible_now = False
                        note = f"{len(attempts_in_window)} failed attempts in the rolling year; next attempt allowed 60 days after the latest attempt (GED Testing Service retake policy)."
                    else:
                        eligible_now = False
                        oldest = min(attempts_in_window, key=lambda s: s.taken_at)
                        next_eligible = self._date_add_days(oldest.taken_at[:10], 365)
                        note = f"{len(attempts_in_window)} failed attempts in the rolling year; attempt limit reached until the oldest attempt leaves the 365-day window."
                elif len(attempts_in_window) == 1:
                    note = "1 failed attempt. Retake eligible immediately"
                    if voucher_ready:
                        note += "; KYRETAKE voucher issued"
                    note += "."
                else:
                    note = f"{len(attempts_in_window)} failed attempts. Retake eligible immediately."
                options.append({
                    "subject": subject,
                    "attempts_this_year": len(attempts_in_window),
                    "eligible_now": eligible_now,
                    "next_eligible_date": next_eligible,
                    "fee": 10,
                    "voucher_ready": voucher_ready,
                    "note": note,
                })
            return {"candidate_id": candidate_id, "retake_options": options}
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def list_appointments(self, candidate_id: Optional[str] = None, date: Optional[str] = None, status: Optional[str] = None) -> dict:
        """List the appointment ledger, optionally filtered.

        Args:
            candidate_id: Optional candidate filter.
            date: Optional YYYY-MM-DD filter on scheduled_at.
            status: Optional status filter.

        Returns:
            Dictionary with the appointments list.
        """
        result = []
        for apt in self.config.appointments.values():
            if candidate_id is not None and apt.candidate_id != candidate_id:
                continue
            if date is not None and apt.scheduled_at[:10] != date:
                continue
            if status is not None and apt.status != status:
                continue
            result.append(self._appointment_ledger(apt))
        result.sort(key=lambda x: x["scheduled_at"])
        return {"appointments": result}

    @tool
    def get_appointment(self, appointment_id: str) -> dict:
        """Fetch a single full appointment.

        Args:
            appointment_id: Appointment id.

        Returns:
            Dictionary with the appointment detail.
        """
        try:
            apt = self._appointment(appointment_id)
            return {"appointment": self._appointment_detail(apt)}
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def check_in_appointment(self, appointment_id: str) -> dict:
        """Check in an appointment on testing day.

        Args:
            appointment_id: Appointment id.

        Returns:
            Dictionary with the checked-in appointment.
        """
        try:
            apt = self._appointment(appointment_id)
            if apt.status != "scheduled":
                self._refuse("NOT_SCHEDULED", "Only a scheduled appointment can be checked in.")
            apt.status = "checked_in"
            apt.checked_in_at = self.config.current_time
            voucher = None
            if apt.voucher_id is not None:
                v = self.config.vouchers.get(apt.voucher_id)
                if v is not None:
                    voucher = {"id": v.id, "status": self._effective_voucher_status(v)}
            return {"appointment": {"id": apt.id, "status": apt.status, "checked_in_at": apt.checked_in_at, "voucher": voucher}}
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def record_no_show(self, appointment_id: str) -> dict:
        """Record a no-show, releasing the slot and voucher without consuming an attempt.

        Args:
            appointment_id: Appointment id.

        Returns:
            Dictionary with the no-show appointment.
        """
        try:
            apt = self._appointment(appointment_id)
            if apt.status != "scheduled":
                self._refuse("ALREADY_HANDLED", "This appointment has already been handled.")
            apt.status = "no_show"
            if apt.voucher_id is not None:
                v = self.config.vouchers.get(apt.voucher_id)
                if v is not None:
                    v.status = "issued"
                    v.redeemed_appointment_id = None
            self._release_slot(apt.slot_id)
            voucher = None
            if apt.voucher_id is not None:
                v = self.config.vouchers.get(apt.voucher_id)
                if v is not None:
                    voucher = {"id": v.id, "status": self._effective_voucher_status(v)}
            return {"appointment": {"id": apt.id, "status": apt.status, "slot_id": apt.slot_id, "voucher": voucher}}
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def cancel_appointment(self, appointment_id: str) -> dict:
        """Cancel a scheduled/checked-in appointment, releasing slot and voucher.

        Args:
            appointment_id: Appointment id.

        Returns:
            Dictionary with the cancelled appointment.
        """
        try:
            apt = self._appointment(appointment_id)
            if apt.status not in ("scheduled", "checked_in"):
                self._refuse("ALREADY_ATTENDED", "This appointment has already been attended or finalized.")
            apt.status = "cancelled"
            if apt.voucher_id is not None:
                v = self.config.vouchers.get(apt.voucher_id)
                if v is not None:
                    v.status = "issued"
                    v.redeemed_appointment_id = None
            self._release_slot(apt.slot_id)
            voucher = None
            if apt.voucher_id is not None:
                v = self.config.vouchers.get(apt.voucher_id)
                if v is not None:
                    voucher = {"id": v.id, "status": self._effective_voucher_status(v)}
            return {"appointment": {"id": apt.id, "status": apt.status, "voucher": voucher}}
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def reschedule_appointment(self, appointment_id: str, new_slot_id: str) -> dict:
        """Move an existing appointment to another open Wednesday slot.

        Args:
            appointment_id: Existing appointment id.
            new_slot_id: Open future Wednesday slot id.

        Returns:
            Dictionary with the rescheduled appointment.
        """
        try:
            apt = self._appointment(appointment_id)
            if apt.status not in ("scheduled", "checked_in"):
                self._refuse("ALREADY_ATTENDED", "This appointment has already been attended or finalized.")
            cand = self._candidate(apt.candidate_id)
            self._require_subject(apt.subject)
            new_slot = self.config.time_slots.get(new_slot_id)
            if new_slot is None:
                self._refuse("SLOT_NOT_FOUND", "Testing slot not found.")
            new_day = self.config.testing_days.get(new_slot.testing_day_id)
            if new_day is None:
                self._refuse("SLOT_NOT_FOUND", "Testing slot not found.")
            scheduled_at = new_slot.start_time
            if not self._is_wednesday(scheduled_at[:10]):
                self._refuse("CENTER_CLOSED", "Testing is offered only on Wednesdays 12:00 PM - 8:00 PM ET.")
            if not self._within_testing_hours(scheduled_at):
                self._refuse("CENTER_CLOSED", "Testing is offered only on Wednesdays 12:00 PM - 8:00 PM ET.")
            if new_day.date < self._today():
                self._refuse("SLOT_PAST", "The selected testing slot is in the past.")
            if new_slot.booked >= new_slot.capacity:
                self._refuse("SLOT_FULL", "The selected testing slot is full.")
            if cand.age < 19 and not cand.withdrawal_form_on_file:
                self._refuse("UNDERAGE_MISSING_WITHDRAWAL", "Candidates under 19 must have a school-withdrawal form on file.")
            ready = self._latest_ready(apt.candidate_id, apt.subject)
            if ready is None or ready.score < 145:
                self._refuse("READY_NOT_PASSED", "A green GED Ready score of 145 or higher is required before scheduling an official attempt.")
            prior = self._scores_for_subject(apt.candidate_id, apt.subject)
            if prior:
                latest = max(prior, key=lambda s: s.taken_at)
                if latest.passed:
                    self._refuse("SUBJECT_PASSED", "This subject has already been passed and may not be retaken.")
                window_start = self._date_add_days(self._today(), -365)
                attempts_in_window = [s for s in prior if s.taken_at[:10] >= window_start]
                if len(attempts_in_window) >= 3:
                    latest_in_window = max(attempts_in_window, key=lambda s: s.taken_at)
                    if not latest_in_window.passed:
                        next_eligible = self._date_add_days(latest_in_window.taken_at[:10], 60)
                        if self._today() < next_eligible:
                            self._refuse("RETAKE_WAIT_60_DAYS", "The next attempt is allowed 60 days after the latest attempt (GED Testing Service retake policy).")
                    self._refuse("ATTEMPT_LIMIT", "The candidate has reached 3 attempts in the rolling 365-day period.")
            for other in self.config.appointments.values():
                if other.id == apt.id:
                    continue
                if other.candidate_id == apt.candidate_id and other.status in ("scheduled", "checked_in") and other.scheduled_at == scheduled_at:
                    self._refuse("CONFLICT", "The candidate already has an appointment at this time.")
            self._release_slot(apt.slot_id)
            apt.slot_id = new_slot_id
            apt.scheduled_at = scheduled_at
            new_slot.booked += 1
            voucher = None
            if apt.voucher_id is not None:
                v = self.config.vouchers.get(apt.voucher_id)
                if v is not None:
                    voucher = {"id": v.id, "status": self._effective_voucher_status(v)}
            return {"appointment": {"id": apt.id, "status": apt.status, "slot_id": apt.slot_id, "scheduled_at": apt.scheduled_at, "voucher": voucher}}
        except _Refusal as r:
            return self._error(r.code, r.message)

    # ------------------------------------------------------------------
    # Scores & progress tools
    # ------------------------------------------------------------------
    @tool
    def record_official_score(self, appointment_id: str, score: int) -> dict:
        """Record the official test result for an attended appointment.

        Args:
            appointment_id: Appointment id.
            score: Official scaled score, 100-200.

        Returns:
            Dictionary with the official_score and credential_progress.
        """
        try:
            apt = self._appointment(appointment_id)
            if apt.status not in ("scheduled", "checked_in"):
                self._refuse("NOT_ATTENDED", "Only a checked-in or scheduled appointment can receive an official score.")
            if not (100 <= score <= 200):
                self._refuse("SCORE_OUT_OF_RANGE", "Score must be between 100 and 200.")
            for s in self.config.official_scores.values():
                if s.appointment_id == appointment_id:
                    self._refuse("ALREADY_SCORED", "An official score has already been recorded for this appointment.")
            cand = self._candidate(apt.candidate_id)
            passed = score >= 145
            band, label = self._band(score)
            score_id = f"SCR-{self.config.next_score_number:03d}"
            self.config.next_score_number += 1
            official = OfficialScore(
                id=score_id,
                candidate_id=apt.candidate_id,
                appointment_id=apt.id,
                subject=apt.subject,
                score=score,
                passed=passed,
                band=band,
                band_label=label,
                attempt_number=apt.attempt_number,
                taken_at=self.config.current_time,
            )
            self.config.official_scores[score_id] = official
            apt.status = "attended"
            apt.taken_at = self.config.current_time
            if cand.first_time_tester:
                cand.first_time_tester = False
            if self._all_subjects_passed(apt.candidate_id):
                cand.credential_earned = True
            return {
                "official_score": self._score_detail(official),
                "credential_progress": self._progress_summary(apt.candidate_id),
            }
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def list_official_scores(self, candidate_id: Optional[str] = None, subject: Optional[str] = None) -> dict:
        """List the immutable official score ledger, newest first.

        Args:
            candidate_id: Optional candidate filter.
            subject: Optional subject filter.

        Returns:
            Dictionary with the official_scores list.
        """
        result = []
        for s in self.config.official_scores.values():
            if candidate_id is not None and s.candidate_id != candidate_id:
                continue
            if subject is not None and s.subject != subject:
                continue
            result.append(self._score_detail(s))
        result.sort(key=lambda x: x["taken_at"], reverse=True)
        return {"official_scores": result}

    @tool
    def get_credential_progress(self, candidate_id: str) -> dict:
        """Return per-subject pass status and next-step advice.

        Args:
            candidate_id: Candidate id.

        Returns:
            Dictionary with subjects, remaining subjects, status, and next steps.
        """
        try:
            self._candidate(candidate_id)
            subjects = []
            for subj in SUBJECT_ORDER:
                scores = self._scores_for_subject(candidate_id, subj)
                if scores:
                    latest = max(scores, key=lambda s: s.taken_at)
                    status = "passed" if latest.passed else "failed"
                    latest_score = latest.score
                else:
                    status = "not_taken"
                    latest_score = None
                subjects.append({"subject": subj, "status": status, "latest_official_score": latest_score})
            remaining = [s["subject"] for s in subjects if s["status"] != "passed"]
            credential_status = "credential_earned" if not remaining else "in_progress"
            next_steps = self._next_steps(candidate_id, subjects, remaining)
            return {
                "candidate_id": candidate_id,
                "subjects": subjects,
                "remaining_subjects": remaining,
                "credential_status": credential_status,
                "next_steps": next_steps,
            }
        except _Refusal as r:
            return self._error(r.code, r.message)

    @tool
    def get_testing_dashboard(self, date: Optional[str] = None) -> dict:
        """Provide a day/office summary for the center.

        Args:
            date: Office summary date YYYY-MM-DD; defaults to the current environment date.

        Returns:
            Dictionary with appointment, voucher, score, and pass-rate counts.
        """
        if date is None:
            date = self._today()
        counts = {"scheduled": 0, "checked_in": 0, "attended": 0, "no_show": 0, "cancelled": 0}
        for apt in self.config.appointments.values():
            if apt.scheduled_at[:10] == date:
                counts[apt.status] += 1
        issued = 0
        redeemed = 0
        expiring = 0
        cutoff_dt = datetime.fromisoformat(self.config.current_time) + timedelta(days=30)
        cutoff_30 = cutoff_dt.isoformat()
        for v in self.config.vouchers.values():
            eff = self._effective_voucher_status(v)
            if eff == "issued":
                issued += 1
            elif eff == "redeemed":
                redeemed += 1
            if eff == "issued" and v.expires_at is not None and v.expires_at <= cutoff_30:
                expiring += 1
        scores_cutoff = self._date_add_days(self._today(), -30)
        recent_scores = [s for s in self.config.official_scores.values() if s.taken_at[:10] >= scores_cutoff]
        pass_rate = {}
        for subj in SUBJECT_ORDER:
            subj_scores = [s for s in self.config.official_scores.values() if s.subject == subj]
            if subj_scores:
                pass_rate[subj] = round(sum(1 for s in subj_scores if s.passed) / len(subj_scores), 2)
            else:
                pass_rate[subj] = 0.0
        return {
            "date": date,
            "appointments_today": counts,
            "vouchers": {"issued": issued, "redeemed": redeemed, "expiring_in_30_days": expiring},
            "scores_last_30_days": len(recent_scores),
            "pass_rate_by_subject": pass_rate,
        }


TOOL_CLASS = LaurelCountyGEDTracking
