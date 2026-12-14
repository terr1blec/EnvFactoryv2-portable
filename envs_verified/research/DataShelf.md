1. **Direction** — **DataShelf**, the data steward's source-file and table registry inside the supplied DataWorkshop ecosystem (Bellwether Data Workshop, Duluth). It fills the gap between a client's raw delivered export and the analyst's queries: a delivered folder becomes a checksummed file inventory and a documented, numbered dataset version that QueryBench pins and ReportDesk names.

2. **Overview** — One operator: the data steward at Bellwether Data Workshop. At 2026-07-20 09:00 America/Chicago (14:00Z) the Halverson Freight Q2 2026 crossdock export has arrived as a folder of CSV files and *nothing is registered*. The steward (a) records the case expectations the engagement manager issued (case reference, client, window, terminals, agreed code set), (b) registers the delivered folder and inventories every subfolder and file with size, media type and SHA-256, (c) inventories the tables inside those files — column names, types, units, documented blanks, allowed values, key columns, row counts — and (d) publishes numbered dataset versions that freeze that inventory; a corrected file later produces a superseding version 2 while version 1 stays readable and marked superseded. The steward records what the files say and never interprets the numbers; conversion (minutes→hours), statistics and the analysis program belong to CalcDesk and Workbench.

Source basis: no vendor product is adopted. DataShelf is a workshop-internal registry, and its field semantics are modelled on two published specifications — the **Frictionless Data Table Schema / Data Package v1 specifications** (`specs.frictionlessdata.io`: resource `name`/`path`/`profile`/`format`/`mediatype`/`bytes`/`hash`, `schema.fields[].name|type|constraints`, `missingValues`, `primaryKey`) and the **AWS S3 API Reference `ListObjectsV2`** (folder listing with `Contents[].Key|Size|ETag|LastModified`, `CommonPrefixes`, `IsTruncated`, `MaxKeys` default 1000). Version-replacement semantics follow the **DataCite Metadata Schema 4.5** `relatedIdentifier` relation types (`IsNewVersionOf`, `IsPreviousVersionOf`, `Obsoletes`, `IsObsoletedBy`). All registry records, identifiers, statuses and response envelopes are **simulator-local** (see §7).

Scope exclusions: DataShelf does not store or serve file bytes as a document store, does not run queries, does not compute conversions or statistics, does not judge analytical validity, and does not decide readiness for delivery. It holds no client-facing artifact.

3. **Entities** — define once; the steward owns all of them.

- **CaseReference** (mirror, not owner) — the steward's local copy of the brief facts she must check a delivery against: `case_reference` (issued by BriefDesk, opaque string; the same value QueryBench and ReportDesk cite), `client_name`, `analysis_window_start`/`analysis_window_end` (calendar dates), expected terminal codes, expected exception reason codes **including the blank**, expected table names, expected deliverable formats and due instant. Purpose: catch a stray file or an out-of-set code at registration rather than at delivery. It is a mirror: DataShelf never invents a case reference, and correcting the mirror is a steward action with an audit event. Terminal, code and table expectations are **local documentation of brief facts**, not a source API.
- **DeliveryFolder** — one delivered client export registered against exactly one `case_reference`. Fields: `folder_reference` (local), `case_reference`, `source_folder_name`, `storage_path`, `received_at` (ISO 8601 instant with offset; the export's arrival, not the registration moment), `registered_at`, `delivery_method` (local code, e.g. `CLIENT_UPLOAD`), `entry_count`, `file_count`, `total_bytes`, `folder_manifest_digest`, `status` (`registered` | `withdrawn`), `notes`. One folder may carry many dataset versions; a corrected input replaces files *within* the same folder rather than creating a new one, so the version chain stays on one case.
- **SourceEntry / SourceFile** — one inventory line per path inside the folder. Subfolders appear as entries of `entry_kind = folder` (from `CommonPrefixes` semantics); files as `entry_kind = file` with: `relative_path` (POSIX separators, no leading slash, unique within the folder), `file_name`, `media_type` (e.g. `text/csv`), `format` (`csv`), `size_bytes` (integer), `sha256` (lowercase 64-hex over the file bytes), `data_row_count` (observed data rows, header excluded; nullable), `has_header` (boolean), `delimiter`, `encoding` (e.g. `utf-8`), `role` (`table_source` | `reference_master` | `readme` | `schema` | `unexpected`), `status` (`registered` | `replaced` | `voided`), `received_at`, `replaces_file_id`, `void_reason_code`. The file record is the evidence: a version's citable checksum must resolve to a registered file, and an object-store `ETag` (MD5, quoted) is **not** a substitute for SHA-256 (see §7).
- **TableInventory** — a table the steward finds inside a file: `table_name` (`shipments`, `stops`, `terminals` for the Halverson export), `source_file`, `table_kind` (`event_table` | `master_table` | `lookup_table`), `row_count`, `column_count`, `primary_key` (list of column names, may be empty), `notes`. Mutable until a version is published; thereafter frozen inside the version snapshot.
- **ColumnDefinition** — one ordered column of a table: `position` (1-based), `name`, `data_type` (closed catalog, §6), `unit` (closed catalog, §6; required for numeric types), `missing_values` (list of literal strings treated as blank; default `[""]`), `allowed_values` (optional closed list, e.g. `["WX","DRV","DOCK","MECH","CUST"]`), `required` (boolean), `description`, `observed_value_count` (distinct non-blank values observed at inventory, informational), `observed_blank_count`. Column names are unique per table and are the names QueryBench writes in SQL.
- **DatasetVersion** — the citable, immutable, numbered snapshot: `version_reference` (local, opaque, stable; what QueryBench pins and ReportDesk names), `version_number` (1, 2, … per case), `case_reference`, `delivery_folder`, `published_at`, `published_by`, `status` (`published` | `superseded` | `withdrawn`), `supersedes_version_reference`, `superseded_by_version_reference`, `supersession_reason_code`, `note`, `table_count`, `total_row_count`, `manifest_digest`, `input_status` (computed read: `current` when every cited file is still `registered` and unchanged, `stale_input` when a cited file has since been replaced or voided).
- **VersionTableSnapshot** — per version, per table: `table_name`, `relative_path`, `sha256`, `row_count`, `column_count`, ordered `columns[]` (a frozen copy of ColumnDefinition). This is what makes "a result set from version 1 can never be mistaken for the same query run against a later version" true: the version carries its own file hashes and column manifest.
- **VersionEvent** — append-only audit: `event_id`, `event_type` (folder registered / folder corrected / file registered / file replaced / file voided / inventory saved / version published / version superseded / version withdrawn / checksum verified), `case_reference`, `version_reference`, `folder_reference`, `at`, `actor`, `reason_code`, `note`, `changed_fields`.

4. **Tools** — capability level; local names, signatures, defaults and envelopes are Draft's. Each capability must either discover an identifier, advance state, verify an effect, or provide recovery.

- **Read the closed vocabularies** (reference-data read) — returns the type catalog, unit catalog, missing-value convention, file roles, folder/file/version statuses, supersession and withdrawal reason codes, checksum algorithm and hex form, reference formats and list pagination limits, so no caller guesses an accepted value.
- **Record the case reference** (mirror) — inputs: case reference, client name, analysis window, expected terminals, expected reason codes including blank, expected table names, expected deliverable formats and due instant. Effect: creates the local CaseReference used by registration and publication checks. Refusals: empty/blank case reference; duplicate case reference (correct the existing one instead).
- **Correct the case reference** — fix a mistyped window, code set or expected table list before it has been relied on by a published version; recorded with an audit event. A correction that removes a code already observed in a published version is allowed but flagged in the response, since it changes nothing about the published snapshot.
- **Read the case reference** and **list case references** — the operator's way to identify the same case downstream.
- **Register the delivered folder** — inputs: case reference, source folder name, storage path, `received_at`, delivery method, and the file/subfolder manifest (relative path, kind, media type, size, SHA-256, observed data row count, header/delimiter/encoding, role). Effects: creates DeliveryFolder + SourceEntries, computes `folder_manifest_digest`, and returns `expected_files_present`, `missing_expected_files`, `unexpected_files` (registered with role `unexpected`, excluded from tables until the steward includes or voids them) and `code_values_outside_case_set` where a file's observed values can be compared. Refusals: unknown case reference; duplicate relative path; malformed SHA-256 (not 64 lowercase hex); negative size; `received_at` later than the desk's current time; a file whose declared row count is negative.
- **Read / list delivery folders**, **read a source file**, **list source entries** — readback of registered facts, roles, statuses and the tables cut from each file.
- **Correct a source file** — fix a mistyped path, size, media type or checksum, or re-key `received_at`, while **no published version cites that file**. Refusal once cited: `file_cited_by_published_version` — the supported path is to void/replace the file and publish a corrected version, so a known-wrong hash is never silently edited under a live version.
- **Replace a source file** (corrected input arrives) — inputs: folder, relative path, new `received_at`, new size, new SHA-256, new row count, reason code, note. Effect: the previous file becomes `replaced` and the new record points at it via `replaces_file_id`; any published version citing the old file reads `input_status = stale_input`. Refusal: same SHA-256 as the current file (`no_change`); a replacement for a file that was voided (register it fresh).
- **Void a source file** — retire evidence registered in error or a stray file, with reason code and note; the record stays readable. Refusal: voiding the only file of a table that a published version cites without naming a replacement (`replacement_required`).
- **Save / update / discard the table inventory** — record tables, columns, types, units, missing values, allowed values, key columns and row counts for the folder, correct them freely, or discard an unsaved inventory; invisible to QueryBench until a version is published.
- **Publish a dataset version** — input: folder, optional `supersedes_version_reference`, `supersession_reason_code`, `note`. Effects: freezes the inventory into VersionTableSnapshots, allocates the next version number and a version reference, computes the manifest digest, and (when superseding) marks the earlier version `superseded` with the stated reason while leaving it readable. Refusals (coded, each with the required fix): `no_tables_inventoried`; `table_source_file_not_registered`; `file_checksum_mismatch` (inventory row count or hash disagrees with the registered file); `expected_table_missing` (a table the case reference lists has no inventory entry); `undeclared_observed_value` (an observed value outside the column's declared `allowed_values` and not in `missing_values`); `code_outside_case_set`; `unknown_unit`; `duplicate_column_name`; `column_without_type`; `numeric_column_without_unit`; `supersedes_not_current` (the named predecessor is not the case's current version); `case_mismatch` (predecessor belongs to another case).
- **Read a dataset version** (the citable read QueryBench performs) — returns case reference, version reference/number, status, publication instant, supersession pointers and reason, `input_status`, and per table: path, SHA-256, row count, column count and the ordered column manifest with type, unit, missing values, allowed values, key columns and description.
- **List dataset versions** — per case, newest first, with status, row totals, predecessor/successor links and `input_status`, so the operator sees what replaced what.
- **Verify a source checksum** — given a folder + relative path (or a version + table), confirm the recorded SHA-256, report whether the file has been replaced/voided and whether the citing version is still current. This is the steward's confirmation when a corrected file is claimed to be the fixed export.
- **Supersede a version** and **withdraw a version** — explicit recovery paths. Supersede: name the replacement version, reason code and note (refused when the replacement is not newer or belongs to another case). Withdraw: for a version that must never be cited (`PUBLISHED_IN_ERROR`, `WRONG_FOLDER`, `CHECKSUM_MISMATCH`, `UNREADABLE_FILE`) with no replacement; the version stays readable and its tables are no longer offered as current.
- **Withdraw a delivery folder** — close a folder registered against the wrong case or client before any version was published; files stay readable. Refusal: `published_version_exists` — withdraw the versions first.
- **List version events** — audit read filtered by case, folder, version, event type and instant range.
- Omit: bulk CRUD matrices, per-column single getters, delete, and any endpoint that serves file bytes.

5. **State & Rules** — each stated once.

- **Opening state (fixed).** At 2026-07-20T14:00:00Z nothing is registered: zero case references, folders, files, inventories and versions. The Halverson export has physically arrived ("this morning") but is absent from DataShelf until the steward registers it; no fixture may imply a pre-registered folder or a pre-published version 1.
- **Time.** `received_at` is an ISO 8601 instant with offset and must be ≤ the desk's current time; it is the export's arrival, not the registration moment. Registration and publication instants are stamped by the desk. Future due instants (the 2026-07-24 17:00 local deliverable) are legitimate future attributes carried on the CaseReference mirror, never something DataShelf processes early.
- **Checksum authority.** SHA-256, lowercase hex, 64 characters, computed over the file's bytes. A version's citable hash is the registered file hash, not an object-store `ETag`; the steward who copies a quoted MD5 ETag must recompute SHA-256 (documented S3 behaviour: `ETag` is the MD5 of a single-part object and is returned quoted).
- **Inventory is mutable, versions are not.** Tables/columns/row counts may be corrected up to publication. Publication freezes the snapshot; afterwards the only changes are new versions, supersession, or withdrawal. A published version's table, column, unit, blank and row-count facts never mutate.
- **Version chain.** Version numbers are 1, 2, 3… per case, allocated at publication and never reused. Exactly one version per case is `published` at a time; publishing a successor with `supersedes` moves the predecessor to `superseded` with a reason code and a note, and both remain readable. Supersession is refused if the named predecessor is not the case's current version. A `withdrawn` version is never a supersession target.
- **Corrected-input path (the Superior-as-DUL scenario).** The client reports mis-coded shipments → the steward registers the replacement `shipments.csv` (new SHA-256, new `received_at`, reason `CLIENT_CORRECTION`) → the current version reads `input_status = stale_input` and the analyst is told to rerun against a new version → the steward republishes the inventory (row counts, observed blanks, allowed values re-checked) as version 2 superseding version 1 with the reason stated → QueryBench pins version 2, ReportDesk names it, and version 1 stays readable but not current. DataShelf never edits version 1's figures to match the correction.
- **Documented blanks are first-class.** A blank `reason_code` cell is not an error: the column's `missing_values` includes `""`, and the version documents the observed blank count so the analyst can report the blank slice. Publishing a column whose `missing_values` is empty while blanks are observed is refused as `undeclared_observed_value`; the steward fixes the documentation, not the data. Blank rows are never dropped or imputed here.
- **Code-set conformance is a mechanical check, not an interpretation.** The expected reason codes and terminals live on the CaseReference mirror (the brief's facts). Publication refuses a declared allowed value outside that set and an observed value outside the declared set. A value that is inside the brief's set but was miscoded in the data (DUL for SUP) passes — DataShelf cannot and must not adjudicate it; that is the client's correction arriving as a new file. *(Simulator choice, consistent with the ecosystem's "caught at registration rather than at delivery" statement.)*
- **Stray and missing files.** Registration never rejects a stray file: it is registered with role `unexpected` and excluded from tables. Publication refuses only where the case reference names a table with no inventory entry (`expected_table_missing`). The steward's recovery paths are to inventory the file, mark it `unexpected`, or void it with a reason — none of which erases the record.
- **Correction coverage for mistaken identity, reference and time.** Wrong case reference on a folder: correctable while no version exists; afterwards withdraw the versions, correct, and republish (the old versions keep their wrong-case provenance and stay readable). Wrong `received_at`: correctable before the file is cited. Wrong checksum after citation: void/replace the file and publish a corrected version — never a silent edit. Wrong table or column documentation: a new version. Unsent inventory drafts: discardable and invisible downstream. Caller-supplied facts may not contradict known predecessor events: a version cannot claim to supersede a version from another case, and a file cannot claim a hash already held by a live registered file.
- **Downstream visibility.** Only `published` and `superseded` versions are readable by QueryBench; `withdrawn` versions remain readable for audit and are excluded from "current". `input_status = stale_input` is a warning to the analyst, not a revocation: version 1 stays queryable so an earlier result set can still be explained.
- **Ownership boundary.** DataShelf mirrors the case reference and does not create, renumber or reissue it; it does not decide which tables matter analytically, does not convert minutes to hours, and does not state that a dataset is fit for delivery.
- Unresolved for Draft: exact reference formats (case/version/folder/file), list pagination defaults, whether `unexpected` files block publication in Draft's final rule set, and the precise column inventory of `stops.csv` (the brief only says "stop events").

6. **Reference Data** — static lookups DataShelf owns, seeded at opening; they are catalogs, not fixtures.

- **Column data types** (adapted from Frictionless Table Schema v1 `type`): `string`, `integer`, `number`, `boolean`, `date` (`YYYY-MM-DD`), `datetime` (ISO 8601), `year`, `any`. Needed by the inventory and by QueryBench's query authoring. Representative use: `terminal_code` string, `dwell_minutes` integer, `weight_lb` number, `distance_mi` number, `shipment_date` date.
- **Unit codes** (local catalog; `unit` is a DataShelf extension of the Frictionless field descriptor, whose custom properties are permitted): `min` (source dwell), `h`, `lb` (weight), `kg`, `mi` (distance), `km`, `count` (dimensionless counts), `USD`. Required for numeric columns. Conversion is **not** performed here — `dwell_minutes` stays `min` in the manifest so CalcDesk can convert to `h` with the unit attached.
- **Missing-value convention**: default `missing_values = [""]` (the empty field), matching the Frictionless default and the client's blank reason-code rows; literals such as `NA` or `NULL` are only treated as blank when declared for that column.
- **File roles**: `table_source`, `reference_master`, `readme`, `schema`, `unexpected`.
- **File statuses**: `registered`, `replaced`, `voided`. **Folder statuses**: `registered`, `withdrawn`.
- **Version statuses**: `published`, `superseded`, `withdrawn`; computed `input_status`: `current`, `stale_input`.
- **Supersession reason codes**: `CLIENT_CORRECTION`, `STEWARD_CORRECTION`, `SCHEMA_CORRECTION`, `WRONG_FILE_SUPPLIED`, `SCOPE_CHANGE`.
- **Withdrawal reason codes**: `PUBLISHED_IN_ERROR`, `WRONG_FOLDER`, `CHECKSUM_MISMATCH`, `UNREADABLE_FILE`.
- **Halverson brief code set (mirrored on the CaseReference, prerequisite for conformance checks)**: terminals `DUL` (Duluth), `SUP` (Superior), `CLQ` (Cloquet); exception reason codes `WX` weather, `DRV` driver, `DOCK` dock, `MECH` mechanical, `CUST` customer hold, plus the blank. Expected tables: `shipments`, `stops`, `terminals`. These are client facts the steward records, not a DataShelf-owned closed catalog.
- **Representative inventory the steward will find (illustrative; Draft fixes the fixture from the files it invents)**: `shipments.csv` → `shipments` (`shipment_id` string, `terminal_code` string with `allowed_values [DUL,SUP,CLQ]`, `reason_code` string with `allowed_values [WX,DRV,DOCK,MECH,CUST]` and `missing_values [""]`, `dwell_minutes` integer `min`, `weight_lb` number `lb`, `distance_mi` number `mi`); `stops.csv` → `stops` (stop events, e.g. `stop_id`, `shipment_id`, `stop_sequence`, `arrived_at`, `departed_at`); `terminals.csv` → `terminals` (`terminal_code`, `terminal_name`, `city`, `state`, `time_zone` = `America/Chicago`). The terminals master is the local-time-zone reference QueryBench needs; DataShelf records it, it does not validate it against the brief.

7. **Response Examples** — verified shapes below are **source-specification shapes that inform field semantics**, not DataShelf's own responses. No public API exists for DataShelf; its record, list, pagination and error JSON is unverified and left to Draft.

**A. Frictionless Data Package / Table Schema v1 (documented — the model for a table's documented schema, hash and blank handling).** Note `hash` is `"<algorithm>:<hash>"`, `bytes` is an integer, `missingValues` defaults to `[""]`, and `constraints.enum` is a list:

```json
{
  "profile": "tabular-data-package",
  "name": "halverson-q2-2026",
  "resources": [{
    "name": "shipments",
    "path": "shipments.csv",
    "profile": "tabular-data-resource",
    "format": "csv",
    "mediatype": "text/csv",
    "bytes": 184223,
    "hash": "sha256:6f1c…9ab4",
    "schema": {
      "fields": [
        {"name": "shipment_id",  "type": "string",  "constraints": {"required": true}},
        {"name": "terminal_code","type": "string",  "constraints": {"enum": ["DUL","SUP","CLQ"]}},
        {"name": "reason_code",  "type": "string",  "constraints": {"enum": ["WX","DRV","DOCK","MECH","CUST"]}},
        {"name": "dwell_minutes","type": "integer"},
        {"name": "weight_lb",    "type": "number"},
        {"name": "distance_mi",  "type": "number"}
      ],
      "missingValues": [""],
      "primaryKey": ["shipment_id"]
    }
  }]
}
```
DataShelf's adaptation: `unit` and `observed_blank_count` are added per column (Frictionless allows extra field properties), and the blank reason code is documented through `missingValues` rather than being listed as an enum member.

**B. AWS S3 `ListObjectsV2` (documented — the model for folder inventory and listing pagination).** `ETag` is quoted and, for single-part objects, an MD5 — not SHA-256; `MaxKeys` defaults to 1000; truncation uses `IsTruncated`/`NextContinuationToken`; subfolders appear as `CommonPrefixes`:

```json
{
  "Name": "bellwether-intake",
  "Prefix": "halverson_q2_2026/",
  "Delimiter": "/",
  "MaxKeys": 1000,
  "IsTruncated": false,
  "Contents": [
    {"Key": "halverson_q2_2026/shipments.csv", "LastModified": "2026-07-20T13:12:04.000Z",
     "ETag": "\"9b2cf535f27731c974343645a3985328\"", "Size": 184223, "StorageClass": "STANDARD"}
  ],
  "CommonPrefixes": [{"Prefix": "halverson_q2_2026/archive/"}]
}
```
DataShelf's adaptation: `LastModified` informs but does not replace the steward's `received_at`; the ETag is discarded in favour of a computed SHA-256.

**C. DataCite Metadata Schema 4.5 `relatedIdentifiers` (documented — the model for version replacement links).** Relation types include `IsNewVersionOf`, `IsPreviousVersionOf`, `Obsoletes`, `IsObsoletedBy`:

```json
{"relatedIdentifiers": [
  {"relatedIdentifier": "10.0000/example.v1", "relatedIdentifierType": "DOI",
   "relationType": "IsPreviousVersionOf"}]}
```
DataShelf's adaptation: supersession is expressed as `supersedes_version_reference` / `superseded_by_version_reference` plus a closed reason code, and a superseded version is still readable (DataCite's `Obsoletes` is the closer analogue for the citation effect).

**Unverified / for Draft.** DataShelf's own `dataset_version` read, list, pagination (`limit`/`offset`), and error envelopes (coded refusals such as `file_checksum_mismatch`, `expected_table_missing`, `undeclared_observed_value`, `file_cited_by_published_version`) have no public specification; Draft fixes their shape. Likewise the exact case/version/file reference formats, whether `unexpected` files block publication, and the fixture column list for `stops.csv` remain open.

**No contract conflict found.** The supplied case reference, opening instant (2026-07-20T14:00:00Z), analysis window, terminal and reason-code sets, units (source minutes / reported hours, pounds, miles), USD-only amounts and the 2026-07-24 17:00 local deliverable are preserved unchanged and are referenced here once rather than redesigned.