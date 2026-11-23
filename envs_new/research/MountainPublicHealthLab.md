1. **Direction**
MountainPublicHealthLab fills the missing bench-side counterpart in the BlueRidgeAnimalAlliance: Buncombe County Animal Control can send rabies test orders and consume results, but no member accessions the delivered brain specimen or performs the DFA interpretation. This environment is the one-operator laboratory desk that receives those orders, records specimen receipt and adequacy, records NEGATIVE/POSITIVE/UNSATISFACTORY results, and exports versioned results, corrections and voids back to BCAC.

2. **Overview**
Mountain Public Health Laboratory (MPHL; site `MPHL-LAB`) is the signed-in laboratory manager’s rabies-testing console for Buncombe County, North Carolina, in the 2026 calendar year. The operator imports a BCAC rabies test order, records specimen receipt/accession and DFA suitability, records the interpretation, and exports an immutable versioned result to BCAC. Later test-order versions, result corrections, result voids and mistaken accessions are handled through the same declared handoff; there is no side channel.

The workflow is adapted from the North Carolina State Laboratory of Public Health’s published rabies-testing practice (NCSLPH page updated 2020-06-04, https://ncpublichealth.com/slph-sub/virology-serology/rabies.html), CDC’s *Laboratory Methods for Rabies Testing* (updated 2026-01-20, https://www.cdc.gov/rabies/php/labs-specimens/testing.html), and the Virginia DCLS rabies test catalog (https://dgs.virginia.gov/division-of-consolidated-laboratory-services/resources/test-catalog/rabies). MPHL is a simulator-local laboratory, not an NCSLPH endpoint; no public OpenAPI/Swagger specification or SDK exists for this workflow. The exact wire envelope is the shared BlueRidgeAnimalAlliance contract, not a vendor API.

Scope exclusions: MPHL holds specimens, never animal custody; it does not kennel, place, foster, adopt, enforce or release quarantine, investigate bite incidents, examine or vaccinate animals, authorize rescue transfer, test humans, perform LN34/PCR or serology, transport specimens, bill, or send a separate county-health-department wire.

Naming note: the declared environment and handoff producer are `MountainPublicHealthLab`; the BCAC sketch’s prose “MountainPublicHealthLaboratory” is a display variant, not a different member.

3. **Entities**

**`ReceivedRabiesTestOrderVersion`**
- **Purpose/ownership:** verbatim MPHL copy of each BCAC `export_rabies_test_order` wire; the only authority to accession and test the named animal/specimen. BCAC owns the order; MPHL never edits a received version.
- **Wire fields:** `test_order_id` (string), `version` (integer ≥1), `incident_id` (string; BCAC reference only), `animal_id` (string; BCAC reference only), `species` (`DOG`/`CAT`/`OTHER`/`BAT`), `specimen_type` (`BRAIN`), `collected_at` (ISO 8601 UTC), `submitted_by` (`BCAC`), `priority` (`ROUTINE`/`PRIORITY`), `status` (`ACTIVE`/`VOID`).
- **Local fields:** `imported_at` (UTC audit), `is_current` (highest version), all received versions retained. MPHL has no animal or bite-incident entity; `animal_id` and `incident_id` are references.
- **Constraints:** all ten wire fields are required and non-null; the highest version is current; prior versions stay in history; `status=VOID` retires the business ID; identity fields are immutable across versions (see State & Rules).

Opening record, exactly as supplied by the shared facts:

| Field | Value |
|---|---|
| `test_order_id` | `RTO-2026-0005` |
| `version` | `1` |
| `incident_id` | `BITE-2026-0021` |
| `animal_id` | `ANI-2026-0180` |
| `species` | `BAT` |
| `specimen_type` | `BRAIN` |
| `collected_at` | `2026-06-15T12:30:00Z` |
| `submitted_by` | `BCAC` |
| `priority` | `PRIORITY` |
| `status` | `ACTIVE` |

The specimen is delivered with the order, but MPHL has not accessioned it at opening. No accession, result or outbound result exists.

**`SpecimenAccession`**
- **Purpose/ownership:** MPHL’s receipt and adequacy assessment of the delivered specimen; the sole local authority for result entry.
- **Fields:** `accession_id` (local string, e.g. `ACC-2026-0001`); `test_order_id`; `test_order_version`; `animal_id` copied from the order; `received_at` (ISO 8601 UTC); `condition_code` (local code); `specimen_assessment` (`ADEQUATE`/`LIMITED`/`UNSUITABLE`, derived locally); optional `condition_note`; `status` (`ACTIVE`/`VOID`).
- **Relationships:** references one received order version; at most one current `ACTIVE` accession per order version; one result chain per order version.
- **Constraints:** accession requires a current `ACTIVE` order version; `specimen_type` must be `BRAIN`; `received_at >= collected_at`; `received_at <= current_time`; `UNSUITABLE` forces an `UNSATISFACTORY` result; `LIMITED` forbids a `NEGATIVE` result. Condition codes and assessment are local and never appear on the wire.

Representative local condition mapping: `ADEQUATE`→`ADEQUATE`; `MISSING_REQUIRED_TISSUE`→`LIMITED`; `FORMALIN_FIXED`→`UNSUITABLE`; `UNIDENTIFIABLE_TISSUE`→`UNSUITABLE`; `DECOMPOSED`→`LIMITED` or `UNSUITABLE` by laboratory judgment; `OTHER`→`UNSUITABLE` by default.

**`RabiesResultDraft`**
- **Purpose:** editable, unsent bench result; no wire history until export.
- **Fields:** `draft_id`; `mode` (`NEW`/`CORRECTION`/`VOID`); `test_result_id`; `base_version`; `test_order_id`; `test_order_version`; `animal_id`; `accession_id`; `result`; `completed_at`; `status` (`ACTIVE`/`VOID`); `draft_status` (`DRAFT`/`EXPORTED`/`DISCARDED`); optional local `correction_reason`/`note`.
- **Constraints:** `NEW` starts at version 1, `ACTIVE`; `CORRECTION` is current version + 1, `ACTIVE`, same result ID/order/version/animal and preserved `completed_at`, with only `result` changed; `VOID` is current version + 1, `VOID`, copying all current values; `completed_at >= received_at`; `completed_at <= current_time`; result must be allowed by the accession assessment; at most one open draft per result ID/next version; at most one current `ACTIVE` result per order version.

**`RabiesTestResultVersion`**
- **Purpose/ownership:** exact immutable outbound result wire produced by MPHL; highest version is current; `VOID` retires.
- **Wire fields:** `test_result_id`, `version`, `test_order_id`, `test_order_version`, `animal_id`, `result` (`NEGATIVE`/`POSITIVE`/`UNSATISFACTORY`), `completed_at` (ISO 8601 UTC), `status` (`ACTIVE`/`VOID`).
- **Local metadata:** `exported_at`, `accession_id`, `source_draft_id`, `is_current`.
- **Constraints:** all eight wire fields required/non-null; version starts at 1; higher version is current; `VOID` is terminal; correction preserves `completed_at`; wrong `completed_at`, animal or order reference requires a `VOID` plus a fresh `test_result_id`.

**Static laboratory reference:** lab profile, parties/sites, test menu, code sets and reporting rules. These are stable lookup data, not per-case records.

4. **Tools**
Proposed capability surface; final names, signatures, defaults and response envelopes are Draft’s choice. Each operation below either discovers a valid identifier, advances core state, verifies an effect, or provides a recovery path.

- **Import a test order.** Accept exactly the ten shared wire keys and store every received version verbatim. The highest version becomes current. No accession or result is created by import. Refuse an exact duplicate with a native error and no write; refuse the same ID/version with different values as a version conflict; refuse a lower version as stale; accept a legal higher version. Refuse a later version that changes an identity field (`incident_id`, `animal_id`, `species`, `specimen_type`, `collected_at`, `submitted_by`), and refuse a later `ACTIVE` version after a `VOID`.
- **Read received test orders.** Lookup by `test_order_id`, `incident_id`, `animal_id`, `status`, `priority`, currentness, receipt window, and history. Return every wire field exactly, plus local `imported_at` and `is_current`; do not add local fields to the wire.
- **Accession the specimen.** Given a current `ACTIVE` order version, record `received_at`, `condition_code` and optional note; derive `specimen_assessment`; create the local accession. Refuse if there is no current `ACTIVE` order, the order is `VOID`, the version is superseded at accession time, `specimen_type` is not `BRAIN`, `received_at` precedes `collected_at`, `received_at` is in the future, or an `ACTIVE` accession already exists for that order version.
- **Correct or void an accession.** Allow a note-only correction with audit. Treat a change to `received_at`, condition or assessment as material: block it while a current `ACTIVE` result references the accession; require the result to be voided first. A wrong order/animal/receipt event requires voiding the accession and creating a new one. Voiding an accession discards unsent drafts but preserves exported result history.
- **Read accessions.** Lookup by `accession_id`, order, animal, status and assessment; expose the local receipt/condition fields and the linked order version.
- **Save/update a result draft.** Create a `NEW`, `CORRECTION` or `VOID` draft; derive `test_order_id`, `test_order_version`, `animal_id` and `accession_id` from the accession; allocate a lab result ID for a new result; enforce the result/assessment and time rules; enforce one open draft and one current `ACTIVE` result. `UPDATE` may edit `result` and `completed_at` on a `NEW` draft, only `result` on a `CORRECTION`, and nothing on a `VOID`. A discarded draft creates no wire record and consumes no result version.
- **Export the result.** Emit exactly the eight shared wire keys and preserve the immutable version. Mark the draft `EXPORTED`. Refuse an invalid/stale draft, a result version already exported, or a new `ACTIVE` result when the referenced order version is `VOID`. A `VOID` result version may be exported for an existing result even after the order is retired; an `ACTIVE` correction or fresh result requires an `ACTIVE` order.
- **Read results.** Lookup by `test_result_id`, `test_order_id`, `test_order_version`, `animal_id`, `status`, `result`, currentness, export window and history. Return every wire field exactly plus local export/accession metadata.
- **Reference data.** Return the MPHL profile, valid parties/sites, test menu, specimen requirements, code sets and reporting rules.

A direct get-by-business-ID+version is optional; one filtered readback per record family is sufficient and avoids a CRUD matrix.

5. **State & Rules**

**Version identity and currentness**
- [Shared contract] For every versioned wire, business ID + `version` identifies the record; higher version is current; there is no predecessor field; prior versions stay in receiver history; a correction or retirement is a new version under the same business ID, with `status=VOID` retiring it.
- [Shared contract / simulator enforcement] An exact duplicate import — same `test_order_id`, same `version`, and all ten values identical — returns a duplicate error with no write. Same ID/version with any different value is a version conflict with no write. A lower version is stale. A first-seen ID arriving at version greater than 1 may be accepted as current with an incomplete-history flag; do not invent missing versions. Exact duplicate detection applies even when the duplicate is an older version.
- [Shared contract / BCAC producer surface] Under the same `test_order_id`, `incident_id`, `animal_id`, `species`, `specimen_type`, `collected_at` and `submitted_by` are immutable. BCAC’s declared `version_rabies_test_order` operation corrects only `priority` and `status`; therefore a later version may change only those two fields. A later version that changes identity fields is refused; BCAC must void the current order and issue a fresh `test_order_id`.
- [Shared contract] `VOID` is terminal: no later `ACTIVE` version under the same business ID. A current `VOID` order cannot be accessioned or used for a new `ACTIVE` result.
- [Shared contract] Result versions are independent of order versions. `test_order_version` names the order version actually accessioned and tested, not the latest order version. A later order version does not rewrite an existing accession or result.
- [Simulator] At most one current `ACTIVE` accession per order version and one current `ACTIVE` result per order version. A correction/void is a new version of the same result ID; a fresh result after a void is a new result ID at version 1.

**Authority and testing gate**
- [Shared contract] MPHL may test only after the current `ACTIVE` test order and specimen are received; it has no animal custody.
- [Simulator] Accession is the lab’s receipt record and the only local authority to enter a result. One specimen per order version; a replacement specimen with a new collection time requires a new test order because `collected_at` would change.
- [NCSLPH / simulator] NCSLPH reserves testing for animals that potentially exposed a person, household pet or livestock and lists submission criteria, but the shared wire carries no exposure evidence. MPHL must not invent an exposure-approval field or reject a BCAC order for lack of one; BCAC is the authority for why the order was submitted. MPHL assesses specimen adequacy, not exposure or quarantine.
- [Shared contract / simulator] If the referenced order version is `VOID` before export, no new `ACTIVE` result may be exported. A result already exported before the order was voided remains unless MPHL issues a `VOID` result. A `VOID` result may be issued for an existing result even if the order is retired; an `ACTIVE` correction or fresh result requires an active order.

**Specimen assessment and result constraints**
- [CDC / NCSLPH] The method is direct fluorescent antibody (DFA). A rabies diagnosis can be made from any affected brain tissue, but a negative rule-out requires a full cross-section of brainstem and cerebellum or hippocampus. Formalin-fixed tissue cannot be tested by DFA and is reported unsatisfactory. Decomposed, unidentifiable or missing required tissue is also unsatisfactory or inconclusive. NCSLPH requires either hippocampus or cerebellum plus a complete brainstem cross-section for a satisfactory test.
- [Virginia DCLS] DFA result values are `NEGATIVE`, `POSITIVE`, `UNSATISFACTORY`.
- [Simulator] Local `specimen_assessment` implements the positive-vs-rule-out distinction:
  - `ADEQUATE`: required tissues present and testable; `NEGATIVE`, `POSITIVE` or `UNSATISFACTORY` allowed.
  - `LIMITED`: testable but insufficient for a negative rule-out; `POSITIVE` or `UNSATISFACTORY` allowed, `NEGATIVE` refused. A negative DFA on a limited specimen is reported `UNSATISFACTORY`, not `NEGATIVE`.
  - `UNSUITABLE`: not testable; only `UNSATISFACTORY` allowed.
- [Simulator] `condition_code`, `specimen_assessment`, `accession_id`, `condition_note`, `correction_reason` and notification metadata are local. The wire has no method, accession, condition, reason, technician or notification field; do not add them.
- [NCSLPH] A negative DFA is strong evidence but does not completely exclude rabies. POSITIVE and UNSATISFACTORY results are telephoned; all results go to the submitter and county health department director; the submitter, not the laboratory, notifies the exposed person.

**Timestamps and time zone**
- [Shared contract] All wire timestamps are ISO 8601 UTC; calendar dates use `America/New_York` and expire at 23:59 local.
- [NCSLPH / CDC] Routine testing is Monday–Friday 07:30–16:00 local; weekend/holiday testing is restricted to emergencies with prior approval; results are typically available 24–72 hours after receipt.
- [Simulator] Enforce `received_at >= collected_at`, `completed_at >= received_at`, and every event timestamp `<= current_time`; do not add skew or future-event tolerance. `completed_at` is the result’s original final time and is preserved on correction. A wrong `completed_at` requires a `VOID` plus a fresh `test_result_id`. Do not impose a minimum bench duration beyond this chronology. The 24–72-hour target and routine hours are reference/SLA context, not wire fields; if Draft enforces laboratory hours, keep that local and do not invent a weekend-approval field absent from the contract.
- [Shared contract] Opening `current_time` is `2026-06-15T13:00:00Z`.

**Corrections, voids and replacements**
- [Shared contract / simulator] A result correction is a new `ACTIVE` version of the same `test_result_id`; it may change only `result`, preserves `completed_at`, `test_order_id`, `test_order_version` and `animal_id`, and becomes current by higher version. A void is a new `VOID` version that copies all current values and permanently retires the result ID. After a void, a fresh result uses a new `test_result_id` at version 1.
- [Simulator] A re-test or new DFA run is a fresh result ID with a new `completed_at`, not a correction. A data-entry or interpretation correction of the same run preserves `completed_at`. If the result is wrong because the animal, order or event time is wrong, void the result and issue a fresh result ID for the correct order/accession; never “correct” identity fields in place.
- [Simulator] Accession corrections: a note-only change may be updated with audit; changing `received_at` or assessment while a current `ACTIVE` result references the accession is blocked until that result is voided. A wrong order/animal/receipt event requires voiding the accession and creating a new one (or a new order for a new specimen). Voiding an accession discards unsent drafts but does not delete exported result history.
- [Shared contract] A local change never silently updates BCAC; a correction or void must go through `export_rabies_test_result`. There is no side channel. Unsent drafts may be discarded without creating a wire record or consuming a result version.
- [Shared contract] A caller assertion cannot contradict known predecessor events: the result cannot be completed before the specimen was received, and the accession cannot precede specimen collection.

**Reporting and exclusions**
- [NCSLPH] POSITIVE and UNSATISFACTORY results are telephoned automatically; all results are mailed to the submitter and the county health department director; the submitter is responsible for notifying the exposed person; a negative result does not completely exclude rabies.
- [Shared contract / simulator] The shared wire’s only recipient is BCAC; there is no county-health-department party or handoff. Keep any phone/mail notification as local audit metadata, not a new wire, and do not add a county-health-department field.
- [Shared contract] MPHL does not place or release quarantine, kennel or place animals, or authorize rescue transfer. A `POSITIVE` result does not itself change animal custody or quarantine; BCAC consumes the result. Exclude bite-incident investigation, owner search, clinical examination, vaccination, human rabies testing, LN34/PCR, serology, courier transport and billing.

**Opening state**
- Exactly one received test order exists: `RTO-2026-0005` v1, all values as in the table above, current and `ACTIVE`. No accession, result draft or result version exists. The specimen is physically delivered but unaccessioned.
- All other handoffs are unsent. `RTO-2026-0011` and `RTR-2026-0008` in the shared handoff examples are illustrative future IDs; they are not opening records and must be created through normal import/accession/result/export at the proper time.
- MPHL’s first lab-issued result may be `RTR-2026-0001`; do not reserve or pre-create the illustrative `RTR-2026-0008`. Accession IDs are local; the first may be `ACC-2026-0001`.

6. **Reference Data**
These are stable lookup values, not per-case records. They are needed by import validation, accession assessment, result drafting and readback.

**Parties, sites and test menu**

| Type | ID | Meaning / use |
|---|---|---|
| Party | `BCAC` | Buncombe County Animal Control; the only valid test-order submitter in this ecosystem |
| Party | `MPHL` | Mountain Public Health Laboratory; the signed-in laboratory |
| Site | `BCAC-HQ` | BCAC headquarters; reference only, not carried on the wire |
| Site | `MPHL-LAB` | MPHL laboratory site |
| Test | `RABIES_DFA` | Rabies DFA; specimen type `BRAIN`; required tissues: complete brainstem cross-section plus cerebellum or hippocampus; routine hours Mon–Fri 07:30–16:00 `America/New_York`; target 24–72 h after receipt; storage 2–8 °C, not frozen |

**Code sets**

| Set | Values | Use |
|---|---|---|
| `species` | `DOG`, `CAT`, `OTHER`, `BAT` | Carried on the order and stored verbatim; MPHL does not use species to adjudicate exposure |
| `specimen_type` | `BRAIN` | Only accepted specimen type for the DFA menu |
| `priority` | `ROUTINE`, `PRIORITY` | Operational priority carried on the order; not proof of weekend/emergency eligibility |
| `status` | `ACTIVE`, `VOID` | Record validity for orders, accessions and results; not animal custody or outcome |
| `result` | `NEGATIVE`, `POSITIVE`, `UNSATISFACTORY` | Result wire values; `UNSATISFACTORY` also covers an inconclusive limited-specimen negative |
| `condition_code` (local) | `ADEQUATE`, `FORMALIN_FIXED`, `DECOMPOSED`, `MISSING_REQUIRED_TISSUE`, `UNIDENTIFIABLE_TISSUE`, `OTHER` | Local accession assessment; never on the wire |
| `specimen_assessment` (local) | `ADEQUATE`, `LIMITED`, `UNSUITABLE` | Local result-eligibility classification derived from condition |
| `mode` / `draft_status` (local) | `NEW`/`CORRECTION`/`VOID`; `DRAFT`/`EXPORTED`/`DISCARDED` | Local draft workflow only |

**Reporting and acceptance reference**
- Formalin-fixed tissue: cannot be tested by DFA; report `UNSATISFACTORY`.
- Positive DFA: valid from any affected brain tissue.
- Negative DFA: requires a complete brainstem cross-section plus cerebellum or hippocampus; otherwise report `UNSATISFACTORY`.
- POSITIVE and UNSATISFACTORY: telephone notification by the laboratory.
- All results: mailed to the submitter and county health department director; the shared wire only goes to BCAC.
- Exposed-person notification: submitter responsibility, not MPHL.
- Negative result: does not completely exclude rabies.
- Weekend/holiday testing: emergency situations only, with prior approval; do not encode an approval field absent from the shared contract.

BCAC is the only valid submitter in the shared ecosystem. This is a scope rule, not a source classification; do not add a “rabies vector species” eligibility classifier that would require evidence absent from the wire.

7. **Response Examples**
No public API, OpenAPI document, SDK or vendor response shape exists for MPHL. The only verified wire shapes are the shared BlueRidgeAnimalAlliance handoff payloads; local accession, readback, pagination and error envelopes are unverified and left to Draft.

- **Opening inbound record:** `RTO-2026-0005` v1 is exactly the ten-field payload in the opening table above. Do not add `imported_at`, accession, condition or result fields to the wire. The shared fact that the specimen is delivered with the order does not create an accession at opening.
- **Outbound result:** the authoritative shape is the shared `export_rabies_test_result` payload:

| Field | Type | Nullability / values |
|---|---|---|
| `test_result_id` | string | required; lab-issued, e.g. `RTR-2026-0001` |
| `version` | integer | required; starts at 1; higher is current |
| `test_order_id` | string | required; must reference a received order |
| `test_order_version` | integer | required; the order version actually accessioned/tested |
| `animal_id` | string | required; copied from that order version |
| `result` | enum | required; `NEGATIVE`, `POSITIVE`, `UNSATISFACTORY` |
| `completed_at` | ISO 8601 UTC | required; original final result time |
| `status` | enum | required; `ACTIVE` or `VOID` |

All eight fields are required and non-null. A correction keeps the same `test_result_id`, increments `version`, keeps `status=ACTIVE`, preserves `completed_at` and identity fields, and may change only `result`. A void keeps the same `test_result_id`, increments `version`, copies all current values, and sets `status=VOID`; it is terminal. Do not add predecessor, accession, condition, method or notification keys.
- **Illustrative future result:** the shared `RTR-2026-0008` example is not an opening record. It may be produced only after `RTO-2026-0011` v1 is imported, accessioned, tested and exported through the normal workflow.