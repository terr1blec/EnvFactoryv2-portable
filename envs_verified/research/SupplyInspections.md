## 1. Direction

**SupplyInspections** — the receiving-inspection lab desk of the SupplyChainTrace ecosystem. It fills the gap between the quality alert (millimetre wording) and the restricted where-used registry (an exact item + revision + supplier-site composite): it is the only place where the physical lot MC-24-0618 is recorded as *failed on DIM-07 in micrometres*, and where the second contributing manufacturer (Apex Heat Treat, S-30418, certificate lot HT-26-0417) becomes observable at all.

## 2. Overview

Operator: a dimensional inspection technician in Kestrel Aerostructures' Wichita receiving-inspection lab (receiving site `WIC-01`). The desk holds lot inspection records: header identity (item, revision, lot, supplier site, receipt date, serials), per-characteristic readings recorded in **whole micrometres**, special-process certifications naming the processor site and certificate lot, serial-level accept/quarantine disposition, and the calibration status of the gages used. Two connected workflows run here: (a) *find and substantiate the failing lot* — locate the record for item + lot + supplier site, read DIM-07 per serial, confirm every received serial is below the lower limit, and confirm the gage used was in calibration on the reading date; (b) *expose the contributing special-process site* — read the process certifications for that lot to obtain `S-30418` / `HT-26-0417`, the fact the where-used and mailbox desks key on.

**Verification basis / limitation.** There is no verifiable public API specification for an aerospace receiving-inspection system. The closest real product data model is SAP S/4HANA Quality Management (inspection lot, inspection characteristic with upper/lower limits and a unit, single results, usage decision, serial numbers, measurement-equipment calibration), but SAP does not publish a stable public contract for those objects that can be treated as a wire specification; commercial QMS products (MasterControl, ETQ, Plex) likewise publish no accessible inspection-lot schema. **Source behaviour is therefore grounded in standards, not in a vendor endpoint**, and all record/list/error envelopes here are simulator-local adaptations: SAE AS9100D (§7.1.5.2 measurement traceability, §8.4.2 external providers, §8.7 nonconforming outputs), SAE AS9102 (first-article results recorded per characteristic with upper/lower limits and the tooling/gage used), ASME Y14.5-2018 (limits of size → LSL/USL), ASME B89.1.13 (micrometer resolution), ISO/IEC 17025:2017 (§6.4 equipment, §7.8 reporting), AIAG MSA 4th ed. (calibration intervals), ANSI/ASQ Z1.4 (sampling), and PRI Nadcap heat-treating accreditation for the processor certificate.

**Scope and exclusions.** In scope: four seeded lot inspection records, one characteristic-limits catalogue, per-serial readings, process certifications, serial disposition, four gage calibration records, and one correction (re-inspection) capability. Explicitly out of scope for this member: alert/ECN/case/notice/receipt identities, where-used structure, change dispositions, suspension status, unit conversion (the operator converts; 1 mm = 1000 µm), and any mirror of a peer's table.

## 3. Entities

**InspectionRecord** (`inspection_id` is the public identifier, e.g. `RI-2026-0781`). The lab's immutable evidence of one receipt of one lot. Fields: `inspection_id` (string), `item_number`, `revision`, `lot_code`, `supplier_site`, `received_site`, `received_on` (ISO date), `result_recorded_on` (ISO date), `quantity_declared`, `quantity_received` (ints), `serials_declared`, `serials_received` (dashed inclusive ranges as strings), `gage_ids` (array of strings), `overall_result` (`pass` | `fail` | `indeterminate`), `disposition` (`accept` | `quarantine` — lab-local, **not** the change desk's `quarantine-and-suspend`), `dispositioned_on` (ISO date), `status` (`open` | `dispositioned`), `reinspection_of` (nullable string). Relationships: one record → many characteristics, readings, certifications, serial dispositions. Ownership is the lab's alone; the composite (`item_number`, `revision`, `supplier_site`, `lot_code`, `serials_received`) is the stable join to the alert, change and where-used desks.

**Characteristic** (`dimension_code`). The drawing requirement recorded on the record: `dimension_code` (string, e.g. `DIM-07`), `description`, `unit` (fixed `micrometre` here), `nominal_um`, `lower_limit_um`, `upper_limit_um` (ints), `characteristic_class` (`critical` | `major` | `minor`), `reading_count` (int). DIM-07 is the pin shank diameter, nominal 12500 µm, LSL 12490, USL 12510, class critical. Conformance is judged on the recorded reading against these limits (ASME Y14.5-2018 limits of size; AS9102 measured-results convention).

**DimensionReading**. One row per (characteristic, serial): `serial` (int), `value_um` (int, whole micrometres), `conformance` (`within` | `below_lower_limit` | `above_upper_limit`), `gage_id` (string). Readings are append-only source evidence; they are never edited in place.

**ProcessCertification**. Special-process evidence attached to a record: `process_code` (`HT` heat-treat in the fixtures), `process_name`, `processor_site` (string, e.g. `S-30418`), `processor_name`, `certificate_lot` (string, e.g. `HT-26-0417`), `certificate_date` (ISO date), `certificate_status` (`current` | `expired`), `accreditation` (e.g. `Nadcap HT`). A record may legitimately have an empty list.

**SerialDisposition**. One row per received serial (`serial`, `status` = `accept` | `quarantine` | `superseded`, `reason_code` = `dimension_nonconformance` | `none` | `reinspected`, `reason_dimension` nullable string) plus a single range row for declared-but-never-shipped serials (`serial_from`, `serial_to`, `count`, `status` = `not_received`). This is what makes "1042-1057 quarantined, 1058-1079 never shipped" inspectable.

**GageCalibrationRecord**. `gage_id`, `description` (e.g. outside micrometer 0–25 mm), `resolution_um` (int), `calibration_interval_months` (int), `last_calibrated_on`, `next_due_on` (ISO dates), `calibration_certificate`, `calibration_provider`, plus derived `status_as_of` (`in_calibration` | `expired`) computed against a supplied date. Calibration status is per-date, not a static flag: gage `GAGE-MIC-0042` was in calibration when used in 2025 and is expired on the opening clock.

**Reference entities (read-only for this member, seeded as lookups):** supplier/processor site records (`site_code`, `site_name`, `city`, `state`, `site_role` = `supplier` | `processor`), the receiving site `WIC-01`, and the item/revision pair `2204-4412-03` Rev C (effective 2026-07-15 per shared facts — the lab records the revision on the traveler but knows nothing of effectivity or ECN content).

## 4. Tools

Seven focused capabilities. Names, argument spellings, defaults and envelopes are Draft's; the information requirements, effects and refusals below are not.

1. **Selective inspection search.** Inputs: `received_site` (required), `received_from` + `received_to` (required ISO dates, span ≤ 14 days, `received_to` not later than the current date), and **at least one** of `item_number`, `lot_code`, `supplier_site`. Returns header summaries only (id, item, revision, lot, supplier site, received_on, quantity_received, serials_received, overall_result, status) — never readings, certifications or serial rows. Effect: discovery of the record(s) and of near-match records. Refusals (generic): window longer than 14 days, inverted window, future window, no selector, blank/`*`/`?`/partial selector, unknown `received_site`.
2. **Record header.** Input `inspection_id` (exact). Returns header identity, declared/received serials, gage ids, characteristic list with limits, overall result, disposition, status. Refuses unknown id generically.
3. **Dimension readings.** Inputs `inspection_id` + `dimension_code` (both exact; dimension code must be on that record). Returns the characteristic definition and one row per received serial in µm with per-serial conformance, plus `min_value_um`, `max_value_um`, `readings_out_of_limits`, and the `gage_id` used. Refuses unknown dimension code without listing the valid codes' contents.
4. **Process certifications.** Input `inspection_id`. Returns the certification list for that record (may be empty). This is the operation that yields `S-30418` / `HT-26-0417`.
5. **Serial disposition.** Input `inspection_id`. Returns per-serial rows for received serials plus the `not_received` range row for declared-but-unshipped serials.
6. **Gage calibration.** Inputs `gage_id` (exact) and optional `as_of_date` (ISO date, default = the current clock date 2026-07-20). Returns the calibration record and `status_as_of`. Needed to prove the DIM-07 readings are valid evidence on 2026-07-14/15 and to reject the misleading expired gage.
7. **Correction by re-inspection** (the member's only write). Inputs: `prior_inspection_id` (exact, must exist and be `dispositioned`), `dimension_code` (must be on the prior record), `serials` (array of ints, each a received serial of the prior record, 1–20 entries), `readings_um` (array of ints, same length, 1–99999), `gage_id` (must exist and be `in_calibration` as of the report instant), `reason_code` (closed enum `transcription_error` | `wrong_gage` | `sample_not_representative` | `wrong_lot_code`), `reason_note` (5–500 chars). Effects: creates a **new** inspection record (`RI-2026-0861` onward, server-assigned) carrying `reinspection_of`, the same item/revision/lot/supplier-site/serials identity, the new readings, recomputed conformance and `result_recorded_on` stamped with the server clock (≥ 2026-07-20T14:00:00Z); marks those serials' prior dispositions as `superseded`. The prior record's values are untouched. Refusals: unknown prior id; serial not received on the prior record; length mismatch; non-integer or out-of-range readings; gage expired on the report date (the refusal may name the due date — that is calibration evidence, not a key leak); note too short.

**Handoff produced here.** The operator carries one portable payload to the where-used and mailbox desks, e.g.
`{"inspection_id":"RI-2026-0781","item_number":"2204-4412-03","revision":"C","lot_code":"MC-24-0618","supplier_site":"S-10392","received_site":"WIC-01","received_on":"2026-07-14","serials":"1042-1057","dimension_code":"DIM-07","unit":"micrometre","min_value_um":12479,"max_value_um":12485,"lower_limit_um":12490,"upper_limit_um":12510,"overall_result":"fail","process_sites":[{"site_code":"S-30418","role":"heat-treat","certificate_lot":"HT-26-0417"}],"not_shipped_serials":"1058-1079"}`
Consumers take `item_number`, `revision` and `supplier_site` as exact strings (the restricted composite) and each `process_sites[].site_code` verbatim as a mailbox key, always with a bounded date window. Inspections does not compute or assert the affected-site set — that is the restricted registry's determination.

**Description hygiene.** No tool description or argument example may contain `MC-24-0618`, `RI-2026-0781`, `1042-1057`, `HT-26-0417`, `S-30418`, `S-20771` or `S-11902`.

## 5. State & Rules

**Clock and time.** Fixed opening instant 2026-07-20T14:00:00Z (09:00 CDT). No seeded record has `received_on`, `result_recorded_on` or `dispositioned_on` later than 2026-07-20. Searches may not request windows extending past the current date; no clock-skew or early-processing tolerance exists. Calibration `next_due_on` dates are legitimate future attributes and are evaluated per date, never "expired because in the future".

**Conformance and unit rule (simulator policy, standards-grounded).** Each reading is compared with the stored µm limits: `< lower_limit_um` → `below_lower_limit`; `> upper_limit_um` → `above_upper_limit`. Record `overall_result` is `fail` if any reading of any characteristic is out of limits, else `pass`. All lab values are whole micrometres; the member performs **no mm↔µm conversion** and exposes no conversion tool (shared rule: only the operator converts). Fractional millimetre input to the write operation is a validation refusal, not a silent rescale.

**Gage validity.** A reading is valid evidence only if the gage's calibration interval covers the reading date (ISO/IEC 17025:2017 §6.4; AS9100D §7.1.5.2). If it did not, the characteristic would be reported `indeterminate` and re-inspection would be required. In the seeded state every reading was taken with an in-calibration gage, so no fixture result is invalidated; `GAGE-MIC-0042` expires 2026-06-30 but was used in September 2025, so it is a decoy that must not be attached to this lot.

**Stale lead and recovery.** The alert's free text names `2204-4412-01 Rev B`. Searching `item_number` = `2204-4412-01` over a wide-but-legal window (e.g. 2026-07-13 → 2026-07-17 will not reach it; a lot-code search `MC-24-0577` will) returns the 2025 record which is **conforming and dispositioned accept** — the lead dies without any hint of the real key. Recovery path is the lot code `MC-24-0618` (or item `2204-4412-03`), both from the alert, followed by supplier-site disambiguation.

**Near-match disambiguation.** `2204-4412-03` alone matches two records: `RI-2026-0781` (S-10392, lot `MC-24-0618`, 2026-07-14, fail) and `RI-2026-0802` (S-20771, lot `CP-25-0314`, 2026-07-08, pass). They are separated by supplier site, by lot prefix, and independently by receipt date (2026-07-08 is outside a 2026-07-13→2026-07-17 case window). Choosing the Calder record yields conforming readings — a false negative the operator must be able to catch by re-reading the header.

**Correction coverage.** Seeded readings are immutable. A recording error (wrong gage, transcription, non-representative sample, or readings filed against the wrong lot) is corrected only by the re-inspection operation: new record, `reinspection_of` link, serials' prior dispositions marked `superseded`, prior values preserved and independently readable. Backdating is impossible — the server stamps the report instant. Unsent/declared-but-not-received serials (1058-1079) stay `not_received` and can never be re-inspected (they were never received); a serial that appears in `serials_received` cannot be mistaken for one that does not, because the write refuses it.

**No enumeration.** A query must be single-record by exact `inspection_id`/`gage_id`, or a genuinely selective composite: `received_site` + ≤14-day window + `item_number`/`lot_code`/`supplier_site`. There is no list-all, no wildcard, no blank-value query, no bulk export, no "recent records", and no endpoint that returns characteristics or serial rows across records. Refusals share one generic message per class and never disclose whether a near key exists, how many records matched a rejected query, or a suggested alternative key. A well-formed query with no matches returns an **empty list**, not a hint-bearing error (this is how `S-20771` within the case window and `S-45011` are shown to be unaffected).

**Independent verification.** Readback that proves the failed state: `RI-2026-0781` header (fail, quarantine, 16 of 38 serials received) + DIM-07 readings (max 12485 µm < LSL 12490, 16/16 out of limits) + serial disposition (1042-1057 quarantined, 1058-1079 not received) + certifications (`S-30418` / `HT-26-0417`) + `GAGE-MIC-0117` in calibration on 2026-07-14 → 2027-02-11. Unaffected state checked at the same time: `S-20771` window query empty; `S-11902` query returns `RI-2026-0789` only (different item `1140-2201-01`, lot `MC-25-0311`, pass); `MC-24-0577` returns the 2025 pass; `S-45011` returns empty because plating is a routing step on `HSG-44`, not a receipt of this pin.

**Sourced vs simulator choice.** Sourced: limits-of-size semantics, per-characteristic measured results with the tooling used, traceability of measuring equipment, control of nonconforming output, Nadcap-accredited heat treat. Simulator choices (mark as such to Draft): the 14-day window cap, the single-selector search requirement, `overall_result`/`disposition` vocabularies, the re-inspection correction flow and its reason enum, `RI-2026-0861` ID allocation, conformance evaluation at record time, and 100 % inspection of received serials on a critical characteristic (internal lab practice, not a standard's mandated sample size).

**Caution on the supplied facts.** The lot was received 2026-07-14, one day before the shared Rev C effective date 2026-07-15, and the ECN was published 2026-07-17. The inspections record must therefore record only `revision: "C"` as the traveler's revision and must **not** assert effectivity, an ECN reference or a manufacture date; effectivity reasoning belongs to the change desk. No conflict with the shared contract — a constraint on what this member may claim.

## 6. Reference Data

Static site registry (used to validate codes and to make the exclusion table inspectable; seeded, not exhaustive of the company):

| site_code | site_name | city/state | site_role |
| --- | --- | --- | --- |
| S-10392 | Meridian Castings LLC | Wichita KS | supplier (casting + machining, lot prefix `MC-`, 1000-series serials) |
| S-30418 | Apex Heat Treat | Tulsa OK | processor (heat treat, Nadcap HT) |
| S-20771 | Calder Precision | Newton KS | supplier (second approved source, lot prefix `CP-`, serials 2001-2016) |
| S-11902 | Meridian Castings Ltd. | Springfield MO | supplier (namesake, separate legal entity) |
| S-45011 | Northline Plating | Wichita KS | processor (plating on HSG-44 routing; no record in this member) |
| WIC-01 | Kestrel Wichita receiving inspection | Wichita KS | receiving site (not a supplier) |

Inspection records (canonical fixture, all `received_site` = `WIC-01`, all `status` = `dispositioned`, all `reinspection_of` = null):

| field | RI-2026-0781 | RI-2026-0802 | RI-2025-0644 | RI-2026-0789 |
| --- | --- | --- | --- | --- |
| item_number | 2204-4412-03 | 2204-4412-03 | 2204-4412-01 | 1140-2201-01 |
| revision | C | C | B | B |
| lot_code | MC-24-0618 | CP-25-0314 | MC-24-0577 | MC-25-0311 |
| supplier_site | S-10392 | S-20771 | S-10392 | S-11902 |
| received_on | 2026-07-14 | 2026-07-08 | 2025-09-08 | 2026-07-15 |
| result_recorded_on | 2026-07-15 | 2026-07-09 | 2025-09-10 | 2026-07-16 |
| quantity_declared / received | 38 / 16 | 16 / 16 | 16 / 16 | 12 / 12 |
| serials_declared / received | 1042-1079 / 1042-1057 | 2001-2016 / 2001-2016 | 0602-0617 / 0602-0617 | 5001-5012 / 5001-5012 |
| gage_ids | [GAGE-MIC-0117] | [GAGE-MIC-0129] | [GAGE-MIC-0042] | [GAGE-CALV-0301] |
| overall_result / disposition | fail / quarantine | pass / accept | pass / accept | pass / accept |
| dispositioned_on | 2026-07-15 | 2026-07-09 | 2025-09-12 | 2026-07-16 |

Characteristic catalogue per record (unit micrometre; `nominal/LSL/USL` in µm):

| record | dimension_code | description | nominal | LSL | USL | class | readings |
| --- | --- | --- | --- | --- | --- | --- | --- |
| RI-2026-0781 | DIM-07 | pin shank diameter | 12500 | 12490 | 12510 | critical | 16 |
| RI-2026-0781 | DIM-02 | overall pin length | 44450 | 44320 | 44580 | major | 16 |
| RI-2026-0802 | DIM-07 | pin shank diameter | 12500 | 12490 | 12510 | critical | 16 |
| RI-2025-0644 | DIM-07 | pin shank diameter (legacy record) | 12500 | 12490 | 12510 | critical | 16 |
| RI-2026-0789 | DIM-04 | flange thickness | 3175 | 3125 | 3225 | major | 12 |

DIM-07 readings on `RI-2026-0781` (serial → µm): 1042:12485, 1043:12483, 1044:12481, 1045:12484, 1046:12480, 1047:12482, 1048:12479, 1049:12485, 1050:12482, 1051:12483, 1052:12481, 1053:12484, 1054:12480, 1055:12482, 1056:12479, 1057:12483 — all 16 `below_lower_limit`, min 12479, max 12485, mean 12482.06 (the alert's 12.482 mm). DIM-02 on the same serials (all `within`): 1042:44482, 1043:44471, 1044:44490, 1045:44496, 1046:44464, 1047:44488, 1048:44475, 1049:44493, 1050:44470, 1051:44486, 1052:44479, 1053:44495, 1054:44468, 1055:44484, 1056:44492, 1057:44477.

Decoy readings (all conforming): `RI-2026-0802` serials 2001-2016 → 12498, 12502, 12496, 12505, 12499, 12501, 12504, 12497, 12500, 12503, 12498, 12506, 12499, 12502, 12500, 12497. `RI-2025-0644` serials 0602-0617 → 12499, 12501, 12497, 12503, 12500, 12502, 12498, 12504, 12499, 12501, 12500, 12503, 12497, 12502, 12498, 12501. `RI-2026-0789` serials 5001-5012 → 3170, 3178, 3166, 3182, 3174, 3180, 3168, 3176, 3172, 3184, 3170, 3178.

Serial disposition, `RI-2026-0781`: serials 1042-1057 each `quarantine` / `dimension_nonconformance` / `DIM-07`; range row 1058-1079, count 22, `not_received`. Other records: each received serial `accept` / `none` / null.

Process certifications: `RI-2026-0781` → one row `HT` / heat treat / `S-30418` / Apex Heat Treat / `HT-26-0417` / 2026-07-10 / `current` / `Nadcap HT`. `RI-2026-0802` → `HT` / `S-20771` / Calder Precision (in-house) / `CP-HT-26-0218` / 2026-07-02 / `current`. `RI-2025-0644` → `HT` / `S-10392` / Meridian Castings LLC (in-house line) / `MC-HT-25-0112` / 2025-09-04 / `current` — this is the evidence for the shared alternate-path outcome. `RI-2026-0789` → empty list.

Gage calibration records:

| gage_id | description | resolution | interval | last calibrated | next due | cert | status @ 2026-07-20 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| GAGE-MIC-0117 | outside micrometer 0–25 mm | 1 µm | 12 mo | 2026-02-11 | 2027-02-11 | CAL-26-0033 | in_calibration |
| GAGE-MIC-0129 | outside micrometer 0–25 mm | 1 µm | 12 mo | 2026-05-04 | 2027-05-04 | CAL-26-0107 | in_calibration |
| GAGE-MIC-0042 | outside micrometer 0–25 mm | 1 µm | 12 mo | 2025-06-30 | 2026-06-30 | CAL-25-0118 | expired |
| GAGE-CALV-0301 | digital caliper 0–150 mm | 10 µm | 12 mo | 2026-04-22 | 2027-04-22 | CAL-26-0091 | in_calibration |

Provider for all four: an ISO/IEC 17025-accredited calibration laboratory (fixture name, e.g. "TraceLab Calibration"). No other lookup table is needed: lot prefixes, serial blocks and item/revision identity come from the records themselves, and this member deliberately holds no case/NCR/ECN/notice codes.

## 7. Response Examples

No verified vendor response shapes exist for this domain (see Overview limitation), so list envelopes, record JSON, pagination and error bodies are Draft's to define; no source example is asserted. Two contract points are fixed here rather than illustrated: (a) refusals for enumerated-query classes must be one generic body that reveals neither matching counts nor near keys, while a valid selective query with no matches returns an empty result set; (b) readings are integers in micrometres and limits are integers in micrometres, so no float or millimetre value may appear on that wire. The cross-member portable payload in section 4 is the only wire shape this report asserts, and it is a declared simulator handoff, not a source API response.