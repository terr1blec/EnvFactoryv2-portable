1. **Direction** — **SecEdgarReportingDesk**: the Exchange Act / Securities Act disclosure-filing desk of a single U.S. public reporting company, reproducing the SEC's EDGAR submission pipeline (EDGAR Filer Manual Vol I & II) and the periodic-, current-, Section 16-, and proxy-reporting deadlines of the Exchange Act and Reg. S-K. It fills the gap on the *issuer* side of the capital markets: where BrokerageTradeSettlementDesk and BrokerageTradingSettlementDesk cover a broker-dealer trading and settling client positions, and CorporateTreasuryPaymentsDesk covers internal cash movement, no existing environment models a public company preparing and filing documents into EDGAR and keeping its disclosure calendar. Every workflow completes self-contained; the SEC, insiders, and transfer agent are records in desk state.

2. **Overview** — One operating public company (the registrant) must keep its disclosure obligations to the SEC. The desk owns: (a) the **periodic reporting** cycle — Form 10-Q and Form 10-K with deadlines keyed to fiscal period end and scaled by the company's filer category (large accelerated / accelerated / non-accelerated / smaller reporting company); (b) **current reporting** — Form 8-K filed within **4 business days** of a triggering event, driven by an inbound corporate-event feed (item codes 1.01–9.01, some *filed*, some *furnished*); (c) **Section 16 beneficial ownership reporting** — Form 3 (10 days), Form 4 (**2 business days**), and Form 5 for officers/directors/10% holders and their insider transactions; (d) **proxy disclosure** — the definitive proxy statement (DEF 14A) filed before the dissemination date, which itself must be ≥10 days before the shareholder meeting; and (e) **beneficial ownership aggregation** — Schedule 13G filings. The **Filing** is the aggregate root: a submission package (form type, period or event, documents, filer category, fee) that moves draft → ready → submitted → accepted (returns an **accession number**) → filed, or rejected (returns an EDGAR error that must be corrected and resubmitted); amendments (10-K/A, 8-K/A) are their own filings linked to a parent. Every obligation is recomputed on demand against ReportingProfile.today, and the desk ships the controlled vocabularies (submission-type codes, 8-K item codes, filer categories, fee rate, exchanges, insiders) it validates against.

3. **Entities**

- **ReportingProfile** — seed identity and policy configuration; every deadline, filer-category scaling, and fee computation reads from it. Fields: `desk_id`, `company_name`, `cik` (`"0000320193"`, 10-digit EDGAR CIK), `ticker`, `exchange` (NYSE|NASDAQ), `sic_code`, `filer_category` (large_accelerated|accelerated|non_accelerated|smaller_reporting_company), `fiscal_year_end` (e.g. `"12-31"`), `public_float_usd`, `registration_fee_rate_usd` (per $1,000,000, Securities Act §6(b)), `policy_windows` (10-K/10-Q/Section-16/8-K/proxy day counts per category), `today`. *(source: EDGAR Filer Manual; Reg. S-K timing; SEC §6(b) fee-rate advisories)*
- **Insider** — an officer, director, or >10% beneficial owner subject to Section 16. Fields: `insider_id`, `name`, `cik`, `role` (director|officer|ten_percent_holder|officer_and_director|director_by_deputization), `officer_title`, `form_3_due_date`, `form_3_filed`, `is_section_16`, `is_institutional_10pct`, `signing_authority`, `status`. *(source: Form 3/4/5 General Instructions; Exchange Act §16)*
- **CorporateEvent** — the inbound feed of things that obligate filing; the counterparty record that opens 8-K items and/or insider Form 4 obligations. Fields: `event_id`, `event_type`, `triggered_at`, `description`, `reported_items` (list of 8-K item codes), `insider_ids[]`, `material_amount_usd`, `furnished_only` (bool), `obligation_status`, `created_at`. *(source: Form 8-K General Instruction & Item 5.01–9.01 events)*
- **InsiderTransaction** — one trade/option exercise/gift by an insider that triggers a Form 4. Fields: `txn_id`, `insider_id`, `execution_date`, `settlement_date`, `security_title`, `transaction_code` (P purchase, S sale, G gift, M option exercise, A grant, J other, etc.), `shares`, `price_per_share`, `is_derivative`, `is_10b5_1`, `discretionary`, `form_4_due_at`, `form_4_obligation_status`. *(source: Form 4 transaction codes and types)*
- **Filing** — the aggregate root; one EDGAR submission package and its state machine. Fields: `filing_id`, `accession_number` (nullable until accepted; format `0000320193-26-000087`), `submission_type` (10-K, 10-K/A, 10-Q, 10-Q/A, 8-K, 8-K/A, DEF 14A, SC 13G, 3, 4, 5, S-8, S-4), `form_type` (derived base), `fiscal_period` (e.g. `FY2025`, `Q2-2026`), `event_items[]` (8-K item codes), `report_period_end`, `filer_category`, `documents[]`, `fee` (computed for fee-bearing types), `is_amendment_of` (parent filing_id), `amendment_number`, `submitted_at`, `accepted_at`, `filed_at`, `status` (draft|ready|submitted|accepted|rejected|filed), `edgar_status`, `error_code`, `error_message`, `dispatch_mode` (test|live), `created_at`, `updated_at`. *(source: EDGAR submission lifecycle, Filer Manual Vol II)*
- **FilingDocument** — one attached document in the submission. Fields: `document_id`, `filing_id`, `doc_name` (e.g. `k2101.htm`, `ex101.htm`), `document_type` (e.g. `8-K`, `EX-10.1`, `EX-101.INS`), `format` (html|ascii|ixbrl|xml), `size_bytes`, `is_signed`, `is_xbrl`, `sha256`, `status`. *(source: EDGAR submission document types and naming conventions)*
- **Fee** — computed registration fee ("shell" info) for fee-bearing submissions under the Securities Act / §14. Fields: `fee_id`, `filing_id`, `submission_type`, `proposed_max_aggregate_offering_price_usd`, `fee_rate_usd`, `fee_total_usd`, `fee_table` (per tranche), `computed_at`. *(source: SEC filing fee rate advisories; EDGAR Form 6113 fee logic)*
- **AccessionConfirmation** — the EDGAR acceptance payload returned on an accepted submission. Fields: `confirm_id`, `filing_id`, `accession_number`, `edgar_status`, `acceptance_datetime`, `returned_filer_cik`, `document_errors[]`. *(source: EDGAR filed-submission confirmation)*
- **SubmissionRejection** — EDGAR's refusal payload, driving the recovery path. Fields: `rejection_id`, `filing_id`, `error_code`, `error_message`, `error_category` (header|document-format|fee|xbrl-validation|sequencing), `rejected_at`, `correction_required`. *(source: EDGAR submission error/return mechanism)*
- **ShareholderMeeting** — proxy context that anchors the DEF 14A duty. Fields: `meeting_id`, `meeting_date`, `record_date`, `dissemination_date` (derived ≥10 days before meeting), `def_14a_filed`, `meeting_type`, `voting_items[]`. *(source: Proxy Rules, 17 CFR, and proxy rules under §14)*
- **Deadline** — derived obligation inventory; never stored, recomputed on demand against ReportingProfile.today. Fields: `deadline_id`, `kind` (10-Q|10-K|8-K|form_3|form_4|form_5|def_14a|sc_13g), `subject_type`, `subject_id`, `basis_date`, `due_at`, `days_remaining`, `status`, `consequence`, `regulation_citation`.
- **FilingEvent** — append-only audit ledger for every transition. Fields: `event_id`, `filing_id`, `type`, `origin`, `created_at`, `payload_ref`.
- **ReferenceTable** — shipped controlled vocabularies used to discover valid inputs before writes. Fields: `table`, `total_results`, `items`.

4. **Tools** — every tool serves a core lifecycle step; getters are limited to queue and verification reads. Source operations excluded as redundant/peripheral: the DRS (draft registration statement) path and full S-1 IPO registration (out of steady-state scope), Form 144 (no statutory window), the XBRL validation deep-dive (represented as an error category), EDGAR full-text search, and company-facts API reads (projection only).

- **get_reporting_profile** — precondition: return ReportingProfile (CIK, filer category, windows, fee rate, today). Params: none. Returns profile.
- **get_reference_data** — discover valid inputs (submission_type, 8-K item codes, transaction codes, filer categories, document formats, error categories, exchanges, fee rate). Params: `table`. Returns ReferenceTable.
- **list_obligations** — the disclosure calendar: what is due next by kind (10-Q, 10-K, open 8-K items, unfiled Form 3/4/5, SC 13G, proxy), with due dates. Params: `kind`, `horizon_days`, `include_overdue`, `insider_id`. Returns deadline rows.
- **list_insiders / get_insider** — queue and detail for Section 16 filers; discover `insider_id`. Params: `role`, `status`, `form_3_pending_only` / `insider_id`.
- **record_insider** — onboard an officer/director/10% holder; sets the Form 3 due date (+10 calendar days) and the initial Form 5 eligibility. Params: `name`, `role`, `officer_title`, `became_insider_date`, `is_section_16`, `is_institutional_10pct`. Returns Insider.
- **record_insider_transaction** — register a trade/option event that opens a Form 4 obligation (**due within 2 business days** of execution); also marks the insider's Form 3 as satisfied if theirs. Params: `insider_id`, `execution_date`, `security_title`, `transaction_code`, `shares`, `price_per_share`, `is_derivative`, `is_10b5_1`, `discretionary`. Returns InsiderTransaction with derived `form_4_due_at`.
- **list_corporate_events / record_corporate_event** — read the inbound the-feed and register a triggering event that opens 8-K item obligations. `list` params: `event_type`, `obligation_status`. `record` params: `event_type`, `triggered_at`, `description`, `reported_items[]`, `material_amount_usd`, `furnished_only`. Returns CorporateEvent.
- **prepare_filing** — open a draft Filing for a chosen submission_type (10-Q/10-K from the calendar, 8-K from open event items, or a Section 16 / SC 13G form), auto-deriving the form_type, fiscal_period, event_items, and fee basis where applicable. Params: `submission_type`, `fiscal_period`, `event_items[]`, `insider_id` (for 3/4/5), `report_period_end`, `dispatch_mode` (default `test`). Returns Filing in `draft`.
- **add_filing_document** — attach the disclosure document(s). Params: `filing_id`, `doc_name`, `document_type`, `format`, `content_ref`, `is_signed`, `is_xbrl`. Returns updated documents list.
- **compute_filing_fee** — compute the registration fee for fee-bearing submissions (S-8, S-4, DEF 14A with fee) = proposed max aggregate offering price × fee rate; also produces the exhibit fee table. Params: `filing_id`, `proposed_max_aggregate_offering_price_usd`, `fee_transition_effective_from`. Returns Fee.
- **submit_filing** — send the submission to EDGAR (test then live). Validates the package (header document, sequence, fee where required, doc formats); on success returns the **AccessionConfirmation** (accession_number, status `FILED`) and moves the Filing to `filed`; on failure returns a **SubmissionRejection** and moves it to `rejected`. Params: `filing_id`, `dispatch_mode`. Returns confirmation or rejection.
- **respond_to_submission_rejection** — the recovery path: fix the EDGAR error (re-add document, recompute fee, correct format) and resubmit; clears the prior error and re-runs submit. Params: `filing_id`, `correction`, `add_documents[]`, `recompute_fee`. Returns Filing and re-derived acceptance/rejection.
- **file_amendment** — create and submit an amendment filing (10-K/A, 10-Q/A, 8-K/A) linked to the parent, with its own accession number; used to correct a filed report. Params: `parent_filing_id`, `submission_type`, `amendment_number`, `documents[]`, `reason`. Returns the amendment Filing.
- **file_proxy_statement** — prepare and submit DEF 14A and bind the shareholder-meeting clock; enforces dissemination ≥10 days before meeting and filing at or before dissemination. Params: `meeting_id`, `documents[]`, `submission_date`. Returns Filing + derived deadline.
- **list_filings / get_filing** — the filing cabinet; verify every mutation. `list` params: `submission_type`, `status`, `fiscal_period`, `date_from`, `date_to`, `page`. `get` params: `filing_id`, `accession_number`. Returns filings / one Filing with documents, fee, confirmation, rejection nested.
- **list_deadlines** — recompute the whole obligation inventory against ReportingProfile.today (10-Q/10-K/8-K/Section 16/proxy/13G), for the desk or one subject. Params: `kind`, `subject_id`, `horizon_days`, `include_overdue`.
- **check_compliance** — audit gate: prove every open 8-K item, Form 3/4/5, 10-Q/10-K, SC 13G, and proxy obligation is either filed or not yet due, and that filed reports carry accepted accession numbers. Params: `fiscal_year`, `horizon_days`.

5. **State & Rules**

- **Filing lifecycle** (EDGAR submission): `draft` → `ready` → `submitted` → `accepted`/`rejected`; an accepted submission whose accession_number is returned is **`filed`** (terminal). A `rejected` filing must pass through `respond_to_submission_rejection` (→ `corrected`) and be resubmitted before it can become `filed`; its obligation is **not** discharged while rejected. Amendments (`file_amendment`) are independent filings whose parent remains filed; they carry their own accession number and the `-A` submission type.
- **Periodic deadlines** (Reg. S-K timing, scaled by filer category, measured from fiscal period end): **10-K** due 60 days after FYE (large accelerated), 75 days (accelerated), 90 days (non-accelerated / smaller reporting); **10-Q** due 40 days after quarter end (large accelerated / accelerated), 45 days (non-accelerated / SRC). The current-quarter 10-Q is based on the quarter most recently ended, and a 10-Q seasonal report must also be filed for the fourth quarter inside the 10-K (not separately). A filing is **late** if the accepted accession_number is not returned by 5:30 p.m. ET on the due date.
- **Current reporting** (Form 8-K, General Instructions): most reportable events must be **filed within 4 business days** (items 1.01–3.02, 4.02, 5.02–5.08, etc.); certain items are **furnished, not filed** (2.02 results of operations — within one business day is the distribution, but the 8-K is still within 4 business days; 7.01). Each `CorporateEvent` maps to item codes; the obligation becomes due 4 business days after `triggered_at`.
- **Section 16** (Exchange Act §16; Form 3/4/5): Form 3 due **10 calendar days** after becoming an officer/director/10% holder; Form 4 due **2 business days** after each transaction (with a 3-business-day extension for *de minimis* scheduled 10b5-1 transactions that are reported late); Form 5 due 45 days after FYE for annual/year-end aggregated reporting. An insider who files Form 3 first and has no reportable transactions in a year may need Form 5.
- **Proxy** (definitive proxy statement, DEF 14A): the dissemination date must be **≥10 calendar days** before the shareholder meeting; the DEF 14A must be **filed with EDGAR at or before** the dissemination date.
- **Schedule 13G**: a >5% beneficial owner files an annual SC 13G **within 45 days** after each calendar year end (or an initial 13G within 10 days after crossing 5% if using the 13D-track); represented as an annual calendar obligation for the listed holder.
- **Fee rule**: Securities Act and §14 fee-bearing submissions (e.g., S-8, S-4, DEF 14A carrying a fee) require a computed registration fee = proposed_max_aggregate_offering_price × `registration_fee_rate_usd` (the §6(b) rate, re-set by the SEC twice a year); a fee-bearing submission submitted without a fee or with an understated amount is rejected by EDGAR.
- **Accession-number rule**: an accepted submission receives an accession number in EDGAR form `0000320193-26-000087` (10-digit CIK – 2-digit year – 6-digit sequence); no Filing is `filed` without one, and `check_compliance` rejects a report whose obligation is open but whose latest filing has no accepted accession_number.
- **Cross-entity rules**: an 8-K item 5.02 (departure/appointment of director or principal officer) simultaneously generates a Form 3/4 obligation for a new insider; an officer departure also creates a Form 4 for the departing officer's holdings if any. A periodic 10-Q/10-K is blocked from `ready` if the preceding report for the same period is still open/unfiled. A proxy filing cannot be a `filed` status before the meeting date.

6. **Reference Data** (10–20 realistic entries each; shipped via `get_reference_data`)

- `submission_type` (form status codes): 10-K, 10-K/A, 10-Q, 10-Q/A, 8-K, 8-K/A, DEF 14A, SC 13G, 3, 4, 5, S-8, S-4, 424B3, 144 (each with `is_fee_bearing` and `section`).
- `eightk_item` (8-K item codes with filed/furnished and subject): 1.01 (material agreement, filed), 1.02 (termination of material agreement, filed), 1.03 (bankruptcy/receivership, filed), 2.01 (completion of acquisition/divestiture, filed), 2.02 (results of operations, furnished), 2.03 (creation of direct financial obligation, filed), 2.04 (triggering events accelerating obligations, filed), 3.01 (delisting notice, filed), 4.01 (accountant change, filed), 4.02 (non-reliance on financial statements, filed), 5.02 (departure/appointment of officers/directors, filed), 5.03 (charter/by-law amendment, filed), 5.05 (code of ethics amendment, filed), 5.07 (shareholder meeting/absent voting, filed), 7.01 (furnished regulation FD disclosure), 9.01 (financial statements/exhibits, filed).
- `filer_category` (public-float scalars and deadlines): large_accelerated (float ≥ $700M; 10-K 60 / 10-Q 40), accelerated (float $75M–$700M; 10-K 75 / 10-Q 40), non_accelerated (float < $75M; 10-K 90 / 10-Q 45), smaller_reporting_company (≤$250M float or ≤$100M revenue + SRC float test; 10-K 90 / 10-Q 45).
- `insider_transaction_code` (Form 4 transaction codes): P purchase, S sale, G gift, A grant/other acquisition, M option exercise, X option exercise out-of-money, D disposition, F payment of exercise price, C conversion, L small acquisition, J other, W disposition by will.
- `document_format` (EDGAR formats): html, ascii (plain text), ixbrl (inline XBRL), xml (exhibit XBRL), pdf (exhibits only, not cover).
- `edgar_error_category`: header (invalid accession/filer field), document_format (non-EDGAR-compliant HTML/cover formatting), fee (missing/understated registration fee), xbrl_validation (inline XBRL/XBRL exhibit errors), sequencing (documents out of required order).
- `exchange`: NYSE, NASDAQ (each drives no separate deadline but is a header field and the SRC/float linkage).
- `deadline_kind`: 10-Q, 10-K, 8-K, form_3, form_4, form_5, def_14a, sc_13g.
- `registration_fee_rate` (the §6(b) rate per $1,000,000, re-set bi-annually): entry `effective_from`, `rate_per_million_usd` (e.g., 147.60, 148.00).

7. **Response Examples** — in EDGAR's own conventions (field names, casing, nesting, ID formats, date/time, money units, status values).

**Success / acceptance (submit_filing → AccessionConfirmation):**
```json
{
  "filing_id": "fil_000123",
  "accession_number": "0000320193-26-000087",
  "submission_type": "8-K",
  "company_name": "Acme Corporation",
  "cik": "0000320193",
  "filing_date": "2026-05-14",
  "fiscal_period": "Q1-2026",
  "event_items": ["2.02", "5.02", "9.01"],
  "filed": true,
  "edgar_status": "FILED",
  "acceptance_datetime": "2026-05-14T16:22:41Z",
  "documents": [
    {"doc_name": "k2102.htm", "document_type": "8-K", "format": "html", "size_bytes": 41230},
    {"doc_name": "k2102ex991.htm", "document_type": "EX-99.1", "format": "html", "size_bytes": 8902}
  ]
}
```

**Rejection / error (submit_filing → SubmissionRejection):**
```json
{
  "filing_id": "fil_000124",
  "submission_type": "8-K",
  "status": "REJECTED",
  "accession_number": null,
  "filed": false,
  "error_code": "DOC-FMT-001",
  "error_category": "document_format",
  "error_message": "Submission is invalid because the 8-K cover document is not in EDGAR-compliant HTML; correct the header format and resubmit.",
  "rejected_at": "2026-05-14T16:41:09Z"
}
```

**List / queue (list_filings or list_obligations):**
```json
{
  "filings": [
    {"form_type": "10-Q", "company_name": "Acme Corporation", "cik": "0000320193",
     "fiscal_period": "Q2-2026", "filing_date": "2026-08-12", "accession_number": "0000320193-26-000045", "status": "FILED"},
    {"form_type": "8-K", "company_name": "Acme Corporation", "cik": "0000320193",
     "fiscal_period": "Q2-2026", "event_items": ["5.02"], "status": "DRAFT"},
    {"form_type": "4", "company_name": "Jane R. Director", "cik": "0001451209",
     "fiscal_period": "Q2-2026", "insider": {"insider_id": "ins_0001", "role": "director"}, "status": "REJECTED", "error_code": "FEE-002"}
  ],
  "total_results": 14,
  "page": 1
}
```

**Deadline inventory (list_deadlines):**
```json
{
  "deadlines": [
    {"deadline_id": "dl_0001", "kind": "10-Q", "subject_type": "filing", "subject_id": "fil_000118",
     "fiscal_period": "Q3-2026", "basis_date": "2026-09-30", "due_at": "2026-11-16", "days_remaining": 30,
     "status": "open", "consequence": "late-filed if not EDGAR-accepted by 5:30 p.m. ET on due date", "regulation_citation": "Reg. S-K / Form 10-Q Instruction"},
    {"deadline_id": "dl_0007", "kind": "form_4", "subject_type": "insider_transaction", "subject_id": "txn_0009",
     "insider": "ins_0001", "transaction_code": "S", "basis_date": "2026-10-01", "due_at": "2026-10-05",
     "days_remaining": 2, "status": "open", "consequence": "Exchange Act §16(b) liability if Form 4 not accepted within 2 business days", "regulation_citation": "Exchange Act §16(a)"}
  ],
  "total_results": 21
}
```

*Authoritative sources relied on:* the SEC EDGAR Filer Manual (Vol I and Vol II) for the submission pipeline, document-type/naming rules, and acceptance/rejection and accession-number conventions; the General Instructions to Forms 10-K, 10-Q, and 8-K and Reg. S-K for periodic and current-reporting timing scaled by filer category; Form 3/4/5 General Instructions and Exchange Act §16 for beneficial-ownership deadlines and transaction codes; Form DEF 14A and the proxy rules for the ≥10-day dissemination and filing-before-dissemination rule; Schedule 13G General Instruction C for the 45-day annual window; and SEC §6(b) filing-fee-rate advisories for the registration fee computation.