# 1. Direction
A **LifeInsurancePolicyClaimsDesk**: a carrier-side life-insurance policy-administration and death-claim settlement desk. It fills the insurance domain gap left open by the two existing Socotra-modeled Property & Casualty desks — the same carrier-insurer posture, but over the life-contingent book (policies with cash values, beneficiaries, loans, surrenders, and death claims) governed by different statutory clocks (free-look, grace, incontestability, suicide exclusion, interest-on-death-benefit). No life/health insurance environment exists in the current catalogue, so this is both a natural counterpart and a domain-coverage gap.

# 2. Overview
The desk owns a portfolio of life-insurance policies (term, whole life, universal) issued to owner/insured customers, each with a beneficiary schedule, premium schedule, and — for cash-value products — an accumulating cash value net of surrender charges, loans, and paid-up additions. The operator service lifecycles the policy (issue after a free-look window, premium payment through a 31-day grace period, lapse and reinstatement, policy loans and surrenders) and administers the beneficiary schedule through owner/beneficiary changes. On death it receives a beneficiary death claim, verifies the insured and the claim (contestability and suicide-exclusion checks), computes the benefit plus statutory interest from the date of death, and pays or denies under the NAIC-model claim-handling clocks. All dated obligations (free-look expiry, grace end, reinstate cutoff, contestability/suicide anniversaries, claim acknowledge/investigate/pay deadlines, interest accrual, unclaimed-property escheatment) are derived on demand against `CarrierProfile.today` and the desk calendar.

# 3. Entities

### CarrierProfile (singleton)
Root configuration and clock. Carries every policy window and the simulated `today`.
- `carrier_id`, `carrier_name`, `naic_company_code`, `domicile_jurisdiction`
- `policy_windows` — `{ free_look_days: 20, grace_days: 31, lapse_reinstatement_months: 36, incontestability_months: 24, suicide_exclusion_months: 24, surrender_charge_months: 24, premium_loan_grace_days: 61, claim_acknowledge_days: 15, claim_investigation_days: 45, claim_payment_days: 30, death_benefit_interest_rate: 0.04, escheat_after_months: 60 }`
- `business_day_holidays`, `today` (ISO date)

### Customer
Counterparty master; every owner, insured, and beneficiary resolves to a row here.
- `customer_id` (`CUS-####`), `customer_name`, `customer_type` (individual/trust/estate/charity), `ssn_masked`, `dob`, `address`, `email`, `phone`, `status` (active/deceased/quarantined), `created_at`, `updated_at`

### Policy (aggregate root — the central state machine)
- `policy_number` (`LIFE-######`), `product_type` (term_life/whole_life/universal_life)
- `owner_customer_id`, `insured_customer_id`, `beneficiaries[]`
- `face_amount`, `premium`, `premium_mode` (annual/semi_annual/quarterly/monthly), `premium_due_date`, `next_premium_due_date`
- `issue_date`, `effective_date`, `maturity_date`, `term_end_date`, `policy_anniversary`
- `free_look_end_date`, `grace_period_end`, `lapse_date`, `reinstatement_cutoff_date`
- `incontestability_end_date`, `suicide_exclusion_end_date`, `suicide_reinstate_end_date`
- `cash_value`, `cash_value_loan_available`, `net_cash_surrender_value`, `surrender_charge`, `paid_up_additions`, `death_benefit_reduction`
- `outstanding_loan_balance` (sum of active PolicyLoans)
- `status` (in_force/free_look_pending/in_grace/lapsed/reinstatement_pending/surrendered/terminated_date/paid/void), `status_reason`, `in_force_flag`
- `riders[]`, `transactions[]`, `lapse_notice_sent_at`, `escheatable`, `created_at`, `updated_at`

### Rider
- `rider_id`, `policy_number`, `rider_type` (accidental_death_benefit/waiver_of_premium/long_term_care/term_rider/paid_up_additions_rider), `benefit_amount`, `premium`, `active`, `terminated_at`

### Beneficiary
- `beneficiary_id` (`BEN-####`), `policy_number`, `customer_id`, `name`, `relationship` (spouse/child/trust/estate/other), `share_pct`, `basis` (primary/contingent), `status` (active/lapsed_due_to_predate/paid), `last_known_contact`, `updated_at`

### PremiumPayment
- `payment_id`, `policy_number`, `received_date`, `effective_date`, `premium_mode`, `amount`, `status` (accepted/partial/credited), `allocation` (base/rider/paid_up_additions), `remaining_credit`, `grace_triggered_by`

### PolicyLoan
- `loan_id`, `policy_number`, `loan_date`, `principal`, `interest_rate`, `interest_accrued`, `outstanding_balance`, `status` (active/paid/foreclosed), `created_at`

### Surrender
- `surrender_id`, `policy_number`, `request_date`, `type` (full_surrender/partial_withdrawal), `requested_amount`, `net_paid_amount`, `status` (pending/processed/declined), `processed_at`

### Claim (death claim — the claims state machine)
- `claim_id`, `claim_number` (`CLM-####`), `policy_number`, `deceased_customer_id`, `date_of_death`, `claimant_beneficiary_id`, `claimed_amount`
- `status` (received/acknowledged/investigating/approved/denied/payment_pending/paid/closed)
- `acknowledge_due_date`, `acknowledged_at`, `investigation_due_date`, `decision_due_date`
- `death_certificate_received`, `documents[]`
- `contestability_check` (passed/pending/failed), `suicide_check` (passed/pending/failed), `policy_check_passed`
- `interest_from_date` (date of death), `benefit_payable`, `interest_payable`, `state_filing_required`
- `denial_reason`, `denial_citations`, `password_proving_claim` (for escheat search), `paid_at`, `created_at`, `updated_at`

### ClaimDocument
- `doc_id`, `claim_id`, `document_kind` (death_certificate/proof_of_beneficiary_right/proof_of_insured_identity/policy/assignment/other), `received_date`, `status` (received/verified), `note`

### Transaction (policy ledger)
- `transaction_id`, `policy_number`, `type` (premium_payment/lapse/reinstatement/loan_advance/loan_repayment/loan_foreclosure/surrender/withdrawal/policy_change/benefit_payment/interest_payment/dividend/paid_up_addition), `amount`, `posted_date`, `description`

### Deadline
Derived, never stored; computed on demand from `CarrierProfile.today` and the calendar.
- `deadline_id`, `kind` (free_look_expiry/grace_end/premium_due/reinstatement_cutoff/incontestability_end/suicide_exclusion_end/loan_foreclosure/claim_acknowledge/claim_investigate/claim_payment/interest_period/escheat), `subject_type`, `subject_id`, `basis_date`, `due_date`, `days_remaining`, `status`, `consequence`

### ReferenceTable
Shipped controlled vocabularies and constants (below), read via `get_reference_data`.

# 4. Tools
All state advances mutate the policy/claim aggregate and write a `Transaction`; all reads return the derived clocks.

1. `get_desk_profile` — Read carrier identity, `policy_windows`, `business_day_holidays`, `today`; seeds every derivation. *Params:* none.
2. `get_reference_data` — Resolve enum tables (statuses, product types, premium modes, rider/loan/surrender/claim/document/transaction types, beneficiary relationships, claim decisions) and the default `policy_windows`, before any write. *Params:* `table`, `query`, `limit`.
3. `search_customers` — Find owner/insured/beneficiary by name/type. *Params:* `customer_name`, `customer_type`, `limit`.
4. `get_customer` — Read one Customer (status, dob, deceased flag). *Params:* `customer_id`.
5. `create_customer` — Onboard a counterparty master row. *Params:* `customer_name`, `customer_type`, `ssn_masked`, `dob`, `address`, `email`, `phone`.
6. `list_policies` — Work queue by `status`/`product_type`/`owner`/`insured`, attaching the next open deadline. *Params:* `status`, `product_type`, `owner_customer_id`, `insured_customer_id`, `limit`.
7. `get_policy` — Read one Policy aggregate with beneficiaries, riders, loans, cash value, transactions, and derived clocks. *Params:* `policy_number`.
8. `issue_policy` — Issue a bound policy (from underwriting decision) at the policy date, setting `in_force`/`free_look_pending`, opening `free_look_end_date`, `incontestability_end_date`, `suicide_exclusion_end_date`, and the first premium due. *Params:* `product_type`, `face_amount`, `premium`, `premium_mode`, `owner_customer_id`, `insured_customer_id`, `beneficiaries[]`, `riders[]`, `issue_date`, `effective_date`, `maturity_date`, `term_end_date`.
9. `record_premium_payment` — Post a premium; if it covers an overdue modal premium, move the policy from `in_grace`/`in_force` and clear the grace clock; write the ledger. *Params:* `policy_number`, `received_date`, `effective_date`, `amount`, `premium_mode`, `allocation`.
10. `exercise_free_look` — Owner returns the policy inside the free-look window; voids the policy and refunds all premiums (statutory rescission). *Params:* `policy_number`, `effective_date`.
11. `lapse_policy` — Move a policy in grace with expired grace to `lapsed`, computing the reinstatement cutoff (lapse + 36 months, per `lapse_reinstatement_months`, capped at maturity). *Params:* `policy_number`, `as_of`.
12. `reinstate_policy` — Reinstatement within the cutoff with evidence of insurability and past-due premiums plus interest; restarts the suicide exclusion clock (2 years). *Params:* `policy_number`, `evidence_date`, `premium_back_payments_total`, `as_of`.
13. `update_beneficiary` — Change beneficiary shares or replace a beneficiary (effective on receipt, unless a claim is already payable). *Params:* `policy_number`, `add[]`/`update[]`/`remove[]`.
14. `change_policy_owner` — Assign ownership to another customer (requires Insurable Interest). *Params:* `policy_number`, `new_owner_customer_id`, `effective_date`, `assignment_document_ref`.
15. `create_policy_loan` — Advance against `cash_value_loan_available`, capped at net cash value; reduces the loan-available bucket. *Params:* `policy_number`, `loan_date`, `principal`, `interest_rate`.
16. `repay_policy_loan` — Repay principal/interest; restores loan-available. *Params:* `loan_id`, `amount`, `repayment_date`.
17. `request_surrender` — Open a surrender/withdrawal request computing `net_cash_surrender_value` (cash value − surrender charge − outstanding loans). *Params:* `policy_number`, `type`, `requested_amount`, `request_date`.
18. `process_surrender` — Execute a pending surrender; pays net value, terminates the policy (or reduces cash value for partial), writes the ledger. *Params:* `surrender_id`, `processed_date`.
19. `file_death_claim` — Open a death claim for a deceased insured (must be `in_force` or in grace), setting the acknowledge due (15 days) and investigation due (45 days) clocks and the claim number. *Params:* `policy_number`, `date_of_death`, `claimant_beneficiary_id`, `claimed_amount`.
20. `submit_claim_document` — Attach a document (esp. death certificate) to an open claim; satisfying the certificate triggers the policy/contestability search. *Params:* `claim_id`, `document_kind`, `received_date`, `note`.
21. `verify_claim` — Verify the death certificate + beneficiary right; run the contestability/suicide/policy-in-force checks and record findings. *Params:* `claim_id`, `date_of_death_confirmed`, `verification_notes`.
22. `adjudicate_claim` — Approve (computing `benefit_payable` = face/reducers/loans and `interest_payable` from date of death at `death_benefit_interest_rate`) or deny (with `denial_reason`/citations under contestability/suicide/non-policy). *Params:* `claim_id`, `decision`, `decision_at`, `denial_reason`, `citations`, `admitted_amount`.
23. `pay_claim` — Pay an approved claim within the payment clock; marks the claimant beneficiary `paid`, reduces cash value, sets `escheatable` if undeliverable, and writes `transaction type=benefit_payment`. *Params:* `claim_id`, `payment_method`, `paid_at`, `deliverable`.
24. `list_claims` — Claim work/overdue queue by `status`/`policy_number`/overdue, with derived clocks. *Params:* `status`, `policy_number`, `overdue_only`, `limit`.
25. `get_claim` — Read one claim with its documents, checks, computed benefit/interest, decision and payment fields. *Params:* `claim_id`.
26. `list_policy_transactions` — Audit ledger for one policy. *Params:* `policy_number`, `type`, `from_date`, `to_date`.
27. `list_deadlines` — Derive the full dated obligation inventory (free-look expiries, grace ends, premium dues, reinstate cutoffs, loan-foreclosure dates, claim clocks, escheatments). *Params:* `kind`, `subject_id`, `horizon_days`, `include_overdue`.
28. `check_compliance` — Sweep the desk/one policy for clock, documentation, loan-collateral and escheat violations against `CarrierProfile.today`.

**Representative source operations excluded as redundant/peripheral:** new-business underwriting and rate-book quoting (pre-issue; underwriting decisions arrive as an assayed decision), agency/commission runs, actuarial reserve and dividend illustrations, generic thin getters (each aggregate read already expands its children), and live policyholder web self-service.

# 5. State & Rules

**Policy lifecycle.** `free_look_pending` (issue → expires at `free_look_end_date` = effective + 20 days) → `in_force` → (`in_grace` →) `lapsed` → `reinstatement_pending` → `in_force`; terminal: `surrendered`, `terminated_date` (policy matured/expired), `paid` (death benefit paid), `void` (free-look rescission). A policy pays death benefits only while `in_force` or within its grace period.

**Grace & lapse (31-day grace, NAIC standard provision).** A modal premium unpaid past `premium_due_date` moves the policy to `in_grace` with `grace_period_end = due + 31 days`. If not paid by then, `lapse_policy` moves it to `lapsed` and computes `reinstatement_cutoff_date` = lapse + 36 months (min with maturity). Premiums paid in grace revive the policy without reinstatement.

**Free-look rescission (right to return).** Within `free_look_end_date` the owner may `exercise_free_look`, voiding the policy and receiving a full premium refund; `issue_policy` keeps the policy in `free_look_pending` until that date.

**Incontestability & suicide exclusion (both 24 months from `issue_date`).** Death within 24 months of issue is contestable (material misrepresentation) and, separately, excluded for suicide except as covered by state law. `verify_claim` runs both checks; `adjudicate_claim` examines the check outcomes. On reinstatement the suicide exclusion restarts: `suicide_reinstate_end_date` = reinstatement date + 24 months.

**Cash value & nonforfeiture (whole/universal).** Cash value accumulates monthly per product schedule. `surrender_charge` applies for the first 24 months (`surrender_charge_months`); after that `net_cash_surrender_value` = cash value − loans. `term_life` has no cash value. A lapse does not automatically forfeit cash value — the desk books it as restricted retained value until surrender or reinstatement.

**Policy loans.** Loan principal + accrued interest may not exceed `cash_value_loan_available`. Unpaid interest is capitalized; if the outstanding loan (plus interest) reaches the cash surrender value, the policy must be foreclosed (loan balance netted against cash value) — surfaced as a `loan_foreclosure` deadline.

**Beneficiary & ownership changes.** Effective on record (presumed receipt) so long as no death benefit is payable; once `date_of_death` precedes a change, the pre-death beneficiary schedule governs (payable-to-receipt rule for beneficiary changes; owner change is effective when the signed assignment is received).

**Death-claim lifecycle and clocks (NAIC Model 826 / state unfair-claims-settlement statutes).** On `file_death_claim` the desk must acknowledge the claim within 15 calendar days (`claim_acknowledge_days`) and complete its investigation — including the state-search of its own in-force policies under NAIC Model 390 if the insured bought privately — within 45 days of the claim. After `adjudicate_claim` approval, the benefit must be paid or a release tendered within 30 days (`claim_payment_days`). An approved benefit accrues statutory interest from `date_of_death` to the payment date at `death_benefit_interest_rate` (per policy, usually the state interest-on-death rate).

**Claim gates.** `pay_claim` requires `contestability_check` and `suicide_check` passed/pending-NAIC-procedures, `death_certificate_received`, a confirmed claimant beneficiary, and decision within the clock. A denied claim must carry `denial_reason` + `citations` (e.g., 24-month contestability, suicide exclusion, policy not in force).

**Escheatment / unclaimed benefits (NAIC Model 390).** If an approved `pay_claim` cannot be delivered because the beneficiary is unreachable, the claim benefit becomes `escheatable` after the policy has been dormant for `escheat_after_months`; the desk tracks this as a dated obligation until remittance to the state unclaimed-property office.

**Temporal rule.** All dates (`free_look_end_date`, `grace_period_end`, `reinstatement_cutoff_date`, `incontestability_end_date`, `suicide_exclusion_end_date`, `acknowledge_due_date`, `investigation_due_date`, `claim_payment_due`, `loan_foreclosure`, `escheat`) are computed on demand against `CarrierProfile.today` and never stored; `list_deadlines` and `check_compliance` re-derive them each call.

# 6. Reference Data
Shipped tables (10–20 realistic rows each, representative):

- **product_type** — `term_life`, `whole_life`, `universal_life`
- **policy_status** — `free_look_pending`, `in_force`, `in_grace`, `lapsed`, `reinstatement_pending`, `surrendered`, `terminated_date`, `paid`, `void`
- **premium_mode** — `annual`, `semi_annual`, `quarterly`, `monthly`
- **beneficiary_relationship** — `spouse`, `child`, `parent`, `sibling`, `trust`, `estate`, `charity`, `other`
- **beneficiary_basis** — `primary`, `contingent`
- **rider_type** — `accidental_death_benefit`, `waiver_of_premium`, `long_term_care`, `term_rider`, `paid_up_additions_rider`
- **loan_status** — `active`, `paid`, `foreclosed`
- **surrender_type** — `full_surrender`, `partial_withdrawal`
- **claim_status** — `received`, `acknowledged`, `investigating`, `approved`, `denied`, `payment_pending`, `paid`, `closed`
- **claim_document_kind** — `death_certificate`, `proof_of_beneficiary_right`, `proof_of_insured_identity`, `policy`, `assignment`, `other`
- **claim_decision** — `approve`, `deny_contestability`, `deny_suicide_exclusion`, `deny_policy_not_in_force`, `deny_beneficiary_right`
- **transaction_type** — `premium_payment`, `lapse`, `reinstatement`, `loan_advance`, `loan_repayment`, `loan_foreclosure`, `surrender`, `withdrawal`, `policy_change`, `benefit_payment`, `interest_payment`, `dividend`, `paid_up_addition`
- **deadline_kind** — `free_look_expiry`, `grace_end`, `premium_due`, `reinstatement_cutoff`, `incontestability_end`, `suicide_exclusion_end`, `loan_foreclosure`, `claim_acknowledge`, `claim_investigate`, `claim_payment`, `interest_period`, `escheat`
- **escheat_state_agency** — a handful of state unclaimed-property offices (NY, CA, TX, IL, FL)

# 7. Response Examples
Response conventions follow typical life-insurance policy-administration backends: camelCase fields, ISO-8601 dates, dollar amounts in whole currency units. Formats: `CUS-000117`, `LIFE-004821`, `BEN-000331`, `CLM-000208`.

**Success body — `issue_policy`:**
```json
{
  "policy_number": "LIFE-004821",
  "status": "free_look_pending",
  "product_type": "whole_life",
  "owner_customer_id": "CUS-000117",
  "insured_customer_id": "CUS-000117",
  "face_amount": 250000,
  "premium_mode": "annual",
  "premium": 1875.50,
  "issue_date": "2026-03-02",
  "effective_date": "2026-03-02",
  "free_look_end_date": "2026-03-22",
  "grace_period_end": null,
  "incontestability_end_date": "2028-03-02",
  "suicide_exclusion_end_date": "2028-03-02",
  "cash_value": 0,
  "net_cash_surrender_value": 0,
  "surrender_charge": 0,
  "cash_value_loan_available": 0,
  "premium_due_date": "2027-03-02",
  "beneficiaries": [
    { "beneficiary_id": "BEN-000331", "name": "Maria Chen", "relationship": "spouse", "share_pct": 100, "basis": "primary", "status": "active" }
  ],
  "riders": [],
  "created_at": "2026-03-02T09:14:00Z",
  "updated_at": "2026-03-02T09:14:00Z"
}
```

**List envelope — `list_policies` (and `list_claims`, `list_deadlines`):**
```json
{
  "data": [
    {
      "policy_number": "LIFE-004821",
      "status": "in_force",
      "product_type": "whole_life",
      "insured_customer_id": "CUS-000117",
      "face_amount": 250000,
      "next_deadline": {
        "kind": "premium_due",
        "basis_date": "2026-03-02",
        "due_date": "2027-03-02",
        "days_remaining": 364,
        "status": "open"
      }
    }
  ],
  "has_more": false,
  "total_count": 3,
  "request_id": "req_XP0294"
}
```

**Error envelope (state-model violation on `file_death_claim`):**
```json
{
  "error": {
    "code": "policy_not_in_force",
    "type": "invalid_state",
    "message": "A death claim can only be filed on a policy in force or in grace; policy LIFE-004821 is lapsed and its reinstatement cutoff 2029-03-02 has passed.",
    "policy_number": "LIFE-004821",
    "request_id": "req_XP0295"
  }
}
```

**Adjudicated claim — `get_claim` (after `adjudicate_claim` approve):**
```json
{
  "claim_id": "CLM-000208",
  "claim_number": "CLM-000208",
  "policy_number": "LIFE-004821",
  "deceased_customer_id": "CUS-000117",
  "date_of_death": "2027-09-14",
  "claimant_beneficiary_id": "BEN-000331",
  "status": "approved",
  "acknowledge_due_date": "2027-09-29",
  "acknowledged_at": "2027-09-15",
  "investigation_due_date": "2027-10-29",
  "death_certificate_received": true,
  "contestability_check": "passed",
  "suicide_check": "passed",
  "policy_check_passed": true,
  "interest_from_date": "2027-09-14",
  "benefit_payable": 235000,
  "interest_payable": 4326.03,
  "total_payable": 239326.03,
  "state_filing_required": false,
  "decision_at": "2027-10-02",
  "denial_reason": null,
  "denial_citations": [],
  "documents": [
    { "doc_id": "DOC-000882", "document_kind": "death_certificate", "received_date": "2027-09-20", "status": "verified" }
  ],
  "payment_due_date": "2027-11-01",
  "paid_at": null,
  "created_at": "2027-09-14T14:22:00Z",
  "updated_at": "2027-10-02T11:00:00Z"
}
```

**Authoritative sources relied on:** the NAIC Model 826 *Unfair Claims Settlement Practices Act* (claim acknowledgment and investigation/payment clocks), NAIC Model 390 *Unclaimed Life Insurance Benefits Model Act* (policy-search and escheatment duties), and the standard NAIC life-insurance policy provisions — the free-look right (typically 10–30 days), the 31-day premium grace period, the 2-year incontestability clause, the 2-year suicide exclusion (with reinstatement restart), nonforfeiture cash-surrender values, policy-loan terms, and state statutes prescribing interest on death benefits running from the date of death. Response/enumeration shape follows conventional life policy-administration systems rather than any single public API; no non-existent endpoints are invented, and all statutory windows default to the values in `CarrierProfile.policy_windows`.