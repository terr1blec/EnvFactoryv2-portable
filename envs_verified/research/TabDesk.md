## 1. Direction

**TabDesk** — the analyst's tabulation desk that closes the gap between the field coordinator's frozen response-set versions and the workbook/deck builders: it joins a cited response-set version to a cited site reference-table version on the shared site code, reports unmatched sites instead of dropping them, and saves numbered, checksummed grouped counts/percentages and rating means with a per-question base count.

## 2. Overview

Tilden Survey (Corvallis, Oregon) study case **CVT-2026-07**, Summer 2026 Rider Survey for Crescent Valley Transit. One signed-in analyst works **one connected workflow twice**: (a) pin response-set version 2 (issued 2026-07-18; 412 usable, 6 withdrawn, fieldwork 2026-07-06 → 2026-07-17) to reference-table version 3 (published 2026-07-15; site codes S01–S12 → zone codes Z1/Z2/Z3), and (b) produce grouped tabulations — counts and percentages by zone code and by question code (Q1–Q8 of form version 4), rating means on the 1–5 scale — each saved as an immutable, SHA-256-checksummed result-set version with its own base count, so SheetDesk can bind "Zone Summary", "Q3 Frequency" and "Q5 Ratings" cells to a named result-set version, and a later response-set version forces new result-set versions rather than silent edits.

**Source basis.** TabDesk is a *simulator-local* tabulation desk: no vendor product is named, and no vendor API for survey cross-tabulation exists that this contract matches. Semantics are therefore grounded in the documented behaviour of four authoritative sources, cited below and used only as behaviour analogues, never as TabDesk's own endpoints:

- **Google BigQuery REST API v2** (`jobs.query`, `jobs.getQueryResults`) for the shape of an executed query with pinned results, paged rows, `jobComplete`/`pageToken` polling and a string-typed row/`totalRows` encoding.
- **IBM SPSS Statistics, FREQUENCIES / CROSSTABS** for the survey-tabulation distinction between *percent* and *valid percent*, i.e. that a percentage is computed on the cases that actually answered the question and that means use the valid (non-missing) case base.
- **PostgreSQL 16 documentation, "Joined Tables"** (SQL standard LEFT OUTER JOIN) for the rule that unmatched left-hand rows survive with no right-hand attributes and are never silently discarded.
- **dbt Core 1.x generic test `relationships`** for the practice of asserting referential integrity of a child key against a parent table and surfacing the offending rows rather than repairing them.
- **FIPS 180-4** for SHA-256 as the result digest.

**Scope and exclusions.** TabDesk mirrors upstream versions read-only, computes and stores results, and never edits a response, never owns or re-maps a site code, never writes workbook cells or slide content, and never delivers to the client. It holds no currency amounts: all figures are counts, percentages and 1–5 rating means.

## 3. Entities

### 3.1 `ResponseSetVersionMirror` (pinned upstream response-set version — mutable peer evidence, frozen locally)
The analyst's read-only copy of one FieldDesk response-set version. It is the only source of response IDs, site codes and Q1–Q8 answers.
- `set_version` (integer, e.g. 2), `study_case` (`CVT-2026-07`), `brief_version` (2), `form_version` (4), `window_start` (2026-07-06), `window_end` (2026-07-17), `issued_at`.
- `counts`: `usable` (412 at v2), `withdrawn` (6 at v2), `excluded` (not fixed by the brief — see §5.9), `total`; invariant `usable + withdrawn + excluded = total`.
- `usable_responses[]`: one entry per usable response — `response_id` (e.g. `R-2214`, `R-2308`), `site_code` (S01–S12), `captured_at` (local America/Los_Angeles), and `answers` keyed by question code Q1–Q8 with the answer value as recorded under form version 4 (option code for categorical questions; integer 1–5 for rating questions; **missing/blank when the respondent did not answer** — a blank is not a zero and not a code).
- `withdrawn_response_ids[]` (6 IDs at v2), `excluded_response_ids[]`.
- `status` (`current` | `superseded`), `superseded_by_set_version`, `content_digest`.
Relationships: 1 response-set version → N usable responses; each response belongs to exactly one site code.

### 3.2 `ReferenceTableVersionMirror` (pinned upstream reference-table version)
The analyst's read-only copy of one SiteIndex reference-table version: the site-code → zone-code mapping plus site attributes.
- `reference_table_version` (integer, 3), `published_at` (2026-07-15), `status`, `superseded_by_reference_table_version`.
- `columns[]` — documented column names, types and meanings for discovery: `site_code` (the **only** join key), `zone_code` (`Z1`/`Z2`/`Z3`), `site_type`, `boarding_band`. Column discovery is a first-class need: the analyst must be able to read the column list and choose the grouping column before filtering.
- `rows[]` — one per site code in scope (S01–S12 at v3), each with the four attributes above.
Relationships: 1 version → 12 site rows at v3; the zone code is the only grouping label used downstream.

### 3.3 `Tabulation` (stable analytical question) and `ResultSetVersion` (immutable execution)
A `Tabulation` is the durable, citeable question inside the case (e.g. "Q5 mean rating by zone code", "Q3 answer frequency"). Each execution against a pinned pair of versions appends a new `ResultSetVersion` to the same tabulation reference rather than creating a new question — the analogue of BigQuery's stable job identity per re-issued query and of QueryBench's query/query-version split.
- `tabulation_reference` (stable), `tabulation_kind` ∈ {`zone_grouped`, `question_frequency`, `rating_summary`} (local catalog, Draft to finalise), `question_code` (Q1–Q8), `group_dimension` (`zone_code` for zone tabulations), `current_version_number`, `latest_version_number`.
- `ResultSetVersion` fields: `version_number`, `study_case`, `response_set_version`, `reference_table_version` (**both pins always named**), `form_version`, `spec` (group dimension, question code, filters, ordering, percentage direction, rounding), `status` (`current` | `superseded` | `voided`), `superseded_by_version_number`, `void_reason`, `executed_at` (local + UTC), `row_count`, `grouping_labels[]`, `base_counts` (per group and per question), `unmatched` (see §5.4), `columns[]` with types/units, `rows[]`, `checksum_algorithm` (`SHA-256`), `checksum_value`.
- Row shape (local; consequential fields only): `group_label` (zone code for zone tables, question/option code for frequencies), `answer_code`, `answer_label`, `count`, `base`, `percent` (percent of `base`), and for rating summaries `mean` (unrounded internally, reported to the agreed precision), `min`, `max`, `answer_distribution` (count per 1–5 value with its own base).
- `ResultSetEvent` (append-only audit): `event_type` (mirror recorded, tabulation run, version superseded, checksum verified, voided), `occurred_at`, `tabulation_reference`, `version_number`, pins, `detail`.

### 3.4 Cross-cutting fields
Every stored result names its `response_set_version` **and** `reference_table_version`; downstream SheetDesk/StudyDesk citations are `(tabulation_reference, version_number, checksum_value, group_label, base)`. Local audit/routing metadata (event chain, mirror timestamps) stays out of any peer-facing payload.

## 4. Tools

No verified vendor endpoint exists for this member; the following are the **required workflow capabilities**, with established information requirements and refusals. Local names, argument names and envelopes are Draft's to choose (QueryBench's `record_dataset_version` / `run_grouped_aggregation` / `rerun_query` / `verify_result_checksum` / `void_query_version` pattern is the closest in-catalogue precedent and worth mirroring for operator familiarity).

1. **Record a pinned response-set version** — inputs: study case, `set_version`, brief version, form version, window, counts (usable/withdrawn/excluded/total), the usable enumeration with answers, withdrawn/excluded IDs, content digest. Effect: creates the mirror other tools pin to. Refusals: counts do not reconcile; enumeration length ≠ declared usable count; window outside the brief's fieldwork window; unknown question code; rating value outside 1–5; re-recording an already-recorded `set_version` with different content.
2. **Read/list response-set versions** — list by case and status; read one version with counts, pins, window, status, and a paged read of the usable enumeration (the analogue of BigQuery's `pageToken`/`totalRows` paging and QueryBench's `read_query_rows`). Needed to discover that a newer version exists and that the current one is superseded.
3. **Record a pinned reference-table version** — inputs: version number, published_at, documented `columns[]`, `rows[]` (site code, zone code, site type, boarding band). Refusals: missing `site_code` or `zone_code`, zone code outside `Z1`–`Z3`, duplicate site code within one version.
4. **Read/discover a reference-table version** — column documentation plus rows, plus a filter/selection of the sites in scope (the "discover the columns, filter to active sites, then pin" step). Needed before any join: it establishes the join key and the grouping vocabulary.
5. **Run a zone-grouped tabulation** — inputs: tabulation reference (or new), study case, `response_set_version`, `reference_table_version`, `question_code`, group dimension `zone_code`, optional row filters (site codes, capture-date range), ordering, percentage precision. Effect: left-joins usable responses to the pinned reference rows on `site_code`, groups by zone code, and stores per-zone and per-answer counts, `base`, `percent`, plus the unmatched report. Refusals: pinned versions not recorded; response-set version superseded and not explicitly re-pinned; group dimension not in the pinned reference columns; base = 0 for a requested percentage (report "no answers", never 0.0%).
6. **Run a question frequency** — inputs as above with `question_code` (Q3) and no zone grouping (or optionally by zone). Effect: counts and percentages per answer option over the question's valid base; unselected/missing answers are reported as a missing count, not folded into an option.
7. **Run a rating summary** — inputs: `question_code` (Q5), group dimension `zone_code`, 1–5 scale. Effect: per zone and overall — `base` (valid answers only), `mean`, min/max, and the 1–5 distribution with counts. Refusals: a non-rating question code; any answer outside the 1–5 scale.
8. **Save / supersede / rerun** — each execution saves a numbered `ResultSetVersion` with its checksum; a rerun after a new response-set version pins the new set version, appends the next version number to the same tabulation reference, and supersedes the prior version with a stated reason. Refusal: attempting to edit a stored version in place.
9. **Get / list / page result rows** — read one exact version (spec, pins, columns with units, rows, bases, unmatched, checksum, standing) and page its rows so SheetDesk can copy exact figures and a reviewer can confirm the numbers behind a cited checksum.
10. **Verify checksum** — recompute SHA-256 over the canonical rendering of the stored result and compare with the recorded value; a mismatch is reported, not repaired.
11. **Void a result-set version** — retire a version recorded against the wrong response-set version, wrong reference-table version, wrong question or a mistaken filter, keeping rows and checksum readable; a voided version is not citeable and the tabulation must be re-run to restore a current version.
12. **Reference/catalog read** — zone codes, tabulation kinds, question codes and their types, percentage/mean precision, checksum rendering rules, status and void-reason codes, paging limits.

## 5. State & Rules

1. **Pin-before-compute.** No tabulation runs without both pins recorded; every stored result names `response_set_version` and `reference_table_version`. A result is never re-pointed at a different pair of versions — a changed input produces a new version (§5.7).
2. **Join key and join semantics.** `site_code` is the only join key and match is exact string equality; no fuzzy matching, no zone inference from a site name, no re-mapping of an unmatched site to another zone. Unmatched left rows are **retained and reported**, never dropped (PostgreSQL `LEFT OUTER JOIN` semantics; dbt `relationships`-style referential-integrity finding).
3. **Base counts.** Every percentage row carries its own `base` = the number of usable, matched responses **in that group** that gave a non-missing answer to that question; the result also carries the question-level base. Percentages are computed on that base, not on the group's total responses and not on the whole usable set (SPSS FREQUENCIES "valid percent" convention). A base of 0 yields "no answers", never a 0% or a divide-by-zero.
4. **Unmatched reporting.** The result records `unmatched_response_count`, the distinct unmatched `site_code` values and the affected `response_id`s, plus their effect (they are excluded from zone groups and stated separately). Unmatched is a reported finding, not a silent exclusion and not an error that blocks the run.
5. **Rating means.** Q5 means are unweighted arithmetic means over the valid answers in the group, computed at full precision and reported to the fixed display precision; the distribution counts always sum to the reported base. Mean and base travel together — a 3.4 mean over 118 answers is never quoted without 118.
6. **Withdrawn and excluded responses.** Only responses enumerated as usable by the pinned response-set version enter any count. Withdrawn/excluded IDs are never resurrected from an earlier version; TabDesk cannot withdraw, correct or exclude a response (FieldDesk owns that, on the respondent's instruction).
7. **Supersession and revision path.** A new response-set version (e.g. v3 after a correction and a withdrawal) supersedes the prior one; every affected tabulation must be re-run and gets a new version with a stated reason, and the prior version is marked `superseded` and stays readable. A rerun is only "current" for the pins it names; a result pinned to a superseded response-set version must not be presented as current (SheetDesk/SlideDesk/StudyDesk then need new workbook/deck/deliverable versions).
8. **Checksum.** `checksum_value` is SHA-256 (FIPS 180-4) over a canonical rendering of the stored result — ordered columns, ordered rows with group/option labels, counts, bases, percents/means at stored precision, both pins, question code, spec and rounding rule. Verification recomputes and compares; alteration of any stored value must break the comparison. The canonical rendering is a **simulator-local adaptation** (Draft to fix it) — no vendor defines it here.
9. **Brief-silent facts left open, not invented.** The brief fixes `usable = 412` and `withdrawn = 6` at response-set version 2 and the 6 withdrawn IDs, but does **not** fix the excluded count or the total; whatever Draft chooses must satisfy `412 + 6 + excluded = total` and must be enumerated consistently (0 excluded / 418 total is the least invented choice, but it is a scenario choice, not a sourced fact). Likewise the Q1–Q8 wording, option codes and which questions are categorical vs 1–5 ratings beyond Q3 (frequency) and Q5 (ratings) are not in the shared facts: TabDesk must accept the question codes and types actually present in the mirrored response set rather than hard-coding eight questions.
10. **Infeasible example arithmetic (flagged for Draft; do not weaken the rules to fit it).** The guidance's revised-response narrative cannot be produced by the stated edits with realistic zone bases:
    - Correcting one Q5 answer from 2 to 4 shifts an unrounded mean by exactly `2 / base`. To move Z2's mean by +0.3 (3.1 → 3.4) the base would have to be ≈6.7 responses, not a zone of a 412-response study. With a base near 150 the shift is ≈0.013 and would round to 3.1 at one decimal. So either the illustrative magnitudes are indicative only, or the correction case must use a much smaller base.
    - Withdrawing one usable response (R-2308 at S09) removes exactly one unit from Z3's Q5 base: 120 → 119, not 118. A 120 → 118 drop requires two Z3 responses leaving the base (a second withdrawal, or R-2308 already being outside the Q5 base because it did not answer Q5).
    Draft should keep the rules above (single-answer correction, one withdrawal) and let the opening fixtures and the computed result determine the actual figures, or adjust the fixture so the published figures are the ones the arithmetic yields.
11. **Opening state (shared facts, fixed).** `current_time = 2026-07-20T16:00:00Z` (Monday 09:00 America/Los_Angeles). Response-set version 2 (2026-07-18, 412/6) and reference-table version 3 (2026-07-15) already exist upstream; brief version 2 was issued 2026-07-02. TabDesk holds **no result sets** at open — nothing has been tabulated or delivered. Whether the two upstream versions arrive as pre-recorded mirrors or are recorded by the operator through tool 1/3 is Draft's choice; their identity and values are not.
12. **No response authoring, no reference authoring, no deliverable authoring.** TabDesk never writes a response value, never assigns a zone, never writes a workbook cell, slide or client-facing statement; it hands out version references, checksums, group labels and bases only.

## 6. Reference Data

**Static lookup codes (closed, local):**
- Zone codes (grouping labels only): `Z1` North, `Z2` Central, `Z3` South. No other grouping label is permitted downstream.
- Tabulation kinds: `zone_grouped`, `question_frequency`, `rating_summary`.
- Question codes `Q1`–`Q8` with per-question type taken from form version 4 — rating questions use the integer 1–5 scale (Q5 is the ratings question per the shared facts; Q3 supplies the frequency table). TabDesk needs the type to know whether to count options or average a scale; the type is read from the mirrored response set, not asserted by TabDesk.
- Percentage/mean display precision (one decimal place is consistent with the brief's "3.4" and "3.1" figures — a scenario choice for Draft), result statuses (`current`/`superseded`/`voided`), void reason codes, checksum algorithm `SHA-256`, page-size limit.

**Peer-owned records that arrive by recording a published version (not static codes):**
- Site codes `S01`–`S12` with `site_type` and `boarding_band`, arriving only inside reference-table version 3 (§3.2). Representative shape, not a complete fixture: `S04` → `Z2`, `S09` → `Z3` (the two sites named in the revision narrative); the remaining mappings are SiteIndex's to publish and must be recorded, not guessed. This is deliberately not a closed eligibility catalogue: a later reference-table version may add or re-zone a site, and that arrives as a new version, forcing a new result-set version.
- Response IDs, site codes and Q1–Q8 answers arrive only inside a response-set version (§3.1). Seeded IDs such as `R-2214` (site S04) and `R-2308` (site S09) are the two records the revision narrative names; they must exist inside response-set version 2 for the later correction/withdrawal path to be reachable.
- No currency, no weighting scheme and no population benchmark exists in this environment, so no currency or weighted-percentage reference data is needed.

## 7. Response Examples

**Limitation:** no public specification exists for Tilden Survey's tabulation API; TabDesk is simulator-local. Local result-set, list, paging and error JSON is therefore Draft's to design, with the consequential business fields fixed by §3.3 and §5 (both pins, `base`, `count`, `percent`/`mean`, `unmatched`, `checksum_algorithm`, `checksum_value`, `status`). No example below should be read as TabDesk's envelope.

The only *verified* shapes available are the analogues used for semantics:

**BigQuery REST API v2, `jobs.query` / `jobs.getQueryResults` — `QueryResponse` (Google BigQuery REST API reference).** Shape only; all values are strings, including `totalRows`, and rows are positional `f[].v` arrays:

```json
{
  "kind": "bigquery#queryResponse",
  "schema": {
    "fields": [
      {"name": "zone_code", "type": "STRING", "mode": "NULLABLE"},
      {"name": "answer_count", "type": "INTEGER", "mode": "NULLABLE"}
    ]
  },
  "jobReference": {"projectId": "p", "jobId": "job_...", "location": "US"},
  "jobComplete": true,
  "totalRows": "3",
  "pageToken": "<opaque, present when more pages remain>",
  "rows": [
    {"f": [{"v": "Z1"}, {"v": "144"}]},
    {"f": [{"v": "Z2"}, {"v": "150"}]},
    {"f": [{"v": "Z3"}, {"v": "118"}]}
  ],
  "cacheHit": false,
  "totalBytesProcessed": "0"
}
```
Documented behaviours worth carrying into TabDesk's readback: results are retrieved by a stable job identity; `jobComplete: false` plus `pageToken` means the caller must poll rather than assume an empty result; page size is capped (default ~10 MB per page); and a failed query returns `errors[]` with `reason`, `location`, `message` instead of rows. (Note the well-known `jobs.query` default `useLegacySql = true` — the kind of documented default a simulator must not silently inherit.)

**SPSS FREQUENCIES / CROSSTABS (IBM SPSS Statistics documentation).** Percent vs **valid percent**, and means computed over valid cases: this is the source of the rule that a percentage and a mean carry the count of respondents who actually answered, and that missing answers reduce the base rather than the count of cases in the group.

**PostgreSQL 16 "Joined Tables" (SQL standard LEFT OUTER JOIN).** Unmatched left-hand rows are returned with null right-hand columns; an inner join would drop them. TabDesk therefore reports unmatched sites with their response IDs instead of losing them.

**dbt Core 1.x generic test `relationships`.** The referential-integrity check pattern: rows in the child whose key has no parent row are the finding, surfaced to the operator, never auto-corrected — the analogue of the unmatched-site report.

**FIPS 180-4 (SHA-256).** The digest algorithm; the canonical rendering of a result before hashing is a simulator-local adaptation with no vendor precedent, to be fixed by Draft and documented in reference data.