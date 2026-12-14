## 1. Direction

`AlertBridge` is the incident-communications console for CascadePay Cloud Operations: one signed-in communications coordinator who pages the on-call diagnostics engineer, runs the `INC-2026-0720-01` war room, sends Harborline Wholesale a targeted merchant notice, and publishes/supersedes/withdraws the public `checkout-edge` status advisory. The gap it fills is the *communication and version-of-record* layer of a live production incident — paging, internal collaboration, outbound merchant mail and public bulletins, with immutable published versions and citation of peer evidence — without authorizing remediation, calculating figures, touching evidence, or resolving the incident.

## 2. Overview

Operator: CascadePay's Incident Communications Coordinator (one signed-in operator, Seattle, `America/Los_Angeles`, PDT `UTC-7`, opening `2026-07-20T16:00:00Z` = 09:00 local, USD). Two connected workflows, both starting from the shared business key `INC-2026-0720-01` (service `checkout-edge`, cluster `usw2-prod-01`, `SEV-2`, suspect bundle `CFG-2026-0720A`, 08:42 local start, impact window 15:42–16:00Z):

1. **Escalate & collaborate** — look up who is on call, dispatch a page for the incident scope, record the responder's acknowledgement, open the war room, invite members, post the opening message, reply in-thread, and search the channel for what has been said.
2. **Communicate externally with versions** — send a targeted merchant notice citing incident + TelemetryCalc calculation references, publish a public service advisory, advance it as status changes, and correct it by supersession (or withdraw it) when the calculation basis changes.

**Source grounding / limitation.** AlertBridge is not a single vendor product and no single public API covers its whole specialty; it is a coherent adaptation that borrows the documented semantics of four well-known public APIs, named here rather than linked (no web access this run):

- PagerDuty **REST API v2** — *On-Calls (List oncalls)* and *Incidents (Create / Update / List log entries)*: on-call windows, triggered→acknowledged lifecycle, `incident_key` dedup, audit log entries.
- Slack **Web API** — `conversations.create`, `conversations.invite`, `chat.postMessage`, `conversations.replies`, `search.messages`: channel naming, membership gating, `ts`-based threads, `ok:false`+`error` code vocabulary, `client_msg_id` retry dedup.
- Atlassian **Statuspage API v1** — `POST/PATCH/DELETE /v1/pages/{page_id}/incidents`: `status` (`investigating|identified|monitoring|resolved`), `impact` (`none|minor|major|critical`), per-component status, `incident_updates[]` append history, `shortlink`, `deliver_notifications`.
- Twilio **SendGrid v3 Mail Send** (`POST /v3/mail/send`, 202 + `X-Message-Id`, `errors[]` validation) and **Email Activity** (`GET /v3/messages` with `msg_id`, `status`, `last_event_time`) for the merchant-mail half.

Where those APIs differ from this environment, the divergence is labelled below as **adaptation**. No response envelope, ID scheme, or endpoint path from any vendor is claimed as AlertBridge's own.

**Scope exclusions (once):** no incident creation/severity/resolution (IncidentHub), no identity verification, grants, or principal containment (AccessGate), no filesystem or log evidence (ForensicBox), no arithmetic, percentiles, burn rate, or SLA credit (TelemetryCalc). AlertBridge *cites* those facts; it never originates them.

## 3. Entities

All IDs, field names, status catalogues for the local records, and storage layout are **Draft's** to settle; below is what the record must carry and which part is source-grounded.

**E1 `PageDispatch`** — one urgent notification of one responder about one incident scope.
Grounding: PagerDuty incident (`status: triggered|acknowledged|resolved`, `urgency: high|low`, `title`, `body.details`, `service` reference, `incident_key`, `created_at`, `html_url`) plus PagerDuty on-call (`user`, `schedule`, `escalation_policy`, `escalation_level`, on-call `start`/`end` with offset).
Fields: page identifier (local), `incident_ref` (business key `INC-2026-0720-01`, not an IncidentHub record ID), `service` (`checkout-edge`), `cluster` (`usw2-prod-01`), `suspect_config` (`CFG-2026-0720A`), `incident_scope_start` (08:42 local / `2026-07-20T15:42:00Z`), `responder` (roster id + display name, from Reference Data), `schedule`/`escalation_level` at dispatch time, `urgency ∈ {high, low}`, `title`, `details` (free text; carries the suspect principal `MRC-API-0419` and error classes `HTTP_429_RATE_LIMIT` / `HTTP_503_UPSTREAM_UNAVAILABLE`), `notification_channels` (local list; PagerDuty notification rules deliver push/SMS/phone/email — AlertBridge records the channel it used without contacting any carrier), `dispatched_at`, `current_status ∈ {triggered, acknowledged}` plus local terminal `expired`/`auto_escalated` (**adaptation**; PagerDuty models these as incident `resolved` / escalation log entries), `dedup_key` (local idempotency: `incident_ref` + responder + scope).
Acknowledgement sub-record (may be an attribute set or a child record): `acknowledged_by`, `acknowledged_at`, optional `note`, always `acknowledged_at ≥ dispatched_at`.
A page carries **no** clearance, permission, grant, or role field and never implies authorization.

**E2 `WarRoomChannel`** — the internal incident channel.
Grounding: Slack channel object (`id`, `name`, `created`, `creator`, `is_private`) and `conversations.create` constraints: name lowercase, ≤80 chars, no spaces/periods, `name_taken` if it exists.
Fields: channel identifier (local), `name` (convention: incident-key slug, e.g. `inc-2026-0720-01`), `incident_ref`, `service`, `cluster`, `topic`/`purpose`, `is_private`, `created_at`, `created_by` (coordinator), `member_count`. Local invariant: at most one non-archived war room per `incident_ref` (**local discipline**, not a Slack rule).

**E3 `ChannelMember`** — membership of a person in a war room.
Grounding: `conversations.invite(channel, users)` semantics — the inviter must be in the channel (`not_in_channel`), re-inviting yields `already_in_channel`, and self-invite yields `cant_invite_self`.
Fields: membership identifier (local), `channel_ref`, person identifier from Reference Data (responder directory), `display_name`, `team`/`function` (diagnostics, security, reliability/SLA, communications, incident command), `invited_at`, `joined_at` (nullable until joined), `invited_by`. Inviting a responder does not page them, and paging does not add them to the channel.

**E4 `ChannelMessage`** — a root message or a thread reply.
Grounding: Slack `message` object with string `ts` (per-channel unique, fractional), `thread_ts` (absent on roots), `reply_count`/`latest_reply` on roots, `user`, `text`, `edited`; `chat.postMessage` returns `channel`, `ts`, `message`, and accepts `client_msg_id` (UUID) to avoid duplicate messages on retry.
Fields: `ts`-equivalent message identifier (string, monotonic within channel), `channel_ref`, `author` (channel member), `text` (non-empty; Slack rejects `msg_too_long` / `no_text`), `posted_at`, `thread_parent_id` (nullable; null = root), `reply_count` (roots), `edited_at` (nullable), `incident_ref` (local convenience). Local rules for parentage and editability in §5.

**E5 `MerchantNotice`** — one outbound merchant email and what became of it.
Grounding: SendGrid v3 Mail Send payload (`personalizations[].to[]`, `from`, `reply_to`, `subject`, `content[{type: text/plain|text/html, value}]`, `categories[]`, `custom_args`) and its response contract: **202 Accepted + `X-Message-Id` header on accept**, `400` with `errors[{message, field, help}]` on validation failure.
Fields: notice identifier (local), `version` (per merchant per incident: 1, 2, …), `notice_type ∈ {initial, update, correction}`, `supersedes_notice_ref` (nullable; required when `notice_type = correction`), `incident_ref`, merchant (`Harborline Wholesale`, Enterprise tier), `recipients[]` (from Reference Data merchant contacts; at least one required), `subject`, `body_text` (plain text required; HTML optional), `impact_calculation_ref` (the cited TelemetryCalc version — nullable only for a pre-calculation "we are investigating" notice), `staged_figures` (the p99 value **with unit label**, error classes, window as quoted from the calculation), `sent_at`, `provider_message_id` (SendGrid `X-Message-Id` analogue), `delivery_status ∈ {accepted, delivered, failed}` — `accepted` is the documented SendGrid response meaning and must not be reported as delivered (**source-grounded distinction**; real delivery evidence comes from Email Activity/event webhooks, which are **out of scope**, so `delivered`/`failed` are recorded local outcomes — **adaptation**).

**E6 `StatusAdvisory`** — one published version of the public `checkout-edge` bulletin.
Grounding: Statuspage incident (`id`, `name`, `status`, `impact`, `shortlink`, `created_at`, `updated_at`, `incident_updates[]` each with `id`, `status`, `body`, `created_at`, `display_at`, `deliver_notifications`) and the documented status/impact vocabularies; `PATCH` appends a new `incident_updates` entry; `DELETE` removes an incident (AlertBridge instead retains the record — see §5).
Fields: advisory identifier (local), `version` (1-based, per service), `supersedes_advisory_ref` (nullable), `service` (`checkout-edge`), `component_statuses` (per-component: `operational|degraded_performance|partial_outage|major_outage`), `status ∈ {investigating, identified, monitoring, resolved}`, `impact ∈ {none, minor, major, critical}`, `title`, `body` (must state affected window 08:42–09:00 local, observed error classes, current containment as quoted from AccessGate, remediation status, and any service-credit statement), `incident_ref`, `impact_calculation_ref`, `published_at`, `shortlink` (local), `deliver_notifications` (bool), `standing ∈ {published, superseded, withdrawn}` (**local standing model**; Statuspage only has status + update history), `withdrawn_reason` (nullable), `superseded_by_ref` (nullable).

## 4. Tools

Fifteen operations. Local names/arguments are Draft's; each line gives the source analogue (if any), the required inputs and the documented refusal it must honour.

**Discovery**
- **Find the on-call responder(s)** — analogue PagerDuty *List oncalls* (`GET /oncalls`, filters by time, `include[]=users`, `earliest=true`, pagination `more`/`limit`/`offset`). Returns roster entries with user, schedule, escalation policy/level and on-call `start`/`end`. Required before paging so the dispatcher names a real person whose on-call window contains the dispatch instant; refused/empty when the instant falls outside every window (AlertBridge must not silently page an off-call person).
- **Read the incident's communications state** — a read aggregator over E1–E6 for one `incident_ref`: pages and their acknowledgements, the war room and its member/message counts, merchant notices with versions and delivery status, and advisories with the current version of record plus full version chain. Necessary for the commander's resolution references and for the coordinator to know *which* advisory version is current before superseding. No source analogue (local read model).

**Paging**
- **Page the on-call responder** — analogue PagerDuty *Create Incident* with `incident_key` dedup and `urgency`. Inputs: `incident_ref`, `service`, `cluster`, `suspect_config`, incident scope start, responder identifier, `urgency`, `title`, `details`. Effect: creates a `triggered` page. Refusals: unknown responder; responder not on call at the dispatch instant; duplicate active page for the same dedup key (return the existing page instead of a second dispatch — PagerDuty merges on matching `incident_key`); missing `incident_ref` or `title` (PagerDuty requires title and service). It must not accept severity, clearance, grant, or `resolve` inputs (those belong to IncidentHub/AccessGate).
- **Record the page acknowledgement** — analogue PagerDuty *Update Incident* to `status: acknowledged` (PUT with an incident reference) plus the `acknowledge_log_entry` it writes. Inputs: page identifier, acknowledging responder (must be the paged responder), `acknowledged_at` (default current_time), optional note. Effect: page becomes `acknowledged`, acknowledgement sub-record set, log/audit entry appended. Refusals: page already acknowledged (idempotent no-op or explicit conflict), page not in `triggered` state (e.g. expired), `acknowledged_at` earlier than `dispatched_at` or after current_time. Acknowledgement proves the person saw the page — nothing about identity clearance or production permission; the tool must never emit a permission/clearance statement.

**War room**
- **Create the war room** — analogue Slack `conversations.create`. Inputs: `incident_ref`, `name`, `is_private`, `topic`. Effects/refusals: name syntax/80-char limits and `name_taken` on collision; refusing a second active room for the same incident is a **local** rule.
- **Invite a channel member** — analogue `conversations.invite`. Inputs: channel, person identifier(s). Refusals: `not_in_channel` (inviter must be a member), `already_in_channel`, `user_not_found`, self-invite. Invitation creates Pending E3 rows; it does not page and does not authorize.
- **Post a channel message** — analogue `chat.postMessage` (`client_msg_id` for retry dedup). Inputs: channel, `text`, optional `client_msg_id`. Effect: root message with new `ts`, `thread_parent_id` null. Refusals: unknown/archived channel, empty text (`no_text`), caller not a member (`not_in_channel`), over-long text (`msg_too_long`), reused `client_msg_id` from a different body.
- **Reply in the thread** — analogue `chat.postMessage` with `thread_ts`. Inputs: channel, parent `ts`, `text`. Effect: reply message carrying `thread_parent_id`; parent `reply_count`/`latest_reply` update. Refusals: parent not found in that channel, parent is itself a reply (local strictness: require a root parent so the thread stays single-level), channel archived.
- **List thread replies** — analogue `conversations.replies`. Inputs: channel, parent `ts`, pagination. Returns parent then replies oldest→newest with `has_more` semantics. Needed to read the diagnostics engineer's and security officer's updates before writing the merchant notice.
- **Search channel messages** — analogue `search.messages` (`query`, `count ≤ 100`, `page`, `sort: score|timestamp`, `sort_dir`). Effect: ranked matches with channel, author, `ts`, text, permalink-equivalent. Must support scoping terms (channel/incident, e.g. `MRC-API-0419`) and return `total` + empty result set rather than an error when nothing matches. **Adaptation:** Slack search is an index that may lag and requires a search-scoped credential; AlertBridge's search must be deterministic and immediate over stored messages, so ranking and modifier support are local design choices, not Slack's exact grammar.

**Merchant mail**
- **Send a merchant notice** — analogue SendGrid `POST /v3/mail/send`. Inputs: `incident_ref`, merchant, `recipients[]`, `subject`, `body_text`, optional `body_html`, `notice_type`, `supersedes_notice_ref`, `impact_calculation_ref`, quoted figures with unit labels. Effects: notice created with `version`, `sent_at`, `provider_message_id`, `delivery_status: accepted`. Refusals: no recipients; recipient not in the merchant's contact reference data; missing `body_text`/`subject` (SendGrid 400 with `errors[].field`); `correction` without `supersedes_notice_ref`; `correction` citing the **same** impact calculation as the notice it corrects (see §5). Never mutates a previously sent notice.

**Status advisories**
- **Publish a status advisory** — analogue Statuspage `POST /v1/pages/{page_id}/incidents` with `name`, `status`, `impact`, `body`, component statuses, `deliver_notifications`. Inputs as per E6. Effects: version 1 with `standing: published`. Refusals: status/impact outside the closed vocabularies (422-equivalent); body missing required elements; a currently published advisory exists for the same service (must go through supersession — **local** rule, Statuspage itself permits concurrent incidents); `impact_calculation_ref` required when the body states measured error/latency/credit figures.
- **Advance the advisory status** — analogue Statuspage `PATCH` appending an `incident_update` (`investigating → identified → monitoring → resolved`, with `deliver_notifications`). Inputs: advisory identifier + the version the caller believes is current, new status, update body, optional component-status changes. Effect: an appended update on the current published version (Statuspage keeps one incident record and appends updates) and, locally, a new minor revision reference. Refusals: stale version (caller names an outdated version — reject rather than silently applying), illegal/unknown status, update body empty. Moving backwards (e.g. `monitoring → investigating`) is allowed by Statuspage and must be allowed here for the reopen path.
- **Supersede a status advisory** — the correction path: a *new version* replacing the published one. Inputs: superseded advisory identifier, `reason`, full new advisory content (`status`, `impact`, `body`, component statuses), new `impact_calculation_ref`. Effects: new version `n+1` becomes `published`; previous version becomes `superseded` with `superseded_by_ref` and remains retrievable; notification delivery recorded. Refusals: target not the current published version; a corrected figure cited from the same calculation as the superseded version (source of the change must be visible); missing `reason`. **Adaptation:** Statuspage would express this as another `incident_update` on the same incident; AlertBridge's explicit version fork exists so IncidentHub can pin the version of record.
- **Withdraw a status advisory** — analogue Statuspage `DELETE /v1/pages/{page_id}/incidents/{incident_id}` (204). Inputs: advisory identifier, required `reason`. Effect: `standing: withdrawn`, no further notifications, record and history retained. Refusals: already withdrawn; withdrawing a superseded version when a newer version is published (the current version is the only valid target); missing reason. **Adaptation:** Statuspage deletes; AlertBridge never deletes published communication (audit requirement), so the DELETE analogue is a terminal standing value.

## 5. State & Rules

**R1 — Identity and authority boundaries.** The operator is one signed-in coordinator; no tool accepts an actor, role, token, or password, and no peer party signs in. A page, acknowledgement, war-room membership, notice, or advisory is a *communication* fact. None of them is authorization, clearance, containment, severity, calculation, or resolution. Consequential facts from AccessGate (containment action on `MRC-API-0419`, action start, grant standing) and from TelemetryCalc (number, window, unit, burn, USD credit) may only be **quoted**; the coordinator cannot widen containment scope, reinstate a principal, restate a superseded figure, or change severity.

**R2 — Incidents are references, not AlertBridge records.** Every page, room, notice and advisory carries the business key `INC-2026-0720-01` and the shared scope (`checkout-edge`, `usw2-prod-01`, `CFG-2026-0720A`, 08:42 local start). AlertBridge never creates, renumbers, or resolves an incident and holds no IncidentHub internal identifier. A page for an incident key with no supplied scope facts is refused (it would page the wrong person with the wrong context).

**R3 — Paging lifecycle.** `triggered → acknowledged`, or local `triggered → expired / auto_escalated`. Dispatch requires a responder whose on-call window contains the dispatch instant (PagerDuty on-call windows are half-open ISO-8601 intervals with an offset). One dedup key yields at most one active page: a repeated request returns the existing page rather than re-paging. Acknowledgement must come from the paged responder, not earlier than dispatch and not later than current_time; each acknowledgement appends an audit entry, and a second acknowledgement is a conflict/no-op, not a rewrite of the first. Expiry/escalation thresholds are **local and unverified** (PagerDuty escalation timing lives in escalation policies); Draft may seed a single quiet, non-triggering default and must not auto-page anyone at 09:00 local.

**R4 — War-room rules.** One active room per incident (local). Channels are named by slug; collisions refuse rather than reuse. Only members may post or reply; invitations require the inviter to be a member. Threads are single-level: a reply's `ts` cannot be used as a new parent (local strictness over Slack's permissive behaviour). Messages are immutable text after posting except for an `edited_at` marker with the new body preserved alongside the original — no silent history rewriting, because IncidentHub later cites these messages as evidence. Search returns `total: 0` for a no-match query (e.g. searching `MRC-API-0419` before anyone typed it) and must never fabricate hits.

**R5 — Merchant-notice versioning and correction.** Notices are append-only per merchant: `version` increments, prior versions stay retrievable, and `correction` requires `supersedes_notice_ref` plus a *newer* `impact_calculation_ref` than the corrected notice cited. A notice may omit `impact_calculation_ref` only when it contains no measured figures (the pre-calculation "we are investigating" notice). Notice content must quote the calculation's window and unit-labelled p99; if the coordinator prefers seconds it must convert from the documented milliseconds (÷1000) and label `s` — no conversion without explicit source and target units. `accepted` (SendGrid 202) is never presented as delivered.

**R6 — Advisory lifecycle, standing and versions.** Closed vocabularies: `status ∈ {investigating, identified, monitoring, resolved}`, `impact ∈ {none, minor, major, critical}`, component statuses `{operational, degraded_performance, partial_outage, major_outage}`, standing `{published, superseded, withdrawn}`. Transitions: publish → published v1; advance-status appends updates on the current version (forward or backward); supersede forks v(n+1) and retires v(n) as `superseded` (retrievable, no longer of record); withdraw is terminal for the current version and requires a reason. Every write names the version it expects to act on and is refused when stale — this is the guard that keeps IncidentHub's cited advisory consistent with what is actually public.

**R7 — Evidence freshness (the alternate path).** A supersession is legitimate only when its basis actually changed: a different `impact_calculation_ref` (TelemetryCalc issued a newer numbered version after a late telemetry batch or after retry attribution moved off `MRC-API-0419`), a failed ForensicBox patch/diff, or a revised containment from AccessGate. Correspondingly, the coordinator must (a) supersede the advisory, (b) send a `correction` merchant notice, and (c) report both new references so IncidentHub can keep the incident open/reopen it while preserving earlier timeline and digest versions. If a correction states that attribution moved to a different principal, the containment sentence must be removed/updated to match AccessGate — the coordinator may not assert containment of a principal AccessGate has reinstated.

**R8 — Mistakes and unsent drafts.** Wrong recipient, wrong channel, wrong incident key, wrong advisory version, and a notice drafted but not sent are all covered: a draft that was never accepted by the mail tool does not exist as a sent notice (and cannot be superseded); a notice sent to the wrong contact is corrected by a new `correction` notice, never edited; a message posted to the wrong channel is superseded by an explicit correction message in the right channel (no deletion); an advisory published with a wrong figure is superseded (never edited, never withdrawn-and-republished as if new, because the withdrawn record must remain visible). Withdrawal is only for communication that should never have been public.

**R9 — Time.** All timestamps are `America/Los_Angeles`-anchored and rendered in UTC ISO-8601 in records, with local time (`PDT`, `UTC-7`) in human-facing bodies. `default current_time = 2026-07-20T16:00:00Z`. No future-dated dispatch, acknowledgement, publish, or send is accepted (SendGrid's `send_at` scheduling analogue is out of scope and must not be offered). At 09:00 local, zero pages, rooms, messages, notices and advisories exist for `INC-2026-0720-01`; every one is created through the tools at or after the opening instant.

**Unknowns left to Draft:** local ID formats, page/advisory numbering presentation, expiry and auto-escalation thresholds, search scoring, shortlink syntax, exact Advisory/Notice JSON envelopes and error envelopes, and whether acknowledgement is an attribute or a child record. Vendor details I did not verify this run and that Draft must not present as fact: PagerDuty's exact HTTP status on `incident_key` merge, whether `urgency` defaults to `high` or to the service's urgency rule, Statuspage's exact 422 error body, `search.messages` pagination key duplication, and SendGrid Email Activity `status` enumeration.

## 6. Reference Data

Needed because paging, inviting, and mailing all require an authoritative directory the coordinator cannot free-type into live channels.

- **Responder directory / on-call roster** (≤10 rows; PagerDuty-style `user` + `schedule` + `escalation_level` + on-call window with offset). Representative: Dana Whitfield — Diagnostics & Forensics, `usw2` primary on-call, window `2026-07-20T07:00:00-07:00`→`2026-07-20T19:00:00-07:00`, escalation level 1; Marcus Oyelaran — Security Duty Officer, level 1 for security escalation; Priya Raman — Reliability & SLA analyst, business hours; the coordinator and incident commander. This is what `page_oncall_responder` and channel invitations resolve against; a person not on call cannot be paged.
- **Merchant contact list** — Harborline Wholesale, Enterprise tier: named technical/NOC contact(s) with role and email, plus an optional billing contact for credit statements. Static-ish AlertBridge-owned reference (enterprise notification roster), not a peer record; Enterprise entitlement to receive incident notices and credits is a shared fact of the tier, not an AlertBridge eligibility computation.
- **Service & component directory** — `checkout-edge` (the only component in scope), cluster `usw2-prod-01`, plus the closed vocabularies from R6 (advisory status, impact, component status). Statuspage-style component references are what advisories point at.
- **War-room naming convention** — incident-key slug (e.g. `inc-2026-0720-01`), kept in reference data so channel creation is deterministic.
- **Prior advisory history** — at most one older, already-`resolved` advisory for `checkout-edge` dated well before 2026-07-20 (e.g. `2026-06-11`), used to demonstrate the version chain and to prove that "current published version for `checkout-edge`" is empty at 09:00 local. It must not reference `INC-2026-0720-01`.
- **Do not seed:** any page, acknowledgement, war room, message, merchant notice, or advisory for the 20 July incident; those are 09:00-era outputs and must be produced by the workflow.

## 7. Response Examples

Verified source shapes only, minimal. Local AlertBridge envelopes (record/list/pagination/error JSON) are unverified by design and left to Draft; no vendor id, path, or header becomes AlertBridge's contract.

**PagerDuty REST API v2 — `GET /oncalls` (documented fields; timestamps with offset, `more`/`limit`/`offset` pagination):**
```json
{ "oncalls": [ { "escalation_policy": {"id":"P1A2B3C","type":"escalation_policy_reference","summary":"usw2 diagnostics"},
                 "escalation_level": 1,
                 "schedule": {"id":"P9Z8Y7","type":"schedule_reference","summary":"usw2 diag primary"},
                 "user": {"id":"P4W5X6","type":"user_reference","summary":"Dana Whitfield","email":"dana.whitfield@example.com"},
                 "start": "2026-07-20T07:00:00-07:00",
                 "end": "2026-07-20T19:00:00-07:00" } ],
  "more": false, "limit": 25, "offset": 0 }
```

**PagerDuty — create incident (request requires `title` + `service`; `incident_key` dedups) and acknowledge via update:**
```json
{ "incident": { "type": "incident", "title": "checkout-edge 429/503 retry storm",
                "service": {"id":"PSVC01","type":"service_reference"},
                "incident_key": "INC-2026-0720-01",
                "urgency": "high",
                "body": {"type":"incident_body","details":"CFG-2026-0720A rolled out 08:42 local; retry bursts from MRC-API-0419"} } }
```
```json
{ "incident": { "id":"PINC42","incident_number":42,"status":"triggered","urgency":"high",
                "incident_key":"INC-2026-0720-01","created_at":"2026-07-20T16:04:12Z",
                "html_url":"https://example.pagerduty.com/incidents/PINC42" } }
```
`PUT /incidents/PINC42` with `{"incident":{"type":"incident_reference","status":"acknowledged"}}` returns the incident with `"status":"acknowledged"`; the audit trail appears in `GET /incidents/PINC42/log_entries` as `type: "acknowledge_log_entry"` with `agent`, `created_at`, and `channel`.

**Slack `chat.postMessage` — success and the `ok:false` error vocabulary:**
```json
{ "ok": true, "channel": "C0INCIDENT", "ts": "1753027452.000100",
  "message": { "type":"message", "user":"U0COMMS", "text":"War room open for INC-2026-0720-01", "ts":"1753027452.000100" } }
```
```json
{ "ok": false, "error": "channel_not_found" }
```
(Documented error strings include `channel_not_found`, `not_in_channel`, `is_archived`, `no_text`, `msg_too_long`, `already_in_channel`, `cant_invite_self`, `user_not_found`, `name_taken`, `ratelimited`.) `conversations.replies` returns the parent with `thread_ts`, `reply_count`, `latest_reply` followed by replies oldest→newest, with `has_more`. `search.messages` returns `messages.total` plus `matches[]` carrying `channel {id,name}`, `user`, `ts`, `text`, `permalink`, and pagination metadata.

**Statuspage API v1 — create incident (201) then PATCH appending an `incident_update`:**
```json
{ "id": "9k3v2m", "name": "checkout-edge elevated 429/503 responses",
  "status": "investigating", "impact": "major",
  "shortlink": "https://stspg.io/xxxx",
  "created_at": "2026-07-20T16:22:00Z", "updated_at": "2026-07-20T16:22:00Z",
  "components": [ { "id": "cmp-checkout-edge", "name": "checkout-edge", "status": "partial_outage" } ],
  "incident_updates": [ { "id": "upd-1", "incident_id": "9k3v2m", "status": "investigating",
      "body": "Between 08:42 and 09:00 PDT ...", "created_at": "2026-07-20T16:22:00Z",
      "display_at": "2026-07-20T16:22:00Z", "deliver_notifications": true } ] }
```
`PATCH` with `{"incident":{"status":"identified","body":"..."}}` returns the incident with an additional `incident_updates` entry; `DELETE` returns 204.

**SendGrid v3 Mail Send — accept vs. validation failure:**
```
POST /v3/mail/send  ->  202 Accepted, empty body, header: X-Message-Id: <id>
```
```json
{ "errors": [ { "message": "The subject is required. You can get around this requirement if you use a template with a subject defined or if every personalization has a subject defined.",
                "field": "subject", "help": null } ] }
```
(400; other documented failures include 401 invalid key, 413 payload too large, 429 rate limit.) `GET /v3/messages` in the Email Activity API exposes `msg_id`, `to_email`, `subject`, `status`, `last_event_time` — the real delivery evidence source, **not** modelled here (no external service, no webhooks); AlertBridge's `delivery_status` beyond `accepted` is a documented **adaptation**.