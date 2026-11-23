## 1. Direction

CratewayFineArt fills the carrier-side custody gap in HarborlightExhibition: it turns Harborlight Museum’s versioned transport request into a scheduled climate-controlled pickup at Kingsport Museum’s loading dock, a signed custody-and-temperature record, and versioned shipment confirmations to Harborlight Museum—without adjudicating the loan agreement or insurance coverage.

## 2. Overview

The operator is Crateway Fine Art’s logistics coordinator. The core workflow is: receive Harborlight’s transport request, schedule a climate-controlled vehicle and crates, record signed pickup at `KM-LOADING-1`, record delivery and condition-on-arrival at `HM-GALLERY-2`, and export the shipment confirmation at pickup and/or delivery. A second connected workflow corrects, voids, or replaces an exported confirmation when crate, courier, temperature, condition, object, or event-time data is wrong.

Crateway is a fictional carrier; no public Crateway API specification exists. The closest documented public reference is **Arta’s art-logistics API** (public API reference and manual, documentation copyright 2026; no explicit API version identifier is published). Arta is used here only for shipment-resource, status, collection, and delivery semantics; the simulator must not call Arta at runtime. Arta’s documented shipment statuses are broader than the fixed Crateway wire, and Arta has no documented `temperature_c` or `condition_on_arrival` fields—those are Crateway-local adaptations.

In scope: transport-request receipt and versioning, pickup/delivery scheduling, custody evidence, temperature readings, condition-on-arrival, shipment-confirmation versioning, correction/void/replacement, and readback. Out of scope: loan-agreement or coverage adjudication, conservation grading, insurance claims, customs brokerage, pricing/quotes, and returns. At opening, Crateway holds no transport request, schedule, draft, or shipment; it holds only its fleet, crate, courier, site, museum, and object reference data. The shared `TR-2026-0022` and `SHIP-2026-0009` examples are future illustrative records and must not be seeded.

## 3. Entities

### 3.1 ReceivedTransportRequest

Crateway’s immutable copy of Harborlight Museum’s transport-request wire. Harborlight owns the document; Crateway owns the receipt history.

Shared wire fields, preserved exactly:

- `transport_request_id` — string business ID.
- `version` — integer ≥ 1.
- `predecessor_version` — integer or null; null only at version 1.
- `replaces_id` — string or null; null when not a replacement.
- `status` — `REQUESTED` | `CANCELLED`.
- `loan_agreement_id` — string reference.
- `loan_agreement_version` — integer reference.
- `certificate_id` — string reference.
- `certificate_version` — integer reference.
- `lender_museum_id` — string; shared value `KM-GB-014`.
- `object_ids` — array of strings; preserve received order.
- `pickup_site_id` — string; shared value `KM-LOADING-1`.
- `pickup_date` — calendar date, evaluated in `America/New_York`.
- `delivery_site_id` — string; shared value `HM-GALLERY-2`.
- `delivery_date` — calendar date, evaluated in `America/New_York`.
- `crate_count` — integer.
- `climate_control_required` — boolean.
- `requested_at` — ISO 8601 UTC timestamp.

Local-only audit fields: `received_at`, `payload_hash`, and a derived `is_current` flag. Received values are never edited; later versions are separate rows.

Relationships: one transport-request business ID has one or more versions; exactly one version is current under the version rule below. The current `REQUESTED` request authorizes at most one active shipment in this exhibition workflow. A replacement request uses a new business ID and points to the terminal prior ID.

### 3.2 PickupSchedule

Crateway’s local appointment and resource assignment. It is not exported.

- `schedule_id` — local ID.
- `transport_request_id`, `transport_request_version` — the authorizing request version.
- `pickup_window_start`, `pickup_window_end` — ISO 8601 UTC instants.
- `vehicle_id` — local fleet ID.
- `courier_name` — lead Crateway courier/art handler.
- `crate_ids` — assigned crate IDs; exactly `crate_count` unique IDs.
- `climate_setpoint_c` — local setpoint, degrees Celsius.
- `status` — local `PLANNED`, `CANCELLED`, `SUPERSEDED`, or `COMPLETED`.

A schedule may be updated or cancelled before pickup. Once pickup is recorded, the schedule is historical; it cannot be used to rewrite the shipment.

### 3.3 CustodyEvent and TemperatureReading

`CustodyEvent` is Crateway’s signed custody evidence:

- `custody_event_id` — local ID.
- `shipment_id` or draft ID — owning shipment record.
- `event_type` — `PICKUP` | `DELIVERY`.
- `occurred_at` — ISO 8601 UTC instant.
- `site_id` — `KM-LOADING-1` for pickup, `HM-GALLERY-2` for delivery.
- `signed_by_name` — origin or destination contact who released/received the crates.
- `courier_name` — Crateway courier present at the handoff.
- `temperature_reading_id` — reference to the reading at that event.
- `condition_note` — local free-text observation.
- `photo_refs` — optional local evidence references.

`TemperatureReading` is a local log:

- `reading_id` — local ID.
- `shipment_id` or draft ID.
- `recorded_at` — ISO 8601 UTC.
- `temperature_c` — number, degrees Celsius to one decimal.
- `phase` — `PICKUP` | `TRANSIT` | `DELIVERY`.
- `source` — `LOGGER` | `MANUAL`.

Multiple readings may exist per shipment. The shipment confirmation’s single `temperature_c` is the reading associated with the event being exported: pickup reading for `PICKED_UP`, delivery reading for `DELIVERED`. The Arta shipment object has no documented temperature field; this is a Crateway adaptation.

### 3.4 ShipmentDraft

Crateway’s unsent staging record. It is not visible to Harborlight until export.

- `draft_id` — local ID.
- `transport_request_id`, `transport_request_version`.
- `status` — proposed `PICKED_UP` or `DELIVERED`.
- `pickup_at` — ISO 8601 UTC.
- `delivered_at` — ISO 8601 UTC or null.
- `crate_ids` — array of strings.
- `courier_name` — string.
- `temperature_c` — number, one decimal.
- `condition_on_arrival` — enum or null.
- `source_custody_event_ids` — local references.
- `updated_at` — local timestamp.

A draft may be updated or discarded while unsent. Once exported, changes require a correction version, not an edit.

### 3.5 ShipmentConfirmation

Crateway’s exported, versioned wire record. Crateway owns the document; Harborlight Museum receives it.

Shared wire fields, preserved exactly:

- `shipment_id` — string business ID.
- `version` — integer ≥ 1.
- `predecessor_version` — integer or null; null only at version 1.
- `replaces_id` — string or null; null when not a replacement.
- `status` — `PICKED_UP` | `DELIVERED` | `VOID`.
- `transport_request_id` — string.
- `transport_request_version` — integer.
- `loan_agreement_id` — string; Crateway copies the authorizing request’s reference and does not interpret it.
- `object_ids` — array of strings; preserve received order.
- `crate_ids` — array of strings.
- `pickup_at` — ISO 8601 UTC.
- `delivered_at` — ISO 8601 UTC or null; null means pickup recorded but delivery not completed.
- `temperature_c` — number, degrees Celsius to one decimal.
- `condition_on_arrival` — `GOOD` | `MINOR_DAMAGE` | `MAJOR_DAMAGE`, or null before delivery.
- `courier_name` — string.

Local-only audit fields: `exported_at`, `source_custody_event_ids`, and a derived `is_current` flag. Exported versions are immutable; each later version is a full wire, not a diff.

**Contract note:** the shared field list does not state `condition_on_arrival`’s nullability, but a `PICKED_UP` version necessarily has `delivered_at: null`, so it cannot yet have an arrival condition. Draft should model `condition_on_arrival` as null until `DELIVERED`; it must not default to `GOOD`. This is the one under-specified point in the supplied wire, not a reason to invent a different field.

## 4. Tools

### Receive and inspect

- **`import_transport_request`** — accepts the exact Harborlight wire. Effect: stores an immutable version, derives currentness by highest version, and preserves all values. Refuses an exact duplicate (`transport_request_id` + `version` + identical payload) with a native error and no write; refuses the same ID/version with a different payload as a version collision. A lower version arriving later is retained but does not become current. A terminal ID cannot receive a later version; a replacement must use a new ID. Import validates envelope/version identity, not business eligibility: unknown sites or objects are stored but flagged so scheduling can refuse them.

- **`get_transport_request` / `list_transport_requests`** — readback of every received version, with current flag, status, references, and exact wire values. Filters may include business ID, status, current-only, and receipt date. Pagination should follow the Arta list shape (`items`, `metadata`; max page size 50 is the documented source limit).

### Schedule and execute

- **`schedule_pickup`** — creates a local schedule from the current `REQUESTED` request. Inputs: request ID/version, pickup window, vehicle, courier, crate IDs, setpoint. Effects: assigns resources; writes no wire. Refuses a non-current, `CANCELLED`, or replaced request; a missing loan-agreement or certificate reference; an unrecognized site; `crate_count < 1`; `delivery_date` before `pickup_date`; a non-climate vehicle when `climate_control_required` is true; a crate-ID count different from `crate_count`; or a resource conflict.

- **`update_pickup_schedule` / `cancel_pickup_schedule`** — change or cancel a schedule before pickup. Revalidate against the current request version. A later legal request correction that changes `crate_count` or `climate_control_required` can require rescheduling; a request version that changes a subject identifier or event date is not a legal same-ID correction and must be refused or handled as a replacement.

- **`record_pickup`** — records signed release at `KM-LOADING-1`. Inputs: schedule, `pickup_at`, signatory, courier, actual crate IDs, temperature reading. Effects: writes a `PICKUP` custody event, a temperature reading, and a `PICKED_UP` draft; freezes the authorizing `transport_request_version` at pickup. Refuses a cancelled/replaced request, wrong site, duplicate pickup, crate mismatch, missing temperature, or pickup on a date inconsistent with the request’s `pickup_date` without a documented correction.

- **`record_delivery`** — records signed receipt at `HM-GALLERY-2`. Inputs: draft/shipment, `delivered_at`, signatory, condition-on-arrival, temperature reading. Effects: writes a `DELIVERY` custody event, a temperature reading, and a `DELIVERED` draft. Refuses delivery without a prior pickup, delivery before pickup, wrong site, duplicate delivery, a void terminal shipment, or an invalid condition enum.

- **`record_temperature`** — optional local capability for in-transit or additional readings. It writes no wire; the event-appropriate reading is later selected for export.

### Draft, export, and correction

- **`save_shipment_draft` / `update_shipment_draft` / `discard_shipment_draft`** — stage, amend, or discard an unsent confirmation. No wire is produced. A draft based on a request that is later cancelled or replaced becomes stale and cannot be exported.

- **`export_shipment_confirmation`** — exports the draft as a full wire version. Preconditions: complete pickup/delivery evidence; if `PICKED_UP`, `delivered_at` and `condition_on_arrival` null; if `DELIVERED`, both set; crate count matches; temperature present; references match the authorizing request. Effect: version 1, or the next version with `predecessor_version` equal to the current version. Refuses an unchanged re-export as a duplicate/no-op rather than creating a version with no correction or status change.

- **`prepare_shipment_correction`** — creates the next version of the same `shipment_id`, preserving status and subject/event identifiers, for corrections to `crate_ids`, `courier_name`, `temperature_c`, or `condition_on_arrival`. It may correct a reference field when that reference is the specific thing being corrected. It refuses changes to `object_ids`, `pickup_at`, or `delivered_at`; those require void and replacement. It refuses any change to a terminal `VOID` record.

- **`prepare_shipment_void`** — creates the next version of the same `shipment_id` with `status: VOID`, preserving the last known `pickup_at`, `delivered_at`, `condition_on_arrival`, and other values. Effect: the ID becomes terminal; physical custody is not erased. Refuses an already-`VOID` record.

- **`issue_shipment_replacement`** — creates a new `shipment_id` at version 1, `predecessor_version: null`, `replaces_id` equal to the terminal voided ID. The replacement carries the corrected full wire and the same custody events; if the original was `PICKED_UP`, the replacement starts `PICKED_UP`; if `DELIVERED`, it starts `DELIVERED`. Refuses a prior ID that is not terminal or a replacement that contradicts the recorded custody events.

- **`get_shipment` / `list_shipments`** — readback of all versions, current flag, status, transport-request link, pickup/delivery timestamps, temperature, condition, crates, and courier. Filters may include shipment ID, transport-request ID, status, and date range.

- **`list_reference_data`** — read-only access to local sites, museums, objects, vehicles, crates, couriers, and the climate band. No fixture-only mutation tool is required.

## 5. State & Rules

### 5.1 Opening state

At `2026-08-03T13:00:00Z`, Crateway has no received transport request, no pickup schedule, no shipment draft, and no shipment confirmation. Harborlight’s `LR-2026-0007` v1 is with Harborlight and Kingsport, not Crateway. Crateway’s fleet, crate, courier, site, museum, and object reference data exist. The shared `TR-2026-0022` and `SHIP-2026-0009` examples are future records, not opening records.

### 5.2 Version identity and currentness

For every received or exported document:

- `version` increments by 1 for a correction or status change on the same business ID.
- `predecessor_version` names the immediately prior version of the same ID and is null only at version 1.
- `replaces_id` names a terminal prior business ID for a replacement and is null when the record is not a replacement.
- A replacement starts at version 1 with `predecessor_version: null` and a non-null `replaces_id`.
- Currentness is the highest version for the same business ID, never the latest `issued_at`, `received_at`, or `exported_at`, even at equal timestamps.
- A lower version arriving later is retained but is not current.
- An exact duplicate import returns a native error without any write. A same-ID/same-version payload with different content is a version collision and must not overwrite.
- A terminal `VOID` or `CANCELLED` ID cannot receive a later same-ID version. A replacement requires a new business ID.
- Every later revision transmits the full current wire, not a diff.

### 5.3 Transport-request acceptance

Crateway checks only the transport-request version it actually received. It does not have the loan agreement or certificate and must not infer their upstream status. The request’s `loan_agreement_id/version` and `certificate_id/version` are opaque references; Crateway checks presence and consistency with the current request, not coverage or loan validity.

A current request is eligible for scheduling only when:

- `status` is `REQUESTED`;
- both reference pairs are present;
- `pickup_site_id` and `delivery_site_id` are recognized local sites;
- `object_ids` is non-empty and every ID is in the local object reference;
- `crate_count` is a positive integer;
- `delivery_date` is not before `pickup_date`;
- `climate_control_required` can be met by the assigned vehicle.

`CANCELLED` is terminal for that request ID. If it arrives before pickup, the schedule is cancelled and any unsent draft discarded; no shipment confirmation is produced. If it arrives after pickup, it is retained as a later request record but does not undo custody; the shipment may still be delivered and confirmed. No return workflow is modeled.

A replacement request is accepted as a new ID. If the prior ID is held, it must already be terminal; if it is not held, Crateway retains the replacement without inferring the missing predecessor’s state. A replacement before pickup supersedes the old schedule and requires a new schedule. A replacement after pickup cannot retroactively change the physical shipment; it is retained and flagged as a local exception, while the shipment remains tied to the version that authorized pickup.

### 5.4 Scheduling and pickup

The schedule must satisfy the current request and assign exactly `crate_count` unique, available crates. A climate-controlled request requires a climate-controlled vehicle; the local setpoint band is an operating choice, not a wire field.

Pickup is refused unless the current request is still `REQUESTED`, the schedule is active, the site is `KM-LOADING-1`, the origin contact signs release, and the actual crate IDs match the schedule. `pickup_at` is the signed release instant. The shipment’s `transport_request_version` is frozen at this point; later request versions do not retroactively re-base an exported shipment.

The shipment status mapping is an adaptation, not an Arta wire fact:

| Arta source lifecycle | Crateway local state | Crateway wire status |
|---|---|---|
| `pending` / `confirmed` | scheduled/confirmed, pre-pickup | none |
| `collected` | pickup recorded | `PICKED_UP` |
| `in_transit` | in transit | still `PICKED_UP` |
| `completed` | delivery recorded | `DELIVERED` |
| `cancelled` | schedule cancelled, or confirmation invalidated | no wire for pre-pickup cancellation; `VOID` only for an invalid confirmation |

Arta’s `in_transit` status must not be added to the fixed shared wire enum.

### 5.5 Delivery and condition

Delivery requires a recorded pickup, the destination site `HM-GALLERY-2`, a signed destination receipt, a delivery instant not earlier than pickup, a valid condition enum, and a delivery temperature reading.

`condition_on_arrival` is a carrier-visible comparison with the pickup condition note:

- `GOOD` — no new visible damage at handoff.
- `MINOR_DAMAGE` — cosmetic or minor visible damage.
- `MAJOR_DAMAGE` — structural, functional, or otherwise serious visible damage.

These local definitions are not shared contract text. A damage outcome is still delivered and reported; insurance claim adjudication is out of scope.

A shipment may be exported as `PICKED_UP` v1 and later `DELIVERED` v2, or exported first as `DELIVERED` v1 if no pickup-stage wire is sent. The shared `SHIP-2026-0009` example uses the latter. If a `PICKED_UP` version is exported, it has `delivered_at: null` and `condition_on_arrival: null`.

### 5.6 Corrections, voids, and replacements

Unsent drafts are corrected by updating or discarding them; no wire is produced. A known-wrong draft must not be exported.

Once exported, the correction path depends on what is wrong:

| Change | Path |
|---|---|
| `PICKED_UP` → `DELIVERED` | same ID, next version, full wire |
| `crate_ids`, `courier_name`, `temperature_c`, `condition_on_arrival` | same ID, next version, full wire |
| reference-only correction where the corrected reference is the specific error | same ID, next version, provided the authorizing transport request is unchanged |
| `object_ids`, `pickup_at`, `delivered_at` | void current ID, issue new ID with `replaces_id` |
| wrong transport request identity or wrong authorizing document | void current ID, issue new ID with `replaces_id` |
| wrong site | not a shipment-wire field; upstream transport-request replacement plus local exception |
| terminal `VOID` | no later version; replacement only |

A `VOID` version preserves the last known event values. If the original was delivered, `delivered_at` and `condition_on_arrival` remain present; if it was only picked up, they remain null. Voiding invalidates the document, not the physical custody. The replacement cites the same custody events and does not fabricate a second pickup or delivery.

A wrong original that has already been exported must be retired through `VOID` plus a replacement, not “corrected” by forcing dispatch of known-wrong data. A terminal ID is never reopened.

### 5.7 Time, units, and validation

- Wire timestamps are ISO 8601 UTC. Calendar dates such as `pickup_date` and `delivery_date` are evaluated in `America/New_York`.
- `temperature_c` is degrees Celsius to one decimal.
- `crate_count` is an integer; `crate_ids` contains exactly that many unique IDs.
- `climate_control_required` is boolean.
- `delivered_at` is null until delivery; `condition_on_arrival` is null until delivery.
- No shipment confirmation is exported without an event-appropriate temperature reading and the required custody evidence.
- Future-dated requests remain scheduled, not executed. The operator must not record pickup or delivery before the simulated current time, and must not invent clock skew or tolerance to process a future example early.
- A shipment’s event dates should match the request’s `pickup_date` and `delivery_date`; a different calendar date is a discrepancy requiring correction before export. This is a local validation choice, not a shared wire rule.

### 5.8 Source adaptations, unknowns, and contract notes

No material conflict was found between the shared contract and the public source. The following are deliberate adaptations:

- Arta documents shipment statuses `pending`, `confirmed`, `collected`, `in_transit`, `completed`, and `cancelled`; the shared Crateway wire is fixed at `PICKED_UP`, `DELIVERED`, and `VOID`. The source statuses must not leak into the wire.
- Arta documents timestamps as “NaiveDatetime-formatted” with microsecond precision; Crateway uses the shared ISO 8601 UTC format.
- Arta uses a UUID `id` plus a `shortcode`; Crateway uses its own business ID such as `SHIP-2026-0009`.
- Arta’s documented Shipment object has no `temperature_c` or `condition_on_arrival`; both are Crateway-local extensions.
- Arta’s `POST /shipments` requires a prior `quote_id`; Crateway does not quote or book through Arta. It receives Harborlight’s transport request.
- Arta describes condition checks at origin and destination as services when transit insurance is booked; Crateway reduces the destination observation to a three-value enum. The source does not define that enum.
- The shared contract does not define customs brokerage, returns, or multiple shipments per transport request; those are outside this environment. The Arta shipment object’s customs fields are not used.

Unknowns: Arta publishes no explicit API version identifier; no full shipment JSON example was published on the pages consulted, only the field schema. The exact geography and time zone of Kingsport are not supplied; the shared `America/New_York` date-evaluation rule and UTC wire timestamps are used. The shared contract leaves `condition_on_arrival` nullability at pickup unstated; the coherent reading is null until delivery.

## 6. Reference Data

### Shared reference records

| Kind | Code | Display / attributes | Needed by |
|---|---|---|---|
| Museum | `HM-US-001` | Harborlight Museum; borrower/insured museum | Request validation, shipment readback |
| Museum | `KM-GB-014` | Kingsport Museum; lender museum | Request validation |
| Site | `KM-LOADING-1` | Kingsport Museum loading dock; origin release point; appointment required | Pickup scheduling and custody |
| Site | `HM-GALLERY-2` | Harborlight Gallery 2; destination; appointment required; ground-floor accessible | Delivery scheduling and custody |
| Object | `OBJ-K-114` | Bronze sextant 1841 | Request/object validation |
| Object | `OBJ-K-118` | Whaling logbook 1837 | Request/object validation |
| Object | `OBJ-K-121` | Harbor chart 1852 | Request/object validation |

Crateway holds object IDs and display names only. It does not need `appraised_value_usd` or condition grades; those are required by the insurer and conservator, not by the carrier.

### Local resources and operating parameters

| Kind | Code | Attributes |
|---|---|---|
| Vehicle | `CRW-V01` | ClimateGuard 26 ft; climate-controlled; setpoint 20.0 °C; capacity 6 crates; active |
| Vehicle | `CRW-V02` | ClimateGuard 20 ft; climate-controlled; setpoint 20.0 °C; capacity 4 crates; active |
| Vehicle | `CRW-V03` | Dry van 24 ft; not climate-controlled; capacity 8 crates; active |
| Crate | `CRATE-8841` | Climate crate; interior 120 × 80 × 90 cm; max 150 kg; available |
| Crate | `CRATE-8842` | Climate crate; same class; available |
| Crate | `CRATE-8843` | Climate crate; same class; available |
| Crate | `CRATE-8850` | Climate crate; same class; spare/available |
| Courier | `M. Alvarez` | Lead art handler; active |
| Courier | `J. Okafor` | Driver; active |
| Courier | `L. Pratt` | Art handler; active |

Climate operating band: **18.0–22.0 °C** setpoint, with a **45–55% RH** target. This is a local operating parameter informed by museum guidance, not a shared wire rule; the wire carries only `temperature_c` and does not carry humidity. The Conservation Wiki records the long-standing 50% ±5 RH and 70 °F ±2 (21 °C) convention and the interim loan range of 45–55% RH and 59–77 °F ([Conservation Wiki, Environmental Guidelines](https://conservation-wiki.com/wiki/Environmental_Guidelines)). A reading such as 19.4 °C is within the local band.

Reference data is local and read-only through the public surface. It is not written by any peer handoff. The shared museum, site, and object rows are static identifiers; the fleet, crate, and courier rows are Crateway-owned operating resources. A future transport request may use `TR-2026-0022`-style values, but those are not reference rows until received through `import_transport_request`.

## 7. Response Examples

### 7.1 Verified Arta shipment-status metadata

`GET /metadata/shipment_statuses` returns a collection of status objects with `description`, `id`, and `name`. The published example is:

```json
[
  {
    "description": "A quote has been booked and is awaiting confirmation by an Arta logistics specialist",
    "id": "pending",
    "name": "Pending"
  }
]
```

Source: [Arta API Reference, Shipment Statuses](https://api-reference.arta.io/operation/operation-metadata-shipmentstatuses).

### 7.2 Verified Arta shipment resource shape

`POST /shipments` returns `201` with the created shipment; `GET /shipments/{shipment_id}` returns `200` with the same documented shape ([Create a Shipment](https://api-reference.arta.io/operation/operation-shipments-create); [Retrieve a Shipment](https://api-reference.arta.io/operation/operation-shipments-get)). Consequential documented fields:

| Field | Documented type | Notes |
|---|---|---|
| `id` | string(uuid) | Arta shipment ID |
| `shortcode` | string | Brief identifier |
| `status` | string | `pending`, `confirmed`, `collected`, `in_transit`, `completed`, `cancelled` |
| `created_at` | string(date-time) | Docs describe a naive datetime with microsecond precision |
| `updated_at` | string(date-time) | Same |
| `confirmed_at` | string(date-time) or null | Null until confirmed |
| `collected_at` | string(date-time) or null | Null until collected |
| `in_transit_at` | string(date-time) or null | Null until in transit |
| `completed_at` | string(date-time) or null | Null until completed |
| `cancelled_at` | string(date-time) or null | Null until cancelled |
| `origin` | object | Origin details |
| `destination` | object | Destination details |
| `schedule` | object | Shipment schedule |
| `packages` | array[object] | Package records |
| `tracking` | array[object] | Tracking details |
| `services` | array[object] | Booked services |
| `exceptions` | array[object] | Holds, delays, other interruptions |
| `object_count` | integer(int64) | Count of objects |
| `package_count` | integer(int64) | Count of packages |
| `public_reference` | string or null | Client-defined public name |
| `internal_reference` | string or null | Pass-through value |
| `shipping_notes` | string or null | Unstructured notes |
| `quote_type` | string | Quote-type ID |

The same response also documents `insurance_policy` (object or null), `total` and `total_currency` (strings; currency is ISO 4217), `payment_process`, `url`, `tags`, `customs_process` (`ddu`, `ddp`, or `ddp_optional`), `customs_end_use`, `eei_form_url`, `eei_form_status`, `emissions`, `emissions_unit`, `hosted_session_id`, and `log_request_id`. Those fields are not used by Crateway’s core workflow. No complete JSON example was published on the consulted pages, so no full example is reproduced here.

### 7.3 Verified list envelope and errors

`GET /shipments` returns `{ "items": [Shipment], "metadata": {...} }` and accepts `page`, `page_size` (documented maximum 50), `sort`, and `search` query parameters ([List Shipments](https://api-reference.arta.io/operation/operation-shipments-list)). Error responses for `400`, `404`, and `422` use an object body keyed `errors`; `403` is Forbidden. The source does not publish a detailed error example on these pages.

### 7.4 Crateway wire examples

Use the supplied `SHIP-2026-0009` example as the delivered v1 shape. A pickup-stage version uses the same fixed keys with `status: "PICKED_UP"`, `delivered_at: null`, and `condition_on_arrival: null`; a later delivery is the next version with `predecessor_version` equal to the pickup version. A same-ID correction increments the version and preserves the business ID; a void uses `status: "VOID"`; a replacement uses a new `shipment_id` at version 1 with `replaces_id` naming the terminal prior ID.

Do not seed `SHIP-2026-0009` or `TR-2026-0022`. Local list envelopes, IDs, and error bodies are left to Draft; they must not change the supplied wire keys, values, units, or version rules.