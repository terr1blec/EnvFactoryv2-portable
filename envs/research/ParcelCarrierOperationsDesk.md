# 1. Direction

**ParcelCarrierOperationsDesk** — a single parcel carrier / 3PL operations desk (one connected carrier account) that owns the physical logistics layer of consigned cargo: warehouses, shipments and packages, rate shopping, shipping-label purchase, tracking events through proof of delivery, scheduled car pickup, return labels, and loss/damage claims. It fills the gap left by the existing outdoor-transportation crowd by adding the **goods-movement and delivery** system that is the natural counterpart of the customs-clearing desk (CustomsEntryFilingDesk), the invoiced-sales fulfillment of ReceivablesCollectionDesk, and the passenger side of AirlineOrderTicketingDesk — no existing environment owns ordinary parcel freight operations.

# 2. Overview

The desk is an operational console for one shipper's parcel program. Its central resources are **Warehouses** (origin locations, `whs_*`), **Shipments** (`se-*`, a ship-to + ship-from + one or more Packages + a chosen service), **Labels** (`lab_*` / `se-*`, the purchased shipping label that mints the tracking number and the ship cost), **Tracking** (the immutably recorded carrier events that advance a label from label-created to delivered), **ScheduledPickup** (`sch_*`, carrier collection of the day's labels), and **Claims** (`clm_*`, loss/damage recovery). Core resources relate as: `get_rates` prices a confirmed Shipment, `buy_label` binds the chosen Rate to the Shipment and produces a Label with a Tracking number, tracking events advance the Label's `tracking_status` to delivered (proof of delivery), `create_shipment`→`create_pickup` schedules the physical pickup of a batch of labels, and a delivered label is the basis for opening a Claim within the claim window. Every dated obligation (ship-date not-in-past, transit guarantee, pickup before carrier cutoff, claim filing within 270 days of delivery/expected delivery, carrier response window) is derived on demand against `DeskProfile.today`.

The model follows the **ShipEngine API** (docs.shipengine.com) for entities and endpoints, with service/label/rate and tracking conventions and claim-window policy drawn from the **FedEx Ship API**, **UPS Tracking/Pickup APIs**, and **USPS Shipping Labels APIs**. Money is decimal-with-currency (e.g. `{"amount": 17.07, "currency": "usd"}`); all timestamps are ISO 8601 UTC.

# 3. Entities

### DeskProfile
Account-level seed: the carrier account identity, negotiated policy windows every derived deadline reads, and the simulated current date.
- `account_id` (string) — ShipEngine account id (`acc-…`).
- `organization_name` (string).
- `default_carrier_id` (string) — the connected carrier account (`cac_…`) used when a call omits `carrier_id`.
- `home_warehouse_id` (string) — default ship-from when a Shipment omits `warehouse_id`.
- `base_currency` (string, default `"usd"`).
- `policy_windows` (object) — the desk's named obligations: `{"claim_filing_days": 270, "pickup_cutoff_local_time": "15:00", "carrier_investigation_days": 30, "delivery_execption_grace_hours": 24}`.
- `today` (datetime) — simulated current date/time; every `hours_remaining` and deadline derivation reads this.

### Warehouse
Origin location a Shipment may ship from.
- `warehouse_id` (string, `whs_…`).
- `name`, `code` (string).
- `address` (Address object: `name`, `street_line1`, `street_line2`, `city_locality`, `state_province`, `postal_code`, `country_code`).
- `created_at`, `modified_at` (datetime).

### Shipment
The consignment under construction; the central mutable object.
- `shipment_id` (string, `se-…`).
- `name` (string, optional).
- `carrier_id` (string, `car_…`) and `service_code` (string, e.g. `ups_ground`) — the chosen carrier + service.
- `ship_date` (datetime) — must be today or future.
- `ship_to`, `ship_from` (Address objects).
- `warehouse_id` (string, optional) — ship-from warehouse reference.
- `confirmed` (bool) — address-verified, ready to rate/label.
- `packages` (array of Package) — at least one.
- `comparison_rate_type` (string, default `"desktop"`).
- `customs` (optional object) for international (contains `customs_items`).
- `return_to` (optional Address) for return shipments.
- `is_return` (bool, default false).
- `label_id` (string, set when a label is bought).
- `created_at`, `modified_at` (datetime).

### Package
One sku/box within a Shipment; carries the chargeable data.
- `package_id` (string, `pck_…`).
- `weight` (object `{value: number, unit: "pound"|"kilogram"}`).
- `dimensions` (object `{unit, length, width, height}`).
- `package_code` (string, from the packaging reference table).
- `label_messages` (optional object: `reference1` used as the package's tracking reference).
- `insured_value` (optional `{amount, currency}`).

### Rate
A priced, service-qualified offer for one Shipment on one carrier+service, with a delivery promise.
- `rate_id` (string, `rat_…`).
- `carrier_id` (string), `carrier_code` (string, e.g. `ups`).
- `service_code` (string, e.g. `ups_ground`), `service_type` (string, e.g. `"Ground"`).
- `shipping_amount` (`{amount, currency}`) — the additive total.
- `confirmation_amount`, `insurance_amount`, `negotiated_rate` (optional money).
- `tracking_required` (bool).
- `delivery_days` (integer), `delivery_date` (date), `guaranteed_service` (bool).
- `estimated_delivery_datetime` (`{date_time, type}`).
- `ship_date` (date).
- `warning_messages` (array of string).

### Label
The purchased shipping label — the desk's highest-consequence output (it spends money and mints the tracking number).
- `label_id` (string, `lab_…` / `se-…`).
- `status` (string; `processing`→`completed`, or `error`).
- `shipment_id` (string), `ship_date` (date).
- `created_at` (datetime).
- `shipment_cost`, `insurance_cost` (money).
- `tracking_number` (string, e.g. `1Z999AA10123456784`) — the identifier tracking and claims use.
- `tracking_status` (string; `unknown`|`in_transit`|`error`|`delivered`).
- `rate` (the chosen Rate snapshot).
- `label_download` (object with `href`, `pdf`, `png`, `zpl`).
- `form_download` (object, for customs forms).
- `is_return_label` (bool).
- `return_label_id` (string, for return labels created against a forward label).

### TrackingDetail
The carrier tracking response for one tracking number.
- `tracking_number` (string).
- `status_code` (string; two-letter e.g. `LA`, `TR`, `AT`, `DE`, `EX`, `IT`), `status_description`.
- `carrier_status_code` / `carrier_status_description` (raw carrier strings).
- `tracking_url`.
- `ship_date`, `estimated_delivery_date`, `actual_delivery_date` (date).
- `exception_description` (string, nullable).
- `events` (array of TrackingEvent): each `event_id`, `carrier_status_code`, `created_at`, `occurred_at`, `carrier_status_description`, `status_description`, `status_code`, `city_locality`, `state_province`, `postal_code`, `country_code`, `signer` (the proof-of-delivery signature name).

### ScheduledPickup
The carrier collection request for a batch of labels.
- `pickup_id` (string, `sch_…`).
- `pickup_window` (`{start_at, end_at}`, ISO 8601).
- `carrier_id` (string).
- `status` (string; `scheduled`|`confirmed`|`completed`|`canceled`).
- `confirmation_number` (string, carrier pickup reference).
- `created_at` (datetime).
- `pickup_locations` (array of `{pickup_location_id, carrier}`).

### Claim
Loss/damage/recovery request against a delivered label.
- `claim_id` (string, `clm_…`).
- `status` (string; `pending`|`in_review`|`approved`|`rejected`|`settled`).
- `label_id`, `shipment_id`, `carrier_id` (strings).
- `claim_amount` (money), `claim_reason` (string, from the claim-reasons table).
- `filed_at` (datetime), `filed_by` (`"shipper"`).
- `basis_delivery_date` (date), `claim_due_at` (date) — derived 270-day window.
- `carrier_response_due_at` (date), `responded_at`, `carrier_decision` (string).
- `payment_reference` (string, set on settle).

### ReferenceTable
Controlled vocabularies (carriers, service codes, packaging codes, weight/dimension units, address-validation statuses, tracking statuses and codes, label statuses, claim reasons/statuses, pickup statuses, error codes, verification statuses, ship-date rules, customs item types) needed to build valid requests and interpret refusals.
- `table`, `query`, `total_results`, `items`.

### ShipmentDeadline
Derived (never stored) dated-obligation inventory row tying a clock to an entity and its policy basis.
- `deadline_id`, `category`, `subject_type`, `subject_id`, `obligation`, `basis_field`, `basis_at`, `due_at`, `hours_remaining`, `status`, `consequence`.

### CarrierEvent (internal ledger)
Append-only record proving every state advance: `event_id`, `shipment_id`, `label_id`, `type`, `created_at`, `payload_ref` (e.g. `shipment.created`, `label.purchased`, `tracking.delivered`, `pickup.scheduled`, `claim.filed`).

# 4. Tools

Every tool is grounded in ShipEngine/FedEx/UPS operations. 24 selected tools (below the 30 ceiling). Excluded as redundant/peripheral source endpoints: carrier OAuth connect/disconnect (`connect_carrier`, `disconnect_carrier`), bulk/batch label creation and label messages-only operations, data-sync/manifest PDF stitching, `buy_label_with_rate_id` aliases, and webhook subscription management — these are plumbing the desk's analogues can compress into the mutation results.

1. **get_desk_profile** — Seeds every workflow: returns the default carrier, home warehouse, currency and the `policy_windows` that every deadline reads, plus `today`. *No params.* Returns DeskProfile. Errors: none.

2. **get_reference_data** — Discovery of the closed vocabularies (see Reference Data) so callers can build valid requests. Params: `table`, `query`, `limit`. Returns ReferenceTable.

3. **list_carriers** — Discovery: returns connected carriers (`car_…`) with their service codes, so a caller can pick `carrier_id`/`service_code` for `create_shipment` and `get_rates`. Params: `is_international`(bool), `limit`. Errors: `no_carriers_connected` if the account has none.

4. **get_carrier** — Read one carrier and its `services` list (service_code, service_type, is_international, guarantee details) before selecting a service. Params: `carrier_id`. Errors: `carrier_not_found`.

5. **list_warehouses** — Discovery of home/origin locations before `create_shipment`. Params: `limit`. Returns warehouses array + `total`. Errors: none.

6. **create_warehouse** — Onboards an origin location so a Shipment can reference a `warehouse_id`. Params: `name`, `code`, `address{name, street_line1, street_line2, city_locality, state_province, postal_code, country_code}`. Returns Warehouse. Errors: `address_invalid`.

7. **validate_address** — Verifies/normalizes a US/CA ship_to address before `create_shipment`; the only `confirmed:true` source. Params: `address{...}`. Returns `{status: "verified"|"warning"|"unverified"|"error", original_address, normalized_address, messages[]}`. Errors: `field_validation_error`.

8. **create_shipment** — Opens the consignment: creates the Shipment with ship_to/ship_from/warehouse/packages/carrier+service. A `verified` ship_to makes `confirmed:true`; a `warning` address still creates but flags `confirmed:false` (label purchase blocked). Params: `name`, `carrier_id`, `service_code`, `ship_date`, `ship_to{...}`, `ship_from{...}`, `warehouse_id`, `packages[]`, `comparison_rate_type`, `customs`(optional), `is_return`, `return_to`(optional). Returns Shipment. Errors: `field_validation_error`, `no_rates_available`.

9. **get_shipment** — Verification read: returns one Shipment with its packages, current label linkage and whether confirmed. Params: `shipment_id`. Errors: `shipment_not_found`.

10. **list_shipments** — Work queue/discovery: returns shipments with the next clock attached (rate maturing, label not purchased, etc.). Params: `label_status`(`unlabeled`|`labeled`|`processing`|`error`), `carrier_id`, `ship_date_from`, `ship_date_to`, `created_at_from`, `created_at_to`, `limit`, `page_token`. Returns `{shipments[], total, request_id, errors[]}` (ShipEngine list envelope).

11. **get_rates** — The core pricing step, called before buying a label, and required to surface the delivery promise. Takes a `shipment_id` (+`rate_options{carrier_ids, service_codes, package_types, calculate_tax_amount}`); on success it returns the Rates. Params: `shipment_id`. Returns `{rates: Rate[]}`; the chosen `rate_id` feeds `buy_label`. Errors: `no_rates_available`, `shipment_not_confirmed`.

12. **buy_label** — The core commercial advance: purchases the label from the carrier for a confirmed Shipment given a chosen rate, mints the tracking number, the ship cost and the label download, and sets `tracking_status` to label-created. Params: `shipment_id`, `rate_id`, `package_code`(optional), `label_layout`, `download_format`, `validate_address`(optional), `label_request_options`(optional). Returns Label. Errors: `rat_…_not_found`, `shipment_not_confirmed`, `label_generation_error`, `ship_date_in_past`.

13. **get_label** — Verification read: returns one Label with its current tracking status, ship cost, and download links. Params: `label_id`. Errors: `label_not_found`.

14. **list_labels** — Discovery/audit: labels by tracking status, shipment, carrier, created range. Params: `label_status`, `carrier_id`, `shipment_id`, `created_at_from`, `created_at_to`, `limit`, `page_token`. Returns `{labels[], total, request_id, errors[]}`.

15. **track_shipment** — Pulls the carrier tracking response for a tracking number, folding the newest events into the Label's `tracking_status` and recording any delivered transition (sets proof-of-delivery). This is how the desk verifies delivery and learns of exceptions. Params: `tracking_number`, `carrier_code`(optional). Returns TrackingDetail. Errors: `tracking_number_not_found`, `carrier_not_connected`.

16. **create_pickup** — Schedules carrier collection for a set of labels at a warehouse within a pickup window that must not start before `today` nor later than the carrier's cutoff on the ship date. Params: `warehouse_id`, `carrier_id`, `pickup_window{start_at, end_at}`, `labels[]`. Returns ScheduledPickup with `confirmation_number`. Errors: `pickup_after_cutoff`, `labels_not_labeled`, `pickup_conflict`.

17. **get_pickup** — Verification read for one scheduled pickup. Params: `pickup_id`. Errors: `pickup_not_found`.

18. **list_pickups** — Discovery of scheduled/confirmed pickups and the labels each covers. Params: `status`, `warehouse_id`, `scheduled_before`, `limit`. Returns array + `total`.

19. **create_return_label** — Issues a return label against an already-bought forward label, reusing the original shipment's carrier/service and return address; the return label links back via `return_label_id` and mints its own tracking number. Params: `forward_label_id`, `service_code`(optional), `return_reason`(optional). Returns Label (`is_return_label:true`). Errors: `forward_label_not_found`, `service_not_international`.

20. **create_claim** — Files a loss/damage claim against a delivered label, opening the state machine and starting the carrier-response clock. Params: `label_id`, `claim_amount{amount, currency}`, `claim_reason`, `description`, `supporting_documents[]`. Returns Claim. Errors: `label_not_delivered`, `claim_window_expired`, `duplicate_claim`.

21. **get_claim** — Verification read of one claim's status, due dates and carrier decision. Params: `claim_id`. Errors: `claim_not_found`.

22. **list_claims** — Claim inventory by status/under-review window so the desk works the response queue. Params: `status`, `filed_after`, `limit`. Returns array + `total`.

23. **respond_to_claim_decision** — Recovery/verification: records the carrier's investigating/approved/rejected/settled decision, sets `carrier_decision`, and on settle records the payment reference against the claim. Params: `claim_id`, `carrier_decision`, `payment_reference`(optional), `responded_at`. Errors: `claim_not_in_decision`.

24. **list_deadlines** — The dated obligation inventory across shipments, labels, pickups and claims: what must be shipped, picked up, delivered, or claimed next. Params: `category`(`ship`|`delivery`|`pickup`|`claim`), `subject_id`, `horizon_hours`, `include_overdue`. Returns `ShipmentDeadline[]`.

25. **check_shipment_compliance** — The audit gate: recomputes every clock and cross-checks address confirmation, label presence, tracking currency, delivery guarantee and claim windows, returning violations/warnings with their consequence. Params: `shipment_id`, `horizon_hours`. Returns a compliance report.

# 5. State & Rules

**Shipment lifecycle.** `create_shipment` → (optionally `validate_address`) → `get_rates` → `buy_label`. A label can only be purchased for a `confirmed:true` shipment; address `warning`/`error` blocks purchase. A shipment may carry a `label_id` after purchase; re-purchasing a second label for the same shipment is refused.

**Ship-date rule.** `ship_date` must be today or in the future relative to `DeskProfile.today`; `buy_label` rejects a past ship date (`ship_date_in_past`).

**Label lifecycle.** `processing` → `completed` (`status`); a `completed` label has a tracking number and a `tracking_status` that starts `unknown` and advances through tracking pulls: `unknown` → `in_transit` → `delivered`, or to `error` (carrier exception / address problem). Money is spent once at purchase (`shipment_cost`).

**Tracking / delivery.** `track_shipment` is the only way a label reaches `delivered` and records proof-of-delivery (`signer` on the delivered event). For a non-guaranteed service, late delivery is a warning. For a `guaranteed_service` rate, a label still not `delivered` more than `delivery_exception_grace_hours` (24 h) past `estimated_delivery_date` becomes a `delivery` deadline violation ("guarantee breach") and opens an exception; the customer may claim the guarantee.

**Pickup rules.** `create_pickup` for a warehouse on a ship date: the pickup window `start_at` must be ≥ `today`, and the window must end no later than `pickup_cutoff_local_time` (15:00 local at the warehouse) on the ship date, else `pickup_after_cutoff`. Only labels already `completed` may be included. A pickup that reached `completed` proves the physical collection of its labels.

**Claim rules.** A claim requires its label `tracking_status == delivered` (`label_not_delivered`). The claim-filing window runs `claim_filing_days` (270 days / 9 months, per FedEx/UPS package claims policy) from `actual_delivery_date` (or, if undelivered, from expected delivery) — filing after expiry returns `claim_window_expired`. One open claim per label (`duplicate_claim`). Once filed, the carrier must respond within `carrier_investigation_days` (30) — `carrier_response_due_at`; that clock is what `list_deadlines` and `check_shipment_compliance` surface. Claim statuses: `pending → in_review → {approved | rejected}` or `settled`.

**Cross-entity rules.** The return-label workflow requires a forward label and reuses its carrier/service; the desk state is reconciled so the forward label and return label both carry tracking. Every mutation and tracking fold is written to the `CarrierEvent` ledger, and `check_shipment_compliance` refuses to certify a shipment whose ledger disagrees with the returned label/tracking state.

**Temporal rule.** All deadlines are derived per call from `DeskProfile.today` and the `policy_windows`; they are never stored, so changing `policy_windows` or advancing `today` moves every clock consistently.

# 6. Reference Data

Ship 10–20 realistic entries per table:

- **carriers** — `carrier_id`, `carrier_code`, `name`, `is_international`: `ups` (UPS / United Parcel Service), `fedex` (FedEx), `usps` (USPS), `dhl_express` (DHL Express), `ontrac`.
- **service_codes** — `carrier_code|service_code|service_type|guaranteed|delivery_days`: `ups|ups_ground|Ground|false|1-5`, `ups|ups_2nd_day_air|2nd Day Air|false|2`, `ups|ups_next_day_air|Next Day Air|true|1`, `fedex|fedex_ground|FedEx Ground|false|1-7`, `fedex|fedex_2day|FedEx 2Day|false|2`, `fedex|fedex_priority_overnight|Priority Overnight|true|1`, `usps|usps_priority_mail|Priority Mail|false|2-4`, `usps|usps_priority_mail_express|Priority Mail Express|true|1-2`, `usps|usps_first_class_package_service|First-Class Package Service|false|2-5`, `dhl_express|dhl_express_easy|DHL Express Easy|true|1-3`.
- **packaging_codes** — `package_code|description`: `package|Cardboard package`, `tube|Cylinder package`, `pallet|Pallets`, `envelope|Flat envelope`, `small_box|Small box`, `medium_box|Medium box`, `large_box|Large box`, `custom|Custom packaging`.
- **weight_units** — `pound`, `kilogram`.
- **dimension_units** — `inch`, `centimeter`.
- **address_validation_statuses** — `verified`, `warning`, `unverified`, `error`.
- **tracking_statuses** — `unknown`, `in_transit`, `error`, `delivered`; and **tracking_codes** (`unknown`→`unknown`, `in_transit`→`LA`/`TR`/`AT`/`IT`, `delivered`→`DE`, exception→`EX`).
- **label_statuses** — `processing`, `completed`, `error`.
- **shipment_label_statuses** (`label_status` filter) — `unlabeled`, `labeled`, `processing`, `error`.
- **claim_reasons** — `package_damaged`, `package_lost`, `package_unreceived`, `item_damaged`, `item_missing`, `delivery_exception`.
- **claim_statuses** — `pending`, `in_review`, `approved`, `rejected`, `settled`.
- **pickup_statuses** — `scheduled`, `confirmed`, `completed`, `canceled`.
- **error_codes** — `field_validation_error`, `no_rates_available`, `shipment_not_confirmed`, `label_generation_error`, `ship_date_in_past`, `pickup_after_cutoff`, `label_not_delivered`, `claim_window_expired`, `duplicate_claim`, `carrier_not_connected`, `shipment_not_found`, `label_not_found`, `carrier_not_found`.
- **deadline_categories** — `ship`, `delivery`, `pickup`, `claim`.
- **customs_item_types** — `gift`, `merchandise`, `documents`, `commercial_sample`, `returned_goods`, `sample`.

# 7. Response Examples

**Success — buy_label** (ShipEngine Label, `utc` timestamps ISO 8601):
```json
{
  "label_id": "se-28529731",
  "status": "completed",
  "shipment_id": "se-28529733",
  "ship_date": "2026-02-16T00:00:00Z",
  "created_at": "2026-02-15T14:32:11.000Z",
  "shipment_cost": { "amount": 17.07, "currency": "usd" },
  "insurance_cost": { "amount": 0, "currency": "usd" },
  "tracking_number": "1Z999AA10123456784",
  "requested_comparison_rate_type": "desktop",
  "rate": {
    "rate_id": "rat_3Y7N8QzZ",
    "carrier_id": "car_4Zq2kXmA",
    "carrier_code": "ups",
    "service_code": "ups_ground",
    "service_type": "Ground",
    "shipping_amount": { "amount": 17.07, "currency": "usd" },
    "delivery_days": 3,
    "delivery_date": "2026-02-19T00:00:00Z",
    "guaranteed_service": false,
    "tracking_required": true,
    "estimated_delivery_datetime": { "date_time": "2026-02-19T18:00:00Z", "type": "unknown" }
  },
  "tracking_status": "in_transit",
  "label_download": {
    "href": "https://api.shipengine.com/v1/labels/se-28529731/download",
    "png": "data:image/png;base64,...",
    "pdf": "https://api.shipengine.com/v1/labels/se-28529731/download/label.pdf",
    "zpl": "https://api.shipengine.com/v1/labels/se-28529731/download/label.zpl"
  }
}
```

**Success — track_shipment** (ShipEngine tracking, delivered):
```json
{
  "tracking_number": "1Z999AA10123456784",
  "status_code": "DE",
  "carrier_code": "ups",
  "tracking_url": "https://www.ups.com/track?tracknum=1Z999AA10123456784",
  "status_description": "Delivered",
  "carrier_status_code": "OK",
  "carrier_status_description": "Delivered",
  "ship_date": "2026-02-16T00:00:00Z",
  "estimated_delivery_date": "2026-02-19T00:00:00Z",
  "actual_delivery_date": "2026-02-19T14:55:00Z",
  "exception_description": null,
  "events": [
    {
      "event_id": "se-28530112",
      "carrier_status_code": "OK",
      "created_at": "2026-02-19T14:55:00Z",
      "occurred_at": "2026-02-19T00:00:00Z",
      "carrier_status_description": "Delivered",
      "status_description": "Delivered",
      "status_code": "DE",
      "city_locality": "Austin",
      "state_province": "TX",
      "postal_code": "78701",
      "country_code": "US",
      "signer": "RECEIVED BY: FRONT DESK"
    },
    {
      "event_id": "se-28530111",
      "carrier_status_code": "SV",
      "created_at": "2026-02-16T08:14:00Z",
      "occurred_at": "2026-02-16T00:00:00Z",
      "carrier_status_description": "Shipment information received",
      "status_description": "Label Created",
      "status_code": "LA",
      "city_locality": "Louisville",
      "state_province": "KY",
      "postal_code": "40213",
      "country_code": "US",
      "signer": null
    }
  ]
}
```

**List envelope — list_shipments** (ShipEngine list convention): a `results` array is returned under its plural key with a `total` and `request_id`:
```json
{
  "shipments": [
    {
      "shipment_id": "se-28529733",
      "name": "Order #1042",
      "carrier_id": "car_4Zq2kXmA",
      "service_code": "ups_ground",
      "ship_date": "2026-02-16T00:00:00Z",
      "ship_to": { "name": "Acme Retail", "street_line1": "100 Congress Ave", "city_locality": "Austin", "state_province": "TX", "postal_code": "78701-3916", "country_code": "US" },
      "ship_from": { "name": "Desk Fulfillment", "street_line1": "1 Inventory Way", "city_locality": "Louisville", "state_province": "KY", "postal_code": "40213", "country_code": "US" },
      "warehouse_id": "whs_2T7kMqBn",
      "confirmed": true,
      "packages": [ { "package_id": "pck_3R9sXzCd", "weight": { "value": 3.2, "unit": "pound" }, "dimensions": { "unit": "inch", "length": 14, "width": 10, "height": 6 }, "package_code": "medium_box" } ],
      "label_id": "se-28529731",
      "comparison_rate_type": "desktop",
      "created_at": "2026-02-15T14:30:00Z",
      "modified_at": "2026-02-15T14:32:11Z"
    }
  ],
  "total": 1,
  "request_id": "prf_7Wn2QdLk",
  "errors": []
}
```

**Error envelope** (ShipEngine error object inside the list/mutation response):
```json
{
  "request_id": "prf_6d8Nl7bY",
  "errors": [
    {
      "error_type": "business_rules_error",
      "error_code": "shipment_not_confirmed",
      "message": "This shipment is not confirmed because the shipping address is unverified.",
      "detail": "Run validate_address on the ship_to address and re-create the shipment before purchasing a label."
    }
  ]
}
```

*Sources relied upon (named, no links):* ShipEngine API documentation and OpenAPI reference (docs.shipengine.com) for entities (Shipment, Package, Rate, Label, ScheduledPickup, Warehouse), endpoint shapes, the `se-`/`lab_`/`rat_`/`pck_`/`whs_`/`sch_` id conventions, tracking `status_code`/`status_description` values, and the request_id/errors envelope; FedEx Ship API and UPS Tracking/Pickup API references for service names, pickup cutoff conventions, tracking events and the proof-of-delivery `signer`; FedEx and UPS package claims policies for the 270-day claim-filing window and carrier investigation response expectation. All fields and statuses in this report trace to those sources.