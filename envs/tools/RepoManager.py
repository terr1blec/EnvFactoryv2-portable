from pydantic import BaseModel, Field
from typing import Dict, List, Optional
import re

from src.utils.decorator import tool

# ── Database Schema ───────────────────────────────────────────────

class Developer(BaseModel):
    """A developer account in the system."""
    developer_id: str = Field(..., pattern=r"^dev_.+$", description="Unique identifier, prefix dev_")
    username: str = Field(..., pattern=r"^[a-zA-Z0-9\-]+$", description="Unique handle, alphanumeric + hyphens")
    name: str = Field(..., description="Display name")
    email: str = Field(..., description="Email address")
    bio: str = Field(default="", description="Short biography")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Account creation timestamp")


class Repository(BaseModel):
    """A code repository owned by a developer."""
    repo_id: str = Field(..., pattern=r"^repo_.+$", description="Unique identifier, prefix repo_")
    owner_id: str = Field(..., description="FK to Developer")
    name: str = Field(..., description="Repository name, unique per owner")
    description: str = Field(default="", description="Short description")
    is_private: bool = Field(default=False, description="Whether the repo is private")
    default_branch: str = Field(default="main", description="Name of the default branch")
    allow_merge_commit: bool = Field(default=True, description="Whether merge commits are allowed")
    allow_squash_merge: bool = Field(default=True, description="Whether squash merging is allowed")
    allow_rebase_merge: bool = Field(default=True, description="Whether rebase merging is allowed")
    delete_branch_on_merge: bool = Field(default=False, description="Auto-delete head branch after merge")
    is_archived: bool = Field(default=False, description="Whether the repo is read-only")
    is_empty: bool = Field(default=True, description="Whether the repo has no commits yet")
    open_issues_count: int = Field(default=0, ge=0, description="Count of open issues")
    open_pr_count: int = Field(default=0, ge=0, description="Count of open PRs")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="Last modification timestamp")


class Commit(BaseModel):
    """A single commit in a repository."""
    commit_sha: str = Field(..., pattern=r"^[0-9a-f]{40}$", description="Full SHA hash, 40 hex chars")
    repo_id: str = Field(..., description="FK to Repository")
    author_id: str = Field(..., description="FK to Developer")
    message: str = Field(..., description="Commit message")
    branch: str = Field(..., description="Branch name this commit belongs to")
    parent_sha: Optional[str] = Field(default=None, description="SHA of parent commit (null for first commit)")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Commit timestamp")


class Branch(BaseModel):
    """A named branch in a repository."""
    branch_id: str = Field(..., description="Unique identifier")
    repo_id: str = Field(..., description="FK to Repository")
    name: str = Field(..., description="Branch name")
    latest_commit_sha: Optional[str] = Field(default=None, description="SHA of the latest commit on this branch")
    is_default: bool = Field(default=False, description="Whether this is the default branch")
    is_protected: bool = Field(default=False, description="Whether branch protection is enabled")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Creation timestamp")


class PullRequest(BaseModel):
    """A pull request proposing changes from one branch to another."""
    pr_number: int = Field(..., ge=1, description="Monotonically increasing per-repo PR number")
    repo_id: str = Field(..., description="FK to Repository")
    title: str = Field(..., description="PR title")
    body: str = Field(default="", description="PR description")
    head_branch: str = Field(..., description="Source branch name")
    base_branch: str = Field(..., description="Target branch name")
    state: str = Field(default="open", pattern=r"^(open|closed)$", description="open or closed")
    is_merged: bool = Field(default=False, description="Whether the PR was merged")
    merged_by_id: Optional[str] = Field(default=None, description="FK to Developer who merged")
    merge_method: Optional[str] = Field(default=None, pattern=r"^(merge|squash|rebase)$", description="merge, squash, or rebase")
    creator_id: str = Field(..., description="FK to Developer who opened")
    assignee_ids: List[str] = Field(default=[], description="Assigned developers")
    requested_reviewer_ids: List[str] = Field(default=[], description="Developers requested to review")
    is_draft: bool = Field(default=False, description="Whether the PR is a draft")
    mergeable: str = Field(default="unknown", pattern=r"^(mergeable|conflicting|unknown|not_mergeable)$", description="mergeable, conflicting, unknown, or not_mergeable")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="Last update timestamp")
    closed_at: Optional[str] = Field(default=None, description="When the PR was closed")
    merged_at: Optional[str] = Field(default=None, description="When the PR was merged")


class Review(BaseModel):
    """A review submitted on a pull request."""
    review_id: str = Field(..., description="Unique identifier")
    pr_number: int = Field(..., ge=1, description="FK to PullRequest")
    repo_id: str = Field(..., description="FK to Repository")
    reviewer_id: str = Field(..., description="FK to Developer who wrote the review")
    state: str = Field(..., pattern=r"^(APPROVED|CHANGES_REQUESTED|COMMENTED|DISMISSED|PENDING)$", description="Review state")
    body: str = Field(default="", description="Summary comment")
    commit_sha: str = Field(..., description="SHA the review is based on")
    submitted_at: str = Field(default="2024-01-01T00:00:00Z", description="Submission timestamp")
    dismissed_at: Optional[str] = Field(default=None, description="When dismissed (if applicable)")


class StatusCheck(BaseModel):
    """A status check on a commit."""
    check_id: str = Field(..., description="Unique identifier")
    commit_sha: str = Field(..., description="The commit this check applies to")
    context: str = Field(..., description="Name of the check")
    state: str = Field(..., pattern=r"^(pending|success|failure|error)$", description="pending, success, failure, or error")
    description: str = Field(default="", description="Human-readable description")
    target_url: str = Field(default="", description="URL to CI build page")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Creation timestamp")
    updated_at: str = Field(default="2024-01-01T00:00:00Z", description="Last update timestamp")


class BranchProtection(BaseModel):
    """Branch protection rules for a specific branch."""
    protection_id: str = Field(..., description="Unique identifier")
    repo_id: str = Field(..., description="FK to Repository")
    branch_name: str = Field(..., description="Branch name (can include wildcards)")
    required_approving_review_count: int = Field(default=0, ge=0, le=6, description="Number of APPROVED reviews needed (0-6)")
    dismiss_stale_reviews: bool = Field(default=False, description="New commits dismiss existing approvals")
    require_last_push_approval: bool = Field(default=False, description="Most recent push must be approved")
    required_status_check_contexts: List[str] = Field(default=[], description="Status check contexts that must pass")
    strict_status_checks: bool = Field(default=False, description="Branch must be up-to-date with base")
    enforce_for_admins: bool = Field(default=False, description="Protection applies to admins")
    allow_force_pushes: bool = Field(default=False, description="Whether force pushes are allowed")
    allow_deletions: bool = Field(default=False, description="Whether the branch can be deleted")
    required_linear_history: bool = Field(default=False, description="Require linear history (no merge commits)")
    lock_branch: bool = Field(default=False, description="Whether the branch is locked")


class Issue(BaseModel):
    """An issue in a repository."""
    issue_number: int = Field(..., ge=1, description="Monotonically increasing per-repo issue number")
    repo_id: str = Field(..., description="FK to Repository")
    title: str = Field(..., description="Issue title")
    body: str = Field(default="", description="Issue description")
    state: str = Field(default="open", pattern=r"^(open|closed)$", description="open or closed")
    creator_id: str = Field(..., description="FK to Developer")
    assignee_ids: List[str] = Field(default=[], description="Assigned developers")
    milestone_id: Optional[str] = Field(default=None, description="FK to Milestone")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Creation timestamp")
    closed_at: Optional[str] = Field(default=None, description="When the issue was closed")


class Milestone(BaseModel):
    """A milestone grouping issues and PRs."""
    milestone_id: str = Field(..., description="Unique identifier")
    repo_id: str = Field(..., description="FK to Repository")
    title: str = Field(..., description="Milestone title")
    description: str = Field(default="", description="Description")
    due_on: Optional[str] = Field(default=None, description="Due date")
    state: str = Field(default="open", pattern=r"^(open|closed)$", description="open or closed")
    open_issues: int = Field(default=0, ge=0, description="Count of open issues/PRs")
    closed_issues: int = Field(default=0, ge=0, description="Count of closed issues/PRs")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Creation timestamp")


class Release(BaseModel):
    """A software release."""
    release_id: str = Field(..., description="Unique identifier")
    repo_id: str = Field(..., description="FK to Repository")
    tag_name: str = Field(..., description="Git tag name")
    target_commitish: str = Field(default="main", description="Branch or commit SHA target")
    name: str = Field(..., description="Release title")
    body: str = Field(default="", description="Release notes")
    is_draft: bool = Field(default=True, description="Whether unpublished draft")
    is_prerelease: bool = Field(default=False, description="Whether pre-release")
    author_id: str = Field(..., description="FK to Developer")
    created_at: str = Field(default="2024-01-01T00:00:00Z", description="Creation timestamp")
    published_at: Optional[str] = Field(default=None, description="Publication timestamp")


class RepoManagerConfig(BaseModel):
    """Top-level configuration holding the full repository management state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string")
    next_dev_number: int = Field(default=1, ge=1, description="Auto-increment counter for developer_id suffixes")
    next_repo_number: int = Field(default=1, ge=1, description="Auto-increment counter for repo_id suffixes")
    next_branch_number: int = Field(default=1, ge=1, description="Auto-increment counter for branch_id suffixes")
    next_review_number: int = Field(default=1, ge=1, description="Auto-increment counter for review_id suffixes")
    next_check_number: int = Field(default=1, ge=1, description="Auto-increment counter for check_id suffixes")
    next_protection_number: int = Field(default=1, ge=1, description="Auto-increment counter for protection_id suffixes")
    next_milestone_number: int = Field(default=1, ge=1, description="Auto-increment counter for milestone_id suffixes")
    next_release_number: int = Field(default=1, ge=1, description="Auto-increment counter for release_id suffixes")
    next_pr_number_per_repo: Dict[str, int] = Field(default={}, description="Next PR number per repo_id")
    next_issue_number_per_repo: Dict[str, int] = Field(default={}, description="Next issue number per repo_id")
    developers: Dict[str, Developer] = Field(default={
        "dev_1": Developer(developer_id="dev_1", username="alice", name="Alice", email="alice@example.com", bio="Lead developer", created_at="2024-01-01T00:00:00Z"),
        "dev_2": Developer(developer_id="dev_2", username="bob", name="Bob", email="bob@example.com", bio="Backend engineer", created_at="2024-01-01T00:00:00Z"),
        "dev_3": Developer(developer_id="dev_3", username="carol", name="Carol", email="carol@example.com", bio="Frontend engineer", created_at="2024-01-01T00:00:00Z"),
        "dev_4": Developer(developer_id="dev_4", username="dave", name="Dave", email="dave@example.com", bio="DevOps engineer", created_at="2024-01-01T00:00:00Z"),
        "dev_5": Developer(developer_id="dev_5", username="eve", name="Eve", email="eve@example.com", bio="Security engineer", created_at="2024-01-01T00:00:00Z"),
        "dev_6": Developer(developer_id="dev_6", username="frank", name="Frank", email="frank@example.com", bio="Data engineer", created_at="2024-01-01T00:00:00Z"),
    }, description="Developers keyed by developer_id")
    repositories: Dict[str, Repository] = Field(default={}, description="Repositories keyed by repo_id")
    commits: Dict[str, Commit] = Field(default={}, description="Commits keyed by commit_sha")
    branches: Dict[str, Branch] = Field(default={}, description="Branches keyed by branch_id")
    pull_requests: Dict[str, PullRequest] = Field(default={}, description="Pull requests keyed by repo_id:pr_number")
    reviews: Dict[str, Review] = Field(default={}, description="Reviews keyed by review_id")
    status_checks: List[StatusCheck] = Field(default=[], description="All status checks")
    branch_protections: Dict[str, BranchProtection] = Field(default={}, description="Branch protections keyed by repo_id:branch_name")
    issues: Dict[str, Issue] = Field(default={}, description="Issues keyed by repo_id:issue_number")
    milestones: Dict[str, Milestone] = Field(default={}, description="Milestones keyed by milestone_id")
    releases: Dict[str, Release] = Field(default={}, description="Releases keyed by release_id")


DATABASE_SCHEMA = [
    Developer, Repository, Commit, Branch, PullRequest, Review,
    StatusCheck, BranchProtection, Issue, Milestone, Release,
    RepoManagerConfig
]

# ── Helper Functions ──────────────────────────────────────────────

def _generate_sha() -> str:
    """Generate a plausible 40-char hex SHA."""
    import hashlib, random
    return hashlib.sha1(str(random.getrandbits(256)).encode()).hexdigest()


def _now(state: RepoManagerConfig) -> str:
    """Return the current time string from the config."""
    return state.current_time


def _repo_pr_key(repo_id: str, pr_number: int) -> str:
    return f"{repo_id}:{pr_number}"


def _repo_issue_key(repo_id: str, issue_number: int) -> str:
    return f"{repo_id}:{issue_number}"


def _repo_branch_prot_key(repo_id: str, branch_name: str) -> str:
    return f"{repo_id}:{branch_name}"


# ── Environment Class ─────────────────────────────────────────────

class RepoManager:
    """GitHub-style code repository management environment."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = RepoManagerConfig(**config)

    # ── Private Helpers ──────────────────────────────────────────

    def _get_repo(self, repo_id: str) -> Repository:
        repo = self.config.repositories.get(repo_id)
        if not repo:
            raise ValueError(f"Repository not found: {repo_id}")
        return repo

    def _get_dev(self, developer_id: str) -> Developer:
        dev = self.config.developers.get(developer_id)
        if not dev:
            raise ValueError(f"Developer not found: {developer_id}")
        return dev

    def _get_branch(self, repo_id: str, name: str) -> Branch:
        for b in self.config.branches.values():
            if b.repo_id == repo_id and b.name == name:
                return b
        raise ValueError(f"Branch '{name}' not found in repo {repo_id}")

    def _get_pr(self, repo_id: str, pr_number: int) -> PullRequest:
        key = _repo_pr_key(repo_id, pr_number)
        pr = self.config.pull_requests.get(key)
        if not pr:
            raise ValueError(f"PR #{pr_number} not found in repo {repo_id}")
        return pr

    def _get_milestone(self, milestone_id: str) -> Milestone:
        ms = self.config.milestones.get(milestone_id)
        if not ms:
            raise ValueError(f"Milestone not found: {milestone_id}")
        return ms

    def _check_repo_archived(self, repo_id: str) -> None:
        repo = self._get_repo(repo_id)
        if repo.is_archived:
            raise ValueError(f"Repository {repo_id} is archived and cannot be modified")

    def _resolve_commitish(self, repo_id: str, target: str) -> str:
        """Resolve a branch name or sha to a commit SHA."""
        # Check if it's a branch name
        for b in self.config.branches.values():
            if b.repo_id == repo_id and b.name == target and b.latest_commit_sha:
                return b.latest_commit_sha
        # Check if it's a commit SHA
        commit = self.config.commits.get(target)
        if commit and commit.repo_id == repo_id:
            return target
        raise ValueError(f"Cannot resolve '{target}' to a commit in repo {repo_id}")

    def _count_approvals(self, repo_id: str, pr_number: int, base_branch: str) -> int:
        """Count distinct APPROVED reviews that are not dismissed and not stale."""
        pr = self._get_pr(repo_id, pr_number)
        protection = self.config.branch_protections.get(_repo_branch_prot_key(repo_id, base_branch))

        distinct_approvers = set()
        # Collect all non-dismissed reviews for this PR, ordered by time
        pr_reviews = [r for r in self.config.reviews.values()
                      if r.pr_number == pr_number and r.repo_id == repo_id]
        # Sort by submitted_at
        pr_reviews.sort(key=lambda r: r.submitted_at)

        # If dismiss_stale_reviews, we need to check if new commits were pushed after the review
        dismiss_stale = False
        if protection and protection.dismiss_stale_reviews:
            dismiss_stale = True

        # Get the latest commit on the head branch at the time of checking
        try:
            head_branch = self._get_branch(repo_id, pr.head_branch)
            latest_head_sha = head_branch.latest_commit_sha
        except ValueError:
            latest_head_sha = None

        for r in pr_reviews:
            if r.state == "DISMISSED":
                continue
            if r.state == "APPROVED":
                # Check if stale
                if dismiss_stale and latest_head_sha and r.commit_sha != latest_head_sha:
                    continue
                distinct_approvers.add(r.reviewer_id)

        return len(distinct_approvers)

    # ── Tool: Developer Management ───────────────────────────────

    @tool
    def get_developer(self, developer_id: str) -> dict:
        """Returns developer profile by developer_id.

        Args:
            developer_id: Developer ID.

        Returns:
            Dictionary with developer details.
        """
        dev = self._get_dev(developer_id)
        return dev.model_dump()

    @tool
    def list_developers(self) -> dict:
        """Returns all developers in the system.

        Args:
            None.

        Returns:
            Dictionary with a 'developers' list.
        """
        return {"developers": [d.model_dump() for d in self.config.developers.values()]}

    # ── Tool: Repository Management ──────────────────────────────

    @tool
    def create_repository(self, name: str, description: str = "", is_private: bool = False,
                          auto_init: bool = False, allow_merge_commit: bool = True,
                          allow_squash_merge: bool = True, allow_rebase_merge: bool = True,
                          delete_branch_on_merge: bool = False) -> dict:
        """Creates a new repository owned by the authenticated developer.

        Args:
            name: Repository name, unique per owner.
            description: Short description.
            is_private: Whether the repo is private.
            auto_init: Create an initial commit on main.
            allow_merge_commit: Allow merge commits.
            allow_squash_merge: Allow squash merging.
            allow_rebase_merge: Allow rebase merging.
            delete_branch_on_merge: Auto-delete head branch after merge.

        Returns:
            Dictionary with the created repository details.
        """
        owner_id = "dev_1"  # Simplified: the "authenticated" developer is dev_1

        # Validate owner exists
        self._get_dev(owner_id)

        # Check uniqueness of name per owner
        for repo in self.config.repositories.values():
            if repo.owner_id == owner_id and repo.name == name:
                raise ValueError(f"Repository '{name}' already exists for this owner")

        repo_id = f"repo_{self.config.next_repo_number}"
        self.config.next_repo_number += 1

        now = _now(self.config)
        repo = Repository(
            repo_id=repo_id,
            owner_id=owner_id,
            name=name,
            description=description,
            is_private=is_private,
            default_branch="main",
            allow_merge_commit=allow_merge_commit,
            allow_squash_merge=allow_squash_merge,
            allow_rebase_merge=allow_rebase_merge,
            delete_branch_on_merge=delete_branch_on_merge,
            is_archived=False,
            is_empty=not auto_init,
            open_issues_count=0,
            open_pr_count=0,
            created_at=now,
            updated_at=now,
        )
        self.config.repositories[repo_id] = repo

        # Track PR/issue numbering
        self.config.next_pr_number_per_repo[repo_id] = 1
        self.config.next_issue_number_per_repo[repo_id] = 1

        # Create default branch
        branch_id = f"branch_{self.config.next_branch_number}"
        self.config.next_branch_number += 1

        if auto_init:
            # Create initial commit on main
            sha = _generate_sha()
            commit = Commit(
                commit_sha=sha,
                repo_id=repo_id,
                author_id=owner_id,
                message="Initial commit",
                branch="main",
                parent_sha=None,
                created_at=now,
            )
            self.config.commits[sha] = commit
            latest_sha = sha
            repo.is_empty = False
        else:
            latest_sha = None

        main_branch = Branch(
            branch_id=branch_id,
            repo_id=repo_id,
            name="main",
            latest_commit_sha=latest_sha,
            is_default=True,
            is_protected=False,
            created_at=now,
        )
        self.config.branches[branch_id] = main_branch

        return repo.model_dump()

    @tool
    def update_repository(self, repo_id: str, name: Optional[str] = None,
                          description: Optional[str] = None,
                          is_private: Optional[bool] = None,
                          is_archived: Optional[bool] = None) -> dict:
        """Updates mutable fields of a repository.

        Args:
            repo_id: ID of the repository.
            name: New name.
            description: New description.
            is_private: Change visibility.
            is_archived: Archive or unarchive the repo.

        Returns:
            Dictionary with the updated repository details.
        """
        repo = self._get_repo(repo_id)

        # Block all mutations on archived repos (even unarchiving)
        if repo.is_archived:
            raise ValueError(f"Cannot modify archived repository {repo_id}")

        # Archiving with open PRs fails
        if is_archived is True and repo.open_pr_count > 0:
            raise ValueError(f"Cannot archive repository {repo_id} while it has {repo.open_pr_count} open PR(s)")

        if name is not None:
            # Check uniqueness
            for r in self.config.repositories.values():
                if r.repo_id != repo_id and r.owner_id == repo.owner_id and r.name == name:
                    raise ValueError(f"Repository name '{name}' already exists for this owner")
            repo.name = name

        if description is not None:
            repo.description = description
        if is_private is not None:
            repo.is_private = is_private
        if is_archived is not None:
            repo.is_archived = is_archived

        repo.updated_at = _now(self.config)
        return repo.model_dump()

    @tool
    def delete_repository(self, repo_id: str) -> dict:
        """Deletes the repository permanently. Fails if not archived first.

        Args:
            repo_id: ID of the repository to delete.

        Returns:
            Dictionary confirming deletion.
        """
        repo = self._get_repo(repo_id)
        if not repo.is_archived:
            raise ValueError(f"Cannot delete repository {repo_id}: it must be archived first")

        # Remove all associated data
        # Commits
        shas_to_remove = [sha for sha, c in self.config.commits.items() if c.repo_id == repo_id]
        for sha in shas_to_remove:
            del self.config.commits[sha]

        # Branches
        branch_ids_to_remove = [bid for bid, b in self.config.branches.items() if b.repo_id == repo_id]
        for bid in branch_ids_to_remove:
            del self.config.branches[bid]

        # PRs
        pr_keys_to_remove = [k for k in self.config.pull_requests if k.startswith(f"{repo_id}:")]
        for k in pr_keys_to_remove:
            del self.config.pull_requests[k]

        # Issues
        issue_keys_to_remove = [k for k in self.config.issues if k.startswith(f"{repo_id}:")]
        for k in issue_keys_to_remove:
            del self.config.issues[k]

        # Milestones
        ms_ids_to_remove = [mid for mid, m in self.config.milestones.items() if m.repo_id == repo_id]
        for mid in ms_ids_to_remove:
            del self.config.milestones[mid]

        # Releases
        release_ids_to_remove = [rid for rid, r in self.config.releases.items() if r.repo_id == repo_id]
        for rid in release_ids_to_remove:
            del self.config.releases[rid]

        # Branch protections
        bp_keys_to_remove = [k for k in self.config.branch_protections if k.startswith(f"{repo_id}:")]
        for k in bp_keys_to_remove:
            del self.config.branch_protections[k]

        # Reviews (for PRs in this repo)
        review_ids_to_remove = [rid for rid, rv in self.config.reviews.items() if rv.repo_id == repo_id]
        for rid in review_ids_to_remove:
            del self.config.reviews[rid]

        # Status checks
        self.config.status_checks = [sc for sc in self.config.status_checks if sc.commit_sha not in shas_to_remove]

        # Counter tracking
        if repo_id in self.config.next_pr_number_per_repo:
            del self.config.next_pr_number_per_repo[repo_id]
        if repo_id in self.config.next_issue_number_per_repo:
            del self.config.next_issue_number_per_repo[repo_id]

        # Remove the repo itself
        del self.config.repositories[repo_id]

        return {"deleted": True, "repo_id": repo_id}

    # ── Tool: Branch Management ──────────────────────────────────

    @tool
    def create_branch(self, repo_id: str, name: str, sha: str) -> dict:
        """Creates a new branch pointing to a specific commit SHA.

        Args:
            repo_id: ID of the repository.
            name: Branch name.
            sha: Commit SHA to branch from.

        Returns:
            Dictionary with branch details.
        """
        self._check_repo_archived(repo_id)
        repo = self._get_repo(repo_id)

        # Validate the commit exists in this repo
        commit = self.config.commits.get(sha)
        if not commit or commit.repo_id != repo_id:
            raise ValueError(f"Commit {sha} not found in repo {repo_id}")

        # Check branch name doesn't already exist
        for b in self.config.branches.values():
            if b.repo_id == repo_id and b.name == name:
                raise ValueError(f"Branch '{name}' already exists in repo {repo_id}")

        # Validate branch name (simple check)
        if not re.match(r'^[a-zA-Z0-9_\-\.\/]+$', name):
            raise ValueError(f"Invalid branch name: '{name}'")

        branch_id = f"branch_{self.config.next_branch_number}"
        self.config.next_branch_number += 1

        now = _now(self.config)
        branch = Branch(
            branch_id=branch_id,
            repo_id=repo_id,
            name=name,
            latest_commit_sha=sha,
            is_default=False,
            is_protected=False,
            created_at=now,
        )
        self.config.branches[branch_id] = branch

        repo.updated_at = now

        return branch.model_dump()

    @tool
    def delete_branch(self, repo_id: str, name: str) -> dict:
        """Deletes a branch. Fails if protected or is the default branch.

        Args:
            repo_id: ID of the repository.
            name: Branch name to delete.

        Returns:
            Dictionary confirming deletion.
        """
        self._check_repo_archived(repo_id)
        branch = self._get_branch(repo_id, name)

        if branch.is_default:
            raise ValueError(f"Cannot delete default branch '{name}' of repo {repo_id}")
        if branch.is_protected:
            raise ValueError(f"Cannot delete protected branch '{name}' of repo {repo_id}")

        branch_id_to_remove = branch.branch_id
        del self.config.branches[branch_id_to_remove]

        repo = self._get_repo(repo_id)
        repo.updated_at = _now(self.config)

        return {"deleted": True, "repo_id": repo_id, "branch": name}

    @tool
    def get_branch(self, repo_id: str, name: str) -> dict:
        """Returns branch details including latest commit SHA and protection status.

        Args:
            repo_id: ID of the repository.
            name: Branch name.

        Returns:
            Dictionary with branch details.
        """
        branch = self._get_branch(repo_id, name)
        return branch.model_dump()

    @tool
    def list_branches(self, repo_id: str, protected: Optional[bool] = None) -> dict:
        """Lists all branches in a repository.

        Args:
            repo_id: ID of the repository.
            protected: Filter to protected branches only.

        Returns:
            Dictionary with a 'branches' list.
        """
        repo = self._get_repo(repo_id)
        branches = []
        for b in self.config.branches.values():
            if b.repo_id == repo_id:
                if protected is None or b.is_protected == protected:
                    branches.append(b.model_dump())
        return {"branches": branches}

    # ── Tool: Commit Management ──────────────────────────────────

    @tool
    def get_commit(self, repo_id: str, sha: str) -> dict:
        """Returns details of a single commit by SHA.

        Args:
            repo_id: ID of the repository.
            sha: Commit SHA.

        Returns:
            Dictionary with commit details.
        """
        self._get_repo(repo_id)
        commit = self.config.commits.get(sha)
        if not commit or commit.repo_id != repo_id:
            raise ValueError(f"Commit {sha} not found in repo {repo_id}")
        return commit.model_dump()

    @tool
    def list_commits(self, repo_id: str, branch: str) -> dict:
        """Lists commits on a branch, most recent first.

        Args:
            repo_id: ID of the repository.
            branch: Branch name.

        Returns:
            Dictionary with a 'commits' list.
        """
        self._get_repo(repo_id)
        # Verify branch exists
        self._get_branch(repo_id, branch)

        branch_commits = []
        for c in self.config.commits.values():
            if c.repo_id == repo_id and c.branch == branch:
                branch_commits.append(c.model_dump())

        # Sort by created_at descending (most recent first)
        branch_commits.sort(key=lambda c: c["created_at"], reverse=True)
        return {"commits": branch_commits}

    @tool
    def create_commit(self, repo_id: str, branch: str, message: str) -> dict:
        """Creates a new commit on the specified branch.

        Args:
            repo_id: ID of the repository.
            branch: Branch name to commit to.
            message: Commit message.

        Returns:
            Dictionary with the created commit details.
        """
        self._check_repo_archived(repo_id)
        repo = self._get_repo(repo_id)
        branch_obj = self._get_branch(repo_id, branch)

        now = _now(self.config)
        sha = _generate_sha()

        commit = Commit(
            commit_sha=sha,
            repo_id=repo_id,
            author_id=repo.owner_id,
            message=message,
            branch=branch,
            parent_sha=branch_obj.latest_commit_sha,
            created_at=now,
        )
        self.config.commits[sha] = commit
        branch_obj.latest_commit_sha = sha
        repo.is_empty = False

        # Recalculate mergeable status for any open PRs using this branch as head
        for pr in self.config.pull_requests.values():
            if pr.repo_id == repo_id and pr.head_branch == branch and pr.state == "open":
                try:
                    base_branch_obj = self._get_branch(repo_id, pr.base_branch)
                    if base_branch_obj.latest_commit_sha and base_branch_obj.latest_commit_sha != sha:
                        pr.mergeable = "mergeable"
                    else:
                        pr.mergeable = "not_mergeable"
                except ValueError:
                    pr.mergeable = "not_mergeable"

        repo.updated_at = now
        return commit.model_dump()

    @tool
    def compare_commits(self, repo_id: str, base: str, head: str) -> dict:
        """Compares two commits or branches in the same repo.

        Args:
            repo_id: ID of the repository.
            base: Base commit SHA or branch name.
            head: Head commit SHA or branch name.

        Returns:
            Dictionary with a diff summary.
        """
        self._get_repo(repo_id)
        base_sha = self._resolve_commitish(repo_id, base)
        head_sha = self._resolve_commitish(repo_id, head)

        return {
            "base_commit": base_sha,
            "head_commit": head_sha,
            "files_changed": 1,  # Simplified
            "status": "ahead" if base_sha != head_sha else "identical",
        }

    # ── Tool: Pull Request Management ────────────────────────────

    @tool
    def create_pull_request(self, repo_id: str, title: str, head_branch: str,
                            base_branch: str, body: str = "", is_draft: bool = False) -> dict:
        """Opens a new pull request.

        Args:
            repo_id: ID of the repository.
            title: PR title.
            head_branch: Source branch name.
            base_branch: Target branch name.
            body: PR description.
            is_draft: Whether to create as draft.

        Returns:
            Dictionary with the created PR details.
        """
        self._check_repo_archived(repo_id)
        repo = self._get_repo(repo_id)

        # Validate branches exist
        head = self._get_branch(repo_id, head_branch)
        base = self._get_branch(repo_id, base_branch)

        if head_branch == base_branch:
            raise ValueError(f"Head and base branches must be different")

        # Check no open PR already exists with same head->base
        for pr in self.config.pull_requests.values():
            if pr.repo_id == repo_id and pr.head_branch == head_branch and pr.base_branch == base_branch and pr.state == "open":
                raise ValueError(f"An open PR already exists from '{head_branch}' to '{base_branch}' in repo {repo_id}")

        pr_number = self.config.next_pr_number_per_repo.get(repo_id, 1)
        self.config.next_pr_number_per_repo[repo_id] = pr_number + 1

        now = _now(self.config)
        creator_id = repo.owner_id  # Simplified: repo owner creates PRs

        # Compute mergeable status
        mergeable = "mergeable"
        # If head or base has no commits, not mergeable
        if repo.is_empty or not head.latest_commit_sha or not base.latest_commit_sha:
            mergeable = "not_mergeable"
        elif head.latest_commit_sha == base.latest_commit_sha:
            mergeable = "conflicting"
        else:
            mergeable = "mergeable"

        pr = PullRequest(
            pr_number=pr_number,
            repo_id=repo_id,
            title=title,
            body=body,
            head_branch=head_branch,
            base_branch=base_branch,
            state="open",
            is_merged=False,
            creator_id=creator_id,
            is_draft=is_draft,
            mergeable=mergeable,
            created_at=now,
            updated_at=now,
        )
        key = _repo_pr_key(repo_id, pr_number)
        self.config.pull_requests[key] = pr

        repo.open_pr_count += 1
        repo.updated_at = now

        return pr.model_dump()

    @tool
    def update_pull_request(self, repo_id: str, pr_number: int,
                            title: Optional[str] = None, body: Optional[str] = None,
                            state: Optional[str] = None, is_draft: Optional[bool] = None) -> dict:
        """Updates mutable PR fields.

        Args:
            repo_id: ID of the repository.
            pr_number: PR number.
            title: New title.
            body: New body.
            state: New state (open/closed).
            is_draft: Mark as ready or draft.

        Returns:
            Dictionary with the updated PR details.
        """
        self._check_repo_archived(repo_id)
        pr = self._get_pr(repo_id, pr_number)
        now = _now(self.config)

        if title is not None:
            pr.title = title
        if body is not None:
            pr.body = body

        if state is not None:
            if state == "closed" and pr.state == "open":
                pr.state = "closed"
                pr.closed_at = now
                repo = self._get_repo(repo_id)
                repo.open_pr_count = max(0, repo.open_pr_count - 1)
                repo.updated_at = now
            elif state == "open" and pr.state == "closed":
                pr.state = "open"
                pr.closed_at = None
                repo = self._get_repo(repo_id)
                repo.open_pr_count += 1
                repo.updated_at = now
            elif state not in ("open", "closed"):
                raise ValueError(f"Invalid state: {state}")

        if is_draft is not None:
            if pr.is_merged or pr.state == "closed":
                raise ValueError(f"Cannot change draft status on a closed/merged PR")
            pr.is_draft = is_draft

        pr.updated_at = now
        return pr.model_dump()

    @tool
    def get_pull_request(self, repo_id: str, pr_number: int) -> dict:
        """Returns full PR details by repo and PR number.

        Args:
            repo_id: ID of the repository.
            pr_number: PR number.

        Returns:
            Dictionary with PR details.
        """
        pr = self._get_pr(repo_id, pr_number)
        return pr.model_dump()

    @tool
    def request_reviewers(self, repo_id: str, pr_number: int, reviewer_ids: List[str]) -> dict:
        """Requests reviews from specific developers on a PR.

        Args:
            repo_id: ID of the repository.
            pr_number: PR number.
            reviewer_ids: List of developer IDs to request.

        Returns:
            Dictionary with updated PR reviewer info.
        """
        self._check_repo_archived(repo_id)
        pr = self._get_pr(repo_id, pr_number)
        if pr.state == "closed" or pr.is_merged:
            raise ValueError(f"Cannot request reviewers on a closed/merged PR")

        # Validate reviewers exist
        for rid in reviewer_ids:
            self._get_dev(rid)

        # Add to requested_reviewer_ids (avoid duplicates)
        for rid in reviewer_ids:
            if rid not in pr.requested_reviewer_ids:
                pr.requested_reviewer_ids.append(rid)

        pr.updated_at = _now(self.config)
        return {"requested_reviewer_ids": pr.requested_reviewer_ids}

    @tool
    def create_review(self, repo_id: str, pr_number: int, state: str,
                      reviewer_id: str, body: str = "") -> dict:
        """Submits a review on a pull request.

        Args:
            repo_id: ID of the repository.
            pr_number: PR number.
            state: APPROVED, CHANGES_REQUESTED, or COMMENTED.
            reviewer_id: Developer ID of the reviewer.
            body: Review comment.

        Returns:
            Dictionary with the created review details.
        """
        self._check_repo_archived(repo_id)
        pr = self._get_pr(repo_id, pr_number)
        if pr.state == "closed" or pr.is_merged:
            raise ValueError(f"Cannot review a closed/merged PR")

        if state not in ("APPROVED", "CHANGES_REQUESTED", "COMMENTED"):
            raise ValueError(f"Invalid review state: {state}")

        # Validate reviewer exists
        self._get_dev(reviewer_id)

        # Reviewer must be in the requested list (unless they have push access, i.e. repo owner)
        if reviewer_id not in pr.requested_reviewer_ids:
            repo = self._get_repo(repo_id)
            if reviewer_id != repo.owner_id:
                raise ValueError(f"Reviewer {reviewer_id} has not been requested to review")

        # Get the head commit SHA for the review
        try:
            head_branch = self._get_branch(repo_id, pr.head_branch)
            commit_sha = head_branch.latest_commit_sha or ""
        except ValueError:
            commit_sha = ""

        review_id = f"review_{self.config.next_review_number}"
        self.config.next_review_number += 1

        now = _now(self.config)
        review = Review(
            review_id=review_id,
            pr_number=pr_number,
            repo_id=repo_id,
            reviewer_id=reviewer_id,
            state=state,
            body=body,
            commit_sha=commit_sha,
            submitted_at=now,
        )
        self.config.reviews[review_id] = review

        # Remove reviewer from requested list
        if reviewer_id in pr.requested_reviewer_ids:
            pr.requested_reviewer_ids.remove(reviewer_id)

        pr.updated_at = now

        return review.model_dump()

    @tool
    def list_reviews(self, repo_id: str, pr_number: int) -> dict:
        """Lists all reviews on a PR in chronological order.

        Args:
            repo_id: ID of the repository.
            pr_number: PR number.

        Returns:
            Dictionary with a 'reviews' list.
        """
        pr = self._get_pr(repo_id, pr_number)
        pr_reviews = [r.model_dump() for r in self.config.reviews.values()
                      if r.pr_number == pr_number and r.repo_id == repo_id]
        pr_reviews.sort(key=lambda r: r.get("submitted_at", ""))
        return {"reviews": pr_reviews}

    @tool
    def dismiss_review(self, repo_id: str, pr_number: int, review_id: str, message: str) -> dict:
        """Dismisses a review.

        Args:
            repo_id: ID of the repository.
            pr_number: PR number.
            review_id: Review ID to dismiss.
            message: Dismissal reason.

        Returns:
            Dictionary with the dismissed review details.
        """
        self._check_repo_archived(repo_id)
        pr = self._get_pr(repo_id, pr_number)
        review = self.config.reviews.get(review_id)
        if not review or review.pr_number != pr_number or review.repo_id != repo_id:
            raise ValueError(f"Review {review_id} not found on PR #{pr_number} in repo {repo_id}")

        if review.state == "DISMISSED":
            raise ValueError(f"Review {review_id} is already dismissed")

        review.state = "DISMISSED"
        review.dismissed_at = _now(self.config)
        # Append dismissal reason to body for traceability
        review.body = review.body + f"\n[Dismissal reason: {message}]"

        pr.updated_at = _now(self.config)

        return review.model_dump()

    @tool
    def merge_pull_request(self, repo_id: str, pr_number: int,
                           merge_method: str = "merge",
                           commit_title: Optional[str] = None,
                           commit_message: Optional[str] = None) -> dict:
        """Merges a pull request after checking all gates.

        Args:
            repo_id: ID of the repository.
            pr_number: PR number.
            merge_method: merge, squash, or rebase.
            commit_title: Optional commit title.
            commit_message: Optional commit message.

        Returns:
            Dictionary with merge result.
        """
        if merge_method not in ("merge", "squash", "rebase"):
            raise ValueError(f"Invalid merge method: {merge_method}")

        self._check_repo_archived(repo_id)
        pr = self._get_pr(repo_id, pr_number)
        repo = self._get_repo(repo_id)

        # Gate 1: PR must be open
        if pr.state != "open":
            raise ValueError(f"Cannot merge a non-open PR (state={pr.state})")

        # Gate 2: PR must not be a draft
        if pr.is_draft:
            raise ValueError(f"Cannot merge a draft PR")

        # Gate 3: PR must be mergeable
        if pr.mergeable != "mergeable":
            raise ValueError(f"PR is not mergeable (status={pr.mergeable})")

        # Gate 4: Merge method must be allowed by repo
        if merge_method == "merge" and not repo.allow_merge_commit:
            raise ValueError(f"Merge commits are not allowed in this repository")
        if merge_method == "squash" and not repo.allow_squash_merge:
            raise ValueError(f"Squash merging is not allowed in this repository")
        if merge_method == "rebase" and not repo.allow_rebase_merge:
            raise ValueError(f"Rebase merging is not allowed in this repository")

        # Gate 5: Check base branch protection
        base_branch_name = pr.base_branch
        protection = self.config.branch_protections.get(_repo_branch_prot_key(repo_id, base_branch_name))
        base_branch_obj = self._get_branch(repo_id, base_branch_name)

        if protection:
            # 5a: Required linear history
            if protection.required_linear_history and merge_method == "merge":
                raise ValueError(f"Cannot merge with merge commit when required_linear_history is enabled for {base_branch_name}")

            # 5b: Required approving review count
            required_reviews = protection.required_approving_review_count
            if required_reviews > 0:
                approvals = self._count_approvals(repo_id, pr_number, base_branch_name)
                if approvals < required_reviews:
                    raise ValueError(
                        f"Need at least {required_reviews} approving review(s), got {approvals}"
                    )

            # 5c: Required status check contexts
            if protection.required_status_check_contexts:
                # Get the head commit
                try:
                    head_branch = self._get_branch(repo_id, pr.head_branch)
                    head_sha = head_branch.latest_commit_sha
                except ValueError:
                    head_sha = None

                if head_sha:
                    for ctx in protection.required_status_check_contexts:
                        # Find the latest status check for this context on this commit
                        matching = [sc for sc in self.config.status_checks
                                    if sc.commit_sha == head_sha and sc.context == ctx]
                        if not matching:
                            raise ValueError(f"Required status check '{ctx}' has not been set on commit {head_sha}")
                        latest = matching[-1]
                        if latest.state != "success":
                            raise ValueError(
                                f"Required status check '{ctx}' is not passing (state={latest.state})"
                            )

            # 5d: Strict status checks (branch must be up-to-date)
            if protection.strict_status_checks:
                base_sha = base_branch_obj.latest_commit_sha
                try:
                    head_branch = self._get_branch(repo_id, pr.head_branch)
                    head_sha = head_branch.latest_commit_sha
                except ValueError:
                    head_sha = None
                # Walk the parent chain from head to see if base_sha is reachable
                if base_sha and head_sha and base_sha != head_sha:
                    current = head_sha
                    found = False
                    while current:
                        if current == base_sha:
                            found = True
                            break
                        commit = self.config.commits.get(current)
                        if commit and commit.parent_sha:
                            current = commit.parent_sha
                        else:
                            break
                    if not found:
                        raise ValueError("Head branch is not up-to-date with base branch: base has commits not in head history")

        # Gate 6: Branch must not be locked
        if protection and protection.lock_branch:
            raise ValueError(f"Branch '{base_branch_name}' is locked")

        # All gates passed! Perform the merge.
        now = _now(self.config)

        # Create merge commit
        merge_sha = _generate_sha()
        head_branch_obj = self._get_branch(repo_id, pr.head_branch)
        head_sha = head_branch_obj.latest_commit_sha

        merge_commit = Commit(
            commit_sha=merge_sha,
            repo_id=repo_id,
            author_id=pr.creator_id,  # Simplified: PR creator as merge author
            message=commit_message or f"Merge branch '{pr.head_branch}' into {pr.base_branch}",
            branch=pr.base_branch,
            parent_sha=base_branch_obj.latest_commit_sha,
            created_at=now,
        )
        self.config.commits[merge_sha] = merge_commit

        # Update base branch to point to merge commit
        base_branch_obj.latest_commit_sha = merge_sha

        # Update PR
        pr.state = "closed"
        pr.is_merged = True
        pr.merged_by_id = repo.owner_id  # Simplified
        pr.merge_method = merge_method
        pr.merged_at = now
        pr.closed_at = now
        pr.updated_at = now
        pr.mergeable = "mergeable"

        # Decrement open PR count
        repo.open_pr_count = max(0, repo.open_pr_count - 1)

        # Optionally delete head branch
        if repo.delete_branch_on_merge and not head_branch_obj.is_default and not head_branch_obj.is_protected:
            del self.config.branches[head_branch_obj.branch_id]

        repo.updated_at = now

        return {
            "merged": True,
            "sha": merge_sha,
            "message": f"Successfully merged PR #{pr_number}",
        }

    # ── Tool: Status Checks ──────────────────────────────────────

    @tool
    def create_commit_status(self, repo_id: str, commit_sha: str, state: str,
                             context: str, description: str = "") -> dict:
        """Sets a status check on a commit.

        Args:
            repo_id: ID of the repository.
            commit_sha: Commit SHA.
            state: pending, success, failure, or error.
            context: Name of the check.
            description: Human-readable description.

        Returns:
            Dictionary with the status check details.
        """
        self._check_repo_archived(repo_id)
        self._get_repo(repo_id)
        commit = self.config.commits.get(commit_sha)
        if not commit or commit.repo_id != repo_id:
            raise ValueError(f"Commit {commit_sha} not found in repo {repo_id}")

        if state not in ("pending", "success", "failure", "error"):
            raise ValueError(f"Invalid state: {state}")

        now = _now(self.config)

        # Check if a status with same context already exists on this commit - update it
        existing = None
        for sc in self.config.status_checks:
            if sc.commit_sha == commit_sha and sc.context == context:
                existing = sc
                break

        if existing:
            existing.state = state
            existing.description = description
            existing.updated_at = now
            return existing.model_dump()

        # Create new
        check_id = f"check_{self.config.next_check_number}"
        self.config.next_check_number += 1

        status = StatusCheck(
            check_id=check_id,
            commit_sha=commit_sha,
            context=context,
            state=state,
            description=description,
            target_url="",
            created_at=now,
            updated_at=now,
        )
        self.config.status_checks.append(status)
        return status.model_dump()

    @tool
    def get_combined_status(self, repo_id: str, commit_sha: str) -> dict:
        """Returns the combined status for a commit.

        Args:
            repo_id: ID of the repository.
            commit_sha: Commit SHA.

        Returns:
            Dictionary with the combined status.
        """
        self._get_repo(repo_id)
        commit = self.config.commits.get(commit_sha)
        if not commit or commit.repo_id != repo_id:
            raise ValueError(f"Commit {commit_sha} not found in repo {repo_id}")

        checks = [sc for sc in self.config.status_checks if sc.commit_sha == commit_sha]

        # Get the latest status per context
        latest_by_context = {}
        for sc in checks:
            if sc.context not in latest_by_context or sc.updated_at > latest_by_context[sc.context].updated_at:
                latest_by_context[sc.context] = sc

        statuses = list(latest_by_context.values())

        if not statuses:
            state = "pending"
        elif any(s.state in ("failure", "error") for s in statuses):
            state = "failure"
        elif any(s.state == "pending" for s in statuses):
            state = "pending"
        else:
            state = "success"

        return {
            "state": state,
            "statuses": [s.model_dump() for s in statuses],
            "commit_sha": commit_sha,
        }

    # ── Tool: Branch Protection ──────────────────────────────────

    @tool
    def update_branch_protection(self, repo_id: str, branch_name: str,
                                 required_approving_review_count: int = 0,
                                 dismiss_stale_reviews: bool = False,
                                 required_status_check_contexts: List[str] = [],
                                 strict_status_checks: bool = False,
                                 enforce_for_admins: bool = False,
                                 allow_force_pushes: bool = False,
                                 allow_deletions: bool = False,
                                 required_linear_history: bool = False,
                                 lock_branch: bool = False) -> dict:
        """Enables or updates branch protection rules for a branch.

        Args:
            repo_id: ID of the repository.
            branch_name: Branch name.
            required_approving_review_count: Number of approvals needed (0-6).
            dismiss_stale_reviews: New commits dismiss approvals.
            required_status_check_contexts: List of context names that must pass.
            strict_status_checks: Branch must be up-to-date.
            enforce_for_admins: Apply to admins.
            allow_force_pushes: Allow force pushes.
            allow_deletions: Allow branch deletion.
            required_linear_history: Require linear history.
            lock_branch: Whether the branch is locked (prevents all changes).

        Returns:
            Dictionary with the protection rules.
        """
        if required_approving_review_count < 0 or required_approving_review_count > 6:
            raise ValueError("required_approving_review_count must be between 0 and 6")

        self._get_repo(repo_id)
        branch = self._get_branch(repo_id, branch_name)

        now = _now(self.config)
        key = _repo_branch_prot_key(repo_id, branch_name)

        # Create or replace
        protection_id = f"protection_{self.config.next_protection_number}"
        self.config.next_protection_number += 1

        protection = BranchProtection(
            protection_id=protection_id,
            repo_id=repo_id,
            branch_name=branch_name,
            required_approving_review_count=required_approving_review_count,
            dismiss_stale_reviews=dismiss_stale_reviews,
            require_last_push_approval=False,
            required_status_check_contexts=required_status_check_contexts,
            strict_status_checks=strict_status_checks,
            enforce_for_admins=enforce_for_admins,
            allow_force_pushes=allow_force_pushes,
            allow_deletions=allow_deletions,
            required_linear_history=required_linear_history,
            lock_branch=lock_branch,
        )
        self.config.branch_protections[key] = protection

        # Set branch protection flag
        branch.is_protected = True

        return protection.model_dump()

    @tool
    def get_branch_protection(self, repo_id: str, branch_name: str) -> dict:
        """Returns the protection rules for a branch.

        Args:
            repo_id: ID of the repository.
            branch_name: Branch name.

        Returns:
            Dictionary with protection rules, or empty dict if none.
        """
        self._get_repo(repo_id)
        self._get_branch(repo_id, branch_name)

        key = _repo_branch_prot_key(repo_id, branch_name)
        protection = self.config.branch_protections.get(key)
        if not protection:
            return {}
        return protection.model_dump()

    @tool
    def remove_branch_protection(self, repo_id: str, branch_name: str) -> dict:
        """Deletes all protection rules from a branch.

        Args:
            repo_id: ID of the repository.
            branch_name: Branch name.

        Returns:
            Dictionary confirming removal.
        """
        self._get_repo(repo_id)
        branch = self._get_branch(repo_id, branch_name)

        key = _repo_branch_prot_key(repo_id, branch_name)
        if key in self.config.branch_protections:
            del self.config.branch_protections[key]

        branch.is_protected = False

        return {"removed": True, "repo_id": repo_id, "branch": branch_name}

    # ── Tool: Issue Management ───────────────────────────────────

    @tool
    def create_issue(self, repo_id: str, title: str, body: str = "",
                     milestone_id: Optional[str] = None) -> dict:
        """Creates an issue in a repository.

        Args:
            repo_id: ID of the repository.
            title: Issue title.
            body: Issue body.
            milestone_id: ID of milestone to assign.

        Returns:
            Dictionary with the created issue.
        """
        self._check_repo_archived(repo_id)
        repo = self._get_repo(repo_id)

        if milestone_id is not None:
            ms = self._get_milestone(milestone_id)
            if ms.repo_id != repo_id:
                raise ValueError(f"Milestone {milestone_id} does not belong to repo {repo_id}")
            if ms.state == "closed":
                raise ValueError(f"Cannot assign issue to a closed milestone")

        issue_number = self.config.next_issue_number_per_repo.get(repo_id, 1)
        self.config.next_issue_number_per_repo[repo_id] = issue_number + 1

        now = _now(self.config)
        creator_id = repo.owner_id  # Simplified

        issue = Issue(
            issue_number=issue_number,
            repo_id=repo_id,
            title=title,
            body=body,
            state="open",
            creator_id=creator_id,
            milestone_id=milestone_id,
            created_at=now,
        )
        key = _repo_issue_key(repo_id, issue_number)
        self.config.issues[key] = issue

        # Update milestone counts
        if milestone_id:
            ms = self._get_milestone(milestone_id)
            ms.open_issues += 1

        repo.open_issues_count += 1
        repo.updated_at = now

        return issue.model_dump()

    # ── Tool: Milestone Management ───────────────────────────────

    @tool
    def create_milestone(self, repo_id: str, title: str, description: str = "",
                         due_on: Optional[str] = None) -> dict:
        """Creates a new milestone in open state.

        Args:
            repo_id: ID of the repository.
            title: Milestone title.
            description: Description.
            due_on: Due date (ISO 8601).

        Returns:
            Dictionary with the created milestone.
        """
        self._check_repo_archived(repo_id)
        self._get_repo(repo_id)

        milestone_id = f"milestone_{self.config.next_milestone_number}"
        self.config.next_milestone_number += 1

        now = _now(self.config)
        ms = Milestone(
            milestone_id=milestone_id,
            repo_id=repo_id,
            title=title,
            description=description,
            due_on=due_on,
            state="open",
            open_issues=0,
            closed_issues=0,
            created_at=now,
        )
        self.config.milestones[milestone_id] = ms

        return ms.model_dump()

    @tool
    def update_milestone(self, milestone_id: str, state: Optional[str] = None) -> dict:
        """Updates a milestone.

        Args:
            milestone_id: ID of the milestone.
            state: New state (open/closed).

        Returns:
            Dictionary with the updated milestone.
        """
        ms = self._get_milestone(milestone_id)
        # Check if the milestone's repo is archived
        repo = self._get_repo(ms.repo_id)
        if repo.is_archived:
            raise ValueError(f"Cannot update milestone in archived repository {ms.repo_id}")

        if state is not None:
            if state == "closed" and ms.open_issues > 0:
                raise ValueError(f"Cannot close milestone with {ms.open_issues} open issues")
            ms.state = state

        return ms.model_dump()

    # ── Tool: Release Management ─────────────────────────────────

    @tool
    def create_release(self, repo_id: str, tag_name: str, target_commitish: str = "main",
                       name: str = "", body: str = "",
                       is_draft: bool = True, is_prerelease: bool = False) -> dict:
        """Creates a new release in draft state by default.

        Args:
            repo_id: ID of the repository.
            tag_name: Git tag name.
            target_commitish: Branch or commit SHA.
            name: Release title.
            body: Release notes.
            is_draft: Start as draft.
            is_prerelease: Mark as pre-release.

        Returns:
            Dictionary with the created release.
        """
        self._check_repo_archived(repo_id)
        repo = self._get_repo(repo_id)

        # Check tag uniqueness
        for r in self.config.releases.values():
            if r.repo_id == repo_id and r.tag_name == tag_name:
                raise ValueError(f"Tag '{tag_name}' already exists for repo {repo_id}")

        # Resolve target commitish
        if not repo.is_empty:
            resolved_sha = self._resolve_commitish(repo_id, target_commitish)
        else:
            resolved_sha = target_commitish

        release_id = f"release_{self.config.next_release_number}"
        self.config.next_release_number += 1

        now = _now(self.config)
        author_id = repo.owner_id  # Simplified

        release = Release(
            release_id=release_id,
            repo_id=repo_id,
            tag_name=tag_name,
            target_commitish=target_commitish,
            name=name or tag_name,
            body=body,
            is_draft=is_draft,
            is_prerelease=is_prerelease,
            author_id=author_id,
            created_at=now,
            published_at=None if is_draft else now,
        )
        self.config.releases[release_id] = release

        return release.model_dump()

    @tool
    def update_release(self, release_id: str, name: Optional[str] = None,
                       body: Optional[str] = None,
                       is_draft: Optional[bool] = None) -> dict:
        """Updates release fields.

        Args:
            release_id: ID of the release.
            name: New title.
            body: New release notes.
            is_draft: Publish by setting false.

        Returns:
            Dictionary with the updated release.
        """
        release = self.config.releases.get(release_id)
        if not release:
            raise ValueError(f"Release not found: {release_id}")

        self._check_repo_archived(release.repo_id)

        now = _now(self.config)

        if name is not None:
            release.name = name
        if body is not None:
            release.body = body
        if is_draft is not None:
            was_draft = release.is_draft
            release.is_draft = is_draft
            if was_draft and not is_draft:
                # Publishing: set published_at
                release.published_at = now

        return release.model_dump()

    @tool
    def get_release(self, release_id: str) -> dict:
        """Returns release details.

        Args:
            release_id: ID of the release.

        Returns:
            Dictionary with release details.
        """
        release = self.config.releases.get(release_id)
        if not release:
            raise ValueError(f"Release not found: {release_id}")
        return release.model_dump()

    @tool
    def list_releases(self, repo_id: str, include_drafts: bool = False) -> dict:
        """Lists releases in the repo, most recent first.

        Args:
            repo_id: ID of the repository.
            include_drafts: Include draft releases.

        Returns:
            Dictionary with a 'releases' list.
        """
        self._get_repo(repo_id)
        releases = []
        for r in self.config.releases.values():
            if r.repo_id == repo_id:
                if r.is_draft and not include_drafts:
                    continue
                releases.append(r.model_dump())

        releases.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return {"releases": releases}


TOOL_CLASS = RepoManager
