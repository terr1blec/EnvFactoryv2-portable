1. **Direction**
OrderLedger — Fernwood Ceramics' seller order book for the Hollis Street parcel-shop workflow: it holds the order and line status and USD amounts for FC-2291, mirrors the returns counter's confirmed return, and moves the order from fulfilled to refunded or replaced only against a live confirmed return reference. It fills the gap at the end of the chain — every existing parcel-shop member (ParcelCounter, CarrierLink, DeliveryDesk, ClaimsDesk, ReturnsDesk) produces evidence, but no member owns the seller's own money-and-status record where a confirmed return actually becomes a refund or replacement.

2. **Overview**
One signed-in operator — the Fernwood Ceramics order-book clerk in Linden Hill, Dayton, Ohio — works the seller's order book: orders arrive from the seller's own storefront with their lines and USD amounts, each line is marked fulfilled, and when the parcel shop's returns counter confirms a return the clerk records the return-linked adjustment (refund or replacement) that cites that confirmed return reference, then reads back the resulting order status and refunded total. The opening case is order FC-2291, a paid and fulfilled six-piece mug set sold to a customer in Columbus, Ohio; at 2026-07-20T14:00Z there is no confirmed return, no adjustment, no claim and no label anywhere in the shop workflow.

No public API specification exists for "a ceramics seller's order book"; this member is an **adaptation**, not a vendor endpoint. Its business semantics are grounded in the documented returns-and-refunds behaviour of hosted commerce platforms — primarily the **Shopify Admin API returns and refunds model (2023-04 onward, e.g. 2024-01)**: a `Return` has its own lifecycle (`REQUESTED` → `OPEN` → `CLOSED` / `DECLINED`), the refund is a separate object created after the return is closed, refund line items carry a `restockType` of `RETURN`, order `financialStatus` and `fulfillmentStatus` are separate enums, and each line item exposes a `refundableQuantity` that shrinks with each refund — with **WooCommerce REST API v3 order refunds** (`amount`, `reason`, `line_items`, order status `refunded`) as corroboration. Field names, local references, status catalogs and refusal codes below are simulator-local choices unless marked as source-grounded.

Scope and exclusions (once): OrderLedger owns order headers, order lines, fulfilled/refunded/replaced quantities, USD merchandise amounts, the mirrored confirmed-return fact, the adjustment and its correction/reversal history, and the derived order status. It does **not** capture or refund payments (no card or processor call), does not decide claims, does not confirm or refuse returns, does not produce tracking, and does not create a replacement parcel — a replacement is recorded here as a quantity with a note, and any replacement parcel is a new parcel the clerk takes to ParcelCounter citing the same order reference.

3. **Entities**

**SellerOrder** — the seller's record of one customer order, owned here and keyed by `order_reference` (the value ParcelCounter and ReturnsDesk cite).
- `order_reference`: string, format `FC-\d{4}` (local convention; FC-2291 is fixed by the brief). **Immutable after creation** — other members cite it, so a wrong reference is handled by voiding and re-recording, never by renaming.
- `placed_at_utc` (ISO 8601 instant) and `placed_local_date` (`YYYY-MM-DD`, America/New_York); `sales_channel` (closed local set, e.g. `website`, `studio_sale`, `market_stall`).
- `customer_name`, `customer_email` (optional), `ship_to_line1`, `ship_to_city`, `ship_to_state`, `ship_to_postal_code`, `ship_to_country` (`US`). FC-2291 ships to Columbus, Ohio (fixed); the customer name and street address are Draft's fixture choice, chosen consistently with the other members' recipient.
- Money, all `USD`, decimals with 2 dp, non-negative: `subtotal_usd`, `shipping_usd`, `tax_usd`, `total_usd`, `amount_paid_usd`, and derived `refunded_usd` (sum of live refunds).
- `financial_status`: `paid` | `partially_refunded` | `refunded` | `voided` (source-grounded enum family from Shopify `OrderFinancialStatus`, reduced to the values this desk can reach).
- `fulfillment_status`: `unfulfilled` | `partially_fulfilled` | `fulfilled` (source-grounded family).
- `order_status` (derived, local): `fulfilled` | `partially_refunded` | `refunded` | `partially_replaced` | `replaced` | `voided` — the single label the seller reads when asking "is FC-2291 still simply fulfilled?".
- `note`, `revision`, `created_at_utc`, `updated_at_utc`.

**OrderLine** — one ordered item with its quantity and USD value; the unit an adjustment consumes.
- `order_reference` + `line_number` (positive integer, 1-based) identify it.
- `sku` (e.g. `FC-MUGSET6`), `description` (e.g. "Six-piece stoneware mug set"), `quantity` (positive integer; FC-2291 = 1 set), `unit_price_usd`, `line_total_usd` (= `unit_price_usd × quantity`).
- `fulfilled_quantity`, `refunded_quantity`, `replaced_quantity`, and derived `refundable_quantity` = `fulfilled_quantity − refunded_quantity − replaced_quantity`.
- `line_status` (derived): `ordered` | `fulfilled` | `partially_refunded` | `refunded` | `partially_replaced` | `replaced`.
- Opening fixture for FC-2291: line 1, `FC-MUGSET6`, "Six-piece stoneware mug set", quantity 1, `unit_price_usd` 84.00, `line_total_usd` 84.00, fulfilled 1, refunded 0, replaced 0, refundable 1. Header: `subtotal_usd` 84.00, `shipping_usd` 12.00, `tax_usd` 0.00, `total_usd` 96.00, `amount_paid_usd` 96.00, `financial_status` `paid`, `fulfillment_status` `fulfilled`, `order_status` `fulfilled`. These amounts are **fixture values**, not a tax or pricing rule (see §5).

**ConfirmedReturnRecord** — the local mirror of one ReturnsDesk confirmed return; the *only* evidence that may authorise an adjustment.
- `confirmed_return_reference` (peer-owned, the key the seller carries), `return_case_reference`, `return_authorisation_reference`, `shipment_reference` (the shop shipment reference, the claims key), `order_reference` (must resolve to an order in this book).
- `confirmed_local_date`, `confirmed_at_utc`, `confirmed_items`: ordered list of `{item_description, quantity, condition_code}` — quantities positive integers, `condition_code` carried verbatim from the returns counter (representative values: `damaged_in_transit`, `salable`, `incomplete`).
- `authorised_amount_usd`: the USD ceiling copied from the authorisation; caps the total refunded against this confirmed return.
- `peer_status`: `live` | `void`; `void_reason_code`, `voided_at_utc`; `revision`, `recorded_at_utc`.
- An adjustment that is live but whose confirmed return is `void` is flagged `reversal_required`.

**ReturnAdjustment** — one return-linked adjustment on one order line, the record the seller's book is really about.
- `adjustment_reference` (minted here, e.g. `ADJ-0001`), `order_reference`, `line_number`, `confirmed_return_reference`, `confirmed_item_description` (copied from the matched confirmed item).
- `resolution_type`: `refund` | `replacement` (closed). `quantity` positive integer. `amount_usd` (0.00 for a replacement; positive for a refund).
- `reason_code` and `adjustment_note`; `recorded_local_date`, `recorded_at_utc`.
- `status`: `live` | `reversed` | `reversal_required`; `revision`; ordered `corrections` (each with `correction_reference`, `reason_code`, `note`, changed-field snapshot, `corrected_at_utc`, `corrected_by` label); `reversal` (reference, reason code, note, `reversed_at_utc`, USD delta).
- Consumption key: (`confirmed_return_reference`, `confirmed_item_description`) — the quantity consumed against one confirmed item across all live adjustments may never exceed that item's confirmed quantity.

**OrderEvent** — append-only audit trail (`event_id`, `event_type`, `order_reference`, subject reference, `occurred_at_utc`, `detail`) covering order recording, fulfillment, header/line corrections, order voids, confirmed-return mirrors and corrections, adjustments, corrections, reversals and refusals of record. No hidden mechanics; no draft records exist in this member.

4. **Tools**
Source-grounded semantics are noted; every name, argument and envelope is Draft's.

Discovery and reference
- `get_reference_data` — the closed catalogs this desk writes with: order/financial/fulfillment status vocabularies, resolution types, correction and reversal reason codes, eligibility refusal codes, seller profile (Fernwood Ceramics, Linden Hill, Dayton, Ohio, USD, order-reference prefix `FC-`), and the current local date used for every "not in the future" test. Required before any coded write.
- `list_orders` — find the order from what an operator actually holds: `order_reference` fragment, customer name, `order_status`, `financial_status`, `fulfillment_status`, placed-date range, and a "has live adjustment" filter; paginated.
- `get_order` — full readback of one order: header with revision history, every line with ordered/fulfilled/refunded/replaced/refundable quantities, every live and reversed adjustment with its corrections, the derived `order_status`, `refunded_usd`, and the confirmed-return references cited.

Core lifecycle writes
- `record_order` — registers an order from the seller's storefront with its lines, customer, ship-to, placed date, amounts and initial paid/fulfillment facts, minting the `FC-` order reference the parcel shop will cite. Refuses: duplicate `order_reference`, empty line list, non-positive quantities or prices, `line_total_usd` ≠ `unit_price_usd × quantity`, `subtotal_usd` ≠ Σ line totals, `total_usd` ≠ subtotal + shipping + tax, `placed_local_date` later than today, or a non-`US`/non-`USD` currency.
- `record_line_fulfillment` — marks (part of) a line fulfilled with `fulfilled_quantity`, `fulfilled_local_date` and `fulfillment_method` (`ship` | `local_delivery` | `pickup`); advances `fulfillment_status`. Refuses a fulfilled quantity that would exceed `quantity`, a zero/negative increment, or a future local date. This is what makes quantity refundable at all (refundable derives from fulfilled quantity).
- `correct_order_header` — fixes mis-keyed customer, ship-to, placed date, sales channel or note under a required reason code, keeping the prior revision readable. `order_reference` is not editable (see §3).
- `correct_order_line` — fixes a mis-keyed SKU, description, quantity or unit price under a required reason before or after fulfillment. Refuses any change that would make `quantity` smaller than `fulfilled_quantity`, or that would reduce `line_total_usd` below the USD already refunded on that line.
- `void_order` — retires an order recorded in error, duplicated, or cancelled before fulfillment with a closed reason code (`recorded_in_error`, `duplicate_order`, `cancelled_before_fulfillment`); the order stays readable and no new adjustment may cite it. Refuses while any live adjustment exists.

Return-linked adjustment (the core workflow)
- `record_confirmed_return` — mirrors the returns counter's confirmed return by its `confirmed_return_reference`: the case, authorisation and shipment references, the order reference, confirmed local date, confirmed items with quantities and condition codes, and `authorised_amount_usd`. Refuses an unknown `order_reference` in this book, a `confirmed_local_date` in the future, or a re-record of an already-mirrored reference (use `correct_confirmed_return`).
- `correct_confirmed_return` — repairs a mis-mirrored reference or records later peer evidence (a void, a moved amount, a corrected item), keeping the prior revision. Refuses to change `order_reference` while live adjustments cite the record, and refuses to reduce any confirmed item quantity below the quantity already consumed by live adjustments.
- `get_confirmed_return` — the seller's read of one confirmed return: items, quantities, conditions, `authorised_amount_usd`, confirmed date, `live`/`void` standing, quantity already consumed, and remaining authorised amount.
- `list_confirmed_returns` — discovery by order reference, shipment reference, confirmed-return reference, standing (`live`/`void`) or confirmed-date range, so the clerk can find the reference the recipient quotes.
- `check_adjustment_eligibility` — pre-write preview for one order line and one confirmed return: whether a refund or replacement of a proposed quantity/amount would be accepted, the maximum refundable quantity, the maximum refundable amount (bounded by line value and by the remaining authorised amount), the remaining authorised amount, the blocking refusal codes, and non-blocking warnings (e.g. the confirmed item description differs from the line description). Stores nothing.
- `record_refund` — records the refund adjustment: order, line, confirmed return, quantity, `amount_usd`, reason and note; increments `refunded_quantity`, `refunded_usd`, recomputes statuses. Refuses: confirmed return unknown or `void`; order reference mismatch; item not among the confirmed items; quantity exceeding the confirmed item's unconsumed quantity or the line's `refundable_quantity`; amount above `unit_price_usd × quantity`; cumulative line refunds above `line_total_usd`; cumulative refunds against the confirmed return above `authorised_amount_usd`; non-positive amount; order voided or line unfulfilled. Stores nothing on refusal and returns the refusal codes.
- `record_replacement` — records the replacement adjustment: order, line, confirmed return, quantity, reason and note, with `amount_usd` fixed at 0.00. Same identity/quantity refusals as `record_refund`; no money moves; increments `replaced_quantity` and recomputes status. A replacement consumes returned quantity, so the same unit cannot also be refunded.
- `correct_adjustment` — fixes a mis-keyed amount, quantity, reason or note on a live adjustment under a required reason code, re-validating every bound; refuses a change of `resolution_type` or `confirmed_return_reference` (reverse and re-record instead) and refuses while the cited confirmed return is void.
- `reverse_adjustment` — reverses a live adjustment with a closed reason code (`confirmed_return_voided`, `adjustment_recorded_in_error`, `duplicate_adjustment`, `customer_reversed`, `amount_corrected_by_reversal`): the adjustment becomes `reversed`, its quantity returns to `refundable_quantity`, `refunded_usd` drops by its amount, and statuses recompute. The original stays readable with its reversal attached.
- `list_order_events` — append-only audit read for an order, confirmed return or adjustment so a later operator can reconstruct what was recorded, corrected, reversed or refused and when.

5. **State & Rules**

*Order lifecycle.* An order is recorded `paid` with `fulfillment_status` `unfulfilled`; fulfillment increments move it to `partially_fulfilled`/`fulfilled`; adjustments move it to a refunded or replaced state; `void_order` is terminal and only reachable before any live adjustment. `financial_status` and `fulfillment_status` are separate axes, as in the source model, and `order_status` is a derived label for the seller: `fulfilled` when no live adjustment exists; `refunded` when every ordered quantity is consumed and every live adjustment is a refund covering the line totals; `replaced` when every ordered quantity is consumed and every live adjustment is a replacement; `partially_refunded` when at least one live refund exists and quantities remain or the refund does not cover the full line; `partially_replaced` otherwise; `voided` for a voided order. (Derivation is a local choice; Draft may finalise the exact precedence but must preserve "no longer simply fulfilled".)

*Eligibility to adjust (hard preconditions, all refusals store nothing).* (a) The order exists, is not voided, and the line is fulfilled (`refundable_quantity > 0`). (b) A confirmed return has been mirrored and its `order_reference` equals the order. (c) Its `peer_status` is `live` — a voided confirmed return can never support a new adjustment. (d) The named item appears in `confirmed_items` and the requested quantity does not exceed that item's confirmed quantity minus the quantity already consumed by live adjustments. (e) The requested quantity does not exceed the line's `refundable_quantity`. (f) For a refund, `amount_usd ≤ unit_price_usd × quantity`, cumulative refunds on the line ≤ `line_total_usd`, and cumulative refunds citing the same confirmed return ≤ `authorised_amount_usd`. Every amount is USD with 2 dp.

*One unit, one outcome.* A returned unit is consumed once: it can be refunded **or** replaced, never both, and never twice. A replacement moves no money and does not change `financial_status`; it changes `replaced_quantity` and the derived status.

*Evidence identity and staleness.* The confirmed return reference — not the claim reference, the return authorisation reference, the tracking number or the shop shipment reference — is the only key that authorises an adjustment; the authorisation and shipment references are carried for traceability only. If ReturnsDesk later voids the confirmation, the seller records that through `correct_confirmed_return`; every live adjustment citing it becomes `reversal_required` and the operator must call `reverse_adjustment` for each, which restores the quantities and reduces `refunded_usd`. There is no forced dispatch of a known-wrong adjustment and no erasure of the original: reversal and correction are the only paths. Caller assertions cannot contradict the mirrored predecessor facts — an adjustment may not name an item the confirmation does not contain, a quantity larger than was confirmed, or an amount above the authorised ceiling.

*Mistaken reference, identity and time inputs.* A wrong `order_reference` on a confirmed-return mirror is corrected only while nothing live cites it; otherwise the adjustments are reversed first. A duplicate or wrong order is voided, never renamed. `placed_local_date` and `confirmed_local_date` may not be later than the current local date (2026-07-20 at opening); `fulfilled_local_date` may not be in the future either. A wrong `line_number` on an adjustment is corrected with `correct_adjustment` while the confirmed return is live; once the return is void, the reversal path is the only one. No draft/staging state exists in this member, so there is no unsent record to correct — orders are recorded directly from the storefront feed.

*Money and tax policy (local, not a regulation).* The desk records and adjusts **merchandise** amounts only: `shipping_usd` and `tax_usd` are stored for completeness but are not refundable through this member, so the per-line refund ceiling is the line's merchandise total. The FC-2291 fixture records `tax_usd` 0.00 as a fixture value; OrderLedger does not compute tax or shipping rates and must not be read as asserting Ohio tax treatment. Payments are never captured or reversed here; `amount_paid_usd` is a recorded fact.

*Unresolved / Draft's to settle.* The exact `order_status` derivation precedence for mixed refund+replacement orders; the reference formats (`FC-`, `ADJ-`) beyond the fixed FC-2291; whether `record_order` mints or accepts a reference (minting is recommended, since this member owns the reference the other members cite); the customer name and street address for FC-2291 (chosen consistently with the other parcel-shop members).

6. **Reference Data**
All tables are closed local catalogs served by `get_reference_data`; representative entries only.

| Table | Entries (representative) | Needed by |
|---|---|---|
| Seller profile | Fernwood Ceramics, Hollis Street, Linden Hill, Dayton, Ohio, USA; currency `USD`; order prefix `FC-`; timezone America/New_York (EDT, UTC−4) | every write and read; amount/date validation |
| `order_status` | `fulfilled`, `partially_refunded`, `refunded`, `partially_replaced`, `replaced`, `voided` | derived readback, `list_orders` filter |
| `financial_status` | `paid`, `partially_refunded`, `refunded`, `voided` | order readback, refund effect |
| `fulfillment_status` | `unfulfilled`, `partially_fulfilled`, `fulfilled` | `record_line_fulfillment`, refundability |
| `resolution_type` | `refund`, `replacement` | `record_refund`, `record_replacement`, eligibility preview |
| `fulfillment_method` | `ship`, `local_delivery`, `pickup` | `record_line_fulfillment` |
| `adjustment_reason_code` | `damaged_in_transit`, `short_shipped`, `wrong_item`, `goodwill` | `record_refund`, `record_replacement` |
| `correction_reason_code` | `mis_keyed_amount`, `mis_keyed_quantity`, `wrong_line`, `wrong_confirmed_return`, `wrong_order_reference`, `wrong_date`, `wrong_customer` | `correct_*` tools |
| `reversal_reason_code` | `confirmed_return_voided`, `adjustment_recorded_in_error`, `duplicate_adjustment`, `customer_reversed`, `amount_corrected_by_reversal` | `reverse_adjustment` |
| `eligibility_refusal_code` | `unknown_order`, `order_voided`, `order_not_fulfilled`, `unknown_confirmed_return`, `confirmed_return_void`, `order_reference_mismatch`, `item_not_confirmed`, `quantity_exceeds_returned`, `quantity_exceeds_refundable`, `amount_exceeds_line_value`, `amount_exceeds_authorised` | `check_adjustment_eligibility`, refusals on writes |

Mirrored peer facts (mutable, peer-owned, arriving only through the operator's mirroring calls — never a closed catalog): the confirmed return reference with its items, conditions, `authorised_amount_usd`, confirmed local date and live/void standing; and the `condition_code` vocabulary the returns counter supplies (representative values `damaged_in_transit`, `salable`, `incomplete`). Opening fixture data: order FC-2291 with its single mug-set line as specified in §3, and **nothing else** — no other orders, no mirrored confirmed returns, no adjustments, no claim, authorisation, label or tracking references.

7. **Response Examples**
No public API specification exists for this seller order book, so there is no verified vendor response to reproduce; local JSON envelopes, pagination and error bodies are Draft's. The nearest documented source shapes (paraphrased from the Shopify Admin API returns/refunds guides, 2024-01 — field sets vary by version and some names are abbreviated) are given only to show the business shape the local model adapts:

```
Return (source shape, paraphrased):
{ "id": "gid://shopify/Return/…", "status": "CLOSED",
  "order": { "id": "gid://shopify/Order/…" },
  "returnLineItems": [
    { "id": "gid://shopify/ReturnLineItem/…", "quantity": 1,
      "returnReason": "DAMAGED", "returnReasonNote": "one mug cracked" } ] }

Refund (source shape, paraphrased):
{ "id": "gid://shopify/Refund/…", "createdAt": "2026-07-24T15:02:00Z",
  "note": "FC-2291 damaged mug set",
  "totalRefundedSet": { "shopMoney": { "amount": "84.00", "currencyCode": "USD" } },
  "refundLineItems": [
    { "quantity": 1, "restockType": "RETURN",
      "subtotalSet": { "shopMoney": { "amount": "84.00", "currencyCode": "USD" } } } ] }
```

Consequential facts to preserve from those shapes (and already stated in §3–§5): the return has its own closed lifecycle and its own identifier separate from the refund; the refund is a distinct object carrying a total in the shop's currency and per-line quantities with a restock disposition; refundable quantity per line decreases with each refund, so partial refunds are additive; amounts are decimal strings in USD. Everything else — reference formats, `order_status` values, mirror records, eligibility refusal codes, and the opening FC-2291 fixture — is simulator-local and must not be presented as vendor behaviour.