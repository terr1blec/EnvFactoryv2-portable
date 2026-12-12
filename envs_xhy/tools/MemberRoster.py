"""MemberRoster: the Elmridge Running Club membership secretary's roster of record."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone, timedelta
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Catalogs (module-level, closed sets)
# ---------------------------------------------------------------------------

MEMBERSHIP_STATUSES = ["ACTIVE", "LAPSED", "SUSPENDED", "RESIGNED"]
CHANNELS = ["EMAIL", "SMS"]
CONSENT_STATUSES = ["CONSENTED", "WITHDRAWN", "NOT_RECORDED"]
CONSENT_SOURCES = ["SIGNED_FORM", "WEB_FORM", "VERBAL_RECORDED", "EVENT_SIGNUP", "PAPER_RENEWAL"]
RELATIONSHIP_CODES = ["SPOUSE", "PARTNER", "PARENT", "GUARDIAN", "SIBLING", "FRIEND", "OTHER"]
BLOCKING_CODES = [
    "MEMBERSHIP_NOT_ACTIVE",
    "CONSENT_NOT_RECORDED",
    "CONSENT_WITHDRAWN",
    "NO_DESTINATION",
    "DESTINATION_NOT_CONSENTED",
]
WITHDRAWAL_REASON_CODES = ["MEMBER_REQUEST", "CONTACT_PREFERENCE", "COMPLAINT"]
RETRACTION_REASON_CODES = ["BAD_EVIDENCE", "IDENTITY_CORRECTION"]
EVENT_KINDS = [
    "MEMBER_CREATED",
    "IDENTITY_UPDATED",
    "STATUS_CHANGED",
    "DESTINATION_RECORDED",
    "EMERGENCY_CONTACT_RECORDED",
    "CONSENT_RECORDED",
    "CONSENT_WITHDRAWN",
    "CONSENT_RETRACTED",
    "PREFERRED_CHANNEL_SET",
    "MEMBERS_MERGED",
    "MEMBER_UNMERGED",
]
REASON_CODE_APPLIES_TO: Dict[str, List[str]] = {
    "IDENTITY_CORRECTION": [
        "update_member_identity",
        "change_membership_status",
        "record_contact_channel",
        "record_emergency_contact",
        "retract_consent_record",
    ],
    "DESTINATION_CHANGED": [
        "update_member_identity",
        "record_contact_channel",
        "record_emergency_contact",
    ],
    "MEMBERSHIP_LAPSE": ["change_membership_status"],
    "NON_PAYMENT": ["change_membership_status"],
    "CONDUCT_SUSPENSION": ["change_membership_status"],
    "MEMBER_RESIGNED": ["change_membership_status"],
    "MEMBER_REINSTATEMENT": ["change_membership_status"],
    "MERGE_DUPLICATE": ["merge_members"],
    "UNMERGE_MISTAKE": ["unmerge_member"],
}

ACTOR = "MEMBERSHIP_SECRETARY"
TIME_RULE = (
    "Instants are stored and returned in UTC ISO-8601 with +00:00; local display is "
    "America/New_York, EDT (UTC-4) until 2026-11-01 and EST (UTC-5) after."
)
CONTACTABILITY_RULE = (
    "A channel is contactable only when membership_status is ACTIVE at the read instant, a "
    "destination exists on that channel, the governing consent row for that channel is "
    "CONSENTED, and that destination equals the row's consented_destination. Failing "
    "conditions yield MEMBERSHIP_NOT_ACTIVE, NO_DESTINATION, CONSENT_NOT_RECORDED, "
    "CONSENT_WITHDRAWN or DESTINATION_NOT_CONSENTED in that order."
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")
_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")
_OMIT = "__OMIT__"


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------

class MembershipStatusRecord(BaseModel):
    status: Literal["ACTIVE", "LAPSED", "SUSPENDED", "RESIGNED"] = Field(
        description="Standing carried by this record.")
    effective_at: str = Field(description="UTC instant the standing takes effect.")
    record_status: Literal["CURRENT", "SUPERSEDED"] = Field(
        description="CURRENT counts toward the member's standing; SUPERSEDED is readable history.")
    reason_code: Optional[Literal[
        "MEMBERSHIP_LAPSE", "NON_PAYMENT", "CONDUCT_SUSPENSION", "MEMBER_RESIGNED",
        "MEMBER_REINSTATEMENT", "IDENTITY_CORRECTION"]] = Field(
        default=None, description="Reason for the change; null on the enrollment record.")
    note: Optional[str] = Field(default=None, description="Free-text explanation.")
    recorded_at: str = Field(description="UTC instant the secretary recorded the change.")
    merge_event_reference: Optional[str] = Field(
        default=None, description="Audit reference of the merge that transferred this row.")


class ContactChannel(BaseModel):
    channel: Literal["EMAIL", "SMS"] = Field(description="EMAIL or SMS.")
    destination: str = Field(description="Current destination for this channel.")
    recorded_at: str = Field(description="UTC instant this destination was recorded.")
    reason_code: Literal["DESTINATION_CHANGED", "IDENTITY_CORRECTION"] = Field(
        description="Reason the destination was written.")
    merge_event_reference: Optional[str] = Field(
        default=None, description="Audit reference of the merge that transferred this row.")


class ConsentRecord(BaseModel):
    consent_record_reference: str = Field(description="Opaque row key 'CSR-' plus five digits.")
    member_reference: str = Field(description="Member this consent row belongs to.")
    channel: Literal["EMAIL", "SMS"] = Field(description="Channel consented for.")
    record_status: Literal["ACTIVE", "WITHDRAWN", "RETRACTED", "SUPERSEDED", "MERGE_DUPLICATE"] = Field(
        description="Lifecycle state of this consent row.")
    consented_destination: str = Field(description="Exact destination consented for.")
    consent_source: Literal["SIGNED_FORM", "WEB_FORM", "VERBAL_RECORDED", "EVENT_SIGNUP", "PAPER_RENEWAL"] = Field(
        description="How consent was captured.")
    evidence_reference: str = Field(description="Reference to the backing evidence.")
    consent_recorded_at: str = Field(description="UTC instant the member gave consent.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of withdrawal.")
    withdrawn_reason_code: Optional[Literal["MEMBER_REQUEST", "CONTACT_PREFERENCE", "COMPLAINT"]] = Field(
        default=None, description="Why the member withdrew.")
    retracted_at: Optional[str] = Field(default=None, description="UTC instant of retraction.")
    retraction_reason_code: Optional[Literal["BAD_EVIDENCE", "IDENTITY_CORRECTION", "MERGE_DUPLICATE"]] = Field(
        default=None, description="Why the row was retracted or closed by a merge.")
    supersedes_consent_record: Optional[str] = Field(
        default=None, description="Row this one replaced on the same channel.")
    restore_record_status: Optional[str] = Field(
        default=None, description="Status held before a merge closed the row.")
    merge_event_reference: Optional[str] = Field(
        default=None, description="Audit reference of the merge that closed/transferred this row.")


class EmergencyContact(BaseModel):
    member_reference: str = Field(description="Member this emergency contact belongs to.")
    contact_name: str = Field(description="Full name of the emergency contact.")
    relationship_code: Literal["SPOUSE", "PARTNER", "PARENT", "GUARDIAN", "SIBLING", "FRIEND", "OTHER"] = Field(
        description="Relationship to the member.")
    phone_e164: str = Field(description="Primary E.164 number.")
    alternate_phone_e164: Optional[str] = Field(default=None, description="Optional second E.164 number.")
    note: Optional[str] = Field(default=None, description="Free-text note.")
    recorded_at: str = Field(description="UTC instant this version was recorded.")
    reason_code: Literal["IDENTITY_CORRECTION", "DESTINATION_CHANGED", "MERGE_DUPLICATE"] = Field(
        description="Reason the contact was written.")
    merge_event_reference: Optional[str] = Field(
        default=None, description="Audit reference of the merge that transferred this version.")
    is_current: bool = Field(description="True only for the newest version.")


class RosterEvent(BaseModel):
    audit_reference: str = Field(description="Opaque row key 'AUD-' plus six digits.")
    occurred_at: str = Field(description="UTC instant of the write.")
    actor: str = Field(description="Who performed the write.")
    subject_reference: str = Field(description="Member reference the write targeted.")
    event_kind: Literal[
        "MEMBER_CREATED", "IDENTITY_UPDATED", "STATUS_CHANGED", "DESTINATION_RECORDED",
        "EMERGENCY_CONTACT_RECORDED", "CONSENT_RECORDED", "CONSENT_WITHDRAWN",
        "CONSENT_RETRACTED", "PREFERRED_CHANNEL_SET", "MEMBERS_MERGED", "MEMBER_UNMERGED"] = Field(
        description="Kind of consequential write.")
    reason_code: Optional[str] = Field(default=None, description="Reason code supplied with the write.")
    changed_fields: List[str] = Field(default_factory=list, description="Field names the write changed.")
    note: Optional[str] = Field(default=None, description="Free-text note carried from the write.")


class Member(BaseModel):
    member_reference: str = Field(description="Opaque roster key issued once.")
    first_name: str = Field(description="Given name.")
    last_name: str = Field(description="Family name.")
    display_name: str = Field(description="Name the club and ReminderDesk show.")
    date_of_birth: str = Field(description="YYYY-MM-DD, disambiguation only.")
    city: Optional[str] = Field(default=None, description="Town of residence.")
    joined_on: str = Field(description="Local date the member joined.")
    membership_status: Literal["ACTIVE", "LAPSED", "SUSPENDED", "RESIGNED"] = Field(
        description="Current standing.")
    membership_status_effective_at: str = Field(description="UTC instant the standing took effect.")
    preferred_channel: Optional[Literal["EMAIL", "SMS"]] = Field(
        default=None, description="Ordering hint for ReminderDesk.")
    merged_into_member_reference: Optional[str] = Field(
        default=None, description="Survivor reference when this record was merged away.")
    merge_event_reference: Optional[str] = Field(
        default=None,
        description="Audit reference of the merge that redirected this record; lets unmerge_member attribute the merge.")
    roster_updated_at: str = Field(description="UTC instant of the last consequential write.")
    created_at: str = Field(description="UTC instant of enrollment.")


# ---------------------------------------------------------------------------
# Opening roster (the world at initial_time, 2026-07-20T14:00:00+00:00)
# ---------------------------------------------------------------------------

def _opening_members() -> Dict[str, Member]:
    return {
        "MEM-2F7A91": Member(
            member_reference="MEM-2F7A91",
            first_name="Priya",
            last_name="Raman",
            display_name="Priya Raman",
            date_of_birth="1993-04-11",
            city="Elmridge",
            joined_on="2024-03-02",
            membership_status="ACTIVE",
            membership_status_effective_at="2026-01-05T14:00:00+00:00",
            preferred_channel="EMAIL",
            roster_updated_at="2026-07-20T13:42:00+00:00",
            created_at="2024-03-02T16:10:00+00:00",
        ),
        "MEM-5C1D08": Member(
            member_reference="MEM-5C1D08",
            first_name="Tomas",
            last_name="Vela",
            display_name="Tomas Vela",
            date_of_birth="1988-11-02",
            city="Elmridge",
            joined_on="2025-09-01",
            membership_status="LAPSED",
            membership_status_effective_at="2026-07-01T13:00:00+00:00",
            preferred_channel="EMAIL",
            roster_updated_at="2026-07-01T13:00:00+00:00",
            created_at="2025-09-01T13:00:00+00:00",
        ),
        "MEM-9A4E33": Member(
            member_reference="MEM-9A4E33",
            first_name="Dana",
            last_name="Whitfield",
            display_name="Dana Whitfield",
            date_of_birth="1990-06-25",
            city="Elmridge",
            joined_on="2026-01-15",
            membership_status="ACTIVE",
            membership_status_effective_at="2026-01-15T15:00:00+00:00",
            preferred_channel="SMS",
            roster_updated_at="2026-05-04T12:30:00+00:00",
            created_at="2026-01-15T15:00:00+00:00",
        ),
        "MEM-6D2B14": Member(
            member_reference="MEM-6D2B14",
            first_name="Marcus",
            last_name="Odell",
            display_name="Marcus Odell",
            date_of_birth="1979-02-08",
            city="Elmridge",
            joined_on="2026-04-01",
            membership_status="ACTIVE",
            membership_status_effective_at="2026-04-01T13:00:00+00:00",
            roster_updated_at="2026-04-01T13:00:00+00:00",
            created_at="2026-04-01T13:00:00+00:00",
        ),
    }


def _opening_status_records() -> Dict[str, List[MembershipStatusRecord]]:
    return {
        "MEM-2F7A91": [
            MembershipStatusRecord(
                status="ACTIVE",
                effective_at="2026-01-05T14:00:00+00:00",
                record_status="CURRENT",
                reason_code="MEMBER_REINSTATEMENT",
                note="Renewed for the 2026 season.",
                recorded_at="2026-01-05T14:00:00+00:00",
            ),
        ],
        "MEM-5C1D08": [
            MembershipStatusRecord(
                status="ACTIVE",
                effective_at="2025-09-01T13:00:00+00:00",
                record_status="SUPERSEDED",
                reason_code="MEMBER_REINSTATEMENT",
                note="Renewed for the fall block.",
                recorded_at="2025-09-01T13:00:00+00:00",
            ),
            MembershipStatusRecord(
                status="LAPSED",
                effective_at="2026-07-01T13:00:00+00:00",
                record_status="CURRENT",
                reason_code="MEMBERSHIP_LAPSE",
                note="Summer renewal not received.",
                recorded_at="2026-07-01T13:00:00+00:00",
            ),
        ],
        "MEM-9A4E33": [
            MembershipStatusRecord(
                status="ACTIVE",
                effective_at="2026-01-15T15:00:00+00:00",
                record_status="CURRENT",
                reason_code=None,
                note=None,
                recorded_at="2026-01-15T15:00:00+00:00",
            ),
        ],
        "MEM-6D2B14": [
            MembershipStatusRecord(
                status="ACTIVE",
                effective_at="2026-04-01T13:00:00+00:00",
                record_status="CURRENT",
                reason_code=None,
                note=None,
                recorded_at="2026-04-01T13:00:00+00:00",
            ),
        ],
    }


def _opening_contact_channels() -> Dict[str, List[ContactChannel]]:
    return {
        "MEM-2F7A91": [
            ContactChannel(channel="EMAIL", destination="priya.raman@example.com",
                           recorded_at="2026-03-10T18:20:00+00:00", reason_code="DESTINATION_CHANGED"),
            ContactChannel(channel="SMS", destination="+16175550123",
                           recorded_at="2026-03-10T18:22:00+00:00", reason_code="DESTINATION_CHANGED"),
        ],
        "MEM-5C1D08": [
            ContactChannel(channel="EMAIL", destination="tomas.vela@example.com",
                           recorded_at="2025-09-01T13:05:00+00:00", reason_code="DESTINATION_CHANGED"),
        ],
        "MEM-9A4E33": [
            ContactChannel(channel="EMAIL", destination="dana.whitfield@example.com",
                           recorded_at="2026-01-15T15:05:00+00:00", reason_code="DESTINATION_CHANGED"),
            ContactChannel(channel="SMS", destination="+16175550288",
                           recorded_at="2026-02-14T16:50:00+00:00", reason_code="DESTINATION_CHANGED"),
        ],
        "MEM-6D2B14": [
            ContactChannel(channel="EMAIL", destination="marcus.odell@example.com",
                           recorded_at="2026-04-01T13:05:00+00:00", reason_code="DESTINATION_CHANGED"),
        ],
    }


def _opening_consent_records() -> Dict[str, ConsentRecord]:
    return {
        "CSR-01044": ConsentRecord(
            consent_record_reference="CSR-01044", member_reference="MEM-2F7A91", channel="EMAIL",
            record_status="ACTIVE", consented_destination="priya.raman@example.com",
            consent_source="SIGNED_FORM", evidence_reference="FORM-2026-0117",
            consent_recorded_at="2026-03-12T19:05:00+00:00"),
        "CSR-01051": ConsentRecord(
            consent_record_reference="CSR-01051", member_reference="MEM-2F7A91", channel="SMS",
            record_status="ACTIVE", consented_destination="+16175550123",
            consent_source="EVENT_SIGNUP", evidence_reference="EVT-2026-0512",
            consent_recorded_at="2026-05-02T15:30:00+00:00"),
        "CSR-01052": ConsentRecord(
            consent_record_reference="CSR-01052", member_reference="MEM-5C1D08", channel="EMAIL",
            record_status="ACTIVE", consented_destination="tomas.vela@example.com",
            consent_source="SIGNED_FORM", evidence_reference="FORM-2025-0233",
            consent_recorded_at="2025-09-02T15:00:00+00:00"),
        "CSR-01053": ConsentRecord(
            consent_record_reference="CSR-01053", member_reference="MEM-9A4E33", channel="EMAIL",
            record_status="WITHDRAWN", consented_destination="dana.whitfield@example.com",
            consent_source="SIGNED_FORM", evidence_reference="FORM-2026-0031",
            consent_recorded_at="2026-01-16T14:00:00+00:00",
            withdrawn_at="2026-05-04T12:30:00+00:00", withdrawn_reason_code="MEMBER_REQUEST"),
        "CSR-01054": ConsentRecord(
            consent_record_reference="CSR-01054", member_reference="MEM-9A4E33", channel="SMS",
            record_status="ACTIVE", consented_destination="+16175550288",
            consent_source="EVENT_SIGNUP", evidence_reference="EVT-2026-0512",
            consent_recorded_at="2026-02-14T17:00:00+00:00"),
    }


def _opening_emergency_contacts() -> Dict[str, List[EmergencyContact]]:
    return {
        "MEM-2F7A91": [
            EmergencyContact(
                member_reference="MEM-2F7A91", contact_name="Arun Raman",
                relationship_code="SPOUSE", phone_e164="+16175550199",
                alternate_phone_e164=None, note="Call after 18:00.",
                recorded_at="2026-03-12T19:10:00+00:00", reason_code="IDENTITY_CORRECTION",
                is_current=True),
        ],
        "MEM-9A4E33": [
            EmergencyContact(
                member_reference="MEM-9A4E33", contact_name="Ruth Whitfield",
                relationship_code="SIBLING", phone_e164="+16175550344",
                alternate_phone_e164=None, note=None,
                recorded_at="2026-01-15T15:10:00+00:00", reason_code="IDENTITY_CORRECTION",
                is_current=True),
        ],
    }


def _opening_events() -> Dict[str, RosterEvent]:
    rows = [
        ("AUD-000300", "2026-02-14T17:00:00+00:00", "MEM-9A4E33", "CONSENT_RECORDED",
         None, ["consent_records"], "SMS consent captured at the winter signup table."),
        ("AUD-000331", "2026-03-12T19:05:00+00:00", "MEM-2F7A91", "CONSENT_RECORDED",
         None, ["consent_records"], "Email consent from the signed membership form."),
        ("AUD-000332", "2026-03-12T19:10:00+00:00", "MEM-2F7A91", "EMERGENCY_CONTACT_RECORDED",
         "IDENTITY_CORRECTION", ["emergency_contact"], None),
        ("AUD-000356", "2026-04-01T13:00:00+00:00", "MEM-6D2B14", "MEMBER_CREATED",
         None, ["member_reference", "first_name", "last_name", "display_name",
                "date_of_birth", "joined_on", "membership_status"], "Enrolled at the spring social."),
        ("AUD-000385", "2026-05-02T15:30:00+00:00", "MEM-2F7A91", "CONSENT_RECORDED",
         None, ["consent_records"], "SMS consent captured at the May track night."),
        ("AUD-000388", "2026-05-04T12:30:00+00:00", "MEM-9A4E33", "CONSENT_WITHDRAWN",
         "MEMBER_REQUEST", ["consent_records"], "Member asked to stop email contact."),
        ("AUD-000402", "2026-07-01T13:00:00+00:00", "MEM-5C1D08", "STATUS_CHANGED",
         "MEMBERSHIP_LAPSE", ["membership_status", "membership_status_effective_at"],
         "Summer renewal not received."),
        ("AUD-000405", "2026-07-20T13:42:00+00:00", "MEM-2F7A91", "PREFERRED_CHANNEL_SET",
         None, ["preferred_channel"], "Secretary confirmed email preference before the summer block."),
    ]
    out: Dict[str, RosterEvent] = {}
    for ref, occurred, subject, kind, reason, changed, note in rows:
        out[ref] = RosterEvent(
            audit_reference=ref, occurred_at=occurred, actor=ACTOR,
            subject_reference=subject, event_kind=kind, reason_code=reason,
            changed_fields=changed, note=note)
    return out


class MemberRosterModel(BaseModel):
    members: Dict[str, Member] = Field(default_factory=_opening_members,
                                       description="Roster by member_reference.")
    status_records: Dict[str, List[MembershipStatusRecord]] = Field(
        default_factory=_opening_status_records,
        description="Standing history by member_reference, oldest first.")
    contact_channels: Dict[str, List[ContactChannel]] = Field(
        default_factory=_opening_contact_channels,
        description="Current destinations by member_reference.")
    consent_records: Dict[str, ConsentRecord] = Field(
        default_factory=_opening_consent_records,
        description="Every consent row by consent_record_reference.")
    emergency_contacts: Dict[str, List[EmergencyContact]] = Field(
        default_factory=_opening_emergency_contacts,
        description="Emergency contact versions by member_reference, oldest first.")
    roster_events: Dict[str, RosterEvent] = Field(
        default_factory=_opening_events,
        description="Append-only audit rows by audit_reference.")
    member_seq: int = Field(default=0, description="Counter behind member_reference allocation.")
    consent_seq: int = Field(default=1054, description="Counter behind consent_record_reference.")
    audit_seq: int = Field(default=405, description="Counter behind audit_reference.")
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current UTC instant.")


DATABASE_SCHEMA = [
    MembershipStatusRecord,
    ContactChannel,
    ConsentRecord,
    EmergencyContact,
    RosterEvent,
    Member,
    MemberRosterModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/members",
        "/status_records",
        "/contact_channels",
        "/consent_records",
        "/emergency_contacts",
        "/roster_events",
    ],
    "advance": [],
    "protected": [
        "/members/*/member_reference",
        "/members/*/created_at",
        "/consent_records/*/consent_record_reference",
        "/roster_events/*/audit_reference",
    ],
    "collections": {
        "/members": {"key": "member_reference"},
        "/consent_records": {"key": "consent_record_reference"},
        "/roster_events": {"key": "audit_reference"},
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        err: dict = {"code": self.code, "message": self.message}
        if self.field is not None:
            err["field"] = self.field
        return {"error": err}


def _parse_instant(text: str, field: str) -> datetime:
    if not isinstance(text, str) or not text.strip():
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an ISO-8601 instant with an offset.", field)
    try:
        dt = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an ISO-8601 instant with an offset.", field)
    if dt.tzinfo is None:
        raise _Refusal("VALIDATION_ERROR", f"{field} must carry a UTC offset.", field)
    return dt.astimezone(timezone.utc)


def _fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def _parse_date(text: str, field: str) -> date:
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text.strip()):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a YYYY-MM-DD calendar date.", field)
    value = text.strip()
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a real calendar date.", field)
    if parsed.isoformat() != value:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a YYYY-MM-DD calendar date.", field)
    return parsed


def _non_blank(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a non-blank string.", field)
    return value.strip()


def _email_ok(value: str) -> bool:
    return bool(_EMAIL_RE.match(value))


def _e164_ok(value: str) -> bool:
    return bool(_E164_RE.match(value))


def _choice(value, allowed: List[str], field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be one of {', '.join(allowed)}.", field)
    return value


def _paging(page: int, page_size: int):
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        raise _Refusal("VALIDATION_ERROR", "page must be an integer of at least 1.", "page")
    if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 100:
        raise _Refusal("VALIDATION_ERROR", "page_size must be an integer between 1 and 100.", "page_size")
    return page, page_size


class MemberRoster:
    """The Elmridge Running Club membership secretary's roster of record."""

    def __init__(self, config: dict):
        self.config = MemberRosterModel(**config)

    # -- internal plumbing --------------------------------------------------

    def _run(self, fn, *args, **kwargs) -> dict:
        try:
            return fn(*args, **kwargs)
        except _Refusal as exc:
            return exc.envelope()

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _stamp(self) -> str:
        return _fmt(self._now())

    def _local_date(self) -> date:
        now = self._now()
        offset = timedelta(hours=-4) if now < datetime(2026, 11, 1, 6, 0, tzinfo=timezone.utc) else timedelta(hours=-5)
        return (now + offset).date()

    def _member(self, ref: str) -> Member:
        member = self.config.members.get(ref) if isinstance(ref, str) else None
        if member is None:
            raise _Refusal("MEMBER_NOT_FOUND", "No roster record matches member_reference.", "member_reference")
        return member

    def _resolve(self, ref: str):
        member = self._member(ref)
        seen: List[str] = [member.member_reference]
        current = member
        while current.merged_into_member_reference:
            nxt = self.config.members.get(current.merged_into_member_reference)
            if nxt is None or nxt.member_reference in seen:
                break
            seen.append(nxt.member_reference)
            current = nxt
        return member, current

    def _writable(self, ref: str) -> Member:
        member, resolved = self._resolve(ref)
        if member.merged_into_member_reference:
            raise _Refusal(
                "MERGED_MEMBER_ALIAS",
                f"This reference was merged into {resolved.member_reference}; use the survivor reference.",
                "member_reference")
        return member

    def _touch(self, member: Member) -> None:
        member.roster_updated_at = self._stamp()

    def _channel(self, ref: str, channel: str) -> Optional[ContactChannel]:
        for row in self.config.contact_channels.get(ref, []):
            if row.channel == channel:
                return row
        return None

    def _consent_rows(self, ref: str, channel: Optional[str] = None) -> List[ConsentRecord]:
        rows = [r for r in self.config.consent_records.values()
                if r.member_reference == ref and (channel is None or r.channel == channel)]
        rows.sort(key=lambda r: int(r.consent_record_reference.split("-")[1]))
        return rows

    def _governing(self, ref: str, channel: str) -> Optional[ConsentRecord]:
        for row in reversed(self._consent_rows(ref, channel)):
            if row.record_status not in ("RETRACTED", "MERGE_DUPLICATE"):
                return row
        return None

    def _consent_status(self, ref: str, channel: str) -> str:
        row = self._governing(ref, channel)
        if row is None:
            return "NOT_RECORDED"
        if row.record_status in ("ACTIVE", "SUPERSEDED"):
            return "CONSENTED"
        return "WITHDRAWN"

    def _live_consent(self, ref: str, channel: str) -> bool:
        dest = self._channel(ref, channel)
        row = self._governing(ref, channel)
        return bool(row is not None and dest is not None
                    and row.record_status in ("ACTIVE", "SUPERSEDED")
                    and row.consented_destination == dest.destination)

    def _audience(self, ref: str, include_reachability: bool = True) -> dict:
        requested, member = self._resolve(ref)
        ref_key = member.member_reference
        channels: List[dict] = []
        reach: List[dict] = []
        contactable_channels: List[str] = []
        blocking: List[str] = []
        for channel in CHANNELS:
            dest_row = self._channel(ref_key, channel)
            governing = self._governing(ref_key, channel)
            if dest_row is None and governing is None:
                continue
            destination = dest_row.destination if dest_row is not None else None
            status = self._consent_status(ref_key, channel)
            matches = bool(governing is not None and destination is not None
                           and governing.consented_destination == destination)
            channels.append({
                "channel": channel,
                "consent_status": status,
                "destination": destination,
                "destination_matches_consent": matches,
                "consent_recorded_at": governing.consent_recorded_at if governing else None,
                "consent_source": governing.consent_source if governing else None,
            })
            if member.membership_status != "ACTIVE":
                code = "MEMBERSHIP_NOT_ACTIVE"
            elif destination is None:
                code = "NO_DESTINATION"
            elif status == "NOT_RECORDED":
                code = "CONSENT_NOT_RECORDED"
            elif status == "WITHDRAWN":
                code = "CONSENT_WITHDRAWN"
            elif not matches:
                code = "DESTINATION_NOT_CONSENTED"
            else:
                code = None
            if code is None:
                contactable_channels.append(channel)
            elif code not in blocking:
                blocking.append(code)
            reach.append({"channel": channel, "contactable": code is None, "blocking_reason_code": code})
        if not channels:
            code = "MEMBERSHIP_NOT_ACTIVE" if member.membership_status != "ACTIVE" else "NO_DESTINATION"
            blocking = [code]
        out = {
            "requested_member_reference": requested.member_reference,
            "member_reference": ref_key,
            "display_name": member.display_name,
            "membership_status": member.membership_status,
            "channels": channels,
            "preferred_channel": member.preferred_channel,
            "contactable": bool(contactable_channels),
            "contactable_channels": contactable_channels,
            "blocking_reason_codes": blocking,
            "roster_updated_at": member.roster_updated_at,
        }
        if include_reachability:
            out["channel_reachability"] = reach
        return out

    def _member_public(self, member: Member) -> dict:
        return {
            "member_reference": member.member_reference,
            "first_name": member.first_name,
            "last_name": member.last_name,
            "display_name": member.display_name,
            "date_of_birth": member.date_of_birth,
            "city": member.city,
            "joined_on": member.joined_on,
            "membership_status": member.membership_status,
            "membership_status_effective_at": member.membership_status_effective_at,
            "preferred_channel": member.preferred_channel,
            "merged_into_member_reference": member.merged_into_member_reference,
            "roster_updated_at": member.roster_updated_at,
            "created_at": member.created_at,
        }

    def _status_public(self, row: MembershipStatusRecord) -> dict:
        return {
            "status": row.status,
            "effective_at": row.effective_at,
            "record_status": row.record_status,
            "reason_code": row.reason_code,
            "note": row.note,
            "recorded_at": row.recorded_at,
            "merge_event_reference": row.merge_event_reference,
        }

    def _consent_public(self, row: ConsentRecord) -> dict:
        return {
            "consent_record_reference": row.consent_record_reference,
            "channel": row.channel,
            "record_status": row.record_status,
            "consented_destination": row.consented_destination,
            "consent_source": row.consent_source,
            "evidence_reference": row.evidence_reference,
            "consent_recorded_at": row.consent_recorded_at,
            "withdrawn_at": row.withdrawn_at,
            "withdrawn_reason_code": row.withdrawn_reason_code,
            "retracted_at": row.retracted_at,
            "retraction_reason_code": row.retraction_reason_code,
            "supersedes_consent_record": row.supersedes_consent_record,
            "restore_record_status": row.restore_record_status,
            "merge_event_reference": row.merge_event_reference,
        }

    def _channel_public(self, row: ContactChannel) -> dict:
        return {
            "channel": row.channel,
            "destination": row.destination,
            "recorded_at": row.recorded_at,
            "reason_code": row.reason_code,
        }

    def _emergency_public(self, row: EmergencyContact) -> dict:
        return {
            "contact_name": row.contact_name,
            "relationship_code": row.relationship_code,
            "phone_e164": row.phone_e164,
            "alternate_phone_e164": row.alternate_phone_e164,
            "note": row.note,
            "recorded_at": row.recorded_at,
            "reason_code": row.reason_code,
            "is_current": row.is_current,
        }

    def _event_public(self, row: RosterEvent) -> dict:
        return {
            "audit_reference": row.audit_reference,
            "occurred_at": row.occurred_at,
            "actor": row.actor,
            "subject_reference": row.subject_reference,
            "event_kind": row.event_kind,
            "reason_code": row.reason_code,
            "changed_fields": list(row.changed_fields),
            "note": row.note,
        }

    def _next_audit_ref(self) -> str:
        while True:
            self.config.audit_seq += 1
            ref = f"AUD-{self.config.audit_seq:06d}"
            if ref not in self.config.roster_events:
                return ref

    def _next_consent_ref(self) -> str:
        while True:
            self.config.consent_seq += 1
            ref = f"CSR-{self.config.consent_seq:05d}"
            if ref not in self.config.consent_records:
                return ref

    def _next_member_ref(self) -> str:
        while True:
            self.config.member_seq += 1
            ref = f"MEM-{self.config.member_seq:06d}"
            if ref not in self.config.members:
                return ref

    def _record_event(self, subject: str, kind: str, reason_code: Optional[str],
                      changed_fields: List[str], note: Optional[str]) -> str:
        ref = self._next_audit_ref()
        self.config.roster_events[ref] = RosterEvent(
            audit_reference=ref, occurred_at=self._stamp(), actor=ACTOR,
            subject_reference=subject, event_kind=kind, reason_code=reason_code,
            changed_fields=list(changed_fields), note=note)
        return ref

    def _current_status_row(self, ref: str) -> MembershipStatusRecord:
        rows = [r for r in self.config.status_records.get(ref, [])
                if r.record_status == "CURRENT" and r.merge_event_reference is None]
        if not rows:
            raise _Refusal("ROSTER_INCONSISTENT", "Member has no current standing record.", "member_reference")
        return rows[-1]

    # -- reference data -----------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogs and fixed rules needed before any roster write.

        Returns:
            dict: membership statuses, channels, derived consent statuses, consent sources,
            relationship codes, blocking reason codes, write reason codes with the tools that
            accept each, withdrawal and retraction codes, event kinds, destination formats,
            the UTC/America-New_York display rule and the contactability rule.
        """
        return self._run(self._get_reference_data)

    def _get_reference_data(self) -> dict:
        return {
            "membership_status": list(MEMBERSHIP_STATUSES),
            "channel": list(CHANNELS),
            "consent_status": list(CONSENT_STATUSES),
            "consent_source": list(CONSENT_SOURCES),
            "relationship_code": list(RELATIONSHIP_CODES),
            "blocking_reason_code": list(BLOCKING_CODES),
            "reason_code": [{"code": code, "applies_to": tools}
                            for code, tools in REASON_CODE_APPLIES_TO.items()],
            "withdrawal_reason_code": list(WITHDRAWAL_REASON_CODES),
            "retraction_reason_code": list(RETRACTION_REASON_CODES),
            "event_kind": list(EVENT_KINDS),
            "destination_formats": {
                "EMAIL": "RFC 5322 addr-spec, e.g. priya.raman@example.com",
                "SMS": "ITU-T E.164, e.g. +16175550123",
            },
            "time_rule": TIME_RULE,
            "contactability_rule": CONTACTABILITY_RULE,
        }

    # -- discovery ----------------------------------------------------------

    @tool
    def search_members(
        self,
        query: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        membership_status: Optional[str] = None,
        member_reference: Optional[str] = None,
        include_merged: bool = True,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Find members before acting, including references that were merged away.

        Filters combine with AND. query matches first_name, last_name and display_name as a
        case-insensitive substring; email and phone must equal a current EMAIL or SMS
        destination; membership_status and member_reference must match exactly.

        Args:
            query: Name fragment; omit to match all.
            email: Exact EMAIL destination to match; omit to ignore.
            phone: Exact E.164 SMS destination to match; omit to ignore.
            membership_status: ACTIVE, LAPSED, SUSPENDED or RESIGNED; omit to ignore.
            member_reference: Exact member_reference, including a merged alias; omit to ignore.
            include_merged: Include records merged into a survivor, flagged; default true.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-100; default 25.

        Returns:
            dict: results rows (member_reference, name, date_of_birth, city, status,
            merged_into_member_reference) ordered by last_name, first_name, member_reference,
            plus total, page and page_size. An unmatched filter yields an empty results list.
        """
        return self._run(self._search_members, query, email, phone, membership_status,
                         member_reference, include_merged, page, page_size)

    def _search_members(self, query, email, phone, membership_status, member_reference,
                        include_merged, page, page_size) -> dict:
        page, page_size = _paging(page, page_size)
        if membership_status is not None:
            _choice(membership_status, MEMBERSHIP_STATUSES, "membership_status")
        if not isinstance(include_merged, bool):
            raise _Refusal("VALIDATION_ERROR", "include_merged must be a boolean.", "include_merged")
        rows = []
        for member in self.config.members.values():
            if member.merged_into_member_reference and not include_merged:
                continue
            if query is not None:
                if not isinstance(query, str):
                    raise _Refusal("VALIDATION_ERROR", "query must be a string.", "query")
                needle = query.strip().lower()
                hay = " ".join([member.first_name, member.last_name, member.display_name]).lower()
                if needle not in hay:
                    continue
            if email is not None:
                row = self._channel(member.member_reference, "EMAIL")
                if row is None or row.destination.lower() != str(email).strip().lower():
                    continue
            if phone is not None:
                row = self._channel(member.member_reference, "SMS")
                if row is None or row.destination != str(phone).strip():
                    continue
            if membership_status is not None and member.membership_status != membership_status:
                continue
            if member_reference is not None and member.member_reference != member_reference:
                continue
            rows.append({
                "member_reference": member.member_reference,
                "first_name": member.first_name,
                "last_name": member.last_name,
                "display_name": member.display_name,
                "date_of_birth": member.date_of_birth,
                "city": member.city,
                "membership_status": member.membership_status,
                "merged_into_member_reference": member.merged_into_member_reference,
            })
        rows.sort(key=lambda r: (r["last_name"], r["first_name"], r["member_reference"]))
        total = len(rows)
        start = (page - 1) * page_size
        return {"results": rows[start:start + page_size], "total": total,
                "page": page, "page_size": page_size}

    @tool
    def get_member(self, member_reference: str) -> dict:
        """Read the full roster record for one member.

        Args:
            member_reference: Roster key from search_members, create_member or a peer handoff;
                a merged alias is accepted and resolves to the survivor.

        Returns:
            dict: member identity and current standing, alias_of (the requested reference when it
            was merged away), status_history, channels, consents, emergency_contact and its
            emergency_contact_history, and the audit_tail for the member.
        """
        return self._run(self._get_member, member_reference)

    def _get_member(self, member_reference: str) -> dict:
        requested, member = self._resolve(member_reference)
        ref = member.member_reference
        contacts = self.config.emergency_contacts.get(ref, [])
        current = next((c for c in reversed(contacts) if c.is_current), None)
        events = [e for e in self.config.roster_events.values() if e.subject_reference == ref]
        events.sort(key=lambda e: e.audit_reference)
        return {
            "member": self._member_public(member),
            "alias_of": requested.member_reference if requested.member_reference != ref else None,
            "status_history": [self._status_public(r) for r in self.config.status_records.get(ref, [])],
            "channels": [self._channel_public(r) for r in self.config.contact_channels.get(ref, [])],
            "consents": [self._consent_public(r) for r in self._consent_rows(ref)],
            "emergency_contact": self._emergency_public(current) if current else None,
            "emergency_contact_history": [self._emergency_public(r) for r in contacts],
            "audit_tail": [self._event_public(r) for r in events[-10:]],
        }

    @tool
    def get_member_audience(self, member_reference: str) -> dict:
        """Produce the audience fact ReminderDesk mirrors for one member.

        Args:
            member_reference: Roster key the peer carries, from search_members, create_member or
                a member's own record; a merged alias is accepted and resolves to the survivor.

        Returns:
            dict: requested_member_reference, member_reference, display_name, membership_status,
            channels (per channel consent_status, destination, destination_matches_consent,
            consent_recorded_at, consent_source), preferred_channel, contactable,
            contactable_channels, channel_reachability, blocking_reason_codes and
            roster_updated_at, recomputed from current state at read time.
        """
        return self._run(self._audience, member_reference, True)

    @tool
    def list_member_audiences(
        self,
        membership_status: Optional[str] = None,
        channel: Optional[str] = None,
        contactable: Optional[bool] = None,
        query: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """List audience facts for a filtered slice of the roster, ordered by name.

        Filters combine with AND. Rows exclude records merged into a survivor.

        Args:
            membership_status: ACTIVE, LAPSED, SUSPENDED or RESIGNED; omit to ignore.
            channel: EMAIL or SMS; keep only members carrying that channel; omit to ignore.
            contactable: true keeps only members with a contactable channel, false only members
                with none; omit to ignore.
            query: Name fragment matched case-insensitively; omit to match all.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-100; default 25.

        Returns:
            dict: results rows shaped like get_member_audience without channel_reachability,
            ordered by last_name, first_name, member_reference, plus total, page and page_size.
        """
        return self._run(self._list_member_audiences, membership_status, channel, contactable,
                         query, page, page_size)

    def _list_member_audiences(self, membership_status, channel, contactable, query,
                               page, page_size) -> dict:
        page, page_size = _paging(page, page_size)
        if membership_status is not None:
            _choice(membership_status, MEMBERSHIP_STATUSES, "membership_status")
        if channel is not None:
            _choice(channel, CHANNELS, "channel")
        if contactable is not None and not isinstance(contactable, bool):
            raise _Refusal("VALIDATION_ERROR", "contactable must be a boolean.", "contactable")
        if query is not None and not isinstance(query, str):
            raise _Refusal("VALIDATION_ERROR", "query must be a string.", "query")
        rows = []
        for member in self.config.members.values():
            if member.merged_into_member_reference:
                continue
            fact = self._audience(member.member_reference, False)
            if membership_status is not None and member.membership_status != membership_status:
                continue
            if channel is not None and not any(c["channel"] == channel for c in fact["channels"]):
                continue
            if contactable is not None and fact["contactable"] != contactable:
                continue
            if query is not None:
                needle = query.strip().lower()
                hay = " ".join([member.first_name, member.last_name, member.display_name]).lower()
                if needle not in hay:
                    continue
            fact.pop("requested_member_reference", None)
            rows.append((member.last_name, member.first_name, member.member_reference, fact))
        rows.sort(key=lambda r: (r[0], r[1], r[2]))
        total = len(rows)
        start = (page - 1) * page_size
        return {"results": [r[3] for r in rows[start:start + page_size]], "total": total,
                "page": page, "page_size": page_size}

    @tool
    def list_member_history(
        self,
        subject_reference: Optional[str] = None,
        event_kind: Optional[str] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Read the append-only roster audit for one member or the whole roster.

        All filters are optional and combined with AND; instants are UTC and the window is
        inclusive at both ends.

        Args:
            subject_reference: Member reference whose audit rows to read; omit for the whole roster.
            event_kind: One event kind from get_reference_data; omit for all kinds.
            occurred_from: Inclusive lower bound on occurred_at; omit for no lower bound.
            occurred_to: Inclusive upper bound on occurred_at; omit for no upper bound.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-100; default 25.

        Returns:
            dict: results audit rows (audit_reference, occurred_at, actor, subject_reference,
            event_kind, reason_code, changed_fields, note) in ascending audit_reference order,
            plus total, page and page_size.
        """
        return self._run(self._list_member_history, subject_reference, event_kind,
                         occurred_from, occurred_to, page, page_size)

    def _list_member_history(self, subject_reference, event_kind, occurred_from, occurred_to,
                             page, page_size) -> dict:
        page, page_size = _paging(page, page_size)
        if event_kind is not None:
            _choice(event_kind, EVENT_KINDS, "event_kind")
        low = _parse_instant(occurred_from, "occurred_from") if occurred_from is not None else None
        high = _parse_instant(occurred_to, "occurred_to") if occurred_to is not None else None
        rows = []
        for row in self.config.roster_events.values():
            if subject_reference is not None and row.subject_reference != subject_reference:
                continue
            if event_kind is not None and row.event_kind != event_kind:
                continue
            occurred = _parse_instant(row.occurred_at, "occurred_at")
            if low is not None and occurred < low:
                continue
            if high is not None and occurred > high:
                continue
            rows.append(row)
        rows.sort(key=lambda r: r.audit_reference)
        total = len(rows)
        start = (page - 1) * page_size
        return {"results": [self._event_public(r) for r in rows[start:start + page_size]],
                "total": total, "page": page, "page_size": page_size}

    # -- enrollment ---------------------------------------------------------

    @tool
    def create_member(
        self,
        first_name: str,
        last_name: str,
        display_name: str,
        date_of_birth: str,
        city: Optional[str] = None,
        joined_on: Optional[str] = None,
    ) -> dict:
        """Enroll a person on the roster and issue the member_reference.

        Enrollment records ACTIVE standing effective now and creates no destination and no
        consent, so absence of consent stays the safe default.

        Args:
            first_name: Given name; must be non-blank.
            last_name: Family name; must be non-blank.
            display_name: Name the club and ReminderDesk show; must be non-blank.
            date_of_birth: YYYY-MM-DD, used only to disambiguate same-name members; must not be
                in the future.
            city: Town of residence, e.g. Elmridge; omit to leave null.
            joined_on: YYYY-MM-DD join date; defaults to the America/New_York date of current_time.

        Returns:
            dict: member (the new record with member_reference and roster_updated_at) and
            status_history; reuse member_reference for every later write and for ReminderDesk.
        """
        return self._run(self._create_member, first_name, last_name, display_name,
                         date_of_birth, city, joined_on)

    def _create_member(self, first_name, last_name, display_name, date_of_birth,
                       city, joined_on) -> dict:
        first = _non_blank(first_name, "first_name")
        last = _non_blank(last_name, "last_name")
        display = _non_blank(display_name, "display_name")
        dob = _parse_date(date_of_birth, "date_of_birth")
        if dob > self._local_date():
            raise _Refusal("VALIDATION_ERROR", "date_of_birth must be a valid date not after today.",
                           "date_of_birth")
        if joined_on is None:
            joined = self._local_date()
        else:
            joined = _parse_date(joined_on, "joined_on")
            if joined > self._local_date():
                raise _Refusal("VALIDATION_ERROR", "joined_on must not be after today.", "joined_on")
        if city is not None:
            if not isinstance(city, str):
                raise _Refusal("VALIDATION_ERROR", "city must be a string or null.", "city")
            city = city.strip() or None
        stamp = self._stamp()
        ref = self._next_member_ref()
        member = Member(
            member_reference=ref, first_name=first, last_name=last, display_name=display,
            date_of_birth=dob.isoformat(), city=city, joined_on=joined.isoformat(),
            membership_status="ACTIVE", membership_status_effective_at=stamp,
            preferred_channel=None, roster_updated_at=stamp, created_at=stamp)
        record = MembershipStatusRecord(
            status="ACTIVE", effective_at=stamp, record_status="CURRENT",
            reason_code=None, note=None, recorded_at=stamp)
        self.config.members[ref] = member
        self.config.status_records[ref] = [record]
        self.config.contact_channels[ref] = []
        self.config.emergency_contacts[ref] = []
        self._record_event(ref, "MEMBER_CREATED", None,
                           ["member_reference", "first_name", "last_name", "display_name",
                            "date_of_birth", "joined_on", "membership_status"], None)
        return {"member": self._member_public(member),
                "status_history": [self._status_public(record)]}

    # -- identity and standing ----------------------------------------------

    @tool
    def update_member_identity(
        self,
        member_reference: str,
        reason_code: str,
        expected_roster_updated_at: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        display_name: Optional[str] = None,
        date_of_birth: Optional[str] = None,
        city: Optional[str] = _OMIT,
        joined_on: Optional[str] = None,
    ) -> dict:
        """Correct a member's name, date of birth, city or join date.

        Never touches destinations or consent, so a name correction cannot re-enable a
        withdrawn channel. Supply at least one field; city may be null to clear it.

        Args:
            member_reference: Roster key of the member to correct; a merged alias is refused.
            reason_code: IDENTITY_CORRECTION or DESTINATION_CHANGED.
            expected_roster_updated_at: The roster_updated_at the caller last read; must match
                the current value exactly or the write is refused as stale.
            first_name: New given name; omit to keep.
            last_name: New family name; omit to keep.
            display_name: New display name, non-blank; omit to keep.
            date_of_birth: Corrected YYYY-MM-DD, not in the future; omit to keep.
            city: New city; omit to keep, pass null or a blank string to clear.
            joined_on: Corrected join date YYYY-MM-DD; omit to keep.

        Returns:
            dict: member (the corrected record with its new roster_updated_at) and
            changed_fields listing what the write altered.
        """
        return self._run(self._update_member_identity, member_reference, reason_code,
                         expected_roster_updated_at, first_name, last_name, display_name,
                         date_of_birth, city, joined_on)

    def _update_member_identity(self, member_reference, reason_code, expected_roster_updated_at,
                                first_name, last_name, display_name, date_of_birth,
                                city, joined_on) -> dict:
        member = self._writable(member_reference)
        _choice(reason_code, ["IDENTITY_CORRECTION", "DESTINATION_CHANGED"], "reason_code")
        if not isinstance(expected_roster_updated_at, str) or \
                expected_roster_updated_at.strip() != member.roster_updated_at:
            raise _Refusal("STALE_ROSTER_UPDATED_AT",
                           "The member changed since you read it; re-read the member and retry.",
                           "expected_roster_updated_at")
        changed: List[str] = []
        updates: dict = {}
        if first_name is not None:
            value = _non_blank(first_name, "first_name")
            if value != member.first_name:
                updates["first_name"] = value
        if last_name is not None:
            value = _non_blank(last_name, "last_name")
            if value != member.last_name:
                updates["last_name"] = value
        if display_name is not None:
            value = _non_blank(display_name, "display_name")
            if value != member.display_name:
                updates["display_name"] = value
        if date_of_birth is not None:
            value = _parse_date(date_of_birth, "date_of_birth")
            if value > self._local_date():
                raise _Refusal("VALIDATION_ERROR", "date_of_birth must not be in the future.",
                               "date_of_birth")
            if value.isoformat() != member.date_of_birth:
                updates["date_of_birth"] = value.isoformat()
        if joined_on is not None:
            value = _parse_date(joined_on, "joined_on")
            if value > self._local_date():
                raise _Refusal("VALIDATION_ERROR", "joined_on must not be after today.", "joined_on")
            if value.isoformat() != member.joined_on:
                updates["joined_on"] = value.isoformat()
        if not (isinstance(city, str) and city == _OMIT):
            if city is None:
                new_city = None
            elif not isinstance(city, str):
                raise _Refusal("VALIDATION_ERROR", "city must be a string or null.", "city")
            else:
                new_city = city.strip() or None
            if new_city != member.city:
                updates["city"] = new_city
        if not updates:
            raise _Refusal("NO_CHANGE", "The supplied values already match the member record.")
        for key, value in updates.items():
            setattr(member, key, value)
            changed.append(key)
        self._touch(member)
        self._record_event(member.member_reference, "IDENTITY_UPDATED", reason_code, changed, None)
        return {"member": self._member_public(member), "changed_fields": changed}

    @tool
    def change_membership_status(
        self,
        member_reference: str,
        status: str,
        reason_code: str,
        note: str,
        effective_at: Optional[str] = None,
    ) -> dict:
        """Move a member between ACTIVE, LAPSED, SUSPENDED and RESIGNED, appending history.

        The current standing record becomes SUPERSEDED and a new CURRENT record is appended, so
        reinstatement stays auditable. Standing never creates, restores or clears consent.

        Args:
            member_reference: Roster key of the member whose standing changes; a merged alias is
                refused.
            status: ACTIVE, LAPSED, SUSPENDED or RESIGNED.
            reason_code: MEMBERSHIP_LAPSE, NON_PAYMENT, CONDUCT_SUSPENSION, MEMBER_RESIGNED,
                MEMBER_REINSTATEMENT or IDENTITY_CORRECTION.
            note: Explanation stored with the record; must be non-blank.
            effective_at: UTC instant the standing takes effect; defaults to current_time,
                back-dating allowed, a future instant is refused.

        Returns:
            dict: member (with membership_status, membership_status_effective_at and
            roster_updated_at) and status_history oldest-first including superseded records.
        """
        return self._run(self._change_membership_status, member_reference, status, reason_code,
                         note, effective_at)

    def _change_membership_status(self, member_reference, status, reason_code, note,
                                  effective_at) -> dict:
        member = self._writable(member_reference)
        _choice(status, MEMBERSHIP_STATUSES, "status")
        _choice(reason_code, ["MEMBERSHIP_LAPSE", "NON_PAYMENT", "CONDUCT_SUSPENSION",
                              "MEMBER_RESIGNED", "MEMBER_REINSTATEMENT", "IDENTITY_CORRECTION"],
                "reason_code")
        text = _non_blank(note, "note")
        now = self._now()
        if effective_at is None:
            effective = now
        else:
            effective = _parse_instant(effective_at, "effective_at")
            if effective > now:
                raise _Refusal("VALIDATION_ERROR", "effective_at must not be in the future.",
                               "effective_at")
        current = self._current_status_row(member.member_reference)
        if current.status == status and _parse_instant(current.effective_at, "effective_at") == effective:
            raise _Refusal("NO_CHANGE", "That standing and effective instant are already current.")
        if effective <= _parse_instant(current.effective_at, "effective_at"):
            raise _Refusal("VALIDATION_ERROR",
                           "effective_at must be strictly later than the standing record it replaces "
                           f"({current.effective_at}).", "effective_at")
        rows = self.config.status_records.setdefault(member.member_reference, [])
        for row in rows:
            if row.record_status == "CURRENT" and row.merge_event_reference is None:
                row.record_status = "SUPERSEDED"
        stamp = self._stamp()
        record = MembershipStatusRecord(
            status=status, effective_at=_fmt(effective), record_status="CURRENT",
            reason_code=reason_code, note=text, recorded_at=stamp)
        rows.append(record)
        member.membership_status = status
        member.membership_status_effective_at = _fmt(effective)
        self._touch(member)
        self._record_event(member.member_reference, "STATUS_CHANGED", reason_code,
                           ["membership_status", "membership_status_effective_at"], text)
        return {"member": self._member_public(member),
                "status_history": [self._status_public(r) for r in rows]}

    # -- destinations -------------------------------------------------------

    @tool
    def record_contact_channel(
        self,
        member_reference: str,
        channel: str,
        destination: str,
        reason_code: str,
    ) -> dict:
        """Set or repair a member's EMAIL or SMS destination without carrying consent over.

        The governing consent row keeps the destination it was given for, so a changed
        destination shows destination_matches_consent false until fresh consent is recorded.

        Args:
            member_reference: Roster key of the member; a merged alias is refused.
            channel: EMAIL or SMS.
            destination: EMAIL is an RFC 5322 addr-spec such as priya.raman@example.com (stored
                lowercased); SMS is an ITU-T E.164 number such as +16175550123.
            reason_code: DESTINATION_CHANGED or IDENTITY_CORRECTION.

        Returns:
            dict: member_reference, channel, destination, recorded_at, consent_status,
            destination_matches_consent, all channels, preferred_channel and roster_updated_at.
        """
        return self._run(self._record_contact_channel, member_reference, channel, destination,
                         reason_code)

    def _record_contact_channel(self, member_reference, channel, destination, reason_code) -> dict:
        member = self._writable(member_reference)
        _choice(channel, CHANNELS, "channel")
        _choice(reason_code, ["DESTINATION_CHANGED", "IDENTITY_CORRECTION"], "reason_code")
        if not isinstance(destination, str) or not destination.strip():
            raise _Refusal("VALIDATION_ERROR", f"destination is not a valid {channel} value.",
                           "destination")
        value = destination.strip()
        if channel == "EMAIL":
            value = value.lower()
            if not _email_ok(value):
                raise _Refusal("VALIDATION_ERROR",
                               "destination is not a valid RFC 5322 addr-spec for channel EMAIL.",
                               "destination")
        else:
            if not _e164_ok(value):
                raise _Refusal("VALIDATION_ERROR",
                               "destination is not a valid E.164 number for channel SMS.",
                               "destination")
        stamp = self._stamp()
        rows = self.config.contact_channels.setdefault(member.member_reference, [])
        existing = None
        for row in rows:
            if row.channel == channel:
                existing = row
        if existing is None:
            rows.append(ContactChannel(channel=channel, destination=value, recorded_at=stamp,
                                       reason_code=reason_code))
        else:
            existing.destination = value
            existing.recorded_at = stamp
            existing.reason_code = reason_code
        cleared: List[str] = []
        if member.preferred_channel == channel and not self._live_consent(member.member_reference, channel):
            member.preferred_channel = None
            cleared.append("preferred_channel")
        self._touch(member)
        changed = ["destination"] + cleared
        self._record_event(member.member_reference, "DESTINATION_RECORDED", reason_code, changed, None)
        return {
            "member_reference": member.member_reference,
            "channel": channel,
            "destination": value,
            "recorded_at": stamp,
            "consent_status": self._consent_status(member.member_reference, channel),
            "destination_matches_consent": self._live_consent(member.member_reference, channel),
            "channels": [self._channel_public(r) for r in rows],
            "preferred_channel": member.preferred_channel,
            "roster_updated_at": member.roster_updated_at,
        }

    @tool
    def record_emergency_contact(
        self,
        member_reference: str,
        contact_name: str,
        relationship_code: str,
        phone_e164: str,
        reason_code: str,
        alternate_phone_e164: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record or replace the member's emergency contact, keeping earlier versions.

        The emergency contact is a third party: it never becomes a reminder destination and
        never affects contactability. A number equal to the member's own SMS destination is
        refused.

        Args:
            member_reference: Roster key of the member; a merged alias is refused.
            contact_name: Full name of the emergency contact; must be non-blank.
            relationship_code: SPOUSE, PARTNER, PARENT, GUARDIAN, SIBLING, FRIEND or OTHER.
            phone_e164: Primary E.164 number, e.g. +16175550199.
            reason_code: IDENTITY_CORRECTION or DESTINATION_CHANGED.
            alternate_phone_e164: Optional second E.164 number.
            note: Free-text note such as availability; omit for null.

        Returns:
            dict: member_reference, emergency_contact (the current version),
            emergency_contact_history oldest-first with earlier versions is_current false, and
            roster_updated_at.
        """
        return self._run(self._record_emergency_contact, member_reference, contact_name,
                         relationship_code, phone_e164, reason_code, alternate_phone_e164, note)

    def _record_emergency_contact(self, member_reference, contact_name, relationship_code,
                                  phone_e164, reason_code, alternate_phone_e164, note) -> dict:
        member = self._writable(member_reference)
        name = _non_blank(contact_name, "contact_name")
        _choice(relationship_code, RELATIONSHIP_CODES, "relationship_code")
        _choice(reason_code, ["IDENTITY_CORRECTION", "DESTINATION_CHANGED"], "reason_code")
        if not isinstance(phone_e164, str) or not _e164_ok(phone_e164.strip()):
            raise _Refusal("VALIDATION_ERROR", "phone_e164 must be an ITU-T E.164 number.",
                           "phone_e164")
        primary = phone_e164.strip()
        alternate = None
        if alternate_phone_e164 is not None:
            if not isinstance(alternate_phone_e164, str) or not _e164_ok(alternate_phone_e164.strip()):
                raise _Refusal("VALIDATION_ERROR",
                               "alternate_phone_e164 must be an ITU-T E.164 number.",
                               "alternate_phone_e164")
            alternate = alternate_phone_e164.strip()
        if note is not None and not isinstance(note, str):
            raise _Refusal("VALIDATION_ERROR", "note must be a string or null.", "note")
        own = self._channel(member.member_reference, "SMS")
        if own is not None and own.destination in [primary, alternate]:
            raise _Refusal("EMERGENCY_CONTACT_PHONE_CONFLICTS_CHANNEL",
                           "The emergency contact number is also the member's own SMS destination.",
                           "phone_e164")
        stamp = self._stamp()
        rows = self.config.emergency_contacts.setdefault(member.member_reference, [])
        for row in rows:
            row.is_current = False
        record = EmergencyContact(
            member_reference=member.member_reference, contact_name=name,
            relationship_code=relationship_code, phone_e164=primary,
            alternate_phone_e164=alternate, note=(note.strip() if isinstance(note, str) and note.strip() else None),
            recorded_at=stamp, reason_code=reason_code, is_current=True)
        rows.append(record)
        self._touch(member)
        self._record_event(member.member_reference, "EMERGENCY_CONTACT_RECORDED", reason_code,
                           ["emergency_contact"], record.note)
        return {"member_reference": member.member_reference,
                "emergency_contact": self._emergency_public(record),
                "emergency_contact_history": [self._emergency_public(r) for r in rows],
                "roster_updated_at": member.roster_updated_at}

    # -- consent ------------------------------------------------------------

    @tool
    def record_communication_consent(
        self,
        member_reference: str,
        channel: str,
        consent_source: str,
        evidence_reference: str,
        consent_recorded_at: str,
    ) -> dict:
        """Record consent for exactly one channel, bound to that channel's current destination.

        The previous governing row for the channel (including a withdrawn one) becomes
        SUPERSEDED and the new row is ACTIVE, so an explicit new record is the only way to
        re-enable a withdrawn channel. Consent for one channel never touches the other.

        Args:
            member_reference: Roster key of the member; a merged alias is refused.
            channel: EMAIL or SMS; one channel per call.
            consent_source: SIGNED_FORM, WEB_FORM, VERBAL_RECORDED, EVENT_SIGNUP or
                PAPER_RENEWAL.
            evidence_reference: Reference to the form, call log or signup sheet; non-blank.
            consent_recorded_at: UTC instant the member gave consent; not in the future and not
                before the channel destination was recorded.

        Returns:
            dict: consent_record (with consent_record_reference and record_status) and the
            resulting audience_channel element plus roster_updated_at.
        """
        return self._run(self._record_communication_consent, member_reference, channel,
                         consent_source, evidence_reference, consent_recorded_at)

    def _record_communication_consent(self, member_reference, channel, consent_source,
                                      evidence_reference, consent_recorded_at) -> dict:
        member = self._writable(member_reference)
        _choice(channel, CHANNELS, "channel")
        _choice(consent_source, CONSENT_SOURCES, "consent_source")
        evidence = _non_blank(evidence_reference, "evidence_reference")
        gave = _parse_instant(consent_recorded_at, "consent_recorded_at")
        if gave > self._now():
            raise _Refusal("VALIDATION_ERROR", "consent_recorded_at must not be in the future.",
                           "consent_recorded_at")
        dest_row = self._channel(member.member_reference, channel)
        if dest_row is None:
            raise _Refusal("NO_DESTINATION",
                           "Record a destination on this channel before recording consent.",
                           "channel")
        if gave < _parse_instant(dest_row.recorded_at, "recorded_at"):
            raise _Refusal("VALIDATION_ERROR",
                           "consent_recorded_at must not be earlier than the channel destination "
                           f"was recorded ({dest_row.recorded_at}).", "consent_recorded_at")
        previous = self._governing(member.member_reference, channel)
        if previous is not None:
            previous.record_status = "SUPERSEDED"
        ref = self._next_consent_ref()
        row = ConsentRecord(
            consent_record_reference=ref, member_reference=member.member_reference,
            channel=channel, record_status="ACTIVE", consented_destination=dest_row.destination,
            consent_source=consent_source, evidence_reference=evidence,
            consent_recorded_at=_fmt(gave),
            supersedes_consent_record=previous.consent_record_reference if previous else None)
        self.config.consent_records[ref] = row
        self._touch(member)
        self._record_event(member.member_reference, "CONSENT_RECORDED", None,
                           ["consent_records"], evidence)
        element = next((c for c in self._audience(member.member_reference, False)["channels"]
                        if c["channel"] == channel), None)
        return {"consent_record": self._consent_public(row),
                "audience_channel": element,
                "roster_updated_at": member.roster_updated_at}

    @tool
    def withdraw_communication_consent(
        self,
        member_reference: str,
        channel: str,
        withdrawn_reason_code: str,
        note: str,
    ) -> dict:
        """Honour a member's do-not-contact decision for one channel or all channels.

        Every governing ACTIVE consent row on the targeted channel becomes WITHDRAWN effective
        now; membership standing is untouched and only a new record_communication_consent can
        re-enable the channel.

        Args:
            member_reference: Roster key of the member; a merged alias is refused.
            channel: EMAIL, SMS or ALL to withdraw every live channel.
            withdrawn_reason_code: MEMBER_REQUEST, CONTACT_PREFERENCE or COMPLAINT.
            note: How the request was received; must be non-blank.

        Returns:
            dict: member_reference, withdrawn rows (reference, channel, consented_destination,
            withdrawn_at, withdrawn_reason_code), preferred_channel and the recomputed audience.
        """
        return self._run(self._withdraw_communication_consent, member_reference, channel,
                         withdrawn_reason_code, note)

    def _withdraw_communication_consent(self, member_reference, channel, withdrawn_reason_code,
                                        note) -> dict:
        member = self._writable(member_reference)
        if channel == "ALL":
            targets = list(CHANNELS)
        else:
            _choice(channel, CHANNELS, "channel")
            targets = [channel]
        _choice(withdrawn_reason_code, WITHDRAWAL_REASON_CODES, "withdrawn_reason_code")
        text = _non_blank(note, "note")
        stamp = self._stamp()
        withdrawn: List[ConsentRecord] = []
        for target in targets:
            row = self._governing(member.member_reference, target)
            if row is not None and row.record_status == "ACTIVE":
                row.record_status = "WITHDRAWN"
                row.withdrawn_at = stamp
                row.withdrawn_reason_code = withdrawn_reason_code
                withdrawn.append(row)
        if not withdrawn:
            raise _Refusal("NO_LIVE_CONSENT",
                           "No active consent row exists on the requested channel.", "channel")
        if member.preferred_channel in [r.channel for r in withdrawn]:
            member.preferred_channel = None
        self._touch(member)
        for row in withdrawn:
            self._record_event(member.member_reference, "CONSENT_WITHDRAWN",
                               withdrawn_reason_code, ["consent_records"], text)
        return {
            "member_reference": member.member_reference,
            "withdrawn": [{"consent_record_reference": r.consent_record_reference,
                           "channel": r.channel,
                           "record_status": r.record_status,
                           "consented_destination": r.consented_destination,
                           "withdrawn_at": r.withdrawn_at,
                           "withdrawn_reason_code": r.withdrawn_reason_code} for r in withdrawn],
            "preferred_channel": member.preferred_channel,
            "audience": self._audience(member.member_reference, False),
        }

    @tool
    def retract_consent_record(
        self,
        member_reference: str,
        consent_record_reference: str,
        retraction_reason_code: str,
        note: str,
    ) -> dict:
        """Retract a consent row that was never the member's real consent.

        The row stays readable as RETRACTED and the channel falls back to the next governing row
        or NOT_RECORDED. The member's own withdrawal history is never revived or rewritten.

        Args:
            member_reference: Roster key of the member; a merged alias is refused.
            consent_record_reference: The CSR- row key from get_member's consents array.
            retraction_reason_code: BAD_EVIDENCE or IDENTITY_CORRECTION.
            note: What the clerical error was; must be non-blank.

        Returns:
            dict: member_reference, the retracted consent_record, channel_consent_status,
            preferred_channel and the recomputed audience.
        """
        return self._run(self._retract_consent_record, member_reference,
                         consent_record_reference, retraction_reason_code, note)

    def _retract_consent_record(self, member_reference, consent_record_reference,
                                retraction_reason_code, note) -> dict:
        member = self._writable(member_reference)
        row = self.config.consent_records.get(consent_record_reference) \
            if isinstance(consent_record_reference, str) else None
        if row is None or row.member_reference != member.member_reference:
            raise _Refusal("CONSENT_RECORD_NOT_FOUND",
                           "No consent row with that reference belongs to this member.",
                           "consent_record_reference")
        if row.record_status in ("RETRACTED", "MERGE_DUPLICATE"):
            raise _Refusal("CONSENT_RECORD_NOT_RETRACTABLE",
                           "This consent row is already retracted or was closed by a merge.",
                           "consent_record_reference")
        _choice(retraction_reason_code, RETRACTION_REASON_CODES, "retraction_reason_code")
        text = _non_blank(note, "note")
        row.record_status = "RETRACTED"
        row.retracted_at = self._stamp()
        row.retraction_reason_code = retraction_reason_code
        status = self._consent_status(member.member_reference, row.channel)
        if member.preferred_channel == row.channel and \
                not self._live_consent(member.member_reference, row.channel):
            member.preferred_channel = None
        self._touch(member)
        self._record_event(member.member_reference, "CONSENT_RETRACTED", retraction_reason_code,
                           ["consent_records"], text)
        return {"member_reference": member.member_reference,
                "consent_record": self._consent_public(row),
                "channel_consent_status": status,
                "preferred_channel": member.preferred_channel,
                "audience": self._audience(member.member_reference, False)}

    @tool
    def set_preferred_channel(
        self,
        member_reference: str,
        preferred_channel: Optional[str],
    ) -> dict:
        """Set or clear the member's preferred channel as an ordering hint for ReminderDesk.

        A named channel must currently be CONSENTED with a matching destination; clearing is
        always accepted. This changes ordering only and never creates consent.

        Args:
            member_reference: Roster key of the member; a merged alias is refused.
            preferred_channel: EMAIL, SMS, or null to clear the preference.

        Returns:
            dict: member_reference, preferred_channel, the recomputed audience and
            roster_updated_at.
        """
        return self._run(self._set_preferred_channel, member_reference, preferred_channel)

    def _set_preferred_channel(self, member_reference, preferred_channel) -> dict:
        member = self._writable(member_reference)
        if preferred_channel is not None:
            _choice(preferred_channel, CHANNELS, "preferred_channel")
            if not self._live_consent(member.member_reference, preferred_channel):
                raise _Refusal("CHANNEL_NOT_CONSENTED",
                               "The channel must be consented with a matching destination before "
                               "it can be preferred.", "preferred_channel")
        if preferred_channel == member.preferred_channel:
            raise _Refusal("NO_CHANGE", "That channel is already the preferred channel.")
        member.preferred_channel = preferred_channel
        self._touch(member)
        self._record_event(member.member_reference, "PREFERRED_CHANNEL_SET", None,
                           ["preferred_channel"], None)
        return {"member_reference": member.member_reference,
                "preferred_channel": member.preferred_channel,
                "audience": self._audience(member.member_reference, False),
                "roster_updated_at": member.roster_updated_at}

    # -- identity merge -----------------------------------------------------

    @tool
    def merge_members(
        self,
        survivor_member_reference: str,
        duplicate_member_reference: str,
        reason_code: str,
        note: str,
    ) -> dict:
        """Merge a duplicate member record into a survivor, keeping the alias resolvable.

        Destinations the survivor lacks move across, the duplicate's consent rows close as
        MERGE_DUPLICATE, its standing history and emergency contact versions transfer, and its
        reference keeps resolving on reads while consequential writes are refused.

        Args:
            survivor_member_reference: Reference of the record that keeps governing the member.
            duplicate_member_reference: Reference of the record to merge away; it becomes an alias.
            reason_code: MERGE_DUPLICATE.
            note: Why the records are the same person; must be non-blank.

        Returns:
            dict: survivor and duplicate summaries plus merge (audit_reference, transferred and
            retained channels, closed consent records and transfer counts).
        """
        return self._run(self._merge_members, survivor_member_reference,
                         duplicate_member_reference, reason_code, note)

    def _merge_members(self, survivor_ref, duplicate_ref, reason_code, note) -> dict:
        survivor = self._writable(survivor_ref)
        duplicate = self._writable(duplicate_ref)
        if survivor.member_reference == duplicate.member_reference:
            raise _Refusal("SAME_MEMBER", "A member cannot be merged into itself.",
                           "duplicate_member_reference")
        _choice(reason_code, ["MERGE_DUPLICATE"], "reason_code")
        text = _non_blank(note, "note")
        sref, dref = survivor.member_reference, duplicate.member_reference
        for channel in CHANNELS:
            s_dest = self._channel(sref, channel)
            d_dest = self._channel(dref, channel)
            if s_dest is not None and d_dest is not None and s_dest.destination != d_dest.destination:
                raise _Refusal("DESTINATION_CONFLICT",
                               f"Both records hold different {channel} destinations; reconcile with "
                               "record_contact_channel before merging.", "duplicate_member_reference")
            s_status = self._consent_status(sref, channel) if self._governing(sref, channel) else None
            d_status = self._consent_status(dref, channel) if self._governing(dref, channel) else None
            if s_status is not None and d_status is not None and s_status != d_status:
                raise _Refusal("CONSENT_CONFLICT",
                               f"Both records hold live consent rows on {channel} with different "
                               "statuses; reconcile consent before merging.",
                               "duplicate_member_reference")
        stamp = self._stamp()
        audit_ref = self._next_audit_ref()
        transferred: List[str] = []
        retained: List[str] = []
        for row in list(self.config.contact_channels.get(dref, [])):
            if self._channel(sref, row.channel) is None:
                row.merge_event_reference = audit_ref
                self.config.contact_channels.setdefault(sref, []).append(row)
                self.config.contact_channels[dref].remove(row)
                transferred.append(row.channel)
            else:
                retained.append(row.channel)
        closed: List[str] = []
        for row in list(self._consent_rows(dref)):
            if row.record_status in ("ACTIVE", "WITHDRAWN", "SUPERSEDED"):
                row.restore_record_status = row.record_status
                row.record_status = "MERGE_DUPLICATE"
                row.retraction_reason_code = "MERGE_DUPLICATE"
                row.merge_event_reference = audit_ref
                row.member_reference = sref
                closed.append(row.consent_record_reference)
        status_count = 0
        for row in self.config.status_records.get(dref, []):
            if row.merge_event_reference is None:
                row.merge_event_reference = audit_ref
                status_count += 1
        self.config.status_records.setdefault(sref, [])
        for row in self.config.status_records.get(dref, []):
            self.config.status_records[sref].append(row)
        self.config.status_records[dref] = []
        em_count = 0
        for row in self.config.emergency_contacts.get(dref, []):
            row.is_current = False
            row.merge_event_reference = audit_ref
            self.config.emergency_contacts.setdefault(sref, []).append(row)
            em_count += 1
        self.config.emergency_contacts[dref] = []
        for row in self.config.emergency_contacts.get(sref, []):
            row.is_current = False
        current_contacts = [r for r in self.config.emergency_contacts.get(sref, [])
                            if r.merge_event_reference != audit_ref]
        if current_contacts:
            current_contacts[-1].is_current = True
        elif self.config.emergency_contacts.get(sref):
            self.config.emergency_contacts[sref][-1].is_current = True
        duplicate.preferred_channel = None
        duplicate.merged_into_member_reference = sref
        duplicate.merge_event_reference = audit_ref
        self._touch(duplicate)
        self._touch(survivor)
        self.config.roster_events[audit_ref] = RosterEvent(
            audit_reference=audit_ref, occurred_at=stamp, actor=ACTOR, subject_reference=sref,
            event_kind="MEMBERS_MERGED", reason_code=reason_code,
            changed_fields=["merged_into_member_reference", "contact_channels", "consent_records"],
            note=text)
        return {
            "survivor": self._member_public(survivor),
            "duplicate": self._member_public(duplicate),
            "merge": {
                "audit_reference": audit_ref,
                "occurred_at": stamp,
                "transferred_channels": transferred,
                "retained_on_duplicate_channels": retained,
                "closed_consent_records": closed,
                "transferred_status_records": status_count,
                "transferred_emergency_contact_versions": em_count,
            },
        }

    @tool
    def unmerge_member(
        self,
        member_reference: str,
        reason_code: str,
        note: str,
    ) -> dict:
        """Restore a wrongly merged record, clearing its redirect while keeping both events.

        Only the rows transferred by that merge move back; the call is refused when the survivor
        holds rows recorded after the merge instant, because those cannot be attributed.

        Args:
            member_reference: Reference of the merged-away record to restore.
            reason_code: UNMERGE_MISTAKE.
            note: Why the merge was wrong; must be non-blank.

        Returns:
            dict: restored_member and former_survivor summaries plus unmerge
            (audit_reference, reverted_merge_reference and the restored row counts).
        """
        return self._run(self._unmerge_member, member_reference, reason_code, note)

    def _unmerge_member(self, member_reference, reason_code, note) -> dict:
        duplicate = self._member(member_reference)
        if not duplicate.merged_into_member_reference:
            raise _Refusal("MEMBER_NOT_MERGED", "That reference is not merged into another member.",
                           "member_reference")
        _choice(reason_code, ["UNMERGE_MISTAKE"], "reason_code")
        text = _non_blank(note, "note")
        survivor = self.config.members.get(duplicate.merged_into_member_reference)
        if survivor is None:
            raise _Refusal("MEMBER_NOT_FOUND", "The survivor record no longer exists.",
                           "member_reference")
        merge_ref = duplicate.merge_event_reference
        merge_event = self.config.roster_events.get(merge_ref) if merge_ref else None
        if merge_event is None:
            raise _Refusal("MEMBER_NOT_MERGED", "No merge event is recorded for that reference.",
                           "member_reference")
        merge_at = _parse_instant(merge_event.occurred_at, "occurred_at")
        sref, dref = survivor.member_reference, duplicate.member_reference
        for row in self.config.contact_channels.get(sref, []):
            if _parse_instant(row.recorded_at, "recorded_at") > merge_at:
                raise _Refusal("POST_MERGE_CHANGES_UNATTRIBUTABLE",
                               "The survivor changed after the merge; reconcile those changes before "
                               "unmerging.", "member_reference")
        for row in self._consent_rows(sref):
            if row.merge_event_reference != merge_ref and \
                    _parse_instant(row.consent_recorded_at, "consent_recorded_at") > merge_at:
                raise _Refusal("POST_MERGE_CHANGES_UNATTRIBUTABLE",
                               "The survivor changed after the merge; reconcile those changes before "
                               "unmerging.", "member_reference")
        for row in self.config.status_records.get(sref, []):
            if row.merge_event_reference != merge_ref and \
                    _parse_instant(row.recorded_at, "recorded_at") > merge_at:
                raise _Refusal("POST_MERGE_CHANGES_UNATTRIBUTABLE",
                               "The survivor changed after the merge; reconcile those changes before "
                               "unmerging.", "member_reference")
        for row in self.config.emergency_contacts.get(sref, []):
            if row.merge_event_reference != merge_ref and \
                    _parse_instant(row.recorded_at, "recorded_at") > merge_at:
                raise _Refusal("POST_MERGE_CHANGES_UNATTRIBUTABLE",
                               "The survivor changed after the merge; reconcile those changes before "
                               "unmerging.", "member_reference")
        stamp = self._stamp()
        restored_channels: List[str] = []
        for row in list(self.config.contact_channels.get(sref, [])):
            if row.merge_event_reference == merge_ref:
                row.merge_event_reference = None
                self.config.contact_channels.setdefault(dref, []).append(row)
                self.config.contact_channels[sref].remove(row)
                restored_channels.append(row.channel)
        restored_consents: List[str] = []
        for row in self.config.consent_records.values():
            if row.merge_event_reference == merge_ref and row.record_status == "MERGE_DUPLICATE":
                row.record_status = row.restore_record_status or "ACTIVE"
                row.restore_record_status = None
                row.retraction_reason_code = None
                row.merge_event_reference = None
                row.member_reference = dref
                restored_consents.append(row.consent_record_reference)
        restored_status = 0
        survivors_rows = []
        for row in self.config.status_records.get(sref, []):
            if row.merge_event_reference == merge_ref:
                row.merge_event_reference = None
                self.config.status_records.setdefault(dref, []).append(row)
                restored_status += 1
            else:
                survivors_rows.append(row)
        self.config.status_records[sref] = survivors_rows
        restored_contacts = 0
        for row in list(self.config.emergency_contacts.get(sref, [])):
            if row.merge_event_reference == merge_ref:
                row.merge_event_reference = None
                self.config.emergency_contacts.setdefault(dref, []).append(row)
                self.config.emergency_contacts[sref].remove(row)
                restored_contacts += 1
        for rows in (self.config.emergency_contacts.get(dref, []),
                     self.config.emergency_contacts.get(sref, [])):
            for row in rows:
                row.is_current = False
        for ref_key in (dref, sref):
            own = [r for r in self.config.emergency_contacts.get(ref_key, [])]
            if own:
                own[-1].is_current = True
        for ref_key, member in ((dref, duplicate), (sref, survivor)):
            current = [r for r in self.config.status_records.get(ref_key, [])
                       if r.record_status == "CURRENT"]
            if current:
                member.membership_status = current[-1].status
                member.membership_status_effective_at = current[-1].effective_at
        duplicate.merged_into_member_reference = None
        duplicate.merge_event_reference = None
        self._touch(duplicate)
        self._touch(survivor)
        audit_ref = self._record_event(dref, "MEMBER_UNMERGED", reason_code,
                                       ["merged_into_member_reference", "contact_channels",
                                        "consent_records"], text)
        return {
            "restored_member": self._member_public(duplicate),
            "former_survivor": self._member_public(survivor),
            "unmerge": {
                "audit_reference": audit_ref,
                "occurred_at": stamp,
                "reverted_merge_reference": merge_ref,
                "restored_channels": restored_channels,
                "restored_consent_records": restored_consents,
                "restored_status_records": restored_status,
                "restored_emergency_contact_versions": restored_contacts,
            },
        }


# ---------------------------------------------------------------------------
# Authoring hook
# ---------------------------------------------------------------------------

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break roster links, consent binding or history."""
    members = after.get("members") or {}
    status_records = after.get("status_records") or {}
    channels = after.get("contact_channels") or {}
    consents = after.get("consent_records") or {}
    events = after.get("roster_events") or {}
    emergency_contacts = after.get("emergency_contacts") or {}

    for key, member in members.items():
        ref = member.get("member_reference")
        if ref != key:
            raise ValueError(
                f"members[{key}]: member_reference must equal the map key; accepted value '{key}'.")
        target = member.get("merged_into_member_reference")
        if target is not None:
            if target == key or target not in members:
                raise ValueError(
                    f"members[{key}].merged_into_member_reference must name an existing other "
                    f"member; accepted values are member references other than '{key}'.")
            if members[target].get("merged_into_member_reference"):
                raise ValueError(
                    f"members[{key}].merged_into_member_reference '{target}' is itself merged; "
                    "point at the surviving member instead.")
        rows = status_records.get(key) or []
        current = [r for r in rows
                   if r.get("record_status") == "CURRENT" and not r.get("merge_event_reference")]
        if member.get("merged_into_member_reference"):
            if current:
                raise ValueError(
                    f"status_records[{key}] belongs to a merged alias, so none of its rows may "
                    "govern standing; clear record_status to SUPERSEDED or move the row to the "
                    "survivor.")
        else:
            if not rows:
                raise ValueError(
                    f"status_records[{key}] must list at least the ACTIVE enrollment record.")
            if len(current) != 1:
                raise ValueError(
                    f"status_records[{key}] must hold exactly one CURRENT record not transferred by "
                    f"a merge; found {len(current)}.")
            latest = current[-1]
            if member.get("membership_status") != latest.get("status") or \
                    member.get("membership_status_effective_at") != latest.get("effective_at"):
                raise ValueError(
                    f"members[{key}].membership_status and membership_status_effective_at must "
                    f"mirror the CURRENT status record ('{latest.get('status')}' at "
                    f"'{latest.get('effective_at')}').")
        for row in emergency_contacts.get(key) or []:
            if row.get("member_reference") != key:
                raise ValueError(
                    f"emergency_contacts[{key}] rows must carry member_reference '{key}'; found "
                    f"'{row.get('member_reference')}'.")
        if member.get("preferred_channel") not in (None, "EMAIL", "SMS"):
            raise ValueError(
                f"members[{key}].preferred_channel must be EMAIL, SMS or null.")
        for row in channels.get(key) or []:
            if row.get("merge_event_reference"):
                continue
            seen = [r.get("channel") for r in channels.get(key) or []
                    if not r.get("merge_event_reference")]
            if seen.count(row.get("channel")) > 1:
                raise ValueError(
                    f"contact_channels[{key}] must hold at most one row per channel.")

    for csr, row in consents.items():
        if row.get("consent_record_reference") != csr:
            raise ValueError(
                f"consent_records[{csr}]: consent_record_reference must equal the map key; "
                f"accepted value '{csr}'.")
        owner = row.get("member_reference")
        if owner not in members:
            raise ValueError(
                f"consent_records[{csr}].member_reference '{owner}' is not on the roster.")
        if row.get("record_status") in ("ACTIVE", "WITHDRAWN", "SUPERSEDED"):
            dest = None
            for ch in channels.get(owner) or []:
                if ch.get("channel") == row.get("channel"):
                    dest = ch.get("destination")
            if dest is None:
                raise ValueError(
                    f"consent_records[{csr}] is {row.get('record_status')} but member '{owner}' has "
                    f"no {row.get('channel')} destination; record the destination first.")
        if row.get("record_status") == "WITHDRAWN" and not row.get("withdrawn_at"):
            raise ValueError(
                f"consent_records[{csr}].withdrawn_at is required when record_status is WITHDRAWN.")

    for aud, row in events.items():
        if row.get("audit_reference") != aud:
            raise ValueError(
                f"roster_events[{aud}]: audit_reference must equal the map key; accepted '{aud}'.")
        if row.get("subject_reference") not in members:
            raise ValueError(
                f"roster_events[{aud}].subject_reference '{row.get('subject_reference')}' is not on "
                "the roster.")

    if mode == "advance":
        # No external effect drives this roster: nothing but the roster facts themselves may move,
        # and the invariants above already cover every row. An Advance edit that only touches
        # rows the roster owns is therefore accepted; a changed clock or counter is host-owned.
        return


TOOL_CLASS = MemberRoster

