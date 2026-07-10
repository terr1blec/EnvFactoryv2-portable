# Stripe Invoicing API Environment — Research Report

## 1. Existing-Environment Analysis

**Current environments:**
- **StripePaymentIntents** (finance domain) — Covers customers, payment methods, payment intents, charges, and refunds. Models the full payment lifecycle with card testing and state transitions.

**Gaps identified:**

| Gap Type | Description |
|---|---|
| **Counterpart** | Payment Intents naturally implies **Invoicing/Billing**. When a payment is processed, businesses need to generate, send, and manage invoices. Stripe Invoicing is the documented next step in Stripe's product suite. |
| **Adjacent system** | Inventory → supply chain; Booking → notification; Payments → **disputes/chargebacks**, **payouts**, **subscriptions** |
| **Domain coverage** | Only *finance* is covered. 13 other domains (travel, health, legal, academic, energy, environment, agriculture, security, ip, code, film, gaming, social_media) have zero environments. |

**Chosen direction:** Stripe Invoicing API — a faithful reproduction of Stripe's real-world `/v1/invoices` and `/v1/invoiceitems` and `/v1/credit_notes` endpoints, including the full invoice lifecycle (draft → open → paid/uncollectible/void), invoice items, and credit notes.

---

## 2. Overview

**Stripe Invoicing** is a billing system that allows merchants to create, finalize, send, and collect payment on invoices. It is part of Stripe Billing and is documented at [docs.stripe.com/api/invoices](https://docs.stripe.com/api/invoices).

**Core resources and their relationships:**
- **Customer** (shared/reused from StripePaymentIntents) — The entity being billed.
- **Invoice** — A statement of amounts owed by a customer. Starts as a `draft`, can be finalized to `open` for payment, then transitions to `paid`, `void`, or `uncollectible`.
- **InvoiceItem** — A pending line item that can be added to a draft invoice (or to the next invoice of a customer). Becomes an `InvoiceLineItem` once the invoice is created/finalized.
- **InvoiceLineItem** — Read-only line items that appear on a finalized invoice, representing the individual charges (products, services, prorations).
- **CreditNote** — A document that decreases the amount of an `open` or `paid` invoice. Can trigger refunds or customer balance credits.
- **CreditNoteLineItem** — Line items within a credit note, tied to specific invoice line items or custom.

**Data flow:**
```
Customer → Invoice (draft) → add InvoiceItem(s) → Invoice (open via finalize) 
→ pay → Invoice (paid) 
  → optionally: CreditNote → refund/credit
→ or: void / mark_uncollectible
```

---

## 3. Research Findings

### Source: Stripe API Reference (docs.stripe.com/api)

**Invoice lifecycle** (from [Status transitions docs](https://docs.stripe.com/invoicing/integration/workflow-transitions)):

| Start Status | API Endpoint | Emitted Webhook | End Status |
|---|---|---|---|
| `draft` | DELETE /v1/invoices/:id | `invoice.deleted` | (Deleted) |
| `draft` | POST /v1/invoices/:id/finalize | `invoice.finalized` | `open` |
| `open` | POST /v1/invoices/:id/pay | `invoice.paid` | `paid` |
| `open` | POST /v1/invoices/:id/pay | `invoice.payment_failed` | `open` |
| `open` | POST /v1/invoices/:id/send | `invoice.sent` | `open` |
| `open` | POST /v1/invoices/:id/void | `invoice.voided` | `void` |
| `open` | POST /v1/invoices/:id/mark_uncollectible | `invoice.marked_uncollectible` | `uncollectible` |
| `uncollectible` | POST /v1/invoices/:id/pay | `invoice.paid` | `paid` |
| `uncollectible` | POST /v1/invoices/:id/void | `invoice.voided` | `void` |

**Key behaviors from official docs:**
1. **Finalization** creates an incomplete PaymentIntent, generates a hosted invoice URL and PDF link, freezes customer-related fields, and assigns an invoice number. ([source](https://docs.stripe.com/invoicing/integration/workflow-transitions))
2. **Draft invoices** are fully editable. After finalization, amount/customer-related fields become immutable; adjustments require credit notes. ([source](https://docs.stripe.com/invoicing/overview#invoice-statuses))
3. **Collection methods**: `charge_automatically` (pay from saved payment method) vs `send_invoice` (email invoice for manual payment). ([source](https://docs.stripe.com/api/invoices/object))
4. **auto_advance**: When `true`, Stripe automatically finalizes and collects. Defaults to `false` for API-created invoices. ([source](https://docs.stripe.com/api/invoices/create))
5. **Credit notes** can be issued on `open` or `paid` invoices. On `open` invoices, they reduce `amount_due`. On `paid` invoices, they can trigger refunds or customer balance credits. The sum of all credit notes for an invoice cannot exceed the invoice total. ([source](https://docs.stripe.com/api/credit_notes/object), [Dashboard guide](https://docs.stripe.com/invoicing/dashboard/credit-notes))
6. **Invoice items** can have negative amounts (credits). If no `invoice` is specified, the item goes on the next invoice for that customer. Max 250 items per invoice. ([source](https://docs.stripe.com/api/invoiceitems/create))
7. **Invoice status transitions**: `draft` → `open` → `paid` / `void` / `uncollectible`. Also: `uncollectible` → `paid` or `void`. ([source](https://docs.stripe.com/invoicing/overview#invoice-statuses))
8. **Minimum charge**: If `amount_due` is less than the minimum chargeable amount for the currency, the invoice is automatically marked `paid` and the amount is added to the customer's credit balance. ([source](https://docs.stripe.com/api/invoices))
9. **Deletion**: Only `draft` invoices can be deleted. Subscription invoices cannot be deleted, only voided. ([source](https://docs.stripe.com/api/invoices/delete))
10. **Credit note voiding**: Only credit notes on `open` invoices can be voided. Voiding reverses the adjustment. ([source](https://docs.stripe.com/invoicing/dashboard/credit-notes#voiding))

---

## 4. Entities

### 4.1 Invoice

**Purpose:** The core entity — a statement of amounts owed by a customer. It goes through a defined state machine.

**Fields:**

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, prefix `in_` | — | Unique identifier |
| `customer` | string | Must reference existing Customer | — | ID of the customer being billed |
| `currency` | string | ISO 4217 lowercase, supported currency | `"usd"` | Three-letter currency code |
| `status` | string | Enum: `draft`, `open`, `paid`, `uncollectible`, `void` | `"draft"` | Current lifecycle status |
| `amount_due` | integer | ≥ 0, computed | 0 | Final amount due (after credits, starting_balance) |
| `amount_paid` | integer | ≥ 0, computed | 0 | Amount paid so far |
| `amount_remaining` | integer | ≥ 0, computed | 0 | Difference between amount_due and amount_paid |
| `amount_overpaid` | integer | ≥ 0, computed | 0 | Amount overpaid, credited to customer balance |
| `subtotal` | integer | Computed | 0 | Total before discounts and taxes |
| `total` | integer | Computed | 0 | Total after discounts and taxes |
| `starting_balance` | integer | | 0 | Customer credit balance applied to this invoice |
| `ending_balance` | integer | nullable | null | Customer credit balance after this invoice |
| `collection_method` | string | `"charge_automatically"` or `"send_invoice"` | `"charge_automatically"` | How payment is collected |
| `auto_advance` | boolean | | `false` | Whether Stripe auto-advances the invoice |
| `description` | string | nullable, max 500 chars | null | Memo/description visible to customer |
| `due_date` | integer | nullable, Unix timestamp | null | Date payment is due (for send_invoice) |
| `days_until_due` | integer | nullable | null | Days until due (used with send_invoice) |
| `statement_descriptor` | string | nullable, max 22 chars | null | Bank statement descriptor |
| `footer` | string | nullable | null | Footer text on invoice |
| `customer_name` | string | nullable, copied on finalize | null | Customer's name at time of finalization |
| `customer_email` | string | nullable, copied on finalize | null | Customer's email at time of finalization |
| `customer_phone` | string | nullable, copied on finalize | null | Customer's phone at time of finalization |
| `customer_address` | dict | nullable, copied on finalize | null | Customer's address at time of finalization |
| `customer_tax_exempt` | string | `"none"`, `"exempt"`, `"reverse"` | `"none"` | Customer tax exemption status |
| `customer_tax_ids` | array | nullable | [] | Tax IDs on the invoice |
| `default_payment_method` | string | nullable | null | Default payment method for auto-charge |
| `default_tax_rates` | array | | [] | Default tax rates applied |
| `discounts` | array | | [] | Discount IDs applied |
| `custom_fields` | array | nullable, up to 4 | null | Custom fields shown on invoice |
| `billing_reason` | string | nullable: `"manual"`, `"subscription"`, etc. | `"manual"` | Reason the invoice was created |
| `attempt_count` | integer | Computed | 0 | Number of payment attempts |
| `attempted` | boolean | Computed | `false` | Whether payment was attempted |
| `charge` | string | nullable, expandable | null | ID of the latest Charge generated |
| `payment_intent` | string | nullable, expandable | null | ID of the PaymentIntent |
| `hosted_invoice_url` | string | nullable | null | URL for hosted invoice page |
| `invoice_pdf` | string | nullable | null | URL for invoice PDF |
| `number` | string | nullable, auto-generated on finalize | null | Invoice number (e.g., "C9E0C52C-0036") |
| `receipt_number` | string | nullable | null | Receipt number |
| `status_transitions` | dict | Contains `finalized_at`, `paid_at`, `voided_at`, `marked_uncollectible_at` | all null | Timestamps for status changes |
| `post_payment_credit_notes_amount` | integer | Computed | 0 | Total credit note amount after payment |
| `pre_payment_credit_notes_amount` | integer | Computed | 0 | Total credit note amount before payment |
| `next_payment_attempt` | integer | nullable | null | Timestamp of next auto-payment attempt |
| `metadata` | dict | Max 50 keys, keys ≤ 40 chars, values ≤ 500 chars | {} | Key-value store |
| `created` | integer | Unix timestamp | auto | Creation time |
| `livemode` | boolean | | `false` | Test mode flag |

### 4.2 InvoiceItem

**Purpose:** A pending line item that can be added to a draft invoice (or queued for the next invoice). Becomes an InvoiceLineItem once added to an invoice.

**Fields:**

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, prefix `ii_` | — | Unique identifier |
| `customer` | string | Required, must reference existing Customer | — | Customer to bill |
| `invoice` | string | nullable | null | Invoice ID if attached to a specific invoice; null if pending for next invoice |
| `currency` | string | ISO 4217 lowercase | `"usd"` | Currency |
| `amount` | integer | Can be negative (credit) | — | Amount in smallest currency unit |
| `description` | string | nullable, max 500 chars | null | Description shown on invoice |
| `quantity` | integer | ≥ 0 | 1 | Quantity of items |
| `discountable` | boolean | | `true` | Whether discounts can apply |
| `discounts` | array | | [] | Discounts applied |
| `period` | dict | Contains `start` and `end` timestamps | current time | Service period |
| `proration` | boolean | | `false` | Whether auto-created as a proration |
| `metadata` | dict | | {} | Key-value store |
| `date` | integer | Unix timestamp | auto | Creation timestamp |
| `created` | integer | Unix timestamp | auto | Creation time |
| `livemode` | boolean | | `false` | Test mode flag |

### 4.3 InvoiceLineItem

**Purpose:** Read-only representation of a line item as it appears on a finalized invoice. Generated from InvoiceItems, subscription items, etc.

**Fields:**

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, prefix `il_` | — | Unique identifier |
| `invoice` | string | ID of parent invoice | — | Invoice this line item belongs to |
| `amount` | integer | | — | Amount in smallest currency unit |
| `currency` | string | ISO 4217 | — | Currency |
| `description` | string | nullable | null | Description |
| `quantity` | integer | ≥ 0 | 1 | Quantity |
| `period` | dict | `start` and `end` timestamps | — | Service period |
| `discountable` | boolean | | `true` | Whether discounts can apply |
| `discounts` | array | | [] | Discounts applied |
| `metadata` | dict | | {} | Key-value store |
| `parent` | dict | nullable | null | Parent source: invoice_item_details, subscription_item_details, etc. |
| `proration` | boolean | | `false` | Whether this is a proration |
| `type` | string | `"invoiceitem"` or `"subscription"` | — | Source type |

### 4.4 CreditNote

**Purpose:** A document that decreases the amount of an `open` or `paid` invoice. Can trigger refunds or customer balance credits.

**Fields:**

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, prefix `cn_` | — | Unique identifier |
| `invoice` | string | Required, references existing Invoice in `open` or `paid` status | — | The invoice this credit note applies to |
| `customer` | string | References existing Customer | — | Customer |
| `currency` | string | ISO 4217 lowercase | `"usd"` | Currency |
| `amount` | integer | > 0 | — | Total amount of the credit note |
| `status` | string | `"issued"` or `"void"` | `"issued"` | Status |
| `type` | string | `"pre_payment"` or `"post_payment"` | — | Whether before or after invoice payment |
| `reason` | string | nullable: `"duplicate"`, `"fraudulent"`, `"order_change"`, `"product_unsatisfactory"` | null | Reason for issuing |
| `memo` | string | nullable, max 500 chars | null | Customer-facing text on PDF |
| `refund_amount` | integer | ≥ 0 | 0 | Amount refunded to payment method |
| `credit_amount` | integer | ≥ 0 | 0 | Amount credited to customer balance |
| `out_of_band_amount` | integer | ≥ 0 | 0 | Amount credited outside Stripe |
| `refunds` | array | | [] | Refunds associated with this credit note |
| `subtotal` | integer | Computed | — | Amount excluding tax |
| `total` | integer | Computed | — | Total including tax |
| `number` | string | Auto-generated | — | Credit note number |
| `pdf` | string | nullable | null | URL to PDF |
| `metadata` | dict | | {} | Key-value store |
| `created` | integer | Unix timestamp | auto | Creation time |
| `voided_at` | integer | nullable | null | When voided |
| `livemode` | boolean | | `false` | Test mode flag |

### 4.5 CreditNoteLineItem

**Purpose:** Line items within a credit note. Either tied to specific invoice line items (`type: invoice_line_item`) or custom (`type: custom_line_item`).

**Fields:**

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated, prefix `cnli_` | — | Unique identifier |
| `credit_note` | string | References parent CreditNote | — | Parent credit note |
| `type` | string | `"invoice_line_item"` or `"custom_line_item"` | — | Source type |
| `invoice_line_item` | string | nullable | null | Invoice line item being credited |
| `amount` | integer | > 0 | — | Gross amount being credited |
| `description` | string | nullable | null | Description |
| `quantity` | integer | nullable | null | Quantity being credited |
| `unit_amount` | integer | nullable | null | Unit price |
| `tax_rates` | array | | [] | Tax rates applied |
| `discount_amounts` | array | | [] | Discounts applied |

---

## 5. Tools

### 5.1 Invoice Tools

#### `invoice_create`
**Description:** Create a draft invoice for a customer. Invoice starts with `status: "draft"`.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `customer` | string | **required** | Customer ID (cus_xxx) |
| `currency` | string | `"usd"` | ISO 4217 currency code |
| `description` | string | null | Memo/description, max 500 chars |
| `collection_method` | string | `"charge_automatically"` | `"charge_automatically"` or `"send_invoice"` |
| `auto_advance` | boolean | `false` | Whether to auto-advance the invoice |
| `due_date` | integer | null | Unix timestamp (for send_invoice) |
| `days_until_due` | integer | null | Days until due (for send_invoice) |
| `statement_descriptor` | string | null | Max 22 chars |
| `footer` | string | null | Footer text |
| `default_payment_method` | string | null | PaymentMethod ID |
| `default_tax_rates` | array | [] | Tax rate IDs |
| `discounts` | array | [] | Discount IDs |
| `metadata` | dict | {} | Key-value pairs |
| `custom_fields` | array | null | Up to 4 custom fields, each `{name, value}` |
| `pending_invoice_items_behavior` | string | `"include"` | `"include"` or `"exclude"` |

**Behavior:** Creates a new Invoice with `status: "draft"`. If `pending_invoice_items_behavior` is `"include"`, automatically adds any pending InvoiceItems for this customer to the invoice's `lines`. Returns the Invoice object.
**Return:** Invoice object
**Errors:** Invalid customer ID, unsupported currency, missing `customer`

---

#### `invoice_retrieve`
**Description:** Retrieve a single invoice by ID.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoice` | string | **required** | Invoice ID (in_xxx) |

**Return:** Invoice object
**Errors:** Invoice not found

---

#### `invoice_update`
**Description:** Update a draft invoice. Only works on invoices with `status: "draft"`.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoice` | string | **required** | Invoice ID |
| `description` | string | null (no change) | New description |
| `collection_method` | string | null (no change) | `"charge_automatically"` or `"send_invoice"` |
| `auto_advance` | boolean | null (no change) | Whether to auto-advance |
| `due_date` | integer | null (no change) | New due date |
| `days_until_due` | integer | null (no change) | New days until due |
| `statement_descriptor` | string | null (no change) | New descriptor |
| `footer` | string | null (no change) | New footer |
| `default_payment_method` | string | null (no change) | New default payment method |
| `metadata` | dict | null (no change) | New metadata |
| `custom_fields` | array | null (no change) | New custom fields |

**Behavior:** Only allowed when `status: "draft"`. Errors on finalized/open/paid/void/uncollectible invoices.
**Return:** Updated Invoice object
**Errors:** Invoice not found, invoice not in draft status

---

#### `invoice_list`
**Description:** List invoices with filtering and pagination.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `customer` | string | null | Filter by customer ID |
| `status` | string | null | Filter by status: `draft`, `open`, `paid`, `uncollectible`, `void` |
| `collection_method` | string | null | Filter by collection method |
| `limit` | integer | 10 | Max records (1-100) |
| `starting_after` | string | null | Cursor for pagination (invoice ID) |
| `ending_before` | string | null | Cursor for reverse pagination (invoice ID) |
| `created` | dict | null | Filter by creation time range, e.g., `{gt: 1234567890, lt: 1234567899}` |

**Return:** List of Invoice objects with pagination metadata
**Errors:** None

---

#### `invoice_delete`
**Description:** Delete a draft invoice. Irreversible.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoice` | string | **required** | Invoice ID |

**Return:** `{id: "in_xxx", deleted: true}`
**Errors:** Invoice not found, invoice not in draft status, invoice is for a subscription

---

#### `invoice_finalize`
**Description:** Finalize a draft invoice, moving it to `open` status. Creates a PaymentIntent, generates hosted invoice URL and PDF, assigns invoice number.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoice` | string | **required** | Invoice ID |

**Behavior:** Only works on `draft` invoices. On success, `status` becomes `open`. Computes totals, copies customer fields, generates a number, creates a PaymentIntent (status `requires_payment_method`). If `auto_advance` is true and collection method is `charge_automatically`, automatically triggers payment after a simulated delay.
**Return:** Updated Invoice object
**Errors:** Invoice not found, invoice not in draft status

---

#### `invoice_pay`
**Description:** Pay an open (or uncollectible) invoice. Attempts to complete payment.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoice` | string | **required** | Invoice ID |
| `payment_method` | string | null | PaymentMethod ID to use (optional override) |
| `paid_out_of_band` | boolean | `false` | Whether payment was made outside Stripe |
| `paid_off_stripe_amount` | integer | null | Amount paid outside Stripe (requires paid_out_of_band=true) |

**Behavior:**
- If `paid_out_of_band=true`: marks as paid without processing a real payment. Sets `paid_out_of_band=true` and status to `paid`.
- If `paid_out_of_band=false` (default): attempts payment using the invoice's PaymentIntent. May succeed (→ `paid`), fail (stays `open`), or require 3DS action.
- Works on `open` and `uncollectible` invoices.
- If `amount_due` is 0 after credits, automatically marks as `paid`.
- If `amount_due` is below minimum chargeable amount, auto-pays and credits excess to customer balance.

**Return:** Updated Invoice object
**Errors:** Invoice not found, invoice already paid, invoice is draft or void

---

#### `invoice_send`
**Description:** Send an invoice to the customer for manual payment (only for `send_invoice` collection method).
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoice` | string | **required** | Invoice ID |

**Behavior:** Only works on `open` invoices with `collection_method: "send_invoice"`. Marks as sent. Returns the invoice unchanged but with `status_transitions.sent_at` set.
**Return:** Invoice object
**Errors:** Invoice not found, invoice not in open status, collection method is charge_automatically

---

#### `invoice_void`
**Description:** Void an invoice. Irreversible. Only for `open` or `uncollectible` invoices.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoice` | string | **required** | Invoice ID |

**Behavior:** Changes `status` to `void`. Cancels the associated PaymentIntent. Reverses any credit notes.
**Return:** Invoice object
**Errors:** Invoice not found, invoice is draft/paid/void

---

#### `invoice_mark_uncollectible`
**Description:** Mark an open invoice as uncollectible (bad debt).
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoice` | string | **required** | Invoice ID |

**Behavior:** Only works on `open` invoices. Sets `status` to `uncollectible`.
**Return:** Invoice object
**Errors:** Invoice not found, invoice not in open status

---

#### `invoice_search`
**Description:** Search invoices by query string.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `query` | string | **required** | Search query (searches number, customer name, email, metadata) |
| `limit` | integer | 10 | Max records (1-100) |

**Return:** List of matching Invoice objects
**Errors:** None

### 5.2 InvoiceItem Tools

#### `invoiceitem_create`
**Description:** Create an invoice item. If `invoice` is provided, adds it to that draft invoice. Otherwise, queues it for the customer's next invoice.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `customer` | string | **required** | Customer ID |
| `amount` | integer | **required** | Amount in cents (can be negative for credits) |
| `currency` | string | `"usd"` | Currency |
| `invoice` | string | null | Invoice ID to add item to (must be draft) |
| `description` | string | null | Description, max 500 chars |
| `quantity` | integer | 1 | Quantity |
| `discountable` | boolean | `true` | Whether discounts can apply |
| `period` | dict | `{start: now, end: now}` | Service period `{start, end}` as Unix timestamps |
| `metadata` | dict | {} | Key-value pairs |

**Behavior:** Creates an InvoiceItem. If `invoice` is specified and that invoice is in draft status, the item appears immediately in the invoice's `lines`. Returns the InvoiceItem.
**Return:** InvoiceItem object
**Errors:** Invalid customer, invalid invoice (not draft or non-existent), amount exceeds limits

---

#### `invoiceitem_retrieve`
**Description:** Retrieve an invoice item by ID.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoiceitem` | string | **required** | InvoiceItem ID (ii_xxx) |

**Return:** InvoiceItem object
**Errors:** InvoiceItem not found

---

#### `invoiceitem_update`
**Description:** Update an invoice item. Only possible before it's attached to a finalized invoice.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoiceitem` | string | **required** | InvoiceItem ID |
| `amount` | integer | null (no change) | New amount (can be negative) |
| `description` | string | null (no change) | New description |
| `quantity` | integer | null (no change) | New quantity |
| `period` | dict | null (no change) | New service period |
| `discountable` | boolean | null (no change) | New discountable flag |
| `metadata` | dict | null (no change) | New metadata |

**Behavior:** Only allowed if the item is not yet on a finalized invoice (either pending or on a draft invoice).
**Return:** Updated InvoiceItem object
**Errors:** InvoiceItem not found, already on a finalized invoice

---

#### `invoiceitem_list`
**Description:** List all invoice items with filtering and pagination.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `customer` | string | null | Filter by customer ID |
| `invoice` | string | null | Filter by invoice ID |
| `limit` | integer | 10 | Max records (1-100) |
| `starting_after` | string | null | Cursor for pagination |
| `ending_before` | string | null | Cursor for reverse pagination |
| `created` | dict | null | Filter by creation time range |

**Return:** List of InvoiceItem objects with pagination metadata
**Errors:** None

---

#### `invoiceitem_delete`
**Description:** Delete an invoice item. Only allowed if not yet on a finalized invoice.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoiceitem` | string | **required** | InvoiceItem ID |

**Return:** `{id: "ii_xxx", deleted: true}`
**Errors:** InvoiceItem not found, already on a finalized invoice

### 5.3 Credit Note Tools

#### `credit_note_create`
**Description:** Issue a credit note to adjust the amount of an open or paid invoice.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoice` | string | **required** | Invoice ID (must be `open` or `paid`) |
| `amount` | integer | null | Total credit amount (alternative to `lines`) |
| `reason` | string | null | `"duplicate"`, `"fraudulent"`, `"order_change"`, `"product_unsatisfactory"` |
| `memo` | string | null | Customer-facing memo, max 500 chars |
| `lines` | array | null | Array of line items, each with `{type, invoice_line_item?, amount?, quantity?, unit_amount?, description?, tax_rates?}` |
| `credit_amount` | integer | 0 | Amount to credit to customer balance |
| `refund_amount` | integer | 0 | Amount to refund to payment method |
| `out_of_band_amount` | integer | 0 | Amount credited outside Stripe |
| `metadata` | dict | {} | Key-value pairs |

**Behavior:**
- For `open` invoices: reduces `amount_due`. If amount_due reaches zero, invoice becomes `paid`.
- For `paid` invoices: `refund_amount` + `credit_amount` + `out_of_band_amount` must equal `post_payment_amount`.
- The sum of all credit notes for an invoice cannot exceed the invoice total.
- One of `amount`, `lines`, or `shipping_cost` must be provided.
- Returns the created CreditNote object.

**Return:** CreditNote object
**Errors:** Invoice not found, invoice in draft/void status, credit note total exceeds invoice total

---

#### `credit_note_retrieve`
**Description:** Retrieve a credit note by ID.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `credit_note` | string | **required** | CreditNote ID (cn_xxx) |

**Return:** CreditNote object
**Errors:** CreditNote not found

---

#### `credit_note_update`
**Description:** Update a credit note's metadata.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `credit_note` | string | **required** | CreditNote ID |
| `metadata` | dict | null (no change) | New metadata |
| `memo` | string | null (no change) | New memo |

**Return:** Updated CreditNote object
**Errors:** CreditNote not found, credit note is void

---

#### `credit_note_list`
**Description:** List all credit notes with filtering and pagination.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `invoice` | string | null | Filter by invoice ID |
| `customer` | string | null | Filter by customer ID |
| `limit` | integer | 10 | Max records (1-100) |
| `starting_after` | string | null | Cursor for pagination |

**Return:** List of CreditNote objects with pagination metadata
**Errors:** None

---

#### `credit_note_void`
**Description:** Void a credit note. Only works on credit notes for `open` invoices.
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `credit_note` | string | **required** | CreditNote ID |

**Behavior:** Reverses the credit note's adjustment, increasing the invoice's `amount_due`. Sets status to `void`. Only works if the parent invoice is still `open`.
**Return:** CreditNote object
**Errors:** CreditNote not found, credit note already void, parent invoice is not open

---

## 6. State & Rules

### 6.1 Invoice Lifecycle State Machine

```
                    ┌──────────────┐
                    │    draft     │
                    └──────┬───────┘
                           │
                 ┌─────────┴──────────┐
                 │                    │
            finalize              delete
                 │                    │
                 ▼                    ▼
          ┌───────────┐         (Deleted)
          │   open    │
          └─────┬─────┘
                │
      ┌─────────┼──────────┬─────────────┐
      │         │          │             │
      │      void     mark_          send
      │         │    uncollectible      │
      │         │          │          (stays open)
      │         ▼          ▼
      │    ┌────────┐ ┌──────────────┐
      │    │ void   │ │ uncollectible│
      │    └────────┘ └──────┬───────┘
      │                      │
      │              ┌───────┴───────┐
      │              │               │
      │             pay            void
      │              │               │
      │              ▼               ▼
      │         ┌────────┐    ┌────────┐
      │         │ paid   │    │ void   │
      │         └────────┘    └────────┘
      │
      │  pay (success)
      │
      ▼
┌────────┐
│ paid   │
└────────┘
```

**Rules:**
- Only `draft` invoices can be **deleted**. Deletion is permanent.
- Only `draft` invoices can be **edited** (amount, items, customer fields). Once finalized (`open`), amount/customer fields are frozen.
- `open` invoices can be **paid** (→ `paid`), **voided** (→ `void`), **marked uncollectible** (→ `uncollectible`), or **sent** (stays `open`).
- `uncollectible` invoices can be **paid** (→ `paid`) or **voided** (→ `void`).
- `paid` and `void` are terminal states.
- Credit notes can only be created for `open` or `paid` invoices.
- Credit note voiding is only allowed when the parent invoice is `open`.

### 6.2 Cross-Entity Rules

1. **Customer → Invoice**: Each invoice must reference an existing Customer. Deleting a customer when they have non-void/non-paid invoices is an error.
2. **Invoice → InvoiceItem**: InvoiceItems with `invoice` set are added to that invoice's lines. Max 250 items per invoice. Items without an `invoice` are "pending" and auto-included in the customer's next invoice (when `pending_invoice_items_behavior: "include"`).
3. **Invoice → Charge/PaymentIntent**: When an invoice is finalized, a PaymentIntent is created. When paid successfully, a Charge is generated. These are linked from the Invoice.
4. **CreditNote → Invoice**: CreditNotes reduce `amount_due` (pre-payment) or trigger refunds/credits (post-payment). Sum of all credit notes per invoice ≤ invoice total.
5. **CreditNote → Refund**: When `refund_amount > 0`, a Refund is created against the invoice's charge.
6. **CreditNote → Customer Balance**: When `credit_amount > 0`, the customer's balance increases.

### 6.3 Temporal Rules

1. **Draft → Open (auto-advance)**: If `auto_advance: true`, the invoice auto-finalizes after a simulated delay (~1 hour in real Stripe; in simulation, after the next tool call that checks time or a configurable delay).
2. **Payment retry**: After a failed payment, the invoice remains `open`. `attempt_count` increments.
3. **Due date**: For `send_invoice` collection method, `due_date` (or `days_until_due`) determines when payment is expected. Past-due invoices remain `open` but can be flagged.
4. **Minimum charge**: If `amount_due` is less than the minimum chargeable amount for the currency, the invoice is auto-marked `paid` and the difference credited to the customer's next invoice's `starting_balance`.

### 6.4 Amount Computation Rules

```
subtotal = sum of all line item amounts
total = subtotal + total_taxes - total_discounts
amount_due = max(0, total + starting_balance - pre_payment_credit_notes_amount)
amount_remaining = amount_due - amount_paid
```

---

## 7. Reference Data

### 7.1 Test Customers (shared with StripePaymentIntents)

| ID | Name | Email | Currency |
|---|---|---|---|
| `cus_test_invoice1` | Acme Corp | billing@acme.com | usd |
| `cus_test_invoice2` | Globe Widgets | accounts@globewidgets.io | usd |
| `cus_test_invoice3` | TechStart Inc | finance@techstart.co | usd |
| `cus_test_invoice4` | GreenLeaf Organics | orders@greenleaf.com | usd |
| `cus_test_invoice5` | NorthStar Consulting | invoices@northstar.consulting | usd |
| `cus_test_invoice6` | Blue Ocean Retail | ap@blueoceanretail.com | eur |
| `cus_test_invoice7` | Peak Fitness LLC | billing@peakfitness.com | usd |
| `cus_test_invoice8` | Quantum Devices Ltd | finance@quantumdevices.co.uk | gbp |
| `cus_test_invoice9` | SunBelt Properties | accounting@sunbeltprop.com | usd |
| `cus_test_invoice10` | Alpine Software GmbH | rechnungen@alpine-software.de | eur |

### 7.2 Supported Currencies (subset)

| Code | Name | Min Charge Amount |
|---|---|---|
| `usd` | US Dollar | 50 ($0.50) |
| `eur` | Euro | 50 (€0.50) |
| `gbp` | British Pound | 30 (£0.30) |
| `cad` | Canadian Dollar | 50 (CA$0.50) |
| `aud` | Australian Dollar | 50 (A$0.50) |
| `jpy` | Japanese Yen | 50 (¥50) |
| `chf` | Swiss Franc | 50 (CHF 0.50) |
| `sek` | Swedish Krona | 300 (SEK 3.00) |
| `nok` | Norwegian Krone | 300 (NOK 3.00) |
| `dkk` | Danish Krone | 250 (DKK 2.50) |
| `nzd` | New Zealand Dollar | 50 (NZ$0.50) |
| `sgd` | Singapore Dollar | 50 (S$0.50) |
| `hkd` | Hong Kong Dollar | 50 (HK$0.50) |
| `inr` | Indian Rupee | 50 (₹0.50) |

### 7.3 Sample Invoice Items (for seeding)

| ID | Customer | Amount (cents) | Currency | Description |
|---|---|---|---|---|
| `ii_seed_001` | cus_test_invoice1 | 2999 | usd | Web Development - Monthly Retainer |
| `ii_seed_002` | cus_test_invoice1 | 5000 | usd | Server Hosting - Q2 |
| `ii_seed_003` | cus_test_invoice2 | 1499 | usd | Widget Pro License (x5) |
| `ii_seed_004` | cus_test_invoice3 | 9900 | usd | SaaS Subscription - Annual |
| `ii_seed_005` | cus_test_invoice3 | 2500 | usd | Onboarding Fee |
| `ii_seed_006` | cus_test_invoice4 | 4500 | usd | Organic Produce Box - Monthly |
| `ii_seed_007` | cus_test_invoice5 | 15000 | usd | Strategy Consulting - 10 hours |
| `ii_seed_008` | cus_test_invoice5 | 500 | usd | Travel Reimbursement |
| `ii_seed_009` | cus_test_invoice6 | 7500 | eur | Retail Software License |
| `ii_seed_010` | cus_test_invoice7 | 2999 | usd | Gym Equipment Maintenance |

### 7.4 Sample Invoices (for seeding)

| ID | Customer | Status | Amount Due | Currency | Description |
|---|---|---|---|---|---|
| `in_seed_001` | cus_test_invoice1 | `paid` | 7999 | usd | March 2025 Services |
| `in_seed_002` | cus_test_invoice3 | `open` | 12400 | usd | Q1 2025 Subscription Renewal |
| `in_seed_003` | cus_test_invoice5 | `draft` | 15500 | usd | April Consulting Invoice |
| `in_seed_004` | cus_test_invoice2 | `open` | 1499 | usd | Widget License Renewal |
| `in_seed_005` | cus_test_invoice7 | `uncollectible` | 2999 | usd | January Equipment |
| `in_seed_006` | cus_test_invoice8 | `draft` | 8500 | gbp | Q2 Maintenance Contract |
| `in_seed_007` | cus_test_invoice4 | `void` | 4500 | usd | Cancelled Order |
| `in_seed_008` | cus_test_invoice9 | `paid` | 12000 | usd | Property Management - Feb |
| `in_seed_009` | cus_test_invoice10 | `open` | 3200 | eur | Software License Renewal |
| `in_seed_010` | cus_test_invoice6 | `paid` | 7500 | eur | Retail Platform - Q1 |

### 7.5 Test Scenarios (for card-like testing outcomes)

The environment should support these simulated outcomes when paying invoices:

| Scenario | How to trigger | Result |
|---|---|---|
| Payment succeeds | Use default or valid payment method | Invoice → `paid` |
| Payment fails (generic) | Simulate with `pm_fail_001` | Invoice stays `open`, `attempt_count` increments |
| Payment fails (insufficient funds) | Simulate with `pm_insufficient_001` | Invoice stays `open`, `failure_code: "insufficient_funds"` |
| Payment requires 3DS | Simulate with `pm_3ds_001` | Invoice stays `open`, PaymentIntent status `requires_action` |
| Paid out of band | `paid_out_of_band=true` | Invoice → `paid`, no charge created |
| Amount below minimum | `amount_due` < min charge | Invoice → `paid` automatically, excess → customer balance |

---

## Summary of Sources

1. **Stripe API Reference — Invoice object**: [docs.stripe.com/api/invoices/object](https://docs.stripe.com/api/invoices/object)
2. **Stripe API Reference — Create Invoice**: [docs.stripe.com/api/invoices/create](https://docs.stripe.com/api/invoices/create)
3. **Stripe API Reference — List Invoices**: [docs.stripe.com/api/invoices/list](https://docs.stripe.com/api/invoices/list)
4. **Stripe API Reference — Delete Invoice**: [docs.stripe.com/api/invoices/delete](https://docs.stripe.com/api/invoices/delete)
5. **Stripe API Reference — InvoiceItem object**: [docs.stripe.com/api/invoiceitems/object](https://docs.stripe.com/api/invoiceitems/object)
6. **Stripe API Reference — CreditNote object**: [docs.stripe.com/api/credit_notes/object](https://docs.stripe.com/api/credit_notes/object)
7. **Status transitions and finalization**: [docs.stripe.com/invoicing/integration/workflow-transitions](https://docs.stripe.com/invoicing/integration/workflow-transitions)
8. **How invoicing works**: [docs.stripe.com/invoicing/overview](https://docs.stripe.com/invoicing/overview)
9. **Automatic invoice advancement**: [docs.stripe.com/invoicing/integration/automatic-advancement-collection](https://docs.stripe.com/invoicing/integration/automatic-advancement-collection)
10. **Dashboard credit notes guide**: [docs.stripe.com/invoicing/dashboard/credit-notes](https://docs.stripe.com/invoicing/dashboard/credit-notes)