1. **Direction**
IncidentGrep is the on-call investigator's search-plan, saved-query and evidence-coverage control surface for **INC-4417** at Fernway Commerce. It fills the gap between a paging ticket and IncidentFiles' immutable bytes: it turns the ticket into a revisioned, bounded search plan, then validates returned page/excerpt/aggregate packets for revision match, continuous coverage and truncation without owning or fabricating any log or CSV content.

2. **Overview**
The operator is the on-call investigator at the Fernway Commerce reliability desk in Dublin. The member supports two connected workflows: (a) take the **T-8841** handoff, save the `checkout-api pool change` investigation query, run ordered literal searches until every run ends with `truncated=false`, and validate the 887–910 excerpt; (b) validate that the IncidentFiles aggregate packet covers the full 12-series × 20-minute grid at the current CSV revision, then issue a coverage verdict for IncidentReport. The design is grounded in the supplied **LogSliceOps shared facts and workflow** (`[LogSliceOps shared facts]`). No public vendor API exists for this fictional desk member; no vendor endpoint, response envelope or SDK field is claimed. General saved-search revisioning and offset/truncation pagination concepts appear in Kibana Saved Objects and Elasticsearch search documentation, but those products are not reproduced here.

**Scope and exclusions.** IncidentGrep owns query definitions, ordered runs, page-progress metadata, excerpt/aggregate validation records and coverage verdicts. It does **not** own log or CSV bytes, does not execute grep, does not read files, does not recompute metric ratios, does not own alert tickets, and does not publish reports. It stores no raw `msg` text, raw line body, or CSV row values. Bulk materialization is IncidentFiles' responsibility; IncidentMetrics owns recomputation; IncidentReport owns publication. All timestamps are stored as ISO 8601 UTC with `Z`; Europe/Dublin is display only (opening `2026-07-20T14:00:00Z` is 15:00 IST in July 2026). No monetary fields are used; EUR is incidental.

**Minimal workflow trace.** Open a query from the T-8841 handoff with literals `config reload` and `pool exhausted`, filter `svc=checkout-api`, window `11:00:00Z–13:00:00Z`, page size 50 → add sanity literal `connection pool exhausted` as a new query revision → record search pages until each run is `covered` or `empty_unconfirmed` → record excerpt `r7` lines 887–910 → record incident-window aggregate `r3`, `12:20:00Z–12:39:59Z`, 240 of 1,440 rows → record baseline aggregate `r3`, `11:00:00Z–11:19:59Z`, 240 of 1,440 rows → assess coverage against current revisions `{log: r7, buckets: r3}` → read back the query and verdict.

3. **Entities**

**CaseRef** — static read-only desk reference, not a ticket copy. Fields: `incident_id` string `"INC-4417"`; `service` string `"checkout-api"`; `region` string `"prod-eu-west-1"`; `affected_route` string `"card-payment"`; `window_from_utc`/`window_to_utc` ISO strings `2026-07-20T11:00:00Z` / `2026-07-20T13:00:00Z`; opening clock `2026-07-20T14:00:00Z`. It exists so IncidentGrep can reject a handoff from a different incident or service. It does not own or mutate incident status.

**AlertHandoff** — peer-owned ticket projection received once from IncidentAlerts and retained as a query snapshot, not as mutable ticket state. Fields: `ticket_id` string; `incident_id` string; `service` string; `region` string; `rule` string; `severity` enum `P1|P2|P3`; `fired_at` ISO string; `state` enum `open|acknowledged|resolved|suppressed`; `assignee` string or null. T-8841 is the only eligible handoff for this active case: `checkout-api`, `prod-eu-west-1`, `checkout-api-5xx-rate`, `P1`, `2026-07-20T12:41:12Z`, `acknowledged`, `reliability-primary`. T-8834 is `INC-4402`/`search-api`, `resolved`; T-8840 is a `suppressed` duplicate of T-8841 at `12:41:15Z`. Later ticket state changes, including resolution, never become causal evidence and do not invalidate an already-created query.

**InvestigationQuery** — the saved search plan. Fields: `query_id` string; `incident_id` string; `title` string (the workflow uses `checkout-api pool change`); `service`/`region` from CaseRef; `from_utc`/`to_utc` ISO strings; `field_filters` object with allowed keys `svc`, `level`, `route`, `pod` and exact string values; `page_size` int `1..50`, default 50; `query_revision` string of the form `<query_id>:<integer >= 1>`; ordered `runs` array; `excerpt_checks` array; `aggregate_checks` array; `latest_verdict` or null; `created_at`/`updated_at` ISO strings at the member clock. The supplied example `Q-2:3` illustrates the revision-token shape; actual `query_id` allocation is local and it is not an opening record. Previous revisions remain audit history but do not contribute to the current verdict.

**SearchRun** — one literal search within the query. Fields: `run_id` string; `ordinal` int starting at 1; `literal` non-empty case-sensitive substring; resolved `field_filters`; `page_size` int; `status` enum `planned|open|covered|empty_unconfirmed|invalid`; `next_offset` int starting at 0; ordered `pages`; `matched_line_numbers` unique int array; `warning_codes`. `literal="config reload"` finds line 887; `literal="pool exhausted"` finds line 903 and follow-ons; `literal="connection pool exhausted"` is a valid but silently empty sanity run. `empty_unconfirmed` means the run ended with zero matches and `truncated=false`; it is not proof of absence.

**SearchPageRecord** — page metadata only, no raw line body. Fields: `sequence` int; `query_revision` string; `run_id` string; `file_id` string; `file_revision` string; `offset` int (0-based line offset); `page_size` int; `line_start`/`line_end` 1-based inclusive ints; `matches_returned` int; `next_offset` int or null; `truncated` bool; `matched_line_numbers` int array; `accepted` bool; `rejection_code` string or null. The transient packet may include parsed line objects so IncidentGrep can check filters, but only line numbers, ranges, flags and rejection codes are persisted.

**ExcerptCheck** — validated excerpt reference, not excerpt content. Fields: `file_id`, `file_revision`, `line_start`, `line_end`, `query_revision`, `truncated`, `line_count`, `matched_line_numbers`, `scope_ok`, `has_error_card_payment`, `accepted`, `rejection_codes`. The actual lines remain in IncidentFiles. The workflow reference is `checkout-api-2026-07-20.log`, revision `r7`, lines 887–910, `truncated=false`, matched line numbers including 887 and 903.

**AggregateCoverageCheck** — validated aggregate metadata plus opaque pass-through group counts from IncidentFiles. Fields: `file_id` string; `file_revision` string; `query_revision` string; `group_by` string, required `"route"` for this workflow; `bucket_from_utc`/`bucket_to_utc` ISO strings; `series_count` int; `row_offset` int; `row_limit` int; `rows_returned` int; `total_rows` int; `groups` array of `{group: route enum, numerator: int >= 0, denominator: int > 0}`; `accepted` bool; `rejection_codes`. IncidentGrep checks coverage shape and does **not** compute, round or reconcile a ratio; IncidentMetrics remains the recomputation owner.

**CoverageVerdict** — the handoff to IncidentReport. Fields: `verdict_id` string; `query_id`; `query_revision`; `current_file_revisions` map of `file_id` to `file_revision`; `status` `ready_for_report|blocked`; `check_results`; `blockers` string array; `warnings` string array; `event_excerpt_ref` or null; `aggregate_refs` array; `empty_runs` array; `assessed_at` ISO string. It is tied to the query revision and the supplied current file revisions; it is not a metrics packet and contains no ratio.

4. **Tools**

Required capabilities; local names/signatures/envelopes are for Draft.

1. **Open a query from the ticket handoff.** Inputs: AlertHandoff fields, title, window, field filters, ordered literals, optional page size. Effects: verify the ticket is `open` or `acknowledged`, its `incident_id`/`service` match CaseRef, the window lies inside the case window, filters use allowed keys, and the plan pins `svc` to the ticket service; create query revision 1 and one run per literal in order. Returns query ID, revision token, case echo, ordered runs, documented `route`/`pod` enums, coverage rule "page until `truncated=false`", and the first portable execution request per run. Refuses T-8834 (resolved, wrong incident/service) and T-8840 (suppressed) with `ticket_not_active`/`incident_mismatch`/`service_mismatch`; refuses windows outside the case window with `window_outside_case`. It never stores ticket state as mutable.
2. **Revise a saved query.** Inputs: query ID, expected revision, optional added literals, optional field-filter/page-size/title changes. Effects: compare `expected_revision` to the current token; on match, increment the revision, append new runs in order, and retain old pages as stale audit. Refuses mismatched expected revision with `revision_conflict`; refuses empty literals, invalid page sizes and invalid filter keys. Changing the query invalidates prior pages/excerpts/aggregates for the current verdict until they are re-run or re-recorded under the new revision.
3. **Record a search page and advance the run.** Inputs: query ID, run ID, page packet. Effects: validate `query_revision`, `run_id`, `file_id`/`file_revision`, offset chain, page cap, match count, line range, unique line numbers, filter match and truncation/next-offset consistency; persist accepted page metadata or a rejected audit record; update `next_offset` and run status; return the next execution request when the run remains open. Refusal/rejection codes include `query_revision_mismatch`, `offset_gap`, `page_cap_exceeded`, `match_count_mismatch`, `line_out_of_range`, `duplicate_line`, `filter_mismatch`, `truncated_without_next_offset`, `next_offset_mismatch`, `unknown_file`. This tool never creates or fills in matches.
4. **Record an excerpt.** Inputs: query ID, excerpt packet. Effects: validate file identity, line range, line count/contiguity, `truncated=false`, query revision, service/window/route scope, and presence of at least one `ERROR` on `card-payment`; persist only an excerpt reference and validation flags. Refuses `excerpt_truncated`, `excerpt_gap`, `line_count_mismatch`, `out_of_scope_service`, `out_of_scope_window`, `route_not_in_enum`, `no_error_card_payment`, `page_cap_exceeded`, `query_revision_mismatch`. It does not persisting raw line text.
5. **Record aggregate coverage.** Inputs: query ID, aggregate packet. Effects: validate `group_by="route"`, whole-minute 20-minute window, `series_count=12`, `row_offset=0`, `row_limit=240`, `rows_returned=240`, positive `total_rows`, unique route groups covering all four route enum values, and numerator/denominator integer types; persist the coverage record and pass-through counts. Refuses short or malformed packets with `aggregate_short`, `series_mismatch`, `group_missing`, `group_duplicate`, `window_not_whole_minute`, `numerator_invalid`, `denominator_invalid`, `query_revision_mismatch`, `unknown_file`. It never computes a ratio or compares the supplied anchors.
6. **Assess coverage independently of apparent success.** Inputs: query ID and current file revisions from IncidentFiles, e.g. `{log_file: "r7", bucket_file: "r3"}`. Effects: re-check current query revision, every run terminal status, accepted excerpt, accepted incident and baseline aggregates, and every accepted packet's file revision against the supplied current map; create a new CoverageVerdict with checks, blockers, warnings and refs. It returns `ready_for_report` only when all checks pass. Empty sanity runs are warnings (`empty_unconfirmed`), not absence and not blockers; stale revisions, open/truncated runs, invalid pages, missing/short aggregates and out-of-scope excerpts are blockers. It does not consume IncidentMetrics' packet; IncidentReport remains responsible for rejecting `metrics_incomplete`.
7. **Get a query.** Read-only readback of the current query revision, ordered runs, bounded page metadata, excerpt/aggregate refs, next requests and latest verdict. It does not mutate state. Large sublists are bounded with an offset, `next_offset` and `truncated` flag.
8. **List saved queries.** Read-only, bounded list filtered by optional incident ID/status, with `offset`, `next_offset` and `truncated`. At opening the list is empty with `truncated=false`; that is a legitimate empty result, not an error.

There is deliberately no tool that executes grep, reads a file, aggregates CSV rows or computes a ratio; those are IncidentFiles/IncidentMetrics responsibilities.

5. **State & Rules**

**Opening state and clock.** The member clock is fixed at `2026-07-20T14:00:00Z`. At opening there is no investigation query for INC-4417, no search page, no excerpt record, no aggregate record and no coverage verdict. The active CaseRef and reference catalogs exist; the T-8841 ticket is peer-owned and enters only as the explicit handoff argument. The query is created by the operator. No future success, report revision or metrics packet is pre-seeded.

**Eligibility and identity.** A new query may be opened only from an `open` or `acknowledged` handoff whose incident and service match the active case. T-8841 passes; T-8834 (`INC-4402`, `search-api`, resolved) and T-8840 (suppressed duplicate) do not. The plan must pin `svc` to `checkout-api` for this active-incident query; additional `level`, `route` and `pod` filters are optional. This is a workflow safety rule, not a vendor rule. The query window must lie within `11:00:00Z–13:00:00Z`; `from_utc < to_utc`. Page size is `1..50`, default 50. The 11:14:07Z `search-api` warning is in-window but out-of-service; the `svc=checkout-api` filter and the service check keep it out of the evidence set. IncidentGrep never adopts the decoy's 11:14 time as a case start.

**Field filters.** Allowed keys are only `svc`, `level`, `route`, `pod`. Values are exact and case-sensitive; no wildcards, comma lists or normalization. Documented values are `level` = `INFO|WARN|ERROR`; `route` = `card-payment|wallet-payment|three-ds-callback|checkout-session`; `pod` = `checkout-api-6f9c|checkout-api-7b2d|checkout-api-8d41`. `svc=checkout-api` is the active service; `search-api` appears in the log but is outside the active case. A mistyped value such as `route=card_payment` is stored exactly as given, is not corrected, and may yield an empty page; `assess_coverage` records `filter_value_unrecognized` and does not let that empty result support absence.

**Revisioning and stale evidence.** `query_revision` is an opaque token `<query_id>:<integer>`. Any change to a query increments the integer. `revise_query` requires the caller's `expected_revision`; a mismatch is `revision_conflict`. Every page, excerpt and aggregate packet must echo the current `query_revision`. Packets from older revisions remain audit records but are `query_revision_mismatch` for the current verdict. This is a simulator choice to keep the plan and evidence paired; the supplied `Q-2:3` is illustrative. If a query is revised after evidence was recorded, the operator must re-run or re-record under the new revision; old evidence is retired from the current verdict, never edited.

**Search paging.** `offset` is a 0-based line offset; the first page starts at 0 and `line_start=offset+1`. `page_size` is the maximum number of matches, not the number of scanned lines; the grep match page cap is 50. `matches_returned` must equal the number of matched line numbers and must not exceed `page_size`. `truncated` is authoritative: a page may return 12 matches with `truncated=true` and a `next_offset` because more of the scan remains; a short match count alone does not prove completion. When `truncated=true`, `next_offset` must be present, greater than `offset`, and equal to `line_end` in the line-offset model; when `truncated=false`, `next_offset` is null. A page with `truncated=false` and zero matches makes the run `empty_unconfirmed`, not `covered` and not proof of absence. Duplicate line numbers across pages, an offset gap, a page over 50 matches, a line outside the scanned range, or a matched line that fails the run's filters are rejected. `line_end` may be producer-chosen; IncidentGrep validates the offset chain, not a fixed scan-chunk size. If `total_lines` is supplied, `line_end` must not exceed it.

**Excerpt coverage.** An excerpt is bounded to at most 100 lines and must be a single continuous line range. `truncated` must be false. Every line number from `line_start` to `line_end` must appear exactly once; the line count must equal `line_end-line_start+1`. Every line must be within the query window and have `svc=checkout-api`; where `route` is present it must be one of the documented route values. At least one line must be `ERROR` on `card-payment`. The 887–910 excerpt satisfies this. A packet containing line 214 is rejected even though its timestamp is in-window, because line 214 is `svc=search-api` and `route=site-search` outside the active case and route enum. A stale `file_revision` is not accepted for the current verdict at assessment time; a new excerpt from the current revision replaces it. IncidentGrep does not require hardcoded line 887/903 presence; IncidentReport checks the causal content, while IncidentGrep checks scope, continuity and truncation.

**Aggregate coverage.** The workflow aggregate is grouped by `route` over whole-minute windows. The incident window is `12:20:00Z–12:39:59Z`; the baseline is `11:00:00Z–11:19:59Z`. For each, the packet must report `series_count=12`, `row_offset=0`, `row_limit=240`, `rows_returned=240`, a positive `total_rows` (1,440 at r3), and all four route groups exactly once. Numerators and denominators must be non-negative/positive integers. The incident aggregate's `wallet-payment` group is the unaffected control; no separate control packet is required. The baseline packet's `card-payment` group supplies the 45,200/190 baseline anchor. IncidentGrep does not compare those counts to the 0.1833/0.0042/0.0030 anchors; it only checks coverage and type. A stale r2 aggregate for the incident window has 120 rows (missing 12:20–12:29Z) and is rejected as `aggregate_short`; a later assessment also blocks it as `file_revision_stale`. The duplicate 11:45Z row is principally IncidentMetrics' completeness check, but it contributes to the r2 file's non-current status.

**Coverage verdict.** `assess_coverage` creates a verdict tied to the current query revision and the supplied current file revisions. `ready_for_report` requires: current query revision; every run `covered` or `empty_unconfirmed`; at least one covered non-empty run; an accepted excerpt with `truncated=false`, continuous range, in-scope lines and an `ERROR` on `card-payment`; accepted incident and baseline aggregates at 240/1,440 rows and 12 series; all accepted packet file revisions equal to the supplied current revisions; and no query-revision mismatch. Blockers include `run_open`, `run_invalid`, `excerpt_missing`, `excerpt_stale`, `excerpt_truncated`, `aggregate_missing`, `aggregate_stale`, `aggregate_short`, `file_revision_stale`, `query_revision_mismatch`. Warnings include `empty_unconfirmed` and `filter_value_unrecognized`. The zero-match `connection pool exhausted` run appears in `empty_runs` as `empty_unconfirmed`; it is never treated as evidence that no pool problem existed. The verdict does not contain a ratio and cannot substitute for IncidentMetrics' independently recomputed packet.

**Correction and recovery.** If a page is truncated, continue from `next_offset`; do not skip to a later range. If an offset gap is recorded, re-issue from the last good `next_offset`; the rejected page remains audit but does not contribute. If a query is revised after pages were recorded, re-execute under the new revision. If the sanity literal is wrong, add a corrected literal as a new revision and keep the old run `empty_unconfirmed`. If the r2 aggregate is used, re-run the aggregate against r3, re-check coverage, recompute metrics in IncidentMetrics, and re-assess; do not edit the r2 packet or force publication. If a file revision ages out, retire the old evidence from the current verdict and replace it with a current-revision packet. If T-8841 is later resolved, the query and verdict remain valid; ticket state is not causal evidence. Mistaken identity, mistaken window, mistaken file ID and mistaken reference are rejected rather than normalized. Unsent query revisions remain drafts; IncidentGrep has no publication path.

**Scope boundary and conflicts.** No material conflict with the supplied contract. The ecosystem requirement to materialize at least 1,000 log lines and 1,000 CSV rows belongs to IncidentFiles; IncidentGrep must not store those bytes. The aggregate counts are produced by IncidentFiles and recomputed by IncidentMetrics; if a build expects IncidentGrep to return the 0.1833 ratio, that would conflict with IncidentMetrics' responsibility. Current file revisions are an explicit read-only assertion from IncidentFiles; IncidentGrep cannot independently observe the file repository, so its verdict is only as current as that assertion. The exact local error envelope and query/run ID allocation remain Draft choices.

6. **Reference Data**

**Active case and opening clock** — needed to validate handoffs and windows.

| Item | Value |
|---|---|
| Incident | `INC-4417` |
| Service / region | `checkout-api` / `prod-eu-west-1` |
| Affected route | `card-payment` |
| Case window | `2026-07-20T11:00:00Z`–`2026-07-20T13:00:00Z` |
| Peak | 12:26–12:40Z |
| Opening clock | `2026-07-20T14:00:00Z` |
| Timezone | Europe/Dublin, UTC+1 in July 2026; all wire times UTC |
| Currency | EUR incidental; no monetary fields in this member |

**Field-filter and ticket enums** — returned by query creation and used in validation.

| Catalog | Values |
|---|---|
| `level` | `INFO`, `WARN`, `ERROR` |
| `route` | `card-payment`, `wallet-payment`, `three-ds-callback`, `checkout-session` |
| `pod` | `checkout-api-6f9c`, `checkout-api-7b2d`, `checkout-api-8d41` |
| `severity` | `P1`, `P2`, `P3` |
| ticket state | `open`, `acknowledged`, `resolved`, `suppressed` |
| filter keys | `svc`, `level`, `route`, `pod` |

**File join keys** — IncidentGrep uses these exact IDs and revision tokens in packets; it does not read the files.

| File ID | Kind | Known revisions | Coverage facts |
|---|---|---|---|
| `checkout-api-2026-07-20.log` | log | `r7` current | 1,248 lines; log page cap 100 lines; grep match page cap 50 |
| `checkout-api-buckets-2026-07-20.csv` | CSV buckets | `r3` current | 1,440 rows = 120 minutes `11:00–12:59Z` × 12 series (4 routes × 3 pods); columns `bucket_start_utc`, `service`, `route`, `pod`, `requests`, `errors_5xx`, `errors_4xx`, `p95_latency_ms`; unique key `(bucket_start_utc,route,pod)`; CSV page cap 200 rows |
| `checkout-api-buckets-2026-07-20.r2.csv` | CSV buckets | `r2` stale | 1,321 rows; all 12 series missing `12:20–12:29Z`; one duplicated row at `11:45Z` for `checkout-session`/`checkout-api-6f9c` |

**Ticket examples** — T-8841 is the only eligible handoff; T-8834/T-8840 are negative examples and are not stored by IncidentGrep.

| Ticket | Incident | Service | Rule | Severity | Fired | State | Note |
|---|---|---|---|---|---|---|---|
| `T-8841` | `INC-4417` | `checkout-api` | `checkout-api-5xx-rate` | `P1` | `2026-07-20T12:41:12Z` | `acknowledged` | assignee `reliability-primary`; eligible |
| `T-8834` | `INC-4402` | `search-api` | `search-api-retry-budget` | `P3` | `2026-07-20T11:14:03Z` | `resolved` at `11:31:40Z` | different incident; reject |
| `T-8840` | `INC-4417` | `checkout-api` | duplicate of T-8841 | — | `2026-07-20T12:41:15Z` | `suppressed` | reject |

**Coverage constants** — used by the page/excerpt/aggregate validators.

| Constant | Value |
|---|---|
| Log line count at r7 | 1,248 |
| Grep match page cap | 50 matches |
| Offset-read/excerpt line cap | 100 lines |
| Bucket rows at r3 | 1,440 |
| Series count | 12 (4 routes × 3 pods) |
| Bucket minutes | 120 (`11:00–12:59Z`) |
| Required aggregate window | 20 whole minutes; 240 rows; `12:20:00Z–12:39:59Z` incident, `11:00:00Z–11:19:59Z` baseline |
| Incident-window share | 240 of 1,440 rows |
| Metric definition reference | `checkout_5xx_ratio` rev 1: numerator `sum(errors_5xx)`, denominator `sum(requests)`, fraction 0–1 rounded 4 dp, whole-minute grids (peer-owned; not used for IncidentGrep computation) |

**Validation line examples** — not seeded IncidentGrep records; these are packet contents IncidentGrep may validate transiently.

| Line | Timestamp | Level | Service | Pod | Route | Message / fields | IncidentGrep outcome |
|---|---|---|---|---|---|---|---|
| 214 | `2026-07-20T11:14:07Z` | `WARN` | `search-api` | null | `site-search` | `retry budget exhausted`, `attempts=6` | reject as out-of-scope service and undocumented route; decoy |
| 887 | `2026-07-20T12:26:02Z` | `INFO` | `checkout-api` | `checkout-api-7b2d` | null | `config reload`, `key=db.pool.max_conns`, `old=60`, `new=12` | accept if in range/filter; causal reload |
| 903 | `2026-07-20T12:26:41Z` | `ERROR` | `checkout-api` | `checkout-api-7b2d` | `card-payment` | `payment-db pool exhausted`, `waiters=317`, `max_conns=12` | accept; decisive error evidence; lines 904–910 are follow-on `ERROR`/`WARN` on `card-payment` |

**Metric anchors** — owned by IncidentFiles/IncidentMetrics; IncidentGrep only requires the aggregate groups to exist and be typed, never to equal these ratios.

| Window | Route | `requests` denominator | `errors_5xx` numerator | Ratio |
|---|---:|---:|---:|---:|
| `11:00:00–11:19:59Z` | `card-payment` | 45,200 | 190 | 0.0042 |
| `12:20:00–12:39:59Z` | `card-payment` | 46,800 | 8,580 | 0.1833 |
| `12:20:00–12:39:59Z` | `wallet-payment` | 12,400 | 37 | 0.0030 |

7. **Response Examples**

No verified vendor response exists for IncidentGrep. The only fixed wire example supplied by the brief is the IncidentGrep → IncidentFiles execution request:

```json
{"query_revision":"Q-2:3","literal":"config reload","field_filters":{"svc":"checkout-api"},"from_utc":"2026-07-20T11:00:00Z","to_utc":"2026-07-20T13:00:00Z","page_size":50,"offset":0}
```

`Q-2:3` is the supplied example token; actual query ID/revision allocation is local. Local page/excerpt/aggregate/verdict envelopes are Draft choices, but the consequential fields and consequences are fixed above.

A valid **page metadata** record for the first match page: `query_revision` matching the current query, `run_id`, `file_id="checkout-api-2026-07-20.log"`, `file_revision="r7"`, `offset=0`, `page_size=50`, `line_start=1`, `line_end=100`, `matches_returned=12`, `next_offset=100`, `truncated=true`. This is valid even though `matches_returned < page_size`; the run stays open until a page returns `truncated=false`. The zero-match sanity page is `matches_returned=0`, `truncated=false`, `next_offset=null` and yields `empty_unconfirmed`.

A valid **excerpt reference**: `file_id="checkout-api-2026-07-20.log"`, `file_revision="r7"`, `line_start=887`, `line_end=910`, `truncated=false`, `line_numbers=887..910`, `matched_line_numbers` including `887` and `903`. A packet containing line `214` is rejected as out-of-scope; a packet with a missing line in 887–910 is rejected as non-continuous; a packet with `truncated=true` is rejected.

A valid **incident-window aggregate**: `file_id="checkout-api-buckets-2026-07-20.csv"`, `file_revision="r3"`, `group_by="route"`, `bucket_from_utc="2026-07-20T12:20:00Z"`, `bucket_to_utc="2026-07-20T12:39:59Z"`, `series_count=12`, `row_offset=0`, `row_limit=240`, `rows_returned=240`, `total_rows=1440`, groups `card-payment` (8,580/46,800), `wallet-payment` (37/12,400), `three-ds-callback`, `checkout-session`. The baseline uses `11:00:00Z–11:19:59Z`, also 240/1,440, with `card-payment` 190/45,200. The r2 equivalent with 120 rows is rejected as `aggregate_short` and, at assessment, `file_revision_stale`.

A valid **coverage verdict**: `query_revision` current, `current_file_revisions={log:"r7", buckets:"r3"}`, `status="ready_for_report"`, `blockers=[]`, `warnings=["empty_unconfirmed:<sanity run id>"]`, `event_excerpt_ref` pointing at r7/887–910, `aggregate_refs` pointing at the incident and baseline r3 aggregates, `empty_runs` containing the zero-match sanity run. It does not contain a ratio or numerator/denominator recomputation. If the r2 aggregate is attached instead, the verdict is `blocked` with `aggregate_short`/`file_revision_stale`; if a run is still truncated, `run_open`; if the excerpt is missing, `excerpt_missing`; if line 214 is submitted, `out_of_scope_service`/`route_not_in_enum`; if the aggregate is absent, `aggregate_missing`. Re-reading the query after assessment returns the same refs and verdict; unaffected IncidentFiles bytes and the `wallet-payment` control are not mutated by IncidentGrep.