1. **Direction**
MeridianMarineParts fills the parts-supply and shipment-confirmation leg of SablePointHarbor: TidewaterBoatyard’s repair work creates part orders, and Meridian reserves stock and confirms what shipped, what is backordered, and what was corrected or voided. It is deliberately not a repair yard, marina office, surveyor or insurer.

2. **Overview**
MeridianMarineParts is the parts-counter manager workspace for Meridian Marine Parts, an independent distributor serving Tidewater Boatyard at Sable Point Harbor, Maine, during the 2026 spring commissioning. The single signed-in operator imports Tidewater’s versioned part orders, allocates catalog stock, and drafts and exports versioned shipment confirmations with carrier/tracking, partial-shipment and backorder values, plus correction and void history. No public API specification or product/version exists for this fictional distributor; the fixed wire contract is the supplied SablePointHarbor handoff. Business semantics are adapted from ASC X12 855/856, inventory reservation/allocation practice, and carrier label/void APIs, and are not presented as Meridian endpoints. Scope excludes yard work orders and repairs, supplier purchase orders, pricing/billing, returns, marina launch decisions, surveys and insurance underwriting.

3. **Entities**

- **PartOrderVersion** — Tidewater-authored, Meridian-custodial received record. The wire has no status field; do not add `ORDERED`, `CANCELLED` or similar. Business ID `part_order_id` is fixed across revisions. Fields: `part_order_id` (string), `revision` (integer ≥1), `previous_revision` (integer or null; null only for revision 1), `work_order_id` (opaque string, fixed across revisions), `vessel_id` (shared-register reference, fixed across revisions), `lines` (non-empty array), `requested_ship_date` (calendar date), `ordered_at` (ISO 8601 UTC timestamp ending `Z`). Each line: `line_no` (integer), `part_number` (opaque string), `description` (string), `quantity` (integer > 0), `unit` (`ea`). Local-only: `received_at`, derived `is_current`, derived fulfillment state. No price, currency, ship-to, owner, slip or policy field exists on this wire.

- **ShipmentConfirmationVersion** — Meridian-authored exported wire record. Fields: `shipment_id` (Meridian-assigned business ID, fixed across revisions), `revision` (integer ≥1), `previous_revision` (integer or null), `part_order_id` (fixed reference), `part_order_revision` (integer ≥1; the order version this shipment actually fulfilled), `carrier` (non-empty string; not a closed enum), `tracking_number` (string), `status` (closed enum in Reference Data), `shipped_at` (ISO 8601 UTC timestamp ending `Z`), and `lines` (non-empty array). Each shipment line: `line_no`, `part_number`, `quantity_shipped` (integer ≥0), `quantity_backordered` (integer ≥0), `unit` (`ea`). Local-only: `exported_at`, derived `is_current`, `superseded_by_revision`, `void_reason`. No `ship_date`, `tracking_url`, `service_code`, delivery date, price or currency field exists on this wire.

- **ShipmentDraft** — local unsent record; same content fields as the shipment wire plus `draft_id`, nullable `shipment_id` (null for a new shipment), nullable `base_revision`, `created_at`, `updated_at` and draft state. A draft is not a wire revision, is invisible to Tidewater, and consumes no revision number until exported.

- **PartCatalogItem / StockPosition** — Meridian-owned stock record. Fields: `part_number` (unique string), `description`, `unit` (`ea`), `on_hand_qty` (integer ≥0), `reserved_qty` (integer ≥0), derived `available_qty` = `on_hand_qty − reserved_qty`, and `bin_location`. No price or supplier purchase-order relationship is required.

- **StockAllocation** — local reservation against a specific imported order version and line. Fields: `allocation_id`, `part_order_id`, `part_order_revision`, `line_no`, `part_number`, `quantity_allocated` (integer ≥0), `quantity_backordered` (integer ≥0), local status (`ACTIVE`, `RELEASED`, `STALE`), `allocated_at`, `updated_at`. It never crosses the wire.

- **StockMovement** — local append-only audit of stock effects. Fields: `movement_id`, `part_number`, `quantity_delta` (signed integer), `reason` (`RECEIPT`, `SHIPMENT`, `SHIPMENT_VOID`, `ADJUSTMENT`), `reference_type`, `reference_id`, `occurred_at`, optional `note`.

- **VesselReference** — read-only subset of the shared vessel register used to validate `vessel_id`. Fields: `vessel_id`, `vessel_name`, `vessel_type`, `vessel_length_ft` (decimal feet), `owner_id`, `home_slip_code`. Meridian must not create vessels, owners, slips or policies from a wire.

Relationships: one `PartOrderVersion` has one or more lines; many `ShipmentConfirmationVersion` records may fulfil one `part_order_id`, each naming the exact `part_order_revision` it fulfilled; allocations and stock movements are local supporting records. The business ID, not a local database ID, is the durable identity.

4. **Tools**

Fixed handoff edge:

- **`import_part_order`** — receives Tidewater’s exact flat payload. It is the only way a part order enters Meridian and stores every wire value without editing. It accepts later revisions and out-of-order arrivals, derives currentness by highest revision held, and rejects exact duplicate imports with a native error and no write. Same `part_order_id` + same `revision` with different content is a conflict, no write. Invalid revision/predecessor, unknown vessel, a later revision changing `vessel_id` or `work_order_id`, invalid line/unit/date/timestamp, or a future-dated `ordered_at` are refused with no write. Unknown `part_number` values are not refused; they become non-stock/backorder lines until a catalog receipt exists. It never creates a part order on Tidewater’s behalf.

- **`export_shipment_confirmation`** — the only producing edge to Tidewater. It turns an unsent shipment draft into the next wire revision, assigns `revision` and `previous_revision` server-side, validates the exact payload and stock/order conditions, writes the immutable shipment record, and commits the shipment’s stock effect. It does not emit a duplicate or a second revision for an already-exported draft. Refusals write no wire and no stock movement. Local audit fields stay outside the payload.

Necessary local capabilities (names are proposals except the fixed handoff tools):

- **Read part orders** (`list_part_orders` / `get_part_order`): lookup by `part_order_id`, `vessel_id`, `work_order_id`, `current_only`; return every stored wire field, all revisions, and currentness.
- **Preview/allocate stock** (`preview_allocation` / `allocate_part_order`): identify the current order revision, reserve available stock by a deterministic local order, and return allocated and backordered quantities per line. Re-running for the same revision must reconcile, not double-reserve. A later order revision releases or marks the prior unshipped allocation stale.
- **Read stock** (`list_part_catalog` / `get_stock_position`): show on-hand, reserved, available and bin by `part_number`.
- **Record inbound stock** (`record_stock_receipt`): increase on-hand for an existing or new catalog part, create a `RECEIPT` movement, and make stock available for a later allocation. This is a stock operation, not a supplier purchase order. A reversing adjustment is optional but should exist if Draft supports receipt correction.
- **Save/discard shipment draft** (`save_shipment_draft` / `discard_shipment_draft`): build or edit an unsent shipment revision, or discard it before export. Discarding releases any tentative reservation and leaves the prior exported revision current.
- **Read shipments and drafts** (`list_shipments` / `get_shipment` / `list_shipment_drafts`): lookup by `shipment_id`, `part_order_id`, `status`, `current_only`; return wire values and local currentness/void links.
- **Correction/void path**: a quantity or tracking correction is a new draft revision of the same shipment and is exported normally; a date correction is a `VOIDED` revision followed by a corrected reissue. A dedicated prepare-void command is optional if the draft/export path can express the `VOIDED` status.

Do not add create-part-order, edit-received-part-order, supplier purchase-order, pricing/billing, returns, carrier rate-shopping, label-purchase, delivery-tracking, marina-launch, survey or insurance operations. No Meridian tool writes Tidewater’s inbox or work order.

5. **State & Rules**

5.1 **Version identity and currentness**
Every business wire has its own integer revision starting at 1 and `previous_revision` naming the immediate predecessor of the same business ID or null. A shipment revision 2 is not a part-order revision 2. Receivers store all revisions, treat the highest revision held as current regardless of arrival order or timestamps, and never make a replaced revision current again. A later-arriving lower revision is retained as history, not current. Exact duplicate import is a native error with no write; a same-revision different-content import is a conflict with no write.

5.2 **Part-order acceptance**
A new `part_order_id` creates a record. An existing ID accepts a higher or missing historical revision if `previous_revision` is the immediate predecessor; a revision 1 with non-null predecessor, or a revision whose predecessor is not `revision − 1`, is invalid. `vessel_id` must resolve to the shared register, and `vessel_id`/`work_order_id` are immutable across revisions. Lines must be non-empty, uniquely numbered, with integer `quantity` > 0 and unit `ea`; `requested_ship_date` is a calendar date and `ordered_at` is a UTC `Z` timestamp. The part-order wire has no status or withdrawal field, so Meridian cannot signal cancellation; it accepts a later legal revision and preserves the earlier versions. The supplied `PO-2026-0187` is dated `2026-04-07T14:10:00Z`, after the `2026-04-06T12:00:00Z` opening, and is not an opening record.

5.3 **Order-to-shipment lifecycle**
A new shipment draft must reference the current part-order revision. A correction or void of an already-exported shipment retains the order revision it originally fulfilled, even if a later order revision now exists. Shipment lines must correspond exactly to the referenced order’s lines; use `0` shipped and `0` backordered for a line not in this dispatch. For each line, `quantity_shipped + quantity_backordered` must equal the remaining unshipped quantity of that order line after other current, non-voided shipments. Cumulative non-voided shipped quantity must not exceed the order quantity. `PARTIAL` means at least one line has a positive backorder and at least one line shipped; `SHIPPED` means all backorders are zero. A later dispatch of a backordered balance is a new `shipment_id`, not a revision of the original: the original `PARTIAL` record remains historical. X12 855 uses the equivalent business concepts of “Item Accepted – Partial Shipment, Balance Backordered” (`BP`) and “Item Backordered” (`IB`), and X12 856’s SN1 segment carries units shipped, unit of measure, quantity shipped to date and quantity ordered ([X12 855 codes](https://ediacademy.com/blog/x12-855-ack-line-item-status-code/); [X12 856 SN1](https://zenbridge.io/edi-dictionary/X12/4010/856-ship-notice-manifest/segment/SN1-30/)).

5.4 **Stock allocation**
`available_qty = on_hand_qty − reserved_qty`. Allocation reserves only available stock; the remainder becomes `quantity_backordered`. This follows the reservation model in which outstanding reservations reduce salable quantity and a shipment clears the reservation while deducting on-hand quantity ([Adobe Commerce reservations](https://experienceleague.adobe.com/en/docs/commerce-admin/inventory/basics/selection-reservations)). NetSuite’s “Available Quantity” strategy likewise allows a partial allocation now and the remainder later, while “Complete Quantity” waits for the full line ([NetSuite allocation strategies](https://docs.oracle.com/en/cloud/saas/netsuite/ns-oracle-help/section_156433189079.html)). Meridian’s deterministic allocation order is a simulator choice; FIFO by `ordered_at`, then `part_order_id`, then `line_no` is a reasonable local policy, not a source requirement. A later order revision makes unshipped allocations stale; reallocate against the current revision. A receipt does not itself create a shipment.

5.5 **Shipment stock effects**
Exporting a non-voided shipment decrements `on_hand_qty` by each `quantity_shipped`, clears the corresponding reservation, and records `SHIPMENT` movements; backordered quantities remain unallocated. A `VOIDED` revision is terminal for that revision, reverses the stock effect of the revision it replaces, and restores the reservation/remaining order quantity so a corrected reissue can commit it again. A corrected reissue re-applies the stock effect; the net effect equals the corrected quantity. A true cancellation with no reissue leaves stock restored and the order balance open. These stock-ledger rules are simulator adaptations built on the reservation/deduction model, not a Meridian vendor API.

5.6 **Corrections, voids and terminal paths**

| Change | Required path | Event date | Stock effect |
|---|---|---|---|
| `quantity_shipped` / `quantity_backordered` measurement | Next revision of same `shipment_id` | Keep original `shipped_at` | Adjust committed quantity and backorder |
| `carrier` / `tracking_number` typo | Next revision of same `shipment_id` | Keep original `shipped_at` | None |
| Mistyped `shipped_at` | `VOIDED` revision, then corrected reissue at next revision of same `shipment_id` | Use the true dispatch time on reissue | Reverse, then re-apply |
| Wrong `part_order_id` or `part_order_revision` | Terminal `VOIDED` on the wrong shipment; issue a new `shipment_id` for the correct order | New shipment’s true dispatch time | Reverse wrong record; apply correct record |
| True cancellation | Terminal `VOIDED`, no reissue | Retain original event time for audit | Restore stock and open order balance |
| Known-wrong unsent content | Edit or discard the draft | No wire event | Release tentative reservation |

A `VOIDED` revision retains its lines for audit but receivers must not count them toward fulfilment. It cannot become current again, but a higher revision may be a corrected reissue under the same business ID; the reissue’s `previous_revision` points at the voided revision. A wrong part-order reference is not treated as a mutable field because the shared contract says a wire’s part-order reference stays fixed across revisions; the correct fulfilment is a different shipment event. ShipEngine’s label-void behavior supports the same terminal shape: a voided label cannot be unvoided, and a new label can be created if needed ([ShipEngine void](https://www.shipengine.com/docs/labels/voiding/)).

5.7 **Drafts and recipient visibility**
Drafts are local and unsent. Editing or discarding a draft does not create a wire revision, does not change the current exported revision, and does not reach Tidewater. Only `export_shipment_confirmation` creates the recipient-visible record. The opening has no part orders, shipments, drafts or allocations; only the catalog/stock and shared vessel reference exist.

5.8 **Time, dates and units**
All calendar dates are evaluated in `America/New_York`; all wire timestamps are ISO 8601 UTC ending `Z`. `requested_ship_date` is a calendar date; `ordered_at` and `shipped_at` are event timestamps. `shipped_at` must not be later than the export time, and a future-dated `ordered_at` must not be processed as though the event already occurred. The season is 2026-04-01 through 2026-06-15, but the brief does not make the season a hard eligibility filter for every shipment. Quantities are integer counts with unit `ea`; there are no money fields on this member’s wires, so the shared USD/cents rule is not exercised.

5.9 **Refusals and recovery**
Unknown order or revision, stale order revision for a new shipment, line not in the order, duplicate line number, invalid unit, over-shipment, insufficient available stock, future `shipped_at`, missing draft, and attempts to edit an exported revision are refused with no wire write. Recovery is: correct/discard the draft; allocate or receive stock; use the current order revision; void and reissue for a date error; or void terminally and issue a new shipment for a wrong part-order reference. A refused export writes neither a wire nor a stock movement.

5.10 **Known shared-contract tension**
The shared brief says references such as vessel, work order and part order stay fixed across revisions, but also says a mistyped vessel can be corrected by withdrawal and reissue under the same business ID. Meridian’s shipment wire has no `vessel_id`; its part-order wire has `vessel_id` and `work_order_id` but no withdrawal/status field. This report treats those part-order references as immutable and refuses a later revision that changes them; a producer needing a different vessel would need a new `part_order_id`. This is a shared-contract limitation for a rare correction path, not a Meridian-only waiver, and should be confirmed by Draft/contract owner. No core Meridian workflow depends on changing a vessel.

6. **Reference Data**

**VesselReference** — read-only shared register rows relevant to part orders. Meridian validates `vessel_id`; it never creates a vessel, owner, slip or policy.

| vessel_id | vessel_name | vessel_type | vessel_length_ft | owner_id | home_slip_code |
|---|---|---|---|---|---|
| VSL-0107 | Aster | sloop | 32.5 | OWN-0231 | B-14 |
| VSL-0114 | Gull | powerboat | 27 | OWN-0288 | C-06 |

**PartCatalogItem** — local opening catalog and stock. These quantities are local fixture choices, not shared facts; they are set so a future order for two `IMP-855-001` units yields one shipped and one backordered if that case is realized.

| part_number | description | unit | on_hand_qty | reserved_qty | available_qty | bin_location |
|---|---|---|---|---|---|---|
| PSS-SEAL-200 | PSS shaft seal, 2 in | ea | 3 | 0 | 3 | A-03 |
| IMP-855-001 | Raw-water impeller kit | ea | 1 | 0 | 1 | B-07 |
| ZNC-ANODE-01 | Zinc anode, 1 in | ea | 12 | 0 | 12 | C-01 |
| OIL-FLT-302 | Oil filter, Yanmar 3YM | ea | 6 | 0 | 6 | B-04 |

**Unit** — closed wire unit: `ea`.

**Shipment status** — closed wire enum: `SHIPPED`, `PARTIAL`, `VOIDED`.

`carrier` is not a closed catalog in the supplied wire. Preserve the producer/operator string; representative values are `UPS` (supplied example), `FedEx` and `USPS`. Do not convert it to a carrier code or add a service code. `work_order_id` and `part_number` are opaque strings, not reference tables. No policy, owner, slip or work-order fixture is needed.

Opening state: Meridian holds the catalog/stock above and the shared vessel register, and no part orders, shipments, shipment drafts or allocations. The supplied `PO-2026-0187` and `SHP-2026-0331` are future illustrative wires, not opening records; do not seed them. Part orders are peer-owned and arrive only through `import_part_order`; new revisions arrive the same way. The catalog is Meridian-owned and may change through stock receipt; it is not a closed eligibility list because an unknown part can be accepted as a backorder-only line.

7. **Response Examples**

No verified public response shape exists for MeridianMarineParts; it is a fictional distributor with no published API. The exact Meridian wire shape is the supplied SablePointHarbor handoff, including the fixed keys for `import_part_order` and `export_shipment_confirmation`. The supplied shipment example `SHP-2026-0331` is a future `2026-04-09` example with `PARTIAL` status and a one-unit impeller backorder; the supplied `PO-2026-0187` is a future `2026-04-07` order. Neither is present at the `2026-04-06T12:00:00Z` opening. Local list, pagination and error JSON remain unverified and should be left to Draft.

Verified source shapes below are business-semantic evidence, not Meridian endpoints.

ShipEngine `POST /v1/labels` response excerpt — shows carrier/tracking and the active-label `voided`/`voided_at` pair ([ShipEngine create label](https://www.shipengine.com/docs/reference/create-label/)):

```json
{
  "label_id": "se-392157963",
  "status": "completed",
  "shipment_id": "se-1053748895",
  "ship_date": "2023-12-20T08:00:00Z",
  "tracking_number": "9405511899562082413495",
  "carrier_code": "stamps_com",
  "voided": false,
  "voided_at": null
}
```

ShipEngine `PUT /v1/labels/:label_id/void` response — shows a terminal void outcome and the need for a new label rather than unvoiding ([ShipEngine void](https://www.shipengine.com/docs/labels/voiding/)):

```json
{
  "approved": true,
  "message": "Request for refund submitted. This label has been voided."
}
```

ASC X12 855 ACK line-status codes — the partial/backorder vocabulary adapted by the shipment status enum ([X12 855 codes](https://ediacademy.com/blog/x12-855-ack-line-item-status-code/)):

| code | meaning |
|---|---|
| BP | Item Accepted – Partial Shipment, Balance Backordered |
| IB | Item Backordered |

ASC X12 4010 856 SN1 item-detail fields — shipment quantities are line-level and reconcilable to ordered quantity ([X12 856 SN1](https://zenbridge.io/edi-dictionary/X12/4010/856-ship-notice-manifest/segment/SN1-30/)):

| element | meaning | requirement |
|---|---|---|
| SN102 / 382 | Number of Units Shipped | mandatory |
| SN103 / 355 | Unit or Basis for Measurement Code | mandatory |
| SN104 / 646 | Quantity Shipped to Date | optional |
| SN105 / 330 | Quantity Ordered | optional |

Adaptation note: X12 uses decimal quantities and coded units; Meridian’s fixed wire uses integer counts and unit `ea`. ShipEngine uses `carrier_code` and label-level void fields; Meridian’s wire uses a free-string `carrier` and a revision-level `status`. Do not map these source fields one-to-one or add source-only fields to the Meridian payload.