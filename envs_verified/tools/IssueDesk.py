"""IssueDesk — the triage coordinator's defect tracker for the Trellis application."""

import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPERATOR_LOGIN = "triage-arborline"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
TRAILING_NUM_RE = re.compile(r"(\d+)$")

Severity = Literal["blocker", "critical", "major", "normal", "minor", "trivial"]
Component = Literal["Roster Export", "Shift Scheduling", "Client Library", "Notifications"]
AffectedVersion = Literal["2.3.1", "2.3.0", "2.2.4"]
FixVersion = Literal["2.4.0", "2.3.1"]
CloseReason = Literal["invalid", "duplicate", "wontfix", "works_as_designed", "not_reproducible"]
Resolution = Literal["fixed", "invalid", "duplicate", "wontfix", "works_as_designed", "not_reproducible"]
TriageStatus = Literal["new", "accepted", "fixed", "declined"]
IssueState = Literal["open", "closed"]
StateReason = Literal["completed", "not_planned", "reopened"]
EventType = Literal[
    "filed",
    "draft_promoted",
    "commented",
    "accepted",
    "corrected",
    "cross_referenced",
    "closed",
    "reopened",
    "fix_recorded",
    "fix_withdrawn",
]
Citation = Literal["body_keyword", "commit_message", "manual"]
EventValue = Union[str, int, float, bool, None, List[str], Dict[str, str]]


class UserRef(BaseModel):
    """The signed-in operator."""

    login: str = Field(description="Operator login, e.g. triage-arborline.")


class Reporter(BaseModel):
    """Free-text reporter contact captured by the coordinator."""

    name: str = Field(default="", description="Reporter display name.")
    email: str = Field(default="", description="Reporter email address.")


class Label(BaseModel):
    """A seeded repository label from the closed label catalog."""

    id: int = Field(description="Stable numeric label id.")
    name: str = Field(description="Label name, unique case-insensitively.")
    color: str = Field(description="Six hex digits without a leading #.")
    description: str = Field(default="", description="Short human description.")
    default: bool = Field(default=False, description="Whether this is a repository default label.")


class Milestone(BaseModel):
    """A fix-version milestone usable as the target release for an issue."""

    number: int = Field(description="Milestone number.")
    title: str = Field(description="Milestone title, i.e. the fix version such as 2.4.0.")
    state: Literal["open", "closed"] = Field(description="Milestone state.")
    description: str = Field(default="", description="Milestone description.")
    open_issues: int = Field(default=0, description="Open issue count on the milestone.")
    closed_issues: int = Field(default=0, description="Closed issue count on the milestone.")
    due_on: Optional[str] = Field(default=None, description="ISO 8601 due timestamp, or null.")
    closed_at: Optional[str] = Field(default=None, description="ISO 8601 close timestamp, or null.")


class Issue(BaseModel):
    """The durable numbered defect record."""

    id: int = Field(description="Internal numeric record id assigned at filing.")
    node_id: str = Field(description="Opaque stable string identifier assigned at filing.")
    number: int = Field(description="Repository-scoped sequential issue number, never reused.")
    title: str = Field(description="One-line defect summary.")
    body: str = Field(default="", description="Reporter description and reproduction steps.")
    state: IssueState = Field(default="open", description="GitHub issue state.")
    state_reason: Optional[StateReason] = Field(default=None, description="completed, not_planned, reopened or null.")
    labels: List[Label] = Field(default_factory=list, description="Labels attached to the issue.")
    milestone: Optional[Milestone] = Field(default=None, description="Target fix-version milestone, or null.")
    comments: int = Field(default=0, description="Count of attached comments.")
    created_at: str = Field(description="ISO 8601 timestamp of filing.")
    updated_at: str = Field(description="ISO 8601 timestamp of the most recent mutation.")
    closed_at: Optional[str] = Field(default=None, description="ISO 8601 close timestamp, or null.")
    closed_by: Optional[UserRef] = Field(default=None, description="Operator who closed the issue, or null.")
    reporter: Optional[Reporter] = Field(default=None, description="Reporter contact, or null.")
    environment: Optional[str] = Field(default=None, description="Browser/OS context, or null.")
    affected_version: Optional[AffectedVersion] = Field(default=None, description="Observed Trellis version.")
    severity: Optional[Severity] = Field(default=None, description="Severity from the closed catalog.")
    component: Optional[Component] = Field(default=None, description="Trellis component from the closed catalog.")
    triage_status: TriageStatus = Field(default="new", description="new, accepted, fixed or declined.")
    accepted_at: Optional[str] = Field(default=None, description="ISO 8601 acceptance timestamp, or null.")
    accepted_by: Optional[UserRef] = Field(default=None, description="Operator who accepted the issue, or null.")
    acceptance_note: Optional[str] = Field(default=None, description="Recorded reproduction basis for acceptance.")
    resolution: Optional[Resolution] = Field(default=None, description="Resolution code, or null.")
    duplicate_of: Optional[int] = Field(default=None, description="Duplicated issue number, only for duplicates.")
    fix_version: Optional[FixVersion] = Field(default=None, description="Release version the fix shipped in, or null.")


class IssueDraft(BaseModel):
    """An unsent report captured before filing."""

    draft_id: str = Field(description="Opaque draft identifier.")
    title: str = Field(default="", description="Provisional defect summary.")
    body: Optional[str] = Field(default=None, description="Provisional description, or null.")
    affected_version: Optional[AffectedVersion] = Field(default=None, description="Provisional observed version.")
    severity: Optional[Severity] = Field(default=None, description="Provisional severity.")
    component: Optional[Component] = Field(default=None, description="Provisional component.")
    environment: Optional[str] = Field(default=None, description="Provisional browser/OS context.")
    reporter: Optional[Reporter] = Field(default=None, description="Provisional reporter contact.")
    labels: List[str] = Field(default_factory=list, description="Provisional label names.")
    milestone: Optional[str] = Field(default=None, description="Provisional fix-version milestone title.")
    created_at: str = Field(description="ISO 8601 timestamp the draft was staged.")
    updated_at: str = Field(description="ISO 8601 timestamp of the most recent revision.")


class IssueComment(BaseModel):
    """A dated, immutable triage note bound to one issue."""

    id: str = Field(description="Opaque comment identifier.")
    issue_number: int = Field(description="The issue this note belongs to.")
    body: str = Field(description="Comment text.")
    author: UserRef = Field(description="Operator who wrote the note.")
    created_at: str = Field(description="ISO 8601 timestamp of the append.")


class IssueEvent(BaseModel):
    """One append-only timeline entry for an issue."""

    id: str = Field(description="Opaque event identifier.")
    issue_number: int = Field(description="The issue this event belongs to.")
    event: EventType = Field(description="Event type.")
    actor: UserRef = Field(description="Operator responsible for the event.")
    created_at: str = Field(description="ISO 8601 timestamp the event occurred.")
    detail: str = Field(default="", description="Human-readable description of what happened.")
    previous_values: Optional[Dict[str, EventValue]] = Field(default=None, description="Values before a correction.")
    new_values: Optional[Dict[str, EventValue]] = Field(default=None, description="Values after a correction.")


class PullRequestReference(BaseModel):
    """The maintainer's pull request cross-reference for one issue."""

    id: str = Field(description="Opaque reference identifier.")
    issue_number: int = Field(description="The issue this cross-reference belongs to.")
    pull_request_number: int = Field(description="Pull-request number observed in RepoBench.")
    head_revision: str = Field(description="40-character lowercase hex commit SHA of the pull request head.")
    base_revision: str = Field(description="40-character lowercase hex commit SHA of the pull request base.")
    documentation_version: str = Field(description="trellis-client documentation version the change follows.")
    citation: Citation = Field(description="body_keyword, commit_message or manual.")
    reason: Optional[str] = Field(default=None, description="Reason supplied when replacing a same-head reference.")
    recorded_at: str = Field(description="ISO 8601 timestamp the reference was recorded.")
    recorded_by: UserRef = Field(description="Operator who recorded the reference.")
    status: Literal["current", "superseded"] = Field(default="current", description="current or superseded.")
    superseded_by: Optional[str] = Field(default=None, description="Id of the replacing reference, or null.")


class FixRecord(BaseModel):
    """Evidence that an issue is fixed in one published release."""

    id: str = Field(description="Opaque fix-record identifier.")
    issue_number: int = Field(description="The issue this fix evidence belongs to.")
    release_reference: str = Field(description="Opaque identifier of the published release record.")
    release_version: str = Field(description="Version carried by that published release.")
    released_at: str = Field(description="ISO 8601 publication timestamp supplied by the coordinator.")
    recorded_at: str = Field(description="ISO 8601 timestamp the fix was recorded.")
    recorded_by: UserRef = Field(description="Operator who recorded the fix.")
    status: Literal["current", "withdrawn"] = Field(default="current", description="current or withdrawn.")
    withdrawn_at: Optional[str] = Field(default=None, description="ISO 8601 withdrawal timestamp, or null.")
    withdrawn_by_reopen_reason: Optional[str] = Field(default=None, description="Reopen reason that retired this record.")


def _default_labels() -> List[Label]:
    return [
        Label(id=208045946, name="bug", color="d97706", description="Something isn't working", default=True),
        Label(id=208045947, name="regression", color="b91c1c", description="A defect that worked in an earlier release"),
        Label(id=208045948, name="export", color="0e7490", description="Roster and report export"),
        Label(id=208045949, name="needs-repro", color="6b7280", description="Waiting for reproduction steps"),
        Label(id=208045950, name="client-library", color="7c3aed", description="trellis-client library"),
    ]


def _default_milestones() -> List[Milestone]:
    return [
        Milestone(
            number=7,
            title="2.4.0",
            state="open",
            description="Target release 2026-07-24",
            due_on="2026-07-24T23:59:59Z",
        ),
        Milestone(
            number=6,
            title="2.3.1",
            state="closed",
            description="Shipped 2026-06-26",
            due_on="2026-06-26T23:59:59Z",
            closed_at="2026-06-26T23:59:59Z",
        ),
    ]


def _opening_issues() -> Dict[str, Issue]:
    return {
        "412": Issue(
            id=1,
            node_id="MDU6SXNzdWUx",
            number=412,
            title="Month-end shift roster export returns an empty CSV on Trellis 2.3.1",
            body="Exporting the month-end shift roster produces a 0-byte CSV file instead of the expected rows.",
            state="open",
            state_reason=None,
            labels=[Label(id=208045946, name="bug", color="d97706", description="Something isn't working", default=True)],
            milestone=None,
            comments=0,
            created_at="2026-07-20T13:58:11Z",
            updated_at="2026-07-20T13:58:11Z",
            closed_at=None,
            closed_by=None,
            reporter=Reporter(name="Priya Raman", email="priya.raman@example.org"),
            environment="Chrome 126 on macOS 14",
            affected_version="2.3.1",
            severity=None,
            component=None,
            triage_status="new",
            accepted_at=None,
            accepted_by=None,
            acceptance_note=None,
            resolution=None,
            duplicate_of=None,
            fix_version=None,
        )
    }


def _opening_events() -> Dict[str, IssueEvent]:
    return {
        "evt_412_0001": IssueEvent(
            id="evt_412_0001",
            issue_number=412,
            event="filed",
            actor=UserRef(login=OPERATOR_LOGIN),
            created_at="2026-07-20T13:58:11Z",
            detail="Issue #412 filed against Trellis 2.3.1",
        )
    }


class IssueDeskState(BaseModel):
    """Complete IssueDesk state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="ISO 8601 instant the desk reads as now.")
    issues: Dict[str, Issue] = Field(default_factory=_opening_issues, description="Issues keyed by issue number.")
    drafts: Dict[str, IssueDraft] = Field(default_factory=dict, description="Unsent drafts keyed by draft id.")
    comments: Dict[str, IssueComment] = Field(default_factory=dict, description="Comments keyed by comment id.")
    events: Dict[str, IssueEvent] = Field(default_factory=_opening_events, description="Timeline events keyed by event id.")
    pull_request_references: Dict[str, PullRequestReference] = Field(
        default_factory=dict, description="Pull request cross-references keyed by reference id."
    )
    fix_records: Dict[str, FixRecord] = Field(default_factory=dict, description="Fix records keyed by fix id.")
    affected_versions: List[AffectedVersion] = Field(
        default_factory=lambda: ["2.3.1", "2.3.0", "2.2.4"], description="Closed affected-version picklist."
    )
    fix_versions: List[Milestone] = Field(default_factory=_default_milestones, description="Fix-version milestones.")
    components: List[Component] = Field(
        default_factory=lambda: ["Roster Export", "Shift Scheduling", "Client Library", "Notifications"],
        description="Closed component list.",
    )
    severities: List[Severity] = Field(
        default_factory=lambda: ["blocker", "critical", "major", "normal", "minor", "trivial"],
        description="Closed severity list.",
    )
    close_reasons: List[CloseReason] = Field(
        default_factory=lambda: ["invalid", "duplicate", "wontfix", "works_as_designed", "not_reproducible"],
        description="Closed decline-reason list.",
    )
    triage_statuses: List[TriageStatus] = Field(
        default_factory=lambda: ["new", "accepted", "fixed", "declined"], description="Local triage lifecycle values."
    )
    labels_catalog: List[Label] = Field(default_factory=_default_labels, description="Seeded label catalog.")
    issue_seq: int = Field(default=412, description="Last allocated issue number.")
    draft_seq: int = Field(default=0, description="Last allocated draft sequence.")
    comment_seq: int = Field(default=0, description="Last allocated comment sequence.")
    event_seq: int = Field(default=1, description="Last allocated event sequence.")
    pr_ref_seq: int = Field(default=0, description="Last allocated cross-reference sequence.")
    fix_seq: int = Field(default=0, description="Last allocated fix-record sequence.")


AUTHORING_POLICY = {
    "seed": ["/issues"],
    "advance": [],
    "protected": [
        "/issues/*/id",
        "/issues/*/node_id",
        "/issues/*/number",
        "/issues/*/created_at",
        "/issues/*/accepted_at",
        "/comments",
        "/events",
        "/pull_request_references",
        "/fix_records",
        "/drafts",
    ],
    "collections": {
        "/issues": {"key": "number", "counter": "/issue_seq", "counter_offset": 0},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check IssueDesk domain links and copies after a Seed/Advance edit."""
    issues = after.get("issues", {}) or {}
    labels = {str(row.get("name", "")).lower() for row in (after.get("labels_catalog", []) or [])}
    milestones = {str(row.get("title")) for row in (after.get("fix_versions", []) or [])}
    versions = [str(v) for v in (after.get("affected_versions", []) or [])]

    for key, row in issues.items():
        if str(row.get("number")) != str(key):
            raise ValueError(
                f"issues[{key}].number is {row.get('number')}; an issue row must be stored under its own number"
            )
        for label in row.get("labels", []) or []:
            if str(label.get("name", "")).lower() not in labels:
                raise ValueError(
                    f"issues[{key}].labels contains {label.get('name')!r}, which is not in the label catalog "
                    f"({sorted(labels)}); attach only catalog labels"
                )
        milestone = row.get("milestone")
        if milestone and str(milestone.get("title")) not in milestones:
            raise ValueError(
                f"issues[{key}].milestone.title is {milestone.get('title')!r}, which is not a fix version "
                f"({sorted(milestones)}); use a catalog milestone title or null"
            )
        version = row.get("affected_version")
        if version is not None and str(version) not in versions:
            raise ValueError(
                f"issues[{key}].affected_version is {version!r}, which is not in affected_versions ({versions})"
            )

    for table in ("comments", "events", "pull_request_references", "fix_records"):
        for row_id, row in (after.get(table, {}) or {}).items():
            number = row.get("issue_number")
            if str(number) not in issues:
                raise ValueError(
                    f"{table}[{row_id}].issue_number is {number}, which names no issue; "
                    f"point it at an existing issue number ({sorted(issues)})"
                )

    current_fixes: Dict[str, int] = {}
    for row in (after.get("fix_records", {}) or {}).values():
        if row.get("status") == "current":
            key = str(row.get("issue_number"))
            current_fixes[key] = current_fixes.get(key, 0) + 1
    for key, row in issues.items():
        count = current_fixes.get(str(key), 0)
        if row.get("triage_status") == "fixed" and count != 1:
            raise ValueError(
                f"issues[{key}] has triage_status 'fixed' but {count} current fix records; "
                "a fixed issue needs exactly one current fix record"
            )
        if row.get("triage_status") != "fixed" and count:
            raise ValueError(
                f"issues[{key}] has {count} current fix records but triage_status {row.get('triage_status')!r}; "
                "only a fixed issue may carry a current fix record"
            )


def _parse_ts(value: str) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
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
    return parsed.astimezone(timezone.utc)


def _suffix(record_id: str) -> int:
    match = TRAILING_NUM_RE.search(record_id)
    return int(match.group(1)) if match else 0


def _err(resource: str, field: str, code: str, message: str = "Validation Failed", status: str = "422") -> dict:
    return {"message": message, "status": status, "errors": [{"resource": resource, "field": field, "code": code}]}


def _user_dict(user: Optional[UserRef]) -> Optional[dict]:
    return None if user is None else {"login": user.login}


def _label_dict(label: Label) -> dict:
    return {
        "id": label.id,
        "name": label.name,
        "color": label.color,
        "description": label.description,
        "default": label.default,
    }


def _label_brief(label: Label) -> dict:
    return {"name": label.name, "color": label.color}


def _milestone_dict(milestone: Optional[Milestone]) -> Optional[dict]:
    if milestone is None:
        return None
    return {
        "number": milestone.number,
        "title": milestone.title,
        "state": milestone.state,
        "due_on": milestone.due_on,
    }


def _reporter_dict(reporter: Optional[Reporter]) -> Optional[dict]:
    if reporter is None:
        return None
    return {"name": reporter.name, "email": reporter.email}


def _issue_full(issue: Issue) -> dict:
    return {
        "id": issue.id,
        "node_id": issue.node_id,
        "number": issue.number,
        "title": issue.title,
        "body": issue.body,
        "state": issue.state,
        "state_reason": issue.state_reason,
        "labels": [_label_dict(label) for label in issue.labels],
        "milestone": _milestone_dict(issue.milestone),
        "comments": issue.comments,
        "created_at": issue.created_at,
        "updated_at": issue.updated_at,
        "closed_at": issue.closed_at,
        "closed_by": _user_dict(issue.closed_by),
        "reporter": _reporter_dict(issue.reporter),
        "environment": issue.environment,
        "affected_version": issue.affected_version,
        "severity": issue.severity,
        "component": issue.component,
        "triage_status": issue.triage_status,
        "accepted_at": issue.accepted_at,
        "accepted_by": _user_dict(issue.accepted_by),
        "acceptance_note": issue.acceptance_note,
        "resolution": issue.resolution,
        "duplicate_of": issue.duplicate_of,
        "fix_version": issue.fix_version,
    }


def _issue_summary(issue: Issue, has_pull_request_reference: bool) -> dict:
    return {
        "id": issue.id,
        "number": issue.number,
        "title": issue.title,
        "state": issue.state,
        "state_reason": issue.state_reason,
        "triage_status": issue.triage_status,
        "affected_version": issue.affected_version,
        "severity": issue.severity,
        "component": issue.component,
        "labels": [_label_brief(label) for label in issue.labels],
        "milestone": _milestone_dict(issue.milestone),
        "fix_version": issue.fix_version,
        "resolution": issue.resolution,
        "comments": issue.comments,
        "created_at": issue.created_at,
        "updated_at": issue.updated_at,
        "closed_at": issue.closed_at,
        "has_pull_request_reference": has_pull_request_reference,
    }


def _comment_dict(comment: IssueComment) -> dict:
    return {
        "id": comment.id,
        "issue_number": comment.issue_number,
        "body": comment.body,
        "author": _user_dict(comment.author),
        "created_at": comment.created_at,
    }


def _event_dict(event: IssueEvent) -> dict:
    return {
        "id": event.id,
        "issue_number": event.issue_number,
        "event": event.event,
        "actor": _user_dict(event.actor),
        "created_at": event.created_at,
        "detail": event.detail,
        "previous_values": event.previous_values,
        "new_values": event.new_values,
    }


def _reference_dict(reference: PullRequestReference) -> dict:
    return {
        "id": reference.id,
        "issue_number": reference.issue_number,
        "pull_request_number": reference.pull_request_number,
        "head_revision": reference.head_revision,
        "base_revision": reference.base_revision,
        "documentation_version": reference.documentation_version,
        "citation": reference.citation,
        "reason": reference.reason,
        "recorded_at": reference.recorded_at,
        "recorded_by": _user_dict(reference.recorded_by),
        "status": reference.status,
        "superseded_by": reference.superseded_by,
    }


def _fix_dict(record: FixRecord) -> dict:
    return {
        "id": record.id,
        "issue_number": record.issue_number,
        "release_reference": record.release_reference,
        "release_version": record.release_version,
        "released_at": record.released_at,
        "recorded_at": record.recorded_at,
        "recorded_by": _user_dict(record.recorded_by),
        "status": record.status,
        "withdrawn_at": record.withdrawn_at,
        "withdrawn_by_reopen_reason": record.withdrawn_by_reopen_reason,
    }


def _draft_dict(draft: IssueDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "title": draft.title,
        "body": draft.body,
        "affected_version": draft.affected_version,
        "severity": draft.severity,
        "component": draft.component,
        "environment": draft.environment,
        "reporter": _reporter_dict(draft.reporter),
        "labels": list(draft.labels),
        "milestone": draft.milestone,
        "created_at": draft.created_at,
        "updated_at": draft.updated_at,
    }


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class IssueDesk:
    """Triage coordinator's defect tracker for the Trellis application."""

    def __init__(self, config: dict):
        self.config = IssueDeskState(**config)

    # ----------------------------------------------------------------- helpers
    def _issue(self, number: int) -> Optional[Issue]:
        return self.config.issues.get(str(number))

    def _has_current_reference(self, number: int) -> bool:
        return any(
            ref.issue_number == number and ref.status == "current"
            for ref in self.config.pull_request_references.values()
        )

    def _current_reference(self, number: int) -> Optional[PullRequestReference]:
        for ref in self.config.pull_request_references.values():
            if ref.issue_number == number and ref.status == "current":
                return ref
        return None

    def _current_fix(self, number: int) -> Optional[FixRecord]:
        for record in self.config.fix_records.values():
            if record.issue_number == number and record.status == "current":
                return record
        return None

    def _label_by_name(self, name: str) -> Optional[Label]:
        wanted = name.strip().lower()
        for label in self.config.labels_catalog:
            if label.name.lower() == wanted:
                return label
        return None

    def _milestone_by_title(self, title: str) -> Optional[Milestone]:
        for milestone in self.config.fix_versions:
            if milestone.title == title:
                return milestone
        return None

    def _resolve_labels(self, names: List[str]):
        resolved: List[Label] = []
        seen: List[str] = []
        for name in names:
            label = self._label_by_name(name)
            if label is None:
                return None, name
            if label.name.lower() in seen:
                continue
            seen.append(label.name.lower())
            resolved.append(label)
        return resolved, None

    def _append_event(
        self,
        issue: Issue,
        event: EventType,
        detail: str,
        previous_values: Optional[Dict[str, EventValue]] = None,
        new_values: Optional[Dict[str, EventValue]] = None,
    ) -> IssueEvent:
        seq = self.config.event_seq + 1
        while f"evt_{issue.number}_{seq:04d}" in self.config.events:
            seq += 1
        self.config.event_seq = seq
        record = IssueEvent(
            id=f"evt_{issue.number}_{seq:04d}",
            issue_number=issue.number,
            event=event,
            actor=UserRef(login=OPERATOR_LOGIN),
            created_at=self.config.current_time,
            detail=detail,
            previous_values=previous_values,
            new_values=new_values,
        )
        self.config.events[record.id] = record
        return record

    def _next_comment_id(self, number: int) -> str:
        seq = self.config.comment_seq + 1
        while f"IC_{number}_{seq}" in self.config.comments:
            seq += 1
        self.config.comment_seq = seq
        return f"IC_{number}_{seq}"

    def _next_reference_id(self, number: int) -> str:
        seq = self.config.pr_ref_seq + 1
        while f"prr_{number}_{seq}" in self.config.pull_request_references:
            seq += 1
        self.config.pr_ref_seq = seq
        return f"prr_{number}_{seq}"

    def _next_fix_id(self, number: int) -> str:
        seq = self.config.fix_seq + 1
        while f"fix_{number}_{seq}" in self.config.fix_records:
            seq += 1
        self.config.fix_seq = seq
        return f"fix_{number}_{seq}"

    def _parse_reporter(self, value):
        if not isinstance(value, dict):
            return None, "invalid"
        name = value.get("name", "")
        email = value.get("email", "")
        if not isinstance(name, str) or not isinstance(email, str):
            return None, "invalid"
        if any(key not in ("name", "email") for key in value):
            return None, "invalid"
        return Reporter(name=name, email=email), None

    def _next_draft_id(self) -> str:
        seq = self.config.draft_seq + 1
        while f"draft_{seq:04d}" in self.config.drafts:
            seq += 1
        self.config.draft_seq = seq
        return f"draft_{seq:04d}"

    def _next_issue_number(self) -> int:
        number = self.config.issue_seq + 1
        while str(number) in self.config.issues:
            number += 1
        self.config.issue_seq = number
        return number

    def _comments_for(self, number: int) -> List[IssueComment]:
        rows = [c for c in self.config.comments.values() if c.issue_number == number]
        rows.sort(key=lambda c: _suffix(c.id))
        return rows

    def _events_for(self, number: int) -> List[IssueEvent]:
        rows = [e for e in self.config.events.values() if e.issue_number == number]
        rows.sort(key=lambda e: _suffix(e.id))
        return rows

    def _references_for(self, number: int) -> List[PullRequestReference]:
        rows = [r for r in self.config.pull_request_references.values() if r.issue_number == number]
        rows.sort(key=lambda r: _suffix(r.id), reverse=True)
        return rows

    def _fixes_for(self, number: int) -> List[FixRecord]:
        rows = [f for f in self.config.fix_records.values() if f.issue_number == number]
        rows.sort(key=lambda f: _suffix(f.id), reverse=True)
        return rows

    # ------------------------------------------------------------------ reads
    @tool
    def get_reference_data(self) -> dict:
        """Read the closed catalogs and seeded label catalog that every validating write checks against.

        Returns:
            The affected Trellis versions, fix-version milestones with due dates, components, severities,
            close reasons, triage statuses and labels; no state changes.
        """
        return {
            "affected_versions": list(self.config.affected_versions),
            "fix_versions": [milestone.model_dump() for milestone in self.config.fix_versions],
            "components": list(self.config.components),
            "severities": list(self.config.severities),
            "close_reasons": list(self.config.close_reasons),
            "triage_statuses": list(self.config.triage_statuses),
            "labels": [_label_dict(label) for label in self.config.labels_catalog],
        }

    @tool
    def list_issues(
        self,
        state: Optional[str] = None,
        triage_status: Optional[str] = None,
        affected_version: Optional[str] = None,
        label: Optional[str] = None,
        milestone: Optional[str] = None,
        q: Optional[str] = None,
        has_pull_request_reference: Optional[bool] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Find filed issues with AND-combined filters; drafts are never listed.

        Args:
            state: open, closed or all; defaults to all.
            triage_status: new, accepted, fixed or declined.
            affected_version: a value from affected_versions, e.g. 2.3.1.
            label: label name matched case-insensitively.
            milestone: fix-version milestone title, e.g. 2.4.0.
            q: case-insensitive substring of title or body.
            has_pull_request_reference: true keeps issues with a current pull-request cross-reference, false those without.
            page: 1-based page number, default 1.
            page_size: rows per page, default 30, capped at 100.

        Returns:
            {total_count, page, page_size, items} with issue summaries in ascending issue number.
        """
        if state is not None and state not in ("open", "closed", "all"):
            return _err("Issue", "state", "invalid")
        if triage_status is not None and triage_status not in self.config.triage_statuses:
            return _err("Issue", "triage_status", "invalid")
        if affected_version is not None and affected_version not in self.config.affected_versions:
            return _err("Issue", "affected_version", "invalid")
        if label is not None and not isinstance(label, str):
            return _err("Issue", "label", "invalid")
        if milestone is not None and not isinstance(milestone, str):
            return _err("Issue", "milestone", "invalid")
        if q is not None and not isinstance(q, str):
            return _err("Issue", "q", "invalid")
        if has_pull_request_reference is not None and not isinstance(has_pull_request_reference, bool):
            return _err("Issue", "has_pull_request_reference", "invalid")
        if page is not None and (not _is_int(page) or page < 1):
            return _err("Issue", "page", "invalid")
        if page_size is not None and (not _is_int(page_size) or page_size < 1):
            return _err("Issue", "page_size", "invalid")
        page_number = 1 if page is None else page
        size = 30 if page_size is None else min(page_size, 100)

        rows = sorted(self.config.issues.values(), key=lambda issue: issue.number)
        selected: List[dict] = []
        for issue in rows:
            if state is not None and state != "all" and issue.state != state:
                continue
            if triage_status is not None and issue.triage_status != triage_status:
                continue
            if affected_version is not None and issue.affected_version != affected_version:
                continue
            if label is not None and not any(item.name.lower() == label.lower() for item in issue.labels):
                continue
            if milestone is not None and (issue.milestone is None or issue.milestone.title != milestone):
                continue
            if q is not None:
                needle = q.lower()
                if needle not in issue.title.lower() and needle not in issue.body.lower():
                    continue
            has_reference = self._has_current_reference(issue.number)
            if has_pull_request_reference is not None and has_reference != has_pull_request_reference:
                continue
            selected.append(_issue_summary(issue, has_reference))

        start = (page_number - 1) * size
        return {
            "total_count": len(selected),
            "page": page_number,
            "page_size": size,
            "items": selected[start : start + size],
        }

    @tool
    def get_issue(self, issue_number: int) -> dict:
        """Read one issue in full with its comments, pull-request cross-references and fix records.

        Args:
            issue_number: repository issue number, e.g. 412.

        Returns:
            {issue, comments, pull_request_references, fix_records}: the full issue object, comments oldest first,
            cross-references and fix records newest first. An unknown number returns a 404 refusal.
        """
        if not _is_int(issue_number):
            return _err("Issue", "issue_number", "invalid")
        issue = self._issue(issue_number)
        if issue is None:
            return _err("Issue", "issue_number", "missing", "Not Found", "404")
        return {
            "issue": _issue_full(issue),
            "comments": [_comment_dict(c) for c in self._comments_for(issue.number)],
            "pull_request_references": [_reference_dict(r) for r in self._references_for(issue.number)],
            "fix_records": [_fix_dict(f) for f in self._fixes_for(issue.number)],
        }

    @tool
    def list_issue_events(self, issue_number: int, page: Optional[int] = None, page_size: Optional[int] = None) -> dict:
        """Read the append-only timeline for one issue, oldest event first.

        Args:
            issue_number: the issue whose timeline to read, e.g. 412.
            page: 1-based page number, default 1.
            page_size: rows per page, default 30, capped at 100.

        Returns:
            {total_count, page, page_size, items} where each item carries id, issue_number, event, actor, created_at,
            detail and correction previous_values/new_values. An unknown issue returns a 404 refusal.
        """
        if not _is_int(issue_number):
            return _err("Issue", "issue_number", "invalid")
        if page is not None and (not _is_int(page) or page < 1):
            return _err("Issue", "page", "invalid")
        if page_size is not None and (not _is_int(page_size) or page_size < 1):
            return _err("Issue", "page_size", "invalid")
        if self._issue(issue_number) is None:
            return _err("Issue", "issue_number", "missing", "Not Found", "404")
        page_number = 1 if page is None else page
        size = 30 if page_size is None else min(page_size, 100)
        rows = [_event_dict(event) for event in self._events_for(issue_number)]
        start = (page_number - 1) * size
        return {
            "total_count": len(rows),
            "page": page_number,
            "page_size": size,
            "items": rows[start : start + size],
        }

    # --------------------------------------------------------------- drafts
    @tool
    def create_issue_draft(
        self,
        title: str,
        body: Optional[str] = None,
        affected_version: Optional[str] = None,
        severity: Optional[str] = None,
        component: Optional[str] = None,
        environment: Optional[str] = None,
        reporter: Optional[Dict[str, str]] = None,
        labels: Optional[List[str]] = None,
        milestone: Optional[str] = None,
    ) -> dict:
        """Stage a reported defect before filing, so a mistyped report consumes no issue number and stays invisible downstream.

        Args:
            title: provisional one-line defect summary; required and non-empty.
            body: provisional description of the defect.
            affected_version: provisional Trellis version from affected_versions, e.g. 2.3.1.
            severity: provisional severity from severities.
            component: provisional component from components.
            environment: provisional browser/OS context.
            reporter: provisional reporter contact with keys name and email.
            labels: provisional label names from the seeded label catalog, e.g. ["bug"].
            milestone: provisional fix-version milestone title from fix_versions, e.g. 2.4.0.

        Returns:
            The stored draft with its draft_id, created_at and updated_at; nothing appears in list_issues or get_issue.
        """
        if not isinstance(title, str) or not title.strip():
            return _err("IssueDraft", "title", "missing_field")
        if body is not None and not isinstance(body, str):
            return _err("IssueDraft", "body", "invalid")
        if environment is not None and not isinstance(environment, str):
            return _err("IssueDraft", "environment", "invalid")
        if affected_version is not None and affected_version not in self.config.affected_versions:
            return _err("IssueDraft", "affected_version", "invalid")
        if severity is not None and severity not in self.config.severities:
            return _err("IssueDraft", "severity", "invalid")
        if component is not None and component not in self.config.components:
            return _err("IssueDraft", "component", "invalid")
        if milestone is not None and self._milestone_by_title(milestone) is None:
            return _err("IssueDraft", "milestone", "invalid")
        parsed_reporter = None
        if reporter is not None:
            parsed_reporter, failure = self._parse_reporter(reporter)
            if failure:
                return _err("IssueDraft", "reporter", failure)
        resolved_labels: List[str] = []
        if labels is not None:
            if not isinstance(labels, list) or any(not isinstance(name, str) for name in labels):
                return _err("IssueDraft", "labels", "invalid")
            resolved, bad = self._resolve_labels(labels)
            if bad is not None:
                return _err("IssueDraft", "labels", "invalid")
            resolved_labels = [label.name for label in resolved]

        draft_id = self._next_draft_id()
        now = self.config.current_time
        draft = IssueDraft(
            draft_id=draft_id,
            title=title,
            body=body,
            affected_version=affected_version,
            severity=severity,
            component=component,
            environment=environment,
            reporter=parsed_reporter,
            labels=resolved_labels,
            milestone=milestone,
            created_at=now,
            updated_at=now,
        )
        self.config.drafts[draft_id] = draft
        return _draft_dict(draft)

    @tool
    def list_issue_drafts(self, page: Optional[int] = None, page_size: Optional[int] = None) -> dict:
        """List unsent drafts, newest first, so a staged report can be revised, discarded or filed.

        Args:
            page: 1-based page number, default 1.
            page_size: rows per page, default 30, capped at 100.

        Returns:
            {total_count, page, page_size, items} where each item is a full draft record; filed issues never appear.
        """
        if page is not None and (not _is_int(page) or page < 1):
            return _err("IssueDraft", "page", "invalid")
        if page_size is not None and (not _is_int(page_size) or page_size < 1):
            return _err("IssueDraft", "page_size", "invalid")
        page_number = 1 if page is None else page
        size = 30 if page_size is None else min(page_size, 100)
        rows = sorted(self.config.drafts.values(), key=lambda draft: _suffix(draft.draft_id), reverse=True)
        items = [_draft_dict(draft) for draft in rows]
        start = (page_number - 1) * size
        return {
            "total_count": len(items),
            "page": page_number,
            "page_size": size,
            "items": items[start : start + size],
        }

    @tool
    def update_issue_draft(
        self,
        draft_id: str,
        title: Optional[str] = None,
        body: Optional[str] = None,
        affected_version: Optional[str] = None,
        severity: Optional[str] = None,
        component: Optional[str] = None,
        environment: Optional[str] = None,
        reporter: Optional[Dict[str, str]] = None,
        labels: Optional[List[str]] = None,
        milestone: Optional[str] = None,
    ) -> dict:
        """Revise supplied fields of a staged draft without touching any filed issue.

        Args:
            draft_id: draft identifier from create_issue_draft or list_issue_drafts.
            title: replacement summary; must be non-empty.
            body: replacement description.
            affected_version: replacement version from affected_versions.
            severity: replacement severity from severities.
            component: replacement component from components.
            environment: replacement browser/OS context.
            reporter: replacement reporter contact with keys name and email.
            labels: replacement label names from the seeded catalog.
            milestone: replacement fix-version milestone title from fix_versions.

        Returns:
            The updated draft with a bumped updated_at; an unknown draft_id returns a 404 refusal and no fields at
            all returns a 422 refusal.
        """
        if not isinstance(draft_id, str):
            return _err("IssueDraft", "draft_id", "invalid")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _err("IssueDraft", "draft_id", "missing", "Not Found", "404")
        supplied = {
            "title": title,
            "body": body,
            "affected_version": affected_version,
            "severity": severity,
            "component": component,
            "environment": environment,
            "reporter": reporter,
            "labels": labels,
            "milestone": milestone,
        }
        if all(value is None for value in supplied.values()):
            return _err("IssueDraft", "fields", "missing_field")
        if title is not None and (not isinstance(title, str) or not title.strip()):
            return _err("IssueDraft", "title", "missing_field")
        if body is not None and not isinstance(body, str):
            return _err("IssueDraft", "body", "invalid")
        if environment is not None and not isinstance(environment, str):
            return _err("IssueDraft", "environment", "invalid")
        if affected_version is not None and affected_version not in self.config.affected_versions:
            return _err("IssueDraft", "affected_version", "invalid")
        if severity is not None and severity not in self.config.severities:
            return _err("IssueDraft", "severity", "invalid")
        if component is not None and component not in self.config.components:
            return _err("IssueDraft", "component", "invalid")
        if milestone is not None and self._milestone_by_title(milestone) is None:
            return _err("IssueDraft", "milestone", "invalid")
        parsed_reporter = None
        if reporter is not None:
            parsed_reporter, failure = self._parse_reporter(reporter)
            if failure:
                return _err("IssueDraft", "reporter", failure)
        resolved_labels: Optional[List[str]] = None
        if labels is not None:
            if not isinstance(labels, list) or any(not isinstance(name, str) for name in labels):
                return _err("IssueDraft", "labels", "invalid")
            resolved, bad = self._resolve_labels(labels)
            if bad is not None:
                return _err("IssueDraft", "labels", "invalid")
            resolved_labels = [label.name for label in resolved]

        updated = draft.model_copy(deep=True)
        if title is not None:
            updated.title = title
        if body is not None:
            updated.body = body
        if affected_version is not None:
            updated.affected_version = affected_version
        if severity is not None:
            updated.severity = severity
        if component is not None:
            updated.component = component
        if environment is not None:
            updated.environment = environment
        if parsed_reporter is not None:
            updated.reporter = parsed_reporter
        if resolved_labels is not None:
            updated.labels = resolved_labels
        if milestone is not None:
            updated.milestone = milestone
        updated.updated_at = self.config.current_time
        self.config.drafts[draft_id] = updated
        return _draft_dict(updated)

    @tool
    def discard_issue_draft(self, draft_id: str) -> dict:
        """Throw away a mistyped or abandoned draft; no issue number was ever consumed.

        Args:
            draft_id: draft identifier from create_issue_draft or list_issue_drafts.

        Returns:
            {draft_id, deleted: true}; an unknown draft_id returns a 404 refusal and changes nothing.
        """
        if not isinstance(draft_id, str):
            return _err("IssueDraft", "draft_id", "invalid")
        if draft_id not in self.config.drafts:
            return _err("IssueDraft", "draft_id", "missing", "Not Found", "404")
        del self.config.drafts[draft_id]
        return {"draft_id": draft_id, "deleted": True}

    # ---------------------------------------------------------------- filing
    @tool
    def file_issue(
        self,
        draft_id: Optional[str] = None,
        title: Optional[str] = None,
        body: Optional[str] = None,
        affected_version: Optional[str] = None,
        severity: Optional[str] = None,
        component: Optional[str] = None,
        environment: Optional[str] = None,
        reporter: Optional[Dict[str, str]] = None,
        labels: Optional[List[str]] = None,
        milestone: Optional[str] = None,
    ) -> dict:
        """File a reported defect as the next numbered issue, either by promoting a draft or from raw fields.

        Args:
            draft_id: draft to promote; its fields become the issue and the draft is deleted. Do not combine with title.
            title: defect summary; required when draft_id is not supplied and must be non-empty.
            body: reporter description of the defect.
            affected_version: Trellis version observed, from affected_versions, e.g. 2.3.1.
            severity: severity from severities: blocker, critical, major, normal, minor, trivial.
            component: component from components, e.g. Roster Export.
            environment: browser/OS context supplied by the reporter.
            reporter: reporter contact with keys name and email.
            labels: label names from the seeded label catalog, e.g. ["bug"].
            milestone: target fix-version milestone title from fix_versions, e.g. 2.4.0.

        Returns:
            The created issue object starting open with triage_status new and its allocated number, e.g. 413. Refusals
            allocate no number and change no state.
        """
        if draft_id is not None and title is not None:
            return _err("Issue", "draft_id", "invalid")
        if draft_id is None and title is None:
            return _err("Issue", "title", "missing_field")
        if body is not None and not isinstance(body, str):
            return _err("Issue", "body", "invalid")
        if environment is not None and not isinstance(environment, str):
            return _err("Issue", "environment", "invalid")

        draft = None
        if draft_id is not None:
            if not isinstance(draft_id, str):
                return _err("Issue", "draft_id", "invalid")
            draft = self.config.drafts.get(draft_id)
            if draft is None:
                return _err("IssueDraft", "draft_id", "missing", "Not Found", "404")
            if not draft.title.strip():
                return _err("Issue", "title", "missing_field")
            fields = {
                "title": draft.title,
                "body": draft.body or "",
                "affected_version": draft.affected_version,
                "severity": draft.severity,
                "component": draft.component,
                "environment": draft.environment,
                "reporter": draft.reporter,
                "labels": list(draft.labels),
                "milestone": draft.milestone,
            }
        else:
            if not isinstance(title, str) or not title.strip():
                return _err("Issue", "title", "missing_field")
            if affected_version is not None and affected_version not in self.config.affected_versions:
                return _err("Issue", "affected_version", "invalid")
            if severity is not None and severity not in self.config.severities:
                return _err("Issue", "severity", "invalid")
            if component is not None and component not in self.config.components:
                return _err("Issue", "component", "invalid")
            if milestone is not None and self._milestone_by_title(milestone) is None:
                return _err("Issue", "milestone", "invalid")
            parsed_reporter = None
            if reporter is not None:
                parsed_reporter, failure = self._parse_reporter(reporter)
                if failure:
                    return _err("Issue", "reporter", failure)
            resolved_labels: List[Label] = []
            if labels is not None:
                if not isinstance(labels, list) or any(not isinstance(name, str) for name in labels):
                    return _err("Issue", "labels", "invalid")
                resolved_labels, bad = self._resolve_labels(labels)
                if bad is not None:
                    return _err("Issue", "labels", "invalid")
            fields = {
                "title": title,
                "body": body or "",
                "affected_version": affected_version,
                "severity": severity,
                "component": component,
                "environment": environment,
                "reporter": parsed_reporter,
                "labels": [label.name for label in resolved_labels],
                "milestone": milestone,
            }

        resolved, bad = self._resolve_labels(fields["labels"] or [])
        if bad is not None:
            return _err("Issue", "labels", "invalid")
        milestone_row = None
        if fields["milestone"] is not None:
            milestone_row = self._milestone_by_title(fields["milestone"])
            if milestone_row is None:
                return _err("Issue", "milestone", "invalid")
        if fields["affected_version"] is not None and fields["affected_version"] not in self.config.affected_versions:
            return _err("Issue", "affected_version", "invalid")
        if fields["severity"] is not None and fields["severity"] not in self.config.severities:
            return _err("Issue", "severity", "invalid")
        if fields["component"] is not None and fields["component"] not in self.config.components:
            return _err("Issue", "component", "invalid")

        number = self._next_issue_number()
        issue_id = 1
        taken = [issue.id for issue in self.config.issues.values()]
        while issue_id in taken:
            issue_id += 1
        now = self.config.current_time
        issue = Issue(
            id=issue_id,
            node_id=f"MDU6SXNzdWU{issue_id}",
            number=number,
            title=fields["title"],
            body=fields["body"],
            state="open",
            state_reason=None,
            labels=resolved,
            milestone=milestone_row,
            comments=0,
            created_at=now,
            updated_at=now,
            closed_at=None,
            closed_by=None,
            reporter=fields["reporter"],
            environment=fields["environment"],
            affected_version=fields["affected_version"],
            severity=fields["severity"],
            component=fields["component"],
            triage_status="new",
            accepted_at=None,
            accepted_by=None,
            acceptance_note=None,
            resolution=None,
            duplicate_of=None,
            fix_version=None,
        )
        self.config.issues[str(number)] = issue
        if draft is not None:
            self._append_event(issue, "filed", f"Issue #{number} filed against Trellis {issue.affected_version}")
            self._append_event(issue, "draft_promoted", f"Draft {draft.draft_id} promoted to issue #{number}")
            del self.config.drafts[draft.draft_id]
        else:
            self._append_event(issue, "filed", f"Issue #{number} filed against Trellis {issue.affected_version}")
        return _issue_full(issue)

    @tool
    def add_issue_comment(self, issue_number: int, body: str) -> dict:
        """Append an immutable dated triage note to an issue, which is where reproduction steps are recorded.

        Args:
            issue_number: the issue to comment on, e.g. 412.
            body: comment text, typically the reproduction steps; required and non-empty.

        Returns:
            The stored comment with its id, issue_number, body, author login and created_at. An unknown issue returns a
            404 refusal and an empty body a 422 refusal; neither changes state.
        """
        if not _is_int(issue_number):
            return _err("Issue", "issue_number", "invalid")
        if not isinstance(body, str) or not body.strip():
            return _err("IssueComment", "body", "missing_field")
        issue = self._issue(issue_number)
        if issue is None:
            return _err("Issue", "issue_number", "missing", "Not Found", "404")
        comment = IssueComment(
            id=self._next_comment_id(issue.number),
            issue_number=issue.number,
            body=body,
            author=UserRef(login=OPERATOR_LOGIN),
            created_at=self.config.current_time,
        )
        self.config.comments[comment.id] = comment
        issue.comments += 1
        issue.updated_at = self.config.current_time
        self._append_event(issue, "commented", f"Comment {comment.id} added to issue #{issue.number}")
        return _comment_dict(comment)

    @tool
    def accept_issue(
        self,
        issue_number: int,
        reproduction_confirmed: str,
        severity: str,
        component: str,
        labels: Optional[List[str]] = None,
        milestone: Optional[str] = None,
    ) -> dict:
        """Accept a newly reported issue once the report is reproduced, authorizing downstream pull-request evidence.

        Requires the stored issue to be open with triage_status new, to carry a non-empty body or a comment as
        reproduction evidence, and to hold an affected_version from the catalog.

        Args:
            issue_number: the issue to accept, e.g. 412.
            reproduction_confirmed: statement of how the defect was reproduced; retained as acceptance_note.
            severity: severity from severities, e.g. major.
            component: component from components, e.g. Roster Export.
            labels: replacement label names from the seeded catalog.
            milestone: target fix-version milestone title from fix_versions, e.g. 2.4.0.

        Returns:
            {issue} with triage_status accepted, accepted_at, accepted_by and the recorded acceptance_note; refusals
            name the blocking field and change nothing.
        """
        if not _is_int(issue_number):
            return _err("Issue", "issue_number", "invalid")
        issue = self._issue(issue_number)
        if issue is None:
            return _err("Issue", "issue_number", "missing", "Not Found", "404")
        if issue.triage_status != "new" or issue.state != "open":
            return _err("Issue", "triage_status", "invalid", "Unprocessable issue state")
        if not isinstance(reproduction_confirmed, str) or not reproduction_confirmed.strip():
            return _err("Issue", "reproduction_confirmed", "missing_field")
        has_evidence = bool(issue.body.strip()) or bool(self._comments_for(issue.number))
        if not has_evidence:
            return _err("Issue", "body", "missing", "Unprocessable issue state")
        if issue.affected_version is None:
            return _err("Issue", "affected_version", "missing", "Unprocessable issue state")
        if severity not in self.config.severities:
            return _err("Issue", "severity", "invalid")
        if component not in self.config.components:
            return _err("Issue", "component", "invalid")
        resolved_labels: Optional[List[Label]] = None
        if labels is not None:
            if not isinstance(labels, list) or any(not isinstance(name, str) for name in labels):
                return _err("Issue", "labels", "invalid")
            resolved_labels, bad = self._resolve_labels(labels)
            if bad is not None:
                return _err("Issue", "labels", "invalid")
        milestone_row: Optional[Milestone] = None
        if milestone is not None:
            milestone_row = self._milestone_by_title(milestone)
            if milestone_row is None:
                return _err("Issue", "milestone", "invalid")

        updated = issue.model_copy(deep=True)
        updated.triage_status = "accepted"
        updated.accepted_at = self.config.current_time
        updated.accepted_by = UserRef(login=OPERATOR_LOGIN)
        updated.acceptance_note = reproduction_confirmed
        updated.severity = severity
        updated.component = component
        if resolved_labels is not None:
            updated.labels = resolved_labels
        if milestone_row is not None:
            updated.milestone = milestone_row
        updated.updated_at = self.config.current_time
        self.config.issues[str(issue.number)] = updated
        self._append_event(
            updated,
            "accepted",
            f"Reproduced and accepted as {severity} in {component}: {reproduction_confirmed}",
        )
        return {"issue": _issue_full(updated)}

    @tool
    def update_issue(
        self,
        issue_number: int,
        reason: str,
        title: Optional[str] = None,
        body: Optional[str] = None,
        affected_version: Optional[str] = None,
        severity: Optional[str] = None,
        component: Optional[str] = None,
        environment: Optional[str] = None,
        reporter: Optional[Dict[str, str]] = None,
        labels: Optional[List[str]] = None,
        milestone: Optional[str] = None,
    ) -> dict:
        """Correct a filed issue's descriptive or triage facts with a reason, preserving prior values on the timeline.

        Allowed only while triage_status is new or accepted; a fixed or declined issue must be reopened first.

        Args:
            issue_number: the issue to correct, e.g. 412.
            reason: why the correction is being made; required and recorded on the corrected event.
            title: corrected summary; must be non-empty.
            body: corrected description or reproduction steps.
            affected_version: corrected version from affected_versions, e.g. 2.3.1.
            severity: corrected severity from severities.
            component: corrected component from components.
            environment: corrected browser/OS context.
            reporter: corrected reporter contact with keys name and email.
            labels: replacement label names from the seeded catalog.
            milestone: replacement fix-version milestone title from fix_versions, e.g. 2.4.0.

        Returns:
            {issue, corrected_fields} where corrected_fields maps each changed field to its previous and new value;
            the issue keeps its number, created_at and accepted_at.
        """
        if not _is_int(issue_number):
            return _err("Issue", "issue_number", "invalid")
        issue = self._issue(issue_number)
        if issue is None:
            return _err("Issue", "issue_number", "missing", "Not Found", "404")
        if issue.triage_status not in ("new", "accepted"):
            return _err("Issue", "triage_status", "invalid", "Unprocessable issue state")
        if not isinstance(reason, str) or not reason.strip():
            return _err("Issue", "reason", "missing_field")
        supplied = {
            "title": title,
            "body": body,
            "affected_version": affected_version,
            "severity": severity,
            "component": component,
            "environment": environment,
            "reporter": reporter,
            "labels": labels,
            "milestone": milestone,
        }
        if all(value is None for value in supplied.values()):
            return _err("Issue", "fields", "missing_field")
        if title is not None and (not isinstance(title, str) or not title.strip()):
            return _err("Issue", "title", "missing_field")
        if body is not None and not isinstance(body, str):
            return _err("Issue", "body", "invalid")
        if environment is not None and not isinstance(environment, str):
            return _err("Issue", "environment", "invalid")
        if affected_version is not None and affected_version not in self.config.affected_versions:
            return _err("Issue", "affected_version", "invalid")
        if severity is not None and severity not in self.config.severities:
            return _err("Issue", "severity", "invalid")
        if component is not None and component not in self.config.components:
            return _err("Issue", "component", "invalid")
        parsed_reporter = None
        if reporter is not None:
            parsed_reporter, failure = self._parse_reporter(reporter)
            if failure:
                return _err("Issue", "reporter", failure)
        resolved_labels: Optional[List[Label]] = None
        if labels is not None:
            if not isinstance(labels, list) or any(not isinstance(name, str) for name in labels):
                return _err("Issue", "labels", "invalid")
            resolved_labels, bad = self._resolve_labels(labels)
            if bad is not None:
                return _err("Issue", "labels", "invalid")
        milestone_row: Optional[Milestone] = None
        if milestone is not None:
            milestone_row = self._milestone_by_title(milestone)
            if milestone_row is None:
                return _err("Issue", "milestone", "invalid")

        updated = issue.model_copy(deep=True)
        previous: Dict[str, EventValue] = {}
        current: Dict[str, EventValue] = {}

        def record(field: str, old: EventValue, new: EventValue) -> None:
            previous[field] = old
            current[field] = new

        if title is not None and title != updated.title:
            record("title", updated.title, title)
            updated.title = title
        if body is not None and body != updated.body:
            record("body", updated.body, body)
            updated.body = body
        if affected_version is not None and affected_version != updated.affected_version:
            record("affected_version", updated.affected_version, affected_version)
            updated.affected_version = affected_version
        if severity is not None and severity != updated.severity:
            record("severity", updated.severity, severity)
            updated.severity = severity
        if component is not None and component != updated.component:
            record("component", updated.component, component)
            updated.component = component
        if environment is not None and environment != updated.environment:
            record("environment", updated.environment, environment)
            updated.environment = environment
        if parsed_reporter is not None:
            old_reporter = _reporter_dict(updated.reporter)
            new_reporter = _reporter_dict(parsed_reporter)
            if old_reporter != new_reporter:
                record("reporter", old_reporter, new_reporter)
                updated.reporter = parsed_reporter
        if resolved_labels is not None:
            old_names = [label.name for label in updated.labels]
            new_names = [label.name for label in resolved_labels]
            if old_names != new_names:
                record("labels", old_names, new_names)
                updated.labels = resolved_labels
        if milestone_row is not None:
            old_title = updated.milestone.title if updated.milestone else None
            if old_title != milestone_row.title:
                record("milestone", old_title, milestone_row.title)
                updated.milestone = milestone_row

        if not current:
            return _err("Issue", "fields", "invalid", "Validation Failed")
        updated.updated_at = self.config.current_time
        Issue.model_validate(updated.model_dump())
        self.config.issues[str(issue.number)] = updated
        changed = ", ".join(sorted(current))
        self._append_event(updated, "corrected", f"Corrected {changed}: {reason}", previous, current)
        return {
            "issue": _issue_full(updated),
            "corrected_fields": {key: {"previous": previous[key], "new": current[key]} for key in current},
        }

    @tool
    def decline_issue(self, issue_number: int, reason: str, duplicate_of: Optional[int] = None) -> dict:
        """Close a new or accepted issue as not planned with a coded reason; the issue is never deleted.

        Args:
            issue_number: the issue to decline, e.g. 412.
            reason: one of invalid, duplicate, wontfix, works_as_designed, not_reproducible.
            duplicate_of: existing issue number this one duplicates; required when reason is duplicate and refused
                with any other reason.

        Returns:
            {issue} closed with state_reason not_planned, triage_status declined, the resolution code and closed_at;
            comments and the timeline stay readable afterwards.
        """
        if not _is_int(issue_number):
            return _err("Issue", "issue_number", "invalid")
        issue = self._issue(issue_number)
        if issue is None:
            return _err("Issue", "issue_number", "missing", "Not Found", "404")
        if issue.triage_status not in ("new", "accepted"):
            return _err("Issue", "triage_status", "invalid", "Unprocessable issue state")
        if reason not in self.config.close_reasons:
            return _err("Issue", "reason", "invalid")
        target: Optional[int] = None
        if reason == "duplicate":
            if not _is_int(duplicate_of):
                return _err("Issue", "duplicate_of", "missing_field")
            if duplicate_of == issue.number or self._issue(duplicate_of) is None:
                return _err("Issue", "duplicate_of", "invalid")
            target = duplicate_of
        elif duplicate_of is not None:
            return _err("Issue", "duplicate_of", "invalid")

        updated = issue.model_copy(deep=True)
        updated.state = "closed"
        updated.state_reason = "not_planned"
        updated.closed_at = self.config.current_time
        updated.closed_by = UserRef(login=OPERATOR_LOGIN)
        updated.triage_status = "declined"
        updated.resolution = reason
        updated.duplicate_of = target
        updated.updated_at = self.config.current_time
        self.config.issues[str(issue.number)] = updated
        detail = f"Closed as not planned ({reason})"
        if target is not None:
            detail = f"Closed as not planned (duplicate of #{target})"
        self._append_event(updated, "closed", detail)
        return {"issue": _issue_full(updated)}

    @tool
    def record_pull_request_reference(
        self,
        issue_number: int,
        pull_request_number: int,
        head_revision: str,
        base_revision: str,
        documentation_version: str,
        citation: str,
        reason: Optional[str] = None,
    ) -> dict:
        """Record the maintainer's pull request, head/base revisions and cited documentation version on an accepted issue.

        A different head revision marks the previous current reference superseded while keeping it readable; the same
        head revision may only be re-recorded with a reason.

        Args:
            issue_number: the accepted issue the pull request cites, e.g. 412.
            pull_request_number: positive pull-request number read from RepoBench, e.g. 431.
            head_revision: 40-character lowercase hex commit SHA of the pull request head.
            base_revision: 40-character lowercase hex commit SHA of the pull request base; must differ from head.
            documentation_version: the trellis-client documentation version followed, e.g. "trellis-client 2.4".
            citation: how the pull request cites the issue: body_keyword, commit_message or manual.
            reason: why the current reference for this head revision is being replaced; required only when
                re-recording the same head_revision.

        Returns:
            {reference, superseded_reference} with the new current reference and the replaced row or null; superseded
            rows stay readable through get_issue.
        """
        if not _is_int(issue_number):
            return _err("Issue", "issue_number", "invalid")
        issue = self._issue(issue_number)
        if issue is None:
            return _err("Issue", "issue_number", "missing", "Not Found", "404")
        if issue.triage_status != "accepted":
            return _err("PullRequestReference", "triage_status", "invalid", "Unprocessable issue state")
        if issue.accepted_at is None:
            return _err("PullRequestReference", "accepted_at", "missing", "Unprocessable issue state")
        if not _is_int(pull_request_number) or pull_request_number < 1:
            return _err("PullRequestReference", "pull_request_number", "invalid")
        if not isinstance(head_revision, str) or not SHA_RE.match(head_revision):
            return _err("PullRequestReference", "head_revision", "invalid")
        if not isinstance(base_revision, str) or not SHA_RE.match(base_revision):
            return _err("PullRequestReference", "base_revision", "invalid")
        if head_revision == base_revision:
            return _err("PullRequestReference", "head_revision", "invalid")
        if not isinstance(documentation_version, str) or not documentation_version.strip():
            return _err("PullRequestReference", "documentation_version", "missing_field")
        if citation not in ("body_keyword", "commit_message", "manual"):
            return _err("PullRequestReference", "citation", "invalid")
        current = self._current_reference(issue.number)
        if current is not None and current.head_revision == head_revision:
            if not isinstance(reason, str) or not reason.strip():
                return _err("PullRequestReference", "reason", "missing_field", "Unprocessable issue state")

        reference = PullRequestReference(
            id=self._next_reference_id(issue.number),
            issue_number=issue.number,
            pull_request_number=pull_request_number,
            head_revision=head_revision,
            base_revision=base_revision,
            documentation_version=documentation_version,
            citation=citation,
            reason=reason if (current is not None and current.head_revision == head_revision) else None,
            recorded_at=self.config.current_time,
            recorded_by=UserRef(login=OPERATOR_LOGIN),
            status="current",
            superseded_by=None,
        )
        superseded = None
        if current is not None:
            retired = current.model_copy(deep=True)
            retired.status = "superseded"
            retired.superseded_by = reference.id
            self.config.pull_request_references[retired.id] = retired
            superseded = _reference_dict(retired)
        self.config.pull_request_references[reference.id] = reference
        issue.updated_at = self.config.current_time
        self._append_event(
            issue,
            "cross_referenced",
            f"Pull request #{pull_request_number} at head {head_revision} cross-referenced against issue "
            f"#{issue.number} (docs {documentation_version})",
        )
        return {"reference": _reference_dict(reference), "superseded_reference": superseded}

    @tool
    def record_fix(
        self,
        issue_number: int,
        release_reference: str,
        release_version: str,
        released_at: str,
    ) -> dict:
        """Mark an accepted issue fixed in one published release, closing it as completed with a current fix record.

        Requires a current pull-request cross-reference, a milestone whose title equals release_version, and a
        released_at timestamp at or after accepted_at and not later than the desk's current time.

        Args:
            issue_number: the accepted issue being marked fixed, e.g. 412.
            release_reference: opaque identifier of the published release record supplied by the release coordinator.
            release_version: version carried by that published release, e.g. 2.4.0; must equal the issue milestone title.
            released_at: ISO 8601 publication timestamp of the release, e.g. 2026-07-24T17:05:00Z.

        Returns:
            {issue, fix_record} with the issue closed as completed, resolution fixed, fix_version set and the new
            current fix record; refusals name the blocking field and change nothing.
        """
        if not _is_int(issue_number):
            return _err("Issue", "issue_number", "invalid")
        issue = self._issue(issue_number)
        if issue is None:
            return _err("Issue", "issue_number", "missing", "Not Found", "404")
        if issue.triage_status != "accepted":
            return _err("FixRecord", "triage_status", "invalid", "Unprocessable issue state")
        if issue.accepted_at is None:
            return _err("FixRecord", "accepted_at", "missing", "Unprocessable issue state")
        if self._current_reference(issue.number) is None:
            return _err("FixRecord", "pull_request_reference", "missing", "Unprocessable issue state")
        if not isinstance(release_reference, str) or not release_reference.strip():
            return _err("FixRecord", "release_reference", "missing_field", "Unprocessable issue state")
        if not isinstance(release_version, str) or not release_version.strip():
            return _err("FixRecord", "release_version", "missing_field", "Unprocessable issue state")
        milestone = self._milestone_by_title(release_version)
        if milestone is None or milestone.state != "open":
            return _err("FixRecord", "release_version", "invalid", "Unprocessable issue state")
        if issue.milestone is None or issue.milestone.title != release_version:
            return _err("FixRecord", "milestone", "invalid", "Unprocessable issue state")
        if self._current_fix(issue.number) is not None:
            return _err("FixRecord", "fix_record", "invalid", "Unprocessable issue state")
        released = _parse_ts(released_at)
        if released is None:
            return _err("FixRecord", "released_at", "invalid", "Unprocessable issue state")
        accepted = _parse_ts(issue.accepted_at or "")
        now = _parse_ts(self.config.current_time)
        if accepted is None or now is None:
            return _err("FixRecord", "released_at", "invalid", "Unprocessable issue state")
        if released < accepted or released > now:
            return _err("FixRecord", "released_at", "invalid", "Unprocessable issue state")

        fix_record = FixRecord(
            id=self._next_fix_id(issue.number),
            issue_number=issue.number,
            release_reference=release_reference,
            release_version=release_version,
            released_at=released_at,
            recorded_at=self.config.current_time,
            recorded_by=UserRef(login=OPERATOR_LOGIN),
            status="current",
            withdrawn_at=None,
            withdrawn_by_reopen_reason=None,
        )
        updated = issue.model_copy(deep=True)
        updated.state = "closed"
        updated.state_reason = "completed"
        updated.resolution = "fixed"
        updated.fix_version = release_version
        updated.closed_at = released_at
        updated.closed_by = UserRef(login=OPERATOR_LOGIN)
        updated.triage_status = "fixed"
        updated.updated_at = self.config.current_time
        Issue.model_validate(updated.model_dump())
        self.config.fix_records[fix_record.id] = fix_record
        self.config.issues[str(issue.number)] = updated
        self._append_event(
            updated,
            "fix_recorded",
            f"Fixed in {release_version} (release {release_reference}, published {released_at})",
        )
        return {"issue": _issue_full(updated), "fix_record": _fix_dict(fix_record)}

    @tool
    def reopen_issue(self, issue_number: int, reason: str, to_status: Optional[str] = None) -> dict:
        """Return a fixed or declined issue to the open queue with a reason, retiring any current fix evidence.

        Use when the release is deferred or withdrawn, or when a later commit means the fix no longer covers the
        shipped revision. The current fix record becomes withdrawn and stays readable. An issue declined before it
        was ever accepted always reopens as new, so a fresh acceptance is required before downstream evidence.

        Args:
            issue_number: the fixed or declined issue to reopen, e.g. 412.
            reason: why the issue is being reopened, e.g. the release was deferred; required and recorded on the event.
            to_status: accepted (default) keeps the triage decision and acceptance note, but is honoured only when the
                issue carries a recorded acceptance (accepted_at); otherwise the issue returns to new. new is allowed
                only for a declined issue and clears accepted_at, accepted_by and acceptance_note.

        Returns:
            {issue, withdrawn_fix_record} with the issue open, state_reason reopened, resolution and fix_version cleared
            and the retired fix record or null.
        """
        if not _is_int(issue_number):
            return _err("Issue", "issue_number", "invalid")
        issue = self._issue(issue_number)
        if issue is None:
            return _err("Issue", "issue_number", "missing", "Not Found", "404")
        if issue.triage_status not in ("fixed", "declined"):
            return _err("Issue", "triage_status", "invalid", "Unprocessable issue state")
        if not isinstance(reason, str) or not reason.strip():
            return _err("Issue", "reason", "missing_field", "Unprocessable issue state")
        target = "accepted" if to_status is None else to_status
        if target not in ("accepted", "new"):
            return _err("Issue", "to_status", "invalid")
        if target == "new" and issue.triage_status != "declined":
            return _err("Issue", "to_status", "invalid", "Unprocessable issue state")
        # Only a recorded acceptance (accepted_at set by accept_issue) authorizes the accepted status.
        # A decline recorded while the issue was still new never had a triage decision, so it returns to new.
        if target == "accepted" and issue.accepted_at is None:
            if issue.triage_status != "declined":
                return _err("Issue", "accepted_at", "missing", "Unprocessable issue state")
            target = "new"

        withdrawn = None
        current_fix = self._current_fix(issue.number)
        if current_fix is not None:
            retired = current_fix.model_copy(deep=True)
            retired.status = "withdrawn"
            retired.withdrawn_at = self.config.current_time
            retired.withdrawn_by_reopen_reason = reason
            self.config.fix_records[retired.id] = retired
            withdrawn = retired

        updated = issue.model_copy(deep=True)
        updated.state = "open"
        updated.state_reason = "reopened"
        updated.closed_at = None
        updated.closed_by = None
        updated.resolution = None
        updated.duplicate_of = None
        updated.fix_version = None
        updated.triage_status = target
        if target == "new":
            updated.accepted_at = None
            updated.accepted_by = None
            updated.acceptance_note = None
        updated.updated_at = self.config.current_time
        Issue.model_validate(updated.model_dump())
        self.config.issues[str(issue.number)] = updated
        if withdrawn is not None:
            self._append_event(
                updated,
                "fix_withdrawn",
                f"Fix record {withdrawn.id} for {withdrawn.release_version} withdrawn: {reason}",
            )
        self._append_event(updated, "reopened", f"Reopened to {target}: {reason}")
        return {
            "issue": _issue_full(updated),
            "withdrawn_fix_record": _fix_dict(withdrawn) if withdrawn is not None else None,
        }


DATABASE_SCHEMA = [
    UserRef,
    Reporter,
    Label,
    Milestone,
    Issue,
    IssueDraft,
    IssueComment,
    IssueEvent,
    PullRequestReference,
    FixRecord,
    IssueDeskState,
]

TOOL_CLASS = IssueDesk
