"""
GitHub Issues API Environment — Pydantic v2 schema + tool class.

A faithful reproduction of GitHub's REST API for issue tracking within
repositories.  Supports issues, comments, labels, milestones, assignees
and events with a defined state machine and audit trail.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from pydantic import BaseModel, Field, model_validator
from src.utils.decorator import tool


# ──────────────────────────────────────────────────────────────────────
# Database Schema – Pydantic v2 models
# ──────────────────────────────────────────────────────────────────────

class User(BaseModel):
    """Reference to a GitHub user account."""
    login: str = Field(..., description="Username")
    id: int = Field(..., ge=0, description="Unique user identifier")
    type: str = Field(default="User", pattern=r"^(User|Organization)$",
                      description="Account type")
    site_admin: bool = Field(default=False, description="Whether user is a site admin")


class Label(BaseModel):
    """A categorical tag scoped to a repository."""
    id: int = Field(..., ge=0, description="Unique label identifier")
    name: str = Field(..., min_length=1, max_length=100, description="Label name (can include emoji)")
    color: str = Field(..., pattern=r"^[0-9a-fA-F]{6}$", description="Hex color code without #")
    description: Optional[str] = Field(default=None, max_length=100, description="Short description")
    default: bool = Field(default=False, description="Whether this is a default label")


class PinInfo(BaseModel):
    """Pin metadata for a pinned comment."""
    pinned_at: str = Field(..., description="ISO 8601 timestamp when pinned")
    pinned_by: User = Field(..., description="User who pinned the comment")


class IssueComment(BaseModel):
    """A comment on an issue."""
    id: int = Field(..., ge=0, description="Unique comment identifier")
    body: str = Field(..., max_length=65536, description="Markdown body")
    user: User = Field(..., description="Author of the comment")
    created_at: str = Field(..., description="When the comment was created (ISO 8601)")
    updated_at: str = Field(..., description="When the comment was last updated (ISO 8601)")
    issue_url: str = Field(..., description="API URL of parent issue")
    html_url: str = Field(..., description="HTML URL of the comment")
    author_association: str = Field(
        ...,
        pattern=r"^(COLLABORATOR|CONTRIBUTOR|FIRST_TIMER|FIRST_TIME_CONTRIBUTOR|MANNEQUIN|MEMBER|NONE|OWNER)$",
        description="Author's relationship to the repo",
    )
    pin: Optional[PinInfo] = Field(default=None, description="Pin metadata if pinned")


class Milestone(BaseModel):
    """A dated target that groups issues together."""
    id: int = Field(..., ge=0, description="Unique milestone identifier")
    number: int = Field(..., ge=1, description="Auto-incrementing milestone number per repo")
    title: str = Field(..., min_length=1, max_length=255, description="Milestone title")
    description: Optional[str] = Field(default=None, max_length=1000, description="Description")
    state: str = Field(default="open", pattern=r"^(open|closed)$", description="Milestone state")
    due_on: Optional[str] = Field(default=None, description="Due date (ISO 8601)")
    creator: User = Field(..., description="User who created the milestone")
    open_issues: int = Field(default=0, ge=0, description="Count of open issues")
    closed_issues: int = Field(default=0, ge=0, description="Count of closed issues")
    created_at: str = Field(..., description="When created (ISO 8601)")
    updated_at: str = Field(..., description="When last updated (ISO 8601)")
    closed_at: Optional[str] = Field(default=None, description="When closed (ISO 8601)")


class Issue(BaseModel):
    """A tracked item — bug, feature, task, or discussion point."""
    id: int = Field(..., ge=0, description="Unique issue identifier")
    number: int = Field(..., ge=1, description="Sequential per-repo issue number")
    title: str = Field(..., min_length=1, max_length=4096, description="Issue title")
    body: Optional[str] = Field(default=None, max_length=65536, description="Markdown body content")
    state: str = Field(default="open", pattern=r"^(open|closed)$", description="Issue state")
    state_reason: Optional[str] = Field(
        default=None,
        pattern=r"^(completed|reopened|not_planned|duplicate|null)?$",
        description="Reason for state change",
    )
    locked: bool = Field(default=False, description="Whether conversation is locked")
    active_lock_reason: Optional[str] = Field(
        default=None,
        pattern=r"^(off_topic|too_heated|resolved|spam)?$",
        description="Reason conversation was locked",
    )
    labels: List[Label] = Field(default=[], description="Labels applied to this issue")
    assignees: List[User] = Field(default=[], description="Users assigned (max 10)")
    milestone: Optional[Milestone] = Field(default=None, description="Milestone this issue belongs to")
    comments: int = Field(default=0, ge=0, description="Count of comments")
    user: User = Field(..., description="Creator of the issue")
    closed_by: Optional[User] = Field(default=None, description="User who closed the issue")
    closed_at: Optional[str] = Field(default=None, description="When the issue was closed (ISO 8601)")
    created_at: str = Field(..., description="When the issue was created (ISO 8601)")
    updated_at: str = Field(..., description="When the issue was last updated (ISO 8601)")
    pinned_comment: Optional[IssueComment] = Field(default=None, description="Currently pinned comment")
    author_association: str = Field(
        ...,
        pattern=r"^(COLLABORATOR|CONTRIBUTOR|FIRST_TIMER|FIRST_TIME_CONTRIBUTOR|MANNEQUIN|MEMBER|NONE|OWNER)$",
        description="Author's relationship to the repo",
    )


class IssueEvent(BaseModel):
    """Immutable audit log entry recording an action on an issue."""
    id: int = Field(..., ge=0, description="Unique event identifier")
    event: str = Field(..., description="Event type")
    actor: User = Field(..., description="User who performed the action")
    commit_id: Optional[str] = Field(default=None, description="Related commit SHA")
    commit_url: Optional[str] = Field(default=None, description="URL to related commit")
    created_at: str = Field(..., description="When the event occurred (ISO 8601)")
    issue: Optional[Issue] = Field(default=None, description="Snapshot of the issue at event time")


class Repository(BaseModel):
    """Container that scopes all other entities."""
    id: int = Field(..., ge=0, description="Unique repository identifier")
    owner: str = Field(..., min_length=1, max_length=39, description="Account owner login")
    name: str = Field(
        ...,
        min_length=1,
        max_length=100,
        pattern=r"^[a-zA-Z0-9\-]+$",
        description="Repository name (alphanumeric + hyphens)",
    )
    full_name: str = Field(..., description="Computed as owner/name")
    description: Optional[str] = Field(default=None, max_length=350, description="Short description")
    private: bool = Field(default=False, description="Visibility flag")
    has_issues: bool = Field(default=True, description="Whether issues are enabled")
    html_url: str = Field(..., description="GitHub HTML URL")
    labels: Dict[str, Label] = Field(default={}, description="Labels in the repo, keyed by name (lowercased)")
    milestones: Dict[int, Milestone] = Field(default={}, description="Milestones, keyed by number")
    issues: Dict[int, Issue] = Field(default={}, description="Issues, keyed by number")
    comments: Dict[int, IssueComment] = Field(default={}, description="Comments, keyed by id")
    events: List[IssueEvent] = Field(default=[], description="All issue events for this repo")
    next_issue_number: int = Field(default=1, ge=1, description="Next issue number to assign")
    next_milestone_number: int = Field(default=1, ge=1, description="Next milestone number to assign")
    next_event_id: int = Field(default=1, ge=1, description="Next event ID to assign")
    collaborators: List[str] = Field(default=[], description="Usernames of collaborators who can be assignees")

    @model_validator(mode="before")
    @classmethod
    def _pre_seed_labels(cls, data: dict) -> dict:
        """Pre-seed the nine default labels when not already present."""
        if "labels" not in data or not data.get("labels"):
            default_labels = [
                ("bug", "d73a4a", "Something isn't working"),
                ("documentation", "0075ca", "Improvements or additions to documentation"),
                ("duplicate", "cfd3d7", "This issue or pull request already exists"),
                ("enhancement", "a2eeef", "New feature or request"),
                ("good first issue", "7057ff", "Good for newcomers"),
                ("help wanted", "008672", "Extra attention is needed"),
                ("invalid", "e4e669", "This doesn't seem right"),
                ("question", "d876e3", "Further information is requested"),
                ("wontfix", "ffffff", "This will not be worked on"),
            ]
            labels = {}
            label_id = 1
            for name, color, desc in default_labels:
                lbl = Label(
                    id=label_id,
                    name=name,
                    color=color,
                    description=desc,
                    default=True,
                )
                labels[name.lower()] = lbl
                label_id += 1
            data["labels"] = labels
        return data


class GitHubScenario(BaseModel):
    """Top-level scenario model holding the complete GitHub state."""
    current_time: str = Field(
        default="2024-01-01T00:00:00Z",
        description="Current time as ISO-8601 UTC string",
    )
    repositories: Dict[str, Repository] = Field(
        default={},
        description="Repositories, keyed by full_name (owner/name)",
    )
    next_repo_id: int = Field(default=1, ge=1, description="Next repository ID to assign")
    next_issue_id: int = Field(default=1, ge=1, description="Next global issue ID to assign")
    next_comment_id: int = Field(default=1, ge=1, description="Next global comment ID to assign")
    next_milestone_id: int = Field(default=1, ge=1, description="Next global milestone ID to assign")
    next_user_id: int = Field(default=1, ge=1, description="Next user ID to assign")
    authenticated_user: Optional[str] = Field(
        default=None,
        description="Login of the authenticated user performing actions",
    )


DATABASE_SCHEMA = [User, Label, PinInfo, IssueComment, Milestone, Issue, IssueEvent, Repository, GitHubScenario]


# ──────────────────────────────────────────────────────────────────────
# Internal error helpers
# ──────────────────────────────────────────────────────────────────────

class _EnvError(Exception):
    """Base class for environment errors."""
    def __init__(self, status: int, message: str):
        self.status = status
        self.message = message
        super().__init__(message)

    def to_dict(self) -> dict:
        return {"status": self.status, "message": self.message, "error": True}


class _NotFound(_EnvError):
    def __init__(self, message: str):
        super().__init__(404, message)


class _Gone(_EnvError):
    def __init__(self, message: str):
        super().__init__(410, message)


class _Forbidden(_EnvError):
    def __init__(self, message: str):
        super().__init__(403, message)


class _ValidationError(_EnvError):
    def __init__(self, message: str):
        super().__init__(422, message)


# ──────────────────────────────────────────────────────────────────────
# Environment Class
# ──────────────────────────────────────────────────────────────────────

class GitHubIssues:
    """GitHub Issues API environment – all state lives in self.config."""

    def __init__(self, config: dict):
        self.config = GitHubScenario(**config)

    # ── Helpers ──────────────────────────────────────────────────────

    def _repo(self, owner: str, repo: str) -> Repository:
        """Look up a repository by owner/name or raise _NotFound."""
        full = f"{owner}/{repo}"
        r = self.config.repositories.get(full)
        if r is None:
            raise _NotFound(f"Repository '{full}' not found")
        return r

    def _issue(self, repo: Repository, number: int) -> Issue:
        """Look up an issue by number, raising _NotFound if missing."""
        iss = repo.issues.get(number)
        if iss is None:
            raise _NotFound(f"Issue #{number} not found")
        return iss

    def _comment(self, repo: Repository, comment_id: int) -> IssueComment:
        """Look up a comment by id, raising _NotFound if missing."""
        c = repo.comments.get(comment_id)
        if c is None:
            raise _NotFound(f"Comment #{comment_id} not found")
        return c

    def _milestone_by_number(self, repo: Repository, number: int) -> Milestone:
        """Look up a milestone by number, raising _NotFound if missing."""
        m = repo.milestones.get(number)
        if m is None:
            raise _NotFound(f"Milestone #{number} not found")
        return m

    def _now(self) -> str:
        """Return the current timestamp from config."""
        return self.config.current_time

    def _auth_user(self) -> User:
        """Return the authenticated user, defaulting to 'octocat'."""
        login = self.config.authenticated_user
        if login is None:
            login = "octocat"
        return self._make_user(login)

    def _make_user(self, login: str) -> User:
        """Deterministically create a user reference from a login name."""
        uid = abs(hash(login)) % (2**31 - 1)
        if uid < 1:
            uid = 1
        return User(login=login, id=uid, type="User", site_admin=False)

    def _record_event(self, repo: Repository, event_type: str, actor: User,
                      issue_snapshot: Optional[Issue] = None) -> IssueEvent:
        """Create and record an IssueEvent, returning it."""
        eid = repo.next_event_id
        repo.next_event_id = eid + 1
        snapshot = issue_snapshot.model_copy(deep=True) if issue_snapshot else None
        event = IssueEvent(
            id=eid,
            event=event_type,
            actor=actor,
            created_at=self._now(),
            issue=snapshot,
        )
        repo.events.append(event)
        return event

    def _update_milestone_counts(self, repo: Repository, milestone_number: int):
        """Recalculate open_issues / closed_issues for a milestone."""
        m = repo.milestones.get(milestone_number)
        if m is None:
            return
        open_count = 0
        closed_count = 0
        for iss in repo.issues.values():
            if iss.milestone is not None and iss.milestone.number == milestone_number:
                if iss.state == "open":
                    open_count += 1
                else:
                    closed_count += 1
        m.open_issues = open_count
        m.closed_issues = closed_count
        m.updated_at = self._now()

    def _set_milestone_on_issue(self, repo: Repository, issue: Issue,
                                new_milestone_number: Optional[int], actor: User):
        """Set or clear the milestone on an issue, recording events.

        Args:
            new_milestone_number: None to clear, int to set (must exist in repo).
        """
        old_ms = issue.milestone
        old_num = old_ms.number if old_ms else None

        if new_milestone_number is None and old_num is not None:
            # Remove milestone
            issue.milestone = None
            issue.updated_at = self._now()
            snapshot = issue.model_copy(deep=True)
            self._record_event(repo, "demilestoned", actor, snapshot)
            self._update_milestone_counts(repo, old_num)
        elif new_milestone_number is not None and new_milestone_number != old_num:
            new_ms = repo.milestones.get(new_milestone_number)
            if new_ms is None:
                raise _ValidationError(f"Milestone #{new_milestone_number} not found")
            issue.milestone = new_ms
            issue.updated_at = self._now()
            snapshot = issue.model_copy(deep=True)
            self._record_event(repo, "milestoned", actor, snapshot)
            if old_num is not None:
                self._update_milestone_counts(repo, old_num)
            self._update_milestone_counts(repo, new_milestone_number)

    def _repo_labels_set(self, repo: Repository, label_names: List[str]) -> List[Label]:
        """Resolve label names to Label objects; raises _ValidationError if any missing."""
        resolved = []
        for name in label_names:
            key = name.lower()
            lbl = repo.labels.get(key)
            if lbl is None:
                raise _ValidationError(f"Label '{name}' not found in repository")
            resolved.append(lbl)
        return resolved

    def _set_labels_on_issue(self, repo: Repository, issue: Issue,
                             new_label_names: List[str], actor: User):
        """Replace labels, generating labeled/unlabeled events."""
        old_names = {lb.name.lower() for lb in issue.labels}
        new_labels = self._repo_labels_set(repo, new_label_names)
        new_names = {lb.name.lower() for lb in new_labels}

        # Events for removed labels
        for lb in list(issue.labels):
            if lb.name.lower() not in new_names:
                snapshot = issue.model_copy(deep=True)
                self._record_event(repo, "unlabeled", actor, snapshot)

        # Events for added labels
        for lb in new_labels:
            if lb.name.lower() not in old_names:
                snapshot = issue.model_copy(deep=True)
                self._record_event(repo, "labeled", actor, snapshot)

        issue.labels = new_labels
        issue.updated_at = self._now()

    def _set_assignees_on_issue(self, repo: Repository, issue: Issue,
                                usernames: List[str], actor: User):
        """Replace all assignees, silently ignoring invalid ones."""
        old_logins = {u.login for u in issue.assignees}

        # Filter to valid assignees (collaborators or owner)
        valid = []
        for username in usernames:
            if username in repo.collaborators or username == repo.owner:
                valid.append(username)

        # Build new assignee list, reusing existing User objects where possible
        new_assignees = []
        for username in valid:
            existing = next((u for u in issue.assignees if u.login == username), None)
            if existing:
                new_assignees.append(existing)
            else:
                new_assignees.append(self._make_user(username))

        if len(new_assignees) > 10:
            raise _ValidationError("Cannot have more than 10 assignees")

        new_logins = {u.login for u in new_assignees}

        # Unassigned events
        for old_u in issue.assignees:
            if old_u.login not in new_logins:
                snapshot = issue.model_copy(deep=True)
                self._record_event(repo, "unassigned", actor, snapshot)

        # Assigned events
        for new_u in new_assignees:
            if new_u.login not in old_logins:
                snapshot = issue.model_copy(deep=True)
                self._record_event(repo, "assigned", actor, snapshot)

        issue.assignees = new_assignees
        issue.updated_at = self._now()

    def _find_issue_for_comment(self, repo: Repository, comment: IssueComment) -> Optional[Issue]:
        """Find the parent issue for a given comment."""
        for iss in repo.issues.values():
            expected_url = f"https://api.github.com/repos/{repo.owner}/{repo.name}/issues/{iss.number}"
            if comment.issue_url == expected_url:
                return iss
        return None

    # ──────────────────────────────────────────────────────────────────
    # Issue Tools
    # ──────────────────────────────────────────────────────────────────

    @tool
    def create_issue(self, owner: str, repo: str, title: str,
                     body: Optional[str] = None,
                     assignees: Optional[List[str]] = None,
                     milestone: Optional[int] = None,
                     labels: Optional[List[str]] = None) -> dict:
        """Create a new issue in a repository.

        Args:
            owner: Repository owner login.
            repo: Repository name.
            title: Issue title (1-4096 chars).
            body: Markdown body (optional).
            assignees: List of usernames to assign (max 10).
            milestone: Milestone number to attach (null to omit).
            labels: Label names to apply (must exist in repo).

        Returns:
            The created Issue object as a dict (status 201).
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        if not repository.has_issues:
            return _Gone("Issues are disabled for this repository").to_dict()

        label_list = labels if labels else []
        assignee_list = assignees if assignees else []

        # Validate labels exist before creating the issue
        resolved_labels = []
        if label_list:
            try:
                resolved_labels = self._repo_labels_set(repository, label_list)
            except _ValidationError as e:
                return e.to_dict()

        # Validate assignee count
        if len(assignee_list) > 10:
            return _ValidationError("Cannot assign more than 10 users to an issue").to_dict()

        # Validate milestone
        resolved_milestone = None
        if milestone is not None:
            ms = repository.milestones.get(milestone)
            if ms is None:
                return _ValidationError(f"Milestone #{milestone} not found").to_dict()
            resolved_milestone = ms

        auth_user = self._auth_user()

        # Build the issue
        issue_id = self.config.next_issue_id
        self.config.next_issue_id = issue_id + 1

        issue_number = repository.next_issue_number
        repository.next_issue_number = issue_number + 1

        now = self._now()

        # Resolve assignees (silently ignore invalid)
        valid_assignees = []
        for username in assignee_list:
            if username in repository.collaborators or username == owner:
                valid_assignees.append(self._make_user(username))
        if len(valid_assignees) > 10:
            return _ValidationError("Cannot assign more than 10 users to an issue").to_dict()

        author_assoc = "OWNER" if auth_user.login == owner else "COLLABORATOR"

        issue = Issue(
            id=issue_id,
            number=issue_number,
            title=title,
            body=body,
            state="open",
            state_reason=None,
            locked=False,
            active_lock_reason=None,
            labels=resolved_labels,
            assignees=valid_assignees,
            milestone=resolved_milestone,
            comments=0,
            user=auth_user,
            closed_by=None,
            closed_at=None,
            created_at=now,
            updated_at=now,
            pinned_comment=None,
            author_association=author_assoc,
        )

        repository.issues[issue_number] = issue

        # Record opened event
        self._record_event(repository, "opened", auth_user, issue)

        # Update milestone counts
        if resolved_milestone is not None:
            self._update_milestone_counts(repository, resolved_milestone.number)

        return issue.model_dump()

    @tool
    def get_issue(self, owner: str, repo: str, issue_number: int) -> dict:
        """Retrieve a single issue by number.

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.

        Returns:
            The Issue as a dict (status 200).
        """
        try:
            repository = self._repo(owner, repo)
            issue = self._issue(repository, issue_number)
        except _NotFound as e:
            return e.to_dict()
        return issue.model_dump()

    @tool
    def update_issue(self, owner: str, repo: str, issue_number: int,
                     title: Optional[str] = None,
                     body: Optional[str] = None,
                     state: Optional[str] = None,
                     state_reason: Optional[str] = None,
                     milestone: int = -1,
                     labels: Optional[List[str]] = None,
                     assignees: Optional[List[str]] = None) -> dict:
        """Update an existing issue.

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.
            title: New title (if provided).
            body: New body (null to clear).
            state: 'open' or 'closed'.
            state_reason: Reason when closing: 'completed', 'not_planned', 'duplicate'.
            milestone: Milestone number to set (null/0 to remove). Default -1 = unchanged.
            labels: Replacement label names ([] to clear). Default None = unchanged.
            assignees: Replacement assignee usernames ([] to clear). Default None = unchanged.

        Returns:
            The updated Issue as a dict (status 200).
        """
        try:
            repository = self._repo(owner, repo)
            issue = self._issue(repository, issue_number)
        except _NotFound as e:
            return e.to_dict()

        auth_user = self._auth_user()
        now = self._now()
        old_state = issue.state

        # ── State transition ─────────────────────────────────────
        if state is not None and state != issue.state:
            if state == "closed":
                # open → closed
                reason = state_reason if state_reason is not None else "completed"
                if reason not in ("completed", "not_planned", "duplicate"):
                    return _ValidationError(f"Invalid state_reason: {reason}").to_dict()
                issue.state = "closed"
                issue.state_reason = reason
                issue.closed_at = now
                issue.closed_by = auth_user
                self._record_event(repository, "closed", auth_user, issue)
            elif state == "open":
                # closed → open
                issue.state = "open"
                issue.state_reason = "reopened"
                issue.closed_at = None
                issue.closed_by = None
                self._record_event(repository, "reopened", auth_user, issue)

        # ── Title ─────────────────────────────────────────────────
        if title is not None and title != issue.title:
            issue.title = title
            self._record_event(repository, "renamed", auth_user, issue)

        # ── Body ──────────────────────────────────────────────────
        if body is not None:
            issue.body = body  # None would mean "no change" per our convention,
            # but body is Optional[str] so body=None means "clear the body".
            # We use a sentinel: body=None is "not provided" for all non-state params.
            # Actually, body: Optional[str] = None means None is the default = "no change".
            # If caller explicitly passes null in JSON, it comes as None too.
            # We treat None as "no change" for body as well, since distinguishing
            # is impossible with the current signature. To clear body the caller
            # should pass an empty string or we need another approach.
            # The spec says body can be null to clear. We'll use "" to clear.

        # Actually, let me reconsider: body is Optional[str] = None.
        # If the agent doesn't pass body → body=None → unchanged.
        # If the agent passes body=null → body=None → also unchanged. This is a limitation.
        # But the spec says "New body (null to clear)". So we need null to clear.
        # With the current signature, we can't distinguish. Let me use "" to clear.
        # When body is "", we clear it. When body is None, unchanged.
        # When body is a non-empty string, set it.
        # Re-do body handling:
        if body is not None:
            if body == "":
                issue.body = None
            else:
                issue.body = body

        # ── Milestone ─────────────────────────────────────────────
        # milestone defaults to -1 (unchanged). 0 or None means "remove".
        if milestone != -1:
            try:
                ms_val: Optional[int] = None
                if milestone > 0:
                    ms_val = milestone
                self._set_milestone_on_issue(repository, issue, ms_val, auth_user)
            except _EnvError as e:
                return e.to_dict()

        # ── Labels ────────────────────────────────────────────────
        # labels defaults to None (unchanged). [] means "clear".
        if labels is not None:
            try:
                if len(labels) == 0:
                    # Clear all labels
                    for lb in list(issue.labels):
                        snapshot = issue.model_copy(deep=True)
                        self._record_event(repository, "unlabeled", auth_user, snapshot)
                    issue.labels = []
                else:
                    self._set_labels_on_issue(repository, issue, labels, auth_user)
            except _EnvError as e:
                return e.to_dict()

        # ── Assignees ─────────────────────────────────────────────
        # assignees defaults to None (unchanged). [] means "clear".
        if assignees is not None:
            try:
                if len(assignees) == 0:
                    # Clear all assignees
                    for old_u in issue.assignees:
                        snapshot = issue.model_copy(deep=True)
                        self._record_event(repository, "unassigned", auth_user, snapshot)
                    issue.assignees = []
                else:
                    self._set_assignees_on_issue(repository, issue, assignees, auth_user)
            except _EnvError as e:
                return e.to_dict()

        # Update timestamp
        issue.updated_at = now

        # Recalculate milestone counts if milestone or state changed
        if milestone != -1 or (state is not None and state != old_state):
            if issue.milestone is not None:
                self._update_milestone_counts(repository, issue.milestone.number)

        return issue.model_dump()

    @tool
    def list_repository_issues(self, owner: str, repo: str,
                               state: str = "open",
                               labels: Optional[str] = None,
                               sort: str = "created",
                               direction: str = "desc",
                               since: Optional[str] = None,
                               milestone: Optional[str] = None,
                               assignee: Optional[str] = None,
                               creator: Optional[str] = None,
                               mentioned: Optional[str] = None,
                               per_page: int = 30,
                               page: int = 1) -> dict:
        """List issues in a repository (also includes pull requests).

        Args:
            owner: Repository owner.
            repo: Repository name.
            state: Filter: 'open', 'closed', or 'all'.
            labels: Comma-separated label names.
            sort: 'created', 'updated', or 'comments'.
            direction: 'asc' or 'desc'.
            since: ISO 8601 timestamp filter.
            milestone: Milestone number, '*', or 'none'.
            assignee: Username, '*', or 'none'.
            creator: Filter by creator username.
            mentioned: Filter by mentioned user.
            per_page: Results per page (max 100).
            page: Page number.

        Returns:
            Dict with 'items' (list of Issue) and pagination info.
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        all_issues = list(repository.issues.values())

        # Filter by state
        if state != "all":
            all_issues = [i for i in all_issues if i.state == state]

        # Filter by labels (comma-separated, ALL must match)
        if labels:
            label_names = set(lbl.strip().lower() for lbl in labels.split(","))
            all_issues = [
                i for i in all_issues
                if label_names.issubset({lb.name.lower() for lb in i.labels})
            ]

        # Filter by milestone
        if milestone is not None:
            if milestone == "*":
                all_issues = [i for i in all_issues if i.milestone is not None]
            elif milestone == "none":
                all_issues = [i for i in all_issues if i.milestone is None]
            else:
                ms_num = int(milestone)
                all_issues = [i for i in all_issues if i.milestone is not None and i.milestone.number == ms_num]

        # Filter by assignee
        if assignee is not None:
            if assignee == "*":
                all_issues = [i for i in all_issues if len(i.assignees) > 0]
            elif assignee == "none":
                all_issues = [i for i in all_issues if len(i.assignees) == 0]
            else:
                all_issues = [i for i in all_issues if any(u.login == assignee for u in i.assignees)]

        # Filter by creator
        if creator is not None:
            all_issues = [i for i in all_issues if i.user.login == creator]

        # Filter by mentioned (check title/body)
        if mentioned is not None:
            mention_str = f"@{mentioned}"
            all_issues = [
                i for i in all_issues
                if (i.body and mention_str in i.body) or mention_str in i.title
            ]

        # Filter by since
        if since is not None:
            all_issues = [i for i in all_issues if i.updated_at >= since]

        # Sort
        reverse = direction.lower() == "desc"
        if sort == "created":
            all_issues.sort(key=lambda x: x.created_at, reverse=reverse)
        elif sort == "updated":
            all_issues.sort(key=lambda x: x.updated_at, reverse=reverse)
        elif sort == "comments":
            all_issues.sort(key=lambda x: x.comments, reverse=reverse)

        # Paginate
        total = len(all_issues)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = all_issues[start:end]

        return {
            "items": [i.model_dump() for i in page_items],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    @tool
    def lock_issue(self, owner: str, repo: str, issue_number: int,
                   lock_reason: str) -> dict:
        """Lock an issue's conversation.

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.
            lock_reason: Reason: 'off_topic', 'too_heated', 'resolved', or 'spam'.

        Returns:
            Dict with status 204 on success.
        """
        try:
            repository = self._repo(owner, repo)
            issue = self._issue(repository, issue_number)
        except _NotFound as e:
            return e.to_dict()

        if lock_reason not in ("off_topic", "too_heated", "resolved", "spam"):
            return _ValidationError(f"Invalid lock_reason: {lock_reason}").to_dict()

        if issue.locked:
            return _ValidationError("Issue is already locked").to_dict()

        auth_user = self._auth_user()
        issue.locked = True
        issue.active_lock_reason = lock_reason
        issue.updated_at = self._now()
        self._record_event(repository, "locked", auth_user, issue)

        return {"status": 204, "message": "No Content"}

    @tool
    def unlock_issue(self, owner: str, repo: str, issue_number: int) -> dict:
        """Unlock an issue's conversation.

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.

        Returns:
            Dict with status 204 on success.
        """
        try:
            repository = self._repo(owner, repo)
            issue = self._issue(repository, issue_number)
        except _NotFound as e:
            return e.to_dict()

        if not issue.locked:
            return _ValidationError("Issue is not locked").to_dict()

        auth_user = self._auth_user()
        issue.locked = False
        issue.active_lock_reason = None
        issue.updated_at = self._now()
        self._record_event(repository, "unlocked", auth_user, issue)

        return {"status": 204, "message": "No Content"}

    # ── Comment Tools ───────────────────────────────────────────────

    @tool
    def list_issue_comments(self, owner: str, repo: str, issue_number: int,
                            since: Optional[str] = None,
                            per_page: int = 30,
                            page: int = 1) -> dict:
        """List comments on an issue.

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.
            since: ISO 8601 timestamp; only comments after this time.
            per_page: Results per page (max 100).
            page: Page number.

        Returns:
            Dict with 'items' (list of IssueComment) and pagination info.
        """
        try:
            repository = self._repo(owner, repo)
            self._issue(repository, issue_number)  # ensure issue exists
        except _NotFound as e:
            return e.to_dict()

        issue_url = f"https://api.github.com/repos/{owner}/{repo}/issues/{issue_number}"
        all_comments = [
            c for c in repository.comments.values()
            if c.issue_url == issue_url
        ]

        if since:
            all_comments = [c for c in all_comments if c.created_at >= since]

        all_comments.sort(key=lambda x: x.created_at)

        total = len(all_comments)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = all_comments[start:end]

        return {
            "items": [c.model_dump() for c in page_items],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    @tool
    def create_issue_comment(self, owner: str, repo: str, issue_number: int,
                             body: str) -> dict:
        """Create a comment on an issue.

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.
            body: Markdown comment body.

        Returns:
            The created IssueComment as a dict (status 201).
        """
        try:
            repository = self._repo(owner, repo)
            issue = self._issue(repository, issue_number)
        except _NotFound as e:
            return e.to_dict()

        if issue.locked:
            return _Forbidden("Issue is locked; cannot add comments").to_dict()

        if not body or len(body) > 65536:
            return _ValidationError("Comment body is invalid or too long").to_dict()

        auth_user = self._auth_user()
        now = self._now()
        comment_id = self.config.next_comment_id
        self.config.next_comment_id = comment_id + 1

        base_url = f"https://api.github.com/repos/{owner}/{repo}"
        issue_url = f"{base_url}/issues/{issue_number}"
        html_url = f"https://github.com/{owner}/{repo}/issues/{issue_number}#issuecomment-{comment_id}"

        author_assoc = "OWNER" if auth_user.login == owner else "COLLABORATOR"

        comment = IssueComment(
            id=comment_id,
            body=body,
            user=auth_user,
            created_at=now,
            updated_at=now,
            issue_url=issue_url,
            html_url=html_url,
            author_association=author_assoc,
        )

        repository.comments[comment_id] = comment

        # Update issue comment count
        issue.comments += 1
        issue.updated_at = now

        # Record event
        self._record_event(repository, "commented", auth_user, issue)

        return comment.model_dump()

    @tool
    def update_issue_comment(self, owner: str, repo: str, comment_id: int,
                             body: str) -> dict:
        """Update a comment's body.

        Args:
            owner: Repository owner.
            repo: Repository name.
            comment_id: Comment ID.
            body: New comment body.

        Returns:
            The updated IssueComment as a dict (status 200).
        """
        try:
            repository = self._repo(owner, repo)
            comment = self._comment(repository, comment_id)
        except _NotFound as e:
            return e.to_dict()

        if not body or len(body) > 65536:
            return _ValidationError("Comment body is invalid or too long").to_dict()

        comment.body = body
        comment.updated_at = self._now()

        return comment.model_dump()

    @tool
    def delete_issue_comment(self, owner: str, repo: str, comment_id: int) -> dict:
        """Delete a comment from an issue.

        Args:
            owner: Repository owner.
            repo: Repository name.
            comment_id: Comment ID.

        Returns:
            Dict with status 204 on success.
        """
        try:
            repository = self._repo(owner, repo)
            comment = self._comment(repository, comment_id)
        except _NotFound as e:
            return e.to_dict()

        # Find parent issue and decrement comment count
        parent = self._find_issue_for_comment(repository, comment)
        if parent is not None:
            parent.comments = max(0, parent.comments - 1)
            parent.updated_at = self._now()

        # Remove from repo
        del repository.comments[comment_id]

        return {"status": 204, "message": "No Content"}

    @tool
    def pin_issue_comment(self, owner: str, repo: str, comment_id: int) -> dict:
        """Pin a comment to the top of an issue.

        Args:
            owner: Repository owner.
            repo: Repository name.
            comment_id: Comment ID.

        Returns:
            The updated IssueComment with pin set (status 200).
        """
        try:
            repository = self._repo(owner, repo)
            comment = self._comment(repository, comment_id)
        except _NotFound as e:
            return e.to_dict()

        auth_user = self._auth_user()
        now = self._now()

        # Find parent issue
        parent_issue = self._find_issue_for_comment(repository, comment)
        if parent_issue is None:
            return _NotFound("Parent issue not found").to_dict()

        # Unpin any previously pinned comment
        if parent_issue.pinned_comment is not None:
            old_pinned = repository.comments.get(parent_issue.pinned_comment.id)
            if old_pinned is not None:
                old_pinned.pin = None
                self._record_event(repository, "unpinned", auth_user, parent_issue)
            parent_issue.pinned_comment = None

        # Pin this comment
        pin_info = PinInfo(pinned_at=now, pinned_by=auth_user)
        comment.pin = pin_info
        parent_issue.pinned_comment = comment

        self._record_event(repository, "pinned", auth_user, parent_issue)
        parent_issue.updated_at = now
        comment.updated_at = now

        return comment.model_dump()

    @tool
    def unpin_issue_comment(self, owner: str, repo: str, comment_id: int) -> dict:
        """Unpin a pinned comment from an issue.

        Args:
            owner: Repository owner.
            repo: Repository name.
            comment_id: Comment ID.

        Returns:
            Dict with status 204 on success.
        """
        try:
            repository = self._repo(owner, repo)
            comment = self._comment(repository, comment_id)
        except _NotFound as e:
            return e.to_dict()

        if comment.pin is None:
            return _ValidationError("Comment is not pinned").to_dict()

        auth_user = self._auth_user()

        # Find parent issue
        parent_issue = self._find_issue_for_comment(repository, comment)
        if parent_issue is None:
            return _NotFound("Parent issue not found").to_dict()

        comment.pin = None
        if parent_issue.pinned_comment is not None and parent_issue.pinned_comment.id == comment_id:
            parent_issue.pinned_comment = None

        self._record_event(repository, "unpinned", auth_user, parent_issue)
        parent_issue.updated_at = self._now()
        comment.updated_at = self._now()

        return {"status": 204, "message": "No Content"}

    # ── Label Tools ─────────────────────────────────────────────────

    @tool
    def list_labels_for_repo(self, owner: str, repo: str,
                             per_page: int = 30,
                             page: int = 1) -> dict:
        """List all labels in a repository.

        Args:
            owner: Repository owner.
            repo: Repository name.
            per_page: Results per page (max 100).
            page: Page number.

        Returns:
            Dict with 'items' (list of Label) and pagination info.
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        all_labels = sorted(repository.labels.values(), key=lambda x: x.id)
        total = len(all_labels)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = all_labels[start:end]
        return {
            "items": [lbl.model_dump() for lbl in page_items],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    @tool
    def create_label(self, owner: str, repo: str, name: str, color: str,
                     description: Optional[str] = None) -> dict:
        """Create a new label in a repository.

        Args:
            owner: Repository owner.
            repo: Repository name.
            name: Label name (1-100 chars).
            color: 6-char hex color without '#'.
            description: Short description (max 100 chars).

        Returns:
            The created Label as a dict (status 201).
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        if not name or len(name) > 100:
            return _ValidationError("Label name must be 1-100 characters").to_dict()
        if not color or len(color) != 6 or not all(c in "0123456789abcdefABCDEF" for c in color):
            return _ValidationError("Color must be a 6-character hex string").to_dict()

        # Case-insensitive uniqueness
        key = name.lower()
        if key in repository.labels:
            return _ValidationError(f"Label '{name}' already exists").to_dict()

        max_id = max((lbl.id for lbl in repository.labels.values()), default=0)
        new_id = max_id + 1

        label = Label(
            id=new_id,
            name=name,
            color=color.lower(),
            description=description[:100] if description else None,
            default=False,
        )
        repository.labels[key] = label

        return label.model_dump()

    @tool
    def get_label(self, owner: str, repo: str, name: str) -> dict:
        """Get a label by name.

        Args:
            owner: Repository owner.
            repo: Repository name.
            name: Label name.

        Returns:
            The Label as a dict (status 200).
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        key = name.lower()
        lbl = repository.labels.get(key)
        if lbl is None:
            return _NotFound(f"Label '{name}' not found").to_dict()
        return lbl.model_dump()

    @tool
    def update_label(self, owner: str, repo: str, name: str,
                     new_name: Optional[str] = None,
                     color: Optional[str] = None,
                     description: Optional[str] = None) -> dict:
        """Update a label.

        Args:
            owner: Repository owner.
            repo: Repository name.
            name: Current label name.
            new_name: New label name (if changing).
            color: New hex color (if changing).
            description: New description (null to clear, string to set).

        Returns:
            The updated Label as a dict (status 200).
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        key = name.lower()
        lbl = repository.labels.get(key)
        if lbl is None:
            return _NotFound(f"Label '{name}' not found").to_dict()

        if new_name is not None:
            new_key = new_name.lower()
            if new_key != key and new_key in repository.labels:
                return _ValidationError(f"Label '{new_name}' already exists").to_dict()
            # Remove under old key, add under new
            del repository.labels[key]
            lbl.name = new_name
            repository.labels[new_key] = lbl
            key = new_key

        if color is not None:
            if not color or len(color) != 6 or not all(c in "0123456789abcdefABCDEF" for c in color):
                return _ValidationError("Color must be a 6-character hex string").to_dict()
            lbl.color = color.lower()

        if description is not None:
            lbl.description = description[:100] if description else None

        return lbl.model_dump()

    @tool
    def delete_label(self, owner: str, repo: str, name: str) -> dict:
        """Delete a label from a repository.

        Args:
            owner: Repository owner.
            repo: Repository name.
            name: Label name to delete.

        Returns:
            Dict with status 204 on success.
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        key = name.lower()
        if key not in repository.labels:
            return _NotFound(f"Label '{name}' not found").to_dict()

        # Remove label from all issues
        for iss in repository.issues.values():
            iss.labels = [lb for lb in iss.labels if lb.name.lower() != key]

        del repository.labels[key]

        return {"status": 204, "message": "No Content"}

    @tool
    def add_labels_to_issue(self, owner: str, repo: str, issue_number: int,
                            labels: List[str]) -> dict:
        """Add labels to an issue (does not remove existing).

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.
            labels: Label names to add.

        Returns:
            Array of Label dicts on the issue after addition (status 200).
        """
        try:
            repository = self._repo(owner, repo)
            issue = self._issue(repository, issue_number)
        except _NotFound as e:
            return e.to_dict()

        auth_user = self._auth_user()

        try:
            resolved = self._repo_labels_set(repository, labels)
        except _ValidationError as e:
            return e.to_dict()

        existing_names = {lb.name.lower() for lb in issue.labels}
        for lbl in resolved:
            if lbl.name.lower() not in existing_names:
                snapshot = issue.model_copy(deep=True)
                self._record_event(repository, "labeled", auth_user, snapshot)
                issue.labels.append(lbl)
                existing_names.add(lbl.name.lower())

        issue.updated_at = self._now()

        return [lb.model_dump() for lb in issue.labels]

    @tool
    def set_labels_for_issue(self, owner: str, repo: str, issue_number: int,
                             labels: List[str]) -> dict:
        """Replace all labels on an issue.

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.
            labels: Label names to set (empty array removes all).

        Returns:
            Array of remaining Label dicts (status 200).
        """
        try:
            repository = self._repo(owner, repo)
            issue = self._issue(repository, issue_number)
        except _NotFound as e:
            return e.to_dict()

        auth_user = self._auth_user()
        old_names = {lb.name.lower() for lb in issue.labels}

        if not labels:
            # Remove all
            for lb in list(issue.labels):
                snapshot = issue.model_copy(deep=True)
                self._record_event(repository, "unlabeled", auth_user, snapshot)
            issue.labels = []
        else:
            try:
                new_labels = self._repo_labels_set(repository, labels)
            except _ValidationError as e:
                return e.to_dict()

            new_names = {lb.name.lower() for lb in new_labels}

            # Unlabeled events for removed labels
            for lb in list(issue.labels):
                if lb.name.lower() not in new_names:
                    snapshot = issue.model_copy(deep=True)
                    self._record_event(repository, "unlabeled", auth_user, snapshot)

            # Labeled events for added labels
            for lb in new_labels:
                if lb.name.lower() not in old_names:
                    snapshot = issue.model_copy(deep=True)
                    self._record_event(repository, "labeled", auth_user, snapshot)

            issue.labels = new_labels

        issue.updated_at = self._now()

        return [lb.model_dump() for lb in issue.labels]

    @tool
    def remove_label_from_issue(self, owner: str, repo: str, issue_number: int,
                                name: str) -> dict:
        """Remove a specific label from an issue.

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.
            name: Label name to remove.

        Returns:
            Array of remaining Label dicts (status 200).
        """
        try:
            repository = self._repo(owner, repo)
            issue = self._issue(repository, issue_number)
        except _NotFound as e:
            return e.to_dict()

        auth_user = self._auth_user()
        key = name.lower()
        removed = False
        new_labels = []
        for lb in issue.labels:
            if lb.name.lower() == key:
                removed = True
                snapshot = issue.model_copy(deep=True)
                self._record_event(repository, "unlabeled", auth_user, snapshot)
            else:
                new_labels.append(lb)

        if not removed:
            return _NotFound(f"Label '{name}' not found on issue").to_dict()

        issue.labels = new_labels
        issue.updated_at = self._now()

        return [lb.model_dump() for lb in issue.labels]

    @tool
    def remove_all_labels_from_issue(self, owner: str, repo: str,
                                     issue_number: int) -> dict:
        """Remove all labels from an issue.

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.

        Returns:
            Dict with status 204 on success.
        """
        try:
            repository = self._repo(owner, repo)
            issue = self._issue(repository, issue_number)
        except _NotFound as e:
            return e.to_dict()

        auth_user = self._auth_user()
        for lb in list(issue.labels):
            snapshot = issue.model_copy(deep=True)
            self._record_event(repository, "unlabeled", auth_user, snapshot)

        issue.labels = []
        issue.updated_at = self._now()

        return {"status": 204, "message": "No Content"}

    # ── Milestone Tools ──────────────────────────────────────────────

    @tool
    def list_milestones(self, owner: str, repo: str,
                        state: str = "open",
                        sort: str = "due_on",
                        direction: str = "asc",
                        per_page: int = 30,
                        page: int = 1) -> dict:
        """List milestones for a repository.

        Args:
            owner: Repository owner.
            repo: Repository name.
            state: 'open', 'closed', or 'all'.
            sort: 'due_on' or 'completeness'.
            direction: 'asc' or 'desc'.
            per_page: Results per page (max 100).
            page: Page number.

        Returns:
            Dict with 'items' (list of Milestone) and pagination info.
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        all_ms = list(repository.milestones.values())

        if state != "all":
            all_ms = [m for m in all_ms if m.state == state]

        if sort == "due_on":
            all_ms.sort(
                key=lambda m: m.due_on if m.due_on else "",
                reverse=(direction == "desc"),
            )
        elif sort == "completeness":
            def _cmp(m):
                total = m.open_issues + m.closed_issues
                return (m.closed_issues / total) if total > 0 else 1.0
            all_ms.sort(key=_cmp, reverse=(direction == "desc"))

        total = len(all_ms)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = all_ms[start:end]

        return {
            "items": [m.model_dump() for m in page_items],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    @tool
    def create_milestone(self, owner: str, repo: str, title: str,
                         state: str = "open",
                         description: Optional[str] = None,
                         due_on: Optional[str] = None) -> dict:
        """Create a new milestone in a repository.

        Args:
            owner: Repository owner.
            repo: Repository name.
            title: Milestone title (1-255 chars).
            state: 'open' or 'closed' (default 'open').
            description: Description (max 1000 chars).
            due_on: ISO 8601 due date.

        Returns:
            The created Milestone as a dict (status 201).
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        if not title or len(title) > 255:
            return _ValidationError("Milestone title must be 1-255 characters").to_dict()
        if state not in ("open", "closed"):
            return _ValidationError("State must be 'open' or 'closed'").to_dict()

        auth_user = self._auth_user()
        now = self._now()

        mid = self.config.next_milestone_id
        self.config.next_milestone_id = mid + 1

        number = repository.next_milestone_number
        repository.next_milestone_number = number + 1

        ms = Milestone(
            id=mid,
            number=number,
            title=title,
            description=description[:1000] if description else None,
            state=state,
            due_on=due_on,
            creator=auth_user,
            open_issues=0,
            closed_issues=0,
            created_at=now,
            updated_at=now,
            closed_at=now if state == "closed" else None,
        )

        repository.milestones[number] = ms
        return ms.model_dump()

    @tool
    def get_milestone(self, owner: str, repo: str, milestone_number: int) -> dict:
        """Get a milestone by number.

        Args:
            owner: Repository owner.
            repo: Repository name.
            milestone_number: Milestone number.

        Returns:
            The Milestone as a dict (status 200).
        """
        try:
            repository = self._repo(owner, repo)
            ms = self._milestone_by_number(repository, milestone_number)
        except _NotFound as e:
            return e.to_dict()
        return ms.model_dump()

    @tool
    def update_milestone(self, owner: str, repo: str, milestone_number: int,
                         title: Optional[str] = None,
                         state: Optional[str] = None,
                         description: Optional[str] = None,
                         due_on: Optional[str] = None) -> dict:
        """Update a milestone.

        Args:
            owner: Repository owner.
            repo: Repository name.
            milestone_number: Milestone number.
            title: New title.
            state: 'open' or 'closed'.
            description: New description.
            due_on: New due date (ISO 8601).

        Returns:
            The updated Milestone as a dict (status 200).
        """
        try:
            repository = self._repo(owner, repo)
            ms = self._milestone_by_number(repository, milestone_number)
        except _NotFound as e:
            return e.to_dict()

        now = self._now()

        if title is not None:
            if not title or len(title) > 255:
                return _ValidationError("Milestone title must be 1-255 characters").to_dict()
            ms.title = title

        if state is not None:
            if state not in ("open", "closed"):
                return _ValidationError("State must be 'open' or 'closed'").to_dict()
            if state == "closed" and ms.state == "open":
                ms.state = "closed"
                ms.closed_at = now
            elif state == "open" and ms.state == "closed":
                ms.state = "open"
                ms.closed_at = None

        if description is not None:
            ms.description = description[:1000] if description else None

        if due_on is not None:
            ms.due_on = due_on if due_on else None

        ms.updated_at = now
        return ms.model_dump()

    @tool
    def delete_milestone(self, owner: str, repo: str, milestone_number: int) -> dict:
        """Delete a milestone.

        Args:
            owner: Repository owner.
            repo: Repository name.
            milestone_number: Milestone number.

        Returns:
            Dict with status 204 on success.
        """
        try:
            repository = self._repo(owner, repo)
            ms = self._milestone_by_number(repository, milestone_number)
        except _NotFound as e:
            return e.to_dict()

        auth_user = self._auth_user()

        # Demilestone all issues associated with this milestone
        for iss in repository.issues.values():
            if iss.milestone is not None and iss.milestone.number == milestone_number:
                iss.milestone = None
                iss.updated_at = self._now()
                self._record_event(repository, "demilestoned", auth_user, iss)

        del repository.milestones[milestone_number]

        return {"status": 204, "message": "No Content"}

    # ── Assignee Tools ──────────────────────────────────────────────

    @tool
    def list_assignees(self, owner: str, repo: str) -> dict:
        """List available assignees (collaborators) for a repository.

        Args:
            owner: Repository owner.
            repo: Repository name.

        Returns:
            List of User dicts (status 200).
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        users = [self._make_user(login).model_dump() for login in repository.collaborators]
        return {"items": users}

    @tool
    def check_assignee(self, owner: str, repo: str, assignee: str) -> dict:
        """Check if a user can be assigned.

        Args:
            owner: Repository owner.
            repo: Repository name.
            assignee: Username to check.

        Returns:
            Dict with status 204 if assignable, 404 otherwise.
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        if assignee in repository.collaborators or assignee == owner:
            return {"status": 204, "message": "No Content"}
        return _NotFound(f"User '{assignee}' is not assignable").to_dict()

    @tool
    def add_assignees_to_issue(self, owner: str, repo: str, issue_number: int,
                               assignees: List[str]) -> dict:
        """Add assignees to an issue (preserving existing ones).

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.
            assignees: Usernames to assign (max 10 total).

        Returns:
            The updated Issue as a dict (status 201).
        """
        try:
            repository = self._repo(owner, repo)
            issue = self._issue(repository, issue_number)
        except _NotFound as e:
            return e.to_dict()

        auth_user = self._auth_user()
        existing_logins = {u.login for u in issue.assignees}

        # Filter to valid assignees
        valid_new = []
        for username in assignees:
            if username in repository.collaborators or username == owner:
                if username not in existing_logins:
                    valid_new.append(self._make_user(username))

        # Check total limit
        if len(issue.assignees) + len(valid_new) > 10:
            return _ValidationError("Cannot have more than 10 assignees").to_dict()

        for new_u in valid_new:
            snapshot = issue.model_copy(deep=True)
            self._record_event(repository, "assigned", auth_user, snapshot)
            issue.assignees.append(new_u)

        issue.updated_at = self._now()

        return issue.model_dump()

    @tool
    def remove_assignees_from_issue(self, owner: str, repo: str,
                                    issue_number: int,
                                    assignees: List[str]) -> dict:
        """Remove assignees from an issue.

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.
            assignees: Usernames to remove.

        Returns:
            The updated Issue as a dict (status 200).
        """
        try:
            repository = self._repo(owner, repo)
            issue = self._issue(repository, issue_number)
        except _NotFound as e:
            return e.to_dict()

        auth_user = self._auth_user()
        to_remove = set(assignees)
        new_list = []
        for u in issue.assignees:
            if u.login in to_remove:
                snapshot = issue.model_copy(deep=True)
                self._record_event(repository, "unassigned", auth_user, snapshot)
            else:
                new_list.append(u)

        issue.assignees = new_list
        issue.updated_at = self._now()

        return issue.model_dump()

    # ── Event Tools ─────────────────────────────────────────────────

    @tool
    def list_issue_events(self, owner: str, repo: str, issue_number: int) -> dict:
        """List events for a specific issue.

        Args:
            owner: Repository owner.
            repo: Repository name.
            issue_number: Issue number.

        Returns:
            List of IssueEvent dicts (status 200).
        """
        try:
            repository = self._repo(owner, repo)
            self._issue(repository, issue_number)  # ensure issue exists
        except _NotFound as e:
            return e.to_dict()

        events = [
            e.model_dump() for e in repository.events
            if e.issue is not None and e.issue.number == issue_number
        ]
        return {"items": events}

    @tool
    def list_repository_issue_events(self, owner: str, repo: str) -> dict:
        """List events for all issues in a repository.

        Args:
            owner: Repository owner.
            repo: Repository name.

        Returns:
            List of IssueEvent dicts (status 200).
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        return {"items": [e.model_dump() for e in repository.events]}

    @tool
    def get_issue_event(self, owner: str, repo: str, event_id: int) -> dict:
        """Get a single issue event by ID.

        Args:
            owner: Repository owner.
            repo: Repository name.
            event_id: Event ID.

        Returns:
            The IssueEvent as a dict (status 200).
        """
        try:
            repository = self._repo(owner, repo)
        except _NotFound as e:
            return e.to_dict()

        for e in repository.events:
            if e.id == event_id:
                return e.model_dump()
        return _NotFound(f"Event #{event_id} not found").to_dict()


TOOL_CLASS = GitHubIssues
