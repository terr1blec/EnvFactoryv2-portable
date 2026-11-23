1. **Direction** — **DeltaSterilizationFacility**, the autoclave treatment facility manager’s console for **TREATMENT-DEL-311** in the 2026 Cypress Bend regulated-medical-waste program. It fills the treatment-and-certification gap between Pelican’s custody manifest and Bayou Environmental Quality’s compliance review.

2. **Overview** — One signed-in facility manager imports Pelican Biohazard Transport’s versioned transport manifests, records signed receipt only against the exact manifest version received, records a treatment batch, exports a versioned treatment certificate to Cypress Bend Medical Center, and exports a versioned treatment batch report to Bayou Environmental Quality. Every received manifest version and every treatment correction remains readable. **No vendor product or public API is identified**; the business basis is the Louisiana Sanitary Code, **LAC 51:XXVII** (promulgated 2002; §301 amended 2009), and the wire format is the supplied Cypress Bend handoff contract. Scope excludes hospital pickup requests, transporter custody, hospital exception reports, and state compliance determinations.

3. **Entities**

All wire timestamps are ISO 8601 UTC; weights are decimal pounds to one decimal place; counts are integers. Calendar dates in the program are evaluated in **America/Chicago**, but Delta’s wire records contain timestamps rather than calendar dates.

**3.1 Received transport manifest — Pelican-owned, Delta read-only copy**

Purpose: verbatim copy of Pelican’s versioned custody manifest; evidence that waste was picked up and the basis for Delta’s receipt and treatment records. Delta never edits these values.

Identity and versioning:
- `manifest_id`: string, `TM-YYYY-NNNN`.
- `version`: integer, starts at 1.
- `predecessor_version`: integer or null; null only on version 1; otherwise the immediately prior version of the same `manifest_id`.
- Current version is the highest version for that `manifest_id`.

Fields:
- `pickup_request_id`, `pickup_request_version`: upstream hospital request identity. Delta does not import the pickup request itself; these values are the only upstream evidence in Delta’s world.
- `transporter_permit_id`: e.g. `TRANSPORTER-PEL-208`.
- `vehicle_id`, `driver_id`: strings.
- `pickup_at`: ISO 8601 UTC custody-transfer time.
- `site_code`: `SITE-CBM-NT` or `SITE-CBM-ER`.
- `waste_stream`: exactly `SHARPS`, `RED_BAG`, or `PHARMACEUTICAL`.
- `container_count`: integer.
- `gross_weight_lb`, `tare_weight_lb`, `net_weight_lb`: decimal pounds, one decimal place. Preserve each separately; do not recompute or overwrite a wire value. A mismatch is evidence for the hospital’s `WEIGHT_DISCREPANCY` exception, not authority to alter the manifest.
- `seal_numbers`: array of strings; empty when none.
- `status`: exactly `PICKED_UP` or `VOID`.
- `recorded_at`: ISO 8601 UTC Pelican recording time.

Relationships: upstream of Delta’s receipt, treatment batch, certificate and batch report. A `VOID` manifest cannot be received or treated. Louisiana Part XXVII requires labeling/tracking and written transporter arrangements; it does not prescribe this exact manifest form, so the TM wire is a **scenario adaptation** ([LAC 51:XXVII.303.G.2](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-303); [LAC 51:XXVII.701.C](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-701)).

Opening record held by Delta: **TM-2026-0031 v1**, sent/unprocessed, not yet received: predecessor null, `PR-2026-0041` v1, `TRANSPORTER-PEL-208`, `VEH-12`, `DRV-047`, `pickup_at` `2026-07-17T13:20:00Z`, `SITE-CBM-ER`, `RED_BAG`, 9 containers, gross 214.6, tare 82.2, net 132.4, seals `["SL-88214","SL-88215"]`, `PICKED_UP`, `recorded_at` `2026-07-17T13:25:00Z`. It is present as a received wire but has **no Delta receipt, batch, certificate or report** at opening.

**3.2 Manifest receipt — Delta-owned local event**

Purpose: the facility’s signed acceptance of the physical shipment; it freezes the exact manifest version Delta received and starts treatment eligibility.

Minimum fields:
- `manifest_id`, `manifest_version`: exact version received.
- `receipt_at`: ISO 8601 UTC; must be at or after the manifest’s `pickup_at`.
- Optional local receipt checks, such as received container count, seal presence or condition note. These are local evidence and do not modify the manifest wire.

Constraints:
- One receipt per manifest version; the supplied contract has no partial-receipt wire.
- No receipt against a `VOID` manifest.
- No receipt unless that exact manifest version has been imported and is current.
- After receipt, later manifest versions for that `manifest_id` are not accepted; the manifest is frozen. This is the contract’s “after Delta records receipt, the manifest is not changed” rule.

**3.3 Treatment batch — Delta-owned; exported as `treatment_batch_report`**

Purpose: the facility’s treatment event and the versioned report to the state. The batch report wire is a snapshot of this record.

Identity and versioning:
- `treatment_batch_id`: string, `TB-YYYY-NNNN`.
- `version`: integer, starts at 1.
- `predecessor_version`: integer or null; null only on version 1.
- `replaces_treatment_batch_id`: null unless this is a new batch ID replacing a retired batch.

Fields:
- `facility_permit_id`: `TREATMENT-DEL-311`.
- `manifest_id`, `manifest_version`: the exact received manifest version treated.
- `waste_stream`: `SHARPS`, `RED_BAG`, or `PHARMACEUTICAL`.
- `container_count`: integer.
- `net_weight_lb`: decimal pounds, one decimal place.
- `treatment_method`: exactly `AUTOCLAVE` or `INCINERATION`.
- `treatment_started_at`, `treatment_completed_at`: ISO 8601 UTC.
- `treatment_result`: exactly `PASS` or `FAIL`.
- `deviation_code`: null (no deviation) or `TEMP_EXCURSION`, `CYCLE_ABORT`, `CONTAINER_DAMAGE`.
- `status`: exactly `FINAL` or `RETIRED`.
- `submitted_at`: ISO 8601 UTC export time on the batch-report version; absent before export.

The batch report wire omits `facility_id` and `state_generator_id`; do not add them. The state identifies the facility by `facility_permit_id` and the upstream event by the manifest reference.

**3.4 Treatment certificate — Delta-owned; exported to the hospital**

Purpose: versioned hospital-facing evidence that the named manifest/version and treatment batch were treated.

Identity and versioning:
- `certificate_id`: string, `TC-YYYY-NNNN`.
- `version`: integer, starts at 1.
- `predecessor_version`: integer or null; null only on version 1.
- `replaces_certificate_id`: null unless this is a new certificate ID replacing a retired certificate.

Fields:
- `manifest_id`, `manifest_version`.
- `treatment_batch_id`.
- `treatment_method`: `AUTOCLAVE` or `INCINERATION`.
- `receipt_at`: the facility receipt time evidenced by the certificate.
- `treated_at`: the treatment completion time evidenced by the certificate. Treat this as the named batch’s `treatment_completed_at`; the contract does not support a second, unrelated treatment event.
- `container_count`: integer.
- `net_weight_lb`: decimal pounds, one decimal place.
- `treatment_result`: `PASS` or `FAIL`.
- `deviation_code`: null or the three deviation codes.
- `status`: exactly `FINAL` or `RETIRED`.
- `issued_at`: ISO 8601 UTC.

The certificate wire also omits `facility_id` and `state_generator_id`; do not add them. Louisiana requires treated-but-recognizable waste to carry a supplemental label specifying the treatment method and the responsible person ([LAC 51:XXVII.303.G.3](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-303)); the certificate is not a state-prescribed form and does not itself carry the operator’s name. The actual label/operator evidence remains a local operational record.

4. **Tools**

No verified vendor API, OpenAPI document or SDK exists for this scenario. The capabilities below are the necessary workflow surface; Draft chooses local names, signatures, pagination and envelopes.

| Capability | Preconditions / inputs | Effects and refusals |
|---|---|---|
| `import_transport_manifest` | Exact supplied wire payload; `manifest_id`, `version`, `predecessor_version`, all manifest fields. | Stores every version verbatim; highest version becomes current. Reject malformed enums, version 1 with non-null predecessor, skipped predecessor, lower/equal version overwrite, same-version/different-payload conflict. An exact duplicate import returns a native error and writes nothing; it is not a successful no-op. |
| Manifest readback (`list` / `get`) | `manifest_id` or filters; optionally `version`. | Returns every received version and identifies current; shows whether receipt exists. Readback must retain all wire values. |
| `record_manifest_receipt` | Current exact manifest version; `receipt_at`; optional local receipt checks. | Creates the receipt and freezes the version. Refuse if manifest absent, `VOID`, already received, `receipt_at` before `pickup_at`, or event time after `current_time`. After receipt, refuse later manifest versions for that ID. |
| `record_treatment_batch` | New `treatment_batch_id`; received manifest/version; waste stream; container count; net weight; method; start/end; result; deviation. | Creates batch version 1 `FINAL`. Require a receipt for the exact manifest version; `treatment_started_at >= receipt_at`; `treatment_completed_at >= treatment_started_at`; no future event times. For a manifest split across multiple loads, each batch may name the same manifest/version with its own treated quantities, but this is a local modeling choice, not a source rule. |
| `correct_treatment_batch` | Existing batch ID; next version; predecessor = current; corrected measurement/result/deviation. | Creates a new batch version; preserves `treatment_started_at` and `treatment_completed_at`. If the wrong manifest, waste stream or treatment event was recorded, do not use this tool: retire the batch and create a new `treatment_batch_id` with `replaces_treatment_batch_id`. |
| `export_treatment_batch_report` | `FINAL` batch; next report version; `submitted_at`. | Emits the fixed state payload. Refuse a `RETIRED` batch, an unreceived manifest, a version gap, or a duplicate export of the same version. A correction is a new version, not an in-place edit. |
| `export_treatment_certificate` | Received manifest; `FINAL` batch; certificate ID/version; `issued_at`. | Emits the fixed hospital payload. Refuse if no receipt, batch not `FINAL`, batch belongs to another manifest/version, `issued_at < treatment_completed_at`, or version/predecessor/replaces rules fail. A measurement/result correction is a new version of the same certificate; a wrong manifest/waste stream/treatment event is a new certificate ID after retirement. |
| Retirement (`retire_treatment_certificate`, `retire_treatment_batch`) | Current `FINAL` record; reason; next version. | Creates a new version with `status = RETIRED` and predecessor = current, so the recipient sees the retirement. Then a replacement uses a new business ID and names the retired ID in `replaces_certificate_id` or `replaces_treatment_batch_id`. Refuse retiring an already retired record. |
| Readback (`list_treatment_batches`, `list_treatment_certificates`, `list_treatment_batch_reports`) | Business ID, current/all versions. | Returns local records and export history; preserves every wire version and all fixed values. |

5. **State & Rules**

**5.1 Facility authority and treatment standards**

- Delta is a permitted storage/treatment facility. A treatment facility must hold a state health officer permit and an operation plan covering receiving, unloading, storing and processing waste, decontamination, protective equipment and exposure management ([LAC 51:XXVII.1501](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-1501)). `TREATMENT-DEL-311` is the facility’s shared permit/reference identity.
- Autoclave treatment is defined as at least **120°C (248°F)**, at least **15 psi**, for at least **30 minutes**; longer times are required depending on waste amount, water and container type; alternate temperature/pressure/time patterns are allowed only if compatible with the equipment and demonstrably sufficient to kill disease-causing microorganisms ([LAC 51:XXVII.1101.A.2](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-1101)).
- The fixed batch/certificate wires carry `treatment_started_at`, `treatment_completed_at`, `treatment_method` and `treatment_result`, but no temperature, pressure or cycle-parameter fields. A local batch log should capture those parameters; do not add them to the wire. A duration over 30 minutes alone does not prove the required temperature/pressure profile.
- Louisiana treats sharps separately: sharps must be incinerated, encapsulated, or otherwise treated so they are unrecognizable as medical sharps and, if compacted, do not release recognizable needles/syringes ([LAC 51:XXVII.1101.A.8](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-1101)). The shared `AUTOCLAVE` + `SHARPS` combination therefore requires local evidence of the facility’s rendering/encapsulation step; the wire alone does not attest to it. This is a regulatory caveat for Draft, not a change to the fixed wire.
- The scenario identifies Delta as an autoclave facility. `INCINERATION` is a shared enum, but no incinerator capability is supplied for `TREATMENT-DEL-311`; Draft should not imply one exists without a facility reference.
- A transporter may deliver only to a facility permitted to receive such waste ([LAC 51:XXVII.701.E](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-701)). Delta should accept only a manifest naming a permitted transporter, but no external permit-verification API or transporter eligibility roster is supplied; the wire’s `transporter_permit_id` is the evidence available in this world. Do not invent a lookup.

**5.2 Version/currentness and import integrity**

- Highest version is current per business ID; `predecessor_version` must name the immediately prior version. Reject version gaps, version 1 with a predecessor, and same-version overwrites.
- Preserve every received manifest version verbatim. A correction is a newly exported version, never an in-place edit.
- Exact duplicate import returns a native error and performs no write. Same version with different values is a conflict, not a correction.
- A local change never silently updates a peer. Delta’s corrections to its own batch/certificate records must be exported through the declared handoff; Delta must not assume the hospital or state automatically sees a local status change.

**5.3 Receipt gate**

- Delta must have imported the exact `manifest_id`/`version` before recording receipt.
- The manifest must be current, `PICKED_UP`, and not previously received.
- `receipt_at` must be at or after `pickup_at` and no later than `current_time`.
- A `VOID` manifest cannot be received or treated.
- After Delta records receipt, that manifest version is frozen. A later manifest version is not a legitimate change; reject or flag it and do not replace the received baseline. This is the contract’s “before Delta receives it” / “after Delta records receipt” boundary.
- The contract authorizes Pelican pre-receipt corrections to **weight, seals, vehicle, driver or `pickup_at`**. It does not state that `site_code`, `waste_stream`, `container_count` or the upstream `pickup_request_id`/`pickup_request_version` may be changed by a manifest version. If such a change arrives, treat it as a contract exception and do not silently apply it; a wrong upstream request is a new/void manifest issue for Pelican, not a Delta edit.

**5.4 Treatment batch gate**

- A batch must name an exact received manifest version.
- `treatment_started_at >= receipt_at`; `treatment_completed_at >= treatment_started_at`; neither may be after `current_time`.
- `treatment_result` and `deviation_code` are independent: a non-null deviation does not automatically mean `FAIL`, and the illustrative certificate uses `CONTAINER_DAMAGE` with `PASS`. Do not infer one from the other.
- A `PASS` result should be supported by the local autoclave/incineration operating record; a `FAIL` record documents a failed batch and is not evidence that waste was rendered non-infectious. The contract still permits a `FINAL` certificate/report with `FAIL`; downstream exception/compliance processes handle the consequence.
- Batch report export requires a `FINAL` batch and a received manifest. The contract does not require the certificate to be issued before the batch report; do not impose an ordering not stated.

**5.5 Certificate gate**

- A certificate must name a received manifest and a `FINAL` batch for that same manifest/version.
- `issued_at >= treatment_completed_at`.
- The certificate’s `receipt_at` and `treated_at` must correspond to the receipt and batch it names; do not invent a different event.
- `replaces_certificate_id` is null unless the certificate replaces a retired certificate.
- A certificate with `status = FINAL` remains readable after a newer version or after retirement; readback distinguishes current from historical.

**5.6 Corrections, retirements and replacements**

- **Certificate measurement/result correction:** same `certificate_id`, version increments, `predecessor_version` names the current version, `replaces_certificate_id` stays null. Preserve the original `receipt_at` and `treated_at`.
- **Wrong certificate subject/event:** if the wrong manifest, waste stream or treatment event was certified, retire the old certificate (new version with `status = RETIRED`), then issue a new `certificate_id` version 1 with `replaces_certificate_id` naming the retired certificate. Do not overwrite the old certificate.
- **Batch measurement/result correction:** same `treatment_batch_id`, version increments, predecessor names current, `replaces_treatment_batch_id` stays null. Preserve `treatment_started_at` and `treatment_completed_at`.
- **Wrong batch identity:** retire the old batch (new version with `status = RETIRED`), then create a new `treatment_batch_id` version 1 with `replaces_treatment_batch_id` naming the retired batch. A retired batch cannot support a new certificate or a new batch-report version as if it were still final.
- **Wrong event time:** do not backdate or overwrite. Repair the wrong event by retiring/replacing the affected contribution and preserving the audit trail. A corrected measurement keeps the original event time; a wrong event time is a different correction case.
- If a batch is retired, any certificate naming it should be retired/replaced rather than left as a `FINAL` certificate pointing at a `RETIRED` batch. If a batch correction changes a value also carried by the certificate, issue a certificate version if the hospital-facing evidence must reflect it; do not mutate the certificate in place.
- Known-wrong unsent drafts are corrected locally and never exported. A wrong value that has already been exported is corrected only by a new version or retirement/replacement.

**5.7 Time, season and scope**

- Opening `current_time` is **2026-07-20T14:00:00Z**. Delta holds TM-2026-0031 v1 as sent/unprocessed; it has no receipt, treatment batch, certificate or batch report. It does not hold hospital pickup request PR-2026-0041 or draft PR-2026-0042 as local records; only TM-0031’s upstream reference is visible.
- The program season is June 1–August 31, 2026. Delta’s wire has no season field; do not add one. Use timestamps and flag out-of-season work for the operator rather than inventing an automatic rejection rule.
- No event may be recorded after `current_time`; do not invent clock skew or a future-event tolerance.
- Delta does not import or own hospital exception reports, state compliance determinations or hospital pickup requests. Do not add tools for them. A hospital `ER-...` exception and Delta’s batch `deviation_code` are separate records; `CONTAINER_DAMAGE` on a batch is not the same record as the hospital’s exception report.
- Delta does not receive the state’s `CD-...` determination; the state sends it to the hospital under the supplied contract. Delta’s batch report is evidence for the state, not a determination.

6. **Reference Data**

Static shared values used by Delta:

| Code / value | Meaning | Use |
|---|---|---|
| `TREATMENT-DEL-311` | Delta Sterilization Facility state treatment facility permit/reference ID | `facility_permit_id` on batch report; facility identity |
| `SHARPS`, `RED_BAG`, `PHARMACEUTICAL` | Waste-stream codes | Manifest, batch, certificate |
| `AUTOCLAVE`, `INCINERATION` | Treatment-method codes | Batch, certificate |
| `TEMP_EXCURSION`, `CYCLE_ABORT`, `CONTAINER_DAMAGE` | Deviation codes; null means no deviation | Batch, certificate |
| `PICKED_UP`, `VOID` | Manifest statuses | Manifest |
| `FINAL`, `RETIRED` | Batch and certificate statuses | Batch, certificate |
| `SITE-CBM-NT`, `SITE-CBM-ER` | Hospital site codes | Manifest only |
| `TRANSPORTER-PEL-208` | Pelican transporter permit ID | Manifest only |
| `FAC-CBM-01`, `LAG-0147` | Hospital facility ID and state generator ID | Not present in Delta’s certificate/batch wires; do not add them |
| `RMW-2026-CB` | Program identifier | Local context only; not a wire field |

Peer-owned records are not reference rows. `PR-2026-0041`, `TM-2026-0031`, `ER-2026-0007`, `TB-2026-0018`, `TC-2026-0021` and `CD-2026-0004` are operational records or illustrative future records; they do not constitute a closed eligibility catalog. Delta’s only legitimate inbound peer record is a transport manifest through `import_transport_manifest`. No separate approved-transporter list, autoclave-unit list or generator-eligibility list is supplied; do not invent one. Currency is USD as program context, but Delta’s wires contain no monetary amounts.

7. **Response Examples**

No verified source API response shapes exist. There is no OpenAPI/Swagger specification, SDK model or vendor response envelope to reproduce. The supplied fixed handoff payloads are the contract:

- Inbound: `import_transport_manifest` receives the exact payload shape of **TM-2026-0031 v1** (opening, sent/unprocessed) and later **TM-2026-0032 v1** (illustrative only). Do not add, remove or rename keys.
- Outbound to hospital: `export_treatment_certificate` emits the exact payload shape of **TC-2026-0021 v1** (illustrative only).
- Outbound to state: `export_treatment_batch_report` emits the exact payload shape of **TB-2026-0018 v1** (illustrative only).

The opening manifest is an already-received wire but **not** a receipt event; the illustrative future certificates and batch reports do not create opening records. Delta’s local list/readback, pagination and error JSON are simulator-local; Draft chooses those envelopes. Preserve the fixed wire keys, nullability, enums, units and version/replacement semantics exactly as supplied.

**Primary sources:** [LAC 51:XXVII.301](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-301); [§303](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-303); [§305](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-305); [§701](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-701); [§1101](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-1101); [§1501](https://www.law.cornell.edu/regulations/louisiana/La-Admin-Code-tit-51-SS-XXVII-1501).