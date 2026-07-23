"""
DevPlatform — A GitHub-like software development platform simulation.
Complete state schema + environment class, Pydantic v2.
"""

import hashlib
import re
from typing import Dict, List, Optional, Any

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ── Helpers (deterministic) ──────────────────────────────────────────────

def _make_sha(content: str) -> str:
    """Deterministic 40-char hex SHA."""
    return hashlib.sha256(content.encode()).hexdigest()[:40]


def _now(state: "DevPlatformConfig") -> str:
    """Return current_time, advancing it by 1 second per call."""
    # Parse the ISO time and add a second
    t = state.current_time
    # Simple increment: append +1s if not already there, or bump the seconds
    if t.endswith("Z"):
        base = t[:-1]
    else:
        base = t
    # Try to bump seconds
    parts = base.split("T")
    if len(parts) == 2:
        time_part = parts[1]
        hms = time_part.split(":")
        if len(hms) == 3:
            h, m, s = hms
            # Remove fractional if any
            if "." in s:
                s = s.split(".")[0]
            try:
                sec = int(s) + 1
                if sec >= 60:
                    sec = 0
                    m_int = int(m) + 1
                    if m_int >= 60:
                        m_int = 0
                        h_int = int(h) + 1
                        if h_int >= 24:
                            h_int = 0
                    else:
                        h_int = int(h)
                    m = f"{m_int:02d}"
                    h = f"{h_int:02d}"
                s = f"{sec:02d}"
                new_time = f"{parts[0]}T{h}:{m}:{s}Z"
                state.current_time = new_time
                return new_time
            except ValueError:
                pass
    # Fallback: just use current
    return state.current_time


def _timestamp(state: "DevPlatformConfig") -> str:
    """Get current timestamp without advancing."""
    return state.current_time


def _paginate(items: list, per_page: int, page: int) -> dict:
    """Slice a list by page/per_page, return {items, has_next}."""
    per_page = max(1, min(100, per_page))
    page = max(1, page)
    start = (page - 1) * per_page
    end = start + per_page
    page_items = items[start:end]
    return {"items": page_items, "has_next": end < len(items)}


# ── Rate-limit check ────────────────────────────────────────────────────

def _check_rate_limit(state: "DevPlatformConfig") -> None:
    """Check mutation rate limit (max 50 per minute). Raises RuntimeError."""
    now_ts = _timestamp(state)
    # Parse current minute window
    # Simple: count timestamps within last 60 seconds
    # We store mutation_timestamps as ISO strings and compare
    # For simplicity, just count entries with "same minute" check
    # Actually, let's do a proper sliding window
    # Since time advances 1s per call, we can count recent entries
    recent = []
    for ts in state.mutation_timestamps:
        # If timestamp is within ~60 seconds (60 ticks)
        # We'll just compare string prefix up to minute level
        if ts[:16] == now_ts[:16]:
            recent.append(ts)
    if len(recent) >= 50:
        raise RuntimeError("RateLimitExceeded")


def _record_mutation(state: "DevPlatformConfig") -> None:
    """Record a mutation for rate limiting."""
    state.mutation_timestamps.append(state.current_time)
    # Keep only last 100 to prevent unbounded growth
    if len(state.mutation_timestamps) > 100:
        state.mutation_timestamps = state.mutation_timestamps[-100:]


# ── Pydantic Models ─────────────────────────────────────────────────────

class User(BaseModel):
    """Platform identity; owns repos, creates issues/PRs."""
    id: str = Field(default="", description="Auto-generated, prefix 'user_'")
    login: str = Field(default="", description="1-39 chars, unique, alphanumeric/hyphen")
    type: str = Field(default="User", description="'User' or 'Organization'")
    site_admin: bool = Field(default=False, description="Whether user is site admin")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601")


class Repository(BaseModel):
    """Central container for code, issues, PRs, workflows, releases."""
    id: str = Field(default="", description="Auto-generated, prefix 'repo_'")
    name: str = Field(default="", description="1-100 chars, alphanumeric/hyphen/underscore/period")
    owner: str = Field(default="", description="FK to User login")
    full_name: str = Field(default="", description="Computed: '{owner}/{name}'")
    description: str = Field(default="", description="Max 500 chars")
    private: bool = Field(default=False, description="Whether repo is private")
    default_branch: str = Field(default="main", description="Default branch name")
    visibility: str = Field(default="public", description="'public' or 'private'")
    fork: bool = Field(default=False, description="Whether this is a fork")
    allow_merge_commit: bool = Field(default=True)
    allow_squash_merge: bool = Field(default=True)
    allow_rebase_merge: bool = Field(default=True)
    delete_branch_on_merge: bool = Field(default=False)
    archived: bool = Field(default=False)
    disabled: bool = Field(default=False, description="Immutable system flag")
    has_issues: bool = Field(default=True)
    has_wiki: bool = Field(default=True)
    has_projects: bool = Field(default=True)
    open_issues_count: int = Field(default=0, ge=0)
    forks_count: int = Field(default=0, ge=0)
    topics: List[str] = Field(default_factory=list, description="Max 20 strings")
    created_at: str = Field(default="2024-01-01T00:00:00Z")
    updated_at: str = Field(default="2024-01-01T00:00:00Z")
    pushed_at: str = Field(default="2024-01-01T00:00:00Z")


class Branch(BaseModel):
    """Named pointer to a commit; used as PR head/base."""
    name: str = Field(default="", description="Unique per repo")
    repo_id: str = Field(default="", description="FK to Repository")
    commit_sha: str = Field(default="", description="40-char hex SHA")
    protected: bool = Field(default=False, description="Computed from BranchProtection rules")
    created_at: str = Field(default="2024-01-01T00:00:00Z")


class Commit(BaseModel):
    """A snapshot of changes; referenced by branches, PRs, checks."""
    sha: str = Field(default="", description="40-char hex SHA")
    repo_id: str = Field(default="", description="FK to Repository")
    message: str = Field(default="", description="Commit message")
    author_name: str = Field(default="", description="Author name")
    author_email: str = Field(default="", description="Author email")
    committer_name: str = Field(default="", description="Committer name")
    committer_email: str = Field(default="", description="Committer email")
    created_at: str = Field(default="2024-01-01T00:00:00Z")


class Issue(BaseModel):
    """Track a bug, feature request, or task."""
    id: str = Field(default="", description="Auto-generated, prefix 'issue_'")
    repo_id: str = Field(default="", description="FK to Repository")
    number: int = Field(default=0, ge=1, description="Auto-increment per repo")
    title: str = Field(default="", description="1-4096 chars")
    body: str = Field(default="", description="Max 65536 chars")
    state: str = Field(default="open", description="'open' or 'closed'")
    state_reason: Optional[str] = Field(default=None, description="Nullable: 'completed', 'not_planned', 'reopened', 'duplicate'")
    author_id: str = Field(default="", description="FK to User")
    assignee_ids: List[str] = Field(default_factory=list, description="FK to User, max 10")
    label_ids: List[str] = Field(default_factory=list, description="FK to Label")
    milestone_id: Optional[str] = Field(default=None, description="FK to Milestone")
    locked: bool = Field(default=False)
    comments_count: int = Field(default=0, ge=0)
    created_at: str = Field(default="2024-01-01T00:00:00Z")
    updated_at: str = Field(default="2024-01-01T00:00:00Z")
    closed_at: Optional[str] = Field(default=None)


class IssueComment(BaseModel):
    """A comment on an issue or pull request."""
    id: str = Field(default="", description="Auto-generated")
    issue_id: str = Field(default="", description="FK to Issue")
    author_id: str = Field(default="", description="FK to User")
    body: str = Field(default="", description="Max 65536 chars")
    created_at: str = Field(default="2024-01-01T00:00:00Z")
    updated_at: str = Field(default="2024-01-01T00:00:00Z")


class Label(BaseModel):
    """Categorize issues and pull requests."""
    id: str = Field(default="", description="Auto-generated")
    repo_id: str = Field(default="", description="FK to Repository")
    name: str = Field(default="", description="1-100 chars, unique per repo")
    description: str = Field(default="", description="Max 100 chars")
    color: str = Field(default="000000", description="6-char hex code")
    is_default: bool = Field(default=False)


class Milestone(BaseModel):
    """Track a group of issues/PRs toward a release."""
    id: str = Field(default="", description="Auto-generated")
    repo_id: str = Field(default="", description="FK to Repository")
    number: int = Field(default=0, ge=1, description="Auto-increment per repo")
    title: str = Field(default="", description="1-255 chars, unique per repo")
    description: str = Field(default="", description="Max 500 chars")
    state: str = Field(default="open", description="'open' or 'closed'")
    due_on: Optional[str] = Field(default=None, description="ISO 8601, nullable")
    open_issues: int = Field(default=0, ge=0)
    closed_issues: int = Field(default=0, ge=0)
    created_at: str = Field(default="2024-01-01T00:00:00Z")
    updated_at: str = Field(default="2024-01-01T00:00:00Z")
    closed_at: Optional[str] = Field(default=None)


class PullRequest(BaseModel):
    """Propose code changes from one branch to another."""
    id: str = Field(default="", description="Auto-generated, prefix 'pr_'")
    repo_id: str = Field(default="", description="FK to Repository")
    number: int = Field(default=0, ge=1, description="Auto-increment per repo")
    title: str = Field(default="", description="1-4096 chars")
    body: str = Field(default="", description="Max 65536 chars")
    state: str = Field(default="open", description="'open' or 'closed'")
    merged: bool = Field(default=False)
    merge_commit_sha: Optional[str] = Field(default=None, description="Nullable, 40-char SHA")
    draft: bool = Field(default=False)
    head_branch: str = Field(default="")
    head_repo_id: str = Field(default="", description="FK to Repository")
    head_sha: str = Field(default="", description="40-char SHA")
    base_branch: str = Field(default="")
    base_repo_id: str = Field(default="", description="FK to Repository")
    author_id: str = Field(default="", description="FK to User")
    assignee_ids: List[str] = Field(default_factory=list, max_length=10)
    label_ids: List[str] = Field(default_factory=list)
    milestone_id: Optional[str] = Field(default=None)
    requested_reviewer_ids: List[str] = Field(default_factory=list, max_length=10)
    mergeable: Optional[bool] = Field(default=None)
    mergeable_state: str = Field(default="unknown")
    merged_by_id: Optional[str] = Field(default=None)
    merged_at: Optional[str] = Field(default=None)
    closed_at: Optional[str] = Field(default=None)
    created_at: str = Field(default="2024-01-01T00:00:00Z")
    updated_at: str = Field(default="2024-01-01T00:00:00Z")
    comments_count: int = Field(default=0, ge=0)
    review_comments_count: int = Field(default=0, ge=0)
    commits_count: int = Field(default=0, ge=0)
    additions: int = Field(default=0, ge=0)
    deletions: int = Field(default=0, ge=0)
    changed_files: int = Field(default=0, ge=0)


class PullRequestReview(BaseModel):
    """A code review on a pull request."""
    id: str = Field(default="", description="Auto-generated")
    pr_id: str = Field(default="", description="FK to PullRequest")
    reviewer_id: str = Field(default="", description="FK to User")
    state: str = Field(default="PENDING", description="PENDING/APPROVED/CHANGES_REQUESTED/COMMENTED/DISMISSED")
    body: str = Field(default="", description="Max 65536 chars")
    commit_sha: str = Field(default="", description="40-char SHA reviewed")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601, nullable if PENDING")


class Workflow(BaseModel):
    """A CI/CD pipeline defined in YAML."""
    id: str = Field(default="", description="Auto-generated")
    repo_id: str = Field(default="", description="FK to Repository")
    name: str = Field(default="", description="Max 256 chars")
    path: str = Field(default="", description="e.g. '.github/workflows/ci.yml'")
    state: str = Field(default="active", description="'active', 'disabled_manually', 'disabled_inactivity'")
    created_at: str = Field(default="2024-01-01T00:00:00Z")
    updated_at: str = Field(default="2024-01-01T00:00:00Z")


class WorkflowRun(BaseModel):
    """A single execution instance of a workflow."""
    id: str = Field(default="", description="Auto-generated")
    repo_id: str = Field(default="", description="FK to Repository")
    workflow_id: str = Field(default="", description="FK to Workflow")
    run_number: int = Field(default=0, ge=1, description="Auto-increment per workflow")
    event: str = Field(default="push", description="Trigger event")
    head_branch: str = Field(default="")
    head_sha: str = Field(default="")
    status: str = Field(default="queued", description="queued/in_progress/completed/waiting/requested/pending")
    conclusion: Optional[str] = Field(default=None, description="success/failure/cancelled/...")
    run_attempt: int = Field(default=1, ge=1)
    actor_id: str = Field(default="", description="FK to User")
    triggering_actor_id: str = Field(default="", description="FK to User")
    created_at: str = Field(default="2024-01-01T00:00:00Z")
    updated_at: str = Field(default="2024-01-01T00:00:00Z")
    run_started_at: Optional[str] = Field(default=None)


class WorkflowJob(BaseModel):
    """A single job within a workflow run."""
    id: str = Field(default="", description="Auto-generated")
    run_id: str = Field(default="", description="FK to WorkflowRun")
    name: str = Field(default="")
    status: str = Field(default="queued", description="queued/in_progress/completed")
    conclusion: Optional[str] = Field(default=None, description="success/failure/cancelled/skipped")
    started_at: Optional[str] = Field(default=None)
    completed_at: Optional[str] = Field(default=None)
    step_count: int = Field(default=0, ge=0)
    needs: List[str] = Field(default_factory=list, description="Job IDs this job depends on")


class CommitStatus(BaseModel):
    """A check/status on a commit."""
    id: str = Field(default="", description="Auto-generated")
    repo_id: str = Field(default="", description="FK to Repository")
    sha: str = Field(default="", description="40-char SHA")
    state: str = Field(default="pending", description="pending/success/failure/error")
    description: str = Field(default="", description="Max 140 chars")
    context: str = Field(default="", description="Max 255 chars, unique per commit")
    target_url: Optional[str] = Field(default=None)
    creator_id: str = Field(default="", description="FK to User")
    created_at: str = Field(default="2024-01-01T00:00:00Z")
    updated_at: str = Field(default="2024-01-01T00:00:00Z")


class CheckRun(BaseModel):
    """Rich check run with annotations and output."""
    id: str = Field(default="", description="Auto-generated")
    repo_id: str = Field(default="", description="FK to Repository")
    head_sha: str = Field(default="", description="40-char SHA")
    status: str = Field(default="queued", description="queued/in_progress/completed")
    conclusion: Optional[str] = Field(default=None, description="success/failure/neutral/cancelled/skipped/timed_out/action_required")
    name: str = Field(default="")
    output_title: str = Field(default="")
    output_summary: str = Field(default="")
    started_at: Optional[str] = Field(default=None)
    completed_at: Optional[str] = Field(default=None)


class BranchProtection(BaseModel):
    """Rules enforced on a branch."""
    repo_id: str = Field(default="", description="FK to Repository")
    branch: str = Field(default="", description="Branch name")
    required_status_checks: Optional[dict] = Field(default=None, description="{strict, contexts, checks}")
    required_pull_request_reviews: Optional[dict] = Field(default=None, description="{required_approving_review_count, ...}")
    enforce_admins: bool = Field(default=False)
    required_conversation_resolution: bool = Field(default=False)
    required_linear_history: bool = Field(default=False)
    allow_force_pushes: bool = Field(default=False)
    allow_deletions: bool = Field(default=False)
    lock_branch: bool = Field(default=False)
    restrictions: Optional[dict] = Field(default=None, description="{users, teams, apps}")


class Release(BaseModel):
    """Package a version of software with release notes."""
    id: str = Field(default="", description="Auto-generated")
    repo_id: str = Field(default="", description="FK to Repository")
    tag_name: str = Field(default="", description="e.g. 'v1.0.0'")
    target_commitish: str = Field(default="", description="Branch or SHA")
    name: str = Field(default="", description="Max 100 chars")
    body: str = Field(default="", description="Max 50000 chars, markdown")
    draft: bool = Field(default=False)
    prerelease: bool = Field(default=False)
    created_at: str = Field(default="2024-01-01T00:00:00Z")
    published_at: Optional[str] = Field(default=None)


# ── Main config model ───────────────────────────────────────────────────

class DevPlatformConfig(BaseModel):
    """Top-level scenario model holding the full DevPlatform state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current ISO 8601 time")
    current_user: str = Field(default="admin", description="Currently authenticated user login")
    users: Dict[str, User] = Field(default_factory=lambda: {
        "admin": User(
            id="user_1", login="admin", type="User",
            site_admin=True, created_at="2024-01-01T00:00:00Z"
        ),
        "testuser": User(
            id="user_2", login="testuser", type="User",
            site_admin=False, created_at="2024-01-01T00:00:00Z"
        ),
    }, description="Users keyed by login")
    repositories: Dict[str, Repository] = Field(default_factory=dict, description="Repos keyed by 'owner/name' (lowercase)")
    branches: Dict[str, Branch] = Field(default_factory=dict, description="Branches keyed by 'repo_id::name'")
    commits: Dict[str, Commit] = Field(default_factory=dict, description="Commits keyed by 'repo_id::sha'")
    issues: Dict[str, Issue] = Field(default_factory=dict, description="Issues keyed by id")
    issue_comments: Dict[str, IssueComment] = Field(default_factory=dict, description="Comments keyed by id")
    labels: Dict[str, Label] = Field(default_factory=dict, description="Labels keyed by id")
    milestones: Dict[str, Milestone] = Field(default_factory=dict, description="Milestones keyed by id")
    pull_requests: Dict[str, PullRequest] = Field(default_factory=dict, description="PRs keyed by id")
    pull_request_reviews: Dict[str, PullRequestReview] = Field(default_factory=dict, description="Reviews keyed by id")
    workflows: Dict[str, Workflow] = Field(default_factory=dict, description="Workflows keyed by id")
    workflow_runs: Dict[str, WorkflowRun] = Field(default_factory=dict, description="Workflow runs keyed by id")
    workflow_jobs: Dict[str, WorkflowJob] = Field(default_factory=dict, description="Workflow jobs keyed by id")
    commit_statuses: Dict[str, CommitStatus] = Field(default_factory=dict, description="Commit statuses keyed by id")
    check_runs: Dict[str, CheckRun] = Field(default_factory=dict, description="Check runs keyed by id")
    branch_protections: Dict[str, BranchProtection] = Field(default_factory=dict, description="BP keyed by 'repo_id::branch'")
    releases: Dict[str, Release] = Field(default_factory=dict, description="Releases keyed by id")
    repo_next_number: Dict[str, int] = Field(default_factory=dict, description="Per-repo next issue/PR number")
    repo_counter: int = Field(default=1, ge=1, description="Counter for repo IDs")
    user_counter: int = Field(default=2, ge=2, description="Counter for user IDs")
    issue_counter: int = Field(default=0, ge=0, description="Counter for issue IDs")
    comment_counter: int = Field(default=0, ge=0, description="Counter for comment IDs")
    label_counter: int = Field(default=0, ge=0, description="Counter for label IDs")
    milestone_counter: int = Field(default=0, ge=0, description="Counter for milestone IDs")
    pr_counter: int = Field(default=0, ge=0, description="Counter for PR IDs")
    review_counter: int = Field(default=0, ge=0, description="Counter for review IDs")
    workflow_counter: int = Field(default=0, ge=0, description="Counter for workflow IDs")
    wf_run_counter: int = Field(default=0, ge=0, description="Counter for workflow run IDs")
    job_counter: int = Field(default=0, ge=0, description="Counter for job IDs")
    status_counter: int = Field(default=0, ge=0, description="Counter for commit status IDs")
    check_run_counter: int = Field(default=0, ge=0, description="Counter for check run IDs")
    release_counter: int = Field(default=0, ge=0, description="Counter for release IDs")
    mutation_timestamps: List[str] = Field(default_factory=list, description="Timestamps of recent mutations")


DATABASE_SCHEMA = [
    User, Repository, Branch, Commit, Issue, IssueComment, Label,
    Milestone, PullRequest, PullRequestReview, Workflow, WorkflowRun,
    WorkflowJob, CommitStatus, CheckRun, BranchProtection, Release,
    DevPlatformConfig
]


# ── Default Labels ──────────────────────────────────────────────────────

DEFAULT_LABELS_DATA = [
    {"name": "bug", "color": "d73a4a", "description": "Something isn't working"},
    {"name": "documentation", "color": "0075ca", "description": "Improvements or additions to documentation"},
    {"name": "duplicate", "color": "cfd3d7", "description": "This issue or pull request already exists"},
    {"name": "enhancement", "color": "a2eeef", "description": "New feature or request"},
    {"name": "good first issue", "color": "7057ff", "description": "Good for newcomers"},
    {"name": "help wanted", "color": "008672", "description": "Extra attention is needed"},
    {"name": "invalid", "color": "e4e669", "description": "This doesn't seem right"},
    {"name": "question", "color": "d876e3", "description": "Further information is requested"},
    {"name": "wontfix", "color": "ffffff", "description": "This will not be worked on"},
]


# ── Environment Class ───────────────────────────────────────────────────

class DevPlatform:
    """GitHub-like software development platform simulation."""

    def __init__(self, config: dict):
        """Initialize environment; ALL state lives in self.config."""
        self.config = DevPlatformConfig(**config)

    # ── Internal helpers ─────────────────────────────────────────────

    def _repo_key(self, owner: str, name: str) -> str:
        """Lowercase key for repository lookup."""
        return f"{owner.lower()}/{name.lower()}"

    def _branch_key(self, repo_id: str, branch_name: str) -> str:
        return f"{repo_id}::{branch_name}"

    def _get_user(self, login: str) -> Optional[User]:
        return self.config.users.get(login)

    def _require_user(self, login: str) -> User:
        u = self._get_user(login)
        if u is None:
            raise RuntimeError(f"UserNotFound: {login}")
        return u

    def _get_repo(self, owner: str, name: str) -> Optional[Repository]:
        key = self._repo_key(owner, name)
        return self.config.repositories.get(key)

    def _require_repo(self, owner: str, name: str) -> Repository:
        repo = self._get_repo(owner, name)
        if repo is None:
            raise RuntimeError(f"RepositoryNotFound: {owner}/{name}")
        return repo

    def _get_branch(self, repo_id: str, branch_name: str) -> Optional[Branch]:
        return self.config.branches.get(self._branch_key(repo_id, branch_name))

    def _require_branch(self, repo_id: str, branch_name: str) -> Branch:
        b = self._get_branch(repo_id, branch_name)
        if b is None:
            raise RuntimeError(f"BranchNotFound: {branch_name}")
        return b

    def _get_issue(self, issue_id: str) -> Optional[Issue]:
        return self.config.issues.get(issue_id)

    def _require_issue(self, issue_id: str) -> Issue:
        i = self._get_issue(issue_id)
        if i is None:
            raise RuntimeError(f"IssueNotFound: {issue_id}")
        return i

    def _get_label_by_name(self, repo_id: str, name: str) -> Optional[Label]:
        for lbl in self.config.labels.values():
            if lbl.repo_id == repo_id and lbl.name == name:
                return lbl
        return None

    def _get_milestone_by_number(self, repo_id: str, number: int) -> Optional[Milestone]:
        for ms in self.config.milestones.values():
            if ms.repo_id == repo_id and ms.number == number:
                return ms
        return None

    def _get_pr(self, pr_id: str) -> Optional[PullRequest]:
        return self.config.pull_requests.get(pr_id)

    def _require_pr(self, pr_id: str) -> PullRequest:
        p = self._get_pr(pr_id)
        if p is None:
            raise RuntimeError(f"PullRequestNotFound: {pr_id}")
        return p

    def _get_review(self, review_id: str) -> Optional[PullRequestReview]:
        return self.config.pull_request_reviews.get(review_id)

    def _require_review(self, review_id: str) -> PullRequestReview:
        r = self._get_review(review_id)
        if r is None:
            raise RuntimeError(f"ReviewNotFound: {review_id}")
        return r

    def _get_workflow_run(self, run_id: str) -> Optional[WorkflowRun]:
        return self.config.workflow_runs.get(run_id)

    def _require_workflow_run(self, run_id: str) -> WorkflowRun:
        r = self._get_workflow_run(run_id)
        if r is None:
            raise RuntimeError(f"WorkflowRunNotFound: {run_id}")
        return r

    def _get_job(self, job_id: str) -> Optional[WorkflowJob]:
        return self.config.workflow_jobs.get(job_id)

    def _require_job(self, job_id: str) -> WorkflowJob:
        j = self._get_job(job_id)
        if j is None:
            raise RuntimeError(f"JobNotFound: {job_id}")
        return j

    def _get_comment(self, comment_id: str) -> Optional[IssueComment]:
        return self.config.issue_comments.get(comment_id)

    def _require_comment(self, comment_id: str) -> IssueComment:
        c = self._get_comment(comment_id)
        if c is None:
            raise RuntimeError(f"CommentNotFound: {comment_id}")
        return c

    def _get_release(self, release_id: str) -> Optional[Release]:
        return self.config.releases.get(release_id)

    def _require_release(self, release_id: str) -> Release:
        r = self._get_release(release_id)
        if r is None:
            raise RuntimeError(f"ReleaseNotFound: {release_id}")
        return r

    def _is_valid_branch_name(self, name: str) -> bool:
        """Validate branch name according to constraints."""
        if not name:
            return False
        if len(name.encode("utf-8")) > 255:
            return False
        if " " in name:
            return False
        if name.endswith(".lock"):
            return False
        if ".." in name:
            return False
        if "@{" in name:
            return False
        if "\\" in name:
            return False
        return True

    def _is_valid_repo_name(self, name: str) -> bool:
        """Validate repository name."""
        if not name or len(name) > 100:
            return False
        return bool(re.match(r'^[a-zA-Z0-9._-]+$', name))

    def _is_valid_label_color(self, color: str) -> bool:
        """Check if color is valid 6-char hex."""
        if not color or len(color) != 6:
            return False
        return bool(re.match(r'^[0-9a-fA-F]{6}$', color))

    def _init_default_labels(self, repo_id: str) -> None:
        """Seed default labels for a new repo."""
        for ld in DEFAULT_LABELS_DATA:
            self.config.label_counter += 1
            label = Label(
                id=f"label_{self.config.label_counter}",
                repo_id=repo_id,
                name=ld["name"],
                description=ld["description"],
                color=ld["color"],
                is_default=True,
            )
            self.config.labels[label.id] = label

    def _compute_combined_status(self, repo_id: str, sha: str) -> str:
        """Compute combined commit status for a SHA."""
        statuses = [s for s in self.config.commit_statuses.values()
                    if s.repo_id == repo_id and s.sha == sha]
        if not statuses:
            return "pending"
        has_failure = any(s.state in ("failure", "error") for s in statuses)
        has_pending = any(s.state == "pending" for s in statuses)
        if has_failure:
            return "failure"
        if has_pending:
            return "pending"
        return "success"

    def _compute_pr_mergeable(self, pr: PullRequest) -> tuple:
        """Compute (mergeable, mergeable_state) for a PR."""
        if pr.state != "open":
            return (False, "dirty")

        # Check head branch exists
        head_branch = self._get_branch(pr.head_repo_id, pr.head_branch)
        if head_branch is None:
            return (False, "dirty")

        # Check base branch exists
        base_branch = self._get_branch(pr.base_repo_id, pr.base_branch)
        if base_branch is None:
            return (False, "dirty")

        # Check branch protection
        bp = self.config.branch_protections.get(
            self._branch_key(pr.base_repo_id, pr.base_branch)
        )
        if bp is not None:
            # Check required status checks
            if bp.required_status_checks:
                contexts = bp.required_status_checks.get("contexts", [])
                for ctx in contexts:
                    combined = self._compute_combined_status(pr.repo_id, pr.head_sha)
                    if combined != "success":
                        # Check if there's a specific status for this context
                        ctx_statuses = [
                            s for s in self.config.commit_statuses.values()
                            if s.repo_id == pr.repo_id and s.sha == pr.head_sha and s.context == ctx
                        ]
                        if ctx_statuses:
                            if ctx_statuses[-1].state != "success":
                                return (False, "unstable")
                        else:
                            return (False, "unstable")

            # Check required PR reviews
            if bp.required_pull_request_reviews:
                review_count = bp.required_pull_request_reviews.get("required_approving_review_count", 0)
                if review_count > 0:
                    # Get latest non-dismissed reviews per reviewer
                    latest_reviews = {}
                    for rev in self.config.pull_request_reviews.values():
                        if rev.pr_id == pr.id and rev.state not in ("DISMISSED", "PENDING"):
                            if rev.reviewer_id not in latest_reviews or rev.submitted_at > latest_reviews[rev.reviewer_id].submitted_at:
                                latest_reviews[rev.reviewer_id] = rev
                    approved_count = sum(
                        1 for r in latest_reviews.values() if r.state == "APPROVED"
                    )
                    has_changes_requested = any(
                        r.state == "CHANGES_REQUESTED" for r in latest_reviews.values()
                    )
                    if approved_count < review_count:
                        return (False, "blocked")
                    if has_changes_requested:
                        return (False, "blocked")

            # Check conversation resolution
            if bp.required_conversation_resolution:
                # Simplified: assume conversations are resolved
                pass

        return (True, "clean")

    def _dismiss_stale_reviews(self, pr: PullRequest) -> None:
        """Dismiss all APPROVED reviews on a PR when stale review rule is active."""
        bp = self.config.branch_protections.get(
            self._branch_key(pr.base_repo_id, pr.base_branch)
        )
        if bp and bp.required_pull_request_reviews:
            if bp.required_pull_request_reviews.get("dismiss_stale_reviews", False):
                for rev in list(self.config.pull_request_reviews.values()):
                    if rev.pr_id == pr.id and rev.state == "APPROVED":
                        rev.state = "DISMISSED"
                        # No submitted_at change needed

    # ── Repository Tools ─────────────────────────────────────────────

    @tool
    def create_repository(self, owner: str, name: str, description: str = "",
                          private: bool = False, auto_init: bool = False,
                          has_issues: bool = True, has_wiki: bool = True,
                          has_projects: bool = True) -> dict:
        """Creates a new repository.

        Args:
            owner: User login who will own the repo.
            name: Repository name, 1-100 chars.
            description: Optional description, max 500.
            private: Whether repo is private.
            auto_init: If true, create initial commit with README.
            has_issues: Enable issues.
            has_wiki: Enable wiki.
            has_projects: Enable projects.

        Returns:
            Repository object as dict.
        """
        _check_rate_limit(self.config)

        # Validate owner exists
        self._require_user(owner)

        # Validate name
        if not self._is_valid_repo_name(name):
            raise RuntimeError("InvalidRepositoryName")

        # Check uniqueness (case-insensitive)
        key = self._repo_key(owner, name)
        if key in self.config.repositories:
            raise RuntimeError("RepositoryNameAlreadyExists")

        _now(self.config)
        ts = _timestamp(self.config)

        self.config.repo_counter += 1
        repo_id = f"repo_{self.config.repo_counter}"
        full_name = f"{owner}/{name}"
        vis = "private" if private else "public"

        repo = Repository(
            id=repo_id,
            name=name,
            owner=owner,
            full_name=full_name,
            description=description[:500],
            private=private,
            default_branch="main",
            visibility=vis,
            fork=False,
            has_issues=has_issues,
            has_wiki=has_wiki,
            has_projects=has_projects,
            created_at=ts,
            updated_at=ts,
            pushed_at=ts,
        )
        self.config.repositories[key] = repo
        self.config.repo_next_number[repo_id] = 1

        # Seed default labels
        self._init_default_labels(repo_id)

        if auto_init:
            # Create initial commit on default branch
            readme_content = f"# {name}\n\n{description}\n"
            sha = _make_sha(f"{repo_id}:init:{readme_content}")
            commit = Commit(
                sha=sha,
                repo_id=repo_id,
                message="Initial commit",
                author_name=owner,
                author_email=f"{owner}@example.com",
                committer_name=owner,
                committer_email=f"{owner}@example.com",
                created_at=ts,
            )
            self.config.commits[f"{repo_id}::{sha}"] = commit

            # Create default branch
            branch = Branch(
                name="main",
                repo_id=repo_id,
                commit_sha=sha,
                protected=False,
                created_at=ts,
            )
            self.config.branches[self._branch_key(repo_id, "main")] = branch

        _record_mutation(self.config)
        return repo.model_dump()

    @tool
    def get_repository(self, owner: str, repo: str) -> dict:
        """Returns the full Repository object.

        Args:
            owner: Owner login.
            repo: Repository name.

        Returns:
            Repository object as dict.
        """
        r = self._require_repo(owner, repo)
        return r.model_dump()

    @tool
    def update_repository(self, owner: str, repo: str, name: str = None,
                          description: str = None, private: bool = None,
                          default_branch: str = None,
                          allow_merge_commit: bool = None,
                          allow_squash_merge: bool = None,
                          allow_rebase_merge: bool = None,
                          delete_branch_on_merge: bool = None,
                          archived: bool = None,
                          has_issues: bool = None, has_wiki: bool = None,
                          has_projects: bool = None) -> dict:
        """Updates mutable fields of a repository.

        Args:
            owner: Owner login.
            repo: Current repository name.
            name: New name (optional).
            description: New description.
            private: Change visibility.
            default_branch: Change default branch.
            allow_merge_commit: Allow merge commits.
            allow_squash_merge: Allow squash merges.
            allow_rebase_merge: Allow rebase merges.
            delete_branch_on_merge: Auto-delete head branch on merge.
            archived: Archive the repository.
            has_issues: Enable issue tracking.
            has_wiki: Enable wiki.
            has_projects: Enable projects.

        Returns:
            Updated Repository object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)

        ts = _now(self.config)

        if name is not None and name != r.name:
            if not self._is_valid_repo_name(name):
                raise RuntimeError("InvalidRepositoryName")
            new_key = self._repo_key(owner, name)
            if new_key in self.config.repositories:
                raise RuntimeError("RepositoryNameAlreadyExists")
            # Remove old key, set new
            old_key = self._repo_key(owner, repo)
            del self.config.repositories[old_key]
            r.name = name
            r.full_name = f"{owner}/{name}"
            self.config.repositories[new_key] = r

        if description is not None:
            r.description = description[:500]
        if private is not None:
            r.private = private
            r.visibility = "private" if private else "public"
        if default_branch is not None:
            r.default_branch = default_branch
        if allow_merge_commit is not None:
            r.allow_merge_commit = allow_merge_commit
        if allow_squash_merge is not None:
            r.allow_squash_merge = allow_squash_merge
        if allow_rebase_merge is not None:
            r.allow_rebase_merge = allow_rebase_merge
        if delete_branch_on_merge is not None:
            r.delete_branch_on_merge = delete_branch_on_merge
        if archived is not None:
            r.archived = archived
        if has_issues is not None:
            r.has_issues = has_issues
        if has_wiki is not None:
            r.has_wiki = has_wiki
        if has_projects is not None:
            r.has_projects = has_projects

        r.updated_at = ts
        _record_mutation(self.config)
        return r.model_dump()

    @tool
    def delete_repository(self, owner: str, repo: str) -> dict:
        """Deletes a repository and cascades all child resources.

        Args:
            owner: Owner login.
            repo: Repository name.

        Returns:
            Success message.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)

        if r.archived:
            raise RuntimeError("RepositoryArchivedCannotDelete")

        repo_id = r.id

        # Check for open issues/PRs
        open_issues = [i for i in self.config.issues.values()
                       if i.repo_id == repo_id and i.state == "open"]
        open_prs = [p for p in self.config.pull_requests.values()
                    if p.repo_id == repo_id and p.state == "open"]
        if open_issues or open_prs:
            raise RuntimeError("RepositoryHasOpenIssuesOrPRs")

        _now(self.config)

        # Cascade delete child resources
        # Branches
        keys_to_delete = [k for k in self.config.branches.keys() if k.startswith(f"{repo_id}::")]
        for k in keys_to_delete:
            del self.config.branches[k]

        # Commits
        keys_to_delete = [k for k in self.config.commits.keys() if k.startswith(f"{repo_id}::")]
        for k in keys_to_delete:
            del self.config.commits[k]

        # Issues
        issue_ids = [i.id for i in self.config.issues.values() if i.repo_id == repo_id]
        for iid in issue_ids:
            del self.config.issues[iid]

        # Issue comments
        comment_ids = [c.id for c in self.config.issue_comments.values()
                       if any(i == c.issue_id for i in issue_ids)]
        for cid in comment_ids:
            del self.config.issue_comments[cid]

        # Labels
        label_ids = [l.id for l in self.config.labels.values() if l.repo_id == repo_id]
        for lid in label_ids:
            del self.config.labels[lid]

        # Milestones
        milestone_ids = [m.id for m in self.config.milestones.values() if m.repo_id == repo_id]
        for mid in milestone_ids:
            del self.config.milestones[mid]

        # PRs
        pr_ids = [p.id for p in self.config.pull_requests.values() if p.repo_id == repo_id]
        for pid in pr_ids:
            del self.config.pull_requests[pid]

        # PR reviews
        review_ids = [rv.id for rv in self.config.pull_request_reviews.values()
                      if rv.pr_id in pr_ids]
        for rid in review_ids:
            del self.config.pull_request_reviews[rid]

        # Workflows
        wf_ids = [w.id for w in self.config.workflows.values() if w.repo_id == repo_id]
        for wid in wf_ids:
            del self.config.workflows[wid]

        # Workflow runs
        wf_run_ids = [wr.id for wr in self.config.workflow_runs.values() if wr.repo_id == repo_id]
        for wrid in wf_run_ids:
            del self.config.workflow_runs[wrid]

        # Workflow jobs
        job_ids = [j.id for j in self.config.workflow_jobs.values() if j.run_id in wf_run_ids]
        for jid in job_ids:
            del self.config.workflow_jobs[jid]

        # Commit statuses
        status_ids = [s.id for s in self.config.commit_statuses.values() if s.repo_id == repo_id]
        for sid in status_ids:
            del self.config.commit_statuses[sid]

        # Check runs
        check_ids = [c.id for c in self.config.check_runs.values() if c.repo_id == repo_id]
        for cid in check_ids:
            del self.config.check_runs[cid]

        # Branch protections
        bp_keys = [k for k in self.config.branch_protections.keys() if k.startswith(f"{repo_id}::")]
        for k in bp_keys:
            del self.config.branch_protections[k]

        # Releases
        release_ids = [rl.id for rl in self.config.releases.values() if rl.repo_id == repo_id]
        for rid in release_ids:
            del self.config.releases[rid]

        # Remove repo
        key = self._repo_key(owner, repo)
        del self.config.repositories[key]
        if repo_id in self.config.repo_next_number:
            del self.config.repo_next_number[repo_id]

        _record_mutation(self.config)
        return {"message": f"Repository {owner}/{repo} deleted successfully"}

    @tool
    def list_repositories(self, owner: str, type: str = "all",
                          sort: str = "created", direction: str = "asc",
                          per_page: int = 30, page: int = 1) -> dict:
        """Lists repositories for an owner.

        Args:
            owner: User or organization login.
            type: Filter: 'all', 'owner', 'public', 'private', 'member'.
            sort: Sort field: 'created', 'updated', 'pushed', 'full_name'.
            direction: 'asc' or 'desc'.
            per_page: Items per page, max 100.
            page: Page number (1-indexed).

        Returns:
            Paginated dict with items and has_next.
        """
        self._require_user(owner)

        repos = list(self.config.repositories.values())
        # Filter by owner
        repos = [r for r in repos if r.owner == owner]

        if type == "public":
            repos = [r for r in repos if not r.private]
        elif type == "private":
            repos = [r for r in repos if r.private]
        elif type == "member":
            # All repos owned by user
            pass
        # 'all' and 'owner' show all repos for this owner

        # Sort
        reverse = direction == "desc"
        if sort == "full_name":
            repos.sort(key=lambda r: r.full_name, reverse=reverse)
        elif sort == "updated":
            repos.sort(key=lambda r: r.updated_at, reverse=reverse)
        elif sort == "pushed":
            repos.sort(key=lambda r: r.pushed_at, reverse=reverse)
        else:  # created
            repos.sort(key=lambda r: r.created_at, reverse=reverse)

        result = _paginate([r.model_dump() for r in repos], per_page, page)
        return result

    @tool
    def fork_repository(self, owner: str, repo: str,
                        organization: str = None) -> dict:
        """Creates a fork of a repository.

        Args:
            owner: Owner of source repo.
            repo: Source repository name.
            organization: Optional organization to fork under.

        Returns:
            Repository object of fork.
        """
        _check_rate_limit(self.config)
        source = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        # Determine fork owner
        fork_owner = organization or self.config.current_user
        self._require_user(fork_owner)

        fork_name = source.name
        fork_key = self._repo_key(fork_owner, fork_name)
        if fork_key in self.config.repositories:
            raise RuntimeError("ForkNotAllowed")

        self.config.repo_counter += 1
        repo_id = f"repo_{self.config.repo_counter}"

        fork = Repository(
            id=repo_id,
            name=fork_name,
            owner=fork_owner,
            full_name=f"{fork_owner}/{fork_name}",
            description=source.description,
            private=source.private,
            default_branch=source.default_branch,
            visibility=source.visibility,
            fork=True,
            has_issues=source.has_issues,
            has_wiki=source.has_wiki,
            has_projects=source.has_projects,
            created_at=ts,
            updated_at=ts,
            pushed_at=ts,
        )
        self.config.repositories[fork_key] = fork
        self.config.repo_next_number[repo_id] = 1

        # Fork default branch
        src_branch = self._get_branch(source.id, source.default_branch)
        if src_branch:
            branch = Branch(
                name=src_branch.name,
                repo_id=repo_id,
                commit_sha=src_branch.commit_sha,
                protected=False,
                created_at=ts,
            )
            self.config.branches[self._branch_key(repo_id, src_branch.name)] = branch

        # Seed labels
        self._init_default_labels(repo_id)

        _record_mutation(self.config)
        return fork.model_dump()

    # ── Branch Tools ─────────────────────────────────────────────────

    @tool
    def list_branches(self, owner: str, repo: str, protected: bool = None,
                      per_page: int = 30, page: int = 1) -> dict:
        """Lists branches in a repository.

        Args:
            owner: Owner login.
            repo: Repository name.
            protected: Optional filter by protection status.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        branches = [b for b in self.config.branches.values()
                    if b.repo_id == r.id]
        if protected is not None:
            branches = [b for b in branches if b.protected == protected]
        # Sort by name for determinism
        branches.sort(key=lambda b: b.name)
        return _paginate([b.model_dump() for b in branches], per_page, page)

    @tool
    def get_branch(self, owner: str, repo: str, branch: str) -> dict:
        """Returns a specific branch.

        Args:
            owner: Owner login.
            repo: Repository name.
            branch: Branch name.

        Returns:
            Branch object.
        """
        r = self._require_repo(owner, repo)
        b = self._require_branch(r.id, branch)
        return b.model_dump()

    @tool
    def create_branch(self, owner: str, repo: str, branch_name: str,
                      sha: str) -> dict:
        """Creates a new branch at the given commit SHA.

        Args:
            owner: Owner login.
            repo: Repository name.
            branch_name: New branch name.
            sha: 40-char SHA of commit to point branch to.

        Returns:
            Branch object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        # Validate branch name
        if not self._is_valid_branch_name(branch_name):
            raise RuntimeError("InvalidBranchName")

        # Check branch doesn't already exist
        if self._get_branch(r.id, branch_name) is not None:
            raise RuntimeError("BranchAlreadyExists")

        # Check SHA exists
        if self.config.commits.get(f"{r.id}::{sha}") is None:
            raise RuntimeError("ShaNotFound")

        branch = Branch(
            name=branch_name,
            repo_id=r.id,
            commit_sha=sha,
            protected=False,
            created_at=ts,
        )
        self.config.branches[self._branch_key(r.id, branch_name)] = branch

        _record_mutation(self.config)
        return branch.model_dump()

    @tool
    def delete_branch(self, owner: str, repo: str, branch: str) -> dict:
        """Deletes a branch.

        Args:
            owner: Owner login.
            repo: Repository name.
            branch: Branch name.

        Returns:
            Success message.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        b = self._require_branch(r.id, branch)
        _now(self.config)

        if b.protected:
            raise RuntimeError("BranchProtected")

        # Mark open PRs using this branch as head as dirty
        for pr in self.config.pull_requests.values():
            if pr.state == "open" and pr.head_branch == branch and pr.head_repo_id == r.id:
                pr.mergeable = False
                pr.mergeable_state = "dirty"

        del self.config.branches[self._branch_key(r.id, branch)]
        _record_mutation(self.config)
        return {"message": f"Branch {branch} deleted"}

    # ── Issue Tools ──────────────────────────────────────────────────

    @tool
    def list_issues(self, owner: str, repo: str, state: str = "open",
                    labels: str = None, sort: str = "created",
                    direction: str = "desc", milestone: str = None,
                    assignee: str = None, per_page: int = 30,
                    page: int = 1) -> dict:
        """Lists issues for a repository.

        Args:
            owner: Owner login.
            repo: Repository name.
            state: 'open', 'closed', 'all'.
            labels: Comma-separated label names.
            sort: 'created', 'updated', 'comments'.
            direction: 'asc' or 'desc'.
            milestone: Milestone number.
            assignee: Assignee login.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        issues = [i for i in self.config.issues.values() if i.repo_id == r.id]

        if state == "open":
            issues = [i for i in issues if i.state == "open"]
        elif state == "closed":
            issues = [i for i in issues if i.state == "closed"]

        if labels:
            label_names = [l.strip() for l in labels.split(",")]
            for iss in list(issues):
                iss_labels = [self.config.labels.get(lid) for lid in iss.label_ids]
                iss_label_names = {l.name for l in iss_labels if l}
                if not all(ln in iss_label_names for ln in label_names):
                    issues.remove(iss)

        if milestone is not None:
            try:
                ms_num = int(milestone)
                issues = [i for i in issues
                          if i.milestone_id and
                          self.config.milestones.get(i.milestone_id) and
                          self.config.milestones[i.milestone_id].number == ms_num]
            except ValueError:
                pass

        if assignee is not None:
            user = self._get_user(assignee)
            if user:
                issues = [i for i in issues if user.id in i.assignee_ids]

        reverse = direction == "desc"
        if sort == "updated":
            issues.sort(key=lambda i: i.updated_at, reverse=reverse)
        elif sort == "comments":
            issues.sort(key=lambda i: i.comments_count, reverse=reverse)
        else:
            issues.sort(key=lambda i: i.created_at, reverse=reverse)

        return _paginate([i.model_dump() for i in issues], per_page, page)

    @tool
    def create_issue(self, owner: str, repo: str, title: str,
                     body: str = "", assignees: list = None,
                     labels: list = None, milestone: int = None) -> dict:
        """Creates a new issue.

        Args:
            owner: Owner login.
            repo: Repository name.
            title: Issue title, 1-4096 chars.
            body: Issue body.
            assignees: List of user logins to assign.
            labels: List of label names.
            milestone: Milestone number.

        Returns:
            Issue object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        if not title or len(title) > 4096:
            raise RuntimeError("IssueCreationFailed")

        if not r.has_issues:
            raise RuntimeError("IssueCreationFailed")

        # Validate labels
        label_ids = []
        if labels:
            for lname in labels:
                lbl = self._get_label_by_name(r.id, lname)
                if lbl is None:
                    raise RuntimeError(f"LabelNotFound: {lname}")
                label_ids.append(lbl.id)

        # Validate milestone
        milestone_id = None
        if milestone is not None:
            ms = self._get_milestone_by_number(r.id, milestone)
            if ms is None:
                raise RuntimeError(f"MilestoneNotFound: {milestone}")
            milestone_id = ms.id

        # Validate assignees
        assignee_ids = []
        if assignees:
            for aname in assignees:
                u = self._get_user(aname)
                if u is None:
                    raise RuntimeError(f"AssigneeNotFound: {aname}")
                assignee_ids.append(u.id)

        # Get issue number
        num = self.config.repo_next_number.get(r.id, 1)
        self.config.repo_next_number[r.id] = num + 1

        self.config.issue_counter += 1
        issue_id = f"issue_{self.config.issue_counter}"

        actor = self._get_user(self.config.current_user)
        author_id = actor.id if actor else ""

        issue = Issue(
            id=issue_id,
            repo_id=r.id,
            number=num,
            title=title,
            body=body,
            state="open",
            author_id=author_id,
            assignee_ids=assignee_ids[:10],
            label_ids=label_ids,
            milestone_id=milestone_id,
            created_at=ts,
            updated_at=ts,
        )
        self.config.issues[issue_id] = issue

        # Update repo open issues count
        r.open_issues_count = len([i for i in self.config.issues.values()
                                   if i.repo_id == r.id and i.state == "open"])

        _record_mutation(self.config)
        return issue.model_dump()

    @tool
    def get_issue(self, owner: str, repo: str, issue_number: int) -> dict:
        """Returns a specific issue by number.

        Args:
            owner: Owner login.
            repo: Repository name.
            issue_number: Issue number.

        Returns:
            Issue object.
        """
        r = self._require_repo(owner, repo)
        for i in self.config.issues.values():
            if i.repo_id == r.id and i.number == issue_number:
                return i.model_dump()
        raise RuntimeError(f"IssueNotFound: {issue_number}")

    @tool
    def update_issue(self, owner: str, repo: str, issue_number: int,
                     title: str = None, body: str = None,
                     state: str = None, state_reason: str = None,
                     assignees: list = None, labels: list = None,
                     milestone: int = None) -> dict:
        """Updates an issue's fields.

        Args:
            owner: Owner login.
            repo: Repository name.
            issue_number: Issue number.
            title: New title.
            body: New body.
            state: 'open' or 'closed'.
            state_reason: 'completed', 'not_planned', 'reopened', 'duplicate', or null.
            assignees: Replaces current assignees.
            labels: Replaces current labels.
            milestone: Milestone number or -1 to clear.

        Returns:
            Updated Issue object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        issue = None
        for i in self.config.issues.values():
            if i.repo_id == r.id and i.number == issue_number:
                issue = i
                break
        if issue is None:
            raise RuntimeError(f"IssueNotFound: {issue_number}")

        # State transition validation
        if state is not None and state != issue.state:
            if state == "open":
                # Cannot reopen if state_reason was not_planned or duplicate
                if issue.state == "closed" and issue.state_reason in ("not_planned", "duplicate"):
                    raise RuntimeError("InvalidStateTransition")
                # Reopen
                issue.state = "open"
                issue.state_reason = state_reason or "reopened"
                issue.closed_at = None
            elif state == "closed":
                issue.state = "closed"
                issue.state_reason = state_reason or "completed"
                issue.closed_at = ts

        if title is not None:
            issue.title = title
        if body is not None:
            issue.body = body

        if assignees is not None:
            assignee_ids = []
            for aname in assignees:
                u = self._get_user(aname)
                if u is None:
                    raise RuntimeError(f"AssigneeNotFound: {aname}")
                assignee_ids.append(u.id)
            issue.assignee_ids = assignee_ids[:10]

        if labels is not None:
            label_ids = []
            for lname in labels:
                lbl = self._get_label_by_name(r.id, lname)
                if lbl is None:
                    raise RuntimeError(f"LabelNotFound: {lname}")
                label_ids.append(lbl.id)
            issue.label_ids = label_ids

        if milestone is not None:
            if milestone == -1 or milestone == 0:
                issue.milestone_id = None
            else:
                ms = self._get_milestone_by_number(r.id, milestone)
                if ms is None:
                    raise RuntimeError(f"MilestoneNotFound: {milestone}")
                issue.milestone_id = ms.id

        issue.updated_at = ts

        # Update open issues count
        r.open_issues_count = len([i for i in self.config.issues.values()
                                   if i.repo_id == r.id and i.state == "open"])

        _record_mutation(self.config)
        return issue.model_dump()

    @tool
    def add_issue_assignees(self, owner: str, repo: str, issue_number: int,
                            assignees: list) -> dict:
        """Adds assignees to an issue.

        Args:
            owner: Owner login.
            repo: Repository name.
            issue_number: Issue number.
            assignees: List of user logins to add.

        Returns:
            Updated Issue object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        issue = None
        for i in self.config.issues.values():
            if i.repo_id == r.id and i.number == issue_number:
                issue = i
                break
        if issue is None:
            raise RuntimeError(f"IssueNotFound: {issue_number}")

        for aname in assignees:
            u = self._get_user(aname)
            if u is None:
                raise RuntimeError(f"AssigneeNotCollaborator: {aname}")
            if u.id not in issue.assignee_ids and len(issue.assignee_ids) < 10:
                issue.assignee_ids.append(u.id)

        _now(self.config)
        issue.updated_at = _timestamp(self.config)
        _record_mutation(self.config)
        return issue.model_dump()

    @tool
    def remove_issue_assignees(self, owner: str, repo: str, issue_number: int,
                               assignees: list) -> dict:
        """Removes assignees from an issue.

        Args:
            owner: Owner login.
            repo: Repository name.
            issue_number: Issue number.
            assignees: List of user logins to remove.

        Returns:
            Updated Issue object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        issue = None
        for i in self.config.issues.values():
            if i.repo_id == r.id and i.number == issue_number:
                issue = i
                break
        if issue is None:
            raise RuntimeError(f"IssueNotFound: {issue_number}")

        for aname in assignees:
            u = self._get_user(aname)
            if u:
                issue.assignee_ids = [aid for aid in issue.assignee_ids if aid != u.id]

        _now(self.config)
        issue.updated_at = _timestamp(self.config)
        _record_mutation(self.config)
        return issue.model_dump()

    @tool
    def lock_issue(self, owner: str, repo: str, issue_number: int,
                   lock_reason: str = None) -> dict:
        """Locks an issue's conversation.

        Args:
            owner: Owner login.
            repo: Repository name.
            issue_number: Issue number.
            lock_reason: 'off-topic', 'too heated', 'resolved', 'spam'.

        Returns:
            Issue object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        issue = None
        for i in self.config.issues.values():
            if i.repo_id == r.id and i.number == issue_number:
                issue = i
                break
        if issue is None:
            raise RuntimeError(f"IssueNotFound: {issue_number}")

        if issue.locked:
            raise RuntimeError("IssueAlreadyLocked")

        issue.locked = True
        _now(self.config)
        issue.updated_at = _timestamp(self.config)
        _record_mutation(self.config)
        return issue.model_dump()

    @tool
    def unlock_issue(self, owner: str, repo: str, issue_number: int) -> dict:
        """Unlocks an issue's conversation.

        Args:
            owner: Owner login.
            repo: Repository name.
            issue_number: Issue number.

        Returns:
            Issue object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        issue = None
        for i in self.config.issues.values():
            if i.repo_id == r.id and i.number == issue_number:
                issue = i
                break
        if issue is None:
            raise RuntimeError(f"IssueNotFound: {issue_number}")

        if not issue.locked:
            raise RuntimeError("IssueNotLocked")

        issue.locked = False
        _now(self.config)
        issue.updated_at = _timestamp(self.config)
        _record_mutation(self.config)
        return issue.model_dump()

    # ── Issue Comment Tools ──────────────────────────────────────────

    @tool
    def list_issue_comments(self, owner: str, repo: str, issue_number: int,
                            per_page: int = 30, page: int = 1) -> dict:
        """Lists comments on an issue or pull request.

        Args:
            owner: Owner login.
            repo: Repository name.
            issue_number: Issue or PR number.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        # Find issue or PR by number (shared sequence)
        issue_id = None
        for i in self.config.issues.values():
            if i.repo_id == r.id and i.number == issue_number:
                issue_id = i.id
                break
        if issue_id is None:
            for p in self.config.pull_requests.values():
                if p.repo_id == r.id and p.number == issue_number:
                    issue_id = p.id
                    break
        if issue_id is None:
            raise RuntimeError(f"IssueNotFound: {issue_number}")

        comments = [c for c in self.config.issue_comments.values()
                    if c.issue_id == issue_id]
        comments.sort(key=lambda c: c.created_at)
        return _paginate([c.model_dump() for c in comments], per_page, page)

    @tool
    def create_issue_comment(self, owner: str, repo: str, issue_number: int,
                             body: str) -> dict:
        """Adds a comment to an issue.

        Args:
            owner: Owner login.
            repo: Repository name.
            issue_number: Issue number.
            body: Comment body, max 65536.

        Returns:
            IssueComment object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        # Find issue or PR by number (shared sequence)
        issue_id = None
        issue = None
        for i in self.config.issues.values():
            if i.repo_id == r.id and i.number == issue_number:
                issue_id = i.id
                issue = i
                break
        if issue_id is None:
            for p in self.config.pull_requests.values():
                if p.repo_id == r.id and p.number == issue_number:
                    issue_id = p.id
                    break
        if issue_id is None:
            raise RuntimeError(f"IssueNotFound: {issue_number}")

        if issue and issue.locked:
            raise RuntimeError("IssueLocked")

        self.config.comment_counter += 1
        comment_id = f"comment_{self.config.comment_counter}"

        actor = self._get_user(self.config.current_user)
        author_id = actor.id if actor else ""

        comment = IssueComment(
            id=comment_id,
            issue_id=issue_id,
            author_id=author_id,
            body=body,
            created_at=ts,
            updated_at=ts,
        )
        self.config.issue_comments[comment_id] = comment

        issue.comments_count += 1
        issue.updated_at = ts

        _record_mutation(self.config)
        return comment.model_dump()

    @tool
    def update_issue_comment(self, owner: str, repo: str, comment_id: str,
                             body: str) -> dict:
        """Updates the body of an existing comment.

        Args:
            owner: Owner login.
            repo: Repository name.
            comment_id: Comment ID.
            body: New body.

        Returns:
            IssueComment object.
        """
        _check_rate_limit(self.config)
        self._require_repo(owner, repo)
        comment = self._require_comment(comment_id)
        _now(self.config)
        comment.body = body
        comment.updated_at = _timestamp(self.config)
        _record_mutation(self.config)
        return comment.model_dump()

    @tool
    def delete_issue_comment(self, owner: str, repo: str,
                             comment_id: str) -> dict:
        """Deletes a comment.

        Args:
            owner: Owner login.
            repo: Repository name.
            comment_id: Comment ID.

        Returns:
            Success message.
        """
        _check_rate_limit(self.config)
        self._require_repo(owner, repo)
        comment = self._require_comment(comment_id)
        _now(self.config)

        # Update issue comment count
        issue = self.config.issues.get(comment.issue_id)
        if issue:
            issue.comments_count = max(0, issue.comments_count - 1)

        del self.config.issue_comments[comment_id]
        _record_mutation(self.config)
        return {"message": "Comment deleted"}

    # ── Label Tools ──────────────────────────────────────────────────

    @tool
    def list_labels(self, owner: str, repo: str, per_page: int = 30,
                    page: int = 1) -> dict:
        """Lists all labels in a repository.

        Args:
            owner: Owner login.
            repo: Repository name.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        labels = [l for l in self.config.labels.values() if l.repo_id == r.id]
        labels.sort(key=lambda l: l.name)
        return _paginate([l.model_dump() for l in labels], per_page, page)

    @tool
    def create_label(self, owner: str, repo: str, name: str,
                     description: str = "", color: str = "000000") -> dict:
        """Creates a new label in a repository.

        Args:
            owner: Owner login.
            repo: Repository name.
            name: Label name, max 100 chars.
            description: Label description, max 100.
            color: 6-char hex code.

        Returns:
            Label object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)

        # Check max labels (2000)
        repo_labels = [l for l in self.config.labels.values() if l.repo_id == r.id]
        if len(repo_labels) >= 2000:
            raise RuntimeError("LabelLimitExceeded")

        # Validate name
        if not name or len(name) > 100:
            raise RuntimeError("InvalidLabelName")

        # Check uniqueness
        if self._get_label_by_name(r.id, name) is not None:
            raise RuntimeError("LabelAlreadyExists")

        # Validate color
        if not self._is_valid_label_color(color):
            raise RuntimeError("InvalidLabelColor")

        self.config.label_counter += 1
        label_id = f"label_{self.config.label_counter}"

        label = Label(
            id=label_id,
            repo_id=r.id,
            name=name,
            description=description[:100],
            color=color.lower(),
        )
        self.config.labels[label_id] = label

        _now(self.config)
        _record_mutation(self.config)
        return label.model_dump()

    @tool
    def update_label(self, owner: str, repo: str, name: str,
                     new_name: str = None, description: str = None,
                     color: str = None) -> dict:
        """Updates a label's fields.

        Args:
            owner: Owner login.
            repo: Repository name.
            name: Current label name.
            new_name: New name (optional).
            description: New description.
            color: New color.

        Returns:
            Label object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        label = self._get_label_by_name(r.id, name)
        if label is None:
            raise RuntimeError("LabelNotFound")

        if new_name is not None and new_name != name:
            if self._get_label_by_name(r.id, new_name) is not None:
                raise RuntimeError("LabelAlreadyExists")
            label.name = new_name
            name = new_name

        if description is not None:
            label.description = description[:100]
        if color is not None:
            if not self._is_valid_label_color(color):
                raise RuntimeError("InvalidLabelColor")
            label.color = color.lower()

        _now(self.config)
        _record_mutation(self.config)
        return label.model_dump()

    @tool
    def delete_label(self, owner: str, repo: str, name: str) -> dict:
        """Deletes a label.

        Args:
            owner: Owner login.
            repo: Repository name.
            name: Label name.

        Returns:
            Success message.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        label = self._get_label_by_name(r.id, name)
        if label is None:
            raise RuntimeError("LabelNotFound")

        # Remove from all issues and PRs
        for issue in self.config.issues.values():
            if label.id in issue.label_ids:
                issue.label_ids.remove(label.id)
        for pr in self.config.pull_requests.values():
            if label.id in pr.label_ids:
                pr.label_ids.remove(label.id)

        del self.config.labels[label.id]
        _now(self.config)
        _record_mutation(self.config)
        return {"message": f"Label {name} deleted"}

    # ── Milestone Tools ──────────────────────────────────────────────

    @tool
    def list_milestones(self, owner: str, repo: str, state: str = "open",
                        sort: str = "due_on", direction: str = "asc",
                        per_page: int = 30, page: int = 1) -> dict:
        """Lists milestones in a repository.

        Args:
            owner: Owner login.
            repo: Repository name.
            state: 'open', 'closed', 'all'.
            sort: 'due_on' or 'completeness'.
            direction: 'asc' or 'desc'.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        milestones = [m for m in self.config.milestones.values()
                      if m.repo_id == r.id]

        if state == "open":
            milestones = [m for m in milestones if m.state == "open"]
        elif state == "closed":
            milestones = [m for m in milestones if m.state == "closed"]

        reverse = direction == "desc"
        if sort == "due_on":
            milestones.sort(key=lambda m: m.due_on or "", reverse=reverse)
        else:
            # completeness = closed / total
            milestones.sort(key=lambda m: (m.closed_issues / max(1, m.open_issues + m.closed_issues)), reverse=reverse)

        return _paginate([m.model_dump() for m in milestones], per_page, page)

    @tool
    def create_milestone(self, owner: str, repo: str, title: str,
                         description: str = "", due_on: str = None) -> dict:
        """Creates a new milestone.

        Args:
            owner: Owner login.
            repo: Repository name.
            title: Title, max 255 chars.
            description: Description, max 500.
            due_on: ISO 8601 future date.

        Returns:
            Milestone object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        # Check max 100 milestones
        repo_milestones = [m for m in self.config.milestones.values() if m.repo_id == r.id]
        if len(repo_milestones) >= 100:
            raise RuntimeError("MilestoneLimitExceeded")

        if not title or len(title) > 255:
            raise RuntimeError("InvalidMilestoneTitle")

        # Check title uniqueness
        for m in repo_milestones:
            if m.title == title:
                raise RuntimeError("MilestoneAlreadyExists")

        # Get milestone number
        num = self.config.repo_next_number.get(r.id, 1)
        self.config.repo_next_number[r.id] = num + 1

        self.config.milestone_counter += 1
        ms_id = f"milestone_{self.config.milestone_counter}"

        milestone = Milestone(
            id=ms_id,
            repo_id=r.id,
            number=num,
            title=title,
            description=description[:500],
            due_on=due_on,
            created_at=ts,
            updated_at=ts,
        )
        self.config.milestones[ms_id] = milestone

        _record_mutation(self.config)
        return milestone.model_dump()

    @tool
    def get_milestone(self, owner: str, repo: str,
                      milestone_number: int) -> dict:
        """Returns a milestone by number with computed counts.

        Args:
            owner: Owner login.
            repo: Repository name.
            milestone_number: Milestone number.

        Returns:
            Milestone object.
        """
        r = self._require_repo(owner, repo)
        ms = self._get_milestone_by_number(r.id, milestone_number)
        if ms is None:
            raise RuntimeError(f"MilestoneNotFound: {milestone_number}")

        # Compute counts
        open_cnt = 0
        closed_cnt = 0
        for i in self.config.issues.values():
            if i.milestone_id == ms.id:
                if i.state == "open":
                    open_cnt += 1
                else:
                    closed_cnt += 1
        ms.open_issues = open_cnt
        ms.closed_issues = closed_cnt

        return ms.model_dump()

    @tool
    def update_milestone(self, owner: str, repo: str, milestone_number: int,
                         title: str = None, description: str = None,
                         state: str = None, due_on: str = None) -> dict:
        """Updates a milestone's fields.

        Args:
            owner: Owner login.
            repo: Repository name.
            milestone_number: Milestone number.
            title: New title.
            description: New description.
            state: 'open' or 'closed'.
            due_on: New due date.

        Returns:
            Milestone object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        ms = self._get_milestone_by_number(r.id, milestone_number)
        if ms is None:
            raise RuntimeError(f"MilestoneNotFound: {milestone_number}")
        _now(self.config)
        ts = _timestamp(self.config)

        if title is not None:
            # Check uniqueness
            for m in self.config.milestones.values():
                if m.repo_id == r.id and m.title == title and m.id != ms.id:
                    raise RuntimeError("MilestoneAlreadyExists")
            ms.title = title
        if description is not None:
            ms.description = description[:500]
        if state is not None:
            if state == "closed" and ms.state == "open":
                ms.state = "closed"
                ms.closed_at = ts
            elif state == "open" and ms.state == "closed":
                ms.state = "open"
                ms.closed_at = None
        if due_on is not None:
            ms.due_on = due_on

        ms.updated_at = ts
        _record_mutation(self.config)
        return ms.model_dump()

    @tool
    def delete_milestone(self, owner: str, repo: str,
                         milestone_number: int) -> dict:
        """Deletes a milestone.

        Args:
            owner: Owner login.
            repo: Repository name.
            milestone_number: Milestone number.

        Returns:
            Success message.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        ms = self._get_milestone_by_number(r.id, milestone_number)
        if ms is None:
            raise RuntimeError(f"MilestoneNotFound: {milestone_number}")

        # Clear milestone_id from all issues and PRs
        for issue in self.config.issues.values():
            if issue.milestone_id == ms.id:
                issue.milestone_id = None
        for pr in self.config.pull_requests.values():
            if pr.milestone_id == ms.id:
                pr.milestone_id = None

        del self.config.milestones[ms.id]
        _now(self.config)
        _record_mutation(self.config)
        return {"message": f"Milestone {milestone_number} deleted"}

    # ── Pull Request Tools ───────────────────────────────────────────

    @tool
    def list_pull_requests(self, owner: str, repo: str, state: str = "open",
                           head: str = None, base: str = None,
                           sort: str = "created", direction: str = "desc",
                           per_page: int = 30, page: int = 1) -> dict:
        """Lists pull requests in a repository.

        Args:
            owner: Owner login.
            repo: Repository name.
            state: 'open', 'closed', 'all'.
            head: Filter by head branch.
            base: Filter by base branch.
            sort: 'created', 'updated', 'popularity', 'long-running'.
            direction: 'asc' or 'desc'.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        prs = [p for p in self.config.pull_requests.values() if p.repo_id == r.id]

        if state == "open":
            prs = [p for p in prs if p.state == "open"]
        elif state == "closed":
            prs = [p for p in prs if p.state == "closed"]

        if head:
            prs = [p for p in prs if p.head_branch == head]
        if base:
            prs = [p for p in prs if p.base_branch == base]

        reverse = direction == "desc"
        if sort == "updated":
            prs.sort(key=lambda p: p.updated_at, reverse=reverse)
        elif sort == "popularity":
            prs.sort(key=lambda p: p.comments_count, reverse=reverse)
        elif sort == "long-running":
            prs.sort(key=lambda p: p.created_at, reverse=not reverse)
        else:
            prs.sort(key=lambda p: p.created_at, reverse=reverse)

        return _paginate([p.model_dump() for p in prs], per_page, page)

    @tool
    def create_pull_request(self, owner: str, repo: str, title: str,
                            head: str, base: str, body: str = "",
                            draft: bool = False,
                            maintainer_can_modify: bool = False) -> dict:
        """Creates a pull request from head branch to base branch.

        Args:
            owner: Owner login.
            repo: Repository name.
            title: PR title.
            head: Head branch name.
            base: Base branch name.
            body: PR body.
            draft: Create as draft PR.
            maintainer_can_modify: Allow maintainer edits.

        Returns:
            PullRequest object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        # Validate branches exist
        head_branch = self._get_branch(r.id, head)
        if head_branch is None:
            raise RuntimeError(f"BranchNotFound: {head}")

        base_branch = self._get_branch(r.id, base)
        if base_branch is None:
            raise RuntimeError(f"BranchNotFound: {base}")

        # Check no existing open PR with same head -> base
        for p in self.config.pull_requests.values():
            if (p.repo_id == r.id and p.state == "open"
                    and p.head_branch == head and p.base_branch == base):
                raise RuntimeError("PullRequestAlreadyExists")

        # Check head has commits ahead of base (simplified: check SHA differs)
        if head_branch.commit_sha == base_branch.commit_sha:
            raise RuntimeError("NoCommitsBetweenBranches")

        if not title or len(title) > 4096:
            raise RuntimeError("InvalidPullRequestTitle")

        # Get PR number (shared with issues)
        num = self.config.repo_next_number.get(r.id, 1)
        self.config.repo_next_number[r.id] = num + 1

        self.config.pr_counter += 1
        pr_id = f"pr_{self.config.pr_counter}"

        actor = self._get_user(self.config.current_user)
        author_id = actor.id if actor else ""

        pr = PullRequest(
            id=pr_id,
            repo_id=r.id,
            number=num,
            title=title,
            body=body,
            state="open",
            draft=draft,
            head_branch=head,
            head_repo_id=r.id,
            head_sha=head_branch.commit_sha,
            base_branch=base,
            base_repo_id=r.id,
            author_id=author_id,
            mergeable=None,
            mergeable_state="unknown",
            created_at=ts,
            updated_at=ts,
        )
        self.config.pull_requests[pr_id] = pr

        _record_mutation(self.config)
        return pr.model_dump()

    @tool
    def get_pull_request(self, owner: str, repo: str,
                         pull_number: int) -> dict:
        """Returns a specific pull request by number.

        Args:
            owner: Owner login.
            repo: Repository name.
            pull_number: PR number.

        Returns:
            PullRequest object.
        """
        r = self._require_repo(owner, repo)
        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == r.id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"PullRequestNotFound: {pull_number}")

        # Compute mergeable
        if pr.state == "open":
            mergeable, mergeable_state = self._compute_pr_mergeable(pr)
            pr.mergeable = mergeable
            pr.mergeable_state = mergeable_state

        return pr.model_dump()

    @tool
    def update_pull_request(self, owner: str, repo: str, pull_number: int,
                            title: str = None, body: str = None,
                            state: str = None, base: str = None,
                            milestone: int = None, labels: list = None,
                            assignees: list = None) -> dict:
        """Updates a pull request's fields.

        Args:
            owner: Owner login.
            repo: Repository name.
            pull_number: PR number.
            title: New title.
            body: New body.
            state: 'open' or 'closed' (cannot reopen).
            base: Change base branch.
            milestone: Milestone number.
            labels: Replace labels.
            assignees: Replace assignees.

        Returns:
            Updated PullRequest object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == r.id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"PullRequestNotFound: {pull_number}")

        # State transition
        if state is not None and state != pr.state:
            if pr.state == "closed":
                raise RuntimeError("InvalidStateTransition")
            if state == "closed":
                pr.state = "closed"
                pr.closed_at = ts
                pr.merged = False
            # If state == "open" and already open, no-op

        # Draft can be marked as ready by setting draft=False via title/body update
        if title is not None:
            pr.title = title
            # If PR is draft and we're updating, we could allow marking as ready
            # But the standard way is to update the PR with draft: false
            # Since we don't have draft in update params, we handle it via state

        if body is not None:
            pr.body = body

        if base is not None:
            # Validate new base branch
            base_branch = self._get_branch(r.id, base)
            if base_branch is None:
                raise RuntimeError(f"BranchNotFound: {base}")
            pr.base_branch = base
            pr.base_repo_id = r.id
            pr.mergeable = None
            pr.mergeable_state = "unknown"

        if milestone is not None:
            if milestone == -1 or milestone == 0:
                pr.milestone_id = None
            else:
                ms = self._get_milestone_by_number(r.id, milestone)
                if ms is None:
                    raise RuntimeError(f"MilestoneNotFound: {milestone}")
                pr.milestone_id = ms.id

        if labels is not None:
            label_ids = []
            for lname in labels:
                lbl = self._get_label_by_name(r.id, lname)
                if lbl is None:
                    raise RuntimeError(f"LabelNotFound: {lname}")
                label_ids.append(lbl.id)
            pr.label_ids = label_ids

        if assignees is not None:
            assignee_ids = []
            for aname in assignees:
                u = self._get_user(aname)
                if u is None:
                    raise RuntimeError(f"AssigneeNotFound: {aname}")
                assignee_ids.append(u.id)
            pr.assignee_ids = assignee_ids[:10]

        pr.updated_at = ts
        _record_mutation(self.config)
        return pr.model_dump()

    @tool
    def merge_pull_request(self, owner: str, repo: str, pull_number: int,
                           commit_title: str = None,
                           commit_message: str = None,
                           merge_method: str = "merge") -> dict:
        """Merges an open pull request.

        Args:
            owner: Owner login.
            repo: Repository name.
            pull_number: PR number.
            commit_title: Custom title for merge commit.
            commit_message: Custom message for merge commit.
            merge_method: 'merge', 'squash', or 'rebase'.

        Returns:
            Merge response with commit SHA.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == r.id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"PullRequestNotFound: {pull_number}")

        if pr.state != "open":
            raise RuntimeError("PullRequestClosed")

        if pr.draft:
            raise RuntimeError("DraftPRCannotBeMerged")

        # Check head branch exists
        head_branch = self._get_branch(pr.head_repo_id, pr.head_branch)
        if head_branch is None:
            raise RuntimeError("MergeConflict")

        # Check base branch exists
        base_branch = self._get_branch(pr.base_repo_id, pr.base_branch)
        if base_branch is None:
            raise RuntimeError("MergeConflict")

        # Check branch protection rules
        bp = self.config.branch_protections.get(
            self._branch_key(pr.base_repo_id, pr.base_branch)
        )
        if bp is not None:
            # Required reviews
            if bp.required_pull_request_reviews:
                review_count = bp.required_pull_request_reviews.get("required_approving_review_count", 0)
                if review_count > 0:
                    latest_reviews = {}
                    for rev in self.config.pull_request_reviews.values():
                        if rev.pr_id == pr.id and rev.state not in ("DISMISSED", "PENDING"):
                            if rev.reviewer_id not in latest_reviews or (rev.submitted_at and latest_reviews[rev.reviewer_id].submitted_at and rev.submitted_at > latest_reviews[rev.reviewer_id].submitted_at):
                                latest_reviews[rev.reviewer_id] = rev
                    approved_count = sum(1 for rv in latest_reviews.values() if rv.state == "APPROVED")
                    has_changes = any(rv.state == "CHANGES_REQUESTED" for rv in latest_reviews.values())
                    if approved_count < review_count:
                        raise RuntimeError("MergeRequirementsNotMet")
                    if has_changes:
                        raise RuntimeError("MergeRequirementsNotMet")

            # Required status checks
            if bp.required_status_checks:
                contexts = bp.required_status_checks.get("contexts", [])
                for ctx in contexts:
                    ctx_statuses = [
                        s for s in self.config.commit_statuses.values()
                        if s.repo_id == pr.repo_id and s.sha == pr.head_sha and s.context == ctx
                    ]
                    if not ctx_statuses or ctx_statuses[-1].state != "success":
                        raise RuntimeError("MergeRequirementsNotMet")

                # Check strict mode (up-to-date)
                if bp.required_status_checks.get("strict", False):
                    # Check if head is behind base
                    # Simplified: check if base has newer commits
                    pass

            # Conversation resolution
            if bp.required_conversation_resolution:
                # Simplified: assume resolved
                pass

        # Create merge commit
        merge_sha = _make_sha(f"merge:{pr.id}:{ts}:{pr.head_sha}:{base_branch.commit_sha}")

        merge_commit = Commit(
            sha=merge_sha,
            repo_id=r.id,
            message=commit_message or f"Merge pull request #{pr.number} from {pr.head_branch}",
            author_name=self.config.current_user,
            author_email=f"{self.config.current_user}@example.com",
            committer_name=self.config.current_user,
            committer_email=f"{self.config.current_user}@example.com",
            created_at=ts,
        )
        self.config.commits[f"{r.id}::{merge_sha}"] = merge_commit

        # Update base branch to point to merge commit
        base_branch.commit_sha = merge_sha

        # Mark PR as merged
        actor = self._get_user(self.config.current_user)
        actor_id = actor.id if actor else ""

        pr.state = "closed"
        pr.merged = True
        pr.merge_commit_sha = merge_sha
        pr.merged_by_id = actor_id
        pr.merged_at = ts
        pr.closed_at = ts
        pr.mergeable = True
        pr.mergeable_state = "clean"
        pr.updated_at = ts

        # Delete head branch if configured
        if r.delete_branch_on_merge:
            head_b = self._get_branch(pr.head_repo_id, pr.head_branch)
            if head_b and not head_b.protected and pr.head_branch != r.default_branch:
                del self.config.branches[self._branch_key(pr.head_repo_id, pr.head_branch)]

        r.pushed_at = ts

        _record_mutation(self.config)
        return {
            "sha": merge_sha,
            "merged": True,
            "message": f"Pull request #{pr.number} merged"
        }

    @tool
    def update_pull_request_branch(self, owner: str, repo: str,
                                    pull_number: int,
                                    expected_head_sha: str = None) -> dict:
        """Updates the PR's head branch by merging base into head.

        Args:
            owner: Owner login.
            repo: Repository name.
            pull_number: PR number.
            expected_head_sha: Expected current head SHA for safety.

        Returns:
            Updated PullRequest object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == r.id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"PullRequestNotFound: {pull_number}")

        if pr.state != "open":
            raise RuntimeError("PullRequestNotMergeable")

        if expected_head_sha and pr.head_sha != expected_head_sha:
            raise RuntimeError("HeadBranchMismatch")

        head_branch = self._get_branch(pr.head_repo_id, pr.head_branch)
        if head_branch is None:
            raise RuntimeError("PullRequestNotMergeable")

        base_branch = self._get_branch(pr.base_repo_id, pr.base_branch)
        if base_branch is None:
            raise RuntimeError("PullRequestNotMergeable")

        # Simulate updating head by creating a new merge commit
        new_sha = _make_sha(f"update-branch:{pr.id}:{ts}:{head_branch.commit_sha}:{base_branch.commit_sha}")
        merge_commit = Commit(
            sha=new_sha,
            repo_id=r.id,
            message=f"Merge branch '{pr.base_branch}' into '{pr.head_branch}'",
            author_name=self.config.current_user,
            author_email=f"{self.config.current_user}@example.com",
            committer_name=self.config.current_user,
            committer_email=f"{self.config.current_user}@example.com",
            created_at=ts,
        )
        self.config.commits[f"{r.id}::{new_sha}"] = merge_commit

        # Update head branch
        head_branch.commit_sha = new_sha
        pr.head_sha = new_sha

        # Dismiss stale reviews if configured
        self._dismiss_stale_reviews(pr)

        pr.mergeable = None
        pr.mergeable_state = "unknown"
        pr.updated_at = ts

        _record_mutation(self.config)
        return pr.model_dump()

    @tool
    def request_pull_request_reviewers(self, owner: str, repo: str,
                                        pull_number: int,
                                        reviewers: list = None,
                                        team_reviewers: list = None) -> dict:
        """Requests reviews from specific users.

        Args:
            owner: Owner login.
            repo: Repository name.
            pull_number: PR number.
            reviewers: List of user logins.
            team_reviewers: List of team slugs.

        Returns:
            PullRequest object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == r.id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"PullRequestNotFound: {pull_number}")

        _now(self.config)
        reviewer_ids = set(pr.requested_reviewer_ids)

        if reviewers:
            for rname in reviewers:
                u = self._get_user(rname)
                if u is None:
                    raise RuntimeError(f"ReviewerNotCollaborator: {rname}")
                if len(reviewer_ids) < 10:
                    reviewer_ids.add(u.id)

        pr.requested_reviewer_ids = list(reviewer_ids)[:10]
        pr.updated_at = _timestamp(self.config)
        _record_mutation(self.config)
        return pr.model_dump()

    @tool
    def remove_pull_request_requested_reviewers(self, owner: str, repo: str,
                                                 pull_number: int,
                                                 reviewers: list = None,
                                                 team_reviewers: list = None) -> dict:
        """Removes requested reviewers from a PR.

        Args:
            owner: Owner login.
            repo: Repository name.
            pull_number: PR number.
            reviewers: List of user logins to remove.
            team_reviewers: List of team slugs.

        Returns:
            PullRequest object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == r.id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"PullRequestNotFound: {pull_number}")

        _now(self.config)
        if reviewers:
            for rname in reviewers:
                u = self._get_user(rname)
                if u and u.id in pr.requested_reviewer_ids:
                    pr.requested_reviewer_ids.remove(u.id)

        pr.updated_at = _timestamp(self.config)
        _record_mutation(self.config)
        return pr.model_dump()

    @tool
    def list_pull_request_reviews(self, owner: str, repo: str,
                                   pull_number: int, per_page: int = 30,
                                   page: int = 1) -> dict:
        """Lists all reviews on a pull request.

        Args:
            owner: Owner login.
            repo: Repository name.
            pull_number: PR number.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == r.id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"PullRequestNotFound: {pull_number}")

        reviews = [rv for rv in self.config.pull_request_reviews.values()
                   if rv.pr_id == pr.id]
        reviews.sort(key=lambda rv: rv.submitted_at or "")
        return _paginate([rv.model_dump() for rv in reviews], per_page, page)

    @tool
    def create_pull_request_review(self, owner: str, repo: str,
                                    pull_number: int, body: str = "",
                                    event: str = "COMMENT",
                                    commit_sha: str = None) -> dict:
        """Submits a review on a pull request.

        Args:
            owner: Owner login.
            repo: Repository name.
            pull_number: PR number.
            body: Review body.
            event: 'APPROVE', 'REQUEST_CHANGES', 'COMMENT'.
            commit_sha: SHA of commit being reviewed.

        Returns:
            PullRequestReview object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == r.id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"PullRequestNotFound: {pull_number}")

        if pr.draft and event in ("APPROVE", "REQUEST_CHANGES"):
            raise RuntimeError("DraftReviewNotAllowed")

        actor = self._get_user(self.config.current_user)
        reviewer_id = actor.id if actor else ""

        # Self-review prevention
        if event == "APPROVE" and reviewer_id == pr.author_id:
            raise RuntimeError("SelfReviewNotAllowed")

        # Map event to state
        state_map = {
            "APPROVE": "APPROVED",
            "REQUEST_CHANGES": "CHANGES_REQUESTED",
            "COMMENT": "COMMENTED",
        }
        review_state = state_map.get(event, "COMMENTED")

        rev_sha = commit_sha or pr.head_sha

        # Replace existing non-dismissed review by same reviewer (G30)
        for existing in list(self.config.pull_request_reviews.values()):
            if existing.pr_id == pr.id and existing.reviewer_id == reviewer_id and existing.state != "DISMISSED":
                existing.state = "DISMISSED"

        self.config.review_counter += 1
        review_id = f"review_{self.config.review_counter}"

        review = PullRequestReview(
            id=review_id,
            pr_id=pr.id,
            reviewer_id=reviewer_id,
            state=review_state,
            body=body,
            commit_sha=rev_sha,
            submitted_at=ts,
        )
        self.config.pull_request_reviews[review_id] = review

        pr.updated_at = ts
        _record_mutation(self.config)
        return review.model_dump()

    @tool
    def dismiss_pull_request_review(self, owner: str, repo: str,
                                     pull_number: int, review_id: str,
                                     message: str = "") -> dict:
        """Dismisses a review.

        Args:
            owner: Owner login.
            repo: Repository name.
            pull_number: PR number.
            review_id: Review ID.
            message: Dismissal reason.

        Returns:
            PullRequestReview object.
        """
        _check_rate_limit(self.config)
        self._require_repo(owner, repo)
        review = self._require_review(review_id)
        _now(self.config)

        # Validate PR exists
        pr = self._get_pr(review.pr_id)
        if pr is None:
            raise RuntimeError("PullRequestNotFound")

        if review.state not in ("APPROVED", "CHANGES_REQUESTED"):
            raise RuntimeError("ReviewNotDismissible")

        review.state = "DISMISSED"
        _record_mutation(self.config)
        return review.model_dump()

    @tool
    def list_pull_request_commits(self, owner: str, repo: str,
                                   pull_number: int, per_page: int = 30,
                                   page: int = 1) -> dict:
        """Lists commits on the PR's head branch not in base.

        Args:
            owner: Owner login.
            repo: Repository name.
            pull_number: PR number.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == r.id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"PullRequestNotFound: {pull_number}")

        # Get commits on head branch
        head_branch = self._get_branch(pr.head_repo_id, pr.head_branch)
        if head_branch:
            commit = self.config.commits.get(f"{pr.head_repo_id}::{head_branch.commit_sha}")
            commits = [commit] if commit else []
            pr.commits_count = len(commits)
        else:
            commits = []

        return _paginate([c.model_dump() for c in commits if c], per_page, page)

    @tool
    def list_pull_request_files(self, owner: str, repo: str,
                                 pull_number: int, per_page: int = 30,
                                 page: int = 1) -> dict:
        """Lists changed files in the PR with stats.

        Args:
            owner: Owner login.
            repo: Repository name.
            pull_number: PR number.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        # Validate PR exists
        found = False
        for p in self.config.pull_requests.values():
            if p.repo_id == r.id and p.number == pull_number:
                found = True
                break
        if not found:
            raise RuntimeError(f"PullRequestNotFound: {pull_number}")

        # Return simulated file list
        files = [
            {"filename": "README.md", "additions": 10, "deletions": 0, "changes": 10},
            {"filename": "src/main.py", "additions": 45, "deletions": 12, "changes": 57},
        ]
        return _paginate(files, per_page, page)

    # ── Commit Status Tools ──────────────────────────────────────────

    @tool
    def list_commit_statuses(self, owner: str, repo: str, sha: str,
                              per_page: int = 30, page: int = 1) -> dict:
        """Lists commit statuses for a given commit SHA.

        Args:
            owner: Owner login.
            repo: Repository name.
            sha: 40-char commit SHA.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        # Check commit exists
        if self.config.commits.get(f"{r.id}::{sha}") is None:
            raise RuntimeError("CommitNotFound")

        statuses = [s for s in self.config.commit_statuses.values()
                    if s.repo_id == r.id and s.sha == sha]
        statuses.sort(key=lambda s: s.updated_at)
        return _paginate([s.model_dump() for s in statuses], per_page, page)

    @tool
    def create_commit_status(self, owner: str, repo: str, sha: str,
                              state: str, target_url: str = None,
                              description: str = "",
                              context: str = "default") -> dict:
        """Creates or updates a commit status.

        Args:
            owner: Owner login.
            repo: Repository name.
            sha: Commit SHA.
            state: 'pending', 'success', 'failure', 'error'.
            target_url: Optional URL.
            description: Max 140 chars.
            context: Max 255 chars, unique per commit.

        Returns:
            CommitStatus object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        if self.config.commits.get(f"{r.id}::{sha}") is None:
            raise RuntimeError("CommitNotFound")

        # Look for existing status with same context (G33)
        existing = None
        for s in self.config.commit_statuses.values():
            if s.repo_id == r.id and s.sha == sha and s.context == context:
                existing = s
                break

        actor = self._get_user(self.config.current_user)
        creator_id = actor.id if actor else ""

        if existing:
            existing.state = state
            existing.description = description[:140]
            if target_url is not None:
                existing.target_url = target_url
            existing.updated_at = ts
            result = existing
        else:
            self.config.status_counter += 1
            status_id = f"status_{self.config.status_counter}"
            new_status = CommitStatus(
                id=status_id,
                repo_id=r.id,
                sha=sha,
                state=state,
                description=description[:140],
                context=context,
                target_url=target_url,
                creator_id=creator_id,
                created_at=ts,
                updated_at=ts,
            )
            self.config.commit_statuses[status_id] = new_status
            result = new_status

        _record_mutation(self.config)
        return result.model_dump()

    @tool
    def get_combined_status(self, owner: str, repo: str, sha: str) -> dict:
        """Returns the combined commit status for a given SHA.

        Args:
            owner: Owner login.
            repo: Repository name.
            sha: Commit SHA.

        Returns:
            Dict with state and statuses.
        """
        r = self._require_repo(owner, repo)
        if self.config.commits.get(f"{r.id}::{sha}") is None:
            raise RuntimeError("CommitNotFound")

        combined = self._compute_combined_status(r.id, sha)
        statuses = [s for s in self.config.commit_statuses.values()
                    if s.repo_id == r.id and s.sha == sha]
        return {
            "state": combined,
            "statuses": [s.model_dump() for s in statuses]
        }

    # ── Workflow Tools ───────────────────────────────────────────────

    @tool
    def list_workflows(self, owner: str, repo: str, per_page: int = 30,
                        page: int = 1) -> dict:
        """Lists all workflows in a repository.

        Args:
            owner: Owner login.
            repo: Repository name.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        wfs = [w for w in self.config.workflows.values() if w.repo_id == r.id]
        wfs.sort(key=lambda w: w.name)
        return _paginate([w.model_dump() for w in wfs], per_page, page)

    @tool
    def get_workflow(self, owner: str, repo: str, workflow_id: str) -> dict:
        """Returns a specific workflow by ID.

        Args:
            owner: Owner login.
            repo: Repository name.
            workflow_id: Workflow ID.

        Returns:
            Workflow object.
        """
        self._require_repo(owner, repo)
        wf = self.config.workflows.get(workflow_id)
        if wf is None:
            raise RuntimeError(f"WorkflowNotFound: {workflow_id}")
        return wf.model_dump()

    @tool
    def list_workflow_runs(self, owner: str, repo: str, workflow_id: str = None,
                            actor: str = None, branch: str = None,
                            event: str = None, status: str = None,
                            per_page: int = 30, page: int = 1) -> dict:
        """Lists workflow runs.

        Args:
            owner: Owner login.
            repo: Repository name.
            workflow_id: Optional workflow ID filter.
            actor: Filter by actor login.
            branch: Filter by branch.
            event: Filter by trigger event.
            status: Filter by status.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        runs = [wr for wr in self.config.workflow_runs.values() if wr.repo_id == r.id]

        if workflow_id:
            runs = [wr for wr in runs if wr.workflow_id == workflow_id]
            wf = self.config.workflows.get(workflow_id)
            if wf is None:
                raise RuntimeError(f"WorkflowNotFound: {workflow_id}")
        if actor:
            user = self._get_user(actor)
            if user:
                runs = [wr for wr in runs if wr.actor_id == user.id]
        if branch:
            runs = [wr for wr in runs if wr.head_branch == branch]
        if event:
            runs = [wr for wr in runs if wr.event == event]
        if status:
            runs = [wr for wr in runs if wr.status == status]

        runs.sort(key=lambda wr: wr.created_at, reverse=True)
        return _paginate([wr.model_dump() for wr in runs], per_page, page)

    @tool
    def get_workflow_run(self, owner: str, repo: str, run_id: str) -> dict:
        """Returns a specific workflow run.

        Args:
            owner: Owner login.
            repo: Repository name.
            run_id: Workflow run ID.

        Returns:
            WorkflowRun object.
        """
        self._require_repo(owner, repo)
        wr = self._require_workflow_run(run_id)
        return wr.model_dump()

    @tool
    def cancel_workflow_run(self, owner: str, repo: str, run_id: str) -> dict:
        """Cancels a queued or in_progress workflow run.

        Args:
            owner: Owner login.
            repo: Repository name.
            run_id: Workflow run ID.

        Returns:
            WorkflowRun object.
        """
        _check_rate_limit(self.config)
        self._require_repo(owner, repo)
        wr = self._require_workflow_run(run_id)
        _now(self.config)

        if wr.status not in ("queued", "in_progress"):
            raise RuntimeError("WorkflowRunNotCancellable")

        wr.status = "completed"
        wr.conclusion = "cancelled"
        wr.updated_at = _timestamp(self.config)

        # Cancel related jobs
        for job in self.config.workflow_jobs.values():
            if job.run_id == wr.id and job.status in ("queued", "in_progress"):
                job.status = "completed"
                job.conclusion = "cancelled"

        _record_mutation(self.config)
        return wr.model_dump()

    @tool
    def rerun_workflow(self, owner: str, repo: str, run_id: str) -> dict:
        """Re-runs a completed workflow run.

        Args:
            owner: Owner login.
            repo: Repository name.
            run_id: Original workflow run ID.

        Returns:
            New WorkflowRun object.
        """
        _check_rate_limit(self.config)
        self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        original = self._require_workflow_run(run_id)

        if original.status != "completed":
            raise RuntimeError("WorkflowRunNotRerunnable")

        # Create new run
        wf = self.config.workflows.get(original.workflow_id)
        if wf is None:
            raise RuntimeError("WorkflowRunNotRerunnable")

        self.config.wf_run_counter += 1
        new_run_id = f"wfrun_{self.config.wf_run_counter}"

        new_run = WorkflowRun(
            id=new_run_id,
            repo_id=original.repo_id,
            workflow_id=original.workflow_id,
            run_number=original.run_number,
            event=original.event,
            head_branch=original.head_branch,
            head_sha=original.head_sha,
            status="queued",
            run_attempt=original.run_attempt + 1,
            actor_id=original.actor_id,
            triggering_actor_id=original.triggering_actor_id,
            created_at=ts,
            updated_at=ts,
        )
        self.config.workflow_runs[new_run_id] = new_run

        _record_mutation(self.config)
        return new_run.model_dump()

    @tool
    def list_workflow_jobs(self, owner: str, repo: str, run_id: str,
                            per_page: int = 30, page: int = 1) -> dict:
        """Lists jobs in a workflow run.

        Args:
            owner: Owner login.
            repo: Repository name.
            run_id: Workflow run ID.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        self._require_repo(owner, repo)
        self._require_workflow_run(run_id)

        jobs = [j for j in self.config.workflow_jobs.values() if j.run_id == run_id]
        jobs.sort(key=lambda j: j.name)
        return _paginate([j.model_dump() for j in jobs], per_page, page)

    @tool
    def get_workflow_job(self, owner: str, repo: str, job_id: str) -> dict:
        """Returns a job with its steps.

        Args:
            owner: Owner login.
            repo: Repository name.
            job_id: Job ID.

        Returns:
            WorkflowJob object.
        """
        self._require_repo(owner, repo)
        job = self._require_job(job_id)
        return job.model_dump()

    # ── Branch Protection Tools ──────────────────────────────────────

    @tool
    def get_branch_protection(self, owner: str, repo: str,
                               branch: str) -> dict:
        """Returns branch protection rules for a branch.

        Args:
            owner: Owner login.
            repo: Repository name.
            branch: Branch name.

        Returns:
            BranchProtection object.
        """
        r = self._require_repo(owner, repo)
        b = self._require_branch(r.id, branch)

        bp = self.config.branch_protections.get(self._branch_key(r.id, branch))
        if bp is None:
            raise RuntimeError("BranchNotProtected")

        return bp.model_dump()

    @tool
    def update_branch_protection(self, owner: str, repo: str, branch: str,
                                  required_status_checks: dict = None,
                                  required_pull_request_reviews: dict = None,
                                  enforce_admins: bool = None,
                                  restrictions: dict = None,
                                  required_conversation_resolution: bool = None,
                                  required_linear_history: bool = None,
                                  allow_force_pushes: bool = None,
                                  allow_deletions: bool = None,
                                  lock_branch: bool = None) -> dict:
        """Creates or replaces branch protection rules.

        Args:
            owner: Owner login.
            repo: Repository name.
            branch: Branch name.
            required_status_checks: {strict, contexts, checks}.
            required_pull_request_reviews: {required_approving_review_count, ...}.
            enforce_admins: Apply rules to admins.
            restrictions: {users, teams, apps}.
            required_conversation_resolution: Require resolved conversations.
            required_linear_history: Require linear history.
            allow_force_pushes: Allow force pushes.
            allow_deletions: Allow deletions.
            lock_branch: Lock branch.

        Returns:
            BranchProtection object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        b = self._require_branch(r.id, branch)
        _now(self.config)

        # Validate required_pull_request_reviews
        if required_pull_request_reviews is not None:
            review_count = required_pull_request_reviews.get("required_approving_review_count", 0)
            if review_count < 1 or review_count > 6:
                raise RuntimeError("InvalidProtectionRule")

        # Validate required_status_checks contexts (G39)
        if required_status_checks is not None:
            contexts = required_status_checks.get("contexts", [])
            for ctx in contexts:
                # Check if context exists in any commit status or check run in this repo
                found = any(
                    s.context == ctx and s.repo_id == r.id
                    for s in self.config.commit_statuses.values()
                )
                if not found:
                    found = any(
                        cr.name == ctx and cr.repo_id == r.id
                        for cr in self.config.check_runs.values()
                    )
                if not found:
                    raise RuntimeError(f"InvalidProtectionRule: context '{ctx}' not found")

        # Create or update branch protection
        bp_key = self._branch_key(r.id, branch)
        if bp_key in self.config.branch_protections:
            bp = self.config.branch_protections[bp_key]
        else:
            bp = BranchProtection(repo_id=r.id, branch=branch)
            self.config.branch_protections[bp_key] = bp

        if required_status_checks is not None:
            bp.required_status_checks = required_status_checks
        if required_pull_request_reviews is not None:
            bp.required_pull_request_reviews = required_pull_request_reviews
        if enforce_admins is not None:
            bp.enforce_admins = enforce_admins
        if restrictions is not None:
            bp.restrictions = restrictions
        if required_conversation_resolution is not None:
            bp.required_conversation_resolution = required_conversation_resolution
        if required_linear_history is not None:
            bp.required_linear_history = required_linear_history
        if allow_force_pushes is not None:
            bp.allow_force_pushes = allow_force_pushes
        if allow_deletions is not None:
            bp.allow_deletions = allow_deletions
        if lock_branch is not None:
            bp.lock_branch = lock_branch

        # Mark branch as protected
        b.protected = True

        _record_mutation(self.config)
        return bp.model_dump()

    @tool
    def remove_branch_protection(self, owner: str, repo: str,
                                  branch: str) -> dict:
        """Removes branch protection from a branch.

        Args:
            owner: Owner login.
            repo: Repository name.
            branch: Branch name.

        Returns:
            Success message.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        b = self._require_branch(r.id, branch)
        _now(self.config)

        bp_key = self._branch_key(r.id, branch)
        if bp_key not in self.config.branch_protections:
            raise RuntimeError("BranchNotProtected")

        del self.config.branch_protections[bp_key]
        b.protected = False

        _record_mutation(self.config)
        return {"message": f"Branch protection removed from {branch}"}

    @tool
    def get_admin_branch_protection(self, owner: str, repo: str,
                                     branch: str) -> dict:
        """Returns whether admin enforcement is active.

        Args:
            owner: Owner login.
            repo: Repository name.
            branch: Branch name.

        Returns:
            Dict with enforce_admins.
        """
        r = self._require_repo(owner, repo)
        self._require_branch(r.id, branch)

        bp_key = self._branch_key(r.id, branch)
        bp = self.config.branch_protections.get(bp_key)
        if bp is None:
            raise RuntimeError("BranchNotProtected")

        return {"enforce_admins": bp.enforce_admins}

    # ── Release Tools ────────────────────────────────────────────────

    @tool
    def list_releases(self, owner: str, repo: str, per_page: int = 30,
                       page: int = 1) -> dict:
        """Lists releases in a repository.

        Args:
            owner: Owner login.
            repo: Repository name.
            per_page: Items per page.
            page: Page number.

        Returns:
            Paginated dict with items and has_next.
        """
        r = self._require_repo(owner, repo)
        releases = [rl for rl in self.config.releases.values() if rl.repo_id == r.id]
        # Filter out draft releases for non-collaborators
        current_user_login = self.config.current_user
        current_user_obj = self._get_user(current_user_login)
        is_owner_or_admin = (current_user_login == owner or
                             (current_user_obj is not None and current_user_obj.site_admin))
        if not is_owner_or_admin:
            releases = [rl for rl in releases if not rl.draft]
        releases.sort(key=lambda rl: rl.created_at, reverse=True)
        return _paginate([rl.model_dump() for rl in releases], per_page, page)

    @tool
    def get_release(self, owner: str, repo: str, release_id: str) -> dict:
        """Returns a specific release by ID.

        Args:
            owner: Owner login.
            repo: Repository name.
            release_id: Release ID.

        Returns:
            Release object.
        """
        self._require_repo(owner, repo)
        rl = self._require_release(release_id)
        return rl.model_dump()

    @tool
    def create_release(self, owner: str, repo: str, tag_name: str,
                        target_commitish: str = None,
                        name: str = "", body: str = "",
                        draft: bool = False,
                        prerelease: bool = False) -> dict:
        """Creates a release for a given tag.

        Args:
            owner: Owner login.
            repo: Repository name.
            tag_name: e.g. 'v1.0.0'.
            target_commitish: Branch name or SHA (default: default_branch).
            name: Release name.
            body: Release body, max 50000.
            draft: Whether this is a draft.
            prerelease: Whether this is a prerelease.

        Returns:
            Release object.
        """
        _check_rate_limit(self.config)
        r = self._require_repo(owner, repo)
        _now(self.config)
        ts = _timestamp(self.config)

        # Check max 1000 releases
        repo_releases = [rl for rl in self.config.releases.values() if rl.repo_id == r.id]
        if len(repo_releases) >= 1000:
            raise RuntimeError("ReleaseLimitExceeded")

        # Check tag uniqueness
        for rl in repo_releases:
            if rl.tag_name == tag_name:
                # Check if target differs
                if rl.target_commitish != (target_commitish or r.default_branch):
                    raise RuntimeError("TagAlreadyExistsWithDifferentTarget")
                # Same tag, can't create duplicate
                raise RuntimeError("ReleaseCreationFailed")

        target = target_commitish or r.default_branch

        # Check if target_commitish exists as branch
        target_branch = self._get_branch(r.id, target)
        published_at = ts if not draft else None
        if target_branch is None:
            # Check if it's a commit SHA
            commit = self.config.commits.get(f"{r.id}::{target}")
            if commit is None:
                # Non-existent branch -> create as draft
                draft = True
                published_at = None

        self.config.release_counter += 1
        release_id = f"release_{self.config.release_counter}"

        release = Release(
            id=release_id,
            repo_id=r.id,
            tag_name=tag_name,
            target_commitish=target,
            name=name[:100],
            body=body[:50000],
            draft=draft,
            prerelease=prerelease,
            created_at=ts,
            published_at=published_at,
        )
        self.config.releases[release_id] = release

        _record_mutation(self.config)
        return release.model_dump()

    @tool
    def update_release(self, owner: str, repo: str, release_id: str,
                        tag_name: str = None, target_commitish: str = None,
                        name: str = None, body: str = None,
                        draft: bool = None, prerelease: bool = None) -> dict:
        """Updates a release's fields.

        Args:
            owner: Owner login.
            repo: Repository name.
            release_id: Release ID.
            tag_name: New tag name.
            target_commitish: New target.
            name: New name.
            body: New body.
            draft: Draft status.
            prerelease: Prerelease status.

        Returns:
            Updated Release object.
        """
        _check_rate_limit(self.config)
        self._require_repo(owner, repo)
        rl = self._require_release(release_id)
        _now(self.config)
        ts = _timestamp(self.config)

        if tag_name is not None:
            rl.tag_name = tag_name
        if target_commitish is not None:
            rl.target_commitish = target_commitish
        if name is not None:
            rl.name = name[:100]
        if body is not None:
            rl.body = body[:50000]
        if draft is not None:
            rl.draft = draft
            rl.published_at = None if draft else ts
        if prerelease is not None:
            rl.prerelease = prerelease

        _record_mutation(self.config)
        return rl.model_dump()

    @tool
    def delete_release(self, owner: str, repo: str, release_id: str) -> dict:
        """Deletes a release (does not delete tag).

        Args:
            owner: Owner login.
            repo: Repository name.
            release_id: Release ID.

        Returns:
            Success message.
        """
        _check_rate_limit(self.config)
        self._require_repo(owner, repo)
        rl = self._require_release(release_id)
        del self.config.releases[release_id]
        _now(self.config)
        _record_mutation(self.config)
        return {"message": f"Release {release_id} deleted"}


TOOL_CLASS = DevPlatform