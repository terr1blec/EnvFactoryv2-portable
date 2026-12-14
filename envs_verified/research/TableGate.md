## 1. Direction

**TableGate** — the Ridgeway Model Lab data platform administrator's authorized-table console: it registers the predictions table the lab's runs write to, grants and revokes table-level read access for the analyst, executes the analyst's run-filtered query against the current table content, and returns an immutable, checksummed result set with its own query identifier. It fills the gap the ModelLab ecosystem has after ArtifactStore/MetricsDesk: nobody yet owns the *authorized cloud table* an analyst queries by run reference and cites by query ID.

## 2. Overview

One signed-in operator — the lab's data platform administrator — works two connected jobs on one table. First, **access administration**: the administrator holds the identity and column schema of the authorized `predictions` table and grants or revokes table-level `SELECT` (read) to a named analyst principal. Second, **query execution**: the analyst asks for the prediction rows of one run by `run_request_reference`; the operator submits the query against the current table content, and the desk either refuses it (no active grant, unknown column, unknown table) or returns a result set with its own query ID, row count, byte estimate, schema and a SHA-256 checksum the analyst keeps beside the comparison.

The real-world basis is the **Google BigQuery REST API v2** (`bigquery/v2`), which is the closest documented public contract for "grant table-level read access, run a query, page the rows back, cite the job": `jobs.query` (submit, returns `jobId`, `jobComplete`, `schema`, `totalRows`, `totalBytesProcessed`, `cacheHit`, `pageToken`, `rows`), `jobs.getQueryResults` (poll / page / read `errors[]`), `tabledata.list` (page a table's rows by `startIndex`/`pageToken`), `tables.get` (the Table resource with `schema.fields[]`, `numRows`, `etag`, `lastModifiedTime`) and `tables.getIamPolicy`/`tables.setIamPolicy` (table-scoped IAM bindings of `role` + `members`). Sources used from knowledge, not fetched: *BigQuery REST API v2 reference* (`jobs.query`, `jobs.getQueryResults`, `jobs.list`, `tabledata.list`, `tables.get`, `tables.getIamPolicy`, `tables.setIamPolicy`, `Policy`, `Table`, `Job`, `QueryParameter`), *BigQuery IAM roles and access-control documentation* (`roles/bigquery.dataViewer`), and *BigQuery query-cache and job-retention documentation*.

**Scope and exclusions, stated once:** one registered table only (no joins, no other tables, no datasets beyond the one that holds it); `SELECT`-only — no DDL/DML, no table creation, no schema editing; authorization is **table-level**, not per-run, per-row or per-column; no cost billing workflow beyond the byte estimate BigQuery reports; no dashboards, exports or scheduled queries. Two documented behaviours are deliberately **not** reproduced: BigQuery's query-result retention/expiry and its query cache. TableGate keeps every result set readable and re-verifiable indefinitely, because the analyst's comparison must stay traceable after the day of the query (explicit simulator divergence, see §5).

## 3. Entities

**AuthorizedTable** — the one table this desk administers. Identity and shape mirror the BigQuery `Table` resource (`tables.get`): a fully-qualified `table_reference` (`project.dataset.table`, source form `projectId:datasetId.tableId` in the resource `id`), `friendly_name`, `description`, ordered `schema` fields (each with `name`, `type`, `mode` = `NULLABLE`/`REQUIRED`/`REPEATED`, optional `description`), `etag`, `last_modified_time`, current content-version pointer, `state`. Source note: BigQuery returns `numRows` and `numBytes` as **JSON strings** (uint64), not numbers — preserve that when quoting source shape, and let Draft choose integer locally (see §7).

**PredictionRow** — one scored example the table holds, addressed by the run that produced it. Columns required by the ModelLab workflow: `run_request_reference` (STRING, REQUIRED — the shared key from RunDesk, the column every analyst filter uses), `example_id` (STRING, REQUIRED), `split` (STRING), `label` (INT64), `predicted_label` (INT64), `score` (FLOAT64), `scored_at` (TIMESTAMP). Row identity is `(run_request_reference, example_id)`; Draft may keep the column set fixed or make it part of the registered schema. These are simulator-local column choices grounded only in "predictions filtered by run reference"; the vendor fact is the schema shape (`schema.fields[]` with `name`/`type`/`mode`), not this column list.

**TableContentVersion** — the local record that the table's content changed (a run's predictions landed). Fields: `version_number`, `row_count`, `byte_size`, `loaded_at` (UTC instant), loader/source references (the run references loaded, or a loader job reference), `state` (`CURRENT`/`SUPERSEDED`), `superseded_by_version_number`, `note`. **Adaptation**: BigQuery has no numbered table version; its analogues are the Table resource's `etag` and `lastModifiedTime` and the `FOR SYSTEM_TIME AS OF` snapshot decorator. A version is needed here so a result set can be marked as resting on content that has since changed.

**TableGrant** — one table-level read authorization, the local record of a BigQuery IAM policy binding. Fields: `grant_reference`, `table_reference`, `principal` (the analyst's identity as the operator states it), `privilege` (closed: `SELECT`), `role` (`roles/bigquery.dataViewer` — the documented role that carries `bigquery.tables.get` and `bigquery.tables.getData`), `state` (`ACTIVE`/`REVOKED`), `policy_version`/`etag`, `granted_at`, `granted_by`, `revoked_at`, `revocation_reason_code`, `note`. A grant is for the **table**, never for a run, a result set or a time window.

**QueryExecution** — the immutable executed query and its result metadata, keyed by the local `query_reference` (the query ID the analyst cites). Fields: `query_reference`, `table_reference`, `table_content_version`, `principal`, `query_spec` (filter values incl. `run_request_reference`, selected columns, ordering, row limit, page size), `state` (`SUCCEEDED`/`FAILED`; optional `RUNNING` only if Draft models asynchronous jobs), `submitted_at`, `started_at`, `ended_at`, `row_count`, `total_bytes_processed` (estimate), `schema` echoed as executed, `checksum_algorithm` (`SHA-256`), `checksum_value`, `page_count`, `grant_reference_used`, `cache_hit` (source field; local default `false`), refusal/error (`error_reason`, `error_message`, `error_location`), and void fields (`voided_at`, `void_reason_code`, `void_note`). Source mapping: `query_reference` ↔ `jobReference.jobId`; `row_count` ↔ `totalRows` (string in source); `total_bytes_processed` ↔ `totalBytesProcessed` (string in source); `checksum_value` has **no** BigQuery counterpart — it is a TableGate adaptation.

**ResultPage / ResultRow** — stored rows of a result set, addressed by page index and row index, values typed per the executed schema. Source shape note: BigQuery returns rows as `rows[].f[].v` with all values as strings (and `TIMESTAMP` as floating-point epoch seconds unless `formatOptions.useInt64Timestamp` is set). Draft may return typed JSON values locally; if it does, state that choice, because it differs from the source wire.

**QueryEvent** — append-only trail: table registered/corrected, content version recorded, grant created/revoked/refused, query submitted, query refused, query succeeded, checksum verified, result voided.

## 4. Tools

Necessary capabilities for the two workflows, with the source operation each rests on. Names, signatures, defaults and envelopes are Draft's; every tool reads/writes the shared records above and uses `run_request_reference` verbatim as the case key.

**Discovery and prerequisite reads**
- `get_reference_data` — closed catalogues before any write: column types, privileges and roles, query states, error/refusal reason codes, void reason codes, page-size and row-limit bounds, checksum spec. (Source basis: BigQuery `QueryParameterType` types and documented job error reasons.)
- `list_tables` / `get_table` — find the authorized table and read its schema, current content version, grant count and state. (Source: `tables.list` / `tables.get`.)
- `get_table_access` — authorization read for one principal on one table: allowed/denied with the reason and the governing grant reference. Needed so the analyst's refusal is explainable before a query. (Source basis: `tables.getIamPolicy` evaluated for one member/role.)

**Access administration**
- `register_table` (or equivalent) — record the authorized table identity and ordered schema; returns `table_reference` used everywhere else. Refuses a duplicate reference or an unknown column type. (Source: `tables.insert`/`tables.get` shape.)
- `grant_table_read_access` — create an `ACTIVE` `SELECT` grant for a principal, recording `role`, `granted_by`, `granted_at` and the resulting policy version. Refuses a duplicate active grant for the same principal and table. (Source: `tables.setIamPolicy` adding a `roles/bigquery.dataViewer` binding member.)
- `revoke_table_read_access` — set a grant `REVOKED` with a reason code; the table stays, prior result sets stay readable. (Source: `tables.setIamPolicy` removing the member.) Source rule to honour: `setIamPolicy` requires the policy `etag` from a prior read and **fails when the etag is stale** — carry the same rule on grant/revoke writes.
- `list_table_grants` — filter grants by table, principal and state, so the administrator can audit who can read the table.

**Core query lifecycle**
- `record_table_content_version` (refresh/load) — record that the table's content changed: version number, `row_count`, `byte_size`, `loaded_at`, source run references, and the rows loaded; the prior version becomes `SUPERSEDED` with a pointer. **Adaptation** of `lastModifiedTime`/`etag` plus the platform's own load job; the admin is recording a completed load, not performing one.
- `run_table_query` — the core write. Inputs: `table_reference`, `principal`, filter values (at minimum `run_request_reference`), selected columns, ordering, row limit, page size. Effects: validate the principal's `ACTIVE` grant (else refuse `accessDenied`), validate the table is registered and `ACTIVE` (else `notFound`), validate the filter columns and values against the schema (unknown column or wrong type → `invalidQuery`), execute against the **current** content version, allocate `query_reference`, store rows, compute `row_count` and SHA-256, return metadata plus the first page. A query returning zero rows is a **`SUCCEEDED`** result with `row_count: 0`, not an error. (Source: `jobs.query` with `useLegacySql=false` and a `STRING` `queryParameters` binding for the run reference; `jobComplete`/`pageToken`/`totalRows` behaviour; `dryRun` is the source analogue for validate-only, optional locally.)
- `get_query` — full metadata readback of one `query_reference`: spec, state, table content version, row count, byte estimate, checksum, grant used, refusal or error, void state. (Source: `jobs.getQueryResults` metadata fields.)
- `read_query_result` — page the stored rows by page index or `page_token` with the page's row count, so a large result is read without truncation. (Source: `jobs.getQueryResults` `pageToken`/`maxResults`; `tabledata.list` `startIndex`/`pageToken`.)
- `list_queries` — discovery by table, principal, `run_request_reference`, state and time window, so the analyst finds the query ID to cite without guessing. (Source: `jobs.list` filtered by `minCreationTime`; note BigQuery lists jobs from roughly the last six months by default.)
- `verify_result_checksum` — recompute SHA-256 over the stored rows and compare with the recorded value; report a mismatch or "unavailable" (rows not held) rather than asserting a match.
- `void_result_set` — retire a result set recorded against the wrong table, wrong filter value or wrong limit, or one resting on content that has since been corrected, keeping rows, row count and checksum readable; a replacement query issues a **new** `query_reference`.
- `list_query_events` — audit read of grants, content versions, submissions, refusals, results and voids.

No table-schema mutation, row insert/update/delete, export, scheduled query or second-table operation is in scope; those are deliberate exclusions, not omissions.

## 5. State & Rules

- **Authorization is table-level and evaluated at query time.** A query succeeds only while an `ACTIVE` `SELECT` grant exists for that principal on that table. The grant is not scoped to a run, a campaign or a result set, and holding one does not expose any other table, job log or run configuration (ecosystem rule, TableGate side). Revoking a grant blocks *new* queries; it does not alter or invalidate an already returned result set, whose checksum still verifies — the source analogue is that removing a BigQuery table binding does not retroactively change a completed job's results.
- **Grants carry a policy version.** Grant and revoke writes must present the current policy version/etag; a stale one is refused (`stalePolicy`/aborted), mirroring `tables.setIamPolicy`'s documented etag requirement. Recovery: re-read the policy, then re-apply.
- **Query scope is closed.** One registered table, `SELECT` only, no joins, no sub-selects against other tables, no DDL/DML. Unknown table → `notFound`; unknown or unselected column, wrong value type, or a filter that is not a supported operator → `invalidQuery`; missing `run_request_reference` filter → `invalid`. These are the documented BigQuery job error reasons (`accessDenied`, `notFound`, `invalidQuery`, `invalid`, `required`) surfaced through `errors[].reason` with a `location`; the desk returns them as refusals and records a `FAILED` query with a `query_reference` so the refusal is inspectable rather than silent.
- **Results are deterministic and immutable.** Rows are returned in a documented order (default `example_id` ascending; an explicit `order_by` overrides) so `row_count` and the SHA-256 checksum are reproducible. A completed result set is never edited, re-paged with different values or re-checksummed; a correction is a **new query** with a new `query_reference`, and the old one may be voided with a reason code while remaining readable.
- **Zero rows is legitimate.** Querying a run that has not yet landed in the table returns `SUCCEEDED` with `row_count: 0` and the checksum of an empty row sequence — the desk must not turn "not yet loaded" into a failure, because the analyst needs to distinguish it from a refusal.
- **Content versions and currency.** Every result set records the table content version it ran against. Recording a new content version supersedes the prior one: earlier result sets stay readable, keep their checksums and stay bound to the superseded version, and the desk marks them as resting on superseded table content so the analyst re-queries before citing them in a comparison. New queries always run against the `CURRENT` version. (Adaptation of BigQuery `etag`/`lastModifiedTime`/`FOR SYSTEM_TIME AS OF`.)
- **Retention: deliberate divergence.** BigQuery keeps query results only while the job's result table exists (cached results expire after about 24 hours) and its `jobs.list` shows roughly the last six months of jobs; a later `jobs.getQueryResults` returns `notFound` and the query must be re-run. TableGate instead keeps every result set readable and checksum-verifiable indefinitely, because the analyst's comparison record must remain traceable after the day of the query. State this divergence in the desk's own documentation; it is a simulator choice, not vendor behaviour.
- **Correction coverage.** Wrong principal on a grant → revoke and re-grant (never edit the principal in place). Wrong table registered or wrong schema → correct or retire the table record and re-register, keeping the earlier record; result sets already bound to it stay readable. Wrong filter value (a mistyped `run_request_reference`), wrong limit, or a query run before a grant was properly scoped → void the result set with a reason code and run a replacement query. A query whose result is known-wrong is never "fixed" by rewriting rows or the checksum.
- **Timestamps** are UTC instants (`2026-07-20T14:00:00+00:00` at open); the lab workday is America/Chicago 09:00–17:30, so opening fixtures are 09:00 CDT. Units: `total_bytes_processed` in bytes; `score` as a fraction (FLOAT64, no percent scaling); no USD anywhere in this desk.
- **Unresolved / for Draft:** the exact local identifier format for `query_reference` and `grant_reference`; whether `run_table_query` is synchronous or modelled as submit-then-poll; the local maximum rows per query and per page; whether result rows are typed JSON or BigQuery-style `f/v` strings; whether the table's opening content version exists at open or arrives through the workflow.

## 6. Reference Data

Needed because every write is validated against closed vocabularies and the operator must not guess a code. Representative entries only.

| Catalogue | Representative entries | Used by |
|---|---|---|
| Column types (BigQuery `QueryParameterType`/schema types) | `STRING`, `INT64`, `FLOAT64`, `BOOL`, `TIMESTAMP` (also `DATE`, `NUMERIC`, `STRUCT`, `ARRAY` if the schema needs them) | `register_table`, query validation |
| Privileges / roles | `SELECT` → `roles/bigquery.dataViewer` (`bigquery.tables.get`, `bigquery.tables.getData`) | `grant_table_read_access`, `get_table_access` |
| Grant states | `ACTIVE`, `REVOKED` | grant tools |
| Query states | `SUCCEEDED`, `FAILED` (`RUNNING` if async) | `run_table_query`, `get_query`, `list_queries` |
| Query/refusal reasons (BigQuery job error reasons) | `accessDenied`, `notFound`, `invalidQuery`, `invalid`, `required`, `stalePolicy`, `quotaExceeded` | refusals and error records |
| Void reason codes (local) | `wrong_table`, `wrong_filter_value`, `wrong_limit`, `superseded_table_content`, `recorded_in_error`, `retracted_by_analyst` | `void_result_set` |
| Paging limits | default page size 10,000 rows; `page_token`/`startIndex` for the next page; documented local maximum rows per query | `run_table_query`, `read_query_result` |
| Checksum spec (local) | `SHA-256` over rows in returned order, each row canonicalised as UTF-8 NDJSON in schema column order, `\n`-terminated; empty result → digest of empty input | `run_table_query`, `verify_result_checksum` |

Prerequisite data for a reachable workflow: the registered table identity with its ordered schema (including `run_request_reference` STRING REQUIRED), a `CURRENT` content version, and a named analyst principal. Opening state, per the ecosystem brief, is that nothing has been submitted for the comparison — so the table may hold a `CURRENT` version with no rows for the campaign's runs (a zero-row query is then the first legitimate result), and whether an `ACTIVE` grant pre-exists or must be created through `grant_table_read_access` is Draft's choice. Seed values are illustrative, not a closed eligibility catalogue.

## 7. Response Examples

Verified source shapes, kept minimal. **No local TableGate record/list/error JSON is prescribed** — the desk's `query_reference`, `checksum`, content versions, grants and void fields have no BigQuery counterpart and are Draft's to design.

`jobs.query` (BigQuery REST v2) — 200 with a completed, paginated result; note the string-typed 64-bit values:

```json
{
  "kind": "bigquery#queryResponse",
  "jobReference": { "projectId": "ridgeway-lab", "jobId": "job_7Xq2", "location": "US" },
  "jobComplete": true,
  "cacheHit": false,
  "schema": {
    "fields": [
      { "name": "run_request_reference", "type": "STRING", "mode": "REQUIRED" },
      { "name": "example_id", "type": "STRING", "mode": "REQUIRED" },
      { "name": "predicted_label", "type": "INTEGER", "mode": "NULLABLE" },
      { "name": "score", "type": "FLOAT", "mode": "NULLABLE" }
    ]
  },
  "totalRows": "2",
  "totalBytesProcessed": "1048576",
  "pageToken": "next-page-token",
  "rows": [
    { "f": [ { "v": "RUN-2026-0714-001" }, { "v": "ex-0001" }, { "v": "1" }, { "v": "0.9134" } ] },
    { "f": [ { "v": "RUN-2026-0714-001" }, { "v": "ex-0002" }, { "v": "0" }, { "v": "0.1027" } ] }
  ]
}
```

`jobs.getQueryResults` — an invalid query surfaces HTTP 400 (or an incomplete job's `errors[]`) with reason and location:

```json
{
  "error": {
    "code": 400,
    "message": "Unrecognized name: run_reference at [1:41]",
    "errors": [ { "message": "Unrecognized name: run_reference at [1:41]", "domain": "global", "reason": "invalidQuery", "location": "query", "locationType": "parameter" } ],
    "status": "INVALID_ARGUMENT"
  }
}
```

`jobs.getQueryResults` — no grant on the table:

```json
{ "error": { "code": 403, "message": "Access Denied: Table ridgeway-lab.predictions.eval_rows: User does not have permission to query table ridgeway-lab.predictions.eval_rows.", "errors": [ { "message": "Access Denied: Table ridgeway-lab.predictions.eval_rows: User does not have permission to query table ridgeway-lab.predictions.eval_rows.", "domain": "global", "reason": "accessDenied" } ], "status": "PERMISSION_DENIED" } }
```

`tables.get` — the Table resource; `numRows`/`numBytes` are strings:

```json
{
  "kind": "bigquery#table",
  "id": "ridgeway-lab:predictions.eval_rows",
  "tableReference": { "projectId": "ridgeway-lab", "datasetId": "predictions", "tableId": "eval_rows" },
  "friendlyName": "July 2026 sparse-attention predictions",
  "schema": { "fields": [ { "name": "run_request_reference", "type": "STRING", "mode": "REQUIRED" }, { "name": "example_id", "type": "STRING", "mode": "REQUIRED" } ] },
  "numRows": "1250000",
  "numBytes": "41200000",
  "etag": "BwXk9c0abc=",
  "creationTime": "1752573600000",
  "lastModifiedTime": "1752916800000",
  "type": "TABLE"
}
```

`tables.getIamPolicy` / `tables.setIamPolicy` — table-scoped bindings; `etag` must be echoed back on write:

```json
{
  "version": 1,
  "etag": "BwXk9c0abc=",
  "bindings": [
    { "role": "roles/bigquery.dataViewer", "members": [ "user:analyst@ridgewaylab.example" ] }
  ]
}
```

`tabledata.list` — row paging: `{ "totalRows": "1250000", "pageToken": "...", "rows": [ { "f": [ { "v": "..." } ] } ] }`.

**Unverified in these sources:** a result-set checksum, a numbered table content version, a mutable grant record with revocation reason, and a voided-but-readable result set. These are TableGate adaptations required by the ModelLab workflow and must be presented as the desk's own records, never as BigQuery endpoints or fields. If Draft returns typed JSON row values or integer `row_count`/`total_bytes_processed`, say so explicitly, since the source wire uses strings for 64-bit values and epoch-second floats for `TIMESTAMP`.