"""ReminderDesk: the Elmridge Running Club communications coordinator's reminder desk.

Mirrors CoachDesk session handoffs and MemberRoster consent facts, publishes
per-member reminders with a derived send instant, records delivery verdicts,
republishes after session revisions, withdraws mis-sent reminders, and gives
each member an edit or snooze for only her own reminder.
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


_LOCAL_FMT = "%Y-%m-%dT%H:%M"
_UTC_FMT = "%Y-%m-%dT%H:%M:%SZ"
_INITIAL_TIME = "2026-07-20T14:00:00+00:00"

_CHANNELS = ("email", "sms", "push")
_MEMBERSHIP_STATUSES = ("active", "inactive", "lapsed")
_SESSION_STATUSES = ("scheduled", "cancelled", "withdrawn")
_REMINDER_STATUSES = (
    "scheduled",
    "sent",
    "delivered",
    "bounced",
    "failed",
    "suppressed",
    "withdrawn",
)
_ATTEMPT_STATUSES = ("queued", "sent", "delivered", "bounced", "failed")
_WITHDRAW_REASONS = (
    "wrong_member",
    "wrong_session",
    "duplicate",
    "member_request",
    "session_cancelled",
)
_INELIGIBILITY_REASONS = (
    "membership_inactive",
    "consent_withdrawn",
    "channel_not_consented",
    "missing_destination",
    "session_cancelled",
    "session_revised",
)
_SNOOZE_PRESETS = (5, 10, 15, 30)
_DEFAULT_LEAD_MINUTES = 30
_EVENT_KINDS = (
    "session_handoff_recorded",
    "roster_fact_recorded",
    "reminder_published",
    "reminder_republished",
    "reminder_suppressed",
    "reminder_withdrawn",
    "delivery_recorded",
    "resend_attempted",
    "member_edited",
    "member_snoozed",
)


# ---------------------------------------------------------------------------
# deterministic time helpers (America/New_York offsets derived, never hardcoded)
# ---------------------------------------------------------------------------
def _nth_sunday(year: int, month: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (nth - 1))


def _dst_wall_bounds(year: int) -> tuple:
    start = datetime.combine(_nth_sunday(year, 3, 2), time(2, 0))
    end = datetime.combine(_nth_sunday(year, 11, 1), time(2, 0))
    return start, end


def _local_to_utc(local_dt: datetime) -> datetime:
    start, end = _dst_wall_bounds(local_dt.year)
    offset = -4 if start <= local_dt < end else -5
    return local_dt - timedelta(hours=offset)


def _utc_to_local(utc_dt: datetime) -> datetime:
    """Convert a UTC instant to naive America/New_York wall time (aware/naive safe)."""
    if utc_dt.tzinfo is not None:
        naive_utc = utc_dt.astimezone(timezone.utc).replace(tzinfo=None)
    else:
        naive_utc = utc_dt
    start, end = _dst_wall_bounds(naive_utc.year)
    start_utc = start + timedelta(hours=5)
    end_utc = end + timedelta(hours=4)
    offset = -4 if start_utc <= naive_utc < end_utc else -5
    return naive_utc + timedelta(hours=offset)


def _fmt_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(_UTC_FMT)


def _parse_iso_utc(text: str) -> datetime:
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _try_iso_utc(text: str) -> Optional[datetime]:
    try:
        return _parse_iso_utc(text)
    except (ValueError, TypeError):
        return None


def _parse_local_minute(text: str) -> Optional[datetime]:
    if not isinstance(text, str):
        return None
    for fmt in (_LOCAL_FMT, "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _parse_local_date(text: str) -> Optional[date]:
    if not isinstance(text, str):
        return None
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        return None
    if parsed.isoformat() != text:
        return None
    return parsed


def _parse_local_time(text: str) -> Optional[time]:
    if not isinstance(text, str):
        return None
    try:
        parsed = datetime.strptime(text, "%H:%M")
    except ValueError:
        return None
    if parsed.strftime("%H:%M") != text:
        return None
    return parsed.time()


def _session_start(handoff: "SessionHandoff") -> datetime:
    return datetime.strptime(
        "{}T{}".format(handoff.session_local_date, handoff.start_local_time), _LOCAL_FMT
    )


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class ChannelFact(BaseModel):
    channel: Literal["email", "sms", "push"] = Field(
        description="Contact channel; consent is held per channel."
    )
    destination: Optional[str] = Field(
        default=None, description="Address, E.164 number or push device reference."
    )
    consent_state: Literal["granted", "withdrawn"] = Field(
        description="Explicit per-channel communication consent."
    )
    consent_recorded_at: str = Field(description="When MemberRoster recorded consent, ISO 8601 UTC.")


class MemberRosterFact(BaseModel):
    member_reference: str = Field(description="Opaque MemberRoster key, echoed unchanged.")
    display_name: str = Field(description="Member name as the membership secretary records it.")
    membership_status: Literal["active", "inactive", "lapsed"] = Field(
        description="Only active members may be reminded."
    )
    channels: List[ChannelFact] = Field(description="One entry per contact channel.")
    preferred_channel: Optional[Literal["email", "sms", "push"]] = Field(
        default=None, description="Informational preference only."
    )
    roster_updated_at: str = Field(description="When MemberRoster last changed these facts.")
    received_at: str = Field(description="When this desk mirrored the fact.")


class SessionHandoff(BaseModel):
    handoff_id: str = Field(description="Local row key: session_reference@revision.")
    session_reference: str = Field(description="Opaque CoachDesk handoff key, echoed unchanged.")
    session_revision_number: int = Field(ge=1, description="CoachDesk revision counter, 1-based.")
    event_reference: str = Field(description="EventCalendar reference, carried verbatim.")
    session_local_date: str = Field(description="Local session date YYYY-MM-DD.")
    start_local_time: str = Field(description="Local start time HH:MM; anchor of every send instant.")
    location_name: str = Field(description="Venue text as published.")
    workout_summary: str = Field(description="Coach workout text, stored verbatim.")
    session_status: Literal["scheduled", "cancelled", "withdrawn"] = Field(
        description="Only the current revision's status governs publication."
    )
    coach_note: Optional[str] = Field(default=None, description="Optional coach text.")
    published_at: str = Field(description="CoachDesk publication instant, ISO 8601.")
    received_at: str = Field(description="Instant this desk mirrored the revision.")


class EligibilitySnapshot(BaseModel):
    membership_status: str = Field(description="Membership status at publication.")
    consent_state: Optional[str] = Field(default=None, description="Consent state at publication.")
    destination_present: bool = Field(description="Whether a destination existed at publication.")


class ReminderRevision(BaseModel):
    revision_id: str = Field(description="Local row key: reminder_reference:version.")
    reminder_reference: str
    version_number: int = Field(ge=1)
    session_reference: str
    session_revision_number: int
    event_reference: str
    session_local_date: str
    start_local_time: str
    location_name: str
    workout_summary: str
    channel: Literal["email", "sms", "push"]
    destination: str
    lead_minutes: int
    derived_send_at_local: str = Field(description="Session start minus lead_minutes, local.")
    send_at_local: str = Field(description="Effective local send instant (snooze wins).")
    send_at_utc: str = Field(description="Effective send instant in ISO 8601 UTC.")
    snoozed_until_local: Optional[str] = None
    member_note: Optional[str] = None
    eligibility_snapshot: EligibilitySnapshot
    published_at: str
    supersedes_version_number: Optional[int] = None
    supersede_reason_code: Optional[str] = None
    superseded_at: Optional[str] = None


class Reminder(BaseModel):
    reminder_reference: str = Field(description="Locally minted identity RMD-YYYY-NNNN.")
    session_reference: str
    member_reference: str
    current_version_number: int = Field(ge=0, description="0 before version 1 is written.")
    status: Literal[
        "scheduled", "sent", "delivered", "bounced", "failed", "suppressed", "withdrawn"
    ] = "scheduled"
    suppression_reason_code: Optional[str] = None
    superseded_by_reminder_reference: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdraw_reason_code: Optional[str] = None
    withdraw_note: Optional[str] = None
    created_at: str
    sequence: int = Field(default=0, description="Local allocation order.")


class DeliveryAttempt(BaseModel):
    attempt_reference: str = Field(description="Locally minted ATT-YYYY-NNNNNN.")
    reminder_reference: str
    version_number: int
    attempt_number: int
    channel: Literal["email", "sms", "push"]
    destination_used: str
    sent_at_local: str
    status: Literal["queued", "sent", "delivered", "bounced", "failed"]
    provider_message_reference: Optional[str] = None
    failure_reason_code: Optional[str] = None
    recorded_at: str


class FieldChange(BaseModel):
    before: Optional[Union[int, str, bool]] = None
    after: Optional[Union[int, str, bool]] = None


class MemberReminderEdit(BaseModel):
    edit_reference: str = Field(description="Locally minted EDT-YYYY-NNNNNN.")
    reminder_reference: str
    version_number: int
    member_reference: str
    edit_kind: Literal[
        "channel_change",
        "destination_change",
        "lead_time_change",
        "note",
        "snooze",
        "snooze_cleared",
    ]
    changed_fields: Dict[str, FieldChange] = {}
    snooze_until_local: Optional[str] = None
    edited_at: str
    edit_note: Optional[str] = None


class ReminderEvent(BaseModel):
    audit_reference: str = Field(description="Locally minted EVT-YYYY-NNNNNN audit identity.")
    reminder_reference: Optional[str] = None
    session_reference: Optional[str] = None
    member_reference: Optional[str] = None
    event_kind: Literal[
        "session_handoff_recorded",
        "roster_fact_recorded",
        "reminder_published",
        "reminder_republished",
        "reminder_suppressed",
        "reminder_withdrawn",
        "delivery_recorded",
        "resend_attempted",
        "member_edited",
        "member_snoozed",
    ]
    occurred_at: str
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: Dict[str, FieldChange] = {}
    sequence: int = Field(default=0, description="Local allocation order.")


def _opening_roster() -> Dict[str, MemberRosterFact]:
    """Mirrored MemberRoster facts present at the opening instant."""
    seed = [
        MemberRosterFact(
            member_reference="MBR-PRIYA-01",
            display_name="Priya Raman",
            membership_status="active",
            channels=[
                ChannelFact(
                    channel="sms",
                    destination="+14135550142",
                    consent_state="granted",
                    consent_recorded_at="2026-05-02T13:00:00Z",
                ),
                ChannelFact(
                    channel="email",
                    destination="priya@example.com",
                    consent_state="granted",
                    consent_recorded_at="2026-05-02T13:00:00Z",
                ),
            ],
            preferred_channel="sms",
            roster_updated_at="2026-07-18T19:40:00Z",
            received_at="2026-07-20T14:00:00Z",
        ),
        MemberRosterFact(
            member_reference="MBR-ALEX-02",
            display_name="Alex Moreau",
            membership_status="active",
            channels=[
                ChannelFact(
                    channel="email",
                    destination="alex.moreau@example.com",
                    consent_state="granted",
                    consent_recorded_at="2026-04-11T09:15:00Z",
                ),
                ChannelFact(
                    channel="sms",
                    destination="+14135550188",
                    consent_state="withdrawn",
                    consent_recorded_at="2026-06-30T16:05:00Z",
                ),
            ],
            preferred_channel="email",
            roster_updated_at="2026-07-02T11:20:00Z",
            received_at="2026-07-20T14:00:00Z",
        ),
        MemberRosterFact(
            member_reference="MBR-DANA-03",
            display_name="Dana Cole",
            membership_status="lapsed",
            channels=[
                ChannelFact(
                    channel="email",
                    destination="dana.cole@example.com",
                    consent_state="withdrawn",
                    consent_recorded_at="2026-06-15T08:00:00Z",
                )
            ],
            preferred_channel="email",
            roster_updated_at="2026-06-15T08:00:00Z",
            received_at="2026-07-20T14:00:00Z",
        ),
        MemberRosterFact(
            member_reference="MBR-SAM-04",
            display_name="Sam Okafor",
            membership_status="active",
            channels=[
                ChannelFact(
                    channel="push",
                    destination="push-device-sam-01",
                    consent_state="granted",
                    consent_recorded_at="2026-05-20T18:30:00Z",
                ),
                ChannelFact(
                    channel="email",
                    destination="sam.okafor@example.com",
                    consent_state="withdrawn",
                    consent_recorded_at="2026-07-01T07:45:00Z",
                ),
            ],
            preferred_channel="push",
            roster_updated_at="2026-07-01T07:45:00Z",
            received_at="2026-07-20T14:00:00Z",
        ),
    ]
    return {fact.member_reference: fact for fact in seed}


class ReminderDeskState(BaseModel):
    current_time: str = Field(
        default=_INITIAL_TIME, description="Desk clock, ISO 8601 UTC; the only source of 'now'."
    )
    session_handoffs: Dict[str, SessionHandoff] = Field(
        default={}, description="Mirrored CoachDesk session revisions, keyed by handoff_id."
    )
    member_roster_facts: Dict[str, MemberRosterFact] = Field(
        default_factory=_opening_roster, description="Mirrored MemberRoster audience facts."
    )
    reminders: Dict[str, Reminder] = Field(default={}, description="Per-member reminders by reference.")
    reminder_revisions: Dict[str, ReminderRevision] = Field(
        default={}, description="Immutable reminder version snapshots, keyed by revision_id."
    )
    delivery_attempts: Dict[str, DeliveryAttempt] = Field(
        default={}, description="Delivery evidence, append-only."
    )
    member_edits: Dict[str, MemberReminderEdit] = Field(
        default={}, description="Append-only member self-service edits."
    )
    reminder_events: Dict[str, ReminderEvent] = Field(
        default={}, description="Append-only audit trail."
    )
    reminder_seq: int = 0
    attempt_seq: int = 0
    edit_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    ChannelFact,
    MemberRosterFact,
    SessionHandoff,
    EligibilitySnapshot,
    ReminderRevision,
    Reminder,
    DeliveryAttempt,
    FieldChange,
    MemberReminderEdit,
    ReminderEvent,
    ReminderDeskState,
]


AUTHORING_POLICY = {
    "seed": ["/member_roster_facts", "/session_handoffs"],
    "advance": ["/member_roster_facts", "/session_handoffs", "/delivery_attempts"],
    "protected": [
        "/reminders/*/reminder_reference",
        "/reminders/*/session_reference",
        "/reminders/*/member_reference",
        "/reminders/*/created_at",
        "/member_roster_facts/*/member_reference",
        "/session_handoffs/*/session_reference",
        "/session_handoffs/*/session_revision_number",
        "/reminder_revisions/*/reminder_reference",
        "/delivery_attempts/*/reminder_reference",
    ],
    "collections": {
        "/session_handoffs": {"key": "handoff_id"},
        "/member_roster_facts": {"key": "member_reference"},
        "/reminders": {
            "key": "reminder_reference",
            "counter": "/reminder_seq",
            "counter_prefix": "RMD-2026-",
        },
        "/delivery_attempts": {
            "key": "attempt_reference",
            "counter": "/attempt_seq",
            "counter_prefix": "ATT-2026-",
        },
        "/member_edits": {
            "key": "edit_reference",
            "counter": "/edit_seq",
            "counter_prefix": "EDT-2026-",
        },
        "/reminder_events": {
            "key": "audit_reference",
            "counter": "/event_seq",
            "counter_prefix": "EVT-2026-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the ReminderDesk state."""
    sessions = after.get("session_handoffs", {}) or {}
    members = after.get("member_roster_facts", {}) or {}
    reminders = after.get("reminders", {}) or {}
    revisions = after.get("reminder_revisions", {}) or {}
    attempts = after.get("delivery_attempts", {}) or {}

    for rid, rem in reminders.items():
        sref = rem.get("session_reference")
        if not any(h.get("session_reference") == sref for h in sessions.values()):
            raise ValueError(
                "reminder {}: session_reference {!r} has no mirrored session handoff; "
                "record the CoachDesk handoff for that reference first".format(rid, sref)
            )
        mref = rem.get("member_reference")
        if mref not in members:
            raise ValueError(
                "reminder {}: member_reference {!r} has no mirrored MemberRoster fact; "
                "accepted values are {}".format(rid, mref, sorted(members))
            )
        key = "{}:{}".format(rid, rem.get("current_version_number"))
        if key not in revisions:
            raise ValueError(
                "reminder {}: current_version_number {} has no reminder_revisions row {}; "
                "write the matching version snapshot".format(
                    rid, rem.get("current_version_number"), key
                )
            )

    for vid, rev in revisions.items():
        if rev.get("reminder_reference") not in reminders:
            raise ValueError(
                "reminder_revisions {}: reminder_reference {!r} does not exist in /reminders".format(
                    vid, rev.get("reminder_reference")
                )
            )

    for aid, att in attempts.items():
        if att.get("reminder_reference") not in reminders:
            raise ValueError(
                "delivery_attempts {}: reminder_reference {!r} does not exist in /reminders".format(
                    aid, att.get("reminder_reference")
                )
            )

    for table in ("reminder_events", "reminder_revisions"):
        for key, row in (before.get(table, {}) or {}).items():
            current = (after.get(table, {}) or {}).get(key)
            if current is None:
                raise ValueError("{} row {} is append-only and cannot be removed".format(table, key))
            if table == "reminder_revisions":
                trimmed_old = {k: v for k, v in row.items() if k not in ("superseded_at",)}
                trimmed_new = {k: v for k, v in current.items() if k not in ("superseded_at",)}
                if trimmed_old != trimmed_new:
                    raise ValueError(
                        "reminder_revisions row {} is an immutable snapshot; only superseded_at may change".format(key)
                    )
            elif current != row:
                raise ValueError(
                    "{} row {} is append-only and cannot be changed".format(table, key)
                )

    for key, row in (before.get("delivery_attempts", {}) or {}).items():
        current = attempts.get(key)
        if current is None:
            raise ValueError("delivery_attempts row {} cannot be removed".format(key))
        for field_name in ("attempt_reference", "reminder_reference", "version_number", "attempt_number"):
            if current.get(field_name) != row.get(field_name):
                raise ValueError(
                    "delivery_attempts {}: {} is immutable ({!r} -> {!r})".format(
                        key, field_name, row.get(field_name), current.get(field_name)
                    )
                )

    for key, row in (before.get("reminders", {}) or {}).items():
        current = reminders.get(key)
        if current is None:
            raise ValueError("reminders row {} cannot be removed".format(key))
        for field_name in ("reminder_reference", "session_reference", "member_reference", "created_at"):
            if current.get(field_name) != row.get(field_name):
                raise ValueError(
                    "reminders {}: {} is immutable ({!r} -> {!r})".format(
                        key, field_name, row.get(field_name), current.get(field_name)
                    )
                )

    for mref, fact in members.items():
        seen: List[str] = []
        for channel in fact.get("channels", []) or []:
            name = channel.get("channel")
            if name in seen:
                raise ValueError(
                    "member_roster_facts {}: duplicate channel {!r}; give one fact per channel".format(
                        mref, name
                    )
                )
            seen.append(name)


# ---------------------------------------------------------------------------
# public serializers
# ---------------------------------------------------------------------------
def _fact_public(fact: MemberRosterFact) -> dict:
    return {
        "member_reference": fact.member_reference,
        "display_name": fact.display_name,
        "membership_status": fact.membership_status,
        "channels": [
            {
                "channel": channel.channel,
                "destination": channel.destination,
                "consent_state": channel.consent_state,
                "consent_recorded_at": channel.consent_recorded_at,
            }
            for channel in fact.channels
        ],
        "preferred_channel": fact.preferred_channel,
        "roster_updated_at": fact.roster_updated_at,
        "received_at": fact.received_at,
    }


def _handoff_public(handoff: SessionHandoff) -> dict:
    return {
        "session_reference": handoff.session_reference,
        "session_revision_number": handoff.session_revision_number,
        "event_reference": handoff.event_reference,
        "session_local_date": handoff.session_local_date,
        "start_local_time": handoff.start_local_time,
        "location_name": handoff.location_name,
        "workout_summary": handoff.workout_summary,
        "session_status": handoff.session_status,
        "coach_note": handoff.coach_note,
        "published_at": handoff.published_at,
        "received_at": handoff.received_at,
    }


def _revision_public(rev: ReminderRevision) -> dict:
    return {
        "version_number": rev.version_number,
        "session_revision_number": rev.session_revision_number,
        "event_reference": rev.event_reference,
        "session_local_date": rev.session_local_date,
        "start_local_time": rev.start_local_time,
        "location_name": rev.location_name,
        "workout_summary": rev.workout_summary,
        "channel": rev.channel,
        "destination": rev.destination,
        "lead_minutes": rev.lead_minutes,
        "derived_send_at_local": rev.derived_send_at_local,
        "send_at_local": rev.send_at_local,
        "send_at_utc": rev.send_at_utc,
        "snoozed_until_local": rev.snoozed_until_local,
        "member_note": rev.member_note,
        "eligibility_snapshot": rev.eligibility_snapshot.model_dump(),
        "published_at": rev.published_at,
        "supersedes_version_number": rev.supersedes_version_number,
        "supersede_reason_code": rev.supersede_reason_code,
        "superseded_at": rev.superseded_at,
    }


def _attempt_public(attempt: DeliveryAttempt) -> dict:
    return {
        "attempt_reference": attempt.attempt_reference,
        "reminder_reference": attempt.reminder_reference,
        "version_number": attempt.version_number,
        "attempt_number": attempt.attempt_number,
        "channel": attempt.channel,
        "destination_used": attempt.destination_used,
        "sent_at_local": attempt.sent_at_local,
        "status": attempt.status,
        "provider_message_reference": attempt.provider_message_reference,
        "failure_reason_code": attempt.failure_reason_code,
        "recorded_at": attempt.recorded_at,
    }


def _event_public(event: ReminderEvent) -> dict:
    return {
        "audit_reference": event.audit_reference,
        "event_kind": event.event_kind,
        "occurred_at": event.occurred_at,
        "reminder_reference": event.reminder_reference,
        "session_reference": event.session_reference,
        "member_reference": event.member_reference,
        "reason_code": event.reason_code,
        "note": event.note,
        "changed_fields": {key: value.model_dump() for key, value in event.changed_fields.items()},
    }


def _edit_public(edit: MemberReminderEdit) -> dict:
    return {
        "edit_reference": edit.edit_reference,
        "reminder_reference": edit.reminder_reference,
        "version_number": edit.version_number,
        "member_reference": edit.member_reference,
        "edit_kind": edit.edit_kind,
        "changed_fields": {key: value.model_dump() for key, value in edit.changed_fields.items()},
        "snooze_until_local": edit.snooze_until_local,
        "edited_at": edit.edited_at,
        "edit_note": edit.edit_note,
    }


class ReminderDesk:
    """The Elmridge Running Club communications coordinator's reminder publication desk."""

    def __init__(self, config: dict):
        self.config = ReminderDeskState(**config)

    # ------------------------------------------------------------------
    # clock
    # ------------------------------------------------------------------
    def _now_utc(self) -> datetime:
        return _parse_iso_utc(self.config.current_time)

    def _now_local(self) -> datetime:
        return _utc_to_local(self._now_utc()).replace(tzinfo=None)

    def _stamp(self) -> str:
        return _fmt_utc(self._now_utc())

    # ------------------------------------------------------------------
    # lookups
    # ------------------------------------------------------------------
    def _handoffs_for(self, session_reference: str) -> List[SessionHandoff]:
        rows = [
            handoff
            for handoff in self.config.session_handoffs.values()
            if handoff.session_reference == session_reference
        ]
        return sorted(rows, key=lambda handoff: handoff.session_revision_number)

    def _current_handoff(self, session_reference: str) -> Optional[SessionHandoff]:
        rows = self._handoffs_for(session_reference)
        return rows[-1] if rows else None

    def _revisions_for(self, reminder_reference: str) -> List[ReminderRevision]:
        rows = [
            rev
            for rev in self.config.reminder_revisions.values()
            if rev.reminder_reference == reminder_reference
        ]
        return sorted(rows, key=lambda rev: rev.version_number)

    def _current_version(self, reminder: Reminder) -> ReminderRevision:
        return self.config.reminder_revisions[
            "{}:{}".format(reminder.reminder_reference, reminder.current_version_number)
        ]

    def _attempts_for(
        self, reminder_reference: str, version_number: Optional[int] = None
    ) -> List[DeliveryAttempt]:
        rows = [
            attempt
            for attempt in self.config.delivery_attempts.values()
            if attempt.reminder_reference == reminder_reference
        ]
        if version_number is not None:
            rows = [attempt for attempt in rows if attempt.version_number == version_number]
        return sorted(rows, key=lambda attempt: (attempt.version_number, attempt.attempt_number))

    def _reminders_for_session(self, session_reference: str) -> List[Reminder]:
        rows = [
            reminder
            for reminder in self.config.reminders.values()
            if reminder.session_reference == session_reference
        ]
        return sorted(rows, key=lambda reminder: (reminder.created_at, reminder.sequence))

    def _has_attempts(self, reminder_reference: str) -> bool:
        return any(
            attempt.reminder_reference == reminder_reference
            for attempt in self.config.delivery_attempts.values()
        )

    def _is_stale(self, reminder: Reminder) -> bool:
        current = self._current_handoff(reminder.session_reference)
        if current is None:
            return True
        return (
            self._current_version(reminder).session_revision_number
            != current.session_revision_number
        )

    def _channel_fact(self, fact: MemberRosterFact, channel: str) -> Optional[ChannelFact]:
        for entry in fact.channels:
            if entry.channel == channel:
                return entry
        return None

    def _eligibility(self, fact: MemberRosterFact, channel: str) -> dict:
        entry = self._channel_fact(fact, channel)
        destination = entry.destination if entry is not None else None
        consent_state = entry.consent_state if entry is not None else None
        destination_present = bool(destination)
        if fact.membership_status != "active":
            return {
                "eligible": False,
                "reason_code": "membership_inactive",
                "detail": "Membership status is {}; only active members may be reminded.".format(
                    fact.membership_status
                ),
                "consent_state": consent_state,
                "destination_present": destination_present,
                "destination": destination,
            }
        if entry is None or consent_state != "granted":
            reason = "consent_withdrawn" if entry is not None else "channel_not_consented"
            return {
                "eligible": False,
                "reason_code": reason,
                "detail": "Consent for {} is {}; no reminder may use this channel.".format(
                    channel, consent_state or "not recorded"
                ),
                "consent_state": consent_state,
                "destination_present": destination_present,
                "destination": destination,
            }
        if not destination_present:
            return {
                "eligible": False,
                "reason_code": "missing_destination",
                "detail": "No {} destination is on file for this member.".format(channel),
                "consent_state": consent_state,
                "destination_present": False,
                "destination": None,
            }
        return {
            "eligible": True,
            "reason_code": None,
            "detail": None,
            "consent_state": consent_state,
            "destination_present": True,
            "destination": destination,
        }

    # ------------------------------------------------------------------
    # allocation and audit
    # ------------------------------------------------------------------
    def _id_taken(self, candidate: str) -> bool:
        state = self.config
        return (
            candidate in state.reminders
            or candidate in state.reminder_revisions
            or candidate in state.delivery_attempts
            or candidate in state.member_edits
            or candidate in state.reminder_events
            or candidate in state.session_handoffs
            or candidate in state.member_roster_facts
        )

    def _alloc(self, seq_field: str, prefix: str, width: int) -> str:
        seq = getattr(self.config, seq_field)
        while True:
            seq += 1
            candidate = "{}{:0{width}d}".format(prefix, seq, width=width)
            if not self._id_taken(candidate):
                setattr(self.config, seq_field, seq)
                return candidate

    def _append_event(
        self,
        event_kind: str,
        session_reference: Optional[str] = None,
        member_reference: Optional[str] = None,
        reminder_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[Dict[str, FieldChange]] = None,
    ) -> ReminderEvent:
        reference = self._alloc("event_seq", "EVT-2026-", 6)
        event = ReminderEvent(
            audit_reference=reference,
            reminder_reference=reminder_reference,
            session_reference=session_reference,
            member_reference=member_reference,
            event_kind=event_kind,
            occurred_at=self._stamp(),
            reason_code=reason_code,
            note=note,
            changed_fields=changed_fields or {},
            sequence=self.config.event_seq,
        )
        self.config.reminder_events[reference] = event
        return event

    # ------------------------------------------------------------------
    # version writing
    # ------------------------------------------------------------------
    def _add_version(
        self,
        reminder: Reminder,
        handoff: SessionHandoff,
        channel: str,
        destination: str,
        lead_minutes: int,
        member_note: Optional[str],
        snooze_local: Optional[datetime],
        supersede_reason: Optional[str],
        snapshot: EligibilitySnapshot,
    ) -> ReminderRevision:
        version_number = reminder.current_version_number + 1
        if reminder.current_version_number:
            prior = self.config.reminder_revisions[
                "{}:{}".format(reminder.reminder_reference, reminder.current_version_number)
            ]
            prior.superseded_at = self._stamp()
        derived_local = _session_start(handoff) - timedelta(minutes=lead_minutes)
        effective_local = snooze_local if snooze_local is not None else derived_local
        rev = ReminderRevision(
            revision_id="{}:{}".format(reminder.reminder_reference, version_number),
            reminder_reference=reminder.reminder_reference,
            version_number=version_number,
            session_reference=handoff.session_reference,
            session_revision_number=handoff.session_revision_number,
            event_reference=handoff.event_reference,
            session_local_date=handoff.session_local_date,
            start_local_time=handoff.start_local_time,
            location_name=handoff.location_name,
            workout_summary=handoff.workout_summary,
            channel=channel,
            destination=destination,
            lead_minutes=lead_minutes,
            derived_send_at_local=derived_local.strftime(_LOCAL_FMT),
            send_at_local=effective_local.strftime(_LOCAL_FMT),
            send_at_utc=_local_to_utc(effective_local).strftime(_UTC_FMT),
            snoozed_until_local=(
                snooze_local.strftime(_LOCAL_FMT) if snooze_local is not None else None
            ),
            member_note=member_note,
            eligibility_snapshot=snapshot,
            published_at=self._stamp(),
            supersedes_version_number=version_number - 1 if version_number > 1 else None,
            supersede_reason_code=supersede_reason,
            superseded_at=None,
        )
        self.config.reminder_revisions[rev.revision_id] = rev
        reminder.current_version_number = version_number
        return rev

    def _reminder_summary(self, reminder: Reminder) -> dict:
        rev = self._current_version(reminder)
        return {
            "reminder_reference": reminder.reminder_reference,
            "session_reference": reminder.session_reference,
            "member_reference": reminder.member_reference,
            "current_version_number": reminder.current_version_number,
            "status": reminder.status,
            "channel": rev.channel,
            "session_local_date": rev.session_local_date,
            "start_local_time": rev.start_local_time,
            "send_at_local": rev.send_at_local,
            "snoozed_until_local": rev.snoozed_until_local,
            "session_revision_number": rev.session_revision_number,
            "stale": self._is_stale(reminder),
            "withdraw_reason_code": reminder.withdraw_reason_code,
            "created_at": reminder.created_at,
        }

    def _version_echo(self, reminder: Reminder, rev: ReminderRevision) -> dict:
        return {
            "reminder_reference": reminder.reminder_reference,
            "session_reference": reminder.session_reference,
            "member_reference": reminder.member_reference,
            "current_version_number": reminder.current_version_number,
            "status": reminder.status,
            "session_revision_number": rev.session_revision_number,
            "channel": rev.channel,
            "destination": rev.destination,
            "lead_minutes": rev.lead_minutes,
            "derived_send_at_local": rev.derived_send_at_local,
            "send_at_local": rev.send_at_local,
            "send_at_utc": rev.send_at_utc,
            "snoozed_until_local": rev.snoozed_until_local,
            "member_note": rev.member_note,
            "workout_summary": rev.workout_summary,
            "stale": self._is_stale(reminder),
        }

    # === TOOL METHODS ===
    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogs and the send-instant derivation rule this desk validates against.

        Use before publishing, resending, editing or snoozing so channel, status, reason-code and
        snooze-preset values are known without guessing. Pure read with no state change.

        Returns:
            dict: channels, reminder_statuses, attempt_statuses, ineligibility_reason_codes,
            withdraw_reason_codes, snooze_preset_minutes, default_lead_minutes, time_zone_rule and
            send_derivation_rule.
        """
        return {
            "channels": list(_CHANNELS),
            "reminder_statuses": list(_REMINDER_STATUSES),
            "attempt_statuses": list(_ATTEMPT_STATUSES),
            "ineligibility_reason_codes": list(_INELIGIBILITY_REASONS),
            "withdraw_reason_codes": list(_WITHDRAW_REASONS),
            "snooze_preset_minutes": list(_SNOOZE_PRESETS),
            "default_lead_minutes": _DEFAULT_LEAD_MINUTES,
            "time_zone_rule": {
                "time_zone": "America/New_York",
                "offset_until": "2026-10-31T23:59:59-04:00",
                "offset_until_value": "-04:00",
                "offset_from": "2026-11-01T00:00:00-05:00",
                "offset_from_value": "-05:00",
            },
            "send_derivation_rule": (
                "send_at = session start (local) minus lead_minutes; a member snooze replaces the "
                "effective send instant and must be later than the desk clock and earlier than the "
                "session start"
            ),
        }

    @tool
    def record_session_handoff(
        self,
        session_reference: str,
        session_revision_number: int,
        event_reference: str,
        session_local_date: str,
        start_local_time: str,
        location_name: str,
        workout_summary: str,
        session_status: Literal["scheduled", "cancelled", "withdrawn"],
        published_at: str,
        coach_note: Optional[str] = None,
    ) -> dict:
        """Mirror one CoachDesk published session revision, or its cancellation/withdrawal.

        Stores the revision read-only. A revision number must exceed every revision already held
        for the session; otherwise the call is refused. A higher revision makes existing live
        reminders stale without rewriting them. A cancelled or withdrawn revision blocks new
        publication and withdraws reminders that have no delivery attempt yet.

        Args:
            session_reference: Opaque CoachDesk handoff key, echoed unchanged.
            session_revision_number: CoachDesk revision counter, 1-based and strictly increasing.
            event_reference: EventCalendar reference the coach cited; stored verbatim, never resolved.
            session_local_date: Session date, YYYY-MM-DD local America/New_York.
            start_local_time: Session start HH:MM (24-hour) local; anchors every send instant.
            location_name: Venue text as published, e.g. "Elmridge track".
            workout_summary: Coach workout text, stored and shown verbatim.
            session_status: scheduled, cancelled or withdrawn.
            published_at: CoachDesk publication instant, ISO 8601 with offset.
            coach_note: Optional coach text shown read-only; omit or null when none.

        Returns:
            dict: the stored revision, is_current, stale_reminder_count and
            withdrawn_reminder_references.
        """
        if not isinstance(session_reference, str) or not session_reference.strip():
            return _err(
                "invalid_request",
                "session_reference must be a non-empty CoachDesk handoff key.",
                "session_reference",
            )
        if not _is_int(session_revision_number) or session_revision_number < 1:
            return _err(
                "invalid_request",
                "session_revision_number must be a whole number of at least 1.",
                "session_revision_number",
            )
        if session_status not in _SESSION_STATUSES:
            return _err(
                "invalid_request",
                "session_status must be scheduled, cancelled or withdrawn.",
                "session_status",
            )
        parsed_date = _parse_local_date(session_local_date)
        if parsed_date is None:
            return _err(
                "invalid_request",
                "session_local_date must be a YYYY-MM-DD local date.",
                "session_local_date",
            )
        parsed_time = _parse_local_time(start_local_time)
        if parsed_time is None:
            return _err(
                "invalid_request",
                "start_local_time must be a 24-hour HH:MM local time.",
                "start_local_time",
            )
        for name, value in (
            ("event_reference", event_reference),
            ("location_name", location_name),
            ("workout_summary", workout_summary),
        ):
            if not isinstance(value, str):
                return _err("invalid_request", "{} must be a string.".format(name), name)
        if coach_note is not None and not isinstance(coach_note, str):
            return _err("invalid_request", "coach_note must be a string or null.", "coach_note")
        published = _try_iso_utc(published_at)
        if published is None:
            return _err(
                "invalid_request",
                "published_at must be an ISO 8601 instant, e.g. 2026-07-20T15:10:00Z.",
                "published_at",
            )

        existing = self._handoffs_for(session_reference)
        if existing:
            highest = existing[-1].session_revision_number
            if session_revision_number <= highest:
                return _err(
                    "revision_not_increasing",
                    "Revision {} is not greater than the current revision {} for session {}.".format(
                        session_revision_number, highest, session_reference
                    ),
                    "session_revision_number",
                )

        handoff_id = "{}@{}".format(session_reference, session_revision_number)
        if handoff_id in self.config.session_handoffs:
            return _err(
                "revision_not_increasing",
                "Revision {} for session {} is already mirrored.".format(
                    session_revision_number, session_reference
                ),
                "session_revision_number",
            )

        handoff = SessionHandoff(
            handoff_id=handoff_id,
            session_reference=session_reference,
            session_revision_number=session_revision_number,
            event_reference=event_reference,
            session_local_date=session_local_date,
            start_local_time=start_local_time,
            location_name=location_name,
            workout_summary=workout_summary,
            session_status=session_status,
            coach_note=coach_note,
            published_at=_fmt_utc(published),
            received_at=self._stamp(),
        )
        self.config.session_handoffs[handoff_id] = handoff

        stale_count = 0
        withdrawn: List[str] = []
        for reminder in self._reminders_for_session(session_reference):
            if reminder.status == "withdrawn":
                continue
            pinned = self._current_version(reminder).session_revision_number
            if pinned < session_revision_number:
                stale_count += 1
            if session_status in ("cancelled", "withdrawn"):
                if reminder.status in ("scheduled", "suppressed") and not self._has_attempts(
                    reminder.reminder_reference
                ):
                    reminder.status = "withdrawn"
                    reminder.withdrawn_at = self._stamp()
                    reminder.withdraw_reason_code = "session_cancelled"
                    reminder.withdraw_note = "Session {} was {}.".format(
                        session_reference, session_status
                    )
                    reminder.suppression_reason_code = None
                    withdrawn.append(reminder.reminder_reference)
                    self._append_event(
                        "reminder_withdrawn",
                        session_reference=session_reference,
                        member_reference=reminder.member_reference,
                        reminder_reference=reminder.reminder_reference,
                        reason_code="session_cancelled",
                        note=reminder.withdraw_note,
                    )

        self._append_event(
            "session_handoff_recorded",
            session_reference=session_reference,
            reason_code=None,
            note="Revision {} recorded with status {}.".format(
                session_revision_number, session_status
            ),
            changed_fields={
                "session_revision_number": FieldChange(
                    before=existing[-1].session_revision_number if existing else None,
                    after=session_revision_number,
                ),
                "session_status": FieldChange(
                    before=existing[-1].session_status if existing else None,
                    after=session_status,
                ),
            },
        )

        response = _handoff_public(handoff)
        response["is_current"] = True
        response["stale_reminder_count"] = stale_count
        response["withdrawn_reminder_references"] = withdrawn
        return response

    @tool
    def get_session_handoff(
        self, session_reference: str, session_revision_number: Optional[int] = None
    ) -> dict:
        """Resolve one mirrored CoachDesk session to its requested revision and earlier revisions.

        Read-only: this desk accepts no write to session date, start time, location or workout.

        Args:
            session_reference: CoachDesk handoff key, as taken from list_reminder_queue.
            session_revision_number: Specific revision to return; omit for the current (highest) one.

        Returns:
            dict: session_reference, current_revision_number, read_only, the resolved session and
            earlier_revisions in descending revision order.
        """
        if not isinstance(session_reference, str) or not session_reference.strip():
            return _err(
                "invalid_request", "session_reference must be a non-empty key.", "session_reference"
            )
        rows = self._handoffs_for(session_reference)
        if not rows:
            return _err(
                "session_not_found",
                "No session handoff is mirrored for reference {}.".format(session_reference),
                "session_reference",
            )
        current = rows[-1]
        if session_revision_number is None:
            target = current
        else:
            if not _is_int(session_revision_number):
                return _err(
                    "invalid_request",
                    "session_revision_number must be a whole number.",
                    "session_revision_number",
                )
            matches = [row for row in rows if row.session_revision_number == session_revision_number]
            if not matches:
                return _err(
                    "revision_not_found",
                    "Session {} has no mirrored revision {}; mirrored revisions are {}.".format(
                        session_reference,
                        session_revision_number,
                        [row.session_revision_number for row in rows],
                    ),
                    "session_revision_number",
                )
            target = matches[0]
        earlier = [
            _handoff_public(row)
            for row in reversed(rows)
            if row.session_revision_number < target.session_revision_number
        ]
        return {
            "session_reference": session_reference,
            "current_revision_number": current.session_revision_number,
            "read_only": True,
            "session": _handoff_public(target),
            "earlier_revisions": earlier,
        }

    @tool
    def record_member_roster_fact(
        self,
        member_reference: str,
        display_name: str,
        membership_status: Literal["active", "inactive", "lapsed"],
        channels: List[Dict[str, Union[str, None]]],
        roster_updated_at: str,
        preferred_channel: Optional[Literal["email", "sms", "push"]] = None,
    ) -> dict:
        """Mirror MemberRoster's standing, per-channel consent and destinations for one member.

        Replaces any earlier mirror for the member. Not-yet-attempted reminders of that member
        that lose eligibility are suppressed with the matching reason; delivered attempts and
        published eligibility snapshots are never rewritten.

        Args:
            member_reference: Opaque MemberRoster key, echoed unchanged.
            display_name: Member name as the membership secretary records it.
            membership_status: active, inactive or lapsed; only active members may be reminded.
            channels: Per-channel facts; each item has channel (email/sms/push), destination
                (string or null), consent_state (granted/withdrawn) and consent_recorded_at
                (ISO 8601). At least one item is required.
            roster_updated_at: When MemberRoster last changed these facts, ISO 8601.
            preferred_channel: email, sms, push or null; informational only.

        Returns:
            dict: the stored roster fact plus suppressed_reminder_references.
        """
        if not isinstance(member_reference, str) or not member_reference.strip():
            return _err(
                "invalid_request", "member_reference must be a non-empty key.", "member_reference"
            )
        if not isinstance(display_name, str):
            return _err("invalid_request", "display_name must be a string.", "display_name")
        if membership_status not in _MEMBERSHIP_STATUSES:
            return _err(
                "invalid_request",
                "membership_status must be active, inactive or lapsed.",
                "membership_status",
            )
        if not isinstance(channels, list) or not channels:
            return _err(
                "invalid_request",
                "channels must contain at least one channel fact.",
                "channels",
            )
        if preferred_channel is not None and preferred_channel not in _CHANNELS:
            return _err(
                "invalid_request", "preferred_channel must be email, sms, push or null.", "preferred_channel"
            )
        updated = _try_iso_utc(roster_updated_at)
        if updated is None:
            return _err(
                "invalid_request",
                "roster_updated_at must be an ISO 8601 instant, e.g. 2026-07-18T19:40:00Z.",
                "roster_updated_at",
            )
        parsed_channels: List[ChannelFact] = []
        seen: List[str] = []
        for index, item in enumerate(channels):
            if not isinstance(item, dict):
                return _err(
                    "invalid_request",
                    "channels[{}] must be an object with channel, destination, consent_state and "
                    "consent_recorded_at.".format(index),
                    "channels",
                )
            name = item.get("channel")
            if name not in _CHANNELS:
                return _err(
                    "invalid_request",
                    "channels[{}].channel must be email, sms or push.".format(index),
                    "channels",
                )
            if name in seen:
                return _err(
                    "invalid_request",
                    "channels has more than one fact for {}; give one entry per channel.".format(name),
                    "channels",
                )
            seen.append(name)
            destination = item.get("destination")
            if destination is not None and not isinstance(destination, str):
                return _err(
                    "invalid_request",
                    "channels[{}].destination must be a string or null.".format(index),
                    "channels",
                )
            consent_state = item.get("consent_state")
            if consent_state not in ("granted", "withdrawn"):
                return _err(
                    "invalid_request",
                    "channels[{}].consent_state must be granted or withdrawn.".format(index),
                    "channels",
                )
            recorded = _try_iso_utc(item.get("consent_recorded_at"))
            if recorded is None:
                return _err(
                    "invalid_request",
                    "channels[{}].consent_recorded_at must be an ISO 8601 instant.".format(index),
                    "channels",
                )
            parsed_channels.append(
                ChannelFact(
                    channel=name,
                    destination=destination,
                    consent_state=consent_state,
                    consent_recorded_at=_fmt_utc(recorded),
                )
            )

        fact = MemberRosterFact(
            member_reference=member_reference,
            display_name=display_name,
            membership_status=membership_status,
            channels=parsed_channels,
            preferred_channel=preferred_channel,
            roster_updated_at=_fmt_utc(updated),
            received_at=self._stamp(),
        )
        self.config.member_roster_facts[member_reference] = fact

        suppressed: List[str] = []
        for reminder in sorted(
            self.config.reminders.values(), key=lambda row: (row.created_at, row.sequence)
        ):
            if reminder.member_reference != member_reference:
                continue
            if reminder.status != "scheduled":
                continue
            if self._has_attempts(reminder.reminder_reference):
                continue
            rev = self._current_version(reminder)
            verdict = self._eligibility(fact, rev.channel)
            if verdict["eligible"]:
                continue
            reminder.status = "suppressed"
            reminder.suppression_reason_code = verdict["reason_code"]
            suppressed.append(reminder.reminder_reference)
            self._append_event(
                "reminder_suppressed",
                session_reference=reminder.session_reference,
                member_reference=member_reference,
                reminder_reference=reminder.reminder_reference,
                reason_code=verdict["reason_code"],
                note=verdict["detail"],
            )

        self._append_event(
            "roster_fact_recorded",
            member_reference=member_reference,
            note="Membership status {}; channels {}.".format(
                membership_status,
                ", ".join(
                    "{}:{}".format(entry.channel, entry.consent_state) for entry in parsed_channels
                ),
            ),
        )

        response = _fact_public(fact)
        response["suppressed_reminder_references"] = suppressed
        return response

    @tool
    def get_member_roster_fact(self, member_reference: str) -> dict:
        """Resolve one member reference to the mirrored standing, channels, consent and destinations.

        Read-only.

        Args:
            member_reference: MemberRoster key, as taken from list_reminder_queue or a reminder.

        Returns:
            dict: member_reference, display_name, membership_status, channels with destination and
            consent_state, preferred_channel, roster_updated_at and received_at.
        """
        fact = self.config.member_roster_facts.get(member_reference)
        if fact is None:
            return _err(
                "member_not_found",
                "No roster fact is mirrored for member {}.".format(member_reference),
                "member_reference",
            )
        return _fact_public(fact)

    @tool
    def check_member_eligibility(self, member_reference: str, channel: str) -> dict:
        """Check whether one member may be reminded on a chosen channel, and why not if not.

        Read-only. Evaluation order is membership status, then consent for the channel, then
        destination presence.

        Args:
            member_reference: MemberRoster key to evaluate.
            channel: email, sms or push; consent is checked for this channel only.

        Returns:
            dict: member_reference, channel, eligible, reason_code, detail, membership_status,
            consent_state and destination_present.
        """
        fact = self.config.member_roster_facts.get(member_reference)
        if fact is None:
            return _err(
                "member_not_found",
                "No roster fact is mirrored for member {}.".format(member_reference),
                "member_reference",
            )
        if channel not in _CHANNELS:
            return _err(
                "invalid_request", "channel must be email, sms or push.", "channel"
            )
        verdict = self._eligibility(fact, channel)
        return {
            "member_reference": member_reference,
            "channel": channel,
            "eligible": verdict["eligible"],
            "reason_code": verdict["reason_code"],
            "detail": verdict["detail"],
            "membership_status": fact.membership_status,
            "consent_state": verdict["consent_state"],
            "destination_present": verdict["destination_present"],
        }

    @tool
    def list_reminder_queue(
        self,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List mirrored sessions with each addressed member's eligibility and reminder coverage.

        Entry point needing no prior identifier: use it to find a session reference or a missing,
        stale, suppressed or withdrawn reminder. Read-only.

        Args:
            date_from: Earliest session_local_date to include, YYYY-MM-DD local; omit for no bound.
            date_to: Latest session_local_date to include, YYYY-MM-DD local; omit for no bound.
            limit: Maximum sessions to return, default 50.
            offset: Number of sessions to skip, default 0.

        Returns:
            dict: total, limit, offset and sessions ordered by date then start time, each with its
            current revision, status and one coverage row per mirrored member.
        """
        low = None
        if date_from is not None:
            low = _parse_local_date(date_from)
            if low is None:
                return _err(
                    "invalid_request", "date_from must be a YYYY-MM-DD local date.", "date_from"
                )
        high = None
        if date_to is not None:
            high = _parse_local_date(date_to)
            if high is None:
                return _err(
                    "invalid_request", "date_to must be a YYYY-MM-DD local date.", "date_to"
                )
        if low is not None and high is not None and low > high:
            return _err(
                "invalid_request", "date_from must not be later than date_to.", "date_from"
            )
        if not _is_int(limit) or limit < 1:
            return _err("invalid_request", "limit must be a whole number of at least 1.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_request", "offset must be a whole number of at least 0.", "offset")

        references: List[str] = []
        for handoff in sorted(
            self.config.session_handoffs.values(),
            key=lambda row: (row.session_reference, row.session_revision_number),
        ):
            if handoff.session_reference not in references:
                references.append(handoff.session_reference)

        sessions: List[dict] = []
        for reference in references:
            current = self._current_handoff(reference)
            if current is None:
                continue
            session_date = _parse_local_date(current.session_local_date)
            if low is not None and (session_date is None or session_date < low):
                continue
            if high is not None and (session_date is None or session_date > high):
                continue
            rows = self._reminders_for_session(reference)
            members: List[dict] = []
            for mref in sorted(self.config.member_roster_facts):
                fact = self.config.member_roster_facts[mref]
                mine = [row for row in rows if row.member_reference == mref]
                live = [row for row in mine if row.status != "withdrawn"]
                chosen = live[-1] if live else (mine[-1] if mine else None)
                channel = fact.preferred_channel
                if channel is None:
                    granted = [
                        entry.channel
                        for entry in fact.channels
                        if entry.consent_state == "granted" and entry.destination
                    ]
                    channel = granted[0] if granted else (
                        fact.channels[0].channel if fact.channels else "email"
                    )
                verdict = self._eligibility(fact, channel)
                if chosen is None:
                    members.append(
                        {
                            "member_reference": mref,
                            "display_name": fact.display_name,
                            "reminder_reference": None,
                            "current_version_number": None,
                            "status": None,
                            "stale": False,
                            "coverage": "not_reminded",
                            "eligibility": {
                                "channel": channel,
                                "eligible": verdict["eligible"],
                                "reason_code": verdict["reason_code"],
                            },
                        }
                    )
                    continue
                stale = self._is_stale(chosen)
                if chosen.status == "withdrawn":
                    coverage = "withdrawn"
                elif chosen.status == "suppressed":
                    coverage = "suppressed"
                elif stale:
                    coverage = "stale"
                else:
                    coverage = "published"
                members.append(
                    {
                        "member_reference": mref,
                        "display_name": fact.display_name,
                        "reminder_reference": chosen.reminder_reference,
                        "current_version_number": chosen.current_version_number,
                        "status": chosen.status,
                        "stale": stale,
                        "coverage": coverage,
                        "eligibility": {
                            "channel": channel,
                            "eligible": verdict["eligible"],
                            "reason_code": verdict["reason_code"],
                        },
                    }
                )
            sessions.append(
                {
                    "session_reference": reference,
                    "current_revision_number": current.session_revision_number,
                    "session_status": current.session_status,
                    "session_local_date": current.session_local_date,
                    "start_local_time": current.start_local_time,
                    "location_name": current.location_name,
                    "workout_summary": current.workout_summary,
                    "addressed_member_count": len(members),
                    "members": members,
                }
            )

        sessions.sort(
            key=lambda row: (row["session_local_date"], row["start_local_time"], row["session_reference"])
        )
        total = len(sessions)
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "sessions": sessions[offset : offset + limit],
        }

    @tool
    def publish_reminder(
        self,
        session_reference: str,
        member_reference: str,
        channel: Literal["email", "sms", "push"],
        lead_minutes: Optional[int] = None,
        member_note: Optional[str] = None,
    ) -> dict:
        """Publish one member's reminder against the session's current revision.

        The send instant is derived as the session start minus the lead time in America/New_York
        and stored in local and UTC form. Eligibility, a scheduled session, the absence of a live
        reminder for the pair and a send instant later than the desk clock are required; any
        failure refuses without changing state.

        Args:
            session_reference: Mirrored CoachDesk handoff key, from list_reminder_queue.
            member_reference: MemberRoster key of the member to remind.
            channel: email, sms or push; consent and destination are checked for this channel only.
            lead_minutes: Minutes before the session start, default 30 when omitted.
            member_note: Optional note stored on the version for the member; omit or null when none.

        Returns:
            dict: reminder_reference, status, pinned session revision, channel, destination, lead,
            derived and effective send instants, workout summary and stale flag.
        """
        handoff = self._current_handoff(session_reference) if isinstance(session_reference, str) else None
        if handoff is None:
            return _err(
                "session_not_found",
                "No session handoff is mirrored for reference {}.".format(session_reference),
                "session_reference",
            )
        fact = self.config.member_roster_facts.get(member_reference)
        if fact is None:
            return _err(
                "member_not_found",
                "No roster fact is mirrored for member {}.".format(member_reference),
                "member_reference",
            )
        if channel not in _CHANNELS:
            return _err("invalid_request", "channel must be email, sms or push.", "channel")
        if lead_minutes is None:
            lead = _DEFAULT_LEAD_MINUTES
        elif not _is_int(lead_minutes) or lead_minutes < 0 or lead_minutes > 10080:
            return _err(
                "invalid_request",
                "lead_minutes must be a whole number of minutes between 0 and 10080.",
                "lead_minutes",
            )
        else:
            lead = lead_minutes
        if member_note is not None and not isinstance(member_note, str):
            return _err("invalid_request", "member_note must be a string or null.", "member_note")
        if handoff.session_status != "scheduled":
            return _err(
                "session_cancelled",
                "Session {} is {}; no reminder may be published for it.".format(
                    session_reference, handoff.session_status
                ),
                "session_reference",
            )
        verdict = self._eligibility(fact, channel)
        if not verdict["eligible"]:
            return _err(
                verdict["reason_code"],
                "Member {} cannot be reminded on {}: {}".format(
                    member_reference, channel, verdict["detail"]
                ),
                "member_reference",
            )
        for row in self._reminders_for_session(session_reference):
            if row.member_reference != member_reference:
                continue
            if row.status != "withdrawn":
                return _err(
                    "reminder_already_exists",
                    "Reminder {} already covers member {} for session {}; use republish_reminder or "
                    "withdraw_reminder first.".format(
                        row.reminder_reference, member_reference, session_reference
                    ),
                    "member_reference",
                )
        derived_local = _session_start(handoff) - timedelta(minutes=lead)
        if derived_local <= self._now_local():
            return _err(
                "send_instant_in_past",
                "A {}-minute lead puts the send at {} local, which is not after the current time {}; "
                "choose a shorter lead.".format(
                    lead, derived_local.strftime(_LOCAL_FMT), self._now_local().strftime(_LOCAL_FMT)
                ),
                "lead_minutes",
            )

        reference = self._alloc("reminder_seq", "RMD-2026-", 4)
        reminder = Reminder(
            reminder_reference=reference,
            session_reference=session_reference,
            member_reference=member_reference,
            current_version_number=0,
            status="scheduled",
            created_at=self._stamp(),
            sequence=self.config.reminder_seq,
        )
        self.config.reminders[reference] = reminder
        rev = self._add_version(
            reminder=reminder,
            handoff=handoff,
            channel=channel,
            destination=verdict["destination"],
            lead_minutes=lead,
            member_note=member_note,
            snooze_local=None,
            supersede_reason=None,
            snapshot=EligibilitySnapshot(
                membership_status=fact.membership_status,
                consent_state=verdict["consent_state"],
                destination_present=verdict["destination_present"],
            ),
        )
        for row in self._reminders_for_session(session_reference):
            if row.member_reference != member_reference:
                continue
            if row.status == "withdrawn" and row.superseded_by_reminder_reference is None:
                row.superseded_by_reminder_reference = reference
        self._append_event(
            "reminder_published",
            session_reference=session_reference,
            member_reference=member_reference,
            reminder_reference=reference,
            note="Version 1 published on {}.".format(channel),
        )

        response = self._version_echo(reminder, rev)
        response["created_at"] = reminder.created_at
        return response

    @tool
    def republish_reminder(self, reminder_reference: str, session_revision_number: int) -> dict:
        """Issue the next version of an existing reminder against the session's current revision.

        Carries the member's channel, destination, lead time and note forward and re-derives the
        send instant. A snooze is kept only while it is still later than the desk clock and earlier
        than the new start; otherwise it is cleared and the clearing recorded. Earlier versions and
        delivery attempts stay readable.

        Args:
            reminder_reference: Reminder to reissue, from list_reminders or publish_reminder.
            session_revision_number: The revision read from get_session_handoff; it must equal the
                session's current revision.

        Returns:
            dict: the new version, supersede reason, whether a snooze was cleared, the superseded
            previous version and the current stale flag.
        """
        reminder = self.config.reminders.get(reminder_reference)
        if reminder is None:
            return _err(
                "reminder_not_found",
                "No reminder exists with reference {}.".format(reminder_reference),
                "reminder_reference",
            )
        if reminder.status == "withdrawn":
            return _err(
                "reminder_withdrawn",
                "Reminder {} is withdrawn; publish a fresh reminder instead.".format(
                    reminder_reference
                ),
                "reminder_reference",
            )
        if not _is_int(session_revision_number):
            return _err(
                "invalid_request",
                "session_revision_number must be a whole number.",
                "session_revision_number",
            )
        handoff = self._current_handoff(reminder.session_reference)
        if handoff is None:
            return _err(
                "session_not_found",
                "No session handoff is mirrored for reference {}.".format(
                    reminder.session_reference
                ),
                "session_reference",
            )
        if handoff.session_revision_number != session_revision_number:
            return _err(
                "revision_not_current",
                "Revision {} is not the current revision of session {} (current {}).".format(
                    session_revision_number,
                    reminder.session_reference,
                    handoff.session_revision_number,
                ),
                "session_revision_number",
            )
        if handoff.session_status != "scheduled":
            return _err(
                "session_cancelled",
                "Session {} is {}; reminders cannot be republished for it.".format(
                    reminder.session_reference, handoff.session_status
                ),
                "reminder_reference",
            )
        prior = self._current_version(reminder)
        fact = self.config.member_roster_facts.get(reminder.member_reference)
        if fact is None:
            return _err(
                "member_not_found",
                "No roster fact is mirrored for member {}.".format(reminder.member_reference),
                "member_reference",
            )
        verdict = self._eligibility(fact, prior.channel)
        if not verdict["eligible"]:
            return _err(
                verdict["reason_code"],
                "Member {} cannot be reminded on {}: {}".format(
                    reminder.member_reference, prior.channel, verdict["detail"]
                ),
                "member_reference",
            )
        derived_local = _session_start(handoff) - timedelta(minutes=prior.lead_minutes)
        now_local = self._now_local()
        if derived_local <= now_local:
            return _err(
                "send_instant_in_past",
                "The {}-minute lead puts the send at {} local, which is not after the current time {}.".format(
                    prior.lead_minutes,
                    derived_local.strftime(_LOCAL_FMT),
                    now_local.strftime(_LOCAL_FMT),
                ),
                "lead_minutes",
            )
        snooze_local = None
        if prior.snoozed_until_local:
            candidate = _parse_local_minute(prior.snoozed_until_local)
            if candidate is not None and now_local < candidate < _session_start(handoff):
                snooze_local = candidate
        snooze_cleared = bool(prior.snoozed_until_local) and snooze_local is None
        stale = prior.session_revision_number != handoff.session_revision_number
        if reminder.status == "suppressed":
            reason = "eligibility_restored"
        elif stale:
            reason = "session_revised"
        else:
            reason = "corrected_publication"
        rev = self._add_version(
            reminder=reminder,
            handoff=handoff,
            channel=prior.channel,
            destination=verdict["destination"],
            lead_minutes=prior.lead_minutes,
            member_note=prior.member_note,
            snooze_local=snooze_local,
            supersede_reason=reason,
            snapshot=EligibilitySnapshot(
                membership_status=fact.membership_status,
                consent_state=verdict["consent_state"],
                destination_present=verdict["destination_present"],
            ),
        )
        reminder.status = "scheduled"
        reminder.suppression_reason_code = None
        self._append_event(
            "reminder_republished",
            session_reference=reminder.session_reference,
            member_reference=reminder.member_reference,
            reminder_reference=reminder.reminder_reference,
            reason_code="snooze_cleared" if snooze_cleared else reason,
            note="Version {} published against session revision {}.".format(
                rev.version_number, handoff.session_revision_number
            ),
            changed_fields={
                "session_revision_number": FieldChange(
                    before=prior.session_revision_number, after=handoff.session_revision_number
                ),
                "workout_summary": FieldChange(
                    before=prior.workout_summary, after=handoff.workout_summary
                ),
                "send_at_local": FieldChange(before=prior.send_at_local, after=rev.send_at_local),
            },
        )
        response = self._version_echo(reminder, rev)
        response["supersede_reason_code"] = reason
        response["snooze_cleared"] = snooze_cleared
        response["previous_version"] = {
            "version_number": prior.version_number,
            "session_revision_number": prior.session_revision_number,
            "workout_summary": prior.workout_summary,
            "send_at_local": prior.send_at_local,
            "superseded_at": prior.superseded_at,
        }
        return response

    # ------------------------------------------------------------------
    # delivery helpers
    # ------------------------------------------------------------------
    def _record_attempt(
        self,
        reminder: Reminder,
        status: str,
        channel: str,
        destination: str,
        sent_at_local: datetime,
        provider_message_reference: Optional[str],
        failure_reason_code: Optional[str],
    ) -> DeliveryAttempt:
        rev = self._current_version(reminder)
        prior = self._attempts_for(reminder.reminder_reference, rev.version_number)
        reference = self._alloc("attempt_seq", "ATT-2026-", 6)
        attempt = DeliveryAttempt(
            attempt_reference=reference,
            reminder_reference=reminder.reminder_reference,
            version_number=rev.version_number,
            attempt_number=(prior[-1].attempt_number + 1) if prior else 1,
            channel=channel,
            destination_used=destination,
            sent_at_local=sent_at_local.strftime(_LOCAL_FMT),
            status=status,
            provider_message_reference=provider_message_reference,
            failure_reason_code=failure_reason_code,
            recorded_at=self._stamp(),
        )
        self.config.delivery_attempts[reference] = attempt
        reminder.status = status if status in ("delivered", "bounced", "failed") else "sent"
        return attempt

    def _attempt_echo(self, reminder: Reminder, attempt: DeliveryAttempt) -> dict:
        response = _attempt_public(attempt)
        response["reminder_status"] = reminder.status
        return response

    def _pre_send_block(self, reminder: Reminder) -> Optional[dict]:
        """Shared refusal for any attempt on a reminder: withdrawn, suppressed, stale, consent."""
        if reminder.status == "withdrawn":
            return _err(
                "reminder_withdrawn",
                "Reminder {} is withdrawn; no attempt may be recorded for it.".format(
                    reminder.reminder_reference
                ),
                "reminder_reference",
            )
        if reminder.status == "suppressed":
            return _err(
                "reminder_suppressed",
                "Reminder {} is suppressed ({}); republish it after eligibility is restored.".format(
                    reminder.reminder_reference, reminder.suppression_reason_code
                ),
                "reminder_reference",
            )
        rev = self._current_version(reminder)
        handoff = self._current_handoff(reminder.session_reference)
        if handoff is None or rev.session_revision_number != handoff.session_revision_number:
            return _err(
                "reminder_stale",
                "Reminder {} pins session revision {} but the current revision is {}; republish "
                "before recording a send.".format(
                    reminder.reminder_reference,
                    rev.session_revision_number,
                    handoff.session_revision_number if handoff else "unavailable",
                ),
                "reminder_reference",
            )
        if handoff.session_status != "scheduled":
            return _err(
                "session_cancelled",
                "Session {} is {}; no attempt may be recorded for its reminders.".format(
                    reminder.session_reference, handoff.session_status
                ),
                "reminder_reference",
            )
        fact = self.config.member_roster_facts.get(reminder.member_reference)
        if fact is None:
            return _err(
                "member_not_found",
                "No roster fact is mirrored for member {}.".format(reminder.member_reference),
                "member_reference",
            )
        verdict = self._eligibility(fact, rev.channel)
        if not verdict["eligible"]:
            return _err(
                verdict["reason_code"],
                "Member {} cannot be sent to on {}: {}".format(
                    reminder.member_reference, rev.channel, verdict["detail"]
                ),
                "member_reference",
            )
        return None

    @tool
    def record_delivery_result(
        self,
        reminder_reference: str,
        status: Literal["queued", "sent", "delivered", "bounced", "failed"],
        sent_at_local: str,
        provider_message_reference: Optional[str] = None,
        failure_reason_code: Optional[str] = None,
    ) -> dict:
        """Record what happened to one attempt of one reminder version.

        The only way a queued, sent, delivered, bounced or failed verdict becomes visible. A send is
        refused for a withdrawn, suppressed or stale reminder, or when the member's current mirror
        no longer grants consent or a destination for the version's channel.

        Args:
            reminder_reference: Reminder whose attempt is being recorded.
            status: Attempt verdict: queued, sent, delivered, bounced or failed.
            sent_at_local: Local instant handed to the channel, YYYY-MM-DDTHH:MM America/New_York.
            provider_message_reference: Optional carrier or provider message identifier.
            failure_reason_code: Short reason for a bounced or failed attempt, e.g. invalid_number.

        Returns:
            dict: the attempt with its reference, version, attempt number, channel, destination
            used, verdict, recorded_at and the reminder's resulting status.
        """
        reminder = self.config.reminders.get(reminder_reference)
        if reminder is None:
            return _err(
                "reminder_not_found",
                "No reminder exists with reference {}.".format(reminder_reference),
                "reminder_reference",
            )
        if status not in _ATTEMPT_STATUSES:
            return _err(
                "invalid_request",
                "status must be one of {}.".format(", ".join(_ATTEMPT_STATUSES)),
                "status",
            )
        sent_local = _parse_local_minute(sent_at_local)
        if sent_local is None:
            return _err(
                "invalid_request",
                "sent_at_local must be YYYY-MM-DDTHH:MM local, e.g. 2026-07-23T18:00.",
                "sent_at_local",
            )
        for name, value in (
            ("provider_message_reference", provider_message_reference),
            ("failure_reason_code", failure_reason_code),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_request", "{} must be a string or null.".format(name), name)
        blocked = self._pre_send_block(reminder)
        if blocked is not None:
            return blocked
        rev = self._current_version(reminder)
        prior_status = reminder.status
        attempt = self._record_attempt(
            reminder=reminder,
            status=status,
            channel=rev.channel,
            destination=rev.destination,
            sent_at_local=sent_local,
            provider_message_reference=provider_message_reference,
            failure_reason_code=failure_reason_code,
        )
        self._append_event(
            "delivery_recorded",
            session_reference=reminder.session_reference,
            member_reference=reminder.member_reference,
            reminder_reference=reminder.reminder_reference,
            reason_code=failure_reason_code,
            note="Attempt {} on {} returned {}.".format(
                attempt.attempt_number, attempt.channel, status
            ),
            changed_fields={"status": FieldChange(before=prior_status, after=reminder.status)},
        )
        return self._attempt_echo(reminder, attempt)

    @tool
    def resend_reminder(
        self,
        reminder_reference: str,
        status: Literal["queued", "sent", "delivered", "bounced", "failed"],
        sent_at_local: str,
        channel: Optional[Literal["email", "sms", "push"]] = None,
        failure_reason_code: Optional[str] = None,
    ) -> dict:
        """Make a fresh attempt for the same reminder version after a bounce or failure.

        Only a reminder whose current status is bounced or failed may be resent. The chosen channel
        needs granted consent and a destination on the current roster mirror; the version's channel
        is reused when none is given.

        Args:
            reminder_reference: Reminder to resend; must currently be bounced or failed.
            status: Verdict of this attempt: queued, sent, delivered, bounced or failed.
            sent_at_local: Local instant of the retry, YYYY-MM-DDTHH:MM America/New_York.
            channel: email, sms or push; omit to reuse the reminder version's channel.
            failure_reason_code: Short reason when the retry also bounces or fails.

        Returns:
            dict: the new attempt with its reference, attempt number, channel, destination used,
            verdict, recorded_at and the reminder's resulting status.
        """
        reminder = self.config.reminders.get(reminder_reference)
        if reminder is None:
            return _err(
                "reminder_not_found",
                "No reminder exists with reference {}.".format(reminder_reference),
                "reminder_reference",
            )
        if status not in _ATTEMPT_STATUSES:
            return _err(
                "invalid_request",
                "status must be one of {}.".format(", ".join(_ATTEMPT_STATUSES)),
                "status",
            )
        sent_local = _parse_local_minute(sent_at_local)
        if sent_local is None:
            return _err(
                "invalid_request",
                "sent_at_local must be YYYY-MM-DDTHH:MM local, e.g. 2026-07-23T18:05.",
                "sent_at_local",
            )
        if channel is not None and channel not in _CHANNELS:
            return _err("invalid_request", "channel must be email, sms or push.", "channel")
        if failure_reason_code is not None and not isinstance(failure_reason_code, str):
            return _err(
                "invalid_request", "failure_reason_code must be a string or null.", "failure_reason_code"
            )
        blocked = self._pre_send_block(reminder)
        if blocked is not None:
            return blocked
        if reminder.status not in ("bounced", "failed"):
            return _err(
                "resend_not_permitted",
                "Reminder {} has status {}; a resend is only allowed after a bounced or failed "
                "attempt.".format(reminder.reminder_reference, reminder.status),
                "reminder_reference",
            )
        rev = self._current_version(reminder)
        target = channel if channel is not None else rev.channel
        fact = self.config.member_roster_facts[reminder.member_reference]
        verdict = self._eligibility(fact, target)
        if not verdict["eligible"]:
            return _err(
                verdict["reason_code"],
                "Member {} cannot be sent to on {}: {}".format(
                    reminder.member_reference, target, verdict["detail"]
                ),
                "channel",
            )
        prior_failure = reminder.status
        attempt = self._record_attempt(
            reminder=reminder,
            status=status,
            channel=target,
            destination=verdict["destination"],
            sent_at_local=sent_local,
            provider_message_reference=None,
            failure_reason_code=failure_reason_code,
        )
        self._append_event(
            "resend_attempted",
            session_reference=reminder.session_reference,
            member_reference=reminder.member_reference,
            reminder_reference=reminder.reminder_reference,
            reason_code=prior_failure,
            note="Attempt {} retried on {} after {}.".format(
                attempt.attempt_number, target, prior_failure
            ),
            changed_fields={
                "status": FieldChange(before=prior_failure, after=reminder.status),
                "channel": FieldChange(before=rev.channel, after=target),
            },
        )
        return self._attempt_echo(reminder, attempt)

    @tool
    def withdraw_reminder(
        self,
        reminder_reference: str,
        reason_code: Literal[
            "wrong_member", "wrong_session", "duplicate", "member_request", "session_cancelled"
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Retire a reminder published to the wrong member, session or duplicated, keeping evidence.

        The reminder and every version and delivery attempt stay readable as withdrawn. After
        withdrawal a fresh publish_reminder for the same member and session is permitted and fills
        this record's superseded_by_reminder_reference.

        Args:
            reminder_reference: Reminder to retire.
            reason_code: wrong_member, wrong_session, duplicate, member_request or session_cancelled.
            note: Optional explanation stored with the withdrawal; omit or null when none.

        Returns:
            dict: the reminder identity, status withdrawn, withdrawn_at, reason, note, current
            version number, superseded_by_reminder_reference and delivery_attempts_retained.
        """
        reminder = self.config.reminders.get(reminder_reference)
        if reminder is None:
            return _err(
                "reminder_not_found",
                "No reminder exists with reference {}.".format(reminder_reference),
                "reminder_reference",
            )
        if reason_code not in _WITHDRAW_REASONS:
            return _err(
                "invalid_request",
                "reason_code must be one of {}.".format(", ".join(_WITHDRAW_REASONS)),
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _err("invalid_request", "note must be a string or null.", "note")
        if reminder.status == "withdrawn":
            return _err(
                "reminder_withdrawn",
                "Reminder {} is already withdrawn.".format(reminder_reference),
                "reminder_reference",
            )
        prior_status = reminder.status
        reminder.status = "withdrawn"
        reminder.withdrawn_at = self._stamp()
        reminder.withdraw_reason_code = reason_code
        reminder.withdraw_note = note
        reminder.suppression_reason_code = None
        self._append_event(
            "reminder_withdrawn",
            session_reference=reminder.session_reference,
            member_reference=reminder.member_reference,
            reminder_reference=reminder.reminder_reference,
            reason_code=reason_code,
            note=note,
            changed_fields={"status": FieldChange(before=prior_status, after="withdrawn")},
        )
        return {
            "reminder_reference": reminder.reminder_reference,
            "session_reference": reminder.session_reference,
            "member_reference": reminder.member_reference,
            "status": reminder.status,
            "withdrawn_at": reminder.withdrawn_at,
            "withdraw_reason_code": reminder.withdraw_reason_code,
            "withdraw_note": reminder.withdraw_note,
            "current_version_number": reminder.current_version_number,
            "superseded_by_reminder_reference": reminder.superseded_by_reminder_reference,
            "delivery_attempts_retained": len(self._attempts_for(reminder.reminder_reference)),
        }

    # ------------------------------------------------------------------
    # member self-service
    # ------------------------------------------------------------------
    def _append_edit(
        self,
        reminder: Reminder,
        edit_kind: str,
        changed_fields: Dict[str, FieldChange],
        snooze_until_local: Optional[str],
        edit_note: Optional[str],
    ) -> MemberReminderEdit:
        reference = self._alloc("edit_seq", "EDT-2026-", 6)
        edit = MemberReminderEdit(
            edit_reference=reference,
            reminder_reference=reminder.reminder_reference,
            version_number=reminder.current_version_number,
            member_reference=reminder.member_reference,
            edit_kind=edit_kind,
            changed_fields=changed_fields,
            snooze_until_local=snooze_until_local,
            edited_at=self._stamp(),
            edit_note=edit_note,
        )
        self.config.member_edits[reference] = edit
        return edit

    def _member_block(self, reminder: Reminder) -> Optional[dict]:
        """Shared refusal for member self-service on a reminder."""
        if reminder.status == "withdrawn":
            return _err(
                "reminder_withdrawn",
                "Reminder {} is withdrawn and can no longer be changed.".format(
                    reminder.reminder_reference
                ),
                "reminder_reference",
            )
        if reminder.status == "suppressed":
            return _err(
                "reminder_suppressed",
                "Reminder {} is suppressed ({}); it can no longer be changed.".format(
                    reminder.reminder_reference, reminder.suppression_reason_code
                ),
                "reminder_reference",
            )
        handoff = self._current_handoff(reminder.session_reference)
        if handoff is None:
            return _err(
                "session_not_found",
                "No session handoff is mirrored for reference {}.".format(
                    reminder.session_reference
                ),
                "session_reference",
            )
        if self._is_stale(reminder):
            return _err(
                "reminder_stale",
                "Reminder {} pins an older session revision; wait for the coordinator to republish "
                "it against revision {}.".format(
                    reminder.reminder_reference, handoff.session_revision_number
                ),
                "reminder_reference",
            )
        if handoff.session_status != "scheduled":
            return _err(
                "session_cancelled",
                "Session {} is {}; its reminders can no longer be changed.".format(
                    reminder.session_reference, handoff.session_status
                ),
                "reminder_reference",
            )
        return None

    @tool
    def edit_my_reminder(
        self,
        reminder_reference: str,
        member_reference: str,
        channel: Optional[Literal["email", "sms", "push"]] = None,
        destination: Optional[str] = None,
        lead_minutes: Optional[int] = None,
        member_note: Optional[str] = None,
    ) -> dict:
        """Change the channel, destination, lead time or note on the acting member's own reminder.

        Only the owning member may edit, and only her reminder changes: the coach's session date,
        start time, location and workout stay as mirrored. A new version is written and the earlier
        version stays readable with its supersede reason.

        Args:
            reminder_reference: The member's own reminder, from list_reminders filtered by her key.
            member_reference: The acting member's MemberRoster key; must match the reminder owner.
            channel: email, sms or push; it must have granted consent and a destination on file.
            destination: New address, E.164 number or device reference for the channel.
            lead_minutes: New lead time in minutes before the session start, 0 to 10080.
            member_note: Replacement note; an empty string clears it.

        Returns:
            dict: the new version with channel, destination, lead, derived and effective send
            instants, snooze state, supersede reason and the superseded previous version.
        """
        reminder = self.config.reminders.get(reminder_reference)
        if reminder is None:
            return _err(
                "reminder_not_found",
                "No reminder exists with reference {}.".format(reminder_reference),
                "reminder_reference",
            )
        if reminder.member_reference != member_reference:
            return _err(
                "not_your_reminder",
                "Reminder {} belongs to a different member.".format(reminder_reference),
                "member_reference",
            )
        if channel is not None and channel not in _CHANNELS:
            return _err("invalid_request", "channel must be email, sms or push.", "channel")
        if destination is not None and not isinstance(destination, str):
            return _err("invalid_request", "destination must be a string.", "destination")
        if lead_minutes is not None and (
            not _is_int(lead_minutes) or lead_minutes < 0 or lead_minutes > 10080
        ):
            return _err(
                "invalid_request",
                "lead_minutes must be a whole number of minutes between 0 and 10080.",
                "lead_minutes",
            )
        if member_note is not None and not isinstance(member_note, str):
            return _err("invalid_request", "member_note must be a string.", "member_note")
        if channel is None and destination is None and lead_minutes is None and member_note is None:
            return _err(
                "invalid_request",
                "Supply at least one of channel, destination, lead_minutes or member_note.",
                None,
            )
        blocked = self._member_block(reminder)
        if blocked is not None:
            return blocked
        handoff = self._current_handoff(reminder.session_reference)
        fact = self.config.member_roster_facts.get(reminder.member_reference)
        if fact is None:
            return _err(
                "member_not_found",
                "No roster fact is mirrored for member {}.".format(reminder.member_reference),
                "member_reference",
            )
        prior = self._current_version(reminder)
        target_channel = channel if channel is not None else prior.channel
        verdict = self._eligibility(fact, target_channel)
        if not verdict["eligible"]:
            return _err(
                verdict["reason_code"],
                "Channel {} cannot be used: {}".format(target_channel, verdict["detail"]),
                "channel",
            )
        if destination is not None:
            if not destination.strip():
                return _err(
                    "missing_destination",
                    "destination must not be empty; give the address, number or device reference.",
                    "destination",
                )
            target_destination = destination
        elif channel is not None and channel != prior.channel:
            target_destination = verdict["destination"]
        else:
            target_destination = prior.destination
        target_lead = lead_minutes if lead_minutes is not None else prior.lead_minutes
        if member_note is None:
            target_note = prior.member_note
        elif member_note == "":
            target_note = None
        else:
            target_note = member_note
        derived_local = _session_start(handoff) - timedelta(minutes=target_lead)
        now_local = self._now_local()
        if derived_local <= now_local:
            return _err(
                "send_instant_in_past",
                "A {}-minute lead puts the send at {} local, which is not after the current time {}.".format(
                    target_lead, derived_local.strftime(_LOCAL_FMT), now_local.strftime(_LOCAL_FMT)
                ),
                "lead_minutes",
            )
        snooze_local = None
        snooze_cleared = False
        if prior.snoozed_until_local:
            candidate = _parse_local_minute(prior.snoozed_until_local)
            if candidate is not None and derived_local < candidate < _session_start(handoff):
                snooze_local = candidate
            else:
                snooze_cleared = True
        changed: Dict[str, FieldChange] = {}
        if target_channel != prior.channel:
            changed["channel"] = FieldChange(before=prior.channel, after=target_channel)
        if target_destination != prior.destination:
            changed["destination"] = FieldChange(
                before=prior.destination, after=target_destination
            )
        if target_lead != prior.lead_minutes:
            changed["lead_minutes"] = FieldChange(
                before=prior.lead_minutes, after=target_lead
            )
        if target_note != prior.member_note:
            changed["member_note"] = FieldChange(before=prior.member_note, after=target_note)
        if snooze_cleared:
            changed["snoozed_until_local"] = FieldChange(
                before=prior.snoozed_until_local, after=None
            )
        if target_channel != prior.channel:
            kind = "channel_change"
        elif target_destination != prior.destination:
            kind = "destination_change"
        elif target_lead != prior.lead_minutes:
            kind = "lead_time_change"
        else:
            kind = "note"
        rev = self._add_version(
            reminder=reminder,
            handoff=handoff,
            channel=target_channel,
            destination=target_destination,
            lead_minutes=target_lead,
            member_note=target_note,
            snooze_local=snooze_local,
            supersede_reason="member_edit",
            snapshot=prior.eligibility_snapshot,
        )
        self._append_edit(
            reminder=reminder,
            edit_kind=kind,
            changed_fields=changed,
            snooze_until_local=rev.snoozed_until_local,
            edit_note="Member changed {}{}.".format(
                kind.replace("_", " "), " and cleared the snooze" if snooze_cleared else ""
            ),
        )
        self._append_event(
            "member_edited",
            session_reference=reminder.session_reference,
            member_reference=reminder.member_reference,
            reminder_reference=reminder.reminder_reference,
            reason_code=kind,
            note="Member edit wrote version {}.".format(rev.version_number),
            changed_fields=changed,
        )
        response = self._version_echo(reminder, rev)
        response["session_local_date"] = rev.session_local_date
        response["start_local_time"] = rev.start_local_time
        response["location_name"] = rev.location_name
        response["supersede_reason_code"] = rev.supersede_reason_code
        response["snooze_cleared"] = snooze_cleared
        response["previous_version"] = {
            "version_number": prior.version_number,
            "channel": prior.channel,
            "lead_minutes": prior.lead_minutes,
            "send_at_local": prior.send_at_local,
            "superseded_at": prior.superseded_at,
        }
        return response

    @tool
    def snooze_my_reminder(
        self,
        reminder_reference: str,
        member_reference: str,
        preset_minutes: Optional[int] = None,
        snooze_until_local: Optional[str] = None,
        clear_snooze: Optional[bool] = None,
    ) -> dict:
        """Snooze the acting member's own reminder, or clear an existing snooze.

        Supply exactly one of preset_minutes, snooze_until_local or clear_snooze. A snooze must be
        later than the desk clock and earlier than the session start; it changes only this member's
        send instant, never the coach's session or other members' reminders.

        Args:
            reminder_reference: The member's own reminder to snooze or unsnooze.
            member_reference: The acting member's MemberRoster key; must match the reminder owner.
            preset_minutes: 5, 10, 15 or 30 minutes after the desk clock.
            snooze_until_local: Explicit target, YYYY-MM-DDTHH:MM local America/New_York.
            clear_snooze: true to remove an existing snooze and restore the derived send instant.

        Returns:
            dict: the new version with snooze state, effective and derived send instants, the
            supersede reason and the superseded previous version.
        """
        reminder = self.config.reminders.get(reminder_reference)
        if reminder is None:
            return _err(
                "reminder_not_found",
                "No reminder exists with reference {}.".format(reminder_reference),
                "reminder_reference",
            )
        if reminder.member_reference != member_reference:
            return _err(
                "not_your_reminder",
                "Reminder {} belongs to a different member.".format(reminder_reference),
                "member_reference",
            )
        if clear_snooze is not None and not isinstance(clear_snooze, bool):
            return _err("invalid_request", "clear_snooze must be true or false.", "clear_snooze")
        clear = clear_snooze is True
        supplied = [
            value
            for value in (preset_minutes, snooze_until_local, True if clear else None)
            if value is not None
        ]
        if len(supplied) != 1:
            return _err(
                "invalid_request",
                "Supply exactly one of preset_minutes, snooze_until_local or clear_snooze=true.",
                None,
            )
        if preset_minutes is not None and (
            not _is_int(preset_minutes) or preset_minutes not in _SNOOZE_PRESETS
        ):
            return _err(
                "invalid_request",
                "preset_minutes must be one of {}.".format(
                    ", ".join(str(value) for value in _SNOOZE_PRESETS)
                ),
                "preset_minutes",
            )
        if snooze_until_local is not None and _parse_local_minute(snooze_until_local) is None:
            return _err(
                "invalid_request",
                "snooze_until_local must be YYYY-MM-DDTHH:MM local, e.g. 2026-07-23T18:10.",
                "snooze_until_local",
            )
        blocked = self._member_block(reminder)
        if blocked is not None:
            return blocked
        prior = self._current_version(reminder)
        if self._attempts_for(reminder.reminder_reference, prior.version_number):
            return _err(
                "reminder_already_attempted",
                "Version {} of reminder {} already has a delivery attempt; snoozing is no longer "
                "possible.".format(prior.version_number, reminder.reminder_reference),
                "reminder_reference",
            )
        handoff = self._current_handoff(reminder.session_reference)
        start_local = _session_start(handoff)
        now_local = self._now_local().replace(second=0, microsecond=0)
        if clear:
            if not prior.snoozed_until_local:
                return _err(
                    "snooze_not_set",
                    "Reminder {} has no snooze in effect.".format(reminder_reference),
                    "clear_snooze",
                )
            snooze_local = None
            reason = "snooze_cleared"
            kind = "snooze_cleared"
        else:
            if preset_minutes is not None:
                target_local = now_local + timedelta(minutes=preset_minutes)
            else:
                target_local = _parse_local_minute(snooze_until_local)
            if target_local <= now_local:
                return _err(
                    "snooze_not_in_future",
                    "Snooze target {} is not later than the current time {}.".format(
                        target_local.strftime(_LOCAL_FMT), now_local.strftime(_LOCAL_FMT)
                    ),
                    "snooze_until_local" if snooze_until_local is not None else "preset_minutes",
                )
            if target_local >= start_local:
                return _err(
                    "snooze_after_session_start",
                    "Snooze target {} is not before the session start {}.".format(
                        target_local.strftime(_LOCAL_FMT), start_local.strftime(_LOCAL_FMT)
                    ),
                    "snooze_until_local" if snooze_until_local is not None else "preset_minutes",
                )
            snooze_local = target_local
            reason = "member_snooze"
            kind = "snooze"
        rev = self._add_version(
            reminder=reminder,
            handoff=handoff,
            channel=prior.channel,
            destination=prior.destination,
            lead_minutes=prior.lead_minutes,
            member_note=prior.member_note,
            snooze_local=snooze_local,
            supersede_reason=reason,
            snapshot=prior.eligibility_snapshot,
        )
        changed = {
            "snoozed_until_local": FieldChange(
                before=prior.snoozed_until_local, after=rev.snoozed_until_local
            ),
            "send_at_local": FieldChange(before=prior.send_at_local, after=rev.send_at_local),
        }
        self._append_edit(
            reminder=reminder,
            edit_kind=kind,
            changed_fields=changed,
            snooze_until_local=rev.snoozed_until_local,
            edit_note=(
                "Member snoozed to {}.".format(rev.snoozed_until_local)
                if snooze_local is not None
                else "Member cleared the snooze."
            ),
        )
        self._append_event(
            "member_snoozed",
            session_reference=reminder.session_reference,
            member_reference=reminder.member_reference,
            reminder_reference=reminder.reminder_reference,
            reason_code=reason,
            note="Member snooze wrote version {}.".format(rev.version_number),
            changed_fields=changed,
        )
        response = self._version_echo(reminder, rev)
        response["session_local_date"] = rev.session_local_date
        response["start_local_time"] = rev.start_local_time
        response["supersede_reason_code"] = rev.supersede_reason_code
        response["previous_version"] = {
            "version_number": prior.version_number,
            "snoozed_until_local": prior.snoozed_until_local,
            "send_at_local": prior.send_at_local,
            "superseded_at": prior.superseded_at,
        }
        return response

    # ------------------------------------------------------------------
    # readback
    # ------------------------------------------------------------------
    @tool
    def get_reminder(self, reminder_reference: str) -> dict:
        """Full readback of one reminder with every version, edit and delivery attempt.

        Read-only. Includes the pinned session revision and workout text marked read-only, the
        current version's snooze state and staleness, and the member's own edit history.

        Args:
            reminder_reference: Reminder to read, from list_reminder_queue, list_reminders or
                publish_reminder.

        Returns:
            dict: reminder identity, status, withdrawal and staleness fields, current_version,
            previous_versions, read-only session, delivery_attempts and member_edits.
        """
        reminder = self.config.reminders.get(reminder_reference)
        if reminder is None:
            return _err(
                "reminder_not_found",
                "No reminder exists with reference {}.".format(reminder_reference),
                "reminder_reference",
            )
        revisions = self._revisions_for(reminder.reminder_reference)
        current = revisions[-1]
        handoff = self._current_handoff(reminder.session_reference)
        session = None
        if handoff is not None:
            session = {
                "session_revision_number": handoff.session_revision_number,
                "session_status": handoff.session_status,
                "session_local_date": handoff.session_local_date,
                "start_local_time": handoff.start_local_time,
                "location_name": handoff.location_name,
                "coach_note": handoff.coach_note,
                "read_only": True,
            }
        edits = [
            _edit_public(edit)
            for edit in sorted(
                self.config.member_edits.values(), key=lambda row: row.edit_reference
            )
            if edit.reminder_reference == reminder.reminder_reference
        ]
        return {
            "reminder_reference": reminder.reminder_reference,
            "session_reference": reminder.session_reference,
            "member_reference": reminder.member_reference,
            "current_version_number": reminder.current_version_number,
            "status": reminder.status,
            "suppression_reason_code": reminder.suppression_reason_code,
            "stale": self._is_stale(reminder),
            "superseded_by_reminder_reference": reminder.superseded_by_reminder_reference,
            "withdrawn_at": reminder.withdrawn_at,
            "withdraw_reason_code": reminder.withdraw_reason_code,
            "withdraw_note": reminder.withdraw_note,
            "created_at": reminder.created_at,
            "current_version": _revision_public(current),
            "previous_versions": [
                {
                    "version_number": rev.version_number,
                    "session_revision_number": rev.session_revision_number,
                    "workout_summary": rev.workout_summary,
                    "channel": rev.channel,
                    "lead_minutes": rev.lead_minutes,
                    "send_at_local": rev.send_at_local,
                    "snoozed_until_local": rev.snoozed_until_local,
                    "supersede_reason_code": rev.supersede_reason_code,
                    "superseded_at": rev.superseded_at,
                }
                for rev in reversed(revisions[:-1])
            ],
            "session": session,
            "delivery_attempts": [
                _attempt_public(attempt)
                for attempt in self._attempts_for(reminder.reminder_reference)
            ],
            "member_edits": edits,
        }

    @tool
    def list_reminders(
        self,
        session_reference: Optional[str] = None,
        member_reference: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        status: Optional[str] = None,
        channel: Optional[str] = None,
        stale: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Find reminders by session, member, local date window, status, channel or staleness.

        Read-only. All filters are optional and combine with AND; date filters apply to the current
        version's session_local_date inclusive.

        Args:
            session_reference: Restrict to one mirrored session.
            member_reference: Restrict to one member; use it for a member's own list of reminders.
            date_from: Earliest session_local_date, YYYY-MM-DD local.
            date_to: Latest session_local_date, YYYY-MM-DD local.
            status: scheduled, sent, delivered, bounced, failed, suppressed or withdrawn.
            channel: email, sms or push.
            stale: true for reminders pinned to a superseded session revision, false for current ones.
            limit: Maximum reminders to return, default 50.
            offset: Number of reminders to skip, default 0.

        Returns:
            dict: total, limit, offset and reminders ordered by creation, each with identity,
            status, channel, send instants, pinned revision and stale flag.
        """
        low = None
        if date_from is not None:
            low = _parse_local_date(date_from)
            if low is None:
                return _err(
                    "invalid_request", "date_from must be a YYYY-MM-DD local date.", "date_from"
                )
        high = None
        if date_to is not None:
            high = _parse_local_date(date_to)
            if high is None:
                return _err(
                    "invalid_request", "date_to must be a YYYY-MM-DD local date.", "date_to"
                )
        if low is not None and high is not None and low > high:
            return _err(
                "invalid_request", "date_from must not be later than date_to.", "date_from"
            )
        if status is not None and status not in _REMINDER_STATUSES:
            return _err(
                "invalid_request",
                "status must be one of {}.".format(", ".join(_REMINDER_STATUSES)),
                "status",
            )
        if channel is not None and channel not in _CHANNELS:
            return _err("invalid_request", "channel must be email, sms or push.", "channel")
        if stale is not None and not isinstance(stale, bool):
            return _err("invalid_request", "stale must be true or false.", "stale")
        if not _is_int(limit) or limit < 1:
            return _err("invalid_request", "limit must be a whole number of at least 1.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_request", "offset must be a whole number of at least 0.", "offset")

        rows: List[dict] = []
        for reminder in sorted(
            self.config.reminders.values(), key=lambda row: (row.created_at, row.sequence)
        ):
            if session_reference is not None and reminder.session_reference != session_reference:
                continue
            if member_reference is not None and reminder.member_reference != member_reference:
                continue
            rev = self._current_version(reminder)
            if low is not None or high is not None:
                session_date = _parse_local_date(rev.session_local_date)
                if session_date is None:
                    continue
                if low is not None and session_date < low:
                    continue
                if high is not None and session_date > high:
                    continue
            if status is not None and reminder.status != status:
                continue
            if channel is not None and rev.channel != channel:
                continue
            is_stale = self._is_stale(reminder)
            if stale is not None and is_stale != stale:
                continue
            rows.append(self._reminder_summary(reminder))
        return {
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "reminders": rows[offset : offset + limit],
        }

    @tool
    def list_reminder_events(
        self,
        reminder_reference: Optional[str] = None,
        session_reference: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Append-only audit for one reminder or one session, newest first.

        Read-only. Supply reminder_reference or session_reference; one of the two is required.

        Args:
            reminder_reference: Restrict the audit to one reminder.
            session_reference: Restrict the audit to one session across all its reminders.
            limit: Maximum events to return, default 50.
            offset: Number of events to skip, default 0.

        Returns:
            dict: total, limit, offset and events with event_kind, occurred_at, the reminder,
            session and member keys, reason_code, note and changed_fields.
        """
        if reminder_reference is None and session_reference is None:
            return _err(
                "invalid_request", "Supply reminder_reference or session_reference.", None
            )
        if reminder_reference is not None:
            if reminder_reference not in self.config.reminders:
                return _err(
                    "reminder_not_found",
                    "No reminder exists with reference {}.".format(reminder_reference),
                    "reminder_reference",
                )
        if session_reference is not None:
            if not self._handoffs_for(session_reference):
                return _err(
                    "session_not_found",
                    "No session handoff is mirrored for reference {}.".format(session_reference),
                    "session_reference",
                )
        if not _is_int(limit) or limit < 1:
            return _err("invalid_request", "limit must be a whole number of at least 1.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_request", "offset must be a whole number of at least 0.", "offset")

        rows = []
        for event in self.config.reminder_events.values():
            if reminder_reference is not None and event.reminder_reference != reminder_reference:
                continue
            if session_reference is not None and event.session_reference != session_reference:
                continue
            rows.append(event)
        rows.sort(key=lambda row: row.sequence, reverse=True)
        return {
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "events": [_event_public(row) for row in rows[offset : offset + limit]],
        }


TOOL_CLASS = ReminderDesk





