"""Identity Governance Provisioning Console.

An IAM provisioning and access-review console modelled on Microsoft Graph
(user / PIM / access reviews / entitlement management), Okta Identity Governance,
AWS IAM Identity Center and ServiceNow Change Management.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------------------

ENVELOPE_START = "2026-08-01T00:00:00Z"
ENVELOPE_END = "2026-09-30T23:59:59Z"
DEFAULT_CLOCK = "2026-08-25T12:00:00Z"
MAX_CHANGE_WINDOW_DURATION = timedelta(hours=24)

ACCOUNT_STATUSES = ("provisioning", "active", "disabled", "soft_deleted")
PROVISIONING_STATES = ("delivering", "partiallyDelivered", "delivered", "deliveryFailed")
EMPLOYEE_TYPES = ("Employee", "Contractor", "Vendor", "Consultant")
ACCOUNT_SOURCES = ("scim", "hr_import", "manual")

CATALOG_TYPES = ("userManaged", "serviceDefault", "governance")
CATALOG_STATES = ("enabled", "disabled")

ROLE_TYPES = ("directory_role", "permission_set", "app_role")
ROLE_STATUSES = ("approved", "deprecated", "retired")
RISK_LEVELS = ("low", "moderate", "high", "critical")
SCOPE_TYPES = ("tenant", "administrative_unit", "aws_account")

RESOURCE_TYPES = ("group", "application", "site", "aws_account")
ENTITLEMENT_STATUSES = ("enabled", "disabled")

CHANGE_TYPES = ("normal", "standard", "emergency")
CHANGE_STATES = ("new", "assess", "authorize", "scheduled", "implement", "review", "closed", "canceled")
APPROVAL_VALUES = ("not_requested", "requested", "approved", "rejected")

SESSION_TYPES = ("onboarding", "role_change", "offboarding", "bulk_sync")
SESSION_STATUSES = (
    "scheduled", "queued", "inProgress", "completed", "completedWithErrors", "canceled", "failed",
)
WORKFLOW_EXECUTION_TYPES = ("scheduled", "onDemand", "activatedWithScope")
CONNECTORS = ("scim", "hr_import")

ASSIGNMENT_ACTIONS = (
    "adminAssign", "adminUpdate", "adminRemove", "adminExtend", "adminRenew", "selfActivate", "selfDeactivate",
)
ASSIGNMENT_STATUSES = ("pendingApproval", "granted", "denied", "revoked", "expired", "canceled", "failed")
PROVISIONING_STATUSES = ("IN_PROGRESS", "SUCCEEDED", "FAILED")
ASSIGNMENT_STATES = ("active", "eligible")

VERIFICATION_STATUSES = (
    "initializing", "notStarted", "starting", "inProgress", "completing", "completed", "autoReviewing", "autoReviewed",
)
VARIANCE_TYPES = ("in_plan", "excess_access", "missing_access", "expired_assignment", "out_of_window")
DECISIONS = ("notReviewed", "approve", "deny", "dontKnow")
RECOMMENDATIONS = ("approve", "deny", "no_info_available")
APPLY_RESULTS = (
    "new", "appliedSuccessfully", "appliedWithUnknownFailure",
    "appliedSuccessfullyButObjectNotFound", "applyNotSupported",
)
REMEDIATION_STATUSES = ("none", "open", "error", "success", "manual")

SEQUENCES = {
    "normal": ["new", "assess", "authorize", "scheduled", "implement", "review", "closed"],
    "standard": ["new", "scheduled", "implement", "review", "closed"],
    "emergency": ["new", "authorize", "implement", "review", "closed"],
}
CANCEL_FROM = ("new", "assess", "authorize", "scheduled")

DEFAULT_COUNTERS = {
    "account": 1,
    "change": 41209,
    "session": 1,
    "assignment": 1,
    "verification": 1,
    "finding": 1,
    "request": 1,
    "approval": 1,
    "job": 1,
    "version": 1,
}

PLAN_RESOURCE_POOL = [
    ("role", "rol-contractor-base"),
    ("entitlement", "ent-vpn-corp"),
    ("role", "rol-fin-approver"),
    ("entitlement", "ent-sfdc-readonly"),
    ("role", "rol-aws-readonly"),
    ("entitlement", "ent-github-org"),
    ("role", "rol-hr-ops"),
    ("entitlement", "ent-snow-itsm"),
    ("role", "rol-data-analyst"),
    ("entitlement", "ent-cost-mgmt"),
    ("role", "rol-priv-sec-reader"),
    ("entitlement", "ent-jira-admin"),
]

# --------------------------------------------------------------------------------------
# Time helpers
# --------------------------------------------------------------------------------------


def _parse_ts(value: object) -> Optional[datetime]:
    """Parse an ISO-8601 UTC timestamp; return None when malformed."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt(moment: datetime) -> str:
    """Render a datetime as an ISO-8601 UTC string of the 2014-01-01T00:00:00Z form."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _detail(code: str, message: str, target: str) -> dict:
    """Build one Graph-style error detail entry."""
    return {"code": code, "message": message, "target": target}


def _error(code: str, message: str, details: Optional[List[dict]] = None) -> dict:
    """Build a Graph-style error envelope."""
    return {"error": {"code": code, "message": message, "details": details or []}}


def verification_readiness(
    state: dict,
    session_id: str,
    at_time: Optional[str] = None,
) -> dict:
    """Return the pure temporal/workflow blocker for one verification."""
    sessions = state.get("provisioning_sessions")
    windows = state.get("change_windows")
    if not isinstance(sessions, dict) or not isinstance(windows, dict):
        return {"ok": False, "reason": "malformed_state"}
    session = sessions.get(session_id)
    if not isinstance(session, dict):
        return {"ok": False, "reason": "unknown_session", "session_id": session_id}
    status = session.get("status")
    if status in ("inProgress", "completed", "completedWithErrors"):
        return {
            "ok": True,
            "reason": "ready",
            "session_id": session_id,
            "session_status": status,
        }
    result = {
        "ok": False,
        "reason": "invalid_session_status",
        "session_id": session_id,
        "session_status": status,
    }
    if status not in ("scheduled", "queued"):
        return result
    window = windows.get(session.get("change_window_id"))
    if not isinstance(window, dict):
        result["reason"] = "missing_change_window"
        return result
    now = _parse_ts(at_time if at_time is not None else state.get("current_time"))
    starts = [
        value
        for value in (
            _parse_ts(window.get("planned_start")),
            _parse_ts(session.get("scheduled_start")),
        )
        if value is not None
    ]
    if now is None or not starts:
        result["reason"] = "malformed_schedule"
        return result
    earliest = max(starts)
    result.update(
        change_window_id=window.get("id"),
        change_window_state=window.get("state"),
        earliest_reachable_at=_fmt(earliest),
    )
    result["reason"] = (
        "blocked_by_clock" if now < earliest else "requires_window_implement"
    )
    return result


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------


class ErrorEntry(BaseModel):
    """A single error surfaced by a session or a verification run."""

    code: str = Field(default="", description="Machine readable error code")
    message: str = Field(default="", description="Human readable error message")
    occurred_date_time: str = Field(default="", description="ISO-8601 UTC time the error occurred")


class PlannedAssignment(BaseModel):
    """One immutable entry of a provisioning session's approved plan (PIM schedule request)."""

    account_id: str = Field(default="", description="FK to account.id of the grant recipient")
    resource_kind: str = Field(default="role", description="role or entitlement")
    resource_id: str = Field(default="", description="FK to role.id or entitlement.id")
    action: str = Field(default="adminAssign", description="Planned PIM action")
    planned_start: str = Field(default="", description="ISO-8601 UTC planned grant start")
    planned_end: str = Field(default="", description="ISO-8601 UTC planned grant end")
    justification: Optional[str] = Field(default=None, description="Business justification for the planned grant")


class TicketInfo(BaseModel):
    """PIM ticketInfo sub-object."""

    ticket_number: Optional[str] = Field(default=None, description="Service management ticket number")
    ticket_system: Optional[str] = Field(default=None, description="Service management ticket system")


class VerificationScope(BaseModel):
    """Scope applied to an access verification run."""

    account_ids: List[str] = Field(default=[], description="Explicit principal scope")
    department: Optional[str] = Field(default=None, description="Department scope")
    entitlement_ids: List[str] = Field(default=[], description="Entitlement resource scope")
    role_ids: List[str] = Field(default=[], description="Role resource scope")


class ReviewerScope(BaseModel):
    """One accessReviewReviewerScope entry."""

    id: Optional[str] = Field(default=None, description="Reviewer scope identifier")
    user_id: Optional[str] = Field(default=None, description="FK to account.id of the reviewer")
    query: Optional[str] = Field(default=None, description="Entra reviewer query string")


class VarianceCounts(BaseModel):
    """Counts of findings per variance type."""

    in_plan: int = Field(default=0, ge=0, description="Assignments that match the approved plan")
    excess_access: int = Field(default=0, ge=0, description="Live grants absent from the plan")
    missing_access: int = Field(default=0, ge=0, description="Plan entries with no live grant")
    expired_assignment: int = Field(default=0, ge=0, description="Grants past their end date")
    out_of_window: int = Field(default=0, ge=0, description="Grants made outside their change window")


class Account(BaseModel):
    """A workforce identity (SCIM User / Microsoft Entra user)."""

    id: str = Field(default="", description="Opaque read-only stable identifier (SCIM id)")
    external_id: Optional[str] = Field(default=None, description="Client-issued IdP/HR identifier, max 255, case-exact")
    user_name: str = Field(default="", description="Login identifier; required, unique, immutable, email-shaped")
    display_name: str = Field(default="", description="Displayed name; required, max 256, cannot be cleared")
    given_name: Optional[str] = Field(default=None, description="Given name, max 64")
    family_name: Optional[str] = Field(default=None, description="Family or surname, max 64")
    mail: str = Field(default="", description="Primary SMTP address, required on create")
    account_enabled: bool = Field(default=True, description="false blocks sign-in and drives status=disabled")
    department: Optional[str] = Field(default=None, description="Org unit, max 64")
    job_title: Optional[str] = Field(default=None, description="Job title, max 128")
    employee_id: Optional[str] = Field(default=None, description="HR identifier, max 16")
    employee_type: str = Field(default="Employee", description="Employee | Contractor | Vendor | Consultant")
    employee_hire_date: Optional[str] = Field(default=None, description="ISO-8601 UTC hire timestamp")
    employee_leave_date: Optional[str] = Field(default=None, description="ISO-8601 UTC leave timestamp")
    manager_id: Optional[str] = Field(default=None, description="FK to account.id of the manager")
    office_location: Optional[str] = Field(default=None, description="Office location, max 128")
    status: str = Field(default="provisioning", description="provisioning | active | disabled | soft_deleted")
    provisioning_state: str = Field(default="delivering", description="delivering | partiallyDelivered | delivered | deliveryFailed")
    source: str = Field(default="manual", description="scim | hr_import | manual")
    created_at: str = Field(default="", description="ISO-8601 UTC creation timestamp")
    updated_at: str = Field(default="", description="ISO-8601 UTC last-modified timestamp")
    deleted_at: Optional[str] = Field(default=None, description="Soft-delete timestamp, null while live")
    version: str = Field(default="", description="Read-only weak ETag used for optimistic concurrency")


class Catalog(BaseModel):
    """An access package catalog grouping approved roles and requestable entitlements."""

    id: str = Field(default="", description="Catalog identifier")
    display_name: str = Field(default="", description="Catalog name, required")
    description: str = Field(default="", description="Catalog description")
    catalog_type: str = Field(default="userManaged", description="userManaged | serviceDefault | governance")
    state: str = Field(default="enabled", description="enabled | disabled")
    is_externally_visible: bool = Field(default=False, description="Whether the catalog is exposed externally")
    owner_ids: List[str] = Field(default=[], description="Account ids owning the catalog")
    created_at: str = Field(default="", description="ISO-8601 UTC creation timestamp")
    modified_at: str = Field(default="", description="ISO-8601 UTC modification timestamp")


class Role(BaseModel):
    """An approved role / permission set with its assignment constraints."""

    id: str = Field(default="", description="Role identifier")
    display_name: str = Field(default="", description="Role name, required, max 128")
    description: str = Field(default="", description="Role description, max 700")
    role_type: str = Field(default="directory_role", description="directory_role | permission_set | app_role")
    catalog_id: str = Field(default="", description="FK to catalog.id, required")
    scope_type: str = Field(default="tenant", description="tenant | administrative_unit | aws_account")
    scope_id: str = Field(default="/", description="Slash for tenant scope, or a 12-digit AWS account id")
    permission_set_arn: Optional[str] = Field(default=None, description="AWS PermissionSetArn when role_type is permission_set")
    relay_state: Optional[str] = Field(default=None, description="AWS RelayState when role_type is permission_set")
    session_duration: str = Field(default="PT8H", description="ISO-8601 session duration")
    is_privileged: bool = Field(default=False, description="Requires justification and drives approval routing")
    requires_approval: bool = Field(default=False, description="New grants start in pendingApproval")
    max_assignment_days: int = Field(default=90, ge=0, description="Maximum grant length in days")
    risk_level: str = Field(default="low", description="low | medium | high | critical")
    status: str = Field(default="approved", description="approved | deprecated | retired")
    created_at: str = Field(default="", description="ISO-8601 UTC creation timestamp")


class Entitlement(BaseModel):
    """A requestable access package carrying separation-of-duties rules."""

    id: str = Field(default="", description="Entitlement identifier")
    catalog_id: str = Field(default="", description="FK to catalog.id, required")
    display_name: str = Field(default="", description="Package name, required")
    description: str = Field(default="", description="Package description")
    resource_type: str = Field(default="application", description="group | application | site | aws_account")
    resource_id: str = Field(default="", description="Underlying resource identifier")
    is_hidden: bool = Field(default=False, description="Whether the package is hidden from requesters")
    is_requestable: bool = Field(default=True, description="Whether the package may be requested")
    assignment_policy_id: Optional[str] = Field(default=None, description="Assignment policy identifier")
    default_duration_days: int = Field(default=90, ge=0, description="Default grant duration in days")
    max_duration_days: int = Field(default=365, ge=0, description="Maximum grant duration in days")
    requires_justification: bool = Field(default=False, description="Grant requires justification of at least 10 characters")
    approval_required: bool = Field(default=True, description="New grants start in pendingApproval")
    incompatible_with: List[str] = Field(default=[], description="Entitlement ids that may not be held together")
    owner_id: Optional[str] = Field(default=None, description="FK to account.id of the owner")
    status: str = Field(default="enabled", description="enabled | disabled")


class ProvisioningSession(BaseModel):
    """A dated batch of provisioning work carrying the approved plan."""

    id: str = Field(default="", description="Session identifier")
    display_name: str = Field(default="", description="Session name, required, unique")
    session_type: str = Field(default="onboarding", description="onboarding | role_change | offboarding | bulk_sync")
    status: str = Field(default="scheduled", description="scheduled | queued | inProgress | completed | completedWithErrors | canceled | failed")
    workflow_execution_type: str = Field(default="scheduled", description="scheduled | onDemand | activatedWithScope")
    scheduled_start: str = Field(default="", description="ISO-8601 UTC scheduled start inside the linked window")
    scheduled_end: str = Field(default="", description="ISO-8601 UTC scheduled end inside the linked window")
    started_at: Optional[str] = Field(default=None, description="Read-only actual start timestamp")
    completed_at: Optional[str] = Field(default=None, description="Read-only completion timestamp")
    last_updated_at: str = Field(default="", description="Read-only last update timestamp")
    change_window_id: str = Field(default="", description="FK to change_window.id, required")
    scope_department: Optional[str] = Field(default=None, description="Department scoping the session")
    scope_account_ids: List[str] = Field(default=[], description="Explicit account scope, max 200")
    connector: str = Field(default="scim", description="scim | hr_import")
    total_accounts: int = Field(default=0, ge=0, description="Read-only count of targeted accounts")
    successful_accounts: int = Field(default=0, ge=0, description="Read-only count of successful accounts")
    failed_accounts: int = Field(default=0, ge=0, description="Read-only count of failed accounts")
    total_operations: int = Field(default=0, ge=0, description="Read-only count of planned operations")
    failed_operations: int = Field(default=0, ge=0, description="Read-only count of failed operations")
    planned_assignments: List[PlannedAssignment] = Field(default=[], description="Immutable approved plan entries")
    errors: List[ErrorEntry] = Field(default=[], description="Session errors")


class ChangeWindow(BaseModel):
    """A CAB-approved change request gating when work may happen."""

    id: str = Field(default="", description="Window identifier")
    number: str = Field(default="", description="Read-only CHG plus 7 digits number")
    short_description: str = Field(default="", description="Required summary")
    description: str = Field(default="", description="Detailed description")
    change_type: str = Field(default="normal", description="normal | standard | emergency")
    state: str = Field(default="new", description="new | assess | authorize | scheduled | implement | review | closed | canceled")
    risk: str = Field(default="moderate", description="low | moderate | high | critical")
    planned_start: str = Field(default="", description="ISO-8601 UTC planned start inside the envelope")
    planned_end: str = Field(default="", description="ISO-8601 UTC planned end inside the envelope")
    work_start: Optional[str] = Field(default=None, description="Read-only actual start timestamp")
    work_end: Optional[str] = Field(default=None, description="Read-only actual end timestamp")
    requested_by: Optional[str] = Field(default=None, description="FK to account.id of the requester")
    assignment_group: str = Field(default="IAM Provisioning", description="Owning assignment group")
    approval: str = Field(default="not_requested", description="not_requested | requested | approved | rejected")
    approved_by: Optional[str] = Field(default=None, description="FK to account.id of the approver")
    approval_dt: Optional[str] = Field(default=None, description="Approval timestamp")
    close_code: Optional[str] = Field(default=None, description="Required on closed")
    session_ids: List[str] = Field(default=[], description="Derived list of linked session ids")
    affected_entitlement_ids: List[str] = Field(default=[], description="Entitlements this window authorises")
    conflict_ids: List[str] = Field(default=[], description="Overlapping normal/emergency windows that are scheduled or in implement")


class RoleAssignment(BaseModel):
    """The grant record representing actual access held by an account."""

    id: str = Field(default="", description="Assignment identifier")
    account_id: str = Field(default="", description="FK to account.id, required")
    resource_kind: str = Field(default="role", description="role | entitlement")
    role_id: Optional[str] = Field(default=None, description="FK to role.id when resource_kind is role")
    entitlement_id: Optional[str] = Field(default=None, description="FK to entitlement.id when resource_kind is entitlement")
    action: str = Field(default="adminAssign", description="PIM action")
    status: str = Field(default="pendingApproval", description="pendingApproval | granted | denied | revoked | expired | canceled | failed")
    assignment_state: Optional[str] = Field(default="active", description="active | eligible")
    provisioning_status: str = Field(default="SUCCEEDED", description="IN_PROGRESS | SUCCEEDED | FAILED")
    failure_reason: Optional[str] = Field(default=None, description="Reason for denial or failure")
    request_id: str = Field(default="", description="Generated request identifier")
    justification: Optional[str] = Field(default=None, description="Justification, at least 10 characters when required")
    ticket_info: TicketInfo = Field(default=TicketInfo(), description="Object with ticket_number and ticket_system")
    directory_scope_id: str = Field(default="/", description="Directory scope, default slash")
    app_scope_id: Optional[str] = Field(default=None, description="Application scope")
    principal_type: str = Field(default="USER", description="USER | GROUP")
    is_validation_only: bool = Field(default=False, description="When true the verdict is returned without persisting")
    start_date_time: Optional[str] = Field(default=None, description="ISO-8601 UTC grant start")
    end_date_time: Optional[str] = Field(default=None, description="ISO-8601 UTC grant end")
    requested_by: Optional[str] = Field(default=None, description="FK to account.id of the requester")
    approved_by: Optional[str] = Field(default=None, description="FK to account.id of the approver")
    approval_id: Optional[str] = Field(default=None, description="Approval identifier")
    session_id: Optional[str] = Field(default=None, description="FK to provisioning_session.id")
    change_window_id: Optional[str] = Field(default=None, description="FK to change_window.id")
    is_planned: bool = Field(default=False, description="Derived: true when a matching planned assignment exists")
    created_at: str = Field(default="", description="ISO-8601 UTC creation timestamp")
    completed_at: Optional[str] = Field(default=None, description="ISO-8601 UTC completion timestamp")


class AccessVerification(BaseModel):
    """One reconciliation run of actual access against a session's approved plan."""

    id: str = Field(default="", description="Verification identifier")
    session_id: str = Field(default="", description="FK to provisioning_session.id, required")
    change_window_id: Optional[str] = Field(default=None, description="FK to change_window.id")
    scope: VerificationScope = Field(default=VerificationScope(), description="Verification scope object")
    status: str = Field(default="completed", description="accessReviewInstance status vocabulary")
    start_date_time: str = Field(default="", description="ISO-8601 UTC verification start")
    end_date_time: str = Field(default="", description="ISO-8601 UTC verification end")
    reviewers: List[ReviewerScope] = Field(default=[], description="Reviewer scopes with id, user_id and query")
    planned_count: int = Field(default=0, ge=0, description="Count of planned grants in scope")
    actual_count: int = Field(default=0, ge=0, description="Count of actual grants in scope")
    findings_count: int = Field(default=0, ge=0, description="Count of generated findings")
    variance_counts: VarianceCounts = Field(default=VarianceCounts(), description="Counts per variance type")
    errors: List[ErrorEntry] = Field(default=[], description="Errors with code, message and occurred_date_time")
    created_at: str = Field(default="", description="ISO-8601 UTC creation timestamp")
    applied_at: Optional[str] = Field(default=None, description="ISO-8601 UTC application timestamp")


class VerificationFinding(BaseModel):
    """One decision item pairing a principal with a resource and the detected variance."""

    id: str = Field(default="", description="Finding identifier")
    verification_id: str = Field(default="", description="FK to access_verification.id")
    principal_id: str = Field(default="", description="FK to account.id of the reviewed principal")
    principal_link: str = Field(default="", description="URL to the principal resource")
    resource_kind: str = Field(default="role", description="role | entitlement")
    resource_id: str = Field(default="", description="FK to role.id or entitlement.id")
    resource_display_name: str = Field(default="", description="Display name of the resource")
    resource_link: str = Field(default="", description="URL to the resource")
    variance_type: str = Field(default="in_plan", description="in_plan | excess_access | missing_access | expired_assignment | out_of_window")
    recommendation: str = Field(default="no_info_available", description="approve | deny | no_info_available")
    decision: str = Field(default="notReviewed", description="notReviewed | approve | deny | dontKnow")
    justification: Optional[str] = Field(default=None, description="Reviewer justification")
    reviewed_by: Optional[str] = Field(default=None, description="FK to account.id of the reviewer")
    reviewed_date_time: Optional[str] = Field(default=None, description="ISO-8601 UTC review timestamp")
    decided_at: Optional[str] = Field(default=None, description="ISO-8601 UTC decision timestamp, null while notReviewed")
    apply_result: str = Field(default="new", description="new | appliedSuccessfully | appliedWithUnknownFailure | appliedSuccessfullyButObjectNotFound | applyNotSupported")
    apply_description: str = Field(default="", description="Human-readable description of the applied remediation")
    remediation_status: str = Field(default="open", description="none | open | error | success | manual")
    remediation_assignment_id: Optional[str] = Field(default=None, description="FK to the role_assignment created by remediation")


class GovernanceConsoleState(BaseModel):
    """Complete state of the identity governance provisioning console."""

    current_time: str = Field(default=DEFAULT_CLOCK, description="Simulated clock as an ISO-8601 UTC string")
    counters: Dict[str, int] = Field(default=dict(DEFAULT_COUNTERS), description="Runtime-owned deterministic id counters")
    accounts: Dict[str, Account] = Field(default={}, description="Workforce accounts keyed by account id")
    catalogs: Dict[str, Catalog] = Field(default={}, description="Access package catalogs keyed by catalog id")
    roles: Dict[str, Role] = Field(default={}, description="Approved roles keyed by role id")
    entitlements: Dict[str, Entitlement] = Field(default={}, description="Requestable entitlements keyed by entitlement id")
    provisioning_sessions: Dict[str, ProvisioningSession] = Field(default={}, description="Provisioning sessions keyed by session id")
    change_windows: Dict[str, ChangeWindow] = Field(default={}, description="CAB change windows keyed by window id")
    role_assignments: Dict[str, RoleAssignment] = Field(default={}, description="Grant records keyed by assignment id")
    access_verifications: Dict[str, AccessVerification] = Field(default={}, description="Access verifications keyed by verification id")
    verification_findings: Dict[str, VerificationFinding] = Field(default={}, description="Verification findings keyed by finding id")


DATABASE_SCHEMA = [
    ErrorEntry,
    PlannedAssignment,
    TicketInfo,
    VerificationScope,
    ReviewerScope,
    VarianceCounts,
    Account,
    Catalog,
    Role,
    Entitlement,
    ProvisioningSession,
    ChangeWindow,
    RoleAssignment,
    AccessVerification,
    VerificationFinding,
    GovernanceConsoleState,
]

# --------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/accounts",
        "/catalogs",
        "/roles",
        "/entitlements",
        "/provisioning_sessions",
        "/change_windows",
        "/role_assignments",
        "/access_verifications",
        "/verification_findings",
    ],
    "advance": [
        "/accounts",
        "/role_assignments",
        "/change_windows",
        "/provisioning_sessions",
        "/access_verifications",
        "/verification_findings",
    ],
    "protected": [
        "/current_time",
        "/catalogs",
        "/roles",
        "/entitlements",
    ],
    "collections": {
        "/accounts": {
            "key": "id", "counter": "/counters/account", "counter_prefix": "acct-",
        },
        "/catalogs": {"key": "id"},
        "/roles": {"key": "id"},
        "/entitlements": {"key": "id"},
        "/provisioning_sessions": {
            "key": "id", "counter": "/counters/session", "counter_prefix": "ses-",
        },
        "/change_windows": {
            "key": "id", "counter": "/counters/change", "counter_prefix": "chg-",
        },
        "/role_assignments": {
            "key": "id", "counter": "/counters/assignment", "counter_prefix": "ras-",
        },
        "/access_verifications": {
            "key": "id", "counter": "/counters/verification", "counter_prefix": "av-",
        },
        "/verification_findings": {
            "key": "id", "counter": "/counters/finding", "counter_prefix": "fd-",
        },
    },
}


def _plain(value):
    """Recursively convert Pydantic models into plain JSON-compatible containers."""
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _matches(path: str, prefix: str) -> bool:
    """Return True when a JSON pointer path falls under a policy prefix ('*' matches one segment)."""
    parts = [seg for seg in path.split("/") if seg]
    policy = [seg for seg in prefix.split("/") if seg]
    if len(parts) < len(policy):
        return False
    for actual, expected in zip(parts, policy):
        if expected == "*":
            continue
        if actual != expected:
            return False
    return True


def _changed_roots(before: dict, after: dict) -> List[str]:
    """Return the sorted top-level JSON pointers whose values differ."""
    roots = []
    for key in sorted(set(before) | set(after)):
        if before.get(key) != after.get(key):
            roots.append("/" + key)
    return roots


def _validate_links(state: dict) -> None:
    """Reference-integrity checks over a serialized console state."""
    accounts = state.get("accounts") or {}
    catalogs = state.get("catalogs") or {}
    roles = state.get("roles") or {}
    entitlements = state.get("entitlements") or {}
    sessions = state.get("provisioning_sessions") or {}
    windows = state.get("change_windows") or {}
    assignments = state.get("role_assignments") or {}
    verifications = state.get("access_verifications") or {}
    findings = state.get("verification_findings") or {}

    for catalog_id, catalog in catalogs.items():
        for owner_id in catalog.get("owner_ids") or []:
            if owner_id not in accounts:
                raise ValueError(f"catalog {catalog_id} references unknown owner {owner_id}")

    for role_id, role in roles.items():
        if role.get("catalog_id") not in catalogs:
            raise ValueError(f"role {role_id} references unknown catalog {role.get('catalog_id')}")

    for ent_id, ent in entitlements.items():
        if ent.get("catalog_id") not in catalogs:
            raise ValueError(f"entitlement {ent_id} references unknown catalog {ent.get('catalog_id')}")
        owner = ent.get("owner_id")
        if owner and owner not in accounts:
            raise ValueError(f"entitlement {ent_id} references unknown owner {owner}")
        for incompatible in ent.get("incompatible_with") or []:
            if incompatible not in entitlements:
                raise ValueError(f"entitlement {ent_id} references unknown incompatible entitlement {incompatible}")

    for session_id, session in sessions.items():
        if session.get("change_window_id") not in windows:
            raise ValueError(f"session {session_id} references unknown change window {session.get('change_window_id')}")
        for entry in session.get("planned_assignments") or []:
            if entry.get("account_id") not in accounts:
                raise ValueError(f"session {session_id} plan references unknown account {entry.get('account_id')}")
            kind = entry.get("resource_kind")
            resource = entry.get("resource_id")
            if kind == "role" and resource not in roles:
                raise ValueError(f"session {session_id} plan references unknown role {resource}")
            if kind == "entitlement" and resource not in entitlements:
                raise ValueError(f"session {session_id} plan references unknown entitlement {resource}")

    for window_id, window in windows.items():
        for linked in window.get("session_ids") or []:
            if linked not in sessions:
                raise ValueError(f"change window {window_id} references unknown session {linked}")

    for assignment_id, assignment in assignments.items():
        if assignment.get("account_id") not in accounts:
            raise ValueError(f"assignment {assignment_id} references unknown account {assignment.get('account_id')}")
        session_id = assignment.get("session_id")
        if session_id and session_id not in sessions:
            raise ValueError(f"assignment {assignment_id} references unknown session {session_id}")
        window_id = assignment.get("change_window_id")
        if window_id and window_id not in windows:
            raise ValueError(f"assignment {assignment_id} references unknown change window {window_id}")
        role_id = assignment.get("role_id")
        if role_id and role_id not in roles:
            raise ValueError(f"assignment {assignment_id} references unknown role {role_id}")
        ent_id = assignment.get("entitlement_id")
        if ent_id and ent_id not in entitlements:
            raise ValueError(f"assignment {assignment_id} references unknown entitlement {ent_id}")

    for verification_id, verification in verifications.items():
        if verification.get("session_id") not in sessions:
            raise ValueError(f"verification {verification_id} references unknown session {verification.get('session_id')}")

    for finding_id, finding in findings.items():
        if finding.get("verification_id") not in verifications:
            raise ValueError(f"finding {finding_id} references unknown verification {finding.get('verification_id')}")
        if finding.get("principal_id") not in accounts:
            raise ValueError(f"finding {finding_id} references unknown principal {finding.get('principal_id')}")


def _validate_history(before: dict, after: dict, mode: str) -> None:
    """Committed-history immutability checks applied in advance mode."""
    if mode != "advance":
        return

    before_windows = before.get("change_windows") or {}
    after_windows = after.get("change_windows") or {}
    for window_id, window in before_windows.items():
        if window.get("state") == "closed":
            current = after_windows.get(window_id)
            if current is None or current.get("state") != "closed":
                raise ValueError(f"closed change window {window_id} cannot be reopened")

    before_sessions = before.get("provisioning_sessions") or {}
    after_sessions = after.get("provisioning_sessions") or {}
    terminal = ("completed", "completedWithErrors", "failed", "canceled")
    for session_id, session in before_sessions.items():
        if session.get("status") in terminal:
            current = after_sessions.get(session_id)
            if current is None or current.get("status") != session.get("status"):
                raise ValueError(f"terminal session {session_id} cannot change status")
            if (session.get("planned_assignments") or []) != (current.get("planned_assignments") or []):
                raise ValueError(f"session {session_id} plan is immutable once committed")

    before_findings = before.get("verification_findings") or {}
    after_findings = after.get("verification_findings") or {}
    for finding_id, finding in before_findings.items():
        if finding.get("decision") != "notReviewed":
            current = after_findings.get(finding_id)
            if current is None or current.get("decision") != finding.get("decision"):
                raise ValueError(f"finding {finding_id} was already decided and cannot be re-decided")

    before_accounts = before.get("accounts") or {}
    after_accounts = after.get("accounts") or {}
    for account_id, account in before_accounts.items():
        if account.get("status") == "soft_deleted":
            current = after_accounts.get(account_id)
            if current is None or current.get("status") != "soft_deleted":
                raise ValueError(f"soft-deleted account {account_id} cannot be reactivated by authoring")


def _validate_identity(before: dict, after: dict) -> None:
    """Identity attributes of existing rows must not be rewritten."""
    before_accounts = before.get("accounts") or {}
    after_accounts = after.get("accounts") or {}
    for account_id, account in before_accounts.items():
        current = after_accounts.get(account_id)
        if current is None:
            continue
        for field in ("id", "user_name", "source", "created_at"):
            if account.get(field) != current.get(field):
                raise ValueError(f"account {account_id} identity attribute {field} is immutable")

    before_windows = before.get("change_windows") or {}
    after_windows = after.get("change_windows") or {}
    for window_id, window in before_windows.items():
        current = after_windows.get(window_id)
        if current is None:
            continue
        for field in ("number", "change_type", "planned_start", "planned_end"):
            if window.get(field) != current.get(field):
                raise ValueError(f"change window {window_id} attribute {field} is immutable")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate an authoring transition without mutating either input."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode: {mode}")

    before_state = _plain(before)
    after_state = _plain(after)

    writable = AUTHORING_POLICY["seed"] if mode == "seed" else AUTHORING_POLICY["advance"]
    protected = AUTHORING_POLICY["protected"]

    for root in _changed_roots(before_state, after_state):
        # WorldAuthor owns counter reconciliation after validating agent-controlled
        # deltas. Counters are not present in either mode's writable paths.
        if root == "/counters":
            continue
        if any(_matches(root, prefix) for prefix in protected):
            raise ValueError(f"{root} is runtime-owned and cannot be authored")
        if not any(_matches(root, prefix) for prefix in writable):
            raise ValueError(f"{root} is read-only in {mode} mode")

    if before_state.get("current_time") != after_state.get("current_time"):
        raise ValueError("current_time is runtime-owned")

    for pointer in sorted(AUTHORING_POLICY["collections"]):
        key = AUTHORING_POLICY["collections"][pointer]["key"]
        collection = after_state.get(pointer.lstrip("/")) or {}
        if not isinstance(collection, dict):
            raise ValueError(f"{pointer} must be an object keyed by {key}")
        for row_id in sorted(collection):
            row = collection[row_id]
            if not isinstance(row, dict) or row.get(key) != row_id:
                raise ValueError(f"{pointer}/{row_id} is missing its {key} key field")

    _validate_links(after_state)
    _validate_identity(before_state, after_state)
    _validate_history(before_state, after_state, mode)


# --------------------------------------------------------------------------------------
# Module-level helpers used by the tools
# --------------------------------------------------------------------------------------


def _page(rows: List[dict], top: Optional[int], after: Optional[str], base: str) -> dict:
    """Slice a sorted row list into a page with an opaque offset cursor."""
    try:
        start = int(after) if after is not None else 0
    except (TypeError, ValueError):
        start = 0
    if start < 0:
        start = 0
    try:
        size = int(top) if top is not None else 25
    except (TypeError, ValueError):
        size = 25
    if size <= 0:
        size = 25
    if size > 200:
        size = 200
    page = rows[start:start + size]
    next_link = None
    if start + size < len(rows):
        next_link = f"{base}?after={start + size}"
    return {"value": page, "@odata.nextLink": next_link}


def _as_list_of_str(raw: object) -> Optional[List[str]]:
    """Return a validated list of strings, or None when the value is malformed."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        return None
    if any(not isinstance(item, str) for item in raw):
        return None
    return list(raw)


def _parse_scope_param(raw: object):
    """Return (VerificationScope, None) or (None, error envelope)."""
    if raw is None:
        return VerificationScope(), None
    if not isinstance(raw, dict):
        return None, _error(
            "ValidationException",
            "scope must be a JSON object.",
            [_detail("InvalidScope", "scope must be an object with account_ids, department, role_ids and entitlement_ids.", "scope")],
        )
    scope = VerificationScope()
    for key in ("account_ids", "role_ids", "entitlement_ids"):
        value = _as_list_of_str(raw.get(key))
        if value is None:
            return None, _error(
                "ValidationException",
                f"scope.{key} must be a list of strings.",
                [_detail("InvalidScope", f"scope.{key} must be a list of strings.", key)],
            )
        setattr(scope, key, value)
    department = raw.get("department")
    if department is not None and not isinstance(department, str):
        return None, _error(
            "ValidationException",
            "scope.department must be a string.",
            [_detail("InvalidScope", "scope.department must be a string.", "department")],
        )
    scope.department = department
    return scope, None


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class IdentityGovernanceProvisioningConsole:
    """Identity governance provisioning and access-review console."""

    def __init__(self, config: dict):
        """Initialize the console; ALL state lives in self.config."""
        self.config = GovernanceConsoleState(**config)
        if not self.config.accounts:
            self._seed()

    # ------------------------------------------------------------------ helpers

    def _now(self) -> str:
        """Current simulated clock as an ISO-8601 UTC string."""
        return self.config.current_time

    def _now_dt(self) -> datetime:
        """Current simulated clock as an aware datetime."""
        parsed = _parse_ts(self.config.current_time)
        if parsed is None:
            return datetime(2026, 8, 3, 8, 0, 0, tzinfo=timezone.utc)
        return parsed

    def _advance(self, seconds: int = 60) -> None:
        """Advance the simulated clock by a deterministic step."""
        self.config.current_time = _fmt(self._now_dt() + timedelta(seconds=seconds))

    def _next(self, key: str) -> int:
        """Reserve the next deterministic integer for a counter."""
        value = int(self.config.counters.get(key, 1))
        self.config.counters[key] = value + 1
        return value

    def _new_version(self) -> str:
        """Generate a deterministic weak ETag."""
        return 'W/"%016x"' % self._next("version")

    @staticmethod
    def _in_envelope(moment: Optional[datetime]) -> bool:
        """Return True when a moment lies inside the Aug-Sep 2026 envelope."""
        if moment is None:
            return False
        start = _parse_ts(ENVELOPE_START)
        end = _parse_ts(ENVELOPE_END)
        return start <= moment <= end

    def _resource_name(self, kind: str, resource_id: str) -> str:
        """Display name for a role or entitlement id."""
        if kind == "role":
            role = self.config.roles.get(resource_id)
            return role.display_name if role else resource_id
        entitlement = self.config.entitlements.get(resource_id)
        return entitlement.display_name if entitlement else resource_id

    def _resource_link(self, kind: str, resource_id: str) -> str:
        """Canonical link for a role or entitlement id."""
        segment = "roles" if kind == "role" else "entitlements"
        return f"https://iam.internal/v1/{segment}/{resource_id}"

    def _account_set_of_session(self, session: ProvisioningSession) -> List[str]:
        """Accounts covered by a session (explicit scope plus plan entries)."""
        ordered: List[str] = []
        for account_id in session.scope_account_ids:
            if account_id not in ordered:
                ordered.append(account_id)
        for entry in session.planned_assignments:
            if entry.account_id not in ordered:
                ordered.append(entry.account_id)
        return ordered

    def _is_planned_grant(self, session: Optional[ProvisioningSession], account_id: str,
                          kind: str, resource_id: str) -> bool:
        """True when the session's plan contains a matching adminAssign entry."""
        if session is None:
            return False
        for entry in session.planned_assignments:
            if (entry.account_id == account_id and entry.resource_kind == kind
                    and entry.resource_id == resource_id and entry.action == "adminAssign"):
                return True
        return False

    def _is_planned_removal(self, session: ProvisioningSession, assignment: RoleAssignment) -> bool:
        """True when the session plan explicitly removes this assignment's resource."""
        resource_id = (
            assignment.role_id
            if assignment.resource_kind == "role"
            else assignment.entitlement_id
        )
        return any(
            entry.account_id == assignment.account_id
            and entry.resource_kind == assignment.resource_kind
            and entry.resource_id == resource_id
            and entry.action == "adminRemove"
            for entry in session.planned_assignments
        )

    def _authorized_assignment_approvers(self, assignment: RoleAssignment) -> set[str]:
        """Return the resource owners allowed to decide a pending grant."""
        catalog_id: Optional[str] = None
        approvers: set[str] = set()
        if assignment.resource_kind == "role" and assignment.role_id:
            role = self.config.roles.get(assignment.role_id)
            catalog_id = role.catalog_id if role is not None else None
        elif assignment.resource_kind == "entitlement" and assignment.entitlement_id:
            entitlement = self.config.entitlements.get(assignment.entitlement_id)
            if entitlement is not None:
                catalog_id = entitlement.catalog_id
                if entitlement.owner_id:
                    approvers.add(entitlement.owner_id)
        catalog = self.config.catalogs.get(catalog_id) if catalog_id else None
        if catalog is not None:
            approvers.update(catalog.owner_ids)
        return approvers

    def _has_offboarding_session(self, account_id: str) -> bool:
        """True when a non-terminal offboarding session covers the account."""
        for session in self.config.provisioning_sessions.values():
            if session.session_type != "offboarding":
                continue
            if session.status in ("canceled", "failed"):
                continue
            if account_id in session.scope_account_ids:
                return True
            for entry in session.planned_assignments:
                if entry.account_id == account_id:
                    return True
        return False

    def _live_assignments_for(self, account_id: str, kind: str, resource_id: str) -> List[RoleAssignment]:
        """Ordered live grants for one account/resource pair."""
        found = []
        now = self._now_dt()
        for assignment in sorted(self.config.role_assignments.values(), key=lambda a: (a.created_at, a.id)):
            if assignment.account_id != account_id or assignment.resource_kind != kind:
                continue
            if assignment.status != "granted" or assignment.action != "adminAssign":
                continue
            start = _parse_ts(assignment.start_date_time)
            end = _parse_ts(assignment.end_date_time)
            if start is None or end is None or not (start <= now <= end):
                continue
            target = assignment.role_id if kind == "role" else assignment.entitlement_id
            if target == resource_id:
                found.append(assignment)
        return found

    def _refresh_window_sessions(self, window: ChangeWindow) -> None:
        """Recompute the derived session id list of a change window."""
        linked = []
        for session_id in sorted(self.config.provisioning_sessions):
            session = self.config.provisioning_sessions[session_id]
            if session.change_window_id == window.id:
                linked.append(session_id)
        window.session_ids = linked

    def _refresh_session_counters(self, session: ProvisioningSession) -> None:
        """Recompute a session's account and operation counters."""
        session.total_operations = len(session.planned_assignments)
        accounts = self._account_set_of_session(session)
        session.total_accounts = len(accounts)
        granted = []
        failed = []
        for assignment in sorted(self.config.role_assignments.values(), key=lambda a: (a.created_at, a.id)):
            if assignment.session_id != session.id:
                continue
            if assignment.status in ("granted", "pendingApproval"):
                if assignment.account_id not in granted:
                    granted.append(assignment.account_id)
            elif assignment.status in ("denied", "failed", "revoked"):
                if assignment.account_id not in failed:
                    failed.append(assignment.account_id)
        session.successful_accounts = len(granted)
        session.failed_accounts = len([a for a in failed if a not in granted])

    def _sync_sessions_for_window(self, window: ChangeWindow) -> None:
        """Propagate a window state change onto its linked provisioning sessions."""
        self._refresh_window_sessions(window)
        now = self._now_dt()
        for session_id in window.session_ids:
            session = self.config.provisioning_sessions.get(session_id)
            if session is None:
                continue
            if window.state == "canceled":
                if session.status not in ("completed", "completedWithErrors", "failed"):
                    session.status = "canceled"
            elif window.state == "implement":
                if session.status in ("scheduled", "queued"):
                    start = _parse_ts(session.scheduled_start)
                    if start is not None and now >= start:
                        session.status = "inProgress"
                        session.started_at = self._now()
                    else:
                        session.status = "queued"
            elif window.state in ("authorize", "scheduled"):
                if session.status == "scheduled":
                    start = _parse_ts(session.scheduled_start)
                    if start is not None and now >= start:
                        session.status = "queued"
            elif window.state in ("review", "closed"):
                if session.status in ("scheduled", "queued", "inProgress"):
                    session.status = "completedWithErrors" if session.failed_operations > 0 else "completed"
                    session.completed_at = self._now()
            session.last_updated_at = self._now()
            self._refresh_session_counters(session)

    def _window_has_inprogress_session(self, window: ChangeWindow) -> bool:
        """True when any linked session is inProgress."""
        for session in self.config.provisioning_sessions.values():
            if session.change_window_id == window.id and session.status == "inProgress":
                return True
        return False

    def _assignment_out_of_window(self, assignment: RoleAssignment) -> bool:
        """True when a grant's start falls outside its linked window's planned bounds."""
        if not assignment.change_window_id:
            return True
        window = self.config.change_windows.get(assignment.change_window_id)
        if window is None:
            return True
        start = _parse_ts(assignment.start_date_time)
        window_start = _parse_ts(window.planned_start)
        window_end = _parse_ts(window.planned_end)
        if start is None or window_start is None or window_end is None:
            return True
        return not (window_start <= start <= window_end)

    def _expire_assignments(self) -> None:
        """Mark granted assignments past their end date as expired."""
        now = self._now_dt()
        for assignment in self.config.role_assignments.values():
            if assignment.status != "granted":
                continue
            end = _parse_ts(assignment.end_date_time)
            if end is not None and end < now:
                assignment.status = "expired"
                assignment.assignment_state = None

    def _build_findings(self, session: ProvisioningSession, scope: VerificationScope) -> List[VerificationFinding]:
        """Deterministically reconcile a session's plan against live grants."""
        accounts = self.config.accounts
        now = self._now_dt()
        account_filter = [a for a in scope.account_ids if a]
        department = scope.department
        role_filter = [r for r in scope.role_ids if r]
        entitlement_filter = [e for e in scope.entitlement_ids if e]

        def account_ok(account_id: str) -> bool:
            if account_filter and account_id not in account_filter:
                return False
            if department:
                account = accounts.get(account_id)
                if account is None or (account.department or "").lower() != department.lower():
                    return False
            return True

        def resource_ok(kind: str, resource_id: str) -> bool:
            if kind == "role":
                return (not role_filter) or (resource_id in role_filter)
            return (not entitlement_filter) or (resource_id in entitlement_filter)

        universe: List[str] = []
        for account_id in self._account_set_of_session(session):
            if account_id not in universe:
                universe.append(account_id)
        for account_id in account_filter:
            if account_id not in universe:
                universe.append(account_id)

        plan_map: Dict[tuple, PlannedAssignment] = {}
        for entry in session.planned_assignments:
            if entry.action != "adminAssign":
                continue
            if not account_ok(entry.account_id):
                continue
            if not resource_ok(entry.resource_kind, entry.resource_id):
                continue
            key = (entry.account_id, entry.resource_kind, entry.resource_id)
            if key not in plan_map:
                plan_map[key] = entry

        actual_map: Dict[tuple, RoleAssignment] = {}
        for assignment in sorted(self.config.role_assignments.values(), key=lambda a: (a.created_at, a.id)):
            if assignment.status not in ("granted", "expired"):
                continue
            if assignment.action != "adminAssign":
                continue
            if assignment.account_id not in universe:
                continue
            if not account_ok(assignment.account_id):
                continue
            kind = assignment.resource_kind
            resource_id = assignment.role_id if kind == "role" else assignment.entitlement_id
            if not resource_id:
                continue
            if not resource_ok(kind, resource_id):
                continue
            key = (assignment.account_id, kind, resource_id)
            if key not in actual_map:
                actual_map[key] = assignment

        ordered: List[tuple] = []
        for key in sorted(k for k in actual_map if k not in plan_map):
            ordered.append((key, "excess_access"))
        for key in sorted(k for k in plan_map if k not in actual_map):
            ordered.append((key, "missing_access"))
        expired_keys = []
        out_of_window_keys = []
        in_plan_keys = []
        for key in sorted(k for k in plan_map if k in actual_map):
            assignment = actual_map[key]
            end = _parse_ts(assignment.end_date_time)
            if assignment.status == "expired" or (end is not None and end < now):
                expired_keys.append(key)
            elif self._assignment_out_of_window(assignment):
                out_of_window_keys.append(key)
            else:
                in_plan_keys.append(key)
        for key in expired_keys:
            ordered.append((key, "expired_assignment"))
        for key in out_of_window_keys:
            ordered.append((key, "out_of_window"))
        for key in in_plan_keys:
            ordered.append((key, "in_plan"))

        recommendation_of = {
            "in_plan": "approve",
            "excess_access": "deny",
            "missing_access": "approve",
            "expired_assignment": "deny",
            "out_of_window": "deny",
        }

        findings: List[VerificationFinding] = []
        for key, variance in ordered:
            account_id, kind, resource_id = key
            findings.append(
                VerificationFinding(
                    id=f"fd-{self._next('finding'):06d}",
                    verification_id="",
                    principal_id=account_id,
                    principal_link=f"https://iam.internal/v1/accounts/{account_id}",
                    resource_kind=kind,
                    resource_id=resource_id,
                    resource_display_name=self._resource_name(kind, resource_id),
                    resource_link=self._resource_link(kind, resource_id),
                    variance_type=variance,
                    recommendation=recommendation_of[variance],
                    decision="notReviewed",
                    justification=None,
                    reviewed_by=None,
                    reviewed_date_time=None,
                    decided_at=None,
                    apply_result="new",
                    apply_description="",
                    remediation_status="open",
                    remediation_assignment_id=None,
                )
            )
        return findings

    # ------------------------------------------------------------------ seed

    @staticmethod
    def _seed_account_id(index: int) -> str:
        """Deterministic UUID-shaped seeded account identifier."""
        return f"{index:08x}-0000-4000-8000-{index:012x}"

    def _seed(self) -> None:
        """Populate the console with deterministic reference data and history."""
        c = self.config
        base = _parse_ts("2026-01-05T09:00:00Z")
        owner = self._seed_account_id(1)

        # ----- catalogs
        catalog_specs = [
            ("cat-corp-workforce", "Corporate Workforce", "Workforce entitlements owned by HR and IT.", "userManaged", "enabled", False),
            ("cat-privileged", "Privileged Access", "Privileged and governance-controlled access packages.", "governance", "enabled", False),
            ("cat-finance", "Finance Applications", "Finance-owned requestable packages.", "userManaged", "enabled", False),
            ("cat-aws", "AWS Account Access", "AWS IAM Identity Center permission sets and accounts.", "serviceDefault", "enabled", False),
            ("cat-legacy", "Legacy Systems", "Decommissioned catalog retained for audit.", "userManaged", "disabled", False),
        ]
        for offset, (cid, name, desc, ctype, state, visible) in enumerate(catalog_specs):
            c.catalogs[cid] = Catalog(
                id=cid,
                display_name=name,
                description=desc,
                catalog_type=ctype,
                state=state,
                is_externally_visible=visible,
                owner_ids=[owner],
                created_at=_fmt(base + timedelta(days=offset)),
                modified_at=_fmt(base + timedelta(days=120 + offset)),
            )

        # ----- roles
        role_specs = [
            ("rol-priv-global-reader", "Global Reader", "directory_role", "cat-privileged", "tenant", "/", "PT8H", False, False, 180, "low"),
            ("rol-priv-helpdesk-admin", "Helpdesk Administrator", "directory_role", "cat-privileged", "tenant", "/", "PT8H", True, True, 90, "high"),
            ("rol-priv-user-admin", "User Administrator", "directory_role", "cat-privileged", "tenant", "/", "PT8H", True, True, 90, "high"),
            ("rol-priv-app-admin", "Application Administrator", "directory_role", "cat-privileged", "tenant", "/", "PT4H", True, True, 60, "high"),
            ("rol-priv-role-admin", "Privileged Role Administrator", "directory_role", "cat-privileged", "tenant", "/", "PT2H", True, True, 30, "critical"),
            ("rol-priv-sec-reader", "Security Reader", "directory_role", "cat-privileged", "tenant", "/", "PT8H", False, False, 180, "low"),
            ("rol-priv-iga-admin", "Identity Governance Administrator", "directory_role", "cat-privileged", "tenant", "/", "PT4H", True, True, 60, "critical"),
            ("rol-fin-approver", "Finance Approver", "app_role", "cat-finance", "tenant", "/", "PT8H", False, True, 90, "medium"),
            ("rol-fin-ap-clerk", "Accounts Payable Clerk", "app_role", "cat-finance", "tenant", "/", "PT8H", False, False, 120, "medium"),
            ("rol-hr-ops", "HR Operations Specialist", "app_role", "cat-corp-workforce", "tenant", "/", "PT8H", False, True, 120, "medium"),
            ("rol-it-servicedesk", "Service Desk Agent", "permission_set", "cat-aws", "aws_account", "111122223333", "PT12H", False, False, 365, "low"),
            ("rol-aws-readonly", "AWS ReadOnlyAccess", "permission_set", "cat-aws", "aws_account", "123456789012", "PT8H", False, False, 365, "low"),
            ("rol-aws-poweruser", "AWS PowerUserAccess", "permission_set", "cat-aws", "aws_account", "123456789012", "PT4H", True, True, 30, "high"),
            ("rol-aws-prod-deploy", "ProductionDeployRole", "permission_set", "cat-aws", "aws_account", "123456789012", "PT2H", True, True, 21, "critical"),
            ("rol-aws-dba", "DatabaseAdministrator", "permission_set", "cat-aws", "aws_account", "444455556666", "PT4H", True, True, 30, "critical"),
            ("rol-data-analyst", "Snowflake Analyst", "app_role", "cat-finance", "tenant", "/", "PT12H", False, False, 180, "medium"),
            ("rol-contractor-base", "ContractorBaseAccess", "app_role", "cat-corp-workforce", "tenant", "/", "PT8H", False, False, 90, "low"),
            ("rol-cloud-auditor", "Cloud Security Auditor", "permission_set", "cat-aws", "aws_account", "123456789012", "PT8H", False, True, 180, "medium"),
        ]
        for offset, spec in enumerate(role_specs):
            rid, name, rtype, catalog_id, scope_type, scope_id, duration, priv, approval, max_days, risk = spec
            arn = None
            relay = None
            if rtype == "permission_set":
                arn = f"arn:aws:sso:::permissionSet/ssoins-1234567890abcdef/ps-{offset:016x}"
                relay = "https://us-east-1.signin.aws.amazon.com/platform/saml/acs/platform"
            c.roles[rid] = Role(
                id=rid,
                display_name=name,
                description=f"{name} approved role managed by the identity governance team.",
                role_type=rtype,
                catalog_id=catalog_id,
                scope_type=scope_type,
                scope_id=scope_id,
                permission_set_arn=arn,
                relay_state=relay,
                session_duration=duration,
                is_privileged=priv,
                requires_approval=approval,
                max_assignment_days=max_days,
                risk_level=risk,
                status="approved",
                created_at=_fmt(_parse_ts("2026-05-11T14:22:08Z") + timedelta(days=offset)),
            )

        # ----- entitlements
        entitlement_specs = [
            ("ent-sfdc-full", "cat-finance", "Salesforce CRM Full License", "application", "sfdc-prod", 90, 90, True, True, ["ent-sfdc-readonly"]),
            ("ent-sfdc-readonly", "cat-finance", "Salesforce CRM Read-Only", "application", "sfdc-prod", 180, 180, False, False, ["ent-sfdc-full"]),
            ("ent-workday-hcm", "cat-corp-workforce", "Workday HCM - Employee Records", "application", "workday-prod", 120, 120, True, True, []),
            ("ent-fin-shared-drive", "cat-finance", "Finance Shared Drive", "group", "grp-fin-share", 365, 365, False, True, []),
            ("ent-hr-confidential", "cat-corp-workforce", "HR Confidential Folder", "group", "grp-hr-conf", 90, 90, True, True, []),
            ("ent-aws-prod", "cat-aws", "AWS Production Account Access", "aws_account", "123456789012", 30, 30, True, True, ["ent-aws-sandbox"]),
            ("ent-aws-sandbox", "cat-aws", "AWS Sandbox Account Access", "aws_account", "999988887777", 90, 90, False, False, ["ent-aws-prod"]),
            ("ent-github-org", "cat-corp-workforce", "GitHub Enterprise Org Member", "application", "github-enterprise", 365, 365, False, False, []),
            ("ent-jira-admin", "cat-corp-workforce", "Jira Project Administrator", "application", "jira-cloud", 120, 120, False, True, []),
            ("ent-snowflake-analyst", "cat-finance", "Snowflake Analyst", "application", "snowflake-prod", 180, 180, False, True, []),
            ("ent-snow-itsm", "cat-corp-workforce", "ServiceNow ITSM Agent", "application", "snow-itsm", 365, 365, False, False, []),
            ("ent-sp-legal", "cat-corp-workforce", "SharePoint Legal Site - Contributor", "site", "sp-legal", 180, 180, False, True, []),
            ("ent-vpn-corp", "cat-corp-workforce", "VPN Corporate Access", "application", "vpn-corp", 365, 365, False, False, []),
            ("ent-okta-admin", "cat-privileged", "Okta Admin Console Access", "application", "okta-admin", 30, 30, True, True, []),
            ("ent-datadog-oncall", "cat-corp-workforce", "Datadog On-Call", "application", "datadog", 180, 180, False, True, []),
            ("ent-sap-fin-viewer", "cat-finance", "SAP Finance Viewer", "application", "sap-fin", 120, 120, False, True, ["ent-sfdc-full"]),
            ("ent-cost-mgmt", "cat-aws", "Cloud Cost Management Console", "application", "cost-mgmt", 90, 90, False, False, []),
            ("ent-mfa-exempt", "cat-privileged", "Legacy MFA Exemption", "application", "legacy-mfa", 14, 14, True, True, []),
        ]
        for offset, spec in enumerate(entitlement_specs):
            eid, catalog_id, name, rtype, resource_id, default_days, max_days, justify, approval, incompatible = spec
            c.entitlements[eid] = Entitlement(
                id=eid,
                catalog_id=catalog_id,
                display_name=name,
                description=f"Requestable access package: {name}.",
                resource_type=rtype,
                resource_id=resource_id,
                is_hidden=False,
                is_requestable=True,
                assignment_policy_id=None,
                default_duration_days=default_days,
                max_duration_days=max_days,
                requires_justification=justify,
                approval_required=approval,
                incompatible_with=list(incompatible),
                owner_id=owner,
                status="enabled",
            )

        # ----- accounts
        first_names = [
            "Ade", "Barbara", "Marcus", "Nina", "Omar", "Priya", "Quentin", "Rosa", "Samir", "Tara",
            "Ulrich", "Vera", "Wesley", "Xena", "Yuri", "Zara", "Amara", "Bruno", "Chloe", "Dmitri",
        ]
        last_names = [
            "Okonkwo", "Jensen", "Feld", "Petrov", "Haddad", "Iyer", "Novak", "Silva", "Rahman", "Lund",
            "Weber", "Koval", "Banks", "Ng", "Sokolov", "Ahmed", "Diallo", "Rossi", "Moreau", "Tanaka",
        ]
        departments = [
            "Finance", "Human Resources", "IT Operations", "Security",
            "Engineering", "Sales", "Legal", "Data Platform",
        ]
        for index in range(40):
            number = index + 1
            first = first_names[index % 20]
            last = last_names[(index * 3) % 20]
            department = departments[index % 8]
            employee_type = "Employee"
            if index % 11 == 3:
                employee_type = "Contractor"
            elif index % 13 == 5:
                employee_type = "Vendor"
            elif index % 17 == 7:
                employee_type = "Consultant"
            status = "active"
            provisioning_state = "delivered"
            enabled = True
            if index in (7, 23, 31):
                status = "provisioning"
                provisioning_state = "delivering"
            elif index in (11, 27):
                status = "disabled"
                enabled = False
            leave_date = "2026-09-30T00:00:00Z" if index in (3, 14, 25) else None
            source = ("scim", "hr_import", "manual")[index % 3]
            created = _fmt(base + timedelta(minutes=index * 37))
            manager_id = self._seed_account_id(index) if index > 0 and index % 5 != 0 else None
            c.accounts[self._seed_account_id(number)] = Account(
                id=self._seed_account_id(number),
                external_id=f"{700000 + index}",
                user_name=f"{first.lower()}.{last.lower()}{index:02d}@contoso.com",
                display_name=f"{first} {last}",
                given_name=first,
                family_name=last,
                mail=f"{first.lower()}.{last.lower()}{index:02d}@contoso.com",
                account_enabled=enabled,
                department=department,
                job_title=f"{department} Specialist",
                employee_id=f"{900000 + index}",
                employee_type=employee_type,
                employee_hire_date=_fmt(base - timedelta(days=400 - index)),
                employee_leave_date=leave_date,
                manager_id=manager_id,
                office_location=["Charlotte", "Seattle", "Austin", "Toronto"][index % 4],
                status=status,
                provisioning_state=provisioning_state,
                source=source,
                created_at=created,
                updated_at=created,
                deleted_at=None,
                version='W/"%016x"' % (number * 2654435761 % (1 << 60)),
            )

        # ----- change windows
        window_specs = [
            ("chg-0041201", "CHG0041201", "August wave 1 provisioning window", "normal", "closed", "moderate", "2026-08-04T02:00:00Z", "2026-08-04T06:00:00Z", "approved", "successful", []),
            ("chg-0041202", "CHG0041202", "AWS account bulk onboarding window", "standard", "closed", "low", "2026-08-11T02:00:00Z", "2026-08-11T06:00:00Z", "approved", "successful", ["ent-aws-sandbox"]),
            ("chg-0041203", "CHG0041203", "Finance role-change window", "normal", "review", "moderate", "2026-08-18T02:00:00Z", "2026-08-18T06:00:00Z", "approved", None, ["ent-sfdc-readonly"]),
            ("chg-0041204", "CHG0041204", "Privileged renewals window", "normal", "review", "high", "2026-08-25T02:00:00Z", "2026-08-25T06:00:00Z", "approved", None, ["ent-okta-admin"]),
            ("chg-0041205", "CHG0041205", "September onboarding wave 2 window", "normal", "scheduled", "moderate", "2026-09-08T02:00:00Z", "2026-09-08T06:00:00Z", "approved", None, []),
            ("chg-0041206", "CHG0041206", "September access review window", "normal", "assess", "moderate", "2026-09-15T02:00:00Z", "2026-09-15T06:00:00Z", "requested", None, []),
            ("chg-0041207", "CHG0041207", "Emergency security role-change window", "emergency", "scheduled", "high", "2026-09-22T02:00:00Z", "2026-09-22T06:00:00Z", "approved", None, []),
            ("chg-0041208", "CHG0041208", "September vendor offboarding window", "normal", "scheduled", "moderate", "2026-09-29T02:00:00Z", "2026-09-29T06:00:00Z", "approved", None, []),
        ]
        for spec in window_specs:
            wid, number, short, ctype, state, risk, pstart, pend, approval, close_code, affected = spec
            approved_by = owner if approval == "approved" else None
            approval_dt = _fmt(_parse_ts(pstart) - timedelta(hours=20)) if approval == "approved" else None
            c.change_windows[wid] = ChangeWindow(
                id=wid,
                number=number,
                short_description=short,
                description=f"{short} approved by the change advisory board.",
                change_type=ctype,
                state=state,
                risk=risk,
                planned_start=pstart,
                planned_end=pend,
                work_start=pstart if state in ("implement", "review", "closed") else None,
                work_end=_fmt(_parse_ts(pend) + timedelta(hours=1)) if state in ("review", "closed") else None,
                requested_by=owner,
                assignment_group="IAM Provisioning",
                approval=approval,
                approved_by=approved_by,
                approval_dt=approval_dt,
                close_code=close_code,
                session_ids=[],
                affected_entitlement_ids=list(affected),
                conflict_ids=[],
            )

        # ----- provisioning sessions
        session_specs = [
            ("ses-2026-08-onboard-wave1", "August onboarding wave 1", "onboarding", "chg-0041201", "completed", "IT Operations", 12),
            ("ses-2026-08-rolechange-finance", "August role-change wave for Finance", "role_change", "chg-0041203", "completedWithErrors", "Finance", 8),
            ("ses-2026-08-bulk-sync-aws", "August bulk sync for AWS accounts", "bulk_sync", "chg-0041202", "completed", None, 6),
            ("ses-2026-08-offboard-contractors", "August contractor offboarding", "offboarding", "chg-0041203", "completed", None, 6),
            ("ses-2026-09-onboard-wave2", "September onboarding wave 2", "onboarding", "chg-0041205", "scheduled", "Sales", 5),
            ("ses-2026-09-rolechange-security", "September role-change wave for Security", "role_change", "chg-0041207", "scheduled", "Security", 5),
            ("ses-2026-09-access-recert-q3", "Q3 access recertification sweep", "bulk_sync", "chg-0041205", "scheduled", None, 6),
            ("ses-2026-09-bulk-sync-hr", "September bulk sync for HR", "bulk_sync", "chg-0041205", "scheduled", "Human Resources", 5),
            ("ses-2026-09-offboard-vendor", "September vendor offboarding", "offboarding", "chg-0041208", "scheduled", None, 4),
            ("ses-2026-09-privileged-renewals", "Privileged renewals", "role_change", "chg-0041204", "completed", None, 3),
        ]
        sessions_created: List[ProvisioningSession] = []
        for s_index, spec in enumerate(session_specs):
            sid, display_name, stype, window_id, status, department, plan_count = spec
            window = c.change_windows[window_id]
            scheduled_start = window.planned_start
            scheduled_end = window.planned_end
            plan: List[PlannedAssignment] = []
            for p in range(plan_count):
                account_number = (s_index * 11 + p * 3) % 40 + 1
                account_id = self._seed_account_id(account_number)
                kind, resource_id = PLAN_RESOURCE_POOL[(s_index * 5 + p) % 12]
                days = 90
                if kind == "role":
                    role = c.roles.get(resource_id)
                    days = role.max_assignment_days if role else 90
                else:
                    entitlement = c.entitlements.get(resource_id)
                    days = entitlement.default_duration_days if entitlement else 90
                planned_end = _fmt(_parse_ts(scheduled_start) + timedelta(days=days))
                plan.append(
                    PlannedAssignment(
                        account_id=account_id,
                        resource_kind=kind,
                        resource_id=resource_id,
                        action="adminAssign",
                        planned_start=scheduled_start,
                        planned_end=planned_end,
                        justification=f"Approved {stype.replace('_', ' ')} plan for wave {s_index + 1}.",
                    )
                )
            started_at = None
            completed_at = None
            if status in ("inProgress", "completed", "completedWithErrors"):
                started_at = scheduled_start
            if status in ("completed", "completedWithErrors"):
                completed_at = _fmt(_parse_ts(scheduled_end) + timedelta(minutes=20))
            failed_operations = 2 if status == "completedWithErrors" else 0
            successful = 0
            failed = 0
            session = ProvisioningSession(
                id=sid,
                display_name=display_name,
                session_type=stype,
                status=status,
                workflow_execution_type="scheduled",
                scheduled_start=scheduled_start,
                scheduled_end=scheduled_end,
                started_at=started_at,
                completed_at=completed_at,
                last_updated_at=completed_at or scheduled_start,
                change_window_id=window_id,
                scope_department=department,
                scope_account_ids=[],
                connector="scim",
                total_accounts=0,
                successful_accounts=successful,
                failed_accounts=failed,
                total_operations=len(plan),
                failed_operations=failed_operations,
                planned_assignments=plan,
                errors=[],
            )
            c.provisioning_sessions[sid] = session
            sessions_created.append(session)
            self._refresh_window_sessions(window)

        # ----- role assignments derived from the plans
        assignment_index = 0
        global_index = 0
        for s_index, session in enumerate(sessions_created):
            if session.status not in ("completed", "completedWithErrors", "inProgress"):
                continue
            window = c.change_windows[session.change_window_id]
            for entry in session.planned_assignments:
                if global_index % 5 == 3:
                    global_index += 1
                    continue
                status = "revoked" if global_index % 7 == 4 else "granted"
                start = entry.planned_start
                if status == "granted" and global_index % 11 == 6:
                    start = _fmt(_parse_ts(window.planned_start) - timedelta(hours=12))
                assignment_index += 1
                aid = f"ras-{assignment_index:05d}"
                c.role_assignments[aid] = RoleAssignment(
                    id=aid,
                    account_id=entry.account_id,
                    resource_kind=entry.resource_kind,
                    role_id=entry.resource_id if entry.resource_kind == "role" else None,
                    entitlement_id=entry.resource_id if entry.resource_kind == "entitlement" else None,
                    action="adminAssign",
                    status=status,
                    assignment_state="active" if status == "granted" else None,
                    provisioning_status="SUCCEEDED",
                    failure_reason=None,
                    request_id=f"req-{assignment_index:06d}",
                    justification=entry.justification,
                    ticket_info=TicketInfo(ticket_number=window.number, ticket_system="ServiceNow"),
                    directory_scope_id=window.id,
                    app_scope_id=None,
                    principal_type="USER",
                    is_validation_only=False,
                    start_date_time=start,
                    end_date_time=entry.planned_end,
                    requested_by=owner,
                    approved_by=owner if status == "granted" else None,
                    approval_id=None,
                    session_id=session.id,
                    change_window_id=window.id,
                    is_planned=True,
                    created_at=start,
                    completed_at=start if status == "granted" else None,
                )
                global_index += 1

        # ----- excess session-linked grants (deliberate drift)
        for s_index in (1, 2):
            session = sessions_created[s_index]
            window = c.change_windows[session.change_window_id]
            for extra in range(2):
                account_number = (s_index * 11 + 7 + extra * 5) % 40 + 1
                kind, resource_id = PLAN_RESOURCE_POOL[(s_index * 3 + extra + 4) % 12]
                assignment_index += 1
                aid = f"ras-{assignment_index:05d}"
                c.role_assignments[aid] = RoleAssignment(
                    id=aid,
                    account_id=self._seed_account_id(account_number),
                    resource_kind=kind,
                    role_id=resource_id if kind == "role" else None,
                    entitlement_id=resource_id if kind == "entitlement" else None,
                    action="adminAssign",
                    status="granted",
                    assignment_state="active",
                    provisioning_status="SUCCEEDED",
                    failure_reason=None,
                    request_id=f"req-{assignment_index:06d}",
                    justification="Out-of-plan grant raised directly against the target system.",
                    ticket_info=TicketInfo(ticket_number=window.number, ticket_system="ServiceNow"),
                    directory_scope_id=window.id,
                    app_scope_id=None,
                    principal_type="USER",
                    is_validation_only=False,
                    start_date_time=window.planned_start,
                    end_date_time=_fmt(_parse_ts(window.planned_start) + timedelta(days=120)),
                    requested_by=owner,
                    approved_by=owner,
                    approval_id=None,
                    session_id=session.id,
                    change_window_id=window.id,
                    is_planned=False,
                    created_at=window.planned_start,
                    completed_at=window.planned_start,
                )

        # ----- out-of-band grants
        reserved = set((0 * 11 + p * 3) % 40 for p in range(12))
        available = [index for index in range(40) if index not in reserved]
        for k in range(20):
            account_number = available[(k * 3) % len(available)] + 1
            kind, resource_id = PLAN_RESOURCE_POOL[(k * 5 + 2) % 12]
            assignment_index += 1
            aid = f"ras-{assignment_index:05d}"
            if k < 4:
                start_dt = _parse_ts("2026-04-01T09:00:00Z") + timedelta(days=k)
                end_dt = start_dt + timedelta(days=30)
            else:
                start_dt = _parse_ts("2026-06-15T09:00:00Z") + timedelta(days=k)
                end_dt = start_dt + timedelta(days=90)
            c.role_assignments[aid] = RoleAssignment(
                id=aid,
                account_id=self._seed_account_id(account_number),
                resource_kind=kind,
                role_id=resource_id if kind == "role" else None,
                entitlement_id=resource_id if kind == "entitlement" else None,
                action="adminAssign",
                status="granted",
                assignment_state="active",
                provisioning_status="SUCCEEDED",
                failure_reason=None,
                request_id=f"req-{assignment_index:06d}",
                justification="Out-of-band grant recorded by the legacy provisioning bridge.",
                ticket_info=TicketInfo(ticket_number=None, ticket_system=None),
                directory_scope_id="/",
                app_scope_id=None,
                principal_type="USER",
                is_validation_only=False,
                start_date_time=_fmt(start_dt),
                end_date_time=_fmt(end_dt),
                requested_by=owner,
                approved_by=owner,
                approval_id=None,
                session_id=None,
                change_window_id=None,
                is_planned=False,
                created_at=_fmt(start_dt),
                completed_at=_fmt(start_dt),
            )

        # pad to exactly 60 grant rows
        k = 0
        while len(c.role_assignments) < 60:
            account_number = available[(k * 7 + 5) % len(available)] + 1
            kind, resource_id = PLAN_RESOURCE_POOL[(k * 7 + 3) % 12]
            assignment_index += 1
            aid = f"ras-{assignment_index:05d}"
            start_dt = _parse_ts("2026-06-20T09:00:00Z") + timedelta(days=k)
            end_dt = start_dt + timedelta(days=90)
            c.role_assignments[aid] = RoleAssignment(
                id=aid,
                account_id=self._seed_account_id(account_number),
                resource_kind=kind,
                role_id=resource_id if kind == "role" else None,
                entitlement_id=resource_id if kind == "entitlement" else None,
                action="adminAssign",
                status="granted",
                assignment_state="active",
                provisioning_status="SUCCEEDED",
                failure_reason=None,
                request_id=f"req-{assignment_index:06d}",
                justification="Out-of-band grant recorded by the legacy provisioning bridge.",
                ticket_info=TicketInfo(ticket_number=None, ticket_system=None),
                directory_scope_id="/",
                app_scope_id=None,
                principal_type="USER",
                is_validation_only=False,
                start_date_time=_fmt(start_dt),
                end_date_time=_fmt(end_dt),
                requested_by=owner,
                approved_by=owner,
                approval_id=None,
                session_id=None,
                change_window_id=None,
                is_planned=False,
                created_at=_fmt(start_dt),
                completed_at=_fmt(start_dt),
            )
            k += 1

        for session in c.provisioning_sessions.values():
            self._refresh_session_counters(session)
        for window in c.change_windows.values():
            self._refresh_window_sessions(window)
        self._expire_assignments()

        # ----- seeded verifications
        primary = c.provisioning_sessions["ses-2026-08-onboard-wave1"]
        reviewer = ReviewerScope(
            id=None,
            user_id=owner,
            query=f"/users/{owner}",
        )
        verification = AccessVerification(
            id="av-0001",
            session_id=primary.id,
            change_window_id=primary.change_window_id,
            scope=VerificationScope(
                account_ids=[],
                department=primary.scope_department,
                entitlement_ids=[],
                role_ids=[],
            ),
            status="completed",
            start_date_time=primary.scheduled_start,
            end_date_time=primary.scheduled_end,
            reviewers=[reviewer],
            planned_count=len(primary.planned_assignments),
            actual_count=0,
            findings_count=0,
            variance_counts=VarianceCounts(),
            errors=[],
            created_at=_fmt(_parse_ts(primary.scheduled_end) + timedelta(minutes=30)),
            applied_at=None,
        )
        c.access_verifications[verification.id] = verification
        counts = VarianceCounts()
        findings = self._build_findings(primary, verification.scope)
        for finding in findings:
            finding.verification_id = verification.id
            setattr(counts, finding.variance_type, getattr(counts, finding.variance_type) + 1)
            c.verification_findings[finding.id] = finding
        verification.variance_counts = counts
        verification.actual_count = len([
            assignment for assignment in c.role_assignments.values()
            if assignment.session_id == primary.id
            and assignment.status in ("granted", "expired")
        ])
        verification.findings_count = len(findings)

        c.counters = {
            "account": 41,
            "change": 41209,
            "session": 1,
            "assignment": assignment_index + 1,
            "verification": 2,
            "finding": c.counters["finding"],
            "request": assignment_index + 1,
            "approval": 1,
            "job": 1,
            "version": 41,
        }

    # ------------------------------------------------------------------ discovery tools

    @tool
    def list_accounts(self, department: Optional[str] = None, employee_type: Optional[str] = None,
                      status: Optional[str] = None, account_enabled: Optional[bool] = None,
                      user_name_prefix: Optional[str] = None, top: int = 25,
                      after: Optional[str] = None) -> dict:
        """List workforce accounts matching the supplied filters.

        Args:
            department: Filter by department name (case-insensitive).
            employee_type: Filter by Employee, Contractor, Vendor or Consultant.
            status: Filter by provisioning, active, disabled or soft_deleted.
            account_enabled: Filter by sign-in-enabled flag.
            user_name_prefix: Case-insensitive prefix match on user_name.
            top: Page size, max 200.
            after: Opaque cursor from the previous page nextLink.

        Returns:
            Dictionary with @odata.count, value list of account summaries and @odata.nextLink.
        """
        if status is not None and status not in ACCOUNT_STATUSES:
            return _error(
                "ValidationException",
                "Unsupported filter value.",
                [_detail("invalidFilter", "status must be one of provisioning, active, disabled, soft_deleted.", "status")],
            )
        if employee_type is not None and employee_type.lower() not in [item.lower() for item in EMPLOYEE_TYPES]:
            return _error(
                "ValidationException",
                "Unsupported filter value.",
                [_detail("invalidFilter", "employee_type must be one of Employee, Contractor, Vendor, Consultant.", "employee_type")],
            )

        rows: List[Account] = []
        for account in self.config.accounts.values():
            if department is not None and (account.department or "").lower() != department.lower():
                continue
            if employee_type is not None and account.employee_type.lower() != employee_type.lower():
                continue
            if status is not None and account.status.lower() != status.lower():
                continue
            if account_enabled is not None and account.account_enabled != account_enabled:
                continue
            if user_name_prefix is not None and not account.user_name.lower().startswith(user_name_prefix.lower()):
                continue
            rows.append(account)
        rows.sort(key=lambda a: (a.user_name.lower(), a.id))

        summaries = [
            {
                "id": account.id,
                "user_name": account.user_name,
                "display_name": account.display_name,
                "department": account.department,
                "employee_type": account.employee_type,
                "account_enabled": account.account_enabled,
                "status": account.status,
                "provisioning_state": account.provisioning_state,
            }
            for account in rows
        ]
        paged = _page(summaries, top, after, "https://iam.internal/v1/accounts")
        return {
            "@odata.count": len(summaries),
            "value": paged["value"],
            "@odata.nextLink": paged["@odata.nextLink"],
        }

    @tool
    def get_account(self, account_id: Optional[str] = None, user_name: Optional[str] = None,
                    include_assignments: bool = True) -> dict:
        """Resolve one account by id or user_name and optionally read its live assignments.

        Args:
            account_id: Account id, alternative to user_name.
            user_name: Login identifier, alternative to account_id.
            include_assignments: Embed live assignments in the response.

        Returns:
            The full account record, optionally with an assignments list.
        """
        account: Optional[Account] = None
        if account_id:
            account = self.config.accounts.get(account_id)
        if account is None and user_name:
            for candidate in sorted(self.config.accounts.values(), key=lambda a: a.id):
                if candidate.user_name.lower() == user_name.lower():
                    account = candidate
                    break
        if account is None:
            return _error(
                "ResourceNotFound",
                "Account not found.",
                [_detail("ResourceNotFound", "No account matches the supplied identifier.", "account_id")],
            )

        payload = account.model_dump()
        if include_assignments:
            assignments = []
            for assignment in sorted(self.config.role_assignments.values(), key=lambda a: (a.created_at, a.id)):
                if assignment.account_id != account.id:
                    continue
                if assignment.status not in ("granted", "pendingApproval"):
                    continue
                assignments.append({
                    "id": assignment.id,
                    "resource_kind": assignment.resource_kind,
                    "role_id": assignment.role_id,
                    "entitlement_id": assignment.entitlement_id,
                    "status": assignment.status,
                    "assignment_state": assignment.assignment_state,
                    "start_date_time": assignment.start_date_time,
                    "end_date_time": assignment.end_date_time,
                })
            payload["assignments"] = assignments
        return payload

    @tool
    def create_account(self, user_name: Optional[str] = None, display_name: Optional[str] = None,
                       mail: Optional[str] = None, given_name: Optional[str] = None,
                       family_name: Optional[str] = None, department: Optional[str] = None,
                       job_title: Optional[str] = None, employee_id: Optional[str] = None,
                       employee_type: str = "Employee", employee_hire_date: Optional[str] = None,
                       manager_id: Optional[str] = None, office_location: Optional[str] = None,
                       account_enabled: bool = True, external_id: Optional[str] = None,
                       source: str = "manual") -> dict:
        """Onboard a workforce identity that can later receive grants.

        Args:
            user_name: Unique immutable login identifier.
            display_name: Required display name, max 256.
            mail: Required primary SMTP address.
            given_name: Given name, max 64.
            family_name: Family name, max 64.
            department: Org unit.
            job_title: Job title, max 128.
            employee_id: HR identifier, max 16.
            employee_type: Employee, Contractor, Vendor or Consultant.
            employee_hire_date: ISO-8601 UTC hire timestamp.
            manager_id: FK to the manager account.
            office_location: Office location, max 128.
            account_enabled: Sign-in enabled flag.
            external_id: Client-issued IdP or HR identifier.
            source: scim, hr_import or manual.

        Returns:
            The created account record, or a Graph-style error envelope.
        """
        missing = [
            name for name, value in (("user_name", user_name), ("display_name", display_name), ("mail", mail))
            if not value or not str(value).strip()
        ]
        if missing:
            return _error(
                "ValidationException",
                "display_name, mail and user_name are required to create a user.",
                [_detail("MissingField", f"{missing[0]} is required.", missing[0])],
            )
        if len(display_name) > 256:
            return _error(
                "ValidationException",
                "display_name must not exceed 256 characters.",
                [_detail("InvalidValue", "display_name max length is 256.", "display_name")],
            )
        if "@" not in mail or "." not in mail.split("@")[-1]:
            return _error(
                "ValidationException",
                "mail must be a valid SMTP address.",
                [_detail("InvalidValue", "mail must be SMTP-shaped.", "mail")],
            )
        if employee_type not in EMPLOYEE_TYPES:
            return _error(
                "ValidationException",
                "Unsupported employee_type.",
                [_detail("invalidFilter", "employee_type must be Employee, Contractor, Vendor or Consultant.", "employee_type")],
            )
        if source not in ACCOUNT_SOURCES:
            return _error(
                "ValidationException",
                "Unsupported source.",
                [_detail("invalidFilter", "source must be scim, hr_import or manual.", "source")],
            )
        if employee_hire_date is not None and _parse_ts(employee_hire_date) is None:
            return _error(
                "ValidationException",
                "employee_hire_date must be an ISO-8601 UTC timestamp.",
                [_detail("InvalidTimestamp", "Expected the 2026-08-03T00:00:00Z form.", "employee_hire_date")],
            )
        for existing in self.config.accounts.values():
            if existing.user_name.lower() == user_name.lower():
                return _error(
                    "ConflictException",
                    "user_name already exists.",
                    [_detail("UniquenessViolation", "user_name is unique and cannot be reassigned.", "user_name")],
                )
        if manager_id is not None and manager_id not in self.config.accounts:
            return _error(
                "ValidationException",
                "manager_id does not resolve to an account.",
                [_detail("InvalidReference", "manager_id must reference an existing account.", "manager_id")],
            )

        now = self._now()
        account_id = f"acct-{self._next('account'):05d}"
        account = Account(
            id=account_id,
            external_id=external_id,
            user_name=user_name,
            display_name=display_name,
            given_name=given_name,
            family_name=family_name,
            mail=mail,
            account_enabled=account_enabled,
            department=department,
            job_title=job_title,
            employee_id=employee_id,
            employee_type=employee_type,
            employee_hire_date=employee_hire_date,
            employee_leave_date=None,
            manager_id=manager_id,
            office_location=office_location,
            status="provisioning",
            provisioning_state="delivering",
            source=source,
            created_at=now,
            updated_at=now,
            deleted_at=None,
            version=self._new_version(),
        )
        self.config.accounts[account_id] = account
        self._advance()
        payload = account.model_dump()
        payload["assignments"] = []
        return payload

    @tool
    def update_account(self, account_id: Optional[str] = None, display_name: Optional[str] = None,
                       given_name: Optional[str] = None, family_name: Optional[str] = None,
                       mail: Optional[str] = None, department: Optional[str] = None,
                       job_title: Optional[str] = None, employee_type: Optional[str] = None,
                       employee_leave_date: Optional[str] = None, manager_id: Optional[str] = None,
                       office_location: Optional[str] = None, account_enabled: Optional[bool] = None,
                       version: Optional[str] = None) -> dict:
        """Correct account attributes, deactivate to block sign-in, or reactivate.

        Args:
            account_id: Account to update.
            display_name: New display name; cannot be cleared.
            given_name: New given name.
            family_name: New family name.
            mail: New SMTP address.
            department: New department.
            job_title: New job title.
            employee_type: New worker type.
            employee_leave_date: ISO-8601 UTC leave timestamp.
            manager_id: New manager account id.
            office_location: New office location.
            account_enabled: false disables sign-in, true reactivates.
            version: Expected weak ETag for optimistic concurrency.

        Returns:
            The updated account record with an advisory block, or a Graph-style error envelope.
        """
        account = self.config.accounts.get(account_id) if account_id else None
        if account is None:
            return _error(
                "ResourceNotFound",
                "Account not found.",
                [_detail("ResourceNotFound", "No account matches account_id.", "account_id")],
            )
        if version is not None and version != account.version:
            return _error(
                "PreconditionFailed",
                "The supplied version does not match the current account version.",
                [_detail("PreconditionFailed", "Re-read the account before updating.", "version")],
            )
        if display_name is not None and (not str(display_name).strip()):
            return _error(
                "ValidationException",
                "display_name cannot be cleared during updates.",
                [_detail("InvalidValue", "display_name must be a non-empty string.", "display_name")],
            )
        if employee_type is not None and employee_type not in EMPLOYEE_TYPES:
            return _error(
                "ValidationException",
                "Unsupported employee_type.",
                [_detail("invalidFilter", "employee_type must be Employee, Contractor, Vendor or Consultant.", "employee_type")],
            )
        if mail is not None and ("@" not in mail or "." not in mail.split("@")[-1]):
            return _error(
                "ValidationException",
                "mail must be a valid SMTP address.",
                [_detail("InvalidValue", "mail must be SMTP-shaped.", "mail")],
            )
        if manager_id is not None and manager_id not in self.config.accounts:
            return _error(
                "ValidationException",
                "manager_id does not resolve to an account.",
                [_detail("InvalidReference", "manager_id must reference an existing account.", "manager_id")],
            )

        leave_dt: Optional[datetime] = None
        if employee_leave_date is not None:
            leave_dt = _parse_ts(employee_leave_date)
            if leave_dt is None:
                return _error(
                    "ValidationException",
                    "employee_leave_date must be an ISO-8601 UTC timestamp.",
                    [_detail("InvalidTimestamp", "Expected the 2026-08-03T00:00:00Z form.", "employee_leave_date")],
                )

        effective_leave = leave_dt
        if effective_leave is None:
            effective_leave = _parse_ts(account.employee_leave_date)
        requires_offboarding = (
            (leave_dt is not None and leave_dt < self._now_dt())
            or (account_enabled is False and effective_leave is not None and effective_leave < self._now_dt())
        )
        if requires_offboarding and not self._has_offboarding_session(account.id):
            return _error(
                "ConflictException",
                "employee_leave_date is in the past and no offboarding session exists for this account.",
                [_detail("OffboardingRequired", "Create an offboarding provisioning session before disabling the account.", "employee_leave_date")],
            )

        if display_name is not None:
            account.display_name = display_name
            account.given_name = given_name if given_name is not None else account.given_name
            account.family_name = family_name if family_name is not None else account.family_name
        else:
            if given_name is not None:
                account.given_name = given_name
            if family_name is not None:
                account.family_name = family_name
        if mail is not None:
            account.mail = mail
        if department is not None:
            account.department = department
        if job_title is not None:
            account.job_title = job_title
        if employee_type is not None:
            account.employee_type = employee_type
        if employee_leave_date is not None:
            account.employee_leave_date = employee_leave_date
        if manager_id is not None:
            account.manager_id = manager_id
        if office_location is not None:
            account.office_location = office_location

        advisory: Dict[str, List[str]] = {}
        if account_enabled is not None:
            account.account_enabled = account_enabled
            if account_enabled:
                if account.status in ("provisioning", "disabled"):
                    account.status = "active"
                    account.provisioning_state = "delivered"
            else:
                account.status = "disabled"
                to_revoke = []
                for assignment in sorted(self.config.role_assignments.values(), key=lambda a: (a.created_at, a.id)):
                    if assignment.account_id == account.id and assignment.status in ("granted", "pendingApproval"):
                        to_revoke.append(assignment.id)
                advisory["assignments_to_revoke"] = to_revoke

        account.updated_at = self._now()
        account.version = self._new_version()
        self._advance()
        payload = account.model_dump()
        if advisory:
            payload["advisory"] = advisory
        return payload

    @tool
    def list_catalogs(self, state: Optional[str] = "enabled", catalog_type: Optional[str] = None) -> dict:
        """List access package catalogs that scope role and entitlement discovery.

        Args:
            state: enabled or disabled.
            catalog_type: userManaged, serviceDefault or governance.

        Returns:
            Dictionary with a value list of catalogs.
        """
        if state is not None and state not in CATALOG_STATES:
            return _error(
                "ValidationException",
                "Unsupported catalog state.",
                [_detail("invalidFilter", "state must be enabled or disabled.", "state")],
            )
        if catalog_type is not None and catalog_type not in CATALOG_TYPES:
            return _error(
                "ValidationException",
                "Unsupported catalog_type.",
                [_detail("invalidFilter", "catalog_type must be userManaged, serviceDefault or governance.", "catalog_type")],
            )
        rows = []
        for catalog in sorted(self.config.catalogs.values(), key=lambda c: (c.display_name.lower(), c.id)):
            if state is not None and catalog.state != state:
                continue
            if catalog_type is not None and catalog.catalog_type != catalog_type:
                continue
            rows.append(catalog.model_dump())
        return {"value": rows}

    @tool
    def list_roles(self, catalog_id: Optional[str] = None, role_type: Optional[str] = None,
                   is_privileged: Optional[bool] = None, status: Optional[str] = "approved",
                   display_name_contains: Optional[str] = None, top: int = 25,
                   after: Optional[str] = None) -> dict:
        """Browse the approved role catalog.

        Args:
            catalog_id: Restrict to one catalog.
            role_type: directory_role, permission_set or app_role.
            is_privileged: Restrict to privileged or non-privileged roles.
            status: approved, deprecated or retired.
            display_name_contains: Case-insensitive substring match.
            top: Page size.
            after: Opaque cursor from the previous page.

        Returns:
            Dictionary with a value list of verbose role records and @odata.nextLink.
        """
        if status is not None and status not in ROLE_STATUSES:
            return _error(
                "ValidationException",
                "Unsupported status filter.",
                [_detail("invalidFilter", "status must be approved, deprecated or retired.", "status")],
            )
        if role_type is not None and role_type not in ROLE_TYPES:
            return _error(
                "ValidationException",
                "Unsupported role_type filter.",
                [_detail("invalidFilter", "role_type must be directory_role, permission_set or app_role.", "role_type")],
            )
        rows = []
        for role in sorted(self.config.roles.values(), key=lambda r: (r.display_name.lower(), r.id)):
            if catalog_id is not None and role.catalog_id != catalog_id:
                continue
            if role_type is not None and role.role_type != role_type:
                continue
            if is_privileged is not None and role.is_privileged != is_privileged:
                continue
            if status is not None and role.status != status:
                continue
            if display_name_contains is not None and display_name_contains.lower() not in role.display_name.lower():
                continue
            rows.append(role.model_dump())
        return _page(rows, top, after, "https://iam.internal/v1/roles")

    @tool
    def get_role(self, role_id: Optional[str] = None) -> dict:
        """Read one role's constraints before assigning it.

        Args:
            role_id: Role to read.

        Returns:
            The full role record, or a Graph-style error envelope.
        """
        role = self.config.roles.get(role_id) if role_id else None
        if role is None:
            return _error(
                "ResourceNotFound",
                "Role not found.",
                [_detail("ResourceNotFound", "No role matches role_id.", "role_id")],
            )
        return role.model_dump()

    @tool
    def list_entitlements(self, catalog_id: Optional[str] = None, resource_type: Optional[str] = None,
                          is_requestable: Optional[bool] = None, is_hidden: bool = False,
                          display_name_contains: Optional[str] = None, top: int = 25,
                          after: Optional[str] = None) -> dict:
        """Browse requestable access packages.

        Args:
            catalog_id: Restrict to one catalog.
            resource_type: group, application, site or aws_account.
            is_requestable: Restrict to requestable packages.
            is_hidden: Include hidden packages.
            display_name_contains: Case-insensitive substring match.
            top: Page size.
            after: Opaque cursor from the previous page.

        Returns:
            Dictionary with a value list of entitlement records and @odata.nextLink.
        """
        if resource_type is not None and resource_type not in RESOURCE_TYPES:
            return _error(
                "ValidationException",
                "Unsupported resource_type.",
                [_detail("invalidFilter", "resource_type must be group, application, site or aws_account.", "resource_type")],
            )
        rows = []
        for entitlement in sorted(self.config.entitlements.values(), key=lambda e: (e.display_name.lower(), e.id)):
            if catalog_id is not None and entitlement.catalog_id != catalog_id:
                continue
            if resource_type is not None and entitlement.resource_type != resource_type:
                continue
            if is_requestable is not None and entitlement.is_requestable != is_requestable:
                continue
            if entitlement.is_hidden != is_hidden:
                continue
            if display_name_contains is not None and display_name_contains.lower() not in entitlement.display_name.lower():
                continue
            rows.append(entitlement.model_dump())
        return _page(rows, top, after, "https://iam.internal/v1/entitlements")

    @tool
    def get_entitlement(self, entitlement_id: Optional[str] = None) -> dict:
        """Read one access package including its incompatibilities and duration bounds.

        Args:
            entitlement_id: Entitlement to read.

        Returns:
            The full entitlement record, or a Graph-style error envelope.
        """
        entitlement = self.config.entitlements.get(entitlement_id) if entitlement_id else None
        if entitlement is None:
            return _error(
                "ResourceNotFound",
                "Entitlement not found.",
                [_detail("ResourceNotFound", "No entitlement matches entitlement_id.", "entitlement_id")],
            )
        return entitlement.model_dump()

    # ------------------------------------------------------------------ scheduling tools

    @tool
    def get_change_window(self, change_window_id: Optional[str] = None,
                          number: Optional[str] = None) -> dict:
        """Read one CAB change window without advancing its lifecycle.

        Args:
            change_window_id: Internal window id, alternative to number.
            number: User-facing CHG number, alternative to change_window_id.

        Returns:
            The full change-window record, or a Graph-style error envelope.
        """
        window = self.config.change_windows.get(change_window_id) if change_window_id else None
        if window is None and number:
            window = next(
                (item for item in self.config.change_windows.values() if item.number == number),
                None,
            )
        if window is None:
            return _error(
                "ResourceNotFound",
                "Change window not found.",
                [_detail(
                    "ResourceNotFound",
                    "No change window matches change_window_id or number.",
                    "change_window_id",
                )],
            )
        return window.model_dump()

    @tool
    def create_change_window(self, short_description: Optional[str] = None,
                             change_type: Optional[str] = None, planned_start: Optional[str] = None,
                             planned_end: Optional[str] = None, risk: str = "moderate",
                             description: Optional[str] = None, requested_by: Optional[str] = None,
                             assignment_group: str = "IAM Provisioning",
                             affected_entitlement_ids: Optional[List[str]] = None) -> dict:
        """Request a CAB execution window of at most 24 hours inside August-September 2026.

        The window covers the provisioning operation, not the resulting access lifetime.

        Args:
            short_description: Required summary.
            change_type: normal, standard or emergency.
            planned_start: ISO-8601 UTC planned start inside the envelope.
            planned_end: ISO-8601 UTC planned end inside the envelope.
            risk: low, moderate, high or critical.
            description: Detailed description.
            requested_by: FK to the requesting account.
            assignment_group: Owning group.
            affected_entitlement_ids: Entitlements this window authorises.

        Returns:
            The created change window, or a Graph-style error envelope.
        """
        if not short_description or not str(short_description).strip():
            return _error(
                "ValidationException",
                "short_description is required.",
                [_detail("MissingField", "short_description is required.", "short_description")],
            )
        if change_type not in CHANGE_TYPES:
            return _error(
                "ValidationException",
                "Unsupported change_type.",
                [_detail("invalidFilter", "change_type must be normal, standard or emergency.", "change_type")],
            )
        if not planned_start or not planned_end:
            return _error(
                "ValidationException",
                "The specified change request is missing the planned start and end times.",
                [_detail("MissingPlannedTimes", "planned_start and planned_end are both required.", "planned_start")],
            )
        start_dt = _parse_ts(planned_start)
        end_dt = _parse_ts(planned_end)
        if start_dt is None or end_dt is None:
            return _error(
                "ValidationException",
                "planned_start and planned_end must be ISO-8601 UTC timestamps.",
                [_detail("InvalidTimestamp", "Expected the 2026-08-03T02:00:00Z form.", "planned_start")],
            )
        if not self._in_envelope(start_dt) or not self._in_envelope(end_dt):
            return _error(
                "ValidationException",
                "Change window falls outside the August-September 2026 envelope.",
                [_detail("DateOutOfEnvelope", f"planned times must lie between {ENVELOPE_START} and {ENVELOPE_END}.", "planned_start")],
            )
        if end_dt <= start_dt:
            return _error(
                "ValidationException",
                "planned_end must be after planned_start.",
                [_detail("InvalidRange", "planned_end must be greater than planned_start.", "planned_end")],
            )
        if end_dt - start_dt > MAX_CHANGE_WINDOW_DURATION:
            return _error(
                "ValidationException",
                "Change windows may not exceed 24 hours.",
                [_detail(
                    "DurationExceeded",
                    "Use the change window for the execution period, not the access lifetime.",
                    "planned_end",
                )],
            )
        if start_dt < self._now_dt():
            return _error(
                "ValidationException",
                "planned_start must not be earlier than the current time.",
                [_detail("InvalidRange", "planned_start must be at or after now.", "planned_start")],
            )
        if risk not in RISK_LEVELS:
            return _error(
                "ValidationException",
                "Unsupported risk value.",
                [_detail("invalidFilter", "risk must be low, moderate, high or critical.", "risk")],
            )
        affected = _as_list_of_str(affected_entitlement_ids)
        if affected is None:
            return _error(
                "ValidationException",
                "affected_entitlement_ids must be a list of strings.",
                [_detail("invalidFilter", "affected_entitlement_ids must be a list of entitlement ids.", "affected_entitlement_ids")],
            )
        for entitlement_id in affected:
            if entitlement_id not in self.config.entitlements:
                return _error(
                    "ValidationException",
                    "affected_entitlement_ids references an unknown entitlement.",
                    [_detail("InvalidReference", f"Unknown entitlement {entitlement_id}.", "affected_entitlement_ids")],
                )
        if requested_by is not None and requested_by not in self.config.accounts:
            return _error(
                "ValidationException",
                "requested_by does not resolve to an account.",
                [_detail("InvalidReference", "requested_by must reference an existing account.", "requested_by")],
            )

        conflicts: List[str] = []
        blocking: List[str] = []
        for window in sorted(self.config.change_windows.values(), key=lambda w: w.id):
            if window.change_type not in ("normal", "emergency"):
                continue
            if window.state not in ("scheduled", "implement"):
                continue
            other_start = _parse_ts(window.planned_start)
            other_end = _parse_ts(window.planned_end)
            if other_start is None or other_end is None:
                continue
            if start_dt < other_end and other_start < end_dt:
                conflicts.append(window.id)
                if any(item in window.affected_entitlement_ids for item in affected):
                    blocking.append(window.id)
        if blocking:
            return _error(
                "ConflictException",
                f"Change window overlaps an approved window ({blocking[0]}) for the same affected entitlements.",
                [_detail("WindowOverlap", "Choose planned times that do not overlap an approved window for the same entitlements.", "planned_start")],
            )

        now = self._now()
        sequence = self._next("change")
        window_id = f"chg-{sequence:07d}"
        while window_id in self.config.change_windows:
            sequence = self._next("change")
            window_id = f"chg-{sequence:07d}"
        number = f"CHG{sequence:07d}"

        state = "new"
        approval = "requested"
        approval_dt: Optional[str] = None
        approved_by: Optional[str] = None
        effective_risk = risk
        if change_type == "standard":
            state = "scheduled"
            approval = "approved"
            approval_dt = now
            approved_by = requested_by
        elif change_type == "emergency":
            if effective_risk in ("low", "moderate"):
                effective_risk = "high"

        window = ChangeWindow(
            id=window_id,
            number=number,
            short_description=short_description,
            description=description or "",
            change_type=change_type,
            state=state,
            risk=effective_risk,
            planned_start=planned_start,
            planned_end=planned_end,
            work_start=None,
            work_end=None,
            requested_by=requested_by,
            assignment_group=assignment_group,
            approval=approval,
            approved_by=approved_by,
            approval_dt=approval_dt,
            close_code=None,
            session_ids=[],
            affected_entitlement_ids=affected,
            conflict_ids=conflicts,
        )
        self.config.change_windows[window_id] = window
        self._advance()
        return window.model_dump()

    @tool
    def update_change_window(self, change_window_id: Optional[str] = None,
                             target_state: Optional[str] = None, approval: Optional[str] = None,
                             approved_by: Optional[str] = None, work_start: Optional[str] = None,
                             work_end: Optional[str] = None, close_code: Optional[str] = None,
                             risk: Optional[str] = None) -> dict:
        """Advance the ITIL state machine, record CAB approval, or close a change window.

        Approval and execution scheduling are rejected after planned_end.
        Entering implement also requires CAB approval and current_time at or
        after planned_start. Linked scheduled sessions become inProgress only then.

        Args:
            change_window_id: Window to advance.
            target_state: new, assess, authorize, scheduled, implement, review, closed or canceled.
            approval: approved or rejected.
            approved_by: FK to the approving account.
            work_start: ISO-8601 UTC actual start.
            work_end: ISO-8601 UTC actual end.
            close_code: Required when closing.
            risk: Reassessed risk value.

        Returns:
            The updated change window, or a Graph-style error envelope.
        """
        window = self.config.change_windows.get(change_window_id) if change_window_id else None
        if window is None:
            return _error(
                "ResourceNotFound",
                "Change window not found.",
                [_detail("ResourceNotFound", "No change window matches change_window_id.", "change_window_id")],
            )
        if target_state is not None and target_state not in CHANGE_STATES:
            return _error(
                "ValidationException",
                "Unsupported target_state.",
                [_detail("invalidFilter", "target_state must be a ServiceNow change state.", "target_state")],
            )
        if approval is not None and approval not in ("approved", "rejected"):
            return _error(
                "ValidationException",
                "Unsupported approval value.",
                [_detail("invalidFilter", "approval must be approved or rejected.", "approval")],
            )
        if risk is not None and risk not in RISK_LEVELS:
            return _error(
                "ValidationException",
                "Unsupported risk value.",
                [_detail("invalidFilter", "risk must be low, moderate, high or critical.", "risk")],
            )
        if work_start is not None and _parse_ts(work_start) is None:
            return _error(
                "ValidationException",
                "work_start must be an ISO-8601 UTC timestamp.",
                [_detail("InvalidTimestamp", "Expected the 2026-08-18T02:00:00Z form.", "work_start")],
            )
        if work_end is not None and _parse_ts(work_end) is None:
            return _error(
                "ValidationException",
                "work_end must be an ISO-8601 UTC timestamp.",
                [_detail("InvalidTimestamp", "Expected the 2026-08-18T04:00:00Z form.", "work_end")],
            )

        current = window.state
        sequence = SEQUENCES[window.change_type]
        effective_approval = approval if approval is not None else window.approval
        planned_end_dt = _parse_ts(window.planned_end)
        if (
            planned_end_dt is not None
            and self._now_dt() > planned_end_dt
            and (
                approval == "approved"
                or target_state in {"scheduled", "implement"}
            )
        ):
            return _error(
                "ValidationException",
                "The change window has expired.",
                [_detail(
                    "WindowExpired",
                    "Approval and execution scheduling must occur no later than planned_end.",
                    "planned_end",
                )],
            )

        if target_state is not None and target_state != current:
            if target_state == "canceled":
                if current not in CANCEL_FROM:
                    return _error(
                        "InvalidStateTransition",
                        f"{current} to canceled is not allowed.",
                        [_detail("InvalidStateTransition", "canceled is reachable only from new, assess, authorize or scheduled.", "state")],
                    )
                if self._window_has_inprogress_session(window):
                    return _error(
                        "ConflictException",
                        f"Change window {window.number} has a linked session inProgress and cannot be canceled.",
                        [_detail("SessionInProgress", "Wait for the linked session to finish before canceling.", "state")],
                    )
            else:
                if current not in sequence or target_state not in sequence:
                    return _error(
                        "InvalidStateTransition",
                        f"{current} to {target_state} is not allowed.",
                        [_detail("InvalidStateTransition", f"{window.change_type} changes may not move from {current} to {target_state}.", "state")],
                    )
                index = sequence.index(current)
                allowed_next = sequence[index + 1] if index + 1 < len(sequence) else None
                if target_state != allowed_next:
                    return _error(
                        "InvalidStateTransition",
                        f"{current} to {target_state} is not allowed.",
                        [_detail("InvalidStateTransition", f"{current} to {target_state} requires target_state {allowed_next}.", "state")],
                    )
                if target_state == "implement":
                    if effective_approval != "approved":
                        return _error(
                            "ValidationException",
                            "Change window must be approved before implementation.",
                            [_detail("ApprovalRequired", "approval must be approved before entering implement.", "approval")],
                        )
                    planned_start_dt = _parse_ts(window.planned_start)
                    if planned_start_dt is not None and self._now_dt() < planned_start_dt:
                        return _error(
                            "ValidationException",
                            "The change window planned start has not been reached.",
                            [_detail("WindowNotStarted", "now must be at or after planned_start to enter implement.", "planned_start")],
                        )
                if target_state == "closed":
                    if not close_code and not window.close_code:
                        return _error(
                            "ValidationException",
                            "close_code is required to close a change window.",
                            [_detail("MissingCloseCode", "close_code is required when target_state is closed.", "close_code")],
                        )

        if approval is not None:
            window.approval = approval
            window.approval_dt = self._now()
            if approval == "approved":
                window.approved_by = approved_by if approved_by is not None else window.approved_by
            else:
                window.approved_by = approved_by
        if risk is not None:
            window.risk = risk
        if close_code is not None:
            window.close_code = close_code

        if target_state is not None and target_state != current:
            if target_state == "implement":
                window.work_start = work_start if work_start is not None else self._now()
            if current == "implement" and target_state != "implement":
                window.work_end = work_end if work_end is not None else self._now()
            window.state = target_state
            self._sync_sessions_for_window(window)
        else:
            if work_start is not None:
                window.work_start = work_start
            if work_end is not None:
                window.work_end = work_end
            self._refresh_window_sessions(window)

        self._advance()
        return window.model_dump()

    @tool
    def create_provisioning_session(self, display_name: Optional[str] = None,
                                    session_type: Optional[str] = None,
                                    change_window_id: Optional[str] = None,
                                    scheduled_start: Optional[str] = None,
                                    scheduled_end: Optional[str] = None,
                                    connector: str = "scim",
                                    scope_department: Optional[str] = None,
                                    scope_account_ids: Optional[List[str]] = None,
                                    planned_assignments: Optional[List[Dict[str, str]]] = None) -> dict:
        """Schedule a dated provisioning batch with a fixed approved plan inside an open window.

        Args:
            display_name: Unique session name.
            session_type: onboarding, role_change, offboarding or bulk_sync.
            change_window_id: FK to the gating window.
            scheduled_start: ISO-8601 UTC start inside the window.
            scheduled_end: ISO-8601 UTC end inside the window.
            connector: scim or hr_import.
            scope_department: Department scoping the session.
            scope_account_ids: Explicit account scope, max 200.
            planned_assignments: Plan entries with account_id, resource_kind, resource_id, action,
                planned_start, planned_end and justification.

        Returns:
            The created provisioning session, or a Graph-style error envelope.
        """
        if not display_name or not str(display_name).strip():
            return _error(
                "ValidationException",
                "display_name is required.",
                [_detail("MissingField", "display_name is required.", "display_name")],
            )
        if session_type not in SESSION_TYPES:
            return _error(
                "ValidationException",
                "Unsupported session_type.",
                [_detail("invalidFilter", "session_type must be onboarding, role_change, offboarding or bulk_sync.", "session_type")],
            )
        if connector not in CONNECTORS:
            return _error(
                "ValidationException",
                "Unsupported connector.",
                [_detail("invalidFilter", "connector must be scim or hr_import.", "connector")],
            )
        window = self.config.change_windows.get(change_window_id) if change_window_id else None
        if window is None:
            return _error(
                "ResourceNotFound",
                "Change window not found.",
                [_detail("ResourceNotFound", "No change window matches change_window_id.", "change_window_id")],
            )
        if not scheduled_start or not scheduled_end:
            return _error(
                "ValidationException",
                "scheduled_start and scheduled_end are both required.",
                [_detail("MissingField", "scheduled_start and scheduled_end are both required.", "scheduled_start")],
            )
        start_dt = _parse_ts(scheduled_start)
        end_dt = _parse_ts(scheduled_end)
        if start_dt is None or end_dt is None:
            return _error(
                "ValidationException",
                "scheduled_start and scheduled_end must be ISO-8601 UTC timestamps.",
                [_detail("InvalidTimestamp", "Expected the 2026-08-18T02:00:00Z form.", "scheduled_start")],
            )
        if not self._in_envelope(start_dt) or not self._in_envelope(end_dt):
            return _error(
                "ValidationException",
                "Provisioning session falls outside the August-September 2026 envelope.",
                [_detail("DateOutOfEnvelope", f"scheduled times must lie between {ENVELOPE_START} and {ENVELOPE_END}.", "scheduled_start")],
            )
        if end_dt <= start_dt:
            return _error(
                "ValidationException",
                "scheduled_end must be after scheduled_start.",
                [_detail("InvalidRange", "scheduled_end must be greater than scheduled_start.", "scheduled_end")],
            )
        window_start = _parse_ts(window.planned_start)
        window_end = _parse_ts(window.planned_end)
        if (window_start is None or window_end is None
                or start_dt < window_start or end_dt > window_end):
            return _error(
                "ValidationException",
                f"Provisioning session must lie inside the change window {window.number} planned times.",
                [_detail("DateOutOfEnvelope", "scheduled_start and scheduled_end must sit inside the linked window.", "scheduled_start")],
            )
        if window.change_type in ("normal", "emergency"):
            allowed_states = ("authorize", "scheduled", "implement")
        else:
            allowed_states = tuple(s for s in CHANGE_STATES if s not in ("canceled", "closed"))
        if window.state not in allowed_states:
            return _error(
                "ValidationException",
                f"Change window {window.number} is not open for scheduling.",
                [_detail("WindowNotOpen", "The linked window must be authorize, scheduled or implement before a session can be created.", "change_window_id")],
            )
        for existing in self.config.provisioning_sessions.values():
            if existing.display_name.lower() == display_name.lower():
                return _error(
                    "ConflictException",
                    "display_name already exists.",
                    [_detail("UniquenessViolation", "Session display_name must be unique.", "display_name")],
                )
        scope_ids = _as_list_of_str(scope_account_ids)
        if scope_ids is None:
            return _error(
                "ValidationException",
                "scope_account_ids must be a list of account ids.",
                [_detail("invalidFilter", "scope_account_ids must be a list of strings.", "scope_account_ids")],
            )
        if len(scope_ids) > 200:
            return _error(
                "ValidationException",
                "scope_account_ids may not exceed 200 entries.",
                [_detail("InvalidValue", "scope_account_ids max length is 200.", "scope_account_ids")],
            )
        for account_id in scope_ids:
            if account_id not in self.config.accounts:
                return _error(
                    "ValidationException",
                    "scope_account_ids references an unknown account.",
                    [_detail("InvalidReference", f"Unknown account {account_id}.", "scope_account_ids")],
                )

        built_plan: List[PlannedAssignment] = []
        if planned_assignments is not None:
            if not isinstance(planned_assignments, list):
                return _error(
                    "ValidationException",
                    "planned_assignments must be a list of plan entries.",
                    [_detail("InvalidValue", "planned_assignments must be a list.", "planned_assignments")],
                )
            required_fields = ("account_id", "resource_kind", "resource_id", "action", "planned_start", "planned_end")
            for raw in planned_assignments:
                if not isinstance(raw, dict):
                    return _error(
                        "ValidationException",
                        "Each planned assignment must be an object.",
                        [_detail("InvalidValue", "planned assignments must be JSON objects.", "planned_assignments")],
                    )
                for field in required_fields:
                    if not raw.get(field):
                        return _error(
                            "ValidationException",
                            f"planned assignment is missing {field}.",
                            [_detail("MissingField", f"{field} is required for each planned assignment.", field)],
                        )
                entry_account = raw["account_id"]
                if entry_account not in self.config.accounts:
                    return _error(
                        "ValidationException",
                        "planned assignment references an unknown account.",
                        [_detail("InvalidReference", f"Unknown account {entry_account}.", "account_id")],
                    )
                kind = raw["resource_kind"]
                resource_id = raw["resource_id"]
                if kind not in ("role", "entitlement"):
                    return _error(
                        "ValidationException",
                        "resource_kind must be role or entitlement.",
                        [_detail("invalidFilter", "resource_kind must be role or entitlement.", "resource_kind")],
                    )
                if raw["action"] not in ASSIGNMENT_ACTIONS:
                    return _error(
                        "ValidationException",
                        "Unsupported planned action.",
                        [_detail("invalidFilter", "action must be a PIM assignment action.", "action")],
                    )
                planned_start_dt = _parse_ts(raw["planned_start"])
                planned_end_dt = _parse_ts(raw["planned_end"])
                if planned_start_dt is None or planned_end_dt is None:
                    return _error(
                        "ValidationException",
                        "planned_start and planned_end must be ISO-8601 UTC timestamps.",
                        [_detail("InvalidTimestamp", "Expected the 2026-08-18T02:00:00Z form.", "planned_start")],
                    )
                if planned_start_dt < start_dt or planned_start_dt > end_dt:
                    return _error(
                        "ValidationException",
                        "planned_start must fall inside the session scheduled window.",
                        [_detail("InvalidRange", "planned_start must lie between scheduled_start and scheduled_end.", "planned_start")],
                    )
                if planned_end_dt <= planned_start_dt:
                    return _error(
                        "ValidationException",
                        "planned_end must be after planned_start.",
                        [_detail("InvalidRange", "planned_end must be greater than planned_start.", "planned_end")],
                    )
                if not self._in_envelope(planned_start_dt):
                    return _error(
                        "ValidationException",
                        "planned_start falls outside the August-September 2026 envelope.",
                        [_detail("DateOutOfEnvelope", f"planned_start must lie between {ENVELOPE_START} and {ENVELOPE_END}.", "planned_start")],
                    )
                if kind == "role":
                    role = self.config.roles.get(resource_id)
                    if role is None:
                        return _error(
                            "ValidationException",
                            "planned assignment references an unknown role.",
                            [_detail("InvalidReference", f"Unknown role {resource_id}.", "resource_id")],
                        )
                    if role.status != "approved":
                        return _error(
                            "ValidationException",
                            f"Role {resource_id} is not approved for assignment.",
                            [_detail("InvalidReference", "Only approved roles may appear in a plan.", "resource_id")],
                        )
                    if planned_end_dt - planned_start_dt > timedelta(days=role.max_assignment_days):
                        return _error(
                            "ValidationException",
                            f"Planned assignment for {resource_id} exceeds max_assignment_days.",
                            [_detail("DurationExceeded", f"Maximum is {role.max_assignment_days} days.", "planned_end")],
                        )
                else:
                    entitlement = self.config.entitlements.get(resource_id)
                    if entitlement is None:
                        return _error(
                            "ValidationException",
                            "planned assignment references an unknown entitlement.",
                            [_detail("InvalidReference", f"Unknown entitlement {resource_id}.", "resource_id")],
                        )
                    if entitlement.status != "enabled":
                        return _error(
                            "ValidationException",
                            f"Entitlement {resource_id} is not enabled.",
                            [_detail("InvalidReference", "Only enabled entitlements may appear in a plan.", "resource_id")],
                        )
                    if planned_end_dt - planned_start_dt > timedelta(days=entitlement.max_duration_days):
                        return _error(
                            "ValidationException",
                            f"Planned assignment for {resource_id} exceeds max_duration_days.",
                            [_detail("DurationExceeded", f"Maximum is {entitlement.max_duration_days} days.", "planned_end")],
                        )
                built_plan.append(
                    PlannedAssignment(
                        account_id=entry_account,
                        resource_kind=kind,
                        resource_id=resource_id,
                        action=raw["action"],
                        planned_start=raw["planned_start"],
                        planned_end=raw["planned_end"],
                        justification=raw.get("justification"),
                    )
                )

        now = self._now()
        session_id = f"ses-{self._next('session'):04d}"
        session = ProvisioningSession(
            id=session_id,
            display_name=display_name,
            session_type=session_type,
            status="scheduled",
            workflow_execution_type="scheduled",
            scheduled_start=scheduled_start,
            scheduled_end=scheduled_end,
            started_at=None,
            completed_at=None,
            last_updated_at=now,
            change_window_id=window.id,
            scope_department=scope_department,
            scope_account_ids=scope_ids,
            connector=connector,
            total_accounts=0,
            successful_accounts=0,
            failed_accounts=0,
            total_operations=len(built_plan),
            failed_operations=0,
            planned_assignments=built_plan,
            errors=[],
        )
        self.config.provisioning_sessions[session_id] = session
        self._refresh_session_counters(session)
        self._refresh_window_sessions(window)
        self._advance()
        return session.model_dump()

    @tool
    def get_provisioning_session(self, session_id: Optional[str] = None,
                                 include_planned_assignments: bool = True,
                                 include_actual_assignments: bool = True) -> dict:
        """Inspect a session, its plan, its live assignments and the computed drift counters.

        Args:
            session_id: Session to read.
            include_planned_assignments: Include the fixed plan.
            include_actual_assignments: Include live assignments linked to the session.

        Returns:
            The session with drift counters, or a Graph-style error envelope.
        """
        session = self.config.provisioning_sessions.get(session_id) if session_id else None
        if session is None:
            return _error(
                "ResourceNotFound",
                "Provisioning session not found.",
                [_detail("ResourceNotFound", "No session matches session_id.", "session_id")],
            )
        payload = session.model_dump()
        actual = []
        for assignment in sorted(self.config.role_assignments.values(), key=lambda a: (a.created_at, a.id)):
            if assignment.session_id != session.id:
                continue
            actual.append({
                "id": assignment.id,
                "account_id": assignment.account_id,
                "resource_kind": assignment.resource_kind,
                "role_id": assignment.role_id,
                "entitlement_id": assignment.entitlement_id,
                "status": assignment.status,
                "is_planned": assignment.is_planned,
            })

        planned_keys = {
            (entry.account_id, entry.resource_kind, entry.resource_id)
            for entry in session.planned_assignments
            if entry.action == "adminAssign"
        }
        actual_keys = {
            (
                assignment.account_id,
                assignment.resource_kind,
                assignment.role_id if assignment.resource_kind == "role" else assignment.entitlement_id,
            )
            for assignment in self.config.role_assignments.values()
            if assignment.session_id == session.id
            and assignment.status in ("granted", "pendingApproval")
            and assignment.action == "adminAssign"
        }
        missing = len([key for key in planned_keys if key not in actual_keys])
        excess = len([key for key in actual_keys if key not in planned_keys])

        if not include_planned_assignments:
            payload.pop("planned_assignments", None)
        if include_actual_assignments:
            payload["actual_assignments"] = actual
        payload["drift"] = {"missing_access": missing, "excess_access": excess}
        return payload

    @tool
    def list_provisioning_sessions(self, status: Optional[List[str]] = None,
                                   session_type: Optional[str] = None, from_: Optional[str] = None,
                                   to: Optional[str] = None, change_window_id: Optional[str] = None,
                                   top: int = 25, after: Optional[str] = None) -> dict:
        """Find provisioning sessions covering a date range or belonging to a window.

        Args:
            status: One or more session statuses.
            session_type: onboarding, role_change, offboarding or bulk_sync.
            from_: Inclusive lower bound on scheduled_start.
            to: Inclusive upper bound on scheduled_start.
            change_window_id: Restrict to one window.
            top: Page size.
            after: Opaque cursor from the previous page.

        Returns:
            Dictionary with a value list of session summaries and @odata.nextLink.
        """
        statuses = _as_list_of_str(status)
        if statuses is None:
            return _error(
                "ValidationException",
                "status must be a list of session statuses.",
                [_detail("invalidFilter", "status must be a list of strings.", "status")],
            )
        for value in statuses:
            if value not in SESSION_STATUSES:
                return _error(
                    "ValidationException",
                    "Unsupported status filter.",
                    [_detail("invalidFilter", "status must be a session status value.", "status")],
                )
        if session_type is not None and session_type not in SESSION_TYPES:
            return _error(
                "ValidationException",
                "Unsupported session_type.",
                [_detail("invalidFilter", "session_type must be onboarding, role_change, offboarding or bulk_sync.", "session_type")],
            )
        lower = _parse_ts(from_) if from_ is not None else None
        upper = _parse_ts(to) if to is not None else None
        if from_ is not None and lower is None:
            return _error(
                "ValidationException",
                "from must be an ISO-8601 UTC timestamp.",
                [_detail("InvalidTimestamp", "Expected the 2026-08-01T00:00:00Z form.", "from")],
            )
        if to is not None and upper is None:
            return _error(
                "ValidationException",
                "to must be an ISO-8601 UTC timestamp.",
                [_detail("InvalidTimestamp", "Expected the 2026-09-30T23:59:59Z form.", "to")],
            )
        if lower is not None and upper is not None and lower > upper:
            return _error(
                "ValidationException",
                "from must not be after to.",
                [_detail("InvalidRange", "from must be less than or equal to to.", "from")],
            )

        rows = []
        for session in sorted(self.config.provisioning_sessions.values(), key=lambda s: (s.scheduled_start, s.id)):
            if statuses and session.status not in statuses:
                continue
            if session_type is not None and session.session_type != session_type:
                continue
            if change_window_id is not None and session.change_window_id != change_window_id:
                continue
            start = _parse_ts(session.scheduled_start)
            if lower is not None and (start is None or start < lower):
                continue
            if upper is not None and (start is None or start > upper):
                continue
            rows.append({
                "id": session.id,
                "display_name": session.display_name,
                "session_type": session.session_type,
                "status": session.status,
                "change_window_id": session.change_window_id,
                "scheduled_start": session.scheduled_start,
                "scheduled_end": session.scheduled_end,
                "total_operations": session.total_operations,
                "failed_operations": session.failed_operations,
            })
        return _page(rows, top, after, "https://iam.internal/v1/provisioningSessions")

    # ------------------------------------------------------------------ granting tools

    @tool
    def assign_role(self, account_id: Optional[str] = None, resource_kind: Optional[str] = None,
                    resource_id: Optional[str] = None, justification: Optional[str] = None,
                    start_date_time: Optional[str] = None, end_date_time: Optional[str] = None,
                    session_id: Optional[str] = None, ticket_number: Optional[str] = None,
                    ticket_system: Optional[str] = None, is_validation_only: bool = False,
                    requested_by: Optional[str] = None) -> dict:
        """Grant an approved role or entitlement to an active account.

        Grants for resources whose approval flag is set return pendingApproval.
        Resolve an authorized approver through the resource's catalog owner_ids
        (and, for entitlements, owner_id) before calling decide_role_assignment.

        Args:
            account_id: FK to the recipient account.
            resource_kind: role or entitlement.
            resource_id: FK to role.id or entitlement.id.
            justification: Required with at least 10 characters when privileged or justification-mandated.
            start_date_time: ISO-8601 UTC grant start.
            end_date_time: ISO-8601 UTC grant end.
            session_id: FK to the provisioning session gating the grant.
            ticket_number: Ticket number recorded in ticket_info.
            ticket_system: Ticket system recorded in ticket_info.
            is_validation_only: When true, return the verdict without persisting.
            requested_by: FK to the requesting account.

        Returns:
            The created (or validated) grant record, or a Graph-style error envelope.
        """
        account = self.config.accounts.get(account_id) if account_id else None
        if account is None:
            return _error(
                "ResourceNotFound",
                "Account not found.",
                [_detail("ResourceNotFound", "No account matches account_id.", "account_id")],
            )
        if resource_kind not in ("role", "entitlement"):
            return _error(
                "ValidationException",
                "resource_kind must be role or entitlement.",
                [_detail("invalidFilter", "resource_kind must be role or entitlement.", "resource_kind")],
            )
        role = self.config.roles.get(resource_id) if resource_kind == "role" else None
        entitlement = self.config.entitlements.get(resource_id) if resource_kind == "entitlement" else None
        if role is None and entitlement is None:
            return _error(
                "ResourceNotFound",
                "Resource not found.",
                [_detail("ResourceNotFound", "No role or entitlement matches resource_id.", "resource_id")],
            )
        if requested_by is not None and requested_by not in self.config.accounts:
            return _error(
                "ValidationException",
                "requested_by does not resolve to an account.",
                [_detail(
                    "InvalidReference",
                    "requested_by must reference an existing account.",
                    "requested_by",
                )],
            )
        if not start_date_time or not end_date_time:
            return _error(
                "ValidationException",
                "start_date_time and end_date_time are required on adminAssign.",
                [_detail("MissingField", "start_date_time and end_date_time are required.", "start_date_time")],
            )
        start_dt = _parse_ts(start_date_time)
        end_dt = _parse_ts(end_date_time)
        if start_dt is None or end_dt is None:
            return _error(
                "ValidationException",
                "start_date_time and end_date_time must be ISO-8601 UTC timestamps.",
                [_detail("InvalidTimestamp", "Expected the 2026-08-18T02:00:00Z form.", "start_date_time")],
            )
        if end_dt <= start_dt:
            return _error(
                "ValidationException",
                "end_date_time must be after start_date_time.",
                [_detail("InvalidRange", "end_date_time must be greater than start_date_time.", "end_date_time")],
            )
        if account.status != "active":
            return _error(
                "ValidationException",
                f"Account {account.id} is in state {account.status} and cannot receive access.",
                [_detail("AccountNotActive", "Grants require an active account.", "account_id")],
            )
        if role is not None and role.status != "approved":
            return _error(
                "ValidationException",
                f"Role {role.id} is not approved for assignment.",
                [_detail("ResourceNotApproved", "Only approved roles may be granted.", "resource_id")],
            )
        if entitlement is not None and entitlement.status != "enabled":
            return _error(
                "ValidationException",
                f"Entitlement {entitlement.id} is not enabled.",
                [_detail("ResourceNotApproved", "Only enabled entitlements may be granted.", "resource_id")],
            )
        requires_justification = bool(
            (role is not None and role.is_privileged)
            or (entitlement is not None and entitlement.requires_justification)
        )
        if requires_justification and (not justification or len(str(justification).strip()) < 10):
            return _error(
                "ValidationException",
                "justification of at least 10 characters is required for this resource.",
                [_detail("JustificationRequired", "Provide a business justification of at least 10 characters.", "justification")],
            )
        max_days = role.max_assignment_days if role is not None else entitlement.max_duration_days
        if end_dt - start_dt > timedelta(days=max_days):
            return _error(
                "ValidationException",
                f"Grant duration exceeds the {max_days} day maximum.",
                [_detail("DurationExceeded", f"Maximum grant length is {max_days} days.", "end_date_time")],
            )

        session: Optional[ProvisioningSession] = None
        if session_id is not None:
            session = self.config.provisioning_sessions.get(session_id)
            if session is None:
                return _error(
                    "ResourceNotFound",
                    "Provisioning session not found.",
                    [_detail("ResourceNotFound", "No session matches session_id.", "session_id")],
                )
            window = self.config.change_windows.get(session.change_window_id)
            if window is None or window.state not in ("scheduled", "implement"):
                state_name = window.state if window is not None else "unknown"
                number = window.number if window is not None else session.change_window_id
                return _error(
                    "ChangeWindowNotOpen",
                    f"Change window {number} is in state '{state_name}'; assignments may only be granted while it is 'scheduled' or 'implement'.",
                    [_detail("InvalidStateTransition", "The linked change window must be scheduled or implement.", "change_window_id")],
                )
            window_start = _parse_ts(window.planned_start)
            window_end = _parse_ts(window.planned_end)
            if window_start is None or window_end is None or start_dt < window_start or start_dt > window_end:
                return _error(
                    "ChangeWindowNotOpen",
                    f"start_date_time must fall inside the planned window {window.number}.",
                    [_detail("OutsideWindowSchedule", "start_date_time must lie between planned_start and planned_end.", "start_date_time")],
                )

        incompatible_source = None
        if entitlement is not None:
            for other_id in sorted(self.config.entitlements):
                other = self.config.entitlements[other_id]
                conflicts_with_target = (
                    other_id in entitlement.incompatible_with
                    or resource_id in other.incompatible_with
                )
                if not conflicts_with_target:
                    continue
                if self._live_assignments_for(account.id, "entitlement", other_id):
                    incompatible_source = other_id
                    break
        if incompatible_source is not None:
            return _error(
                "ConflictException",
                f"Separation of duties conflict: account {account.id} already holds entitlement '{incompatible_source}', which is incompatible with '{resource_id}'.",
                [_detail("SeparationOfDuties", f"incompatibleWith: {incompatible_source}", resource_id)],
            )

        for existing in sorted(self.config.role_assignments.values(), key=lambda a: (a.created_at, a.id)):
            if existing.account_id != account.id or existing.resource_kind != resource_kind:
                continue
            target = existing.role_id if resource_kind == "role" else existing.entitlement_id
            if target == resource_id and existing.status in ("granted", "pendingApproval") and existing.action == "adminAssign":
                return _error(
                    "ConflictException",
                    f"Account {account.id} already holds a live grant to {resource_id}.",
                    [_detail("ConflictException", "Duplicate live grants are not permitted.", "resource_id")],
                )

        is_planned = self._is_planned_grant(session, account.id, resource_kind, resource_id)
        requires_approval = bool(
            (role is not None and role.requires_approval)
            or (entitlement is not None and entitlement.approval_required)
        )

        if is_validation_only:
            return {
                "@odata.type": "#microsoft.graph.unifiedRoleAssignmentScheduleRequest",
                "is_validation_only": True,
                "validationResult": "allowed",
                "account_id": account.id,
                "resource_kind": resource_kind,
                "resource_id": resource_id,
                "would_require_approval": requires_approval,
                "is_planned": is_planned,
            }

        now = self._now()
        assignment_id = f"ras-{self._next('assignment'):05d}"
        status = "pendingApproval" if requires_approval else "granted"
        assignment = RoleAssignment(
            id=assignment_id,
            account_id=account.id,
            resource_kind=resource_kind,
            role_id=resource_id if resource_kind == "role" else None,
            entitlement_id=resource_id if resource_kind == "entitlement" else None,
            action="adminAssign",
            status=status,
            assignment_state="active" if status == "granted" else None,
            provisioning_status="SUCCEEDED",
            failure_reason=None,
            request_id=f"req-{self._next('request'):06d}",
            justification=justification,
            ticket_info=TicketInfo(ticket_number=ticket_number, ticket_system=ticket_system),
            directory_scope_id=role.scope_id if role is not None else "/",
            app_scope_id=None,
            principal_type="USER",
            is_validation_only=False,
            start_date_time=start_date_time,
            end_date_time=end_date_time,
            requested_by=requested_by,
            approved_by=None,
            approval_id=f"apr-{self._next('approval'):04d}" if requires_approval else None,
            session_id=session.id if session is not None else None,
            change_window_id=session.change_window_id if session is not None else None,
            is_planned=is_planned,
            created_at=now,
            completed_at=now if status == "granted" else None,
        )
        self.config.role_assignments[assignment_id] = assignment
        if session is not None:
            self._refresh_session_counters(session)
        self._advance()
        return assignment.model_dump()

    @tool
    def decide_role_assignment(self, assignment_id: Optional[str] = None, decision: Optional[str] = None,
                               justification: Optional[str] = None, approver_id: Optional[str] = None) -> dict:
        """Approve or deny a grant that is waiting in pendingApproval.

        Args:
            assignment_id: Assignment to decide.
            decision: approve or deny.
            justification: Decision rationale; does not replace the grant's business justification.
            approver_id: Required FK to an owner account authorized by the resource or its catalog.

        Returns:
            The decided assignment, or a Graph-style error envelope.
        """
        assignment = self.config.role_assignments.get(assignment_id) if assignment_id else None
        if assignment is None:
            return _error(
                "ResourceNotFound",
                "Role assignment not found.",
                [_detail("ResourceNotFound", "No assignment matches assignment_id.", "assignment_id")],
            )
        if decision not in ("approve", "deny"):
            return _error(
                "ValidationException",
                "decision must be approve or deny.",
                [_detail("invalidFilter", "decision must be approve or deny.", "decision")],
            )
        if assignment.status != "pendingApproval":
            return _error(
                "ConflictException",
                f"Assignment {assignment.id} is already {assignment.status} and cannot be re-decided.",
                [_detail("AlreadyDecided", "Only pendingApproval assignments can be decided.", "status")],
            )
        if approver_id is None:
            return _error(
                "ValidationException",
                "approver_id is required.",
                [_detail("MissingField", "Resolve an owner from the resource or catalog.", "approver_id")],
            )
        if approver_id not in self.config.accounts:
            return _error(
                "ValidationException",
                "approver_id does not resolve to an account.",
                [_detail("InvalidReference", "approver_id must reference an existing account.", "approver_id")],
            )
        authorized_approvers = self._authorized_assignment_approvers(assignment)
        if approver_id not in authorized_approvers:
            return _error(
                "AuthorizationDenied",
                "The account is not authorized to decide this assignment.",
                [_detail(
                    "OwnerRequired",
                    "approver_id must be an owner of the resource or its catalog.",
                    "approver_id",
                )],
            )

        now = self._now()
        if decision == "approve":
            assignment.status = "granted"
            assignment.assignment_state = "active"
            assignment.approved_by = approver_id
            assignment.completed_at = now
            assignment.provisioning_status = "SUCCEEDED"
            assignment.failure_reason = None
        else:
            assignment.status = "denied"
            assignment.assignment_state = None
            assignment.approved_by = approver_id
            assignment.completed_at = now
            assignment.provisioning_status = "FAILED"
            assignment.failure_reason = justification or "Denied by the approver."
        if assignment.session_id:
            session = self.config.provisioning_sessions.get(assignment.session_id)
            if session is not None:
                self._refresh_session_counters(session)
        self._advance()
        return assignment.model_dump()

    @tool
    def revoke_role_assignment(self, assignment_id: Optional[str] = None,
                               session_id: Optional[str] = None,
                               justification: Optional[str] = None,
                               requested_by: Optional[str] = None) -> dict:
        """Remove access by revoking a grant.

        Args:
            assignment_id: Assignment to revoke.
            session_id: Provisioning session whose approved plan contains this removal.
            justification: Revocation rationale.
            requested_by: FK to the requesting account.

        Returns:
            The revoked assignment, or a Graph-style error envelope.
        """
        assignment = self.config.role_assignments.get(assignment_id) if assignment_id else None
        if assignment is None:
            return _error(
                "ResourceNotFound",
                "Role assignment not found.",
                [_detail("ResourceNotFound", "No assignment matches assignment_id.", "assignment_id")],
            )
        if assignment.status not in ("granted", "pendingApproval"):
            return _error(
                "ValidationException",
                f"Assignment is already {assignment.status}.",
                [_detail("InvalidState", "Only granted or pendingApproval assignments can be revoked.", "status")],
            )
        if requested_by is not None and requested_by not in self.config.accounts:
            return _error(
                "ValidationException",
                "requested_by does not resolve to an account.",
                [_detail("InvalidReference", "requested_by must reference an existing account.", "requested_by")],
            )

        session: Optional[ProvisioningSession] = None
        if session_id is not None:
            session = self.config.provisioning_sessions.get(session_id)
            if session is None:
                return _error(
                    "ResourceNotFound",
                    "Provisioning session not found.",
                    [_detail("ResourceNotFound", "No session matches session_id.", "session_id")],
                )
            window = self.config.change_windows.get(session.change_window_id)
            if window is None or window.state not in ("scheduled", "implement"):
                return _error(
                    "ChangeWindowNotOpen",
                    "The linked change window is not open for removals.",
                    [_detail(
                        "InvalidStateTransition",
                        "The linked change window must be scheduled or implement.",
                        "change_window_id",
                    )],
                )
            now = self._now_dt()
            session_start = _parse_ts(session.scheduled_start)
            session_end = _parse_ts(session.scheduled_end)
            if session_start is None or session_end is None or not session_start <= now <= session_end:
                return _error(
                    "ProvisioningSessionNotOpen",
                    "The provisioning session is not currently executable.",
                    [_detail(
                        "OutsideSessionSchedule",
                        "Current time must lie between scheduled_start and scheduled_end.",
                        "session_id",
                    )],
                )
            if not self._is_planned_removal(session, assignment):
                return _error(
                    "ValidationException",
                    "The assignment removal is absent from the session's approved plan.",
                    [_detail(
                        "NotInApprovedPlan",
                        "A matching adminRemove entry is required.",
                        "session_id",
                    )],
                )

        previous_session_id = assignment.session_id
        assignment.action = "adminRemove"
        assignment.status = "revoked"
        assignment.assignment_state = None
        assignment.completed_at = self._now()
        assignment.provisioning_status = "SUCCEEDED"
        if justification:
            assignment.justification = justification
        if requested_by:
            assignment.requested_by = requested_by
        if session is not None:
            assignment.session_id = session.id
            assignment.change_window_id = session.change_window_id
            assignment.is_planned = True
        if previous_session_id and previous_session_id != assignment.session_id:
            previous_session = self.config.provisioning_sessions.get(previous_session_id)
            if previous_session is not None:
                self._refresh_session_counters(previous_session)
        if assignment.session_id:
            linked_session = self.config.provisioning_sessions.get(assignment.session_id)
            if linked_session is not None:
                self._refresh_session_counters(linked_session)
        self._advance()
        return assignment.model_dump()

    @tool
    def list_role_assignments(self, account_id: Optional[str] = None, role_id: Optional[str] = None,
                              entitlement_id: Optional[str] = None, status: Optional[str] = None,
                              session_id: Optional[str] = None, change_window_id: Optional[str] = None,
                              is_planned: Optional[bool] = None, active_on: Optional[str] = None,
                              top: int = 25, after: Optional[str] = None) -> dict:
        """Verify the effect of grants; the only place provisioning_status and failure_reason are exposed.

        Args:
            account_id: Restrict to one account.
            role_id: Restrict to one role.
            entitlement_id: Restrict to one entitlement.
            status: pendingApproval, granted, denied, revoked, expired, canceled or failed.
            session_id: Restrict to one provisioning session.
            change_window_id: Restrict to one change window.
            is_planned: Restrict to plan-matched or out-of-plan grants.
            active_on: Return grants whose interval contains this instant.
            top: Page size.
            after: Opaque cursor from the previous page.

        Returns:
            Dictionary with a value list of assignment records and @odata.nextLink.
        """
        if status is not None and status not in ASSIGNMENT_STATUSES:
            return _error(
                "ValidationException",
                "Unsupported status filter.",
                [_detail("invalidFilter", "status must be a role assignment status.", "status")],
            )
        active_dt: Optional[datetime] = None
        if active_on is not None:
            active_dt = _parse_ts(active_on)
            if active_dt is None:
                return _error(
                    "ValidationException",
                    "active_on must be an ISO-8601 UTC timestamp.",
                    [_detail("InvalidTimestamp", "Expected the 2026-08-18T02:00:00Z form.", "active_on")],
                )

        self._expire_assignments()

        rows = []
        for assignment in sorted(self.config.role_assignments.values(), key=lambda a: (a.created_at, a.id)):
            if account_id is not None and assignment.account_id != account_id:
                continue
            if role_id is not None and assignment.role_id != role_id:
                continue
            if entitlement_id is not None and assignment.entitlement_id != entitlement_id:
                continue
            if status is not None and assignment.status != status:
                continue
            if session_id is not None and assignment.session_id != session_id:
                continue
            if change_window_id is not None and assignment.change_window_id != change_window_id:
                continue
            if is_planned is not None and assignment.is_planned != is_planned:
                continue
            if active_dt is not None:
                if assignment.status != "granted":
                    continue
                start = _parse_ts(assignment.start_date_time)
                end = _parse_ts(assignment.end_date_time)
                if start is None or end is None or not (start <= active_dt <= end):
                    continue
            rows.append(assignment.model_dump())
        return _page(rows, top, after, "https://iam.internal/v1/roleAssignments")

    # ------------------------------------------------------------------ verification tools

    @tool
    def get_verification_readiness(
        self,
        session_id: Optional[str] = None,
        at_time: Optional[str] = None,
    ) -> dict:
        """Check when a provisioning session can be access-verified.

        Args:
            session_id: Session to inspect, required.
            at_time: Optional ISO-8601 time to evaluate instead of current_time.

        Returns:
            A pure readiness result with the workflow blocker and earliest reachable time.
        """
        if not session_id:
            return _error(
                "ValidationException",
                "session_id is required.",
                [_detail("MissingField", "Provide a provisioning session id.", "session_id")],
            )
        if at_time is not None and _parse_ts(at_time) is None:
            return _error(
                "ValidationException",
                "at_time must be an ISO-8601 timestamp.",
                [_detail("InvalidTimestamp", "Provide a valid at_time.", "at_time")],
            )
        return verification_readiness(
            self.config.model_dump(mode="json"),
            session_id,
            at_time,
        )

    @tool
    def run_access_verification(self, session_id: Optional[str] = None,
                                scope: Optional[Dict[str, Union[str, List[str]]]] = None,
                                reviewers: Optional[List[Dict[str, Optional[str]]]] = None,
                                end_date_time: Optional[str] = None) -> dict:
        """Reconcile a session's live assignments against its approved plan.

        The session must already be inProgress, completed, or completedWithErrors.
        A future scheduled session is not verifiable until its linked window enters
        implement at or after planned_start.

        Args:
            session_id: Session to reconcile, required.
            scope: Object with account_ids, department, entitlement_ids and role_ids.
            reviewers: Reviewer scopes with id, user_id and query; at least one required.
            end_date_time: ISO-8601 UTC review end, defaulting to the session scheduled_end.

        Returns:
            The completed verification with its findings, or a Graph-style error envelope.
        """
        session = self.config.provisioning_sessions.get(session_id) if session_id else None
        if session is None:
            return _error(
                "ResourceNotFound",
                "Provisioning session not found.",
                [_detail("ResourceNotFound", "No session matches session_id.", "session_id")],
            )
        parsed_scope, scope_error = _parse_scope_param(scope)
        if scope_error is not None:
            return scope_error
        if not reviewers:
            return _error(
                "ValidationException",
                "At least one reviewer is required.",
                [_detail("MissingField", "reviewers must contain at least one reviewer scope.", "reviewers")],
            )
        if not isinstance(reviewers, list):
            return _error(
                "ValidationException",
                "reviewers must be a list of reviewer scopes.",
                [_detail("InvalidValue", "reviewers must be a list.", "reviewers")],
            )
        reviewer_scopes: List[ReviewerScope] = []
        for raw in reviewers:
            if not isinstance(raw, dict):
                return _error(
                    "ValidationException",
                    "Each reviewer must be an object.",
                    [_detail("InvalidValue", "reviewers must be JSON objects.", "reviewers")],
                )
            user_id = raw.get("user_id")
            if user_id is not None and not isinstance(user_id, str):
                return _error(
                    "ValidationException",
                    "reviewer user_id must be a string.",
                    [_detail("InvalidValue", "reviewer user_id must be a string.", "user_id")],
                )
            query = raw.get("query")
            if query is not None and not isinstance(query, str):
                return _error(
                    "ValidationException",
                    "reviewer query must be a string.",
                    [_detail("InvalidValue", "reviewer query must be a string.", "query")],
                )
            reviewer_id = raw.get("id")
            if reviewer_id is not None and not isinstance(reviewer_id, str):
                return _error(
                    "ValidationException",
                    "reviewer id must be a string.",
                    [_detail("InvalidValue", "reviewer id must be a string.", "id")],
                )
            reviewer_scopes.append(ReviewerScope(id=reviewer_id, user_id=user_id, query=query))
        if not reviewer_scopes:
            return _error(
                "ValidationException",
                "At least one reviewer is required.",
                [_detail("MissingField", "reviewers must contain at least one reviewer scope.", "reviewers")],
            )
        review_end = end_date_time if end_date_time is not None else session.scheduled_end
        if _parse_ts(review_end) is None:
            return _error(
                "ValidationException",
                "end_date_time must be an ISO-8601 UTC timestamp.",
                [_detail("InvalidTimestamp", "Expected the 2026-08-31T23:59:59Z form.", "end_date_time")],
            )
        readiness = verification_readiness(
            self.config.model_dump(mode="json"),
            session.id,
        )
        if not readiness["ok"]:
            return _error(
                "SessionNotVerifiable",
                f"Session {session.id} is in state {session.status} and cannot be verified.",
                [_detail(
                    "InvalidState",
                    "Verification requires status inProgress, completed or completedWithErrors. "
                    f"Readiness: {readiness['reason']}"
                    + (
                        f"; earliest reachable at {readiness['earliest_reachable_at']}."
                        if readiness.get("earliest_reachable_at") else "."
                    ),
                    "status",
                )],
            )
        for verification in sorted(self.config.access_verifications.values(), key=lambda v: v.id):
            if verification.session_id == session.id and verification.status == "inProgress":
                return _error(
                    "VerificationAlreadyRunning",
                    f"Access verification {verification.id} is already inProgress for session {session.id}.",
                    [_detail("VerificationAlreadyRunning", "Only one verification per session may be inProgress.", "session_id")],
                )

        findings = self._build_findings(session, parsed_scope)
        now = self._now()
        verification_id = f"av-{self._next('verification'):04d}"
        counts = VarianceCounts()
        for finding in findings:
            finding.verification_id = verification_id
            setattr(counts, finding.variance_type, getattr(counts, finding.variance_type) + 1)
            self.config.verification_findings[finding.id] = finding

        planned_count = len([
            entry for entry in session.planned_assignments if entry.action == "adminAssign"
        ])
        actual_count = len([
            assignment for assignment in self.config.role_assignments.values()
            if assignment.session_id == session.id and assignment.status in ("granted", "expired")
        ])

        verification = AccessVerification(
            id=verification_id,
            session_id=session.id,
            change_window_id=session.change_window_id,
            scope=parsed_scope,
            status="completed",
            start_date_time=session.scheduled_start,
            end_date_time=review_end,
            reviewers=reviewer_scopes,
            planned_count=planned_count,
            actual_count=actual_count,
            findings_count=len(findings),
            variance_counts=counts,
            errors=[],
            created_at=now,
            applied_at=None,
        )
        self.config.access_verifications[verification_id] = verification
        self._advance()
        payload = verification.model_dump()
        payload["findings"] = [finding.model_dump() for finding in findings]
        return payload

    @tool
    def list_access_verifications(self, session_id: Optional[str] = None,
                                  status: Optional[List[str]] = None,
                                  change_window_id: Optional[str] = None,
                                  from_: Optional[str] = None, to: Optional[str] = None,
                                  top: int = 25, after: Optional[str] = None) -> dict:
        """Find access verifications by their public session, window, status or creation time.

        Args:
            session_id: Restrict to one provisioning session.
            status: One or more access verification statuses.
            change_window_id: Restrict to one change window.
            from_: Inclusive lower bound on created_at.
            to: Inclusive upper bound on created_at.
            top: Page size.
            after: Opaque cursor from the previous page.

        Returns:
            Dictionary with verification summaries and @odata.nextLink.
        """
        statuses = _as_list_of_str(status)
        if statuses is None:
            return _error(
                "ValidationException",
                "status must be a list of access verification statuses.",
                [_detail("invalidFilter", "status must be a list of strings.", "status")],
            )
        for value in statuses:
            if value not in VERIFICATION_STATUSES:
                return _error(
                    "ValidationException",
                    "Unsupported access verification status.",
                    [_detail(
                        "invalidFilter",
                        "status must be an access verification status value.",
                        "status",
                    )],
                )
        lower = _parse_ts(from_) if from_ is not None else None
        upper = _parse_ts(to) if to is not None else None
        if from_ is not None and lower is None:
            return _error(
                "ValidationException",
                "from must be an ISO-8601 UTC timestamp.",
                [_detail("InvalidTimestamp", "Provide a valid from timestamp.", "from")],
            )
        if to is not None and upper is None:
            return _error(
                "ValidationException",
                "to must be an ISO-8601 UTC timestamp.",
                [_detail("InvalidTimestamp", "Provide a valid to timestamp.", "to")],
            )
        if lower is not None and upper is not None and lower > upper:
            return _error(
                "ValidationException",
                "from must not be after to.",
                [_detail("InvalidRange", "from must be less than or equal to to.", "from")],
            )

        rows = []
        for verification in sorted(
            self.config.access_verifications.values(),
            key=lambda row: (row.created_at, row.id),
        ):
            if session_id is not None and verification.session_id != session_id:
                continue
            if statuses and verification.status not in statuses:
                continue
            if (
                change_window_id is not None
                and verification.change_window_id != change_window_id
            ):
                continue
            created_at = _parse_ts(verification.created_at)
            if lower is not None and (created_at is None or created_at < lower):
                continue
            if upper is not None and (created_at is None or created_at > upper):
                continue
            session = self.config.provisioning_sessions.get(verification.session_id)
            rows.append({
                "id": verification.id,
                "session_id": verification.session_id,
                "session_display_name": session.display_name if session else None,
                "change_window_id": verification.change_window_id,
                "status": verification.status,
                "start_date_time": verification.start_date_time,
                "end_date_time": verification.end_date_time,
                "findings_count": verification.findings_count,
                "variance_counts": verification.variance_counts.model_dump(),
                "created_at": verification.created_at,
                "applied_at": verification.applied_at,
            })
        return _page(rows, top, after, "https://iam.internal/v1/accessVerifications")

    @tool
    def get_access_verification(self, verification_id: Optional[str] = None,
                                decision: Optional[str] = None, variance_type: Optional[str] = None,
                                principal_id: Optional[str] = None, apply_result: Optional[str] = None,
                                top: int = 25, after: Optional[str] = None) -> dict:
        """Re-read a verification, its variance counts and its filtered findings.

        Args:
            verification_id: Verification to read.
            decision: notReviewed, approve, deny or dontKnow.
            variance_type: in_plan, excess_access, missing_access, expired_assignment or out_of_window.
            principal_id: Restrict to one reviewed principal.
            apply_result: Filter by remediation apply result.
            top: Page size.
            after: Opaque cursor from the previous page.

        Returns:
            The verification with variance_counts and findings, or a Graph-style error envelope.
        """
        verification = self.config.access_verifications.get(verification_id) if verification_id else None
        if verification is None:
            return _error(
                "ResourceNotFound",
                "Access verification not found.",
                [_detail("ResourceNotFound", "No verification matches verification_id.", "verification_id")],
            )
        if decision is not None and decision not in DECISIONS:
            return _error(
                "ValidationException",
                "Unsupported decision filter.",
                [_detail("invalidFilter", "decision must be notReviewed, approve, deny or dontKnow.", "decision")],
            )
        if variance_type is not None and variance_type not in VARIANCE_TYPES:
            return _error(
                "ValidationException",
                "Unsupported variance_type filter.",
                [_detail("invalidFilter", "variance_type must be a known variance.", "variance_type")],
            )
        if apply_result is not None and apply_result not in APPLY_RESULTS:
            return _error(
                "ValidationException",
                "Unsupported apply_result filter.",
                [_detail("invalidFilter", "apply_result must be a known apply result.", "apply_result")],
            )
        rows = []
        for finding in sorted(self.config.verification_findings.values(), key=lambda f: f.id):
            if finding.verification_id != verification.id:
                continue
            if decision is not None and finding.decision != decision:
                continue
            if variance_type is not None and finding.variance_type != variance_type:
                continue
            if principal_id is not None and finding.principal_id != principal_id:
                continue
            if apply_result is not None and finding.apply_result != apply_result:
                continue
            rows.append(finding.model_dump())
        paged = _page(rows, top, after, "https://iam.internal/v1/accessVerifications/findings")
        payload = verification.model_dump()
        payload["findings"] = paged["value"]
        payload["@odata.nextLink"] = paged["@odata.nextLink"]
        return payload

    @tool
    def record_verification_outcome(self, verification_id: Optional[str] = None,
                                    findings: Optional[List[Dict[str, Union[str, bool]]]] = None,
                                    reviewer_id: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Record reviewer decisions for undecided findings and optionally apply remediation.

        Args:
            verification_id: Verification to decide against, required.
            findings: Array of objects with finding_id, decision (approve, deny, dontKnow or
                notReviewed), justification and applied.
            reviewer_id: FK to the reviewing account, required.
            notes: Reviewer note, max 300.

        Returns:
            Per-finding results plus a summary, or a Graph-style error envelope.
        """
        verification = self.config.access_verifications.get(verification_id) if verification_id else None
        if verification is None:
            return _error(
                "ResourceNotFound",
                "Access verification not found.",
                [_detail("ResourceNotFound", "No verification matches verification_id.", "verification_id")],
            )
        if not reviewer_id or not str(reviewer_id).strip():
            return _error(
                "ValidationException",
                "reviewer_id is required.",
                [_detail("MissingField", "reviewer_id is required.", "reviewer_id")],
            )
        if notes is not None and len(str(notes)) > 300:
            return _error(
                "ValidationException",
                "notes must not exceed 300 characters.",
                [_detail("InvalidValue", "notes max length is 300.", "notes")],
            )
        if not findings or not isinstance(findings, list):
            return _error(
                "ValidationException",
                "findings must be a non-empty array.",
                [_detail("MissingField", "findings must contain at least one decision.", "findings")],
            )

        own_findings = [
            finding for finding in sorted(self.config.verification_findings.values(), key=lambda f: f.id)
            if finding.verification_id == verification.id
        ]
        if own_findings and all(finding.decision != "notReviewed" for finding in own_findings):
            return _error(
                "VerificationClosed",
                f"All findings in verification {verification.id} are already decided.",
                [_detail("AlreadyDecided", "A finding can be decided once.", "findings")],
            )

        prepared = []
        seen_finding_ids: List[str] = []
        for raw in findings:
            if not isinstance(raw, dict):
                return _error(
                    "ValidationException",
                    "Each decision must be an object.",
                    [_detail("InvalidValue", "findings entries must be JSON objects.", "findings")],
                )
            finding_id = raw.get("finding_id")
            if not finding_id:
                return _error(
                    "ValidationException",
                    "finding_id is required for each decision.",
                    [_detail("MissingField", "finding_id is required.", "finding_id")],
                )
            target = self.config.verification_findings.get(finding_id)
            if target is None or target.verification_id != verification.id:
                return _error(
                    "ResourceNotFound",
                    "Verification finding not found.",
                    [_detail("ResourceNotFound", f"No finding {finding_id} on verification {verification.id}.", "finding_id")],
                )
            if finding_id in seen_finding_ids or target.decision != "notReviewed":
                return _error(
                    "VerificationClosed",
                    f"Finding {finding_id} is already decided.",
                    [_detail("AlreadyDecided", "A finding can be decided once.", "findings")],
                )
            seen_finding_ids.append(finding_id)
            decision = raw.get("decision")
            if decision not in DECISIONS:
                return _error(
                    "ValidationException",
                    "Unsupported decision value.",
                    [_detail("invalidFilter", "decision must be approve, deny, dontKnow or notReviewed.", "decision")],
                )
            applied_raw = raw.get("applied", True)
            if not isinstance(applied_raw, bool):
                return _error(
                    "ValidationException",
                    "applied must be a boolean.",
                    [_detail("InvalidValue", "applied must be true or false.", "applied")],
                )
            if target.decision != "notReviewed":
                return _error(
                    "VerificationClosed",
                    f"Finding {finding_id} is already decided.",
                    [_detail("AlreadyDecided", "A finding can be decided once.", "findings")],
                )
            justification = raw.get("justification")
            if justification is not None and not isinstance(justification, str):
                return _error(
                    "ValidationException",
                    "justification must be a string.",
                    [_detail("InvalidValue", "justification must be a string.", "justification")],
                )
            prepared.append((target, decision, justification, applied_raw))

        # ---- pre-validate remediation side effects before any write
        for target, decision, justification, applied in prepared:
            if not applied or decision != "approve" or target.variance_type != "missing_access":
                continue
            collision = None
            if target.resource_kind == "entitlement":
                entitlement = self.config.entitlements.get(target.resource_id)
                if entitlement is not None:
                    for other_id in sorted(self.config.entitlements):
                        other = self.config.entitlements[other_id]
                        if other_id in entitlement.incompatible_with or target.resource_id in other.incompatible_with:
                            if self._live_assignments_for(target.principal_id, "entitlement", other_id):
                                collision = other_id
                                break
            if collision is not None:
                return _error(
                    "ConflictException",
                    f"Separation of duties conflict: account {target.principal_id} holds '{collision}' which is incompatible with '{target.resource_id}'.",
                    [_detail("SeparationOfDuties", f"incompatibleWith: {collision}", target.resource_id)],
                )

        now = self._now()
        results = []
        applied_count = 0
        failed_count = 0
        for target, decision, justification, applied in prepared:
            if target.decision != "notReviewed":
                return _error(
                    "VerificationClosed",
                    f"Finding {target.id} is already decided.",
                    [_detail("AlreadyDecided", "A finding can be decided once.", "findings")],
                )
            if decision == "notReviewed":
                if justification is not None:
                    target.justification = justification
                results.append({
                    "findingId": target.id,
                    "decision": target.decision,
                    "applyResult": target.apply_result,
                    "remediationStatus": target.remediation_status,
                })
                continue

            target.decision = decision
            target.justification = justification
            target.reviewed_by = reviewer_id
            target.reviewed_date_time = now
            target.decided_at = now

            remediable = True
            if target.resource_kind == "role":
                role = self.config.roles.get(target.resource_id)
                if role is not None and role.scope_type == "aws_account":
                    remediable = False
            else:
                entitlement = self.config.entitlements.get(target.resource_id)
                if entitlement is not None and entitlement.resource_type == "aws_account":
                    remediable = False

            if not applied:
                target.apply_result = "new"
                target.remediation_status = "manual"
                target.apply_description = "Decision recorded without applying remediation."
                results.append({
                    "findingId": target.id,
                    "decision": decision,
                    "applyResult": target.apply_result,
                    "remediationStatus": target.remediation_status,
                })
                continue

            if decision == "dontKnow":
                target.apply_result = "new"
                target.remediation_status = "manual"
                target.apply_description = "Reviewer requested more information before applying remediation."
            elif not remediable:
                target.apply_result = "applyNotSupported"
                target.remediation_status = "manual"
                target.apply_description = "The resource cannot be remediated in-console; raise a manual change."
            elif decision == "deny" and target.variance_type in ("excess_access", "expired_assignment", "out_of_window"):
                removed_id = self._apply_removal(target, justification, reviewer_id, now)
                target.apply_result = "appliedSuccessfully"
                target.remediation_status = "success"
                target.apply_description = f"Removed excess access via adminRemove request {removed_id}."
                target.remediation_assignment_id = removed_id
            elif decision == "approve" and target.variance_type == "missing_access":
                granted_id = self._apply_grant(target, now)
                target.apply_result = "appliedSuccessfully"
                target.remediation_status = "success"
                target.apply_description = f"Restored planned access via adminAssign request {granted_id}."
                target.remediation_assignment_id = granted_id
            else:
                target.apply_result = "appliedSuccessfully"
                target.remediation_status = "none"
                target.apply_description = "No remediation required for this variance."

            if target.apply_result == "appliedSuccessfully":
                applied_count += 1
            elif target.apply_result in ("appliedWithUnknownFailure", "appliedSuccessfullyButObjectNotFound"):
                failed_count += 1
            results.append({
                "findingId": target.id,
                "decision": target.decision,
                "applyResult": target.apply_result,
                "remediationStatus": target.remediation_status,
                "remediationAssignmentId": target.remediation_assignment_id,
            })

        if applied_count:
            verification.applied_at = now
        job_id = f"job-{self._next('job'):06d}"
        self._advance()
        return {
            "status": "COMPLETED" if failed_count == 0 else "ERROR",
            "eligibleReviewRecordCount": len(prepared),
            "appliedCount": applied_count,
            "failedCount": failed_count,
            "jobId": job_id,
            "results": results,
        }

    # ------------------------------------------------------------------ remediation helpers

    def _apply_removal(self, finding: VerificationFinding, justification: Optional[str],
                       reviewer_id: Optional[str], now: str) -> str:
        """Revoke the live grant behind a finding, returning the assignment id used."""
        existing: Optional[RoleAssignment] = None
        if finding.resource_kind == "role":
            live = self._live_assignments_for(finding.principal_id, "role", finding.resource_id)
        else:
            live = self._live_assignments_for(finding.principal_id, "entitlement", finding.resource_id)
        if live:
            existing = live[0]
        if existing is not None:
            existing.action = "adminRemove"
            existing.status = "revoked"
            existing.assignment_state = None
            existing.completed_at = now
            existing.provisioning_status = "SUCCEEDED"
            if justification:
                existing.justification = justification
            if existing.session_id:
                session = self.config.provisioning_sessions.get(existing.session_id)
                if session is not None:
                    self._refresh_session_counters(session)
            return existing.id

        assignment_id = f"ras-{self._next('assignment'):05d}"
        session_id = None
        window_id = None
        assignment = RoleAssignment(
            id=assignment_id,
            account_id=finding.principal_id,
            resource_kind=finding.resource_kind,
            role_id=finding.resource_id if finding.resource_kind == "role" else None,
            entitlement_id=finding.resource_id if finding.resource_kind == "entitlement" else None,
            action="adminRemove",
            status="revoked",
            assignment_state=None,
            provisioning_status="SUCCEEDED",
            failure_reason=None,
            request_id=f"req-{self._next('request'):06d}",
            justification=justification,
            ticket_info=TicketInfo(ticket_number=None, ticket_system=None),
            directory_scope_id="/",
            app_scope_id=None,
            principal_type="USER",
            is_validation_only=False,
            start_date_time=now,
            end_date_time=now,
            requested_by=reviewer_id,
            approved_by=None,
            approval_id=None,
            session_id=session_id,
            change_window_id=window_id,
            is_planned=False,
            created_at=now,
            completed_at=now,
        )
        self.config.role_assignments[assignment_id] = assignment
        return assignment_id

    def _apply_grant(self, finding: VerificationFinding, now: str) -> str:
        """Recreate a missing planned grant, returning the assignment id used."""
        verification = self.config.access_verifications.get(finding.verification_id)
        session_id = verification.session_id if verification is not None else None
        window_id = verification.change_window_id if verification is not None else None
        session = self.config.provisioning_sessions.get(session_id) if session_id else None
        if session is None:
            session_id = None
            window_id = None

        requires_approval = False
        duration_days = 90
        directory_scope_id = "/"
        if finding.resource_kind == "role":
            role = self.config.roles.get(finding.resource_id)
            if role is not None:
                requires_approval = role.requires_approval
                duration_days = role.max_assignment_days
                directory_scope_id = role.scope_id or "/"
        else:
            entitlement = self.config.entitlements.get(finding.resource_id)
            if entitlement is not None:
                requires_approval = entitlement.approval_required
                duration_days = entitlement.default_duration_days

        start_dt = _parse_ts(now)
        end = _fmt(start_dt + timedelta(days=duration_days))
        status = "pendingApproval" if requires_approval else "granted"
        assignment_id = f"ras-{self._next('assignment'):05d}"
        assignment = RoleAssignment(
            id=assignment_id,
            account_id=finding.principal_id,
            resource_kind=finding.resource_kind,
            role_id=finding.resource_id if finding.resource_kind == "role" else None,
            entitlement_id=finding.resource_id if finding.resource_kind == "entitlement" else None,
            action="adminAssign",
            status=status,
            assignment_state="active" if status == "granted" else None,
            provisioning_status="SUCCEEDED",
            failure_reason=None,
            request_id=f"req-{self._next('request'):06d}",
            justification=finding.justification or "Restored by the access certification review.",
            ticket_info=TicketInfo(ticket_number=None, ticket_system=None),
            directory_scope_id=directory_scope_id,
            app_scope_id=None,
            principal_type="USER",
            is_validation_only=False,
            start_date_time=now,
            end_date_time=end,
            requested_by=finding.reviewed_by,
            approved_by=None,
            approval_id=f"apr-{self._next('approval'):04d}" if requires_approval else None,
            session_id=session_id,
            change_window_id=window_id,
            is_planned=session is not None,
            created_at=now,
            completed_at=now if status == "granted" else None,
        )
        self.config.role_assignments[assignment_id] = assignment
        if session is not None:
            self._refresh_session_counters(session)
        return assignment_id


TOOL_CLASS = IdentityGovernanceProvisioningConsole
