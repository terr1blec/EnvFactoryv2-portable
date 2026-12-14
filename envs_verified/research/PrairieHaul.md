## 1. Direction

**PrairieHaul** fills the physical-custody gap in the Cedar County Livestock Showcase: after the auction records a SOLD lot and the fair board authorizes sale eligibility, someone must dispatch a truck/trailer/driver, take custody at the fairgrounds loading dock, deliver to the buyer’s feedlot, and give HeartlandLivestockAuction a versioned delivery confirmation.

## 2. Overview

PrairieHaul is the signed-in livestock transport dispatcher’s console for the 2026 Cedar County Fair market-livestock sale at Cedar County Fairgrounds, Hartington, Nebraska. The operator imports HeartlandLivestockAuction’s versioned transport requests, assigns local trucks, trailers and drivers, records pickup and delivery custody, and exports versioned delivery confirmations back to the auction. The console owns dispatch and custody evidence only; it does not own entries, health inspection, sale eligibility, sale prices, payment or buyer records.

**Source status.** No vendor product/version, public OpenAPI/SDK, or verified vendor endpoint was identified for this bespoke county-fair transport desk. The fixed interface is the supplied handoff contract; all local entities, tool names, status labels and response envelopes below are simulator adaptations, not vendor API facts. Regulatory context is drawn from U.S. livestock-transport law: the interstate 28-hour law, [49 U.S.C. § 80502](https://uscode.house.gov/view.xhtml?req=granuleid:USC-prelim-title49-section80502&num=0&edition=prelim), and FMCSA’s agricultural-commodity hours-of-service exemption, [49 C.F.R. § 395.1(k)](https://www.ecfr.gov/current/title-49/subtitle-B/chapter-III/subchapter-B/part-395/subpart-A/section-395.1). Those rules are context only; the shared wire carries no feed/water/rest, HOS, brand-inspection, health-certificate or weight fields, and PrairieHaul must not fabricate compliance evidence.

**Scope exclusions:** no sale catalog, no sale result ownership, no payment/settlement, no health clearance, no fair entry, no brand inspection, no interstate movement permit, no weight capture, no temperature/seal capture, and no direct buyer portal. The feedlot and auction are counterparties recorded through wires, not callers with their own permissions in this environment.

## 3. Entities

### Received transport request version — peer-owned, verbatim

Every version of HeartlandLivestockAuction’s `transport_request` wire is retained exactly as received. It is the sole authority for what PrairieHaul may move and the citation source for the delivery confirmation.

| Field | Type / nullability | Meaning |
|---|---|---|
| `transport_request_id` | string, required | Business object ID, stable across versions |
| `version` | integer ≥ 1 | Version number |
| `supersedes_version` | integer or null | Null only on version 1; otherwise the immediate predecessor version |
| `sale_id` | string, required | Auction sale reference |
| `sale_result_id` | string, required | Auction result reference |
| `sale_result_version` | integer ≥ 1 | Exact sale-result version cited |
| `sale_lot_id` | string, required | Sale lot identity |
| `sale_eligibility_version` | integer ≥ 1 | Exact sale-eligibility version cited |
| `animal_id` | string, required | Animal/lot identity supplied by auction |
| `buyer_id` | string, required | Buyer identity; not carried on the delivery confirmation |
| `head_count` | integer > 0 | Authorized head count |
| `pickup_location` | string, exact code | Expected pickup location, normally `LOADING-DOCK` |
| `delivery_location` | string, exact code | Expected delivery location, normally `HARTINGTON-FEEDLOT` |
| `pickup_window_start` | date-time | Start of planned pickup window |
| `pickup_window_end` | date-time | End of planned pickup window; must be after start |
| `transport_status` | `REQUESTED` or `CANCELLED` | Current wire status |
| `cancellation_reason` | string or null | Null unless `transport_status` is `CANCELLED` |
| `special_handling` | string or null | Free-text handling note; no shared closed vocabulary |
| `requested_at` | date-time | Auction’s request instant |

The console also stores local receipt metadata (`received_at`, payload hash, current-version flag). These are not wire fields.

### Dispatch assignment — local

Binds one exact received transport-request version to the carrier resources the dispatcher intends to use.

Key fields: local `assignment_id`; `transport_request_id`; `transport_request_version`; `truck_id`; `trailer_id`; `driver_id`; `assigned_at`; local status; cancellation time/reason. It authorizes planning only and does not transfer custody.

### Pickup custody — local

Evidence that PrairieHaul took physical custody at `LOADING-DOCK`.

Key fields: local `pickup_custody_id` and local version; `assignment_id`; `transport_request_id`; `transport_request_version`; `pickup_at`; `head_count_picked_up` (integer); actual `truck_id`, `trailer_id`, `driver_id`; `released_by_name`; optional local condition/note; local status. It supplies the confirmation’s `pickup_at`, `driver_id` and `trailer_id`.

### Delivery custody — local

Evidence of what PrairieHaul handed over at `HARTINGTON-FEEDLOT`.

Key fields: local `delivery_custody_id` and local version; `pickup_custody_id`/version; local `delivery_status`; `delivered_at` or null; `head_count_delivered` (integer); `exception_code` or null; `received_by_name`; `exception_note`; local status. It supplies the confirmation’s delivery outcome fields.

### Delivery confirmation — PrairieHaul-owned outbound wire

Exactly the fixed shared payload; no extra wire keys.

| Field | Type / nullability |
|---|---|
| `delivery_confirmation_id` | string, required; locally allocated, stable across versions |
| `version` | integer ≥ 1 |
| `supersedes_version` | integer or null; null only on version 1 |
| `transport_request_id` | string, required |
| `transport_request_version` | integer ≥ 1; the version that authorized pickup |
| `sale_lot_id` | string, required; copied from that request version |
| `animal_id` | string, required; copied from that request version |
| `pickup_at` | date-time, required |
| `delivered_at` | date-time or null; required for `DELIVERED`, null for `EXCEPTION` and `VOID` |
| `delivery_status` | `DELIVERED`, `EXCEPTION` or `VOID` |
| `exception_code` | string or null; null when `DELIVERED` |
| `driver_id` | string, required |
| `trailer_id` | string, required |
| `head_count_delivered` | integer; always present |

### Transport resources and lookup records — local/reference

- **Truck:** `truck_id`, plate, configuration, active flag, whether a CDL is required. Truck ID is local only and never appears on the confirmation wire.
- **Trailer:** `trailer_id`, plate, `trailer_type` (`LIVESTOCK`), generic `head_capacity`, active flag. The wire carries only `trailer_id`.
- **Driver:** `driver_id`, name, `cdl_class`, `cdl_expires_on`, active flag. The wire carries only `driver_id`.
- **Location:** shared code, display name, pickup/delivery role.
- **Exception code:** local closed catalog used when `delivery_status` is `EXCEPTION`.

The transport request does **not** carry species, health clearance, weight or brand-inspection evidence. PrairieHaul therefore cannot validate species-specific trailer capacity or health status from the wire; it must not infer them.

## 4. Tools

The two fixed tool names are `import_transport_request` and `export_delivery_confirmation`. Other names below are working names for Draft; signatures, defaults and local response envelopes remain Draft decisions.

### Receive and read requests

- **`import_transport_request`** — accepts one flat transport-request wire with every fixed key. Stores every legal version verbatim, computes currentness by highest version, and does not require a local sale, eligibility, health or buyer record. Refuses malformed enums/types, `head_count <= 0`, invalid windows, version 1 with non-null `supersedes_version`, version > 1 with null or mismatched predecessor, and `cancellation_reason` inconsistent with `transport_status`. An exact duplicate import returns a native error with no write; same ID/version with different values is a conflict with no write.
- **`list_transport_requests`** — lookup by `transport_request_id`, `transport_status` and/or current-only; returns every stored version, its exact wire values, predecessor, receipt metadata and current flag. This is the discovery/readback path for future requests.
- **`get_transport_status`** — one request’s whole local picture: current request version, assignments, pickup/delivery custody, and confirmation history. Useful before dispatch, pickup, delivery or correction.

### Dispatch

- **`list_reference_data`** — exposes active trucks, trailers and drivers, shared locations and local exception codes, including driver-license expiry and trailer capacity.
- **`assign_dispatch`** — binds a current `REQUESTED` request version to one truck, trailer and driver. Refuses stale/non-current request versions, cancelled requests, inactive resources, an expired/absent required CDL, capacity overflow, or a conflicting active assignment for the same resource/window. Creates local assignment only; no wire.
- **`cancel_dispatch`** — releases a planned assignment before pickup. No wire, no peer update.

### Pickup custody

- **`record_pickup_custody`** — requires an active assignment for the current `REQUESTED` version. Captures actual `pickup_at`, `head_count_picked_up`, actual truck/trailer/driver, and the fair/auction releaser. Refuses pickup before `requested_at`, duplicate active pickup for the same assignment, or a request version that is no longer current/`REQUESTED`. No wire.
- **`correct_pickup_custody`** — appends a corrected local pickup version for a wrong time, count, trailer, driver or releaser. Before export, this changes only local evidence; after a confirmation was exported, it requires a new confirmation version so the auction’s current record is not stale.
- **`void_pickup_custody`** — retires a mistaken pickup before export, preserving the prior local version. Does not delete received peer evidence.

### Delivery custody

- **`record_delivery_custody`** — requires current active pickup custody. Captures actual delivery outcome: `DELIVERED` requires `delivered_at >= pickup_at`, `head_count_delivered == head_count`, and `exception_code = null`; `EXCEPTION` requires a non-null local exception code and `delivered_at = null`, with `head_count_delivered` from 0 through the authorized count. Refuses delivery before pickup or a second active delivery for the same pickup.
- **`correct_delivery_custody`** — appends a corrected local delivery version for a wrong time, count, status or exception. After export, requires a new confirmation version.
- **`void_delivery_custody`** — retires mistaken delivery evidence before export, preserving prior local versions.

### Export and read confirmations

- **`export_delivery_confirmation`** — the fixed producer handoff to HeartlandLivestockAuction. Requires current active pickup and delivery custody for the same request version. Emits a flat payload using only the fixed keys: request identity/version, sale lot, animal, pickup time, delivery times/status/exception, driver, trailer and delivered count. Version 1 has null `supersedes_version`; later corrections use the same `delivery_confirmation_id`, a new version and the immediate predecessor. A subject change (`transport_request_id`, `sale_lot_id` or `animal_id`) requires a void and a new confirmation ID, not a same-ID correction. Exact duplicate export is refused without a write.
- **`list_delivery_confirmations`** — lookup by confirmation ID, transport request ID and/or status; returns every version with exact wire values, predecessor, current flag and export metadata.

## 5. State & Rules

### Opening state

At `2026-07-20T13:00:00Z` PrairieHaul holds reference data only: zero received transport requests, zero assignments, zero pickup or delivery custody records, zero delivery confirmations. The opening `ROST-2026-0014` v1 wire is between PrairieYouthLivestock and CedarCountyFairBoard and is not visible here. Future IDs such as `TRQ-2026-0112`, `DCON-2026-0214`, `SALE-2026-0019`, `LOT-2026-0047` and `BUY-3081` are illustrative and must not be seeded.

### Request currentness and version rules

- The business object is `transport_request_id`; the highest `version` is current. Every prior version remains readable.
- `supersedes_version` is null only on version 1 and otherwise names the immediate predecessor version.
- A new version must not fork the chain: it must name the current highest version as its predecessor. A lower version arriving late may be retained as history but does not become current.
- `CANCELLED` is a new version that retires the prior `REQUESTED` version. A later legal `REQUESTED` version would become current under the producer’s version policy; do not treat cancellation as necessarily irreversible unless the producer stops versioning.
- PrairieHaul cannot edit a received request. A correction, cancellation or re-request must arrive as a new wire version.

### Dispatch eligibility

- Dispatch requires the current request version to be `REQUESTED`.
- The assignment is bound to that exact request version. A later request version makes the assignment stale before pickup; cancel/reassign rather than silently carrying the old version.
- Resources must be active. A required CDL must be unexpired at the planned pickup, and the driver/truck/trailer must not be double-booked for an overlapping active window. These are proposed local operating rules, not shared wire facts.
- Trailer capacity is a generic head limit because the wire has no species. Do not infer species-specific capacity from `animal_id`, `special_handling` or seller context.
- Assignment is not custody and produces no wire.

### Pickup and delivery custody

- Pickup transfers physical custody from the fair/auction to PrairieHaul at `LOADING-DOCK`. Delivery transfers custody to the buyer at `HARTINGTON-FEEDLOT`.
- Pickup cannot precede the request’s `requested_at`. Delivery cannot precede pickup.
- The pickup window is a planning commitment; the wire has no late/early exception field. Proposed adaptation: record actual pickup and a local window variance rather than refusing a real late pickup. Do not alter `delivery_status` solely for lateness.
- `head_count_picked_up` is local evidence. For a clean `DELIVERED` confirmation, the delivered count must equal the authorized `head_count`. A short pickup or short delivery is represented as `EXCEPTION`, not as a clean delivery.
- Proposed semantics for `head_count_delivered`: live head accepted at destination. `DEAD_ON_ARRIVAL` or `INJURY` can therefore reduce the accepted count. This is a Draft decision; the shared example only shows 1/1.
- `EXCEPTION` has `delivered_at = null` per the fixed null rule even if the truck physically arrived. Local evidence may retain an arrival note, but the wire must not carry a non-null `delivered_at` on `EXCEPTION`.
- `VOID` on a confirmation has `delivered_at = null`. The contract does not state whether it preserves the prior `head_count_delivered`; proposed adaptation is to preserve the prior count and subject values while setting `delivery_status = VOID` and `exception_code = null`. Draft must decide consistently and must not weaken the fixed null rules.

### Confirmation export, correction and void

- Export is permitted only after both current pickup and delivery custody exist. An assignment alone or a pickup alone is not enough.
- The confirmation copies `transport_request_id`, `transport_request_version`, `sale_lot_id` and `animal_id` from the request version that authorized pickup; it copies `pickup_at`, `driver_id` and `trailer_id` from pickup custody; it copies `delivered_at`, `delivery_status`, `exception_code` and `head_count_delivered` from delivery custody.
- The confirmation cites the pickup-authorizing request version, not automatically the latest request version. Later peer corrections do not retroactively rewrite custody.
- A correction is a new version with the same `delivery_confirmation_id`, `supersedes_version` naming the immediate predecessor, and unchanged subject keys. A change of `transport_request_id`, `sale_lot_id` or `animal_id` is a different subject: void the old confirmation and export a new ID.
- A `VOID` confirmation is terminal for that ID. A replacement for a real transport uses a new confirmation ID; a transport that never happened gets no replacement.
- If custody is corrected after export, export a new confirmation version. Do not leave a known-wrong current confirmation standing.
- If a request is cancelled after pickup, proposed custody-continuity rule: the physical custody already taken stands, and a confirmation may still be exported citing the pickup version, with the cancellation visible in the request history. If cancelled before pickup, no pickup or confirmation should occur. Draft must settle this because the contract does not explicitly address post-pickup cancellation.
- If a request is corrected after pickup and only non-identity fields change, the confirmation remains tied to the pickup version. If lot/animal identity changes, treat it as a subject change and void/reissue.

### Time and locale

All wire timestamps are ISO 8601 timezone-aware instants. Store the instant; readback may normalize offset spelling but must not change the instant. Calendar-date and window evaluations use `America/Chicago`. The fair runs 2026-07-21 through 2026-07-25; the opening instant is `2026-07-20T13:00:00Z`. Do not process future events early or invent clock skew.

### Corrections and recovery matrix

| Mistaken input | Before confirmation export | After confirmation export |
|---|---|---|
| Wrong truck/trailer/driver assigned | Cancel/reassign before pickup | Correct pickup custody, then new confirmation version |
| Wrong pickup time/count/trailer/driver | Correct pickup custody | Correct pickup custody, then new confirmation version |
| Wrong delivered time/status/count/exception | Correct delivery custody | Correct delivery custody, then new confirmation version |
| Wrong request/sale lot/animal subject | Void/re-record custody under the correct request | Void confirmation and export a new ID under the correct request |
| Duplicate confirmation ID | Native error, no write | Native error, no write |
| Unsent custody draft | Correct or void locally; no wire | Not applicable once exported |

### Regulatory context, not modeled gates

The 28-hour law applies to interstate common carriage of cattle, sheep, swine, goats and other animals and requires food, water and rest at prescribed intervals. FMCSA’s agricultural-commodity exemption can exempt certain livestock movements within 150 air miles from specified hours-of-service provisions. A short intrastate fair-to-feedlot move may not trigger the 28-hour law. PrairieHaul records custody, not regulatory compliance; it must not invent feed/water/rest, HOS, brand-inspection or health-certificate fields. If Nebraska brand inspection or an animal-health certificate is legally required, that is a peer-held prerequisite outside this wire, not a PrairieHaul gate.

## 6. Reference Data

### Shared reference records

| Code | Meaning | PrairieHaul use |
|---|---|---|
| `FAIR-2026-CEDAR` | Cedar County Fair 2026 | Context/display |
| `SITE-CEDAR-FAIRGROUNDS` | Cedar County Fairgrounds, Hartington, Nebraska | Context/display |
| `LOADING-DOCK` | Fairgrounds Livestock Loading Dock | Expected pickup location |
| `HARTINGTON-FEEDLOT` | Hartington Feedlot, Hartington, Nebraska | Expected delivery location |
| `BARN-C` | Beef Barn C | Not a PrairieHaul transport location; it is the show vet’s arrival location |

Species codes `BEEF`, `SWINE`, `SHEEP` and `GOAT` exist in the ecosystem, but the transport request does not carry species. PrairieHaul must not infer species or require a species-specific trailer rating from `animal_id` or `special_handling`.

### Representative local resources

| Driver | CDL class | CDL expires | Active |
|---|---|---|---|
| `DRV-118` | A | 2028-04-30 | yes |
| `DRV-121` | A | 2027-11-15 | yes |

| Truck | CDL required | Active |
|---|---|---|
| `TRK-14` | yes | yes |
| `TRK-19` | yes | yes |

| Trailer | Type | Head capacity | Active |
|---|---|---|---|
| `TRL-22` | LIVESTOCK | 20 | yes |
| `TRL-27` | LIVESTOCK | 24 | yes |

### Local exception codes

| Code | Meaning |
|---|---|
| `DEAD_ON_ARRIVAL` | One or more head dead at arrival |
| `INJURY` | Injury discovered at arrival |
| `COUNT_SHORTAGE` | Fewer live head than authorized |
| `WRONG_ANIMAL` | Animal/lot identity does not match request |
| `BUYER_REFUSED` | Buyer/feedlot refused acceptance |
| `OTHER` | See local exception note |

This catalog is a simulation-local closed list, not a shared enum. `exception_code` must be null on `DELIVERED`; on `EXCEPTION` it must be non-null. `special_handling` remains free text, not a lookup code.

No sale, lot, buyer, health-clearance or brand-inspection rows are reference data here; those are peer-owned records that arrive only inside a transport request. Future wire IDs do not become reference rows merely because they appear in an example.

## 7. Response Examples

No verified vendor or public-API response shape exists for this bespoke desk. The only verified shapes are the supplied handoff payloads; refer to those rather than duplicating them. Both handoffs are flat top-level payloads (`payload_path` is empty); do not nest them under a `transport_request` or `delivery_confirmation` object.

Readback must retain every fixed wire value and expose currentness/version history through documented lookup arguments. Local metadata such as `received_at`, `assignment_id`, `pickup_custody_id`, `delivery_custody_id`, `truck_id`, operator notes and export timestamps may be shown separately but must not be added to the wire. Error and pagination envelopes are Draft-local; an exact duplicate import or export must return a native error without a write, not a successful no-op receipt.