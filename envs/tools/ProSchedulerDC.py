"""ProSchedulerDC: Prometric CPA scheduling (DC metro) environment.

Faithful reproduction of Prometric's CPA scheduling surface scoped to the
Washington DC metro: locate CPA test centers, check FAR seat availability in
two-week windows, book and manage a FAR appointment with an NASBA NTS, apply
the official reschedule/cancel fee tiers, and poll slot-availability alerts in
the style of third-party watcher tools.
"""

import math
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Static reference data (deterministic, not part of the serialized state)
# ---------------------------------------------------------------------------

# Approximate planar coordinates (miles) used to compute deterministic distances.
_ZIP_COORDS = {
    "22201": (0.0, 0.0),
    "20006": (2.8, 3.0),
    "20814": (3.0, 4.2),
    "21046": (17.0, 13.5),
    "20785": (9.5, 8.0),
    "22031": (10.0, -10.5),
    "22046": (6.5, -7.1),
    "21224": (28.0, 24.5),
    "21286": (32.0, 31.5),
    "21244": (29.0, 25.3),
    "21236": (33.0, 35.0),
}

_CITY_COORDS = {
    "ARLINGTON, VA": (0.0, 0.0),
    "WASHINGTON, DC": (2.8, 3.0),
    "BETHESDA, MD": (3.0, 4.2),
    "COLUMBIA, MD": (17.0, 13.5),
    "LANDOVER, MD": (9.5, 8.0),
    "FAIRFAX, VA": (10.0, -10.5),
    "FALLS CHURCH, VA": (6.5, -7.1),
    "BALTIMORE, MD": (28.0, 24.5),
    "TOWSON, MD": (32.0, 31.5),
    "WINDSOR MILL, MD": (29.0, 25.3),
    "NOTTINGHAM, MD": (33.0, 35.0),
}

_HOLIDAYS = {"2025-07-04"}

# Initial FAR slot schedule: center -> date -> [(start_time, seats_total), ...]
_SLOT_SCHEDULE = {
    "8743": {
        "2025-07-09": [("08:00", 1), ("11:00", 1)],
        "2025-07-14": [("09:30", 1)],
        "2025-07-21": [("08:00", 1), ("09:30", 2), ("11:00", 1), ("14:00", 1)],
        "2025-07-23": [("08:00", 1), ("12:30", 2)],
        "2025-07-28": [("09:30", 1), ("15:30", 1)],
        "2025-07-30": [("08:00", 1), ("11:00", 1)],
        "2025-09-03": [("08:00", 1), ("09:30", 1)],
        "2025-09-10": [("12:30", 1)],
    },
    "8751": {
        "2025-07-10": [("09:30", 1)],
        "2025-07-22": [("08:00", 1), ("12:30", 2)],
        "2025-07-29": [("08:00", 1), ("12:30", 2)],
        "2025-08-05": [("09:30", 1)],
        "2025-08-07": [("08:00", 1), ("14:00", 1)],
        "2025-09-04": [("08:00", 1)],
    },
    "8758": {
        "2025-07-15": [("08:00", 1)],
        "2025-07-24": [("09:30", 1), ("14:00", 1)],
        "2025-07-25": [("08:00", 1), ("11:00", 1)],
        "2025-07-31": [("08:00", 1), ("12:30", 1)],
        "2025-08-08": [("09:30", 1)],
        "2025-09-11": [("09:30", 1)],
    },
    "8762": {
        "2025-07-09": [("08:00", 1), ("09:30", 1)],
        "2025-07-16": [("12:30", 1)],
        "2025-08-05": [("08:00", 1), ("09:30", 1)],
        "2025-08-12": [("11:00", 1)],
    },
    "8774": {
        "2025-07-09": [("08:00", 1), ("11:00", 1)],
        "2025-07-16": [("09:30", 1)],
        "2025-08-04": [("08:00", 1), ("11:00", 1)],
        "2025-08-11": [("09:30", 1)],
    },
    "8779": {
        "2025-07-10": [("08:00", 1)],
        "2025-07-17": [("14:00", 1)],
        "2025-08-06": [("09:30", 1)],
    },
    "8786": {
        "2025-07-26": [("08:00", 1), ("12:30", 1)],
        "2025-07-27": [("09:30", 1)],
        "2025-08-02": [("08:00", 1)],
        "2025-08-03": [("12:30", 1)],
        "2025-08-09": [("08:00", 1), ("11:00", 1)],
    },
    "8791": {
        "2025-07-26": [("08:00", 1)],
        "2025-07-27": [("12:30", 1)],
        "2025-08-02": [("09:30", 1)],
        "2025-08-09": [("08:00", 1)],
    },
    "8794": {
        "2025-07-15": [("09:30", 1)],
        "2025-08-05": [("08:00", 1)],
        "2025-08-13": [("09:30", 1)],
    },
    "8798": {
        "2025-08-04": [("08:00", 1), ("11:00", 1)],
        "2025-08-13": [("09:30", 1)],
    },
}

_CENTER_DATA = [
    {"site_code": "8743", "name": "Prometric – Washington, DC", "address": "1629 K St NW #950, Washington, DC 20006", "city": "Washington", "state": "DC", "zip": "20006", "phone": "(202) 331-3098", "hours": "Mon–Fri 7:30 AM–5:30 PM", "offers_cpa": True, "timezone": "America/New_York"},
    {"site_code": "8751", "name": "Prometric – Bethesda, MD", "address": "8120 Woodmont Ave Ste 510, Bethesda, MD 20814", "city": "Bethesda", "state": "MD", "zip": "20814", "phone": "(301) 718-9893", "hours": "Mon–Fri 7:30 AM–5:30 PM", "offers_cpa": True, "timezone": "America/New_York"},
    {"site_code": "8758", "name": "Prometric – Columbia, MD", "address": "6304 Woodside Ct #112, Columbia, MD 21046", "city": "Columbia", "state": "MD", "zip": "21046", "phone": "(410) 290-7787", "hours": "Mon–Fri 7:30 AM–5:30 PM", "offers_cpa": True, "timezone": "America/New_York"},
    {"site_code": "8762", "name": "Prometric – Landover, MD", "address": "4301 Garden City Dr, Landover, MD 20785", "city": "Landover", "state": "MD", "zip": "20785", "phone": "(301) 459-2310", "hours": "Mon–Fri 7:30 AM–5:30 PM", "offers_cpa": True, "timezone": "America/New_York"},
    {"site_code": "8774", "name": "Prometric – Fairfax, VA", "address": "2810 Old Lee Hwy Ste 100, Fairfax, VA 22031", "city": "Fairfax", "state": "VA", "zip": "22031", "phone": "", "hours": "Mon–Fri 7:30 AM–5:30 PM", "offers_cpa": True, "timezone": "America/New_York"},
    {"site_code": "8779", "name": "Prometric – Falls Church, VA", "address": "800 W Broad St STE 450, Falls Church, VA 22046", "city": "Falls Church", "state": "VA", "zip": "22046", "phone": "(703) 204-9060", "hours": "Mon–Fri 7:30 AM–5:30 PM", "offers_cpa": True, "timezone": "America/New_York"},
    {"site_code": "8786", "name": "Prometric – Baltimore, MD", "address": "1 N Haven St Unit Basement 3, Baltimore, MD 21224", "city": "Baltimore", "state": "MD", "zip": "21224", "phone": "(443) 449-5011", "hours": "Sat–Sun 7:30 AM–5:30 PM", "offers_cpa": True, "timezone": "America/New_York"},
    {"site_code": "8791", "name": "Prometric – Towson, MD", "address": "8601 Lasalle Rd #106, Towson, MD 21286", "city": "Towson", "state": "MD", "zip": "21286", "phone": "(410) 339-7777", "hours": "Sat–Sun 7:30 AM–5:30 PM", "offers_cpa": True, "timezone": "America/New_York"},
    {"site_code": "8794", "name": "Prometric – Windsor Mill, MD", "address": "2505 Lord Baltimore Dr, Windsor Mill, MD 21244", "city": "Windsor Mill", "state": "MD", "zip": "21244", "phone": "(410) 281-2033", "hours": "Mon–Fri 7:30 AM–5:30 PM", "offers_cpa": True, "timezone": "America/New_York"},
    {"site_code": "8798", "name": "Prometric – Nottingham, MD", "address": "7941 Corporate Dr, Nottingham, MD 21236", "city": "Nottingham", "state": "MD", "zip": "21236", "phone": "(800) 805-9128", "hours": "Mon–Fri 7:30 AM–5:30 PM", "offers_cpa": True, "timezone": "America/New_York"},
]

_CONFIRMATION_BASE = 8885000000902620


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        return 31
    return (date(year, month + 1, 1) - date(year, month, 1)).days


# ---------------------------------------------------------------------------
# Database Schema (Pydantic v2 models)
# ---------------------------------------------------------------------------


class Candidate(BaseModel):
    """The test taker whose identity verifies the NTS and owns appointments and alerts."""

    candidate_id: str = Field(..., description="Internal id, e.g. C-1001.")
    first_name: str = Field(..., description="First name, e.g. Fernando.")
    last_name: str = Field(..., description="Last name, e.g. Alvarez; verified by its first four characters.")
    email: str = Field(..., description="Valid email receiving confirmations and notifications.")
    home_zip: str = Field(..., pattern=r"^\d{5}$", description="Five-digit home ZIP.")
    home_city: str = Field(..., description="Home city, e.g. Arlington.")
    home_state: str = Field(..., description="Home state, e.g. VA.")


class Nts(BaseModel):
    """The NASBA Notice to Schedule that authorizes one exam testing event."""

    nts_id: str = Field(..., description="Eligibility ID, e.g. a3XUd000000JhinMAC.")
    candidate_id: str = Field(..., description="Owner candidate id.")
    exam_section: str = Field(..., description="One CPA section, e.g. FAR.")
    jurisdiction: str = Field(..., description="Issuing jurisdiction, e.g. DC.")
    issue_date: str = Field(..., description="ISO date the NTS was issued.")
    expiration_date: str = Field(..., description="ISO date after which the NTS cannot be used.")
    region: str = Field(default="domestic", description="domestic or international.")
    status: str = Field(default="issued", description="issued, used, or expired.")


class ExamSection(BaseModel):
    """Reference for a CPA exam section."""

    code: str = Field(..., description="FAR, AUD, REG, BAR, ISC, or TCP.")
    name: str = Field(..., description="Full section name.")
    type: str = Field(..., description="Core or Discipline.")
    duration_minutes: int = Field(..., ge=0, description="Duration in minutes (each section is 240).")


class TestCenter(BaseModel):
    """A Prometric testing center in the DC metro area."""

    site_code: str = Field(..., description="Four-digit Prometric site code, e.g. 8751.")
    name: str = Field(..., description="Center display name.")
    address: str = Field(..., description="Street address.")
    city: str = Field(..., description="City, e.g. Bethesda.")
    state: str = Field(..., description="State, e.g. MD.")
    zip: str = Field(..., pattern=r"^\d{5}$", description="Five-digit ZIP.")
    phone: str = Field(default="", description="Center phone where available.")
    hours: str = Field(..., description="Operating hours.")
    offers_cpa: bool = Field(default=True, description="Whether the center offers the Uniform CPA Examination.")
    timezone: str = Field(default="America/New_York", description="Center timezone.")


class AppointmentSlot(BaseModel):
    """Capacity unit: a center, exam section, date, and start time with limited seats."""

    slot_id: str = Field(..., description="Unique internal slot id.")
    test_center_id: str = Field(..., description="site_code of the owning TestCenter.")
    exam_section: str = Field(..., description="CPA section offered in this block.")
    date: str = Field(..., description="ISO slot date.")
    start_time: str = Field(..., description="Local start time, e.g. 08:00, 09:30, 11:00, 12:30, 14:00, 15:30.")
    seats_total: int = Field(..., ge=0, description="Total seats in the block.")
    seats_available: int = Field(..., ge=0, description="Remaining open seats; booking decrements, cancellation increments.")
    status: str = Field(default="open", description="open, held, or closed.")


class Appointment(BaseModel):
    """A booked exam appointment identified by a 16-digit confirmation number."""

    appointment_id: str = Field(..., description="Internal unique id, e.g. APPT-1.")
    confirmation_number: str = Field(..., pattern=r"^\d{16}$", description="Exactly 16 digits, e.g. 8885000000902620.")
    nts_id: str = Field(..., description="NTS consumed by this appointment.")
    candidate_id: str = Field(..., description="Owner candidate id.")
    test_center_id: str = Field(..., description="site_code of the test center.")
    exam_section: str = Field(..., description="Section, must match the NTS section.")
    appointment_datetime: str = Field(..., description="ISO datetime with timezone, at least five days after booking.")
    status: str = Field(default="scheduled", description="scheduled, rescheduled, cancelled, completed, or no_show.")
    created_at: str = Field(..., description="ISO creation timestamp.")
    updated_at: str = Field(..., description="ISO last-modification timestamp.")


class RescheduleQuote(BaseModel):
    """A short-lived fee quote for moving an appointment before payment is committed."""

    quote_id: str = Field(..., description="Unique quote id, e.g. Q-9001.")
    appointment_id: str = Field(..., description="The existing appointment being moved.")
    proposed_datetime: str = Field(..., description="Target appointment datetime.")
    fee_amount: float = Field(..., ge=0, description="Dollar amount: 0, 35.00, or 83.76 depending on fee tier.")
    fee_tier: str = Field(..., description="free, standard, full_seat, or not_allowed.")
    valid_until: str = Field(..., description="Timestamp after which the quote cannot be applied.")


class AvailabilityAlert(BaseModel):
    """A user-configured watcher over a set of centers and a two-week date window."""

    alert_id: str = Field(..., description="Unique alert id, e.g. AL-77.")
    candidate_id: str = Field(..., description="Owner candidate id.")
    test_center_ids: List[str] = Field(default_factory=list, description="List of center site_codes to watch.")
    exam_section: str = Field(..., description="Section watched, e.g. FAR.")
    window_start: str = Field(..., description="ISO start of the watched date window.")
    window_end: str = Field(..., description="ISO end of the watched date window; span must be 14 days or fewer.")
    status: str = Field(default="active", description="active, paused, triggered, or expired.")
    last_checked_at: str = Field(..., description="ISO timestamp of the most recent poll.")
    created_at: str = Field(..., description="ISO creation timestamp.")


class AlertNotification(BaseModel):
    """The delivered alert for a newly open matching slot."""

    notification_id: str = Field(..., description="Unique notification id, e.g. N-5001.")
    alert_id: str = Field(..., description="Parent AvailabilityAlert.")
    slot: Dict[str, str] = Field(default_factory=dict, description="Matched slot summary: site_code, city, state, date, start_time.")
    message: str = Field(..., description="Human-readable alert message.")
    created_at: str = Field(..., description="ISO creation timestamp.")


class TestCenterClosure(BaseModel):
    """A closure span that suppresses center availability and can cancel appointments inside the span."""

    closure_id: str = Field(..., description="Unique closure id.")
    test_center_id: str = Field(..., description="site_code of the closed center.")
    start_date: str = Field(..., description="ISO closure start date.")
    end_date: str = Field(..., description="ISO closure end date.")
    reason: str = Field(..., description="Closure reason, e.g. Weather or Facility issue.")


# ---------------------------------------------------------------------------
# Default-state factories (deterministic)
# ---------------------------------------------------------------------------


def _default_candidates() -> Dict[str, Candidate]:
    return {
        "C-1001": Candidate(
            candidate_id="C-1001",
            first_name="Fernando",
            last_name="Alvarez",
            email="fernando.alvarez@example.com",
            home_zip="22201",
            home_city="Arlington",
            home_state="VA",
        )
    }


def _default_nts() -> Dict[str, Nts]:
    return {
        "a3XUd000000JhinMAC": Nts(
            nts_id="a3XUd000000JhinMAC",
            candidate_id="C-1001",
            exam_section="FAR",
            jurisdiction="DC",
            issue_date="2025-06-15",
            expiration_date="2025-12-15",
            region="domestic",
            status="issued",
        )
    }


def _default_exam_sections() -> Dict[str, ExamSection]:
    data = [
        ("FAR", "Financial Accounting and Reporting", "Core"),
        ("AUD", "Auditing and Attestation", "Core"),
        ("REG", "Regulation", "Core"),
        ("BAR", "Business Analysis and Reporting", "Discipline"),
        ("ISC", "Information Systems and Controls", "Discipline"),
        ("TCP", "Tax Compliance and Planning", "Discipline"),
    ]
    return {code: ExamSection(code=code, name=name, type=typ, duration_minutes=240) for code, name, typ in data}


def _default_test_centers() -> Dict[str, TestCenter]:
    return {c["site_code"]: TestCenter(**c) for c in _CENTER_DATA}


def _default_slots() -> List[AppointmentSlot]:
    slots: List[AppointmentSlot] = []
    for site, schedule in _SLOT_SCHEDULE.items():
        for day, times in schedule.items():
            for start_time, seats in times:
                slots.append(
                    AppointmentSlot(
                        slot_id=f"SLOT-{site}-FAR-{day}-{start_time}",
                        test_center_id=site,
                        exam_section="FAR",
                        date=day,
                        start_time=start_time,
                        seats_total=seats,
                        seats_available=seats,
                        status="open",
                    )
                )
    return slots


def _default_closures() -> List[TestCenterClosure]:
    return [
        TestCenterClosure(
            closure_id="CL-1",
            test_center_id="8762",
            start_date="2025-07-28",
            end_date="2025-07-29",
            reason="Facility issue",
        )
    ]


class ProSchedulerScenario(BaseModel):
    """Top-level scenario model holding the complete ProSchedulerDC state."""

    current_time: str = Field(default="2025-07-02T13:00:00-04:00", description="Simulated current time (ISO 8601, America/New_York).")
    candidates: Dict[str, Candidate] = Field(default_factory=_default_candidates, description="Candidates keyed by candidate_id.")
    nts_records: Dict[str, Nts] = Field(default_factory=_default_nts, description="NTS records keyed by nts_id.")
    exam_sections: Dict[str, ExamSection] = Field(default_factory=_default_exam_sections, description="CPA section catalog keyed by code.")
    test_centers: Dict[str, TestCenter] = Field(default_factory=_default_test_centers, description="Test centers keyed by site_code.")
    appointment_slots: List[AppointmentSlot] = Field(default_factory=_default_slots, description="Appointment slots (capacity).")
    appointments: Dict[str, Appointment] = Field(default_factory=dict, description="Appointments keyed by appointment_id.")
    reschedule_quotes: Dict[str, RescheduleQuote] = Field(default_factory=dict, description="Reschedule quotes keyed by quote_id.")
    availability_alerts: Dict[str, AvailabilityAlert] = Field(default_factory=dict, description="Availability alerts keyed by alert_id.")
    alert_notifications: List[AlertNotification] = Field(default_factory=list, description="Alert notifications.")
    test_center_closures: List[TestCenterClosure] = Field(default_factory=_default_closures, description="Test center closures.")
    appointment_counter: int = Field(default=0, ge=0, description="Counter for appointment ids.")
    quote_counter: int = Field(default=0, ge=0, description="Counter for quote ids.")
    alert_counter: int = Field(default=77, ge=0, description="Counter for alert ids.")
    notification_counter: int = Field(default=5001, ge=0, description="Counter for notification ids.")
    confirmation_counter: int = Field(default=0, ge=0, description="Counter for 16-digit confirmation numbers.")
    closure_counter: int = Field(default=2, ge=0, description="Counter for closure ids (CL-1 is seeded).")


DATABASE_SCHEMA = [
    Candidate,
    Nts,
    ExamSection,
    TestCenter,
    AppointmentSlot,
    Appointment,
    RescheduleQuote,
    AvailabilityAlert,
    AlertNotification,
    TestCenterClosure,
    ProSchedulerScenario,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------


class ProSchedulerDC:
    """ProSchedulerDC: Prometric CPA scheduling (DC metro) environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = ProSchedulerScenario(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _error(code: str, message: str) -> dict:
        return {"error": code, "message": message}

    def _parse_date(self, value: Optional[str]):
        if value is None:
            return None
        try:
            return date.fromisoformat(value)
        except Exception:
            return None

    def _parse_datetime(self, value: Optional[str]):
        if value is None:
            return None
        try:
            return datetime.fromisoformat(value)
        except Exception:
            return None

    def _today(self) -> date:
        return date.fromisoformat(self.config.current_time[:10])

    def _now(self) -> str:
        return self.config.current_time

    def _add_minutes(self, iso_str: str, minutes: int) -> str:
        return (datetime.fromisoformat(iso_str) + timedelta(minutes=minutes)).isoformat()

    def _add_months(self, d: date, months: int) -> date:
        month_index = d.year * 12 + (d.month - 1) + months
        year = month_index // 12
        month = month_index % 12 + 1
        day = min(d.day, _days_in_month(year, month))
        return date(year, month, day)

    def _lookahead_end(self) -> date:
        return self._add_months(self._today(), 6)

    def _make_datetime(self, d: date, start_time: str) -> str:
        hh, mm = start_time.split(":")
        return datetime(d.year, d.month, d.day, int(hh), int(mm), 0, tzinfo=timezone(timedelta(hours=-4))).isoformat()

    def _name_matches(self, candidate: Optional[Candidate], last_name_prefix: Optional[str]) -> bool:
        if candidate is None:
            return False
        expected = (candidate.last_name or "")[:4].lower()
        provided = (last_name_prefix or "").strip().lower()
        return provided == expected

    def _effective_nts_status(self, nts: Nts) -> str:
        if nts.status == "used":
            return "used"
        if nts.status == "expired":
            return "expired"
        expiry = self._parse_date(nts.expiration_date)
        if expiry is not None and self._today() > expiry:
            return "expired"
        return "issued"

    def _anchor_coords(self, zip_str: Optional[str], city: Optional[str], state: Optional[str]):
        if zip_str:
            coords = _ZIP_COORDS.get(zip_str.strip())
            if coords:
                return coords
        if city and state:
            key = f"{city.strip().upper()}, {state.strip().upper()}"
            if key in _CITY_COORDS:
                return _CITY_COORDS[key]
        return _ZIP_COORDS.get("22201", (0.0, 0.0))

    def _location_label(self, zip_str: Optional[str], city: Optional[str], state: Optional[str]) -> str:
        if zip_str:
            return zip_str.strip()
        if city and state:
            return f"{city.strip()}, {state.strip()}"
        return "22201"

    def _distance_from_anchor(self, anchor, center_zip: str) -> float:
        cx, cy = _ZIP_COORDS.get(center_zip, (0.0, 0.0))
        ax, ay = anchor
        return math.sqrt((cx - ax) ** 2 + (cy - ay) ** 2)

    def _center_dict(self, center: TestCenter) -> dict:
        return {
            "site_code": center.site_code,
            "name": center.name,
            "address": center.address,
            "city": center.city,
            "state": center.state,
            "zip": center.zip,
            "phone": center.phone,
            "hours": center.hours,
            "offers_cpa": center.offers_cpa,
            "timezone": center.timezone,
        }

    def _center_closed_on(self, site: str, d: date) -> bool:
        ds = d.isoformat()
        for c in self.config.test_center_closures:
            if c.test_center_id == site and c.start_date <= ds <= c.end_date:
                return True
        return False

    def _center_fully_closed_in_window(self, site: str, start_str: str, end_str: str) -> bool:
        start = self._parse_date(start_str)
        end = self._parse_date(end_str)
        if start is None or end is None:
            return True
        d = start
        while d <= end:
            if not self._center_closed_on(site, d):
                return False
            d += timedelta(days=1)
        return True

    def _center_operates_weekday(self, site: str) -> bool:
        for s in self.config.appointment_slots:
            if s.test_center_id == site:
                d = self._parse_date(s.date)
                if d is not None and d.weekday() < 5:
                    return True
        return False

    def _center_operates_weekend(self, site: str) -> bool:
        for s in self.config.appointment_slots:
            if s.test_center_id == site:
                d = self._parse_date(s.date)
                if d is not None and d.weekday() >= 5:
                    return True
        return False

    def _center_offers_section(self, site: str, section: str) -> bool:
        for s in self.config.appointment_slots:
            if s.test_center_id == site and s.exam_section == section:
                return True
        return False

    def _find_slot(self, site: str, section: str, date_str: str, start_time: str) -> Optional[AppointmentSlot]:
        sid = f"SLOT-{site}-{section}-{date_str}-{start_time}"
        for s in self.config.appointment_slots:
            if s.slot_id == sid:
                return s
        return None

    def _open_slots_for(self, site: str, section: str, d: date) -> List[AppointmentSlot]:
        if self._center_closed_on(site, d):
            return []
        ds = d.isoformat()
        return [
            s for s in self.config.appointment_slots
            if s.test_center_id == site and s.exam_section == section and s.date == ds
            and s.status == "open" and s.seats_available > 0
        ]

    def _available_dates_in_window(self, site: str, section: str, start: date, end: date) -> List[str]:
        result: List[str] = []
        d = start
        while d <= end:
            if self._open_slots_for(site, section, d):
                result.append(d.isoformat())
            d += timedelta(days=1)
        return result

    def _has_late_july_availability(self, site: str, section: str) -> bool:
        return bool(self._available_dates_in_window(site, section, date(2025, 7, 21), date(2025, 7, 31)))

    def _consume_slot(self, slot: AppointmentSlot) -> None:
        slot.seats_available -= 1
        if slot.seats_available <= 0:
            slot.status = "closed"

    def _release_slot(self, slot: AppointmentSlot) -> None:
        slot.seats_available += 1
        if slot.status == "closed" and slot.seats_available > 0:
            slot.status = "open"

    def _next_confirmation(self) -> str:
        num = _CONFIRMATION_BASE + self.config.confirmation_counter
        self.config.confirmation_counter += 1
        return str(num)

    def _create_appointment(self, nts: Nts, center: TestCenter, d: date, start_time: str, status: str) -> Appointment:
        self.config.appointment_counter += 1
        appt_id = f"APPT-{self.config.appointment_counter}"
        conf = self._next_confirmation()
        now = self._now()
        appt = Appointment(
            appointment_id=appt_id,
            confirmation_number=conf,
            nts_id=nts.nts_id,
            candidate_id=nts.candidate_id,
            test_center_id=center.site_code,
            exam_section=nts.exam_section,
            appointment_datetime=self._make_datetime(d, start_time),
            status=status,
            created_at=now,
            updated_at=now,
        )
        self.config.appointments[appt_id] = appt
        return appt

    def _find_appointment_by_confirmation(self, confirmation_number: str) -> Optional[Appointment]:
        for appt in self.config.appointments.values():
            if appt.confirmation_number == confirmation_number:
                return appt
        return None

    def _fee_tier_for(self, appointment_datetime: str):
        appt_dt = datetime.fromisoformat(appointment_datetime)
        now_dt = datetime.fromisoformat(self.config.current_time)
        if appt_dt <= now_dt:
            return "not_allowed", 0.0
        delta = appt_dt - now_dt
        hours = delta.total_seconds() / 3600.0
        if hours < 24:
            return "not_allowed", 0.0
        days = delta.days
        if days >= 61:
            return "free", 0.0
        if days >= 5:
            return "standard", 35.00
        return "full_seat", 83.76

    def _alert_dict(self, alert: AvailabilityAlert) -> dict:
        return {
            "alert_id": alert.alert_id,
            "candidate_id": alert.candidate_id,
            "test_center_ids": list(alert.test_center_ids),
            "exam_section": alert.exam_section,
            "window": {"start": alert.window_start, "end": alert.window_end},
            "status": alert.status,
            "last_checked_at": alert.last_checked_at,
            "created_at": alert.created_at,
        }

    def _notification_dict(self, n: AlertNotification) -> dict:
        return {
            "notification_id": n.notification_id,
            "alert_id": n.alert_id,
            "slot": dict(n.slot),
            "message": n.message,
            "created_at": n.created_at,
        }

    def _has_notification_for_slot(self, alert_id: str, site: str, date_str: str, start_time: str) -> bool:
        key = f"{site}|{date_str}|{start_time}"
        for n in self.config.alert_notifications:
            if n.alert_id != alert_id:
                continue
            nkey = f"{n.slot.get('site_code')}|{n.slot.get('date')}|{n.slot.get('start_time')}"
            if nkey == key:
                return True
        return False

    def _matching_slots_for_alert(self, alert: AvailabilityAlert) -> List[AppointmentSlot]:
        start = self._parse_date(alert.window_start)
        end = self._parse_date(alert.window_end)
        if start is None or end is None:
            return []
        matching: List[AppointmentSlot] = []
        for code in alert.test_center_ids:
            center = self.config.test_centers.get(code)
            if center is None or not center.offers_cpa:
                continue
            if self._center_fully_closed_in_window(code, alert.window_start, alert.window_end):
                continue
            d = start
            while d <= end:
                if not self._center_closed_on(code, d):
                    for s in self._open_slots_for(code, alert.exam_section, d):
                        matching.append(s)
                d += timedelta(days=1)
        return matching

    def _all_centers_fully_closed(self, alert: AvailabilityAlert) -> bool:
        if not alert.test_center_ids:
            return False
        for code in alert.test_center_ids:
            if not self._center_fully_closed_in_window(code, alert.window_start, alert.window_end):
                return False
        return True

    def _refund_text_for(self, tier: str) -> str:
        """Return the NASBA refund text for a candidate-initiated cancellation tier."""
        return {
            "free": "No fee. Cancellation at least 61 days before the appointment (NASBA).",
            "standard": "Cancellation fee of $35.00 applies (5–60 days before the appointment, NASBA).",
            "full_seat": "Full Prometric seat fee of $83.76 applies (2–4 days before the appointment, NASBA).",
        }.get(tier, "No fee.")

    def _appointment_date(self, appt: Appointment) -> Optional[date]:
        """Return the calendar date of an appointment datetime, or None if malformed."""
        return self._parse_date(appt.appointment_datetime[:10])

    def _next_closure_id(self) -> str:
        """Generate the next unused deterministic closure id."""
        existing = {c.closure_id for c in self.config.test_center_closures}
        while True:
            candidate = f"CL-{self.config.closure_counter}"
            self.config.closure_counter += 1
            if candidate not in existing:
                return candidate

    def _cancel_appointment_for_closure(self, appt: Appointment) -> dict:
        """Cancel a scheduled appointment that falls inside a test center closure.

        Prometric releases the appointment's slot, marks it cancelled, stamps the
        updated_at timestamp, and records a full-refund policy. The cancellation is
        observable through get_appointment.
        """
        d = self._appointment_date(appt)
        old_slot = None
        if d is not None:
            old_slot = self._find_slot(appt.test_center_id, appt.exam_section, d.isoformat(), appt.appointment_datetime[11:16])
        if old_slot is not None:
            self._release_slot(old_slot)
        appt.status = "cancelled"
        appt.updated_at = self._now()
        return {
            "appointment_id": appt.appointment_id,
            "confirmation_number": appt.confirmation_number,
            "appointment_datetime": appt.appointment_datetime,
            "status": appt.status,
            "refund_policy": "Full refund: appointment cancelled by Prometric due to a test center closure.",
        }

    def _apply_closure_cancellations(self, site_code: str, start_date: str, end_date: str) -> List[dict]:
        """Cancel every scheduled appointment at a center inside a closure span."""
        start = self._parse_date(start_date)
        end = self._parse_date(end_date)
        if start is None or end is None:
            return []
        cancelled = []
        for appt_id in sorted(self.config.appointments.keys()):
            appt = self.config.appointments[appt_id]
            if appt.test_center_id != site_code or appt.status != "scheduled":
                continue
            d = self._appointment_date(appt)
            if d is None or not (start <= d <= end):
                continue
            cancelled.append(self._cancel_appointment_for_closure(appt))
        return cancelled

    # ------------------------------------------------------------------
    # UC1 — Browse availability
    # ------------------------------------------------------------------

    @tool
    def search_test_centers(self, zip: str = "22201", city: str = None, state: str = None, radius_miles: int = 50, exam_section: str = "FAR") -> dict:
        """Locate CPA-offering Prometric centers near an address or ZIP.

        Args:
            zip: Center ZIP used as the distance anchor (default 22201).
            city: Optional city used as the anchor when ZIP is absent.
            state: Optional state used as the anchor when ZIP is absent.
            radius_miles: Search radius in miles (default 50).
            exam_section: CPA section the center must offer (default FAR).

        Returns:
            Dictionary with the matching centers ordered by distance.
        """
        anchor = self._anchor_coords(zip, city, state)
        location_label = self._location_label(zip, city, state)
        centers = []
        for code in sorted(self.config.test_centers.keys()):
            center = self.config.test_centers[code]
            if not center.offers_cpa:
                continue
            if not self._center_offers_section(code, exam_section):
                continue
            dist = self._distance_from_anchor(anchor, center.zip)
            if dist > radius_miles:
                continue
            item = self._center_dict(center)
            item["distance_miles"] = round(dist, 1)
            item["has_late_july_availability"] = self._has_late_july_availability(code, exam_section)
            centers.append(item)
        centers.sort(key=lambda c: (c["distance_miles"], c["site_code"]))
        if not centers:
            return self._error("NO_CENTERS", f"No CPA-offering test centers found within {radius_miles} miles of {location_label}.")
        return {"centers": centers}

    @tool
    def get_test_center_details(self, site_code: str) -> dict:
        """Return full center information plus active closures for a site_code.

        Args:
            site_code: Center site_code from search_test_centers.

        Returns:
            Dictionary with the center and its not-yet-ended closures.
        """
        center = self.config.test_centers.get(site_code)
        if center is None:
            return self._error("UNKNOWN_SITE", "Test center not found.")
        today = self._today()
        closures = []
        for c in self.config.test_center_closures:
            if c.test_center_id == site_code and self._parse_date(c.end_date) is not None and self._parse_date(c.end_date) >= today:
                closures.append({
                    "closure_id": c.closure_id,
                    "test_center_id": c.test_center_id,
                    "start_date": c.start_date,
                    "end_date": c.end_date,
                    "reason": c.reason,
                })
        closures.sort(key=lambda c: c["start_date"])
        return {"center": self._center_dict(center), "closures": closures}

    @tool
    def check_seat_availability(self, program: str = "Uniform CPA Examination", exam_section: str = "FAR", center_site_codes: list = None, start_date: str = None, end_date: str = None) -> dict:
        """Browse open appointment dates across centers in a two-week window.

        Args:
            program: Program dropdown value (must be Uniform CPA Examination).
            exam_section: Section to check (default FAR).
            center_site_codes: Centers to check, from search_test_centers.
            start_date: ISO window start.
            end_date: ISO window end; span must be at most 14 days.

        Returns:
            Dictionary with per-center available dates in the window.
        """
        if program != "Uniform CPA Examination":
            return self._error("UNKNOWN_PROGRAM", "Unknown program. Please select the Uniform CPA Examination.")
        if center_site_codes is None:
            return self._error("INVALID_REQUEST", "At least one center site code is required.")
        start = self._parse_date(start_date)
        end = self._parse_date(end_date)
        if start is None or end is None or end < start:
            return self._error("INVALID_WINDOW", "Please search for appointment dates in two-week intervals.")
        if (end - start).days > 13:
            return self._error("INVALID_WINDOW", "Please search for appointment dates in two-week intervals.")
        if end > self._lookahead_end():
            return self._error("INVALID_WINDOW", "Appointments are available up to six months in advance.")
        results = []
        for code in center_site_codes:
            center = self.config.test_centers.get(code)
            if center is None or not center.offers_cpa:
                continue
            available = self._available_dates_in_window(code, exam_section, start, end)
            results.append({"site_code": code, "city": center.city, "state": center.state, "available_dates": available})
        return {
            "program": program,
            "exam_section": exam_section,
            "window": {"start": start.isoformat(), "end": end.isoformat()},
            "results": results,
        }

    @tool
    def get_center_calendar(self, site_code: str, exam_section: str, month: int, year: int) -> dict:
        """Return a month/year availability calendar for a center and section.

        Args:
            site_code: Center site_code.
            exam_section: Section to show, e.g. FAR.
            month: Calendar month 1-12.
            year: Calendar year.

        Returns:
            Dictionary with available_dates and closed_dates for the month.
        """
        center = self.config.test_centers.get(site_code)
        if center is None:
            return self._error("UNKNOWN_SITE", "Test center not found.")
        if not center.offers_cpa:
            return self._error("CPA_NOT_OFFERED", "This test center does not offer the Uniform CPA Examination.")
        if not (1 <= month <= 12) or not (2000 <= year <= 2100):
            return self._error("INVALID_REQUEST", "Invalid month or year.")
        operates_weekday = self._center_operates_weekday(site_code)
        operates_weekend = self._center_operates_weekend(site_code)
        available = []
        closed = []
        dim = _days_in_month(year, month)
        for day in range(1, dim + 1):
            d = date(year, month, day)
            is_weekend = d.weekday() >= 5
            is_holiday = d.isoformat() in _HOLIDAYS
            in_closure = self._center_closed_on(site_code, d)
            if in_closure or is_holiday or (is_weekend and not operates_weekend) or (not is_weekend and not operates_weekday):
                closed.append(d.isoformat())
            elif self._open_slots_for(site_code, exam_section, d):
                available.append(d.isoformat())
        return {"site_code": site_code, "month": month, "year": year, "available_dates": available, "closed_dates": closed}

    @tool
    def get_time_slots(self, site_code: str, exam_section: str, date: str) -> dict:
        """Return start times and remaining seats for a center, section, and date.

        Args:
            site_code: Center site_code.
            exam_section: Section, e.g. FAR.
            date: ISO date to inspect.

        Returns:
            Dictionary with the available start times and seat counts.
        """
        center = self.config.test_centers.get(site_code)
        if center is None:
            return self._error("UNKNOWN_SITE", "Test center not found.")
        if not center.offers_cpa:
            return self._error("CPA_NOT_OFFERED", "This test center does not offer the Uniform CPA Examination.")
        d = self._parse_date(date)
        if d is None:
            return self._error("DATE_NOT_AVAILABLE", "No appointment times are available for the selected date.")
        if d < self._today() + timedelta(days=5):
            return self._error("DATE_NOT_AVAILABLE", "No appointment times are available for the selected date.")
        if d > self._lookahead_end():
            return self._error("DATE_NOT_AVAILABLE", "No appointment times are available for the selected date.")
        slots = self._open_slots_for(site_code, exam_section, d)
        if not slots:
            return self._error("DATE_NOT_AVAILABLE", "No appointment times are available for the selected date.")
        slots.sort(key=lambda s: s.start_time)
        return {
            "site_code": site_code,
            "exam_section": exam_section,
            "date": d.isoformat(),
            "slots": [{"start_time": s.start_time, "seats_available": s.seats_available} for s in slots],
        }

    # ------------------------------------------------------------------
    # UC2 — Book the FAR appointment
    # ------------------------------------------------------------------

    @tool
    def verify_nts(self, eligibility_id: str, last_name_prefix: str) -> dict:
        """Verify the NASBA eligibility ID and the first four characters of the last name.

        Args:
            eligibility_id: NTS id from the candidate's NASBA Notice to Schedule.
            last_name_prefix: First four characters of the candidate's last name, case-insensitive.

        Returns:
            Dictionary with the eligibility information shown before scheduling.
        """
        nts = self.config.nts_records.get(eligibility_id)
        if nts is None:
            return self._error("NTS_NOT_FOUND", "Eligibility ID not found.")
        candidate = self.config.candidates.get(nts.candidate_id)
        if not self._name_matches(candidate, last_name_prefix):
            return self._error("NAME_MISMATCH", "The eligibility ID and last name do not match our records.")
        nts_status = self._effective_nts_status(nts)
        if nts_status == "used":
            return self._error("NTS_USED", "This NTS has already been used for an appointment.")
        if nts_status == "expired":
            return self._error("NTS_EXPIRED", "This NTS has expired.")
        section = self.config.exam_sections.get(nts.exam_section)
        return {
            "candidate_name": f"{candidate.first_name} {candidate.last_name}",
            "exam_section": nts.exam_section,
            "exam_section_name": section.name if section else nts.exam_section,
            "eligibility_window": {"start": nts.issue_date, "end": nts.expiration_date},
            "region": nts.region,
            "nts_status": nts_status,
        }

    @tool
    def book_appointment(self, eligibility_id: str, last_name_prefix: str, site_code: str, date: str, start_time: str) -> dict:
        """Book a FAR appointment and return a 16-digit confirmation number.

        Args:
            eligibility_id: NTS id verified before booking.
            last_name_prefix: First four characters of last name for verification.
            site_code: Center from search_test_centers.
            date: Slot date from availability tools.
            start_time: Slot start time from get_time_slots.

        Returns:
            Dictionary with the confirmation number, appointment, receipt, and email address.
        """
        nts = self.config.nts_records.get(eligibility_id)
        if nts is None:
            return self._error("NTS_NOT_FOUND", "Eligibility ID not found.")
        candidate = self.config.candidates.get(nts.candidate_id)
        if not self._name_matches(candidate, last_name_prefix):
            return self._error("NAME_MISMATCH", "The eligibility ID and last name do not match our records.")
        nts_status = self._effective_nts_status(nts)
        if nts_status == "used":
            return self._error("DUPLICATE", "This NTS has already been used to book an appointment.")
        if nts_status == "expired":
            return self._error("NTS_EXPIRED", "This NTS has expired.")
        d = self._parse_date(date)
        if d is None:
            return self._error("INVALID_REQUEST", "Invalid appointment date.")
        center = self.config.test_centers.get(site_code)
        if center is None:
            return self._error("UNKNOWN_SITE", "Test center not found.")
        if not center.offers_cpa:
            return self._error("CPA_NOT_OFFERED", "This test center does not offer the Uniform CPA Examination.")
        issue = self._parse_date(nts.issue_date)
        expiry = self._parse_date(nts.expiration_date)
        if issue is None or expiry is None or not (issue <= d <= expiry):
            return self._error("ELIGIBILITY_WINDOW", "The selected date is outside your NTS eligibility window.")
        if d < self._today() + timedelta(days=5):
            return self._error("TOO_LATE", "Appointments must be scheduled at least five days in advance.")
        if d > self._lookahead_end():
            return self._error("INVALID_REQUEST", "Appointments are available up to six months in advance.")
        if self._center_closed_on(site_code, d):
            return self._error("CENTER_CLOSED", "This test center is closed on the selected date.")
        slot = self._find_slot(site_code, nts.exam_section, d.isoformat(), start_time)
        if slot is None or slot.status != "open" or slot.seats_available <= 0:
            return self._error("SLOT_TAKEN", "The seat you selected is no longer available. Seating is on a first-come, first-served basis; please select another time or use the Seat Availability Tool.")
        if slot.exam_section != nts.exam_section:
            return self._error("EXAM_MISMATCH", "The selected slot does not match your exam section.")
        # Commit: consume the seat, mark the NTS used, create the appointment.
        self._consume_slot(slot)
        nts.status = "used"
        appt = self._create_appointment(nts=nts, center=center, d=d, start_time=start_time, status="scheduled")
        return {
            "confirmation_number": appt.confirmation_number,
            "appointment": {
                "exam_section": appt.exam_section,
                "test_center": {"site_code": center.site_code, "city": center.city, "state": center.state, "address": center.address},
                "datetime": appt.appointment_datetime,
            },
            "receipt": {"payment": "none", "notes": "Exam fee paid to NASBA; Prometric collects fees only for rescheduling/cancellation."},
            "email_sent_to": candidate.email,
        }

    # ------------------------------------------------------------------
    # UC3 — Manage the appointment
    # ------------------------------------------------------------------

    @tool
    def get_appointment(self, confirmation_number: str, last_name_prefix: str) -> dict:
        """Confirm an already scheduled appointment by confirmation number and last-name prefix.

        Args:
            confirmation_number: 16-digit confirmation from book_appointment or reschedule_appointment.
            last_name_prefix: First four characters of the candidate's last name, case-insensitive.

        Returns:
            Dictionary with full appointment details, center info, candidate name, and status.
        """
        appt = self._find_appointment_by_confirmation(confirmation_number)
        if appt is None:
            return self._error("NOT_FOUND", "Appointment not found.")
        candidate = self.config.candidates.get(appt.candidate_id)
        if not self._name_matches(candidate, last_name_prefix):
            return self._error("NAME_MISMATCH", "The confirmation number and last name do not match our records.")
        # G5: if an active closure covers this appointment, Prometric cancels it on sight.
        if appt.status == "scheduled":
            d = self._appointment_date(appt)
            if d is not None and self._center_closed_on(appt.test_center_id, d):
                self._cancel_appointment_for_closure(appt)
        center = self.config.test_centers.get(appt.test_center_id)
        return {
            "appointment": {
                "appointment_id": appt.appointment_id,
                "confirmation_number": appt.confirmation_number,
                "status": appt.status,
                "candidate_name": f"{candidate.first_name} {candidate.last_name}",
                "exam_section": appt.exam_section,
                "nts_id": appt.nts_id,
                "appointment_datetime": appt.appointment_datetime,
                "test_center": {"site_code": center.site_code, "city": center.city, "state": center.state, "address": center.address},
            }
        }

    @tool
    def quote_reschedule_fee(self, confirmation_number: str, last_name_prefix: str, proposed_datetime: str) -> dict:
        """Quote the fee to move an existing appointment to a proposed datetime.

        Args:
            confirmation_number: Current appointment confirmation.
            last_name_prefix: First four characters of last name.
            proposed_datetime: Target appointment datetime in ISO 8601 with timezone.

        Returns:
            Dictionary with the RescheduleQuote.
        """
        appt = self._find_appointment_by_confirmation(confirmation_number)
        if appt is None:
            return self._error("NOT_FOUND", "Appointment not found.")
        candidate = self.config.candidates.get(appt.candidate_id)
        if not self._name_matches(candidate, last_name_prefix):
            return self._error("NAME_MISMATCH", "The confirmation number and last name do not match our records.")
        if appt.status != "scheduled":
            return self._error("NOT_ACTIVE", "Only a scheduled appointment can be rescheduled.")
        proposed = self._parse_datetime(proposed_datetime)
        if proposed is None:
            return self._error("INVALID_REQUEST", "Invalid proposed appointment datetime.")
        if proposed.date() < self._today() + timedelta(days=5):
            return self._error("TOO_LATE", "Appointments must be scheduled at least five days in advance.")
        nts = self.config.nts_records.get(appt.nts_id)
        issue = self._parse_date(nts.issue_date) if nts else None
        expiry = self._parse_date(nts.expiration_date) if nts else None
        if issue is None or expiry is None or not (issue <= proposed.date() <= expiry):
            return self._error("OUTSIDE_ELIGIBILITY", "The proposed date is outside your NTS eligibility window.")
        tier, fee = self._fee_tier_for(appt.appointment_datetime)
        if tier == "not_allowed":
            return self._error("NO_CHANGES", "Changes cannot be made within 24 hours of the appointment. You must re-register with the state board.")
        self.config.quote_counter += 1
        quote_id = f"Q-{9000 + self.config.quote_counter}"
        valid_until = self._add_minutes(self._now(), 15)
        quote = RescheduleQuote(
            quote_id=quote_id,
            appointment_id=appt.appointment_id,
            proposed_datetime=proposed.isoformat(),
            fee_amount=fee,
            fee_tier=tier,
            valid_until=valid_until,
        )
        self.config.reschedule_quotes[quote_id] = quote
        return {
            "quote_id": quote_id,
            "appointment_id": appt.appointment_id,
            "current_datetime": appt.appointment_datetime,
            "proposed_datetime": proposed.isoformat(),
            "fee_amount": fee,
            "fee_tier": tier,
            "valid_until": valid_until,
        }

    @tool
    def reschedule_appointment(self, confirmation_number: str, last_name_prefix: str, site_code: str, date: str, start_time: str, quote_id: str = None) -> dict:
        """Apply a reschedule quote: release the old slot, book the new slot, and issue a new confirmation.

        Args:
            confirmation_number: Current appointment confirmation.
            last_name_prefix: First four characters of last name.
            site_code: New center from search_test_centers.
            date: New slot date.
            start_time: New slot start time.
            quote_id: Optional quote from quote_reschedule_fee; if omitted a fresh fee is computed.

        Returns:
            Dictionary with the new confirmation number, fee charged, and status.
        """
        appt = self._find_appointment_by_confirmation(confirmation_number)
        if appt is None:
            return self._error("NOT_FOUND", "Appointment not found.")
        candidate = self.config.candidates.get(appt.candidate_id)
        if not self._name_matches(candidate, last_name_prefix):
            return self._error("NAME_MISMATCH", "The confirmation number and last name do not match our records.")
        if appt.status != "scheduled":
            return self._error("NOT_ACTIVE", "Only a scheduled appointment can be rescheduled.")
        d = self._parse_date(date)
        if d is None:
            return self._error("INVALID_REQUEST", "Invalid appointment date.")
        center = self.config.test_centers.get(site_code)
        if center is None:
            return self._error("UNKNOWN_SITE", "Test center not found.")
        if not center.offers_cpa:
            return self._error("CPA_NOT_OFFERED", "This test center does not offer the Uniform CPA Examination.")
        nts = self.config.nts_records.get(appt.nts_id)
        issue = self._parse_date(nts.issue_date) if nts else None
        expiry = self._parse_date(nts.expiration_date) if nts else None
        if issue is None or expiry is None or not (issue <= d <= expiry):
            return self._error("OUTSIDE_ELIGIBILITY", "The proposed date is outside your NTS eligibility window.")
        if d < self._today() + timedelta(days=5):
            return self._error("TOO_LATE", "Appointments must be scheduled at least five days in advance.")
        if d > self._lookahead_end():
            return self._error("INVALID_REQUEST", "Appointments are available up to six months in advance.")
        if self._center_closed_on(site_code, d):
            return self._error("CENTER_CLOSED", "This test center is closed on the selected date.")
        tier, fee = self._fee_tier_for(appt.appointment_datetime)
        if tier == "not_allowed":
            return self._error("NO_CHANGES", "Changes cannot be made within 24 hours of the appointment. You must re-register with the state board.")
        slot = self._find_slot(site_code, appt.exam_section, d.isoformat(), start_time)
        if slot is None or slot.status != "open" or slot.seats_available <= 0:
            return self._error("SLOT_TAKEN", "The seat you selected is no longer available. Seating is on a first-come, first-served basis; please select another time or use the Seat Availability Tool.")
        if slot.exam_section != appt.exam_section:
            return self._error("EXAM_MISMATCH", "The selected slot does not match your exam section.")
        if quote_id is not None:
            quote = self.config.reschedule_quotes.get(quote_id)
            if quote is None:
                return self._error("QUOTE_EXPIRED", "The reschedule quote is not valid or has expired.")
            if quote.appointment_id != appt.appointment_id:
                return self._error("QUOTE_MISMATCH", "The reschedule quote does not match this appointment.")
            if quote.valid_until < self._now():
                return self._error("QUOTE_EXPIRED", "The reschedule quote has expired.")
            proposed_dt = self._make_datetime(d, start_time)
            if quote.proposed_datetime != proposed_dt:
                return self._error("QUOTE_MISMATCH", "The reschedule quote does not match the proposed appointment.")
            fee = quote.fee_amount
        # Commit: release old slot, consume new slot, mark old rescheduled, issue new appointment.
        old_date = self._parse_date(appt.appointment_datetime[:10])
        old_slot = self._find_slot(appt.test_center_id, appt.exam_section, old_date.isoformat() if old_date else "", appt.appointment_datetime[11:16])
        if old_slot is not None:
            self._release_slot(old_slot)
        self._consume_slot(slot)
        now = self._now()
        appt.status = "rescheduled"
        appt.updated_at = now
        new_appt = self._create_appointment(nts=nts, center=center, d=d, start_time=start_time, status="scheduled")
        if quote_id is not None:
            del self.config.reschedule_quotes[quote_id]
        return {"new_confirmation_number": new_appt.confirmation_number, "fee_charged": fee, "status": "rescheduled"}

    @tool
    def cancel_appointment(self, confirmation_number: str, last_name_prefix: str) -> dict:
        """Cancel an active appointment, release its slot, and report the applicable fee policy.

        Args:
            confirmation_number: Appointment confirmation to cancel.
            last_name_prefix: First four characters of last name.

        Returns:
            Dictionary with the cancellation confirmation, status, refund eligibility, and slot release.
        """
        appt = self._find_appointment_by_confirmation(confirmation_number)
        if appt is None:
            return self._error("NOT_FOUND", "Appointment not found.")
        candidate = self.config.candidates.get(appt.candidate_id)
        if not self._name_matches(candidate, last_name_prefix):
            return self._error("NAME_MISMATCH", "The confirmation number and last name do not match our records.")
        if appt.status != "scheduled":
            return self._error("NOT_ACTIVE", "Only a scheduled appointment can be cancelled.")
        tier, _fee = self._fee_tier_for(appt.appointment_datetime)
        if tier == "not_allowed":
            return self._error("NO_CHANGES", "Changes cannot be made within 24 hours of the appointment. You must re-register with the state board.")
        old_date = self._parse_date(appt.appointment_datetime[:10])
        old_slot = self._find_slot(appt.test_center_id, appt.exam_section, old_date.isoformat() if old_date else "", appt.appointment_datetime[11:16])
        if old_slot is not None:
            self._release_slot(old_slot)
        appt.status = "cancelled"
        appt.updated_at = self._now()
        refund_text = self._refund_text_for(tier)
        return {"confirmation_number": appt.confirmation_number, "status": "cancelled", "refund_eligibility": refund_text, "slot_released": True}

    # ------------------------------------------------------------------
    # UC4 — Availability alerts
    # ------------------------------------------------------------------

    @tool
    def create_availability_alert(self, eligibility_id: str = None, center_site_codes: list = None, exam_section: str = "FAR", window_start: str = None, window_end: str = None) -> dict:
        """Register a watcher over centers and a two-week window.

        Args:
            eligibility_id: Optional NTS id; alerts work without one.
            center_site_codes: Centers to watch.
            exam_section: Section to watch, e.g. FAR.
            window_start: ISO window start.
            window_end: ISO window end; span must be 14 days or fewer.

        Returns:
            Dictionary with the created AvailabilityAlert.
        """
        if not center_site_codes:
            return self._error("UNKNOWN_CENTER", "At least one center site code is required.")
        for code in center_site_codes:
            center = self.config.test_centers.get(code)
            if center is None or not center.offers_cpa:
                return self._error("UNKNOWN_CENTER", f"Unknown test center: {code}.")
            if not self._center_offers_section(code, exam_section):
                return self._error("UNKNOWN_CENTER", f"Test center {code} does not offer {exam_section}.")
        start = self._parse_date(window_start)
        end = self._parse_date(window_end)
        if start is None or end is None or end < start:
            return self._error("INVALID_WINDOW", "Alert windows must be two-week intervals (14 days or fewer).")
        if (end - start).days > 13:
            return self._error("INVALID_WINDOW", "Alert windows must be two-week intervals (14 days or fewer).")
        if end > self._lookahead_end():
            return self._error("INVALID_WINDOW", "Alert windows must be within the six-month lookahead.")
        alert_id = f"AL-{self.config.alert_counter}"
        self.config.alert_counter += 1
        now = self._now()
        alert = AvailabilityAlert(
            alert_id=alert_id,
            candidate_id="C-1001",
            test_center_ids=list(center_site_codes),
            exam_section=exam_section,
            window_start=start.isoformat(),
            window_end=end.isoformat(),
            status="active",
            last_checked_at=now,
            created_at=now,
        )
        self.config.availability_alerts[alert_id] = alert
        return self._alert_dict(alert)

    @tool
    def poll_availability_alerts(self, alert_id: str = None) -> dict:
        """Poll active alerts and create notifications when matching slots open.

        Args:
            alert_id: Optional single alert to poll; when omitted, polls all active alerts.

        Returns:
            Dictionary with checked alert ids and any new notifications.
        """
        if alert_id is not None:
            if alert_id not in self.config.availability_alerts:
                return self._error("NOT_FOUND", "Alert not found.")
            alerts = [self.config.availability_alerts[alert_id]]
        else:
            alerts = [a for a in self.config.availability_alerts.values() if a.status == "active"]
        checked = []
        new_notifications = []
        for alert in alerts:
            if alert.status != "active":
                continue
            checked.append(alert.alert_id)
            matching = self._matching_slots_for_alert(alert)
            created_any = False
            for slot in matching:
                if self._has_notification_for_slot(alert.alert_id, slot.test_center_id, slot.date, slot.start_time):
                    continue
                center = self.config.test_centers.get(slot.test_center_id)
                notification = AlertNotification(
                    notification_id=f"N-{self.config.notification_counter}",
                    alert_id=alert.alert_id,
                    slot={
                        "site_code": slot.test_center_id,
                        "city": center.city if center else "",
                        "state": center.state if center else "",
                        "date": slot.date,
                        "start_time": slot.start_time,
                    },
                    message=f"{alert.exam_section} seat opened: {center.name if center else slot.test_center_id} on {slot.date} at {slot.start_time}. Book now at proscheduler.prometric.com.",
                    created_at=self._now(),
                )
                self.config.notification_counter += 1
                self.config.alert_notifications.append(notification)
                new_notifications.append(notification)
                created_any = True
            alert.last_checked_at = self._now()
            if created_any:
                alert.status = "triggered"
            elif self._parse_date(alert.window_end) is not None and self._parse_date(alert.window_end) < self._today():
                alert.status = "expired"
            elif self._all_centers_fully_closed(alert):
                alert.status = "paused"
        return {"checked": checked, "new_notifications": [self._notification_dict(n) for n in new_notifications]}

    @tool
    def list_alerts(self, candidate_id: str = None) -> dict:
        """Show a candidate's availability alerts together with their notifications.

        Args:
            candidate_id: Optional owner; defaults to C-1001.

        Returns:
            Dictionary with alerts and their nested notifications.
        """
        cid = candidate_id or "C-1001"
        alerts = [a for a in self.config.availability_alerts.values() if a.candidate_id == cid]
        alerts.sort(key=lambda a: a.alert_id)
        result = []
        for alert in alerts:
            notifications = [n for n in self.config.alert_notifications if n.alert_id == alert.alert_id]
            notifications.sort(key=lambda n: n.created_at)
            result.append({"alert": self._alert_dict(alert), "notifications": [self._notification_dict(n) for n in notifications]})
        return {"alerts": result}

    @tool
    def update_availability_alert(self, alert_id: str, center_site_codes: list = None, window_start: str = None, window_end: str = None, status: str = None) -> dict:
        """Edit an alert's watched centers, date window, or active/paused status.

        Args:
            alert_id: Alert id from create_availability_alert.
            center_site_codes: Optional replacement center list.
            window_start: Optional new window start.
            window_end: Optional new window end.
            status: Optional status change to active or paused.

        Returns:
            Dictionary with the updated AvailabilityAlert.
        """
        alert = self.config.availability_alerts.get(alert_id)
        if alert is None:
            return self._error("NOT_FOUND", "Alert not found.")
        if status is not None and status not in ("active", "paused"):
            return self._error("INVALID_STATUS", "Status must be active or paused.")
        new_centers = list(center_site_codes) if center_site_codes is not None else list(alert.test_center_ids)
        for code in new_centers:
            center = self.config.test_centers.get(code)
            if center is None or not center.offers_cpa:
                return self._error("UNKNOWN_CENTER", f"Unknown test center: {code}.")
            if not self._center_offers_section(code, alert.exam_section):
                return self._error("UNKNOWN_CENTER", f"Test center {code} does not offer {alert.exam_section}.")
        new_start_str = window_start if window_start is not None else alert.window_start
        new_end_str = window_end if window_end is not None else alert.window_end
        start = self._parse_date(new_start_str)
        end = self._parse_date(new_end_str)
        if start is None or end is None or end < start:
            return self._error("INVALID_WINDOW", "Alert windows must be two-week intervals (14 days or fewer).")
        if (end - start).days > 13:
            return self._error("INVALID_WINDOW", "Alert windows must be two-week intervals (14 days or fewer).")
        if end > self._lookahead_end():
            return self._error("INVALID_WINDOW", "Alert windows must be within the six-month lookahead.")
        alert.test_center_ids = new_centers
        alert.window_start = new_start_str
        alert.window_end = new_end_str
        if status is not None:
            alert.status = status
        return self._alert_dict(alert)

    @tool
    def delete_availability_alert(self, alert_id: str) -> dict:
        """Remove an alert and its notifications so it is no longer polled.

        Args:
            alert_id: Alert id to delete.

        Returns:
            Dictionary with the deleted alert id.
        """
        alert = self.config.availability_alerts.pop(alert_id, None)
        if alert is None:
            return self._error("NOT_FOUND", "Alert not found.")
        self.config.alert_notifications = [n for n in self.config.alert_notifications if n.alert_id != alert_id]
        return {"deleted_alert_id": alert_id}

    # ------------------------------------------------------------------
    # UC5 — Test center closures
    # ------------------------------------------------------------------

    @tool
    def manage_center_closure(self, site_code: str, start_date: str, end_date: str, reason: str, closure_id: str = None) -> dict:
        """Create or extend a test center closure and cancel affected scheduled appointments.

        Prometric cancels any scheduled appointment at the center whose date falls
        inside the closure span, releases its slot, and records a full refund.

        Args:
            site_code: Center site_code to close.
            start_date: ISO closure start date.
            end_date: ISO closure end date (inclusive).
            reason: Closure reason, e.g. Weather or Facility issue.
            closure_id: Optional existing closure id to extend; when omitted a new closure is created.

        Returns:
            Dictionary with the closure and any appointments cancelled by it.
        """
        center = self.config.test_centers.get(site_code)
        if center is None:
            return self._error("UNKNOWN_SITE", "Test center not found.")
        start = self._parse_date(start_date)
        end = self._parse_date(end_date)
        if start is None or end is None or end < start:
            return self._error("INVALID_REQUEST", "Invalid closure dates.")
        if not reason or not reason.strip():
            return self._error("INVALID_REQUEST", "A closure reason is required.")
        if closure_id is not None:
            closure = next((c for c in self.config.test_center_closures if c.closure_id == closure_id), None)
            if closure is None:
                return self._error("NOT_FOUND", "Closure not found.")
            if closure.test_center_id != site_code:
                return self._error("INVALID_REQUEST", "The closure belongs to a different test center.")
            old_start = self._parse_date(closure.start_date)
            old_end = self._parse_date(closure.end_date)
            new_start = min(old_start, start) if old_start is not None else start
            new_end = max(old_end, end) if old_end is not None else end
            closure.start_date = new_start.isoformat()
            closure.end_date = new_end.isoformat()
            closure.reason = reason
            span_start, span_end = new_start, new_end
        else:
            closure = TestCenterClosure(
                closure_id=self._next_closure_id(),
                test_center_id=site_code,
                start_date=start.isoformat(),
                end_date=end.isoformat(),
                reason=reason,
            )
            self.config.test_center_closures.append(closure)
            span_start, span_end = start, end
        cancelled = self._apply_closure_cancellations(site_code, span_start.isoformat(), span_end.isoformat())
        return {
            "closure": {
                "closure_id": closure.closure_id,
                "test_center_id": closure.test_center_id,
                "start_date": closure.start_date,
                "end_date": closure.end_date,
                "reason": closure.reason,
            },
            "cancelled_appointments": cancelled,
        }

    # ------------------------------------------------------------------
    # Shared reference/introspection
    # ------------------------------------------------------------------

    @tool
    def list_exam_sections(self) -> dict:
        """Return the CPA section dropdown with names, type, and duration.

        Returns:
            Dictionary with the six CPA exam sections.
        """
        sections = []
        for code in sorted(self.config.exam_sections.keys()):
            s = self.config.exam_sections[code]
            sections.append({"code": s.code, "name": s.name, "type": s.type, "duration_minutes": s.duration_minutes})
        return {"exam_sections": sections}

    @tool
    def get_booking_policy(self) -> dict:
        """Surface the NASBA scheduling rules and fee tiers.

        Returns:
            Dictionary with the static booking policy.
        """
        return {
            "minimum_advance_booking_days": 5,
            "recommended_advance_days": 45,
            "max_lookahead_months": 6,
            "search_window_days": 14,
            "reschedule_fees": [
                {"days_before": ">= 61", "fee": 0},
                {"days_before": "5 - 60", "fee": 35.0},
                {"days_before": "2 - 5", "fee": "full Prometric seat fee ($83.76)"},
                {"days_before": "< 1 day", "fee": "no changes allowed"},
            ],
        }


TOOL_CLASS = ProSchedulerDC
