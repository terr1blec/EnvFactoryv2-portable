1. **Direction**
A retail e-commerce merchant operations desk for a single store owner, reproducing the Shopify Admin REST API (2024-07) object model: the merchant's own catalog (products and variants), multi-location inventory, customers, draft orders and orders, payment capture, fulfillment, and refunds. It fills the one gap every existing marketplace/payments/shipping/tax desk lacks: no environment owns the merchant-side storefront and its order-to-cash-and-returns lifecycle. (Sources: Shopify Admin API Reference — REST endpoints `/products`, `/inventory_levels`, `/orders`, `/fulfillments`, `/refunds`, `/customers`, `/draft_orders`; Shopify `money`/`money_set` formats.)

2. **Overview**
The desk is one merchant's Shopify store. The `Shop` record is the singleton identity and carries the operator's policy windows (payment capture hold, fulfillment SLA, return window, draft-offer validity) — the merchant-configured rules that drive the derived deadline inventory and the compliance sweep. `Location`s are the physical/warehouse nodes where stock is held; `Product`s own ordered `Variant`s, and each `Variant` points to an `InventoryItem` tracked at `InventoryLevel`s per `Location`. `Customer`s are the counterparty master. Order-taking flows through `DraftOrder` → `create_order` (or direct `create_order`); `Order` is the central state machine whose `financial_status` (pending → authorized → paid → partially_refunded/refunded/voided) and `fulfillment_status` (unfulfilled → partial → fulfilled → considered_restocked) are advanced by payment `Transaction`s, `Fulfillment`s and `Refund`s. Every dated obligation — capture deadline, fulfillment deadline, return-window close, draft-offer expiry — is derived on demand against the shop clock. All counterparts (customers) and reference data ship with the desk, so every workflow completes self-contained.

3. **Entities**

**Shop**
- `id` int — Shopify shop id.
- `name` string — store name.
- `email` string — store owner email.
- `domain` string — primary storefront domain.
- `myshopify_domain` string — `{store}.myshopify.com`.
- `country` / `country_code` / `country_name` string — store country.
- `currency` string — shop currency (e.g. `USD`).
- `money_format` string — e.g. `"${{amount}}"`.
- `timezone` string — tz label.
- `plan_name` string — e.g. `basic`, `shopify_plus`.
- `policy_windows` object — merchant-configured rules: `capture_hold_days` (default `7`), `fulfillment_sla_days` (default `2`), `return_window_days` (default `30`), `draft_offer_valid_days` (default `7`).
- `today` date — simulated current date.
- `created_at` / `updated_at` datetime.

**Location**
- `id` int; `name` string; `address1` string; `city`; `province`; `zip`; `country_code` string; `phone` string; `active` bool (drops a location); `fulfills_online_orders` bool; `created_at`/`updated_at`.

**Product**
- `id` int; `title` string; `body_html` string; `vendor` string; `product_type` string; `handle` string; `status` string (`active|draft|archived`); `tags` string (comma-separated); `created_at`/`updated_at` datetime; `published_at` datetime?; `options` array (each `{name, position, values[]}`); `variants[]`; `images[]`.

**Variant**
- `id` int; `product_id` int; `title` string; `option1`/`option2`/`option3` string?; `sku` string; `barcode` string; `price` string (money in major units, e.g. `"199.00"`); `compare_at_price` string?; `position` int; `grams` int; `weight` float; `weight_unit` string (`kg|lb|oz|g`); `taxable` bool; `requires_shipping` bool; `inventory_management` string (`shopify|not_managed`); `inventory_policy` string (`deny|continue`); `inventory_item_id` int; `inventory_quantity` int; `old_inventory_quantity` int; `created_at`/`updated_at`.

**InventoryItem**
- `id` int; `sku` string; `tracked` bool; `requires_shipping` bool; `cost` string? (money); `country_code_of_origin` string?.

**InventoryLevel**
- `inventory_item_id` int; `location_id` int; `available` int; `updated_at` datetime.

**Customer**
- `id` int; `email` string; `first_name`; `last_name`; `phone` string?; `accepts_marketing` bool; `state` string (`enabled|disabled|declined|invited`); `tags` string; `note` string?; `verified_email` bool; `tax_exempt` bool; `orders_count` int; `total_spent` string (money); `currency` string; `default_address` object; `created_at`/`updated_at`.

**DraftOrder**
- `id` int; `name` string (`Draft #1`); `note` string?; `email` string?; `currency` string; `status` string (`open|invoiced|completed`); `line_items[]`; `shipping_address`/`billing_address` object?; `shipping_line` object?; `applied_discount` object?; `tax_lines[]`; `subtotal_price` string; `total_tax` string; `total_price` string; `invoice_url` string?; `invoice_sent_at` datetime?; `completed_at` datetime?; `order_id` int? (when completed); `created_at`/`updated_at`.

**Order**
- `id` int; `name` string (`#1001`); `order_number` int; `email` string?; `contact_email` string?; `phone` string?; `customer` object?; `currency` string; `created_at`/`updated_at` datetime; `processed_at` datetime; `cancelled_at` datetime?; `cancel_reason` string? (`customer|inventory|fraud|other`); `closed_at` datetime?; `confirmed` bool; `financial_status` string (`pending|authorized|partially_paid|paid|partially_refunded|refunded|voided`); `fulfillment_status` string (`unfulfilled|partial|fulfilled|considered_restocked`); `gateway` string (`shopify_payments|...`); `payment_gateway_names[]`; `line_items[]`; `shipping_address`/`billing_address` object?; `shipping_lines[]`; `tax_lines[]`; `discount_codes[]` (each `{code, amount, type}`); `subtotal_price` string; `total_discounts` string; `total_tax` string; `total_line_items_price` string; `total_price` string; `total_outstanding` string; `total_weight` int; `fulfillments[]`; `note` string?; `tags` string; `location_id` int?.

**OrderLineItem**
- `id` int; `order_id` int; `product_id` int?; `variant_id` int?; `title` string; `variant_title` string?; `sku` string?; `quantity` int; `price` string; `total_discount` string; `fulfillment_status` string? (`fulfilled|partial|null`); `fulfillable_quantity` int; `requires_shipping` bool; `taxable` bool; `gift_card` bool; `grams` int.

**Fulfillment**
- `id` int; `order_id` int; `location_id` int?; `name` string (`#1001.1`); `status` string (`pending|open|success|cancelled|error`); `shipment_status` string?; `tracking_company`` string?; `tracking_number` string?; `tracking_numbers[]`; `tracking_url` string?; `tracking_urls[]`; `line_items[]`; `created_at`/`updated_at`.

**Transaction**
- `id` int; `order_id` int; `kind` string (`authorization|capture|sale|void|refund`); `status` string (`pending|success|failure|error`); `amount` string (money); `currency` string; `gateway` string; `authorization` string?; `error_code` string?; `parent_id` int?; `created_at` datetime; `processed_at` datetime; `receipt` object.

**Refund**
- `id` int; `order_id` int; `note` string?; `restock` bool; `restock_type` string (`cancel|return|no_restock`); `created_at`/`processed_at` datetime; `refund_line_items[]` (each `{id, line_item_id, quantity, restock_type, location_id, subtotal, total_tax}`); `transactions[]` (kind `refund`).

**Deadline** (derived, never stored)
- `deadline_id`; `kind` (`authorization_capture|fulfillment|return_eligible|draft_expiry`); `subject_type` (`order|fulfillment|draft_order`); `subject_id` int; `obligation` string; `basis_date` date; `due_date` date; `days_remaining` int; `status` (`open|due_soon|overdue|satisfied`); `consequence` string.

**ReferenceTable** — controlled vocabularies (`product_status`, `inventory_policy`, `inventory_management`, `financial_status`, `fulfillment_status`, `cancel_reason`, `transaction_kind`, `transaction_status`, `restock_type`, `draft_status`, `option_names`, `currencies`, `countries`, `payment_gateways`).

4. **Tools**
Each tool below maps to a Shopify REST endpoint. Return value is the Shopify response body; errors use Shopify's `errors` envelope.

- `get_shop` — read `Shop` + policy windows + today. Params: none. Returns `{shop:{...}}`. Errors: 404 if details mismatch (none).
- `get_reference_data` — enumerate a controlled table before writing. Params: `table`, `query?`, `limit?`. Returns `{table, rows:[...]}`.
- `list_locations` — GET `/locations.json`. Params: `active?`, `limit`. Returns `{locations:[...]}`.
- `search_customers` — GET `/customers/search.json`. Params: `query` (email/name fragment), `limit`. Returns `{customers:[...]}`.
- `get_customer` — GET `/customers/{id}.json`. Params: `id`. Returns `{customer:{...}}`. Errors: 404 unknown id.
- `create_customer` — POST `/customers.json`. Params: `email`, `first_name`, `last_name`, `phone?`, `accepts_marketing`, `tags?`, `note?`, `tax_exempt`, `default_address?`, `verified_email`. Returns `{customer:{...}}`. Errors: 422 `{"errors":{"email":["has already been taken"]}}`.
- `list_products` — GET `/products.json`. Params: `status?`, `product_type?`, `vendor?`, `ids?`, `limit`. Returns `{products:[...]}` (cursor pagination via `page_info`).
- `get_product` — GET `/products/{id}.json`. Params: `id`. Returns `{product:{...}}`. Errors: 404.
- `create_product` — POST `/products.json`. Params: `title`, `body_html?`, `vendor?`, `product_type?`, `status` (`active|draft`), `tags?`, `variants[]`, `options[]`. Each variant requires `title`, `price`, `sku?`, `option1?`, `inventory_policy`, `inventory_management`. Creates the product plus its variants and `InventoryItem`s. Returns `{product:{...}}`. Errors: 422 missing title.
- `update_product` — PUT `/products/{id}.json`. Params: `id`, plus any of `title`, `body_html`, `vendor`, `product_type`, `status`, `tags`. Returns `{product:{...}}`.
- `archive_product` — PUT status=`archived` (Shopify semantics: sets `published_at=null`, status archived). Params: `id`. Returns `{product:{...}}`.
- `create_variant` — POST `/products/{pid}/variants.json`. Params: `product_id`, `title`, `price`, `sku?`, `barcode?`, `option1?`, `inventory_policy`, `inventory_management`, `weight`/`weight_unit`, `taxable`, `requires_shipping`. Returns `{variant:{...}}`.
- `update_variant` — PUT `/variants/{id}.json`. Params: `id`, plus any of `price`, `compare_at_price`, `sku`, `barcode`, `inventory_policy`. Returns `{variant:{...}}`.
- `set_inventory_level` — POST `/inventory_levels/set.json`. Params: `inventory_item_id`, `location_id`, `available`. Overwrites to exact count (skips if already equal). Returns `{inventory_level:{...}}`. Errors: 422 unavailable/inactive location.
- `adjust_inventory_level` — POST `/inventory_levels/adjust.json`. Params: `inventory_item_id`, `location_id`, `available_adjustment` (signed int). Can go negative under `continue` policy. Returns `{inventory_level:{...}}`.
- `create_draft_order` — POST `/draft_orders.json`. Params: `email?`, `customer_found` object?, `line_items[]` (each `variant_id`+`quantity` or custom), `shipping_address?`, `shipping_line?`, `note?`, `tags?`. Creates with `status=open`. Returns `{draft_order:{...}}`. Errors: 422 invalid variant / insufficient variant.
- `get_draft_order` — GET `/draft_orders/{id}.json`. Params: `id`. Returns `{draft_order:{...}}`.
- `complete_draft_order` — POST `/draft_orders/{id}/complete.json`. Params: `id`, `payment_pending?` (bool). Creates the underlying `Order` (status completed), sets `order_id`, returns `{draft_order:{...}}`. Errors: 422 already completed; 422 if a line fails inventory check.
- `create_order` — POST `/orders.json`. Params: `customer` object? (or `customer_id`), `line_items[]`, `shipping_address?`, `billing_address?`, `shipping_lines[]`?, `note?`, `tags?`, `financial_status` (`pending|authorized|paid`), `send_receipt?`, `inventory_behaviour` (`decrement|bypass`). Decrements inventory on creation. Returns `{order:{...}}`. Errors: 422 invalid variant.
- `list_orders` — GET `/orders.json`. Params: `status` (`open|closed|cancelled|any`), `financial_status?`, `fulfillment_status?`, `created_at_min?`, `created_at_max?`, `ids?`, `limit`. Returns `{orders:[...]}`.
- `get_order` — GET `/orders/{id}.json`. Params: `id`. Returns `{order:{...}}` including `fulfillments` and `refunds`. Errors: 404.
- `capture_payment` — POST `/orders/{id}/transactions.json` with `kind=capture` (authorized→paid) or `kind=sale` (pending→paid). Params: `id`, `amount`, `kind`, `currency`, `gateway`, `authorization?`, `parent_id?`. Moves `financial_status` to `paid`. Returns `{transaction:{...}}`. Errors 422 if capture amount exceeds outstanding; 422 if order not in capturable state.
- `void_payment` — POST `/orders/{id}/transactions.json` with `kind=void`. Params: `id`, `amount`, `parent_id`, `kind=void`. Moves authorized/pending → `voided`. Returns `{transaction:{...}}`. Errors: 422 not voidable (already paid/captured).
- `list_order_transactions` — GET `/orders/{id}/transactions.json`. Params: `id`. Returns `{transactions:[...]}`.
- `fulfill_order` — POST `/fulfillments.json`. Params: `order_id`, `line_items?` (default all fulfills), `location_id`, `tracking_company?`, `tracking_number?`, `notify_customer?`. Decrements inventory, advances `fulfillment_status` to `partial`/`fulfilled`, drops `fulfillable_quantity`, closes fulfillment orders. Returns `{fulfillment:{...}}`. Errors: 422 nothing to fulfill; 422 insufficient inventory at location.
- `cancel_order` — POST `/orders/{id}/cancel.json`. Params: `id`, `reason` (`customer|inventory|fraud|other`), `restock` (bool), `email?` (`notify_customer`). Sets `cancelled_at`/`cancel_reason`; returns inventory if restock; if not yet captured, sets `financial_status` appropriately. Errors: 422 order already cancelled/fulfilled-restock conflict.
- `close_order` — POST `/orders/{id}/close.json`. Params: `id`. Sets `closed_at` (archives, keeps financial status). Returns `{order:{...}}`.
- `create_refund` — POST `/orders/{id}/refunds.json`. Params: `id`, `note?`, `restock` bool, `restock_type` (`cancel|return|no_restock`), `refund_line_items[]` (each `line_item_id`, `quantity`, `restock_type`), `transactions[]` (refund transaction `amount`, `gateway`, `parent_id`). Advances `financial_status` to `partially_refunded`/`refunded`; on `cancel`/`return` restock, increments inventory and, if all fulfilled line items are restocked, sets `fulfillment_status=considered_restocked`. Returns `{refund:{...}}`. Errors: 422 refund exceeds refundable amount; 422 returns outside `return_window_days` without override flag.
- `list_deadlines` — derived obligation inventory computed on demand against `Shop.today` and the policy windows. Params: `kind?`, `subject_id?`, `horizon_days?`, `include_overdue?`. Returns `{deadlines:[...]}`.
- `check_compliance` — recomputes all clocks across the store (or one order): flags authorizations held past `capture_hold_days`, unfulfilled orders past `fulfillment_sla_days`, refunds outside the `return_window_days`, expired draft offers, and inventory oversell. Params: `order_id?`, `horizon_days?`. Returns `{findings:[{subject_id, kind, status, due_date, consequence}]}`.

Design notes on excluded/redundant source operations: thin getters `GET /locations/{id}`, `GET /customers/{id}` are folded into their list/create returns; `GET /fulfillments` and `GET /orders/{id}/refunds` are surfaced through `get_order`; `PUT /draft_orders/{id}` and `DELETE /draft_orders/{id}` are omitted (complete/cancel cover the lifecycle); `POST /orders/{id}/reopen` is omitted as `close_order` is the terminating operator action; GraphQL aliases, app/webhook admin, marketing `DiscountCode` mutator endpoints and the theme/content APIs are out of scope.

5. **State & Rules**

**Order lifecycle (the central state machine)**
- `financial_status`: `pending` (created, no capture) → `authorized` (payment auth recorded, awaiting capture) → `paid` (capture/sale transaction success) → `partially_refunded` → `refunded`; separately `pending`/`authorized` → `voided` when no value will be collected (`void_payment`).
- `fulfillment_status`: `unfulfilled` → `partial` → `fulfilled` (advanced by `fulfill_order` as each line `fulfillable_quantity` drops); a refund that restocks every fulfilled line sets `considered_restocked`.
- Order `status` (state): `open` → `cancelled` (`cancel_order` sets `cancelled_at`, `cancel_reason`; if financial still `pending`/`authorized` it transitions to `voided` unless `restock` reopens) and `open` → `closed` (`close_order` sets `closed_at`). A cancelled order is terminal; a closed order remains visible but is not worked.

**Inventory rules**
- Each `Variant` has an `InventoryItem`; stock exists at `InventoryLevel(location_id, inventory_item_id)`.
- `inventory_policy=deny`: `create_order`/`complete_draft_order` fail if `available` < quantity required. `policy=continue`: allow and permit negative `available`.
- `fulfill_order` and refund-with-restock (`restock_type=cancel|return`) both decrement/increment `available` at the referenced `location_id`.
- `set_inventory_level` is idempotent-when-equal; `adjust_inventory_level` applies a signed delta.

**Temporal rules (merchant-configured windows in `Shop.policy_windows`, applied against `Shop.today`)**
- `authorization_capture`: for an order in `authorized` (uncaptured) state, capture is due `created_at + capture_hold_days` (default 7); after expiry the gateway authorization is dead and the order is flagged in `check_compliance` (must be re-authorized or `void_payment`/`cancel_order`). Consequence: unrecoverable payment hold; subsequent capture rejected.
- `fulfillment`: an `open` order should be fulfilled by `created_at + fulfillment_sla_days` (default 2). Overdue orders surface in `list_deadlines` and `check_compliance`; consequence: SLA breach / cancellation risk.
- `return_eligible`: refunds that restock (`restock_type=return`/`cancel`) are allowed only within `return_window_days` (default 30) of the fulfillment being refunded; `create_refund` 422s outside the window unless a `restock` override is supplied.
- `draft_expiry`: a draft offer is valid `created_at + draft_offer_valid_days` (default 7); expired drafts are flagged in `check_compliance` (complete-or-clear). No hard auto-delete.
- Cross-entity: you cannot `fulfill_order` a `cancelled` order, `capture_payment` an order already at `paid`/`refunded`/`voided`, `void_payment` a `paid`/captured order, or `create_refund` beyond the refundable outstanding amount. Inventory decrements always precede the state advance that consumes stock.

6. **Reference Data**

`currencies` (money strings in major units): `USD`, `EUR`, `GBP`, `CAD`, `AUD`, `JPY`, `CNY`, `MXN`, `BRL`, `INR`, `CHF`, `SEK`, `NZD`, `SGD`, `ZAR`, `NOK`.
`countries`/`country_code`: `US`, `CA`, `GB`, `DE`, `FR`, `AU`, `JP`, `MX`, `BR`, `IN`, `ZA`, `CH`, `SE`, `NL`, `ES`, `IT`, `SG`.
`option_names`: `Color`, `Size`, `Material`, `Style`, `Finish`, `Capacity`, `Flavor`, `Model`, `Length`, `Diameter`, `Scent`, `Tone`.
`payment_gateways`: `shopify_payments`, `authorized.net`, `stripe`, `paypal`, `braintree`, `square`, `adyen`, `klarna`, `afterpay`, `affirm`, `payflow`.
`carrier_services`: `USPS`, `FedEx`, `UPS`, `DHL`, `Canada Post`, `Royal Mail`, `OnTrac`, `Lasership`, `DPD`, `GLS`, `Australia Post`, `Shopify Shipping`.
`product_types`: `Apparel`, `Accessories`, `Footwear`, `Home & Garden`, `Electronics`, `Toys & Games`, `Beauty`, `Food & Beverage`, `Sporting Goods`, `Stationery`, `Baby & Kids`, `Jewelry`, `Pet Supplies`, `Automotive`, `Books & Media`, `Outdoor`.
Small enum tables (validate inputs): `product_status` = `active|draft|archived`; `inventory_policy` = `deny|continue`; `inventory_management` = `shopify|not_managed`; `financial_status` = `pending|authorized|partially_paid|paid|partially_refunded|refunded|voided`; `fulfillment_status` = `unfulfilled|partial|fulfilled|considered_restocked`; `cancel_reason` = `customer|inventory|fraud|other`; `transaction_kind` = `authorization|capture|sale|void|refund`; `transaction_status` = `pending|success|failure|error`; `restock_type` = `cancel|return|no_restock`; `draft_order_status` = `open|invoiced|completed`.

7. **Response Examples** (Shopify REST conventions: `snake_case`, money as decimal strings, list responses wrapped in the singular key; cursor pagination via `page_info` Link header).

**get_shop — success**
```json
{
  "shop": {
    "id": 690933842, "name": "Burton Store", "email": "store@burtonstore.com",
    "domain": "burtonstore.myshopify.com", "province": "Tennessee", "country": "US",
    "address1": "1 Infinite Loop", "zip": "95014", "city": "Cupertino", "phone": null,
    "country_code": "US", "country_name": "United States", "currency": "USD",
    "money_format": "${{amount}}", "myshopify_domain": "burton.myshopify.com",
    "timezone": "(GMT-05:00) Eastern Time (US & Canada)", "plan_name": "basic",
    "policy_windows": {"capture_hold_days": 7, "fulfillment_sla_days": 2, "return_window_days": 30, "draft_offer_valid_days": 7},
    "today": "2024-05-14",
    "created_at": "2013-05-02T10:30:00-04:00", "updated_at": "2024-05-14T08:00:00-04:00"
  }
}
```

**create_product — success**
```json
{
  "product": {
    "id": 632910392, "title": "IPod Nano - 8GB",
    "body_html": "<p>It's the small iPod with one very big idea.</p>",
    "vendor": "Apple", "product_type": "Cult Products",
    "created_at": "2014-03-21T07:01:10-04:00", "handle": "ipod-nano-8gb",
    "updated_at": "2014-03-21T07:01:10-04:00", "published_at": null, "status": "active",
    "tags": "Emotive, Flash Memory, MP3, Music",
    "variants": [{
      "id": 808950810, "product_id": 632910392, "title": "Pink", "price": "199.00",
      "sku": "IPOD2008PINK", "position": 1, "inventory_policy": "deny",
      "compare_at_price": null, "fulfillment_service": "manual",
      "inventory_management": "shopify", "option1": "Pink", "option2": null, "option3": null,
      "created_at": "2014-03-21T07:01:10-04:00", "updated_at": "2014-03-21T07:01:10-04:00",
      "taxable": true, "barcode": "1234_pink", "grams": 200, "image_id": null,
      "weight": 0.2, "weight_unit": "kg", "inventory_item_id": 808950810,
      "inventory_quantity": 10, "old_inventory_quantity": 10, "requires_shipping": true
    }],
    "options": [{"name": "Color", "position": 1, "values": ["Pink", "Red", "Green"]}],
    "images": [], "image": null
  }
}
```

**list_products — list envelope (pagination via `page_info`)**
```json
{
  "products": [ { "id": 632910392, "title": "IPod Nano - 8GB", "status": "active", "product_type": "Cult Products", "vendor": "Apple", "variants": [ {"id": 808950810, "title": "Pink", "price": "199.00", "inventory_quantity": 10} ] } ],
  "page_info": "eyJkaXJlY3Rpb24iOiJuZXh0IiwibGltaXQiOjUwfQ"
}
```

**create_order — success (order object shown trimmed to key fields)**
```json
{
  "order": {
    "id": 450789469, "name": "#1001", "order_number": 1001,
    "email": "john.smith@gmail.com", "contact_email": "john.smith@gmail.com",
    "created_at": "2014-03-21T07:01:10-04:00", "processed_at": "2014-03-21T07:01:10-04:00",
    "cancelled_at": null, "closed_at": null, "confirmed": true,
    "financial_status": "pending", "fulfillment_status": "unfulfilled",
    "gateway": "shopify_payments", "currency": "USD",
    "customer": {"id": 207119551, "email": "john.smith@gmail.com", "first_name": "John", "last_name": "Smith", "orders_count": 1, "total_spent": "1996.00"},
    "line_items": [{
      "id": 703073063, "product_id": 632910392, "variant_id": 808950810,
      "title": "IPod Nano - 8GB", "variant_title": "Pink", "sku": "IPOD2008PINK",
      "quantity": 1, "price": "199.00", "total_discount": "0.00",
      "fulfillment_status": null, "fulfillable_quantity": 1, "requires_shipping": true, "taxable": true, "gift_card": false, "grams": 200
    }],
    "shipping_address": {"first_name": "John", "last_name": "Smith", "country": "US", "province": "Tennessee", "city": "Chattanooga", "zip": "37421", "address1": "100 Main St", "phone": "555-1212"},
    "shipping_lines": [{"id": 303091477, "title": "Ground", "price": "0.00", "code": "Ground", "source": "shopify", "carrier_identifier": null}],
    "subtotal_price": "1996.00", "total_discounts": "0.00", "total_line_items_price": "1996.00",
    "total_tax": "0.00", "total_price": "1996.00", "total_outstanding": "1996.00", "total_weight": 200,
    "fulfillments": [], "refunds": [], "note": null, "tags": ""
  }
}
```

**capture_payment — success**
```json
{
  "transaction": {
    "id": 1062638488, "order_id": 450789469, "amount": "1996.00", "status": "success",
    "kind": "capture", "gateway": "shopify_payments", "message": null,
    "created_at": "2014-03-21T07:01:10-04:00", "test": false,
    "authorization": "Authorization", "currency": "USD",
    "location_id": null, "user_id": null, "parent_id": null, "device_id": null,
    "receipt": {}, "error_code": null, "source_name": "web"
  }
}
```

**fulfill_order — success**
```json
{
  "fulfillment": {
    "id": 255858046, "order_id": 450789469, "status": "success",
    "created_at": "2014-03-21T07:01:10-04:00", "updated_at": "2014-03-21T07:01:10-04:00",
    "tracking_company": "USPS", "tracking_number": "9400100000000000000000",
    "tracking_numbers": ["9400100000000000000000"], "tracking_url": "https://tools.usps.com/go/TrackConfirmAction?tLabels=9400100000000000000000",
    "tracking_urls": ["https://tools.usps.com/go/TrackConfirmAction?tLabels=9400100000000000000000"],
    "shipment_status": null, "location_id": 905684977, "name": "#1001.1",
    "line_items": [{"id": 703073063, "product_id": 632910392, "variant_id": 808950810, "title": "IPod Nano - 8GB", "quantity": 1}],
    "receipt": {}
  }
}
```

**create_refund — success (with restocking and refund transaction)**
```json
{
  "refund": {
    "id": 598382883, "order_id": 450789469,
    "created_at": "2014-03-21T07:01:10-04:00", "note": null, "user_id": 799407056,
    "processed_at": "2014-03-21T07:01:10-04:00", "restock": true, "restock_type": "return",
    "transactions": [{"id": 1077545870, "order_id": 450789469, "kind": "refund", "gateway": "shopify_payments", "status": "success", "message": null,
      "created_at": "2014-03-21T07:01:10-04:00", "amount": "199.00", "tax_lines": [], "currency": "USD", "parent_id": 1062638488}],
    "refund_line_items": [{"id": 128504626, "line_item_id": 703073063, "quantity": 1, "location_id": 905684977, "restock_type": "return", "subtotal": "199.00", "total_tax": "0.00"}]
  }
}
```

**create_order — validation error (422 polling)**
```json
{
  "errors": {
    "line_items": ["not available for order creation"],
    "variant": ["does not exist"]
  }
}
```

**create_customer — validation error (422)**
```json
{
  "errors": { "email": ["has already been taken"] }
}
```

**cancel_order — success**
```json
{
  "order": {
    "id": 450789469, "name": "#1001", "cancelled_at": "2014-03-21T07:01:10-04:00",
    "cancel_reason": "customer", "financial_status": "voided", "fulfillment_status": "unfulfilled",
    "note": null, "tags": ""
  }
}
```

**create_draft_order — success**
```json
{
  "draft_order": {
    "id": 816224794, "note": null, "email": "john.smith@gmail.com", "taxes_included": false,
    "currency": "USD", "invoice_sent_at": null, "created_at": "2014-03-21T07:01:10-04:00",
    "updated_at": "2014-03-21T07:01:10-04:00", "tax_exempt": false, "completed_at": null,
    "name": "Draft #1", "cart_id": null, "status": "open",
    "line_items": [{"id": 297040844, "variant_id": 808950810, "quantity": 2, "product_id": 632910392, "title": "IPod Nano - 8GB", "price": "199.00"}],
    "shipping_address": {"country_code": "US", "province": "Tennessee", "city": "Chattanooga", "zip": "37421", "address1": "100 Main St"},
    "invoice_url": "https://burton.myshopify.com/invoices/816224794", "order_id": null,
    "shipping_line": null, "tax_lines": [], "total_tax": "0.00", "subtotal_price": "398.00", "total_price": "398.00"
  }
}
```