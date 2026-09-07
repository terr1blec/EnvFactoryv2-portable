"""Prometric SHRM-CP Candidate Scheduler (State College, PA).

Candidate-side reproduction of Prometric's SHRM-CP appointment scheduler.
Ralph Bennett starts from the inbound SHRM Authorization-to-Test email,
verifies his Eligibility ID and last-name prefix, locates the State College,
PA Prometric center, browses live seats in his December 1, 2026 to
February 15, 2027 testing window, holds an open slot, confirms the
appointment, and can later read, reschedule, or cancel it.
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_EST = timezone(timedelta(hours=-5))

PROFILE_ID = "PROF-RB-001"
AUTHORIZATION_ID = "ATT-SHRMCP-037642"
CENTER_ID = "PTC-STATE-COLLEGE-PA"
ATT_MESSAGE_ID = "msg_att_037642"
CANDIDATE_EMAIL = "ralph.bennett@example.com"
EXAM_CODE = "SHRMCP"
EXAM_NAME = "SHRM Certified Professional (SHRM-CP)"
TESTING_WINDOW_LABEL = "December 1, 2026 – February 15, 2027 Testing Window"
TESTING_WINDOW_TEXT = "December 1, 2026 – February 15, 2027"
VALID_FROM = "2026-12-01"
EXPIRES_AT = "2027-02-15T23:59:59-05:00"
ATT_ISSUED_AT = "2026-11-24T10:02:00-05:00"
PROFILE_CREATED_AT = "2026-11-10T14:30:00-05:00"
DURATION_MINUTES = 240
CENTER_PHONE = "888.736.0134"
CENTER_NAME = "Prometric Test Center"
CENTER_FACILITY = "Calder Square II"
CENTER_ADDRESS = "204 E Calder Way, Suite 206 A&B"
CENTER_CITY = "State College"
CENTER_STATE = "PA"
CENTER_POSTAL = "16801"
CENTER_TIMEZONE = "America/New_York"
CENTER_PHONE_LOCAL = "(814) 996-4109"

_US_COUNTRY_VALUES = ("united states", "us", "usa", "u.s.", "u.s.a.")


# ---------------------------------------------------------------------------
# Deterministic parsing helpers
# ---------------------------------------------------------------------------
def _parse_datetime(value: str) -> datetime:
    v = value.strip()
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    dt = datetime.fromisoformat(v)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_EST)
    return dt


def _parse_date_or_none(value: Optional[str]):
    if value is None:
        return None
    v = value.strip()
    if not v:
        return None
    try:
        return date.fromisoformat(v)
    except (TypeError, ValueError):
        return None


def _hhmm_to_minutes(value: str) -> int:
    hh, mm = value.split(":")
    return int(hh) * 60 + int(mm)


def _slot_local_datetime(appointment_date: str, start_time: str) -> datetime:
    d = date.fromisoformat(appointment_date)
    t = time.fromisoformat(start_time)
    return datetime.combine(d, t, tzinfo=_EST)


# ---------------------------------------------------------------------------
# Database Schema (Pydantic v2 models)
# ---------------------------------------------------------------------------
class CandidateProfile(BaseModel):
    """Seeded identity record for the single candidate, Ralph Bennett."""

    profile_id: str = Field(..., description="Internal candidate key; fixed value PROF-RB-001.")
    first_name: str = Field(..., description="First name exactly as shown on the ATT letter and ID.")
    last_name: str = Field(..., description="Last name exactly as shown on the ATT letter; first four letters are used for verification.")
    email: str = Field(..., description="Mailbox owner who received the ATT and receives Prometric confirmations.")
    phone: str = Field(..., description="Contact phone captured in the Prometric profile.")
    created_at: str = Field(..., description="ISO datetime when the profile was created, pre-scenario.")


class AuthorizationToTest(BaseModel):
    """Record of the SHRM approval and ATT letter; gates scheduling."""

    authorization_id: str = Field(..., description="Internal ATT record key; fixed value ATT-SHRMCP-037642.")
    eligibility_id: str = Field(
        ..., pattern=r"^SHRMAPP[0-9]{6}$",
        description="Eligibility ID printed on the ATT letter, formatted SHRMAPP followed by six digits.",
    )
    candidate_profile_id: str = Field(..., description="Foreign key to the owning CandidateProfile.")
    exam_code: str = Field(..., description="Authorized exam code, SHRMCP for SHRM-CP.")
    exam_name: str = Field(..., description="Display name of the authorized exam.")
    testing_window_label: str = Field(..., description="Published ATT window label.")
    valid_from: str = Field(..., description="Window open date; earliest schedulable date.")
    expires_at: str = Field(..., description="Window close datetime; no appointment may be created after this.")
    att_issued_at: str = Field(..., description="ISO datetime when SHRM emailed the ATT letter.")
    status: str = Field(default="active", description="Effective eligibility status: active or expired.")


class TestCenter(BaseModel):
    """Physical Prometric test center owning the seeded SHRM-CP calendar."""

    test_center_id: str = Field(..., description="Stable center identifier; fixed value PTC-STATE-COLLEGE-PA.")
    name: str = Field(..., description="Display center name.")
    facility_name: str = Field(..., description="Building name used in directions.")
    address_1: str = Field(..., description="Street address of the center.")
    city: str = Field(..., description="City.")
    state: str = Field(..., description="State code.")
    postal_code: str = Field(..., description="ZIP code.")
    phone: str = Field(..., description="Center phone number.")
    timezone: str = Field(..., description="IANA timezone; all local appointment times use this zone.")
    operating_days: List[str] = Field(..., description="Days on which seats are offered.")
    operating_hours: Dict[str, str] = Field(
        default={"open": "08:00", "close": "18:00"},
        description="Local open and close times; a slot start plus duration must fit inside.",
    )


class AppointmentSlot(BaseModel):
    """A selectable seat on the center's SHRM-CP calendar."""

    slot_id: str = Field(..., description="Generated slot key returned by view_available_appointments.")
    test_center_id: str = Field(..., description="Owning TestCenter id.")
    exam_code: str = Field(..., description="Exam served by the seat.")
    appointment_date: str = Field(..., description="Local seat date in YYYY-MM-DD.")
    start_time: str = Field(..., description="Local start time in HH:MM.")
    duration_minutes: int = Field(default=DURATION_MINUTES, ge=0, description="Appointment block length in minutes.")
    status: str = Field(default="open", description="Seat lifecycle: open, held, confirmed, or unavailable.")


class Appointment(BaseModel):
    """The confirmed booking carrying the 16-digit Prometric confirmation number."""

    appointment_id: str = Field(..., description="Appointment key generated at confirmation.")
    confirmation_number: str = Field(
        default="0000000000000000", pattern=r"^[0-9]{16}$",
        description="Unique 16-digit Prometric confirmation number.",
    )
    candidate_profile_id: str = Field(..., description="Foreign key to the booked candidate profile.")
    authorization_id: str = Field(..., description="Foreign key to the AuthorizationToTest used to book.")
    exam_code: str = Field(..., description="Booked exam code.")
    exam_name: str = Field(..., description="Display exam name copied from the authorization.")
    test_center_id: str = Field(..., description="Foreign key to the TestCenter holding the appointment.")
    appointment_date: str = Field(..., description="Booked local date in YYYY-MM-DD, inside the ATT window.")
    start_time: str = Field(..., description="Booked local start time in HH:MM.")
    duration_minutes: int = Field(default=DURATION_MINUTES, ge=0, description="Booked block length in minutes.")
    status: str = Field(default="confirmed", description="Lifecycle: confirmed, rescheduled, cancelled, or completed.")
    confirmed_at: str = Field(..., description="ISO datetime when the booking was completed.")
    confirmation_email_sent_at: str = Field(..., description="ISO datetime when Prometric auto-emailed confirmation.")


class EmailMessage(BaseModel):
    """Mailbox record for the ATT letter or a Prometric outbound message."""

    message_id: str = Field(..., description="Mail record key.")
    mailbox_owner: str = Field(..., description="Owning mailbox, always the candidate email.")
    direction: str = Field(..., description="inbound for the SHRM ATT letter; outbound for Prometric messages.")
    from_name: str = Field(..., description="Display sender name.")
    from_address: str = Field(..., description="Sender email address.")
    to: str = Field(..., description="Recipient address, equal to the mailbox owner.")
    subject: str = Field(..., description="Message subject line.")
    body: str = Field(..., description="Full composed letter or notification body.")
    sent_at: str = Field(..., description="ISO datetime the message was sent.")
    read: bool = Field(default=False, description="Whether the message has been read through view_att_email.")


class SchedulingSession(BaseModel):
    """Open 60-minute scheduling session created by begin_scheduling_session."""

    token: str = Field(..., description="Session token returned to the caller.")
    authorization_id: str = Field(..., description="Authorization whose eligibility opened the session.")
    opened_at: str = Field(..., description="ISO datetime the session opened.")
    expires_at: str = Field(..., description="ISO datetime the session expires (60 minutes after opening).")


class AppointmentHold(BaseModel):
    """Temporary 15-minute hold placed on an open slot by select_appointment."""

    hold_id: str = Field(..., description="Hold identifier consumed by confirm_appointment.")
    slot_id: str = Field(..., description="Identifier of the held slot.")
    authorization_id: str = Field(..., description="Authorization that placed the hold.")
    created_at: str = Field(..., description="ISO datetime the hold was placed.")
    expires_at: str = Field(..., description="ISO datetime the hold expires (15 minutes after creation).")
    status: str = Field(default="active", description="Hold lifecycle: active, expired, or consumed.")


# ---------------------------------------------------------------------------
# Seed factories
# ---------------------------------------------------------------------------
def _seed_candidate_profiles() -> Dict[str, CandidateProfile]:
    return {
        PROFILE_ID: CandidateProfile(
            profile_id=PROFILE_ID,
            first_name="Ralph",
            last_name="Bennett",
            email=CANDIDATE_EMAIL,
            phone="(814) 555-0167",
            created_at=PROFILE_CREATED_AT,
        )
    }


def _seed_authorizations() -> Dict[str, AuthorizationToTest]:
    return {
        AUTHORIZATION_ID: AuthorizationToTest(
            authorization_id=AUTHORIZATION_ID,
            eligibility_id="SHRMAPP037642",
            candidate_profile_id=PROFILE_ID,
            exam_code=EXAM_CODE,
            exam_name=EXAM_NAME,
            testing_window_label=TESTING_WINDOW_LABEL,
            valid_from=VALID_FROM,
            expires_at=EXPIRES_AT,
            att_issued_at=ATT_ISSUED_AT,
            status="active",
        )
    }


def _seed_test_centers() -> Dict[str, TestCenter]:
    return {
        CENTER_ID: TestCenter(
            test_center_id=CENTER_ID,
            name=CENTER_NAME,
            facility_name=CENTER_FACILITY,
            address_1=CENTER_ADDRESS,
            city=CENTER_CITY,
            state=CENTER_STATE,
            postal_code=CENTER_POSTAL,
            phone=CENTER_PHONE_LOCAL,
            timezone=CENTER_TIMEZONE,
            operating_days=["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"],
            operating_hours={"open": "08:00", "close": "18:00"},
        )
    }


_SLOT_SEEDS = [
    ("2026-12-05", "09:00", "open"),
    ("2026-12-05", "13:00", "open"),
    ("2026-12-07", "09:00", "open"),
    ("2026-12-07", "13:00", "unavailable"),
    ("2026-12-08", "09:00", "open"),
    ("2026-12-09", "09:00", "open"),
    ("2026-12-09", "13:00", "open"),
    ("2026-12-12", "09:00", "open"),
    ("2026-12-14", "09:00", "open"),
    ("2026-12-14", "13:00", "open"),
    ("2026-12-15", "09:00", "unavailable"),
    ("2026-12-16", "09:00", "open"),
    ("2026-12-19", "09:00", "open"),
    ("2027-01-04", "09:00", "open"),
    ("2027-01-05", "13:00", "open"),
    ("2027-01-11", "09:00", "open"),
    ("2027-01-18", "09:00", "open"),
    ("2027-02-01", "09:00", "open"),
    ("2027-02-01", "13:00", "open"),
]


def _seed_appointment_slots() -> Dict[str, AppointmentSlot]:
    slots: Dict[str, AppointmentSlot] = {}
    for index, (appointment_date, start_time, status) in enumerate(_SLOT_SEEDS, start=1):
        slot_id = f"slot_d{index:02d}"
        slots[slot_id] = AppointmentSlot(
            slot_id=slot_id,
            test_center_id=CENTER_ID,
            exam_code=EXAM_CODE,
            appointment_date=appointment_date,
            start_time=start_time,
            duration_minutes=DURATION_MINUTES,
            status=status,
        )
    return slots


def _seed_email_messages() -> Dict[str, EmailMessage]:
    att_body = (
        "Congratulations, Ralph Bennett. Your application for the SHRM Certified Professional "
        "(SHRM-CP) exam has been approved. Your Eligibility ID is SHRMAPP037642. You are "
        "authorized to test during the December 1, 2026 – February 15, 2027 testing window. "
        "To schedule your in-person exam, go to prometric.com/shrm or call 888.736.0134. "
        "You will need your Eligibility ID and the first four letters of your last name. "
        "On test day, present a valid, non-expired government-issued ID with your photo and "
        "signature; the name must match the name on this letter."
    )
    return {
        ATT_MESSAGE_ID: EmailMessage(
            message_id=ATT_MESSAGE_ID,
            mailbox_owner=CANDIDATE_EMAIL,
            direction="inbound",
            from_name="SHRM Certification",
            from_address="noreply@shrm.org",
            to=CANDIDATE_EMAIL,
            subject="Authorization to Test (ATT) — SHRM-CP Certification Exam",
            body=att_body,
            sent_at=ATT_ISSUED_AT,
            read=False,
        )
    }


class PrometricSchedulerState(BaseModel):
    """Top-level scenario model holding the complete scheduler state."""

    current_time: str = Field(default="2026-12-04T09:00:00-05:00", description="Current time as an ISO-8601 string.")
    candidate_profiles: Dict[str, CandidateProfile] = Field(
        default_factory=_seed_candidate_profiles,
        description="Candidate profiles keyed by profile id.",
    )
    authorizations: Dict[str, AuthorizationToTest] = Field(
        default_factory=_seed_authorizations,
        description="Authorization-to-Test records keyed by authorization id.",
    )
    test_centers: Dict[str, TestCenter] = Field(
        default_factory=_seed_test_centers,
        description="Prometric test centers keyed by center id.",
    )
    appointment_slots: Dict[str, AppointmentSlot] = Field(
        default_factory=_seed_appointment_slots,
        description="Seeded appointment slots keyed by slot id.",
    )
    appointments: Dict[str, Appointment] = Field(
        default={},
        description="Confirmed/rescheduled/cancelled appointments keyed by appointment id.",
    )
    email_messages: Dict[str, EmailMessage] = Field(
        default_factory=_seed_email_messages,
        description="Mailbox email records keyed by message id.",
    )
    active_session: Optional[SchedulingSession] = Field(
        default=None, description="Currently open scheduling session, if any."
    )
    holds: Dict[str, AppointmentHold] = Field(
        default={},
        description="Active/expired/consumed slot holds keyed by hold id.",
    )
    session_counter: int = Field(default=0, ge=0, description="Counter for deterministic session tokens.")
    hold_counter: int = Field(default=0, ge=0, description="Counter for deterministic hold ids.")
    appointment_counter: int = Field(default=0, ge=0, description="Counter for deterministic appointment keys and confirmation numbers.")
    message_counter: int = Field(default=0, ge=0, description="Counter for deterministic outbound message ids.")


DATABASE_SCHEMA = [
    CandidateProfile,
    AuthorizationToTest,
    TestCenter,
    AppointmentSlot,
    Appointment,
    EmailMessage,
    SchedulingSession,
    AppointmentHold,
    PrometricSchedulerState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
def _refusal(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


class PrometricSHRMCandidateScheduler:
    """Prometric SHRM-CP appointment scheduler for the State College, PA center."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PrometricSchedulerState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_datetime(self.config.current_time)

    def _session_is_active(self) -> bool:
        session = self.config.active_session
        if session is None:
            return False
        return _parse_datetime(session.expires_at) > self._now()

    def _session_auth(self) -> Optional[AuthorizationToTest]:
        session = self.config.active_session
        if session is None:
            return None
        return self.config.authorizations.get(session.authorization_id)

    def _auth_status(self, auth: AuthorizationToTest) -> str:
        if self._now() >= _parse_datetime(auth.expires_at):
            return "expired"
        return auth.status

    def _candidate_name(self, profile_id: str) -> str:
        profile = self.config.candidate_profiles[profile_id]
        return f"{profile.first_name} {profile.last_name}"

    def _slot_is_future(self, slot: AppointmentSlot) -> bool:
        return _slot_local_datetime(slot.appointment_date, slot.start_time) > self._now()

    def _slot_fits_center(self, slot: AppointmentSlot, center: TestCenter) -> bool:
        weekday_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        slot_date = _parse_date_or_none(slot.appointment_date)
        if slot_date is None or weekday_names[slot_date.weekday()] not in center.operating_days:
            return False
        start_min = _hhmm_to_minutes(slot.start_time)
        open_min = _hhmm_to_minutes(center.operating_hours.get("open", "08:00"))
        close_min = _hhmm_to_minutes(center.operating_hours.get("close", "18:00"))
        return open_min <= start_min and (start_min + slot.duration_minutes) <= close_min

    def _presented_status(self, apt: Appointment) -> str:
        if apt.status == "confirmed":
            if _slot_local_datetime(apt.appointment_date, apt.start_time) < self._now():
                return "completed"
        return apt.status

    def _slot_is_past(self, apt: Appointment) -> bool:
        return _slot_local_datetime(apt.appointment_date, apt.start_time) < self._now()

    def _has_current_confirmed(self, auth: AuthorizationToTest) -> bool:
        for apt in self.config.appointments.values():
            if apt.authorization_id == auth.authorization_id and apt.status == "confirmed" and not self._slot_is_past(apt):
                return True
        return False

    def _release_expired_holds(self) -> None:
        now = self._now()
        for hold in list(self.config.holds.values()):
            if hold.status == "active" and _parse_datetime(hold.expires_at) <= now:
                slot = self.config.appointment_slots.get(hold.slot_id)
                if slot is not None and slot.status == "held":
                    slot.status = "open"
                hold.status = "expired"

    def _slot_for_appointment(self, apt: Appointment) -> Optional[AppointmentSlot]:
        for slot in self.config.appointment_slots.values():
            if (
                slot.test_center_id == apt.test_center_id
                and slot.exam_code == apt.exam_code
                and slot.appointment_date == apt.appointment_date
                and slot.start_time == apt.start_time
                and slot.status in ("held", "confirmed")
            ):
                return slot
        return None

    def _create_confirmed_appointment(self, auth: AuthorizationToTest, slot: AppointmentSlot) -> Appointment:
        self.config.appointment_counter += 1
        n = self.config.appointment_counter
        appointment_id = f"apt_{n:06d}"
        confirmation_number = str(7000000000000000 + n)
        apt = Appointment(
            appointment_id=appointment_id,
            confirmation_number=confirmation_number,
            candidate_profile_id=auth.candidate_profile_id,
            authorization_id=auth.authorization_id,
            exam_code=auth.exam_code,
            exam_name=auth.exam_name,
            test_center_id=slot.test_center_id,
            appointment_date=slot.appointment_date,
            start_time=slot.start_time,
            duration_minutes=DURATION_MINUTES,
            status="confirmed",
            confirmed_at=self.config.current_time,
            confirmation_email_sent_at=self.config.current_time,
        )
        self.config.appointments[appointment_id] = apt
        return apt

    def _write_outbound_email(self, prefix: str, subject: str, body: str) -> EmailMessage:
        self.config.message_counter += 1
        message_id = f"{prefix}_{self.config.message_counter:05d}"
        msg = EmailMessage(
            message_id=message_id,
            mailbox_owner=CANDIDATE_EMAIL,
            direction="outbound",
            from_name="Prometric",
            from_address="donotreply@prometric.com",
            to=CANDIDATE_EMAIL,
            subject=subject,
            body=body,
            sent_at=self.config.current_time,
            read=False,
        )
        self.config.email_messages[message_id] = msg
        return msg

    def _center_full_line(self, test_center_id: str) -> str:
        center = self.config.test_centers[test_center_id]
        return (
            f"{center.name}, {center.facility_name}, {center.address_1}, "
            f"{center.city}, {center.state} {center.postal_code}"
        )

    def _center_short_line(self, test_center_id: str) -> str:
        center = self.config.test_centers[test_center_id]
        return f"{center.name}, {center.address_1}, {center.city}, {center.state} {center.postal_code}"

    def _center_nested(self, test_center_id: str) -> dict:
        center = self.config.test_centers[test_center_id]
        return {
            "name": center.name,
            "address_1": center.address_1,
            "city": center.city,
            "state": center.state,
            "postal_code": center.postal_code,
        }

    def _appointment_output(self, apt: Appointment) -> dict:
        return {
            "appointment_id": apt.appointment_id,
            "confirmation_number": apt.confirmation_number,
            "exam_code": apt.exam_code,
            "exam_name": apt.exam_name,
            "appointment_date": apt.appointment_date,
            "start_time": apt.start_time,
            "duration_minutes": apt.duration_minutes,
            "test_center": self._center_nested(apt.test_center_id),
            "status": apt.status,
            "confirmed_at": apt.confirmed_at,
        }

    def _appointment_view(self, apt: Appointment) -> dict:
        return {
            "appointment_id": apt.appointment_id,
            "confirmation_number": apt.confirmation_number,
            "exam_code": apt.exam_code,
            "exam_name": apt.exam_name,
            "appointment_date": apt.appointment_date,
            "start_time": apt.start_time,
            "duration_minutes": apt.duration_minutes,
            "test_center": self._center_short_line(apt.test_center_id),
            "status": self._presented_status(apt),
        }

    def _email_summary(self, msg: EmailMessage) -> dict:
        return {
            "message_id": msg.message_id,
            "direction": msg.direction,
            "from_name": msg.from_name,
            "from_address": msg.from_address,
            "subject": msg.subject,
            "sent_at": msg.sent_at,
        }

    def _confirmation_body(self, apt: Appointment) -> str:
        profile = self.config.candidate_profiles[apt.candidate_profile_id]
        center = self.config.test_centers[apt.test_center_id]
        return (
            f"Dear {profile.first_name} {profile.last_name},\n\n"
            f"Your appointment for the {apt.exam_name} is confirmed.\n\n"
            f"Confirmation Number: {apt.confirmation_number}\n"
            f"Exam: {apt.exam_name}\n"
            f"Date: {apt.appointment_date}\n"
            f"Start Time: {apt.start_time} ({center.timezone})\n"
            f"Test Center: {self._center_full_line(apt.test_center_id)}\n\n"
            "Please arrive at least 30 minutes before your scheduled appointment and bring a "
            "valid, non-expired government-issued ID in Latin characters with your current photo "
            "and signature. The name on your ID must match the name on your ATT letter and "
            f"scheduling record.\n\nTo reschedule or cancel, visit prometric.com/shrm or call {CENTER_PHONE}."
        )

    def _cancellation_body(self, apt: Appointment, fee: float) -> str:
        profile = self.config.candidate_profiles[apt.candidate_profile_id]
        return (
            f"Dear {profile.first_name} {profile.last_name},\n\n"
            f"Your appointment for the {apt.exam_name} has been cancelled.\n\n"
            f"Confirmation Number: {apt.confirmation_number}\n"
            f"Exam: {apt.exam_name}\n"
            f"Original Date: {apt.appointment_date}\n"
            f"Original Start Time: {apt.start_time}\n"
            f"Test Center: {self._center_full_line(apt.test_center_id)}\n\n"
            f"A ${fee:.2f} cancellation fee applies to this cancellation as described in your "
            f"cancellation notice.\n\nTo schedule a new appointment, visit prometric.com/shrm or call {CENTER_PHONE}."
        )

    def _days_until_appointment(self, apt: Appointment) -> int:
        apt_date = _parse_date_or_none(apt.appointment_date)
        if apt_date is None:
            return 0
        return (apt_date - self._now().date()).days

    # ------------------------------------------------------------------
    # Agent tools
    # ------------------------------------------------------------------
    @tool
    def view_att_email(self, message_id: Optional[str] = None) -> dict:
        """Read Ralph's ATT email or another mailbox message and mark it read.

        Args:
            message_id: Optional message key; omitted or null selects the inbound ATT letter.

        Returns:
            The EmailMessage object with its full body and read flag.
        """
        key = None
        if message_id is not None and str(message_id).strip():
            key = str(message_id).strip()
            msg = self.config.email_messages.get(key)
            if msg is None or msg.mailbox_owner != CANDIDATE_EMAIL:
                return _refusal("E_MESSAGE_NOT_FOUND", "No message with that identifier exists in this mailbox.")
        else:
            key = ATT_MESSAGE_ID
            msg = self.config.email_messages.get(key)
            if msg is None:
                return _refusal("E_MESSAGE_NOT_FOUND", "No message with that identifier exists in this mailbox.")
        msg.read = True
        return {"message": msg.model_dump()}

    @tool
    def begin_scheduling_session(self, eligibility_id: str, first_four_last_name: str) -> dict:
        """Verify the ATT eligibility and open a 60-minute scheduling session.

        Args:
            eligibility_id: Eligibility ID from the ATT letter, e.g. SHRMAPP037642.
            first_four_last_name: First four letters of the last name as shown on the ATT letter.

        Returns:
            The session token and authorization summary on success, or an error envelope.
        """
        target = str(eligibility_id or "").strip()
        auth = None
        for aid in sorted(self.config.authorizations.keys()):
            candidate = self.config.authorizations[aid]
            if candidate.eligibility_id == target:
                auth = candidate
                break
        if auth is None:
            return _refusal("E_ELIGIBILITY_NOT_FOUND", "No authorization was found for that Eligibility ID.")
        profile = self.config.candidate_profiles[auth.candidate_profile_id]
        expected = profile.last_name[:4].upper()
        if str(first_four_last_name or "").strip().upper() != expected:
            return _refusal("E_NAME_MISMATCH", "The first four letters of the last name do not match the ATT record.")
        if self._auth_status(auth) != "active":
            return _refusal(
                "E_AUTHORIZATION_EXPIRED",
                "This authorization has expired. Scheduling is no longer available with this Eligibility ID.",
            )
        self.config.session_counter += 1
        token = f"sess_{self.config.session_counter:05d}"
        now = self._now()
        expires = now + timedelta(minutes=60)
        self.config.active_session = SchedulingSession(
            token=token,
            authorization_id=auth.authorization_id,
            opened_at=now.isoformat(),
            expires_at=expires.isoformat(),
        )
        return {
            "session": {"token": token, "expires_at": expires.isoformat()},
            "authorization": {
                "authorization_id": auth.authorization_id,
                "eligibility_id": auth.eligibility_id,
                "exam_code": auth.exam_code,
                "exam_name": auth.exam_name,
                "testing_window_label": auth.testing_window_label,
                "valid_from": auth.valid_from,
                "expires_at": auth.expires_at,
                "candidate_name": self._candidate_name(auth.candidate_profile_id),
                "status": "active",
            },
        }

    @tool
    def find_test_centers(
        self,
        city: str = CENTER_CITY,
        state: str = CENTER_STATE,
        country: str = "United States",
        exam_code: str = EXAM_CODE,
    ) -> dict:
        """Locate authorized Prometric test centers delivering the requested exam.

        Args:
            city: Location city used in the center search.
            state: Location state code used in the center search.
            country: Location country used in the center search.
            exam_code: Exam whose authorized centers are returned.

        Returns:
            A list of matching test-center summaries, or an error envelope.
        """
        if not self._session_is_active():
            return _refusal(
                "E_SESSION_REQUIRED",
                "A scheduling session is required. Use begin_scheduling_session to verify your eligibility first.",
            )
        country_value = str(country or "").strip().lower()
        results = []
        for cid in sorted(self.config.test_centers.keys()):
            center = self.config.test_centers[cid]
            if (
                center.city.strip().lower() != str(city or "").strip().lower()
                or center.state.strip().upper() != str(state or "").strip().upper()
                or country_value not in _US_COUNTRY_VALUES
            ):
                continue
            delivers_exam = any(
                slot.test_center_id == cid and slot.exam_code == str(exam_code or "")
                for slot in self.config.appointment_slots.values()
            )
            if not delivers_exam:
                continue
            results.append(
                {
                    "test_center_id": center.test_center_id,
                    "name": center.name,
                    "facility_name": center.facility_name,
                    "address_1": center.address_1,
                    "city": center.city,
                    "state": center.state,
                    "postal_code": center.postal_code,
                    "phone": center.phone,
                    "timezone": center.timezone,
                    "exam_code": str(exam_code or ""),
                }
            )
        if not results:
            return _refusal("E_NO_CENTERS", "No authorized test centers were found for that exam and location.")
        return {"test_centers": results}

    @tool
    def view_available_appointments(
        self,
        exam_code: str = EXAM_CODE,
        test_center_id: str = CENTER_ID,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
    ) -> dict:
        """Browse live appointment slots inside Ralph's authorized testing window.

        Args:
            exam_code: Exam code whose slots are returned.
            test_center_id: Test center whose calendar is browsed.
            from_date: First date in YYYY-MM-DD to show; omitted means tomorrow.
            to_date: Last date in YYYY-MM-DD to show; omitted means tomorrow plus 60 days.

        Returns:
            Exam/center/window summary and the slot list, or an error envelope.
        """
        if not self._session_is_active():
            return _refusal(
                "E_SESSION_REQUIRED",
                "A scheduling session is required. Use begin_scheduling_session to verify your eligibility first.",
            )
        auth = self._session_auth()
        if auth is None or self._auth_status(auth) != "active" or auth.exam_code != str(exam_code or ""):
            return _refusal(
                "E_AUTHORIZATION_NOT_ACTIVE",
                "The authorization for this exam is not active or does not match this exam.",
            )
        center = self.config.test_centers.get(str(test_center_id or ""))
        if center is None:
            return _refusal("E_NO_SLOTS", "No appointment slots are available for that test center and exam.")

        self._release_expired_holds()

        today = self._now().date()
        window_start = _parse_date_or_none(auth.valid_from)
        window_end = _parse_datetime(auth.expires_at).date()

        from_d = _parse_date_or_none(from_date)
        if from_date is not None and str(from_date).strip() and from_d is None:
            return _refusal(
                "E_OUTSIDE_WINDOW",
                "The requested appointment range is invalid or outside the authorized testing window.",
            )
        if from_d is None:
            from_d = today + timedelta(days=1)
        to_d = _parse_date_or_none(to_date)
        if to_date is not None and str(to_date).strip() and to_d is None:
            return _refusal(
                "E_OUTSIDE_WINDOW",
                "The requested appointment range is invalid or outside the authorized testing window.",
            )
        if to_d is None:
            to_d = today + timedelta(days=61)

        if window_start is None:
            window_start = today
        eff_from = max(from_d, window_start)
        eff_to = min(to_d, window_end)
        if eff_from > eff_to:
            return _refusal("E_OUTSIDE_WINDOW", "The requested appointment range is outside the authorized testing window.")

        slots = []
        for sid in sorted(self.config.appointment_slots.keys()):
            slot = self.config.appointment_slots[sid]
            if slot.test_center_id != center.test_center_id or slot.exam_code != str(exam_code or ""):
                continue
            slot_date = _parse_date_or_none(slot.appointment_date)
            if slot_date is None or slot_date < eff_from or slot_date > eff_to:
                continue
            if not self._slot_is_future(slot):
                continue
            if not self._slot_fits_center(slot, center):
                continue
            slots.append(
                {
                    "slot_id": slot.slot_id,
                    "appointment_date": slot.appointment_date,
                    "start_time": slot.start_time,
                    "duration_minutes": slot.duration_minutes,
                    "status": slot.status,
                }
            )
        slots.sort(key=lambda item: (item["appointment_date"], item["start_time"], item["slot_id"]))
        if not slots:
            return _refusal("E_NO_SLOTS", "No appointment slots are available in the requested range.")
        return {
            "exam_code": str(exam_code or ""),
            "exam_name": auth.exam_name,
            "duration_minutes": DURATION_MINUTES,
            "test_center": self._center_nested(center.test_center_id),
            "authorization_window": {"valid_from": auth.valid_from, "expires_at": auth.expires_at},
            "slots": slots,
        }

    @tool
    def select_appointment(self, slot_id: str) -> dict:
        """Place a temporary 15-minute hold on an open slot and show the review screen.

        Args:
            slot_id: Identifier of an open slot returned by view_available_appointments.

        Returns:
            The hold id and review object, or an error envelope.
        """
        if not self._session_is_active():
            return _refusal(
                "E_SESSION_REQUIRED",
                "A scheduling session is required. Use begin_scheduling_session to verify your eligibility first.",
            )
        auth = self._session_auth()
        if auth is None or self._auth_status(auth) != "active":
            return _refusal(
                "E_AUTHORIZATION_NOT_ACTIVE",
                "The authorization for this exam is not active. You cannot schedule at this time.",
            )
        if self._has_current_confirmed(auth):
            return _refusal(
                "E_ALREADY_SCHEDULED",
                "You already have a confirmed appointment for this authorization. Reschedule or cancel it before booking another.",
            )

        self._release_expired_holds()

        slot = self.config.appointment_slots.get(str(slot_id or ""))
        if (
            slot is None
            or slot.test_center_id != CENTER_ID
            or slot.exam_code != auth.exam_code
            or slot.status != "open"
        ):
            return _refusal("E_SLOT_TAKEN", "This appointment time is no longer available. Please select another seat.")
        if not self._slot_is_future(slot):
            return _refusal("E_SLOT_TAKEN", "This appointment time is no longer available. Please select another seat.")

        slot_date = _parse_date_or_none(slot.appointment_date)
        window_start = _parse_date_or_none(auth.valid_from)
        window_end = _parse_datetime(auth.expires_at).date()
        if slot_date is None or window_start is None or slot_date < window_start or slot_date > window_end:
            return _refusal("E_OUTSIDE_WINDOW", "This appointment time is outside your authorized testing window.")

        slot.status = "held"
        self.config.hold_counter += 1
        hold_id = f"hold_{self.config.hold_counter:04d}"
        now = self._now()
        hold = AppointmentHold(
            hold_id=hold_id,
            slot_id=slot.slot_id,
            authorization_id=auth.authorization_id,
            created_at=now.isoformat(),
            expires_at=(now + timedelta(minutes=15)).isoformat(),
            status="active",
        )
        self.config.holds[hold_id] = hold

        profile = self.config.candidate_profiles[auth.candidate_profile_id]
        review = {
            "candidate_name": f"{profile.first_name} {profile.last_name}",
            "exam": auth.exam_name,
            "appointment_date": slot.appointment_date,
            "start_time": slot.start_time,
            "duration": "4 hours (3 hours 40 minutes of testing time)",
            "test_center": self._center_full_line(slot.test_center_id),
            "timezone": self.config.test_centers[slot.test_center_id].timezone,
            "testing_window": auth.testing_window_label.replace(" Testing Window", ""),
            "test_day_reminders": [
                "Bring a valid, non-expired government-issued ID in Latin characters with a current photo and signature.",
                "The name on your ID must match the name on your ATT letter and scheduling record.",
                "Arrive at least 30 minutes before your scheduled appointment time.",
                "No-show or cancellation inside 5 days forfeits all examination fees.",
            ],
        }
        return {"hold_id": hold_id, "review": review}

    @tool
    def confirm_appointment(self, hold_id: str) -> dict:
        """Complete the booking for a held slot and issue the confirmation.

        Args:
            hold_id: Identifier returned by select_appointment for the held slot.

        Returns:
            The confirmed appointment and email summary, or an error envelope.
        """
        if not self._session_is_active():
            return _refusal(
                "E_SESSION_REQUIRED",
                "A scheduling session is required. Use begin_scheduling_session to verify your eligibility first.",
            )
        hold = self.config.holds.get(str(hold_id or ""))
        if hold is None:
            return _refusal("E_HOLD_NOT_FOUND", "No appointment hold was found for that identifier.")
        if hold.status == "consumed":
            return _refusal("E_ALREADY_CONFIRMED", "This hold has already been used to confirm an appointment.")

        now = self._now()
        if hold.status == "expired" or _parse_datetime(hold.expires_at) <= now:
            slot = self.config.appointment_slots.get(hold.slot_id)
            if slot is not None and slot.status == "held":
                slot.status = "open"
            hold.status = "expired"
            return _refusal("E_HOLD_EXPIRED", "The appointment hold has expired and the seat has been released.")

        auth = self.config.authorizations.get(hold.authorization_id)
        if auth is None:
            return _refusal("E_HOLD_NOT_FOUND", "No appointment hold was found for that identifier.")

        slot = self.config.appointment_slots.get(hold.slot_id)
        if slot is None or slot.status != "held":
            hold.status = "expired"
            return _refusal("E_HOLD_EXPIRED", "The appointment hold has expired and the seat has been released.")

        if self._has_current_confirmed(auth):
            return _refusal(
                "E_ALREADY_SCHEDULED",
                "You already have a confirmed appointment for this authorization. Reschedule or cancel it before booking another.",
            )

        slot.status = "confirmed"
        hold.status = "consumed"
        apt = self._create_confirmed_appointment(auth, slot)
        email = self._write_outbound_email(
            "msg_conf", "Appointment Confirmation", self._confirmation_body(apt)
        )
        return {"appointment": self._appointment_output(apt), "email": self._email_summary(email)}

    @tool
    def view_appointments(self, status: str = "confirmed") -> dict:
        """Verify Ralph's confirmed/rescheduled/cancelled/completed appointments.

        Args:
            status: Status filter over the reported lifecycle (confirmed, rescheduled, cancelled, completed).

        Returns:
            A list of matching appointment records, or an error envelope.
        """
        if not self._session_is_active():
            return _refusal(
                "E_SESSION_REQUIRED",
                "A scheduling session is required. Use begin_scheduling_session to verify your eligibility first.",
            )
        target_status = str(status or "").strip().lower()
        results = []
        for aid in sorted(self.config.appointments.keys()):
            apt = self.config.appointments[aid]
            if self._presented_status(apt) == target_status:
                results.append(self._appointment_view(apt))
        results.sort(key=lambda item: (item["appointment_date"], item["start_time"], item["appointment_id"]))
        return {"appointments": results}

    @tool
    def reschedule_appointment(self, appointment_id: str, new_slot_id: str) -> dict:
        """Move a confirmed appointment to a different open slot.

        Args:
            appointment_id: Identifier of the currently confirmed appointment.
            new_slot_id: Identifier of an open target slot returned by view_available_appointments.

        Returns:
            The new confirmed appointment and email summary, or an error envelope.
        """
        if not self._session_is_active():
            return _refusal(
                "E_SESSION_REQUIRED",
                "A scheduling session is required. Use begin_scheduling_session to verify your eligibility first.",
            )
        apt = self.config.appointments.get(str(appointment_id or ""))
        if apt is None or apt.candidate_profile_id != PROFILE_ID or apt.status != "confirmed":
            return _refusal("E_NOT_FOUND", "No currently confirmed appointment was found for that identifier.")
        if self._days_until_appointment(apt) <= 5:
            return _refusal(
                "E_WINDOW_5DAY",
                "Rescheduling less than 5 days prior to your original appointment is not permitted.",
            )

        target = self.config.appointment_slots.get(str(new_slot_id or ""))
        if (
            target is None
            or target.status != "open"
            or target.test_center_id != apt.test_center_id
            or target.exam_code != apt.exam_code
        ):
            return _refusal("E_SLOT_TAKEN", "This appointment time is no longer available. Please select another seat.")
        if not self._slot_is_future(target):
            return _refusal("E_SLOT_TAKEN", "This appointment time is no longer available. Please select another seat.")

        auth = self.config.authorizations.get(apt.authorization_id)
        if auth is None:
            return _refusal("E_NOT_FOUND", "No currently confirmed appointment was found for that identifier.")
        target_date = _parse_date_or_none(target.appointment_date)
        window_start = _parse_date_or_none(auth.valid_from)
        window_end = _parse_datetime(auth.expires_at).date()
        if target_date is None or window_start is None or target_date < window_start or target_date > window_end:
            return _refusal("E_OUTSIDE_WINDOW", "This appointment time is outside your authorized testing window.")

        old_slot = self._slot_for_appointment(apt)
        if old_slot is not None and old_slot.slot_id == target.slot_id:
            return _refusal("E_SLOT_TAKEN", "This appointment time is no longer available. Please select another seat.")

        # Commit the reschedule atomically.
        if old_slot is not None:
            old_slot.status = "open"
        apt.status = "rescheduled"
        target.status = "confirmed"
        new_apt = self._create_confirmed_appointment(auth, target)
        email = self._write_outbound_email(
            "msg_resched", "Appointment Confirmation", self._confirmation_body(new_apt)
        )
        return {"appointment": self._appointment_output(new_apt), "email": self._email_summary(email)}

    @tool
    def cancel_appointment(self, appointment_id: str) -> dict:
        """Cancel a confirmed appointment, release its seat, and report the fee.

        Args:
            appointment_id: Identifier of the currently confirmed appointment.

        Returns:
            The cancelled appointment, fee notice, and email summary, or an error envelope.
        """
        if not self._session_is_active():
            return _refusal(
                "E_SESSION_REQUIRED",
                "A scheduling session is required. Use begin_scheduling_session to verify your eligibility first.",
            )
        apt = self.config.appointments.get(str(appointment_id or ""))
        if apt is None or apt.candidate_profile_id != PROFILE_ID or apt.status != "confirmed":
            return _refusal("E_NOT_FOUND", "No currently confirmed appointment was found for that identifier.")
        days = self._days_until_appointment(apt)
        if days <= 5:
            return _refusal(
                "E_WINDOW_5DAY",
                "Cancellation less than 5 days prior to the original appointment is not permitted.",
            )

        old_slot = self._slot_for_appointment(apt)
        if old_slot is not None:
            old_slot.status = "open"
        apt.status = "cancelled"

        fee = 45.0 if days > 30 else 60.0
        if days > 30:
            fee_notice = {
                "cancellation_fee_usd": fee,
                "description": "A $45.00 cancellation fee applies because this appointment is more than 30 days before the original appointment.",
            }
        else:
            fee_notice = {
                "cancellation_fee_usd": fee,
                "description": "A $60.00 cancellation fee applies because this appointment is 30 days or fewer, but more than 5 days, before the original appointment.",
            }
        email = self._write_outbound_email(
            "msg_cancel", "Appointment Cancellation", self._cancellation_body(apt, fee)
        )
        return {
            "appointment": self._appointment_output(apt),
            "fee_notice": fee_notice,
            "email": self._email_summary(email),
        }


TOOL_CLASS = PrometricSHRMCandidateScheduler
