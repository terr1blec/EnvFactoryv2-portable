# Research Report — Renewable Row Compliance Desk

## 1. Direction

A single renewable-energy developer's right-of-way grant compliance desk for utility-scale solar, wind, and geothermal power projects on federal public lands, faithfully reproducing the FLPMA §501 (43 U.S.C. §1761) right-of-way program and its implementing regulations at 43 CFR Part 2800 (ROW) and Part 2880 (ROW grant administration).

It fills the one missing member of the existing BLM public-lands resource family: onshore oil & gas leasing (43 CFR 3100-3160), hardrock mining claims (43 CFR 3830), prior-appropriation water rights, and rangeland grazing (43 CFR 4100) are all covered, but no renewable-energy / power-generation siting-and-operations desk exists in any domain. It is fully self-contained: the operator is the grantee, the BLM field office is the counterparty whose decisions arrive as inbound records, and every dated obligation derives from GranteeProfile.today.

## 2. Overview

The desk belongs to one project developer/grantee holding a portfolio of BLM right-of-way grants for renewable energy projects. The root resource is the RowGrant — an issued right-of-way instrument over public-land parcels, carrying a term (default 30 years), capacity-based annual rent, stipulations, and a financial-assurance bond. Each grant is born from a RowApplication that the BLM screens (optionally competitively for Solar Energy Zones), reviews under NEPA, and approves through grant issuance; once active it drives an annual rent annuity, a construction → commercial-operation sequence gated by a construction bond, compliance inspections with cure periods, consented assignments, and an ending path via relinquishment/termination to decommissioning → reclamation → monitoring → bond release. The BLM field office is a counterparty; all obligations are derived from GranteeProfile.today.

## 3. Entities

### GranteeProfile
Singleton identity and the single simulated clock used for every derived date. Sources: 43 CFR 2800.5 definitions; provided as DeskProfile analog.
- `grantee_id` string — the developer's unique id.
- `legal_name` string — operating name.
- `state` string — state code.
- `federal_tax_id` string — EIN.
- `contact_email` string.
- `policy_windows` map — configurable statutory/policy window offsets (e.g., filing-fee due days, construction-start years, cure days, reclamation-monitoring years).
- `today` date — the simulated current date (ground truth for all computed deadlines).

### ReferenceTable
Controlled vocabularies and statutory constants (rates, fee schedule, codes) shipped with the desk; read via get_reference_data. - fields: `table`, `code`, `description`, `attributes`.

### LandParcel
The public-land parcels on which a project sits, referenced by an application/grant. Sources: 43 CFR 2880 grant description.
- `parcel_id` string.
- `state`, `county` string.
- `township_range_section` string — the public-land survey legal description.
- `acres` decimal.
- `land_status` enum [BLM, mixed] — indicates split state/private.
- `segregated` boolean — whether a segregation/withdrawal classifies the parcel for a use.
- `solar_energy_zone` string or null — SEZ designation if applicable.
- `status` enum [available, under_application, granted, closed].

### RowApplication
The application to BLM for a right-of-way grant (BLM Form 2800-18 / SF-299). Sources: 43 CFR 2804.20/2804.25 filing requirements.
- `application_id` string.
- `project_name` string.
- `project_type` enum [solar, wind, geothermal, energy_storage, transmission].
- `capacity_mw` decimal.
- `description_of_use` string. — proposed project description
- `parcel_ids` string[] — affected parcels.
- `plan_of_development` string — 10-year PoD.
- `filing_date` date.
- `filing_fee_usd` decimal.
- `filing_fee_paid` boolean.
- `filing_fee_due_date` date — derived (filing_date + filing_fee_days).
- `status` enum [draft, submitted, pending_fee, fee_paid, under_review, competitive_offer, accepted, rejected, withdrawn, granted].
- `competitive` boolean — whether BLM placed it in a competitive process.
- `offer_expires_on` date or null.
- `created_at`, `updated_at`.

### NepaRecord
The BLM's environmental review and decision on the application. Sources: NEPA (40 CFR) integrated by 43 CFR 2805 processing.
- `nepa_id` string.
- `application_id` string.
- `review_type` enum [categorical_exclusion, environmental_assessment, environmental_impact_statement].
- `started_at` date.
- `decision_type` enum [decision_record, record_of_decision].
- `decision_date` date.
- `finding` enum [fonsi, roe] — Finding of No Significant Impact / Record of Decision.
- `status` enum [pending, decision_issued, rejected].
- `conditions` string[] — mitigation measures folded into grant stipulations.

### RowGrant
The central aggregate: an issued right-of-way grant. Sources: 43 CFR 2885 (grant terms & conditions), 2885.12 (term), 2885.16 (rent).
- `grant_id` string.
- `grant_number` string — BLM-formatted grant number, e.g. `CA-69000-ROW-018`.
- `application_id` string.
- `project_name` string.
- `project_type` enum.
- `capacity_mw` decimal.
- `parcel_ids` string[].
- `effective_date` date.
- `term_years` integer (default 30).
- `expiration_date` date — derived.
- `stipulations` array[{code, description, status}].
- `annual_capacity_rent_usd` decimal — computed capacity × per-MW rate (43 CFR 2806 rent schedule).
- `minimum_annual_rent_usd` decimal.
- `annual_rent_usd` decimal — max(capacity rent, minimum).
- `bond_required_usd` decimal.
- `bond_placed` boolean.
- `construction_started` boolean.
- `construction_start_deadline` date — effective_date + construction_start_years.
- `commercial_operation_date` date or null.
- `status` enum [issued, bond_pending, under_construction, in_operation, suspended, terminated, relinquished].
- `created_at`, `updated_at`.

### RentalObligation
Per-grant annual rent duty due on each anniversary. Sources: 43 CFR 2885.16.
- `rental_id` string.
- `grant_id` string.
- `rental_year` integer.
- `amount_usd` decimal.
- `billing_date` date — anniversary billing date (advance payment).
- `due_date` date — billing_date.
- `late_fee_usd` decimal — computed after grace window.
- `paid_date` date or null.
- `receipt_ref` string.
- `status` enum [open, over_due, late, paid].
- `grace_days_before_late` integer.

### Bond
Financial assurance for construction and reclamation. Sources: 43 CFR 2886.10 (before construction), 2886.22 (reclamation).
- `bond_id` string.
- `grant_id` string.
- `bond_type` enum [construction, reclamation, commercial].
- `amount_usd` decimal.
- `surety` string.
- `effective_date` date.
- `expiration_date` date.
- `status` enum [required, placed, in_force, released, defaulted].

### ConstructionMilestone
Construction/project milestone gates. Sources: 43 CFR 2885 grant obligations and use requirement.
- `milestone_id` string.
- `grant_id` string.
- `milestone_type` enum [construction_start, foundation, racking, module_installation, zero_energy_interconnection, commercial_operation].
- `scheduled_date` date.
- `completed_date` date or null.
- `status` enum [scheduled, completed, missed, waived].

### ComplianceInspection
BLM inspections of the project. Sources: 43 CFR 2887 inspection/enforcement.
- `inspection_id` string.
- `grant_id` string.
- `inspection_date` date.
- `inspector` string.
- `finding` enum [compliant, minor_violation, serious_violation].
- `notes` string.
- `status` enum [scheduled, completed].

### NoncomplianceNotice
Written notice of noncompliance with a cure deadline, escalating to suspension then termination. Sources: 43 CFR 2887.10/.11.
- `notice_id` string.
- `grant_id` string.
- `issued_date` date.
- `grounds` string[].
- `cure_deadline` date — issued_date + cure_days.
- `cure_required` string.
- `status` enum [issued, cured, escalated_to_suspension].
- `resolved_date` date or null.

### Assignment
Consent-based transfer of the grant to a successor. Sources: 43 CFR 2887.12.
- `assignment_id` string.
- `grant_id` string.
- `transferor_id` string — grantee_id.
- `transferee_id` string — new grantee.
- `filed_date` date.
- `consent_status` enum [pending, approved, denied, void].
- `decision_date` date.
- `effective_date` date — date of BLM approval.

### Relinquishment
Voluntary surrender of the grant. Sources: 43 CFR 2887.13.
- `relinquishment_id` string.
- `grant_id` string.
- `filed_date` date.
- `acceptance_date` date.
- `outstanding_obligations` boolean — whether rent/bond remain.
- `status` enum [filed, accepted, withdrawn].

### TerminationRecord
Loss of the grant by BLM termination for noncompliance or non-use. Sources: 43 CFR 2887.11.
- `termination_id` string.
- `grant_id` string.
- `reason` string — noncompliance, non_use, expiry.
- `notice_date` date.
- `termination_date` date.
- `status` enum [proposed, terminated].

### ReclamationPlan
Decommissioning and reclamation obligations on an ended grant. Sources: 43 CFR 2886.22, BLM restoration standards.
- `plan_id` string.
- `grant_id` string.
- `decommission_date` date.
- `reclamation_due_date` date.
- `status` enum [not_started, reclaiming, reclaimed].

### ReclamationMonitoring
The post-reclamation monitoring period (default 5 years for vegetation) before bond release. Sources: 43 CFR 2886.30, BLM reclamation monitoring.
- `monitoring_id` string.
- `plan_id` string.
- `monitoring_start_date` date.
- `monitoring_end_date` date — start + monitoring_years.
- `annual_reports` integer.
- `success_criteria_met` boolean.
- `status` enum [ongoing, complete].

### Deadline
Derived, never-stored obligation row computed against GranteeProfile.today; surfaced by list_deadlines and attached to row-grant reads as next_deadline.
- `deadline_id`, `kind`, `subject_type`, `subject_id`, `obligation`, `regulation`, `basis_date`, `due_date`, `days_remaining`, `status`, `consequence`.

### GrantEvent
Append-only audit ledger mirroring every state advance. - `event_id`, `kind`, `subject_type`, `subject_id`, `created_at`, `payload`.

## 4. Tools

(29 tools. Each: goal, parameters, behavior, return, errors.)

1. **get_grantee_profile** — Read grantee identity, policy_windows, and today; the precondition for every derived date. Returns the profile. 
2. **get_reference_data** — Return a controlled vocabulary/constants table before authoring. Params: `table`, `query`, `limit`.
3. **search_land_parcels** — Discover qualifying public-land parcels by state/SEZ/status to attach to an application. Params: `state`, `solar_energy_zone`, `status`, `limit`.
4. **create_row_application** — File a right-of-way application (BLM Form 2800-18) with project, capacity, parcels, PoD; opens the filing-fee window and sets status to pending_fee. Params: `project_name`, `project_type`, `capacity_mw`, `description_of_use`, `parcel_ids`, `plan_of_development`, `filing_date`. Return: RowApplication. Errors: invalid parcel, invalid project_type, parcel already under_application.
5. **get_row_application** — Read one application aggregate. Param: `application_id`.
6. **list_row_applications** — Queue/filter of applications by status/type/due (filing fee). Params: `status`, `project_type`, `fee_overdue_only`, `limit`.
7. **pay_filing_fee** — Pay the filing fee, advancing the application to fee_paid and triggering BLM screening. Param: `application_id`, `amount_usd`. Errors: `fee_not_due`, `amount_mismatch`.
8. **record_blm_screening** — Record the BLM's screening outcome: route to standard processing, mark as competitive with an offer (offer_expires_on), or reject. Param: `application_id`, `outcome` [standard, competitive, rejected], `offer_expires_on`, `notes`. Errors: wrong application state.
9. **record_nepa_decision** — Record the BLM's NEPA decision (Decision Record / ROD, finding, conditions), advancing the application ready-to-issue. Param: `application_id`, `review_type`, `decision_type`, `decision_date`, `finding`, `conditions`. Errors: not under_review.
10. **receive_grant_issuance** — Record the BLM's issuance of the grant; creates the RowGrant from the application, computes rent and required bond, sets constructor-start deadline. Param: `application_id`, `issue_date`, `term_years` (default 30). Errors: application not ready, file not in order.
11. **get_row_grant** — Read one grant aggregate with rent, bonds, milestones, inspections, assignments, and next_deadline. Param: `grant_id`.
12. **list_row_grants** — Portfolio queue by status/type/rent-due. Params: `status`, `project_type`, `rent_due_before`, `limit`.
13. **compute_rental_obligation** — Generate/refresh the current rental-year obligation for a grant. Param: `grant_id`, `rental_year`. Return the obligation.
14. **pay_rental** — Pay an open rental obligation before/on due date; late payment adds a late fee and flags termination risk (43 CFR 2885.16). Param: `rental_id`, `amount_usd`, `paid_date`. Errors: `rent_not_due`, `amount_mismatch`.
15. **place_bond** — Place a construction/reclamation bond before construction authorization (43 CFR 2886.10). Param: `grant_id`, `bond_type`, `amount_usd`, `surety`, `effective_date`, `expiration_date`. Errors: bond already in force; amount below required.
16. **list_bonds** — Query bonds by grant/type/status. Params: `grant_id`, `bond_type`, `status`, `limit`.
17. **record_construction_milestone** — Record completion of a construction milestone; requires construction_start milestone after a bond is in force; unlocks commercial_operation. Param: `grant_id`, `milestone_type`, `scheduled_date`, `completed_date`. Errors: `bond_required_for_construction`, `milestone_out_of_order`.
18. **record_commercial_operation** — Record the project's commercial-operation date; requires construction bond, construction started within deadline, milestones complete. Param: `grant_id`, `commercial_operation_date`. Errors: not authorized; construction not started by deadline.
19. **record_inspection** — Record a BLM inspection finding on the operation. Param: `grant_id`, `inspection_date`, `finding` [compliant, minor_violation, serious_violation], `notes`. A serious finding auto-creates a NoncomplianceNotice.
20. **respond_to_noncompliance** — Cure a noncompliance notice or fail (escalate to suspension/termination). Params: `notice_id`, `action` [cure, no_cure], `cure_date`, `remediation_notes`. Errors: notice already resolved; past cure deadline.
21. **file_assignment** — File an assignment of the grant to a successor for BLM consent. Param: `grant_id`, `transferee_id`, `filed_date`. Errors: no current transferee record; grant not assignable.
22. **record_assignment_approval** — Record BLM's consent decision; on approval the transferee becomes the grantee (43 CFR 2887.12). Params: `assignment_id`, `decision` [approved, denied], `decision_date`. Errors: assignment not pending; no consent → void.
23. **relinquish_grant** — Voluntarily surrender the grant (43 CFR 2887.13), surface outstanding rent/bond, open the decommissioning→reclamation path. Param: `grant_id`, `filed_date`.
24. **record_termination** — Record BLM termination (for noncompliance, non-use, or expiry) and open reclamation if reclamation is owed. Params: `grant_id`, `reason`, `termination_date`.
25. **commence_reclamation** — Start decommissioning/reclamation on an ended grant, setting the reclamation due date. Param: `plan_id`, `decommission_date`.
26. **record_reclamation_monitoring** — Record annual monitoring success; once success criteria met and monitoring window lapses, mark bond release eligible (43 CFR 2886.30). Param: `monitoring_id`, `annual_report`, `criteria_met`.
27. **request_bond_release** — Request final bond release after reclamation success + monitoring; records release. Param: `bond_id`, `release_date`. Errors: monitoring incomplete.
28. **list_deadlines** — The derived dated-obligation inventory across all obligations, computed against today. Params: `kind`, `subject_id`, `horizon_days`, `include_overdue`.
29. **check_compliance** — Audit sweep recomputing all clocks and flagging violations/warnings with 43 CFR citations and consequences. Params: `grant_id`, `horizon_days`.

**Excluded source operations (redundant/peripheral):** BLM-internal processing-timeframe deadlines, cost-recovery/reimbursement billing (§2808), the separate ROW lines for roads/pipelines/telecom/ditches that are a different program within Part 2880, and general SF-299 non-energy filings. The BLM's own rental-announcement letters (arrive as computed obligations) and paper Form 2800-18 intake are collapsed into create_row_application.

## 5. State & Rules

### RowApplication state machine
draft → submitted → pending_fee → fee_paid → under_review → competitive_offer → granted | rejected; with withdraw path to withdrawn.
- **Filing-fee rule (43 CFR 2804.25):** filing fee must be paid within `filing_fee_days` (default 90) of filing; otherwise the application is deemed abandoned/lapses to withdrawn.
- **Competitive rule:** if record_blm_screening sets competitive, the application can only proceed to grant after the offer is accepted before `offer_expires_on` (BLM competitive process for Solar Energy Zones); otherwise rejected.

### RowGrant state machine
issued → bond_pending → under_construction → in_operation → (suspended) → terminated | relinquished.
- **Construction-bond gate (43 CFR 2886.10):** construction_start cannot be recorded unless a construction bond of ≥ `bond_required_usd` is in force. This is the primary cross-entity gate.
- **Use / construction-start rule:** construction must begin by `construction_start_deadline` (effective_date + `construction_start_years`, default 3). If not begun, BLM may terminate for non-use (43 CFR 2887.11).
- **Commercial-operation gate:** record_commercial_operation requires construction started within the deadline and all prior milestones complete.

### Annual rent (43 CFR 2885.16)
- A RentalObligation is generated each rental year, due in advance on the anniversary `billing_date`.
- Payment by the due date keeps the grant current. Late payment (after `grace_days_before_late`, default 30) accrues a late fee (`late_fee_usd`) and flags termination risk.
- **Non-payment escalation:** an open rent past due triggers a written NoncomplianceNotice → 30-day cure → suspension → termination (43 CFR 2887.10/.11).

### Rents amount
annual_rent_usd = max(capacity_mw × per-MW-rate(project_type), minimum_annual_rent). Rates/minimum come from ReferenceTable `capacity_rent_rates` per the BLM rent schedule (43 CFR 2806).

### Compliance (43 CFR 2887)
- A serious finding on an inspection auto-issues a NoncomplianceNotice with `cure_deadline` = issued + `cure_days` (default 30).
- Failure to cure within the deadline escalates to suspension; continued noncompliance → termination.
- Minor violations are recorded without a notice.

### Assignment (43 CFR 2887.12)
- A grant may be assigned only with BLM consent. Filing without consent leaves the assignment pending; an un-consented assignment is void. On approval, the transferee becomes grantee and a new GranteeProfile identity is recorded. Consent decision expected within `assignment_decision_days` (default 60).

### Ending & reclamation-recovery (43 CFR 2886, 2887)
- Relinquishment (2887.13) or termination opens the decommission/reclamation path; outstanding rent and bond are surfaced.
- Reclamation must be completed by `reclamation_due_date`, then monitored for `monitoring_years` (default 5) with annual reports; success criteria must be met before bond release (43 CFR 2886.30).
- Bond release is allowed only after reclamation success + monitoring window.

### Temporal derivation
Every Deadline is derived on demand from GranteeProfile.today; statuses (overdue, due, at-risk) and days_remaining are recomputed, never stored. GrantEvent appends on each state change for audit.

## 6. Reference Data

### project_types
solar; wind; geothermal; energy_storage; transmission.

### grant_statuses
issued; bond_pending; under_construction; in_operation; suspended; terminated; relinquished.

### application_statuses
draft; submitted; pending_fee; fee_paid; under_review; competitive_offer; granted; rejected; withdrawn.

### milestone_types
construction_start; foundation; racking; module_installation; zero_energy_interconnection; commercial_operation.

### bond_types
construction; reclamation; commercial.

### stipulation_categories
DESIGN; CULTURAL; WILDLIFE; WATER; FIRE; TRANSPORT; HAZMAT; RECLAMATION; PUBLIC_ACCESS; NOISE.

### capacity_rent_rates (per-MW annual rent by type, USD; shipped per the BLM rent schedule, 43 CFR 2806)
solar 3520 / wind 3000 / geothermal 2800 / energy_storage 2500 / transmission 2200; minimum_annual_rent_usd = 2500 (all).

### noncompliance_types
untimely_rent; unpermitted_construction; bond_lapse; vegetation_mortality; cultural_disturbance; water_violation; public_access_denied; missing_report.

### inspection_findings
compliant; minor_violation; serious_violation.

### fee_constants
filing_fee_usd 14600; filing_fee_days 90; construction_start_years 3; cure_days 30; assignment_decision_days 60; monitoring_years 5; grace_days_before_late 30.

## 7. Response Examples

### Success — get_row_grant
(Presented in the desk's JSON-ish conventions.)

```json
{
  "grant_id": "ROW-GR-2026-0142",
  "grant_number": "CA-69000-ROW-018",
  "application_id": "ROW-APP-2025-0127",
  "project_name": "Sierra Dawn Solar Array",
  "project_type": "solar",
  "capacity_mw": 250,
  "parcel_ids": ["CA-PARCEL-221", "CA-PARCEL-223"],
  "effective_date": "2026-03-15",
  "term_years": 30,
  "expiration_date": "2056-03-14",
  "stipulations": [
    {"code": "WILDLIFE", "description": "No construction during desert tortoise mating season", "status": "active"}
  ],
  "annual_rent_usd": 880000,
  "minimum_annual_rent_usd": 2500,
  "bond_required_usd": 8500000,
  "bond_placed": false,
  "construction_started": false,
  "construction_start_deadline": "2029-03-15",
  "commercial_operation_date": null,
  "status": "bond_pending",
  "next_deadline": {
    "deadline_id": "DL-2026-0881",
    "kind": "rent",
    "obligation": "Annual rent due",
    "regulation": "43 CFR 2885.16",
    "basis_date": "2026-03-15",
    "due_date": "2027-03-15",
    "days_remaining": 210,
    "status": "open"
  },
  "created_at": "2025-03-15T09:00:00Z",
  "updated_at": "2026-03-15T09:00:00Z"
}
```

### List — list_row_grants
```json
{
  "data": [
    {
      "grant_id": "ROW-GR-2026-0142",
      "grant_number": "CA-69000-ROW-018",
      "project_name": "Sierra Dawn Solar Array",
      "project_type": "solar",
      "capacity_mw": 250,
      "status": "bond_pending",
      "annual_rent_usd": 880000,
      "next_rent_due_date": "2027-03-15",
      "days_until_rent_due": 210
    },
    {
      "grant_id": "ROW-GR-2022-0031",
      "grant_number": "NV-89000-ROW-004",
      "project_name": "Basin Breeze Wind",
      "project_type": "wind",
      "capacity_mw": 120,
      "status": "in_operation",
      "annual_rent_usd": 360000,
      "next_rent_due_date": "2026-06-01",
      "days_until_rent_due": -18
    }
  ],
  "pagination": {"cursor": "MTAw", "limit": 20, "total": 2}
}
```

### Error — pay_rental (rent not open)
```json
{
  "error": {
    "code": "rent_not_due",
    "message": "No rental obligation is open for grant ROW-GR-2026-0142 in rental year 2027.",
    "details": {
      "grant_id": "ROW-GR-2026-0142",
      "rental_year": 2027,
      "obligation_status": "paid",
      "statute": "43 CFR 2885.16"
    }
  }
}
```

### Error — record_construction_milestone (bond gate)
```json
{
  "error": {
    "code": "bond_required_for_construction",
    "message": "A construction milestone cannot be recorded before a construction bond is in force.",
    "details": {
      "grant_id": "ROW-GR-2026-0142",
      "milestone_type": "construction_start",
      "bond_placed": false,
      "bond_required_usd": 8500000,
      "statute": "43 CFR 2886.10"
    }
  }
}
```