"""Candidate-side reproduction of the Pearson VUE test-taker scheduling portal
(client code CPSHR) for the California Electrician Certification Unit (ECU).

State is fully contained in a single Pydantic v2 main model so that
``model_dump()`` captures every record.  All IDs, confirmation numbers and
derived timestamps are deterministic functions of state (no randomness or real
clock is used).
"""
import hashlib
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #
DEFAULT_CURRENT_TIME = "2026-10-20T09:12:00-07:00"
DEFAULT_ELIGIBILITY_NOTICE_DATE = "2026-10-16"
DEFAULT_ATT_RELEASED_AT = "2026-10-20T09:12:00-07:00"
DEFAULT_EXPIRES_AT = "2027-10-16T23:59:59-07:00"
DEFAULT_CLIENT_CANDIDATE_ID = "102948375"
DEFAULT_FIRST_NAME = "Mario"
DEFAULT_LAST_NAME = "Ramirez"
DEFAULT_DATE_OF_BIRTH = "1988-03-14"
DEFAULT_EMAIL = "mario.ramirez@example.com"
DEFAULT_USERNAME = "mario.ramirez.ge"
DEFAULT_PASSWORD = "P@ssw0rd2026"
DEFAULT_SECURITY_QUESTION_ID = 3
DEFAULT_SECURITY_ANSWER = "Fresno"
DEFAULT_AUTHORIZATION_ID = "auth_GE_9d41"
DEFAULT_CENTER_ID = "PPC-FRESNO-CA"
DEFAULT_ATT_MESSAGE_ID = "msg_att_8f3c1a"

CONFIRMATION_BASE = 7700284155000000

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

SECURITY_QUESTIONS = [
    "What is your mother's maiden name?",
    "What was the name of your first pet?",
    "What is the name of the street you grew up on?",
    "What was the make and model of your first car?",
    "What is the name of your favorite teacher?",
    "What city were you born in?",
]

EXAM_INFO = {
    "GE": {"name": "General Electrician", "duration_minutes": 270},
    "RE": {"name": "Residential Electrician", "duration_minutes": 210},
    "FLS": {"name": "Fire/Life Safety Technician", "duration_minutes": 135},
    "VDV": {"name": "Voice, Data, Video Technician", "duration_minutes": 135},
    "NRLT": {"name": "Non-Residential Lighting Technician", "duration_minutes": 135},
}


# --------------------------------------------------------------------------- #
# Pure helpers (deterministic)
# --------------------------------------------------------------------------- #
def _err(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _to_naive(value: str) -> datetime:
    return _parse_dt(value).replace(tzinfo=None)


def _tz_offset(value: str) -> str:
    if value.endswith("Z"):
        return "Z"
    if len(value) >= 6 and value[-6] in ("+", "-"):
        return value[-6:]
    return ""


def _fmt_with_offset(dt: datetime, reference: str) -> str:
    return dt.isoformat(timespec="seconds") + _tz_offset(reference)


def _parse_date_str(value: str) -> date:
    return date.fromisoformat(value)


def _combine_local(date_str: str, time_str: str) -> datetime:
    return datetime.fromisoformat(f"{date_str}T{time_str}:00").replace(tzinfo=None)


def _time_to_minutes(value: str) -> int:
    hh, mm = value.split(":")
    return int(hh) * 60 + int(mm)


def _weekday_name(date_str: str) -> str:
    return _parse_date_str(date_str).strftime("%A")


def _format_time_12h(value: str) -> str:
    hh, mm = value.split(":")
    hour = int(hh)
    suffix = "AM" if hour < 12 else "PM"
    hour12 = hour % 12
    if hour12 == 0:
        hour12 = 12
    minute_part = "" if mm == "00" else f":{mm}"
    return f"{hour12}{minute_part} {suffix}"


def _format_long_date(value: str) -> str:
    d = _parse_date_str(value)
    return f"{MONTH_NAMES[d.month - 1]} {d.day}, {d.year}"


def _duration_label(minutes: int) -> str:
    hours, rem = divmod(minutes, 60)
    if hours and rem:
        return f"{hours} hours {rem} minutes"
    if hours:
        return f"{hours} hours"
    return f"{rem} minutes"


def _exam_name(code: str) -> str:
    return EXAM_INFO.get(code, {}).get("name", code)


def _format_confirmation_number(seq: int) -> str:
    num = CONFIRMATION_BASE + seq
    s = f"{num:016d}"
    return " ".join(s[i:i + 4] for i in range(0, 16, 4))


def _password_hash(username: str, password: str) -> str:
    return hashlib.sha256(f"{username}:{password}".encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- #
# Database Schema
# --------------------------------------------------------------------------- #
class OperatingHours(BaseModel):
    """Local operating hours for a Pearson Professional Center."""
    open: str = Field(default="09:00", description="Local opening time as HH:MM")
    close: str = Field(default="18:00", description="Local closing time as HH:MM")


class CandidateProfile(BaseModel):
    """Pearson VUE web account created by the candidate before scheduling."""
    profile_id: str = Field(..., description="Internal Pearson VUE profile UUID, generated on creation")
    client_candidate_id: str = Field(..., description="Client Candidate ID from the ATT email")
    first_name: str = Field(..., description="Profile first name; must match the ID and the state/ATT record exactly")
    last_name: str = Field(..., description="Profile last name; must match the ID and the state/ATT record exactly")
    email: str = Field(..., description="Email address that receives Pearson VUE correspondence")
    date_of_birth: str = Field(..., description="ISO date of birth used to match the DLSE/CPS HR authorization record")
    username: str = Field(..., description="Unique portal login username")
    password_hash: str = Field(..., description="Hashed password checked by log_in")
    security_question_id: int = Field(..., ge=1, description="Choice from the Pearson security-question list")
    security_answer: str = Field(..., description="Answer to the chosen security question")
    address_1: str = Field(default="", description="Profile street address")
    city: str = Field(default="", description="Profile city")
    state: str = Field(default="", description="Profile state")
    postal_code: str = Field(default="", description="Profile postal code")
    country: str = Field(default="United States", description="Profile country")
    created_at: str = Field(..., description="ISO datetime of account creation")
    status: str = Field(default="active", description="Account status")


class Authorization(BaseModel):
    """DLSE eligibility released by CPS HR, represented by the Pearson ATT record."""
    authorization_id: str = Field(..., description="Internal authorization UUID")
    client_candidate_id: str = Field(..., description="Client Candidate ID key linking ATT and profile")
    candidate_profile_id: str = Field(default="", description="Profile FK; empty until account creation succeeds")
    exam_code: str = Field(default="GE", description="Certification classification authorized for this record")
    eligibility_notice_date: str = Field(..., description="ISO date on the DLSE eligibility notice")
    att_released_at: str = Field(..., description="ISO datetime when the ATT email was released")
    valid_from: str = Field(..., description="ISO date when the eligibility window starts")
    expires_at: str = Field(..., description="ISO datetime one year after the eligibility notice date")
    status: str = Field(default="released", description="released | active | expired")
    languages: List[str] = Field(default_factory=lambda: ["English", "Spanish"], description="Available exam languages")
    # The candidate record supplied by DLSE/CPS HR.  Kept here (rather than in the
    # profile) because it is the ground truth used to attach an ATT to a profile.
    candidate_first_name: str = Field(default="", description="First name on the DLSE/CPS HR eligibility record")
    candidate_last_name: str = Field(default="", description="Last name on the DLSE/CPS HR eligibility record")
    candidate_date_of_birth: str = Field(default="", description="Date of birth on the DLSE/CPS HR eligibility record")
    candidate_email: str = Field(default="", description="Email address to which the ATT email was sent")


class TestCenter(BaseModel):
    """A Pearson Professional Center that delivers the authorized ECU exam."""
    test_center_id: str = Field(..., description="Stable center identifier")
    name: str = Field(..., description="Display name of the center")
    address_1: str = Field(..., description="Street address")
    city: str = Field(..., description="City")
    state: str = Field(..., description="State")
    postal_code: str = Field(..., description="Postal code")
    phone: str = Field(..., description="Center phone number")
    timezone: str = Field(..., description="IANA timezone used for appointment times")
    operating_days: List[str] = Field(..., description="Days of week the center can hold exams")
    operating_hours: OperatingHours = Field(..., description="Local operating hours")
    delivered_exam_codes: List[str] = Field(..., description="Exam classifications served by this center")


class AppointmentSlot(BaseModel):
    """An open or occupied seat on the Fresno GE calendar."""
    slot_id: str = Field(..., description="Internal slot UUID")
    test_center_id: str = Field(..., description="FK to the test center that owns the slot")
    exam_code: str = Field(..., description="Exam classification served by this slot")
    appointment_date: str = Field(..., description="ISO date of the seat")
    start_time: str = Field(..., description="Local start time HH:MM")
    duration_minutes: int = Field(..., ge=0, description="Exam duration for the slot classification")
    status: str = Field(default="open", description="open | held | confirmed | unavailable")
    # Internal hold metadata used to implement the select -> confirm lifecycle.
    hold_id: str = Field(default="", description="Hold id issued when the slot is placed on hold")
    held_by_profile_id: str = Field(default="", description="Profile that currently holds or confirmed the slot")
    held_at: str = Field(default="", description="ISO datetime when the hold was placed")
    hold_expires_at: str = Field(default="", description="ISO datetime when the hold expires")


class Appointment(BaseModel):
    """A confirmed, rescheduled, cancelled, or completed booking."""
    appointment_id: str = Field(..., description="Internal appointment UUID")
    confirmation_number: str = Field(..., description="Unique numeric Pearson-style confirmation number")
    candidate_profile_id: str = Field(..., description="FK to the owning profile")
    authorization_id: str = Field(..., description="FK to the ATT authorization used to book")
    exam_code: str = Field(..., description="Exam classification booked")
    test_center_id: str = Field(..., description="FK to the test center")
    appointment_date: str = Field(..., description="ISO date of the booked exam")
    start_time: str = Field(..., description="Local start time of the booked exam")
    duration_minutes: int = Field(..., ge=0, description="Exam length in minutes")
    status: str = Field(default="confirmed", description="confirmed | rescheduled | cancelled | completed")
    confirmed_at: str = Field(..., description="ISO datetime when the booking was confirmed")
    confirmation_email_sent_at: str = Field(..., description="ISO datetime when the confirmation email was sent")


class EmailMessage(BaseModel):
    """Mailbox record for a Pearson VUE vendor message."""
    message_id: str = Field(..., description="Unique internal mail record id")
    mailbox_owner: str = Field(..., description="Candidate mailbox that owns the record")
    direction: str = Field(..., description="inbound | outbound")
    from_name: str = Field(default="Pearson VUE", description="Display sender")
    from_address: str = Field(default="PearsonVUEConfirmation@e.pearson.com", description="Sender address")
    to: str = Field(..., description="Recipient email address")
    subject: str = Field(..., description="Message subject")
    body: str = Field(..., description="Full composed email body")
    sent_at: str = Field(..., description="ISO datetime of message creation")


def _seed_test_centers() -> Dict[str, TestCenter]:
    center = TestCenter(
        test_center_id=DEFAULT_CENTER_ID,
        name="Pearson Professional Center - Fresno",
        address_1="7555 N. Palm Avenue, Suite 205",
        city="Fresno",
        state="CA",
        postal_code="93711",
        phone="(559) 449-0986",
        timezone="America/Los_Angeles",
        operating_days=["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"],
        operating_hours=OperatingHours(open="09:00", close="18:00"),
        delivered_exam_codes=["GE"],
    )
    return {center.test_center_id: center}


def _seed_authorizations() -> Dict[str, Authorization]:
    auth = Authorization(
        authorization_id=DEFAULT_AUTHORIZATION_ID,
        client_candidate_id=DEFAULT_CLIENT_CANDIDATE_ID,
        candidate_profile_id="",
        exam_code="GE",
        eligibility_notice_date=DEFAULT_ELIGIBILITY_NOTICE_DATE,
        att_released_at=DEFAULT_ATT_RELEASED_AT,
        valid_from=DEFAULT_ELIGIBILITY_NOTICE_DATE,
        expires_at=DEFAULT_EXPIRES_AT,
        status="released",
        languages=["English", "Spanish"],
        candidate_first_name=DEFAULT_FIRST_NAME,
        candidate_last_name=DEFAULT_LAST_NAME,
        candidate_date_of_birth=DEFAULT_DATE_OF_BIRTH,
        candidate_email=DEFAULT_EMAIL,
    )
    return {auth.authorization_id: auth}


def _seed_email_messages() -> Dict[str, EmailMessage]:
    body = (
        f"Dear {DEFAULT_FIRST_NAME} {DEFAULT_LAST_NAME},\n\n"
        "You are authorized to test for the California Electrician Certification examination. "
        "Your eligibility was approved by the Division of Labor Standards Enforcement (DLSE), "
        "Electrician Certification Unit (ECU). Your examination must be taken within one year "
        "from the date of your eligibility notice.\n\n"
        f"Your Client Candidate ID is: {DEFAULT_CLIENT_CANDIDATE_ID}\n\n"
        "To schedule your exam appointment:\n"
        "1. Create a Pearson VUE web account at wsr.pearsonvue.com/testtaker (client code CPSHR) "
        "using the First Name and Last Name that match your ID EXACTLY, or log in if you already "
        "have an account.\n"
        "2. Schedule your General Electrician examination online, 24 hours a day.\n\n"
        "If you need assistance, call 866-302-9666 (Monday-Friday, 7:00 a.m.-7:00 p.m. CT).\n\n"
        "Sincerely,\n"
        "Pearson VUE"
    )
    msg = EmailMessage(
        message_id=DEFAULT_ATT_MESSAGE_ID,
        mailbox_owner=DEFAULT_EMAIL,
        direction="inbound",
        from_name="Pearson VUE",
        from_address="PearsonVUEConfirmation@e.pearson.com",
        to=DEFAULT_EMAIL,
        subject="Authorization to Test - California Electrician Certification (General Electrician)",
        body=body,
        sent_at=DEFAULT_ATT_RELEASED_AT,
    )
    return {msg.message_id: msg}


def _seed_appointment_slots() -> Dict[str, AppointmentSlot]:
    """Generate the ~30 day Fresno GE calendar deterministically from seed data."""
    slots: Dict[str, AppointmentSlot] = {}
    # The calendar opens several days after the seeded current time so that even
    # the earliest bookable seat is already beyond the 48-hour cancellation /
    # reschedule window.  That makes a single confirm -> cancel and
    # confirm -> reschedule workflow reachable for every candidate without
    # relying on any wall-clock or time-advance mechanism.
    start_date = _parse_date_str("2026-10-26")
    start_times = ["09:00", "12:30"]
    center = _seed_test_centers()[DEFAULT_CENTER_ID]
    operating = set(center.operating_days)
    for i in range(30):
        day = start_date + timedelta(days=i)
        if day.strftime("%A") not in operating:
            continue
        for start in start_times:
            # Deterministic "already occupied by other candidates" pattern.
            occupied = ((day.toordinal() % 5 == 0 and start == "12:30")
                        or (day.toordinal() % 8 == 0 and start == "09:00"))
            slot_id = f"slot_fresno_GE_{day.isoformat().replace('-', '')}_{start.replace(':', '')}"
            slots[slot_id] = AppointmentSlot(
                slot_id=slot_id,
                test_center_id=DEFAULT_CENTER_ID,
                exam_code="GE",
                appointment_date=day.isoformat(),
                start_time=start,
                duration_minutes=270,
                status="unavailable" if occupied else "open",
            )
    return slots


class CaliforniaEcuPearsonVueSchedulerState(BaseModel):
    """Top-level state model holding the full scheduling environment."""
    current_time: str = Field(default=DEFAULT_CURRENT_TIME, description="Current time as an ISO-8601 string")
    candidate_profiles: Dict[str, CandidateProfile] = Field(default={}, description="Pearson VUE profiles keyed by profile_id")
    authorizations: Dict[str, Authorization] = Field(default_factory=_seed_authorizations, description="ATT/eligibility records keyed by authorization_id")
    test_centers: Dict[str, TestCenter] = Field(default_factory=_seed_test_centers, description="Test centers keyed by test_center_id")
    appointment_slots: Dict[str, AppointmentSlot] = Field(default_factory=_seed_appointment_slots, description="Appointment calendar seats keyed by slot_id")
    appointments: Dict[str, Appointment] = Field(default={}, description="Booked appointments keyed by appointment_id")
    email_messages: Dict[str, EmailMessage] = Field(default={}, description="Mailbox records keyed by message_id")
    session_token: str = Field(default="", description="Active portal session token, empty when signed out")
    session_profile_id: str = Field(default="", description="Profile that owns the active session")
    session_created_at: str = Field(default="", description="ISO datetime when the session was opened")
    session_expires_at: str = Field(default="", description="ISO datetime when the session expires")
    profile_seq: int = Field(default=0, ge=0, description="Deterministic counter for profile ids")
    hold_seq: int = Field(default=0, ge=0, description="Deterministic counter for hold ids")
    appointment_seq: int = Field(default=0, ge=0, description="Deterministic counter for appointment ids")
    message_seq: int = Field(default=0, ge=0, description="Deterministic counter for mail record ids")
    session_seq: int = Field(default=0, ge=0, description="Deterministic counter for session tokens")


DATABASE_SCHEMA = [
    OperatingHours,
    CandidateProfile,
    Authorization,
    TestCenter,
    AppointmentSlot,
    Appointment,
    EmailMessage,
    CaliforniaEcuPearsonVueSchedulerState,
]


# --------------------------------------------------------------------------- #
# Environment Class
# --------------------------------------------------------------------------- #
class CaliforniaEcuPearsonVueScheduler:
    """Candidate-facing Pearson VUE ECU scheduling portal (client code CPSHR)."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CaliforniaEcuPearsonVueSchedulerState(**config)

    # ------------------------------ internal helpers ----------------------- #
    def _now_naive(self) -> datetime:
        return _to_naive(self.config.current_time)

    def _fmt_local(self, dt: datetime) -> str:
        return _fmt_with_offset(dt, self.config.current_time)

    def _today(self) -> date:
        return _parse_date_str(self.config.current_time[:10])

    def _session_profile(self) -> Optional[CandidateProfile]:
        if not self.config.session_token:
            return None
        if self.config.session_expires_at and self._now_naive() >= _to_naive(self.config.session_expires_at):
            self.config.session_token = ""
            self.config.session_profile_id = ""
            return None
        return self.config.candidate_profiles.get(self.config.session_profile_id)

    def _refresh_authorization_statuses(self) -> None:
        now = self._now_naive()
        for auth in self.config.authorizations.values():
            if auth.status in ("released", "active") and now >= _to_naive(auth.expires_at):
                auth.status = "expired"

    def _linked_authorization(self, exam_code: str) -> Optional[Authorization]:
        """Return the authorization for exam_code that has been linked to a profile."""
        self._refresh_authorization_statuses()
        for auth in self.config.authorizations.values():
            if auth.exam_code == exam_code and auth.candidate_profile_id:
                return auth
        return None

    def _active_authorization(self, exam_code: Optional[str] = None) -> Optional[Authorization]:
        self._refresh_authorization_statuses()
        for auth in self.config.authorizations.values():
            if auth.status == "active" and auth.candidate_profile_id:
                if exam_code is None or auth.exam_code == exam_code:
                    return auth
        return None

    def _released_authorization(self, client_candidate_id: str) -> Optional[Authorization]:
        for auth in self.config.authorizations.values():
            if auth.client_candidate_id == client_candidate_id and auth.status == "released" and not auth.candidate_profile_id:
                return auth
        return None

    def _release_expired_holds(self) -> None:
        now = self._now_naive()
        for slot in self.config.appointment_slots.values():
            if slot.status == "held" and slot.hold_expires_at:
                if now >= _to_naive(slot.hold_expires_at):
                    slot.status = "open"
                    slot.hold_id = ""
                    slot.held_by_profile_id = ""
                    slot.held_at = ""
                    slot.hold_expires_at = ""

    def _find_slot_for_appointment(self, appt: Appointment) -> Optional[AppointmentSlot]:
        for slot in self.config.appointment_slots.values():
            if (slot.test_center_id == appt.test_center_id
                    and slot.exam_code == appt.exam_code
                    and slot.appointment_date == appt.appointment_date
                    and slot.start_time == appt.start_time):
                return slot
        return None

    def _release_slot(self, slot: Optional[AppointmentSlot]) -> None:
        if slot is None:
            return
        slot.status = "open"
        slot.hold_id = ""
        slot.held_by_profile_id = ""
        slot.held_at = ""
        slot.hold_expires_at = ""

    def _center(self, center_id: str) -> Optional[TestCenter]:
        return self.config.test_centers.get(center_id)

    def _center_summary(self, center: TestCenter) -> dict:
        return {
            "test_center_id": center.test_center_id,
            "name": center.name,
            "address_1": center.address_1,
            "city": center.city,
            "state": center.state,
            "postal_code": center.postal_code,
            "phone": center.phone,
            "timezone": center.timezone,
        }

    def _center_address(self, center: TestCenter) -> dict:
        return {
            "name": center.name,
            "address_1": center.address_1,
            "city": center.city,
            "state": center.state,
            "postal_code": center.postal_code,
        }

    def _profile_summary(self, profile: CandidateProfile) -> dict:
        return {
            "profile_id": profile.profile_id,
            "first_name": profile.first_name,
            "last_name": profile.last_name,
            "email": profile.email,
        }

    def _displayed_status(self, appt: Appointment) -> str:
        if appt.status == "confirmed" and _combine_local(appt.appointment_date, appt.start_time) <= self._now_naive():
            return "completed"
        return appt.status

    def _start_is_past(self, appt: Appointment) -> bool:
        return _combine_local(appt.appointment_date, appt.start_time) <= self._now_naive()

    def _hours_until(self, appt: Appointment) -> float:
        diff = _combine_local(appt.appointment_date, appt.start_time) - self._now_naive()
        return diff.total_seconds() / 3600.0

    def _within_48h_window(self, appt: Appointment) -> bool:
        return self._hours_until(appt) < 48.0

    def _auth_link_summary(self, auth: Authorization) -> dict:
        return {
            "authorization_id": auth.authorization_id,
            "exam_code": auth.exam_code,
            "exam_name": _exam_name(auth.exam_code),
            "eligibility_notice_date": auth.eligibility_notice_date,
            "valid_from": auth.valid_from,
            "expires_at": auth.expires_at,
            "status": auth.status,
            "languages": list(auth.languages),
        }

    def _appointment_payload(self, appt: Appointment, include_confirmed_at: bool = False) -> dict:
        center = self._center(appt.test_center_id)
        payload = {
            "appointment_id": appt.appointment_id,
            "confirmation_number": appt.confirmation_number,
            "exam_code": appt.exam_code,
            "exam_name": _exam_name(appt.exam_code),
            "appointment_date": appt.appointment_date,
            "start_time": appt.start_time,
            "duration_minutes": appt.duration_minutes,
            "test_center": self._center_address(center) if center else {"name": appt.test_center_id},
            "status": self._displayed_status(appt),
        }
        if include_confirmed_at:
            payload["confirmed_at"] = appt.confirmed_at
        return payload

    def _write_email(self, profile: CandidateProfile, subject: str, body: str) -> EmailMessage:
        self.config.message_seq += 1
        message_id = f"msg_{self.config.message_seq:04d}"
        msg = EmailMessage(
            message_id=message_id,
            mailbox_owner=profile.email,
            direction="outbound",
            from_name="Pearson VUE",
            from_address="PearsonVUEConfirmation@e.pearson.com",
            to=profile.email,
            subject=subject,
            body=body,
            sent_at=self.config.current_time,
        )
        self.config.email_messages[message_id] = msg
        return msg

    def _email_summary(self, msg: EmailMessage) -> dict:
        return {
            "message_id": msg.message_id,
            "direction": msg.direction,
            "from_name": msg.from_name,
            "from_address": msg.from_address,
            "subject": msg.subject,
            "sent_at": msg.sent_at,
        }

    def _dashboard_payload(self, profile: CandidateProfile) -> dict:
        authorizations = []
        for auth in sorted(self.config.authorizations.values(), key=lambda a: a.authorization_id):
            if auth.candidate_profile_id == profile.profile_id and auth.status == "active":
                authorizations.append({
                    "authorization_id": auth.authorization_id,
                    "exam_code": auth.exam_code,
                    "exam_name": _exam_name(auth.exam_code),
                    "expires_at": auth.expires_at,
                    "status": auth.status,
                })
        upcoming = []
        for appt in sorted(self.config.appointments.values(),
                           key=lambda a: (a.appointment_date, a.start_time, a.appointment_id)):
            if appt.candidate_profile_id != profile.profile_id:
                continue
            displayed = self._displayed_status(appt)
            if displayed != "confirmed":
                continue
            center = self._center(appt.test_center_id)
            upcoming.append({
                "appointment_id": appt.appointment_id,
                "confirmation_number": appt.confirmation_number,
                "exam_name": _exam_name(appt.exam_code),
                "appointment_date": appt.appointment_date,
                "start_time": appt.start_time,
                "test_center": center.name if center else appt.test_center_id,
                "status": displayed,
            })
        return {
            "candidate": self._profile_summary(profile),
            "authorizations": authorizations,
            "upcoming_appointments": upcoming,
        }

    def _confirmation_email_body(self, profile: CandidateProfile, center: TestCenter,
                                 appt: Appointment) -> str:
        return (
            f"Dear {profile.first_name} {profile.last_name},\n\n"
            "Your appointment for the California Electrician Certification examination is confirmed.\n\n"
            f"Examination: {_exam_name(appt.exam_code)}\n"
            f"Date: {_format_long_date(appt.appointment_date)}\n"
            f"Time: {_format_time_12h(appt.start_time)} (arrive at least 30 minutes early)\n"
            f"Test Center: {center.name}\n"
            f"             {center.address_1}\n"
            f"             {center.city}, {center.state} {center.postal_code}\n"
            f"             {center.phone}\n"
            f"Appointment Confirmation Number: {appt.confirmation_number}\n\n"
            "To be admitted you must present two forms of original, valid (unexpired) identification; "
            "one primary (government issued with name, photo, and signature) and one secondary (name and "
            "signature, or name and recent photo). The first and last name used to register must match "
            "exactly the first and last name on the IDs presented on test day.\n\n"
            "Reschedule or cancel at least 48 hours before your scheduled exam time to avoid forfeiting "
            "your exam fees. If you have questions, call 866-302-9666 (Monday-Friday, 7:00 a.m.-7:00 p.m. CT).\n\n"
            "Sincerely,\n"
            "Pearson VUE"
        )

    def _cancellation_email_body(self, profile: CandidateProfile, center: TestCenter,
                                 appt: Appointment) -> str:
        return (
            f"Dear {profile.first_name} {profile.last_name},\n\n"
            "Your appointment for the California Electrician Certification examination has been cancelled.\n\n"
            f"Examination: {_exam_name(appt.exam_code)}\n"
            f"Original Date: {_format_long_date(appt.appointment_date)}\n"
            f"Original Time: {_format_time_12h(appt.start_time)}\n"
            f"Test Center: {center.name}\n"
            f"             {center.address_1}\n"
            f"             {center.city}, {center.state} {center.postal_code}\n"
            f"Appointment Confirmation Number: {appt.confirmation_number}\n\n"
            "Your seat has been released. If your eligibility window remains open, you may schedule a new "
            "appointment at wsr.pearsonvue.com/testtaker (client code CPSHR).\n\n"
            "If you have questions, call 866-302-9666 (Monday-Friday, 7:00 a.m.-7:00 p.m. CT).\n\n"
            "Sincerely,\n"
            "Pearson VUE"
        )

    def _reschedule_email_body(self, profile: CandidateProfile, center: TestCenter,
                               old_appt: Appointment, new_appt: Appointment) -> str:
        return (
            f"Dear {profile.first_name} {profile.last_name},\n\n"
            "Your appointment for the California Electrician Certification examination has been rescheduled.\n\n"
            f"Examination: {_exam_name(new_appt.exam_code)}\n"
            f"Previous Date: {_format_long_date(old_appt.appointment_date)}\n"
            f"Previous Time: {_format_time_12h(old_appt.start_time)}\n"
            f"New Date: {_format_long_date(new_appt.appointment_date)}\n"
            f"New Time: {_format_time_12h(new_appt.start_time)} (arrive at least 30 minutes early)\n"
            f"Test Center: {center.name}\n"
            f"             {center.address_1}\n"
            f"             {center.city}, {center.state} {center.postal_code}\n"
            f"New Appointment Confirmation Number: {new_appt.confirmation_number}\n\n"
            "To be admitted you must present two forms of original, valid (unexpired) identification; "
            "one primary (government issued with name, photo, and signature) and one secondary (name and "
            "signature, or name and recent photo). The first and last name used to register must match "
            "exactly the first and last name on the IDs presented on test day.\n\n"
            "Reschedule or cancel at least 48 hours before your scheduled exam time to avoid forfeiting "
            "your exam fees. If you have questions, call 866-302-9666 (Monday-Friday, 7:00 a.m.-7:00 p.m. CT).\n\n"
            "Sincerely,\n"
            "Pearson VUE"
        )

    # ------------------------------ public tools --------------------------- #
    @tool
    def create_candidate_profile(self, first_name: str, last_name: str, date_of_birth: str,
                                 email: str, client_candidate_id: str, username: str,
                                 password: str, security_question_id: int,
                                 security_answer: str, country: str = "United States",
                                 address_1: Optional[str] = None, city: Optional[str] = None,
                                 state: Optional[str] = None,
                                 postal_code: Optional[str] = None) -> dict:
        """Create the Pearson VUE profile and link the released DLSE authorization.

        Args:
            first_name: First name exactly as it appears on the candidate ID and DLSE record.
            last_name: Last name exactly as it appears on the candidate ID and DLSE record.
            date_of_birth: ISO date of birth used with name to match the DLSE record.
            email: Email address that must match the address the ATT email was sent to.
            client_candidate_id: Client Candidate ID read from the ATT email.
            username: Desired unique portal username.
            password: Portal password, minimum 8 characters.
            security_question_id: Index into Pearson security questions (1-based).
            security_answer: Answer to the selected security question.
            country: Profile country.
            address_1: Profile street address.
            city: Profile city.
            state: Profile state.
            postal_code: Profile postal code.

        Returns:
            The created profile summary and the now-linked authorization window.
        """
        auth = self._released_authorization(client_candidate_id)
        if auth is None:
            return _err(
                "E_CANDIDATE_NOT_FOUND",
                "No released authorization was found for this Client Candidate ID. "
                "Please check the ID in your Authorization to Test email.",
            )

        for profile in self.config.candidate_profiles.values():
            if profile.username == username:
                return _err("E_USERNAME_TAKEN", "That username is already taken. Please choose another username.")

        try:
            _parse_date_str(date_of_birth)
        except ValueError:
            return _err("E_INVALID_DATE", "Please provide a valid ISO date (YYYY-MM-DD).")

        if email != auth.candidate_email:
            return _err(
                "E_EMAIL_MISMATCH",
                "The email address must match the address to which your Authorization to Test email was sent.",
            )

        if first_name != auth.candidate_first_name or last_name != auth.candidate_last_name \
                or date_of_birth != auth.candidate_date_of_birth:
            return _err(
                "E_NAME_MISMATCH",
                "The first and last name you use to create your account must match EXACTLY "
                "the first and last name on the ID that is presented on test day.",
            )

        if len(password) < 8:
            return _err("E_WEAK_PASSWORD", "Your password must be at least 8 characters long.")

        if security_question_id < 1 or security_question_id > len(SECURITY_QUESTIONS):
            return _err("E_INVALID_SECURITY_QUESTION", "Please select a valid security question.")

        self.config.profile_seq += 1
        profile_id = f"prof_{self.config.profile_seq:04d}"
        profile = CandidateProfile(
            profile_id=profile_id,
            client_candidate_id=client_candidate_id,
            first_name=first_name,
            last_name=last_name,
            email=email,
            date_of_birth=date_of_birth,
            username=username,
            password_hash=_password_hash(username, password),
            security_question_id=security_question_id,
            security_answer=security_answer,
            address_1=address_1 or "",
            city=city or "",
            state=state or "",
            postal_code=postal_code or "",
            country=country,
            created_at=self.config.current_time,
            status="active",
        )
        self.config.candidate_profiles[profile_id] = profile

        auth.candidate_profile_id = profile_id
        auth.status = "active"

        return {
            "candidate_profile": {
                "profile_id": profile.profile_id,
                "client_candidate_id": profile.client_candidate_id,
                "first_name": profile.first_name,
                "last_name": profile.last_name,
                "email": profile.email,
                "username": profile.username,
                "created_at": profile.created_at,
                "status": profile.status,
            },
            "linked_authorization": self._auth_link_summary(auth),
        }

    @tool
    def log_in(self, username: str, password: str) -> dict:
        """Sign the candidate into the portal and open an active session.

        Args:
            username: Candidate profile username.
            password: Candidate profile password.

        Returns:
            A session token with expiry and the dashboard snapshot.
        """
        profile = None
        for candidate in self.config.candidate_profiles.values():
            if candidate.username == username:
                profile = candidate
                break
        if profile is None or profile.password_hash != _password_hash(username, password):
            return _err("E_BAD_CREDENTIALS", "The username or password is incorrect.")

        self.config.session_seq += 1
        self.config.session_token = f"sess_{self.config.session_seq:04d}"
        self.config.session_profile_id = profile.profile_id
        self.config.session_created_at = self.config.current_time
        self.config.session_expires_at = self._fmt_local(self._now_naive() + timedelta(hours=1))

        return {
            "session": {
                "token": self.config.session_token,
                "expires_at": self.config.session_expires_at,
            },
            "dashboard": self._dashboard_payload(profile),
        }

    @tool
    def view_dashboard(self) -> dict:
        """Show the candidate home page after login.

        Returns:
            Candidate profile, active authorizations, and upcoming appointments.
        """
        profile = self._session_profile()
        if profile is None:
            return _err("E_NOT_AUTHENTICATED", "You are not signed in. Please log in to continue.")
        return self._dashboard_payload(profile)

    @tool
    def view_authorization(self, authorization_id: Optional[str] = None) -> dict:
        """Show the ATT/eligibility details and one-year validity window.

        Args:
            authorization_id: Optional authorization id; defaults to the active authorization.

        Returns:
            The active authorization record with the one-year notice.
        """
        self._refresh_authorization_statuses()
        auth = None
        if authorization_id:
            candidate = self.config.authorizations.get(authorization_id)
            if candidate and candidate.status == "active":
                auth = candidate
        else:
            auth = self._active_authorization()

        if auth is None:
            return _err("E_AUTHORIZATION_NOT_ACTIVE", "No active authorization is available for scheduling.")

        detail = self._auth_link_summary(auth)
        detail["notice"] = "Exams must be taken within one year from the date of your eligibility notice."
        return {"authorization": detail}

    @tool
    def find_test_centers(self, city: str = "Fresno", state: str = "CA",
                          country: str = "United States", exam_code: str = "GE") -> dict:
        """Find Pearson test centers that deliver the requested exam in an area.

        Args:
            city: City searched.
            state: State searched.
            country: Country searched.
            exam_code: Exam classification served by returned centers.

        Returns:
            A list of test center summaries.
        """
        matches = []
        for center in sorted(self.config.test_centers.values(), key=lambda c: c.test_center_id):
            if (center.city.lower() == city.lower()
                    and center.state.lower() == state.lower()
                    and country.lower() == "united states"
                    and exam_code in center.delivered_exam_codes):
                matches.append(self._center_summary(center))

        if not matches:
            return _err("E_NO_CENTERS", "No test centers were found that deliver this exam in the selected area.")
        return {"test_centers": matches}

    @tool
    def view_available_appointments(self, exam_code: str = "GE",
                                    test_center_id: str = "PPC-FRESNO-CA",
                                    from_date: Optional[str] = None,
                                    to_date: Optional[str] = None,
                                    language: str = "English") -> dict:
        """Show the General Electrician seat calendar at a test center.

        Args:
            exam_code: Exam classification to show seats for.
            test_center_id: Center whose calendar is searched.
            from_date: ISO date range start; defaults to tomorrow and is clamped to the window.
            to_date: ISO date range end; defaults to tomorrow plus 30 days and is clamped to the window.
            language: Exam language preference used on the subsequent review screen.

        Returns:
            Center, exam, authorization window, and the open/unavailable slot list.
        """
        self._release_expired_holds()
        auth = self._linked_authorization(exam_code)
        if auth is None:
            return _err("E_NO_ACTIVE_AUTHORIZATION",
                        "You do not have an active authorization for this exam. "
                        "Please create your profile and link your Authorization to Test first.")
        if auth.status == "expired":
            return _err("E_OUTSIDE_WINDOW",
                        f"You may not schedule outside your eligibility window. "
                        f"Your authorization expires {auth.expires_at[:10]}.")
        if auth.status != "active":
            return _err("E_NO_ACTIVE_AUTHORIZATION",
                        "You do not have an active authorization for this exam.")
        if language not in auth.languages:
            return _err("E_LANGUAGE_UNAVAILABLE",
                        "The requested exam language is not available for this authorization.")

        center = self._center(test_center_id)
        if center is None or exam_code not in center.delivered_exam_codes:
            return _err("E_NO_SLOTS", "No appointment slots are available for this test center and exam.")

        try:
            req_from = _parse_date_str(from_date) if from_date else (self._today() + timedelta(days=1))
            req_to = _parse_date_str(to_date) if to_date else (self._today() + timedelta(days=30))
        except ValueError:
            return _err("E_INVALID_DATE", "Please provide a valid ISO date (YYYY-MM-DD).")

        if req_from > req_to:
            return _err("E_OUTSIDE_WINDOW", "The requested date range is invalid.")

        valid_start = _parse_date_str(auth.valid_from)
        valid_end = _parse_date_str(auth.expires_at[:10])
        eff_from = max(req_from, valid_start)
        eff_to = min(req_to, valid_end)
        if eff_from > eff_to:
            return _err("E_OUTSIDE_WINDOW",
                        f"You may not schedule outside your eligibility window. "
                        f"Your authorization expires {auth.expires_at[:10]}.")

        open_min = _time_to_minutes(center.operating_hours.open)
        close_min = _time_to_minutes(center.operating_hours.close)
        operating = set(center.operating_days)

        slots = []
        for slot in sorted(self.config.appointment_slots.values(),
                           key=lambda s: (s.appointment_date, s.start_time, s.slot_id)):
            if slot.test_center_id != test_center_id or slot.exam_code != exam_code:
                continue
            if slot.status not in ("open", "unavailable"):
                continue
            day = _parse_date_str(slot.appointment_date)
            if day < eff_from or day > eff_to:
                continue
            if _weekday_name(slot.appointment_date) not in operating:
                continue
            start_min = _time_to_minutes(slot.start_time)
            if start_min < open_min or start_min + slot.duration_minutes > close_min:
                continue
            slots.append({
                "slot_id": slot.slot_id,
                "appointment_date": slot.appointment_date,
                "start_time": slot.start_time,
                "duration_minutes": slot.duration_minutes,
                "status": slot.status,
            })

        if not slots:
            return _err("E_NO_SLOTS", "No appointment slots are available in the selected date range for this test center.")

        return {
            "exam_code": exam_code,
            "exam_name": _exam_name(exam_code),
            "duration_minutes": EXAM_INFO.get(exam_code, {}).get("duration_minutes", 0),
            "test_center": self._center_summary(center),
            "authorization_window": {
                "valid_from": auth.valid_from,
                "expires_at": auth.expires_at,
            },
            "slots": slots,
        }

    @tool
    def select_appointment(self, slot_id: str, language: str = "English") -> dict:
        """Place a temporary hold on an open slot and show the review screen.

        Args:
            slot_id: Slot id from view_available_appointments success.
            language: Exam language to review and schedule.

        Returns:
            A hold id and the appointment review object with test-day policies.
        """
        self._release_expired_holds()
        slot = self.config.appointment_slots.get(slot_id)
        if slot is None:
            return _err("E_SLOT_TAKEN", "This appointment time is no longer available. Please choose another seat.")

        auth = self._linked_authorization(slot.exam_code)
        if auth is None:
            return _err("E_NO_ACTIVE_AUTHORIZATION",
                        "You do not have an active authorization for this exam.")
        if auth.status == "expired":
            return _err("E_OUTSIDE_WINDOW",
                        f"You may not schedule outside your eligibility window. "
                        f"Your authorization expires {auth.expires_at[:10]}.")
        if language not in auth.languages:
            return _err("E_LANGUAGE_UNAVAILABLE",
                        "The requested exam language is not available for this authorization.")

        center = self._center(slot.test_center_id)
        if center is None or slot.exam_code not in center.delivered_exam_codes:
            return _err("E_SLOT_TAKEN", "This appointment time is no longer available. Please choose another seat.")

        if _parse_date_str(slot.appointment_date) < _parse_date_str(auth.valid_from) \
                or _parse_date_str(slot.appointment_date) > _parse_date_str(auth.expires_at[:10]):
            return _err("E_OUTSIDE_WINDOW",
                        f"You may not schedule outside your eligibility window. "
                        f"Your authorization expires {auth.expires_at[:10]}.")

        # One current confirmed appointment per authorization.
        for appt in self.config.appointments.values():
            if appt.authorization_id == auth.authorization_id and appt.status == "confirmed" and not self._start_is_past(appt):
                return _err("E_APPOINTMENT_EXISTS",
                            "You already have a confirmed appointment for this authorization. "
                            "Please cancel or reschedule it before selecting a new appointment.")

        if slot.status != "open":
            return _err("E_SLOT_TAKEN", "This appointment time is no longer available. Please choose another seat.")

        profile_id = auth.candidate_profile_id

        # A candidate may change their mind while the previous hold is still live.
        for other in self.config.appointment_slots.values():
            if other.status == "held" and other.held_by_profile_id == profile_id \
                    and other.slot_id != slot_id and other.hold_expires_at:
                if self._now_naive() < _to_naive(other.hold_expires_at):
                    self._release_slot(other)

        self.config.hold_seq += 1
        hold_id = f"hold_{self.config.hold_seq:04d}"
        slot.status = "held"
        slot.hold_id = hold_id
        slot.held_by_profile_id = profile_id
        slot.held_at = self.config.current_time
        slot.hold_expires_at = self._fmt_local(self._now_naive() + timedelta(minutes=15))

        full_center = (
            f"{center.name}, {center.address_1}, {center.city}, {center.state} {center.postal_code}"
        )
        reminders = [
            "You are required to present two forms of original, valid IDs: one primary government-issued "
            "ID with name, photo, and signature, and one secondary ID with name and signature or name and "
            "recent recognizable photo.",
            "The first and last name used to register must match exactly the first and last name on the "
            "IDs presented on test day.",
            "Please arrive early for your exam appointment. Pearson only allows a 30-minute grace period "
            "for late arrivals. Late arrivals may not be admitted and may forfeit exam fees.",
            "No personal items may be taken into the testing room.",
            "You must reschedule or cancel your appointment at least 48 hours prior to your scheduled "
            "exam time to avoid forfeiting your exam fees.",
        ]
        return {
            "hold_id": hold_id,
            "review": {
                "exam": _exam_name(slot.exam_code),
                "date": slot.appointment_date,
                "start_time": slot.start_time,
                "duration": _duration_label(slot.duration_minutes),
                "test_center": full_center,
                "language": language,
                "important_reminders": reminders,
            },
        }

    @tool
    def confirm_appointment(self, hold_id: str) -> dict:
        """Confirm a held appointment into a confirmed booking with email.

        Args:
            hold_id: Hold id returned by select_appointment.

        Returns:
            The confirmed appointment record and the outbound email summary.
        """
        self._release_expired_holds()
        slot = None
        for candidate_slot in self.config.appointment_slots.values():
            if candidate_slot.hold_id == hold_id:
                slot = candidate_slot
                break
        if slot is None:
            return _err("E_HOLD_EXPIRED", "The appointment hold has expired. Please select an available time and confirm again.")
        if slot.status == "confirmed":
            return _err("E_ALREADY_CONFIRMED", "This appointment has already been confirmed.")
        if slot.status != "held":
            return _err("E_HOLD_EXPIRED", "The appointment hold has expired. Please select an available time and confirm again.")
        if not slot.hold_expires_at or self._now_naive() >= _to_naive(slot.hold_expires_at):
            self._release_slot(slot)
            return _err("E_HOLD_EXPIRED", "The appointment hold has expired. Please select an available time and confirm again.")

        auth = self._linked_authorization(slot.exam_code)
        if auth is None or auth.candidate_profile_id != slot.held_by_profile_id:
            return _err("E_HOLD_EXPIRED", "The appointment hold has expired. Please select an available time and confirm again.")
        if auth.status == "expired":
            return _err("E_OUTSIDE_WINDOW",
                        f"You may not schedule outside your eligibility window. "
                        f"Your authorization expires {auth.expires_at[:10]}.")
        if _parse_date_str(slot.appointment_date) < _parse_date_str(auth.valid_from) \
                or _parse_date_str(slot.appointment_date) > _parse_date_str(auth.expires_at[:10]):
            return _err("E_OUTSIDE_WINDOW",
                        f"You may not schedule outside your eligibility window. "
                        f"Your authorization expires {auth.expires_at[:10]}.")

        profile = self.config.candidate_profiles.get(auth.candidate_profile_id)
        if profile is None:
            return _err("E_HOLD_EXPIRED", "The appointment hold has expired. Please select an available time and confirm again.")

        self.config.appointment_seq += 1
        appointment_id = f"apt_{self.config.appointment_seq:04d}"
        confirmation_number = _format_confirmation_number(self.config.appointment_seq)
        appt = Appointment(
            appointment_id=appointment_id,
            confirmation_number=confirmation_number,
            candidate_profile_id=profile.profile_id,
            authorization_id=auth.authorization_id,
            exam_code=slot.exam_code,
            test_center_id=slot.test_center_id,
            appointment_date=slot.appointment_date,
            start_time=slot.start_time,
            duration_minutes=slot.duration_minutes,
            status="confirmed",
            confirmed_at=self.config.current_time,
            confirmation_email_sent_at=self.config.current_time,
        )
        self.config.appointments[appointment_id] = appt
        slot.status = "confirmed"

        center = self._center(slot.test_center_id)
        body = self._confirmation_email_body(profile, center, appt) if center else ""
        msg = self._write_email(profile, "Pearson VUE Appointment Confirmation", body)

        return {
            "appointment": self._appointment_payload(appt, include_confirmed_at=True),
            "email": self._email_summary(msg),
        }

    @tool
    def view_appointments(self, status: str = "confirmed") -> dict:
        """Read confirmed or historical appointments for the signed-in candidate.

        Args:
            status: Filter by appointment status; defaults to confirmed.

        Returns:
            A list of appointment records.
        """
        profile = self._session_profile()
        if profile is None:
            return _err("E_NOT_AUTHENTICATED", "You are not signed in. Please log in to continue.")

        result = []
        for appt in sorted(self.config.appointments.values(),
                           key=lambda a: (a.appointment_date, a.start_time, a.appointment_id)):
            if appt.candidate_profile_id != profile.profile_id:
                continue
            displayed = self._displayed_status(appt)
            if displayed != status:
                continue
            result.append(self._appointment_payload(appt))
        return result

    @tool
    def reschedule_appointment(self, appointment_id: str, new_slot_id: str) -> dict:
        """Move a confirmed appointment to another open slot.

        Args:
            appointment_id: Existing confirmed appointment to move.
            new_slot_id: Open slot id to move to.

        Returns:
            The new confirmed appointment record.
        """
        appt = self.config.appointments.get(appointment_id)
        if appt is None or appt.status != "confirmed":
            return _err("E_NOT_FOUND", "The requested appointment could not be found.")
        if self._start_is_past(appt) or self._within_48h_window(appt):
            return _err("E_WINDOW_48H",
                        "You must reschedule or cancel your appointment at least 48 hours prior to "
                        "your scheduled exam time to avoid forfeiting your exam fees.")

        self._refresh_authorization_statuses()
        auth = self.config.authorizations.get(appt.authorization_id)
        if auth is None or auth.status == "expired":
            return _err("E_OUTSIDE_WINDOW",
                        f"You may not schedule outside your eligibility window. "
                        f"Your authorization expires {(auth.expires_at[:10] if auth else appt.appointment_date)}.")

        new_slot = self.config.appointment_slots.get(new_slot_id)
        if new_slot is None or new_slot.status != "open":
            return _err("E_SLOT_TAKEN", "This appointment time is no longer available. Please choose another seat.")
        if new_slot.exam_code != auth.exam_code:
            return _err("E_SLOT_TAKEN", "This appointment time is no longer available. Please choose another seat.")
        center = self._center(new_slot.test_center_id)
        if center is None or new_slot.exam_code not in center.delivered_exam_codes:
            return _err("E_SLOT_TAKEN", "This appointment time is no longer available. Please choose another seat.")
        if _parse_date_str(new_slot.appointment_date) < _parse_date_str(auth.valid_from) \
                or _parse_date_str(new_slot.appointment_date) > _parse_date_str(auth.expires_at[:10]):
            return _err("E_OUTSIDE_WINDOW",
                        f"You may not schedule outside your eligibility window. "
                        f"Your authorization expires {auth.expires_at[:10]}.")

        old_slot = self._find_slot_for_appointment(appt)
        self._release_slot(old_slot)

        appt.status = "rescheduled"

        self.config.appointment_seq += 1
        new_appointment_id = f"apt_{self.config.appointment_seq:04d}"
        new_appointment = Appointment(
            appointment_id=new_appointment_id,
            confirmation_number=_format_confirmation_number(self.config.appointment_seq),
            candidate_profile_id=appt.candidate_profile_id,
            authorization_id=auth.authorization_id,
            exam_code=new_slot.exam_code,
            test_center_id=new_slot.test_center_id,
            appointment_date=new_slot.appointment_date,
            start_time=new_slot.start_time,
            duration_minutes=new_slot.duration_minutes,
            status="confirmed",
            confirmed_at=self.config.current_time,
            confirmation_email_sent_at=self.config.current_time,
        )
        self.config.appointments[new_appointment_id] = new_appointment
        new_slot.status = "confirmed"
        new_slot.held_by_profile_id = appt.candidate_profile_id

        profile = self.config.candidate_profiles.get(appt.candidate_profile_id)
        if profile is not None and center is not None:
            body = self._reschedule_email_body(profile, center, appt, new_appointment)
            self._write_email(profile, "Pearson VUE Appointment Reschedule Confirmation", body)

        return {"appointment": self._appointment_payload(new_appointment, include_confirmed_at=True)}

    @tool
    def cancel_appointment(self, appointment_id: str) -> dict:
        """Cancel a confirmed appointment and release its seat.

        Args:
            appointment_id: Existing confirmed appointment to cancel.

        Returns:
            The cancelled appointment record.
        """
        appt = self.config.appointments.get(appointment_id)
        if appt is None or appt.status != "confirmed":
            return _err("E_NOT_FOUND", "The requested appointment could not be found.")
        if self._start_is_past(appt) or self._within_48h_window(appt):
            return _err("E_WINDOW_48H",
                        "You must reschedule or cancel your appointment at least 48 hours prior to "
                        "your scheduled exam time to avoid forfeiting your exam fees.")

        slot = self._find_slot_for_appointment(appt)
        self._release_slot(slot)

        appt.status = "cancelled"

        profile = self.config.candidate_profiles.get(appt.candidate_profile_id)
        center = self._center(appt.test_center_id)
        if profile is not None and center is not None:
            body = self._cancellation_email_body(profile, center, appt)
            self._write_email(profile, "Pearson VUE Appointment Cancellation Confirmation", body)

        return {"appointment": self._appointment_payload(appt, include_confirmed_at=True)}


TOOL_CLASS = CaliforniaEcuPearsonVueScheduler
