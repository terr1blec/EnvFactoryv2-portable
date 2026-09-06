"""CareFirst Home Health HubSpot CRM workspace.

Reproduces the HubSpot CRM API v3 (contacts, companies, deals, tasks, notes,
calls, pipelines, properties) over the CareFirst Home Health agency workspace.
The agent (a home-care aide) follows up with scheduling coordinator Dana Reyes
about shifting client visits around the SCC NAA 100 evening class and about the
agency's tuition-support program.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Deterministic timestamp helpers (seeded environment time; no wall clock)
# ---------------------------------------------------------------------------


def _to_millis(value) -> Optional[str]:
    """Convert an ISO-8601 string or a millis-since-epoch string to millis."""
    if value is None:
        return None
    s = str(value).strip()
    if re.fullmatch(r"\d+", s):
        return s
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return str(int(dt.timestamp() * 1000))


def _utc_iso_from_millis(millis: str) -> str:
    """Render a millis string as an ISO-8601 UTC timestamp with .000Z."""
    dt = datetime.fromtimestamp(int(millis) / 1000.0, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _et_iso_from_millis(millis: str) -> str:
    """Render a millis string as an America/New_York (UTC-5) ISO timestamp."""
    dt = datetime.fromtimestamp(int(millis) / 1000.0, tz=timezone.utc) - timedelta(hours=5)
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + "-05:00"


def _et_parts(millis: str):
    """Return (weekday abbrev, month, day) in America/New_York for a millis string."""
    dt = datetime.fromtimestamp(int(millis) / 1000.0, tz=timezone.utc) - timedelta(hours=5)
    return dt.strftime("%a"), dt.month, dt.day


# ---------------------------------------------------------------------------
# HubSpot error envelopes
# ---------------------------------------------------------------------------


def _missing_auth_error() -> dict:
    return {
        "status": "error",
        "message": "The API key or access token provided is invalid.",
        "correlationId": "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d",
        "category": "MISSING_AUTHENTICATION",
    }


def _object_not_found_error() -> dict:
    return {
        "status": "error",
        "message": "resource not found",
        "correlationId": "0f3d5a1b-7c9e-4b2a-9d4f-8e7c6b5a4d3e",
        "category": "OBJECT_NOT_FOUND",
    }


def _validation_error(message: str, name=None, subcategory=None, error_message=None) -> dict:
    return {
        "status": "error",
        "message": message,
        "correlationId": "6b39c2e0-9a11-4f2c-b2d3-0e1f2a3b4c5d",
        "category": "VALIDATION_ERROR",
        "errors": [
            {
                "message": error_message if error_message is not None else message,
                "in": "properties",
                "name": name,
                "subCategory": subcategory,
            }
        ],
    }


WEEKDAY_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri"]

# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Contact(BaseModel):
    """A person at the agency (HubSpot standard object contacts)."""

    id: str = Field(..., description="HubSpot contact id, e.g. '901'")
    properties: Dict[str, str] = Field(default_factory=dict, description="String-valued contact properties")
    createdAt: str = Field(..., description="ISO-8601 UTC creation timestamp")
    updatedAt: str = Field(..., description="ISO-8601 UTC last-modified timestamp")
    archived: bool = Field(default=False, description="Read-only archive flag")


class Company(BaseModel):
    """The agency itself (HubSpot standard object companies)."""

    id: str = Field(..., description="HubSpot company id, e.g. '734512'")
    properties: Dict[str, str] = Field(default_factory=dict, description="String-valued company properties")
    createdAt: str = Field(..., description="ISO-8601 UTC creation timestamp")
    updatedAt: str = Field(..., description="ISO-8601 UTC last-modified timestamp")
    archived: bool = Field(default=False, description="Read-only archive flag")


class DealAssociations(BaseModel):
    """Associations summary attached to a deal."""

    contact_ids: List[str] = Field(default_factory=list, description="Associated contact ids")
    company_ids: List[str] = Field(default_factory=list, description="Associated company ids")


class Deal(BaseModel):
    """A shift-change or tuition-support request (HubSpot standard object deals)."""

    id: str = Field(..., description="HubSpot deal id, e.g. '1523001'")
    properties: Dict[str, str] = Field(default_factory=dict, description="String-valued deal properties")
    createdAt: str = Field(..., description="ISO-8601 UTC creation timestamp")
    updatedAt: str = Field(..., description="ISO-8601 UTC last-modified timestamp")
    archived: bool = Field(default=False, description="Read-only archive flag")
    associations: DealAssociations = Field(default_factory=DealAssociations, description="Deal associations summary")


class Task(BaseModel):
    """A follow-up reminder (HubSpot engagement object tasks)."""

    id: str = Field(..., description="HubSpot task id, e.g. 't-2001'")
    properties: Dict[str, str] = Field(default_factory=dict, description="String-valued task properties")
    createdAt: str = Field(..., description="ISO-8601 UTC creation timestamp")
    updatedAt: str = Field(..., description="ISO-8601 UTC last-modified timestamp")
    archived: bool = Field(default=False, description="Read-only archive flag")


class Note(BaseModel):
    """A written conversation history entry (HubSpot engagement object notes)."""

    id: str = Field(..., description="HubSpot note id, e.g. 'n-601'")
    properties: Dict[str, str] = Field(default_factory=dict, description="String-valued note properties")
    createdAt: str = Field(..., description="ISO-8601 UTC creation timestamp")
    updatedAt: str = Field(..., description="ISO-8601 UTC last-modified timestamp")
    archived: bool = Field(default=False, description="Read-only archive flag")


class Call(BaseModel):
    """A logged call with the agency (HubSpot engagement object calls)."""

    id: str = Field(..., description="HubSpot call id, e.g. 'c-501'")
    properties: Dict[str, str] = Field(default_factory=dict, description="String-valued call properties")
    createdAt: str = Field(..., description="ISO-8601 UTC creation timestamp")
    updatedAt: str = Field(..., description="ISO-8601 UTC last-modified timestamp")
    archived: bool = Field(default=False, description="Read-only archive flag")


class NoteAssociations(BaseModel):
    """Associations attached to a note (not serialized in note outputs)."""

    deal_ids: List[str] = Field(default_factory=list, description="Associated deal ids")
    contact_ids: List[str] = Field(default_factory=list, description="Associated contact ids")


class CallAssociations(BaseModel):
    """Associations attached to a call (not serialized in call outputs)."""

    deal_ids: List[str] = Field(default_factory=list, description="Associated deal ids")
    contact_ids: List[str] = Field(default_factory=list, description="Associated contact ids")


class Stage(BaseModel):
    """A stage inside a deal pipeline."""

    id: str = Field(..., description="Stage id")
    label: str = Field(..., description="Stage label")
    displayOrder: int = Field(..., ge=0, description="Stage ordering")
    isClosed: bool = Field(default=False, description="Whether the stage is closed")
    probability: float = Field(default=0.0, ge=0.0, le=1.0, description="Win probability")


class Pipeline(BaseModel):
    """A deal pipeline and its stages (seeded read-only reference)."""

    id: str = Field(..., description="Pipeline id: pipeline_shift or pipeline_tuition")
    label: str = Field(..., description="Pipeline label")
    displayOrder: int = Field(..., ge=0, description="Pipeline ordering")
    stages: List[Stage] = Field(..., description="Stages in the pipeline")
    createdAt: str = Field(..., description="ISO-8601 UTC creation timestamp")
    updatedAt: str = Field(..., description="ISO-8601 UTC last-modified timestamp")
    archived: bool = Field(default=False, description="Read-only archive flag")


class PropertyOption(BaseModel):
    """An allowed option value for an enumeration property."""

    label: str = Field(..., description="Option display label")
    value: str = Field(..., description="Option value")


class PropertyDefinition(BaseModel):
    """Deal property metadata consumed by create_deal/update_deal validation."""

    name: str = Field(..., description="Property name")
    label: str = Field(..., description="Human-readable label")
    type: str = Field(..., description="HubSpot property type")
    fieldType: str = Field(..., description="HubSpot field type")
    groupName: str = Field(..., description="Property group name")
    options: List[PropertyOption] = Field(default_factory=list, description="Allowed option values")
    isCustom: bool = Field(default=True, description="Whether this is a custom property")


class ClientVisit(BaseModel):
    """The caregiver's current weekly client-visit schedule (immutable reference)."""

    visit_id: str = Field(..., description="Seeded visit id, e.g. v-01")
    client_name: str = Field(..., description="Client full name")
    address: str = Field(..., description="Client address")
    city: str = Field(..., description="Client city")
    service_type: str = Field(..., description="personal_care, homemaker, or companionship")
    day_of_week: str = Field(..., description="Mon, Tue, Wed, Thu, or Fri")
    start_time: str = Field(..., pattern=r"^\d{2}:\d{2}$", description="24-hour HH:MM start")
    end_time: str = Field(..., pattern=r"^\d{2}:\d{2}$", description="24-hour HH:MM end")
    weekly_hours: float = Field(..., ge=0, description="Scheduled weekly hours")
    notes: Optional[str] = Field(default=None, description="Free-text notes")


class ClassOffer(BaseModel):
    """The SCC NAA 100 evening class catalog entry (immutable reference)."""

    class_id: str = Field(..., description="Class id")
    course_code: str = Field(..., description="Course code, e.g. NAA 100")
    course_title: str = Field(..., description="Course title")
    provider: str = Field(..., description="Provider name")
    campus: str = Field(..., description="Campus location")
    session_label: str = Field(..., description="Session label")
    start_date: str = Field(..., description="Session start date YYYY-MM-DD")
    end_date: str = Field(..., description="Session end date YYYY-MM-DD")
    meeting_days: str = Field(..., description="Meeting days, e.g. Mon-Thu")
    meeting_start_time: str = Field(..., pattern=r"^\d{2}:\d{2}$", description="24-hour HH:MM meeting start")
    meeting_end_time: str = Field(..., pattern=r"^\d{2}:\d{2}$", description="24-hour HH:MM meeting end")
    total_hours: int = Field(..., ge=0, description="Total course hours")
    theory_hours: int = Field(..., ge=0, description="Theory hours")
    clinical_hours: int = Field(..., ge=0, description="Clinical hours")
    tuition_min: int = Field(..., ge=0, description="Minimum tuition in USD")
    tuition_max: int = Field(..., ge=0, description="Maximum tuition in USD")
    exam_fee_full: int = Field(..., ge=0, description="Full SRNA exam fee in USD")
    exam_fee_written: int = Field(..., ge=0, description="Written exam fee in USD")
    exam_fee_oral_written: int = Field(..., ge=0, description="Oral-written exam fee in USD")
    textbook_required: bool = Field(default=True, description="Whether a textbook is required")
    registration_deadline: str = Field(..., description="Registration deadline YYYY-MM-DD")
    prerequisites: List[str] = Field(default_factory=list, description="Eligibility requirements")
    contact_name: str = Field(..., description="Program contact name")
    contact_phone: str = Field(..., description="Program contact phone")
    contact_email: str = Field(..., description="Program contact email")
    source: str = Field(..., description="Provenance note")


class TuitionSupportPolicy(BaseModel):
    """The CareFirst Tuition Support Policy (immutable reference)."""

    policy_id: str = Field(..., description="Policy id")
    agency: str = Field(..., description="Agency name")
    program_name: str = Field(..., description="Program name")
    summary: str = Field(..., description="Policy summary")
    covered_expenses: List[str] = Field(default_factory=list, description="Covered expenses")
    max_reimbursement: int = Field(..., ge=0, description="Maximum reimbursement in USD")
    pre_approval_required: bool = Field(default=True, description="Whether pre-approval is required")
    reimbursement_conditions: List[str] = Field(default_factory=list, description="Reimbursement conditions")
    how_to_apply: str = Field(..., description="How to apply")
    contact: str = Field(..., description="Policy contact")
    source: str = Field(..., description="Provenance note")


# ---------------------------------------------------------------------------
# Seed data builders
# ---------------------------------------------------------------------------

PIPELINE_SHIFT_STAGES = [
    Stage(id="stage_shift_requested", label="Requested", displayOrder=0, isClosed=False, probability=0.5),
    Stage(id="stage_shift_in_review", label="In Review", displayOrder=1, isClosed=False, probability=0.7),
    Stage(id="stage_shift_approved", label="Approved", displayOrder=2, isClosed=False, probability=0.9),
    Stage(id="stage_shift_scheduled", label="Scheduled", displayOrder=3, isClosed=True, probability=1.0),
    Stage(id="stage_shift_denied", label="Denied", displayOrder=4, isClosed=True, probability=0.0),
]

PIPELINE_TUITION_STAGES = [
    Stage(id="stage_tuition_not_requested", label="Not Requested", displayOrder=0, isClosed=False, probability=0.5),
    Stage(id="stage_tuition_requested", label="Requested", displayOrder=1, isClosed=False, probability=0.6),
    Stage(id="stage_tuition_in_review", label="In Review", displayOrder=2, isClosed=False, probability=0.8),
    Stage(id="stage_tuition_approved", label="Approved", displayOrder=3, isClosed=True, probability=1.0),
    Stage(id="stage_tuition_denied", label="Denied", displayOrder=4, isClosed=True, probability=0.0),
]


def _build_seed_contacts() -> Dict[str, Contact]:
    return {
        "901": Contact(
            id="901",
            properties={
                "createdate": "2025-11-04T16:00:00.000Z",
                "email": "dana.reyes@carefirsthh.example.com",
                "firstname": "Dana",
                "hs_lastmodifieddate": "2026-03-02T09:00:00.000Z",
                "hs_object_id": "901",
                "jobtitle": "Scheduling Coordinator",
                "lastname": "Reyes",
                "phone": "+16065550134",
            },
            createdAt="2025-11-04T16:00:00.000Z",
            updatedAt="2026-03-02T09:00:00.000Z",
            archived=False,
        ),
        "902": Contact(
            id="902",
            properties={
                "createdate": "2025-11-04T16:05:00.000Z",
                "email": "marcus.webb@carefirsthh.example.com",
                "firstname": "Marcus",
                "hs_lastmodifieddate": "2025-11-04T16:05:00.000Z",
                "hs_object_id": "902",
                "jobtitle": "Benefits Administrator",
                "lastname": "Webb",
                "phone": "+16065550151",
            },
            createdAt="2025-11-04T16:05:00.000Z",
            updatedAt="2025-11-04T16:05:00.000Z",
            archived=False,
        ),
    }


def _build_seed_companies() -> Dict[str, Company]:
    return {
        "734512": Company(
            id="734512",
            properties={
                "name": "CareFirst Home Health",
                "domain": "carefirsthh.example.com",
                "phone": "+16065550100",
                "city": "London",
                "state": "KY",
                "hc_agency_type": "home_care",
                "hc_services": "personal care;homemaker;companionship;respite",
                "hc_licenses": "Kentucky licensed home health; Medicaid personal care provider",
                "hs_object_id": "734512",
                "createdate": "2025-11-04T16:00:00.000Z",
                "hs_lastmodifieddate": "2026-03-02T09:00:00.000Z",
            },
            createdAt="2025-11-04T16:00:00.000Z",
            updatedAt="2026-03-02T09:00:00.000Z",
            archived=False,
        )
    }


def _build_seed_deals() -> Dict[str, Deal]:
    return {
        "d-1001": Deal(
            id="d-1001",
            properties={
                "amount": "0",
                "closedate": "2026-02-16",
                "createdate": "2026-02-10T15:00:00.000Z",
                "dealname": "Jordan \u2013 Margaret T. Friday swap (Feb)",
                "dealstage": "stage_shift_scheduled",
                "hc_client": "Margaret T.",
                "hc_effective_date": "2026-02-16",
                "hc_request_type": "shift_change",
                "hs_lastmodifieddate": "2026-02-16T17:00:00.000Z",
                "hs_object_id": "d-1001",
                "pipeline": "pipeline_shift",
            },
            createdAt="2026-02-10T15:00:00.000Z",
            updatedAt="2026-02-16T17:00:00.000Z",
            archived=False,
            associations=DealAssociations(contact_ids=["901"], company_ids=["734512"]),
        )
    }


def _build_seed_tasks() -> Dict[str, Task]:
    return {
        "t-2001": Task(
            id="t-2001",
            properties={
                "createdate": "2026-02-27T19:45:00.000Z",
                "hs_lastmodifieddate": "2026-02-27T19:45:00.000Z",
                "hs_object_id": "t-2001",
                "hs_task_body": "Follow up with Dana Reyes (scheduling coordinator) about shifting Margaret T. client visits around the SCC NAA 100 evening class and whether CareFirst offers tuition support.",
                "hs_task_priority": "HIGH",
                "hs_task_status": "NOT_STARTED",
                "hs_task_type": "CALL",
                "hs_timestamp": _to_millis("2026-03-05T09:00:00-05:00"),
            },
            createdAt="2026-02-27T19:45:00.000Z",
            updatedAt="2026-02-27T19:45:00.000Z",
            archived=False,
        )
    }


def _build_seed_notes() -> Dict[str, Note]:
    return {
        "n-601": Note(
            id="n-601",
            properties={
                "createdate": "2026-02-27T19:45:00.000Z",
                "hs_lastmodifieddate": "2026-02-27T19:45:00.000Z",
                "hs_note_body": "Dana will confirm the NAA 100 evening session dates and check whether the agency offers tuition support; follow up Thu 3/5.",
                "hs_object_id": "n-601",
                "hs_timestamp": _to_millis("2026-02-27T19:45:00+00:00"),
            },
            createdAt="2026-02-27T19:45:00.000Z",
            updatedAt="2026-02-27T19:45:00.000Z",
            archived=False,
        )
    }


def _build_seed_calls() -> Dict[str, Call]:
    return {
        "c-501": Call(
            id="c-501",
            properties={
                "createdate": "2026-02-27T19:45:00.000Z",
                "hs_lastmodifieddate": "2026-02-27T19:45:00.000Z",
                "hs_call_body": "Initial request: asked Dana to check the schedule and tuition policy.",
                "hs_call_duration": "360000",
                "hs_call_status": "COMPLETED",
                "hs_object_id": "c-501",
                "hs_timestamp": _to_millis("2026-02-27T19:45:00+00:00"),
            },
            createdAt="2026-02-27T19:45:00.000Z",
            updatedAt="2026-02-27T19:45:00.000Z",
            archived=False,
        )
    }


def _build_seed_pipelines() -> Dict[str, Pipeline]:
    return {
        "pipeline_shift": Pipeline(
            id="pipeline_shift",
            label="Shift Change Requests",
            displayOrder=0,
            stages=PIPELINE_SHIFT_STAGES,
            createdAt="2025-11-01T12:00:00.000Z",
            updatedAt="2026-03-02T09:00:00.000Z",
            archived=False,
        ),
        "pipeline_tuition": Pipeline(
            id="pipeline_tuition",
            label="Tuition Support",
            displayOrder=1,
            stages=PIPELINE_TUITION_STAGES,
            createdAt="2025-11-01T12:00:00.000Z",
            updatedAt="2026-03-02T09:00:00.000Z",
            archived=False,
        ),
    }


def _build_seed_properties() -> List[PropertyDefinition]:
    def prop(name, label, ptype, field_type, options=None):
        return PropertyDefinition(
            name=name,
            label=label,
            type=ptype,
            fieldType=field_type,
            groupName="carefirst",
            options=options or [],
            isCustom=True,
        )

    return [
        prop("hc_request_type", "Request Type", "enumeration", "select",
             [PropertyOption(label="Shift Change", value="shift_change"),
              PropertyOption(label="Tuition Support", value="tuition_support")]),
        prop("hc_client", "Client", "string", "text"),
        prop("hc_visit_id", "Visit", "string", "text"),
        prop("hc_current_start", "Current Start", "string", "text"),
        prop("hc_current_end", "Current End", "string", "text"),
        prop("hc_proposed_start", "Proposed Start", "string", "text"),
        prop("hc_proposed_end", "Proposed End", "string", "text"),
        prop("hc_effective_date", "Effective Date", "date", "date"),
        prop("hc_reason", "Reason", "string", "text"),
        prop("hc_class_code", "Class Code", "string", "text"),
        prop("hc_course_cost", "Course Cost", "number", "number"),
        prop("hc_requested_amount", "Requested Amount", "number", "number"),
        prop("hc_reimbursement_amount", "Reimbursement Amount", "number", "number"),
        prop("hc_decision_notes", "Decision Notes", "string", "textarea"),
        prop("hc_employment_commitment", "Employment Commitment", "string", "text"),
    ]


def _build_seed_visits() -> List[ClientVisit]:
    def v(visit_id, client_name, day, start, end, service, address, notes=None):
        return ClientVisit(
            visit_id=visit_id,
            client_name=client_name,
            day_of_week=day,
            start_time=start,
            end_time=end,
            service_type=service,
            address=address,
            city="London",
            weekly_hours=3.0,
            notes=notes,
        )

    conflict = "Conflicts with SCC NAA 100 evening class Mon-Thu"
    return [
        v("v-01", "Helen W.", "Mon", "08:30", "11:30", "personal_care", "301 Elm St"),
        v("v-02", "Ralph P.", "Mon", "13:00", "16:00", "homemaker", "214 Maple Ave"),
        v("v-03", "Margaret T.", "Mon", "17:00", "20:00", "personal_care", "87 Oak St", conflict),
        v("v-04", "George K.", "Tue", "09:00", "12:00", "companionship", "512 Pine Rd"),
        v("v-05", "Margaret T.", "Tue", "17:00", "20:00", "personal_care", "87 Oak St", conflict),
        v("v-06", "Helen W.", "Wed", "08:30", "11:30", "personal_care", "301 Elm St"),
        v("v-07", "Ralph P.", "Wed", "13:00", "16:00", "homemaker", "214 Maple Ave"),
        v("v-08", "Margaret T.", "Wed", "17:00", "20:00", "personal_care", "87 Oak St", conflict),
        v("v-09", "George K.", "Thu", "09:00", "12:00", "companionship", "512 Pine Rd"),
        v("v-10", "Margaret T.", "Thu", "17:00", "20:00", "personal_care", "87 Oak St", conflict),
        v("v-11", "Helen W.", "Fri", "08:30", "11:30", "personal_care", "301 Elm St"),
        v("v-12", "Ralph P.", "Fri", "13:00", "16:00", "homemaker", "214 Maple Ave"),
    ]


CLASS_SEED = {
    "class_id": "scc-naa100-evening-2026",
    "course_code": "NAA 100",
    "course_title": "Nursing Assistant Skills I",
    "provider": "Somerset Community College (KCTCS)",
    "campus": "Laurel Campus South, London, KY",
    "session_label": "Spring 2026 Evening",
    "start_date": "2026-04-06",
    "end_date": "2026-05-29",
    "meeting_days": "Mon-Thu",
    "meeting_start_time": "17:00",
    "meeting_end_time": "21:00",
    "total_hours": 75,
    "theory_hours": 59,
    "clinical_hours": 16,
    "tuition_min": 700,
    "tuition_max": 800,
    "exam_fee_full": 95,
    "exam_fee_written": 40,
    "exam_fee_oral_written": 55,
    "textbook_required": True,
    "registration_deadline": "2026-03-27",
    "prerequisites": [
        "16 or older",
        "High school diploma or GED",
        "2-step TB skin test",
        "Background check and drug screen",
    ],
    "contact_name": "Christy Crabtree",
    "contact_phone": "606-451-6841",
    "contact_email": "christy.crabtree@kctcs.edu",
    "source": "SCC/KCTCS NAA 100 catalog; caregiverlist.com SCC Laurel Campus South; SCC program page (via CNAProgramCompareKY seed); session dates are environment seed data",
}

POLICY_SEED = {
    "policy_id": "tuition-support-2026",
    "agency": "CareFirst Home Health",
    "program_name": "CareFirst Tuition Support Program",
    "summary": "CareFirst offers tuition support for employees taking state-approved nurse aide training (NAA 100) to become certified nursing assistants.",
    "covered_expenses": ["Course tuition (NAA 100)", "Kentucky SRNA exam fees"],
    "max_reimbursement": 750,
    "pre_approval_required": True,
    "reimbursement_conditions": [
        "Complete the course",
        "Pass the Kentucky SRNA exam",
        "Remain employed by CareFirst 6 months after certification",
    ],
    "how_to_apply": "Request a pre-approval form from the scheduling coordinator or Benefits Administrator before registering for the class.",
    "contact": "Marcus Webb, Benefits Administrator",
    "source": "CareFirst Home Health Employee Handbook, 2026 (environment seed data)",
}


class CareFirstHomeHealthState(BaseModel):
    """Top-level scenario model holding the full CareFirst workspace state."""

    current_time: str = Field(default="2026-03-02T09:00:00-05:00", description="Current environment time (America/New_York)")
    auth_token: str = Field(default="pat-na1-2026-carefirst", description="HubSpot access token; empty/absent tokens are refused")
    contacts: Dict[str, Contact] = Field(default_factory=_build_seed_contacts, description="Contacts keyed by contact id")
    companies: Dict[str, Company] = Field(default_factory=_build_seed_companies, description="Companies keyed by company id")
    deals: Dict[str, Deal] = Field(default_factory=_build_seed_deals, description="Deals keyed by deal id")
    tasks: Dict[str, Task] = Field(default_factory=_build_seed_tasks, description="Tasks keyed by task id")
    notes: Dict[str, Note] = Field(default_factory=_build_seed_notes, description="Notes keyed by note id")
    calls: Dict[str, Call] = Field(default_factory=_build_seed_calls, description="Calls keyed by call id")
    pipelines: Dict[str, Pipeline] = Field(default_factory=_build_seed_pipelines, description="Pipelines keyed by pipeline id")
    property_definitions: List[PropertyDefinition] = Field(default_factory=_build_seed_properties, description="Writable deal property definitions")
    visits: List[ClientVisit] = Field(default_factory=_build_seed_visits, description="Weekly client-visit schedule")
    class_offer: ClassOffer = Field(default_factory=lambda: ClassOffer(**CLASS_SEED), description="SCC NAA 100 class offer")
    tuition_policy: TuitionSupportPolicy = Field(default_factory=lambda: TuitionSupportPolicy(**POLICY_SEED), description="CareFirst tuition support policy")
    note_associations: Dict[str, NoteAssociations] = Field(default_factory=dict, description="Note association tracking by note id")
    call_associations: Dict[str, CallAssociations] = Field(default_factory=dict, description="Call association tracking by call id")
    next_deal_id: int = Field(default=1523001, ge=0, description="Counter for the next deal id")
    next_task_id: int = Field(default=2002, ge=0, description="Counter for the next task id")
    next_note_id: int = Field(default=602, ge=0, description="Counter for the next note id")
    next_call_id: int = Field(default=502, ge=0, description="Counter for the next call id")


DATABASE_SCHEMA = [
    Contact,
    Company,
    DealAssociations,
    Deal,
    Task,
    Note,
    Call,
    NoteAssociations,
    CallAssociations,
    Stage,
    Pipeline,
    PropertyOption,
    PropertyDefinition,
    ClientVisit,
    ClassOffer,
    TuitionSupportPolicy,
    CareFirstHomeHealthState,
]

# ---------------------------------------------------------------------------
# Writable deal property contract
# ---------------------------------------------------------------------------

WRITABLE_DEAL_PROPERTIES = {
    "dealname": "string",
    "pipeline": "string",
    "dealstage": "string",
    "amount": "number",
    "closedate": "date",
    "description": "string",
    "hc_request_type": "enumeration",
    "hc_client": "string",
    "hc_visit_id": "string",
    "hc_current_start": "time",
    "hc_current_end": "time",
    "hc_proposed_start": "time",
    "hc_proposed_end": "time",
    "hc_effective_date": "date",
    "hc_reason": "string",
    "hc_class_code": "string",
    "hc_course_cost": "number",
    "hc_requested_amount": "number",
    "hc_reimbursement_amount": "number",
    "hc_decision_notes": "string",
    "hc_employment_commitment": "string",
}

TASK_MUTABLE_PROPERTIES = {"hs_task_status", "hs_task_body", "hs_timestamp", "hs_task_priority"}

# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class CareFirstHomeHealthCRM:
    """HubSpot CRM API v3 reproduction over the CareFirst Home Health workspace."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CareFirstHomeHealthState(**config)

    # ------------------------- private helpers -------------------------

    def _auth_error(self) -> Optional[dict]:
        token = getattr(self.config, "auth_token", None)
        if token is None or str(token).strip() == "":
            return _missing_auth_error()
        return None

    def _now_millis(self) -> str:
        return _to_millis(self.config.current_time)

    def _now_utc_iso(self) -> str:
        return _utc_iso_from_millis(self._now_millis())

    def _contact_to_dict(self, contact: Contact) -> dict:
        return {
            "id": contact.id,
            "properties": dict(sorted(contact.properties.items())),
            "createdAt": contact.createdAt,
            "updatedAt": contact.updatedAt,
            "archived": contact.archived,
        }

    def _company_to_dict(self, company: Company) -> dict:
        return {
            "id": company.id,
            "properties": dict(sorted(company.properties.items())),
            "createdAt": company.createdAt,
            "updatedAt": company.updatedAt,
            "archived": company.archived,
        }

    def _deal_to_dict(self, deal: Deal, include_associations: bool = False) -> dict:
        result = {
            "id": deal.id,
            "properties": dict(sorted(deal.properties.items())),
            "createdAt": deal.createdAt,
            "updatedAt": deal.updatedAt,
            "archived": deal.archived,
        }
        if include_associations:
            result["associations"] = deal.associations.model_dump()
        return result

    def _task_to_dict(self, task: Task) -> dict:
        return {
            "id": task.id,
            "properties": dict(sorted(task.properties.items())),
            "createdAt": task.createdAt,
            "updatedAt": task.updatedAt,
            "archived": task.archived,
        }

    def _note_to_dict(self, note: Note) -> dict:
        return {
            "id": note.id,
            "properties": dict(sorted(note.properties.items())),
            "createdAt": note.createdAt,
            "updatedAt": note.updatedAt,
            "archived": note.archived,
        }

    def _call_to_dict(self, call: Call) -> dict:
        return {
            "id": call.id,
            "properties": dict(sorted(call.properties.items())),
            "createdAt": call.createdAt,
            "updatedAt": call.updatedAt,
            "archived": call.archived,
        }

    def _paginate(self, items: list, limit, after):
        try:
            offset = int(after) if after is not None else 0
        except (TypeError, ValueError):
            offset = 0
        try:
            lim = int(limit)
        except (TypeError, ValueError):
            lim = 100
        if lim < 1:
            lim = 100
        page = items[offset:offset + lim]
        paging = None
        if offset + len(page) < len(items):
            paging = {"next": {"after": str(offset + len(page)), "link": None}}
        return page, paging

    def _validate_deal_prop_value(self, name: str, value) -> Optional[str]:
        if value is None:
            return None
        v = str(value)
        kind = WRITABLE_DEAL_PROPERTIES.get(name)
        if kind is None:
            return f"Unknown property: {name}"
        if kind == "time":
            m = re.fullmatch(r"(\d{2}):(\d{2})", v)
            if not m:
                return f"{name} must be a 24-hour HH:MM time string."
            hh, mm = int(m.group(1)), int(m.group(2))
            if hh > 23 or mm > 59:
                return f"{name} must be a valid 24-hour HH:MM time."
        elif kind == "date":
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                return f"{name} must be a YYYY-MM-DD date string."
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                return f"{name} must be a valid YYYY-MM-DD date."
        elif kind == "number":
            try:
                float(v)
            except ValueError:
                return f"{name} must be a numeric string."
        elif kind == "enumeration":
            if name == "hc_request_type" and v not in ("shift_change", "tuition_support"):
                return "hc_request_type must be shift_change or tuition_support."
        return None

    def _compare_values(self, a, b) -> int:
        try:
            af, bf = float(a), float(b)
            return (af > bf) - (af < bf)
        except (TypeError, ValueError):
            sa, sb = str(a), str(b)
            return (sa > sb) - (sa < sb)

    def _filter_matches(self, deal: Deal, filt) -> bool:
        if not isinstance(filt, dict):
            return False
        prop = filt.get("propertyName")
        op = filt.get("operator", "EQ")
        value = filt.get("value")
        if prop is None:
            return False
        actual = deal.properties.get(prop, "")
        actual = "" if actual is None else str(actual)
        if op == "HAS_PROPERTY":
            return actual != ""
        if op == "CONTAINS_TOKEN":
            return value is not None and str(value).lower() in actual.lower()
        if op in ("EQ", "NEQ", "GT", "GTE", "LT", "LTE"):
            cmp = self._compare_values(actual, value)
            if op == "EQ":
                return cmp == 0
            if op == "NEQ":
                return cmp != 0
            if op == "GT":
                return cmp > 0
            if op == "GTE":
                return cmp >= 0
            if op == "LT":
                return cmp < 0
            if op == "LTE":
                return cmp <= 0
        return False

    def _validate_filter_groups(self, filterGroups) -> Optional[dict]:
        """Validate a search_deals filterGroups payload; returns an error dict or None."""
        if not isinstance(filterGroups, list):
            return _validation_error(
                "filterGroups must be a list of filter groups.",
                name="filterGroups",
                subcategory="INVALID_PAYLOAD",
            )
        for gi, group in enumerate(filterGroups):
            if not isinstance(group, dict):
                return _validation_error(
                    f"filterGroups[{gi}] must be an object with a filters array.",
                    name="filterGroups",
                    subcategory="INVALID_PAYLOAD",
                )
            filters = group.get("filters")
            if not isinstance(filters, list):
                return _validation_error(
                    f"filterGroups[{gi}].filters must be an array.",
                    name="filterGroups",
                    subcategory="INVALID_PAYLOAD",
                )
            for fi, filt in enumerate(filters):
                if not isinstance(filt, dict):
                    return _validation_error(
                        f"filterGroups[{gi}].filters[{fi}] must be an object.",
                        name="filterGroups",
                        subcategory="INVALID_PAYLOAD",
                    )
                prop = filt.get("propertyName")
                if prop is None:
                    return _validation_error(
                        f"filterGroups[{gi}].filters[{fi}].propertyName is required.",
                        name="propertyName",
                        subcategory="INVALID_PAYLOAD",
                    )
                op = filt.get("operator", "EQ")
                if not isinstance(op, str) or op not in (
                    "EQ", "NEQ", "GT", "GTE", "LT", "LTE", "CONTAINS_TOKEN", "HAS_PROPERTY",
                ):
                    return _validation_error(
                        f"filterGroups[{gi}].filters[{fi}].operator must be one of EQ, NEQ, GT, GTE, LT, LTE, CONTAINS_TOKEN, HAS_PROPERTY.",
                        name="operator",
                        subcategory="INVALID_PAYLOAD",
                    )
        return None

    def _sort_key(self, value):
        try:
            return (0, float(value))
        except (TypeError, ValueError):
            return (1, str(value))

    def _class_conflicts(self) -> list:
        cls = self.config.class_offer
        class_days = {"Mon", "Tue", "Wed", "Thu"}
        result = []
        for visit in self.config.visits:
            if (
                visit.day_of_week in class_days
                and visit.start_time < cls.meeting_end_time
                and visit.end_time > cls.meeting_start_time
            ):
                result.append({
                    "visit_id": visit.visit_id,
                    "client_name": visit.client_name,
                    "day": visit.day_of_week,
                    "time": f"{visit.start_time}-{visit.end_time}",
                })
        result.sort(key=lambda r: (WEEKDAY_ORDER.index(r["day"]), r["visit_id"]))
        return result

    # ------------------------- contacts / companies -------------------------

    @tool
    def list_contacts(self, limit: int = 100, after: str = None) -> dict:
        """List agency contacts (non-archived), paginated.

        Args:
            limit: Maximum number of contacts to return.
            after: Pagination cursor from a previous paging.next.after.

        Returns:
            A dict with results (contacts) and optional paging.
        """
        auth = self._auth_error()
        if auth:
            return auth
        contacts = [c for c in self.config.contacts.values() if not c.archived]
        contacts.sort(key=lambda c: c.id)
        page, paging = self._paginate(contacts, limit, after)
        return {"results": [self._contact_to_dict(c) for c in page], "paging": paging}

    @tool
    def list_companies(self, limit: int = 100, after: str = None) -> dict:
        """List companies (non-archived), paginated.

        Args:
            limit: Maximum number of companies to return.
            after: Pagination cursor from a previous paging.next.after.

        Returns:
            A dict with results (companies) and optional paging.
        """
        auth = self._auth_error()
        if auth:
            return auth
        companies = [c for c in self.config.companies.values() if not c.archived]
        companies.sort(key=lambda c: c.id)
        page, paging = self._paginate(companies, limit, after)
        return {"results": [self._company_to_dict(c) for c in page], "paging": paging}

    # ------------------------- pipelines / properties -------------------------

    @tool
    def list_pipelines(self) -> dict:
        """List the deal pipelines and their stages.

        Returns:
            A dict with the seeded Shift Change Requests and Tuition Support pipelines.
        """
        auth = self._auth_error()
        if auth:
            return auth
        pipelines = [p for p in self.config.pipelines.values() if not p.archived]
        pipelines.sort(key=lambda p: p.displayOrder)
        return {"results": [p.model_dump() for p in pipelines]}

    @tool
    def list_properties(self) -> dict:
        """List the writable deal property definitions.

        Returns:
            A dict with the seeded standard and custom deal property definitions.
        """
        auth = self._auth_error()
        if auth:
            return auth
        return {"results": [p.model_dump() for p in self.config.property_definitions]}

    # ------------------------- deals -------------------------

    @tool
    def list_deals(self, pipeline: str = None, limit: int = 100, after: str = None) -> dict:
        """Enumerate existing deals, optionally filtered to one pipeline.

        Args:
            pipeline: Optional pipeline id filter (pipeline_shift or pipeline_tuition).
            limit: Maximum number of deals to return.
            after: Pagination cursor from a previous paging.next.after.

        Returns:
            A dict with results (deals) and optional paging.
        """
        auth = self._auth_error()
        if auth:
            return auth
        if pipeline is not None and pipeline not in self.config.pipelines:
            return _validation_error("Unknown pipeline.", name="pipeline", subcategory="INVALID_PIPELINE")
        deals = [
            d for d in self.config.deals.values()
            if not d.archived and (pipeline is None or d.properties.get("pipeline") == pipeline)
        ]
        deals.sort(key=lambda d: (d.properties.get("createdate", ""), d.id), reverse=True)
        page, paging = self._paginate(deals, limit, after)
        return {"results": [self._deal_to_dict(d) for d in page], "paging": paging}

    @tool
    def search_deals(self, filterGroups: list = None, sorts: list = None, limit: int = 100, after: int = 0) -> dict:
        """Query deals by pipeline, stage, or property values.

        Args:
            filterGroups: List of filter groups, each with filters
                [{propertyName, operator, value}]. Operators: EQ, NEQ, GT, GTE,
                LT, LTE, CONTAINS_TOKEN, HAS_PROPERTY.
            sorts: List of sort specs [{propertyName, direction}].
            limit: Maximum results to return.
            after: Numeric offset for pagination.

        Returns:
            A dict with total, results, and optional paging.
        """
        auth = self._auth_error()
        if auth:
            return auth
        filterGroups = filterGroups or []
        sorts = sorts or []
        if not isinstance(filterGroups, list):
            return _validation_error(
                "filterGroups must be a list.",
                name="filterGroups",
                subcategory="INVALID_PAYLOAD",
            )
        if not isinstance(sorts, list):
            return _validation_error(
                "sorts must be a list.",
                name="sorts",
                subcategory="INVALID_PAYLOAD",
            )
        if filterGroups:
            err = self._validate_filter_groups(filterGroups)
            if err:
                return err
        deals = [d for d in self.config.deals.values() if not d.archived]
        if filterGroups:
            def group_matches(group, deal) -> bool:
                filters = group.get("filters", [])
                return all(self._filter_matches(deal, f) for f in filters)
            deals = [d for d in deals if any(group_matches(g, d) for g in filterGroups)]
        for sort in reversed(sorts):
            if not isinstance(sort, dict):
                continue
            prop = sort.get("propertyName")
            direction = sort.get("direction", "ASCENDING")
            if prop is None:
                continue
            deals.sort(
                key=lambda d, p=prop: self._sort_key(d.properties.get(p, "")),
                reverse=(direction == "DESCENDING"),
            )
        try:
            off = int(after)
        except (TypeError, ValueError):
            off = 0
        try:
            lim = int(limit)
        except (TypeError, ValueError):
            lim = 100
        if lim < 1:
            lim = 100
        page = deals[off:off + lim]
        paging = None
        if off + len(page) < len(deals):
            paging = {"next": {"after": str(off + len(page)), "link": None}}
        return {"total": len(deals), "results": [self._deal_to_dict(d) for d in page], "paging": paging}

    @tool
    def get_deal(self, id: str) -> dict:
        """Get a single deal and its associations.

        Args:
            id: Deal id from create_deal, list_deals, or search_deals.

        Returns:
            The full deal including associations.contact_ids and company_ids.
        """
        auth = self._auth_error()
        if auth:
            return auth
        if id not in self.config.deals:
            return _object_not_found_error()
        return self._deal_to_dict(self.config.deals[id], include_associations=True)

    @tool
    def create_deal(self, properties: dict, contact_id: str = None, company_id: str = None) -> dict:
        """Open a shift-change or tuition-support request as a new pipeline deal.

        Args:
            properties: Deal property map; must include dealname, pipeline or
                hc_request_type, and dealstage (the pipeline's first stage).
            contact_id: Optional contact id creating a Deal-to-Contact association.
            company_id: Optional company id creating a Deal-to-Company association.

        Returns:
            The created deal including associations.
        """
        auth = self._auth_error()
        if auth:
            return auth
        if not isinstance(properties, dict) or not properties:
            return _validation_error("Deal properties are required.")
        for name in properties:
            if name not in WRITABLE_DEAL_PROPERTIES:
                return _validation_error(f"Unknown property name: {name}", name=name, subcategory="PROPERTY_NOT_FOUND")
        if not properties.get("dealname") or not str(properties["dealname"]).strip():
            return _validation_error("dealname is required.", name="dealname", subcategory="REQUIRED_FIELD")

        pipeline = properties.get("pipeline")
        req_type = properties.get("hc_request_type")
        if req_type is not None:
            req_type = str(req_type)
            if req_type not in ("shift_change", "tuition_support"):
                return _validation_error("Invalid hc_request_type.", name="hc_request_type", subcategory="INVALID_OPTION")
            derived = "pipeline_shift" if req_type == "shift_change" else "pipeline_tuition"
            if pipeline is not None and pipeline != derived:
                return _validation_error("pipeline does not match hc_request_type.", name="pipeline", subcategory="INVALID_PIPELINE")
            pipeline = derived
        if not pipeline or pipeline not in self.config.pipelines:
            return _validation_error("Unknown pipeline.", name="pipeline", subcategory="INVALID_PIPELINE")

        stage_id = properties.get("dealstage")
        pipe = self.config.pipelines[pipeline]
        first = min(pipe.stages, key=lambda s: s.displayOrder)
        if not stage_id:
            return _validation_error("dealstage is required.", name="dealstage", subcategory="REQUIRED_FIELD")
        stage_ids = [s.id for s in pipe.stages]
        if stage_id not in stage_ids:
            return _validation_error("Unknown dealstage for pipeline.", name="dealstage", subcategory="INVALID_STAGE")
        if stage_id != first.id:
            return _validation_error(
                "Deal stage transition not allowed: must be created in the first stage",
                name="dealstage",
                subcategory="INVALID_STAGE_TRANSITION",
                error_message="Deal must be created in the first stage",
            )

        for name, value in properties.items():
            err = self._validate_deal_prop_value(name, value)
            if err:
                return _validation_error(err, name=name, subcategory="INVALID_PROPERTY_VALUE", error_message=err)

        if contact_id in (None, ""):
            contact_id = None
        if company_id in (None, ""):
            company_id = None
        if contact_id is not None and contact_id not in self.config.contacts:
            return _validation_error(f"Unknown contact_id: {contact_id}", name="contact_id", subcategory="OBJECT_NOT_FOUND")
        if company_id is not None and company_id not in self.config.companies:
            return _validation_error(f"Unknown company_id: {company_id}", name="company_id", subcategory="OBJECT_NOT_FOUND")

        deal_id = str(self.config.next_deal_id)
        self.config.next_deal_id += 1
        now = self._now_utc_iso()
        props = {k: str(v) for k, v in properties.items()}
        props["pipeline"] = pipeline
        if "hc_request_type" not in props:
            props["hc_request_type"] = "shift_change" if pipeline == "pipeline_shift" else "tuition_support"
        if "amount" not in props:
            props["amount"] = "0"
        props["hs_object_id"] = deal_id
        props["createdate"] = now
        props["hs_lastmodifieddate"] = now
        deal = Deal(
            id=deal_id,
            properties=props,
            createdAt=now,
            updatedAt=now,
            archived=False,
            associations=DealAssociations(
                contact_ids=[contact_id] if contact_id else [],
                company_ids=[company_id] if company_id else [],
            ),
        )
        self.config.deals[deal_id] = deal
        return self._deal_to_dict(deal, include_associations=True)

    @tool
    def update_deal(self, id: str, properties: dict) -> dict:
        """Move a request through its pipeline and record decision or schedule fields.

        Args:
            id: Deal id from create_deal, list_deals, search_deals, or get_deal.
            properties: Mutable deal properties to update, including dealstage.

        Returns:
            The updated deal including associations.
        """
        auth = self._auth_error()
        if auth:
            return auth
        if id not in self.config.deals:
            return _object_not_found_error()
        deal = self.config.deals[id]
        if deal.archived:
            return _object_not_found_error()
        if not isinstance(properties, dict) or not properties:
            return _validation_error("Update properties are required.")
        for name in properties:
            if name not in WRITABLE_DEAL_PROPERTIES:
                return _validation_error(f"Unknown property name: {name}", name=name, subcategory="PROPERTY_NOT_FOUND")

        if "pipeline" in properties and properties["pipeline"] != deal.properties.get("pipeline"):
            return _validation_error("pipeline is read-only after creation.", name="pipeline", subcategory="READ_ONLY_PROPERTY")
        if "hc_request_type" in properties:
            expected = "shift_change" if deal.properties.get("pipeline") == "pipeline_shift" else "tuition_support"
            if str(properties["hc_request_type"]) != expected:
                return _validation_error("hc_request_type does not match the deal's pipeline.", name="hc_request_type", subcategory="INVALID_OPTION")

        for name, value in properties.items():
            if name == "dealstage":
                continue
            err = self._validate_deal_prop_value(name, value)
            if err:
                return _validation_error(err, name=name, subcategory="INVALID_PROPERTY_VALUE", error_message=err)

        current_stage_id = deal.properties.get("dealstage")
        pipe = self.config.pipelines[deal.properties.get("pipeline", "")]
        if "dealstage" in properties and properties["dealstage"] != current_stage_id:
            new_stage_id = properties["dealstage"]
            stage_ids = [s.id for s in pipe.stages]
            if new_stage_id not in stage_ids:
                return _validation_error("Unknown dealstage.", name="dealstage", subcategory="INVALID_STAGE")
            current_stage = next(s for s in pipe.stages if s.id == current_stage_id)
            new_stage = next(s for s in pipe.stages if s.id == new_stage_id)
            if current_stage.isClosed:
                return _validation_error(
                    f"Deal stage transition not allowed: {current_stage.label.lower()} -> {new_stage.label.lower()}",
                    name="dealstage",
                    subcategory="INVALID_STAGE_TRANSITION",
                    error_message=f"Stage transition invalid for {pipe.id}",
                )
            if new_stage.displayOrder <= current_stage.displayOrder:
                return _validation_error(
                    f"Deal stage transition not allowed: {current_stage.label.lower()} -> {new_stage.label.lower()}",
                    name="dealstage",
                    subcategory="INVALID_STAGE_TRANSITION",
                    error_message=f"Stage transition invalid for {pipe.id}",
                )

        if "dealstage" in properties and properties["dealstage"] == "stage_tuition_approved":
            merged = {**deal.properties, **{k: str(v) for k, v in properties.items()}}
            if not merged.get("hc_requested_amount"):
                return _validation_error(
                    "hc_requested_amount is required to approve a tuition support deal.",
                    name="hc_requested_amount",
                    subcategory="REQUIRED_FIELD",
                )

        deal.properties.update({k: str(v) for k, v in properties.items()})
        deal.properties["hs_lastmodifieddate"] = self._now_utc_iso()
        deal.updatedAt = self._now_utc_iso()
        return self._deal_to_dict(deal, include_associations=True)

    @tool
    def delete_deal(self, id: str) -> dict:
        """Archive a mistaken request.

        Args:
            id: Deal id to archive.

        Returns:
            An empty body on success.
        """
        auth = self._auth_error()
        if auth:
            return auth
        if id not in self.config.deals:
            return _object_not_found_error()
        deal = self.config.deals[id]
        if deal.archived:
            return {}
        deal.archived = True
        deal.updatedAt = self._now_utc_iso()
        deal.properties["hs_lastmodifieddate"] = self._now_utc_iso()
        return {}

    # ------------------------- tasks -------------------------

    @tool
    def list_tasks(self, view: str = "all", limit: int = 100, after: str = None) -> dict:
        """List reminders by view: inbox, future, completed, or all.

        Args:
            view: inbox (NOT_STARTED), future (NOT_STARTED due after today),
                completed (COMPLETED), or all (default).
            limit: Maximum number of tasks to return.
            after: Pagination cursor from a previous paging.next.after.

        Returns:
            A dict with results (tasks) and optional paging.
        """
        auth = self._auth_error()
        if auth:
            return auth
        if view not in ("inbox", "future", "completed", "all"):
            return _validation_error("Invalid view.", name="view", subcategory="INVALID_OPTION")
        tasks = [t for t in self.config.tasks.values() if not t.archived]
        now_millis = int(self._now_millis())
        if view == "inbox":
            tasks = [t for t in tasks if t.properties.get("hs_task_status") == "NOT_STARTED"]
        elif view == "future":
            tasks = [
                t for t in tasks
                if t.properties.get("hs_task_status") == "NOT_STARTED"
                and int(t.properties.get("hs_timestamp", "0") or "0") > now_millis
            ]
        elif view == "completed":
            tasks = [t for t in tasks if t.properties.get("hs_task_status") == "COMPLETED"]
        tasks.sort(key=lambda t: (int(t.properties.get("hs_timestamp", "0") or "0"), t.id))
        page, paging = self._paginate(tasks, limit, after)
        return {"results": [self._task_to_dict(t) for t in page], "paging": paging}

    @tool
    def get_task(self, id: str) -> dict:
        """Get a single reminder.

        Args:
            id: Task id from list_tasks or create_task.

        Returns:
            The task with the given id.
        """
        auth = self._auth_error()
        if auth:
            return auth
        if id not in self.config.tasks:
            return _object_not_found_error()
        return self._task_to_dict(self.config.tasks[id])

    @tool
    def create_task(self, hs_timestamp: str, hs_task_body: str, hs_task_priority: str = "MEDIUM", hs_task_type: str = "TODO") -> dict:
        """Schedule a new follow-up reminder.

        Args:
            hs_timestamp: Due datetime, ISO-8601 or millis string; required.
            hs_task_body: Reminder text; required.
            hs_task_priority: LOW, MEDIUM, or HIGH.
            hs_task_type: EMAIL, CALL, TODO, or MEETING.

        Returns:
            The created task.
        """
        auth = self._auth_error()
        if auth:
            return auth
        if not hs_timestamp:
            return _validation_error("hs_timestamp is required.", name="hs_timestamp", subcategory="REQUIRED_FIELD")
        if not hs_task_body or not str(hs_task_body).strip():
            return _validation_error("hs_task_body is required.", name="hs_task_body", subcategory="REQUIRED_FIELD")
        if hs_task_priority not in ("LOW", "MEDIUM", "HIGH"):
            return _validation_error("Invalid priority.", name="hs_task_priority", subcategory="INVALID_OPTION")
        if hs_task_type not in ("EMAIL", "CALL", "TODO", "MEETING"):
            return _validation_error("Invalid task type.", name="hs_task_type", subcategory="INVALID_OPTION")
        try:
            millis = _to_millis(hs_timestamp)
        except Exception:
            return _validation_error("Invalid hs_timestamp.", name="hs_timestamp", subcategory="INVALID_PROPERTY_VALUE")
        task_id = f"t-{self.config.next_task_id}"
        self.config.next_task_id += 1
        now = self._now_utc_iso()
        props = {
            "hs_timestamp": millis,
            "hs_task_body": hs_task_body,
            "hs_task_status": "NOT_STARTED",
            "hs_task_priority": hs_task_priority,
            "hs_task_type": hs_task_type,
            "hs_object_id": task_id,
            "createdate": now,
            "hs_lastmodifieddate": now,
        }
        task = Task(id=task_id, properties=props, createdAt=now, updatedAt=now, archived=False)
        self.config.tasks[task_id] = task
        return self._task_to_dict(task)

    @tool
    def update_task(self, id: str, properties: dict) -> dict:
        """Complete or reschedule a follow-up reminder.

        Args:
            id: Task id from list_tasks or get_task.
            properties: Mutable task properties: hs_task_status, hs_task_body,
                hs_timestamp, hs_task_priority.

        Returns:
            The updated task.
        """
        auth = self._auth_error()
        if auth:
            return auth
        if id not in self.config.tasks:
            return _object_not_found_error()
        task = self.config.tasks[id]
        if task.archived:
            return _object_not_found_error()
        if not isinstance(properties, dict) or not properties:
            return _validation_error("Update properties are required.")
        for name in properties:
            if name not in TASK_MUTABLE_PROPERTIES:
                return _validation_error(f"Unknown task property: {name}", name=name, subcategory="PROPERTY_NOT_FOUND")
        if "hs_task_status" in properties and properties["hs_task_status"] not in ("NOT_STARTED", "COMPLETED"):
            return _validation_error("Invalid status.", name="hs_task_status", subcategory="INVALID_OPTION")
        if "hs_task_priority" in properties and properties["hs_task_priority"] not in ("LOW", "MEDIUM", "HIGH"):
            return _validation_error("Invalid priority.", name="hs_task_priority", subcategory="INVALID_OPTION")
        if "hs_timestamp" in properties:
            try:
                properties["hs_timestamp"] = _to_millis(properties["hs_timestamp"])
            except Exception:
                return _validation_error("Invalid hs_timestamp.", name="hs_timestamp", subcategory="INVALID_PROPERTY_VALUE")
        task.properties.update({k: str(v) for k, v in properties.items()})
        task.properties["hs_lastmodifieddate"] = self._now_utc_iso()
        task.updatedAt = self._now_utc_iso()
        return self._task_to_dict(task)

    # ------------------------- notes -------------------------

    @tool
    def list_notes(self, deal_id: str = None, limit: int = 100, after: str = None) -> dict:
        """Review conversation history, optionally filtered to a deal.

        Args:
            deal_id: Optional deal id; filters notes by Deal-to-Note association.
            limit: Maximum number of notes to return.
            after: Pagination cursor from a previous paging.next.after.

        Returns:
            A dict with results (notes) and optional paging.
        """
        auth = self._auth_error()
        if auth:
            return auth
        notes = [n for n in self.config.notes.values() if not n.archived]
        if deal_id is not None:
            if deal_id not in self.config.deals:
                return {"results": [], "paging": None}
            assoc = self.config.note_associations
            notes = [n for n in notes if deal_id in (assoc.get(n.id).deal_ids if n.id in assoc else [])]
        notes.sort(key=lambda n: (int(n.properties.get("hs_timestamp", "0") or "0"), n.id))
        page, paging = self._paginate(notes, limit, after)
        return {"results": [self._note_to_dict(n) for n in page], "paging": paging}

    @tool
    def create_note(self, hs_note_body: str, hs_timestamp: str = None, deal_id: str = None, contact_id: str = None) -> dict:
        """Record what Dana or Marcus said during the follow-up conversation.

        Args:
            hs_note_body: Note text; required.
            hs_timestamp: ISO-8601 or millis string note timestamp; defaults to now.
            deal_id: Optional deal id to associate with the note.
            contact_id: Optional contact id to associate with the note.

        Returns:
            The created note.
        """
        auth = self._auth_error()
        if auth:
            return auth
        if not hs_note_body or not str(hs_note_body).strip():
            return _validation_error("hs_note_body is required.", name="hs_note_body", subcategory="REQUIRED_FIELD")
        if deal_id in (None, ""):
            deal_id = None
        if contact_id in (None, ""):
            contact_id = None
        if deal_id is not None and deal_id not in self.config.deals:
            return _validation_error(f"Unknown deal_id: {deal_id}", name="deal_id", subcategory="OBJECT_NOT_FOUND")
        if contact_id is not None and contact_id not in self.config.contacts:
            return _validation_error(f"Unknown contact_id: {contact_id}", name="contact_id", subcategory="OBJECT_NOT_FOUND")
        if hs_timestamp:
            try:
                millis = _to_millis(hs_timestamp)
            except Exception:
                return _validation_error("Invalid hs_timestamp.", name="hs_timestamp", subcategory="INVALID_PROPERTY_VALUE")
        else:
            millis = self._now_millis()
        note_id = f"n-{self.config.next_note_id}"
        self.config.next_note_id += 1
        now = self._now_utc_iso()
        props = {
            "hs_timestamp": millis,
            "hs_note_body": hs_note_body,
            "hs_object_id": note_id,
            "createdate": now,
            "hs_lastmodifieddate": now,
        }
        note = Note(id=note_id, properties=props, createdAt=now, updatedAt=now, archived=False)
        self.config.notes[note_id] = note
        self.config.note_associations[note_id] = NoteAssociations(
            deal_ids=[deal_id] if deal_id else [],
            contact_ids=[contact_id] if contact_id else [],
        )
        return self._note_to_dict(note)

    # ------------------------- calls -------------------------

    @tool
    def list_calls(self, deal_id: str = None, limit: int = 100, after: str = None) -> dict:
        """Review call history, optionally filtered to a deal.

        Args:
            deal_id: Optional deal id; filters calls by Deal-to-Call association.
            limit: Maximum number of calls to return.
            after: Pagination cursor from a previous paging.next.after.

        Returns:
            A dict with results (calls) and optional paging.
        """
        auth = self._auth_error()
        if auth:
            return auth
        calls = [c for c in self.config.calls.values() if not c.archived]
        if deal_id is not None:
            if deal_id not in self.config.deals:
                return {"results": [], "paging": None}
            assoc = self.config.call_associations
            calls = [c for c in calls if deal_id in (assoc.get(c.id).deal_ids if c.id in assoc else [])]
        calls.sort(key=lambda c: (int(c.properties.get("hs_timestamp", "0") or "0"), c.id))
        page, paging = self._paginate(calls, limit, after)
        return {"results": [self._call_to_dict(c) for c in page], "paging": paging}

    @tool
    def log_call(self, hs_call_body: str = None, hs_timestamp: str = None, hs_call_duration: int = None,
                 hs_call_disposition: str = None, hs_call_status: str = "COMPLETED",
                 deal_id: str = None, contact_id: str = None) -> dict:
        """Log the follow-up call, including what Dana said and the call duration.

        Args:
            hs_call_body: Call notes text.
            hs_timestamp: ISO-8601 or millis string call timestamp; defaults to now.
            hs_call_duration: Call duration in seconds; stored as a millis string.
            hs_call_disposition: Optional disposition label.
            hs_call_status: QUEUED, RINGING, IN_PROGRESS, COMPLETED, FAILED, or CANCELED.
            deal_id: Optional deal id to associate with the call.
            contact_id: Optional contact id to associate with the call.

        Returns:
            The created call.
        """
        auth = self._auth_error()
        if auth:
            return auth
        if hs_call_status not in ("QUEUED", "RINGING", "IN_PROGRESS", "COMPLETED", "FAILED", "CANCELED"):
            return _validation_error("Invalid call status.", name="hs_call_status", subcategory="INVALID_OPTION")
        if hs_call_duration is not None:
            try:
                duration_seconds = int(hs_call_duration)
            except (TypeError, ValueError):
                return _validation_error("hs_call_duration must be a non-negative integer number of seconds.", name="hs_call_duration", subcategory="INVALID_PROPERTY_VALUE")
            if duration_seconds < 0:
                return _validation_error("hs_call_duration must be a non-negative integer number of seconds.", name="hs_call_duration", subcategory="INVALID_PROPERTY_VALUE")
        else:
            duration_seconds = None
        if deal_id in (None, ""):
            deal_id = None
        if contact_id in (None, ""):
            contact_id = None
        if deal_id is not None and deal_id not in self.config.deals:
            return _validation_error(f"Unknown deal_id: {deal_id}", name="deal_id", subcategory="OBJECT_NOT_FOUND")
        if contact_id is not None and contact_id not in self.config.contacts:
            return _validation_error(f"Unknown contact_id: {contact_id}", name="contact_id", subcategory="OBJECT_NOT_FOUND")
        if hs_timestamp:
            try:
                millis = _to_millis(hs_timestamp)
            except Exception:
                return _validation_error("Invalid hs_timestamp.", name="hs_timestamp", subcategory="INVALID_PROPERTY_VALUE")
        else:
            millis = self._now_millis()
        call_id = f"c-{self.config.next_call_id}"
        self.config.next_call_id += 1
        now = self._now_utc_iso()
        props = {
            "hs_timestamp": millis,
            "hs_call_duration": str(duration_seconds * 1000) if duration_seconds is not None else None,
            "hs_call_status": hs_call_status,
            "hs_call_body": hs_call_body,
            "hs_object_id": call_id,
            "createdate": now,
            "hs_lastmodifieddate": now,
        }
        if hs_call_disposition is not None:
            props["hs_call_disposition"] = hs_call_disposition
        props = {k: v for k, v in props.items() if v is not None}
        call = Call(id=call_id, properties=props, createdAt=now, updatedAt=now, archived=False)
        self.config.calls[call_id] = call
        self.config.call_associations[call_id] = CallAssociations(
            deal_ids=[deal_id] if deal_id else [],
            contact_ids=[contact_id] if contact_id else [],
        )
        return self._call_to_dict(call)

    # ------------------------- workspace references -------------------------

    @tool
    def list_visits(self, day_of_week: str = None, client_name: str = None) -> dict:
        """List the caregiver's current weekly client-visit schedule.

        Args:
            day_of_week: Optional filter: Mon, Tue, Wed, Thu, or Fri.
            client_name: Optional filter by client full name.

        Returns:
            A dict with visits sorted by weekday/time.
        """
        visits = self.config.visits
        if day_of_week is not None:
            visits = [v for v in visits if v.day_of_week.lower() == str(day_of_week).lower()]
        if client_name is not None:
            visits = [v for v in visits if v.client_name.lower() == str(client_name).lower()]
        visits = sorted(visits, key=lambda v: (WEEKDAY_ORDER.index(v.day_of_week), v.start_time, v.visit_id))
        return {"visits": [v.model_dump() for v in visits]}

    @tool
    def get_visit(self, visit_id: str) -> dict:
        """Read a single visit's details.

        Args:
            visit_id: Visit id from list_visits.

        Returns:
            The visit with the given visit_id, or a workspace not_found error.
        """
        for v in self.config.visits:
            if v.visit_id == visit_id:
                return {"visit": v.model_dump()}
        return {"error": "not_found", "message": "Visit not found."}

    @tool
    def get_class_details(self) -> dict:
        """Read the SCC NAA 100 evening class catalog entry.

        Returns:
            The Spring 2026 evening session class offer.
        """
        return {"class": self.config.class_offer.model_dump()}

    @tool
    def get_tuition_support_policy(self) -> dict:
        """Read whether CareFirst offers tuition support and its limits.

        Returns:
            The CareFirst Tuition Support Policy.
        """
        return {"policy": self.config.tuition_policy.model_dump()}

    @tool
    def get_followup_dashboard(self) -> dict:
        """Verify the entire follow-up state.

        Returns:
            A workspace summary with the current date, reminder, contacts,
            company, deals by pipeline, class conflicts, policy summary, and
            derived next actions.
        """
        task = self.config.tasks.get("t-2001")
        if task is None and self.config.tasks:
            task = sorted(self.config.tasks.values(), key=lambda t: t.id)[0]
        reminder = None
        if task is not None:
            millis = task.properties.get("hs_timestamp", "0") or "0"
            reminder = {
                "task_id": task.id,
                "due": _et_iso_from_millis(millis),
                "status": task.properties.get("hs_task_status"),
                "priority": task.properties.get("hs_task_priority"),
                "body": task.properties.get("hs_task_body"),
            }

        contacts = []
        for c in sorted(self.config.contacts.values(), key=lambda c: c.id):
            if c.archived:
                continue
            contacts.append({
                "id": c.id,
                "name": f"{c.properties.get('firstname', '')} {c.properties.get('lastname', '')}".strip(),
                "jobtitle": c.properties.get("jobtitle"),
                "phone": c.properties.get("phone"),
            })

        company = None
        companies = sorted(self.config.companies.values(), key=lambda c: c.id)
        if companies:
            c = companies[0]
            company = {"id": c.id, "name": c.properties.get("name"), "domain": c.properties.get("domain")}

        deals = {"shift_change": [], "tuition_support": []}
        for d in sorted(self.config.deals.values(), key=lambda d: (d.properties.get("createdate", ""), d.id), reverse=True):
            if d.archived:
                continue
            pipe_id = d.properties.get("pipeline")
            if pipe_id not in self.config.pipelines:
                continue
            stage = next((s for s in self.config.pipelines[pipe_id].stages if s.id == d.properties.get("dealstage")), None)
            if stage is None or stage.isClosed:
                continue
            key = "shift_change" if pipe_id == "pipeline_shift" else ("tuition_support" if pipe_id == "pipeline_tuition" else None)
            if key is None:
                continue
            deals[key].append({
                "id": d.id,
                "dealname": d.properties.get("dealname"),
                "stage": d.properties.get("dealstage"),
            })

        cls = self.config.class_offer
        class_summary = {
            "course_code": cls.course_code,
            "session": cls.session_label,
            "start_date": cls.start_date,
            "end_date": cls.end_date,
            "meeting": f"{cls.meeting_days} {cls.meeting_start_time}-{cls.meeting_end_time}",
            "registration_deadline": cls.registration_deadline,
        }

        policy = self.config.tuition_policy
        policy_summary = {
            "offers_tuition_support": True,
            "max_reimbursement": policy.max_reimbursement,
            "pre_approval_required": policy.pre_approval_required,
        }

        tuition_inconsistencies = []
        for d in sorted(self.config.deals.values(), key=lambda d: (d.properties.get("createdate", ""), d.id), reverse=True):
            if d.archived or d.properties.get("pipeline") != "pipeline_tuition":
                continue
            reasons = []
            try:
                reimb = float(d.properties.get("hc_reimbursement_amount", "0") or "0")
            except (TypeError, ValueError):
                reimb = 0.0
            try:
                cost = float(d.properties.get("hc_course_cost", "0") or "0")
            except (TypeError, ValueError):
                cost = 0.0
            if reimb > 750:
                reasons.append("hc_reimbursement_amount exceeds the $750 maximum")
            if cost and reimb > cost:
                reasons.append("hc_reimbursement_amount exceeds hc_course_cost")
            if reasons:
                tuition_inconsistencies.append({
                    "id": d.id,
                    "dealname": d.properties.get("dealname"),
                    "stage": d.properties.get("dealstage"),
                    "reasons": reasons,
                })

        if task is not None:
            weekday, month, day = _et_parts(task.properties.get("hs_timestamp", "0") or "0")
            call_action = (
                f"Call Dana Reyes on {weekday} {month}/{day} to request the shift change "
                "and ask for the tuition support pre-approval form"
            )
        else:
            call_action = "Call Dana Reyes to request the shift change and ask for the tuition support pre-approval form"
        next_actions = [
            call_action,
            "Create a Shift Change deal for Margaret T. weeknight visits",
            f"Create a Tuition Support deal (pre-approval) before the {cls.registration_deadline} registration deadline",
        ]

        return {
            "current_date": self.config.current_time,
            "reminder": reminder,
            "contacts": contacts,
            "company": company,
            "deals": deals,
            "class": class_summary,
            "class_conflicts": self._class_conflicts(),
            "tuition_policy": policy_summary,
            "tuition_inconsistencies": tuition_inconsistencies,
            "next_actions": next_actions,
        }


TOOL_CLASS = CareFirstHomeHealthCRM
