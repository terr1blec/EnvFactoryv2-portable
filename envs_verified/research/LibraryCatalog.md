## 1. Direction

**LibraryCatalog** — the Port Agnes Library reference librarian's bibliographic catalogue of record: works, person-authority records and ISBN-bearing editions, read like a public catalogue and edited like a staff console, supplying the stable work, author and edition identifiers the CityMuseum curator cites when testing an object attribution against a printed source. Supplied ecosystem member; no gap discovery performed.

## 2. Overview

One signed-in operator: the **reference librarian** of the Port Agnes Library local-history collection (Port Agnes, Minnesota; America/Chicago; opening clock 2026-07-20T14:00:00Z = Monday 09:00 CDT). Two connected workflows, both staff-driven:

1. **Citation resolution for attribution testing.** The curator arrives holding a citation as printed or as transcribed from an object file (author form, title, year, publisher, edition statement) and asks which work, which person and — decisively — *which edition* it is. The librarian resolves the citation, exposes same-surname ambiguity instead of guessing, confirms or corrects a held ISBN, and hands back `work_id`, `person_id`(s) and `edition_id` with the printed facts the label must name.
2. **Catalogue maintenance.** The local-history collection is staff-catalogued: a newly received or newly identified printed source is registered (authority record → work → edition), mis-keyed printed facts are corrected append-only, a name form printed on an object's file is added as a variant access point, duplicate person records are merged, and editions recorded in error or not actually held are withdrawn while their identifiers stay resolvable.

Scope boundary: LibraryCatalog holds **bibliographic** identity only. It does not hold museum objects, does not judge or revise an object's attribution (CollectionIndex owns that), does not hold the cited source document or its page/image anchors and citation checks (SourceArchive owns those), does not decide loans (LoanDesk), and does not approve selections, write labels or publish (SelectionDesk, ExhibitionDesk, GuidePress). No object numbers are stored here; the curator maps object → work/author/edition in SelectionDesk.

**Source basis and limitation.** There is no single vendor API for this member. The authoritative sources are bibliographic *standards*, and they are what this report relies on: LC's **MARC 21 Format for Bibliographic Data** and **MARC 21 Format for Authority Data** (Network Development and MARC Standards Office), **RDA: Resource Description and Access** (RDA Toolkit, 3R/official text), **ISBD (consolidated edition, 2011)** for area order, **IFLA Library Reference Model (2017)** / FRBR for the work–expression–manifestation–item split, **ISO 2108:2017** for ISBN, and the **Library of Congress Name Authority File (LCNAF)** for authorized/variant access points. Commercial and open-source ILS products (Koha, Ex Libris Alma, SirsiDynix Sierra) do expose OPAC and staff search, but their exact response envelopes are **not verified in this run**; no wire shapes are claimed. Field names, tool names, status catalogues and envelopes below are **simulator-local adaptations** of documented standards, and Draft settles them.

## 3. Entities

### AuthorPerson (authority record)
Purpose: the catalogue's single answer to "which person is this name form", so a maker's name on an object file resolves to exactly one person and a same-surname namesake does not contaminate an attribution test. Modelled on a MARC 21 Authority record for a personal name (heading 100, see-from tracings 400, see-also 500, source-data-found 670) and LCNAF practice.

- `person_id` — stable local authority control number; never reused, never re-minted on correction or merge. This is the author identifier handed to the curator.
- Authorized access point components: `surname`, `forenames`, `fuller_form_of_name` (MARC 100 $q), `dates_of_birth`, `dates_of_death` (MARC 100 $d), `title_or_other_designation` ($c), `numeral` ($n), and the assembled `authorized_form`.
- `variant_access_points[]` — each `{variant_form, variant_type_code, source_note}`; the see-from forms that let an initials form, earlier/married name, pseudonym or transliteration resolve to this person (MARC 400). A variant is added only with a source note.
- `identifiers[]` — `{scheme_code, value}`: LCCN, ISNI, ORCID, VIAF cluster; schemes are a closed vocabulary.
- `see_also_person_ids[]` (MARC 500), `affiliation_note`, `biographical_note`.
- `record_status` — `provisional | established | merged`; `merged_into_person_id`; `merged_from_person_ids[]`.
- Append-only `revisions[]` (revision_number, changed fields, prior values, reason_code, note, recorded_at) and `established_at` / `last_updated_at`.

### Work
Purpose: the abstract bibliographic identity that is stable across editions, so "the book the curator checked" is separable from "the copy and printing that was checked".

- `work_id` — stable work identifier; the second key handed downstream.
- `preferred_title`, `form_of_work_code` (closed vocabulary), `date_of_work` (original date of the work, not the printing date), `original_language_code`.
- `creator_links[]` — ordered `{order, person_id, relator_role_code, as_printed_name}`: authority-controlled attribution plus the printed form, so the label can name the source correctly and a re-assigned creator is traceable (MARC 100/700, RDA relationship designators).
- `subject_terms[]` (LCSH-style, with geographic subdivision such as `$z Minnesota`), `geographic_area_code` (MARC 043), `catalogue_note`, `status`, `revision_number`, `revisions[]`.

### Edition (manifestation)
Purpose: the record a held citation is matched against, and the unit that distinguishes the printing actually checked. Modelled on a MARC 21 Bibliographic record's ISBD areas.

- `edition_id` — stable edition identifier; the third key handed downstream and the one that makes "a later edition distinguished from the one checked" possible.
- `work_id` — link to the work; relinkable by correction.
- Title area: `title_proper` (245 $a), `statement_of_responsibility` (245 $c).
- Edition area: `edition_statement` (250 $a).
- Publication area: `place_of_publication`, `publisher`, `publication_date` (display string), `publication_date_precision` (`year | month | season | circa | unknown`), `publication_date_inferred` (bool, for bracketed/questionable dates), `publication_status_code` (MARC 008/06: single known date, multiple dates, questionable, unknown), `copyright_date`, `impression_or_printing_note`.
- `isbns[]` — `{isbn, form (isbn13|isbn10), status (valid | canceled_or_invalid), note}`; an edition may legitimately carry several ISBNs (different imprints/bindings), and a canceled ISBN is retained as 020 $z.
- `extent` (300 $a, e.g. `xii, 214 pages`), `dimensions`, `series_statement`, `language_code` (ISO 639-2/B three-letter), `general_notes[]`.
- `creators_as_printed[]` — ordered `{order, name_as_printed, relator_term}` (245 $c / 700 $e), retained separately from authority links because printed order and printed form are evidence.
- Holdings: `held_by_library` (bool) and `holdings[]` — `{call_number, location_code, copy_number, copy_note, lending_terms}`; local-history copies are `library_use_only`.
- `status` (`active | withdrawn`), `withdrawal` `{reason_code, note, withdrawn_at, replaced_by_edition_id}`, `revision_number`, append-only `revisions[]`.

### CatalogueDraft
Unsent staff state for a work, edition or person so a mistyped record is thrown away before any `work_id`, `edition_id` or `person_id` is minted: `draft_id`, `draft_type`, `draft_fields`, `based_on_id`, `created_at`, `updated_at`. Invisible to every search, resolution and public read.

### Deliberately not entities here
Objects, attributions, source documents, citation checks, loans, selections, labels, publications. Their keys (`object_number`, `attribution_version`, source revision/anchor, `loan_reference`, `selection_version`, `guide_version`) belong to the other members and must not be copied into these records.

## 4. Tools

Standards-derived requirements, preconditions, effects and refusals. Local names, argument names, defaults and envelopes are Draft's. Reads first (public-catalogue reads are the patron-facing half of this member), then staff writes.

**Discovery and resolution**
1. **Search the catalogue** (free-text and fielded across works, editions and authority records): inputs for query, title, author name as held, ISBN, year, `resource_kind`, `include_withdrawn`, paging. Returns brief records with `work_id` / `edition_id` / `person_id` so the operator can move to a full read. Withdrawn editions and provisional authority records are excluded unless explicitly requested (see State & Rules).
2. **Resolve a citation as held** — the core handoff operation. Inputs: `author_as_held`, `title_as_held`, `year_as_held`, `publisher_as_held`, `edition_statement_as_held`, optional `isbn_as_held`. Effect: returns ranked candidate matches, each with `work_id`, `edition_id`, resolved `person_ids`, edition date and printed creator order, plus a field-by-field comparison of the citation against the record and an explicit `match_basis`. **Refusal to guess:** when candidates disagree with the citation on any consequential field (year, publisher, edition statement, creator), the tool returns the disagreement rather than one silent pick; when the name as held matches more than one authority record it flags an authority conflict. This is the mechanism by which "the library record confirms or challenges the attribution" reaches the curator.
3. **Resolve a name alone** (`name_as_held`, `dates_as_held`, `fuller_form_as_held`, `affiliation_as_held`): returns the candidate `person_id`s with their distinguishing components, or the ambiguity, before the librarian records an author identifier for a maker whose title the curator does not yet have.
4. **Read a work** by `work_id`: preferred title, form, original date of the work, ordered authority-controlled creators with roles, subject terms, status, and the list of editions with their `edition_id`s — so the librarian can show the curator the edition set and let them name the printing checked.
5. **Read an edition** by `edition_id`: full current field set, printed-vs-authority creator comparison, ISBNs with statuses, holdings and lending terms, withdrawal facts and the append-only revision list — so a corrected year, publisher or ISBN can be shown as changed after the curator's earlier check.
6. **Read an author authority record** by `person_id`: authorized form, variants with source notes, identifiers, see-also links, merge and reinstatement history.
7. **Read a public catalogue entry** by `work_id` or `edition_id`: the public-safe projection — authorized headings, title, statement of responsibility, edition statement, imprint and date, ISBNs, call number, location and current availability text derived from the local-history room's opening hours — omitting internal holdings barcodes, acquisition/cost data, staff notes, provisional records and withdrawal evidence. This is the "public catalogue read" side of the member.
8. **Validate an identifier** (`identifier`): ISBN-10/ISBN-13 check-digit verification and normalisation, form detection, and a duplicate check against editions already in the catalogue; an ISBN belonging to a different edition is reported as such, not accepted. Non-ISBN identifiers (LCCN, ISNI, ORCID) are reported to the scheme's own desk rather than coerced into an ISBN.
9. **Read reference data**: every closed vocabulary the writing tools validate against, plus the console clock and the local-history room's opening context.

**Staff editing (append-only)**
10. **Establish an author** from access-point components: creates an `AuthorPerson` with `record_status` `provisional` or `established`, optional identifiers and see-also links, optional `reinstates_person_id` to re-establish a wrongly merged person as a separate record, and optional draft id. Refuses when an identical authorized access point already exists, naming the existing `person_id`.
11. **Add a name variant** to a person: `variant_form`, `variant_type_code`, `source_note`. Effect: the printed/held form now resolves to that one `person_id`. Refuses a variant identical to another person's authorized form without an evidence note.
12. **Correct an author record** (dates, fuller form, designation, authorized form, identifiers, notes, status): append-only; prior values preserved in `revisions`. Refuses to blank an authorized form.
13. **Merge author records** (`survivor_person_id`, `merged_person_id`, `reason_code`, `evidence_note`): the merged record keeps its identifiers and variants but gains `merged_into_person_id` and `record_status=merged`; resolution of its variants now returns the survivor. Refuses self-merge, refuses a merge into a non-survivor of an earlier merge (must name the root survivor), and refuses a merge whose life dates are demonstrably different without a documented resolution.
14. **Register a work**: preferred title, form of work, date of the work, language, ordered creator links (`person_id` + relator role), subject terms, note, optional draft id.
15. **Correct a work**: preferred title, form, date of work, ordered creator links — append-only, previous values preserved. Creator re-assignment must reference an existing `person_id`.
16. **Register an edition** under an existing work: printed facts in ISBD area order, ISBNs, extent, series, language, notes, printed creator order, `held_by_library` and holdings. Refuses an ISBN failing the ISO 2108 check digit; refuses an ISBN already attached to a *different* edition unless the operator records it as an additional/canceled ISBN of this edition; refuses a `publication_date` display string with no precision code.
17. **Correct an edition**: printed facts, ISBNs, printed creator order, work link, holdings, or reinstatement of an edition withdrawn in error. Append-only, prior values preserved. Refuses changes to `edition_id`; refuses silently editing a withdrawn edition without the explicit reinstate flag.
18. **Withdraw an edition** (`reason_code`, `note`, optional `replaced_by_edition_id`): duplicate record, recorded in error, not held, superseded by a later edition. The identifiers stay readable and resolvable, but the edition stops being offered as a citation candidate. Refuses a `replaced_by_edition_id` that is not an existing edition of the same work, or that is itself withdrawn.

*Optional pair if the tool budget allows (the draft-before-identity pattern used elsewhere in this ecosystem):* **save a catalogue draft** (work/edition/person, create or revise unsent state) and **discard a catalogue draft** with a stated reason so no identifier is consumed.

## 5. State & Rules

**Identity and versioning**
- Work identity is stable across editions; a new manifestation (different publisher, printing, revised contents) is a new `edition_id` under the same `work_id` (IFLA LRM / FRBR work–manifestation split). R1. A correction never changes `work_id`, `edition_id` or `person_id`; only a merge changes what a person identifier *resolves to*, and it does so by pointing at a survivor rather than deleting the merged record (MARC 21 Authority 5xx practice; LCNAF). R2.
- Corrections are append-only locally: MARC authority and bibliographic records are in practice replaced in place with a transaction log, so the retained-revision chain here is a **simulator choice**, not a vendor claim. R3.
- The exact field values a curator checked do not change retroactively: a correction adds a revision, and a later read shows current values plus the revision chain, so an earlier citation's values remain demonstrable (this is what supports "a changed attribution or withdrawn loan requires a traceable revision" upstream). R4.

**Name authority**
- One authority record per person; a surname shared by two people is two `person_id`s, never one undifferentiated record (LC/PCC practice discontinued new undifferentiated personal-name records; MARC 21 Authority differentiates by dates, fuller form and designation). R5.
- Variant access points are "see-from" forms and require a source note; they never override the authorized form used in a label. R6.
- Merges are evidence-backed and reversible only by re-establishing a separate record that cites the merge; a merged record's own identifiers and variants stay readable. R7.
- Provisional records are staff-only: they are excluded from the public catalogue read until established, because an unverified heading must not be presented to the public as an authorized access point. **Local policy choice.** R8.

**ISBN and identification**
- ISBN-13: 13 digits, prefix 978 or 979, check digit = (10 − (Σ alternating weights 1,3 over the first 12 digits mod 10)) mod 10. ISBN-10: weights 10…1, check = (11 − (Σ mod 11)) mod 11, remainder 10 printed as `X`. ISBN-13 replaced ISBN-10 from 2007-01-01; ISBN-10 is still recorded for pre-2007 books and normalised to its 978-equivalent for matching while the printed form is retained (ISO 2108:2017). R9.
- An ISBN identifies one product form of one manifestation; different editions/formats carry different ISBNs, and one edition may carry several (different imprints or bindings), with superseded/canceled ISBNs retained as invalid rather than deleted. Duplicate ISBN across two different editions is refused. R10.

**Publication dates**
- A printing's date is not the date of the work; both are recorded separately. Bracketed/questionable dates are recorded with an inferred flag and a precision code rather than being rounded to a confident year (MARC 008/06 publication-status codes; ISBD/RDA treatment of supplied dates). R11.
- Corrections never backdate `last_updated_at`; future-dated opening hours, freeze dates and exhibition dates are legitimate future attributes and are not processed early. R12.

**Resolution and matching**
- Match strength order is a **local policy**: ISBN (strongest) → author + title + year + publisher → title + year → title alone; each result states its `match_basis`. Conflicting consequential fields are returned, not reconciled. R13.
- Caller assertions cannot override the catalogue: a citation asserting an ISBN that fails the check digit, or an author form that resolves to no authority record, is reported as an exception for the librarian to fix — the tool never writes a record to make the curator's citation true. R14.
- Withdrawn editions and merged persons remain resolvable by their identifiers so an earlier citation can still be explained, but are excluded from default candidate lists. R15.

**Availability (public read)**
- Availability text derives from the local-history room's opening hours (Mon–Sat 10:00–17:00 local) and the copy's `library_use_only` lending term. At the opening clock — Monday 09:00 CDT, before the 10:00 opening — the public entry reads as closed until 10:00 that day. **Simulator-derived, grounded in the shared hours fact.** R16.

**Correction and terminal paths**
- Withdrawal covers: duplicate record, recorded in error, not held, superseded. It is not deletion: revisions, ISBNs and identifiers stay readable, and a wrongly withdrawn edition can be reinstated through correction. R17.
- Out of scope / unresolved: consolidating two duplicate *work* records. A mis-linked edition is repaired by correcting its `work_id`; how a work left with no editions is finally disposed of is left to Draft (candidate: a `no_longer_used` work status with no public projection) rather than inventing a merge-work operation. R18.
- Out of scope: object attribution decisions, source-document revision validity, loan standing, selection approval. If a source is reissued or an attribution revised, that is decided upstream; LibraryCatalog's contribution is only an accurate bibliographic record and a resolution that exposes what changed. R19.

## 6. Reference Data

Small, closed vocabularies the writing tools validate against and the reader needs to interpret a record. Representative entries only; full lists are Draft's.

| Vocabulary | Representative values | Needed by |
|---|---|---|
| `variant_type_code` | `earlier_name`, `later_name`, `married_name`, `pseudonym`, `initials_form`, `transliteration`, `fuller_form`, `variant_spelling` | add name variant; name resolution |
| `identifier_scheme_code` | `LCCN`, `ISBN13`, `ISBN10`, `ISNI`, `ORCID`, `VIAF`, `LCNAF_URI` | establish/correct author; validate identifier |
| `relator_role_code` | `author`, `editor`, `compiler`, `translator`, `illustrator`, `photographer`, `contributor` | work creator links; edition printed creators |
| `form_of_work_code` | `history`, `local_history`, `biography`, `catalogue`, `directory`, `atlas`, `guidebook`, `exhibition_catalogue`, `memoir` | register/correct work |
| `publication_date_precision` | `year`, `month`, `season`, `circa`, `unknown` | register/correct edition |
| `publication_status_code` | `single_known_date`, `multiple_dates`, `questionable`, `unknown`, `continuing` | register/correct edition |
| `language_code` (ISO 639-2/B) | `eng`, `ger`, `swe`, `nor`, `dan`, `fre` | work and edition |
| `location_code` / `lending_terms` | `local_history_room` / `library_use_only`; `main_stack` / `circulating` | holdings, public availability |
| `record_status` | `provisional`, `established`, `merged` | author authority, public projection |
| `reason_code` (corrections) | `mis_keyed_date`, `mis_keyed_isbn`, `wrong_publisher`, `wrong_creator_order`, `wrong_work_link`, `wrong_authorized_form`, `duplicate_record`, `not_held`, `reinstated_in_error` | correct/withdraw/merge |
| `match_basis` (resolution) | `isbn`, `author_title_year_publisher`, `title_year`, `title_only` | resolve citation |

**Prerequisite data (proposed opening fixture shape, not a database).** LibraryCatalog opens with a small, already-catalogued local-history collection sufficient for one reachable end-to-end case, aligned to the 2026-07-20T14:00:00Z clock. Suggested shape for Draft to finalise:

- One work about the port's waterfront trades with two editions in the collection — an original printing and a later revised printing with a different publisher and a different ISBN — so the curator must name the printing actually checked and a mis-keyed year or publisher is realistic.
- Two authority records sharing a surname (for example an initials-form boatbuilder and a forenames-form local historian), one carrying a variant access point that is *not* the form printed on an object file, so a variant must be added before the maker's name resolves.
- One edition flagged `held_by_library: false` or withdrawn as `not_held`, so the withdrawal and replacement path is exercisable.
- One provisional authority record, to demonstrate the staff-only rule.

Static lookup codes are seed data; the mutable records above arrive and change only through the normal tools in this console — never by silently importing another member's state.

## 7. Response Examples

**Verified source response shapes: not available.** No public vendor API specification for a bibliographic catalogue was verified in this run (no network access), and MARC 21 / RDA / ISO 2108 define *record content and field semantics*, not HTTP response bodies. ILS product APIs were not relied upon. Therefore no JSON envelopes are asserted here; record, list, paging and error JSON are left to Draft, which should build them from the field contracts in §3 and the rules in §5.

The following **standards field mapping** is the verified input to those local shapes (MARC 21 Bibliographic and Authority formats; ISBD area order; ISO 2108):

| Local field | Standard source |
|---|---|
| `authorized_form`, `surname`, `forenames`, `fuller_form_of_name`, `dates_of_birth`, `dates_of_death`, `title_or_other_designation` | MARC 21 Authority 100 $a $q $d $c |
| `variant_access_points[]` | MARC 21 Authority 400 (see-from tracing) |
| `see_also_person_ids[]` | MARC 21 Authority 500 |
| `title_proper`, `statement_of_responsibility` | MARC 21 Bibliographic 245 $a $c |
| `edition_statement` | 250 $a |
| `place_of_publication`, `publisher`, `publication_date`, `copyright_date` | 264 _1 $a $b $c (RDA) / 260 (AACR2) |
| `isbns[]`, canceled ISBNs retained | 020 $a / $z |
| `extent`, `dimensions` | 300 $a $c |
| `series_statement` | 490 / 830 |
| `general_notes[]` | 5xx |
| `geographic_area_code` | 043 $a |
| `subject_terms[]` | 650 with $z subdivision (LCSH) |
| `publication_status_code`, `language_code` | 008/06 and 008/35-37 fixed fields |
| `creators_as_printed[]`, `relator_role_code` | 700 $a $e / $4 (RDA relationship designators) |
| `call_number`, `location_code`, `copy_number` | MARC 21 Holdings 852 $h $i, 863 enumeration |

One consequential nullable/omitted distinction Draft must preserve: `publication_date` may be a display string while `publication_date_precision` and `publication_date_inferred` carry the uncertainty; an edition with no ISBN (pre-ISBN or privately printed local history) is a normal record with an empty `isbns` list, not an invalid one; `replaced_by_edition_id` and `merged_into_person_id` are omitted/null unless the withdrawal or merge actually occurred.