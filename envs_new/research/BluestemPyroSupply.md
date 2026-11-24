1. **Direction**

**BluestemPyroSupply** is the licensed 1.3G distributor’s magazine-clerk console for the 2026 Longview Lake display, filling the lot-allocation and versioned shipment-confirmation segment between Skyline’s product order and Skyline’s magazine receipt.

2. **Overview**

The signed-in operator is Bluestem Pyro Supply’s magazine clerk. The console receives Skyline Pyrotechnics’ versioned product order for SHW-GV-2026-0704, allocates physical 1.3G lots from Bluestem’s own magazine, and issues versioned shipment confirmations naming the exact order version, lot IDs, carrier, vehicle, seal, ship date, line quantities and decimal net explosive weight. Corrections and terminal voids are new versions of the same shipment ID. The console does not own the display, fire-marshal permit, park authorization, magazine receipt, custody transfer, carrier dispatch, pricing/payment or DOT shipping-paper preparation.

Source basis: current ATF licensed-dealer explosives recordkeeping rules in 27 CFR 555.121, 555.124 and 555.127, and current DOT Class 1 classification and shipping-paper rules in 49 CFR 173.50 and 172.202. No public vendor API, OpenAPI document or SDK was found for a fireworks distributor’s order/shipment console; the supplied shared wires are the controlling contract. The regulatory material establishes the business records and units, not a vendor response envelope.

3. **Entities**

**ReceivedProductOrder** — Bluestem’s verbatim copy of Skyline’s order version. Skyline authors it; Bluestem holds each received version. Fields are exactly the shared wire: `order_id`, `order_version` (positive integer), `show_id`, `delivery_site_id`, `magazine_id`, `requested_delivery_date` (calendar date in America/Chicago), `lines` (non-empty array), `total_net_explosive_weight_lb` (decimal pounds), `ordered_at` (instant), `status` (`SUBMITTED` or `CANCELLED`). The highest version for an `order_id` is current; every version is a complete replacement; prior versions remain readable; no predecessor pointer is carried. A `CANCELLED` version retains its lines for readback but cannot be fulfilled.

**ProductOrderLine** — nested in the order: `item_code`, `quantity` (integer each, positive), `unit` (`each`), `hazard_class` (`1.3G`), `unit_new_lb` (decimal pounds per unit). The order’s `total_net_explosive_weight_lb` is the sum of `quantity × unit_new_lb`. The `item_code` is not a lot identifier; physical lots are allocated by Bluestem later.

**StockLot** — Bluestem’s own physical inventory lot, not a peer-owned wire record. Local fields should include `lot_id`, `item_code`, Bluestem’s `storage_magazine_id`, manufacturer and manufacturer lot mark (the ATF record uses manufacturer’s marks of identification), `quantity_on_hand` (integer each), reserved quantity, `unit` (`each`), `hazard_class` (`1.3G`), `unit_new_lb` (decimal), received date and description/size. A single item may have multiple lots; a shipment line draws one lot. `MAG-SKY-02` is the **consignee/delivery magazine**, not Bluestem’s stock magazine.

**ShipmentConfirmation** — Bluestem’s issued, versioned dispatch document. Fields are exactly the shared wire: `shipment_id`, `shipment_version`, `order_id`, `order_version`, `show_id`, `delivery_site_id`, `magazine_id`, `carrier_name`, `vehicle_id`, `seal_number`, `ship_date` (calendar date in America/Chicago), `lines`, `total_net_explosive_weight_lb`, `confirmed_at` (instant), `status` (`SHIPPED` or `VOID`). It names the exact `order_id` + `order_version` it fulfills. The highest `shipment_version` for a `shipment_id` is current; each version is a complete replacement; prior versions remain readable. `VOID` is terminal for that `shipment_id`.

**ShipmentLine** — nested in the shipment: `item_code`, `lot_id`, `quantity` (integer each), `unit` (`each`), `hazard_class` (`1.3G`), `line_new_lb` (decimal line total). `line_new_lb = quantity × unit_new_lb`; `total_net_explosive_weight_lb` is the sum of the line totals. Multiple lines may share an `item_code` when different lots are drawn.

**Local shipment draft/allocation** — unsent local staging record: target `order_id`/`order_version`, mode (new, correction or void), base shipment version, selected lot quantities, carrier/vehicle/seal/ship-date inputs and reservations. It has no wire effect until export. Discarding a draft releases its reservations.

**Local references** — Bluestem’s own distribution magazine(s), carrier/vehicle list, and optionally a customer-compliance record for Skyline carrying the recipient’s ATF license/permit number and manufacturer information needed for 27 CFR 555.124 records. These are local records; they are not additional shared wire fields. The permit wire’s `display_license` should not be assumed to be the recipient’s ATF license number.

4. **Tools**

The two fixed handoff operations are **`import_product_order`** and **`export_shipment_confirmation`**; their wire keys and payload paths are the supplied contract.

**Receive order — `import_product_order`.** Accept the exact product-order wire. Store every received version verbatim and make the highest version current. Validate required fields, positive integer version, non-empty lines, positive integer quantities, unit `each`, hazard class `1.3G`, positive decimal unit weights, the shared item catalog, valid calendar date/instant fields, exact status enum, and that the wire total equals the decimal line sum. An exact duplicate import returns a native error and writes nothing. Re-use of the same `order_id` + `order_version` with any different payload is also a version-conflict error with no write. A higher version, including `CANCELLED`, is accepted. Bluestem does not locally edit a received order version; a producer correction must arrive as a new version.

**Order readback.** Provide lookup by `order_id` or `order_id` + version, and listing by show/status. Readback must retain every wire value, including the lines of a `CANCELLED` version and every superseded version.

**Stock discovery.** List Bluestem’s lots by item code, storage magazine and availability, showing on-hand, reserved and currently available quantities. This is the input source for allocation. Stock lots are local records, not peer wires; the three item codes, hazard class and unit net weights come from the shared reference data.

**Draft and allocation.** Create, update and discard an unsent shipment draft. The clerk selects a received, `SUBMITTED` order version, allocates lot quantities against its lines, and supplies carrier name, vehicle ID, seal number and ship date. Drafting reserves stock but emits no wire record. A discard releases the reservations. A draft whose order version is later superseded or cancelled becomes stale and must be retargeted or discarded before export.

**Export shipment — `export_shipment_confirmation`.** This is the only operation that emits the shipment wire. A new draft produces version 1 with status `SHIPPED`; a correction draft produces the next version with status `SHIPPED`; a void draft produces the next version with status `VOID`. Export must refuse an ineligible order version, a mismatch of show/site/magazine against the named order, an unknown or mismatched lot, insufficient available stock, cumulative over-allocation, a missing required carrier/vehicle/seal field, bad line arithmetic, a stale draft, or a shipment ID already terminated by `VOID`. On success it commits stock, stamps the confirmation instant, and records the dispatch locally. It does not mark magazine receipt or custody.

**Correction and void preparation.** Prepare a correction or terminal void from the current shipment version. A correction is a complete replacement and may change lots, quantities, carrier, vehicle, seal, ship date or a mistaken order reference, subject to the rules below. A void sets `lines` to an empty array and `total_net_explosive_weight_lb` to `0.0`, retains all other order/carrier fields, and is terminal. Both are exported through `export_shipment_confirmation`, not through a separate wire tool.

**Shipment readback.** Provide lookup by `shipment_id` or `shipment_id` + version, and listing by order/show. Readback must retain all versions, including superseded `SHIPPED` versions and `VOID` versions with their retained order/carrier fields.

Refusals are native tool errors, not wire statuses. An exact duplicate import is an error, not a successful no-op receipt.

5. **State & Rules**

**Version identity and currentness.** A positive integer version starts at 1; the highest version for the same business ID is current; a new version is a complete replacement, not a delta; prior versions remain readable; no wire carries a predecessor pointer. For orders, `CANCELLED` retires that version but is version-scoped: a later `SUBMITTED` version could become current. For shipments, `VOID` is terminal for the `shipment_id`; a new shipment ID is required to dispatch again.

**Import integrity.** An exact duplicate of an already-received order version is refused without a write. Re-use of the same `order_id` + `order_version` with different values is also refused without a write. A higher version is not a duplicate and must be accepted even if its status is `CANCELLED`. The console never rewrites a received wire value; producer corrections arrive only as new order versions.

**Order validation.** Required fields must be present. `lines` must be non-empty; quantity must be a positive integer in `each`; `hazard_class` must be `1.3G`; `unit_new_lb` must be positive; the wire total must equal the decimal sum of line quantities times unit weights; `requested_delivery_date` must be a valid America/Chicago calendar date; `ordered_at` must be an instant; status must be exactly `SUBMITTED` or `CANCELLED`. Only the shared catalog items are allocatable. Unknown item codes, wrong units, wrong hazard class or an unknown status are refused.

**Shipment eligibility.** A shipment confirmation must name a received order version whose status is `SUBMITTED`, and its `show_id`, `delivery_site_id` and `magazine_id` must match that order version. The highest order version is current and should be the default for a new shipment. The brief expressly permits shipping only against “a received order version”; whether a new shipment may be issued against a still-`SUBMITTED` superseded version is a local policy choice, but the recommended simulator rule is to require the current version for new fulfillment and permit only corrections to preserve an existing shipment’s original order version. A current `CANCELLED` order version blocks any new shipment.

**Cancellation and stale drafts.** A current `CANCELLED` order version cannot be newly fulfilled. A later order version does not automatically invalidate an already-issued shipment confirmation; cancellation of the order is not a shipment `VOID`. Bluestem may separately correct or void its own shipment version. Any draft targeting a superseded or cancelled order version is stale and must be retargeted or discarded before export. A later `SUBMITTED` order version can become current and be fulfilled.

**Partial and multiple shipments.** An order may be fulfilled by one or more `shipment_id`s. Each confirmation names the exact order version it fulfills and may contain a subset of the order lines. Cumulative live `SHIPPED` quantities per item for that exact order version may not exceed the ordered quantity. Superseded shipment versions and `VOID` shipments do not count. Cumulative comparison across different order versions is not specified by the brief; the recommended rule is exact-version comparison, with any carry-over of prior-version shipments treated as an unresolved policy choice rather than a peer obligation.

**Stock and lot allocation.** Bluestem allocates only 1.3G lots held in its own magazine. `MAG-SKY-02` is the consignee/delivery magazine, not the source magazine. A shipment line’s lot must match the order line’s `item_code`, `hazard_class` (`1.3G`), unit (`each`) and `unit_new_lb`. Available quantity is on-hand minus reserved quantities minus quantities committed to live shipments; cumulative allocation for a lot may not exceed its on-hand quantity. Multiple lines may draw different lots for the same item. Partial shipment from a lot is allowed.

**Line arithmetic and totals.** For a `SHIPPED` version, `lines` is non-empty, each `line_new_lb` equals `quantity × unit_new_lb`, and `total_net_explosive_weight_lb` equals the sum of line totals in decimal pounds. For a `VOID` version, `lines` is an empty array and `total_net_explosive_weight_lb` is `0.0`; the order/carrier fields are retained. No null is used on this wire for lines or totals.

**Carrier, vehicle and seal.** `carrier_name`, `vehicle_id` and `seal_number` are required non-empty strings. The shared contract does not define a format, a carrier reference catalog, or seal uniqueness. A seal is a physical carrier/warehouse custody practice reflected in the confirmation; the reviewed federal sources do not prescribe this wire field. Uniqueness is a local policy choice, not a shared rule.

**Dates, instants and time zone.** `requested_delivery_date` and `ship_date` are `YYYY-MM-DD` calendar dates evaluated in America/Chicago. `ordered_at` and `confirmed_at` are timezone-aware ISO 8601 instants; readback may normalize offset spelling but must preserve the instant. The product-order and shipment wires do not carry `display_date`, `setup_start_at` or `teardown_end_at`; those belong to the permit/site-use wires. No source rule requires `ship_date` to equal `requested_delivery_date`, so a shipment should not be refused solely because it is early or late relative to the request.

**Corrections.** A correction is a new full shipment version. It may fix a mistaken lot, quantity, carrier, vehicle, seal, ship date or order reference, and the prior version remains readable. A correction that preserves the original order version may be used for a non-quantity record correction even after a later order version has arrived. A correction that changes the order reference or increases quantities is new fulfillment and must satisfy the eligibility, stock and cumulative gates against a current `SUBMITTED` target. A correction may not change `shipment_id`, may not turn a `VOID` back into `SHIPPED`, and may not contradict known predecessor facts such as the order having been received.

**Void.** A void is a new version with status `VOID`, empty lines and total `0.0`; it retains the order and carrier fields, and terminates that `shipment_id`. No later version of that ID is permitted. To dispatch the same order again, Bluestem uses a new `shipment_id`. Prior versions remain readable.

**Stock effect of correction/void.** The brief does not state whether a void physically returns product. Recommended local ledger behavior is to make stock follow the live version: export commits quantities, a correction adjusts by the delta, and a void releases the quantities to available. This is a simulator adaptation for recoverability; physical returns and custody reconciliation remain outside the console.

**Authority and custody.** Bluestem ships against the received product order; it does not check or store the fire-marshal permit, the park site authorization, or the display plan. A shipment confirmation does not establish magazine receipt or custody transfer. Skyline records its own magazine receipt at MAG-SKY-02. Bluestem must not record receipt, delivery acceptance, display completion or custody transfer.

**ATF recordkeeping context.** A licensed dealer must keep permanent records of acquisition and disposition and retain them for five years from the transaction or until discontinuance of business ([27 CFR 555.121](https://www.law.cornell.edu/cfr/text/27/555.121)). Acquisition and distribution entries are due not later than the close of the next business day; the distribution record includes the date, manufacturer/importer, manufacturer’s marks, quantity, description and size, and the recipient’s license or permit number ([27 CFR 555.124](https://www.law.cornell.edu/cfr/text/27/555.124)). The dealer also keeps a daily summary by magazine showing total quantity received, removed and remaining on hand by manufacturer name or brand ([27 CFR 555.127](https://www.law.cornell.edu/cfr/text/27/555.127)). The shipment wire does not carry manufacturer, marks, description/size or recipient license, so those remain local stock/customer records; they must not be added to the shared wire.

**Hazard class and NEW.** Division 1.3 covers explosives with a fire hazard and a minor blast or projection hazard, but not a mass explosion hazard ([49 CFR 173.50](https://www.law.cornell.edu/cfr/text/49/173.50)). The shared items are the display-fireworks 1.3G catalog. “NEW” in this environment means decimal pounds; line and total values are net explosive weight for the shipment, not package gross weight.

**Shipping paper is separate.** For Class 1 materials, the shipping paper quantity must be the net explosive mass, and the shipping description includes the UN identification number, proper shipping name, hazard class/division and total quantity ([49 CFR 172.202](https://www.law.cornell.edu/cfr/text/49/172.202)). The shipment confirmation wire is a commercial dispatch confirmation, not a DOT shipping paper; UN numbers, proper shipping names and package counts are outside this wire. Do not add them.

**Opening state.** At 2026-06-22T14:00:00Z there is no product order and no shipment confirmation. Stock lots, Bluestem’s own magazine references, carrier/vehicle references and an optional customer-compliance record may be seeded locally. The future `ORD-2026-0451`, `SHP-2026-0451` and example lot IDs are later workflow values, not opening records. USD is unused because the wires carry no prices, taxes or payments.

**Unresolved or adaptation points.** The brief does not settle cumulative carry-over across different order versions, automatic invalidation of prior shipments when an order is cancelled, the exact stock treatment of a void, seal-number uniqueness, or the mapping from the recipient’s `display_license` to its ATF license/permit number. These are marked as local policy choices or unknowns, not as vendor facts.

6. **Reference Data**

Shared records used by Bluestem:

| ID | Meaning | Attributes |
|---|---|---|
| `SITE-LLP-04` | Longview Lake Park, North Lawn and Boat Ramp 4 | Delivery site; shared by all members |
| `SHW-GV-2026-0704` | Grandview Independence Day Display 2026 | Show identity; shared by all members |
| `MAG-SKY-02` | Skyline Pyrotechnics Magazine 2 | Consignee/delivery magazine; not Bluestem’s stock location |
| `SHELL-8-BROCADE` | 8 in brocade aerial shell | `1.3G`, unit `each`, `unit_new_lb` 4.25 |
| `SHELL-6-PEONY` | 6 in peony aerial shell | `1.3G`, unit `each`, `unit_new_lb` 2.10 |
| `CAKE-25S` | 25-shot cake | `1.3G`, unit `each`, `unit_new_lb` 0.85 |

Local prerequisites: at least one Bluestem distribution magazine distinct from MAG-SKY-02; enough stock lots per item to support a partial shipment and a multi-lot allocation; carrier/vehicle references; and, if the simulator models the full 27 CFR 555.124 disposition record, a local customer-compliance record for Skyline. The future example lot IDs `LOT-26-0714-A/B/C` are illustrative shipment values, not mandatory opening fixtures. The access codes GATE-3, HYDRANT-N2 and TEMP-FENCE-24 are Skyline/LongviewParks references and are not used by Bluestem.

7. **Response Examples**

No public API, OpenAPI document or SDK response schema was found for a fireworks distributor’s order/shipment console. The only verified wire shapes are the supplied shared contracts; local record/list/pagination/error JSON is left to Draft.

- The supplied `export_product_order` example is the exact `import_product_order` shape; preserve its keys and values verbatim when that order is later received.
- The supplied `export_shipment_confirmation` example is the exact `SHIPPED` shape, including the three lot lines, carrier/vehicle/seal fields, ship date, decimal line weights and total `194.6`. Preserve the keys and values when that later workflow is enacted.
- A `VOID` version uses the same keys with `lines: []`, `total_net_explosive_weight_lb: 0.0`, status `VOID`, and all other order/carrier fields retained. There are no nulls in this wire.
- A correction uses the same keys with the next `shipment_version`, status `SHIPPED`, a complete replacement line set and the new confirmation instant. Prior versions remain readable.

Regulatory record elements, not API responses: the dealer disposition record contains date of disposition, manufacturer/importer, manufacturer’s marks, quantity, description and size, and recipient license/permit number ([27 CFR 555.124](https://www.law.cornell.edu/cfr/text/27/555.124)); the daily magazine summary contains manufacturer name/brand, total received, total removed and total remaining ([27 CFR 555.127](https://www.law.cornell.edu/cfr/text/27/555.127)); the Class 1 shipping paper contains UN number, proper shipping name, hazard class/division and net explosive mass ([49 CFR 172.202](https://www.law.cornell.edu/cfr/text/49/172.202)). These are source record fields, not additional shipment-wire keys.