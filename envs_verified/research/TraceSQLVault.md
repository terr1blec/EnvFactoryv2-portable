1. **Direction**
`TraceSQLVault` — a read-only observability evidence vault for INC-K8S-4092: SQL over OpenTelemetry-shaped telemetry, structural span-graph traversal, cursor-paginated reading of an immutable cached error stream (`ERR-STREAM-4092`, `SQLITE_FULL` on page 3), and two-stage, snippet-less documentation retrieval for `wal_autocheckpoint`. It fills the "telemetry + documentation meaning" gap left between the cluster operator, the code owner, and the change-control gate.

2. **Overview**
One signed-in Observability Engineer at Northstar Cloud Platform works entirely inside read-only incident evidence for the 08:40 MDT (`2026-08-18T14:40:00Z`) window of `checkout-gateway` `v2.14.0` on `PROD-US-CENTRAL-K8S` / `checkout-prod`. Two connected workflows: (a) quantify and localize the failure — aggregate `http_errors` and `storage_metrics` with SQL, then walk the distributed span graph of a failing request to the SQLite WAL-write hop, then page the cached error stream to line-level `SQLITE_FULL` evidence; (b) explain the mechanism — search a snippet-less documentation index and fetch the `wal_autocheckpoint` / `SQLITE_FULL` sections that state the documented consequence of an autocheckpoint threshold of `0`.

Source grounding: span shape from OpenTelemetry `opentelemetry-proto` `trace/v1` plus the OTLP/JSON mapping and the Semantic Conventions for HTTP spans; identifier semantics from W3C Trace Context; pagination contract from Google AIP-158; SQL semantics and failure codes from the SQLite documentation (dialect, `PRAGMA wal_autocheckpoint`, WAL checkpointing, result codes); `CronJobSpec.suspend` from the Kubernetes `batch/v1` API reference; the "ids only, then fetch" retrieval shape from the Elasticsearch Search API (`_source` filtering) plus Get API.

Scope: 5 read-only entities and 5 (`+1` optional) tools. Exclusions: no writes of any kind, no code/cluster/policy actions, no root-cause verdicts, no cross-trace link traversal, no full-text search over cached streams or doc bodies (deliberately), no clock advance.

**API limitation (stated once):** no public vendor API exposes `execute_log_sql` / `trace_causal_chain` / `read_cached_output_page` / `search_sdk_index` + `fetch_sdk_doc` with these exact names and semantics. The SQLite dialect, result codes, OTel span model, AIP-158 token semantics and Elasticsearch two-stage retrieval shape are verified; the composition is a simulator adaptation. The brief's "Toolathlon-style" pagination and "BFCL-v4-style" two-stage retrieval are benchmark-style patterns, not vendor endpoints — treat them as adaptations, not as product contracts.

3. **Entities**
All records are read-only snapshots of the incident window ending at `2026-08-18T15:00:00Z`. Timestamps are stored as UTC ISO-8601 text with `Z` and millisecond precision, so lexicographic order equals chronological order. Shared case constants (`INC-K8S-4092`, `checkout-gateway`, `v2.14.0`/`v2.13.4`, `c8f41a2`/`a19b044`, `pvc-ledger-wal-01`, `cron/wal-log-compactor`, `ERR-STREAM-4092`, `WHK-PARTNER-09`, `SOP-SRE-219`) come from the shared brief and are not restated here.

**`spans`** — one row per OpenTelemetry span (structural trace evidence, not a causal verdict).
- `trace_id` TEXT(32 lowercase hex, required) — W3C Trace Context 16-byte trace-id rendering.
- `span_id` TEXT(16 lowercase hex, required); `parent_span_id` TEXT(16 hex, **nullable**; the OTel all-zero root marker is normalized to `null` locally).
- `name` TEXT, `kind` TEXT in `{INTERNAL, SERVER, CLIENT, PRODUCER, CONSUMER}` (OTel `SpanKind`).
- `service_name` TEXT (`service.name`), `service_version` TEXT (`service.version`) — e.g. `checkout-gateway` / `v2.14.0`.
- `start_time`/`end_time` TEXT(UTC ISO-8601 ms); `duration_ms` REAL derived (non-negative).
- `status_code` TEXT in `{UNSET, ERROR, OK}`; `status_message` TEXT nullable (OTel `Status.code`/`Status.message`).
- `attributes` JSON object, scalar values only; keys used in this case: `http.request.method`, `http.response.status_code`, `url.path`, `db.system` = `sqlite`, `db.operation.name`, `error.type`.
- Relationship: children reference `parent_span_id` inside the same `trace_id`; a span may have several children. OTel `links` (cross-trace) are **out of scope** for traversal.
- Fixture rule (simulator choice): the failing trace's WAL hop carries `db.system=sqlite`, `db.operation.name="wal_write"`, `status_code=ERROR`, `error.type="sqlite_error"` and **no exception message**, so that SQL localizes the failure to the WAL write while the literal `SQLITE_FULL` code remains obtainable only from the cached stream (page 3). This keeps the pagination workflow load-bearing.

**`http_errors`** — per-minute aggregation buckets per service version, route and error status class (HTTP RED-style metrics; the OTel analogue is `http.server.request.duration` + response status breakdown).
- Keys: `window_start`, `window_end` (60 s buckets, UTC), `service_name`, `service_version`, `route` (e.g. `/api/v1/checkout/confirm`), `method`, `status_code` INTEGER (in this case `500` and `503`).
- `error_count` INTEGER — requests in the bucket with that status.
- `request_count` INTEGER — total requests for that route in the bucket; **denormalized and identical across the status rows of the same bucket** (must be documented on the record, since naive `SUM` over it is wrong).
- `error_rate_pct` REAL = `100 * error_count / request_count` (2 dp); `p99_latency_ms` REAL (bucket-level, likewise repeated).
- Invariants fixed by the shared brief: summing `error_count` over `2026-08-18T14:40:00Z`–`<15:00:00Z` yields **9,568 errors of 52,000 requests = 18.4%**, and the window `p99_latency_ms` is **2,840** against the 400 ms SLO cap. Per-bucket splits are Draft's choice as long as those two roll-ups hold exactly.

**`storage_metrics`** — periodic PVC/storage samples for `checkout-prod`.
- `metric_time` TEXT(UTC), `cluster` (`PROD-US-CENTRAL-K8S`), `namespace` (`checkout-prod`), `pvc_name` (`pvc-ledger-wal-01`).
- `capacity_gib` REAL `64.0`, `used_gib` REAL, `utilization_pct` REAL = `100 * used_gib / capacity_gib` (1 dp).
- Fixed values: at the last pre-09:00 samples, `used_gib = 63.04`, `utilization_pct = 98.5` (63.04/64.0 is exactly 98.5%).
- Optional nullable `db_system` TEXT (`sqlite`) — marks that the volume holds the ledger SQLite database + WAL; no error-code column, to avoid duplicating the stream evidence.

**`cached_streams`** — immutable overlong log captures (one per `stream_id`).
- `stream_id` TEXT PK, e.g. `ERR-STREAM-4092`; `title` TEXT; `service_name`, `service_version`, `pod_name`; `window_start`/`window_end`; `severity` range.
- `total_lines` INTEGER, `default_page_size` INTEGER (=25), `content_sha256` TEXT (immutability proof, returned to the caller).
- Content is an ordered array of lines: `line_no` INTEGER (1-based, contiguous), `ts` TEXT(UTC), `severity` TEXT in `{INFO, WARN, ERROR, CRITICAL}`, `message` TEXT.
- Fixture constraint: the `SQLITE_FULL` lines (`ERROR`/`CRITICAL`, e.g. `sqlite3.OperationalError: database or disk is full` on `wal_write`) must fall inside lines 51–75 so that the **third page at the default page size of 25** contains them; the stream has ≥75 lines. Streams are never mutated or appended — there is no write path.

**`sdk_docs`** (+ `sdk_doc_sections`) — seeded documentation corpus, split so that stage 1 can never leak body text.
- Index projection (the only fields `search_sdk_index` may return): `doc_id` TEXT, `title` TEXT, `version` TEXT.
- Record fields: `product` TEXT in `{sqlite, kubernetes, opentelemetry}`, `doc_version` TEXT, `keywords` TEXT[], `sections`: array of `{section_id, heading, body}` with `body` full text (may exceed the snippet budget; `max_chars` on fetch is the only truncation).
- Ownership: locally authored paraphrases of the cited public documentation (see Reference Data) — **not verbatim vendor text**; label as fixture content.

4. **Tools**

**`execute_log_sql`** — deterministic read-only SQL over exactly `spans`, `http_errors`, `storage_metrics`.
- Input: `sql` (required; one `SELECT`/`WITH…SELECT` statement; ≤4,000 chars), optional `max_rows` (default 100, max 500).
- Effects/return: result columns with declared types, rows, `row_count`, `truncated` boolean, engine note (`sqlite` dialect). Enables discovering `trace_id`s (identifier discovery for `trace_causal_chain`), reproducing 18.4% / 2,840 ms, and locating the WAL-write span.
- Refusals (distinct from "0 rows"): non-`SELECT` statement, multiple statements, write/DDL/`ATTACH`/`PRAGMA`, unknown table or column, reference to a non-allowlisted relation (message lists the three allowlisted tables), nondeterministic function (`random()`, `datetime('now','localtime')` with a variable offset is refused while `datetime('now')`/`current_timestamp` return the fixed clock `2026-08-18T15:00:00Z`), statement limit exceeded. Result truncation at `max_rows` sets `truncated: true` rather than erroring. SQLite's own read-only enforcement (`SQLITE_READONLY` / `PRAGMA query_only`) is the source analogue.

**`trace_causal_chain`** — structural traversal of one trace's span tree.
- Input: `trace_id` (required, 32 lowercase hex), optional `span_id` (focus; default = root), optional `direction` in `{ancestors, descendants, both}` (default `both`), optional `max_depth` (default 8, max 16).
- Return: ordered hops root→leaf with `depth`, `relation` (`parent`/`child`), and the span record; `truncated: true` when `max_depth` cut the walk.
- Refusals: malformed `trace_id` (states the expected format), unknown `trace_id` (`TRACE_NOT_FOUND` — not an empty list), `span_id` not present in that trace.
- Deterministic order: by `start_time`, tie-break `span_id` ascending. Output is structural linkage only; the tool must not label anything a root cause.

**`read_cached_output_page`** — cursor-paginated reading of an immutable stream.
- Input: `stream_id` (required), optional `cursor` (opaque; absent = page 1), optional `page_size` (default 25, min 1, max 100).
- Return: `lines[]`, `page_number`, `total_lines`, `next_cursor` (empty/null on the last page), `content_sha256`.
- Cursors encode `{stream_id, next_line_offset}`; because streams are immutable they never expire and are replayable (idempotent). Reaching page 3 requires two `next_cursor` hops at the default size.
- Refusals: unknown `stream_id`, malformed cursor, cursor issued for a different `stream_id`, `page_size` out of range.

**`search_sdk_index`** — stage 1, snippet-less retrieval.
- Input: `query` (required), optional `product` filter, optional `version` filter, optional `limit` (default 5, max 20).
- Return: entries of **exactly** `[doc_id, title, version]` — no body, no snippet, no score, no other fields.
- Deterministic ranking: exact `doc_id`/title token match, then query-term coverage in title+keywords, then `doc_id` ascending. No matches → empty list (not an error).

**`fetch_sdk_doc`** — stage 2, full section fetch.
- Input: `doc_id` (required), optional `section_id`, optional `max_chars`.
- Return: `doc_id`, `title`, `product`, `doc_version`, and the section(s) with heading + full body; `truncated` only when `max_chars` is supplied.
- Refusals: unknown `doc_id` (`DOC_NOT_FOUND`; must not behave as a search). Missing `doc_id` cannot be substituted by title — the index call is the only route, which is what makes the two-stage contract enforceable.

**Optional 6th — `describe_telemetry_schema`** (recommended only if Draft wants explicit input discovery): returns the three allowlisted tables with column names, SQLite storage types, documented enumerations, the denormalization note for `http_errors.request_count`/`p99_latency_ms`, the UTC convention and the MDT offset (`-06:00`). Grounded in SQLite `PRAGMA table_info` / `sqlite_master` practice. Otherwise fold this content into refusal messages.

5. **State & Rules**
- **Read-only everywhere.** No tool creates, updates or deletes evidence. Telemetry is append-only observation; a wrong *reading* is corrected by re-querying with a narrower window/version or by re-reading the checksummed immutable stream — never by mutating a row. No correction/replacement record exists in this member, and no draft state exists to be sent.
- **Fixed clock.** All tools answer at the shared opening instant `2026-08-18T15:00:00Z` (09:00 MDT, `America/Denver`, DST in effect, UTC-06:00). No clock advance, no tolerance, no "future" rows: the evidence window is `14:40:00Z`–`<15:00:00Z` (08:40–<09:00 local). Rows after `15:00:00Z` do not exist.
- **No post-mitigation claims (scope note, not a conflict).** The ecosystem narrative's "later read showing changed error/latency" is produced by cluster actions outside this member; `TraceSQLVault` holds only the pre-09:00 snapshot and has no write path, so a re-query inside this environment returns the same values. Draft must not seed post-rollback/compaction rows to satisfy that sentence. The fixed upstream facts this member *does* own are: 18.4% error rate, 2,840 ms p99, 98.5% PVC utilisation (63.04/64.0 GiB), `SQLITE_FULL` on page 3 of `ERR-STREAM-4092`, and the `wal_autocheckpoint = 0` → WAL-growth → `SQLITE_FULL` documentation consequence; downstream members key on `checkout-gateway` / `v2.14.0` / the 08:40 window / `ERR-STREAM-4092` page 3.
- **Determinism.** Same input ⇒ byte-identical output: stable ordering (query `ORDER BY`, else primary key ascending), no randomness, no wall-clock dependence, integer/1–2 dp rounding rules stated per field, truncation flagged instead of silently varying.
- **Mistaken inputs.** Distinguish "valid query, zero rows" from refusal. A query against `v2.13.4` (the stable version, which has no incident buckets) returns zero rows, not an error — that is the identity check the operator performs. Wrong/foreign cursors, malformed trace ids, unknown stream or doc ids are explicit refusals.
- **Documented mechanism (source rule, not a local opinion).** `PRAGMA wal_autocheckpoint = N` sets the WAL page count that triggers an automatic checkpoint on commit; the default is 1000 pages; `0` disables automatic checkpointing, so the WAL grows until the volume can no longer be extended and the next write fails with `SQLITE_FULL` (result code 13, "database or disk is full"). This is what the fetched doc section must state (paraphrased, attributed) — with a nominated SQLite version. TraceSQLVault explains the mechanism; it must not assert that this configuration *caused* INC-K8S-4092 (that assertion belongs to the release engineer's diff and the incident record).
- **No cross-member authority.** Nothing here can quarantine a webhook, roll back a deployment, resume a CronJob, patch a file or unlock an SOP; the tools expose evidence only.

6. **Reference Data** (fixture lookups; needed by the named workflow)
- **Time base:** `America/Denver` = UTC-06:00 on `2026-08-18` (MDT); incident window `2026-08-18T14:40:00Z` = `08:40` local; opening instant `2026-08-18T15:00:00Z` = `09:00` local.
- **SQLite result codes** (needed to read and query the stream evidence): `SQLITE_FULL` = 13 ("database or disk is full"), `SQLITE_READONLY` = 8, `SQLITE_BUSY` = 5. Pagination/limit defaults: page size 25 (max 100), SQL `max_rows` 100 (max 500).
- **HTTP error classes** used by `http_errors`: `500` Internal Server Error, `503` Service Unavailable; SLO cap 400 ms.
- **Documentation corpus (max 10 entries; `search_sdk_index` filters by `product`/`version`):**

| doc_id | title | product | version |
|---|---|---|---|
| `sqlite.pragma.wal_autocheckpoint` | PRAGMA wal_autocheckpoint | sqlite | 3.45.1 |
| `sqlite.wal.checkpointing` | Write-Ahead Logging: Checkpointing | sqlite | 3.45.1 |
| `sqlite.rescode.full` | Result Codes: SQLITE_FULL (13) | sqlite | 3.45.1 |
| `sqlite.pragma.page_size` | PRAGMA page_size (default 4096 bytes) | sqlite | 3.45.1 |
| `k8s.batch.v1.cronjob` | CronJob (batch/v1) | kubernetes | v1.30 |
| `k8s.batch.v1.cronjob.spec.suspend` | CronJobSpec.suspend | kubernetes | v1.30 |
| `otel.semconv.http.spans` | Semantic conventions for HTTP spans | opentelemetry | 1.26.0 |
| `otel.trace.data-model` | Traces: spans, parent/child, status | opentelemetry | 1.3.0 |

- Derived value worth seeding in `sqlite.pragma.page_size` / `sqlite.wal.checkpointing`: 1000 pages × 4096 B ≈ 3.9 MiB default autocheckpoint threshold — explains why a disabled threshold plus retry amplification fills a 64 GiB volume.
- Distinguish clearly for Draft: `sdk_docs` is **static seeded lookup content** (a local corpus, not a live vendor feed); `spans` / `http_errors` / `storage_metrics` / `cached_streams` are **fixed case snapshots** whose consequential values are pinned by the shared brief. Seed only the incident window and this corpus; do not build an exhaustive telemetry or documentation database.

7. **Response Examples**
Verified source shapes (kept minimal; local envelopes are Draft's choice).

**OTLP/JSON span** — from `opentelemetry-proto` `trace/v1` with the OTLP/JSON mapping (camelCase; ids as hex strings; `*UnixNano` as strings because they are uint64):
```json
{
  "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
  "spanId": "00f067aa0ba902b7",
  "parentSpanId": "",
  "name": "POST /api/v1/checkout/confirm",
  "kind": 2,
  "startTimeUnixNano": "1787064000000000000",
  "endTimeUnixNano": "1787064002840000000",
  "attributes": [
    {"key": "service.name", "value": {"stringValue": "checkout-gateway"}},
    {"key": "service.version", "value": {"stringValue": "v2.14.0"}},
    {"key": "http.response.status_code", "value": {"intValue": "500"}}
  ],
  "status": {"code": 2, "message": ""}
}
```
(`kind: 2` = SERVER, `status.code: 2` = ERROR per the OTel enum; the ids are the W3C Trace Context specification's example values; `1787064000000000000` = `2026-08-18T14:40:00Z`.)

**Pagination contract** — AIP-158: opaque `page_token` in, `next_page_token` out, empty token = final page; clients must not parse or construct tokens. Local shape may use `null` instead of `""` for the terminal page, but must not re-use the request token.

**Two-stage retrieval analogue** — Elasticsearch Search API with source filtering returns hits *metadata only*:
```json
{"took": 2, "hits": {"total": {"value": 1, "relation": "eq"},
  "hits": [{"_index": "sdk-docs", "_id": "sqlite.pragma.wal_autocheckpoint", "_score": 9.41}]}}
```
then the Get API returns the body:
```json
{"_index": "sdk-docs", "_id": "sqlite.pragma.wal_autocheckpoint", "_version": 1,
 "_source": {"title": "PRAGMA wal_autocheckpoint", "version": "3.45.1", "sections": ["..."]}}
```
The brief's stage-1 triple is exactly `[doc_id, title, version]` — Draft should emit that, not Elasticsearch's `_score`/`_index` fields.

**Unverified, left to Draft:** the `execute_log_sql` result envelope (columns/rows/`row_count`/`truncated`), the `trace_causal_chain` hop list, the cached-page envelope, and all error payloads. No public specification defines these; do not present any invented envelope as a vendor contract. The SQL failure semantics themselves are documented: a write attempt under read-only enforcement returns `SQLITE_READONLY` (8) and a full-volume write returns `SQLITE_FULL` (13).

**Unresolved for Draft (marked, not invented):** per-bucket splits of the 18.4% / 2,840 ms roll-up; the exact `trace_id`/`span_id` set behind the failing request (one canonical trace id is suggested above); severity/verbosity mix of the 110+ `ERR-STREAM-4092` lines outside page 3; and the exact SQLite/Kubernetes/OTel version strings in the corpus (nominated above as 3.45.1 / v1.30 / 1.26.0, adjustable but must stay consistent between index and fetch).

**Sources relied on:** SQLite documentation — "PRAGMA wal_autocheckpoint", "Write-Ahead Logging" (§checkpointing), "Result and Error Codes", "PRAGMA page_size"; OpenTelemetry — `opentelemetry-proto` `trace/v1/trace.proto`, OTLP/JSON mapping, Semantic Conventions for HTTP spans 1.26.0; W3C Trace Context (trace-id/span-id formats); Google AIP-158 (pagination); Kubernetes API reference `batch/v1` `CronJobSpec` (`suspend`); Elasticsearch Search API (`_source` filtering) and Get API.