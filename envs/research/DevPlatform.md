# 1. Existing-Environment Analysis

**Domains covered (environments per domain):**

| Domain | Count | Environments |
|--------|-------|-------------|
| travel | 11 | ActivityBooking, CarRental, CarRentalLegacy, CorporateTravelBooking, FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, RailConnect, TrainBooking, TravelGuard |
| finance | 6 | PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement |
| resource | 5 | BucketManager, CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM |
| security | 1 | IAManager |
| ip | 1 | DnsManager |
| social_media | 1 | SocialConnect |
| film | 1 | CinemaPro |

**Domains with NO coverage:** academic, legal, health, business, **code**, energy, environment, agriculture, gaming

**Observations:**
- **Travel is heavily saturated** (11 environments) covering flights, hotels, car rentals, rail, insurance, and activities.
- **Finance is well-covered** (6 environments) focused on Stripe-like payment processing and subscription billing.
- **Resource (AWS cloud) is well-covered** (5 environments) for S3, CloudFront, EC2, CloudInfrastructure.
- The **code** domain (software development platforms, version control, CI/CD) has **zero coverage** despite being a universally recognized domain with a complex, well-documented API (GitHub).
- The **business** domain (CRM, ERP), **legal** (contracts, e-signatures), **health** (EHR, practice management), **gaming**, **academic** (LMS), **energy**, **environment**, and **agriculture** are all unexplored.

# 2. Proposed Research Directions

## Candidate Directions

### A. DevPlatform (code domain)
A GitHub-like software development platform. Users manage repositories, issues, pull requests, branches, workflows (CI/CD), releases, and code reviews. The GitHub REST API v3 is one of the most thoroughly documented APIs in existence, offering enormous depth.

### B. HealthPlatform (health domain)
A healthcare practice management / EHR system modeled on FHIR. Patients, practitioners, appointments, encounters, medications, labs, claims billing. Rich regulatory constraints (HIPAA), insurance verification, prior authorization workflows.

### C. BusinessCRM (business domain)
A Salesforce-inspired CRM. Accounts, contacts, leads, opportunities, campaigns, quotes, forecasting. Complex pipeline stage management, territory assignments, approval workflows, and quota tracking.

## Committed Direction: **DevPlatform** (code domain)

**Why:**
1. **Completely uncovered domain** — zero environments in the "code" category.
2. **Universally understood** — every engineer immediately grasps repositories, pull requests, issues, and CI/CD.
3. **Extraordinary API depth** — GitHub's REST API has 30+ top-level resource categories (repos, issues, pulls, actions, checks, projects, releases, etc.) with complex state machines, cross-entity dependencies, and strict validation rules.
4. **Natural complexity** — pull requests depend on branches, branches depend on repositories, CI checks depend on pushes, reviews depend on pull requests, status checks block merges — a rich web of interdependent resources.
5. **Realistic multi-step tasks** — setting up branch protection requires creating rules, requiring status checks, configuring review requirements. Creating a release requires tagging a commit, writing release notes, attaching artifacts.
6. **Matches benchmark patterns** — state machines (Issue: open→closed; PR: open→merged/closed; WorkflowRun: queued→in_progress→completed), idempotency, quotas, time-based expiration, concurrency (ETags), and validation-heavy operations.

# 3. Overview

**DevPlatform** simulates the GitHub REST API v3 — a software development and collaboration platform. Its core resources form a natural hierarchy:

```
User → Repository → Branch → Commit
                 → Issue → Comment
                 → PullRequest → Review → ReviewComment
                 → Workflow → WorkflowRun → Job → Step
                 → Release → ReleaseAsset
                 → Label, Milestone, Project (cross-cutting)
```

**Core resources and their relationships:**

- **User** — platform identity; owns repos, creates issues/PRs, reviews code.
- **Repository** — the central container; holds code, issues, pull requests, workflows, releases.
- **Branch** — a named pointer to a commit; the "head" and "base" of every pull request.
- **Issue** — a tracked task/bug; has state (open/closed), labels, milestone, assignees.
- **PullRequest** — a proposed code change; has state (open/closed/merged), links head+base branches, requires reviews and passing status checks.
- **PullRequestReview** — code review on a PR; states (APPROVED/CHANGES_REQUESTED/COMMENTED/DISMISSED/PENDING).
- **Workflow** — a CI/CD pipeline defined in YAML; triggered by events.
- **WorkflowRun** — a single execution of a workflow; contains jobs with `needs` dependencies.
- **CommitStatus** — a check/status on a commit; used by branch protection rules.
- **Label** — a tag for issues/PRs (name, color, description).
- **Milestone** — a collection of issues/PRs tracked toward a deadline.
- **Release** — a versioned software release attached to a git tag.
- **BranchProtection** — rules enforced on a branch (required reviews, status checks, etc.).

# 4. Research Findings

### API Structure (from GitHub REST API v3 docs)
- Base URL: `https://api.github.com`
- Primary auth: `Authorization: Bearer <token>` (OAuth or personal access tokens)
- Accept header: `application/vnd.github+json`
- Version header: `X-GitHub-Api-Version: 2022-11-28`
- Pagination: `page` and `per_page` (max 100) query params, or `Link` header for cursor-based
- Rate limits: 5,000 requests/hour for authenticated users (core)
- ETags for conditional requests; `If-None-Match` returns 304 Not Modified
- Idempotency: Some endpoints use client-generated IDs or `node_id` fields
- Timestamps: ISO 8601, UTC

### Pull Request Lifecycle
- **States:** `open` → `closed` (unmerged) or `merged` (merge_commit_sha set, merged_at timestamp)
- **Draft PRs:** draft: true prevents merging until marked "ready for review"
- **Mergeability:** `mergeable` field is boolean or null (null = not yet computed); auto-merge available
- **Merge methods:** merge commit, squash, rebase (configurable per repo)
- **Required conditions** (controlled by branch protection): approving reviews, passing status checks, up-to-date branch, conversation resolution, signed commits

### Review Lifecycle
- **States:** PENDING → COMMENTED, APPROVED, CHANGES_REQUESTED, DISMISSED
- A single PR can have multiple reviews; the overall `reviewDecision` is computed from latest review per reviewer
- `CHANGES_REQUESTED` blocks merge until dismissed or new approval

### Issue Lifecycle
- **States:** `open` → `closed`; `state_reason`: `completed`, `not_planned`, `reopened`, `duplicate`
- Issues are cross-referencable; can be linked to pull requests
- Cannot be re-opened once closed as `duplicate` or `not_planned`

### Workflow Run Lifecycle (GitHub Actions)
- **Status values:** `queued`, `in_progress`, `completed`, `waiting`, `requested`, `pending`
- **Conclusion values:** `success`, `failure`, `cancelled`, `neutral`, `skipped`, `timed_out`, `action_required`, `stale`
- Transition: queued → in_progress → completed (with conclusion)
- Jobs within a run use `needs` for dependencies; a job only starts after all `needs` jobs complete successfully
- Max 256 jobs per workflow; max 6 hours per job execution

### Branch Protection Rules
- Required reviewing: `required_approving_review_count` (1-6), `dismiss_stale_reviews`, `require_code_owner_reviews`
- Required status checks: `strict` (up-to-date), `contexts` (CI check names), `checks` (check IDs with app ID)
- Restrictions: push restrictions by user/team/app, enforce for admins
- Other: `required_linear_history`, `required_conversation_resolution`, `lock_branch`, `allow_force_pushes`, `allow_deletions`

### Repository Constraints (from GitHub API)
- Name: 1-100 chars, alphanumeric/hyphen/underscore/period, unique per owner
- Max 100 collaborators per repo
- Max 2000 issue/pull labels per repo
- Max 100 milestones per repo
- Max 10,000 open issues per repo
- Max 100 protected branches per repo
- Max 1000 workflow runs stored per repo
- Max 100 releases per repo (visible on first page; paginated beyond)

### Concurrency & Idempotency
- Repos: `node_id` for GraphQL operations; no built-in REST idempotency but POST idempotency can be achieved with unique values in body (e.g., unique branch name per creation)
- ETags for conditional GETs; `If-Match`/`If-None-Match` support on some endpoints

# 5. Entities

### Repository
- **Purpose:** Central container for code, issues, PRs, workflows, releases.
- Fields:
  - `id` (string, auto-generated, prefix "repo_")
  - `name` (string, 1-100 chars, alphanumeric/hyphen/underscore/period, unique per owner)
  - `owner` (string, FK to User)
  - `full_name` (string, computed: "{owner}/{name}")
  - `description` (string, max 500 chars, default "")
  - `private` (boolean, default false)
  - `default_branch` (string, default "main")
  - `visibility` (string, "public" or "private")
  - `fork` (boolean, whether this is a fork)
  - `allow_merge_commit` (boolean, default true)
  - `allow_squash_merge` (boolean, default true)
  - `allow_rebase_merge` (boolean, default true)
  - `delete_branch_on_merge` (boolean, default false)
  - `archived` (boolean, default false)
  - `disabled` (boolean, immutable system flag)
  - `has_issues` (boolean, default true)
  - `has_wiki` (boolean, default true)
  - `has_projects` (boolean, default true)
  - `open_issues_count` (integer, computed)
  - `forks_count` (integer, computed)
  - `created_at`, `updated_at`, `pushed_at` (ISO 8601 timestamps)
  - `topics` (list of strings, max 20)

### User
- **Purpose:** Platform identity; owns repositories, creates issues/PRs.
- Fields:
  - `id` (string, auto-generated, prefix "user_")
  - `login` (string, 1-39 chars, unique, alphanumeric/hyphen)
  - `type` (string, "User" or "Organization")
  - `site_admin` (boolean, default false)
  - `created_at` (ISO 8601)

### Branch
- **Purpose:** Named pointer to a commit; used as PR head/base.
- Fields:
  - `name` (string, unique per repo, e.g., "main", "feature/new-feature")
  - `repo_id` (string, FK to Repository)
  - `commit_sha` (string, 40-char SHA)
  - `protected` (boolean, computed from BranchProtection rules)
  - `created_at` (ISO 8601)

### Commit
- **Purpose:** A snapshot of changes; referenced by branches, PRs, and checks.
- Fields:
  - `sha` (string, 40-char hex SHA)
  - `repo_id` (string, FK to Repository)
  - `message` (string)
  - `author_name`, `author_email` (string)
  - `committer_name`, `committer_email` (string)
  - `created_at` (ISO 8601)

### Issue
- **Purpose:** Track a bug, feature request, or task.
- Fields:
  - `id` (string, auto-generated, prefix "issue_")
  - `repo_id` (string, FK to Repository)
  - `number` (integer, auto-increment per repo, starts at 1)
  - `title` (string, 1-4096 chars)
  - `body` (string, max 65536 chars, default "")
  - `state` (string, "open" or "closed")
  - `state_reason` (string, nullable; "completed", "not_planned", "reopened", "duplicate", null)
  - `author_id` (string, FK to User)
  - `assignee_ids` (list of strings, FK to User, max 10)
  - `label_ids` (list of strings, FK to Label)
  - `milestone_id` (string, FK to Milestone, nullable)
  - `locked` (boolean, default false)
  - `comments_count` (integer, computed)
  - `created_at`, `updated_at`, `closed_at` (ISO 8601, nullable)

### IssueComment
- **Purpose:** A comment on an issue or pull request.
- Fields:
  - `id` (string, auto-generated)
  - `issue_id` (string, FK to Issue)
  - `author_id` (string, FK to User)
  - `body` (string, max 65536 chars)
  - `created_at`, `updated_at` (ISO 8601)

### Label
- **Purpose:** Categorize issues and pull requests.
- Fields:
  - `id` (string, auto-generated)
  - `repo_id` (string, FK to Repository)
  - `name` (string, 1-100 chars, unique per repo)
  - `description` (string, max 100 chars, default "")
  - `color` (string, 6-char hex, e.g., "f29513")
  - `is_default` (boolean, default false)

### Milestone
- **Purpose:** Track a group of issues/PRs toward a release.
- Fields:
  - `id` (string, auto-generated)
  - `repo_id` (string, FK to Repository)
  - `number` (integer, auto-increment per repo)
  - `title` (string, 1-255 chars, unique per repo)
  - `description` (string, max 500 chars, default "")
  - `state` (string, "open" or "closed")
  - `due_on` (ISO 8601, nullable)
  - `open_issues`, `closed_issues` (integer, computed)
  - `created_at`, `updated_at`, `closed_at` (ISO 8601, nullable)

### PullRequest
- **Purpose:** Propose code changes from one branch to another.
- Fields:
  - `id` (string, auto-generated, prefix "pr_")
  - `repo_id` (string, FK to Repository)
  - `number` (integer, auto-increment per repo — same sequence as issues)
  - `title` (string, 1-4096 chars)
  - `body` (string, max 65536 chars, default "")
  - `state` (string, "open" or "closed")
  - `merged` (boolean, computed)
  - `merge_commit_sha` (string, nullable, 40-char SHA)
  - `draft` (boolean, default false)
  - `head_branch` (string, branch name)
  - `head_repo_id` (string, FK to Repository, may differ for cross-repo PRs)
  - `head_sha` (string, 40-char SHA)
  - `base_branch` (string, branch name)
  - `base_repo_id` (string, FK to Repository)
  - `author_id` (string, FK to User)
  - `assignee_ids` (list of strings, max 10)
  - `label_ids` (list of strings)
  - `milestone_id` (string, FK to Milestone, nullable)
  - `requested_reviewer_ids` (list of strings, FK to User)
  - `mergeable` (boolean or null; null = not yet computed)
  - `mergeable_state` (string: "unknown", "clean", "unstable", "dirty", "blocked", "behind")
  - `merged_by_id` (string, FK to User, nullable)
  - `merged_at` (ISO 8601, nullable)
  - `closed_at` (ISO 8601, nullable)
  - `created_at`, `updated_at` (ISO 8601)
  - `comments_count`, `review_comments_count`, `commits_count`, `additions`, `deletions`, `changed_files` (computed integers)

### PullRequestReview
- **Purpose:** A code review on a pull request.
- Fields:
  - `id` (string, auto-generated)
  - `pr_id` (string, FK to PullRequest)
  - `reviewer_id` (string, FK to User)
  - `state` (string: "APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED", "PENDING")
  - `body` (string, max 65536 chars, default "")
  - `commit_sha` (string, 40-char SHA reviewed)
  - `submitted_at` (ISO 8601, nullable if PENDING)

### Workflow
- **Purpose:** A CI/CD pipeline defined in YAML; triggered by events.
- Fields:
  - `id` (string, auto-generated)
  - `repo_id` (string, FK to Repository)
  - `name` (string, max 256 chars)
  - `path` (string, e.g., ".github/workflows/ci.yml")
  - `state` (string, "active", "disabled_manually", "disabled_inactivity")
  - `created_at`, `updated_at` (ISO 8601)

### WorkflowRun
- **Purpose:** A single execution instance of a workflow.
- Fields:
  - `id` (string, auto-generated)
  - `repo_id` (string, FK to Repository)
  - `workflow_id` (string, FK to Workflow)
  - `run_number` (integer, auto-increment per workflow)
  - `event` (string, e.g., "push", "pull_request", "workflow_dispatch")
  - `head_branch` (string)
  - `head_sha` (string)
  - `status` (string: "queued", "in_progress", "completed", "waiting", "requested", "pending")
  - `conclusion` (string, nullable: "success", "failure", "cancelled", "neutral", "skipped", "timed_out", "action_required", "stale")
  - `run_attempt` (integer, starts at 1, incremented on rerun)
  - `actor_id` (string, FK to User)
  - `triggering_actor_id` (string, FK to User)
  - `created_at`, `updated_at`, `run_started_at` (ISO 8601)

### WorkflowJob
- **Purpose:** A single job within a workflow run.
- Fields:
  - `id` (string, auto-generated)
  - `run_id` (string, FK to WorkflowRun)
  - `name` (string)
  - `status` (string: "queued", "in_progress", "completed")
  - `conclusion` (string, nullable: "success", "failure", "cancelled", "skipped")
  - `started_at`, `completed_at` (ISO 8601, nullable)
  - `step_count` (integer)
  - `needs` (list of strings — job IDs this job depends on)

### CommitStatus
- **Purpose:** A check/status on a commit; used by branch protection.
- Fields:
  - `id` (string, auto-generated)
  - `repo_id` (string, FK to Repository)
  - `sha` (string, 40-char SHA)
  - `state` (string: "pending", "success", "failure", "error")
  - `description` (string, max 140 chars, default "")
  - `context` (string, max 255 chars, e.g., "ci/circleci:build")
  - `target_url` (string, nullable)
  - `creator_id` (string, FK to User)
  - `created_at`, `updated_at` (ISO 8601)

### CheckRun
- **Purpose:** Rich check run with annotations and output (simplified in environment).
- Fields:
  - `id` (string, auto-generated)
  - `repo_id` (string, FK to Repository)
  - `head_sha` (string, 40-char SHA)
  - `status` (string: "queued", "in_progress", "completed")
  - `conclusion` (string, nullable: "success", "failure", "neutral", "cancelled", "skipped", "timed_out", "action_required")
  - `name` (string)
  - `output_title`, `output_summary` (string)
  - `started_at`, `completed_at` (ISO 8601, nullable)

### BranchProtection
- **Purpose:** Rules enforced on a branch (stored as a configuration object per branch).
- Fields:
  - `repo_id` (string, FK to Repository)
  - `branch` (string, branch name)
  - `required_status_checks` (dict: {strict: bool, contexts: [string], checks: [{context: string, app_id: string?}]})
  - `required_pull_request_reviews` (dict: {required_approving_review_count: int (1-6), dismiss_stale_reviews: bool, require_code_owner_reviews: bool})
  - `enforce_admins` (boolean)
  - `required_conversation_resolution` (boolean)
  - `required_linear_history` (boolean)
  - `allow_force_pushes` (boolean)
  - `allow_deletions` (boolean)
  - `lock_branch` (boolean)
  - `restrictions` (dict: {users: [string], teams: [string], apps: [string]})

### Release
- **Purpose:** Package a version of software with release notes and assets.
- Fields:
  - `id` (string, auto-generated)
  - `repo_id` (string, FK to Repository)
  - `tag_name` (string, e.g., "v1.0.0")
  - `target_commitish` (string, branch or SHA)
  - `name` (string, max 100 chars, default "")
  - `body` (string, max 50000 chars, markdown)
  - `draft` (boolean, default false)
  - `prerelease` (boolean, default false)
  - `created_at`, `published_at` (ISO 8601, nullable)

# 6. Tools

### Repository Tools

**create_repository(owner, name, description, private, auto_init, has_issues, has_wiki, has_projects)**
- Creates a new repo. Name must be unique per owner (case-insensitive). If `auto_init` is true, creates an initial commit on default_branch with a README. Returns Repository object.
- Errors: `RepositoryNameAlreadyExists`, `InvalidRepositoryName`, `RepositoryCreationFailed`

**get_repository(owner, repo)**
- Returns full Repository object. Errors: `RepositoryNotFound`

**update_repository(owner, repo, name, description, private, default_branch, ...)**
- Updates mutable fields. Renaming has constraints: new name must be unique per owner. Errors: `RepositoryNotFound`, `RepositoryNameAlreadyExists`

**delete_repository(owner, repo)**
- Deletes a repository. Fails if `archived` is true. Errors: `RepositoryNotFound`, `RepositoryArchivedCannotDelete`

**list_repositories(owner, type, sort, direction, per_page, page)**
- Lists repos for an owner (User or Organization). `type`: "all", "owner", "public", "private", "member". Returns paginated list.

**fork_repository(owner, repo, organization)**
- Creates a fork (copy) of a repo under the authenticated user or specified org. The fork records `fork`=true and has a `parent` reference. Errors: `ForkNotAllowed`, `RepositoryNotFound`

### Branch Tools

**list_branches(owner, repo, protected, per_page, page)**
- Lists branches in a repo, optionally filtered by protected status. Returns paginated list of Branch objects.

**get_branch(owner, repo, branch)**
- Returns Branch with commit SHA and protection status. Errors: `BranchNotFound`

**create_branch(owner, repo, branch_name, sha)**
- Creates a new branch at the given commit SHA. Errors: `BranchAlreadyExists`, `InvalidBranchName`, `ShaNotFound`

**delete_branch(owner, repo, branch)**
- Deletes a branch. Fails if branch is protected. Errors: `BranchNotFound`, `BranchProtected`

### Issue Tools

**list_issues(owner, repo, state, labels, sort, direction, milestone, assignee, per_page, page)**
- Lists issues for a repo. Returns paginated list. `state`: "open", "closed", "all". Errors: `RepositoryNotFound`

**create_issue(owner, repo, title, body, assignees, labels, milestone)**
- Creates a new issue with auto-incrementing number. Validates assignees exist in repo, labels exist in repo. Errors: `RepositoryNotFound`, `LabelNotFound`, `MilestoneNotFound`, `AssigneeNotFound`, `IssueCreationFailed`

**get_issue(owner, repo, issue_number)**
- Returns Issue with all fields. Errors: `IssueNotFound`

**update_issue(owner, repo, issue_number, title, body, state, state_reason, assignees, labels, milestone)**
- Updates issue fields. Transition rules: closed issues with `state_reason` "not_planned" or "duplicate" cannot be reopened. Errors: `IssueNotFound`, `InvalidStateTransition`

**add_issue_assignees(owner, repo, issue_number, assignees)**
- Adds assignees (max 10 total). Errors: `IssueNotFound`, `AssigneeNotCollaborator`

**remove_issue_assignees(owner, repo, issue_number, assignees)**
- Removes assignees. Errors: `IssueNotFound`

**lock_issue(owner, repo, issue_number, lock_reason)**
- Locks conversation. `lock_reason`: "off-topic", "too heated", "resolved", "spam". Errors: `IssueAlreadyLocked`, `IssueNotFound`

**unlock_issue(owner, repo, issue_number)**
- Unlocks conversation. Errors: `IssueNotLocked`, `IssueNotFound`

### Issue Comment Tools

**list_issue_comments(owner, repo, issue_number, per_page, page)**
- Lists comments on an issue/PR. Errors: `IssueNotFound`

**create_issue_comment(owner, repo, issue_number, body)**
- Adds a comment. Errors: `IssueNotFound`, `IssueLocked`

**update_issue_comment(owner, repo, comment_id, body)**
- Updates comment body. Errors: `CommentNotFound`

**delete_issue_comment(owner, repo, comment_id)**
- Deletes a comment. Errors: `CommentNotFound`

### Label Tools

**list_labels(owner, repo, per_page, page)**
- Lists all labels in a repo.

**create_label(owner, repo, name, description, color)**
- Creates a label. Name must be unique per repo. Color must be 6-char hex. Errors: `LabelAlreadyExists`, `InvalidLabelColor`

**update_label(owner, repo, name, new_name, description, color)**
- Updates label fields. Errors: `LabelNotFound`, `LabelAlreadyExists`

**delete_label(owner, repo, name)**
- Deletes a label. Errors: `LabelNotFound`

### Milestone Tools

**list_milestones(owner, repo, state, sort, direction, per_page, page)**
- Lists milestones. `state`: "open", "closed", "all".

**create_milestone(owner, repo, title, description, due_on)**
- Creates a milestone. Title must be unique per repo. Errors: `MilestoneAlreadyExists`

**get_milestone(owner, repo, milestone_number)**
- Returns Milestone with computed open_issues/closed_issues counts. Errors: `MilestoneNotFound`

**update_milestone(owner, repo, milestone_number, title, description, state, due_on)**
- Updates milestone. When closing, auto-closes all associated open issues? (No — model says only changes milestone state). Errors: `MilestoneNotFound`

**delete_milestone(owner, repo, milestone_number)**
- Deletes milestone. All issues/PRs referencing it lose the milestone association. Errors: `MilestoneNotFound`

### Pull Request Tools

**list_pull_requests(owner, repo, state, head, base, sort, direction, per_page, page)**
- Lists PRs. `state`: "open", "closed", "all". Returns paginated list.

**create_pull_request(owner, repo, title, head, base, body, draft, maintainer_can_modify)**
- Creates a PR from head branch to base branch. Validates branches exist, head has commits ahead of base, no open PR already exists for same head→base. Sets mergeable to null initially. Errors: `BranchNotFound`, `PullRequestAlreadyExists`, `InvalidHeadBranch`, `NoCommitsBetweenBranches`

**get_pull_request(owner, repo, pull_number)**
- Returns full PR with mergeable, mergeable_state computed. Errors: `PullRequestNotFound`

**update_pull_request(owner, repo, pull_number, title, body, state, base, milestone, labels, assignees)**
- Updates PR fields. If `state`="closed" → closes without merging. Errors: `PullRequestNotFound`, `InvalidStateTransition`

**merge_pull_request(owner, repo, pull_number, commit_title, commit_message, merge_method)**
- Merges an open PR. Validates: branch protection rules (required reviews met, status checks passing, conversation resolved, up-to-date). `merge_method`: "merge", "squash", "rebase". On success, creates merge commit, sets merged=true, closes PR. If `delete_branch_on_merge` is true, auto-deletes the head branch. Errors: `PullRequestNotMergeable`, `MergeRequirementsNotMet`, `MergeConflict`, `PullRequestClosed`

**update_pull_request_branch(owner, repo, pull_number, expected_head_sha)**
- Updates the PR's head branch by merging base into head (rebase). Errors: `PullRequestNotMergeable`, `HeadBranchMismatch`

**request_pull_request_reviewers(owner, repo, pull_number, reviewers, team_reviewers)**
- Requests reviews from specific users/teams. Max 10 reviewers. Errors: `PullRequestNotFound`, `ReviewerNotCollaborator`

**remove_pull_request_requested_reviewers(owner, repo, pull_number, reviewers, team_reviewers)**
- Removes requested reviewers. Errors: `PullRequestNotFound`

**list_pull_request_reviews(owner, repo, pull_number, per_page, page)**
- Lists all reviews on a PR. Errors: `PullRequestNotFound`

**create_pull_request_review(owner, repo, pull_number, body, event, commit_sha)**
- Submits a review. `event`: "APPROVE", "REQUEST_CHANGES", "COMMENT". If PR is a draft, event must be "COMMENT" (cannot approve or request changes on draft). Errors: `PullRequestNotFound`, `DraftReviewNotAllowed`, `ReviewSubmissionFailed`

**dismiss_pull_request_review(owner, repo, pull_number, review_id, message)**
- Dismisses a review. Only reviews with CHANGES_REQUESTED or APPROVED can be dismissed. Errors: `ReviewNotFound`, `ReviewNotDismissible`

**list_pull_request_commits(owner, repo, pull_number, per_page, page)**
- Lists commits on the PR's head branch (computed from comparison with base). Errors: `PullRequestNotFound`

**list_pull_request_files(owner, repo, pull_number, per_page, page)**
- Lists changed files in the PR with stats (additions, deletions, changes). Errors: `PullRequestNotFound`

### Commit Status Tools

**list_commit_statuses(owner, repo, sha, per_page, page)**
- Lists statuses for a commit. Returns combined status as well. Errors: `CommitNotFound`

**create_commit_status(owner, repo, sha, state, target_url, description, context)**
- Creates/updates a status for a commit. The combined status is computed: "failure" if any failure, "pending" if any pending, "success" if all success. Errors: `CommitNotFound`

**get_combined_status(owner, repo, sha)**
- Returns the combined status for a commit. Errors: `CommitNotFound`

### Workflow Tools

**list_workflows(owner, repo, per_page, page)**
- Lists all workflows in a repo.

**get_workflow(owner, repo, workflow_id)**
- Returns a workflow. Errors: `WorkflowNotFound`

**list_workflow_runs(owner, repo, workflow_id, actor, branch, event, status, per_page, page)**
- Lists workflow runs, optionally filtered. Errors: `WorkflowNotFound`

**get_workflow_run(owner, repo, run_id)**
- Returns a workflow run. Errors: `WorkflowRunNotFound`

**cancel_workflow_run(owner, repo, run_id)**
- Cancels an in-progress run. Only queued/in_progress runs can be cancelled. Errors: `WorkflowRunNotCancellable`

**rerun_workflow(owner, repo, run_id)**
- Re-runs a completed workflow run (failed or success). Increments run_attempt. Creates a new run_id. Errors: `WorkflowRunNotRerunnable`

**list_workflow_jobs(owner, repo, run_id, per_page, page)**
- Lists jobs in a workflow run. Errors: `WorkflowRunNotFound`

**get_workflow_job(owner, repo, job_id)**
- Returns a job with its steps. Errors: `JobNotFound`

### Branch Protection Tools

**get_branch_protection(owner, repo, branch)**
- Returns the BranchProtection object for the given branch. Errors: `BranchNotFound`, `BranchNotProtected`

**update_branch_protection(owner, repo, branch, required_status_checks, required_pull_request_reviews, enforce_admins, restrictions, required_conversation_resolution, required_linear_history, allow_force_pushes, allow_deletions, lock_branch)**
- Creates or replaces branch protection rules. Validates: if required_status_checks is provided, `contexts` items must correspond to existing commit status contexts or check run names. If `required_pull_request_reviews` is provided, `required_approving_review_count` must be 1-6. `restrictions` users/teams must be collaborators. Errors: `BranchNotFound`, `InvalidProtectionRule`, `UserNotCollaborator`, `TeamNotCollaborator`

**remove_branch_protection(owner, repo, branch)**
- Removes all protection rules from a branch. Errors: `BranchNotFound`, `BranchNotProtected`

**get_admin_branch_protection(owner, repo, branch)**
- Returns whether admins are enforced. Errors: `BranchNotFound`, `BranchNotProtected`

### Release Tools

**list_releases(owner, repo, per_page, page)**
- Lists releases. Draft releases are only visible to repo collaborators. Returns paginated.

**get_release(owner, repo, release_id)**
- Returns a release. Errors: `ReleaseNotFound`

**create_release(owner, repo, tag_name, target_commitish, name, body, draft, prerelease)**
- Creates a release for a tag. If tag doesn't exist, creates it. Errors: `TagAlreadyExistsWithDifferentTarget`, `ReleaseCreationFailed`

**update_release(owner, repo, release_id, tag_name, target_commitish, name, body, draft, prerelease)**
- Updates release fields. Errors: `ReleaseNotFound`

**delete_release(owner, repo, release_id)**
- Deletes a release (does not delete the tag). Errors: `ReleaseNotFound`

# 7. Complexity Design

## Resource Lifecycles & State Machines

**Issue state machine:**
```
open → closed (state_reason = "completed" | "not_planned" | "duplicate" | null)
closed (completed/reopened) → open (reopened)
closed (not_planned) → [TERMINAL — cannot reopen]
closed (duplicate) → [TERMINAL — cannot reopen]
```

**Pull Request state machine:**
```
draft:true (open) → draft:false (open) [mark ready for review]
open → merged (irreversible) [merge action]
open → closed (unmerged)
merged → [TERMINAL]
closed (unmerged) → [TERMINAL — cannot reopen]
```

**WorkflowRun state machine:**
```
queued → in_progress → completed(success|failure|cancelled|skipped|timed_out|action_required|neutral)
queued → cancelled
in_progress → cancelled
completed(failure) → queued [rerun]
completed(success) → queued [rerun]
```

**WorkflowJob state machine:**
```
queued → in_progress → completed(success|failure|cancelled|skipped)
queued → skipped (when a `needs` dependency fails or is skipped)
```

**Review state machine (per review):**
```
PENDING → APPROVED
PENDING → CHANGES_REQUESTED
PENDING → COMMENTED
APPROVED → DISMISSED
CHANGES_REQUESTED → DISMISSED
```

**Milestone state machine:**
```
open → closed
closed → open (reopenable)
```

## Rules

1. **Merge Gate Rule**: A pull request targeting a protected branch can only be merged when ALL of these conditions are met: (a) branch protection `required_pull_request_reviews` is satisfied (enough approving reviews, no outstanding change requests, stale reviews dismissed if configured), (b) all `required_status_checks` (contexts/checks in the protection rule) report success on the PR's head SHA, (c) if `strict` is true, the head branch must be up to date with the base branch, (d) if `required_conversation_resolution` is true, all PR conversations must be resolved. If any condition fails, `merge_pull_request` returns `MergeRequirementsNotMet`.

2. **Draft PR Rule**: A pull request with `draft: true` cannot be merged nor can it receive approving reviews. Any attempt to create a review with event "APPROVE" or "REQUEST_CHANGES" on a draft PR returns `DraftReviewNotAllowed`. The PR must first be marked ready for review (update PR with `draft: false`).

3. **Closed PR Reopen Rule**: A pull request that has been closed (state=closed) — whether merged or not — cannot be reopened. This is different from issues. Any update PR request attempting to set state back to "open" on a closed PR returns `InvalidStateTransition`.

4. **Issue Reopen Rule**: An issue closed with `state_reason` set to `"not_planned"` or `"duplicate"` cannot be reopened. This models GitHub's intentional UX to prevent issue churn.

5. **Non-Admin PR Merge Block**: When `enforce_admins` is true in branch protection, even repository admins (or the repo owner) cannot bypass the required reviews, status checks, and other protections. The `merge_pull_request` endpoint checks enforce_admins and applies the same rules to all users.

6. **Delete Branch on Merge Rule**: If the repository has `delete_branch_on_merge` set to true, merging a pull request automatically deletes the head branch (unless it is the repo's default branch or is protected).

7. **Workflow Job Dependency Rule**: A workflow job with a `needs` list only starts after ALL jobs in its `needs` list have completed successfully. If any needed job fails or is skipped, the dependent job is also skipped (status=skipped, conclusion=skipped).

8. **Self-Review Prevention Rule**: A user cannot approve their own pull request. Any attempt to create a review with event "APPROVE" on a PR where `author_id` equals `reviewer_id` returns `SelfReviewNotAllowed`. A user can COMMENT on their own PR.

9. **Stale Review Rule**: When branch protection has `dismiss_stale_reviews=true`, pushing new commits to the head branch of an open pull request automatically dismisses all existing APPROVED reviews on that PR (they become DISMISSED with reason "stale review"). Users must re-review.

10. **Release from Default Branch Rule**: A release's `target_commitish` must reference a valid branch or commit SHA in the repository. If omitted, it defaults to the repository's `default_branch`. If the specified branch no longer exists at publish time, the release is created but `published_at` is set to null (effectively a draft).

## Dependencies

1. **Branch Protection → Commit Status Dependency**: When creating/updating branch protection with `required_status_checks.contexts`, each context string must already exist as a committed status context on at least one commit in that repository, or must match the name of an existing workflow/check in the repo. Otherwise, `InvalidProtectionRule` is returned.

2. **Pull Request → Branch Existence Dependency**: Creating a pull request validates that both `head` and `base` branches exist in the repository (or in the fork for cross-repo PRs). If the head branch has been deleted before the PR is merged, the PR is still open but `mergeable` becomes false and `mergeable_state` becomes "dirty".

3. **Issue/PR → Milestone Dependency**: Assigning a milestone to an issue or PR validates that the milestone belongs to the same repository. If the milestone is later deleted, all issues/PRs referencing it have their `milestone_id` cleared automatically.

4. **Delete Repository → Child Resources Dependency**: Deleting a repository is only possible after all open issues are closed, all pull requests are closed/merged, and the repo is not archived. The operation cascades to delete all associated resources (branches, labels, milestones, workflows, releases, commit statuses, etc.).

5. **Delete Branch → Open PRs Dependency**: A protected branch cannot be deleted if there are open pull requests targeting it. Non-protected branches can be deleted regardless, but any open PRs referencing the deleted branch as head will have `mergeable_state` set to "dirty".

6. **Branch Protection → Review Dismissal Dependency**: A review can only be dismissed by a user with admin permissions on the repository or by the review author. Additionally, if `enforce_admins` is true, even admins cannot dismiss reviews from users who are also admins (unless the dismissing user is themselves).

7. **Workflow → WorkflowFile Dependency**: A workflow can only be created via a commit to `.github/workflows/` in the repository's default branch. Workflows without a valid YAML file are disabled. The environment simulates this by requiring a workflow to be "enabled" with a valid state.

## Constraints

1. **Repository Name Uniqueness**: Repository names are case-insensitive and must be unique per owner (user or organization). Attempting to create a repo named "MyRepo" when "myrepo" exists returns `RepositoryNameAlreadyExists`.

2. **Branch Name Constraints**: Branch names cannot contain spaces, cannot end with ".lock", cannot contain "..", cannot contain "@{", cannot contain "\\", and cannot be empty. Max length 255 bytes.

3. **Issue Title Length**: 1-4096 characters. Body max 65536 characters. One user cannot create more than 10,000 issues per repository (simulated limit).

4. **Label Constraints**: Max 2000 labels per repository. Label name max 100 chars, unique per repo. Color must be a valid 6-character hex code (e.g., "f29513").

5. **Milestone Constraints**: Max 100 milestones per repository. Milestone title max 255 chars, unique per repo. `due_on` must be a future date if set.

6. **Pull Request Reviews**: Max 10 requested reviewers per PR. A single user can only have one non-dismissed review per PR (creating a new review replaces the old one). Max 100 review comments per review.

7. **Commit Status Constraints**: `context` max 255 chars, unique per commit (second creation with same context updates existing). Max 1000 statuses per commit SHA. Combined status is computed as: "error" > "failure" > "pending" > "success".

8. **Release Constraints**: Max 1000 releases per repository. Tag names must be unique across the repo. Release body max 50000 characters.

9. **Workflow Limits**: Max 256 jobs per workflow. Max 1000 workflow runs stored per workflow. Job timeout max 360 minutes (6 hours). A workflow `name` max 256 chars.

10. **Rate Limiting (simulated)**: The environment enforces a per-operation rate limit: max 100 list operations per minute and max 50 mutation operations per minute per simulated user. Exceeding returns `RateLimitExceeded`.

11. **Idempotency via Node ID**: Some mutation endpoints (create_issue, create_pull_request) accept an optional `node_id` field. If the same `node_id` is used within 24 hours on a successful creation, the existing resource is returned instead of creating a duplicate. This simulates GitHub's GraphQL node ID idempotency.

12. **Pagination Limits**: All list operations default to 30 items per page, max 100. The `page` parameter is 1-indexed. Responses include `has_next` boolean for client-side pagination.

# 8. Reference Data

### Default Labels (pre-seeded per repository)
| Name | Color | Description |
|------|-------|-------------|
| bug | d73a4a | Something isn't working |
| documentation | 0075ca | Improvements or additions to documentation |
| duplicate | cfd3d7 | This issue or pull request already exists |
| enhancement | a2eeef | New feature or request |
| good first issue | 7057ff | Good for newcomers |
| help wanted | 008672 | Extra attention is needed |
| invalid | e4e669 | This doesn't seem right |
| question | d876e3 | Further information is requested |
| wontfix | ffffff | This will not be worked on |

### Common Issue Labels (additional, optionally pre-seeded)
| Name | Color | Description |
|------|-------|-------------|
| priority:critical | b60205 | Must fix immediately |
| priority:high | d93f0b | Should be fixed soon |
| priority:low | bfe5bf | Nice to have |
| type:bug | e99695 | Confirmed bug |
| type:feature | c2e0c6 | Feature request |
| status:blocked | f9d0c4 | Blocked by something else |
| status:in-progress | fbca04 | Currently being worked on |
| sprint:current | bfd4f2 | Part of the current sprint |
| sprint:next | d4c5f9 | Planned for next sprint |
| area:backend | 1d76db | Backend code |
| area:frontend | 0e8a16 | Frontend code |
| area:testing | 5319e7 | Testing related |
| area:devops | 5319e6 | Devops/infrastructure |
| security | fef2c0 | Security-related issue |

### Repository Topics (seed data)
api, cli, ci/cd, data-science, database, devops, documentation, frontend, game-development, golang, javascript, kubernetes, machine-learning, mobile, monitoring, nodejs, python, react, security, testing, typescript, vue, web-app, workflow

### Workflow Template Names
"CI", "Deploy", "Lint", "Test", "Build", "Release", "Security Scan", "Code Quality", "Documentation", "Staging Deploy", "Production Deploy", "Dependency Check", "Integration Tests", "Unit Tests", "E2E Tests"

### Merge Methods
"merge" (default), "squash", "rebase"

### Lock Reasons
"off-topic", "too heated", "resolved", "spam"

### Issue State Reasons
"completed", "not_planned", "reopened", "duplicate", null

# 9. Sources

1. **GitHub REST API documentation (docs.github.com/en/rest)** — Primary source for all resource definitions, endpoints, parameters, and response schemas. Used for every entity and tool specification.
2. **GitHub REST API endpoints for pull requests (docs.github.com/rest/pulls/pulls)** — Detailed PR lifecycle, fields (mergeable, mergeable_state, draft), merge requirements, review states, and cross-repo PR rules.
3. **GitHub REST API endpoints for issues (docs.github.com/rest/issues/issues)** — Issue lifecycle states, state_reason transitions, labels, milestones, and assignees.
4. **About protected branches (docs.github.com/repositories/configuring-branches-and-merges)** — All branch protection settings: required reviews, status checks, enforce_admins, conversation resolution, linear history, restrictions.
5. **REST API endpoints for workflow runs (docs.github.com/rest/actions/workflow-runs)** — WorkflowRun lifecycle (queued→in_progress→completed), statuses, conclusions, rerun semantics, job dependencies.
6. **REST API endpoints for check runs (docs.github.com/rest/checks/runs)** — CheckRun status states, conclusions, annotations, the status→conclusion transition rules.
7. **REST API endpoints for branches and branch protection (docs.github.com/rest/branches/branch-protection)** — Branch protection CRUD, required_status_checks (contexts vs. checks), restrictions, and admin enforcement.
8. **PyGitHub library documentation (pygithub.readthedocs.io)** — Confirmed field names and relationships for BranchProtection, RequiredStatusChecks, and their parameter structures.
9. **Terraform GitHub provider docs (registry.terraform.io/providers/integrations/github)** — Verified branch protection configuration fields and their constraints (required_approving_review_count range, strict mode semantics, dismissal settings).
10. **GitHub Community discussions (github.com/orgs/community)** — Clarified PR mergeability edge cases, auto-merge behavior, and draft PR review restrictions.
11. **GitHub API changes / developer changelog (developer.github.com/changes)** — Verified deprecations and API versioning information.