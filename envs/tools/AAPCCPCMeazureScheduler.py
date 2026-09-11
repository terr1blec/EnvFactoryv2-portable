"""AAPC CPC / Meazure Learning testing-center scheduling environment.

Candidate-side scheduler used by Abegail Okafor to book her AAPC Certified
Professional Coder (CPC) exam at the Galveston College Testing Center (a Meazure
Learning test center) inside the spring 2026 testing window.
"""

from datetime import date, datetime, timedelta
import hashlib
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


class _Refusal(Exception):
    """Internal control-flow exception for a controlled refusal response."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _wall(dt: datetime) -> datetime:
    """Return a naive wall-clock datetime for scenario-local comparisons."""
    return dt if dt.tzinfo is None else dt.replace(tzinfo=None)


def _digest(*parts: str) -> str:
    """Deterministic SHA-256 digest used for tokens and confirmation numbers."""
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _err(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def _parse_hhmm(value: str) -> int:
    """Minutes since midnight for an HH:MM string."""
    return int(value[:2]) * 60 + int(value[3:5])


PREFERRED_WINDOW_FROM = "2026-03-01"
PREFERRED_WINDOW_TO = "2026-05-31"
CPC_DURATION_MINUTES = 240

TEST_DAY_REMINDERS = [
    "Bring a valid, non-expired government-issued photo ID (driver's license, passport, or state-issued ID). Temporary, copies, paper, or digital IDs are not permitted.",
    "The first and last name on your ID must exactly match your exam confirmation.",
    "Print your confirmation notice and bring it with you.",
    "Arrive at least 30 minutes before your appointment; late entrance is not allowed.",
    "Approved code books: AMA CPT Professional Edition, your choice of ICD-10-CM, and HCPCS Level II (one copy each).",
    "Electronic devices with an on/off switch (phones, smart watches, tablets) are not permitted in the exam room.",
    "All computer equipment is provided at the Meazure Learning testing center.",
]


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class CandidateProfile(BaseModel):
    """Pre-seeded identity record for the AAPC candidate."""

    profile_id: str = Field(..., description="Internal candidate key.")
    aapc_member_id: str = Field(..., description="AAPC member number shown on the profile.")
    first_name: str = Field(..., description="Candidate first name; appears on all confirmations.")
    last_name: str = Field(..., description="Candidate last name; appears on all confirmations.")
    email: str = Field(..., description="Mailbox owner and Meazure login email.")
    phone: str = Field(..., description="Candidate contact phone.")
    address_1: str = Field(..., description="Candidate street address on the AAPC account.")
    city: str = Field(..., description="Candidate city.")
    state: str = Field(..., description="Candidate state.")
    postal_code: str = Field(..., description="Candidate ZIP/postal code.")
    book_format: str = Field(default="print", pattern="^(print|ebook)$", description="AAPC book selection: print or ebook.")
    created_at: str = Field(..., description="ISO datetime when the AAPC account was created.")


class ExamAuthorization(BaseModel):
    """Redeemed AAPC electronic exam voucher / eligibility record."""

    authorization_id: str = Field(..., description="Internal authorization key.")
    eligibility_id: str = Field(..., description="Program-issued voucher/eligibility number required to schedule.")
    candidate_profile_id: str = Field(..., description="FK to the candidate profile that owns the voucher.")
    exam_code: str = Field(..., description="Exam code, CPC.")
    exam_name: str = Field(..., description="Full exam name.")
    attempt: int = Field(..., ge=1, description="Which attempt this authorization row represents.")
    attempts_total: int = Field(..., ge=1, description="Total purchased attempts on the voucher.")
    attempts_used: int = Field(default=0, ge=0, description="Attempts already consumed.")
    book_format: str = Field(default="print", pattern="^(print|ebook)$", description="Copy of the profile book selection.")
    purchased_at: str = Field(..., description="Voucher purchase datetime.")
    redeemed_at: str = Field(..., description="Datetime the voucher was redeemed.")
    valid_until: str = Field(..., description="Purchase datetime plus 365 days; bookings after it are refused.")
    notice_sent_at: str = Field(..., description="Datetime the Notice to Schedule email was sent.")
    status: str = Field(
        default="available",
        pattern="^(available|scheduled|used|expired|cancelled)$",
        description="Lifecycle status: available, scheduled, used, expired, or cancelled.",
    )


class TestCenter(BaseModel):
    """Approved Meazure Learning proctoring site."""

    test_center_id: str = Field(..., description="Approved test center key.")
    name: str = Field(..., description="Test center name.")
    network: str = Field(..., description="Proctoring network name.")
    address_1: str = Field(..., description="Street address.")
    city: str = Field(..., description="City.")
    state: str = Field(..., description="State.")
    postal_code: str = Field(..., description="ZIP/postal code.")
    phone: str = Field(..., description="Test center phone.")
    timezone: str = Field(..., description="IANA timezone; all appointment times are local.")
    operating_schedule: Dict[str, str] = Field(default={}, description="Per-weekday open-close publishing hours.")
    rules: List[str] = Field(default=[], description="Local proctoring rules reproduced in review output.")


class AppointmentSession(BaseModel):
    """A live 4-hour CPC seat on the test center calendar."""

    session_id: str = Field(..., description="Seat key returned by view_available_sessions.")
    test_center_id: str = Field(..., description="FK to the hosting Meazure TestCenter.")
    exam_code: str = Field(..., description="Exam code, CPC.")
    appointment_date: str = Field(..., description="Session date as YYYY-MM-DD.")
    start_time: str = Field(..., description="Local start time as HH:MM.")
    duration_minutes: int = Field(default=240, ge=1, description="Exam length in minutes.")
    status: str = Field(default="open", pattern="^(open|held|booked|unavailable)$", description="Seat status.")


class Appointment(BaseModel):
    """A confirmed booking that must be printed and brought on exam day."""

    appointment_id: str = Field(..., description="Booking key.")
    confirmation_number: str = Field(..., description="Meazure confirmation number; new on every successful change.")
    candidate_profile_id: str = Field(..., description="FK to the candidate.")
    authorization_id: str = Field(..., description="FK to the exam authorization/voucher used for the booking.")
    exam_code: str = Field(..., description="Exam code, CPC.")
    exam_name: str = Field(..., description="Full exam name.")
    test_center_id: str = Field(..., description="FK to the booked TestCenter.")
    appointment_date: str = Field(..., description="Exam date as YYYY-MM-DD.")
    start_time: str = Field(..., description="Local exam start as HH:MM.")
    duration_minutes: int = Field(default=240, ge=1, description="Exam length in minutes.")
    book_format: str = Field(default="print", pattern="^(print|ebook)$", description="Book format copied from the voucher.")
    status: str = Field(
        default="confirmed",
        pattern="^(confirmed|rescheduled|cancelled|completed)$",
        description="confirmed, rescheduled, cancelled, or completed.",
    )
    confirmed_at: str = Field(..., description="ISO datetime when this confirmation was created.")
    confirmation_email_sent_at: str = Field(..., description="ISO datetime when Meazure sent the confirmation email.")


class EmailMessage(BaseModel):
    """An AAPC/Meazure scheduling email."""

    message_id: str = Field(..., description="Email key.")
    mailbox_owner: str = Field(..., description="Candidate mailbox that owns the message.")
    direction: str = Field(..., pattern="^(inbound|outbound)$", description="inbound or outbound.")
    from_name: str = Field(..., description="Display sender.")
    from_address: str = Field(..., description="Sender address.")
    to: str = Field(..., description="Recipient email address.")
    subject: str = Field(..., description="Message subject.")
    body: str = Field(..., description="Full email body.")
    sent_at: str = Field(..., description="ISO datetime the message was sent.")
    read: bool = Field(default=False, description="Whether the mailbox owner has opened the message.")


class SchedulingSession(BaseModel):
    """Internal bookkeeping for the active 60-minute Meazure scheduling session."""

    token: str = Field(..., description="Scheduling session token.")
    authorization_id: str = Field(..., description="Authorization opened for this session.")
    profile_id: str = Field(..., description="Candidate profile that opened the session.")
    opened_at: str = Field(..., description="ISO datetime the session opened.")
    expires_at: str = Field(..., description="ISO datetime the session expires.")


class SessionHold(BaseModel):
    """Internal bookkeeping for a 15-minute seat hold created by select_session."""

    hold_id: str = Field(..., description="Hold key returned by select_session.")
    session_id: str = Field(..., description="Held AppointmentSession id.")
    authorization_id: str = Field(..., description="Authorization that placed the hold.")
    created_at: str = Field(..., description="ISO datetime the hold was created.")
    expires_at: str = Field(..., description="ISO datetime the hold expires.")
    status: str = Field(default="active", pattern="^(active|consumed|released|expired)$", description="Hold lifecycle status.")


def _seed_profiles() -> Dict[str, CandidateProfile]:
    return {
        "PROF-AO-001": CandidateProfile(
            profile_id="PROF-AO-001",
            aapc_member_id="A9B3-48-217",
            first_name="Abegail",
            last_name="Okafor",
            email="abegail.okafor@example.com",
            phone="(409) 555-0198",
            address_1="1234 Seawall Blvd",
            city="Galveston",
            state="TX",
            postal_code="77550",
            book_format="print",
            created_at="2025-09-02T09:45:00-05:00",
        )
    }


def _seed_authorizations() -> Dict[str, ExamAuthorization]:
    return {
        "AUTH-CPC-2026-4831": ExamAuthorization(
            authorization_id="AUTH-CPC-2026-4831",
            eligibility_id="AAPC-CPC-2026-4831",
            candidate_profile_id="PROF-AO-001",
            exam_code="CPC",
            exam_name="Certified Professional Coder (CPC)",
            attempt=1,
            attempts_total=2,
            attempts_used=0,
            book_format="print",
            purchased_at="2025-09-02T10:00:00-05:00",
            redeemed_at="2026-02-25T16:40:00-06:00",
            valid_until="2026-09-02T23:59:59-05:00",
            notice_sent_at="2026-02-26T09:02:00-06:00",
            status="available",
        )
    }


def _seed_test_centers() -> Dict[str, TestCenter]:
    return {
        "MZC-GALVESTON-TX": TestCenter(
            test_center_id="MZC-GALVESTON-TX",
            name="Galveston College Testing Center",
            network="Meazure Learning Test Center Network",
            address_1="4015 Avenue Q",
            city="Galveston",
            state="TX",
            postal_code="77550",
            phone="(409) 944-1290",
            timezone="America/Chicago",
            operating_schedule={
                "Monday": "08:00-19:00",
                "Tuesday": "08:00-19:00",
                "Wednesday": "08:00-17:00",
                "Thursday": "08:00-17:00",
                "Friday": "08:00-17:00",
                "Saturday": "08:00-12:00",
                "Sunday": "closed",
            },
            rules=[
                "A current valid government-issued photo ID is required for all testing.",
                "Cell phones, smart watches, and other electronic devices are not permitted in the exam room.",
                "Coats, hats, food, and drink are not allowed in the exam room.",
                "No test may begin later than one hour before the testing center closes.",
            ],
        )
    }


def _seed_sessions() -> Dict[str, AppointmentSession]:
    rows = [
        ("sess_0302a", "2026-03-02", "08:30", "open"),
        ("sess_0302b", "2026-03-02", "12:30", "open"),
        ("sess_0303a", "2026-03-03", "08:30", "open"),
        ("sess_0303b", "2026-03-03", "12:30", "unavailable"),
        ("sess_0307a", "2026-03-07", "08:00", "open"),
        ("sess_0309a", "2026-03-09", "08:30", "open"),
        ("sess_0310b", "2026-03-10", "12:30", "open"),
        ("sess_0313a", "2026-03-13", "08:30", "unavailable"),
        ("sess_0321a", "2026-03-21", "08:00", "open"),
        ("sess_0406a", "2026-04-06", "08:30", "open"),
        ("sess_0413b", "2026-04-13", "12:30", "open"),
        ("sess_0420a", "2026-04-20", "08:30", "open"),
        ("sess_0504a", "2026-05-04", "08:30", "unavailable"),
        ("sess_0515a", "2026-05-15", "08:30", "open"),
        ("sess_0529a", "2026-05-29", "08:30", "open"),
    ]
    return {
        session_id: AppointmentSession(
            session_id=session_id,
            test_center_id="MZC-GALVESTON-TX",
            exam_code="CPC",
            appointment_date=appointment_date,
            start_time=start_time,
            duration_minutes=CPC_DURATION_MINUTES,
            status=status,
        )
        for session_id, appointment_date, start_time, status in rows
    }


NOTICE_BODY = (
    "Dear Abegail Okafor,\n\n"
    "Your electronic exam voucher for the AAPC Certified Professional Coder (CPC) exam has been redeemed "
    "and applied to your AAPC account. Voucher number: AAPC-CPC-2026-4831. Exam format: Testing center. "
    "Book selection: Print books.\n\n"
    "Use the link and login details below to schedule your exam through Meazure Learning. These login "
    "credentials are separate from your AAPC account credentials.\n"
    "  Scheduling link: https://schedule.meazurelearning.com/aapc\n"
    "  Login email: abegail.okafor@example.com\n\n"
    "Your exam voucher is valid for one year from the purchase date. You may schedule one exam attempt at a "
    "time. When scheduling a testing-center exam, enter the date range of when you would like to take your "
    "exam, choose a testing center location near you, and select the available date/time option you prefer."
)


def _seed_emails() -> Dict[str, EmailMessage]:
    return {
        "msg_nts_4831": EmailMessage(
            message_id="msg_nts_4831",
            mailbox_owner="abegail.okafor@example.com",
            direction="inbound",
            from_name="Meazure Learning (on behalf of AAPC)",
            from_address="notices@meazurelearning.com",
            to="abegail.okafor@example.com",
            subject="Notice to Schedule \u2013 AAPC Certified Professional Coder (CPC) Exam",
            sent_at="2026-02-26T09:02:00-06:00",
            read=False,
            body=NOTICE_BODY,
        )
    }


class AAPCCPCMeazureSchedulerState(BaseModel):
    """Top-level scenario model holding the full scheduler state."""

    current_time: str = Field(default="2026-02-26T09:02:00-06:00", description="Current scenario time as an ISO-8601 string.")
    preferred_window_from: str = Field(default=PREFERRED_WINDOW_FROM, description="Candidate's preferred spring 2026 window start.")
    preferred_window_to: str = Field(default=PREFERRED_WINDOW_TO, description="Candidate's preferred spring 2026 window end.")
    profiles: Dict[str, CandidateProfile] = Field(default_factory=_seed_profiles, description="Candidate profiles keyed by profile_id.")
    authorizations: Dict[str, ExamAuthorization] = Field(default_factory=_seed_authorizations, description="Exam authorizations/vouchers keyed by authorization_id.")
    test_centers: Dict[str, TestCenter] = Field(default_factory=_seed_test_centers, description="Approved Meazure test centers keyed by test_center_id.")
    sessions: Dict[str, AppointmentSession] = Field(default_factory=_seed_sessions, description="CPC appointment sessions keyed by session_id.")
    appointments: Dict[str, Appointment] = Field(default_factory=dict, description="Confirmed bookings keyed by appointment_id.")
    emails: Dict[str, EmailMessage] = Field(default_factory=_seed_emails, description="Scheduling emails keyed by message_id.")
    scheduling_session: Optional[SchedulingSession] = Field(default=None, description="Active 60-minute Meazure scheduling session, if any.")
    holds: Dict[str, SessionHold] = Field(default_factory=dict, description="Session holds keyed by hold_id.")
    hold_seq: int = Field(default=1, ge=1, description="Deterministic counter for new hold ids.")


AUTHORING_POLICY = {
    "seed": ["/profiles/*/first_name", "/profiles/*/last_name", "/profiles/*/email",
             "/profiles/*/phone", "/profiles/*/address_1", "/profiles/*/city",
             "/profiles/*/state", "/profiles/*/postal_code", "/emails", "/sessions"],
    "advance": ["/emails", "/sessions/*/status", "/appointments/*/status", "/authorizations/*/status"],
    "protected": ["/test_centers", "/preferred_window_from", "/preferred_window_to"],
    "collections": {"/emails": {"key": "message_id"}, "/sessions": {"key": "session_id"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """External cancellation must agree with its voucher and inventory; history stays intact."""
    world = AAPCCPCMeazureScheduler(after)
    for auth in world.config.authorizations.values():
        if auth.candidate_profile_id not in world.config.profiles:
            raise ValueError("Authorization references a missing candidate")
    for seat in world.config.sessions.values():
        old = before["sessions"].get(seat.session_id)
        if old and any(old[field] != getattr(seat, field) for field in
                       ("test_center_id", "exam_code", "appointment_date", "start_time", "duration_minutes")):
            raise ValueError("Existing published session dates and terms are authoritative")
        center = world.config.test_centers.get(seat.test_center_id)
        if center is None or not world._fits_center_schedule(seat, center):
            raise ValueError("Seat must fit its published center schedule")
    for apt in world.config.appointments.values():
        if apt.authorization_id not in world.config.authorizations or apt.candidate_profile_id not in world.config.profiles:
            raise ValueError("Appointment references a missing candidate or voucher")
        auth = world.config.authorizations[apt.authorization_id]
        seat = world._session_for_appointment(apt)
        if auth.candidate_profile_id != apt.candidate_profile_id or seat is None:
            raise ValueError("Appointment must match its voucher owner and seat")
        if apt.status == "confirmed" and (seat.status != "booked" or auth.status != "scheduled"):
            raise ValueError("Confirmed appointment requires booked inventory and a scheduled voucher")
        old = before["appointments"].get(apt.appointment_id)
        if old and old["status"] == "confirmed" and apt.status == "cancelled":
            if seat.status not in {"open", "unavailable"} or auth.status != "available":
                raise ValueError("Cancellation must release the voucher and resolve inventory in the same batch")
        elif old and old["status"] != apt.status:
            raise ValueError("Only external cancellation is authorable; rescheduling is user work")
    addresses = {p.email for p in world.config.profiles.values()}
    for key, message in after["emails"].items():
        old = before["emails"].get(key)
        if mode == "advance" and old is not None and old != message:
            raise ValueError("Advance must preserve existing email history")
        if message["mailbox_owner"] not in addresses:
            raise ValueError("Email mailbox owner must match a candidate")
        if message["direction"] == "inbound" and message["to"] != message["mailbox_owner"]:
            raise ValueError("Inbound recipient must match the mailbox owner")
        if old != message:
            if message["direction"] != "inbound" or message["read"]:
                raise ValueError("Authored correspondence must be unread and inbound")
            if _wall(_parse_dt(message["sent_at"])) > world._now_naive():
                raise ValueError("Cannot pre-write future correspondence")
    if mode == "seed":
        for key, profile in before["profiles"].items():
            current = after["profiles"][key]
            old_name = profile["first_name"] + " " + profile["last_name"]
            if old_name != current["first_name"] + " " + current["last_name"]:
                if any(old_name in message["body"] for message in after["emails"].values()):
                    raise ValueError("Rebind identity-bearing email bodies in the same batch")


DATABASE_SCHEMA = [
    CandidateProfile,
    ExamAuthorization,
    TestCenter,
    AppointmentSession,
    Appointment,
    EmailMessage,
    SchedulingSession,
    SessionHold,
    AAPCCPCMeazureSchedulerState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class AAPCCPCMeazureScheduler:
    """Candidate-side scheduler for the AAPC CPC exam at a Meazure Learning test center."""

    def __init__(self, config: dict) -> None:
        """Initialize the environment; ALL state lives in self.config."""
        self.config = AAPCCPCMeazureSchedulerState(**config)

    # ---------- helpers ----------
    def _now(self) -> datetime:
        return _parse_dt(self.config.current_time)

    def _now_naive(self) -> datetime:
        return _wall(self._now())

    def _today(self) -> date:
        return self._now_naive().date()

    def _err_response(self, code: str, message: str) -> dict:
        return _err(code, message)

    def _require_session(self):
        """Return (scheduling_session, profile, authorization); raise _Refusal if unavailable."""
        sched = self.config.scheduling_session
        if sched is None:
            raise _Refusal("E_SESSION_REQUIRED", "Begin a scheduling session before using this feature.")
        if self._now_naive() >= _wall(_parse_dt(sched.expires_at)):
            raise _Refusal("E_SESSION_EXPIRED", "Your scheduling session has expired. Please begin a new scheduling session.")
        auth = self.config.authorizations.get(sched.authorization_id)
        if auth is None:
            raise _Refusal("E_AUTHORIZATION_NOT_ACTIVE", "The exam voucher for this scheduling session is no longer active.")
        profile = self.config.profiles.get(auth.candidate_profile_id)
        if profile is None:
            raise _Refusal("E_AUTHORIZATION_NOT_ACTIVE", "Candidate profile for this scheduling session was not found.")
        return sched, profile, auth

    def _lenient_context(self):
        """Context for review/recovery tools; tolerates a missing/expired scheduling session when the candidate is unambiguous."""
        sched = self.config.scheduling_session
        profile = None
        auth = None
        if sched is not None:
            auth = self.config.authorizations.get(sched.authorization_id)
            if auth is not None:
                profile = self.config.profiles.get(auth.candidate_profile_id)
        if profile is None:
            if len(self.config.profiles) == 1:
                profile = next(iter(self.config.profiles.values()))
            else:
                raise _Refusal("E_SESSION_REQUIRED", "Begin a scheduling session before using this feature.")
        return sched, profile, auth

    def _center_brief(self, center: TestCenter) -> dict:
        return {
            "test_center_id": center.test_center_id,
            "name": center.name,
            "network": center.network,
            "address_1": center.address_1,
            "city": center.city,
            "state": center.state,
            "postal_code": center.postal_code,
            "phone": center.phone,
            "timezone": center.timezone,
        }

    def _center_location(self, center: TestCenter) -> dict:
        return {
            "name": center.name,
            "address_1": center.address_1,
            "city": center.city,
            "state": center.state,
            "postal_code": center.postal_code,
        }

    def _session_start(self, session: AppointmentSession) -> datetime:
        """Local start instant of a session as a naive datetime, computed arithmetically."""
        d = date.fromisoformat(session.appointment_date)
        minutes = _parse_hhmm(session.start_time)
        return datetime(d.year, d.month, d.day, minutes // 60, minutes % 60)

    def _is_future_session(self, session: AppointmentSession) -> bool:
        return self._session_start(session) > self._now_naive()

    def _is_open_saturday(self, d: date) -> bool:
        first = date(d.year, d.month, 1)
        offset = (5 - first.weekday()) % 7
        first_sat = first + timedelta(days=offset)
        third_sat = first_sat + timedelta(days=14)
        return d.day in {first_sat.day, third_sat.day}

    def _fits_center_schedule(self, session: AppointmentSession, center: TestCenter) -> bool:
        d = date.fromisoformat(session.appointment_date)
        weekday = d.strftime("%A")
        raw = center.operating_schedule.get(weekday)
        if raw is None or raw == "closed":
            return False
        if weekday == "Saturday" and not self._is_open_saturday(d):
            return False
        if "-" not in raw:
            return False
        open_min = _parse_hhmm(raw.split("-")[0])
        close_min = _parse_hhmm(raw.split("-")[1])
        start_min = _parse_hhmm(session.start_time)
        return (start_min + session.duration_minutes <= close_min) and (start_min <= close_min - 60)

    def _valid_session_for(self, session: AppointmentSession, auth: ExamAuthorization) -> Optional[str]:
        """Return None if valid; otherwise the refusal code."""
        center = self.config.test_centers.get(session.test_center_id)
        if center is None or session.exam_code != auth.exam_code:
            return "E_OUTSIDE_WINDOW"
        d = date.fromisoformat(session.appointment_date)
        if d < date.fromisoformat(PREFERRED_WINDOW_FROM) or d > date.fromisoformat(PREFERRED_WINDOW_TO):
            return "E_OUTSIDE_WINDOW"
        if not self._is_future_session(session):
            return "E_OUTSIDE_WINDOW"
        valid = _wall(_parse_dt(auth.valid_until)).date()
        if d > valid:
            return "E_OUTSIDE_WINDOW"
        return None

    def _release_expired_holds(self, authorization_id: Optional[str] = None) -> None:
        now = self._now_naive()
        for hold in self.config.holds.values():
            if hold.status != "active":
                continue
            if authorization_id is not None and hold.authorization_id != authorization_id:
                continue
            if now >= _wall(_parse_dt(hold.expires_at)):
                session = self.config.sessions.get(hold.session_id)
                if session is not None and session.status == "held":
                    session.status = "open"
                hold.status = "expired"

    def _session_for_appointment(self, apt: Appointment) -> Optional[AppointmentSession]:
        for session in self.config.sessions.values():
            if (
                session.test_center_id == apt.test_center_id
                and session.appointment_date == apt.appointment_date
                and session.start_time == apt.start_time
            ):
                return session
        return None

    def _appointment_passed(self, apt: Appointment) -> bool:
        return self._session_start(
            AppointmentSession(
                session_id=apt.appointment_id,
                test_center_id=apt.test_center_id,
                exam_code=apt.exam_code,
                appointment_date=apt.appointment_date,
                start_time=apt.start_time,
                duration_minutes=apt.duration_minutes,
            )
        ) <= self._now_naive()

    def _new_hold_id(self) -> str:
        hold_id = "hold_{0:06d}".format(self.config.hold_seq)
        self.config.hold_seq += 1
        return hold_id

    def _make_appointment_id(self, session: AppointmentSession) -> str:
        base = "apt_" + session.appointment_date.replace("-", "")
        if base not in self.config.appointments:
            return base
        candidate = base + "_" + session.start_time.replace(":", "")
        seq = 2
        while candidate in self.config.appointments:
            candidate = "{0}_{1}".format(base + "_" + session.start_time.replace(":", ""), seq)
            seq += 1
        return candidate

    def _confirmation_number(self, appointment_id: str) -> str:
        h = _digest(appointment_id, "confirmation")
        a = int(h[0:4], 16) % 10000
        b = int(h[4:8], 16) % 10000
        return "ML-{0:04d}-{1:04d}".format(a, b)

    def _message_id(self, action: str, appointment_id: str) -> str:
        suffix = appointment_id[len("apt_"):]
        return "msg_{0}_{1}".format(action, suffix)

    def _write_email(self, action: str, appointment: Appointment, profile: CandidateProfile, subject: str, body: str) -> EmailMessage:
        message_id = self._message_id(action, appointment.appointment_id)
        msg = EmailMessage(
            message_id=message_id,
            mailbox_owner=profile.email,
            direction="outbound",
            from_name="Meazure Learning",
            from_address="notices@meazurelearning.com",
            to=profile.email,
            subject=subject,
            body=body,
            sent_at=self.config.current_time,
            read=False,
        )
        self.config.emails[message_id] = msg
        return msg

    def _reminder_block(self, center: TestCenter) -> str:
        lines = list(TEST_DAY_REMINDERS)
        lines.append("Test center rules: " + " ".join(center.rules))
        return "\n".join("- " + line for line in lines)

    def _email_summary(self, msg: EmailMessage) -> dict:
        return {
            "message_id": msg.message_id,
            "direction": msg.direction,
            "from_name": msg.from_name,
            "from_address": msg.from_address,
            "subject": msg.subject,
            "sent_at": msg.sent_at,
        }

    def _appointment_output(self, apt: Appointment) -> dict:
        center = self.config.test_centers.get(apt.test_center_id)
        out = {
            "appointment_id": apt.appointment_id,
            "confirmation_number": apt.confirmation_number,
            "exam_code": apt.exam_code,
            "exam_name": apt.exam_name,
            "appointment_date": apt.appointment_date,
            "start_time": apt.start_time,
            "duration_minutes": apt.duration_minutes,
            "book_format": apt.book_format,
            "status": apt.status,
            "confirmed_at": apt.confirmed_at,
        }
        if center is not None:
            out["test_center"] = self._center_location(center)
        else:
            out["test_center_id"] = apt.test_center_id
        return out

    # ---------- tools ----------
    @tool
    def view_notice_to_schedule_email(self, message_id: Optional[str] = None) -> dict:
        """Read the Notice to Schedule or any stored scheduling email.

        Args:
            message_id: Optional EmailMessage.message_id. Omit to read the seeded Notice to Schedule.

        Returns:
            The full email message with its read flag set to true.
        """
        try:
            msg = None
            if message_id is None:
                candidates = [
                    email
                    for email in self.config.emails.values()
                    if email.direction == "inbound" and email.subject.startswith("Notice to Schedule")
                ]
                if not candidates:
                    raise _Refusal("E_MESSAGE_NOT_FOUND", "The requested scheduling email was not found.")
                candidates.sort(key=lambda email: (email.sent_at, email.message_id))
                msg = candidates[0]
            else:
                msg = self.config.emails.get(message_id)
                if msg is None:
                    raise _Refusal("E_MESSAGE_NOT_FOUND", "The requested scheduling email was not found.")
            msg.read = True
            return {"message": msg.model_dump()}
        except _Refusal as exc:
            return self._err_response(exc.code, exc.message)

    @tool
    def begin_scheduling_session(self, eligibility_id: str, email_address: str) -> dict:
        """Open the 60-minute Meazure scheduling session with the voucher number from the Notice.

        Args:
            eligibility_id: Voucher/eligibility number from the Notice to Schedule.
            email_address: Meazure login email from the Notice.

        Returns:
            The scheduling session token/expiry and the voucher summary.
        """
        try:
            auth = None
            for candidate in self.config.authorizations.values():
                if candidate.eligibility_id == eligibility_id:
                    auth = candidate
                    break
            if auth is None:
                raise _Refusal("E_ELIGIBILITY_NOT_FOUND", "No exam authorization was found for that eligibility number.")
            profile = self.config.profiles.get(auth.candidate_profile_id)
            if profile is None:
                raise _Refusal("E_ELIGIBILITY_NOT_FOUND", "No exam authorization was found for that eligibility number.")
            if profile.email != email_address:
                raise _Refusal("E_NAME_MISMATCH", "The email address does not match the Meazure login email in the Notice to Schedule.")
            if self._now_naive() >= _wall(_parse_dt(auth.valid_until)):
                raise _Refusal("E_AUTHORIZATION_EXPIRED", "The exam voucher has expired and can no longer be used to schedule.")
            if auth.status != "available":
                raise _Refusal("E_AUTHORIZATION_NOT_ACTIVE", "This exam voucher is not available for scheduling at this time.")
            token = "sess_" + _digest(auth.eligibility_id, self.config.current_time)[:6]
            expires_at = (self._now() + timedelta(minutes=60)).isoformat()
            self.config.scheduling_session = SchedulingSession(
                token=token,
                authorization_id=auth.authorization_id,
                profile_id=profile.profile_id,
                opened_at=self.config.current_time,
                expires_at=expires_at,
            )
            return {
                "session": {"token": token, "expires_at": expires_at},
                "authorization": {
                    "authorization_id": auth.authorization_id,
                    "eligibility_id": auth.eligibility_id,
                    "exam_code": auth.exam_code,
                    "exam_name": auth.exam_name,
                    "candidate_name": "{0} {1}".format(profile.first_name, profile.last_name),
                    "book_format": auth.book_format,
                    "attempt": "{0} of {1}".format(auth.attempt, auth.attempts_total),
                    "valid_until": auth.valid_until,
                    "status": auth.status,
                },
            }
        except _Refusal as exc:
            return self._err_response(exc.code, exc.message)

    @tool
    def view_approved_test_sites(self, location: str = "Galveston, TX", state: str = "TX", exam_code: str = "CPC", radius_miles: int = 60) -> dict:
        """Find approved Meazure Learning test centers that deliver the CPC exam.

        Args:
            location: Search location used for proximity.
            state: State filter.
            exam_code: Exam to filter centers by.
            radius_miles: Maximum travel distance in miles.

        Returns:
            Matching approved test centers for the requested exam.
        """
        try:
            self._require_session()
            centers = [
                center
                for center in self.config.test_centers.values()
                if center.state == state and exam_code == "CPC"
            ]
            centers.sort(key=lambda center: center.test_center_id)
            if not centers:
                raise _Refusal("E_NO_CENTERS", "No approved Meazure Learning test centers were found for that search.")
            return {"exam_code": exam_code, "test_centers": [self._center_brief(center) for center in centers]}
        except _Refusal as exc:
            return self._err_response(exc.code, exc.message)

    @tool
    def view_available_sessions(self, exam_code: str = "CPC", test_center_id: Optional[str] = None, from_date: Optional[str] = None, to_date: Optional[str] = None) -> dict:
        """Browse live 4-hour CPC appointment sessions at an approved test center.

        Args:
            exam_code: Exam to browse.
            test_center_id: TestCenter ID returned by view_approved_test_sites.
            from_date: Earliest appointment date as YYYY-MM-DD (default: next calendar day).
            to_date: Latest appointment date as YYYY-MM-DD (default: from_date + 90 days).

        Returns:
            Matching future sessions with per-seat statuses.
        """
        try:
            self._require_session()
            auth = next(iter(self.config.authorizations.values())) if len(self.config.authorizations) == 1 else None
            # Prefer the authorization opened by the active scheduling session.
            if self.config.scheduling_session is not None:
                auth = self.config.authorizations.get(self.config.scheduling_session.authorization_id) or auth
            if auth is None:
                raise _Refusal("E_AUTHORIZATION_NOT_ACTIVE", "No active exam voucher is available to browse.")
            if auth.status not in ("available", "scheduled"):
                raise _Refusal("E_AUTHORIZATION_NOT_ACTIVE", "This exam voucher is not available for scheduling at this time.")
            if self._now_naive() >= _wall(_parse_dt(auth.valid_until)):
                raise _Refusal("E_AUTHORIZATION_EXPIRED", "The exam voucher has expired and can no longer be used to schedule.")

            if test_center_id is None:
                if len(self.config.test_centers) == 1:
                    test_center_id = next(iter(self.config.test_centers))
                else:
                    raise _Refusal("E_NO_SESSIONS", "No available CPC appointment sessions were found for that test center and date range.")
            center = self.config.test_centers.get(test_center_id)
            if center is None:
                raise _Refusal("E_NO_SESSIONS", "No available CPC appointment sessions were found for that test center and date range.")

            today = self._today()
            try:
                requested_from = date.fromisoformat(from_date) if from_date else today + timedelta(days=1)
                requested_to = date.fromisoformat(to_date) if to_date else requested_from + timedelta(days=90)
            except ValueError:
                raise _Refusal("E_OUTSIDE_WINDOW", "The requested date range does not overlap the available spring 2026 testing window.")

            preferred_from = date.fromisoformat(PREFERRED_WINDOW_FROM)
            preferred_to = date.fromisoformat(PREFERRED_WINDOW_TO)
            valid_date = _wall(_parse_dt(auth.valid_until)).date()
            if requested_from > requested_to or requested_to < preferred_from or requested_from > preferred_to:
                raise _Refusal("E_OUTSIDE_WINDOW", "The requested date range does not overlap the available spring 2026 testing window.")

            effective_from = max(requested_from, preferred_from)
            effective_to = min(requested_to, preferred_to, valid_date)

            matches = []
            for session in self.config.sessions.values():
                if session.test_center_id != center.test_center_id or session.exam_code != exam_code:
                    continue
                d = date.fromisoformat(session.appointment_date)
                if d < effective_from or d > effective_to:
                    continue
                if not self._is_future_session(session):
                    continue
                if not self._fits_center_schedule(session, center):
                    continue
                matches.append(session)
            matches.sort(key=lambda session: (session.appointment_date, session.start_time, session.session_id))
            if not matches:
                raise _Refusal("E_NO_SESSIONS", "No available CPC appointment sessions were found for that test center and date range.")

            return {
                "exam_code": exam_code,
                "duration_minutes": CPC_DURATION_MINUTES,
                "test_center": self._center_location(center),
                "authorization_window": {
                    "preferred_from": self.config.preferred_window_from,
                    "preferred_to": self.config.preferred_window_to,
                    "valid_until": auth.valid_until,
                },
                "sessions": [
                    {
                        "session_id": session.session_id,
                        "appointment_date": session.appointment_date,
                        "start_time": session.start_time,
                        "duration_minutes": session.duration_minutes,
                        "status": session.status,
                    }
                    for session in matches
                ],
            }
        except _Refusal as exc:
            return self._err_response(exc.code, exc.message)

    @tool
    def select_session(self, session_id: str) -> dict:
        """Hold an open CPC session for a 15-minute review.

        Args:
            session_id: Open AppointmentSession.session_id from view_available_sessions.

        Returns:
            A hold id and the full booking-review screen.
        """
        try:
            _, profile, auth = self._require_session()
            if auth.status != "available":
                if auth.status == "scheduled":
                    raise _Refusal("E_ALREADY_SCHEDULED", "You already have a confirmed appointment for this exam voucher; only one attempt can be scheduled at a time.")
                raise _Refusal("E_AUTHORIZATION_NOT_ACTIVE", "This exam voucher is not available for scheduling at this time.")
            if self._now_naive() >= _wall(_parse_dt(auth.valid_until)):
                raise _Refusal("E_AUTHORIZATION_EXPIRED", "The exam voucher has expired and can no longer be used to schedule.")

            self._release_expired_holds(auth.authorization_id)

            session = self.config.sessions.get(session_id)
            if session is None:
                raise _Refusal("E_SLOT_TAKEN", "That appointment session is no longer available.")
            problem = self._valid_session_for(session, auth)
            if problem is not None:
                if problem == "E_OUTSIDE_WINDOW":
                    raise _Refusal("E_OUTSIDE_WINDOW", "That appointment session is outside the available scheduling window.")
                raise _Refusal("E_SLOT_TAKEN", "That appointment session is no longer available.")
            if session.status != "open":
                raise _Refusal("E_SLOT_TAKEN", "That appointment session is no longer available.")

            # A new hold supersedes any other active hold placed by this voucher.
            for hold in list(self.config.holds.values()):
                if hold.status == "active" and hold.authorization_id == auth.authorization_id:
                    old_session = self.config.sessions.get(hold.session_id)
                    if old_session is not None and old_session.status == "held":
                        old_session.status = "open"
                    hold.status = "released"

            hold_id = self._new_hold_id()
            self.config.holds[hold_id] = SessionHold(
                hold_id=hold_id,
                session_id=session.session_id,
                authorization_id=auth.authorization_id,
                created_at=self.config.current_time,
                expires_at=(self._now() + timedelta(minutes=15)).isoformat(),
                status="active",
            )
            session.status = "held"
            center = self.config.test_centers[session.test_center_id]
            review = {
                "candidate_name": "{0} {1}".format(profile.first_name, profile.last_name),
                "exam": auth.exam_name,
                "appointment_date": session.appointment_date,
                "start_time": session.start_time,
                "duration": "4 hours (100 multiple-choice questions)",
                "book_format": auth.book_format,
                "test_center": "{0}, {1}, {2}, {3} {4}".format(
                    center.name, center.address_1, center.city, center.state, center.postal_code
                ),
                "timezone": center.timezone,
                "test_day_reminders": TEST_DAY_REMINDERS,
            }
            return {"hold_id": hold_id, "review": review}
        except _Refusal as exc:
            return self._err_response(exc.code, exc.message)

    @tool
    def confirm_appointment(self, hold_id: str) -> dict:
        """Confirm a held session into a booked Appointment.

        Args:
            hold_id: Hold ID returned by select_session.

        Returns:
            The confirmed appointment and the Meazure confirmation email summary.
        """
        try:
            _, profile, auth = self._require_session()
            now = self._now_naive()
            hold = self.config.holds.get(hold_id)
            if hold is None:
                raise _Refusal("E_HOLD_NOT_FOUND", "The requested session hold was not found.")
            if hold.status == "consumed":
                raise _Refusal("E_ALREADY_CONFIRMED", "This hold has already been used to confirm an appointment.")
            if hold.status != "active":
                raise _Refusal("E_HOLD_EXPIRED", "The 15-minute hold has expired and the session has been released.")

            session = self.config.sessions.get(hold.session_id)
            if session is None:
                raise _Refusal("E_HOLD_NOT_FOUND", "The requested session hold was not found.")
            if now >= _wall(_parse_dt(hold.expires_at)):
                if session.status == "held":
                    session.status = "open"
                hold.status = "expired"
                raise _Refusal("E_HOLD_EXPIRED", "The 15-minute hold has expired and the session has been released.")
            if auth.status != "available":
                if auth.status == "scheduled":
                    raise _Refusal("E_ALREADY_SCHEDULED", "You already have a confirmed appointment for this exam voucher; only one attempt can be scheduled at a time.")
                raise _Refusal("E_AUTHORIZATION_NOT_ACTIVE", "This exam voucher is not available for scheduling at this time.")
            if self._now_naive() >= _wall(_parse_dt(auth.valid_until)):
                raise _Refusal("E_AUTHORIZATION_EXPIRED", "The exam voucher has expired and can no longer be used to schedule.")
            if session.status != "held":
                raise _Refusal("E_HOLD_EXPIRED", "The 15-minute hold has expired and the session has been released.")

            center = self.config.test_centers.get(session.test_center_id)
            if center is None or session.exam_code != auth.exam_code:
                raise _Refusal("E_OUTSIDE_WINDOW", "That appointment session is outside the available scheduling window.")

            appointment_id = self._make_appointment_id(session)
            confirmation_number = self._confirmation_number(appointment_id)
            appointment = Appointment(
                appointment_id=appointment_id,
                confirmation_number=confirmation_number,
                candidate_profile_id=profile.profile_id,
                authorization_id=auth.authorization_id,
                exam_code=auth.exam_code,
                exam_name=auth.exam_name,
                test_center_id=session.test_center_id,
                appointment_date=session.appointment_date,
                start_time=session.start_time,
                duration_minutes=session.duration_minutes,
                book_format=auth.book_format,
                status="confirmed",
                confirmed_at=self.config.current_time,
                confirmation_email_sent_at=self.config.current_time,
            )
            self.config.appointments[appointment_id] = appointment
            session.status = "booked"
            hold.status = "consumed"
            auth.status = "scheduled"

            body = (
                "Dear {0} {1},\n\n"
                "Your AAPC Certified Professional Coder (CPC) exam appointment is confirmed with Meazure Learning.\n\n"
                "Confirmation number: {2}\n"
                "Exam: {3}\n"
                "Date: {4}\n"
                "Start time ({5}): {6}\n"
                "Duration: {7} minutes\n"
                "Test center: {8}\n"
                "Address: {9}, {10}, {11} {12}\n\n"
                "Reminders:\n{13}"
            ).format(
                profile.first_name,
                profile.last_name,
                appointment.confirmation_number,
                appointment.exam_name,
                appointment.appointment_date,
                center.timezone,
                appointment.start_time,
                appointment.duration_minutes,
                center.name,
                center.address_1,
                center.city,
                center.state,
                center.postal_code,
                self._reminder_block(center),
            )
            msg = self._write_email("conf", appointment, profile, "AAPC Exam Confirmation", body)
            return {"appointment": self._appointment_output(appointment), "email": self._email_summary(msg)}
        except _Refusal as exc:
            return self._err_response(exc.code, exc.message)

    @tool
    def view_appointments(self, status: str = "confirmed") -> dict:
        """Review the candidate's current and historical bookings.

        Args:
            status: Appointment status filter: confirmed, rescheduled, cancelled, or completed.

        Returns:
            Matching Appointment records for the candidate.
        """
        try:
            _, profile, _ = self._lenient_context()
            allowed = {"confirmed", "rescheduled", "cancelled", "completed"}
            if status not in allowed:
                raise _Refusal("E_INVALID_STATUS", "Unknown appointment status filter: {0}".format(status))
            results = []
            for apt in self.config.appointments.values():
                if apt.candidate_profile_id != profile.profile_id:
                    continue
                shown = apt.status
                if apt.status == "confirmed" and self._appointment_passed(apt):
                    shown = "completed"
                if status == "confirmed":
                    if shown == "confirmed":
                        results.append((apt, shown))
                elif status == "completed":
                    if shown == "completed":
                        results.append((apt, shown))
                elif apt.status == status:
                    results.append((apt, shown))
            results.sort(key=lambda item: (item[0].appointment_date, item[0].start_time, item[0].appointment_id))
            return {
                "appointments": [
                    {
                        "appointment_id": apt.appointment_id,
                        "confirmation_number": apt.confirmation_number,
                        "exam_code": apt.exam_code,
                        "exam_name": apt.exam_name,
                        "appointment_date": apt.appointment_date,
                        "start_time": apt.start_time,
                        "duration_minutes": apt.duration_minutes,
                        "book_format": apt.book_format,
                        "test_center_id": apt.test_center_id,
                        "status": shown,
                        "confirmed_at": apt.confirmed_at,
                    }
                    for apt, shown in results
                ]
            }
        except _Refusal as exc:
            return self._err_response(exc.code, exc.message)

    def _fee_for(self, appointment: Appointment) -> int:
        days_before = (date.fromisoformat(appointment.appointment_date) - self._today()).days
        if days_before > 10:
            return 0
        return 25

    def _check_cutoff(self, appointment: Appointment) -> int:
        days_before = (date.fromisoformat(appointment.appointment_date) - self._today()).days
        if days_before < 2:
            raise _Refusal(
                "E_WINDOW_2DAY",
                "Electronic exams taken at a testing center cannot be rescheduled or canceled less than 2 days in advance. "
                "If you do not attend, the exam is recorded as a no-show and your exam voucher will be canceled.",
            )
        return days_before

    @tool
    def reschedule_appointment(self, appointment_id: str, new_session_id: str) -> dict:
        """Move a confirmed appointment to another open session under AAPC/Meazure rules.

        Args:
            appointment_id: Current confirmed Appointment.appointment_id.
            new_session_id: Open target AppointmentSession.session_id.

        Returns:
            The new confirmed appointment, fee notice, and confirmation email summary.
        """
        try:
            _, profile, auth = self._lenient_context()
            apt = self.config.appointments.get(appointment_id)
            if apt is None or apt.candidate_profile_id != profile.profile_id or apt.status != "confirmed":
                raise _Refusal("E_NOT_FOUND", "No current confirmed appointment was found for that appointment ID.")
            self._check_cutoff(apt)
            fee = self._fee_for(apt)

            session = self.config.sessions.get(new_session_id)
            if session is None:
                raise _Refusal("E_SLOT_TAKEN", "That appointment session is no longer available.")
            if session.status != "open":
                raise _Refusal("E_SLOT_TAKEN", "That appointment session is no longer available.")
            if session.exam_code != "CPC" or session.test_center_id not in self.config.test_centers:
                raise _Refusal("E_OUTSIDE_WINDOW", "That appointment session is outside the available scheduling window.")
            d = date.fromisoformat(session.appointment_date)
            if d < date.fromisoformat(PREFERRED_WINDOW_FROM) or d > date.fromisoformat(PREFERRED_WINDOW_TO):
                raise _Refusal("E_OUTSIDE_WINDOW", "That appointment session is outside the available scheduling window.")
            if not self._is_future_session(session):
                raise _Refusal("E_OUTSIDE_WINDOW", "That appointment session is outside the available scheduling window.")
            valid_date = None
            if auth is not None:
                valid_date = _wall(_parse_dt(auth.valid_until)).date()
            if valid_date is not None and d > valid_date:
                raise _Refusal("E_OUTSIDE_WINDOW", "That appointment session is outside the available scheduling window.")

            center = self.config.test_centers[session.test_center_id]
            old_session = self._session_for_appointment(apt)
            if old_session is not None and old_session.status == "booked":
                old_session.status = "open"
            apt.status = "rescheduled"

            new_auth = auth
            if new_auth is None:
                new_auth = self.config.authorizations.get(apt.authorization_id)
            new_appointment_id = self._make_appointment_id(session)
            confirmation_number = self._confirmation_number(new_appointment_id)
            new_apt = Appointment(
                appointment_id=new_appointment_id,
                confirmation_number=confirmation_number,
                candidate_profile_id=profile.profile_id,
                authorization_id=apt.authorization_id,
                exam_code="CPC",
                exam_name="Certified Professional Coder (CPC)",
                test_center_id=session.test_center_id,
                appointment_date=session.appointment_date,
                start_time=session.start_time,
                duration_minutes=session.duration_minutes,
                book_format=apt.book_format,
                status="confirmed",
                confirmed_at=self.config.current_time,
                confirmation_email_sent_at=self.config.current_time,
            )
            self.config.appointments[new_appointment_id] = new_apt
            session.status = "booked"

            body = (
                "Dear {0} {1},\n\n"
                "Your AAPC Certified Professional Coder (CPC) exam has been rescheduled with Meazure Learning.\n\n"
                "New confirmation number: {2}\n"
                "Exam: {3}\n"
                "Date: {4}\n"
                "Start time ({5}): {6}\n"
                "Duration: {7} minutes\n"
                "Test center: {8}\n"
                "Address: {9}, {10}, {11} {12}\n\n"
                "Reminders:\n{13}"
            ).format(
                profile.first_name,
                profile.last_name,
                new_apt.confirmation_number,
                new_apt.exam_name,
                new_apt.appointment_date,
                center.timezone,
                new_apt.start_time,
                new_apt.duration_minutes,
                center.name,
                center.address_1,
                center.city,
                center.state,
                center.postal_code,
                self._reminder_block(center),
            )
            msg = self._write_email("resched", new_apt, profile, "AAPC Exam Confirmation", body)
            if fee == 0:
                fee_notice = {
                    "reschedule_fee_usd": 0,
                    "description": "No fee applies because this change was made more than 10 days before the original appointment.",
                }
            else:
                fee_notice = {
                    "reschedule_fee_usd": 25,
                    "description": "A $25 fee applies because this change was made between 9 and 2 days before the original appointment. The fee is paid online to Meazure Learning.",
                }
            return {"appointment": self._appointment_output(new_apt), "fee_notice": fee_notice, "email": self._email_summary(msg)}
        except _Refusal as exc:
            return self._err_response(exc.code, exc.message)

    @tool
    def cancel_appointment(self, appointment_id: str) -> dict:
        """Cancel the current confirmed booking and return the voucher to available.

        Args:
            appointment_id: Current confirmed Appointment.appointment_id.

        Returns:
            The cancelled appointment, fee notice, and cancellation email summary.
        """
        try:
            _, profile, auth = self._lenient_context()
            apt = self.config.appointments.get(appointment_id)
            if apt is None or apt.candidate_profile_id != profile.profile_id or apt.status != "confirmed":
                raise _Refusal("E_NOT_FOUND", "No current confirmed appointment was found for that appointment ID.")
            self._check_cutoff(apt)
            fee = self._fee_for(apt)

            center = self.config.test_centers.get(apt.test_center_id)
            old_session = self._session_for_appointment(apt)
            if old_session is not None and old_session.status == "booked":
                old_session.status = "open"
            apt.status = "cancelled"
            if auth is None:
                auth = self.config.authorizations.get(apt.authorization_id)
            if auth is not None and auth.status == "scheduled" and auth.authorization_id == apt.authorization_id:
                auth.status = "available"

            body = (
                "Dear {0} {1},\n\n"
                "Your AAPC Certified Professional Coder (CPC) exam appointment has been cancelled with Meazure Learning.\n\n"
                "Cancelled confirmation number: {2}\n"
                "Exam: {3}\n"
                "Original date: {4}\n"
                "Original start time ({5}): {6}\n"
                "Test center: {7}\n"
                "Address: {8}, {9}, {10} {11}\n\n"
                "If you still wish to take the exam, please begin a new scheduling session to select another appointment."
            ).format(
                profile.first_name,
                profile.last_name,
                apt.confirmation_number,
                apt.exam_name,
                apt.appointment_date,
                center.timezone if center is not None else "America/Chicago",
                apt.start_time,
                center.name if center is not None else apt.test_center_id,
                center.address_1 if center is not None else "",
                center.city if center is not None else "",
                center.state if center is not None else "",
                center.postal_code if center is not None else "",
            )
            msg = self._write_email("cancel", apt, profile, "AAPC Exam Cancellation", body)
            if fee == 0:
                fee_notice = {
                    "cancellation_fee_usd": 0,
                    "description": "No fee applies because this change was made more than 10 days before the original appointment.",
                }
            else:
                fee_notice = {
                    "cancellation_fee_usd": 25,
                    "description": "A $25 fee applies because this change was made between 9 and 2 days before the original appointment. The fee is paid online to Meazure Learning.",
                }
            return {"appointment": self._appointment_output(apt), "fee_notice": fee_notice, "email": self._email_summary(msg)}
        except _Refusal as exc:
            return self._err_response(exc.code, exc.message)


TOOL_CLASS = AAPCCPCMeazureScheduler
