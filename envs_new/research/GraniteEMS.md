# GraniteEMS — Research Report

## 1. Direction

GraniteEMS is the single-operator ambulance operations workspace for Granite Ambulance Service in Granite County, Montana, during the 2026 wildfire season. It fills the EMS-side gap between Granite911’s dispatch request and GraniteHospital’s pre-arrival awareness: import a current dispatch, record the assigned unit’s response, and export, correct, cancel, or retire versioned pre-arrival notifications.

## 2. Overview

The signed-in operator is the Granite Ambulance Service operations supervisor. The operator imports dispatch requests addressed to `GCEMS`, assigns an active transport unit, records the unit’s response milestones, and sends a pre-arrival notification to Granite Regional Medical Center through the GraniteHospital handoff. The notification carries a pseudonymous patient reference, unit, acuity, ETA, arrival time, and status; it does not reserve a bed, assert hospital capacity, or create a capacity report.

The workflow is grounded in the NEMSIS national EMS data standard, release 3.5.1, and Montana DPHHS EMS and Trauma Systems’ time-sensitive illness and injury guidance. NEMSIS provides the semantics for destination pre-arrival alert/activation, initial patient acuity, and response-time milestones; Montana guidance identifies the time-sensitive conditions for which hospital pre-arrival alerts are appropriate. There is no verified public API contract for a Granite County CAD/ePCR vendor or for Granite Ambulance Service; the environment is a simulation adaptation, and the exact wire shape is fixed by the supplied ecosystem contract rather than a vendor endpoint.

Scope exclusions: GraniteEMS does not create incidents, dispatch fire or EMS units, manage fireground operations, assign road closures, open shelters, maintain hospital bed counts, or write hospital capacity reports. It holds only the dispatch requests sent to `GCEMS` and its own unit-response and pre-arrival records.

At the opening instant `2026-07-20T14:06:00Z`, GraniteEMS holds **no dispatch requests and no pre-arrival notifications**. `DR-2026-0143` is an illustrative future dispatch at `14:07:00Z`; it must not be seeded. `DR-2026-0142` is addressed to `GNFD` and is outside GraniteEMS’s scope.

## 3. Entities

### ReceivedDispatchRequest

The immutable receipt of a dispatch wire produced by Granite911. GraniteEMS is a recipient, not the author. Every accepted version is retained; the highest `dispatch_version` under a `dispatch_id` is that ID’s current version, subject to the reissue predecessor rule in State & Rules.

Wire fields:

| Field | Type / constraint |
|---|---|
| `dispatch_id` | String business identity. |
| `dispatch_version` | Integer, starts at 1. |
| `supersedes_dispatch_id` | String or null; null for an ordinary same-ID correction. |
| `supersedes_version` | Integer or null. |
| `incident_id` | String; Granite911’s incident business identity. |
| `agency_id` | `GCEMS` for this environment. |
| `incident_type` | `WILDLAND_FIRE`, `STRUCTURE_FIRE`, `MEDICAL`, `MEDICAL_STANDBY`, `HAZMAT`, or `OTHER`. |
| `priority` | `IMMEDIATE`, `PRIORITY`, or `ROUTINE`. |
| `location` | String. |
| `latitude`, `longitude` | WGS84 decimal degrees. |
| `reported_at` | ISO 8601 UTC timestamp. |
| `units_requested` | Non-negative integer. |
| `status` | `DISPATCHED`, `CANCELLED`, or `CLOSED`. |

`dispatch_id` fixes `incident_id`, `agency_id`, `reported_at`, `location`, and `incident_type`. The supplied policy does **not** list latitude/longitude as fixed identity fields; do not extend the fixed-field list beyond the contract. Local receipt time, current-version marker, and delivery/audit metadata stay outside the wire.

A dispatch can authorize zero or more unit responses, but the number of active responses must not exceed `units_requested`. GraniteEMS does not own or mutate the incident.

### UnitResponse

A local, non-wire record of Granite Ambulance Service’s response to one current dispatch. It is the operational evidence from which a pre-arrival notification is prepared.

Consequential fields:

| Field | Type / meaning |
|---|---|
| `response_id` | Local identifier; not a wire value. |
| `dispatch_id` | The authorizing dispatch. |
| `dispatch_version_at_assignment` | Version current when the response was opened; local audit. |
| `incident_id` | Copied from the dispatch for readback and notification linkage. |
| `transport_unit_id` | Active EMS unit, e.g. `MEDIC-12`. |
| `patient_reference` | Nullable until a pseudonymous hospital-local reference is available; opaque, not a shared patient ID. |
| `acuity` | Nullable until patient assessment; `RED`, `YELLOW`, or `GREEN`. |
| `destination_facility_id` | `GRMC`; local destination. The pre-arrival wire has no facility field. |
| `eta_minutes` | Nullable integer minutes; null means unknown. |
| `arrival_time` | Nullable until the crew declares a clock-time arrival; ISO 8601 UTC. |
| `unit_notified_at` | Nullable ISO 8601 UTC. |
| `en_route_at` | Nullable ISO 8601 UTC. |
| `on_scene_at` | Nullable ISO 8601 UTC. |
| `left_scene_at` | Nullable ISO 8601 UTC. |
| `destination_at` | Nullable ISO 8601 UTC; physical arrival at GRMC. |
| `response_state` | Local workflow state, e.g. assigned, en route, on scene, transporting, at destination, cancelled. Draft may choose the local vocabulary. |

A `UnitResponse` is not visible to GraniteHospital. Only the exported pre-arrival wire is. The local response may be edited or cancelled before export without creating a wire record.

### PrearrivalNotification

The outbound versioned wire produced by GraniteEMS and sent to GraniteHospital. Every sent version is retained verbatim.

Wire fields:

| Field | Type / constraint |
|---|---|
| `prearrival_id` | String business identity. |
| `notification_version` | Integer, starts at 1. |
| `supersedes_prearrival_id` | String or null. |
| `supersedes_version` | Integer or null. |
| `incident_id` | String. |
| `patient_reference` | String; hospital-local pseudonymous reference, not a shared patient ID. |
| `transport_unit_id` | String. |
| `acuity` | `RED`, `YELLOW`, or `GREEN`. |
| `eta_minutes` | Integer minutes or null; null means unknown. |
| `arrival_time` | ISO 8601 UTC timestamp. |
| `status` | `EN_ROUTE`, `ARRIVED`, `CANCELLED`, or `RETIRED`. |

`prearrival_id` fixes `incident_id`, `patient_reference`, and `transport_unit_id`. `arrival_time` is treated by the supplied version policy as fixed under the ID. The pre-arrival wire does **not** carry `dispatch_id`, `facility_id`, `incident_type`, `priority`, `location`, `units_requested`, bed counts, or capacity data; do not add those fields.

The pre-arrival notification is not evidence of hospital custody and does not reserve a bed. Hospital custody begins at physical arrival.

### TransportUnit

A reference record for an active Granite Ambulance Service transport unit. It supplies a valid `transport_unit_id` for unit-response assignment and the pre-arrival wire. It is reference data, not an operational dispatch or status record.

## 4. Tools

The names below are proposed workflow capabilities; only the two declared handoff operations, `import_dispatch_request` and `export_prearrival_notification`, have externally fixed names.

### `import_dispatch_request`

Declared Granite911 → GraniteEMS receiver. It accepts the complete dispatch wire defined in ReceivedDispatchRequest.

Operation-specific behavior:

- Stores the exact wire values and retains every accepted version.
- Accepts only dispatch requests addressed to `GCEMS` for Granite County incidents within the declared producer scope. A dispatch for another agency or outside scope is refused without writing.
- Accepts a same-ID correction only when it is a complete wire with incremented `dispatch_version` and null `supersedes_dispatch_id`/`supersedes_version`.
- Accepts a reissue at version 1 only when its `supersedes_dispatch_id` and `supersedes_version` match the highest version GraniteEMS holds for the predecessor. If the predecessor is absent or does not match, the import is refused without writing and the missing predecessor must be obtained through the same Granite911 handoff.
- An exact duplicate import returns a native error without any write. A same-ID/same-version wire with different content is likewise refused rather than silently replacing the stored version.
- Importing a dispatch does not imply unit arrival, patient contact, or acceptance of transport.

### `list_dispatch_requests`

Readback and discovery. Looks up by `dispatch_id`, `incident_id`, `agency_id`, or `status`, with an option to include every version. Returns the retained wire values, version history, and which version is current under the contract. Local pagination and envelope shape are left to Draft.

### `list_reference_data`

Returns the active transport-unit catalog and the closed acuity/status vocabularies needed for assignment and export. This is the discovery path for a valid `transport_unit_id` and the allowed wire values.

### `record_unit_response`

Creates or advances a local UnitResponse. Inputs include `dispatch_id`, `transport_unit_id`, and the response event or milestone being recorded, with optional `patient_reference`, `acuity`, `eta_minutes`, and `arrival_time`.

Preconditions and effects:

- The current received dispatch must be `DISPATCHED`. A current `CANCELLED` or `CLOSED` dispatch does not authorize a new response.
- The unit must be active and the active response count must not exceed `units_requested`.
- A unit may be recorded en route, on scene, transporting, and at destination; the local timeline must not move backward.
- `patient_reference` and `acuity` may remain null before patient contact but are required before a pre-arrival export.
- The operation writes only local GraniteEMS records. It does not send anything to GraniteHospital or change the dispatch.

### `cancel_unit_response`

Cancels a local unit response that will not transport a patient. It does not cancel the Granite911 dispatch and does not cancel a pre-arrival wire. If an `EN_ROUTE` pre-arrival notification already exists, the operator must separately export its `CANCELLED` version. A response that has already reached destination cannot be cancelled locally as if transport never occurred.

### `export_prearrival_notification`

Declared GraniteEMS → GraniteHospital producer. It creates the first `prearrival_id` at `notification_version` 1 and sends the complete wire defined in PrearrivalNotification, or retransmits an exact stored version when a recipient is missing a predecessor.

Preconditions:

- The authorizing dispatch is current and `DISPATCHED`.
- A current UnitResponse exists for an active `transport_unit_id`, with `patient_reference`, `acuity`, and `arrival_time` populated, and the patient is being transported to `GRMC`.
- The initial notification is `EN_ROUTE` and is exported before physical arrival. An initial `ARRIVED` notification is not a pre-arrival alert.
- `eta_minutes` may be null when unknown; do not derive it from `arrival_time`.
- The export does not reserve a bed, create a capacity report, or make any claim about hospital capacity.

An exact retransmission keeps the same `prearrival_id` and `notification_version`; it does not create a new business version.

### `correct_prearrival_notification`

Exports a same-ID correction. It increments `notification_version`, resends the complete current wire, and leaves `supersedes_prearrival_id` and `supersedes_version` null.

Permitted same-ID changes include `acuity`, `eta_minutes`, and `status` within the lifecycle. The fixed identity fields and `arrival_time` must not change under the same ID. A correction may record `ARRIVED` after physical arrival; that status does not create hospital custody or a bed reservation. `CANCELLED` and `RETIRED` are terminal notification statuses for this workflow.

### `cancel_prearrival_notification`

Exports a same-ID correction with `status` `CANCELLED`, incrementing `notification_version`. It is used when the notified transport will not arrive, including cancellation of the underlying dispatch before destination. If the patient has already physically arrived, cancellation is refused; the notification should reflect the actual arrival instead. Cancellation is a wire correction, not a hospital capacity action.

### `retire_and_reissue_prearrival_notification`

Creates a new `prearrival_id` at version 1 for a fixed-field error: a wrong `incident_id`, `patient_reference`, or `transport_unit_id`, or a fixed `arrival_time` that is known to be wrong. The new wire names the prior ID and prior current version in `supersedes_prearrival_id` and `supersedes_version`. The prior record is not edited in place and does not become current again. The predecessor must be the recipient’s current version; otherwise the reissue is refused and the predecessor must be retransmitted through the same handoff.

The exact sequencing of a prior `RETIRED` status versus direct supersession is left to Draft, provided the new reissue meets the predecessor rule and the prior wire is never rewritten.

### `list_prearrival_notifications`

Readback by `prearrival_id`, `incident_id`, `patient_reference`, `transport_unit_id`, or `status`, with an option to include every version. Returns all retained wire values, the current version under each ID, and the supersession lineage. Local JSON envelopes are left to Draft.

## 5. State & Rules

### Opening and scope

- Current time is exactly `2026-07-20T14:06:00Z` (`08:06` America/Denver on July 20, 2026).
- No dispatch request addressed to `GCEMS` exists. No unit response or pre-arrival notification exists.
- `DR-2026-0143` is a future illustrative dispatch at `14:07:00Z`; it becomes a record only after Granite911 exports it and GraniteEMS imports it. It must not be seeded as an opening record.
- `DR-2026-0142` is addressed to `GNFD` and is outside GraniteEMS’s scope. GraniteEMS must not display or import it merely because it exists in the ecosystem.
- The transport-unit catalog and the acuity/status reference values exist at opening. No operational wire is implied by those reference rows.

### Currentness and receipt

- Every accepted version is retained. Within one `dispatch_id`, the highest `dispatch_version` is current, regardless of arrival order or equal timestamps. A replaced record never becomes current again by arriving last.
- Same-ID corrections increment the version, resend the complete current wire, and carry null supersedes fields.
- A reissue uses a new ID at version 1 and names the prior ID and prior version in the supersedes fields. It becomes current only when the named predecessor matches GraniteEMS’s highest held version. If it does not, the import is refused without writing; recovery is retransmission of the exact predecessor through the Granite911 handoff.
- An exact duplicate import returns a native error without any write.
- GraniteEMS does not infer unseen Granite911 state. A dispatch wire is the only authority for dispatch status; the absence of a later wire is not evidence of cancellation or closure.

### Authorization to respond

- A current `DISPATCHED` dispatch authorizes GraniteEMS to respond. It does not establish that a unit arrived, that a patient was found, or that transport occurred.
- A current `CANCELLED` or `CLOSED` dispatch prevents a new unit response or a new pre-arrival notification.
- If a dispatch becomes `CANCELLED` or `CLOSED` after a unit response has begun but before destination arrival, the local response is cancelled. If an `EN_ROUTE` pre-arrival notification was already sent, its `CANCELLED` version must be exported through the declared handoff.
- If the patient has already physically arrived, a later dispatch closure does not retroactively cancel the pre-arrival notification. The notification may reflect `ARRIVED`.
- A dispatch correction that keeps the current status `DISPATCHED` does not by itself invalidate an existing response. GraniteEMS does not create a local rule that a priority or units correction automatically cancels assigned units.

### Pre-arrival timing, condition, and acuity

- NEMSIS defines the destination team pre-arrival alert or activation as an alert made to the destination healthcare facility team before the EMS unit arrives with the patient. The date/time element is the time EMS alerted, notified, or activated the destination team before arrival. See [NEMSIS eDisposition.HospitalTeamActivationGroup](https://nemsis.org/media/nemsis_v3/release-3.4.0/DataDictionary/APIs/EMSFrameDoc/schemas/eDisposition_v3_xsd/elements/eDisposition.HospitalTeamActivationGroup.html).
- The initial GraniteEMS notification is therefore `EN_ROUTE`; it must be exported before `destination_at`/physical arrival. `ARRIVED` is a later status correction reflecting custody, not a pre-arrival alert.
- Montana DPHHS’s TSII hospital-activation guidance identifies the relevant population as any patient with suspected severe trauma, stroke, STEMI, cardiac arrest, obstetrics, or sepsis being transported to a hospital ([Montana DPHHS TSII Hospital Activations/Pre-Arrival Alerts](https://dphhs.mt.gov/assets/publichealth/EMSTS/EMS/TSII_Alerts_to_Hospital.pdf)). The shared wire has no condition or activation-type field, so this list is practice guidance, not a closed simulator eligibility enum. Do not invent a missing diagnosis field or derive eligibility from an absent value.
- Acuity is the patient’s initial acuity at scene, not the dispatch priority. NEMSIS uses Critical (Red), Emergent (Yellow), Lower Acuity (Green), and Dead without Resuscitation Efforts (Black); the shared contract fixes this environment to `RED`, `YELLOW`, and `GREEN`, so the Black value is not used here. See [NEMSIS eSituation.13](https://nemsis.org/media/nemsis_v3/release-3.3.4/DataDictionary/APIs/EMSFrameDoc/schemas/eSituation_v3_xsd/elements/eSituation.13.html).
- Do not map `IMMEDIATE` to `RED`, `PRIORITY` to `YELLOW`, or `ROUTINE` to `GREEN`. Dispatch priority and patient acuity are separate recorded facts.
- `patient_reference` is an opaque hospital-local pseudonym. It is not a shared patient identifier and must not be used to merge unrelated incidents or to infer a hospital bed assignment.

### Notification versioning and correction

- `prearrival_id` fixes `incident_id`, `patient_reference`, and `transport_unit_id`.
- A same-ID correction may change non-fixed values such as `acuity`, `eta_minutes`, and `status`; it increments `notification_version`, sends the complete current wire, and leaves supersedes fields null.
- A wrong incident, patient reference, or transport unit is an identity error. It must be retired/reissued under a new `prearrival_id` at version 1 naming the prior ID and version, not edited under the same ID.
- A sent `arrival_time` is fixed under the ID by the supplied policy. A mistaken fixed `arrival_time` is also a retire-and-reissue case, not a same-ID edit.
- `CANCELLED` means the notified transport will not arrive. `RETIRED` means the notification is withdrawn or replaced, generally for a corrected reissue. `ARRIVED` means physical arrival at the destination. Do not use `CANCELLED` for a patient who has already arrived.
- A pre-arrival record that was never sent has no wire existence. Correct or discard the local response; do not create a version history for an unsent draft.
- Correction and cancellation are promised only through the declared GraniteEMS → GraniteHospital handoff. No other recipient or channel receives them.

### Time and value rules

- All wire timestamps are ISO 8601 UTC. Calendar dates and operational periods are evaluated in `America/Denver`; the 2026 wildfire season is May 1–October 31, 2026.
- Local response milestones should follow NEMSIS event semantics: unit notified by dispatch, unit en route when the vehicle starts moving, unit arrived on scene when the vehicle stops at scene, unit left scene, and patient arrived at destination. See [NEMSIS eTimes.05](https://nemsis.org/media/nemsis_v3/release-3.4.0/DataDictionary/APIs/EMSFrameDoc/schemas/eTimes_v3_xsd/elements/eTimes.05.html), [eTimes.06](https://nemsis.org/media/nemsis_v3/release-3.4.0/DataDictionary/APIs/EMSFrameDoc/schemas/eTimes_v3_xsd/elements/eTimes.06.html), and the NEMSIS/NASEMSO time-interval definitions for `eTimes.09`–`eTimes.11` ([NASEMSO EMS Time Duration Definitions](https://nemsis.org/wp-content/uploads/2024/06/NASEMSO_EMS_Time_Duration_Definitions-6-18-24.pdf)).
- Do not allow the local response timeline to move backward: en route cannot precede notification, on scene cannot precede en route, departure cannot precede arrival on scene, and destination arrival cannot precede departure.
- `eta_minutes` is an integer number of minutes and may be null when unknown. Do not compute it from `arrival_time` or reject a notification solely because the two values appear inconsistent.
- `arrival_time` is a required clock-time value for an initial export under the supplied wire shape; the brief does not define a null rule for it. Preserve it as fixed under `prearrival_id`.
- `eta_minutes` is an estimate, not a guarantee of arrival. It does not reserve a bed and does not establish capacity.
- There is a semantic tension in the supplied facts: the illustrative `EN_ROUTE` pre-arrival wire contains a non-null future `arrival_time`, while the version policy calls `arrival_time` an actual timestamp fixed under the ID. This does not require a contract conflict, but Draft must not treat a non-null `arrival_time` alone as proof of physical custody. Physical arrival is represented by `ARRIVED` plus the local `destination_at`; a genuinely mistaken fixed `arrival_time` follows retire-and-reissue.

### Unknowns and source limitations

- No public API specification or vendor response envelope exists for GraniteEMS. NEMSIS is a data-element standard, not a REST contract for Granite County. Local list/readback/pagination/error JSON is a Draft decision.
- The allocation path for `patient_reference` is not defined by the supplied handoff. Treat it as an operator-entered opaque value; do not require GraniteHospital to expose a patient lookup.
- The Montana condition list is guidance, not a closed catalog. The shared wire lacks a condition field, so no local eligibility rule should pretend to reproduce the list exactly.

## 6. Reference Data

### Transport units — simulation-local

| `unit_id` | Active |
|---|---|
| `MEDIC-12` | true |
| `MEDIC-7` | true |
| `MEDIC-3` | true |

These are scenario reference rows, not vendor data. `MEDIC-12` matches the illustrative pre-arrival wire. The catalog supplies valid `transport_unit_id` values; it does not imply any unit is currently available or assigned.

### Patient acuity — source-grounded subset

| Wire value | NEMSIS code and label |
|---|---|
| `RED` | `2813001` Critical (Red) |
| `YELLOW` | `2813003` Emergent (Yellow) |
| `GREEN` | `2813005` Lower Acuity (Green) |

NEMSIS also defines `2813007` Dead without Resuscitation Efforts (Black), but the shared contract fixes this environment to three values. The subset is a local adaptation, not a claim that NEMSIS has only three acuities.

### Status catalogs

| Catalog | Values |
|---|---|
| Dispatch status | `DISPATCHED`, `CANCELLED`, `CLOSED` |
| Pre-arrival status | `EN_ROUTE`, `ARRIVED`, `CANCELLED`, `RETIRED` |

### Agencies and facility

| ID | Name | Role |
|---|---|---|
| `GCEMS` | Granite Ambulance Service | Producing agency; valid `agency_id` for GraniteEMS dispatch imports. |
| `GRMC` | Granite Regional Medical Center | Receiving hospital and implied destination of the GraniteHospital handoff; not a wire field. |

Incident IDs, dispatch IDs, patient references, and unit-response IDs are operational values, not reference rows. `INC-2026-0087` is not a shared reference row and must not be treated as one.

## 7. Response Examples

No verified GraniteEMS API response, pagination envelope, or vendor error body exists. The following are verified NEMSIS element shapes that inform the workflow; they are not GraniteEMS wire responses.

| NEMSIS element | Documented meaning / shape | Consequence |
|---|---|---|
| `eDisposition.24` | Destination Team Pre-Arrival Alert or Activation. Closed values include `4224001` No and Yes values for adult trauma, cardiac arrest, obstetrics, other, pediatric trauma, STEMI, stroke, and general trauma. | Confirms the alert is made before arrival. The GraniteEMS wire has no activation-type field; do not add one. |
| `eDisposition.25` | Date/time EMS alerted, notified, or activated the destination facility before arrival. NEMSIS dateTime with timezone; nillable with `NV` values. | Supports the pre-arrival timing rule, but the shared wire uses `arrival_time`, not `eDisposition.25`. |
| `eSituation.13` | Initial Patient Acuity upon EMS arrival at the scene. Values `2813001` Critical (Red), `2813003` Emergent (Yellow), `2813005` Lower Acuity (Green), `2813007` Dead without Resuscitation Efforts (Black). | GraniteEMS uses only `RED`, `YELLOW`, and `GREEN` as fixed by the shared contract. |
| `eTimes.05` | Unit En Route: time the vehicle started moving. | Maps to local `en_route_at`. |
| `eTimes.06` | Unit Arrived on Scene: time the vehicle stopped moving at scene. | Maps to local `on_scene_at`. |
| `eTimes.09` | Unit Left Scene. | Maps to local `left_scene_at`. |
| `eTimes.11` | Patient Arrived at Destination. | Maps to local `destination_at`; physical hospital custody begins here, not at notification. |

The exact GraniteEMS → GraniteHospital pre-arrival payload is fixed by the supplied ecosystem contract; refer to the supplied `PA-2026-0221` illustrative payload rather than copying or replacing it. It is a future example, not an opening record. At `2026-07-20T14:06:00Z` no pre-arrival notification exists.

Local readback JSON, list pagination, and native duplicate/predecessor errors are left to Draft. Do not invent a vendor-style response envelope for an API that has not been verified.