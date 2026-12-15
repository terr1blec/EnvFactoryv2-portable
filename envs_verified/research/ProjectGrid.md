## 1. Direction

ProjectGrid — the delivery coordinator's engagement plan grid: rows keyed by engagement code + task key, plan values, transcribed evidence citations and a change-note destination thread, written only as new numbered row versions under a required base version, so a stale base (the client's quoted v2 while the grid stands at v3) is refused atomically and visibly. It adds the missing "plan of record" member to ProjectOffice: no existing member holds a per-row numbered plan version that peers cite by number.

## 2. Overview

**Operator:** the delivery coordinator (Nia Okafor) at Ridgeline Project Office, Fort Collins, Colorado; America/Denver (MDT, UTC‑6), opening instant 2026‑07‑20T15:00:00Z (09:00 local).

**Connected workflows (one system, one signed-in operator):**
1. *Plan-grid correction under version control.* The correspondence coordinator reads the client's 2026‑07‑20 07:38 MDT plan-review note from K. Duarte (Tamarack Utilities project controls), which quotes her Friday printout "plan row v2, Sprint 11, due 24 July" and asks for the change note to sit under the steering decision thread. The coordinator reads the MP‑2026 grid, finds row MP‑148 at version 3 (Sprint 11 / 2026‑07‑24 / METER, ACTIVE), attempts an update on base v2 → refused as a stale version with the current version returned and no column changed; re-reads, then applies one versioned update on base v3 (list Sprint 12, due 2026‑07‑31, METER, High, citations D‑7 + filed document version + TaskBoard readback, change-note destination = D‑7 thread) → row version 4. The team lead then replies inside the D‑7 thread naming version 4 (ChannelDesk owns that message; ProjectGrid does not post).
2. *Suspension path.* If TAM‑SC‑014 is withdrawn pending finance sign‑off, the coordinator writes version 4 keeping Sprint 11 / 2026‑07‑24 with plan status SUSPENDED, citing the withdrawal message instead of an approved date change.

**Scope once:** grids, plan rows, row versions, refusals and plan status. **Explicitly excluded:** moving cards, filing documents, changing decision standing, posting messages, sending mail, publishing wiki versions, booking meetings — all peer-owned; ProjectGrid stores the operator's transcription of those facts as claims only.

**Source grounding and its limit.** No vendor product was supplied for ProjectGrid, and no public API specification for a per-row monotonically numbered, base-version-guarded plan grid was verifiable in this run — the row-version model is a **simulator-local adaptation**, not any vendor's endpoint. What *is* documented and transferable is the optimistic-concurrency contract it adapts: Google Sheets API v4 `spreadsheets.batchUpdate` and Google Docs API v1 `documents.batchUpdate` both expose a `WriteControl` message whose `requiredRevisionId` is documented to make the request fail (400 bad request) with no changes applied when the supplied revision is not the current one; and RFC 9110 §13.1.1 defines the same refusal shape at HTTP level (`If-Match` with a non-matching validator → 412 Precondition Failed, request not performed). Real grid products examined from knowledge (Airtable records API, Smartsheet, Google Sheets values API, Microsoft Planner, Jira/Asana task writes) expose no per-row numbered version that a third party cites by number; that numbering is the local design the ecosystem brief already fixed.

## 3. Entities

**PlanGrid** — one grid per engagement; the container that scopes rows and is resolved from the engagement code the operator carries.
- `grid_id`, `engagement_code` (e.g. `MP-2026`, the shared handle), `name` (`"MP-2026 Delivery"`), `client_name`/`engagement_name` (Tamarack Utilities / Meter Portal Rollout), `row_count`, `created_at`.
- A grid exists per engagement, including engagements other than MP‑2026; storing other engagements' rows is what makes `engagement_code + task_key` the row key rather than `task_key` alone. (Shared fact, fixed by the brief.)

**PlanRow** — one planned task, engagement-scoped; owns its current version number and its current plan values.
- Identity: `engagement_code` + `task_key` (`MP-148`). Row key alone is **not** unique; a lookup supplying only `task_key` must not resolve to a row.
- Plan values (all carried, never re-derived): `workstream` (closed shared set `METER|BILL|PORTAL`), `list_name` (the board's list name carried verbatim — `Sprint 11`, `Sprint 12`, also `Intake`, `Client review`, `Done` in the shared board catalogue; ProjectGrid does not own board lists), `planned_due_date` (**America/Denver calendar date**, `YYYY-MM-DD` — `2026-07-24` / `2026-07-31`; not an instant, never timezone-shifted), `client_impact` (closed shared set `High|Medium|Low`), `plan_status` (only `ACTIVE` and `SUSPENDED` are evidenced; no other status is grounded, so Draft must not invent one), `change_note` (short operator text describing the change).
- Citation set and destination (operator transcriptions; see State & Rules for their claim status):
  - `decision_reference` (`D-7`), `decision_date` (`2026-07-16` calendar date);
  - `document_reference` (the FileRoom document reference for the filed TAM‑SC‑014 letter, **document version 1** — a peer-owned string transcribed verbatim, not an assertion that FileRoom authorised anything);
  - `board_readback` (`task_key`, `list_name`, `planned_due_date`, plus the citations the card carries: decision reference and document reference) — the TaskBoard card state the coordinator read;
  - `change_note_thread` (`channel_id`, `thread_parent_message_ts`) — the D‑7 decision message in `#tamarack-meter-portal`; stored only, never posted to.
- Timestamps: `recorded_at`/`created_at` as instants (UTC) rendered in America/Denver; `row_version` is ProjectGrid's own integer.

**PlanRowVersion** — immutable numbered snapshot of one row's plan values, citations, destination and note.
- `engagement_code`, `task_key`, `version_number` (1..n, monotonic per row, +1 per successful write), `change_type` (`VALUE_CHANGE` | `NOTE_ONLY` — the opening version 3 is a note-only correction recorded 2026‑07‑17 16:22 MDT), full value snapshot, `change_note`, `author` (delivery coordinator), `recorded_at`.
- Versions 1–3 stay readable after version 4 exists. Row version numbers are **not** TaskBoard activity entries and **not** WikiSpace page version numbers.

**RowHistoryEvent** — append-only row trail that makes refusals visible alongside successful writes.
- `event_id`, `engagement_code`, `task_key`, `event_type` (`VERSION_APPLIED` | `UPDATE_REFUSED` | `ROW_CREATED` / status change, to be settled by Draft), `occurred_at`, `actor`, `attempted_base_version`, `current_version_at_event`, `refusal_reason` (`STALE_BASE_VERSION`, unknown row, invalid value), `resulting_version_number`.
- A refusal event **consumes no version number** and changes no column.

**OperatorContext** — read-only desk context: signed-in delivery coordinator identity, office + time zone, current instant, and the closed catalogues (workstreams, client impacts, plan statuses) plus the grids the operator can reach.

## 4. Tools

Capability descriptions; local names, signatures and envelopes are Draft's.

- **Discover grids.** Given an engagement code (or name fragment such as "MP‑2026 Delivery"), return the grid(s) with `grid_id`, `engagement_code`, `name`, `row_count`. Engagement-scoped or name-scoped; never an unpaged dump of every grid. *Precondition:* operator must already hold the engagement code from the mail/board.
- **Read rows for an engagement.** `list_rows(engagement_code, [list_name], [workstream], [plan_status], limit/cursor)` → each row's `task_key`, current `row_version`, plan values, citations, change-note destination. Engagement code is required (refuse an unscoped call): this is how the coordinator finds MP‑148 at version 3 / Sprint 11 / 2026‑07‑24 / METER / ACTIVE, and how the write is verified afterwards.
- **Read one row.** `get_row(engagement_code, task_key)` → current version number, values, citations, destination thread, `plan_status`, plus an index of readable versions and refusal events. Refuses when the pair does not match a row (no fallback lookup by task key alone). This is the readback the D‑7 reply quote and later operators check; it is where the stale-refusal history is observable.
- **Read a specific version.** `get_row_version(engagement_code, task_key, version_number)` → frozen values/note/recorded_at of e.g. v1, v2 or v3 after v4 exists; refusal if the number does not exist.
- **Read the row trail.** `list_row_history(engagement_code, task_key, [event_type], limit/cursor)` → version-applied and update-refused events in order, with attempted base version and current version at the time; supports the "the refusal remains visible" and "stale v2 attempt followed by the applied version" outcomes.
- **Apply a versioned row update.** `apply_row_update(engagement_code, task_key, base_version, ...)` with required new plan values (`workstream`, `list_name`, `planned_due_date`, `client_impact`, `plan_status`), optional/partial citation fields (decision reference + date, document reference + version, board readback), `change_note_thread` (`channel_id`, `thread_parent_message_ts`), and `change_note`. Effects and exceptions:
  - *Required:* `base_version` is mandatory; there is no "force" or "latest" mode and no unversioned edit path.
  - *Success:* writes exactly one new `version_number = base_version + 1` with the complete snapshot, returns the new version and the applied values; the base version must equal the row's current version at commit time.
  - *Refusal — stale base:* returns the row's **current** version and changes **no column**, appending one refusal event (`attempted_base_version`, `current_version`, `occurred_at`). The v2 attempt in the opening scenario must fail this way.
  - *Refusal — unknown row:* `engagement_code + task_key` not found (including the case where MP‑148 exists under a different engagement).
  - *Refusal — invalid value:* workstream/client-impact/plan-status outside the closed sets, or a future/malformed date; no version written.
  - *Atomicity:* a refusal never partially applies (no half-updated citation set).
- **Read desk context.** Operator identity, clock, time zone, closed catalogues, reachable grids — so nothing about codes or instant has to be guessed.
- **Correction path.** Any correction of an applied value, citation or destination is a further `apply_row_update` on the *current* base version; applied versions are immutable and never edited in place.

Omitted deliberately: row creation CRUD for arbitrary columns, delete-row, bulk import, plan-status-only endpoints, and any tool that would write to a peer (no card move, no document filing, no channel post, no mail send).

## 5. State & Rules

**Identity and scope**
- A grid row is identified by `engagement_code` + `task_key`. `MP-148` alone is ambiguous because the grid holds rows for other engagements; any tool given only a task key must refuse rather than pick a row.
- `MP-2026` is the shared engagement handle; ProjectGrid stores it and never re-derives it from a client name.
- Row version numbers are ProjectGrid's own sequence, per row, distinct from TaskBoard activity entries and WikiSpace page versions; nothing in ProjectGrid may read a wiki `version` or a board activity id as a row version.

**Opening state (fixed, not to be altered by the report)**
- Grid "MP‑2026 Delivery" (engagement MP‑2026) holds row MP‑148 at **row version 3**: workstream METER, list `Sprint 11`, planned due `2026-07-24`, client impact High, plan status `ACTIVE`. Versions 1 and 2 remain readable; version 3 was a **note-only correction recorded 2026‑07‑17 16:22 MDT** (22:22Z) — a change to the note, not to any plan column.
- No update has been attempted at 2026‑07‑20T15:00:00Z; no refusal event exists yet; the client note and the "reply under D‑7 names no row version" facts are peer-side and fixed elsewhere.

**Versioning and refusal (core rule)**
- Every write names a required base version and succeeds only if it equals the row's current version; the success produces `base+1`. This adapts the documented revision-guard semantics of Google Sheets/Docs `WriteControl.requiredRevisionId` and RFC 9110 `If-Match` → 412: mismatch means not processed, nothing applied.
- A stale-base refusal is **atomic and observable**: no column changes, no version number consumed, the row's current version is returned to the caller, and a refusal record stays in the row history permanently. The record is a history event, not a version.
- A refused client-quoted version is a *claim*, not state: the client's "plan row v2" reflects her 2026‑07‑17 printout; the coordinator must re-read the row after a refusal and base the next attempt on the version the grid returned (v3 here, v4 if another note-only correction intervenes, in which case the base-3 write is refused identically).
- Re-applying an already-applied write with the same base version is refused as stale (base 3 after success is no longer current) — duplicate applications cannot double-version a row.

**Citations are claims (no peer authority)**
- The decision reference (`D-7`), the filed document reference and version, and the TaskBoard readback are transcribed verbatim from peer readback/mail. ProjectGrid stores them; it does **not** verify them, and a stored citation is not proof that ChannelDesk, FileRoom or TaskBoard authorised anything.
- ProjectGrid never moves a card, files a document, changes a decision standing or posts a message. It cannot create, edit or deliver a peer record, so it cannot manufacture the evidence it cites.
- `change_note_thread` is a stored destination only. The rule that the note must sit under the D‑7 message (and that a top-level post must be tombstoned and reposted as a reply) is enforced in ChannelDesk, not here; ProjectGrid only records the required thread so the team lead knows the destination.

**Values and dates**
- `list_name` is the board's list name carried unchanged (`Sprint 11`, `Sprint 12`); ProjectGrid does not rename, renumber or re-map list membership, and does not own the board list catalogue.
- `planned_due_date` is an America/Denver **calendar date**; `2026-07-24 → 2026-07-31` and the decision date `2026-07-16`, letter date `2026-07-17`, effective date `2026-07-20` are dates, never instants and never UTC-shifted. `recorded_at` instants are stored in UTC and rendered MDT.
- Shared closed sets validated locally: workstreams `METER/BILL/PORTAL`; client impact `High/Medium/Low`. Decision states `APPROVED/SUSPENDED/WITHDRAWN` belong to ChannelDesk's decision record — ProjectGrid must not copy a decision state into `plan_status`; `plan_status` has only the evidenced `ACTIVE` and `SUSPENDED`.

**Lifecycle and correction**
- Normal advance: ACTIVE + base version n → new version n+1 with new list/date and citations (the completed workflow: v3 → v4, Sprint 12 / 2026‑07‑31).
- Suspension path: `plan_status` = `SUSPENDED` with the **held** values (Sprint 11 / 2026‑07‑24) and the withdrawal message cited in place of an approved date change; the row is not re-dated. No terminal/archived status is evidenced; Draft should not add one.
- Correction of a wrong value, wrong citation, wrong document version or wrong destination thread = a fresh version on the current base; earlier versions stay readable and no applied version is rewritten. Immutable stored evidence is retired by superseding it in a later version, never by editing history.
- Mistaken reference/time inputs (wrong task key under another engagement, a wiki version or board activity id typed as a base version, a quoted client version used as base) all resolve to a refusal with the current version returned — never a silent coercion.

**Authorization note (shared brief)**
- Only the delivery coordinator writes a grid row or plan status; only the team lead posts in the channel; only the correspondence coordinator reads and preserves client mail. ProjectGrid exposes only the grid-write surface to its one signed-in operator and has no channel or mail surface to misuse.
- Unresolved for Draft: whether the refusal history and version history are one stream or two, ID formats, pagination, and whether `client_quoted_version` is persisted as local audit metadata (the brief only requires that the refusal record the attempted base version).

## 6. Reference Data

| Catalogue | Representative entries | Needed by |
|---|---|---|
| Workstreams (shared closed set) | `METER`, `BILL`, `PORTAL` | row read/update validation; MP‑148 stays `METER` |
| Client impact (shared closed set) | `High`, `Medium`, `Low` | row read/update validation; MP‑148 stays `High` |
| Plan status (local; only evidenced values) | `ACTIVE` (opening), `SUSPENDED` (alternate path) | status on every row version |
| List names carried from the board (TaskBoard-owned strings, not a ProjectGrid catalogue) | `Intake`, `Sprint 11`, `Sprint 12`, `Client review`, `Done` | `list_name` value on a row; `Sprint 11 → Sprint 12` is a carried string change |
| Change types (local) | `VALUE_CHANGE`, `NOTE_ONLY` | version 3 opening note-only correction; version 4 value change |
| Refusal reasons (local) | `STALE_BASE_VERSION`, row-not-found, invalid-value | refusal events |

Prerequisite data ProjectGrid needs reachable (Draft's choice of names/ids): the MP‑2026 grid "MP‑2026 Delivery" with the MP‑148 row at v3 plus its v1/v2 history, and **at least one row of another engagement** so the engagement+task-key scoping is exercised. Peer values are transcribed strings, not lookups: the FileRoom `document_reference` (document version 1 of TAM‑SC‑014), the ChannelDesk `channel_id` and D‑7 message `ts`, and the TaskBoard card readback. Their legitimate arrival path is always the operator carrying them from the peer readback or the client mail into the row update — ProjectGrid has no integration and must not fabricate reference formats; if a peer reference format is unknown, it is stored as an opaque string.

Mail-side facts used by this member (row identity, quoted client version v2, required destination thread) arrive only as operator input; no attachment, no letter reference, and no scope change come from the 07:38 note.

## 7. Response Examples

No verified source response shapes exist for ProjectGrid. It has no vendor product and no public API specification was verifiable in this run, so this section records only the documented behaviour of the optimistic-concurrency pattern it adapts, and leaves local record, list, version-history, refusal and pagination JSON entirely to Draft.

- **Google Sheets API v4 `spreadsheets.batchUpdate` / Google Docs API v1 `documents.batchUpdate` — `WriteControl.requiredRevisionId`** (documented in each API's request-body reference): the supplied revision must be the document's latest; otherwise the request is not processed, the call fails with a 400 bad request error and **no changes are applied**. Documented detail reproduced here as behaviour, not as a payload — I did not verify the exact error body, `error.status` string, or whether every surface returns the same envelope, so no Google JSON is quoted.
- **RFC 9110 (HTTP Semantics) §13.1.1 `If-Match`** — a precondition that fails when no current representation's validator matches, in which case §15.5.13 `412 Precondition Failed` applies and the request method is not performed; §8.8.3 defines the entity-tag validator this needs. This grounds "refuse the stale version, change nothing, and tell the caller the current state" as a real, standard refusal shape.
- **Documented absence:** Airtable (records update), Smartsheet (row update), Google Sheets values API and Microsoft Planner task writes expose no per-row monotonically numbered version, and no third-party-citable row version handle, so the MP‑148 "row version 3 → 4" handle is a **simulator-local signature**. Consequence for Draft: Version 4's readback (values, citations, destination thread, `recorded_at`) and the refusal shape (current version returned, `attempted_base_version`, no column changed) must be defined locally from Entities and State & Rules above, in the same house style as MailDesk/FileRoom/TaskBoard references, without borrowing a vendor envelope.