1. **Direction**
Build `OpsChronicle`, the Incident Commander's environment inside KubeChronicle: a writable incident causal graph with a hard 4,096-character consolidated incident memory, service-owner paging, war-room threads, and versioned customer status advisories for `INC-K8S-4092`. It fills the gap of *incident record and customer communication* — the one thing no other KubeChronicle member owns (ClusterControl answers cluster state, RepoASTBox code, TraceSQLVault telemetry, ChangeGate permissions).

2. **Overview**
One signed-in Incident Commander for Northstar Cloud Platform works `INC-K8S-4092` (service `checkout-gateway`, cluster `PROD-US-CENTRAL-K8S`, namespace `checkout-prod`) from opening instant `2026-08-18T15:00:00Z` = `09:00` MDT; the incident itself was detected at `08:40` local = `2026-08-18T14:40:00Z`. Two connected workflows: (a) *record* — the commander transcribes facts owned by other members (commit `c8f41a2`, `cron/wal-log-compactor` suspended, `pvc-ledger-wal-01` at 63.04 GiB / 64.0 GiB = 98.5 %, HTTP 500/503 at 18.4 % and p99 2,840 ms against an SLO cap of 400 ms, webhook `WHK-PARTNER-09` at 420 req/s) into typed graph nodes and cause→effect edges, then consolidates a bounded summary; (b) *coordinate and publish* — page the service owner, run the war-room thread, publish a versioned customer advisory and later supersede it on restoration or canary promotion.

Source grounding: the advisory lifecycle is modelled on the **Atlassian Statuspage API v1** incidents/incident-updates resources (status and impact enums, append-only `incident_updates`, superseding `PATCH`/new update rather than editing history); the paging record is modelled on **PagerDuty REST API v2** incident notes and `GET /oncalls` (escalation policy → schedule → user with `start`/`end` coverage windows); war-room threads are modelled on the **Slack Web API** `chat.postMessage` parent/`thread_ts` reply model. There is **no public vendor API for a "causal incident graph"** or for a character-bounded incident memory; those two are simulator adaptations justified by postmortem practice (Google SRE Workbook, "Postmortem Culture: Learning from Failure": trigger, contributing/root causes, impact, recorded blamelessly) and are labelled as such below. Every node, edge, page, message, summary and advisory is created by the operator through tools — nothing except reference data and the incident record exists at `15:00:00Z`. Out of scope: cluster actions, code edits, telemetry reads, permit/quarantine decisions, real notification delivery, authentication tokens, cross-member database access.

3. **Entities**
Ownership is local: OpsChronicle stores citations of other members' facts (owner + locator strings), never their data.

- **Incident** (`INC-K8S-4092`, prerecorded, 1 opening record). Purpose: the case every other entity hangs off. Fields: `incident_id` = `INC-K8S-4092`; `service` = `checkout-gateway`; `cluster` = `PROD-US-CENTRAL-K8S`; `namespace` = `checkout-prod`; `title`; `detected_at` = `2026-08-18T14:40:00Z` (`08:40` MDT); `opened_at`; versions in play `canary_version` = `v2.14.0`, `last_known_good_version` = `v2.13.4`; local `state` (open/monitoring/closed — simulator choice, not a Statuspage field). Not owned: the HTTP/SLO symptom values are strings the commander *records* as nodes; the incident record may carry the opening observed values as context but the graph is the citation of record.
- **CausalNode** (created by operator). Purpose: one evidence-backed entity or observation in this incident. Identity: unique by `(incident_id, node_type, ref)` — re-upserting the same triple updates the record instead of duplicating it. Fields: `node_id` (local id), `incident_id`, `node_type` (closed vocabulary, Reference Data), `ref` (natural business key, e.g. `c8f41a2`, `cron/wal-log-compactor`, `pvc-ledger-wal-01`, `checkout-gateway`, `WHK-PARTNER-09`, `http-5xx-rate`, `p99-latency`), `label`, `evidence_source` (one of `TraceSQLVault|RepoASTBox|ClusterControl|ChangeGate|OpsChronicle` — static codes), `evidence_ref` (free locator such as `ERR-STREAM-4092#page-3`, `/repos/checkout-gateway/src/storage/wal_writer.py@c8f41a2`, `ClusterControl:pvc-ledger-wal-01`), `attributes` (string→string/number map for cited measurements such as `{"quota_gib": 64.0, "used_gib": 63.04, "utilization_pct": 98.5}` or `{"wal_autocheckpoint": 0}`), `state` = `active|retracted` (default `active`), `retraction_reason` (required when retracting), `created_at`, `updated_at`. Constraint: `node_type`, `ref` and `incident_id` are immutable after creation — a wrong identity is retracted and a new node created; attributes/label are mutable.
- **CausalEdge** (created by operator). Purpose: directed cause→effect claim between two active nodes of the same incident. Identity unique by `(incident_id, from_node_id, to_node_id, relation)`. Fields: `edge_id`, `incident_id`, `from_node_id`, `to_node_id`, `relation` (closed vocabulary: `caused`, `contributed_to`, `amplified`), `note`, `evidence_source`, `evidence_ref`, `state` = `active|retracted`, `retraction_reason`, `created_at`. Graph-level invariant: acyclic, no self-loops, endpoints must be `active` nodes of the same incident.
- **IncidentSummary** (operator-supplied text, never generated). Purpose: the bounded recall record. Fields: `summary_id`, `incident_id`, `version` (1, 2, 3… strictly increasing by one), `content` (Unicode code points; **≤ 4,096** — the shared hard bound), `char_count`, `content_sha256` (idempotency), `consolidated_at`, `supersedes_summary_id`, `graph_snapshot` = `{node_count, edge_count}` at consolidation time. Prior versions are retained read-only.
- **Page** (on-call notification record). Fields: `page_id`, `incident_id`, `service`, `owner_id` + `owner_name` (resolved from the service-owner directory, never invented from caller input), `team`, `escalation_policy_code`, `escalation_level` (integer ≥ 1), `on_call_start` / `on_call_end` (coverage window; `on_call_end` is legitimately in the future), `reason`, `urgency` (closed vocabulary), `status` = `paged` at creation (local; no real ack/delivery round-trip is simulated), `created_at`. Immutable after creation.
- **WarRoomMessage**. Fields: `message_id` (Slack-style `ts` string `"<epoch_seconds>.<microseconds>"`, unique and lexicographically orderable within the incident), `incident_id`, `thread_id` (equal to the parent `message_id`; replies carry the parent's id), `is_thread_root` (bool), `body` (non-empty, local cap 4,000 chars), `author` (the signed-in commander; no `acting_as` parameter), `posted_at`. Immutable.
- **StatusAdvisory**. Purpose: the customer-facing, versioned status-page record. Fields: `advisory_id`, `incident_id`, `version` (starts at 1, +1 per supersede), `status` (closed Statuspage-style enum, Reference Data), `impact` (closed enum `none|minor|major|critical`), `body` (customer-safe text, non-empty, local cap 4,096 chars), `affected_component_codes` (subset of the status-page component catalogue), `published_at`, `published_at_local` (MDT rendering, e.g. `2026-08-18T09:22:41-06:00`), `state` = `published|superseded`, `superseded_by_advisory_id`, `superseded_at`, `supersede_reason`. `body`, `status`, `impact`, `version` are immutable once published; correction is always a new version.

4. **Tools**
All are operator-scoped: no login, session, token, password or `acting_as` inputs. Times default to the environment clock (opening `2026-08-18T15:00:00Z`); any operator-supplied `at` must satisfy `14:40:00Z ≤ at ≤ now` with no skew tolerance and no future scheduling.

**Discovery**
- **`get_incident`** — read the `INC-K8S-4092` case: service, cluster, namespace, `detected_at`, canary/stable versions, `state`, plus counters (`node_count`, `edge_count`, current `summary_version`, `advisory_version`, open page/message counts). Precondition for everything else: any write naming an unknown `incident_id` is refused.
- **`get_status_advisory`** — read one advisory by `advisory_id`, or the current one for an incident; returns the full version history as a chain with each version's `state`, `superseded_by_advisory_id`, and bodies intact. This is the customer-visible endpoint of the workflow.

**Causal graph (adaptation; no public vendor contract)**
- **`upsert_causal_node`** — inputs `incident_id`, `node_type`, `ref`, `label`, `evidence_source`, `evidence_ref`, optional `attributes`, optional `state`/`retraction_reason`. Effect: create, or update an existing `(incident_id, node_type, ref)` record (returns `created` true/false plus `node_id`). Refusals: unknown `node_type`; unknown `evidence_source`; empty `ref`; attempt to change `node_type`/`ref`/`incident_id` of an existing node; `state=retracted` without a reason; adding evidence fields whose source string exceeds a local length bound (mark as local). Retracted nodes stop appearing in `query_causal_subgraph` output and cannot be endpoints of new edges.
- **`link_causal_edge`** — inputs `incident_id`, `from_node_id`, `to_node_id`, `relation`, optional `note`, `evidence_source`, `evidence_ref`, optional `state`. Effects: creates the edge and returns `edge_id`; identical quad is idempotent (`created=false`). Refusals: unknown node; endpoints belonging to a different incident; either endpoint `retracted`; self-loop; relation outside `{caused, contributed_to, amplified}`; duplicate quad in a different direction (allowed as a distinct edge, but see cycle rule); edge that would create a cycle — refused with the offending path so the operator can correct the direction. `state=retracted` retires a wrong edge by exact quad, requires `retraction_reason`.
- **`query_causal_subgraph`** — inputs `incident_id`, optional `root_node_id`, `direction` = `downstream|causes|both` (default `both`), `max_depth` (default 3, cap 5), optional `node_types`, `relations`, `include_retracted` (default false). Returns matched `nodes`, the induced `edges`, and the enumerated `paths` from root in deterministic order (root first, then BFS by depth then `node_id`); empty graph returns empty arrays, not an error; unknown root returns an error. Bounded output (local cap on returned nodes, e.g. 200) with `truncated: true` when hit.

**Bounded memory**
- **`consolidate_incident_summary`** — inputs `incident_id`, `content`, optional `supersedes_summary_id` (must equal the current version). Effect: validates length in code points; if `content` exceeds 4,096 it **refuses** with `char_count`, `limit: 4096`, `overage` and leaves the previous version current — no silent truncation, ever. Identical content (same `sha256`) returns the existing version with `created=false`. Otherwise stores version *n+1*, sets `graph_snapshot`, and returns `summary_id`, `version`, `char_count`.
- **`get_incident_summary`** — returns the current summary, or a named `version`; includes `char_count`, `consolidated_at`, `graph_snapshot` and the list of historical versions. Empty state returns `current: null` (not an error) so the commander can see nothing is consolidated yet.

**Coordination**
- **`page_service_owner`** — inputs `incident_id`, `service`, `reason`, `urgency`, optional `escalation_level` (default 1). Effect: resolves the owner from the service-owner directory (service → team → escalation policy → current on-call at level *n*), records a `Page` with `on_call_start`/`on_call_end`, returns `page_id`. Refusals: unknown service (returns the list of known service codes); no rotation covering the current instant; `reason` empty; duplicate page for the same `(incident, service, owner_id, reason)` returns the existing `page_id` with `created=false` instead of paging twice. PagerDuty's `from` / `user` identity is **omitted** here because the operator is already signed in — a deliberate adaptation.
- **`post_war_room_update`** — inputs `incident_id`, `body`. Effect: creates a thread root, returns `message_id` (= `thread_id`) and `posted_at`. Refusals: empty body; body over the local cap.
- **`reply_war_room_thread`** — inputs `incident_id`, `thread_id`, `body`. Effect: appends a reply, returns its `message_id` and `thread_id`. Refusals: unknown `thread_id`; `thread_id` that is a reply rather than a root; thread belonging to a different incident (mirrors Slack's `thread_not_found` / `invalid_thread_ts` failure class). Messages are immutable — a wrong statement is corrected by a follow-up reply, never an edit.

**Publication**
- **`publish_status_advisory`** — inputs `incident_id`, `status`, `impact`, `body`, `affected_component_codes` (optional, from the component catalogue). Effect: creates version 1, `state=published`. Refusals: unknown `status`/`impact`/component code; empty or over-long `body`; **an already-published, not-yet-superseded advisory exists for this incident** → refuse and direct the caller to `supersede_status_advisory` (this keeps the timeline append-only).
- **`supersede_status_advisory`** — inputs `incident_id`, `advisory_id` (must be the incident's current published version), `status`, `impact`, `body`, `reason`, optional `affected_component_codes`. Effect: marks the target `superseded` with `superseded_at` + `superseded_by_advisory_id` and creates version *n+1* with `state=published`, `supersedes_advisory_id`. Refusals: advisory already superseded (must target the current one); version out of sequence; missing `reason`; invalid enum values. Published bodies are never mutated.

Draft may trim to the 10 contracts named in the ecosystem brief plus these getters within its own budget; the graph/summary/paging/messaging/advisory capabilities above are the required set.

5. **State & Rules**
- **Opening state (fixed).** At `2026-08-18T15:00:00Z` the incident record exists and the case is active; there are zero causal nodes, zero edges, no summary, no pages, no war-room messages and no advisory. Nothing is rolled back, resumed, patched, quarantined or published. The graph, summary and advisory for the completed case must be produced through the normal tool sequence at the proper times — no seeded postmortem.
- **Citation rule.** OpsChronicle does not verify other members' facts and does not re-derive them. Every substantive node/edge requires `evidence_source` + `evidence_ref`; the tool validates only that the source is a known member code and the ref is non-empty (local heuristic, not a cross-member lookup). A node may cite `OpsChronicle` only for the commander's own records (pages, messages, advisories). Caller assertions cannot contradict known predecessor events: a node claiming `suspended: false` for `cron/wal-log-compactor` before any ChangeGate unlock/ClusterControl action exists is the operator's citation and is stored with its source; the *record* remains a claim with provenance, not a second copy of cluster truth. State this provenance-only semantic in the tool descriptions so the advisory never becomes a permission to act.
- **Graph invariants.** Unique node identity by `(incident, node_type, ref)`; unique edge by `(incident, from, to, relation)`; acyclic; no self-loops; endpoints active and in the same incident; retracting a node implicitly hides its incident edges from queries without deleting them (so a wrong identity is recoverable and auditable). Upsert is idempotent, retraction requires a reason, and no tool hard-deletes anything.
- **Identity/time/retraction correction coverage.** Mistaken `ref`/`node_type` (wrong commit, wrong cronjob): retract + create. Mistaken edge polarity or wrong pair: retract by exact quad + relink. Mistaken page recipient: pages are immutable; correct by a new page to the right on-call plus a war-room note naming the erroneous `page_id`. Mistaken advisory content/status/impact: `supersede_status_advisory` only — never an in-place edit — and the erroneous version stays readable with `state=superseded`. Mistaken war-room text: reply correction. Timestamps: any supplied `at` before `14:40:00Z` or after the current instant is refused.
- **Memory rule.** 4,096 code-point hard cap, refuse-don't-truncate, monotonic versions, prior versions retained; consolidation is purely a length/identity/digest validation because no text is generated (determinism requirement).
- **Advisory lifecycle (documented Statuspage semantics, locally adapted).** Status vocabulary is Statuspage's incident set — `investigating`, `identified`, `monitoring`, `resolved`, `postmortem`; `impact` is `none|minor|major|critical`; each publish is an appended `incident_update`-style record and the customer page reflects the latest non-superseded one. Scheduled-maintenance statuses (`scheduled`, `in_progress`, `verifying`, `completed`) exist in the source product but are excluded here. Notification delivery (`deliver_notifications`, tweets) is **not** simulated: publishing changes only this environment's status-page record.
- **Alternate/regression path rules.** If `WHK-PARTNER-09` demonstrates backoff compliance and requests restoration, the officer restores it in ChangeGate; if compaction has taken `pvc-ledger-wal-01` below 40 % and `v2.14.1` is promoted after review, ChangeGate issues a canary permit. In either case the commander supersedes the advisory with a new version stating restoration or canary status. Without those conditions nothing supersedes: the original advisory, quarantine and rollback state stand, and `supersede_status_advisory` must not be used speculatively (no status may jump backwards from `resolved` to `investigating`; a post-resolution advisory must move forward in the Statuspage sequence — mark this ordering as a local rule since Statuspage itself does not enforce it).
- **Page/coverage rules.** Owner resolution is deterministic from the directory (PagerDuty `oncalls` model: escalation policy, level, schedule, `start`/`end`); no owner is ever accepted as free text. Rotation end times legitimately lie in the future (`2026-08-18T18:00:00-06:00` style); an expired rotation is not a valid page target.
- **Unknowns left to Draft.** Local ID formats (`node_id`, `page_id`, `message_id`, `advisory_id`), the numeric node cap for subgraph queries, the 4,000-char message cap, the advisory body cap (4,096 is a local alignment with the only brief-fixed bound), incident `state` vocabulary, and whether cabin/config-setting nodes use `node_type` `commit` or a separate `config_setting` value (recommend folding into the commit node's `attributes`, e.g. `{"wal_autocheckpoint": 0}` → after patch `1000`).

6. **Reference Data**
Static lookup data only; no fixtures for nodes, edges, pages, messages, summaries or advisories (those start empty and are created through tools).
- **`node_types`** (8, closed): `service` (checkout-gateway), `deployment` (checkout-gateway rollout revisions/canary v2.14.0), `commit` (c8f41a2, a19b044), `cronjob` (cron/wal-log-compactor), `pvc` (pvc-ledger-wal-01), `webhook` (WHK-PARTNER-09), `symptom` (http-5xx-rate, p99-latency, sqlite-full), `remediation` (rollback/compaction/hotfix actions). Needed to keep the graph typed and to drive `query_causal_subgraph` filters — and to let a reviewer distinguish "suspended CronJob" from "code defect".
- **`edge_relations`** (3, closed): `caused` (necessary), `contributed_to` (contributing factor), `amplified` (aggravating). Needed for the three-factor chain: webhook `amplified` pvc growth; commit `caused` checkpoint disablement; cronjob suspension `caused` pvc growth; pvc `caused` `sqlite-full`; `sqlite-full` `caused` `http-5xx-rate`.
- **`advisory_status`** (5, from Statuspage): `investigating`, `identified`, `monitoring`, `resolved`, `postmortem`.
- **`advisory_impact`** (4, from Statuspage): `none`, `minor`, `major`, `critical` (opening state suggests `major`, but the value is the officer/commander's choice at publish time — not a brief-fixed constant).
- **`page_urgency`** (3, local): `high`, `low`, `critical`.
- **`evidence_sources`** (5, static): `TraceSQLVault`, `RepoASTBox`, `ClusterControl`, `ChangeGate`, `OpsChronicle` — the citable fact owners; a static code list, not a live integration.
- **`service_owners`** (3 entries, static directory with mutable rotation windows): `checkout-gateway` → team "Payments Platform", escalation policy `EP-CHECKOUT`, level-1 on-call `OC-PAY-PRIMARY`, level-2 `OC-PAY-SECONDARY` (covers `2026-08-18T06:00:00-06:00`–`2026-08-18T18:00:00-06:00`); `checkout-web` → "Storefront"; `payments-ledger` → "Ledger Platform". `SRE-ONCALL-302` is the on-call SRE named in `SOP-SRE-219` and belongs to ChangeGate's clearance data — OpsChronicle does not re-host clearance, only pageable service owners.
- **`status_components`** (3 entries, Statuspage-style codes): `checkout-api` "Checkout API", `payments-processing` "Payments Processing", `webhook-delivery` "Partner Webhook Delivery"; used by `publish_status_advisory` / `supersede_status_advisory` to state customer-visible scope.

7. **Response Examples**
Only the three source products are verified; all OpsChronicle graph/summary/page/thread/advisory JSON is a **local adaptation** — this run had no documentation access, so exact vendor schemas are from knowledge of the named public references (Atlassian Statuspage API v1 "Incidents" and "Incident Updates"; PagerDuty REST API v2 "Incident Notes" and "On-Calls"; Slack Web API `chat.postMessage`). Local envelopes, ids, pagination and error bodies are left to Draft.

**(a) Statuspage API v1 — create incident update (`POST /v1/pages/{page_id}/incidents/{incident_id}/incident_updates`)**, documented shape; note the append-only updates array and nullable notification/tweet fields:
```json
{
  "id": "b8k6xd1xc1p6",
  "incident_id": "kctbh9vrtdwd",
  "status": "identified",
  "body": "WAL compaction re-enabled; checkout-gateway rolling back to v2.13.4.",
  "created_at": "2026-08-18T15:22:41.000Z",
  "updated_at": "2026-08-18T15:22:41.000Z",
  "display_at": "2026-08-18T15:22:41.000Z",
  "affected_components": [
    { "code": "checkout-api", "name": "Checkout API",
      "old_status": "major_outage", "new_status": "partial_outage" }
  ],
  "deliver_notifications": true,
  "tweet_id": null,
  "custom_tweet": null
}
```
The parent incident object documents `status`, `impact`, `monitoring_at`, `resolved_at` (nullable timestamps), `shortlink`, and an `incident_updates` array — the basis for OpsChronicle's supersede-chain instead of in-place edits.

**(b) PagerDuty REST API v2 — `POST /incidents/{id}/notes`** (201; v2 also requires a `from` email, which OpsChronicle deliberately drops because the operator is signed in):
```json
{
  "note": {
    "id": "PWL7BQO",
    "user": { "id": "PXPGF42", "type": "user_reference", "summary": "Earline Greenholt" },
    "channel": { "type": "api", "summary": "API" },
    "content": "Paging Payments Platform on-call: INC-K8S-4092, pvc-ledger-wal-01 at 98.5% of 64.0 GiB.",
    "created_at": "2026-08-18T15:21:07Z"
  }
}
```
**`GET /oncalls?time_zone=America/Denver&include[]=users`** (envelope documents `more`/`limit`/`offset`; `start`/`end` describe the coverage window and legitimately extend into the future):
```json
{
  "oncalls": [
    {
      "escalation_policy": { "id": "PT20YPA", "type": "escalation_policy_reference", "summary": "Payments Platform" },
      "escalation_level": 1,
      "schedule": { "id": "P7H2ND1", "type": "schedule_reference", "summary": "Payments Platform Primary" },
      "user": { "id": "PXPGF42", "type": "user_reference", "summary": "Earline Greenholt" },
      "start": "2026-08-18T06:00:00-06:00",
      "end": "2026-08-18T18:00:00-06:00"
    }
  ],
  "more": false,
  "limit": 25,
  "offset": 0
}
```

**(c) Slack Web API — `chat.postMessage`** (thread root returns `ts`; replies pass that `ts` as `thread_ts`; errors come back as `ok:false` with strings such as `thread_not_found` / `invalid_thread_ts`, which is the model for `reply_war_room_thread` refusing an unknown thread):
```json
{
  "ok": true,
  "channel": "C0291CHKOUT",
  "ts": "1787066400.000100",
  "message": {
    "type": "message",
    "subtype": "bot_message",
    "text": "INC-K8S-4092: three-factor chain — c8f41a2 wal_autocheckpoint=0, cron/wal-log-compactor suspended, WHK-PARTNER-09 at 420 req/s -> pvc-ledger-wal-01 98.5% -> SQLITE_FULL -> 18.4% 5xx, p99 2840 ms.",
    "ts": "1787066400.000100",
    "username": "OpsChronicle",
    "bot_id": "B0123456"
  }
}
```

**(d) Unverified source shapes.** The causal graph, the 4,096-character summary, and the local advisory/versioning wire format have no public vendor contract (Statuspage supplies the status/impact vocabulary and append-only update model, not a graph or memory API). Draft defines those JSON shapes, ids, list/pagination envelopes and error bodies locally, preserving the field semantics, enums, immutability rules and refusals recorded in sections 3–5; they must not be presented as a real vendor endpoint.