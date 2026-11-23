## 1. Direction

**BlueRiverCourier** is the dispatch-and-custody console for Blue River Courier (CRL-032) in Larkspur, Indiana. It fills the physical-delivery gap between Larkspur Community Pharmacy’s versioned delivery requests and the patient’s door: route/driver/vehicle assignment, pickup and delivery custody, and versioned delivery confirmations carrying signature and exception evidence.

## 2. Overview

A signed-in dispatch supervisor at CRL-032 imports versioned delivery requests for PHM-014, assigns a route, driver and vehicle, records pickup at the pharmacy and delivery or exception at the patient, and exports versioned delivery confirmations. The courier owns physical delivery only; it does not own prescriptions, benefit decisions, wholesale fulfillment, pharmacy receipt or payment.

No public **BlueRiverCourier** API specification exists. This report uses **Onfleet API v2** only as source evidence for courier task lifecycle, assignment and proof-of-delivery semantics; it is not a substitute product contract. The exact wire fields, version identity, nullability and correction rules come from the supplied LarkspurRxNetwork contract. Local driver, vehicle, route and custody records are simulator adaptations.

At opening, only CRL-032 reference data exist. There is no delivery request, dispatch assignment, pickup custody record or delivery confirmation. The shared prescription `RX-2026-004182` is in Larkspur Community Pharmacy’s inbox, not the courier’s, and does not imply that a delivery request exists. The shared `DEL-2026-00614` and confirmation examples are illustrative and must not be seeded as historical events.

Scope exclusions: no prescription editing, no benefit adjudication, no wholesale shipment receipt, no pharmacy receipt, no payment, and no cross-system login or shared internal ID space. Peer records enter only through the declared import tool.

## 3. Entities

### DeliveryRequest (received peer record)

The pharmacy-owned, versioned request for one physical delivery. The courier stores every received version verbatim and never edits pharmacy fields.

| Field | Type / rule |
|---|---|
| `delivery_id` | string; stable business identity across request versions |
| `request_version` | integer ≥ 1 |
| `supersedes_version` | integer or null; null only for version 1; for later versions it must equal the prior current `request_version` |
| `pharmacy_id` | string; must be `PHM-014` |
| `patient_id` | pseudonymous string; not a name or birth date |
| `prescription_id` | string; the dispensed prescription cited by the pharmacy |
| `prescription_version` | integer ≥ 1 |
| `package_count` | integer ≥ 1; number of packages in the delivery, not a partial-fill quantity |
| `temperature_control` | closed enum: `AMBIENT`, `REFRIGERATED`, `FROZEN` |
| `delivery_address_id` | string; e.g. `ADDR-008431-01` |
| `delivery_address_line1`, `delivery_city`, `delivery_state`, `delivery_postal_code` | strings; the wire address lines are authoritative for the delivery; the address ID is a key, not permission to substitute a different address |
| `delivery_instructions` | string or null; null means no instruction |
| `requested_window_start`, `requested_window_end` | ISO 8601 UTC instants; start < end; local window boundaries are interpreted in `America/Indiana/Indianapolis` |
| `contact_phone` | string |
| `status` | `REQUESTED` or `CANCELLED`; `CANCELLED` is terminal |
| `notes` | string or null; null means no note |

Currentness is the highest `request_version` for that `delivery_id`. All older versions remain audit evidence. The courier receives no drug NDC, quantity, directions, refills, money or priority field in this wire; do not add them. The shared `priority` vocabulary belongs to other handoffs and is not present here.

Source mapping: Onfleet models a delivery as a task with destination, recipient, `completeAfter`/`completeBefore`, `pickupTask`, `quantity` and notes, and records completion events. The shared delivery request is a pharmacy-specific wire, not an Onfleet task payload. See [Onfleet Create task](https://docs.onfleet.com/reference/create-task).

### DispatchAssignment (local courier record)

Binds one current delivery request version to a route, driver, vehicle and optional stop sequence. It is local routing metadata and is never added to the delivery request or confirmation wire.

Suggested fields: `assignment_id` (local), `delivery_id`, `request_version`, `route_id`, `driver_id`, `vehicle_id`, `assigned_at` (UTC), `stop_sequence` (integer or null), `status` (`ASSIGNED`, `PICKED_UP`, `COMPLETED`, `CANCELLED`), `cancelled_at` (nullable), `cancel_reason` (nullable), `notes` (nullable).

Rules: only one active assignment per request version; a reassignment cancels the prior assignment before pickup; an assignment for a superseded or cancelled request version is not dispatchable. The courier may cancel its own assignment; it cannot cancel the pharmacy’s request.

### PickupCustody (local courier record)

Evidence that the courier took physical custody of the packages at PHM-014. The shared wire has no pickup timestamp, so this is a local custody record.

Suggested fields: `custody_id` (local), `delivery_id`, `request_version`, `assignment_id`, `picked_up_at` (UTC), `package_count` (integer), `temperature_at_pickup_c` (decimal °C or null; local optional reading), `status` (`RECORDED` or `VOIDED`), `recorded_at`, `voided_at` (nullable), `void_reason` (nullable), and a link to any superseded local custody record. Prior values remain audit evidence.

Rules: one current pickup custody record per delivery request version; pickup package count must equal the request’s `package_count`; pickup cannot precede the assignment or the current time; pickup at PHM-014 is the custody handoff from pharmacy to courier.

Source mapping: Onfleet supports `pickupTask` and task dependencies, and records `start`, `arrival` and `departure` events. BlueRiverCourier makes pickup custody explicit because the shared confirmation wire carries only delivery evidence. See [Onfleet Create task](https://docs.onfleet.com/reference/create-task) and [Onfleet Get single task](https://docs.onfleet.com/reference/get-single-task).

### DeliveryConfirmation (exported peer record)

The courier’s versioned evidence of delivery, exception or cancellation. It is keyed by `delivery_id` + `request_version` + `confirmation_version`.

| Field | Type / rule |
|---|---|
| `delivery_id` | string; same delivery as the request |
| `request_version` | integer; the exact request version this confirmation documents |
| `confirmation_version` | integer ≥ 1 |
| `supersedes_confirmation_version` | integer or null; null only for version 1; later versions name the prior current version |
| `pharmacy_id` | string; `PHM-014` |
| `patient_id` | pseudonymous string from the request |
| `status` | `DELIVERED`, `EXCEPTION` or `CANCELLED` |
| `delivered_at` | ISO 8601 UTC or null; required only for `DELIVERED`; null otherwise |
| `recipient_name` | string; the person or role accepting the package, not a patient identifier; non-empty for `DELIVERED`; may be empty for `EXCEPTION`/`CANCELLED` when no recipient was encountered |
| `signature_captured` | boolean; true only when a signature image or signature evidence was captured; false for contactless delivery, refusal, no-answer, damage or cancellation |
| `package_count` | integer; the request’s package count; partial delivery is not representable in this wire |
| `temperature_at_delivery_c` | decimal °C or null; null only when no temperature reading was taken |
| `exception_code` | null or one of `NO_ANSWER`, `REFUSED`, `DAMAGED`, `WRONG_ADDRESS` |
| `exception_note` | string or null; null when `DELIVERED`; non-empty explanation for `EXCEPTION`; required reason for `CANCELLED` |

Currentness is the highest `confirmation_version` for that exact `delivery_id` + `request_version`. A later request version does not re-key an earlier confirmation. The producing account is CRL-032, but the wire has no `courier_id` field; do not add one. The confirmation does not update the pharmacy’s request status, create payment, create pharmacy receipt or adjudicate a claim.

Status semantics:

- `DELIVERED`: physical delivery to the patient or authorized recipient at `delivered_at`; `exception_code` and `exception_note` null; `recipient_name` non-empty; `package_count` equals the request.
- `EXCEPTION`: attempted delivery failed; `delivered_at` null; one of the four exception codes; `exception_note` non-empty; `signature_captured` false.
- `CANCELLED`: terminal non-delivery outcome, either because the pharmacy cancelled after pickup or because the courier retires an erroneous confirmation; `delivered_at` null; `exception_code` null; `exception_note` gives the reason; `signature_captured` false. It does not cancel the pharmacy’s request record.

`recipient_name` is delivery evidence, not a patient master-data field. It may be a concierge, front-desk staff member or other person accepting the package; do not use it to infer or replace `patient_id`.

Source mapping: Onfleet’s `completionDetails` carries `success`, `failureReason`, `notes`, `time`, event timestamps and `signatureUploadId`; `state: 3` covers both successful and failed completions. Onfleet’s `signatureUploadId` is an image upload reference, while the shared wire carries only `signature_captured` boolean. See [Onfleet Get single task](https://docs.onfleet.com/reference/get-single-task) and [Onfleet Proof of Delivery Retrieval](https://docs.onfleet.com/reference/proof-of-delivery-retrieval).

### Reference and operational records

- **Driver**: `driver_id`, display name, `duty_status` (`ON_DUTY`/`OFF_DUTY`), active flag, optional phone. Local mutable reference; not a peer wire.
- **Vehicle**: `vehicle_id`, description, `temperature_capabilities` (set of `AMBIENT`, `REFRIGERATED`, `FROZEN`), active flag. Local mutable reference.
- **Route**: `route_id`, route name, service area, planned local date in `America/Indiana/Indianapolis`, active flag. Local mutable reference.
- **Courier account**: `CRL-032` Blue River Courier; producer identity for all exports. Not a wire field.

## 4. Tools

No BlueRiverCourier endpoint is verifiable. The following are required workflow capabilities; local tool names, signatures, defaults and response envelopes are left to Draft. The fixed wire keys and producing/receiving tools are those in the supplied contract.

### Source-shaped evidence used for the workflow

| Capability | Onfleet API v2 evidence |
|---|---|
| Request intake | Task fields: `destination`, `recipients`, `completeAfter`/`completeBefore`, `pickupTask`, `quantity`, `notes`, `requirements.signature` ([Create task](https://docs.onfleet.com/reference/create-task)) |
| Assignment | `POST /tasks/autoAssign` assigns tasks to available workers, with `mode` `distance` or `load`, optional teams, `maxAssignedTaskCount`, `considerDependencies` ([Automatically assign list of tasks](https://docs.onfleet.com/reference/automatically-assign-list-of-tasks)) |
| Pickup/delivery events | `pickupTask`, dependencies, and `completionDetails.events` with `start`, `arrival`, `departure` ([Get single task](https://docs.onfleet.com/reference/get-single-task)) |
| Completion outcome | `completionDetails.success`, `failureReason`, `notes`, `signatureUploadId`; `POST /tasks/{id}/complete` accepts `success` and optional `notes` ([Complete task](https://docs.onfleet.com/reference/complete-task)) |
| Proof of delivery | `signatureUploadId` resolves to a hosted signature image; `photoUploadId` similarly ([Proof of Delivery Retrieval](https://docs.onfleet.com/reference/proof-of-delivery-retrieval)) |
| Immutability | “Completed tasks cannot be updated in any way” ([Complete task](https://docs.onfleet.com/reference/complete-task)) |
| State | `0` unassigned, `1` assigned, `2` active, `3` completed, including successful and failed completions ([State](https://docs.onfleet.com/reference/state)) |

These are source semantics only. Onfleet does not expose `confirmation_version`, `supersedes_confirmation_version`, `temperature_at_delivery_c`, `package_count` as used here, or the fixed four-code exception enum. Those are LarkspurRxNetwork adaptations.

### Required capabilities

**Import delivery request.** Receive the exact shared wire from LarkspurCommunityPharmacy. Validate `pharmacy_id = PHM-014`, required fields, `request_version`/`supersedes_version` chain, closed enums, `package_count ≥ 1`, and `requested_window_start < requested_window_end`. A first version must have `supersedes_version: null`; a later version must name the prior current request version. Exact duplicate import returns a native error and performs no write. A lower or colliding version is refused. A later `CANCELLED` version is accepted and makes that request version non-dispatchable. The courier never edits the received fields.

**List/get delivery requests.** Readback by `delivery_id`, optional `request_version`, `status`, `patient_id`, and window range. Return every received version with all wire values, plus local `received_at` and an `is_current` flag. Onfleet’s list endpoint uses a `lastId` cursor and returns up to 64 tasks; a similar stable cursor is reasonable locally, but the exact pagination envelope is Draft’s choice ([List tasks](https://docs.onfleet.com/reference/list-tasks)).

**List reference data.** Return CRL-032 account, PHM-014 pickup location reference, drivers and duty status, vehicles and temperature capabilities, routes, temperature-control enum and exception-code enum. A separate `set_driver_duty_status` capability may change a driver between `ON_DUTY` and `OFF_DUTY`; it should refuse if the driver has an active assignment that has not been cancelled or completed.

**Assign dispatch.** Input a `delivery_id` and `request_version` that are current and `REQUESTED`, plus `route_id`, `driver_id`, `vehicle_id` and optional stop sequence. Refuse if the request is superseded, `CANCELLED`, already has an active assignment, the requested window has already ended at the current time, the route is inactive or does not cover the window’s local service date, the driver is `OFF_DUTY`, or the vehicle is inactive or lacks the request’s `temperature_control` capability. Effect: create a local `ASSIGNED` dispatch assignment. Assignment does not create pickup custody.

**Cancel/reassign dispatch.** Cancel a local assignment before pickup. Refuse after pickup custody exists; after pickup, use the delivery outcome/replacement path. Effect: assignment `CANCELLED`; the request remains `REQUESTED` and may be assigned again, unless the request itself is cancelled or superseded.

**Record pickup custody.** Preconditions: an `ASSIGNED` assignment, a current `REQUESTED` request version, `picked_up_at` at or after `assigned_at` and not in the future, and `package_count` equal to the request’s `package_count`. Effect: local `RECORDED` pickup custody at PHM-014; assignment becomes `PICKED_UP`. Refuse duplicate pickup for the same request version unless the prior custody is voided/corrected first.

**Correct/void pickup custody.** Correct mistaken pickup time, package count or optional temperature before a delivery confirmation is exported. Preserve the prior local value as audit evidence. After a confirmation is exported, a pickup correction that changes delivery evidence must be accompanied by a new confirmation version; do not silently rewrite the exported confirmation.

**Record delivery outcome.** Preconditions: current pickup custody for the exact request version; `delivered_at` at or after `picked_up_at` and not in the future. For `DELIVERED`: require `delivered_at`, non-empty `recipient_name`, `package_count` equal to the request, `exception_code` null, `exception_note` null, and boolean `signature_captured`. For `EXCEPTION`: require `delivered_at` null, one of `NO_ANSWER`, `REFUSED`, `DAMAGED`, `WRONG_ADDRESS`, non-empty `exception_note`, `signature_captured` false, and `package_count` equal to the request. For `REFRIGERATED` or `FROZEN`, require a numeric `temperature_at_delivery_c`; for `AMBIENT`, it may be null when no reading was taken. Effect: create an unsent delivery-confirmation draft, version 1 for that request version.

**Create confirmation correction/replacement.** Create a new unsent version from an exported confirmation. It must keep the same `delivery_id` and `request_version`; `confirmation_version` is the next highest for that exact request version; `supersedes_confirmation_version` names the prior current version. Correctable evidence includes `recipient_name`, `signature_captured`, `package_count`, `temperature_at_delivery_c`, `exception_code` and `exception_note`. If the prior current version is `DELIVERED`, the new version must preserve its `delivered_at`. If the prior version is `EXCEPTION` and the new version records a later successful delivery, the new `DELIVERED` version carries the actual later `delivered_at`; this is a replacement attempt, and the prior `EXCEPTION` remains audit evidence. `CANCELLED` is terminal for that confirmation chain.

**Prepare confirmation cancellation/void.** Create an unsent `CANCELLED` version with `delivered_at` null, `exception_code` null, `exception_note` containing the reason, and `signature_captured` false. Use it to retire an erroneous confirmation or to document a delivery cancelled after pickup and returned to the pharmacy. Refuse if the current version is already `CANCELLED`.

**Discard confirmation draft.** Discard an unsent draft only. No peer wire is produced. Exported versions are never edited or deleted.

**Export delivery confirmation.** Send the current unsent draft through the declared handoff and return the wire object directly (`payload_path` empty). Refuse if there is no unsent draft, if required fields are invalid, if the request version is not current and this would be the first confirmation for that version, or if the same confirmation version was already exported. A duplicate export returns a native error and performs no write. Export does not create pharmacy receipt, payment or a prescription/claim update.

**List/get delivery confirmations.** Readback by `delivery_id`, optional `request_version`, optional `confirmation_version`, `status`, and export time range. Return every version with all wire values, plus local `exported_at` and `is_current` for the exact request version. Readback must expose prior versions, not only the current one.

**List/get dispatch assignments and pickup custody.** Readback local assignment and custody history by `delivery_id` and `request_version`, including cancelled/voided records. Local IDs are not wire identities.

## 5. State & Rules

### 5.1 Wire preservation, versions and currentness

All received delivery-request values are preserved verbatim. All exported confirmation values are preserved as sent. A later version never edits or deletes an earlier version. The courier’s local routing, assignment, driver, vehicle and audit metadata stay outside the wire.

For a delivery request, `supersedes_version` is null only for version 1; for every later version it must equal the prior current `request_version`. Currentness is the highest `request_version` for that `delivery_id`. A request version with `status: CANCELLED` is terminal and is not dispatchable.

For a delivery confirmation, `supersedes_confirmation_version` is null only for version 1; for every later version it must equal the prior current `confirmation_version` for that exact `delivery_id` + `request_version`. Currentness is the highest `confirmation_version` for that exact request version. Recipients must apply the highest version; no peer silently assumes currentness.

An exact duplicate import of a delivery request or export of a confirmation returns a native error and performs no write. A successful no-op acknowledgment is not a refusal; do not model duplicate receipt as success.

### 5.2 Dispatch eligibility and assignment

A request version is dispatchable only when it is the current version, has `status: REQUESTED`, and its `requested_window_end` is still in the future at assignment time. A superseded or `CANCELLED` request version is not dispatchable. The requested window is a service target rather than a hard appointment: a delivery outside the window is recorded with its actual `delivered_at` and may be locally flagged, but only an already-ended window blocks a new assignment.

Assignment requires an active route covering the window’s local service date, an `ON_DUTY` driver, and an active vehicle whose `temperature_capabilities` include the request’s `temperature_control`. A refrigerated van may support `AMBIENT` and `REFRIGERATED`; an ambient vehicle supports `AMBIENT`; a freezer vehicle supports `FROZEN` and may support `REFRIGERATED`. Vehicle capability is local eligibility data, not a property of the pharmacy request; match it directly and do not infer it from a drug code, because the courier does not receive one.

Only one active assignment exists per request version. Reassignment requires cancelling the prior assignment before pickup. A later request version arriving before pickup supersedes the prior request; cancel the old assignment and assign the new current version. Do not pick up under a superseded version.

### 5.3 Pickup custody

Pickup requires an active assignment and a current `REQUESTED` request version. `picked_up_at` must be at or after `assigned_at` and not in the future. `package_count` must equal the request’s `package_count`. Pickup is the custody handoff from PHM-014 to CRL-032 and is recorded locally because the shared confirmation wire has no pickup timestamp.

A later request version arriving after pickup does not retroactively change the version that was picked up. The confirmation must cite the request version actually used. If the later version materially changes the patient or address, do not deliver to the wrong party; stop and use the terminal `CANCELLED` confirmation or the appropriate exception path, with a note, and return the packages to the pharmacy. This is a simulator policy for a real operational hazard, not an Onfleet API rule.

If the pharmacy cancels the request after pickup, the courier cannot “undeliver” the physical packages. Record a terminal `CANCELLED` confirmation with a non-null `exception_note` describing the cancellation and return to PHM-014, and retain local return custody evidence. Do not export a `DELIVERED` confirmation for a delivery that did not occur.

### 5.4 Delivery outcome and evidence

A delivery outcome requires current pickup custody for the exact request version. `delivered_at` must be at or after `picked_up_at` and not in the future.

`DELIVERED` requires `delivered_at`, non-empty `recipient_name`, `package_count` equal to the request, `exception_code: null`, `exception_note: null`, and a boolean `signature_captured`. `signature_captured: false` is allowed for contactless or concierge handoff; it is not a failure by itself. `signature_captured: true` means signature evidence was captured; the shared wire carries only the boolean, while any signature image or reference stays in local audit storage.

`EXCEPTION` requires `delivered_at: null`, one of the four fixed codes, a non-empty `exception_note`, `signature_captured: false`, and `package_count` equal to the request. Use `NO_ANSWER` when the recipient cannot be reached, `REFUSED` when the recipient declines the package, `DAMAGED` when the package is damaged, and `WRONG_ADDRESS` when the address or recipient is materially wrong. Do not invent additional exception codes.

For `REFRIGERATED` or `FROZEN`, require a numeric `temperature_at_delivery_c`; for `AMBIENT`, it may be null when no reading was taken. The wire does not define temperature acceptance ranges, and the courier does not adjudicate clinical suitability. A temperature outside the courier’s local SOP range is an operational escalation and note, not an automatic new exception code; do not map it to `DAMAGED` without evidence of damage. This is a simulator choice consistent with the courier’s limited role.

The requested window is not a substitute for actual event times. Record the actual `delivered_at`; do not backdate it into the window.

### 5.5 Confirmation versioning and corrections

The first confirmation for a request version is `confirmation_version: 1` with `supersedes_confirmation_version: null`. Every later version is a new record with the next highest version and `supersedes_confirmation_version` equal to the prior current version. Prior versions remain audit evidence and are never edited or deleted.

A correction keeps the same `delivery_id` and `request_version`; it never becomes a different delivery. If the prior current version is `DELIVERED`, the correction must preserve its original `delivered_at`. If the prior version is `EXCEPTION` and the new version records a later successful delivery, the new `DELIVERED` version carries the actual later `delivered_at`; the prior `EXCEPTION` remains audit evidence. This is the replacement path for an initial failed attempt, not a rewrite of the exception’s event time.

`CANCELLED` is terminal for that confirmation chain. A new delivery for the same request version after a terminal cancellation requires a new pharmacy delivery request version, not another confirmation version.

Correction coverage includes mistaken recipient name, signature flag, package count, temperature reading, exception code or exception note. A wrong driver, vehicle or route is corrected by cancelling/reassigning before pickup. A wrong pickup time or package count is corrected/voided before export; after export, a new confirmation version is required if the delivery evidence changes. A wrong `delivery_id`, `request_version`, `prescription_id` or `patient_id` is not a courier-correctable field: discard the unsent draft, do not export, and require the pharmacy to send a corrected request version. Do not silently rewrite a peer identity to make a draft exportable.

### 5.6 Time, units and non-effects

All wire timestamps are ISO 8601 UTC. Calendar dates, fill dates and local delivery-window boundaries use `America/Indiana/Indianapolis`; on 2026-08-03 that is EDT (UTC−4), so `2026-08-03T21:00:00Z` is 5:00 PM local. Package counts are integer counts. `temperature_at_delivery_c` is decimal degrees Celsius. The courier wire has no money fields, no `quantity_unit`, no `days_supply` and no `priority`; do not add them.

Importing a request does not create an assignment. Assigning does not create pickup. Pickup does not create delivery. Exporting `DELIVERED` does not create pharmacy receipt, payment or a claim decision. The courier owns physical custody only. A local change never silently updates a peer; only the declared export is visible to the pharmacy.

## 6. Reference Data

These are local reference/operational records, not wire payloads. Seed only these; do not seed delivery requests, assignments, pickup custody or confirmations.

| Table | Representative entries | Used by |
|---|---|---|
| Courier account | `CRL-032` Blue River Courier | Producer identity for every confirmation export |
| Pharmacy pickup reference | `PHM-014` Larkspur Community Pharmacy | Request/confirmation `pharmacy_id`; pickup custody location. No pharmacy street address is supplied; do not invent one |
| Delivery address | `ADDR-008431-01`, 1427 Wren Street, Larkspur, IN 46077 | Patient destination reference; wire address lines are authoritative |
| Temperature control | `AMBIENT`, `REFRIGERATED`, `FROZEN` | Vehicle capability matching; temperature-reading requirement |
| Exception codes | `NO_ANSWER`, `REFUSED`, `DAMAGED`, `WRONG_ADDRESS` | `EXCEPTION` confirmations only |
| Drivers | `DRV-01` M. Alvarez `ON_DUTY`; `DRV-02` J. Whitfield `ON_DUTY`; `DRV-03` S. Chen `OFF_DUTY` | Dispatch assignment, duty eligibility |
| Vehicles | `VEH-12` refrigerated van `[AMBIENT, REFRIGERATED]`; `VEH-08` ambient sedan `[AMBIENT]`; `VEH-21` freezer van `[FROZEN, REFRIGERATED]` | Dispatch assignment, temperature-capability check |
| Routes | `ROUTE-NORTH` North Larkspur / Wren Street; `ROUTE-SOUTH` South Larkspur | Dispatch assignment, local service date |

The delivery requests themselves are mutable peer-owned records; their only legitimate arrival/update path is the declared `import_delivery_request` tool. Later versions arrive through the same tool with the required predecessor. Drivers, vehicles and routes are local mutable reference data; `set_driver_duty_status` changes duty status, and other local reference changes are operator maintenance, not peer wires. The seed examples above are not a closed eligibility catalog; an inactive or off-duty resource is not assignable.

## 7. Response Examples

### Verified source shapes: Onfleet API v2

Completed task, abridged. `state: 3` covers successful and failed completions; `success` distinguishes them. `failureReason: "NONE"` appears on success. `signatureUploadId` may be null when no signature was collected.

```json
{
  "id": "qNMz6CKwQ*26FOslywsiQxhY",
  "state": 3,
  "pickupTask": false,
  "completionDetails": {
    "events": [
      {"name": "start", "time": 1455072035445},
      {"name": "arrival", "time": 1455152532564, "location": [-122.401521416785, 37.7762999215933]},
      {"name": "departure", "time": 1455072096121, "location": [-122.401357311869, 37.776509919239]}
    ],
    "failureReason": "NONE",
    "time": 1455152532732,
    "notes": "All went great, customer loves us.",
    "success": true,
    "signatureUploadId": "a49846b937eeab3cea248301",
    "firstLocation": [-122.401520936125, 37.7762955408506],
    "lastLocation": [-122.401521416785, 37.7762999215933]
  }
}
```

Incomplete task shape shows the same evidence fields nullable before completion: `completionDetails.time: null`, `signatureUploadId: null`, `failureReason: "NONE"`, empty `events` ([Get single task](https://docs.onfleet.com/reference/get-single-task)).

Force-complete behavior. The endpoint accepts `completionDetails.success` and optional `notes`; signature/photo are not supplied through this endpoint. Completed tasks are immutable afterward.

```http
POST /api/v2/tasks/{id}/complete
{"completionDetails":{"success":true}}

HTTP/1.1 200 OK
```

Documented consequence: “Completed tasks cannot be updated in any way” ([Complete task](https://docs.onfleet.com/reference/complete-task)).

Auto-assignment response maps task IDs to worker IDs; `assignedTasksCount` is the count. Options include `mode` (`distance`/`load`), optional teams, `maxAssignedTaskCount` and `considerDependencies` ([Automatically assign list of tasks](https://docs.onfleet.com/reference/automatically-assign-list-of-tasks)).

```json
{
  "assignedTasksCount": 3,
  "assignedTasks": {
    "7z784Upb0cdm8GqPzKLVAHSI": "GPOQQjU84QPN~fP*pbunT2CW",
    "PDQyZQvaudBN7pEhLcIndjPh": "GPOQQjU84QPN~fP*pbunT2CW",
    "3flkKAFPUiQuLl5ZZ*04v41i": "GPOQQjU84QPN~fP*pbunT2CW"
  }
}
```

Proof-of-delivery retrieval: when a signature was collected, `signatureUploadId` resolves to a hosted image such as `https://uploads.us.prod.onfleet.com/:signatureUploadId/282x.png`; a photo uses the analogous `photoUploadId` path ([Proof of Delivery Retrieval](https://docs.onfleet.com/reference/proof-of-delivery-retrieval)).

### BlueRiverCourier local shapes

There is no verified BlueRiverCourier public response envelope. The delivery request and delivery confirmation wire shapes are exactly those supplied in the shared contract; do not copy the illustrative `DEL-2026-00614` or its confirmation into opening fixtures. At opening, no delivery request or confirmation exists. Local assignment, pickup-custody, list, pagination and error envelopes are unverified simulator details left to Draft.

Onfleet does not provide `confirmation_version`, `supersedes_confirmation_version`, `temperature_at_delivery_c`, `package_count` as used here, or the fixed four-code exception enum. Onfleet’s failure reasons are organization-configurable completion reasons, not a public fixed enum; the shared contract fixes this environment’s four codes. Do not present the adaptation as an Onfleet API fact.