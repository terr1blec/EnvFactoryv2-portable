## 1. Direction

**JuniperWorks** — the employer-side People Operations console for Juniper Works LLC (`JW-0142`) during the fall 2026 production ramp. It fills the catalogue's largest structural gap: every existing environment is a *counterparty, vendor or regulator* desk, and none is the **employer of record** that must sequence post-offer screening, fitness, IT access and payroll evidence into a defensible hire-or-decline decision and a defensible separation.

## 2. Overview

The signed-in operator is the People Operations generalist at Juniper Works LLC, a 420-person commercial kitchen equipment manufacturer in Walla Walla, Washington. Two connected workflows are in scope, both centred on the generalist's own records:

- **Post-offer hire-to-start gate.** An accepted contingent offer (`OFR-2026-0087` v1 for `CAND-2026-0142`) authorizes a FCRA-covered screening order to InlandScreening and (in parallel) an occupational exam order to MillCreek Occupational Health. As reports and fitness determinations arrive, the generalist *adjudicates* them locally — including, where a report is adverse, the pre-decision notice and hold period that both the FCRA and Washington's amended Fair Chance Act require — and only then releases IT access and payroll setup. The start date is a local decision gated on current evidence, not on any single partner's success.
- **Separation.** A local termination record drives two independent outbound wires (IT offboarding, payroll termination notice) that must agree on `last_working_day`, `reason_code` and `effective_at`, then reconcile the two different partner confirmations (`PARTIAL` with residual equipment vs. `TERMINATED` with final pay).

**Source basis and version.** This is not a reproduction of one vendor's API. It is a **jurisdiction-grounded business workflow**; the wire shapes are the supplied ecosystem contract, and the decision rules are drawn from Washington and federal primary sources:

- Washington Fair Chance Act, **RCW 49.94**, as amended by 2025 c 71 (EHB 1747), **applicable to employers with 15+ employees from 2026-07-01** — i.e. in force at `initial_time` 2026-08-03 for a 420-person employer (RCW 49.94.010, application note).
- Fair Credit Reporting Act, 15 U.S.C. §1681, as summarised in the joint **EEOC/FTC** publication *Background Checks: What Employers Need to Know* (Feb. 2014).
- Washington cannabis-testing limit, **RCW 49.44.240** (2023 c 359, effective 2024-01-01).
- Form I-9 Section 2 timing (USCIS) and Washington final-pay timing, **RCW 49.48.010(2)**.

**Scope exclusions (stated once).** JuniperWorks does not run background checks, perform or interpret medical examinations, provision accounts, or calculate pay. It holds no partner's local IDs, does not write partner state, and does not act on a partner record — it accepts or declines *evidence* as a local decision. It also does not own: unemployment insurance claims, workers' compensation, benefits enrolment, WA PFML/WA Cares, wage-and-hour computation, ITSM ticketing inside Blue Door IT, or the actual medical determination content.

## 3. Entities

All outbound/inbound wire entities take their fields, enums, nullability and versioning **verbatim from the supplied contract** (not restated here). The entries below add only purpose, ownership, relationships and consequential rules.

**Juniper Works–owned (local) records**

- **Requisition** — `requisition_id` (e.g. `REQ-2026-0031`), site, position, cost centre, open headcount, target start window. Owns the position's control attributes that drive every downstream handoff (see Reference Data).
- **Candidate** — `candidate_id`, `candidate_legal_name`, `candidate_email`, source requisition, current stage. A case record, not a reference row.
- **Offer version** — `offer_id` + `offer_version` (business ID + version, immutable once exported/accepted). Carries pay type, rate/salary, FLSA status, cost centre, site, position, `start_date`, and **`accepted_on`**. `accepted_on` is the *contingent* acceptance that authorizes screening; it is a fixed input to the screening wire. Versioning follows the shared policy.
- **Screening adjudication** — the generalist's local decision on a received screening report version. Must name the exact `screening_report_id` + `version` relied on, the report's `result`/`adjudication_flags`, the position's legitimate-business-reason factors considered, and the outcome (advance / request clarification / pre-adverse hold / no adverse action). It is explicitly **not** a hiring decision (FCRA/WFCA bind the employer, not the CRA) and **not** a partner record.
- **Adverse-action case** — opens only when adjudication would rely on an adult conviction record to reject an otherwise-qualified applicant. Records: the specific record identified to the applicant, the pre-adverse notice (copy of the report + FCRA Summary of Rights) sent timestamp, the **hold-open window** ("minimum of two business days", RCW 49.94.010(5)(b)), any response received, and either the closing written decision with the factor-by-factor assessment (010(5)(c)) or a rescission of the contemplated action. Local-only: **no handoff contract carries it**, so Draft must not invent a wire for it.
- **Fitness adjudication** — local acceptance of a received fitness determination version: cited `fitness_determination_id` + `version`, `result`, `restrictions`, `effective_on`/`expires_on`, and the local "authorizes work?" answer. Binding rule: `PENDING_RECOLLECTION` and `WITHDRAWN` authorize no work; `NOT_FIT` is final for the ordered essential functions; `FIT_WITH_RESTRICTIONS` authorizes work only with the non-empty `restrictions` conveyed to the site.
- **Onboarding gate** — derived per candidate: the set of evidence that must be **current** (highest version received and cited) before access release and start. Not a wire object; a local evaluation.
- **Employee master** — created when the generalist records the hire; supplies `employee_id` for outbound access, payroll, offboarding and termination wires. Employee IDs are case records, not reference rows.
- **Termination record** — `termination_id` + `termination_version`, `last_working_day`, `reason_code`, `final_pay_date`, and the IT `effective_at`. Both the offboarding request and the termination notice cite this same pair, and both must state the same `last_working_day`/`reason_code` (contract). A change is a new termination version plus new wire versions — never an edit to a sent version.
- **Received-wire stores** — every import persists the received payload verbatim (shared opening fact: the screening order `SCR-2026-0142` v1 exists in both flawlessly-identical forms). Currentness is the highest version received for that business ID.

**Partner-owned evidence (Juniper Works holds only received copies)**

- **Screening report** (InlandScreening) — `screening_report_id`, citing `screening_order_id`, `result`, `adjudication_flags`, `report_date`, `status`.
- **Fitness determination** (MillCreek) — `fitness_determination_id`, citing `exam_order_id`, `result`, `restrictions`, `drug_test_result`, `effective_on`/`expires_on`.
- **Access confirmation** (Blue Door IT) — `access_confirmation_id`, citing `access_request_id` + `request_version`, `accounts[]`, `equipment_asset_tags[]`, `effective_start`, `status`.
- **Payroll confirmation** (Basin Payroll) — `payroll_confirmation_id`, citing `payroll_setup_id` + `setup_version`, `payroll_id`, `first_pay_date`, `status`.
- **Offboarding confirmation** (Blue Door IT) and **termination confirmation** (Basin Payroll) — as contracted; each cites the request/notice version it answers.

**Neither owned nor editable here:** the CRA's underlying source records, clinical findings, account objects, payroll registers.

## 4. Tools

No vendor API exists for this environment; there is no OpenAPI or SDK to reproduce, and the wire envelopes are the supplied contract. Capabilities below are stated as business operations with their established preconditions and effects; **local tool names, signatures, defaults and response envelopes are Draft's to settle.**

**Draftable local records (editable/discardable while unsent)**
- Save/update/discard a requisition; create/update a candidate; record an offer version with `accepted_on`.
- Record a screening adjudication, a fitness adjudication, and a termination record (each versioned per the shared policy).

**Outbound exports — each requires a current local source and refuses without it**
- **Screening order** → InlandScreening. Precondition: an offer for this candidate is accepted (`offer_accepted_on` present) — this is the RCW 49.94.010(1) post-offer gate — and `disclosure_authorized` is true. Refuses when the position's package is unset or the candidate lacks an accepted offer.
- **Occupational exam order** → MillCreek. Precondition: accepted offer and a position-level exam configuration; `drug_panel`/`physical_protocol` coherence enforced by the contract (NONE only for PHYSICAL; non-NONE whenever a drug screen is included; `physical_protocol` null only for DRUG_SCREEN). `scheduled_on` is a local calendar date.
- **Access request** → Blue Door IT. Precondition: **current** screening report version and **current** fitness determination version both received and locally *accepted*, and `start_date` set; the wire must cite both IDs and versions. Any later correction to either evidence, or to `start_date`, requires a **new access_request version** — the peer does not poll.
- **Payroll setup** → Basin Payroll. Precondition: accepted offer version (cited as `offer_id`/`offer_version`), `employee_id` assigned, position/site/cost-centre resolved, pay type/rate/FLSA/frequency resolved from the offer. Exactly one of `hourly_rate`/`annual_salary` non-null.
- **Offboarding request** → Blue Door IT. Precondition: a **current** local termination record named by `termination_id`/`termination_version`; `access_profile` matches the employee's actual profile; `effective_at` normally 00:00 America/Los_Angeles on the day after `last_working_day`.
- **Termination notice** → Basin Payroll. Precondition: the same current termination record; `final_pay_date` must satisfy RCW 49.48.010(2) (see Rules).

**Inbound imports — verbatim persistence, no partner write-back**
- Import screening report / fitness determination / access confirmation / payroll confirmation / offboarding confirmation / termination confirmation. Each accepts **any legal later version** of the same business ID (including `CORRECTED`/`WITHDRAWN`/`PARTIAL`/`PENDING`/`REJECTED`/`CANCELLED` statuses permitted by the contract), stores the payload verbatim, and makes it the current version if its `version` is highest. Refuses an exact duplicate with a native error and **no write**; a legal-but-superseded version is accepted as history (not a refusal). A received wire **never** edits a local candidate, offer, adjudication or gate.

**Readback (required by the contract)**
- Read each received wire by its own business ID and version, returning the stored values unchanged (offset spelling may normalise on date-times; the instant is preserved).
- Read local records (requisition, candidate, offer versions, adjudications, adverse-action case, gate state, termination).

**Discard/correct paths**
- `discard_*` for unsent drafts only. Sent records are revised by **new version of the same business ID** through the same export edge — never edited, never deleted.

## 5. State & Rules

**R-1. Post-offer timing gate (RCW 49.94.010(1), in force 2026-07-01 for 15+ employers).** No screening order may be exported before an accepted offer. The employer may not "inquire either orally or in writing, receive information through a criminal history background check, or otherwise obtain information about an applicant's criminal record" before it "initially determines that the applicant is otherwise qualified … and makes an offer of employment conditioned on obtaining the applicant's criminal record." Opening fact is compliant: `offer_accepted_on=2026-07-28` precedes `requested_at=2026-07-31T17:25:00Z`. A local attempt to export a screening order for a candidate without an accepted contingent offer must be refused. *"Otherwise qualified"* is defined by the advertisement/job description without considering criminal record (RCW 49.94.005(7)) — so the requisition must be able to show the basic criteria were met before the order was raised.

**R-2. No categorical exclusion (RCW 49.94.010(3)).** No policy or practice may "automatically or categorically exclude" anyone with a criminal record. Operationally: a report whose `result` is `CONSIDER` never by itself decides the hire; it must open an individualized assessment. Adjudication cannot be reduced to a lookup on `adjudication_flags`.

**R-3. Arrest and juvenile records (RCW 49.94.010(4)).** A tangible adverse employment action may not rest on an **arrest record** or a **juvenile conviction record**. The only carve-out is an adult arrest where the individual is out on bail or released on personal recognizance pending trial. So `MOTOR_VEHICLE_RECORD`/`CRIMINAL_RECORD` flags from pending-charge or juvenile sources cannot sustain a decline; only **adult conviction records** can, and only through R-4.

**R-4. Adult conviction records — legitimate business reason, notice, hold, written decision (RCW 49.94.010(5); RCW 49.94.005(6)).** To act on an adult conviction record the employer must hold a good-faith belief, on information known at decision time, that the conduct underlying the record will (a) negatively affect fitness/ability to perform the position, or (b) harm people, property, business reputation or assets — **and must have considered and documented all six factors**:

1. the seriousness of the conduct underlying the record;
2. the number and types of convictions;
3. the time elapsed since the conviction, **excluding periods of incarceration**;
4. any verifiable information the individual provides on rehabilitation, good conduct, work experience, education and training;
5. the specific duties and responsibilities of the position sought or held;
6. the place and manner in which the position will be performed.

Before acting, the employer must **notify the applicant, identify the specific record relied on, and hold the position open for a minimum of two business days** so the applicant can correct or explain the record or supply rehabilitation information. If it proceeds, it must issue a **written decision documenting its reasoning and its assessment of each relevant factor**, including the conviction's impact on the position or business operations and its consideration of the applicant's rehabilitation/good conduct/work experience/education/training. Both the two-business-day hold and the factor-by-factor written decision are local evidence the console must retain. *(This is more demanding than the FCRA and applies in addition to it — RCW 49.94.020(2).)*

**R-5. FCRA pre-adverse and adverse-action disclosures (15 U.S.C. §1681b(b)(3); EEOC/FTC joint guidance).**
- **Before** any adverse action taken even partly on a consumer report: give the individual **a copy of the report relied on** and **"A Summary of Your Rights Under the Fair Credit Reporting Act."**
- **After** the action: tell the individual (orally, in writing or electronically) that the rejection was because of the report; the **name, address and phone number of the CRA that sold the report**; that the CRA **did not make the decision and cannot give specific reasons** for it; and that the individual may **dispute accuracy or completeness and obtain an additional free report within 60 days**.
- Statutory text requires the pre-adverse notice "before taking such action" but sets no fixed duration; the Washington two-business-day floor in R-4 is the grounded minimum when a conviction record is the basis. A longer local hold (e.g. five business days) may be adopted as **simulator-local policy** — it must be labelled a local choice, not statute.
- Pre-report duties (standalone written disclosure; written authorisation; certification to the CRA) are satisfied upstream: `disclosure_authorized` is true on a new order (contract).

**R-6. Individualized assessment (EEOC Enforcement Guidance No. 915.002, Apr. 25, 2012; EEOC/FTC).** The targeted screen must consider at least the three *Green* factors — the nature/gravity of the offence or conduct, the time elapsed since the conviction and/or completion of sentence, and the nature of the job held or sought — and a screen that disproportionately excludes a protected group must be job-related and consistent with business necessity; the employer should be prepared to make exceptions for problems caused by a disability. Note R-4's six statutory factors are a superset for Washington purposes; **run the Washington factors as the operative checklist** and treat the federal test as the outer constraint. *(The full list of "additional considerations" beyond the Green factors in the 2012 guidance was not retrievable in gathered evidence — marked as an unknown for Draft; do not enumerate them as sourced.)*

**R-7. Washington cannabis limit on pre-employment testing (RCW 49.44.240).** It is unlawful to discriminate in **initial hiring** on off-the-job cannabis use or on a pre-employment test showing **nonpsychoactive cannabis metabolites** in hair, blood, urine or other bodily fluid. Consequences for this console:
- For a `NON_DOT_5` panel on a position **not** within the statutory exceptions, a `POSITIVE` `drug_test_result` cannot by itself support declining the candidate or a `NOT_FIT`-driven gate closure. The exceptions are: federal background investigation/security clearance; general-authority law enforcement; fire department/district/regional fire authority; other first responder incl. 911 dispatch and EMS; corrections officer; airline or aerospace; and **a safety-sensitive position for which impairment while working presents a substantial risk of death — which must be identified by the employer *before the applicant's application for employment*.**
- Where a spectrum panel includes cannabis, **the cannabis results must not be provided to the employer** (RCW 49.44.240(4)(b)). Juniper Works must therefore not build a rule that reads a cannabis metabolite finding out of a non-exempt panel; the received `drug_test_result` is interpreted only against the position's lawful panel configuration.
- `DOT_5` is unaffected: state/federal testing requirements are preserved (RCW 49.44.240(4)(a)), so `CDL-DRIVER-1` may lawfully carry a `DOT_5` panel.
- **Scenario choice for Draft:** designate which of the four positions are "safety sensitive … identified prior to application." `MAINT-TECH-2` is the natural candidate (matches the opening `screening_package=SAFETY_SENSITIVE`), and the designation must live in **Juniper Works' own position reference data** with an "identified on" date preceding the applicant's application. Do not invent a wire field for it; the contract's `screening_package`/`drug_panel` enums are fixed.

**R-8. Onboarding gate — evidence must be current, and each piece proves only its own scope.** Access release requires, at request time: (i) a received, locally accepted screening report version, (ii) a received, locally accepted fitness determination version whose `effective_on` ≤ `start_date` ≤ `expires_on`, and (iii) matching `start_date`. Explicit non-inferences from the shared contract: **an exam or background completion is not a hiring decision; IT provisioning is not an employment start; payroll setup is not proof of work authorization or I-9 completion.** An access confirmation of `PARTIAL`/`PENDING`/`DECLINED` is evidence of an IT state, not a reason to move the start date.

**R-9. Fitness validity and re-examination (contract).** `expires_on` is "the last date, after which a new exam order is required"; `effective_on` is "the first date the determination may be relied on." A start date pushed past `expires_on` invalidates the gate and requires a **new `exam_order_id` and new `fitness_determination_id`** — a materially new exam, not a correction. A corrected *result* on the same exam keeps the same `exam_order_id` and `fitness_determination_id` and increments version. `PENDING_RECOLLECTION` authorizes no work while analysis or recollection is outstanding.

**R-10. Access-profile coherence.** `access_profile`/`equipment_package` must match the position (see Reference Data); `MAINT-TECH-2` → `MAINTENANCE`/`MAINTENANCE_KIT`, `PROD-ASSOC-1` → `PRODUCTION_HOURLY`/`STANDARD_HOURLY`, `CDL-DRIVER-1` → `FIELD_SERVICE`/`FIELD_SERVICE_KIT`, `OFFICE-ADMIN-2` → `OFFICE`/`OFFICE_LAPTOP`. A request citing a stale evidence version must be superseded by a new request version, not silently re-sent.

**R-11. I-9 timing as an onboarding control (USCIS).** Section 1 is completed by the employee by the first day of work for pay; the employer completes **Section 2 within 3 business days of the date of hire** (the first day of work for pay). For `start_date` 2026-08-24 (Monday) the local deadline is **2026-08-27**. This is a local onboarding checklist item with its own deadline; it is not a partner wire and must not be represented as one.

**R-12. Final pay date (RCW 49.48.010(2)).** When an employee ceases work, "whether by discharge or by voluntary withdrawal," wages due are payable "at the end of the established pay period" — in practice, on or before the next regular payday. So `final_pay_date` on the termination notice and the termination confirmation must fall **on or before** the next regular payday for the employee's `pay_frequency`. A `final_pay_date` beyond that is a validation refusal; a superseded date is corrected by a new notice version. Example shape: `last_working_day` 2026-09-18 (Friday), `pay_frequency` BIWEEKLY → `final_pay_date` 2026-09-25 is the next regular payday and is compliant with the supplied example.

**R-13. Offboarding timing and coupling.** `effective_at` is "the instant access must end, normally 00:00 local on the day after `last_working_day`" (contract). It is a **timestamptz**: `2026-09-19T00:00:00-07:00` is the correct local midnight for a 2026-09-18 last day, and the supplied example's `2026-09-19T07:00:00Z` is the same instant. Do not "correct" the example. The IT offboarding request and the payroll termination notice are **independent wires citing one termination record**; they may return different statuses (`PARTIAL` because equipment remains vs. `TERMINATED`), and neither peer's answer terminates the employment record.

**R-14. Versioning, immutability and currentness (contract).** `version` is a positive integer; `supersedes_version` is null only for version 1 and otherwise names the immediately prior version of the same business ID. Versions are immutable after export; a correction is a new version of the same business ID; a withdrawal/cancellation is a new version with `WITHDRAWN`/`CANCELLED`; nothing is deleted. **A correction that repairs a measurement or result preserves the original event time; if the event time itself was wrong, the new version carries the corrected event time and the old version remains in history.**

**R-15. Correction, replacement and mistaken-input paths.** Every one of these must complete inside this environment:
- **Unsent draft** — editable or discardable; absent from the recipient.
- **Mistaken candidate on a screening or exam order** — cancel via a new `CANCELLED` version **and** raise a fresh order for the correct candidate. A cancelled order authorizes nothing downstream; do not "correct" a wrong-subject order into a right-subject one, because `candidate_id` is the subject of the record.
- **`IDENTITY_MISMATCH` flag** — the report may describe someone else. The generalist must not adjudicate the flags as if they were the candidate's; the recovery path is to obtain a corrected report version (same `screening_report_id`, higher version) or treat the report as unusable evidence, which blocks the gate and therefore blocks access release. A `CLEAR` result requires an empty `adjudication_flags` array (contract), so a mismatch cannot be waved through as `CLEAR`.
- **Wrong exam panel/protocol** — cancel the exam order by new `CANCELLED` version, raise a new order with a new `exam_order_id`; the old fitness determination cannot be reused.
- **Wrong `start_date`** — update the offer/termination-side truth, then export a new access request version citing the same current evidence plus the corrected date.
- **Partner correction after Juniper Works acted** — e.g. a corrected screening report or a `WITHDRAWN` fitness version received **after** access was requested. The received wire becomes current, the gate re-evaluates, and if the evidence no longer supports release the console must raise a **new access request version** (the peer does not poll). A `WITHDRAWN` report requires `result=WITHDRAWN` (contract) and authorizes nothing.
- **Known-wrong sent original** — never force dispatch. Retire/replace through the declared edge with a new version, preserving the original in history.

**R-16. Caller assertions cannot contradict predecessor events.** An import describes partner state only. A confirmation naming `request_version` must correspond to an access request that was actually exported at that version; a termination confirmation naming `notice_version` must match an exported notice version. Facts about Juniper Works' own records (a "hired" claim with no exported access request, or a "started" claim with no accepted fitness within `effective_on`/`expires_on`) are refused rather than reconciling a contradiction into the record.

**R-17. Recordkeeping (EEOC/FTC guidance).** Personnel and hiring records — including all application forms whether or not the candidate was hired, and records of the adverse-action case — are preserved for **one year** after the record was made or after the personnel action was taken, whichever is later; longer if a discrimination charge is filed. Immutability plus version history already satisfies this; retention beyond one year is a local policy choice.

## 6. Reference Data

Juniper Works keeps its **own** local tables with the shared codes (identical strings, case-sensitive). Seeded at opening; extended only by the operator, never by a wire — *business IDs on wires do not create reference rows or local eligibility catalogs.*

| Table | Rows (representative) | Needed by |
|---|---|---|
| `sites` | `PLNT-01` Walla Walla Plant; `WHSE-02` Eastgate Warehouse; `OFC-03` Administrative Office | every outbound wire, gated local records |
| `positions` | `MAINT-TECH-2` Maintenance Technician II; `PROD-ASSOC-1` Production Associate I; `CDL-DRIVER-1` Delivery Driver; `OFFICE-ADMIN-2` Office Administrator | every wire; drives all position-level configuration |
| `cost_centers` | `PLNT-MAINT`, `PLNT-PROD`, `WHSE-OPS`, `OFC-ADMIN` | payroll setup; offer version |
| `position_screening_policy` | `MAINT-TECH-2` → `SAFETY_SENSITIVE`; `CDL-DRIVER-1` → `DRIVING`; `PROD-ASSOC-1` → `STANDARD`; `OFFICE-ADMIN-2` → `STANDARD` | screening order export; must resolve before the order is raised |
| `position_exam_policy` | `MAINT-TECH-2` → `PHYSICAL_AND_DRUG` / `NON_DOT_5` / `MAINTENANCE_TECHNICIAN`; `PROD-ASSOC-1` → `PHYSICAL_AND_DRUG` / `NON_DOT_5` / `WAREHOUSE_MATERIAL_HANDLER`; `CDL-DRIVER-1` → `PHYSICAL_AND_DRUG` / `DOT_5` / `CDL_DRIVER`; `OFFICE-ADMIN-2` → `PHYSICAL` / `NONE` / `OFFICE` | exam order export; must satisfy contract coherence rules |
| `position_access_policy` | `MAINT-TECH-2` → `MAINTENANCE`/`MAINTENANCE_KIT`; `PROD-ASSOC-1` → `PRODUCTION_HOURLY`/`STANDARD_HOURLY`; `CDL-DRIVER-1` → `FIELD_SERVICE`/`FIELD_SERVICE_KIT`; `OFFICE-ADMIN-2` → `OFFICE`/`OFFICE_LAPTOP` | access request export; offboarding request `access_profile` |
| `position_pay_policy` | `MAINT-TECH-2` → `HOURLY`/`NON_EXEMPT`/`BIWEEKLY`; `PROD-ASSOC-1` → `HOURLY`/`NON_EXEMPT`/`BIWEEKLY`; `CDL-DRIVER-1` → `HOURLY`/`NON_EXEMPT`/`SEMIMONTHLY`; `OFFICE-ADMIN-2` → `SALARY`/`EXEMPT`/`SEMIMONTHLY` | payroll setup export; final-pay-date derivation |
| `safety_sensitive_designations` | position code + `identified_on` date (must precede the applicant's application, per RCW 49.44.240(3)(g)); `MAINT-TECH-2` designated | governs whether a cannabis metabolite finding may be considered at all (R-7) — **local policy attribute; not a wire field** |
| `adjudication_factors` | six RCW 49.94.005(6) factors, each with an ordinal and a prompt: seriousness of conduct; number and types of convictions; time elapsed excluding incarceration; verifiable rehabilitation/good conduct/work experience/education/training; specific duties and responsibilities of the position; place and manner of performance | screening adjudication, adverse-action case |
| `adverse_action_templates` | pre-adverse notice (report copy + FCRA Summary of Rights), adverse-action notice (4 §1681b(b)(3) elements), factor-by-factor written decision | adverse-action case |
| `onboarding_checklist` | I-9 Section 1 by first day; I-9 Section 2 within 3 business days of first day of work for pay; offer acceptance; current screening; current fitness; access confirmation; payroll confirmation | onboarding gate |
| `reason_codes` | `VOLUNTARY`, `INVOLUNTARY`, `RETIREMENT`, `END_OF_ASSIGNMENT` (contract enum) | termination record, offboarding request, termination notice |
| `pay_frequencies` | `BIWEEKLY`, `SEMIMONTHLY` (contract enum) | payroll setup; final-pay-date validation |

**Prerequisite data — not an eligibility catalogue.** Only the four sites, four positions, four cost centres and the policy rows above are needed for a reachable workflow. The opened requisition `REQ-2026-0031`, candidate `CAND-2026-0142`, offer `OFR-2026-0087` v1 (HOURLY USD 28.50/hr, `PLNT-MAINT`, start 2026-08-24) and the received-and-exported screening order `SCR-2026-0142` v1 are **business records**, not reference rows. Do not seed any screening report, fitness determination, access request/confirmation, payroll setup/confirmation, termination, or offboarding/termination wire — none exists at opening, and the illustrative peer-chain IDs (`CAND-2026-0151`, `SRP-2026-0151`, `FIT-2026-0107`, `ACC-2026-0044`, `PAY-2026-0037`, `EMP-0214`, `OFR-2026-0092`) belong to a **different, later candidate** than the opening `CAND-2026-0142`. They are examples of shape, not opening state.

## 7. Response Examples

**Limitation stated plainly: there is no verified source API specification for this environment.** JuniperWorks is not a reproduction of a vendor product; its wire shapes, keys, enums, nullability and version policy are the **supplied shared contract**, whose literal examples already appear in the ecosystem brief. Per instruction, I am **not** copying or replacing them — Draft should reference them in place.

What is *documented* is the **content requirement** of the employer's own notices, which are local records rather than wire payloads. These are the fields a competent implementation must retain; JSON shape is left to Draft.

**Pre-adverse action notice (documented elements — FCRA 15 U.S.C. §1681b(b)(3); RCW 49.94.010(5)(b))**
- addressee (`candidate_legal_name`, `candidate_email` from the candidate record)
- the exact consumer report relied on: `screening_report_id`, `version`, `report_date`, `result`, `adjudication_flags` — plus the copy of the report itself
- the enclosed **"A Summary of Your Rights Under the Fair Credit Reporting Act"**
- the **specific record identified** to the applicant (required by Washington; more specific than the FCRA's "copy of the report")
- the statement that the position is being held open, and the **hold-open-through instant** computed as at least two business days later in America/Los_Angeles
- what the applicant may supply (correction, explanation, rehabilitation / good conduct / work experience / education / training evidence)

**Adverse-action notice, if the employer proceeds (documented elements — four required statements)**
1. the action was taken because of information in the report;
2. name, address and telephone number of the consumer-reporting agency that supplied the report;
3. that the reporting agency did not make the decision and cannot give the specific reasons for it;
4. the right to dispute the accuracy or completeness of the report and to obtain an additional free report from the agency within 60 days.

**Plus** the Washington written decision: reasoning and assessment of **each** relevant factor, the conviction's impact on the position or business operations, and consideration of the applicant's rehabilitation/good conduct/work experience/education/training (RCW 49.94.010(5)(c)).

**Unresolved / for Draft to settle:** local list/pagination envelopes, error codes and messages, the native "duplicate import" error, ID allocation for local business IDs, the exact local hold duration (two business days is the statutory floor; five is only a local option), and whether the safety-sensitive designation is a column on `positions` or its own table (I recommend its own table because the statute requires an "identified on" date preceding the application).

**No `contract_conflict`:** the opening facts, the twelve handoff payloads and the versioning policy are mutually consistent with the Washington and federal rules above. The tensions I found are ordinary sequencing constraints, not contradictions — (i) the opening candidate's report has not been received, so no adjudication, access request or start can exist yet; (ii) `SCR-2026-0142` v1 is sent/unprocessed, so the first reachable workflow step is *waiting on or importing* a report, not provisioning; and (iii) the illustrative peer chain describes a different candidate than `CAND-2026-0142`, so it must be treated as a shape example only.