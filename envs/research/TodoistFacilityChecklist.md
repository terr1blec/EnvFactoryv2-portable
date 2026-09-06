# 1. Direction

This is the first environment in the catalogue; the gap it fills is a **note-taking / checklist environment** with a concrete first use case: a facilities manager compiling a walkthrough checklist of deferred repairs (community-room lighting, dining-hall thermostat, boiler inspection due in January). It faithfully reproduces the **Todoist REST API v2** (`https://api.todoist.com/rest/v2`) — a real, officially recommended note-taking/task API whose Projects → Sections → Tasks → Comments model maps 1:1 to areas → rooms → checklist items → walkthrough notes.

# 2. Overview

Todoist REST API v2 lets a user manage **Projects** (e.g., a facility), **Sections** (rooms within a walkthrough), **Tasks** (deferred-repair checklist items with content, description, due dates, priorities, and labels), **Comments** (free-form walkthrough notes attached to a task or project), and **Labels** (repair categories such as Electrical, HVAC, Inspection). Tasks carry a `due` object (natural-language or explicit date/datetime, with `is_recurring`), a `priority` (1–4), and an active/closed lifecycle: `POST /tasks/{id}/close` completes an item and moves it to history, `POST /tasks/{id}/reopen` restores it. `GET /tasks` returns only active tasks and supports filtering by project, section, label, and the Todoist **filter language** (`overdue`, `today`, `due before: Jan 31`, `#Project`, `@label`, `p1`…), which is exactly how the manager queries "what is due this month" for the boiler inspection. The API is authenticated with a personal Bearer token and is rate-limited to 1,000 requests per 15 minutes per user. Sources: official docs `developer.todoist.com/rest/v2/` and the OpenAPI 3.1.0 mirror `github.com/aaddrick/GPT-Actions/blob/main/Todoist/REST/V2/README.md` (raw: `todoist_rest_v2_openapi-3.1.0.yml`); API overview `developer.todoist.com/api/v1/`.

# 3. Entities

All entities below are from the Todoist REST API v2 OpenAPI spec (components/schemas) and the official docs' response examples. IDs are server-assigned strings. Timestamps are UTC (`YYYY-MM-DDTHH:MM:SS.ffffffZ`).

## Project
Purpose: top-level container — in this environment, a facility walkthrough area (or the built-in Inbox).
| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | server-assigned | — | Project ID |
| name | string | required on create | — | Project name |
| color | string | enum from Colors table | `grey` (see spec examples) | Icon color |
| parent_id | string \| null | — | `null` | Parent project ID; `null` for top-level |
| order | integer | read-only | — | Position under same parent; `0` for Inbox |
| comment_count | integer | read-only | `0` | Number of project comments |
| is_shared | boolean | read-only | `false` | Whether shared |
| is_favorite | boolean | — | `false` | Favorite flag |
| is_inbox_project | boolean | read-only | `false` | True for the built-in Inbox |
| is_team_inbox | boolean | read-only | `false` | True for Team Inbox |
| view_style | string | `list` \| `board` | `list` | Display style |
| url | string | read-only | — | Web URL |

## Section
Purpose: sub-division of a project — a room (Community Room, Dining Hall, Boiler Room) in the walkthrough.
| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | server-assigned | — | Section ID |
| project_id | string | required on create | — | Owning project |
| order | integer | optional | appended last | Order among sections |
| name | string | required on create | — | Section name |

## Task
Purpose: a checklist item / deferred repair with a due date.
| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | server-assigned | — | Task ID |
| content | string | required; may contain markdown | — | Task title |
| description | string | may contain markdown | `""` | Detailed notes |
| project_id | string | — | user's Inbox | Owning project |
| section_id | string \| null | — | `null` | Owning section |
| parent_id | string \| null | — | `null` | Parent task (subtasks) |
| order | integer | sort hint under same parent | appended last | Client sort position |
| labels | array\<string\> | label *names* | `[]` | Task labels |
| priority | integer | 1 (normal) – 4 (urgent) | `1` | Priority |
| due | object \| null | see Due | `null` | Due date/datetime |
| duration | object \| null | see Duration | `null` | Time estimate |
| creator_id / assignee_id / assigner_id | string \| null | read-only; shared tasks only | `null` | User IDs |
| comment_count | integer | read-only | `0` | Number of comments |
| is_completed | boolean | read-only; closed tasks excluded from GET /tasks | `false` | Completion flag |
| created_at | string | RFC3339 UTC | — | Creation time |
| url | string | read-only | — | Web URL |

**Due** (nested, `null` when unset): `date` (string `YYYY-MM-DD`, always present when due set), `datetime` (string RFC3339 UTC or `null` if date-only), `string` (human-readable original, e.g. `"tomorrow at 12"`), `timezone` (IANA name or `null` if date-only), `is_recurring` (boolean — true when the due string recurs, e.g. `"every month"`).

**Duration** (nested, `null` when unset): `amount` (integer > 0), `unit` (`minute` | `day`).

## Comment
Purpose: walkthrough note / observation attached to a task (or project).
| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | server-assigned | — | Comment ID |
| task_id | string \| null | exactly one of task_id/project_id | — | Parent task |
| project_id | string \| null | exactly one of task_id/project_id | — | Parent project |
| content | string | required; markdown allowed | — | Note text |
| attachment | object \| null | optional | `null` | `{resource_type, file_url, file_type, file_name}` |
| posted_at | string | RFC3339 UTC | — | Posting time |

## Label
Purpose: repair-category tag (Electrical, HVAC, Inspection…).
| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | server-assigned | — | Label ID |
| name | string | required on create | — | Label name |
| color | string | enum from Colors table | `charcoal` (per spec example) | Icon color |
| order | integer | sort hint | appended last | Order |
| is_favorite | boolean | — | `false` | Favorite flag |

# 4. Tools

22 tools, all traceable to Todoist REST v2 endpoints. Core use cases: (UC1) structure the walkthrough by area/room; (UC2) record deferred repairs with due dates; (UC3) attach walkthrough notes; (UC4) query the checklist (overdue / January items); (UC5) track completion; (UC6) categorize by repair type; (UC7) recover from mistakes.

**Excluded as redundant/peripheral** (per source API): single-object GET endpoints (`GET /projects/{id}`, `GET /sections/{id}`, `GET /tasks/{id}`, `GET /comments/{id}`, `GET /labels/{id}` — thin getters covered by the list endpoints, and `GET /tasks` supports `ids`), `GET /projects/{id}/collaborators` (sharing), all `/reminders` endpoints (peripheral to a walkthrough checklist), and the Sync API v9 (out of scope; only its documented limitations are noted below).

### Projects
1. **get_projects** (UC1/UC4) — `GET /projects`. No params. Returns `200` array of all Project objects (Inbox included). Errors: `401` invalid token.
2. **create_project** (UC1) — `POST /projects`. Params: `name` (string, required), `parent_id` (string), `color` (string), `is_favorite` (bool), `view_style` (string). Returns `200` Project. Errors: `400` missing/invalid name or color, `401`.
3. **update_project** (UC7) — `POST /projects/{project_id}`. Params: `project_id` (path, required), `name`, `color`, `is_favorite`, `view_style` (optional). Returns `200` updated Project. Errors: `400`, `401`, `404`.
4. **delete_project** (UC7) — `DELETE /projects/{project_id}`. Deletes the project **and its sections, tasks, and comments**. Returns `204` empty. Errors: `400`, `401`, `404`; Inbox cannot be deleted.

### Sections
5. **get_sections** (UC1/UC4) — `GET /sections`. Params: `project_id` (string, optional filter). Returns `200` array of Section. Errors: `401`.
6. **create_section** (UC1) — `POST /sections`. Params: `project_id` (string, required), `name` (string, required), `order` (int). Returns `200` Section. Errors: `400`, `401`, `404`.
7. **update_section** (UC7) — `POST /sections/{section_id}`. Params: `section_id` (path, required), `name` (string, required). Returns `200` Section. Errors: `400`, `401`, `404`.
8. **delete_section** (UC7) — `DELETE /sections/{section_id}`. Deletes the section **and its tasks**. Returns `204`. Errors: `400`, `401`, `404`.

### Tasks
9. **get_tasks** (UC2/UC4) — `GET /tasks`. Params (all optional): `project_id`, `section_id`, `label` (label name), `filter` (filter-language query), `lang` (IETF tag if filter non-English), `ids` (comma-separated task IDs). Returns `200` array of active Task objects (completed tasks excluded; no pagination — source: spec `getActiveTasks`). Errors: `400` invalid filter, `401`.
10. **create_task** (UC2) — `POST /tasks`. Body params: `content` (string, required), `description`, `project_id`, `section_id`, `parent_id`, `order`, `labels` (array of names), `priority` (1–4), `due_string`, `due_date` (`YYYY-MM-DD`), `due_datetime` (RFC3339 UTC), `due_lang` (2-letter code for non-English `due_string`), `assignee_id`, `duration` (int > 0) + `duration_unit` (`minute`|`day`). Natural-language `due_string` is parsed server-side (e.g. `"January 15"`, `"next monday"`, `"every month"` → `is_recurring: true`). Returns `200` Task. Errors: `400` (e.g. missing content, invalid due), `401`, `404`.
11. **update_task** (UC2/UC7) — `POST /tasks/{task_id}`. Body params: `content`, `description`, `labels`, `priority`, `due_string`, `due_date`, `due_datetime`, `due_lang`, `assignee_id`, `duration`, `duration_unit` (all optional). Replaces the due date if any due param is sent. **Cannot change `project_id`/`section_id` and cannot fully unset a due date via REST v2** — the documented workaround is the Sync API (`item_update` with `due: null`); see `Doist/todoist-api-python#8` and the "remove due date" discussions. Returns `200` Task. Errors: `400`, `401`, `404`.
12. **close_task** (UC5) — `POST /tasks/{task_id}/close`. Marks the task complete; regular tasks move to history **along with their subtasks**. Returns `204` empty. Errors: `400`, `401`, `404`.
13. **reopen_task** (UC5) — `POST /tasks/{task_id}/reopen`. Restores the task and any ancestor items/sections from history; reinstated items appear at the end of their parent's list. Returns `204`. Errors: `400`, `401`, `404`.
14. **delete_task** (UC7) — `DELETE /tasks/{task_id}`. Deletes the task (and its subtasks/comments). Returns `204`. Errors: `400`, `401`, `404`.

### Comments
15. **get_comments** (UC3) — `GET /comments`. Params: `task_id` **or** `project_id` (one required). Returns `200` array of Comment. Errors: `400` (neither given), `401`.
16. **create_comment** (UC3) — `POST /comments`. Params: `task_id` **or** `project_id` (one required), `content` (string, required), `attachment` (object `{resource_type, file_url, file_type, file_name}`). Returns `200` Comment. Errors: `400`, `401`, `404`.
17. **update_comment** (UC3/UC7) — `POST /comments/{comment_id}`. Params: `comment_id` (path), `content` (string, required). Returns `200` Comment. Errors: `400`, `401`, `404`.
18. **delete_comment** (UC7) — `DELETE /comments/{comment_id}`. Returns `204`. Errors: `400`, `401`, `404`.

### Labels
19. **get_labels** (UC6) — `GET /labels`. No params. Returns `200` array of Label. Errors: `401`.
20. **create_label** (UC6) — `POST /labels`. Params: `name` (string, required), `order` (int), `color` (string), `is_favorite` (bool). Returns `200` Label. Errors: `400`, `401`.
21. **update_label** (UC7) — `POST /labels/{label_id}`. Params: `label_id` (path), `name`, `order`, `color`, `is_favorite` (optional). Returns `200` Label. Errors: `400`, `401`, `404`.
22. **delete_label** (UC7) — `DELETE /labels/{label_id}`. Deletes the label and **removes it from all tasks**. Returns `204`. Errors: `400`, `401`, `404`.

# 5. State & Rules

Lifecycles and cross-entity rules from the official docs/spec:

1. **Task lifecycle**: a task is *active* (`is_completed: false`) until `close_task` moves it — with its subtasks — to history; `reopen_task` restores it and any ancestors. `GET /tasks` returns **only active tasks**; completed tasks are retrievable only via the Sync API. (spec: close/reopen summaries, `getActiveTasks`.)
2. **Container hierarchy**: Project ⊃ Sections ⊃ Tasks; a task with `section_id: null` sits directly in the project. `parent_id` creates subtasks. `project_id`/`section_id` on a task are immutable via REST v2 `update_task`.
3. **Cascade deletes** (official behavior): deleting a project deletes its sections, tasks, and comments; deleting a section deletes its tasks; deleting a task deletes its subtasks and comments. Recovery is only via re-creating.
4. **Inbox**: every account has an Inbox project (`is_inbox_project: true`) that always exists, cannot be deleted, and is the default `project_id` for tasks created without one.
5. **Comment parentage**: a comment is attached to exactly one parent — `task_id` XOR `project_id` required on create/list (`GET /comments` returns `400` if neither is supplied).
6. **Labels by name**: tasks reference labels by name; deleting a label strips it from every task that uses it.
7. **Due-date semantics**: `due_string` is natural language parsed server-side in the user's timezone; `due_date` is date-only (`datetime`/`timezone` null in response); `due_datetime` is RFC3339 UTC; recurring strings produce `is_recurring: true`. A task with no due date has `due: null`. REST v2 can set/replace a due date but cannot fully remove it (Sync API workaround).
8. **Ordering**: `order` fields are client sort hints; newly created tasks/sections/labels are appended (highest order + 1); updates do not auto-reorder.
9. **Priorities**: integer 1 (normal) → 4 (urgent); default 1. (spec: "Task priority from 1 (normal) to 4 (urgent)".)
10. **Temporal/auth rules**: timestamps in responses are UTC (`created_at`, `posted_at`); requests require header `Authorization: Bearer <token>` (401 on invalid token); rate limit is **1,000 requests per 15-minute window per user token** — exceeding it returns `429` with a `Retry-After` header (source: official docs via `rollout.com/integration-guides/todoist/api-essentials`; `dltHub`/`stitchflow` mirrors).
11. **Error shape**: error responses carry JSON with fields `error` (string message), `error_code` (integer), `error_tag` (machine-readable identifier, e.g. `INVALID_ARGUMENT_VALUE`), and `error_extra` (object, e.g. `{event_id, retry_after}` on rate-limit errors) — source: `developer.todoist.com/api/v1/` error model and `Doist/todoist-cli#326`.

# 6. Reference Data

## Colors (valid `color` values for projects and labels — Todoist Colors guide, `developer.todoist.com/guides/#colors`)
`berry_red`, `red`, `orange`, `yellow`, `olive_green`, `lime_green`, `green`, `mint_green`, `teal`, `sky_blue`, `light_blue`, `blue`, `grape`, `violet`, `purple`, `lavender`, `magenta`, `salmon`, `charcoal`, `grey`, `taupe` (21 values; cross-checked against `agpt.co/docs/integrations/block-integrations/projects-1` and spec examples using `grey`/`charcoal`).

## Priority levels
| value | meaning |
|---|---|
| 1 | normal (default) |
| 2 | medium |
| 3 | high |
| 4 | urgent |

## Duration units
`minute`, `day` (used with `duration`/`duration_unit` on create/update; response nests as `duration: {amount, unit}` or `null`).

## Filter query reference (`filter` param of get_tasks; official filter language — Todoist help "Introduction to filters", `todoist.com/inspiration/todoist-filters`, `leightonprice.com/todoist/filters.html`, `viasocket.com/help/integration-guides/todist-filters`)
| example | selects tasks |
|---|---|
| `overdue` | due before now |
| `today` | due today |
| `no date` | with no due date |
| `7 days` | due within 7 days |
| `p1`, `p4` | priority 1 / 4 |
| `#Facility Walkthrough` | in the named project |
| `@HVAC` | with the named label |
| `(today \| overdue) & #Facility Walkthrough` | due today or overdue in project (operators: `&` and, `\|` or, `!` not, parentheses) |
| `due before: Jan 31` | due on or before the date |
| `due after: Jan 1` | due on or after the date |
| `due: Jan 15` | due on the date |
| `today & #Boiler Room` | combine project and date queries |

## Seed walkthrough data (environment ships with these so the scenario runs immediately)
- Projects: `Inbox` (built-in) and `Facility Walkthrough` (color `blue`).
- Sections in Facility Walkthrough: `Community Room` (order 1), `Dining Hall` (order 2), `Boiler Room` (order 3), `Exterior & Common Areas` (order 4).
- Labels: `Electrical`, `HVAC`, `Plumbing`, `Inspection`, `Safety`, `Deferred`.
- Tasks (seed; due dates in January):
  - `Replace flickering ceiling lights in community room` — section Community Room, priority 2, labels [Electrical], due Jan 20.
  - `Repair dining-hall thermostat` — section Dining Hall, priority 3, labels [HVAC], due Jan 10.
  - `Annual boiler inspection` — section Boiler Room, priority 1, labels [Inspection, Safety], due Jan 15.
  - `Fix leaky faucet in community-room kitchen` — Community Room, priority 2, labels [Plumbing], due Jan 25.
  - `Replace dining-hall exit-sign battery` — Dining Hall, priority 2, labels [Safety], due Jan 5.
  - `Check boiler pressure gauge and log reading` — Boiler Room, priority 1, labels [Inspection], due Jan 8.
  - `Repair exterior door hinge at east entrance` — Exterior & Common Areas, priority 3, labels [Deferred], due Jan 30.
- Seed comment on `Annual boiler inspection`: content `Walkthrough 01/03: pressure reading low; book certified inspection before Jan 15.` (posted_at in seed history).

# 7. Response Examples

Verbatim response bodies from the Todoist REST API v2 OpenAPI 3.1.0 spec (which reproduces `developer.todoist.com/rest/v2/` examples).

**GET /projects → 200**
```json
[
  {
    "id": "220474322",
    "name": "Inbox",
    "comment_count": 10,
    "order": 0,
    "color": "grey",
    "is_shared": false,
    "is_favorite": false,
    "is_inbox_project": true,
    "is_team_inbox": false,
    "view_style": "list",
    "url": "https://todoist.com/showProject?id=220474322",
    "parent_id": null
  }
]
```

**POST /projects (create) → 200**
```json
{
  "id": "2203306141",
  "name": "Shopping List",
  "comment_count": 0,
  "color": "charcoal",
  "is_shared": false,
  "order": 1,
  "is_favorite": true,
  "is_inbox_project": true,
  "is_team_inbox": false,
  "view_style": "list",
  "url": "https://todoist.com/showProject?id=2203306141",
  "parent_id": null
}
```

**GET /sections → 200**
```json
[
  { "id": "7025", "project_id": "2203306141", "order": 1, "name": "Groceries" }
]
```

**GET /tasks → 200**
```json
[
  {
    "creator_id": "2671355",
    "created_at": "2019-12-11T22:36:50.000000Z",
    "assignee_id": "2671362",
    "assigner_id": "2671355",
    "comment_count": 10,
    "is_completed": false,
    "content": "Buy Milk",
    "description": "",
    "due": {
      "date": "2016-09-01",
      "is_recurring": false,
      "datetime": "2016-09-01T12:00:00.000000Z",
      "string": "tomorrow at 12",
      "timezone": "Europe/Moscow"
    },
    "duration": null,
    "id": "2995104339",
    "labels": ["Food", "Shopping"],
    "order": 1,
    "priority": 1,
    "project_id": "2203306141",
    "section_id": "7025",
    "parent_id": "2995104589",
    "url": "https://todoist.com/showTask?id=2995104339"
  }
]
```

**POST /tasks (create) → 200** (request body example: `content: "Buy Milk"`, `project_id: "2203306141"`, `labels: ["Shopping", "Urgent"]`, `priority: 4`, `due_string: "tomorrow at 12"`)
```json
{
  "creator_id": "2671355",
  "created_at": "2019-12-11T22:36:50.000000Z",
  "assignee_id": null,
  "assigner_id": null,
  "comment_count": 0,
  "is_completed": false,
  "content": "Buy Milk",
  "description": "",
  "due": {
    "date": "2016-09-01",
    "is_recurring": false,
    "datetime": "2016-09-01T12:00:00.000000Z",
    "string": "tomorrow at 12",
    "timezone": "Europe/Moscow"
  },
  "duration": null,
  "id": "2995104339",
  "labels": [],
  "order": 1,
  "priority": 4,
  "project_id": "2203306141",
  "section_id": null,
  "parent_id": null,
  "url": "https://todoist.com/showTask?id=2995104339"
}
```

**POST /tasks/{taskId} (update) → 200** (request: `content: "Buy Coffee"`, `labels: ["Office", "Urgent"]`, `priority: 2`, `due_string: "tomorrow at 9 AM"`)
```json
{
  "creator_id": "2671355",
  "created_at": "2019-12-11T22:36:50.000000Z",
  "assignee_id": "2671362",
  "assigner_id": "2671355",
  "comment_count": 10,
  "is_completed": false,
  "content": "Buy Coffee",
  "description": "",
  "due": {
    "date": "2016-09-01",
    "is_recurring": false,
    "datetime": "2016-09-01T12:00:00.000000Z",
    "string": "tomorrow at 12",
    "timezone": "Europe/Moscow"
  },
  "duration": null,
  "id": "2995104339",
  "labels": ["Food", "Shopping"],
  "order": 1,
  "priority": 1,
  "project_id": "2203306141",
  "section_id": "7025",
  "parent_id": "2995104589",
  "url": "https://todoist.com/showTask?id=2995104339"
}
```

**GET /comments → 200**
```json
[
  {
    "content": "Need one bottle of milk",
    "id": "2992679862",
    "posted_at": "2016-09-22T07:00:00.000000Z",
    "project_id": null,
    "task_id": "2995104339",
    "attachment": {
      "file_name": "File.pdf",
      "file_type": "application/pdf",
      "file_url": "https://cdn-domain.tld/path/to/file.pdf",
      "resource_type": "file"
    }
  }
]
```

**POST /comments → 200**
```json
{
  "content": "Need one bottle of milk",
  "id": "2992679862",
  "posted_at": "2016-09-22T07:00:00.000000Z",
  "project_id": null,
  "task_id": "2995104339",
  "attachment": {
    "file_name": "File.pdf",
    "file_type": "application/pdf",
    "file_url": "https://s3.amazonaws.com/domorebetter/Todoist+Setup+Guide.pdf",
    "resource_type": "file"
  }
}
```

**GET /labels → 200**
```json
[
  { "id": "2156154810", "name": "Food", "color": "charcoal", "order": 1, "is_favorite": false }
]
```

**POST /labels → 200**
```json
{
  "id": "2156154810",
  "name": "Food",
  "color": "charcoal",
  "order": 1,
  "is_favorite": false
}
```

**Error response (rate limit / 429-family)** — body fields `error`, `error_code`, `error_tag`, `error_extra`; verbatim example from `Doist/todoist-cli#326` (a `400` returned after the CLI hit a rate condition), showing `error_code: 42` and `error_extra.retry_after`:
```json
{
  "error_code": 42,
  "error_extra": { "event_id": "397d22e72c424083898861299532961f", "retry_after": 2 },
  "error_tag": "RATE_LIMIT_EXCEEDED",
  "error": "Too many requests"
}
```
(HTTP statuses per the official docs: 400 Bad Request, 401 Unauthorized, 403 Forbidden, 404 Not Found, 429 Too Many Requests, 500 Internal Server Error; the docs note rate-limit headers may be returned on other API errors as well, and `429` carries `Retry-After`.)

**Illustrative walkthrough instance** (built from the verbatim Task schema + seed data; demonstrates the January boiler-inspection item as returned by `GET /tasks`):
```json
{
  "creator_id": "2671355",
  "created_at": "2025-01-03T16:40:00.000000Z",
  "assignee_id": null,
  "assigner_id": null,
  "comment_count": 1,
  "is_completed": false,
  "content": "Annual boiler inspection",
  "description": "Book certified inspection; walkthrough flagged low pressure reading.",
  "due": {
    "date": "2025-01-15",
    "is_recurring": false,
    "datetime": null,
    "string": "January 15",
    "timezone": null
  },
  "duration": null,
  "id": "2996104340",
  "labels": ["Inspection", "Safety"],
  "order": 1,
  "priority": 1,
  "project_id": "2203306142",
  "section_id": "7027",
  "parent_id": null,
  "url": "https://todoist.com/showTask?id=2996104340"
}
```