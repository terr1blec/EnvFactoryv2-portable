## 1. Direction

Build **CorpusSearch**, the research librarian's environment in the DocCorpusMiner ecosystem: it owns request `RQ-2026-0142`, saved query `Q-2026-0142-A`, edition pinning, bounded traversal of operator-carried archive search pages, an independent coverage audit against the current archive revision, and the discovery note whose portable payload routes the citation editor to one exact passage. It fills the gap between a raw archive (CorpusPages) and a verifiable citation (CorpusQuotes): nothing in the ecosystem currently records *how completely* an archive search was traversed, *which* edition/revision was selected, or *why* an expired lookalike was excluded.

## 2. Overview

The operator is a research librarian at the Harborline Municipal Records Office working request `RQ-2026-0142` (requester Dana Ruiz, Housing Stability Office, received 2026-07-20, due 2026-07-24, evaluation date 2026-07-20, type `CITATION`). The librarian pins current edition `TRH-2026.1/r7` for `TRH-HANDBOOK`, records the archive's bounded search pages as they are carried over from CorpusPages, runs an independent coverage audit against the current revision, and then writes a discovery note whose payload names lines 1195-1201 / pages 10-11 for topic `RELOC-EMERG` with coverage `complete` and a comparison note that `TRH-2024.2/r4` holds only the superseded `RELOC-TEMP` lookalike at lines 1189-1195.

**Source status.** CorpusSearch is a fictional civic records function; there is no public vendor API specification for Harborline, CorpusPages or CorpusSearch, so this report marks every field, endpoint and envelope as a simulation contract and grounds the *semantics* in published standards and documented API patterns: calendar-date and UTC timestamp formats (ISO 8601-1:2019; RFC 3339 §5.6), SHA-256 digests over exact UTF-8 text (FIPS PUB 180-4), record authenticity and metadata (ISO 15489-1:2016), provenance linking of an entity to the activity that produced it (W3C PROV-O, 2013), and the bounded-pagination idiom of an explicit truncation flag plus continuation token documented by the Amazon S3 `ListObjectsV2` API reference (`IsTruncated`, `NextContinuationToken`) and by the Elasticsearch search API (`search_after`, `hits.total.relation` of `eq`/`gte`, i.e. a result set is only known complete once traversal terminates). The "edition may have been superseded even though the words look right" rule mirrors legal-citator practice (Shepard's Citations, KeyCite), where authority is flagged for subsequent history and validity rather than judged by text similarity.

**Scope.** One signed-in librarian, one request, its saved queries, recorded archive search pages, coverage audits, and discovery notes. Excluded: the archive text and index (CorpusPages only), receipts and citation packets (CorpusQuotes only), retrieval of excerpt text by any means, and any multi-operator permissions model.

## 3. Entities

**ResearchRequest** (opening record, one row). Purpose: the case the librarian serves; owner of the evaluation date that every audit and note is judged against. Fields: `request_id` string `RQ-2026-0142` (unique, immutable); `requester_name` string `Dana Ruiz`; `owner_office` string `Housing Stability Office`; `received_date` date `2026-07-20`; `due_date` date `2026-07-24`; `evaluation_date` date `2026-07-20`; `request_type` enum `CITATION`. A saved query must reference an existing request and must carry the same `evaluation_date`; a mismatch is refused (a caller may not move the evaluation date to make an expired edition look current).

**EditionObservation**. Purpose: the librarian's metadata-only record of what the archive reported about an edition/revision — never text, never an index, never a line. Fields: `observation_id` string; `corpus_id` string `TRH`; `document_id` string `TRH-HANDBOOK`; `edition_id` string; `revision_id` string; `edition_status` enum (`current`, `superseded`, `draft`); `effective_from` date; `effective_to` date or null; `line_count` int; `page_count` int; `page_size` int `120`; `observed_at` UTC timestamp. Observations are append-only: a later revision readback (e.g. `r8` after a rebuild) appends a new row rather than editing the old one, so the audit can distinguish "what I believed at 14:00" from "what the archive says now". The *current* revision of an edition is the revision of the most recent observation for that `edition_id` whose `edition_status` is `current`; earlier rows become historical evidence, not rewritten facts. Opened with two rows mirroring CorpusPages at `2026-07-20T14:00:00Z`:

| edition_id | revision_id | edition_status | effective_from | effective_to | line_count | page_count |
|---|---|---|---|---|---|---|
| `TRH-2026.1` | `r7` | `current` | `2026-02-01` | null | 1380 | 12 |
| `TRH-2024.2` | `r4` | `superseded` | `2024-07-01` | `2026-01-31` | 1260 | 11 |

**SavedQuery**. Purpose: the librarian's pinning of scope for one archive search text. Fields: `query_id` string `Q-2026-0142-A` (unique, immutable); `request_id`; `corpus_id` string `TRH`; `document_id` string `TRH-HANDBOOK`; `edition_id` string (pinned, e.g. `TRH-2026.1`); `revision_id` string (pinned, e.g. `r7`); `topic_code` enum (`RELOC-EMERG`, `RELOC-TEMP`, `RELOC-APPEAL`); `query_text` string (e.g. `emergency closure relocation payment`); `evaluation_date` date; `created_at`; `pin_history` list of `{edition_id, revision_id, reason, pinned_at}`. A query holds no text from the archive and no match list of its own beyond what the operator recorded; selecting a superseded edition is *allowed* (it is recorded, not endorsed) so that the wrong-selection failure is reachable. Derived, not stored: traversal state (`not_started`, `continuing` with `next_offset`, `terminated`) and `coverage_status` from the latest audit (null before the first audit).

**SearchPageRecord**. Purpose: one operator-carried archive search result page for a saved query. Fields: `page_seq` int; `query_id`; `offset` int (0-based continuation offset as supplied by the archive); `next_offset` int or null; `truncated` bool; `recorded_at`; `record_status` enum `active`, `superseded`; `descriptors` list (0..2 items). **Match descriptor** (mirrors the CorpusPages → CorpusSearch wire, no local additions): `corpus_id` string, `edition_id` string, `revision_id` string, `document_id` string, `line_start` int, `line_end` int, `page_number` int — all 1-based inclusive for lines and pages. CorpusSearch *derives* `scope` (`pinned` when `edition_id`+`revision_id` equal the query pin, otherwise `comparison`) and derives the descriptor's `page_end` as the page containing `line_end`; neither is received. No excerpt text, snippet, or line copy is stored in this record.

**CoverageAudit**. Purpose: the independent, timestamped verdict that the traversal actually terminated against the current revision. Fields: `audit_id` string (`CA-2026-0142-A-1`, `<n>` incrementing per query); `query_id`; `edition_id`/`revision_id` (the pin at audit time); `observation_id` (the archive snapshot used); `coverage_status` enum `complete`, `partial`, `gap`; `reasons` list of reason codes (closed local vocabulary, e.g. `traversal_terminated`, `traversal_open`, `no_pages_recorded`, `edition_not_current`, `revision_moved`, `edition_outside_effective_window`, `scope_empty`); `pages_traversed` int; `pinned_match_count` int; `comparison_match_count` int; `next_offset` int or null; `evaluation_date` date; `audited_at` UTC timestamp.

**DiscoveryNote**. Purpose: routing evidence for the citation editor. Fields: `note_id` string (fixture choice, e.g. `DN-2026-0142-A`; unique); `request_id`; `query_id`; `audit_id`; `corpus_id`; `edition_id`; `revision_id`; `document_id`; `line_start` int; `line_end` int; `page_start` int; `page_end` int; `topic_code`; `coverage_status` (always `complete` for a written note); `comparison_note` string; `created_at`. Immutable once written; a correction is a **new** note after a fresh audit, never an edit and never a substitute receipt.

## 4. Tools

Eight focused operations. Every response referencing archive content returns coordinates and codes only; no tool in this member returns archive text.

1. **Create saved query** — inputs `query_id`, `request_id`, `corpus_id`, `document_id`, `edition_id`, `revision_id`, `topic_code`, `query_text`, `evaluation_date`. Preconditions: request exists; `evaluation_date` equals the request's; `(corpus_id, document_id, edition_id, revision_id)` matches an existing EditionObservation; `topic_code` in the closed enum; `query_id` unused. Effect: persists the query with `created_at` = current clock and an initial `pin_history` entry. Refusals: `unknown_request`, `evaluation_date_mismatch`, `unknown_edition_revision`, `duplicate_query_id` (refusal returns the existing query, never a silent overwrite).
2. **Re-pin saved query** — inputs `query_id`, `edition_id`, `revision_id`, `reason`. Preconditions: query exists; new pair matches an EditionObservation; `reason` non-empty. Effect: appends to `pin_history`, and marks all existing SearchPageRecords `superseded` and records no audit, so traversal state returns to `not_started` and coverage becomes null until a new audit runs. Existing discovery notes for that query are thereby stale (see rule R12). This is the recovery path after an edition/revision mistake and after an archive rebuild.
3. **Record search page** — inputs `query_id`, `offset`, `descriptors` (0..2), `next_offset`, `truncated`, optional `supersedes_offset`. Preconditions and checks in R3-R6. Effect: stores an `active` SearchPageRecord and returns the derived traversal summary `{pages_recorded, active_offsets, last_offset, next_offset, truncated, pinned_match_count, comparison_match_count}`. Refusals: `offset_out_of_sequence`, `offset_already_recorded`, `too_many_descriptors`, `bad_line_bounds`, `bad_page_number`, `bounds_exceed_edition`, `truncation_flag_inconsistent`, `query_superseded` (pin changed during the run). An empty `descriptors` list with `truncated=false` is accepted and is not an error.
4. **Run coverage audit** — inputs `query_id`, and an `archive_current` observation payload `{corpus_id, document_id, edition_id, revision_id, edition_status, effective_from, effective_to, line_count, page_count, page_size}` (what the operator just read from CorpusPages). Preconditions: query exists; payload consistent with recorded pages (R10). Effect: appends an EditionObservation (with `observed_at` = current clock) and a CoverageAudit, returning `{audit_id, coverage_status, reasons, pages_traversed, pinned_match_count, comparison_match_count, next_offset, audited_at, observation_id}`. Refusals: `observation_contradicts_traversal`, `page_size_mismatch` (a page-size change alters page arithmetic and invalidates recorded page numbers).
5. **Check coverage (read-only)** — inputs `query_id`, same `archive_current` payload. No writes, no observation append, no audit append. Returns the recomputed verdict plus `{latest_audit_id, latest_audit_coverage_status, consistent: bool}`. This is the independent check the workflow requires *after* an audit already reported `complete`, and it is reproducible: the same inputs and stored pages yield the same verdict.
6. **Get saved query** — input `query_id`. Returns the query record, derived traversal state, latest audit summary, and a bounded list of the first 20 active offsets with `offsets_truncated` so that a long traversal is never returned wholesale. Read-only.
7. **Create discovery note** — inputs `note_id`, `query_id`, `line_start`, `line_end`, `comparison_note`. All payload coordinates other than the line bounds are derived from the query and its latest `complete` audit (edition, revision, document, topic, coverage, request). Preconditions in R11. Effect: stores the note and returns it plus the derived `page_start`/`page_end`. Refusals: `coverage_not_complete`, `latest_audit_stale`, `bounds_outside_recorded_match`, `evaluation_date_outside_effective_window`, `topic_mismatch`, `duplicate_note_id`.
8. **Read discovery payload** — input `note_id`. Returns a wrapper `{note_id, request_id, query_id, audit_id, status: "current", created_at, payload: {...}}` where `payload` contains **exactly** the handed-off fields (see §7) with no note metadata inside it, per the shared contract that local routing metadata stays outside the payload. Refuses with `discovery_note_superseded` when the most recent observation for the note's `edition_id` shows a different `revision_id` or a status other than `current`, or when the query has since been re-pinned. Read-only; repeated calls with unchanged state return identical payload values.

Deliberately omitted: per-request CRUD, note editing, note deletion, archive text retrieval, second search execution, and any tool that would let this member compute matches itself.

## 5. State & Rules

**Clock (R0).** `current_time` defaults to `2026-07-20T14:00:00+00:00` (America/New_York, UTC-04:00) for every member. All `created_at`, `recorded_at`, `observed_at`, `audited_at` values are UTC ISO 8601 timestamps (RFC 3339 §5.6 `Z` form). No member invents clock skew or future-event tolerance; nothing is processed before the request's `received_date` `2026-07-20`, and the due date `2026-07-24` is only an attribute.

**Dates and units (R1).** All dates are ISO 8601 calendar dates `YYYY-MM-DD` (ISO 8601-1:2019). `line_start`/`line_end` and all pages are 1-based inclusive; `page_size` is 120 for both editions; page of a line is `floor((line - 1) / 120) + 1`, so line 1195 is page 10, line 1200 page 10, line 1201 page 11 (matching the shared fixtures "page 10 covers 1081-1200, page 11 covers 1201-1320"). The shared 1-based inclusive mapping contract for `corpus_id`, `document_id`, `edition_id`, `revision_id`, `line_start`, `line_end`, `page_start`, `page_end` is fixed input and is referenced here once, not redesigned.

**Query identity and pinning (R2).** A saved query pins one `(edition_id, revision_id)` pair; the pin is part of the query's identity for coverage and note purposes. Selecting a `superseded` edition is permitted and recorded; coverage then reports `gap`, not `partial`, because the defect is scope, not incompleteness. Only a re-pin changes the pin, and a re-pin discards traversal state.

**Descriptor validation (R3).** Per descriptor: `corpus_id`, `edition_id`, `revision_id`, `document_id` non-empty strings and must match an EditionObservation on `(edition_id, revision_id)` with the same corpus and document; `line_start >= 1`; `line_end >= line_start`; `line_end <= line_count` of that observation; `page_number == floor((line_start - 1)/120) + 1`; `1 <= page_number <= page_count`. A descriptor whose page arithmetic disagrees with the observation is refused (`bad_page_number`); a descriptor whose bounds exceed the observed edition is refused (`bounds_exceed_edition`). These checks use edition *metadata* only, never archive text.

**Continuation (R4).** The first recorded page has `offset == 0`; each subsequent page's `offset` equals the previous page's `next_offset`. `truncated == false` requires `next_offset == null`; `truncated == true` requires an integer `next_offset > offset`. At most two descriptors per page (the supplied archive cap). A list may be silently empty and must not raise: zero descriptors with `truncated == false` is the documented short/empty result shape.

**Correction of a recorded page (R5).** `supersedes_offset` re-records one offset: the prior page at that offset and every page at a *later* offset become `record_status: "superseded"` (retained, excluded from coverage), and traversal must be re-walked from there. Superseded records stay readable as history. Re-posting the same offset without `supersedes_offset` is refused (`offset_already_recorded`), never silently overwritten.

**Coverage verdicts (R6).** `complete` requires all of: at least one active page recorded; active offsets contiguous from 0; the last active page has `truncated == false`; every active page recorded against the current pin; and `archive_current` equal to the pin with `edition_status == "current"` and `effective_from <= evaluation_date` and (`effective_to == null` or `effective_to >= evaluation_date`). `partial` means the traversal has not terminated: last active page `truncated == true`, or `next_offset` present with no page recorded, or zero pages recorded (returned with `next_offset: 0` and reason `no_pages_recorded`). `gap` means scope is wrong: the observed revision for the pinned `edition_id` differs from the pin (`revision_moved`), the observation's `edition_status` is not `current`, or the evaluation date falls outside the effective window (`edition_not_current`, `edition_outside_effective_window`). A `superseded`-edition hit therefore cannot create a gap of its own, and cannot cure one either.

**Zero-hit and lookalike handling (R7).** A recorded page with no descriptors and `truncated == false` audits to `complete` with `pinned_match_count == 0` (this is the `interim lodging exception` probe: it occurs in neither edition, so an empty page is the correct evidence, and it is "complete", not "gap"). Descriptors from an edition/revision other than the pin are `comparison` scope: counted in `comparison_match_count`, excluded from coverage, and never eligible as note coordinates. The `TRH-2024.2/r4` descriptor at lines 1189-1195 page 10 is therefore recorded, excluded, and quotable only in the note's prose comparison.

**Caller-assertion limits (R8).** The `archive_current` payload is the operator's fresh readback, but it may not contradict this member's recorded predecessor events: if recorded pages for the pinned edition carry revision `r7` while the payload claims the same edition is now `r9`, or if a recorded descriptor exceeds the claimed edition's `line_count`, the audit is refused (`observation_contradicts_traversal`) and no audit or observation is written. A legitimately advanced revision (`r7` → `r8`) does not contradict the *historical* pages; it converts their coverage to `gap` with reason `revision_moved`, and recovery is a re-pin plus a fresh traversal.

**Discovery-note preconditions (R9).** A note may be written only when the latest audit for the query is `complete`, that audit's `revision_id` equals the query's current pin, the evaluation date lies inside the pinned edition's observed effective window, the requested `line_start`/`line_end` are contained within at least one recorded `pinned` descriptor (containment, inclusive), and `topic_code` equals the query's topic. `page_start` and `page_end` are derived from the line bounds and page size; the note stores no line text, excerpt, digest or index.

**Note staleness and replacement (R10).** A note is usable for routing only while the newest observation for its `edition_id` still shows the note's `revision_id` with status `current` and the query pin is unchanged. Otherwise `read_discovery_payload` refuses (`discovery_note_superseded`) and names the current revision so the librarian can re-audit and write a replacement note with a new `note_id`. An old note is never mutated and never silently re-emitted with a different revision; the payload's `revision_id` and `coverage_status` are exactly as audited. Unsent work is legitimate: a draft note or an unissued downstream packet simply does not exist downstream.

**Bounded reads (R11).** Traversal listings truncate at 20 offsets with `offsets_truncated`; no tool returns the whole stored history, and page-level results at the archive are capped at two descriptors per page by the source contract. Truncation is always explicit; there is no "assume you saw everything" response.

**Sourcing labels.** R0-R2 and R4 (fixtures, offsets, page size) restate shared fixed facts or documented standards; R3, R6-R10 are simulation policy derived from them and from citator-style validity checking; the interpretation of the descriptor's single `page_number` as the page containing `line_start`, with `page_end` derived from `line_end`, is a **simulation adaptation** required because the CorpusPages search descriptor carries one page per match while the handed-off payload needs `page_start` and `page_end` — it is consistent with the shared page arithmetic and must be settled identically by Draft/Code on both sides. Unresolved/unknown: whether CorpusPages intends `page_number` as the match-start page or as its own result-page ordinal; Draft should adopt the match-start reading (only that reading supports page 10 for lines 1195-1201) and document it.

## 6. Reference Data

Needed because eligibility, page arithmetic and note coordinates all depend on edition metadata and closed vocabularies; none of it is archive text.

- **ResearchRequest (1 row, opening):** `RQ-2026-0142`, Dana Ruiz, Housing Stability Office, received `2026-07-20`, due `2026-07-24`, evaluation date `2026-07-20`, type `CITATION`. Needed to create any saved query.
- **EditionObservation (2 rows, opening, `observed_at` `2026-07-20T14:00:00Z`):** the table in §3. Needed to validate pins, page arithmetic, effective windows and the superseded comparison.
- **Edition status enum:** `current`, `superseded`, `draft`.
- **Coverage status enum:** `complete`, `partial`, `gap`.
- **Topic codes:** `RELOC-EMERG`, `RELOC-TEMP`, `RELOC-APPEAL`. `RELOC-EMERG` is the requested topic; `RELOC-TEMP` is the superseded lookalike's topic (comparison only); `RELOC-APPEAL` exists in the catalog and has no fixture row.
- **Constants:** `page_size` 120; descriptor cap 2 per page; offset list cap 20.
- **Fixture probes:** `Q-2026-0142-A` with query text `emergency closure relocation payment`; a separate probe query (proposed fixture `Q-2026-0142-B`, topic `RELOC-EMERG`, same pin) with query text `interim lodging exception` that must return no matches.

Not seeded: any archive line, excerpt, snippet, digest, index posting, match table, audit, or discovery note. Mutation path for peer-owned metadata is explicit: new EditionObservations arrive only as `archive_current` payloads on audit, via operator carriage.

## 7. Response Examples

**Limitation.** No vendor response envelope exists to verify. Local record, list, pagination and error JSON remain Draft's choice; the consequential fields and consequences are in §3-§5. The one wire shape fixed by the shared contract is the CorpusSearch → CorpusQuotes discovery payload, reproduced once as the minimal example required for the join (values runtime-derived; `payload` contains only the contract fields).

`read_discovery_payload("DN-2026-0142-A")` wrapper and payload (types: all `string` except `line_start`, `line_end`, `page_start`, `page_end` = `int`; `coverage_status` enum; `evaluation_date` ISO date; `created_at` UTC timestamp):

```json
{
  "note_id": "DN-2026-0142-A",
  "request_id": "RQ-2026-0142",
  "query_id": "Q-2026-0142-A",
  "audit_id": "CA-2026-0142-A-1",
  "status": "current",
  "created_at": "2026-07-20T14:10:00Z",
  "payload": {
    "corpus_id": "TRH",
    "edition_id": "TRH-2026.1",
    "revision_id": "r7",
    "document_id": "TRH-HANDBOOK",
    "line_start": 1195,
    "line_end": 1201,
    "page_start": 10,
    "page_end": 11,
    "topic_code": "RELOC-EMERG",
    "evaluation_date": "2026-07-20",
    "coverage_status": "complete",
    "request_id": "RQ-2026-0142",
    "query_id": "Q-2026-0142-A"
  }
}
```

The payload is routing evidence only: it carries no text, no digest and no receipt reference, and CorpusQuotes must still obtain a fresh exact-slice receipt from CorpusPages. Stale evidence behavior: after a rebuild to `r8`, this same call returns `discovery_note_superseded` with the current revision and no payload.

`record_search_page` input, one all-edition page as carried from CorpusPages (descriptor keys are the archive's own; `scope` is derived, not sent):

```json
{
  "query_id": "Q-2026-0142-A",
  "offset": 0,
  "truncated": false,
  "next_offset": null,
  "descriptors": [
    {"corpus_id": "TRH", "edition_id": "TRH-2026.1", "revision_id": "r7", "document_id": "TRH-HANDBOOK", "line_start": 1195, "line_end": 1201, "page_number": 10},
    {"corpus_id": "TRH", "edition_id": "TRH-2024.2", "revision_id": "r4", "document_id": "TRH-HANDBOOK", "line_start": 1189, "line_end": 1195, "page_number": 10}
  ]
}
```

Resulting derived state: one `pinned` descriptor (`page_start` 10, `page_end` 11), one `comparison` descriptor, traversal terminated. Audit against a current `r7` observation then yields `coverage_status: "complete"`, `pinned_match_count: 1`, `comparison_match_count: 1`, `reasons: ["traversal_terminated"]`. Continuous-pagination shape, for contrast (illustrative offset arithmetic only, not a claim of further fixture matches): `{"offset": 0, "descriptors": [<one descriptor>], "truncated": true, "next_offset": 2}` audits to `partial` with `next_offset: 2`; the recovery is to record the page at offset 2, never to mark the query complete. The zero-hit probe is `{"offset": 0, "descriptors": [], "truncated": false, "next_offset": null}` and audits to `complete` with `pinned_match_count: 0`.