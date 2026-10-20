1. **Direction** — A **Property & Casualty policy-administration and underwriting desk** for a single carrier, reproducing the Socotra Insurance Suite **Policy** object model (quote → bind → policy → policy period → premium → cancellation) — the policy-ownership counterpart that the existing `PropertyCasualtyClaimsDesk` explicitly leaves as a read-only "projection."

2. **Overview** — The desk is the policy side of a P&C carrier that the claims desk adjusts for. Its core resource is the **Policy**, the contract that owns a policyholder's insured characteristics, its in-force **PolicyPeriods** (each a dated term carrying exposures, perils, premium and a payment schedule), and **Cancellations**. The operator's spine is the quote→bind lifecycle: build a **Quote** with modeled policy characteristics and perils, read the computed premium, then **bind** it to produce an in-force Policy whose first Bound period opens on the policy start date. After binding, the operator **issues endorsements** (mid-term characteristic changes that prorate premium into a new period), **renews** (adds the next term), **cancels** (create then confirm a cancellation with return-premium computation), **reinstates** canceled policies within the window, **records premium payments** against the period's payment schedule, and **attaches policy documents** (binder, declarations, endorsements). Every dated obligation — premium installment due, binder-issue duty, cancellation-notice deadlines, nonrenewal notice, reinstatement window — is derived on demand against `UnderwritingProfile.today` and the carrier's `policy_windows`. All records, the policyholder counterparty, and reference data ship with the environment, so every workflow completes self-contained.

3. **Entities** (all field names follow the Socotra Policy REST API reference and glossary):

- **UnderwritingProfile** — The desk's singleton identity and clock. Fields: `desk_id`, `carrier_name`, `naic_company_code`, `licensed_jurisdictions`, `default_jurisdiction`, `policy_module_names` (the admitted product modules), `policy_windows` (the clock constants below), `today`, `business_day_holidays`, `correspondence_signatory`. Role: the seed every derived deadline reads.
- **Policyholder** — The party the policy is issued to (the claims desk's "policyholder" projection writ to owner state). Fields: `policyholder_locator`, `display_id`, `name`, `address_line1`, `city`, `state`, `zip`, `email`, `inception_date`. Role: counterparty master.
- **Quote** — A modelled, unpriced proposal before binding. Fields: `quote_locator` (`quote_<uuid>`), `quote_state` (`quote`, `bound`, `inactive`), `policy_module_name`, `quote_characteristics` (fields + perils + selected_exposure_characteristics), `policy_start_date`, `policy_end_date`, `premium` (computed), `payment_schedule`, `created_dt`. Role: the pre-bind state used to review premium before committing.
- **Policy** — The aggregate root and central state machine. Fields: `policy_locator` (`policy_<uuid>`), `policy_state` (`quote`, `bound`, `inactive`, `canceled`, `pending`, `void`), `policy_module_name`, `policy_characteristics` (fields + perils + selected_exposure_characteristics), `policy_periods`, `policy_cancellations`, `created_dt`, `update_dt`. Role: the contract being administered.
- **PolicyCharacteristic** — The insured-configurable attribute set of a policy (peril exposures and field values). Fields: name, value, carat (`@`) for list indexing. Example fields for the shipped `homeowners` module: `firstName`, `lastName`, `addressLine1`, `city`, `state`, `zip`, `constructionType`, `yearBuilt`, `protectionClass`, `occupancyType`, `replacementCost`, `deductible`, `coverageA`, `coverageB`.
- **PolicyPeriod** — One dated in-force term under the policy; the unit that carries premium, exposures and the payment schedule. Fields: `period_locator` (`period_<uuid>`), `period_state` (`quote`, `bound`, `maturation`, `canceled`, `void`), `period_characteristics`, `policy_start_date`, `policy_start_time`, `policy_end_date`, `policy_end_time`, `premium` (Premium), `payment_schedule` (PaymentSchedule), `perils`, `exposure_records`, `covered_duration`. Role: the discretized in-force time; every endorsement and renewal creates a new period.
- **Premium** — The money block nested in a period/cancellation. Fields: `premium_total_amount`, `premium_total_charges`, `premium_total_taxes`, `premium_total_discounts`, `premium_list` (per-module/per-peril line items each with `commission`, `grouping`, `policy_module_name`, `peril_name`, `amount`, `tax_amount`, `risk_amount`, `exposure`). Role: the computed premium and the basis every return-premium refund is prorated from.
- **PaymentSchedule** — The period's premium billing plan. Fields: `frequency` (`annual`, `semiAnnual`, `quarterly`, `monthly`), `installments` (each `amount`, `due_date`, `status` (`payable`, `paid`, `notPayable`, `overdue`), `paid_date`, `payment_method_type`). Role: drives the premium-due and grace clocks and is where premium payments post.
- **PolicyCancellation** — A recorded, confirmable termination. Fields: `policy_cancellation_locator` (`policyCancellation_<uuid>`), `reason` (`nonPayment`, `underwriting`, `void`, `claimRelated`, `fraud`), `cancellation_type` (`full`, `partial`), `effective_date`, `issue_date`, `claim_related`, `premium` (the return-premium computation), `policy_modules`, `confirmed`. Role: the state, together with a confirmation action, that moves a policy from `bound` to `canceled`.
- **PolicyDocument** — A stored policy artifact. Fields: `document_locator` (`document_<uuid>`), `document_type` (`binder`, `declarationsPage`, `endorsement`, `cancellationNotice`), `name`, `content_reference`, `created_dt`. Role: holds binders and declarations; some types are clock triggers.
- **PaymentTransaction** — A premium payment posted against a payment schedule installment. Fields: `transaction_locator`, `policy_locator`, `period_locator`, `amount`, `currency`, `payment_method_type`, `method_reference`, `received_date`, `status`. Role: the premium ledger each installment's `paid` status and grace/deadline derivations read.
- **PolicyTransaction** — The append-only lifecycle audit ledger for every policy event. Fields: `transaction_locator`, `policy_locator`, `event_type` (`create`, `bind`, `change`, `renew`, `cancel`, `reinstate`, `void`), `period_locator`, `created_dt`. Role: proof every state advance landed; consumed by the compliance gate.
- **Deadline** — A derived dated-obligation row, never stored. Fields: `deadline_id`, `kind` (premium_due, premium_grace_expiry, binder_issue_due, cancellation_notice_due, nonrenewal_notice_due, reinstatement_window_close), `subject_type`, `subject_id`, `basis_date`, `due_date`, `days_remaining`, `status`, `consequence`, `statutory_basis`. Role: the desk's obligation inventory.
- **ReferenceTable** — Shipped controlled vocabularies and constants. Fields: `table`, `code`, `description`, `attributes`, `is_terminal`.

4. **Tools** — Selected operations from the Socotra Policy API, scoped to the core lifecycle. All values follow Socotra JSON conventions.

- `get_underwriting_profile` — Return identity, admitted module names, default jurisdiction, `policy_windows`, holidays and `today`. Precondition for every deadline derivation.
- `get_reference_data` — Resolve enum tables (cancellation reasons/types, states, payment frequencies, document types, construction/occupancy codes, protection classes, peril names, error codes).
- `list_policyholders` / `get_policyholder` — Discover and read the policyholder counterparty before quoting.
- `create_quote` — Build a proposal with `policy_module_name`, `policy_characteristics`, `policy_start_date`, `policy_end_date`; computes the premium and payment schedule and returns a `quote_` locator. (Use case: quote a new policy.)
- `get_quote` — Read one quote including its computed premium, to review before binding. (Verify.)
- `bind_quote` — Bind a quote into an in-force Policy: creates the policy with its first Bound period and starts the binder-issue and premium-due clocks; returns the `policy_` locator in `bound` state. (Core advance.)
- `list_policies` — The in-force and cancelled policy inventory, by state, module, policyholder, or start-date window; yields `policy_locator` values.
- `get_policy` — Read one Policy with nested periods, premium, payment schedule and cancellations; the verification read after every mutation. (Verify.)
- `get_policy_premium` — Return the full `Premium` block (total charges, taxes, discounts, per-peril lines) for a bound policy. (Verify / pricing.)
- `issue_endorsement` — Apply a mid-term characteristic change by closing the current Bound period and opening a new Bound period with the updated characteristics and prorated premium; returns the new `period_` locator and writes a `change` PolicyTransaction. (Use case: endorsements.)
- `renew_policy` — Add the next term's period (from period end to a new end date) carrying the requested characteristics, recomputing premium; writes a `renew` transaction. (Use case: renewal / add period.)
- `create_policy_cancellation` — Open a termination with `reason`, `cancellation_type`, `effective_date`, `claim_related`; computes the return premium and returns a `policyCancellation_` locator pending confirmation. (Use case: cancel.)
- `confirm_policy_cancellation` — Confirm a pending cancellation, moving the policy to `canceled`, binding the return premium, and opening the reinstatement window when the reason permits. (Core advance.)
- `reinstate_policy` — Reinstate a canceled policy within the reinstatement window, reopening the affected period; only available for `nonPayment`-style cancellations within `reinstatement_window_days`. (Recovery.)
- `void_policy` — Terminally void a never-bound or erroneously created policy; irreversible. (Recovery.)
- `get_payment_schedule` — Read a bound period's installments with their `paid`/`overdue` status. (Verify.)
- `record_premium_payment` — Post a premium payment against an installment by `amount`, `payment_method_type` and `method_reference`; marks the installment `paid` and writes a `PaymentTransaction`. (Use case: premium billing.)
- `upload_policy_document` — Attach a `binder`, `declarationsPage`, or `endorsement` document to a policy; a binder starts the binder-issue duty. (Use case: documents.)
- `list_policy_documents` / `get_policy_document` — List and read policy documents, confirming the binder was issued before the deadline.
- `get_policy_transactions` — Return the append-only lifecycle ledger for one policy for audit and compliance.
- `list_deadlines` — Derive the obligation inventory (premium due, grace expiry, binder issue, cancellation notice, nonrenewal notice, reinstatement close) against `today`.
- `check_compliance` — Audit gate: every open obligation is fulfilled or not yet due; the policy file carries its binder and declarations; canceled policies have confirmed cancellations.

Representative source operations **excluded** as redundant/peripheral: `getPolicyPlugins`, `getPolicyTriggers`, `getLimit`, `getConfigEntry`, field-configuration and rate-table maintenance, `getPolicyVersion` diff helpers, commission-calculation internals, and the entire quote-laboratory/complex-config UI surface — none is needed to discharge the selected operator use cases.

5. **State & Rules** —
- **Lifecycle.** `Quote` (state `quote`) → `bind_quote` → `Policy` in `bound` with one `Bound` period. A bound policy stays `bound` while any period is open; when the last period's end date passes with no renewal or the policy is canceled, it moves to `inactive`. `confirm_policy_cancellation` moves it to `canceled`. `void_policy` moves a never-recognized policy to `void`.
- **Periods.** A policy holds a sequence of non-overlapping `PolicyPeriod`s. `issue_endorsement` closes the current period (end = effective change date − 1) and opens a new one (start = change date), prorating premium by remaining covered days; `renew_policy` appends the next term. A policy with no open bound period cannot issue further endorsements — it must renew or reinstate first.
- **Cancellation.** `create_policy_cancellation` records a pending cancellation and computes return premium = unused days of the affected period(s) pro-rated against `premium_total_amount`. `confirm_policy_cancellation` is the only path to `canceled`; a pending cancellation older than the quoted-effective window requires re-creation. `nonPayment` cancellations may be `reinstate_policy`d within `reinstatement_window_days` (default 30); `underwriting`/`void` cancellations are not reinstatable.
- **Temporal rules (derived from `UnderwritingProfile.today` and `policy_windows`).**
  - `premium_due`: each period's first installment due date (from the `PaymentSchedule`); overdue after `premium_grace_days` (default 30) from due date, after which a nonpayment cancellation becomes eligible.
  - `binder_issue_due`: binder must be uploaded within `binder_issue_days` (default 30) of `bind_quote`; a missing binder is a compliance violation.
  - `cancellation_notice_due`: for `nonPayment`, notice must issue ≥ `nonpayment_cancel_notice_days` (default 10) before `effective_date`; for `underwriting`, ≥ `underwriting_cancel_notice_days` (default 45).
  - `nonrenewal_notice_due`: carrier must give nonrenewal notice ≥ `nonrenewal_notice_days` (default 45) before a period end it declines to renew; `renew_policy` for a later end date must be created by then or it is a warning.
  - `reinstatement_window_close`: from a confirmed `nonPayment` cancellation, reinstatement allowed until + `reinstatement_window_days`.
- **Cross-entity.** Premium payments only post to installments of the current bound period and never exceed the installment amount. Return premium from a cancellation is not payable as a payment; it is reported in the cancellation's `Premium` block. The compliance gate cross-checks `get_policy_transactions` against recorded state so every advance is witnessed.

6. **Reference Data** (first table is the shipped `homeowners` module; each table ships 10–20 entries).
- `cancellation_reasons`: `nonPayment`, `underwriting`, `void`, `claimRelated`, `fraud`, `innocentMisrepresentation`, `insolvency`, `request`, `risk`, `reinstatement`.
- `cancellation_types`: `full`, `partial`.
- `policy_states`: `quote`, `bound`, `inactive`, `canceled`, `pending`, `void`.
- `period_states`: `quote`, `bound`, `maturation`, `canceled`, `void`.
- `payment_frequencies`: `annual`, `semiAnnual`, `quarterly`, `monthly`.
- `payment_method_types`: `bankAccount`, `creditCard`, `debitCard`.
- `document_types`: `binder`, `declarationsPage`, `endorsement`, `cancellationNotice`, `renewalNotice`.
- `construction_types`: `frame`, `masonryVeneer`, `masonry`, `steelFrame`, `manufactured`, `underground`, `mixed`.
- `occupancy_types`: `owner`, `tenant`, `vacant`, `seasonal`, `rental`.
- `protection_classes`: `1`, `2`, `3`, `4`, `5`, `6`, `7`, `8`, `9`, `10`.
- `peril_names`: `fire`, `explosion`, `smoke`, `theft`, `vandalism`, `waterDamage`, `windstorm`, `hail`, `liability`, `medicalPayments`.
- `policy_module_names`: `homeowners`.

7. **Response Examples** (in Socotra Policy API JSON conventions; `today` from `UnderwritingProfile`).

`get_policy` success:
```json
{
  "policyLocator": "policy_501d6f1a-6b52-4b2a-9e08-1f9a37f2b3c1",
  "policyState": "bound",
  "policyModuleName": "homeowners",
  "policyCharacteristics": {
    "fields": [
      {"name": "firstName", "value": "John"},
      {"name": "lastName", "value": "Doe"},
      {"name": "addressLine1", "value": "11 Main St"},
      {"name": "city", "value": "Austin"},
      {"name": "state", "value": "TX"},
      {"name": "zip", "value": "78701"},
      {"name": "constructionType", "value": "frame"},
      {"name": "yearBuilt", "value": "2005"},
      {"name": "protectionClass", "value": "3"},
      {"name": "occupancyType", "value": "owner"},
      {"name": "replacementCost", "value": "450000"},
      {"name": "deductible", "value": "2500"}
    ],
    "perils": [
      {"name": "fire", "hasRisk": false, "hasPremium": true, "characteristics": []},
      {"name": "theft", "hasRisk": false, "hasPremium": true, "characteristics": []},
      {"name": "liability", "hasRisk": false, "hasPremium": true, "characteristics": []}
    ],
    "selectedExposureCharacteristics": []
  },
  "policyPeriods": [
    {
      "periodLocator": "period_3dce4f1a-6b52-4b2a-9e08-1f9a37f2b3c1",
      "periodState": "bound",
      "periodCharacteristics": {},
      "policyStartDate": "2025-01-01",
      "policyStartTime": "0000:00:00",
      "policyEndDate": "2026-01-01",
      "policyEndTime": "0000:00:00",
      "premium": {
        "premiumTotalAmount": 1435.00,
        "premiumTotalCharges": 1250.00,
        "premiumTotalTaxes": 185.00,
        "premiumTotalDiscounts": 0.0,
        "premiumList": [
          {"commission": 0, "grouping": null, "policyModuleName": "homeowners", "perilName": "fire", "amount": 540.00, "taxAmount": 79.92, "riskAmount": 0},
          {"commission": 0, "grouping": null, "policyModuleName": "homeowners", "perilName": "theft", "amount": 310.00, "taxAmount": 45.88, "riskAmount": 0},
          {"commission": 0, "grouping": null, "policyModuleName": "homeowners", "perilName": "liability", "amount": 400.00, "taxAmount": 59.20, "riskAmount": 0}
        ]
      },
      "paymentSchedule": {
        "frequency": "annual",
        "installments": [
          {"amount": 1435.00, "dueDate": "2025-01-01", "status": "paid", "paidDate": "2025-01-01", "paymentMethodType": "bankAccount"}
        ]
      }
    }
  ],
  "policyCancellations": [],
  "createdDT": "2024-12-15T10:02:33Z",
  "updateDT": "2025-01-01T00:00:05Z"
}
```

`bind_quote` (or `create_policy_cancellation`-style state-bearing) response — a Policy with a fresh first bound period:
```json
{
  "policyLocator": "policy_501d6f1a-6b52-4b2a-9e08-1f9a37f2b3c1",
  "policyState": "bound",
  "policyModuleName": "homeowners",
  "policyPeriods": [
    {
      "periodLocator": "period_3dce4f1a-6b52-4b2a-9e08-1f9a37f2b3c1",
      "periodState": "bound",
      "policyStartDate": "2025-01-01",
      "policyEndDate": "2026-01-01",
      "premium": {"premiumTotalAmount": 1435.00, "premiumTotalCharges": 1250.00, "premiumTotalTaxes": 185.00, "premiumTotalDiscounts": 0}
    }
  ]
}
```

`create_policy_cancellation` response:
```json
{
  "policyCancellationLocator": "policyCancellation_7a1b2c3d-...",
  "reason": "nonPayment",
  "cancellationType": "full",
  "effectiveDate": "2025-06-01",
  "issueDate": "2025-05-20",
  "claimRelated": false,
  "premium": {"premiumTotalAmount": 945.00, "premiumTotalCharges": 840.00, "premiumTotalTaxes": 105.00, "premiumTotalDiscounts": 0},
  "policyModules": [{"policyModuleName": "homeowners", "validity": {"startDate": "2025-01-01", "endDate": "2025-06-01"}}],
  "confirmed": false
}
```

`list_policies` list envelope (pagination in Socotra convention):
```json
{
  "policies": [
    {"policyLocator": "policy_...", "policyState": "bound", "policyModuleName": "homeowners"},
    {"policyLocator": "policy_...", "policyState": "inactive", "policyModuleName": "homeowners"}
  ],
  "totalResults": 2,
  "limit": 100,
  "offset": 0
}
```

Error envelope (Socotra problem-details convention):
```json
{
  "type": "https://socotra.com/api/problems/unprocessable-entity",
  "title": "Policy is not bound",
  "status": 422,
  "detail": "An endorsement cannot be issued while the policy has no open bound period; renew or reinstate first.",
  "instance": "policy_501d6f1a-6b52-4b2a-9e08-1f9a37f2b3c1"
}
```

**Authoritative sources.** This report is reconstructed from my knowledge of the **Socotra Insurance Suite Policy REST API reference and API glossary** (the same `insurance-core` platform the companion `PropertyCasualtyClaimsDesk` reproduces for claims). I rely on the Policy object/field names, the `quote_`/`policy_`/`period_`/`policyCancellation_`/`document_` locator format, the `PolicyState`/`PeriodState` enums, the nested `Premium` and `PaymentSchedule` blocks, the create-quote / bind / add-period / create-and-confirm-cancellation endpoint conventions, and the problem-details error shape as documented there. Where a specific constant (e.g., per-state cancellation-notice day counts) is statutory rather than fixed by the platform, I model it as a configurable `policy_windows` entry in `UnderwritingProfile` so the implementer can seed state-specific defaults.