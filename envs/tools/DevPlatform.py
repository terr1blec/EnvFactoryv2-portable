from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
import re
import uuid
import time

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class User(BaseModel):
    """A platform user or organization."""
    id: str = Field(default="", description="Auto-generated user ID, prefix 'user_'")
    login: str = Field(default="", description="Username, 1-39 chars, unique, alphanumeric/hyphen")
    type: str = Field(default="User", description="'User' or 'Organization'")
    site_admin: bool = Field(default=False, description="Whether user is a site admin")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class Repository(BaseModel):
    """A software repository."""
    id: str = Field(default="", description="Auto-generated repository ID, prefix 'repo_'")
    name: str = Field(default="", description="Repository name, 1-100 chars, alphanumeric/hyphen/underscore/period, unique per owner")
    owner: str = Field(default="", description="User or organization login that owns the repository")
    full_name: str = Field(default="", description="Computed as '{owner}/{name}'")
    description: str = Field(default="", description="Short description, max 500 characters")
    private: bool = Field(default=False, description="Whether the repository is private")
    default_branch: str = Field(default="main", description="Default branch name")
    visibility: str = Field(default="public", description="'public' or 'private'")
    fork: bool = Field(default=False, description="Whether this repository is a fork")
    allow_merge_commit: bool = Field(default=True, description="Allow merge commits")
    allow_squash_merge: bool = Field(default=True, description="Allow squash merges")
    allow_rebase_merge: bool = Field(default=True, description="Allow rebase merges")
    delete_branch_on_merge: bool = Field(default=False, description="Auto-delete head branch on merge")
    archived: bool = Field(default=False, description="Whether the repository is archived")
    disabled: bool = Field(default=False, description="Immutable system flag for disabled repos")
    has_issues: bool = Field(default=True, description="Whether issues are enabled")
    has_wiki: bool = Field(default=True, description="Whether wiki is enabled")
    has_projects: bool = Field(default=True, description="Whether projects are enabled")
    open_issues_count: int = Field(default=0, ge=0, description="Number of open issues, computed")
    forks_count: int = Field(default=0, ge=0, description="Number of forks, computed")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 last update timestamp")
    pushed_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 last push timestamp")
    topics: List[str] = Field(default=[], description="List of topics, max 20")


class Branch(BaseModel):
    """A named branch in a repository."""
    name: str = Field(default="", description="Branch name, unique per repository")
    repo_id: str = Field(default="", description="FK to Repository")
    commit_sha: str = Field(default="", description="40-character SHA of the tip commit")
    protected: bool = Field(default=False, description="Computed from BranchProtection rules")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")


class Commit(BaseModel):
    """A single commit."""
    sha: str = Field(default="", description="40-character hex SHA")
    repo_id: str = Field(default="", description="FK to Repository")
    message: str = Field(default="", description="Commit message")
    author_name: str = Field(default="", description="Author display name")
    author_email: str = Field(default="", description="Author email")
    committer_name: str = Field(default="", description="Committer display name")
    committer_email: str = Field(default="", description="Committer email")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 commit timestamp")


class Label(BaseModel):
    """A label for issues and pull requests."""
    id: str = Field(default="", description="Auto-generated label ID")
    repo_id: str = Field(default="", description="FK to Repository")
    name: str = Field(default="", description="Label name, 1-100 chars, unique per repo")
    description: str = Field(default="", description="Short description, max 100 chars")
    color: str = Field(default="000000", description="6-character hex color code, e.g., 'f29513'")
    is_default: bool = Field(default=False, description="Whether this is a default label")


class Milestone(BaseModel):
    """A milestone for tracking issues and PRs."""
    id: str = Field(default="", description="Auto-generated milestone ID")
    repo_id: str = Field(default="", description="FK to Repository")
    number: int = Field(default=0, ge=0, description="Auto-increment per repository")
    title: str = Field(default="", description="Milestone title, 1-255 chars, unique per repo")
    description: str = Field(default="", description="Description, max 500 chars")
    state: str = Field(default="open", description="'open' or 'closed'")
    due_on: Optional[str] = Field(default=None, description="ISO 8601 due date, nullable")
    open_issues: int = Field(default=0, ge=0, description="Computed count of open issues")
    closed_issues: int = Field(default=0, ge=0, description="Computed count of closed issues")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 last update timestamp")
    closed_at: Optional[str] = Field(default=None, description="ISO 8601 close timestamp, nullable")


class Issue(BaseModel):
    """A tracked issue in a repository."""
    id: str = Field(default="", description="Auto-generated issue ID, prefix 'issue_'")
    repo_id: str = Field(default="", description="FK to Repository")
    number: int = Field(default=0, ge=0, description="Auto-increment per repository, starts at 1")
    title: str = Field(default="", description="Issue title, 1-4096 chars")
    body: str = Field(default="", description="Issue body, max 65536 chars")
    state: str = Field(default="open", description="'open' or 'closed'")
    state_reason: Optional[str] = Field(default=None, description="Nullable: 'completed', 'not_planned', 'reopened', 'duplicate', or null")
    author_id: str = Field(default="", description="FK to User")
    assignee_ids: List[str] = Field(default=[], description="List of assigned user IDs, max 10")
    label_ids: List[str] = Field(default=[], description="List of label IDs")
    milestone_id: Optional[str] = Field(default=None, description="FK to Milestone, nullable")
    locked: bool = Field(default=False, description="Whether conversation is locked")
    comments_count: int = Field(default=0, ge=0, description="Computed number of comments")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 last update timestamp")
    closed_at: Optional[str] = Field(default=None, description="ISO 8601 close timestamp, nullable")


class IssueComment(BaseModel):
    """A comment on an issue or pull request."""
    id: str = Field(default="", description="Auto-generated comment ID")
    issue_id: str = Field(default="", description="FK to Issue")
    author_id: str = Field(default="", description="FK to User")
    body: str = Field(default="", description="Comment body, max 65536 chars")
    resolved: bool = Field(default=False, description="Whether the conversation is resolved")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 last update timestamp")


class PullRequest(BaseModel):
    """A pull request proposing changes."""
    id: str = Field(default="", description="Auto-generated PR ID, prefix 'pr_'")
    repo_id: str = Field(default="", description="FK to Repository")
    number: int = Field(default=0, ge=0, description="Auto-increment per repo, shares sequence with issues")
    title: str = Field(default="", description="PR title, 1-4096 chars")
    body: str = Field(default="", description="PR body, max 65536 chars")
    state: str = Field(default="open", description="'open' or 'closed'")
    merged: bool = Field(default=False, description="Computed whether merged")
    merge_commit_sha: Optional[str] = Field(default=None, description="40-char SHA of merge commit, nullable")
    draft: bool = Field(default=False, description="Whether PR is a draft")
    head_branch: str = Field(default="", description="Name of head branch")
    head_repo_id: str = Field(default="", description="FK to Repository, may differ for cross-repo")
    head_sha: str = Field(default="", description="40-char SHA of head commit")
    base_branch: str = Field(default="", description="Name of base branch")
    base_repo_id: str = Field(default="", description="FK to Repository")
    author_id: str = Field(default="", description="FK to User")
    assignee_ids: List[str] = Field(default=[], description="List of assigned user IDs, max 10")
    label_ids: List[str] = Field(default=[], description="List of label IDs")
    milestone_id: Optional[str] = Field(default=None, description="FK to Milestone, nullable")
    requested_reviewer_ids: List[str] = Field(default=[], description="List of requested reviewer user IDs")
    mergeable: Optional[bool] = Field(default=None, description="null if not yet computed, otherwise boolean")
    mergeable_state: str = Field(default="unknown", description="'unknown', 'clean', 'unstable', 'dirty', 'blocked', 'behind'")
    merged_by_id: Optional[str] = Field(default=None, description="FK to User who merged, nullable")
    merged_at: Optional[str] = Field(default=None, description="ISO 8601 merge timestamp, nullable")
    closed_at: Optional[str] = Field(default=None, description="ISO 8601 close timestamp, nullable")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 last update timestamp")
    comments_count: int = Field(default=0, ge=0, description="Computed total comments")
    review_comments_count: int = Field(default=0, ge=0, description="Computed review comments")
    commits_count: int = Field(default=0, ge=0, description="Computed number of commits")
    additions: int = Field(default=0, ge=0, description="Computed lines added")
    deletions: int = Field(default=0, ge=0, description="Computed lines deleted")
    changed_files: int = Field(default=0, ge=0, description="Computed number of changed files")


class PullRequestReview(BaseModel):
    """A review on a pull request."""
    id: str = Field(default="", description="Auto-generated review ID")
    pr_id: str = Field(default="", description="FK to PullRequest")
    reviewer_id: str = Field(default="", description="FK to User")
    state: str = Field(default="PENDING", description="'APPROVED', 'CHANGES_REQUESTED', 'COMMENTED', 'DISMISSED', 'PENDING'")
    body: str = Field(default="", description="Review body, max 65536 chars")
    commit_sha: str = Field(default="", description="SHA of commit reviewed")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 submission timestamp, nullable if PENDING")


class Workflow(BaseModel):
    """A reusable workflow."""
    id: str = Field(default="", description="Auto-generated workflow ID")
    repo_id: str = Field(default="", description="FK to Repository")
    name: str = Field(default="", description="Workflow name, max 256 chars")
    path: str = Field(default="", description="File path, e.g., '.github/workflows/ci.yml'")
    state: str = Field(default="active", description="'active', 'disabled_manually', 'disabled_inactivity'")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 last update timestamp")


class WorkflowRun(BaseModel):
    """A single execution of a workflow."""
    id: str = Field(default="", description="Auto-generated run ID")
    repo_id: str = Field(default="", description="FK to Repository")
    workflow_id: str = Field(default="", description="FK to Workflow")
    run_number: int = Field(default=0, ge=0, description="Auto-increment per workflow")
    event: str = Field(default="push", description="Trigger event: 'push', 'pull_request', 'workflow_dispatch', etc.")
    head_branch: str = Field(default="", description="Branch name for the run")
    head_sha: str = Field(default="", description="SHA of the commit the run is for")
    status: str = Field(default="queued", description="'queued', 'in_progress', 'completed', 'waiting', 'requested', 'pending'")
    conclusion: Optional[str] = Field(default=None, description="Nullable: 'success', 'failure', 'cancelled', 'neutral', 'skipped', 'timed_out', 'action_required', 'stale'")
    run_attempt: int = Field(default=1, ge=1, description="Starts at 1, incremented on rerun")
    actor_id: str = Field(default="", description="FK to User who triggered the run")
    triggering_actor_id: str = Field(default="", description="FK to User who triggered the initial run")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 last update timestamp")
    run_started_at: Optional[str] = Field(default=None, description="ISO 8601 when run started, nullable")


class WorkflowJob(BaseModel):
    """A job within a workflow run."""
    id: str = Field(default="", description="Auto-generated job ID")
    run_id: str = Field(default="", description="FK to WorkflowRun")
    name: str = Field(default="", description="Job name")
    status: str = Field(default="queued", description="'queued', 'in_progress', 'completed'")
    conclusion: Optional[str] = Field(default=None, description="Nullable: 'success', 'failure', 'cancelled', 'skipped'")
    started_at: Optional[str] = Field(default=None, description="ISO 8601 start timestamp, nullable")
    completed_at: Optional[str] = Field(default=None, description="ISO 8601 completion timestamp, nullable")
    step_count: int = Field(default=0, ge=0, description="Number of steps")
    needs: List[str] = Field(default=[], description="List of job IDs this job depends on")
    timeout_minutes: int = Field(default=60, ge=0, le=360, description="Maximum job execution time in minutes, max 360")


class CommitStatus(BaseModel):
    """A commit status check."""
    id: str = Field(default="", description="Auto-generated status ID")
    repo_id: str = Field(default="", description="FK to Repository")
    sha: str = Field(default="", description="40-char SHA of the commit")
    state: str = Field(default="pending", description="'pending', 'success', 'failure', 'error'")
    description: str = Field(default="", description="Short description, max 140 chars")
    context: str = Field(default="default", description="Status context string, max 255 chars")
    target_url: Optional[str] = Field(default=None, description="URL for details, nullable")
    creator_id: str = Field(default="", description="FK to User")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 last update timestamp")


class CheckRun(BaseModel):
    """A check run for a commit."""
    id: str = Field(default="", description="Auto-generated check run ID")
    repo_id: str = Field(default="", description="FK to Repository")
    head_sha: str = Field(default="", description="40-char SHA of the head commit")
    status: str = Field(default="queued", description="'queued', 'in_progress', 'completed'")
    conclusion: Optional[str] = Field(default=None, description="Nullable: 'success', 'failure', 'neutral', 'cancelled', 'skipped', 'timed_out', 'action_required'")
    name: str = Field(default="", description="Check run name")
    output_title: str = Field(default="", description="Output title")
    output_summary: str = Field(default="", description="Output summary text")
    started_at: Optional[str] = Field(default=None, description="ISO 8601 start timestamp, nullable")
    completed_at: Optional[str] = Field(default=None, description="ISO 8601 completion timestamp, nullable")


class BranchProtection(BaseModel):
    """Protection rules for a branch."""
    repo_id: str = Field(default="", description="FK to Repository")
    branch: str = Field(default="", description="Branch name")
    required_status_checks: dict = Field(default_factory=lambda: {"strict": False, "contexts": [], "checks": []}, description="Object with 'strict' (bool), 'contexts' (list[string]), 'checks' (list[dict])")
    required_pull_request_reviews: dict = Field(default_factory=lambda: {"required_approving_review_count": 1, "dismiss_stale_reviews": False, "require_code_owner_reviews": False}, description="Object with review settings")
    enforce_admins: bool = Field(default=False, description="Whether protections apply to admins")
    required_conversation_resolution: bool = Field(default=False, description="Require all conversations to be resolved")
    required_linear_history: bool = Field(default=False, description="Require linear commit history")
    allow_force_pushes: bool = Field(default=False, description="Allow force pushes")
    allow_deletions: bool = Field(default=False, description="Allow branch deletions")
    lock_branch: bool = Field(default=False, description="Lock the branch")
    restrictions: dict = Field(default_factory=lambda: {"users": [], "teams": [], "apps": []}, description="Object with 'users' (list), 'teams' (list), 'apps' (list)")


class Release(BaseModel):
    """A software release."""
    id: str = Field(default="", description="Auto-generated release ID")
    repo_id: str = Field(default="", description="FK to Repository")
    tag_name: str = Field(default="", description="Git tag name, e.g., 'v1.0.0'")
    target_commitish: str = Field(default="", description="Branch name or commit SHA")
    name: str = Field(default="", description="Release name, max 100 chars")
    body: str = Field(default="", description="Release body markdown, max 50000 chars")
    draft: bool = Field(default=False, description="Whether this is a draft release")
    prerelease: bool = Field(default=False, description="Whether this is a prerelease")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="ISO 8601 creation timestamp")
    published_at: Optional[str] = Field(default=None, description="ISO 8601 publish timestamp, nullable if draft")


class DevPlatformScenario(BaseModel):
    """Top-level scenario model holding the complete development platform state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulation time as ISO-8601")
    users: Dict[str, User] = Field(default={}, description="Users keyed by user ID")
    users_by_login: Dict[str, str] = Field(default={}, description="Login -> user ID mapping")
    repositories: Dict[str, Repository] = Field(default={}, description="Repositories keyed by repo ID")
    repos_by_full_name: Dict[str, str] = Field(default={}, description="full_name -> repo ID mapping")
    branches: Dict[str, Branch] = Field(default={}, description="Branches keyed by '{repo_id}:{name}'")
    commits: Dict[str, Commit] = Field(default={}, description="Commits keyed by SHA")
    issues: Dict[str, Issue] = Field(default={}, description="Issues keyed by issue ID")
    issue_comments: Dict[str, IssueComment] = Field(default={}, description="Issue comments keyed by comment ID")
    labels: Dict[str, Label] = Field(default={}, description="Labels keyed by label ID")
    milestones: Dict[str, Milestone] = Field(default={}, description="Milestones keyed by milestone ID")
    pull_requests: Dict[str, PullRequest] = Field(default={}, description="Pull requests keyed by PR ID")
    pull_request_reviews: Dict[str, PullRequestReview] = Field(default={}, description="Pull request reviews keyed by review ID")
    workflows: Dict[str, Workflow] = Field(default={}, description="Workflows keyed by workflow ID")
    workflow_runs: Dict[str, WorkflowRun] = Field(default={}, description="Workflow runs keyed by run ID")
    workflow_jobs: Dict[str, WorkflowJob] = Field(default={}, description="Workflow jobs keyed by job ID")
    commit_statuses: Dict[str, CommitStatus] = Field(default={}, description="Commit statuses keyed by status ID")
    check_runs: Dict[str, CheckRun] = Field(default={}, description="Check runs keyed by check run ID")
    branch_protections: Dict[str, BranchProtection] = Field(default={}, description="Branch protections keyed by '{repo_id}:{branch}'")
    releases: Dict[str, Release] = Field(default={}, description="Releases keyed by release ID")
    rate_limit_lists: int = Field(default=100, ge=0, description="Remaining list operations this minute")
    rate_limit_mutations: int = Field(default=50, ge=0, description="Remaining mutation operations this minute")
    rate_limit_reset: float = Field(default=0.0, description="Timestamp when rate limits reset")
    node_id_registry: Dict[str, dict] = Field(default={}, description="Mapping of node_id -> resource info for idempotency")


DATABASE_SCHEMA = [
    User, Repository, Branch, Commit, Label, Milestone, Issue, IssueComment,
    PullRequest, PullRequestReview, Workflow, WorkflowRun, WorkflowJob,
    CommitStatus, CheckRun, BranchProtection, Release, DevPlatformScenario
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class DevPlatform:
    """A development platform modeled on GitHub REST API v3."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = DevPlatformScenario(**config)

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _now(self) -> str:
        """Return current simulation time."""
        return self.config.current_time

    def _gen_id(self, prefix: str = "") -> str:
        """Generate a unique ID with optional prefix."""
        return f"{prefix}{uuid.uuid4().hex[:16]}"

    def _gen_sha(self) -> str:
        """Generate a fake 40-char SHA."""
        return uuid.uuid4().hex[:40]

    def _check_rate_limit(self, mutation: bool = False) -> None:
        """Check rate limits and raise if exceeded."""
        now = time.time()
        if now >= self.config.rate_limit_reset:
            self.config.rate_limit_lists = 100
            self.config.rate_limit_mutations = 50
            self.config.rate_limit_reset = now + 60.0

        if mutation:
            if self.config.rate_limit_mutations <= 0:
                raise RuntimeError("RateLimitExceeded: mutation limit of 50 per minute exceeded")
            self.config.rate_limit_mutations -= 1
        else:
            if self.config.rate_limit_lists <= 0:
                raise RuntimeError("RateLimitExceeded: list limit of 100 per minute exceeded")
            self.config.rate_limit_lists -= 1

    def _get_repo_by_full_name(self, owner: str, repo_name: str) -> Repository:
        """Look up a repository by owner and name; raises if not found."""
        full_name = f"{owner}/{repo_name}"
        rid = self.config.repos_by_full_name.get(full_name)
        if rid is None:
            # Case-insensitive lookup
            for fn, r_id in self.config.repos_by_full_name.items():
                if fn.lower() == full_name.lower():
                    rid = r_id
                    break
        if rid is None or rid not in self.config.repositories:
            raise RuntimeError(f"Repository '{full_name}' not found")
        return self.config.repositories[rid]

    def _get_repo_id(self, owner: str, repo_name: str) -> str:
        """Get repo ID by owner and name."""
        return self._get_repo_by_full_name(owner, repo_name).id

    def _get_user_by_login(self, login: str) -> User:
        """Look up a user by login; raises if not found."""
        uid = self.config.users_by_login.get(login)
        if uid is None:
            raise RuntimeError(f"User '{login}' not found")
        return self.config.users[uid]

    def _get_branch_key(self, repo_id: str, branch_name: str) -> str:
        return f"{repo_id}:{branch_name}"

    def _get_branch(self, repo_id: str, branch_name: str) -> Branch:
        key = self._get_branch_key(repo_id, branch_name)
        b = self.config.branches.get(key)
        if b is None:
            raise RuntimeError(f"Branch '{branch_name}' not found in repo {repo_id}")
        return b

    def _get_protection(self, repo_id: str, branch_name: str) -> Optional[BranchProtection]:
        key = self._get_branch_key(repo_id, branch_name)
        return self.config.branch_protections.get(key)

    def _is_branch_protected(self, repo_id: str, branch_name: str) -> bool:
        return self._get_protection(repo_id, branch_name) is not None

    def _update_repo_timestamps(self, repo_id: str) -> None:
        repo = self.config.repositories[repo_id]
        repo.updated_at = self._now()
        repo.pushed_at = self._now()

    def _resolve_assignees(self, repo_id: str, assignees: Optional[List[str]]) -> List[str]:
        """Resolve assignee logins to user IDs; validates they exist."""
        if not assignees:
            return []
        ids = []
        for login in assignees:
            u = self._get_user_by_login(login)
            ids.append(u.id)
        return ids

    def _resolve_labels(self, repo_id: str, label_names: Optional[List[str]]) -> List[str]:
        """Resolve label names to label IDs within a repo."""
        if not label_names:
            return []
        # Build mapping of name -> id for this repo
        name_to_id = {}
        for lbl in self.config.labels.values():
            if lbl.repo_id == repo_id:
                name_to_id[lbl.name] = lbl.id
        ids = []
        for name in label_names:
            lid = name_to_id.get(name)
            if lid is None:
                raise RuntimeError(f"Label '{name}' not found in this repository")
            ids.append(lid)
        return ids

    def _resolve_milestone(self, repo_id: str, milestone_num: Optional[int]) -> Optional[str]:
        """Resolve milestone number to milestone ID within a repo."""
        if milestone_num is None:
            return None
        for ms in self.config.milestones.values():
            if ms.repo_id == repo_id and ms.number == milestone_num:
                return ms.id
        raise RuntimeError(f"Milestone #{milestone_num} not found in this repository")

    def _compute_combined_status(self, repo_id: str, sha: str) -> str:
        """Compute combined status for a commit SHA: 'success', 'failure', 'pending', or 'error'."""
        statuses = [s for s in self.config.commit_statuses.values()
                    if s.repo_id == repo_id and s.sha == sha]
        if not statuses:
            return "pending"
        # Order of precedence: error > failure > pending > success
        for s in statuses:
            if s.state == "error":
                return "error"
        for s in statuses:
            if s.state == "failure":
                return "failure"
        for s in statuses:
            if s.state == "pending":
                return "pending"
        return "success"

    def _check_status_checks_pass(self, repo_id: str, sha: str, contexts: List[str]) -> bool:
        """Check if all required contexts pass for a commit SHA."""
        for ctx in contexts:
            matching = [s for s in self.config.commit_statuses.values()
                        if s.repo_id == repo_id and s.sha == sha and s.context == ctx]
            if not matching:
                return False  # context doesn't exist yet
            if matching[-1].state != "success":
                return False
        return True

    def _dismiss_stale_reviews(self, repo_id: str, pr_id: str, head_sha: str) -> None:
        """Dismiss all APPROVED reviews if dismiss_stale_reviews is enabled on base branch protection."""
        pr = self.config.pull_requests[pr_id]
        protection = self._get_protection(repo_id, pr.base_branch)
        if protection and protection.required_pull_request_reviews.get("dismiss_stale_reviews", False):
            for review in list(self.config.pull_request_reviews.values()):
                if review.pr_id == pr_id and review.state == "APPROVED":
                    review.state = "DISMISSED"
                    review.body = review.body + " [stale review dismissed due to new commits]"

    def _paginate(self, items: list, per_page: int, page: int) -> dict:
        """Return paginated result with items and has_next."""
        total = len(items)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = items[start:end]
        return {"items": page_items, "has_next": end < total}

    def _schedule_dependent_jobs(self, run_id: str) -> None:
        """After a job completes, check for dependent jobs and queue them."""
        now = self._now()
        for job in self.config.workflow_jobs.values():
            if job.run_id != run_id:
                continue
            if job.status != "queued":
                continue
            if not job.needs:
                continue
            # Check if all needed jobs have completed successfully
            all_needs_met = True
            any_needs_failed = False
            for need_id in job.needs:
                need_job = self.config.workflow_jobs.get(need_id)
                if need_job is None:
                    continue
                if need_job.status == "completed" and need_job.conclusion == "success":
                    continue
                elif need_job.status == "completed" and need_job.conclusion in ("failure", "cancelled", "skipped"):
                    any_needs_failed = True
                    break
                else:
                    all_needs_met = False
                    break
            if any_needs_failed:
                # Skip this job since a dependency failed
                job.status = "completed"
                job.conclusion = "skipped"
                job.completed_at = now
            elif all_needs_met and job.needs:
                # All dependencies met, queue this job
                job.status = "queued"

    def _validate_branch_name(self, name: str) -> None:
        """Validate branch name constraints."""
        if not name:
            raise RuntimeError("Branch name cannot be empty")
        if len(name.encode("utf-8")) > 255:
            raise RuntimeError("Branch name must be at most 255 bytes")
        if " " in name:
            raise RuntimeError("Branch name cannot contain spaces")
        if name.endswith(".lock"):
            raise RuntimeError("Branch name cannot end with '.lock'")
        if ".." in name:
            raise RuntimeError("Branch name cannot contain '..'")
        if "@{" in name:
            raise RuntimeError("Branch name cannot contain '@{'")
        if "\\" in name:
            raise RuntimeError("Branch name cannot contain backslash")

    def _validate_repo_name(self, name: str) -> None:
        """Validate repository name."""
        if not name or len(name) > 100:
            raise RuntimeError("Repository name must be 1-100 characters")
        if not re.match(r'^[a-zA-Z0-9_.-]+$', name):
            raise RuntimeError("Repository name must be alphanumeric with hyphens, underscores, and periods")

    def _check_node_id_idempotency(self, node_id: Optional[str], resource_type: str) -> Optional[dict]:
        """Check if a node_id was used recently (within 24h simulation time)."""
        if node_id is None:
            return None
        entry = self.config.node_id_registry.get(node_id)
        if entry is not None:
            created_at = entry.get("created_at", "")
            # Check if 24 hours have passed in simulation time
            if created_at and self._now() >= created_at:
                # Parse timestamps: YYYY-MM-DDTHH:MM:SSZ format
                try:
                    from datetime import datetime, timedelta
                    created_dt = datetime.fromisoformat(created_at.replace("Z", "+00:00").replace(" ", "T"))
                    now_dt = datetime.fromisoformat(self._now().replace("Z", "+00:00").replace(" ", "T"))
                    if (now_dt - created_dt) >= timedelta(hours=24):
                        # Expired – remove and treat as new
                        del self.config.node_id_registry[node_id]
                        return None
                except (ValueError, TypeError):
                    pass
            return entry
        return None

    def _register_node_id(self, node_id: str, resource_type: str, resource_id: str) -> None:
        """Register a node_id mapping for idempotency."""
        self.config.node_id_registry[node_id] = {
            "type": resource_type,
            "id": resource_id,
            "created_at": self._now()
        }

    # -----------------------------------------------------------------------
    # Repository tools
    # -----------------------------------------------------------------------

    @tool
    def create_repository(self, owner: str, name: str, description: str = "",
                          private: bool = False, auto_init: bool = False,
                          has_issues: bool = True, has_wiki: bool = True,
                          has_projects: bool = True) -> dict:
        """Creates a new repository. Name must be unique per owner (case-insensitive).

        Args:
            owner: User or organization login.
            name: Repository name, 1-100 chars, alphanumeric/hyphen/underscore/period.
            description: Short description.
            private: Whether the repo is private.
            auto_init: Initialize with a README.
            has_issues: Enable issues.
            has_wiki: Enable wiki.
            has_projects: Enable projects.

        Returns:
            The created Repository object as a dict.
        """
        self._check_rate_limit(mutation=True)
        self._validate_repo_name(name)

        # Ensure owner exists
        user = self._get_user_by_login(owner)

        # Check case-insensitive uniqueness
        full_name = f"{owner}/{name}"
        for existing_fn in self.config.repos_by_full_name:
            if existing_fn.lower() == full_name.lower():
                raise RuntimeError(f"Repository '{full_name}' already exists")

        repo_id = self._gen_id("repo_")
        now = self._now()

        repo = Repository(
            id=repo_id,
            name=name,
            owner=owner,
            full_name=full_name,
            description=description,
            private=private,
            visibility="private" if private else "public",
            default_branch="main",
            has_issues=has_issues,
            has_wiki=has_wiki,
            has_projects=has_projects,
            created_at=now,
            updated_at=now,
            pushed_at=now,
        )

        self.config.repositories[repo_id] = repo
        self.config.repos_by_full_name[full_name] = repo_id

        # Create default branch
        sha = self._gen_sha()
        branch = Branch(
            name="main",
            repo_id=repo_id,
            commit_sha=sha,
            protected=False,
            created_at=now,
        )
        self.config.branches[self._get_branch_key(repo_id, "main")] = branch

        # Create initial commit if auto_init
        if auto_init:
            commit = Commit(
                sha=sha,
                repo_id=repo_id,
                message="Initial commit",
                author_name=owner,
                author_email=f"{owner}@example.com",
                committer_name=owner,
                committer_email=f"{owner}@example.com",
                created_at=now,
            )
            self.config.commits[sha] = commit

        return repo.model_dump()

    @tool
    def get_repository(self, owner: str, repo: str) -> dict:
        """Returns full Repository object for given owner and repo name.

        Args:
            owner: User or organization login.
            repo: Repository name.

        Returns:
            The Repository object as a dict.
        """
        self._check_rate_limit(mutation=False)
        r = self._get_repo_by_full_name(owner, repo)
        return r.model_dump()

    @tool
    def update_repository(self, owner: str, repo: str, name: Optional[str] = None,
                          description: Optional[str] = None,
                          private: Optional[bool] = None,
                          default_branch: Optional[str] = None,
                          delete_branch_on_merge: Optional[bool] = None,
                          has_issues: Optional[bool] = None,
                          has_wiki: Optional[bool] = None,
                          has_projects: Optional[bool] = None,
                          archived: Optional[bool] = None) -> dict:
        """Updates mutable fields of a repository.

        Args:
            owner: User or organization login.
            repo: Current repository name.
            name: New repository name.
            description: New description.
            private: Change visibility.
            default_branch: Change default branch.
            delete_branch_on_merge: Auto-delete head branch on merge.
            has_issues: Enable/disable issues.
            has_wiki: Enable/disable wiki.
            has_projects: Enable/disable projects.
            archived: Archive or unarchive.

        Returns:
            The updated Repository object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)

        if name is not None and name != r.name:
            self._validate_repo_name(name)
            new_full = f"{owner}/{name}"
            for existing_fn in self.config.repos_by_full_name:
                if existing_fn.lower() == new_full.lower() and existing_fn != r.full_name:
                    raise RuntimeError(f"Repository '{new_full}' already exists")
            # Update mapping
            del self.config.repos_by_full_name[r.full_name]
            r.name = name
            r.full_name = new_full
            self.config.repos_by_full_name[new_full] = r.id

        if description is not None:
            r.description = description
        if private is not None:
            r.private = private
            r.visibility = "private" if private else "public"
        if default_branch is not None:
            # Verify branch exists
            self._get_branch(r.id, default_branch)
            r.default_branch = default_branch
        if delete_branch_on_merge is not None:
            r.delete_branch_on_merge = delete_branch_on_merge
        if has_issues is not None:
            r.has_issues = has_issues
        if has_wiki is not None:
            r.has_wiki = has_wiki
        if has_projects is not None:
            r.has_projects = has_projects
        if archived is not None:
            r.archived = archived

        r.updated_at = self._now()
        return r.model_dump()

    @tool
    def delete_repository(self, owner: str, repo: str) -> dict:
        """Deletes a repository. Fails if archived is true.

        Args:
            owner: User or organization login.
            repo: Repository name.

        Returns:
            A confirmation dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)

        if r.archived:
            raise RuntimeError("Cannot delete an archived repository")

        # Check all open issues and PRs are closed
        repo_id = r.id
        for iss in self.config.issues.values():
            if iss.repo_id == repo_id and iss.state == "open":
                raise RuntimeError("Cannot delete repository with open issues")
        for pr in self.config.pull_requests.values():
            if pr.repo_id == repo_id and pr.state == "open":
                raise RuntimeError("Cannot delete repository with open pull requests")

        # Cascade delete all related resources
        for key in list(self.config.branches.keys()):
            if key.startswith(f"{repo_id}:"):
                del self.config.branches[key]
        for key, c in list(self.config.commits.items()):
            if c.repo_id == repo_id:
                del self.config.commits[key]
        # Collect IDs before deleting
        deleted_issue_ids = {iss.id for iss in self.config.issues.values() if iss.repo_id == repo_id}
        for key, ic in list(self.config.issue_comments.items()):
            if ic.issue_id in deleted_issue_ids:
                del self.config.issue_comments[key]
        for key, iss in list(self.config.issues.items()):
            if iss.repo_id == repo_id:
                del self.config.issues[key]
        for key, lbl in list(self.config.labels.items()):
            if lbl.repo_id == repo_id:
                del self.config.labels[key]
        for key, ms in list(self.config.milestones.items()):
            if ms.repo_id == repo_id:
                del self.config.milestones[key]
        # Collect PR IDs before deleting
        deleted_pr_ids = {pr.id for pr in self.config.pull_requests.values() if pr.repo_id == repo_id}
        for key, rv in list(self.config.pull_request_reviews.items()):
            if rv.pr_id in deleted_pr_ids:
                del self.config.pull_request_reviews[key]
        for key, pr_obj in list(self.config.pull_requests.items()):
            if pr_obj.repo_id == repo_id:
                del self.config.pull_requests[key]
        for key, wf in list(self.config.workflows.items()):
            if wf.repo_id == repo_id:
                del self.config.workflows[key]
        # Collect workflow run IDs before deleting
        deleted_run_ids = {wr.id for wr in self.config.workflow_runs.values() if wr.repo_id == repo_id}
        for key, wj in list(self.config.workflow_jobs.items()):
            if wj.run_id in deleted_run_ids:
                del self.config.workflow_jobs[key]
        for key, wr in list(self.config.workflow_runs.items()):
            if wr.repo_id == repo_id:
                del self.config.workflow_runs[key]
        for key, cs in list(self.config.commit_statuses.items()):
            if cs.repo_id == repo_id:
                del self.config.commit_statuses[key]
        for key, cr in list(self.config.check_runs.items()):
            if cr.repo_id == repo_id:
                del self.config.check_runs[key]
        for key, bp in list(self.config.branch_protections.items()):
            if key.startswith(f"{repo_id}:"):
                del self.config.branch_protections[key]
        for key, rel in list(self.config.releases.items()):
            if rel.repo_id == repo_id:
                del self.config.releases[key]

        del self.config.repos_by_full_name[r.full_name]
        del self.config.repositories[repo_id]
        return {"message": f"Repository '{owner}/{repo}' deleted"}

    @tool
    def list_repositories(self, owner: str, type: str = "all", sort: str = "created",
                          direction: str = "desc", per_page: int = 30, page: int = 1) -> dict:
        """Lists repositories for an owner.

        Args:
            owner: User or organization login.
            type: 'all', 'owner', 'public', 'private', 'member'.
            sort: 'created', 'updated', 'pushed', 'full_name'.
            direction: 'asc' or 'desc'.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)

        repos = [r for r in self.config.repositories.values() if r.owner == owner]
        if type == "public":
            repos = [r for r in repos if not r.private]
        elif type == "private":
            repos = [r for r in repos if r.private]
        elif type == "owner":
            repos = [r for r in repos if r.owner == owner]

        rev = -1 if direction == "desc" else 1
        if sort == "created":
            repos.sort(key=lambda r: r.created_at, reverse=(rev == -1))
        elif sort == "updated":
            repos.sort(key=lambda r: r.updated_at, reverse=(rev == -1))
        elif sort == "pushed":
            repos.sort(key=lambda r: r.pushed_at, reverse=(rev == -1))
        elif sort == "full_name":
            repos.sort(key=lambda r: r.full_name, reverse=(rev == -1))

        return self._paginate([r.model_dump() for r in repos], per_page, page)

    @tool
    def fork_repository(self, owner: str, repo: str, organization: Optional[str] = None) -> dict:
        """Creates a fork of a repository under the authenticated user or specified organization.

        Args:
            owner: Source repository owner.
            repo: Source repository name.
            organization: Optional organization login to fork into.

        Returns:
            The created fork Repository object as a dict.
        """
        self._check_rate_limit(mutation=True)
        source = self._get_repo_by_full_name(owner, repo)
        target_owner = organization if organization else owner
        target_user = self._get_user_by_login(target_owner)

        # Check no existing fork with same name
        fork_name = source.name
        try:
            existing = self._get_repo_by_full_name(target_owner, fork_name)
            raise RuntimeError(f"A fork already exists at '{target_owner}/{fork_name}'")
        except RuntimeError:
            pass  # Expected - no fork exists

        now = self._now()
        repo_id = self._gen_id("repo_")
        full_name = f"{target_owner}/{fork_name}"

        fork = Repository(
            id=repo_id,
            name=fork_name,
            owner=target_owner,
            full_name=full_name,
            description=source.description,
            private=source.private,
            visibility=source.visibility,
            fork=True,
            default_branch=source.default_branch,
            has_issues=source.has_issues,
            has_wiki=source.has_wiki,
            has_projects=source.has_projects,
            created_at=now,
            updated_at=now,
            pushed_at=now,
        )
        self.config.repositories[repo_id] = fork
        self.config.repos_by_full_name[full_name] = repo_id

        # Fork default branch
        source_branch_key = self._get_branch_key(source.id, source.default_branch)
        source_branch = self.config.branches.get(source_branch_key)
        if source_branch:
            new_branch = Branch(
                name=source.default_branch,
                repo_id=repo_id,
                commit_sha=source_branch.commit_sha,
                protected=False,
                created_at=now,
            )
            self.config.branches[self._get_branch_key(repo_id, source.default_branch)] = new_branch

        source.forks_count += 1
        return fork.model_dump()

    # -----------------------------------------------------------------------
    # Branch tools
    # -----------------------------------------------------------------------

    @tool
    def list_branches(self, owner: str, repo: str, protected: Optional[bool] = None,
                      per_page: int = 30, page: int = 1) -> dict:
        """Lists branches in a repository.

        Args:
            owner: User or organization login.
            repo: Repository name.
            protected: Filter by protected status.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        branches = []
        for key, b in self.config.branches.items():
            if key.startswith(f"{repo_id}:"):
                # Compute protected status
                b.protected = self._is_branch_protected(repo_id, b.name)
                if protected is None or b.protected == protected:
                    branches.append(b.model_dump())

        return self._paginate(branches, per_page, page)

    @tool
    def get_branch(self, owner: str, repo: str, branch: str) -> dict:
        """Returns a branch with commit SHA and protection status.

        Args:
            owner: User or organization login.
            repo: Repository name.
            branch: Branch name.

        Returns:
            The Branch object as a dict with computed protected field.
        """
        self._check_rate_limit(mutation=False)
        r = self._get_repo_by_full_name(owner, repo)
        b = self._get_branch(r.id, branch)
        b.protected = self._is_branch_protected(r.id, branch)
        return b.model_dump()

    @tool
    def create_branch(self, owner: str, repo: str, branch_name: str, sha: str) -> dict:
        """Creates a new branch at the given commit SHA.

        Args:
            owner: User or organization login.
            repo: Repository name.
            branch_name: New branch name.
            sha: 40-character SHA of the commit to branch from.

        Returns:
            The created Branch object as a dict.
        """
        self._check_rate_limit(mutation=True)
        self._validate_branch_name(branch_name)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        # Check branch already exists
        key = self._get_branch_key(repo_id, branch_name)
        if key in self.config.branches:
            raise RuntimeError(f"Branch '{branch_name}' already exists")

        # Check SHA exists in commits for this repo
        commit = self.config.commits.get(sha)
        if commit is None or commit.repo_id != repo_id:
            raise RuntimeError(f"Commit SHA '{sha}' not found in this repository")

        now = self._now()
        b = Branch(
            name=branch_name,
            repo_id=repo_id,
            commit_sha=sha,
            protected=False,
            created_at=now,
        )
        self.config.branches[key] = b
        self._update_repo_timestamps(repo_id)
        return b.model_dump()

    @tool
    def delete_branch(self, owner: str, repo: str, branch: str) -> dict:
        """Deletes a branch. Fails if branch is protected.

        Args:
            owner: User or organization login.
            repo: Repository name.
            branch: Branch name.

        Returns:
            A confirmation dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id
        b = self._get_branch(repo_id, branch)

        if self._is_branch_protected(repo_id, branch):
            # Protected branches cannot be deleted if open PRs target them
            open_prs_targeting = [pr for pr in self.config.pull_requests.values()
                                  if pr.repo_id == repo_id and pr.base_branch == branch and pr.state == "open"]
            if open_prs_targeting:
                raise RuntimeError(f"Cannot delete protected branch '{branch}' with open PRs targeting it")

        key = self._get_branch_key(repo_id, branch)
        del self.config.branches[key]
        self._update_repo_timestamps(repo_id)

        # Update any PRs referencing this head branch to be unmergeable
        for pr in self.config.pull_requests.values():
            if pr.repo_id == repo_id and pr.head_branch == branch and pr.state == "open":
                pr.mergeable = False
                pr.mergeable_state = "dirty"

        return {"message": f"Branch '{branch}' deleted"}

    # -----------------------------------------------------------------------
    # Issue tools
    # -----------------------------------------------------------------------

    @tool
    def list_issues(self, owner: str, repo: str, state: str = "open",
                    labels: Optional[str] = None, sort: str = "created",
                    direction: str = "desc", milestone: Optional[str] = None,
                    assignee: Optional[str] = None,
                    per_page: int = 30, page: int = 1) -> dict:
        """Lists issues for a repository.

        Args:
            owner: User or organization login.
            repo: Repository name.
            state: 'open', 'closed', or 'all'.
            labels: Comma-separated label names.
            sort: 'created', 'updated', 'comments'.
            direction: 'asc' or 'desc'.
            milestone: Milestone number.
            assignee: User login.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        issues = [iss for iss in self.config.issues.values() if iss.repo_id == repo_id]
        if state != "all":
            issues = [iss for iss in issues if iss.state == state]
        if labels:
            label_names = [l.strip() for l in labels.split(",")]
            label_ids_set = set()
            for lbl in self.config.labels.values():
                if lbl.repo_id == repo_id and lbl.name in label_names:
                    label_ids_set.add(lbl.id)
            issues = [iss for iss in issues if label_ids_set.intersection(iss.label_ids)]
        if milestone is not None:
            ms_num = int(milestone)
            ms_id = self._resolve_milestone(repo_id, ms_num)
            issues = [iss for iss in issues if iss.milestone_id == ms_id]
        if assignee is not None:
            assignee_user = self._get_user_by_login(assignee)
            issues = [iss for iss in issues if assignee_user.id in iss.assignee_ids]

        rev = -1 if direction == "desc" else 1
        if sort == "created":
            issues.sort(key=lambda i: i.created_at, reverse=(rev == -1))
        elif sort == "updated":
            issues.sort(key=lambda i: i.updated_at, reverse=(rev == -1))
        elif sort == "comments":
            issues.sort(key=lambda i: i.comments_count, reverse=(rev == -1))

        return self._paginate([i.model_dump() for i in issues], per_page, page)

    @tool
    def create_issue(self, owner: str, repo: str, title: str, body: str = "",
                     assignees: Optional[List[str]] = None,
                     labels: Optional[List[str]] = None,
                     milestone: Optional[int] = None,
                     node_id: Optional[str] = None) -> dict:
        """Creates a new issue with auto-incrementing number.

        Args:
            owner: User or organization login.
            repo: Repository name.
            title: Issue title, 1-4096 chars.
            body: Issue body.
            assignees: List of user logins to assign.
            labels: List of label names.
            milestone: Milestone number.
            node_id: Optional idempotency key.

        Returns:
            The created Issue object as a dict.
        """
        self._check_rate_limit(mutation=True)

        # Idempotency check
        if node_id:
            existing = self._check_node_id_idempotency(node_id, "issue")
            if existing:
                iss = self.config.issues.get(existing["id"])
                if iss:
                    return iss.model_dump()

        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        if not title or len(title) > 4096:
            raise RuntimeError("Issue title must be 1-4096 characters")

        # Max 10000 issues per repo per user
        user = self._get_user_by_login(owner)
        user_issue_count = sum(1 for iss in self.config.issues.values()
                               if iss.repo_id == repo_id and iss.author_id == user.id)
        if user_issue_count >= 10000:
            raise RuntimeError("Maximum 10000 issues per user per repository")

        # Determine issue number
        existing_numbers = [iss.number for iss in self.config.issues.values() if iss.repo_id == repo_id]
        issue_number = max(existing_numbers, default=0) + 1

        now = self._now()
        issue_id = self._gen_id("issue_")
        assignee_ids = self._resolve_assignees(repo_id, assignees)
        label_ids = self._resolve_labels(repo_id, labels)
        milestone_id = self._resolve_milestone(repo_id, milestone) if milestone else None

        if len(assignee_ids) > 10:
            raise RuntimeError("Maximum 10 assignees per issue")

        iss = Issue(
            id=issue_id,
            repo_id=repo_id,
            number=issue_number,
            title=title,
            body=body,
            state="open",
            author_id=user.id,
            assignee_ids=assignee_ids,
            label_ids=label_ids,
            milestone_id=milestone_id,
            created_at=now,
            updated_at=now,
        )
        self.config.issues[issue_id] = iss
        r.open_issues_count += 1
        self._update_repo_timestamps(repo_id)

        if node_id:
            self._register_node_id(node_id, "issue", issue_id)

        return iss.model_dump()

    @tool
    def get_issue(self, owner: str, repo: str, issue_number: int) -> dict:
        """Returns an issue with all fields.

        Args:
            owner: User or organization login.
            repo: Repository name.
            issue_number: Issue number.

        Returns:
            The Issue object as a dict.
        """
        self._check_rate_limit(mutation=False)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        for iss in self.config.issues.values():
            if iss.repo_id == repo_id and iss.number == issue_number:
                return iss.model_dump()
        raise RuntimeError(f"Issue #{issue_number} not found")

    @tool
    def update_issue(self, owner: str, repo: str, issue_number: int,
                     title: Optional[str] = None, body: Optional[str] = None,
                     state: Optional[str] = None,
                     state_reason: Optional[str] = None,
                     assignees: Optional[List[str]] = None,
                     labels: Optional[List[str]] = None,
                     milestone: Optional[int] = None) -> dict:
        """Updates issue fields. Enforces state transition rules.

        Args:
            owner: User or organization login.
            repo: Repository name.
            issue_number: Issue number.
            title: New title.
            body: New body.
            state: 'open' or 'closed'.
            state_reason: 'completed', 'not_planned', 'reopened', 'duplicate', or null.
            assignees: New list of assignee logins.
            labels: New list of label names.
            milestone: New milestone number.

        Returns:
            The updated Issue object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        iss = None
        for i in self.config.issues.values():
            if i.repo_id == repo_id and i.number == issue_number:
                iss = i
                break
        if iss is None:
            raise RuntimeError(f"Issue #{issue_number} not found")

        now = self._now()

        if state is not None:
            if state == "open":
                # Check if issue can be reopened
                if iss.state == "closed" and iss.state_reason in ("not_planned", "duplicate"):
                    raise RuntimeError(f"Issue closed with state_reason '{iss.state_reason}' cannot be reopened")
            iss.state = state
            if state == "closed":
                iss.closed_at = now
                r.open_issues_count = max(0, r.open_issues_count - 1)
            elif state == "open":
                iss.closed_at = None
                r.open_issues_count += 1

        if state_reason is not None:
            iss.state_reason = state_reason

        if title is not None:
            if not title or len(title) > 4096:
                raise RuntimeError("Issue title must be 1-4096 characters")
            iss.title = title
        if body is not None:
            iss.body = body
        if assignees is not None:
            ids = self._resolve_assignees(repo_id, assignees)
            if len(ids) > 10:
                raise RuntimeError("Maximum 10 assignees per issue")
            iss.assignee_ids = ids
        if labels is not None:
            iss.label_ids = self._resolve_labels(repo_id, labels)
        if milestone is not None:
            iss.milestone_id = self._resolve_milestone(repo_id, milestone)
        elif milestone is not None:
            # milestone param was explicitly provided as None - clear it
            # But the param is Optional[int], so we can't distinguish None from not provided...
            # We'll treat milestone=None as "don't change" which is the common pattern
            pass

        iss.updated_at = now
        self._update_repo_timestamps(repo_id)
        return iss.model_dump()

    @tool
    def add_issue_assignees(self, owner: str, repo: str, issue_number: int,
                            assignees: List[str]) -> dict:
        """Adds assignees to an issue, up to max 10 total.

        Args:
            owner: User or organization login.
            repo: Repository name.
            issue_number: Issue number.
            assignees: List of user logins to add.

        Returns:
            The updated Issue object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        iss = None
        for i in self.config.issues.values():
            if i.repo_id == repo_id and i.number == issue_number:
                iss = i
                break
        if iss is None:
            raise RuntimeError(f"Issue #{issue_number} not found")

        new_ids = self._resolve_assignees(repo_id, assignees)
        combined = list(set(iss.assignee_ids + new_ids))
        if len(combined) > 10:
            raise RuntimeError("Maximum 10 assignees per issue")
        iss.assignee_ids = combined
        iss.updated_at = self._now()
        return iss.model_dump()

    @tool
    def remove_issue_assignees(self, owner: str, repo: str, issue_number: int,
                               assignees: List[str]) -> dict:
        """Removes assignees from an issue.

        Args:
            owner: User or organization login.
            repo: Repository name.
            issue_number: Issue number.
            assignees: List of user logins to remove.

        Returns:
            The updated Issue object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        iss = None
        for i in self.config.issues.values():
            if i.repo_id == repo_id and i.number == issue_number:
                iss = i
                break
        if iss is None:
            raise RuntimeError(f"Issue #{issue_number} not found")

        remove_ids = self._resolve_assignees(repo_id, assignees)
        iss.assignee_ids = [a for a in iss.assignee_ids if a not in remove_ids]
        iss.updated_at = self._now()
        return iss.model_dump()

    @tool
    def lock_issue(self, owner: str, repo: str, issue_number: int,
                   lock_reason: Optional[str] = None) -> dict:
        """Locks the conversation on an issue.

        Args:
            owner: User or organization login.
            repo: Repository name.
            issue_number: Issue number.
            lock_reason: 'off-topic', 'too heated', 'resolved', or 'spam'.

        Returns:
            The updated Issue object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        iss = None
        for i in self.config.issues.values():
            if i.repo_id == repo_id and i.number == issue_number:
                iss = i
                break
        if iss is None:
            raise RuntimeError(f"Issue #{issue_number} not found")

        iss.locked = True
        iss.updated_at = self._now()
        return iss.model_dump()

    @tool
    def unlock_issue(self, owner: str, repo: str, issue_number: int) -> dict:
        """Unlocks the conversation on an issue.

        Args:
            owner: User or organization login.
            repo: Repository name.
            issue_number: Issue number.

        Returns:
            The updated Issue object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        iss = None
        for i in self.config.issues.values():
            if i.repo_id == repo_id and i.number == issue_number:
                iss = i
                break
        if iss is None:
            raise RuntimeError(f"Issue #{issue_number} not found")

        iss.locked = False
        iss.updated_at = self._now()
        return iss.model_dump()

    # -----------------------------------------------------------------------
    # Issue comment tools
    # -----------------------------------------------------------------------

    @tool
    def list_issue_comments(self, owner: str, repo: str, issue_number: int,
                            per_page: int = 30, page: int = 1) -> dict:
        """Lists comments on an issue or pull request.

        Args:
            owner: User or organization login.
            repo: Repository name.
            issue_number: Issue number.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        # Find the issue
        iss = None
        for i in self.config.issues.values():
            if i.repo_id == repo_id and i.number == issue_number:
                iss = i
                break
        if iss is None:
            raise RuntimeError(f"Issue #{issue_number} not found")

        comments = [c for c in self.config.issue_comments.values()
                    if c.issue_id == iss.id]
        comments.sort(key=lambda c: c.created_at)
        return self._paginate([c.model_dump() for c in comments], per_page, page)

    @tool
    def create_issue_comment(self, owner: str, repo: str, issue_number: int,
                             body: str) -> dict:
        """Adds a comment to an issue. Fails if issue is locked.

        Args:
            owner: User or organization login.
            repo: Repository name.
            issue_number: Issue number.
            body: Comment body, max 65536 chars.

        Returns:
            The created IssueComment object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        iss = None
        for i in self.config.issues.values():
            if i.repo_id == repo_id and i.number == issue_number:
                iss = i
                break
        if iss is None:
            raise RuntimeError(f"Issue #{issue_number} not found")

        if iss.locked:
            raise RuntimeError("Cannot comment on a locked issue")

        if len(body) > 65536:
            raise RuntimeError("Comment body must be at most 65536 characters")

        now = self._now()
        comment_id = self._gen_id("comment_")
        comment = IssueComment(
            id=comment_id,
            issue_id=iss.id,
            author_id="",  # No authenticated user context
            body=body,
            created_at=now,
            updated_at=now,
        )
        self.config.issue_comments[comment_id] = comment
        iss.comments_count += 1
        return comment.model_dump()

    @tool
    def update_issue_comment(self, owner: str, repo: str, comment_id: str,
                             body: str) -> dict:
        """Updates a comment body.

        Args:
            owner: User or organization login.
            repo: Repository name.
            comment_id: Comment ID.
            body: New comment body.

        Returns:
            The updated IssueComment object as a dict.
        """
        self._check_rate_limit(mutation=True)
        comment = self.config.issue_comments.get(comment_id)
        if comment is None:
            raise RuntimeError(f"Comment '{comment_id}' not found")

        if len(body) > 65536:
            raise RuntimeError("Comment body must be at most 65536 characters")

        comment.body = body
        comment.updated_at = self._now()
        return comment.model_dump()

    @tool
    def delete_issue_comment(self, owner: str, repo: str, comment_id: str) -> dict:
        """Deletes a comment.

        Args:
            owner: User or organization login.
            repo: Repository name.
            comment_id: Comment ID.

        Returns:
            A confirmation dict.
        """
        self._check_rate_limit(mutation=True)
        comment = self.config.issue_comments.get(comment_id)
        if comment is None:
            raise RuntimeError(f"Comment '{comment_id}' not found")

        # Update issue comments count
        for iss in self.config.issues.values():
            if iss.id == comment.issue_id:
                iss.comments_count = max(0, iss.comments_count - 1)
                break

        del self.config.issue_comments[comment_id]
        return {"message": "Comment deleted"}

    # -----------------------------------------------------------------------
    # Label tools
    # -----------------------------------------------------------------------

    @tool
    def list_labels(self, owner: str, repo: str, per_page: int = 30, page: int = 1) -> dict:
        """Lists all labels in a repository.

        Args:
            owner: User or organization login.
            repo: Repository name.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        labels = [lbl for lbl in self.config.labels.values() if lbl.repo_id == repo_id]
        labels.sort(key=lambda l: l.name)
        return self._paginate([l.model_dump() for l in labels], per_page, page)

    @tool
    def create_label(self, owner: str, repo: str, name: str,
                     description: str = "", color: str = "") -> dict:
        """Creates a label.

        Args:
            owner: User or organization login.
            repo: Repository name.
            name: Label name, 1-100 chars.
            description: Short description.
            color: 6-character hex color code.

        Returns:
            The created Label object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        if not name or len(name) > 100:
            raise RuntimeError("Label name must be 1-100 characters")

        # Check uniqueness per repo
        for lbl in self.config.labels.values():
            if lbl.repo_id == repo_id and lbl.name == name:
                raise RuntimeError(f"Label '{name}' already exists in this repository")

        # Max 2000 labels
        repo_label_count = sum(1 for lbl in self.config.labels.values() if lbl.repo_id == repo_id)
        if repo_label_count >= 2000:
            raise RuntimeError("Maximum 2000 labels per repository")

        # Validate color (must be 6-char hex)
        if not color or not re.match(r'^[0-9a-fA-F]{6}$', color):
            raise RuntimeError("Color must be a valid 6-character hex code")

        label_id = self._gen_id("label_")
        lbl = Label(
            id=label_id,
            repo_id=repo_id,
            name=name,
            description=description,
            color=color,
        )
        self.config.labels[label_id] = lbl
        return lbl.model_dump()

    @tool
    def update_label(self, owner: str, repo: str, name: str,
                     new_name: Optional[str] = None,
                     description: Optional[str] = None,
                     color: Optional[str] = None) -> dict:
        """Updates a label's fields.

        Args:
            owner: User or organization login.
            repo: Repository name.
            name: Current label name.
            new_name: New label name.
            description: New description.
            color: New color.

        Returns:
            The updated Label object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        lbl = None
        for l in self.config.labels.values():
            if l.repo_id == repo_id and l.name == name:
                lbl = l
                break
        if lbl is None:
            raise RuntimeError(f"Label '{name}' not found in this repository")

        if new_name is not None:
            if not new_name or len(new_name) > 100:
                raise RuntimeError("Label name must be 1-100 characters")
            # Check uniqueness
            for l in self.config.labels.values():
                if l.repo_id == repo_id and l.name == new_name and l.id != lbl.id:
                    raise RuntimeError(f"Label '{new_name}' already exists")
            lbl.name = new_name

        if description is not None:
            lbl.description = description
        if color is not None:
            if not re.match(r'^[0-9a-fA-F]{6}$', color):
                raise RuntimeError("Color must be a valid 6-character hex code")
            lbl.color = color

        return lbl.model_dump()

    @tool
    def delete_label(self, owner: str, repo: str, name: str) -> dict:
        """Deletes a label.

        Args:
            owner: User or organization login.
            repo: Repository name.
            name: Label name.

        Returns:
            A confirmation dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        lbl = None
        for l in self.config.labels.values():
            if l.repo_id == repo_id and l.name == name:
                lbl = l
                break
        if lbl is None:
            raise RuntimeError(f"Label '{name}' not found in this repository")

        # Remove from issues and PRs
        for iss in self.config.issues.values():
            if lbl.id in iss.label_ids:
                iss.label_ids.remove(lbl.id)
        for pr in self.config.pull_requests.values():
            if lbl.id in pr.label_ids:
                pr.label_ids.remove(lbl.id)

        del self.config.labels[lbl.id]
        return {"message": f"Label '{name}' deleted"}

    # -----------------------------------------------------------------------
    # Milestone tools
    # -----------------------------------------------------------------------

    @tool
    def list_milestones(self, owner: str, repo: str, state: str = "open",
                        sort: str = "due_on", direction: str = "asc",
                        per_page: int = 30, page: int = 1) -> dict:
        """Lists milestones in a repository.

        Args:
            owner: User or organization login.
            repo: Repository name.
            state: 'open', 'closed', or 'all'.
            sort: 'due_on' or 'completeness'.
            direction: 'asc' or 'desc'.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        milestones = [ms for ms in self.config.milestones.values() if ms.repo_id == repo_id]
        if state != "all":
            milestones = [ms for ms in milestones if ms.state == state]

        # Compute open/closed counts
        for ms in milestones:
            ms.open_issues = sum(1 for iss in self.config.issues.values()
                                 if iss.milestone_id == ms.id and iss.state == "open")
            ms.closed_issues = sum(1 for iss in self.config.issues.values()
                                   if iss.milestone_id == ms.id and iss.state == "closed")

        rev = -1 if direction == "desc" else 1
        if sort == "due_on":
            milestones.sort(key=lambda m: m.due_on or "", reverse=(rev == -1))
        elif sort == "completeness":
            # Sort by % closed
            def completeness(m):
                total = m.open_issues + m.closed_issues
                return m.closed_issues / total if total > 0 else 0
            milestones.sort(key=completeness, reverse=(rev == -1))

        return self._paginate([m.model_dump() for m in milestones], per_page, page)

    @tool
    def create_milestone(self, owner: str, repo: str, title: str,
                         description: str = "",
                         due_on: Optional[str] = None) -> dict:
        """Creates a milestone.

        Args:
            owner: User or organization login.
            repo: Repository name.
            title: Milestone title, 1-255 chars.
            description: Description.
            due_on: ISO 8601 due date, must be future if set.

        Returns:
            The created Milestone object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        if not title or len(title) > 255:
            raise RuntimeError("Milestone title must be 1-255 characters")

        # Check uniqueness per repo
        for ms in self.config.milestones.values():
            if ms.repo_id == repo_id and ms.title == title:
                raise RuntimeError(f"Milestone '{title}' already exists")

        # Max 100 milestones
        repo_ms_count = sum(1 for ms in self.config.milestones.values() if ms.repo_id == repo_id)
        if repo_ms_count >= 100:
            raise RuntimeError("Maximum 100 milestones per repository")

        now = self._now()

        # Validate due_on is a future date
        if due_on is not None:
            from datetime import datetime, timezone
            try:
                due_dt = datetime.fromisoformat(due_on.replace("Z", "+00:00").replace(" ", "T"))
                now_dt = datetime.fromisoformat(now.replace("Z", "+00:00").replace(" ", "T"))
                if due_dt <= now_dt:
                    raise RuntimeError("Milestone due_on must be a future date")
            except (ValueError, TypeError):
                raise RuntimeError("Invalid due_on format; must be ISO 8601")
        ms_id = self._gen_id("ms_")
        existing_numbers = [ms.number for ms in self.config.milestones.values() if ms.repo_id == repo_id]
        ms_number = max(existing_numbers, default=0) + 1

        ms = Milestone(
            id=ms_id,
            repo_id=repo_id,
            number=ms_number,
            title=title,
            description=description,
            state="open",
            due_on=due_on,
            created_at=now,
            updated_at=now,
        )
        self.config.milestones[ms_id] = ms
        return ms.model_dump()

    @tool
    def get_milestone(self, owner: str, repo: str, milestone_number: int) -> dict:
        """Returns a milestone with computed open/closed issue counts.

        Args:
            owner: User or organization login.
            repo: Repository name.
            milestone_number: Milestone number.

        Returns:
            The Milestone object as a dict.
        """
        self._check_rate_limit(mutation=False)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        ms = None
        for m in self.config.milestones.values():
            if m.repo_id == repo_id and m.number == milestone_number:
                ms = m
                break
        if ms is None:
            raise RuntimeError(f"Milestone #{milestone_number} not found")

        ms.open_issues = sum(1 for iss in self.config.issues.values()
                             if iss.milestone_id == ms.id and iss.state == "open")
        ms.closed_issues = sum(1 for iss in self.config.issues.values()
                               if iss.milestone_id == ms.id and iss.state == "closed")
        return ms.model_dump()

    @tool
    def update_milestone(self, owner: str, repo: str, milestone_number: int,
                         title: Optional[str] = None,
                         description: Optional[str] = None,
                         state: Optional[str] = None,
                         due_on: Optional[str] = None) -> dict:
        """Updates a milestone.

        Args:
            owner: User or organization login.
            repo: Repository name.
            milestone_number: Milestone number.
            title: New title.
            description: New description.
            state: 'open' or 'closed'.
            due_on: New due date.

        Returns:
            The updated Milestone object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        ms = None
        for m in self.config.milestones.values():
            if m.repo_id == repo_id and m.number == milestone_number:
                ms = m
                break
        if ms is None:
            raise RuntimeError(f"Milestone #{milestone_number} not found")

        now = self._now()

        if title is not None:
            if not title or len(title) > 255:
                raise RuntimeError("Milestone title must be 1-255 characters")
            # Check uniqueness
            for m in self.config.milestones.values():
                if m.repo_id == repo_id and m.title == title and m.id != ms.id:
                    raise RuntimeError(f"Milestone '{title}' already exists")
            ms.title = title

        if description is not None:
            ms.description = description
        if state is not None:
            ms.state = state
            if state == "closed":
                ms.closed_at = now
        if due_on is not None:
            from datetime import datetime, timezone
            try:
                due_dt = datetime.fromisoformat(due_on.replace("Z", "+00:00").replace(" ", "T"))
                now_dt = datetime.fromisoformat(now.replace("Z", "+00:00").replace(" ", "T"))
                if due_dt <= now_dt:
                    raise RuntimeError("Milestone due_on must be a future date")
            except (ValueError, TypeError):
                raise RuntimeError("Invalid due_on format; must be ISO 8601")
            ms.due_on = due_on

        ms.updated_at = now
        return ms.model_dump()

    @tool
    def delete_milestone(self, owner: str, repo: str, milestone_number: int) -> dict:
        """Deletes a milestone. All issues/PRs referencing it lose the milestone association.

        Args:
            owner: User or organization login.
            repo: Repository name.
            milestone_number: Milestone number.

        Returns:
            A confirmation dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        ms = None
        for m in self.config.milestones.values():
            if m.repo_id == repo_id and m.number == milestone_number:
                ms = m
                break
        if ms is None:
            raise RuntimeError(f"Milestone #{milestone_number} not found")

        # Clear milestone_id on all referencing issues and PRs
        for iss in self.config.issues.values():
            if iss.milestone_id == ms.id:
                iss.milestone_id = None
        for pr in self.config.pull_requests.values():
            if pr.milestone_id == ms.id:
                pr.milestone_id = None

        del self.config.milestones[ms.id]
        return {"message": f"Milestone #{milestone_number} deleted"}

    # -----------------------------------------------------------------------
    # Pull request tools
    # -----------------------------------------------------------------------

    @tool
    def list_pull_requests(self, owner: str, repo: str, state: str = "open",
                           head: Optional[str] = None, base: Optional[str] = None,
                           sort: str = "created", direction: str = "desc",
                           per_page: int = 30, page: int = 1) -> dict:
        """Lists pull requests for a repository.

        Args:
            owner: User or organization login.
            repo: Repository name.
            state: 'open', 'closed', or 'all'.
            head: Head branch name.
            base: Base branch name.
            sort: 'created', 'updated', 'popularity', 'long-running'.
            direction: 'asc' or 'desc'.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        prs = [pr for pr in self.config.pull_requests.values() if pr.repo_id == repo_id]
        if state != "all":
            prs = [pr for pr in prs if pr.state == state]
        if head is not None:
            prs = [pr for pr in prs if pr.head_branch == head]
        if base is not None:
            prs = [pr for pr in prs if pr.base_branch == base]

        rev = -1 if direction == "desc" else 1
        if sort == "created":
            prs.sort(key=lambda p: p.created_at, reverse=(rev == -1))
        elif sort == "updated":
            prs.sort(key=lambda p: p.updated_at, reverse=(rev == -1))
        elif sort == "popularity":
            prs.sort(key=lambda p: p.comments_count + p.review_comments_count, reverse=(rev == -1))
        elif sort == "long-running":
            prs.sort(key=lambda p: p.created_at, reverse=(rev != -1))  # oldest first

        return self._paginate([p.model_dump() for p in prs], per_page, page)

    @tool
    def create_pull_request(self, owner: str, repo: str, title: str,
                            head: str, base: str, body: str = "",
                            draft: bool = False,
                            maintainer_can_modify: Optional[bool] = None,
                            node_id: Optional[str] = None) -> dict:
        """Creates a pull request from head branch to base branch.

        Args:
            owner: User or organization login.
            repo: Repository name.
            title: PR title, 1-4096 chars.
            head: Head branch name.
            base: Base branch name.
            body: PR body.
            draft: Create as draft PR.
            maintainer_can_modify: Allow maintainer edits.
            node_id: Optional idempotency key.

        Returns:
            The created PullRequest object as a dict.
        """
        self._check_rate_limit(mutation=True)

        # Idempotency check
        if node_id:
            existing = self._check_node_id_idempotency(node_id, "pull_request")
            if existing:
                pr = self.config.pull_requests.get(existing["id"])
                if pr:
                    return pr.model_dump()

        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        if not title or len(title) > 4096:
            raise RuntimeError("PR title must be 1-4096 characters")

        # Validate head and base branches exist
        head_branch = self._get_branch(repo_id, head)
        base_branch = self._get_branch(repo_id, base)

        # Head must have commits ahead of base
        # (Simplified: we just check head SHA differs from base SHA for a meaningful PR)
        if head_branch.commit_sha == base_branch.commit_sha:
            raise RuntimeError("Head branch has no commits ahead of base branch")

        # No duplicate open PR for same head->base
        for pr in self.config.pull_requests.values():
            if pr.repo_id == repo_id and pr.state == "open" and pr.head_branch == head and pr.base_branch == base:
                raise RuntimeError(f"An open PR already exists from '{head}' to '{base}'")

        now = self._now()
        pr_id = self._gen_id("pr_")
        existing_numbers = [pr.number for pr in self.config.pull_requests.values() if pr.repo_id == repo_id]
        pr_number = max(existing_numbers, default=0) + 1

        user = self._get_user_by_login(owner)

        pr = PullRequest(
            id=pr_id,
            repo_id=repo_id,
            number=pr_number,
            title=title,
            body=body,
            state="open",
            draft=draft,
            head_branch=head,
            head_repo_id=repo_id,
            head_sha=head_branch.commit_sha,
            base_branch=base,
            base_repo_id=repo_id,
            author_id=user.id,
            mergeable=True,
            mergeable_state="clean",
            created_at=now,
            updated_at=now,
        )
        self.config.pull_requests[pr_id] = pr
        self._update_repo_timestamps(repo_id)

        if node_id:
            self._register_node_id(node_id, "pull_request", pr_id)

        return pr.model_dump()

    @tool
    def get_pull_request(self, owner: str, repo: str, pull_number: int) -> dict:
        """Returns full pull request with mergeable state computed.

        Args:
            owner: User or organization login.
            repo: Repository name.
            pull_number: Pull request number.

        Returns:
            The PullRequest object as a dict.
        """
        self._check_rate_limit(mutation=False)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == repo_id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"Pull request #{pull_number} not found")

        # Check if head branch still exists
        head_key = self._get_branch_key(repo_id, pr.head_branch)
        if pr.state == "open" and head_key not in self.config.branches:
            pr.mergeable = False
            pr.mergeable_state = "dirty"

        return pr.model_dump()

    @tool
    def update_pull_request(self, owner: str, repo: str, pull_number: int,
                            title: Optional[str] = None, body: Optional[str] = None,
                            state: Optional[str] = None, base: Optional[str] = None,
                            milestone: Optional[int] = None,
                            labels: Optional[List[str]] = None,
                            assignees: Optional[List[str]] = None,
                            draft: Optional[bool] = None) -> dict:
        """Updates pull request fields.

        Args:
            owner: User or organization login.
            repo: Repository name.
            pull_number: Pull request number.
            title: New title.
            body: New body.
            state: Set to 'closed' to close.
            base: Change base branch.
            milestone: Milestone number.
            labels: New label names.
            assignees: New assignee logins.
            draft: Set to false to mark ready for review.

        Returns:
            The updated PullRequest object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == repo_id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"Pull request #{pull_number} not found")

        now = self._now()

        # Closed PRs cannot be reopened
        if state is not None:
            if pr.state == "closed" and state == "open":
                raise RuntimeError("Closed pull request cannot be reopened")
            if state == "closed":
                pr.state = "closed"
                pr.closed_at = now

        if title is not None:
            if not title or len(title) > 4096:
                raise RuntimeError("PR title must be 1-4096 characters")
            pr.title = title
        if body is not None:
            pr.body = body
        if base is not None:
            # Verify new base branch exists
            self._get_branch(repo_id, base)
            pr.base_branch = base
        if milestone is not None:
            pr.milestone_id = self._resolve_milestone(repo_id, milestone)
        if labels is not None:
            pr.label_ids = self._resolve_labels(repo_id, labels)
        if assignees is not None:
            ids = self._resolve_assignees(repo_id, assignees)
            if len(ids) > 10:
                raise RuntimeError("Maximum 10 assignees per pull request")
            pr.assignee_ids = ids
        if draft is not None:
            pr.draft = draft
            if not draft:
                # Marking ready for review
                pass

        pr.updated_at = now
        self._update_repo_timestamps(repo_id)
        return pr.model_dump()

    @tool
    def merge_pull_request(self, owner: str, repo: str, pull_number: int,
                           commit_title: Optional[str] = None,
                           commit_message: Optional[str] = None,
                           merge_method: str = "merge") -> dict:
        """Merges an open pull request.

        Args:
            owner: User or organization login.
            repo: Repository name.
            pull_number: Pull request number.
            commit_title: Title for merge commit.
            commit_message: Message for merge commit.
            merge_method: 'merge', 'squash', or 'rebase'.

        Returns:
            Dict with merge result details.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == repo_id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"Pull request #{pull_number} not found")

        if pr.state != "open":
            raise RuntimeError("Pull request is not open")
        if pr.draft:
            raise RuntimeError("Draft pull request cannot be merged")

        now = self._now()

        # Determine the user performing the merge
        merger = self._get_user_by_login(owner)

        # Check branch protection on base branch
        protection = self._get_protection(repo_id, pr.base_branch)
        if protection:
            # If enforce_admins is False and the user is a site admin, skip all checks
            if not protection.enforce_admins and merger.site_admin:
                pass  # Admin bypass
            else:
                # Check required reviews
                review_count = protection.required_pull_request_reviews.get("required_approving_review_count", 0)
                if review_count > 0:
                    # Count non-dismissed APPROVED reviews from different reviewers
                    approved_reviewers = set()
                    for review in self.config.pull_request_reviews.values():
                        if review.pr_id == pr.id and review.state == "APPROVED":
                            approved_reviewers.add(review.reviewer_id)
                    if len(approved_reviewers) < review_count:
                        raise RuntimeError(f"Need at least {review_count} approving review(s)")

                # Check required status checks
                contexts = protection.required_status_checks.get("contexts", [])
                if contexts:
                    combined = self._compute_combined_status(repo_id, pr.head_sha)
                    if combined != "success":
                        raise RuntimeError("Required status checks are not passing")
                    # Check each context
                    for ctx in contexts:
                        if not self._check_status_checks_pass(repo_id, pr.head_sha, [ctx]):
                            raise RuntimeError(f"Required status check '{ctx}' is not passing")

                # Check strict (up-to-date) requirement
                if protection.required_status_checks.get("strict", False):
                    # Head must be up to date with base
                    base_branch = self._get_branch(repo_id, pr.base_branch)
                    head_branch = self._get_branch(repo_id, pr.head_branch)
                    # Simplified: if base has moved ahead, it's not up to date
                    base_commit = self.config.commits.get(base_branch.commit_sha)
                    head_commit = self.config.commits.get(head_branch.commit_sha)
                    # In a real system we'd check ancestry; simplified check
                    if base_branch.commit_sha != pr.head_sha and base_branch.commit_sha != head_branch.commit_sha:
                        pr.mergeable_state = "behind"
                        raise RuntimeError("Head branch is not up to date with base")

                # Check required conversation resolution
                if protection.required_conversation_resolution:
                    # Check if there are unresolved conversations
                    for comment in self.config.issue_comments.values():
                        if comment.issue_id == pr.id and not comment.resolved:
                            raise RuntimeError("There are unresolved conversations on this pull request")

        # Create merge commit
        sha = self._gen_sha()
        merge_commit = Commit(
            sha=sha,
            repo_id=repo_id,
            message=commit_message or f"Merge pull request #{pr.number} from {pr.head_branch} into {pr.base_branch}",
            author_name=owner,
            author_email=f"{owner}@example.com",
            committer_name=owner,
            committer_email=f"{owner}@example.com",
            created_at=now,
        )
        self.config.commits[sha] = merge_commit

        # Update base branch to new merge commit
        base_key = self._get_branch_key(repo_id, pr.base_branch)
        base_branch_obj = self.config.branches[base_key]
        base_branch_obj.commit_sha = sha

        # Update PR state
        pr.state = "closed"
        pr.merged = True
        pr.merge_commit_sha = sha
        pr.merged_by_id = merger.id
        pr.merged_at = now
        pr.closed_at = now
        pr.mergeable = True
        pr.mergeable_state = "clean"

        # Auto-delete head branch if enabled (and not default or protected)
        if r.delete_branch_on_merge:
            if pr.head_branch != r.default_branch and not self._is_branch_protected(repo_id, pr.head_branch):
                head_key = self._get_branch_key(repo_id, pr.head_branch)
                if head_key in self.config.branches:
                    del self.config.branches[head_key]

        self._update_repo_timestamps(repo_id)

        return {
            "sha": sha,
            "merged": True,
            "message": f"Pull request #{pull_number} merged"
        }

    @tool
    def update_pull_request_branch(self, owner: str, repo: str, pull_number: int,
                                   expected_head_sha: Optional[str] = None) -> dict:
        """Updates the PR's head branch by merging base into head.

        Args:
            owner: User or organization login.
            repo: Repository name.
            pull_number: Pull request number.
            expected_head_sha: Expected current head SHA for safety.

        Returns:
            A confirmation dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == repo_id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"Pull request #{pull_number} not found")

        if expected_head_sha and pr.head_sha != expected_head_sha:
            raise RuntimeError("Expected head SHA does not match current head SHA")

        # Update head SHA to simulate rebase
        base_branch = self._get_branch(repo_id, pr.base_branch)
        head_branch = self._get_branch(repo_id, pr.head_branch)
        new_sha = self._gen_sha()
        pr.head_sha = new_sha
        head_branch.commit_sha = new_sha

        now = self._now()
        new_commit = Commit(
            sha=new_sha,
            repo_id=repo_id,
            message=f"Merge branch '{pr.base_branch}' into '{pr.head_branch}'",
            author_name=owner,
            author_email=f"{owner}@example.com",
            committer_name=owner,
            committer_email=f"{owner}@example.com",
            created_at=now,
        )
        self.config.commits[new_sha] = new_commit

        # Dismiss stale reviews
        self._dismiss_stale_reviews(repo_id, pr.id, new_sha)

        pr.updated_at = now
        self._update_repo_timestamps(repo_id)
        return {"message": f"Branch updated for PR #{pull_number}"}

    @tool
    def request_pull_request_reviewers(self, owner: str, repo: str, pull_number: int,
                                       reviewers: Optional[List[str]] = None,
                                       team_reviewers: Optional[List[str]] = None) -> dict:
        """Requests reviews from specific users.

        Args:
            owner: User or organization login.
            repo: Repository name.
            pull_number: Pull request number.
            reviewers: List of user logins to request.
            team_reviewers: List of team slugs to request.

        Returns:
            The updated PullRequest object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == repo_id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"Pull request #{pull_number} not found")

        if reviewers:
            if len(reviewers) + len(team_reviewers or []) > 10:
                raise RuntimeError("Maximum 10 requested reviewers")
            for login in reviewers:
                u = self._get_user_by_login(login)
                if u.id not in pr.requested_reviewer_ids:
                    pr.requested_reviewer_ids.append(u.id)

        pr.updated_at = self._now()
        return pr.model_dump()

    @tool
    def remove_pull_request_requested_reviewers(self, owner: str, repo: str,
                                                pull_number: int,
                                                reviewers: Optional[List[str]] = None,
                                                team_reviewers: Optional[List[str]] = None) -> dict:
        """Removes requested reviewers from a PR.

        Args:
            owner: User or organization login.
            repo: Repository name.
            pull_number: Pull request number.
            reviewers: List of user logins to remove.
            team_reviewers: List of team slugs to remove.

        Returns:
            The updated PullRequest object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == repo_id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"Pull request #{pull_number} not found")

        if reviewers:
            for login in reviewers:
                u = self._get_user_by_login(login)
                if u.id in pr.requested_reviewer_ids:
                    pr.requested_reviewer_ids.remove(u.id)

        pr.updated_at = self._now()
        return pr.model_dump()

    @tool
    def list_pull_request_reviews(self, owner: str, repo: str, pull_number: int,
                                  per_page: int = 30, page: int = 1) -> dict:
        """Lists all reviews on a pull request.

        Args:
            owner: User or organization login.
            repo: Repository name.
            pull_number: Pull request number.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == repo_id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"Pull request #{pull_number} not found")

        reviews = [rv for rv in self.config.pull_request_reviews.values() if rv.pr_id == pr.id]
        reviews.sort(key=lambda rv: rv.submitted_at or "")
        return self._paginate([r.model_dump() for r in reviews], per_page, page)

    @tool
    def create_pull_request_review(self, owner: str, repo: str, pull_number: int,
                                   body: str = "", event: str = "COMMENT",
                                   commit_sha: Optional[str] = None) -> dict:
        """Submits a review on a pull request.

        Args:
            owner: User or organization login.
            repo: Repository name.
            pull_number: Pull request number.
            body: Review body.
            event: 'APPROVE', 'REQUEST_CHANGES', 'COMMENT'.
            commit_sha: SHA of commit to review.

        Returns:
            The created PullRequestReview object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == repo_id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"Pull request #{pull_number} not found")

        if pr.draft and event in ("APPROVE", "REQUEST_CHANGES"):
            raise RuntimeError("Cannot approve or request changes on a draft pull request")

        user = self._get_user_by_login(owner)

        # A user cannot approve their own PR
        if event == "APPROVE" and user.id == pr.author_id:
            raise RuntimeError("Cannot approve your own pull request")

        now = self._now()
        review_id = self._gen_id("review_")
        sha = commit_sha or pr.head_sha

        # Check for existing non-dismissed review by same user - replace it
        for existing_rv in list(self.config.pull_request_reviews.values()):
            if existing_rv.pr_id == pr.id and existing_rv.reviewer_id == user.id and existing_rv.state != "DISMISSED":
                # Replace by deleting old one
                del self.config.pull_request_reviews[existing_rv.id]

        rv_state_map = {
            "APPROVE": "APPROVED",
            "REQUEST_CHANGES": "CHANGES_REQUESTED",
            "COMMENT": "COMMENTED",
        }

        review = PullRequestReview(
            id=review_id,
            pr_id=pr.id,
            reviewer_id=user.id,
            state=rv_state_map.get(event, "COMMENTED"),
            body=body,
            commit_sha=sha,
            submitted_at=now if event != "COMMENT" else now,
        )
        self.config.pull_request_reviews[review_id] = review
        pr.review_comments_count += 1
        pr.updated_at = now
        return review.model_dump()

    @tool
    def dismiss_pull_request_review(self, owner: str, repo: str, pull_number: int,
                                    review_id: str, message: str) -> dict:
        """Dismisses a review.

        Args:
            owner: User or organization login.
            repo: Repository name.
            pull_number: Pull request number.
            review_id: Review ID.
            message: Dismissal message.

        Returns:
            The updated PullRequestReview object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        review = self.config.pull_request_reviews.get(review_id)
        if review is None:
            raise RuntimeError(f"Review '{review_id}' not found")

        if review.state not in ("APPROVED", "CHANGES_REQUESTED"):
            raise RuntimeError("Only APPROVED or CHANGES_REQUESTED reviews can be dismissed")

        # Authorization check: only the review author or a site admin can dismiss
        caller = self._get_user_by_login(owner)
        is_admin = caller.site_admin
        is_author = review.reviewer_id == caller.id

        if not is_author and not is_admin:
            raise RuntimeError("Only the review author or a site admin can dismiss a review")

        # If enforce_admins is enabled on the branch, even admins are restricted
        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == repo_id and p.number == pull_number:
                pr = p
                break
        if pr:
            protection = self._get_protection(repo_id, pr.base_branch)
            if protection and protection.enforce_admins and is_admin and not is_author:
                # Admin dismissing someone else's review when enforce_admins is true is not allowed
                raise RuntimeError("Branch protection enforce_admins prevents admins from dismissing others' reviews")

        review.state = "DISMISSED"
        review.body = review.body + f"\n\n[Dismissed: {message}]"
        return review.model_dump()

    @tool
    def list_pull_request_commits(self, owner: str, repo: str, pull_number: int,
                                  per_page: int = 30, page: int = 1) -> dict:
        """Lists commits on the PR's head branch compared to base.

        Args:
            owner: User or organization login.
            repo: Repository name.
            pull_number: Pull request number.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        pr = None
        for p in self.config.pull_requests.values():
            if p.repo_id == repo_id and p.number == pull_number:
                pr = p
                break
        if pr is None:
            raise RuntimeError(f"Pull request #{pull_number} not found")

        # Return all commits in the repo (simplified - real would diff)
        commits = [c for c in self.config.commits.values() if c.repo_id == repo_id]
        commits.sort(key=lambda c: c.created_at, reverse=True)
        return self._paginate([c.model_dump() for c in commits], per_page, page)

    @tool
    def list_pull_request_files(self, owner: str, repo: str, pull_number: int,
                                per_page: int = 30, page: int = 1) -> dict:
        """Lists changed files in the pull request.

        Args:
            owner: User or organization login.
            repo: Repository name.
            pull_number: Pull request number.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        # Simplified - return empty file list with basic info
        return self._paginate([], per_page, page)

    # -----------------------------------------------------------------------
    # Commit status tools
    # -----------------------------------------------------------------------

    @tool
    def list_commit_statuses(self, owner: str, repo: str, sha: str,
                             per_page: int = 30, page: int = 1) -> dict:
        """Lists statuses for a specific commit SHA.

        Args:
            owner: User or organization login.
            repo: Repository name.
            sha: 40-char commit SHA.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        statuses = [s for s in self.config.commit_statuses.values()
                    if s.repo_id == repo_id and s.sha == sha]
        statuses.sort(key=lambda s: s.created_at)
        return self._paginate([s.model_dump() for s in statuses], per_page, page)

    @tool
    def create_commit_status(self, owner: str, repo: str, sha: str,
                             state: str, target_url: Optional[str] = None,
                             description: str = "", context: str = "default") -> dict:
        """Creates or updates a commit status.

        Args:
            owner: User or organization login.
            repo: Repository name.
            sha: 40-char commit SHA.
            state: 'pending', 'success', 'failure', 'error'.
            target_url: URL for more details.
            description: Short description, max 140 chars.
            context: Context string, max 255 chars.

        Returns:
            The created/updated CommitStatus object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        if len(description) > 140:
            raise RuntimeError("Description must be at most 140 characters")
        if len(context) > 255:
            raise RuntimeError("Context must be at most 255 characters")

        state = state.lower()
        if state not in ("pending", "success", "failure", "error"):
            raise RuntimeError("State must be 'pending', 'success', 'failure', or 'error'")

        # Check max 1000 statuses per commit
        existing_count = sum(1 for s in self.config.commit_statuses.values()
                             if s.repo_id == repo_id and s.sha == sha)
        if existing_count >= 1000:
            raise RuntimeError("Maximum 1000 statuses per commit SHA")

        now = self._now()

        # Check if status with same context exists - overwrite
        for s in self.config.commit_statuses.values():
            if s.repo_id == repo_id and s.sha == sha and s.context == context:
                s.state = state
                s.description = description
                s.target_url = target_url
                s.updated_at = now
                return s.model_dump()

        status_id = self._gen_id("status_")
        cs = CommitStatus(
            id=status_id,
            repo_id=repo_id,
            sha=sha,
            state=state,
            description=description,
            context=context,
            target_url=target_url,
            creator_id="",
            created_at=now,
            updated_at=now,
        )
        self.config.commit_statuses[status_id] = cs
        return cs.model_dump()

    @tool
    def get_combined_status(self, owner: str, repo: str, sha: str) -> dict:
        """Returns the combined status for a commit.

        Args:
            owner: User or organization login.
            repo: Repository name.
            sha: 40-char commit SHA.

        Returns:
            Dict with combined state and statuses array.
        """
        self._check_rate_limit(mutation=False)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        combined = self._compute_combined_status(repo_id, sha)
        statuses = [s.model_dump() for s in self.config.commit_statuses.values()
                    if s.repo_id == repo_id and s.sha == sha]

        return {
            "state": combined,
            "statuses": statuses,
            "sha": sha,
            "total_count": len(statuses),
        }

    # -----------------------------------------------------------------------
    # Workflow tools
    # -----------------------------------------------------------------------

    @tool
    def list_workflows(self, owner: str, repo: str, per_page: int = 30, page: int = 1) -> dict:
        """Lists all workflows in a repository.

        Args:
            owner: User or organization login.
            repo: Repository name.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        workflows = [wf for wf in self.config.workflows.values() if wf.repo_id == repo_id]
        return self._paginate([w.model_dump() for w in workflows], per_page, page)

    @tool
    def get_workflow(self, owner: str, repo: str, workflow_id: str) -> dict:
        """Returns a specific workflow by ID.

        Args:
            owner: User or organization login.
            repo: Repository name.
            workflow_id: Workflow ID.

        Returns:
            The Workflow object as a dict.
        """
        self._check_rate_limit(mutation=False)
        r = self._get_repo_by_full_name(owner, repo)
        wf = self.config.workflows.get(workflow_id)
        if wf is None or wf.repo_id != r.id:
            raise RuntimeError(f"Workflow '{workflow_id}' not found")
        return wf.model_dump()

    @tool
    def list_workflow_runs(self, owner: str, repo: str,
                           workflow_id: Optional[str] = None,
                           actor: Optional[str] = None,
                           branch: Optional[str] = None,
                           event: Optional[str] = None,
                           status: Optional[str] = None,
                           per_page: int = 30, page: int = 1) -> dict:
        """Lists workflow runs, optionally filtered.

        Args:
            owner: User or organization login.
            repo: Repository name.
            workflow_id: Workflow ID (optional, all if omitted).
            actor: User login who triggered.
            branch: Branch name.
            event: Trigger event type.
            status: Run status.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        runs = [wr for wr in self.config.workflow_runs.values() if wr.repo_id == repo_id]
        if workflow_id is not None:
            runs = [wr for wr in runs if wr.workflow_id == workflow_id]
        if actor is not None:
            actor_user = self._get_user_by_login(actor)
            runs = [wr for wr in runs if wr.actor_id == actor_user.id]
        if branch is not None:
            runs = [wr for wr in runs if wr.head_branch == branch]
        if event is not None:
            runs = [wr for wr in runs if wr.event == event]
        if status is not None:
            runs = [wr for wr in runs if wr.status == status]

        runs.sort(key=lambda wr: wr.created_at, reverse=True)
        return self._paginate([w.model_dump() for w in runs], per_page, page)

    @tool
    def get_workflow_run(self, owner: str, repo: str, run_id: str) -> dict:
        """Returns a specific workflow run by ID.

        Args:
            owner: User or organization login.
            repo: Repository name.
            run_id: Workflow run ID.

        Returns:
            The WorkflowRun object as a dict.
        """
        self._check_rate_limit(mutation=False)
        r = self._get_repo_by_full_name(owner, repo)
        wr = self.config.workflow_runs.get(run_id)
        if wr is None or wr.repo_id != r.id:
            raise RuntimeError(f"Workflow run '{run_id}' not found")
        return wr.model_dump()

    @tool
    def cancel_workflow_run(self, owner: str, repo: str, run_id: str) -> dict:
        """Cancels an in-progress or queued workflow run.

        Args:
            owner: User or organization login.
            repo: Repository name.
            run_id: Workflow run ID.

        Returns:
            The updated WorkflowRun object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        wr = self.config.workflow_runs.get(run_id)
        if wr is None or wr.repo_id != r.id:
            raise RuntimeError(f"Workflow run '{run_id}' not found")

        if wr.status not in ("queued", "in_progress", "pending", "waiting", "requested"):
            raise RuntimeError(f"Cannot cancel workflow run with status '{wr.status}'")

        now = self._now()
        wr.status = "completed"
        wr.conclusion = "cancelled"
        wr.updated_at = now

        # Cancel all jobs in this run that are not yet completed
        for job in self.config.workflow_jobs.values():
            if job.run_id == run_id and job.status != "completed":
                job.status = "completed"
                job.conclusion = "cancelled"
                job.completed_at = now

        return wr.model_dump()

    @tool
    def rerun_workflow(self, owner: str, repo: str, run_id: str) -> dict:
        """Re-runs a completed workflow run.

        Args:
            owner: User or organization login.
            repo: Repository name.
            run_id: Workflow run ID to rerun.

        Returns:
            The new WorkflowRun object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id
        original = self.config.workflow_runs.get(run_id)
        if original is None or original.repo_id != repo_id:
            raise RuntimeError(f"Workflow run '{run_id}' not found")

        if original.status != "completed":
            raise RuntimeError("Can only rerun completed workflow runs")

        now = self._now()
        new_run_id = self._gen_id("run_")

        # Increment run_number
        existing_runs = [wr for wr in self.config.workflow_runs.values() if wr.workflow_id == original.workflow_id]
        run_number = max((wr.run_number for wr in existing_runs), default=0) + 1

        # Check max 1000 stored per workflow
        if len(existing_runs) >= 1000:
            raise RuntimeError("Maximum 1000 workflow runs stored per workflow")

        # Check max 256 jobs per workflow when rerunning
        existing_jobs = [j for j in self.config.workflow_jobs.values() if j.run_id == original.id]
        if len(existing_jobs) > 256:
            raise RuntimeError("Maximum 256 jobs per workflow")

        new_run = WorkflowRun(
            id=new_run_id,
            repo_id=repo_id,
            workflow_id=original.workflow_id,
            run_number=run_number,
            event=original.event,
            head_branch=original.head_branch,
            head_sha=original.head_sha,
            status="queued",
            run_attempt=original.run_attempt + 1,
            actor_id=original.actor_id,
            triggering_actor_id=original.triggering_actor_id,
            created_at=now,
            updated_at=now,
        )
        self.config.workflow_runs[new_run_id] = new_run
        return new_run.model_dump()

    @tool
    def list_workflow_jobs(self, owner: str, repo: str, run_id: str,
                           per_page: int = 30, page: int = 1) -> dict:
        """Lists jobs in a workflow run.

        Args:
            owner: User or organization login.
            repo: Repository name.
            run_id: Workflow run ID.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)

        jobs = [j for j in self.config.workflow_jobs.values() if j.run_id == run_id]
        return self._paginate([j.model_dump() for j in jobs], per_page, page)

    @tool
    def get_workflow_job(self, owner: str, repo: str, job_id: str) -> dict:
        """Returns a specific job with its steps.

        Args:
            owner: User or organization login.
            repo: Repository name.
            job_id: Job ID.

        Returns:
            The WorkflowJob object as a dict.
        """
        self._check_rate_limit(mutation=False)
        job = self.config.workflow_jobs.get(job_id)
        if job is None:
            raise RuntimeError(f"Job '{job_id}' not found")
        return job.model_dump()

    @tool
    def update_workflow_job(self, owner: str, repo: str, run_id: str, job_id: str,
                            status: str,
                            conclusion: Optional[str] = None) -> dict:
        """Updates the status of a workflow job and schedules dependent jobs.

        Args:
            owner: User or organization login.
            repo: Repository name.
            run_id: Workflow run ID.
            job_id: Job ID.
            status: New status ('queued', 'in_progress', 'completed').
            conclusion: Required when status is 'completed': 'success', 'failure', 'cancelled', 'skipped'.

        Returns:
            The updated WorkflowJob object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)

        wr = self.config.workflow_runs.get(run_id)
        if wr is None or wr.repo_id != r.id:
            raise RuntimeError(f"Workflow run '{run_id}' not found")

        job = self.config.workflow_jobs.get(job_id)
        if job is None or job.run_id != run_id:
            raise RuntimeError(f"Job '{job_id}' not found in run '{run_id}'")

        now = self._now()

        if status == "completed":
            if conclusion is None:
                raise RuntimeError("Conclusion is required when status is 'completed'")
            if conclusion not in ("success", "failure", "cancelled", "skipped", "neutral", "timed_out", "action_required"):
                raise RuntimeError(f"Invalid conclusion '{conclusion}'")
            job.status = "completed"
            job.conclusion = conclusion
            job.completed_at = now
            # Schedule dependent jobs
            self._schedule_dependent_jobs(run_id)
            # If all jobs in this run are completed, update run status
            run_jobs = [j for j in self.config.workflow_jobs.values() if j.run_id == run_id]
            if all(j.status == "completed" for j in run_jobs):
                wr.status = "completed"
                conclusions = [j.conclusion for j in run_jobs if j.conclusion]
                if all(c == "success" for c in conclusions):
                    wr.conclusion = "success"
                elif "failure" in conclusions:
                    wr.conclusion = "failure"
                elif "cancelled" in conclusions:
                    wr.conclusion = "cancelled"
                else:
                    wr.conclusion = conclusions[0] if conclusions else "success"
                wr.updated_at = now
        elif status == "in_progress":
            job.status = "in_progress"
            job.started_at = now
        elif status == "queued":
            job.status = "queued"
        else:
            raise RuntimeError(f"Invalid status '{status}'")

        job.step_count = max(job.step_count, 1)
        wr.updated_at = now
        return job.model_dump()

    # -----------------------------------------------------------------------
    # Branch protection tools
    # -----------------------------------------------------------------------

    @tool
    def get_branch_protection(self, owner: str, repo: str, branch: str) -> dict:
        """Returns the branch protection configuration for the given branch.

        Args:
            owner: User or organization login.
            repo: Repository name.
            branch: Branch name.

        Returns:
            The BranchProtection object as a dict.
        """
        self._check_rate_limit(mutation=False)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        protection = self._get_protection(repo_id, branch)
        if protection is None:
            raise RuntimeError(f"No branch protection for '{branch}'")
        return protection.model_dump()

    @tool
    def update_branch_protection(self, owner: str, repo: str, branch: str,
                                 required_status_checks: Optional[dict] = None,
                                 required_pull_request_reviews: Optional[dict] = None,
                                 enforce_admins: Optional[bool] = None,
                                 restrictions: Optional[dict] = None,
                                 required_conversation_resolution: Optional[bool] = None,
                                 required_linear_history: Optional[bool] = None,
                                 allow_force_pushes: Optional[bool] = None,
                                 allow_deletions: Optional[bool] = None,
                                 lock_branch: Optional[bool] = None) -> dict:
        """Creates or replaces branch protection rules.

        Args:
            owner: User or organization login.
            repo: Repository name.
            branch: Branch name.
            required_status_checks: Object with 'strict', 'contexts', 'checks'.
            required_pull_request_reviews: Object with 'required_approving_review_count', etc.
            enforce_admins: Apply to admins.
            restrictions: Object with 'users', 'teams', 'apps' lists.
            required_conversation_resolution: Require all conversations resolved.
            required_linear_history: Require linear history.
            allow_force_pushes: Allow force pushes.
            allow_deletions: Allow deletions.
            lock_branch: Lock the branch.

        Returns:
            The BranchProtection object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        # Verify branch exists
        self._get_branch(repo_id, branch)

        # Validate review count
        if required_pull_request_reviews:
            count = required_pull_request_reviews.get("required_approving_review_count", 1)
            if count < 1 or count > 6:
                raise RuntimeError("Required approving review count must be between 1 and 6")

        # Validate required_status_checks contexts exist as commit status contexts
        if required_status_checks:
            contexts = required_status_checks.get("contexts", [])
            checks = required_status_checks.get("checks", [])
            for ctx in contexts:
                # Check if any status with this context exists in this repo
                exists = any(s.context == ctx and s.repo_id == repo_id
                             for s in self.config.commit_statuses.values())
                if not exists:
                    # Also check check_runs for matching name
                    exists = any(cr.name == ctx and cr.repo_id == repo_id
                                 for cr in self.config.check_runs.values())
                if not exists:
                    raise RuntimeError(f"Required status check context '{ctx}' does not exist in this repository")
            for check in checks:
                check_name = check.get("context", "") if isinstance(check, dict) else check
                exists = any(cr.name == check_name and cr.repo_id == repo_id
                             for cr in self.config.check_runs.values())
                if not exists:
                    exists = any(s.context == check_name and s.repo_id == repo_id
                                 for s in self.config.commit_statuses.values())
                if not exists:
                    raise RuntimeError(f"Required check '{check_name}' does not exist in this repository")

        key = self._get_branch_key(repo_id, branch)
        existing = self.config.branch_protections.get(key)

        if existing:
            # Update existing
            if required_status_checks is not None:
                existing.required_status_checks = required_status_checks
            if required_pull_request_reviews is not None:
                existing.required_pull_request_reviews = required_pull_request_reviews
            if enforce_admins is not None:
                existing.enforce_admins = enforce_admins
            if restrictions is not None:
                existing.restrictions = restrictions
            if required_conversation_resolution is not None:
                existing.required_conversation_resolution = required_conversation_resolution
            if required_linear_history is not None:
                existing.required_linear_history = required_linear_history
            if allow_force_pushes is not None:
                existing.allow_force_pushes = allow_force_pushes
            if allow_deletions is not None:
                existing.allow_deletions = allow_deletions
            if lock_branch is not None:
                existing.lock_branch = lock_branch
            result = existing
        else:
            # Create new
            bp = BranchProtection(
                repo_id=repo_id,
                branch=branch,
                required_status_checks=required_status_checks or {"strict": False, "contexts": [], "checks": []},
                required_pull_request_reviews=required_pull_request_reviews or {"required_approving_review_count": 1, "dismiss_stale_reviews": False, "require_code_owner_reviews": False},
                enforce_admins=enforce_admins or False,
                restrictions=restrictions or {"users": [], "teams": [], "apps": []},
                required_conversation_resolution=required_conversation_resolution or False,
                required_linear_history=required_linear_history or False,
                allow_force_pushes=allow_force_pushes or False,
                allow_deletions=allow_deletions or False,
                lock_branch=lock_branch or False,
            )
            self.config.branch_protections[key] = bp
            result = bp

        return result.model_dump()

    @tool
    def remove_branch_protection(self, owner: str, repo: str, branch: str) -> dict:
        """Removes all protection rules from a branch.

        Args:
            owner: User or organization login.
            repo: Repository name.
            branch: Branch name.

        Returns:
            A confirmation dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        key = self._get_branch_key(repo_id, branch)
        if key not in self.config.branch_protections:
            raise RuntimeError(f"No branch protection for '{branch}'")

        del self.config.branch_protections[key]
        return {"message": f"Branch protection removed for '{branch}'"}

    @tool
    def get_admin_branch_protection(self, owner: str, repo: str, branch: str) -> dict:
        """Returns whether admin enforcement is enabled for the branch.

        Args:
            owner: User or organization login.
            repo: Repository name.
            branch: Branch name.

        Returns:
            Dict with enforce_admins field.
        """
        self._check_rate_limit(mutation=False)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        protection = self._get_protection(repo_id, branch)
        if protection is None:
            raise RuntimeError(f"No branch protection for '{branch}'")

        return {"enforce_admins": protection.enforce_admins}

    # -----------------------------------------------------------------------
    # Release tools
    # -----------------------------------------------------------------------

    @tool
    def list_releases(self, owner: str, repo: str, per_page: int = 30, page: int = 1) -> dict:
        """Lists releases in a repository.

        Args:
            owner: User or organization login.
            repo: Repository name.
            per_page: Items per page, max 100.
            page: Page number, 1-indexed.

        Returns:
            Paginated dict with 'items' and 'has_next'.
        """
        self._check_rate_limit(mutation=False)
        per_page = min(per_page, 100)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        releases = [rel for rel in self.config.releases.values() if rel.repo_id == repo_id]
        releases.sort(key=lambda rel: rel.created_at, reverse=True)
        return self._paginate([rel.model_dump() for rel in releases], per_page, page)

    @tool
    def get_release(self, owner: str, repo: str, release_id: str) -> dict:
        """Returns a release by ID.

        Args:
            owner: User or organization login.
            repo: Repository name.
            release_id: Release ID.

        Returns:
            The Release object as a dict.
        """
        self._check_rate_limit(mutation=False)
        r = self._get_repo_by_full_name(owner, repo)
        rel = self.config.releases.get(release_id)
        if rel is None or rel.repo_id != r.id:
            raise RuntimeError(f"Release '{release_id}' not found")
        return rel.model_dump()

    @tool
    def create_release(self, owner: str, repo: str, tag_name: str,
                       target_commitish: Optional[str] = None,
                       name: str = "", body: str = "",
                       draft: bool = False, prerelease: bool = False) -> dict:
        """Creates a release for a tag.

        Args:
            owner: User or organization login.
            repo: Repository name.
            tag_name: Git tag name.
            target_commitish: Branch name or commit SHA, defaults to default_branch.
            name: Release name, max 100 chars.
            body: Release body markdown, max 50000 chars.
            draft: Create as draft.
            prerelease: Mark as prerelease.

        Returns:
            The created Release object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        repo_id = r.id

        if len(name) > 100:
            raise RuntimeError("Release name must be at most 100 characters")
        if len(body) > 50000:
            raise RuntimeError("Release body must be at most 50000 characters")

        # Max 1000 releases
        repo_releases = [rel for rel in self.config.releases.values() if rel.repo_id == repo_id]
        if len(repo_releases) >= 1000:
            raise RuntimeError("Maximum 1000 releases per repository")

        # Check tag uniqueness
        for rel in repo_releases:
            if rel.tag_name == tag_name:
                raise RuntimeError(f"Release tag '{tag_name}' already exists")

        # Resolve target_commitish
        if target_commitish is None:
            target_commitish = r.default_branch

        # Validate target_commitish - check if it's a branch name or commit SHA
        branch_key = self._get_branch_key(repo_id, target_commitish)
        if branch_key in self.config.branches:
            pass  # valid branch
        elif target_commitish not in self.config.commits:
            # Check if it matches SHA pattern
            if not re.match(r'^[0-9a-f]{40}$', target_commitish):
                raise RuntimeError(f"Invalid target_commitish: '{target_commitish}' is not a valid branch or commit SHA")

        now = self._now()
        release_id = self._gen_id("release_")

        rel = Release(
            id=release_id,
            repo_id=repo_id,
            tag_name=tag_name,
            target_commitish=target_commitish,
            name=name,
            body=body,
            draft=draft,
            prerelease=prerelease,
            created_at=now,
            published_at=None if draft else now,
        )
        self.config.releases[release_id] = rel
        return rel.model_dump()

    @tool
    def update_release(self, owner: str, repo: str, release_id: str,
                       tag_name: Optional[str] = None,
                       target_commitish: Optional[str] = None,
                       name: Optional[str] = None,
                       body: Optional[str] = None,
                       draft: Optional[bool] = None,
                       prerelease: Optional[bool] = None) -> dict:
        """Updates a release's fields.

        Args:
            owner: User or organization login.
            repo: Repository name.
            release_id: Release ID.
            tag_name: New tag name.
            target_commitish: New target.
            name: New name.
            body: New body.
            draft: Change draft status.
            prerelease: Change prerelease status.

        Returns:
            The updated Release object as a dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        rel = self.config.releases.get(release_id)
        if rel is None or rel.repo_id != r.id:
            raise RuntimeError(f"Release '{release_id}' not found")

        if tag_name is not None:
            rel.tag_name = tag_name
        if target_commitish is not None:
            rel.target_commitish = target_commitish
        if name is not None:
            if len(name) > 100:
                raise RuntimeError("Release name must be at most 100 characters")
            rel.name = name
        if body is not None:
            if len(body) > 50000:
                raise RuntimeError("Release body must be at most 50000 characters")
            rel.body = body
        if draft is not None:
            rel.draft = draft
            if not draft and rel.published_at is None:
                rel.published_at = self._now()
        if prerelease is not None:
            rel.prerelease = prerelease

        return rel.model_dump()

    @tool
    def delete_release(self, owner: str, repo: str, release_id: str) -> dict:
        """Deletes a release. Does not delete the tag.

        Args:
            owner: User or organization login.
            repo: Repository name.
            release_id: Release ID.

        Returns:
            A confirmation dict.
        """
        self._check_rate_limit(mutation=True)
        r = self._get_repo_by_full_name(owner, repo)
        rel = self.config.releases.get(release_id)
        if rel is None or rel.repo_id != r.id:
            raise RuntimeError(f"Release '{release_id}' not found")

        del self.config.releases[release_id]
        return {"message": f"Release '{release_id}' deleted"}


TOOL_CLASS = DevPlatform
