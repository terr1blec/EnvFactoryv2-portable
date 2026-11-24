## 1. Direction

**BellwoodGrocers** — the generator-side console for program participant BG-0142 in the City of Greenville's 2026-27 commercial organics cycle. It fills the one gap no existing environment covers: the store that separates food waste at its own two sites, versions collection requests to the franchised hauler, receives the hauler's pickup/intake confirmations and the city's diversion determinations, and must re-sort and re-request a site after a load comes back DOWNGRADED or REJECTED.

## 2. Overview

The signed-in operator is Bellwood Grocers' sustainability-and-facilities coordinator, who owns participant BG-0142's site and container references and diversion targets, and works two connected workflows: (A) the **request-to-confirmation cycle** — draft a collection request, export it as a versioned wire to ReedyRiver Hauling, correct/reschedule/cancel it by new version, then import the hauler's versioned service confirmations (whose `intake_outcome` is null until the facility's intake decision reaches the hauler) and act on a DOWNGRADED/REJECTED outcome by recording a re-sort at the site and issuing a fresh request; and (B) the **monthly participation readout** — import the city's versioned participation determination, which names the exact tonnage- and throughput-report versions it acts on, and read credited pounds and status without recomputing them.

**Source/API status:** this is not a vendor product. No public API specification exists for a municipal commercial-organics program's participant–hauler–city exchange; the wire contract is supplied by the ecosystem brief and is treated as the authority for payload keys, enums, versioning and nullability. Real-world grounding for the business rules comes from South Carolina's composting regulation (R.61-107.4, which since 2014 permits source-separated food waste as a Category Two feedstock and created the facility types the state's composters operate under — [SC R.61-107.4](https://des.sc.gov/sites/des/files/Library/Regulations/R.61-107.4.pdf), [BioCycle, "Building Flexibility Into Composting Rule"](https://www.biocycle.net/building-flexibility-into-composting-rule/)); from South Carolina's food-waste market, where businesses "contract with haulers that collect food waste and take it to compost facilities" and the state has industrial food-composting capacity in Greenville, Columbia, Myrtle Beach and Charleston ([SC Commerce, Food recycling in South Carolina](https://www.sccommerce.com/business-support/recycling-and-sustainability/materials)); and from standard commercial cart practice and contamination-feedback programs (below).

**Scope and exclusions (once):** this console owns sites, container sets, diversion targets, collection-request drafts and exported request versions, a local re-sort record, and verbatim copies of received service confirmations and participation determinations. It does **not** assign routes, trucks or drivers, does not weigh loads, does not decide intake or batch assignment, does not author tonnage/throughput reports or determinations, does not own the product spec or purchase orders, and holds no money: no tipping fees, contamination fees or landfill-disposal billing, and no state permit reporting.

## 3. Entities

### 3.1 Reference rows the store holds (shared IDs, identical names)

| Record | Identity | Notes |
|---|---|---|
| Participant | `BG-0142` — Bellwood Grocers | Owned by this console as a reference row; the program desk owns the participant/franchise record. |
| Participant agreement | `FR-2026-0142` | Reference only; no wire field carries it. |
| Site | `SITE-BG-0142` — Bellwood Haywood Road; `SITE-BG-0207` — Bellwood Wade Hampton | Owned here: display name, street address on the Greenville corridors, dock/compactor location, service notes, active flag. Business ID is immutable once used on an exported request. |
| Hauler | `RRH-2026` — ReedyRiver Hauling (city organics contract) | Mutable peer-owned reference; arrival path is a local reference maintenance action, never a wire field. |
| Destination facility | `FAC-BCC-01` — Brushy Creek Compost Facility | Mutable peer-owned reference; referenced by confirmations and determinations as a business ID only. |
| Program calendar | 2026-07-01 … 2027-06-30 (America/New_York); first period 2026-07-01 … 2026-07-31 both inclusive | Static lookups; see §6. |

`BRS-01` Broad River Soils and `BRS-SPEC-2026-02` are **not** needed by this console: the store neither buys product nor reads quality reports. A business ID appearing on a received wire never creates a reference row or any authorization.

### 3.2 Site (owned)
Purpose: the physical generator location that owns a container set and receives service. Fields: `site_id`, `participant_id`, display name, street address, service entrance/dock note, `active`. Relationships: 1 site → many container sets, many requests, many re-sort records. Constraint: every exported request and every local re-sort must name a site row the store holds and that belongs to `BG-0142`.

### 3.3 ContainerSet (owned)
Purpose: the on-site organics capacity a request draws from. Fields: `site_id`, `container_type` (from §6 catalog), `container_count` (integer ≥ 1), placement note, effective-from date. Grounding: commercial food-waste service is routinely sized in 32/64/96-gallon carts and 2–8 cu yd bins, and because food waste is heavy, vendors that started with 6–8 cu yd containers moved to ~3 cu yd bins to control weight ([BioCycle, "Considerations in container selection"](https://www.biocycle.net/considerations-in-container-selection/), [Curb Compost commercial service, 32 & 64 gallon carts](https://www.curbcompost.org/commercial-service.html)). Per-container weight limits are the local validation basis: a 64-gallon cart's load limit is 225 lb, a 96-gallon cart's 335 lb ([City of San Antonio, Waste Collection Containers – Weight Restrictions](https://311.sanantonio.gov/kb/docs/private/graffiti-and-waste-collection/waste-collection-containers-weight-restrictions)). The opening fixture (6 × 64G toters, `estimated_weight_lb` 940) is consistent with that ceiling (max 1,350 lb).

### 3.4 DiversionTarget (owned, local only)
Purpose: the coordinator's per-site, per-program-month goal used for internal tracking (integer pounds net of tare). It is not on any wire, is not derived from peer reports, and must never be used to compute or override city credited pounds.

### 3.5 CollectionRequest — the exported, versioned business object (produced wire)
One business object per `collection_request_id`; the store retransmits it at increasing versions. Fields are exactly the supplied contract:

| Field | Type / unit | Consequential semantics |
|---|---|---|
| `collection_request_id` | string | Business identity; allocated here at first export; never re-keyed. |
| `version` | integer ≥ 1 | Starts at 1; increments by exactly 1 per re-export. |
| `supersedes_version` | integer \| null | null iff `version` = 1; otherwise the immediately preceding version of the same ID. |
| `participant_id` | string | `BG-0142` for every request this console produces. |
| `site_id` | string | Site the pickup is requested at; immutable within a normal correction. |
| `requested_window_start` | date-time (timezone-aware instant) | Start of the requested service window. |
| `requested_window_end` | date-time | End of the window; must be after `requested_window_start`. |
| `container_type` | string | Closed to the agreed catalog; `64G_TOTER` in the opening wire. |
| `container_count` | integer | Containers to be serviced this collection; integer each. |
| `estimated_weight_lb` | integer pounds | The store's own estimate, net of tare; not the billed or credited mass. |
| `notes` | string \| null | null when no remark applies; free text (may cite a prior confirmation ID). |
| `request_status` | enum | `REQUESTED`, `RESCHEDULED`, `CANCELLED`. |

Local sent-version history keeps each exported payload verbatim with its send instant; the mutable draft is a separate record (§3.6). Opening: `CR-2026-0031` version 1 was exported 2026-07-20T12:40:00Z, `REQUESTED`, window 2026-07-22T13:00:00Z–17:00:00Z (09:00–13:00 EDT, one local calendar day), 6 × `64G_TOTER`, `estimated_weight_lb` 940, `notes` null.

### 3.6 CollectionRequestDraft (owned, unsent)
An editable, discardable pre-export record: site, window, container type/count, estimated pounds, notes, and the target request ID if it is a reschedule of an existing object. A draft is invisible to ReedyRiver Hauling and may be edited or discarded freely; known-wrong values are never transmitted.

### 3.7 ReceivedServiceConfirmation (verbatim peer wire, versioned)
Fields exactly as supplied: `service_confirmation_id`, `version`, `supersedes_version`, `collection_request_id`, `collection_request_version` (the exact request version the hauler acted on), `site_id`, `pickup_at` (date-time instant), `containers_picked_up` (integer), `net_weight_lb` (integer pounds from the **hauler's truck scale**), `contamination_pct` (0.0–100.0, one decimal — a **visual estimate by the hauler**, explicitly not the governing measurement), `destination_facility_id`, `intake_outcome` (null until the facility's intake decision for that delivery has been received, then `ACCEPTED`, `DOWNGRADED` or `REJECTED`), `intake_reason_code` (null for `ACCEPTED`; otherwise `CONTAMINATION_OVER_LIMIT`, `PROHIBITED_MATERIAL`, `OVER_CAPACITY`, `WEIGHT_OUT_OF_TOLERANCE`). Every received version is retained verbatim; the highest version of an ID is current.

### 3.8 ReceivedParticipationDetermination (verbatim peer wire, versioned)
Fields as supplied: `determination_id`, `version`, `supersedes_version`, `participant_id`, `site_id`, `period_start` / `period_end` (date-only calendar dates in America/New_York, inclusive), `tonnage_report_version` and `throughput_report_version` (the exact received report versions the city acted on — these WIRES ARE NOT ADDRESSED TO THIS CONSOLE and must not be required to exist locally), `credited_weight_lb` (integer pounds), `status` (`ELIGIBLE`, `CREDIT_ADJUSTED`, `SUSPENDED`), `reason_code` (null only for `ELIGIBLE`; otherwise `CONTAMINATION_EXCESS`, `TONNAGE_MISMATCH`, `MISSING_REPORT`), `issued_at` (date-time instant).

### 3.9 SiteReSortRecord (owned, local only — not a wire)
Purpose: the store's evidence that it re-sorted after contamination feedback and before asking for service again. Fields: `site_id`, triggering `service_confirmation_id` + `service_confirmation_version`, the contamination value the store was told (copy, not recomputation), containers re-sorted (integer), corrective action description (signage, produce-sticker removal, staff briefing, bagging change), `completed_at` (date-time). Grounding: contamination feedback loops are standard practice — haulers/local governments inspect carts, tag carts with "OOPS!" notices, track repeat offenders, and re-educate "bad behavers"; contracts are expected to specify acceptable contamination percentages and how the hauler flags or rejects a contaminated load ([BioCycle, "Controlling Contamination In Collected Organics"](https://www.biocycle.net/controlling-contamination-in-collected-organics/)).

## 4. Tools

Capabilities the console needs; local names, signatures, defaults and envelopes are Draft's. Only operations that discover an input, advance state, verify an effect, or recover are listed.

**Reference maintenance (owned records).**
- Maintain a site under `BG-0142` (create/update display fields and active flag). Refusal: changing a `site_id` that already appears on an exported request (create a new site and a new request instead).
- Maintain a container set per site (type from the agreed catalog, count ≥ 1). Refusal: type outside the agreed catalog.
- Set/update a per-site, per-program-month diversion target (integer pounds; local only).

**Request authoring and export (produce).**
- Save/update a collection-request draft; discard a draft. Preconditions: known active site of `BG-0142`; window start < end, start later than now, whole window inside the 2026-27 program year, and inside one America/New_York calendar day; `container_count` ≥ 1 and ≤ the site's on-hand count of that type; `estimated_weight_lb` ≥ 0 and ≤ `container_count` × the container's per-unit weight limit (§6); `notes` null when blank. Refusals are stated, never silently coerced.
- Export a collection request: for a new object, allocate a `collection_request_id` and emit `version` 1, `supersedes_version` null, `request_status` `REQUESTED`. For a change to an existing object, emit `version` = current highest + 1 with `supersedes_version` = current highest, using `RESCHEDULED` when the service window (or container set/count) changes and `CANCELLED` when the pickup is no longer wanted. Uses the same validation as drafting. One declared effect: the payload becomes visible to ReedyRiver Hauling over the supplied handoff (`export_collection_request` → `import_collection_request`, `payload_path` empty).
  - Refusals: unknown/inactive site or site not under `BG-0142`; window in the past, inverted, multi-day or outside the program year; count/weight over capacity; unsupported container type; re-export of a version that is not current; cancellation (or any re-export) of a request for which a received service confirmation already records a pickup — that request is serviced, and a new request is the correct path.
  - The store keeps no "unsend" after export: a transmitted version is immutable and correction is always a superseding version.

**Receiving and acting on confirmations (consume).**
- Import a service confirmation (`import_service_confirmation`). Preconditions/refusals: `collection_request_id` must exist in the store's sent-version history and `collection_request_version` must be one of its sent versions (the caller cannot contradict a known predecessor); `site_id` must equal the request's site; `version` = 1 with `supersedes_version` null, or `version` = current highest + 1 with `supersedes_version` = current highest; an exact duplicate (same ID and version) returns a native error with no write, and a same-version payload that differs from the stored one is likewise refused because stored wire values are never overwritten. Store writes the payload verbatim and marks it current.
- Do **not** require `pickup_at` to fall inside the requested window, `net_weight_lb` to match `estimated_weight_lb`, or `containers_picked_up` to equal `container_count`: the facts make the hauler's scale and custody authoritative and the store's figures estimates. A mismatch is surfaced as a local discrepancy for the coordinator, not used to refuse or rewrite the wire.
- Record a site re-sort action referencing the current received confirmation version and its ID; optional gate for the next request at that site (see §5.5).
- List/read confirmations by business ID and version, showing whether `intake_outcome` is still null.

**Monthly participation readout (consume).**
- Import a participation determination (`import_participation_determination`): same versioning/duplicate rules as above; participant must be `BG-0142` and site must be one the store holds. Do **not** require `tonnage_report_version`/`throughput_report_version` to exist locally — those reports travel hauler→city and facility→city. The store records the payload verbatim and displays `credited_weight_lb`, `status` and `reason_code` as received.
- List/read determinations by business ID and version; list the current determination per site and period.

**Readback.** Sites, container sets, targets, drafts, all sent request versions (with send instants), all received confirmation versions, all received determination versions, and re-sort records, each addressable by its business ID. Listing must retain every received version, not only the current one.

## 5. State & Rules

**5.1 Jurisdiction, calendar and units.** City of Greenville, Greenville County, South Carolina; program year 2026-07-01 … 2027-06-30; IANA `America/New_York` governs every calendar date, program month and service window. Date-time wire fields are timezone-aware instants (readable back with an equivalent offset); date-only fields (`period_start`, `period_end`) are calendar dates in that zone and inclusive at both ends. Waste mass is integer pounds net of tare; contamination percentages are 0.0–100.0 with one decimal; no currency is used by this console (no prices, fees or credits).

**5.2 Request lifecycle.**
`draft → exported v1 (REQUESTED) → v(n+1) (RESCHEDULED | CANCELLED) → …`. `RESCHEDULED` is the status of a superseding version that moves the service window or changes the container set/count; `CANCELLED` is terminal for the object. Preconditions: `version` = current + 1 with `supersedes_version` = current; identity fields `collection_request_id` and `participant_id` never change; `site_id` stays the same for an ordinary correction (§5.4 for the repair case); `estimated_weight_lb` is this store's estimate and may be corrected freely before pickup. Terminal/serviced: once a received confirmation records `pickup_at` for the request, no further version of that request may be exported.

**5.3 Currentness and idempotency (received wires).** For each received business ID the store treats the highest received `version` as current and retains all earlier versions verbatim; an earlier version stops being current without being deleted. `supersedes_version` must be null exactly at version 1 and otherwise the immediately preceding version; a version gap is refused. An exact duplicate import is a native error with no write; a conflicting payload at an already-stored version is refused, never merged. Later producer versions are accepted by the same rules — including a confirmation v2 that carries the facility's intake outcome while preserving the original `pickup_at` and hauler measurement.

**5.4 Correction, replacement and wrong identities.** A store-side repair of a wrong window, container set or estimate is a new version of the same `collection_request_id`; a repair of a wrong **site or participant** is also issued only as a new version that supersedes the earlier one (the earlier version stops contributing, is never deleted, and no transmitted version is edited in place). Because the request identity is `collection_request_id` + `version`, the repair is traceable to the superseded version. The brief states both that identity fields never change within a correction and that repairing a wrong site or participant is a new superseding version; the operative reconciliation used here — business IDs are never re-keyed, and repairs of a wrong site/participant travel as a superseding version rather than an in-place edit — is flagged for Draft so the enforcement matches whatever it implements on the peer side. An unsent draft carries none of this obligation: it can be edited or discarded, and a known-wrong draft is never exported.

**5.5 Contamination feedback and re-request.** When the current confirmation for a site's request has `intake_outcome` `DOWNGRADED` or `REJECTED` with a reason code, the coordinator's path is: record the site re-sort (referencing the exact confirmation ID and version), then issue a **new** `collection_request_id` for that site (not a correction of the serviced request), with `notes` free to cite the triggering confirmation. The rejected/downgraded load's pounds are the hauler's and city's to account; the store records no disposal tonnage, computes no credit, and never edits the peer wire. Gating the next export at that site on a recorded re-sort is a simulator choice consistent with the supplied responsibility; the facts do not state it, so Draft may implement it as a local precondition but must not make it a wire field.

**5.6 Monthly participation readout.** A determination authorizes diversion credit only for the tonnage and throughput versions it names, and it is that city dispatch's record, not the store's. The store displays the current version's `credited_weight_lb`, `status` and `reason_code`; it may not derive, adjust or contest them, and may not use its own `estimated_weight_lb`, its diversion target, the hauler's `net_weight_lb`, or the received `contamination_pct` to compute credit. No July 2026 report is due at opening, so no determination may exist then. A `SUSPENDED` determination is informational here: the facts do not make it a gate on requesting collection, so Draft must not invent such a gate.

**5.7 Material guidance (grounded policy, not a wire gate).** South Carolina's composting rule treats source-separated produce and **nonmeat** food residuals from retail/wholesale/food service, plate scrapings and certain food-soiled paper/compostable products as Category Two feedstocks, while animal-derived residuals (other than those specifically listed) and FOG fall in Category Three, which requires case-by-case approval and more intensive analysis ([BioCycle summary of R.61-107.4](https://www.biocycle.net/building-flexibility-into-composting-rule/)). The store's container-set placement notes and re-sort corrective actions may therefore cite a "no meat/bones/FOG, no film plastic, no glass, remove produce stickers" sorting guide; the console neither holds the facility permit (`SC-COMP-2026-014` is reference only) nor decides what the facility will accept. Facility-side product limits (USCC STA-style pathogen limits, e.g., fecal coliform < 1000 MPN/g and Salmonella < 3 MPN/4 g) belong to the facility/buyer side and are not used here ([USCC STA test result limits](https://www.compostingcouncil.org/page/TestResultLimits)).

**5.8 Boundaries.** A business ID on a wire creates no reference row and no authorization; this console cannot alter hauler, facility or city records; a local edit never silently updates a peer; every correction leaves over the same declared edge (`export_collection_request`); and no receipt or acknowledgment substitutes for the peer's next version. State permit reporting, route assignment, weighing, intake decisions, batch release, product specs, purchase orders and landfill billing are out of scope.

## 6. Reference Data

**Shared rows this console needs (mutable peer-owned unless noted).**

| ID | Display name | Type | Arrival/maintenance |
|---|---|---|---|
| `BG-0142` | Bellwood Grocers | Participant (local row) | Local reference; program desk owns franchise |
| `FR-2026-0142` | Participant agreement 2026 | Agreement (static, reference only) | Local reference |
| `SITE-BG-0142` | Bellwood Haywood Road | Site (owned) | Maintained locally |
| `SITE-BG-0207` | Bellwood Wade Hampton | Site (owned) | Maintained locally |
| `RRH-2026` | ReedyRiver Hauling | Hauler (peer-owned) | Local reference maintenance action |
| `FAC-BCC-01` | Brushy Creek Compost Facility | Facility (peer-owned) | Local reference maintenance action |

**Container catalog (workflow: drafting and validating a request).** Only `64G_TOTER` is established by the supplied contract. Any additional type is a simulator-local extension that must be agreed with the hauler's accepted set; do not invent types and present them as shared.

| `container_type` | Per-unit weight limit (validation basis) | Source status |
|---|---|---|
| `64G_TOTER` | 225 lb | Limit grounded in municipal cart load limits; type established by the opening wire |
| (other carts/bins — e.g. 96-gallon cart 335 lb, ~3 cu yd bin) | per-unit limits | Simulator-local; only if the ecosystem agrees |

**Program calendar (workflow: window and period validation).** Program year 2026-07-01 … 2027-06-30; monthly periods, first 2026-07-01 … 2026-07-31 inclusive; all interpreted in `America/New_York`. A four-hour requested window inside one local calendar day is the convention implied by the opening wire (13:00Z–17:00Z = 09:00–13:00 EDT); Draft may treat the exact window length as a local design choice.

**Accepted-organics guidance (workflow: container placement and re-sort).** Category Two source-separated nonmeat food residuals, produce, plate scrapings, food-soiled paper/certified compostable products; excluded: meat/bones/FOG, film plastic, glass, produce stickers, treated wood ([R.61-107.4 feedstock categories](https://www.biocycle.net/building-flexibility-into-composting-rule/)). Static guidance text, not an eligibility catalog.

**Prerequisite data for a reachable workflow.** Opening already supplies site and container references, `CR-2026-0031` v1 as a sent version, and no confirmations or determinations, so the first reachable actions are: correct/reschedule/cancel that request before its window, or import a confirmation once the hauler produces one, or draft a request for `SITE-BG-0207`. No July 2026 determination may be imported at opening.

## 7. Response Examples

No vendor API, OpenAPI document or SDK exists for these exchanges, so there are **no verifiable source response shapes**: the received payloads in the shared contract are the authoritative wire examples and must be used as given (including `intake_outcome: null` and `intake_reason_code: null` on a first confirmation, `notes: null`, `supersedes_version: null` at version 1, integer pounds, one-decimal percentages, and date-time instants). This report does not restate or replace them. Two consequential read-side nuances to preserve when Draft shapes local readbacks: a received confirmation may legitimately sit at `intake_outcome: null` indefinitely until the facility's decision reaches the hauler and a later version arrives; and a received determination names `tonnage_report_version`/`throughput_report_version` values for reports this console never receives, so readbacks must display them as received rather than resolve them. Local record, list, pagination and error JSON (including the native duplicate-import error and refusal messages for the rules in §4–§5) are left to Draft.