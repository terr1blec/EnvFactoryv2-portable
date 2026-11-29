1. **Direction**
   QueryBench — the analyst's query desk in the DataWorkshop ecosystem: it mirrors DataShelf's published dataset version, executes one filtered-row query and one grouped aggregation against exactly that version, and saves each execution as an immutable, numbered query version carrying result rows, grouping labels, row count and a citeable checksum. It fills the gap between "what the delivered files contain" (DataShelf) and "what the numbers are" (CalcDesk/Workbench/ReportDesk), which no existing environment covers for this ecosystem.

2. **Overview**
   One signed-in analyst at Bellwether Data Workshop (Duluth, Minnesota; America/Chicago, opening instant Monday 20 July 2026 09:00 local / 14:00Z) works the Halverson Freight Q2 2026 crossdock-dwell engagement. The analyst first records the dataset version the data steward published (pinning the `case_reference` BriefDesk issued and DataShelf's dataset version reference), then runs (a) a filtered row query over `shipments` for the analysis window 2026-04-01…2026-06-30 and (b) a grouped aggregation of dwell by terminal code and reason code — including the blank reason-code group — and reads back rows, grouping labels, row count and checksum that ReportDesk later cites beside the deliverable.

   Source grounding: Amazon Athena is the closest real managed contract — a SQL statement is submitted, executed against a catalog database, and read back by an execution ID as a `ResultSet` with `ResultSetMetadata.ColumnInfo`, a header row, string-typed values and token-based paging (Athena API Reference). Athena's *named queries* are the closest analogue to "a saved query", but Athena saved queries are neither versioned nor pinned to data; version pinning, dataset-version eligibility, grouping labels as first-class output, a total row count and a result checksum are **simulator adaptations** documented in §5.

   Scope/exclusions: QueryBench runs *queries only*. It does not register folders or files, does not interpret or document columns (DataShelf), does not convert minutes→hours or compute median/P90/weighted mean (CalcDesk), does not run programs or produce artifacts (Workbench/ReportDesk). Percentile and median aggregates are deliberately **not** offered here so the CalcDesk boundary in the shared workflow stays real.

3. **Entities**

   **DatasetVersionMirror** — the analyst's copy of one DataShelf-published dataset version; the only thing a query may be pinned to.
   - `dataset_version_reference` (peer-owned, cited opaquely; QueryBench never mints it), `case_reference` (peer-owned, from BriefDesk), `version_number`, `published_at` (UTC instant) and `published_at_local` (America/Chicago), `state` (CURRENT | SUPERSEDED | WITHDRAWN), `supersedes_version_reference`, `superseded_by_version_reference`, `source_folder_reference`, `source_file_checksums` (name → SHA-256), `recorded_at`, `recorded_by`, `note`.
   - Nested `tables[]` (**TableSnapshot**, embedded, not a separate addressable record): `table_name` (`shipments`, `stops`, `terminals`), `row_count`, `source_files[]`, and `columns[]` (**ColumnDoc**): `name`, `data_type`, `unit` (e.g. `minutes`, `pounds`, `miles`, or null), `nullable`, `description`, and — where DataShelf documents a closed value set — `documented_values[]` and `blank_handling` (`NULL` vs empty string vs unmentioned). The mirror preserves DataShelf's names, types, units and blank semantics **verbatim**; the analyst does not re-describe the data (sourcing: Glue `Column{Name,Type,Comment}` plus the `unit`/blank documentation DataShelf adds — the `unit` attribute is not part of Glue's `Column`, so it is carried as peer documentation).
   - The mirror is append-only in substance: its table/column documentation may never be edited after recording; a documentation change arrives only as a new DataShelf dataset version.

   **Query** — the stable, citeable definition of one analytical question within a case.
   - `query_reference` (minted here, e.g. `QRY-0001`), `case_reference`, `purpose` (free text, e.g. "window-filtered shipments"), `query_kind` (`FILTERED_ROWS` | `GROUPED_AGGREGATION`), `table_name`, `current_version`, `latest_dataset_version_reference`, `state` (`ACTIVE` | `VOID`), `created_at`.
   - Two query references are expected per engagement (the filtered query and the aggregation); a rerun after a corrected input creates a **new version of the same query reference**, which is what makes "the same queries rerun against v2" observable downstream.

   **QueryVersion** — one immutable execution of a Query against one pinned dataset version; the unit ReportDesk cites.
   - Identity/standing: `version_number` (1, 2, … within the query reference), `supersedes_version_number`, `state` (`SUCCEEDED` | `FAILED` | `VOID`), `standing` (`CURRENT` | `SUPERSEDED` | `VOID`), `superseded_by_version`, `superseded_reason`.
   - Pin: `dataset_version_reference` and the mirrored `dataset_version_number` it resolved to.
   - Spec (adaptation: a structured spec that is compiled to and recorded as one exact statement — see §5): `select_columns[]`, `filters[]` (`column`, `operator`, `values[]`), `group_by[]`, `aggregates[]` (`function`, `column`, `alias`), `order_by[]` (`column`, `direction`), `row_limit`, and `executed_statement` (the exact SQL text actually run, stored for audit).
   - Timing/statistics: `submitted_at`, `completed_at` (UTC + local), `elapsed_ms` (mirrors Athena `Statistics.EngineExecutionTimeInMillis`), `rows_scanned` (adaptation of `DataScannedInBytes`).
   - Result metadata: `columns[]` (`name`, `label`, `data_type`, `unit`, `nullable` — the source `ColumnInfo` set, extended with `unit` from DataShelf documentation), `row_count` (total rows in the stored result, not the page), `matched_row_count` (filtered queries: rows satisfying the predicate before `row_limit`), `group_count` (aggregations), `grouping_labels[]` (one entry per result row: the ordered group-by column values, with `null` preserved for a blank group), `truncated` (bool, true when `row_limit` cut the result), `checksum_algorithm` (`SHA-256`), `checksum_value`.
   - Rows: stored per version, addressed by `page_index` and `row_index` (adaptation of Athena's `NextToken` paging; page size bounded 1–1000 per Athena `GetQueryResults.MaxResults`).
   - Failure: `error{code, message, offending_column?, offending_value?}` — a FAILED version has no rows and is never citeable.

   **QueryEvent** — append-only audit: `event_reference`, `event_type` (dataset version recorded/superseded, query created, version submitted, version failed, version superseded, checksum verified, version voided), `occurred_at` + `occurred_at_local`, `case_reference`, `query_reference`, `version_number`, `dataset_version_reference`, `actor`, `detail`.

4. **Tools**
   Source-mapped operations (Athena) are named first; local adaptations are marked. All writes cite peer-owned keys (`case_reference`, `dataset_version_reference`) rather than minting them.

   - **`record_dataset_version`** — *adaptation of a catalog registration step; no single Athena call.* Records the DataShelf publication the analyst will query: case reference, dataset version reference and number, published instant, folder and file checksums, and the three tables with column names, types, units, nullability and documented blanks. Effects: creates the mirror; when it names a `supersedes_version_reference`, that earlier mirror becomes `SUPERSEDED` with the pointer recorded. Refuses a dataset version whose `case_reference` differs from a case already on file, or a duplicate `dataset_version_reference` with differing content (re-record is refused; a correction must arrive as a new DataShelf version).
   - **`list_dataset_versions` / `get_dataset_version`** — discovery and the column/unit documentation read an operator needs before writing a spec (no Athena equivalent; catalog reads).
   - **`run_filtered_query`** — the analyst's filtered row query. Required inputs: `case_reference`, `dataset_version_reference`, `table_name`, `select_columns`, `filters`, optional `order_by`, `row_limit`. Effect: allocates a `query_reference` (or uses a supplied existing one) and version 1, executes against that exact version's rows, stores rows + labels + counts + checksum, and returns the citeable reference, row count, matched count, truncation flag and checksum. Refusals in §5.
   - **`run_grouped_aggregation`** — grouped aggregation. Required inputs: as above plus `group_by` (1..n columns) and `aggregates[]` from the closed aggregate vocabulary; no percentile/median function. Effect: one result row per distinct group (including the blank/NULL group), `grouping_labels[]` aligned to result rows, `group_count`, `row_count` = group rows.
   - **`rerun_query`** — recovery/advance path for a corrected input: takes an existing `query_reference`, the case's current `dataset_version_reference`, and optional spec corrections (e.g. a renamed column); creates version n+1 pinned to the new version, marks version n `SUPERSEDED` with a stated reason, and returns the new reference/checksum. This is the tool the corrected-input workflow uses to "rerun the same query".
   - **`get_query`** — read one query version (spec, pin, result metadata, labels, counts, checksum, standing, error). Mirrors `GetQueryExecution`'s role of returning status, statement and statistics by execution ID, with the local additions.
   - **`read_query_rows`** — page a stored result (`page_index`, `page_size` 1–1000, default 1000) returning `rows`, `columns` and `next_page_index`; mirrors `GetQueryResults` paging (`MaxResults`, `NextToken`) and its "results available only for a succeeded execution" behaviour, and its header row is exposed as `columns` rather than duplicated into the data rows (documented Athena behaviour is a header row as the first `ResultSet` row — see §7).
   - **`list_queries`** — find the query reference to cite, by case, kind, state, dataset version or time window.
   - **`verify_result_checksum`** — recompute the SHA-256 over the stored rows and compare with the recorded value; returns match/mismatch plus the recorded and recomputed values. Adaptation (Athena has no result checksum).
   - **`void_query_version`** — retire a version recorded against the wrong dataset version, wrong case or a mistaken filter (`void_reason_code`, `void_note`), keeping rows, labels and checksum readable but removing it from the citable set.
   - **`list_query_events`** — the audit trail.
   - **`get_reference_data`** — the closed vocabularies of §6 before any write.

   Omitted deliberately: arbitrary SQL submission, DDL, table creation, joins across dataset versions, cancel-a-running-query, workgroups/output locations (no object store here), and any percentile function.

5. **State & Rules**

   *Eligibility to execute (local; no Athena analogue).*
   - A query version may be pinned only to a mirror whose `case_reference` equals the request's case reference (else `CASE_MISMATCH`) and whose `state` is `CURRENT` (else `DATASET_VERSION_SUPERSEDED`). Recovery: rerun against the case's current version, or re-record the version if DataShelf restores it. Earlier versions pinned to a now-superseded dataset version stay readable and keep their checksum, but their standing reads `SUPERSEDED` and they are not citeable as current evidence.
   - A voided Query accepts no new versions.

   *Immutability and numbering.*
   - Every execution creates exactly one immutable numbered version; no tool edits a stored version's spec, rows or checksum. A change of spec, pin or result is a new version (`rerun_query`), which marks its predecessor `SUPERSEDED` with a stated reason. Failed versions are kept (with error text) but never satisfy a downstream citation; the corrected successor is the evidence.

   *Column resolution and failure behaviour.*
   - Column names, types and units resolve against the pinned mirror only. An unknown column fails the version with `COLUMN_NOT_FOUND` naming the column and the columns the pinned version actually has (the documented Athena engine v3 error name for this condition); a type-incompatible aggregate or comparison fails with `TYPE_MISMATCH`; a malformed spec fails with `SYNTAX_ERROR`. Whether DataShelf's version 2 renames a column is **not fixed** by the brief — the shared workflow attributes the first non-zero exit to the Workbench program, so QueryBench must support both outcomes: a successful rerun on the same spec, or a `COLUMN_NOT_FOUND` failure followed by a corrected version. Do not make QueryBench fail as a rule.

   *Blanks, NULLs and units (consequential).*
   - The client's export contains blank reason codes. QueryBench preserves the distinction DataShelf documents: `IS_NULL` and equality against `''` are different filters, and a grouped aggregation returns the blank group as its own row whose `grouping_labels` entry is `null` (or `""` if that is what DataShelf documents). The blank group is never dropped or coalesced; no implicit `COALESCE` option exists. This follows SQL standard `GROUP BY` semantics, which treat NULL as a distinct group.
   - Aggregates ignore NULL inputs except `COUNT(*)`; `COUNT(column)` counts non-null values, `COUNT_DISTINCT` counts distinct non-null values (Presto/Athena engine semantics). This matters because a blank reason code and a NULL dwell must not silently change `count` vs `avg`.
   - **No unit conversion happens here.** `dwell_minutes` stays minutes; `unit` is carried into result column metadata from the DataShelf documentation so the analyst can hand CalcDesk "minutes" as the stated source unit. QueryBench must not convert, round or re-scale values.

   *Deterministic results and the checksum (adaptation).*
   - SQL gives no row order without `ORDER BY`. Because the checksum is citeable and must be reproducible, QueryBench orders every result deterministically: the spec's `order_by` when supplied, otherwise the grouping columns ascending (aggregations) or all selected columns ascending (row queries) — and records the effective ordering in the version. `verify_result_checksum` must recompute the same value.
   - Checksum definition (local, to be finalised by Draft but fixed in shape): `SHA-256` over a canonical UTF-8 serialisation of the result — result column order, then row order, values rendered in their documented text form, with NULL and the empty string rendered differently, and no page boundaries or timestamps included. Row limits, paging and re-reads therefore do not change the checksum.
   - `row_count` is the total stored rows, computed over the whole result rather than the page — an adaptation, since Athena's `GetQueryResults` reports no total and is paged by `NextToken` (Athena `MaxResults` 1–1000, default 1000).

   *Input honesty.*
   - Filter values are recorded verbatim. QueryBench does not validate them against BriefDesk's agreed terminal or reason-code scope (that check belongs at DataShelf registration); a filter naming a code absent from the data returns zero rows honestly (`row_count: 0`, no invented rows, no error), which is how the analyst discovers a scope mistake. Distinct terminal codes present can be read from a grouping's labels.
   - A `row_limit` that truncates a result sets `truncated: true`; a truncated result must not be presented as a full aggregation.

   *Time.*
   - `submitted_at`/`completed_at` are UTC instants with America/Chicago local renderings; the opening instant is 2026-07-20T14:00:00Z (09:00 CDT). No clock skew, no future-event tolerance; a query executed at 09:05 local is dated 09:05 local.

   *Downstream standing.*
   - The citation a delivery lead relies on is `query_reference` + `version_number` + `dataset_version_reference` + `checksum_value` + `row_count`/`group_count`. A version that is `VOID`, `FAILED`, or whose dataset version is no longer current must read back as not current so ReportDesk supersedes rather than silently re-citing it.

6. **Reference Data**
   Static vocabularies QueryBench validates against (`get_reference_data`). Representative entries only:

   | Catalogue | Entries |
   |---|---|
   | `query_kind` | `FILTERED_ROWS`, `GROUPED_AGGREGATION` |
   | `filter_operator` | `EQ`, `NE`, `LT`, `LTE`, `GT`, `GTE`, `IN`, `NOT_IN`, `BETWEEN`, `IS_NULL`, `IS_NOT_NULL` |
   | `aggregate_function` | `COUNT`, `COUNT_DISTINCT`, `SUM`, `AVG`, `MIN`, `MAX` (numeric-only: SUM/AVG/MIN/MAX; any type: COUNT/COUNT_DISTINCT). **No median/percentile** — those belong to CalcDesk |
   | `sort_direction` | `ASC`, `DESC` |
   | `version_state` / `standing` | `SUCCEEDED`, `FAILED`, `VOID` / `CURRENT`, `SUPERSEDED`, `VOID` |
   | `dataset_version_state` | `CURRENT`, `SUPERSEDED`, `WITHDRAWN` |
   | `error_code` | `SYNTAX_ERROR`, `COLUMN_NOT_FOUND`, `TABLE_NOT_FOUND`, `TYPE_MISMATCH`, `INVALID_FUNCTION_ARGUMENT`, `NOT_SUPPORTED`, `LIMIT_EXCEEDED`, plus local `CASE_MISMATCH`, `DATASET_VERSION_SUPERSEDED` (the first six are Athena engine v3 error names; the last two are local eligibility codes) |
   | `void_reason_code` | `WRONG_DATASET_VERSION`, `WRONG_CASE`, `WRONG_FILTER`, `DUPLICATE_QUERY`, `OTHER` |
   | `paging` | `page_size` 1–1000, default 1000; `row_limit` max 10000 (local cap) |
   | `checksum` | `SHA-256` |

   Not static reference data: **terminal codes (DUL, SUP, CLQ) and reason codes (WX, DRV, DOCK, MECH, CUST, blank)** arrive as DataShelf column documentation inside each mirrored dataset version, because a corrected version could change them. QueryBench must not hold a second, drifting copy of the client's code set, and must not invent classifications. The column `data_type` vocabulary is likewise DataShelf's (Glue-style names such as `string`, `int`, `bigint`, `double`, `decimal`, `date`, `timestamp`, `boolean` are the expected shape) and is preserved verbatim; the closed list stays with Draft pending DataShelf's own contract.

7. **Response Examples**
   Minimal verified Athena shapes (API version 2017-05-18), shown for the grouped aggregation. These establish the *source* contract QueryBench adapts; the local record/list/pagination/error JSON is left to Draft.

   `GetQueryExecution` — timestamps are epoch seconds (double); `Statistics` carries millisecond timings; `StateChangeReason` is absent when the state is clean:
   ```json
   { "QueryExecution": {
       "QueryExecutionId": "6c5f9a8e-2b1d-4a2e-9a55-0b8d2f1c9a10",
       "Query": "SELECT terminal_code, reason_code, count(*) AS shipment_count FROM shipments GROUP BY 1, 2",
       "StatementType": "DML",
       "ResultConfiguration": { "OutputLocation": "s3://awsexamplebucket/query-results/" },
       "Status": { "State": "SUCCEEDED",
                   "SubmissionDateTime": 1784648700.0,
                   "CompletionDateTime": 1784648700.84 },
       "Statistics": { "EngineExecutionTimeInMillis": 742,
                       "DataScannedInBytes": 18321,
                       "TotalExecutionTimeInMillis": 800,
                       "QueryQueueTimeInMillis": 21,
                       "ServiceProcessingTimeInMillis": 37 },
       "WorkGroup": "primary" } }
   ```
   `GetQueryResults` — all values are strings in `Datum.VarCharValue`; the first `Rows` entry is the header row; `ColumnInfo` supplies `Name`/`Label`/`Type`/`Precision`/`Scale`/`Nullable`/`CaseSensitive`; paging via `NextToken` with `MaxResults` 1–1000:
   ```json
   { "UpdateCount": 0,
     "ResultSet": {
       "Rows": [
         { "Data": [ { "VarCharValue": "terminal_code" },
                     { "VarCharValue": "reason_code" },
                     { "VarCharValue": "shipment_count" } ] },
         { "Data": [ { "VarCharValue": "SUP" }, { "VarCharValue": "" }, { "VarCharValue": "37" } ] },
         { "Data": [ { "VarCharValue": "DUL" }, { "VarCharValue": "WX" }, { "VarCharValue": "412" } ] }
       ],
       "ResultSetMetadata": { "ColumnInfo": [
         { "CatalogName": "hive", "SchemaName": "halverson", "TableName": "shipments",
           "Name": "terminal_code", "Label": "terminal_code", "Type": "varchar",
           "Precision": 2147483647, "Scale": 0, "Nullable": "UNKNOWN", "CaseSensitive": true },
         { "CatalogName": "hive", "SchemaName": "halverson", "TableName": "shipments",
           "Name": "shipment_count", "Label": "shipment_count", "Type": "bigint",
           "Precision": 19, "Scale": 0, "Nullable": "UNKNOWN", "CaseSensitive": true } ] } },
     "NextToken": "eyJhbGciOi..." }
   ```
   Notes for Draft: the header row is an Athena wire detail — QueryBench exposes those names as `columns` instead of duplicating them as data; `unit` has no Athena `ColumnInfo` field and comes from DataShelf documentation; `row_count`, `grouping_labels`, `checksum_value`, `truncated` and the dataset-version pin have no Athena counterpart and are local fields. `GetQueryResults` is only valid for a succeeded execution (an `InvalidRequestException` otherwise), which is the source basis for "a FAILED version has no rows". `CreateNamedQuery`/`GetNamedQuery` (`Name`, `Database`, `QueryString`, `NamedQueryId`, `WorkGroup`) is the closest source feature for a saved query, but saved queries are unversioned and unpinned — so the numbered, dataset-pinned query version is a declared adaptation, not a vendor contract.

   Unresolved / left to Draft: DataShelf's exact column `data_type` and `blank_handling` vocabulary; the local query/list/pagination/error envelopes; the canonical serialisation string used for the checksum; whether the two run tools are merged into one `run_query` with a `query_kind` discriminator.