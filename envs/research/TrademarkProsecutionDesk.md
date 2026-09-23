# TrademarkProsecutionDesk — Environment Specification

## 1. Direction

**TrademarkProsecutionDesk**: a trademark-prosecution and post-registration docketing desk for a single US IP practice, faithfully reproducing the USPTO **TSDR** case-status model ([USPTO TSDR API](https://www.goalieip.com/tsdr-api), [TSDR response schemas](https://github.com/smcronin/uspto-cli/blob/master/docs/tsdr-api/response-schemas.md)), the **Trademark Center / TEAS** filing workflow and its statutory response clocks ([USPTO §1(a) timeline](https://www.uspto.gov/trademarks/trademark-timelines/section-1a-timeline-application-based-use-commerce), [Keeping your registration alive](https://www.uspto.gov/trademarks/maintain/keeping-your-registration-alive)), the **TTAB** opposition docket ([Filing with TTAB](https://www.uspto.gov/trademarks/trademark-trial-and-appeal-board/filing-ttab)), and the **Assignment Center** ownership chain ([Trademark APIs reference](https://github.com/davila7/claude-code-templates/blob/main/cli-tool/components/skills/scientific/uspto-database/references/trademark_api.md)).

**Gap filled:** the entire `ip` domain is uncovered — there is no environment for trademark/patent prosecution anywhere in the catalogue, and no existing environment models a *register* whose state changes only when a third party (examiner, opposer, assignor, post-registration examiner) acts. This is the natural counterpart to the legal and academic desks: a compliance-clock-driven docket whose inbound events are examiner letters and TTAB filings.

## 2. Overview

The desk is the practice's system of record for a portfolio of client **matters** (trademark applications and registrations). Each matter is keyed on a USPTO **serial number** (Madrid-based matters use serials beginning `79`, per the [USPTO Madrid guidance](https://www.uspto.gov/trademarks/maintain/keeping-your-registration-alive)) and, once registered, a **registration number**. A matter owns its **mark classes** (Nice-class goods/services statements), **office actions** received from the examiner, **filing records** for everything the practice transmits, **extension requests** (Statement-of-Use), **TTAB proceedings**, and an **assignment** chain of title.

Two ledgers run side by side. The *matter ledger* is the practice's own docket: deadlines, filings, extensions, ownership. The *register ledger* is USPTO's: status codes, prosecution history, the published TMOG record. `get_registry_record` reconciles the two and emits field-sync warnings when the practice has advanced something the register has not yet reflected — exactly the reconcile-and-warn pattern of the existing `ClinicalTrialSiteRegulatoryDesk`/`JournalProductionRightsTracker` desks.

Everything is driven by statutory clocks: the 3-month (extendable once to 6-month) office-action response period under [37 CFR 2.62](https://www.law.cornell.edu/cfr/text/37/2.62); the 30-day opposition period after TMOG publication; the 6-month Notice-of-Allowance/Statement-of-Use window with up to five 6-month extensions capped at 36 months from NOA ([TMEP 1108.01](https://www.bitlaw.com/source/tmep/1108_01.html)); the 5th–6th-year §8 window and the 9th–10th-year combined §8/§9 window with 6-month grace periods; and the 2-month petition-to-revive window after a Notice of Abandonment.

## 3. Entities

Field names are the environment's own `snake_case`. Where a field projects a USPTO/TSDR field, the TSDR model name is given in parentheses — those names are preserved verbatim in the register projection returned by `get_registry_record` and `search_registry_marks`.

### 3.1 PracticeProfile (read-only seed)
Purpose: the practice's docketing configuration and the simulated clock that every deadline computation reads. Never mutated.
Source: USPTO customer-number practice model, [USPTO fee schedule](https://www.uspto.gov/learning-and-resources/fees-and-payment/uspto-fee-schedule), [USPTO §1(a) timeline](https://www.uspto.gov/trademarks/trademark-timelines/section-1a-timeline-application-based-use-commerce).

| field | type | constraints / default | description |
|---|---|---|---|
| `firm_name` | string | required | Practice name |
| `firm_customer_number` | string | `^\d{5,6}$` | USPTO customer number used on filings |
| `attorney_of_record` | dict | `{name, bar_number, email}` | Attorney of record for the portfolio |
| `docketing_email` | string | required | Where courtesy reminders are routed |
| `policy_windows` | dict | see below | Named windows used by every deadline derivation |
| `fee_schedule_usd` | dict | see 6.11 | Per-class fees, keyed by fee code |
| `today` | string (date) | default `2026-03-02` | Simulated current date; basis of every `days_remaining` and status bucket |

`policy_windows`: `office_action_response_days` 90, `office_action_extension_days` 90, `office_action_max_response_days` 180, `sou_window_days` 180, `sou_max_extensions` 5, `sou_max_total_months` 36, `opposition_period_days` 30, `opposition_max_extension_days` 180, `opposition_answer_days` 40, `revival_window_days` 60, `post_registration_response_days` 180, `madrid_refusal_window_months` 18, `madrid_response_months` 3.
Sources: [37 CFR 2.62](https://www.law.cornell.edu/cfr/text/37/2.62); [USPTO response forms](https://www.uspto.gov/trademarks/apply/response-forms); [Intent to use (ITU) forms](https://www.uspto.gov/trademarks/apply/intent-use-itu-forms); [TMEP 1108.01](https://www.bitlaw.com/source/tmep/1108_01.html); [USPTO §1(a) timeline](https://www.uspto.gov/trademarks/trademark-timelines/section-1a-timeline-application-based-use-commerce); [TTAB opposition guide](https://globaltrademarkcompany.com/blog/trademark-opposition-ttab-guide); [TMEP 1904.03(a)](https://www.bitlaw.com/source/tmep/1904_03_a.html); [WIPO Guide to the Madrid System, pub. 455](https://www.wipo.int/edocs/pubdocs/en/wipo-pub-455-2024-en-guide-to-the-madrid-system-international-registration-of-marks-under-the-madrid-protocol.pdf).

### 3.2 TmMatter
Purpose: root aggregate — one client trademark application or registration. Source: TSDR `TradeMarkAppln` model + TM5 status descriptors.

| field | type | constraints / default | description |
|---|---|---|---|
| `matter_id` | string | `^TM-\d{4}-\d{4}$` | Firm docket identifier |
| `client_name` | string | required | Client (owner of record) |
| `serial_number` | string | `^\d{8}$`; Madrid-based begin `79` | USPTO application serial number (TSDR `ApplicationNumber`) |
| `registration_number` | string | `^\d{7}$`; null until registered | USPTO registration number (TSDR `RegistrationNumber`) |
| `international_registration_number` | string | null unless basis is `66(a)` | WIPO international registration number |
| `mark_text` | string | required | Wording of the mark (TSDR `MarkVerbalElementText`) |
| `mark_drawing_code` | string | one of `mark_drawing_codes` | `4000` standard character, `3000` stylized, `2000` design (TSDR `MarkDrawingCode`) |
| `transaction_type` | string | `application` \| `registration` | TSDR transaction type |
| `filing_bases` | list[string] | ⊆ `filing_bases`; `66(a)` may not be combined | Section 1(a)/1(b)/44(d)/44(e)/66(a) |
| `filing_date` | string (date) | not after today | TSDR `ApplicationDate` |
| `international_registration_date` | string (date) | null unless `66(a)` | Madrid `66(a)` registration date |
| `status_code` | integer | one of `status_codes` | TSDR/TSDR status code, e.g. `630`, `641`, `700` |
| `status_description` | string | from `status_codes` | Verbatim code description |
| `tm5_status_descriptor` | string | one of `tm5_status_descriptors` | TM5 Common Status Descriptor |
| `live_dead` | string | `LIVE` \| `DEAD` | Register live/dead flag |
| `status_date` | string (date) | required | TSDR `MarkCurrentStatusDate` |
| `current_location` | string | e.g. `Trademark Examining Attorney`, `Post Registration`, `TTAB` | TSDR current location |
| `examiner_name` | string | nullable | Assigned examining attorney |
| `publication_date` | string (date) | null until published | TMOG publication date |
| `opposition_deadline` | string (date) | derived: `publication_date` + 30 days | Base opposition window end |
| `opposition_extension_expires_at` | string (date) | ≤ `publication_date` + 180 days | Latest date a potential opposer may still file |
| `notice_of_allowance_date` | string (date) | null unless `688`/`689`/`690` | NOA issue date |
| `sou_deadline` | string (date) | derived: NOA date + 180 days, rolled by grants | Current Statement-of-Use deadline |
| `registration_date` | string (date) | null until registered | TSDR `RegistrationDate` |
| `abandonment_date` | string (date) | nullable | Date of abandonment |
| `abandonment_reason` | string | nullable; one of `abandonment_reasons` | Reason |
| `cancellation_date` | string (date) | nullable | Date a registration was cancelled |
| `renewal_due_date` | string (date) | null until registered | End of the next 9th–10th-year combined §8/§9 window |
| `applicants_owners` | list[dict] | `{party_type, name, entity_type, address, domicile_country}` | TSDR `Owners` / `Correspondents` |
| `class_count` | integer | ≥1 | Count of active mark classes |
| `filing_receipt_date` | string (date) | required | TSDR-style receipt date |
| `created_at` | string (datetime) | set at creation | |
| `updated_at` | string (datetime) | set on mutation | |
| `external_id` | string | unique, nullable | Client-matter alignment key |

### 3.3 MarkClass
Purpose: one Nice-class goods/services statement carrying its own basis and use dates. Source: [WIPO Nice Classification](https://www.wipo.int/en/web/madrid-system/how_to/file/madrid-system-filing-international-trademark-applications-classification-of-goods-and-services), TSDR `GoodsAndServices`.

| field | type | constraints / default | description |
|---|---|---|---|
| `mark_class_id` | string | `^MC-\d{4}$` | Identifier |
| `matter_id` | string | FK | Owning matter |
| `class_number` | integer | 1–45 | International (Nice) class |
| `class_type` | string | `goods` \| `services` | Classes 1–34 goods, 35–45 services |
| `class_heading` | string | from `nice_classes` | Verbatim Nice class heading |
| `goods_services_text` | string | required, ≤ 5000 chars | Verbatim identification |
| `basis` | string | one of `filing_bases` | Basis applicable to this class |
| `first_use_anywhere_date` | string (date) | required when `basis = 1(a)` | |
| `first_use_in_commerce_date` | string (date) | required when `basis = 1(a)` | |
| `specimen_count` | integer | ≥0, default 0 | Specimens on file |
| `status` | string | `active` \| `deleted` \| `suspended`; default `active` | |
| `deleted_reason` | string | nullable | Set by §7 deletion |
| `external_id` | string | unique, nullable | |

### 3.4 OfficeAction
Purpose: the inbound examiner letter and the counterparty record that opens the response clock. Source: [USPTO §1(a) timeline](https://www.uspto.gov/trademarks/trademark-timelines/section-1a-timeline-application-based-use-commerce), [37 CFR 2.62](https://www.law.cornell.edu/cfr/text/37/2.62), [TMEP 711](https://www.bitlaw.com/source/tmep/711.html).

| field | type | constraints / default | description |
|---|---|---|---|
| `office_action_id` | string | `^OA-\d{4}$` | Identifier |
| `matter_id` | string | FK | Owning matter |
| `issue_date` | string (date) | not after today | Office action issue ("mail") date |
| `action_type` | string | one of `office_action_types` | `non_final`, `final`, `examiner_amendment`, `suspension_inquiry`, `suspension_letter`, `priority_action`, `post_registration`, `notice_of_unresponsive_amendment` |
| `refusal_grounds` | list[string] | ⊆ `refusal_grounds` | Statutory refusals raised |
| `requirements` | list[string] | ⊆ `office_action_requirements` | Requirements/objections raised |
| `response_due_date` | string (date) | derived issue_date + 90 days | Statutory response deadline |
| `extended_due_date` | string (date) | ≤ issue_date + 180 days | Set when an extension is granted |
| `response_received_date` | string (date) | nullable | Set by `file_office_action_response` |
| `response_entered_status_code` | integer | one of `status_codes` (e.g. `661`, `663`) | Register code on entry of the response |
| `status` | string | `awaiting_response` \| `response_received` \| `response_accepted` \| `response_refused` \| `abandoned`; default `awaiting_response` | |
| `document_url` | string | nullable | TSDR `UrlPathList` document link |
| `mailroom_date` | string (date) | equals `issue_date` | TSDR `MailRoomDate` projection |

### 3.5 FilingRecord
Purpose: the outbound ledger — everything the practice transmits. Source: TEAS/Trademark Center submission types, TSDR document metadata model (`DocumentTypeCode`, `CategoryTypeCode`).

| field | type | constraints / default | description |
|---|---|---|---|
| `filing_id` | string | `^FR-\d{4}$` | Identifier |
| `matter_id` | string | FK | Owning matter |
| `filing_type` | string | one of `filing_types` | `application`, `office_action_response`, `voluntary_amendment`, `statement_of_use`, `sou_extension`, `section_8`, `section_8_and_9`, `section_9`, `section_15`, `section_7`, `assignment`, `petition_to_revive`, `opposition_answer`, `madrid_response` |
| `submission_method` | string | one of `submission_methods` | `teas_plus`, `teas_standard`, `teas_international`, `madrid_mm`, `ttab_estta`, `paper` |
| `filed_date` | string (date) | not after today | Transmission date |
| `classes_paid` | integer | ≥1 for filing types that are class-fee-bearing | |
| `fee_amount_usd` | number | ≥0, default 0 | Total fee |
| `status` | string | `submitted` \| `formalized` \| `incomplete` \| `refused` \| `accepted` \| `abandoned`; default `submitted` | |
| `formal`… | | | |

(Full field set continues: `irregularities` list[string] — Madrid informal-notification items; `document_ids` list[string]; `document_type_code`: string; `category_type_code`: string; `scan_date_time`: datetime; `total_page_quantity`: integer; `source_system`: string, default `TEAS`/`TTAB`; `external_id`: string, nullable.)
Sources: [Intent to use (ITU) forms](https://www.uspto.gov/trademarks/apply/intent-use-itu-forms), [TSDR response schemas](https://github.com/smcronin/uspto-cli/blob/master/docs/tsdr-api/response-schemas.md).

### 3.6 ExtensionRequest
Purpose: the Statement-of-Use extension state machine (max five, 36-month cap). Source: [Intent to use (ITU) forms](https://www.uspto.gov/trademarks/apply/intent-use-itu-forms), [TMEP 1108.01](https://www.bitlaw.com/source/tmep/1108_01.html), USPTO codes `718`–`722` / `730`–`734`.

| field | type | constraints / default | description |
|---|---|---|---|
| `extension_id` | string | `^EXT-\d{4}$` | Identifier |
| `matter_id` | string | FK | Owning matter |
| `extension_number` | integer | 1–5 | Sequence, per `sou_max_extensions` |
| `filed_date` | string (date) | required | |
| `granted` | boolean | default false | Set by grant/refusal |
| `new_due_date` | string (date) | ≤ NOA date + 36 months | Extended SOU deadline |
| `fee_amount_usd` | number | per `fee_schedule_usd.sou_extension_per_class` × classes | |
| `status` | string | `filed` \| `granted` \| `refused` \| `withdrawn`; default `filed` | |
| `refusal_reason` | string | nullable | |

### 3.7 OppositionProceeding
Purpose: an inbound TTAB proceeding (or the practice's own filing), with its answer clock. Source: [Filing with TTAB](https://www.uspto.gov/trademarks/trademark-trial-and-appeal-board/filing-ttab), [Choosing your ESTTA form](https://www.uspto.gov/trademarks/ttab/index-estta-forms), [TTAB opposition guide](https://globaltrademarkcompany.com/blog/trademark-opposition-ttab-guide).

| field | type | constraints / default | description |
|---|---|---|---|
| `proceeding_id` | string | `^TTAB-\d{8}$` | Real TTAB numbering, e.g. `TTAB-91287654` |
| `matter_id` | string | FK | Matter whose mark is challenged |
| `proceeding_type` | string | one of `ttab_proceeding_types` | `opposition`, `cancellation`, `concurrent_use`, `ex_parte_appeal`, `interference` |
| `opposing_party` | dict | `{name, address, counsel_name}` | Party adverse to the matter |
| `grounds` | list[string] | ⊆ `ttab_grounds` | Pleaded grounds |
| `filed_date` | string (date) | required | Institution/filing date |
| `answer_due_date` | string (date) | derived `filed_date` + 40 days | Answer deadline |
| `answer_filed_date` | string (date) | nullable | Set by `respond_to_opposition` |
| `status` | string | `instituted` \| `answer_due` \| `discovery` \| `testimony` \| `briefing` \| `decided_for_applicant` \| `decided_against_applicant` \| `dismissed` \| `settled` \| `suspended`; default `instituted` | |
| `estta_filings` | list[dict] | `{filed_date, filing_name, sequence_number}` | ESTTA sequence ledger |
| `decision_date` | string (date) | nullable | |

### 3.8 AssignmentRecord
Purpose: chain of title. Source: [Trademark APIs reference — Assignment Search](https://github.com/davila7/claude-code-templates/blob/main/cli-tool/components/skills/scientific/uspto-database/references/trademark_api.md), [Assignment Center](https://assignmentcenter.uspto.gov/search/trademark).

| field | type | constraints / default | description |
|---|---|---|---|
| `assignment_id` | string | `^ASG-\d{4}$` | Identifier |
| `matter_id` | string | FK | Conveyed property |
| `reel_frame` | string | `^\d{5,6}/\d{4}$` | USPTO reel/frame (`reelFrame`) |
| `conveyance_type` | string | one of `conveyance_types` | E.g. `ASSIGNMENT OF ASSIGNORS INTEREST` (`conveyanceText`) |
| `execution_date` | string (date) | required (`executionDate`) | |
| `recorded_date` | string (date) | set on recording (`recordedDate`) | |
| `assignors` | list[dict] | `{name, execution_date}`, ≥1 | |
| `assignees` | list[dict] | `{name}`, ≥1 | |
| `property_numbers` | list[string] | serial/registration numbers conveyed | |
| `domestic_representative` | string | nullable | |
| `status` | string | `pending` \| `recorded` \| `rejected` \| `corrected`; default `pending` | |
| `recorded_by` | string | nullable | |

### 3.9 DocketDeadline (derived, never stored)
Purpose: the dated inventory row, one per open obligation. Source: composite of all clocks above.

`deadline_id` (`^DDL-\d{5}$`), `matter_id`, `category` (⊆ `deadline_categories`: `office_action_response`, `response_extension`, `sou`, `sou_extension_window`, `opposition_period`, `opposition_answer`, `registration`, `section_8`, `section_8_and_9`, `section_15_optional`, `post_registration_response`, `madrid_response`, `petition_to_revive`), `obligation` (string), `regulation` (string citation), `basis_date` (date), `due_date` (date), `grace_end_date` (date, nullable), `days_remaining` (number, negative = overdue), `status` (`upcoming`|`due_soon`|`overdue`|`met`|`missed`|`waived`|`extended`), `entity_ref` (string).

### 3.10 ProsecutionEvent (derived/appended ledger)
Purpose: the docket's prosecution history, TSDR-projection shaped. Fields: `event_id` (`^EV-\d{4}$`), `matter_id`, `event_date` (TSDR `MailRoomDate`), `document_type_code` (TSDR `DocumentTypeCode`), `document_type_code_description` (TSDR `DocumentTypeCodeDescriptionText`), `description` (TSDR `DocumentTypeDescriptionText`), `category_type_code` (TSDR `CategoryTypeCode`), `total_page_quantity` (integer), `source_system` (TSDR `SourceSystem`), `origin` (`firm`|`uspto`|`ttab`|`third_party`), `document_url`.
Source: [TSDR document metadata model](https://github.com/smcronin/uspto-cli/blob/master/docs/tsdr-api/response-schemas.md).

### 3.11 RegistryMark (external register search projection, read-only)
Purpose: citeable marks discovered on the register — used for clearance searches and for grounding a §2(d) refusal. Fields, in TSDR casing: `ApplicationNumber`, `ApplicationDate`, `RegistrationNumber`, `RegistrationDate`, `MarkVerbalElementText`, `MarkDrawingCode`, `MarkCurrentStatusCode`, `MarkCurrentStatusExternalDescriptionText`, `MarkCurrentStatusDate`, `GoodsAndServices[].{InternationalClass, GoodsAndServicesText}`, `Owners[].{PartyName, PartyType}`, `liveDead`.
Source: [TSDR response schemas](https://github.com/smcronin/uspto-cli/blob/master/docs/tsdr-api/response-schemas.md), [Trademark APIs reference](https://github.com/davila7/claude-code-templates/blob/main/cli-tool/components/skills/scientific/uspto-database/references/trademark_api.md).

## 4. Tools

Every tool below advances one of four core use cases: **(A)** file and prosecute an application through examination to publication; **(B)** perfect an intent-to-use filing through the NOA/SOU chain to registration; **(C)** defend the matter against a TTAB opposition; **(D)** maintain and convey a registration. Recovery paths are `extend_response_period`, `file_extension_of_time`, and `file_petition_to_revive`.

### Discovery / configuration

**`get_practice_profile`** — Use case A–D precondition. No parameters. Returns the practice record, `policy_windows`, `fee_schedule_usd`, and `today`. Never errors, never mutates. *(Analogous to `get_site_profile`, `get_journal`.)*

**`get_reference_data`** — Discovery of controlled vocabularies. Parameters: `table` (string, one of the tables in §6; omit for all), `query` (string filter), `limit` (integer, default 50). Unknown table → `404 UNKNOWN_TABLE`. *(Selects only the vocabularies the deadline and filing rules actually consume; drops TSDR's ~292 Swagger models and its bulk-data/multimedia branches.)*

**`list_matters`** — The dated inventory entry point. Parameters: `status_code` (int), `live_dead` (string), `tm5_status_descriptor` (string), `owner_query` (string), `due_before` (date), `overdue_only` (bool, default false), `page_size` (int, default 20, 1–100), `page_token` (string). Returns a TSDR multi-status envelope (`transactionList`, `size`, `oversized`, `missedElements`) of matter rows each carrying `next_due`. Invalid filter → `400 INVALID_FILTER`.

**`get_matter`** — Full docket record. Parameters: `matter_id` (string) **or** `serial_number`/`registration_number` (exactly one). Returns the matter with nested `mark_classes`, `office_actions`, `filings`, `extension_requests`, `proceedings`, `assignments`, and `counts`. Unknown → `404 MATTER_NOT_FOUND`; overlapping identifiers → `400 INVALID_IDENTIFIER`.

**`list_deadlines`** — The dated obligations. Parameters: `matter_id` (nullable — omit for portfolio-wide), `category` (string), `horizon_days` (int, default 30), `include_overdue` (bool, default true). Each row carries `due_date`, `grace_end_date`, `days_remaining`, `status`, `regulation`, `entity_ref`. Unknown matter → `404 MATTER_NOT_FOUND`.

**`list_office_actions`** — Discovery of `office_action_id`s and unresponded examiner letters. Parameters: `matter_id`, `status`, `awaiting_response_only` (bool, default false). Unknown matter → `404 MATTER_NOT_FOUND`.

**`list_events`** — The prosecution-history ledger for a matter, filtered by `origin` and `document_type_code`; paginated. Verification tool (proves a filing landed). Unknown matter → `404 MATTER_NOT_FOUND`.

**`search_registry_marks`** — Discovers citeable marks and their serial numbers on the register (which `get_registry_mark` and `record_office_action` then consume). Parameters: `query` (string, mark wording), `owner` (string), `class_number` (int), `live_dead` (string), `page` (int, default 1), `page_size` (int, default 20). Returns a `ResultList`-style envelope. Empty query and empty owner → `400 INVALID_FILTER`.

**`get_registry_mark`** — One mark's full register record. Parameters: `serial_number` (string) or `registration_number` (string). Unknown → `404 MARK_NOT_FOUND`.

**`search_assignments`** — Ownership-chain discovery. Parameters: `property_number` (string), `assignee_name` (string), `conveyance_type` (string), `recorded_from`/`recorded_to` (dates). Mirrors `GET /v1.4/assignment/application/{number}` and `POST /v1.4/assignment/search`. Returns a list of assignment records using the documented `reelFrame`/`conveyanceText` vocabulary.

### Core state advance

**`create_application`** — Use case A opener. Parameters: `client_name`, `mark_text`, `mark_drawing_code` (default `4000`), `filing_bases` (list), `filing_date`, `international_registration_number`/`international_registration_date` (required iff `66(a)`), `mark_classes` (list of `{class_number, goods_services_text, basis, first_use_anywhere_date, first_use_in_commerce_date}`), `submission_method` (default `teas_plus`), `external_id`. Behavior: allocates a `serial_number` beginning `79` when `66(a)`; validates every class against `nice_classes` and every basis against `filing_bases`; rejects `66(a)` combined with any other basis; requires first-use dates for every `1(a)` class. Sets `status_code` `630`, `tm5_status_descriptor` `LIVE/APPLICATION/Awaiting Examination`. Creates a `FilingRecord` of type `application` and an `EV` event `origin=firm`. Errors: `422 UNKNOWN_NICE_CLASS`, `422 INVALID_BASIS_COMBINATION` (reg. `15 U.S.C. §1141f`), `422 MISSING_FIRST_USE_DATE`, `409 SERIAL_ALREADY_DOCKETED`.

**`record_office_action`** — Docket an inbound examiner letter and open the 3-month clock. Parameters: `matter_id`, `issue_date`, `action_type`, `refusal_grounds` (list), `requirements` (list), `citing_marks` (list of `{serial_number, class_number}` — each must resolve via the register), `document_url`. Behavior: creates the `OfficeAction` with `response_due_date = issue_date + 90 days`; sets the matter `status_code` from `action_type` (`641` non-final, `645` final, `653` suspension letter, `651` suspension inquiry, `658` priority action, `666` notice of unresponsive amendment) and the matching TM5 descriptor; appends a `uspto`-origin event; creates the `office_action_response` deadline. Errors: `404 MATTER_NOT_FOUND`, `409 MATTER_DEAD` (a dead matter cannot receive an office action), `422 UNKNOWN_REFUSAL_GROUND`, `422 CITED_MARK_NOT_FOUND`, `409 OFFICE_ACTION_ALREADY_PENDING` (an awaiting-response office action already exists).

**`file_office_action_response`** — Use case A core advance. Parameters: `office_action_id`, `filed_date`, `submission_method` (default `teas_standard`), `classes_paid` (int), `amendments` (dict — e.g. `{goods_services_text, disclaimer, mark_drawing_code, basis_change}`), `evidence_refs` (list), `note`. Behavior: requires the office action `status = awaiting_response`; requires an effective due date (`extended_due_date` if set, else `response_due_date`) not passed unless `filed_date` is within the extension-request path; creates a `FilingRecord` of type `office_action_response`, sets `response_received_date`, sets the office action to `response_received`, stamps the linked deadline `met`, sets the matter code to `661` (response after non-final entered) or `663` (after final entered), and closes the matter's `extend_response_period` eligibility. Refusals: `409 RESPONSE_PERIOD_EXPIRED` with the effective due date and the revival path; `409 ALREADY_RESPONDED`; `422 MISSING_FIRST_USE_DATE` when a `1(b)→1(a)` basis amendment lacks them.

**`extend_response_period`** — Recovery path for the office-action clock. Parameters: `office_action_id`, `requested_date`, `classes_paid`. Behavior: grants the single 3-month extension permitted by [37 CFR 2.62](https://www.law.cornell.edu/cfr/text/37/2.62), charging `fee_schedule_usd.office_action_extension_per_class` × `classes_paid`; sets `extended_due_date`, refuses a total beyond 180 days from issue, updates the deadline to `extended`. Refusals: `409 EXTENSION_ALREADY_GRANTED`, `422 EXTENSION_BEYOND_MAXIMUM` (reg. `15 U.S.C. §1062(b)(2)-(3)`), `409 RESPONSE_PERIOD_EXPIRED` (an extension may not be requested after the base period lapses).

**`docket_publication`** — Records TMOG publication and opens the opposition window. Parameters: `matter_id`, `publication_date`, `opposition_extension_expires_at` (nullable, ≤ publication + 180 days). Behavior: sets `publication_date`, computes `opposition_deadline = publication_date + 30 days`, sets matter code `686`, creates the `opposition_period` deadline. Errors: `409 NOT_APPROVED_FOR_PUBLICATION` (matter code is not `680`/`681`/`682`), `422 INVALID_EXTENSION_DATE`.

**`record_opposition`** — Use case C opener: docket an inbound TTAB proceeding. Parameters: `matter_id`, `proceeding_type` (default `opposition`), `proceeding_number`, `opposing_party` (dict), `grounds` (list), `filed_date`, `estta_filing_name`. Behavior: requires `filed_date` ≤ `opposition_extension_expires_at` for an `opposition`; creates the `OppositionProceeding` with `answer_due_date = filed_date + 40 days`; sets the matter code `774` (`OPPOSITION PENDING`, or `790` for cancellation), suspends the registration clock, and creates the `opposition_answer` deadline. Errors: `409 OPPOSITION_PERIOD_CLOSED`, `422 UNKNOWN_GROUND`, `422 PROCEEDING_TYPE_NOT_ALLOWED` (a cancellation requires a registered matter).

**`respond_to_opposition`** — Advances the TTAB proceeding. Parameters: `proceeding_id`, `filed_date`, `defenses` (list), `note`. Behavior: sets `answer_filed_date`, `status = discovery`, appends an ESTTA ledger entry, stamps the `opposition_answer` deadline `met`, and records a `FilingRecord` of type `opposition_answer` with `submission_method = ttab_estta`. Refusals: `409 ANSWER_ALREADY_FILED`, `422 ANSWER_PERIOD_EXPIRED` (unless `consent_to_extend` true is supplied with the adverse party's stipulation).

**`docket_notice_of_allowance`** — Use case B opener. Parameters: `matter_id`, `issue_date`. Behavior: requires a `1(b)` basis matter whose matter code is `686` (published) with no pending opposition; sets `notice_of_allowance_date`, matter code `688`, `tm5_status_descriptor` `LIVE/APPLICATION/Published for Opposition`, and `sou_deadline = issue_date + 180 days`; creates the `sou` deadline. Errors: `409 NO_ITU_BASIS`, `409 OPPOSITION_PENDING`.

**`file_extension_of_time`** — Use case B extension path. Parameters: `matter_id`, `filed_date`, `classes_paid`. Behavior: sets `extension_number = prior+1`; refuses beyond 5; grants, rolls `sou_deadline` forward 180 days, refuses a resulting deadline beyond NOA + 36 months; charges `sou_extension_per_class`. Refusals: `409 SOU_EXTENSION_LIMIT_REACHED` (reg. `TMEP 1108.01`), `422 EXTENSION_BEYOND_THIRTY_SIX_MONTHS`, `409 SOU_WINDOW_CLOSED`.

**`file_statement_of_use`** — Use case B core advance. Parameters: `matter_id`, `filed_date`, `classes_paid`, `use_evidence` (dict keyed by class → `{first_use_anywhere_date, first_use_in_commerce_date, specimen_refs}`). Behavior: requires the SOU deadline not passed (or grace/extension path active); converts each `1(b)` class to `1(a)` with first-use dates; creates a `FilingRecord` of type `statement_of_use`; sets matter code `744`/`818`; creates a `registration` deadline. Refusals: `409 SOU_DEADLINE_PASSED`, `422 MISSING_USE_EVIDENCE`, `422 USE_DATE_AFTER_FILED_DATE`.

**`record_registration`** — Use case B/D bridge. Parameters: `matter_id`, `registration_number`, `registration_date`. Behavior: sets `registration_number`, `registration_date`, `renewal_due_date = registration_date + 10 years`, `transaction_type = registration`, matter code `700`; creates derived `section_8` (5th–6th year, grace +6 months) and `section_8_and_9` (9th–10th year) obligations. Errors: `409 ALREADY_REGISTERED`, `422 LIVE_OPPOSITION_PENDING`, `422 REGISTRATION_NUMBER_IN_USE`.

**`file_maintenance_declaration`** — Use case D core advance. Parameters: `matter_id`, `filing_section` (`8` | `8_and_9` | `9` | `15` | `71`), `filed_date`, `classes_paid`, `goods_deleted` (dict class → list of deleted goods), `specimen_refs` (list), `excusable_nonuse` (bool, default false), `incontestability_claim` (bool, default false). Behavior: validates `filed_date` falls in the window or its 6-month grace period (charging the extra fee); requires a specimen per class unless `excusable_nonuse`; on `8_and_9` requires the §9 renewal; sets matter code `701` (§8 accepted), `702` (§8 & 15), `703` (§15 acknowledged), `706` (§71), or `800` (registered and renewed); stamps the obligation `met`; appends a `FilingRecord`. Refusals: `409 WINDOW_NOT_OPEN`, `409 GRACE_PERIOD_EXPIRED`, `422 MISSING_SPECIMEN`, `422 INCORRECT_SECTION_FOR_DATE` (e.g. a §9 alone in the 5th–6th year).

**`file_section_7_amendment`** — Use case D correction path. Parameters: `matter_id`, `filed_date`, `deletions` (dict class → list), `correction` (dict — e.g. `{mark_drawing_code, disclaimer}`). Behavior: marks deleted goods/services `status = deleted`; appends the §7 request; sets matter code `803` where publication is amended. Refusals: `422 INCORRECTABLE_CHANGE` (a material change to the mark is not a §7 matter), `409 MATTER_DEAD`.

**`abandon_application`** — Terminal action. Parameters: `matter_id`, `abandonment_date`, `reason` (from `abandonment_reasons`), `express` (bool, default false). Behavior: sets matter code `601`/`605` (express) or `602` (failure to respond), `live_dead = DEAD`, `current_location = Abandoned`, cancels all open deadlines, and creates the `petition_to_revive` deadline (`abandonment_date + 60 days`). Errors: `409 MATTER_ALREADY_DEAD`, `409 CANNOT_ABANDON_REGISTRATION` (a registered matter must be surrendered or cancelled, not abandoned).

**`file_petition_to_revive`** — Recovery path for an abandoned matter. Parameters: `matter_id`, `filed_date`, `grounds` (string), `fee_amount_usd`. Behavior: requires `filed_date` within 60 days of the abandonment date; sets matter code `616` (`REVIVED – AWAITING FURTHER ACTION`) and reinstates the interrupted deadline. Refusals: `409 REVIVAL_WINDOW_EXPIRED` (reg. [USPTO §1(a) timeline, step 4b](https://www.uspto.gov/trademarks/trademark-timelines/section-1a-timeline-application-based-use-commerce)), `409 MATTER_NOT_ABANDONED`.

**`record_assignment`** — Use case D ownership advance. Parameters: `matter_id`, `conveyance_type`, `execution_date`, `assignors` (list), `assignees` (list), `property_numbers` (list), `domestic_representative`. Behavior: creates the `AssignmentRecord` as `pending`, then on the same call allocates a `reel_frame` and sets `status = recorded` with `recorded_date = today`; updates the matter's `applicants_owners` to the assignees; appends a `third_party`-origin event. Refusals: `422 EXECUTION_AFTER_RECORDING`, `422 ASSIGNOR_NOT_CURRENT_OWNER` (chain-of-title break), `409 SECURITY_INTEREST_REQUIRES_RELEASE` (a further conveyance on an encumbered matter).

### Verification

**`get_registry_record`** — The register projection and reconciliation. No matter/registration parameters beyond `matter_id`. Returns the released register record in TSDR shape — `TradeMarkAppln` with `ApplicationNumber`, `ApplicationDate`, `RegistrationNumber`, `MarkVerbalElementText`, `MarkCurrentStatusExternalDescriptionText`, `MarkCurrentStatusDate`, `MarkDrawingCode`, `GoodsAndServices`, `Owners`, `ProsecutionHistoryEntry` — plus `field_sync_warnings` naming docketed changes the register does not yet reflect, and `record_verification_date`. Unknown matter → `404 MATTER_NOT_FOUND`; a matter with no register transaction yet → `409 RECORD_NOT_RELEASED`.

**`check_docket_compliance`** — The audit gate. Parameters: `matter_id` (nullable — omit for portfolio-wide). Returns `violations` and `warnings`, each entry `{code, message, regulation, entity_ref}`, plus `as_of`. Audits: unresponded office actions past the effective due date; a final office action with no appeal or response; an SOU deadline passed with no SOU or extension; a §8/§9 obligation past its grace period; a specimen-less §8; a `66(a)` response past the 3-month Madrid window; a §7 deletion fee unpaid; claims of use on deleted goods; and a last docketed matter change not reflected in the register. Also emits warnings for obligations due within `horizon_days`.

**Excluded source operations (selected out as redundant/peripheral):** TSDR `caseMultiStatus/{type}` as a public tool (folded into `list_matters`), `/ts/cd/caseupdate/info.json` last-update polling (replaced by `get_registry_record` + `field_sync_warnings`), the document bundle PDF/ZIP and multimedia routes (binary, not a state advance), the ~292 Swagger models and `v1` legacy aliases, bulk-data product search, and the Assignment Center's advanced-search export. Also excluded: alias/duplicate getters (`get_application_by_serial` vs `get_registration_by_number`), and USPTO-internal routing endpoints the practice cannot invoke.

## 5. State & Rules

**Matter lifecycle.** `TM` matters move through a single register-code machine, and the docket must reject any transition that skips a state: `630` New Application → `638` Assigned to Examiner → (`641` Non-Final Action Mailed | `680` Approved for Publication) → `661` Response After Non-Final Entered → (`645` Final Refusal Mailed | `686` Published for Opposition) → `688` Notice of Allowance Issued → (`744` SOU Filed | `718`–`722` Extension Requested | `730`–`734` Extension Granted) → `700` Registered → (`701` §8 Accepted | `702` §8 & 15 | `706` §71 | `800` Registered and Renewed). Dead branches: `601`/`602`/`605` abandoned, `710` cancelled §8, `900` expired. Source: [TSDR status code list](https://www.markavo.com/blog/understanding-tsdr-trademark-status-information/).

**TM5 descriptor coupling.** `tm5_status_descriptor` must always agree with `status_code` and `live_dead`; a mutation that changes `status_code` must recompute both. The 13 descriptors are the only legal values. Source: [TM5 Common Status Descriptors](https://www.markavo.com/blog/understanding-tsdr-trademark-status-information/).

**Filing-basis rules.** A `1(b)` matter is not registrable until `1(a)` or `44(e)` is satisfied; a `44(d)` priority claim is not a standalone registration route — it must be joined by `1(a)` or `44(e)`; a `66(a)` basis may never be combined with any other basis and may never be added by amendment. Sources: [USPTO Basis](https://www.uspto.gov/trademarks/apply/basis), [Intepat 2026 guide](https://www.intepat.com/blog/how-to-file-a-trademark-in-usa).

**Office-action clock.** Response is due 90 days from issue; exactly one 90-day extension may be granted, for a maximum of 180 days from issue, at `$125` per class. Non-response abandons the matter (code `602`), which opens a 60-day petition-to-revive window; a later petition is denied as untimely. Sources: [37 CFR 2.62](https://www.law.cornell.edu/cfr/text/37/2.62), [USPTO response forms](https://www.uspto.gov/trademarks/apply/response-forms), [USPTO §1(a) timeline](https://www.uspto.gov/trademarks/trademark-timelines/section-1a-timeline-application-based-use-commerce).

**Publication & opposition.** Publication opens a 30-day opposition window; a potential opposer may extend up to a 180-day total from publication; no registration occurs until the window has expired and any opposition is resolved. Source: [USPTO §1(a) timeline](https://www.uspto.gov/trademarks/trademark-timelines/section-1a-timeline-application-based-use-commerce), [TTAB extension of time to oppose](https://arapackelaw.com/trademarks/ttab-extension-of-time-to-oppose/).

**NOA/SOU chain.** The NOA gives six months to file a Statement of Use or request an extension; up to five extensions of six months each may be requested, and no deadline may be pushed beyond thirty-six months from the NOA issue date. Failure to file → abandonment (code `606`). Sources: [Intent to use (ITU) forms](https://www.uspto.gov/trademarks/apply/intent-use-itu-forms), [TMEP 1108.01](https://www.bitlaw.com/source/tmep/1108_01.html).

**TTAB clock.** An opposition must be filed within the open opposition window; the applicant's answer is due 40 days after institution; institution suspends the registration track. Source: [TTAB opposition guide](https://globaltrademarkcompany.com/blog/trademark-opposition-ttab-guide).

**Post-registration clocks.** §8 falls between the 5th and 6th anniversaries of `registration_date`; combined §8/§9 between the 9th and 10th and every 10 years after; each has a 6-month grace period with a surcharge; §15 incontestability is optional and, if the mark qualifies, may be combined with the §8. A §7 deletion is required between maintenance filings when goods/services are no longer in use, and deleting simultaneously with a maintenance filing incurs a per-class deletion fee. Non-filing cancels (code `710`) or expires (code `900`) the registration. Madrid-based registrations use §71 in place of §8 (`706`). Sources: [Keeping your registration alive](https://www.uspto.gov/trademarks/maintain/keeping-your-registration-alive).

**Madrid 66(a) clocks.** USPTO must notify the International Bureau of a refusal within 18 months of the IB's forwarding date; the holder then has three months to respond or the request for extension of protection is considered abandoned. Serial numbers for Madrid matters begin `79`. Sources: [TMEP 1904.03(a)](https://www.bitlaw.com/source/tmep/1904_03_a.html), [WIPO Guide to the Madrid System](https://www.wipo.int/edocs/pubdocs/en/wipo-pub-455-2024-en-guide-to-the-madrid-system-international-registration-of-marks-under-the-madrid-protocol.pdf), [USPTO Madrid guidance](https://www.uspto.gov/trademarks/maintain/keeping-your-registration-alive).

**Chain of title.** Every conveyance must name the current owner of record as assignor; a `SECURITY AGREEMENT` encumbers the matter and blocks further assignment until a release is recorded. Assignment vocabulary follows the Assignment Search model. Source: [Trademark APIs reference](https://github.com/davila7/claude-code-templates/blob/main/cli-tool/components/skills/scientific/uspto-database/references/trademark_api.md).

**Weekend/holiday rule.** A maintenance filing due on a Saturday, Sunday, or federal holiday is timely if received the next business day. Source: [Keeping your registration alive](https://www.uspto.gov/trademarks/maintain/keeping-your-registration-alive).

**Deadline-met derivation.** A deadline is stamped `met` only by the operation that discharges it, never by a read; `list_deadlines` and `check_docket_compliance` compute `overdue`/`due_soon` against `practice_profile.today` at read time.

## 6. Reference Data

### 6.1 `status_codes` (20 representative of the TSDR code list)
`630` Live/Pending — NEW APPLICATION – RECORD INITIALIZED NOT ASSIGNED TO EXAMINER; `638` Live/Pending — NEW APPLICATION – ASSIGNED TO EXAMINER; `641` Live/Pending — NON-FINAL ACTION – MAILED; `645` Live/Pending — FINAL REFUSAL – MAILED; `653` Live/Pending — SUSPENSION LETTER – MAILED; `661` Live/Pending — RESPONSE AFTER NON-FINAL ACTION – ENTERED; `663` Live/Pending — RESPONSE AFTER FINAL REJECTION – ENTERED; `680` Live/Pending — APPROVED FOR PUBLICATION; `686` Live/Pending — PUBLISHED FOR OPPOSITION; `688` Live/Pending — NOTICE OF ALLOWANCE – ISSUED; `600` Dead/Abandoned — ABANDONED – INCOMPLETE RESPONSE; `602` Dead/Abandoned — ABANDONED-FAILURE TO RESPOND OR LATE RESPONSE; `606` Dead/Abandoned — ABANDONED – NO STATEMENT OF USE FILED; `616` Live/Pending — REVIVED – AWAITING FURTHER ACTION; `718` Live/Pending — REQUEST FOR FIRST EXTENSION – FILED; `744` Live/Pending — STATEMENT OF USE – FILED; `774` Live/Pending — OPPOSITION PENDING; `700` Live/Registered — REGISTERED; `701` Live/Registered — SECTION 8-ACCEPTED; `710` Dead/Cancelled — CANCELLED – SECTION 8; `800` Live/Registered — REGISTERED AND RENEWED.
Source: [TSDR status code list](https://www.markavo.com/blog/understanding-tsdr-trademark-status-information/).

### 6.2 `tm5_status_descriptors` (13 values)
`LIVE/APPLICATION/Awaiting Examination`; `LIVE/APPLICATION/Under Examination`; `LIVE/APPLICATION/Appeal of Refusal Pending`; `LIVE/APPLICATION/Published for Opposition`; `LIVE/APPLICATION/Opposition Pending`; `LIVE/REGISTRATION/Issued and Active`; `LIVE/REGISTRATION/Cancellation/Invalidation Pending`; `DEAD/APPLICATION/Refused/Dismissed or Invalidated`; `DEAD/APPLICATION/Withdrawn/Abandoned`; `DEAD/REGISTRATION/Cancelled/Invalidated`; `DEAD/REGISTRATION/Expired`; `DEAD/REGISTRATION/Surrendered`; `OTHER`.
Source: [TM5 Common Status Descriptors](https://www.markavo.com/blog/understanding-tsdr-trademark-status-information/).

### 6.3 `filing_bases` (5)
`1(a)` use in commerce; `1(b)` intent to use; `44(d)` foreign priority (6-month Paris Convention claim, joinable only with `1(a)`/`44(e)`); `44(e)` foreign registration; `66(a)` Madrid Protocol extension of protection (never combinable, never addable by amendment).
Source: [USPTO Basis](https://www.uspto.gov/trademarks/apply/basis), [Intepat 2026 guide](https://www.intepat.com/blog/how-to-file-a-trademark-in-usa).

### 6.4 `nice_classes` (20 of the 45)
`1` Chemicals; `3` Cosmetics and cleaning preparations; `5` Pharmaceuticals; `9` Electrical and scientific apparatus; `10` Medical apparatus; `14` Jewelry; `16` Paper goods and printed matter; `18` Leather goods; `20` Furniture and articles not otherwise classified; `21` Housewares and glass; `25` Clothing; `28` Toys and sporting goods; `30` Staple foods; `32` Light beverages; `33` Wines and spirits; `35` Advertising and business; `36` Insurance and financial; `41` Education and entertainment; `42` Computer and scientific; `43` Hotels and restaurants; `45` Personal and legal.
Source: [USPTO Nice class table](https://www.dbllawyers.com/us-trademark-classes-explained/), [WIPO Nice Classification](https://www.wipo.int/en/web/madrid-system/how_to/file/madrid-system-filing-international-trademark-applications-classification-of-goods-and-services).

### 6.5 `refusal_grounds` (16)
`2(d) likelihood of confusion`; `2(e)(1) merely descriptive`; `2(e)(2) primarily geographically descriptive`; `2(e)(3) primarily merely a surname`; `2(e)(4) deceptively misdescriptive`; `2(e)(5) functional`; `2(a) immoral or scandalous`; `2(b) flag or coat of arms`; `2(c) name of a living individual`; `1, 2, 3, 45 deceptiveness/false suggestion`; `failure to function as a mark`; `genericness`; `mere descriptiveness of a domain name`; `ornamental matter`; `improper Madrid 66(a) basis`; `specimen does not show use in commerce`.
Source: [USPTO §1(a) timeline](https://www.uspto.gov/trademarks/trademark-timelines/section-1a-timeline-application-based-use-commerce), [USPTO specimen refusal guidance](https://www.uspto.gov/trademarks/laws/specimen-refusal-and-how-overcome-refusal).

### 6.6 `office_action_types` (8)
`non_final`; `final`; `examiner_amendment`; `suspension_inquiry`; `suspension_letter`; `priority_action`; `post_registration`; `notice_of_unresponsive_amendment`.
Source: [TSDR status code list](https://www.markavo.com/blog/understanding-tsdr-trademark-status-information/).

### 6.7 `conveyance_types` (10)
`ASSIGNMENT OF ASSIGNORS INTEREST`; `ASSIGNMENT OF PARTIAL INTEREST`; `SECURITY AGREEMENT`; `RELEASE OF SECURITY INTEREST`; `MERGER`; `CHANGE OF NAME`; `CHANGE OF ADDRESS`; `LICENSE`; `GOVERNMENT INTEREST`; `CORRECTIVE ASSIGNMENT`.
Source: [Trademark APIs reference](https://github.com/davila7/claude-code-templates/blob/main/cli-tool/components/skills/scientific/uspto-database/references/trademark_api.md).

### 6.8 `ttab_proceeding_types` (5) and `ttab_grounds` (12)
Types: `opposition`; `cancellation`; `concurrent_use`; `ex_parte_appeal`; `interference`.
Grounds: `likelihood_of_confusion`; `dilution`; `descriptiveness`; `genericness`; `deceptiveness`; `false_suggestion_of_connection`; `primarily_merely_a_surname`; `geographically_descriptive`; `abandonment`; `fraud_on_the_office`; `specimen_nonuse`; `failure_to_control_use`.
Source: [Filing with TTAB](https://www.uspto.gov/trademarks/trademark-trial-and-appeal-board/filing-ttab), [Choosing your ESTTA form](https://www.uspto.gov/trademarks/ttab/index-estta-forms).

### 6.9 `deadline_categories` and `deadline_rules` (14 rows)
Categories: `office_action_response`; `response_extension`; `sou`; `sou_extension_window`; `opposition_period`; `opposition_answer`; `registration`; `section_8`; `section_8_and_9`; `section_15_optional`; `post_registration_response`; `madrid_response`; `petition_to_revive`; `section_7`.
Each `deadline_rules` row: `category`, `basis_field`, `offset`, `grace_offset`, `regulation`, `extendable`, `max_offset`. Representative rows: `office_action_response` / `issue_date` / `+90 days` / `+90 days (once)` / `37 CFR 2.62` / true / `+180 days`; `sou` / `notice_of_allowance_date` / `+180 days` / none / `15 U.S.C. §1051(d)` / true ×5 / `+36 months`; `opposition_period` / `publication_date` / `+30 days` / none / `15 U.S.C. §1063(a)` / true / `+180 days`; `opposition_answer` / `filed_date` / `+40 days` / none / `37 CFR 2.106(b)` / true / stipulation; `section_8` / `registration_date` / `+5 years` → `+6 years` / `+6 months` / `15 U.S.C. §1058` / false / grace only; `section_8_and_9` / `registration_date` / `+9 years` → `+10 years` / `+6 months` / `15 U.S.C. §§1058,1059` / false / grace only; `petition_to_revive` / `abandonment_date` / `+60 days` / none / `37 CFR 2.66` / false / none; `madrid_response` / `ib_forward_date` / `+18 months (USPTO refusal)` then `+3 months (holder)` / none / `TMEP 1904.03(a)` / false / none.
Sources: [37 CFR 2.62](https://www.law.cornell.edu/cfr/text/37/2.62), [TMEP 711](https://www.bitlaw.com/source/tmep/711.html), [Intent to use (ITU) forms](https://www.uspto.gov/trademarks/apply/intent-use-itu-forms), [TMEP 1108.01](https://www.bitlaw.com/source/tmep/1108_01.html), [Keeping your registration alive](https://www.uspto.gov/trademarks/maintain/keeping-your-registration-alive), [TTAB opposition guide](https://globaltrademarkcompany.com/blog/trademark-opposition-ttab-guide), [TMEP 1904.03(a)](https://www.bitlaw.com/source/tmep/1904_03_a.html).

### 6.10 `filing_types` (14) and `submission_methods` (6) and `abandonment_reasons` (10)
`filing_types`: as listed in §3.5. `submission_methods`: `teas_plus`; `teas_standard`; `teas_international`; `madrid_mm`; `ttab_estta`; `paper`.
`abandonment_reasons`: `failure_to_respond`; `incomplete_response`; `no_statement_of_use`; `defective_statement_of_use`; `express_abandonment`; `express_abandonment_after_publication`; `after_ex_parte_appeal`; `after_inter_partes_decision`; `after_petition_decision`; `defective_divided_application`.
Source: [TSDR status code list](https://www.markavo.com/blog/understanding-tsdr-trademark-status-information/).

### 6.11 `fee_schedule_usd` (12 fee codes)
Sourced values: `office_action_extension_per_class` 125; `opposition_per_class` 600. Remaining codes — `teas_plus_base_per_class`, `teas_standard_base_per_class`, `sou_per_class`, `sou_extension_per_class`, `section_8_per_class`, `section_9_per_class`, `section_15_per_class`, `section_7_per_class`, `assignment_recordation`, `petition_to_revive` — must be seeded from the authority at build time.
Source: [USPTO fee schedule](https://www.uspto.gov/learning-and-resources/fees-and-payment/uspto-fee-schedule); sourced values from [USPTO response forms](https://www.uspto.gov/trademarks/apply/response-forms) and the [TTAB opposition guide](https://globaltrademarkcompany.com/blog/trademark-opposition-ttab-guide).

### 6.12 `document_type_codes` (12)
Values follow the TSDR document metadata vocabulary (`DocumentTypeCode` / `DocumentTypeCodeDescriptionText`): `APP` application; `NOA` notice of allowance; `SOU` statement of use; `D8` section 8 declaration; `D89` combined section 8 and 9; `D15` section 15 declaration; `S7` section 7 amendment; `ESOA` examiner's office action; `ROA` response to office action; `PUB` publication; `REG` registration certificate; `ASG` assignment recordation.
Source: [TSDR document metadata model](https://github.com/smcronin/uspto-cli/blob/master/docs/tsdr-api/response-schemas.md).

## 7. Response Examples

### 7.1 `get_registry_record` — success (TSDR `TradeMarkAppln` shape + reconciliation)
```json
{
  "matter_id": "TM-2025-0187",
  "record_verification_date": "2026-02-01",
  "TradeMarkAppln": {
    "ApplicationNumber": "97812345",
    "ApplicationDate": "2025-08-14",
    "ApplicationType": "TEAS Plus",
    "RegistrationNumber": null,
    "RegistrationDate": null,
    "MarkVerbalElementText": "NORTHWIND",
    "MarkDrawingCode": "4000",
    "MarkCurrentStatusCode": 641,
    "MarkCurrentStatusExternalDescriptionText": "NON-FINAL ACTION - MAILED",
    "MarkCurrentStatusDate": "2026-02-05",
    "GoodsAndServices": [
      {
        "InternationalClass": 9,
        "GoodsAndServicesText": "Downloadable software for fleet telemetry analysis",
        "Basis": "1(a)"
      },
      {
        "InternationalClass": 42,
        "GoodsAndServicesText": "Software as a service featuring fleet telemetry analytics",
        "Basis": "1(b)"
      }
    ],
    "Owners": [
      {
        "PartyType": "Applicant",
        "PartyName": "Northwind Logistics, Inc.",
        "EntityType": "Corporation",
        "DomicileCountry": "US"
      }
    ],
    "ProsecutionHistoryEntry": [
      {
        "MailRoomDate": "2025-08-14",
        "DocumentTypeCode": "APP",
        "DocumentTypeDescriptionText": "Application filed"
      },
      {
        "MailRoomDate": "2026-02-05",
        "DocumentTypeCode": "ESOA",
        "DocumentTypeDescriptionText": "Non-final office action mailed"
      }
    ]
  },
  "field_sync_warnings": [
    {
      "field": "TradeMarkAppln.GoodsAndServices",
      "message": "Class 9 basis amendment to 1(a) docketed 2026-02-20 has not been transmitted to the register.",
      "regulation": "37 CFR 2.35(b)"
    }
  ]
}
```
Field names are the documented TSDR model names: `ApplicationNumber`, `ApplicationDate`, `RegistrationNumber`, `RegistrationDate`, `MarkVerbalElementText`, `MarkCurrentStatusExternalDescriptionText`, `MarkCurrentStatusDate`, `MarkDrawingCode`, `GoodsAndServices`, `Owners`, `ProsecutionHistoryEntry`, `ApplicationType` ([Trademark APIs reference](https://github.com/davila7/claude-code-templates/blob/main/cli-tool/components/skills/scientific/uspto-database/references/trademark_api.md)); `MailRoomDate` / `DocumentTypeCode` / `DocumentTypeDescriptionText` come from the TSDR document metadata model ([TSDR response schemas](https://github.com/smcronin/uspto-cli/blob/master/docs/tsdr-api/response-schemas.md)); the `630`/`638`/`641`/`680`/`686`/`688`/`700`/`701`/`710`/`800` codes come from the [TSDR status code list](https://www.markavo.com/blog/understanding-tsdr-trademark-status-information/); the `TradeMarkAppln` wrapper plus multi-status envelope is the TSDR transaction model.

### 7.2 `list_matters` — success (`TransactionBag` envelope)
```json
{
  "transactionList": [
    {
      "matter_id": "TM-2025-0187",
      "serial_number": "97812345",
      "mark_text": "NORTHWIND",
      "client_name": "Northwind Logistics, Inc.",
      "status_code": 641,
      "status_description": "NON-FINAL ACTION - MAILED",
      "tm5_status_descriptor": "LIVE/APPLICATION/Under Examination",
      "live_dead": "LIVE",
      "status_date": "2026-02-05",
      "next_due": {
        "category": "office_action_response",
        "due_date": "2026-05-06",
        "days_remaining": 65,
        "is_overdue": false
      }
    },
    {
      "matter_id": "TM-2023-0042",
      "serial_number": "79345120",
      "mark_text": "HARBORLINE",
      "client_name": "Harborline Marine Ltd.",
      "status_code": 700,
      "status_description": "REGISTERED",
      "tm5_status_descriptor": "LIVE/REGISTRATION/Issued and Active",
      "live_dead": "LIVE",
      "status_date": "2023-06-20",
      "next_due": {
        "category": "section_8",
        "due_date": "2028-06-20",
        "grace_end_date": "2028-12-20",
        "days_remaining": 840,
        "is_overdue": false
      }
    }
  ],
  "size": 2,
  "oversized": false,
  "missedElements": []
}
```
`transactionList` / `size` / `oversized` / `missedElements` are the TSDR multi-case status envelope fields ([TSDR response schemas](https://github.com/smcronin/uspto-cli/blob/master/docs/tsdr-api/response-schemas.md)).

### 7.3 `record_office_action` — success
```json
{
  "office_action_id": "OA-0031",
  "matter_id": "TM-2025-0187",
  "issue_date": "2026-02-05",
  "mailroom_date": "2026-02-05",
  "action_type": "non_final",
  "refusal_grounds": ["2(d) likelihood of confusion", "2(e)(1) merely descriptive"],
  "requirements": ["description_of_mark", "specimen_refusal"],
  "response_due_date": "2026-05-06",
  "extended_due_date": null,
  "response_received_date": null,
  "status": "awaiting_response",
  "citing_marks": [
    { "serial_number": "90012345", "class_number": 9, "mark_text": "NORTHWND" }
  ],
  "matter_status": {
    "status_code": 641,
    "status_description": "NON-FINAL ACTION - MAILED",
    "tm5_status_descriptor": "LIVE/APPLICATION/Under Examination",
    "live_dead": "LIVE"
  },
  "deadlines_created": [
    {
      "deadline_id": "DDL-00041",
      "category": "office_action_response",
      "due_date": "2026-05-06",
      "regulation": "37 CFR 2.62"
    }
  ]
}
```

### 7.4 `record_office_action` — refusal
```json
{
  "error": {
    "code": 409,
    "type": "OFFICE_ACTION_ALREADY_PENDING",
    "message": "Matter TM-2025-0187 already has an office action awaiting response (OA-0030).",
    "regulation": "37 CFR 2.62",
    "details": {
      "matter_id": "TM-2025-0187",
      "open_office_action_id": "OA-0030",
      "response_due_date": "2026-05-06"
    }
  }
}
```

### 7.5 `file_office_action_response` — success
```json
{
  "filing_id": "FR-0114",
  "matter_id": "TM-2025-0187",
  "filing_type": "office_action_response",
  "submission_method": "teas_standard",
  "filed_date": "2026-04-28",
  "classes_paid": 2,
  "fee_amount_usd": 700,
  "status": "submitted",
  "office_action_id": "OA-0031",
  "response_received_date": "2026-04-28",
  "response_entered_status_code": 661,
  "matter_status": {
    "status_code": 661,
    "status_description": "RESPONSE AFTER NON-FINAL ACTION - ENTERED",
    "tm5_status_descriptor": "LIVE/APPLICATION/Under Examination"
  },
  "deadline": {
    "deadline_id": "DDL-00041",
    "category": "office_action_response",
    "status": "met",
    "due_date": "2026-05-06"
  }
}
```

### 7.6 `extend_response_period` — refusal
```json
{
  "error": {
    "code": 409,
    "type": "EXTENSION_ALREADY_GRANTED",
    "message": "Office action OA-0031 has already been extended to 2026-08-05; one extension is permitted.",
    "regulation": "37 CFR 2.62(a)",
    "details": {
      "office_action_id": "OA-0031",
      "extended_due_date": "2026-08-05",
      "max_response_days": 180
    }
  }
}
```

### 7.7 `file_statement_of_use` — success
```json
{
  "filing_id": "FR-0121",
  "matter_id": "TM-2025-0187",
  "filing_type": "statement_of_use",
  "submission_method": "teas_standard",
  "filed_date": "2026-07-30",
  "classes_paid": 2,
  "fee_amount_usd": 200,
  "status": "submitted",
  "extension_number_used": 1,
  "use_evidence": {
    "42": {
      "first_use_anywhere_date": "2026-06-02",
      "first_use_in_commerce_date": "2026-06-15",
      "specimen_count": 1
    }
  },
  "matter_status": {
    "status_code": 744,
    "status_description": "STATEMENT OF USE - FILED",
    "tm5_status_descriptor": "LIVE/APPLICATION/Under Examination"
  },
  "deadlines_created": [
    { "category": "registration", "due_date": "2026-10-28", "regulation": "15 U.S.C. §1051(d)" }
  ]
}
```

### 7.8 `record_assignment` — success (Assignment Search vocabulary)
```json
{
  "assignment_id": "ASG-0007",
  "matter_id": "TM-2023-0042",
  "reel_frame": "12345/0678",
  "conveyance_type": "ASSIGNMENT OF ASSIGNORS INTEREST",
  "execution_date": "2026-01-10",
  "recorded_date": "2026-03-02",
  "assignors": [
    { "name": "Harborline Marine Ltd.", "execution_date": "2026-01-10" }
  ],
  "assignees": [
    { "name": "Harborline Holdings, Inc." }
  ],
  "property_numbers": ["79345120", "3456701"],
  "domestic_representative": "Example IP Law LLP",
  "status": "recorded",
  "matter_owner": {
    "party_type": "Owner",
    "party_name": "Harborline Holdings, Inc.",
    "entity_type": "Corporation",
    "domicile_country": "US"
  }
}
```
Element names `reelFrame`, `conveyanceText`, `recordedDate`, `executionDate`, `assignors`, `assignees`, `propertyNumbers` are the documented Assignment Search fields ([Trademark APIs reference](https://github.com/davila7/claude-code-templates/blob/main/cli-tool/components/skills/scientific/uspto-database/references/trademark_api.md)); `ASSIGNMENT OF ASSIGNORS INTEREST` is one of its documented conveyance types.

### 7.9 `file_maintenance_declaration` — success
```json
{
  "filing_id": "FR-0133",
  "matter_id": "TM-2023-0042",
  "filing_type": "section_8_and_9",
  "filing_section": "8_and_9",
  "window": { "start": "2032-06-20", "end": "2033-06-20", "grace_end": "2033-12-20" },
  "filed_date": "2033-07-02",
  "in_grace_period": true,
  "classes_paid": 2,
  "fee_amount_usd": 1050,
  "goods_deleted": { "9": ["Prerecorded optical discs featuring navigation charts"] },
  "status": "submitted",
  "matter_status": {
    "status_code": 800,
    "status_description": "REGISTERED AND RENEWED",
    "tm5_status_descriptor": "LIVE/REGISTRATION/Issued and Active",
    "renewal_due_date": "2043-06-20"
  },
  "deadline": { "category": "section_8_and_9", "status": "met", "grace_end_date": "2033-12-20" }
}
```
Window and grace structure per [Keeping your registration alive](https://www.uspto.gov/trademarks/maintain/keeping-your-registration-alive).

### 7.10 `check_docket_compliance` — success
```json
{
  "as_of": "2026-03-02",
  "scope": { "matter_id": "TM-2025-0187" },
  "violations": [
    {
      "code": "FINAL_OFFICE_ACTION_UNRESPONDED",
      "message": "Final office action OA-0030 issued 2025-11-14 has no response or notice of appeal; the response period closed 2026-02-11.",
      "regulation": "37 CFR 2.62; 37 CFR 2.141",
      "entity_ref": "OA-0030"
    },
    {
      "code": "S7_DELETION_FEE_UNPAID",
      "message": "Goods deleted by section 7 request FR-0109 have an unpaid per-class deletion fee.",
      "regulation": "TMEP 1609; USPTO fee schedule 7012",
      "entity_ref": "FR-0109"
    }
  ],
  "warnings": [
    {
      "code": "RECORD_NOT_SYNCED",
      "message": "Class 9 basis amendment docketed 2026-02-20 is not reflected in the register.",
      "regulation": "37 CFR 2.35(b)",
      "entity_ref": "TM-2025-0187"
    },
    {
      "code": "SECTION_8_DUE_SOON",
      "message": "Section 8 window for TM-2021-0009 closes 2026-04-01.",
      "regulation": "15 U.S.C. §1058",
      "entity_ref": "TM-2021-0009"
    }
  ]
}
```

### 7.11 `search_registry_marks` — success
```json
{
  "type": "ResultList",
  "pageSize": 20,
  "totalPages": 1,
  "totalResults": 2,
  "results": [
    {
      "ApplicationNumber": "97812345",
      "ApplicationDate": "2025-08-14",
      "RegistrationNumber": null,
      "MarkVerbalElementText": "NORTHWIND",
      "MarkDrawingCode": "4000",
      "MarkCurrentStatusCode": 641,
      "MarkCurrentStatusExternalDescriptionText": "NON-FINAL ACTION - MAILED",
      "MarkCurrentStatusDate": "2026-02-05",
      "liveDead": "LIVE",
      "GoodsAndServices": [{ "InternationalClass": 9, "GoodsAndServicesText": "Downloadable software for fleet telemetry analysis" }],
      "Owners": [{ "PartyName": "Northwind Logistics, Inc.", "PartyType": "Applicant" }]
    },
    {
      "ApplicationNumber": "90012345",
      "ApplicationDate": "2020-01-09",
      "RegistrationNumber": "6012345",
      "MarkVerbalElementText": "NORTHWND",
      "MarkDrawingCode": "3000",
      "MarkCurrentStatusCode": 700,
      "MarkCurrentStatusExternalDescriptionText": "REGISTERED",
      "MarkCurrentStatusDate": "2020-09-01",
      "liveDead": "LIVE",
      "GoodsAndServices": [{ "InternationalClass": 9, "GoodsAndServicesText": "Computer software for logistics tracking" }],
      "Owners": [{ "PartyName": "Northwnd Systems LLC", "PartyType": "Owner" }]
    }
  ],
  "aggregations": {
    "internationalClass": {
      "buckets": [
        { "data": { "id": "9", "label": "Electrical and scientific apparatus" }, "count": 2 },
        { "data": { "id": "42", "label": "Computer and scientific" }, "count": 1 }
      ]
    }
  }
}
```

### 7.12 `get_reference_data` — success
```json
{
  "table": "deadline_rules",
  "total-results": 14,
  "items": [
    {
      "category": "office_action_response",
      "basis_field": "issue_date",
      "offset": "+90 days",
      "grace_offset": "+90 days (one extension)",
      "regulation": "37 CFR 2.62",
      "extendable": true,
      "max_offset": "+180 days"
    },
    {
      "category": "section_8",
      "basis_field": "registration_date",
      "offset": "+5 years to +6 years",
      "grace_offset": "+6 months",
      "regulation": "15 U.S.C. §1058",
      "extendable": false,
      "max_offset": "+6 years 6 months"
    }
  ]
}
```

### 7.13 `get_reference_data` — refusal
```json
{
  "error": {
    "code": 404,
    "type": "UNKNOWN_TABLE",
    "message": "No lookup table named 'madrid_forms' exists.",
    "details": { "table": "madrid_forms" }
  }
}
```

### 7.14 `file_petition_to_revive` — refusal (the recovery clock itself expires)
```json
{
  "error": {
    "code": 409,
    "type": "REVIVAL_WINDOW_EXPIRED",
    "message": "The petition to revive was filed 2026-02-20, more than two months after abandonment on 2025-12-10; it will be denied as untimely.",
    "regulation": "USPTO §1(a) timeline step 4b; 37 CFR 2.66",
    "details": {
      "matter_id": "TM-2024-0311",
      "abandonment_date": "2025-12-10",
      "revival_due_date": "2026-02-08",
      "filed_date": "2026-02-20"
    }
  }
}
```