## 1. Direction

**WebStore** — the customer-facing online shop for the Larkspur College Bookshop, filling the missing storefront gap: no existing member holds a cart, coupon arithmetic, a paid online order, or the shopper-safe order/refund read that the counter's hold and the returns clerk's refund decision surface into.

## 2. Overview

The operator is the shop's e-commerce coordinator, working one signed-in staff console that also serves the shopper-safe projection a signed-in student reads (Marisol Quintero in the opening case). Two connected workflows are in scope: (a) mirror the merchandising coordinator's FA26 adoption version and variant prices into a public-safe offer catalogue, then take a signed-in shopper's cart with coupon arithmetic through payment capture to one paid order that exposes an order-line handover keyed by the storefront's order reference; (b) mirror the front counter's hold and the returns clerk's refund decision onto that order so the shopper's read moves from *awaiting stock* to *ready for pickup* with a local pickup window, and shows the unchanged or newly decided refund standing.

Grounding: storefront mechanics follow the **Shopify Storefront API Cart API** (`cartCreate`, `cartLinesAdd`, `cartLinesUpdate`, `cartLinesRemove`, `cartDiscountCodesUpdate`; the `Cart`, `CartCost`, `CartDiscountCode`, `MoneyV2` types), order/refund/fulfillment display follows the **Shopify Admin GraphQL API** (`Order`, `Refund`, `RefundLineItem`, `Fulfillment`, the `OrderDisplayFinancialStatus` / `OrderDisplayFulfillmentStatus` enums, `DeliveryMethodType.PICK_UP`, `Order.statusPageUrl`), and coupon/refund rules follow the **Stripe API reference** (Coupons, Promotion Codes, Checkout Sessions, Refunds). No web access this run: these are cited from the named documentation, not re-fetched, so exact enum membership is flagged where it matters.

Scope and exclusions, stated once: WebStore owns shopper accounts, the offer mirror, carts, coupon arithmetic, payment capture, paid orders, and two inbound status mirrors (hold, refund). It holds **no stock figure, no reservation, no delivery receipt, no purchase order, no reconciliation, no refund decision and no cancellation decision** — it must never show an on-hand/available count, and it may not mark a hold, cancellation or refund as decided. Payment capture is a **storefront-local simulated gateway** (no payment member exists in this ecosystem; there is no external processor, credential or webhook). Shipping and tax are out of scope: the shop is pickup-only and prices are USD with no tax lines.

## 3. Entities

**ShopperAccount** — WebStore-owned customer identity, the subject of a cart and an order. `shopper_reference` (WebStore-minted, stable), `display_name` (string, required), `email` (string, required, the default destination), `contact_channel` (closed set: `EMAIL` | `SMS`, matching the counter's channel values), `destination` (string, required for the chosen channel), `phone` (nullable), `created_at`, `status` (`ACTIVE` | `CLOSED`). Grounded in Shopify Customer/Customer Account identity (`email`, `firstName`, `lastName`, `phone`); the reference format and sign-in mechanics are local. Other parties are records the coordinator acts on — the shopper never calls a tool with her own permissions; her view is the public-safe projection.

**CourseOffer** — WebStore's mirror of one CourseShelf sellable combination, and the only basis for what the public catalogue may show. `offer_reference`, `term_code` (`FA26`), `course_code` (`BIOL 201`), `course_title`, `adoption_line_reference`, `adoption_version_number`, `edition_id`, `isbn13` (printed ISBN-13 of the adopted edition), `edition_number`, `work_title`, `variant_code` (`NEW` | `USED` | `RENTAL` — shared set), `price_usd`, `price_effective_from`, `standing` (`CURRENT` | `SUPERSEDED` | `WITHDRAWN`), `peer_recorded_at`. The adoption version, not WebStore, decides which edition and which variants are sellable; an alternate-edition approval arrives as a new adoption version and a new offer, never as an edit.

**DiscountCode** — WebStore's own coupon record (the storefront owns coupon arithmetic). `code` (string, unique, case-insensitive comparison, stored uppercase), `kind` (`PERCENT` | `AMOUNT`), `percent_off` (decimal, required iff PERCENT, 0 < x ≤ 100), `amount_off_usd` (required iff AMOUNT, > 0), `currency` (`USD`), `scope` (all offers, or a set of edition/variant/term/course selectors — grounded in Stripe `coupon.applies_to`), `minimum_subtotal_usd` (nullable, grounded in Stripe `restrictions.minimum_amount`), `redeem_by` (nullable instant, grounded in Stripe `coupon.redeem_by` / `promotion_code.expires_at`), `max_redemptions` (nullable integer), `times_redeemed` (integer, starts 0), `status` (`ACTIVE` | `RETIRED`, grounded in Stripe `promotion_code.active`), `created_at`.

**Cart** — one signed-in shopper's working basket; nothing downstream sees it. `cart_reference`, `shopper_reference`, `status` (`OPEN` | `CHECKED_OUT` | `DISCARDED`), `lines` (each: `line_number`, `edition_id`, `isbn13`, `variant_code`, `quantity` whole copies ≥ 1), `applied_codes` (each: `code`, `applicable` boolean — grounded in `CartDiscountCode.applicable`), `subtotal_usd`, `discount_usd`, `total_usd`, `opened_at`, `updated_at`. Line amounts are **derived from the offer's current published price at read time**, not frozen into the cart (Shopify cart behaviour); totals are therefore live until checkout captures them. Local rule: at most one `OPEN` cart per shopper.

**PaidOrder** — the frozen commercial record. `order_reference` (WebStore-minted, also the shopper-facing display name, e.g. `#1042`), `shopper_reference`, `placed_at` (instant), `lines` (each: `line_number`, `edition_id`, `isbn13`, `edition_number`, `work_title`, `variant_code`, `quantity`, `unit_price_usd`, `line_total_usd`), `subtotal_usd`, `discount_usd`, `total_usd`, `applied_code` (nullable: `code`, `discount_usd`), `contact` (`customer_name`, `contact_channel`, `destination` as captured at checkout), `fulfilment_method` (`PICKUP` at the shop counter — grounded in `DeliveryMethodType.PICK_UP`), `payment` (`payment_reference`, `amount_usd`, `status` = `PAID`, `captured_at`, `method_label`), `financial_status` (`PAID` — the captured payment fact; refund standing is kept separately, see State & Rules §6), `contact_corrections`, `created_at`. Amounts are whole USD cents under the hood, rendered as decimal USD.

**OrderLineHandover** — the outbound read the front counter mirrors, one per paid order line, keyed so both desks identify the same case: `order_reference`, `line_number`, `term_code`, `course_code`, `edition_id`, `isbn13`, `variant_code`, `quantity`, `captured_amount_usd`, `customer_name`, `contact_channel`, `destination`, `placed_at`, `available_since`, `correction_marker`. It exists only for `PAID` orders.

**HoldMirror** — WebStore's copy of one ServiceCounter hold; the only thing that may make an order read *ready for pickup*. `hold_reference` (the counter's key, shared), `order_reference`, `line_number`, `edition_id`, `isbn13` (the edition actually held — differs when an approved alternate is held), `variant_code` (the variant actually held), `quantity`, `stock_position_version_number` (evidence cited, not interpreted), `pickup_window_start_local`, `pickup_window_end_local` (America/New_York local dates), `status` (`ISSUED` | `COLLECTED` | `EXPIRED` | `RELEASED` | `CANCELLED` — the counter's close outcomes), `recorded_at`, `corrections`.

**RefundMirror** — WebStore's copy of one ReturnsWindow refund decision on one order line. `refund_reference` (ReturnsWindow's key, shared), `order_reference`, `line_number`, `amount_usd`, `upstream_status_code` (passthrough string — the upstream closed set is ReturnsWindow's, not yet fixed; see Reference Data), `public_label` (WebStore's translated shopper label), `decided_at`, `recorded_at`, `corrections`. WebStore never sets `upstream_status_code` to an approving or issuing value on its own authority.

## 4. Tools

Named capabilities only; local names, signatures, envelopes and pagination are Draft's. Refer to Entities/State & Rules for field contracts rather than restating them.

**Catalogue publication (mirror CourseShelf).** Mirror one CourseShelf adoption version with its adopted edition, ISBN-13, requirement status, alternate approval and the three USD variant prices, creating or superseding `CourseOffer` rows; a superseding adoption version or a withdrawn variant price marks the prior offer `SUPERSEDED`/`WITHDRAWN` (the mirror op is the same one a later adoption revision arrives through). Public browse: search offers by term, course, title or ISBN fragment and read one offer; both return only `CURRENT` offers with price and course binding and **no availability field**. Also a staff read listing offers with standing so the coordinator can see what was withdrawn.

**Discount codes.** Publish a code with its rule set (kind, value, scope, minimum, `redeem_by`, `max_redemptions`); retire a code so it stops applying while history stays readable; list codes with `times_redeemed` and remaining redemptions. Refusal: a duplicate code string.

**Cart.** Open a cart for a signed-in shopper (refused if one is already `OPEN`); add a line for an offer (refused if the offer is not `CURRENT`, i.e. the edition/variant is not sellable for the course); change a line's quantity; remove a line; apply/replace the cart's set of codes (the set is replaced wholesale, mirroring `cartDiscountCodesUpdate`); remove codes; read the cart with per-line amounts, subtotal, discount, total and each code's `applicable` flag plus a coded reason when it is not applicable; discard a cart (no order, no reference consumed, nothing reaches any peer).

**Checkout.** Capture payment for an `OPEN` cart with a stated destination and mint a `PAID` order: freezes lines, quantities, unit prices and totals; increments the applied code's `times_redeemed`; marks the cart `CHECKED_OUT`; makes the order's `OrderLineHandover` rows available. Revalidates everything at the payment instant and refuses with a code, leaving the cart `OPEN`: cart empty; cart not open; offer no longer sellable (adoption revised/withdrawn since the line was added); applied code no longer applicable (expired, exhausted, minimum no longer met, scope mismatch) — the refusal must return the recalculated total so the shopper can accept it; destination missing for the channel; payment declined (simulated).

**Orders.** Read one order (commercial facts, payment, current pickup projection, mirrored holds and refunds, correction trail); list/search orders by shopper, placed-date window, status projection, term/course or ISBN; correct an order's contact channel/destination under a reason code, retaining the prior value and exposing the corrected value on the handover read; read/list order-line handovers so the counter can mirror a paid line by `order_reference` + `line_number`. There is no tool that edits a paid order's variant, quantity, shopper or amounts, and none that cancels an order.

**Status mirrors.** Record or correct a hold mirror (hold reference, order line, held edition/variant, quantity, cited stock position version, local pickup window, counter status); record or correct a refund mirror (refund reference, order line, amount, upstream status, decided time); refuse a mirror whose `order_reference`/`line_number` is not a paid order line on file. Record a shopper's stated withdrawal request as a relay fact with no status effect (see State & Rules §5) — optional for Draft, and it must not mark anything cancelled.

**Shopper-safe projection.** Serve one signed-in shopper's own orders as the storefront labels them: order display name, placed date, line with edition/variant/USD price, subtotal/discount/total, applied coupon, the pickup projection with `hold_reference` and the pickup window as a local date, and the refund standing of any returned line — with no stock counts, no queue position, no counter internals, no stock position version, no cost or supplier facts.

**Reference data.** Closed sets, the shop's time zone and current instant, the offer/edition identifiers in use, the contact-channel values, the discount kinds, and the pickup-projection labels.

## 5. State & Rules

**1. What may be shown for sale.** An offer is publicly browsable only while its mirrored adoption version is `CURRENT` **and** its variant price version stands. The storefront shows price and course binding only — never on-hand, available, reserved or "in stock", and never a promise date (the buyer's expected delivery date is not WebStore's fact). When CourseShelf revises or withdraws the adoption, offers become `SUPERSEDED`/`WITHDRAWN`; already-paid orders stand unchanged, and an open cart line whose offer stopped being current is refused at checkout rather than silently repriced. A 3rd-edition copy is not an offer unless the instructor's approval has been mirrored as a new adoption version.

**2. Cart arithmetic.** `subtotal_usd` = Σ(quantity × the offer's current published price); `discount_usd` = the allocation of the single applicable code (stacking is not supported — a local choice; extra codes are recorded `applicable: false`); `total_usd` = `subtotal_usd − discount_usd`, never below zero, and the discount never exceeds the subtotal. Percentage discounts round to the nearest cent, half-up (local choice, consistent with integer-minor-unit money). A code is `applicable` only if `ACTIVE`, not past `redeem_by` at the current instant, `times_redeemed < max_redemptions` (when set), `subtotal_usd ≥ minimum_subtotal_usd` (when set), and the cart lines fall in `scope`. Codes are compared case-insensitively.

**3. Checkout is the only state-advancing write.** Preconditions: an `OPEN` cart owned by a signed-in shopper with at least one line, an `ACTIVE` shopper with a destination for the channel, and every line's offer still `CURRENT`. Payment capture is simulated locally and, on success, produces `payment.status = PAID` and `financial_status = PAID`. From that instant the line, variant, quantity, unit prices, shopper and totals are immutable, and `OrderLineHandover` rows exist — that is the only event that makes an online line visible to the front counter (an open or discarded cart is absent from the counter, matching "an unsent record is absent from the recipient").

**4. Corrections and terminal paths for a wrong order.** Only the contact channel/destination is correctable on a paid order, under a reason code, with the prior value retained and the corrected value served on the handover read so the counter can align its own line. A wrong variant, quantity or shopper is **not** fixed by editing the paid order (Stripe's model: a paid session is not edited; money is refunded and a new order placed): the counter withdraws the queue line, the copies return to the pool, the shopper places a fresh order, and the money outcome is ReturnsWindow's refund decision mirrored back into WebStore. WebStore never cancels and never voids a payment it captured; a capture that must be undone is a refund decision recorded elsewhere.

**5. Pickup projection and the hold.** The projection is derived only from a `HoldMirror`: no hold → `AWAITING_STOCK`; `ISSUED` and the window not elapsed at the current clock → `READY_FOR_PICKUP`; `COLLECTED` → `PICKED_UP`; `EXPIRED` → `EXPIRED`; `RELEASED` → `RELEASED`; `CANCELLED` → `WITHDRAWN`. A stock position version, a delivery receipt, a purchase order or a buyer's expected date can never produce `READY_FOR_PICKUP`. When the counter closes or corrects a hold, WebStore supersedes its mirror (prior values retained) rather than editing history; the cited `hold_reference` stays the shared key. Pickup windows are `America/New_York` local dates and the opening window (through Monday 27 July 2026) is a future attribute — never processed early, and no clock skew or early-processing tolerance is permitted. A shopper's stated withdrawal request is a relay fact only; the line becomes `WITHDRAWN` when the counter's cancellation is mirrored.

**6. Refund standing is displayed, never decided.** `financial_status` stays `PAID` because the captured payment is the storefront's own fact; refund standing is shown beside it from `RefundMirror` records so the storefront never appears to decide. A refund mirror arrives only with ReturnsWindow's reference and status code; WebStore translates it into its own shopper label and may not substitute an approving, confirming or issuing value. A corrected or withdrawn upstream decision supersedes or withdraws the mirror with the prior value readable. (Shopify folds refunds into `Order.displayFinancialStatus` as `PARTIALLY_REFUNDED`/`REFUNDED`; keeping payment status and refund standing separate is a deliberate local adaptation of the brief's "never confirms refunds".)

**7. Mistaken identity and reference inputs.** A hold or refund mirror naming an order reference or line number that is not a paid WebStore order line is refused, not stored. A mirror that lands on the wrong line is corrected under a reason code with the prior mapping retained; a duplicate mirror for the same `hold_reference`/`refund_reference` supersedes rather than duplicates. A mis-keyed shopper contact is fixed on the account for future orders and on the order only through the correction in §4.

**8. Temporal.** Current instant is `2026-07-20T14:00:00+00:00` (10:00 EDT); counter hours 09:00–17:00 local Mon–Fri; `FA26`; classes begin 2026-08-31. Coupon `redeem_by` and pickup-window expiry are evaluated at the current clock. Amounts USD; counts whole copies.

Sourcing: §2–§3 arithmetic and code-applicability rules are Storefront-API/Stripe-grounded; §1, §4, §5, §6's separation, and the stacking and rounding choices are **simulator-local adaptations** of the brief, not vendor behaviour. Unresolved, left to Draft: whether the shopper's stated `variant_substitute_allowed` / `alternate_edition_allowed` preferences (which the counter's queue line carries) originate at checkout or at the counter — the brief does not say, so no WebStore rule should assume it.

## 6. Reference Data

| Set | Values needed | Needed by |
|---|---|---|
| Term / course | `FA26`; `BIOL 201` (course title *Cell Biology* — the catalogue work title *Cell Biology: Form and Function*) | offer mirror, handover |
| Variant codes (shared) | `NEW`, `USED`, `RENTAL` — with WebStore's public labels (e.g. *New*, *Used*, *Rent-a-copy*) | offer mirror, cart, order |
| Contact channels | `EMAIL`, `SMS` (must match the counter's values) | shopper, checkout, handover |
| Discount kinds | `PERCENT`, `AMOUNT` | discount codes, cart |
| Pickup projection labels | `AWAITING_STOCK`, `READY_FOR_PICKUP`, `PICKED_UP`, `EXPIRED`, `RELEASED`, `WITHDRAWN` | order projection, shopper read |
| Refund status | **Passthrough of ReturnsWindow's decided code** plus a local label table; no WebStore-invented closed set | refund mirror, shopper read |
| Payment | `PAID` capture status; one simulated method label (storefront-local) | checkout, order |

Opening prerequisites fixed by the shared facts (not new records to invent): **29 paid online orders for the 4th edition NEW variant, one line of one copy each, all awaiting stock** — Marisol Quintero's placed **2026-07-17**, with a coupon already applied and a pickup method, plus a mirrored hold arriving later in the workflow; the remaining 28 are fixture identities/references for Draft. Two further scenario prerequisites from the workflow text, both local fixture choices: Marisol has **one earlier returned line with a refund status already mirrored** (status and amount unstated — Draft chooses, and it must not change during the workflow), and the later returning reader is a separate shopper whose order line and refund decision arrive from ReturnsWindow. Illustrative only, never a source fact: variant prices such as NEW `$89.95` / USED `$67.50` / RENTAL `$32.99`, and a percentage back-to-school coupon code — CourseShelf publishes the real prices and Draft picks the coupon; WebStore must not invent a price. Stock counts, purchase orders, receipts and reconciliations are deliberately absent here.

## 7. Response Examples

These are **verified source shapes**, not WebStore's wire. Local record/list/pagination/error JSON is Draft's; the local wire must not copy Shopify GraphQL envelopes or Stripe objects wholesale.

Shopify Storefront API — `cartDiscountCodesUpdate` returning a `Cart` (money as decimal strings, per `MoneyV2`):

```json
{ "data": { "cartDiscountCodesUpdate": { "cart": {
  "id": "gid://shopify/Cart/c1-abc",
  "totalQuantity": 1,
  "discountCodes": [ { "code": "FALLBACK10", "applicable": true },
                     { "code": "EXPIRED20",  "applicable": false } ],
  "cost": { "subtotalAmount": { "amount": "89.95", "currencyCode": "USD" },
            "totalAmount":    { "amount": "80.96", "currencyCode": "USD" },
            "totalTaxAmount": null },
  "checkoutUrl": "https://…/cart/c1-abc"
} } } }
```
Consequential: `applicable` is the pricing service's verdict, not the client's; `totalTaxAmount` may be `null`; `amount` is a **string**.

Stripe Checkout Session — the same money as **integer minor units**, with the discount broken out (API version v1):

```json
{ "id": "cs_test_a1", "status": "complete", "payment_status": "paid",
  "amount_subtotal": 8995, "amount_total": 8096,
  "total_details": { "amount_discount": 899, "amount_shipping": 0, "amount_tax": 0 },
  "payment_intent": "pi_3Nx…", "expires_at": 1786000000 }
```
`status` ∈ `open`|`complete`|`expired`; `payment_status` ∈ `paid`|`unpaid`|`no_payment_required`.

Shopify Admin GraphQL — `Order` display statuses and a refund's restock decision:

```json
{ "name": "#1042", "processedAt": "2026-07-17T18:22:11Z",
  "displayFinancialStatus": "PAID", "displayFulfillmentStatus": "UNFULFILLED",
  "totalPriceSet": { "shopMoney": { "amount": "80.96", "currencyCode": "USD" } },
  "discountApplications": [ { "code": "FALLBACK10", "applicable": true } ],
  "refunds": [ { "id": "gid://shopify/Refund/1", "createdAt": "2026-07-16T15:04:00Z",
                 "totalRefundedSet": { "shopMoney": { "amount": "67.50", "currencyCode": "USD" } },
                 "refundLineItems": [ { "quantity": 1, "restockType": "RETURN" } ] } ],
  "statusPageUrl": "https://…/orders/…" }
```
`OrderDisplayFinancialStatus` includes `PENDING`, `AUTHORIZED`, `PAID`, `PARTIALLY_PAID`, `REFUNDED`, `PARTIALLY_REFUNDED`, `VOIDED`, `EXPIRED`; `RefundLineItemRestockType` ∈ `RETURN`, `CANCEL`, `LEGACY_RESTOCK`, `NO_RESTOCK` — the restock decision is the merchant's, which is why WebStore's refund mirror carries no restock field.

Stripe Refund (the merchant-side decision the storefront only displays):

```json
{ "id": "re_3Nx…", "amount": 6750, "currency": "usd", "payment_intent": "pi_3Nx…",
  "status": "succeeded", "reason": "requested_by_customer", "created": 1784800000 }
```
`status` ∈ `pending`|`requires_action`|`succeeded`|`failed`|`canceled`; `reason` ∈ `duplicate`|`fraudulent`|`requested_by_customer`.

Limitations to carry forward: (i) no search/extract was available, so Shopify and Stripe facts above are cited from those products' published reference documentation rather than re-verified this run — the exact `FulfillmentDisplayStatus`/pickup enum membership (ready-for-pickup, picked-up) and the Storefront API version tag should be confirmed before being quoted as a vendor fact, and WebStore's own projection labels are local anyway; (ii) ReturnsWindow's decided refund status vocabulary is unverified because that member's contract is not yet fixed, so WebStore must pass the code through rather than assume a closed catalog; (iii) no conflict with the supplied shared facts, contract or opening case was found.