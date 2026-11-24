# SaukValleyRiverFest — Environment Research Report

## 1. Direction

The festival operations manager’s console for the 2026 Sauk Valley RiverFest: it owns the midway site permit, imports Illinois’ current ride-status decisions, and gates each ride’s opening on current state operating authority plus the festival’s own site authorization. It fills the venue-side authorization gap between a local site permit and the Illinois operating permit, without inspecting, repairing, or operating rides.

## 2. Overview

The signed-in operator is the festival operations manager for **FEST-SV-2026** at the Sauk Valley RiverFest grounds in Sterling, Whiteside County, Illinois. The two connected workflows are: (1) maintain and version the festival’s site permit to **Starline Rides (OP-STAR-014)** for **MIDWAY-NORTH**, including correction and withdrawal; and (2) receive **IllinoisRideSafety** ride-status snapshots and gate local ride opening only when the current site permit covers the ride, the festival’s operating window is open, and the current state status for that exact ride is `PASS` and unexpired.

**Source basis and limitation.** The governing requirements are the Illinois Amusement Ride and Attraction Safety Act, 430 ILCS 85, and 56 Ill. Adm. Code Part 6000, verified against the current compilation amended at 49 Ill. Reg. 6097 (effective April 25, 2025). The Illinois Department of Labor confirms that amusement rides open to the public must be inspected before initial operation and annually, that a permit decal is affixed after approval, and that permits run January 1–December 31 and are nontransferable ([IDOL FAQ Q9–Q10, Q19–Q20, Q30](https://labor.illinois.gov/faqs/carnival-licensing-faq.html); [56 Ill. Adm. Code § 6000.40](https://www.law.cornell.edu/regulations/illinois/Ill-Admin-Code-tit-56-SS-6000.40)). There is **no public API specification or vendor endpoint** for a festival midway site permit or a RiverFest operations console. The site-permit and ride-status payloads are fixed ecosystem contracts and simulator adaptations, not vendor APIs. No attempt is made here to substitute a vendor response envelope.

**Scope and exclusions.** This system does **not** issue Illinois operating permits, inspect rides, assemble or maintain rides, record daily ride inspections, order repair parts, receive part shipments, operate rides, issue fire/building/electrical permits, or manage admission, injuries, or money. The site permit authorizes festival site access and electrical service only; it is never operating authority. A state `PASS`, a repair, or a parts shipment is also not by itself festival site authority.

**Source/brief timing note.** The ecosystem opens on 2026-07-06 with no inspection request, while Illinois normally expects a permit application at least 30 days before first operation ([§ 6000.40(c)](https://www.law.cornell.edu/regulations/illinois/Ill-Admin-Code-tit-56-SS-6000.40)). The Director may waive that timing and the Department may charge an expedited inspection fee; that state intake and waiver are outside this environment. The shared facts, not this report, control when the peer inspection wire arrives.

## 3. Entities

### 3.1 Event, operator, and midway references

Static references used by every workflow:

- `event_id`: `FEST-SV-2026` — 2026 Sauk Valley RiverFest.
- Venue: Sauk Valley RiverFest grounds along the Rock River, Sterling, Whiteside County, Illinois, United States.
- `timezone`: `America/Chicago` for event dates, setup/operating windows, deadlines, and local display.
- Event days: July 14–19, 2026. Midway setup days: July 8–13, 2026.
- `operator_id`: `OP-STAR-014` — Starline Rides.
- `midway_area`: `MIDWAY-NORTH` — North Midway at the festival grounds.

These are reference values, not eligibility granted by a future wire.

### 3.2 Ride reference

The festival owns the local ride-location reference for the midway. The shared ride identity is fixed:

| ride_id | ride_name | manufacturer | serial_number | midway_area |
|---|---|---|---|---|
| RIDE-101 | Star Flyer | Starline Amusements | SF-22-0142 | MIDWAY-NORTH |
| RIDE-102 | Kiddie Carousel | not supplied | KC-19-0088 | MIDWAY-NORTH |
| RIDE-103 | Drop Tower | not supplied | DT-21-0311 | MIDWAY-NORTH |

`Starline Amusements` and serial `SF-22-0142` are established by the inspection-request example for RIDE-101; manufacturer values for RIDE-102 and RIDE-103 are not supplied and must not be invented. Individual ride-location labels within MIDWAY-NORTH are simulator-local reference data: they may be carried for operations, but they are **not** fields in the site-permit or ride-status wires.

### 3.3 SitePermit — festival-owned, versioned outbound record

**Purpose.** The festival’s authorization to Starline Rides for festival site access and electrical service at MIDWAY-NORTH. It is **not** an Illinois operating permit, does not certify ride condition, and does not authorize any ride to operate.

**Identity and versioning.** `site_permit_id` is the business ID; `version` is a positive integer. The same `site_permit_id` with a higher `version` is current. There is no `supersedes` field. Prior versions remain audit. `status` is `ISSUED` or `WITHDRAWN`.

**Fields, exactly the fixed handoff keys:**

- `site_permit_id` — string, e.g. `SVP-2026-0014`.
- `version` — integer ≥ 1.
- `event_id` — must be `FEST-SV-2026`.
- `operator_id` — must be `OP-STAR-014`.
- `midway_area` — must be `MIDWAY-NORTH`.
- `ride_ids` — non-empty array of unique ride IDs from the event ride reference. It lists every ride covered by that site permit. The opening version covers all three.
- `setup_start`, `setup_end`, `operating_start`, `operating_end` — timezone-aware ISO 8601 instants (`format: date-time` in the public schema). The opening values are 2026-07-08T13:00:00Z, 2026-07-14T04:00:00Z, 2026-07-14T15:00:00Z, and 2026-07-20T04:00:00Z respectively. These are 08:00 CDT July 8, 23:00 CDT July 13, 10:00 CDT July 14, and 23:00 CDT July 19.
- `electrical_service` — non-empty descriptive string, e.g. `480V 3-phase 200A`. It is not parsed into voltage/amperage fields and is not an electrical inspection.
- `status` — `ISSUED` or `WITHDRAWN`.
- `issued_at` — timezone-aware instant. It is the version’s issuance instant. For a withdrawal version, the contract has no separate `withdrawn_at`; treating `issued_at` as the instant the withdrawal version is issued is a simulator convention to preserve the fixed key set.

**Opening record.** The only opening operational record in this environment is the supplied `SVP-2026-0014` version 1 payload. It is current, `ISSUED`, unwithdrawn, already exported to Starline Rides, and has the exact values above. It has not yet reached its `setup_start` at the opening instant. Do not seed any other site permit, draft, ride status, inspection request, inspection result, part order, or shipment.

**Validation and lifecycle constraints.**

- `setup_start < setup_end` and `operating_start < operating_end`; the supplied record places the setup window before the operating window. Whether a correction may overlap setup and operating windows is not stated; Draft should at least reject reversed or empty windows and should not silently rewrite the supplied separation.
- A successor `ISSUED` version may correct editable values and must use the same `site_permit_id` and a higher version.
- A `WITHDRAWN` version copies the current values and changes only `status`; it is terminal for that `site_permit_id`. It cannot be followed by a later `ISSUED` version of the same ID. If authorization must be restored after a mistaken withdrawal, the replacement path is a new `site_permit_id`, not revival of the withdrawn ID; that is a simulator recovery choice, not a state-law rule.
- The site permit is festival-owned. Starline’s copy is peer-owned; the festival does not read or edit Starline’s database.

### 3.4 SitePermitDraft — unsent local record

An editable, unsent draft for a new site permit ID or for the next version of a current `ISSUED` site permit. It has the same business fields as SitePermit but no exported wire status and no effect on Starline or on the opening gate. A draft may be discarded. It must never be exported if it contains known-wrong data. No draft exists at opening.

### 3.5 RideOperatingStatus — received peer snapshot

**Purpose.** IllinoisRideSafety’s summary decision for one ride at one operating-permit version. It is peer-owned evidence; the festival stores it verbatim and never edits or issues it.

**Fixed fields:** `ride_status_id`, `event_id`, `operator_id`, `ride_id`, `ride_name`, `permit_id`, `permit_version`, `status`, `permit_expires_at`, `as_of`.

- `event_id` must be `FEST-SV-2026`; `operator_id` must be `OP-STAR-014`.
- `ride_id` must be one of the event rides; the received `ride_name` must not contradict the event ride identity.
- `permit_id` is the state operating-permit identity and is stable across versions; `permit_version` is a positive integer.
- `status` is `PASS`, `FAIL`, or `VOID`.
- `permit_expires_at` is a timezone-aware instant **only** when `status` is `PASS`; it is `null` for `FAIL` and `VOID`.
- `as_of` is the state decision instant. It is evidence time, not a replacement for version ordering.

The supplied ride-status example has no `defects`, `notes`, `request_id`, or `request_version`; those belong to the inspection-result wire held by Starline/IllinoisRideSafety. The festival must not reconstruct them or add them to this payload. The state’s `PASS` authorizes the named ride at the named permit version until `permit_expires_at`; it is not proof of continued mechanical condition, and it does not satisfy the festival’s site-permit or operating-window requirements.

**Currentness.** For a given `ride_id` within FEST-SV-2026/OP-STAR-014, the current received snapshot is the one with the highest `permit_version` for the stable `permit_id`. A later-arriving lower version is retained as audit but is not current. A `VOID` snapshot is terminal as a decision record and is never un-voided; a later physical inspection may produce a higher `permit_version`, which can become current while the prior `VOID` remains audit.

### 3.6 RideOpening — local operational record

**Purpose.** The festival’s record that it opened a named ride after the gate passed. It is local, not a shared wire, and it does not change the state permit or site permit. It records the evidence used: `site_permit_id` and `site_permit_version`, `ride_status_id`, `permit_id`, and `permit_version`; plus `ride_id`, `opened_at`, and local opening status.

**Constraints.** It may be created only when the gate passes at `opened_at`; `opened_at` must not precede the cited site permit’s `issued_at` or the cited status’s `as_of`. There should be at most one open record per ride at a time. A later current `FAIL`, `VOID`, expired `PASS`, site-permit withdrawal, or closed operating window makes the ride’s current operating authority false; the operator must record a closure. A mistaken opening record can be voided while preserving the original for audit; that is different from closing a ride that was actually opened.

## 4. Tools

No verified vendor endpoints exist. The two fixed ecosystem handoffs are:

- **Producer:** `export_midway_site_permit` → StarlineRides, flat payload `[]`, exact site-permit keys above.
- **Recipient:** `import_ride_operating_status` ← IllinoisRideSafety, flat payload `[]`, exact ride-status keys above.

The remaining capabilities are local workflow operations; names, signatures, defaults, and response envelopes are Draft’s choices.

### 4.1 Site-permit maintenance and issuance

**Save/edit a site-permit draft.** Create or update an unsent draft for a new site permit or a successor version. Fixed event/operator/midway identity comes from the reference data; the operator supplies `ride_ids`, setup/operating windows, and `electrical_service`. Refuse unknown or duplicate ride IDs, empty ride lists, reversed windows, non-instant timestamps, unknown event/operator/midway, or an attempt to draft a successor to a `WITHDRAWN` ID. Editing an issued version is not allowed; the correction path is a new draft/version. No wire is produced.

**Discard a site-permit draft.** Remove only an unsent draft. An exported version cannot be discarded. This is the correction path for known-wrong unsent identity, reference, or time values.

**Export the site permit — `export_midway_site_permit`.** Emit the exact fixed payload without extra routing, delivery, or audit keys.

- For issuance: validate the draft, assign the next higher `version`, set `status` `ISSUED`, set `issued_at` to the issuance instant, append the version, and make it current. The first version covers all three rides and the supplied windows.
- For withdrawal: operate on the current `ISSUED` version, copy its values unchanged, assign the next higher `version`, set `status` `WITHDRAWN`, set `issued_at` to the withdrawal-version instant, and make it current. No later version of that `site_permit_id` may be issued.

Refuse if there is no current permit, if the current permit is already `WITHDRAWN`, if the supplied draft does not match fixed event/operator/midway identities, if a ride is outside the event reference, or if the version is not greater than every prior version. The export does not open any ride and does not change any ride status. There is no acknowledgment wire; the festival’s own current version is the authoritative producer record.

### 4.2 Import ride operating status — `import_ride_operating_status`

Receive and store the exact ride-status payload verbatim. Validate event, operator, ride identity, `permit_id`, positive `permit_version`, status enum, and the `permit_expires_at` nullability rule. Preserve every received value and every version.

- Exact duplicate import — the same received record and values — returns a native error and performs no write. It is not a successful no-op.
- Same `permit_id` and `permit_version` with different values or a different `ride_status_id` is a conflicting version and must be refused; the original remains unchanged.
- A higher `permit_version` becomes current; a lower version is preserved for audit but is not current.
- A status snapshot for one ride never authorizes a sister ride.

The import may change the festival’s gate result and readback, but it must not create a ride reference, site permit, inspection request, inspection result, part order, or shipment.

### 4.3 Gate and opening

**Read the gate at an instant.** A read-only operation takes an `at` date-time and returns, per covered ride: the current site-permit ID/version/status, whether the ride is covered, whether `at` is in the setup window or operating window, the current ride-status ID/version/status/expiry, and whether opening is authorized, with a semantic reason when not. It must not write. It is the discovery/preflight step before opening and the verification step after imports or site-permit changes.

**Record a ride opening.** Input `ride_id` and `opened_at`. The operation must recompute the gate at `opened_at`, not trust caller assertions. It records the local opening only if all of the following hold:

1. The current site permit is `ISSUED` and its `ride_ids` includes the ride.
2. `operating_start <= opened_at < operating_end`.
3. A current received ride status exists for the exact ride.
4. That current status is `PASS` with non-null `permit_expires_at` and `opened_at < permit_expires_at`.
5. The evidence pre-existed the opening: `opened_at >= status.as_of` and `opened_at >= site_permit.issued_at`.
6. No open local record already exists for the ride.

The local record cites the exact site-permit version and ride-status evidence used. The operation does not change either source record or emit a shared wire. Refuse with a clear reason when the site permit is withdrawn, the ride is not covered, the operating window is closed, no status exists, the current status is `FAIL` or `VOID`, the `PASS` is expired, the status is stale relative to the opening instant, or an opening is already open.

**Record a ride closure.** Input the open `ride_id` or opening ID, a `closed_at` instant, and a local closure reason. The instant must not precede the opening. This is the operational response to a later `FAIL`/`VOID`, expiry, site-permit withdrawal, closed operating window, or operator decision. It does not alter the state or site permit.

**Void a local ride-opening record.** Input the opening ID and a local reason. Preserve the original record and mark it void. This is for a mistaken identity/reference/time or a record created in error, not for a ride that actually operated; for an actual operation use closure. A replacement opening may be recorded only if the gate passes anew.

### 4.4 Readback and discovery

- **List/reference readback** for event, operator, midway, and rides, including the fixed IDs and the site/permit status vocabularies.
- **List site permits** by `site_permit_id`, `version`, `status`, or current flag, returning every wire value and prior version; unsent drafts may be included only with a clearly local draft marker.
- **List ride operating statuses** by `ride_id`, `permit_id`, `permit_version`, status, or current flag, returning every received value and the current marker.
- **List ride openings** by opening ID, ride, or local status, returning the cited site-permit/ride-status evidence and closure/void history.

All public readback must retain the received wire values. Timezone-equivalent offset spelling is acceptable on readback as long as the instant is preserved. Exact duplicate imports must still error; readback is not a substitute for an import acknowledgment.

## 5. State & Rules

### 5.1 Site permit is not operating authority

A current `ISSUED` site permit is necessary for the festival’s own site access/electrical scope, but it is **never sufficient** to open a ride. The opening gate also requires the current Illinois ride-status decision for the exact `ride_id`. A site permit that covers all three rides does not authorize any of them to operate. A state `PASS` does not cure a withdrawn or non-covering site permit. Electrical service, assembly, repair, a part order, or a parts shipment is not operating authorization; this environment does not hold those records.

### 5.2 Site-permit lifecycle and corrections

- The opening `SVP-2026-0014` v1 is current and `ISSUED`; its setup window has not begun at 2026-07-06T14:00:00Z.
- A correction to an issued site permit is a new version with the same `site_permit_id`, a higher version, and `status` `ISSUED`; the prior version remains audit. No `supersedes` field is added.
- A withdrawal is a new version with the same ID, a higher version, copied values, and `status` `WITHDRAWN`; it is terminal for that ID. A mistaken withdrawal is replaced by a new `site_permit_id`, not a later version of the withdrawn ID.
- An unsent draft may be edited or discarded; it has no effect on Starline or the gate. Known-wrong unsent data is never exported.
- A stale site-permit version cannot be used as current. The gate reads the highest version. A lower version arriving or being read later is audit only.
- A site-permit change does not silently update Starline. The new version travels through `export_midway_site_permit`; Starline’s own import is outside this system.

### 5.3 Ride-status currentness and correction

- Illinois’ operating permit is issued to the ride owner, is nontransferable, and is valid for one calendar year, January 1–December 31 ([§ 6000.40(b)](https://www.law.cornell.edu/regulations/illinois/Ill-Admin-Code-tit-56-SS-6000.40); [IDOL FAQ Q9–Q10](https://labor.illinois.gov/faqs/carnival-licensing-faq.html)). The shared `permit_expires_at` is the state’s exact expiry and may extend beyond the festival’s operating window; the festival still stops at its own `operating_end`.
- Illinois requires inspection before initial operation and at least annually, and requires reinspection after a major alteration or repair after a major breakdown ([§ 6000.40(e)](https://www.law.cornell.edu/regulations/illinois/Ill-Admin-Code-tit-56-SS-6000.40); [IDOL FAQ Q19–Q20](https://labor.illinois.gov/faqs/carnival-licensing-faq.html)). Therefore a repair or part shipment does not become authority; a later state inspection decision must produce the higher `permit_version` that the festival receives.
- The current ride status is the highest received `permit_version` for the ride’s stable `permit_id`, not the latest import time. A later-arriving lower version is preserved, not current.
- `PASS` must have non-null `permit_expires_at`; `FAIL` and `VOID` must have null. A `PASS` that is current but expired at the proposed opening instant fails the gate.
- A current `FAIL` or `VOID` blocks opening even if an older `PASS` exists. A later higher-version `PASS` from a new physical inspection may restore eligibility; the old decision remains audit.
- The festival never edits a received ride-status record. Correction is the state’s higher-version or `VOID` record, imported through the same handoff. Same-version conflicting values are refused rather than silently overwritten.
- The festival does not receive `request_id`, `request_version`, or defect details in the ride-status snapshot, and must not invent them. Its gate is tied to the state’s current `permit_id`/`permit_version` summary for the ride.

### 5.4 Opening gate, evidence time, and local effect

At proposed instant `at`, a ride may open only when all of the following are true:

- the current site permit is `ISSUED`, covers the ride, and `at` is within `[operating_start, operating_end)`;
- a current received ride status exists for the exact `ride_id`;
- it is `PASS`, with `permit_expires_at` non-null and `at < permit_expires_at`;
- the status was issued no later than the opening: `as_of <= at`;
- the site-permit version was issued no later than the opening: `issued_at <= at`.

The gate is per ride. One ride’s `PASS` does not authorize another, and the fixed contract does not state an all-or-nothing “all three rides must pass” rule. A midway-level summary may count eligible rides, but it must not convert one ride’s status into another’s authority.

A local opening record is only evidence of the festival’s decision. If a later import changes the current status to `FAIL`/`VOID`, or the `PASS` expires, or the site permit is withdrawn or corrected out of scope, the gate becomes false and the ride must be closed. The historical opening record is not rewritten; closure is recorded separately.

### 5.5 Time, units, and references

- All wire timestamps are timezone-aware ISO 8601 instants. Calendar dates use `America/Chicago` for the event and its windows. Public date-time inputs must be declared `format: date-time`.
- The site permit’s setup and operating fields are instants, not date-only values. Event days and setup days are local calendar references.
- Equivalent offset spellings may be accepted on readback while preserving the instant; do not shift the business time.
- Units: `ride_ids` are exact string IDs; `version` and `permit_version` are positive integers; `ride_ids` is an array; `electrical_service` is a descriptive string. Currency does not appear in this environment.

### 5.6 Terminal and recovery paths

- A `WITHDRAWN` site permit version is terminal for its `site_permit_id`; a new ID is the replacement path for a mistaken withdrawal or a new site authorization.
- A `VOID` ride-status snapshot is terminal as a decision record; a later higher-version state inspection decision can become current, while the `VOID` remains audit.
- A mistaken opening record is voided locally, preserving the original; a ride that actually operated is closed, not voided.
- An exact duplicate inbound status returns an error without a write. A conflicting same-version status is refused. A lower-version status is retained but does not replace the current one.

## 6. Reference Data

| Table | Representative values | Workflow use |
|---|---|---|
| Event | `FEST-SV-2026`; 2026 Sauk Valley RiverFest; July 14–19, 2026; midway setup July 8–13, 2026; `America/Chicago` | Fixed scope and local dates for the site permit and gate |
| Operator | `OP-STAR-014`; Starline Rides | Fixed `operator_id` on the site permit and ride-status handoffs |
| Midway | `MIDWAY-NORTH`; North Midway | Fixed `midway_area` on the site permit; local opening scope |
| Ride | RIDE-101 Star Flyer / SF-22-0142; RIDE-102 Kiddie Carousel / KC-19-0088; RIDE-103 Drop Tower / DT-21-0311 | Ride identity on the site permit, ride-status import, and opening record |
| State program | `IL-AMUSEMENT`; Illinois Amusement Ride Safety program, Illinois Department of Labor | Authority label for the imported ride-status decisions; not a local permit issuer |
| Site-permit statuses | `ISSUED`, `WITHDRAWN` | Closed vocabulary for the outbound site permit |
| Ride-status outcomes | `PASS`, `FAIL`, `VOID` | Closed vocabulary for inbound state snapshots and the gate |

No table of fees, parts, shipments, carriers, or ride-maintenance records is needed: those are peer-owned or out of scope. The ride reference table is static event data, not an eligibility list created by a future inspection wire.

## 7. Response Examples

**No verified vendor response examples exist.** The Illinois materials are statutes, regulations, and FAQ guidance, not a public JSON API. The fixed ecosystem payloads are supplied in the brief and must be used verbatim:

- The opening `SVP-2026-0014` v1 site permit is the exact supplied payload with `site_permit_id` `SVP-2026-0014`, `version` 1, `event_id` `FEST-SV-2026`, `operator_id` `OP-STAR-014`, `midway_area` `MIDWAY-NORTH`, `ride_ids` `["RIDE-101","RIDE-102","RIDE-103"]`, `setup_start` `2026-07-08T13:00:00Z`, `setup_end` `2026-07-14T04:00:00Z`, `operating_start` `2026-07-14T15:00:00Z`, `operating_end` `2026-07-20T04:00:00Z`, `electrical_service` `"480V 3-phase 200A"`, `status` `ISSUED`, and `issued_at` `2026-07-06T14:00:00Z`.
- The supplied inspection-request, inspection-result, ride-status, part-order, and shipment examples are **future peer events**, not opening records. In particular, `IR-2026-0207`, `INS-2026-0311`, `RST-2026-0311`, `PO-2026-0088`, and `SHP-2026-0198` must not be seeded. No inspection request, inspection result, ride status, part order, or shipment exists at opening.

Local gate readback, site-permit list, ride-status list, opening record, pagination, and error JSON are simulator-local and are left to Draft. They should preserve the fixed business fields above and must not add fields to the two shared wires.

## Sources

- Illinois Department of Labor, **Amusement Ride and Attraction Safety FAQ** — https://labor.illinois.gov/faqs/carnival-licensing-faq.html (permit validity, decal, inspection timing, 30-day application, reinspection, daily operation context).
- **56 Ill. Adm. Code § 6000.40**, Application for a Permit to Operate — https://www.law.cornell.edu/regulations/illinois/Ill-Admin-Code-tit-56-SS-6000.40 (permit required, calendar-year term, nontransferable, 30-day application, major-repair reinspection).
- **56 Ill. Adm. Code § 6000.30**, Inspections — https://www.law.cornell.edu/regulations/illinois/Ill-Admin-Code-tit-56-SS-6000.30 (inspection scope, assembly/setup and mechanical conditions).
- **56 Ill. Adm. Code § 6000.65**, Suspension of Permit to Operate; **§ 6000.180**, Stop Operation Order — https://www.law.cornell.edu/regulations/illinois/Ill-Admin-Code-tit-56-SS-6000.65 and https://www.law.cornell.edu/regulations/illinois/Ill-Admin-Code-tit-56-SS-6000.180 (no operation while permit denied, suspended, revoked, or stopped).
- **56 Ill. Adm. Code § 6000.150**, Daily Inspection and Test — https://www.law.cornell.edu/regulations/illinois/Ill-Admin-Code-tit-56-SS-6000.150 (daily owner/operator inspection; a state `PASS` is not a mechanical-condition certification).
- **430 ILCS 85/2-10**, Amusement Ride and Attraction Safety Act — https://www.ilga.gov/legislation/ilcs/documents/043000850K2-10.htm (statutory permit requirement).