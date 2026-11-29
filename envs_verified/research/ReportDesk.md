1. **Direction**
ReportDesk — the delivery lead's numbered-deliverable desk for Bellwether Data Workshop's Halverson Freight Q2 2026 crossdock-dwell engagement. It fills the gap at the end of the DataWorkshop chain: BriefDesk owns the brief, DataShelf the dataset versions, QueryBench the result versions, CalcDesk the labeled figures and Workbench the program run, but nothing yet assembles those citations into one immutable client-facing deliverable version, records its delivery to a named client contact, mirrors the client's acceptance, and supersedes an earlier version with a stated reason when a rerun changes the figures.

2. **Overview**
One signed-in operator — the delivery lead — works one case at a time, keyed by the brief's `case_reference`. She mirrors the upstream facts she will cite (the BriefDesk case with its client, window, terminals, reporting units, deliverable formats and due instant; the DataShelf dataset version; the QueryBench query versions with their checksums; the CalcDesk calculations; the Workbench run with its real exit status, stdout, stderr and generated files), assembles a numbered, immutable **deliverable version** carrying one XLSX workbook and one PDF, records delivery of that exact version to a named client contact, and mirrors the client's acceptance or revision request that BriefDesk records. When a corrected input arrives she assembles a **superseding** version citing the new dataset version, the rerun query versions and the successful rerun, and marks the earlier version superseded with a stated reason; the earlier version stays readable but stops being current.

Scope and exclusions: ReportDesk never reissues the case, dataset, query, calculation or run reference; it never queries data, computes figures, runs the program, or decides acceptance (BriefDesk owns acceptance, and this desk mirrors it). It does not hold source files or dataset rows, and it never edits a delivered file in place — a change is a new numbered version.

Source basis and API limitation: no public vendor API exists for "an analytics shop's deliverable desk", so this is an internal desk simulator built on the ecosystem brief. Two documented real-world contracts ground the semantics it must honour, and they are cited as grounding only — not as one blended provider API:
- **GitHub Actions REST API** (GitHub Docs, "REST API endpoints for workflow runs" and "…for artifacts", current 2022-11-28 REST version): a run has a closed `status` enum (`queued`, `in_progress`, `completed`, `waiting`, `requested`, `pending`), a `conclusion` (`success`, `failure`, `neutral`, `cancelled`, `skipped`, `timed_out`, `action_required`, or `null` while unfinished), a `run_attempt`, and artifacts carrying `name`, `size_in_bytes`, `expired`, `created_at`, `expires_at` and a `digest` of the form `sha256:<hex>`. Notably GitHub exposes **no numeric process exit code** — so an integer `exit_status` is a Workbench-supplied local fact, and ReportDesk must not present it as a GitHub field.
- **Amazon S3 API** (AWS S3 API Reference: `PutObject`, `HeadObject`, `ListObjectVersions`): versioned objects expose `VersionId`, and list results flag exactly one `IsLatest` while older versions stay retrievable; `ChecksumSHA256` is **base64 of the SHA-256 digest**, not lowercase hex; `ListObjectVersions` pages with `IsTruncated`/`NextKeyMarker`. This is the closest documented analogue of "numbered immutable deliverable version with one current version and readable predecessors", and it is also where the checksum-encoding trap lives.
- Media types and timestamps: `application/pdf` (RFC 8118 / IANA), `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` (ECMA-376 / ISO 29500 registration), and RFC 3339 date-time with offset for every instant.

3. **Entities**
All records are local to ReportDesk; the shared keys below are mirrored verbatim and never re-issued. Opening state at 2026-07-20T14:00:00Z (09:00 America/Chicago): no case mirror, no citations, no runs, no deliverable versions, no deliveries — every record arrives through an operator write.

- **CaseMirror** (engagement facts the desk checks against; sourced from BriefDesk `get_engagement_case`): `case_reference` (shared key), `client_reference`, `client_name`, `engagement_title`, `case_status`, `analysis_window_start`/`analysis_window_end` (dates, 2026-04-01/2026-06-30), `terminal_scope` (DUL, SUP, CLQ), `reason_code_scope` (WX, DRV, DOCK, MECH, CUST plus documented blank), `dwell_capture_unit` (`minute`), `dwell_reporting_unit` (`hour`), `weight_unit` (`pound`), `distance_unit` (`mile`), `deliverable_formats` (closed set: `xlsx`, `pdf`), `deliverable_due_at` (2026-07-24T17:00 America/Chicago = 2026-07-24T22:00Z), `contacts[]`, `recorded_at`, `refreshed_at`. Re-recording the same `case_reference` refreshes the mirror; it is the only route by which an amended brief (new brief version) reaches this desk.
- **ClientContactMirror** (inside CaseMirror): `contact_reference`, `role_code`, `name`, `email`, `status` (`active`/`superseded`), `superseded_by`. A delivery may only name an `active` contact of the mirrored client.
- **DatasetVersionMirror** (from DataShelf `get_dataset_version`): `dataset_version_reference` (shared key), `version_number`, `status` (`published`, `superseded`, `withdrawn`, `stale_input`), `supersedes_version_reference`, `superseded_by_version_reference`, `supersession_reason_code`, `published_at`, `manifest_digest`, `table_count`, `total_row_count`, `table_row_counts[]` (shipments/stops/terminals). Only a version whose status is `published` may be named by a new deliverable version.
- **QueryResultMirror** (from QueryBench `get_query`): `query_reference`, `version_number`, `query_kind` (`filtered_rows`/`grouped_aggregation`), `standing` (`active`, `superseded`, `void`), `dataset_version_reference` (the pin), `columns[]` with units, `row_count`, `group_count`, `grouping_labels[]`, `checksum_algorithm`, `checksum_value`, `completed_at`. A citation is the pair (`query_reference`, `version_number`) plus its checksum; the checksum is what the deliverable quotes beside the figures.
- **CalculationMirror** (from CalcDesk `get_calculation`): `calculation_reference`, `calculation_kind`, `title`, `group_label`, `group_label_blank` (boolean — the blank reason-code slice), `status` (`active`, `superseded`, `void`), `source_unit_code`/`target_unit_code` (`minute`→`hour`), `results[]` each with `result_label`, `value`, `unit_code`, `unit_symbol`, `percentile`, `method_code`, `created_at`.
- **RunReferenceMirror** (from Workbench; local field contract — see limitation below): `run_reference`, `case_reference`, `command`, `working_directory`, `status` (`succeeded`, `failed`), `exit_status` (integer; `0` means success), `started_at`, `completed_at`, `stdout`, `stderr`, `generated_files[]` with `relative_path`, `size_bytes`, `sha256`, `media_type`, `created`/`changed` flag, `recorded_at`, `refreshed_at`. Failed runs are mirrored and kept as evidence; they can never back a deliverable.
- **DeliverableVersion** (the immutable, numbered artifact of this desk): `deliverable_version_reference`, `case_reference`, `version_number` (integer ≥1, gapless per case), `status` (`assembled`, `delivered`, `superseded`, `voided`), `dataset_version_reference` + `dataset_version_number`, `query_result_citations[]`, `calculation_citations[]`, `run_reference`, `files[]`, `deliverable_due_at`, `assembled_at` (UTC + America/Chicago local), `assembled_by`, `readiness_findings[]`, `supersedes_version_number`, `superseded_by_version_number`, `supersession_reason_code`, `supersession_note`, `superseded_at`, `void_reason_code`, `void_note`, `voided_at`.
- **DeliverableFile** (inside DeliverableVersion): `format_code` (`xlsx`/`pdf`), `media_type`, `file_name`, `size_bytes`, `sha256`, `source_run_path` (the generated file it came from), `byte_identical_to_run_output` (boolean). Exactly one `xlsx` and one `pdf` per version, both from the cited run's generated files.
- **DeliveryRecord**: `delivery_reference`, `case_reference`, `deliverable_version_reference`, `recipient_contact_reference`, `method_code`, `delivered_at` (RFC 3339 with offset), `recorded_at`, `note`, `status` (`recorded`/`voided`), `voided_at`, `void_reason`, `void_note`.
- **ClientResponseMirror** (read-only mirror of BriefDesk's `DeliveryAcknowledgement`/`ClientResponse`): `response_reference` (BriefDesk's reference), `case_reference`, `response_type` (`accepted`, `revision_requested`), `deliverable_version_reference`, `stated_by_contact_reference`, `stated_at`, `received_at`, `request_category`, `reason_text`, `affected_area`, `status`, `addressed_by_brief_version`. Acceptance is only meaningful for a version that has a live DeliveryRecord.
- **DeliverableEvent**: append-only audit — case/dataset/query/calculation/run mirrored, version assembled, superseded, voided, delivered, delivery voided, client response mirrored — with `at`, actor, reason code and peer reference.

4. **Tools**
Capabilities the workflow needs; local names, signatures, defaults and envelopes are Draft's to settle. All writes validate against the reference data below and refuse with a coded reason.

*Mirroring the upstream facts (each is a "record/refresh" keyed by the peer's reference; none re-issues it):*
- Mirror the engagement case and its client contacts, plus a refresh path for an amended brief version.
- Mirror one DataShelf dataset version with its status and supersession links.
- Mirror one QueryBench query version with standing, dataset pin, counts, grouping labels and checksum.
- Mirror one CalcDesk calculation with status, unit pair and labeled results.
- Mirror one Workbench run, failed runs included, with command, exit status, stdout, stderr and generated-file manifest; re-recording the same `run_reference` refreshes it.
- Mirror the client's acceptance or revision request from BriefDesk against a named delivered version (never authored here).

*Assembly:*
- Readiness check before assembly: refuses when the cited run is not `succeeded`/`exit_status = 0`; when the run's generated files do not contain exactly one `xlsx` and one `pdf` matching the brief's `deliverable_formats`; when the named dataset version is not `published`; when any cited query version is not `active` or is pinned to a different dataset version than the one named; when any cited calculation is not `active`; when a citation's `case_reference` differs from the deliverable's; or when the version's required citations are incomplete (both the filtered-rows and grouped-aggregation query versions for the core workflow).
- Assemble the next numbered deliverable version: freezes the citations, both files with their SHA-256 and sizes, the due instant and the assembly instant; refuses duplicate format lines, a second workbook or PDF, or a version number already used.
- Assemble a superseding version: the same write plus `supersedes_version_number` and a required `supersession_reason_code` + note; it marks the predecessor `superseded` (not voided) so the predecessor's files, citations and delivery stay readable.
- Void an assembled version that was never delivered (wrong case, assembled against a run later found bad, duplicate) with a coded reason; it keeps its reference and history but can never be delivered.

*Delivery:*
- Record delivery of one exact version to one named active client contact: requires `status` of `assembled`, requires `delivered_at` not earlier than `assembled_at` and not later than the desk's current time, and records late-vs-due as a derived flag rather than refusing.
- Void a delivery recorded against the wrong recipient, wrong method or wrong instant, then re-record; a delivered version's recipient is never edited in place.

*Reads:*
- Read one deliverable version in full (citations, files, supersession and void links, its deliveries).
- Standing read used as the completion check: for a case, the current version, whether it is delivered, the dataset version it names, the query versions and their standing, the run and its exit status, the files, the delivery records and the mirrored client response.
- List versions and deliveries per case for discovery; verify a deliverable file's SHA-256 against the run's recorded digest before quoting it.
- Reference data read for the closed vocabularies.

5. **State & Rules**
- **One current version per case.** Version numbers are gapless and immutable; a delivered version is never edited. Change means a new numbered version that supersedes the previous one with a stated reason, or a void when the version never reached the client.
- **Supersede vs void.** Supersession applies to a version the client has received (dataset correction, revised figures, revised brief). Void applies to a version that should never count (assembled against the wrong case or a bad run, duplicate). A voided version cannot be delivered and cannot be superseded.
- **Assembly gates (sourced from the ecosystem brief, enforced here):** a deliverable version may only be assembled from (a) one published, non-superseded, non-withdrawn dataset version; (b) query versions whose standing is `active` and whose dataset pin equals that dataset version; (c) calculations whose status is `active`; and (d) one run with `status = succeeded` and `exit_status = 0` whose generated files include the workbook and the PDF. The first rerun after a correction may legitimately be a mirrored **failed** run with a non-zero exit status and readable stderr (the renamed-column error); it stays readable as evidence and simply cannot be cited until a run passes.
- **Caller assertions cannot contradict predecessor events.** A caller cannot cite a query version QueryBench reports `superseded`, a dataset version DataShelf reports `superseded`/`withdrawn`/`stale_input`, a calculation CalcDesk reports non-active, a run mirrored as failed, or a contact BriefDesk reports `superseded`. If a mirrored fact is stale, the mirror must be refreshed first; ReportDesk does not "correct" a peer's standing.
- **Temporal rules.** `delivered_at ≥ assembled_at`; neither may be in the future relative to the desk's current instant (2026-07-20T14:00:00Z at opening), so nothing can be delivered at 09:00 on the opening day. Due instant is 2026-07-24T22:00Z; a later delivery is recorded with a derived `delivered_late` flag, not refused. Instants are stored with offset and displayed in America/Chicago.
- **Checksum rules.** Deliverable files carry lowercase hex SHA-256 of the exact bytes, byte-identical to the run's generated file (this is the ecosystem's local rendering; note the source-products divergence in §7 — S3's `ChecksumSHA256` is base64 and GitHub's artifact `digest` is `sha256:<hex>`). A file whose digest does not match the run manifest is refused at assembly.
- **Correction coverage.** Wrong recipient or instant → void the delivery, re-record. Wrong contact identity → the contact mirror is refreshed from BriefDesk, then the delivery re-recorded. Wrong dataset/figures after the client's correction → supersede with a reason naming the client's request (the BriefDesk response reference) and the new dataset version. A delivered version whose figures are known wrong is never "re-sent" as if correct; it is superseded and replaced.
- **Acceptance is not owned here.** The desk mirrors BriefDesk's acceptance/revision-request record; it never records acceptance itself, and an acceptance naming a version with no live delivery is refused as a mismatch.
- **Unresolved / for Draft:** the exact refusal-code catalogue, the status catalog wording (`assembled` vs `issued`), the numbering format of `deliverable_version_reference`, and whether a second delivery of the same version to another contact is a new record (recommended) or refused — all local choices.

6. **Reference Data**
Lookup tables needed by the writes (representative entries, not closed people or histories):
- **Deliverable formats** (drives the file gates): `xlsx` → `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`; `pdf` → `application/pdf`. Sourced from the brief's `deliverables` commitment, with media types from the IANA/ECMA-376 registrations.
- **Delivery methods** (drives `DeliveryRecord.method_code`): `email`, `secure_link`, `portal_upload` (local catalog; the brief names no method, so Draft settles the set).
- **Deliverable version statuses**: `assembled`, `delivered`, `superseded`, `voided`.
- **Supersession reason codes**: `corrected_input` (dataset v2 supersedes v1), `revised_brief`, `revised_figures`, `client_revision_request`. Each requires a free-text note.
- **Void reason codes**: `wrong_case`, `wrong_run`, `duplicate_assembly`, `assembled_in_error`.
- **Run status / exit status** (mirrored vocabulary): `succeeded` with `exit_status = 0`; `failed` with non-zero `exit_status`. Note that GitHub's own vocabulary is `status` + `conclusion` (§2); the integer exit status is a Workbench fact.
- **Peer standing vocabularies consumed**: dataset version `published`/`superseded`/`withdrawn`/`stale_input`; query standing `active`/`superseded`/`void`; calculation `active`/`superseded`/`void`; client response `accepted`/`revision_requested`.
- **Engagement scope values** (read from the case mirror, not re-defined): terminals `DUL`, `SUP`, `CLQ`; reason codes `WX`, `DRV`, `DOCK`, `MECH`, `CUST` plus blank; capture `minute` → reporting `hour`; due 2026-07-24T17:00 America/Chicago.
- No eligibility catalog is invented here: whether a dataset version, query version or run may be cited is decided by the peer's own status field, mirrored — not by a local classification.

7. **Response Examples**
Source shapes are documented, not reproduced from a live call; ReportDesk's own JSON envelopes, list pagination and error bodies are unverified and left to Draft.

*GitHub Actions — run (subset, REST `GET /repos/{owner}/{repo}/actions/runs/{run_id}`):*
```json
{
  "id": 30433642,
  "name": "Build",
  "head_branch": "main",
  "run_number": 562,
  "run_attempt": 1,
  "status": "completed",
  "conclusion": "success",
  "created_at": "2026-07-20T13:02:11Z",
  "run_started_at": "2026-07-20T13:02:19Z",
  "updated_at": "2026-07-20T13:09:44Z",
  "logs_url": "https://api.github.com/repos/o/r/actions/runs/30433642/logs"
}
```
Consequential: `conclusion` is `null` until `status` is `completed`; there is no exit-code field.

*GitHub Actions — artifact (subset, REST `GET /repos/{owner}/{repo}/actions/artifacts`):*
```json
{
  "total_count": 2,
  "artifacts": [
    {
      "id": 11,
      "name": "halverson-dwell-workbook",
      "size_in_bytes": 48213,
      "expired": false,
      "created_at": "2026-07-20T13:09:40Z",
      "expires_at": "2026-10-18T13:09:40Z",
      "digest": "sha256:9f2c…a41d"
    }
  ]
}
```
Consequential: `digest` is prefixed `sha256:` and hex; `expired` artifacts are still listed.

*Amazon S3 — version listing (subset, `ListObjectVersions`):*
```xml
<ListVersionsResult>
  <IsTruncated>false</IsTruncated>
  <Version>
    <Key>halverson/deliverable.pdf</Key>
    <VersionId>3sL4kqtJlcpXroDTDmJ+rmSpXd3dIbrHY+MTRCxf3vjVBH40Nr8X8gdRQBpUMLUo</VersionId>
    <IsLatest>true</IsLatest>
    <Size>118442</Size>
    <ETag>"d41d8cd98f00b204e9800998ecf8427e"</ETag>
  </Version>
</ListVersionsResult>
```
Consequential: exactly one `IsLatest` per key; earlier versions remain listed and retrievable; `ChecksumSHA256` (from `HeadObject`/`PutObject`) is **base64**, and the `ETag` is not a SHA-256 of the object for multipart uploads.

*Local adaptation and gaps to mark:* ReportDesk's deliverable-version, delivery and standing JSON (including how citations, files and supersession links are nested, and its error codes) is unverified — Draft settles it. **Workbench is not yet built** (absent from the catalogue), so the run-mirror field contract in §3 is a local design consistent with the ecosystem brief's "command, exit status, stdout, stderr, generated files"; if Workbench later fixes different field names, ReportDesk's mirror maps them. No vendor API is claimed for any ReportDesk operation.