1. **Direction**
   **SourceIndex** — the newsroom librarian's research library and quote-verification desk for the Arden Falls lead-service-line story: a searchable corpus in which searching and opening are separate operations, where every citable quotation is a recorded quote check bound to one source revision and one page anchor or transcript timecode, and where reissuing a source marks the checks built on the old revision as no longer citable. It fills the missing verification layer between TipLine's assignment and StoryDesk's drafting/CopyDesk's approval: nothing else in the catalogue holds source documents, page/timecode anchors, or source-revision staleness.

2. **Overview**
   The operator is the newsroom librarian, working at 10:00 Monday 20 July 2026 (America/New_York, EDT, UTC−4) inside the Arden Falls newsroom on the developing Eastside lead-service-line story. Two connected workflows run here: (a) *find → open → check* — the reporter (via the librarian) searches the indexed corpus for `lead service line` scoped to utility notices and state reports, opens the utility notice, the state environmental agency report and the 14 July 2026 council meeting transcript one at a time, and the librarian records one quote check per attributed claim (the notice's service-line count at its page anchor, the agency's action level at its page anchor, the public-works chair's remark at a transcript timecode); (b) *supersede → mark stale → recheck* — on Wednesday the utility reissues its notice at 1,450 service lines, the librarian records the reissued notice as a new source revision that supersedes revision 1, every check built on revision 1 becomes stale and uncitable, and the librarian either rechecks the claim against revision 2 or withdraws the old check if the new text no longer supports it.

   Source basis: no public vendor API implements "quote check against a page anchor with supersession staleness". This is a newsroom-internal practice — checking quotations verbatim against documents and transcripts is standard fact-checking discipline (AP and *The New Yorker* fact-checking guidance; newsroom "morgue"/library practice) — so SourceIndex is a **business-workflow adaptation**, with its API semantics modelled on four verified public contracts: the Federal Register API (search returns metadata/references, body text is fetched from a separate raw-text/body URL; corrections are expressed by documents carrying `correction_of` and `corrections` document numbers), the eCFR versioner API (a citation is bound to a dated content version, not to "the section"), DocumentCloud's document API (page-split extracted text and page-bound annotations), and W3C WebVTT cue timing for transcript anchors. SourceIndex's own request/response envelopes, identifiers, status vocabulary and pagination are **simulator-local** and are Draft's to settle.

   Scope: one library with documents, revisions, passages and quote checks. Excluded: intake and assignment (TipLine), story drafting and revision numbering (StoryDesk), editorial decisions and publication orders (CopyDesk), public posts/readers (FrontPage), internal messaging (DeskWire). SourceIndex never publishes, never approves and never messages; it only indexes, opens, verifies and marks.

3. **Entities**

   **SourceDocument** — one library record for one work: the utility notice, the state agency report, the 14 July 2026 public-works-committee transcript, a public record, or a prior-coverage article. Owned solely by SourceIndex; cited downstream only through its `source_reference` and through quote checks.
   - `source_reference` (string, stable, minted once; the reference a search result hands back and StoryDesk never cites directly)
   - `title` (string)
   - `document_kind` (closed catalog, §6) — this is the field the reporter's scope filter ("utility notices and state reports") selects on
   - `originator` (string; issuing body, e.g. the water utility or the state environmental agency)
   - `published_date` (calendar date, no time — documents are published by date, as in the Federal Register `publication_date`)
   - `language` (closed: `en`, `es`)
   - `topic_codes` (array of closed codes)
   - `external_url` (nullable)
   - `status` (`active` | `retired`) — retired means withdrawn from citable use but still readable
   - `current_revision_id`, `revision_count`
   - `indexed_at` (instant), `indexed_by`

   **SourceRevision** — one immutable indexed version of a document. Reissuing a notice creates revision 2; revision 1 is never edited, only superseded. This is the unit a quote check is bound to (the analogue of a dated eCFR content version).
   - `revision_id` (string, per-document sequential; immutable)
   - `source_reference`, `revision_number` (int ≥ 1)
   - `source_published_date` (date the issuer published this version)
   - `indexed_at`, `indexed_by`
   - `file_hash` (SHA-256 hex, nullable; lets a forwarded TipLine attachment be compared by content identity)
   - `page_count` (int, page-based kinds) **or** `duration_seconds` (int, transcripts) — one of the two, by kind
   - `passage_count` (int)
   - `change_summary` (string; librarian-authored, e.g. "utility reissued notice; service-line count restated")
   - `status` (`current` | `superseded` | `retired`)
   - `superseded_at`, `superseded_by_revision_id`, `supersession_reason_code` (closed catalog, §6)

   **Passage** — the openable unit of readable text; produced by extraction at indexing time and immutable with its revision.
   - Page-based kinds: `page` (int ≥ 1), `line_start`, `line_end`, `line_count`, `text` (line-numbered body text, lines joined by `\n`)
   - Transcript kind: `cue_index` (int, ordered), `timecode_start`, `timecode_end` (`HH:MM:SS.mmm`, offset from the start of the recording, WebVTT cue-timestamp format), `speaker` (nullable), `text`
   - Page/line numbering and offset timecodes are simulator-local extraction choices; the *anchor kinds* (page anchor vs timecode range) are fixed by the brief.

   **QuoteCheck** — the librarian's verification record: one claim, verified against one passage of one revision, with the exact wording. This is the only citable artifact SourceIndex issues; StoryDesk's revisions cite `quote_check_reference` values, and CopyDesk reads their citable status.
   - `quote_check_reference` (string, minted; immutable)
   - `assignment_reference` (opaque string carried from TipLine — SourceIndex does not validate or resolve it)
   - `story_reference` (nullable opaque string from StoryDesk)
   - `source_reference`, `revision_id` (the exact revision checked)
   - `anchor_type` (`page_anchor` | `timecode_range`)
   - `page_anchor` `{page, line_start, line_end}` **or** `timecode_range` `{start, end}`
   - `checked_wording` (string; the exact source-language wording verified at that anchor — the value a translated edition must render faithfully)
   - `document_language` (from the revision's document)
   - `claim_summary` (string; short statement of what the revision attributes to this source, e.g. "notice states the Eastside total in service lines")
   - `checked_by`, `checked_at` (server-assigned instant), `opened_at` (when the operator opened that revision covering the anchor)
   - `status` (`current` | `stale` | `replaced` | `withdrawn` | `retired`) and `citable` (derived: true only when `current`)
   - `status_reason_code`, `status_changed_at`
   - `replaces_check_reference` (nullable), `replaced_by_check_reference` (nullable)
   - `corrections` (append-only before/after entries), `events` (append-only trail: recorded, opened, corrected, marked_stale, replaced, withdrawn, retired)

   Relationships: one document → many revisions (exactly one `current` while active); one revision → many passages; one revision → many checks; one check → exactly one revision and one anchor; a check may be replaced by at most one later check and may replace at most one earlier check; a check may be cited by many story revisions and by both language editions (the citation relation is StoryDesk's; SourceIndex only serves status).

4. **Tools**
   Necessary capabilities, with brief- and source-grounded preconditions. Local names, signatures and envelopes are Draft's.

   - **Search the library** — text query over indexed passage text plus filters: `document_kind` (multi), `originator`, `published_from`/`published_to`, `language`, `topic_code`, `include_retired`, pagination. Returns **result entries only**: `source_reference`, `title`, `document_kind`, `originator`, `published_date`, `language`, page/passage count, current revision number, document status — **no page text, no snippet, no highlighted match**. Rationale: the brief makes search and open separate operations; the Federal Register API is the same pattern (search returns metadata, full text is a separate `raw_text_url`/`body_html_url` fetch). Retired documents are excluded unless requested.
   - **Open a result** — takes a `source_reference` returned by search (or by the document list) plus an optional `revision_id` and an optional narrowing range (`page_from`/`page_to`, `timecode_from`/`timecode_to`). Returns the revision header (number, published date, status, supersession links) and the ordered passages with their anchors and text, paginated. Opening a **superseded or retired** revision is allowed for audit/read-only comparison and is essential for the Wednesday correction review; opening never changes citable state. Every open is recorded as an event so the "recorded against an opened passage" rule is checkable.
   - **List library documents** — catalogue browse by kind/originator/topic/status/date with revision and dependent-check counts; discovery for the librarian (finding the notice to add a revision to, finding documents with stale checks). No passage text.
   - **Read one document record** — metadata, current revision, full revision chain with supersession trail (who/when/why), and dependent-check counts by status. This is what the librarian and CopyDesk read to see which revision a document now stands on.
   - **Index a new source document** — registers a previously unheld document (a records response, a newly public report, a prior-coverage item) with title, kind, originator, published date, language, topics, external URL, file hash, page count/duration and its extracted passages; mints `source_reference` and revision 1 as `current`. Refusals: `source_published_date` later than the library's current date; duplicate content identity (same `file_hash`) on the same originator/kind unless explicitly allowed; missing or empty passages.
   - **Record a source revision** — appends revision N to an existing document with its own published date, file hash, page count/duration, extracted passages, `change_summary` and `supersession_reason_code`; in the same operation the prior `current` revision becomes `superseded` (with `superseded_at`, `superseded_by_revision_id`) and **every check bound to it that is still `current` becomes `stale`**. Returns the new `revision_id` and the list of newly stale check references. Refusals: appending a revision dated earlier than the current revision's published date; appending to a retired document (a retired document is replaced, not revised); identical `file_hash` with no substantive change (use a correction instead).
   - **Retire a source document** — terminal withdrawal of a document that should never be cited (wrong file indexed, issuer retracted it, not a public record). Sets document `status: retired`, current revision `retired`, and every `current` check `retired`. Refuses if already retired. Replacement path: index the correct document and re-record checks; nothing is deleted.
   - **Record a quote check** — the core write. Inputs: `assignment_reference`, optional `story_reference`, `source_reference`, `revision_id`, anchor (`page_anchor` or `timecode_range`), `checked_wording`, `claim_summary`. Preconditions and validations:
     * document `active` and `revision_id` is the document's **current** revision (a check may never be recorded against a superseded or retired revision);
     * the anchor exists in that revision (page and line range within the page's line count; timecode range inside the recording duration and inside contiguous cues);
     * the operator has already opened that revision at a range covering the anchor (brief-grounded: "citable only through a quote check recorded against an opened passage"); the open event is stamped as `opened_at`;
     * `checked_wording` occurs **verbatim and contiguously** inside the passage text at the anchor after normalization (§5). On mismatch the call fails with the anchor echoed and the normalized line/cue extent reported, but not the passage text.
     Effect: mints `quote_check_reference`, `status: current`, `citable: true`, `checked_at` = the library's current instant (server-assigned; a caller-supplied future time is refused).
   - **Correct a quote check** — audited repair of a mis-keyed anchor, mis-transcribed wording, wrong claim summary, or mis-keyed `assignment_reference`/`story_reference`, with a reason code and note. If anchor or wording changes, the new values are re-validated against the same revision exactly as at recording. Before/after is appended to `corrections`; the original values stay readable. Refuses on `withdrawn`, `replaced` or `retired` checks (record a fresh check instead) and refuses to point a check at a revision that is no longer current.
   - **Recheck a quote check against a newer revision** — the recovery path after supersession. Inputs: `quote_check_reference` (must be `stale`), the replacement `revision_id` (must be current), the new anchor, and the new `checked_wording` taken from the replacement text. Validates exactly as recording does, mints a **new** check reference with `replaces_check_reference` set, sets the old check to `replaced` with `replaced_by_check_reference`, and preserves the old wording and anchor intact. If the replacement revision no longer supports the claim (the wording is absent), this call fails by design and the librarian must withdraw the old check with reason `source_no_longer_supports_claim`.
   - **Withdraw a quote check** — terminal retraction of a check that is wrong or no longer supportable (wrong passage, mis-transcribed quote, source now contradicts it), with a reason code and note. Status `withdrawn`, `citable: false`, record kept readable. Refuses if already withdrawn/replaced/retired.
   - **Read one quote check** — full record: revision identity, anchor, exact wording, claim summary, status, citable flag, staleness/replacement links, correction and event trail. The readback the editor uses when a citation looks stale.
   - **List quote checks** — filter by `assignment_reference`, `story_reference`, `source_reference`, `status`, or an explicit batch of `check_references`, paginated, each row carrying `status` and `citable`. This is the single call CopyDesk makes to see "every attributed quotation cites a *current* quote check", and the librarian's stale-work queue (`status: stale`).
   - **Get reference data** — all closed catalogs of §6 by name, so no call needs a free-text code.

   Deliberately omitted: full-text passage search that returns snippets (breaks the search/open separation), saved searches, per-document tag CRUD, and any publish/approve/message operation (other members own those).

5. **State & Rules**

   **Revision lifecycle.** A document starts at revision 1 `current`. Appending a revision is atomic: new revision `current`, previous revision `superseded` with `superseded_at`, `superseded_by_revision_id`, `supersession_reason_code`. Exactly one `current` revision exists while the document is `active`; a retired document has none. Superseded and retired revisions are immutable and readable forever. *(Simulator choice: the brief says "SourceIndex records the superseded document revision", so supersession is modelled as a new revision of the same document. The Federal Register instead expresses corrections as a separate correction document carrying `correction_of`; that alternative is documented but not used here.)*

   **Staleness propagation.** When revision N is superseded, every check with `status: current` and `revision_id = N` becomes `stale` in the same operation, with `status_reason_code: source_revision_superseded` and `status_changed_at`. Checks bound to other revisions or other documents are untouched; already `replaced`, `withdrawn` or `retired` checks keep their status. Staleness is derived from revision identity only — SourceIndex does not compare wording to guess whether the quote "probably still holds"; a stale check is uncitable until rechecked. A `stale` check keeps its original wording and anchor readable so the editor can see exactly what was verified and against which revision.

   **Citable rule.** Only `status: current` checks are citable, and `current` implies the check's revision is the document's current revision and the document is `active`. `stale`, `replaced`, `withdrawn`, `retired` → `citable: false`, never silently repaired.

   **Verbatim matching.** `checked_wording` must be a contiguous substring of the passage text at the declared anchor after normalization: collapse runs of whitespace to a single space and trim; treat straight and curly apostrophes/quotes as equivalent; treat hyphen, en dash and em dash as equivalent. Everything else must match exactly — numerals, capitalization, punctuation, and ellipses are not glossed (an elided quotation is recorded as the contiguous span actually verified, or split into separate checks). *Simulator choice; the newsroom requirement that the wording be exactly what the document says is the brief's.*

   **Cross-language.** `checked_wording` is always the source-language wording, and `document_language` records it. A Spanish edition cites the same check reference and carries its own translated rendering in StoryDesk; SourceIndex does not verify translations and does not hold a second wording per check. *(Design note for Draft; the brief places translated-wording comparison with StoryDesk/CopyDesk.)*

   **Temporal rules.** All instants (`indexed_at`, `opened_at`, `checked_at`, `status_changed_at`) are server-assigned from the library clock at the shared `initial_time` 2026-07-20T14:00:00Z, presented in Arden Falls local time (America/New_York, EDT, UTC−4). `published_date` and `source_published_date` are calendar dates only; no publication times are invented. A revision whose `source_published_date` is later than the library's current local date is refused (no future-dated sources, no tolerance window), and a revision dated earlier than the current revision's published date is refused as out of order. Checks cannot be back-dated.

   **Correction and recovery coverage.** (a) *Wrong anchor or wording keyed in* → audited `correct_quote_check` re-validating against the same revision, original values retained. (b) *Wrong assignment/story key* → audited correction of the opaque key; SourceIndex does not police the peer's identity, it only preserves before/after. (c) *Source reissued* → new revision + automatic staleness + `recheck_quote_check` producing a replacement check. (d) *Reissued source no longer supports the claim* → old check withdrawn with `source_no_longer_supports_claim`; nothing is forced forward. (e) *Wrong document indexed* → `retire_source_document` plus a correctly indexed replacement; no deletion. (f) *Duplicate or mistaken check* → withdraw with `duplicate_check`/`wrong_document`. Every path is append-only: no check, revision or correction is ever erased.

   **Caller assertions.** A caller cannot declare a revision current, declare a check current after supersession, supply `checked_at`/`status_changed_at`, or reopen a withdrawn/replaced/retired check. Anchors, revision existence and wording are verified against stored revision content, not against the caller's description of it.

   **Opening precedence.** Because the brief makes opening a precondition of citation, a check must follow an open of the same revision covering the anchor; the open event and `opened_at` are stored on the check. Enforcement mechanism (session state vs. recorded open events) is Draft's; the observable requirement is that an unopened passage cannot be checked.

6. **Reference Data**
   All catalogs are closed and served by `get_reference_data`; codes are chosen by the tool, never free text.

   - **document_kind** — `utility_notice`, `agency_report`, `public_record`, `meeting_transcript`, `prior_coverage`, `press_release`. Needed for the search scope ("utility notices and state reports") and for choosing the anchor type. *The brief names four families — agency documents, public records, meeting transcripts, prior coverage; splitting agency documents into `utility_notice` and `agency_report` is a local refinement so the reporter's scope filter is expressible.* Representative corpus for the opening state: one `utility_notice` (water utility, published before 20 July, 2 pages, revision 1), one `agency_report` (state environmental agency, published and public, several pages), one `meeting_transcript` (city council public works committee, meeting date 2026-07-14, offset-timecode cues), one or two `prior_coverage` items, optionally one `public_record` (committee agenda).
   - **anchor_type** — `page_anchor` (page + line range; page-based kinds), `timecode_range` (`HH:MM:SS.mmm` start/end; transcripts only).
   - **document/revision status** — `active`/`retired`; `current`/`superseded`/`retired`.
   - **check status** — `current`, `stale`, `replaced`, `withdrawn`, `retired` (with the citable mapping in §5).
   - **supersession_reason_code** — `source_reissued`, `source_corrected`, `source_withdrawn_by_issuer`, `wrong_file_indexed`.
   - **withdrawal_reason_code** — `wording_mismatch`, `wrong_anchor`, `wrong_document`, `duplicate_check`, `source_no_longer_supports_claim`.
   - **correction_reason_code** — `mis_keyed_anchor`, `mis_keyed_wording`, `wrong_peer_key`, `claim_summary_clarified`.
   - **language** — `en`, `es` (editions are English and Spanish per the shared facts).
   - **topic_code** — seeded, e.g. `eastside_water`, `lead_service_lines`, `public_health`, `city_council`; used to scope library browsing. Peer topic vocabularies (TipLine's) are not asserted to match and are not validated here.
   - **Verified external reference values usable in fixtures** — the federal lead action level under the Lead and Copper Rule is **0.015 mg/L (15 ppb)** (40 CFR 141.80(c)); this is real regulatory grounding for the agency-report claim. The notice's `1,200` → `1,450` service-line figures and the chair's remark are **scenario values fixed by the workflow, not sourced facts**; exact fixture wording is Draft's.
   - Peer-owned keys arriving here — `assignment_reference` (TipLine), `story_reference` (StoryDesk) — are opaque mutable strings: accepted as supplied, corrected only through the audited correction path, never resolved, joined or validated against another system.

7. **Response Examples**
   No public API publishes this exact contract, so SourceIndex's own JSON (document, revision, passage, quote-check, list and error envelopes, pagination keys) is unverified and must be designed by Draft from §3–§5. What *is* verified are the patterns and a few external shapes worth preserving:

   **Federal Register API — search returns metadata/references, body text is a separate fetch** (`federalregister.gov/developers/documentation/api/v1`; top-level `count`, `total_pages`, `next_page_url`, `results`, and per-document `document_number`, `type`, `publication_date`, `agencies[]`, `start_page`/`end_page`, `raw_text_url`/`body_html_url`, plus correction linkage `correction_of` and `corrections`):
   ```json
   {
     "count": 42,
     "total_pages": 3,
     "next_page_url": "https://www.federalregister.gov/api/v1/documents.json?...&page=2",
     "results": [
       {
         "document_number": "2026-XXXXX",
         "title": "…",
         "type": "Notice",
         "publication_date": "2026-07-14",
         "start_page": 33120,
         "end_page": 33123,
         "raw_text_url": "https://www.federalregister.gov/documents/full_text/text/2026/07/14/2026-XXXXX.txt",
         "correction_of": null,
         "corrections": []
       }
     ]
   }
   ```
   *(Field list from the FR API documentation; treat exact field names as illustrative of the FR schema, not as SourceIndex's schema.)*

   **eCFR versioner API — a citation is bound to a dated content version** (`ecfr.gov/api/versioner/v1/versions/title-40.json`; `content_versions[]` entries carry `date`, `amendment_date`, `issue_date`, `identifier`, `name`, `substantive`, `removed`): the precedent for a quote check naming a `revision_id` rather than "the document".

   **W3C WebVTT — transcript cue timing** (`00:00:00.000 --> 00:00:00.000` with `HH:MM:SS.mmm` precision): the format precedent for `timecode_range` anchors on a `meeting_transcript`.

   **regulations.gov API v4 — JSON:API envelope with `data[].id`, `data[].attributes.{documentId,title,agencyId,postedDate,documentType}` and `meta.page.{totalElements,totalPages}`**: precedent for keeping identifiers in the record and pagination in a separate `meta` block, and for search results carrying no body text.

   Unknowns left to Draft: SourceIndex's own identifier formats (`source_reference`, `revision_id`, `quote_check_reference`), whether search returns the document reference or a per-hit result reference, error codes and envelopes, list pagination parameters, and how the "opened before checked" precondition is enforced.