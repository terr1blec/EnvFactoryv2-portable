"""Employer Conversations Workspace — Close CRM API (scoped).

Tracks employer conversations about scheduling flexibility and tuition
assistance: employers are Leads, people are Contacts, phone conversations are
Call activities, meeting details are Note activities, follow-up reminders are
Tasks, and the two topic statuses live in lead custom fields and lead status
stages.
"""

import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Type aliases
# ---------------------------------------------------------------------------
ScalarValue = Union[str, bool, int, float]
CustomFieldValue = Union[ScalarValue, None, List[ScalarValue]]


# ---------------------------------------------------------------------------
# Nested value objects
# ---------------------------------------------------------------------------
class LeadAddress(BaseModel):
    """A physical address on a lead."""

    address_1: Optional[str] = Field(default=None, description="First address line")
    address_2: Optional[str] = Field(default=None, description="Second address line")
    city: Optional[str] = Field(default=None, description="City")
    state: Optional[str] = Field(default=None, description="State or province")
    zipcode: Optional[str] = Field(default=None, description="Postal code")
    country: Optional[str] = Field(default=None, description="Country")
    label: Optional[str] = Field(default=None, description="Address label, e.g. work")
    tz_ids: List[str] = Field(default_factory=list, description="IANA timezone ids")


class ContactPhone(BaseModel):
    """A phone number on a contact."""

    phone: Optional[str] = Field(default=None, description="E.164 phone number")
    phone_formatted: Optional[str] = Field(default=None, description="Human-readable phone number")
    type: Optional[str] = Field(default=None, description="Phone type, e.g. office")
    country: Optional[str] = Field(default=None, description="Country code")
    outbound_sms_blocked: bool = Field(default=False, description="Whether outbound SMS is blocked")
    tz_ids: List[str] = Field(default_factory=list, description="IANA timezone ids")


class ContactEmail(BaseModel):
    """An email address on a contact."""

    email: Optional[str] = Field(default=None, description="Email address")
    type: Optional[str] = Field(default=None, description="Email type, e.g. work")
    is_unsubscribed: bool = Field(default=False, description="Whether the contact unsubscribed")


class ContactUrl(BaseModel):
    """A URL on a contact."""

    url: Optional[str] = Field(default=None, description="URL")
    type: Optional[str] = Field(default=None, description="URL type")


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------
class User(BaseModel):
    """A workspace user."""

    id: str = Field(..., description="User id, e.g. user_me")
    email: str = Field(default="", description="User email")
    first_name: str = Field(default="", description="First name")
    last_name: str = Field(default="", description="Last name")
    is_admin: bool = Field(default=False, description="Whether the user is an admin")
    organization_id: str = Field(default="org_1", description="Workspace id")
    date_created: str = Field(default="", description="Creation timestamp")
    date_updated: str = Field(default="", description="Update timestamp")


class LeadStatus(BaseModel):
    """A conversation stage for a lead."""

    id: str = Field(..., description="Status id, e.g. stat_01")
    label: str = Field(default="", description="Human label")
    type: str = Field(default="Potential", description="Potential, Active, or Inactive")
    is_default: bool = Field(default=False, description="Whether this is the default status")
    organization_id: str = Field(default="org_1", description="Workspace id")


class CallOutcome(BaseModel):
    """A user-defined call outcome."""

    id: str = Field(..., description="Outcome id, e.g. outc_01")
    label: str = Field(default="", description="Outcome label")
    organization_id: str = Field(default="org_1", description="Workspace id")
    date_created: str = Field(default="", description="Creation timestamp")


class CustomField(BaseModel):
    """A lead custom-field definition."""

    id: str = Field(..., description="Custom field id, e.g. cf_sched_flex")
    name: Optional[str] = Field(default=None, description="Display name")
    description: Optional[str] = Field(default=None, description="Description")
    type: str = Field(..., description="Field type")
    accepts_multiple_values: bool = Field(default=False, description="Whether the field stores an array")
    choices: List[str] = Field(default_factory=list, description="Allowed values for choice types")
    is_required: bool = Field(default=False, description="Whether a value is required")
    organization_id: str = Field(default="org_1", description="Workspace id")
    created_by: str = Field(default="user_me", description="Creator user id")
    date_created: str = Field(default="", description="Creation timestamp")
    date_updated: str = Field(default="", description="Update timestamp")


# ---------------------------------------------------------------------------
# Core entities
# ---------------------------------------------------------------------------
class Lead(BaseModel):
    """An employer (Close lead)."""

    id: str = Field(..., description="Lead id, e.g. lead_1")
    name: Optional[str] = Field(default=None, description="Employer name")
    display_name: str = Field(default="", description="Computed display name")
    description: Optional[str] = Field(default=None, description="Freeform context")
    status_id: str = Field(..., description="Conversation stage id")
    status_label: str = Field(default="", description="Status label")
    addresses: List[LeadAddress] = Field(default_factory=list, description="Lead addresses")
    url: Optional[str] = Field(default=None, description="Employer website")
    organization_id: str = Field(default="org_1", description="Workspace id")
    created_by: Optional[str] = Field(default="user_me", description="Creator user id")
    created_by_name: Optional[str] = Field(default="Alex Morgan", description="Creator display name")
    date_created: str = Field(default="", description="Creation timestamp")
    date_updated: str = Field(default="", description="Update timestamp")
    updated_by: Optional[str] = Field(default=None, description="Last updater user id")
    updated_by_name: Optional[str] = Field(default=None, description="Last updater display name")
    source: Optional[str] = Field(default=None, description="Lead source")
    custom: Dict[str, CustomFieldValue] = Field(default_factory=dict, description="Custom field values by cf_ id")


class Contact(BaseModel):
    """A person at an employer."""

    id: str = Field(..., description="Contact id, e.g. cont_1")
    name: Optional[str] = Field(default=None, description="Person's name")
    display_name: str = Field(default="", description="Computed display name")
    title: Optional[str] = Field(default=None, description="Job title")
    lead_id: str = Field(..., description="Parent lead id")
    organization_id: str = Field(default="org_1", description="Workspace id")
    phones: List[ContactPhone] = Field(default_factory=list, description="Phone numbers")
    emails: List[ContactEmail] = Field(default_factory=list, description="Email addresses")
    urls: List[ContactUrl] = Field(default_factory=list, description="URLs")
    timezone: Optional[str] = Field(default=None, description="IANA timezone")
    timezone_source: Optional[str] = Field(default=None, description="Timezone source")
    created_by: Optional[str] = Field(default="user_me", description="Creator user id")
    updated_by: Optional[str] = Field(default=None, description="Last updater user id")
    date_created: str = Field(default="", description="Creation timestamp")
    date_updated: str = Field(default="", description="Update timestamp")
    custom: Dict[str, CustomFieldValue] = Field(default_factory=dict, description="Custom field values by cf_ id")


class CallActivity(BaseModel):
    """A logged phone call."""

    id: str = Field(..., description="Call activity id, e.g. call_1")
    activity_type: str = Field(default="Call", description="Discriminator (serialized as _type)")
    activity_at: Optional[str] = Field(default=None, description="When the call happened")
    lead_id: str = Field(..., description="Parent lead id")
    contact_id: Optional[str] = Field(default=None, description="Contact spoken to")
    organization_id: str = Field(default="org_1", description="Workspace id")
    user_id: str = Field(default="user_me", description="User who made/received the call")
    user_name: str = Field(default="Alex Morgan", description="User display name")
    users: List[str] = Field(default_factory=list, description="Users involved")
    direction: str = Field(default="outbound", description="inbound or outbound")
    disposition: str = Field(default="answered", description="Derived disposition")
    status: str = Field(default="completed", description="Call status")
    duration: Optional[int] = Field(default=None, ge=0, description="Duration in seconds")
    phone: Optional[str] = Field(default=None, description="E.164 phone number")
    note: Optional[str] = Field(default=None, description="Plaintext summary")
    note_html: Optional[str] = Field(default=None, description="HTML summary")
    outcome_id: Optional[str] = Field(default=None, description="Call outcome id")
    cost: float = Field(default=0, description="Cost in US cents")
    call_method: str = Field(default="regular", description="regular, power, or predictive")
    source: str = Field(default="External", description="Source")
    recording_url: Optional[str] = Field(default=None, description="Recording URL")
    voicemail_url: Optional[str] = Field(default=None, description="Voicemail URL")
    sequence_id: Optional[str] = Field(default=None, description="Sequence id")
    sequence_name: Optional[str] = Field(default=None, description="Sequence name")
    sequence_subscription_id: Optional[str] = Field(default=None, description="Sequence subscription id")
    created_by: Optional[str] = Field(default="user_me", description="Creator user id")
    created_by_name: Optional[str] = Field(default="Alex Morgan", description="Creator display name")
    date_created: str = Field(default="", description="Creation timestamp")
    date_updated: str = Field(default="", description="Update timestamp")
    updated_by: Optional[str] = Field(default=None, description="Last updater user id")
    updated_by_name: Optional[str] = Field(default=None, description="Last updater display name")


class NoteActivity(BaseModel):
    """A freeform conversation note."""

    id: str = Field(..., description="Note activity id, e.g. note_1")
    activity_type: str = Field(default="Note", description="Discriminator (serialized as _type)")
    activity_at: Optional[str] = Field(default=None, description="When the note was made")
    lead_id: str = Field(..., description="Parent lead id")
    contact_id: Optional[str] = Field(default=None, description="Contact involved")
    organization_id: str = Field(default="org_1", description="Workspace id")
    user_id: str = Field(default="user_me", description="Author user id")
    note: Optional[str] = Field(default=None, description="Plaintext note")
    note_html: Optional[str] = Field(default=None, description="HTML note")
    created_by: Optional[str] = Field(default="user_me", description="Creator user id")
    updated_by: Optional[str] = Field(default=None, description="Last updater user id")
    date_created: str = Field(default="", description="Creation timestamp")
    date_updated: str = Field(default="", description="Update timestamp")


class Task(BaseModel):
    """A follow-up reminder."""

    id: str = Field(..., description="Task id, e.g. task_1")
    activity_type: str = Field(default="lead", description="Task kind (serialized as _type)")
    lead_id: str = Field(..., description="Parent lead id")
    contact_id: Optional[str] = Field(default=None, description="Contact to follow up with")
    organization_id: str = Field(default="org_1", description="Workspace id")
    assigned_to: str = Field(default="user_me", description="Assignee user id")
    assigned_to_name: str = Field(default="Alex Morgan", description="Assignee display name")
    created_by: Optional[str] = Field(default="user_me", description="Creator user id")
    updated_by: Optional[str] = Field(default=None, description="Last updater user id")
    date: Optional[str] = Field(default=None, description="Actionable date")
    due_date: Optional[str] = Field(default=None, description="Deprecated due date")
    is_complete: bool = Field(default=False, description="Completion state")
    is_dateless: bool = Field(default=False, description="Whether the task has no date")
    text: Optional[str] = Field(default=None, description="Reminder text")
    priority: str = Field(default="medium", description="high or medium")
    object_type: Optional[str] = Field(default=None, description="Related object type")
    object_id: Optional[str] = Field(default=None, description="Related object id")
    resolution: Optional[str] = Field(default=None, description="Resolution for completed tasks")
    date_created: str = Field(default="", description="Creation timestamp")
    date_updated: str = Field(default="", description="Update timestamp")


# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------
def _default_users() -> Dict[str, User]:
    return {
        "user_me": User(
            id="user_me", email="alex@example.com", first_name="Alex", last_name="Morgan",
            is_admin=True, organization_id="org_1",
            date_created="2026-01-10T09:00:00+00:00", date_updated="2026-01-10T09:00:00+00:00",
        ),
        "user_2": User(
            id="user_2", email="jordan@example.com", first_name="Jordan", last_name="Lee",
            is_admin=False, organization_id="org_1",
            date_created="2026-01-10T09:00:00+00:00", date_updated="2026-01-10T09:00:00+00:00",
        ),
    }


def _default_lead_statuses() -> Dict[str, LeadStatus]:
    rows = [
        ("stat_01", "New Lead", "Potential", True),
        ("stat_02", "Contacted", "Potential", False),
        ("stat_03", "Request in Review", "Active", False),
        ("stat_04", "In Conversation", "Active", False),
        ("stat_05", "Approved", "Active", False),
        ("stat_06", "Declined", "Inactive", False),
        ("stat_07", "Not Interested", "Inactive", False),
        ("stat_08", "No Response", "Inactive", False),
        ("stat_09", "On Hold", "Inactive", False),
        ("stat_10", "Resolved", "Inactive", False),
    ]
    return {
        sid: LeadStatus(id=sid, label=label, type=typ, is_default=is_def, organization_id="org_1")
        for sid, label, typ, is_def in rows
    }


def _default_call_outcomes() -> Dict[str, CallOutcome]:
    labels = [
        ("outc_01", "Spoke to HR"),
        ("outc_02", "Left Voicemail"),
        ("outc_03", "Discussed Schedule"),
        ("outc_04", "Tuition Info Sent"),
        ("outc_05", "Requested Paperwork"),
        ("outc_06", "Will Call Back"),
        ("outc_07", "No Answer"),
        ("outc_08", "Not Interested"),
        ("outc_09", "Appointment Set"),
        ("outc_10", "Decision Made"),
    ]
    return {
        oid: CallOutcome(id=oid, label=label, organization_id="org_1", date_created="2026-01-10T09:00:00+00:00")
        for oid, label in labels
    }


def _default_custom_fields() -> Dict[str, CustomField]:
    return {
        "cf_sched_flex": CustomField(
            id="cf_sched_flex", name="Scheduling Flexibility Status",
            description="Where the scheduling flexibility request stands with this employer",
            type="single_choice", accepts_multiple_values=False,
            choices=["not_requested", "requested", "in_review", "approved", "denied"],
            is_required=False, organization_id="org_1", created_by="user_me",
            date_created="2026-01-10T09:00:00+00:00", date_updated="2026-01-10T09:00:00+00:00",
        ),
        "cf_tuition": CustomField(
            id="cf_tuition", name="Tuition Assistance Status",
            description="Where the tuition assistance request stands with this employer",
            type="single_choice", accepts_multiple_values=False,
            choices=["not_requested", "requested", "in_review", "approved", "denied"],
            is_required=False, organization_id="org_1", created_by="user_me",
            date_created="2026-01-10T09:00:00+00:00", date_updated="2026-01-10T09:00:00+00:00",
        ),
        "cf_tuition_amount": CustomField(
            id="cf_tuition_amount", name="Tuition Assistance Amount (USD)",
            description="Dollar amount of tuition assistance",
            type="number", accepts_multiple_values=False, is_required=False,
            organization_id="org_1", created_by="user_me",
            date_created="2026-01-10T09:00:00+00:00", date_updated="2026-01-10T09:00:00+00:00",
        ),
        "cf_desired_hours": CustomField(
            id="cf_desired_hours", name="Desired Hours / Week",
            description="Weekly hours the employer can offer",
            type="number", accepts_multiple_values=False, is_required=False,
            organization_id="org_1", created_by="user_me",
            date_created="2026-01-10T09:00:00+00:00", date_updated="2026-01-10T09:00:00+00:00",
        ),
        "cf_avail_notes": CustomField(
            id="cf_avail_notes", name="Availability & Scheduling Notes",
            description="Notes about availability and scheduling",
            type="textarea", accepts_multiple_values=False, is_required=False,
            organization_id="org_1", created_by="user_me",
            date_created="2026-01-10T09:00:00+00:00", date_updated="2026-01-10T09:00:00+00:00",
        ),
    }


class WorkspaceState(BaseModel):
    """Complete state of the employer-conversations workspace."""

    current_time: str = Field(default="2026-01-20T15:00:00+00:00", description="Workspace clock (deterministic)")
    organization_id: str = Field(default="org_1", description="Workspace id")
    authenticated_user: str = Field(default="user_me", description="Authenticated user id")
    next_ids: Dict[str, int] = Field(
        default_factory=lambda: {"lead": 1, "contact": 1, "call": 1, "note": 1, "task": 1, "custom_field": 1},
        description="Deterministic id counters",
    )
    users: Dict[str, User] = Field(default_factory=_default_users, description="Workspace users")
    lead_statuses: Dict[str, LeadStatus] = Field(default_factory=_default_lead_statuses, description="Conversation stages")
    call_outcomes: Dict[str, CallOutcome] = Field(default_factory=_default_call_outcomes, description="Call outcomes")
    custom_fields: Dict[str, CustomField] = Field(default_factory=_default_custom_fields, description="Lead custom-field definitions")
    leads: Dict[str, Lead] = Field(default_factory=dict, description="Leads by id")
    contacts: Dict[str, Contact] = Field(default_factory=dict, description="Contacts by id")
    calls: Dict[str, CallActivity] = Field(default_factory=dict, description="Call activities by id")
    notes: Dict[str, NoteActivity] = Field(default_factory=dict, description="Note activities by id")
    tasks: Dict[str, Task] = Field(default_factory=dict, description="Tasks by id")


DATABASE_SCHEMA = [
    LeadAddress,
    ContactPhone,
    ContactEmail,
    ContactUrl,
    User,
    LeadStatus,
    CallOutcome,
    CustomField,
    Lead,
    Contact,
    CallActivity,
    NoteActivity,
    Task,
    WorkspaceState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class EmployerConversationsWorkspace:
    """Call-centric workspace for tracking employer conversations (Close CRM)."""

    _ID_PREFIXES = {
        "lead": "lead_",
        "contact": "cont_",
        "call": "call_",
        "note": "note_",
        "task": "task_",
        "custom_field": "cf_",
    }
    _CALL_STATUSES = {"created", "in-progress", "completed", "cancel", "no-answer", "busy", "failed", "timeout"}
    _CUSTOM_FIELD_TYPES = {"text", "textarea", "date", "datetime", "number", "single_choice", "multiple_choice", "yes_no"}

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = WorkspaceState(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _error(self, message: str = "Invalid request") -> dict:
        return {"error": {"error": "validation_error", "message": message}}

    def _now(self) -> str:
        """Return the current deterministic timestamp and advance the clock."""
        now = self.config.current_time
        dt = datetime.fromisoformat(now)
        self.config.current_time = (dt + timedelta(seconds=1)).isoformat()
        return now

    def _new_id(self, resource: str) -> str:
        counter = self.config.next_ids.get(resource, 1)
        self.config.next_ids[resource] = counter + 1
        return f"{self._ID_PREFIXES[resource]}{counter}"

    @staticmethod
    def _sort_key(obj_id: str):
        match = re.match(r"^([a-z_]+)(\d+)$", obj_id)
        if match:
            return (match.group(1), int(match.group(2)))
        return (obj_id, 0)

    @staticmethod
    def _valid_pagination(_limit, _skip) -> bool:
        return (
            isinstance(_limit, int) and not isinstance(_limit, bool) and _limit >= 0
            and isinstance(_skip, int) and not isinstance(_skip, bool) and _skip >= 0
        )

    @staticmethod
    def _paginate(data: list, _limit: int, _skip: int) -> dict:
        return {"data": data[_skip:_skip + _limit], "has_more": _skip + _limit < len(data)}

    @staticmethod
    def _subset(obj: dict, fields: Optional[list]) -> dict:
        if fields is None:
            return obj
        return {k: v for k, v in obj.items() if k in fields}

    @staticmethod
    def _valid_nonneg_int(value) -> bool:
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return value >= 0
        if isinstance(value, float):
            return value >= 0 and value.is_integer()
        return False

    @staticmethod
    def _valid_phone(phone) -> bool:
        return isinstance(phone, str) and re.fullmatch(r"\+[0-9]{6,15}", phone) is not None

    @staticmethod
    def _valid_email(email) -> bool:
        return isinstance(email, str) and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) is not None

    @staticmethod
    def _format_phone(phone: Optional[str]) -> Optional[str]:
        if not phone or not phone.startswith("+"):
            return phone
        digits = phone[1:]
        if len(digits) == 11 and digits[0] == "1":
            return f"({digits[1:4]}) {digits[4:7]}-{digits[7:]}"
        if len(digits) == 10:
            return f"({digits[0:3]}) {digits[3:6]}-{digits[6:]}"
        return phone

    @staticmethod
    def _country_for_phone(phone: Optional[str]) -> str:
        if phone and phone.startswith("+"):
            mapping = {
                "1": "US", "44": "GB", "52": "MX", "61": "AU", "81": "JP",
                "86": "CN", "49": "DE", "33": "FR", "34": "ES", "39": "IT",
                "55": "BR", "91": "IN", "7": "RU", "82": "KR", "65": "SG",
            }
            for length in (1, 2, 3):
                code = phone[1:1 + length]
                if code in mapping:
                    return mapping[code]
        return ""

    @staticmethod
    def _html_to_plaintext(html: str) -> str:
        text = re.sub(r"<[^>]+>", "", html)
        text = (
            text.replace("&amp;", "&")
            .replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&quot;", '"')
            .replace("&#39;", "'")
            .replace("&nbsp;", " ")
        )
        return text

    @staticmethod
    def _plaintext_to_html(text: str) -> str:
        return f"<p>{text}</p>"

    @staticmethod
    def _resolve_note_fields(note: Optional[str], note_html: Optional[str]):
        if note_html is not None:
            return EmployerConversationsWorkspace._html_to_plaintext(note_html), note_html
        if note is not None:
            return note, EmployerConversationsWorkspace._plaintext_to_html(note)
        return None, None

    def _user_name(self, user_id: str) -> str:
        user = self.config.users.get(user_id)
        if user is None:
            return user_id
        return f"{user.first_name} {user.last_name}"

    def _status_label(self, status_id: str) -> str:
        status = self.config.lead_statuses.get(status_id)
        return status.label if status else status_id

    def _default_status_id(self) -> str:
        for sid in sorted(self.config.lead_statuses.keys(), key=self._sort_key):
            status = self.config.lead_statuses[sid]
            if status.is_default:
                return sid
        return "stat_01"

    def _today_date(self) -> str:
        return self.config.current_time[:10]

    def _is_number(self, value) -> bool:
        if isinstance(value, bool):
            return False
        if isinstance(value, (int, float)):
            return True
        if isinstance(value, str):
            try:
                float(value)
                return True
            except ValueError:
                return False
        return False

    # ------------------------------------------------------------------
    # Serialization helpers
    # ------------------------------------------------------------------
    def _lead_dict(self, lead: Lead) -> dict:
        status_label = self._status_label(lead.status_id)
        contacts = sorted(
            [c for c in self.config.contacts.values() if c.lead_id == lead.id],
            key=lambda c: self._sort_key(c.id),
        )
        contact_dicts = [self._contact_dict(c) for c in contacts]
        contact_ids = [c.id for c in contacts]
        contacts_summary = ", ".join(c.display_name or c.name or c.id for c in contacts)
        primary_email = None
        primary_phone = None
        for c in contacts:
            if primary_email is None and c.emails:
                e = c.emails[0]
                primary_email = {"email": e.email, "type": e.type, "is_unsubscribed": e.is_unsubscribed}
            if primary_phone is None and c.phones:
                p = c.phones[0]
                primary_phone = {
                    "phone": p.phone, "phone_formatted": p.phone_formatted, "type": p.type,
                    "country": p.country, "outbound_sms_blocked": p.outbound_sms_blocked, "tz_ids": p.tz_ids,
                }
        tasks = sorted(
            [self._task_dict(t) for t in self.config.tasks.values() if t.lead_id == lead.id],
            key=lambda t: self._sort_key(t["id"]),
        )
        recent_calls = sorted(
            [self._call_dict(ca) for ca in self.config.calls.values() if ca.lead_id == lead.id],
            key=lambda ca: self._sort_key(ca["id"]),
        )
        display_name = (
            lead.name
            or (contact_dicts[0]["display_name"] if contact_dicts else None)
            or lead.id
        )
        result = {
            "id": lead.id,
            "name": lead.name,
            "display_name": display_name,
            "description": lead.description,
            "status_id": lead.status_id,
            "status_label": status_label,
            "contacts": contact_dicts,
            "contact_ids": contact_ids,
            "contacts_summary": contacts_summary,
            "addresses": [a.model_dump() for a in lead.addresses],
            "primary_address_summary": self._address_summary(lead.addresses),
            "primary_email": primary_email,
            "primary_phone": primary_phone,
            "tasks": tasks,
            "opportunities": [],
            "recent_calls": recent_calls,
            "html_url": f"https://app.close.com/lead/{lead.id}/",
            "url": lead.url,
            "organization_id": lead.organization_id,
            "created_by": lead.created_by,
            "created_by_name": lead.created_by_name,
            "date_created": lead.date_created,
            "date_updated": lead.date_updated,
            "updated_by": lead.updated_by,
            "updated_by_name": lead.updated_by_name,
            "source": lead.source,
        }
        for cf_id in sorted(lead.custom.keys()):
            result[f"custom.{cf_id}"] = lead.custom[cf_id]
        return result

    @staticmethod
    def _address_summary(addresses: List[LeadAddress]) -> Optional[str]:
        if not addresses:
            return None
        a = addresses[0]
        if not a.address_1:
            return None
        if a.city and a.state and a.zipcode:
            return f"{a.address_1}, {a.city}, {a.state} {a.zipcode}"
        parts = [a.address_1]
        for piece in (a.city, a.state, a.zipcode):
            if piece:
                parts.append(piece)
        return ", ".join(parts)

    def _contact_dict(self, contact: Contact) -> dict:
        recent_calls = []
        for ca in self.config.calls.values():
            if ca.contact_id == contact.id:
                recent_calls.append({
                    "id": ca.id,
                    "status": ca.status,
                    "duration": ca.duration,
                    "finish_timestamp": None,
                    "dialer_id": None,
                })
        recent_calls.sort(key=lambda r: self._sort_key(r["id"]))
        result = {
            "id": contact.id,
            "name": contact.name,
            "display_name": contact.display_name or contact.name or contact.id,
            "title": contact.title,
            "lead_id": contact.lead_id,
            "organization_id": contact.organization_id,
            "phones": [p.model_dump() for p in contact.phones],
            "emails": [e.model_dump() for e in contact.emails],
            "urls": [u.model_dump() for u in contact.urls],
            "timezone": contact.timezone,
            "timezone_source": contact.timezone_source,
            "recent_calls": recent_calls,
            "subscriptions": [],
            "date_created": contact.date_created,
            "date_updated": contact.date_updated,
            "created_by": contact.created_by,
            "updated_by": contact.updated_by,
        }
        for cf_id in sorted(contact.custom.keys()):
            result[f"custom.{cf_id}"] = contact.custom[cf_id]
        return result

    @staticmethod
    def _call_dict(call: CallActivity) -> dict:
        result = {
            "id": call.id,
            "_type": call.activity_type,
            "activity_at": call.activity_at,
            "lead_id": call.lead_id,
            "contact_id": call.contact_id,
            "organization_id": call.organization_id,
            "user_id": call.user_id,
            "user_name": call.user_name,
            "users": call.users,
            "direction": call.direction,
            "disposition": call.disposition,
            "status": call.status,
            "duration": call.duration,
            "phone": call.phone,
            "note": call.note,
            "note_html": call.note_html,
            "outcome_id": call.outcome_id,
            "cost": call.cost,
            "call_method": call.call_method,
            "source": call.source,
            "sequence_id": call.sequence_id,
            "sequence_name": call.sequence_name,
            "sequence_subscription_id": call.sequence_subscription_id,
            "created_by": call.created_by,
            "created_by_name": call.created_by_name,
            "date_created": call.date_created,
            "date_updated": call.date_updated,
            "updated_by": call.updated_by,
            "updated_by_name": call.updated_by_name,
        }
        if call.recording_url:
            result["recording_url"] = call.recording_url
        if call.voicemail_url:
            result["voicemail_url"] = call.voicemail_url
        return result

    @staticmethod
    def _note_dict(note: NoteActivity) -> dict:
        return {
            "id": note.id,
            "_type": note.activity_type,
            "activity_at": note.activity_at,
            "lead_id": note.lead_id,
            "contact_id": note.contact_id,
            "organization_id": note.organization_id,
            "user_id": note.user_id,
            "note": note.note,
            "note_html": note.note_html,
            "created_by": note.created_by,
            "updated_by": note.updated_by,
            "date_created": note.date_created,
            "date_updated": note.date_updated,
        }

    @staticmethod
    def _task_dict(task: Task) -> dict:
        return {
            "id": task.id,
            "_type": task.activity_type,
            "lead_id": task.lead_id,
            "contact_id": task.contact_id,
            "organization_id": task.organization_id,
            "assigned_to": task.assigned_to,
            "assigned_to_name": task.assigned_to_name,
            "created_by": task.created_by,
            "updated_by": task.updated_by,
            "date": task.date,
            "due_date": task.due_date,
            "is_complete": task.is_complete,
            "is_dateless": task.is_dateless,
            "text": task.text,
            "priority": task.priority,
            "object_type": task.object_type,
            "object_id": task.object_id,
            "resolution": task.resolution,
            "date_created": task.date_created,
            "date_updated": task.date_updated,
        }

    @staticmethod
    def _custom_field_dict(field: CustomField) -> dict:
        result = {
            "id": field.id,
            "name": field.name,
            "description": field.description,
            "type": field.type,
            "accepts_multiple_values": field.accepts_multiple_values,
            "is_required": field.is_required,
            "organization_id": field.organization_id,
            "created_by": field.created_by,
            "date_created": field.date_created,
            "date_updated": field.date_updated,
        }
        if field.choices:
            result["choices"] = field.choices
        return result

    @staticmethod
    def _status_dict(status: LeadStatus) -> dict:
        return {
            "id": status.id,
            "label": status.label,
            "type": status.type,
            "is_default": status.is_default,
            "organization_id": status.organization_id,
        }

    @staticmethod
    def _user_dict(user: User) -> dict:
        return {
            "id": user.id,
            "email": user.email,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "is_admin": user.is_admin,
            "organization_id": user.organization_id,
            "date_created": user.date_created,
            "date_updated": user.date_updated,
        }

    @staticmethod
    def _outcome_dict(outcome: CallOutcome) -> dict:
        return {
            "id": outcome.id,
            "label": outcome.label,
            "organization_id": outcome.organization_id,
            "date_created": outcome.date_created,
        }

    # ------------------------------------------------------------------
    # Custom-field validation helpers
    # ------------------------------------------------------------------
    def _valid_custom_value(self, field: CustomField, value) -> bool:
        ftype = field.type
        if isinstance(value, list):
            if not field.accepts_multiple_values:
                return False
            if ftype in ("single_choice", "multiple_choice"):
                return all(v in field.choices for v in value)
            if ftype == "number":
                return all(self._is_number(v) for v in value)
            if ftype == "yes_no":
                return all(isinstance(v, bool) for v in value)
            return all(isinstance(v, str) for v in value)
        if ftype in ("single_choice", "multiple_choice"):
            if field.accepts_multiple_values:
                return False
            return value in field.choices
        if ftype == "number":
            return self._is_number(value)
        if ftype == "yes_no":
            return isinstance(value, bool)
        if ftype in ("text", "textarea", "date", "datetime"):
            return isinstance(value, str)
        return False

    def _valid_scalar_element(self, field: CustomField, value) -> bool:
        """Validate a single scalar element for add/remove on a multi-value field."""
        ftype = field.type
        if ftype in ("single_choice", "multiple_choice"):
            return value in field.choices
        if ftype == "number":
            return self._is_number(value)
        if ftype == "yes_no":
            return isinstance(value, bool)
        if ftype in ("text", "textarea", "date", "datetime"):
            return isinstance(value, str)
        return False

    @staticmethod
    def _valid_verbatim_custom_value(value) -> bool:
        if isinstance(value, bool):
            return True
        if isinstance(value, (str, int, float)):
            return True
        if isinstance(value, list):
            return all(isinstance(v, (str, bool, int, float)) for v in value)
        return False

    @staticmethod
    def _coerce_custom_value(field: CustomField, value):
        if field.type == "number" and isinstance(value, str):
            try:
                parsed = float(value)
                return int(parsed) if parsed.is_integer() else parsed
            except ValueError:
                return value
        return value

    def _normalize_custom_writes(self, custom, validate: bool):
        """Normalize a custom-write dict into ops keyed by cf id.

        Returns a dict {cf_id: (op, value)} where op is set/unset/add/remove,
        or None when the writes are invalid.
        """
        if custom is None:
            return {}
        if not isinstance(custom, dict):
            return None
        ops = {}
        for key, value in custom.items():
            if not isinstance(key, str) or not key:
                return None
            if key.endswith(".add") or key.endswith(".remove"):
                if key.endswith(".add"):
                    op = "add"
                    base = key[:-4]
                else:
                    op = "remove"
                    base = key[:-7]
                if validate:
                    field = self.config.custom_fields.get(base)
                    if field is None or not field.accepts_multiple_values:
                        return None
                    if not self._valid_scalar_element(field, value):
                        return None
                    value = self._coerce_custom_value(field, value)
                else:
                    if not isinstance(value, (str, bool, int, float)):
                        return None
                ops[base] = (op, value)
            else:
                if validate:
                    field = self.config.custom_fields.get(key)
                    if field is None:
                        return None
                    if value is None:
                        ops[key] = ("unset", None)
                        continue
                    if not self._valid_custom_value(field, value):
                        return None
                    ops[key] = ("set", self._coerce_custom_value(field, value))
                else:
                    if value is None:
                        ops[key] = ("unset", None)
                        continue
                    if not self._valid_verbatim_custom_value(value):
                        return None
                    ops[key] = ("set", value)
        return ops

    @staticmethod
    def _apply_custom_ops(obj, ops: dict) -> None:
        for cf_id, (op, value) in ops.items():
            if op == "set":
                obj.custom[cf_id] = value
            elif op == "unset":
                obj.custom.pop(cf_id, None)
            elif op == "add":
                current = obj.custom.get(cf_id)
                if not isinstance(current, list):
                    current = []
                obj.custom[cf_id] = current + [value]
            elif op == "remove":
                current = obj.custom.get(cf_id)
                if isinstance(current, list):
                    obj.custom[cf_id] = [v for v in current if v != value]

    # ------------------------------------------------------------------
    # Contact input parsing helpers
    # ------------------------------------------------------------------
    def _parse_phones(self, phones) -> Optional[List[ContactPhone]]:
        if phones is None:
            return []
        if not isinstance(phones, list):
            return None
        result = []
        for item in phones:
            if not isinstance(item, dict):
                return None
            phone = item.get("phone")
            if phone is None or not self._valid_phone(phone):
                return None
            result.append(ContactPhone(
                phone=phone,
                phone_formatted=self._format_phone(phone),
                type=item.get("type"),
                country=self._country_for_phone(phone),
                outbound_sms_blocked=False,
                tz_ids=[],
            ))
        return result

    def _parse_emails(self, emails) -> Optional[List[ContactEmail]]:
        if emails is None:
            return []
        if not isinstance(emails, list):
            return None
        result = []
        for item in emails:
            if not isinstance(item, dict):
                return None
            email = item.get("email")
            if email is None or not self._valid_email(email):
                return None
            result.append(ContactEmail(email=email, type=item.get("type"), is_unsubscribed=False))
        return result

    @staticmethod
    def _parse_urls(urls) -> Optional[List[ContactUrl]]:
        if urls is None:
            return []
        if not isinstance(urls, list):
            return None
        result = []
        for item in urls:
            if not isinstance(item, dict):
                return None
            url = item.get("url")
            if url is None:
                return None
            result.append(ContactUrl(url=url, type=item.get("type")))
        return result

    def _parse_contact_input(self, c) -> Optional[dict]:
        if not isinstance(c, dict):
            return None
        phones = self._parse_phones(c.get("phones"))
        if phones is None:
            return None
        emails = self._parse_emails(c.get("emails"))
        if emails is None:
            return None
        urls = self._parse_urls(c.get("urls"))
        if urls is None:
            return None
        return {
            "name": c.get("name"),
            "title": c.get("title"),
            "timezone": c.get("timezone"),
            "phones": phones,
            "emails": emails,
            "urls": urls,
        }

    def _create_contact_from_input(self, lead_id: str, parsed: dict, now: str) -> Contact:
        contact_id = self._new_id("contact")
        contact = Contact(
            id=contact_id,
            name=parsed["name"],
            title=parsed["title"],
            lead_id=lead_id,
            organization_id="org_1",
            phones=parsed["phones"],
            emails=parsed["emails"],
            urls=parsed["urls"],
            timezone=parsed["timezone"],
            timezone_source=None,
            created_by="user_me",
            date_created=now,
            date_updated=now,
        )
        self.config.contacts[contact_id] = contact
        return contact

    @staticmethod
    def _parse_address(a) -> Optional[LeadAddress]:
        if not isinstance(a, dict):
            return None
        tz_ids = a.get("tz_ids") or []
        if not isinstance(tz_ids, list):
            return None
        for item in tz_ids:
            if not isinstance(item, str):
                return None
        for field_name in ("address_1", "address_2", "city", "state", "zipcode", "country", "label"):
            value = a.get(field_name)
            if value is not None and not isinstance(value, str):
                return None
        try:
            return LeadAddress(
                address_1=a.get("address_1"),
                address_2=a.get("address_2"),
                city=a.get("city"),
                state=a.get("state"),
                zipcode=a.get("zipcode"),
                country=a.get("country"),
                label=a.get("label"),
                tz_ids=list(tz_ids),
            )
        except Exception:
            return None

    @staticmethod
    def _valid_task_date(date) -> bool:
        if not isinstance(date, str):
            return False
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            return True
        try:
            datetime.fromisoformat(date)
            return True
        except ValueError:
            return False

    @staticmethod
    def _disposition_for_status(status: str) -> str:
        mapping = {
            "created": "answered",
            "in-progress": "answered",
            "completed": "answered",
            "cancel": "abandoned",
            "no-answer": "no-answer",
            "busy": "busy",
            "failed": "error",
            "timeout": "no-answer",
        }
        return mapping.get(status, "answered")

    # ------------------------------------------------------------------
    # Query parsing
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_query(query: str):
        terms = []
        i = 0
        n = len(query)
        while i < n:
            if query[i] == " ":
                i += 1
                continue
            start = i
            while i < n and query[i] not in (":", " "):
                i += 1
            field = query[start:i]
            if i < n and query[i] == ":":
                i += 1
                if i < n and query[i] == '"':
                    i += 1
                    vs = i
                    while i < n and query[i] != '"':
                        i += 1
                    value = query[vs:i]
                    if i < n:
                        i += 1
                else:
                    vs = i
                    while i < n and query[i] != " ":
                        i += 1
                    value = query[vs:i]
            else:
                value = None
            terms.append((field, value))
        return terms

    def _custom_value_matches(self, stored, value: str) -> bool:
        if isinstance(stored, list):
            return value in stored or value in [str(v) for v in stored]
        if stored is None:
            return False
        return str(stored).lower() == value.lower()

    def _latest_call(self, lead_id: str) -> Optional[CallActivity]:
        calls = [c for c in self.config.calls.values() if c.lead_id == lead_id]
        if not calls:
            return None
        calls.sort(key=lambda c: (c.activity_at or "", c.date_created or "", self._sort_key(c.id)))
        return calls[-1]

    def _lead_matches_terms(self, lead: Lead, terms) -> bool:
        for field, value in terms:
            if value is None or field == "sort":
                continue
            if field == "status":
                if self._status_label(lead.status_id).lower() != value.lower():
                    return False
            elif field == "status_id":
                if lead.status_id != value:
                    return False
            elif field == "name":
                if value.lower() not in (lead.name or "").lower():
                    return False
            elif field == "latest_call_direction":
                latest = self._latest_call(lead.id)
                direction = latest.direction if latest else None
                if (direction or "").lower() != value.lower():
                    return False
            elif field.startswith("custom."):
                cf_id = field[len("custom."):]
                if not self._custom_value_matches(lead.custom.get(cf_id), value):
                    return False
        return True

    def _sort_leads(self, leads: List[Lead], order_by: str) -> List[Lead]:
        descending = order_by.startswith("-")
        field = order_by[1:] if descending else order_by

        def key(lead):
            if field == "date_updated":
                return lead.date_updated
            if field == "date_created":
                return lead.date_created
            if field == "name":
                return lead.name or ""
            if field == "status_label":
                return self._status_label(lead.status_id)
            return lead.id

        leads.sort(key=lambda l: (key(l), self._sort_key(l.id)))
        if descending:
            leads.reverse()
        return leads

    @staticmethod
    def _sort_tasks_by_date(tasks: List[Task], order_by: str) -> List[Task]:
        dated = [t for t in tasks if t.date]
        dateless = [t for t in tasks if not t.date]
        dated.sort(key=lambda t: (t.date[:10], t.date, EmployerConversationsWorkspace._sort_key(t.id)))
        if order_by == "-date":
            dated.reverse()
        return dated + dateless

    # ==================================================================
    # Tools — Discovery & setup
    # ==================================================================
    @tool
    def list_lead_statuses(self, _limit: int = 100, _skip: int = 0) -> dict:
        """List the workspace's lead statuses (conversation stages).

        Args:
            _limit: Maximum number of records to return.
            _skip: Number of records to skip.

        Returns:
            Dictionary with a data array of lead statuses and has_more.
        """
        if not self._valid_pagination(_limit, _skip):
            return self._error()
        statuses = sorted(self.config.lead_statuses.values(), key=lambda s: self._sort_key(s.id))
        data = [self._status_dict(s) for s in statuses]
        return self._paginate(data, _limit, _skip)

    @tool
    def list_users(self, _limit: int = 100) -> dict:
        """List workspace users.

        Args:
            _limit: Maximum number of records to return.

        Returns:
            Dictionary with a data array of users and has_more.
        """
        if not self._valid_pagination(_limit, 0):
            return self._error()
        users = sorted(self.config.users.values(), key=lambda u: self._sort_key(u.id))
        data = [self._user_dict(u) for u in users]
        return self._paginate(data, _limit, 0)

    @tool
    def list_call_outcomes(self, _limit: int = 100) -> dict:
        """List call outcomes usable as outcome_id on call logs.

        Args:
            _limit: Maximum number of records to return.

        Returns:
            Dictionary with a data array of call outcomes and has_more.
        """
        if not self._valid_pagination(_limit, 0):
            return self._error()
        outcomes = sorted(self.config.call_outcomes.values(), key=lambda o: self._sort_key(o.id))
        data = [self._outcome_dict(o) for o in outcomes]
        return self._paginate(data, _limit, 0)

    @tool
    def list_custom_fields(self, _limit: int = 100, _skip: int = 0, _fields: Optional[list] = None) -> dict:
        """List lead custom-field definitions.

        Args:
            _limit: Maximum number of records to return.
            _skip: Number of records to skip.
            _fields: Optional list of CustomField fields to return.

        Returns:
            Dictionary with a data array of custom fields and has_more.
        """
        if not self._valid_pagination(_limit, _skip):
            return self._error()
        fields = sorted(self.config.custom_fields.values(), key=lambda f: self._sort_key(f.id))
        data = [self._subset(self._custom_field_dict(f), _fields) for f in fields]
        return self._paginate(data, _limit, _skip)

    @tool
    def create_custom_field(
        self,
        name: Optional[str] = None,
        type: Optional[str] = None,
        choices: Optional[list] = None,
        accepts_multiple_values: bool = False,
        is_required: bool = False,
        description: Optional[str] = None,
    ) -> dict:
        """Create a new lead custom-field definition.

        Args:
            name: Display name of the field.
            type: One of text, textarea, date, datetime, number, single_choice,
                multiple_choice, yes_no.
            choices: Allowed values for choice types; required for choice types.
            accepts_multiple_values: True stores an array of values for choice fields.
            is_required: Whether a lead must provide this value.
            description: Freeform description of the field.

        Returns:
            The created CustomField dictionary.
        """
        if not name or not isinstance(name, str) or not type or type not in self._CUSTOM_FIELD_TYPES:
            return self._error()
        if accepts_multiple_values and type not in ("single_choice", "multiple_choice"):
            return self._error()
        if type in ("single_choice", "multiple_choice"):
            if not choices or not isinstance(choices, list) or not all(
                isinstance(c, str) and c for c in choices
            ):
                return self._error()
            normalized_choices = list(choices)
        else:
            normalized_choices = []
        now = self._now()
        cf_id = self._new_id("custom_field")
        field = CustomField(
            id=cf_id,
            name=name,
            description=description,
            type=type,
            accepts_multiple_values=accepts_multiple_values,
            choices=normalized_choices,
            is_required=is_required,
            organization_id="org_1",
            created_by="user_me",
            date_created=now,
            date_updated=now,
        )
        self.config.custom_fields[cf_id] = field
        return self._custom_field_dict(field)

    # ==================================================================
    # Tools — Leads
    # ==================================================================
    @tool
    def list_leads(
        self,
        query: Optional[str] = None,
        _limit: int = 100,
        _skip: int = 0,
        _fields: Optional[list] = None,
        _order_by: Optional[str] = None,
    ) -> dict:
        """Search employers with Close query syntax.

        Args:
            query: Space-separated field:value search terms (quote values with spaces).
            _limit: Maximum number of records to return.
            _skip: Number of records to skip.
            _fields: Optional list of Lead fields to return.
            _order_by: Sort field, optionally prefixed with - for descending.

        Returns:
            Dictionary with a data array of leads and has_more.
        """
        if not self._valid_pagination(_limit, _skip):
            return self._error()
        terms = self._parse_query(query) if query else []
        leads = [l for l in self.config.leads.values() if self._lead_matches_terms(l, terms)]
        sort_updated = any(f == "sort" and v == "updated" for f, v in terms)
        if _order_by:
            leads = self._sort_leads(leads, _order_by)
        elif sort_updated:
            leads.sort(key=lambda l: (l.date_updated, self._sort_key(l.id)))
        else:
            leads.sort(key=lambda l: self._sort_key(l.id))
        data = [self._subset(self._lead_dict(l), _fields) for l in leads]
        return self._paginate(data, _limit, _skip)

    @tool
    def create_lead(
        self,
        name: Optional[str] = None,
        description: Optional[str] = None,
        url: Optional[str] = None,
        status_id: Optional[str] = None,
        contacts: Optional[list] = None,
        addresses: Optional[list] = None,
        custom: Optional[dict] = None,
        source: Optional[str] = None,
    ) -> dict:
        """Create an employer (lead), optionally with nested contacts and custom values.

        Args:
            name: Employer name.
            description: Freeform context about the employer.
            url: Employer website.
            status_id: Conversation stage id; defaults to the first/default status.
            contacts: Nested contact objects to create under this lead.
            addresses: Lead address objects.
            custom: Custom field values keyed by cf_ id.
            source: Where the lead came from.

        Returns:
            The created Lead dictionary.
        """
        if not name and not contacts:
            return self._error()
        if status_id is not None:
            if status_id not in self.config.lead_statuses:
                return self._error()
        else:
            status_id = self._default_status_id()
        parsed_contacts = []
        for item in (contacts or []):
            parsed = self._parse_contact_input(item)
            if parsed is None:
                return self._error()
            parsed_contacts.append(parsed)
        parsed_addresses = []
        for item in (addresses or []):
            parsed = self._parse_address(item)
            if parsed is None:
                return self._error()
            parsed_addresses.append(parsed)
        ops = self._normalize_custom_writes(custom, validate=True)
        if ops is None:
            return self._error()
        now = self._now()
        lead_id = self._new_id("lead")
        lead = Lead(
            id=lead_id,
            name=name,
            description=description,
            status_id=status_id,
            addresses=parsed_addresses,
            url=url,
            organization_id="org_1",
            created_by="user_me",
            created_by_name="Alex Morgan",
            date_created=now,
            date_updated=now,
            source=source,
        )
        self._apply_custom_ops(lead, ops)
        self.config.leads[lead_id] = lead
        for parsed in parsed_contacts:
            self._create_contact_from_input(lead_id, parsed, now)
        return self._lead_dict(lead)

    @tool
    def get_lead(self, id: str, _fields: Optional[list] = None) -> dict:
        """Get a single lead with nested children and custom values.

        Args:
            id: Lead id from create_lead/list_leads.
            _fields: Optional list of Lead fields to return.

        Returns:
            The complete Lead dictionary.
        """
        lead = self.config.leads.get(id)
        if lead is None:
            return self._error()
        return self._subset(self._lead_dict(lead), _fields)

    @tool
    def update_lead(
        self,
        id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        url: Optional[str] = None,
        status_id: Optional[str] = None,
        custom: Optional[dict] = None,
    ) -> dict:
        """Update an employer's mutable fields and custom values.

        Args:
            id: Lead id from create_lead/list_leads.
            name: New employer name.
            description: New description.
            url: New employer website.
            status_id: New conversation stage id.
            custom: Custom field writes keyed by cf_ id.

        Returns:
            The updated Lead dictionary.
        """
        lead = self.config.leads.get(id)
        if lead is None:
            return self._error()
        if status_id is not None and status_id not in self.config.lead_statuses:
            return self._error()
        ops = self._normalize_custom_writes(custom, validate=True)
        if ops is None:
            return self._error()
        now = self._now()
        if name is not None:
            lead.name = name
        if description is not None:
            lead.description = description
        if url is not None:
            lead.url = url
        if status_id is not None:
            lead.status_id = status_id
        self._apply_custom_ops(lead, ops)
        lead.date_updated = now
        lead.updated_by = "user_me"
        lead.updated_by_name = "Alex Morgan"
        return self._lead_dict(lead)

    @tool
    def delete_lead(self, id: str) -> dict:
        """Delete an employer and cascade to its contacts, activities, and tasks.

        Args:
            id: Lead id from create_lead/list_leads.

        Returns:
            Empty dictionary.
        """
        if id not in self.config.leads:
            return self._error()
        self.config.leads.pop(id)
        for cid in [c.id for c in self.config.contacts.values() if c.lead_id == id]:
            self.config.contacts.pop(cid, None)
        for call_id in [ca.id for ca in self.config.calls.values() if ca.lead_id == id]:
            self.config.calls.pop(call_id, None)
        for note_id in [n.id for n in self.config.notes.values() if n.lead_id == id]:
            self.config.notes.pop(note_id, None)
        for task_id in [t.id for t in self.config.tasks.values() if t.lead_id == id]:
            self.config.tasks.pop(task_id, None)
        return {}

    # ==================================================================
    # Tools — Contacts
    # ==================================================================
    @tool
    def list_contacts(
        self,
        lead_id: Optional[str] = None,
        _limit: int = 100,
        _skip: int = 0,
        _fields: Optional[list] = None,
    ) -> dict:
        """List people at employers, optionally filtered by lead.

        Args:
            lead_id: Return only contacts belonging to this lead.
            _limit: Maximum number of records to return.
            _skip: Number of records to skip.
            _fields: Optional list of Contact fields to return.

        Returns:
            Dictionary with a data array of contacts and has_more.
        """
        if not self._valid_pagination(_limit, _skip):
            return self._error()
        contacts = [c for c in self.config.contacts.values() if lead_id is None or c.lead_id == lead_id]
        contacts.sort(key=lambda c: self._sort_key(c.id))
        data = [self._subset(self._contact_dict(c), _fields) for c in contacts]
        return self._paginate(data, _limit, _skip)

    @tool
    def create_contact(
        self,
        lead_id: Optional[str] = None,
        name: Optional[str] = None,
        title: Optional[str] = None,
        phones: Optional[list] = None,
        emails: Optional[list] = None,
        urls: Optional[list] = None,
        timezone: Optional[str] = None,
    ) -> dict:
        """Add a person at an employer.

        Args:
            lead_id: Parent lead id; required and immutable.
            name: Person's name.
            title: Job title.
            phones: Phone objects {phone (E.164), type}.
            emails: Email objects {email, type}.
            urls: URL objects {url, type}.
            timezone: IANA timezone.

        Returns:
            The created Contact dictionary.
        """
        if not lead_id or lead_id not in self.config.leads:
            return self._error()
        parsed = self._parse_contact_input(
            {"name": name, "title": title, "timezone": timezone, "phones": phones, "emails": emails, "urls": urls}
        )
        if parsed is None:
            return self._error()
        now = self._now()
        contact = self._create_contact_from_input(lead_id, parsed, now)
        return self._contact_dict(contact)

    @tool
    def update_contact(
        self,
        id: str,
        name: Optional[str] = None,
        title: Optional[str] = None,
        phones: Optional[list] = None,
        emails: Optional[list] = None,
        urls: Optional[list] = None,
        custom: Optional[dict] = None,
    ) -> dict:
        """Update a contact's mutable fields and custom values.

        Args:
            id: Contact id from create_contact/list_contacts.
            name: New name.
            title: New job title.
            phones: Replacement phone objects.
            emails: Replacement email objects.
            urls: Replacement URL objects.
            custom: Custom field writes keyed by cf_ id.

        Returns:
            The updated Contact dictionary.
        """
        contact = self.config.contacts.get(id)
        if contact is None:
            return self._error()
        ops = self._normalize_custom_writes(custom, validate=False)
        if ops is None:
            return self._error()
        parsed_phones = parsed_emails = parsed_urls = None
        if phones is not None:
            parsed_phones = self._parse_phones(phones)
            if parsed_phones is None:
                return self._error()
        if emails is not None:
            parsed_emails = self._parse_emails(emails)
            if parsed_emails is None:
                return self._error()
        if urls is not None:
            parsed_urls = self._parse_urls(urls)
            if parsed_urls is None:
                return self._error()
        now = self._now()
        if name is not None:
            contact.name = name
        if title is not None:
            contact.title = title
        if parsed_phones is not None:
            contact.phones = parsed_phones
        if parsed_emails is not None:
            contact.emails = parsed_emails
        if parsed_urls is not None:
            contact.urls = parsed_urls
        self._apply_custom_ops(contact, ops)
        contact.date_updated = now
        contact.updated_by = "user_me"
        return self._contact_dict(contact)

    @tool
    def delete_contact(self, id: str) -> dict:
        """Delete a person at an employer.

        Args:
            id: Contact id from create_contact/list_contacts.

        Returns:
            Empty dictionary.
        """
        if id not in self.config.contacts:
            return self._error()
        self.config.contacts.pop(id)
        return {}

    # ==================================================================
    # Tools — Calls
    # ==================================================================
    @tool
    def list_calls(
        self,
        lead_id: Optional[str] = None,
        contact_id: Optional[str] = None,
        user_id: Optional[str] = None,
        activity_at__gte: Optional[str] = None,
        activity_at__lte: Optional[str] = None,
        date_created__gte: Optional[str] = None,
        _limit: int = 100,
        _skip: int = 0,
    ) -> dict:
        """List call activities, optionally filtered.

        Args:
            lead_id: Return only calls on this lead.
            contact_id: Return only calls with this contact.
            user_id: Return only calls by this user.
            activity_at__gte: Return only calls at or after this ISO datetime.
            activity_at__lte: Return only calls at or before this ISO datetime.
            date_created__gte: Return only calls created at or after this ISO datetime.
            _limit: Maximum number of records to return.
            _skip: Number of records to skip.

        Returns:
            Dictionary with a data array of calls and has_more.
        """
        if not self._valid_pagination(_limit, _skip):
            return self._error()
        calls = [
            c for c in self.config.calls.values()
            if (lead_id is None or c.lead_id == lead_id)
            and (contact_id is None or c.contact_id == contact_id)
            and (user_id is None or c.user_id == user_id)
            and (activity_at__gte is None or (c.activity_at or "") >= activity_at__gte)
            and (activity_at__lte is None or (c.activity_at or "") <= activity_at__lte)
            and (date_created__gte is None or c.date_created >= date_created__gte)
        ]
        calls.sort(key=lambda c: self._sort_key(c.id))
        data = [self._call_dict(c) for c in calls]
        return self._paginate(data, _limit, _skip)

    @tool
    def log_call(
        self,
        lead_id: Optional[str] = None,
        contact_id: Optional[str] = None,
        direction: str = "outbound",
        status: str = "completed",
        duration: Optional[int] = None,
        phone: Optional[str] = None,
        note: Optional[str] = None,
        note_html: Optional[str] = None,
        outcome_id: Optional[str] = None,
        activity_at: Optional[str] = None,
        recording_url: Optional[str] = None,
        voicemail_url: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> dict:
        """Log a phone conversation with an employer.

        Args:
            lead_id: Parent lead id; required.
            contact_id: Contact spoken to; must belong to lead_id.
            direction: inbound or outbound.
            status: Call status; defaults to completed.
            duration: Call length in seconds.
            phone: E.164 number dialed/answered.
            note: Plaintext call summary.
            note_html: HTML call summary; takes precedence over note.
            outcome_id: Call outcome id from list_call_outcomes.
            activity_at: ISO-8601 datetime of the call.
            recording_url: https:// URL of the recording.
            voicemail_url: https:// URL of the voicemail.
            user_id: User who made/received the call.

        Returns:
            The created CallActivity dictionary.
        """
        if not lead_id or lead_id not in self.config.leads:
            return self._error()
        if contact_id is not None:
            contact = self.config.contacts.get(contact_id)
            if contact is None or contact.lead_id != lead_id:
                return self._error()
        if direction not in ("inbound", "outbound"):
            return self._error()
        if status not in self._CALL_STATUSES:
            return self._error()
        if duration is not None and not self._valid_nonneg_int(duration):
            return self._error()
        if phone is not None and not self._valid_phone(phone):
            return self._error()
        if outcome_id is not None and outcome_id not in self.config.call_outcomes:
            return self._error()
        if recording_url is not None and not recording_url.startswith("https://"):
            return self._error()
        if voicemail_url is not None and not voicemail_url.startswith("https://"):
            return self._error()
        if user_id is not None and user_id not in self.config.users:
            return self._error()
        resolved_user = user_id or "user_me"
        resolved_note, resolved_html = self._resolve_note_fields(note, note_html)
        now = self._now()
        resolved_activity_at = activity_at if activity_at is not None else now
        call_id = self._new_id("call")
        call = CallActivity(
            id=call_id,
            activity_at=resolved_activity_at,
            lead_id=lead_id,
            contact_id=contact_id,
            organization_id="org_1",
            user_id=resolved_user,
            user_name=self._user_name(resolved_user),
            users=[resolved_user],
            direction=direction,
            disposition=self._disposition_for_status(status),
            status=status,
            duration=duration,
            phone=phone,
            note=resolved_note,
            note_html=resolved_html,
            outcome_id=outcome_id,
            cost=0,
            call_method="regular",
            source="External",
            recording_url=recording_url,
            voicemail_url=voicemail_url,
            sequence_id=None,
            sequence_name=None,
            sequence_subscription_id=None,
            created_by="user_me",
            created_by_name="Alex Morgan",
            date_created=now,
            date_updated=now,
            updated_by=None,
            updated_by_name=None,
        )
        self.config.calls[call_id] = call
        return self._call_dict(call)

    @tool
    def update_call(
        self,
        id: str,
        note: Optional[str] = None,
        note_html: Optional[str] = None,
        outcome_id: Optional[str] = None,
        duration: Optional[int] = None,
        activity_at: Optional[str] = None,
        contact_id: Optional[str] = None,
        phone: Optional[str] = None,
    ) -> dict:
        """Update a logged call's note, outcome, or other mutable fields.

        Args:
            id: Call id from log_call/list_calls.
            note: New plaintext summary.
            note_html: New HTML summary; takes precedence over note.
            outcome_id: New call outcome id.
            duration: New duration in seconds.
            activity_at: New ISO-8601 datetime.
            contact_id: New contact id; must belong to the call's lead.
            phone: New E.164 phone number.

        Returns:
            The updated CallActivity dictionary.
        """
        call = self.config.calls.get(id)
        if call is None:
            return self._error()
        if outcome_id is not None and outcome_id not in self.config.call_outcomes:
            return self._error()
        if duration is not None and not self._valid_nonneg_int(duration):
            return self._error()
        if phone is not None and not self._valid_phone(phone):
            return self._error()
        if contact_id is not None:
            contact = self.config.contacts.get(contact_id)
            if contact is None or contact.lead_id != call.lead_id:
                return self._error()
        now = self._now()
        if note is not None or note_html is not None:
            resolved_note, resolved_html = self._resolve_note_fields(note, note_html)
            call.note = resolved_note
            call.note_html = resolved_html
        if outcome_id is not None:
            call.outcome_id = outcome_id
        if duration is not None:
            call.duration = duration
        if activity_at is not None:
            call.activity_at = activity_at
        if contact_id is not None:
            call.contact_id = contact_id
        if phone is not None:
            call.phone = phone
        call.date_updated = now
        call.updated_by = "user_me"
        call.updated_by_name = "Alex Morgan"
        return self._call_dict(call)

    @tool
    def delete_call(self, id: str) -> dict:
        """Delete an erroneous call log.

        Args:
            id: Call id from log_call/list_calls.

        Returns:
            Empty dictionary.
        """
        if id not in self.config.calls:
            return self._error()
        self.config.calls.pop(id)
        return {}

    # ==================================================================
    # Tools — Notes
    # ==================================================================
    @tool
    def list_notes(
        self,
        lead_id: Optional[str] = None,
        contact_id: Optional[str] = None,
        user_id: Optional[str] = None,
        date_created__gte: Optional[str] = None,
        _limit: int = 100,
        _skip: int = 0,
    ) -> dict:
        """List conversation notes, optionally filtered.

        Args:
            lead_id: Return only notes on this lead.
            contact_id: Return only notes with this contact.
            user_id: Return only notes by this user.
            date_created__gte: Return only notes created at or after this ISO datetime.
            _limit: Maximum number of records to return.
            _skip: Number of records to skip.

        Returns:
            Dictionary with a data array of notes and has_more.
        """
        if not self._valid_pagination(_limit, _skip):
            return self._error()
        notes = [
            n for n in self.config.notes.values()
            if (lead_id is None or n.lead_id == lead_id)
            and (contact_id is None or n.contact_id == contact_id)
            and (user_id is None or n.user_id == user_id)
            and (date_created__gte is None or n.date_created >= date_created__gte)
        ]
        notes.sort(key=lambda n: self._sort_key(n.id))
        data = [self._note_dict(n) for n in notes]
        return self._paginate(data, _limit, _skip)

    @tool
    def create_note(
        self,
        lead_id: Optional[str] = None,
        contact_id: Optional[str] = None,
        note_html: Optional[str] = None,
        note: Optional[str] = None,
        activity_at: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> dict:
        """Create a freeform conversation note on a lead.

        Args:
            lead_id: Parent lead id; required.
            contact_id: Contact involved; must belong to lead_id.
            note_html: HTML note text; takes precedence over note.
            note: Plaintext note text.
            activity_at: ISO-8601 datetime of the conversation.
            user_id: Author user id.

        Returns:
            The created NoteActivity dictionary.
        """
        if not lead_id or lead_id not in self.config.leads:
            return self._error()
        if contact_id is not None:
            contact = self.config.contacts.get(contact_id)
            if contact is None or contact.lead_id != lead_id:
                return self._error()
        if user_id is not None and user_id not in self.config.users:
            return self._error()
        resolved_note, resolved_html = self._resolve_note_fields(note, note_html)
        if resolved_note is None and resolved_html is None:
            return self._error()
        resolved_user = user_id or "user_me"
        now = self._now()
        resolved_activity_at = activity_at if activity_at is not None else now
        note_id = self._new_id("note")
        na = NoteActivity(
            id=note_id,
            activity_at=resolved_activity_at,
            lead_id=lead_id,
            contact_id=contact_id,
            organization_id="org_1",
            user_id=resolved_user,
            note=resolved_note,
            note_html=resolved_html,
            created_by="user_me",
            updated_by=None,
            date_created=now,
            date_updated=now,
        )
        self.config.notes[note_id] = na
        return self._note_dict(na)

    @tool
    def update_note(
        self,
        id: str,
        note_html: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Update a conversation note's text.

        Args:
            id: Note id from create_note/list_notes.
            note_html: New HTML note text; takes precedence over note.
            note: New plaintext note text.

        Returns:
            The updated NoteActivity dictionary.
        """
        na = self.config.notes.get(id)
        if na is None:
            return self._error()
        if note is None and note_html is None:
            return self._error()
        resolved_note, resolved_html = self._resolve_note_fields(note, note_html)
        now = self._now()
        na.note = resolved_note
        na.note_html = resolved_html
        na.updated_by = "user_me"
        na.date_updated = now
        return self._note_dict(na)

    @tool
    def delete_note(self, id: str) -> dict:
        """Delete an erroneous conversation note.

        Args:
            id: Note id from create_note/list_notes.

        Returns:
            Empty dictionary.
        """
        if id not in self.config.notes:
            return self._error()
        self.config.notes.pop(id)
        return {}

    # ==================================================================
    # Tools — Tasks
    # ==================================================================
    @tool
    def list_tasks(
        self,
        view: Optional[str] = None,
        lead_id: Optional[str] = None,
        is_complete: Optional[bool] = None,
        _type: Optional[str] = None,
        _order_by: Optional[str] = None,
        date__gte: Optional[str] = None,
        date__lt: Optional[str] = None,
        _limit: int = 100,
        _skip: int = 0,
    ) -> dict:
        """List follow-up tasks by inbox/future/archive view and filters.

        Args:
            view: inbox, future, or archive.
            lead_id: Return only tasks on this lead.
            is_complete: Return only tasks with this completion state.
            _type: Return only tasks of this type, e.g. lead.
            _order_by: Sort by date or -date.
            date__gte: Return only tasks with date at or after this value.
            date__lt: Return only tasks with date before this value.
            _limit: Maximum number of records to return.
            _skip: Number of records to skip.

        Returns:
            Dictionary with a data array of tasks and has_more.
        """
        if not self._valid_pagination(_limit, _skip):
            return self._error()
        if view is not None and view not in ("inbox", "future", "archive"):
            return self._error()
        today = self._today_date()
        tasks = [
            t for t in self.config.tasks.values()
            if (lead_id is None or t.lead_id == lead_id)
            and (is_complete is None or t.is_complete == is_complete)
            and (_type is None or t.activity_type == _type)
            and (date__gte is None or (t.date or "")[:10] >= date__gte[:10])
            and (date__lt is None or (t.date or "")[:10] < date__lt[:10])
        ]
        if view == "inbox":
            tasks = [t for t in tasks if not t.is_complete and (t.date or "")[:10] <= today]
        elif view == "future":
            tasks = [t for t in tasks if not t.is_complete and (t.date or "")[:10] > today]
        elif view == "archive":
            tasks = [t for t in tasks if t.is_complete]
        if _order_by in ("date", "-date"):
            tasks = self._sort_tasks_by_date(tasks, _order_by)
        else:
            tasks.sort(key=lambda t: self._sort_key(t.id))
        data = [self._task_dict(t) for t in tasks]
        return self._paginate(data, _limit, _skip)

    @tool
    def create_task(
        self,
        _type: Optional[str] = None,
        lead_id: Optional[str] = None,
        contact_id: Optional[str] = None,
        text: Optional[str] = None,
        date: Optional[str] = None,
        assigned_to: Optional[str] = None,
        is_complete: bool = False,
        priority: str = "medium",
    ) -> dict:
        """Create a follow-up reminder on an employer.

        Args:
            _type: Task type to create: lead or outgoing_call.
            lead_id: Parent lead id; required.
            contact_id: Person to follow up with; must belong to lead_id.
            text: Reminder text; required for lead tasks.
            date: Date-only or date-time when the task is actionable.
            assigned_to: User id; defaults to user_me.
            is_complete: Completion state; false by default.
            priority: high or medium.

        Returns:
            The created Task dictionary.
        """
        if _type not in ("lead", "outgoing_call"):
            return self._error()
        if not lead_id or lead_id not in self.config.leads:
            return self._error()
        if contact_id is not None:
            contact = self.config.contacts.get(contact_id)
            if contact is None or contact.lead_id != lead_id:
                return self._error()
        if _type == "lead" and not text:
            return self._error()
        if assigned_to is not None and assigned_to not in self.config.users:
            return self._error()
        if priority not in ("high", "medium"):
            return self._error()
        if date is not None and not self._valid_task_date(date):
            return self._error()
        resolved_assigned = assigned_to or "user_me"
        now = self._now()
        task_id = self._new_id("task")
        task = Task(
            id=task_id,
            activity_type=_type,
            lead_id=lead_id,
            contact_id=contact_id,
            organization_id="org_1",
            assigned_to=resolved_assigned,
            assigned_to_name=self._user_name(resolved_assigned),
            created_by="user_me",
            updated_by=None,
            date=date,
            due_date=None,
            is_complete=is_complete,
            is_dateless=date is None,
            text=text,
            priority=priority,
            object_type=None,
            object_id=None,
            resolution=None,
            date_created=now,
            date_updated=now,
        )
        self.config.tasks[task_id] = task
        return self._task_dict(task)

    @tool
    def update_task(
        self,
        id: str,
        text: Optional[str] = None,
        date: Optional[str] = None,
        assigned_to: Optional[str] = None,
        is_complete: Optional[bool] = None,
    ) -> dict:
        """Update a follow-up reminder (complete, reschedule, reassign).

        Args:
            id: Task id from create_task/list_tasks.
            text: New reminder text; only for lead tasks.
            date: New actionable date (date-only or date-time).
            assigned_to: New assignee user id.
            is_complete: New completion state; true moves the task to archive.

        Returns:
            The updated Task dictionary.
        """
        task = self.config.tasks.get(id)
        if task is None:
            return self._error()
        if text is not None and task.activity_type != "lead":
            return self._error()
        if assigned_to is not None and assigned_to not in self.config.users:
            return self._error()
        if date is not None and not self._valid_task_date(date):
            return self._error()
        now = self._now()
        if text is not None:
            task.text = text
        if date is not None:
            task.date = date
            task.is_dateless = False
        if assigned_to is not None:
            task.assigned_to = assigned_to
            task.assigned_to_name = self._user_name(assigned_to)
        if is_complete is not None:
            task.is_complete = is_complete
        task.updated_by = "user_me"
        task.date_updated = now
        return self._task_dict(task)

    @tool
    def delete_task(self, id: str) -> dict:
        """Delete a stale follow-up reminder.

        Args:
            id: Task id from create_task/list_tasks.

        Returns:
            Empty dictionary.
        """
        if id not in self.config.tasks:
            return self._error()
        self.config.tasks.pop(id)
        return {}


TOOL_CLASS = EmployerConversationsWorkspace
