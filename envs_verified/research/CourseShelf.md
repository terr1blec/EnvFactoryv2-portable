## 1. Direction

**CourseShelf** — the merchandising coordinator's edition-and-adoption catalogue for the Larkspur College bookshop: works, editions keyed by printed ISBN-13, sellable NEW/USED/RENTAL variant offers in USD, and numbered FA26 course-adoption lines (required/optional, alternate-edition approval) that are the shop's only statement of *which edition and variant may be sold for a course*. It fills the ecosystem gap the other seven members all read from: nothing else may decide that a different edition "will do", and nothing else holds the catalogue of record.

## 2. Overview

CourseShelf is worked by one signed-in operator, the merchandising coordinator. Two connected workflows run in it: (a) **catalogue maintenance** — register a work, register each printed edition (4th and 3rd editions of *Cell Biology: Form and Function*), publish the per-variant USD prices, and correct printed facts append-only; and (b) **adoption issuance** — open the FA26 adoption line for BIOL 201 against the 4th edition, then issue numbered revisions when the instructor's requirement status or alternate-edition approval changes, including a recorded *refusal* of the 3rd edition so the buyer's reconciliation can name the two substituted copies as returned. The buyer's whole fall reorder push depends on the current adoption version and on a per-ISBN sellability answer.

**Source basis and limitation.** There is no public, verifiable vendor API for US campus-bookstore course-adoption records; Follett/B&N College/MBS-style adoption ("requisition") systems are not published as open specifications. CourseShelf therefore rests on three verifiable sources and is explicitly a simulator adaptation:

- **ISO 2108:2017 (ISBN)** and the *ISBN International Users' Manual* — 13-digit ISBN structure, five elements, prefix 978/979, alternating 1/3 weight check digit, and ISBN‑10→ISBN‑13 conversion by prefixing 978 and recomputing the check digit. This governs edition identity by printed ISBN-13.
- **ONIX for Books 3.0 (EDItEUR)** — the published product-information message and its code lists: product identifiers (`ProductIDType` 15 = ISBN‑13), `EditionNumber`/`EditionStatement`, `ProductForm`, publisher/publishing date, and `Price`/`PriceAmount`/`CurrencyCode` with ISO 4217 USD. ONIX is a *publisher* product-price message and has no NEW/USED/RENTAL reseller variants, so the store's three sellable variants and their prices are a **store-local model**, not an ONIX structure.
- **20 U.S.C. §1015b (Higher Education Opportunity Act, 2008, "Textbook information")** — institutions must disclose, to the maximum extent practicable, the ISBN and retail price of required and recommended materials in course listings, and publishers must supply price and revision/edition information to institutions. This is the business basis for an adoption line carrying requirement status + ISBN + retail price + edition/revision identity, and for a coordinator (not the buyer) owning it.

**Scope and exclusions.** In scope: works, editions, per-variant USD offers, numbered adoption lines/versions, alternate-edition decisions, withdrawal, drafts, ISBN verification and per-course sellability answers. Out of scope by charter: stock, receipts, purchase orders, holds, orders, customers, refunds, and any valuation of a physical copy's condition (condition codes are DeliveryDock/ReturnsWindow facts). No external calls, credentials or webhooks.

## 3. Entities

### Work
Title-level identity that editions hang from. Fields: work reference; preferred title and subtitle (e.g., *Cell Biology: Form and Function*); author/creator statement as printed (free text; CourseShelf is not an authority file); subject/discipline code (local lookup); status ACTIVE/RETIRED; append-only revision list. Relationship: 1 Work → many Editions. Owned solely here; no stock, no orders.

### Edition
One printed manifestation — the record the buyer and receiving clerk identify by **printed ISBN‑13**. Fields:
- `edition_id` (stable local reference), `work_id`.
- `edition_number` (integer, e.g. 4) and `edition_statement` (e.g. "4th edition"); per ONIX 3.0 `EditionNumber`/`EditionStatement`.
- `isbn13` — 13 digits, check digit valid per ISO 2108, stored normalized digits-only with display hyphens; **unique across the catalogue**. Optional `isbn10` for legacy printed forms (only meaningful when the 978 prefix maps it; conversion per ISO 2108).
- `publisher`, `place_of_publication`, `publication_year`, `copyright_year`.
- `product_form_code` (closed small catalogue drawn from ONIX ProductForm, e.g. `BC` paperback/softback, `BB` hardback) — optional.
- `extent_pages` (optional integer), `language_code`.
- `status` ACTIVE/WITHDRAWN, `withdrawn_reason`, `superseded_by_edition_id` (for a mis-keyed duplicate), plus append-only `revisions` capturing every corrected printed fact with reason code, note and timestamp.
Constraints: unique (work_id, edition_number) and unique isbn13; a withdrawn edition stays readable but is never sellable.

### VariantOffer (per Edition × variant)
The store-local sellability and price record — **not** an ONIX price. Fields: `edition_id`, `variant_code` ∈ **NEW / USED / RENTAL** (shared closed set), `price_usd` (decimal, 2 dp, ≥ 0), `price_basis_note` (local convention: RENTAL is a per-term rental fee — a simulator choice, since neither ONIX nor the shared brief fixes rental semantics), `status` PUBLISHED/WITHDRAWN, `effective_from` (America/New_York local date), `version_number`, prior versions retained. One PUBLISHED offer per (edition, variant); a reprice supersedes rather than edits. Absence of a PUBLISHED offer means that variant is not sellable for that edition.

### AdoptionLine
The shop's statement of what may be sold for one course in one term. Stable identity: `adoption_id`; business key **(term_code, course_code)** — the shared identity the buyer and StockRoom use (`FA26`, `BIOL 201`). Fields: `term_code`; `course_code`; `course_title` (local label, e.g. "Cell Biology"); optional `sections` (list, or ALL); `requirement_status` ∈ REQUIRED/RECOMMENDED/OPTIONAL; `adopted_edition_id` (the single primary edition); `alternate_edition_approved` (boolean) with `alternate_edition_ids` (list, only meaningful when true); `status` ACTIVE/WITHDRAWN; `current_version_number`; `versions[]`; optional `estimated_enrollment` (real requisitions carry it; unused by this workflow — Draft may omit). No stock, quantity, order or customer fields. One ACTIVE line per (term_code, course_code).

### AdoptionVersion (numbered revision)
Immutable snapshot per issuance: `version_number` (1..n), `issued_at`, `issued_by`, `reason_code` (closed catalogue), `note`, and the full field set above as of that version, plus `supersedes_version_number`. Version 1 is created by opening the line; each later version is a revision. Earlier versions stay readable and are never edited.

### AlternateDecision
Dated record of the instructor's answer about a non-adopted edition for one adoption line: `adoption_id`, `candidate_edition_id`, `decision` ∈ APPROVED/REFUSED, `evidence_note` (e.g., instructor email dated), `decided_at`, `resulting_version_number` (set when APPROVED produced a revision; null when REFUSED leaves the governing version unchanged), status ACTIVE/WITHDRAWN (a decision may be withdrawn when superseded by a later instructor instruction). This is what lets the buyer name the two substituted copies as *returned* with evidence rather than by assumption.

### AdoptionDraft
Unsent adoption-line state (fields as above plus `draft_id`, `based_on_adoption_id`), invisible to every read and consuming no adoption id or version number.

*Local models (edition/offer/adoption shapes, ids, status catalogues, version layout) are adaptations. ONIX and ISO 2108 contribute vocabulary and constraints, not this record model.*

## 4. Tools

No vendor endpoints exist to mirror; the following are the workflow capabilities the operator needs, with the documented information requirements behind them. Draft settles names, signatures, defaults and envelopes.

**Discovery / evidence reads**
- **Reference data read** — returns the closed sets the operator must choose from before writing: term codes, course codes, variant codes, requirement statuses, adoption statuses, revision reason codes, product-form codes, currency. Precondition for every write.
- **Resolve an ISBN / identifier** (`resolve_isbn`, capability) — verify the ISO 2108 check digit, normalize (digits-only and hyphenated forms, ISBN‑10→13 conversion), then resolve **exactly**: returns the matching edition with work, edition_number/edition_statement, publisher, year and status; when nothing matches, returns no match plus the nearest candidates *with their edition statements* so a 3rd-edition ISBN differing in one digit is visibly a different edition rather than a near-hit. Refuses non-ISBN identifiers (e.g., a wholesaler SKU) with a coded reason instead of coercing them.
- **Adoption line read** (`get_adoption_line`) — by `adoption_id` and optional `version_number`; default current version. Returns term/course identity, requirement status, adopted edition reference **with printed ISBN‑13 and edition statement**, alternate approval flag and alternate edition ISBNs, the three variant offers with USD prices and status, status ACTIVE/WITHDRAWN, `current_version_number`, and whether the requested version is current (a superseded version is returned labelled superseded, never silently as current). This is the buyer's citable read; it must be usable with only `term_code` + `course_code` too.
- **List adoption lines** — by term (default FA26), status filter, paging.
- **Per-course sellability check** (`check_sellable_for_course`, capability) — inputs `term_code`, `course_code`, and either `edition_id` or `isbn13`. Returns a verdict with the governing `adoption_id` + `version_number` it rests on: `SELLABLE_PRIMARY`, `SELLABLE_ALTERNATE`, or `NOT_SELLABLE` with a coded reason (`EDITION_NOT_ADOPTED`, `ALTERNATE_REFUSED`, `ALTERNATE_NOT_APPROVED`, `ADOPTION_WITHDRAWN`, `EDITION_WITHDRAWN`, `NO_VARIANT_OFFER`, `UNKNOWN_ISBN`). This is the operation that answers "is the 3rd-edition copy on the dock sellable as BIOL 201?" — and after an approving revision, the same call flips to `SELLABLE_ALTERNATE`.
- **Edition / work reads** — full record including the append-only revision list and the offer history, so a correction can be checked against retained evidence.

**Catalogue writes**
- **Register work** — title/subtitle, creator statement, subject code. Refuses a duplicate preferred title + edition-agnostic collision only when the operator explicitly confirms a separate work (avoid silent duplicates).
- **Register edition** — under an existing work: edition number/statement, printed ISBN‑13, publisher, year, product form. Refuses invalid check digit, malformed ISBN, or an ISBN already on another edition; refuses a duplicate (work, edition_number). May be staged from a draft.
- **Correct edition** (append-only) — repair printed facts including the ISBN, with reason code and note; refuses an ISBN collision and refuses to "correct" a withdrawn edition into active without an explicit reinstate. Prior values remain readable. A correction does not renumber any adoption version; consumers must re-read the edition.
- **Publish / supersede variant offer** — set the USD price for (edition, variant), creating the next offer version; **withdraw variant offer** with reason. Refuses unknown variant code, negative price, or a second PUBLISHED offer for the same pair.
- **Withdraw edition** — mark recorded-in-error/duplicate/not-stocked; terminal for sellability, history retained.

**Adoption writes**
- **Open adoption line** — `term_code`, `course_code`, adopted edition (by `edition_id` or resolved ISBN), requirement status, alternate approval (default false). Refuses a second ACTIVE line for the same (term, course), an unknown term/course code, a withdrawn edition, or an alternate flag without alternate edition ids.
- **Revise adoption line** — issues the next numbered version with a mandatory `reason_code` and note; can change requirement status, adopted edition, sections, or alternate approval/alternate edition list. Refuses a no-op revision (nothing changed) and refuses editing a non-current version. Prior versions immutable.
- **Decide alternate edition** — record APPROVED (which also issues the revision approving that edition as an acceptable alternate, keeping the 4th edition as the primary adopted edition) or REFUSED (recorded as evidence; the governing version is unchanged). Refuses a decision naming the already-adopted edition, or a decision for a withdrawn/unknown edition.
- **Withdraw adoption line** — course dropped/cancelled: status WITHDRAWN with reason and date; no edition is sellable for that course afterwards; history readable.
- **Save / discard adoption draft** — stage or throw away unsent state; discarding consumes no adoption id or version number and leaves every read untouched.

## 5. State & Rules

**Identity and keys.** The shop and every downstream desk identify the course by `term_code` + `course_code` (FA26 / BIOL 201) and the edition by **printed ISBN‑13** — both are the shared handoff identity and must appear verbatim in the adoption read. `adoption_id` + `version_number` is the citable version identity; a consumer that cites a superseded version is told it is superseded and must re-read before acting. Edition identity is exact-ISBN; no fuzzy or "closest edition" substitution is ever authorized by CourseShelf.

**Governing-version rule (core).** For (term, course) the single current ACTIVE adoption version is authoritative. An edition may be sold for that course only if (a) it is the `adopted_edition_id` of that governing version, or (b) `alternate_edition_approved` is true on that governing version *and* the edition is in `alternate_edition_ids`; and only for variants that have a PUBLISHED variant offer on that edition. A superseded version's alternate approval or edition choice confers nothing; approval is effective from the revision's issuance. CourseShelf never decides that a different edition "will do" — that is only ever an instructor-approved revision.

**Opening state (aligned to the shared instant 2026-07-20T14:00Z / 10:00 EDT).** Work *Cell Biology: Form and Function* with editions 3 and 4 registered; FA26/BIOL 201 adoption line ACTIVE at version 1: adopted edition = 4th edition, REQUIRED, `alternate_edition_approved` = false, NEW/USED/RENTAL offers published in USD; the 3rd edition exists in the catalogue with no alternate approval, so a 3rd-edition copy is `NOT_SELLABLE` with reason `ALTERNATE_NOT_APPROVED`. Catalogue ISBN‑13s are simulator fixtures with valid check digits (e.g., 4th edition 978-1-961234-04-8, 3rd edition 978-1-961234-03-1); they are *not* real published ISBNs and must be labelled as fixtures. Prices are fixture choices too — the shared facts fix no price, and Marisol Quintero's captured online amount is WebStore's fact, never derived from CourseShelf.

**Substitution path.** On the instructor's approval, `decide_alternate_edition` records APPROVED and issues a new adoption version (e.g., version 2, reason `ALTERNATE-APPROVED`) that keeps the 4th edition primary and adds the 3rd edition to the approved alternates; `check_sellable_for_course` for the 3rd-edition ISBN then returns `SELLABLE_ALTERNATE` citing version 2, which is the evidence StockRoom needs to post the two substituted copies and the buyer needs to drop them from the return. On REFUSED, no revision is issued: the decision record stands, sellability stays `NOT_SELLABLE`/`ALTERNATE_REFUSED`, and the buyer's reconciliation names the two copies as returned. Reversal: a later instructor instruction may withdraw the decision and issue a further revision (`ALTERNATE-REVOKED`); each step is a new version, never an edit.

**Corrections and mistaken inputs.** (i) Wrong edition on an open adoption line (e.g., 3rd edition keyed where the 4th was adopted): the coordinator issues a corrective revision citing the right edition with reason `EDITION-CORRECTION`; the bad version stays readable and consumers see a superseded version. (ii) Wrong printed ISBN or edition statement on an edition record: append-only `correct_edition`; refused if the ISBN belongs to another edition; a corrected ISBN changes what the adoption read prints **without** renumbering the adoption version (simulator choice — consumers must re-read the edition; Draft should surface this in the read as an edition revision number). (iii) Wrong course/term key on a line: withdraw the line and open a correct one — the (term, course) key is not editable. (iv) Unsent drafts: discarded, no identifiers consumed, invisible to the buyer. (v) A withdrawal recorded in error: reinstated explicitly with reason, not by silent edit. (vi) Price keyed wrong: superseded by a new offer version, previous price readable; a *captured order amount elsewhere* is not rewritten.

**Temporal and scope rules.** All dates are America/New_York local dates; `effective_from` on offers and `issued_at`/`decided_at` on versions are recorded, not back-dated silently. FA26 is the fall 2026 term with classes beginning Monday 31 August 2026; adoption lines may be opened and revised before the term, and the catalogue imposes no invented expiry or ordering deadline. Whole-copy quantities, stock, order status and refund status are outside this environment and are not implied by anything CourseShelf returns. Caller assertions that contradict a recorded version (e.g., "the 3rd edition was approved") are refused unless an APPROVED decision/version exists.

*Sourced:* ISBN structure/check digit (ISO 2108), edition/price vocabulary and USD currency (ONIX 3.0, ISO 4217), requirement-status + ISBN + retail price disclosure (20 U.S.C. §1015b). *Simulator choices:* variant offers for NEW/USED/RENTAL, RENTAL price basis, adoption versioning, reason-code catalogue, sellability verdicts, refusal-as-evidence without a revision.

## 6. Reference Data

Closed sets the operator must select from (representative entries, ≤10 each); the workflow cannot proceed without them.

| Catalogue | Representative entries | Needed by |
|---|---|---|
| Term codes | `FA26` Fall 2026 (classes begin 2026-08-31), `SU26`, `SP27` | opening/revising an adoption line; buyer's read |
| Course codes | `BIOL 201` Cell Biology, `CHEM 101` General Chemistry, `ENGL 105` Composition, `MATH 121` Calculus I | adoption key; buyer's read |
| Sellable variants (shared closed set) | `NEW`, `USED`, `RENTAL` | variant offers; sellability verdicts; counter/WebStore labels |
| Requirement statuses | `REQUIRED`, `RECOMMENDED`, `OPTIONAL` | adoption line (§1015b required-vs-recommended disclosure) |
| Adoption statuses | `ACTIVE`, `WITHDRAWN` | governing-version rule |
| Revision reason codes | `ALTERNATE-APPROVED`, `ALTERNATE-REVOKED`, `EDITION-CORRECTION`, `REQUIREMENT-CHANGE`, `SECTION-ADDED`, `COURSE-CANCELLED`, `OPENED-IN-ERROR` | every revise/withdraw |
| Product form codes (ONIX ProductForm subset) | `BC` Paperback/softback, `BB` Hardback | edition registration |
| Currency | `USD` (ISO 4217) | variant offers, adoption read |

Mutable peer-owned records (stock positions, receipts, purchase orders, holds, orders, refunds) are **not** seeded here and have no arrival path into CourseShelf — it holds none of them. The 3rd-edition and 4th-edition records and the FA26/BIOL 201 line at version 1 are opening prerequisites; a seed alone is not a closed eligibility catalogue, and further courses/editions must be registrable through the normal workflow.

## 7. Response Examples

**Limitation:** no public vendor API specification exists for course-adoption records, so no source response envelope can be reproduced. Local record, list, pagination and error JSON are left to Draft; the established business fields and consequences are in Entities, State & Rules and the table above.

The only documented source shapes to borrow vocabulary from are ONIX 3.0 product fragments (EDItEUR *ONIX for Books Product Information Message, Release 3.0*, with its code lists; code values below are from memory of that release and should be re-checked against the current code list before reuse):

```
<Product>
  <RecordReference>…</RecordReference>
  <NotificationType>03</NotificationType>            <!-- 03 = notification confirms update -->
  <ProductIdentifier><ProductIDType>15</ProductIDType> <!-- 15 = ISBN-13 -->
    <IDValue>9781961234048</IDValue></ProductIdentifier>
  <DescriptiveDetail>
    <ProductForm>BC</ProductForm>
    <EditionNumber>4</EditionNumber>
    <EditionStatement>4th edition</EditionStatement>
    <TitleDetail><TitleType>01</TitleType>
      <TitleElement><TitleElementLevel>01</TitleElementLevel>
        <TitleText>Cell Biology: Form and Function</TitleText></TitleElement></TitleDetail>
  </DescriptiveDetail>
  <PublishingDetail>
    <Publisher><PublishingRole>01</PublishingRole><PublisherName>…</PublisherName></Publisher>
    <PublishingDate><PublishingDateRole>01</PublishingDateRole><Date>2025</Date></PublishingDate>
  </PublishingDetail>
  <ProductSupply><SupplyDetail><ProductAvailability>20</ProductAvailability>
    <Price><PriceType>01</PriceType><PriceAmount>189.75</PriceAmount>
      <CurrencyCode>USD</CurrencyCode></Price>
  </SupplyDetail></ProductSupply>
</Product>
```

Two documented consequences to preserve: ONIX carries **one publisher product price**, not NEW/USED/RENTAL reseller prices — so CourseShelf's three variant offers are a store-local model; and `NotificationType 03` denotes an update notification for the same record, which is the closest published analogue to a numbered adoption revision but is not the same mechanism.

**Unresolved for Draft:** exact local field names and ID formats; whether adoption reads embed variant offers or reference them; the shape of the sellability verdict; and how a superseded-version warning is rendered. All should follow the fields and rules above, and the adoption read must expose `term_code`, `course_code`, `adoption_id`, `version_number`, adopted edition `isbn13` + edition statement, requirement status, alternate approval with alternate ISBNs, and USD variant prices.