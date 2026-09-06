# 1. Direction

**USPTO Trademark Center Docket** — a federal trademark filing-and-prosecution workspace that reproduces, end to end, the post-January-18-2025 USPTO Trademark Center base application, the `tmsearch.uspto.gov` Trademark Search API, and the TSDR Status & Document Retrieval API. It fills the entirely absent **ip** domain and is the application-lifecycle counterpart to the existing grant-application and fiscal-sponsor environments.

# 2. Overview

The environment lets one applicant (an individual or small business, e.g., a Burbank maker named "Moriya Ceramics") run the full U.S. federal trademark journey: (1) **clearance search** against a seeded trademark register using the TM Search API shapes; (2) **prepare a base application** in Trademark Center — owner/domicile, mark details (standard-character word mark or design), goods/services selected from the Trademark ID Manual per Nice class, filing basis (Section 1(a) use-in-commerce or Section 1(b) intent-to-use), specimen of use, and a verified statement; (3) **validate, compute fees, and file** — the fee engine reproduces the $350/class base fee plus the 2025 additional fees, payment produces a USPTO confirmation with an 8-digit serial number; (4) **track prosecution** through TSDR-style status records (TRAM status codes), prosecution history, and case documents; and (5) **respond to office actions** (3-month response period, one paid 3-month extension) and, for intent-to-use applications, file an amendment to allege use or a statement of use. A deterministic docket advisory ties the surfaces together: a clearance verdict (green/yellow/red), a base-application readiness check mirroring 37 CFR 2.22, and a filing-deadlines panel. Core resources: `Owner`, `Mark`, `Application`, `GoodsServicesEntry`, `Specimen`, `OfficeAction`, `ProsecutionEvent`, `FeePayment` — related by `Application.serial_number` being the key into both TSDR-style retrieval and the prosecution engine.

**Sources cited throughout:** USPTO Trademark fee information (uspto.gov/trademarks/trademark-fee-information); USPTO Additional fees (uspto.gov/trademarks/additional-fees-trademark-applications); USPTO Base application requirements (uspto.gov/trademarks/apply/base-application-requirements); USPTO Trademark Status Line listing (uspto.gov/news/og/con/files/cons181.htm); TSDR FAQ (tsdr.uspto.gov/faqview); USPTO Verified statement (uspto.gov/trademarks/laws/verified-statement); USPTO Section 1(a) timeline (uspto.gov/trademarks/trademark-timelines/section-1a-timeline-application-based-use-commerce); USPTO Checking status (uspto.gov/trademarks/apply/check-status-view-documents); USPTO ID Manual Guidance for users (uspto.gov/trademarks/guides-and-manuals/guidance-users); TM Search API field shapes as documented for `tmsearch.uspto.gov`.

# 3. Entities

## Owner (Applicant)
Purpose: the trademark owner whose identity, domicile, and legal entity satisfy base-application requirements.
- `owner_id` (string) — unique id, e.g. `own_moriya`.
- `name` (string) — full legal name of the individual or entity; required (Base application requirements).
- `legal_entity_type` (string) — `individual`, `sole_proprietorship`, `partnership`, `limited_liability_company`, `corporation`, `joint_venture`, `trust`, `other_juristic`; required; missing legal entity triggers the $100/class insufficient-information fee (Additional fees).
- `citizenship` (string) — citizenship of an individual applicant; required (Base application requirements).
- `state_of_organization` (string) — state or country of incorporation/organization for juristic applicants; null for individuals.
- `domicile_address` (dict) — street/city/state/postal code; the USPTO definition of domicile applies (principal residence for individuals, headquarters for entities); required; missing domicile triggers the $100/class fee (Additional fees).
- `email` (string) — required correspondence email (Base application requirements).
- `attorney` (dict, nullable) — attorney name, postal address, email, and bar information; required if owner is domiciled outside the U.S. (Base application requirements).

## Mark
Purpose: the subject trademark — what is searched and registered.
- `mark_id` (string) — unique id, e.g. `mk_001`.
- `mark_type` (string) — `standard_character` (word mark claimed in standard characters) or `design` (stylized/logo); drives drawing requirements (Base application requirements: "Does not claim standard characters — a digitized image of the mark").
- `wordmark_text` (string) — the word mark; required for `standard_character`; must be characters in the USPTO standard character set.
- `mark_image` (string, nullable) — digitized image URL for `design` marks.
- `description` (string, nullable) — description of the mark, required when the mark is not in standard characters (Base application requirements).
- `color_claim` (dict, nullable) — `{statement: "...", colors: [...]}` naming the colors and where they appear, plus a claim colors are a feature of the mark (Base application requirements).
- `translation` (string, nullable) — English translation of non-English wording (Base application requirements).
- `transliteration` (string, nullable) — transliteration of non-Latin characters (Base application requirements).

## Application
Purpose: the docket record; `serial_number` is the identifier used across TM Search, TSDR, and the prosecution engine.
- `application_id` (string) — unique id for the draft, e.g. `app_0001`.
- `serial_number` (string, nullable) — 8-digit numeric serial number assigned at filing (TSDR FAQ example `78787878`; TM Search examples `78406612`, `97161824`).
- `registration_number` (string, nullable) — 7-digit registration number assigned at registration (TM Search example `4366276`).
- `status` (string) — lifecycle: `draft` → `filed` → (`registered` | `abandoned`); `draft` exists only pre-filing.
- `status_code` (integer, nullable) — current TRAM status code (see Reference Data); set on filing to `630`.
- `status_description` (string, nullable) — TSDR status text, e.g. "New application will be assigned to an examining attorney approximately 3 months after filing date." (TSDR status conventions; Checking status page).
- `status_date` (string, nullable) — date the current status was last updated (TSDR shows Status and Status Date).
- `filing_date` (string, nullable) — date the application was filed (TM Search `filed_date`).
- `mark_id` (string, FK) — the Mark.
- `owner_id` (string, FK) — the Owner.
- `filing_basis` (string) — `section_1a` or `section_1b` (Section 44(d)/(e) and 66(a) are out of scope; Basis page).
- `first_use_anywhere_date` (string, nullable) — required for 1(a); shown per class in TSDR.
- `first_use_in_commerce_date` (string, nullable) — required for 1(a).
- `published_for_opposition_date` (string, nullable) — TMOG publication date (TSDR status page field).
- `notice_of_allowance_date` (string, nullable) — NOA issue date for 1(b) applications.
- `law_office` (string, nullable) — assigned law office, e.g. "LAW OFFICE 113" (TSDR status page field).
- `examining_attorney` (string, nullable) — "Employee Name" from TSDR, e.g. "Linda M. Zander".
- `correspondence_address` (dict, nullable) — attorney or owner correspondence address (TSDR status page field).
- `docket` (dict, computed) — derived deadlines: next `response_due_date`, `sou_due_date`, `abandonment_warning_date`; see State & Rules.

## GoodsServicesEntry
Purpose: one Nice class plus its identification; the basis of per-class fees and the §2(d) confusion analysis.
- `gs_id` (string) — unique id.
- `application_id` (string, FK).
- `class_number` (integer) — Nice class 1–45 (TM Search `international_class`).
- `identification` (string) — final identification text, e.g. "Education services, namely, providing live and on-line classes in the field of pottery" (TMEP 1402.01: specific, definite, clear, accurate, concise).
- `source` (string) — `id_manual` or `free_form`; determines the $200/class free-form fee (Additional fees).
- `character_count` (integer) — computed, punctuation and spaces included; >1,000 triggers the excess-character fee (Additional fees).
- `status` (string) — `active` or `deleted` (classes may be deleted in response to an office action).

## Specimen
Purpose: proof of use for §1(a) and for AAU/SOU; its adequacy is a common office-action issue.
- `specimen_id` (string) — unique id.
- `application_id` (string, FK).
- `class_number` (integer) — class the specimen supports.
- `specimen_type` (string) — e.g. `webpage_screenshot`, `product_photo`, `label`, `packaging`; the specimen must show the mark as encountered by consumers (Specimen requirements; Verified statement).
- `file_name` (string) — uploaded file name.
- `description` (string) — how the specimen shows the mark on/in connection with the goods/services.
- `status` (string) — `submitted`, `accepted`, or `refused`; refusal reasons are seeded (e.g., digitally superimposed or mockup specimen).

## OfficeAction
Purpose: an examining attorney letter (non-final or final) requiring a response within 3 months (Section 1(a) timeline).
- `office_action_id` (string) — unique id.
- `serial_number` (string, FK to Application).
- `document_id` (string) — TSDR document identifier used by `get_document`.
- `action_type` (string) — `non_final`, `final`, `examiner_amendment`, `suspension`.
- `mailed_date` (string) — issue date; starts the response clock.
- `response_due_date` (string) — mailed_date + 3 months (OAs mailed on/after Dec 3, 2022); +6 months total if the extension was granted.
- `refusals` (list) — deterministic seeded refusals/requirements, e.g. `Section 2(d) Likelihood of Confusion` citing a conflicting mark, `Descriptive / Merely Descriptive`, `Specimen does not show the mark`, `Identification indefinite`, `Owner/domicile missing`.
- `status` (string) — `awaiting_response`, `responded`, `extension_granted`, `superseded`.
- `response_text` (string, nullable) — the applicant's response, stored in the file wrapper.

## ProsecutionEvent
Purpose: the TSDR "Prosecution History" timeline (TSDR status page).
- `event_id` (string) — unique id.
- `serial_number` (string, FK).
- `code` (integer) — TRAM status code of the event (cons181.htm).
- `date` (string) — event date.
- `description` (string) — event description, e.g. "NON-FINAL ACTION - MAILED".
- `proceeding_number` (string, nullable) — TTAB proceeding number when applicable (TM Search detail `prosecution_history` includes proceeding).

## FeePayment
Purpose: fee accounting per the official schedule; no refunds after filing (Trademark fee information).
- `payment_id` (string) — unique id.
- `application_id` (string, FK).
- `total_amount` (number) — sum of fee lines.
- `lines` (list) — `[{fee_type, per_class_amount, class_number?, quantity, amount}]` (base application fee; insufficient information fee; free-form text fee; excess character fee; SOU/AAU fee; extension fee).
- `method` (string) — `credit_card`, `debit_card`, or `deposit_account` (Trademark fee information: "you pay the application fee with a credit or debit card, or USPTO deposit account").
- `paid_at` (string) — payment timestamp.
- `confirmation_number` (string) — USPTO filing confirmation number returned at filing.

# 4. Tools

Naming convention: verbs from the three real surfaces (Trademark Center, TM Search, TSDR). Every tool either discovers an input/identifier (1–4, 14–17), advances core state (5–12, 18–21), verifies an effect (13–17), or provides a recovery path (18, 21, 8, 11).

1. **search_trademarks** — Clearance search (TM Search API `search_trademarks`).
   - Params: `query` (string, required; wordmark text or numeric serial number), `limit` (int, default 10), `offset` (int, default 0).
   - Behavior: matches against the seeded register's wordmark/pseudo-mark fields and serial numbers; returns paginated results with `total` match count. Serial-number queries match exactly; text queries match wordmark with phrase boosting (TM Search API documentation).
   - Returns: `{limit, query, total, offset, trademarks: [{id, serial_number, registration_id, wordmark, mark_type, status, filed_date, owner_name, international_class, goods_and_services}]}`.
   - Errors: `InvalidQueryError` for empty query.

2. **get_trademark_details** — Full case lookup (TM Search API `get_trademark_details`).
   - Params: `serial_number` (string, required).
   - Behavior: returns owner array, classes array with first-use dates, attorney, correspondent, status, status_date, TM5 status, and prosecution history for a registered/pending mark.
   - Returns: `{serial_number, registration_id, status, status_date, mark_type, tm5_status, owners: [...], classes: [...], attorney, correspondent, prosecution_history: [...]}`.
   - Errors: `NotFoundError` for unknown serial number.

3. **search_id_manual** — ID Manual lookup inside Trademark Center.
   - Params: `keyword` (string, required), `class_number` (int, optional), `entry_status` (string, optional: `A`|`M`|`X`, default all active).
   - Behavior: returns acceptable identifications from the seeded ID Manual entries; entries with `{curly brackets}` fill-ins require the applicant to supply the bracketed information; `[square brackets]` wording is informational and may be omitted (Guidance for users).
   - Returns: `{results: [{id, class_number, entry, status, tm5, note}]}`.
   - Errors: `NoResults` when nothing matches.

4. **get_fee_schedule** — Fee reference.
   - Params: none.
   - Behavior: returns the official per-class fee table (see Reference Data) (Trademark fee information; Additional fees).
   - Returns: `{base_application_fee_per_class: 350, additional_fees: {...}, itu_fees: {...}, petition_to_revive: 250}`.

5. **create_application** — Starts a Trademark Center base-application draft.
   - Params: `owner` (dict: name, legal_entity_type, citizenship, state_of_organization?, domicile_address, email), `mark` (dict: mark_type, wordmark_text?, mark_image?, description?, color_claim?, translation?, transliteration?), `filing_basis` (string: `section_1a`|`section_1b`).
   - Behavior: creates Owner, Mark, and Application in `draft`; for `section_1a` requires `first_use_anywhere_date`/`first_use_in_commerce_date` (Basis page).
   - Returns: `{application_id, status: "draft", mark: {...}, owner: {...}, filing_basis}`.
   - Errors: `MissingOwnerInfoError` (missing name/legal entity/domicile/email per Base application requirements), `MissingMarkError`, `InvalidBasisError`, `FirstUseDatesRequiredError` for 1(a).

6. **update_application** — Corrections to a draft (owner, mark, or basis fields).
   - Params: `application_id`, plus any subset of `owner`/`mark`/`filing_basis` fields.
   - Behavior: updates only supplied fields; blocked after filing (draft only).
   - Errors: `AlreadyFiledError`, `NotFoundError`.

7. **add_goods_services** — Adds one Nice class with its identification.
   - Params: `application_id`, `class_number` (1–45), `identification` (string), `source` (`id_manual`|`free_form`, default `id_manual`), `fill_in_values` (dict, optional, used to complete `{curly bracket}` fill-ins).
   - Behavior: creates a GoodsServicesEntry; computes `character_count`; empty fill-ins on a fill-in entry are treated as ID misuse and incur the free-form fee (Additional fees).
   - Errors: `InvalidClassError` (class_number outside 1–45), `IndefiniteIdentificationError`, `DuplicateClassError` (per-class duplicates refused), `AlreadyFiledError`.

8. **remove_goods_services** — Deletes a class entry from a draft or pending application (classes may be deleted later; the insufficient-info fee, if owed, is assessed for all active classes at filing — Additional fees).
   - Params: `application_id`, `gs_id`.
   - Errors: `NotFoundError`, `AlreadyFiledError` (deletion of classes after filing is handled only through an office-action response, matching practice).

9. **set_filing_basis** — Sets/updates the filing basis and use dates.
   - Params: `application_id`, `filing_basis` (`section_1a`|`section_1b`), `first_use_anywhere_date?`, `first_use_in_commerce_date?`.
   - Behavior: 1(a) requires both dates and at least one specimen per class; 1(b) requires no dates/specimens (Basis page; Intent-to-use applications page).
   - Errors: `FirstUseDatesRequiredError`, `SpecimenRequiredError`, `AlreadyFiledError`.

10. **add_specimen** — Uploads a specimen for a class on a 1(a) application (or later AAU/SOU).
    - Params: `application_id`, `class_number`, `specimen_type`, `file_name`, `description`.
    - Behavior: creates a Specimen with status `submitted`; the seeded examiner engine later accepts or refuses it.
    - Errors: `ClassNotFoundError`, `BasisNotUseError` (specimen not allowed on a pure 1(b) draft), `AlreadyFiledError` (after filing, use AAU/SOU tools instead).

11. **validate_application** — Pre-filing completeness and fee computation (mirrors the Trademark Center base-application checks and the $100/$200 surcharge acknowledgement box).
    - Params: `application_id`.
    - Behavior: checks every base-application requirement (owner name/domicile/legal entity/email, at least one class with an ID Manual identification, verified-statement readiness, specimen for 1(a), first-use dates for 1(a)) and computes estimated fees per class: $350 base, +$100/class if required info missing, +$200/class if free-form source used, +$200 per additional 1,000 chars beyond the first 1,000 (Additional fees; Trademark fee information).
    - Returns: `{application_id, ready_to_file, missing_requirements: [...], estimated_fees: {lines: [...], total}, fee_notes}`.
    - Errors: `NotFoundError`.

12. **pay_and_file_application** — Files the base application with payment.
    - Params: `application_id`, `payment_method` (`credit_card`|`debit_card`|`deposit_account`).
    - Behavior: requires `ready_to_file` (else refuses); charges the computed fee (no refunds after filing — Trademark fee information); assigns an 8-digit `serial_number`, sets status `filed` with `status_code` 630 and status text "New application will be assigned to an examining attorney approximately 3 months after filing date." (cons181.htm; Checking status), records `filing_date`, `status_date`, creates the FeePayment with a confirmation number, and seeds the deterministic prosecution script (see State & Rules).
    - Returns: `{application_id, serial_number, confirmation_number, filing_date, status_code, status_description, fees: {total_amount, method}, next_steps}`.
    - Errors: `IncompleteApplicationError` (with the missing-requirements list), `PaymentDeclinedError` (with the $50 processing fee rule — Trademark fee information), `AlreadyFiledError`.

13. **get_application_status** — TSDR Status retrieval (`tsdrapi.uspto.gov/ts/cd/casestatus/sn{serial}/content` shape).
    - Params: `serial_number`.
    - Behavior: computes the current status from the seeded prosecution script and elapsed simulated time (see State & Rules); returns the TSDR status-page fields.
    - Returns: TSDR-shaped record (see Response Examples).
    - Errors: `NotFoundError`.

14. **list_prosecution_history** — TSDR Prosecution History tab.
    - Params: `serial_number`.
    - Behavior: returns timestamped events `{date, code, description}` for the application.
    - Errors: `NotFoundError`.

15. **list_case_documents** — TSDR Documents tab.
    - Params: `serial_number`, `document_type?` (filter).
    - Behavior: returns `[{document_id, type, title, description, pages, date}]`; document types include Office Action (Non-Final), Office Action (Final), Notice of Allowance, Notice of Abandonment, Amendment to Allege Use, Statement of Use, Response to Office Action, Registration Certificate (TSDR Documents tab).
    - Errors: `NotFoundError`.

16. **get_document** — Downloads one file-wrapper document.
    - Params: `serial_number`, `document_id`.
    - Behavior: returns the document text (verbatim seeded office action / notice / certificate).
    - Errors: `NotFoundError`, `DocumentNotAvailableError`.

17. **respond_to_office_action** — Files a Response to Office Action (the TEAS ROA-equivalent step).
    - Params: `serial_number`, `document_id`, `response_text` (string), `amended_identification?`, `deleted_classes?` (list of gs_id), `new_specimen?` (dict).
    - Behavior: requires the referenced office action to be `awaiting_response` and the response to be on or before `response_due_date`; records the response, sets the OA to `responded`, appends ProsecutionEvent code 661 "Response after Non-Final Action - Entered" (or 663 after final; cons181.htm); the seeded engine then advances to approval or a final action. Late responses are refused and the application abandons (code 602) unless a petition is filed (out of scope; see excluded ops).
    - Errors: `NotAwaitingResponseError`, `PastDeadlineError`, `EmptyResponseError`, `NotFoundError`.

18. **request_response_extension** — Paid 3-month extension of the office-action response period.
    - Params: `serial_number`, `document_id`.
    - Behavior: granted once per office action; extends `response_due_date` by 3 months (6 months total from mailing date); fee line per the schedule (Section 1(a) timeline: "An optional three-month extension can be requested for a fee"; markdocket: "extendable to six months total"). No fee is modeled beyond the schedule line.
    - Errors: `NotAwaitingResponseError`, `ExtensionAlreadyUsedError`, `NotFoundError`.

19. **file_amendment_to_allege_use** — Converts a 1(b) application to 1(a) before approval for publication.
    - Params: `serial_number`, `specimen` (dict per class), `first_use_anywhere_date`, `first_use_in_commerce_date`.
    - Behavior: requires status before publication (AAU definition — Verified statement page); charges $150/class (Trademark fee information); appends code 744-family event and moves to use-based examination.
    - Errors: `BasisNotSection1bError`, `TooLateForAAUError` (after approval for publication), `SpecimenRequiredError`, `NotFoundError`.

20. **file_statement_of_use** — Converts a 1(b) application to 1(a) after the Notice of Allowance.
    - Params: `serial_number`, `specimen` (dict per class), `first_use_anywhere_date`, `first_use_in_commerce_date`.
    - Behavior: requires status `688` (Notice of Allowance issued) and a filing on or before `sou_due_date` (NOA + 6 months); charges $150/class; sets code 744 "Statement of Use - Filed"; on acceptance the engine registers the mark (code 700, registration number assigned).
    - Errors: `NoNoticeOfAllowanceError`, `PastSouDeadlineError`, `SpecimenRequiredError`, `NotFoundError`.

21. **request_sou_extension** — Extension of time to file a statement of use.
    - Params: `serial_number`, `extension_number` (1–5).
    - Behavior: grants a 6-month extension (up to 5 total) after NOA, charging $125/class each (Trademark fee information); advances `sou_due_date`.
    - Errors: `ExtensionLimitError` (6th request refused), `NoNoticeOfAllowanceError`, `NotFoundError`.

22. **get_docket** — Deterministic advisory tying the surfaces together (clearance verdict + readiness + deadlines).
    - Params: `application_id` or `serial_number`.
    - Behavior: returns (a) **clearance verdict** computed from `search_trademarks` against the seeded register — `red` if an identical wordmark exists in the same class, `yellow` if a similar wordmark exists in the same class or an identical mark in a related class, `green` otherwise; (b) **readiness** reusing `validate_application` rules; (c) **deadlines**: response due dates, SOU deadline, abandonment warning.
    - Returns: `{docket: {application, clearance: {verdict, conflicts: [...]}, readiness: {...}, deadlines: [...], today}}`.
    - Errors: `NotFoundError`.

**Excluded as redundant/peripheral** (representative): TEAS/TEASi post-registration maintenance forms (Sections 8/9/15, Section 7 amendments), TTAB appeal and opposition filings, petition to revive (612/616 path), assignments, Madrid §66(a) filings, §44(d)/(e) foreign-basis filings, office "action continuing final" (648/649), suspension inquiries (650–654), and registration-certificate printing — none are required by the selected core use cases, and the revival path is replaced by the documented recovery tools (18, 21).

# 5. State & Rules

**Application lifecycle** (status codes from the official TRAM status line listing, cons181.htm):
- `draft` (pre-filing; nothing filed).
- Filing → **630 "New Application - Record Initialized Not Assigned to Examiner"**; TSDR status text: "New application will be assigned to an examining attorney approximately 3 months after filing date." (Checking status; TSDR status conventions).
- Examiner assignment → **638 "New Application - Assigned to an Examiner"** (seeded at ~3 months simulated).
- First examination outcome (seeded deterministically per application): either **680 "Approved for Publication"** → **686 "Published for Opposition"** (TMOG publication; 30-day opposition period; applicant takes no action — Section 1(a) timeline), or an office action.
- Office action branch: **641 "Non-Final Action - Mailed"** (or **645 "Final Refusal - Mailed"** after an unsatisfactory response) → applicant responds → **661 "Response after Non-Final Action - Entered"** (or **663 "Response after Final Rejection - Entered"**) → the engine re-examines (approval or final action). An examiner's amendment path exists via **646/647** when the engine amends identifications itself.
- §1(a): after 686, if no opposition within 30 days, registration issues **~3 months after publication** → **700 "Registered"** (registration number assigned; TM5 status LIVE) (Section 1(a) timeline).
- §1(b): after 686 and the opposition period, **688 "Notice of Allowance - Issued"** → applicant must file a Statement of Use within 6 months of the NOA (or request extensions 1–5, codes **718–722 / 730–734**) → **744 "Statement of Use - Filed"** → accepted → registration (**700**). No SOU filed → **606 "Abandoned - No Statement of Use filed"**.
- Non-response to an office action → **602 "Abandoned - Failure to Respond"** after the response deadline passes (Notice of Abandonment; Checking status page). No refunds of fees paid (Trademark fee information).

**Temporal rules** (simulated clock; each mutating call advances `now` by a fixed documented step, and statuses are computed as a function of the seeded script + elapsed days + user filings):
- Office-action response: **3 months from the mailing date** (OAs mailed on/after December 3, 2022), extendable **once by 3 months** for a fee, up to 6 months total (Section 1(a) timeline; markdocket guide). Failure to respond → abandonment.
- §1(b): AAU may be filed any time before approval for publication; after NOA, SOU due within 6 months, extendable by up to five 6-month extensions (Intent-to-use applications page; Trademark fee information).
- Registration issues ~3 months after publication with no opposition; an opposition extends the timeline (Section 1(a) timeline).
- Verified statements must be filed within one year of signing (Verified statement page) — enforced as a `verify_statement` flag on the draft; a stale signature blocks filing.
- Examiner assignment at ~3 months, first office action typically within the first 6–9 months (Checking status; trademark processing wait times) — the seeded engine emits the first OA at the assigned simulated offset.

**Cross-entity rules**:
- One mark per application; multiple classes allowed; fee = per class (Trademark fee information).
- §1(a) requires first-use dates and a specimen per class; §1(b) requires neither until AAU/SOU (Basis page).
- Missing owner legal entity or domicile → $100/class insufficient-information fee; free-form identification → $200/class; >1,000 chars → $200 per additional 1,000 chars per affected class (Additional fees).
- Registration number format: 7-digit (TM Search example `4366276`); serial number format: 8-digit (TSDR FAQ example `78787878`).

**Examination engine** (deterministic, seeded at filing): each application carries a seeded script with a fixed decision outcome — e.g., application A: first OA non-final (refusals: §2(d) likelihood of confusion citing a seeded conflicting mark if the clearance search was red/yellow; specimen refusal if the seeded specimen is a mockup; identification amendment), then approval; application B: first OA, final OA, then approval; application C: clean approval → publication → registration (or NOA for 1(b)). The engine never randomizes; every response produces the same next event for the same input, so `get_application_status` and `get_docket` are deterministic.

# 6. Reference Data

**TRAM status codes** (subset; source: USPTO Trademark Status Line listing, cons181.htm):

| Code | Status text |
|---|---|
| 602 | Abandoned-Failure to Respond |
| 606 | Abandoned-No Statement of Use filed |
| 612 | Petition to Revive-received |
| 616 | Revived-Awaiting Further Action |
| 630 | New Application-Record initialized not assigned to examiner |
| 638 | New Application-Assigned to an examiner |
| 641 | Non-final action-Mailed |
| 645 | Final refusal-Mailed |
| 646 | Examiner's amendment counted-Not mailed |
| 647 | Examiner's amendment-Mailed |
| 661 | Response after non-Final action-Entered |
| 663 | Response after Final rejection-Entered |
| 680 | Approved for publication |
| 686 | Published for Opposition |
| 688 | Notice of Allowance-Issued |
| 718–722 | Request for first–fifth extension-Filed |
| 730–734 | First–Fifth Extension-Granted |
| 744 | Statement of Use-Filed |
| 700 | Registered |
| 800 | Renewed |
| 900 | Expired |

**Nice classification** (45 classes; goods 1–34, services 35–45 — Guidance for users; TMEP 1401.02). Seed rows used by the environment (all 45 classes are recognized; 1–34 goods, 35–45 services):
- Class 9: Scientific/electrical apparatus; downloadable software.
- Class 16: Paper goods; printed matter.
- Class 21: Household utensils; glassware; drinkware.
- Class 25: Clothing, footwear, headgear.
- Class 35: Advertising; business management; retail/online store services.
- Class 41: Education; entertainment; sports and cultural activities.
- Class 42: Scientific and technological services; SaaS; design.
- Class 44: Medical, veterinary, hygiene and beauty care.

**ID Manual entries** (illustrative entries in the official format; sources: Guidance for users, TMEP 1402):

| Class | Entry (official format) | Status | Note |
|---|---|---|---|
| 9 | Downloadable computer application software for {specify, e.g., mobile phones, handheld computers, etc.} | A | fill-in required |
| 9 | Downloadable software, namely, mobile application software for {specify, e.g., booking of appointments, social networking} | A | fill-in required |
| 16 | Printed matter, namely, books in the field of {indicate subject matter} | A | fill-in required |
| 16 | Printed periodicals in the field of {indicate subject matter} | A | documented example (Guidance for users) |
| 21 | Drinkware | A | |
| 21 | Mugs | A | |
| 25 | Shirts | A | |
| 25 | Hats | A | |
| 25 | Clothing, namely, t-shirts, sweatshirts, jackets | X | example entry |
| 35 | Retail store services featuring {indicate type of goods} | A | fill-in required |
| 35 | On-line retail store services featuring {indicate type of goods} | A | fill-in required |
| 41 | Education services, namely, providing live and on-line classes in the field of {specify, e.g., art, music, pottery, computer programming} | A | fill-in required |
| 41 | Entertainment services in the nature of live musical performances | A | |
| 41 | Arranging and conducting educational conferences | A | |
| 42 | Software as a service (SAAS) services featuring software for {specify, e.g., project management, customer relationship management} | A | fill-in required |
| 44 | Medical services | A | broader entry acceptable |
| 44 | Nursing services in the field of {specify, e.g., pediatrics, geriatrics, etc.} | A | documented example |

**Fee schedule** (source: USPTO Trademark fee information + Additional fees):

| Fee | Amount |
|---|---|
| Base application fee (Section 1 or 44), per class | $350 |
| Insufficient information, per class | $100 |
| Free-form text box instead of ID Manual, per class | $200 |
| Each additional group of 1,000 characters beyond the first 1,000 in free-form, per affected class | $200 |
| Amendment to allege use / Statement of use, per class | $150 |
| Request for extension of time to file statement of use, per class | $125 |
| Petition to revive abandoned application | $250 |
| Processing fee for refused or charged-back payment | $50 |

**Filing bases** (source: USPTO Basis page; Verified statement page):
- **Section 1(a) — Use in commerce**: "you are currently using your mark in commerce with your goods and/or services." Requires first-use dates, a specimen, and the 1(a) verified statements (owner of mark; mark in use in commerce; specimen shows mark as used; facts accurate; no other persons have right to use the mark so as to cause confusion).
- **Section 1(b) — Intent to use**: "you have a bona fide intention to use your mark in commerce." Requires the 1(b) verified statements (entitled to use; bona fide intention to use; facts accurate; no conflicting rights).
- Section 44(d)/(e) and 66(a) are acknowledged but excluded (see Excluded operations).

**Office-action response rule** (Section 1(a) timeline): respond within 3 months of the mailing date; one optional 3-month extension for a fee (6 months total); non-response → abandonment → Notice of Abandonment; petition to revive within 2 months of the abandonment date ($250).

# 7. Response Examples

**1. search_trademarks** (shape per the TM Search API `search_trademarks` endpoint; sample adapted from the documented endpoint sample):
```json
{
  "limit": 10,
  "query": "moriya",
  "total": 1,
  "offset": 0,
  "trademarks": [
    {
      "id": "97452113",
      "serial_number": "97452113",
      "registration_id": null,
      "wordmark": "MORIYA",
      "mark_type": ["TRADEMARK"],
      "status": "Pending",
      "filed_date": "2022-05-11T00:00:00",
      "owner_name": ["Moriya Ceramics, LLC (LIMITED LIABILITY COMPANY; USA)"],
      "international_class": ["IC 021"],
      "goods_and_services": ["IC 021: [ Drinkware; mugs ]"]
    }
  ]
}
```

**2. get_application_status** (TSDR Status page shape, fields per tsdr.uspto.gov Status tab):
```json
{
  "serial_number": "98001345",
  "registration_number": null,
  "word_mark": "MORIYA",
  "status": "New application will be assigned to an examining attorney approximately 3 months after filing date.",
  "status_code": 630,
  "status_date": "2026-07-20",
  "filing_date": "2026-07-20",
  "mark_drawing": "4 - STANDARD CHARACTER MARK",
  "published_for_opposition_date": null,
  "attorney_of_record": null,
  "law_office_assigned": "LAW OFFICE 113",
  "employee_name": null,
  "correspondence_address": "Moriya Ceramics, LLC, 123 N Mariposa St, Burbank, CA 91502",
  "goods_and_services": [
    {"class_number": 21, "identification": "Drinkware; mugs", "first_use_anywhere_date": "2025-11-01", "first_use_in_commerce_date": "2026-01-15"}
  ],
  "filing_basis": "Section 1(a) — Use in commerce",
  "owner": {
    "name": "Moriya Ceramics, LLC",
    "address": "123 N Mariposa St, Burbank, CA 91502",
    "legal_entity_type": "Limited Liability Company",
    "citizenship": "USA"
  },
  "tm5_status": "LIVE"
}
```

**3. validate_application** (fee computation per the official schedule):
```json
{
  "application_id": "app_0001",
  "ready_to_file": false,
  "missing_requirements": [
    "Applicant domicile address missing",
    "Specimen required for Section 1(a) class 21"
  ],
  "estimated_fees": {
    "lines": [
      {"fee_type": "base_application_fee", "class_number": 21, "per_class_amount": 350, "amount": 350},
      {"fee_type": "insufficient_information_fee", "class_number": 21, "per_class_amount": 100, "amount": 100}
    ],
    "total": 450
  },
  "fee_notes": "A $100 per-class additional fee is assessed when required base-application information is omitted."
}
```

**4. pay_and_file_application** (filing receipt):
```json
{
  "application_id": "app_0001",
  "serial_number": "98001345",
  "confirmation_number": "1779403345",
  "filing_date": "2026-07-20",
  "status_code": 630,
  "status_description": "New application will be assigned to an examining attorney approximately 3 months after filing date.",
  "fees": {"total_amount": 350, "method": "credit_card", "lines": [
    {"fee_type": "base_application_fee", "class_number": 21, "amount": 350}
  ]},
  "next_steps": "Check status in TSDR every 3–4 months; respond to any office action by its response due date."
}
```

**5. list_prosecution_history** (TSDR Prosecution History tab):
```json
{
  "serial_number": "98001345",
  "events": [
    {"date": "2026-07-20", "code": 630, "description": "NEW APPLICATION - RECORD INITIALIZED NOT ASSIGNED TO EXAMINER"},
    {"date": "2026-10-20", "code": 638, "description": "NEW APPLICATION - ASSIGNED TO AN EXAMINER"},
    {"date": "2026-11-05", "code": 641, "description": "NON-FINAL ACTION - MAILED"},
    {"date": "2026-12-01", "code": 661, "description": "RESPONSE AFTER NON-FINAL ACTION - ENTERED"},
    {"date": "2027-02-01", "code": 680, "description": "APPROVED FOR PUBLICATION"}
  ]
}
```

**6. get_document** — Office Action (Non-Final), excerpt:
```
UNITED STATES PATENT AND TRADEMARK OFFICE
SERIAL NUMBER: 98001345  MARK: MORIYA
OFFICE ACTION (NON-FINAL) — MAILED 2026-11-05
...
REFUSAL - LIKELIHOOD OF CONFUSION (Section 2(d), 15 U.S.C. 1052(d))
Registration No. 4366276 for the mark "MORIYA" for "drinkware" is owned by
another party. Registration of applicant's mark is refused because of
likelihood of confusion with this prior mark. Applicant must respond by
2027-02-05 (three months from the mailing date), extendable to 2027-05-05
with a paid three-month extension.
```

**7. get_docket** (deterministic advisory):
```json
{
  "docket": {
    "application_id": "app_0001",
    "serial_number": "98001345",
    "clearance": {
      "verdict": "red",
      "conflicts": [
        {"serial_number": "97452113", "wordmark": "MORIYA", "class_number": 21, "status": "Pending", "rationale": "Identical wordmark in the same Nice class"}
      ]
    },
    "readiness": {"ready_to_file": true, "missing_requirements": []},
    "deadlines": [
      {"type": "office_action_response", "document_id": "doc-oa-1", "due": "2027-02-05", "extended_due": "2027-05-05"},
      {"type": "statement_of_use", "due": null}
    ],
    "today": "2026-12-01"
  }
}
```