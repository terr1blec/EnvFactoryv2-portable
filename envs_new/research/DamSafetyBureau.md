1. **Direction**  
**DamSafetyBureau** — the New Mexico state dam-safety engineer’s compliance-determination console for Ocotillo Dam (NM-DS-0142). It fills the regulator seat in the Ocotillo Dam ecosystem: it receives the district’s periodic-inspection filing and the engineer’s post-repair verification, then issues versioned determinations that accept the filing, notice or order repair, impose a pool restriction and due date, and close a deficiency only on adequate verification.

2. **Overview**  
The signed-in operator is a dam-safety engineer at the New Mexico Office of the State Engineer’s Dam Safety Bureau. The two connected workflows are: (1) review the owner’s periodic-inspection filing and issue an `ACCEPTED`, `NOTICE_OF_DEFICIENCY`, or `ORDER_TO_REPAIR` determination; and (2) review the engineer-of-record’s repair verification and issue `DEFICIENCY_CLOSED` only when the current verification says `DEFICIENCY_REPAIRED`. A correction/withdrawal path preserves every determination version and prevents silent rewriting of a regulatory decision.

The governing source is **19.25.12 NMAC, Dam Design, Construction and Dam Safety**, effective March 31, 2005 and amended December 31, 2010, issued by the New Mexico Office of the State Engineer ([19.25.12 NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)). The rule establishes jurisdiction over non-federal jurisdictional dams, the five-year professional-engineer inspection requirement for high- and significant-hazard dams, the state engineer’s authority to order corrective action or restrict storage, and the proof-of-completion/certificate sequence ([19.25.12.2, .14–.19, .21 NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)). No public JSON/OpenAPI specification, developer portal, or standard New Mexico deficiency-letter template was located; the shared wire contract is a simulator adaptation of the regulatory record practice, not a vendor API.

Scope is deliberately narrow: the bureau does **not** perform dive inspections, prepare engineering assessments, hold repair completions, authorize contractors, take physical custody, administer water rights, or issue the separate repair/construction permit required before major repair. It sees only the owner’s filing wire and the engineer’s verification wire. The state engineer’s own field inspection, emergency action plan review, operation-and-maintenance manual review, fee collection, license revocation, and breach/removal permitting are outside the selected workflows.

At the shared opening instant `2026-03-02T15:00:00Z`, the bureau holds only its state dam inventory row and reference rows. No inspection filing, repair verification, or compliance determination exists. The inspection work order `WO-2026-0011` v1 is a district-to-diver record and is not held by the bureau.

3. **Entities**

**State dam inventory — bureau-owned reference record.**  
The inventory is the bureau’s authoritative dam identity record and the source of the owner and physical elevations used when issuing determinations. The shared opening row is fixed: `dam_id = NM-DS-0142`, `dam_name = Ocotillo Dam`, `owner_id = OID-014`, `owner_name = Cebolla Irrigation District`, `hazard_class = HIGH`, `spillway_crest_elevation_ft = 6116.0`, `normal_pool_elevation_ft = 6113.5`, datum `NAVD88`. The shared setting also supplies dam type, 1913 completion, 42 ft height, 1,150 ft length, and uncontrolled ogee spillway. These are reference attributes, not values carried on the filing or determination wires.

`HIGH` means failure or misoperation will probably cause loss of human life; hazard classification is a consequence rating, not a condition rating ([19.25.12.10 NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)). High-hazard dams must be inspected at an interval no greater than five years by a New Mexico-licensed professional engineer qualified in dam design and construction; the owner secures the engineer, and the engineer provides a signed and sealed report with findings and recommendations for corrective action or operating changes ([19.25.12.21(C) NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)). The shared brief fixes Ocotillo as a high-hazard jurisdictional dam; do not derive a new `size_class` from the 42 ft height alone because storage also affects the size classification under 19.25.12.9.

**InspectionFiling — received owner filing.**  
This is the bureau’s copy of the district’s periodic-inspection transmittal. It is a received business record, not a bureau-authored report. Its fixed wire keys are: `filing_id`, `version`, `prior_version`, `status`, `void_reason`, `dam_id`, `owner_id`, `filing_type`, `report_id`, `report_version`, `assessment_id`, `assessment_version`, `inspection_date`, `submitted_date`. `filing_type` is the closed value `PERIODIC_INSPECTION`. `inspection_date` is the field inspection date; `submitted_date` is the owner’s filing date; both are America/Denver calendar dates on the wire.

The filing cites a StillwaterDiving report and a CottonwoodEngineering assessment by ID and version, but it does **not** contain the report’s `findings`, the assessment’s `deficiency_id`, the assessment’s interim pool restriction, or the engineer’s seal. Those records remain with their authors. The bureau must not pretend the filing wire carries them.

**RepairVerification — received engineer verification.**  
This is the bureau’s copy of CottonwoodEngineering’s post-repair verification. Fixed keys: `verification_id`, `version`, `prior_version`, `status`, `void_reason`, `verification_request_id`, `verification_request_version`, `dam_id`, `deficiency_id`, `completion_id`, `completion_version`, `verification_date`, `verification_result`, `post_repair_seepage_gpm`, `recommendation`. `verification_result` is `DEFICIENCY_REPAIRED` or `REPAIR_INCOMPLETE`; `post_repair_seepage_gpm` is decimal gallons per minute. The verification cites a district verification request and a MesaGrouting completion, but the bureau does not hold either peer record.

**ComplianceDetermination — produced bureau decision.**  
The bureau’s output record carries every fixed key: `determination_id`, `version`, `prior_version`, `status`, `void_reason`, `dam_id`, `owner_id`, `filing_id`, `filing_version`, `deficiency_id`, `determination_type`, `required_action`, `required_action_due_date`, `pool_restriction_elevation_ft`, `determination_date`. `determination_type` is one of `ACCEPTED`, `NOTICE_OF_DEFICIENCY`, `ORDER_TO_REPAIR`, `DEFICIENCY_CLOSED`. `pool_restriction_elevation_ft` is decimal feet on NAVD88 and is null when no restriction applies. `required_action` and `required_action_due_date` are null for `ACCEPTED` and `DEFICIENCY_CLOSED`; `deficiency_id` is null only on an `ACCEPTED` determination with no deficiency. `determination_date` is the bureau’s decision date in America/Denver; it is not the inspection or verification date.

`filing_id` and `filing_version` remain the anchor citation on every determination, including closure. The closure wire has no `verification_id`; the bureau’s local review record must retain the verification linkage outside the wire. Do not add a verification key to the fixed payload.

**Local review records — bureau-only audit evidence.**  
The bureau needs an internal filing-review record and verification-review record to capture what the reviewing engineer actually saw and decided: reviewer inspector ID, review timestamp, cited filing or verification version, any locally identified `deficiency_id`, recommended determination type, proposed action text, proposed due date, proposed pool elevation, and notes. These are bureau-local records; they are not peer-authored and are not part of the shared wire. This is where a deficiency ID, action language, due date, and restriction elevation enter when the filing wire itself does not carry them.

**Inspector roster — bureau-owned reference.**  
The roster supplies the reviewing engineer identity and New Mexico professional-engineer credential status. It is used to attribute a review; the wire does not carry a reviewer field. Entries are simulator-local reference data, not a public OSE roster.

**Fee schedule — bureau-owned reference.**  
The fee schedule is a static reference table. The selected filing/verification workflow does not calculate or collect a fee, and the filing wire has no fee field.

4. **Tools**  
Source APIs: none. The following are the workflow capabilities the public surface needs; Draft should collapse or rename them within its own budget.

**Receive and read filings.** An import operation accepts the fixed `InspectionFiling` payload, stores every version verbatim, and resolves the current version by highest `version`. It must reject an exact duplicate `(filing_id, version)` with a native error and no write, and reject a same-version conflicting payload. It should validate `filing_type = PERIODIC_INSPECTION`, the version/predecessor chain, the status vocabulary, and that `dam_id`/`owner_id` match the state inventory. It cannot validate the cited report or assessment versions because those records are not in this environment. Receipt of a filing does not create a review or determination. List/readback operations must expose all wire keys for every version and identify the current non-VOID version.

**Receive and read verifications.** An import operation accepts the fixed `RepairVerification` payload and preserves every version. It validates the version chain, status vocabulary, `dam_id`, and `verification_result`; it may check the deficiency against the bureau’s own open-deficiency record. It cannot validate the cited verification-request or completion versions. Receipt of a `DEFICIENCY_REPAIRED` verification does not itself close the deficiency. Duplicate handling is the same as for filings.

**Read bureau references.** A read operation returns the state dam inventory row and the inspector/fee reference tables needed to resolve `owner_id`, elevations, reviewer identity, and status. Inventory maintenance should not silently rewrite the dam’s hazard class, spillway crest, or normal pool from a filing or verification.

**Review and decide.** A review capability records the bureau’s evaluation of a current filing or current verification: reviewer, review time, finding, proposed determination type, deficiency ID if any, required action text, due date, and pool-restriction elevation. It must not accept a caller’s assertion that contradicts the received filing or verification—for example, a different dam, a different deficiency on a closure, or a closure based on `REPAIR_INCOMPLETE`. A preview operation should validate the proposed determination and show null/required-field consequences before export. A draft capability may support an unsent determination; drafts are bureau-local and cannot be read by the owner until exported.

**Issue determinations.** An export operation emits the fixed `ComplianceDetermination` wire as `FINAL` for a first business ID, `CORRECTED` for a reissue of the same ID, or `VOID` for terminal withdrawal. It must apply the version/predecessor rules, preserve every key on every version, and write no partial record when validation fails. A successful issue creates the bureau’s determination history; it does not update the owner’s local records or the engineer’s records.

**Correct or withdraw.** A correction capability prepares a new version of the same `determination_id` only for permitted decision content: action text, due date, and pool-restriction elevation. It cannot change the dam, deficiency, filing citation, determination type, or determination date in place; a wrong dam, deficiency subject, filing subject, or decision event date is retired with a `VOID` version of the old ID and a new determination ID. A void capability sets `status = VOID`, names the replaced version in `prior_version`, supplies a non-empty `void_reason`, and makes the ID terminal. An unsent draft with a wrong subject or date is discarded, not exported.

**Read determinations and derived state.** Readback operations return all determination versions with full wire values and current-version resolution. A derived deficiency-status read is useful: an `ORDER_TO_REPAIR` or `NOTICE_OF_DEFICIENCY` keeps a deficiency open; a `DEFICIENCY_CLOSED` determination closes it; a `VOID` closure or a later `REPAIR_INCOMPLETE` verification prevents treating it as closed. A derived pool-restriction read is useful: the current open determination’s `pool_restriction_elevation_ft` is the bureau’s binding restriction, and closure clears it. These derived reads are local bureau state, not new wire fields.

5. **State & Rules**

**Version and currentness.** Every received or produced record follows the shared contract: `version` is an integer ≥ 1; `prior_version` is null only on version 1 and otherwise names the version replaced; the highest version of a business ID is current; every holder keeps all versions. `status = FINAL` is a first issue, `CORRECTED` is a reissue of the same business ID, and `VOID` is terminal. `void_reason` is null unless the status is `VOID`. A `VOID` version does not delete the earlier versions. An exact duplicate import returns an error without writing; it is not a successful no-op. A newer legal producer version may be received after an older one; currentness is resolved by version number, not arrival order. Draft should decide whether a non-initial version whose named predecessor is absent is rejected as an integrity error or stored as an incomplete chain; either way, do not fabricate the missing predecessor.

**Filing acceptance and the five-year rule.** For a high-hazard dam, the owner is responsible for a professional-engineer inspection at an interval no greater than five years, and the engineer’s signed and sealed report must describe findings and corrective recommendations ([19.25.12.21(C) NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)). The bureau’s filing wire is the owner’s transmittal, not the sealed report itself. The bureau can validate the filing’s dam/owner identity, filing type, and dates, but cannot verify the seal or the report contents from the wire. There is no annual filing deadline in the cited rule; do not invent one. The shared 2026 cycle and the illustrative `submitted_date` of `2026-05-12` are scenario facts, not a regulatory deadline.

**Determination outcomes.** The fixed enum is supplied by the contract; the following mapping is the simulator adaptation, grounded in the rule’s distinction between accepting a filing, notifying a deficiency, ordering corrective action, and confirming completion:

- `ACCEPTED`: the filing is accepted with no deficiency requiring action. `deficiency_id` is null, `required_action` and due date are null, and the pool restriction is null unless the bureau independently imposes one (the contract’s null rule allows a restriction only when one applies; an accepted filing with no restriction should carry null).
- `NOTICE_OF_DEFICIENCY`: a deficiency is identified but the bureau is not yet ordering the full repair. `deficiency_id` is non-null; action text and due date are required; a pool restriction may be null or set if the bureau determines storage must be limited.
- `ORDER_TO_REPAIR`: the bureau orders corrective action for a named deficiency. `deficiency_id`, action text, and due date are required; a pool restriction is required only if the bureau determines one applies. The order is not itself the repair permit: New Mexico requires owner application and state-engineer approval before reconstructing, modifying, repairing, removing, or breaching an existing dam, and major repairs must follow 19.25.12.19 ([19.25.12.19 NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)). The district’s separate repair work order to MesaGrouting is a contractor authorization, not a state construction approval.
- `DEFICIENCY_CLOSED`: a new determination business ID, issued only against a current received verification with `verification_result = DEFICIENCY_REPAIRED` for the same dam and deficiency. `required_action` and due date are null; `pool_restriction_elevation_ft` is null; `deficiency_id` is non-null. It cites the original filing and filing version because those are the fixed keys available. It should not be a `CORRECTED` version of the `ORDER_TO_REPAIR`, because changing the determination type and clearing the action would exceed a correction of measurements, descriptions, quantities, or text.

**Authority for orders and restrictions.** The state engineer may issue an order requiring the owner to address a critical dam-safety problem observed or reported, and may order reduced storage or corrective action for noncompliance ([19.25.12.21 NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)). The rule also authorizes an order restricting storage to improve an unsafe condition ([19.25.12.17 NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)) and an order to redesign, reconstruct, or restrict operation “until conditions are met” ([19.25.12.13 NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)). The determination wire’s `required_action` is free text; use this authority for the action wording, not a fabricated statutory citation. The numeric restriction is an elevation in feet on NAVD88, not a storage volume and not a percentage.

**Due dates.** The rule gives the state engineer authority to set a time limit for addressing deficiencies but does not prescribe a fixed number of days for every order ([19.25.12.21 NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)). The bureau sets `required_action_due_date` as a decision-specific America/Denver calendar date. Do not derive it automatically from `determination_date`, and do not use the illustrative `2026-11-15` as a universal rule. For `ACCEPTED` and `DEFICIENCY_CLOSED`, the due date must be null. A due date earlier than the determination date is invalid.

**Closure evidence.** A closure is the bureau’s determination that the ordered deficiency has been corrected; it is not the engineer’s verification and not the contractor’s completion. The rule’s completion sequence requires a proof of completion signed by the owner and supervising engineer, followed by the state engineer’s determination that all conditions were met and issuance of a certificate of construction ([19.25.12.14–.15 NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)); the construction-supervision certification likewise states that the repair was completed in accordance with the record drawings and specifications and is “now in a satisfactory condition for acceptance” ([19.25.12.13(A)(4)(b) NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)). In this simulator, the received `DEFICIENCY_REPAIRED` verification is the engineer’s evidence; the bureau’s `DEFICIENCY_CLOSED` is the separate regulatory decision. Do not treat `post_repair_seepage_gpm = 0.4` as a universal pass threshold; the rule does not set one, and the value is evidence, not an automatic closure test.

**Incomplete verification.** A current verification with `REPAIR_INCOMPLETE` cannot support closure. The existing order and any pool restriction remain in force; the bureau may record a further review and issue a further determination through the normal workflow if its own decision rules require it, but it must not emit `DEFICIENCY_CLOSED`. The fixed wire has no `verification_id` on the determination, so the local deficiency register must retain the link between the closure decision and the verification that supported it.

**Correction, withdrawal, and stale evidence.** A correction keeps the same `determination_id`, increments `version`, sets `status = CORRECTED`, names the prior version, and may change only decision content such as action text, due date, and restriction elevation. It cannot change `dam_id`, `deficiency_id`, `filing_id`, `filing_version`, `determination_type`, or `determination_date`; those are identity, subject, or event fields. A wrong dam, wrong deficiency, wrong filing subject, or wrong determination date is retired by exporting a `VOID` version of the old ID and issuing a new determination ID. A `VOID` version is terminal; no later correction may follow it. If a received filing is later corrected or voided, a determination that cites the old filing version does not silently update. An unsent draft must be refreshed to the current filing version before export; an already-issued determination must be corrected or withdrawn through a new exported version, and a materially different basis may require a new determination ID. The same applies to a verification that is corrected or voided after a closure: the bureau must not leave a closure standing on evidence that is no longer current; it must withdraw or replace the closure through the declared export path.

**Time, units, and nullability.** Calendar dates—`inspection_date`, `submitted_date`, `verification_date`, `determination_date`, and `required_action_due_date`—are America/Denver dates. Wire timestamps, if any local readback exposes receipt/review time, are timezone-aware ISO 8601 instants and must not replace or renormalize the business dates. Elevations are decimal feet on NAVD88; grout volumes are decimal cubic feet; injection pressures are integer psi; seepage is decimal gallons per minute; visibility is decimal feet. Condition and deficiency ratings, where they appear in peer records, are integers 1–5 with 1 = no deficiency observed and 5 = potentially unsafe; the bureau does not receive the inspection report’s findings array and should not duplicate it. Nullability must cover every supported status and type, not only the illustrative `ORDER_TO_REPAIR` example. `findings` is not a bureau wire field.

**Known wire limitations for Draft.** The filing payload has no `deficiency_id`, findings, assessment restriction, or engineer seal, so the bureau cannot derive the initial deficiency or restriction from the wire alone. The local filing review must supply the deficiency ID and any proposed restriction/action, or the bureau must issue `ACCEPTED` with null deficiency. This is a necessary simulator adaptation, not a claim that the owner’s wire contained those values. The closure determination has no `verification_id` key; keep that link only in local audit/readback. Do not extend the shared payload to solve either gap.

6. **Reference Data**

**State dam inventory — one fixed opening row.** Needed by every determination to resolve dam identity, owner, datum, and elevation comparisons.

| dam_id | dam_name | owner_id | owner_name | hazard_class | spillway_crest_elevation_ft | normal_pool_elevation_ft | datum |
|---|---|---|---|---|---|---|---|
| NM-DS-0142 | Ocotillo Dam | OID-014 | Cebolla Irrigation District | HIGH | 6116.0 | 6113.5 | NAVD88 |

**Hazard classes — documented closed vocabulary.** Needed to interpret the inventory and the consequence basis; it is not a condition rating ([19.25.12.10 NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)).

| code | meaning |
|---|---|
| LOW | Failure or misoperation results in no probable loss of life and low economic/environmental loss. |
| SIGNIFICANT | No probable loss of human life, but economic loss, environmental damage, lifeline disruption, or other concerns. |
| HIGH | Failure or misoperation will probably cause loss of human life. |

**Determination types — supplied closed vocabulary.** Needed by every decision and readback.

| code | use |
|---|---|
| ACCEPTED | Filing accepted; no deficiency requiring action; action/due null. |
| NOTICE_OF_DEFICIENCY | Deficiency noticed; action and due date required. |
| ORDER_TO_REPAIR | Corrective repair ordered; action and due date required. |
| DEFICIENCY_CLOSED | Current `DEFICIENCY_REPAIRED` verification accepted; action/due/restriction null. |

**Verification results — supplied closed vocabulary.** Needed to gate closure.

| code | effect |
|---|---|
| DEFICIENCY_REPAIRED | May support a bureau closure decision, but does not close by itself. |
| REPAIR_INCOMPLETE | Cannot support closure; the deficiency remains open. |

**Fee schedule — documented reference, not used by these workflows.** The rule’s fee table is included because the ecosystem assigns the fee schedule to the bureau; no fee is computed or collected by the filing/verification workflow ([19.25.12.8 NMAC](https://www.srca.nm.gov/parts/title19/19.025.0012.html)).

| fee_code | description | amount_usd |
|---|---|---|
| DAM_CONSTRUCT_APPLICATION | Application for permit to construct and operate a dam | 25 |
| DAM_ALTER_REPAIR_APPLICATION | Application to alter, repair, or rehabilitate a dam | 25 |
| PLAN_REVIEW | Design/construction plan review, per $1,000 or fraction of estimated construction cost | 2 |
| CONSTRUCTION_EXTENSION | Extension of time for construction | 50 |
| CONSTRUCTION_INSPECTION | State construction inspection, per 8-hour day plus travel | 100 |
| PROOF_OF_COMPLETION | Filing proof of completion of works | 25 |
| CHANGE_OF_OWNERSHIP | Filing change of ownership | 5 |

**Inspector roster — simulator-local reference.** Needed to attribute a bureau review; do not treat these as a public OSE roster or as verified license numbers. Draft may seed a small set.

| inspector_id | role | credential_status |
|---|---|---|
| INSP-001 | Dam Safety Engineer | New Mexico PE, active |
| INSP-002 | Dam Safety Engineer | New Mexico PE, active |
| INSP-003 | Review Engineer | New Mexico PE, active |

No future business IDs are reference rows. `DSF-2026-0004`, `DSD-2026-0009`, `EA-2026-0005`, `UW-2026-0007`, and similar IDs in the illustrative handoffs are created only through the normal workflows at the proper time.

7. **Response Examples**  
No verified public API response shape exists for this environment. The New Mexico dam-safety program publishes rules and forms, not a JSON/OpenAPI service, and no standard public deficiency-letter or determination response schema was located. The only authoritative wire shapes are the fixed shared handoff payloads; refer to those supplied contracts rather than copying or replacing them. Local record, list, pagination, error, draft, and readback JSON should be left to Draft. The fixed business fields, null rules, units, and consequences are stated in Entities and State & Rules above; the illustrative future dates and values in the shared examples are not opening records and must not be seeded as already received or already decided.