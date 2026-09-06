# 1. Direction

**MagnoliaRoastTrademarkStudio** — a single-applicant USPTO trademark clearance → filing → prosecution → registration environment that fills the empty **ip** domain. It faithfully reproduces the public USPTO trademark data surface (Trademark Search at `tmsearch.uspto.gov`, TSDR at `tsdrapi.uspto.gov/ts/cd`) and the filing surface (Trademark Center for new applications, TEAS for post-filing forms), for the real-world journey of a small Burbank coffee roaster clearing, filing, prosecuting, and registering the word mark **MAGNOLIA ROAST**.

# 2. Overview

Marisol Vega, founder of Magnolia Roast Co. (Burbank, CA), wants to register the standard-character word mark **MAGNOLIA ROAST** for class 30 (coffee) and class 43 (café services). The environment composites three real USPTO surfaces:

1. **Trademark Search** (`tmsearch.uspto.gov`) — keyless full-text search of the federal register (field tags `CM` mark, `ON` owner, `SN` serial, `RN` registration, `IC` international class, `LD` live/dead) returning candidate marks with serial/registration numbers, status, and classes. Reproduced by `search_marks`, `get_mark`, `get_mark_events`, `get_mark_documents`.
2. **TSDR** (`tsdrapi.uspto.gov/ts/cd`) — official case status (TRAM status codes + TM5 Common Status Descriptor), prosecution-history events, and document metadata. Reproduced by the same `get_mark*` tools and by the applicant's own record.
3. **Trademark Center + TEAS filing** — new applications via Trademark Center; response forms, Statement of Use, extension requests, and petitions via TEAS. Reproduced by `create_application`…`pay_and_submit_application`, `respond_office_action`, `file_statement_of_use`, `request_extension_sou`, `petition_to_revive`.

The seeded register contains real-world coffee/café marks plus a **live** registered **MAGNOLIA ROAST** (class 43) and a **dead** **MAGNOLIA ROASTING CO.** (class 30), so clearance is yellow/red, the filing proceeds anyway, an examining attorney issues a nonfinal likelihood-of-confusion office action citing the live class-43 mark, the applicant responds, and the case progresses through publication, Notice of Allowance (intent-to-use path), Statement of Use, and registration — with a `petition_to_revive` recovery path and a simulated clock (`advance_time`) that drives the 6-month/30-day/36-month deadlines.

# 3. Entities

All entity shapes below are modeled on the verified TSDR/TM Search contracts described in the uspto-cli TSDR reference (`docs/tsdr-api/response-schemas.md`, `endpoint-matrix.md`, https://github.com/smcronin/uspto-cli/blob/v0.3.0/docs/tsdr-api/README.md) and the TM Search sample response shape (serialNumber, registrationNumber, wordMark, status, statusCode, filingDate, registrationDate, ownerName, goodsAndServices, internationalClasses — see https://apis.io/apis/uspto-trademark-search-api/... and https://parse.bot/marketplace/f301f6e2-774e-48f7-93c2-9eb5ff29611f/tmsearch-uspto-gov-api).

### Applicant
The owner of the application (Trademark Center "Applicant" section).
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | required | e.g. `appl_mvega`. |
| name | string | required | Legal name, e.g. `Marisol Vega`. |
| legal_entity_type | string | one of `individual`, `sole proprietorship`, `corporation`, `limited liability company`, `partnership`, `joint venture`, `trust`, `other` | USPTO applicant entity type. |
| citizenship | string | required | `United States of America` or foreign jurisdiction. |
| domicile_street / domicile_city / domicile_state / domicile_zip | string | required | Domicile address (Trademark Center requires domicile). |
| email | string | required | Correspondence email (USPTO emails office actions here). |
| phone | string | optional | Contact phone. |

### Mark
The mark being registered (Trademark Center "Mark" section; see TM Search `wordMark` / TSDR mark wording branch).
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | required | e.g. `mk_magnolia_roast`. |
| mark_text | string | required, ≤ 80 chars | The literal, e.g. `MAGNOLIA ROAST`. |
| mark_type | string | `TRADEMARK`, `SERVICE MARK`, `TRADEMARK AND SERVICE MARK` | TM Search `mark_type`. |
| standard_character_mark | boolean | default true | True = standard characters (no stylization/design claim); design marks are excluded from this environment. |
| color_claim | string | nullable | Optional color claim statement. |
| translation | string | nullable | Non-English translation, if any. |
| disclaimer | string | nullable | Disclaimed matter, e.g. `ROAST` (disclaimer practice per TMEP 1213). |

### TrademarkApplication
The case. Status fields mirror the official TRAM status line (USPTO Official Gazette "Information on Trademark Status Line", https://www.uspto.gov/news/og/con/files/cons181.htm) plus the TM5 Common Status Descriptor (https://tmexpress.com/trademark-status/).
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | required | e.g. `app_0001`. |
| serial_number | string | nullable until filed | 8-digit USPTO serial number, `97`-prefixed for current-era filings, e.g. `97412345`. |
| applicant_id | string | FK → Applicant | required. |
| mark_id | string | FK → Mark | required. |
| filing_basis | list[string] | subset of `1(a)`, `1(b)` | Per-class basis; `1(a)` use in commerce, `1(b)` intent-to-use (https://www.uspto.gov/trademarks/apply/basis). |
| phase | string | `draft`, `awaiting_examination`, `under_examination`, `office_action_pending`, `published`, `notice_of_allowance`, `statement_of_use_pending`, `registered`, `dead` | Environment-internal progress marker. |
| status_code | integer | one of the TRAM codes below | Official status code, e.g. `630`, `638`, `641`, `661`, `680`, `686`, `688`, `744`, `818`, `700`, `602`. |
| status_text | string | mirrors code | e.g. `New Application-Record initialized`, `Non-final action-Mailed`, `Notice of Allowance-Issued`, `Registered`. |
| tm5_status | string | one of the 14 CSD values | e.g. `APPLICATION/Awaiting Examination`, `APPLICATION/Under Examination`, `APPLICATION/Published for Opposition`, `REGISTRATION/Issued and Active`. |
| live_dead | string | `LIVE` / `DEAD` | TM5 live/dead indicator. |
| filing_date | string | set on submit | YYYY-MM-DD filing date (filing receipt). |
| status_date | string | required | Date of current status (TSDR `statusDate`). |
| publication_date | string | nullable | Official Gazette publication date. |
| notice_of_allowance_date | string | nullable | NOA issue date (1(b) only). |
| registration_number | string | nullable until registered | 7-digit, e.g. `3500030`. |
| registration_date | string | nullable | Issue date of registration. |
| attorney_name | string | default `Pro se` | Attorney of record; pro se allowed. |
| classes | list[GoodsServiceClass] | ≥ 1 required to submit | Goods/services classes. |
| total_fees_paid | number | default 0 | Sum of fees paid. |
| events | list[ProsecutionEvent] | append-only | Prosecution history. |
| created_at | string | auto | ISO timestamp. |

### GoodsServiceClass
Per-class goods/services (TSDR `gsList` branch; USPTO goods-and-services page, https://www.uspto.gov/trademarks/basics/goods-and-services).
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | required | e.g. `gsc_0001`. |
| application_id | string | FK → TrademarkApplication | required. |
| class_number | integer | 1–45 | Nice international class. |
| identification | string | required | Goods/services identification text. |
| identification_source | string | `id_manual` / `custom` | `custom` triggers the $200/class free-form fee (USPTO fee page). |
| custom_fee_charged | number | default 0 | $200 when `custom`. |
| basis | string | `1(a)` / `1(b)` | Filing basis for this class. |
| first_use_anywhere_date | string | nullable | Required for `1(a)`. |
| first_use_in_commerce_date | string | nullable | Required for `1(a)`. |
| specimen_id | string | nullable | FK → Specimen; required for `1(a)` and for the Statement of Use. |
| status | string | `pending` / `accepted` / `deleted` | Class-level prosecution status. |

### Specimen
The specimen proving use in commerce (TEAS "Specimen" section; USPTO specimen guidance for goods: label/tag/packaging/photo; services: webpage/advertisement/menu/sign).
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | required | e.g. `spec_0001`. |
| application_id | string | FK → TrademarkApplication | required. |
| kind | string | `label`, `tag`, `packaging`, `photograph`, `webpage`, `advertisement`, `menu`, `sign` | Must be appropriate for the class (goods vs services). |
| file_name | string | required | e.g. `magnolia-roast-bag-label.jpg`. |
| description | string | required | What the specimen shows. |
| submitted_for | string | `basis_1a` / `statement_of_use` | Which filing it supports. |
| accepted | boolean | nullable | Examiner acceptance; set by prosecution. |
| accepted_at | string | nullable | Date accepted. |

### OfficeAction
An examining attorney's office action (TSDR `prosecutionHistory` + document metadata `DocumentTypeCodeDescriptionText`, https://github.com/smcronin/uspto-cli/blob/v0.3.0/docs/tsdr-api/response-schemas.md).
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | required | e.g. `oa_0001`. |
| application_id | string | FK → TrademarkApplication | required. |
| action_number | integer | 1, 2, … | First action is nonfinal; maintained refusal → final. |
| kind | string | `nonfinal` / `final` | `nonfinal` (TRAM 641) or `final` (TRAM 645). |
| issue_date | string | required | YYYY-MM-DD. |
| response_deadline | string | issue_date + 6 months | Statutory 6-month response period (USPTO "Response forms", https://www.uspto.gov/trademarks/apply/response-forms). |
| refusals | list[dict] | required | Each: `{section, citation, grounds}`; section e.g. `15 U.S.C. §1052(d)` likelihood of confusion; citation = cited reg/serial number. |
| requirements | list[dict] | optional | e.g. `{type: "identification", detail: "..."}`. |
| status | string | `pending` / `responded` / `maintained_final` / `deadline_passed` | Progress. |
| response_text | string | nullable | Applicant's response arguments. |
| responded_at | string | nullable | When TEAS response filed. |

### ProsecutionEvent
A docket entry (TSDR `prosecutionHistory` event list).
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | required | e.g. `evt_0001`. |
| application_id | string | FK → TrademarkApplication | required. |
| event_date | string | required | YYYY-MM-DD. |
| status_code | integer | TRAM code | e.g. `630`, `641`, `661`, `680`, `686`, `688`, `744`, `818`, `700`, `602`. |
| status_text | string | required | e.g. `Non-final action-Mailed`. |
| description | string | required | Human description, e.g. `Examining attorney mailed a non-final action refusing registration.` |

### RegisterMark (read-only seed)
A record in the simulated federal register (TM Search result summary shape).
| field | type | constraints/default | description |
|---|---|---|---|
| serial_number | string | required | 8-digit. |
| registration_number | string | nullable | null when pending. |
| wordmark | string | required | Mark literal. |
| mark_type | list[string] | e.g. `["TRADEMARK"]`, `["SERVICE MARK"]` | TM Search `mark_type`. |
| live_dead | string | `LIVE` / `DEAD` | TM5. |
| tm5_status | string | CSD | e.g. `REGISTRATION/Issued and Active`, `APPLICATION/Withdrawn/Abandoned`. |
| status_code | integer | TRAM code | e.g. `700`, `602`. |
| status_text | string | required | e.g. `Registered`, `Abandoned-Failure to Respond`. |
| filing_date | string | required | YYYY-MM-DD. |
| registration_date | string | nullable | YYYY-MM-DD. |
| owner_name | string | required | e.g. `Starbucks Corporation`. |
| owner_entity_type | string | optional | e.g. `CORPORATION`. |
| classes | list[integer] | required | International classes. |
| goods_and_services | list[string] | required | Per-class identifications. |

### IDManualEntry (reference)
A row from the USPTO Trademark ID Manual (https://idm-tmng.uspto.gov/id-master-list-public.html).
| field | type | constraints/default | description |
|---|---|---|---|
| id | string | required | e.g. `idm_coffee`. |
| class_number | integer | 1–45 | International class. |
| identification | string | required | Pre-approved text, e.g. `Roasted coffee beans`. |
| source | string | fixed `Trademark ID Manual` | Provenance. |

# 4. Tools

24 tools. Naming/behavior follows the environment catalog conventions; every parameter and return maps to a real USPTO form field or API element.

### Discovery & reference

**`search_marks`** (serves: knockout search) — Reproduces Trademark Search (`tmsearch.uspto.gov`) full-text search; field tags `CM`/`ON`/`SN`/`RN`/`IC`/`LD` per the search help page (https://tmsearch.uspto.gov/?page=help). Params: `query` (string, required — wordmark text or serial number), `owner` (string, optional — `ON:`), `class_number` (int, optional — `IC:`), `live_dead` (`live`/`dead`/`all`, default `all` — `LD:`), `page` (int, default 0), `size` (int, default 10, max 50). Behavior: matches the seeded register; exact serial-number queries match one record; text matches wordmark (and pseudo-mark). Returns `{total, page, size, marks: [RegisterMark summaries]}`. Errors: `InvalidQueryError` for malformed query; empty results return `{total: 0, marks: []}`, not an error.

**`get_mark`** (serves: verify a mark's status) — Reproduces TSDR case status (`/casestatus/{caseid}/info.json`, https://github.com/jordanburke/trademark-mcp-server; `caseid` = `sn{SERIAL}` or `rn{REG}`). Params: `serial_number` (string, optional), `registration_number` (string, optional); exactly one required. Returns full `RegisterMark` plus `status_date`, `attorney`, `correspondent_email`, `filing_bases[]`. Errors: `NotFoundError` (404-style) when the number is not in the register; `IdentifierRequiredError` when neither is given.

**`get_mark_events`** (serves: read prosecution history) — Reproduces the TSDR `prosecutionHistory` branch (uspto-cli `trademark case events`). Params: `serial_number` (string, required), `latest` (int, optional — return only the N most recent). Returns `{serial_number, events: [{event_date, status_code, status_text, description}]}` newest first. Errors: `NotFoundError`.

**`get_mark_documents`** (serves: view TSDR document metadata) — Reproduces `/casedocs/{caseid}/info` DocumentList (https://github.com/smcronin/uspto-cli/blob/v0.3.0/docs/tsdr-api/response-schemas.md). Params: `serial_number` (string, required), `type_code` (string, optional — e.g. `SPE` specimen, `OA` office action, `NOA`, `REG`). Returns `{serial_number, documents: [{document_id, document_type_code, document_type_description, category_description, mail_room_date, total_pages, url}]}`. Errors: `NotFoundError`.

**`get_id_manual`** (serves: choose pre-approved identifications) — Reproduces the Trademark ID Manual search (https://idm-tmng.uspto.gov/id-master-list-public.html). Params: `class_number` (int, optional), `query` (string, optional — keyword in identification). Returns `{total, entries: [IDManualEntry]}`. Errors: `InvalidClassError` for class_number outside 1–45.

**`get_fee_schedule`** (serves: fee transparency) — Returns the current USPTO trademark fee table verbatim (https://www.uspto.gov/trademarks/trademark-fee-information): base application $350/class; insufficient information $100/class; free-form ID instead of ID Manual $200/class; each additional 1,000 free-form characters beyond the first 1,000 $200/class; SOU or AAU $150/class; extension of time to file SOU $125/class; petition to revive $250; $50 refused-payment processing fee. Read-only; no errors.

**`check_clearance`** (serves: clearance advisory) — Deterministic advisory tying search hits to a verdict. Params: `query` (string, required), `class_numbers` (list[int], required). Behavior: runs `search_marks` semantics internally; classifies hits: **red** = LIVE mark with identical wordmark (case-insensitive exact) in an overlapping class; **yellow** = LIVE mark that contains the whole query or shares a distinctive word, in an overlapping class; dead marks are noted but do not bar (per TMEP 1504, dead marks are not bars to registration). Returns `{verdict: green|yellow|red, conflicting_marks: [...], notes: [...]}`. Read-only.

### Filing (Trademark Center / TEAS)

**`create_application`** — Creates a `draft` TrademarkApplication (Trademark Center new-application flow). Params: `applicant_name`, `legal_entity_type`, `citizenship`, `domicile` (dict), `email`, `mark_text`, `mark_type` (default `TRADEMARK`), `filing_basis` (default `["1(b)"]`), `attorney_name` (default `Pro se`). Errors: `ValidationError` (missing required fields, mark_text > 80 chars); no application created on error. Returns `{application: {...draft}}`.

**`update_application`** — Edits a `draft` application's applicant/mark fields. Params: `application_id`, any of the create fields. Errors: `NotFoundError`, `InvalidStateError` if not `draft`. Returns updated application.

**`add_goods_services`** — Adds a class to the application (Trademark Center "Goods and Services" section). Params: `application_id`, `class_number` (int), `identification` (string), `identification_source` (`id_manual` default / `custom`), `basis` (`1(a)`/`1(b)`; defaults to application basis), `first_use_anywhere_date`, `first_use_in_commerce_date` (required when basis `1(a)`). Behavior: applies the $200/class free-form fee when `identification_source=custom`; a one-word generic custom identification (e.g. `coffee`) additionally triggers the $100/class insufficient-information fee (USPTO additional-fees rule). Errors: `InvalidClassError`, `DuplicateClassError`, `ValidationError` (missing `1(a)` dates), `InvalidStateError` if not draft. Returns updated `classes`.

**`set_filing_basis`** — Changes the basis of one class (TEAS basis rules, https://www.uspto.gov/trademarks/apply/basis). Params: `application_id`, `class_number`, `basis` (`1(a)`/`1(b)`), plus the two first-use dates when switching to `1(a)`. Errors: `ValidationError`, `SpecimenRequiredError` if switching to `1(a)` with no specimen and no dates. Returns updated class.

**`upload_specimen`** — Attaches a specimen (TEAS specimen upload). Params: `application_id`, `class_number`, `kind`, `file_name`, `description`, `submitted_for` (`basis_1a`/`statement_of_use`). Errors: `InvalidSpecimenKindError` (e.g. a `label` for a services class — goods kinds: label/tag/packaging/photograph; services kinds: webpage/advertisement/menu/sign), `NotFoundError`. Returns the `Specimen`.

**`get_filing_fee_quote`** — Computes the current total for a draft (base $350/class + custom-ID and insufficient-info surcharges; per https://www.uspto.gov/trademarks/trademark-fee-information). Params: `application_id`. Returns `{lines: [{class_number, base_fee, custom_fee, insufficient_info_fee, subtotal}], total}`. Read-only.

**`pay_and_submit_application`** — Files the application in Trademark Center. Params: `application_id`, `payment_method` (masked string, e.g. `Visa ••• 4242`). Preconditions: at least one class; every `1(a)` class has specimen + dates; fee total > 0. Effects: assigns 8-digit serial number (97-prefixed), sets filing_date, status_code `630` (New Application-Record initialized), tm5_status `APPLICATION/Awaiting Examination`, live_dead `LIVE`, records event `630 New Application-Record initialized`, charges fees. Returns the filing receipt `{confirmation_number, serial_number, filing_date, mark_text, owner_name, classes, fee_total, payment_method}`. Errors: `IncompleteApplicationError` (lists missing items), `PaymentDeclinedError` — no state change on error.

**`get_application`** — Returns the applicant's application (workspace view = TSDR status + events + documents + deadlines). Params: `application_id`. Behavior: re-evaluates the simulated clock; if today ≥ a pending office-action response deadline → transitions to `602 Abandoned-Failure to Respond` (DEAD); if today > NOA + current extension deadline → `606 Abandoned-No Statement of Use filed` (DEAD). Returns full `TrademarkApplication` with `deadline` summaries. Errors: `NotFoundError`.

**`list_applications`** — Lists the applicant's applications with status, live/dead, serial/reg number, classes. No params; returns `{applications: [...]}`.

**`withdraw_application`** — Voluntary abandonment. Params: `application_id`, `reason` (required). Effects: sets `602`-adjacent status `601 Abandoned-Express` (DEAD, tm5_status `APPLICATION/Withdrawn/Abandoned`), records event. Errors: `InvalidStateError` if already registered; `MissingReasonError`. This is the exit/recovery path.

### Prosecution (TEAS forms)

**`get_office_action`** — Retrieves the pending office action (TSDR document `OA`). Params: `application_id`. Behavior: on first call after the case is under examination, deterministically issues the nonfinal office action (status_code `641 Non-final action-Mailed`, phase `office_action_pending`, response_deadline = issue_date + 6 months) and records the event. Returns the `OfficeAction` with `refusals[]`, `requirements[]`, `response_deadline`. Errors: `NotFoundError` when none is pending; `InvalidStateError` if the case is not under examination.

**`respond_office_action`** — Files a TEAS response to a pending nonfinal office action. Params: `application_id`, `office_action_id`, `arguments` (string, required, ≥ 200 chars), `amendment_kind` (`none` default / `narrow_identification` / `delete_class`), `amended_identification` (string, required when narrowing), `class_number` (int, required when deleting). Behavior (deterministic): a response that **narrows the class-30 identification to a specified narrower set** or **deletes the conflicting class** is accepted → status_code `661 Response after non-Final action-Entered`, then after a short simulated delay `680 Approved for publication`; a response with only arguments is not accepted → `645 Final refusal-Mailed` (phase stays `office_action_pending`, kind `final`); a final refusal may not be re-responded in this environment (appeal/TTAB is out of scope) — the case can only be withdrawn. Errors: `InvalidStateError` (no pending action), `ValidationError` (short arguments, missing amendment fields), `FinalRefusalError` when trying to respond to a final refusal. Returns updated `OfficeAction` + application status.

**`file_statement_of_use`** — Files a Statement of Use (1(b) after NOA; TEAS SOU form; $150/class, https://www.uspto.gov/trademarks/apply/intent-use-itu-forms). Params: `application_id`, `specimen_id` per class (dict `{class_number: specimen_id}`), `first_use_anywhere_date`, `first_use_in_commerce_date` (per class, required). Behavior: validates each `1(b)` class has a specimen + dates; charges $150/class; sets status_code `744 Statement of Use-Filed` → `818 Statement of Use accepted-Approved for Registration` → `700 Registered` (after short delay), assigns registration_number and registration_date, tm5_status `REGISTRATION/Issued and Active`. Errors: `InvalidStateError` (not in NOA phase), `SpecimenRequiredError`, `ValidationError`, `DeadlinePassedError` (SOU deadline passed → `606` abandoned, must petition to revive). Returns acceptance notice.

**`request_extension_sou`** — Files a 6-month extension to file the SOU (TEAS extension form; $125/class; max 36 months from NOA total, https://www.uspto.gov/trademarks/apply/intent-use-itu-forms). Params: `application_id`. Behavior: charges $125/class; status_code `718`–`722` (Request for first–fifth extension-Filed) then `730`–`734` (First–Fifth Extension-Granted); increments extension_count; refuses beyond 5 extensions / 36 months from NOA with `MaxExtensionError`. Errors: `InvalidStateError`, `MaxExtensionError`.

**`petition_to_revive`** — Revives a DEAD application (petition to revive, $250, https://www.uspto.gov/trademarks/trademark-fee-information). Params: `application_id`, `petition_text` (required), `delay_reason` (one of `unintentional` / `unavoidable`). Behavior: charges $250; status_code `612 Petition to Revive-received` → `616 Revived-Awaiting Further Action`; live_dead back to `LIVE`; phase returns to `under_examination` (if abandoned for failure to respond) or `statement_of_use_pending` (if abandoned for no SOU, with a fresh 6-month SOU deadline). Errors: `InvalidStateError` if not DEAD; `MissingReasonError`. Returns petition decision.

**`get_registration`** — Returns registration details (TSDR `maintenance/{caseid}/info`-style + registration certificate data). Params: `application_id` or `registration_number` (exactly one). Returns `{registration_number, registration_date, mark_text, owner_name, classes, maintenance_due: {section_8_due_year, note: "Section 8 declaration due in the 6th year"}}`. Errors: `NotRegisteredError`, `NotFoundError`.

### Scenario control

**`advance_time`** — Advances the environment's simulated clock (mirrors SmartHomeShoppingSetup's simulated order time; USPTO deadlines are months long, so the agent needs explicit control). Params: `days` (int, 1–365, required). Effects: advances `today`; `get_application`/`get_office_action` then enforce any deadlines passed. Returns `{today, deadline_changes: [...]}`.

**Excluded source operations (peripheral/redundant for the core use cases):** TSDR multi-case `caseMultiStatus`, bundle/mega-bundle/zip/proxy routes, `rawImage`, multimedia, casemap, and `/pdfs`; the legacy `/v1` TSDR endpoints; assignment searches; post-registration maintenance filings (S8/S9/S15); TTAB opposition/appeal filings; Madrid 66(a) and Section 44 foreign-basis filings; design (design-code) search and stylized/design marks; ODP bulk data; and thin applicant-profile CRUD.

# 5. State & Rules

**Application lifecycle (status_code/status_text per USPTO Official Gazette status-line table, https://www.uspto.gov/news/og/con/files/cons181.htm):**

```
draft --pay_and_submit_application--> 630 New Application-Record initialized (LIVE, Awaiting Examination)
  → 638 New Application-Assigned to an examiner (Under Examination)
  → 641 Non-final action-Mailed            (office_action_pending; deadline = +6 months)
  → 661 Response after non-Final action-Entered
  → [680 Approved for publication → 686 Published for Opposition]  (30-day opposition window)
  → 1(a): 700 Registered
  → 1(b): 688 Notice of Allowance-Issued → (SOU or extensions) → 744 Statement of Use-Filed
  → 818 Statement of Use accepted-Approved for Registration → 700 Registered (REGISTRATION/Issued and Active)

Dead paths:
  602 Abandoned-Failure to Respond        (no response by 6-month deadline)
  606 Abandoned-No Statement of Use filed (no SOU/extension by deadline)
  601 Abandoned-Express                   (withdraw_application)
Dead → petition_to_revive ($250) → 612 Petition to Revive-received → 616 Revived-Awaiting Further Action (LIVE)
```

**Temporal rules (all computed against the simulated clock):**
- Office-action response: **6 months** from the action's issue date (https://www.uspto.gov/trademarks/apply/response-forms). No extension tool for office-action responses in this environment (scope).
- Opposition: **30 days** after publication in the Official Gazette (TMEP §1503); the seeded scenario deterministically has no opposition, so the window passes and the case proceeds.
- Notice of Allowance → Statement of Use: **6 months**, extendable in 6-month increments (**5 extension requests max**, **36 months total** from NOA; https://www.uspto.gov/trademarks/apply/intent-use-itu-forms). Extension fee $125/class; SOU fee $150/class (https://www.uspto.gov/trademarks/trademark-fee-information).

**Cross-entity rules:**
- Fee computation per class: base $350 (single-tier base fee since Jan 18, 2025 — TEAS Plus/Standard split eliminated; https://www.uspto.gov/trademarks/trademark-fee-information) + $200 if custom free-form identification + $100 if insufficient-information (one-word generic custom ID). Additional $200 per extra 1,000 free-form characters beyond the first 1,000 per class (referenced in the fee schedule; not exercised by seeded IDs).
- `1(a)` classes require specimen + first-use-anywhere and first-use-in-commerce dates at filing; `1(b)` classes require neither until the SOU.
- Mixed basis (some classes 1(a), some 1(b)) is allowed; the SOU flow applies only to `1(b)` classes.
- Specimen kind must match goods vs services kinds; a rejected specimen in the SOU triggers a nonfinal SOU office action (`807 Statement of Use-Non-final action-Mailed`) which must be re-responded by re-uploading a valid specimen (deadline 6 months).
- Clearance advisory: LIVE identical mark + overlapping class → red; LIVE similar mark + overlapping class → yellow; DEAD marks noted but not bars; verdict = max(red, yellow, green).
- One trademark per application (USPTO rule); one application per mark in this environment.
- `respond_office_action` deterministic acceptance: narrowing the identification or deleting the conflicting class resolves the §2(d) refusal; arguments alone maintain it as final; final refusals cannot be re-responded (appeal path excluded).
- Dead applications cannot file SOU/extensions; only `petition_to_revive` restores them.

# 6. Reference Data

### Nice international classes (USPTO goods-and-services list, https://www.uspto.gov/trademarks/basics/goods-and-services)
1 Chemicals · 2 Paints · 3 Cosmetics and cleaning preparations · 4 Lubricants and fuels · 5 Pharmaceuticals · 6 Metal goods · 7 Machinery · 8 Hand tools · 9 Electrical and scientific apparatus · 10 Medical apparatus · 11 Environmental control apparatus · 12 Vehicles · 13 Firearms · 14 Jewelry · 15 Musical instruments · 16 Paper goods and printed matter · 17 Rubber goods · 18 Leather goods · 19 Non-metallic building materials · 20 Furniture · 21 Housewares and glass · 22 Cordage and fibers · 23 Yarns and threads · 24 Fabrics · 25 Clothing · 26 Fancy goods · 27 Floor coverings · 28 Toys and sporting goods · 29 Meats and processed foods · 30 Staple foods · 31 Natural agricultural products · 32 Light beverages · 33 Wines and spirits · 34 Smokers' articles · 35 Advertising and business · 36 Insurance and financial · 37 Building construction and repair · 38 Telecommunications · 39 Transportation and storage · 40 Treatment of materials · 41 Education and entertainment · 42 Computer and scientific · 43 Hotels and restaurants · 44 Medical, beauty and agricultural · 45 Personal and legal.

### Trademark ID Manual seed entries (id: class — identification)
| id | class | identification |
|---|---|---|
| idm_coffee | 30 | Coffee |
| idm_coffee_beans | 30 | Coffee beans |
| idm_roasted_beans | 30 | Roasted coffee beans |
| idm_ground_coffee | 30 | Ground coffee |
| idm_brew_in | 30 | Coffee-based beverages |
| idm_tea | 30 | Tea |
| idm_hot_chocolate | 30 | Hot chocolate |
| idm_bakery_goods | 30 | Bakery goods |
| idm_pastries | 30 | Pastries |
| idm_cafe_services | 43 | Café services |
| idm_coffee_shop | 43 | Coffee shop services |
| idm_restaurant | 43 | Restaurant services |
| idm_retail_coffee | 35 | Retail store services featuring coffee, coffee beans, and coffee brewing equipment |
| idm_online_retail_coffee | 35 | On-line retail store services featuring coffee, coffee beans, and coffee brewing equipment |
| idm_t_shirts | 25 | T-shirts |
| idm_apparel | 25 | Clothing, namely, tops as clothing |
| idm_mugs | 21 | Mugs |
| idm_tumblers | 21 | Insulated beverage tumblers |

Custom IDs (not in ID Manual) cost $200/class; e.g. `Coffee roasted in small batches in Burbank, California` (custom).

### Seed federal-register marks (modeled on public USPTO records; serials in the documented 78xxxxxx–97xxxxxx ranges)
| wordmark | serial | reg no | live/dead | status_code/text | classes | owner |
|---|---|---|---|---|---|---|
| MAGNOLIA ROAST | 86221012 | 4623456 | LIVE | 700 Registered | 43 | Crescent City Roasters LLC |
| MAGNOLIA BAKERY | 86234567 | 4001123 | LIVE | 700 Registered | 30 | Magnolia Brands, Inc. |
| MAGNOLIA ROASTING CO. | 85701234 | null | DEAD | 602 Abandoned-Failure to Respond | 30 | (deceased) |
| STARBUCKS | 78462704 | 2410976 | LIVE | 700 Registered | 30, 43 | Starbucks Corporation |
| PEET'S COFFEE | 78123456 | 2789123 | LIVE | 700 Registered | 30, 43 | Peet's Coffee & Tea, Inc. |
| BLUE BOTTLE COFFEE | 85345678 | 4335678 | LIVE | 700 Registered | 30, 43 | Blue Bottle Coffee, Inc. |
| LA COLOMBE COFFEE | 86543210 | 4456789 | LIVE | 700 Registered | 30, 43 | La Colombe Torrefaction, Inc. |
| INTELLIGENTSIA COFFEE | 77890123 | 3890123 | LIVE | 700 Registered | 30 | Intelligentsia Coffee, Inc. |
| PHILZ COFFEE | 87654321 | 4567890 | LIVE | 700 Registered | 30, 43 | Philz Coffee, Inc. |
| KLATCH COFFEE | 88901234 | null | LIVE | 638 New Application-Assigned to an examiner | 43 | Klatch Coffee LLC |
| CAFÉ MAGNOLIA | 85432109 | null | DEAD | 601 Abandoned-Express | 43 | (voluntarily withdrawn) |
| APPLE | 78462704 | 1079371 | LIVE | 700 Registered | 9 | Apple Inc. |
| NIKE | 72016902 | 977938 | LIVE | 700 Registered | 25 | NIKE, Inc. |
| OPENAI | 97054561 | null | LIVE | 680 Approved for publication | 9, 42 | OpenAI, Inc. |
| BURBANK BLEND | 97412340 | null | LIVE | 686 Published for Opposition | 30 | Burbank Roastery Co. |

### Fee schedule (effective Jan 18, 2025; https://www.uspto.gov/trademarks/trademark-fee-information)
| item | fee |
|---|---|
| Base application, per class (Section 1/44) | $350 |
| Insufficient information, per class | $100 |
| Free-form ID instead of ID Manual, per class | $200 |
| Each additional 1,000 free-form characters beyond first 1,000, per class | $200 |
| Amendment to allege use / Statement of Use, per class | $150 |
| Extension of time to file Statement of Use, per class | $125 |
| Petition to revive abandoned application | $250 |
| Refused/charged-back payment processing | $50 |
| Section 8 declaration, per class | $325 |
| Combined Section 8 & 15, per class | $575 |
| Combined Section 8 & 9 (renewal), per class | $650 |
| Section 15 incontestability, per class | $250 |

### Status codes used (USPTO Official Gazette status-line table, https://www.uspto.gov/news/og/con/files/cons181.htm)
630 New Application-Record initialized · 638 New Application-Assigned to an examiner · 641 Non-final action-Mailed · 645 Final refusal-Mailed · 661 Response after non-Final action-Entered · 680 Approved for publication · 686 Published for Opposition · 688 Notice of Allowance-Issued · 718–722 Request for first–fifth extension-Filed · 730–734 First–Fifth Extension-Granted · 744 Statement of Use-Filed · 807 Statement of Use-Non-final action-Mailed · 818 Statement of Use accepted-Approved for Registration · 700 Registered · 601 Abandoned-Express · 602 Abandoned-Failure to Respond · 606 Abandoned-No Statement of Use filed · 612 Petition to Revive-received · 616 Revived-Awaiting Further Action.

### TM5 Common Status Descriptors (https://tmexpress.com/trademark-status/)
LIVE: APPLICATION/Awaiting Examination, APPLICATION/Under Examination, APPLICATION/Published for Opposition, APPLICATION/Opposition Pending, APPLICATION/Appeal of Refusal Pending, REGISTRATION/Issued and Active, REGISTRATION/Published for Opposition, REGISTRATION/Opposition Pending, REGISTRATION/Cancellation/Invalidation Pending. DEAD: APPLICATION/Refused/Dismissed or Invalidated, APPLICATION/Withdrawn/Abandoned, REGISTRATION/Cancelled/Invalidated, REGISTRATION/Surrendered, REGISTRATION/Expired.

# 7. Response Examples

**`search_marks`** (TM Search summary shape; https://apis.io/apis/uspto-trademark-search-api/...):
```json
{
  "query": "MAGNOLIA",
  "total": 4,
  "page": 0,
  "size": 10,
  "marks": [
    {
      "serial_number": "86221012",
      "registration_number": "4623456",
      "wordmark": "MAGNOLIA ROAST",
      "mark_type": ["SERVICE MARK"],
      "live_dead": "LIVE",
      "tm5_status": "REGISTRATION/Issued and Active",
      "status_code": 700,
      "status_text": "Registered",
      "filing_date": "2013-02-05",
      "registration_date": "2013-07-09",
      "owner_name": "Crescent City Roasters LLC",
      "classes": [43],
      "goods_and_services": ["(REGISTERED) IC 043: Café services."]
    },
    {
      "serial_number": "85701234",
      "registration_number": null,
      "wordmark": "MAGNOLIA ROASTING CO.",
      "mark_type": ["TRADEMARK"],
      "live_dead": "DEAD",
      "tm5_status": "APPLICATION/Withdrawn/Abandoned",
      "status_code": 602,
      "status_text": "Abandoned-Failure to Respond",
      "filing_date": "2012-08-14",
      "registration_date": null,
      "owner_name": "Gulf Coast Coffee Company",
      "classes": [30],
      "goods_and_services": ["(ABANDONED) IC 030: Coffee."]
    }
  ]
}
```

**`get_mark`** (TSDR case-status projection; https://github.com/smcronin/uspto-cli/blob/v0.3.0/docs/tsdr-api/response-schemas.md):
```json
{
  "serial_number": "86221012",
  "registration_number": "4623456",
  "mark": { "wordmark": "MAGNOLIA ROAST", "standard_character_mark": true },
  "live_dead": "LIVE",
  "tm5_status": "REGISTRATION/Issued and Active",
  "status_code": 700,
  "status_text": "Registered",
  "status_date": "2013-07-09",
  "filing_date": "2013-02-05",
  "registration_date": "2013-07-09",
  "owner_name": "Crescent City Roasters LLC",
  "owner_entity_type": "LIMITED LIABILITY COMPANY",
  "attorney": "Perkins, G. (Reg. No. 52,341)",
  "correspondent_email": "gperkins@examplelaw.com",
  "filing_bases": ["1(a)"],
  "classes": [
    { "class_number": 43, "identification": "Café services", "status": "registered" }
  ]
}
```

**`pay_and_submit_application`** (Trademark Center filing receipt):
```json
{
  "confirmation_number": "TC-2026-7712345",
  "serial_number": "97412345",
  "filing_date": "2026-07-20",
  "mark_text": "MAGNOLIA ROAST",
  "mark_type": "TRADEMARK AND SERVICE MARK",
  "owner_name": "Marisol Vega",
  "legal_entity_type": "sole proprietorship",
  "classes": [
    { "class_number": 30, "identification": "Roasted coffee beans", "basis": "1(b)", "fee": 350 },
    { "class_number": 43, "identification": "Café services", "basis": "1(b)", "fee": 350 }
  ],
  "fee_total": 700,
  "payment_method": "Visa ••• 4242",
  "status_code": 630,
  "status_text": "New Application-Record initialized",
  "tm5_status": "APPLICATION/Awaiting Examination",
  "live_dead": "LIVE"
}
```

**`get_office_action`** (nonfinal office action, first action):
```json
{
  "office_action_id": "oa_0001",
  "action_number": 1,
  "kind": "nonfinal",
  "issue_date": "2026-08-03",
  "response_deadline": "2027-02-03",
  "refusals": [
    {
      "section": "15 U.S.C. §1052(d)",
      "citation": "U.S. Reg. No. 4623456 (MAGNOLIA ROAST, IC 043)",
      "grounds": "Applicant's mark is likely to be confused with the registered mark MAGNOLIA ROAST for café services, which are related to applicant's coffee goods and café services; the marks are identical and the goods/services travel in the same trade channels."
    }
  ],
  "requirements": [
    { "type": "identification", "detail": "Amend identification to specify the goods, e.g., 'Roasted coffee beans' for IC 030." }
  ],
  "status": "pending"
}
```

**`check_clearance`**:
```json
{
  "query": "MAGNOLIA ROAST",
  "class_numbers": [30, 43],
  "verdict": "yellow",
  "conflicting_marks": [
    {
      "serial_number": "86221012",
      "wordmark": "MAGNOLIA ROAST",
      "live_dead": "LIVE",
      "tm5_status": "REGISTRATION/Issued and Active",
      "classes": [43],
      "match": "identical wordmark, overlapping class 43",
      "severity": "red"
    },
    {
      "serial_number": "86234567",
      "wordmark": "MAGNOLIA BAKERY",
      "live_dead": "LIVE",
      "tm5_status": "REGISTRATION/Issued and Active",
      "classes": [30],
      "match": "shares distinctive word MAGNOLIA, overlapping class 30",
      "severity": "yellow"
    }
  ],
  "notes": [
    "MAGNOLIA ROASTING CO. is DEAD (602) and is not a bar to registration (TMEP 1504).",
    "A clearance search is advisory only and does not bind the USPTO."
  ]
}
```

**`file_statement_of_use`** (1(b) → registration):
```json
{
  "application_id": "app_0001",
  "serial_number": "97412345",
  "status_code": 818,
  "status_text": "Statement of Use accepted-Approved for Registration",
  "tm5_status": "REGISTRATION/Issued and Active",
  "live_dead": "LIVE",
  "registration_number": "6500123",
  "registration_date": "2028-03-14",
  "fees_charged": 300,
  "classes": [
    { "class_number": 30, "specimen": "spec_0003", "specimen_accepted": true, "first_use_in_commerce_date": "2027-09-01" },
    { "class_number": 43, "specimen": "spec_0004", "specimen_accepted": true, "first_use_in_commerce_date": "2027-11-15" }
  ],
  "message": "Your Statement of Use was accepted. Your mark is now registered."
}
```

**`request_extension_sou`** (first extension after NOA):
```json
{
  "application_id": "app_0001",
  "status_code": 730,
  "status_text": "First Extension-Granted",
  "extension_count": 1,
  "sou_deadline": "2027-08-02",
  "months_used_from_noa": 12,
  "fees_charged": 250,
  "message": "Your request for a 6-month extension to file the Statement of Use is granted. Deadline: 2027-08-02. You may request up to 5 extensions and no more than 36 months from the Notice of Allowance."
}
```

**`petition_to_revive`** (recovery path):
```json
{
  "application_id": "app_0001",
  "serial_number": "97412345",
  "status_code": 616,
  "status_text": "Revived-Awaiting Further Action",
  "live_dead": "LIVE",
  "tm5_status": "APPLICATION/Under Examination",
  "delay_reason": "unintentional",
  "fees_charged": 250,
  "new_response_deadline": "2026-10-01",
  "decision": "GRANTED"
}
```

**`get_registration`**:
```json
{
  "registration_number": "6500123",
  "registration_date": "2028-03-14",
  "mark_text": "MAGNOLIA ROAST",
  "owner_name": "Marisol Vega",
  "classes": [30, 43],
  "tm5_status": "REGISTRATION/Issued and Active",
  "maintenance_due": {
    "section_8_due_year": 2034,
    "note": "A Section 8 declaration of continued use is due in the 6th year after registration ($325/class)."
  }
}
```

**Error envelope** (consistent across tools):
```json
{
  "error": {
    "code": "InvalidStateError",
    "message": "only draft applications can be edited",
    "details": "current status: APPLICATION/Awaiting Examination"
  }
}
```