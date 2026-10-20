1. **Direction** — A Workers' Compensation (WC) claims-administration and experience-rating desk for a single self-insured employer's claims program administered by a third-party administrator (TPA). It recreates the IAIABC Claims EDI Release 3.0 First/Subsequent Report of Injury (FROI/SROI) reporting model overlaid with California Division of Workers' Compensation (DWC) statutory benefit clocks, NCCI experience-modification rating, and the Form 5020 employer report. It fills the workplace-injury gap that neither the PayrollRunSettlementDesk (payroll → WC premium) nor the PropertyCasualtyClaimsDesk (carrier-side auto/home loss) covers: the employer/TPA-side statutory claims lifecycle with indemnity benefit obligations.

2. **Overview** — The desk is the system of record for one self-insured employer's entire WC injury lifecycle. The core resource is the **Claim**, created from a First Report of Injury (FROI) and carrying claimant, injury cause/nature/body-part, wages, and compensability state. Each claim is adjudicated (accepted/denied), has a computed Average Weekly Wage and weekly indemnity benefit rate, pays periodic BenefitPayments gated by the 14-day first-payment clock, collects MedicalReports from treating providers, carries a dual indemnity/medical CaseReserve, tracks ReturnToWork offers, emits Subsequent Reports of Injury (SROI) on state changes, and can be resolved via a board-approved Compromise & Release settlement to closure. Separately, the desk computes the employer's NCCI Experience Modification and derives a dated Deadline inventory and a compliance audit. All counterparties (the state DIR/DWC board, medical providers, treating physicians) are in-desk records; every workflow completes against the simulated clock (DeskProfile.today) and the California holiday calendar.

3. **Entities** — only entities the selected use cases require.

- **DeskProfile** — Singleton identity and policy seed for the employer/TPA desk. Fields: `desk_id` (string, PK), `tpa_name` (string, "Golden State TPA"), `employer_name` (string), `employer_fein` (string), `self_insured_cert_no` (string), `primary_jurisdiction` (string, default "CA"), `statute` (string), `today` (date, simulated clock), `business_day_holidays` (list), `policy_windows` (object: windows below), `created_at`.

- **Jurisdiction** — Reference regulatory body and its statutory timing. Fields: `jurisdiction_code` (string), `name` (string), `froi_filing_days` (int), `first_payment_days` (int), `denial_days` (int), `sroi_update_days` (int), `board_approval_required` (bool), `saww_year` (int), `saww_amount` (money). Ship CA plus others as reference.

- **Claimant** — The injured worker. Fields: `claimant_id` (string, PK), `last_name`, `first_name`, `ssn_tail` (string, 4), `date_of_birth` (date), `gender` (enum), `home_address`, `marital_status` (enum), `mexico_address` (bool), `created_at`.

- **EmployerRecord** — The self-insured employer projection (one row) with rating inputs. Fields: `employer_id`, `name`, `fein`, `sic_code`, `class_code` (NCCI), `payroll_current` (money), `expected_loss_rate`, `actual_primary_loss`, `actual_excess_loss`, `experience_mod` (float), `mod_effective_date` (date), `status`.

- **Claim** — Aggregate root; the FROI record and central state machine. Fields: `claim_id` (PK), `claim_number` (string), `jurisdiction_code`, `report_type` (enum, "FROI"), `claimant_id` (FK), `employer_id` (FK), `date_of_injury` (date), `knowledge_date` (date), `injury_type_code` (enum), `cause_of_injury_code` (enum), `nature_of_injury_code` (enum), `body_part_code` (enum), `occupational_code` (enum), `time_of_injury` (time), `last_work_date` (date), `disability_start_date` (date), `indemnity_flag` (enum "Y"/"N"), `medical_only` (bool), `status` (enum: REPORTED, PENDING_DETERMINATION, ACCEPTED, DENIED, AGREED, SETTLED, CLOSED), `filing_status` (enum: NOT_FILED, FILED, RELIEF_GRANTED), `average_weekly_wage` (money), `weekly_benefit_rate` (money), `saww_cap` (bool), `first_payment_due_date` (date), `denial_deadline` (date), `attorney_retained` (bool), `employer_controverted` (bool), `created_at`, `updated_at`.

- **BenefitPayment** — Indemnity payment to the claimant. Fields: `payment_id` (PK), `claim_id` (FK), `payment_date` (date), `pay_period_start`, `pay_period_end`, `gross_amount` (money), `deductions` (money), `net_amount` (money), `payment_type` (enum: TEMP_DISABILITY, PERM_DISABILITY, MEDICAL, VOC, LITIGATION), `status` (enum: SCHEDULED, ISSUED, RECOUPED), `complies_with_14day` (bool).

- **MedicalProvider** — A treating or evaluating provider. Fields: `provider_id` (PK), `name`, `npi` (string), `provider_type` (enum: TREATING_EMPLOYER_DESIGNATED, TREATING_INJURED_CHOICE, PANEL_QME, AME, SECOND_OPINION), `panel_member` (bool), `specialty`.

- **MedicalReport** — A report from a provider that can change case status. Fields: `report_id` (PK), `claim_id` (FK), `provider_id` (FK), `report_date` (date), `report_type` (enum: TREATMENT, PROGRESS, MMI, PERMANENT_RATING), `mmi_date` (date, nullable), `impairment_rating_pct` (int, nullable), `work_status` (enum: TOTAL_DISABILITY, PARTIAL, FULL_DUTY, MODIFIED), `summary`.

- **CaseReserve** — A claim's outstanding-future-loss estimate with computed incurred. Fields: `reserve_id` (PK), `claim_id` (FK), `indemnity_reserve` (money), `medical_reserve` (money), `voc_reserve` (money), `litigation_reserve` (money), `paid_to_date` (money, derived), `incurred` (money, derived = paid + outstanding), `set_by`, `set_date`, `status` (enum: OPEN, CLOSED).

- **ReturnToWork** — A modified/transitional duty offer. Fields: `rtw_id` (PK), `claim_id` (FK), `offer_date` (date), `modified_duty` (bool), `position` (string), `offer_accepted` (bool), `accepted_date` (date, nullable), `status` (enum: OFFERED, ACCEPTED, REJECTED), `release_work_status`.

- **SROI** — A Subsequent Report of Injury transmission. Fields: `sroi_id` (PK), `claim_id` (FK), `report_date` (date), `sroi_reason_code` (enum), `status` (enum: PENDING, TRANSMITTED, ACK, REJECTED), `transmission_ref` (string), `accepted_date` (date), `due_date` (date).

- **Settlement** — A Compromise & Release (C&R) or Stipulation with Request for Award. Fields: `settlement_id` (PK), `claim_id` (FK), `settlement_type` (enum: C_AND_R, STIPULATION, TRIAL), `gross_amount` (money), `medical_open` (bool), `compromise_pct`, `lien_balance` (money), `board_submission_date` (date), `board_approval_date` (date, nullable), `status` (enum: DRAFT, SUBMITTED, APPROVED, REJECTED, WITHDRAWN, PAID).

- **ExperienceModification** — An NCCI Experience Modification Rating worksheet row. Fields: `emod_id` (PK), `employer_id` (FK), `rating_effective_date` (date), `primary_excess_losses`, `expected_losses`, `actual_losses`, `ballast_value`, `w_ratio`, `experience_mod` (float), `status`, `computed_at`.

- **Deadline** — Derived dated-obligation row computed on demand; never stored. Fields: `deadline_id`, `kind` (enum), `subject_type`, `subject_id`, `obligation`, `regulation`, `basis_field`, `basis_date`, `due_date`, `days_remaining`, `status` (enum: OPEN, DUE, OVERDUE, CONFIRMED), `consequence`.

- **DeskEvent** — Append-only audit ledger; every state advance appends a row. Fields: `event_id`, `action`, `claim_id`, `detail`, `occurred_at`.

- **ReferenceTable** — Ships all controlled vocabularies.

4. **Tools** — every selected operation. Name, use case, parameters, behavior, return, errors.

- `get_desk_profile` — identity/clock. `()` → DeskProfile.

- `get_reference_data` — vocabularies. `(table, query="", limit=20)` → table rows. Errors: `UNKNOWN_TABLE`.

- `list_employers`/`get_employer` — discover the account. `(limit, offset)` / `(employer_id)` → EmployerRecord.

- `list_claimants`/`get_claimant`/`create_claimant` — build the injured-worker ledger. `create_claimant(last_name, first_name, ssn_tail, date_of_birth, ...)` → Claimant; validates SSN tail (4 digits) and birth date not future. Errors: `INVALID_SSN_TAIL`, `INVALID_DOB`.

- `report_injury` — create the FROI Claim. `(claimant_id, date_of_injury, knowledge_date, injury_type_code, cause_of_injury_code, nature_of_injury_code, body_part_code, occupational_code, indemnity_flag, ...)` → Claim in REPORTED; derives first_payment_due_date = knowledge_date + first_payment_days, denial_deadline = claimed/report_date + denial_days. Errors: `INVALID_CODE`, `DATE_IN_FUTURE`, `PRIOR_OPEN_CLAIM`.

- `get_claim`/`list_claims` — read one / queue. `get_claim(claim_id)` → full aggregate with payments, reserves, SROIs, medical reports, RTW. `list_claims(status, jurisdiction_code, date_of_injury_from, date_of_injury_to, indemnity_flag, limit)` → list+total.

- `discover_claimant_address` — (internal helper for IAIABC party completeness; used by report_injury validation).

- `update_claim` — amend injury facts/wages before adjudication. `(claim_id, cause_of_injury_code, nature_of_injury_code, body_part_code, last_work_date, disability_start_date, ...)` → updated Claim; re-derives benefit rate. Errors: `STATUS_FROZEN` (after ACCEPTED/DENIED except permitted corrections).

- `compute_average_weekly_wage` — CA LC §4453. `(claim_id, wage_calculation, weeks, earnings)` → {average_weekly_wage, weekly_benefit_rate (2/3 AWW), cap_applied, saww_cap}. Errors: `INSUFFICIENT_WAGE_DATA`.

- `determine_compensability` — adjudication. `(claim_id, decision="ACCEPTED"|"DENIED", denial_reason="", accepted_date, controverted=false)` → Claim; on DENIED records employer_controverted, on ACCEPTED marks indemnity payable and opens the 14-day first-payment clock; rejects a denial if the 90-day window has lapsed (presumption of compensability). Errors: `DENIAL_WINDOW_LAPSED`, `STATUS_FROZEN`.

- `record_benefit_payment` — cut an indemnity/medical payment. `(claim_id, payment_date, pay_period_start, pay_period_end, gross_amount, payment_type, net_amount)` → BenefitPayment; sets complies_with_14day; updates paid_to_date. Errors: `CLAIM_DENIED`, `AMOUNT_EXCEEDS_RESERVE`, `DUPLICATE_PERIOD`.

- `list_benefit_payments` — audit. `(claim_id, payment_type, date_from, date_to)` → list+total.

- `record_medical_report` — provider report. `(claim_id, provider_id, report_date, report_type, mmi_date, impairment_rating_pct, work_status, summary)` → MedicalReport; an MMI/PERMANENT_RATING report may auto-advance the claim's disability stage. Errors: `MMI_BEFORE_INJURY`, `PROVIDER_NOT_IN_PANEL`.

- `list_medical_reports` — queue by provider/type/date.

- `set_reserve` — set case reserves. `(claim_id, indemnity_reserve, medical_reserve, voc_reserve, litigation_reserve, set_date)` → CaseReserve; recomputes incurred; validates outstanding ≥ 0. Errors: `PAID_EXCEEDS_RESERVE`.

- `get_reserve_summary` — roll-up per claim.

- `offer_return_to_work` — `(claim_id, offer_date, modified_duty, position, release_work_status)` → ReturnToWork OFFERED.

- `record_rtw_status` — `(rtw_id, offer_accepted, accepted_date, rejected_reason="")` → ReturnToWork; on REJECTED with accepted_date null marks the claim's vocational obligation.

- `submit_employee_report` — record the employer's Form 5020 report obligation. `(claim_id, report_date)` → sets filing_status; flags FROI_due.

- `submit_froi` — transmit FROI to the jurisdiction. `(claim_id, transmission_date)` → Claim filing_status=FILED; validates before first-payment/denial clocks. Errors: `FROI_WINDOW_LAPSED`, `INCOMPLETE_CLAIMANT`.

- `submit_sroi`/`list_sroi` — Subsequent Report on state change. `submit_sroi(claim_id, sroi_reason_code, report_date)` → SROI PENDING→TRANSMITTED; sets due_date = report_date + sroi_update_days. `list_sroi(claim_id, status)` → list.

- `create_settlement` — C&R. `(claim_id, settlement_type, gross_amount, medical_open, compromise_pct, lien_balance)` → Settlement DRAFT. Errors: `CLAIM_NOT_ACCEPTED`, `AMOUNT_INVALID`.

- `submit_settlement_to_board` — `(settlement_id, board_submission_date)` → SUBMITTED; opens board-approval evaluation.

- `record_board_approval` — `(settlement_id, board_approval_date, approved=true)` → Settlement APPROVED and Claim SETTLED; or REJECTED returns to ACCEPTED. Errors: `SUBMISSION_REQUIRED`.

- `compute_experience_modification` — NCCI E-Mod. `(employer_id, rating_effective_date, primary_excess_losses, expected_losses, actual_losses, ballast_value, w_ratio)` → ExperienceModification with `experience_mod = w_ratio * actual_losses / expected_losses + (1-w_ratio)` (NCCI standard formula). Errors: `EXPECTED_LOSSES_ZERO`.

- `list_deadlines` — derived inventory. `(kind, jurisdiction_code, due_from, due_to, status, horizon_days=90, include_overdue=true)` → Deadline[]. Kinds: FROI_FILING, FIRST_INDEMNITY_PAYMENT, DENIAL_RESPONSE, SROI_UPDATE, BOARD_APPROVAL, RESERVE_REVIEW, EMOD_EFFECTIVE.

- `check_compliance` — audit gate. `(claim_id="", as_of_date, horizon_days=90)` → list of violations/warnings with citation and consequence: missed FROI (Cal. Lab. Code §5400-5402 / Form 5020), unpaid first indemnity (LC §4650), late denial (LC §5402 presumption), missing SROI (IAIABC R3), unapproved C&R, reserve gaps.

Excluded as peripheral/redundant: full IAIABC batch/ack envelope handling, X12 148 transformations, medical bill adjudication/physical-fee schedule (separate UR/ICHRA subsystem), subrogation/third-party recovery, and the insurer-side 837/835. They are out of scope for a self-contained desk.

5. **State & Rules** — lifecycles, cross-entity rules, temporal rules.

- **Claim lifecycle**: REPORTED → PENDING_DETERMINATION → (ACCEPTED | DENIED) → AGREED → SETTLED → CLOSED. DENIED is terminal except reopening. `determine_compensability` picks ACCEPTED or DENIED; a DENIED claim cannot pay indemnity.

- **Compensability presumption (Cal. Lab. Code §5402)**: the employer has 90 days after a claim form is filed to investigate; failure to deny within 90 days creates a rebuttable presumption the injury is compensable. `determine_compensability` refuses a denial after `denial_deadline`.

- **First indemnity payment (LC §4650)**: first temporary-disability payment due within 14 days after knowledge of injury and disability; subsequent payments no more than 14 days apart. `record_benefit_payment` sets `complies_with_14day`.

- **Weekly benefit = 2/3 of Average Weekly Wage (LC §4653)**, capped at 2× the California state average weekly wage (SAWW) (LC §4453). `compute_average_weekly_wage` enforces the cap.

- **FROI / Form 5020**: employer must report a serious injury/fatality within 5 days (Form 5020) and a lost-time or above-first-aid medical injury promptly to the jurisdiction; `submit_froi` before the window lapses.

- **SROI**: any change (acceptance, denial, MMI, RTW, settlement) triggers a Subsequent Report within `sroi_update_days` (IAIABC Release 3). `submit_sroi` after a decision is required to keep the claim's transmission history complete; `check_compliance` flags a missing SROI.

- **Reserve vs paid**: incurred = paid-to-date + outstanding reserves; a payment may not exceed the open reserve for its class.

- **Return-to-work**: an ACCEPTED claim with a work-status release triggers `offer_return_to_work`; rejection with a known position advances vocational reserve.

- **Settlement gating**: `submit_settlement_to_board` requires a DRAFT settlement on an ACCEPTED claim; `record_board_approval` is the only path to SETTLED.

- **Employment-level**: `compute_experience_modification` consumes NCCI worksheet inputs and writes an effective-dated E-Mod; the E-Mod has a rating-effective window that appears in `list_deadlines`.

- **Temporal**: all deadlines derive on demand from `DeskProfile.today` and the California business-day/holiday calendar; a missed deadline flips a Deadline row to OVERDUE with the statute citation as consequence.

6. **Reference Data** — lookup tables shipped with 10–20 realistic entries each.

- **injury_types** — FROI set: `FT` Fatal, `LT` Lost-time, `MT` Medical-only, `PD` Permanent Disability, `AV` Aggregate (multiple).

- **cause_of_injury** (ANSI Z16.2 / IAIABC): `01` Struck by, `02` Struck against, `05` Caught in/under, `07` Fall to lower level, `08` Fall same level, `17` Overexertion, `21` Cumulative injury, `24` Motor vehicle, `31` Contact with temperature extremes.

- **nature_of_injury**: `02` Amputation, `06` Asphyxiation, `10` Contusion, `15` Electric shock, `20` Fracture, `22` Strain/Sprain, `26` Multiple injuries, `38` Mental stress.

- **body_part**: `010` Head, `200` Neck, `330` Shoulder, `420` Arm, `530` Wrist, `520` Hand, `740` Knee, `800` Foot, `900` Multiple.

- **occupational_code** (NCCI class/occupation): `8810` Clerical office, `9083` Data processing, `9101` Restaurant, `5022` Masonry, `5341` Machine shop, `7448` Janitorial, `0106` Landscape, `7380` Drivers.

- **jurisdictions**: CA, TX, NY, FL, IL, PA, OH, WA, plus monopolistic states (ND, OH, WA, WY) with `board_approval_required` and per-state window sizes.

- **provider_type**: TreatingEmployerDesignated, TreatingInjuredChoice, PanelQME, AME, SecondOpinion.

- **sroi_reason_code**: Acceptance, Denial, Return to Work, Modified Duty, MMI, Settlement, Suspension, Reopened.

- **settlement_type**: C_AND_R, STIPULATION, TRIAL.

- **reserve_class**: IND, MED, VOC, LIT.

- **claim_status** / **payment_type** / **work_status** vocabularies.

- **deadline_kind** rules: fROI_FILING, FIRST_INDEMNITY_PAYMENT, DENIAL_RESPONSE, SROI_UPDATE, BOARD_APPROVAL, RESERVE_REVIEW, EMOD_EFFECTIVE with due-offsets.

7. **Response Examples** — bodies the tools return, in the desk's conventions (ISO dates, USD money, `claim_id`/`payment_id` identifiers, string enums, IAIABC-style report codes).

Success — `determine_compensability` (ACCEPTED):
```json
{
  "claim_id": "WC-2026-0041",
  "claim_number": "SIE-2026-0041",
  "jurisdiction_code": "CA",
  "report_type": "FROI",
  "status": "ACCEPTED",
  "filing_status": "FILED",
  "date_of_injury": "2026-02-03",
  "knowledge_date": "2026-02-03",
  "average_weekly_wage": 1320.00,
  "weekly_benefit_rate": 880.00,
  "saww_cap": false,
  "indemnity_flag": "Y",
  "first_payment_due_date": "2026-02-17",
  "denial_deadline": "2026-05-04",
  "attorney_retained": false,
  "updated_at": "2026-02-05T09:14:00Z"
}
```

Success — `record_benefit_payment`:
```json
{
  "payment_id": "PAY-90012",
  "claim_id": "WC-2026-0041",
  "payment_date": "2026-02-12",
  "pay_period_start": "2026-02-04",
  "pay_period_end": "2026-02-17",
  "gross_amount": 1760.00,
  "deductions": 0.00,
  "net_amount": 1760.00,
  "payment_type": "TEMP_DISABILITY",
  "status": "ISSUED",
  "complies_with_14day": true
}
```

List / pagination envelope — `list_claims`:
```json
{
  "claims": [
    {
      "claim_id": "WC-2026-0041",
      "status": "ACCEPTED",
      "indemnity_flag": "Y",
      "date_of_injury": "2026-02-03",
      "weekly_benefit_rate": 880.00,
      "incurred": 45200.00
    },
    {
      "claim_id": "WC-2026-0038",
      "status": "PENDING_DETERMINATION",
      "indemnity_flag": "N",
      "date_of_injury": "2026-01-19",
      "weekly_benefit_rate": 0.00,
      "incurred": 1240.00
    }
  ],
  "total": 2,
  "limit": 20
}
```

Error envelope — denial after window lapse:
```json
{
  "error": {
    "code": "DENIAL_WINDOW_LAPSED",
    "message": "The 90-day investigation window (Cal. Lab. Code §5402) closed 2026-05-04; liability is presumed compensable.",
    "documentation": "California Labor Code §5402"
  }
}
```

Error envelope — payment exceeding reserve:
```json
{
  "error": {
    "code": "AMOUNT_EXCEEDS_RESERVE",
    "message": "Gross 5000.00 exceeds the open indemnity reserve of 2000.00 on claim WC-2026-0041.",
    "documentation": "independent adjuster reserve rules; check set_reserve"
  }
}
```