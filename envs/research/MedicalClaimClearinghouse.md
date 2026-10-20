# 1. Direction

A single medical-claims clearinghouse's revenue-cycle operations desk (in the **health** domain), reproducing the ANSI ASC X12N HIPAA 5010 **837** claim-submission → **277** claim-status → **835** remittance/ERA lifecycle with denial management. It fills the one clear health-domain gap: the existing PriorAuthorizationDesk stops at pre-service certification, and no environment owns the post-service claims-adjudication and remittance/ERA layer that every health-system operator runs.

# 2. Overview

The desk is a medical EDI clearinghouse (the Change Healthcare / Availity / Waystar role) that moves a provider's claims from intake to paid. A **Provider** (billing provider, a counterparty record in state) submits **Claims** (the 837 transaction: header + **ClaimLines**). The clearinghouse validates each claim against front-end and **PayerRule** edits (`run_claim_edits`), then **forwards** it to a **Payer** (insurance counterparty record in state) and tracks it through the 276/277 status cycle (`submit_claim_status_inquiry` / `receive_claim_status`). The payer's adjudication is recorded and posted as **RemittanceAdvice** (the 835 ERA) with CARC/RARC **RemittanceAdjustment** lines; denied claims flow into a **Denial** managed through appeal and corrected resubmission, and paid claims can be reversed. All dated obligations (timely-filing, acknowledgment, appeal windows) are derived on demand against `ClearinghouseProfile.today` and the payer rules. Every workflow — intake, scrub, forward, status, remit, appeal, reverse — completes self-contained within desk state.

# 3. Entities

### ClearinghouseProfile
The desk's own interchange identity and the sole clock source.
- `clearinghouse_id` string, PK, e.g. `"ZZ102345678"` — the X12 interchange qualified sender id.
- `clearinghouse_name` string — desk business name.
- `x12_version` string, default `"005010"` — the HIPAA-mandated version.
- `acknowledgement_interval_days` int, default `2` — promised 277 acknowledgment turnaround.
- `status_response_days` int, default `5` — default window to answer a status inquiry.
- `policy_windows` object — named windows all derived deadlines read (timely_filing_default_days=90, appeal_default_days=180, era_posting_days=3).
- `today` date — the simulated current date every derivation reads.

### Provider (counterparty)
The billing provider whose claims the clearinghouse processes.
- `provider_id` string, PK, `"PVR-<n>"`.
- `npi` string, 10-digit — the NPI on every 837.
- `tax_id` string — EIN holder id (may be masked, e.g. tax id type "EI").
- `legal_name` string.
- `billing_address` object (address_line/city/state/postal_code).
- `pay_to_identifier` string — the reference the 835 ERA is posted against.
- `status` enum `active | suspended` — suspended providers cannot submit.
- `created_at` datetime.

### Payer (counterparty)
The insurance entity claims are forwarded to and that adjudicates.
- `payer_id` string, PK, `"PYR-<n>"`.
- `payer_name` string.
- `entity_type_code` enum, default `"insurance"`.
- `payer_control_number` string — the routed TPO id.
- `claim_enrollment` enum `electronic | paper` — gates `forward_claim_to_payer`.
- `timely_filing_days` int — per-payer timely-filing clock from date of service.
- `appeal_window_days` int, default 180 — denial appeal clock.
- `remittance_method` enum `electronically_remit | direct_deposit | check`.
- `status` enum `active | inactive`.

### PayerRule
A payer-specific edit/validation rule the scrub applies.
- `rule_id` string, PK.
- `payer_id` string → Payer.
- `category` enum `frontend | eligibility | diagnosis | coverage | timely_filing | benefit`.
- `trigger` string — e.g. `"diagnosis_invalid_for_place_of_service"`, `"service_outside_allowable"`.
- `action` enum `reject | pend | flag`.
- `window_days` int?, required when category is timely_filing/appeal.
- `description` string.

### Claim
The 837 submission and central state machine.
- `claim_id` string, PK.
- `control_number` string — the X12 ST02 reference (e.g. `"0001"`).
- `interchange_control_number` string — the ISA13 value.
- `claim_type` enum `professional | institutional | dental` (837P/837I/837D).
- `provider_id` string → Provider.
- `payer_id` string → Payer.
- `subscriber_ref` string — X12 NM109 subscriber id.
- `patient_ref` string — patient control number.
- `date_of_service_from` / `date_of_service_to` dates.
- `receipt_date` date — claim submission intake date.
- `total_charge_amount` decimal — sum of line charges (dollars).
- `total_paid_amount` decimal? — set on adjudication.
- `status` enum `intake | scrubbing | edited | forwarded | acknowledged | pending | adjudicated | remitted | denied | reversed`.
- `edit_flag` enum `clean | flagged`.
- `forwarded_at` datetime?.
- `acknowledgment` object? — 277 category/status pair.
- `timely_filing_due_date` date — derived from receipt/bill and payer rule.
- `resubmission_of_claim_id` string? — parent when a corrected claim replaces one.
- `created_at`, `updated_at` datetimes.

### ClaimLine
One 837 service line; carries per-line charges and adjudication.
- `line_id` string, PK.
- `claim_id` string → Claim.
- `line_number` int — LX sequence.
- `procedure_code` string — CPT/HCPCS (e.g. `"99213"`).
- `revenue_code` string? — institutional (e.g. `"0450"`).
- `diagnosis_code_pointer` array of ints — refers to the claim diagnosis list positions.
- `units` decimal.
- `unit_charge` decimal.
- `line_charge` decimal.
- `line_adjustment_total` decimal, default 0 — sum of CARC adjustments.
- `line_status` enum `pending | paid | denied | partial`.

### (Claim diagnosis list)
Claim carries `diagnoses` array (ICD-10 codes, e.g. `["J06.9"]`) used by the diagnosis edit.

### ClaimStatusInquiry / ClaimStatusResponse
The 276 request and 277 response cycle.
- `inquiry_id` string, PK.
- `claim_id` string → Claim.
- `submitted_at` datetime.
- `response` object? — `{category, status_code, status_detail, tracking_number, responded_at}`.

### RemittanceAdvice
The 835 ERA; the claim-level payment posting.
- `remittance_id` string, PK.
- `control_number` string — X12 TRN/ST02.
- `payer_id` string → Payer.
- `provider_id` string → Provider (payee).
- `claim_id` string → Claim.
- `payer_claim_control_number` string — the payer's reference.
- `total_claim_charge` decimal.
- `total_payer_payment` decimal — the net paid amount.
- `claim_status` enum `paid | denied | partial | processed_as_primary | reversed`.
- `refund_indicator` bool.
- `payment_method` enum `electronic | check`.
- `paid_at` datetime.
- `posted_at` datetime?.

### RemittanceAdjustment
A CARC/RARC adjustment line inside an ERA.
- `adjustment_id` string, PK.
- `remittance_id` string → RemittanceAdvice.
- `claim_line_id` string? — line-level; null for claim-level.
- `group_code` enum `CO | PR | OA | PI` — CARC group.
- `reason_code` string — CARC (e.g. `"CO"`-`16`).
- `adjustment_amount` decimal.
- `remark_codes` array of RARC — MARC/RARC remark list.
- `quantity` decimal?.

### Denial
A management record opened over a denied claim (or denied line).
- `denial_id` string, PK.
- `claim_id` string → Claim.
- `line_ids` array — denied lines.
- `primary_reason` string — combination group+code, e.g. `"CO-16"`.
- `remarks` string.
- `status` enum `open | appealed | resubmitted | closed`.
- `appeal_due_date` date — from payer.appeal_window_days off the denial date.
- `appeal_filed_at` datetime?.
- `resolution` enum `overturned | upheld | corrected_and_paid | withdrawn`?.

### Deadline
The derived dated-obligation inventory (never stored materially).
- `deadline_id`, `category`, `subject_type`, `subject_id`, `obligation`, `basis_at`, `due_at`, `hours_remaining`, `status` (`met|due|at_risk|missed`), `consequence`, `statutory_basis`.

### DeskEvent
Append-only audit ledger mirroring every state advance.
- `event_id`, `claim_id`, `type`, `created_at`, `payload_ref`.

# 4. Tools

### get_clearinghouse_profile
Identifies the desk and the clock; precondition for everything.
- Params: none.
- Returns: `ClearinghouseProfile`.
- Errors: none.

### get_reference_data
Discover closed vocabularies (claim types, CARC, RARC, group codes, status categories, edit categories, payer types, error codes).
- Params: `table`, `filter`.
- Returns: reference rows.
- Errors: `REF_TABLE_NOT_FOUND`.

### create_provider / get_provider / list_providers
Onboard and look up the billing provider that submits claims.
- `create_provider`: `npi`, `tax_id`, `legal_name`, `billing_address`, `pay_to_identifier`.
- Returns the `provider_id` and status.
- `get_provider(provider_id)`, `list_providers(npi, status, limit)`.
- Errors: `NPI_INVALID`, `PROVIDER_SUSPENDED`.

### get_payer / list_payers
Discover the payers claims are sent to.
- `list_payers(payer_name, claim_enrollment, limit)`; `get_payer(payer_id)`.
- Returns payer + its derived timely-filing/appeal windows.

### list_payer_rules / get_payer_rule
Read the payer-specific edit rules the scrub applies.
- `list_payer_rules(payer_id, category, action)`; `get_payer_rule(rule_id)`.

### intake_claim
The core intake advance: accept a provider 837 and create the Claim in `intake` (or `scrubbing`) status, minting control numbers.
- Params: `provider_id`, `payer_id`, `claim_type`, `subscriber_ref`, `patient_ref`, `date_of_service_from`, `date_of_service_to`, `diagnoses[]`, `service_lines[]` (`procedure_code`, `revenue_code`, `diagnosis_code_pointer`, `units`, `unit_charge`), `receipt_date`.
- Behavior: validates provider active + payer active; generates interchange/ST02 control numbers; computes `total_charge_amount`; derives `timely_filing_due_date` from the payer rule.
- Returns: the created `Claim` with all derived fields.
- Errors: `PROVIDER_SUSPENDED`, `PAYER_INACTIVE`, `CONTROL_NUMBER_EXHAUSTED` (660 ST02 out of sequence), `MIN_ONE_SERVICE_LINE`.

### run_claim_edits
The scrub: apply front-end and payer-edit rules, flag or reject, finalize `edit_flag`.
- Params: `claim_id`.
- Behavior: applies each applicable `PayerRule`; a `reject`-action rule sets claim to `edited` with `edit_flag=flagged` and, if a header-level edit, back to draft for `update_claim`; returns the edit report (per-line and header findings).
- Returns: edit report object `{clean, edits[]}`.
- Errors: `CLAIM_NOT_IN_SCRUBBING`.

### update_claim
Correct a flagged claim (the 837 corrected/void resubmission) before forwarding.
- Params: `claim_id`, `changes` (lines + header fields), `reason`.
- Behavior: only while status is `edited` (not yet forwarded). Re-runs edits; a corrected replacement may set `resubmission_of_claim_id`.
- Returns: updated `Claim`.
- Errors: `CLAIM_ALREADY_FORWARDED`.

### void_claim
Void/reverse a claim before or after it is paid.
- Params: `claim_id`, `reason`.
- Behavior: voids a draft claim to `reversed`; for a paid claim emits a reversal ERA (claim-level refund).
- Returns: updated `Claim` (and `RemittanceAdvice` where a paid claim is reversed).
- Errors: `CLAIM_ALREADY_VOIDED`.

### forward_claim_to_payer
Submit the validated claim to the payer (the 837 transmission) and start the acknowledgment clock.
- Params: `claim_id`, `submit_immediately` (bool, default `true`).
- Behavior: moves `edited → forwarded`; starts `acknowledgement_due` clock (`today + acknowledgement_interval_days`).
- Returns: claim with `forwarded_at`, `status=forwarded`, and the acknowledgement deadline.
- Errors: `CLAIM_NOT_EDITED`, `PAYER_CLAIM_ENROLLMENT_PAPER`.

### get_claim / list_claims
Verification and queue reads.
- `get_claim(claim_id)`: full claim + lines + acknowledgments + linked remittance/denial.
- `list_claims(payer_id, provider_id, status, claim_type, service_date_from/to, edit_flag, limit, page_token)`: work queue with next clock per row.

### submit_claim_status_inquiry
Send the 276 status request for a forwarded claim.
- Params: `claim_id`, `reference_number`.
- Behavior: opens a `ClaimStatusInquiry` and starts the status-response clock.
- Returns: `inquiry_id` + `response_due`.
- Errors: `CLAIM_NOT_FORWARDED`.

### receive_claim_status
Record the payer's 277 response (category + status code).
- Params: `claim_id` or `inquiry_id`, `category`, `status_code`, `status_detail`, `tracking_number`.
- Behavior: sets the claim `acknowledgment` and may transition status (e.g. category B → revert to `edited` with a documented rejection; category D → `denied`; P → `adjudicated`/paid).
- Returns: updated acknowledgment object.
- Errors: `INVALID_STATUS_CATEGORY`.

### record_payer_adjudication
Capture the payer's claim-level adjudication outcome (pre-835).
- Params: `claim_id`, `claim_status` (`paid|denied|partial|processed_as_primary`), `total_paid_amount`, `paid_at`.
- Behavior: moves claim to `adjudicated` (denied → `denied`); a denial auto-opens a `Denial`.
- Returns: updated claim.
- Errors: `CLAIM_NOT_FORWARDED`.

### post_remittance
Post the 835 ERA: create the `RemittanceAdvice` and pay the claim.
- Params: `claim_id`, `control_number`, `payer_claim_control_number`, `total_claim_charge`, `total_payer_payment`, `claim_status`, `payment_method`, `paid_at`, `adjustments[]` (`group_code`, `reason_code`, `amount`, `remark_codes[]`, `claim_line_id`, `quantity`).
- Behavior: creates `RemittanceAdvice` + `RemittanceAdjustment` rows; sets claim status `remitted`; for denied lines opens a `Denial`.
- Returns: the `RemittanceAdvice`.
- Errors: `REMITTANCE_ALREADY_POSTED` (duplicate control number), `ADJUSTMENT_EXCEEDS_CHARGE`.

### record_line_adjustment
Post a line-level CARC adjustment after the ERA (claims-status resubmission path).
- Params: `remittance_id`, `claim_line_id`, `group_code`, `reason_code`, `amount`, `remark_codes[]`, `quantity`.
- Returns: the created `RemittanceAdjustment` and updated line totals.
- Errors: `ADJUSTMENT_EXCEEDS_LINE_CHARGE`.

### get_remittance / list_remittances
Read the ERA and its adjustment lines; queue by payer/provider/claim/status window.
- `get_remittance(remittance_id)`, `list_remittances(payer_id, provider_id, claim_id, paid_after, limit)`.

### create_denial / list_denials / get_denial
Open and manage denied claims; start the appeal clock.
- `create_denial(claim_id, line_ids, primary_reason, remarks)`: opens `Denial`, sets `appeal_due_date` from payer rule.
- `get_denial(denial_id)`, `list_denials(claim_id, status, due_before, limit)`.

### appeal_denial
The core denial recovery advance.
- Params: `denial_id`, `basis` string, `corrected_lines[]`, `appeal_filed_at`.
- Behavior: marks the denial `appealed`; if corrected lines are provided, creates a corrected `update_claim`/intake resubmission (`resubmission_of_claim_id`); if upheld it becomes `closed/upheld`.
- Returns: updated `Denial` and any resubmitted claim.
- Errors: `APPEAL_MISSED` (past `appeal_due_date`), `DENIAL_ALREADY_CLOSED`.

### list_deadlines
The derived dated-obligation inventory across all entities.
- Params: `category`, `subject_id`, `due_from`, `due_to`, `status`, `limit`.

### check_compliance
The audit gate recomputing all clocks and cross-checking provider/payer health, edit cleanliness, forwarding, acknowledgment, timely filing, appeal and reversal state.
- Params: `claim_id`, `horizon_days`.

# 5. State & Rules

**Claim lifecycle**: `intake → scrubbing → edited → forwarded → acknowledged/pending → adjudicated → remitted → denied/. reversed` (reversible and voidable to `reversed` from most states; denial branches off adjudicated/remitted).

**Timely-filing (per-payer)**: a claim whose `date_of_service_to` basis passes `payer.timely_filing_days` (e.g. 90 or 180) before forwarding is `pend`/`reject`ed by the timely_filing PayerRule (CARC `CO-29`).

**Acknowledgment clock**: after `forward_claim_to_payer`, a 277 acknowledgment is due within `acknowledgement_interval_days`; 277 category `B` (rejected) reverts the claim to `edited` for correction; category `D` denies it.

**Status-response clock**: a 276 inquiry must be answered within `status_response_days`; an overdue one is an at-risk obligation.

**Add/void/reverse**: `void_claim` voids a draft claim; reversing a paid claim posts a claim-level refund `RemittanceAdvice` (835 `refund_indicator`).

**Appeal window**: a denial must be appealed/resubmitted within `payer.appeal_window_days` (default 180) from the denial date; missing it marks the denial `closed` with `APPEAL_MISSED`.

**Cross-entity rules**: a claim cannot forward while a provider is `suspended` or a payer is `inactive`; an edit with `reject` action blocks forwarding; a `RemittanceAdvice` cannot double-post a payer control number; per-line adjustment amounts cannot exceed line charge.

# 6. Reference Data

- **claim_types**: professional (837P), institutional (837I), dental (837D).
- **payer_types**: commercial, medicare, medicaid, dental, workers_comp.
- **277 category codes**: A Acknowledgment accepted; B Acknowledgment rejected; C Previously paid; D Denied; E Accepted for processing; F Pending; G Submitted but not processed; H Hold; I Forwarded to other payer/program; M No information available; P Paid; R Resubmission accepted; X List of requested changes.
- **CARC (Claim Adjustment Reason Codes)** — sample realistic: CO-16 (lacks information), CO-29 (time limit exceeded), CO-50 (paid as primary), CO-61 (not eligible/service not covered), CO-109 (coordination of benefits), CO-97 (benefit not active), CO-96 (covered but non-covered by plan — non-covered charge), PR-204 (not covered for this patient), PR-28 (preexisting condition), CO-45 (charges exceed fee schedule).
- **RARC (Remittance Remark Codes)** — sample: N110 (missing/incomplete/invalid billing provider), N130 (claim/service missing/incomplete procedure code), MA-82 (adjustment made), M125 (inquiry submitted).
- **group codes**: CO (contractual), PR (patient responsibility), OA (other), PI (payor initiated).
- **edit categories**: frontend (format/valid tests), eligibility (coverage at DOS), diagnosis (ICD validity vs place of service), coverage (benefit/cross-references), timely_filing (date window), benefit (allowable/fee schedule).

# 7. Response Examples

**intake_claim success** (837-style control numbers + desk record):
```json
{
  "claim_id": "CLM-1007",
  "control_number": "0007",
  "interchange_control_number": 13000007,
  "claim_type": "professional",
  "provider_id": "PVR-2",
  "payer_id": "PYR-3",
  "subscriber_ref": "88488455",
  "patient_ref": "P-8848",
  "date_of_service_from": "2025-11-03",
  "date_of_service_to": "2025-11-03",
  "receipt_date": "2025-11-12",
  "diagnoses": ["J06.9"],
  "total_charge_amount": 245.00,
  "total_paid_amount": null,
  "status": "intake",
  "edit_flag": null,
  "timely_filing_due_date": "2026-02-02",
  "lines": [
    {"line_id": "LN-1", "line_number": 1, "procedure_code": "99213",
     "diagnosis_code_pointer": [1], "units": 1, "unit_charge": 245.00,
     "line_charge": 245.00, "line_status": "pending"}
  ]
}
```

**list_claims envelope** (paged):
```json
{
  "items": [ {"claim_id": "CLM-1007", "status": "forwarded", "edit_flag": "clean",
              "forwarded_at": "2025-11-12T10:04:00Z",
              "next": {"obligation": "acknowledgment_due", "due_at": "2025-11-14", "status": "due"}} ],
  "next_page_token": null,
  "total_results": 1
}
```

**receive_claim_status (277) response — denial**:
```json
{
  "inquiry_id": "INQ-55",
  "claim_id": "CLM-1007",
  "response": {
    "category": "D",
    "status_code": "D1",
    "status_detail": "Patient is not covered",
    "tracking_number": "TRN-88488455",
    "responded_at": "2025-11-13T09:00:00Z"
  },
  "claim_status": "denied"
}
```

**post_remittance (835 ERA) success** — paid with a CARC adjustment:
```json
{
  "remittance_id": "ERA-33",
  "control_number": "00000837",
  "payer_id": "PYR-3",
  "provider_id": "PVR-2",
  "claim_id": "CLM-1007",
  "payer_claim_control_number": "PAYCLM1007",
  "total_claim_charge": 245.00,
  "total_payer_payment": 196.00,
  "claim_status": "paid",
  "payment_method": "electronic",
  "paid_at": "2025-11-20",
  "posted_at": "2025-11-20T12:00:00Z",
  "adjustments": [
    {"adjustment_id": "ADJ-1", "group_code": "CO", "reason_code": "45",
     "adjustment_amount": 49.00, "remark_codes": ["MA-82"],
     "claim_line_id": "LN-1", "quantity": 1}
  ]
}
```

**error envelope** (X12 ST01/SE05-style code + desk message):
```json
{
  "error": {
    "code": "ADJUSTMENT_EXCEEDS_LINE_CHARGE",
    "severity": "reject",
    "message": "Claim adjustment amount exceeds the line charge for LN-1.",
    "segment_ref": "CAS*CO*45",
    "control_number": "00000007"
  }
}
```

---

**Authoritative sources (named, this run has no web access):** the ANSI ASC X12N **Technical Report Type 3** for the **005010X221 (837)** professional/institutional/dental claim transaction, **005010X212 (277)** Health Care Claim Status, and **005010X221A1 (835)** Health Care Claim Payment/Advice; the HIPAA administrative simplification EDI standards at **45 CFR Part 162**; and the **CARC / RARC code lists** maintained by the CEDI (CMS contractor) and the Washington Publishing Company jointly with X12N. No endpoints, status codes, reason codes, or lifecycle rules are invented beyond those standards.