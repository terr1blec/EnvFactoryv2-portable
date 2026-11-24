1. **Direction**

**NorthlandDentalPlan** — the payer-side adjudication desk for `PLAN-021` in the Twin Cities dental prosthetics network. It fills the missing money-and-coverage counterpart in the ecosystem: the practice, lab, studio and courier already produce the restoration; nobody yet receives a versioned dental claim, judges it against plan benefits and issues a versioned PAID/DENIED decision.

2. **Overview**

Operator: a dental claims adjuster at Northland Dental Plan (`PLAN-021`, Minneapolis-Saint Paul). The workspace's connected workflows are (a) **claim intake and adjudication** — receive a complete claim wire version from Riverview Dental (`PRAC-014`), confirm it is the current claim version, compute allowed amount / deductible / coinsurance / plan payment / patient responsibility against the plan's benefit grid, and **export a versioned PAID or DENIED decision**; and (b) **decision maintenance** — amend a decision version in place, re-adjudicate the newer version of a corrected claim, and record a local reversal when a previously paid claim version is later withdrawn or replaced. Excluded: fabrication, custody, delivery, patient billing, member enrollment/eligibility, coordination of benefits, predetermination/pre-treatment estimates (no such wire exists in this network), and any outbound message other than the claim decision.

Source basis, labeled: **no public payer adjudication-decision API exists.** Public developer documentation in this space covers only peripheral transactions — payer-initiated attachment solicitation (Optum Real Dental Attachments API) and provider-side 837D submission with 277CA/835 retrieval (Stedi) — not the adjudication decision itself. Therefore the wire semantics are an **adaptation** grounded in: ASC X12 837D/835 dental claim and remittance semantics (claim frequency code 1/7/8 for original/replacement/void; 835 `CLP03` submitted charge, `CLP04` amount paid, `CLP05` optional patient responsibility, with `CAS` adjustments carrying group + reason codes), the X12 Claim Adjustment Reason Code set and Claim Adjustment Group Codes, the ADA's description of alternate-benefit/LEAT application and auto-adjudication, and **Minnesota Statutes § 62Q.75** (prompt payment, clean-claim definition, provider filing limit, adjustment window) as the governing jurisdiction for a Minnesota plan. CLAUDE: the exported decision object and its keys are fixed by the supplied ecosystem contract and are not redesigned here.

3. **Entities**

**ReceivedClaim** (wire record, payer-held verbatim; the supplied `import_claim` contract is the only intake path).
Fixed keys: `claim_id`, `claim_version`, `supersedes_version`, `status` (`SUBMITTED` | `CORRECTED` | `WITHDRAWN`), `practice_id`, `patient_ref`, `case_id`, `case_version`, `delivery_id`, `procedure_code`, `service_date` (calendar date, America/Chicago), `billed_amount_usd` (USD), `submitted_at` (ISO 8601 UTC). Consequential properties from the shared contract: `case_id` identifies exactly one patient/tooth restoration and `case_version` names which version of that prescription the claim was built on; higher integer `claim_version` is current for that `claim_id`; a correction retransmits every field and **only** `procedure_code`, `service_date`, `billed_amount_usd`, plus `status`/`claim_version`/`supersedes_version`, may change — `submitted_at` is not a correctable field, so a corrected version carries the original submission timestamp and the payer's own receipt time must be a **separate local attribute**. A change of `patient_ref`, `case_id`, `case_version` or `delivery_id` is not a correction but a new `claim_id` after a terminal `WITHDRAWN` version. Opening state: **the payer holds no claims at all**; it must not be seeded from the illustrative `CLM-2026-003821` payload.

**ClaimAdjudication** (payer-local working record, one per adjudicated claim version; never travels).
Purpose: the auditable basis for a decision — computed `allowed_amount_usd` from the plan fee schedule, `contractual_write_off_usd` (billed − allowed), deductible applied, coinsurance applied, `plan_paid_usd` (= allowed − patient responsibility), annual-maximum amount consumed, `denial_reason_code` (a CARC) plus `adjustment_group_code` (CO/PR/OA/PI), and a short basis note. Local because the fixed decision wire carries **no reason or adjustment fields** — denial explanation stays off the wire and is exposed only through the payer's own readback.

**ClaimDecision** (wire record; exporter is this environment, via `export_claim_decision`).
Fixed keys: `decision_id`, `decision_version`, `supersedes_version` (null or prior decision version of the same `decision_id`), `status` (`PAID` | `DENIED`), `claim_id`, `claim_version`, `payer_id` (`PLAN-021`), `patient_ref`, `allowed_amount_usd`, `patient_responsibility_usd`, `decision_date` (calendar date, America/Chicago), `decided_at` (ISO 8601 UTC). Relationships: a decision names one exact claim version; the claim thread's decision currentness is by highest `decision_version` per `decision_id`. Internal amounts must satisfy `allowed_amount_usd >= patient_responsibility_usd >= 0` and, for `PAID`, `allowed_amount_usd > patient_responsibility_usd` (plan pays the difference); for `DENIED` the plan pays nothing.

**BenefitAccumulation** (payer-local, keyed by the claim-declared `patient_ref` + benefit year).
Tracks allowed/paid totals counted from **current PAID decisions only**, so a replaced or reversed claim version does not double-count; yields the remaining annual maximum used to cap plan payment. Justification: the payer holds no member roster and `patient_ref` is expressly a pseudonymous practice-assigned reference, not a shared eligibility record, so accumulation can only be derived from adjudicated claims as declared.

**PaymentReversal** (payer-local recovery record).
Used when a claim version that was already `PAID` is later superseded by a `WITHDRAWN` current version (or by a corrected/replacement version whose amounts changed): records reversal of the prior plan payment, the recovered/recoupable amount, and the date, and releases the consumed annual-maximum amount. It cannot be expressed on the wire because the decision status vocabulary is closed at `PAID`/`DENIED`.

**PlanBenefitReference** (static configuration + code catalogs; see Reference Data).
Plan-wide benefit grid for `PLAN-021`, contracted fee schedule by procedure code, deductible, coinsurance by benefit category, annual maximum and benefit year, filing-limit months, the CARC/group-code catalogs, and the closed enums the payer must accept verbatim (`restoration_type`, `material`, `shade` are *not* on this wire and must not be needed).

4. **Tools**

No verified vendor endpoint set exists for payer-side adjudication (see Overview), so only capabilities, preconditions and refusals are prescribed; local names, signatures, pagination and error envelopes are Draft's.

- **Claim intake** — receive one complete claim wire version with the exact contract keys and store every value. Effects: it becomes the current version for that `claim_id` when its `claim_version` is the highest received; an exact duplicate import (same `claim_id` + `claim_version` with identical values) returns a native error and writes nothing; a lower or equal version arriving later is stored as history and never becomes current; a complete later version is accepted even if its `decided_at`-style timestamps are earlier than a previously received version. Refusals: missing required key, unknown `status` value, non-integer `claim_version`, `supersedes_version` inconsistent with the thread (must be null at v1 or the immediately prior version), `status` `CORRECTED`/`WITHDRAWN` with null `supersedes_version`, `billed_amount_usd` <= 0, unparseable `service_date`/`submitted_at`.
- **Claim readback/discovery** — list and single-read received claim versions with complete wire values plus local receipt time, currentness flag, whether a current decision exists, the decision-due date (receipt + 30 calendar days), and any local reversal. Lookup by `claim_id`, `claim_version`, `status`, `patient_ref`, `case_id`, `procedure_code`, and current-only/history flags; must be able to discover the `claim_id`/`claim_version` needed for adjudication and support paging.
- **Adjudication preview** (non-writing) — for one exact claim version, compute and return the candidate outcome: fee-schedule allowed amount, write-off, deductible, coinsurance, plan payment, patient responsibility, remaining annual maximum before/after, CARC + group code, and the specific rule that produced a denial. Precondition: the claim version is current and not `WITHDRAWN`. This is how an adjuster catches a mis-keyed input before an irreversible decision version exists.
- **Decision export** — issue a new decision version for the current claim version, or amend the current decision of that same claim version (`decision_id` reused, `decision_version` incremented, `supersedes_version` = prior decision version, full record retransmitted). Effects: assigns `decided_at` at export and derives `decision_date` as that instant's America/Chicago calendar date. Refusals: claim version is not current; claim's current status is `WITHDRAWN`; a decision already exists for that exact claim version and no `decision_id` amendment was requested (a duplicate decision is refused, not silently written); amendment targets a superseded decision version or attempts to change `claim_id`/`claim_version`/`patient_ref`; `allowed_amount_usd` < `patient_responsibility_usd`; `patient_responsibility_usd` < 0; `PAID` with plan payment of 0; `decided_at` earlier than the local receipt time of that claim version.
- **Decision readback** — current and historical decisions by `decision_id`, `claim_id`, `claim_version`, `status`, `patient_ref`, date range, with `supersedes_version` lineage and the local adjudication basis (CARC/group, benefit usage) for audit.
- **Benefit/reference readback** — expose the benefit grid, fee schedule for the codes in use, deductible/coinsurance/maximum parameters, filing-limit months, and the CARC/group catalogs so the adjuster can explain a number.
- **Payment reversal recording** — local recovery path for a `PAID` claim version later withdrawn or replaced; must not alter or delete the exported decision version.
- **Not to be built**: eligibility/member lookup keyed to `patient_ref`, predetermination, patient billing/statements, remittance-advice generation to the practice, or a channel to reject a claim back to Riverview Dental (the only payer→practice wire is the decision).

5. **State & Rules**

**Currentness and decidability.** Current claim version = highest `claim_version` for a `claim_id`; a superseded or withdrawn version never becomes current by arriving later, even at an equal or later timestamp. The payer may decide **only** the current claim version that is not `WITHDRAWN`. Because the correction contract keeps `submitted_at` fixed, the clean-claim clock runs from the payer's local receipt of that version, not from `submitted_at`.

**Amounts (sourced semantics, simulator parameter values).** Allowed amount comes from the plan's contracted fee schedule for the billed `procedure_code`; billed minus allowed is a contractual write-off (CARC 45, group CO) and is **not** patient-billable for a participating practice — X12 restricts CARC 45 to group PR or CO "depending upon liability," and the ADA's worked alternate-benefit example shows the identical split (allowable fee, plan percentage, patient copay, plus the patient-paid difference only where an alternate-benefit provision applies). Patient responsibility = remaining deductible (CARC 1, PR) + coinsurance share of the post-deductible allowed amount (CARC 2, PR), capped so that plan payment never exceeds the remaining annual maximum (CARC 119 logic when the maximum is exhausted). Identity to enforce: `allowed = plan_paid + patient_responsibility`. The illustrative future decision payload (`CLM-2026-003821` → `allowed 980.00`, `patient_responsibility 320.00`, so plan paid 660.00) is reachable with e.g. a major-restorative coinsurance above 67% capped by 660.00 of remaining annual maximum — the parameterization is the plan's own, not a fixed fact.

**Denial rules** (each carried locally as CARC + group code, since the wire has no reason field):

| Situation (checkable from wire data) | Outcome | Basis |
|---|---|---|
| `submitted_at` date later than 6 months after `service_date` | `DENIED`, CARC 29, group CO, **`patient_responsibility_usd` = 0** — a Minnesota provider that misses the six-month submission deadline "shall not be reimbursed ... and may not collect the charge from the recipient of the service" | Minn. Stat. § 62Q.75 subd. 3(a),(b); X12 CARC 29 "The time limit for filing has expired" |
| Another `claim_id` already has a current `PAID` decision for the same `case_id` + `case_version` (same restoration billed twice) | `DENIED`, CARC 18 group OA, patient responsibility 0 | X12 CARC 18 "Exact duplicate claim/service (Use only with Group Code OA...)"; `case_id` identifies one patient/tooth restoration |
| `procedure_code` absent from the plan's fee schedule / not a covered CDT code for the service date | `DENIED`, CARC 181 (invalid on date of service) or 96 (non-covered), patient responsibility = plan policy for non-covered services | X12 CARC 181, 96 |
| Annual maximum for the benefit year already exhausted by current PAID decisions for that `patient_ref` | `DENIED`, CARC 119, `allowed_amount_usd` = fee schedule, patient responsibility = allowed (plan pays 0) | X12 CARC 119 |
| `submitted_at` earlier than `service_date` (claim asserts a service before it was rendered) | `DENIED`, CARC 110, patient responsibility 0, so the practice can correct and resubmit | X12 CARC 110 "Billing date predates service date" |

A `DENIED` decision is terminal for that claim version but not for the restoration: the practice's recovery path is a corrected claim version (new `claim_version`, same `claim_id`) or a new `claim_id` where the shared contract requires withdrawal.

**Decision maintenance and corrections.** An amendment keeps `decision_id`, `claim_id`, `claim_version` and `patient_ref` fixed and increments `decision_version`, naming the prior version; only a *current* decision version may be amended. Re-adjudication of a newer claim version is a separate decision thread, and the local benefit ledger must count only each claim thread's current PAID decision so a corrected version does not consume the annual maximum twice. If a claim version that was already `PAID` becomes `WITHDRAWN` (or is replaced by a corrected version with lower amounts), the payer records a **local** reversal/recoupment — the wire cannot express a void. Minnesota's 12-month adjustment/recoupment deadline after payment (except COB, subrogation, duplicate claims, retroactive termination, fraud) bounds that recovery window (Minn. Stat. § 62Q.75 subd. 4).

**Timing.** A clean claim must be paid or denied within **30 calendar days** after receipt, with 1.5% per month interest on late payment (Minn. Stat. § 62Q.75 subd. 1(b), 2(a),(d)); "clean" excludes claims lacking required substantiating documentation or COB information. The simulator surfaces the due date and can flag a late decision, but the wire carries no interest field, so any interest/lateness record is local. `decision_date` must equal the America/Chicago calendar date of `decided_at`.

**Declared-only references (do not fabricate verification).** `case_id`, `case_version` and `delivery_id` are references the practice declares; the payer receives **no case work order and no delivery confirmation wire**, so it cannot verify case currentness, delivery, seating, material, shade or units. The contract requires the practice to claim only after a DELIVERED confirmation and the payer to decide only the current claim version — the payer must not invent a rule that re-checks peer state, and must not reject a claim merely because it lacks peer evidence. Likewise, because the wire carries no `tooth_number`, `units` or `material`, the payer **cannot** apply per-tooth frequency limits, missing-tooth clauses or LEAT/material downgrades; those must not be simulated as if supported (the ADA's LEAT mechanics are cited only to justify the money split, and no downgrade amount may be invented). No member roster, subscriber identity, waiting periods or coordination-of-benefits checks are in scope; `patient_ref` is accepted as declared and used only for benefit-year accumulation. An opening or future `PAT-88213` on a claim does **not** justify a pre-seeded eligibility row.

**Unsent/no-op states.** The payer has no drafts of peer records and no "acknowledgment" write: receiving a claim either stores a version or fails. A successful import of a version already held with different content cannot occur under the contract (same ID + version + changed values is refused), and an exact duplicate import is a native error with no write.

6. **Reference Data**

Static, plan-owned; no peer records are needed to run the payer's workflows.

**Plan benefit grid — `PLAN-021`** (simulator parameterization; amounts are the plan's own contract terms, representative values):

| Field | Value |
|---|---|
| plan_id | `PLAN-021` Northland Dental Plan |
| participating practice | `PRAC-014` Riverview Dental Group, site `SITE-02` |
| benefit year | calendar year (2026-01-01 … 2026-12-31) |
| annual maximum per patient_ref | 2,000.00 USD |
| deductible (restorative/major), waived for diagnostic/preventive | 50.00 USD |
| coinsurance — major restorative (D27xx) | 30% patient / 70% plan (illustrative) |
| coinsurance — other categories | as configured; not needed by the supplied workflows |
| contracted allowed amount, `D2740` (crown, porcelain/ceramic substrate) | 980.00 USD |
| clean-claim decision window | 30 calendar days after receipt |
| provider filing limit | 6 months after service date |

`D2740` is the ADA CDT code for a porcelain/ceramic substrate crown, which is why the zirconia restoration in this network bills under it; the label is reference data, not a claim field.

**CARC catalog** (exact X12 texts; the payer cites these locally, never on the wire):

| Code | X12 description (abridged) | Group used here |
|---|---|---|
| 1 | Deductible Amount | PR |
| 2 | Coinsurance Amount | PR |
| 3 | Co-payment Amount | PR |
| 18 | Exact duplicate claim/service (Use only with Group Code OA except where state workers' compensation regulations requires CO) | OA |
| 29 | The time limit for filing has expired | CO |
| 45 | Charge exceeds fee schedule/maximum allowable or contracted/legislated fee arrangement (use only with Group Codes PR or CO depending upon liability) | CO |
| 96 | Non-covered charge(s) | CO/PR per plan |
| 110 | Billing date predates service date | CO |
| 119 | Benefit maximum for this time period or occurrence has been reached | PR |
| 151 | Payment adjusted because the payer deems the information submitted does not support this many/frequency of services | PR |
| 169 | Alternate benefit has been provided | CO |
| 181 | Procedure code was invalid on the date of service | CO |
| 123 | Payer refund due to overpayment (reversal handling, local only) | — |

**Group codes** (X12): `CO` Contractual Obligation, `PR` Patient Responsibility, `OA` Other Adjustment, `PI` Payer Initiated Reductions.

**Closed enums the payer must accept/emit verbatim:** claim `status` SUBMITTED | CORRECTED | WITHDRAWN; decision `status` PAID | DENIED; `restoration_type` CROWN | BRIDGE | VENEER | ONLAY; `material` ZIRCONIA | LITHIUM_DISILICATE | PFM | HYBRID_CERAMIC; `shade` A1–D2; `file_format` STL | PLY; `condition` SEALED_INTACT | SEAL_BROKEN | DAMAGED (the last four are peer-side values the payer never receives and should not require). Tooth numbering is Universal 1-32 ecosystem-wide but is **not** present on the claim wire.

7. **Response Examples**

**Limitation stated plainly:** no public, verifiable payer-side adjudication API or response schema was found. Optum's Real Dental API documents only attachment solicitation for adjudication support; Stedi documents provider-side 837D submission and later 277CA/835 retrieval — neither publishes a decision-decision contract. Therefore there is **no verified source response envelope to reproduce**, and local JSON shapes, pagination, error bodies and readback fields are left to Draft.

What *is* documented and constrains the exported record: the 835 claim-level segment set defines `CLP03` as the submitted charge amount, `CLP04` as the amount paid on the claim, and `CLP05` (optional) as the patient responsibility amount, with adjustment detail in companion `CAS` segments carrying group code + reason code + amount (Stedi X12 5010 `CLP` segment reference; X12 code lists). That is exactly the monetary decomposition a dental decision must preserve: submitted charge (available from the received claim's `billed_amount_usd`), plan payment (`allowed − patient_responsibility`), and patient responsibility — with the write-off and denial explanations living in local adjustment data rather than on the fixed wire.

For the exported decision itself, use the supplied contract payload (`DEC-*` keys: `decision_id`, `decision_version`, `supersedes_version`, `status`, `claim_id`, `claim_version`, `payer_id`, `patient_ref`, `allowed_amount_usd`, `patient_responsibility_usd`, `decision_date`, `decided_at`) rather than the illustrative values in it; those illustrative amounts/timestamps are not opening facts and must arise from real adjudication after a real claim arrives.

**Sources:** ADA, "Least Expensive Alternative Treatment Clause" (ada.org); X12 Claim Adjustment Reason Codes and Claim Adjustment Group Codes (x12.org/codes); Stedi X12 5010 `CLP` segment reference (stedi.com/edi/x12-005010/segment/CLP); Minnesota Statutes § 62Q.75 "Prompt payment required" (revisor.mn.gov/statutes/cite/62Q.75); Minnesota Statutes § 62Q.737 (service-code/coding guidelines); Minnesota DHS 837D companion guidance and EmblemHealth 837D companion guide (claim frequency code 1 original / 7 replacement / 8 void; void cites the prior claim number); Optum Real Dental Attachments API developer docs; Stedi "Submit dental claims" docs. Unresolved and marked unknown: whether any payer publishes a machine-readable adjudication decision API; PLAN-021's real (non-illustrative) fee schedule, coinsurance and maximum; and the practice's actual network/participation status beyond the write-off implication of the illustrative split.