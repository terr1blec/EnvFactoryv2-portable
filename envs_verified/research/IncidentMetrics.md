1. **Direction**
IncidentMetrics fills the gap between raw per-minute bucket imports and a publishable incident report: it owns versioned metric definitions, verifies that imported CSV rows form a complete duplicate-free grid at the current revision, and independently recomputes the 5xx ratio so a plausible but stale or duplicate-ridden aggregate cannot become evidence.

2. **Overview**
The operator is the observability analyst at Fernway Commerce’s reliability desk. The analyst reads definition `checkout_5xx_ratio` rev 1, imports the r3 bucket CSV rows for the `2026-07-20T11:00:00Z–12:59:59Z` case window in bounded pages, confirms the 1,440-row/12-series grid and the 240-row incident-window coverage, recomputes card-payment `8,580 / 46,800 = 0.1833` against baseline `190 / 45,200 = 0.0042` and control `37 / 12,400 = 0.0030`, reconciles those integer counts with IncidentFiles’ aggregate packet, and issues a metrics evidence packet for IncidentReport. A later read-only recheck against a freshly supplied current revision proves the packet still covers the current bytes or has aged out.

No public API specification exists for this exact import-and-verify service; it is a simulator-local service, not a Prometheus HTTP API. The semantic basis is Prometheus’s `sum`/counter ratio model and OpenMetrics 1.0.0 counter/unit terminology; the CSV is pre-aggregated per-minute deltas, so the member sums rows rather than applying `rate()` or `increase()` to cumulative samples (Prometheus documentation, *Querying Prometheus* and *Metric types*; OpenMetrics 1.0.0 specification; OpenTelemetry Metrics Data Model for cumulative-versus-delta sum temporality). Scope excludes reading log bytes, grep, tickets, report publication, and synthesis of bucket rows; those belong to IncidentFiles, IncidentGrep, IncidentAlerts and IncidentReport. IncidentMetrics treats its imported rows as a derived local copy, never as ownership of the source bytes.

**Observability and handoff.** IncidentMetrics can observe its definition records, its own imported rows, explicitly supplied file identity/revision/current-revision arguments, and the peer aggregate packet. It cannot observe IncidentFiles’ bytes or file listing directly, IncidentGrep plans, IncidentAlerts ticket state, or IncidentReport drafts. Its output is the metrics evidence packet used by IncidentReport; IncidentReport refuses packets whose numerator and denominator were not re-derived from imported rows or whose revision has aged out. A plausible failure is importing the stale r2 CSV: completeness fails, no evidence packet is issued, IncidentReport blocks publication with `metrics_incomplete`, and recovery is to re-import r3, re-check, recompute and issue a new packet. An independent read-only recheck must still pass against the current revision after apparent success.

3. **Entities**

**MetricDefinition** — owned by IncidentMetrics. Purpose: fixed calculation contract. Fields: `definition_id` string, `revision` integer, `service` string, `numerator` object (`field`, `aggregation`), `denominator` object, `unit`, `value_range`, `rounding`, `window_alignment`, `allowed_group_by`, `status`. Opening record: `checkout_5xx_ratio`, revision `1`, service `checkout-api`, numerator `sum(errors_5xx)`, denominator `sum(requests)`, unit `fraction`, range `0–1`, rounding `4` decimal places, window alignment `UTC / 60-second / whole-minute`, allowed grouping `route` and `pod`. Revision 1 is immutable. An evaluation pins the definition revision; a later definition revision is a new record and does not mutate old packets. The 4-decimal rounding mode is a simulator choice; `half_up` is proposed, and none of the three fixture anchors lands on a rounding tie.

**BucketRow** — a single imported CSV row. Fields and types: `bucket_start_utc` string in exact ISO minute form `YYYY-MM-DDTHH:MM:00Z`; `service` string, always `checkout-api`; `route` enum `{card-payment, wallet-payment, three-ds-callback, checkout-session}`; `pod` enum `{checkout-api-6f9c, checkout-api-7b2d, checkout-api-8d41}`; `requests` integer ≥ 0; `errors_5xx` integer ≥ 0; `errors_4xx` integer ≥ 0; `p95_latency_ms` integer ≥ 0 in milliseconds. Unique key is `(bucket_start_utc, route, pod)`; `service` is fixed and not part of the key. Local validation should enforce `errors_5xx <= requests` so the ratio cannot exceed 1. `errors_4xx` and `p95_latency_ms` are preserved but are not used by `checkout_5xx_ratio`.

**BucketImport** — a local, bounded import of CSV rows. Fields: local `import_id`; `file_id`; `file_revision`; `current_file_revision` supplied by the operator from IncidentFiles’ listing; `scope_windows`; `expected_series_count` (12); `expected_row_count` (minutes × 12); accepted `rows` including any duplicate keys; page history with offsets and accepted/rejected counts; `status` `{open, partial, complete}`; `declared_source_row_count` optional. The import is a derived copy, not the source of truth. It does not infer the current revision and does not fetch bytes.

**CompletenessCheck** — a read-only result over an import. Fields: `check_id`, `import_id`, `checked_at`, `file_revision`, `current_file_revision`, `revision_current` boolean, a `scope` block, per-window blocks, `verdict`, and bounded `blockers`. The `scope` block reports `expected_rows`, `rows_present`, `unique_keys_present`, `missing_keys`, `duplicate_keys`, `unexpected_keys`, and bounded key samples. Per-window blocks report the same for the incident and baseline windows. For r3 full case scope: 1,440 expected, 1,440 rows present, 1,440 unique keys, 0 missing, 0 duplicates. For r2 full case scope: 1,440 expected, 1,321 rows present, 1,320 unique keys, 120 missing keys, 1 duplicate key, plus one duplicated row at `11:45Z` for `checkout-session/checkout-api-6f9c`. For r2 incident window: 240 expected, 120 present, 120 missing (all `12:20–12:29Z`). For r2 baseline: 240 expected, 240 present, 0 missing; the `11:45Z` duplicate is outside that baseline window.

**MetricEvaluation** — the recomputed result. Fields: local `evaluation_id`; `incident_id` `INC-4417`; `definition_id` and `definition_revision`; `import_id`; `file_id` and `file_revision`; `incident_window`; `baseline_window`; `group_by` (`route`); `groups`; `baseline`; optional `control`; `coverage`; `reconciliation`; `status`; `blockers`; `created_at`. Each group carries `route`, `row_count`, integer `numerator`, integer `denominator`, `ratio` (number or null), and `zero_denominator` boolean. `baseline` is the card-payment result for `11:00:00–11:19:59Z`; `control` is the wallet-payment result for the incident window. Coverage carries the incident and baseline 240-row/12-series blocks. `status` is `issued` only when all gates pass; otherwise `blocked` with explicit blockers. A peer aggregate is required for evidence issuance in this workflow; without it the evaluation may compute provisional counts but cannot issue evidence.

**MetricsEvidencePacket** — immutable export to IncidentReport. Fields: local `evidence_id`; `evaluation_id`; `incident_id`; `definition_id` and `definition_revision`; `file_id` and `file_revision`; incident and baseline windows; `coverage`; incident `groups`; `baseline`; `control`; `unit`; `rounding`; `reconciliation`; `issued_at`; `status` valid at issue; optional `supersedes` evidence ID. It must carry exact integer numerator/denominator, the recomputed ratio, and the completeness/revision evidence. It does not carry mutable recheck status; rechecks are separate read-only results.

**PeerAggregatePacket** — input owned by IncidentFiles, stored only as reconciliation evidence. Join keys are `file_revision` and `group_by`; the group value is `route`. Required fields for reconciliation are `file_revision`, `group_by`, coverage (`rows_returned`, `total_rows`, series/group count), and per-group exact `numerator` and `denominator`. A `query_id` may be present but is identification, not evidence: it never supplies or implies a metric. The supplied example is r3, grouped by `route`, 240 of 1,440 rows, card-payment `8,580 / 46,800`, wallet-payment `37 / 12,400`.

**RecheckResult** — read-only independent verification. Fields: `recheck_id`, `evidence_id`, `checked_at`, `current_file_revision`, optional current definition revision, `revision_current`, `definition_current`, `grid_complete`, `duplicate_free`, `recomputed_groups`, `packet_matches_recomputation`, `valid`, `blockers`. It recomputes from the stored imported rows and compares to the packet; it does not call IncidentFiles or infer the current revision.

4. **Tools**
No verified vendor endpoints are claimed. The following are workflow capabilities; local names, signatures, pagination envelopes and error JSON are left to Draft.

- **Read a metric definition by ID and revision.** The operator needs `checkout_5xx_ratio` rev 1. No implicit “latest” lookup should hide a revision change; an unknown ID/revision returns not found rather than silently substituting.
- **Create a bucket import.** Inputs: `file_id`, `file_revision`, `current_file_revision`, and one or more whole-minute windows. The member validates the file identity and window alignment, computes the 12-series expected grid, and returns the import ID, expected series/rows, and an open status. It must not fetch the CSV.
- **Append a bounded page of bucket rows.** Inputs: `import_id`, `offset`, `rows`; a local page cap (for example 500 rows) and `next_offset`/`truncated` are required. The operation validates each row’s type, enum, minute alignment, and `errors_5xx <= requests`. Valid rows are accepted; malformed rows are rejected with reasons, producing a genuine partial success. A duplicate key is accepted and counted, not silently dropped, so the completeness check can see it. Sequential offsets prevent retry-induced false duplicates; a stale offset is refused without changing the import.
- **Check import completeness.** Read-only and re-runnable. Inputs: `import_id`, fresh `current_file_revision`. Returns the scope block, incident/baseline window blocks, exact missing/duplicate counts with bounded samples, revision-current flag, verdict (`complete`, `incomplete`, `stale_revision`, `import_incomplete`), and blockers. The check must recompute from the imported rows, not trust a prior status.
- **Compute the metric and issue evidence.** Inputs: `import_id`, `definition_id`, `definition_revision`, incident window, baseline window, `group_by`, and the peer aggregate packet. The member rechecks completeness and revision at call time, recomputes all groups from imported rows, compares exact integers with the peer packet, and issues the evidence packet only if all gates pass. It must never use the peer packet’s totals as the numerator or denominator. A missing peer packet, a peer revision mismatch, a missing/duplicate grid, a zero denominator in the target group, or a stale revision produces blockers and no packet.
- **Read metrics evidence.** Read-only lookup by `evidence_id` returning the packet, evaluation and coverage. Unknown IDs return not found.
- **Recheck evidence independently.** Inputs: `evidence_id`, fresh `current_file_revision`, optional current definition revision. Recomputes from stored rows, verifies the packet’s counts/ratios, checks revision and definition currency, and returns `valid` plus blockers. This is the required post-success coverage check and must not mutate the packet, import or definition.

5. **State & Rules**

1. **Definition and revision pinning.** `checkout_5xx_ratio` rev 1 is the opening definition. An evaluation and packet pin the definition revision. A new definition revision does not retroactively change an issued packet; an independent recheck reports `definition_current=false` if the pinned revision is no longer current. [Supplied ecosystem contract]

2. **Window semantics.** A window is a set of whole UTC minute buckets with a 60-second step. The documented notation `12:20:00Z–12:39:59Z` denotes the 20 buckets starting at `12:20:00Z` through `12:39:00Z`; an exclusive end of `12:40:00Z` is equivalent. The case window `11:00:00Z–12:59:59Z` is 120 buckets, not 121. Draft must keep one convention consistently. [Supplied windows; representation convention, not a change to the 20-minute span]

3. **Expected grid.** For every minute in scope, all 12 series must exist: 4 routes × 3 pods, service `checkout-api`. Full case scope expects 1,440 rows; each 20-minute evaluation window expects 240 rows. A “complete” grid has exactly the expected unique keys, no missing keys, no duplicate keys, and no unexpected route/pod keys. [Supplied file shape and enums]

4. **Row validity.** `bucket_start_utc` must be an exact minute start; `service` must be `checkout-api`; `route` and `pod` must be documented enum values; counts and latency are nonnegative integers with latency in milliseconds; `errors_5xx` must not exceed `requests`. Invalid rows are rejected at import and create missing keys; they are not coerced or repaired. A mistyped filter/group value such as `card_payment` is not corrected and yields a plausibly empty result, not evidence of zero errors. [Local validation derived from the supplied schema and fraction range]

5. **Revision currency.** `file_revision` must equal the operator-supplied `current_file_revision`. IncidentMetrics cannot discover the current revision itself; the check is only as current as the supplied reference. A stale revision fails even if the grid happens to look complete. Recheck requires a fresh current revision after apparent success. [Handoff rule]

6. **Import paging and partial success.** Imports are bounded pages with offsets and explicit truncation/more-rows flags. An open or partially imported file cannot pass completeness. A page at or beyond the end may return zero or few rows with no continuation; that is a silently short result, not proof of completeness. Recovery is to resume at the reported `next_offset` or start a new import. [Local paging rule]

7. **Duplicate handling.** Duplicate keys are retained and counted. Evaluation refuses a duplicate-bearing grid rather than double-counting it. The r2 duplicate at `11:45Z` (`checkout-session/checkout-api-6f9c`) is a source defect; the r2 incident window also has 120 missing rows at `12:20–12:29Z`. [Supplied r2 facts]

8. **Independent recomputation.** The numerator and denominator are always re-derived by summing imported `errors_5xx` and `requests` rows for the evaluated window and group. Peer totals are comparison inputs only. No `query_id`, run ID, or prior aggregate result supplies a metric. [Supplied ecosystem rule]

9. **Reconciliation.** The peer aggregate must have the same `file_revision` and `group_by` as the evaluation, cover all evaluated groups and the incident window, and carry exact integer counts. A revision mismatch, missing group, or count mismatch blocks evidence issuance with `reconciliation_mismatch`. The peer packet’s coverage example is 240 of 1,440 rows for r3. [Supplied handoff]

10. **Ratio calculation and rounding.** Ratio = `sum(errors_5xx) / sum(requests)`, unit fraction, range 0–1, rounded to 4 decimal places for display. Raw integer counts remain exact. If a target group’s denominator is 0, the ratio is null, never `0.0000`; that blocks a causal metric packet. [Supplied definition; zero-denominator behavior is a local choice]

11. **Baseline and control are distinct.** Baseline is card-payment at `11:00:00–11:19:59Z`: `190 / 45,200 = 0.0042`. Control is wallet-payment at the incident window: `37 / 12,400 = 0.0030`. Neither may be substituted for the other. Incident target is card-payment at `12:20:00–12:39:59Z`: `8,580 / 46,800 = 0.1833`. [Supplied anchors]

12. **Evidence issuance gates.** A packet is issued only when the import is complete and immutable, the full scope and required evaluation windows pass the grid check, the file revision is current, the definition revision is current, the target group has a positive denominator, and a matching peer aggregate has been reconciled. Otherwise the evaluation is `blocked` with explicit blockers and no evidence ID. [Local gate derived from the brief]

13. **Aging and correction.** Issued packets are immutable. If a newer current file revision appears, independent recheck returns `valid=false` with `stale_revision` even though the packet was valid at issue. A mistaken file revision, window, import page or peer packet cannot be edited into a valid packet; the operator starts a new import/evaluation and issues a replacement packet, optionally linked by `supersedes`. An unsent/open import is a draft and is not evidence. The old packet remains auditable but must not be used as current evidence. [Correction/replacement rule]

14. **Subject scope.** A packet is scoped to `INC-4417`, service `checkout-api`, the named file/revision, and the exact incident/baseline windows. It cannot be reused for another incident or window merely because the totals look plausible. A ticket state change or report publication is outside IncidentMetrics’ observation and never changes the metric. [Supplied identity and isolation rule]

15. **Unresolved source limitation.** There is no verified public API contract for this local import/verify service, so no exact vendor response envelope, pagination style, or error body is asserted. The business facts above are fixed; local IDs, page caps, tool names and response shapes are Draft’s choices. The r2 scope note is explicit: importing only the 480 rows for the two evaluation windows exposes the 120 missing incident rows but not the `11:45Z` duplicate; importing the full 1,440-row case window exposes both. The recommended main-workflow scope is the full case window so both defects are observable. [Research limitation / design note]

6. **Reference Data**

**Metric definitions**

| definition_id | revision | service | numerator | denominator | unit | range | rounding | alignment | allowed grouping |
|---|---:|---|---|---|---|---|---|---|---|
| `checkout_5xx_ratio` | 1 | `checkout-api` | `sum(errors_5xx)` | `sum(requests)` | fraction | 0–1 | 4 dp | UTC, 60 s, whole minute | `route`, `pod` |

**Windows**

| name | from_utc | documented end | minutes | expected rows |
|---|---|---|---:|---:|
| case | `2026-07-20T11:00:00Z` | `2026-07-20T12:59:59Z` | 120 | 1,440 |
| incident | `2026-07-20T12:20:00Z` | `2026-07-20T12:39:59Z` | 20 | 240 |
| baseline | `2026-07-20T11:00:00Z` | `2026-07-20T11:19:59Z` | 20 | 240 |

**Series enums**

| dimension | values |
|---|---|
| route | `card-payment`, `wallet-payment`, `three-ds-callback`, `checkout-session` |
| pod | `checkout-api-6f9c`, `checkout-api-7b2d`, `checkout-api-8d41` |

**CSV columns**

| column | type | unit/constraint |
|---|---|---|
| `bucket_start_utc` | string | ISO minute `YYYY-MM-DDTHH:MM:00Z` |
| `service` | string | always `checkout-api` |
| `route` | enum | see route values |
| `pod` | enum | see pod values |
| `requests` | integer | count, ≥ 0 |
| `errors_5xx` | integer | count, ≥ 0, ≤ `requests` |
| `errors_4xx` | integer | count, ≥ 0 |
| `p95_latency_ms` | integer | milliseconds, ≥ 0 |

**File revisions**

| file_id | revision | rows | state | defects |
|---|---|---:|---|---|
| `checkout-api-buckets-2026-07-20.csv` | `r3` | 1,440 | current | none; complete 120 × 12 grid |
| `checkout-api-buckets-2026-07-20.r2.csv` | `r2` | 1,321 | stale | missing 120 rows (`12:20–12:29Z`); duplicate `11:45Z` `checkout-session/checkout-api-6f9c` |

**Reconciliation anchors** — fixture values, not engine constants; the member must compute them from imported rows.

| group | window | numerator | denominator | ratio | role |
|---|---|---:|---:|---:|---|
| card-payment | incident `12:20–12:39:59Z` | 8,580 | 46,800 | 0.1833 | incident target |
| wallet-payment | incident `12:20–12:39:59Z` | 37 | 12,400 | 0.0030 | unaffected control |
| card-payment | baseline `11:00–11:19:59Z` | 190 | 45,200 | 0.0042 | baseline |

7. **Response Examples**
No verified vendor response shape exists for IncidentMetrics because it is a simulator-local service, not a documented Prometheus or observability-vendor endpoint. The local `BucketImport`, `CompletenessCheck`, `MetricEvaluation`, `MetricsEvidencePacket`, pagination, and error JSON are therefore left to Draft; the established business fields and consequences are defined under Entities and State & Rules.

The peer aggregate input is the supplied IncidentFiles packet shape: `file_revision`, `group_by`, `coverage`, and per-group `numerator`/`denominator`; its established example is r3, `group_by=route`, 240 of 1,440 rows, card-payment `8,580 / 46,800`. Do not replace that packet with a Prometheus query response or treat its `query_id` as metric evidence. The portable join is `file_id=checkout-api-buckets-2026-07-20.csv`, `file_revision=r3`, `current_file_revision=r3`; the peer join is `file_revision=r3` and `group_by=route`. A peer packet carrying r2 against an r3 import must be rejected as `reconciliation_mismatch`, and a packet whose r3 revision later ceases to be current must fail independent recheck as `stale_revision`.