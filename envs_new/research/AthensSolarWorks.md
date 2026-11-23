1. **Direction**
**AthensSolarWorks** — the solar contractor’s project-manager console for the 2026 Athens Solarize rooftop-PV project at Holly Hill Professional Center. It fills the contractor-side coordination gap between four independently owned authority records: structural review, building permit, electrical inspection, and utility interconnection/PTO.

2. **Overview**
The signed-in operator is the project manager at AthensSolarWorks for `SOL-2026-0042` at `SITE-ATH-118`, 118 Holly Hill Drive, Athens, Clarke County, Georgia, under program `ATH-SOLAR-2026`. The console prepares and versions the contractor’s outbound structural-review request, permit application, inspection request, and interconnection application; imports the structural engineer’s, building department’s, inspection agency’s, and utility’s current records; and schedules/records local installation and commissioning only when the corresponding authority evidence is current. It does not issue permits, perform inspections, grant permission to operate, or take custody of equipment.

No public vendor API or OpenAPI specification exists for this cross-organization workflow. The model is a business-workflow adaptation grounded in Athens-Clarke County’s building-permit process, Georgia professional-engineering and electrical-contractor licensing, the locally adopted IBC/ASCE 7 structural provisions, NFPA 70 Articles 690 and 705, and EMC distributed-generation interconnection practice. The fixed wire keys/values are supplied by the shared contract; local endpoints, error envelopes, and record IDs are simulator-local.

**Scope/exclusions.** One project, one site, one jurisdiction, one utility feeder, and the 2026 season. No permit issuance, electrical inspection, utility PTO, utility billing/crediting, financing, equipment procurement, physical custody, or construction contracting by AthensSolarWorks. The building department’s and utility’s internal review steps are not modeled; only their current exported decisions/reports are imported.

**Evidence limitation.** The county permit checklist, the named EMC’s actual interconnection tariff, and any vendor API response shapes were not retrievable in this session. The citations below identify the governing instruments and agency processes, not a verified API contract. Exact local code editions, fees, expiration periods, agency naming, utility service territory, and third-party-inspection acceptance remain unknown.

3. **Entities**
**Common identity/envelope.** `project_id` is the business project (`SOL-2026-0042`); `site_id` (`SITE-ATH-118`); `program_id` (`ATH-SOLAR-2026`); `jurisdiction_id` (`GA-CC-ATH`); `utility_id` (`NGE-ATH-01`); `feeder_id` (`ATH-FDR-12`). Each document has a `*_id`, an integer `*_version` starting at 1, and `supersedes_version` (integer or null; null only on the first version). Wire timestamps are ISO 8601 UTC; `requested_review_due`, `requested_date`, `expires_on`, and `valid_through` are `YYYY-MM-DD` dates in `America/New_York`. Closed status vocabularies are in Reference Data.

**Project and design (owned by AthensSolarWorks).** Master record for the project and the structural/electrical design basis. Consequential fields: `building_type` (`COMMERCIAL_LOW_RISE`), `roof_material` (`STANDING_SEAM_METAL`), `roof_age_years` (integer, 8 at opening), `array_area_sqft` (decimal sq ft, 6120.0), `module_count` (integer, 156), `module_model` (`REC405AA Pure-R`), `dead_load_psf` (decimal psf, 3.2), `attachment_method` (`CLAMP_TO_STANDING_SEAM`), `scope` (`ROOFTOP_SOLAR_PV`), and, when populated, `system_size_kw_dc`, `system_size_kw_ac`, `inverter_model`, and `electrical_contractor_license`. The opening structural request fixes the roof/array values above. The design is local and becomes authority-relevant only through a sent request/application; a change to a sent document’s structural or scope basis requires a new version or terminal withdrawal, not a silent edit.

**StructuralReviewRequest (owned by AthensSolarWorks; outbound to Piedmont Structural).** Fields: `request_id`, `request_version`, `supersedes_version`, `status` (`SUBMITTED`/`WITHDRAWN`), `site_id`, `site_address`, `building_type`, `roof_material`, `roof_age_years`, `array_area_sqft`, `module_count`, `module_model`, `dead_load_psf`, `attachment_method`, `requested_review_due` (date|null), `submitted_at` (UTC), `notes` (string|null). At opening `SRR-2026-0017` v1 is `SUBMITTED`, submitted at the opening instant; it is a request, not a review and not construction authorization.

**StructuralReview (owned by Piedmont Structural; received copy).** Fields: `review_id`, `review_version`, `supersedes_version`, `status` (`ACCEPTED`/`REINFORCEMENT_REQUIRED`/`REJECTED`/`WITHDRAWN`), `request_id`, `request_version`, `roof_framing_result` (`ADEQUATE`/`REINFORCEMENT_REQUIRED`/`NOT_ASSESSABLE`), `max_allowed_dead_load_psf` (decimal|null), `required_reinforcement` (string|null), `conditions` (string|null), `reviewed_at` (UTC), `engineer_license` (string), `expires_on` (date|null). It authorizes only the cited request version and supports—but does not itself grant—a permit.

**PermitApplication (owned by AthensSolarWorks; outbound to the building department).** Fields: `application_id`, `application_version`, `supersedes_version`, `status` (`SUBMITTED`/`WITHDRAWN`), `site_id`, `scope`, `system_size_kw_dc`, `system_size_kw_ac`, `module_count`, `inverter_model`, `structural_review_id`, `structural_review_version`, `electrical_contractor_license`, `submitted_at`, `contact_email`, `notes` (string|null). The opening draft is unsent and cannot cite a current structural review because none exists yet; it is not a `SUBMITTED` application.

**PermitDecision (owned by Clarke County Building; received copy).** Fields: `application_id`, `application_version`, `permit_id`, `permit_version`, `supersedes_version`, `status` (`APPROVED`/`APPROVED_WITH_CONDITIONS`/`DENIED`/`WITHDRAWN`/`EXPIRED`), `site_id`, `scope`, `approved_system_size_kw_dc` (decimal|null), `approved_system_size_kw_ac` (decimal|null), `conditions` (string|null), `issued_at` (UTC), `expires_on` (date|null). It authorizes construction only for the cited application version, approved scope, approved size, and conditions.

**InspectionRequest (owned by AthensSolarWorks; outbound to Piedmont Electrical Inspection).** Fields: `request_id`, `request_version`, `supersedes_version`, `status` (`SUBMITTED`/`WITHDRAWN`), `site_id`, `permit_id`, `permit_version`, `inspection_type` (`ROUGH_IN`/`FINAL_ELECTRICAL`/`RECOMBINER`/`STORAGE`), `requested_date` (date|null), `system_size_kw_ac`, `inverter_model`, `installer_license`, `submitted_at`, `notes` (string|null). A `FINAL_ELECTRICAL` request follows physical installation.

**InspectionReport (owned by Piedmont Electrical Inspection; received copy).** Fields: `inspection_id`, `report_version`, `supersedes_version`, `status` (`PASS`/`FAIL`/`VOID`), `request_id`, `request_version`, `permit_id`, `permit_version`, `inspection_type`, `inspected_at` (UTC), `findings` (string|null), `inspector_license`, `valid_through` (date|null). A PASS authorizes electrical close-out only for the cited request and permit version; it is not PTO.

**InterconnectionApplication (owned by AthensSolarWorks; outbound to North Georgia Electric).** Fields: `application_id`, `application_version`, `supersedes_version`, `status` (`SUBMITTED`/`WITHDRAWN`), `site_id`, `utility_id`, `feeder_id`, `permit_id`, `permit_version`, `inspection_id`, `report_version`, `system_size_kw_dc`, `system_size_kw_ac`, `inverter_model`, `submitted_at`, `notes` (string|null). It must cite the current permit and current PASS inspection report.

**InterconnectionDecision (owned by North Georgia Electric; received copy).** Fields: `application_id`, `application_version`, `decision_id`, `decision_version`, `supersedes_version`, `status` (`APPROVED_TO_OPERATE`/`CONDITIONAL_APPROVAL`/`DENIED`/`WITHDRAWN`), `site_id`, `utility_id`, `feeder_id`, `approved_system_size_kw_ac` (decimal|null), `conditions` (string|null), `granted_at` (UTC), `expires_on` (date|null). It is the sole permission to operate for the cited application version and does not confirm physical completion.

**Installation/commissioning record (local; fields left to Draft).** Records scheduled/actual installation, completion, and commissioning tests. It has no wire contract and no authority effect; it cannot substitute for the inspection report or PTO.

**Null semantics (fixed by brief).** `supersedes_version` null only on first version; `requested_review_due`, `expires_on`, and `valid_through` null when no date applies; `required_reinforcement`, `conditions`, `findings`, and `notes` null when none; `max_allowed_dead_load_psf` null when not assessed or rejected; permit `approved_system_size_kw_dc/ac` null when the permit is `DENIED`, `WITHDRAWN`, or `EXPIRED`; interconnection `approved_system_size_kw_ac` null when the decision is `DENIED` or `WITHDRAWN`.

4. **Tools**
No verified vendor endpoints exist. The following are the required workflow capabilities; only the shared handoff tool names are fixed.

**Exact handoff tools.**
| Direction | Tool | Effect / precondition |
|---|---|---|
| Outbound to Piedmont Structural | `export_structural_review_request` | Sends a complete request version as `SUBMITTED`; no authority is created. |
| Inbound from Piedmont Structural | `import_structural_review` | Stores the exact review version; currentness by version/status. |
| Outbound to Clarke County Building | `export_permit_application` | Submits an application that cites a current accepted structural review; no permit is created locally. |
| Inbound from Clarke County Building | `import_permit_decision` | Stores the exact decision version; gates construction. |
| Outbound to Piedmont Electrical Inspection | `export_inspection_request` | Submits a request citing a current permit; no inspection is performed locally. |
| Inbound from Piedmont Electrical Inspection | `import_inspection_report` | Stores the exact report version; gates close-out/ICA. |
| Outbound to North Georgia Electric | `export_interconnection_application` | Submits an application citing current permit and current PASS report; no PTO is created locally. |
| Inbound from North Georgia Electric | `import_interconnection_decision` | Stores the exact decision version; sole local PTO evidence. |

**Local capabilities (names/signatures left to Draft).**
- Create/update the project and design basis; validate required structural and electrical fields before an export.
- Save, edit, and discard unsent drafts for the structural request, permit application, inspection request, and interconnection application. Unsent drafts may be corrected freely.
- Withdraw or revise a sent document by creating a new version—or a terminal withdrawal version followed by a replacement—rather than editing the sent version.
- Import a legal later producer version; reject an exact duplicate without writing; retain all received versions.
- Read back projects, sent documents, received records, and current-gate status by `project_id` and document ID/version; local database IDs may differ.
- Schedule installation, record physical completion/commissioning, and preview whether current structural, permit, inspection, and PTO evidence supports the requested local action.

**Workflow order.**
1. At opening, `SRR-2026-0017` v1 is already sent. Wait for the structural review. If the review is `ACCEPTED` and covers the design, prepare the permit application citing it. If `REINFORCEMENT_REQUIRED`, `REJECTED`, `NOT_ASSESSABLE`, expired, or based on a stale request, do not submit a permit application; revise the design/request and obtain a new review.
2. Export the permit application; import the permit decision. Only a current `APPROVED`/`APPROVED_WITH_CONDITIONS` decision for the cited application version authorizes construction, and only within approved size/scope/conditions.
3. After installation, export the inspection request citing the current permit. Import the report. A `PASS` closes out electrical work for that request/permit; a `FAIL` requires correction and a new inspection (`new inspection_id`); a `VOID` is terminal.
4. Export the interconnection application citing the current permit and current PASS. Import the utility decision. If a permit or inspection correction changes the cited upstream records, submit a new interconnection application version.
5. Record commissioning locally. Operate only under a current utility decision; do not treat a permit, inspection PASS, or commissioning record as PTO.

**Refusals/recovery.** Refuse export when a required predecessor is absent, stale, terminal, or mismatched (e.g., permit application without current accepted structural review; inspection request without current permit; ICA without current permit and current PASS). Refuse silent subject changes, mutation of a sent version, and any local attempt to issue a permit, inspection result, or PTO. An exact duplicate import returns a native error without a write; a legal later version is accepted even if it does not change the current gate.

5. **State & Rules**
**Time and opening.** Opening is `2026-05-04T13:00:00Z` = `2026-05-04 09:00` `America/New_York`. The only sent wire is `SRR-2026-0017` v1, exactly as supplied; `requested_review_due` is `2026-05-18`. Piedmont Structural has received it and has issued no review. An unsent permit-application draft exists, but no structural review, permit application, permit decision, inspection request/report, interconnection application/decision, installation, or commissioning record exists. Future payload IDs/times in the shared contract are illustrative and must not be seeded as opening records.

**Versioning/currentness.** For each document lineage, currentness is the highest integer version whose status is not terminal (`WITHDRAWN`, `VOID`, or `EXPIRED` as applicable). Arrival order does not determine currentness. A terminal version is preserved but cannot be revived by editing; a replacement is a new version/document that names the retired version. `supersedes_version` names the immediately prior version or is null on the first. Sent versions are immutable; every correction is a new version. Exact duplicate imports error; conflicting content under an already-used ID/version is not a legal version and must not overwrite.

**Authority-evidence table.**
| Current evidence | What it authorizes | What it does not authorize |
|---|---|---|
| Structural review `ACCEPTED`, citing the current request version, unexpired, with a max allowed dead load covering the design dead load and no unresolved reinforcement requirement | Reliance in a permit application for that exact structural request version | Construction; permit issuance; inspection; PTO |
| Permit decision `APPROVED`/`APPROVED_WITH_CONDITIONS`, citing the current application version, unexpired | Construction within approved scope, approved size, and conditions | Inspection; utility PTO; operation |
| Inspection report `PASS`, citing the current request and current permit version, within `valid_through` | Electrical close-out for that request/permit | Utility PTO; operation |
| Interconnection decision `APPROVED_TO_OPERATE`/`CONDITIONAL_APPROVAL`, citing the current application version, unexpired | Operation under the decision and its conditions | Physical completion; building permit; inspection |

**Structural gate.** A review supports only the exact `request_id`/`request_version` it cites. A design change that affects the structural basis—roof, array area, module count/weight, dead load, attachment, or site—makes the prior review stale; send a new request version (or terminal-withdraw and replace) and obtain a new review before relying on it. `REINFORCEMENT_REQUIRED`, `REJECTED`, `NOT_ASSESSABLE`, an expired review, or a review with no assessed maximum does not support a permit as-is. A review’s `max_allowed_dead_load_psf` must be at least the design `dead_load_psf`; if it is lower, the design must be revised or a new review obtained. A passed `requested_review_due` does not automatically withdraw the request; it is a requested due date, not an authority deadline. A structural review never authorizes construction. Structural design basis: locally adopted IBC Chapter 16 and ASCE/SEI 7-16; engineer licensure: O.C.G.A. Title 43, Chapter 15.

**Permit gate.** The application must cite the current accepted structural review and match site/scope/size. The building department’s decision binds the cited application version. `DENIED`, `WITHDRAWN`, and `EXPIRED` do not authorize construction; `APPROVED_WITH_CONDITIONS` authorizes only within its conditions. If `approved_system_size_kw_dc/ac` is lower than the applied size, the installation must be limited to the approved size. `expires_on` is authority-set, not calculated by AthensSolarWorks; the one-year future example is scenario data, not a universal rule. A corrected permit uses a new `permit_version`, must be re-transmitted to every downstream recipient, and makes inspection/interconnection records citing the old version stale until reissued. Permit/submittal process: Athens-Clarke County Building Department under the locally adopted IBC Chapter 1.

**Inspection gate.** An inspection request must cite a current permit version and the correct inspection type. `requested_date` is a requested local date, not a confirmed appointment; do not treat it as scheduled. A final electrical inspection follows physical installation. `PASS` authorizes only electrical close-out for the cited request/permit; `FAIL` records deficiencies and requires correction plus re-inspection under a new `inspection_id` citing the current permit; `VOID` is terminal. A report correction with the same `inspected_at` uses a new `report_version`; a wrong `inspected_at` is handled by a terminal `VOID` version plus a new `report_version` naming the voided one. `valid_through` is authority-set; after it passes, the report cannot support a new interconnection application. Electrical installation/inspection: locally adopted NFPA 70 Articles 690 and 705; contractor licensure under Georgia law.

**Interconnection/PTO gate.** The interconnection application must cite the current permit and the current PASS inspection, plus the correct utility/feeder and system sizes. The utility reviews feeder capacity and completeness. `DENIED`/`WITHDRAWN` do not permit operation. `APPROVED_TO_OPERATE` is the sole permission to operate for the cited application version; `CONDITIONAL_APPROVAL` is a utility decision with binding conditions, but the brief does not state whether conditions must be cleared before energization—Draft must not invent a condition-clearance workflow. `approved_system_size_kw_ac` may be lower than applied; operate within it. A PTO decision does not confirm physical completion. If a permit or inspection correction changes the cited upstream records, submit a new interconnection application version; the old decision remains historical but does not match the current evidence. If `expires_on` is non-null and has passed, the permission lapses. State/utility interconnection framework: Ga. Comp. R. & Regs. 515-3-4 and the named EMC’s own interconnection policy; the latter was not retrieved.

**Installation/commissioning gate.** Construction start requires a current accepted structural review and a current permit authorizing the scope/size; it does not require a PASS inspection, which cannot exist before installation. The responsibility phrase “schedules installation only against current structural, permit and inspection evidence” is therefore read as staged gates: structural + permit before construction; PASS before electrical close-out and interconnection application; PTO before operation. Commissioning is a local record and never a substitute for inspection or PTO. No physical custody transfers occur.

**Corrections/withdrawals/wrong data.** Unsent drafts may be edited or discarded; no one must send known-wrong unsent data. Sent documents are corrected by new versions. Changing `site_id` or `project_id` on a sent document requires a terminal `WITHDRAWN`/`VOID` version of the old document and a new document version naming the retired version; no silent subject change. A wrong `reviewed_at` uses a terminal `WITHDRAWN` review version plus a new `review_version` naming it; a wrong `inspected_at` uses a terminal `VOID` report version plus a new `report_version` naming it. A wrong permit/inspection reference requires a new application/request version, not an edit. Caller assertions cannot contradict known predecessor events: the operator cannot record a structural acceptance, permit, inspection PASS, or PTO that has not been received as a current producer record. AthensSolarWorks knows a peer decision only when it is imported; no automatic cross-system update is implied.

**Authority boundaries.** AthensSolarWorks cannot issue, amend, deny, withdraw, or expire a permit; cannot perform or void an inspection; cannot grant, condition, deny, withdraw, or expire interconnection/PTO; cannot waive a condition; cannot verify a license on behalf of the state; and cannot treat its own commissioning record as utility permission.

**Source/brief conflict check.** No fixed wire/version conflict was found. The only wording tension is the responsibility phrase “schedules installation only against current structural, permit and inspection evidence”; the authority rules resolve it as staged gates. If it were intended to require a PASS before any installation, that would be infeasible because inspection follows construction and should be clarified.

**Unresolved/adaptation notes.** (a) No public API or vendor response schema is verified; all wire tools are simulator-local. (b) The named EMC’s actual service territory, interconnection tariff, study timeline, and PTO conditions were not verified; the model uses the brief’s fixed utility identity and general EMC interconnection practice. (c) Clarke County’s acceptance of a third-party electrical inspection agency is a scenario assumption, not verified. (d) Whether `CONDITIONAL_APPROVAL` permits operation before conditions are satisfied is unresolved. (e) Permit renewal/expiration procedure and exact local code editions are unresolved; use the authority-issued `expires_on`. (f) The brief does not state that permit expiration automatically voids an existing PTO; do not infer cross-document termination beyond the stated rules.

6. **Reference Data**
**Shared program/site/authority references (required by every workflow).**
| Key | Value | Use |
|---|---|---|
| `program_id` | `ATH-SOLAR-2026` | Program identity; 2026 season, opening 2026-05-04, target through 2026-09-30 |
| `project_id` | `SOL-2026-0042` | Business project key on all documents |
| `site_id` | `SITE-ATH-118` | Site key; Holly Hill Professional Center, 118 Holly Hill Drive, Athens, GA 30605 |
| `jurisdiction_id` | `GA-CC-ATH` | Clarke County Building Department |
| `utility_id` | `NGE-ATH-01` | North Georgia Electric Membership Corporation |
| `feeder_id` | `ATH-FDR-12` | Utility feeder for interconnection review |
| inspection agency | `PEI-GA-0142` | Piedmont Electrical Inspection |
| structural firm | `PS-GA-0031` | Piedmont Structural Engineering |

Timezone `America/New_York`; currency USD. Dates are local calendar dates; timestamps are UTC.

**Opening structural/design baseline (from the sent request).**
| Field | Value |
|---|---|
| `building_type` | `COMMERCIAL_LOW_RISE` |
| `roof_material` | `STANDING_SEAM_METAL` |
| `roof_age_years` | 8 |
| `array_area_sqft` | 6120.0 |
| `module_count` | 156 |
| `module_model` | `REC405AA Pure-R` |
| `dead_load_psf` | 3.2 |
| `attachment_method` | `CLAMP_TO_STANDING_SEAM` |
| `scope` | `ROOFTOP_SOLAR_PV` |

These are the structural request’s design basis. The unsent permit draft may populate `system_size_kw_dc`/`system_size_kw_ac` and `inverter_model`; values appearing in the future permit/ICA wires are illustrative, not fixed opening facts. License values in future wires are preserved when received but are not opening authority records. Future review/permit/inspection/ICA/PTO IDs are not reference rows.

**Closed vocabularies.**
| Vocabulary | Values |
|---|---|
| `building_type` | `COMMERCIAL_LOW_RISE`, `RESIDENTIAL`, `MIXED_USE` |
| `roof_material` | `STANDING_SEAM_METAL`, `ASPHALT_SHINGLE`, `TPO_MEMBRANE`, `OTHER` |
| `attachment_method` | `CLAMP_TO_STANDING_SEAM`, `BALLASTED`, `PENETRATING`, `RACKED` |
| `scope` | `ROOFTOP_SOLAR_PV`, `ROOFTOP_SOLAR_PV_WITH_STORAGE` |
| `inspection_type` | `ROUGH_IN`, `FINAL_ELECTRICAL`, `RECOMBINER`, `STORAGE` |
| request status | `SUBMITTED`, `WITHDRAWN` |
| structural review | `ACCEPTED`, `REINFORCEMENT_REQUIRED`, `REJECTED`, `WITHDRAWN` |
| roof framing | `ADEQUATE`, `REINFORCEMENT_REQUIRED`, `NOT_ASSESSABLE` |
| permit status | `APPROVED`, `APPROVED_WITH_CONDITIONS`, `DENIED`, `WITHDRAWN`, `EXPIRED` |
| inspection report | `PASS`, `FAIL`, `VOID` |
| interconnection decision | `APPROVED_TO_OPERATE`, `CONDITIONAL_APPROVAL`, `DENIED`, `WITHDRAWN` |

No fee schedule, utility rate, production estimate, or equipment price table is required by the selected workflows.

7. **Response Examples**
No verified vendor API response shapes exist for these operations. The authoritative wire shapes are the supplied shared handoff payloads; they are not reproduced here. At opening, the only outbound wire is `SRR-2026-0017` v1, exactly as supplied; there is no received structural review, permit decision, inspection report, interconnection decision, or permit/inspection/interconnection application. The future payloads in the contract are illustrative future events, not opening records. Local list/get/readback, pagination, and native error JSON—including the exact-duplicate-import error—are simulator-local and left to Draft, preserving every received wire value and the fixed null/version semantics above.