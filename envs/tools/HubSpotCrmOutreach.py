"""HubSpot CRM v3 object and engagement API environment.

A HubSpot CRM-style communication workspace for Antonio's outbound outreach to
Ms. Delgado (JSPOA center coordinator): log calls, track emails, create follow-up
tasks, schedule the maintenance walkthrough before Friday's deadline, and keep
notes attached to contact/company records.
"""

import json
import re
from datetime import datetime, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data / constants
# ---------------------------------------------------------------------------

SEED_TIME = "2026-07-15T14:00:00Z"
DEADLINE = "2026-07-17T17:00:00Z"

CALL_STATUS = {
    "BUSY", "CALLING_CRM_USER", "CANCELED", "COMPLETED", "CONNECTING", "FAILED",
    "IN_PROGRESS", "NO_ANSWER", "QUEUED", "RINGING",
}
CALL_DIRECTION = {"INBOUND", "OUTBOUND"}
EMAIL_DIRECTION = {"EMAIL", "INCOMING_EMAIL", "FORWARDED_EMAIL"}
EMAIL_STATUS = {"BOUNCED", "FAILED", "SCHEDULED", "SENDING", "SENT"}
TASK_STATUS = {"NOT_STARTED", "WAITING", "COMPLETED"}
TASK_PRIORITY = {"LOW", "MEDIUM", "HIGH"}
TASK_TYPE = {"EMAIL", "CALL", "TODO"}
MEETING_OUTCOME = {"SCHEDULED", "COMPLETED", "RESCHEDULED", "NO_SHOW", "CANCELED"}
LIFECYCLE_STAGES = [
    "subscriber", "lead", "marketingqualifiedlead", "salesqualifiedlead",
    "opportunity", "customer", "evangelist",
]

DISPOSITION_GUIDS = {
    "9d9162e7-6cf3-4944-bf63-4dff82258764",  # Busy
    "f240bbac-87c9-4f6e-bf70-924b57d47db7",  # Connected
    "a4c4c377-d246-4b32-a13b-75a56a4cd0ff",  # Left live message
    "b2cf5968-551e-4856-9783-52b3da59a7d0",  # Left voicemail
    "73a0d17f-1163-4015-bdd5-ec830791da20",  # No answer
    "17b47fee-58de-441e-a44c-c6300d46f273",  # Wrong number
}

COMPANY_PROPS = {
    "name", "domain", "phone", "website", "city", "state", "industry",
    "description", "lifecyclestage", "hubspot_owner_id",
    "createdate", "hs_createdate", "hs_lastmodifieddate", "hs_object_id",
}
CONTACT_PROPS = {
    "email", "firstname", "lastname", "phone", "mobilephone", "jobtitle",
    "company", "website", "address", "city", "state", "country", "zip",
    "lifecyclestage", "hubspot_owner_id",
    "createdate", "lastmodifieddate", "hs_createdate", "hs_lastmodifieddate", "hs_object_id",
}
CALL_PROPS = {
    "hs_timestamp", "hs_call_title", "hs_call_body", "hs_call_direction",
    "hs_call_status", "hs_call_disposition", "hs_call_duration",
    "hs_call_from_number", "hs_call_to_number", "hs_call_recording_url",
    "hs_call_source", "hs_call_has_voicemail", "hubspot_owner_id",
    "hs_createdate", "hs_lastmodifieddate", "hs_object_id",
}
EMAIL_PROPS = {
    "hs_timestamp", "hs_email_direction", "hs_email_status", "hs_email_subject",
    "hs_email_text", "hs_email_html", "hs_email_headers", "hubspot_owner_id",
    "hs_email_from_email", "hs_email_from_firstname", "hs_email_from_lastname",
    "hs_email_to_email", "hs_email_to_firstname", "hs_email_to_lastname",
    "hs_createdate", "hs_lastmodifieddate", "hs_object_id",
}
TASK_PROPS = {
    "hs_timestamp", "hs_task_subject", "hs_task_body", "hs_task_status",
    "hs_task_priority", "hs_task_type", "hs_task_reminders", "hubspot_owner_id",
    "hs_createdate", "hs_lastmodifieddate", "hs_object_id",
}
MEETING_PROPS = {
    "hs_timestamp", "hs_meeting_title", "hs_meeting_body", "hs_meeting_start_time",
    "hs_meeting_end_time", "hs_meeting_location", "hs_meeting_outcome",
    "hs_meeting_external_url", "hs_internal_meeting_notes", "hubspot_owner_id",
    "hs_createdate", "hs_lastmodifieddate", "hs_object_id",
}
NOTE_PROPS = {
    "hs_timestamp", "hs_note_body", "hubspot_owner_id",
    "hs_createdate", "hs_lastmodifieddate", "hs_object_id",
}

OBJECT_PROPS = {
    "companies": COMPANY_PROPS,
    "contacts": CONTACT_PROPS,
    "calls": CALL_PROPS,
    "emails": EMAIL_PROPS,
    "tasks": TASK_PROPS,
    "meetings": MEETING_PROPS,
    "notes": NOTE_PROPS,
}

ENUM_PROPS = {
    "companies": {"lifecyclestage": set(LIFECYCLE_STAGES)},
    "contacts": {"lifecyclestage": set(LIFECYCLE_STAGES)},
    "calls": {"hs_call_status": CALL_STATUS, "hs_call_direction": CALL_DIRECTION},
    "emails": {"hs_email_direction": EMAIL_DIRECTION, "hs_email_status": EMAIL_STATUS},
    "tasks": {
        "hs_task_status": TASK_STATUS,
        "hs_task_priority": TASK_PRIORITY,
        "hs_task_type": TASK_TYPE,
    },
    "meetings": {"hs_meeting_outcome": MEETING_OUTCOME},
    "notes": {},
}

SYSTEM_PROPS = {
    "companies": ["createdate", "hs_lastmodifieddate", "hs_object_id", "hs_createdate"],
    "contacts": ["createdate", "lastmodifieddate", "hs_object_id", "hs_createdate"],
    "calls": ["hs_createdate", "hs_lastmodifieddate", "hs_object_id"],
    "emails": ["hs_createdate", "hs_lastmodifieddate", "hs_object_id"],
    "tasks": ["hs_createdate", "hs_lastmodifieddate", "hs_object_id"],
    "meetings": ["hs_createdate", "hs_lastmodifieddate", "hs_object_id"],
    "notes": ["hs_createdate", "hs_lastmodifieddate", "hs_object_id"],
}

READONLY_PROPS = {
    "createdate", "lastmodifieddate", "hs_createdate", "hs_lastmodifieddate",
    "hs_object_id",
    "hs_email_from_email", "hs_email_from_firstname", "hs_email_from_lastname",
    "hs_email_to_email", "hs_email_to_firstname", "hs_email_to_lastname",
}

DATE_PROPS = {
    "hs_timestamp", "hs_meeting_start_time", "hs_meeting_end_time",
    "hs_task_reminders",
}

DEFAULT_SEARCHABLE = {
    "companies": ["website", "phone", "name", "domain"],
    "contacts": [
        "firstname", "lastname", "email", "phone", "hs_additional_emails",
        "fax", "mobilephone", "company", "hs_marketable_until_renewal",
    ],
    "calls": ["hs_call_title", "hs_body_preview"],
    "emails": ["hs_email_subject"],
    "meetings": ["hs_meeting_title", "hs_meeting_body"],
    "notes": ["hs_note_body"],
    "tasks": ["hs_task_body", "hs_task_subject"],
}

DEFAULT_RETURNED_PROPS = {
    "companies": ["name", "domain", "createdate", "hs_lastmodifieddate", "hs_object_id"],
    "contacts": ["firstname", "lastname", "email", "lastmodifieddate", "hs_object_id", "createdate"],
    "calls": ["hs_createdate", "hs_lastmodifieddate", "hs_object_id"],
    "emails": ["hs_createdate", "hs_lastmodifieddate", "hs_object_id"],
    "meetings": ["hs_createdate", "hs_lastmodifieddate", "hs_object_id"],
    "notes": ["hs_createdate", "hs_lastmodifieddate", "hs_object_id"],
    "tasks": ["hs_createdate", "hs_lastmodifieddate", "hs_object_id"],
}

OBJECT_STORE_KEYS = {"companies", "contacts", "calls", "emails", "tasks", "meetings", "notes"}

OBJECT_TYPE_MAP = {
    "contacts": "contacts", "contact": "contacts", "0-1": "contacts",
    "companies": "companies", "company": "companies", "0-2": "companies",
    "calls": "calls", "call": "calls", "0-48": "calls",
    "emails": "emails", "email": "emails", "0-49": "emails",
    "meetings": "meetings", "meeting": "meetings", "0-47": "meetings",
    "notes": "notes", "note": "notes", "0-46": "notes",
    "tasks": "tasks", "task": "tasks", "0-27": "tasks",
}

SINGULAR_MAP = {
    "contact": "contacts", "company": "companies", "call": "calls",
    "email": "emails", "meeting": "meetings", "note": "notes", "task": "tasks",
}

VALID_ASSOCIATION_TYPES = {
    ("calls", "contacts"): {194},
    ("calls", "companies"): {182},
    ("emails", "contacts"): {198},
    ("emails", "companies"): {186},
    ("meetings", "contacts"): {200},
    ("meetings", "companies"): {188},
    ("notes", "contacts"): {202},
    ("notes", "companies"): {190},
    ("tasks", "contacts"): {204},
    ("tasks", "companies"): {192},
    ("contacts", "companies"): {279, 1},
    ("contacts", "calls"): {193},
    ("contacts", "emails"): {197},
    ("contacts", "meetings"): {199},
    ("contacts", "notes"): {201},
    ("contacts", "tasks"): {203},
}

ASSOC_TO_TARGET = {}
for (_from, _to), _ids in VALID_ASSOCIATION_TYPES.items():
    for _tid in _ids:
        ASSOC_TO_TARGET[(_from, _tid)] = _to

FILTER_OPERATORS = {
    "LT", "LTE", "GT", "GTE", "EQ", "NEQ", "BETWEEN", "IN", "NOT_IN",
    "HAS_PROPERTY", "NOT_HAS_PROPERTY", "CONTAINS_TOKEN", "NOT_CONTAINS_TOKEN",
}

PHONE_PROPS = {"phone", "mobilephone", "hs_call_from_number", "hs_call_to_number"}

CORRELATION_ID = "a43683b0-5717-4ceb-80b4-104d02915d8c"


def _to_unix_ms(value: str, property_name: str = "hs_timestamp") -> int:
    """Convert an ISO-8601 string or a Unix-milliseconds string to Unix ms.

    Raises a controlled HubSpotError (INVALID_DATE) when the value cannot be
    parsed, so invalid time inputs produce refusals rather than crashes.
    """
    s = str(value).strip()
    if s.lstrip("-").isdigit():
        return int(s)
    iso = s
    if iso.endswith("Z"):
        iso = iso[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        raise HubSpotError(
            f"Invalid date-time value for '{property_name}': {value}",
            category="INVALID_DATE",
            code="INVALID_DATE",
            property_name=property_name,
        )
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


class HubSpotError(Exception):
    """Internal error used to return HubSpot-shaped refusals."""

    def __init__(self, message: str, category: str = "VALIDATION_ERROR",
                 code: Optional[str] = None, property_name: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.category = category
        self.code = code or category
        self.property_name = property_name


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------

class Team(BaseModel):
    """A HubSpot team membership on an owner record."""
    id: str = Field(..., description="Team id")
    name: str = Field(..., description="Team name")
    primary: bool = Field(..., description="Whether this is the primary team")


class Owner(BaseModel):
    """A HubSpot user who owns records; supplies hubspot_owner_id values."""
    id: str = Field(..., description="Owner ID; used as hubspot_owner_id on records")
    email: str = Field(..., description="Owner email address")
    type: str = Field(default="PERSON", description="Owner type")
    firstName: str = Field(..., description="Owner first name")
    lastName: str = Field(..., description="Owner last name")
    userId: int = Field(..., description="Numeric user id (not used for assignment)")
    userIdIncludingInactive: int = Field(..., description="Numeric user id including inactive users")
    createdAt: str = Field(..., description="ISO-8601 creation timestamp")
    updatedAt: str = Field(..., description="ISO-8601 update timestamp")
    archived: bool = Field(default=False, description="Soft-deleted flag")
    teams: List[Team] = Field(default_factory=list, description="Team memberships")


class Record(BaseModel):
    """Shared CRM record envelope used by companies, contacts and engagements."""
    id: str = Field(..., description="Record id in the envelope")
    properties: Dict[str, str] = Field(..., description="String property map")
    createdAt: str = Field(..., description="ISO-8601 record creation timestamp")
    updatedAt: str = Field(..., description="ISO-8601 record update timestamp")
    archived: bool = Field(default=False, description="Soft-deleted flag")


class Association(BaseModel):
    """A directional typed link between two records."""
    from_object_type: str = Field(..., description="From object type (plural name)")
    from_object_id: str = Field(..., description="From record id")
    to_object_type: str = Field(..., description="To object type (plural name)")
    to_object_id: str = Field(..., description="To record id")
    association_category: str = Field(default="HUBSPOT_DEFINED", description="Association category")
    association_type_id: int = Field(..., description="Directional HUBSPOT_DEFINED type ID")


def _seed_owners() -> List[Owner]:
    return [
        Owner(
            id="11349275740", email="antonio.rivera@example.com", type="PERSON",
            firstName="Antonio", lastName="Rivera", userId=9586504,
            userIdIncludingInactive=9586504, createdAt="2026-01-05T09:00:00Z",
            updatedAt="2026-06-01T09:00:00Z", archived=False, teams=[],
        ),
        Owner(
            id="64492917", email="marisol.vega@example.com", type="PERSON",
            firstName="Marisol", lastName="Vega", userId=9586505,
            userIdIncludingInactive=9586505, createdAt="2026-01-05T09:00:00Z",
            updatedAt="2026-06-01T09:00:00Z", archived=False, teams=[],
        ),
    ]


def _seed_companies() -> Dict[str, Record]:
    ts = SEED_TIME
    rows = [
        ("65059681001", {
            "name": "JSPOA", "domain": "jspoa.org", "phone": "(504) 555-0134",
            "city": "New Orleans", "state": "LA", "industry": "Nonprofit / Community Center",
            "hubspot_owner_id": "11349275740",
        }),
        ("65059681002", {
            "name": "Riverview Estates HOA", "domain": "riverviewestates.org",
            "phone": "(504) 555-0141", "city": "New Orleans", "state": "LA",
            "industry": "Residential HOA", "hubspot_owner_id": "11349275740",
        }),
        ("65059681003", {
            "name": "Magnolia Gardens POA", "domain": "magnoliagardenspoa.org",
            "phone": "(504) 555-0157", "city": "New Orleans", "state": "LA",
            "industry": "Residential POA", "hubspot_owner_id": "11349275740",
        }),
        ("65059681004", {
            "name": "Bayou Maintenance Co.", "domain": "bayoumaintenance.com",
            "phone": "(504) 555-0162", "city": "Metairie", "state": "LA",
            "industry": "Maintenance Services", "hubspot_owner_id": "11349275740",
        }),
    ]
    out: Dict[str, Record] = {}
    for cid, props in rows:
        full = dict(props)
        full["createdate"] = ts
        full["hs_createdate"] = ts
        full["hs_lastmodifieddate"] = ts
        full["hs_object_id"] = cid
        out[cid] = Record(id=cid, properties=full, createdAt=ts, updatedAt=ts, archived=False)
    return out


def _seed_contacts() -> Dict[str, Record]:
    ts = SEED_TIME
    rows = [
        ("65059681011", {
            "email": "lucia.delgado@jspoa.org", "firstname": "Lucia", "lastname": "Delgado",
            "phone": "(504) 555-0134", "jobtitle": "Center Coordinator", "company": "JSPOA",
            "lifecyclestage": "lead", "hubspot_owner_id": "11349275740",
        }),
        ("65059681012", {
            "email": "maria.hernandez@riverviewestates.org", "firstname": "Maria",
            "lastname": "Hernandez", "phone": "(504) 555-0142",
            "jobtitle": "HOA Board President", "company": "Riverview Estates HOA",
            "lifecyclestage": "subscriber", "hubspot_owner_id": "11349275740",
        }),
        ("65059681013", {
            "email": "james.obrien@magnoliagardenspoa.org", "firstname": "James",
            "lastname": "O'Brien", "phone": "(504) 555-0158",
            "jobtitle": "POA Board Treasurer", "company": "Magnolia Gardens POA",
            "lifecyclestage": "subscriber", "hubspot_owner_id": "11349275740",
        }),
        ("65059681014", {
            "email": "dana.collins@bayoumaintenance.com", "firstname": "Dana",
            "lastname": "Collins", "phone": "(504) 555-0163",
            "jobtitle": "Office Manager", "company": "Bayou Maintenance Co.",
            "lifecyclestage": "lead", "hubspot_owner_id": "11349275740",
        }),
        ("65059681015", {
            "email": "robert.greene@riverviewestates.org", "firstname": "Robert",
            "lastname": "Greene", "phone": "(504) 555-0143",
            "jobtitle": "HOA Board Member", "company": "Riverview Estates HOA",
            "lifecyclestage": "subscriber", "hubspot_owner_id": "11349275740",
        }),
        ("65059681016", {
            "email": "alicia.morales@magnoliagardenspoa.org", "firstname": "Alicia",
            "lastname": "Morales", "phone": "(504) 555-0159",
            "jobtitle": "POA Secretary", "company": "Magnolia Gardens POA",
            "lifecyclestage": "subscriber", "hubspot_owner_id": "11349275740",
        }),
        ("65059681017", {
            "email": "terrence.holden@jspoa.org", "firstname": "Terrence",
            "lastname": "Holden", "phone": "(504) 555-0136",
            "jobtitle": "Facilities Volunteer", "company": "JSPOA",
            "lifecyclestage": "subscriber", "hubspot_owner_id": "11349275740",
        }),
        ("65059681018", {
            "email": "gina.patel@bayoumaintenance.com", "firstname": "Gina",
            "lastname": "Patel", "phone": "(504) 555-0164",
            "jobtitle": "Field Supervisor", "company": "Bayou Maintenance Co.",
            "lifecyclestage": "lead", "hubspot_owner_id": "11349275740",
        }),
    ]
    out: Dict[str, Record] = {}
    for cid, props in rows:
        full = dict(props)
        full["createdate"] = ts
        full["lastmodifieddate"] = ts
        full["hs_createdate"] = ts
        full["hs_lastmodifieddate"] = ts
        full["hs_object_id"] = cid
        out[cid] = Record(id=cid, properties=full, createdAt=ts, updatedAt=ts, archived=False)
    return out


def _seed_notes() -> Dict[str, Record]:
    ts = SEED_TIME
    cid = "65059681031"
    full = {
        "hs_timestamp": ts,
        "hs_note_body": (
            "Volunteer building-maintenance coordinator opening. Walkthrough must be "
            "scheduled before Friday 2026-07-17 17:00 UTC. Contact center coordinator "
            "Ms. Delgado to arrange."
        ),
        "hubspot_owner_id": "11349275740",
        "hs_createdate": ts,
        "hs_lastmodifieddate": ts,
        "hs_object_id": cid,
    }
    return {cid: Record(id=cid, properties=full, createdAt=ts, updatedAt=ts, archived=False)}


def _seed_associations() -> List[Association]:
    return [
        Association(
            from_object_type="contacts", from_object_id="65059681011",
            to_object_type="companies", to_object_id="65059681001",
            association_category="HUBSPOT_DEFINED", association_type_id=279,
        ),
        Association(
            from_object_type="notes", from_object_id="65059681031",
            to_object_type="companies", to_object_id="65059681001",
            association_category="HUBSPOT_DEFINED", association_type_id=190,
        ),
    ]


class HubSpotCrmOutreachState(BaseModel):
    """Top-level scenario model holding the complete HubSpot CRM state."""
    current_time: str = Field(default=SEED_TIME, description="Environment clock as an ISO-8601 string")
    deadline: str = Field(default=DEADLINE, description="Scenario walkthrough scheduling deadline")
    next_record_id: int = Field(default=65059681032, ge=0, description="Deterministic record id counter")
    owners: List[Owner] = Field(default_factory=_seed_owners, description="CRM owners by owner id")
    companies: Dict[str, Record] = Field(default_factory=_seed_companies, description="Companies by record id")
    contacts: Dict[str, Record] = Field(default_factory=_seed_contacts, description="Contacts by record id")
    calls: Dict[str, Record] = Field(default_factory=dict, description="Calls by record id")
    emails: Dict[str, Record] = Field(default_factory=dict, description="Emails by record id")
    tasks: Dict[str, Record] = Field(default_factory=dict, description="Tasks by record id")
    meetings: Dict[str, Record] = Field(default_factory=dict, description="Meetings by record id")
    notes: Dict[str, Record] = Field(default_factory=_seed_notes, description="Notes by record id")
    associations: List[Association] = Field(default_factory=_seed_associations, description="Typed directional associations")


DATABASE_SCHEMA = [Team, Owner, Record, Association, HubSpotCrmOutreachState]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class HubSpotCrmOutreach:
    """HubSpot CRM v3 object and engagement API for Antonio's outbound outreach."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = HubSpotCrmOutreachState(**config)

    # -- internal helpers ---------------------------------------------------

    def _err(self, message: str, category: str = "VALIDATION_ERROR",
             code: Optional[str] = None, property_name: Optional[str] = None) -> dict:
        code = code or category
        status_map = {
            "VALIDATION_ERROR": 400,
            "OBJECT_NOT_FOUND": 404,
            "CONFLICT": 409,
            "INVALID_DATE": 400,
            "PROPERTY_DOESNT_EXIST": 400,
        }
        status = status_map.get(category, 400)
        err: dict = {"message": message, "code": code}
        if property_name is not None:
            err["context"] = {"propertyName": [property_name]}
        return {
            "status": status,
            "statusText": "error",
            "message": message,
            "errors": [err],
            "category": category,
            "correlationId": CORRELATION_ID,
        }

    def _store(self, object_type: str) -> Dict[str, Record]:
        return {
            "companies": self.config.companies,
            "contacts": self.config.contacts,
            "calls": self.config.calls,
            "emails": self.config.emails,
            "tasks": self.config.tasks,
            "meetings": self.config.meetings,
            "notes": self.config.notes,
        }[object_type]

    @staticmethod
    def _resolve_object(value) -> Optional[str]:
        if value is None:
            return None
        return OBJECT_TYPE_MAP.get(str(value).lower())

    @staticmethod
    def _coerce_property_value(key: str, value) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, str):
            return value
        raise HubSpotError(f"Property '{key}' value must be a string", property_name=key)

    def _validate_property_value(self, object_type: str, key: str, value: str) -> None:
        enum_map = ENUM_PROPS.get(object_type, {})
        if key in enum_map and value != "" and value not in enum_map[key]:
            raise HubSpotError(
                f"Invalid value for property '{key}': {value}",
                property_name=key,
            )
        if key in DATE_PROPS and value != "":
            _to_unix_ms(value, key)
        if object_type == "calls":
            if key == "hs_call_duration" and value != "" and not value.isdigit():
                raise HubSpotError(
                    "hs_call_duration must be an integer number of milliseconds",
                    property_name=key,
                )
            if key == "hs_call_recording_url" and value != "" and not value.startswith("https://"):
                raise HubSpotError("hs_call_recording_url must be an HTTPS URL", property_name=key)
            if key == "hs_call_source" and value != "" and value != "INTEGRATIONS_PLATFORM":
                raise HubSpotError("hs_call_source must be INTEGRATIONS_PLATFORM", property_name=key)
            if key == "hs_call_has_voicemail" and value != "" and value not in ("true", "false"):
                raise HubSpotError("hs_call_has_voicemail must be 'true' or 'false'", property_name=key)
            if key == "hs_call_disposition" and value != "" and value not in DISPOSITION_GUIDS:
                raise HubSpotError("hs_call_disposition must be a valid disposition GUID", property_name=key)
        if object_type == "notes" and key == "hs_note_body" and len(value) > 65536:
            raise HubSpotError("hs_note_body exceeds 65,536 characters", property_name=key)
        if object_type == "emails" and key == "hs_email_headers" and value != "":
            try:
                parsed = json.loads(value)
            except (ValueError, TypeError):
                raise HubSpotError(
                    "hs_email_headers must be a valid JSON object",
                    property_name=key,
                )
            if not isinstance(parsed, dict):
                raise HubSpotError(
                    "hs_email_headers must be a JSON object",
                    property_name=key,
                )

    def _validate_create_props(self, object_type: str, properties) -> Dict[str, str]:
        if properties is None:
            properties = {}
        if not isinstance(properties, dict):
            raise HubSpotError("properties must be an object")
        known = OBJECT_PROPS[object_type]
        cleaned: Dict[str, str] = {}
        for key, value in properties.items():
            if not isinstance(key, str) or key == "":
                raise HubSpotError("Property names must be non-empty strings")
            if key in READONLY_PROPS:
                continue
            if key not in known:
                raise HubSpotError(
                    f"Property '{key}' does not exist",
                    code="PROPERTY_DOESNT_EXIST",
                    property_name=key,
                )
            val = self._coerce_property_value(key, value)
            self._validate_property_value(object_type, key, val)
            cleaned[key] = val
        return cleaned

    def _validate_update_props(self, object_type: str, properties) -> Dict[str, str]:
        if properties is None:
            properties = {}
        if not isinstance(properties, dict):
            raise HubSpotError("properties must be an object")
        known = OBJECT_PROPS[object_type]
        cleaned: Dict[str, str] = {}
        for key, value in properties.items():
            if not isinstance(key, str) or key == "":
                raise HubSpotError("Property names must be non-empty strings")
            if key in READONLY_PROPS:
                continue
            if key not in known:
                raise HubSpotError(
                    f"Property '{key}' does not exist",
                    code="PROPERTY_DOESNT_EXIST",
                    property_name=key,
                )
            val = self._coerce_property_value(key, value)
            self._validate_property_value(object_type, key, val)
            cleaned[key] = val
        return cleaned

    def _check_required(self, object_type: str, cleaned: Dict[str, str]) -> None:
        if object_type == "companies":
            if not cleaned.get("name") and not cleaned.get("domain"):
                raise HubSpotError("At least one of name or domain is required", property_name="name")
        elif object_type == "calls":
            if not cleaned.get("hs_timestamp"):
                raise HubSpotError("hs_timestamp is required", property_name="hs_timestamp")
        elif object_type == "emails":
            if not cleaned.get("hs_timestamp"):
                raise HubSpotError("hs_timestamp is required", property_name="hs_timestamp")
            if not cleaned.get("hs_email_direction"):
                raise HubSpotError("hs_email_direction is required", property_name="hs_email_direction")
        elif object_type == "tasks":
            if not cleaned.get("hs_timestamp"):
                raise HubSpotError("hs_timestamp is required", property_name="hs_timestamp")
        elif object_type == "meetings":
            if not cleaned.get("hs_meeting_start_time"):
                raise HubSpotError("hs_meeting_start_time is required", property_name="hs_meeting_start_time")
        elif object_type == "notes":
            if not cleaned.get("hs_timestamp"):
                raise HubSpotError("hs_timestamp is required", property_name="hs_timestamp")

    def _validate_meeting_times(self, props: Dict[str, str]) -> None:
        start = props.get("hs_meeting_start_time")
        end = props.get("hs_meeting_end_time")
        if not start or start == "":
            raise HubSpotError(
                "hs_meeting_start_time is required",
                code="INVALID_DATE",
                property_name="hs_meeting_start_time",
            )
        if not end or end == "":
            raise HubSpotError(
                "hs_meeting_end_time is required",
                code="INVALID_DATE",
                property_name="hs_meeting_end_time",
            )
        start_ms = _to_unix_ms(start, "hs_meeting_start_time")
        end_ms = _to_unix_ms(end, "hs_meeting_end_time")
        if end_ms >= _to_unix_ms(self.config.deadline, "hs_meeting_end_time"):
            raise HubSpotError(
                "Meeting end time must be before the Friday deadline",
                code="INVALID_DATE",
                property_name="hs_meeting_end_time",
            )
        if end_ms <= start_ms:
            raise HubSpotError(
                "hs_meeting_end_time must be after hs_meeting_start_time",
                code="INVALID_DATE",
                property_name="hs_meeting_end_time",
            )
        ts = props.get("hs_timestamp")
        if ts and ts != "" and _to_unix_ms(ts, "hs_timestamp") >= _to_unix_ms(
                self.config.deadline, "hs_timestamp"):
            raise HubSpotError(
                "hs_timestamp must be before the Friday deadline",
                code="INVALID_DATE",
                property_name="hs_timestamp",
            )

    def _validate_task_reminder(self, props: Dict[str, str]) -> None:
        reminder = props.get("hs_task_reminders")
        due = props.get("hs_timestamp")
        if reminder and due and reminder != "" and due != "":
            if _to_unix_ms(reminder, "hs_task_reminders") >= _to_unix_ms(due, "hs_timestamp"):
                raise HubSpotError(
                    "hs_task_reminders must be earlier than hs_timestamp",
                    property_name="hs_task_reminders",
                )

    def _derive_email_fields(self, cleaned: Dict[str, str]) -> Dict[str, str]:
        headers = cleaned.get("hs_email_headers")
        if not headers:
            return cleaned
        try:
            data = json.loads(headers)
        except (ValueError, TypeError):
            data = {}
        if isinstance(data, dict):
            sender = data.get("from")
            if isinstance(sender, dict):
                if isinstance(sender.get("email"), str) and sender["email"]:
                    cleaned["hs_email_from_email"] = sender["email"]
                if isinstance(sender.get("firstName"), str) and sender["firstName"]:
                    cleaned["hs_email_from_firstname"] = sender["firstName"]
                if isinstance(sender.get("lastName"), str) and sender["lastName"]:
                    cleaned["hs_email_from_lastname"] = sender["lastName"]
            to_list = data.get("to")
            if isinstance(to_list, list) and to_list:
                to = to_list[0]
                if isinstance(to, dict):
                    if isinstance(to.get("email"), str) and to["email"]:
                        cleaned["hs_email_to_email"] = to["email"]
                    if isinstance(to.get("firstName"), str) and to["firstName"]:
                        cleaned["hs_email_to_firstname"] = to["firstName"]
                    if isinstance(to.get("lastName"), str) and to["lastName"]:
                        cleaned["hs_email_to_lastname"] = to["lastName"]
        return cleaned

    def _create_record(self, object_type: str, cleaned: Dict[str, str],
                       associations) -> Record:
        # Pre-validate associations before any write so refusals change nothing.
        pending: List[tuple] = []
        if associations is not None:
            if not isinstance(associations, list):
                raise HubSpotError("associations must be a list")
            for assoc in associations:
                if not isinstance(assoc, dict):
                    raise HubSpotError("Invalid association entry")
                to = assoc.get("to")
                if not isinstance(to, dict) or "id" not in to:
                    raise HubSpotError("Invalid association: missing to.id")
                to_id = str(to["id"])
                types = assoc.get("types")
                if not isinstance(types, list) or not types:
                    raise HubSpotError("Invalid association: missing types")
                for t in types:
                    if not isinstance(t, dict):
                        raise HubSpotError("Invalid association type")
                    category = t.get("associationCategory")
                    type_id = t.get("associationTypeId")
                    if category != "HUBSPOT_DEFINED" or not isinstance(type_id, int):
                        raise HubSpotError("Invalid association type")
                    to_type = ASSOC_TO_TARGET.get((object_type, type_id))
                    if to_type is None:
                        raise HubSpotError(
                            f"Association type {type_id} is not valid for {object_type}",
                            property_name="associationTypeId",
                        )
                    if to_id not in self._store(to_type):
                        raise HubSpotError(
                            "Association target record not found",
                            category="OBJECT_NOT_FOUND",
                            code="OBJECT_NOT_FOUND",
                        )
                    pending.append((to_type, to_id, type_id))

        record_id = str(self.config.next_record_id)
        self.config.next_record_id += 1
        ts = self.config.current_time
        full = dict(cleaned)
        for sp in SYSTEM_PROPS[object_type]:
            if sp not in full:
                full[sp] = ts
        full["hs_object_id"] = record_id
        record = Record(id=record_id, properties=full, createdAt=ts, updatedAt=ts, archived=False)
        self._store(object_type)[record_id] = record
        for to_type, to_id, type_id in pending:
            self._add_association(object_type, record_id, to_type, to_id, type_id)
        return record

    def _update_record(self, object_type: str, record_id: str, cleaned: Dict[str, str]) -> Record:
        store = self._store(object_type)
        record = store.get(record_id)
        if record is None:
            raise HubSpotError("Object not found", category="OBJECT_NOT_FOUND", code="OBJECT_NOT_FOUND")
        if object_type in ("companies", "contacts") and "lifecyclestage" in cleaned:
            current = record.properties.get("lifecyclestage", "")
            new = cleaned["lifecyclestage"]
            if current and new:
                try:
                    if LIFECYCLE_STAGES.index(new) < LIFECYCLE_STAGES.index(current):
                        raise HubSpotError(
                            "lifecyclestage cannot move backward",
                            property_name="lifecyclestage",
                        )
                except ValueError:
                    raise HubSpotError(
                        "lifecyclestage cannot move backward",
                        property_name="lifecyclestage",
                    )
        props = dict(record.properties)
        for k, v in cleaned.items():
            props[k] = v
        props["hs_lastmodifieddate"] = self.config.current_time
        if object_type == "contacts":
            props["lastmodifieddate"] = self.config.current_time
        record.properties = props
        record.updatedAt = self.config.current_time
        return record

    def _add_association(self, from_type: str, from_id: str, to_type: str,
                         to_id: str, type_id: int) -> None:
        if from_type not in OBJECT_STORE_KEYS or to_type not in OBJECT_STORE_KEYS:
            raise HubSpotError("Invalid association object type")
        if from_id not in self._store(from_type) or to_id not in self._store(to_type):
            raise HubSpotError(
                "One or both records not found",
                category="OBJECT_NOT_FOUND",
                code="OBJECT_NOT_FOUND",
            )
        if (from_type, to_type) not in VALID_ASSOCIATION_TYPES or \
                type_id not in VALID_ASSOCIATION_TYPES[(from_type, to_type)]:
            raise HubSpotError(
                f"Association type {type_id} is not valid for {from_type} -> {to_type}",
                property_name="associationTypeId",
            )
        for a in self.config.associations:
            if (a.from_object_type == from_type and a.from_object_id == from_id and
                    a.to_object_type == to_type and a.to_object_id == to_id and
                    a.association_type_id == type_id):
                return
        self.config.associations.append(Association(
            from_object_type=from_type, from_object_id=from_id,
            to_object_type=to_type, to_object_id=to_id,
            association_category="HUBSPOT_DEFINED", association_type_id=type_id,
        ))

    def _remove_association(self, from_type: str, from_id: str, to_type: str,
                            to_id: str, type_id: int) -> None:
        for i, a in enumerate(self.config.associations):
            if (a.from_object_type == from_type and a.from_object_id == from_id and
                    a.to_object_type == to_type and a.to_object_id == to_id and
                    a.association_type_id == type_id):
                del self.config.associations[i]
                return
        raise HubSpotError("Association not found", category="OBJECT_NOT_FOUND", code="OBJECT_NOT_FOUND")

    def _has_association(self, record: Record, record_type: str,
                         target_type: str, target_id: str) -> bool:
        for a in self.config.associations:
            if (a.from_object_type == record_type and a.from_object_id == record.id and
                    a.to_object_type == target_type and a.to_object_id == target_id):
                return True
            if (a.to_object_type == record_type and a.to_object_id == record.id and
                    a.from_object_type == target_type and a.from_object_id == target_id):
                return True
        return False

    def _associations_for(self, record_type: str, record_id: str,
                          requested: List[str]) -> Dict[str, List[str]]:
        result: Dict[str, List[str]] = {}
        for req in requested or []:
            if not isinstance(req, str):
                continue
            target = SINGULAR_MAP.get(req, req)
            if target not in OBJECT_STORE_KEYS:
                continue
            ids = []
            for a in self.config.associations:
                if (a.from_object_type == record_type and a.from_object_id == record_id and
                        a.to_object_type == target):
                    ids.append(a.to_object_id)
                elif (a.to_object_type == record_type and a.to_object_id == record_id and
                        a.from_object_type == target):
                    ids.append(a.from_object_id)
            result[target] = sorted(set(ids))
        return result

    def _full_envelope(self, record: Record, object_type: Optional[str] = None,
                       properties=None, associations=None) -> dict:
        if properties is not None:
            if not isinstance(properties, list):
                raise HubSpotError("properties must be a list of property names")
            props = {k: v for k, v in record.properties.items() if k in properties}
        else:
            props = dict(record.properties)
        result = {
            "id": record.id,
            "properties": props,
            "createdAt": record.createdAt,
            "updatedAt": record.updatedAt,
            "archived": record.archived,
        }
        if associations is not None:
            if not isinstance(associations, list):
                raise HubSpotError("associations must be a list of object types")
            if object_type is not None:
                result["associations"] = self._associations_for(object_type, record.id, associations)
        return result

    def _search_envelope(self, record: Record, object_type: str,
                         extra_props: Optional[List[str]]) -> dict:
        keys = list(DEFAULT_RETURNED_PROPS[object_type])
        if extra_props:
            for k in extra_props:
                if k not in keys:
                    keys.append(k)
        props = {k: v for k, v in record.properties.items() if k in keys}
        return {
            "id": record.id,
            "properties": props,
            "createdAt": record.createdAt,
            "updatedAt": record.updatedAt,
            "archived": record.archived,
        }

    @staticmethod
    def _to_number(value) -> Optional[float]:
        try:
            if value == "":
                return None
            return float(value)
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _phone_norm(s) -> str:
        digits = "".join(ch for ch in str(s) if ch.isdigit())
        return digits[-10:] if len(digits) >= 10 else digits

    def _value_eq(self, stored: str, filter_value, phone: bool = False) -> bool:
        if filter_value is None:
            return False
        fv = str(filter_value)
        if phone and stored and fv:
            return self._phone_norm(stored) == self._phone_norm(fv)
        return stored == fv

    def _compare(self, stored: str, value) -> int:
        if value is None:
            return 1 if stored else 0
        a = self._to_number(stored)
        b = self._to_number(str(value))
        if a is not None and b is not None:
            return (a > b) - (a < b)
        al, bl = stored.lower(), str(value).lower()
        return (al > bl) - (al < bl)

    def _contains_token(self, stored: str, pattern) -> bool:
        if pattern is None:
            return False
        p = str(pattern)
        if "*" in p:
            regex = "^" + re.escape(p).replace(r"\*", ".*") + "$"
            return re.search(regex, stored, re.IGNORECASE) is not None
        return p.lower() in stored.lower()

    def _assoc_pseudo_target(self, name: str) -> Optional[str]:
        obj = name[len("associations."):]
        target = SINGULAR_MAP.get(obj, obj)
        if target in OBJECT_STORE_KEYS:
            return target
        return None

    def _validate_filter(self, object_type: str, f) -> None:
        if not isinstance(f, dict):
            raise HubSpotError("Each filter must be an object")
        prop = f.get("propertyName")
        op = f.get("operator")
        if not isinstance(prop, str) or prop == "":
            raise HubSpotError("Filter propertyName is required")
        if op not in FILTER_OPERATORS:
            raise HubSpotError(f"Unsupported filter operator: {op}")
        if prop.startswith("associations."):
            target = self._assoc_pseudo_target(prop)
            if target is None:
                raise HubSpotError(
                    f"Invalid association filter property: {prop}",
                    property_name="propertyName",
                )
            if op != "EQ":
                raise HubSpotError(
                    "Association filters only support the EQ operator",
                    property_name="operator",
                )
            value = f.get("value")
            if value is None or (isinstance(value, str) and value == ""):
                raise HubSpotError(
                    "Association filters require a non-empty value",
                    property_name="value",
                )
        else:
            allowed = set(OBJECT_PROPS.get(object_type, set()))
            allowed.update(DEFAULT_SEARCHABLE.get(object_type, []))
            allowed.update({"id", "createdAt", "updatedAt", "hs_object_id"})
            if prop not in allowed:
                raise HubSpotError(
                    f"Property '{prop}' does not exist",
                    code="PROPERTY_DOESNT_EXIST",
                    property_name="propertyName",
                )
        if op in ("EQ", "NEQ", "LT", "LTE", "GT", "GTE",
                  "CONTAINS_TOKEN", "NOT_CONTAINS_TOKEN"):
            if "value" not in f or f.get("value") is None:
                raise HubSpotError(f"{op} requires a value")
        if op == "BETWEEN" and ("value" not in f or "highValue" not in f):
            raise HubSpotError("BETWEEN requires value and highValue")
        if op in ("IN", "NOT_IN") and not isinstance(f.get("values"), list):
            raise HubSpotError(f"{op} requires a values list")

    def _match_filter(self, f: dict, record: Record, object_type: str) -> bool:
        prop = f.get("propertyName")
        op = f.get("operator")
        if not isinstance(prop, str):
            return False
        if prop.startswith("associations."):
            target = self._assoc_pseudo_target(prop)
            if target is None or op != "EQ":
                return False
            value = f.get("value")
            if value is None:
                return False
            return self._has_association(record, object_type, target, str(value))
        if op == "HAS_PROPERTY":
            return prop in record.properties and record.properties[prop] != ""
        if op == "NOT_HAS_PROPERTY":
            return prop not in record.properties or record.properties[prop] == ""
        value = f.get("value")
        stored = record.properties.get(prop, "")
        phone = prop in PHONE_PROPS
        if op == "EQ":
            return self._value_eq(stored, value, phone)
        if op == "NEQ":
            return not self._value_eq(stored, value, phone)
        if op == "LT":
            return self._compare(stored, value) < 0
        if op == "LTE":
            return self._compare(stored, value) <= 0
        if op == "GT":
            return self._compare(stored, value) > 0
        if op == "GTE":
            return self._compare(stored, value) >= 0
        if op == "BETWEEN":
            return self._compare(stored, value) >= 0 and self._compare(stored, f.get("highValue")) <= 0
        if op == "IN":
            return any(self._value_eq(stored, v, phone) for v in (f.get("values") or []))
        if op == "NOT_IN":
            return not any(self._value_eq(stored, v, phone) for v in (f.get("values") or []))
        if op == "CONTAINS_TOKEN":
            return self._contains_token(stored, value)
        if op == "NOT_CONTAINS_TOKEN":
            return not self._contains_token(stored, value)
        return False

    def _search_records(self, object_type: str, query: Optional[str] = None,
                        filter_groups=None, properties=None, sorts=None,
                        limit: Optional[int] = 10, after: Optional[str] = None) -> dict:
        if limit is None:
            limit = 10
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 200:
            raise HubSpotError("limit must be an integer between 1 and 200")
        if after is not None and (not isinstance(after, str) or not after.isdigit()):
            raise HubSpotError("after must be a paging token string")
        if query is not None:
            if not isinstance(query, str):
                raise HubSpotError("query must be a string")
            if len(query) > 3000:
                raise HubSpotError("query must be 3000 characters or fewer")
        if filter_groups is not None:
            if not isinstance(filter_groups, list):
                raise HubSpotError("filter_groups must be a list")
            if len(filter_groups) > 5:
                raise HubSpotError("Too many filter groups: maximum is 5")
            total_filters = 0
            for group in filter_groups:
                if not isinstance(group, dict) or not isinstance(group.get("filters"), list):
                    raise HubSpotError("Each filter group must be an object with a filters list")
                if len(group["filters"]) > 6:
                    raise HubSpotError("Too many filters in a group: maximum is 6")
                total_filters += len(group["filters"])
                for f in group["filters"]:
                    self._validate_filter(object_type, f)
            if total_filters > 18:
                raise HubSpotError("Too many filters total: maximum is 18")
        if properties is not None:
            if not isinstance(properties, list) or not all(isinstance(p, str) for p in properties):
                raise HubSpotError("properties must be a list of property names")
        if sorts is not None:
            if not isinstance(sorts, list):
                raise HubSpotError("sorts must be a list")
            allowed_sort = set(OBJECT_PROPS.get(object_type, set()))
            allowed_sort.update(DEFAULT_SEARCHABLE.get(object_type, []))
            allowed_sort.update({"id", "createdAt", "updatedAt", "hs_object_id"})
            for s in sorts:
                if not isinstance(s, dict) or not isinstance(s.get("property_name"), str):
                    raise HubSpotError("Each sort must be an object with property_name")
                direction = s.get("direction", "ASCENDING")
                if direction not in ("ASCENDING", "DESCENDING"):
                    raise HubSpotError("Sort direction must be ASCENDING or DESCENDING")
                if s["property_name"] not in allowed_sort:
                    raise HubSpotError(
                        f"Property '{s['property_name']}' does not exist",
                        code="PROPERTY_DOESNT_EXIST",
                        property_name="property_name",
                    )

        records = [r for r in self._store(object_type).values() if not r.archived]

        if query:
            q = query.lower()
            searchable = DEFAULT_SEARCHABLE[object_type]
            records = [
                r for r in records
                if any(q in (r.properties.get(p) or "").lower()
                       for p in searchable if r.properties.get(p))
            ]

        if filter_groups:
            def group_match(group: dict, record: Record) -> bool:
                return all(self._match_filter(f, record, object_type) for f in group["filters"])
            records = [r for r in records if any(group_match(g, r) for g in filter_groups)]

        if sorts:
            for s in reversed(sorts):
                prop = s["property_name"]
                reverse = s.get("direction", "ASCENDING") == "DESCENDING"
                records.sort(key=lambda r, p=prop: self._sort_key(r.properties.get(p, "")), reverse=reverse)
        else:
            records.sort(key=lambda r: (int(r.id) if r.id.isdigit() else r.id))

        offset = int(after) if after else 0
        page = records[offset:offset + limit]
        result: dict = {
            "total": len(records),
            "results": [self._search_envelope(r, object_type, properties) for r in page],
        }
        if offset + limit < len(records):
            result["paging"] = {"next": {"after": str(offset + limit)}}
        return result

    def _sort_key(self, value: str):
        num = self._to_number(value)
        if num is not None:
            return (0, num, value)
        return (1, value.lower())

    def _search_tool(self, object_type: str, query, filter_groups, properties,
                     sorts, limit, after) -> dict:
        try:
            return self._search_records(
                object_type, query=query, filter_groups=filter_groups,
                properties=properties, sorts=sorts, limit=limit, after=after,
            )
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    # -- owners --------------------------------------------------------------

    @tool
    def owners_get(self, archived: bool = False, limit: int = 100,
                   after: Optional[str] = None) -> dict:
        """List CRM owners, optionally including archived ones.

        Args:
            archived: Whether to include archived owners.
            limit: Maximum number of owners to return (1-100).
            after: Paging token from a previous paging.next.after.

        Returns:
            Dictionary with a results list of owner records and optional paging.
        """
        try:
            if not isinstance(archived, bool):
                raise HubSpotError("archived must be a boolean")
            if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
                raise HubSpotError("limit must be an integer between 1 and 100")
            if after is not None and (not isinstance(after, str) or not after.isdigit()):
                raise HubSpotError("after must be a paging token string")
            owners = [o for o in self.config.owners if o.archived == archived]
            owners.sort(key=lambda o: (int(o.id) if o.id.isdigit() else o.id))
            offset = int(after) if after else 0
            page = owners[offset:offset + limit]
            result: dict = {"results": [o.model_dump() for o in page]}
            if offset + limit < len(owners):
                result["paging"] = {"next": {"after": str(offset + limit)}}
            return result
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    # -- companies -----------------------------------------------------------

    @tool
    def company_search(self, query: Optional[str] = None, filter_groups: Optional[list] = None,
                       properties: Optional[list] = None, sorts: Optional[list] = None,
                       limit: int = 10, after: Optional[str] = None) -> dict:
        """Search companies with the shared search block.

        Args:
            query: Free-text query over website, phone, name and domain.
            filter_groups: Filter groups with filters on property_name, operator, value, high_value, values.
            properties: Extra property names to include in each returned record.
            sorts: Sort objects {property_name, direction}.
            limit: Maximum results (1-200, default 10).
            after: Paging token from paging.next.after.

        Returns:
            Search response with total, results, and optional paging.
        """
        return self._search_tool("companies", query, filter_groups, properties, sorts, limit, after)

    @tool
    def company_create(self, properties: Optional[dict] = None,
                       associations: Optional[list] = None) -> dict:
        """Create a company, requiring at least one of name or domain.

        Args:
            properties: Company property map (name, domain, phone, city, state, industry, lifecyclestage, hubspot_owner_id).
            associations: Optional association array {to:{id}, types:[{associationCategory, associationTypeId}]}.

        Returns:
            The created company record.
        """
        try:
            cleaned = self._validate_create_props("companies", properties)
            self._check_required("companies", cleaned)
            record = self._create_record("companies", cleaned, associations)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def company_update(self, record_id: Optional[str] = None,
                       properties: Optional[dict] = None) -> dict:
        """Update an existing company by merging supplied properties.

        Args:
            record_id: Company id from create/search/get result.
            properties: Company property map to patch; unknown properties are rejected.

        Returns:
            The updated company record.
        """
        try:
            if record_id is None:
                raise HubSpotError("record_id is required")
            cleaned = self._validate_update_props("companies", properties)
            record = self._update_record("companies", str(record_id), cleaned)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    # -- contacts ------------------------------------------------------------

    @tool
    def contact_search(self, query: Optional[str] = None, filter_groups: Optional[list] = None,
                       properties: Optional[list] = None, sorts: Optional[list] = None,
                       limit: int = 10, after: Optional[str] = None) -> dict:
        """Search contacts with the shared search block.

        Args:
            query: Free-text query over firstname, lastname, email, phone, mobilephone and company.
            filter_groups: Filter groups with filters on property_name, operator, value, high_value, values.
            properties: Extra property names to include in each returned record.
            sorts: Sort objects {property_name, direction}.
            limit: Maximum results (1-200, default 10).
            after: Paging token from paging.next.after.

        Returns:
            Search response with total, results, and optional paging.
        """
        return self._search_tool("contacts", query, filter_groups, properties, sorts, limit, after)

    @tool
    def contact_create(self, properties: Optional[dict] = None,
                       associations: Optional[list] = None) -> dict:
        """Create a contact; email is the primary unique identifier.

        Args:
            properties: Contact property map (email, firstname, lastname, phone, jobtitle, company, lifecyclestage, hubspot_owner_id).
            associations: Optional association array, e.g., contact-to-company type 279.

        Returns:
            The created contact record.
        """
        try:
            cleaned = self._validate_create_props("contacts", properties)
            email = cleaned.get("email", "")
            if email:
                for c in self.config.contacts.values():
                    if c.properties.get("email") == email:
                        raise HubSpotError(
                            "Contact with this email already exists",
                            category="CONFLICT",
                            code="DUPLICATE_EMAIL",
                            property_name="email",
                        )
            record = self._create_record("contacts", cleaned, associations)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def contact_get(self, record_id: Optional[str] = None,
                    id_property: Optional[str] = None,
                    properties: Optional[list] = None,
                    associations: Optional[list] = None) -> dict:
        """Read a contact by id, or by email when id_property is 'email'.

        Args:
            record_id: Contact id, or email address when id_property is set to email.
            id_property: Optional idProperty name; use 'email' to look up by primary email.
            properties: Property names to include in the returned record.
            associations: Object types whose associations should be returned.

        Returns:
            The contact record envelope.
        """
        try:
            if record_id is None:
                raise HubSpotError("record_id is required")
            record_id = str(record_id)
            contact = None
            if id_property == "email":
                for c in self.config.contacts.values():
                    if c.properties.get("email") == record_id:
                        contact = c
                        break
            elif id_property is None:
                contact = self.config.contacts.get(record_id)
            else:
                raise HubSpotError("id_property must be 'email'")
            if contact is None:
                raise HubSpotError("Object not found", category="OBJECT_NOT_FOUND", code="OBJECT_NOT_FOUND")
            return self._full_envelope(contact, "contacts", properties, associations)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def contact_update(self, record_id: Optional[str] = None,
                       properties: Optional[dict] = None) -> dict:
        """Update an existing contact by merging supplied properties.

        Args:
            record_id: Contact id from create/search/get result.
            properties: Contact property map to patch; unknown properties are rejected.

        Returns:
            The updated contact record.
        """
        try:
            if record_id is None:
                raise HubSpotError("record_id is required")
            cleaned = self._validate_update_props("contacts", properties)
            record = self._update_record("contacts", str(record_id), cleaned)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    # -- calls ---------------------------------------------------------------

    @tool
    def call_create(self, properties: Optional[dict] = None,
                    associations: Optional[list] = None) -> dict:
        """Log a phone call engagement with status, duration, direction, disposition and recording URL.

        Args:
            properties: Call property map including hs_timestamp, hs_call_title, hs_call_*, hubspot_owner_id.
            associations: Optional association array, e.g., call-to-contact type 194.

        Returns:
            The created call record.
        """
        try:
            cleaned = self._validate_create_props("calls", properties)
            self._check_required("calls", cleaned)
            record = self._create_record("calls", cleaned, associations)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def call_update(self, record_id: Optional[str] = None,
                    properties: Optional[dict] = None) -> dict:
        """Update a call's status, duration, disposition, or voicemail flag.

        Args:
            record_id: Call id from call_create or call_search result.
            properties: Call property map to patch.

        Returns:
            The updated call record.
        """
        try:
            if record_id is None:
                raise HubSpotError("record_id is required")
            cleaned = self._validate_update_props("calls", properties)
            record = self._update_record("calls", str(record_id), cleaned)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def call_search(self, query: Optional[str] = None, filter_groups: Optional[list] = None,
                    properties: Optional[list] = None, sorts: Optional[list] = None,
                    limit: int = 10, after: Optional[str] = None) -> dict:
        """Search call logs, including by the associations.contact pseudo-property.

        Args:
            query: Free-text query over hs_call_title and hs_body_preview.
            filter_groups: Filter groups; use associations.contact EQ <contact_id> to find a contact's calls.
            properties: Extra property names to include in each returned record.
            sorts: Sort objects {property_name, direction}.
            limit: Maximum results (1-200, default 10).
            after: Paging token from paging.next.after.

        Returns:
            Search response with total, results, and optional paging.
        """
        return self._search_tool("calls", query, filter_groups, properties, sorts, limit, after)

    # -- emails --------------------------------------------------------------

    @tool
    def email_create(self, properties: Optional[dict] = None,
                     associations: Optional[list] = None) -> dict:
        """Send and track an email, or log an incoming reply as INCOMING_EMAIL.

        Args:
            properties: Email property map including hs_timestamp, hs_email_direction, hs_email_status, hs_email_subject, hs_email_text, hs_email_headers, hubspot_owner_id.
            associations: Optional association array, e.g., email-to-contact type 198.

        Returns:
            The created email record.
        """
        try:
            cleaned = self._validate_create_props("emails", properties)
            self._check_required("emails", cleaned)
            self._derive_email_fields(cleaned)
            record = self._create_record("emails", cleaned, associations)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def email_update(self, record_id: Optional[str] = None,
                     properties: Optional[dict] = None) -> dict:
        """Advance email message tracking status or update writable email fields.

        Args:
            record_id: Email id from email_create or email_search result.
            properties: Email property map to patch, typically hs_email_status.

        Returns:
            The updated email record.
        """
        try:
            if record_id is None:
                raise HubSpotError("record_id is required")
            cleaned = self._validate_update_props("emails", properties)
            record = self._update_record("emails", str(record_id), cleaned)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def email_search(self, query: Optional[str] = None, filter_groups: Optional[list] = None,
                     properties: Optional[list] = None, sorts: Optional[list] = None,
                     limit: int = 10, after: Optional[str] = None) -> dict:
        """Track email messages by subject, status, or direction.

        Args:
            query: Free-text query over hs_email_subject.
            filter_groups: Filter groups with filters on property_name, operator, value, high_value, values.
            properties: Extra property names to include in each returned record.
            sorts: Sort objects {property_name, direction}.
            limit: Maximum results (1-200, default 10).
            after: Paging token from paging.next.after.

        Returns:
            Search response with total, results, and optional paging.
        """
        return self._search_tool("emails", query, filter_groups, properties, sorts, limit, after)

    # -- tasks ---------------------------------------------------------------

    @tool
    def task_create(self, properties: Optional[dict] = None,
                    associations: Optional[list] = None) -> dict:
        """Create a follow-up task with a due date and optional earlier reminder.

        Args:
            properties: Task property map including hs_timestamp, hs_task_subject, hs_task_body, hs_task_status, hs_task_priority, hs_task_type, hs_task_reminders, hubspot_owner_id.
            associations: Optional association array, e.g., task-to-contact type 204.

        Returns:
            The created task record.
        """
        try:
            cleaned = self._validate_create_props("tasks", properties)
            self._check_required("tasks", cleaned)
            self._validate_task_reminder(cleaned)
            record = self._create_record("tasks", cleaned, associations)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def task_update(self, record_id: Optional[str] = None,
                    properties: Optional[dict] = None) -> dict:
        """Complete or adjust a follow-up task, its due date, or its reminder.

        Args:
            record_id: Task id from task_create or task_search result.
            properties: Task property map to patch.

        Returns:
            The updated task record.
        """
        try:
            if record_id is None:
                raise HubSpotError("record_id is required")
            cleaned = self._validate_update_props("tasks", properties)
            record_id = str(record_id)
            store = self._store("tasks")
            if record_id not in store:
                raise HubSpotError("Object not found", category="OBJECT_NOT_FOUND", code="OBJECT_NOT_FOUND")
            prospective = dict(store[record_id].properties)
            for k, v in cleaned.items():
                prospective[k] = v
            self._validate_task_reminder(prospective)
            record = self._update_record("tasks", record_id, cleaned)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def task_search(self, query: Optional[str] = None, filter_groups: Optional[list] = None,
                    properties: Optional[list] = None, sorts: Optional[list] = None,
                    limit: int = 10, after: Optional[str] = None) -> dict:
        """List follow-up tasks by status, due date, or subject.

        Args:
            query: Free-text query over hs_task_body and hs_task_subject.
            filter_groups: Filter groups with filters on property_name, operator, value, high_value, values.
            properties: Extra property names to include in each returned record.
            sorts: Sort objects {property_name, direction}.
            limit: Maximum results (1-200, default 10).
            after: Paging token from paging.next.after.

        Returns:
            Search response with total, results, and optional paging.
        """
        return self._search_tool("tasks", query, filter_groups, properties, sorts, limit, after)

    # -- meetings ------------------------------------------------------------

    @tool
    def meeting_create(self, properties: Optional[dict] = None,
                       associations: Optional[list] = None) -> dict:
        """Schedule a walkthrough meeting before the Friday deadline.

        hs_meeting_start_time and hs_meeting_end_time are required, and the
        end time must be after the start time and strictly before the scenario
        deadline 2026-07-17T17:00:00Z.

        Args:
            properties: Meeting property map including hs_timestamp, hs_meeting_title, hs_meeting_body, hs_meeting_start_time, hs_meeting_end_time, hs_meeting_location, hs_meeting_outcome, hs_internal_meeting_notes, hubspot_owner_id.
            associations: Optional association array, e.g., meeting-to-contact type 200.

        Returns:
            The created meeting record.
        """
        try:
            cleaned = self._validate_create_props("meetings", properties)
            if "hs_timestamp" not in cleaned and "hs_meeting_start_time" in cleaned:
                cleaned["hs_timestamp"] = cleaned["hs_meeting_start_time"]
            self._check_required("meetings", cleaned)
            self._validate_meeting_times(cleaned)
            record = self._create_record("meetings", cleaned, associations)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def meeting_update(self, record_id: Optional[str] = None,
                       properties: Optional[dict] = None) -> dict:
        """Reschedule a meeting or update its outcome, location, and times.

        The resulting hs_meeting_end_time must stay after hs_meeting_start_time
        and strictly before the scenario deadline.

        Args:
            record_id: Meeting id from meeting_create or meeting_search result.
            properties: Meeting property map to patch.

        Returns:
            The updated meeting record.
        """
        try:
            if record_id is None:
                raise HubSpotError("record_id is required")
            cleaned = self._validate_update_props("meetings", properties)
            record_id = str(record_id)
            store = self._store("meetings")
            if record_id not in store:
                raise HubSpotError("Object not found", category="OBJECT_NOT_FOUND", code="OBJECT_NOT_FOUND")
            prospective = dict(store[record_id].properties)
            for k, v in cleaned.items():
                prospective[k] = v
            self._validate_meeting_times(prospective)
            record = self._update_record("meetings", record_id, cleaned)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def meeting_search(self, query: Optional[str] = None, filter_groups: Optional[list] = None,
                       properties: Optional[list] = None, sorts: Optional[list] = None,
                       limit: int = 10, after: Optional[str] = None) -> dict:
        """Verify walkthrough meetings on the calendar by title, time, or outcome.

        Args:
            query: Free-text query over hs_meeting_title and hs_meeting_body.
            filter_groups: Filter groups with filters on property_name, operator, value, high_value, values.
            properties: Extra property names to include in each returned record.
            sorts: Sort objects {property_name, direction}.
            limit: Maximum results (1-200, default 10).
            after: Paging token from paging.next.after.

        Returns:
            Search response with total, results, and optional paging.
        """
        return self._search_tool("meetings", query, filter_groups, properties, sorts, limit, after)

    # -- notes ---------------------------------------------------------------

    @tool
    def note_create(self, properties: Optional[dict] = None,
                    associations: Optional[list] = None) -> dict:
        """Log a free-form timeline note on a contact or company.

        Args:
            properties: Note property map including hs_timestamp, hs_note_body, hubspot_owner_id.
            associations: Optional association array, e.g., note-to-contact type 202.

        Returns:
            The created note record.
        """
        try:
            cleaned = self._validate_create_props("notes", properties)
            self._check_required("notes", cleaned)
            record = self._create_record("notes", cleaned, associations)
            return self._full_envelope(record)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def note_search(self, query: Optional[str] = None, filter_groups: Optional[list] = None,
                    properties: Optional[list] = None, sorts: Optional[list] = None,
                    limit: int = 10, after: Optional[str] = None) -> dict:
        """Read timeline notes by body text or date.

        Args:
            query: Free-text query over hs_note_body.
            filter_groups: Filter groups with filters on property_name, operator, value, high_value, values.
            properties: Extra property names to include in each returned record.
            sorts: Sort objects {property_name, direction}.
            limit: Maximum results (1-200, default 10).
            after: Paging token from paging.next.after.

        Returns:
            Search response with total, results, and optional paging.
        """
        return self._search_tool("notes", query, filter_groups, properties, sorts, limit, after)

    # -- generic object operations -------------------------------------------

    @tool
    def object_get(self, object: Optional[str] = None, record_id: Optional[str] = None,
                   properties: Optional[list] = None,
                   associations: Optional[list] = None) -> dict:
        """Read any single CRM record by id.

        Args:
            object: Plural object name or object type ID (contacts, companies, calls, emails, meetings, notes, tasks).
            record_id: Record id from a create/search/get result.
            properties: Property names to include in the returned record.
            associations: Object types whose associations should be returned.

        Returns:
            The record envelope.
        """
        try:
            object_type = self._resolve_object(object)
            if object_type is None:
                raise HubSpotError("Invalid object type", code="OBJECT_NOT_FOUND")
            if record_id is None:
                raise HubSpotError("record_id is required")
            record_id = str(record_id)
            record = self._store(object_type).get(record_id)
            if record is None:
                raise HubSpotError("Object not found", category="OBJECT_NOT_FOUND", code="OBJECT_NOT_FOUND")
            return self._full_envelope(record, object_type, properties, associations)
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def object_delete(self, object: Optional[str] = None,
                      record_id: Optional[str] = None) -> dict:
        """Soft-delete a record, or permanently delete an email.

        Args:
            object: Plural object name or object type ID.
            record_id: Record id to delete.

        Returns:
            Dictionary with status 204 on success.
        """
        try:
            object_type = self._resolve_object(object)
            if object_type is None:
                raise HubSpotError("Invalid object type")
            if record_id is None:
                raise HubSpotError("record_id is required")
            record_id = str(record_id)
            store = self._store(object_type)
            if record_id not in store:
                raise HubSpotError("Object not found", category="OBJECT_NOT_FOUND", code="OBJECT_NOT_FOUND")
            if object_type == "emails":
                del store[record_id]
            else:
                record = store[record_id]
                record.archived = True
                record.updatedAt = self.config.current_time
                props = dict(record.properties)
                props["hs_lastmodifieddate"] = self.config.current_time
                record.properties = props
            return {"status": 204}
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def association_create(self, object: Optional[str] = None, record_id: Optional[str] = None,
                           to_object: Optional[str] = None, to_record_id: Optional[str] = None,
                           association_type_id: Optional[int] = None) -> dict:
        """Attach a record to another record through a directional association.

        Args:
            object: From object type name or ID.
            record_id: From record id.
            to_object: To object type name or ID.
            to_record_id: To record id.
            association_type_id: HUBSPOT_DEFINED directional type ID.

        Returns:
            Empty dictionary on success.
        """
        try:
            from_type = self._resolve_object(object)
            to_type = self._resolve_object(to_object)
            if from_type is None or to_type is None:
                raise HubSpotError("Invalid object type")
            if record_id is None or to_record_id is None:
                raise HubSpotError("record_id and to_record_id are required")
            if not isinstance(association_type_id, int) or isinstance(association_type_id, bool):
                raise HubSpotError("association_type_id must be an integer", property_name="associationTypeId")
            self._add_association(from_type, str(record_id), to_type, str(to_record_id), association_type_id)
            return {}
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)

    @tool
    def association_remove(self, object: Optional[str] = None, record_id: Optional[str] = None,
                           to_object: Optional[str] = None, to_record_id: Optional[str] = None,
                           association_type_id: Optional[int] = None) -> dict:
        """Detach a specific directional association between two records.

        Args:
            object: From object type name or ID.
            record_id: From record id.
            to_object: To object type name or ID.
            to_record_id: To record id.
            association_type_id: HUBSPOT_DEFINED directional type ID to remove.

        Returns:
            Empty dictionary on success.
        """
        try:
            from_type = self._resolve_object(object)
            to_type = self._resolve_object(to_object)
            if from_type is None or to_type is None:
                raise HubSpotError("Invalid object type")
            if record_id is None or to_record_id is None:
                raise HubSpotError("record_id and to_record_id are required")
            if not isinstance(association_type_id, int) or isinstance(association_type_id, bool):
                raise HubSpotError("association_type_id must be an integer", property_name="associationTypeId")
            self._remove_association(from_type, str(record_id), to_type, str(to_record_id), association_type_id)
            return {}
        except HubSpotError as e:
            return self._err(e.message, e.category, e.code, e.property_name)


TOOL_CLASS = HubSpotCrmOutreach
