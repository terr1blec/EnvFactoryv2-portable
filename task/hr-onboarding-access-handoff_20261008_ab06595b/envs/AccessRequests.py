"""AccessRequests — the enterprise access-request and approval system of record.

This environment owns submitted access requests, their requested-role line items,
approval decisions and the request_id.  It references employee_id from the HR
projection without defining it, routes approvals to line managers and role owners,
and publishes an outbox ApprovalEvent (CloudEvents 1.0) that is delivered
idempotently to the identity console's approval intake.

It deliberately owns no grants: an approved request proves only that a decision
exists, and a delivery receipt proves only that the decision was transferred.

State-change discipline: every tool validates its complete request first and only
then reconciles the lazy approval-window rules and writes.  A call that is refused
(unknown id, malformed input, policy refusal at submission, undecidable approval)
returns an Okta-shaped error envelope and leaves the state byte-for-byte unchanged.
A submission the policy does not accept — unknown employee, request on behalf not
allowed, entry outside the requester's segments, deprecated or retired entry,
terminated employee GRANT/MODIFY, employee on leave GRANT, no resolvable approver,
or any malformed field — is refused rather than recorded.
"""

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------

def _parse_ts(value: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 UTC timestamp, returning None when unparseable."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _fmt_ts(moment: datetime) -> str:
    """Render a datetime as an ISO-8601 UTC string."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _add_days(value: str, days: int) -> str:
    """Return an ISO-8601 timestamp shifted by whole days."""
    parsed = _parse_ts(value)
    if parsed is None:
        return value
    return _fmt_ts(parsed + timedelta(days=days))


def _uuid_like(number: int) -> str:
    """Deterministically build a UUID-v4 shaped identifier from a counter."""
    digits = f"{number:032x}"
    return f"{digits[0:8]}-{digits[8:12]}-4{digits[13:16]}-8{digits[17:20]}-{digits[20:32]}"


def _entry_id_for(role_id: str) -> str:
    """Deterministic 20-character catalogue entry id (cen + 17 alnum)."""
    return "cen" + hashlib.sha1(role_id.encode("utf-8")).hexdigest()[:17]


# ---------------------------------------------------------------------------
# static reference data
# ---------------------------------------------------------------------------

DEPARTMENTS = [
    "Finance", "Human Resources", "IT Operations", "Security", "Engineering",
    "Sales", "Legal", "Data Platform", "Customer Support", "Marketing",
    "Procurement", "Facilities",
]

APPLICATIONS = [
    "Okta", "AWS", "Salesforce", "SAP", "Snowflake", "ServiceNow", "Workday",
    "GitHub", "Jira", "Confluence", "NetSuite", "Tableau",
]

REQUEST_STATUSES = [
    "SUBMITTED", "PENDING_APPROVAL", "APPROVED", "PARTIALLY_APPROVED",
    "DENIED", "REJECTED", "CANCELED", "EXPIRED",
]

ITEM_STATUSES = [
    "PENDING", "WAITING", "APPROVED", "DENIED", "CANCELED", "EXPIRED", "REJECTED",
]

APPROVAL_STATUSES = [
    "PENDING", "WAITING", "APPROVED", "DENIED", "REASSIGNED", "CANCELED", "EXPIRED",
]

REQUEST_TYPES = ["GRANT_ACCESS", "REVOKE_ACCESS", "MODIFY_ACCESS"]
ACCESS_TYPES = ["GRANT", "REVOKE", "MODIFY"]
RESOURCE_TYPES = ["ROLE", "ACCESS_PROFILE", "ENTITLEMENT"]
RISK_LEVELS = ["low", "medium", "high", "critical"]
EMPLOYMENT_STATUSES = ["active", "leave", "terminated"]
ENTRY_STATUSES = ["enabled", "deprecated", "retired"]
URGENCIES = ["LOW", "NORMAL", "HIGH"]
APPROVER_TYPES = ["manager", "role_owner", "manager_then_role_owner"]

TERMINAL_REQUEST_STATUSES = (
    "APPROVED", "PARTIALLY_APPROVED", "DENIED", "REJECTED", "CANCELED", "EXPIRED",
)

AUDIT_EVENT_TYPES = [
    "REQUEST_SUBMITTED", "ITEM_ADDED", "ITEM_REJECTED", "APPROVAL_CREATED",
    "APPROVAL_ACTIVATED", "APPROVAL_DECIDED", "APPROVAL_ESCALATED",
    "APPROVAL_REASSIGNED", "REQUEST_RESOLVED", "EVENT_EMITTED",
    "EVENT_DELIVERY_FAILED", "EVENT_DELIVERED", "REQUEST_CANCELED",
    "REQUEST_EXPIRED",
]

REASON_CODES = [
    ("ALL_ITEMS_APPROVED", "All items approved", "Every requested item was approved."),
    ("PARTIAL_APPROVAL", "Partial approval", "Some requested items were approved and others were not."),
    ("ITEMS_DENIED", "Items denied", "Every requested item was denied."),
    ("REQUEST_WITHDRAWN", "Request withdrawn", "The requester or an admin withdrew the request before any decision."),
    ("APPROVAL_WINDOW_EXPIRED", "Approval window expired", "The approval window elapsed before the request was decided."),
    ("DUPLICATE_OPEN_REQUEST", "Duplicate of an open request", "Another non-terminal request from this employee already covers the same entry and access type."),
    ("NOT_IN_SEGMENT", "Requester not in segment", "No access-request segment membership grants this catalogue entry to the requester."),
    ("ROLE_NOT_REQUESTABLE", "Entry not requestable", "The catalogue entry has been retired and cannot be requested."),
    ("ROLE_DEPRECATED", "Entry deprecated", "The catalogue entry is deprecated and is always refused at submission."),
    ("EMPLOYEE_NOT_ACTIVE", "Employee not active", "The employee is on leave, so GRANT access cannot be requested."),
    ("EMPLOYEE_TERMINATED", "Employee terminated", "The employee has been terminated, so GRANT or MODIFY access cannot be requested."),
    ("REQUEST_ON_BEHALF_NOT_ALLOWED", "Request on behalf not allowed", "The submitter is neither the employee, their manager, nor an admin."),
    ("DURATION_EXCEEDS_MAX", "Duration exceeds maximum", "The requested duration is beyond the catalogue entry's maximum."),
    ("JUSTIFICATION_REQUIRED", "Justification required", "This catalogue entry requires an item-level justification of at least 10 characters."),
    ("FORM_INSTANCE_REQUIRED", "Required form not completed", "The catalogue entry defines a form and no form_instance_id was supplied."),
    ("NO_APPROVER_FOUND", "No approver could be resolved", "The HR management chain yielded no active approver for this employee."),
]

_STATUS_LABELS = {
    "SUBMITTED": "Submitted",
    "PENDING_APPROVAL": "Pending approval",
    "APPROVED": "Approved",
    "PARTIALLY_APPROVED": "Partially approved",
    "DENIED": "Denied",
    "REJECTED": "Rejected at submission",
    "CANCELED": "Canceled",
    "EXPIRED": "Expired",
    "PENDING": "Pending",
    "WAITING": "Not yet requested",
    "REASSIGNED": "Reassigned",
}

_TYPE_LABELS = {
    "GRANT_ACCESS": "Grant access",
    "REVOKE_ACCESS": "Revoke access",
    "MODIFY_ACCESS": "Modify access",
    "GRANT": "Grant",
    "REVOKE": "Revoke",
    "MODIFY": "Modify",
}

# (role_id, display_name, application, risk, privileged, requires_approval,
#  approver_type, owner, default_days, max_days, requires_justification, form_id,
#  segment_ids)
_ROLE_SEED = [
    ("rol-fin-approver", "Finance Approver", "SAP", "medium", False, True, "manager", None, 90, 365, False, None, ["seg-finance", "seg-finance-managers"]),
    ("rol-sfdc-full", "Salesforce CRM Full License", "Salesforce", "medium", False, True, "manager", None, 90, 365, False, None, ["seg-all-employees"]),
    ("rol-sfdc-readonly", "Salesforce CRM Read-Only", "Salesforce", "low", False, False, "manager", None, 180, 365, False, None, ["seg-all-employees"]),
    ("rol-aws-prod-deploy", "Production Deploy", "AWS", "critical", True, True, "manager_then_role_owner", "702001", 21, 21, True, None, ["seg-engineering", "seg-security-privileged"]),
    ("rol-snowflake-analyst", "Snowflake Analyst", "Snowflake", "high", False, True, "manager", None, 90, 365, False, None, ["seg-data-platform", "seg-finance"]),
    ("rol-snow-admin", "ServiceNow Admin", "ServiceNow", "high", True, True, "manager_then_role_owner", "702001", 90, 365, True, None, ["seg-it-operations", "seg-security-privileged"]),
    ("rol-wd-reports", "Workday HR Reports", "Workday", "high", False, True, "manager", None, 90, 365, False, None, ["seg-hr"]),
    ("rol-gh-org-owner", "GitHub Org Owner", "GitHub", "critical", True, True, "manager_then_role_owner", "702001", 14, 14, True, None, ["seg-engineering", "seg-security-privileged"]),
    ("rol-jira-admin", "Jira Project Admin", "Jira", "low", False, False, "manager", None, 365, 730, False, None, ["seg-it-operations", "seg-engineering"]),
    ("rol-jira-member", "Jira Project Member", "Jira", "low", False, False, "manager", None, 365, 730, False, None, ["seg-all-employees"]),
    ("rol-okta-app-admin", "Okta App Admin", "Okta", "critical", True, True, "manager_then_role_owner", "702001", 90, 365, True, None, ["seg-it-operations", "seg-security-privileged"]),
    ("rol-legal-contracts", "Contract Repository Editor", "NetSuite", "medium", False, True, "manager", None, 90, 365, False, None, ["seg-legal"]),
    ("rol-proc-buyer", "Procurement Buyer", "NetSuite", "high", False, True, "manager", None, 90, 365, False, None, ["seg-procurement"]),
    ("rol-dp-readonly", "Data Platform Read-Only", "Snowflake", "low", False, False, "manager", None, 180, 365, False, None, ["seg-all-employees"]),
    ("rol-mkt-analytics", "Marketing Analytics Viewer", "Tableau", "low", False, False, "manager", None, 180, 365, False, None, ["seg-all-employees"]),
    ("rol-cs-console", "Support Console Agent", "ServiceNow", "medium", False, True, "manager", None, 90, 365, False, None, ["seg-all-employees"]),
]

_ROLE_NAMES = {row[0]: row[1] for row in _ROLE_SEED}
_ROLE_APPS = {row[0]: row[2] for row in _ROLE_SEED}

# (employee_id, user_name, display_name, given, family, department, job_title,
#  cost_center, division, level, manager_id, status, hire_date, termination)
_EMPLOYEE_SEED = [
    ("701984", "bjensen@acme.example", "Barbara Jensen", "Barbara", "Jensen", "Finance", "Finance Analyst", "CC-1042", "Finance", 1, "701990", "active", "2024-03-04T00:00:00Z", None),
    ("701985", "mhill@acme.example", "Marcus Hill", "Marcus", "Hill", "Engineering", "Software Engineer", "CC-2010", "Engineering", 1, "701991", "active", "2023-06-12T00:00:00Z", None),
    ("701986", "praman@acme.example", "Priya Raman", "Priya", "Raman", "Security", "Security Engineer", "CC-3010", "Security", 1, "701991", "active", "2022-11-01T00:00:00Z", None),
    ("701987", "tokafor@acme.example", "Tom Okafor", "Tom", "Okafor", "Sales", "Account Executive", "CC-4010", "Sales", 1, "701992", "active", "2023-02-20T00:00:00Z", None),
    ("701988", "eduarte@acme.example", "Elena Duarte", "Elena", "Duarte", "Human Resources", "HR Business Partner", "CC-5010", "Human Resources", 1, "701992", "active", "2021-09-15T00:00:00Z", None),
    ("701989", "swhitfield@acme.example", "Sam Whitfield", "Sam", "Whitfield", "IT Operations", "Systems Administrator", "CC-6010", "IT Operations", 1, "701991", "leave", "2020-01-06T00:00:00Z", None),
    ("701990", "nkapoor@acme.example", "Nisha Kapoor", "Nisha", "Kapoor", "Finance", "Finance Director", "CC-1040", "Finance", 3, "701993", "active", "2019-05-01T00:00:00Z", None),
    ("701991", "dlindqvist@acme.example", "David Lindqvist", "David", "Lindqvist", "Engineering", "Engineering Director", "CC-2011", "Engineering", 3, "701993", "active", "2018-08-20T00:00:00Z", None),
    ("701992", "atanaka@acme.example", "Aiko Tanaka", "Aiko", "Tanaka", "Sales", "Sales Director", "CC-4011", "Sales", 3, "701993", "active", "2019-01-14T00:00:00Z", None),
    ("701993", "rowusu@acme.example", "Robert Owusu", "Robert", "Owusu", "IT Operations", "VP Operations", "CC-6011", "IT Operations", 4, None, "active", "2016-04-04T00:00:00Z", None),
    ("701994", "cwu@acme.example", "Chen Wu", "Chen", "Wu", "Data Platform", "Data Engineer", "CC-7010", "Data Platform", 1, "701991", "active", "2023-10-02T00:00:00Z", None),
    ("701995", "lmendes@acme.example", "Laura Mendes", "Laura", "Mendes", "Legal", "Counsel", "CC-8010", "Legal", 1, "701993", "active", "2021-03-15T00:00:00Z", None),
    ("701996", "ydemir@acme.example", "Yusuf Demir", "Yusuf", "Demir", "Procurement", "Procurement Specialist", "CC-9010", "Procurement", 1, "701990", "active", "2022-07-11T00:00:00Z", None),
    ("701997", "hsuzuki@acme.example", "Hana Suzuki", "Hana", "Suzuki", "Customer Support", "Support Engineer", "CC-1101", "Customer Support", 1, "701987", "active", "2024-01-08T00:00:00Z", None),
    ("701998", "pnovak@acme.example", "Peter Novak", "Peter", "Novak", "Engineering", "Site Reliability Engineer", "CC-2012", "Engineering", 1, "701991", "active", "2023-04-17T00:00:00Z", None),
    ("701999", "gadeyemi@acme.example", "Grace Adeyemi", "Grace", "Adeyemi", "Security", "Security Analyst", "CC-3011", "Security", 1, "701986", "active", "2024-05-06T00:00:00Z", None),
    ("702000", "loconnell@acme.example", "Liam O'Connell", "Liam", "O'Connell", "Marketing", "Marketing Manager", "CC-1201", "Marketing", 2, "701992", "terminated", "2020-10-19T00:00:00Z", "2026-08-14T00:00:00Z"),
    ("702001", "srossi@acme.example", "Sofia Rossi", "Sofia", "Rossi", "Engineering", "Platform Owner", "CC-2013", "Engineering", 2, "701991", "active", "2019-11-25T00:00:00Z", None),
]

_SEGMENT_SEED = [
    ("seg-all-employees", "All employees", "Catch-all segment matching every employee.", {}),
    ("seg-finance", "Finance", "Finance department members.", {"departments": ["Finance"]}),
    ("seg-finance-managers", "Finance managers", "Finance people leaders.", {"departments": ["Finance"], "management_level_min": 2}),
    ("seg-hr", "Human Resources", "HR department members.", {"departments": ["Human Resources"]}),
    ("seg-it-operations", "IT Operations", "IT operations department members.", {"departments": ["IT Operations"]}),
    ("seg-security-privileged", "Security privileged", "Security department members.", {"departments": ["Security"]}),
    ("seg-engineering", "Engineering", "Engineering department members.", {"departments": ["Engineering"]}),
    ("seg-engineering-managers", "Engineering managers", "Engineering people leaders.", {"departments": ["Engineering"], "management_level_min": 2}),
    ("seg-sales", "Sales", "Sales department members.", {"departments": ["Sales"]}),
    ("seg-legal", "Legal", "Legal department members.", {"departments": ["Legal"]}),
    ("seg-data-platform", "Data Platform", "Data platform department members.", {"departments": ["Data Platform"]}),
    ("seg-procurement", "Procurement", "Procurement department members.", {"departments": ["Procurement"]}),
]


# ---------------------------------------------------------------------------
# Pydantic v2 database schema
# ---------------------------------------------------------------------------

class Employee(BaseModel):
    """Read-only HR projection record (owned by hr-records, referenced here)."""
    employee_id: str = Field(..., description="6-digit numeric HR identity key, unique and immutable")
    user_name: str = Field(default="", description="Login identifier, unique")
    display_name: str = Field(default="", description="Display name, max 256")
    given_name: str = Field(default="", description="Given name, max 64")
    family_name: str = Field(default="", description="Family name, max 64")
    work_email: str = Field(default="", description="Primary SMTP-shaped address")
    department: str = Field(default="", description="Department lookup value driving segment membership")
    job_title: str = Field(default="", description="Job title, max 128")
    cost_center: str = Field(default="", description="SCIM enterprise-user costCenter, max 16")
    division: str = Field(default="", description="SCIM enterprise-user division, max 64")
    organization: str = Field(default="Acme", description="SCIM enterprise-user organization, max 64")
    management_level: int = Field(default=1, ge=0, description="1 IC, 2 manager, 3 director, 4 VP+")
    manager_id: Optional[str] = Field(default=None, description="FK employee_id of the manager; null at the top of the org")
    manager_display_name: Optional[str] = Field(default=None, description="Derived echo of the manager's display name")
    employment_status: str = Field(default="active", description="active | leave | terminated")
    hire_date: str = Field(default="", description="ISO-8601 UTC start date")
    termination_date: Optional[str] = Field(default=None, description="ISO-8601 UTC offboarding date, null while employed")
    source_system: str = Field(default="hr-records", description="Always hr-records; makes the ownership boundary explicit")
    synced_at: str = Field(default="", description="ISO-8601 UTC of the last HR sync")


class MembershipCriteria(BaseModel):
    """AND across keys, OR inside lists; an empty criteria set matches everyone."""
    departments: List[str] = Field(default=[], description="Allowed departments (OR)")
    job_title_contains: List[str] = Field(default=[], description="Case-insensitive job-title substrings (OR)")
    management_level_min: Optional[int] = Field(default=None, ge=0, description="Minimum management level")
    employment_statuses: List[str] = Field(default=[], description="Allowed employment statuses (OR)")


class RequestSegment(BaseModel):
    """SailPoint-style access-request segment scoping the requestable catalogue."""
    segment_id: str = Field(..., description="Segment key of the form seg-<slug>, unique")
    display_name: str = Field(default="", description="Segment name")
    description: str = Field(default="", description="Purpose of the segment, max 500")
    membership_criteria: MembershipCriteria = Field(default_factory=MembershipCriteria, description="AND across keys, OR inside lists")
    is_default: bool = Field(default=False, description="True for the catch-all seg-all-employees")
    created_at: str = Field(default="", description="ISO-8601 UTC bookkeeping")


class RequestableRole(BaseModel):
    """Catalogue entry: the only thing that may be requested."""
    entry_id: str = Field(..., description="20-char catalogue entry id (cen + 17 alnum), unique")
    role_id: str = Field(..., description="Role identifier in the downstream identity system")
    display_name: str = Field(default="", description="Requestable name, max 128")
    description: str = Field(default="", description="What the role grants, max 1000")
    application: str = Field(default="", description="Target application lookup value")
    resource_type: str = Field(default="ROLE", description="ROLE | ACCESS_PROFILE | ENTITLEMENT")
    risk_level: str = Field(default="low", description="low | medium | high | critical")
    is_privileged: bool = Field(default=False, description="True forces a per-item justification of at least 10 characters")
    requires_approval: bool = Field(default=True, description="False means the item auto-approves at submission when eligible")
    approver_type: str = Field(default="manager", description="manager | role_owner | manager_then_role_owner")
    owner_employee_id: Optional[str] = Field(default=None, description="FK employee_id; required when approver_type is not manager")
    default_duration_days: int = Field(default=90, ge=1, le=730, description="Applied when the item supplies neither duration nor dates")
    max_duration_days: int = Field(default=365, ge=1, le=730, description="Hard ceiling on requested duration")
    requires_justification: bool = Field(default=False, description="True forces a per-item justification")
    form_id: Optional[str] = Field(default=None, description="Form definition; when set every GRANT item must carry form_instance_id")
    segment_ids: List[str] = Field(default=[], description="Segments whose members may request this entry")
    status: str = Field(default="enabled", description="enabled | deprecated | retired")
    created_at: str = Field(default="", description="ISO-8601 UTC bookkeeping")
    modified_at: str = Field(default="", description="ISO-8601 UTC bookkeeping")


class RequestItem(BaseModel):
    """One requested role line: the unit approved or denied."""
    item_id: str = Field(..., description="Line identifier, itm- + 6 digits, unique")
    number: str = Field(default="", description="Read-only human number, RITM + 7 digits")
    request_id: str = Field(..., description="FK to the parent AccessRequest")
    entry_id: str = Field(..., description="FK RequestableRole.entry_id requested")
    role_id: str = Field(default="", description="Copied from the entry; carried in the event and the receipt")
    role_display_name: str = Field(default="", description="Copied from the entry for event readability")
    application: str = Field(default="", description="Copied from the entry")
    access_type: str = Field(default="GRANT", description="GRANT | REVOKE | MODIFY")
    status: str = Field(default="PENDING", description="PENDING | WAITING | APPROVED | DENIED | CANCELED | EXPIRED | REJECTED")
    duration_days: int = Field(default=90, ge=0, description="Requested access duration in days")
    start_date: Optional[str] = Field(default=None, description="ISO-8601 UTC intended access start")
    end_date: Optional[str] = Field(default=None, description="ISO-8601 UTC intended sunset")
    justification: Optional[str] = Field(default=None, description="10-2000 chars; required when the entry requires it or is privileged")
    form_instance_id: Optional[str] = Field(default=None, description="Required for a GRANT item whose entry sets form_id")
    duplicate_of_item_id: Optional[str] = Field(default=None, description="Set when the item was auto-canceled as a duplicate")


class ApprovalTask(BaseModel):
    """The approver's inbox item: one task per item per approval level."""
    approval_id: str = Field(..., description="apr- + UUID v4, unique")
    request_id: str = Field(..., description="FK to the AccessRequest")
    item_id: str = Field(..., description="FK to the RequestItem being approved")
    approver_employee_id: str = Field(..., description="FK employee_id resolved from the entry and the HR manager chain")
    approver_display_name: str = Field(default="", description="Derived inbox rendering")
    approver_type: str = Field(default="manager", description="manager | manager_delegate | role_owner | escalation | admin")
    sequence: int = Field(default=1, ge=1, description="1 for first level, 2 for the manager_then_role_owner second step")
    status: str = Field(default="PENDING", description="PENDING | WAITING | APPROVED | DENIED | REASSIGNED | CANCELED | EXPIRED")
    created: str = Field(default="", description="ISO-8601 UTC task creation")
    activated_at: Optional[str] = Field(default=None, description="ISO-8601 UTC activation, null while a later sequence waits")
    due_at: Optional[str] = Field(default=None, description="Derived: activated_at + 7 days")
    escalation_level: int = Field(default=0, ge=0, le=1, description="0-1; exactly one escalation is permitted per task")
    escalated_from_employee_id: Optional[str] = Field(default=None, description="Set when the task was auto-escalated")
    reassigned_from_employee_id: Optional[str] = Field(default=None, description="Set by delegation")
    decided_at: Optional[str] = Field(default=None, description="ISO-8601 UTC decision time, null while undecided")
    decided_by_employee_id: Optional[str] = Field(default=None, description="FK employee_id of the deciding actor")
    decision_comment: Optional[str] = Field(default=None, description="10-1000 chars; required on reject")


class HandoffInfo(BaseModel):
    """Read-only summary of the request's outbox handoff state."""
    event_id: str = Field(..., description="The ApprovalEvent emitted for the request")
    delivery_status: str = Field(default="PENDING", description="PENDING | DELIVERED | FAILED")
    delivered_at: Optional[str] = Field(default=None, description="Success time, null while undelivered")
    target: str = Field(default="identity-console-access-approval-intake", description="Registered delivery target name")
    intake_reference: Optional[str] = Field(default=None, description="Populated only once a delivery receipt exists")


class AccessRequest(BaseModel):
    """Owned aggregate root: the submitted request, its resolution and handoff.

    By design this record holds no grant, assignment or provisioned field.
    """
    request_id: str = Field(..., description="Immutable primary key, 20 chars (req + 17 alnum); the handoff key")
    number: str = Field(default="", description="Read-only unique human number, REQ + 7 digits")
    request_type: str = Field(default="GRANT_ACCESS", description="GRANT_ACCESS | REVOKE_ACCESS | MODIFY_ACCESS")
    status: str = Field(default="SUBMITTED", description="SUBMITTED | PENDING_APPROVAL | APPROVED | PARTIALLY_APPROVED | DENIED | REJECTED | CANCELED | EXPIRED")
    requested_for_employee_id: str = Field(..., description="FK employee_id the access is for; carried as employee_id in the event")
    requested_for_name: str = Field(default="", description="Derived echo of the HR display name")
    requested_by_employee_id: str = Field(..., description="FK employee_id of the submitter")
    requested_by_type: str = Field(default="SELF", description="SELF | MANAGER | ADMIN | SERVICE")
    justification: str = Field(default="", description="Request-level business justification, 10-2000 chars")
    ticket_number: Optional[str] = Field(default=None, description="Nullable change/ticket reference, max 40")
    urgency: str = Field(default="NORMAL", description="LOW | NORMAL | HIGH; HIGH shortens approval_due_at to 2 days")
    created: str = Field(default="", description="ISO-8601 UTC creation time")
    last_updated: str = Field(default="", description="ISO-8601 UTC of the last mutation")
    last_updated_by: str = Field(default="", description="FK employee_id of the last actor")
    approval_due_at: str = Field(default="", description="Derived: created + 7 days, or + 2 days when urgency is HIGH")
    expires_at: str = Field(default="", description="Derived: created + 14 days; the approval window")
    resolved: Optional[str] = Field(default=None, description="ISO-8601 UTC of the first terminal transition")
    resolution_reason: Optional[str] = Field(default=None, description="Nullable reason_code explaining the resolution")
    requested_item_count: int = Field(default=0, ge=0, description="Read-only count of line items")
    approved_item_count: int = Field(default=0, ge=0, description="Read-only count of APPROVED items")
    denied_item_count: int = Field(default=0, ge=0, description="Read-only count of denied or rejected items")
    handoff: Optional[HandoffInfo] = Field(default=None, description="Read-only handoff block; null until an event is emitted")
    idempotency_key: Optional[str] = Field(default=None, description="Optional client retry key, max 64 chars")


class DeliveryAttempt(BaseModel):
    """Append-only audit of one delivery attempt."""
    attempt: int = Field(..., ge=1, description="1-based attempt number")
    attempted_at: str = Field(default="", description="ISO-8601 UTC of the attempt")
    outcome: str = Field(default="SUCCESS", description="SUCCESS | FAILED")
    target: Optional[str] = Field(default=None, description="Delivery target used for this attempt")
    http_status: Optional[int] = Field(default=None, ge=0, description="Transport status when available")
    error_code: Optional[str] = Field(default=None, description="Failure code such as TARGET_UNAVAILABLE")


class DeliveryReceipt(BaseModel):
    """Proof of transfer and of the boundary: no provisioning happened."""
    receipt_id: str = Field(..., description="rcpt- + 12 hex")
    intake_reference: str = Field(default="", description="intake- + 8 hex, the console intake's own record id")
    target: str = Field(default="identity-console-access-approval-intake", description="Receiving target name")
    received_at: str = Field(default="", description="ISO-8601 UTC intake time")
    stored_request_id: str = Field(default="", description="Echo of the request_id as stored by the intake")
    stored_employee_id: str = Field(default="", description="Echo of the transferred employee_id")
    stored_approved_role_ids: List[str] = Field(default=[], description="Echo of the approved role_id values")
    intake_status: str = Field(default="RECEIVED", description="RECEIVED | REJECTED_ALREADY_PRESENT")
    provisioning_effect: str = Field(default="none", description="Always none: the intake stores evidence only")
    idempotency_key: str = Field(default="", description="Dedupe key of the transfer, defaulting to the event payload key")
    replayed: bool = Field(default=False, description="True when an idempotent re-delivery returned the original receipt")


class ApprovedRole(BaseModel):
    """One approved role transferred in the event payload."""
    entry_id: str = Field(..., description="Catalogue entry id of the approved item")
    role_id: str = Field(..., description="Downstream role id of the approved item")
    role_display_name: str = Field(default="", description="Readable role name")
    application: str = Field(default="", description="Target application")
    access_type: str = Field(default="GRANT", description="GRANT | REVOKE | MODIFY")
    duration_days: int = Field(default=90, ge=0, description="Approved duration in days")
    start_date: Optional[str] = Field(default=None, description="Intended access start")
    end_date: Optional[str] = Field(default=None, description="Intended access end")


class DeniedRole(BaseModel):
    """One denied role recorded for completeness."""
    entry_id: str = Field(..., description="Catalogue entry id of the denied item")
    role_id: str = Field(..., description="Downstream role id of the denied item")
    reason: str = Field(default="ITEMS_DENIED", description="Reason code for the denial")


class EventData(BaseModel):
    """CloudEvents payload carrying request_id, employee_id and the approved roles."""
    schema_version: str = Field(default="1.0", description="Payload contract version")
    request_id: str = Field(..., description="Equals the envelope subject")
    number: str = Field(default="", description="Human request number")
    employee_id: str = Field(..., description="The HR identity key transferred to the console")
    manager_id: Optional[str] = Field(default=None, description="Approver of record")
    decision: str = Field(default="APPROVED", description="APPROVED | PARTIALLY_APPROVED")
    approved_roles: List[ApprovedRole] = Field(default=[], description="The approved roles the console may provision")
    denied_roles: List[DeniedRole] = Field(default=[], description="Denied items, for completeness")
    decided_at: str = Field(default="", description="ISO-8601 UTC resolution time")
    approved_by: List[str] = Field(default=[], description="Employee ids of everyone who approved")
    ticket_number: Optional[str] = Field(default=None, description="Correlates with the ticketing system")
    idempotency_key: str = Field(default="", description="Stable dedupe key for at-least-once delivery")


class ApprovalEvent(BaseModel):
    """Outbox record: the only outbound channel of this system."""
    event_id: str = Field(..., description="evt- + UUID v4; CloudEvents id, immutable")
    specversion: str = Field(default="1.0", description="Always 1.0")
    type: str = Field(default="com.acme.iga.access-request.approved.v1", description="CloudEvents type")
    source: str = Field(default="https://access-requests.acme.example", description="CloudEvents source")
    subject: str = Field(..., description="Always the request_id")
    time: str = Field(default="", description="ISO-8601 UTC, equal to the request's resolved time")
    datacontenttype: str = Field(default="application/json", description="CloudEvents datacontenttype")
    data: EventData = Field(..., description="Payload with request_id, employee_id and approved roles")
    delivery_status: str = Field(default="PENDING", description="PENDING | DELIVERED | FAILED")
    delivery_target: str = Field(default="identity-console-access-approval-intake", description="Named target from the delivery_target table")
    delivery_attempts: List[DeliveryAttempt] = Field(default=[], description="Append-only audit of every attempt, successes and failures alike")
    delivered_at: Optional[str] = Field(default=None, description="Success time, null until delivered")
    receipts: Dict[str, DeliveryReceipt] = Field(default={}, description="Successful DeliveryReceipt per delivery target; each target is transferred at most once")


class AuditDetail(BaseModel):
    """Small typed payload attached to one audit entry."""
    item_count: Optional[int] = Field(default=None, ge=0, description="Number of items submitted")
    request_type: Optional[str] = Field(default=None, description="Request type recorded at submission")
    item_id: Optional[str] = Field(default=None, description="Item the entry refers to")
    entry_id: Optional[str] = Field(default=None, description="Catalogue entry the entry refers to")
    reason: Optional[str] = Field(default=None, description="Reason code for a rejection")
    approval_id: Optional[str] = Field(default=None, description="Approval task the entry refers to")
    approver_employee_id: Optional[str] = Field(default=None, description="Approver recorded on the task")
    sequence: Optional[int] = Field(default=None, ge=0, description="Approval sequence level")
    decision: Optional[str] = Field(default=None, description="approve | reject")
    escalated_to_employee_id: Optional[str] = Field(default=None, description="Escalation target")
    reassigned_to_employee_id: Optional[str] = Field(default=None, description="Delegation target")
    status: Optional[str] = Field(default=None, description="Resulting status")
    resolution_reason: Optional[str] = Field(default=None, description="Resulting resolution reason code")
    event_id: Optional[str] = Field(default=None, description="Approval event id")
    attempt: Optional[int] = Field(default=None, ge=0, description="Delivery attempt number")
    target: Optional[str] = Field(default=None, description="Delivery target")
    http_status: Optional[int] = Field(default=None, ge=0, description="Transport status")
    error_code: Optional[str] = Field(default=None, description="Transport failure code")
    receipt_id: Optional[str] = Field(default=None, description="Delivery receipt id")
    intake_reference: Optional[str] = Field(default=None, description="Intake record reference")


class AuditEntry(BaseModel):
    """Append-only lifecycle ledger entry."""
    audit_id: str = Field(..., description="aud- + UUID v4")
    request_id: str = Field(..., description="FK to the AccessRequest")
    event_type: str = Field(..., description="One of the audit event types")
    actor_employee_id: str = Field(default="system", description="FK employee_id or the literal system")
    occurred_at: str = Field(default="", description="ISO-8601 UTC")
    detail: AuditDetail = Field(default_factory=AuditDetail, description="Small typed payload per event type")


class DeliveryTarget(BaseModel):
    """A registered, named delivery target."""
    code: str = Field(..., description="Target name used by deliver_approval_event")
    label: str = Field(default="", description="Human-readable label")
    enabled: bool = Field(default=True, description="Whether the target may be delivered to")
    description: str = Field(default="", description="What the target does")


class ApprovalWindowConfig(BaseModel):
    """Timing and sizing configuration for the approval window."""
    approval_due_days: int = Field(default=7, ge=1, description="Days until an approval is due")
    approval_due_days_high_urgency: int = Field(default=2, ge=1, description="Days until an approval is due when urgency is HIGH")
    request_expiry_days: int = Field(default=14, ge=1, description="Days until a pending request expires")
    max_escalations: int = Field(default=1, ge=0, description="Maximum escalations per task")
    max_delivery_attempts: int = Field(default=5, ge=1, description="Failed attempts before an event is frozen")
    max_items_per_request: int = Field(default=25, ge=1, description="Maximum line items per submission")


class Counters(BaseModel):
    """Runtime-owned monotonic counters used to derive deterministic identifiers."""
    request_seq: int = Field(default=0, ge=0, description="Last issued request sequence number")
    item_seq: int = Field(default=0, ge=0, description="Last issued item sequence number")
    approval_seq: int = Field(default=0, ge=0, description="Last issued approval sequence number")
    event_seq: int = Field(default=0, ge=0, description="Last issued event sequence number")
    audit_seq: int = Field(default=0, ge=0, description="Last issued audit sequence number")
    receipt_seq: int = Field(default=0, ge=0, description="Last issued receipt sequence number")
    intake_seq: int = Field(default=0, ge=0, description="Last issued intake reference sequence number")


# ---------------------------------------------------------------------------
# deterministic seed data
# ---------------------------------------------------------------------------

def _employee_table() -> Dict[str, Employee]:
    """Raw employee projections (without the derived manager display name)."""
    out: Dict[str, Employee] = {}
    for row in _EMPLOYEE_SEED:
        (employee_id, user_name, display_name, given, family, department, title,
         cost_center, division, level, manager_id, status, hire_date, termination) = row
        out[employee_id] = Employee(
            employee_id=employee_id,
            user_name=user_name,
            display_name=display_name,
            given_name=given,
            family_name=family,
            work_email=user_name,
            department=department,
            job_title=title,
            cost_center=cost_center,
            division=division,
            organization="Acme",
            management_level=level,
            manager_id=manager_id,
            manager_display_name=None,
            employment_status=status,
            hire_date=hire_date,
            termination_date=termination,
            source_system="hr-records",
            synced_at="2026-08-24T06:00:00Z",
        )
    for key in sorted(out):
        employee = out[key]
        manager = out.get(employee.manager_id) if employee.manager_id else None
        employee.manager_display_name = manager.display_name if manager is not None else None
    return out


def _seed_employees() -> Dict[str, Employee]:
    """Seeded HR projection keyed by employee_id."""
    return _employee_table()


def _employee_name(employee_id: Optional[str]) -> str:
    """Derived display name for an employee id."""
    if not employee_id:
        return ""
    employee = _employee_table().get(employee_id)
    return employee.display_name if employee is not None else ""


def _seed_segments() -> Dict[str, RequestSegment]:
    """Seeded access-request segments keyed by segment_id."""
    out: Dict[str, RequestSegment] = {}
    for segment_id, display_name, description, criteria in _SEGMENT_SEED:
        out[segment_id] = RequestSegment(
            segment_id=segment_id,
            display_name=display_name,
            description=description,
            membership_criteria=MembershipCriteria(
                departments=list(criteria.get("departments", [])),
                job_title_contains=list(criteria.get("job_title_contains", [])),
                management_level_min=criteria.get("management_level_min"),
                employment_statuses=list(criteria.get("employment_statuses", [])),
            ),
            is_default=(segment_id == "seg-all-employees"),
            created_at="2026-08-01T00:00:00Z",
        )
    return out


def _seed_roles() -> Dict[str, RequestableRole]:
    """Seeded catalogue entries keyed by entry_id."""
    out: Dict[str, RequestableRole] = {}
    stamp = "2026-08-01T00:00:00Z"
    for row in _ROLE_SEED:
        (role_id, display_name, application, risk, privileged, requires_approval,
         approver_type, owner, default_days, max_days, req_just, form_id,
         segment_ids) = row
        entry_id = _entry_id_for(role_id)
        out[entry_id] = RequestableRole(
            entry_id=entry_id,
            role_id=role_id,
            display_name=display_name,
            description=f"{display_name} in {application}.",
            application=application,
            resource_type="ROLE",
            risk_level=risk,
            is_privileged=privileged,
            requires_approval=requires_approval,
            approver_type=approver_type,
            owner_employee_id=owner,
            default_duration_days=default_days,
            max_duration_days=max_days,
            requires_justification=req_just,
            form_id=form_id,
            segment_ids=list(segment_ids),
            status="enabled",
            created_at=stamp,
            modified_at=stamp,
        )
    return out


def _on_behalf_label(subject_id: str, actor_id: str) -> str:
    """Derive the requested_by_type label for seeded records."""
    if subject_id == actor_id:
        return "SELF"
    employee = _employee_table().get(subject_id)
    if employee is not None and employee.manager_id == actor_id:
        return "MANAGER"
    actor = _employee_table().get(actor_id)
    if actor is not None and actor.management_level >= 4:
        return "ADMIN"
    return "SERVICE"


def _seed_requests() -> Dict[str, AccessRequest]:
    """Seeded access requests keyed by request_id."""
    out: Dict[str, AccessRequest] = {}

    def add(index, status, subject, submitter, justification, created, resolved,
            reason, item_count, approved, denied, ticket=None, urgency="NORMAL",
            handoff=None, last_by=None):
        request_id = "req" + f"{index:017d}"
        out[request_id] = AccessRequest(
            request_id=request_id,
            number="REQ" + f"{10240 + index:07d}",
            request_type="GRANT_ACCESS",
            status=status,
            requested_for_employee_id=subject,
            requested_for_name=_employee_name(subject),
            requested_by_employee_id=submitter,
            requested_by_type=_on_behalf_label(subject, submitter),
            justification=justification,
            ticket_number=ticket,
            urgency=urgency,
            created=created,
            last_updated=resolved if resolved else created,
            last_updated_by=last_by if last_by else submitter,
            approval_due_at=_add_days(created, 2 if urgency == "HIGH" else 7),
            expires_at=_add_days(created, 14),
            resolved=resolved,
            resolution_reason=reason,
            requested_item_count=item_count,
            approved_item_count=approved,
            denied_item_count=denied,
            handoff=handoff,
            idempotency_key=None,
        )

    b1 = HandoffInfo(event_id="evt-" + _uuid_like(1), delivery_status="DELIVERED",
                     delivered_at="2026-08-11T10:20:00Z",
                     target="identity-console-access-approval-intake",
                     intake_reference="intake-" + f"{1:08x}")
    b2 = HandoffInfo(event_id="evt-" + _uuid_like(2), delivery_status="PENDING",
                     delivered_at=None,
                     target="identity-console-access-approval-intake",
                     intake_reference=None)
    b3 = HandoffInfo(event_id="evt-" + _uuid_like(3), delivery_status="FAILED",
                     delivered_at=None,
                     target="identity-console-access-approval-intake",
                     intake_reference=None)

    add(1, "APPROVED", "701985", "701985",
        "Platform migration access needed for the sales tooling rollout.",
        "2026-08-10T09:00:00Z", "2026-08-11T10:15:00Z", "ALL_ITEMS_APPROVED",
        1, 1, 0, ticket="CHG0041201", last_by="701991", handoff=b1)
    add(2, "PARTIALLY_APPROVED", "701998", "701998",
        "On-call support rotation needs console and CRM access.",
        "2026-08-12T11:00:00Z", "2026-08-13T14:30:00Z", "PARTIAL_APPROVAL",
        2, 1, 1, ticket="CHG0041202", last_by="701991", handoff=b2)
    add(3, "APPROVED", "701987", "701987",
        "Customer account planning requires full CRM licensing.",
        "2026-08-13T08:00:00Z", "2026-08-13T16:00:00Z", "ALL_ITEMS_APPROVED",
        1, 1, 0, ticket="CHG0041203", last_by="701992", handoff=b3)
    add(4, "DENIED", "701995", "701995",
        "Legal team wants repository editing rights for contract redlining.",
        "2026-08-14T10:00:00Z", "2026-08-15T09:00:00Z", "ITEMS_DENIED",
        1, 0, 1, ticket="CHG0041204", last_by="701993")
    add(5, "PENDING_APPROVAL", "701996", "701996",
        "Procurement buyer rights for the NetSuite renewal cycle.",
        "2026-08-14T09:00:00Z", None, None, 1, 0, 0, ticket="CHG0041205")
    add(6, "PENDING_APPROVAL", "701984", "701984",
        "Q3 delegation of authority for Finance invoice approvals.",
        "2026-08-20T08:30:00Z", None, None, 1, 0, 0, ticket="CHG0041206")
    add(7, "PENDING_APPROVAL", "701985", "701985",
        "Release-train on-call rotation for the payment service.",
        "2026-08-21T13:00:00Z", None, None, 1, 0, 0, ticket="CHG0041207")
    add(8, "CANCELED", "701994", "701994",
        "Data pipeline workstream needed CRM access for a short pilot.",
        "2026-08-18T14:00:00Z", "2026-08-18T15:00:00Z", "REQUEST_WITHDRAWN",
        1, 0, 0)
    add(9, "EXPIRED", "701999", "701999",
        "Security operations coverage needs administrative console access.",
        "2026-08-05T10:00:00Z", "2026-08-19T10:00:00Z", "APPROVAL_WINDOW_EXPIRED",
        1, 0, 0)
    add(10, "REJECTED", "702000", "702000",
        "Marketing analytics tooling access before the campaign relaunch.",
        "2026-08-12T09:00:00Z", "2026-08-12T09:00:00Z", "EMPLOYEE_TERMINATED",
        1, 0, 1)
    return out


def _seed_items() -> Dict[str, RequestItem]:
    """Seeded request line items keyed by item_id."""
    rows = [
        (1, "req00000000000000001", "rol-sfdc-full", "APPROVED", 90, "2026-08-18T00:00:00Z", "2026-11-16T00:00:00Z", None, None),
        (2, "req00000000000000002", "rol-cs-console", "APPROVED", 90, "2026-08-18T00:00:00Z", "2026-11-16T00:00:00Z", None, None),
        (3, "req00000000000000002", "rol-sfdc-full", "DENIED", 90, "2026-08-18T00:00:00Z", "2026-11-16T00:00:00Z", None, None),
        (4, "req00000000000000003", "rol-sfdc-full", "APPROVED", 90, "2026-08-19T00:00:00Z", "2026-11-17T00:00:00Z", None, None),
        (5, "req00000000000000004", "rol-legal-contracts", "DENIED", 90, "2026-08-20T00:00:00Z", "2026-11-18T00:00:00Z", None, None),
        (6, "req00000000000000005", "rol-proc-buyer", "PENDING", 90, "2026-08-24T00:00:00Z", "2026-11-22T00:00:00Z", None, None),
        (7, "req00000000000000006", "rol-fin-approver", "PENDING", 90, "2026-08-24T00:00:00Z", "2026-11-22T00:00:00Z", None, None),
        (8, "req00000000000000007", "rol-aws-prod-deploy", "PENDING", 21, "2026-08-27T00:00:00Z", "2026-09-17T00:00:00Z", "Release-train on-call rotation for the payment service.", None),
        (9, "req00000000000000008", "rol-sfdc-full", "CANCELED", 90, "2026-08-25T00:00:00Z", "2026-11-23T00:00:00Z", None, None),
        (10, "req00000000000000009", "rol-snow-admin", "EXPIRED", 90, "2026-08-20T00:00:00Z", "2026-11-18T00:00:00Z", "Administrative console access for incident response coverage.", None),
        (11, "req00000000000000010", "rol-sfdc-full", "REJECTED", 90, None, None, None, None),
    ]
    out: Dict[str, RequestItem] = {}
    for seq, request_id, role_id, status, duration, start, end, just, form in rows:
        item_id = "itm-" + f"{seq:06d}"
        out[item_id] = RequestItem(
            item_id=item_id,
            number="RITM" + f"{10240 + seq:07d}",
            request_id=request_id,
            entry_id=_entry_id_for(role_id),
            role_id=role_id,
            role_display_name=_ROLE_NAMES[role_id],
            application=_ROLE_APPS[role_id],
            access_type="GRANT",
            status=status,
            duration_days=duration,
            start_date=start,
            end_date=end,
            justification=just,
            form_instance_id=form,
            duplicate_of_item_id=None,
        )
    return out


def _seed_tasks() -> Dict[str, ApprovalTask]:
    """Seeded approval tasks keyed by approval_id."""
    rows = [
        (1, "req00000000000000001", "itm-000001", "701991", "manager", 1, "APPROVED", "2026-08-10T09:00:00Z", "2026-08-10T09:00:00Z", "2026-08-17T09:00:00Z", "2026-08-11T10:15:00Z", "701991", "Approved for the migration window."),
        (2, "req00000000000000002", "itm-000002", "701991", "manager", 1, "APPROVED", "2026-08-12T11:00:00Z", "2026-08-12T11:00:00Z", "2026-08-19T11:00:00Z", "2026-08-13T14:30:00Z", "701991", "Support rotation console access approved."),
        (3, "req00000000000000002", "itm-000003", "701991", "manager", 1, "DENIED", "2026-08-12T11:00:00Z", "2026-08-12T11:00:00Z", "2026-08-19T11:00:00Z", "2026-08-13T14:30:00Z", "701991", "Equivalent CRM access is already held by the team."),
        (4, "req00000000000000003", "itm-000004", "701992", "manager", 1, "APPROVED", "2026-08-13T08:00:00Z", "2026-08-13T08:00:00Z", "2026-08-20T08:00:00Z", "2026-08-13T16:00:00Z", "701992", "Approved for the quarterly account plan."),
        (5, "req00000000000000004", "itm-000005", "701993", "manager", 1, "DENIED", "2026-08-14T10:00:00Z", "2026-08-14T10:00:00Z", "2026-08-21T10:00:00Z", "2026-08-15T09:00:00Z", "701993", "Contract repository editing is not required for this role."),
        (6, "req00000000000000005", "itm-000006", "701990", "manager", 1, "PENDING", "2026-08-14T09:00:00Z", "2026-08-14T09:00:00Z", "2026-08-21T09:00:00Z", None, None, None),
        (7, "req00000000000000006", "itm-000007", "701990", "manager", 1, "PENDING", "2026-08-20T08:30:00Z", "2026-08-20T08:30:00Z", "2026-08-27T08:30:00Z", None, None, None),
        (8, "req00000000000000007", "itm-000008", "701991", "manager", 1, "PENDING", "2026-08-21T13:00:00Z", "2026-08-21T13:00:00Z", "2026-08-28T13:00:00Z", None, None, None),
        (9, "req00000000000000007", "itm-000008", "702001", "role_owner", 2, "WAITING", "2026-08-21T13:00:00Z", None, None, None, None, None),
        (10, "req00000000000000008", "itm-000009", "701991", "manager", 1, "CANCELED", "2026-08-18T14:00:00Z", "2026-08-18T14:00:00Z", "2026-08-25T14:00:00Z", None, None, None),
        (11, "req00000000000000009", "itm-000010", "701986", "manager", 1, "EXPIRED", "2026-08-05T10:00:00Z", "2026-08-05T10:00:00Z", "2026-08-12T10:00:00Z", None, None, None),
        (12, "req00000000000000009", "itm-000010", "702001", "role_owner", 2, "EXPIRED", "2026-08-05T10:00:00Z", None, None, None, None, None),
    ]
    out: Dict[str, ApprovalTask] = {}
    for (seq, request_id, item_id, approver, approver_type, sequence, status,
         created, activated_at, due_at, decided_at, decided_by, comment) in rows:
        approval_id = "apr-" + _uuid_like(seq)
        out[approval_id] = ApprovalTask(
            approval_id=approval_id,
            request_id=request_id,
            item_id=item_id,
            approver_employee_id=approver,
            approver_display_name=_employee_name(approver),
            approver_type=approver_type,
            sequence=sequence,
            status=status,
            created=created,
            activated_at=activated_at,
            due_at=due_at,
            escalation_level=0,
            escalated_from_employee_id=None,
            reassigned_from_employee_id=None,
            decided_at=decided_at,
            decided_by_employee_id=decided_by,
            decision_comment=comment,
        )
    return out


def _seed_events() -> Dict[str, ApprovalEvent]:
    """Seeded outbox events keyed by event_id."""
    out: Dict[str, ApprovalEvent] = {}
    out["evt-" + _uuid_like(1)] = ApprovalEvent(
        event_id="evt-" + _uuid_like(1),
        subject="req00000000000000001",
        time="2026-08-11T10:15:00Z",
        data=EventData(
            request_id="req00000000000000001",
            number="REQ0010241",
            employee_id="701985",
            manager_id="701991",
            decision="APPROVED",
            approved_roles=[ApprovedRole(
                entry_id=_entry_id_for("rol-sfdc-full"), role_id="rol-sfdc-full",
                role_display_name="Salesforce CRM Full License", application="Salesforce",
                access_type="GRANT", duration_days=90,
                start_date="2026-08-18T00:00:00Z", end_date="2026-11-16T00:00:00Z")],
            denied_roles=[],
            decided_at="2026-08-11T10:15:00Z",
            approved_by=["701991"],
            ticket_number="CHG0041201",
            idempotency_key="req00000000000000001",
        ),
        delivery_status="DELIVERED",
        delivery_target="identity-console-access-approval-intake",
        delivery_attempts=[DeliveryAttempt(
            attempt=1, attempted_at="2026-08-11T10:20:00Z", outcome="SUCCESS",
            target="identity-console-access-approval-intake")],
        delivered_at="2026-08-11T10:20:00Z",
        receipts={
            "identity-console-access-approval-intake": DeliveryReceipt(
                receipt_id="rcpt-" + f"{1:012x}",
                intake_reference="intake-" + f"{1:08x}",
                target="identity-console-access-approval-intake",
                received_at="2026-08-11T10:20:00Z",
                stored_request_id="req00000000000000001",
                stored_employee_id="701985",
                stored_approved_role_ids=["rol-sfdc-full"],
                intake_status="RECEIVED",
                provisioning_effect="none",
                idempotency_key="req00000000000000001",
                replayed=False,
            ),
        },
    )
    out["evt-" + _uuid_like(2)] = ApprovalEvent(
        event_id="evt-" + _uuid_like(2),
        subject="req00000000000000002",
        time="2026-08-13T14:30:00Z",
        data=EventData(
            request_id="req00000000000000002",
            number="REQ0010242",
            employee_id="701998",
            manager_id="701991",
            decision="PARTIALLY_APPROVED",
            approved_roles=[ApprovedRole(
                entry_id=_entry_id_for("rol-cs-console"), role_id="rol-cs-console",
                role_display_name="Support Console Agent", application="ServiceNow",
                access_type="GRANT", duration_days=90,
                start_date="2026-08-18T00:00:00Z", end_date="2026-11-16T00:00:00Z")],
            denied_roles=[DeniedRole(
                entry_id=_entry_id_for("rol-sfdc-full"), role_id="rol-sfdc-full",
                reason="ITEMS_DENIED")],
            decided_at="2026-08-13T14:30:00Z",
            approved_by=["701991"],
            ticket_number="CHG0041202",
            idempotency_key="req00000000000000002",
        ),
        delivery_status="PENDING",
        delivery_target="identity-console-access-approval-intake",
        delivery_attempts=[],
        delivered_at=None,
        receipts={},
    )
    out["evt-" + _uuid_like(3)] = ApprovalEvent(
        event_id="evt-" + _uuid_like(3),
        subject="req00000000000000003",
        time="2026-08-13T16:00:00Z",
        data=EventData(
            request_id="req00000000000000003",
            number="REQ0010243",
            employee_id="701987",
            manager_id="701992",
            decision="APPROVED",
            approved_roles=[ApprovedRole(
                entry_id=_entry_id_for("rol-sfdc-full"), role_id="rol-sfdc-full",
                role_display_name="Salesforce CRM Full License", application="Salesforce",
                access_type="GRANT", duration_days=90,
                start_date="2026-08-19T00:00:00Z", end_date="2026-11-17T00:00:00Z")],
            denied_roles=[],
            decided_at="2026-08-13T16:00:00Z",
            approved_by=["701992"],
            ticket_number="CHG0041203",
            idempotency_key="req00000000000000003",
        ),
        delivery_status="FAILED",
        delivery_target="identity-console-access-approval-intake",
        delivery_attempts=[
            DeliveryAttempt(attempt=1, attempted_at="2026-08-13T16:05:00Z",
                            outcome="FAILED", target="identity-console-access-approval-intake",
                            http_status=502, error_code="TARGET_UNAVAILABLE"),
            DeliveryAttempt(attempt=2, attempted_at="2026-08-13T16:12:00Z",
                            outcome="FAILED", target="identity-console-access-approval-intake",
                            http_status=502, error_code="TARGET_UNAVAILABLE"),
        ],
        delivered_at=None,
        receipts={},
    )
    return out


def _seed_audit_rows():
    """Derive the seeded append-only audit ledger rows in a deterministic order."""
    requests = _seed_requests()
    items = _seed_items()
    tasks = _seed_tasks()
    events = _seed_events()
    rows = []
    for request_id in sorted(requests):
        request = requests[request_id]
        rows.append((request_id, "REQUEST_SUBMITTED", request.requested_by_employee_id,
                     request.created,
                     AuditDetail(item_count=request.requested_item_count,
                                 request_type=request.request_type)))
        for item_id in sorted(items):
            item = items[item_id]
            if item.request_id != request_id:
                continue
            if item.status == "REJECTED":
                rows.append((request_id, "ITEM_REJECTED", "system", request.created,
                             AuditDetail(item_id=item.item_id, entry_id=item.entry_id,
                                         reason=request.resolution_reason)))
            else:
                rows.append((request_id, "ITEM_ADDED", request.requested_by_employee_id,
                             request.created,
                             AuditDetail(item_id=item.item_id, entry_id=item.entry_id)))
        for task_id in sorted(tasks):
            task = tasks[task_id]
            if task.request_id != request_id:
                continue
            rows.append((request_id, "APPROVAL_CREATED", "system", task.created,
                         AuditDetail(approval_id=task.approval_id,
                                     approver_employee_id=task.approver_employee_id,
                                     sequence=task.sequence)))
            if task.decided_at:
                rows.append((request_id, "APPROVAL_DECIDED",
                             task.decided_by_employee_id or "system", task.decided_at,
                             AuditDetail(approval_id=task.approval_id,
                                         decision="approve" if task.status == "APPROVED" else "reject")))
        if request.resolved:
            if request.status == "EXPIRED":
                kind = "REQUEST_EXPIRED"
            elif request.status == "CANCELED":
                kind = "REQUEST_CANCELED"
            else:
                kind = "REQUEST_RESOLVED"
            rows.append((request_id, kind, "system", request.resolved,
                         AuditDetail(status=request.status,
                                     resolution_reason=request.resolution_reason)))
    for event_id in sorted(events):
        event = events[event_id]
        rows.append((event.subject, "EVENT_EMITTED", "system", event.time,
                     AuditDetail(event_id=event.event_id)))
        for attempt in event.delivery_attempts:
            if attempt.outcome == "FAILED":
                rows.append((event.subject, "EVENT_DELIVERY_FAILED", "system",
                             attempt.attempted_at,
                             AuditDetail(attempt=attempt.attempt, target=event.delivery_target,
                                         http_status=attempt.http_status,
                                         error_code=attempt.error_code)))
        receipt = event.receipts.get(event.delivery_target)
        if event.delivered_at and receipt is not None:
            rows.append((event.subject, "EVENT_DELIVERED", "system", event.delivered_at,
                         AuditDetail(attempt=len(event.delivery_attempts),
                                     receipt_id=receipt.receipt_id,
                                     intake_reference=receipt.intake_reference)))
    return rows


def _seed_audit() -> Dict[str, AuditEntry]:
    """Seeded append-only audit ledger keyed by audit_id."""
    out: Dict[str, AuditEntry] = {}
    for index, row in enumerate(_seed_audit_rows()):
        audit_id = "aud-" + _uuid_like(index + 1)
        out[audit_id] = AuditEntry(
            audit_id=audit_id,
            request_id=row[0],
            event_type=row[1],
            actor_employee_id=row[2],
            occurred_at=row[3],
            detail=row[4],
        )
    return out


def _seed_delivery_targets() -> Dict[str, DeliveryTarget]:
    """Seeded delivery target registry keyed by target name."""
    return {
        "identity-console-access-approval-intake": DeliveryTarget(
            code="identity-console-access-approval-intake",
            label="Identity console approval intake",
            enabled=True,
            description="Inspectable approval intake owned by the identity provisioning console."),
        "itsm-ticket-comment": DeliveryTarget(
            code="itsm-ticket-comment",
            label="ITSM ticket comment",
            enabled=False,
            description="Disabled: the ITSM integration is not configured."),
        "siem-audit-stream": DeliveryTarget(
            code="siem-audit-stream",
            label="SIEM audit stream",
            enabled=True,
            description="Informational audit stream; it stores evidence and grants nothing."),
        "hr-record-of-change": DeliveryTarget(
            code="hr-record-of-change",
            label="HR record of change",
            enabled=False,
            description="Disabled: the HR integration is not configured."),
    }


def _seed_counters() -> Counters:
    """Counters consistent with the seeded record identifiers."""
    events = _seed_events()
    delivered = sum(len(event.receipts) for event in events.values())
    return Counters(
        request_seq=len(_seed_requests()),
        item_seq=len(_seed_items()),
        approval_seq=len(_seed_tasks()),
        event_seq=len(events),
        audit_seq=len(_seed_audit()),
        receipt_seq=delivered,
        intake_seq=delivered,
    )


class MainModel(BaseModel):
    """Complete AccessRequests state: clock, counters, projections and ledger."""
    current_time: str = Field(default="2026-08-25T12:00:00Z", description="Environment clock as an ISO-8601 UTC string")
    counters: Counters = Field(default_factory=_seed_counters, description="Runtime-owned deterministic identifier counters")
    employees: Dict[str, Employee] = Field(default_factory=_seed_employees, description="HR projection keyed by employee_id (read-only here)")
    segments: Dict[str, RequestSegment] = Field(default_factory=_seed_segments, description="Access-request segments keyed by segment_id")
    roles: Dict[str, RequestableRole] = Field(default_factory=_seed_roles, description="Requestable catalogue entries keyed by entry_id")
    requests: Dict[str, AccessRequest] = Field(default_factory=_seed_requests, description="Access requests keyed by request_id")
    request_items: Dict[str, RequestItem] = Field(default_factory=_seed_items, description="Request line items keyed by item_id")
    approval_tasks: Dict[str, ApprovalTask] = Field(default_factory=_seed_tasks, description="Approval tasks keyed by approval_id")
    events: Dict[str, ApprovalEvent] = Field(default_factory=_seed_events, description="Outbox approval events keyed by event_id")
    audit_entries: Dict[str, AuditEntry] = Field(default_factory=_seed_audit, description="Append-only audit ledger keyed by audit_id")
    delivery_targets: Dict[str, DeliveryTarget] = Field(default_factory=_seed_delivery_targets, description="Registered delivery targets keyed by target name")
    approval_window_config: ApprovalWindowConfig = Field(default_factory=ApprovalWindowConfig, description="Approval window configuration")
    departments: List[str] = Field(default_factory=lambda: list(DEPARTMENTS), description="Department lookup values")
    applications: List[str] = Field(default_factory=lambda: list(APPLICATIONS), description="Application lookup values")


DATABASE_SCHEMA = [
    Employee,
    MembershipCriteria,
    RequestSegment,
    RequestableRole,
    RequestItem,
    ApprovalTask,
    HandoffInfo,
    AccessRequest,
    DeliveryAttempt,
    DeliveryReceipt,
    ApprovedRole,
    DeniedRole,
    EventData,
    ApprovalEvent,
    AuditDetail,
    AuditEntry,
    DeliveryTarget,
    ApprovalWindowConfig,
    Counters,
    MainModel,
]


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/counters",
        "/employees",
        "/segments",
        "/roles",
        "/requests",
        "/request_items",
        "/approval_tasks",
        "/events",
        "/audit_entries",
        "/delivery_targets",
        "/approval_window_config",
    ],
    "advance": [
        "/current_time",
        "/counters",
        "/requests",
        "/request_items",
        "/approval_tasks",
        "/events",
        "/audit_entries",
    ],
    "protected": [
        "/employees",
        "/segments",
        "/roles",
        "/delivery_targets",
        "/approval_window_config",
    ],
    "collections": {
        "/employees": {"key": "employee_id"},
        "/segments": {"key": "segment_id"},
        "/roles": {"key": "entry_id"},
        "/requests": {
            "key": "request_id", "counter": "/counters/request_seq", "counter_offset": 0,
        },
        "/request_items": {
            "key": "item_id", "counter": "/counters/item_seq", "counter_offset": 0,
        },
        "/approval_tasks": {
            "key": "approval_id", "counter": "/counters/approval_seq",
            "counter_base": 16, "counter_offset": 0,
            "counter_pattern": r"^apr-00000000-0000-4000-8000-([0-9a-fA-F]{12})$",
        },
        "/events": {
            "key": "event_id", "counter": "/counters/event_seq",
            "counter_base": 16, "counter_offset": 0,
            "counter_pattern": r"^evt-00000000-0000-4000-8000-([0-9a-fA-F]{12})$",
        },
        "/audit_entries": {
            "key": "audit_id", "counter": "/counters/audit_seq",
            "counter_base": 16, "counter_offset": 0,
            "counter_pattern": r"^aud-00000000-0000-4000-8000-([0-9a-fA-F]{12})$",
        },
    },
}

_COUNTER_PREFIXES = ["/counters"]


def _flatten(prefix, value, out):
    """Flatten nested dictionaries into JSON-pointer style leaf paths."""
    if isinstance(value, dict):
        for key in sorted(value.keys()):
            _flatten(prefix + "/" + str(key), value[key], out)
    else:
        out[prefix] = value


def _prefix_match(prefix, path):
    """Segment-wise prefix match; '*' matches exactly one path segment."""
    left = [part for part in str(prefix).split("/") if part]
    right = [part for part in str(path).split("/") if part]
    if len(left) > len(right):
        return False
    for index, segment in enumerate(left):
        if segment == "*":
            continue
        if segment != right[index]:
            return False
    return True


def _matches_prefix(prefixes, path):
    """True when any prefix in the list matches the path."""
    return any(_prefix_match(prefix, path) for prefix in prefixes)


def _changed_paths(before, after):
    """Deterministically list the leaf paths whose value changed."""
    flat_before = {}
    flat_after = {}
    _flatten("", before if isinstance(before, dict) else {}, flat_before)
    _flatten("", after if isinstance(after, dict) else {}, flat_after)
    before_keys = set(flat_before.keys())
    after_keys = set(flat_after.keys())
    changed = []
    for path in sorted(before_keys | after_keys):
        if path in before_keys and path in after_keys:
            if flat_before[path] != flat_after[path]:
                changed.append(path)
        else:
            changed.append(path)
    return changed


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate an authored state transition without mutating either input.

    Raises ValueError for paths outside the mode's policy, for broken links,
    for conflicting identity copies, for incomplete domain effects (an approved
    request with approved items but without an approval event) and for modified
    committed history. An event authored against a request that is not approved,
    or with an empty approved_roles list, is tolerated so that the
    EVENT_NOT_DELIVERABLE refusal of deliver_approval_event stays reachable.
    """
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode: {mode}")
    allowed = AUTHORING_POLICY[mode]
    protected = AUTHORING_POLICY["protected"] if mode == "advance" else []
    for path in _changed_paths(before, after):
        if _matches_prefix(_COUNTER_PREFIXES, path):
            continue
        if protected and _matches_prefix(protected, path):
            raise ValueError(f"protected path modified in {mode} mode: {path}")
        if not _matches_prefix(allowed, path):
            raise ValueError(f"path not writable in {mode} mode: {path}")

    source = after if isinstance(after, dict) else {}
    requests = source.get("requests") or {}
    items = source.get("request_items") or {}
    tasks = source.get("approval_tasks") or {}
    events = source.get("events") or {}
    employees = source.get("employees") or {}

    for key, item in items.items():
        if item.get("request_id") not in requests:
            raise ValueError(f"request item {key} links to unknown request {item.get('request_id')}")
    for key, task in tasks.items():
        if task.get("request_id") not in requests:
            raise ValueError(f"approval task {key} links to unknown request {task.get('request_id')}")
        if task.get("item_id") not in items:
            raise ValueError(f"approval task {key} links to unknown request item {task.get('item_id')}")
        if task.get("approver_employee_id") not in employees:
            raise ValueError(f"approval task {key} links to unknown approver {task.get('approver_employee_id')}")

    event_subjects = {}
    for key, event in events.items():
        subject = event.get("subject")
        request = requests.get(subject)
        if request is None:
            raise ValueError(f"approval event {key} links to unknown request {subject}")
        if subject in event_subjects:
            raise ValueError(f"more than one approval event exists for request {subject}")
        event_subjects[subject] = key
        if event.get("specversion") != "1.0":
            raise ValueError(f"approval event {key} violates the CloudEvents contract")
        if event.get("type") != "com.acme.iga.access-request.approved.v1":
            raise ValueError(f"approval event {key} uses an unexpected type")
        data = event.get("data") or {}
        if data.get("request_id") != subject:
            raise ValueError(f"approval event {key} payload request_id conflicts with its subject")
        if data.get("employee_id") != request.get("requested_for_employee_id"):
            raise ValueError(f"approval event {key} carries a conflicting employee_id copy")
        receipts = event.get("receipts") or {}
        for target in sorted(receipts):
            receipt = receipts[target]
            if receipt.get("stored_request_id") != subject:
                raise ValueError(f"delivery receipt {target} of {key} lost the transferred request_id")
            if receipt.get("stored_employee_id") != data.get("employee_id"):
                raise ValueError(f"delivery receipt {target} of {key} lost the transferred employee_id")
            if receipt.get("provisioning_effect") != "none":
                raise ValueError(f"delivery receipt {target} of {key} claims a provisioning effect")

    for key, request in requests.items():
        status = request.get("status")
        approved_items = [item for item in items.values()
                          if item.get("request_id") == key and item.get("status") == "APPROVED"]
        if status in ("APPROVED", "PARTIALLY_APPROVED"):
            if not approved_items:
                raise ValueError(f"request {key} is {status} without an approved item")
            if key not in event_subjects:
                raise ValueError(f"request {key} resolved {status} without an approval event")

    committed = before.get("audit_entries") if isinstance(before, dict) else None
    if isinstance(committed, dict):
        current = source.get("audit_entries") or {}
        for key, entry in committed.items():
            if key in current and current[key] != entry:
                raise ValueError(f"committed audit entry {key} was modified")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class AccessRequests:
    """Access-request and approval system of record.

    All state lives in self.config (a MainModel); the environment is empty-dict
    loadable and fully deterministic.  Each tool validates its complete request
    before the first write, so a refused call — and a crashed one — leaves the
    entire state unchanged.
    """

    def __init__(self, config: dict):
        """Initialize the environment from a raw configuration dictionary."""
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------

    def _now(self) -> str:
        """Current environment clock as an ISO-8601 string."""
        return self.config.current_time

    def _now_dt(self) -> datetime:
        """Current environment clock as a datetime (falls back to epoch)."""
        parsed = _parse_ts(self.config.current_time)
        if parsed is None:
            return datetime(1970, 1, 1, tzinfo=timezone.utc)
        return parsed

    def _bump(self, name: str) -> int:
        """Increment a deterministic counter and return the new value."""
        counters = self.config.counters
        value = getattr(counters, name) + 1
        setattr(counters, name, value)
        return value

    @staticmethod
    def _refuse(code: str, summary: str, causes: List[str]) -> dict:
        """Build the Okta-shaped error envelope used for every refusal."""
        return {
            "errorCode": code,
            "errorSummary": summary,
            "errorLink": f"https://access-requests.acme.example/v1/errors/{code}",
            "errorId": "oae" + hashlib.sha1((code + summary).encode("utf-8")).hexdigest()[:17],
            "errorCauses": [{"errorSummary": cause} for cause in causes],
        }

    def _is_expired(self, request: AccessRequest, now_dt: Optional[datetime] = None) -> bool:
        """True when the environment clock is past the request's approval window."""
        now = now_dt if now_dt is not None else self._now_dt()
        expires_at = _parse_ts(request.expires_at)
        return expires_at is not None and now > expires_at

    def _effective_approver(self, task: ApprovalTask) -> str:
        """The approver who owns a pending task once the lazy escalation is applied.

        Mirrors _escalate_task exactly, without mutating anything, so ownership can
        be validated before the clock-driven rules are reconciled.
        """
        if task.status != "PENDING" or task.escalation_level != 0:
            return task.approver_employee_id
        due_at = _parse_ts(task.due_at)
        if due_at is None or self._now_dt() <= due_at:
            return task.approver_employee_id
        approver = self.config.employees.get(task.approver_employee_id)
        if approver is None or not approver.manager_id:
            return task.approver_employee_id
        manager = self.config.employees.get(approver.manager_id)
        if manager is None:
            return task.approver_employee_id
        return manager.employee_id

    def _audit(self, request_id: str, event_type: str, actor: str, detail: AuditDetail) -> None:
        """Append one immutable audit entry."""
        sequence = self._bump("audit_seq")
        audit_id = "aud-" + _uuid_like(sequence)
        self.config.audit_entries[audit_id] = AuditEntry(
            audit_id=audit_id,
            request_id=request_id,
            event_type=event_type,
            actor_employee_id=actor,
            occurred_at=self._now(),
            detail=detail,
        )

    def _items_of(self, request_id: str) -> List[RequestItem]:
        """Items of a request, ordered by item_id."""
        keys = [key for key in self.config.request_items
                if self.config.request_items[key].request_id == request_id]
        keys.sort()
        return [self.config.request_items[key] for key in keys]

    def _tasks_of(self, request_id: str) -> List[ApprovalTask]:
        """Approval tasks of a request, ordered by sequence then id."""
        tasks = [task for task in self.config.approval_tasks.values()
                 if task.request_id == request_id]
        tasks.sort(key=lambda task: (task.sequence, task.approval_id))
        return tasks

    def _tasks_of_item(self, item_id: str) -> List[ApprovalTask]:
        """Approval tasks of one item, ordered by sequence then id."""
        tasks = [task for task in self.config.approval_tasks.values()
                 if task.item_id == item_id]
        tasks.sort(key=lambda task: (task.sequence, task.approval_id))
        return tasks

    def _events_of(self, request_id: str) -> List[ApprovalEvent]:
        """Events whose subject is the given request, ordered by event_id."""
        keys = [key for key in self.config.events
                if self.config.events[key].subject == request_id]
        keys.sort()
        return [self.config.events[key] for key in keys]

    def _is_admin(self, employee_id: str) -> bool:
        """Administrative actors are the VP+ levels of the HR projection."""
        employee = self.config.employees.get(employee_id)
        return employee is not None and employee.management_level >= 4

    def _manager_chain(self, employee_id: str) -> List[dict]:
        """Walk the HR manager chain upward to the top of the org."""
        chain: List[dict] = []
        seen: List[str] = []
        current = self.config.employees.get(employee_id)
        while current is not None and current.manager_id:
            if current.manager_id in seen:
                break
            seen.append(current.manager_id)
            manager = self.config.employees.get(current.manager_id)
            if manager is None:
                break
            chain.append({
                "employee_id": manager.employee_id,
                "display_name": manager.display_name,
                "management_level": manager.management_level,
            })
            current = manager
        return chain

    @staticmethod
    def _segment_matches(segment: RequestSegment, employee: Employee) -> bool:
        """Evaluate a segment's membership criteria against the HR projection."""
        criteria = segment.membership_criteria
        if criteria.departments and employee.department not in criteria.departments:
            return False
        if criteria.job_title_contains:
            title = employee.job_title.lower()
            if not any(token.lower() in title for token in criteria.job_title_contains):
                return False
        if criteria.management_level_min is not None and employee.management_level < criteria.management_level_min:
            return False
        if criteria.employment_statuses and employee.employment_status not in criteria.employment_statuses:
            return False
        return True

    def _match_segment(self, employee: Employee, entry: RequestableRole) -> Optional[str]:
        """First matching segment id scoping this entry to the employee."""
        for segment_id in sorted(entry.segment_ids):
            segment = self.config.segments.get(segment_id)
            if segment is not None and self._segment_matches(segment, employee):
                return segment_id
        return None

    def _resolve_approval_levels(self, employee: Employee, entry: RequestableRole) -> List[dict]:
        """Resolve the approval levels a submission would create for this entry."""
        levels: List[dict] = []
        needs_manager = entry.approver_type in ("manager", "manager_then_role_owner")
        needs_owner = entry.approver_type in ("role_owner", "manager_then_role_owner")
        if needs_manager:
            manager_id = employee.manager_id
            manager = self.config.employees.get(manager_id) if manager_id else None
            if manager is not None and manager.employment_status != "terminated":
                levels.append({
                    "sequence": 1,
                    "approver_employee_id": manager.employee_id,
                    "approver_display_name": manager.display_name,
                    "approver_type": "manager",
                })
        if needs_owner:
            owner = self.config.employees.get(entry.owner_employee_id) if entry.owner_employee_id else None
            if owner is not None and owner.employment_status != "terminated":
                levels.append({
                    "sequence": 2 if needs_manager else 1,
                    "approver_employee_id": owner.employee_id,
                    "approver_display_name": owner.display_name,
                    "approver_type": "role_owner",
                })
        return levels

    def _on_behalf_type(self, employee: Employee, submitter_id: str) -> Optional[str]:
        """Relationship label for the submitter, or None when not permitted."""
        if submitter_id == employee.employee_id:
            return "SELF"
        if employee.manager_id == submitter_id:
            return "MANAGER"
        if self._is_admin(submitter_id):
            return "ADMIN"
        return None

    def _open_item_keys(self, employee_id: str) -> Dict[str, str]:
        """Map entry_id|access_type -> item_id for non-terminal requests of an employee."""
        out: Dict[str, str] = {}
        for request_id in sorted(self.config.requests):
            request = self.config.requests[request_id]
            if request.requested_for_employee_id != employee_id:
                continue
            if request.status in TERMINAL_REQUEST_STATUSES:
                continue
            for item in self._items_of(request_id):
                if item.status in ("CANCELED", "REJECTED", "EXPIRED"):
                    continue
                out[item.entry_id + "|" + item.access_type] = item.item_id
        return out

    def _effective_window(self, spec: dict, entry: RequestableRole):
        """Derive the effective start/end/duration window for a candidate item."""
        start = _parse_ts(spec.get("start_date"))
        end = _parse_ts(spec.get("end_date"))
        raw_duration = spec.get("duration_days")
        duration = raw_duration if isinstance(raw_duration, int) and not isinstance(raw_duration, bool) else None
        now = self._now_dt()
        if start is None:
            if end is not None:
                days = duration if duration is not None else entry.default_duration_days
                start = end - timedelta(days=days)
            else:
                start = datetime(now.year, now.month, now.day, tzinfo=timezone.utc) + timedelta(days=1)
        if end is None:
            days = duration if duration is not None else entry.default_duration_days
            end = start + timedelta(days=days)
        if duration is None:
            duration = (end - start).days
        return start, end, duration

    def _plan_item(self, employee: Employee, entry: RequestableRole, spec: dict,
                   request_type: str, submitter_type: Optional[str], index: int) -> dict:
        """Plan (but do not write) one candidate line item."""
        hard: List[dict] = []
        policy: List[dict] = []

        access_type = spec.get("access_type")
        if access_type is None:
            access_type = {"GRANT_ACCESS": "GRANT", "REVOKE_ACCESS": "REVOKE",
                           "MODIFY_ACCESS": "MODIFY"}.get(request_type, "GRANT")
        if access_type not in ACCESS_TYPES:
            hard.append({"code": "MALFORMED_ITEMS",
                         "message": f"Unknown access_type: '{access_type}'."})
            access_type = "GRANT"

        if spec.get("start_date") is not None and _parse_ts(spec.get("start_date")) is None:
            hard.append({"code": "VALIDATION_FAILED",
                         "message": "start_date must be an ISO-8601 timestamp."})
        if spec.get("end_date") is not None and _parse_ts(spec.get("end_date")) is None:
            hard.append({"code": "VALIDATION_FAILED",
                         "message": "end_date must be an ISO-8601 timestamp."})
        raw_duration = spec.get("duration_days")
        if raw_duration is not None and (not isinstance(raw_duration, int) or isinstance(raw_duration, bool)):
            hard.append({"code": "VALIDATION_FAILED",
                         "message": "duration_days must be an integer."})

        start, end, duration = self._effective_window(spec, entry)
        if access_type == "REVOKE" and spec.get("start_date") is not None:
            hard.append({"code": "VALIDATION_FAILED",
                         "message": "REVOKE items must not carry a start_date."})
        if access_type == "MODIFY" and spec.get("start_date") is None and spec.get("end_date") is None:
            hard.append({"code": "VALIDATION_FAILED",
                         "message": "MODIFY items must carry a start_date and/or an end_date."})
        if end <= start:
            hard.append({"code": "VALIDATION_FAILED",
                         "message": "end_date must be after start_date."})
        if duration < 1:
            hard.append({"code": "VALIDATION_FAILED",
                         "message": "duration_days must be at least 1."})
        if duration > entry.max_duration_days:
            hard.append({"code": "DURATION_EXCEEDS_MAX",
                         "message": f"Requested {duration} days exceeds max_duration_days {entry.max_duration_days}."})
        if access_type == "GRANT" and start <= self._now_dt():
            hard.append({"code": "VALIDATION_FAILED",
                         "message": "start_date must be strictly in the future for GRANT items."})

        item_justification = spec.get("justification")
        if entry.requires_justification or entry.is_privileged:
            if not isinstance(item_justification, str) or len(item_justification) < 10:
                hard.append({"code": "JUSTIFICATION_REQUIRED",
                             "message": f"items[{index}] requires a justification of at least 10 characters."})
        elif isinstance(item_justification, str) and len(item_justification) > 2000:
            hard.append({"code": "VALIDATION_FAILED",
                         "message": "item justification must be at most 2000 characters."})

        form_instance_id = spec.get("form_instance_id")
        if access_type == "GRANT" and entry.form_id and not form_instance_id:
            hard.append({"code": "FORM_INSTANCE_REQUIRED",
                         "message": f"items[{index}] requires form_instance_id for {entry.form_id}."})

        if submitter_type is None:
            policy.append({"code": "REQUEST_ON_BEHALF_NOT_ALLOWED",
                           "message": "The submitter may not request access on behalf of this employee."})
        if self._match_segment(employee, entry) is None:
            policy.append({"code": "NOT_IN_SEGMENT",
                           "message": f"{entry.display_name} is requestable only by {', '.join(entry.segment_ids)}."})
        if entry.status == "deprecated":
            policy.append({"code": "ROLE_DEPRECATED",
                           "message": f"{entry.display_name} is deprecated and cannot be requested."})
        elif entry.status == "retired":
            policy.append({"code": "ROLE_NOT_REQUESTABLE",
                           "message": f"{entry.display_name} is retired and cannot be requested."})
        if employee.employment_status == "terminated" and access_type in ("GRANT", "MODIFY"):
            policy.append({"code": "EMPLOYEE_TERMINATED",
                           "message": "Terminated employees cannot be granted or modified access."})
        elif employee.employment_status == "leave" and access_type == "GRANT":
            policy.append({"code": "EMPLOYEE_NOT_ACTIVE",
                           "message": "Employees on leave cannot be granted new access."})

        levels: List[dict] = []
        if entry.requires_approval:
            levels = self._resolve_approval_levels(employee, entry)
            if not levels:
                policy.append({"code": "NO_APPROVER_FOUND",
                               "message": "The HR management chain yielded no active approver."})

        return {
            "index": index,
            "entry": entry,
            "entry_id": entry.entry_id,
            "access_type": access_type,
            "duration_days": duration,
            "start_date": _fmt_ts(start),
            "end_date": _fmt_ts(end),
            "justification": item_justification if isinstance(item_justification, str) else None,
            "form_instance_id": form_instance_id if isinstance(form_instance_id, str) else None,
            "hard_reasons": hard,
            "policy_reasons": policy,
            "levels": levels,
            "duplicate_of": None,
        }

    def _emit_event(self, request: AccessRequest) -> ApprovalEvent:
        """Create the single outbox event for a resolved approved request."""
        items = self._items_of(request.request_id)
        approved = [item for item in items if item.status == "APPROVED"]
        denied = [item for item in items if item.status in ("DENIED", "REJECTED", "EXPIRED", "CANCELED")]
        tasks = self._tasks_of(request.request_id)
        approved_by = sorted({task.decided_by_employee_id for task in tasks
                              if task.status == "APPROVED" and task.decided_by_employee_id})
        employee = self.config.employees.get(request.requested_for_employee_id)
        sequence = self._bump("event_seq")
        event_id = "evt-" + _uuid_like(sequence)
        resolved_at = request.resolved or self._now()
        event = ApprovalEvent(
            event_id=event_id,
            subject=request.request_id,
            time=resolved_at,
            data=EventData(
                request_id=request.request_id,
                number=request.number,
                employee_id=request.requested_for_employee_id,
                manager_id=employee.manager_id if employee is not None else None,
                decision=request.status,
                approved_roles=[ApprovedRole(
                    entry_id=item.entry_id,
                    role_id=item.role_id,
                    role_display_name=item.role_display_name,
                    application=item.application,
                    access_type=item.access_type,
                    duration_days=item.duration_days,
                    start_date=item.start_date,
                    end_date=item.end_date,
                ) for item in approved],
                denied_roles=[DeniedRole(
                    entry_id=item.entry_id,
                    role_id=item.role_id,
                    reason="ITEMS_DENIED" if item.status == "DENIED" else item.status,
                ) for item in denied],
                decided_at=resolved_at,
                approved_by=approved_by,
                ticket_number=request.ticket_number,
                idempotency_key=request.request_id,
            ),
        )
        self.config.events[event_id] = event
        request.handoff = HandoffInfo(
            event_id=event_id,
            delivery_status=event.delivery_status,
            delivered_at=event.delivered_at,
            target=event.delivery_target,
            intake_reference=None,
        )
        self._audit(request.request_id, "EVENT_EMITTED", "system",
                    AuditDetail(event_id=event_id))
        return event

    def _resolve_request(self, request: AccessRequest):
        """Resolve a request once no item or task is still open."""
        if request.status in TERMINAL_REQUEST_STATUSES:
            return None
        items = self._items_of(request.request_id)
        tasks = self._tasks_of(request.request_id)
        if any(item.status in ("PENDING", "WAITING") for item in items):
            return None
        if any(task.status in ("PENDING", "WAITING") for task in tasks):
            return None
        now = self._now()
        approved = [item for item in items if item.status == "APPROVED"]
        denied = [item for item in items if item.status in ("DENIED", "REJECTED")]
        request.approved_item_count = len(approved)
        request.denied_item_count = len(denied)
        if approved and len(approved) == len(items):
            request.status = "APPROVED"
            request.resolution_reason = "ALL_ITEMS_APPROVED"
        elif approved:
            request.status = "PARTIALLY_APPROVED"
            request.resolution_reason = "PARTIAL_APPROVAL"
        elif items and all(item.status == "CANCELED" for item in items):
            request.status = "CANCELED"
            request.resolution_reason = "DUPLICATE_OPEN_REQUEST"
        else:
            request.status = "DENIED"
            request.resolution_reason = "ITEMS_DENIED"
        request.resolved = now
        request.last_updated = now
        self._audit(request.request_id, "REQUEST_RESOLVED", "system",
                    AuditDetail(status=request.status,
                                resolution_reason=request.resolution_reason))
        if request.status in ("APPROVED", "PARTIALLY_APPROVED") and request.handoff is None:
            return self._emit_event(request)
        return None

    def _expire_request(self, request: AccessRequest) -> None:
        """Apply the lazy approval-window expiry to one request."""
        now = self._now()
        for item in self._items_of(request.request_id):
            if item.status in ("PENDING", "WAITING"):
                item.status = "EXPIRED"
        for task in self._tasks_of(request.request_id):
            if task.status in ("PENDING", "WAITING"):
                task.status = "EXPIRED"
        request.status = "EXPIRED"
        request.resolution_reason = "APPROVAL_WINDOW_EXPIRED"
        request.resolved = now
        request.last_updated = now
        self._audit(request.request_id, "REQUEST_EXPIRED", "system",
                    AuditDetail(status="EXPIRED",
                                resolution_reason="APPROVAL_WINDOW_EXPIRED"))

    def _escalate_task(self, task: ApprovalTask) -> None:
        """Reassign an overdue task once to the approver's manager."""
        approver = self.config.employees.get(task.approver_employee_id)
        manager_id = approver.manager_id if approver is not None else None
        manager = self.config.employees.get(manager_id) if manager_id else None
        if manager is None:
            return
        previous = task.approver_employee_id
        task.escalated_from_employee_id = previous
        task.approver_employee_id = manager.employee_id
        task.approver_display_name = manager.display_name
        task.approver_type = "escalation"
        task.escalation_level = 1
        task.due_at = _add_days(self._now(), self.config.approval_window_config.approval_due_days)
        self._audit(task.request_id, "APPROVAL_ESCALATED", "system",
                    AuditDetail(approval_id=task.approval_id,
                                escalated_to_employee_id=manager.employee_id))

    def _apply_time_rules(self) -> None:
        """Lazily evaluate the approval window and escalation against the clock.

        Only ever called once a call is guaranteed to proceed, so that a refused
        call cannot mutate the state as a side effect.
        """
        now = self._now_dt()
        for request_id in sorted(self.config.requests):
            request = self.config.requests[request_id]
            if request.status in TERMINAL_REQUEST_STATUSES:
                continue
            expires_at = _parse_ts(request.expires_at)
            if expires_at is not None and now > expires_at:
                self._expire_request(request)
                continue
            for task in self._tasks_of(request_id):
                if task.status != "PENDING" or task.escalation_level != 0:
                    continue
                due_at = _parse_ts(task.due_at)
                if due_at is not None and now > due_at:
                    self._escalate_task(task)

    def _request_view(self, request: AccessRequest, include_items: bool = True,
                      include_approvals: bool = True, include_handoff: bool = True) -> dict:
        """Assemble the full request representation returned by the API."""
        payload = request.model_dump()
        payload["items"] = [item.model_dump() for item in self._items_of(request.request_id)] if include_items else []
        payload["approvals"] = [task.model_dump() for task in self._tasks_of(request.request_id)] if include_approvals else []
        if not include_handoff:
            payload["handoff"] = None
        return payload

    def _page(self, rows: List[dict], top: int, after: Optional[str]) -> dict:
        """Apply opaque-cursor pagination to an already ordered list of rows."""
        size = top if isinstance(top, int) and not isinstance(top, bool) else 25
        if size < 1:
            size = 25
        if size > 200:
            size = 200
        start = 0
        if after:
            try:
                start = int(after)
            except (TypeError, ValueError):
                start = 0
        if start < 0:
            start = 0
        window = rows[start:start + size]
        next_cursor = str(start + size) if start + size < len(rows) else None
        return {"value": window, "next_cursor": next_cursor}

    def _employee_summary(self, employee: Employee) -> dict:
        """Sparse employee projection used by list_employees."""
        return {
            "employee_id": employee.employee_id,
            "display_name": employee.display_name,
            "user_name": employee.user_name,
            "work_email": employee.work_email,
            "department": employee.department,
            "job_title": employee.job_title,
            "manager_id": employee.manager_id,
            "manager_display_name": employee.manager_display_name,
            "employment_status": employee.employment_status,
            "hire_date": employee.hire_date,
        }

    def _role_summary(self, entry: RequestableRole, employee: Optional[Employee]) -> dict:
        """Sparse catalogue entry with an optional eligibility verdict."""
        row = {
            "entry_id": entry.entry_id,
            "role_id": entry.role_id,
            "display_name": entry.display_name,
            "application": entry.application,
            "resource_type": entry.resource_type,
            "risk_level": entry.risk_level,
            "is_privileged": entry.is_privileged,
            "requires_approval": entry.requires_approval,
            "approver_type": entry.approver_type,
            "default_duration_days": entry.default_duration_days,
            "max_duration_days": entry.max_duration_days,
            "requires_justification": entry.requires_justification,
            "status": entry.status,
            "matched_segment_id": None,
            "eligible": True,
            "ineligible_reason": None,
        }
        if employee is not None:
            matched = self._match_segment(employee, entry)
            row["matched_segment_id"] = matched
            if entry.status == "deprecated":
                row["eligible"] = False
                row["ineligible_reason"] = "ROLE_DEPRECATED"
            elif entry.status == "retired":
                row["eligible"] = False
                row["ineligible_reason"] = "ROLE_NOT_REQUESTABLE"
            elif matched is None:
                row["eligible"] = False
                row["ineligible_reason"] = "NOT_IN_SEGMENT"
        return row

    @staticmethod
    def _labels(table_codes: List[str]) -> List[dict]:
        """Build a simple code/label lookup table."""
        rows = []
        for code in table_codes:
            rows.append({
                "code": code,
                "label": _STATUS_LABELS.get(code, code.replace("_", " ").capitalize()),
                "description": _TYPE_LABELS.get(code, ""),
            })
        return rows

    # -- discovery tools ---------------------------------------------------

    @tool
    def list_employees(self, department: Optional[str] = None,
                       employment_status: Optional[str] = "active",
                       manager_id: Optional[str] = None,
                       name_contains: Optional[str] = None,
                       top: int = 25, after: Optional[str] = None) -> dict:
        """List HR projection employees to find the authoritative employee_id and its manager.

        Args:
            department: Restrict to one department lookup value.
            employment_status: Restrict to active | leave | terminated.
            manager_id: Restrict to direct reports of this employee_id.
            name_contains: Case-insensitive substring on display_name.
            top: Page size, default 25, max 200.
            after: Opaque pagination cursor from a prior call.

        Returns:
            Dictionary with a value list of employee summaries and next_cursor,
            or an Okta-shaped error envelope for an unknown filter value.
        """
        if department is not None and department not in self.config.departments:
            return self._refuse("E0000001", "Invalid filter value.",
                                [f"Unknown department: '{department}'."])
        if employment_status is not None and employment_status not in EMPLOYMENT_STATUSES:
            return self._refuse("E0000001", "Invalid filter value.",
                                [f"Unknown employment_status: '{employment_status}'."])
        if manager_id is not None and manager_id not in self.config.employees:
            return self._refuse("E0000006", f"Employee {manager_id} not found.",
                                ["No HR projection record for this employee_id."])
        if name_contains is not None and not isinstance(name_contains, str):
            return self._refuse("E0000001", "Invalid filter value.",
                                ["name_contains must be a string."])
        rows: List[dict] = []
        for key in sorted(self.config.employees):
            employee = self.config.employees[key]
            if department is not None and employee.department != department:
                continue
            if employment_status is not None and employee.employment_status != employment_status:
                continue
            if manager_id is not None and employee.manager_id != manager_id:
                continue
            if name_contains is not None and name_contains.lower() not in employee.display_name.lower():
                continue
            rows.append(self._employee_summary(employee))
        rows.sort(key=lambda row: (row["display_name"], row["employee_id"]))
        return self._page(rows, top, after)

    @tool
    def get_employee(self, employee_id: str, include_manager_chain: bool = False) -> dict:
        """Read one employee's full HR attributes and, optionally, the escalation manager chain.

        Args:
            employee_id: The HR identity key to read.
            include_manager_chain: Append the upward manager chain walked by escalation.

        Returns:
            The full Employee record, plus manager_chain when requested, or an
            Okta-shaped error envelope when the employee is unknown.
        """
        if not isinstance(employee_id, str):
            return self._refuse("E0000006", "Employee not found.",
                                ["employee_id must be an employee_id string."])
        employee = self.config.employees.get(employee_id)
        if employee is None:
            return self._refuse("E0000006", f"Employee {employee_id} not found.",
                                ["No HR projection record for this employee_id."])
        payload = employee.model_dump()
        if include_manager_chain:
            payload["manager_chain"] = self._manager_chain(employee_id)
        return payload

    @tool
    def list_requestable_roles(self, employee_id: Optional[str] = None,
                               application: Optional[str] = None,
                               resource_type: Optional[str] = None,
                               risk_level: Optional[str] = None,
                               is_privileged: Optional[bool] = None,
                               status: Optional[str] = "enabled",
                               name_contains: Optional[str] = None,
                               include_ineligible: bool = False,
                               top: int = 25, after: Optional[str] = None) -> dict:
        """Discover the entry_id values an employee may request, with per-entry eligibility.

        Args:
            employee_id: Requester whose segment membership scopes the catalogue.
            application: Restrict to one application lookup value.
            resource_type: ROLE | ACCESS_PROFILE | ENTITLEMENT.
            risk_level: low | medium | high | critical.
            is_privileged: Restrict to privileged or non-privileged entries.
            status: Entry status filter, default enabled.
            name_contains: Case-insensitive substring on display_name.
            include_ineligible: Include entries failing segment evaluation, flagged.
            top: Page size, default 25, max 200.
            after: Opaque pagination cursor.

        Returns:
            Dictionary with a value list of entry summaries (including
            matched_segment_id and eligible) and next_cursor, or an error envelope.
        """
        if application is not None and application not in self.config.applications:
            return self._refuse("E0000001", "Invalid filter value.",
                                [f"Unknown application: '{application}'."])
        if resource_type is not None and resource_type not in RESOURCE_TYPES:
            return self._refuse("E0000001", "Invalid filter value.",
                                [f"Unknown resource_type: '{resource_type}'."])
        if risk_level is not None and risk_level not in RISK_LEVELS:
            return self._refuse("E0000001", "Invalid filter value.",
                                [f"Unknown risk_level: '{risk_level}'."])
        if status is not None and status not in ENTRY_STATUSES:
            return self._refuse("E0000001", "Invalid filter value.",
                                [f"Unknown status: '{status}'."])
        if name_contains is not None and not isinstance(name_contains, str):
            return self._refuse("E0000001", "Invalid filter value.",
                                ["name_contains must be a string."])
        employee: Optional[Employee] = None
        if employee_id is not None:
            if not isinstance(employee_id, str):
                return self._refuse("E0000006", "Employee not found.",
                                    ["employee_id must be an employee_id string."])
            employee = self.config.employees.get(employee_id)
            if employee is None:
                return self._refuse("E0000006", f"Employee {employee_id} not found.",
                                    ["No HR projection record for this employee_id."])
        rows: List[dict] = []
        for key in sorted(self.config.roles):
            entry = self.config.roles[key]
            if application is not None and entry.application != application:
                continue
            if resource_type is not None and entry.resource_type != resource_type:
                continue
            if risk_level is not None and entry.risk_level != risk_level:
                continue
            if is_privileged is not None and entry.is_privileged != is_privileged:
                continue
            if status is not None and entry.status != status:
                continue
            if name_contains is not None and name_contains.lower() not in entry.display_name.lower():
                continue
            row = self._role_summary(entry, employee)
            if employee is not None and not include_ineligible and not row["eligible"]:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row["display_name"], row["entry_id"]))
        return self._page(rows, top, after)

    @tool
    def get_requestable_role(self, entry_id: str, employee_id: Optional[str] = None) -> dict:
        """Read one catalogue entry's constraints and preview who would have to approve it.

        Args:
            entry_id: Catalogue entry to read.
            employee_id: Requester used to resolve the approval chain.

        Returns:
            The full RequestableRole, plus resolved_approval_levels when an
            employee is supplied, or an error envelope when the entry is unknown.
        """
        if not isinstance(entry_id, str):
            return self._refuse("E0000007", "Catalogue entry not found.",
                                ["entry_id must be a catalogue entry_id string."])
        entry = self.config.roles.get(entry_id)
        if entry is None:
            return self._refuse("E0000007", f"Catalogue entry {entry_id} not found.",
                                ["No requestable role with this entry_id."])
        payload = entry.model_dump()
        if employee_id is not None:
            if not isinstance(employee_id, str):
                return self._refuse("E0000006", "Employee not found.",
                                    ["employee_id must be an employee_id string."])
            employee = self.config.employees.get(employee_id)
            if employee is None:
                return self._refuse("E0000006", f"Employee {employee_id} not found.",
                                    ["No HR projection record for this employee_id."])
            payload["resolved_approval_levels"] = self._resolve_approval_levels(employee, entry)
        return payload

    @tool
    def validate_request(self, requested_for_employee_id: str, items: List[dict],
                         requested_by_employee_id: Optional[str] = None,
                         request_type: str = "GRANT_ACCESS") -> dict:
        """Dry-run eligibility, routing, dates and conflicts before submitting.

        Args:
            requested_for_employee_id: Employee the access would be for.
            items: Candidate items, each {entry_id, access_type?, duration_days?,
                start_date?, end_date?, justification?, form_instance_id?}.
            requested_by_employee_id: Submitter, used for on-behalf-of checks.
            request_type: GRANT_ACCESS | REVOKE_ACCESS | MODIFY_ACCESS.

        Returns:
            Dictionary with overall verdict, per-item verdicts, conflicts and the
            entry ids that still require a form, or an error envelope. No state changes.
        """
        if not isinstance(requested_for_employee_id, str):
            return self._refuse("E0000006", "Employee not found.",
                                ["requested_for_employee_id must be an employee_id string."])
        employee = self.config.employees.get(requested_for_employee_id)
        if employee is None:
            return self._refuse("E0000006", f"Employee {requested_for_employee_id} not found.",
                                ["No HR projection record for this employee_id."])
        if not isinstance(items, list) or not items:
            return self._refuse("E0000014", "The items list is malformed.",
                                ["items must be a non-empty list."])
        for index, spec in enumerate(items):
            if not isinstance(spec, dict) or not isinstance(spec.get("entry_id"), str) or not spec.get("entry_id"):
                return self._refuse("E0000014", "The items list is malformed.",
                                    [f"items[{index}] is missing a string entry_id."])
        if request_type not in REQUEST_TYPES:
            return self._refuse("E0000010", "Request validation failed.",
                                [f"Unknown request_type: '{request_type}'."])
        submitter_id = requested_by_employee_id or requested_for_employee_id
        if not isinstance(submitter_id, str):
            return self._refuse("E0000006", "Employee not found.",
                                ["requested_by_employee_id must be an employee_id string."])
        submitter = self.config.employees.get(submitter_id)
        if submitter is None:
            return self._refuse("E0000006", f"Employee {submitter_id} not found.",
                                ["No HR projection record for this employee_id."])
        submitter_type = self._on_behalf_type(employee, submitter_id)
        open_keys = self._open_item_keys(requested_for_employee_id)
        reserved: Dict[str, str] = {}
        results: List[dict] = []
        conflicts: List[dict] = []
        forms_required: List[str] = []
        verdicts: List[str] = []
        for index, spec in enumerate(items):
            entry = self.config.roles.get(spec["entry_id"])
            if entry is None:
                return self._refuse("E0000007", f"Catalogue entry {spec['entry_id']} not found.",
                                    ["No requestable role with this entry_id."])
            plan = self._plan_item(employee, entry, spec, request_type, submitter_type, index)
            key = plan["entry_id"] + "|" + plan["access_type"]
            existing_open = open_keys.get(key)
            reasons = list(plan["hard_reasons"]) + list(plan["policy_reasons"])
            if entry.form_id and plan["access_type"] == "GRANT" and entry.entry_id not in forms_required:
                forms_required.append(entry.entry_id)
            if existing_open:
                conflicts.append({"type": "DUPLICATE_OPEN_REQUEST",
                                  "request_id": self._request_of_item(existing_open),
                                  "item_id": existing_open})
                reasons = reasons + [{"code": "DUPLICATE_OPEN_REQUEST",
                                      "message": "An open request for this employee already covers this entry and access type."}]
            elif key in reserved:
                reasons = reasons + [{"code": "DUPLICATE_OPEN_REQUEST",
                                      "message": "The same entry and access type is requested twice in this submission."}]
            else:
                reserved[key] = plan["entry_id"]
            verdict = "INELIGIBLE" if reasons else "ELIGIBLE"
            verdicts.append(verdict)
            results.append({
                "entry_id": plan["entry_id"],
                "verdict": verdict,
                "reasons": reasons,
                "resolved_approval_levels": plan["levels"] if not reasons else [],
                "effective_start_date": plan["start_date"] if not reasons else None,
                "effective_end_date": plan["end_date"] if not reasons else None,
                "effective_duration_days": plan["duration_days"] if not reasons else None,
            })
        if all(verdict == "ELIGIBLE" for verdict in verdicts):
            overall = "ELIGIBLE"
        elif any(verdict == "ELIGIBLE" for verdict in verdicts):
            overall = "PARTIALLY_ELIGIBLE"
        else:
            overall = "INELIGIBLE"
        return {
            "overall": overall,
            "items": results,
            "conflicts": conflicts,
            "form_instances_required": forms_required,
        }

    def _request_of_item(self, item_id: str) -> Optional[str]:
        """Owning request of an item id (None when unknown)."""
        item = self.config.request_items.get(item_id)
        return item.request_id if item is not None else None

    # -- submission and lifecycle ------------------------------------------

    @tool
    def submit_request(self, requested_for_employee_id: str, items: List[dict],
                       justification: str,
                       request_type: str = "GRANT_ACCESS",
                       requested_by_employee_id: Optional[str] = None,
                       ticket_number: Optional[str] = None,
                       urgency: str = "NORMAL",
                       idempotency_key: Optional[str] = None) -> dict:
        """Submit an access request, creating its request_id, items, approvals and event.

        The whole request is validated before anything is written. A submission that
        is malformed, or that the policy does not accept (unknown employee, on-behalf
        not allowed, entry outside the requester's segments, deprecated or retired
        entry, terminated employee GRANT/MODIFY, employee on leave GRANT, or no
        resolvable approver), is refused and leaves the state exactly as it was.
        Only an accepted submission creates records; an item that duplicates an open
        request of the same employee is recorded as CANCELED (never approved).

        Args:
            requested_for_employee_id: Employee the access is for; becomes employee_id in the event.
            items: One to 25 items, each {entry_id, access_type?, duration_days?,
                start_date?, end_date?, justification?, form_instance_id?}.
            justification: Request-level business justification, at least 10 characters.
            request_type: GRANT_ACCESS | REVOKE_ACCESS | MODIFY_ACCESS.
            requested_by_employee_id: Submitter; defaults to the subject. Must be the
                subject, their manager, or an admin.
            ticket_number: Optional change/ticket reference carried into the event.
            urgency: LOW | NORMAL | HIGH; HIGH sets approval_due_at to created + 2 days.
            idempotency_key: Optional client retry key, max 64 characters.

        Returns:
            The full AccessRequest (items, approvals, handoff), or an error envelope.
        """
        # -- pure validation, no writes -------------------------------------
        if not isinstance(requested_for_employee_id, str):
            return self._refuse("E0000006", "Employee not found.",
                                ["requested_for_employee_id must be an employee_id string."])
        employee = self.config.employees.get(requested_for_employee_id)
        if employee is None:
            return self._refuse("E0000006", f"Employee {requested_for_employee_id} not found.",
                                ["No HR projection record for this employee_id."])
        if not isinstance(items, list) or not items:
            return self._refuse("E0000014", "The items list is malformed.",
                                ["items must be a non-empty list."])
        maximum = self.config.approval_window_config.max_items_per_request
        if len(items) > maximum:
            return self._refuse("E0000010", "Request validation failed.",
                                [f"items must contain at most {maximum} entries."])
        for index, spec in enumerate(items):
            if not isinstance(spec, dict) or not isinstance(spec.get("entry_id"), str) or not spec.get("entry_id"):
                return self._refuse("E0000014", "The items list is malformed.",
                                    [f"items[{index}] is missing a string entry_id."])
        if not isinstance(justification, str) or not (10 <= len(justification) <= 2000):
            return self._refuse("E0000010", "Request validation failed.",
                                ["justification must be between 10 and 2000 characters."])
        if request_type not in REQUEST_TYPES:
            return self._refuse("E0000010", "Request validation failed.",
                                [f"Unknown request_type: '{request_type}'."])
        if urgency not in URGENCIES:
            return self._refuse("E0000010", "Request validation failed.",
                                [f"Unknown urgency: '{urgency}'."])
        if ticket_number is not None and (not isinstance(ticket_number, str) or len(ticket_number) > 40):
            return self._refuse("E0000010", "Request validation failed.",
                                ["ticket_number must be a string of at most 40 characters."])
        if idempotency_key is not None and (not isinstance(idempotency_key, str) or len(idempotency_key) > 64):
            return self._refuse("E0000010", "Request validation failed.",
                                ["idempotency_key must be a string of at most 64 characters."])
        submitter_id = requested_by_employee_id if requested_by_employee_id is not None else requested_for_employee_id
        if not isinstance(submitter_id, str):
            return self._refuse("E0000006", "Employee not found.",
                                ["requested_by_employee_id must be an employee_id string."])
        submitter = self.config.employees.get(submitter_id)
        if submitter is None:
            return self._refuse("E0000006", f"Employee {submitter_id} not found.",
                                ["No HR projection record for this employee_id."])
        if idempotency_key is not None:
            for request_id in sorted(self.config.requests):
                existing = self.config.requests[request_id]
                if existing.idempotency_key != idempotency_key:
                    continue
                if (existing.requested_for_employee_id == requested_for_employee_id
                        and existing.request_type == request_type):
                    return self._request_view(existing)
                return self._refuse(
                    "E0000027", "An access request with this idempotency key already exists.",
                    ["The same idempotency_key was previously used with a different request body."])

        submitter_type = self._on_behalf_type(employee, submitter_id)
        plans: List[dict] = []
        for index, spec in enumerate(items):
            entry = self.config.roles.get(spec["entry_id"])
            if entry is None:
                return self._refuse("E0000007", f"Catalogue entry {spec['entry_id']} not found.",
                                    ["No requestable role with this entry_id."])
            plans.append(self._plan_item(employee, entry, spec, request_type, submitter_type, index))

        hard_causes: List[str] = []
        for plan in plans:
            for reason in plan["hard_reasons"]:
                hard_causes.append(f"items[{plan['index']}]: {reason['code']} - {reason['message']}")
        if hard_causes:
            return self._refuse("E0000010", "Request validation failed.", hard_causes)

        policy_causes: List[str] = []
        for plan in plans:
            for reason in plan["policy_reasons"]:
                policy_causes.append(f"items[{plan['index']}]: {reason['code']} - {reason['message']}")
        if policy_causes:
            return self._refuse("E0000029", "The access request was refused at submission.",
                                policy_causes)

        # -- accepted: reconcile the lazy clock rules, then write -----------
        self._apply_time_rules()
        open_keys = self._open_item_keys(requested_for_employee_id)
        reserved: Dict[str, str] = {}
        next_item_seq = self.config.counters.item_seq
        for offset, plan in enumerate(plans):
            plan["predicted_item_id"] = "itm-" + f"{next_item_seq + offset + 1:06d}"
        for plan in plans:
            key = plan["entry_id"] + "|" + plan["access_type"]
            duplicate_of = open_keys.get(key) or reserved.get(key)
            if duplicate_of:
                plan["duplicate_of"] = duplicate_of
            else:
                reserved[key] = plan["predicted_item_id"]

        now = self._now()
        request_seq = self._bump("request_seq")
        request_id = "req" + f"{request_seq:017d}"
        due_days = self.config.approval_window_config.approval_due_days_high_urgency if urgency == "HIGH" \
            else self.config.approval_window_config.approval_due_days
        request = AccessRequest(
            request_id=request_id,
            number="REQ" + f"{10240 + request_seq:07d}",
            request_type=request_type,
            status="SUBMITTED",
            requested_for_employee_id=requested_for_employee_id,
            requested_for_name=employee.display_name,
            requested_by_employee_id=submitter_id,
            requested_by_type=submitter_type if submitter_type is not None else "SERVICE",
            justification=justification,
            ticket_number=ticket_number,
            urgency=urgency,
            created=now,
            last_updated=now,
            last_updated_by=submitter_id,
            approval_due_at=_add_days(now, due_days),
            expires_at=_add_days(now, self.config.approval_window_config.request_expiry_days),
            resolved=None,
            resolution_reason=None,
            requested_item_count=len(plans),
            approved_item_count=0,
            denied_item_count=0,
            handoff=None,
            idempotency_key=idempotency_key,
        )
        self.config.requests[request_id] = request
        self._audit(request_id, "REQUEST_SUBMITTED", submitter_id,
                    AuditDetail(item_count=len(plans), request_type=request_type))

        created_items: List[RequestItem] = []
        for plan in plans:
            entry = plan["entry"]
            sequence = self._bump("item_seq")
            item = RequestItem(
                item_id="itm-" + f"{sequence:06d}",
                number="RITM" + f"{10240 + sequence:07d}",
                request_id=request_id,
                entry_id=entry.entry_id,
                role_id=entry.role_id,
                role_display_name=entry.display_name,
                application=entry.application,
                access_type=plan["access_type"],
                status="PENDING",
                duration_days=plan["duration_days"],
                start_date=plan["start_date"],
                end_date=plan["end_date"],
                justification=plan["justification"],
                form_instance_id=plan["form_instance_id"],
                duplicate_of_item_id=None,
            )
            if plan["duplicate_of"]:
                item.status = "CANCELED"
                item.duplicate_of_item_id = plan["duplicate_of"]
                self._audit(request_id, "ITEM_REJECTED", "system",
                            AuditDetail(item_id=item.item_id, entry_id=entry.entry_id,
                                        reason="DUPLICATE_OPEN_REQUEST"))
            elif not entry.requires_approval:
                item.status = "APPROVED"
                self._audit(request_id, "ITEM_ADDED", submitter_id,
                            AuditDetail(item_id=item.item_id, entry_id=entry.entry_id))
            else:
                self._audit(request_id, "ITEM_ADDED", submitter_id,
                            AuditDetail(item_id=item.item_id, entry_id=entry.entry_id))
            self.config.request_items[item.item_id] = item
            created_items.append(item)

        for plan, item in zip(plans, created_items):
            if item.status != "PENDING":
                continue
            for level in plan["levels"]:
                sequence = self._bump("approval_seq")
                approval_id = "apr-" + _uuid_like(sequence)
                first = level["sequence"] == 1
                task = ApprovalTask(
                    approval_id=approval_id,
                    request_id=request_id,
                    item_id=item.item_id,
                    approver_employee_id=level["approver_employee_id"],
                    approver_display_name=level["approver_display_name"],
                    approver_type=level["approver_type"],
                    sequence=level["sequence"],
                    status="PENDING" if first else "WAITING",
                    created=now,
                    activated_at=now if first else None,
                    due_at=_add_days(now, self.config.approval_window_config.approval_due_days) if first else None,
                    escalation_level=0,
                    escalated_from_employee_id=None,
                    reassigned_from_employee_id=None,
                    decided_at=None,
                    decided_by_employee_id=None,
                    decision_comment=None,
                )
                self.config.approval_tasks[approval_id] = task
                self._audit(request_id, "APPROVAL_CREATED", "system",
                            AuditDetail(approval_id=approval_id,
                                        approver_employee_id=task.approver_employee_id,
                                        sequence=task.sequence))

        statuses = [item.status for item in created_items]
        approved = [item for item in created_items if item.status == "APPROVED"]
        request.approved_item_count = len(approved)
        request.denied_item_count = sum(1 for item in created_items
                                        if item.status in ("DENIED", "REJECTED"))
        if any(status == "PENDING" for status in statuses):
            request.status = "PENDING_APPROVAL"
            request.resolution_reason = None
        else:
            if approved and len(approved) == len(statuses):
                request.status = "APPROVED"
                request.resolution_reason = "ALL_ITEMS_APPROVED"
            elif approved:
                request.status = "PARTIALLY_APPROVED"
                request.resolution_reason = "PARTIAL_APPROVAL"
            else:
                request.status = "CANCELED"
                request.resolution_reason = "DUPLICATE_OPEN_REQUEST"
            request.resolved = now
            self._audit(request_id, "REQUEST_RESOLVED", "system",
                        AuditDetail(status=request.status,
                                    resolution_reason=request.resolution_reason))
            if request.status in ("APPROVED", "PARTIALLY_APPROVED") and approved:
                self._emit_event(request)
        request.last_updated = now
        request.last_updated_by = submitter_id
        return self._request_view(request)

    @tool
    def list_requests(self, status: Optional[List[str]] = None,
                      requested_for_employee_id: Optional[str] = None,
                      requested_by_employee_id: Optional[str] = None,
                      request_type: Optional[str] = None,
                      access_type: Optional[str] = None,
                      created_from: Optional[str] = None,
                      created_to: Optional[str] = None,
                      resolved_only: bool = False,
                      order_by: str = "created desc",
                      top: int = 25, after: Optional[str] = None) -> dict:
        """Find requests by status, subject, submitter or date to triage open work.

        Args:
            status: One or more request statuses.
            requested_for_employee_id: Subject employee filter.
            requested_by_employee_id: Submitter employee filter.
            request_type: GRANT_ACCESS | REVOKE_ACCESS | MODIFY_ACCESS.
            access_type: GRANT | REVOKE | MODIFY across contained items.
            created_from: ISO-8601 lower bound on created.
            created_to: ISO-8601 upper bound on created.
            resolved_only: Return only terminal requests.
            order_by: Sort expression, default 'created desc'.
            top: Page size, default 25, max 200.
            after: Opaque pagination cursor.

        Returns:
            Dictionary with a value list of sparse request summaries and
            next_cursor, or an error envelope.
        """
        statuses: Optional[List[str]] = None
        if status is not None:
            if isinstance(status, str):
                statuses = [status]
            elif isinstance(status, list):
                statuses = list(status)
            else:
                return self._refuse("E0000001", "Invalid filter value.",
                                    ["status must be a string or a list of strings."])
            for value in statuses:
                if value not in REQUEST_STATUSES:
                    return self._refuse("E0000001", "Invalid filter value.",
                                        [f"Unknown request status: '{value}'."])
        if request_type is not None and request_type not in REQUEST_TYPES:
            return self._refuse("E0000001", "Invalid filter value.",
                                [f"Unknown request_type: '{request_type}'."])
        if access_type is not None and access_type not in ACCESS_TYPES:
            return self._refuse("E0000001", "Invalid filter value.",
                                [f"Unknown access_type: '{access_type}'."])
        from_dt = _parse_ts(created_from)
        to_dt = _parse_ts(created_to)
        if created_from is not None and from_dt is None:
            return self._refuse("E0000001", "Invalid filter value.",
                                ["created_from must be an ISO-8601 timestamp."])
        if created_to is not None and to_dt is None:
            return self._refuse("E0000001", "Invalid filter value.",
                                ["created_to must be an ISO-8601 timestamp."])
        if from_dt is not None and to_dt is not None and from_dt > to_dt:
            return self._refuse("E0000011", "Invalid date range.",
                                ["created_from must not be after created_to."])
        if order_by not in ("created desc", "created asc"):
            return self._refuse("E0000001", "Invalid filter value.",
                                [f"Unsupported order_by: '{order_by}'."])
        rows: List[dict] = []
        for request_id in sorted(self.config.requests):
            request = self.config.requests[request_id]
            if statuses is not None and request.status not in statuses:
                continue
            if requested_for_employee_id is not None and request.requested_for_employee_id != requested_for_employee_id:
                continue
            if requested_by_employee_id is not None and request.requested_by_employee_id != requested_by_employee_id:
                continue
            if request_type is not None and request.request_type != request_type:
                continue
            created_dt = _parse_ts(request.created)
            if from_dt is not None and (created_dt is None or created_dt < from_dt):
                continue
            if to_dt is not None and (created_dt is None or created_dt > to_dt):
                continue
            if resolved_only and request.status not in TERMINAL_REQUEST_STATUSES:
                continue
            if access_type is not None and not any(item.access_type == access_type
                                                   for item in self._items_of(request_id)):
                continue
            rows.append({
                "request_id": request.request_id,
                "number": request.number,
                "status": request.status,
                "requested_for_employee_id": request.requested_for_employee_id,
                "request_type": request.request_type,
                "created": request.created,
                "resolved": request.resolved,
                "requested_item_count": request.requested_item_count,
                "approved_item_count": request.approved_item_count,
            })
        rows.sort(key=lambda row: (row["created"], row["request_id"]),
                  reverse=order_by.endswith("desc"))
        return self._page(rows, top, after)

    @tool
    def get_request(self, request_id: str, include_items: bool = True,
                    include_approvals: bool = True, include_handoff: bool = True) -> dict:
        """Read the whole request record — items, approvals and handoff — in one call.

        Args:
            request_id: Request to read.
            include_items: Embed the RequestItem list.
            include_approvals: Embed the ApprovalTask list.
            include_handoff: Embed the handoff block.

        Returns:
            The full AccessRequest. The response never contains a grant,
            assignment or provisioned field.
        """
        if not isinstance(request_id, str):
            return self._refuse("E0000008", "Access request not found.",
                                ["request_id must be a request_id string."])
        request = self.config.requests.get(request_id)
        if request is None:
            return self._refuse("E0000008", f"Access request {request_id} not found.",
                                ["No access request with this request_id."])
        return self._request_view(request, include_items, include_approvals, include_handoff)

    @tool
    def cancel_request(self, request_id: str, canceled_by_employee_id: str,
                       reason: Optional[str] = None) -> dict:
        """Withdraw a request that has not yet passed the approval step.

        Args:
            request_id: Request to withdraw.
            canceled_by_employee_id: Actor; must be the original submitter or an admin.
            reason: Optional withdrawal comment, max 500 characters.

        Returns:
            Dictionary with the request id, number, CANCELED status, resolution
            reason and resolved time, or an error envelope. Emits no event.
        """
        if not isinstance(request_id, str):
            return self._refuse("E0000008", "Access request not found.",
                                ["request_id must be a request_id string."])
        request = self.config.requests.get(request_id)
        if request is None:
            return self._refuse("E0000008", f"Access request {request_id} not found.",
                                ["No access request with this request_id."])
        if reason is not None and (not isinstance(reason, str) or len(reason) > 500):
            return self._refuse("E0000010", "Request validation failed.",
                                ["reason must be a string of at most 500 characters."])
        if not isinstance(canceled_by_employee_id, str):
            return self._refuse("E0000006", "Employee not found.",
                                ["canceled_by_employee_id must be an employee_id string."])
        actor = self.config.employees.get(canceled_by_employee_id)
        if actor is None:
            return self._refuse("E0000006", f"Employee {canceled_by_employee_id} not found.",
                                ["No HR projection record for this employee_id."])
        if (canceled_by_employee_id != request.requested_by_employee_id
                and not self._is_admin(canceled_by_employee_id)):
            return self._refuse("E0000022",
                                f"Employee {canceled_by_employee_id} may not cancel {request_id}.",
                                ["Only the original submitter or an admin may cancel."])
        if request.status != "PENDING_APPROVAL":
            return self._refuse("E0000021", f"Access request {request_id} can no longer be canceled.",
                                ["A request can be canceled only while it is pending approval."])
        if self._is_expired(request):
            return self._refuse("E0000021", f"Access request {request_id} can no longer be canceled.",
                                ["APPROVAL_WINDOW_EXPIRED: the approval window has elapsed."])
        if any(item.status in ("APPROVED", "DENIED") for item in self._items_of(request_id)):
            return self._refuse("E0000021", f"Access request {request_id} can no longer be canceled.",
                                ["A request can be canceled only if it has not passed the approval step."])
        if any(task.status in ("APPROVED", "DENIED") for task in self._tasks_of(request_id)):
            return self._refuse("E0000021", f"Access request {request_id} can no longer be canceled.",
                                ["A request can be canceled only if it has not passed the approval step."])
        self._apply_time_rules()
        now = self._now()
        for item in self._items_of(request_id):
            if item.status in ("PENDING", "WAITING"):
                item.status = "CANCELED"
        for task in self._tasks_of(request_id):
            if task.status in ("PENDING", "WAITING"):
                task.status = "CANCELED"
        request.status = "CANCELED"
        request.resolution_reason = "REQUEST_WITHDRAWN"
        request.resolved = now
        request.last_updated = now
        request.last_updated_by = canceled_by_employee_id
        self._audit(request_id, "REQUEST_CANCELED", canceled_by_employee_id,
                    AuditDetail(reason="REQUEST_WITHDRAWN"))
        return {
            "request_id": request.request_id,
            "number": request.number,
            "status": request.status,
            "resolution_reason": request.resolution_reason,
            "resolved": request.resolved,
            "comment": reason,
        }

    # -- approval tools ----------------------------------------------------

    @tool
    def list_approvals(self, approver_employee_id: Optional[str] = None,
                       status: Optional[List[str]] = None,
                       request_id: Optional[str] = None,
                       item_id: Optional[str] = None,
                       escalation_level: Optional[int] = None,
                       due_before: Optional[str] = None,
                       top: int = 25, after: Optional[str] = None) -> dict:
        """List the approver inbox: what is waiting on an approver and what is coming due.

        Args:
            approver_employee_id: Approver whose inbox is listed.
            status: One or more approval statuses, default PENDING.
            request_id: Restrict to one request.
            item_id: Restrict to one line item.
            escalation_level: Restrict to escalation level 0 or 1.
            due_before: ISO-8601 upper bound on due_at.
            top: Page size, default 25, max 200.
            after: Opaque pagination cursor.

        Returns:
            Dictionary with a value list of approval summaries ordered by due_at
            ascending and next_cursor, or an error envelope.
        """
        statuses = list(status) if isinstance(status, list) else ([status] if isinstance(status, str) else ["PENDING"])
        for value in statuses:
            if value not in APPROVAL_STATUSES:
                return self._refuse("E0000001", "Invalid filter value.",
                                    [f"Unknown approval status: '{value}'."])
        if escalation_level is not None and (not isinstance(escalation_level, int)
                                             or isinstance(escalation_level, bool)
                                             or escalation_level not in (0, 1)):
            return self._refuse("E0000001", "Invalid filter value.",
                                ["escalation_level must be 0 or 1."])
        due_before_dt = _parse_ts(due_before)
        if due_before is not None and due_before_dt is None:
            return self._refuse("E0000001", "Invalid filter value.",
                                ["due_before must be an ISO-8601 timestamp."])
        rows: List[dict] = []
        for approval_id in sorted(self.config.approval_tasks):
            task = self.config.approval_tasks[approval_id]
            if statuses and task.status not in statuses:
                continue
            if approver_employee_id is not None and task.approver_employee_id != approver_employee_id:
                continue
            if request_id is not None and task.request_id != request_id:
                continue
            if item_id is not None and task.item_id != item_id:
                continue
            if escalation_level is not None and task.escalation_level != escalation_level:
                continue
            due_dt = _parse_ts(task.due_at)
            if due_before_dt is not None and (due_dt is None or due_dt > due_before_dt):
                continue
            request = self.config.requests.get(task.request_id)
            item = self.config.request_items.get(task.item_id)
            rows.append({
                "approval_id": task.approval_id,
                "request_id": task.request_id,
                "number": request.number if request is not None else None,
                "item_id": task.item_id,
                "role_display_name": item.role_display_name if item is not None else None,
                "requested_for_employee_id": request.requested_for_employee_id if request is not None else None,
                "requested_for_name": request.requested_for_name if request is not None else None,
                "requested_by_type": request.requested_by_type if request is not None else None,
                "approver_employee_id": task.approver_employee_id,
                "approver_type": task.approver_type,
                "sequence": task.sequence,
                "status": task.status,
                "created": task.created,
                "due_at": task.due_at,
                "escalation_level": task.escalation_level,
            })
        rows.sort(key=lambda row: (row["due_at"] or "9999-12-31T23:59:59Z", row["approval_id"]))
        return self._page(rows, top, after)

    @tool
    def get_approval(self, approval_id: str) -> dict:
        """Read one approval task with the item and request context needed to decide it.

        Args:
            approval_id: Approval task to read.

        Returns:
            The ApprovalTask plus item, request summary and prior_decisions, or an
            error envelope when the approval is unknown.
        """
        if not isinstance(approval_id, str):
            return self._refuse("E0000012", "Approval not found.",
                                ["approval_id must be an approval_id string."])
        task = self.config.approval_tasks.get(approval_id)
        if task is None:
            return self._refuse("E0000012", f"Approval {approval_id} not found.",
                                ["No approval task with this approval_id."])
        payload = task.model_dump()
        item = self.config.request_items.get(task.item_id)
        request = self.config.requests.get(task.request_id)
        if item is not None:
            payload["item"] = {
                "entry_id": item.entry_id,
                "role_id": item.role_id,
                "role_display_name": item.role_display_name,
                "access_type": item.access_type,
                "duration_days": item.duration_days,
                "start_date": item.start_date,
                "end_date": item.end_date,
                "justification": item.justification,
            }
        if request is not None:
            payload["request"] = {
                "number": request.number,
                "request_type": request.request_type,
                "requested_for_employee_id": request.requested_for_employee_id,
                "requested_by_type": request.requested_by_type,
                "justification": request.justification,
                "ticket_number": request.ticket_number,
                "expires_at": request.expires_at,
            }
        prior: List[dict] = []
        for other in self._tasks_of_item(task.item_id):
            if other.sequence >= task.sequence:
                continue
            if other.status not in ("APPROVED", "DENIED", "CANCELED", "EXPIRED", "REASSIGNED"):
                continue
            prior.append({
                "approval_id": other.approval_id,
                "sequence": other.sequence,
                "status": other.status,
                "decided_by_employee_id": other.decided_by_employee_id,
                "decided_at": other.decided_at,
            })
        payload["prior_decisions"] = prior
        return payload

    @tool
    def decide_approval(self, approval_ids: List[str], decision: str,
                        decided_by_employee_id: str, comment: Optional[str] = None,
                        admin_override: bool = False) -> dict:
        """Record approval decisions, activating the next level and resolving the request.

        Ownership is validated against the approver who owns the task once the
        overdue escalation is taken into account, so a call that is refused never
        mutates the state.

        Args:
            approval_ids: One to 50 approval task ids to decide together.
            decision: approve or reject.
            decided_by_employee_id: Acting approver; must own each task unless admin_override is set.
            comment: Required at least 10 characters when rejecting, otherwise up to 1000.
            admin_override: Allow an admin actor to decide a task they do not own.

        Returns:
            Dictionary with decisions, the resulting request summary and the
            emitted event (or null), or an error envelope.
        """
        if not isinstance(approval_ids, list) or not approval_ids:
            return self._refuse("E0000010", "Request validation failed.",
                                ["approval_ids must be a non-empty list."])
        if len(approval_ids) > 50:
            return self._refuse("E0000010", "Request validation failed.",
                                ["approval_ids must contain at most 50 ids."])
        if decision not in ("approve", "reject"):
            return self._refuse("E0000010", "Request validation failed.",
                                ["decision must be 'approve' or 'reject'."])
        if comment is not None and not isinstance(comment, str):
            return self._refuse("E0000010", "Request validation failed.",
                                ["comment must be a string."])
        if comment is not None and len(comment) > 1000:
            return self._refuse("E0000010", "Request validation failed.",
                                ["comment must be at most 1000 characters."])
        if decision == "reject" and (not isinstance(comment, str) or len(comment) < 10):
            return self._refuse("E0000023", "A rejection comment is required.",
                                ["comment must be at least 10 characters when rejecting."])
        if not isinstance(decided_by_employee_id, str):
            return self._refuse("E0000006", "Employee not found.",
                                ["decided_by_employee_id must be an employee_id string."])
        if self.config.employees.get(decided_by_employee_id) is None:
            return self._refuse("E0000006", f"Employee {decided_by_employee_id} not found.",
                                ["No HR projection record for this employee_id."])
        tasks: List[ApprovalTask] = []
        for approval_id in approval_ids:
            if not isinstance(approval_id, str):
                return self._refuse("E0000012", "Approval not found.",
                                    ["approval_ids must contain approval_id strings."])
            task = self.config.approval_tasks.get(approval_id)
            if task is None:
                return self._refuse("E0000012", f"Approval {approval_id} not found.",
                                    ["No approval task with this approval_id."])
            tasks.append(task)
        now_dt = self._now_dt()
        for task in tasks:
            if task.status in ("APPROVED", "DENIED", "REASSIGNED"):
                return self._refuse("E0000018", f"Approval {task.approval_id} was already decided.",
                                    ["Only approvals in status PENDING can be decided."])
            if task.status != "PENDING":
                return self._refuse("E0000019", f"Approval {task.approval_id} is not decidable.",
                                    [f"A task in status {task.status} cannot be decided."])
            owner = self._effective_approver(task)
            if owner != decided_by_employee_id:
                if not (admin_override and self._is_admin(decided_by_employee_id)):
                    if owner != task.approver_employee_id:
                        return self._refuse(
                            "E0000020",
                            f"Approval {task.approval_id} has been escalated to {owner}.",
                            ["Only the escalated approver or an admin with override may decide it."])
                    return self._refuse("E0000020",
                                        f"Employee {decided_by_employee_id} does not own approval {task.approval_id}.",
                                        ["Only the approval owner or an admin with override may decide."])
            request = self.config.requests.get(task.request_id)
            if request is None or request.status in TERMINAL_REQUEST_STATUSES:
                return self._refuse("E0000019", f"Request {task.request_id} is not open.",
                                    ["The request is already resolved."])
            if self._is_expired(request, now_dt):
                return self._refuse("E0000019", f"Approval {task.approval_id} is not decidable.",
                                    ["APPROVAL_WINDOW_EXPIRED: the approval window has elapsed."])
        self._apply_time_rules()
        now = self._now()
        decisions: List[dict] = []
        touched: List[str] = []
        for task in tasks:
            item = self.config.request_items[task.item_id]
            task.decided_at = now
            task.decided_by_employee_id = decided_by_employee_id
            task.decision_comment = comment
            if decision == "approve":
                task.status = "APPROVED"
                remaining = [other for other in self._tasks_of_item(task.item_id)
                             if other.approval_id != task.approval_id
                             and other.status in ("PENDING", "WAITING")]
                for waiting in [other for other in remaining if other.status == "WAITING"]:
                    waiting.status = "PENDING"
                    waiting.activated_at = now
                    waiting.due_at = _add_days(now, self.config.approval_window_config.approval_due_days)
                    self._audit(task.request_id, "APPROVAL_ACTIVATED", "system",
                                AuditDetail(approval_id=waiting.approval_id,
                                            sequence=waiting.sequence))
                if not any(other.status == "PENDING" for other in remaining):
                    item.status = "APPROVED"
            else:
                task.status = "DENIED"
                item.status = "DENIED"
                for other in self._tasks_of_item(task.item_id):
                    if other.sequence > task.sequence and other.status == "WAITING":
                        other.status = "CANCELED"
            self._audit(task.request_id, "APPROVAL_DECIDED", decided_by_employee_id,
                        AuditDetail(approval_id=task.approval_id,
                                    decision="approve" if decision == "approve" else "reject"))
            decisions.append({
                "approval_id": task.approval_id,
                "status": task.status,
                "item_id": task.item_id,
                "item_status": item.status,
                "decided_at": task.decided_at,
            })
            if task.request_id not in touched:
                touched.append(task.request_id)
        event_info = None
        primary = self.config.requests.get(tasks[0].request_id)
        for request_id in touched:
            request = self.config.requests[request_id]
            request.last_updated = now
            request.last_updated_by = decided_by_employee_id
            event = self._resolve_request(request)
            if event is not None:
                event_info = {"event_id": event.event_id, "delivery_status": event.delivery_status}
        if primary is None:
            return {
                "decisions": decisions,
                "request": None,
                "event": event_info,
            }
        return {
            "decisions": decisions,
            "request": {
                "request_id": primary.request_id,
                "status": primary.status,
                "resolved": primary.resolved,
                "resolution_reason": primary.resolution_reason,
                "approved_item_count": primary.approved_item_count,
                "denied_item_count": primary.denied_item_count,
            },
            "event": event_info,
        }

    @tool
    def reassign_approval(self, approval_id: str, reassign_to_employee_id: str,
                          reassigned_by_employee_id: str, reason: str) -> dict:
        """Delegate a pending approval to an available delegate.

        Args:
            approval_id: Task to delegate.
            reassign_to_employee_id: Delegate who will own the task.
            reassigned_by_employee_id: Actor performing the delegation.
            reason: Delegation reason, at least 10 characters.

        Returns:
            The updated ApprovalTask plus a request status summary, or an error envelope.
        """
        if not isinstance(approval_id, str):
            return self._refuse("E0000012", "Approval not found.",
                                ["approval_id must be an approval_id string."])
        task = self.config.approval_tasks.get(approval_id)
        if task is None:
            return self._refuse("E0000012", f"Approval {approval_id} not found.",
                                ["No approval task with this approval_id."])
        if task.status in ("APPROVED", "DENIED", "REASSIGNED"):
            return self._refuse("E0000018", f"Approval {approval_id} was already decided.",
                                ["Only approvals in status PENDING can be reassigned."])
        if task.status != "PENDING":
            return self._refuse("E0000019", f"Approval {approval_id} is not reassignable.",
                                [f"A task in status {task.status} cannot be reassigned."])
        if not isinstance(reason, str) or len(reason) < 10:
            return self._refuse("E0000010", "Request validation failed.",
                                ["reason must be at least 10 characters."])
        if not isinstance(reassigned_by_employee_id, str):
            return self._refuse("E0000006", "Employee not found.",
                                ["reassigned_by_employee_id must be an employee_id string."])
        if self.config.employees.get(reassigned_by_employee_id) is None:
            return self._refuse("E0000006", f"Employee {reassigned_by_employee_id} not found.",
                                ["No HR projection record for this employee_id."])
        current = self._effective_approver(task)
        allowed = reassigned_by_employee_id == current
        current_employee = self.config.employees.get(current)
        if not allowed and current_employee is not None and current_employee.manager_id == reassigned_by_employee_id:
            allowed = True
        if not allowed and self._is_admin(reassigned_by_employee_id):
            allowed = True
        if not allowed:
            return self._refuse("E0000024",
                                f"Employee {reassigned_by_employee_id} may not reassign {approval_id}.",
                                ["Only the current approver, their manager, or an admin may reassign."])
        if not isinstance(reassign_to_employee_id, str):
            return self._refuse("E0000013", "Invalid delegate.",
                                ["reassign_to_employee_id must be an employee_id string."])
        delegate = self.config.employees.get(reassign_to_employee_id)
        request = self.config.requests.get(task.request_id)
        requester_id = request.requested_for_employee_id if request is not None else None
        if (delegate is None or delegate.employment_status != "active"
                or delegate.management_level < 2 or reassign_to_employee_id == requester_id):
            return self._refuse("E0000013", "Invalid delegate.",
                                ["The delegate must be an active employee with management_level >= 2 and must not be the requester."])
        if request is not None and (request.status in TERMINAL_REQUEST_STATUSES or self._is_expired(request)):
            return self._refuse("E0000019", f"Request {task.request_id} is not open.",
                                ["The request is already resolved."])
        self._apply_time_rules()
        now = self._now()
        previous = task.approver_employee_id
        task.reassigned_from_employee_id = previous
        task.approver_employee_id = delegate.employee_id
        task.approver_display_name = delegate.display_name
        task.approver_type = "manager_delegate"
        task.due_at = _add_days(now, self.config.approval_window_config.approval_due_days)
        self._audit(task.request_id, "APPROVAL_REASSIGNED", reassigned_by_employee_id,
                    AuditDetail(approval_id=task.approval_id,
                                reassigned_to_employee_id=delegate.employee_id))
        if request is not None:
            request.last_updated = now
            request.last_updated_by = reassigned_by_employee_id
        payload = task.model_dump()
        payload["request"] = {
            "request_id": task.request_id,
            "status": request.status if request is not None else None,
        }
        return payload

    # -- handoff (outbox) --------------------------------------------------

    @tool
    def list_approval_events(self, request_id: Optional[str] = None,
                             delivery_status: Optional[str] = None,
                             delivery_target: Optional[str] = None,
                             time_from: Optional[str] = None,
                             time_to: Optional[str] = None,
                             top: int = 25, after: Optional[str] = None) -> dict:
        """See which approved decisions have been transferred to the console.

        Args:
            request_id: Filter by the event subject / request_id.
            delivery_status: PENDING | DELIVERED | FAILED.
            delivery_target: Registered delivery target filter.
            time_from: ISO-8601 lower bound on event time.
            time_to: ISO-8601 upper bound on event time.
            top: Page size, default 25, max 200.
            after: Opaque pagination cursor.

        Returns:
            Dictionary with a value list of sparse event summaries and next_cursor,
            or an error envelope.
        """
        if delivery_status is not None and delivery_status not in ("PENDING", "DELIVERED", "FAILED"):
            return self._refuse("E0000001", "Invalid filter value.",
                                [f"Unknown delivery_status: '{delivery_status}'."])
        from_dt = _parse_ts(time_from)
        to_dt = _parse_ts(time_to)
        if time_from is not None and from_dt is None:
            return self._refuse("E0000001", "Invalid filter value.",
                                ["time_from must be an ISO-8601 timestamp."])
        if time_to is not None and to_dt is None:
            return self._refuse("E0000001", "Invalid filter value.",
                                ["time_to must be an ISO-8601 timestamp."])
        if from_dt is not None and to_dt is not None and from_dt > to_dt:
            return self._refuse("E0000011", "Invalid date range.",
                                ["time_from must not be after time_to."])
        rows: List[dict] = []
        for event_id in sorted(self.config.events):
            event = self.config.events[event_id]
            if request_id is not None and event.subject != request_id:
                continue
            if delivery_status is not None and event.delivery_status != delivery_status:
                continue
            if delivery_target is not None and event.delivery_target != delivery_target:
                continue
            event_dt = _parse_ts(event.time)
            if from_dt is not None and (event_dt is None or event_dt < from_dt):
                continue
            if to_dt is not None and (event_dt is None or event_dt > to_dt):
                continue
            rows.append({
                "event_id": event.event_id,
                "subject": event.subject,
                "time": event.time,
                "data": {
                    "employee_id": event.data.employee_id,
                    "decision": event.data.decision,
                    "approved_roles": [{"role_id": role.role_id} for role in event.data.approved_roles],
                },
                "delivery_status": event.delivery_status,
                "delivered_at": event.delivered_at,
                "delivery_target": event.delivery_target,
                "attempt_count": len(event.delivery_attempts),
            })
        rows.sort(key=lambda row: (row["time"], row["event_id"]))
        return self._page(rows, top, after)

    @tool
    def get_approval_event(self, event_id: str) -> dict:
        """Read the full CloudEvents envelope, its payload, attempts and receipt.

        Args:
            event_id: Event to read.

        Returns:
            The complete envelope, delivery_attempts and receipt (null while
            undelivered), or an error envelope.
        """
        if not isinstance(event_id, str):
            return self._refuse("E0000015", "Event not found.",
                                ["event_id must be an event_id string."])
        event = self.config.events.get(event_id)
        if event is None:
            return self._refuse("E0000015", f"Event {event_id} not found.",
                                ["No approval event with this event_id."])
        return event.model_dump()

    def _delivery_reply(self, event: ApprovalEvent, target_name: str,
                        receipt: DeliveryReceipt) -> dict:
        """Uniform delivered/replayed response for one target receipt."""
        return {
            "event_id": event.event_id,
            "delivery_status": event.delivery_status,
            "delivered_at": event.delivered_at,
            "target": target_name,
            "receipt": receipt.model_dump(),
        }

    @tool
    def deliver_approval_event(self, event_id: str,
                               delivery_target: Optional[str] = "identity-console-access-approval-intake",
                               idempotency_key: Optional[str] = None,
                               target_available: bool = True) -> dict:
        """Transfer an approved decision into a registered target, idempotently.

        Each delivery target holds at most one receipt per event, so repeating a
        delivery to the same target replays the stored receipt and never allocates
        a second intake record. Setting target_available to false simulates an
        unreachable target: the attempt is recorded as FAILED with an http_status
        and an error_code, and once max_delivery_attempts attempts have failed the
        event is frozen with DELIVERY_ATTEMPTS_EXHAUSTED until the target is
        available again.

        Args:
            event_id: Event to deliver.
            delivery_target: Registered target; must exist and be enabled.
            idempotency_key: Dedupe key, defaulting to data.idempotency_key (the
                request_id); a key already used for another target of this event
                replays that stored receipt.
            target_available: False records a failed delivery attempt instead of
                transferring the decision.

        Returns:
            Dictionary with the event id, delivery status, delivered time, target
            and the receipt echoing the transferred request_id, employee_id and
            approved role ids with provisioning_effect 'none'; a failed attempt
            returns delivery_status FAILED with its attempt number, http_status and
            error_code and a null receipt; otherwise an error envelope.
        """
        if not isinstance(event_id, str):
            return self._refuse("E0000015", "Event not found.",
                                ["event_id must be an event_id string."])
        event = self.config.events.get(event_id)
        if event is None:
            return self._refuse("E0000015", f"Event {event_id} not found.",
                                ["No approval event with this event_id."])
        if idempotency_key is not None and (not isinstance(idempotency_key, str) or len(idempotency_key) > 64):
            return self._refuse("E0000010", "Request validation failed.",
                                ["idempotency_key must be a string of at most 64 characters."])
        if delivery_target is not None and not isinstance(delivery_target, str):
            return self._refuse("E0000010", "Request validation failed.",
                                ["delivery_target must be a target name string."])
        target_name = delivery_target if delivery_target else event.delivery_target
        target = self.config.delivery_targets.get(target_name)
        if target is None or not target.enabled:
            return self._refuse("E0000025", f"Delivery target '{target_name}' is unknown or disabled.",
                                ["DELIVERY_TARGET_UNAVAILABLE: only registered and enabled delivery targets may be used."])
        request = self.config.requests.get(event.subject)
        if (request is None or request.status not in ("APPROVED", "PARTIALLY_APPROVED")
                or not event.data.approved_roles):
            return self._refuse("E0000017", f"Event {event_id} is not deliverable.",
                                ["EVENT_NOT_DELIVERABLE: only events whose request is APPROVED or PARTIALLY_APPROVED with at least one approved role can be delivered."])
        stored = event.receipts.get(target_name)
        if stored is not None:
            return self._delivery_reply(event, target_name,
                                        stored.model_copy(update={"replayed": True}))
        if idempotency_key is not None:
            for other_target in sorted(event.receipts):
                other = event.receipts[other_target]
                if other.idempotency_key == idempotency_key:
                    return self._delivery_reply(event, other_target,
                                                other.model_copy(update={"replayed": True}))
        if not target_available:
            failed = [attempt for attempt in event.delivery_attempts if attempt.outcome == "FAILED"]
            if len(failed) >= self.config.approval_window_config.max_delivery_attempts:
                return self._refuse("E0000026", f"Event {event_id} has exhausted its delivery attempts.",
                                    ["DELIVERY_ATTEMPTS_EXHAUSTED: the event is frozen until the target is re-enabled."])
            self._apply_time_rules()
            now = self._now()
            attempt_number = len(event.delivery_attempts) + 1
            event.delivery_attempts.append(DeliveryAttempt(
                attempt=attempt_number, attempted_at=now, outcome="FAILED", target=target_name,
                http_status=502, error_code="TARGET_UNAVAILABLE"))
            event.delivery_status = "FAILED"
            event.delivery_target = target_name
            request.handoff = HandoffInfo(
                event_id=event.event_id,
                delivery_status=event.delivery_status,
                delivered_at=event.delivered_at,
                target=target_name,
                intake_reference=None,
            )
            self._audit(request.request_id, "EVENT_DELIVERY_FAILED", "system",
                        AuditDetail(attempt=attempt_number, target=target_name,
                                    http_status=502, error_code="TARGET_UNAVAILABLE"))
            return {
                "event_id": event.event_id,
                "delivery_status": event.delivery_status,
                "delivered_at": event.delivered_at,
                "target": target_name,
                "attempt": attempt_number,
                "http_status": 502,
                "error_code": "TARGET_UNAVAILABLE",
                "receipt": None,
            }
        self._apply_time_rules()
        now = self._now()
        attempt_number = len(event.delivery_attempts) + 1
        event.delivery_attempts.append(DeliveryAttempt(
            attempt=attempt_number, attempted_at=now, outcome="SUCCESS", target=target_name))
        event.delivery_status = "DELIVERED"
        event.delivery_target = target_name
        event.delivered_at = now
        receipt_sequence = self._bump("receipt_seq")
        intake_sequence = self._bump("intake_seq")
        receipt = DeliveryReceipt(
            receipt_id="rcpt-" + f"{receipt_sequence:012x}",
            intake_reference="intake-" + f"{intake_sequence:08x}",
            target=target_name,
            received_at=now,
            stored_request_id=request.request_id,
            stored_employee_id=request.requested_for_employee_id,
            stored_approved_role_ids=[role.role_id for role in event.data.approved_roles],
            intake_status="RECEIVED",
            provisioning_effect="none",
            idempotency_key=idempotency_key if idempotency_key is not None else event.data.idempotency_key,
            replayed=False,
        )
        event.receipts[target_name] = receipt
        request.handoff = HandoffInfo(
            event_id=event.event_id,
            delivery_status="DELIVERED",
            delivered_at=now,
            target=target_name,
            intake_reference=receipt.intake_reference,
        )
        self._audit(request.request_id, "EVENT_DELIVERED", "system",
                    AuditDetail(attempt=attempt_number, receipt_id=receipt.receipt_id,
                                intake_reference=receipt.intake_reference))
        return self._delivery_reply(event, target_name, receipt)

    # -- verification and reference data -----------------------------------

    @tool
    def get_request_audit_trail(self, request_id: str,
                                event_type: Optional[str] = None,
                                from_time: Optional[str] = None,
                                to_time: Optional[str] = None,
                                top: int = 100, after: Optional[str] = None) -> dict:
        """Read the ordered append-only audit trail of one request.

        Args:
            request_id: Request whose audit trail is read.
            event_type: Filter to one audit event type.
            from_time: ISO-8601 lower bound on occurred_at.
            to_time: ISO-8601 upper bound on occurred_at.
            top: Page size, default 100, max 200.
            after: Opaque pagination cursor.

        Returns:
            Dictionary with a value list of AuditEntry records and next_cursor,
            or an error envelope.
        """
        if not isinstance(request_id, str):
            return self._refuse("E0000008", "Access request not found.",
                                ["request_id must be a request_id string."])
        if request_id not in self.config.requests:
            return self._refuse("E0000008", f"Access request {request_id} not found.",
                                ["No access request with this request_id."])
        if event_type is not None and event_type not in AUDIT_EVENT_TYPES:
            return self._refuse("E0000001", "Invalid filter value.",
                                [f"Unknown event_type: '{event_type}'."])
        from_dt = _parse_ts(from_time)
        to_dt = _parse_ts(to_time)
        if from_time is not None and from_dt is None:
            return self._refuse("E0000001", "Invalid filter value.",
                                ["from_time must be an ISO-8601 timestamp."])
        if to_time is not None and to_dt is None:
            return self._refuse("E0000001", "Invalid filter value.",
                                ["to_time must be an ISO-8601 timestamp."])
        rows: List[dict] = []
        for audit_id in sorted(self.config.audit_entries):
            entry = self.config.audit_entries[audit_id]
            if entry.request_id != request_id:
                continue
            if event_type is not None and entry.event_type != event_type:
                continue
            occurred = _parse_ts(entry.occurred_at)
            if from_dt is not None and (occurred is None or occurred < from_dt):
                continue
            if to_dt is not None and (occurred is None or occurred > to_dt):
                continue
            rows.append(entry.model_dump())
        rows.sort(key=lambda row: (row["occurred_at"], row["audit_id"]))
        return self._page(rows, top, after)

    @tool
    def get_reference_data(self, table: Optional[str] = None) -> dict:
        """Resolve every enum, reason code and lookup table the API can return.

        Args:
            table: Lookup table to return; omitted returns every table.

        Returns:
            Dictionary of the requested lookup tables with code/label/description
            entries, or an error envelope for an unknown table.
        """
        tables = {
            "department": [{"code": code, "label": code, "description": "Department lookup value."}
                           for code in self.config.departments],
            "application": [{"code": code, "label": code, "description": "Application lookup value."}
                            for code in self.config.applications],
            "request_status": self._labels(REQUEST_STATUSES),
            "item_status": self._labels(ITEM_STATUSES),
            "approval_status": self._labels(APPROVAL_STATUSES),
            "request_type": self._labels(REQUEST_TYPES),
            "access_type": self._labels(ACCESS_TYPES),
            "reason_code": [{"code": code, "label": label, "description": description}
                            for code, label, description in REASON_CODES],
            "event_type": [{"code": code, "label": code.replace("_", " ").capitalize(),
                            "description": "Audit event type."} for code in AUDIT_EVENT_TYPES],
            "delivery_target": [{"code": target.code, "label": target.label,
                                 "enabled": target.enabled, "description": target.description}
                                for target in sorted(self.config.delivery_targets.values(),
                                                     key=lambda item: item.code)],
            "approval_window_config": self.config.approval_window_config.model_dump(),
        }
        if table is None:
            return tables
        if not isinstance(table, str):
            return self._refuse("E0000016", "Unknown lookup table.",
                                [f"table must be one of {', '.join(sorted(tables.keys()))}."])
        if table not in tables:
            return self._refuse("E0000016", "Unknown lookup table.",
                                [f"table must be one of {', '.join(sorted(tables.keys()))}."])
        return {table: tables[table]}


def advance(state: dict, new_time: str) -> dict:
    """Apply clock-driven request expiry and approval escalation at the boundary."""
    environment = AccessRequests(state)
    environment.config.current_time = new_time
    environment._apply_time_rules()
    return environment.config.model_dump(mode="json")


TOOL_CLASS = AccessRequests
