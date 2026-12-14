1. **Direction**
`IncidentHub` — the incident commander's case-and-knowledge console for CascadePay production incidents: numbered incident cases, a seeded runbook/postmortem corpus with genuine BM25 retrieval, a service-dependency & failure-signature graph, and a versioned timeline/context digest whose reference-standing checks gate resolution. It fills the gap no environment owns: the authoritative incident *record* and its evidence links (all other IncidentBridge members own authorization, files, numbers, and messages).

2. **Overview**
One signed-in incident commander works `INC-2026-0720-01` for `checkout-edge` on `usw2-prod-01` after routing bundle `CFG-2026-0720A` degrades checkout at 08:42 PDT. Two connected workflows: (a) *triage & memory* — open the case, search 14 seeded runbooks/postmortems and traverse the dependency/signature graph, append typed timeline entries and hypotheses; (b) *evidence & closure* — record peer references from AccessGate/ForensicBox/TelemetryCalc/AlertBridge as opaque business keys with a standing, compile an immutable versioned digest, and resolve only while every required reference is still active and the digest is fresh; reopen and re-version when a late batch or failed patch changes the basis.

Grounding per mechanism (no single vendor API governs a cross-system incident memory console, and this run has no web access; shapes below are from documented references as known and unverified details are flagged): PagerDuty REST API v2 for incident identity/`incident_number`/status/`resolved_at` nullability and immutable typed `log_entries`; FireHydrant incidents API for milestone vocabulary; Backstage software-catalog API for directional `relations`; Lucene `BM25Similarity` (k1=1.2, b=0.75) and Robertson & Zaragoza (2009) for scoring; Google SRE Workbook postmortem template for document structure; RFC 9110 §15.6.4 and RFC 6585 §4 for the 503/429 signature semantics.

Scope exclusions: no authorization, no filesystem, no arithmetic/SLA computation, no paging or publication — references to those are external keys only.

3. **Entities**

**Incident** — the numbered case, owned here. Fields: `incident_key` (immutable business key, pattern `INC-YYYY-MMDD-NN`, e.g. `INC-2026-0720-01`), `incident_number` (monotonic local integer, display only, per PagerDuty's per-account `incident_number` concept), `title`, `severity` (closed enum `SEV-1..SEV-4`), `service` (`checkout-edge`), `cluster` (`usw2-prod-01`), `suspected_change` (nullable string, e.g. `CFG-2026-0720A`), `suspect_principal` / `affected_merchant` (nullable strings, e.g. `MRC-API-0419` / `Harborline Wholesale`), `detected_at`, `opened_at`, `impact_window_start`/`impact_window_end` (UTC instants; opening case is `2026-07-20T15:42:00Z`–`2026-07-20T16:00:00Z` = 08:42–09:00 PDT), `state` (`open`|`resolved`), `summary`, `hypothesis` (nullable, free text), `revision` (int, starts 1), `resolved_at` (nullable), `resolved_digest_version` (nullable), `reopen_count`, `resolution_history` (append-only: summary, resolved_at, digest version). Relationships: has many timeline entries, references, digest versions.

**TimelineEntry** — append-only, immutable observation on one incident. Fields: local id, `incident_key`, `sequence` (1-based append order), `entry_type` (closed vocabulary, §6), `source_member` (closed enum `IncidentHub|AccessGate|ForensicBox|TelemetryCalc|AlertBridge`), `body` (1–4000 chars), `happened_at` (UTC instant; may be backdated to 15:42Z), `recorded_at` (= current time), `corrects_entry_id` (nullable; the entry this one supersedes), `superseded_by_entry_id` (nullable), `related_reference_ids` (local reference ids). Ordering key: `happened_at`, then `sequence` (PagerDuty log entries are likewise immutable and typed; corrections are new entries, never edits).

**EvidenceReference** — the commander's link to a peer-owned record; IncidentHub never parses it. Fields: local id, `incident_key`, `reference_kind` (closed vocabulary, §6, each bound to exactly one `source_member`), `source_member`, `external_ref` (opaque peer business key, 1–128 chars, no whitespace — not interpreted), `summary` (human-readable claim, ≤500 chars, e.g. "p99 1 840 ms, burn 14.2×, credit USD 0.00"), `applies_to_window_start`/`applies_to_window_end` (nullable UTC instants; supplied for `impact_calculation` and `status_advisory`), `standing` (closed: `active|superseded|withdrawn|revoked|voided|failed`), `standing_changed_reason` (nullable), `captured_at`, `recorded_at`, `supersedes_reference_id` (nullable), `superseded_by_reference_id` (nullable).

**RunbookArticle** — seeded corpus document. Fields: `slug` (`RB-014`, `PM-2025-0311`, `REF-002`), `doc_type` (`runbook|postmortem|reference`), `title`, `service_tags`, `signal_tags` (error classes, symptoms), `severity_scope`, `revision`, `published_at`, `sections` (structured: runbook = Symptoms, Preconditions, Immediate Actions, Verification, Rollback, Escalation; postmortem = Impact, Trigger, Detection, Response, Root Cause, Resolution, Action Items, Lessons Learned per the Google SRE postmortem template), `prior_incident_key` (postmortems), `related_slugs`. Search index is derived deterministically from title/tags/codes/body (§6).

**GraphNode** — knowledge-graph node. Fields: `node_id` (`service:checkout-edge`, `signature:HTTP_429_RATE_LIMIT`, `principal:MRC-API-0419`, …), `node_kind` (closed vocabulary, §6), `name`, `aliases` (search synonyms), `attributes` (typed bag: owner team, tier, protocol, http_status, tier label), `runbook_slug` (nullable; for `runbook` nodes links to `get_runbook`).

**GraphRelation** — directed edge with an inverse label (Backstage-style pairs). Fields: `from_node_id`, `to_node_id`, `relation_type` (closed, §6), `attributes` (nullable: criticality, observed_since).

**IncidentDigest** — immutable versioned context memory. Fields: `incident_key`, `digest_version` (1-based), `compiled_at`, `incident_revision`, `timeline_through_sequence`, `content_hash` (sha256 of canonical serialized digest), `content` (sections: header/metrics, impact window, hypothesis, chronological timeline, evidence grouped by kind with standing, open items, blocking gaps), and derived `is_stale` at read time (true when `incident_revision` < current revision).

4. **Tools** (16; local names/signatures/envelopes left to Draft)

- `open_incident` — create the case. Required: `title`, `service`, `cluster`, `severity`, `detected_at`, `impact_window_start`, `impact_window_end`. Optional: `incident_key` (validated against the pattern; omission auto-allocates `INC-<localdate>-NN`), `suspected_change`, `suspect_principal`, `affected_merchant`, `summary`, `hypothesis`. Effect: state `open`, revision 1, timeline entry 1 (`entry_type: "opened"`). Refusals: duplicate `incident_key`; `impact_window_end <= start`; `detected_at > impact_window_start`; window in the future relative to current time. Warning (not refusal) when `service`/`cluster` is absent from the graph.
- `get_incident` — full case: state, revision, references grouped by kind with standing, latest digest version and `is_stale`, timeline count, resolution history, `blocking_gaps`. Refuses unknown key.
- `list_incidents` — filters `state`, `service`, `severity`, `opened_after`/`opened_before`; `limit` (default 20, max 100) + `offset`; returns `total`. Empty at opening.
- `update_incident` — allowed while `open`: `severity`, `title`, `summary`, `hypothesis`, `suspected_change`, `suspect_principal`, `affected_merchant`, and `impact_window_start/end` **only with** `change_reason`. Window change writes an automatic `impact_update` timeline entry naming old/new values and bumps revision. Refuses on resolved incidents (reopen first); refuses window change with empty reason; refuses setting `impact_window_end <= start`.
- `append_timeline_entry` — `incident_key`, `entry_type`, `body`, optional `happened_at`, `source_member` (default `IncidentHub`), `related_reference_ids`, `corrects_entry_id`. Effect: next `sequence`, `recorded_at` = now, revision +1. Refusals: resolved incident; `happened_at` in the future; `happened_at` before `detected_at`; `corrects_entry_id` from another incident or already corrected.
- `list_timeline_entries` — `incident_key`, optional `since_sequence`, `entry_type`, `order` (`asc` default), `limit` (default 50, max 200) + `offset`; returns entries ordered by `(happened_at, sequence)` and `total`.
- `record_mitigation_reference` — `incident_key`, `reference_kind`, `external_ref`, optional `summary`, `applies_to_window_start/end`, `captured_at` (default now, must be ≤ now), `supersedes_reference_id`. Effect: new reference `standing: active`, revision +1, auto `containment`/`remediation`/`impact_update` timeline entry per kind; when `supersedes_reference_id` is given, that prior reference becomes `superseded`. Refusals: resolved incident; `reference_kind`/`source_member` mismatch; duplicate `external_ref` for the same kind while active; `supersedes_reference_id` from another incident or not `active` (settled history cannot be re-pointed).
- `update_reference_standing` — `incident_key`, reference id, `standing` ∈ `{superseded, withdrawn, revoked, voided, failed}`, `reason`. Refuses: setting `active` (re-activation requires a new reference), reference from another incident, resolved incident. Effect: one-way retirement, revision +1, digest gap.
- `compile_incident_digest` — `incident_key`. Effect: new `digest_version` = latest + 1 with `incident_revision` = current, `timeline_through_sequence` = latest, `content_hash`. Read-only for the case (no revision bump); allowed in either state.
- `get_incident_digest` — `incident_key`, optional `digest_version` (default latest); returns content, `content_hash`, and `is_stale`.
- `resolve_incident` — `incident_key`, `resolution_summary` (20–4000 chars), optional `root_cause`. Enforces §5 closure conditions; on success sets `state: resolved`, `resolved_at` = now, `resolved_digest_version`, appends `state_change` entry, revision +1, returns warnings for a missing `merchant_notice`.
- `reopen_incident` — `incident_key`, `reason` (20–4000 chars). Refuses when already open. Effect: `state: open`, `resolved_at: null`, `reopen_count` +1, revision +1, appends `state_change` entry quoting the reason, prior resolution kept in `resolution_history`.
- `search_runbooks` — `query` (required, non-empty after stopword removal), optional `doc_type`, `service`, `tag`, `limit` (default 5, max 20), `min_score` (default 0.0), `include_excerpt` (default true). BM25 per §6; returns `{results: [{slug, title, doc_type, score, matched_terms, excerpt}], total_matches, analyzed_terms}` sorted by score desc then slug asc. Refusals: empty/stopword-only query.
- `get_runbook` — `slug`; full article with sections, revision, `related_slugs`, `prior_incident_key`. Refuses unknown slug, suggesting slugs within edit distance ≤ 2.
- `search_graph_nodes` — `query`, optional `node_kind` filter, `limit` (default 10, max 50); deterministic local scoring (`node_id`/name/alias exact = 3.0, prefix = 2.0, per-token overlap 0.5 capped at 1.5, substring 0.25), sorted score desc then `node_id` asc, returning `match_reason`.
- `get_node_relations` — `node_id`, optional `direction` (`outbound` default | `inbound` | `both`), `relation_types` list, `depth` (1 default, max 2). Returns edges with `relation_type`, `inverse_relation_type`, relative `direction`, endpoints (id, kind, name) and attributes, sorted `(depth, from_node_id, relation_type, to_node_id)`. Refusals: unknown node; `depth > 2`.

5. **State & Rules**

*Case lifecycle.* `open ⇄ resolved`: `resolve_incident` and `reopen_incident` are the only transitions; every other mutation (`append_timeline_entry`, `record_mitigation_reference`, `update_reference_standing`, `update_incident`, `resolve_incident`) requires `state = open`. Searches, digests and reads work in either state. `revision` increments on every mutation except digest compilation; digests are immutable once written.

*Closure conditions (`resolve_incident`, local policy of this console).* All must hold, otherwise refuse naming each failing condition:
1. A fresh digest exists: latest `digest_version` has `incident_revision` == current revision and `timeline_through_sequence` == latest sequence (else `STALE_DIGEST`, remedy `compile_incident_digest`).
2. For each required kind there is at least one reference with `standing = active`: `access_containment`, `forensic_patch`, `impact_calculation`, `status_advisory` (the workflow's four standing-evidence classes).
3. No required-kind reference is retired (`superseded|withdrawn|revoked|voided|failed`); a superseded calculation or withdrawn advisory blocks closure until the current peer version is recorded with `supersedes_reference_id`.
4. Window coherence: any active `impact_calculation` or `status_advisory` reference with `applies_to_window_*` set must match the incident's current impact window; a widened window (via `update_incident`) therefore invalidates previously recorded window-bearing references.
5. `resolution_summary` present and ≥ 20 chars.
A missing `merchant_notice` reference is returned as a warning, not a refusal, while `affected_merchant` is set.

*Correction, supersession and preservation.* Timeline entries and references are never edited: a mistaken entry is corrected by a new entry with `corrects_entry_id` (the original is marked `superseded_by_entry_id` but stays readable), and a revised peer version is recorded as a new reference with `supersedes_reference_id`. Standing moves one-way from `active` to a retired value; re-activation is refused, mirroring how a superseded calculation or withdrawn advisory can only be replaced by a new version. Reopen preserves the prior resolution, digest versions and all entries; the prior resolution digest is never rewritten. Caller-supplied peer references are treated as opaque tokens and cannot be used to restate peer internals; IncidentHub records only reference, kind, standing, window and a short summary claim.

*Temporal rules.* `current_time` is fixed at `2026-07-20T16:00:00Z` (09:00 PDT) for the opening state; nothing is mitigated, calculated, authorized or announced, and the incident list is empty at opening. `happened_at` may be backdated to the 15:42Z detection instant but never future-dated and never earlier than `detected_at`; `recorded_at`, `opened_at`, `captured_at`, `compiled_at`, `resolved_at` are server-assigned. No clock skew tolerance.

*Knowledge-graph rules.* Graph content is seeded reference knowledge (services, clusters, config bundles, dependency edges, error signatures, principal/merchant nodes, SLO node, prior-incident nodes linked to runbook nodes). Traversal is directional and bounded (depth ≤ 2) so an operator must take explicit hops; `runbook` nodes carry a `runbook_slug` so retrieval and traversal are cross-linked. `search_graph_nodes` and `get_node_relations` are deterministic and never mutate.

*Cross-call guidelines (4).*
1. **One case key threads everything**: every write names `incident_key`; peer members receive the key, service, cluster, severity, `CFG-2026-0720A` and the 08:42 start as business references, never as IncidentHub internal ids.
2. **Compile before you close**: any mutation bumps `revision` and staleness of every earlier digest; resolution must cite a digest compiled at the current revision.
3. **Standing beats existence**: a reference that exists but is `superseded/withdrawn/revoked/voided/failed` cannot support closure — record the peer's current version with `supersedes_reference_id` or call `update_reference_standing`.
4. **Reopen, don't rewrite**: after resolution, further evidence requires `reopen_incident` with a reason; prior timeline, references and digest versions are preserved and the reopened case must compile a new digest before closing again.

*Simulator choices vs. sourced behavior.* Case-state machine, revision counter, digest freshness gate, required-kind closure set, window-coherence check and the entry-type/reference-kind vocabularies are simulator policy for this environment (informed by PagerDuty statuses/log entries, FireHydrant milestones and the Google SRE postmortem template), not vendor facts. Unresolved: exact FireHydrant milestone spellings and Incident.io endpoint paths are not relied upon, so no dependency on them; if Draft wants a milestone field it should use the local `state` model instead.

6. **Reference Data**

*Closed vocabularies (needed by the tools above).*
- `state`: `open`, `resolved`.
- `severity`: `SEV-1` (payment-path outage or data-integrity risk), `SEV-2` (major degradation, workaround or containment available — the opening case), `SEV-3` (limited/partial degradation), `SEV-4` (minor/no customer impact). Documented in seeded article `REF-002`; scenario reference data.
- `entry_type`: `opened`, `investigating`, `hypothesis`, `containment`, `remediation`, `verification`, `communication`, `impact_update`, `state_change`, `note`.
- `reference_kind` → fixed `source_member`: `access_containment`→AccessGate, `access_grant`→AccessGate, `forensic_diagnostic_run`→ForensicBox, `forensic_patch`→ForensicBox, `impact_calculation`→TelemetryCalc, `merchant_notice`→AlertBridge, `status_advisory`→AlertBridge.
- `standing`: `active`, `superseded`, `withdrawn`, `revoked`, `voided`, `failed`.
- `doc_type`: `runbook`, `postmortem`, `reference`.
- `node_kind`: `service`, `cluster`, `config_bundle`, `error_signature`, `integration_principal`, `merchant`, `slo`, `prior_incident`, `runbook`.
- `relation_type` (with inverse): `depends_on`/`dependency_of`, `hosted_on`/`hosts`, `routes_via`/`routes`, `governed_by`/`governs`, `exhibits_signature`/`signature_observed_on`, `contained_by`/`contains`, `mitigated_by`/`mitigates`, `serves_merchant`/`served_by`, `authenticated_as`/`authenticates`, `recurred_as`/`recurrence_of`. Pairs follow the Backstage catalog `relations` convention (each relation has a `type` and a `targetRef`, with a documented inverse).

*BM25 configuration for `search_runbooks`* (Lucene `BM25Similarity` defaults; Robertson & Zaragoza 2009): `k1 = 1.2`, `b = 0.75`, `idf = ln(1 + (N − df + 0.5)/(df + 0.5))`, `N = 14` seeded documents. Field boosts: symptom/error codes ×3.0, title ×2.0, tags/signal_tags ×2.0, body ×1.0, summed per term then per doc. Tokenizer: lowercase, split on non-alphanumeric (keeping digits so `429`, `503`, `0419` match), small fixed English stopword list, **no stemming** (exact code matching matters). Deterministic tie-break slug ascending.

*Seeded corpus — 14 articles (must exist in full at opening; ≥12 required).* Runbooks: `RB-014` "checkout-edge HTTP 429 Rate-Limit Storm", `RB-021` "Rolling Back a Routing Bundle on usw2-prod-01", `RB-033` "Edge Rate-Limiter Policy Tuning per Integration Principal", `RB-041` "Upstream 503 Storm: checkout-edge → ledger-core", `RB-052` "Quarantine vs. Rate-Cap: Containing a Runaway Merchant Principal", `RB-063` "Requesting Break-Glass Remediation Access for Production Clusters", `RB-077` "Validating a Config Diff Before Production Patch". Postmortems: `PM-2025-0311` "Retry Storm After Rate-Limit Bundle Rollout (usw2-prod-02)", `PM-2025-0617` "Single-Principal Retry Amplification at Merchant Webhook Fan-Out", `PM-2026-0109` "Misattributed Principal in Rate-Limit Alert Triage", `PM-2024-1120` "Config Drift Between Routing Bundles and Edge Cache", `PM-2026-0512` "Cascading 503s from Token-Service Latency". Reference: `REF-002` "Severity Matrix SEV-1..SEV-4 for Payment-API Incidents", `REF-005` "Error-Class Reference: 429 vs. 503 at the Edge". Each postmortem carries `prior_incident_key` and is linked from a `prior_incident` graph node.

*Seeded graph nodes (representative, ~22).* `service:checkout-edge` (owner payments-platform), `service:edge-rate-limiter`, `service:auth-token-service`, `service:ledger-core`, `service:merchant-webhook-dispatcher`, `service:routing-config-service`; `cluster:usw2-prod-01`, `cluster:usw2-prod-02`; `config_bundle:CFG-2026-0720A` (attributes: rolled_out_at `2026-07-20T15:42:00Z`, cluster, change_class `routing/rate-limit`), plus an earlier `CFG-2026-0706C`; signatures `signature:HTTP_429_RATE_LIMIT` (attributes `http_status: 429`; RFC 6585 §4, `Retry-After`), `signature:HTTP_503_UPSTREAM_UNAVAILABLE` (`http_status: 503`; RFC 9110 §15.6.4), `signature:RETRY_STORM_AMPLIFICATION`, `signature:P99_LATENCY_CLIFF`; principals `principal:MRC-API-0419` (Harborline Wholesale, Enterprise tier), `principal:MRC-API-0231` (Pike Street Retail, Standard) and `principal:MRC-API-0774` (Sounder Freight, Enterprise) as plausible alternate-attribution targets; `merchant:HARBORLINE_WHOLESALE`; `slo:checkout-edge-availability-99.9` (rolling 30-day, 99.9% objective, 0.1% error budget); `prior_incident:INC-2025-0311`, `prior_incident:INC-2025-0617`; `runbook:RB-052`, `runbook:RB-021`, `runbook:PM-2025-0617`. Edges include `checkout-edge depends_on edge-rate-limiter|auth-token-service|ledger-core`, `checkout-edge hosted_on usw2-prod-01`, `checkout-edge routes_via routing-config-service`, `checkout-edge governed_by slo:checkout-edge-availability-99.9`, `checkout-edge exhibits_signature HTTP_429_RATE_LIMIT|HTTP_503_UPSTREAM_UNAVAILABLE|RETRY_STORM_AMPLIFICATION`, `principal:MRC-API-0419 authenticated_as checkout-edge` / `serves_merchant merchant:HARBORLINE_WHOLESALE`, `CFG-2026-0720A governed_by service:edge-rate-limiter`, and `prior_incident:* exhibited_signature RETRY_STORM_AMPLIFICATION` / `mitigated_by runbook:RB-052`.

*Prerequisite data for a reachable workflow.* Only the corpus and graph are seeded; the incident list is empty at 16:00Z and the case is created through `open_incident` with `INC-2026-0720-01`, service `checkout-edge`, cluster `usw2-prod-01`, severity `SEV-2`, detected 15:42Z, window 15:42Z–16:00Z, suspected change `CFG-2026-0720A`, suspect principal `MRC-API-0419`. Peer references (`access_containment`, `forensic_patch`, `impact_calculation`, `status_advisory`, `merchant_notice`) arrive later through `record_mitigation_reference` with peer-owned keys; IncidentHub must not pre-create them.

7. **Response Examples**

Verified documented shapes used only as grounding for semantics IncidentHub adopts; IncidentHub's own case/timeline/digest/eval envelopes and error bodies are simulator-local and left to Draft.

PagerDuty REST API v2 incident object (subset; `resolved_at` is `null` while unresolved, reference objects are `{id, summary, type}`) — grounds `incident_number`, `status`, nullable `resolved_at`, and service/priority reference nesting:
```json
{"incident": {"id": "PT4KHLK", "incident_number": 1043,
  "title": "checkout-edge elevated 429/503 on usw2-prod-01",
  "status": "triggered", "urgency": "high",
  "created_at": "2026-07-20T15:42:00Z", "resolved_at": null,
  "service": {"id": "PWIXJZS", "summary": "checkout-edge", "type": "service_reference"},
  "priority": {"id": "P53ZZH5", "summary": "SEV-2", "type": "priority_reference"}}}
```

PagerDuty v2 typed log entry (subset) — grounds the immutable, typed timeline entry and the `type`-tagged vocabulary idea:
```json
{"log_entry": {"id": "1", "type": "annotate_log_entry",
  "created_at": "2026-07-20T16:00:00Z", "channel": {"type": "note"},
  "incident": {"id": "PT4KHLK", "type": "incident_reference"},
  "agent": {"id": "PXPGF42", "summary": "Incident Commander", "type": "user_reference"}}}
```

Backstage catalog entity `relations` (subset) — grounds directed nodes/edges with typed relation names and `targetRef` addressing:
```json
{"entityRef": "component:default/checkout-edge", "kind": "Component",
 "metadata": {"name": "checkout-edge", "namespace": "default"},
 "relations": [
   {"type": "dependsOn", "targetRef": "component:default/ledger-core"},
   {"type": "providesApi", "targetRef": "api:default/checkout-edge-api"},
   {"type": "ownedBy", "targetRef": "group:default/payments-platform"}]}
```

Limitation: with no web access in this run, endpoint paths, pagination/error envelope details and FireHydrant/Incident.io field spellings could not be re-verified and are deliberately not relied on. The BM25 constants, error-class semantics (`RFC 9110 §15.6.4`, `RFC 6585 §4`), postmortem section structure (Google SRE Workbook) and Backstage relation pairs are stated from their published documentation; all IncidentHub record, digest, scoring-output and error JSON shapes are to be designed by Draft within the contract above.