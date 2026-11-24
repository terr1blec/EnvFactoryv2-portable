## 1. Direction

KeystoneMachineWorks is the vendor-side account-and-dispatch console for Keystone Machine Works LLC, the machine-tool and field-service vendor serving FoundryWorks’ Saucon Mill. It fills the counterparty gap in the FoundryWorks ecosystem: the vendor’s own onboarding application, shipment confirmations, and field-service reports, which VendorGate, PurchasingDesk, and ShopOffice cannot author for it.

## 2. Overview

The signed-in operator is Keystone’s account-and-dispatch coordinator; the opening vendor application names **Marisol Vega** as the vendor contact. The operator maintains Keystone’s vendor-onboarding application to VendorGate, imports purchase orders and service requests from FoundryWorks, dispatches a technician, ship-confirms tooling and LOTO hardware, and exports service reports carrying technician, labor, parts, and next-service evidence. The reference semantics for field-service work orders, technicians, labor duration, and parts come from the Microsoft Dynamics 365 Field Service entity model; the console and wire are simulator-local adaptations, not D365 endpoints. The environment excludes FoundryWorks’ vendor approval, PO issuance, goods receipt, safety-exception decisions, and payment: Keystone only receives what FoundryWorks exports and can only send the three declared vendor wires. At the opening instant, Keystone holds sent **VOA-2026-0042 v1** and no purchase order, shipment, service request, service visit, or service report. The later PO, shipment, service-request, and service-report payloads in the shared contract are illustrative future records, not opening facts.

## 3. Entities

### 3.1 Vendor application (VOA)

Keystone’s own application to VendorGate for vendor onboarding. It is a versioned business record, not an approval; VendorGate owns the approval decision and the authorized-vendor notice. The opening record is exactly the supplied Keystone-to-VendorGate payload and carries no additional fields.

| Field | Type / constraint | Meaning |
|---|---|---|
| `application_id` | string | Business ID; stable across corrections. |
| `version` | positive integer | Highest version is current; all prior versions readable. |
| `supersedes_version` | integer or null | Null only on version 1; otherwise the immediately prior integer. |
| `vendor_id` | string | `VND-KEY-014`; subject key. |
| `vendor_name` | string | Exact legal name, `Keystone Machine Works LLC`. |
| `category` | string | `MACHINE_TOOL_SERVICE`. |
| `site_id` | string | `SITE-SAU-01`; subject key. |
| `submitted_at` | date-time | Timezone-aware instant at which this version was submitted. |
| `contact_name` | string | Vendor contact; opening value `Marisol Vega`. |
| `contact_email` | string | Email address; opening value `mvega@keystonemachine.example`. |
| `insurance_carrier` | string | Opening value `Harleysville Mutual`. |
| `insurance_expiry` | calendar date | `YYYY-MM-DD` in America/New_York; opening value `2027-01-31`. |
| `safety_program` | string | Opening value `OSHA_1910_147`; denotes the vendor’s hazardous-energy control program, not a certification. |
| `w9_received` | boolean | Not a string; opening value `true`. |
| `status` | enum | `SUBMITTED`, `CORRECTED`, `WITHDRAWN`. |

The VOA is a snapshot of the vendor profile at submission. Editing a local profile does not update VendorGate; a changed contact, insurance carrier, insurance expiry, safety program, or W-9 assertion must travel as a corrected VOA version. The application’s `SUBMITTED` status is not an approval and does not authorize the vendor to receive POs or perform service; only VendorGate’s VAP does, and Keystone does not receive the VAP or AVN.

### 3.2 Vendor profile (local reference)

Keystone’s local vendor identity and onboarding evidence: `VND-KEY-014`, legal name, `MACHINE_TOOL_SERVICE`, `SITE-SAU-01`, contact name/email, insurance carrier/expiry, safety-program code, and W-9 evidence. It is mutable local reference data, not a peer record. It pre-fills VOA drafts and shipment/service-report headers but never substitutes for a new VOA version. The W-9 is the IRS taxpayer-identification certification; the wire carries only the boolean assertion that Keystone has it, not the form itself ([IRS Form W-9](https://www.irs.gov/forms-pubs/about-form-w-9)). The safety-program code refers to the OSHA control-of-hazardous-energy standard, 29 CFR 1910.147 ([OSHA 1910.147](https://www.osha.gov/laws-regs/regulations/standardnumber/1910/1910.147)).

### 3.3 Purchase order (PO)

A peer-owned record received from PurchasingDesk. Keystone preserves every received version; it cannot edit or reissue a PO. A PO is a commercial commitment, not a receipt, and its existence does not by itself prove that FoundryWorks has taken custody.

| Field | Type / constraint | Meaning |
|---|---|---|
| `purchase_order_id` | string | Business ID. |
| `version` | positive integer | Highest version current. |
| `supersedes_version` | integer or null | Null only on version 1. |
| `request_id`, `request_version` | string, integer | Citation of ShopOffice’s purchase request; Keystone does not hold the request. |
| `vendor_id`, `vendor_name` | string | Must identify Keystone; do not accept another vendor’s PO. |
| `project_id` | string | Shared project code. |
| `ship_to_site_id` | string | Shared site code. |
| `line_description` | string | Free-text goods description. |
| `quantity` | decimal JSON number | Ordered quantity. |
| `unit` | `EA`, `SHEET`, `KIT`, or `LB` | Unit of measure. |
| `unit_price` | decimal JSON number, USD | Price per unit. |
| `amount` | decimal JSON number, USD | PO amount. |
| `currency` | `USD` | Currency. |
| `payment_terms` | string | Example `NET_30`; the brief does not define a closed vocabulary. |
| `promised_ship_date` | calendar date | America/New_York date. |
| `status` | enum | `ISSUED`, `CORRECTED`, `CANCELLED`, `CLOSED`. |
| `issued_at` | date-time | Timezone-aware instant. |

### 3.4 Shipment confirmation (SHIP)

Keystone’s own confirmation that goods have shipped against a specific PO version. It is not a delivery confirmation, receipt, or proof of FoundryWorks custody.

| Field | Type / constraint | Meaning |
|---|---|---|
| `shipment_id` | string | Business ID. |
| `version` | positive integer | Highest version current. |
| `supersedes_version` | integer or null | Null only on version 1. |
| `purchase_order_id`, `purchase_order_version` | string, integer | Exact PO version shipped against. |
| `vendor_id` | string | Keystone’s vendor ID. |
| `carrier` | string | Carrier name. |
| `tracking_number` | string or null | Null until assigned; never substitute an empty string or placeholder. |
| `shipped_at` | date-time | Timezone-aware instant. |
| `estimated_delivery` | calendar date | America/New_York date. |
| `package_count` | integer | Number of packages. |
| `total_weight_lb` | decimal JSON number | Total weight in pounds. |
| `quantity_shipped` | decimal JSON number | Quantity in this shipment. |
| `unit` | `EA`, `SHEET`, `KIT`, or `LB` | Must match the PO unit. |
| `status` | enum | `SHIPPED`, `CORRECTED`, `CANCELLED`. |

### 3.5 Service request (SR)

A peer-owned record received from ShopOffice. It requests service on a named asset and cites ShopOffice’s approval reference. It is not a safety exception, LOTO authorization, access permit, or general work authorization.

| Field | Type / constraint | Meaning |
|---|---|---|
| `service_request_id` | string | Business ID. |
| `version` | positive integer | Highest version current. |
| `supersedes_version` | integer or null | Null only on version 1. |
| `project_id`, `site_id` | string | Shared project/site codes. |
| `asset_id` | string | Received text such as `PRESS-BRAKE-03`; not a shared reference row and not a local asset master. |
| `vendor_id` | string | Must identify Keystone. |
| `approval_id`, `approval_version` | string, integer | Opaque citation of ShopOffice’s VAP; Keystone neither holds nor validates the VAP. |
| `problem_description` | string | Reported problem. |
| `requested_start`, `requested_end` | date-time | Requested service window; timezone-aware instants. |
| `priority` | string | Producer-supplied value such as `HIGH`; the brief does not define a closed vocabulary. |
| `status` | enum | `SUBMITTED`, `CORRECTED`, `CANCELLED`. |
| `submitted_at` | date-time | Timezone-aware instant. |

Keystone must not require `PRESS-BRAKE-03` to exist in shared reference data, must not create a reference row merely because the ID appears in a future wire, and must not treat the cited `approval_id` as a record it owns. The SR arrives only because ShopOffice sent it; Keystone cannot verify that the cited VAP is current.

### 3.6 Service visit (local dispatch)

Keystone’s local scheduling record, not a wire object. It links a service request version to a technician and a scheduled window, and supports arrival/completion evidence for the service report. It should retain at least: local visit identifier, `service_request_id` and `service_request_version`, `technician_id`, scheduled start/end instants, local status, and notes. Local status names such as scheduled, in progress, complete, and cancelled are simulator-local and must not be emitted on a wire.

### 3.7 Service report (SRP)

Keystone’s own field-service report exported to ShopOffice. It is evidence of work performed, labor, parts, and a recommended next-service date; it is not an invoice, payment demand, goods receipt, or safety authorization.

| Field | Type / constraint | Meaning |
|---|---|---|
| `service_report_id` | string | Business ID. |
| `version` | positive integer | Highest version current. |
| `supersedes_version` | integer or null | Null only on version 1. |
| `service_request_id`, `service_request_version` | string, integer | Exact service-request version that authorized the visit. |
| `asset_id` | string | Must match the cited service request’s asset. |
| `technician_name` | string | Name of the technician who performed the work. |
| `arrived_at`, `completed_at` | date-time | Timezone-aware instants; `completed_at` must not precede `arrived_at`. |
| `work_performed` | string | Narrative of the work. |
| `labor_hours` | decimal JSON number | Actual labor hours; not elapsed wall-clock time and not necessarily `completed_at - arrived_at`. |
| `parts_amount` | decimal JSON number, USD | Total parts/materials amount; not labor and not the PO amount. |
| `currency` | `USD` | Currency. |
| `status` | enum | `COMPLETE`, `CORRECTED`, `VOID`. |
| `next_service_due` | calendar date | America/New_York date; a technician recommendation, not an appointment. |

The wire deliberately separates `labor_hours` and `parts_amount`; it does not carry a labor rate, invoice total, parts line items, or a maintenance-plan ID. Those remain local or outside this wire.

### 3.8 Technician, carrier, and parts references

- **Technician**: local reference with a local ID, name, skills, and active flag. The wire carries only `technician_name`; the local visit retains the technician ID and assignment history. The later example uses **D. Okafor**; that is a representative local technician, not an opening wire record.
- **Carrier**: local reference with a local ID, carrier name, optional tracking format, and active flag. The later example uses **Lehigh Valley Freight**; the wire carries the carrier name chosen for the shipment.
- **Parts usage**: optional local lines with description, quantity, unit, unit cost, and extended cost. If kept, they must sum to `parts_amount`. The wire carries only the total; no parts catalog or line-item wire is required.

## 4. Tools

The only declared wire-producing operations for this member are the fixed **`submit_vendor_application`**, **`export_shipment_confirmation`**, and **`export_service_report`**. The only declared wire-receiving operations are the fixed **`import_purchase_order`** and **`import_service_request`**. Local draft, dispatch, preflight, and readback operations are necessary but their names, signatures, defaults, and envelopes are left to Draft.

### 4.1 Vendor onboarding

Provide a local draft/save capability for a VOA, a discard capability for an unsent draft, and the fixed `submit_vendor_application` export. A new application starts at version 1 with `supersedes_version: null` and `status: SUBMITTED`. A correction uses the same `application_id`, the next integer version, the immediately prior version in `supersedes_version`, and `status: CORRECTED`; it re-snapshots the vendor profile and uses the new submission instant. A withdrawal uses the same ID and a higher version with `status: WITHDRAWN`; it is terminal. If `vendor_id` or `site_id` changes, a new `application_id` is required and the old application must be terminally withdrawn.

Before export, local preflight should require an exact supported category, a valid site and vendor identity, an email-shaped contact, a calendar `insurance_expiry`, a boolean `w9_received`, and a recognized safety-program code. A `true` W-9 assertion should be backed by local evidence; an expired insurance date should block a new submission rather than be sent as known-wrong. These are simulator controls, not VendorGate’s decision rules. Keystone cannot approve itself, cannot create a VAP or AVN, and cannot infer approval from the absence of a rejection.

### 4.2 Purchase order and shipment

Provide `import_purchase_order` to accept a PO version addressed to Keystone, preserve every wire value, and expose the current and historical versions. The importer must accept every declared PO status, including `CANCELLED` and `CLOSED`, and must return a native duplicate error without a write when the exact same business ID, version, and values are imported again. It must not require Keystone to hold the referenced purchase request, and it must not rewrite a PO whose amount does not equal quantity times unit price; it may flag the arithmetic conflict locally for human review. A PO is not a receipt, and Keystone must not create a goods receipt or inbound-delivery notice.

Provide a local shipment draft, discard, correction, and cancellation capability, plus the fixed `export_shipment_confirmation`. A shipment must cite a current PO version for `VND-KEY-014`, use the PO’s unit, have a positive `quantity_shipped`, an integer `package_count`, a positive `total_weight_lb`, a `shipped_at` instant not before the PO’s `issued_at`, and a calendar `estimated_delivery`. `tracking_number` may be null until the carrier assigns it; a later `CORRECTED` version may supply it. Partial shipment is supported by the separate `quantity_shipped`; local preflight should prevent cumulative confirmed shipments from exceeding the current PO quantity unless a corrected PO increases it. A correction uses the same `shipment_id` and a higher version with `status: CORRECTED`. Changing `purchase_order_id` is a subject-key change: use a new `shipment_id` and terminally cancel the old shipment. `CANCELLED` is for a shipment that did not occur; do not use it to reverse goods that physically left. Shipment confirmation is not delivery or receipt, and there is no `DELIVERED` or `RECEIVED` status.

### 4.3 Service request and service report

Provide `import_service_request` to accept a service request version addressed to Keystone, preserve every wire value, and expose current and historical versions. Accept all declared SR statuses. Refuse an exact duplicate import without a write. Refuse an SR for a different vendor or a site Keystone does not serve. Preserve `asset_id`, `priority`, `approval_id`, and `approval_version` as received; do not require a local asset master and do not validate the VAP. A cancelled SR is terminal for new dispatch.

Provide local dispatch capabilities to create a visit against the current SR version, assign an active technician, schedule within the requested window where possible, record arrival and completion, and cancel a visit when the SR is cancelled or the work will not proceed. There is no service-acceptance or dispatch-confirmation wire to FoundryWorks; the only outbound service evidence is the service report.

Provide a local service-report draft, discard, correction, and void capability, plus the fixed `export_service_report`. A report may be exported only after a completed visit and must cite the exact SR version accepted for that visit, the same `asset_id`, a non-empty technician name, `arrived_at` and `completed_at` with completion not before arrival, a non-empty `work_performed`, non-negative decimal `labor_hours` and `parts_amount`, USD currency, and a calendar `next_service_due` on or after the America/New_York completion date. `labor_hours` is actual labor, supported by local time/booking evidence, and need not equal elapsed time. `parts_amount` is the total parts/materials evidence, not a labor charge, PO amount, or invoice total. `next_service_due` is a local maintenance recommendation; the later example’s six-month interval is a local policy, not a manufacturer or FoundryWorks rule.

A correction uses the same `service_report_id`, the next version, the prior version in `supersedes_version`, and `status: CORRECTED`. Correcting labor hours, parts amount, or work performed preserves the original `arrived_at` and `completed_at`; if an event time itself was wrong, the new version records the corrected instant and preserves the prior version. Changing `service_request_id` or `asset_id` is a subject-key change: use a new `service_report_id` and terminally `VOID` the old report. `VOID` is terminal; a replacement report for the same service event uses a new report ID, with the void reason retained locally rather than added as an undeclared wire field. If an SR is cancelled before work, no report should be exported; if it is cancelled after completion, the completed report remains evidence of the work performed under the cited SR version.

### 4.4 Readback and reference

Provide documented lookup by business ID and optional version for received POs and service requests, and for Keystone’s own VOAs, shipments, and service reports. Lists should expose the current version and retain all prior versions, exact enum spellings, null `supersedes_version` only on version 1, null `tracking_number` until assigned, and all other wire values unchanged. Local audit metadata, routing hints, and database IDs stay outside the wire payload and may be exposed separately as local readback. Lists may paginate; no particular pagination envelope is prescribed. Exact duplicate imports should return a native duplicate error without a write; a legal later version is a successful write.

## 5. State & Rules

### 5.1 Shared versioning and correction rules

Every business ID is versioned. The highest integer version is current; every prior version remains readable. `supersedes_version` is null only on version 1 and otherwise names the immediately prior integer version. A version whose declared predecessor is missing or not current is refused. Corrections use the same business ID and a higher version; a changing subject key requires a new business ID and a terminal withdrawal, cancellation, or void of the old record. A correction of a quantity, amount, condition, or measurement preserves the original event time; if the event time itself was wrong, the new version records the corrected instant and preserves the prior version. Never export a known-wrong unsent draft; edit or discard it locally before submission. Recipients accept all enumerated statuses, not only the example status.

### 5.2 Vendor application lifecycle

At opening, `VOA-2026-0042` v1 is sent and unprocessed by VendorGate; Keystone holds no VAP or AVN and cannot know whether the application will be approved. A new application is `SUBMITTED`; a correction is `CORRECTED`; a withdrawal is `WITHDRAWN` and terminal. A VOA withdrawal does not withdraw a VAP; only VendorGate can withdraw the approval and notify PurchasingDesk and ShopOffice. A new application after withdrawal uses a new `application_id`. Changing `vendor_id` or `site_id` requires a new application ID and withdrawal of the old application. The VOA’s `insurance_expiry` is a date in America/New_York; a submission whose insurance is already expired is a known-wrong submission and should be blocked locally. VendorGate, not Keystone, decides whether the W-9, insurance, and safety-program evidence are sufficient.

### 5.3 PO currentness and shipment custody

A PO is peer-owned and immutable at Keystone except by new versions from PurchasingDesk. The current PO version governs shipment; an unsent shipment draft citing a superseded PO version must be updated or discarded. A `CANCELLED` or `CLOSED` PO cannot support a new shipment. A PO correction may change quantity, price, amount, line description, payment terms, or promised ship date; Keystone preserves the new version and does not silently rewrite the old one. If a PO correction arrives after a shipment, the shipment remains historical evidence; Keystone may correct or cancel the shipment only under the shipment rules. There is no vendor-to-purchasing PO correction wire; a disputed PO is handled by cancelling local shipment action and awaiting a corrected PO.

A shipment is evidence of dispatch only. It does not establish FoundryWorks receipt, acceptance, or custody; PurchasingDesk’s inbound-delivery notice and ShopOffice’s goods receipt are separate peer records that Keystone does not receive. Tracking data is carrier evidence, not FoundryWorks receipt. A shipment correction uses the same ID and a higher version; changing the PO requires a new shipment ID and cancellation of the old. A cancellation is not a return and must not be used for goods that physically shipped.

### 5.4 Service-request currentness, dispatch, and evidence

A service request is peer-owned and immutable at Keystone except by new versions from ShopOffice. The current SR version governs new dispatch. A corrected SR received before the visit requires the local visit to be updated or cancelled; a cancelled SR is terminal for new dispatch. If an SR is corrected after completion, the service report remains tied to the version that authorized the work; do not rewrite the report solely because a later SR version exists. If the correction changes the asset or scope before work, cancel the visit and await a corrected request rather than performing work on a mismatched asset.

`approval_id` and `approval_version` are opaque citations from ShopOffice. Keystone does not receive the VAP or AVN and must not invent an approval-validity check from dates it does not have. The SR is not a safety exception or LOTO authorization; Keystone’s own safety program and FoundryWorks site rules still govern the work. `asset_id` is received text, not a shared reference row; Keystone may key local service history by it but must not require a FoundryWorks asset master.

### 5.5 Service-report evidence, calculation, and terminal paths

A service report may be exported only after the visit is complete. It must cite the exact SR version accepted for the visit; the asset must match. `arrived_at` and `completed_at` are timezone-aware instants, and completion cannot precede arrival. `labor_hours` is actual labor, not elapsed time; local booking/time evidence supports it. `parts_amount` is the total parts/materials amount in USD; if local parts lines exist, they must sum to it. The report does not compute a labor charge, invoice total, tax, or payment. `next_service_due` is a calendar date in America/New_York and a local recommendation; it does not create a FoundryWorks appointment, service request, or commitment.

A correction uses the same report ID and a higher version; quantity/amount/measurement corrections preserve the original event times. A changed service request or asset requires a new report ID and a terminal `VOID` of the old report. `VOID` is terminal and preserves the old subject and event times; a replacement uses a new report ID. If work was performed under the cited SR version, a later SR cancellation does not erase that completed report, but no new visit should be dispatched against the cancelled request.

### 5.6 Time, units, and null rules

All date-times are timezone-aware ISO 8601 instants and should be declared with `format: date-time`; readback may normalize offset spelling only while preserving the instant. Calendar dates are `YYYY-MM-DD` in America/New_York. The shared opening instant is `2026-04-13T13:00:00Z`. Quantities, amounts, `labor_hours`, and `total_weight_lb` are decimal JSON numbers; `version` and `package_count` are integers; booleans are not strings; IDs are exact strings; status enums are exact uppercase. `tracking_number` is null until assigned. `supersedes_version` is null only on version 1. The brief does not declare a null meaning for `estimated_delivery` or `next_service_due`; treat them as required calendar dates on an exported shipped or complete record. `priority` and `payment_terms` have no closed vocabulary in the brief; preserve received values rather than rejecting unfamiliar ones.

### 5.7 Boundaries and non-authority

Keystone does not own FoundryWorks’ vendor approval, authorized-vendor notice, purchase-request approval, PO issuance, inbound-delivery notice, goods receipt, safety-exception request or decision, payment, or bank remittance. It cannot mark a PO as received, approve itself, verify a cited VAP, create a service request, or grant safety clearance. It can only submit a VOA, import POs and SRs, export shipment confirmations, and export service reports. Local changes never silently update a peer; corrections and withdrawals travel only as new declared wire versions. There is no live external service, webhook, or credential in this environment.

### 5.8 Source versus brief

No material conflict was found between the supplied contract and the source model. The source model describes work orders, work-order services, work-order products, bookings, and service agreements; the wire uses a simpler vendor-side record set. D365 models service duration as an integer (`msdyn_duration`) and parts as line-level products with quantity, unit amount, and total amount; the wire uses decimal `labor_hours` and a single decimal `parts_amount`. D365 models recurring service through service agreements and agreement booking dates rather than a single work-order `next_service_due` field. D365 work-order statuses are not the wire’s `COMPLETE`/`CORRECTED`/`VOID` statuses. These are adaptations, not D365 API compatibility claims.

## 6. Reference Data

### 6.1 Shared static rows used by Keystone

| Code | Value | Workflow use |
|---|---|---|
| `SITE-SAU-01` | Saucon Mill campus, 1401 Saucon Works Road, Bethlehem, Northampton County, Pennsylvania, United States | Site on VOA, PO, and SR. |
| `FWP-2026-03` | Cell 3 press-brake upgrade | Project on PO and SR; later service-request example. |
| `FWP-2026-04` | Paint booth filtration retrofit | Shared project reference; may appear on a future PO or SR. |
| `VND-KEY-014` | Keystone Machine Works LLC, `MACHINE_TOOL_SERVICE`, pending at opening | Keystone’s own vendor identity on VOA, PO, and SR. |

Keystone does not need the FoundryWorks employee, cost-center, or other vendor rows for its declared wires; those IDs do not appear in the vendor’s payloads. The shared rows are lookup codes, not a grant of access to FoundryWorks operational records.

### 6.2 Local reference values

| Record | Representative values | Use |
|---|---|---|
| Vendor profile | `VND-KEY-014`; Keystone Machine Works LLC; `MACHINE_TOOL_SERVICE`; `SITE-SAU-01`; Marisol Vega; `mvega@keystonemachine.example`; Harleysville Mutual; `2027-01-31`; `OSHA_1910_147`; W-9 present | Pre-fills VOA drafts and preflight; not a peer approval. |
| Technician | Local ID; `D. Okafor`; hydraulic press-brake and LOTO hardware field service; active | Dispatch and `technician_name` evidence; later example. Extend the roster only if Draft needs crew choice. |
| Carrier | Local ID; `Lehigh Valley Freight`; tracking format `LVF-####-####`; active | Shipment carrier reference; later example. |
| Units | `EA`, `SHEET`, `KIT`, `LB` | Closed unit vocabulary for all quantity fields. |

No opening parts catalog or asset master is required. The PO line description is free text; local parts usage, if kept, is only a support for `parts_amount`. `PRESS-BRAKE-03`, `VAP-2026-0018`, `PO-2026-0451`, `SHIP-KEY-88214`, `SR-2026-0084`, and `SRP-2026-0084` are future business IDs from later examples; they do not create opening reference rows or a closed eligibility catalog.

## 7. Response Examples

The authoritative wire examples are the supplied structured handoffs. The opening VOA is exactly the supplied Keystone-to-VendorGate payload, with no additional fields; the later PO, shipment, inbound-delivery, service-request, service-report, exception, and decision payloads are illustrative future records and must not be seeded as opening data. This report does not restate or replace those payloads. Local record, list, pagination, and error JSON is left to Draft.

Verified source shapes for the field-service semantics are entity attributes, not a JSON response envelope. The closest verified source is the Microsoft Dynamics 365 Field Service entity reference:

| Source field | Documented type / constraint | Relevance and limitation |
|---|---|---|
| `msdyn_workorderservice.msdyn_duration` | Integer, minimum 0; “actual duration of service” | D365 models actual service duration as an integer; the wire’s `labor_hours` is decimal hours. The entity page does not state the duration unit, so do not assume minutes or convert without a documented mapping. |
| `msdyn_workorderservice.msdyn_durationtobill` | Integer, minimum 0 | Billable duration is separate from actual duration; the wire does not carry a billable duration or labor rate. |
| `msdyn_workorderservice.msdyn_totalamount` | Money, precision 2, minimum 0 | Service-line amount; the wire does not carry a service-line amount, only labor hours and parts amount. |
| `msdyn_workorderproduct.msdyn_quantity` | Double, precision 2, minimum 0 | Parts quantity is line-level; the wire carries only the total `parts_amount`, not product lines. |
| `msdyn_workorderproduct.msdyn_unitamount` / `msdyn_totalamount` | Money, precision 2, minimum 0 | Unit and extended parts amounts support decimal USD `parts_amount`. |
| `msdyn_workorderproduct.msdyn_linestatus` | Picklist: `Estimated`, `Used` | Parts may be proposed or used; the service report should reflect used parts. |
| `msdyn_workorder.msdyn_firstarrivedon` / `msdyn_completedon` | DateTime, user-local behavior | Arrival and completion instants; the wire uses `arrived_at` and `completed_at`. |
| `msdyn_workorder.msdyn_totalestimatedduration` | Integer | Estimated duration, not actual labor; do not use it as `labor_hours`. |
| `bookableresourcebooking.msdyn_actualarrivaltime` | DateTime | Technician arrival evidence. |
| `bookableresourcebooking.msdyn_totalbillableduration` | Integer, minimum 0 | Billable duration calculated from resource journal details; supports the distinction between labor and elapsed time. |
| `msdyn_workorder.msdyn_systemstatus` | Picklist: `Unscheduled`, `Scheduled`, `In Progress`, `Completed`, `Posted`, `Canceled` | Work-order lifecycle; not a one-to-one mapping to the wire’s `COMPLETE`, `CORRECTED`, or `VOID`. |

The source pages are entity metadata, not a vendor API response; no D365 JSON envelope is claimed. The source model also explains that service agreements automatically generate recurring work orders, and that booking timestamps and journals are used to calculate time and labor cost, which supports a next-service recommendation and labor evidence ([work order architecture](https://learn.microsoft.com/en-us/dynamics365/field-service/field-service-architecture)). The wire’s `next_service_due` remains a local recommendation, not a D365 work-order field.