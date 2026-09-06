# Research Report — Claims Estimate Review & Coaching Workspace (XactAnalysis-style)

## 1. Direction
A **property-claims estimate review workspace** reproducing Verisk's XactAnalysis Estimate Review Queue: a junior adjuster's draft Xactimate-style estimate and loss notes are returned for desk review, flagged by XactXpert-style audit rules, and reviewed by a senior adjuster who approves/rejects items and leaves **coaching annotations that highlight coverage and scoping gaps**. This fills the domain gap of insurance claims adjusting/QA — no existing environment covers claims, loss estimation, coverage, or peer-review collaboration.

## 2. Overview
The workspace connects three real systems' data models: **claims and policy coverages** (Guidewire ClaimCenter Cloud API shapes), **estimates and line items** (Verisk Xactimate structure), and **review/collaboration workflows** (Verisk XactAnalysis). A claim is reported with a policy that carries coverages (Dwelling, Other Structures, Personal Property, Loss of Use…) each with limits, sublimits, settlement basis (RCV/ACV), and deductible. An **assignment** is sent to a junior adjuster, who writes a draft **estimate** (line items with Cat/Sel codes, quantities, units, prices, depreciation, O&P) plus **loss notes**, then returns it. XactXpert-style **audit rules** flag scoping issues; **review-queue rules** route the returned estimate to a reviewer. The reviewer accepts the review, walks the Documents/Photos/Sketches/line-item tabs, approves or rejects items, and posts **coaching annotations** tagged by gap type (coverage gap, scoping gap, pricing, documentation, coaching tip). The adjuster revises and resubmits a corrected estimate; the reviewer completes the review as *Estimate Reviewed* or *Estimate Reviewed with Exceptions*.

## 3. Entities
Only entities required by the core use cases are listed. Field names are snake_case; every entity traces to a source named in parentheses.

### 3.1 user (XactAnalysis User Administration; roles from Estimate Review Queue article)
Purpose: human participants with application rights (Estimate Reviewer, Estimate Review Administrator, Collaborator, Desk Adjuster).
- `id` (string) — unique identifier.
- `xactnet_address` (string) — network address used for assignment routing and notifications (XactAnalysis sends update-status notifications "by email or XactNet address").
- `name` (string), `email` (string).
- `role` (enum: `junior_adjuster`, `reviewer`, `review_admin`, `claim_rep`) — maps to application rights: reviewers see only estimates assigned to them; administrators see all estimates.

### 3.2 claim (Guidewire ClaimCenter `Claim` resource + X12 cause codes)
Purpose: the reported loss; the top-level record everything hangs off.
- `id` (string, e.g. `demo_sample:8037`) — ClaimCenter-style public ID.
- `claim_number` (string, e.g. `235-53-373906`) — displayed claim number.
- `policy_number` (string) — required ("Each claim contains at minimum a policy number").
- `loss_date` (date-time) — date of loss.
- `loss_cause` (enum, X12 Cause of Loss codes) — e.g. `WND` windstorm, `HAL` hail, `FIR` fire, `WTR` water/steam, `LGT` lightning, `FRZ` freezing, `THF` theft, `VMM` vandalism.
- `loss_type` (enum: `property`, `contents`, `liability`, `loss_of_use`) — ClaimCenter `LossType`.
- `status` (enum: `open`, `closed`, `reopened`) — file status lifecycle.
- `insured` (object: name, address) — ClaimCenter `insured` contact.
- `desk_adjuster_id` (string, nullable) — XactAnalysis "Desk Adjuster" queue-rule criterion.
- `cat_code` (string, nullable) — catastrophe code used in queue rules.
- `deductible` (money, default `0`) — ClaimCenter coverage term / Xactimate Claim Info deductible.

### 3.3 coverage (Guidewire `Coverage` object + X12 Coverage Code List)
Purpose: a policy coverage with terms; the target of coverage-gap coaching.
- `id` (string, e.g. `cc:7007`) — coverage object id on the policy.
- `coverage_type` (enum, X12 Coverage Code List) — `Dwell`, `OS`, `PP`, `LOU`, `PL`, `MEDPM`, `SEWER`, `BOLAWB`, `WINDX`, `THEFT`, `ERQK`, `SINKS`, `FVREP`, `PPREP`.
- `name` (string, human name, e.g. "Dwelling (Coverage A)").
- `limit` (money) — coverage limit.
- `sublimit` (money, nullable) — sublimit for special categories (Xactimate "Create sublimits").
- `settlement_basis` (enum X12 Valuation Type: `RCV`, `ACV`, `GUA`) — replacement cost vs. actual cash value vs. guaranteed.
- `deductible` (money) — deductible attached to the coverage ("deductible handling works only when the exposure is associated with the appropriate coverage").
- `coinsurance`/`terms` (free-form) — optional.

### 3.4 assignment (XactAnalysis assignment + Statuses)
Purpose: the unit of work sent to an adjuster and tracked through review.
- `id` (string), `claim_id` (string), `estimate_id` (string, nullable) — current estimate.
- `assignee_id` (string) — junior adjuster (Xactimate user).
- `sent_date`, `received_date` (date-time) — "Received: the date the assignment was first sent to an adjuster or contractor."
- `status` (enum, XactAnalysis statuses): `in_queue`, `assignment_received`, `delivered`, `returned`, `corrected`, `cancelled`, `rejected`, `file_closed`, `file_reopened`.
- `workflow_status` (enum, optional): `covered_loss`, `partial_denial`, `denied`, `attention_needed`.
- `review_status` (enum): `not_in_review`, `in_queue`, `not_yet_reviewed`, `review_pending`, `review_accepted`, `reviewed`, `reviewed_with_exceptions`, `estimate_review_complete`, `estimate_review_complete_with_exceptions`, `estimate_rejected`.
- `is_test` (bool, default `false`) — claims starting with `9999` or `Test` are test assignments and excluded from analytics (XactAnalysis Getting Started).
- `reviewer_id` (string, nullable), `reviewer_assigned_at` (date-time).

### 3.5 estimate (Xactimate estimate document + DocuSketch summary)
Purpose: the draft/corrected estimate under review.
- `id` (string), `assignment_id` (string), `estimate_number` (string) — "unique identifier ... in case of revisions or additional supplements."
- `version` (int) — increments on each corrected upload.
- `price_list` (string, e.g. `OHCO8X_APR24`) — "state, region, version, month and year" naming.
- `claim_info` (object): `deductible`, `coverage_type` (X12 code), `op_percent` (default `10` overhead / `10` profit), `tax_rate`.
- `totals` (object): `subtotal`, `op`, `tax`, `rcv`, `depreciation`, `acv`, `final_value`. Formula: **Subtotal + O&P + Tax = RCV − Depreciation = ACV − Deductible = Final Value**.
- `trades` (set of X12 trade codes) — derived from line items; count drives the three-trade rule.
- `returned_at`, `corrected_at` (date-time, nullable).

### 3.6 line_item (Xactimate line item; X12 trade codes)
Purpose: a scoped task with quantity/unit/price; the unit of approve/reject and annotation targeting.
- `id` (string), `estimate_id` (string), `sequence` (int) — resequence order.
- `category` (enum, X12 Trade Codes / Xactimate categories): `RFAR`, `SDV`, `SFG`, `GUTTER`, `DRY`, `FCP`, `FCW`, `PNT`, `PLB`, `ELE`, `WTR`, `CLN`, `DER`, `DET`, `FEE`, `TEX`, `WDN`, `HVC`.
- `selector` (string) — Xactimate Cat/Sel code, e.g. `RFG 240` (laminated shingle R&R), `RFG RIDGC`, `RFG STARTER`, `RFG DRIP`, `RFG IWS`, `RFG FELT`, `RFG SYN`, `RFG STEEP`, `RFG HIGH`, `RFG 3TAB`.
- `description` (string) — scope description.
- `quantity` (number), `unit` (enum: `SF`, `LF`, `SQ`, `EA`, `HR`, `MO`, `Load`) — "one square = 100 sq ft"; wrong units are a 100× pricing error.
- `unit_price` (money), `total` (money = quantity × unit_price).
- `tax` (money), `op` (money), `depreciation` (money), `rcv`, `acv` (money) — per-item columns.
- `tag` (set of string) — Xactimate item tags.
- `coverage` (X12 coverage code, nullable) — optional coverage mapping used for coverage-gap checks.
- `custom` (bool, default `false`) — custom item not in price list; carriers scrutinize these.

### 3.7 loss_note (XactAnalysis assignment notes / Xactimate narrative)
Purpose: the junior adjuster's loss description and observations; reviewed alongside the estimate.
- `id`, `assignment_id` (string), `author_id` (string), `created_at` (date-time).
- `body` (text) — note text.
- `visibility` (enum: `internal`, `shared`) — notes visible to carrier vs. adjuster.

### 3.8 document (XactAnalysis Documents/Photos/Sketches tabs)
Purpose: desk-audit evidence; each document is individually approve/reject-able.
- `id`, `assignment_id` (string), `kind` (enum: `photo`, `report`, `sketch`, `invoice`), `name` (string), `uploaded_by` (string), `uploaded_at` (date-time).
- `decision` (enum: `pending`, `approved`, `rejected`).

### 3.9 review (Estimate Review Queue entry; XactAnalysis statuses)
Purpose: tracks one reviewer's pass over a returned estimate.
- `id`, `assignment_id`, `reviewer_id` (string).
- `status` (enum, see assignment.review_status).
- `carrier_review_status` / `provider_review_status` (enum, nullable) — carrier and service provider can review the same estimate simultaneously without affecting each other's reviews.
- `accepted_at`, `completed_at` (date-time).
- `outcome` (enum: `reviewed`, `reviewed_with_exceptions`, `rejected`) — set at Complete Review.

### 3.10 coaching_annotation (review comments; Xactimate annotations + XactAnalysis update-status notes)
Purpose: the coaching layer — reviewer feedback targeted at a line item, document, section, or the whole estimate, tagged by gap type.
- `id`, `review_id`, `author_id` (string), `created_at`, `updated_at`.
- `target_type` (enum: `line_item`, `document`, `estimate`, `loss_note`), `target_id` (string, nullable).
- `category` (enum): `coverage_gap`, `scoping_gap`, `pricing`, `documentation`, `coaching_tip`.
- `severity` (enum: `info`, `warning`, `blocker`).
- `body` (text) — coaching text.
- `status` (enum: `open`, `addressed`, `resolved`) — adjuster marks addressed; reviewer resolves.
- `reference` (object, nullable) — e.g. code citation `IRC R905.2.8.5` for drip edge, or policy coverage code.

### 3.11 audit_alert (XactXpert rule alerts)
Purpose: automated scoping/coverage findings surfaced on the estimate.
- `id`, `estimate_id` (string), `rule` (string), `severity` (`warning`/`error`), `description` (string), `affected_line_item_ids` (string[]), `status` (enum: `open`, `bypassed`, `resolved`).
- XactXpert alerts can be bypassed ("Can I bypass alerts?" — Xactimate help).

### 3.12 queue_rule (XactAnalysis Estimate Review Queue Rules)
Purpose: determines which returned estimates enter the review queue and auto-assigns reviewers.
- `id`, `name`, `description`, `priority` (enum: `none`, `1`, `2`) — "The rules filter estimates based on priority."
- `conditions` (object): `peril` (X12 cause), `coverage_type` (X12), `policy_type`, `cat_code`, `desk_adjuster`, `postal_code`, `estimate_value_min/max`, `op_required` (bool), `min_trades`, `audit_violation_count_min`, `price_list_deviation` (bool), `percentage_to_queue` (int), `random_1_of_n` (int).
- `auto_assign_reviewer_id` (string, nullable), `client_approval` (enum: `manual`, `auto_approve`).

## 4. Tools
29 tools. Names are snake_case; source operations are cited. Excluded as peripheral: Xactimate sketch construction, price-list editor, payment queue, XactInsights analytics, bulk CSV assignment import, referral/reassignment clones, video collaboration, flood statuses, EDI file transport, and Guidewire's full CRUD/typelist/admin endpoints.

### Claims & policy (Guidewire ClaimCenter Cloud API)
1. **create_claim** — open a claim (POST /claims). Params: `policy_number`, `insured` (name/address), `loss_date`, `loss_cause`, `loss_type`, `deductible`, `desk_adjuster_id?`, `cat_code?`. Returns created `claim`. Errors: 400 invalid loss_cause; 422 missing policy.
2. **get_claim** — GET /claims/{claimId}. Params: `claim_id`. Returns claim with coverages summary. Errors: 404.
3. **list_claims** — GET /claims with filters (`status`, `loss_cause`, `from_date`, `to_date`, `desk_adjuster_id`). Returns claim collection (Guidewire list envelope).
4. **get_policy_coverages** — GET /claims/{claimId}/policy/coverages. Params: `claim_id`, `fields?`. Returns the policy's coverages with `coverage_type`, `limit`, `sublimit`, `settlement_basis`, `deductible` (mirrors Guidewire `GET /claims/{id}/policy/vehicle-risk-units` returning coverages). Errors: 404 no policy.

### Assignments (XactAnalysis Send Work Assignment / Search / ERQ)
5. **send_assignment** — create and send an assignment to a junior adjuster (Send Work Assignment form / EDI). Params: `claim_id`, `assignee_id`, `peril`, `coverage_type`, `notes?`. If claim_number starts with `9999`/`Test`, marks `is_test=true` (excluded from analytics). Sets status `assignment_received`/`in_queue`. Errors: 400 unknown assignee; 409 already assigned.
6. **get_assignment** — assignment detail (Assignment Detail page). Params: `assignment_id`, `fields?`. Returns status, workflow status, review status, estimate summary, reviewer. Errors: 404.
7. **list_assignments** — search assignments (XactAnalysis Search). Params: `status?`, `review_status?`, `claim_id?`, `assignee_id?`, `reviewer_id?`, `from_date?`, `to_date?`. Returns collection.
8. **add_to_review_queue** — manually add an assignment to the Estimate Review Queue ("Select an Action → Add to Estimate Review Queue"). Params: `assignment_id`. Sets `review_status=not_yet_reviewed`. Errors: 409 already queued.
9. **assign_reviewer** — assign/unassign a reviewer (ERQ "Assign/Unassign Estimate Reviewer"; also assigns from Assignment Detail). Params: `assignment_id`, `reviewer_id?` (omit to unassign). Sets `review_status=review_pending`, `reviewer_assigned_at`. Errors: 400 reviewer lacks Estimate Reviewer right.

### Estimate authoring (Xactimate draft/correction; XactAnalysis Return)
10. **submit_estimate** — junior adjuster returns the draft estimate + loss notes for review (Xactimate "Return an assignment to XactAnalysis"). Params: `assignment_id`, `price_list`, `line_items` (array), `loss_notes` (array), `deductible?`, `coverage_type?`, `op_percent?` (default 10/10), `tax_rate?`, `documents?`. Computes totals, derives trades, sets status `returned`; if review-queue rules match, enters queue (`review_status=not_yet_reviewed`). Errors: 400 line item invalid (bad selector/unit/quantity ≤ 0); 409 assignment not in a returnable state.
11. **submit_corrected_estimate** — upload corrected estimate (status `corrected`; "Corrected: the date and time the corrected estimate is uploaded"). Params: `assignment_id`, `line_items`, `price_list?`, `loss_notes?`. Increments `estimate.version`; resets item decisions to pending for changed items; status `corrected`. Errors: 409 not in `returned`/`corrected` state.
12. **get_estimate** — GET estimate with line items + totals (Xactimate Estimate reports / Claim Summary). Params: `estimate_id`, `fields?`. Returns estimate object incl. `totals` and `trades`. Errors: 404.
13. **add_line_item** — add a line item to the draft (Xactimate "Adding line items"; X1 item properties). Params: `estimate_id`, `category`, `selector`, `description`, `quantity`, `unit`, `unit_price?`, `coverage?`, `custom?`. Recomputes totals. Errors: 400 invalid category/unit.
14. **update_line_item** — edit quantity/unit/price/tag/coverage (Xactimate "Edit line item properties", "Adjust the calculation of an item by quantity, unit, or price"). Params: `line_item_id`, any of `quantity`, `unit`, `unit_price`, `coverage`, `tag`, `description`. Recomputes totals. Errors: 404; 400 invalid value.
15. **remove_line_item** — delete a line item. Params: `line_item_id`. Errors: 404; 409 item already decisioned in an active review.
16. **add_loss_note** — append a loss note (XactAnalysis assignment notes; Xactimate Narrative). Params: `assignment_id`, `body`, `visibility?`. Errors: 404.
17. **list_loss_notes** — get notes for an assignment. Params: `assignment_id`, `visibility?`. Returns list.
18. **attach_document** — upload a photo/report/sketch for the desk audit (XactAnalysis Documents/Photos/Sketches tabs). Params: `assignment_id`, `kind`, `name`. Sets `document.decision=pending`. Errors: 400 bad kind.

### Audit (XactXpert rules engine)
19. **run_estimate_audit** — run the rule engine against the estimate and return new alerts (XactAnalysis "Smart reviews for potential scoping issues" / XactXpert alerts). Params: `estimate_id`, `rules?` (subset). Produces `audit_alert` rows (see Reference Data §7) for: missing O&P with 3+ trades, missing starter/ridge/drip on full roof R&R, missing ice & water shield in cold climate, wrong shingle class, no waste factor, sublimit exceeded, contents under dwelling coverage, O&L upgrade without `BOLAWB`, price-list deviation, deductible not applied. Errors: 404.
20. **list_audit_alerts** — list alerts for an estimate/assignment. Params: `estimate_id?`, `status?`, `severity?`. Returns alerts (XactXpert Reports / Rule Alerts worksheet).

### Review & coaching (XactAnalysis Estimate Review Queue)
21. **accept_review** — reviewer accepts the assigned review ("Accept Review" in Workflow Status; Update Status to Review Accepted, optional note). Params: `assignment_id`, `note?`. Sets `review_status=review_accepted`, `review.accepted_at`. Errors: 409 not assigned to this reviewer / not review_pending.
22. **approve_item** — approve checked items in a tab (documents, photos, sketches, line items): "Approve Item(s)". Params: `assignment_id`, `item_ids` (line_item/document ids). Errors: 400 item not reviewable; 409 review not accepted.
23. **reject_item** — "Reject Item(s)"; requires at least one coaching annotation or note referencing the item (rule: rejected items must be explained). Params: `assignment_id`, `item_ids`, `reason?`. Errors: 422 no explanation provided.
24. **add_coaching_annotation** — the core coaching tool: post an annotation to a line item/document/estimate/loss note, tagged by gap type. Params: `assignment_id`, `target_type`, `target_id?`, `category` (`coverage_gap` | `scoping_gap` | `pricing` | `documentation` | `coaching_tip`), `severity`, `body`, `reference?`. Errors: 400 unknown target; 422 empty body.
25. **list_review_annotations** — list annotations on an assignment (optionally filtered by category/severity/status). Params: `assignment_id`, `category?`, `status?`. Returns list.
26. **update_annotation_status** — adjuster marks `addressed` (with reply note); reviewer marks `resolved`. Params: `annotation_id`, `status`, `reply?`. Errors: 409 invalid transition (only open→addressed→resolved; only the reviewer resolves).
27. **complete_review** — Complete Review with outcome (`Estimate Reviewed` or `Estimate Reviewed with Exceptions`, with note and optional notify of assignee by email/XactNet address). Params: `assignment_id`, `outcome`, `note?`, `notify_assignee?` (default true). Sets `review_status=estimate_review_complete[_with_exceptions]` or `estimate_rejected`; requires all rejected items have annotations (else 422). Errors: 409 review not accepted.

### Administration & lifecycle (XactAnalysis Queue Admin / Statuses)
28. **create_queue_rule** — admin defines an Estimate Review Queue rule (Queue Admin → Add New Rule; criteria from the Add Queue Rule dialog). Params: `name`, `conditions` (peril, coverage_type, cat_code, desk_adjuster, estimate_value_min/max, op_required, min_trades, audit_violation_count_min, price_list_deviation, percentage_to_queue), `priority`, `auto_assign_reviewer_id?`, `client_approval?`. Errors: 400 no conditions.
29. **update_assignment_status** — lifecycle/recovery statuses (File Closed/Reopened, Covered Loss/Partial Denial/Denied, Cancel). Params: `assignment_id`, `status` (`file_closed` | `file_reopened` | `covered_loss` | `partial_denial` | `denied` | `cancelled`), `note?`. Errors: 409 invalid transition (file_closed only after review complete; reopened only from closed).

## 5. State & Rules

### 5.1 Assignment lifecycle (XactAnalysis Statuses)
`in_queue → assignment_received → delivered → returned → corrected ⇄ returned → … → file_closed`, with `cancelled`/`rejected` terminal-from-most-states and `file_reopened` from `file_closed`. Automatic stamps: `returned` on first estimate upload; `corrected` on each corrected upload; `delivered` when the assignee downloads the assignment. Test assignments (`claim_number` prefix `9999` or `Test`) are excluded from reports/analytics.

### 5.2 Estimate Review Queue state machine (XactAnalysis)
`not_in_review → not_yet_reviewed` (entered queue, auto or manual) `→ review_pending` (reviewer assigned) `→ review_accepted` (reviewer accepts; separate required step) `→ estimate_review_complete` | `estimate_review_complete_with_exceptions` | `estimate_rejected`. Timestamps: `reviewer_assigned_at`, `accepted_at`, `completed_at`. Carrier and service-provider reviews run independently (each side's `carrier_review_status`/`provider_review_status`).

### 5.3 Item decisions
Every document/photo/sketch/line item starts `pending`; `approve_item`/`reject_item` move it. **Rule:** a rejected item must have at least one coaching annotation or rejection reason referencing it (enforced by `reject_item` and `complete_review`). A corrected-estimate upload resets decisions to `pending` only for line items whose content changed (identity by `category`+`selector`+`quantity`+`unit`).

### 5.4 Coaching annotation lifecycle
`open → addressed → resolved`; only the junior adjuster may mark `addressed` (with reply), only the reviewer may mark `resolved`. Annotations do not mutate the estimate; they are advisory (unlike reject decisions).

### 5.5 Estimate math (DocuSketch/Xactimate)
`line_item.total = quantity × unit_price`; `subtotal = Σ total`; `op = op_percent × (applicable base)`; **Subtotal + O&P + Tax = RCV; RCV − Depreciation = ACV; ACV − Deductible = Final Value**. Depreciation only applies when `settlement_basis = ACV` or a depreciation schedule exists; RCV-only coverages carry zero depreciation. O&P default 10/10.

### 5.6 Audit rules (XactXpert-style; three-trade rule)
- **Three-trade rule:** if `trades.count ≥ 3`, O&P must be present (alert `missing_op`).
- **Roof system completeness:** a full roof R&R (`RFAR` with shingle selector) without `RFG STARTER`, `RFG RIDGC`, or `RFG DRIP` raises scoping-gap alerts (drip edge is a code item, IRC R905.2.8.5).
- **Shingle class match:** `RFG 240` (laminated) vs `RFG 3TAB` mismatch with the observed roof is a pricing/scoping alert.
- **Ice & water shield:** required at eaves in cold-climate jurisdictions → `missing_iws` alert.
- **Waste factor:** a complex/cut-up roof with 0% waste is a scoping alert.
- **Coverage gaps (policy-driven):**
  - line items tagged `coverage=PP` paid under a `Dwell` exposure → `contents_under_dwelling`.
  - per-coverage subtotal (by `line_item.coverage`) exceeding the coverage `limit`/`sublimit` → `sublimit_exceeded`.
  - code-upgrade items (e.g., ice & water shield as a code item, drip edge as code item) without `BOLAWB` coverage → `ordinance_law_not_covered`.
  - excluded perils: estimate items tied to a peril excluded by the policy (e.g., `WINDX` windstorm exclusion, `SEWER` water-backup limit) → `peril_exclusion`.
- **Price-list deviation:** a non-custom line item whose `unit_price` deviates from the reference price list by more than a configurable threshold (default 10%) → `price_deviation`.
- **Deductible:** final value must reflect the deductible; absence → `deductible_not_applied`.

### 5.7 Queue-rule behavior (XactAnalysis)
On `submit_estimate`, all `queue_rule`s are evaluated in `priority` order (1 then 2; later rules filter remaining estimates). Conditions are ANDed within a rule; `percentage_to_queue`/`random_1_of_n` randomly select a subset. Matching estimates enter the queue (`review_status=not_yet_reviewed`), optionally auto-assigned to `auto_assign_reviewer_id` (→ `review_pending`). `client_approval=auto_approve` skips the queue and marks reviewed.

### 5.8 Temporal rules (Program Rules, XactAnalysis)
Configurable elapsed-time rules: if the time between `returned` and review acceptance exceeds a threshold (default 5 days), notify the review admin, remove the assignment from the queue (`review_status=not_in_review`), and log an alert. If a corrected estimate is not returned within a threshold, notify the assignee.

### 5.9 Coverage sublimit conventions (reference defaults, overridable by policy)
Coverage B (Other Structures) typically 10% of Coverage A; Coverage C (Personal Property) typically 50% of Coverage A (Minnesota DOI); Coverage D (Loss of Use) typically 30% of A. These defaults are used only to seed reference policies, not as engine constants.

## 6. Reference Data
Ship these lookup tables in the environment. Sources in parentheses.

### 6.1 Coverage codes (X12 Coverage Code List — verbatim codes)
| code | name |
|---|---|
| `Dwell` | Dwelling (Coverage A) |
| `OS` | Other Structures (Coverage B) |
| `PP` | Personal Property (Coverage C - HO 1,2,3,5) |
| `LOU` | Loss of Use (Coverage D) |
| `PL` | Personal Liability (Coverage E) |
| `MEDPM` | Medical Payments (Coverage F) |
| `SEWER` | Water Backup of Sewers & Drains (HO208) |
| `BOLAWB` | Building Ordinance or Law Coverage (HO277) |
| `WINDX` | Windstorm Exclusion (HO194) |
| `THEFT` | Theft Extension (HO46) |
| `ERQK` | Earthquake (HO54, 55) |
| `SINKS` | Sinkhole Collapse (HO99) |
| `FVREP` | Full Value Replacement Cost |
| `PPREP` | Personal Property Replacement Cost (HO290, 299) |

### 6.2 Cause of loss (X12 Cause of Loss codes — verbatim)
| code | name |
|---|---|
| `WND` | windstorm |
| `HAL` | hail |
| `FIR` | fire |
| `LGT` | lightning |
| `WTR` | water/steam |
| `FRZ` | freezing |
| `THF` | theft |
| `VMM` | vandalism/malicious mischief |
| `EQK` | earthquake |
| `FLD` | flood |
| `SMK` | smoke |
| `EXP` | explosion |

### 6.3 Trade codes (X12 Trade Codes — verbatim; used as `line_item.category`)
| code | name |
|---|---|
| `RFAR` | Roofing - Asphalt |
| `SDV` | Siding - Vinyl |
| `SFG` | Soffit, fascia and gutter |
| `DRY` | Drywalls |
| `FCP` | Flooring Carpet |
| `FCW` | Flooring wood |
| `PNT` | Painting |
| `PLB` | Plumbing |
| `ELE` | Electrical |
| `CLN` | Clean |
| `DER` | Debris removal |
| `DET` | Demolition/Tear Out |
| `FEE` | Permits |
| `TEX` | Texture |
| `WDN` | Windows/Skylights/Repairs |
| `HVC` | HVAC |

### 6.4 Line items (Xactimate-style; category/selector from CapOut/Riptide/GAF)
| category | selector | description | unit |
|---|---|---|---|
| RFAR | `RFG 240` | R&R laminated (architectural) shingles | SQ |
| RFAR | `RFG 3TAB` | R&R 3-tab shingles (25-yr, w/o felt; cf. GAF `RFG 240S`) | SQ |
| RFAR | `RFG STARTER` | R&R starter strip | LF |
| RFAR | `RFG RIDGC` | R&R hip and ridge cap shingles | LF |
| RFAR | `RFG DRIP` | R&R drip edge (aluminum) | LF |
| RFAR | `RFG IWS` | R&R ice and water shield | SQ |
| RFAR | `RFG FELT` / `RFG SYN` | R&R felt / synthetic underlayment | SQ |
| RFAR | `RFG STEEP` | Additional charge steep roof (7/12–9/12) | SQ |
| RFAR | `RFG HIGH` | Additional charge high roof (2+ stories) | SQ |
| RFAR | `RFG DECK` | Roof decking/sheathing replacement | SF |
| DRY | `DRY 1/2` | R&R drywall 1/2" | SF |
| PNT | `PNT 2COAT` | Interior paint 2 coats | SF |
| FCP | `FCP CRPT` | R&R carpet (standard grade) | SF |
| FCP | `FCP PAD` | R&R carpet pad | SF |
| WTR | `WTR EXTR` | Water extraction | SF |
| WTR | `WTR DRY` | Dehumidifier/air mover setup & monitoring | EA/Day |
| DER | `DER HAUL` | Roof debris haul-off | Load |

### 6.5 Review statuses (XactAnalysis Statuses — verbatim names)
`Not Yet Reviewed`, `Reviewer Assigned`, `Review Pending`, `Review Accepted`, `Reviewed`, `Reviewed with Exceptions`, `Estimate Review Complete`, `Estimate Review Complete with Exceptions`, `Estimate Rejected`, `Estimate Authorized`, `Estimate Reviewed Pending Client Decision`, `Estimate Not Reviewed`.

### 6.6 Audit alert rules (synthesized from XactXpert product language + industry scoping guides)
`missing_op`, `missing_starter`, `missing_ridge_cap`, `missing_drip_edge`, `missing_ice_water_shield`, `wrong_shingle_class`, `no_waste_factor`, `sublimit_exceeded`, `contents_under_dwelling`, `ordinance_law_not_covered`, `peril_exclusion`, `price_deviation`, `deductible_not_applied`.

## 7. Response Examples

### 7.1 GET /claims/{claimId} — claim detail (Guidewire ClaimCenter Cloud API style; envelope and fields modeled on the "Creating exposures" guide and X12 codes)
```json
{
  "data": {
    "attributes": {
      "id": "demo_sample:8037",
      "claimNumber": "235-53-373906",
      "policyNumber": "HOP-441-2290-11",
      "lossDate": "2025-06-14T16:40:00Z",
      "lossCause": { "code": "HAL", "name": "Hail" },
      "lossType": "property",
      "status": "open",
      "catCode": "TXWIND",
      "deskAdjuster": { "id": "cc:52", "displayName": "Maya Chen" },
      "insured": {
        "displayName": "Allen Robertson",
        "primaryAddress": { "addressLine1": "4120 Oak Hollow Dr", "city": "Plano", "state": "TX", "postalCode": "75024" }
      },
      "deductible": 2500
    }
  }
}
```

### 7.2 GET /claims/{claimId}/policy/coverages — policy coverages (shape follows Guidewire's coverage arrays returned by `GET /claims/{id}/policy/vehicle-risk-units`; coverage codes from X12)
```json
{
  "data": {
    "attributes": {
      "coverages": [
        { "id": "cc:7001", "coverageType": { "code": "Dwell", "name": "Dwelling (Coverage A)" },
          "limit": 485000, "sublimit": null, "settlementBasis": { "code": "RCV", "name": "Replacement Cash Value" }, "deductible": 2500 },
        { "id": "cc:7002", "coverageType": { "code": "OS", "name": "Other Structures (Coverage B)" },
          "limit": 48500, "sublimit": null, "settlementBasis": { "code": "RCV" }, "deductible": 2500 },
        { "id": "cc:7003", "coverageType": { "code": "PP", "name": "Personal Property (Coverage C)" },
          "limit": 242500, "sublimit": { "jewelry": 2500, "guns": 2500 }, "settlementBasis": { "code": "RCV" }, "deductible": 2500 },
        { "id": "cc:7004", "coverageType": { "code": "LOU", "name": "Loss of Use (Coverage D)" },
          "limit": 97000, "sublimit": null, "settlementBasis": { "code": "ACV" }, "deductible": 0 },
        { "id": "cc:7005", "coverageType": { "code": "BOLAWB", "name": "Building Ordinance or Law Coverage (HO277)" },
          "limit": 48500, "sublimit": null, "settlementBasis": { "code": "RCV" }, "deductible": 2500 },
        { "id": "cc:7006", "coverageType": { "code": "SEWER", "name": "Water Backup of Sewers & Drains (HO208)" },
          "limit": 10000, "sublimit": null, "settlementBasis": { "code": "RCV" }, "deductible": 2500 }
      ]
    }
  }
}
```

### 7.3 POST /claims/{claimId}/exposures — verbatim from Guidewire "Creating exposures" (illustrates coverage/claimant/incident reference patterns used by `create_claim` internals)
```json
{
  "data": {
    "attributes": {
      "primaryCoverage": { "code": "Dwell" },
      "coverageSubtype": { "code": "Dwell" },
      "claimant": { "id": "cc:32" },
      "propertyIncident": { "refid": "newPropertyIncident" },
      "coverage": { "id": "cc:7001" }
    }
  },
  "included": {
    "PropertyIncident": [
      { "attributes": { "property": { "id": "demo_sample:15" } },
        "refid": "newPropertyIncident", "method": "post",
        "uri": "/claim/v1/claims/demo_sample:8037/property-incidents" }
    ]
  }
}
```

### 7.4 GET estimate — estimate with line items, totals (Xactimate report structure; totals formula from DocuSketch)
```json
{
  "data": {
    "attributes": {
      "id": "est:9", "assignmentId": "xn:1102", "estimateNumber": "E-104", "version": 2,
      "priceList": "TXPL8X_JUN25",
      "claimInfo": { "deductible": 2500, "coverageType": { "code": "Dwell" }, "opPercent": { "overhead": 10, "profit": 10 }, "taxRate": 0.0825 },
      "trades": ["RFAR", "SDV", "DRY", "PNT"],
      "lineItems": [
        { "id": "li:1", "sequence": 10, "category": "RFAR", "selector": "RFG 240",
          "description": "R&R laminated (architectural) shingles", "quantity": 28.5, "unit": "SQ",
          "unitPrice": 412.00, "total": 11742.00, "tax": 968.72, "op": 1174.20, "depreciation": 2348.40, "rcv": 11742.00, "acv": 9393.60,
          "coverage": "Dwell", "custom": false },
        { "id": "li:2", "sequence": 20, "category": "RFAR", "selector": "RFG STARTER",
          "description": "R&R starter strip", "quantity": 185, "unit": "LF", "unitPrice": 2.85, "total": 527.25, "coverage": "Dwell" },
        { "id": "li:3", "sequence": 30, "category": "RFAR", "selector": "RFG RIDGC",
          "description": "R&R hip and ridge cap shingles", "quantity": 82, "unit": "LF", "unitPrice": 6.40, "total": 524.80, "coverage": "Dwell" },
        { "id": "li:4", "sequence": 40, "category": "DRY", "selector": "DRY 1/2",
          "description": "R&R drywall 1/2 inch", "quantity": 640, "unit": "SF", "unitPrice": 2.10, "total": 1344.00, "coverage": "Dwell" }
      ],
      "totals": { "subtotal": 14138.05, "op": 1413.81, "tax": 1166.39, "rcv": 16718.25,
                  "depreciation": 2348.40, "acv": 14369.85, "finalValue": 11869.85 }
    }
  }
}
```

### 7.5 run_estimate_audit — XactXpert-style alerts (coverage + scoping gaps)
```json
{
  "data": {
    "attributes": { "estimateId": "est:9", "ruleRunAt": "2025-06-20T18:02:11Z" },
    "alerts": [
      { "id": "al:41", "rule": "missing_op", "severity": "error",
        "description": "4 trades detected (RFAR, SDV, DRY, PNT); Overhead & Profit required by the three-trade rule.",
        "affectedLineItemIds": [] },
      { "id": "al:42", "rule": "missing_drip_edge", "severity": "warning",
        "description": "Full roof R&R scoped without drip edge; drip edge is a code item at eaves/rakes (IRC R905.2.8.5).",
        "affectedLineItemIds": ["li:1"] },
      { "id": "al:43", "rule": "contents_under_dwelling", "severity": "error",
        "description": "Line item 'li:9' is tagged Personal Property (PP) but the estimate is attached to the Dwelling (Dwell) coverage.",
        "affectedLineItemIds": ["li:9"] },
      { "id": "al:44", "rule": "ordinance_law_not_covered", "severity": "warning",
        "description": "Ice & water shield included as a code upgrade but policy has no BOLAWB (Building Ordinance or Law) coverage.",
        "affectedLineItemIds": ["li:5"] }
    ]
  }
}
```

### 7.6 add_coaching_annotation — the coaching response contract
```json
{
  "data": {
    "attributes": {
      "id": "ca:17", "reviewId": "rv:3", "authorId": "u:9", "createdAt": "2025-06-21T14:05:00Z",
      "targetType": "line_item", "targetId": "li:1",
      "category": "scoping_gap", "severity": "warning",
      "body": "Good catch including starter and ridge. But for a full tear-off you also need drip edge (RFG DRIP) — it's required by IRC R905.2.8.5 and frequently missing. Also add RFG STEEP since this roof is 8/12.",
      "reference": { "code": "IRC R905.2.8.5" },
      "status": "open"
    }
  }
}
```

### 7.7 complete_review — outcome payload (Estimate Reviewed with Exceptions, per XactAnalysis Update Status to Reviewed)
```json
{
  "data": {
    "attributes": {
      "id": "rv:3", "assignmentId": "xn:1102",
      "outcome": "reviewed_with_exceptions",
      "reviewStatus": "estimate_review_complete_with_exceptions",
      "completedAt": "2025-06-21T16:30:00Z",
      "note": "Scope is mostly solid. Two coverage items to fix before payment: contents line under dwelling, and the O&L upgrade needs a BOLAWB citation. Coaching notes ca:15–ca:18 attached.",
      "notifiedAssignees": ["u:4"],
      "openAnnotations": 3, "rejectedItems": 1
    }
  }
}
```
*(Envelope `data.attributes` and HTTP semantics — 200 OK on GET, 201 on POST, 204 on DELETE — follow Guidewire Cloud API; status names and workflow steps follow the XactAnalysis Estimate Review Queue and Statuses documentation.)*