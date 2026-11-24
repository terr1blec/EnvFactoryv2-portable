## 1. Direction

**SummitAutoParts** is the parts-counter member of the RochesterCollision network: it receives NorthStarCollision’s versioned part orders, reserves and issues stock, and exports versioned shipment confirmations with carrier and tracking data. It fills the parts-fulfillment gap between the body shop and the carrier without owning estimates, repair authorization, rentals or claims.

## 2. Overview

The signed-in operator is a parts-counter clerk at Summit Auto Parts in Rochester, Minnesota, during the 2026 spring storm season. The core workflow is: import a versioned part order from NorthStarCollision, inspect and reserve Summit’s own stock, prepare a shipment, and export a `SHIPPED` confirmation with carrier, tracking number and estimated delivery date. A connected second workflow handles later order versions—quantity changes or cancellation before shipment—and corrections to an already-exported shipment through a new shipment version. Partial shipments and stock shortages are local fulfilment states, not new wire statuses.

There is no public API specification for the fictional Summit Auto Parts. The design therefore adapts verified public inventory and shipping contracts plus documented auto-repair parts-order practice:

- **Tekmetric parts-order practice**: parts orders can be “Repair Order” or “Stock” type; statuses include `Ordered`, `Received`, and `Partially Received`; orders are searchable by repair-order number, vendor, purchase-order number and part number. Summit’s fixed wire statuses remain only `ORDERED` and `CANCELLED`; Tekmetric’s `Received`/`Partially Received` vocabulary is evidence of counter practice, not a wire extension. ([Tekmetric parts-order support](https://support.tekmetric.com/hc/en-us/articles/1500012315162-How-to-Manage-Your-Parts-Orders))
- **Shopify Admin GraphQL inventory states** (2025-04/2026-01): inventory is tracked per item and location with states including `on_hand`, `available`, `reserved`, `committed`, `damaged`, `safety_stock` and `quality_control`; `on_hand` is the sum of the other physical states, and moving `available` to `reserved` reduces available and increases reserved. Summit adapts this to a simpler parts-counter model of `on_hand`, `reserved` and computed `available`. ([Shopify inventory quantities and states](https://shopify.dev/docs/apps/build/orders-fulfillment/inventory-management-apps/manage-quantities-states), [Shopify inventoryLevel](https://shopify.dev/docs/api/admin-graphql/2025-04/queries/inventoryLevel))
- **ShipStation v2 tracking** and **ShipEngine v1 label API** (being rebranded as ShipStation API): shipment records carry a tracking number, carrier code, ship date, estimated delivery date, actual delivery date and nullable exception fields. Summit records these values locally; it does not call a live carrier or label-purchase service. ([ShipStation v2 tracking](https://docs.shipstation.com/tracking), [ShipEngine Create Label](https://www.shipengine.com/docs/reference/create-label/))

PartsTech’s public material describes an auto-parts ordering API connecting shops to suppliers with inventory and purchasing, but no accessible public supplier-side OpenAPI or response schema was found. It is therefore not presented as Summit’s contract.

**Scope exclusions:** no estimate preparation, repair authorization, rental reservation, claims adjudication, carrier label purchase, live tracking webhooks, delivery proof, purchasing/receiving or returns workflow. Part orders are peer-owned; Summit owns only its stock, stock movements, shipment drafts and exported shipment records.

## 3. Entities

### 3.1 Part order and its versions

**PartOrderVersion** is an immutable received copy of one NorthStarCollision wire version. NorthStarCollision owns the order; Summit stores every accepted version verbatim and exposes a local current projection.

| Field | Type / constraint |
|---|---|
| `order_id` | String; stable across all versions of the same order |
| `order_version` | Integer ≥ 1 |
| `predecessor_version` | Integer or null; null only for version 1, otherwise the immediately prior version of the same `order_id` |
| `claim_id` | String; stable across versions |
| `estimate_id` | String reference; carried as sent |
| `estimate_version` | Integer reference; carried as sent |
| `shop_id` | String reference; shared value `SHOP-001` |
| `ship_to` | Exact string as sent; do not normalize or replace from reference data |
| `line_items` | Array; at least one line for a valid order |
| `currency` | Literal `USD` |
| `ordered_at` | ISO 8601 UTC timestamp; fixed across versions |
| `status` | `ORDERED` or `CANCELLED` |

Each order line item:

| Field | Type / constraint |
|---|---|
| `line_number` | Integer; identifies the line within this order version |
| `part_number` | String; e.g. `FO-1042` |
| `description` | String; e.g. `Front bumper cover` |
| `quantity` | Integer ≥ 1 |
| `unit` | `each` or `set` |
| `unit_price` | USD amount with two decimals; the agreed order price, not a catalog lookup |

**PartOrder** is Summit’s local aggregate for one `order_id`: the received versions, the highest `order_version`, the current status, and local projections of reserved, shipped and remaining quantity by line. Local projections are not wire fields.

### 3.2 Stock

**StockItem** is Summit-owned inventory for one part number at the Rochester counter:

| Field | Type / constraint |
|---|---|
| `part_number` | String; unique in the local stock table |
| `description` | String |
| `unit` | `each` or `set` |
| `bin` | String location/bin |
| `on_hand` | Integer ≥ 0; physical units at the location |
| `reserved` | Integer ≥ 0; units allocated to open order lines |
| `available` | Computed `on_hand - reserved`; never negative |

This is a deliberate simplification of Shopify’s state model: Summit has no `committed`, `damaged`, `safety_stock` or `quality_control` buckets unless Draft adds them as local stock states. The source establishes the separation of physical stock from reservation; it does not establish Summit’s exact warehouse policy.

**StockMovement** is a local audit record: movement type `RESERVE`, `RELEASE`, `ISSUE` or `RETURN`, positive integer quantity, part number, optional `order_id`/`shipment_id`, UTC timestamp and reason. It is not part of any wire.

### 3.3 Shipment confirmation and its versions

**ShipmentConfirmationVersion** is a Summit-owned outbound wire record. It records handoff to a carrier, not delivery or vehicle custody.

| Field | Type / constraint |
|---|---|
| `shipment_id` | String; stable across versions of this shipment |
| `shipment_version` | Integer ≥ 1 |
| `predecessor_version` | Integer or null; null only for version 1, otherwise the immediately prior version of the same `shipment_id` |
| `order_id` | String; the part order being fulfilled |
| `claim_id` | String; copied from the order |
| `carrier` | Non-empty string; e.g. `UPS` |
| `tracking_number` | Non-empty string |
| `shipped_at` | ISO 8601 UTC timestamp; fixed across versions |
| `estimated_delivery_date` | Calendar date in America/Chicago, e.g. `2026-04-18` |
| `line_items` | Array; at least one shipped line |
| `status` | `SHIPPED` |

Each shipment line item:

| Field | Type / constraint |
|---|---|
| `line_number` | Integer; must identify an order line in the version being fulfilled |
| `part_number` | String; must match that order line |
| `quantity_shipped` | Integer ≥ 1; quantity in this shipment, not cumulative |
| `unit` | `each` or `set`; must match the order line |

**Shipment** is the local aggregate for one `shipment_id`: all versions, the highest `shipment_version`, and local draft/currentness metadata.

**ShipmentDraft** is a local unsent record. It mirrors the intended shipment fields and additionally stores the local `order_version` it was prepared against, plus a local draft identifier and timestamps. The `order_version` is audit metadata only and must not be added to the shared wire.

### 3.4 Reference records

**Carrier** is a lookup entry for common carrier display names. It is not a closed enum and does not carry credentials or carrier account IDs.

**CustomerShop** is a reference row for `SHOP-001` NorthStarCollision and its default ship-to string. The order’s `ship_to` value is authoritative as sent; the reference row is informational.

## 4. Tools

The two shared handoff operations are fixed:

- **`import_part_order`** — accepts the exact shared part-order payload, validates the version chain, stores every field verbatim, updates the current order projection, and does not create a shipment or change stock by itself. An exact duplicate of the same `order_id` and `order_version` returns a native error with no write; a same-version payload with different values is also refused as a conflicting duplicate. Older versions received after a newer current version are retained as history but do not become current or change stock.
- **`export_shipment_confirmation`** — takes a prepared local shipment draft and emits the exact shared shipment payload. It validates that the draft was prepared against the current order version, that the current order is `ORDERED` and not `CANCELLED`, that every line maps to a current order line with the same part and unit, that `quantity_shipped` is within the remaining ordered quantity and current reservation, and that carrier, tracking, `shipped_at` and `estimated_delivery_date` are present and coherent. On success it assigns the next shipment version, persists an immutable version, converts reserved stock to issued stock, and returns the exported wire. A duplicate export of the same draft/version is refused without a second write.

Supporting capabilities, with local names/signatures left to Draft:

- **Readback:** list/get part orders by `order_id` with an optional version; list stock by `part_number`; list/get shipments by `shipment_id` with an optional version; list unsent shipment drafts. Readback must retain every received or exported wire value, including superseded versions.
- **Stock reservation:** reserve available stock for the current order’s remaining quantities, and release unshipped reservations when an order is cancelled or superseded by a new current version. Reservation may be partial by line; it must never drive `available` below zero. A shortage is a local projection, not a new wire status.
- **Shipment preparation:** create a shipment draft from the current order, edit or discard it before export, and prepare a correction draft from the current exported shipment version. A correction draft copies the prior values, sets the next version and predecessor, and locks `shipped_at` and shipment identity fields.
- **Reference lookup:** parts/stock, carriers and customer shop references.

Do not add a tool solely to seed fixtures, and do not assume any peer write changes Summit’s stock or shipments without the declared import operation.

## 5. State & Rules

### 5.1 Opening state and time

At `2026-04-15T13:00:00Z`, Summit holds no part orders, no shipment drafts and no shipment confirmations. It holds opening stock for `FO-1042` and other local parts; `FO-1042` has `on_hand = 6`, `reserved = 0`, `available = 6`. The future shared examples `PO-2026-0512` and `SHP-2026-0781` are not opening records. The shared assignment and estimate exist in peers, not in Summit’s opening state.

### 5.2 Version acceptance and currentness

- Every accepted version is stored verbatim. `order_version` and `shipment_version` are positive integers; `predecessor_version` is null only for version 1 and otherwise must equal the immediately prior version of the same record ID. A mismatch is refused with no write.
- Currentness is the highest version number for that record ID, never arrival order or timestamp. A late-arriving older version is retained but is not current and has no stock effect.
- A later version transmits full current values. Do not merge partial version fragments.
- Exact duplicate import returns a native error with no write. A conflicting same-version payload is also refused rather than overwriting history.
- `claim_id` and `order_id` are stable across order versions. `shipment_id` and `order_id` are stable across shipment versions. `shipped_at` is fixed across shipment versions. No local metadata may be added to either shared payload. ([shared contract])

### 5.3 Order lifecycle, reservation and cancellation

- Importing an order does not itself reserve or issue stock. Reservation is a separate counter action against the current `ORDERED` order version.
- Reservation is by order line: `reserved` increases and `available` decreases; `on_hand` is unchanged. A reservation may be partial, but a shipment may include only quantities currently reserved. No stock bucket may become negative.
- A new current order version supersedes the prior version. Any unshipped reservation tied to the prior version is released; the operator must reserve against the new version before shipping. This prevents a draft from silently shipping stale quantities.
- `CANCELLED` is terminal for fulfilment: release all unshipped reservation and do not create a shipment. A later higher-version `ORDERED` record purporting to reinstate a cancelled order is outside the declared transition set; preserve it for review but do not auto-reserve or ship it.
- A later order version that would reduce ordered quantity or remove a line below quantities already shipped is inconsistent with known shipment events. Do not create a negative remaining quantity; refuse or hold the version for reconciliation.
- `line_number` is the order-line key. A shipment line must reference an existing current order line with the same `part_number` and `unit`. Added lines require a newer current order version before shipment.

### 5.4 Shipment eligibility and export effects

A shipment may be exported only when all of the following hold:

1. The draft’s local `order_version` equals the current order version; otherwise the draft is stale and must be refreshed or discarded.
2. The current order status is `ORDERED`; a current `CANCELLED` order cannot ship.
3. At least one shipment line is present. Each line maps to a current order line, with matching part number and unit.
4. `quantity_shipped` is an integer ≥ 1, no greater than that line’s remaining ordered quantity, and no greater than the quantity currently reserved for that order line.
5. Cumulative quantities across all current shipment confirmations for the order do not exceed the current order quantities.
6. `carrier` and `tracking_number` are non-empty. Carrier is not a closed enum; common values come from reference data, but a new carrier string is accepted.
7. `shipped_at` is ISO 8601 UTC and does not precede the order’s `ordered_at`.
8. `estimated_delivery_date` is a calendar date in America/Chicago and is not earlier than the America/Chicago calendar date of `shipped_at`.

On successful export, stock moves from `reserved` to issued: `reserved` decreases and `on_hand` decreases by `quantity_shipped`; `available` is unchanged. The exported shipment version is immutable and status is `SHIPPED`. A failure changes neither stock nor shipment history.

The order’s wire status remains `ORDERED` even after full shipment; the wire has no `SHIPPED` order status. Full/partial fulfilment is a local projection only.

### 5.5 Partial shipments

A part order may be fulfilled by multiple shipment confirmations, each with a new `shipment_id`, version 1 and `predecessor_version: null`. Each shipment’s `quantity_shipped` is the quantity in that shipment, not cumulative. The local order projection sums current shipment versions to determine shipped and remaining quantities.

Partial reservation and partial shipment are simulation adaptations. The shared wire has no backorder or partial-order status; do not invent one. A shortage is shown locally against the order line.

### 5.6 Shipment corrections and terminal gaps

- Before export, an unsent shipment draft may be edited or discarded. A known-wrong carrier, tracking number, ETA, quantity or draft line should be fixed locally and never exported as-is.
- After export, a correction uses the same `shipment_id`, a new `shipment_version`, `predecessor_version` equal to the current version, and full current values. `shipped_at` and shipment identity are fixed. The original version remains in history; readback exposes both current and prior versions.
- Carrier, tracking number, ETA and `quantity_shipped` may be corrected through a new shipment version. A quantity increase must first obtain additional reserved stock; a quantity decrease returns the difference to reserved stock when the order line remains open, otherwise to available stock.
- A changed `part_number`, `line_number`, `order_id`, `claim_id` or `shipped_at` is an identity/subject/event-time change, not a normal measurement correction. The shared contract provides no `CANCELLED` or `VOID` shipment status. Do not invent one. Treat such a change as an unsupported shipment replacement path: the draft must be corrected before export; after export, flag the limitation for Draft rather than emitting an undeclared status or silently duplicating the shipment. This is the one unresolved contract gap; it does not block the carrier/tracking correction workflow.
- An exported shipment confirmation is not proof of delivery. No live tracking events, delivery receipts or carrier webhooks are part of this environment.

### 5.7 Dates, units and currency

- `ordered_at` and `shipped_at` are ISO 8601 UTC with `Z`.
- `estimated_delivery_date` is a date-only value in America/Chicago. Do not convert it to UTC or attach an offset.
- Monetary amounts are USD with two decimals; the order carries `unit_price`. Shipment confirmations carry no price or total.
- `quantity`, `quantity_shipped`, `on_hand`, `reserved` and `available` are integers. `unit` is exactly `each` or `set`.
- Do not invent clock skew or a future-event tolerance. The opening instant is exact; future wire examples do not establish opening events.

### 5.8 Refusals and recovery

Refuse without a partial write on: duplicate or conflicting order version; predecessor mismatch; unknown order; cancelled order; stale draft order version; invalid line/part/unit; non-positive or over-remaining quantity; insufficient reserved stock; missing/blank carrier or tracking; invalid `shipped_at`; ETA before ship date; no shipment lines; duplicate shipment export; attempt to change a locked `shipped_at` or identity field through a correction.

Recovery is local: edit or discard an unsent draft; reserve again after a stock shortage; refresh a stale draft after a newer order version; release a superseded reservation; prepare a new shipment version for supported corrections.

## 6. Reference Data

The only shared reference values Summit must preserve are `SHOP-001` NorthStarCollision, part number `FO-1042` front bumper cover, and the carrier/tracking values carried by the future shipment wire. The table below adds a small local opening stock and carrier lookup; these are simulation seeds, not additional shared facts.

### Parts and opening stock

| `part_number` | Description | Unit | Bin | Opening `on_hand` | Opening `reserved` |
|---|---|---|---:|---:|---:|
| `FO-1042` | Front bumper cover | each | A-12 | 6 | 0 |
| `FO-1045` | Front bumper bracket | each | A-13 | 4 | 0 |
| `FD-2210` | Right headlamp assembly | each | B-04 | 2 | 0 |
| `CH-3301` | Left fender liner | each | B-05 | 3 | 0 |
| `SET-BRK-01` | Brake caliper set | set | C-02 | 1 | 0 |

`FO-1042` is the only part needed by the shared future order example. The other rows give the counter a small, non-degenerate stock table and exercise the `each`/`set` unit distinction. Prices are not used to overwrite the order’s `unit_price`.

### Carriers

| `carrier` | Use |
|---|---|
| `UPS` | Parcel carrier; appears in the shared shipment example |
| `FedEx` | Parcel carrier |
| `USPS` | Parcel carrier |

The carrier field is a display string, not a ShipStation `carrier_code` such as `stamps_com`. No carrier account, service code or label credential is stored.

### Customer shop

| `shop_id` | Name | Default `ship_to` |
|---|---|---|
| `SHOP-001` | NorthStarCollision | `NorthStarCollision, 1200 7th St NW, Rochester, MN 55901` |

The order’s `ship_to` is stored as sent; this row is a convenience reference, not a validation constraint.

## 7. Response Examples

No verified Summit Auto Parts API response exists. The shared part-order and shipment wire examples in the brief define the payload keys and values and must be used as-is; do not treat those future examples as opening records. Local list, draft, pagination and error envelopes are left to Draft.

The following are verified source shapes used only to ground inventory and shipment fields. They are not Summit responses and must not be blended into one vendor contract.

### ShipEngine v1 Create Label — trimmed to consequential fields

Source: [ShipEngine Create Label](https://www.shipengine.com/docs/reference/create-label/). The response carries a carrier-specific `carrier_code`, a tracking number, an ISO 8601 ship date, and nullable void fields.

```json
{
  "label_id": "se-392157963",
  "status": "completed",
  "shipment_id": "se-1053748895",
  "ship_date": "2023-12-20T08:00:00Z",
  "tracking_number": "9405511899562082413495",
  "carrier_code": "stamps_com",
  "voided": false,
  "voided_at": null,
  "tracking_status": "in_transit"
}
```

Summit adaptation: the local wire uses `carrier` as a display string (`UPS`), `tracking_number` as a string, and `shipped_at` as the UTC event time. Summit does not purchase labels or expose `label_id`, `carrier_code`, `voided` or `voided_at`.

### ShipStation v2 tracking — trimmed to consequential fields

Source: [ShipStation v2 tracking](https://docs.shipstation.com/tracking). `exception_description` is nullable; the delivery dates are timestamps in the source, while Summit’s wire uses a date-only `estimated_delivery_date`.

```json
{
  "tracking_number": "1Z932R800390810600",
  "status_code": "DE",
  "status_description": "Delivered",
  "carrier_status_code": "D",
  "carrier_status_description": "DELIVERED",
  "shipped_date": "2024-10-25T11:59:03.289Z",
  "estimated_delivery_date": "2024-10-27T11:59:03.289Z",
  "actual_delivery_date": "2024-10-27T11:59:03.289Z",
  "exception_description": null
}
```

Summit adaptation: Summit records only the shipment handoff fields. It does not store tracking events, actual delivery, carrier status codes or exceptions.

### Shopify inventory quantities — trimmed to the states Summit adapts

Source: [Shopify inventory quantities and states](https://shopify.dev/docs/apps/build/orders-fulfillment/inventory-management-apps/manage-quantities-states). The source uses integer quantities per item and location and separates `on_hand` from `available` and `reserved`.

```json
{
  "quantities": [
    { "name": "available", "quantity": 72 },
    { "name": "on_hand", "quantity": 101 },
    { "name": "reserved", "quantity": 0 },
    { "name": "committed", "quantity": 29 }
  ]
}
```

Summit adaptation: the local stock model uses `on_hand`, `reserved` and computed `available`; `committed`, `damaged`, `safety_stock` and `quality_control` are not present unless Draft adds them as local states. The source’s inventory states are general commerce semantics, not an automotive-parts distributor API.