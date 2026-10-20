# 1. Direction

**TradeFinanceDesk** — a bank trade-services / documentary letter-of-credit (LC) operations desk that reproduces the SWIFT MT7xx documentary-credit message model (issuance `MT700`, amendment `MT707`) and the credit owed under UCP 600 / ISBP 745 examination lifecycle. It fills a genuine gap: no existing environment covers trade finance or documentary credits. It is the natural counterparty workflow to the existing customs-import desk (CustomsEntryFilingDesk) and ocean NVOCC forwarder (OceanCargoFreightForwardingDesk) — the very documents its operator examines (commercial invoice, bill of lading, packing list, certificate of origin) are the outputs those desks produce. All counterparties, credits, presentations, documents, and drawings live in desk state, so every workflow completes self-contained against a simulated banking calendar.

# 2. Overview

TradeFinanceDesk is the trade-services back office of a single bank for one corporate client's documentary-credit portfolio. Its central resource is the **LetterOfCredit** — the LC — recorded with the full SWIFT MT700 field set (field 40A form, 31D expiry, 32B amount, 44C latest shipment, 45A goods description, 46A documents required, 48 presentation period, 49 confirmation), and amendable through the `MT707` field model. Each LC has an **Applicant** (importer) and a **Beneficiary** (exporter), both rows in the bank's **Customer** master.

A **Presentation** is the batch of documents a beneficiary tenders under an LC. The desk **examines** it within UCP 600's five banking days; if the documents comply, the desk **pays** (sight), **accepts** (tenored), or **negotiates** and then **releases** the documents to the applicant. If they do not comply, the desk issues a single **discrepancy notice** (UCP 600 art. 16) listing every discrepancy, after which the beneficiary may re-present or the applicant may waive. A lighter **standby-LC / drawing** path (ISP98 / SP-800) sits beside the documentary lifecycle.

The desk also owns an on-demand **Deadline** inventory derived from `DeskProfile.today` and the banking-holiday calendar: expiry (31D), latest shipment (44C), presentation period (48, default 21 calendar days after shipment per UCP 600 art. 14(c)), the five-banking-day examination window (art. 14(b)/16(d)), and the maturity date for tenored credits.

# 3. Entities

All monetary amounts are integers in ISO 4217 minor units (USD cents). Dates are `YYYY-MM-DD`; datetimes are ISO-8601. Every entity carries `created_at` and `updated_at`.

### DeskProfile
Singleton seed: the bank's trade-services identity and every temporal policy window.
- `desk_id` (string) — e.g. `trade_desk_01`.
- `bank_name` (string), `swift_bic` (string, 8/11 chars).
- `swift_lt_address` (string) — LT address on MT700 field 78/sender.
- `default_currency` (ISO 4217 code).
- `applicant_customer_id` (string) — the acting importer whose credit portfolio this desk manages.
- `charging_basis` (enum: `FULL_OF_CREDIT` | `PER_CENT` | `PERIOD` — MT700 71B).
- `policy_windows` (object) — banking-day and calendar-day windows (`examination_banking_days=5`, `default_presentation_days=21`, `advice_days`, `standby_drawing_days`).
- `holiday_calendar` (array of `YYYY-MM-DD`) — banking holidays used for banking-day arithmetic.
- `today` (date) — the simulated current date.

### Customer
The bank's counterparty master; both LC parties are rows here.
- `customer_id` (string), `customer_name` (string), `customer_type` (enum: `APPLICANT` | `BENEFICIARY` | `BOTH`).
- `address` (object: `street1`, `street2`, `city`, `state_province`, `postal_code`, `country_code`).
- `swift_bic` (optional), `correspondent_bank` (optional), `email`, `phone`.
- `sanctioned` (boolean), `status` (enum: `ACTIVE` | `INACTIVE`).
- `created_at`, `updated_at`.

### LetterOfCredit
The ISO-7002/SWIFT-recorded credit; the central aggregate. Fields map 1:1 to MT700 field numbers.
- `lc_number` (string) — branch-prefixed, e.g. `IM0001234`; derived from a per-desk sequence.
- `status` (enum: `ISSUED` | `AMENDED` | `EXPIRED` | `CLOSED` | `CANCELLED` | `STANDBY_ISSUED`).
- **Field 27** `sequence_of_total` (string, `"1/1"`).
- **Field 40A** `form_of_credit` (enum: `IRREVOCABLE` | `IRREVOCABLE_TRANSFERABLE` | `IRREVOCABLE_STANDBY`).
- **Field 20** `documentary_credit_number` (string).
- **Field 31C** `date_of_issue` (date).
- **Field 31D** `expiry` — object `{date: date, place: string}`.
- **Field 32B** `currency_code`, `amount_minor` (int; docstring: `amount` MT format decimal).
- **Field 39A** `percentage_tolerance` (string, e.g. `"05/05"`).
- **Field 39B** `maximum_amount_minor` (optional int).
- **Field 39C** `additional_amounts_covered` (optional string).
- **Field 41a** `available_with` (swift_bic of nominated bank or `"ANY"`), `available_by` (enum: `BY_PAYMENT` | `BY_ACCEPTANCE` | `BY_NEGOTIATION` | `BY_DEF_PAYMENT`).
- **Field 42C** `drafts_at` (string, e.g. `"AT SIGHT"` / `"30 DAYS AFTER B/L DATE"`), **42a** `drawee`.
- **Field 42P** `deferred_payment_details` (optional string).
- **Field 43P** `partial_shipments` (enum: `ALLOWED` | `NOT_ALLOWED`), **43T** `transshipment` (enum `ALLOWED` | `NOT_ALLOWED`).
- **Field 44A** `loading_on_board_from`, **44E** `for_transportation_to`, **44C** `latest_date_of_shipment` (date), **44D** `shipment_period` (optional).
- **Field 45A** `description_of_goods` (text) — the goods clause the invoice lines must reconcile to.
- **Field 46A** `documents_required` (array of `DocumentRequirement` objects: `document_kind`, `issuing_party`, `clauses`).
- **Field 47A** `additional_conditions` (array of strings).
- **Field 48** `period_for_presentation` (string, e.g. `"15 DAYS"`).
- **Field 49** `confirmation_instructions` (enum: `CONFIRM` | `MAY_ADD` | `WITHOUT`).
- **Field 50** `applicant_customer_id`; **Field 59** `beneficiary_customer_id`.
- **Field 53a** `reimbursing_bank` (optional), **57a** `advising_bank`, **71B** `charges`, **72** `sender_to_receiver_info`, **78** `instructions_to_paying_bank`.
- `issued_to_advising_at` (datetime), `advised_at` (datetime).
- `standby` (boolean) and `standby_draw_terms` (optional text) — set when 40A = `IRREVOCABLE_STANDBY`.
- `amendments` (array of `LcAmendment` refs), `presentations` (array of `Presentation` refs).
- `original_documents_released` (boolean), `closed_at`, `created_at`, `updated_at`.

### LcAmendment
Record of an MT707 amendment to an issued LC.
- `amendment_id` (string), `lc_number` (string), `amendment_number` (int).
- `issued_at` (datetime), `issued_to_advising_at` (datetime), `advised_at` (datetime).
- `accepted_by_beneficiary` (boolean | null), `accepted_at` (optional).
- `fields_changed` (object) — the subset of changed MT700 fields (32B new amount, 31D new expiry, 44C new shipment, 46A new documents, etc.).
- `changed_amount_minor` (optional int), `changed_expiry` (optional date), `changed_latest_shipment` (optional date).
- `status` (enum: `ISSUED` | `ADVISED` | `ACCEPTED` | `DECLINED` | `WITHDRAWN`). Per UCP 600 art. 10, an amendment takes effect only on beneficiary acceptance; a pre-advised but unaccepted amendment does not bind.
- `created_at`, `updated_at`.

### Presentation
The batch of documents tendered under an LC; the examination unit of work.
- `presentation_id` (string), `lc_number` (string).
- `presentation_number` (int) — per-LC sequential.
- `presented_at` (date) — actual tender date; UCP 600 art. 33: a presentation made after banking hours is deemed next banking day.
- `presenting_bank` (optional), `is_negotiation` (boolean).
- `currency_code`, `amount_requested_minor` (int).
- `documents` (array of `Document` refs), `line_items` (array of `PresentationLineItem`).
- `examine_start_banking_day` (date), `examination_due_date` (date) — close of 5th banking day after presentation (art. 14(b)/16(d)).
- `examination_status` (enum: `PENDING` | `COMPLYING` | `DISCREPANT` | `REFUSED` | `WAIVED` | `PAID` | `ACCEPTED` | `RELEASED` | `CLOSED`).
- `discrepancies` (array of `Discrepancy`), `notice_of_refusal_sent_at` (datetime | null).
- `waiver_requested_at`, `waiver_granted_at` (datetime | null).
- `drawn_amount_minor` (int), `settlement` (object: `type`, `maturity_date`, `paid_at`, `release_at`).
- `created_at`, `updated_at`.

### PresentationLineItem
One itemised line on a presentation (from the commercial invoice).
- `line_id`, `presentation_id`.
- `description` (string), `quantity` (decimal), `unit_of_measure` (string).
- `unit_price_minor` (int), `amount_minor` (int).
- `hs_code` (optional), `country_of_origin` (optional).

### Document
A presented paper/electronic document; the object an examiner inspects.
- `document_id` (string), `presentation_id` (string).
- `document_kind` (enum:`COMMERCIAL_INVOICE` | `TRANSPORT_DOCUMENT` | `BILL_OF_LADING` | `PACKING_LIST` | `INSURANCE_DOCUMENT` | `CERTIFICATE_OF_ORIGIN` | `DRAFT` | `STAND_BY_DEMAND` | `OTHER`).
- `issuer` (string), `document_number` (string), `issue_date` (date).
- `on_board_date` (optional date — for transport documents, the shipment evidence).
- `amount_minor` (optional), `currency_code` (optional).
- `consignee`, `notify_party`, `description` (text).
- `presented_at` (date), `content_ref` (string).
- `created_at`, `updated_at`.

### Discrepancy
A single finding in the examination.
- `discrepancy_id`, `presentation_id`.
- `category` (enum: `AMOUNT` | `DATE` | `TRANSPORT` | `INSURANCE` | `INVOICE` | `DESCRIPTION` | `BENEFICIARY_CONSIGNEE` | `DOCUMENT` | `ENDORSEMENT` | `OTHER`).
- `document_id` (nullable), `description` (string), `resolution_status` (enum: `OPEN` | `CORRECTED` | `WAIVED`).
- `created_at`, `resolved_at`.

### StandbyDrawing
A demand presented under a standby LC (ISP98 / SP-800).
- `drawing_id`, `lc_number`, `presented_at` (date).
- `drawing_number` (int), `demand_amount_minor` (int), `presenter`.
- `statements` (object) — the demand statement clauses drawn.
- `status` (enum:`PENDING` | `COMPLYING` | `DISCREPANT` | `HONOURED` | `REJECTED`).
- `examination_due_date` (date), `honoured_at` / `rejected_at` (optional).
- `created_at`, `updated_at`.

### Deadline
Derived, never-stored obligation row computed against `DeskProfile.today` and the holiday calendar.
- `deadline_id`, `kind` (enum: `EXPIRY` | `LATEST_SHIPMENT` | `PRESENTATION_PERIOD` | `EXAMINATION_DUE` | `MATURITY` | `AMENDMENT_ACCEPT` | `STANDBY_DRAWING` | `WITHDRAWAL`).
- `subject_type`, `subject_id`, `obligation` (text).
- `basis_date`, `due_date`, `days_remaining` (int, negative = overdue).
- `status` (enum: `OPEN` | `DUE_TODAY` | `OVERDUE` | `MET`), `consequence` (text).

### ReferenceTable
Controlled vocabularies shipped with the desk (forms of credit, available-by values, confirmation instructions, document kinds, discrepancy categories, statuses, currencies, countries, ISBP discrepancy wording templates).

### DeskEvent
Append-only audit ledger mirroring every state advance (`issue`, `advise`, `amend`, `present`, `examine`, `refuse`, `waive`, `pay`, `accept`, `release`, `draw`, `close`).

# 4. Tools

Selected operations (~23) cover the whole operator lifecycle: issue → amend → present → examine → honour/refuse → waive/correct → close. Source operations intentionally excluded as redundant/peripheral: data-only getters, MT710 transferable-credit issuance, MT720/MT721 transfer, back-to-back credit, silent confirmation, MT752/756 reimbursement-drawings telexes, and MT740 authorization — none are required by the core use cases.

### get_desk_profile
Read-only. Returns the DeskProfile (bank identity, default currency, applicant, policy windows, holiday calendar, `today`). No parameters. Errors: none.

### get_reference_data
Discovery of every controlled code table before a write. Parameters: `table` (string), `query` (string, optional), `limit` (int, default 20). Returns the table rows. Errors: `invalid_table`.

### search_customers
Find counterparties by name/country/type to obtain `customer_id`. Parameters: `name_contains`, `country_code`, `customer_type`, `limit` (default 20). Returns matching Customers. Errors: none (empty list if none).

### get_customer
Read one Customer by `customer_id`. Errors: `not_found`.

### create_customer
Onboard a new counterparty (applicant/beneficiary). Parameters: `customer_name`, `customer_type`, `address` (object), `swift_bic` (optional), `email`, `phone`, `sanctioned` (default false). Validates `country_code`. Returns the created Customer. Errors: `validation_error`, `dup_external_identifier`.

### create_letter_of_credit
The issuance advance: opens an LC and produces the MT700 field record. Parameters: the full MT700 field set — `form_of_credit`, `expiry` `{date, place}`, `currency_code`, `amount_minor`, `available_with`, `available_by`, `applicant_customer_id`, `beneficiary_customer_id`, `latest_date_of_shipment`, `loading_on_board_from`, `for_transportation_to`, `description_of_goods`, `documents_required` (array), `additional_conditions`, `period_for_presentation`, `confirmation_instructions`, `partial_shipments`, `transshipment`, `drafts_at`, `drawee`, `deferred_payment_details`, `advising_bank`, `charges`, `reimbursing_bank`, `percentage_tolerance`, `maximum_amount_minor`. Behavior: validates parties exist and are not sanctioned, currency known, expiry ≥ latest shipment ≥ today; if `form_of_credit=IRREVOCABLE_STANDBY`, requires `standby_draw_terms`. Issues to advising bank and sets `issued_to_advising_at`. Returns the full LetterOfCredit. Errors: `validation_error`, `sanctioned_party`, `insufficient_terms`.

### get_letter_of_credit
Read one LC by `lc_number` (or `documentary_credit_number`) with nested amendments/presentations. Errors: `not_found`.

### list_letters_of_credit
Work/discovery queue. Parameters: `status`, `form_of_credit`, `beneficiary_customer_id`, `expiry_from`, `expiry_to`, `limit` (default 20). Returns LCs with next open deadline attached. Errors: none.

### amend_letter_of_credit
The MT707 amendment advance. Parameters: `lc_number`, and any subset of changed fields — `amount_minor`, `expiry`, `latest_date_of_shipment`, `documents_required`, `description_of_goods`, `additional_conditions`, `period_for_presentation`, `available_by`. Behavior: creates an `LcAmendment`; an amendment is **not binding** until beneficiary acceptance (UCP 600 art. 10) — the original terms govern until then; conflicting amendments are rejected. Returns the LcAmendment. Errors: `amendment_conflict`, `not_issued`, `invalid_change`.

### accept_amendment
Beneficiary's acceptance of a pending amendment, making the changed terms binding (art. 10). Parameter: `amendment_id`. Returns updated LetterOfCredit. Errors: `not_pending`, `amendment_withdrawn`.

### reject_amendment
Beneficiary's refusal of an amendment; the original credit continues unchanged (art. 10). Parameter: `amendment_id`. Errors: `not_pending`.

### cancel_letter_of_credit
Withdraw a credit before any presentation. Parameter: `lc_number`. Behavior: allowed only while no complying presentation is pending; sets `CANCELLED`. Errors: `presentation_pending`.

### submit_presentation
The tender advance: register documents presented under an LC. Parameters: `lc_number`, `presented_at` (default `today`), `documents` (array with `document_kind`, `document_number`, `issue_date`, `on_board_date`, `amount_minor`, `currency_code`, `issuer`, `description`, `content_ref`), `presenting_bank`, `currency_code`, `amount_requested_minor`. Behavior: rejects if LC not issued/amended or already closed/expired, or if presented after the presentation-period/expiry deadline (art. 14(c)/6(d)); computes `examine_start_banking_day` and `examination_due_date` (+5 banking days). Returns the Presentation. Errors: `expired`, `not_issued`, `late_presentation`, `validation_error`.

### add_presented_document
Attach a further document to an unexamined presentation. Parameters: `presentation_id`, the document fields. Errors: `already_examined`, `not_found`.

### get_presentation
Read one Presentation with its documents, line items, and discrepancies. Errors: `not_found`.

### list_presentations
Queue of presentations by LC/status/due window. Parameters: `lc_number`, `examination_status`, `due_before`, `limit`. Returns Presentations with their examination-due dates. Errors: none.

### examine_presentation
The core examination advance (UCP 600 art. 14/16, ISBP 745). Parameters: `presentation_id`. Behavior: examines documents on their face only, cross-checking each against the LC terms — invoice amount ≤ credit amount (art. 18(b)), date within expiry and shipment and presentation period, transport evidence and insurance cover consistency, beneficiary/consignee consistency with the credit, and shipping-document clauses per 46A. Recomputes whether the presentation is `COMPLYING` or `DISCREPANT`, and emits the resulting Discrepancy list. Must run within the 5 banking days (`examination_due_date`). Returns the Presentation with discrepancies and the examination verdict. Errors: `not_presented`, `examination_overdue` (the desk's clock visibility warning, non-blocking), `no_documents`.

### issue_discrepancy_notice
The art. 16 refusal advance. Parameter: `presentation_id`. Behavior: must issue a **single** notice listing **every** discrepancy no later than the close of the 5th banking day (16(d)); sets the Presentation to `REFUSED`, records `notice_of_refusal_sent_at`; the issuing bank may not later hold the documents hostage to wrongful dishonor. Returns the refusal notice (discrepancy list). Errors: `complying`, `notice_deadline_passed`.

### request_waiver
Applicant's request to accept discrepant documents (art. 16(b)). Parameter: `presentation_id`. Errors: `not_refused`.

### waive_discrepancies
The applicant grants a waiver; the discrepancies are accepted and the presentation proceeds to honour. Parameter: `presentation_id`. Behavior: sets each Discrepancy `WAIVED`, Presentation -> `WAIVED`, ready for settlement/release. Errors: `not_refused`.

### make_payment
Sight settlement for a complying (or waived) presentation. Parameters: `presentation_id`, `paying_instrument` (optional), `paid_at` (default `today`). Behavior: validates drawn amount ≤ available credit (after tolerance/amendment), debits/credits as `settlement.type=PAYMENT`, sets `paid_at`, and (by default) releases the documents. Returns the Presentation with settlement. Errors: `not_compliant`, `exceeds_credit`, `already_settled`.

### accept_for_deferred_payment
Tenor settlement. Parameters: `presentation_id`, `maturity_calculation` (enum: `FROM_SIGHT` | `FROM_SHIPMENT_DATE`), `tenor_days` (int), `reference_date` (optional). Behavior: computes the banker's-acceptance/deferred **maturity date** (drafts-at tenor from sight or on-board date), records `settlement.type=ACCEPTANCE` with `maturity_date`, and releases documents. Returns the Presentation with maturity. Errors: `not_compliant`, `tenor_required` (LC not accepted/deferred), `already_settled`.

### record_negotiation
Nominated-bank purchase of a complying presentation. Parameter: `presentation_id`, `negotiated_amount_minor`, `negotiation_discount_minor` (optional). Behavior: marks `settlement.type=NEGOTIATION`, pays the beneficiary net of discount, releases documents. Errors: `not_compliant`, `not_negotiable` (LC not `BY_NEGOTIATION`), `amount_mismatch`.

### release_documents
Hand the original documents to the applicant against payment/acceptance/negotiation. Parameter: `presentation_id`. Behavior: sets `original_documents_released=true`, Presentation -> `RELEASED`; if an LC is satisfied, marks it for closure. Errors: `unscheduled_release` (no settlement), `already_released`.

### present_standby_drawing
Tender a demand under a standby LC. Parameters: `lc_number`, `demand_amount_minor`, `statements` (object), `presented_at`. Behavior: opens a StandbyDrawing with its own examination due; ISP98: a complying demand is honoured. Errors: `not_standby`, `expired`.

### decide_standby_drawing
Examine and rule on a standby drawing. Parameters: `drawing_id`, `decision` (enum: `HONOUR`, `REJECT`), `reasons` (array, required on reject). Behavior: `HONOUR` records payment; `REJECT` requires listing each stated discrepancy (ISP98 rule 3.08). Returns the StandbyDrawing. Errors: `not_pending`, `missing_reasons`.

### close_letter_of_credit
Close an LC after expiry or after all presentations settled. Parameter: `lc_number`, `reason` (enum: `EXPIRED` | `FULLY_UTILIZED` | `APPLICANT_REQUEST`). Behavior: requires no open presentation/drawing; sets `CLOSED`/`EXPIRED`, `closed_at`. Errors: `open_presentation`, `not_issued`.

### list_deadlines
The derived obligation inventory. Parameters: `kind`, `subject_id`, `horizon_days` (default 30), `include_overdue` (default true). Returns Deadline rows computed against `today` + holiday calendar. Errors: none.

### check_compliance
The audit gate. Parameter: `horizon_days` (default 30), `lc_number` (optional). Behavior: recomputes every clock; flags missed examination deadlines (art. 14/16), presentations beyond expiry/presentation period, un-advised amendments, uncleared refusals, unclosed fully-settled credits, and any wrong deposit/honour. Returns violations and warnings with their UCP citations. Errors: none.

# 5. State & Rules

**LetterOfCredit lifecycle:** `ISSUED` → (amendments, pending acceptance) → `ADVISED` → (drawings / presentations) → `CLOSED` / `EXPIRED` / `CANCELLED`. A credit that is neither cancelled nor closed expires on its 31D date at its place. A `STANDBY_ISSUED` credit may be drawn within its validity.

**Amendment rule (UCP 600 art. 10):** an amendment is not binding until the beneficiary accepts it; a rejected or un-accepted amendment leaves the original terms in force. Conflicting simultaneous amendments are invalid.

**Presentation rules (UCP 600 art. 6, 14, 33):** a presentation must be made at the expiry place on/before the expiry date and within the 48 presentation period (default 21 calendar days after shipment, 14(c)); a presentation tendered outside banking hours is deemed made on the next banking day (33).

**Examination rule (art. 14(b), 16(d)):** the issuing (or confirming/nominated) bank has a **maximum of 5 banking days following the day of presentation** to examine and determine compliance. If discrepant, the bank must give a **single** notice refusing documents, listing **each** discrepancy, no later than the close of that 5th banking day; failure to do so precludes asserting the discrepancies. The `examination_status` and `examination_due_date` drive the running clock.

**Complying determination:** documents examined on their face only (14(a)); data in a document need not be identical to, but must not conflict with, other documents or the credit (14(d)); the commercial invoice may not exceed the credit amount (18(b)); transport/insurance clauses must meet 46A and arts. 19–28. `examine_presentation` implements ISBP 745 cross-field consistency checks and emits a Discrepancy per failure.

**Settlement & maturity (arts. 7, 8):** a sight `BY_PAYMENT` credit pays on complying presentation; `BY_ACCEPTANCE` and `BY_DEF_PAYMENT` credits mature at the tenor from sight or shipment date; `BY_NEGOTIATION` pays the beneficiary net of discount. Complying or waived presentations are paid, accepted, or negotiated; a refused presentation is not paid until corrected and re-presented or the discrepancies are waived. Documents are released only against the settlement (unless the applicant pays before).

**Standby rule (ISP98 rule 3.08):** a demand must be examined within `policy_windows.standby_drawing_days`; a rejection must state each discrepancy.

**Temporal arithmetic:** banking-day arithmetic (examination window, drawing window) steps over `DeskProfile.holiday_calendar` and weekends; calendar-day arithmetic (presentation period, expiry, latest shipment) does not. Every derived obligation is computed on demand from `today`; nothing is hard-coded.

# 6. Reference Data

### forms_of_credit
`IRREVOCABLE`, `IRREVOCABLE_TRANSFERABLE`, `IRREVOCABLE_STANDBY`.

### available_by (41a)
`BY_PAYMENT`, `BY_ACCEPTANCE`, `BY_NEGOTIATION`, `BY_DEF_PAYMENT`.

### confirmation_instructions (49)
`CONFIRM`, `MAY_ADD`, `WITHOUT`.

### allowed_not_allowed (43P/43T)
`ALLOWED`, `NOT_ALLOWED`.

### document_kinds (46A)
`COMMERCIAL_INVOICE`, `BILL_OF_LADING`, `OCEAN_BL`, `MULTIMODAL_TRANSPORT_DOCUMENT`, `AIR_WAYBILL`, `RAIL_WAYBILL`, `PACKING_LIST`, `WEIGHT_LIST`, `INSURANCE_DOCUMENT`, `CERTIFICATE_OF_ORIGIN`, `CERTIFICATE_OF_QUALITY`, `INSPECTION_CERTIFICATE`, `DRAFT`, `DRAWN_UNDER_CREDIT`, `STAND_BY_DEMAND`.

### discrepancy_categories
`AMOUNT`, `DATE`, `TRANSPORT`, `INSURANCE`, `INVOICE`, `DESCRIPTION`, `BENEFICIARY_CONSIGNEE`, `DOCUMENT`, `ENDORSEMENT`, `OTHER`.

### tenors / maturity_types
`AT_SIGHT`, `DAYS_AFTER_SIGHT`, `DAYS_AFTER_SHIPMENT_DATE`, `DAYS_AFTER_BL_DATE`, `DAYS_AFTER_DOCUMENT_PRESENTATION`.

### lc_statuses
`ISSUED`, `ADVISED`, `AMENDED`, `EXPIRED`, `CLOSED`, `CANCELLED`, `STANDBY_ISSUED`.

### presentation_statuses
`PENDING`, `COMPLYING`, `DISCREPANT`, `REFUSED`, `WAIVED`, `PAID`, `ACCEPTED`, `RELEASED`, `CLOSED`.

### currencies (ISO 4217)
`USD`, `EUR`, `GBP`, `JPY`, `CNY`, `CAD`, `AUD`, `CHF`, `HKD`, `SGD`, `SEK`, `NOK`, `KRW`, `INR`, `BRL`, `MXN`, `ZAR`, `TRY`, `AED`, `NGN`.

### countries (ISO 3166)
`US`, `CA`, `MX`, `BR`, `DE`, `FR`, `GB`, `NL`, `BE`, `CH`, `IT`, `ES`, `CN`, `JP`, `IN`, `SG`, `HK`, `KR`, `AU`, `ZA`.

### isbp_discrepancy_templates
Reusable wording for the refusal notice, e.g. `INVOICE_AMOUNT_EXCEEDS_CREDIT`, `SHIPMENT_AFTER_LATEST_DATE`, `ON_BOARD_NOTATION_MISSING`, `INSURANCE_COVER_BELOW_110PCT`, `DRAFT_AMOUNT_DIFFERS`, `PRESENTATION_AFTER_EXPIRY`, `TRANSSHIPMENT_PROHIBITED`, `BENEFICIARY_NAME_MISMATCH`.

# 7. Response Examples

Conventions: amounts are integer minor units; dates `YYYY-MM-DD`; consistent snake_case. All bodies are JSON.

**Success — create_letter_of_credit (MT700 issuance record):**

```json
{
  "lc_number": "IM0001234",
  "status": "ISSUED",
  "sequence_of_total": "1/1",
  "form_of_credit": "IRREVOCABLE",
  "date_of_issue": "2026-03-02",
  "expiry": {"date": "2026-06-30", "place": "HAMBURG"},
  "currency_code": "USD",
  "amount_minor": 12500000,
  "available_with": "HAMBURG BANK AG",
  "available_by": "BY_NEGOTIATION",
  "drafts_at": "AT SIGHT",
  "partial_shipments": "NOT_ALLOWED",
  "transshipment": "NOT_ALLOWED",
  "loading_on_board_from": "CHICAGO",
  "for_transportation_to": "HAMBURG",
  "latest_date_of_shipment": "2026-06-10",
  "description_of_goods": "MACHINERY PARTS AS PER PROFORMA 8841",
  "documents_required": [
    {"document_kind": "COMMERCIAL_INVOICE", "issuing_party": "BENEFICIARY"},
    {"document_kind": "BILL_OF_LADING", "issuing_party": "CARRIER", "clauses": "FULL SET CLEAN ON BOARD"},
    {"document_kind": "PACKING_LIST", "issuing_party": "BENEFICIARY"},
    {"document_kind": "CERTIFICATE_OF_ORIGIN", "issuing_party": "CHAMBER_OF_COMMERCE"}
  ],
  "period_for_presentation": "15 DAYS",
  "confirmation_instructions": "WITHOUT",
  "applicant_customer_id": "cus_imp_1001",
  "beneficiary_customer_id": "cus_exp_2002",
  "advising_bank": "HAMBURG BANK AG",
  "issued_to_advising_at": "2026-03-02T10:14:00Z",
  "created_at": "2026-03-02T10:14:00Z"
}
```

**Success — examine_presentation (verdict + discrepancies):**

```json
{
  "presentation_id": "pres_000056",
  "lc_number": "IM0001234",
  "presented_at": "2026-06-15",
  "examine_start_banking_day": "2026-06-15",
  "examination_due_date": "2026-06-22",
  "examination_status": "DISCREPANT",
  "currency_code": "USD",
  "amount_requested_minor": 12480000,
  "verdict": "DISCREPANT",
  "discrepancies": [
    {"discrepancy_id": "disc_019", "category": "INSURANCE", "description": "INSURANCE DOCUMENT ABSENT (46A REQUIRED) AND NO EVIDENCE OF 110 PCT COVER"},
    {"discrepancy_id": "disc_020", "category": "TRANSPORT", "description": "PACKING LIST DESCRIPTION CONFLICTS WITH BILL OF LADING DESCRIPTION (art. 14(d))"}
  ]
}
```

**List envelope — list_letters_of_credit:**

```json
{
  "object": "list",
  "has_more": false,
  "data": [
    {"lc_number": "IM0001234", "status": "ISSUED", "expiry": {"date": "2026-06-30", "place": "HAMBURG"}, "amount_minor": 12500000, "currency_code": "USD", "next_deadline": {"kind": "EXPIRY", "due_date": "2026-06-30", "days_remaining": 28, "status": "OPEN"}}
  ]
}
```

**Error envelope (every failing tool):**

```json
{
  "error": {
    "type": "validation_error",
    "code": "late_presentation",
    "message": "Presentation received after the expiry date and period for presentation under UCP 600 art. 6(d) and 14(c).",
    "param": "presented_at",
    "subject_id": "pres_000057"
  }
}
```

Sources relied upon (public specifications, not linked): **SWIFT MT700 / MT707 Message Reference** (field numbering 20–78 used verbatim for entity fields); **UCP 600** (ICC Publication No. 600) — arts. 6 (expiry/latest shipment/place), 7, 8 (undertakings), 10 (amendments), 14 (examination), 16 (discrepant documents and refusal notice), 18 (commercial invoice), 19–28 (transport/insurance), 33 (banking-hours presentation); **ISBP 745** (ICC Publication No. 745) for cross-field document checks; **eUCP 2.0** for electronic presentation semantics; **ISP98** (ICC Publication No. 590) rule 3.08 for standby demand examination. Date arithmetic follows the banking-day calendars those instruments assume.