1. **Direction**
ScholarIndex — the scholarly index editor's desk at Marston Library, Calder University: the published record of an article (DOI, venue, publication date(s), author order, abstract, preprint-to-published relation) plus an explicit, dated, field-by-field comparison against the library's edition record supplied by TitleIndex. It fills the ResearchLibrary gap where the published record and the held edition can legitimately disagree on year or author order and nobody currently answers for the published side.

2. **Overview**
One operator, the scholarly index editor, works two connected workflows. (a) *Index maintenance*: stage, register, correct, relate and retire article records keyed by DOI, so a citation held by a reader can be resolved to the published record. (b) *Handoff read*: given a DOI as the reference librarian holds it plus the library's edition facts (title, publication year, printed author order, publisher, venue, edition_id), the editor returns a recorded, immutable **index check** naming agreement or disagreement field by field — never picking a winner — which RequestDesk carries into a numbered bibliography version.

Grounding: the published-record field set, date typing/precision, author `sequence`, abstract, and preprint relations are modelled on the **Crossref REST API Works endpoint** (`api.crossref.org/works/{doi}`, `/works?query.bibliographic=…`, current `message-version` 1.0.0) and the Crossref deposit schema; preprint identity follows **arXiv's DOI policy** (prefix `10.48550/arXiv.…`) and the **arXiv API user manual**; DOI identity and case-insensitivity follow the **DOI Handbook (ISO 26324)**; ISSN/ORCID check digits follow **ISO 3297** and the **ORCID identifier specification**. Version identification is by API major shape only — Crossref's Works schema is versioned by `message-version`, and the library must pin the schema version it indexed under.

Scope exclusions (owned elsewhere, stated once): correction notices, expressions of concern, retractions and superseding relations keyed to a DOI belong to ErrataDesk and are **not** answered here; locators and file checksums belong to FullTextShelf; ISBN, edition, shelfmark and person authority belong to TitleIndex; registration identifiers and protocol versions belong to StudyRegistry; case handling and bibliography versions belong to RequestDesk/ReadingRoom. ScholarIndex is a local index of published records — DOI resolution here is against the library's own index, not the global handle system (simulation adaptation).

3. **Entities**

- **ArticleRecord** — one indexed published article, keyed by normalized DOI. Purpose: the library's answer for "what does the published record say". Fields (source names in parentheses where Crossref-documented): `article_id` (local), `doi` (normalized: trimmed, resolver prefix `https://doi.org/` stripped, case-insensitive → stored lowercase; DOI Handbook), `doi_as_registered` (display form), `publication_type` (Crossref `type`), `title` (Crossref `title` array flattened to primary title + optional `subtitle`), `venue_title` (Crossref `container-title`), `venue_code` → Venue, `publisher`, `issn_values` with `issn_type` (`print`/`online`, from Crossref `ISSN` + `ISSN-type`), `volume`, `issue`, `page_range` or `article_number`, `language`, `subject_terms` (Crossref `subject`), `abstract_text` (plain text; Crossref supplies JATS XML — stripping to plain text is a **library adaptation**), `index_status` (active / retired), `superseded_by_doi` (nullable), `revision_number`, `indexed_at`, `last_updated_at`. Relationship: ArticleRecord does not own edition, ISBN, shelfmark or person identifiers.
- **PublicationDate** (component of ArticleRecord) — typed date facts kept separate rather than one "year": `date_type` ∈ {`published-online`, `published-print`, `issued`}, `date_parts` (year / year-month / year-month-day → `precision`), `date_source`. Rationale: Crossref publishes these as distinct `date-parts` objects, and the whole workflow turns on a citation year matching one of them and not the other.
- **ArticleAuthor** (ordered component of ArticleRecord) — `position` (1-based, the order the bibliography cites), `sequence` (Crossref `first` | `additional`), `given`, `family`, `name_as_published` (verbatim, e.g. initials), `orcid` (nullable, `https://orcid.org/…`), `affiliation_names`. Order is a fact of this desk; person identity is TitleIndex's.
- **VersionRelation** — a directed link between two DOIs in this index: `from_doi`, `to_doi`, `relation_type`, `asserted_by`, `evidence_note`, `recorded_at`, `status`. `relation_type` closed set from Crossref `relation` keys: `is-preprint-of`, `has-preprint`, `is-version-of`, `is-same-as`; `asserted_by` ∈ {`publisher`, `aggregator`} (Crossref's asserted-by values). One relation per direction per DOI pair; a preprint and its published version remain two records — never merged or substituted.
- **IndexDraft** — unsent staged article record (`draft_id`, `draft_fields`, `based_on_article_id`, `updated_at`). No DOI becomes resolvable and no `article_id` is minted until it is registered; a mistyped DOI, date or author order is discarded here.
- **IndexCheck** — the handoff artifact of a comparison read: `index_check_ref`, `doi` (as supplied and normalized), `article_id`, `version_cited` (published version of record / preprint / other version), `related_published_doi` (nullable), `held_facts` (echo of the librarian's supplied title, year, author order, publisher, venue, `edition_id`, `isbn_as_held` — opaque, not verified), `comparisons` (per-field rows), `overall_standing`, `disagreement_count`, `index_currency_as_of`, `checked_at` (instant + America/Chicago local), `checked_by`, `status` (issued / voided), `void_reason_code`, `replaced_by_index_check_ref`. Immutable once issued.
- **IndexEvent** — append-only audit (`event_id`, `event_type`, `article_id`, `doi`, `index_check_ref`, `at`, `actor`, `reason_code`, `note`, `changed_fields`, `prior_values`).

4. **Tools** (capabilities; Draft settles final names, signatures, defaults and envelopes)

Discovery / inputs
- **Search the index** — free-text title words, author surname/given, venue code or ISSN, year, publication type, include-retired; paginated with a total. Source model: Crossref `/works?query.bibliographic=…&filter=…&rows=&offset=` with `total-results` / `items-per-page` / `offset`. Needed to go from a citation held without a DOI to a DOI.
- **Resolve a DOI as held** — normalizes and looks up one DOI string exactly as the librarian holds it; returns the headline published facts or an explicit not-found / retired / superseded answer naming the surviving DOI. Refuses ISBN, ISSN or study-registration values, naming the owning desk (shared fact: DOI, ISBN and registration identifiers are distinct).
- **Validate a DOI** — syntax and check before any write: must match `10.<4–9 digit registrant>/<suffix>`, no whitespace, case-insensitive; reports whether the value already exists in the index; refuses an ISBN-13/ISBN-10, ISSN or NCT/EudraCT-shaped identifier with the desk that owns it. Prevents a mistyped identifier becoming a record.
- **Read one article record** — full published record including all typed dates with precision, ordered authors with `sequence` and ORCID, abstract text, version relations, revision history, and any retirement/supersession.
- **Reference data read** — closed catalogs (publication types, relation types, date types, date precisions, author sequences, check fields and statuses, correction/retire/void reason codes, venues with ISSNs), the index clock, and the index currency date.

Index maintenance (writes)
- **Save index draft** / **Discard index draft** — stage or throw away an unsent record; discard requires a reason and consumes no DOI or identifier.
- **Register article record** — from a draft, mints `article_id` and makes the DOI resolvable. Preconditions: valid DOI not already active, at least one typed date, ordered author list, publication type and venue. Effects: revision 1, `indexed_at` stamped, event appended. Refusals: duplicate active DOI; DOI already retired (must reinstate by a new record only with the retired record named); missing venue/ISSN; malformed ORCID or ISSN.
- **Correct article record** — append-only repair of any published fact (title, venue, publisher, dates and their precision, author order/names/ORCIDs, abstract, volume/issue/pages) with `reason_code` and note; increments `revision_number` and preserves prior values. A DOI change is *not* a correction — it is a retirement plus a new record (DOII identity is permanent).
- **Record version relation** — links two existing DOIs with a relation type and `asserted_by` + evidence note. Refusals: unknown DOI, self-link, duplicate relation, or a relation that would make one DOI the preprint of two different published DOIs.
- **Retire article record** — terminal status with `reason_code` (recorded in error, wrong DOI, duplicate, not the published version) and optional `superseded_by_doi`; record and audit stay readable; later resolve returns the retired answer plus the surviving DOI.
- **List articles** / **List index events** — filtered readback (status, venue, year, DOI prefix; event type/date window) so the editor can show what was indexed or corrected and when.

Handoff read (the member's distinctive operation)
- **Compare with edition record** — inputs: DOI as held, plus the library's held facts (title as held, publication year as held, printed author order as held, publisher as held, venue as held, `edition_id`, `isbn_as_held`). Effects: produces and **records** an IndexCheck with `index_check_ref`, per-field comparisons, `overall_standing`, the index currency date and `checked_at`. Refusals: DOI unknown/retired (return the surviving DOI); no held facts supplied (nothing to compare — refuse rather than echo the record). It never writes to TitleIndex, never verifies the ISBN, and never resolves the disagreement.
- **Read index check** — readback of one check: the held facts compared, each comparison row, standing, as-of and currency date, void state and any replacement.
- **Void index check** — retires a check built on wrong held facts (wrong edition_id, wrong year transcribed, wrong DOI supplied) with a reason and optional pointer to the replacement check; the voided check stays readable and its as-of facts are never rewritten.

5. **State & Rules**

- **Identity.** One active ArticleRecord per normalized DOI; DOIs compare case-insensitively (DOI Handbook, ISO 26324). A DOI never changes by correction: a wrong DOI is retired with `reason_code = wrong_doi` and the correct DOI registered separately, with `superseded_by_doi` naming it.
- **Two records, two desks.** ScholarIndex answers for the published record only. `edition_id`/`isbn_as_held` arrive from TitleIndex as opaque references; ScholarIndex does not validate an ISBN, mint an edition identifier, or return a shelfmark. It reports author names and ORCIDs as published; it does not resolve name variants to person identifiers (TitleIndex) and cannot contradict a resolved person identifier — where the held author order and the published order differ, both are reported.
- **Disagreement is a recorded fact, not an error.** `compare_with_edition_record` emits one row per check field with `status` ∈ {AGREE, DISAGREE, NOT_COMPARABLE, NOT_SUPPLIED}, held value, published value, and for `publication_year` a `matched_date_type` ∈ {`published-online`, `published-print`, `issued`, `none`}. A held year equal to the online date but not the print date is reported as a **version difference** (online-first vs issue printing), not as an error and not silently reconciled. `overall_standing` ∈ {AGREE, DISAGREE, PARTIAL, NOT_COMPARABLE}.
- **Version of record.** A preprint is a distinct record with its own DOI (arXiv: `10.48550/arXiv.…`). A check run on a preprint DOI returns `version_cited = preprint` and names `related_published_doi` via `is-preprint-of`; it never substitutes the published DOI silently and never treats the preprint's date as the published date. If no relation is recorded, the check reports `version_cited = other_version` and `related_published_doi = null` — an unverifiable version relation is a note, not an invention.
- **As-of semantics and immutability.** Each check pins `checked_at` (instant, displayed America/Chicago) and `index_currency_as_of` (opening currency 2026-07-17, advanced only when records are indexed). A later `correct_article_record`, `record_version_relation` or retirement does **not** alter an issued check; the librarian must run a new check and RequestDesk issues a new numbered bibliography version — versions are superseded, never edited (shared fact).
- **Mistaken inputs and unsent work.** Wrong held facts → void the check and re-run (no in-place edit). Mistyped DOI → `validate_doi` refusal before registration, or retirement after. Wrong date/author order/venue transcribed from a publisher page → `correct_article_record` append-only, which is a new fact for the next check, not a retroactive fix to a prior check. Unsent drafts are discarded with a reason and are invisible to search, resolve and compare.
- **Out of scope, explicitly.** Retraction, expression of concern, correction notices and their effective dates are ErrataDesk's; ScholarIndex must not answer "is this citation current". Locator/checksum facts are FullTextShelf's; protocol version and registration date are StudyRegistry's. A missing fact is reported as unavailable for this desk, not filled in.
- **Temporal/office context (shared facts).** America/Chicago, CDT, UTC−5; default `current_time` = 2026-07-20T15:00:00Z = 10:00 local, Monday. Reference desk 09:00–17:00 Mon–Fri; requests filed by 16:00 local are worked same day. Treat these as display/context facts for `checked_at` and same-day working; the brief does not require ScholarIndex to refuse out-of-hours reads — Draft should not invent a clock-skew or future-date tolerance.
- **Unknowns left to Draft.** Whether index currency is a single desk-wide date or per-venue; whether an IndexCheck may be issued for a retired record (recommended: no, return the surviving DOI); exact normalisation of titles for comparison (recommended: compare on punctuation-and-case-folded primary title, and report subtitle differences as a note rather than a mismatch).

6. **Reference Data**

Venues (lookup; illustrative — ISSNs are check-digit valid per ISO 3297 but are simulation values, not verified against the ISSN Portal):

| venue_code | title | publisher | issn_print | issn_online | venue_type |
|---|---|---|---|---|---|
| ARGH | Ashbury Review of Great Lakes History | Marston Scholarly Press | 2770-4416 | 2770-4424 (illustrative) | journal |
| MAS | Midwestern Archival Studies | Calder University Press | 2688-3090 | — | journal |
| CULP-HIST | Calder Studies in Regional History (series) | Calder University Press | — | — | book-series |

Closed catalogs the editor must choose from (each needed by a specific write):
- `publication_type` (Crossref `type` subset): `journal-article`, `proceedings-article`, `book-chapter`, `posted-content` (preprint), `book`. Needed by register/correct and by `version_cited` derivation.
- `relation_type`: `is-preprint-of`, `has-preprint`, `is-version-of`, `is-same-as` (Crossref `relation` keys). Needed by `record_version_relation` and by the preprint branch of the check.
- `asserted_by`: `publisher`, `aggregator` (Crossref asserted-by). Needed by `record_version_relation`.
- `date_type`: `published-online`, `published-print`, `issued`; `date_precision`: `year`, `year-month`, `year-month-day` (Crossref `date-parts` cardinality). Needed by register and by the year comparison.
- `author_sequence`: `first`, `additional` (Crossref `sequence`). Needed to derive `position` and to explain a first-author difference.
- Check fields: `title`, `venue`, `publisher`, `publication_year`, `author_order`, `author_count`; statuses AGREE / DISAGREE / NOT_COMPARABLE / NOT_SUPPLIED; `overall_standing` AGREE / DISAGREE / PARTIAL / NOT_COMPARABLE; `version_cited` published version of record / preprint / other version.
- `reason_code` sets: corrections (`publisher_metadata_correction`, `publication_date_corrected`, `author_order_corrected`, `author_name_corrected`, `orcid_added`, `venue_corrected`, `title_corrected`, `abstract_corrected`, `typo`); retirements (`recorded_in_error`, `wrong_doi`, `duplicate`, `not_the_published_version`); check voids (`wrong_held_facts`, `wrong_edition_reference`, `wrong_doi_supplied`, `superseded_by_newer_check`).

Prerequisite records (opening state — scenario choice for Draft, values illustrative): the index is current through **2026-07-17** and holds a small set of already-indexed articles the review chapter cites, at least one of which carries `published-online` 2025-11-04 and `published-print` 2026-04 with a two-author list (`first` = Marisol Okonkwo with ORCID, `additional` = Daniel Okonkwo) and a recorded `is-preprint-of` relation to a `10.48550/arXiv.…` DOI — that is the shape that makes a year disagreement and an author-list ambiguity checkable. One unsent draft for a newly cited article may sit unregistered. Seeded records are a starting set, not a closed catalogue: the editor registers further records through the normal workflow, and nothing in the opening state constitutes a verification or a bibliography.

7. **Response Examples**

Verified source shape — Crossref `GET /works/{doi}` (schema `message-version` 1.0.0; DOI, title/container-title arrays, typed dates with `date-parts` precision, `author[].sequence`, JATS `abstract`, `relation` map are all documented Crossref fields). The DOI and article below are **illustrative values in valid DOI syntax, not registered DOIs**:

```json
{"status":"ok","message-type":"work","message-version":"1.0.0",
 "message":{
  "DOI":"10.1234/example.2026.0211",
  "type":"journal-article",
  "title":["Shoreline Labor and the Great Lakes Timber Trade, 1880-1915"],
  "container-title":["Ashbury Review of Great Lakes History"],
  "publisher":"Marston Scholarly Press",
  "ISSN":["2770-4416"],
  "ISSN-type":[{"value":"2770-4416","type":"print"}],
  "issued":{"date-parts":[[2026]]},
  "published-online":{"date-parts":[[2025,11,4]]},
  "published-print":{"date-parts":[[2026,4]]},
  "volume":"42","issue":"2","page":"211-238",
  "author":[
    {"given":"Marisol","family":"Okonkwo","sequence":"first",
     "ORCID":"https://orcid.org/0000-0002-1825-0097",
     "affiliation":[{"name":"Calder University"}]},
    {"given":"Daniel","family":"Okonkwo","sequence":"additional","affiliation":[]}],
  "abstract":"<jats:p>Abstract text …</jats:p>",
  "relation":{"is-preprint-of":[
     {"id":"10.48550/arXiv.2503.01122","id-type":"doi","asserted-by":"publisher"}]},
  "language":"en","subject":["History"],
  "reference-count":58,"is-referenced-by-count":3}}
```

Verified source shape — Crossref search list (`/works?query.bibliographic=…`), trimmed:

```json
{"status":"ok","message-type":"work-list","message-version":"1.0.0",
 "message":{"total-results":2,"items-per-page":20,"offset":0,
  "items":[{"DOI":"10.1234/example.2026.0211",
            "title":["Shoreline Labor and the Great Lakes Timber Trade, 1880-1915"],
            "container-title":["Ashbury Review of Great Lakes History"],
            "issued":{"date-parts":[[2026]]},
            "author":[{"given":"Marisol","family":"Okonkwo","sequence":"first"},
                      {"given":"Daniel","family":"Okonkwo","sequence":"additional"}]}]}}
```

Documented Crossref error shape for an unknown DOI — `{"status":"error","message":"Resource not found."}` with HTTP 404; treat the exact message text as reported rather than guaranteed.

Documented-but-excluded: Crossref also carries `update-to` / `updated-by` (correction, retraction, expression-of-concern relations). This member deliberately does **not** surface them; ErrataDesk answers correction standing, and adding them here would duplicate that desk.

Unverified / left to Draft: ScholarIndex's own JSON for resolve, article record, index check and event list is a **local** envelope — no vendor API is being reproduced for those. Preserve only the established business fields above: `index_check_ref`, per-field `held_value` / `published_value` / `status`, `publication_year.matched_date_type`, `version_cited`, `related_published_doi`, `index_currency_as_of`, `checked_at` with America/Chicago local display, `overall_standing`, and the void/replacement link. Errors must distinguish: invalid identifier syntax (with owning desk named), not found, retired/superseded, duplicate DOI, no held facts supplied, and out-of-scope fact requested.