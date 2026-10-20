# CopyrightRegistrationDesk — Research Report

## 1. Direction

A US Copyright Office registration and recordation desk for a single copyright claimant (a publishing/music company or estate) that files registration applications, responds to examiner correspondence and refusals, receives registration certificates, files supplementary registrations (Form CA), records transfers and security-interest documents under 17 U.S.C. § 205, and serves and records termination-of-transfer notices under 17 U.S.C. §§ 203/304. This fills the gap in the **ip** domain: `TrademarkProsecutionDesk` covers USPTO trademark prosecution, but copyright registration — the natural counterpart under 17 U.S.C. — has no environment.

## 2. Overview

The desk is the applicant-side system of record for the U.S. Copyright Office's electronic registration (eCO / Registration Portal) workflow. Its core resources are **Claimant**, **Work**, and **RegistrationApplication** (the claim). A claim is filed electronically, must be accompanied by a **Deposit** of copies and the statutory **Fee**, and is then examined by a Copyright Office **Examiner** (the counterparty whose actions arrive as inbound records). The examiner may issue **Correspondence** (registration requests requiring a response by a deadline) or a final **Refusal**, which the applicant may contest through **ReconsiderationRequest** (first-level Registration Program review, then Board-of-Review appeal). A registrable claim yields a **Registration** with a certificate number, effective date (17 U.S.C. § 410(d)), and class prefix (e.g. TX, PA, VAu). Post-registration work includes **SupplementaryRegistration** (Form CA corrections/amplifications), **Recordation** of transfers/exclusive licenses (17 U.S.C. § 205, with the 1-month/2-month priority window), and **TerminationNotice** filings (17 U.S.C. § 203/304, with the 2-to-10-year service window). A derived **Deadline** inventory and `check_compliance` turn every statutory clock into an inspectable obligation. All counterparties (the examining Division, the Register, recordation section) and reference data (class codes, fee schedule, reconsideration stages) ship in desk state, so every workflow completes self-contained against the simulated `OfficeProfile.today`.

Authoritative sources relied on: 17 U.S.C. § 101 (definitions), § 205 (recordation), § 203 and § 304 (termination), § 408 (registration), § 410 (registration of claim and issuance of certificate), § 411 (registration prerequisite and preregistration), § 412 (registration as prerequisite to statutory damages/attorney's fees); 37 C.F.R. Part 202 (registration), Part 201 (recordation and termination procedures); the U.S. Copyright Office's eCO / Registration Portal documentation and Circulars (Circular 1 *Copyright Basics*, Circular 2 *Copyright Registration*, Circular 4 *Copyright Office Fees*, Circular 7d *Mandatory Deposit*, Circular 1b *Pre-registration*); and the Copyright Office fee schedule. All field names below follow eCO/Registration Portal and the statutory/regulatory vocabulary.

## 3. Entities

### OfficeProfile (singleton — the desk's own identity and clock)
Supplies the simulated current date, the fee schedule it charges its own accounts through the portal, the holiday calendar used to compute business-day deadlines, and the divisions that act as counterparties.
- `office_id` (string, `"COPYREG-001"`) — desk identity.
- `today` (date) — the simulated current date; every deadline is derived from it (per-environment convention, e.g. as in `AdjustingProfile.today`).
- `holiday_calendar` (list<date>) — federal holidays on which the Office's business-day clocks pause.
- `fee_schedule` (map) — the fee schedule (see Reference Data).
- `divisions` (list<{code, name}>) — Examining Division (e.g. TX, VIS, MUS, MD/SD), Recordation, Licensing.
- `retention_years` (int, default 25) — how long records of registration must be kept.
- `last_filed_application_id` / counters for numbering.

### Claimant
The party in whose name the copyright is claimed (the owner of a work made for hire, the author, or a transferee who has obtained all rights). One claim has one claimant.
- `claimant_id` (string, `clm_` + UUID) — identifier.
- `name` (string) — claimant name.
- `claim_category` (enum) — `"author"`, `"work_for_hire"`, `"transferee_by_contract"`.
- `citizenship` (string ISO country) — nationality.
- `domicile` (string ISO country) — legal domicile.
- `address` (string), `email` (string).
- `deceased` (bool), `death_date` (date?) — relevant for termination `by` statutory heirs.
- `source_document` (string?) — for transferees, a reference to a recorded document.
- `created_at`, `updated_at`.

### Work
The subject of a claim: the original authorship being registered (or pre-registered), separated so one work can be registered, pre-registered, and supplemented.
- `work_id` (string, `wrk_` + UUID).
- `title` (string) — title of the work (or collective work title).
- `work_type` (enum) — `"literary"`, `"musical"`, `"dramatic"`, `"pantomime_choreographic"`, `"pictorial_graphic_sculptural"`, `"motion_picture_audiovisual"`, `"sound_recording"`, `"architectural"` (17 U.S.C. § 102 breadth).
- `class_code` (enum) — TX, TXu, PA, PAu, VA, VAu, SR, SE, etc., agreeing with work type (fee/class table).
- `authors` (list<{name, nationality, domicile, work_for_hire, contribution_desc}>) — authorship (not claimants).
- `publication_status` (enum) — `"published"`, `"unpublished"`.
- `publication_date` (date?) — first publication date (required when published).
- `year_of_creation` (int) — year in which the work was completed.
- `nation_of_first_publication` (string?) — place of first publication.
- `preregistration_eligible` (bool) — in a pre-registration category (17 U.S.C. § 411(b)).
- `language`, `note`.

### RegistrationApplication (the claim — aggregate root)
The central state machine; holds the eCO claim's status, effective date, registration number, examiner assignment, and linked deposit/fee/correspondence.
- `application_id` (string, `app_` + UUID) — identifier (eCO claim number used in correspondence).
- `application_type` (enum) — `"standard"`, `"single"`, `"group"`, `"pre_registration"`.
  - *single*: one work, one author (all authors persons, not made for hire, no transfer), requirement enforced (17 U.S.C. § 408(c)(1); Office "Single Application").
  - *group*: group of unpublished works / group photos / group short literary works / newspaper issues.
- `claimant_id` (FK), `work_id` (FK).
- `status` (enum) — `"draft"`, `"submitted"`, `"examining"`, `"requires_information"`, `"registrable"`, `"registered"`, `"refused"`, `"rejected"`, `"abandoned"`.
- `effective_date` (date?) — date the Office received all required elements (application + deposit + fee) in acceptable form; set when the claim becomes registrable (17 U.S.C. § 410(d)).
- `registration_number` (string?) — certificate number, e.g. `"TX0001234567"`, `"VAu000123456"`; set on registration.
- `registration_date` (date?) — date certificate issued.
- `certificate_status` (string?) — issued / pending.
- `examiner` (string?) — counterparty division/comparator name (e.g. `"VIS"`).
- `fee` (object: {fee_id, amount_cents, paid_at, receipt}) — the statutory fee.
- `deposit` (object: {deposit_id, kind, received_at, acceptable}) — the furnished deposit.
- `added_handling` (bool) — whether $880 expedited handling was requested.
- `requested_added_handling` (bool).
- `correspondence_open` (bool) — whether the examiner has an unanswered registration request.
- `created_at`, `updated_at`.

### Deposit
The copies (or one copy for unpublished works; or identifying material) furnished as deposit for a claim, plus the mandatory-deposit aspect (17 U.S.C. § 407/408).
- `deposit_id` (string, `dpt_` + UUID).
- `application_id` (FK).
- `kind` (enum) — `"electronic"`, `"physical"`, `"identifying_material"`, `"digital_file"`.
- `best_edition` (bool) — whether copies are the best edition (required for published works where applicable, Circular 7d).
- `received_at` (datetime), `acceptable` (bool), `acceptance_note`.
- `files` (list) — uploaded file metadata (name, checksum_sha256, size, pages).

### Fee
- `fee_id` (string, `fee_` + UUID).
- `application_id` (FK).
- `amount_cents` (int) — in cents, per fee schedule.
- `fee_type` (enum) — `"single"`, `"standard"`, `"group"`, `"pre_registration"`, `"supplementary"`, `"added_handling"`, `"recordation"`, `"certificate_additional"`.
- `status` (enum) — `"pending"`, `"paid"`, `"refunded"`.
- `paid_at` (datetime), `receipt` (string).

### Correspondence
Inbound record from an examiner (the counterparty). It represents a registration request (request to correct/complete the claim), a request for information, or a notice of refusal. Every correspondence carries a response due date measured in business days.
- `correspondence_id` (string, `cor_` + UUID).
- `application_id` (FK).
- `kind` (enum) — `"request_to_correct"`, `"request_for_information"`, `"notice_of_refusal_final"`, `"notice_of_refusal_nonfinal"`, `"reconsideration_decision"`, `"certificate_issuance_notice"`.
- `received_at` (datetime), `due_at` (date) — derived business-day deadline (e.g. the Office's response period).
- `body` (string) — examiner's message.
- `status` (enum) — `"open"`, `"responded"`, `"overdue"`, `"resolved"`.
- `response` (string?) — the applicant's reply text/action.
- `responded_at` (datetime?, null while open).
- `requested_action` (enum?) — what the examiner asked: e.g. `"submit_deposit"`, `"correct_claimant"`, `"furnish_information"`, `"elect_classification"`.

### ReconsiderationRequest
The contest path after a final refusal. First reconsideration is reviewed by Registration Program staff; a second (appeal) request is reviewed by the Register of Copyrights / Board of Review. Fee-bearing.
- `reconsideration_id` (string, `rcn_` + UUID).
- `application_id` (FK), `refusal_correspondence_id` (FK).
- `stage` (enum) — `"first"`, `"appeal"` (second/Board of Review).
- `status` (enum) — `"filed"`, `"under_review"`, `"granted"`, `"denied"`.
- `arguments` (string), `fee` (object).
- `filed_at` (date), `decided_at` (date?), `decision` (enum?) — `"register"`, `"uphold_refusal"`.
- `deciding_body` (string?) — `"registration_program"` or `"board_of_review"`.

### Registration
Issued certificate; the closed record of a registered claim.
- `registration_id` (string, `reg_` + UUID).
- `application_id` (FK).
- `registration_number` (string) — certificate number.
- `certificate_issued_at` (date).
- `effective_date` (date) — = effective_date of the underlying application.
- `class` (string), `title`, `author`, `claimant` — denormalized certificate fields.
- `is_preregistration` (bool).
- `supplementary_numbers` (list<string>) — "-S" linked numbers (Form CA).

### SupplementaryRegistration (Form CA)
Corrects or amplifies the information in a prior registration (17 U.S.C. § 408(d); Office Form CA). Get its own registration number with `-S##` suffix.
- `supplementary_id` (string, `sup_` + UUID).
- `base_registration_number` (string) — the number being corrected.
- `correction` (object: {field_changed, from_value, to_value}) — the correction.
- `amplification` (string?) — additional info.
- `status` (enum) — `"filed"`, `"registered"`.
- `supplementary_number` (string?) — e.g. `"TX0001234567-S1"`.
- `effective_date` (date?), `fee` (object).

### Recordation (Recordation of Transfer / Other Document)
Recordation in the Copyright Office of a transfer of copyright ownership, exclusive license, mortgage/security interest, or other document (17 U.S.C. § 205). A recorded document's priority and constructive notice originate from the date of recordation.
- `recordation_id` (string, `rec_` + UUID).
- `document_title` (string), `document_type` (enum) — `"assignment"`, `"exclusive_license"`, `"mortgage_security_interest"`, `"other"`.
- `parties` (list<{role: `"grantor"`/`"grantee"`, name}>) — transferor(s) and transferee(s).
- `titles` (list<string>) — the copyrighted work titles the document covers.
- `execution_date` (date) — date the document was executed.
- `recordation_date` (date?) — date recorded; priority/notice run from this.
- `certificate_pages` / `recordation_number` (string?) — number assigned by the Recordation section.
- `fee` (object) — $125 base + per-title increment.
- `status` (enum) — `"draft"`, `"recorded"`, `"voided"`.
- `conflicting_claim_flag` (bool) — whether a conflicting transfer claims priority (re: § 205(d)).

### TerminationNotice
A notice of termination of a transfer (17 U.S.C. § 203 for grants executed on/after Jan 1, 1978; § 304(c)/(d) for pre-1978 grants). Governs the copyright holder's statutory right to terminate an earlier grant; the notice must be served and recorded within precise windows.
- `termination_id` (string, `trm_` + UUID).
- `statute` (enum) — `"203"`, `"304c"`, `"304d"`.
- `grant` (object: {grantor, grantee, work_title, execution_date}) — the grant being terminated.
- `terminating_party` (string) — grantor (or statutory heir providing the majority interest).
- `effective_date` (date) — the set termination effective date.
- `service_due_min`/`service_due_max` (date) — window: not less than 2 nor more than 10 years before effective date (§ 203(a)(4)(A); § 304(c)(4)).
- `served_at` (date?), `served_on` (list<string>) — persons to whom notice was served per the statute's signature/recordation requirements.
- `recordation_status` (enum) — `"not_recorded"`, `"recorded"`.
- `recorded_at` (date?) — must be before effective date to be effective against one relying on the grant (§ 203(b)(3)).
- `status` (enum) — `"draft"`, `"served"`, `"recorded"`, `"effective"`.

### Deadline
Derived (not stored) obligation inventory — every statutory clock is an inspectable row with citation.
- `deadline_id`, `type` (enum, see Reference), `subject_type`, `subject_id`, `due_at`, `basis_citation` (string, e.g. "17 U.S.C. § 203(a)(4)(A)"), `status` (`open`/`met`/`overdue`).

## 4. Tools

Numbered for traceability to use cases. 29 tools — within the 30 ceiling, with no thin getters.

**Discovery & reference**
1. `get_office_profile` — Read `OfficeProfile.today`, the fee schedule, holiday calendar, and allowed class/fee/reconsideration values; preconditions every workflow. Returns the profile; errors: none (always present).
2. `get_reference_data` — Resolve closed enums and fee/class/decision tables. Parameters: `table` (one of `work_types`, `application_types`, `class_codes`, `correspondence_kinds`, `reconsideration_stages`, `recordation_document_types`, `fees`, `deadline_types`, `termination_statutes`). Returns the table rows. Errors: `INVALID_TABLE` (400).

**Claimant & work masters**
3. `create_claimant` — Register a claimant (author, work-for-hire claimant, or full-rights transferee). Parameters: `name`, `claim_category`, `citizenship`, `domicile`, `address`, `email`, `deceased`, `death_date`. Returns the claimant. Errors: `VALIDATION` (400, missing name/claim_category).
4. `list_claimants` — Parameters: `name_contains`, `claim_category`, `limit`, `offset`. Returns `{items, total, limit, offset}`.
5. `get_claimant` — `claimant_id`. Returns the claimant.
6. `create_work` — Register a work. Parameters: `title`, `work_type`, `class_code`, `authors[]`, `publication_status`, `publication_date`, `year_of_creation`, `nation_of_first_publication`, `preregistration_eligible`, `language`. Returns the work. Errors: `VALIDATION` — class_code must match work_type (`TX` with literary, `VA` with pictorial, `SR` with sound_recording, etc.); publication_date required if published.
7. `list_works` — `work_type`, `publication_status`, `title_contains`, `limit`, `offset`. Returns `{items, total, limit, offset}`.
8. `get_work` — `work_id`. Returns the work.

**File and manage a claim**
9. `file_application` — Create a registration (or pre-registration) claim. Parameters: `claimant_id`, `work_id`, `application_type` (`standard`, `single`, `group`, `pre_registration`), `title`, `group_members[]` (for group), `added_handling` (bool). Behavior: validates single-application eligibility (one work, sole author not for hire, no transfer) and group/pre-registration category rules; sets status `submitted`; creates the fee at the schedule's amount for the type (plus added handling if requested); sets the examination path (pre-registration does not carry a deposit). Returns the application with its `fee`. Errors: `VALIDATION` — single-application eligibility; `ELIGIBILITY` — pre-registration work type not in statute's list; `CONFLICT` (409) — a pending claim on the same work.
10. `get_application` — `application_id`, optional `include` (`deposit`,`fee`,`correspondence`,`reconsiderations`). Returns the full claim with derived status and any linked records.
11. `list_applications` — `status`, `application_type`, `work_id`, `claimant_id`, `filed_from`, `filed_to`, `limit`, `offset`. Returns `{items, total, limit, offset}`.
12. `update_application` — Correct the claim while it is still under examination (before registration). Parameters: `application_id`, `title`, `authors_statement`, `note`. Behavior: only while status is `submitted`/`examining`/`requires_information`; changing core classification after registration is forbidden (use supplementary). Returns the application. Errors: `STATE` (409) — claim already registered; `VALIDATION`.
13. `submit_deposit` — Furnish the deposit copies/identifying material. Parameters: `application_id`, `kind`, `files[]` (name, checksum_sha256, size_bytes, pages). Behavior: validates that the deposit form suits the work type and publication status (electronic deposit for most online-filed works; identifying material for some pictorial/architectural works; best-edition copies for published works); marks the deposit `acceptable` and closes the common `requested_action=submit_deposit` correspondence. Returns the deposit and resulting status. Errors: `VALIDATION` — a published work's deposit must satisfy best-edition; `STATE` — deposit not accepted after registration began.
14. `record_fee_payment` — Pay the outstanding statutory fee(s) for a claim (or added handling). Parameters: `application_id`, `fee_type` (or `item_fee_id`), `amount_cents`, `payment_reference`. Behavior: marks the fee `paid`; when fee + deposit are both present, sets `effective_date` = the later of fee/deposit received dates (Office receives all three in acceptable form) and advances status to `registrable`. Returns the application. Errors: `PAYMENT_MISMATCH` (400) — amount_cents must equal the quoted statutory fee; `STATE`.

**Examiner correspondence (counterparty)**
15. `list_correspondence` — `application_id`, `status`, `kind`, `due_before`. Returns `{items, total}`; each item carries `due_at`.
16. `get_correspondence` — `correspondence_id`. Returns the full examiner message and its business-day deadline.
17. `respond_to_correspondence` — Answer an open registration request. Parameters: `correspondence_id`, `response`, `action_taken` (enum — `furnished_info`, `corrected_claim`, `submitted_deposit`, `refined_classification`, `withdraw`). Behavior: validates the requested action is satisfiable; records the response and clears the open flag, returning the application to `examining` (or `submitted` if more is needed); if `withdraw`, moves claim to `abandoned`. Returns the updated correspondence and application. Errors: `STATE` — correspondence already responded to; `OVERDUE` (409) — an overdue response may not be silently filed without a written explanation.
18. `request_reconsideration` — First-level review of a final refusal. Parameters: `application_id`, `refusal_correspondence_id`, `arguments`, `fee_amount_cents`. Behavior: only after a final refusal; files first reconsideration to Registration Program; marks the refusal resolved and claim status `examining` under review. Returns the reconsideration. Errors: `STATE` — no final refusal on file; fee quoted must match.
19. `request_appeal_review` — Board-of-Review appeal of a denied first reconsideration. Parameters: `reconsideration_id`, `arguments`, `fee_amount_cents`. Behavior: only after a first reconsideration was denied; files the second/appeal review; a `granted` decision returns the claim to `registrable`, a `denied` decision sets status `rejected`. Returns the reconsideration (stage `appeal`). Errors: `STATE`.

**Registration**
20. `receive_registration_certificate` — Record the Office's issuance (counterparty action surfaced as an operator verification). Parameters: `application_id`, `registration_number`, `issued_at`. Behavior: requires status `registrable` (all elements acceptable); sets `registration_number`, `registration_date`, creates the `Registration` record, status `registered`; also closes any open certificate-issuance correspondence. Returns the Registration. Errors: `STATE` — not registrable (missing fee/deposit/response); `VALIDATION` — number format/class prefix must match the claim's class code.
21. `file_supplementary_registration` — File Form CA to correct/amplify a prior registration. Parameters: `base_registration_number`, `correction{field_changed, from_value, to_value}`, `amplification`, `fee_amount_cents`. Behavior: records a supplementary registration with its own `-S##` number and links it to the base registration. Returns the supplementary registration. Errors: `VALIDATION` — base registration must be registered; `PAYMENT_MISMATCH`.

**Pre-registration**
22. `file_pre_registration` — Because `file_application` supports type `pre_registration`, this orchestrates the pre-registration claim for a work being prepared for commercial distribution (17 U.S.C. § 411(b)): sets `status registered` with a `PRE` prefix number but no deposit, and opens a follow-up obligation to register once the work is published. Parameters: `claimant_id`, `work_id`, `category` (one of the statutory list), `expected_publication_date`, `fee_amount_cents`. Returns the pre-registration `Registration`. Errors: `ELIGIBILITY` — work not in a covered category; `VALIDATION`.
23. (Pre-registration follow-up is enforced via the deadline `prereg_registration_followup`; the subsequent standard registration uses `file_application`.)

**Recordation & termination**
24. `record_document` — Record a transfer / exclusive license / security interest / other document (17 U.S.C. § 205). Parameters: `document_title`, `document_type`, `parties[]`, `titles[]`, `execution_date`, `fee_amount_cents`. Behavior: computes the recordation fee (base + per-title increment); on recording sets `recordation_date` = today, assigns `recordation_number`; derives the § 205(d) priority deadline (1 month after execution if executed in the US, 2 months if executed abroad) and flags `conflicting_claim_flag` if a conflicting transfer claims earlier priority. Returns the recordation. Errors: `VALIDATION` — a title list is required; `PAYMENT_MISMATCH`.
25. `list_recordations` — `document_type`, `recordation_date_from`, `titles_contains`, `limit`, `offset`. Returns `{items, total, limit, offset}`.
26. `get_recordation` — `recordation_id`. Returns the recorded document with its certificate, parties, and derived priority deadline.
27. `file_termination_notice` — Serve and record a § 203/§ 304 termination-of-transfer notice. Parameters: `statute`, `grant{grantor, grantee, work_title, execution_date}`, `terminating_party`, `effective_date`, `served_on[]`, `served_at`. Behavior: validates the service window — the effective date must be ≥35 years after execution (203; or the § 304 56/75-year windows) and the notice served between 2 and 10 years before the effective date; marks `served`; opens `termination_recordation_before_effective_date` if served prior. Returns the termination notice. Errors: `VALIDATION` — effective date outside the permitted window; service outside the 2-to-10-year window; `STATE` — already effective (cannot be amended).
28. `list_termination_notices` — `statute`, `status`, `effective_after`, `limit`, `offset`. Returns `{items, total, limit, offset}`.

**Compliance**
29. `list_deadlines` — `type`, `status`, `due_before`, `subject_id`. Returns the derived obligation inventory (deadline rows with citation, due date, remaining days). Errors: `INVALID_FILTER` (400, unknown type).
30. `check_compliance` — Aggregate read-back rolling up violations and open obligations: correspondence overdue, refusals pending, claims stalled in `requires_information`, termination service/recording windows at risk, § 412 statutory-damages window (registration within 3 months of publication or before infringement) exposure, and recordation priority windows. Returns a roll-up of `violations[]` and `open_obligations[]`. Errors: none.

**Redundant/peripheral source operations deliberately excluded:** the Office's internal examination continuum, opinion-letter inquiries about copyrightability, the search/records-certificate copy request service, the mailed-paper (Form CO) path, and mandatory-deposit-only notices (no registration) — none is needed by the core register/respond/record/terminate use cases and each would be a thin getter or duplicate path.

## 5. State & Rules

**Application lifecycle (17 U.S.C. § 408, § 410):**
`draft → submitted → examining ⇄ requires_information → registrable → registered`
and the refusal branches `requires_information/examining → refused → (reconsideration) → registrable | rejected`, and withdrawal `submitted→abandoned`.
- `file_application` sets `submitted`; examiner assignment is a counterparty attribute. Once an examiner opens a registration request, status is `requires_information` (or `refused` on a final refusal of registration).
- `registrable` is reached only when **all three** are acceptable: the application (no open correspondence/refusal/resolution), the deposit, and the fee. `effective_date` = the date the Office received the last of the three in acceptable form (17 U.S.C. § 410(d)); it is set exactly when the claim becomes `registrable`.
- `registered` is entered by `receive_registration_certificate` (registrable → registered); the registration carries `registration_number` (class prefix + number, e.g. `TX0001234567`, `VAu000123456`), `registration_date`, and the same `effective_date`.
- A claim already `registered` may not be edited in place (use supplementary registration).
- A claim in `requires_information` whose correspondence goes unanswered past its business-day `due_at` is `overdue`; `check_compliance` reports it and the claim cannot advance to `registrable`.

**Correspondence deadlines:** each examiner registration request sets a `due_at` computed as N business days after `received_at`, skipping the holiday calendar. `respond_to_correspondence` must occur before `due_at` unless the operator supplies a written explanation (an `OVERDUE` error otherwise). Under 17 U.S.C. § 410, failure to respond after repeated requests can result in the correspondence being treated as final and the claim refused; enforcement: an unanswered `request_to_correct` beyond its deadline can be escalated by the office to a refusal of registration (state transitions to `refused` via the next scheduled office action).

**Refusal and reconsideration (Office administrative review; Board of Review):**
- A final refusal moves status to `refused`; the applicant may file a first reconsideration (Registration Program review) with a fee (37 C.F.R. § 202.5; fee schedule). A denied first reconsideration may be appealed (second reconsideration) to the Register/Board of Review (37 C.F.R. § 202.5(e)); a granted appeal returns the claim to `registrable`; a denied appeal sets `rejected` (no further administrative review; applicant may file an infringement suit / suit for mandamus, out of desk scope).

**Pre-registration (17 U.S.C. § 411(b)):** available only for works **being prepared for commercial distribution** in the pre-registration categories (motion pictures, sound recordings, literary works, musical works, computer programs incl. videogames, advertising or marketing photographs) that are **not yet published**. Pre-registration is a registration whose fuel is a filing + fee (deposit follows later); it enables an infringement suit before publication. A follow-up obligation `prereg_registration_followup` requires the work to be actually registered within 2 years of its first publication to preserve the Office's expectation (and to perfect the statutory remedy); the deadline row is created at pre-registration.

**§ 412 statutory-damages/attorney's-fee eligibility:** for published works, registration must occur within **3 months** of first publication (or before the infringement) to be eligible for statutory damages and attorney's fees. The desk derives a `statutory_damages_deadline` row at the time a published work is first created: `publication_date + 3 months`, with the citation 17 U.S.C. § 412. If the claim is not registered by that date, `check_compliance` reports a lost-eligibility notice (not a hard violation).

**Recordation priority (17 U.S.C. § 205):** (d) a transfer/exclusive license executed within/in outside the US must be recorded within **1 month** / **2 months** of execution to prevail against a later transfer or judicial transfer. The deadline is derived from `execution_date`; `record_document` sets `recordation_date` = today and compares against the priority window, setting `conflicting_claim_flag` when a recorded later claim precedes it. Recordation gives constructive notice and establishes priority from the recordation date (§ 205(c)).

**Termination of transfers (17 U.S.C. § 203; § 304(c)/(d)):**
- § 203 (grants executed on/after Jan 1, 1978): termination effective on a specified date **not sooner than 35 years** after execution of the grant (or 40 years from execution / 35 from publication if the grant covers publication, whichever expires first). Notice must be **served not less than 2 nor more than 10 years before** the effective date. Recordation is required **before** the effective date for the termination to be effective against one who relied on the grant.
- § 304(c) (pre-1978 grants): termination in the 5-year period beginning at the end of 56 years from the copyright, or Jan 1, 1978, whichever comes later; the 2-to-10-year service and pre-effective-date recordation rules of § 304(c)(4)/(a)(4) apply.
- § 304(d): if the § 304(c) window was missed but the work's copyright had not yet been restored, a termination in the 5-year period beginning 75 years from the copyright; special rules for 1947–1954 works.
- The desk seeds several seeded grants with `execution_date` in the past so their termination windows fall in the simulated present; `file_termination_notice` validates both the effective-date window and the service window relative to `today`, and enforces `recorded_at < effective_date`.

**Deposit rules (17 U.S.C. § 407/408; Circular 7d):** published works require two complete copies of the best edition (electronic deposit satisfies most online-filed published works; identifying material may be acceptable for certain pictorial/architectural works); unpublished works require one copy; the deposit form must match the work type. `submit_deposit` enforces these.

## 6. Reference Data

**Fee schedule** (amounts in cents; from the Copyright Office fee schedule — Circular 4):
| fee_type | amount_cents |
|---|---|
| single | 4500 |
| standard | 6500 |
| group | 6500 |
| pre_registration | 30000 |
| supplementary | 14000 |
| added_handling | 88000 |
| recordation_base | 12500 |
| recordation_per_additional_title | 2500 |
| reconsideration_first | 8000 |
| reconsideration_appeal | 1000 |
| certificate_additional | 2500 |

**work_types → class_codes** (the registration class prefixes; `u` = unpublished variant):
| work_type | class_codes |
|---|---|
| literary | TX, TXu |
| musical | PA, PAu |
| dramatic | PA, PAu |
| pantomime_choreographic | PA, PAu |
| motion_picture_audiovisual | PA, PAu |
| sound_recording | SR, SRu |
| pictorial_graphic_sculptural | VA, VAu |
| architectural | VA, VAu |
| serial | SE, SEu |
| group/nonclass | GR |

**application_types:** standard, single, group, pre_registration.

**correspondence_kinds:** request_to_correct, request_for_information, notice_of_refusal_final, notice_of_refusal_nonfinal, reconsideration_decision, certificate_issuance_notice.

**reconsideration_stages:** first, appeal.

**recordation_document_types:** assignment, exclusive_license, mortgage_security_interest, other.

**termination_statutes:** `203`, `304c`, `304d`.

**deadline_types & bases:**
| type | basis |
|---|---|
| correspondence_response | examiner-set business-day due |
| statutory_damages_deadline | 17 U.S.C. § 412 (3 months post-publication / pre-infringement) |
| recordation_priority_window | 17 U.S.C. § 205(d) (1 month US / 2 months foreign) |
| termination_service_window | § 203(a)(4) / § 304(c)(4) (2–10 years before effective date) |
| termination_recordation_before_effective | § 203(b)(3) |
| prereg_registration_followup | § 411(b)/Office policy (2 years post-publication) |
| reconsideration_response | § 202.5-style review response period |

**pre_registration_categories:** motion_picture, sound_recording, literary, musical, computer_program, advertising_or_marketing_photograph (17 U.S.C. § 411(b)(2)).

**holiday_calendar** (seed): New Year's, MLK Day, Washington's Birthday, Memorial Day, Juneteenth, Independence Day, Labor Day, Columbus Day, Veterans Day, Thanksgiving, Christmas — 2026 dates.

**claim_decision_statuses, fee_statuses, certificate_statuses, deposit_kinds** — closed enums as in entities.

Each table ships 10–20 rows (the fee, class, correspondence, and deadline tables above have those; work_types 9 rows; pre-reg categories 6; holiday 11; status enums as listed).

## 7. Response Examples

Response bodies follow an eCO/REST-style JSON API. **Success — `file_application`** (201):
```json
{
  "application_id": "app_2f8c1a9e",
  "status": "submitted",
  "application_type": "standard",
  "claim": {
    "claimant_id": "clm_51ad7b",
    "work_id": "wrk_90c4e2f1",
    "title": "A Field Guide to Coastal Grasses",
    "class_code": "TX",
    "authors": [{"name": "Lisbeth Amaro", "work_for_hire": false}],
    "publication_status": "published",
    "publication_date": "2026-03-15"
  },
  "effective_date": null,
  "registration_number": null,
  "fee": {"fee_id": "fee_3e01", "fee_type": "standard", "amount_cents": 6500, "status": "pending"},
  "deposit": null,
  "correspondence_open": false,
  "created_at": "2026-10-02T11:20:00Z",
  "updated_at": "2026-10-02T11:20:00Z"
}
```

**Success — `receive_registration_certificate`** (200), showing the effective date tie to § 410(d):
```json
{
  "registration_id": "reg_77a1",
  "application_id": "app_2f8c1a9e",
  "registration_number": "TX0001234567",
  "class": "TX",
  "title": "A Field Guide to Coastal Grasses",
  "claimant": "Lisbeth Amaro",
  "effective_date": "2026-10-02",
  "certificate_issued_at": "2026-10-09",
  "certificate_status": "issued",
  "is_preregistration": false
}
```

**List envelope — `list_applications`** (200):
```json
{
  "items": [
    {
      "application_id": "app_54bb",
      "status": "requires_information",
      "application_type": "single",
      "title": "Deep Basin Echoes",
      "effective_date": null,
      "registration_number": null,
      "fee": {"status": "paid", "amount_cents": 4500},
      "correspondence_open": true
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

**Success — `record_document`** (200), priority window:
```json
{
  "recordation_id": "rec_a9f2",
  "recordation_number": "V3987P432",
  "document_title": "Assignment of Copyright in 'Deep Basin Echoes'",
  "document_type": "assignment",
  "parties": [{"role": "grantor", "name": "Lisbeth Amaro"}, {"role": "grantee", "name": "Tidewater Press LLC"}],
  "titles": ["Deep Basin Echoes"],
  "execution_date": "2026-11-01",
  "recordation_date": "2026-11-20",
  "fee": {"fee_type": "recordation", "amount_cents": 12500, "status": "paid"},
  "priority_deadline": {"due_at": "2026-12-01", "basis_citation": "17 U.S.C. § 205(d)"},
  "conflicting_claim_flag": false
}
```

**Error envelope** (400):
```json
{
  "error": {
    "code": "VALIDATION",
    "message": "Mrs. Dalloway: value 'motion_picture' for class_code 'TXu' is invalid; class_code must agree with work_type 'literary'.",
    "details": [{"field": "class_code", "reason": "work_type/class_code mismatch"}],
    "request_id": "req_40c1"
  }
}
```

**State/conflict error** (409):
```json
{
  "error": {
    "code": "STATE",
    "message": "application app_2f8c1a9e is 'registered'; a registered claim may not be amended in place — file a supplementary registration (Form CA).",
    "details": [{"field": "application_id", "reason": "state_transition_forbidden"}],
    "request_id": "req_40c2"
  }
}
```

**Deadline inventory row — `list_deadlines`** (200):
```json
{
  "items": [
    {
      "deadline_id": "dln_011",
      "type": "termination_service_window",
      "subject_type": "termination_notice",
      "subject_id": "trm_31f8",
      "due_min": "2026-07-01",
      "due_at": "2034-07-01",
      "basis_citation": "17 U.S.C. § 203(a)(4)(A)",
      "status": "open"
    },
    {
      "deadline_id": "dln_012",
      "type": "statutory_damages_deadline",
      "subject_type": "registration_application",
      "subject_id": "app_2f8c1a9e",
      "due_at": "2026-06-15",
      "basis_citation": "17 U.S.C. § 412",
      "status": "overdue"
    }
  ],
  "total": 2
}
```

**Compliance roll-up — `check_compliance`** (200):
```json
{
  "violations": [
    {"type": "OVERDUE_CORRESPONDENCE", "subject_id": "cor_77d", "detail": "request_to_correct due 2026-10-01 unanswered", "citation": "17 U.S.C. § 410"}
  ],
  "open_obligations": [
    {"type": "TERMINATION_RECORDATION", "subject_id": "trm_31f8", "due": "2034-07-01", "citation": "17 U.S.C. § 203(b)(3)"}
  ],
  "statutory_damages_exposure": 2
}
```