# LabelerModerationDesk — Community Labeling-Service Moderation Desk (AT Protocol / Bluesky Ozone)

## 1. Direction

**LabelerModerationDesk** is the operations desk of a single independent atproto **labeler service** ("stackable moderation" provider). It fills the **social_media** domain gap — the only major uncovered domain in the catalogue — and reproduces the real **Ozone / `tools.ozone.*` report-centric moderation workflow** over the AT Protocol: report intake, deterministic queue routing, moderator assignment, escalation, activity-logged closure, subject actions (labels, takedowns, mutes, tags, priority), appeals, and public label distribution.

Unlike every existing environment, the desk's *outbound* artifact is a cryptographically signed public label stream consumed by subscribing apps, while its *inbound* ledger is user-filed reports — a two-sided ledger with a full per-report audit trail.

## 2. Overview

The desk owns one labeler service identity (`did:plc:…`, service endpoint `#atproto_labeler`) whose declaration record (`app.bsky.labeler.service`) publishes the label values it is allowed to issue and the report reasons/subject types it accepts. Users subscribed to the labeler file **reports** against **subjects** — an account (a `did:`) or a record (an `at://` URI + CID). Each report becomes a first-class entity with its own lifecycle (`open → queued → assigned → escalated → closed`), is deterministically routed into a **queue**, assigned to a **moderator**, and resolved either by *closing without action* or by *emitting a moderation action* (label, takedown, mute, comment, tag, priority score, appeal resolution) that simultaneously targets the reports which prompted it. Every transition writes a **report activity** row; every subject-level action writes a **moderation event** row and mutates the subject's aggregate **subject status** (`reviewOpen / reviewEscalated / reviewClosed / reviewNone`, `takendown`, `appealed`, strikes, mutes). Labels issued become signed `com.atproto.label` objects, distributable via `com.atproto.label.queryLabels` / `subscribeLabels`.

Core entity relations: `labeler_service 1—N queue 1—N report N—1 subject_status`; `report 1—N report_activity`; `subject_status 1—N moderation_event`; `moderation_event N—N label` (an emitted label event produces/negates labels); `moderator N—N queue` (queue assignments) and `moderator 1—N report` (report assignments).

## 3. Entities

Field names are given in `snake_case` for this environment; the **wire name** is the canonical atproto/Lexicon name and must be used on the JSON boundary. Source: Lexicon JSON files in `bluesky-social/atproto/lexicons/`.

### 3.1 `labeler_service`
Purpose: the desk's own identity and declared scope. Source: `lexicons/app/bsky/labeler/service.json`, `lexicons/app/bsky/labeler/defs.json#labelerViewDetailed`.

| field (wire) | type | constraints | default | description |
|---|---|---|---|---|
| `did` | string (did) | required, immutable | — | Labeler service identity; also the `src` of every label. |
| `handle` | string (handle) | required | — | Public handle of the labeler account. |
| `service_endpoint` | string (uri) | from DID doc `#atproto_labeler` | — | Base URL of the labeler's HTTP service. |
| `policies` | ref `labelerPolicies` | required | — | `{label_values[], label_value_definitions[]}` — the values this labeler may publish. |
| `reason_types` | array of reason NSIDs | optional; absent = all allowed (distinct from empty) | — | Report reasons in scope for this service. |
| `subject_types` | array of `account\|record\|chat` | optional | — | Subject types accepted in reports. |
| `subject_collections` | array of NSIDs | optional; absent = any collection | — | Record collections accepted, e.g. `app.bsky.feed.post`. |
| `created_at` | string (datetime) | required | — | Declaration record timestamp. |

### 3.2 `report`
Purpose: one inbound user report with its own lifecycle. Source: `lexicons/tools/ozone/report/defs.json#reportView`.

Required: `id`, `event_id`, `status`, `subject`, `report_type`, `reported_by`, `reporter`, `created_at`.

| field (wire) | type | constraints | default | description |
|---|---|---|---|---|
| `id` | integer | required, PK | — | Report ID. |
| `event_id` | integer | required | — | ID of the moderation event that created this report. |
| `status` | string | required; one of `open`, `closed`, `escalated`, `queued`, `assigned` | `open` | Current report status. |
| `subject` | ref `subjectView` | required | — | The reported subject with full details. |
| `report_type` | ref `reasonType` | required | — | Report reason NSID. |
| `reported_by` | string (did) | required | — | DID of the reporting user. |
| `reporter` | ref `subjectView` | required | — | Full subject view of the reporter account. |
| `comment` | string | optional | — | Reporter's free-text comment. |
| `created_at` | string (datetime) | required | — | When the report was created. |
| `updated_at` | string (datetime) | optional | — | Last update. |
| `queued_at` | string (datetime) | optional | — | When routed to its current queue. |
| `action_event_ids` | array of integer | sorted DESC | — | Moderation event IDs actioned against this report. |
| `actions` | array of `modEventView` | optional | — | Expanded action events. |
| `action_note` | string | optional | — | Note sent to reporter when the report was actioned. |
| `subject_status` | ref `subjectStatusView` | optional | — | Current subject status. |
| `related_report_count` | integer | optional | — | Other pending reports on the same subject. |
| `assignment` | ref `reportAssignment` | optional | — | `{did, moderator, assigned_at}`. |
| `queue` | ref `queueView` | optional | — | Queue this report is routed to. |
| `is_muted` | boolean | optional | false | True if the reporter was muted or the subject was muted when the report was created. |
| `is_automated` | boolean | optional | `false` | True if emitted by automated tooling. |

### 3.3 `subject`
Purpose: what a report is about and what actions take effect upon. Source: `tools.ozone.moderation.defs#subjectView`; Ozone user guide ("Concepts": subjects are accounts or pieces of content; a profile record is a distinct subject from the account).

| field | type | constraints | description |
|---|---|---|---|
| `type` | string | `account`, `record`, `chat` (`com.atproto.moderation.defs#subjectType`) | Subject kind. |
| `subject` | string | `did:` for account, `at://…` for record | Subject identifier. |
| `cid` | string (cid) | required for record subjects | Specific record version. |
| `status` | ref `subjectStatusView` | optional | Aggregate moderation status. |
| `repo` / `record` / `profile` | refs | optional | Rendered detail for the author repo and target record. |

### 3.4 `subject_status`
Purpose: the aggregate, per-subject moderation state machine. Source: `tools.ozone.moderation.defs#subjectStatusView`. Required: `id`, `subject`, `created_at`, `updated_at`, `review_state`.

| field (wire) | type | constraints | description |
|---|---|---|---|
| `id` | integer | required | Status row ID. |
| `subject` | union | required | `repoRef` (account) or `strongRef` (record) or chat refs. |
| `hosting` | union | optional | `accountHosting` / `recordHosting`. |
| `subject_repo_handle` | string | optional | Handle of the authoring repo. |
| `created_at` | datetime | required | First moderation event on the subject. |
| `updated_at` | datetime | required | Last status update. |
| `review_state` | ref `subjectReviewState` | required | `reviewOpen` / `reviewEscalated` / `reviewClosed` / `reviewNone`. |
| `comment` | string | optional | Sticky comment on the subject. |
| `priority_score` | integer | 0–100, higher = higher priority | Triage priority. |
| `mute_until` | datetime | optional | Subject mute expiry. |
| `mute_reporting_until` | datetime | optional | Reporter-mute expiry. |
| `last_reviewed_by` / `last_reviewed_at` | did / datetime | optional | Last moderator review. |
| `last_reported_at` | datetime | optional | Last inbound report. |
| `last_appealed_at` | datetime | optional | When the author appealed. |
| `takendown` | boolean | optional | Currently taken down. |
| `appealed` | boolean | optional | True = an action was appealed; False = last appeal resolved. |
| `suspend_until` | datetime | optional | Takedown auto-expiry (from `durationInHours`). |
| `tags` | array of string | optional | Team-visible internal tags. |
| `account_stats` | ref `accountStats` | optional | `{reportCount, appealCount, suspendCount, escalateCount, takedownCount}`. |
| `records_stats` | ref `recordsStats` | optional | `{totalReports, reportedCount, escalatedCount, appealedCount, subjectCount, pendingCount, processedCount, takendownCount}`. |
| `account_strike` | ref `accountStrike` | optional | `{activeStrikeCount, totalStrikeCount, firstStrikeAt, lastStrikeAt}`. |

### 3.5 `moderation_event`
Purpose: the append-only subject action ledger. Source: `tools.ozone.moderation.defs#modEventView`. Required: `id`, `event`, `subject`, `subject_blob_cids`, `created_by`, `created_at`.

| field (wire) | type | constraints | description |
|---|---|---|---|
| `id` | integer | required, monotonic | Event ID (also referenced by `report.action_event_ids`). |
| `event` | union of `modEvent*` | required | Action payload; see ModEvent Payloads below. |
| `subject` | union | required | `com.atproto.admin.defs#repoRef` or `com.atproto.repo.strongRef`. |
| `subject_blob_cids` | array of string | required (may be empty) | Blobs attached to the event. |
| `created_by` | string (did) | required | Acting moderator or service DID (automated). |
| `created_at` | datetime | required | Event timestamp. |
| `creator_handle` / `subject_handle` | string | optional | Hydrated handles. |
| `mod_tool` | ref `modTool` | optional | Tool that emitted the event (e.g. `{"name":"Ozone"}`). |

**ModEvent Payloads** (union members, all from `tools.ozone.moderation.defs`):

| `$type` | key fields (verbatim) |
|---|---|
| `modEventLabel` | `createLabelVals[]`, `negateLabelVals[]` (both required), `comment`, `durationInHours` (applies to added labels only) |
| `modEventTakedown` | `comment`, `durationInHours`, `acknowledgeAccountSubjects`, `policies[]` (maxLength 5), `severityLevel`, `targetServices[]` (`appview`,`pds`), `strikeCount`, `strikeExpiresAt` |
| `modEventReverseTakedown` | `comment`, `policies[]`, `severityLevel`, `strikeCount` (subtracted) |
| `modEventResolveAppeal` | `comment` (required to describe resolution) |
| `modEventComment` | `comment`, `sticky` (empty comment clears sticky) |
| `modEventReport` | `reportType` (required), `comment`, `isReporterMuted` |
| `modEventAcknowledge` | `comment`, `acknowledgeAccountSubjects` |
| `modEventEscalate` | `comment` |
| `modEventMute` | `durationInHours` (required), `comment` |
| `modEventUnmute` | `comment` |
| `modEventMuteReporter` | `durationInHours` (falsy = permanent), `comment` |
| `modEventUnmuteReporter` | `comment` |
| `modEventTag` | `add[]`, `remove[]` (both required), `comment`, `durationInHours` |
| `modEventPriorityScore` | `score` (required, 0–100), `comment` |
| `modEventEmail` | `subjectLine` (required), `content`, `comment`, `policies[]`, `severityLevel`, `strikeCount`, `strikeExpiresAt`, `isDelivered` |
| `modEventDivert` | `comment` (infra-only) |
| `scheduleTakedownEvent` / `cancelScheduledTakedownEvent` | `executeAt` / `executeAfter` / `executeUntil`; `comment` |
| `accountEvent` | `active` (required), `status` ∈ `unknown,deactivated,deleted,takendown,suspended,tombstoned` (automod firehose) |
| `identityEvent` | `timestamp` (required), `handle`, `pdsHost`, `tombstone` |
| `recordEvent` | `timestamp`, `op` ∈ `create,update,delete`, `cid` |
| `ageAssuranceEvent` / `ageAssuranceOverrideEvent` / `ageAssurancePurgeEvent` / `revokeAccountCredentialsEvent` | age-assurance and credential-revocation events |

### 3.6 `report_activity`
Purpose: per-report audit trail. Source: `tools.ozone.report/defs.json#reportActivityView`. Required: `id`, `report_id`, `activity`, `is_automated`, `created_by`, `created_at`.

| field (wire) | type | constraints | description |
|---|---|---|---|
| `id` | integer | required | Activity ID. |
| `report_id` | integer | required | Owning report. |
| `activity` | union | required | `queueActivity`, `assignmentActivity`, `escalationActivity`, `closeActivity`, `reopenActivity`, `noteActivity`. Each of the first five carries `previousStatus` (auto-populated from the report row, not required in input); `reopenActivity` is "Only valid when the report is in 'closed' status". |
| `internal_note` | string | optional | Moderator-only note; not visible to reporters. |
| `public_note` | string | optional | Note potentially visible to the reporter. |
| `meta` | unknown (JSON) | optional | Loose metadata, e.g. `assignmentId`. |
| `is_automated` | boolean | required | True when created by an automated process (e.g. queue router). |
| `created_by` | string (did) | required | Actor DID, or the service DID for automated activities. |
| `moderator` | ref `team.defs#member` | optional | Hydrated moderator. |
| `report` | ref `reportView` | optional | Hydrated report. |
| `created_at` | datetime | required | Timestamp. |

### 3.7 `queue`
Purpose: deterministic routing + ownership scope. Source: `lexicons/tools/ozone/queue/defs.json#queueView`. Required: `id`, `name`, `created_by`, `created_at`, `updated_at`, `enabled`, `stats`.

| field (wire) | type | constraints | default | description |
|---|---|---|---|---|
| `id` | integer | required | — | Queue ID. |
| `name` | string | required | — | Display name (e.g. "Spam Posts"). |
| `subject_types` | array | `account`, `record`, `message`, `conversation` | — | Subject types accepted. |
| `collection` | string (nsid) | optional | — | Record collection filter, e.g. `app.bsky.feed.post`. |
| `report_types` | array of NSIDs | **max 25 per queue** (blog) | — | Report reasons accepted. |
| `description` | string | optional | — | Queue description. |
| `recommended_policies` | array of string | optional | — | Policy keys recommended when actioning. |
| `created_by` | string (did) | required | — | Creating moderator. |
| `created_at` / `updated_at` | datetime | required | — | Timestamps. |
| `enabled` | boolean | required | `true` | Active flag; disabled queues receive no new reports. |
| `deleted_at` | datetime | optional | — | Soft-delete marker. |
| `stats` | ref `queueStats` | required | — | See below. |

`queueStats`: `pendingCount` (reports in `open`), `actionedCount` (`closed`), `escalatedCount` (`escalated`), `inboundCount` (last 24h), `actionRate` (percent, absent when `inboundCount` is 0), `avgHandlingTimeSec`, `lastUpdated`.

### 3.8 `label`
Purpose: the desk's public, signed output. Source: `lexicons/com/atproto/label/defs.json#label` + `atproto.com/specs/label`. Required: `src`, `uri`, `val`, `cts`.

| field | type | constraints | description |
|---|---|---|---|
| `ver` | integer | required when transferred between services | Label schema version; currently always `1`. |
| `src` | string (did) | required | Authority that generated the label — must equal this labeler's DID. |
| `uri` | string (uri) | required | `at://` URI for a record, `did:` for an account. |
| `cid` | string (cid) | optional | Pins the label to a specific record version. |
| `val` | string | required, **maxLength 128** | Label value token. |
| `neg` | boolean | optional | `true` negates an earlier label with same `src`+`uri`+`val`. |
| `cts` | string (datetime) | required | Creation timestamp (used to determine which label is current). |
| `exp` | string (datetime) | optional | Expiry; expired labels are not hydrated. |
| `sig` | bytes | required on transfer | DRISL/CBOR + SHA-256 signature, key `#atproto_label` in the DID document. |

### 3.9 `label_value_definition`
Purpose: declares meaning/behavior for a label value. Source: `com.atproto.label.defs#labelValueDefinition`. Required: `identifier`, `severity`, `blurs`, `locales`.

| field | type | constraints | default | description |
|---|---|---|---|---|
| `identifier` | string | `[a-z-]+`, maxLength/maxGraphemes 100 | — | The label value being defined. |
| `severity` | string | `inform` (neutral/informational), `alert` (negative/warning), `none` | — | Visual conveyance. |
| `blurs` | string | `content` (hide all), `media` (hide images/video/audio), `none` | — | What the label hides in UI. |
| `default_setting` | string | `ignore`, `warn`, `hide` | `warn` | Default client setting. |
| `adult_only` | boolean | — | — | Requires adult content enabled to configure. |
| `locales` | array of `{lang, name, description}` | `lang` is a language code; `name` maxGraphemes 64; `description` maxGraphemes 10000 | — | Localized strings. |

### 3.10 `moderator`
Purpose: the desk's team and its role-based permissions. Source: `lexicons/tools/ozone/team/defs.json#member`. Required: `did`, `role`.

| field | type | constraints | description |
|---|---|---|---|
| `did` | string (did) | required | Member identity. |
| `disabled` | boolean | optional | Disabled members cannot act. |
| `profile` | ref `app.bsky.actor.defs#profileViewDetailed` | optional | Hydrated profile. |
| `created_at` / `updated_at` | datetime | optional | Membership timestamps. |
| `last_updated_by` | string | optional | Who last changed the member. |
| `role` | string | `roleAdmin`, `roleModerator`, `roleTriage`, `roleVerifier` | Permission tier. |

### 3.11 `queue_assignment` / `report_assignment`
Purpose: ownership of queues and of individual reports. Source: `tools.ozone.queue.defs#assignmentView` and `tools.ozone.report.defs#assignmentView` / `#reportAssignment`.

| field | type | required | description |
|---|---|---|---|
| `id` | integer | yes | Assignment row ID. |
| `did` | string (did) | yes | Assigned moderator. |
| `moderator` | ref `team.defs#member` | no | Hydrated member. |
| `queue` | ref `queueView` | queue assignments | Queue owned. |
| `report_id` | integer | report assignments | Report assigned. |
| `start_at` | datetime | yes | Assignment start. |
| `end_at` | datetime | no | Assignment end (`null` = active). |

## 4. Tools

30 tools. Source operation namespaces are cited per tool; every tool maps to a verified file in `bluesky-social/atproto/lexicons/` or a documented Ozone workflow.

### Discovery / identification
1. **`get_labeler_profile`** — *use case: configure and scope the desk.* Source: `app.bsky.labeler`/`getServices` returning `labelerViewDetailed`. Params: none. Returns §3.1 (`did`, `handle`, `service_endpoint`, `policies`, `reason_types`, `subject_types`, `subject_collections`). Errors: `ServiceNotFound`. Needed to learn which label values the desk may legally publish.
2. **`get_reference_data`** — *use case: discover valid enum/identifier values before writing.* Returns §6 lookup tables (reason types, label values, label value definitions, policies, severity levels, subject types, collections, roles, report statuses, review states, target services). No source call; aggregates the `knownValues` from the cited lexicons.
3. **`list_moderators`** — *use case: know the team and who may act.* Source: `tools.ozone.team` member listing. Params: `include_disabled` (bool, default `false`). Returns `member[]`.
4. **`update_moderator`** — *use case: change role or disable a member (permission enforcement).* Source: `tools.ozone.team`. Params: `did` (required), `role` (optional), `disabled` (optional). Returns updated `member`. Errors: `MemberNotFound`, `CannotDemoteLastAdmin`.

### Queue management
5. **`list_queues`** — *use case: pick a queue / read backlog.* Source: `tools.ozone.queue` listing. Params: `enabled_only` (bool, default `false`). Returns `queueView[]` with `stats`. *(Queues are created at `/queues` by Admins/Moderation leads — blog.)*
6. **`create_queue`** — *use case: stand up routing.* Params: `name` (required), `report_types` (array of NSIDs, **max 25**), `subject_types` (array), `collection` (optional nsid), `description`, `recommended_policies`. Returns `queueView`. Errors: `TooManyReportTypes` (>25), `InvalidReasonType`, `InvalidCollection`.
7. **`update_queue`** — *use case: re-scope or disable a queue.* Params: `queue_id` (required), plus any of `name`, `report_types`, `subject_types`, `collection`, `description`, `recommended_policies`, `enabled`. Returns `queueView`. Errors: `QueueNotFound`, `TooManyReportTypes`.
8. **`assign_queue_moderator`** — *use case: indicate queue ownership.* Params: `queue_id`, `did`. Returns `queue_assignment`. Errors: `QueueNotFound`, `MemberNotFound`, `AlreadyAssigned`.
9. **`unassign_queue_moderator`** — *recovery: release ownership.* Params: `queue_id`, `did`. Sets `end_at`; returns `queue_assignment`. Errors: `AssignmentNotFound`.

### Report triage
10. **`query_reports`** — *use case: work a queue.* Source: `tools.ozone.report.queryReports`. Params: `status` (array of `open|closed|escalated|queued|assigned`), `queue_id` (int), `report_types` (array of NSIDs, multi-select), `subject_type` (`account|record|chat`), `collection` (nsid; only meaningful when `subject_type=record`), `assignee_did`, `is_muted` (bool), `is_automated` (bool), `sort` (`createdAt|updatedAt`, default `createdAt`), `order` (`asc|desc`, default `desc`), `limit` (1–100, default 50), `cursor`. Returns `{reports: reportView[], cursor?}`.
11. **`get_report`** — *use case: see full triage context for one report.* Source: `tools.ozone.report.getReport`. Params: `report_id`. Returns `reportView` including `actions` (`modEventView[]`), `subject_status`, `assignment`, `queue`, `related_report_count`. Errors: `ReportNotFound`.
12. **`list_report_activities`** — *verify: full audit trail of one report.* Source: `tools.ozone.report.listActivities` (+ `queryActivities` for cross-report scans — see exclusions). Params: `report_id`, `limit`, `cursor`. Returns `{activities: reportActivityView[], cursor?}` in reverse-chronological order.

### Report workflow
13. **`assign_report`** — *use case: claim or hand off a report.* Source: `tools.ozone.report.assignModerator`. Params: `report_id`, `did` (default = acting moderator; "Assign to me"). Sets `status=assigned`, creates `assignmentActivity` + `reportAssignment`. Returns `reportView`. Errors: `ReportNotFound`, `ReportClosed`, `MemberNotFound`.
14. **`unassign_report`** — *recovery: put a report back in the pool.* Source: `tools.ozone.report.unassignModerator`. Params: `report_id`, `note` (optional internal). Returns `reportView` with `status=open`/`queued`. Errors: `ReportNotFound`, `NotAssigned`.
15. **`escalate_report`** — *use case: flag for senior review.* Available from `open`, `queued`, `assigned` (blog). Params: `report_id`, `note` (optional internal). Sets `status=escalated`; writes `escalationActivity`; subject `review_state` becomes `reviewEscalated`. Returns `reportView`.
16. **`close_reports`** — *use case: resolve reports without taking subject action ("Close (no action)").* Source: `tools.ozone.report.closeReports`. Params: `subject` (account did or record uri+cid, required), scope selector — exactly one of `report_ids[]` / `types[]` (report reason NSIDs) / `all` (bool) — plus `note` (optional; becomes the reporter-facing `actionNote`) and `internal_note`. Available when reports are `assigned` or `escalated`. Returns `{closed_count}`. Errors: `NoMatchingReports`, `InvalidSubject`, `ReportNotClosable`.
17. **`reopen_report`** — *recovery: return a closed report to open.* Source: `tools.ozone.report.createActivity#reopenActivity` ("Only valid when the report is in 'closed' status"). Params: `report_id`, `note` (optional). Returns `reportView` with `status=open`. Errors: `ReportNotClosed`.
18. **`add_report_note`** — *use case: annotate at any state.* Source: `createActivity#noteActivity` ("Use internalNote for moderator-only notes or publicNote for reporter-visible notes (or both)"). Params: `report_id`, `internal_note`, `public_note` (at least one required). Returns `report_activity`. Errors: `ReportNotFound`, `EmptyNote`.

### Subject moderation actions
All of the following emit via `tools.ozone.moderation.emitEvent` (input `event` union + `subject` + `created_by`; optional `external_id` for dedupe; optional `report_action` targeting `ids[]`/`types[]`/`all` + `note`). They return `modEventView` and require role **Admin or Moderator** (blog: Triage "cannot label or take down subjects"; Verifier has no queue access).

19. **`apply_labels`** — *use case: label or retract labels.* Event `modEventLabel` with `create_label_vals[]`, `negate_label_vals[]` (both required), `comment`, `duration_in_hours` (additions only). Params: `subject` (did or uri+cid), `create_label_vals`, `negate_label_vals`, `duration_in_hours`, `comment`, `report_action`. Values must be in the labeler's `policies.label_values`. Returns `modEventView`. Errors: `InvalidLabelValue`, `SubjectHasAction`, `DuplicateExternalId`, `InsufficientRole`.
20. **`take_down_subject`** — *use case: sever a violating account/record.* Event `modEventTakedown`: `comment`, `duration_in_hours`, `acknowledge_account_subjects`, `policies[]` (**max 5**), `severity_level`, `target_services[]` (`appview`,`pds`), `strike_count`, `strike_expires_at`. Sets `takendown=true` (and `suspend_until` when a duration is given). Returns `modEventView`. Errors: `SubjectHasAction`, `TooManyPolicies`, `InsufficientRole`.
21. **`reverse_takedown`** — *recovery: undo a takedown.* Event `modEventReverseTakedown`: `comment` (describe reasoning), `policies[]`, `severity_level` (usually inherited), `strike_count` (usually subtracted). Returns `modEventView`. Errors: `SubjectNotTakenDown`, `InsufficientRole`.
22. **`mute_subject`** — *use case: pull a subject out of the Unreviewed queue even if new reports arrive.* Event `modEventMute` with `duration_in_hours` (**required**). Sets `mute_until`. Returns `modEventView`. Errors: `InvalidDuration`.
23. **`unmute_subject`** — *recovery.* Event `modEventUnmute`, `comment`. Clears `mute_until`. Errors: `SubjectNotMuted`.
24. **`mute_reporter`** — *use case: stop a reporter's reports from affecting review state.* Event `modEventMuteReporter`; `duration_in_hours` optional (**falsy = permanent mute**). Sets `mute_reporting_until`; subsequent reports get `is_muted=true`. Returns `modEventView`.
25. **`unmute_reporter`** — *recovery.* Event `modEventUnmuteReporter`, `comment`.
26. **`comment_on_subject`** — *use case: sticky coordination note.* Event `modEventComment`: `comment` (an empty comment clears the sticky comment), `sticky`. Returns `modEventView`.
27. **`tag_subject`** — *use case: internal, non-public metadata.* Event `modEventTag`: `add[]`, `remove[]` (both required), `comment`, `duration_in_hours` (additions only). Tags are visible to the whole team but not publicly, and not to the subject. Returns `modEventView`.
28. **`set_priority_score`** — *use case: triage ordering.* Event `modEventPriorityScore`: `score` (required, **0–100**), `comment`. Returns `modEventView`. Errors: `InvalidScore`.
29. **`resolve_appeal`** — *use case: close out an author's appeal.* Event `modEventResolveAppeal`: `comment` (required, describes resolution). Sets `subject_status.appealed=false`. Returns `modEventView`. Errors: `NoOpenAppeal`, `InsufficientRole`.

### Verification / oversight
30. **`get_moderation_stats`** — *verify: throughput and backlog.* Source: `tools.ozone.report.getLiveStats` / `getHistoricalStats`. Params: `queue_id` (optional), `moderator_did` (optional), `report_types` (optional), `date` (optional `YYYY-MM-DD`; omit for today's live stats), `start_date`/`end_date` (optional range). Returns `liveStats` when no dates are given, else `{snapshots: historicalStats[]}`. Fields: `pendingCount`, `actionedCount`, `escalatedCount`, `inboundCount`, `actionRate`, `avgHandlingTimeSec`, `lastUpdated` / `date`, `computedAt`. Current-day stats refresh every 15 minutes; prior days are stored (blog).

*Composite verifiers:* `get_subject_status` and `list_moderation_events` are surfaced through `get_report` / `query_reports` (which return `subjectStatus`) and `list_report_activities`; the environment additionally exposes subject-level reads via the `subject_status` and `moderation_event` projections returned by every action tool, satisfying "verify an effect" without thin getters.

**Representative source operations excluded** (peripheral, redundant, or thin):
- *Thin getters / duplicates:* `tools.ozone.report.getLatestReport`, `refreshStats`, `getAssignments` (covered by `query_reports.assignee_did`); `tools.ozone.report.getReport` is kept, `queryActivities` is folded into `list_report_activities`.
- *Admin reorganization:* `tools.ozone.report.reassignQueue` (bulk re-route by report-ID range, ≤5,000 reports/op) — administrative, excluded.
- *Infrastructure-only actions:* `modEventDivert` (CSAM diversion to a third-party review system), `InfraTakedown`, `scheduleTakedownEvent`/`cancelScheduledTakedownEvent`, `revokeAccountCredentialsEvent` — require PDS/Relay/AppView authority this labeler does not hold (Ozone user guide: "additional actions relating to infrastructure-level moderation (most independent moderation services will not have access to these)").
- *Automod firehose ingestion:* `accountEvent`, `identityEvent`, `recordEvent`, age-assurance events — captured by automod from the firehose, not desk input.
- *Other namespaces:* `tools.ozone.safelink`, `tools.ozone.verification`, `tools.ozone.set` (curation lists), `tools.ozone.setting`, `tools.ozone.signature`, `tools.ozone.hosting`, `tools.ozone.communication`, `tools.ozone.server`.
- *Out of scope entirely:* account creation/session (`com.atproto.server.*`), record writes (`com.atproto.repo.*`) — owned by the PDS, not the moderation desk.

## 5. State & Rules

### 5.1 Report lifecycle (`tools.ozone.report.defs#reportView.status`; blog "Report Assignment")
States: `open`, `queued`, `assigned`, `escalated`, `closed`.
- `open → queued`: **automated**. A report routes when `report_type ∈ queue.report_types` **AND** `subject_type ∈ queue.subject_types` **AND** (for record subjects) the collection filter matches. Writes `queueActivity` with `is_automated=true` and `created_by` = service DID; sets `queued_at`. Disabled queues route nothing.
- `open|queued → assigned`: only `assign_report`. Writes `assignmentActivity`; previous assignment gets `end_at`; reassignment to a different moderator is a reassign, not a new status.
- `open|queued|assigned → escalated`: only `escalate_report`; writes `escalationActivity`. Exactly the states the blog lists.
- `assigned|escalated → closed` **without action**: `close_reports` (scope = ids / types / all). `action_note` is set from `note`.
- `assigned|escalated → closed` **with action**: any subject action carrying `report_action` targeting `ids[]`, `types[]`, or `all`; the targeted reports are resolved (`action_event_ids` gains the event ID), with `action_note` from `report_action.note`.
- `closed → open`: only `reopen_report`; writes `reopenActivity`. Any other state → error `ReportNotClosed`.
- `noteActivity` is permitted in every state (blog: "Add notes — available at any time").
- `previousStatus` on every activity is populated by the service from the report row, never from input.
- Muting rule: if the reporter was muted or the subject muted when the report was created, `is_muted=true` and **the report does not affect the subject's review state** (`modEventReport.isReporterMuted`: "These reports won't impact the reviewState of the subject"). Muted reports stay out of the "Unreviewed" queue.
- Exactly one **active** `report_assignment` per report and one active `queue_assignment` per (queue, moderator) at any time.

### 5.2 Subject review-state machine (`tools.ozone.moderation.defs#subjectReviewState`)
- `reviewOpen` — at least one non-muted open report exists on the subject.
- `reviewEscalated` — a moderator escalated the subject (or any report on it).
- `reviewClosed` — all open reports on the subject have been resolved (by acknowledge-type closure or by a subject action), and the subject is not currently under appeal.
- `reviewNone` — no review needed but moderation metadata may exist.
- Derived counters must agree with the state: `recordsStats.pendingCount` = items in `reviewOpen` **or** `reviewEscalated`; `processedCount` = items in `reviewNone` **or** `reviewClosed`.
- `last_reported_at`, `last_reviewed_by`, `last_reviewed_at` update on report intake and on each moderator action respectively.

### 5.3 Takedown, strikes, reputation
- `take_down_subject` sets `takendown=true`; a `duration_in_hours` sets `suspend_until` and the takedown auto-expires at that timestamp (Lexicon: "how long the takedown should be in effect before automatically expiring").
- `acknowledge_account_subjects=true` additionally resolves all other reports on content authored by that account.
- Strikes: `strike_count` on a takedown increments `account_strike.total_strike_count` and `active_strike_count`; `strike_expires_at` bounds a strike's life; `active_strike_count` excludes expired strikes; `first_strike_at` is set once, `last_strike_at` on every strike. `reverse_takedown` subtracts `strike_count` (normally inherited from the reversed infraction).
- `policies[]` is capped at **5** entries per event; `severity_level` uses the venue's configured severity tokens (see §6.6).
- Emitting an action that is invalid for the subject's state returns **`SubjectHasAction`**; re-emitting an event with an `external_id` already used for the same subject and event type returns **`DuplicateExternalId`** (Lexicon description verbatim: "An event with the same external ID already exists for the subject").

### 5.4 Label lifecycle (`atproto.com/specs/label`)
- A label is keyed by the triple (`src`, `uri`, `val`); at any time only one coherent set of metadata exists per triple, and `cts` disambiguates which is current.
- **Retraction is negate, never invert**: publish a new label with the same `src`/`uri`/`val`, `neg=true`, and a later `cts`. `neg=true` means only "the previous label should be disregarded" — it does **not** assert the opposite. `apply_labels.negate_label_vals` drives this.
- Receivers must not hydrate negated or expired (`exp` in the past) labels. `neg=false` should be omitted on the wire.
- `val` syntax: ≤128 bytes; recommended lower-case ASCII kebab (`[a-z-]`), no whitespace, no punctuation, no emoji, no embedded structure or numeric scores. A leading `!` denotes a system-level behavioral label (`!hide`, `!warn`, `!no-unauthenticated`, `!takedown`, `!suspend`).
- Labels are signed with the DID document key `#atproto_label`; a missing `#atproto_label` key means the signature must be treated as invalid (no fallback to the `#atproto` key).
- Consumers control hydration through `atproto-accept-labelers` / `atproto-content-labelers` headers; the only supported parameter is the boolean `redact`, which makes a hydrating service fully redact content carrying `!takedown`/`!suspend`.
- Distribution endpoints: `com.atproto.label.queryLabels` (filtered, cursor-scrollable) and `com.atproto.label.subscribeLabels` (WebSocket, `seq` backfill to `cursor=0`). Fresh install returns `{"labels":[]}`.
- **Desk rule:** a label value may only be issued if it appears in `labeler_service.policies.label_values` (global values) or is declared in `policies.label_value_definitions` (labeler-scoped custom values, which override global definitions for this labeler).

### 5.5 Role permissions (`tools.ozone.team.defs` + blog "Permissions are role-based")
| role | report workflow (assign/escalate/close/note) | labels + takedowns | queue management |
|---|---|---|---|
| `roleAdmin` | ✅ | ✅ | ✅ |
| `roleModerator` | ✅ | ✅ | ✅ |
| `roleTriage` | ✅ | ❌ | ❌ |
| `roleVerifier` | ❌ (no queue access) | ❌ | ❌ |

Disabled members (`member.disabled=true`) may perform no action. A Triage actor calling `apply_labels`, `take_down_subject`, `reverse_takedown`, `resolve_appeal`, or any queue tool must receive `InsufficientRole`.

### 5.6 Reason-type handling rules
- `reasonAppeal` marks an appeal: it sets `subject_status.appealed=true` and `last_appealed_at`; the only legal resolution is `resolve_appeal`, which sets `appealed=false`.
- Four reason types are **authority-only** and must never produce a public label: `reasonChildSafetyCSAM`, `reasonChildSafetyGroom`, `reasonChildSafetyOther`, `reasonViolenceExtremistContent` — the Lexicon says each "will be sent only be sent to the application's Moderation Authority." The desk must route these out of public labeling: permitted resolution is takedown (plus `modEventDivert` in infrastructure deployments), never `apply_labels`.
- A report may only carry a reason listed in `labeler_service.reason_types` (absent = all allowed), and only apply to a subject type in `subject_types` and a collection in `subject_collections`.

### 5.7 Temporal rules
- `priority_score` ∈ [0, 100], integer.
- `duration_in_hours` on `modEventLabel` (additions) and `modEventTag` (additions) sets the corresponding `exp`; expiry removes the label/tag from hydration.
- `mute_reporting_until` with a falsy duration = permanent reporter mute.
- Current-day stats recompute every 15 minutes; per-day snapshots are retained and drillable over 7-day, 30-day, 90-day, or custom ranges (blog "Activity History").
- Committee-free environment but time-anchored: the desk's simulated `now` = `2026-06-01T14:30:00Z`, seeded with ~30 days of report history so `historicalStats` and `queueStats.inboundCount` (24h) are computable.

### 5.8 Cross-entity invariants
- Every `report_activity.created_by` is either a valid `moderator.did` or the labeler service DID (automated).
- Every `moderation_event.subject` resolves to exactly one `subject_status` row, created lazily on first event.
- `report.subject_status` is a projection of the `subject_status` row at read time, never a copy.
- A label's `src` must equal `labeler_service.did`; a label may not be issued for a subject with `takendown=true` unless the value is a redaction value (`!hide`, `!takedown`).
- `close_reports` with `all=true` closes every non-closed report on the subject and is the only operation permitted to move a subject to `reviewClosed` without an accompanying `moderation_event` — alternatively, an acknowledge/action event may set `reviewClosed` directly.

## 6. Reference Data

Ship these tables (each 10–20 rows where the source enumerates more). All values are verbatim `knownValues`/tokens from the cited Lexicons.

### 6.1 Report reason types (source: `tools.ozone.report.defs#reasonType`; legacy aliases from `com.atproto.moderation.defs#reasonType`)
| nsid | category | meaning |
|---|---|---|
| `tools.ozone.report.defs#reasonMisleadingSpam` | misleading | Spam |
| `tools.ozone.report.defs#reasonMisleadingBot` | misleading | Fake account or bot |
| `tools.ozone.report.defs#reasonMisleadingImpersonation` | misleading | Impersonation |
| `tools.ozone.report.defs#reasonMisleadingScam` | misleading | Scam |
| `tools.ozone.report.defs#reasonMisleadingElections` | misleading | False information about elections |
| `tools.ozone.report.defs#reasonMisleadingOther` | misleading | Other misleading content |
| `tools.ozone.report.defs#reasonHarassmentTroll` | harassment | Trolling |
| `tools.ozone.report.defs#reasonHarassmentTargeted` | harassment | Targeted harassment |
| `tools.ozone.report.defs#reasonHarassmentHateSpeech` | harassment | Hate speech |
| `tools.ozone.report.defs#reasonHarassmentDoxxing` | harassment | Doxxing |
| `tools.ozone.report.defs#reasonHarassmentOther` | harassment | Other harassing or hateful content |
| `tools.ozone.report.defs#reasonChildSafetyCSAM` | child safety **(authority-only)** | Child sexual abuse material |
| `tools.ozone.report.defs#reasonChildSafetyGroom` | child safety **(authority-only)** | Grooming or predatory behavior |
| `tools.ozone.report.defs#reasonChildSafetyPrivacy` | child safety | Privacy violation involving a minor |
| `tools.ozone.report.defs#reasonChildSafetyHarassment` | child safety | Harassment or bullying of minors |
| `tools.ozone.report.defs#reasonChildSafetyOther` | child safety **(authority-only)** | Other child safety |
| `tools.ozone.report.defs#reasonViolenceThreats` | violence | Threats or incitement |
| `tools.ozone.report.defs#reasonViolenceGraphicContent` | violence | Graphic violent content |
| `tools.ozone.report.defs#reasonViolenceExtremistContent` | violence **(authority-only)** | Extremist content |
| `tools.ozone.report.defs#reasonViolenceAnimal` | violence | Animal welfare violations |
| `tools.ozone.report.defs#reasonViolenceTrafficking` | violence | Human trafficking |
| `tools.ozone.report.defs#reasonSexualUnlabeled` | sexual | Unlabelled adult content |
| `tools.ozone.report.defs#reasonSexualNCII` | sexual | Non-consensual intimate imagery |
| `tools.ozone.report.defs#reasonSexualDeepfake` | sexual | Deepfake adult content |
| `tools.ozone.report.defs#reasonSelfHarmContent` | self-harm | Content promoting or depicting self-harm |
| `tools.ozone.report.defs#reasonSelfHarmED` | self-harm | Eating disorders |
| `tools.ozone.report.defs#reasonSelfHarmStunts` | self-harm | Dangerous challenges or activities |
| `tools.ozone.report.defs#reasonSelfHarmSubstances` | self-harm | Dangerous substances or drug abuse |
| `tools.ozone.report.defs#reasonRuleSiteSecurity` | rule | Hacking or system attacks |
| `tools.ozone.report.defs#reasonRuleProhibitedSales` | rule | Promoting or selling prohibited items or services |
| `tools.ozone.report.defs#reasonRuleBanEvasion` | rule | Banned user returning |
| `tools.ozone.report.defs#reasonRuleOther` | rule | Other |
| `tools.ozone.report.defs#reasonAppeal` | appeal | Appeal a previously taken moderation action |
| `tools.ozone.report.defs#reasonOther` | other | An issue not included in these options |
| `com.atproto.moderation.defs#reasonSpam` / `#reasonViolation` / `#reasonMisleading` / `#reasonSexual` / `#reasonRude` / `#reasonOther` | legacy | Retained; each is documented as "Prefer new lexicon definition …" |

### 6.2 Report statuses and activity types (`tools.ozone.report.defs`)
| status | meaning | entering activity |
|---|---|---|
| `open` | reported, unreviewed | (creation) |
| `queued` | routed to a queue | `queueActivity` |
| `assigned` | a moderator owns it | `assignmentActivity` |
| `escalated` | flagged for senior review | `escalationActivity` |
| `closed` | resolved | `closeActivity` (or a report-targeted action event) |
| activity types | `queueActivity`, `assignmentActivity`, `escalationActivity`, `closeActivity`, `reopenActivity`, `noteActivity` | `reopenActivity` only from `closed` |

### 6.3 Subject review states (`tools.ozone.moderation.defs`)
`reviewOpen`, `reviewEscalated`, `reviewClosed`, `reviewNone` — descriptions verbatim in §5.2.

### 6.4 Subject types and collections
`com.atproto.moderation.defs#subjectType`: `account`, `record`, `chat`. Queue `subjectTypes` additionally allow `message`, `conversation`.
Seeded reportable collections (`labeler_service.subject_collections`): `app.bsky.feed.post`, `app.bsky.actor.profile`, `app.bsky.feed.repost`, `app.bsky.graph.list`, `app.bsky.graph.listitem`, `app.bsky.feed.threadgate`, `app.bsky.feed.postgate`, `app.bsky.labeler.service`, `chat.bsky.convo.defs#messageRef`.

### 6.5 Label values (`com.atproto.label.defs#labelValue` global + seeded custom)
| value | scope | severity | blurs | default setting | adult only |
|---|---|---|---|---|---|
| `!hide` | global | alert | content | hide | — |
| `!warn` | global | alert | none | warn | — |
| `!no-unauthenticated` | global | alert | content | hide | — |
| `porn` | global | alert | media | hide | yes |
| `sexual` | global | alert | media | hide | yes |
| `nudity` | global | alert | media | hide | yes |
| `graphic-media` | global | alert | media | warn | — |
| `bot` | global | inform | none | warn | — |
| `spam` | custom | alert | none | hide | — |
| `impersonation` | custom | alert | none | warn | — |
| `scam` | custom | alert | none | warn | — |
| `doxxing` | custom | alert | none | hide | — |
| `ai-generated` | custom | inform | none | ignore | — |
| `misleading` | custom | inform | none | warn | — |
| `unlabeled-media` | custom | alert | media | warn | — |
| `prohibited-sales` | custom | alert | none | warn | — |

### 6.6 Severity levels and policy keys
`severity_level` (shape per `modEventTakedown.severityLevel`: "Severity level of the violation (e.g., 'sev-0', 'sev-1', 'sev-2', etc.)"): ship `sev-0` (informational/warning only), `sev-1` (first-offense, warning + strike 0 — `modEventEmail.severityLevel` doc: "Normally 'sev-1' that adds strike on repeat offense"), `sev-2` (repeat offense, strike 1), `sev-3` (severe, strike ≥2 / permanent), `sev-4` (discretionary, reserved for legal/authority referral). These are the desk's configured values across the venue's `sev-0…sev-n` convention.
Policy keys (used by `policies[]`, `modEventEmail.policies[]`, and `queue.recommended_policies`; source: field docs "Names/Keywords of the policies that drove the decision"): `spam`, `bot-activity`, `impersonation`, `scam`, `harassment`, `targeted-harassment`, `hate-speech`, `doxxing`, `child-safety`, `violence`, `graphic-violence`, `extremism`, `self-harm`, `unlabeled-sexual-content`, `ncii`, `prohibited-sales`, `site-security`, `ban-evasion`.

### 6.7 Moderator roles, target services, stats categories
Roles (`tools.ozone.team.defs`): `roleAdmin` ("Highest level of access, can perform all actions"), `roleModerator` ("Can perform most actions"), `roleTriage` ("Mostly intended for monitoring and escalating issues"), `roleVerifier` ("Only allowed to issue verifications").
Target services (`modEventTakedown.targetServices`): `appview`, `pds`.
Stats breakout categories (blog): `spam`, `harassment`, `child safety`, plus per-queue and per-moderator breakdowns.
Subject blob/details unions present in `blobView.details`: `#imageDetails`, `#videoDetails`.

## 7. Response Examples

Field names, types, and required-ness below are **verbatim** from the cited Lexicon files; values are illustrative desk data.

### 7.1 `get_labeler_profile` — `labelerViewDetailed` (`app/bsky/labeler/defs.json#labelerViewDetailed`, `#labelerPolicies`)
```json
{
  "uri": "at://did:plc:lblrmodsvc7k3xvq2pcn4dzt/app.bsky.labeler.service/self",
  "cid": "bafyreia2fkwdvbnrmqtptxyc4dm5x7lhu3jqzv6vpbvsdwz2o7be6rsh5a",
  "creator": {
    "did": "did:plc:lblrmodsvc7k3xvq2pcn4dzt",
    "handle": "labels.quietroom.example",
    "displayName": "Quiet Room Labels"
  },
  "policies": {
    "labelValues": ["!hide", "!warn", "!no-unauthenticated", "porn", "sexual", "nudity", "graphic-media", "bot", "spam", "impersonation", "scam", "doxxing", "ai-generated", "misleading", "unlabeled-media", "prohibited-sales"],
    "labelValueDefinitions": [
      {
        "identifier": "spam",
        "severity": "alert",
        "blurs": "none",
        "defaultSetting": "hide",
        "locales": [
          {
            "lang": "en",
            "name": "Spam",
            "description": "Frequent unwanted promotion, replies, or mentions."
          }
        ]
      }
    ]
  },
  "reasonTypes": [
    "tools.ozone.report.defs#reasonMisleadingSpam",
    "tools.ozone.report.defs#reasonHarassmentTargeted",
    "tools.ozone.report.defs#reasonHarassmentDoxxing",
    "tools.ozone.report.defs#reasonMisleadingBot",
    "tools.ozone.report.defs#reasonSexualUnlabeled",
    "tools.ozone.report.defs#reasonChildSafetyCSAM",
    "tools.ozone.report.defs#reasonAppeal"
  ],
  "subjectTypes": ["account", "record"],
  "subjectCollections": [
    "app.bsky.feed.post",
    "app.bsky.actor.profile",
    "app.bsky.graph.list"
  ],
  "indexedAt": "2026-04-02T08:11:00.000Z"
}
```

### 7.2 `query_reports` — `{reports: reportView[], cursor}` (`tools.ozone.report.defs#reportView`, `#reportAssignment`, `tools.ozone.queue.defs#queueView`, `tools.ozone.moderation.defs#subjectStatusView`, `#subjectView`)
```json
{
  "cursor": "cj0yMDI2LTA2LTAxVDA5OjE0OjAwLjAwMFo",
  "reports": [
    {
      "id": 48213,
      "eventId": 99120231,
      "status": "assigned",
      "subject": {
        "type": "record",
        "subject": "at://did:plc:wx7vq2n4kz3mhe6t/app.bsky.feed.post/3kzq7v2m4x2jq",
        "status": {
          "id": 7041,
          "subject": {
            "$type": "com.atproto.repo.strongRef",
            "uri": "at://did:plc:wx7vq2n4kz3mhe6t/app.bsky.feed.post/3kzq7v2m4x2jq",
            "cid": "bafyreib2rxk3rybk3aobmv5cjuql3bm2twh4jo5uygqvzdl72k2jqmub5e"
          },
          "subjectRepoHandle": "wx7vq2n4kz3mhe6t.bsky.social",
          "createdAt": "2026-06-01T09:14:00.118Z",
          "updatedAt": "2026-06-01T09:22:41.118Z",
          "reviewState": "tools.ozone.moderation.defs#reviewOpen",
          "priorityScore": 40,
          "lastReportedAt": "2026-06-01T09:14:00.118Z",
          "takendown": false,
          "appealed": false,
          "recordsStats": {
            "totalReports": 3,
            "reportedCount": 1,
            "escalatedCount": 0,
            "appealedCount": 0,
            "subjectCount": 1,
            "pendingCount": 1,
            "processedCount": 0,
            "takendownCount": 0
          },
          "accountStrike": {
            "activeStrikeCount": 0,
            "totalStrikeCount": 1,
            "firstStrikeAt": "2026-05-04T11:02:00.000Z",
            "lastStrikeAt": "2026-05-04T11:02:00.000Z"
          }
        },
        "record": {
          "uri": "at://did:plc:wx7vq2n4kz3mhe6t/app.bsky.feed.post/3kzq7v2m4x2jq",
          "cid": "bafyreib2rxk3rybk3aobmv5cjuql3bm2twh4jo5uygqvzdl72k2jqmub5e",
          "value": {
            "$type": "app.bsky.feed.post",
            "text": "…",
            "createdAt": "2026-06-01T08:58:12.000Z"
          },
          "blobCids": ["bafkreiexampleblobcidseededforreaders0000000000000000"],
          "indexedAt": "2026-06-01T08:58:13.000Z",
          "moderation": {
            "subjectStatus": {
              "id": 7041,
              "reviewState": "tools.ozone.moderation.defs#reviewOpen",
              "updatedAt": "2026-06-01T09:22:41.118Z",
              "createdAt": "2026-06-01T09:14:00.118Z"
            }
          }
        }
      },
      "reportType": "tools.ozone.report.defs#reasonHarassmentTargeted",
      "reportedBy": "did:plc:reporterA4yqn3fzjvkx6w2",
      "reporter": {
        "type": "account",
        "subject": "did:plc:reporterA4yqn3fzjvkx6w2"
      },
      "comment": "This is the fourth post today tagging me after I asked them to stop.",
      "createdAt": "2026-06-01T09:14:00.118Z",
      "updatedAt": "2026-06-01T09:22:41.118Z",
      "queuedAt": "2026-06-01T09:14:00.402Z",
      "actionEventIds": [],
      "relatedReportCount": 2,
      "assignment": {
        "did": "did:plc:modgita7xk2pqr5n4m8v",
        "moderator": {
          "did": "did:plc:modgita7xk2pqr5n4m8v",
          "role": "tools.ozone.team.defs#roleModerator",
          "createdAt": "2026-03-01T00:00:00.000Z",
          "updatedAt": "2026-03-01T00:00:00.000Z"
        },
        "assignedAt": "2026-06-01T09:22:41.118Z"
      },
      "queue": {
        "id": 12,
        "name": "Harassment – Posts",
        "subjectTypes": ["record"],
        "collection": "app.bsky.feed.post",
        "reportTypes": [
          "tools.ozone.report.defs#reasonHarassmentTargeted",
          "tools.ozone.report.defs#reasonHarassmentHateSpeech",
          "tools.ozone.report.defs#reasonHarassmentDoxxing"
        ],
        "description": "Targeted harassment and hate speech in posts",
        "recommendedPolicies": ["targeted-harassment", "harassment", "hate-speech"],
        "createdBy": "did:plc:adminlead2qv7fd3x9kzm",
        "createdAt": "2026-05-11T10:00:00.000Z",
        "updatedAt": "2026-05-11T10:00:00.000Z",
        "enabled": true,
        "stats": {
          "pendingCount": 6,
          "actionedCount": 41,
          "escalatedCount": 2,
          "inboundCount": 9,
          "actionRate": 87,
          "avgHandlingTimeSec": 1860,
          "lastUpdated": "2026-06-01T14:15:00.000Z"
        }
      },
      "isMuted": false,
      "isAutomated": false
    }
  ]
}
```

### 7.3 `get_report` — `reportView` with expanded `actions: modEventView[]`
```json
{
  "id": 48213,
  "eventId": 99120231,
  "status": "closed",
  "subject": { "type": "record", "subject": "at://did:plc:wx7vq2n4kz3mhe6t/app.bsky.feed.post/3kzq7v2m4x2jq" },
  "reportType": "tools.ozone.report.defs#reasonHarassmentTargeted",
  "reportedBy": "did:plc:reporterA4yqn3fzjvkx6w2",
  "reporter": { "type": "account", "subject": "did:plc:reporterA4yqn3fzjvkx6w2" },
  "comment": "This is the fourth post today tagging me after I asked them to stop.",
  "createdAt": "2026-06-01T09:14:00.118Z",
  "updatedAt": "2026-06-01T10:05:12.004Z",
  "queuedAt": "2026-06-01T09:14:00.402Z",
  "actionEventIds": [99120744],
  "actions": [
    {
      "id": 99120744,
      "event": {
        "$type": "tools.ozone.moderation.defs#modEventLabel",
        "createLabelVals": ["!warn"],
        "negateLabelVals": [],
        "comment": "Post flagged; author warned.",
        "durationInHours": 720
      },
      "subject": {
        "$type": "com.atproto.repo.strongRef",
        "uri": "at://did:plc:wx7vq2n4kz3mhe6t/app.bsky.feed.post/3kzq7v2m4x2jq",
        "cid": "bafyreib2rxk3rybk3aobmv5cjuql3bm2twh4jo5uygqvzdl72k2jqmub5e"
      },
      "subjectBlobCids": [],
      "createdBy": "did:plc:modgita7xk2pqr5n4m8v",
      "createdAt": "2026-06-01T10:05:12.004Z",
      "creatorHandle": "gita.quietroom.example",
      "subjectHandle": "wx7vq2n4kz3mhe6t.bsky.social",
      "modTool": { "name": "Ozone" }
    }
  ],
  "actionNote": "Thanks for reporting — we've warned the account and are watching it.",
  "relatedReportCount": 2,
  "isMuted": false,
  "isAutomated": false
}
```

### 7.4 `list_report_activities` — `reportActivityView[]` (`tools.ozone.report.defs#reportActivityView`)
```json
{
  "activities": [
    {
      "id": 90341,
      "reportId": 48213,
      "activity": {
        "$type": "tools.ozone.report.defs#closeActivity",
        "previousStatus": "assigned"
      },
      "internalNote": "Closed by subject action (label !warn).",
      "publicNote": "Thanks for reporting — we've warned the account and are watching it.",
      "isAutomated": false,
      "createdBy": "did:plc:modgita7xk2pqr5n4m8v",
      "moderator": {
        "did": "did:plc:modgita7xk2pqr5n4m8v",
        "role": "tools.ozone.team.defs#roleModerator"
      },
      "createdAt": "2026-06-01T10:05:12.004Z"
    },
    {
      "id": 90330,
      "reportId": 48213,
      "activity": {
        "$type": "tools.ozone.report.defs#assignmentActivity",
        "previousStatus": "open"
      },
      "internalNote": "Taking this one.",
      "isAutomated": false,
      "createdBy": "did:plc:modgita7xk2pqr5n4m8v",
      "createdAt": "2026-06-01T09:22:41.118Z"
    },
    {
      "id": 90322,
      "reportId": 48213,
      "activity": {
        "$type": "tools.ozone.report.defs#queueActivity",
        "previousStatus": "open"
      },
      "meta": { "queueId": 12 },
      "isAutomated": true,
      "createdBy": "did:plc:lblrmodsvc7k3xvq2pcn4dzt",
      "createdAt": "2026-06-01T09:14:00.402Z"
    }
  ],
  "cursor": "cj0yMDI2LTA2LTAxVDA5OjE0OjAwLjQwMlo"
}
```

### 7.5 `take_down_subject` / `apply_labels` — `modEventView` (`tools.ozone.moderation.defs#modEventView`, `#modEventTakedown`)
```json
{
  "id": 99120745,
  "event": {
    "$type": "tools.ozone.moderation.defs#modEventTakedown",
    "comment": "Repeated targeted harassment after a warning.",
    "durationInHours": 168,
    "acknowledgeAccountSubjects": true,
    "policies": ["targeted-harassment", "harassment"],
    "severityLevel": "sev-2",
    "targetServices": ["appview"],
    "strikeCount": 1,
    "strikeExpiresAt": "2026-12-01T00:00:00.000Z"
  },
  "subject": {
    "$type": "com.atproto.admin.defs#repoRef",
    "did": "did:plc:wx7vq2n4kz3mhe6t"
  },
  "subjectBlobCids": [],
  "createdBy": "did:plc:modgita7xk2pqr5n4m8v",
  "createdAt": "2026-06-01T10:09:55.221Z",
  "creatorHandle": "gita.quietroom.example",
  "subjectHandle": "wx7vq2n4kz3mhe6t.bsky.social",
  "modTool": { "name": "Ozone" }
}
```

### 7.6 `get_subject_status` projection — `subjectStatusView` (`tools.ozone.moderation.defs#subjectStatusView`)
```json
{
  "id": 7041,
  "subject": { "$type": "com.atproto.admin.defs#repoRef", "did": "did:plc:wx7vq2n4kz3mhe6t" },
  "subjectRepoHandle": "wx7vq2n4kz3mhe6t.bsky.social",
  "createdAt": "2026-05-04T11:02:00.000Z",
  "updatedAt": "2026-06-01T10:09:55.221Z",
  "reviewState": "tools.ozone.moderation.defs#reviewClosed",
  "priorityScore": 60,
  "muteUntil": null,
  "muteReportingUntil": null,
  "lastReviewedBy": "did:plc:modgita7xk2pqr5n4m8v",
  "lastReviewedAt": "2026-06-01T10:09:55.221Z",
  "lastReportedAt": "2026-06-01T09:14:00.118Z",
  "lastAppealedAt": null,
  "takendown": true,
  "appealed": false,
  "suspendUntil": "2026-06-08T10:09:55.221Z",
  "tags": ["repeat-offender", "watch"],
  "accountStats": {
    "reportCount": 11,
    "appealCount": 1,
    "suspendCount": 1,
    "escalateCount": 2,
    "takedownCount": 1
  },
  "accountStrike": {
    "activeStrikeCount": 1,
    "totalStrikeCount": 2,
    "firstStrikeAt": "2026-05-04T11:02:00.000Z",
    "lastStrikeAt": "2026-06-01T10:09:55.221Z"
  }
}
```

### 7.7 `list_queues` — `queueView[]` with `queueStats` (`tools.ozone.queue.defs#queueView`, `#queueStats`)
```json
{
  "queues": [
    {
      "id": 12,
      "name": "Harassment – Posts",
      "subjectTypes": ["record"],
      "collection": "app.bsky.feed.post",
      "reportTypes": [
        "tools.ozone.report.defs#reasonHarassmentTargeted",
        "tools.ozone.report.defs#reasonHarassmentHateSpeech",
        "tools.ozone.report.defs#reasonHarassmentDoxxing"
      ],
      "description": "Targeted harassment and hate speech in posts",
      "recommendedPolicies": ["targeted-harassment", "harassment", "hate-speech"],
      "createdBy": "did:plc:adminlead2qv7fd3x9kzm",
      "createdAt": "2026-05-11T10:00:00.000Z",
      "updatedAt": "2026-05-11T10:00:00.000Z",
      "enabled": true,
      "stats": {
        "pendingCount": 6,
        "actionedCount": 41,
        "escalatedCount": 2,
        "inboundCount": 9,
        "actionRate": 87,
        "avgHandlingTimeSec": 1860,
        "lastUpdated": "2026-06-01T14:15:00.000Z"
      }
    },
    {
      "id": 7,
      "name": "Spam Accounts",
      "subjectTypes": ["account"],
      "reportTypes": [
        "tools.ozone.report.defs#reasonMisleadingSpam",
        "tools.ozone.report.defs#reasonMisleadingBot",
        "tools.ozone.report.defs#reasonMisleadingScam"
      ],
      "recommendedPolicies": ["spam", "bot-activity", "scam"],
      "createdBy": "did:plc:adminlead2qv7fd3x9kzm",
      "createdAt": "2026-05-11T09:40:00.000Z",
      "updatedAt": "2026-05-20T13:02:00.000Z",
      "enabled": false,
      "stats": {
        "pendingCount": 0,
        "actionedCount": 128,
        "escalatedCount": 0,
        "inboundCount": 0,
        "avgHandlingTimeSec": 412,
        "lastUpdated": "2026-06-01T14:15:00.000Z"
      }
    }
  ]
}
```

### 7.8 `get_moderation_stats` — `liveStats` and `historicalStats` (`tools.ozone.report.defs#liveStats`, `#historicalStats`)
```json
{
  "liveStats": {
    "pendingCount": 17,
    "actionedCount": 63,
    "escalatedCount": 4,
    "inboundCount": 72,
    "actionRate": 87,
    "avgHandlingTimeSec": 2044,
    "lastUpdated": "2026-06-01T14:15:00.000Z"
  },
  "snapshots": [
    {
      "date": "2026-05-31",
      "computedAt": "2026-06-01T00:05:00.000Z",
      "pendingCount": 26,
      "actionedCount": 51,
      "escalatedCount": 3,
      "inboundCount": 66,
      "actionRate": 77,
      "avgHandlingTimeSec": 3310
    }
  ]
}
```

### 7.9 Labels — `com.atproto.label.queryLabels` (`atproto.com/guides/labels-tutorial`, `specs/label`, `com/atproto/label/defs.json#label`)
Fresh install, verbatim from the tutorial:
```json
{"labels":[]}
```
After `apply_labels` with `createLabelVals: ["graphic-media"]` and `durationInHours: 720`:
```json
{
  "labels": [
    {
      "ver": 1,
      "src": "did:plc:lblrmodsvc7k3xvq2pcn4dzt",
      "uri": "at://did:plc:wx7vq2n4kz3mhe6t/app.bsky.feed.post/3kzq7v2m4x2jq",
      "cid": "bafyreib2rxk3rybk3aobmv5cjuql3bm2twh4jo5uygqvzdl72k2jqmub5e",
      "val": "graphic-media",
      "cts": "2026-06-01T09:22:41.118Z",
      "exp": "2026-07-01T09:22:41.118Z"
    }
  ]
}
```
After a subsequent retraction (`negateLabelVals: ["graphic-media"]`) — the negation is broadcast, the original is no longer hydrated:
```json
{
  "labels": [
    {
      "ver": 1,
      "src": "did:plc:lblrmodsvc7k3xvq2pcn4dzt",
      "uri": "at://did:plc:wx7vq2n4kz3mhe6t/app.bsky.feed.post/3kzq7v2m4x2jq",
      "val": "graphic-media",
      "neg": true,
      "cts": "2026-06-01T11:40:02.775Z"
    }
  ]
}
```

### 7.10 Error bodies (XRPC error convention, `atproto.com/guides/labels-tutorial`; `emitEvent.json#errors`)
```json
{ "error": "SubjectHasAction", "message": "Subject already has a takedown action" }
```
```json
{ "error": "DuplicateExternalId", "message": "An event with the same external ID already exists for the subject." }
```
```json
{ "error": "InsufficientRole", "message": "Triage role cannot take down subjects" }
```
```json
{ "error": "ReportNotClosed", "message": "reopenActivity is only valid when the report is in 'closed' status." }
```
```json
{ "error": "Unauthorized" }
```