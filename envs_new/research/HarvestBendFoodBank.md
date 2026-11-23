# HarvestBendFoodBank — Research Report

## 1. Direction

**HarvestBendFoodBank** is the warehouse inventory coordinator’s console for the Harvest Bend Food Bank, filling the gap between retail donation offers, refrigerated carrier custody, pantry allocations and distribution reports, and TEFAP reimbursement claims in one operator’s records.

## 2. Overview

The signed-in operator is the warehouse inventory coordinator at **HB-WAREHOUSE-01**, a regional food bank and TEFAP eligible recipient agency in Harvest Bend, Wisconsin. The console supports two connected workflows:

1. **Retail rescue receipt:** import a grocer’s versioned donation offer, dispatch a transport request to the refrigerated carrier, import the carrier’s delivery confirmation, and create warehouse lots from the actual received pounds and temperatures.
2. **Agency allocation and TEFAP claim:** import a pantry’s versioned agency order, allocate warehouse lots into a shipment manifest and agency-delivery transport request, import the pantry’s FINAL distribution report, export a TEFAP reimbursement claim, and import the state’s remittance advice.

There is **no public vendor API, OpenAPI/Swagger specification, or SDK** for this exchange. The authoritative sources are program regulations and food-safety guidance; the wire contract is the supplied HarvestBend ecosystem contract. The food bank owns warehouse lots, allocations/manifests, transport requests and claims. It does **not** own donor offers, carrier custody records, pantry orders/receipts/distribution reports, or state payments; those enter only as the declared imported wires. No other environment, live service, webhook or credential is required.

## 3. Entities

All peer-facing records use exactly the supplied payload keys. No field may be added, renamed or omitted, and `previous_version` is the only nullable field. The notes below define ownership, relationships and consequential semantics rather than duplicating the payload schemas.

| Record | Owner / direction | Business key and currentness | Consequential fields and meaning |
|---|---|---|---|
| **DonationOffer** | NorthfieldGrocers → food bank | `offer_id`; highest `version` is current | `status` `SENT` or `WITHDRAWN`; `donor_id`, `store_id`, `pickup_date` (local date), `pickup_window` (local time range), `temperature_zone`, `estimated_pounds` (integer lb), `commodity_codes` (closed list), `contact_name`, `contact_phone`. `SENT` is not an acceptance and does not create a transport request. The food bank’s copy is immutable; it may keep a separate local “processed” flag. |
| **AgencyOrder** | CornerstonePantry → food bank | `order_id`; highest `version` is current | `status` `SUBMITTED` or `WITHDRAWN`; `pantry_id`, `requested_delivery_date` (local date), `requested_pounds` (integer lb), `commodity_codes`. A `WITHDRAWN` order cannot be newly allocated. |
| **WarehouseLot** | Food bank, local | Local `lot_id`, not a peer wire ID | `commodity_code`, `temperature_zone`, source/program flag (TEFAP vs donated/other), `received_date`, `original_pounds`, `on_hand_pounds`, `allocated_pounds`, `available_pounds`, quality/held flag, and the originating `confirmation_id` when applicable. Whole pounds. Lots are the units of allocation and inventory; local IDs may differ from any future example ID. |
| **TransportRequest** | Food bank → ColdRouteCarrier | `transport_id`; highest `version` is current | `status` `REQUESTED` or `CANCELLED`; `purpose`, `pickup_site_id`, `pickup_date`, `pickup_window`, `delivery_site_id`, `temperature_zone`, `estimated_pounds`, `source_type`, `source_id`, `source_version`. Once dispatched, purpose, pickup site, delivery site and source reference are fixed; pickup window, estimated pounds and status may correct under the contract. |
| **ShipmentManifest** | Food bank → CornerstonePantry | `manifest_id`; highest `version` is current | `status` `ALLOCATED` or `SUPERSEDED`; `order_id`, `order_version`, `transport_id`, `delivery_date`, `items[]` of `{commodity_code, lot_id, pounds, temperature_zone}`, and `total_pounds`. Manifest identity (`manifest_id`, `order_id`, `order_version`, `transport_id`) is fixed; item lots, quantities and delivery date may correct by version. It is an allocation, **not proof of delivery**. |
| **DeliveryConfirmation** | ColdRouteCarrier → food bank (inbound donation copy) | `confirmation_id`; highest `version` is current | `status` `DELIVERED` or `VOID`; `transport_id`, `transport_version`, `delivered_at` (ISO 8601 UTC), `received_pounds` (integer lb), `temperature_f` (one decimal), `condition`, `seal_id`. `confirmation_id`, `transport_id` and `transport_version` are fixed. The contract’s agency-delivery confirmation is addressed to the pantry, not to the food bank. |
| **DistributionReport** | CornerstonePantry → food bank | `report_id`; highest `version` is current | `status` `FINAL`; `pantry_id`, `period_start`, `period_end` (local dates), `households_served`, `pounds_distributed`, `tefap_pounds` (integers). FINAL is current only until a later version exists. Pantry-owned; the food bank does not edit it. |
| **ReimbursementClaim** | Food bank → StateFoodProgram | `claim_id`; highest `version` is current | `status` `SUBMITTED`; `program` `TEFAP`; `period_start`, `period_end` (local dates), `eligible_pounds` (integer lb), `claim_amount_usd` (USD decimal). `claim_id` is fixed; corrections to eligible pounds or amount increment the version. No claim withdrawal status is defined in the contract. |
| **RemittanceAdvice** | StateFoodProgram → food bank | `advice_id`; highest `version` is current | `status` `PAID` or `VOID`; `claim_id`, `claim_version`, `paid_amount_usd` (USD decimal), `paid_date` (local date). `advice_id`, `claim_id` and `claim_version` are fixed. State-owned; the food bank records it as payment evidence and does not mutate the claim. |

Reference parties and sites are defined in §6. The food bank’s opening peer record is exactly the supplied **DON-2026-0041 v1** donation offer; its complete values are fixed by the contract and are not repeated here. At opening the food bank holds no transport request, agency order, delivery confirmation, distribution report, claim or remittance advice for this cycle. Cornerstone Pantry’s order draft remains unsent with Cornerstone; the carrier and state hold no open records.

## 4. Tools

The exact contract tools are:

- **Receiving tools:** `import_donation_offer`, `import_agency_order`, `import_delivery_confirmation`, `import_distribution_report`, `import_remittance_advice`. Each stores the exact wire, preserves every received business ID and version, and exposes current and historical readback.
- **Producing tools:** `export_transport_request`, `export_shipment_manifest`, `export_reimbursement_claim`. Each produces a new business record or a new version of an existing one, applies the contract’s fixed/mutable field rules, and refuses unsupported or contradictory input.
- **Local workflow capabilities** (names left to Draft): record lot intake from an imported delivery confirmation; split received pounds into commodity/temperature-zone lots; place lots on hold/quarantine or release them; allocate lots to a pantry order; prepare, revise or cancel a transport request; prepare, revise or supersede a manifest; prepare or correct a claim; and list/read current and historical records.

Every export must validate its predecessor before writing: a transport request requires the current imported offer or order it cites; a manifest requires the current imported agency order and sufficient available stock in the referenced lots; a claim requires closed-period evidence and a current TEFAP agreement. Exact duplicate imports must return a native error with no write. Older versions may be accepted and preserved but cannot displace a higher version as current. Readback must retain all wire values and expose lookup by business ID and version; pagination and local error envelopes are Draft’s choice.

## 5. State & Rules

### 5.1 Common wire, version, time and unit rules

- Each business record has a positive integer `version`; the highest version is current. Every revision transmits full current values plus `previous_version`, which must be the immediately prior version number and is `null` only on version 1. Version order, not arrival time, determines currentness; equal timestamps do not create a tie-break. A later terminal status (`WITHDRAWN`, `CANCELLED`, `VOID`, `SUPERSEDED`) remains current, and an older active version never becomes current again by arriving late.
- Received wires are immutable. Re-importing the same business ID and version is an exact duplicate and must be refused without a write, even if the payload differs; a version is not editable after receipt. An older version arriving after a newer one is preserved for audit but is not current.
- A correction to an immutable identity field is not sent as a revision. The producer must cancel, withdraw, void or supersede the old record and reissue under a new business ID, preserving the old record. For the food bank’s own records, the fixed identities are `transport_id`, `manifest_id`, `claim_id` and `advice_id`, plus the fixed relationship fields stated in §3.
- Times: `current_time` at opening is exactly **2026-03-02T14:00:00Z**. All wire timestamps are ISO 8601 UTC. Calendar dates, pickup windows, delivery dates, report periods and paid dates use **America/Chicago** local time. No clock skew or future-event tolerance is introduced.
- Units: weights are whole pounds (integers); temperatures are degrees Fahrenheit to one decimal; currency is USD. `previous_version` is the only nullable field.

### 5.2 Donation offer to transport request

The food bank may export a transport request only after importing the current donation offer or agency order it cites. At opening, DON-2026-0041 v1 is `SENT`, received but unprocessed; the food bank may process it.

- For a donation pickup, `source_type` is `DONATION_OFFER`, `source_id` is `offer_id`, and `source_version` is the current imported offer version. `pickup_site_id` maps to `store_id`; `delivery_site_id` is `HB-WAREHOUSE-01`; `purpose` is `DONATION_PICKUP`; `temperature_zone` and `estimated_pounds` follow the current offer. The request begins at `REQUESTED`.
- There is no donor “acceptance” wire and no required acceptance status. A local processed flag may exist but must not alter the donor’s `SENT` record. The carrier does not receive the offer and does not adjudicate it.
- If the offer is corrected before dispatch, the food bank uses the current version. Once the transport request is dispatched, its source reference is fixed. A later offer correction may revise only the transport request’s mutable pickup window and estimated pounds; if the correction changes the pickup store or the offer is withdrawn before pickup, the food bank must cancel the existing request and, where applicable, reissue a new request under a new `transport_id`. A donor/store change after dispatch cannot be represented by changing `pickup_site_id`.
- If an offer is withdrawn after a delivery confirmation has been imported, the receipt stands as physical custody and warehouse stock remains. The withdrawal affects only the donor’s offer record; it must not retroactively void a completed receipt.
- The contract explicitly names `pickup_window` and `estimated_pounds` as mutable but does not name `pickup_date`. Draft must resolve whether a date-only change is a schedule revision or a cancel/reissue; it must not silently change the other fixed fields. This is the only field-level ambiguity in the transport request.

### 5.3 Inbound delivery confirmation and warehouse lots

The food bank imports the carrier’s confirmation for its inbound donation pickup. The agency-delivery confirmation is addressed to Cornerstone Pantry; the food bank must not assume it receives a copy.

- The confirmation is accepted for a `transport_id`/`transport_version` the food bank issued. A confirmation may cite an older transport version even if the transport request has since been revised; physical custody is not invalidated by later planning changes. An unknown transport reference is refused. If a cancellation exists but a confirmation arrives, the food bank records the physical custody and flags the conflict rather than discarding the evidence.
- Food-bank inventory changes only when the confirmation is imported. `received_pounds` is the actual receipt quantity. Because the wire provides only a total, the food bank must record local intake lines by commodity and temperature zone, with the sum of intake pounds equal to `received_pounds`. The split is a local receiving measurement, not a value derivable from `estimated_pounds`.
- `temperature_f` and `condition` are recorded as received. For refrigerated time/temperature-control foods, the FDA Food Code 2022 cold-holding limit is **41°F or below** (Food Code §3-501.16; Wisconsin DATCP gives the same food-bank guidance). Frozen storage at **0°F or below** is the USDA FSIS recommendation and a reasonable local release threshold; ambient stock has no temperature gate. These thresholds are local receiving policy because the wire does not define acceptable ranges.
- A single `temperature_f` may not represent every compartment of a multi-temperature load. A frozen item cannot be released solely because the one recorded temperature is 36.9°F, and the illustrative DEL-2026-0241 is not proof that its FROZEN line was at 0°F. The food bank must verify each temperature zone or hold the frozen lot. `condition: ACCEPTABLE` is the carrier’s assertion, not a local release decision; `seal_id` is recorded, but the wire has no seal-condition field, so tampering must not be inferred from the ID alone.
- A later confirmation version corrects `delivered_at`, `received_pounds`, `temperature_f`, `condition` or `seal_id`; the current version controls, and local inventory must be adjusted with an auditable correction rather than overwriting history. A `VOID` confirmation reverses the receipt to the extent stock remains on hand; if the stock has already been allocated or distributed, the food bank records an exception and does not silently create negative inventory. A wrong `transport_id`/`transport_version` requires a void and a new `confirmation_id`.
- TEFAP and donated/other lots must remain distinguishable locally. 7 CFR 251.10(a)(1) requires records documenting receipt, disposal and inventory of USDA Foods, including signed receipts from eligible recipient agencies; 7 CFR 251.10(a)(5) requires retention for three years from the close of the Federal fiscal year, or longer during audit/investigation. The food bank should preserve every wire version and its supporting cost/receipt records for at least that period.

### 5.4 Agency order, allocation and manifest

The food bank imports a pantry order before allocating. A current `SUBMITTED` order is eligible; a current `WITHDRAWN` order is not.

- Allocation selects existing warehouse lots by matching `commodity_code` and `temperature_zone` and respecting `available_pounds`. Manifest item pounds must be positive integers; `total_pounds` must equal the sum of item pounds. A partial fill is permitted: the supplied example allocates 1,180 lb against a 1,200 lb request. Do not allocate held/quarantined stock or exceed available stock.
- The manifest is a reservation/allocation, not delivery proof. It may move pounds from available to allocated locally, but the food bank must not treat it as received by the pantry. The pantry’s receipt is evidenced by the pantry’s own import of the carrier confirmation; the food bank receives only the pantry’s FINAL distribution report, not the agency-delivery confirmation.
- `manifest_id`, `order_id`, `order_version` and `transport_id` are fixed. If the pantry corrects the order to a new version, the existing manifest cannot be revised to the new `order_version`; the food bank must supersede the old manifest and issue a new manifest under a new `manifest_id` citing the current order version. Corrections to item lots, quantities or delivery date increment the manifest version. A replaced manifest is `SUPERSEDED`; its reservation is released and the replacement’s reservation applied. A superseded manifest never becomes current again.
- If an order is withdrawn before delivery, any manifest should be superseded, the agency transport request cancelled, and the reservation released. If goods were already delivered, do not rewrite the historical manifest; wait for the pantry’s report or record an exception.
- The manifest may contain items in different temperature zones, while a transport request has a single `temperature_zone` and a delivery confirmation has a single `temperature_f`. This is a representation gap, not permission to ignore frozen/refrigerated requirements. Draft must either split agency deliveries by temperature zone or explicitly assign a multi-temperature vehicle and verify each zone locally. The supplied mixed-zone manifest and 36.9°F confirmation must not be used to infer that the FROZEN line was acceptable.

### 5.5 Distribution report, TEFAP claim and remittance

The food bank imports the pantry’s FINAL distribution report; the pantry owns it and the food bank does not edit it.

- A report is current by highest `version`; a later version replaces the prior FINAL for current reporting. `period_start` and `period_end` are inclusive local dates. `tefap_pounds` is a subset of `pounds_distributed`, so it must not exceed it.
- A claim period is a calendar quarter under the scenario’s TEFAP cycle. A claim cannot be exported before its `period_end` has passed and its supporting reports are current. At opening on 2026-03-02, a Q1 2026 claim (January 1–March 31) is premature; the supplied CLM-2026-Q1-004 is a future example, not an opening record.
- **Claim amount is not a federal per-pound entitlement.** 7 CFR 251.8(e)(1) allows TEFAP administrative funds to pay direct expenses for storage, handling, transport, repackaging, processing and distribution of USDA Foods **and foods from other sources**, to the extent those foods are ultimately distributed by eligible recipient agencies that have agreements under §251.2; §251.8(e)(3) makes the agreement a condition of eligibility. The claim amount must be supported by actual allowable costs and records. `eligible_pounds` is a volume metric, not a statutory rate. The illustrative 6,215.0 / 24,860 = 0.25 is **not** a TEFAP reimbursement rate; do not hard-code it. If the state publishes a rate or cost schedule, it must be declared as a state/local policy, not attributed to the federal regulation.
- The claim’s `eligible_pounds` should be derived from documented distribution, not from manifest allocations, estimated pounds or undelivered/voided quantities. Because the report separately exposes `tefap_pounds` and total `pounds_distributed`, Draft must choose the state’s claim basis: TEFAP-only pounds or the documented total of USDA Foods plus other foods allowed by §251.8(e)(1). The conservative default for a claim labeled `program: TEFAP` is the sum of `tefap_pounds` from current FINAL reports, but the regulation permits a broader documented basis if the state allows it. This choice is a state-policy decision, not a wire field.
- `claim_id` is fixed; corrections to eligible pounds or amount increment the version with `previous_version`. No claim withdrawal/cancellation status is defined. If a claim is corrected after a remittance advice has been imported, the old advice remains evidence for the old `claim_version`; the food bank must not mutate it, and the state may void or reissue an advice for the corrected claim version.
- The state’s remittance advice is the state’s own payment record. Importing it does not change the claim’s `SUBMITTED` wire status; the food bank may maintain a separate local paid/void view. `claim_id`/`claim_version` must match an exported claim. A `VOID` advice reverses the local payment view but does not rewrite the claim. A corrected `paid_amount_usd` or `paid_date` increments the advice version.
- FNS-667 is the **state agency’s** quarterly federal report of TEFAP administrative costs (7 CFR 251.10(b)(1)), not the food bank’s claim. The food bank’s claim and records support the state; do not model the food bank as filing FNS-667.

### 5.6 Corrections, replacements and opening state

- Mistaken identity or reference fields are corrected by the producer’s cancel/withdraw/void/supersede-and-reissue path, not by a food-bank edit. Examples: a wrong offer store after dispatch requires cancelling the transport request and reissuing under a new `transport_id`; a wrong order version after a manifest exists requires a new manifest; a wrong `transport_id` on a confirmation requires a void and new `confirmation_id`; a wrong `claim_version` on an advice requires the state to void/reissue.
- A stale or corrected distribution report invalidates a claim prepared from the old version. The food bank must correct the claim by version or withdraw it locally before sending; it must not leave a stale claim current because a remittance advice arrived.
- An unsent local draft is absent from the peer. Discarding an unsent transport request, manifest or claim produces no wire and no peer-visible refusal. A sent record is never silently edited or deleted.
- Caller assertions cannot contradict known predecessor events. A manifest cannot cite a current order version that is not actually current; a claim cannot cite a period that has not closed; a transport request cannot cite a withdrawn offer as a live source. Where a predecessor is known to be wrong, the dependent record must be cancelled, superseded or replaced rather than dispatched as a known-wrong original.
- Opening state: food bank holds DON-2026-0041 v1 exactly as supplied; no transport request for it; no agency order; no carrier confirmation, pantry report, claim or remittance advice for the current cycle. Cornerstone Pantry’s order remains an unsent draft with Cornerstone; Cold Route Carrier and the state program hold no open records. The food bank may hold local warehouse lots and a current TEFAP agreement; those are not peer wires.

### 5.7 Source, adaptation and unresolved points

- **Sourced:** TEFAP administrative funds are for actual allowable costs, not a per-pound federal payment (7 CFR 251.8); agreements are required (§251.8(e)(3)); USDA Foods receipt/disposal/inventory records and three-year retention are required (7 CFR 251.10(a)); FNS-667 is the state’s quarterly report (7 CFR 251.10(b)(1)); refrigerated TCS food is held at 41°F or below (FDA Food Code 2022 §3-501.16; Wisconsin DATCP food-bank guidance); lot-level identification is the normal traceability unit (GS1 Global Traceability Standard).
- **Simulator adaptations:** local `on_hand`/`allocated`/`available` stock layout; splitting a confirmation total into commodity/temperature-zone intake lines; frozen 0°F release threshold; quarantine logic; `AGENCY_DELIVERY` as a purpose value; the state’s claim basis/rate; local draft and paid/void views. None of these is a vendor API fact.
- **Unresolved for Draft:** whether `pickup_date` is part of the mutable pickup window; how a single transport temperature zone represents a mixed-zone manifest; whether the food bank ever receives an agency-delivery confirmation (the contract gives it to the pantry only); the state’s exact claim form, rate and eligible-pound basis; the complete `condition` vocabulary (only `ACCEPTABLE` is supplied); and whether a claim can be withdrawn (no withdrawal status is defined).

## 6. Reference Data

These are shared reference records or closed vocabularies needed by the workflows. They are not a complete fixture database.

**Sites and parties**

| ID | Role |
|---|---|
| `HB-WAREHOUSE-01` | Harvest Bend Food Bank warehouse; delivery site for donation pickups, pickup site for agency deliveries. |
| `NG-014` | Northfield Grocers donor; produces donation offers. |
| `NG-MADISON-03` | Northfield Grocers Madison store; pickup site for DON-2026-0041. |
| `NG-JANESVILLE-01` | Alternate Northfield Grocers store; valid pickup site. |
| `CP-003` | Cornerstone Pantry; agency delivery site and distribution-report source. |
| `TEFAP-WI` | State TEFAP program reference; claim/remittance program context. |

**Commodity codes — closed list**

| Code | Use |
|---|---|
| `PRODUCE` | Produce lots, offer/order codes, manifest items. |
| `DAIRY` | Dairy lots/items. |
| `PROTEIN` | Protein lots/items, often frozen. |
| `SHELF_STABLE` | Ambient shelf-stable lots/items. |
| `BAKERY` | Bakery lots/items. |

There is no `MIXED` code. A mixed produce/dairy donation must be split into separate local commodity lots; the carrier confirmation’s single total does not supply that split.

**Temperature zones**

| Zone | Meaning |
|---|---|
| `REFRIGERATED` | Controlled cold; local release threshold 41°F or below for TCS food. |
| `FROZEN` | Frozen; local release threshold 0°F or below. |
| `AMBIENT` | Shelf-stable/ambient; no temperature gate. |

**Status and purpose values supplied or required by the contract**

| Record | Values |
|---|---|
| DonationOffer | `SENT`, `WITHDRAWN` |
| AgencyOrder | `SUBMITTED`, `WITHDRAWN` |
| TransportRequest | `REQUESTED`, `CANCELLED`; purpose `DONATION_PICKUP` (supplied) and `AGENCY_DELIVERY` (adapted) |
| ShipmentManifest | `ALLOCATED`, `SUPERSEDED` |
| DeliveryConfirmation | `DELIVERED`, `VOID` |
| DistributionReport | `FINAL` |
| ReimbursementClaim | `SUBMITTED` |
| RemittanceAdvice | `PAID`, `VOID` |

**Illustrative local opening stock** — prerequisite examples only; Draft may adjust quantities and IDs. These are not shared wire records, and the future manifest’s lot IDs (`LOT-2026-0311`, `LOT-2026-0298`, `LOT-2026-0305`) must not be pre-seeded as if already allocated.

| lot_id | Commodity | Zone | Source | On hand (lb) | Available (lb) |
|---|---|---|---|---|---|
| `LOT-2026-0264` | PRODUCE | REFRIGERATED | Donated | 1,200 | 1,200 |
| `LOT-2026-0271` | SHELF_STABLE | AMBIENT | TEFAP | 800 | 800 |
| `LOT-2026-0282` | PROTEIN | FROZEN | TEFAP | 500 | 500 |
| `LOT-2026-0288` | DAIRY | REFRIGERATED | Donated | 450 | 450 |

A current TEFAP agreement with the state is a required prerequisite for claim export under 7 CFR 251.8(e)(3). No agreement ID is supplied; do not invent one.

## 7. Response Examples

No verified public API response shapes exist for this exchange. The source is a regulated food-program and food-safety process, not a vendor API; no OpenAPI/Swagger document, SDK model or official response envelope was found. The only fixed wire shapes are the supplied HarvestBend handoff payloads. The opening donation offer is exactly the supplied **DON-2026-0041 v1** payload; it should be referenced, not copied or replaced. All other supplied payloads are future examples and do not establish that their events occurred at opening.

Local record/list/pagination/error JSON, current-vs-history envelopes, and any acknowledgement bodies are Draft’s responsibility. They must preserve the supplied wire keys, values, types, nullability, units and version identity, and must not add peer-facing fields.