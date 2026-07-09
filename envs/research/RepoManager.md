# RepoManager — A GitHub-Style Code Repository Management Environment

## 1. Existing-Environment Analysis

### Domains with heavy coverage

| Domain | Environments | Coverage |
|--------|-------------|----------|
| **Travel** | FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, CarRental, CarRentalLegacy, RailConnect, TrainBooking, CorporateTravelBooking, TravelGuard, ActivityBooking | **Extremely dense** — 11 environments covering flights, hotels, car rental, rail, corporate travel, insurance, and activities |
| **Finance** | PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement | **Heavily saturated** — 6 environments on Stripe-style processing and billing |
| **Resource** | BucketManager (S3), CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM | **Moderately covered** — object storage, CDN, EC2, VPC, volumes |
| **Security** | IAManager (IAM) | **Single environment** but extremely deep |
| **IP** | DnsManager (Route 53) | **Single environment** — DNS management |
| **Film** | CinemaPro | **Single environment** — theatre ticket booking |

### Domains with zero coverage

| Domain | Status |
|--------|--------|
| **Code** | **Empty** — no code repository management, CI/CD, package management |
| **Social Media** | **Empty** — no social platform APIs |
| **Legal** | **Empty** — no legal document/contract management |
| **Health** | **Empty** — no healthcare/medical APIs |
| **Energy** | **Empty** |
| **Environment** | **Empty** |
| **Agriculture** | **Empty** |
| **Gaming** | **Empty** (CinemaPro is film, not gaming) |
| **Business** | **Empty** — no CRM, ERP, HR, or project management |

### Gap identified
The **Code** domain has zero environments despite being one of the most API-rich domains available. A code repository management platform modeled on the **GitHub REST API** would fill an obvious gap and bring a fundamentally new interaction pattern — collaborative development workflows — that none of the existing environments explore.

---

## 2. Overview

**RepoManager** simulates the core GitHub REST API for collaborative software development. Users (Developers) own Repositories containing source code (simulated as commits and branches). The primary workflow revolves around **Pull Requests** — proposals to merge changes from one branch into another — which go through a structured lifecycle: opened, reviewed (with comments and approvals), and merged. Branch Protection Rules enforce quality gates (required reviews, status checks) that block merges until conditions are met. Issues track bugs and tasks, Milestones group them into releases, and Releases publish versioned artifacts.

### Core Resources & Relationships

```
Developer (owner)
   └── Repository (collection of code)
          ├── Branch (named pointer to a commit)
          │     └── Commit (simulated snapshot)
          ├── PullRequest (proposal to merge branch→base)
          │     ├── Review (approval/comment/request-changes)
          │     ├── ReviewComment (inline code feedback)
          │     └── StatusCheck (CI/test result)
          ├── Issue (bug/task tracker)
          │     ├── IssueComment
          │     └── Label (categorization)
          ├── Milestone (grouping for releases)
          ├── Release (versioned artifact)
          ├── BranchProtection (quality gates on a branch)
          │     ├── RequiredReviews (min approvals)
          │     └── RequiredStatusChecks (CI passes)
          └── Webhook (external event notifications)
```

---

## 3. Research Findings

### Source: GitHub REST API v3 Documentation

**Repository endpoints** (`/repos/{owner}/{repo}`):
- Repositories have owners (users or organizations), names (unique per owner), and visibility (public/private).
- Key fields: `name`, `description`, `private`, `default_branch`, `allow_merge_commit`, `allow_squash_merge`, `allow_rebase_merge`, `delete_branch_on_merge`, `archived`.
- CRUD operations exist, with constraints on naming (alphanumeric with hyphens/underscores, no `.git` suffix) and uniqueness.

**Branch endpoints** (`/repos/{owner}/{repo}/branches`):
- Branches are named pointers to commits. The `default_branch` is typically `main` or `master`.
- List branches, get a branch, and manage branch protection.
- Branch protection includes: `required_status_checks`, `enforce_admins`, `required_pull_request_reviews`, `restrictions` (who can push), `required_linear_history`, `allow_force_pushes`, `allow_deletions`, `block_creations`, `required_conversation_resolution`, `lock_branch`.

**Pull Request endpoints** (`/repos/{owner}/{repo}/pulls`):
- PRs are the core collaboration primitive. States: `open`, `closed` (with `merged` boolean).
- Creating a PR requires `title`, `head` (source branch), `base` (target branch), and optional `body`.
- Merge strategies: merge commit, squash, rebase. The `merge_method` parameter controls which.
- Merging a PR requires: no merge conflicts, required status checks passing, required reviews approved, branch up to date, and no open discussions.

**PR Review endpoints** (`/repos/{owner}/{repo}/pulls/{number}/reviews`):
- Reviews have states: `APPROVED`, `CHANGES_REQUESTED`, `COMMENTED`, `DISMISSED`, `PENDING`.
- A review includes a body comment and can include multiple review comments (inline code feedback).
- Dismissing a review requires a dismissal message.
- The `required_approving_review_count` in branch protection (1-6) controls how many APPROVED reviews are needed.

**Status Check endpoints** (`/repos/{owner}/{repo}/commits/{ref}/status`):
- Statuses have `state` (pending, success, failure, error), `description`, `context` (name), `target_url`.
- Combined status aggregates all contexts: if any context is failure/error, the combined state is failure.
- Required status checks in branch protection require specific context names to be in a "success" state before merging.

**Issue endpoints** (`/repos/{owner}/{repo}/issues`):
- Issues have state `open` or `closed`, with `title`, `body`, `assignees`, `labels`, `milestone`.
- Labels are repository-scoped with `name`, `description`, `color`.
- Milestones have `title`, `description`, `due_on`, `state` (open/closed), and track `open_issues`/`closed_issues` counts.

**Release endpoints** (`/repos/{owner}/{repo}/releases`):
- Releases have `tag_name`, `target_commitish`, `name`, `body`, `draft`, `prerelease`.
- Release lifecycle: create as draft → update → publish (set draft=false).

### Key Multi-Step Workflows from Real API

1. **Full PR lifecycle**: Create branch → open PR → request reviewers → reviewers submit reviews (with inline comments) → checks run → merge → delete branch
2. **Protected branch setup**: Create repo → enable branch protection → require reviews (count 1-6) → require status checks → enforce for admins → now PRs need approval
3. **Review dismissal workflow**: Review submitted as CHANGES_REQUESTED → author pushes new commits → reviewer re-reviews → APPROVED → stale reviews dismissed if policy requires
4. **Release workflow**: Create draft release → update with release notes → add artifacts (simulated) → publish → optionally edit after publication
5. **Issue triage**: Create issue → add labels → assign → add to milestone → comment → close (resolved) → reopen if needed

---

## 4. Entities

### Developer
The user of the platform. Owns repositories and performs all actions.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| developer_id | string (auto) | — | Unique identifier, prefix `dev_` |
| username | string | — | Unique handle, 1-39 chars, alphanumeric + hyphens |
| name | string | — | Display name, max 100 chars |
| email | string | — | Email address (used for git authorship) |
| bio | string | null | Short biography, max 160 chars |
| created_at | string (ISO 8601) | auto | Account creation timestamp |

### Repository
A code repository containing branches, issues, pull requests, and releases.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| repo_id | string (auto) | — | Unique identifier, prefix `repo_` |
| owner_id | string | — | FK to Developer who owns this repo |
| name | string | — | Repository name, unique per owner, 1-100 chars, alphanumeric/hyphen/underscore/dot |
| description | string | null | Short description, max 350 chars |
| is_private | boolean | false | Whether the repo is private |
| default_branch | string | "main" | Name of the default branch |
| allow_merge_commit | boolean | true | Whether merge commits are allowed |
| allow_squash_merge | boolean | true | Whether squash merging is allowed |
| allow_rebase_merge | boolean | true | Whether rebase merging is allowed |
| delete_branch_on_merge | boolean | false | Auto-delete head branch after merge |
| is_archived | boolean | false | Whether the repo is read-only |
| is_empty | boolean | true | Whether the repo has no commits yet |
| forks_count | integer | 0 | Count of forks (auto-tracked) |
| open_issues_count | integer | 0 | Count of open issues (auto-tracked) |
| open_pr_count | integer | 0 | Count of open PRs (auto-tracked) |
| created_at | string (ISO 8601) | auto | Creation timestamp |
| updated_at | string (ISO 8601) | auto | Last modification timestamp |

### Commit
A simulated snapshot of changes. Represents a single git commit.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| commit_sha | string (auto) | — | Full SHA hash, 40 hex chars |
| repo_id | string | — | FK to Repository |
| author_id | string | — | FK to Developer who authored |
| message | string | — | Commit message, max 1000 chars |
| branch | string | — | Branch name this commit is/was on |
| parent_sha | string | null | SHA of parent commit (null for first commit) |
| created_at | string (ISO 8601) | auto | Commit timestamp |

### Branch
A named pointer to a commit within a repository.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| branch_id | string (auto) | — | Unique identifier |
| repo_id | string | — | FK to Repository |
| name | string | — | Branch name, max 256 chars, cannot contain spaces or special chars like `..`, `@`, `\`, `?`, `*`, `[` |
| latest_commit_sha | string | — | SHA of the latest commit on this branch |
| is_default | boolean | false | Whether this is the default branch |
| is_protected | boolean | false | Whether branch protection is enabled |
| created_at | string (ISO 8601) | auto | Creation timestamp |

### PullRequest
A proposal to merge changes from a head branch into a base branch.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| pr_number | integer (auto) | — | Monotonically increasing per-repo PR number |
| repo_id | string | — | FK to Repository |
| title | string | — | PR title, max 256 chars |
| body | string | null | PR description in Markdown, max 65536 chars |
| head_branch | string | — | Source branch name |
| base_branch | string | — | Target branch name |
| state | string | "open" | `open` or `closed` |
| is_merged | boolean | false | Whether the PR was merged (vs. closed without merge) |
| merged_by_id | string | null | FK to Developer who merged |
| merge_commit_sha | string | null | Simulated merge commit SHA |
| merge_method | string | null | `merge`, `squash`, or `rebase` |
| creator_id | string | — | FK to Developer who opened the PR |
| assignee_ids | list[string] | [] | Assigned developers (max 10) |
| requested_reviewer_ids | list[string] | [] | Developers requested to review |
| label_ids | list[string] | [] | Labels attached to the PR |
| milestone_id | string | null | FK to Milestone |
| is_draft | boolean | false | Whether the PR is a draft (cannot be merged) |
| mergeable | string | "unknown" | `mergeable`, `conflicting`, `unknown`, or `not_mergeable` |
| created_at | string (ISO 8601) | auto | Creation timestamp |
| updated_at | string (ISO 8601) | auto | Last update timestamp |
| closed_at | string (ISO 8601) | null | When the PR was closed |
| merged_at | string (ISO 8601) | null | When the PR was merged |

### Review
A peer review of a pull request.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| review_id | string (auto) | — | Unique identifier |
| pr_number | integer | — | FK to PullRequest |
| reviewer_id | string | — | FK to Developer who wrote the review |
| state | string | — | `APPROVED`, `CHANGES_REQUESTED`, `COMMENTED`, `DISMISSED`, or `PENDING` |
| body | string | null | Summary comment, max 65536 chars |
| commit_sha | string | — | SHA of the commit this review was based on |
| submitted_at | string (ISO 8601) | auto | Submission timestamp |
| dismissed_at | string (ISO 8601) | null | If dismissed, when |

### ReviewComment
An inline comment on a specific section of a pull request's diff.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| comment_id | string (auto) | — | Unique identifier |
| review_id | string | null | FK to Review (null if standalone comment) |
| pr_number | integer | — | FK to PullRequest |
| author_id | string | — | FK to Developer |
| body | string | — | Comment text, max 65536 chars |
| path | string | — | File path this comment refers to |
| position | integer | — | Line number in the diff |
| created_at | string (ISO 8601) | auto | Creation timestamp |
| updated_at | string (ISO 8601) | auto | Last update timestamp |

### StatusCheck
A CI/test status associated with a commit.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| check_id | string (auto) | — | Unique identifier |
| commit_sha | string | — | The commit this check applies to |
| context | string | — | Name of the check (e.g., "continuous-integration/jenkins") |
| state | string | "pending" | `pending`, `success`, `failure`, or `error` |
| description | string | null | Human-readable description, max 140 chars |
| target_url | string | null | URL to CI build page |
| created_at | string (ISO 8601) | auto | Creation timestamp |
| updated_at | string (ISO 8601) | auto | Last update timestamp |

### BranchProtection
Quality-gate rules applied to a branch.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| protection_id | string (auto) | — | Unique identifier |
| repo_id | string | — | FK to Repository |
| branch_name | string | — | Branch name (can include `*` wildcards per-repo) |
| required_approving_review_count | integer | 0 | Number of APPROVED reviews needed (0-6) |
| dismiss_stale_reviews | boolean | false | New commits dismiss existing approvals |
| require_code_owner_reviews | boolean | false | Require review from CODEOWNERS |
| require_last_push_approval | boolean | false | The most recent push must be approved |
| required_status_check_contexts | list[string] | [] | Status check contexts that must pass |
| strict_status_checks | boolean | false | Branch must be up-to-date with base |
| enforce_for_admins | boolean | false | Whether protection applies to admins |
| restrictions_push_user_ids | list[string] | [] | Users/teams allowed to push (empty = no restriction) |
| allow_force_pushes | boolean | false | Whether force pushes are allowed |
| allow_deletions | boolean | false | Whether the branch can be deleted |
| block_creations | boolean | false | Whether new branches matching pattern can be created |
| required_linear_history | boolean | false | Require linear history (no merge commits) |
| lock_branch | boolean | false | Whether the branch is locked (no changes) |

### Issue
A bug report or feature request.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| issue_number | integer (auto) | — | Monotonically increasing per-repo issue number |
| repo_id | string | — | FK to Repository |
| title | string | — | Issue title, max 256 chars |
| body | string | null | Issue description, max 65536 chars |
| state | string | "open" | `open` or `closed` |
| creator_id | string | — | FK to Developer |
| assignee_ids | list[string] | [] | Assigned developers (max 10) |
| label_ids | list[string] | [] | Labels attached |
| milestone_id | string | null | FK to Milestone |
| is_locked | boolean | false | Whether discussion is locked |
| state_reason | string | null | `completed`, `not_planned`, `reopened`, or null |
| created_at | string (ISO 8601) | auto | Creation timestamp |
| closed_at | string (ISO 8601) | null | When issue was closed |

### IssueComment
A comment on an issue.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| comment_id | string (auto) | — | Unique identifier |
| issue_number | integer | — | FK to Issue |
| author_id | string | — | FK to Developer |
| body | string | — | Comment text, max 65536 chars |
| created_at | string (ISO 8601) | auto | Creation timestamp |

### Label
A categorization tag for issues and PRs.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| label_id | string (auto) | — | Unique identifier |
| repo_id | string | — | FK to Repository |
| name | string | — | Label name, unique per repo, max 50 chars |
| description | string | null | Description, max 100 chars |
| color | string | "ededed" | 6-character hex color (no #) |

### Milestone
A collection of issues and PRs grouped for a release.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| milestone_id | string (auto) | — | Unique identifier |
| repo_id | string | — | FK to Repository |
| title | string | — | Milestone title, max 100 chars |
| description | string | null | Description, max 1000 chars |
| due_on | string (ISO 8601) | null | Due date |
| state | string | "open" | `open` or `closed` |
| open_issues | integer (auto) | 0 | Count of open issues/PRs in this milestone |
| closed_issues | integer (auto) | 0 | Count of closed issues/PRs |
| created_at | string (ISO 8601) | auto | Creation timestamp |

### Release
A versioned software release with release notes.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| release_id | string (auto) | — | Unique identifier |
| repo_id | string | — | FK to Repository |
| tag_name | string | — | Git tag name (e.g., "v1.0.0"), max 100 chars |
| target_commitish | string | "main" | Branch or commit SHA this release targets |
| name | string | null | Release title, max 100 chars |
| body | string | null | Release notes, max 65536 chars |
| is_draft | boolean | true | Whether this is an unpublished draft |
| is_prerelease | boolean | false | Whether this is a pre-release |
| author_id | string | — | FK to Developer who created |
| created_at | string (ISO 8601) | auto | Creation timestamp |
| published_at | string (ISO 8601) | null | Publication timestamp |

### Webhook
A notification endpoint that receives events.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| webhook_id | string (auto) | — | Unique identifier |
| repo_id | string | — | FK to Repository |
| url | string | — | Target URL that receives event payloads |
| events | list[string] | [] | List of event types (e.g., ["push", "pull_request", "issues"]) |
| is_active | boolean | true | Whether the webhook is active |
| secret | string | null | Optional secret for HMAC verification |
| created_at | string (ISO 8601) | auto | Creation timestamp |

---

## 5. Tools

### 5.1 Repository Tools

#### create_repository
Creates a new repository owned by the authenticated developer.
- **Parameters**: `name` (required), `description`, `is_private` (default: false), `auto_init` (default: false — creates an initial commit on `main`), `gitignore_template`, `allow_merge_commit` (true), `allow_squash_merge` (true), `allow_rebase_merge` (true), `delete_branch_on_merge` (false)
- **Behavior**: Validates name uniqueness per owner, naming rules, and auto-creates the `main` branch with a welcome commit if `auto_init=true`. The first commit on a repo creates the `main` branch automatically.
- **Fails** if: name already exists under the owner (`RepositoryNameAlreadyExists`), name doesn't match pattern, owner has hit repo quota (100 per dev)

#### get_repository
Returns full repository details by owner and repo name.

#### update_repository
Updates mutable fields. Returns the updated repository.
- **Cannot change**: `repo_id`, `owner_id`, `created_at`
- **Fails** if: renaming to a name that already exists, archiving a repo with open PRs (archived repos reject all mutations)

#### delete_repository
Deletes the repository. Cannot be undone.
- **Fails** if: repo doesn't exist (`ResourceNotFound`)

#### list_repositories
Lists repositories owned by or visible to the caller, paginated.

### 5.2 Branch Tools

#### create_branch
Creates a new branch pointing to a specific commit SHA.
- **Parameters**: `repo_id`, `name`, `sha` (the commit SHA to branch from)
- **Behavior**: Creates a branch pointing to the given commit. The source commit must exist in the repo.
- **Fails** if: branch name already exists, source SHA doesn't exist, branch name is invalid (contains `..`, `@`, `\`, `?`, `*`, `[`, space)

#### list_branches
Lists all branches in a repository. Supports optional `protected` filter.

#### get_branch
Returns branch details with the latest commit SHA and protection status.

#### delete_branch
Deletes a branch.
- **Fails** if: branch is protected (`BranchProtected`), branch is the default branch, branch doesn't exist

### 5.3 Commit Tools

#### list_commits
Lists commits on a branch, most recent first, paginated. Returns commit SHA, author, message, and timestamp.

#### get_commit
Returns a single commit by SHA.

### 5.4 Pull Request Tools

#### create_pull_request
Opens a new pull request.
- **Parameters**: `repo_id`, `title` (required), `head_branch`, `base_branch` (default: repo's default_branch), `body`, `is_draft` (default: false), `assignee_ids`, `label_ids`, `milestone_id`
- **Behavior**: Validates both branches exist and are different. Computes `mergeable` status by checking for conflicts (simulated: conflicts happen if the same file was modified in both branches). Sets PR state to `open`.
- **Fails** if: head == base (`InvalidPullRequest`), PR already exists with same head→base (`PullRequestAlreadyExists`), branches don't exist, repo is archived, head branch is protected and not the default

#### get_pull_request
Returns full PR details by repo and PR number.

#### update_pull_request
Updates mutable PR fields (title, body, state, assignee_ids, label_ids, milestone_id).
- If state is changed to `closed` without `merge_method`, the PR is closed without merging.
- **Cannot be called**: if PR is already merged (use undo merge via admin tools), or if repo is archived

#### list_pull_requests
Lists PRs with filters: `state` (open/closed/all), `head_branch`, `base_branch`, `sort` (created/updated), `direction` (asc/desc).

#### merge_pull_request
Merges a pull request.
- **Parameters**: `repo_id`, `pr_number`, `merge_method` (default: "merge"; options: "merge", "squash", "rebase"), `commit_title`, `commit_message`
- **Checks performed in order:**
  1. PR must be open and not a draft
  2. PR must be `mergeable` (not `conflicting`)
  3. If base branch is protected:
     - Required approving reviews must be met (≥ `required_approving_review_count`)
     - If `dismiss_stale_reviews` is set and new commits exist since last review, approvals are stale
     - All required status check contexts must be in `success` state
     - If `strict_status_checks` is on, the head branch must include the latest base branch commits
     - `require_last_push_approval` — the most recent commit must have been reviewed
  4. If `required_linear_history` is set, merge commits are not allowed (squash/rebase only)
- **On success**: Creates a simulated merge commit, sets `is_merged=true`, `state=closed`, sets `merged_by_id`, records `merged_at`. If `delete_branch_on_merge` is true on the repo, deletes the head branch.
- **Fails** with specific messages depending on which check failed: `MergeConflict`, `ProtectedBranchViolation`, `ReviewRequired`, `StatusCheckFailure`, `LinearHistoryRequired`, `DraftPullRequest`, `StaleReview`

### 5.5 Review Tools

#### request_reviewers
Requests reviews from specific developers.
- **Parameters**: `repo_id`, `pr_number`, `reviewer_ids` (list of developer IDs)
- **Fails** if: a reviewer doesn't have access to the repo, PR is already closed/merged

#### remove_requested_reviewers
Removes review requests.

#### list_reviews
Lists all reviews on a PR in chronological order.

#### create_review
Submits a review on a pull request.
- **Parameters**: `repo_id`, `pr_number`, `state` (required: APPROVED, CHANGES_REQUESTED, COMMENTED), `body`, `comments` (optional list of inline ReviewComment objects with path, position, body)
- **Behavior**: The review is associated with the latest commit SHA on the PR's head branch. The reviewer is removed from `requested_reviewer_ids` after submitting.
- **Fails** if: PR is closed/merged, reviewer hasn't been requested or is the PR author (unless they have push access)

#### dismiss_review
Dismisses a review (admin action).
- **Parameters**: `repo_id`, `pr_number`, `review_id`, `message` (required dismissal reason)
- **Fails** if: review is already dismissed, caller is not authorized

#### list_review_comments
Lists inline comments on a PR, optionally filtered by review_id.

#### create_review_comment
Posts an inline comment on a pull request diff. Can be standalone or part of a review.
- **Fails** if: the commit/position referenced doesn't exist in the diff

### 5.6 Status Check Tools

#### create_commit_status
Sets a status check on a commit.
- **Parameters**: `repo_id`, `commit_sha`, `state` (pending/success/failure/error), `context`, `description`, `target_url`
- **Behavior**: If a status with the same `context` already exists on the same commit, it is updated (not duplicated).
- **Fails** if: commit doesn't exist in the repo

#### get_combined_status
Returns the combined status for a commit: the aggregate of all contexts. If any context is `failure` or `error`, the combined state is `failure`. If any is `pending`, combined is `pending`. Only if all are `success`, combined is `success`.

#### list_commit_statuses
Lists all statuses for a specific commit.

### 5.7 Branch Protection Tools

#### update_branch_protection
Enables or updates branch protection rules for a branch.
- **Parameters**: `repo_id`, `branch_name`, `required_approving_review_count`, `dismiss_stale_reviews`, `require_code_owner_reviews`, `require_last_push_approval`, `required_status_check_contexts`, `strict_status_checks`, `enforce_for_admins`, `restrictions_push_user_ids`, `allow_force_pushes`, `allow_deletions`, `block_creations`, `required_linear_history`, `lock_branch`
- **Behavior**: Creates a BranchProtection rule if none exists, replaces otherwise. When set, the branch's `is_protected` flag becomes `true`.
- **Fails** if: branch doesn't exist, context names reference non-existent status checks (but contexts are pre-validated only on merge attempt)

#### get_branch_protection
Returns the protection rules for a branch. Returns `null` (or empty) if no protection is configured.

#### remove_branch_protection
Deletes all protection rules from a branch, setting `is_protected=false`.

### 5.8 Issue Tools

#### create_issue
Creates an issue.
- **Parameters**: `repo_id`, `title`, `body`, `assignee_ids`, `label_ids`, `milestone_id`
- **Fails** if: repo doesn't exist or is archived, label_ids reference labels not in this repo, milestone is closed

#### get_issue
Returns issue details.

#### update_issue
Updates issue fields. Changing `state` to `closed` sets `closed_at` and optionally `state_reason`.

#### list_issues
Lists issues with filters for `state`, `labels`, `assignee`, `milestone`, `sort`, `direction`.

### 5.9 Label & Milestone Tools

#### create_label / update_label / delete_label / list_labels
CRUD for labels. Labels are unique per repo. Deleting a label removes it from all issues/PRs.

#### create_milestone / update_milestone / delete_milestone / list_milestones
CRUD for milestones. Closing a milestone automatically computes `closed_issues` count. Cannot delete a milestone that has open issues (must reassign first).

### 5.10 Release Tools

#### create_release
Creates a new release in draft state.
- **Parameters**: `repo_id`, `tag_name`, `target_commitish`, `name`, `body`, `is_draft`, `is_prerelease`
- **Fails** if: tag_name already exists in the repo, repo is archived

#### get_release
Returns release details.

#### update_release
Updates a release. Setting `is_draft=false` publishes it (sets `published_at`).

#### delete_release
Deletes a release. Does not delete the tag.

#### list_releases
Lists releases in the repo, most recent first.

### 5.11 Webhook Tools

#### create_webhook / update_webhook / delete_webhook / list_webhooks
CRUD for webhooks. Webhooks validate the URL format and require at least one event type.

### 5.12 Developer Tools

#### get_developer / update_developer / list_developers
Basic developer profile management. `list_developers` returns all developers in the system.

### 5.13 Meta Tools

#### compare_commits
Compares two commits/branches in the same repo, returning a diff summary (list of files changed with simulated status: added, modified, removed).

---

## 6. Complexity Design

### 6.1 Rules — Lifecycle Stages That Gate Operations

**R1 — Repository Lifecycle: Active → Archived → Deleted**
A repository starts **Active** (all tools available). Once a repo is archived (via `update_repository` with `is_archived=true`):
- All mutation tools are blocked — `create_issue`, `create_pull_request`, `create_branch`, `create_release`, `update_repository`, `delete_branch`, `update_branch_protection` — all fail with `RepositoryArchived`.
- Only read tools and `delete_repository` remain available.
- To delete, the repo must first be archived (if it was not, delete fails with `RepositoryNotArchived`).
- *Consequence for the agent*: To clean up an old repo, the agent must discover the archive step before deletion is allowed.

**R2 — Pull Request Lifecycle: Draft → Ready → Merged/Closed**
A PR created with `is_draft=true` starts in **Draft** state:
- `merge_pull_request` fails with `DraftPullRequest`.
- Reviewers see the PR as "change pending" — reviews can be submitted but approvals in draft state are ignored during merge checks.
- To transition a draft to ready, call `update_pull_request` with `is_draft=false`.
- Once **Merged** (successful `merge_pull_request`), the PR enters a terminal state: `state=closed`, `is_merged=true`. Further reviews, status checks, and merges all fail.
- *Consequence for the agent*: If the agent creates a draft PR, it must figure out why merge fails, notice the draft flag, and toggle it — a two-call discovery.

**R3 — Branch Protection State Machine**
A branch without protection is **Unprotected**. Once `update_branch_protection` is called, the branch enters **Protected** (`is_protected=true`):
- In Protected state, `merge_pull_request` enforces all configured gates (required reviews, status checks, linear history).
- `delete_branch` now fails with `BranchProtected` unless `allow_deletions=true` in the protection rule.
- Force pushes are blocked unless `allow_force_pushes=true`.
- The protection can be removed via `remove_branch_protection` (back to Unprotected), but if `enforce_for_admins=true`, the repo owner cannot bypass protections either.
- *Consequence for the agent*: Setting protection rules changes the behavior of later merge attempts. The agent must correlate a failed merge with the specific protection flag that caused the failure, then adjust.

**R4 — Milestone Closure**
A Milestone in **open** state accepts new issues and PRs assigned to it. Once closed (via `update_milestone` with `state=closed`):
- `create_issue`/`create_pull_request` that reference this milestone fail with `MilestoneClosed`.
- Existing issues/PRs remain associated but their milestone can be changed to another open milestone.
- To reopen, call `update_milestone` with `state=open`.
- *Consequence for the agent*: If trying to add an issue to a milestone that is closed, the agent must detect the failure and either reopen the milestone or pick a different one.

### 6.2 Dependencies — Call-Ordering Chains

**D1 — The Full PR Workflow Chain**
To successfully merge a pull request into a protected branch, the agent must execute the following steps **in order**:
1. Create a branch from the default branch.
2. Open a PR from the feature branch to the protected base.
3. Wait for (or create) status checks that report `success`.
4. Request reviewers for the PR.
5. Have reviewers submit `APPROVED` reviews.
6. (If `dismiss_stale_reviews` is set and new commits are pushed, step 5 must be repeated.)
7. Call `merge_pull_request`.
8. (If `delete_branch_on_merge` is set, the head branch is auto-deleted.)
*Consequence for the agent*: Calling merge too early (before reviews or checks) fails with a specific gate violation. Each failure reveals the next missing condition. The agent must issue multiple calls and inspect the error messages to learn the required sequence.

**D2 — Review Must Be Requested Before Submitted**
A reviewer cannot submit a review on a PR unless they are in the `requested_reviewer_ids` list. If a developer attempts to create a review without being requested, the environment returns an error indicating they are not listed as a reviewer. The PR author must call `request_reviewers` first with the reviewer's ID.
*Consequence for the agent*: The agent cannot skip the request step. If it tries, the review attempt fails, and it must then request the reviewer and retry.

**D3 — Stale Approvals Require Re-Review**
When `dismiss_stale_reviews=true` in branch protection:
- A review submitted against commit A is valid for merging.
- If new commits are pushed to the head branch (head SHA changes), all existing approvals become **stale**.
- `merge_pull_request` checks for staleness before merging — it will fail with `StaleReview` if approvals are stale.
- The agent must either get new approvals or (if `dismiss_stale_reviews` was later turned off) remove the protection and re-merge.
*Consequence for the agent*: After pushing more commits to a PR, the agent must re-request and receive fresh approvals before merging.

**D4 — Status Checks Must Match Protection Configuration**
If branch protection has `required_status_check_contexts = ["ci/build", "ci/test"]`:
1. The agent must call `create_commit_status` with `context="ci/build"` and `state="success"`.
2. And separately `create_commit_status` with `context="ci/test"` and `state="success"`.
3. Both must report on the **head commit SHA** of the PR's branch.
4. Only when both report success and the combined status is `success` will the merge pass the status check gate.
*Consequence for the agent*: The agent must create each status check individually on the correct commit. If one context is missing or set to `failure`, merge fails. The agent must read the protection rule to know exactly which contexts are required.

**D5 — Strict Status Checks Require Up-to-Date Branch**
When `strict_status_checks=true` in protection:
- The head branch's latest commit must include the base branch's latest commits.
- This means the agent may need to "update the branch" — simulated by the agent pushing a new fake commit from the base branch's HEAD into the head branch (creating a merge commit by calling `create_branch` from the base's tip and pushing it).
- If the branch is not up-to-date, merge fails with `BranchNotUpToDate`.
*Consequence for the agent*: The agent must detect that the branch needs updating, determine the latest base commit, and bring the head branch up to date (by creating a commit that merges base into head), then re-check statuses.

**D6 — Release Draft-Publish Chain**
To publish a release:
1. `create_release` with `is_draft=true` → creates a draft.
2. The draft can be updated with release notes, tag name edits, etc. via `update_release`.
3. To make it public, call `update_release` with `is_draft=false` (sets `published_at`).
4. Only published releases appear in `list_releases` with default filters (the agent must pass `include_drafts=true` to see drafts).
*Consequence for the agent*: If the agent creates a release and then queries the list without the draft flag, the release is invisible. The agent must learn to either check for drafts or publish first.

**D7 — Force-Push Protection Sequence**
To force-push to a protected branch:
1. Check the branch's protection rule — if `allow_force_pushes=false`, force push is blocked.
2. The agent must call `update_branch_protection` with `allow_force_pushes=true`.
3. Only then can force-push succeed.
4. After the forced update, the agent should consider restoring `allow_force_pushes=false` for security.
*Consequence for the agent*: A blocked force push reveals the protection setting. The agent must modify the protection rule, perform the operation, and optionally restore the original setting — three calls.

### 6.3 Constraints — Shared Limits Accumulated Across Calls

**C1 — Maximum Approving Review Count (1-6)**
The `required_approving_review_count` in branch protection can be set from 0 to 6. Each review counts as one approval if it's in `APPROVED` state. If `required_approving_review_count=3`, the agent must obtain three distinct `APPROVED` reviews from three different developers before merging is allowed. A single reviewer submitting two reviews does not count double — each reviewer counts once.
*Consequence for the agent*: The agent must create additional developers, request them as reviewers, have them submit APPROVED reviews, and only then can merge succeed. Each approval is a separate tool call.

**C2 — Status Check Context Uniqueness**
Each `context` name for a commit's status check must be unique per commit. If the agent calls `create_commit_status` with `context="ci/test"` and `state="pending"`, then later updates the same context on the same commit, the old status is replaced. However, the combined status is only `success` when *all* required contexts for the protection rule are present with `state="success"`. If the agent sets only 2 of 3 required contexts, merge still fails.
*Consequence for the agent*: The agent must ensure it creates statuses for ALL required contexts, not just a subset. Each missing context causes a different failure message.

**C3 — PR Number Monotonicity**
Pull request numbers increment globally per repository. If the agent creates, closes, or merges PRs, each gets a new sequential number. The agent cannot reuse a number. If the agent tries to reference `pr_number=5` and only 3 PRs exist, the call fails with `ResourceNotFound`.
*Consequence for the agent*: The agent must track which PR numbers exist. If it assumes a number without first listing or creating, it fails.

**C4 — Merge Conflict Detection**
When creating a PR, the `mergeable` field is computed: if the head and base branches modified the same files (simulated: we track which "files" each commit "modifies"; if there's overlap), the field becomes `"conflicting"`. Merge fails with `MergeConflict`. The agent must:
1. Detect the conflict by checking the PR's `mergeable` field via `get_pull_request`.
2. Resolve by creating a new commit on the head branch that "reconciles" the conflicting file (simulated as a new commit with message "Resolved conflict in X").
3. After the new commit, wait for `mergeable` to become `"mergeable"` again.
*Consequence for the agent*: The agent cannot simply retry merge — it must detect the conflict, create a new commit (via simulated means like `create_branch` + commit on the head), then retry.

**C5 — Repository Quota Per Developer**
Each developer can own a maximum of 100 repositories. If a developer hits this limit, `create_repository` fails with `TooManyRepositories`. The agent must delete (archive + delete) unused repos or use a different developer as the owner.
*Consequence for the agent*: If the agent creates repos indiscriminately, it will eventually hit the limit and need to clean up before proceeding.

**C6 — Required Linear History Rejects Merge Commits**
If branch protection has `required_linear_history=true`, merge commits are forbidden. The agent's `merge_pull_request` call with `merge_method="merge"` (which creates a merge commit) fails with `LinearHistoryRequired`. The agent must switch to `merge_method="squash"` or `"rebase"`.
*Consequence for the agent*: The agent must detect this rule and change its merge strategy, or remove the linear history requirement (if permissions allow).

**C7 — Draft PR Blocks Merge and Reviewers Cannot Be Requested on Drafts**
When a PR is in draft state: `merge_pull_request` fails with `DraftPullRequest`. Additionally, `request_reviewers` on a draft PR succeeds but the reviews submitted while the PR is draft are ignored in the approval count. The agent must:
1. Notice the draft flag on the PR.
2. Call `update_pull_request` with `is_draft=false` to mark it ready.
3. Then re-request reviewers.
*Consequence for the agent*: Draft state is a subtle but hard blocker. The merge attempt will fail, but the error message points to the draft status. The agent needs to interpret the error correctly and take the right action.

---

## 7. Reference Data

### 7.1 Pre-Seeded Developers (20 entries)

| username | name | email |
|----------|------|-------|
| alice_dev | Alice Johnson | alice@example.com |
| bob_coder | Bob Smith | bob@example.com |
| carol_eng | Carol Williams | carol@example.com |
| dave_hacker | Dave Brown | dave@example.com |
| eve_ops | Eve Davis | eve@example.com |
| frank_reviewer | Frank Miller | frank@example.com |
| grace_lead | Grace Wilson | grace@example.com |
| hector_dev | Hector Moore | hector@example.com |
| iris_core | Iris Taylor | iris@example.com |
| jack_commit | Jack Anderson | jack@example.com |
| kate_pr | Kate Thomas | kate@example.com |
| leo_admin | Leo Jackson | leo@example.com |
| maria_releng | Maria White | maria@example.com |
| nate_patch | Nate Harris | nate@example.com |
| olivia_arch | Olivia Martin | olivia@example.com |
| paul_security | Paul Garcia | paul@example.com |
| quincy_docs | Quincy Martinez | quincy@example.com |
| rachel_qa | Rachel Robinson | rachel@example.com |
| sam_ci | Sam Clark | sam@example.com |
| tina_backend | Tina Rodriguez | tina@example.com |

### 7.2 Default Labels (9 entries per repository — added automatically on repo creation)

| Name | Description | Color |
|------|-------------|-------|
| bug | Something isn't working | d73a4a (red) |
| documentation | Improvements or additions to documentation | 0075ca (blue) |
| duplicate | This issue or pull request already exists | cfd3d7 (light gray) |
| enhancement | New feature or request | a2eeef (teal) |
| good first issue | Good for newcomers | 7057ff (purple) |
| help wanted | Extra attention is needed | 008672 (green) |
| invalid | This doesn't seem right | e4e669 (yellow) |
| question | Further information is requested | d876e3 (pink) |
| wontfix | This will not be worked on | ffffff (white) |
| priority:high | High priority | b60205 (dark red) |
| priority:low | Low priority | d4c5f9 (light purple) |

### 7.3 Pre-Seeded Repository

The environment starts with one pre-seeded repository owned by `alice_dev`:
- **Name**: `hello-world`
- **Description**: "A sample repository to get started"
- **Is private**: false
- **Default branch**: `main` (with 3 initial commits and `refs/heads/main` created)
- **Branches**: `main` only
- **Milestones**: one milestone "v1.0" due 30 days from environment creation

This gives the agent a starting point to explore the environment without needing to create everything from scratch.