## 1. Direction

**FullTextShelf** — the repository curator's file-version and locator desk at Marston Library: it turns "p. 214 of some PDF" into a locator bound to one named, checksummed file version, and withdraws versions so those locators stop resolving and must be re-located. It fills the gap between the bibliographic/index/registry desks (which say *what* a work is) and the evidence request (which needs *where in a named file* the claim sits).

## 2. Overview

The operator is the repository curator at Marston Library, Calder University, Ashbury, Wisconsin, working the reference desk's evidence-request queue on Monday 20 July 2026 (America/Chicago; `initial_time` 2026-07-20T15:00:00Z = 10:00 CDT, desk open, before the 16:00 same-day cut-off). Two connected workflows:

1. **Locate-and-issue.** The librarian arrives with a citation the reader holds and a target hint ("p. 214", "section 4.2", "main.tex lines 112–148"). The curator finds the held deposit, picks the exact file version the claim rests on, validates the target against that version's recorded structure, and issues a locator reference bound to that version and its SHA-256 checksum. The locator reference plus checksum is the whole handoff; the curator returns a *locator, not the text*.
2. **Withdraw-and-relocate.** When a file version is withdrawn (depositor request, replacement, rights restriction, a correction notice the corrections librarian supplies, corrupt deposit), every locator bound to it stops resolving. The curator re-locates the same claim against the current version and issues a replacement locator carrying the new checksum, leaving the old locator reading as unresolved with a pointer to its replacement.

Scope and exclusions: FullTextShelf does **not** own correction standing, retraction or supersession of the *work* (ErrataDesk); does not assert DOI, ISBN or study-registration identifiers (ScholarIndex, TitleIndex, StudyRegistry — it only *matches* a value the librarian supplies); does not assemble or version the bibliography (RequestDesk); does not expose a reader view (ReadingRoom); does not extract, quote or summarise passage text; does not judge whether a passage supports a claim. Shelfmarks/accessions are internal, as with TitleIndex holdings.

**Research limitation:** this run had no search or extract tools. The specification facts below are stated from knowledge of the named primary documents, not from pages fetched today. Items I could not confirm are marked **unverified** and should be re-checked by Draft/Code before being relied on; nothing here substitutes an invented endpoint for an unverified one.

## 3. Entities

Shared record definitions — each fact appears once here; the tools section refers back to them.

**Deposit** (the repository object the library holds; curator-owned)
- Purpose: the thing a locator points into. One deposit per held object, independent of how many identifiers point at it.
- Fields: internal deposit reference (never published, like a shelfmark); title as deposited; object kind (closed catalogue below); holding accession (internal); linked identifiers (see below); current (head) version number; deposit status `ACTIVE | RETIRED`; first-deposited and last-updated instants in America/Chicago; a short curator note.
- Relationships: 1..n FileVersions; 0..n Locators; 0..n LinkedIdentifiers.
- Constraint: retiring a deposit does not delete it and does not by itself resolve or unresolve locators; withdrawing the *versions* is what stops resolution.

**LinkedIdentifier** (recorded on a Deposit)
- Fields: scheme in the closed set `DOI | ISBN | STUDY_REGISTRATION`; value (opaque string, matched exactly, no normalisation beyond trimming); the desk that supplied it (`SCHOLAR_INDEX | TITLE_INDEX | STUDY_REGISTRY | READER_CITATION`) as provenance only.
- Rule: the three schemes are distinct and are never substituted for one another (shared fact). FullTextShelf does not validate an identifier's correctness — it records who supplied it and matches on (scheme, value). A mis-keyed identifier is corrected by replacing the LinkedIdentifier record with an audit event; it never silently rewrites the deposit.
- Rule: one deposit may carry several identifiers of different schemes (a published article with both a DOI and a library ISBN); a search must state the scheme.

**FileVersion** (numbered, immutable)
- Purpose: the exact bytes a claim rests on. Versions are numbered from 1, monotonic, never edited, never renumbered.
- Fields: deposit reference; version number; file name; media type; byte size; **checksum** `{algorithm: SHA-256, value}` (lowercase hex, 64 chars — see Reference Data); deposited-at instant (America/Chicago + UTC); depositor; status `ACTIVE | SUPERSEDED | WITHDRAWN`; supersedes (previous version number); withdrawal record when withdrawn; structural facts listed below.
- Structural facts, recorded at deposit and part of the version (they are what a target is validated against):
  - PDF/encyclopedia: **page count** (1-based physical page index of the file, per the PDF page tree).
  - Encyclopedia volume: an ordered list of **SectionEntry** `{anchor_id, heading, ordinal, parent_anchor?}`.
  - LaTeX bundle: an ordered list of **BundleFile** `{path, media type, line_count, byte_size}`.
- Immutability: content bytes never change. A corrected file is a **new version**, never an overwrite (OCFL's version model; DSpace item versioning). Supersession is a status change on the old version, not a deletion: a SUPERSEDED version's locators keep resolving.

**Locator** (the issued, citable reference)
- Purpose: the single handoff value RequestDesk cites. Bound to exactly one FileVersion and to that version's checksum as issued.
- Fields: locator reference (unique, issued by FullTextShelf, opaque); deposit reference; version number; checksum copied at issue time; locator type (closed set below); target; `target_label` (curator-facing descriptor: printed folio for a PDF page, heading text for a section, file path for a LaTeX range); issued-at instant (America/Chicago + UTC); status `RESOLVING | UNRESOLVED | VOID`; unresolved/void reason; `replaces_locator_ref` / `replaced_by_locator_ref`; the reader request reference when the librarian supplies one (traceability only — FullTextShelf asserts nothing about case state).
- Target by type:
  - `PDF_PAGE`: `{page: integer ≥ 1}` — the **physical** page index in the file, matching RFC 8118 `#page=` semantics; plus optional `named_destination` (RFC 8118 `#nameddest=`).
  - `SECTION_ANCHOR`: `{anchor_id: string}` — must be one of the version's SectionEntry anchors.
  - `LATEX_LINE_RANGE`: `{file_path: string, start_line: integer ≥ 1, end_line: integer ≥ start_line}` — 1-based, inclusive, matching RFC 5147 `#line=start,end` semantics.
- Rule: an issued locator is immutable. A wrong target is voided and re-issued under a new reference; a withdrawn version produces a re-located replacement. Nothing is edited in place — consistent with the shared rule that issued bibliography versions are superseded, not edited.

**VersionEvent** (append-only audit)
- `{event_id, deposit_ref, version_number?, locator_ref?, event_type, at, actor, reason_code?, cited_notice_ref?, note}`. Event types at minimum: DEPOSIT_REGISTERED, VERSION_RECORDED, VERSION_METADATA_CORRECTED, VERSION_WITHDRAWN, WITHDRAWAL_VOIDED, LOCATOR_ISSUED, LOCATOR_VOIDED, LOCATOR_RELOCATED, CHECKSUM_VERIFIED, DEPOSIT_RETIRED.

All local ID allocation, JSON key naming, pagination envelopes and response wrappers are Draft's choices.

## 4. Tools (capabilities; Draft settles names, signatures, defaults and envelopes)

Grounding note: this is a curator's desk, not a vendor product surface. The capability semantics below are drawn from DSpace 7's bitstream/version model (checksum, size, media type, bundle, numbered item versions), OCFL 1.1's immutable numbered object versions with a digest algorithm, and the fragment/selector specifications in Reference Data. Where I name a source operation it is the *semantic* source, not a claim that the source endpoint is being reproduced verbatim.

**Discovery (needed before anything can be issued)**
- *Search deposits* — by title words, depositor, object kind, or status; returns deposit references with kind, head version and version count. Necessary because the librarian may arrive with only the citation as held.
- *Find deposit by identifier* — exact match on (scheme, value) against LinkedIdentifier. The librarian supplies the DOI from ScholarIndex, the ISBN/edition from TitleIndex, or the registration identifier from StudyRegistry; FullTextShelf only matches and reports which deposit carries it. Refusal: unknown value → empty result, never a "closest match" and never a cross-scheme fallback.
- *Read deposit* — deposit header, linked identifiers with supplying desk, version list with statuses, checksums and structural counts. Must not expose the accession as though it were a citable identifier; the curator may read it, the bibliography never carries it.
- *Read file version* — one version: media type, size, checksum, status, structural counts, supersession link, withdrawal record. Refusal path: a RETIRED deposit's versions remain readable.
- *Read version structure* — the section list (anchor ids and headings) for encyclopedia volumes, or the bundle file list with line counts for LaTeX bundles. Required to validate a SECTION_ANCHOR or LATEX_LINE_RANGE target; without it the curator cannot tell "section 4.2" from "section 4.2 of the 2019 printing".

**Locator lifecycle (the core)**
- *Preview locator target* — validate a candidate (version, type, target) against that version's structure and return the resolved descriptor (page label, heading, file and line range) **without** minting a reference. This is the "unsent draft" analogue: nothing is citable until issued. Refusals: page > page count; anchor not in this version; file not in bundle; `start_line` > `end_line` or `end_line` > `line_count`; version withdrawn; deposit retired.
- *Issue locator* — preconditions: deposit ACTIVE (not RETIRED); version exists and is not WITHDRAWN; target validates; the librarian has stated the request reference (optional) and the target type. Effects: allocate a locator reference, copy the version's current checksum into the locator, record LOCATOR_ISSUED, return reference + version + checksum + descriptor. Refusal: issuing against a WITHDRAWN version — the curator must pick the current version or re-locate.
- *Read locator* — full readback: reference, deposit, version, checksum at issue, type, descriptor, status, issued-at, unresolved/void reason, replacement link. This is the value RequestDesk cites; it must be stable across reads.
- *List locators* — filtered by deposit, version, status or request reference, so the curator can see which locators a withdrawal would break *before* withdrawing.
- *Void locator* — for a locator issued against the wrong target, wrong version, or a mis-keyed identifier. Effect: status VOID, reason code, LOCATOR_VOIDED; the locator stops resolving; a replacement is issued under a new reference with `replaces_locator_ref`. The voided locator stays readable.
- *Relocate locator* — the post-withdrawal recovery path. Inputs: the existing (now UNRESOLVED) locator, a target version, and the curator's new target validated against that version. Effects: new locator reference with the new checksum, old locator's `replaced_by_locator_ref` set, LOCATOR_RELOCATED recorded. Refusal: new target fails validation → no locator is minted and the old one stays unresolved (the honest state, not a silent repair).

**Version deposit and integrity**
- *Register deposit* — create a deposit with title, object kind, optional linked identifiers (scheme + value + supplying desk), and note. Must not fabricate an identifier: only values the librarian supplies, with provenance.
- *Record file version* — add version n+1 (or v1) with file name, media type, size, checksum, structural facts (page count / sections / bundle files), depositor. Effects: previous version becomes SUPERSEDED (its locators keep resolving); head moves. Refusal: duplicate version number; checksum failing the format rule; structural facts missing for the declared kind; an attempt to overwrite an existing version.
- *Verify version checksum* — recompute the stored file's digest and compare with the recorded value, record CHECKSUM_VERIFIED with the observed value and instant. Effects on mismatch: the version is flagged as failing verification and the curator must withdraw or replace it; the report never rewrites the recorded checksum.
- *Correct version metadata* — narrow correction for keying errors only (checksum typed wrong, page count wrong, line count wrong) with a mandatory reason; records VERSION_METADATA_CORRECTED with before/after. Rule: correcting a **checksum** keying error voids every locator issued against the wrong value (they must be re-issued against the same version and target with the corrected checksum); correcting a **structural** count does not by itself void locators but must be surfaced to the curator for re-validation. This capability must not be able to change bytes or media type.

**Withdrawal and terminal paths**
- *Withdraw file version* — inputs: version, reason code from the closed catalogue, effective instant (defaults to now, America/Chicago), and, for a correction-driven withdrawal, the corrections librarian's notice reference. Effects: status WITHDRAWN; every RESOLVING locator bound to it becomes UNRESOLVED with the withdrawal as reason; VERSION_WITHDRAWN recorded. Refusal: withdrawing the only ACTIVE version without an explicit confirmation of the consequence (the deposit becomes unlocatable until a replacement version is recorded); withdrawing an already-withdrawn version.
- *Void withdrawal* — the mistaken-withdrawal correction path: restore the version to its prior status (ACTIVE or SUPERSEDED) with a reason, which restores its locators to RESOLVING. It does **not** delete the original withdrawal event.
- *Retire deposit* — terminal: no new versions or locators may be recorded, existing locators keep their current resolution state, history stays readable. Optional for the core workflow; Draft may drop it if the budget is tight.

Not required and deliberately excluded: byte-serving or text-extraction tools (the curator returns locators, not text), any tool that reads or edits correction standing, and any tool that assembles bibliography entries.

## 5. State & Rules

**Version lifecycle.** Recorded → ACTIVE (head) → SUPERSEDED when a later version is recorded → WITHDRAWN (terminal unless the withdrawal is voided). ACTIVE and SUPERSEDED versions are locatable; WITHDRAWN versions are not. A version is never edited, renumbered or deleted; a corrected file is always a new version. This follows OCFL 1.1's model of immutable numbered object versions under a declared digest algorithm and DSpace's model of a bitstream carrying a checksum and a numbered item version. *Sourced; the specific status names are a simulator choice.*

**Locator lifecycle.** Preview (uncitable) → RESOLVING on issue → UNRESOLVED if the bound version is withdrawn or its checksum keying is corrected, or VOID if the curator voids it. Both UNRESOLVED and VOID are non-citable and both may carry a `replaced_by_locator_ref`. A locator never changes its deposit, version, checksum or target after issue; correction is void-and-reissue or relocate. *Simulator choice, aligned to the shared "numbered, superseded, not edited" rule.*

**Validation rules (each stated once, applied by preview and issue).**
- `PDF_PAGE`: 1 ≤ page ≤ the version's page count. The page index is the **physical** page of the file (RFC 8118 `page=`), not the printed folio; the printed folio goes in `target_label`. This is the rule that turns the reader's "p. 214" into a checkable page of a named revision, and the rule that catches the common off-by-front-matter error.
- `SECTION_ANCHOR`: the anchor must exist in *this version's* section list. An anchor present in v1 but dropped in v2 fails on v2 and forces a re-location.
- `LATEX_LINE_RANGE`: the file path must exist in *this version's* bundle file list; 1 ≤ start_line ≤ end_line ≤ that file's line_count.
- The checksum recorded on the locator is the version's checksum at issue time and is reported with the locator; a locator whose stored checksum no longer matches the version's recorded checksum (only possible after a metadata correction) is treated as needing re-issue.

**Withdrawal and its effect on locators.** Withdrawal is the only event that makes a previously issued locator stop resolving. It carries a reason code, an effective instant and, where a correction drove it, the notice reference supplied by the corrections librarian. FullTextShelf records the *fact* of withdrawal and the cited notice; it never states whether the correction applies to the work or to the file — that standing is ErrataDesk's. This matches Fedora's tombstone semantics (a deleted resource's identifier returns `410 Gone` while the tombstone keeps the identity) and DSpace's withdrawn-item tombstone: the identifier keeps resolving as a *record*, but no longer as content. *Sourced semantics; the resolution flag on the locator is the simulator's expression of it.*

**Time.** Every recorded instant carries an America/Chicago local rendering and the UTC instant; `initial_time` is 2026-07-20T15:00:00Z (10:00 CDT). Withdrawal effective instants are explicit and may be back-dated only by the curator with a reason; a future-dated withdrawal is a legitimate future attribute and takes effect then, so locators bound to that version resolve until the effective instant. No clock skew or early-processing tolerance is invented. The reference desk's 16:00 same-day rule belongs to RequestDesk; FullTextShelf only supplies a truthful `issued_at`.

**Mistake and correction coverage.**
- Wrong page / wrong section / wrong line range → void locator, re-issue (new reference).
- Wrong version chosen (the claim rests on the 2019 printing, not the 2021 file) → void locator, issue against the correct version with its checksum.
- Mis-keyed identifier on a deposit → replace the LinkedIdentifier with an audit event; the locator itself is unaffected, but the curator must re-confirm the deposit is the right object.
- Mis-keyed checksum or structural count → correct version metadata; checksum correction forces re-issue of the affected locators.
- Mistaken withdrawal → void withdrawal restores the version and its locators; the withdrawal event and the void event both remain in the trail.
- A previewed but never issued locator leaves no citable artifact.
- A version withdrawn and replaced → relocate; the old locator reads UNRESOLVED with a pointer to the new reference, and the new one carries the new checksum.

**Unverified / left to Draft.** Whether an ACTIVE→SUPERSEDED transition should also emit a curator notification; whether a deposit may hold more than one ACTIVE version at once (I assume exactly one head); the exact refusal payloads and error codes; whether relocation is allowed onto a SUPERSEDED (non-head) version — I would allow it only onto a non-withdrawn version and let Draft decide, since the workflow only ever requires the current version.

## 6. Reference Data

**Locator types (closed; the only three the shared workflow needs)**

| Type | Target shape | Fragment basis | Needed by |
|---|---|---|---|
| `PDF_PAGE` | `{page}` (+ optional `named_destination`) | RFC 8118 §5: `#page=214`, `#nameddest=chapter1` | The reader's "p. 214" claim; every article/PDF entry |
| `SECTION_ANCHOR` | `{anchor_id}` | URI fragment matched against an element id (RFC 3986 §3.5); EPUB CFI is the alternative if a volume is EPUB-packaged | Encyclopedia-volume entries |
| `LATEX_LINE_RANGE` | `{file_path, start_line, end_line}` | RFC 5147 `#line=112,148` (1-based, inclusive) | The LaTeX source bundle entry |

Note: RFC 5147 registers `line=`/`char=` for `text/plain`; applying it to a `.tex` file inside a ZIP/TAR bundle is a **local convention**, not a registered fragment space. Marked adaptation.

**Object kinds (closed):** `PUBLISHED_ARTICLE_PDF`, `ENCYCLOPEDIA_VOLUME`, `LATEX_SOURCE_BUNDLE`. Structural facts required: page count for the first two, section list for the volume, bundle file list with line counts for the bundle.

**Version status:** `ACTIVE`, `SUPERSEDED`, `WITHDRAWN`. **Locator status:** `RESOLVING`, `UNRESOLVED`, `VOID`.

**Withdrawal reason codes (closed):** `DEPOSITOR_REQUEST`, `REPLACED_BY_NEW_VERSION`, `RIGHTS_RESTRICTION`, `CORRECTION_NOTICE_CITED`, `FILE_CORRUPT_OR_INCOMPLETE`, `DEPOSIT_ERROR`. Only `CORRECTION_NOTICE_CITED` requires a cited notice reference.

**Identifier schemes (closed, from the shared facts):** `DOI`, `ISBN`, `STUDY_REGISTRATION` — distinct, never substituted.

**Checksum:** algorithm `SHA-256`; canonical value is the lowercase hex digest (64 chars), the form used by BagIt `manifest-sha256.txt` (RFC 8493) and OCFL's `sha256` digest. If a wire representation needs base64, the RFC 9530 `sha-256=:<base64>:` form is the alternative — pick one canonical form for stored records and mark the conversion.

**Representative prerequisite data (illustrative, not a fixture database; Draft seeds its own):**
- `PUBLISHED_ARTICLE_PDF` — "Hydrologic residence time in small Cascade streams", 268 pages, v2 ACTIVE (sha256 …), v1 SUPERSEDED, linked DOI supplied by `SCHOLAR_INDEX`.
- `ENCYCLOPEDIA_VOLUME` — "Encyclopedia of Cascade Ecology, vol. 2", sections `sec-4`, `sec-4.1`, `sec-4.2`, `sec-4.3`, `sec-5`; v1 ACTIVE.
- `LATEX_SOURCE_BUNDLE` — `residence-time-analysis`: `main.tex` (412 lines), `refs.bib` (88 lines), `sections/methods.tex` (196 lines); v1 ACTIVE.
- One deposit whose v1 is already WITHDRAWN before opening (holdings current through 2026-07-17) so the issue-against-withdrawn-version refusal is reachable without first performing a withdrawal — optional, Draft's choice.
- No locators exist for the reader's case at the start; nothing has been verified.

## 7. Response Examples

**Verified source shapes (abridged; from the named specifications, not fetched this run).**

DSpace 7 bitstream read — checksum, size and media type on the file record (DSpace 7 REST API, `/api/core/bitstreams/{uuid}`; algorithm is deployment-configured, MD5 in stock DSpace, so SHA-256 here is an adaptation):
```json
{
  "uuid": "8f0e…",
  "name": "article.pdf",
  "sizeBytes": 4213377,
  "contentType": "application/pdf",
  "checkSum": { "checkSumAlgorithm": "SHA-256", "value": "9f2c…64 hex chars…" }
}
```

OCFL 1.1 inventory version block — numbered immutable versions under a declared digest algorithm (abridged; consult OCFL 1.1 §3 for exact inventory semantics — **partially unverified** from memory):
```json
{ "id": "urn:marston:deposit-…", "type": "https://ocfl.io/1.1/spec/#inventory",
  "digestAlgorithm": "sha256", "head": "v2",
  "versions": { "v1": { "created": "2026-03-02T10:00:00Z", "state": { "9f2c…": ["article.pdf"] } },
                "v2": { "created": "2026-06-11T15:20:00Z", "state": { "1a44…": ["article.pdf"] } } } }
```

Digest on the wire (RFC 9530 Digest Fields):
```
Content-Digest: sha-256=:n/wC…=:
```

PDF page fragment (RFC 8118 §5):
```
article.pdf#page=214
article.pdf#page=214&zoom=100,0,0
```

Text line fragment (RFC 5147):
```
main.tex#line=112,148
```

Selector shape that binds a target to one source version (W3C Web Annotation Data Model, `FragmentSelector` with `source`, `value`, `conformsTo`, and `refinedBy` for nesting):
```json
{ "type": "FragmentSelector", "value": "page=214",
  "conformsTo": "http://tools.ietf.org/html/rfc8118" }
```

Withdrawn-identifier behaviour (Fedora API Specification, deleted resource → `410 Gone` with a tombstone retaining the identifier) is the external analogue of a locator whose status becomes UNRESOLVED.

**Not verified / left to Draft.** The local locator readback JSON, list pagination, refusal codes and audit-event payloads are Draft's to design; no vendor response envelope is being reproduced for them, and I found no public API specification for a "locator desk" of this shape, so none should be invented. Established business facts to carry into those shapes: locator reference; deposit reference; version number; the version's SHA-256 at issue; locator type from the closed set; the target descriptor; status with its reason; issued-at in America/Chicago and UTC; and the replacement link when one exists.

**Sources relied on (from knowledge; no fetch this run):** DSpace 7 REST API documentation (bitstreams, bundles, item versioning, withdrawn-item tombstone); OCFL 1.1 specification (numbered immutable versions, digest algorithm); BagIt, RFC 8493 (`manifest-sha256.txt`); RFC 9530 Digest Fields; RFC 8118 *The application/pdf Media Type* §5 (fragment identifiers); RFC 5147 *URI Fragment Identifiers for the text/plain Media Type*; RFC 3986 §3.5 (fragments); W3C Web Annotation Data Model (FragmentSelector, refinedBy, state); Fedora API Specification (tombstones, `410 Gone`); EPUB Canonical Fragment Identifier 1.1 (alternative for packaged volumes).