# GitHub Issues API Environment

## 1. Direction

**GitHub Issues** — a faithful reproduction of GitHub's REST API for issue tracking within repositories. This fills the gap of a widely-used, canonical software development issue tracking system with a well-defined state machine, rich sub-resources (labels, milestones, comments, assignees), and real-world tooling patterns.

## 2. Overview

The GitHub Issues API allows users to create, read, update, and manage issues within a GitHub repository. An **Issue** is the core resource — a tracked task, bug report, or feature request with a title, body (Markdown), and a state (`open` or `closed`). Issues belong to a **Repository** and can be organized with **Labels** (categorical tags with colors), grouped into **Milestones** (dated targets with progress tracking), assigned to **Users**, and discussed via **Issue Comments**. Every action on an issue generates an **Issue Event** (e.g., `assigned`, `closed`, `labeled`, `reopened`), forming an immutable audit trail. Issues can also be locked to prevent new comments.

The API is sourced from GitHub's official REST API v3 specification ([docs.github.com/en/rest/issues](https://docs.github.com/en/rest/issues)), with entities and endpoints modeled after the OpenAPI description at [github/rest-api-description](https://github.com/github/rest-api-description).

## 3. Entities

### `Repository`
**Purpose**: The container that scopes all other entities. Identified by `owner` (account name) + `name` (repo name).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer (int64) | auto-assigned, unique | — | Unique identifier |
| `owner` | string | required, 1-39 chars | — | Account owner login |
| `name` | string | required, 1-100 chars, alphanumeric + hyphens | — | Repository name |
| `full_name` | string | computed: `{owner}/{name}` | — | Full repository identifier |
| `description` | string or null | max 350 chars | null | Short description |
| `private` | bool | — | false | Visibility flag |
| `has_issues` | bool | — | true | Whether issues are enabled |
| `html_url` | string | format: uri | — | GitHub HTML URL |

Source: [GitHub REST API Repository object](https://docs.github.com/en/rest/repos/repos)

### `Issue`
**Purpose**: The core tracked item — a bug, feature, task, or discussion point.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer (int64) | auto-assigned, unique | — | Unique identifier |
| `number` | integer | auto-increment, unique per repo | — | Issue number (sequential per repo) |
| `title` | string | required, 1-4096 chars | — | Issue title |
| `body` | string or null | max 65536 chars | null | Markdown body content |
| `state` | string | enum: `open`, `closed` | `open` | Issue state |
| `state_reason` | string or null | enum: `completed`, `reopened`, `not_planned`, `duplicate`, null | null | Reason for state change |
| `locked` | bool | — | false | Whether conversation is locked |
| `active_lock_reason` | string or null | enum: `off_topic`, `too_heated`, `resolved`, `spam`, null | null | Reason conversation was locked |
| `labels` | array[Label] | — | [] | Labels applied to this issue |
| `assignees` | array[User] | max 10 assignees | [] | Users assigned to this issue |
| `milestone` | Milestone or null | — | null | Milestone this issue belongs to |
| `comments` | integer | computed, ≥ 0 | 0 | Count of comments |
| `user` | User | required | — | Creator of the issue |
| `closed_by` | User or null | — | null | User who closed the issue |
| `closed_at` | string (ISO 8601) or null | — | null | When the issue was closed |
| `created_at` | string (ISO 8601) | auto-set | — | When the issue was created |
| `updated_at` | string (ISO 8601) | auto-set | — | When the issue was last updated |
| `pinned_comment` | IssueComment or null | — | null | Pinned comment |
| `author_association` | string | enum: `COLLABORATOR`, `CONTRIBUTOR`, `FIRST_TIMER`, `FIRST_TIME_CONTRIBUTOR`, `MANNEQUIN`, `MEMBER`, `NONE`, `OWNER` | — | Author's relationship to the repo |

Source: [GitHub Issue schema](https://docs.github.com/en/rest/issues/issues)

### `IssueComment`
**Purpose**: A comment thread on an issue for discussion.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer (int64) | auto-assigned, unique | — | Unique identifier |
| `body` | string | required, max 65536 chars | — | Markdown body |
| `user` | User | required | — | Author of the comment |
| `created_at` | string (ISO 8601) | auto-set | — | When the comment was created |
| `updated_at` | string (ISO 8601) | auto-set | — | When the comment was last updated |
| `issue_url` | string | format: uri | — | API URL of parent issue |
| `html_url` | string | format: uri | — | HTML URL of the comment |
| `author_association` | string | same enum as Issue | — | Author's relationship to the repo |
| `pin` | PinInfo or null | — | null | Pin metadata if pinned |

**PinInfo**: `{ pinned_at: string (ISO 8601), pinned_by: User }`

Source: [GitHub Issue Comment schema](https://docs.github.com/en/rest/issues/comments)

### `Label`
**Purpose**: A categorical tag scoped to a repository that can be applied to issues.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer (int64) | auto-assigned, unique | — | Unique identifier |
| `name` | string | required, 1-100 chars | — | Label name (can include emoji) |
| `color` | string | 6-char hex without `#` | — | Hex color code |
| `description` | string or null | max 100 chars | null | Short description |
| `default` | bool | — | false | Whether this is a default label |

Labels are repo-scoped. Default labels (shipped with every new repo) include: `bug`, `documentation`, `duplicate`, `enhancement`, `good first issue`, `help wanted`, `invalid`, `question`, `wontfix`.

Source: [GitHub Label schema](https://docs.github.com/en/rest/issues/labels)

### `Milestone`
**Purpose**: A dated target that groups issues together for tracking progress.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer (int64) | auto-assigned, unique | — | Unique identifier |
| `number` | integer | auto-increment, unique per repo | — | Milestone number |
| `title` | string | required, 1-255 chars | — | Milestone title |
| `description` | string or null | max 1000 chars | null | Description |
| `state` | string | enum: `open`, `closed` | `open` | Milestone state |
| `due_on` | string (ISO 8601) or null | — | null | Due date |
| `creator` | User | required | — | User who created the milestone |
| `open_issues` | integer | computed, ≥ 0 | 0 | Count of open issues |
| `closed_issues` | integer | computed, ≥ 0 | 0 | Count of closed issues |
| `created_at` | string (ISO 8601) | auto-set | — | When created |
| `updated_at` | string (ISO 8601) | auto-set | — | When last updated |
| `closed_at` | string (ISO 8601) or null | — | null | When closed |

Source: [GitHub Milestone schema](https://docs.github.com/en/rest/issues/milestones)

### `User` (simplified)
**Purpose**: A reference to a GitHub user account used in assignees, creators, and event actors.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `login` | string | required | — | Username |
| `id` | integer | auto-assigned | — | User ID |
| `type` | string | enum: `User`, `Organization` | `User` | Account type |
| `site_admin` | bool | — | false | Whether user is a site admin |

Source: [GitHub Simple User schema](https://docs.github.com/en/rest/users/users)

### `IssueEvent`
**Purpose**: An immutable audit log entry recording actions on an issue.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | integer (int64) | auto-assigned, unique | — | Unique event identifier |
| `event` | string | enum: see below | — | Event type |
| `actor` | User | required | — | User who performed the action |
| `commit_id` | string or null | — | null | Related commit SHA |
| `commit_url` | string or null | format: uri | null | URL to related commit |
| `created_at` | string (ISO 8601) | auto-set | — | When the event occurred |
| `issue` | Issue or null | — | null | The issue at the time of the event |

Event type enum: `assigned`, `unassigned`, `labeled`, `unlabeled`, `opened`, `closed`, `reopened`, `locked`, `unlocked`, `milestoned`, `demilestoned`, `renamed`, `pinned`, `unpinned`, `mentioned`, `subscribed`, `unsubscribed`, `referenced`, `cross-referenced`, `marked_as_duplicate`, `unmarked_as_duplicate`, `transferred`, `commented`.

Source: [Issue event types](https://docs.github.com/en/webhooks-and-events/events/issue-event-types)

## 4. Tools

Every tool below maps to a real GitHub REST API endpoint. Parameters in **bold** are required.

---

### Issue Tools

#### `create_issue`
Creates an issue in a repository. POST `/repos/{owner}/{repo}/issues`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`title`** | string | — | Issue title |
| `body` | string | null | Markdown body |
| `assignees` | array[string] | [] | Usernames to assign |
| `milestone` | integer or null | null | Milestone number |
| `labels` | array[string] | [] | Label names to apply |

**Behavior**: Creates a new issue with state `open`. Returns the created Issue (status 201). Errors: 404 (repo not found), 410 (issues disabled), 422 (validation).

#### `get_issue`
Gets a single issue. GET `/repos/{owner}/{repo}/issues/{issue_number}`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`issue_number`** | integer | — | Issue number |

**Returns**: Issue (status 200). Errors: 404 (not found), 301 (moved), 410 (gone).

#### `update_issue`
Updates an issue. PATCH `/repos/{owner}/{repo}/issues/{issue_number}`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`issue_number`** | integer | — | Issue number |
| `title` | string | unchanged | New title |
| `body` | string or null | unchanged | New body |
| `state` | string | unchanged | `open` or `closed` |
| `state_reason` | string or null | unchanged | Reason when closing: `completed`, `not_planned`, `duplicate`, `reopened`, null |
| `milestone` | integer or null | unchanged | Milestone number (pass null to remove) |
| `labels` | array[string] | unchanged | Replaces all labels |
| `assignees` | array[string] | unchanged | Replaces all assignees |

**Behavior**: Returns the updated Issue (200). When closing, `state_reason` is required in GitHub's latest API version; it auto-defaults to `completed` if not provided when state transitions to closed. Errors: 404, 422.

#### `list_repository_issues`
Lists issues in a repository. GET `/repos/{owner}/{repo}/issues`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| `state` | string | `open` | `open`, `closed`, or `all` |
| `labels` | string | — | Comma-separated label names |
| `sort` | string | `created` | `created`, `updated`, `comments` |
| `direction` | string | `desc` | `asc` or `desc` |
| `since` | string (ISO 8601) | — | Only issues updated after this time |
| `milestone` | string | — | Milestone number, `*`, or `none` |
| `assignee` | string | — | Username, `*`, or `none` |
| `creator` | string | — | Filter by creator |
| `mentioned` | string | — | Filter by mentioned user |
| `per_page` | integer | 30 | Results per page (max 100) |
| `page` | integer | 1 | Page number |

**Returns**: Array of Issue (200). Note: Also returns pull requests (identified by `pull_request` key). Errors: 301, 404, 422.

#### `lock_issue`
Locks an issue's conversation. PUT `/repos/{owner}/{repo}/issues/{issue_number}/lock`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`issue_number`** | integer | — | Issue number |
| `lock_reason` | string | required | `off_topic`, `too_heated`, `resolved`, or `spam` |

**Returns**: 204 No Content. Errors: 403, 404, 410, 422.

#### `unlock_issue`
Unlocks an issue's conversation. DELETE `/repos/{owner}/{repo}/issues/{issue_number}/lock`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`issue_number`** | integer | — | Issue number |

**Returns**: 204 No Content. Errors: 403, 404.

---

### Comment Tools

#### `list_issue_comments`
Lists comments on an issue. GET `/repos/{owner}/{repo}/issues/{issue_number}/comments`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`issue_number`** | integer | — | Issue number |
| `since` | string (ISO 8601) | — | Only comments after this time |
| `per_page` | integer | 30 | Pagination |
| `page` | integer | 1 | Pagination |

**Returns**: Array of IssueComment (200). Errors: 404, 410.

#### `create_issue_comment`
Creates a comment on an issue. POST `/repos/{owner}/{repo}/issues/{issue_number}/comments`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`issue_number`** | integer | — | Issue number |
| **`body`** | string | — | Markdown comment body |

**Returns**: Created IssueComment (201). Errors: 403, 404, 410, 422.

#### `update_issue_comment`
Updates a comment. PATCH `/repos/{owner}/{repo}/issues/comments/{comment_id}`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`comment_id`** | integer | — | Comment ID |
| **`body`** | string | — | New body |

**Returns**: Updated IssueComment (200). Errors: 422.

#### `delete_issue_comment`
Deletes a comment. DELETE `/repos/{owner}/{repo}/issues/comments/{comment_id}`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`comment_id`** | integer | — | Comment ID |

**Returns**: 204 No Content.

#### `pin_issue_comment`
Pins a comment to the top of an issue. PUT `/repos/{owner}/{repo}/issues/comments/{comment_id}/pin`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`comment_id`** | integer | — | Comment ID |

**Returns**: Updated IssueComment with `pin` field set (200). Errors: 401, 403, 404, 410, 422.

#### `unpin_issue_comment`
Unpins a comment. DELETE `/repos/{owner}/{repo}/issues/comments/{comment_id}/pin`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`comment_id`** | integer | — | Comment ID |

**Returns**: 204 No Content. Errors: 401, 403, 404, 410, 503.

---

### Label Tools

#### `list_labels_for_repo`
Lists all labels in a repository. GET `/repos/{owner}/{repo}/labels`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| `per_page` | integer | 30 | Pagination |
| `page` | integer | 1 | Pagination |

**Returns**: Array of Label (200). Errors: 404.

#### `create_label`
Creates a label in a repository. POST `/repos/{owner}/{repo}/labels`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`name`** | string | — | Label name |
| **`color`** | string | — | 6-char hex without `#` |
| `description` | string | null | Max 100 chars |

**Returns**: Created Label (201). Errors: 404, 422.

#### `get_label`
Gets a label by name. GET `/repos/{owner}/{repo}/labels/{name}`.

**Returns**: Label (200). Errors: 404.

#### `update_label`
Updates a label. PATCH `/repos/{owner}/{repo}/labels/{name}`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`name`** | string | — | Current label name |
| `new_name` | string | unchanged | New label name |
| `color` | string | unchanged | New hex color |
| `description` | string | unchanged | New description |

**Returns**: Updated Label (200).

#### `delete_label`
Deletes a label. DELETE `/repos/{owner}/{repo}/labels/{name}`.

**Returns**: 204 No Content.

#### `add_labels_to_issue`
Adds labels to an issue (does not remove existing). POST `/repos/{owner}/{repo}/issues/{issue_number}/labels`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`issue_number`** | integer | — | Issue number |
| **`labels`** | array[string] | — | Label names to add |

**Returns**: Array of Label (200). Errors: 301, 404, 410, 422.

#### `set_labels_for_issue`
Replaces all labels on an issue. PUT `/repos/{owner}/{repo}/issues/{issue_number}/labels`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`issue_number`** | integer | — | Issue number |
| **`labels`** | array[string] | — | Label names to set (empty array removes all) |

**Returns**: Array of Label (200). Errors: 301, 404, 410, 422.

#### `remove_label_from_issue`
Removes a specific label from an issue. DELETE `/repos/{owner}/{repo}/issues/{issue_number}/labels/{name}`.

**Returns**: Array of remaining Label (200). Errors: 301, 404, 410.

#### `remove_all_labels_from_issue`
Removes all labels from an issue. DELETE `/repos/{owner}/{repo}/issues/{issue_number}/labels`.

**Returns**: 204 No Content. Errors: 301, 404, 410.

---

### Milestone Tools

#### `list_milestones`
Lists milestones for a repository. GET `/repos/{owner}/{repo}/milestones`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| `state` | string | `open` | `open`, `closed`, or `all` |
| `sort` | string | `due_on` | `due_on` or `completeness` |
| `direction` | string | `asc` | `asc` or `desc` |
| `per_page` | integer | 30 | Pagination |
| `page` | integer | 1 | Pagination |

**Returns**: Array of Milestone (200). Errors: 404.

#### `create_milestone`
Creates a milestone. POST `/repos/{owner}/{repo}/milestones`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`title`** | string | — | Milestone title |
| `state` | string | `open` | `open` or `closed` |
| `description` | string | null | Description |
| `due_on` | string (ISO 8601) | null | Due date |

**Returns**: Created Milestone (201). Errors: 404, 422.

#### `get_milestone`
Gets a milestone by number. GET `/repos/{owner}/{repo}/milestones/{milestone_number}`.

**Returns**: Milestone (200). Errors: 404.

#### `update_milestone`
Updates a milestone. PATCH `/repos/{owner}/{repo}/milestones/{milestone_number}`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`milestone_number`** | integer | — | Milestone number |
| `title` | string | unchanged | New title |
| `state` | string | unchanged | `open` or `closed` |
| `description` | string | unchanged | New description |
| `due_on` | string (ISO 8601) | unchanged | New due date |

**Returns**: Updated Milestone (200).

#### `delete_milestone`
Deletes a milestone. DELETE `/repos/{owner}/{repo}/milestones/{milestone_number}`.

**Returns**: 204 No Content. Errors: 404.

---

### Assignee Tools

#### `list_assignees`
Lists available assignees for a repository. GET `/repos/{owner}/{repo}/assignees`.

**Returns**: Array of User (200). Errors: 404.

#### `check_assignee`
Checks if a user can be assigned. GET `/repos/{owner}/{repo}/assignees/{assignee}`.

**Returns**: 204 (assignable) or 404 (not assignable).

#### `add_assignees_to_issue`
Adds up to 10 assignees to an issue. POST `/repos/{owner}/{repo}/issues/{issue_number}/assignees`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`issue_number`** | integer | — | Issue number |
| **`assignees`** | array[string] | — | Usernames to assign |

**Returns**: Updated Issue (201). Invalid assignees are silently ignored.

#### `remove_assignees_from_issue`
Removes assignees from an issue. DELETE `/repos/{owner}/{repo}/issues/{issue_number}/assignees`.

| Parameter | Type | Default | Description |
|---|---|---|---|
| **`owner`** | string | — | Repository owner |
| **`repo`** | string | — | Repository name |
| **`issue_number`** | integer | — | Issue number |
| **`assignees`** | array[string] | — | Usernames to remove |

**Returns**: Updated Issue (200).

---

### Event Tools

#### `list_issue_events`
Lists events for an issue. GET `/repos/{owner}/{repo}/issues/{issue_number}/events`.

**Returns**: Array of IssueEvent (200).

#### `list_repository_issue_events`
Lists events for all issues in a repository. GET `/repos/{owner}/{repo}/issues/events`.

**Returns**: Array of IssueEvent (200). Errors: 422.

#### `get_issue_event`
Gets a single event by ID. GET `/repos/{owner}/{repo}/issues/events/{event_id}`.

**Returns**: IssueEvent (200). Errors: 404, 410.

## 5. State & Rules

### Issue State Machine

```
                    ┌──────────────────────────────────┐
                    │                                  │
                    v                                  │
 ┌──────┐    close()     ┌────────┐    reopen()       │
 │ open │ ─────────────> │ closed │ ────────────────
 └──────┘                └────────┘
```

**Transitions**:
- `open` → `closed`: Issue is closed. Requires `state_reason` (one of `completed`, `not_planned`, `duplicate`). Sets `closed_at` and `closed_by`.
- `closed` → `open`: Issue is reopened. `state_reason` auto-set to `reopened`. Clears `closed_at` and `closed_by`.
- `open` → `open` (update): Changing title, body, labels, assignees, or milestone.
- `closed` → `closed` (update): Updating metadata on a closed issue.

**Rules**:
- Issue numbers are auto-incrementing and unique per repository. They never reuse numbers from deleted issues.
- An issue cannot be created if the repository has `has_issues = false` (returns 410 Gone).
- `state_reason` is required when closing via `update_issue`; if omitted, it defaults to `completed` (API version `2022-11-28`+).

### Milestone State Machine

```
 ┌──────┐           ┌────────┐
 │ open │ ──────>   │ closed │
 └──────┘           └────────┘
```

**Transitions**:
- `open` → `closed`: Sets `closed_at`.
- `closed` → `open`: Clears `closed_at`.

**Rules**:
- `open_issues` and `closed_issues` are computed from the current state of all issues referencing this milestone.
- Milestones cannot be deleted if they have associated issues? No — GitHub allows deleting milestones with issues; the issues are then demilestoned.

### Cross-Entity Rules

1. **Labels** are repo-scoped. A label must exist in the repo before it can be added to an issue. Attempting to add a non-existent label returns 422.
2. **Label uniqueness**: Label names are unique within a repository (case-insensitive).
3. **Milestone integration**: Setting `milestone` to a milestone number attaches the issue; setting to null removes it.
4. **Assignee limit**: Max 10 assignees per issue. The authenticated user must have push access to add/remove assignees (non-authorized assignees are silently ignored).
5. **Locked issues**: When `locked = true`, no new comments can be created on the issue. Existing comments can still be edited/deleted.
6. **Lock reason required**: When locking via the API, one of `off_topic`, `too_heated`, `resolved`, or `spam` must be provided.
7. **Comments are immutable once created**: You can update the `body` field but `created_at`, `user`, and `id` never change.
8. **Pinned comment**: Only one comment can be pinned at a time per issue. Pinning a new comment unpins the previous one.

### Temporal Rules

- All timestamps use ISO 8601 format: `YYYY-MM-DDTHH:MM:SSZ` (UTC).
- `created_at` is set on creation and never modified.
- `updated_at` changes on any mutation to the resource.
- `closed_at` is set when `state` transitions to `closed`, cleared when reopened.

### Pagination Rules

- List endpoints support `per_page` (default 30, max 100) and `page` (default 1).
- Responses include `Link` header with `rel="next"`, `rel="last"`, `rel="first"`, `rel="prev"` for navigating paginated results.

## 6. Reference Data

### Default Repository Labels

These 9 labels are automatically created when a new GitHub repository is created. They should be pre-seeded in the environment.

| Name | Color | Description |
|---|---|---|
| `bug` | `d73a4a` | Something isn't working |
| `documentation` | `0075ca` | Improvements or additions to documentation |
| `duplicate` | `cfd3d7` | This issue or pull request already exists |
| `enhancement` | `a2eeef` | New feature or request |
| `good first issue` | `7057ff` | Good for newcomers |
| `help wanted` | `008672` | Extra attention is needed |
| `invalid` | `e4e669` | This doesn't seem right |
| `question` | `d876e3` | Further information is requested |
| `wontfix` | `ffffff` | This will not be worked on |

Source: [GitHub default labels](https://docs.github.com/en/issues/managing-your-tasks-with-labels/managing-labels)

### Lock Reasons

| Value | Description |
|---|---|
| `off_topic` | Conversation is off-topic |
| `too_heated` | Conversation is too heated |
| `resolved` | Conversation has been resolved |
| `spam` | Conversation is spam |

Source: [GitHub lock API](https://docs.github.com/en/rest/issues/issues#lock-an-issue)

### State Reasons

| Value | Description | Valid When |
|---|---|---|
| `completed` | The issue has been completed | Closing an issue |
| `not_planned` | The issue will not be worked on | Closing an issue |
| `duplicate` | The issue duplicates another | Closing an issue |
| `reopened` | The issue was reopened | Issue was reopened (auto-set) |
| `null` | No reason specified | Issue is open |

Source: [GitHub issue state_reason field](https://docs.github.com/en/rest/issues/issues)

### Author Association Enum

| Value | Meaning |
|---|---|
| `COLLABORATOR` | User is a collaborator in the repository |
| `CONTRIBUTOR` | User has contributed to the repository |
| `FIRST_TIMER` | User has never contributed to the repository before |
| `FIRST_TIME_CONTRIBUTOR` | User has made their first contribution |
| `MANNEQUIN` | User is a placeholder (used for enterprise demos) |
| `MEMBER` | User is a member of the organization that owns the repo |
| `NONE` | User has no prior association |
| `OWNER` | User is the owner of the repository |

Source: [GitHub author_association field](https://docs.github.com/en/rest/overview/resources-in-the-rest-api)

### Issue Event Types (Key Event Subset)

These are the primary event types that can be generated by the environment's tools. The full list is in the IssueEvent entity definition.

| Event | Triggered By |
|---|---|
| `opened` | `create_issue` |
| `closed` | `update_issue` (state→closed) |
| `reopened` | `update_issue` (state→open) |
| `labeled` | `add_labels_to_issue`, `set_labels_for_issue` |
| `unlabeled` | `remove_label_from_issue`, `remove_all_labels_from_issue` |
| `assigned` | `add_assignees_to_issue` |
| `unassigned` | `remove_assignees_from_issue` |
| `locked` | `lock_issue` |
| `unlocked` | `unlock_issue` |
| `milestoned` | `update_issue` (milestone set) |
| `demilestoned` | `update_issue` (milestone removed) |
| `renamed` | `update_issue` (title changed) |
| `commented` | `create_issue_comment` |
| `pinned` | `pin_issue_comment` |
| `unpinned` | `unpin_issue_comment` |

Source: [Issue event types](https://docs.github.com/en/webhooks-and-events/events/issue-event-types)