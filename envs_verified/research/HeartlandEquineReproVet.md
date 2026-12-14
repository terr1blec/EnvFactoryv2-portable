# HeartlandEquineReproVet — Research Report

## 1. Direction

**HeartlandEquineReproVet** is the signed-in veterinarian’s console for the 2026 Central Kentucky sport-horse breeding season. It fills the clinical-evidence gap between Bluegrass Broodmare Farm’s versioned breeding order, Meadowview Stallion Station’s versioned semen shipment, Pegasus Embryo Lab’s versioned embryo report, and the farm’s downstream 2027 registration application.

## 2. Overview

The operator is the veterinarian at **Heartland Equine Reproduction Veterinary Practice (VET-012)**. The member imports the farm’s breeding service orders and the station’s semen shipment notices, records local semen receipt, mare examinations and insemination, exports versioned breeding reports to the farm, exports versioned embryo flush requests to Pegasus Embryo Lab, and imports the lab’s versioned embryo reports. The second connected workflow folds the lab’s exact `embryo_report_id`/`embryo_report_version` into a corrected breeding report so the farm can cite it in the 2027 registration application.

No public API specification for these exact versioned equine-reproduction handoffs was found. Generic veterinary practice-management APIs, such as ezyVet, are partner-gated and describe practice records such as animals, consultations and invoices, not breeding-order/semen-shipment/embryo-report wires ([ezyVet integration page](https://www.ezyvet.com/become-a-partner)). The wire contract is therefore the supplied ecosystem contract; clinical timing is grounded in veterinary theriogenology sources, principally the Merck Veterinary Manual and University of Wisconsin–Madison extension guidance. The simulator’s versioned handoffs are adaptations, not vendor endpoints. Out of scope: stallion collection and semen processing, laboratory accession/recovery/grading, registry eligibility and certificate issuance, farm ownership/foaling records, and payments.

## 3. Entities

### 3.1 ReceivedBreedingOrder — peer-owned wire record

Purpose: the farm’s booking of a veterinary breeding service for one mare by one stallion. The vet imports it and may act only on the current, actionable version.

Fields, exactly as supplied:

- `breeding_order_id` — stable business ID.
- `version` — integer; `predecessor_version` — integer or null; null on first version.
- `season_id`; `farm_id`; `mare_id`; `stallion_id`.
- `breeding_method` — `AI_FRESH_COOLED`, `AI_FROZEN`, or `LIVE_COVER`.
- `planned_insemination_date` — America/New_York calendar date; a plan, not evidence that insemination occurred.
- `semen_order_id` — links the order to the station order referenced by a shipment; the breeding order does **not** carry a semen-order version.
- `status` — `REQUESTED`, `ACCEPTED`, `CANCELLED`, or `WITHDRAWN`.
- `priority` — `ROUTINE` or `URGENT`.
- `requested_vet_id` — expected `VET-012` for this practice.

The vet preserves every received version verbatim. `CANCELLED` and `WITHDRAWN` are terminal and not replaced. At opening the vet holds exactly the supplied **BRD-2026-0017 v1** payload, with `status=REQUESTED`; the vet has not recorded an exam. No other handoff is sent or processed at opening.

### 3.2 ReceivedSemenShipment — peer-owned wire record

Purpose: the station’s notice that doses were released, in a container, at a recorded temperature. It is **not** proof that the vet received the doses.

Fields, exactly as supplied:

- `semen_shipment_id`; `version`; `predecessor_version`.
- `semen_order_id`; `semen_order_version`.
- `stallion_id`; `mare_id`.
- `collection_date` — local calendar date.
- `doses_shipped` — integer; `dose_unit` — `"dose"`.
- `shipped_at` — ISO 8601 UTC timestamp.
- `shipping_method` — `COOLED_OVERNIGHT` or `FROZEN_OVERNIGHT`.
- `container_id`; `temperature_c` — one-decimal Celsius.
- `receiving_vet_id` — expected `VET-012`.
- `status` — `SHIPPED`, `DELIVERED`, `EXCEPTION`, or `CANCELLED`.

The vet does not edit the wire. A shipment correction is a new version of the same business ID; the highest version is current.

### 3.3 SemenReceipt — local record

Purpose: the vet’s own evidence that a specific shipment version physically arrived and how many doses can be used. This record is a simulator-local adaptation; the shared brief establishes the receipt requirement but not its field set.

Minimum consequential content:

- Local receipt ID; `semen_shipment_id`; `semen_shipment_version`.
- `received_at` — UTC timestamp.
- `doses_received` — integer.
- Container identity/condition and arrival temperature (one-decimal Celsius), where checked.
- Receiving staff/audit fields; a void/correction path.

A receipt must cite the exact shipment version whose values were physically verified. Receiving is what converts station-owned doses into locally usable doses. A shipment wire, including one with `status=DELIVERED`, is not a receipt.

### 3.4 MareExam — local clinical record

Purpose: the vet’s examination of the mare under a specific breeding-order version.

Consequential content:

- Local exam ID; `breeding_order_id`; `breeding_order_version`; `mare_id`.
- `exam_date` — America/New_York calendar date.
- `follicle_size_mm` — integer millimetres.
- Ovulation finding/date where observed; other clinical findings; recording audit.

Multiple exams may exist for one order. The pre-insemination exam supplies the `exam_date` and `follicle_size_mm` used in the breeding report. The shared wire has only one follicle-size field and no ovulation-date field; the local exam record is where ovulation evidence needed for flush timing is kept.

### 3.5 InseminationRecord — local clinical record

Purpose: the vet’s record of the actual insemination event.

Consequential content:

- Local insemination ID; `breeding_order_id`; `breeding_order_version`; `mare_id`; `stallion_id`.
- `breeding_method` actually used.
- `semen_shipment_id`; `semen_shipment_version`; local `semen_receipt_id` where AI is used.
- `insemination_datetime` — ISO 8601 UTC.
- `doses_used` — integer; `dose_unit` — `"dose"`.
- Void/correction audit.

This is the source evidence for the exported breeding report. The shared breeding report carries one insemination datetime, so it represents one insemination event per report.

### 3.6 BreedingReport — outbound wire record

Purpose: the vet’s authoritative report to the farm of the exam, insemination, breeding result, pregnancy status, and any embryo report citation.

Fields, exactly as supplied:

- `breeding_report_id`; `version`; `predecessor_version`.
- `breeding_order_id`; `breeding_order_version`.
- `farm_id`; `mare_id`.
- `exam_date` — local calendar date; `follicle_size_mm` — integer mm.
- `insemination_datetime` — UTC timestamp.
- `semen_shipment_id`; `semen_shipment_version`.
- `doses_used` — integer; `dose_unit` — `"dose"`.
- `breeding_result` — `INSEMINATED`, `OVULATED`, or `NOT_BREED`.
- `pregnancy_status` — `PENDING`, `PREGNANT`, `NOT_PREGNANT`, or `UNKNOWN`.
- `embryo_report_id`; `embryo_report_version` — nullable until the lab report is received.
- `next_exam_date` — local calendar date.
- `status` — `FINAL`, `CORRECTED`, or `VOID`.

Exported versions are immutable. An unsent draft is a separate local record and is not visible to the farm. The first exported version is `FINAL`; measured-value corrections use the same business ID with `status=CORRECTED`; wrong event time or mare/order identity requires the old report to be retired as `VOID` and a new report ID to be issued. This follows the shared correction policy.

### 3.7 EmbryoFlushRequest — outbound wire record

Purpose: the vet’s request to Pegasus Embryo Lab to recover an embryo, and whether a recipient is assigned.

Fields, exactly as supplied:

- `flush_request_id`; `version`; `predecessor_version`.
- `breeding_order_id`; `breeding_order_version`.
- `farm_id`; `mare_id`; `stallion_id`.
- `flush_date` — local calendar date.
- `requested_service` — `EMBRYO_RECOVERY_AND_TRANSFER` or `EMBRYO_RECOVERY_ONLY`.
- `recipient_required` — boolean.
- `recipient_mare_id` — nullable; null means no recipient assigned.
- `status` — `REQUESTED`, `ACCEPTED`, `CANCELLED`, or `WITHDRAWN`.

Exported versions are immutable. First export is `REQUESTED`. `CANCELLED` and `WITHDRAWN` are terminal and not replaced; a later flush is a new `flush_request_id`. An unsent draft is local and editable.

### 3.8 ReceivedEmbryoReport — peer-owned wire record

Purpose: the lab’s report of embryo recovery, grade, stage and transfer/cryopreservation outcome. The vet receives it and may cite it in the breeding report; the vet does not alter it.

Fields, exactly as supplied:

- `embryo_report_id`; `version`; `predecessor_version`.
- `flush_request_id`; `flush_request_version`.
- `mare_id`.
- `collection_date` — local calendar date.
- `embryos_recovered` — integer.
- `embryo_grade` — `GRADE_1`, `GRADE_2`, `GRADE_3`, or `UNGRADABLE`.
- `embryo_stage` — `BLASTOCYST` or `MORULA`.
- `transfer_status` — `TRANSFERRED`, `CRYOPRESERVED`, or `DISCARDED`.
- `recipient_mare_id` — nullable.
- `pregnancy_check_date` — nullable local date; null means not scheduled.
- `status` — `FINAL`, `CORRECTED`, or `VOID`.

The vet preserves all versions; the highest version is current. A `VOID` report is preserved but not citable. A correction is a new version of the same business ID.

### 3.9 ReferenceEntry and Season — local reference records

The vet keeps its own local copies of shared reference rows and the single 2026 season row. These are not automatically created by another member’s writes. The season row fixes `BRD-2026-KY`, `2026-02-15` through `2026-06-30`, and `America/New_York`. Reference rows supply display names and matching attributes for farms, mares, stallions, the practice and the lab. Registry data is not needed for this member’s workflows.

## 4. Tools

No vendor endpoint catalogue exists for these domain wires, so the following are workflow capabilities. Draft selects final tool names, signatures, defaults and response envelopes. The fixed handoff tools are the supplied `import_breeding_service_order`, `import_semen_shipment`, `export_breeding_report`, `export_embryo_flush_request`, and `import_embryo_report`.

### 4.1 Receive and read peer wires

- Import a breeding order with the exact supplied payload; preserve every version; show current and superseded versions; do not edit the wire.
- Import a semen shipment with the exact supplied payload; preserve every version; show current and superseded versions; do not edit the wire.
- Import an embryo report with the exact supplied payload; preserve every version; show current and superseded versions; do not edit the wire.
- Exact duplicate import of the same business ID and version with the same values must return a native error and write nothing. A higher version is a new immutable record and becomes current. Lower versions remain readable but do not become current.

### 4.2 Record local receipt

Record, correct or void a local semen receipt against an exact shipment ID and version. Capture physical arrival time, doses received, container and arrival temperature/condition. Refuse receipt of a shipment whose `receiving_vet_id` is not `VET-012`, whose current version is `CANCELLED`, or whose identity does not match the shipment record. A voided receipt cannot authorize a new insemination or remain the sole basis for an exported report.

### 4.3 Record exams and insemination

Record, correct or void a mare exam against a current actionable breeding order. Capture local exam date, integer follicle size in mm, and ovulation evidence where observed. Refuse future exam dates and dates outside the 2026 season.

Record, correct or void an insemination against a current actionable order and, for AI, a current local receipt of a matching shipment. Capture exact order version, exact shipment version, UTC insemination time and integer doses used. Refuse a future event time, a date outside the season, an un-receipted shipment, a non-matching mare/stallion/semen order, a method/semen-type mismatch, or use of more doses than were received and not already used.

### 4.4 Draft and export the breeding report

Create, edit or discard an unsent breeding report draft. Export the first version as `FINAL`; export measured-value corrections as the same business ID with `status=CORRECTED`; export a wrong-time or wrong-mare/order report as `VOID` and issue a new report ID for the corrected event. Refuse a report that lacks an actual exam/insemination basis, cites an un-receipted or non-matching shipment, cites a voided or superseded embryo report, or claims a pregnancy outcome not supported by the vet’s own exam. Preserve all exported versions for readback.

### 4.5 Draft and export the flush request

Create, edit or discard an unsent flush-request draft. Export the first version as `REQUESTED`; export `CANCELLED` or `WITHDRAWN` only as terminal states. Refuse a request without a current breeding order and breeding/ovulation evidence, a flush date outside the season, or inconsistent recipient fields. Do not fabricate an `ACCEPTED` version from the lab’s embryo report; no lab acceptance wire is declared. A later flush uses a new `flush_request_id`.

### 4.6 Readback and reference

Provide readback by business ID, version, mare, breeding order, flush request and `include_superseded`. Retain every wire value and every local audit/receipt/correction. Local database IDs may differ but must not replace the shared business IDs. No tool may read or mutate another member’s database.

## 5. State & Rules

### 5.1 Versioning and currentness

Each wire keeps a stable business ID. `version` is an integer; `predecessor_version` is null on the first version and the immediately prior version on later versions. The highest version is current. Corrections and replacements increment the version and set `predecessor_version` to the prior version. [Shared contract]

- Exact duplicate import: native error, no write.
- Higher version: accepted, immutable, current.
- Lower/older version: preserved as history, not current.
- A cancelled or withdrawn order is terminal and is not replaced.
- A `VOID` report is terminal for that report ID; a replacement uses a new report ID.
- A report version authorizes only the exact upstream business ID and version it cites. The vet may not treat a report as authorizing a different breeding-order, shipment, flush-request or embryo-report version.

### 5.2 Actionable breeding orders and matching shipments

A breeding order is actionable for clinical work only when it is current, addressed to `VET-012`, resolves to the `BRD-2026-KY` season, and has `status=REQUESTED` or `ACCEPTED`. `CANCELLED` and `WITHDRAWN` are terminal and non-actionable. `priority` is a scheduling flag, not clinical authorization.

For AI, the vet must have:

- the current actionable breeding order;
- the current semen shipment, addressed to `VET-012`;
- a current local receipt of that exact shipment version;
- matching `semen_order_id`, `mare_id` and `stallion_id`;
- enough received, unused doses.

The vet is **not** sent the farm’s semen order, so it cannot and should not validate the shipment’s `semen_order_version` against a semen order it never received. It matches on `semen_order_id` and the mare/stallion identities that are present on both wires.

For `AI_FRESH_COOLED`, the shipment’s `semen_type` must be `FRESH_COOLED` and its `shipping_method` `COOLED_OVERNIGHT`; for `AI_FROZEN`, `FROZEN` and `FROZEN_OVERNIGHT`. A mismatch is refused or held for producer correction, not silently normalized.

`LIVE_COVER` has no semen shipment. The shared rule requiring a matching shipment cannot be applied literally to live cover; this is an unresolved edge in the supplied enum set. The opening workflow is `AI_FRESH_COOLED`. Draft should not fabricate a shipment for live cover or weaken the AI matching rule.

### 5.3 Clinical timing

Merck states that equine embryo collection is usually performed on **day 7 or 8 after ovulation**, with day 0 being ovulation, and that good technique generally yields about a 75% recovery rate; embryos are graded for stage (morula, early or expanded blastocyst) and quality (1 best to 5 dead) ([Merck Veterinary Manual, Embryo Transfer in Horses](https://www.merckvetmanual.com/management-and-nutrition/embryo-transfer-in-farm-animals/embryo-transfer-in-horses)). Recipient mares should have ovulated from 1 day before to 3 days after the donor. Pregnancy examination schedules commonly check days 14–18 for pregnancy and twins, with a heartbeat present at 24–25 days ([Merck Veterinary Manual, Pregnancy Determination in Horses](https://www.merckvetmanual.com/management-and-nutrition/management-of-reproduction-horses/pregnancy-determination-in-horses)).

For cooled semen, UW–Madison extension guidance states insemination should occur 0–24 hours before ovulation; a >35 mm follicle may be followed by HCG and insemination 24 hours later, while >42 mm is used as an estimate of impending ovulation. Semen should be checked microscopically for motility and contamination before breeding ([UW–Madison, Breeding the Mare with Cooled Semen](https://ansci.wisc.edu/jjp1/equine/cooled/breeding.html)).

These are clinical standards, not wire fields. The vet should schedule the flush from the **actual ovulation date** recorded in its exam records, not from `planned_insemination_date`. A flush date outside the 7–8-day post-ovulation window should require explicit clinical review/exception rather than silently passing.

**Source/brief conflict:** the supplied future example `FLS-2026-0009` has `flush_date=2026-03-18`, while the supplied breeding-report example has `insemination_datetime=2026-03-04T15:10:00Z`. That is 14 days, not the 7–8 days after ovulation described by Merck. Because future wire examples are illustrative, this is not a contract conflict; Draft should treat the example as a wire-shape placeholder or use a feasible fresh case, and must not encode a 14-day flush interval as a rule.

### 5.4 Breeding report lifecycle

A breeding report draft becomes `FINAL` on first export. It must cite the exact order version and exact shipment version actually used, and must reflect an actual exam/insemination event.

- `pregnancy_status` begins as `PENDING` or `UNKNOWN`; `PREGNANT`/`NOT_PREGNANT` requires the vet’s own pregnancy examination. Do not infer it from a follicle exam or from the lab’s embryo report.
- `embryo_report_id` and `embryo_report_version` remain null until the lab report is received. Once received and usable, the vet issues a `CORRECTED` version citing the exact current lab report ID/version. The farm’s registration application depends on this citation.
- The shared report carries one `insemination_datetime`; do not pack multiple insemination events into one report. A second insemination requires a new order/report path.
- `next_exam_date` is a local calendar date; it does not itself establish a diagnosis.

A measured-value correction (follicle size, doses used, pregnancy status, embryo citation, next exam date) uses the same report ID, increments `version`, sets `predecessor_version` to the prior version, and sets `status=CORRECTED`; the original event time and subject remain. A wrong event time or wrong mare/order identity requires a `VOID` version of the old report ID and a new report ID for the corrected event. The replacement follows the shared first-version rule; do not invent a cross-ID predecessor field in the wire. This is the shared correction policy, not a vendor API behavior.

### 5.5 Flush request lifecycle

A flush request draft becomes `REQUESTED` on first export. It must cite the current breeding-order version that authorized the breeding, the same farm/mare/stallion, a local `flush_date` inside the season, a valid `requested_service`, and consistent recipient fields.

- `recipient_required=false` means no recipient is assigned before recovery; `recipient_mare_id` should be null.
- `recipient_required=true` means a recipient is assigned; `recipient_mare_id` should be non-null.
- `EMBRYO_RECOVERY_AND_TRANSFER` clinically implies a recipient; `EMBRYO_RECOVERY_ONLY` may have no recipient. The shared brief does not explicitly bind `requested_service` to `recipient_required`, so this consistency check is a simulator choice for Draft, not a claimed lab rule.
- `CANCELLED` and `WITHDRAWN` are terminal and are not replaced. A later flush uses a new `flush_request_id`.
- `ACCEPTED` is in the shared enum, but no lab acceptance wire is declared. Do not fabricate an `ACCEPTED` transition from an embryo report. If Draft needs a local acknowledgment state, keep it outside the wire or omit `ACCEPTED`.
- Do not cancel a request after an embryo report has been imported; use the lab’s correction/void path and a corrected breeding report instead. Otherwise the world would hold a lab report against a terminal request.

### 5.6 Embryo report use

The vet may cite an embryo report in a breeding report only when:

- the report’s `flush_request_id`/`flush_request_version` matches a flush request version the vet actually exported;
- its `mare_id` matches that request;
- its current status is `FINAL` or `CORRECTED`, not `VOID`;
- it is the current version for that `embryo_report_id`.

A lab correction is a new version of the same report ID and becomes current. A lab `VOID` remains readable but is not citable. If a cited report is later corrected or voided, the vet must issue a breeding-report correction or void so the farm can correct its registration application.

`embryo_grade` and `embryo_stage` are laboratory findings. Merck’s clinical scale distinguishes morula, early and expanded blastocyst and uses a 1–5 quality scale; the supplied four-value grade and two-value stage are **simulator simplifications**, not the full clinical scale. Do not add grades or stages beyond the supplied enums.

`recipient_mare_id` and `pregnancy_check_date` are nullable. The shared contract does not explicitly define the subject of `pregnancy_check_date`; because it sits beside `recipient_mare_id`, Draft should treat it as the embryo-transfer/recipient check rather than the donor’s `pregnancy_status`. Do not conflate the two.

**Unknown:** the shared contract does not define how to populate `embryo_grade`, `embryo_stage` and `transfer_status` when `embryos_recovered=0`. Draft should not invent a grade for a zero-recovery report; a local convention or explicit clarification is needed.

### 5.7 Temporal and format rules

- Opening instant: `2026-03-02T13:00:00Z`.
- Calendar dates (`planned_insemination_date`, `collection_date`, `flush_date`, `exam_date`, `next_exam_date`, `pregnancy_check_date`, `birth_date` downstream) use `America/New_York`.
- Wire timestamps (`shipped_at`, `insemination_datetime`) use ISO 8601 UTC.
- Season: `2026-02-15` through `2026-06-30`, `BRD-2026-KY`.
- No event may be recorded before its actual time. The opening order plans `2026-03-04`; at the opening instant the vet may import and review it but must not record the exam or insemination early. No clock-skew or future-event tolerance.
- The 2027 foaling/registration cycle is later; the vet may correct an in-season report later if the correction preserves the original event date and subject.

### 5.8 Correction coverage

- Wrong measured value in an exported breeding report: same report ID, `version+1`, `status=CORRECTED`, predecessor set.
- Wrong event time or wrong mare/order identity: old report ID gets a `VOID` version; a new report ID is issued for the corrected event.
- Wrong local receipt, exam or insemination: correct or void the local record. If an exported report relied on it, correct or void the report as well.
- Unsent draft: edit or discard locally; no wire record is created or changed.
- Received peer wire: never edit it. Ask the producer for a correction version; preserve the original and the correction.
- A known-wrong original must not be forced to dispatch. It is retired or replaced through the declared correction path.
- A terminal cancelled/withdrawn order is not replaced. A later business need uses a new business ID.

### 5.9 Unresolved details for Draft

- No public API specification exists for these handoffs; local list/pagination/error envelopes are simulator-local.
- Nullability of `insemination_datetime`, `semen_shipment_id`/version and `doses_used` for `OVULATED` or `NOT_BREED` is not stated. Do not force a shipment/dose citation when no insemination occurred; preserve fixed keys with a consistent nullable representation.
- `LIVE_COVER` versus the matching-shipment rule is unresolved; do not fabricate a shipment.
- Zero-embryo report shape is unresolved.
- `pregnancy_check_date` subject is not explicit; do not conflate donor and recipient pregnancy.
- No lab acceptance wire exists for flush-request `ACCEPTED`.
- No shared recipient-mare reference row exists; do not invent recipient eligibility or a classification to make a handoff work.

## 6. Reference Data

### 6.1 Shared reference rows relevant to this member

| Type | ID / values | Use |
|---|---|---|
| Season | `BRD-2026-KY`; `2026-02-15`–`2026-06-30`; `America/New_York` | Validates order, exam, insemination and flush dates. |
| Practice | `VET-012`; Heartland Equine Reproduction Veterinary Practice | Addressee check for `requested_vet_id` and `receiving_vet_id`. |
| Farm | `FRM-001`; Bluegrass Broodmare Farm | Order/report counterparty. |
| Mare | `MARE-2026-0147`; Rosewood Bell | Subject of the opening order, exams, reports and flush request. |
| Stallion | `STL-2026-0021`; Cedar’s Comet | Sire identity on order, shipment, flush request and reports. |
| Lab | `LAB-003`; Pegasus Embryo Lab | Embryo flush request recipient and embryo report source. |
| Registry | `REG-ASH`; American Sport Horse Registry | Downstream farm reference only; this member has no registry workflow. |

The shared brief states these are reference IDs, not automatic rows in every receiving system; the vet keeps its own local copies. Seed examples do not constitute a closed eligibility catalog. New mare/stallion/farm IDs on a legal wire must be preserved as wire values; Draft may add local reference rows, but must not reject a wire solely because a display name is absent.

### 6.2 Closed vocabularies used by this member

| Vocabulary | Values |
|---|---|
| `semen_type` | `FRESH_COOLED`, `FROZEN` |
| `shipping_method` | `COOLED_OVERNIGHT`, `FROZEN_OVERNIGHT` |
| `breeding_method` | `AI_FRESH_COOLED`, `AI_FROZEN`, `LIVE_COVER` |
| `priority` | `ROUTINE`, `URGENT` |
| `breeding_result` | `INSEMINATED`, `OVULATED`, `NOT_BREED` |
| `pregnancy_status` | `PENDING`, `PREGNANT`, `NOT_PREGNANT`, `UNKNOWN` |
| `requested_service` | `EMBRYO_RECOVERY_AND_TRANSFER`, `EMBRYO_RECOVERY_ONLY` |
| `embryo_grade` | `GRADE_1`, `GRADE_2`, `GRADE_3`, `UNGRADABLE` |
| `embryo_stage` | `BLASTOCYST`, `MORULA` |
| `transfer_status` | `TRANSFERRED`, `CRYOPRESERVED`, `DISCARDED` |
| Order/flush status | `REQUESTED`, `ACCEPTED`, `CANCELLED`, `WITHDRAWN` |
| Shipment status | `SHIPPED`, `DELIVERED`, `EXCEPTION`, `CANCELLED` |
| Report status | `FINAL`, `CORRECTED`, `VOID` |

These are supplied fixed vocabularies; do not add synonyms. The vet does not infer registry eligibility, stallion approval or recipient suitability from these codes.

## 7. Response Examples

No verified source API response shapes were found for these versioned equine-reproduction handoffs. The supplied shared wire examples are the only fixed JSON contract and should be used as-is rather than copied or replaced:

- Opening record: the exact supplied **BRD-2026-0017 v1** payload; it is the only handoff the vet holds at opening.
- Future-shape examples: the supplied **SEM-2026-0034**, **SHP-2026-0088**, **BRR-2026-0011**, **FLS-2026-0009**, **EMB-2026-0005**, **REG-2027-0007** and **CERT-2027-0003** examples illustrate the wire keys and value types. They are not opening events and do not establish that those events have occurred.
- The supplied **BRR** example is the outbound breeding-report shape; **FLS** is the outbound flush-request shape; **EMB** is the inbound embryo-report shape. Do not emit them before their real events.
- Local record, list, pagination and error JSON is simulator-local and left to Draft. The only required refusal semantics from the shared contract are: exact duplicate import returns a native error with no write; a successful no-op receipt is not refusal; and an exported wire version is immutable.