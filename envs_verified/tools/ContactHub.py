"""ContactHub - contact desk of the Millbrook Community Advice telephone advice line."""

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tz database presence varies
    from zoneinfo import ZoneInfo

    LONDON_TZ = ZoneInfo("Europe/London")
except Exception:  # pragma: no cover
    LONDON_TZ = timezone(timedelta(hours=1))

UTC = timezone.utc
TIME_ZONE_NAME = "Europe/London"
OPERATOR = "contact.desk"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"

CHANNEL_TYPES = ["sms", "voice", "email"]
VERIFICATION_METHODS = {
    "sms": ["sms_code", "caller_confirmation"],
    "voice": ["voice_code", "caller_confirmation"],
    "email": ["email_code", "caller_confirmation"],
}
CODE_METHODS = ["sms_code", "voice_code", "email_code"]
VERIFICATION_STATES = ["unverified", "pending", "verified", "failed", "expired", "revoked"]
REVOCATION_REASONS = [
    "wrong_number",
    "caller_revoked",
    "recipient_opt_out",
    "replaced_by_new_number",
    "no_longer_reachable",
    "data_quality_error",
]
VOID_REASONS = [
    "wrong_destination",
    "wrong_template",
    "duplicate",
    "submitted_in_error",
    "appointment_changed",
    "channel_revoked",
]
CANCELLATION_REASONS = [
    "referral_withdrawn",
    "consent_withdrawn",
    "caller_withdrew_request",
    "duplicate_task",
    "task_raised_in_error",
]
CALLBACK_OUTCOMES = [
    "reached_completed",
    "no_answer",
    "wrong_number",
    "declined",
    "reschedule_requested",
]
DELIVERY_STATUSES = ["queued", "sent", "delivered", "undelivered", "failed"]
TERMINAL_STATUSES = ["delivered", "failed"]
CODE_VALIDITY_SECONDS = 600
MAX_ATTEMPTS = 5
MAX_STARTS_PER_HOUR = 3

PROVIDER_ERRORS = [
    {"code": "21211", "message": "Invalid 'To' number"},
    {"code": "21614", "message": "'To' number is not a valid mobile number"},
    {"code": "21610", "message": "Attempt to send to unsubscribed recipient"},
    {"code": "30003", "message": "Unreachable destination handset"},
    {"code": "30004", "message": "Message blocked"},
    {"code": "30005", "message": "Unknown destination handset"},
    {"code": "30006", "message": "Landline or unreachable carrier"},
    {"code": "30007", "message": "Carrier violation"},
    {"code": "30008", "message": "Unknown error"},
    {"code": "bounce", "message": "Email bounced at the receiving server"},
    {"code": "dropped", "message": "Email dropped by the provider"},
]
PROVIDER_ERROR_CODES = {entry["code"] for entry in PROVIDER_ERRORS}

TEMPLATES = [
    {
        "template_code": "appointment_confirmation_v1",
        "template_version": "v1",
        "required_variables": [
            "appointment_reference",
            "local_date",
            "local_start_time",
            "mode",
            "office",
        ],
        "body_cap": 480,
    },
    {
        "template_code": "appointment_change_v1",
        "template_version": "v1",
        "required_variables": [
            "appointment_reference",
            "local_date",
            "local_start_time",
            "mode",
            "office",
            "previous_local_date",
            "previous_local_start_time",
        ],
        "body_cap": 480,
    },
    {
        "template_code": "appointment_cancelled_v1",
        "template_version": "v1",
        "required_variables": ["appointment_reference", "local_date"],
        "body_cap": 480,
    },
    {
        "template_code": "callback_scheduled_v1",
        "template_version": "v1",
        "required_variables": ["window_from_local", "window_to_local", "time_zone"],
        "body_cap": 480,
    },
    {
        "template_code": "callback_unsuccessful_v1",
        "template_version": "v1",
        "required_variables": ["window_from_local"],
        "body_cap": 480,
    },
    {
        "template_code": "case_message_v1",
        "template_version": "v1",
        "required_variables": ["subject", "body"],
        "body_cap": 480,
    },
]
PURPOSE_TEMPLATE = {
    "booking_confirmation": "appointment_confirmation_v1",
    "booking_change": "appointment_change_v1",
    "booking_cancelled": "appointment_cancelled_v1",
    "callback_scheduled": "callback_scheduled_v1",
    "callback_unsuccessful": "callback_unsuccessful_v1",
    "case_message": "case_message_v1",
}
PURPOSE_STATUS = {
    "booking_confirmation": "confirmed",
    "booking_change": "rescheduled",
    "booking_cancelled": "cancelled",
}
MODE_TEXT = {
    "in_person": "in person",
    "telephone": "by telephone",
    "home_visit": "home visit",
}

E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
LOCAL_WALL_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")
MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field:
        body["field"] = field
    return {"error": body}


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("instant must be a string")
    text = value.strip()
    if not text:
        raise ValueError("instant must not be empty")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _iso_utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def _local(moment: datetime) -> datetime:
    return moment.astimezone(LONDON_TZ)


def _parse_local_wall(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("local time must be a string")
    text = value.strip()
    if not LOCAL_WALL_RE.match(text):
        raise ValueError("local time must be YYYY-MM-DDTHH:MM")
    naive = datetime.strptime(text, "%Y-%m-%dT%H:%M")
    if naive.strftime("%Y-%m-%dT%H:%M") != text:
        raise ValueError("local time must be a valid calendar date")
    return naive.replace(tzinfo=LONDON_TZ)


def _local_wall_str(moment: datetime) -> str:
    return moment.astimezone(LONDON_TZ).strftime("%Y-%m-%dT%H:%M")


def _long_date(moment: datetime) -> str:
    local = moment.astimezone(LONDON_TZ)
    return "%d %s %d" % (local.day, MONTHS[local.month - 1], local.year)


def _long_datetime(moment: datetime) -> str:
    return "%s %s" % (_long_date(moment), moment.astimezone(LONDON_TZ).strftime("%H:%M"))


def _local_datetime_text(wall: str) -> str:
    return _long_datetime(_parse_local_wall(wall))


def _utc_offset_text(moment: datetime) -> str:
    offset = _local(moment).utcoffset() or timedelta(0)
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return "%s%02d:%02d" % (sign, total // 3600, (total % 3600) // 60)


def _destination_display(destination: str, channel_type: str) -> str:
    if channel_type == "email":
        return destination
    digits = destination[1:]
    if digits.startswith("44") and len(digits) > 4:
        national = digits[2:]
        if len(national) == 10:
            return "+44 %s %s" % (national[:4], national[4:])
        return "+44 %s" % national
    return "+%s %s" % (digits[:2], digits[2:])


def _verification_code(seq: int) -> str:
    return "%06d" % (100000 + (seq * 7919) % 900000)


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------

ChannelType = Literal["sms", "voice", "email"]
VerificationMethod = Literal["caller_confirmation", "sms_code", "voice_code", "email_code"]
VerificationState = Literal["unverified", "pending", "verified", "failed", "expired", "revoked"]
RevocationReason = Literal[
    "wrong_number",
    "caller_revoked",
    "recipient_opt_out",
    "replaced_by_new_number",
    "no_longer_reachable",
    "data_quality_error",
]
MessagePurpose = Literal[
    "booking_confirmation",
    "booking_change",
    "booking_cancelled",
    "callback_scheduled",
    "callback_unsuccessful",
    "case_message",
]
ProviderStatus = Literal["queued", "sent", "delivered", "undelivered", "failed"]
VoidReason = Literal[
    "wrong_destination",
    "wrong_template",
    "duplicate",
    "submitted_in_error",
    "appointment_changed",
    "channel_revoked",
]
CancellationReason = Literal[
    "referral_withdrawn",
    "consent_withdrawn",
    "caller_withdrew_request",
    "duplicate_task",
    "task_raised_in_error",
]
CallbackOutcome = Literal[
    "reached_completed",
    "no_answer",
    "wrong_number",
    "declined",
    "reschedule_requested",
]


class ContactChannel(BaseModel):
    """A contact detail ContactHub holds for one CaseLink person reference."""

    contact_channel_id: str = Field(description="Local ContactHub channel identifier.")
    person_reference: str = Field(description="CaseLink person reference.")
    channel_type: ChannelType = Field(description="sms, voice or email.")
    destination: str = Field(description="E.164 number or email address.")
    destination_display: str = Field(description="Display form of the destination.")
    evidence_type: Literal["caller_confirmation", "caller_statement"] = Field(
        description="Strength of the evidence cited when the channel was registered."
    )
    evidence_call_reference: Optional[str] = Field(
        default=None, description="CallDesk call reference cited as confirmation evidence."
    )
    verification_state: VerificationState = Field(default="unverified")
    verified_at: Optional[str] = Field(default=None)
    verification_method: Optional[VerificationMethod] = Field(default=None)
    latest_verification_reference: Optional[str] = Field(default=None)
    revoked_at: Optional[str] = Field(default=None)
    revocation_reason_code: Optional[RevocationReason] = Field(default=None)
    revocation_note: Optional[str] = Field(default=None)
    replaced_by_destination: Optional[str] = Field(default=None)
    created_at: str = Field(description="Desk instant the channel was registered.")
    updated_at: str = Field(description="Desk instant of the last change.")


class ChannelVerification(BaseModel):
    """One verification attempt against one contact channel."""

    verification_reference: str = Field(description="Local verification identifier.")
    contact_channel_id: str = Field(description="Channel being verified.")
    person_reference: str = Field(description="CaseLink person reference.")
    channel_type: ChannelType = Field(description="Channel type.")
    destination: str = Field(description="Destination the attempt was issued to.")
    method: VerificationMethod = Field(description="Verification method used.")
    status: Literal["pending", "approved", "expired", "too_many_attempts", "cancelled"] = Field(
        default="pending"
    )
    attempts_used: int = Field(default=0, ge=0)
    max_attempts: int = Field(default=MAX_ATTEMPTS, ge=1)
    issued_at: str = Field(description="Desk instant the attempt was issued.")
    expires_at: str = Field(description="Desk instant the one-time code expires.")
    approved_at: Optional[str] = Field(default=None)
    locale: str = Field(default="en-GB")
    code: Optional[str] = Field(default=None, description="Simulator-issued one-time code.")


class CaseThread(BaseModel):
    """The private conversation for one person and referral."""

    thread_id: str = Field(description="Local thread identifier.")
    person_reference: str = Field(description="CaseLink person reference.")
    referral_reference: str = Field(description="CaseLink referral reference.")
    household_reference: str = Field(description="CaseLink household reference.")
    subject: str = Field(description="Thread subject line.")
    consent_reference: str = Field(description="CallDesk consent reference authorising the thread.")
    opened_at: str = Field(description="Desk instant the thread was opened.")
    opened_by: str = Field(description="Desk operator that opened the thread.")
    last_message_at: Optional[str] = Field(default=None)
    state: Literal["open", "closed"] = Field(default="open")


class OutboundMessage(BaseModel):
    """One template-bound message submitted to a provider for one thread."""

    message_reference: str = Field(description="Local message identifier.")
    thread_id: str = Field(description="Thread the message belongs to.")
    person_reference: str = Field(description="CaseLink person reference.")
    referral_reference: str = Field(description="CaseLink referral reference.")
    purpose_code: MessagePurpose = Field(description="Purpose of the message.")
    contact_channel_id: str = Field(description="Channel the message was sent through.")
    channel_type: ChannelType = Field(description="Channel type snapshot.")
    destination_snapshot: str = Field(description="Destination as submitted.")
    template_code: str = Field(description="Template code used.")
    template_version: str = Field(description="Template version used.")
    variables: Dict[str, str] = Field(default_factory=dict, description="Rendered template variables.")
    body: str = Field(description="Rendered body exactly as sent.")
    submitted_at: str = Field(description="Desk instant the message was submitted.")
    submitted_by: str = Field(description="Desk operator that submitted the message.")
    provider_message_reference: str = Field(description="Simulator provider message reference.")
    consent_reference: str = Field(description="CallDesk consent reference cited for the send.")
    appointment_reference: Optional[str] = Field(default=None)
    callback_task_reference: Optional[str] = Field(default=None)
    latest_receipt_reference: Optional[str] = Field(default=None)
    replaces_message_reference: Optional[str] = Field(default=None)
    voided_at: Optional[str] = Field(default=None)
    void_reason_code: Optional[VoidReason] = Field(default=None)
    void_note: Optional[str] = Field(default=None)


class DeliveryReceipt(BaseModel):
    """Append-only provider evidence for one outbound message."""

    receipt_reference: str = Field(description="Local receipt identifier.")
    message_reference: str = Field(description="Message the receipt describes.")
    provider_message_reference: str = Field(description="Provider message reference.")
    provider_status: ProviderStatus = Field(description="Provider status reported.")
    occurred_at: str = Field(description="Provider instant of the event.")
    received_at: str = Field(description="Desk instant the receipt was recorded.")
    error_code: Optional[str] = Field(default=None)
    error_message: Optional[str] = Field(default=None)
    source: Literal["provider_callback", "manual_entry"] = Field(description="Receipt source.")


class AppointmentHandoff(BaseModel):
    """The desk's mirror of one AppointmentDesk booking revision."""

    handoff_reference: str = Field(description="Revision identifier appointment#rN.")
    appointment_reference: str = Field(description="AppointmentDesk booking reference.")
    handoff_revision: int = Field(ge=1)
    referral_reference: str = Field(description="CaseLink referral reference.")
    person_reference: str = Field(description="CaseLink person reference.")
    household_reference: str = Field(description="CaseLink household reference.")
    consent_reference: str = Field(description="CallDesk consent reference.")
    appointment_mode: Literal["in_person", "telephone", "home_visit"] = Field(description="Mode.")
    starts_at_local: str = Field(description="Local Europe/London start YYYY-MM-DDTHH:MM.")
    starts_at_utc: str = Field(description="UTC instant of the start.")
    duration_minutes: int = Field(ge=1)
    office_code: Optional[str] = Field(default=None)
    room_or_line_code: Optional[str] = Field(default=None)
    appointment_status: Literal["confirmed", "rescheduled", "cancelled"] = Field(
        description="Status mirrored from AppointmentDesk."
    )
    previous_starts_at_local: Optional[str] = Field(default=None)
    source_reference: str = Field(description="Mirrored source reference for audit.")
    recorded_at: str = Field(description="Desk instant the revision was mirrored.")


class CallbackRequestHandoff(BaseModel):
    """The desk's mirror of one submitted CallDesk callback request."""

    callback_request_reference: str = Field(description="CallDesk callback request reference.")
    call_reference: str = Field(description="CallDesk call reference.")
    person_reference: str = Field(description="CaseLink person reference.")
    referral_reference: str = Field(description="CaseLink referral reference.")
    household_reference: str = Field(description="CaseLink household reference.")
    consent_reference: str = Field(description="CallDesk consent reference.")
    channel_requested: ChannelType = Field(description="Channel the caller asked for.")
    stated_phone_e164: str = Field(description="Number as stated; never used for contact.")
    caller_confirmed_number_e164: str = Field(description="Caller-confirmed number for contact.")
    urgency: Literal["routine", "priority"] = Field(description="Requested urgency.")
    requested_window_note: Optional[str] = Field(default=None)
    stated_earliest_local: Optional[str] = Field(default=None)
    submitted_at: str = Field(description="Instant CallDesk submitted the request.")
    recorded_at: str = Field(description="Desk instant the request was mirrored.")


class ReferralStandingNotice(BaseModel):
    """The referral standing the desk was told, used only to stop work."""

    notice_reference: str = Field(description="Local notice identifier.")
    referral_reference: str = Field(description="CaseLink referral reference.")
    standing: Literal["active", "unresolved", "withdrawn"] = Field(description="Mirrored standing.")
    observed_at: str = Field(description="CaseLink instant of the notice.")
    source_reference: str = Field(description="CaseLink notice reference.")
    recorded_at: str = Field(description="Desk instant the notice was mirrored.")


class CallbackTask(BaseModel):
    """The desk's own callback work item."""

    task_reference: str = Field(description="Local task identifier.")
    callback_request_reference: str = Field(description="Mirrored CallDesk request reference.")
    person_reference: str = Field(description="CaseLink person reference.")
    referral_reference: str = Field(description="CaseLink referral reference.")
    household_reference: str = Field(description="CaseLink household reference.")
    contact_channel_id: str = Field(description="Channel used for the callback.")
    destination_snapshot: str = Field(description="Destination used for the callback.")
    window_from_local: str = Field(description="Local window start YYYY-MM-DDTHH:MM.")
    window_to_local: str = Field(description="Local window end YYYY-MM-DDTHH:MM.")
    time_zone: str = Field(default=TIME_ZONE_NAME)
    urgency: Literal["routine", "priority"] = Field(description="Urgency carried from the request.")
    consent_reference: str = Field(description="CallDesk consent reference.")
    state: Literal["open", "completed", "cancelled"] = Field(default="open")
    requires_new_channel: bool = Field(default=False)
    created_at: str = Field(description="Desk instant the task was created.")
    created_by: str = Field(description="Desk operator that created the task.")
    completed_at: Optional[str] = Field(default=None)
    cancelled_at: Optional[str] = Field(default=None)
    cancellation_reason_code: Optional[CancellationReason] = Field(default=None)
    cancellation_note: Optional[str] = Field(default=None)
    latest_receipt_reference: Optional[str] = Field(default=None)
    latest_outcome_code: Optional[CallbackOutcome] = Field(default=None)


class CallbackReceipt(BaseModel):
    """Append-only outcome evidence for one callback attempt."""

    receipt_reference: str = Field(description="Local callback receipt identifier.")
    task_reference: str = Field(description="Task the attempt belongs to.")
    attempted_at: str = Field(description="Instant the attempt was made.")
    outcome_code: CallbackOutcome = Field(description="Outcome of the attempt.")
    note: Optional[str] = Field(default=None)
    recorded_by: str = Field(description="Desk operator that recorded the attempt.")
    contact_channel_id: str = Field(description="Channel actually used.")
    destination_snapshot: str = Field(description="Destination actually used.")


class ConsentWithdrawal(BaseModel):
    """A CallDesk consent reference the desk was told has been withdrawn."""

    consent_reference: str = Field(description="CallDesk consent reference withdrawn.")
    withdrawn_at: str = Field(description="Desk instant the withdrawal was recorded.")
    source_reference: str = Field(description="CallDesk withdrawal notice reference.")
    recorded_at: str = Field(description="Desk instant the record was written.")


class DestinationSuppression(BaseModel):
    """A per (channel type, destination) opt-out that outlives one channel record."""

    suppression_key: str = Field(description="Composite key channel_type|destination.")
    channel_type: ChannelType = Field(description="Channel type suppressed.")
    destination: str = Field(description="Destination suppressed.")
    reason_code: str = Field(description="Reason the suppression was recorded.")
    source_reference: str = Field(description="Channel or notice that created it.")
    recorded_at: str = Field(description="Desk instant the suppression was recorded.")
    lifted_at: Optional[str] = Field(default=None)
    lift_reference: Optional[str] = Field(default=None)


class MainModel(BaseModel):
    """Complete ContactHub state."""

    current_time: str = Field(default=INITIAL_TIME, description="Desk clock, ISO-8601 UTC instant.")
    channel_seq: int = Field(default=0, ge=0)
    verification_seq: int = Field(default=0, ge=0)
    thread_seq: int = Field(default=0, ge=0)
    message_seq: int = Field(default=0, ge=0)
    receipt_seq: int = Field(default=0, ge=0)
    task_seq: int = Field(default=0, ge=0)
    callback_receipt_seq: int = Field(default=0, ge=0)
    notice_seq: int = Field(default=0, ge=0)
    provider_seq: int = Field(default=0, ge=0)
    contact_channels: Dict[str, ContactChannel] = Field(default_factory=dict)
    channel_verifications: Dict[str, ChannelVerification] = Field(default_factory=dict)
    case_threads: Dict[str, CaseThread] = Field(default_factory=dict)
    outbound_messages: Dict[str, OutboundMessage] = Field(default_factory=dict)
    delivery_receipts: Dict[str, DeliveryReceipt] = Field(default_factory=dict)
    appointment_handoffs: Dict[str, AppointmentHandoff] = Field(default_factory=dict)
    callback_request_handoffs: Dict[str, CallbackRequestHandoff] = Field(default_factory=dict)
    referral_notices: Dict[str, ReferralStandingNotice] = Field(default_factory=dict)
    callback_tasks: Dict[str, CallbackTask] = Field(default_factory=dict)
    callback_receipts: Dict[str, CallbackReceipt] = Field(default_factory=dict)
    consent_withdrawals: Dict[str, ConsentWithdrawal] = Field(default_factory=dict)
    destination_suppressions: Dict[str, DestinationSuppression] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    ContactChannel,
    ChannelVerification,
    CaseThread,
    OutboundMessage,
    DeliveryReceipt,
    AppointmentHandoff,
    CallbackRequestHandoff,
    ReferralStandingNotice,
    CallbackTask,
    CallbackReceipt,
    ConsentWithdrawal,
    DestinationSuppression,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/channel_seq",
        "/verification_seq",
        "/thread_seq",
        "/message_seq",
        "/receipt_seq",
        "/task_seq",
        "/callback_receipt_seq",
        "/notice_seq",
        "/provider_seq",
    ],
    "collections": {
        "/contact_channels": {"key": "contact_channel_id", "counter": "/channel_seq"},
        "/channel_verifications": {"key": "verification_reference", "counter": "/verification_seq"},
        "/case_threads": {"key": "thread_id", "counter": "/thread_seq"},
        "/outbound_messages": {"key": "message_reference", "counter": "/message_seq"},
        "/delivery_receipts": {"key": "receipt_reference", "counter": "/receipt_seq"},
        "/callback_tasks": {"key": "task_reference", "counter": "/task_seq"},
        "/callback_receipts": {"key": "receipt_reference", "counter": "/callback_receipt_seq"},
        "/referral_notices": {"key": "notice_reference", "counter": "/notice_seq"},
        "/consent_withdrawals": {"key": "consent_reference"},
        "/appointment_handoffs": {"key": "handoff_reference"},
        "/callback_request_handoffs": {"key": "callback_request_reference"},
        "/destination_suppressions": {"key": "suppression_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain links an authoring write could break."""
    channels = after.get("contact_channels", {}) or {}
    threads = after.get("case_threads", {}) or {}
    messages = after.get("outbound_messages", {}) or {}
    receipts = after.get("delivery_receipts", {}) or {}
    tasks = after.get("callback_tasks", {}) or {}
    callback_receipts = after.get("callback_receipts", {}) or {}
    verifications = after.get("channel_verifications", {}) or {}

    for ref, message in messages.items():
        if message.get("thread_id") not in threads:
            raise ValueError(
                "outbound message %s: thread_id %s does not exist; create the thread first"
                % (ref, message.get("thread_id"))
            )
        if message.get("contact_channel_id") not in channels:
            raise ValueError(
                "outbound message %s: contact_channel_id %s does not exist; register the channel first"
                % (ref, message.get("contact_channel_id"))
            )
    for ref, receipt in receipts.items():
        if receipt.get("message_reference") not in messages:
            raise ValueError(
                "delivery receipt %s: message_reference %s does not exist; record the message first"
                % (ref, receipt.get("message_reference"))
            )
    for ref, verification in verifications.items():
        if verification.get("contact_channel_id") not in channels:
            raise ValueError(
                "verification %s: contact_channel_id %s does not exist; register the channel first"
                % (ref, verification.get("contact_channel_id"))
            )
    for ref, task in tasks.items():
        if task.get("contact_channel_id") not in channels:
            raise ValueError(
                "callback task %s: contact_channel_id %s does not exist; register the channel first"
                % (ref, task.get("contact_channel_id"))
            )
    for ref, receipt in callback_receipts.items():
        if receipt.get("task_reference") not in tasks:
            raise ValueError(
                "callback receipt %s: task_reference %s does not exist; create the task first"
                % (ref, receipt.get("task_reference"))
            )


class ContactHub:
    """Contact desk of the Millbrook Community Advice telephone advice line."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internals ---------------------------------------------------------
    def _now(self, cfg: MainModel) -> datetime:
        return _parse_instant(cfg.current_time)

    def _next_id(self, cfg: MainModel, seq_field: str, prefix: str, collection: dict, width: int = 6) -> str:
        seq = getattr(cfg, seq_field)
        while True:
            seq += 1
            candidate = "%s-%0*d" % (prefix, width, seq)
            if candidate not in collection:
                setattr(cfg, seq_field, seq)
                return candidate

    def _next_provider_reference(self, cfg: MainModel) -> str:
        seq = cfg.provider_seq
        while True:
            seq += 1
            candidate = "PM-%05d" % (88000 + seq)
            if all(m.provider_message_reference != candidate for m in cfg.outbound_messages.values()):
                cfg.provider_seq = seq
                return candidate

    def _supp_key(self, channel_type: str, destination: str) -> str:
        return "%s|%s" % (channel_type, destination)

    def _suppression(self, cfg: MainModel, channel_type: str, destination: str):
        return cfg.destination_suppressions.get(self._supp_key(channel_type, destination))

    def _is_suppressed(self, cfg: MainModel, channel_type: str, destination: str) -> bool:
        suppression = self._suppression(cfg, channel_type, destination)
        return bool(suppression is not None and not suppression.lifted_at)

    def _consent_withdrawn(self, cfg: MainModel, consent_reference: str) -> bool:
        return consent_reference in cfg.consent_withdrawals

    def _latest_notice(self, cfg: MainModel, referral_reference: str):
        rows = [n for n in cfg.referral_notices.values() if n.referral_reference == referral_reference]
        if not rows:
            return None
        rows.sort(key=lambda n: (n.observed_at, n.notice_reference))
        return rows[-1]

    def _notices_for(self, cfg: MainModel, referral_reference: str) -> List[ReferralStandingNotice]:
        rows = [n for n in cfg.referral_notices.values() if n.referral_reference == referral_reference]
        rows.sort(key=lambda n: (n.observed_at, n.notice_reference))
        return rows

    def _handoff_revisions(self, cfg: MainModel, appointment_reference: str) -> List[AppointmentHandoff]:
        rows = [h for h in cfg.appointment_handoffs.values() if h.appointment_reference == appointment_reference]
        rows.sort(key=lambda h: h.handoff_revision)
        return rows

    def _governing_handoff(self, cfg: MainModel, appointment_reference: str):
        rows = self._handoff_revisions(cfg, appointment_reference)
        return rows[-1] if rows else None

    def _thread_for(self, cfg: MainModel, person_reference: str, referral_reference: str):
        for thread in cfg.case_threads.values():
            if thread.person_reference == person_reference and thread.referral_reference == referral_reference:
                return thread
        return None

    def _open_thread(
        self,
        cfg: MainModel,
        person_reference: str,
        referral_reference: str,
        household_reference: str,
        subject: str,
        consent_reference: str,
        now_iso: str,
    ) -> CaseThread:
        thread = self._thread_for(cfg, person_reference, referral_reference)
        if thread is not None:
            return thread
        thread_id = self._next_id(cfg, "thread_seq", "TH", cfg.case_threads)
        thread = CaseThread(
            thread_id=thread_id,
            person_reference=person_reference,
            referral_reference=referral_reference,
            household_reference=household_reference,
            subject=subject,
            consent_reference=consent_reference,
            opened_at=now_iso,
            opened_by=OPERATOR,
            last_message_at=None,
            state="open",
        )
        cfg.case_threads[thread_id] = thread
        return thread

    def _messages_for_thread(self, cfg: MainModel, thread_id: str) -> List[OutboundMessage]:
        rows = [m for m in cfg.outbound_messages.values() if m.thread_id == thread_id]
        rows.sort(key=lambda m: (m.submitted_at, m.message_reference))
        return rows

    def _message_status(self, cfg: MainModel, message: OutboundMessage) -> str:
        if message.voided_at:
            return "voided"
        latest = message.latest_receipt_reference
        if latest and latest in cfg.delivery_receipts:
            return cfg.delivery_receipts[latest].provider_status
        return "queued"

    def _receipts_for(self, cfg: MainModel, message_reference: str) -> List[DeliveryReceipt]:
        rows = [r for r in cfg.delivery_receipts.values() if r.message_reference == message_reference]
        rows.sort(key=lambda r: (r.occurred_at, r.receipt_reference))
        return rows

    def _attempts_for(self, cfg: MainModel, task_reference: str) -> List[CallbackReceipt]:
        rows = [r for r in cfg.callback_receipts.values() if r.task_reference == task_reference]
        rows.sort(key=lambda r: (r.attempted_at, r.receipt_reference))
        return rows

    def _channel_dict(self, cfg: MainModel, channel: ContactChannel) -> dict:
        suppression = self._suppression(cfg, channel.channel_type, channel.destination)
        suppressed = bool(suppression is not None and not suppression.lifted_at)
        return {
            "contact_channel_id": channel.contact_channel_id,
            "person_reference": channel.person_reference,
            "channel_type": channel.channel_type,
            "destination": channel.destination,
            "destination_display": channel.destination_display,
            "verification_state": channel.verification_state,
            "verified_at": channel.verified_at,
            "verification_method": channel.verification_method,
            "latest_verification_reference": channel.latest_verification_reference,
            "evidence_type": channel.evidence_type,
            "evidence_call_reference": channel.evidence_call_reference,
            "revoked_at": channel.revoked_at,
            "revocation_reason_code": channel.revocation_reason_code,
            "revocation_note": channel.revocation_note,
            "replaced_by_destination": channel.replaced_by_destination,
            "suppressed": suppressed,
            "suppression_reason_code": suppression.reason_code if suppressed else None,
            "created_at": channel.created_at,
            "updated_at": channel.updated_at,
        }

    def _verification_dict(self, verification: ChannelVerification, channel_state: str) -> dict:
        return {
            "verification_reference": verification.verification_reference,
            "contact_channel_id": verification.contact_channel_id,
            "person_reference": verification.person_reference,
            "channel_type": verification.channel_type,
            "destination": verification.destination,
            "method": verification.method,
            "status": verification.status,
            "attempts_used": verification.attempts_used,
            "max_attempts": verification.max_attempts,
            "issued_at": verification.issued_at,
            "expires_at": verification.expires_at,
            "approved_at": verification.approved_at,
            "locale": verification.locale,
            "channel_verification_state": channel_state,
        }

    def _receipt_dict(self, receipt: DeliveryReceipt) -> dict:
        return {
            "receipt_reference": receipt.receipt_reference,
            "message_reference": receipt.message_reference,
            "provider_message_reference": receipt.provider_message_reference,
            "provider_status": receipt.provider_status,
            "occurred_at": receipt.occurred_at,
            "received_at": receipt.received_at,
            "error_code": receipt.error_code,
            "error_message": receipt.error_message,
            "source": receipt.source,
        }

    def _message_dict(self, cfg: MainModel, message: OutboundMessage) -> dict:
        return {
            "message_reference": message.message_reference,
            "thread_id": message.thread_id,
            "person_reference": message.person_reference,
            "referral_reference": message.referral_reference,
            "purpose_code": message.purpose_code,
            "template_code": message.template_code,
            "template_version": message.template_version,
            "variables": dict(message.variables),
            "body": message.body,
            "contact_channel_id": message.contact_channel_id,
            "channel_type": message.channel_type,
            "destination_snapshot": message.destination_snapshot,
            "appointment_reference": message.appointment_reference,
            "callback_task_reference": message.callback_task_reference,
            "consent_reference": message.consent_reference,
            "status": self._message_status(cfg, message),
            "submitted_at": message.submitted_at,
            "submitted_by": message.submitted_by,
            "provider_message_reference": message.provider_message_reference,
            "latest_receipt_reference": message.latest_receipt_reference,
            "replaces_message_reference": message.replaces_message_reference,
            "voided_at": message.voided_at,
            "void_reason_code": message.void_reason_code,
            "void_note": message.void_note,
            "receipts": [self._receipt_dict(r) for r in self._receipts_for(cfg, message.message_reference)],
        }

    def _attempt_dict(self, receipt: CallbackReceipt) -> dict:
        return {
            "receipt_reference": receipt.receipt_reference,
            "task_reference": receipt.task_reference,
            "attempted_at": receipt.attempted_at,
            "outcome_code": receipt.outcome_code,
            "note": receipt.note,
            "recorded_by": receipt.recorded_by,
            "contact_channel_id": receipt.contact_channel_id,
            "destination_snapshot": receipt.destination_snapshot,
        }

    def _task_dict(self, cfg: MainModel, task: CallbackTask) -> dict:
        return {
            "task_reference": task.task_reference,
            "callback_request_reference": task.callback_request_reference,
            "person_reference": task.person_reference,
            "referral_reference": task.referral_reference,
            "household_reference": task.household_reference,
            "contact_channel_id": task.contact_channel_id,
            "destination_snapshot": task.destination_snapshot,
            "window_from_local": task.window_from_local,
            "window_to_local": task.window_to_local,
            "time_zone": task.time_zone,
            "urgency": task.urgency,
            "consent_reference": task.consent_reference,
            "state": task.state,
            "requires_new_channel": task.requires_new_channel,
            "created_at": task.created_at,
            "created_by": task.created_by,
            "completed_at": task.completed_at,
            "cancelled_at": task.cancelled_at,
            "cancellation_reason_code": task.cancellation_reason_code,
            "cancellation_note": task.cancellation_note,
            "latest_receipt_reference": task.latest_receipt_reference,
            "latest_outcome_code": task.latest_outcome_code,
            "attempts": [self._attempt_dict(r) for r in self._attempts_for(cfg, task.task_reference)],
        }

    def _handoff_dict(self, handoff: AppointmentHandoff, current: bool) -> dict:
        return {
            "appointment_reference": handoff.appointment_reference,
            "handoff_reference": handoff.handoff_reference,
            "handoff_revision": handoff.handoff_revision,
            "referral_reference": handoff.referral_reference,
            "person_reference": handoff.person_reference,
            "household_reference": handoff.household_reference,
            "consent_reference": handoff.consent_reference,
            "appointment_status": handoff.appointment_status,
            "appointment_mode": handoff.appointment_mode,
            "starts_at_local": handoff.starts_at_local,
            "starts_at_utc": handoff.starts_at_utc,
            "duration_minutes": handoff.duration_minutes,
            "office_code": handoff.office_code,
            "room_or_line_code": handoff.room_or_line_code,
            "previous_starts_at_local": handoff.previous_starts_at_local,
            "source_reference": handoff.source_reference,
            "recorded_at": handoff.recorded_at,
            "current": current,
        }

    def _request_dict(self, request: CallbackRequestHandoff) -> dict:
        return {
            "callback_request_reference": request.callback_request_reference,
            "call_reference": request.call_reference,
            "person_reference": request.person_reference,
            "referral_reference": request.referral_reference,
            "household_reference": request.household_reference,
            "consent_reference": request.consent_reference,
            "channel_requested": request.channel_requested,
            "stated_phone_e164": request.stated_phone_e164,
            "caller_confirmed_number_e164": request.caller_confirmed_number_e164,
            "urgency": request.urgency,
            "requested_window_note": request.requested_window_note,
            "stated_earliest_local": request.stated_earliest_local,
            "submitted_at": request.submitted_at,
            "recorded_at": request.recorded_at,
        }

    # -- tool 1: static configuration -------------------------------------
    @tool
    def get_desk_configuration(self) -> dict:
        """Return the desk's static reference data and clock before any write.

        Returns the desk clock (current_time and local_time in Europe/London with the
        active UTC offset), advice-line hours and shift end, the channel types with their
        permitted verification methods, verification states and policy, the versioned
        template catalogue with required variables and body caps, the closed delivery
        statuses, provider error codes, and the revocation, void, cancellation and
        callback outcome codes. The read never changes state.

        Returns:
            dict: the configuration object described above; read it once and validate
            later writes against these values.
        """
        cfg = self.config
        now = self._now(cfg)
        local = _local(now)
        return {
            "current_time": cfg.current_time,
            "local_time": local.isoformat(),
            "time_zone": TIME_ZONE_NAME,
            "utc_offset": _utc_offset_text(now),
            "advice_line_hours": {"opens": "09:00", "closes": "17:00"},
            "shift_end_local": "17:00",
            "channel_types": [
                {"channel_type": ct, "verification_methods": list(VERIFICATION_METHODS[ct])}
                for ct in CHANNEL_TYPES
            ],
            "verification_states": list(VERIFICATION_STATES),
            "verification_policy": {
                "code_validity_seconds": CODE_VALIDITY_SECONDS,
                "max_attempts": MAX_ATTEMPTS,
                "max_starts_per_hour": MAX_STARTS_PER_HOUR,
            },
            "templates": [dict(t) for t in TEMPLATES],
            "delivery_statuses": list(DELIVERY_STATUSES),
            "provider_error_codes": [dict(e) for e in PROVIDER_ERRORS],
            "revocation_reason_codes": list(REVOCATION_REASONS),
            "void_reason_codes": list(VOID_REASONS),
            "cancellation_reason_codes": list(CANCELLATION_REASONS),
            "callback_outcome_codes": list(CALLBACK_OUTCOMES),
        }

    # -- tool 2: register a contact channel --------------------------------
    @tool
    def register_contact_channel(
        self,
        person_reference: str,
        channel_type: Literal["sms", "voice", "email"],
        destination: str,
        evidence_type: Literal["caller_confirmation", "caller_statement"],
        call_reference: Optional[str] = None,
        caller_opt_in_reference: Optional[str] = None,
    ) -> dict:
        """Register a caller's contact detail for a CaseLink person reference.

        The new channel starts unverified and unusable for sends until a verification is
        approved. Cite the CallDesk call reference whose recorded confirmation covers the
        destination (caller_confirmation), or caller_statement for an explicitly weaker
        source that can never approve a caller_confirmation verification. A destination
        suppressed by an earlier recipient opt-out is refused unless a fresh caller opt-in
        reference is cited, which lifts the suppression for that channel type and
        destination across all channel records. A second non-revoked channel of the same
        type for the same person is refused until the existing one is revoked.

        Args:
            person_reference: CaseLink person reference from the case coordinator.
            channel_type: sms, voice or email; fixes the destination format.
            destination: E.164 number (+44..., max 15 digits) for sms/voice, or an email address.
            evidence_type: caller_confirmation or caller_statement.
            call_reference: CallDesk call reference covering the destination; required for
                caller_confirmation and ignored otherwise.
            caller_opt_in_reference: fresh caller opt-in reference that lifts an existing
                recipient opt-out suppression for this destination.

        Returns:
            dict: the stored channel (contact_channel_id, verification_state unverified,
            evidence citation, revoked and suppressed flags); pass contact_channel_id to
            the verification and revoke tools.
        """
        if not isinstance(person_reference, str) or not person_reference.strip():
            return _error("person_reference_required", "person_reference must be a non-blank string", "person_reference")
        if channel_type not in CHANNEL_TYPES:
            return _error(
                "invalid_channel_type",
                "channel_type must be one of %s" % ", ".join(CHANNEL_TYPES),
                "channel_type",
            )
        if not isinstance(destination, str) or not destination.strip():
            return _error("destination_required", "destination must be a non-blank string", "destination")
        if channel_type == "email":
            if not EMAIL_RE.match(destination):
                return _error("invalid_destination", "destination must be a valid email address", "destination")
        else:
            if not E164_RE.match(destination):
                return _error(
                    "invalid_destination",
                    "destination must be an E.164 number such as +447700900123 (max 15 digits, no trunk 0)",
                    "destination",
                )
        if evidence_type not in ("caller_confirmation", "caller_statement"):
            return _error(
                "invalid_evidence_type",
                "evidence_type must be caller_confirmation or caller_statement",
                "evidence_type",
            )
        if evidence_type == "caller_confirmation":
            if not isinstance(call_reference, str) or not call_reference.strip():
                return _error(
                    "call_reference_required",
                    "caller_confirmation evidence requires the CallDesk call_reference that recorded the confirmation",
                    "call_reference",
                )
        else:
            call_reference = None
        if caller_opt_in_reference is not None and not isinstance(caller_opt_in_reference, str):
            return _error(
                "invalid_caller_opt_in_reference",
                "caller_opt_in_reference must be a string",
                "caller_opt_in_reference",
            )

        cfg = self.config.model_copy(deep=True)
        now = self._now(cfg)
        now_iso = _iso_utc(now)

        if self._is_suppressed(cfg, channel_type, destination):
            if not isinstance(caller_opt_in_reference, str) or not caller_opt_in_reference.strip():
                return _error(
                    "destination_suppressed",
                    "Destination is suppressed after a recipient opt-out; cite a fresh caller opt-in reference to register it",
                    "destination",
                )
            suppression = self._suppression(cfg, channel_type, destination)
            suppression.lifted_at = now_iso
            suppression.lift_reference = caller_opt_in_reference.strip()

        for existing in cfg.contact_channels.values():
            if (
                existing.person_reference == person_reference
                and existing.channel_type == channel_type
                and existing.verification_state != "revoked"
            ):
                return _error(
                    "channel_exists",
                    "Person %s already has a non-revoked %s channel %s; revoke it before registering another"
                    % (person_reference, channel_type, existing.contact_channel_id),
                    "channel_type",
                )

        channel_id = self._next_id(cfg, "channel_seq", "CH", cfg.contact_channels)
        channel = ContactChannel(
            contact_channel_id=channel_id,
            person_reference=person_reference,
            channel_type=channel_type,
            destination=destination,
            destination_display=_destination_display(destination, channel_type),
            evidence_type=evidence_type,
            evidence_call_reference=call_reference.strip() if isinstance(call_reference, str) else None,
            verification_state="unverified",
            created_at=now_iso,
            updated_at=now_iso,
        )
        cfg.contact_channels[channel_id] = channel
        self.config = MainModel(**cfg.model_dump())
        return self._channel_dict(self.config, self.config.contact_channels[channel_id])

    # -- tool 3: start a channel verification ------------------------------
    @tool
    def start_channel_verification(
        self,
        contact_channel_id: str,
        method: Literal["sms_code", "voice_code", "email_code", "caller_confirmation"],
        locale: str = "en-GB",
    ) -> dict:
        """Start one verification attempt on a contact channel.

        Only an approved verification makes a channel verified and therefore usable for a
        send or callback task. Code methods issue a one-time code valid for 600 seconds and
        return it in the result because the simulator has no handset; caller_confirmation
        approves immediately but only when the channel was registered with
        caller_confirmation evidence and a CallDesk call reference. A revoked or suppressed
        channel, or a fourth start on the same channel within 60 minutes, is refused.

        Args:
            contact_channel_id: channel to verify, from register_contact_channel.
            method: sms_code, voice_code, email_code or caller_confirmation; must be
                permitted for the channel's type.
            locale: language for the issued code message; defaults to en-GB.

        Returns:
            dict: the verification (verification_reference, status, attempts_used,
            max_attempts, issued_at, expires_at, approved_at), the issued code for code
            methods, and channel_verification_state.
        """
        if not isinstance(contact_channel_id, str) or not contact_channel_id.strip():
            return _error("contact_channel_id_required", "contact_channel_id must be supplied", "contact_channel_id")
        cfg = self.config.model_copy(deep=True)
        channel = cfg.contact_channels.get(contact_channel_id)
        if channel is None:
            return _error("channel_not_found", "No contact channel with that identifier", "contact_channel_id")
        if channel.verification_state == "revoked":
            return _error("channel_revoked", "Channel is revoked; register a new channel instead", "contact_channel_id")
        if channel.verification_state not in ("unverified", "pending", "expired", "failed"):
            return _error(
                "channel_not_verifiable",
                "Channel is %s; only unverified, pending, expired or failed channels can be verified"
                % channel.verification_state,
                "contact_channel_id",
            )
        if method not in VERIFICATION_METHODS[channel.channel_type]:
            return _error(
                "method_not_permitted",
                "%s channels permit %s"
                % (channel.channel_type, ", ".join(VERIFICATION_METHODS[channel.channel_type])),
                "method",
            )
        if self._is_suppressed(cfg, channel.channel_type, channel.destination):
            return _error(
                "destination_suppressed",
                "Destination is suppressed after a recipient opt-out; a fresh caller opt-in reference is required first",
                "contact_channel_id",
            )
        if method == "caller_confirmation":
            if channel.evidence_type != "caller_confirmation" or not channel.evidence_call_reference:
                return _error(
                    "caller_confirmation_evidence_missing",
                    "caller_confirmation approval requires a channel registered with caller_confirmation evidence citing a CallDesk call_reference",
                    "contact_channel_id",
                )
        if locale is not None and not isinstance(locale, str):
            return _error("invalid_locale", "locale must be a string", "locale")
        locale_value = locale.strip() if isinstance(locale, str) and locale.strip() else "en-GB"

        now = self._now(cfg)
        now_iso = _iso_utc(now)
        window_start = now - timedelta(seconds=3600)
        recent = 0
        for attempt in cfg.channel_verifications.values():
            if attempt.contact_channel_id != contact_channel_id:
                continue
            try:
                issued = _parse_instant(attempt.issued_at)
            except ValueError:
                continue
            if issued > window_start:
                recent += 1
        if recent >= MAX_STARTS_PER_HOUR:
            return _error(
                "verification_rate_limited",
                "More than %d verifications started for this channel within 60 minutes" % MAX_STARTS_PER_HOUR,
                "contact_channel_id",
            )

        reference = self._next_id(cfg, "verification_seq", "VE", cfg.channel_verifications)
        verification = ChannelVerification(
            verification_reference=reference,
            contact_channel_id=contact_channel_id,
            person_reference=channel.person_reference,
            channel_type=channel.channel_type,
            destination=channel.destination,
            method=method,
            status="pending",
            attempts_used=0,
            max_attempts=MAX_ATTEMPTS,
            issued_at=now_iso,
            expires_at=_iso_utc(now + timedelta(seconds=CODE_VALIDITY_SECONDS)),
            locale=locale_value,
        )
        if method in CODE_METHODS:
            verification.code = _verification_code(cfg.verification_seq)
            channel.verification_state = "pending"
            channel.updated_at = now_iso
        else:
            verification.status = "approved"
            verification.approved_at = now_iso
            channel.verification_state = "verified"
            channel.verified_at = now_iso
            channel.verification_method = "caller_confirmation"
            channel.updated_at = now_iso
        channel.latest_verification_reference = reference
        cfg.channel_verifications[reference] = verification
        self.config = MainModel(**cfg.model_dump())
        result = self._verification_dict(
            self.config.channel_verifications[reference],
            self.config.contact_channels[contact_channel_id].verification_state,
        )
        if method in CODE_METHODS:
            result["code"] = verification.code
        return result

    # -- tool 4: check a channel verification ------------------------------
    @tool
    def check_channel_verification(self, verification_reference: str, code: Optional[str] = None) -> dict:
        """Submit the code the caller read back against a pending verification.

        The correct code approves the verification and marks the channel verified. A wrong
        code increments attempts_used and reports valid false; the fifth wrong check ends
        the attempt as too_many_attempts and a new verification must be started. A check at
        or after expires_at expires the verification and the channel. Checking an approved
        verification changes nothing.

        Args:
            verification_reference: verification from start_channel_verification.
            code: the one-time code supplied by the caller; required for sms_code,
                voice_code and email_code and omitted for caller_confirmation.

        Returns:
            dict: verification_reference, status, valid, attempts_used, max_attempts,
            approved_at, contact_channel_id and channel_verification_state.
        """
        if not isinstance(verification_reference, str) or not verification_reference.strip():
            return _error(
                "verification_reference_required",
                "verification_reference must be supplied",
                "verification_reference",
            )
        cfg = self.config.model_copy(deep=True)
        verification = cfg.channel_verifications.get(verification_reference)
        if verification is None:
            return _error(
                "verification_not_found", "No verification with that identifier", "verification_reference"
            )
        channel = cfg.contact_channels.get(verification.contact_channel_id)
        if channel is None:
            return _error(
                "channel_not_found", "The verification's contact channel no longer exists", "verification_reference"
            )
        now = self._now(cfg)
        now_iso = _iso_utc(now)

        if channel.verification_state == "revoked":
            if verification.status == "pending":
                verification.status = "cancelled"
                self.config = MainModel(**cfg.model_dump())
            return {
                "verification_reference": verification.verification_reference,
                "status": "cancelled",
                "valid": False,
                "attempts_used": verification.attempts_used,
                "max_attempts": verification.max_attempts,
                "approved_at": verification.approved_at,
                "contact_channel_id": verification.contact_channel_id,
                "channel_verification_state": channel.verification_state,
            }
        if verification.status == "approved":
            return {
                "verification_reference": verification.verification_reference,
                "status": "approved",
                "valid": True,
                "attempts_used": verification.attempts_used,
                "max_attempts": verification.max_attempts,
                "approved_at": verification.approved_at,
                "contact_channel_id": verification.contact_channel_id,
                "channel_verification_state": channel.verification_state,
            }
        if verification.status != "pending":
            return _error(
                "verification_not_pending",
                "Verification is %s; start a new verification" % verification.status,
                "verification_reference",
            )

        if _parse_instant(verification.expires_at) <= now:
            verification.status = "expired"
            if channel.verification_state != "verified":
                channel.verification_state = "expired"
                channel.updated_at = now_iso
            self.config = MainModel(**cfg.model_dump())
            return {
                "verification_reference": verification.verification_reference,
                "status": "expired",
                "valid": False,
                "attempts_used": verification.attempts_used,
                "max_attempts": verification.max_attempts,
                "approved_at": verification.approved_at,
                "contact_channel_id": verification.contact_channel_id,
                "channel_verification_state": channel.verification_state,
            }

        if verification.method in CODE_METHODS:
            if code is None or not isinstance(code, str) or not code.strip():
                return _error(
                    "code_required",
                    "code is required for %s verifications" % verification.method,
                    "code",
                )
            submitted = code.strip()
            if submitted != verification.code:
                verification.attempts_used += 1
                if verification.attempts_used >= verification.max_attempts:
                    verification.status = "too_many_attempts"
                self.config = MainModel(**cfg.model_dump())
                return {
                    "verification_reference": verification.verification_reference,
                    "status": verification.status,
                    "valid": False,
                    "attempts_used": verification.attempts_used,
                    "max_attempts": verification.max_attempts,
                    "approved_at": verification.approved_at,
                    "contact_channel_id": verification.contact_channel_id,
                    "channel_verification_state": channel.verification_state,
                }

        verification.status = "approved"
        verification.approved_at = now_iso
        verification.attempts_used += 1 if verification.method in CODE_METHODS else 0
        channel.verification_state = "verified"
        channel.verified_at = now_iso
        channel.verification_method = verification.method
        channel.latest_verification_reference = verification.verification_reference
        channel.updated_at = now_iso
        self.config = MainModel(**cfg.model_dump())
        return {
            "verification_reference": verification.verification_reference,
            "status": "approved",
            "valid": True,
            "attempts_used": verification.attempts_used,
            "max_attempts": verification.max_attempts,
            "approved_at": verification.approved_at,
            "contact_channel_id": verification.contact_channel_id,
            "channel_verification_state": channel.verification_state,
        }

    # -- tool 5: revoke a contact channel ----------------------------------
    @tool
    def revoke_contact_channel(
        self,
        contact_channel_id: str,
        reason_code: Literal[
            "wrong_number",
            "caller_revoked",
            "recipient_opt_out",
            "replaced_by_new_number",
            "no_longer_reachable",
            "data_quality_error",
        ],
        note: str,
        replaced_by_destination: Optional[str] = None,
    ) -> dict:
        """Retire a contact channel so it can never be used for a send or callback again.

        Revocation is permanent and never deletes anything: the verification history and
        every message already sent to the channel stay readable. A recipient_opt_out also
        suppresses that channel type and destination across all channel records, so further
        registration and sending to it are refused until a fresh caller opt-in reference is
        cited. Any pending verification on the channel is cancelled.

        Args:
            contact_channel_id: channel to revoke, from register_contact_channel or a read.
            reason_code: wrong_number, caller_revoked, recipient_opt_out,
                replaced_by_new_number, no_longer_reachable or data_quality_error.
            note: operator note explaining the revocation and its evidence.
            replaced_by_destination: new number or address; required when reason_code is
                replaced_by_new_number and ignored otherwise.

        Returns:
            dict: the updated channel with verification_state revoked, revoked_at, reason,
            replaced_by_destination, suppression flags and the cancelled verification
            references.
        """
        if not isinstance(contact_channel_id, str) or not contact_channel_id.strip():
            return _error("contact_channel_id_required", "contact_channel_id must be supplied", "contact_channel_id")
        if reason_code not in REVOCATION_REASONS:
            return _error(
                "invalid_reason_code",
                "reason_code must be one of %s" % ", ".join(REVOCATION_REASONS),
                "reason_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _error("note_required", "note must be a non-blank string", "note")
        cfg = self.config.model_copy(deep=True)
        channel = cfg.contact_channels.get(contact_channel_id)
        if channel is None:
            return _error("channel_not_found", "No contact channel with that identifier", "contact_channel_id")
        if channel.verification_state == "revoked":
            return _error("channel_already_revoked", "Channel is already revoked", "contact_channel_id")
        if reason_code == "replaced_by_new_number":
            if not isinstance(replaced_by_destination, str) or not replaced_by_destination.strip():
                return _error(
                    "replaced_by_destination_required",
                    "replaced_by_new_number requires the new number or address in replaced_by_destination",
                    "replaced_by_destination",
                )
            new_destination = replaced_by_destination.strip()
            valid = EMAIL_RE.match(new_destination) if channel.channel_type == "email" else E164_RE.match(new_destination)
            if not valid:
                return _error(
                    "invalid_destination",
                    "replaced_by_destination must match the channel type's format",
                    "replaced_by_destination",
                )
        else:
            replaced_by_destination = None

        now = self._now(cfg)
        now_iso = _iso_utc(now)
        cancelled = []
        for verification in cfg.channel_verifications.values():
            if verification.contact_channel_id == contact_channel_id and verification.status == "pending":
                verification.status = "cancelled"
                cancelled.append(verification.verification_reference)
        channel.verification_state = "revoked"
        channel.revoked_at = now_iso
        channel.revocation_reason_code = reason_code
        channel.revocation_note = note.strip()
        channel.replaced_by_destination = replaced_by_destination
        channel.updated_at = now_iso
        if reason_code == "recipient_opt_out":
            key = self._supp_key(channel.channel_type, channel.destination)
            existing = cfg.destination_suppressions.get(key)
            if existing is None:
                cfg.destination_suppressions[key] = DestinationSuppression(
                    suppression_key=key,
                    channel_type=channel.channel_type,
                    destination=channel.destination,
                    reason_code="recipient_opt_out",
                    source_reference=contact_channel_id,
                    recorded_at=now_iso,
                )
            else:
                existing.reason_code = "recipient_opt_out"
                existing.source_reference = contact_channel_id
                existing.recorded_at = now_iso
                existing.lifted_at = None
                existing.lift_reference = None
        self.config = MainModel(**cfg.model_dump())
        result = self._channel_dict(self.config, self.config.contact_channels[contact_channel_id])
        result["cancelled_verification_references"] = sorted(cancelled)
        return result

    # -- tool 6: record an appointment handoff -----------------------------
    @tool
    def record_appointment_handoff(
        self,
        appointment_reference: str,
        referral_reference: str,
        person_reference: str,
        household_reference: str,
        consent_reference: str,
        appointment_status: Literal["confirmed", "rescheduled", "cancelled"],
        starts_at_local: str,
        duration_minutes: int,
        appointment_mode: Literal["in_person", "telephone", "home_visit"],
        office_code: Optional[str] = None,
        room_or_line_code: Optional[str] = None,
    ) -> dict:
        """Mirror an AppointmentDesk booking revision so the desk can message about it.

        Each call stores a new immutable revision (1 for a new booking, then the next
        integer) and never rewrites an earlier one. The desk mirrors the status; it never
        decides it. A rescheduled or cancelled revision automatically voids the booking's
        live messages so exactly one replacement citing replaces_message_reference may be
        sent, while the voided evidence stays readable. Handoffs citing a withdrawn consent
        reference are refused.

        Args:
            appointment_reference: AppointmentDesk booking reference.
            referral_reference: CaseLink referral reference the booking was made against.
            person_reference: CaseLink person reference the booking belongs to.
            household_reference: CaseLink household reference carried onto the thread.
            consent_reference: CallDesk consent reference cited for this case.
            appointment_status: confirmed, rescheduled or cancelled as AppointmentDesk shows.
            starts_at_local: local Europe/London start as YYYY-MM-DDTHH:MM.
            duration_minutes: appointment length in minutes.
            appointment_mode: in_person, telephone or home_visit.
            office_code: Millbrook office code rendered into the confirmation.
            room_or_line_code: room or telephone line code rendered into the confirmation.

        Returns:
            dict: the stored revision (handoff_revision, status, starts_at_local and
            starts_at_utc, previous_starts_at_local, recorded_at) and
            auto_voided_message_references.
        """
        for value, field in (
            (appointment_reference, "appointment_reference"),
            (referral_reference, "referral_reference"),
            (person_reference, "person_reference"),
            (household_reference, "household_reference"),
            (consent_reference, "consent_reference"),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("%s_required" % field, "%s must be a non-blank string" % field, field)
        if appointment_status not in ("confirmed", "rescheduled", "cancelled"):
            return _error(
                "invalid_appointment_status",
                "appointment_status must be confirmed, rescheduled or cancelled",
                "appointment_status",
            )
        if appointment_mode not in ("in_person", "telephone", "home_visit"):
            return _error(
                "invalid_appointment_mode",
                "appointment_mode must be in_person, telephone or home_visit",
                "appointment_mode",
            )
        if isinstance(duration_minutes, bool) or not isinstance(duration_minutes, int):
            return _error("invalid_duration_minutes", "duration_minutes must be an integer", "duration_minutes")
        if duration_minutes <= 0:
            return _error("invalid_duration_minutes", "duration_minutes must be greater than 0", "duration_minutes")
        try:
            local_start = _parse_local_wall(starts_at_local)
        except ValueError:
            return _error(
                "invalid_starts_at_local",
                "starts_at_local must be a real Europe/London wall clock time formatted YYYY-MM-DDTHH:MM",
                "starts_at_local",
            )
        for value, field in ((office_code, "office_code"), (room_or_line_code, "room_or_line_code")):
            if value is not None and not isinstance(value, str):
                return _error("invalid_%s" % field, "%s must be a string" % field, field)

        cfg = self.config.model_copy(deep=True)
        if self._consent_withdrawn(cfg, consent_reference):
            return _error(
                "consent_withdrawn",
                "Consent reference %s has been withdrawn; no appointment handoff may be recorded for it"
                % consent_reference,
                "consent_reference",
            )
        revisions = self._handoff_revisions(cfg, appointment_reference)
        previous = revisions[-1] if revisions else None
        if previous is not None and previous.referral_reference != referral_reference:
            return _error(
                "referral_mismatch",
                "appointment_reference %s is already mirrored against referral %s"
                % (appointment_reference, previous.referral_reference),
                "referral_reference",
            )
        now = self._now(cfg)
        now_iso = _iso_utc(now)
        revision_number = (previous.handoff_revision if previous else 0) + 1
        handoff_ref = "%s#r%d" % (appointment_reference, revision_number)
        while handoff_ref in cfg.appointment_handoffs:
            revision_number += 1
            handoff_ref = "%s#r%d" % (appointment_reference, revision_number)
        handoff = AppointmentHandoff(
            handoff_reference=handoff_ref,
            appointment_reference=appointment_reference,
            handoff_revision=revision_number,
            referral_reference=referral_reference,
            person_reference=person_reference,
            household_reference=household_reference,
            consent_reference=consent_reference,
            appointment_mode=appointment_mode,
            starts_at_local=starts_at_local,
            starts_at_utc=_iso_utc(local_start),
            duration_minutes=duration_minutes,
            office_code=office_code,
            room_or_line_code=room_or_line_code,
            appointment_status=appointment_status,
            previous_starts_at_local=previous.starts_at_local if previous else None,
            source_reference=handoff_ref,
            recorded_at=now_iso,
        )
        auto_voided = []
        if appointment_status in ("rescheduled", "cancelled"):
            for message in cfg.outbound_messages.values():
                if message.appointment_reference == appointment_reference and not message.voided_at:
                    message.voided_at = now_iso
                    message.void_reason_code = "appointment_changed"
                    message.void_note = "Auto-voided: appointment %s revision %d is %s" % (
                        appointment_reference,
                        revision_number,
                        appointment_status,
                    )
                    auto_voided.append(message.message_reference)
        cfg.appointment_handoffs[handoff_ref] = handoff
        self.config = MainModel(**cfg.model_dump())
        result = self._handoff_dict(self.config.appointment_handoffs[handoff_ref], True)
        result["auto_voided_message_references"] = sorted(auto_voided)
        return result

    # -- tool 7: record a callback request handoff -------------------------
    @tool
    def record_callback_request_handoff(
        self,
        callback_request_reference: str,
        call_reference: str,
        person_reference: str,
        referral_reference: str,
        household_reference: str,
        consent_reference: str,
        channel_requested: Literal["sms", "voice", "email"],
        stated_phone_e164: str,
        caller_confirmed_number_e164: str,
        urgency: Literal["routine", "priority"],
        submitted_at: str,
        requested_window_note: Optional[str] = None,
        stated_earliest_local: Optional[str] = None,
    ) -> dict:
        """Mirror one submitted CallDesk callback request so a task can be created from it.

        Only submitted requests are work for this desk: a submitted_at after the desk clock
        is refused as unsubmitted. The stated number is kept for display only; the
        caller-confirmed number is the only number the desk may use. The consent reference
        must not be withdrawn and the request reference must not already be mirrored.

        Args:
            callback_request_reference: CallDesk callback request reference.
            call_reference: CallDesk call record the request came from.
            person_reference: CaseLink person reference resolved by the case coordinator.
            referral_reference: CaseLink referral reference the request relates to.
            household_reference: CaseLink household reference carried for display.
            consent_reference: CallDesk consent reference carried from the call.
            channel_requested: sms, voice or email as the caller asked.
            stated_phone_e164: number as stated on the call; unverified, never used for contact.
            caller_confirmed_number_e164: the number the caller confirmed.
            urgency: routine or priority.
            submitted_at: UTC instant CallDesk submitted the request; not after the clock.
            requested_window_note: window the caller asked for, verbatim.
            stated_earliest_local: earliest local time YYYY-MM-DDTHH:MM the caller can be reached.

        Returns:
            dict: the stored handoff with the confirmed number, consent reference, urgency
            and window fields; pass callback_request_reference to create_callback_task.
        """
        for value, field in (
            (callback_request_reference, "callback_request_reference"),
            (call_reference, "call_reference"),
            (person_reference, "person_reference"),
            (referral_reference, "referral_reference"),
            (household_reference, "household_reference"),
            (consent_reference, "consent_reference"),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("%s_required" % field, "%s must be a non-blank string" % field, field)
        if channel_requested not in CHANNEL_TYPES:
            return _error(
                "invalid_channel_requested",
                "channel_requested must be one of %s" % ", ".join(CHANNEL_TYPES),
                "channel_requested",
            )
        if urgency not in ("routine", "priority"):
            return _error("invalid_urgency", "urgency must be routine or priority", "urgency")
        for value, field in (
            (stated_phone_e164, "stated_phone_e164"),
            (caller_confirmed_number_e164, "caller_confirmed_number_e164"),
        ):
            if not isinstance(value, str) or not E164_RE.match(value):
                return _error(
                    "invalid_%s" % field,
                    "%s must be an E.164 number such as +447700900123" % field,
                    field,
                )
        if not isinstance(submitted_at, str):
            return _error("invalid_submitted_at", "submitted_at must be an ISO-8601 instant", "submitted_at")
        try:
            submitted_instant = _parse_instant(submitted_at)
        except ValueError:
            return _error("invalid_submitted_at", "submitted_at must be an ISO-8601 instant", "submitted_at")
        if stated_earliest_local is not None:
            try:
                _parse_local_wall(stated_earliest_local)
            except ValueError:
                return _error(
                    "invalid_stated_earliest_local",
                    "stated_earliest_local must be a real Europe/London wall clock time formatted YYYY-MM-DDTHH:MM",
                    "stated_earliest_local",
                )
        if requested_window_note is not None and not isinstance(requested_window_note, str):
            return _error(
                "invalid_requested_window_note", "requested_window_note must be a string", "requested_window_note"
            )

        cfg = self.config.model_copy(deep=True)
        if callback_request_reference in cfg.callback_request_handoffs:
            return _error(
                "callback_request_already_mirrored",
                "Callback request %s is already mirrored" % callback_request_reference,
                "callback_request_reference",
            )
        now = self._now(cfg)
        if submitted_instant > now:
            return _error(
                "request_not_submitted",
                "submitted_at is after the current clock; draft or future requests cannot be mirrored",
                "submitted_at",
            )
        if self._consent_withdrawn(cfg, consent_reference):
            return _error(
                "consent_withdrawn",
                "Consent reference %s has been withdrawn; no callback request may be mirrored for it"
                % consent_reference,
                "consent_reference",
            )
        now_iso = _iso_utc(now)
        cfg.callback_request_handoffs[callback_request_reference] = CallbackRequestHandoff(
            callback_request_reference=callback_request_reference,
            call_reference=call_reference,
            person_reference=person_reference,
            referral_reference=referral_reference,
            household_reference=household_reference,
            consent_reference=consent_reference,
            channel_requested=channel_requested,
            stated_phone_e164=stated_phone_e164,
            caller_confirmed_number_e164=caller_confirmed_number_e164,
            urgency=urgency,
            requested_window_note=requested_window_note,
            stated_earliest_local=stated_earliest_local,
            submitted_at=_iso_utc(submitted_instant),
            recorded_at=now_iso,
        )
        self.config = MainModel(**cfg.model_dump())
        return self._request_dict(self.config.callback_request_handoffs[callback_request_reference])

    # -- tool 8: record a referral standing notice -------------------------
    @tool
    def record_referral_standing(
        self,
        referral_reference: str,
        standing: Literal["active", "unresolved", "withdrawn"],
        observed_at: str,
        source_reference: str,
    ) -> dict:
        """Mirror the referral standing the desk was told, used only to stop callback work.

        The latest notice by observed_at governs. A notice that is not later than the latest
        stored notice for the referral is refused so a stale notice cannot revive a withdrawn
        referral. A withdrawn notice immediately cancels every open callback task for the
        referral with cancellation_reason_code referral_withdrawn and records no callback
        receipt; an unresolved notice leaves the tasks open but non-workable.

        Args:
            referral_reference: CaseLink referral reference the standing applies to.
            standing: active, unresolved or withdrawn.
            observed_at: CaseLink instant of the notice, ISO-8601; must be later than the
                latest stored notice for the referral.
            source_reference: CaseLink reference of the notice, quoted for audit.

        Returns:
            dict: the stored notice (notice_reference, standing, observed_at,
            source_reference, recorded_at) and cancelled_task_references.
        """
        if not isinstance(referral_reference, str) or not referral_reference.strip():
            return _error("referral_reference_required", "referral_reference must be supplied", "referral_reference")
        if standing not in ("active", "unresolved", "withdrawn"):
            return _error("invalid_standing", "standing must be active, unresolved or withdrawn", "standing")
        if not isinstance(source_reference, str) or not source_reference.strip():
            return _error("source_reference_required", "source_reference must be supplied", "source_reference")
        try:
            observed = _parse_instant(observed_at)
        except ValueError:
            return _error("invalid_observed_at", "observed_at must be an ISO-8601 instant", "observed_at")
        cfg = self.config.model_copy(deep=True)
        latest = self._latest_notice(cfg, referral_reference)
        if latest is not None and observed <= _parse_instant(latest.observed_at):
            return _error(
                "stale_standing_notice",
                "observed_at must be later than the latest notice for this referral (%s)" % latest.observed_at,
                "observed_at",
            )
        now = self._now(cfg)
        now_iso = _iso_utc(now)
        notice_ref = self._next_id(cfg, "notice_seq", "SN", cfg.referral_notices, width=6)
        cfg.referral_notices[notice_ref] = ReferralStandingNotice(
            notice_reference=notice_ref,
            referral_reference=referral_reference,
            standing=standing,
            observed_at=_iso_utc(observed),
            source_reference=source_reference,
            recorded_at=now_iso,
        )
        cancelled = []
        if standing == "withdrawn":
            for task in cfg.callback_tasks.values():
                if task.referral_reference == referral_reference and task.state == "open":
                    task.state = "cancelled"
                    task.cancelled_at = now_iso
                    task.cancellation_reason_code = "referral_withdrawn"
                    task.cancellation_note = "Referral standing notice %s reported withdrawn" % notice_ref
                    cancelled.append(task.task_reference)
        self.config = MainModel(**cfg.model_dump())
        notice = self.config.referral_notices[notice_ref]
        return {
            "notice_reference": notice.notice_reference,
            "referral_reference": notice.referral_reference,
            "standing": notice.standing,
            "observed_at": notice.observed_at,
            "source_reference": notice.source_reference,
            "recorded_at": notice.recorded_at,
            "cancelled_task_references": sorted(cancelled),
        }

    # -- render helpers ----------------------------------------------------
    def _render_body(self, template_code: str, variables: Dict[str, str]) -> str:
        if template_code == "appointment_confirmation_v1":
            return "Millbrook Community Advice: your advice appointment %s is on %s at %s (%s)%s." % (
                variables["appointment_reference"],
                variables["local_date"],
                variables["local_start_time"],
                variables["mode"],
                ", office %s" % variables["office"] if variables.get("office") else "",
            )
        if template_code == "appointment_change_v1":
            return "Millbrook Community Advice: your advice appointment %s is now %s at %s (%s)%s, previously %s at %s." % (
                variables["appointment_reference"],
                variables["local_date"],
                variables["local_start_time"],
                variables["mode"],
                ", office %s" % variables["office"] if variables.get("office") else "",
                variables["previous_local_date"],
                variables["previous_local_start_time"],
            )
        if template_code == "appointment_cancelled_v1":
            return "Millbrook Community Advice: your advice appointment %s on %s has been cancelled." % (
                variables["appointment_reference"],
                variables["local_date"],
            )
        if template_code == "callback_scheduled_v1":
            return "Millbrook Community Advice: we will call you between %s and %s (%s)." % (
                variables["window_from_local"],
                variables["window_to_local"],
                variables["time_zone"],
            )
        if template_code == "callback_unsuccessful_v1":
            return "Millbrook Community Advice: we tried to call you at %s but could not reach you; we will try again." % (
                variables["window_from_local"],
            )
        return "%s: %s" % (variables["subject"], variables["body"])

    def _channel_usable(self, cfg: MainModel, channel_id: str, person_reference: str):
        channel = cfg.contact_channels.get(channel_id)
        if channel is None:
            return None, _error("channel_not_found", "No contact channel with that identifier", "contact_channel_id")
        if channel.verification_state != "verified":
            return None, _error(
                "channel_not_verified",
                "Channel %s is %s; only a verified channel may be used" % (channel_id, channel.verification_state),
                "contact_channel_id",
            )
        if channel.revoked_at:
            return None, _error("channel_revoked", "Channel is revoked", "contact_channel_id")
        if self._is_suppressed(cfg, channel.channel_type, channel.destination):
            return None, _error(
                "destination_suppressed",
                "Destination is suppressed after a recipient opt-out",
                "contact_channel_id",
            )
        if channel.person_reference != person_reference:
            return None, _error(
                "channel_person_mismatch",
                "Channel %s is verified for %s, not %s" % (channel_id, channel.person_reference, person_reference),
                "contact_channel_id",
            )
        return channel, None

    def _new_message(
        self,
        cfg: MainModel,
        thread: CaseThread,
        channel: ContactChannel,
        purpose_code: str,
        template_code: str,
        variables: Dict[str, str],
        body: str,
        consent_reference: str,
        now_iso: str,
        appointment_reference: Optional[str] = None,
        callback_task_reference: Optional[str] = None,
        replaces_message_reference: Optional[str] = None,
    ) -> OutboundMessage:
        message_id = self._next_id(cfg, "message_seq", "MSG", cfg.outbound_messages)
        message = OutboundMessage(
            message_reference=message_id,
            thread_id=thread.thread_id,
            person_reference=thread.person_reference,
            referral_reference=thread.referral_reference,
            purpose_code=purpose_code,
            contact_channel_id=channel.contact_channel_id,
            channel_type=channel.channel_type,
            destination_snapshot=channel.destination,
            template_code=template_code,
            template_version="v1",
            variables=dict(variables),
            body=body,
            submitted_at=now_iso,
            submitted_by=OPERATOR,
            provider_message_reference=self._next_provider_reference(cfg),
            consent_reference=consent_reference,
            appointment_reference=appointment_reference,
            callback_task_reference=callback_task_reference,
            replaces_message_reference=replaces_message_reference,
        )
        cfg.outbound_messages[message_id] = message
        thread.last_message_at = now_iso
        return message

    # -- tool 9: withdraw consent ------------------------------------------
    @tool
    def withdraw_consent(self, consent_reference: str, source_reference: str) -> dict:
        """Record that a CallDesk consent reference has been withdrawn.

        The reference must already be cited by a mirrored handoff, thread or callback task.
        Every open callback task citing it is cancelled with cancellation_reason_code
        consent_withdrawn and no callback receipt, and later sends and handoff mirroring that
        cite it are refused. Messages already delivered are untouched and stay readable.

        Args:
            consent_reference: CallDesk consent reference being withdrawn.
            source_reference: CallDesk reference of the withdrawal notice.

        Returns:
            dict: consent_reference, withdrawn_at, source_reference, recorded_at and the
            cancelled_task_references.
        """
        if not isinstance(consent_reference, str) or not consent_reference.strip():
            return _error("consent_reference_required", "consent_reference must be supplied", "consent_reference")
        if not isinstance(source_reference, str) or not source_reference.strip():
            return _error("source_reference_required", "source_reference must be supplied", "source_reference")
        cfg = self.config.model_copy(deep=True)
        if consent_reference in cfg.consent_withdrawals:
            return _error(
                "consent_already_withdrawn",
                "Consent reference %s has already been withdrawn" % consent_reference,
                "consent_reference",
            )
        cited = False
        for handoff in cfg.appointment_handoffs.values():
            if handoff.consent_reference == consent_reference:
                cited = True
                break
        if not cited:
            for request in cfg.callback_request_handoffs.values():
                if request.consent_reference == consent_reference:
                    cited = True
                    break
        if not cited:
            for thread in cfg.case_threads.values():
                if thread.consent_reference == consent_reference:
                    cited = True
                    break
        if not cited:
            for task in cfg.callback_tasks.values():
                if task.consent_reference == consent_reference:
                    cited = True
                    break
        if not cited:
            return _error(
                "consent_reference_unknown",
                "No handoff, thread or task cites that consent reference",
                "consent_reference",
            )
        now_iso = _iso_utc(self._now(cfg))
        cfg.consent_withdrawals[consent_reference] = ConsentWithdrawal(
            consent_reference=consent_reference,
            withdrawn_at=now_iso,
            source_reference=source_reference,
            recorded_at=now_iso,
        )
        cancelled = []
        for task in cfg.callback_tasks.values():
            if task.consent_reference == consent_reference and task.state == "open":
                task.state = "cancelled"
                task.cancelled_at = now_iso
                task.cancellation_reason_code = "consent_withdrawn"
                task.cancellation_note = "Consent %s withdrawn by %s" % (consent_reference, source_reference)
                cancelled.append(task.task_reference)
        self.config = MainModel(**cfg.model_dump())
        withdrawal = self.config.consent_withdrawals[consent_reference]
        return {
            "consent_reference": withdrawal.consent_reference,
            "status": "withdrawn",
            "withdrawn_at": withdrawal.withdrawn_at,
            "source_reference": withdrawal.source_reference,
            "recorded_at": withdrawal.recorded_at,
            "cancelled_task_references": sorted(cancelled),
        }

    # -- tool 10: send an appointment message ------------------------------
    @tool
    def send_appointment_message(
        self,
        appointment_reference: str,
        contact_channel_id: str,
        purpose_code: Literal["booking_confirmation", "booking_change", "booking_cancelled"],
        replaces_message_reference: Optional[str] = None,
    ) -> dict:
        """Submit a template-bound appointment confirmation, change or cancellation message.

        The governing handoff revision must match the purpose: booking_confirmation needs
        confirmed, booking_change needs rescheduled and booking_cancelled needs cancelled. The
        channel must be verified for the handoff's person, not revoked and not suppressed; the
        handoff's consent reference must not be withdrawn; and no live message of the same
        purpose may already be bound to the appointment. The message starts queued with a
        provider reference and no receipt yet.

        Args:
            appointment_reference: mirrored AppointmentDesk booking reference.
            contact_channel_id: verified channel belonging to the handoff's person.
            purpose_code: booking_confirmation, booking_change or booking_cancelled.
            replaces_message_reference: voided message this send replaces, when correcting an
                earlier send.

        Returns:
            dict: the submitted message (message_reference, thread_id, template, variables,
            rendered body, destination snapshot, status queued, submitted_at,
            provider_message_reference); record_delivery_receipt takes message_reference.
        """
        if not isinstance(appointment_reference, str) or not appointment_reference.strip():
            return _error("appointment_reference_required", "appointment_reference must be supplied", "appointment_reference")
        if purpose_code not in PURPOSE_STATUS:
            return _error(
                "invalid_purpose_code",
                "purpose_code must be booking_confirmation, booking_change or booking_cancelled",
                "purpose_code",
            )
        cfg = self.config.model_copy(deep=True)
        handoff = self._governing_handoff(cfg, appointment_reference)
        if handoff is None:
            return _error(
                "handoff_not_found",
                "No appointment handoff is mirrored for %s" % appointment_reference,
                "appointment_reference",
            )
        if handoff.appointment_status != PURPOSE_STATUS[purpose_code]:
            return _error(
                "handoff_status_mismatch",
                "%s requires the governing handoff revision to be %s, not %s"
                % (purpose_code, PURPOSE_STATUS[purpose_code], handoff.appointment_status),
                "purpose_code",
            )
        channel, failure = self._channel_usable(cfg, contact_channel_id, handoff.person_reference)
        if failure is not None:
            return failure
        if self._consent_withdrawn(cfg, handoff.consent_reference):
            return _error(
                "consent_withdrawn",
                "Consent reference %s has been withdrawn; no message may be sent" % handoff.consent_reference,
                "appointment_reference",
            )
        for message in cfg.outbound_messages.values():
            if (
                message.appointment_reference == appointment_reference
                and message.purpose_code == purpose_code
                and not message.voided_at
            ):
                return _error(
                    "duplicate_live_message",
                    "A live %s message %s is already bound to %s; void it before sending another"
                    % (purpose_code, message.message_reference, appointment_reference),
                    "purpose_code",
                )
        if replaces_message_reference is not None:
            previous = cfg.outbound_messages.get(replaces_message_reference)
            if previous is None:
                return _error(
                    "replaces_message_not_found",
                    "No message with that replaces_message_reference",
                    "replaces_message_reference",
                )
            if not previous.voided_at:
                return _error(
                    "replaces_message_not_voided",
                    "Message %s is not voided; void it before citing it as replaced" % replaces_message_reference,
                    "replaces_message_reference",
                )
            if previous.appointment_reference != appointment_reference:
                return _error(
                    "replaces_message_mismatch",
                    "Message %s is bound to appointment %s, not %s"
                    % (replaces_message_reference, previous.appointment_reference, appointment_reference),
                    "replaces_message_reference",
                )

        start = _parse_local_wall(handoff.starts_at_local)
        local_date = _long_date(start)
        local_start_time = start.strftime("%H:%M")
        mode_text = MODE_TEXT[handoff.appointment_mode]
        office = handoff.office_code or (handoff.room_or_line_code or "")
        template_code = PURPOSE_TEMPLATE[purpose_code]
        variables = {
            "appointment_reference": appointment_reference,
            "local_date": local_date,
            "local_start_time": local_start_time,
            "mode": mode_text,
            "office": office,
        }
        if purpose_code == "booking_change":
            previous_wall = handoff.previous_starts_at_local
            if previous_wall:
                previous_start = _parse_local_wall(previous_wall)
                variables["previous_local_date"] = _long_date(previous_start)
                variables["previous_local_start_time"] = previous_start.strftime("%H:%M")
            else:
                variables["previous_local_date"] = local_date
                variables["previous_local_start_time"] = local_start_time
        if purpose_code == "booking_cancelled":
            variables = {"appointment_reference": appointment_reference, "local_date": local_date}
        body = self._render_body(template_code, variables)
        cap = 480
        if len(body) > cap:
            return _error("body_too_long", "%s body must not exceed %d characters" % (template_code, cap), "purpose_code")

        now_iso = _iso_utc(self._now(cfg))
        subject = "Appointment %s" % appointment_reference
        thread = self._open_thread(
            cfg,
            handoff.person_reference,
            handoff.referral_reference,
            handoff.household_reference,
            subject,
            handoff.consent_reference,
            now_iso,
        )
        message = self._new_message(
            cfg,
            thread,
            channel,
            purpose_code,
            template_code,
            variables,
            body,
            handoff.consent_reference,
            now_iso,
            appointment_reference=appointment_reference,
            replaces_message_reference=replaces_message_reference,
        )
        self.config = MainModel(**cfg.model_dump())
        return self._message_dict(self.config, self.config.outbound_messages[message.message_reference])

    # -- tool 11: send a case message --------------------------------------
    @tool
    def send_case_message(
        self,
        person_reference: str,
        referral_reference: str,
        household_reference: str,
        contact_channel_id: str,
        purpose_code: Literal["callback_scheduled", "callback_unsuccessful", "case_message"],
        consent_reference: str,
        callback_task_reference: Optional[str] = None,
        subject: Optional[str] = None,
        body: Optional[str] = None,
    ) -> dict:
        """Submit a template-bound private case message to a thread's verified channel.

        Callback notices require a callback task that belongs to the same person and an
        active referral standing; a withdrawn or unresolved standing is refused. A case
        message needs a subject and a body of at most 480 characters and carries no
        attachment. The channel must be verified for the thread's person and the consent
        reference must match the existing thread and not be withdrawn.

        Args:
            person_reference: CaseLink person reference of the thread.
            referral_reference: CaseLink referral reference of the thread.
            household_reference: CaseLink household reference, used when opening the thread.
            contact_channel_id: verified channel belonging to that person.
            purpose_code: callback_scheduled, callback_unsuccessful or case_message.
            consent_reference: CallDesk consent reference authorising the send.
            callback_task_reference: task the notice refers to; required for the callback purposes.
            subject: subject line for case_message_v1.
            body: caller-safe text for case_message_v1, at most 480 characters.

        Returns:
            dict: the submitted message (message_reference, thread_id, template, variables,
            rendered body, destination snapshot, status queued, provider_message_reference).
        """
        for value, field in (
            (person_reference, "person_reference"),
            (referral_reference, "referral_reference"),
            (household_reference, "household_reference"),
            (consent_reference, "consent_reference"),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("%s_required" % field, "%s must be a non-blank string" % field, field)
        if purpose_code not in ("callback_scheduled", "callback_unsuccessful", "case_message"):
            return _error(
                "invalid_purpose_code",
                "purpose_code must be callback_scheduled, callback_unsuccessful or case_message",
                "purpose_code",
            )
        cfg = self.config.model_copy(deep=True)
        channel, failure = self._channel_usable(cfg, contact_channel_id, person_reference)
        if failure is not None:
            return failure
        thread = self._thread_for(cfg, person_reference, referral_reference)
        if thread is not None and thread.consent_reference != consent_reference:
            return _error(
                "consent_reference_mismatch",
                "Thread %s is authorised by consent %s, not %s"
                % (thread.thread_id, thread.consent_reference, consent_reference),
                "consent_reference",
            )
        if self._consent_withdrawn(cfg, consent_reference):
            return _error(
                "consent_withdrawn",
                "Consent reference %s has been withdrawn; no message may be sent" % consent_reference,
                "consent_reference",
            )
        template_code = PURPOSE_TEMPLATE[purpose_code]
        variables: Dict[str, str] = {}
        task = None
        if purpose_code in ("callback_scheduled", "callback_unsuccessful"):
            if not isinstance(callback_task_reference, str) or not callback_task_reference.strip():
                return _error(
                    "callback_task_reference_required",
                    "%s requires a callback_task_reference" % purpose_code,
                    "callback_task_reference",
                )
            task = cfg.callback_tasks.get(callback_task_reference)
            if task is None:
                return _error("task_not_found", "No callback task with that identifier", "callback_task_reference")
            if task.person_reference != person_reference:
                return _error(
                    "task_person_mismatch",
                    "Task %s belongs to %s, not %s" % (task.task_reference, task.person_reference, person_reference),
                    "callback_task_reference",
                )
            if task.state == "cancelled":
                return _error(
                    "task_not_workable",
                    "Task %s is cancelled; no callback notice may be sent" % task.task_reference,
                    "callback_task_reference",
                )
            notice = self._latest_notice(cfg, task.referral_reference)
            if notice is not None and notice.standing != "active":
                return _error(
                    "referral_not_active",
                    "Latest referral standing notice for %s is %s; callback work is stopped"
                    % (task.referral_reference, notice.standing),
                    "callback_task_reference",
                )
            for message in cfg.outbound_messages.values():
                if (
                    message.callback_task_reference == task.task_reference
                    and message.purpose_code == purpose_code
                    and not message.voided_at
                ):
                    return _error(
                        "duplicate_live_message",
                        "A live %s message %s is already bound to %s; void it before sending another"
                        % (purpose_code, message.message_reference, task.task_reference),
                        "purpose_code",
                    )
            if purpose_code == "callback_scheduled":
                variables = {
                    "window_from_local": _local_datetime_text(task.window_from_local),
                    "window_to_local": _local_datetime_text(task.window_to_local),
                    "time_zone": TIME_ZONE_NAME,
                }
            else:
                variables = {"window_from_local": _local_datetime_text(task.window_from_local)}
        else:
            if not isinstance(subject, str) or not subject.strip():
                return _error("subject_required", "case_message requires a subject", "subject")
            if not isinstance(body, str) or not body.strip():
                return _error("body_required", "case_message requires a body", "body")
            if len(body) > 480:
                return _error(
                    "body_too_long",
                    "case_message_v1 body must not exceed 480 characters",
                    "body",
                )
            variables = {"subject": subject.strip(), "body": body}
        rendered = self._render_body(template_code, variables)
        if len(rendered) > 480:
            return _error("body_too_long", "%s body must not exceed 480 characters" % template_code, "body")

        now_iso = _iso_utc(self._now(cfg))
        thread_subject = subject.strip() if purpose_code == "case_message" else "%s %s" % (purpose_code, referral_reference)
        thread = self._open_thread(
            cfg,
            person_reference,
            referral_reference,
            household_reference,
            thread_subject,
            consent_reference,
            now_iso,
        )
        message = self._new_message(
            cfg,
            thread,
            channel,
            purpose_code,
            template_code,
            variables,
            rendered,
            consent_reference,
            now_iso,
            callback_task_reference=task.task_reference if task is not None else None,
        )
        self.config = MainModel(**cfg.model_dump())
        return self._message_dict(self.config, self.config.outbound_messages[message.message_reference])

    # -- tool 12: record a delivery receipt --------------------------------
    @tool
    def record_delivery_receipt(
        self,
        message_reference: str,
        provider_status: Literal["queued", "sent", "delivered", "undelivered", "failed"],
        occurred_at: str,
        source: Literal["provider_callback", "manual_entry"],
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> dict:
        """Append provider delivery evidence for a submitted message.

        Receipts are append-only and never altered. occurred_at must be at or after the
        message's submitted_at, must not precede the latest receipt, and must not be after
        the desk clock; received_at is taken from the clock. undelivered and failed require a
        provider error code from the catalogue. A voided message, or one whose latest receipt
        is already delivered or failed, accepts no further receipt.

        Args:
            message_reference: message the receipt describes, from a send tool or get_thread.
            provider_status: queued, sent, delivered, undelivered or failed.
            occurred_at: provider instant of the event, ISO-8601.
            source: provider_callback or manual_entry.
            error_code: provider error code such as 21211, 21610, 30003 or 30005.
            error_message: provider message text or email bounce reason.

        Returns:
            dict: the receipt (receipt_reference, provider_status, occurred_at, received_at,
            error fields, source) plus message_status and provider_message_reference.
        """
        if not isinstance(message_reference, str) or not message_reference.strip():
            return _error("message_reference_required", "message_reference must be supplied", "message_reference")
        if provider_status not in DELIVERY_STATUSES:
            return _error(
                "invalid_provider_status",
                "provider_status must be one of %s" % ", ".join(DELIVERY_STATUSES),
                "provider_status",
            )
        if source not in ("provider_callback", "manual_entry"):
            return _error("invalid_source", "source must be provider_callback or manual_entry", "source")
        try:
            occurred = _parse_instant(occurred_at)
        except ValueError:
            return _error("invalid_occurred_at", "occurred_at must be an ISO-8601 instant", "occurred_at")
        cfg = self.config.model_copy(deep=True)
        message = cfg.outbound_messages.get(message_reference)
        if message is None:
            return _error("message_not_found", "No message with that identifier", "message_reference")
        if message.voided_at:
            return _error(
                "message_voided",
                "Message %s is voided; its replacement carries its own receipts" % message_reference,
                "message_reference",
            )
        if provider_status in ("undelivered", "failed"):
            if not isinstance(error_code, str) or not error_code.strip():
                return _error(
                    "error_code_required",
                    "error_code is required for %s receipts" % provider_status,
                    "error_code",
                )
        if error_code is not None:
            if not isinstance(error_code, str) or error_code.strip() not in PROVIDER_ERROR_CODES:
                return _error(
                    "unknown_error_code",
                    "error_code must come from the provider catalogue: %s"
                    % ", ".join(sorted(PROVIDER_ERROR_CODES)),
                    "error_code",
                )
        if error_message is not None and not isinstance(error_message, str):
            return _error("invalid_error_message", "error_message must be a string", "error_message")
        now = self._now(cfg)
        submitted = _parse_instant(message.submitted_at)
        if occurred < submitted:
            return _error(
                "receipt_before_submission",
                "occurred_at must not precede the message submitted_at (%s)" % message.submitted_at,
                "occurred_at",
            )
        if occurred > now:
            return _error("receipt_after_clock", "occurred_at must not be after the desk clock", "occurred_at")
        receipts = self._receipts_for(cfg, message_reference)
        if receipts:
            latest = receipts[-1]
            if latest.provider_status in TERMINAL_STATUSES:
                return _error(
                    "message_terminal",
                    "Message is already %s; recovery is a new message, not another receipt" % latest.provider_status,
                    "message_reference",
                )
            if occurred < _parse_instant(latest.occurred_at):
                return _error(
                    "receipt_out_of_order",
                    "occurred_at must not precede the latest receipt (%s)" % latest.occurred_at,
                    "occurred_at",
                )
            if latest.provider_status == "delivered" and provider_status in ("queued", "sent"):
                return _error(
                    "status_regression",
                    "A delivered message cannot accept %s" % provider_status,
                    "provider_status",
                )
        receipt_ref = self._next_id(cfg, "receipt_seq", "DR", cfg.delivery_receipts)
        receipt = DeliveryReceipt(
            receipt_reference=receipt_ref,
            message_reference=message_reference,
            provider_message_reference=message.provider_message_reference,
            provider_status=provider_status,
            occurred_at=_iso_utc(occurred),
            received_at=_iso_utc(now),
            error_code=error_code.strip() if isinstance(error_code, str) else None,
            error_message=error_message,
            source=source,
        )
        cfg.delivery_receipts[receipt_ref] = receipt
        message.latest_receipt_reference = receipt_ref
        self.config = MainModel(**cfg.model_dump())
        result = self._receipt_dict(self.config.delivery_receipts[receipt_ref])
        result["message_status"] = provider_status
        return result

    # -- window derivation -------------------------------------------------
    def _derive_window(self, cfg: MainModel, handoff: CallbackRequestHandoff, now: datetime):
        local_now = _local(now)
        if handoff.stated_earliest_local:
            start = _parse_local_wall(handoff.stated_earliest_local)
        else:
            start = local_now.replace(second=0, microsecond=0)
            remainder = start.minute % 15
            start = start + timedelta(minutes=(15 - remainder) if remainder else 0)
            if start < local_now:
                start = start + timedelta(minutes=15)
        if start < local_now:
            start = local_now.replace(second=0, microsecond=0)
            remainder = start.minute % 15
            if remainder:
                start = start + timedelta(minutes=15 - remainder)
            if start < local_now:
                start = start + timedelta(minutes=15)
        minutes_of_day = start.hour * 60 + start.minute
        if start.weekday() >= 5 or minutes_of_day >= 17 * 60:
            advanced = (start + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
            while advanced.weekday() >= 5:
                advanced = (advanced + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
            start = advanced
        elif minutes_of_day < 9 * 60:
            start = start.replace(hour=9, minute=0, second=0, microsecond=0)
        end = start + timedelta(minutes=60)
        close = start.replace(hour=17, minute=0, second=0, microsecond=0)
        if end > close:
            end = close
        return _local_wall_str(start), _local_wall_str(end)

    # -- tool 13: void a message -------------------------------------------
    @tool
    def void_message(
        self,
        message_reference: str,
        reason_code: Literal[
            "wrong_destination",
            "wrong_template",
            "duplicate",
            "submitted_in_error",
            "appointment_changed",
            "channel_revoked",
        ],
        note: str,
    ) -> dict:
        """Mark a message submitted in error as voided while keeping its evidence readable.

        The rendered body, destination snapshot, submitted_at and every existing receipt stay
        readable through get_thread, and the message status reads voided. Voiding releases the
        duplicate guard so exactly one replacement citing replaces_message_reference may be
        sent. Nothing is edited or deleted and a revoked channel is never revived.

        Args:
            message_reference: message to void, from a send tool or get_thread.
            reason_code: wrong_destination, wrong_template, duplicate, submitted_in_error,
                appointment_changed or channel_revoked.
            note: operator note explaining the void and what replaces it.

        Returns:
            dict: the updated message with status voided, voided_at, void_reason_code,
            void_note, destination_snapshot and its receipts.
        """
        if not isinstance(message_reference, str) or not message_reference.strip():
            return _error("message_reference_required", "message_reference must be supplied", "message_reference")
        if reason_code not in VOID_REASONS:
            return _error(
                "invalid_reason_code",
                "reason_code must be one of %s" % ", ".join(VOID_REASONS),
                "reason_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _error("note_required", "note must be a non-blank string", "note")
        cfg = self.config.model_copy(deep=True)
        message = cfg.outbound_messages.get(message_reference)
        if message is None:
            return _error("message_not_found", "No message with that identifier", "message_reference")
        if message.voided_at:
            return _error("message_already_voided", "Message is already voided", "message_reference")
        message.voided_at = _iso_utc(self._now(cfg))
        message.void_reason_code = reason_code
        message.void_note = note.strip()
        self.config = MainModel(**cfg.model_dump())
        return self._message_dict(self.config, self.config.outbound_messages[message_reference])

    # -- tool 14: create a callback task -----------------------------------
    @tool
    def create_callback_task(self, callback_request_reference: str, contact_channel_id: str) -> dict:
        """Turn a submitted callback request plus a verified channel into a callback task.

        The mirrored request must exist, the latest referral standing notice for its referral
        must be active, the consent reference must not be withdrawn, and no open task may
        already exist for the request. The channel must be verified for the request's person,
        not revoked, not suppressed, and its destination must equal the caller-confirmed
        number; the stated number is never accepted. The window is derived from the request
        and always falls inside 09:00-17:00 local on a weekday and never in the past.

        Args:
            callback_request_reference: mirrored CallDesk callback request reference.
            contact_channel_id: verified channel matching the caller-confirmed number.

        Returns:
            dict: the open task (task_reference, window_from_local, window_to_local,
            time_zone, urgency, destination_snapshot, state open); record_callback_attempt
            and cancel_callback_task take task_reference.
        """
        if not isinstance(callback_request_reference, str) or not callback_request_reference.strip():
            return _error(
                "callback_request_reference_required",
                "callback_request_reference must be supplied",
                "callback_request_reference",
            )
        if not isinstance(contact_channel_id, str) or not contact_channel_id.strip():
            return _error("contact_channel_id_required", "contact_channel_id must be supplied", "contact_channel_id")
        cfg = self.config.model_copy(deep=True)
        handoff = cfg.callback_request_handoffs.get(callback_request_reference)
        if handoff is None:
            return _error(
                "handoff_not_found",
                "No submitted callback request handoff is mirrored for %s" % callback_request_reference,
                "callback_request_reference",
            )
        notice = self._latest_notice(cfg, handoff.referral_reference)
        if notice is None:
            return _error(
                "referral_standing_unknown",
                "No referral standing notice is mirrored for %s; callback work needs an active standing"
                % handoff.referral_reference,
                "callback_request_reference",
            )
        if notice.standing != "active":
            return _error(
                "referral_not_active",
                "Latest referral standing notice for %s is %s; no callback task may be created"
                % (handoff.referral_reference, notice.standing),
                "callback_request_reference",
            )
        if self._consent_withdrawn(cfg, handoff.consent_reference):
            return _error(
                "consent_withdrawn",
                "Consent reference %s has been withdrawn; no callback task may be created"
                % handoff.consent_reference,
                "consent_reference",
            )
        channel, failure = self._channel_usable(cfg, contact_channel_id, handoff.person_reference)
        if failure is not None:
            return failure
        if channel.destination != handoff.caller_confirmed_number_e164:
            return _error(
                "destination_not_confirmed",
                "Channel destination %s is not the caller-confirmed number %s; the stated number is never used"
                % (channel.destination, handoff.caller_confirmed_number_e164),
                "contact_channel_id",
            )
        for task in cfg.callback_tasks.values():
            if task.callback_request_reference == callback_request_reference and task.state == "open":
                return _error(
                    "task_already_open",
                    "Task %s is already open for %s" % (task.task_reference, callback_request_reference),
                    "callback_request_reference",
                )
        now = self._now(cfg)
        now_iso = _iso_utc(now)
        window_from, window_to = self._derive_window(cfg, handoff, now)
        task_ref = self._next_id(cfg, "task_seq", "TASK", cfg.callback_tasks)
        task = CallbackTask(
            task_reference=task_ref,
            callback_request_reference=callback_request_reference,
            person_reference=handoff.person_reference,
            referral_reference=handoff.referral_reference,
            household_reference=handoff.household_reference,
            contact_channel_id=channel.contact_channel_id,
            destination_snapshot=channel.destination,
            window_from_local=window_from,
            window_to_local=window_to,
            urgency=handoff.urgency,
            consent_reference=handoff.consent_reference,
            state="open",
            created_at=now_iso,
            created_by=OPERATOR,
        )
        cfg.callback_tasks[task_ref] = task
        self.config = MainModel(**cfg.model_dump())
        return self._task_dict(self.config, self.config.callback_tasks[task_ref])

    # -- tool 15: record a callback attempt --------------------------------
    @tool
    def record_callback_attempt(
        self,
        task_reference: str,
        outcome_code: Literal[
            "reached_completed", "no_answer", "wrong_number", "declined", "reschedule_requested"
        ],
        attempted_at: str,
        note: Optional[str] = None,
        contact_channel_id: Optional[str] = None,
    ) -> dict:
        """Record one callback attempt outcome against an open callback task.

        reached_completed and declined complete the task; no_answer and reschedule_requested
        leave it open for the next shift. wrong_number leaves it open but blocks every further
        attempt until the current channel is revoked and a replacement verified, un-suppressed
        channel for the same person is supplied on the next attempt. A task whose referral
        standing is withdrawn or unresolved, or whose consent was withdrawn, cannot be worked.

        Args:
            task_reference: callback task the attempt belongs to.
            outcome_code: reached_completed, no_answer, wrong_number, declined or
                reschedule_requested.
            attempted_at: ISO-8601 instant of the attempt; not before the task's created_at
                and not after the desk clock.
            note: operator note of what happened on the attempt.
            contact_channel_id: replacement verified channel, required only when the task
                requires a new channel after a wrong_number receipt.
        """
        if not isinstance(task_reference, str) or not task_reference.strip():
            return _error("task_reference_required", "task_reference must be supplied", "task_reference")
        if outcome_code not in CALLBACK_OUTCOMES:
            return _error(
                "invalid_outcome_code",
                "outcome_code must be one of %s" % ", ".join(CALLBACK_OUTCOMES),
                "outcome_code",
            )
        try:
            attempted = _parse_instant(attempted_at)
        except ValueError:
            return _error("invalid_attempted_at", "attempted_at must be an ISO-8601 instant", "attempted_at")
        if note is not None and not isinstance(note, str):
            return _error("invalid_note", "note must be a string", "note")
        cfg = self.config.model_copy(deep=True)
        task = cfg.callback_tasks.get(task_reference)
        if task is None:
            return _error("task_not_found", "No callback task with that identifier", "task_reference")
        if task.state != "open":
            return _error(
                "task_not_open",
                "Task is %s; only an open task accepts attempts" % task.state,
                "task_reference",
            )
        notice = self._latest_notice(cfg, task.referral_reference)
        if notice is not None and notice.standing != "active":
            return _error(
                "referral_not_active",
                "Latest referral standing notice for %s is %s; the task is not workable"
                % (task.referral_reference, notice.standing),
                "task_reference",
            )
        if self._consent_withdrawn(cfg, task.consent_reference):
            return _error(
                "consent_withdrawn",
                "Consent reference %s has been withdrawn" % task.consent_reference,
                "task_reference",
            )
        now = self._now(cfg)
        if attempted < _parse_instant(task.created_at):
            return _error(
                "attempt_before_creation",
                "attempted_at must not precede the task created_at (%s)" % task.created_at,
                "attempted_at",
            )
        if attempted > now:
            return _error("attempt_after_clock", "attempted_at must not be after the desk clock", "attempted_at")
        channel = cfg.contact_channels.get(task.contact_channel_id)
        if task.requires_new_channel:
            if not isinstance(contact_channel_id, str) or not contact_channel_id.strip():
                return _error(
                    "channel_required_after_wrong_number",
                    "Task requires a replacement verified channel after a wrong_number receipt",
                    "contact_channel_id",
                )
            if channel is not None and channel.verification_state != "revoked":
                return _error(
                    "channel_must_be_revoked",
                    "Revoke the wrong-number channel %s before recording another attempt"
                    % task.contact_channel_id,
                    "contact_channel_id",
                )
            replacement, failure = self._channel_usable(cfg, contact_channel_id, task.person_reference)
            if failure is not None:
                return failure
            if replacement.contact_channel_id == task.contact_channel_id:
                return _error(
                    "channel_not_replaced",
                    "The replacement channel must differ from the current one",
                    "contact_channel_id",
                )
            handoff = cfg.callback_request_handoffs.get(task.callback_request_reference)
            if handoff is not None and replacement.destination == handoff.stated_phone_e164:
                return _error(
                    "destination_not_confirmed",
                    "The stated number is unverified and may never be used for contact",
                    "contact_channel_id",
                )
            task.contact_channel_id = replacement.contact_channel_id
            task.destination_snapshot = replacement.destination
            task.requires_new_channel = False
            channel = replacement
        elif contact_channel_id is not None and contact_channel_id != task.contact_channel_id:
            return _error(
                "channel_not_replaceable",
                "Task is using %s; a replacement channel is only accepted after a wrong_number receipt"
                % task.contact_channel_id,
                "contact_channel_id",
            )
        if channel is None:
            return _error("channel_not_found", "The task's contact channel no longer exists", "task_reference")
        receipt_ref = self._next_id(cfg, "callback_receipt_seq", "CR", cfg.callback_receipts)
        receipt = CallbackReceipt(
            receipt_reference=receipt_ref,
            task_reference=task.task_reference,
            attempted_at=_iso_utc(attempted),
            outcome_code=outcome_code,
            note=note,
            recorded_by=OPERATOR,
            contact_channel_id=task.contact_channel_id,
            destination_snapshot=task.destination_snapshot,
        )
        cfg.callback_receipts[receipt_ref] = receipt
        task.latest_receipt_reference = receipt_ref
        task.latest_outcome_code = outcome_code
        if outcome_code in ("reached_completed", "declined"):
            task.state = "completed"
            task.completed_at = _iso_utc(attempted)
        elif outcome_code == "wrong_number":
            task.requires_new_channel = True
        self.config = MainModel(**cfg.model_dump())
        return self._task_dict(self.config, self.config.callback_tasks[task_reference])

    # -- tool 16: cancel a callback task -----------------------------------
    @tool
    def cancel_callback_task(
        self,
        task_reference: str,
        reason_code: Literal[
            "referral_withdrawn",
            "consent_withdrawn",
            "caller_withdrew_request",
            "duplicate_task",
            "task_raised_in_error",
        ],
        note: str,
    ) -> dict:
        """Cancel an open callback task with a reason, keeping the task and receipts readable.

        No callback receipt is created by a cancellation, and the task can never be worked
        again. Earlier attempt receipts stay readable for the next shift.

        Args:
            task_reference: open callback task to cancel.
            reason_code: referral_withdrawn, consent_withdrawn, caller_withdrew_request,
                duplicate_task or task_raised_in_error.
            note: operator note quoting the event that justifies the cancellation.

        Returns:
            dict: the cancelled task with cancelled_at, cancellation_reason_code,
            cancellation_note and every attempt receipt.
        """
        if not isinstance(task_reference, str) or not task_reference.strip():
            return _error("task_reference_required", "task_reference must be supplied", "task_reference")
        if reason_code not in CANCELLATION_REASONS:
            return _error(
                "invalid_reason_code",
                "reason_code must be one of %s" % ", ".join(CANCELLATION_REASONS),
                "reason_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _error("note_required", "note must be a non-blank string", "note")
        cfg = self.config.model_copy(deep=True)
        task = cfg.callback_tasks.get(task_reference)
        if task is None:
            return _error("task_not_found", "No callback task with that identifier", "task_reference")
        if task.state != "open":
            return _error("task_not_open", "Only an open task can be cancelled", "task_reference")
        task.state = "cancelled"
        task.cancelled_at = _iso_utc(self._now(cfg))
        task.cancellation_reason_code = reason_code
        task.cancellation_note = note.strip()
        self.config = MainModel(**cfg.model_dump())
        return self._task_dict(self.config, self.config.callback_tasks[task_reference])

    # -- tool 17: list contact channels ------------------------------------
    @tool
    def list_contact_channels(self, person_reference: str) -> dict:
        """List a person's contact channels with verification, revocation and suppression state.

        This is the check the desk makes before any send or callback task and the adviser's
        view of which number is verified. An unknown person reference returns an empty list
        rather than an error.

        Args:
            person_reference: CaseLink person reference whose channels are requested.

        Returns:
            dict: person_reference and channels ordered by creation, each with contact_channel_id,
            channel_type, destination, verification_state, evidence citation, revocation fields
            and the suppressed flag.
        """
        if not isinstance(person_reference, str) or not person_reference.strip():
            return _error("person_reference_required", "person_reference must be supplied", "person_reference")
        cfg = self.config
        rows = [c for c in cfg.contact_channels.values() if c.person_reference == person_reference]
        rows.sort(key=lambda c: (c.created_at, c.contact_channel_id))
        return {
            "person_reference": person_reference,
            "channels": [self._channel_dict(cfg, c) for c in rows],
        }

    # -- tool 18: list threads ---------------------------------------------
    @tool
    def list_threads(self, person_reference: Optional[str] = None, referral_reference: Optional[str] = None) -> dict:
        """List the private case threads for a person and/or referral reference.

        Use a returned thread_id with get_thread for the full message and receipt history.
        An unknown reference returns an empty list rather than an error.

        Args:
            person_reference: CaseLink person reference to list threads for.
            referral_reference: CaseLink referral reference to list threads for.

        Returns:
            dict: threads ordered by last message, newest first, each with thread_id,
            person_reference, referral_reference, household_reference, subject, message_count,
            voided_message_count and last_message_at.
        """
        if person_reference is not None and not isinstance(person_reference, str):
            return _error("invalid_person_reference", "person_reference must be a string", "person_reference")
        if referral_reference is not None and not isinstance(referral_reference, str):
            return _error("invalid_referral_reference", "referral_reference must be a string", "referral_reference")
        if not person_reference and not referral_reference:
            return _error(
                "reference_required",
                "Supply person_reference or referral_reference",
                "person_reference",
            )
        cfg = self.config
        rows = []
        for thread in cfg.case_threads.values():
            if person_reference and thread.person_reference != person_reference:
                continue
            if referral_reference and thread.referral_reference != referral_reference:
                continue
            rows.append(thread)
        rows.sort(key=lambda t: (t.last_message_at or t.opened_at, t.thread_id), reverse=True)
        threads = []
        for thread in rows:
            messages = self._messages_for_thread(cfg, thread.thread_id)
            threads.append(
                {
                    "thread_id": thread.thread_id,
                    "person_reference": thread.person_reference,
                    "referral_reference": thread.referral_reference,
                    "household_reference": thread.household_reference,
                    "subject": thread.subject,
                    "state": thread.state,
                    "message_count": len(messages),
                    "voided_message_count": len([m for m in messages if m.voided_at]),
                    "last_message_at": thread.last_message_at,
                }
            )
        return {"threads": threads}

    # -- tool 19: get one thread in full -----------------------------------
    @tool
    def get_thread(self, thread_id: str) -> dict:
        """Return one case thread in full with every message, receipt and void record.

        This is the handling adviser's proof of what the caller was sent. Voided messages and
        sends to revoked channels stay visible; nothing is omitted. Messages are newest first
        and each message's receipts are ordered by the provider instant.

        Args:
            thread_id: thread identifier from list_threads or get_case_contact_view.

        Returns:
            dict: thread header (person, referral, household, subject, consent_reference,
            opened_at) and messages with template, variables, rendered body, status, void fields
            and receipts.
        """
        if not isinstance(thread_id, str) or not thread_id.strip():
            return _error("thread_id_required", "thread_id must be supplied", "thread_id")
        cfg = self.config
        thread = cfg.case_threads.get(thread_id)
        if thread is None:
            return _error("thread_not_found", "No thread with that identifier", "thread_id")
        messages = list(reversed(self._messages_for_thread(cfg, thread_id)))
        return {
            "thread_id": thread.thread_id,
            "person_reference": thread.person_reference,
            "referral_reference": thread.referral_reference,
            "household_reference": thread.household_reference,
            "subject": thread.subject,
            "consent_reference": thread.consent_reference,
            "state": thread.state,
            "opened_at": thread.opened_at,
            "opened_by": thread.opened_by,
            "last_message_at": thread.last_message_at,
            "messages": [self._message_dict(cfg, m) for m in messages],
        }

    # -- tool 20: case contact view ----------------------------------------
    @tool
    def get_case_contact_view(self, person_reference: str, referral_reference: Optional[str] = None) -> dict:
        """Return one adviser-safe view of a case keyed by CaseLink references.

        Covers the person's channels with their verification attempts, thread summaries,
        mirrored appointment handoff revisions and callback request handoffs, callback tasks
        with attempt receipts, referral standing notices and consent status. It carries no
        referral decision, appointment decision or preference value, and returns empty lists
        when nothing exists for the person.

        Args:
            person_reference: CaseLink person reference whose case view is requested.
            referral_reference: optional CaseLink referral reference narrowing handoffs,
                tasks and standing notices to one referral.

        Returns:
            dict: channels, verifications, threads, appointment_handoffs, callback_requests,
            callback_tasks, referral_standing and consent arrays for the case.
        """
        if not isinstance(person_reference, str) or not person_reference.strip():
            return _error("person_reference_required", "person_reference must be supplied", "person_reference")
        if referral_reference is not None and not isinstance(referral_reference, str):
            return _error("invalid_referral_reference", "referral_reference must be a string", "referral_reference")
        cfg = self.config
        channels = [c for c in cfg.contact_channels.values() if c.person_reference == person_reference]
        channels.sort(key=lambda c: (c.created_at, c.contact_channel_id))
        channel_ids = {c.contact_channel_id for c in channels}
        verifications = [
            v for v in cfg.channel_verifications.values() if v.contact_channel_id in channel_ids
        ]
        verifications.sort(key=lambda v: (v.issued_at, v.verification_reference))
        threads = [t for t in cfg.case_threads.values() if t.person_reference == person_reference]
        if referral_reference:
            threads = [t for t in threads if t.referral_reference == referral_reference]
        threads.sort(key=lambda t: (t.last_message_at or t.opened_at, t.thread_id), reverse=True)
        thread_rows = []
        for thread in threads:
            messages = self._messages_for_thread(cfg, thread.thread_id)
            thread_rows.append(
                {
                    "thread_id": thread.thread_id,
                    "person_reference": thread.person_reference,
                    "referral_reference": thread.referral_reference,
                    "household_reference": thread.household_reference,
                    "subject": thread.subject,
                    "consent_reference": thread.consent_reference,
                    "state": thread.state,
                    "message_count": len(messages),
                    "voided_message_count": len([m for m in messages if m.voided_at]),
                    "last_message_at": thread.last_message_at,
                }
            )
        handoffs = [h for h in cfg.appointment_handoffs.values() if h.person_reference == person_reference]
        if referral_reference:
            handoffs = [h for h in handoffs if h.referral_reference == referral_reference]
        governing = {}
        for handoff in handoffs:
            current = governing.get(handoff.appointment_reference)
            if current is None or handoff.handoff_revision > current:
                governing[handoff.appointment_reference] = handoff.handoff_revision
        handoffs.sort(key=lambda h: (h.appointment_reference, h.handoff_revision))
        requests = [r for r in cfg.callback_request_handoffs.values() if r.person_reference == person_reference]
        if referral_reference:
            requests = [r for r in requests if r.referral_reference == referral_reference]
        requests.sort(key=lambda r: (r.submitted_at, r.callback_request_reference))
        tasks = [t for t in cfg.callback_tasks.values() if t.person_reference == person_reference]
        if referral_reference:
            tasks = [t for t in tasks if t.referral_reference == referral_reference]
        tasks.sort(key=lambda t: (t.created_at, t.task_reference))
        referral_refs = sorted(
            {r.referral_reference for r in requests}
            | {t.referral_reference for t in tasks}
            | {h.referral_reference for h in handoffs}
        )
        if referral_reference:
            referral_refs = [referral_reference]
        standing_rows = []
        for ref in referral_refs:
            notices = self._notices_for(cfg, ref)
            for notice in reversed(notices):
                standing_rows.append(
                    {
                        "referral_reference": notice.referral_reference,
                        "notice_reference": notice.notice_reference,
                        "standing": notice.standing,
                        "observed_at": notice.observed_at,
                        "source_reference": notice.source_reference,
                        "recorded_at": notice.recorded_at,
                        "latest": notice is notices[-1],
                    }
                )
        consent_refs = sorted(
            {h.consent_reference for h in handoffs}
            | {r.consent_reference for r in requests}
            | {t.consent_reference for t in tasks}
            | {t.consent_reference for t in threads}
        )
        consent_rows = []
        for ref in consent_refs:
            withdrawal = cfg.consent_withdrawals.get(ref)
            consent_rows.append(
                {
                    "consent_reference": ref,
                    "status": "withdrawn" if withdrawal is not None else "active",
                    "withdrawn_at": withdrawal.withdrawn_at if withdrawal is not None else None,
                    "source_reference": withdrawal.source_reference if withdrawal is not None else None,
                }
            )
        return {
            "person_reference": person_reference,
            "channels": [self._channel_dict(cfg, c) for c in channels],
            "verifications": [self._verification_dict(v, cfg.contact_channels[v.contact_channel_id].verification_state) for v in verifications],
            "threads": thread_rows,
            "appointment_handoffs": [
                self._handoff_dict(h, governing.get(h.appointment_reference) == h.handoff_revision) for h in handoffs
            ],
            "callback_requests": [self._request_dict(r) for r in requests],
            "callback_tasks": [self._task_dict(cfg, t) for t in tasks],
            "referral_standing": standing_rows,
            "consent": consent_rows,
        }


TOOL_CLASS = ContactHub
