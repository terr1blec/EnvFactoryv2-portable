# Research report: UCC Article 9 Lien-Perfection & Filings Desk

## 1. Direction

An operations desk for a single secured lender ("First Lending Corp") that perfects and manages its security-interest portfolio on personal property under Revised Article 9 of the Uniform Commercial Code: it files and manages UCC-1/UCC-3 financing statements with the state filing office, runs UCC-11 priority/due-diligence searches, and governs every dated obligation by the 5-year lapse, 6-month continuation-window, 4-month name-change, and termination-response statutes. It fills a gap in the catalogue: no existing environment covers UCC secured-transactions filing (the closest, TitleEscrowClosingDesk, records real-property deeds, not personal-property liens). Domain: finance (asset finance / secured lending).

**Research sourcing note (no web access; from knowledge of the authoritative public sources):** UCC Article 9 Official Text (2010), §§ 9-509, 9-513, 9-515, 9-507/9-508, 9-322, 9-516, 9-625; the IACA/UCCTA-approved UCC-1 Financing Statement, UCC-3 Amendment/Continuation/Termination/Assignment form, and the UCC-11 search-and-information report; and the IACA Model Administrative Rules § 5.0 standard search logic. Amounts/fees are illustrative per IACA survey medians and state filing-office schedules, which vary; the report marks them as configurable.

## 2. Overview

The environment is the UCC operations office of one secured party that perfects security interests by filing UCC-1 financing statements with the Secretary of State, then maintains perfection over the life of each loan by filing UCC-3 continuations, amendments (collateral, debtor, name change), assignments, and terminations, and runs UCC-11 searches to establish priority and uncover competing liens. The **FinancingStatement** is the central state machine (active → lapsed|terminated). Each filing carries a **lapse date** five years out; a continuation filed only within the six-month window before lapse renews it for another five years. The **Debtor** master (organizations and individuals) is the naming unit against which the office indexes and searches; competing secured parties appear only as recorded parties in financing statements surfaced by search (counterparties-as-records, no live external service). Delay-driven statutory clocks (continuation window, name-change grace, termination response) are all derived on demand against `DeskProfile.today` and exposed as a **Deadline** inventory. Fees, collateral categories, organizational types, and search logic ship as reference data so every workflow completes self-contained.

## 3. Entities

**DeskProfile** — Singleton identity and clock; supplies `today` and the statutory windows consumed by deadline arithmetic. Fields:
- `desk_id` (string) — lender id
- `lender_name` (string) — the secured party, default `"First Lending Corp"`
- `jurisdiction_code` (string) — filing-office state, default `"DE"`
- `filing_office` (string) — e.g. `"Delaware Secretary of State, UCC Division"`
- `fee_schedule` (object) — per-filing fees (see Reference Data)
- `lapse_period_months` (int, default 60) — § 9-515 5-year effectiveness
- `continuation_window_months` (int, default 6) — § 9-515(d)
- `name_change_grace_months` (int, default 4) — §§ 9-507(c)/9-508(b)
- `termination_months` (int, default 1) — § 9-513(c) satisfaction
- `termination_demand_days` (int, default 20) — § 9-513(d)(2) demand clock
- `search_logic_version` (string) — `"MAR_2020_standard"` (IACA § 5.0)
- `today` (date) — the simulated current date

**Debtor** — An organization or individual obligor on whose name the office indexes filings; also the naming unit for search. Fields: `debtor_id` (string), `name` (string), `org_type` (string: individual|corporation|llc|partnership|llp|lp|trust|estate|other), `is_registered_organization` (bool), `state_of_org` (string), `org_jurisdiction_id` (string, e.g. SOS number or EIN for registered orgs; default null for individuals), `address` (string), `status` (string: active|inactive), `created_at` (date).

**FinancingStatement** — The central aggregate; a filed UCC-1 and the unit of perfection. Carries the file number, all named parties, collateral, lapse arithmetic, and its amendment history. Fields:
- `file_number` (string) — office-assigned, e.g. `"2024-0471834"`
- `file_type` (string, default `"initial"`) — `initial`; `transmitting_utility` (special: effective until termination)
- `status` (string: `active`|`lapsed`|`terminated`)
- `filed_at` (datetime) — recorded timestamp; anchors lapse
- `lapse_date` (date) — `filed_at + 5 years` per § 9-515(a), extended by each § 9-515(e) continuation
- `continuation_window_open` (date) — `lapse_date − 6 months` (§ 9-515(d))
- `continuation_window_close` (date) — `lapse_date`
- `original_debtor_name` (string)
- `current_debtor_name` (string) — updated by name-change amendment
- `last_name_change_at` (date, null) — anchors the 4-month grace (§ 9-507(c)/9-508(b))
- `name_change_checkpoint_at` (date, null) — `last_name_change_at + 4 months`
- `debtors` (array of debtor refs with name/role `debtor`)
- `additional_debtors` (array, empty if none) — UCC-1 multiple-debtor feature
- `secured_party` (string) — the desk lender
- `assignee_secured_party` (string, null) — set by assignment (§ 9-514)
- `collateral_category` (string) — one of the UCC-1 category codes
- `collateral_description` (string)
- `obligation_satisfied_at` (date, null) — marks the § 9-513(c) 1-month termination clock
- `termination_demand_at` (date, null) — inbound demand; triggers 20-day clock (§ 9-513(d))
- `termination_due_at` (date, null) — derived: satisfaction+1mo or demand+20d, whichever earlier
- `authorized_termination` (bool) — per § 9-509(d)(2)
- `terminated_at` (date, null)
- `amendment_ids` (array) — to UccAmendment rows
- `created_at`, `updated_at`

**UccAmendment** — One UCC-3 event against a FinancingStatement. Fields: `amendment_id` (string), `file_number` (string), `amendment_type` (string: `continuation`|`termination`|`add_collateral`|`delete_collateral`|`add_debtor`|`delete_debtor`|`name_change`|`assignment`), `filed_at` (datetime), `effective` (bool — false if filed outside its statutory window), `effect` (string description of what changed), `fee_paid` (bool), `created_at`.

**SearchRecord** — A UCC-11 search executed against the office index; the due-diligence/priority primitive (§ 9-519 search record, IACA). Fields: `search_id` (string), `search_logic` (string), `debtor_name_query` (string), `normalized_query` (string), `search_type` (string: `uncertified`|`certified`), `searched_at` (datetime), `result_count` (int), `status` (string: `completed`|`no_matches`), `certification_fee_paid` (bool).

**SearchLine** — One disclosed financing statement in a UCC-11 report. Fields: `line_id` (string), `search_id` (string), `file_number` (string), `record_status` (string), `filed_at` (date), `lapse_date` (date), `secured_party` (string), `collateral_category` (string), `matching_name` (string, normalized).

**Deadline** — Derived, never-stored obligation computed on demand against `DeskProfile.today`. Fields: `deadline_id`, `kind` (string: `lapse`|`continuation_window_opens`|`continuation_window_closes`|`name_change_checkpoint`|`termination_due`), `subject_type` (`financing_statement`), `subject_id` (file_number), `basis_date`, `due_at`, `days_remaining`, `status` (string: `open`|`due_now`|`overdue`|`window_closed`), `consequence` (string).

**ReferenceTable** — Controlled vocabularies and rule constants; read via `get_reference_data` before any write. Fields: `table`, `rows`.

## 4. Tools

Every tool either discovers a valid identifier, advances state, verifies an effect, or provides a recovery path. Excluded as redundant/peripheral from the real e-filing/search API: paper submissions, image/view retrieval, same-day additional-filing UI, UCC-11 "corporations division" and local-only searches, fee invoicing, and the former UCC-3 `revocation` subtype (replaced by `termination` under the 2010 revision).

Conventions: money in USD int cents; dates ISO-8601; derived obligations from `DeskProfile.today`.

**get_desk_profile** (core case: identity & clock)
- Parameters: none.
- Behavior: returns DeskProfile incl. `today`, all statutory windows, fee schedule, search-logic version.
- Returns: DeskProfile object.
- Errors: none.

**get_reference_data** (discovery of valid enum values before writes)
- Parameters: `table` (string), `query` (string, optional), `limit` (int, default 50).
- Returns: `{table, rows:[...]}`.
- Errors: `UNKNOWN_TABLE` if table not seeded.

**list_debtors** (discovery of debtor_id)
- Parameters: `name_contains` (string, opt), `org_type` (string, opt), `status` (string, opt), `limit` (int, default 50).
- Returns: paginated `{data:[...], total_count}`.
- Errors: none.

**get_debtor** (read one debtor)
- Parameters: `debtor_id` (string).
- Returns: full Debtor.
- Errors: `NOT_FOUND`.

**create_debtor** (onboard a borrower/obligor)
- Parameters: `name` (required), `org_type` (required), `state_of_org` (string), `org_jurisdiction_id` (string, opt — required if registered org), `address` (string).
- Behavior: creates Debtor record; for registered orgs validates an org_jurisdiction_id is present.
- Returns: Debtor with `debtor_id`.
- Errors: `VALIDATION_ERROR` (missing org id for registered org).

**list_financing_statements** (work queue by status / window)
- Parameters: `status` (string: active|lapsed|terminated, opt), `debtor_id` (opt), `collateral_category` (opt), `lapse_before` (date, opt), `continuation_window_open` (bool, opt — only active records whose window has opened), `limit` (int, default 50).
- Returns: `{data:[financing statements with next_deadline], total_count}`.
- Errors: none.

**get_financing_statement** (read one record)
- Parameters: `file_number` (string).
- Returns: full FinancingStatement with nested amendments and computed deadlines.
- Errors: `NOT_FOUND`.

**file_initial_financing_statement** (perfect a new security interest; UCC-1)
- Parameters: `debtor_id` (required), `additional_debtor_ids` (array, opt), `secured_party_name` (string, default desk lender), `collateral_category` (required, valid code), `collateral_description` (required), `file_type` (string, default `initial`; `transmitting_utility` opt), `fee_authorized` (bool, default true).
- Behavior: validates category and fee; assigns a new `file_number`; records `filed_at` = today's timestamp; computes `lapse_date` = +5y (§ 9-515(a)); status `active`; indexes under debtor name; posts a DeskEvent; returns card.
- Returns: the FilingStatement in `active` state with `lapse_date`, `continuation_window_open/close`, and an `acknowledgment` (fee).
- Errors: `VALIDATION_ERROR` (bad category/empty collateral), `FEE_REQUIRED`, `DEBTOR_INACTIVE`.

**file_collateral_amendment** (add or delete collateral; UCC-3)
- Parameters: `file_number` (required), `action` (string: `add_collateral`|`delete_collateral`), `collateral_category` (string), `collateral_description` (string), `fee_authorized` (bool, default true).
- Behavior: only allowed on `active` statements (§ 9-516); records a UccAmendment `add_collateral`/`delete_collateral`; appends/reduces the collateral field-set; returns the updated record.
- Returns: updated FinancingStatement + amendment.
- Errors: `UCC_LAPSED_RECORD` (statement not active), `VALIDATION_ERROR`.

**file_debtor_amendment** (add or delete a debtor; UCC-3)
- Parameters: `file_number` (required), `action` (`add_debtor`|`delete_debtor`), `debtor_id` (required).
- Behavior: on `active` statements only; indexes the added debtor under the office naming logic; records amendment.
- Returns: updated FinancingStatement + amendment.
- Errors: `UCC_LAPSED_RECORD`, `DEBTOR_NOT_ON_RECORD` (delete of absent debtor).

**file_debtor_name_amendment** (change debtor's name; UCC-3 § 9-507/9-508 4-month rule)
- Parameters: `file_number` (required), `new_debtor_name` (required).
- Behavior: on `active` statements; updates `current_debtor_name`, sets `last_name_change_at` = today, `name_change_checkpoint_at` = +4 months. Records `name_change` amendment.
- Returns: FinancingStatement with `name_change_checkpoint_at`; a `warning` noting perfection only preserved for collateral acquired before the checkpoint unless a new initial/amendment naming the new name is filed (UCC § 9-508(b)).
- Errors: `UCC_LAPSED_RECORD`.

**file_continuation_statement** (renew perfection; UCC-3 continuation, § 9-515(d)/(e))
- Parameters: `file_number` (required).
- Behavior: allowed **only when today ≥ continuation_window_open and ≤ continuation_window_close**, i.e. within the 6-month window before lapse (§ 9-515(d)); otherwise the amendment is `effective:false` and is **refused**. On success extends `lapse_date` by 5 years (§ 9-515(e)), recomputes the next window, stays `active`.
- Returns: FinancingStatement with new `lapse_date` and next continuation window; or the refusal.
- Errors: `UCC_AMENDMENT_WINDOW` (outside 6-month window — **the** core business rule), `UCC_LAPSED_RECORD` (statement already lapsed; instructs to re-file a new initial).

**mark_obligation_satisfied** (start the § 9-513(c) termination clock)
- Parameters: `file_number` (required), `satisfied_at` (date, default today).
- Behavior: sets `obligation_satisfied_at`; computes `termination_due_at` = +1 month (§ 9-513(c)) unless a demand already imposed an earlier date.
- Returns: FinancingStatement with `termination_due_at` and resulting Deadline.
- Errors: `NOT_FOUND`, `ALREADY_TERMINATED`.

**record_termination_demand** (inbound demand; § 9-513(d) 20-day clock)
- Parameters: `file_number` (required), `demanded_at` (date, default today).
- Behavior: sets `termination_demand_at`; recomputes `termination_due_at` = +20 days; the desk must terminate by then.
- Returns: FinancingStatement with the earlier of the two termination clocks.
- Errors: `NOT_FOUND`, `ALREADY_TERMINATED`.

**file_termination_statement** (release the lien; UCC-3 termination, § 9-513)
- Parameters: `file_number` (required), `reason` (string: `satisfied`|`demand`).
- Behavior: valid only if `authorized_termination` (default true for the desk's own filings); sets status `terminated`, `terminated_at` = today. If filed **after** `termination_due_at`, records a `UCC_TERMINATION_LATE` compliance flag and a statutory consequence (liability under § 9-625(f) for consumer goods or actual damages).
- Returns: terminated FinancingStatement.
- Errors: `UCC_NOT_AUTHORIZED`, `ALREADY_TERMINATED`.

**file_assignment** (transfer the secured party's interest; UCC-3 assignment, § 9-514)
- Parameters: `file_number` (required), `assignee_secured_party` (required), `delete_assignor` (bool, default false).
- Behavior: on `active` statements; sets `assignee_secured_party` (the assignee becomes the secured party of record); optionally removes the assignor; records `assignment` amendment.
- Returns: FinancingStatement + amendment.
- Errors: `UCC_LAPSED_RECORD`.

**run_ucc_search** (due-diligence / priority; UCC-11)
- Parameters: `debtor_name` (required), `search_type` (string, default `uncertified`; `certified`), `collateral_category` (string, opt — narrows disclosure), `fee_authorized` (bool, default true).
- Behavior: normalizes the debtor name under IACA MAR § 5.0 search logic (uppercase; strip articles `THE/A/AN`; strip business-entity suffixes `CO/CORP/INC/LLC/LTD...`; strip punctuation/spaces); returns every FinancingStatement indexed under a debtor name whose **normalized** value exactly equals the normalized query (only matching records are "disclosed"; a filing is effective against a searcher only to the extent the indexed name matches — § 9-506). Certified adds a certification fee.
- Returns: `SearchRecord` with `normalized_query`, `result_count`, and `data:[SearchLine]` (possibly empty).
- Errors: `FEE_REQUIRED`, `VALIDATION_ERROR` (empty query).

**get_search_result** (read one UCC-11 report)
- Parameters: `search_id` (string).
- Returns: full SearchRecord with SearchLines.
- Errors: `NOT_FOUND`.

**list_searches** (search history queue)
- Parameters: `debtor_name` (string, opt), `searched_after` (date, opt), `limit` (int, default 50).
- Returns: `{data:[...], total_count}`.
- Errors: none.

**list_amendments** (amendment history per record)
- Parameters: `file_number` (string), `amendment_type` (string, opt), `limit` (int, default 50).
- Returns: `{data:[...], total_count}`.
- Errors: none.

**list_deadlines** (derived obligation inventory)
- Parameters: `kind` (string, opt), `file_number` (opt), `horizon_days` (int, default 365), `include_overdue` (bool, default true).
- Returns: `{data:[Deadline...]}` computed on demand against `today`.
- Errors: none.

**check_compliance** (audit gate)
- Parameters: `file_number` (string, opt — whole portfolio if omitted), `horizon_days` (int, default 365).
- Behavior: recomputes every clock and flags breaches: (1) continuation window opened but not filed before close → record lapses; (2) termination due passed without a filing → `UCC_TERMINATION_LATE`; (3) name-change checkpoint passed without a name-name filing → `UCC_4MONTH_EXPIRED` risk note; (4) lapsed records still unpaid/unreleased.
- Returns: `{status, findings:[{code, subject_id, severity, due_at, consequence}]}`.
- Errors: none.

## 5. State & Rules

**State machine (FinancingStatement):** `active` → `lapsed` (lapse date reached with no timely continuation, § 9-515(a)/(c)); `active` → `terminated` (termination filed, § 9-513). A lapsed record is **not** revived by a late continuation; re-perfection requires a new initial filing (new priority position).

**Core temporal rules (all derived from `today`):**
- **5-year lapse**: an initial financing statement is effective 5 years after filing (§ 9-515(a)); a `transmitting_utility` filing remains effective until termination and never lapses (§ 9-515(f)).
- **Continuation window**: a continuation may be filed only within the 6-month period before expiration (§ 9-515(d)); each accepted continuation extends effectiveness 5 more years (§ 9-515(e)). Filing outside the window is refused (`UCC_AMENDMENT_WINDOW`).
- **Name change / 4-month rule**: if the debtor changes name, a filing naming the old name is not effective to collateral acquired more than 4 months after the change unless an amendment/initial filing naming the new name is filed (§§ 9-507(c), 9-508(b)). Deadline kind `name_change_checkpoint` at +4 months.
- **Termination clocks**: the secured party must file a termination within **1 month** of the obligation being satisfied with no commitment to advance (§ 9-513(c)), or within **20 days** after demand (§ 9-513(d)(2)); the earlier of the two governs. Late filing yields liability (§ 9-625(f): $500 for consumer-goods collateral, or actual damages).
- **Priority**: among conflicting perfected-by-filing interests, priority is by order of filing — **first-to-file wins** (§ 9-322(a)(1)); the UCC-11 search is the mechanism to establish that order.
- **Effectiveness against a searcher**: a filing is effective against a searcher only if the indexed debtor name (under the office's search logic) matches the searched name (§ 9-506). Search uses IACA MAR § 5.0 standardization.
- **Filing-office limitations**: changes to a filing in `lapsed` or `terminated` state are refused (`UCC_LAPSED_RECORD`); termination requires authorization (§ 9-509(d)(2)); every accepted record is assigned a file number and a recorded timestamp.

## 6. Reference Data

**collateral_categories** (UCC-1 category codes): `accounts`, `agricultural-lien`, `as-extracted-collateral`, `commercial-tort-claims`, `deposit-accounts`, `equipment`, `farm-products`, `fixtures`, `general-intangibles`, `goods-being-installed`, `inventory`, `investment-property`, `letter-of-credit-rights`, `livestock`, `manufactured-homes`, `minerals`, `negotiable-instruments`, `timber` (or `other`), `vehicle`.

**org_types**: `individual`, `corporation`, `limited-liability-company`, `general-partnership`, `limited-partnership`, `limited-liability-partnership`, `business-trust`, `estate`, `trust`, `other`.

**amendment_types**: `continuation`, `termination`, `add_collateral`, `delete_collateral`, `add_debtor`, `delete_debtor`, `name_change`, `assignment`.

**filing_statuses**: `active`, `lapsed`, `terminated`.

**search_logic (IACA MAR § 5.0)**: `articles_to_strip: ["A","AN","THE"]`; `business_suffixes_to_strip: ["CO","COMPANY","CORP","CORPORATION","INC","INCORPORATED","L.L.C.","LLC","LTD","LIMITED","L.P.","LP","L.L.P.","LLP","PLLC","P.C.","PC","P.A.","TRUST"]`; `normalize: uppercase`, `strip_punctuation`, `strip_spaces`.

**prior_interest_priority_source**: `UCC_§9-322(a)(1)`.

**fee_schedule** (illustrative USD, configurable): `ucc1_filing: 40`, `ucc3_filing: 40`, `ucc11_search_uncertified: 15`, `ucc11_search_certified: 30`, `image_copy: 5`, `additional_secured_party_fee: 12`.

**deadline_kinds**: `lapse`, `continuation_window_opens`, `continuation_window_closes`, `name_change_checkpoint`, `termination_due`.

**compliance_consequences**: map of deadline kind → consequence text (e.g. `continuation_window_closes` → "failure to file before this date lapses the filing; re-perfection requires a new UCC-1; § 9-515").

## 7. Response Examples

**Success — file_initial_financing_statement** (filing-office e-filing acknowledgment conventions; snake_case, ISO-8601, money in cents):
```json
{
  "file_number": "2024-0471834",
  "file_type": "initial",
  "status": "active",
  "filed_at": "2024-11-18T14:02:17Z",
  "lapse_date": "2029-11-18",
  "continuation_window": {"opens": "2029-05-18", "closes": "2029-11-18"},
  "debtor": {"debtor_id": "dbr_88102", "name": "Acme Manufacturing LLC",
             "org_type": "limited-liability-company", "is_registered_organization": true,
             "state_of_org": "DE", "org_jurisdiction_id": "EIN-45-8871204"},
  "secured_party": "First Lending Corp",
  "collateral": {"category": "equipment",
                 "description": "All equipment as defined in UCC §9-102(a)(33), wherever located."},
  "acknowledgment": {"fee_amount_cents": 4000, "fee_paid": true,
                     "indexed_under": "ACME MANUFACTURING"}
}
```

**Success — file_continuation_statement** (window-legal, extends 5 years):
```json
{
  "amendment_id": "am_6671",
  "file_number": "2024-0471834",
  "amendment_type": "continuation",
  "filed_at": "2029-06-02T09:30:00Z",
  "effective": true,
  "status": "active",
  "lapse_date": "2034-06-02",
  "continuation_window": {"opens": "2033-12-02", "closes": "2034-06-02"}
}
```

**List envelope — list_financing_statements**:
```json
{
  "data": [
    {"file_number": "2024-0471834", "status": "active", "collateral_category": "equipment",
     "debtor": "Acme Manufacturing LLC", "lapse_date": "2029-11-18",
     "next_deadline": {"kind": "continuation_window_opens", "due_at": "2029-05-18",
                       "days_remaining": 17}}
  ],
  "total_count": 1
}
```

**UCC-11 search report — run_ucc_search** (standard search logic applied):
```json
{
  "search_id": "SR-4410",
  "search_logic": "MAR_2020_standard",
  "search_type": "uncertified",
  "debtor_name_query": "Acme Manufacturing LLC",
  "normalized_query": "ACMEMANUFACTURING",
  "searched_at": "2025-02-01T11:12:00Z",
  "result_count": 1,
  "certification_fee_paid": false,
  "data": [
    {"line_id": "sl_991", "file_number": "2024-0471834", "record_status": "active",
     "filed_at": "2024-11-18", "lapse_date": "2029-11-18", "secured_party": "First Lending Corp",
     "collateral_category": "equipment", "matching_name": "ACME MANUFACTURING"}
  ]
}
```

**Error envelope** (uniform object):
```json
{
  "error": {
    "code": "UCC_AMENDMENT_WINDOW",
    "message": "Continuation statement not within the 6-month period before lapse (UCC § 9-515(d)).",
    "subject_id": "2024-0471834",
    "details": {"allowed_from": "2029-05-18", "allowed_to": "2029-11-18", "attempted_on": "2029-12-01"}
  }
}
```
Other codes in the same shape: `UCC_LAPSED_RECORD`, `UCC_NOT_AUTHORIZED`, `UCC_TERMINATION_LATE`, `VALIDATION_ERROR`, `FEE_REQUIRED`, `DEBTOR_INACTIVE`, `NOT_FOUND`.