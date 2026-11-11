## Evidence status (read first)

External discovery was unavailable during this run: the first `batch_search` and the two follow-up `extract` calls (codes.ohio.gov OAC 4101:5 and ORC 4105) all returned an API-quota error. No page was fetched. Therefore:

- **No vendor API specification, OpenAPI document, or SDK model was verified.** Nothing in this report reproduces a specific field-service product's endpoints or response bodies.
- Regulatory/professional references named below (ASME A17.1/CSA B44 periodic inspection and test requirements, ASME A17.2 inspection guide, Ohio Revised Code Chapter 4105, Ohio Administrative Code 4101:5 elevator rules, Ohio elevator mechanic/inspector licensing) are named **from general domain knowledge only and are unverified in this run**. They are used to justify *why* the workflow has a repair-completion attestation and a reinspection gate, not to fix any field.
- All wire keys, enums, versioning, retirement, ownership and prerequisite rules below come from the **supplied KestrelLift contract**, which is fixed input and is treated as authoritative. Where a consequential behaviour is not stated in that contract, it is marked **UNRESOLVED → Draft** rather than filled by invention.

No contract conflict was found; the brief and the six supplied payloads are mutually consistent.

---

## 1. Direction

**ApexLiftService** — the one operator role of a licensed elevator maintenance contractor inside the KestrelLift program: it consumes an inbound building service request, runs a work order through dispatch and repair completion, procures parts from the distributor, and raises the reinspection request that hands the case to the independent inspection agency.

## 2. Overview

ApexLiftService is the service coordinator's console for Apex Lift Service, 2026 summer vertical-transportation safety cycle (1 June – 31 August 2026), Kestrel City, Ohio; all timestamps ISO 8601 UTC, all calendar dates (`needed_by`, `requested_date`) read in `America/New_York`; currency USD. Two connected workflows: (a) **repair case** — receive a MorrowProperty service request, open and dispatch a local work order against the reported unit, order the required part from GearworksSupply, wait for the shipment confirmation, then attest physical installation plus functional test to record repair completion; (b) **reinspection handoff** — only after that attestation, export an inspection request to KeystoneInspection carrying the same `work_order_id`. ApexLift is a *producer* of part orders and inspection requests, a *recipient* of service requests and shipment confirmations, and an *owner* of work orders and repair records.

Scope and exclusions, stated once: ApexLift never decides operating-permit status (KestrelBuildings alone), never issues inspection findings (`result`, `defect_codes` belong to KeystoneInspection), never confirms shipping (GearworksSupply), and never owns the building access record (MorrowProperty supplies `access_contact` as a value on the request). It receives **no** inspection report and **no** compliance notice, so it must not display, infer or cache `result`, `defect_codes`, `permit_status` or `next_action` as its own state, and a work order is not closed on an inspection outcome it never receives (see R19). Vendor-endpoint semantics for field-service work orders (e.g. dispatch/appointment patterns) are deliberately **not** reproduced, since no product contract was verified.

## 3. Entities

Wire-carrying records use the contract's fixed key sets; do not add routing hints or audit fields to those payloads.

### 3.1 ServiceRequest — inbound copy of a MorrowProperty record (ApexLift does not own)
Authority for opening a repair case. `request_id` (`SR-YYYY-NNNN`), `request_version` (positive int), `supersedes_version` (int or null; null only on v1), `site_id`, `unit_id`, `reported_at` (instant, **fixed across versions**), `priority` (`LOW|NORMAL|HIGH|EMERGENCY`), `symptom_code` (`DOOR_REVERSAL|LEVELING|CONTROLLER_FAULT|ENTRAPMENT|OTHER`), `description` (free text), `access_contact` (free text — the building-side person/role the mechanic must contact), `status` (`SUBMITTED|WITHDRAWN|RETIRED`). Only the values actually received are stored; no field other than `supersedes_version` is nullable and a missing key is invalid. `reported_at` is a report event, not ApexLift's receipt time.

### 3.2 WorkOrder — local ApexLift-owned case record (no wire contract)
The unit of coordination for one repair case; **not** one of the contract's versioned wire types, so its ID allocation, local versioning and status catalogue are Draft's. Consequential content: `work_order_id` (`WO-YYYY-NNNN`; pattern evidenced by supplied illustrative payloads `WO-2026-0093`), the authorising `request_id` + `request_version` it was opened from, `site_id`, `unit_id`, snapshotted `priority`/`symptom_code`, assigned licensed mechanic, `created_at`, dispatch/arrival timestamps, `repair_completed_at` (instant, null until attested), a local status, and the collection of related part order / shipment / inspection request references. The wire only ever exposes `work_order_id` (in part orders and inspection requests); the rest stays local.

### 3.3 RepairRecord — local ApexLift-owned attestation
The evidence that gates everything downstream. Per the contract, ApexLift "records repair completion only after physical installation and functional test"; a shipment "confirms parts shipped, not installed and not repair completion". So the repair record is ApexLift's own event capturing: which `work_order_id`, the mechanic and licence asserting the work, the installation of the parts (which `shipment_id` + `shipment_version` and quantity were actually installed), the functional test performed and its local outcome, and `repair_completed_at`. It may be embedded in the work order or held separately — Draft's layout choice — but it must exist as a distinct, auditable event because it becomes `repair_completed_at` on the inspection-request wire.

### 3.4 PartOrder — outbound ApexLift record that becomes GearworksSupply's
`order_id` (`PO-YYYY-NNNN`), `order_version`, `supersedes_version`, `work_order_id`, `site_id`, `unit_id`, `part_number`, `quantity` (positive integer count), `unit` (literal `each`; no fractional quantities), `needed_by` (calendar date, `America/New_York`), `ship_to` (free text, e.g. `Hollis Tower loading dock`), `status` (`ORDERED|CANCELLED|RETIRED`). Site and unit must belong to the same work order as the case. Ownership transfers to GearworksSupply only on successful import by that peer; ApexLift keeps its exported copy for readback and correction.

### 3.5 Shipment — inbound copy of a GearworksSupply record (ApexLift does not own)
`shipment_id` (`SH-YYYY-NNNN`), `shipment_version`, `supersedes_version`, `order_id`, `order_version` (the order version the shipment fulfils), `part_number`, `quantity_shipped` (integer), `unit` (`each`), `carrier` (free text), `tracking_number` (free text), `shipped_at` (instant, **fixed across versions**), `status` (`SHIPPED|RETIRED`). Partial fulfilment is representable (`quantity_shipped` may be less than the ordered `quantity`), which is why the gating rule in R8 compares the two.

### 3.6 InspectionRequest — outbound ApexLift record that becomes KeystoneInspection's
`inspection_request_id` (`IR-YYYY-NNNN`), `inspection_request_version`, `supersedes_version`, `work_order_id`, `site_id`, `unit_id`, `repair_completed_at` (instant, mirrored from the repair record), `requested_date` (calendar date), `inspection_type` (`REINSPECTION|ANNUAL`), `status` (`REQUESTED|WITHDRAWN|RETIRED`).

### 3.7 Supporting local records
- **Retirement register** (local, outside every payload): when an identity or event-time error forces RETIRED-plus-new-ID, records old business ID → last version → replacement business ID, so the audit link survives. The contract fixes the obligation, not the storage.
- **Inbox / outbox envelope** (local): received/exported wire payload stored byte-faithfully per business ID and version, with a local processed/pending flag, kept outside the wire. Also holds the unprocessed opening copy of `SR-2026-0017`.
- **Reference tables** — see §6.

## 4. Tools

Names below are descriptive except where the contract fixes them (`import_service_request`, `export_part_order`, `import_shipment`, `export_inspection_request` must keep those names and `payload_path` `[]`).

**Inbound: `import_service_request`**
Input: the exact ten-key payload. Effects: stores the record, marks the inbox item processed, and — on success — makes the service request available to open a work order. Refusals (no write): created against a fixed contract violation — unknown/invalid `priority`, `symptom_code` or `status` value; `site_id`/`unit_id` not the shared pair; missing key; `supersedes_version` inconsistent with `request_version` (`null` only for v1, otherwise exactly the current version being replaced); an older or equal `request_version` than the stored current version of that `request_id`; any version of a business ID already RETIRED; an `reported_at` that differs from the time already stored for that `request_id`. An identical duplicate import returns ApexLift's native error and performs no write.

**Readback: service request lookup**
Documented lookup by `request_id`, optionally `request_version`; returns every stored wire value plus which version is current. Needed because the operator must cite the exact `request_id` + `request_version` that authorised a work order, and because a withdrawal arriving later must be visible on the case.

**Local: create work order (triage)**
Preconditions: a *current* imported `SUBMITTED` service request; the referenced `site_id`/`unit_id` are the shared pair. Effects: allocates a local `work_order_id`, records source `request_id` + `request_version`, copies priority and symptom, local status "open/unassigned". Refusal: no current SUBMITTED request; request current version is `WITHDRAWN` or `RETIRED`; duplicate work order for the same request version (idempotence is Draft's, but double-opening one case must not silently succeed).

**Local: dispatch / assign mechanic**
Inputs: `work_order_id`, mechanic from the local licensed roster, dispatch note. Effect: local status and assignment only; nothing leaves the environment. Refusal: unknown work order; unknown or unlicensed mechanic; work order already repair-complete or closed.

**Local: `record_repair_completion`** (the consequential local write)
Inputs: `work_order_id`, mechanic, installed part evidence, functional-test attestation, `repair_completed_at`. Preconditions per contract: physical installation **and** functional test have actually occurred; where a part order exists for the work order, ApexLift holds the *current* `SHIPPED` shipment version for that order with `quantity_shipped` ≥ the ordered `quantity`. Effects: writes the repair record, sets `repair_completed_at` on the work order, and unlocks the inspection request. Refusals: no shipment evidence where a part order exists; only a partial shipment; the only shipment is `RETIRED`; shipment quantity below ordered quantity; work order not dispatched/assigned; `repair_completed_at` earlier than the qualifying shipment's `shipped_at` (parts cannot be installed before they shipped) or later than the current time — the contract forbids inventing future-event tolerance, so this is a hard refusal, not a skew allowance.

**Outbound: `export_part_order`**
Inputs: `work_order_id`, `part_number`, `quantity`, `unit`, `needed_by`, `ship_to`. Effects: allocates `order_id`, sets `order_version` 1 with `supersedes_version` null, status `ORDERED`, hands the fixed-key payload to GearworksSupply, retains the exported copy. Refusals: unknown work order; `part_number` not `DR-4471` (the only part shared between ApexLiftService and GearworksSupply — any other part is outside the shared catalogue and must not be invented); `quantity` not a positive integer; `unit` ≠ `each`; `needed_by` before the local order date in `America/New_York`; `ship_to` empty; `site_id`/`unit_id` would differ from the work order's. Re-exporting with a corrected `quantity`/`needed_by`/`ship_to` produces a higher version of the same `order_id` (R14), never a new order.

**Inbound: `import_shipment`**
Input: the ten-key shipment payload. Effects: stores it as the shipment of record for its `order_id`, visible on the work order, and evaluates whether it *qualifies* as fulfilment evidence (R8). Refusals (no write): missing key, wrong `unit`, non-integer/zero `quantity_shipped`, unknown enum value, `supersedes_version` inconsistent with `shipment_version`, stale or duplicated version, any version of a RETIRED `shipment_id`, a changed `shipped_at` or changed `order_id`/`part_number` on a later version of the same `shipment_id`, or an `order_id` ApexLift never exported. Duplicate of an already-imported version → native error, no write. A shipment referencing an `order_version` that ApexLift no longer holds as current is **accepted and preserved** (it is a legal peer record) but recorded as a version mismatch to resolve — see R8/R9.

**Outbound: `export_inspection_request`**
Inputs: `work_order_id`, `requested_date`, `inspection_type`. Effects: allocates `inspection_request_id`, v1/`supersedes_version` null, status `REQUESTED`, `repair_completed_at` copied from the repair record, `site_id`/`unit_id` from the work order, and hands it to KeystoneInspection. Refusals: no repair record on the work order; `requested_date` earlier than the `America/New_York` calendar date of `repair_completed_at`; a current `REQUESTED` request already open for the work order (a withdrawn one allows a fresh request under a new ID); `inspection_type` outside the enum. Corrections to `requested_date` re-export a higher version (R14).

**Local: withdraw / cancel / retire**
- Cancel an order (`ORDERED` → `CANCELLED`) when ApexLift abandons the procurement; withdraw an inspection request (`REQUESTED` → `WITHDRAWN`) when the case is rescheduled.
- Retire (`RETIRED`) only for the identity/event-time errors the contract enumerates, followed by a new business ID at v1 (R13–R15).
- Terminality: a cancelled order or withdrawn request is not resurrected by a later version of the same ID; a fresh business ID is required to restart that leg.

**Readback: work orders, part orders, shipments, inspection requests**
Lookup by business ID (+ optional version) returning all stored wire values and currentness. This is the only way the operator proves, for an audit, which shipment version and quantity backed the repair completion and which order version the shipment referenced.

## 5. State & Rules

Labelled: **[C]** supplied contract (authoritative), **[S]** simulator design choice consistent with the contract, **[R]** unverified regulatory/industry reference, **[?]** unresolved → Draft.

**R1 — Version/currentness [C].** Currentness of a business ID is the highest `request_version`/`order_version`/`shipment_version`/`inspection_request_version` held, never the event timestamp; a replaced version cannot become current by arriving later, including at an identical timestamp. Receive/readback resolve the current version by number alone.

**R2 — Predecessor chain [C].** v1 carries `supersedes_version` null; version *n* carries *n−1*. An import whose `supersedes_version` ≠ the current stored version, or whose number skips ahead of current+1, is refused rather than filed as a gap.

**R3 — Full-value versions, not patches [C].** Each later version carries complete current values. ApexLift must not merge a received version into the prior one, and its own exports must be complete payloads.

**R4 — Fixed event times [C].** `reported_at` (inbound request), `shipped_at` (inbound shipment) and — on ApexLift's own exports — the referenced `repair_completed_at` are fixed for a business ID across all its versions. A later version changing one of them is refused as a wrong-time case requiring retirement (R13), not accepted as a correction.

**R5 — Fixed identity fields [C] + [S].** For an inbound shipment, `order_id`, `part_number`, `unit` and `shipped_at` must be identical across versions of the same `shipment_id` [S, derived from C's fixed-time and no-cross-ID-predecessor rules]; `carrier`, `tracking_number`, `quantity_shipped` and `status` are correctable in place [C]. Whether a shipment's `order_version` may be corrected within the same `shipment_id` is **[?]** — recommended: yes, treat as a reference repair, since a shipment to a superseded order version otherwise becomes permanently mismatched against a corrected order.
For a part order, `order_id`, `site_id`, `unit_id`, `part_number`, `unit` are identity; `quantity`, `needed_by`, `ship_to` are correctable [C]. `work_order_id` is not named in either the retire list or the correction list — **[?]**: recommended correctable in place only when the new work order is the same site/unit case, otherwise the site/unit retirement rule governs anyway.

**R6 — Duplicate import [C].** An exact duplicate import returns ApexLift's own native error and writes nothing; a successful no-op acknowledgment is not used as refusal.

**R7 — Ownership [C].** Ownership of a record changes on the peer's successful import, not on ApexLift's export and not on a local edit. ApexLift's edits of received MorrowProperty/GearworksSupply records are impossible; a locally edited unsent draft that is later sent is a normal export, and no local change ever mutates a peer record.

**R8 — Repair-completion gate [C].** `record_repair_completion` requires (a) the mechanic's physical installation and functional test, and (b) where a part order exists, the *current* `SHIPPED` shipment version of that order with `quantity_shipped` ≥ the ordered `quantity`. Partial shipments therefore leave the case open; a RETIRED shipment never qualifies; a shipment confirming shipping is not installation and not repair completion. **[S]** ordering does not gate completion (no order exists ⇒ clause (b) is vacuous), and a shipment that arrived against a superseded `order_version` is preserved but does not qualify until the quantity is measured against the current order quantity, with the mismatch surfaced on the case.

**R9 — Peer-prerequisite honesty [C].** ApexLift checks peer-owned facts only against records and versions it actually holds. It must not consult a seeded copy of Gearworks' shipment table, Keystone's reports, or KestrelBuildings' permit registry, and must not treat absence of a received record as evidence that the peer never acted. Conversely it may refuse an import whose referenced `order_id` it never exported, since that references its own predecessor event.

**R10 — Inspection-request eligibility [C].** An inspection request may be exported only after the repair-completion event on that work order, and only where the requisition is demanded by the case (reinspection of a completed repair). `requested_date` is a calendar date in `America/New_York` and must not precede the local date of `repair_completed_at` **[S**, since the contract fixes no minimum offset**]**. `ANNUAL` is a legal `inspection_type`, but the IR payload always carries `repair_completed_at` and no wire field may be null **[C]**, so an annual request would still require a repair-completion event on the work order — **[?]** Draft should either scope the core workflow to `REINSPECTION` or declare that `ANNUAL` orders only follow a recorded work-order event; do not invent a null.

**R11 — What a report would say is unknown here [C].** ApexLift receives no inspection report and no compliance notice. It must not set a local "passed", "failed", `result`, `defect_codes`, `permit_status` or `next_action` value from its own reasoning, and its terminal local state stops at "reinspection requested". Any local notion of case closure must be phrased as "this contractor's work is complete and handed off", not as an inspection or permit outcome — a deliberate boundary of this member, not a data gap.

**R12 — Terminality of retirement [C].** Retirement is terminal. After a RETIRED version of a business ID, no later version of that ID can be current; the replacement is a new business ID at v1 with `supersedes_version` null. No wire predecessor crosses business IDs; the local retirement register preserves old-ID → new-ID audit links and stays outside every payload.

**R13 — Retirement triggers [C].** A wrong `site_id`, `unit_id`, `part_number`, `reported_at`, `inspected_at` or `shipped_at` requires a terminal RETIRED version of the old business ID plus a new business ID. In ApexLift's own scope this means: a part order keyed to the wrong site/unit or the wrong part, and an inspection request naming the wrong site/unit, are retired-and-replaced even though the underlying repair is unchanged; a wrong `shipped_at` on a received shipment is the *peer's* retirement obligation, and ApexLift must refuse the corrected-time same-ID version and wait for the RETIRED + new ID pair.

**R14 — Correction triggers [C].** Changes to descriptive values, `quantity`, `priority`, `contact`, `carrier`, `tracking_number`, `defect_codes`, `requested_date`, `needed_by` or `permit_status` keep the same business ID and the same event time and go out as version *n+1* with `supersedes_version` *n*. ApexLift-side examples: `quantity` 2→3 on `PO-2026-0044` (v1→v2, still `ORDERED`), `requested_date` slip on `IR-2026-0068` (v1→v2, still `REQUESTED`). No separate correction endpoint exists; the correction is another export on the same handoff.

**R15 — Unsent drafts [C].** A part order or inspection request that has not been exported may be edited locally with the wrong values never transmitted — no version is burned, and no RETIRED record is created for an error that never left the environment. Once exported, R13/R14 govern.

**R16 — Mistyped identifiers and stale evidence generally [C].** Received versions that are stale (older than current) are refused as stale rather than stored as historical current-competitors; received versions that contradict a fixed time or identity of the same business ID are refused; a `RETIRED` upstream record cannot support any downstream consequential act. Withdrawal of a service request after a work order exists does not retroactively authorise nothing — **[?]** the contract does not say what ApexLift's work order should become; recommended: keep the work order open and visibly blocked for the operator's own decision, never silently cancel it, and never reopen it from a non-`SUBMITTED` request version.

**R17 — Time and calendar handling [C].** Store instants in UTC; interpret `needed_by`, `requested_date` and any permit date as calendar dates in `America/New_York`. All KestrelLift members' current time starts at `2026-07-20T14:00:00Z` (10:00 EDT). No clock-skew allowance: a future `shipped_at` or `repair_completed_at` relative to the member's current time is invalid input, not a tolerance.

**R18 — Parties and references [C].** No common institution identifier exists on the wire; the five organisations are routing parties named by environment name. ApexLift's payloads therefore carry no producer/recipient identifiers, and `work_order_id` is ApexLift's own business record, not a reference row.

**R19 — Regulatory context (unverified) [R].** Elevator periodic inspection and testing regimes under ASME A17.1/CSA B44 and its inspection guide A17.2, together with Ohio's elevator statute and rules (ORC Chapter 4105; OAC 4101:5) and Ohio's mechanic/inspector licensing, are the real-world reason this workflow separates (i) repair completion attested by the maintenance contractor, (ii) an independent inspector's finding, and (iii) the authority's operating-permit decision. These sources were **not fetched in this run**; they justify the separation of duties already fixed by the contract and add no field, enum or deadline of their own. No Ohio statutory deadline is asserted here; "2026 summer cycle 1 June – 31 August 2026" is a KestrelLift program fact, not a codified deadline.

**R20 — Opening state [C].** At `2026-07-20T14:00:00Z` ApexLift holds exactly one shared operational record: the unprocessed inbound copy of `SR-2026-0017` v1 with the supplied values (`S-0187`/`K-4412`, `HIGH`, `DOOR_REVERSAL`, `reported_at` `2026-07-20T13:40:00Z`, status `SUBMITTED`), and has no work order, no part order, no shipment, no inspection request. The other handoff legs do not exist yet. Importing that copy is a first legitimate import, not a duplicate; the duplicate-error rule (R6) applies only after a version has been imported.

## 6. Reference Data

Needed to validate inputs and to render the operator's case view. Values are fixed shared rows; seed rows are not a closed eligibility catalogue for peer-owned records.

**Sites / units** (shared, read by every member; ApexLift validates inbound and outbound `site_id`/`unit_id` pairs against these):

| site_id | site name / address | unit_id | unit description |
|---|---|---|---|
| S-0187 | Hollis Tower, 410 Kestrel Avenue | K-4412 | Hollis Tower Car 2, passenger elevator |
| S-0204 | Meridian Arcade, 77 Kestrel Street | K-4501 | Meridian Arcade Car 1 |

**Part catalogue** (only one shared part between ApexLiftService and GearworksSupply):

| part_number | description | unit | shared between |
|---|---|---|---|
| DR-4471 | door-roller kit | each | ApexLiftService, GearworksSupply |

**Closed wire vocabularies used by this member:** `priority` = `LOW|NORMAL|HIGH|EMERGENCY`; `symptom_code` = `DOOR_REVERSAL|LEVELING|CONTROLLER_FAULT|ENTRAPMENT|OTHER`; `inspection_type` = `REINSPECTION|ANNUAL`; `unit` = `each` only. Peer-side vocabularies that ApexLift may receive but must not interpret as its own decisions: `result` = `PASS|FAIL|CONDITIONAL`, `defect_codes` ⊆ `DOOR_TRACK|LEVELING|BRAKE|CONTROLLER|WIRING`, `permit_status` = `ACTIVE|SUSPENDED|REVOKED`, `next_action` = `NONE|REPAIR_REQUIRED|REINSPECTION_REQUIRED|STOP_OPERATION` — these appear on the inspection-report and compliance-notice handoffs, **neither of which ApexLift receives**; they are listed only so the member does not accidentally repurpose them.

**Local prerequisite data (fixture, not source facts):** a small licensed-mechanic roster (name, licence reference in the same style as the peer's `OH-EI-20417` inspector licence, on-call flag) so dispatch and repair attestation have an authorising subject; a few carrier names are **not** needed locally, since `carrier`/`tracking_number` arrive from GearworksSupply. `OP-2026-0118` (unit K-4412, `ACTIVE`, valid 2026-01-15 → 2027-01-14) is KestrelBuildings' local permit record and is **not** reference data for this member — do not seed it into ApexLift's tables, because ApexLift has no permit handoff and must not hold permit state (R9, R11).

## 7. Response Examples

No verified source response body exists to quote: the supplier's documentation could not be reached in this run (see Evidence status), and no vendor's field-service or parts API is being reproduced. Local envelopes — import result, lookup result, list/pagination shape, and the native duplicate-import error — are therefore left entirely to Draft, subject to three contract points: (i) a successful import returns success, not refusal, and an exact duplicate returns ApexLift's own error with no write; (ii) readback must return the received/exported payload's complete wire key set unchanged, plus which version is current; (iii) any local metadata (routing hint, processed flag, retirement link, actor, audit stamp) is returned outside the preserved payload, never merged into it.

The authoritative wire values for this member are the six supplied payloads in the shared contract; use them verbatim as the acceptance surface rather than restating them. The one that already exists at opening is `SR-2026-0017` v1; `PO-2026-0044` v2, `SH-2026-0311` v1, `IR-2026-0068` v1, `RPT-2026-0192` v1 and `CN-2026-0075` v1 are illustrative future records to be produced through the workflows above at the proper time, not opening state.

**Gaps left to Draft (explicit):** work-order ID allocation and status catalogue; whether a repair record is a child of the work order or a sibling; local storage of currentness and the retirement register; the minimum `requested_date` offset from repair completion (only "not before the completion date" is derivable); the fate of an open work order when its service request is withdrawn or retired; whether a shipment's `order_version` and a part order's `work_order_id` are correctable in place; and the `ANNUAL` inspection-request precondition given that `repair_completed_at` is non-nullable.