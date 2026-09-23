# 1. Direction

**PropertyCasualtyClaimsDesk** — a carrier-side property & casualty claim-adjustment desk for one insurer, reproducing the **Socotra Insurance Suite Claim API** object model (claim → subclaim → peril reserve → payable → ledger) and binding every state advance to **state fair-claim-settlement clock statutes**. It fills the catalogue's single largest untouched vertical: **there is no insurance environment of any kind**, and no existing environment owns a *reserving/settlement ledger* whose units of work are a claim file, its legal clock, and its recovery position.

# 2. Overview

The desk is the system of record for claims, not for policies. Policies, policyholders, exposures and perils arrive as a **read-only projection** from a policy-administration system (the Socotra `policyholder`/`policy`/`exposure`/`peril` objects); the desk owns `claim`, `subclaim`, `reserve`, `payable`, `ledger line item`, `claim notice`, `claim document`, `claim activity`, `regulatory inquiry` and `recovery`.

Flow: a first notice of loss creates a `Claim` against a `Policy` (`create_claim`) → the acknowledgment clock starts (`send_claim_notice`) → the proof of claim arrives (`record_claim_document`) and opens the **accept-or-deny** clock → a `SubClaim` is opened per covered exposure/peril with **loss** and **expense** reserves (`add_subclaim`, `set_reserve`) → investigation is documented (`record_activity`) and fraud indicators referred to SIU (`refer_to_siu`, which is also the statutory precondition for the California fraud extension) → the coverage determination is recorded (`record_coverage_determination`) and opens the **payment-tender** clock → payables are drawn against reserves (`create_payable`, `reverse_payable`) with the reserve/payable ledger reconciling through `get_subclaim_summary` → subrogation and salvage positions are opened and receipts booked (`create_recovery`, `record_recovery_receipt`) → the claim is closed (`close_claim`) or reopened (`reopen_claim`). `list_deadlines` and `check_compliance` derive the whole dated obligation inventory from those records.

Key structural difference from every existing environment: **money moves against two independent reserve ledgers** (loss and expense) whose balances constrain payments and whose change types (`reserve.opened|updated|closed|reopened`, `payable.created|reversed`) are the audit trail — and **state law, not the carrier, sets the clocks**.

# 3. Entities

Field conventions: `locator` = 32-digit hexadecimal unique object id stored as a string; `display_id` = human-readable 9-digit integer stored as a string; **all numbers are transmitted as strings** in source responses; timestamps are ISO-8601 in this environment (the source encodes them as epoch-millisecond strings).
— *Socotra, "Getting Started with the Socotra API" (`ccdocs.socotra.com/api/api-gettingstarted.html`, "Typical Fields").*

## 3.1 AdjustingProfile (direct, read-only)
Purpose: the single desk identity and the policy-window/holiday configuration every derived deadline is computed from. Never mutated by a tool.
— *Socotra `account/authenticate` host/tenant model and `security/test_users.json` (Getting Started).*

| field | type | constraints / default | description |
|---|---|---|---|
| desk_id | string | required | Desk identifier |
| carrier_name | string | required | Insurer name |
| naic_company_code | string | required, 5 digits | NAIC company code identifying the writing carrier |
| claim_office | string | required | Servicing office |
| licensed_jurisdictions | list[string] | 2-letter state codes | States the carrier writes claim-handling obligations in |
| default_jurisdiction | string | 2-letter state code | Fallback when a claim's `loss_state` is absent |
| business_day_holidays | list[string] | dates | Holiday calendar subtracted from business/working-day clocks |
| today | string (date) | default `2026-03-05` | Simulated current date; basis of every `days_remaining` |
| policy_windows | dict | see below | `status_letter_days` 30, `siu_referral_days` 5, `reopen_window_days` 90, `record_retention_years` 10, `fraud_extension_days` 80, `correspondence_response_days` 15 |
| authority_tiers | list[dict] | — | `{tier, limit_usd}` settlement-authority ladder used by `update_claim` |
| correspondence_signatory | string | required | Name printed on outbound notices |
| claim_file_documentation_required | boolean | default true | Forces at least one `ClaimActivity` per contact (§ 2695.3 file-documentation duty) |

## 3.2 Adjuster (direct)
Purpose: the licensed handler a claim is assigned to; carries the settlement authority that gates closure.
— *Socotra producers/work-assignment pattern; authority tiers are carrier configuration.*

| field | type | constraints / default | description |
|---|---|---|---|
| adjuster_id | string | required | Desk identifier (`ADJ-0007`) |
| name | string | required | Adjuster name |
| license_states | list[string] | ≥1 state code | States the adjuster is licensed/admitted in |
| claims_tier | string | `T1`…`T5` | Authority tier; maps to `AdjustingProfile.authority_tiers` |
| authority_limit_usd | number | derived from tier | Maximum settlement the adjuster may conclude |
| supervisor_id | string | nullable | Supervising adjuster for over-authority referrals |
| region | string | nullable | Territory |
| open_claim_count | integer | derived | Live claims assigned |
| status | string | `active`\|`on_leave`\|`inactive` | Assignment eligibility |

## 3.3 Policy (indirect, read-only projection)
Purpose: the read-only policy-administration record that establishes coverage, exposures and perils a claim is opened against. Discovered via `search_policies`, read via `get_policy`; never written.
— *Socotra `policy` object: `locator`, `displayId`, `productName`, `policyholderLocator`, `fieldValues`, `exposures[{exposureName, fieldValues, perils[{name}]}]`, `invoices` (Getting Started).*

| field | type | constraints / default | description |
|---|---|---|---|
| policy_locator | string | required | Policy object locator (32-digit hex string) |
| display_id | string | required | Policy number |
| policyholder_locator | string | required | Owning policyholder locator |
| policyholder_name | string | required | `fieldValues.first_name` + `last_name` |
| product_name | string | required | Socotra product name, e.g. `simple_auto`, `ho3_homeowners` |
| line_of_business_code | string | from `lines_of_business` | NAIC annual-statement line of business |
| status | string | `in_force`\|`lapsed`\|`cancelled`\|`expired`\|`pending` | Only `in_force` (or `lapsed` with a loss inside the term where the policy provides) supports an accepted coverage determination |
| effective_date | string (date) | required | Policy term start |
| expiration_date | string (date) | > effective_date | Policy term end |
| cancellation_date | string (date) | nullable | Effective cancellation date |
| coverage_territory_state | string | 2-letter code | Governing jurisdiction of the policy |
| annual_premium_usd | number | string-encoded | Written premium |
| invoice_balance_usd | number | string-encoded | Outstanding premium on the policy's invoices |
| coverages | list[dict] | — | `{coverage_locator, coverage_name, limit_usd, deductible_usd, sublimit_usd, aggregate_limit_usd}` |
| exposures | list[dict] | ≥1 | `{exposure_locator, exposure_name, field_values, perils[]}` |
| perils[].peril_locator | string | required | Peril object locator, referenced by `add_subclaim` |
| perils[].peril_name | string | required | e.g. `bodily_injury`, `third_party_liability`, `collision` |
| perils[].covered | boolean | default true | Whether the peril is afforded for the term |
| prior_claims_count | integer | ≥0 | Loss history used in fraud assessment |
| prior_losses_usd | number | ≥0 | Unrecovered prior losses |

## 3.4 Claim (direct — aggregate root)
Purpose: the claim file. Owns the FNOL, the acknowledgment, the proof-of-claim and coverage clocks, the SIU position, the settlement and the recovery position.
— *Socotra `ClaimResponse` / `ClaimCreateRequest` (`ccdocs.socotra.com/api/claims.html`).*

| field | type | constraints / default | description |
|---|---|---|---|
| locator | string | system-generated | 32-digit hex claim locator |
| display_id | string | system-generated, 9 digits | Claim number |
| policy_locator | string | required | Claimed policy |
| policyholder_locator | string | derived from the policy | Insured |
| product_name | string | derived | Socotra product the claim was opened under |
| line_of_business_code | string | from `lines_of_business` | Governing NAIC LOB |
| loss_cause_code | string | from `loss_cause_codes` | Cause of loss |
| incident_timestamp | timestamp | required, ≤ `notification_timestamp` | Date/time of the loss occurrence |
| notification_timestamp | timestamp | required | FNOL receipt (source field `notificationTimestamp`) |
| loss_state | string | 2-letter code | Jurisdiction whose claim rules apply |
| loss_location | string | required | Loss address/description |
| current_status | string | `pending`\|`open`\|`closed`, default `pending` | Source enum |
| assigned_adjuster_id | string | nullable | Handler |
| field_values | map[string,list[string]] | — | User-defined claim attributes in the Socotra `fieldValues` shape |
| field_groups_by_locator | map[string,map[string,list[string]]] | read | Field groups |
| media_by_locator | map[string,Media] | read | Attached media metadata |
| sub_claims | list[SubClaim] | read | Source `subClaims[]` |
| created_timestamp / updated_timestamp | timestamp | read | Source `createdTimestamp`/`updatedTimestamp` |
| acknowledgment | dict | derived | `{due_date, basis_days, sent_at, notice_id, method, timely, forms_provided}` |
| proof_of_claim | dict | derived | `{received_at, decision_due_date, extended_due_date, items_received[]}` |
| coverage_decision | dict | derived | `{outcome accepted\|denied\|partially_accepted, decided_at, decision_due_date, extended_due_date, extension_basis, denial_reasons[], citations[], amount_accepted_usd, amount_denied_usd}` |
| status_letters | list[dict] | derived | `{notice_id, sent_at, next_due_date, kind}` — 30-day cadence |
| settlement | dict | derived | `{agreed_amount_usd, agreed_at, release_required, release_received_at, payment_due_date, tendered_at}` |
| siu | dict | derived | `{referred, referred_at, indicators[], referral_reference, referral_due_date}` |
| recovery | dict | derived | `{recovery_ids[], total_recovered_usd, net_incurred_usd}` |
| regulatory_inquiries | list[dict] | read | Inquiry ids on this claim |
| closed_at / reopened_at / closure_reason / reopen_reason | mixed | — | Closure and reopen state |

## 3.5 SubClaim (indirect)
Purpose: one covered exposure/peril unit of loss, carrying the two reserves and their ledgers.
— *Socotra `SubClaimResponse`: `locator`, `claimLocator`, `exposureLocator`, `perilLocator`, `currentStatus` (`open|closed`), `expenseReserve`, `lossReserve`, `reserveCurrency`, `expenseLedger[]`, `lossLedger[]`.*

| field | type | constraints / default | description |
|---|---|---|---|
| locator | string | system-generated | Subclaim locator |
| claim_locator | string | required | Parent claim |
| exposure_locator | string | required, from the policy | Covered exposure |
| peril_locator | string | required, from that exposure | Covered peril |
| peril_name | string | derived | Peril name |
| covered_at_loss | boolean | derived | Policy in force at `incident_timestamp` and peril covered |
| current_status | string | `open`\|`closed`, default `open` | Source enum |
| reserve_currency | string | default `USD` | Reserve currency |
| loss_reserve | Reserve | — | Loss reserve object |
| expense_reserve | Reserve | — | Expense reserve object |
| loss_ledger | list[LedgerLineItem] | read | Loss ledger |
| expense_ledger | list[LedgerLineItem] | read | Expense ledger |
| paid_loss_usd / paid_expense_usd | number | derived | Sum of unreversed payables |
| created_timestamp / updated_timestamp | timestamp | read | — |
| close_reason | string | from `closure_reason_codes` | Set on close |

## 3.6 Reserve (indirect)
Purpose: the loss or expense reserving balance for one subclaim; its change history is the reserving audit trail.
— *Socotra `ReserveResponse` (`createdTimestamp`, `updatedTimestamp`, `currentAmount`) and `ReserveVersionResponse` (`timestamp`, `amount`), plus the `changeType` enum.*

| field | type | constraints / default | description |
|---|---|---|---|
| reserve_type | string | `loss`\|`expense` | Ledger the reserve belongs to |
| current_amount | number | ≥0, ≥ outstanding payables of that type | Current indicated reserve |
| currency | string | default `USD` | — |
| status | string | `opened`\|`updated`\|`closed`\|`reopened` | Current reserve state |
| last_change_type | string | `reserve.opened`\|`reserve.updated`\|`reserve.closed`\|`reserve.reopened` | Source `changeType` enum |
| created_timestamp / updated_timestamp | timestamp | read | — |
| history | list[dict] | read | `{timestamp, amount, change_type, reason}` — the reserve version chain |

## 3.7 Payable (indirect)
Purpose: one payment drawn against a reserve; reversals are the only sanctioned correction.
— *Socotra `SubClaimPayableResponse`: `locator`, `createdTimestamp`, `amount`, `claimLocator`, `subClaimLocator`, `reserveType` (`loss|expense`), `reserveCurrency`, `comment`, `recipient`, `reversalLocator`, `reversedLocator`.*

| field | type | constraints / default | description |
|---|---|---|---|
| locator | string | system-generated | Payable locator |
| sub_claim_locator / claim_locator | string | required | Ledger owner |
| reserve_type | string | `loss`\|`expense` | Which reserve is debited |
| amount | number | >0, ≤ available reserve balance | Payment amount |
| reserve_currency | string | default `USD` | — |
| recipient | string | required | Payee |
| payment_method | string | from `payment_method_codes` | Settlement rail |
| comment | string | nullable | Source `comment` |
| issue_date | string (date) | default today | Issue date |
| created_timestamp | timestamp | system | Source `createdTimestamp` |
| status | string | `created`\|`cleared`\|`reversed` | Ledger state |
| reversal_locator | string | nullable | Reversal payable created from this one |
| reversed_locator | string | nullable | Original payable this one reverses |

## 3.8 LedgerLineItem (internal)
Purpose: the append-only money trail for each reserve; copied verbatim from the source contract.
— *Socotra `LedgerLineItem`: `changeTimestamp`, `amountChange`, `reserveBalance`, `changeType`, `newAmount`, `oldAmount`, `payableLocator`.*

## 3.9 ClaimNotice (direct)
Purpose: the outbound statutory correspondence ledger. Each notice type carries the statute that compelled it and, where the statute sets one, the response it satisfies.
— *Notice obligations from 10 CCR §§ 2695.5(b), 2695.7(b)–(h); 11 NYCRR §§ 216.4–216.6; Vt. Reg. I-1979-02 §§ 5–6; Tex. Ins. Code § 542.055.*

| field | type | constraints / default | description |
|---|---|---|---|
| notice_id | string | system-generated | Notice identifier (`NTC-000412`) |
| claim_locator / sub_claim_locator | string | claim required | Subject |
| notice_type | string | from `notice_type_codes` | `acknowledgment`, `status_update`, `request_for_information`, `denial_letter`, `statute_of_limitations_notice`, `settlement_offer`, `tender_of_payment`, `fraud_referral_notice`, `subrogation_demand`, `regulatory_response` |
| recipient | string | required | Party addressed |
| method | string | `mail`\|`email`\|`portal`\|`phone_documented` | Delivery channel (a phone acknowledgment must be documented in the file — Vt. Reg. § 5A) |
| sent_at | timestamp | required | Send date; drives timeliness |
| body | string | required | Rendered letter text |
| statutory_basis | string | derived from notice type | Citation, e.g. `10 CCR § 2695.5(b)` |
| citations | list[string] | required for `denial_letter` | Policy provision/condition/exclusion cited and explained (§ 2695.7(b); Vt. § 6A) |
| satisfied_clock | string | derived | Deadline kind the notice satisfies |
| timely | boolean | derived | Whether it met the clock |

## 3.10 ClaimDocument (direct)
Purpose: inbound and outbound documents; only some of them start clocks.
— *Socotra media/document attachments; statutory triggers from 10 CCR § 2695.7(b) and (h).*

| field | type | description |
|---|---|---|
| document_id | string | Document identifier |
| claim_locator | string | Subject claim |
| document_type | string | from `document_type_codes`, e.g. `proof_of_claim`, `executed_release`, `police_report`, `recorded_statement`, `repair_estimate`, `medical_records`, `sworn_proof_of_loss`, `settlement_agreement`, `euo_transcript`, `photographs`, `title_report` |
| direction | string | `inbound`\|`outbound` |
| party | string | Source or recipient |
| document_date / received_at | string (date) / timestamp | Instrument date and desk receipt |
| description | string | Free text |
| file_reference | string | Storage pointer/checksum |
| triggers_clock | string | Deadline kind this document starts, or null |
| verified | boolean | Whether the instrument was reviewed and credited |

## 3.11 ClaimActivity (indirect)
Purpose: the adjuster's documented activity log; satisfies the claim-file documentation duty and is a compliance sweep input.
— *Documentation duty from 10 CCR § 2695.3 (every claim contact documented in the claim file); Socotra work-management notes.*

| field | type | description |
|---|---|---|
| activity_id | string | Activity identifier |
| claim_locator / sub_claim_locator | string | Subject |
| activity_type | string | from `activity_type_codes` |
| note_date | string (date) | Date of the activity |
| description | string | Narrative |
| author_id | string | Adjuster id |
| result | string | nullable outcome |
| citations | list[string] | Optional authority for the action |

## 3.12 RegulatoryInquiry (direct)
Purpose: an inbound complaint or market-conduct inquiry from a regulator, with its own response clock.
— *Vt. Reg. I-1979-02 § 5C (15 business days to respond to a Department of Financial Regulation inquiry); NAIC market-conduct examination process.*

| field | type | description |
|---|---|---|
| inquiry_id | string | Inquiry identifier (`INQ-000021`) |
| claim_locator | string | Claim complained of |
| inquiry_type | string | from `regulatory_inquiry_types` |
| regulator | string | e.g. `California Department of Insurance` |
| jurisdiction | string | 2-letter code |
| complainant | string | Party |
| received_at | string (date) | Receipt (basis of the response clock) |
| response_due_date | string (date) | `received_at` + jurisdiction `inquiry_response_days` |
| status | string | `open`\|`answered`\|`closed` |
| response_sent_at | string (date) | nullable |
| response_body | string | nullable |
| resolution | string | nullable regulator disposition |

## 3.13 Recovery (direct)
Purpose: subrogation, salvage and third-party recovery positions, with the tort limitation date as the binding clock.
— *Carrier recovery practice; the limitation period is the underlying tort statute (e.g. Cal. Civ. Proc. Code § 335.1, two years).*

| field | type | description |
|---|---|---|
| recovery_id | string | `REC-000063` |
| claim_locator / sub_claim_locator | string | Subject |
| recovery_type | string | `subrogation`\|`salvage`\|`third_party_liability`\|`deductible_recovery` |
| responsible_party | string | Tortfeasor / responsible party |
| amount_sought_usd | number | Demand amount |
| amount_recovered_usd | number | Recovered to date (≤ accepted loss) |
| demand_sent_at | string (date) | nullable |
| sol_date | string (date) | Limitation date (loss date + statute of limitations years) |
| status | string | `identified`\|`demand_sent`\|`negotiation`\|`recovered`\|`closed_unrecovered`\|`waived` |
| received_at | string (date) | Date of last receipt |

## 3.14 Deadline (internal, derived)
Purpose: the never-stored dated obligation inventory.
— *Clocks from the jurisdiction rules in § 6.*

| field | type | description |
|---|---|---|
| deadline_id | string | `DL-0001` |
| kind | string | `acknowledgment`\|`coverage_decision`\|`status_letter`\|`payment_tender`\|`regulatory_inquiry_response`\|`siu_referral`\|`subrogation_sol`\|`reopen_window`\|`record_retention` |
| subject_type / subject_id | string | `claim`\|`sub_claim`\|`payable`\|`inquiry` / identifier |
| basis_date | string (date) | Clock start |
| due_date | string (date) | Computed due date |
| days_remaining | integer | `due_date` − `today`; negative = overdue |
| status | string | `upcoming`\|`due_soon`\|`met`\|`missed`\|`at_risk` |
| statutory_basis | string | e.g. `10 CCR § 2695.7(b)` |
| exposure_usd | number | Interest/penalty exposure where a rate applies (e.g. 18 % p.a. under Tex. Ins. Code § 542.060) |

# 4. Tools

> Naming note: `locator` values are Socotra-style strings; numbers come back as strings. Every mutating tool refuses atomically (nothing written on refusal) and returns the refreshed object.

| # | tool | use case |
|---|---|---|
| 1 | **get_desk_profile** | configuration + holiday calendar + simulated today |
| 2 | **get_reference_data** | discover every code value before writing |
| 3 | **search_policies** | FNOL: find the policy |
| 4 | **get_policy** | FNOL: read coverages, exposures, perils, term |
| 5 | **list_adjusters** | discover an assignable, authority-bearing handler |
| 6 | **list_claims** | work queue / overdue inventory |
| 7 | **get_claim** | read one full claim file incl. ledgers |
| 8 | **create_claim** | open FNOL; derives acknowledgment clock |
| 9 | **update_claim** | assign adjuster, open claim, correct metadata |
| 10 | **send_claim_notice** | acknowledgment, status letters, RFI, denial letter |
| 11 | **record_claim_document** | record proof of claim / executed release (clock triggers) |
| 12 | **record_coverage_determination** | accept/deny/partial; opens payment clock |
| 13 | **add_subclaim** | open a covered exposure/peril unit with initial reserves |
| 14 | **update_subclaim** | edit attributes, close/reopen the unit |
| 15 | **set_reserve** | open/adjust/reopen a loss or expense reserve |
| 16 | **close_reserve** | close a reserve |
| 17 | **create_payable** | pay against a reserve |
| 18 | **reverse_payable** | correct an erroneous payment (recovery path) |
| 19 | **get_subclaim_summary** | reserve-vs-payable reconciliation |
| 20 | **record_activity** | document investigation |
| 21 | **refer_to_siu** | fraud referral (enables the fraud extension) |
| 22 | **create_recovery** | open subrogation/salvage position + limitation clock |
| 23 | **record_recovery_receipt** | book a recovery against the loss |
| 24 | **close_claim** | close, with gates |
| 25 | **reopen_claim** | reopen within the window |
| 26 | **list_regulatory_inquiries** | regulator complaint queue |
| 27 | **respond_to_regulatory_inquiry** | answer within the inquiry clock |
| 28 | **list_deadlines** | derived dated obligation inventory |
| 29 | **check_compliance** | whole-desk rule sweep |

### 1. get_desk_profile
*Params:* none. *Behaviour:* no preconditions, no mutation. *Returns:* the single profile incl. `policy_windows` and `today`; the fiscal/holiday calendar used for every business-day computation. *Errors:* none.

### 2. get_reference_data
*Params:* `table` (string, default null → all tables), `query` (string substring over code/description, default null), `limit` (integer, default 50). *Behaviour:* returns the shipped code tables. *Returns:* `{tables:{...}}`. *Errors:* `UNKNOWN_TABLE`.

### 3. search_policies
*Params:* `policy_number` (string, default null), `policyholder_name` (string, default null), `loss_state` (string, default null), `line_of_business_code` (string, default null), `limit` (integer, default 25). *Behaviour:* read-only; at least one filter required. *Returns:* `{policies:[{policy_locator, display_id, policyholder_name, product_name, line_of_business_code, status, effective_date, expiration_date, coverage_territory_state, prior_claims_count}]}`. *Errors:* `SEARCH_FILTER_REQUIRED`.
*Source:* Socotra policy discovery by locator/displayId (Getting Started).

### 4. get_policy
*Params:* `policy_locator` (string, required). *Behaviour:* read-only. *Returns:* the full policy projection with `coverages[]` and `exposures[].perils[]` — the values `add_subclaim` requires. *Errors:* `POLICY_NOT_FOUND`.
*Source:* Socotra `GET /policy/{policyLocator}` (Getting Started, "Print Policy Information").

### 5. list_adjusters
*Params:* `jurisdiction` (string, default null), `claims_tier` (string, default null), `status` (string, default null), `limit` (integer, default 25). *Behaviour:* read-only. *Returns:* `{adjusters:[{adjuster_id, name, license_states, claims_tier, authority_limit_usd, supervisor_id, open_claim_count, status}]}`.

### 6. list_claims
*Params:* `status` (string, default null), `assigned_adjuster_id` (string, default null), `loss_state` (string, default null), `policy_locator` (string, default null), `notification_from` / `notification_to` (dates, default null), `overdue_only` (boolean, default false), `limit` (integer, default 25), `paging_token` (string, default null). *Behaviour:* read-only page. *Returns:* `ClaimPageResponse` — `{claims:[ClaimResponse…], pagingToken}`; **ledgers are omitted** on list responses (source note: "For brevity, ledgers are not included in the response body for List Claims requests"). *Errors:* none.
*Source:* Socotra `GET /claims` (`createdAfterTimestamp`, `createdBeforeTimestamp`, `pageSize`, `pagingToken`) and `GET /policy/{policyLocator}/claims`.

### 7. get_claim
*Params:* `claim_locator` (string, required). *Behaviour:* read-only. *Returns:* the complete claim file incl. `subClaims[]` with both reserves and both ledgers, acknowledgment/proof-of-claim/decision/settlement/SIU blocks and derived clocks. *Errors:* `CLAIM_NOT_FOUND`.
*Source:* Socotra `GET /claim/{claimLocator}`.

### 8. create_claim
*Params:* `policy_locator` (required), `incident_timestamp` (timestamp, required), `notification_timestamp` (timestamp, required), `loss_cause_code` (required), `loss_state` (required), `loss_location` (required), `line_of_business_code` (default null → from policy), `field_values` (map, default {}), `claimant` (dict: `{name, role insured|claimant|third_party|provider|mortgagee, contact}`), `initial_status` (default `pending`).
*Behaviour:* generates `locator` and 9-digit `display_id`, copies `policy_locator`, `policyholder_locator` and `product_name` from the policy, resolves the jurisdiction rules from `loss_state`, and derives `acknowledgment.due_date` = `notification_timestamp` + jurisdiction `ack_days` on the jurisdiction's calendar basis, plus a `siu_referral` deadline from `policy_windows.siu_referral_days`.
*Refuses:* `POLICY_NOT_FOUND`; `NOTIFICATION_BEFORE_INCIDENT`; `UNKNOWN_LOSS_CAUSE_CODE`; `UNSUPPORTED_JURISDICTION` (state not in `licensed_jurisdictions`); `UNKNOWN_LINE_OF_BUSINESS`; `DUPLICATE_CLAIM` (an open/pending claim already exists on the same policy and incident date).
*Returns:* `ClaimResponse`. *Source:* Socotra `POST /claim` (`ClaimCreateRequest` → `ClaimResponse`).

### 9. update_claim
*Params:* `claim_locator` (required), `assigned_adjuster_id` (default null), `field_values` (default null), `status` (default null; only `open` or `closed` per the source `ClaimUpdateRequest`), `incident_timestamp`, `notification_timestamp`, `loss_cause_code`, `loss_location`, `close_reason` (default null).
*Behaviour:* advancing `pending → open` requires an acknowledgment notice, at least one `ClaimActivity`, and an assigned adjuster; assigning an adjuster refuses an adjuster not licensed in the claim's `loss_state` or without sufficient authority for the current accepted amount; re-deriving `notification_timestamp` recomputes the acknowledgment clock and reports the resulting `timely` flag.
*Refuses:* `CLAIM_NOT_FOUND`; `INVALID_STATUS_TRANSITION`; `ADJUSTER_NOT_LICENSED_IN_JURISDICTION`; `ADJUSTER_AUTHORITY_EXCEEDED`; `ACKNOWLEDGMENT_NOT_SENT`; `NO_ACTIVITY_DOCUMENTED`. *Returns:* `ClaimResponse`. *Source:* Socotra `POST /claim/{claimLocator}/update`.

### 10. send_claim_notice
*Params:* `claim_locator` (required), `notice_type` (required, from `notice_type_codes`), `recipient` (required), `method` (default `mail`), `sent_at` (default today), `body` (required), `sub_claim_locator` (default null), `citations` (list, **required when `notice_type=denial_letter`**), `amount_usd` (default null; used by `settlement_offer`/`tender_of_payment`).
*Behaviour:* writes a `ClaimNotice`, sets `satisfied_clock`/`timely`, and advances the matching state — `acknowledgment` stamps `acknowledgment.sent_at`; `status_update` appends to `status_letters` and rolls `next_due_date` forward 30 calendar days; `request_for_information` records the RFI and its 15-day correspondence window; `denial_letter` requires the citing policy provision/condition/exclusion and an explanation of its application; `fraud_referral_notice` is recorded only once a SIU referral exists.
*Refuses:* `CLAIM_NOT_FOUND`; `UNKNOWN_NOTICE_TYPE`; `DENIAL_CITATION_REQUIRED`; `ACKNOWLEDGMENT_ALREADY_SENT`; `SIU_REFERRAL_REQUIRED_FOR_FRAUD_NOTICE`; `CLAIM_CLOSED`.
*Returns:* the notice with `statutory_basis`, `timely`, `days_late`, and the refreshed corresponding clock. *Source:* notice obligations per § 6; Socotra correspondence/work-management pattern.

### 11. record_claim_document
*Params:* `claim_locator` (required), `document_type` (required), `direction` (required), `party` (required), `document_date` (required), `received_at` (default = `document_date`), `description` (default null), `file_reference` (default null), `verified` (default true).
*Behaviour:* on `document_type=proof_of_claim` (or `sworn_proof_of_loss`) it stamps `proof_of_claim.received_at` and computes `decision_due_date` = receipt + jurisdiction `decision_days` (business/calendar basis and start event per § 6) and `extended_due_date` where a fraud extension is available; on `executed_release` it stamps `settlement.release_received_at` and, when `settlement.release_required`, starts the payment clock; other types write the document with `triggers_clock=null`.
*Refuses:* `CLAIM_NOT_FOUND`; `UNKNOWN_DOCUMENT_TYPE`; `PROOF_OF_CLAIM_BEFORE_NOTIFICATION`; `DUPLICATE_PROOF_OF_CLAIM` (a decision already recorded). *Returns:* the document with `triggers_clock` and the refreshed claim clocks.

### 12. record_coverage_determination
*Params:* `claim_locator` (required), `outcome` (`accepted`\|`denied`\|`partially_accepted`, required), `decided_at` (default today), `denial_reasons` (list of codes, required when `denied`/`partially_accepted`), `citations` (list, required when `denied`/`partially_accepted`), `amount_accepted_usd` (default null), `amount_denied_usd` (default null), `sub_claim_locators` (list, default null), `use_fraud_extension` (boolean, default false).
*Behaviour:* requires a recorded proof of claim; records the outcome, timeliness against `decision_due_date`, the written factual/legal basis, and opens the payment clock (`settlement.payment_due_date` = `decided_at` + jurisdiction `payment_days`, or deferred to release receipt where a release is required). `use_fraud_extension=true` is honoured **only** when the state's rules carry a fraud extension (CA: 40 → 80 calendar days, or suspension) **and** a SIU referral exists. A full denial additionally sets `coverage_decision.amount_denied_usd` to the reserve exposure, closes every open subclaim and blocks new payables; a partial acceptance must document the accepted and denied amounts separately.
*Refuses:* `CLAIM_NOT_FOUND`; `PROOF_OF_CLAIM_REQUIRED`; `DECISION_ALREADY_RECORDED`; `DENIAL_REASONS_REQUIRED`; `DENIAL_CITATION_REQUIRED`; `FRAUD_EXTENSION_NOT_AVAILABLE_IN_JURISDICTION`; `SIU_REFERRAL_REQUIRED_FOR_EXTENSION`; `PARTIAL_AMOUNTS_REQUIRED`.
*Returns:* `{claim_locator, outcome, decided_at, decision_due_date, extended_due_date, timely, days_late, denials:[{reason_code, citations}], amounts:{accepted_usd, denied_usd}, payment:{due_date, basis}, next:{kind, due_date}}`. *Source:* 10 CCR §§ 2695.7(b), (k); Vt. Reg. § 6A.

### 13. add_subclaim
*Params:* `claim_locator` (required), `exposure_locator` (required), `peril_locator` (required), `loss_reserve_amount` (number, default 0), `expense_reserve_amount` (number, default 0), `field_values` (default {}).
*Behaviour:* verifies the exposure belongs to the claim's policy and the peril belongs to that exposure and is `covered`, and derives `covered_at_loss` from the policy term against `incident_timestamp`; creates the subclaim with both reserve objects (`reserve.opened` ledger entries) and `current_status=open`.
*Refuses:* `CLAIM_NOT_FOUND`; `EXPOSURE_NOT_ON_POLICY`; `PERIL_NOT_ON_EXPOSURE`; `PERIL_NOT_COVERED`; `DUPLICATE_SUBCLAIM_FOR_PERIL`; `CLAIM_CLOSED`. *Returns:* `SubClaimResponse`. *Source:* Socotra `SubClaimCreateRequest` (`perilLocator`, `fieldGroups`, `fieldValues`, `expenseReserve`, `lossReserve`) inside `POST /claim/{claimLocator}/update` (`addSubClaims`).

### 14. update_subclaim
*Params:* `sub_claim_locator` (required), `field_values` (default null), `status` (`open`\|`closed`, default null), `close_reason` (default null).
*Behaviour:* closing requires that both reserves are zero/closed and no unreversed payable is outstanding; reopening a closed subclaim reopens the reserve that carried the loss (`reserve.reopened`) and stamps a `status_letter` clock if the claim is still open.
*Refuses:* `SUBCLAIM_NOT_FOUND`; `RESERVE_BALANCE_NOT_ZERO`; `OUTSTANDING_PAYABLE`; `CLAIM_CLOSED_WITHOUT_REOPEN`. *Returns:* `SubClaimResponse`. *Source:* Socotra `SubClaimUpdateRequest`.

### 15. set_reserve
*Params:* `sub_claim_locator` (required), `reserve_type` (`loss`\|`expense`, required), `amount` (number, required, ≥0), `effective_date` (default today), `reason` (string, default null), `change_reason_code` (string, default null, from `activity_type_codes`).
*Behaviour:* opens a reserve that has never been set (`reserve.opened`), adjusts one already open (`reserve.updated`), or reopens a closed one (`reserve.reopened`, requires `reason`). Refuses to set a reserve below the sum of the subclaim's unreversed payables of that type and refuses a negative amount. Writes a `LedgerLineItem` with `changeType`, `amountChange`, `oldAmount`, `newAmount`, `reserveBalance`.
*Refuses:* `SUBCLAIM_NOT_FOUND`; `INVALID_RESERVE_TYPE`; `RESERVE_BELOW_PAYABLES`; `NEGATIVE_RESERVE`; `RESERVE_ALREADY_CLOSED` (unless reopening with a reason); `CLAIM_DENIED`; `CLAIM_CLOSED`. *Returns:* `{sub_claim_locator, reserve_type, status, current_amount, last_change_type, ledger_entry:{change_timestamp, change_type, amount_change, old_amount, new_amount, reserve_balance}}`. *Source:* Socotra `ReserveSetRequest` (`{amount}`) and the `reserve.*` / `payable.*` `changeType` enum.

### 16. close_reserve
*Params:* `sub_claim_locator` (required), `reserve_type` (required), `closed_at` (default today), `reason` (required when the reserve is not zero).
*Behaviour:* closes an open reserve and writes `reserve.closed` with the balancing `amountChange`; requires no unreversed payable outstanding against that reserve; closing a non-zero reserve requires a reason and records the redundant amount.
*Refuses:* `RESERVE_NOT_FOUND`; `RESERVE_ALREADY_CLOSED`; `OUTSTANDING_PAYABLE`; `CLOSE_REASON_REQUIRED`. *Returns:* the reserve with its closing ledger entry. *Source:* Socotra `reserve.closed` change type.

### 17. create_payable
*Params:* `sub_claim_locator` (required), `reserve_type` (required), `amount` (number, required, >0), `recipient` (required), `payment_method` (required), `comment` (default null), `issue_date` (default today).
*Behaviour:* requires an accepted or partially accepted coverage determination on the claim; caps the amount at `reserve.current_amount` minus the subclaim's unreversed payables of that type; writes a `payable.created` ledger entry and increments the paid total; where a release was required and not yet received it refuses.
*Refuses:* `SUBCLAIM_NOT_FOUND`; `COVERAGE_NOT_ACCEPTED`; `PAYABLE_EXCEEDS_RESERVE_BALANCE`; `RELEASE_NOT_RECEIVED`; `UNKNOWN_PAYMENT_METHOD`; `CLAIM_CLOSED`. *Returns:* `SubClaimPayableResponse` + the ledger entry. *Source:* Socotra `POST /claims/payables` (`SubClaimPayableCreateRequest`: `amount`, `reserveType`, `subClaimLocator`, `comment`, `recipient`).

### 18. reverse_payable
*Params:* `payable_locator` (required), `reason_code` (required, from `payment_reversal_reasons`), `comment` (default null), `reversed_at` (default today).
*Behaviour:* creates a linked reversal payable (`reserveType`, opposite amount), sets `original.reversed_locator` and `reversal.reversal_locator`, restores the reserve balance and writes a `payable.reversed` ledger entry. Partial reversal is refused; a second reversal of the same payable is refused.
*Refuses:* `PAYABLE_NOT_FOUND`; `PAYABLE_ALREADY_REVERSED`; `PAYABLE_IS_A_REVERSAL`; `UNKNOWN_REVERSAL_REASON`. *Returns:* the reversal payable with both locators. *Source:* Socotra `POST /claims/payables/reversals` (`SubClaimPayableReverseRequest`), `SubClaimPayableResponse.reversalLocator`/`reversedLocator`.

### 19. get_subclaim_summary
*Params:* `sub_claim_locator` (required). *Behaviour:* returns the Socotra `SubClaimSummary` shape and adds the reconciliation the desk needs (reserve − paid = outstanding). *Returns:* `{expense_reserve_amount, expense_payable_amount, loss_reserve_amount, loss_payable_amount, reserve_currency, outstanding_loss_reserve, outstanding_expense_reserve, net_incurred_usd}`. *Errors:* `SUBCLAIM_NOT_FOUND`.
*Source:* Socotra `GET /subClaim/{subClaimLocator}/summary`.

### 20. record_activity
*Params:* `claim_locator` (required), `activity_type` (required), `note_date` (required), `description` (required), `sub_claim_locator` (default null), `author_id` (default null), `result` (default null), `citations` (default []).
*Behaviour:* appends the documented contact; contact records for telephone conversations and interviews are what make a denial defensible (a denial may not rest on an undocumented conversation). *Refuses:* `CLAIM_NOT_FOUND`; `UNKNOWN_ACTIVITY_TYPE`; `DESCRIPTION_REQUIRED`.
*Source:* 10 CCR § 2695.3 and § 2695.7(e) (no denial on an undocumented telephone conversation or interview).

### 21. refer_to_siu
*Params:* `claim_locator` (required), `indicators` (list of `siu_indicator_codes`, ≥1 required), `referred_at` (default today), `narrative` (required), `referred_to` (string, default `state_fraud_bureau`), `also_notify_nicb` (boolean, default true).
*Behaviour:* records the referral, sets `siu.referred`, `siu.referred_at`, the indicator set and a `referral_reference`; makes the claim eligible for the jurisdiction's fraud extension of the decision clock. Records timeliness against the `siu_referral` deadline.
*Refuses:* `CLAIM_NOT_FOUND`; `INDICATOR_REQUIRED`; `NARRATIVE_REQUIRED`; `SIU_ALREADY_REFERRED`. *Returns:* `{claim_locator, referred, referred_at, indicators, referral_reference, referral_due_date, timely, fraud_extension_available, extended_decision_due_date}`.
*Source:* 10 CCR § 2695.7(k) (extension to 80 days or suspension is conditioned on compliance with Cal. Ins. Code § 1872.4) and § 2695.7(k)(1)–(2); NICB fraud-indicator sets.

### 22. create_recovery
*Params:* `claim_locator` (required), `sub_claim_locator` (default null), `recovery_type` (required), `responsible_party` (required), `amount_sought_usd` (required), `demand_sent_at` (default null), `sol_date` (default = `incident_timestamp` + jurisdiction `sol_years`).
*Behaviour:* opens the recovery position and its `subrogation_sol` deadline; a demand cannot be sent before the coverage determination is accepted; a recovery cannot be opened on a denied claim.
*Refuses:* `CLAIM_NOT_FOUND`; `COVERAGE_NOT_ACCEPTED`; `CLAIM_DENIED`; `UNKNOWN_RECOVERY_TYPE`; `RECOVERY_DUPLICATE_RESPONSIBLE_PARTY`. *Returns:* the recovery record with `sol_date`, `days_remaining`. *Source:* carrier recovery practice; limitation period from the underlying tort statute (e.g. Cal. Civ. Proc. Code § 335.1).

### 23. record_recovery_receipt
*Params:* `recovery_id` (required), `amount_recovered_usd` (required, >0), `received_at` (required), `method` (default `ach`), `comment` (default null).
*Behaviour:* books the receipt, increments `amount_recovered_usd` and the claim's `recovery.total_recovered_usd`, recomputes `net_incurred_usd` = paid loss − recovered, and moves the status to `recovered` when the demand is satisfied. Refuses a cumulative recovery above the accepted loss for the subclaim.
*Refuses:* `RECOVERY_NOT_FOUND`; `RECOVERY_EXCEEDS_ACCEPTED_LOSS`; `RECOVERY_ALREADY_CLOSED`; `DEMAND_NOT_SENT`. *Returns:* the recovery with the recomputed claim totals.

### 24. close_claim
*Params:* `claim_locator` (required), `closure_reason` (required, from `closure_reason_codes`), `closed_at` (default today), `paid_amount_usd` (default null), `narrative` (default null).
*Behaviour:* closes only when **all** of: a coverage determination exists; every subclaim is closed with zero reserve balances; no unreversed payable is outstanding; all acknowledge/decision notices required for a closed file have been sent; and the closer's authority covers the settled amount. On a full-denial close the reserved amounts are written off. Sets `closed_at`, `closure_reason` and opens a `record_retention` clock and a `reopen_window`.
*Refuses:* `CLAIM_NOT_FOUND`; `CLAIM_ALREADY_CLOSED`; `COVERAGE_DECISION_PENDING`; `OPEN_SUBCLAIM`; `RESERVE_BALANCE_OUTSTANDING`; `OUTSTANDING_PAYABLE`; `AUTHORITY_EXCEEDED`; `UNKNOWN_CLOSURE_REASON`. *Returns:* `{claim_locator, current_status:"closed", closed_at, closure_reason, settled_amount_usd, recovery:{total_recovered_usd, net_incurred_usd}, deadlines_opened:[…]}`. *Source:* Socotra claim `currentStatus` `open|closed` via `ClaimUpdateRequest.status`.

### 25. reopen_claim
*Params:* `claim_locator` (required), `reopen_reason` (required, from `reopen_reason_codes`), `reopened_at` (default today), `narrative` (default null), `supplemental_coverage_question` (boolean, default false).
*Behaviour:* reopens within `policy_windows.reopen_window_days` of `closed_at`; re-instates the status-letter cadence; when `supplemental_coverage_question` is true it opens a fresh `coverage_decision` clock from `reopened_at` (the source statutory framing is "initial, reopened, or supplemental" claim).
*Refuses:* `CLAIM_NOT_FOUND`; `CLAIM_NOT_CLOSED`; `REOPEN_WINDOW_EXPIRED`; `UNKNOWN_REOPEN_REASON`; `REOPEN_NARRATIVE_REQUIRED`. *Returns:* the reopened `ClaimResponse` with the new clocks.
*Source:* Socotra `ClaimUpdateRequest.status` `open`; Fla. Stat. § 627.70131 (pay-or-deny applies to an "initial, reopened, or supplemental" property claim).

### 26. list_regulatory_inquiries
*Params:* `claim_locator` (default null), `status` (default null), `due_within_days` (integer, default null), `overdue_only` (boolean, default false), `limit` (integer, default 25). *Behaviour:* read-only. *Returns:* `{as_of, inquiries:[{inquiry_id, claim_locator, inquiry_type, regulator, jurisdiction, received_at, response_due_date, days_remaining, status}], overdue_count}`.

### 27. respond_to_regulatory_inquiry
*Params:* `inquiry_id` (required), `response_body` (required), `responded_at` (default today), `position` (string, default null), `citations` (default []), `attach_documents` (default []).
*Behaviour:* records the response and computes timeliness against `response_due_date`; refuses a response on an inquiry already answered and refuses an empty body.
*Refuses:* `INQUIRY_NOT_FOUND`; `INQUIRY_ALREADY_ANSWERED`; `RESPONSE_BODY_REQUIRED`. *Returns:* `{inquiry_id, status:"answered", responded_at, response_due_date, timely, days_late, jurisdiction_basis}`. *Source:* Vt. Reg. I-1979-02 § 5C (15 business days to answer a Department of Financial Regulation inquiry).

### 28. list_deadlines
*Params:* `kind` (default null), `loss_state` (default null), `due_from` / `due_to` (dates), `status` (default null), `subject_id` (default null), `include_overdue` (boolean, default true), `horizon_days` (integer, default 90), `limit` (integer, default 50).
*Behaviour:* recomputes every clock on demand against `AdjustingProfile.today` and the holiday calendar; read-only, never refused. *Returns:* `{as_of, deadlines:[…], counts:{open, due_soon, at_risk, missed}}.`

### 29. check_compliance
*Params:* `claim_locator` (default null; omit to sweep the desk), `as_of_date` (default today).
*Behaviour:* read-only rule sweep returning `violations[]` (code, subject_id, message, citations, remedy, exposure_usd), `warnings[]`, `ok[]` and totals. Checks: acknowledgment sent/deadline; coverage decision deadline; 30-day status-letter cadence; payment-tender deadline and accrued late interest at the jurisdiction rate; denial citations present; reserve below outstanding payables; payable without an accepted coverage determination; SIU referral absent where fraud indicators or an extension were used; inquiry response deadline; recoveries past the limitation date; undocumented contacts; closed claim with zombie subclaim/supply; reopen outside the window; duplicate FNOL. *Errors:* `CLAIM_NOT_FOUND` when a specific locator is supplied.

**Representative source operations excluded as redundant or peripheral** (Socotra Claim API and adjacent suites): `POST /claim/{claimLocator}/discard` (wrong-policy FNOL is closed with `closure_reason=opened_in_error`, which keeps an audit trail); `GET /policy/{policyLocator}/claims` and the date-range `GET /claims` variants (folded into `list_claims`); the media/document endpoints (folded into `record_claim_document`); `GET /claims/payables/{locator}` and `GET /subClaim/{locator}/payables|reserves` (covered by `get_subclaim_summary` and `get_claim`, which returns both ledgers); the Billing, Invoice, Payment-Execution, Producers, Config, Auxdata, Contact, Document, Event, Search, Resource, Work-Management, Compliance, Business-Stats, Plugin and Migration APIs (premium billing, agent licensing, tenant configuration and event streaming are out of the desk's scope — premium appears only as read-only `invoice_balance_usd` on the policy projection).

# 5. State & Rules

**Claim state machine.** `pending` → `open` → `closed` → `open` (reopen). Only `update_claim` moves `pending`→`open` and it requires an acknowledgment notice, a documented activity and an assigned adjuster. `closed` is reachable only through `close_claim`'s gates; `pending` may never be closed. A `pending` claim past its acknowledgment clock is a violation whether or not it is opened.

**Subclaim / reserve / payable machine.** Subclaim `open` ⇄ `closed`; each reserve `opened → updated → reopened ↔ closed`; a payable is `created → cleared` or `created → reversed` (a reversal creates a second payable rather than deleting the first). Ledger `changeType` values are fixed to the source enum: `reserve.opened`, `reserve.updated`, `reserve.closed`, `reserve.reopened`, `payable.created`, `payable.reversed`. *Source: Socotra `LedgerLineItem.changeType`.*

**Cross-entity invariants**
1. A subclaim's exposure must belong to the parent claim's policy, and its peril to that exposure, and the peril must be covered for `incident_timestamp` within the policy term.
2. A payable may be drawn only where the claim's coverage decision is `accepted` or `partially_accepted`, and only up to `reserve.current_amount` − unreversed payables of that reserve type.
3. A reserve may never be set below the subclaim's unreversed payables of that type; a reserve may not be closed while one is outstanding.
4. A full denial closes every open subclaim, blocks further payables and reserves, and permits closure with a write-off.
5. Recovery receipts may not exceed the accepted loss; recoveries lower `net_incurred_usd` but never the reserve.
6. A claim may not be closed with an open subclaim, a reserve balance, an unreversed payable, or a pending coverage determination.
7. Reopening re-runs the status-letter cadence, and a supplemental coverage question re-runs the decision clock.

**Temporal rules (jurisdiction-driven).** Every clock is computed as `basis_date` + window on the jurisdiction's calendar basis (calendar days, business days, or working days), business days excluding weekends and `business_day_holidays`:
- **Acknowledgment**: `notification_timestamp` + `ack_days` — 15 calendar days in California (10 CCR § 2695.5(b)), 15 days in Texas (Tex. Ins. Code § 542.055; 28 TAC § 21.203(2) presumes 15 business days reasonably prompt), 7 calendar days in Florida (Fla. Stat. § 627.70131), 15 business days in New York (11 NYCRR § 216.4(a)), 10 business days in Vermont (Reg. I-1979-02 § 5A).
- **Accept or deny**: from receipt of the proof of claim — 40 calendar days in California (10 CCR § 2695.7(b)); **15 business days** after the insurer receives all requested items in Texas (Tex. Ins. Code § 542.056); **60 calendar days** from notice of an initial, reopened or supplemental property claim in Florida (Fla. Stat. § 627.70131); 30 business days in New York (11 NYCRR § 216.5) and 15 business days after properly executed proofs of loss in Vermont (§ 6A); 30 business days after notification of claim in Minnesota (Minn. Stat. § 72A.201); ≤ 60 days total in Georgia (O.C.G.A. § 33-6-34); 30 calendar days after notification in Washington (RCW 48.30.015).
- **Interim status letters**: if the decision cannot be made in time, written notice of the need for additional time within the decision window and a further written communication every 30 calendar days while undecided (10 CCR § 2695.7(c)(1)).
- **Payment tender**: acceptance (and, where required, receipt of a properly executed release) + 30 calendar days in California (10 CCR § 2695.7(h)); **5 business days** after notice of acceptance in Texas (Tex. Ins. Code § 542.057); **10 business days** after agreement in Vermont (§ 6G); 30 days of affirmation of liability under NAIC Model #902-1.
- **Late-payment exposure**: 18 % per annum plus attorney's fees on the amount of the claim in Texas (Tex. Ins. Code § 542.060); 2 % per month on overdue no-fault benefits in New York (N.Y. Ins. Law § 5106(a)); Florida interest at the § 55.03 statutory judgment rate (Fla. Stat. § 627.70131(5)).
- **Fraud extension**: on a reasonably supported suspicion of a false or fraudulent claim, the California decision window becomes **80 calendar days** (or is suspended) **but only if the insurer has complied with Cal. Ins. Code § 1872.4** — modelled here as the hard precondition that a `refer_to_siu` record exists (10 CCR § 2695.7(k)).
- **Regulator inquiry**: response within 15 business days of a Department of Financial Regulation inquiry in Vermont (Reg. I-1979-02 § 5C).
- **Recovery**: subrogation/salvage positions carry a limitation date (underlying tort limitation, e.g. Cal. Civ. Proc. Code § 335.1 — two years).
- **Reopen window**: `policy_windows.reopen_window_days` (90) from `closed_at`.
- Date rules: `notification_timestamp` may not precede `incident_timestamp`; a proof of claim may not precede notification; coverage may be accepted only for a loss inside the policy term.

# 6. Reference Data

Shipped tables, all read through `get_reference_data`.

### 6.1 jurisdiction_claim_rules (16 rows — the engine of every clock)
Columns: `state`, `ack_days`, `ack_basis`, `decision_days`, `decision_basis`, `decision_start`, `status_letter_days`, `payment_days`, `payment_basis`, `inquiry_response_days`, `fraud_extension_days`, `late_interest_rate`, `late_interest_basis`, `sol_years`, `authority`, `basis_note`.

| state | ack | decision | decision start | payment | late interest | authority |
|---|---|---|---|---|---|---|
| CA | 15 calendar | 40 calendar (80 with § 1872.4 fraud referral) | proof of claim | 30 calendar after acceptance + release | none express (legal rate, Cal. Civ. Code § 3287) | 10 CCR §§ 2695.5(b), 2695.7(b),(c)(1),(h),(k) |
| TX | 15 days | 15 business | all requested items received | 5 business after acceptance | 18 %/yr | Tex. Ins. Code §§ 542.055–542.057, 542.060; 28 TAC § 21.203 |
| FL | 7 calendar | 60 calendar | notice of claim (residential property) | pay-or-deny rule | § 55.03 judgment rate | Fla. Stat. § 627.70131 |
| NY | 15 business | 30 business | proof of loss (30 calendar + 2 %/month for no-fault) | 30 calendar (no-fault) | 2 %/month (no-fault) | 11 NYCRR §§ 216.4(a), 216.5, 216.6; N.Y. Ins. Law § 5106 |
| VT | 10 business | 15 business | properly executed proof of loss | 10 business after agreement | none | Reg. I-1979-02 §§ 5–6; 8 V.S.A. §§ 3868, 4724 |
| KS | 10 working | — | notice of claim | — | — | K.A.R. 40-1-34 |
| MN | — | 30 business | notification of claim | — | — | Minn. Stat. § 72A.201 |
| GA | 15 | ≤ 60 total | notification (first-party) | — | — | O.C.G.A. § 33-6-34 |
| WA | — | 30 calendar | notification of claim | — | — | RCW 48.30.015 |
| DE | 10 working (investigation) | — | notice of loss | — | — | 18 DE Admin. Code 902 (NAIC Model #902 adoption) |
| NAIC-DEFAULT | 15 | 30 | notification / proof of claim | 30 after affirmation of liability | — | NAIC Model #900; Model #902-1 |
| IL | 21 | 30 | notification | 30 | — | 215 ILCS 5/154.6 (UCSPA) — *configured default; statute states reasonable promptness* |
| PA | 10 | 30 | notification | 30 | — | 40 P.S. § 1171.5 (UCSPA) — *configured default* |
| OH | 21 | 30 | notification | 30 | — | R.C. 3901.21 (UCSPA) — *configured default* |
| VA | 10 | 30 | notification | 30 | — | Va. Code § 38.2-510 (UCSPA) — *configured default* |
| NC | 30 | 30 | notification | 30 | — | N.C.G.S. § 58-63-15 (UCSPA) — *configured default* |

### 6.2 lines_of_business (NAIC annual-statement lines)
`01` Fire · `02.1` Allied Lines · `03` Farmowners Multiple Peril · `04` Homeowners Multiple Peril · `05` Commercial Multiple Peril (non-liability) · `05.1` Commercial Multiple Peril (liability) · `08` Ocean Marine · `09` Inland Marine · `10` Financial Guaranty · `11` Medical Malpractice · `12` Earthquake · `13` Group Accident & Health · `16` Workers' Compensation · `17` Other Liability · `18` Products Liability · `19.2` Other Commercial Auto Liability · `19.3` Commercial Auto Physical Damage · `21` Auto Physical Damage · `22` Aircraft (all perils) · `23` Fidelity · `24` Surety · `26` Burglary and Theft · `27` Boiler and Machinery · `28` Credit.
— *NAIC Uniform Property & Casualty Product Coding Matrix and Property/Casualty Annual Statement Instructions (content.naic.org).*

### 6.3 loss_cause_codes (homeowners form perils + auto/liability)
`fire_or_lightning`, `windstorm_or_hail`, `explosion`, `riot_or_civil_commotion`, `aircraft`, `vehicles`, `smoke`, `vandalism_or_malicious_mischief`, `theft`, `falling_objects`, `weight_of_ice_snow_or_sleet`, `accidental_discharge_of_water_or_steam`, `freezing`, `sudden_tearing_puffing_burning`, `sudden_damage_from_artificial_electrical_current`, `collision`, `other_than_collision`, `bodily_injury_liability`, `property_damage_liability`, `personal_injury_protection`, `uninsured_underinsured_motorist`, `medical_payments`, `premises_liability`.
— *The standard homeowners form (HO-3) Section I perils insured against, plus auto coverage parts.*

### 6.4 notice_type_codes (each with its authority)
`acknowledgment` → 10 CCR § 2695.5(b); 11 NYCRR § 216.4(a); Vt. Reg. § 5A · `status_update` (need for additional time / interim) → 10 CCR § 2695.7(c)(1) · `request_for_information` → Tex. Ins. Code § 542.055 · `statute_of_limitations_notice` → 10 CCR § 2695.7(f) · `denial_letter` → 10 CCR § 2695.7(b) (must cite and explain the statute/policy provision/condition/exclusion); Vt. Reg. § 6A · `settlement_offer` → carrier practice under UCSPA fair-settlement standards · `tender_of_payment` → 10 CCR § 2695.7(h) · `fraud_referral_notice` → Cal. Ins. Code § 1872.4 · `subrogation_demand` → carrier recovery practice · `regulatory_response` → Vt. Reg. § 5C.

### 6.5 document_type_codes (with clock trigger)
`proof_of_claim` **starts the coverage-decision clock** (10 CCR § 2695.7(b)) · `sworn_proof_of_loss` **starts the decision clock** (Vt. § 6A) · `executed_release` **starts the payment clock where a release is required** (10 CCR § 2695.7(h)) · `settlement_agreement` **starts the payment clock** · `police_report`, `fire_report`, `scene_photographs`, `repair_estimate`, `independent_adjuster_report`, `medical_records`, `medical_bills`, `recorded_statement`, `euo_transcript`, `title_report`, `death_certificate`, `vendor_invoice` — no clock.

### 6.6 coverage_disposition_codes
`accepted` · `partially_accepted` · `denied` · `reservation_of_rights` · `withdrawn_by_claimant` · `no_coverage_policy_not_in_force`.

### 6.7 denial_reason_codes (16)
`policy_lapsed_nonpayment` · `loss_outside_policy_period` · `policy_cancelled_before_loss` · `peril_excluded_by_endorsement` · `insured_failed_to_cooperate` · `material_misrepresentation_on_application` · `no_insurable_interest` · `late_notice_prejudicial` · `wear_tear_or_gradual_deterioration` · `faulty_workmanship_or_maintenance` · `intentional_act_by_insured` · `business_use_exclusion` · `driver_or_vehicle_not_covered` · `failure_to_mitigate_damages` · `failure_to_submit_proof_of_loss` · `claim_withdrawn_or_released`.

### 6.8 closure_reason_codes / reopen_reason_codes
Closure (10): `paid_full_and_final` · `paid_partial_agreed` · `denied_upheld` · `no_coverage` · `withdrawn_by_claimant` · `duplicate_of_existing_claim` · `opened_in_error` · `transferred_to_other_carrier` · `paid_under_reservation` · `subrogated_and_closed`.
Reopen (6): `supplemental_property_damage` · `newly_discovered_damage` · `additional_medical_treatment` · `erroneous_closure` · `recovery_activity_pending` · `regulatory_direction`.

### 6.9 activity_type_codes (14)
`fnol_taken` · `contact_insured` · `contact_claimant` · `contact_repair_shop` · `scene_inspection` · `recorded_statement` · `examination_under_oath` · `medical_record_review` · `independent_expert_review` · `coverage_analysis` · `reserve_set` · `payment_issued` · `siu_review` · `subrogation_assessment` · `file_review`.

### 6.10 siu_indicator_codes (NICB-derived, 17)
`loss_shortly_after_policy_inception` · `prior_similar_loss_history` · `multiple_claims_similar_incidents` · `cash_purchase_of_claimed_items` · `receipts_for_claimed_items_missing` · `seasonal_or_high_value_inventory_loss` · `no_police_report_or_delayed_reporting` · `claimant_reluctant_to_provide_records` · `refusal_of_recorded_statement_or_euo` · `property_reported_stolen_then_recovered_burned` · `damage_inconsistent_with_reported_cause` · `vehicle_theft_with_keys_left_in_ignition` · `high_severity_injury_with_minimal_property_damage` · `staged_accident_indicators` · `insured_and_claimant_related` · `claimant_knowledgeable_of_insurance_terminology` · `medical_billing_pattern_indicators`.
— *NICB, "Indicators of Property Fraud" (nicb.org/media/1871/download) and NICB "Indicators of Injury Fraud".*

### 6.11 payment_method_codes / payment_reversal_reasons
Methods (9): `paper_check` · `two_party_check_mortgagee` · `ach_direct_deposit` · `eft` · `virtual_card` · `prepaid_debit_card` · `draft` · `direct_pay_repair_facility` · `direct_pay_medical_provider`.
Reversal reasons (8): `issued_in_error` · `duplicate_payment` · `overpayment_recovered` · `returned_nsf` · `canceled_at_claimant_request` · `payee_deceased` · `recovery_offset_applied` · `fraud_recovery`.

### 6.12 Structures
`claim_statuses` (`pending|open|closed` with legal transitions), `sub_claim_statuses` (`open|closed`), `reserve_change_types` (`reserve.opened|reserve.updated|reserve.closed|reserve.reopened|payable.created|payable.reversed` — verbatim from the source enum), `adjuster_authority_tiers` (`T1` 2,500 · `T2` 10,000 · `T3` 50,000 · `T4` 250,000 · `T5` unlimited), `deadline_rules` (kind → basis field → window source → citation).
— *Enums verbatim from Socotra `ClaimResponse.currentStatus`, `SubClaimResponse.currentStatus` and `LedgerLineItem.changeType` (ccdocs.socotra.com/api/claims.html).*

# 7. Response Examples

Verbatim output contracts for implementation and demonstration. Locators are 32-hex strings, display ids 9-digit strings, money as strings, timestamps ISO-8601.

**get_desk_profile — success**
```json
{
  "desk_id": "DESK-CLMS-WEST",
  "carrier_name": "Cascade Mutual Insurance Company",
  "naic_company_code": "12345",
  "claim_office": "Sacramento Claim Office",
  "licensed_jurisdictions": ["CA","NV","OR","TX","FL","NY","VT","WA","GA","MN"],
  "default_jurisdiction": "CA",
  "business_day_holidays": ["2026-01-01","2026-05-25","2026-07-03","2026-09-07","2026-11-26","2026-12-25"],
  "today": "2026-03-05",
  "policy_windows": {
    "status_letter_days": 30, "siu_referral_days": 5, "reopen_window_days": 90,
    "record_retention_years": 10, "fraud_extension_days": 80, "correspondence_response_days": 15
  },
  "authority_tiers": [{"tier":"T1","limit_usd":"2500"},{"tier":"T2","limit_usd":"10000"},
                      {"tier":"T3","limit_usd":"50000"},{"tier":"T4","limit_usd":"250000"},
                      {"tier":"T5","limit_usd":null}],
  "correspondence_signatory": "R. Okafor, Claims Manager"
}
```

**get_policy — success** (excerpt)
```json
{
  "policy_locator": "3f7c1e2a9b4d4e17a8c6d0f5b2e93011",
  "display_id": "104677234",
  "policyholder_locator": "bd6b75a5befc440aae3da3fe2fb82388",
  "policyholder_name": "John Smith",
  "product_name": "ho3_homeowners",
  "line_of_business_code": "04",
  "status": "in_force",
  "effective_date": "2025-08-01",
  "expiration_date": "2026-08-01",
  "coverage_territory_state": "CA",
  "annual_premium_usd": "1842.00",
  "invoice_balance_usd": "0.00",
  "coverages": [
    {"coverage_locator":"c0a1...","coverage_name":"Dwelling A","limit_usd":"450000","deductible_usd":"2500","sublimit_usd":null},
    {"coverage_locator":"c0a2...","coverage_name":"Personal Property C","limit_usd":"225000","deductible_usd":"2500","sublimit_usd":null}
  ],
  "exposures": [
    {
      "exposure_locator": "e77a1c0d4b2f4a8d9c1e5f7a0b3d6210",
      "exposure_name": "dwelling",
      "field_values": {"address":"1400 Folsom St, Sacramento, CA","construction":"frame","year_built":"1978","roof_type":"composition"},
      "perils": [
        {"peril_locator":"p1100c0d4b2f4a8d9c1e5f7a0b3d6211","peril_name":"fire_or_lightning","covered":true},
        {"peril_locator":"p1100c0d4b2f4a8d9c1e5f7a0b3d6212","peril_name":"accidental_discharge_of_water_or_steam","covered":true}
      ]
    }
  ],
  "prior_claims_count": 1,
  "prior_losses_usd": "0.00"
}
```
*Source of the read model: Socotra `policy`/`exposure`/`peril`/`invoice` objects (Getting Started, "Create an Exposure" / "Create a Policy").*

**create_claim — success** (ClaimResponse shape)
```json
{
  "locator": "8a1d3f6e0c2b4a1897de5c4b7a90f231",
  "display_id": "104882301",
  "policy_locator": "3f7c1e2a9b4d4e17a8c6d0f5b2e93011",
  "policyholder_locator": "bd6b75a5befc440aae3da3fe2fb82388",
  "product_name": "ho3_homeowners",
  "line_of_business_code": "04",
  "loss_cause_code": "accidental_discharge_of_water_or_steam",
  "incident_timestamp": "2026-02-27T03:40:00Z",
  "notification_timestamp": "2026-03-03T15:12:00Z",
  "loss_state": "CA",
  "loss_location": "1400 Folsom St, Sacramento, CA",
  "current_status": "pending",
  "assigned_adjuster_id": null,
  "field_values": {"cause_of_loss_narrative":["Supply line failure under kitchen sink"]},
  "field_groups_by_locator": {},
  "media_by_locator": {},
  "sub_claims": [],
  "acknowledgment": {"due_date":"2026-03-18","basis_days":15,"basis":"calendar","sent_at":null,"notice_id":null,"timely":null,"forms_provided":false},
  "proof_of_claim": {"received_at":null,"decision_due_date":null,"extended_due_date":null,"items_received":[]},
  "coverage_decision": {"outcome":null,"decided_at":null,"decision_due_date":null,"citations":[]},
  "status_letters": [],
  "settlement": {"agreed_amount_usd":null,"agreed_at":null,"release_required":false,"release_received_at":null,"payment_due_date":null,"tendered_at":null},
  "siu": {"referred":false,"referred_at":null,"indicators":[],"referral_reference":null,"referral_due_date":"2026-03-10"},
  "recovery": {"recovery_ids":[],"total_recovered_usd":"0.00","net_incurred_usd":"0.00"},
  "regulatory_inquiries": [],
  "created_timestamp": "2026-03-03T15:12:04Z",
  "updated_timestamp": "2026-03-03T15:12:04Z"
}
```
**create_claim — refusal**
```json
{"error":"DUPLICATE_CLAIM","policy_locator":"3f7c1e2a9b4d4e17a8c6d0f5b2e93011","incident_date":"2026-02-27","existing_claim_locator":"8a1d3f6e0c2b4a1897de5c4b7a90f119"}
```

**send_claim_notice — success (acknowledgment)**
```json
{
  "notice_id": "NTC-000412",
  "claim_locator": "8a1d3f6e0c2b4a1897de5c4b7a90f231",
  "notice_type": "acknowledgment",
  "recipient": "John Smith",
  "method": "mail",
  "sent_at": "2026-03-05T17:02:00Z",
  "statutory_basis": "10 CCR § 2695.5(b)",
  "satisfied_clock": "acknowledgment",
  "timely": true,
  "days_late": null,
  "forms_provided": true,
  "acknowledgment": {"due_date":"2026-03-18","sent_at":"2026-03-05T17:02:00Z","timely":true}
}
```
**send_claim_notice — refusal (denial without a citation)**
```json
{"error":"DENIAL_CITATION_REQUIRED","notice_type":"denial_letter","detail":"A denial must reference and explain the statute, policy provision, condition or exclusion relied on (10 CCR § 2695.7(b); Vt. Reg. I-1979-02 § 6A)."}
```

**record_claim_document — success**
```json
{
  "document_id": "DOC-772104",
  "claim_locator": "8a1d3f6e0c2b4a1897de5c4b7a90f231",
  "document_type": "proof_of_claim",
  "direction": "inbound",
  "party": "John Smith",
  "document_date": "2026-03-09",
  "received_at": "2026-03-09T14:20:00Z",
  "description": "Completed claim forms with contractor moisture report and photographs",
  "triggers_clock": "coverage_decision",
  "proof_of_claim": {"received_at":"2026-03-09T14:20:00Z","decision_due_date":"2026-04-18","extended_due_date":null},
  "next_deadline": {"kind":"coverage_decision","due_date":"2026-04-18","days_remaining":44,"statutory_basis":"10 CCR § 2695.7(b)"}
}
```

**record_coverage_determination — success (partial acceptance)**
```json
{
  "claim_locator": "8a1d3f6e0c2b4a1897de5c4b7a90f231",
  "outcome": "partially_accepted",
  "decided_at": "2026-03-20",
  "decision_due_date": "2026-04-18",
  "extended_due_date": null,
  "timely": true,
  "days_late": null,
  "denials": [
    {"reason_code":"wear_tear_or_gradual_deterioration",
     "citations":["HO-3 Section I — Losses We Do Not Cover: constant or repeated seepage or leakage of water over 14 days"]}
  ],
  "amounts": {"accepted_usd":"18450.00","denied_usd":"3200.00"},
  "payment": {"due_date":"2026-04-19","basis":"acceptance + 30 calendar days (10 CCR § 2695.7(h))"},
  "next": {"kind":"payment_tender","due_date":"2026-04-19"}
}
```
**record_coverage_determination — refusal (unauthorised fraud extension)**
```json
{"error":"SIU_REFERRAL_REQUIRED_FOR_EXTENSION","claim_locator":"8a1d3f6e0c2b4a1897de5c4b7a90f231","detail":"The 40-day California decision window may be extended to 80 days only where the insurer has complied with Cal. Ins. Code § 1872.4 (10 CCR § 2695.7(k)); no SIU referral is on file."}
```

**add_subclaim — success** (SubClaimResponse shape with reserves and ledgers)
```json
{
  "locator": "5b2e9a41c7d84f309a6b1e2f8c4d7013",
  "claim_locator": "8a1d3f6e0c2b4a1897de5c4b7a90f231",
  "exposure_locator": "e77a1c0d4b2f4a8d9c1e5f7a0b3d6210",
  "peril_locator": "p1100c0d4b2f4a8d9c1e5f7a0b3d6212",
  "peril_name": "accidental_discharge_of_water_or_steam",
  "covered_at_loss": true,
  "current_status": "open",
  "reserve_currency": "USD",
  "loss_reserve": {"created_timestamp":"2026-03-20T18:04:00Z","updated_timestamp":"2026-03-20T18:04:00Z","current_amount":"18450.00"},
  "expense_reserve": {"created_timestamp":"2026-03-20T18:04:00Z","updated_timestamp":"2026-03-20T18:04:00Z","current_amount":"750.00"},
  "loss_ledger": [
    {"change_timestamp":"2026-03-20T18:04:00Z","change_type":"reserve.opened","amount_change":"18450.00","new_amount":"18450.00","old_amount":"0.00","reserve_balance":"18450.00","payable_locator":null}
  ],
  "expense_ledger": [
    {"change_timestamp":"2026-03-20T18:04:00Z","change_type":"reserve.opened","amount_change":"750.00","new_amount":"750.00","old_amount":"0.00","reserve_balance":"750.00","payable_locator":null}
  ],
  "paid_loss_usd": "0.00",
  "paid_expense_usd": "0.00",
  "created_timestamp": "2026-03-20T18:04:00Z",
  "updated_timestamp": "2026-03-20T18:04:00Z",
  "close_reason": null
}
```

**set_reserve — success**
```json
{
  "sub_claim_locator": "5b2e9a41c7d84f309a6b1e2f8c4d7013",
  "reserve_type": "loss",
  "status": "updated",
  "current_amount": "21300.00",
  "last_change_type": "reserve.updated",
  "ledger_entry": {
    "change_timestamp": "2026-03-27T16:41:00Z",
    "change_type": "reserve.updated",
    "amount_change": "2850.00",
    "old_amount": "18450.00",
    "new_amount": "21300.00",
    "reserve_balance": "21300.00",
    "payable_locator": null
  }
}
```
**set_reserve — refusal**
```json
{"error":"RESERVE_BELOW_PAYABLES","sub_claim_locator":"5b2e9a41c7d84f309a6b1e2f8c4d7013","reserve_type":"loss","requested_amount":"12000.00","outstanding_payables":"18450.00"}
```

**create_payable — success**
```json
{
  "locator": "9c4d1b7a3e5f42908d2c6a1b4f7e0032",
  "created_timestamp": "2026-04-02T15:10:00Z",
  "amount": "18450.00",
  "claim_locator": "8a1d3f6e0c2b4a1897de5c4b7a90f231",
  "sub_claim_locator": "5b2e9a41c7d84f309a6b1e2f8c4d7013",
  "reserve_type": "loss",
  "reserve_currency": "USD",
  "recipient": "John Smith and Cascade Mortgage Servicing (two-party)",
  "comment": "Dwelling and contents settlement under partial acceptance",
  "payment_method": "two_party_check_mortgagee",
  "issue_date": "2026-04-02",
  "status": "created",
  "reversal_locator": null,
  "reversed_locator": null,
  "ledger_entry": {
    "change_timestamp": "2026-04-02T15:10:00Z",
    "change_type": "payable.created",
    "amount_change": "-18450.00",
    "reserve_balance": "2850.00",
    "payable_locator": "9c4d1b7a3e5f42908d2c6a1b4f7e0032"
  }
}
```
**create_payable — refusal**
```json
{"error":"PAYABLE_EXCEEDS_RESERVE_BALANCE","sub_claim_locator":"5b2e9a41c7d84f309a6b1e2f8c4d7013","reserve_type":"loss","requested_amount":"25000.00","available_reserve_balance":"2850.00"}
```

**reverse_payable — success**
```json
{
  "locator": "a71f2d5c8b0e43119f3a6c2d5b8e7744",
  "created_timestamp": "2026-04-06T12:00:00Z",
  "amount": "-18450.00",
  "claim_locator": "8a1d3f6e0c2b4a1897de5c4b7a90f231",
  "sub_claim_locator": "5b2e9a41c7d84f309a6b1e2f8c4d7013",
  "reserve_type": "loss",
  "reserve_currency": "USD",
  "comment": "Issued in error — payee name mismatch",
  "reversal_locator": "9c4d1b7a3e5f42908d2c6a1b4f7e0032",
  "reversed_locator": null,
  "ledger_entry": {"change_timestamp":"2026-04-06T12:00:00Z","change_type":"payable.reversed","amount_change":"18450.00","reserve_balance":"21300.00","payable_locator":"a71f2d5c8b0e43119f3a6c2d5b8e7744"}
}
```

**get_subclaim_summary — success** (source `SubClaimSummary` plus desk reconciliation)
```json
{
  "expense_reserve_amount": "750.00",
  "expense_payable_amount": "0.00",
  "loss_reserve_amount": "21300.00",
  "loss_payable_amount": "18450.00",
  "reserve_currency": "USD",
  "outstanding_loss_reserve": "2850.00",
  "outstanding_expense_reserve": "750.00",
  "net_incurred_usd": "4500.00"
}
```

**list_deadlines — success**
```json
{
  "as_of": "2026-03-05",
  "deadlines": [
    {"deadline_id":"DL-0001","kind":"acknowledgment","subject_type":"claim","subject_id":"104882301",
     "basis_date":"2026-03-03","due_date":"2026-03-18","days_remaining":13,"status":"due_soon",
     "statutory_basis":"10 CCR § 2695.5(b)","exposure_usd":"0.00"},
    {"deadline_id":"DL-0002","kind":"coverage_decision","subject_type":"claim","subject_id":"104882301",
     "basis_date":"2026-03-09","due_date":"2026-04-18","days_remaining":44,"status":"upcoming",
     "statutory_basis":"10 CCR § 2695.7(b)","exposure_usd":"0.00"},
    {"deadline_id":"DL-0003","kind":"payment_tender","subject_type":"claim","subject_id":"104880114",
     "basis_date":"2026-02-04","due_date":"2026-03-06","days_remaining":1,"status":"at_risk",
     "statutory_basis":"Tex. Ins. Code § 542.057","exposure_usd":"3321.00"},
    {"deadline_id":"DL-0004","kind":"subrogation_sol","subject_type":"recovery","subject_id":"REC-000063",
     "basis_date":"2026-02-27","due_date":"2028-02-27","days_remaining":724,"status":"upcoming",
     "statutory_basis":"Cal. Civ. Proc. Code § 335.1","exposure_usd":"0.00"}
  ],
  "counts": {"open": 4, "due_soon": 1, "at_risk": 1, "missed": 0}
}
```

**check_compliance — success**
```json
{
  "as_of": "2026-03-05",
  "scope": {"claim_locator": "8a1d3f6e0c2b4a1897de5c4b7a90f231"},
  "violations": [
    {"code":"ACKNOWLEDGMENT_OVERDUE","subject_id":"104880114","message":"FNOL received 2026-02-04 in TX; the acknowledgment was never sent and the 15-day clock expired.",
     "citations":["Tex. Ins. Code § 542.055","28 TAC § 21.203(2)"],"remedy":"send_claim_notice","exposure_usd":"0.00"},
    {"code":"RESERVE_BELOW_PAYABLES","subject_id":"5b2e9a41c7d84f309a6b1e2f8c4d7013","message":"Loss reserve 12,000.00 is below 18,450.00 of unreversed loss payables.",
     "citations":["desk reserving control"],"remedy":"set_reserve","exposure_usd":"6450.00"}
  ],
  "warnings": [
    {"code":"STATUS_LETTER_DUE_SOON","subject_id":"104882301","message":"Decision window closes 2026-04-18; the next interim written status communication is due 2026-04-08.",
     "citations":["10 CCR § 2695.7(c)(1)"]}
  ],
  "ok": ["acknowledgment_clock","decision_citations","inquiry_responses","recovery_limitation_dates","documentation"],
  "totals": {"open_deadlines": 6, "at_risk": 1, "missed": 0, "exposure_usd": "6450.00"}
}
```