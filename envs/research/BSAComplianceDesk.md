1. **Direction**
A **Money Services Business BSA/AML ComplianceDesk**: the FinCEN Bank Secrecy Act compliance desk of a single licensed money services business (money transmitter/currency exchanger). It fills the banking-regulatory gap in the finance domain — every existing finance desk moves money or settles obligations, but none owns the anti-money-laundering reporting layer that a financial institution must operate over those same transactions: currency transaction reports (CTR), suspicious activity reports (SAR), 314(a) information sharing, monetary instrument logs, and OFAC sanctions screening, each on statutory clocks.

2. **Overview**
The desk is the BSA compliance officer's system of record for one MSB. It onboards **Customers** with CIP identity verification and CDD beneficial-ownership capture (31 CFR 1020/1022 and 1010.230). It records **CashTransactions** (cash in / cash out / cash purchase of monetary instruments), aggregates same-day same-customer cash activity, and files **CurrencyTransactionReports** (FinCEN Form 112) within 15 calendar days of the reportable transaction when the $10,000 threshold is crossed (31 CFR 1010.311). It logs cash purchases of monetary instruments between $3,000 and $10,000 into a retained **MonetaryInstrumentLog** (31 CFR 1010.415 / 1022.410). Its **MonitoringAlert** queue detects suspicious activity (structuring, rapid payouts, mismatch) and drives **SuspiciousActivityReports** (FinCEN Form 111) on the 30/60/90-day detection clocks (31 CFR 1022.320). It answers **314aRequest**s from FinCEN within the mandated period and adjudicates **OFACScreeningHit**s that block customers or transactions. All counter-party events (FinCEN confirmations, 314(a) transmittals, OFAC SDN list updates) arrive as updated records. The core lifecycle: onboard → transact → aggregate → report (CTR) or detect → decide → file (SAR) → retain, every dated obligation derived on demand against MSBProfile.today.

3. **Entities**
- **MSBProfile** (singleton seed; every clock reads it): `msb_id`, `msb_name`, `finCen_msb_registration_number`, `primary_state_license_id`, `record_retention_years` (5, per 31 CFR 1010.430), `ctr_filing_days` (15), `sar_detection_days` (30) / `sar_no_suspect_extension_days` (30) / `sar_ongoing_extension_days` (30), `monetary_instrument_log_min_usd` (3000), `monetary_instrument_log_max_usd` (10000), `ctr_threshold_usd` (10000), `travel_rule_threshold_usd` (3000), `ofac_screen_required` (true), `today`, `holiday_calendar`.
- **Customer**: the transacting counterparty. `customer_id`, `customer_type` (individual|legal_entity), `legal_name`, `dba_name`, `id_document_type`, `id_number_masked`, `id_expiry`, `address_country`, `tin_masked`, `cip_status` (not_verified|verified), `cip_verified_at`, `beneficial_ownership_captured` (bool, legal entities, 31 CFR 1010.230), `ofac_status` (pending|cleared|blocked), `ofac_cleared_at`, `status` (active|blocked|closed).
- **CashTransaction**: one cash movement. `cash_txn_id`, `customer_id`, `txn_type` (cash_in|cash_out|cash_purchase_monetary_instrument|foreign_exchange), `amount_usd`, `currency`, `effective_date`, `method`, `monetary_instrument_log_required` (bool), `travel_rule_required` (bool, ≥$3,000 transmittal, 31 CFR 1022.410), `ctr_eligible` (bool, aggregatable), `status` (recorded|aggregated|reported), `ctr_id`.
- **DailyAggregate**: computed same-day same-customer aggregation across currencies (31 CFR 1010.311). `aggregate_id`, `customer_id`, `aggregate_date`, `aggregate_amount_usd`, `transaction_ids`, `result` (below_threshold|ctr_required), `ctr_id`, `computed_at`.
- **CurrencyTransactionReport** (Form 112): `ctr_id`, `form_type` ("FinCEN FORM 112"), `customers` (nested: name/TIN/ID/address), `transaction_date`, `aggregate_amount_usd`, `multiple_transactions` (bool), `currency`, `transaction_type`, `status` (draft|filed), `due_date` (txn date +15 calendar days), `filed_at`, `bsa_id` (FinCEN confirmation), `filer_name`, `filer_id`.
- **MonetaryInstrumentLog**: cash sale of a monetary instrument (money order, traveler's check, cashier's check) $3,000–$10,000 (31 CFR 1022.410(b), must be retained 5 years, no filing). `mil_id`, `customer_id`, `instrument_type`, `instrument_serial_masked`, `amount_usd`, `purchase_date`, `payee_name`, `payee_address`, `retained_until`, `status` (logged).
- **MonitoringAlert**: a scenario-detected event requiring review. `alert_id`, `customer_id`, `scenario_code`, `trigger_summary`, `amount_usd`, `detected_date`, `status` (open|filed|cleared), `sar_id`, `reviewed_by`.
- **SuspiciousActivityReport** (Form 111): `sar_id`, `form_type` ("FinCEN FORM 111"), `filing_type` (initial|corrective|joint), `subject` (nested name/address/ID), `activity_types` (from Part V codes), `character_of_activity` (Part VI code), `amounts` (currency/amount/type), `transaction_date_range`, `narrative_text_ref`, `detection_date`, `status` (open|extended|filed), `filing_due_date` (detection +30), `extension_type` (none|no_suspect|ongoing), `extended_due_date` (detection +60 or +90), `filed_at`, `fincen_control_number`, `retained_until`.
- **314aRequest**: an inbound FinCEN information-sharing notice (31 CFR 1010.520). `request_id`, `fincen_notice_number`, `received_date`, `expedited` (bool, →24h response), `subject_keywords` (names/IDs), `status` (received|searched|responded), `response_due_at` (received +14 days standard; +24h expedited), `responded_at`, `response_summary`.
- **OFACScreeningHit**: a sanctions match on a customer or transaction. `hit_id`, `subject_type` (customer|cash_transaction), `subject_id`, `sdn_reference`, `sdn_name_masked`, `match_type` (exact|fuzzy_strong|fuzzy_weak), `status` (open|blocked|released), `decision_at`, `decision_by`.
- **Deadline**: derived dated-obligation inventory (never stored). `deadline_id`, `kind`, `subject_type`, `subject_id`, `obligation`, `basis_at`, `due_at`, `days_remaining`, `status`, `consequence`, `regulation`.
- **ReferenceTable**: shipped controlled vocabularies validated before writes (see §6).

4. **Tools**
- `get_msb_profile` — read the seed (today, thresholds, filing windows) that every derivation reads.
- `get_reference_data` — resolve enums: customer_types, cip_id_document_types, cip_statuses, txn_types, monitoring_scenario_codes, sar_activity_types, sar_character_codes, mil_instrument_types, ofac_match_types, ctr_statuses, sar_statuses, 314a_statuses, error_codes (from FinCEN Form 111/112 part codes).
- `list_customers` / `get_customer` — discover and inspect customers, OFAC status, CIP status (feeds create/verify/adjudicate).
- `create_customer` — onboard a customer; sets `cip_status=not_verified`, `ofac_status=pending`, firing an initial mandatory OFAC screen (31 CFR 1010.220/1022.210).
- `record_cip_verification` — verify identity documents at account opening (31 CFR 1022.210); sets `cip_status=verified`.
- `record_beneficial_ownership` — capture the 4 legal-entity beneficial owners for companies (31 CFR 1010.230).
- `record_cash_transaction` — post a cash in/out/purchase; computes `monetary_instrument_log_required`, `travel_rule_required`, and marks `ctr_eligible`.
- `list_cash_transactions` — the cash ledger by customer/date/amount.
- `compute_daily_aggregate` — run the same-day same-customer aggregation (31 CFR 1010.311) and return whether a CTR is required.
- `create_ctr` / `update_ctr` / `file_ctr` — draft, amend, and submit a Form 112; `file_ctr` posts the BSA ID and is due within 15 calendar days.
- `list_ctrs` / `get_ctr` — audit the CTR ledger; verify filing.
- `log_monetary_instrument` — record a $3,000–$10,000 cash monetary-instrument sale into the retained log (31 CFR 1022.410(b)).
- `list_monetary_instrument_logs` — retained-log read-back.
- `list_monitoring_alerts` / `review_monitoring_alert` — review a detected alert and either clear it or open a SAR (the SAR detection moment).
- `create_sar` / `extend_sar` / `file_sar` — open, extend (no-suspect +30 → 60d, ongoing +30 → 90d), and file a Form 111 within the detection clock (31 CFR 1022.320).
- `list_sars` / `get_sar` — SAR audit ledger.
- `receive_314a_request` / `respond_314a_request` — accept an inbound notice and return searched records within the statutory window (31 CFR 1010.520).
- `list_314a_requests` — the 314(a) response queue.
- `screen_for_ofac` — run a sanctions screen against a subject; creates a hit if a match exists.
- `adjudicate_ofac_hit` — block (freeze customer/transaction) or release a matched hit; a block sets `Customer.status=blocked`.
- `list_deadlines` — inventory every derived obligation (CTR due, SAR due, 314(a) due, OFAC hit aging, log retention) against today.
- `check_compliance` — audit gate sweeping CTR/SAR/314(a)/OFAC/retention completeness with citations.

_Representative source ops excluded as peripheral/redundant:_ MSB registration amendments (FinCEN Form 8850 re-submittal) and state license renewal — these are outside the transactional reporting lifecycle; thin per-object getters merged into list calls return full detail; OFAC list administration is rolled into `screen_for_ofac`/`adjudicate_ofac_hit`.

5. **State & Rules**
- **Customer lifecycle**: `active` → `blocked` (on OFAC block) → `closed`. Onboarding requires `record_cip_verification` after `create_customer`; legal entities require `record_beneficial_ownership` before high-value aggregation. A mandatory `screen_for_ofac` runs at onboarding and on each `record_cash_transaction`; an open exact/strong hit must be adjudicated before further transactions.
- **Cash transaction / CTR aggregation**: multiple cash transactions by or for the same person aggregating to over $10,000 in one business day must be reported as a single CTR (31 CFR 1010.311). A single transaction ≥ $10,000 also requires one. Aggregation is computed from same-customer records on a business date across currencies (converted to USD). `compute_daily_aggregate` returns `ctr_required` when the $10,000 threshold is exceeded.
- **CTR filing clock**: Form 112 must be filed within **15 calendar days** after the day the reportable transaction occurred (31 CFR 1010.306/1010.311). Failure → a `ctr_overdue` deadline with the statutory (civil) penalty consequence. A CTR may be amended before filing; filing is terminal and returns a FinCEN BSA ID.
- **Monetary instrument log**: cash sales of monetary instruments **$3,000–$10,000** must be logged (31 CFR 1022.410(b)); records retained **5 years** (31 CFR 1010.430). Sales ≥ $10,000 route into the CTR path, not the log.
- **Travel rule / transmittal records**: transmittals of funds **≥ $3,000** must capture originator/beneficiary info (31 CFR 1022.410 / 1010.410(e)); a retention-only duty.
- **SAR detection & filing clock**: a SAR must be filed **within 30 calendar days** of the initial detection of the suspicious activity (31 CFR 1022.320). If no suspect is identified at detection, filing may be extended an additional **30 days** (→60 total); for ongoing criminal activity needing continued investigation, FinCEN may grant a further **30-day extension** (→90 total). After filing, the SAR and its supporting records are retained **5 years**. A filed SAR cannot be withdrawn. Multiple related transactions may be covered in one SAR; a `filing_type=corrective` SAR corrects a prior submission.
- **314(a) clock**: the institution must search its records and transmit a single consolidated response **within 14 days** of the date the 314(a) notice is served; where the notice is marked expedited, response is due **within 24 hours** (31 CFR 1010.520). Response may note "no records found."
- **OFAC screening**: each customer and cash transaction is screened against the shipped SDN reference list; an exact or strong-fuzzy match opens a `hit` that must be adjudicated. A `blocked` decision freezes the customer (status=blocked) and any pending transaction; a `released` decision permits the transaction. Blocked customers are excluded from new transactions.
- **CIP/CDD**: customer identity documented at account opening (31 CFR 1022.210); legal-entity beneficial ownership captured per 31 CFR 1010.230.
- **Retention**: all reports, logs, and supporting records retained 5 years from the record date (31 CFR 1010.430), surfaced as `retained_until` deadlines.

6. **Reference Data**
- **monitoring_scenario_codes** (`scenario_code`, description, typical_trigger): `STRUCT_AVOIDANCE` (multiple sub-threshold cash ins), `RAPID_PAYOUT` (cash in then swift out), `FOREIGN_EXCHANGE_ROUND_TRIP`, `RAPID_CDD_CHANGE`, `GEO_RISK`, `HIGH_RISK_OCCUPATION`, `AMOUNT_MISMATCH`, `PEER_TO_PEER_CONCENTRATION`, `TRAVEL_RULE_NONCOMPLIANCE`, `SANCTIONED_JURISDICTION_LINK`.
- **sar_activity_types** (FinCEN Form 111 Part V): `FRAUD`, `MONEY_LAUNDERING`, `TERRORIST_FINANCING`, `STRUCTURING`, `IDENTITY_THEFT`, `ELDER_FINANCIAL_EXPLOITATION`, `UNLICENSED_MONEY_SERVICES`, `BULK_CASH_SMUGGLING`, `CYBER_EVENT`, `OTHER`.
- **sar_character_codes** (Part VI): `SUSPICIOUS`, `CONCEALMENT`, `EVASION`, `DECEPTION`, `FICTITIOUS`, `FRAUD`, `TERRORIST_FINANCING`, `MONEY_LAUNDERING`, `OTHER`.
- **mil_instrument_types**: `MONEY_ORDER`, `TRAVELERS_CHECK`, `CASHIERS_CHECK`, `FOREIGN_DRAFT`, `OFFICIAL_BANK_CHECK`.
- **cip_id_document_types**: `DL`, `PASSPORT`, `STATE_ID`, `ALIEN_REGISTRATION`, `OTHER_GOVT_ISSUED`.
- **ctr_transaction_types**: `DEPOSIT`, `WITHDRAWAL`, `CASH_PURCHASE`, `EXCHANGE`, `PAYMENT`, `OTHER`.
- **ofac_match_types**: `exact`, `fuzzy_strong`, `fuzzy_weak`.
- **ofac_sdn_seeds** (shipped reference list, fictional): `AL_BASSAM_TRADING`, `NORD_STREAM_FINANCE`, `HADIYAT_AL_IKHLAS`, `DAR_AL_HIKMA`, `JAMAL_KHAN_IMPORT`, `BLUEHARBOR_ASSETMGMT`, `QATAR_AL_AHLI_BANK`, `IRIS_SHIPPING_LTD`, `GLOBAL_RELIEF_NETWORK`, `SUDAN_MERCANTILE`, `VOSTOK_DYNAMICS`, `MANSOUR_AL_RAHMAN`, `YEMENI_COMMERCE_HOUSE`, `CRESTLINE_FINANCIAL`, `PACIFIC_ORION_TRADING`, `GOLDENMORNING_EXCHANGE`.
- **usd_currency_iso**: `USD`, `EUR`, `GBP`, `CAD`, `MXN`, `CNY`, `JPY`, `AED`, `SAR`, `KWD`, `NGN`, `KES`, `TRY`, `INR`.
- **error_codes**: `CUSTOMER_BLOCKED`, `CIP_NOT_VERIFIED`, `BENEFICIAL_OWNERSHIP_REQUIRED`, `OFAC_OPEN_HIT`, `AGGREGATION_TOO_LOW`, `SAR_ALREADY_FILED`, `CTR_ALREADY_FILED`, `SAR_OUTSIDE_EXTENSION`.

7. **Response Examples**
Success body — `file_ctr` (filed Form 112 reactor):
```json
{
  "object": "currency_transaction_report",
  "ctr_id": "ctr_19f3b2c8417a",
  "form_type": "FinCEN FORM 112",
  "bsa_id": "B0000FINCEN123456",
  "status": "filed",
  "multiple_transactions": true,
  "transaction_date": "2030-03-04",
  "aggregate_amount_usd": 12500.00,
  "currency": "USD",
  "customers": [
    {"name": "ALFARO DISTRIBUTORS LLC", "tin_masked": "***-*-4421", "id_type": "STATE_ID"}
  ],
  "due_date": "2030-03-19",
  "filed_at": "2030-03-12",
  "retained_until": "2035-03-12"
}
```
List/pagination envelope — `list_sars`:
```json
{
  "object": "list",
  "data": [
    {"sar_id": "sar_aa11", "status": "open", "filing_due_date": "2030-04-01",
     "activity_types": ["STRUCTURING"], "subject_name_masked": "M. ALFARO",
     "amount_usd": 48500.00, "detection_date": "2030-03-02"}
  ],
  "has_more": true,
  "next_cursor": "sar_zz99",
  "total_count": 12
}
```
Error envelope — `record_cash_transaction` on a blocked customer:
```json
{
  "error": {
    "object": "error",
    "code": "CUSTOMER_BLOCKED",
    "message": "Customer cu_2231 is under an OFAC block (hit ofac_hit_77); no cash transaction may be recorded.",
    "field": "customer_id",
    "regulation": "31 CFR 1010.220 / 1010.311",
    "request_id": "req_8c1f"
  }
}
```
Verification body — `get_ctr` and `list_deadlines` return the derived obligation rows, e.g. `{"deadline_id","kind":"ctr_filing","subject_type":"currency_transaction_report","subject_id":"ctr_19f3b2c8417a","basis_at":"2030-03-04","due_at":"2030-03-19","days_remaining":7,"status":"pending","consequence":"BSA civil penalty","regulation":"31 CFR 1010.306"}`, in the same snake_case envelope as the rest of the desk.

**Authoritative sources relied upon:** the Bank Secrecy Act implementing regulations at 31 CFR Chapter X (FinCEN), specifically §§ 1010.220, 1010.230, 1010.306, 1010.311, 1010.415, 1010.430, 1010.520, 1022.210, 1022.320, 1022.410, and 1010.410(e); and the FinCEN Form 111 (Suspicious Activity Report) and FinCEN Form 112 (Currency Transaction Report) instructions and Part V/VI activity/character code lists. All thresholds, filing windows, extension rules, and retention periods are taken from these sources.