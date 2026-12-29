**Verification limitation:** this run had no search/extract tools, so the source facts below rest on my knowledge of Shopify's public Admin API documentation (REST Admin API reference for the *Order*, *Fulfillment*, *Refund* and *RefundLineItem* resources; GraphQL Admin API reference; the pagination, authentication and rate-limit pages). Quarterly version labels (`2024-10`, `2025-01`) and exact error strings/limit numbers should be treated as approximate; no live spec was re-read.

---

## 1. Direction

`AfterOrders` — the Pine & Parcel order and credit ledger that turns two complaints and an order reference into **confirmed line/unit facts plus protected unit-level prior credits**, so the desk can tell a duplicate follow-up from a second payable unit. It is the only member that knows quantities, unit prices and which exact unit CR-2026-0650 already consumed.

## 2. Overview

The operator is Pine & Parcel's **order operations analyst** on the post-sale resolutions desk (Raleigh, NC; America/New_York; USD). Two connected workflows: (a) **identity resolution** — a complaint gives only a customer name and order reference, so the analyst searches orders, disambiguates same-name customers, and confirms the exact order/line; (b) **credit verification** — the analyst reads the line's unit-level credit allocation before the decision and *re-reads* the ledger revision after the compensation-sheet write to prove no later credit appeared before the payout run.

Source grounding: Shopify Admin API semantics, because the brief's "line-item orders with unit prices and prior credits" maps almost one-to-one onto Shopify's `Order` → `line_items` → `Refund`/`refund_line_items`/`transactions` model, with `fulfillments[].tracking_numbers` for the carrier handoff. Verified source behavior is labelled below; **unit labels ("1 of 2", "2 of 2") and credit ids (`CR-…`) are simulator adaptations** — Shopify accounts refunds by `line_item_id` + `quantity`, not by individual unit.

Declared source model / version: Shopify Admin REST API `2024-10` (Order, Refund, Fulfillment resources) with GraphQL Admin API equivalents. Scope excludes: carrier scan events and signatures (AfterTracking owns them — AfterOrders carries only the order-level delivery status summary and the tracking number), warehouse receipts and dispositions (AfterReturns), complaint threads (AfterMail), spreadsheet rows (AfterGrid), channel posts (AfterChannel), and **all writes**: this member is deliberately read-only. There is no refund-issuing tool here; the ledger is append-only history that the analyst can only observe.

## 3. Entities

**Customer** — shopper identity. Consequential fields: internal id (int64 in REST, `gid://shopify/Customer/…` in GraphQL), given/family name, email, phone, default address city/state, created_at. *Documented:* display name is not unique and is not an identity key; email/order linkage is. *Opening (shared facts):* **Maya Chen, Raleigh, NC** owns PP-104882. A **second same-name customer** (different email, e.g. Charlotte, NC) is a scenario-choice fixture used to exercise disambiguation; if kept, its order reference must not collide with AfterGrid's decoy row.

**Order (header)** — authoritative order record. Fields: human-facing order name **`PP-104882`** (Shopify `name`, unique, displayed with `#`), internal id, `order_number`, customer reference, shop currency `USD`, `financial_status`, `fulfillment_status`, fulfillment/delivery status summary, `ordered_at`, fulfillment `created_at`/`fulfilled_at`, ship-to address, `tracking_company` + `tracking_number(s)` + `tracking_url`, line items, `updated_at`. *Documented mapping:* REST returns ISO-8601 timestamps with the shop timezone offset (e.g. `2026-07-03T09:12:44-04:00`); GraphQL returns ISO-8601. Money is a **string decimal** (`"129.00"`) in REST and `MoneyV2 {amount, currencyCode}` in GraphQL — never a float.

**Line item** — the unit-bearing record. Fields: 1-based **line number as displayed (line 2 = DUV-LIN-SG-Q)**, line item id, `sku`, product title (`Linen Duvet Cover`), `variant_title` (`Sage / Queen`), `quantity` (2), **`price` = unit price `"129.00"` USD**, line total, `current_quantity`, line `fulfillment_status`. *Documented caveat:* `current_quantity` reflects order **edits/removals**, not refund history — refunded quantity must be read from `refund_line_items`, never inferred from `current_quantity`. *Opening:* line 2 quantity 2 × USD 129.00; delivered.

**Unit** — *simulator adaptation* of the ordered quantity into labelled units so an operator can say "unit 2 of 2". Derived, stable within a line: `unit 1 of 2`, `unit 2 of 2`. Each unit carries the credited quantity/amount already consumed by prior credits. Allocation rule: refunded quantity consumes units in ascending label order (see §5). Unit state names are left to Draft; only the derived *credited quantity per unit* is fixed.

**Credit (protected prior-credit record)** — the ledger entry behind a Shopify refund line item. Fields: credit id **`CR-2026-0650`**, order reference, line reference, `quantity`, unit label(s) consumed, `amount` `"129.00"`, currency `USD`, credit kind, `recorded_at` **2026-07-10**, optional note/source reference, and immutability flags. Ownership: AfterOrders; append-only; no update, void or delete tool exists in this environment, so a wrong credit can only be superseded by a later, separately recorded credit. *Documented mapping:* corresponds to a `Refund` with `refund_line_items[{line_item_id, quantity, subtotal, restock_type}]` and `transactions[{kind:"refund", amount, currency, status:"success"}]`; Shopify refund `note` is the natural home for the `CR-…` reference. *Opening:* CR-2026-0650 on **unit 1 of line 2**, USD 129.00.

**Ledger status / revision** — order-scoped observation token: order `updated_at`, credit count, latest `recorded_at`, and a monotonically increasing local ledger revision. Purpose: comparing a decision-time read with a pre-payout read is how the analyst proves no later credit appeared. *Adaptation:* Shopify exposes `updated_at` and refund `created_at`; the composite revision is local.

**Fulfillment summary** — order-level delivery status plus carrier/tracking, and nothing more. *Boundary:* signed-delivery evidence, scan events, exceptions and signatures belong to AfterTracking and must not be duplicated here; AfterOrders' delivery status is the order record's own fulfillment state (`fulfillment_status`, and the fulfillment's carrier-reported `shipment_status` such as `delivered`).

## 4. Tools

Read-only by design; no tool may create, amend, void or reallocate a credit, and no caller assertion can add one. Endpoints below are the documented Shopify sources; local names/signatures/envelopes are Draft's.

1. **Order search** (`GET /admin/api/{version}/orders.json`). Documented params: `query` with field syntax (`name:`, `email:`, `customer_id:`, `financial_status:`, `fulfillment_status:`, `created_at:`, `updated_at:`, `tag:`), `status` (`open` | `closed` | `cancelled` | `any`), `limit` (default 50, max 250), cursor `page_info`. **Consequential default:** `status` defaults to `open`, so an order that is refunded/closed is invisible unless `status=any` is passed — a plausible cause of "order not found". Effect: candidate list; each row must echo customer name + email + order name so a same-name misfire is visible rather than resolved silently. Refusals: 401 invalid token, 429 rate limit.
2. **Get order** (`GET /orders/{id}.json`, or GraphQL `order(id:)` / lookup by `name`). Optional `fields` trimming. Returns header, statuses, ship-to, fulfillments with `tracking_company` / `tracking_numbers` / `tracking_url`, and line summary. This is the only source of the **carrier tracking reference handed to AfterTracking** (`NP-4471-8802`). Effect: read only; 404 for unknown/archived-out-of-scope order.
3. **Get order line (line facts and unit allocation)**. Reads one line item and derives unit labels plus per-unit credited quantity/amount. Effect: answers "which unit is still uncompensated, and what is it worth" without any refund being issued; must return line number, sku, quantity, unit price, and the credits consuming each unit so the operator can see unit 1 is exhausted by CR-2026-0650.
4. **List credits for an order/line** (`GET /orders/{order_id}/refunds.json`, documented). Returns refunds with `refund_line_items` (`line_item_id`, `quantity`, `subtotal`, `restock_type`, `location_id`) and `transactions` (`kind`, `amount`, `currency`, `status`), mapped to `CR-…` records. Effect: empty list when none (not an error); used for filtering to one line and for post-decision readback of the protected record. Refusal: 404 for unknown order id.
5. **Get ledger status** (adaptation over `order.updated_at` + credit `recorded_at`). Returns the order-scoped revision, credit count and latest credit timestamp. Used immediately before the payout handoff to show nothing new appeared; a mismatch with the decision-time read invalidates the completed path (see §5).

No pagination-inventing, no aliases, no mutation surface. Deliberately omitted: refund creation, order edit, customer edit, fulfillment creation, webhooks.

## 5. State & Rules

**Provenance of the numbers.** Every compensable amount comes from the order line (`quantity` × `price`), never from a complaint, a sheet cell or a channel note. Two complaints on line 2 (`C-2026-0715-118`, `C-2026-0718-204`) do **not** create a second payable unit — the duplicate follow-up is a complaint-side fact, and unit supply is bounded by the line quantity.

**Per-unit eligibility, not "any open unit".** Eligibility is judged against the specific unit the case targets, which the return receipt identifies as **unit 2 of 2, DAMAGED**. Therefore: prior credit on **unit 1** (opening state) leaves unit 2 eligible — one unit at `1 × "129.00"` = **USD 129.00**; a prior credit on **unit 2** would make the case an already-credited denial (amount `0.00`, denial/duplicate outcome on the downstream paths), *even though a naive "find an uncredited unit" rule would hand out a refund against unit 1*. Do not weaken this to a substitution rule.

**No double compensation.** A unit's credited quantity is cumulative. Documented analogue: Shopify validates refunds against refundable quantity/amount for the line item and rejects over-refunds (exact status/error text unverified; expect a 4xx with an `errors` body). Local rule: sum of credit quantities per line ≤ `quantity`; the operator surface therefore can only ever *report* zero remaining compensable quantity, it can never produce an over-refund.

**Unit allocation (adaptation).** Credited quantity consumes units in ascending label order, so `quantity: 1` on line 2 consumes unit 1. This is a deterministic rendering of Shopify's quantity-based accounting; the brief's unit labels are the local presentation of it.

**Immutability and correction coverage.** Credits are append-only and no tool amends them, so a mistaken *write* against the ledger is impossible from this environment; a wrong prior credit is only correctable by a later recorded credit, which shows up as a new `recorded_at` later than the decision-time read. Mistaken *reads* are covered by identity echo: every response repeats customer name/email, order name, line number and sku, and a wrong line/order returns the actual identity (or 404) rather than an autocorrected one. There are no unsent drafts in this member.

**Temporal rules.** All timestamps render in America/New_York with offset; the desk's opening instant is `2026-07-20T14:00:00Z` (10:00 EDT) and no tool's output may imply an event after it. The case window is `2026-07-06` through `2026-07-19`; AfterOrders supplies `ordered_at`/`fulfilled_at` so the window check is possible, but the *proof* of delivery on 2026-07-06 is AfterTracking's. Future dates (e.g. a credit dated after opening) are legitimate as future attributes only if Draft seeds them that way; they must not be presented as already applied.

**Pre-payout recheck and staleness.** After the AfterGrid write, the analyst re-reads tools 4 and 5. If the credit count/revision/latest `recorded_at` is unchanged and no credit touches unit 2, the completed path (REFUND / 129.00 / ELIGIBLE) stands. If a new credit on unit 2 appears (whether it existed at opening or was recorded before payout), the completed path is no longer supported: compensable quantity is 0, and the downstream members must produce the denial variant (status DUPLICATE or DENY, amount `0.00`, a no-additional-payment customer message citing the existing credit, a denial channel post). AfterOrders only reports this; it cannot retract the earlier sheet write.

**Boundaries.** AfterOrders cannot see or attest: carrier scans/signature (AfterTracking), warehouse receipt WR-2026-1184 or disposition (AfterReturns), complaint text (AfterMail), compensation rows (AfterGrid), channel posts (AfterChannel). A downstream record asserting a credit that is absent here is unsupported evidence, not a new fact.

*Unknowns for Draft:* whether Shopify's `refunds` array is present on a trimmed order payload in the chosen version (safe path: use the dedicated refunds endpoint), and exact 4xx bodies for over-refund.

## 6. Reference Data

Only what the order/credit read path needs. Return dispositions `{DAMAGED, RESELLABLE, QUARANTINE, SCRAP}`, claim status, reason and resolution sets belong to AfterReturns/AfterGrid and are **not** duplicated here.

**Order `financial_status`** (documented Shopify enum; representative values): `pending`, `authorized`, `partially_paid`, `paid`, `partially_refunded`, `refunded`, `voided`. Needed because PP-104882 moves `paid` → `partially_refunded` after CR-2026-0650, and a `refunded` header is a strong hint the ledger already covers the line.

**`fulfillment_status`** (order and line item; documented): `null` (unfulfilled), `partial`, `fulfilled`, `restocked`. Fulfillment-level carrier status (`shipment_status`) representative values: `in_transit`, `out_for_delivery`, `delivered`, `failure`, `canceled`. Opening: PP-104882 `fulfilled` / `delivered`.

**Credit kind** (simulator-local, not a vendor enum): `REFUND`, `PRICE_ADJUSTMENT`, `GOODWILL`; only `REFUND` used at opening. Draft should not pretend this is Shopify's `restock_type` set (`no_restock`, `cancel`, `return`, `legacy_restock`), which describes warehouse restocking on a refund line item, not the business reason for a credit.

**Money/currency:** shop currency `USD`; amounts are decimal strings with 2 dp; `CR-2026-0650` is `"129.00"`. Unit price `"129.00"`.

**Seed prerequisites (representative, not a database):**

| Record | Key values | Why needed |
|---|---|---|
| Customer | Maya Chen, Raleigh NC, one email | primary case identity |
| Order | `PP-104882`, USD, `partially_refunded`, `fulfilled`, ship 2026-07-03, delivered 2026-07-06, `Northline Parcel` / `NP-4471-8802` | case header + carrier handoff to AfterTracking |
| Line 1 | e.g. unrelated SKU, qty 1, no credit | proves line filtering (line 2 is the case) |
| **Line 2** | `DUV-LIN-SG-Q`, `Linen Duvet Cover`, `Sage / Queen`, qty 2, price `"129.00"`, units 1 of 2 / 2 of 2 | the payable unit |
| Line 3 | unrelated SKU, qty 1, no credit | proves line filtering |
| Credit | `CR-2026-0650`, line 2, qty 1, unit 1 of 2, `"129.00"` USD, `REFUND`, 2026-07-10 | exhausts unit 1; exclusion fact |
| Decoy order (scenario choice) | different order for a *different* same-name Maya Chen | forces identity disambiguation; must stay consistent with whatever AfterGrid seeds |

`Northline Parcel` is a fictional carrier (an adaptation — Shopify's carrier list is real-world couriers), so it must be stored as free-text `tracking_company` rather than a vendor enum member. No eligibility/classification table is invented to make the handoff work; eligibility is computed from line quantity minus credits.

## 7. Response Examples

Minimal documented Shopify shapes (illustrative values, plausible for this fixture). Local `CR-…`, unit labels, ledger revision, list envelopes, pagination and error JSON are Draft's — they have **no** verified vendor counterpart.

REST order, trimmed (`GET /admin/api/2024-10/orders/{id}.json?fields=id,name,created_at,updated_at,financial_status,fulfillment_status,customer,line_items,fulfillments`) — note string money, int64 ids, and nullable statuses:

```json
{
  "order": {
    "id": 5623412,
    "name": "#PP-104882",
    "created_at": "2026-07-02T15:41:09-04:00",
    "updated_at": "2026-07-10T11:22:03-04:00",
    "financial_status": "partially_refunded",
    "fulfillment_status": "fulfilled",
    "customer": {"id": 7712008, "first_name": "Maya", "last_name": "Chen", "email": "maya.chen@example.com"},
    "line_items": [
      {"id": 140128811, "sku": "RUG-JUTE-58", "title": "Jute Area Rug", "quantity": 1, "current_quantity": 1, "price": "89.00", "fulfillment_status": "fulfilled"},
      {"id": 140128830, "sku": "DUV-LIN-SG-Q", "title": "Linen Duvet Cover", "variant_title": "Sage / Queen", "quantity": 2, "current_quantity": 2, "price": "129.00", "fulfillment_status": "fulfilled"}
    ],
    "fulfillments": [
      {"id": 3100554, "status": "success", "tracking_company": "Northline Parcel", "tracking_number": "NP-4471-8802", "tracking_numbers": ["NP-4471-8802"], "shipment_status": "delivered", "created_at": "2026-07-03T09:12:44-04:00"}
    ]
  }
}
```

Refunds / credits (`GET /admin/api/2024-10/orders/{id}/refunds.json`) — quantity is per line item, `location_id` and `restock_type` are consequential, `note` carries the credit reference:

```json
{
  "refunds": [
    {
      "id": 918273645,
      "order_id": 5623412,
      "created_at": "2026-07-10T11:22:03-04:00",
      "note": "CR-2026-0650 — unit 1 of 2, line 2",
      "restock": false,
      "refund_line_items": [
        {"id": 4422110, "quantity": 1, "line_item_id": 140128830, "location_id": null, "restock_type": "no_restock", "subtotal": "129.00", "total_cart_discount_amount": "0.00"}
      ],
      "transactions": [
        {"id": 7712003344, "kind": "refund", "amount": "129.00", "currency": "USD", "status": "success", "gateway": "pineandparcel_payments"}
      ]
    }
  ]
}
```

GraphQL equivalent (money as `MoneyV2`; GIDs instead of int64) — shape only:

```json
{"data":{"order":{"id":"gid://shopify/Order/5623412","name":"#PP-104882",
  "lineItems":{"nodes":[{"id":"gid://shopify/LineItem/140128830","sku":"DUV-LIN-SG-Q","quantity":2,
    "currentQuantity":2,"originalUnitPriceSet":{"shopMoney":{"amount":"129.00","currencyCode":"USD"}}}]}}}}
```

Errors/pagination (documented style, exact bodies unverified): 401 `{"errors":"[API] Invalid API key or access token …"}`; 404 `{"errors":"Not Found"}`; 429 with a `Retry-After` header (REST limits are plan-dependent, commonly described as a leaky bucket of ~2 requests/second sustained); REST cursor pagination via `Link` header `rel="next"` with `page_info`, GraphQL via `pageInfo{hasNextPage endCursor}`.