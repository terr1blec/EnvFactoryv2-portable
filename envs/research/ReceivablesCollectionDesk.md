# 1. Direction

**ReceivablesCollectionDesk** — an accounts-receivable invoice-to-cash collection desk for a single merchant, faithfully reproducing the **Stripe Invoicing / Billing / Revenue Recovery** object model (Invoice, Invoice Line Item, Invoice Payment, Credit Note, PaymentIntent attempt, retry policy, Event).

**Gap filled:** the catalogue has no finance domain at all, and no environment owns the *collection* half of a money ledger. Every existing env is an internal ledger with dated windows (manuscript revisions, IRB clocks, production proof queries) or an approval/decision chain (access requests, provisioning) — none models an external counterparty owing money, the invoice state machine that decides when money may be collected, or the timestamped retry/dunning clock that recovers failed collections.

# 2. Overview

The desk is the system of record for one merchant's receivables. A **customer** (billing counterparty) holds attached **payment methods** and an invoice credit balance. An **invoice** is created as `draft`, carries **invoice line items**, and is frozen at **finalization** (`draft` → `open`), which assigns its number, generates the hosted page/PDF, and auto-creates a default **invoice payment** synchronized to `amount_remaining`. Collection either charges a saved payment method (`charge_automatically`) or emails an already-finalized invoice (`send_invoice`, with `days_until_due` / `due_date`). Each collection attempt is a **payment intent** whose failure increments `attempt_count` and sets `next_payment_attempt` from the account **retry policy** (Smart Retries / custom schedule), governed by a **retry policy** with hard-decline rules. Money can arrive outside the payment intent path as a manually **applied payment** (attached/detached) or as an off-platform payment recorded against the invoice. Corrections to a finalized invoice are made with a **credit note** (never by editing), split into a `pre_payment_amount` that reduces the balance and a `post_payment_amount` allocated to a refund, a customer-balance credit, or an out-of-band credit. Every state advance emits an **event** into the outbound webhook ledger. `void`, and `paid` (once payments are detached), are terminal-ish endpoints of the machine.

# 3. Entities

Field names, types, enums and descriptions below are taken verbatim from the Stripe API reference for each object; the `id` prefixes are Stripe's.

## 3.1 `customer`
Purpose: the billing counterparty that invoices may be created for; owns payment methods and a credit balance. Source: Stripe Customer object (https://docs.stripe.com/api/customers/object, example body in https://docs.stripe.com/api/idempotent_requests).

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | string | PK, `cus_…` | Unique identifier for the object. |
| `object` | string | fixed `"customer"` | String representing the object's type. |
| `address` | object\|null | `{city,country,line1,line2,postal_code,state}` | Customer address, copied onto the invoice at finalization. |
| `balance` | integer | default `0`; smallest currency unit | Current balance (negative = credit) that Stripe applies to future invoices. |
| `created` | timestamp | | Time at which the object was created. |
| `currency` | enum\|null | nullable | Three-letter ISO currency code, lowercase. |
| `default_source` | string\|null | | Legacy default payment instrument (priority 4 in retry ordering). |
| `delinquent` | boolean | | Whether the latest finalized invoice on the customer is past due. |
| `description` | string\|null | | Arbitrary string for display. |
| `email` | string\|null | | Customer's email; copied to `invoice.customer_email` at finalization and used for invoice emails. |
| `invoice_credit_balance` | map | derived | Per-currency credit balance available to apply to future invoices. |
| `invoice_prefix` | string | e.g. `C11F7E1` | Prefix for the customer's invoice numbers. |
| `invoice_settings.default_payment_method` | string\|null | priority 3 in retry ordering | Default payment method used when charging automatically. |
| `invoice_settings.custom_fields` / `footer` | array\|null / string\|null | | Defaults rendered onto the customer's invoices. |
| `metadata` | map | ≤50 keys, key ≤40 chars, value ≤500 chars | Key-value pairs attached to the object. |
| `name` | string\|null | | Customer's name; copied to the invoice at finalization. |
| `next_invoice_sequence` | integer | | Sequence number for the next invoice number. |
| `tax_exempt` | enum | `none`/`exempt`/`reverse` | Tax exemption status. |

(Fields per the verbatim Customer response in https://docs.stripe.com/api/idempotent_requests.)

## 3.2 `payment_method` (attached to a customer)
Purpose: a saved instrument the desk may charge, and the only recovery path after a hard decline. Source: Stripe Payment Methods / retry ordering table (https://docs.stripe.com/billing/revenue-recovery/smart-retries).

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | PK, `pm_…` | Unique identifier for the object. |
| `object` | string | fixed `"payment_method"` | Object type. |
| `customer` | string\|null | | ID of the customer this payment method is attached to. |
| `type` | enum | e.g. `card`, `us_bank_account`, `sepa_debit`, `bacs_debit`, `acss_debit`, `au_becs_debit`, `nz_bank_account` | Instrument family; local payment methods have their own retry limits (see Reference Data). |
| `card.brand` / `card.last4` / `card.exp_month` / `card.exp_year` | string / string / integer / integer | | Card display fields for the desk UI. |
| `retryable` | boolean | derived | `false` when the method triggered a hard decline code and retries cannot execute without a new method. |

## 3.3 `invoice`
Purpose: the receivable and its collection state machine; the central entity of the desk. Source: The Invoice object (https://docs.stripe.com/api/invoices/object) and invoice lifecycle (https://docs.stripe.com/invoicing/overview).

| field | type | constraints / default | description |
|---|---|---|---|
| `id` | string | PK, `in_…`; preview invoices prefixed `upcoming_in_` | Unique identifier for the object. |
| `object` | string | fixed `"invoice"` | Object type. |
| `auto_advance` | boolean | default `false` for API-created invoices | Controls whether Stripe performs automatic collection; if `false`, the invoice's state doesn't automatically advance without an explicit action. |
| `automatic_tax` | object | `{enabled, liability, status}` | Settings and latest results for automatic tax lookup. |
| `billing_reason` | enum\|null | `manual`, `subscription_create`, `subscription_cycle`, `subscription_update`, `upcoming` | Why the invoice was created. |
| `collection_method` | enum | default `charge_automatically`; other value `send_invoice` | Charging automatically attempts the customer's default source; sending emails payment instructions. |
| `created` | timestamp | | Time at which the object was created. |
| `currency` | enum | ISO-4217 lowercase, supported currency | Three-letter ISO currency code. |
| `customer` | string | ID of the customer to bill | The ID of the customer to bill. |
| `customer_address`, `customer_email`, `customer_name`, `customer_phone`, `customer_shipping`, `customer_tax_exempt`, `customer_tax_ids` | object/string/null | nullable; **frozen at finalization** | Copied from the customer when the invoice is finalized and then immutable. |
| `default_payment_method` / `default_source` | string\|null | | Payment instrument to charge for this invoice. |
| `description` | string\|null | "memo" in the Dashboard | Arbitrary string attached to the object. |
| `discounts` / `default_tax_rates` | array | | Discounts and tax rates applied. |
| `due_date` | timestamp\|null | only valid when `collection_method=send_invoice` | Date the invoice is due. (https://docs.stripe.com/api/invoices/create) |
| `days_until_due` | integer (write-side) | only valid when `collection_method=send_invoice` | The number of days from when the invoice is created until it is due; source of `due_date`. (https://docs.stripe.com/api/invoices/create) |
| `effective_at` | timestamp\|null | | Date the invoice takes effect. |
| `hosted_invoice_url` | string\|null | null until finalized | Hosted invoice page where customers can view and pay. |
| `invoice_pdf` | string\|null | null until finalized | PDF download link. |
| `last_finalization_error` | object\|null | | Why finalization failed (e.g. `requires_location_inputs`); surfaced by `invoice.finalization_failed`. |
| `lines` | list | sorted: pending items reverse-chronological, then subscription items reverse-chronological, then items added after creation chronologically | The individual line items that make up the invoice. |
| `metadata` | map\|null | ≤50 keys | Key-value pairs. |
| `next_payment_attempt` | timestamp\|null | set after an attempt | Date when the next collection attempt will be made (dunning/Smart Retries). |
| `number` | string\|null | assigned at finalization | Human-readable invoice number. |
| `payment_settings` | object | `{default_mandate, payment_method_options, payment_method_types}` | Payment method configuration for the invoice. |
| `period_start` / `period_end` | timestamp | | Earliest / latest timestamp at which invoice items can be associated with this invoice. |
| `status` | enum\|null | one of `draft`,`open`,`paid`,`uncollectible`,`void` | The status of the invoice. |
| `status_transitions` | object | `{finalized_at, marked_uncollectible_at, paid_at, voided_at}` | The timestamps for each status transition. |
| `amount_due`, `amount_paid`, `amount_remaining`, `amount_overpaid`, `amount_shipping`, `subtotal`, `subtotal_excluding_tax`, `total`, `total_excluding_tax` | integer | smallest currency unit | Balances and totals. |
| `attempt_count` | integer | starts `0` | Number of collection attempts made so far. |
| `attempted` | boolean | | Whether an attempt has been made. |
| `post_payment_credit_notes_amount`, `pre_payment_credit_notes_amount` | integer | | Credit note amounts applied after/before payment. |
| `starting_balance`, `ending_balance` | integer\|null | | Customer balance at start/end of the invoice period. |
| `webhooks_delivered_at` | timestamp\|null | | When webhooks related to the invoice were delivered. |
| `receipt_number`, `statement_descriptor`, `footer` | string\|null | | Display fields. |

## 3.4 `invoice_line_item`
Purpose: the billed items; also the anchor that credit note lines point at (`invoice_line_item`). Source: The Invoice Line Item object (https://docs.stripe.com/api/invoice-line-item/object).

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | PK, `il_…` | Unique identifier for the object. |
| `object` | string | fixed `"line_item"` | Object type. |
| `amount` | integer | smallest currency unit | The amount of the line item. |
| `currency` | enum | | Three-letter ISO currency code. |
| `description` | string\|null | | Arbitrary string displayed on the invoice. |
| `discountable` | boolean | | Whether discounts can be applied. |
| `discount_amounts`, `taxes` | array | | Per-discount and per-tax amounts. |
| `invoice` | string\|null | | The ID of the invoice that contains this line item. |
| `metadata` | map | | Key-value pairs. |
| `parent` | object\|null | `{type: invoice_item_details\|subscription_item_details, …}` | The parent that generated this line item; exposes `proration` for proration lines. |
| `period` | object | `{start, end}` | The period this line item covers (used for revenue recognition). |
| `pricing` | object | `{type: price_details, price_details{price,product}, unit_amount_decimal}` | Pricing information of the line item. |
| `quantity`, `quantity_decimal` | integer\|null (deprecated), decimal string | non-negative, ≤12 decimals | Quantity of units. |
| `subtotal` | integer | | Amount before tax. |
| `invoice` / `invoicenullable` | string\|null | | Containing invoice. |

## 3.5 `invoice_payment`
Purpose: a payment credited to an invoice; distinguishes the auto-created default payment from manually applied ones. Source: The Invoice Payment object (https://docs.stripe.com/api/invoice-payment/object).

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | PK, `inpay_…` | Unique identifier for the object. |
| `object` | string | fixed `"invoice_payment"` | Object type. |
| `amount_requested` | integer | smallest currency unit | Amount intended to be paid toward this invoice. |
| `amount_paid` | integer\|null | null until `paid`; may be less than `amount_requested` | Amount that was actually paid. |
| `created` | timestamp | | Creation time. |
| `currency` | string | | Three-letter ISO currency code. |
| `invoice` | string | FK → invoice | The invoice that was paid. |
| `is_default` | boolean | `true` for the auto-created payment; when `true` the linked PaymentIntent can't be edited or canceled directly | Stripe creates a default InvoicePayment at finalization and keeps it synchronized with `amount_remaining`. |
| `payment` | object | `{type: payment_intent, payment_intent: pi_…}` | Details on the payment. |
| `status` | enum | `open`, `paid`, `canceled` | The status of the payment. |
| `status_transitions` | object | `{canceled_at, paid_at}` | Timestamps for payment transitions. |

## 3.6 `credit_note`
Purpose: adjust a finalized invoice downward without voiding it, and route the money to a refund / customer credit / out-of-band credit. Source: The Credit Note object and Create a credit note (https://docs.stripe.com/api/credit_notes/object, https://docs.stripe.com/api/credit_notes/create).

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | PK, `cn_…` | Unique identifier for the object. |
| `object` | string | fixed `"credit_note"` | Object type. |
| `amount`, `subtotal`, `total` | integer | smallest currency unit | Total / subtotal (excluding exclusive tax and invoice-level discounts) / total including tax and all discount. |
| `amount_shipping` | integer | | Shipping amount credited. |
| `created` | timestamp | | Creation time. |
| `currency` | enum | | Three-letter ISO currency code. |
| `customer` | string | FK → customer | ID of the customer. |
| `customer_balance_transaction` | string\|null | | Credit applied to the customer balance, if any. |
| `discount_amount`, `discount_amounts` | integer, array | | Discount amounts credited. |
| `effective_at` | timestamp\|null | | Effective date of the credit. |
| `invoice` | string | FK → invoice | ID of the invoice. |
| `lines` | object | list of `credit_note_line_item` | Line items that make up the credit note. |
| `memo` | string\|null | | Customer-facing text that appears on the credit note PDF. |
| `metadata` | map\|null | | Key-value pairs. |
| `number` | string | e.g. `C9E0C52C-0036-CN-01` | Credit note number. |
| `out_of_band_amount` | integer\|null | sums with refunds + credits to `post_payment_amount` | Amount credited outside of Stripe. |
| `pdf` | string | | PDF link. |
| `post_payment_amount` | integer | | Amount credited after payment (excess to refund/credit). |
| `pre_payment_amount` | integer | | Amount applied against the invoice's remaining balance. |
| `reason` | enum\|null | `duplicate`, `fraudulent`, `order_change`, `product_unsatisfactory` | Reason for issuing the credit note. |
| `refunds` | array | | Refunds attached to the credit note. |
| `status` | enum | `issued`, `void` | Status of this credit note. |
| `type` | enum | `pre_payment`, `post_payment`, `mixed` | Whether the credit reduced the balance, came after payment, or both. |
| `voided_at` | timestamp\|null | | When the credit note was voided. |

## 3.7 `credit_note_line_item`
Purpose: itemizes what was credited, linking back to `invoice_line_item`. Source: The Credit Note Line Item object (https://docs.stripe.com/api/credit_notes/line_item).

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | PK, `cnli_…` | Unique identifier for the object. |
| `object` | string | fixed `"credit_note_line_item"` | Object type. |
| `amount` | integer | | Gross amount being credited, excluding tax and discounts. |
| `description` | string\|null | | Description of the item being credited. |
| `invoice_line_item` | string\|null | FK → invoice_line_item (required when `type=invoice_line_item`) | ID of the invoice line item being credited. |
| `quantity` | integer\|null | | Number of units being credited. |
| `type` | enum | `invoice_line_item`, `custom_line_item` | Type of the credit note line item. |
| `unit_amount`, `unit_amount_decimal` | integer\|null, decimal string\|null | ≤12 decimals | Cost of each unit being credited. |
| `tax_rates`, `taxes`, `discount_amounts` | array | | Tax and discount detail. |

## 3.8 `payment_attempt` (payment intent)
Purpose: record of one collection attempt, including the decline that drives the retry clock. Source: https://docs.stripe.com/payments/paymentintents/lifecycle and https://docs.stripe.com/payments/payment-intents/verifying-status.

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | PK, `pi_…` | Unique identifier for the object. |
| `object` | string | fixed `"payment_intent"` | Object type. |
| `status` | enum | `requires_payment_method`, `requires_confirmation`, `requires_action`, `processing`, `requires_capture`, `succeeded`, `canceled` | Tracks the status of the payment. On failure the status returns to `requires_payment_method` so the payment can be retried. |
| `amount` / `amount_received` | integer | smallest currency unit | Amount intended / received. |
| `customer` | string | FK → customer | Customer this PaymentIntent is for. |
| `currency` | enum | | Three-letter ISO currency code. |
| `invoice` | string\|null | FK → invoice | Invoice this attempt relates to. |
| `client_secret` | string | | Secret used with the hosted invoice page for authentication flows. |
| `next_action` | object\|null | | The next step the customer must handle (e.g. 3D Secure) when `status=requires_action`. |
| `last_payment_error` | object\|null | | Error object (`code`, `decline_code`, `message`, `advice_code`) describing why the attempt failed. |
| `latest_charge` | string\|null | `ch_…` | ID of the most recent charge created by this intent. |

## 3.9 `retry_policy` (account dunning configuration)
Purpose: the dated recovery clock applied to every failed collection. Source: https://docs.stripe.com/billing/revenue-recovery/smart-retries.

| field | type | constraints / default | description |
|---|---|---|---|
| `mode` | enum | `smart_retries` (recommended) or `custom` | Smart Retries chooses the best times to retry failed payment attempts using an AI model; custom rules define up to three retries, each with a number of days after the previous attempt. |
| `retry_count` | integer | for Smart Retries a specific number of times; recommended default **8** | Number of retries within the retry window. |
| `retry_window` | enum | `1_week`, `2_weeks`, `3_weeks`, `1_month`, `2_months`; recommended default `2_weeks` | Maximum duration in which retries occur. |
| `custom_rules` | array | ≤3 entries, each `{days_after_previous_attempt}` | Used when `mode=custom`. |
| `on_exhaustion` | enum | `mark_uncollectible`, `leave_open` | What the desk does after the final attempt ("After the final payment attempt, we make no further payment attempts"). |
| `automatic_email_reminders` | boolean | derived from the "Email finalized invoices to customers" and reminder settings | Whether the desk sends reminders at the configured days past due. |
| `applies_to` | enum | `recurring_invoices`, `one_off_invoices`, `both` | Stripe configures one-time invoice retries separately from recurring invoice retries. |
| `updated` | timestamp | | Changing settings only affects future retries. |

## 3.10 `event`
Purpose: the outbound webhook ledger; every state advance writes one, and it is how the desk verifies effects. Source: https://docs.stripe.com/api/events/types and https://docs.stripe.com/billing/subscriptions/webhooks.

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | PK, `evt_…` | Unique identifier for the event. |
| `object` | string | fixed `"event"` | Object type. |
| `api_version` | string\|null | | Stripe API version used to render `data.object`. |
| `created` | timestamp | | Time at which the event was created. |
| `type` | string | e.g. `invoice.finalized`, `invoice.payment_failed` | Description of the event. |
| `data.object` | object | | The object the event concerns (e.g. the Invoice). |
| `livemode` | boolean | | Whether the object exists in live mode. |
| `pending_webhooks` | integer | | Number of webhooks not yet successfully delivered. |
| `request.id` / `request.idempotency_key` | string\|null | | The request that caused the event, and the idempotency key if one was used. |

# 4. Tools

Naming, parameters and enums below follow the Stripe endpoints named in each row.

### Discovery / configuration
1. **`get_account_configuration`** — *Use case:* load the desk's collection settings before working a queue. Params: none. Behavior: returns merchant account currency, default `collection_method`, whether finalized invoices are emailed, the `retry_policy`, and the remittance/settlement defaults. Returns the account configuration object incl. nested `retry_policy`. Errors: 401. (Source: retry configuration surface in https://docs.stripe.com/billing/revenue-recovery/smart-retries and the `auto_advance` feature table in https://docs.stripe.com/invoicing/integration/automatic-advancement-collection.)
2. **`update_retry_policy`** — *Use case:* change the dunning clock (e.g. move from 8 tries/2 weeks to 3 retries over 1 month). Params: `mode` (enum, default `smart_retries`), `retry_count` (int, default 8), `retry_window` (enum, default `2_weeks`), `custom_rules` (array ≤3, only when `mode=custom`), `on_exhaustion` (enum, default `leave_open`), `applies_to` (enum, default `both`). Behavior: writes the policy; **only affects future retries**, never re-opens a finished dunning cycle. Returns updated `retry_policy`. Errors: 400 `invalid_request_error` when `custom_rules` has >3 entries or `retry_count` is out of range. (Source: https://docs.stripe.com/billing/revenue-recovery/smart-retries — "You can configure up to three retries, each with a specific number of days after the previous attempt… Changing your subscription settings only affects future retries.")
3. **`get_reference_data`** — *Use case:* resolve enum tables for validation and for surfacing decline codes / event types. Params: `table` (enum, optional; omit to get all — `invoice_status`, `collection_method`, `credit_note_reason`, `credit_note_status`, `credit_note_type`, `invoice_payment_status`, `payment_intent_status`, `decline_code`, `event_type`, `currency`, `retry_window`, `local_payment_method_retry`). Behavior: returns the lookup tables in §6. Returns `{tables: {...}}`. Errors: 400 unknown table.
4. **`list_customers`** — *Use case:* find the counterparty to bill. Params: `email` (string, optional), `limit` (int, default 10, max 100), `starting_after` (string, optional). Behavior: cursor-paginated list. Returns `{object:"list", data:[customer…], has_more, url}`. Errors: 400 invalid limit.
5. **`get_customer`** — *Use case:* inspect credit balance, `invoice_settings.default_payment_method` and delinquent flag before finalizing/retrying. Params: `customer_id` (string, required). Returns the `customer` object plus `payment_methods[]`. Errors: 404 `resource_missing` ("No such customer").
6. **`update_customer_payment_method`** — *Use case:* the required recovery path after a hard decline (without a new payment method its retries never execute). Params: `customer_id` (required), `default_payment_method` (string, required), `scope` (enum, default `invoice_settings`; `invoice_settings` writes `invoice_settings.default_payment_method`, `legacy_source` writes `default_source`). Behavior: writes the field *where the previous payment failed* (per Stripe's warning). Returns updated `customer`. Errors: 400 when the payment method isn't attached to the customer. (Source: https://docs.stripe.com/billing/revenue-recovery/smart-retries — "When you update payment methods after a failed payment attempt, update the field where the previous payment failed.")
7. **`list_customer_payments`** — *Use case:* find a payment (e.g. a bank transfer received outside the invoice flow) that must be applied to an open invoice. Params: `customer_id` (required), `status` (enum `succeeded`,`processing`,`requires_payment_method`, optional), `limit`. Returns `{object:"list", data:[payment_attempt…]}`. Errors: 404.
8. **`list_invoices`** — *Use case:* work the receivables queue. Params: `customer_id` (optional), `status` (enum `draft`,`open`,`paid`,`uncollectible`,`void`, optional), `collection_method` (optional), `due_date` (`{gte,lte}`, optional), `limit` (default 10), `starting_after`. Returns list of invoice objects. Errors: 400.
9. **`get_invoice`** — *Use case:* read one invoice with `lines` and `payments` included. Params: `invoice_id` (required), `expand` (array, optional — `lines.data`, `payments.data`). Returns full invoice object (§7). Errors: 404.
10. **`list_invoice_line_items`** — *Use case:* needed before issuing a credit note, because credit note lines reference `invoice_line_item` ids. Params: `invoice_id` (required), `limit`, `starting_after`. Returns `{object:"list", data:[line_item…], has_more, url:"/v1/invoices/{id}/lines"}`. Errors: 404.

### Invoice state advancement
11. **`create_invoice`** — *Use case:* raise a new receivable. Params: `customer_id` (required), `collection_method` (enum, default `charge_automatically`), `auto_advance` (bool, default `false`), `days_until_due` (int, only valid when `collection_method=send_invoice`), `due_date` (timestamp, only valid when `send_invoice`), `description`, `default_payment_method`, `number`, `statement_descriptor`, `footer`, `metadata`. Behavior: creates a `draft` invoice; it "remains a draft until you finalize". Returns invoice object with `status:"draft"` and zero amounts. Errors: 400 `invalid_request_error` if the customer ID is invalid; 400 if `due_date`/`days_until_due` are sent with `charge_automatically`. (Source: https://docs.stripe.com/api/invoices/create.)
12. **`add_invoice_line_item`** — *Use case:* add the billed item(s) to a draft invoice. Params: `invoice_id` (required), `amount` (int, required; negative applies a credit), `currency` (enum, default account currency), `description`, `quantity` (int, default 1), `period` (`{start,end}`), `metadata`. Behavior: appends a line item; only allowed before finalization ("Updating an invoice's line item is only possible before the invoice is finalized"). Returns the invoice line item. Errors: 400 when the invoice is not `draft`.
13. **`update_invoice`** — *Use case:* correct a draft, or re-arm/adjust collection on an open invoice (set/adjust `next_payment_attempt`, toggle `auto_advance`). Params: `invoice_id` (required), `auto_advance` (bool), `description`, `due_date`, `days_until_due`, `collection_method`, `default_payment_method`, `metadata`. Behavior: draft invoices accept the full set; open invoices accept only the limited edit set (metadata/description-type fields). Returns invoice object. Errors: 400 `invalid_request_error` "Invoice is not editable" if amount-affecting fields are sent on a non-draft invoice. (Source: https://docs.stripe.com/invoicing/overview and https://docs.stripe.com/invoicing/invoice-edits.)
14. **`delete_draft_invoice`** — *Use case:* remove an erroneously created draft. Params: `invoice_id` (required). Behavior: deletes a draft invoice; "You can't recover a deleted invoice." Returns `{id, object:"invoice", deleted:true}`. Errors: 400 if the invoice is not `draft`. (Source: https://docs.stripe.com/invoicing/overview — "You can delete a `draft` invoice.")
15. **`finalize_invoice`** — *Use case:* make the receivable collectible. Params: `invoice_id` (required), `auto_advance` (bool, optional). Behavior: `draft` → `open`; assigns the invoice number, makes amount/customer fields immutable, creates an incomplete payment intent and the default `invoice_payment` synchronized to `amount_remaining`, generates `hosted_invoice_url` and `invoice_pdf`, and emits `invoice.finalized`. Returns invoice with `status:"open"` and `status_transitions.finalized_at` set. Errors: 400 when finalization can't complete (populates `last_finalization_error`, emits `invoice.finalization_failed`, e.g. `automatic_tax.status=requires_location_inputs`). (Source: https://docs.stripe.com/invoicing/integration/workflow-transitions.)
16. **`send_invoice`** — *Use case:* email an already-finalized invoice for manual payment. Params: `invoice_id` (required). Behavior: `open` → `open`; emits `invoice.sent`; only meaningful for `collection_method=send_invoice`. Returns the invoice. Errors: 400 when the invoice isn't finalized or has open payments. (Source: transition table in https://docs.stripe.com/invoicing/integration/workflow-transitions.)
17. **`pay_invoice`** — *Use case:* attempt collection now (initial attempt or an out-of-band retry). Params: `invoice_id` (required), `payment_method` (string, optional — defaults to the invoice/customer default), `amount` (int, optional, ≤ `amount_remaining` for partial payments), `off_session` (bool, default `true`). Behavior: on success `open`/`uncollectible` → `paid` and emits `invoice.paid`; on failure the invoice stays `open` (or stays `uncollectible`), `attempt_count` increments, `next_payment_attempt` is set from the retry policy, and `invoice.payment_failed` is emitted; a hard decline code means the scheduled retry only executes once a new payment method is detected. Returns `{invoice, payment_attempt}`. Errors: 402 `card_error` with `code`/`decline_code`/`advice_code`; 400 if the invoice isn't finalized ("If an invoice isn't finalized, you can't collect payment"). (Sources: transition table https://docs.stripe.com/invoicing/integration/workflow-transitions; retry semantics https://docs.stripe.com/billing/revenue-recovery/smart-retries; partial payments https://docs.stripe.com/invoicing/partial-payments.)
18. **`mark_invoice_paid_out_of_band`** — *Use case:* customer paid by cheque/wire outside the platform. Params: `invoice_id` (required), `paid_out_of_band` (bool, default `true`), `amount_paid` (int, optional; < total only if recording a partial). Behavior: sets `status=paid` with `status_transitions.paid_at`, no payment intent is charged. Returns invoice. Errors: 400 if the invoice has open payments or isn't `open`/`uncollectible`. (Source: https://docs.stripe.com/invoicing/overview — "If a customer pays an invoice out of band (outside of Stripe), you can manually change the status to `paid` through the Dashboard or API.")
19. **`void_invoice`** — *Use case:* cancel an unpaid receivable while keeping the paper trail. Params: `invoice_id` (required). Behavior: only an `open` or `uncollectible` invoice may be voided; sets `status=void` and `status_transitions.voided_at`, emits `invoice.voided`; terminal (voided invoices are zero-value for reporting and not payable); blocked when the invoice has `open` or `paid` payments. Returns invoice. Errors: 400 `invalid_request_error` "The invoice could not be voided due to its current status". (Sources: https://docs.stripe.com/invoicing/overview; https://docs.stripe.com/invoicing/partial-payments.)
20. **`mark_invoice_uncollectible`** — *Use case:* write off likely bad debt (bankruptcy etc.). Params: `invoice_id` (required). Behavior: `open` → `uncollectible`, sets `status_transitions.marked_uncollectible_at`, emits `invoice.marked_uncollectible`; no further retries. Returns invoice. Errors: 400 when the invoice has `open` payments ("When an invoice has `open` payments, you can't mark it uncollectible"). (Sources: https://docs.stripe.com/invoicing/integration/workflow-transitions; https://docs.stripe.com/invoicing/partial-payments.)

### Payment application
21. **`list_invoice_payments`** — *Use case:* see which payments are credited to an invoice and whether a default payment is still open. Params: `invoice_id` (required), `status` (enum `open`,`paid`,`canceled`, optional), `limit`. Returns `{object:"list", data:[invoice_payment…]}`. Errors: 404.
22. **`attach_payment_to_invoice`** — *Use case:* apply an already-received payment to an open invoice, or fix a reconciliation mistake. Params: `invoice_id` (required), `payment_intent_id` (required). Behavior: applies the *entire* payment (partial application isn't allowed), requires the payment amount ≤ the invoice's unpaid balance and the same customer; full coverage moves the invoice to `paid`. Returns the created/updated `invoice_payment`. Errors: 400 `invalid_request_error` for amount > `amount_remaining`, customer mismatch, or a payment already applied elsewhere. (Source: https://docs.stripe.com/invoicing/apply-payments.)
23. **`detach_payment_from_invoice`** — *Use case:* unapply a payment to reopen a wrongly-closed invoice. Params: `invoice_id` (required), `invoice_payment_id` (required). Behavior: detaches, moves the invoice back to `open`, emits `invoice_payment.detached`; **only allowed when `collection_method=send_invoice`**; automatic collection is off by default after reopening. Returns the updated invoice. Errors: 400 when `collection_method=charge_automatically`. (Source: https://docs.stripe.com/invoicing/apply-payments.)

### Credit notes
24. **`preview_credit_note`** — *Use case:* compute how much reduces the balance vs. how much must be refunded before issuing. Params: `invoice_id` (required), `lines` (array of `{invoice_line_item, amount, quantity}`), `amount` (int, alternative to `lines`), `shipping_cost` (object). Behavior: returns a preview with `pre_payment_amount` and `post_payment_amount` and the line items. Returns the previewed credit note (unsaved, no id persisted). Errors: 400 if the requested amount exceeds the creditable amount. (Sources: https://docs.stripe.com/api/credit_notes/preview; https://docs.stripe.com/invoicing/partial-payments.)
25. **`create_credit_note`** — *Use case:* correct an overcharge, undelivered service, or negotiated discount on a finalized invoice. Params: `invoice_id` (required), `lines` or `amount` (one required), `reason` (enum `duplicate`,`fraudulent`,`order_change`,`product_unsatisfactory`), `memo` (string), `refund_amount` (int), `credit_amount` (int), `out_of_band_amount` (int), `refunds` (array), `effective_at`, `email_type`, `metadata`. Behavior: reduces `amount_remaining`/`amount_due` but not below zero (that part is `pre_payment_amount`); the excess is `post_payment_amount` and the sum of refunds + customer-balance credits + out-of-band credits must equal it; reduces the invoice balance to zero ⇒ invoice `paid`; multiple credit notes per invoice are allowed; combined credits+refunds may never exceed the invoice amount. Returns the `credit_note`. Errors: 400 `invalid_request_error` when the allocation doesn't sum to `post_payment_amount`, or when the invoice is a non-creditable state. (Sources: https://docs.stripe.com/api/credit_notes/create; https://docs.stripe.com/invoicing/overview; https://docs.stripe.com/invoicing/partial-payments.)
26. **`void_credit_note`** — *Use case:* cancel a mistaken credit note. Params: `credit_note_id` (required). Behavior: `issued` → `void`, sets `voided_at`; cannot be undone. Returns the `credit_note`. Errors: 400 when the credit note is already `void`. (Source: https://docs.stripe.com/api/credit_notes/void.)
27. **`list_credit_notes`** — *Use case:* audit all corrections against an invoice or a status. Params: `invoice_id` (optional), `status` (enum `issued`,`void`, optional), `limit`. Returns `{object:"list", data:[credit_note…]}` with nested `lines`. Errors: 400.

### Event ledger / dated inventory
28. **`list_events`** — *Use case:* verify that a state advance actually emitted its event. Params: `type` (string, e.g. `invoice.payment_failed`, optional), `invoice_id` (optional), `created` (`{gte,lte}`, optional), `limit`. Returns `{object:"list", data:[event…]}`. Errors: 400 unknown type.
29. **`get_event`** — *Use case:* inspect a single event and its `data.object` snapshot. Params: `event_id` (required). Returns the `event`. Errors: 404.
30. **`list_collection_deadlines`** — *Use case:* the dated collection queue the desk works each day. Params: `as_of` (timestamp, default now), `window` (`{from,to}`, default next 14 days), `customer_id` (optional). Behavior: derived view over invoice fields `due_date`, `next_payment_attempt`, `attempt_count`, `status_transitions`, and the retry policy's window end; each row reports the invoice, its next dated obligation, its kind (`due`, `retry_attempt`, `dunning_window_end`, `uncollectible_decision`), and `days_until`. Returns `{as_of, deadlines:[…]}`. Errors: 400 invalid window.

**Representative source operations excluded as redundant or peripheral:** Subscriptions, Subscription Items, Plans/Prices/Products CRUD (recurring-billing scaffolding, not receivables collection); `create_preview`/upcoming-invoice preview (read-only projection of `create_invoice`); Invoice Items as a separate resource (folded into `add_invoice_line_item`); the Search API and customer create/update generic endpoints; Tax Rates/Tax IDs CRUD and automatic-tax configuration; Refunds as a standalone resource (reached through credit-note `refunds`/`refund_amount`); Payment Methods CRUD (only the default-method write path is kept as a recovery tool); Webhook Endpoint management and event resend; Accounts v2 / Connect, Quotes, Meters, Customer Portal Sessions, Test Clocks; Invoice Rendering Templates; thin getters for merchants, tax codes and country specs.

# 5. State & Rules

**Invoice state machine** (verbatim transition table, https://docs.stripe.com/invoicing/integration/workflow-transitions):
- `draft` → `open` via finalize (emits `invoice.finalized`); `draft` → deleted via delete (emits `invoice.deleted`).
- `open` → `paid` via pay (emits `invoice.paid`); `open` → `open` via pay-failure (emits `invoice.payment_failed`); `open` → `open` via send (emits `invoice.sent`); `open` → `void` via void (emits `invoice.voided`); `open` → `uncollectible` via mark_uncollectible (`invoice.marked_uncollectible`).
- `uncollectible` → `paid` via pay (`invoice.paid`); `uncollectible` → `uncollectible` on pay failure; `uncollectible` → `void` via void.
- `paid` and `void` are terminal: "This status is terminal, which means that the invoice's status can never change." The one documented exception is unapplying payments, which returns an invoice to `open` and is allowed **only** for `collection_method=send_invoice`.
- Only `draft` invoices may be deleted, and deletion is irreversible; a draft with no lines may still be finalized by the desk (amount zero ⇒ auto-`paid` if below the minimum chargeable amount).

**Finalization rules** (https://docs.stripe.com/invoicing/integration/workflow-transitions):
- Finalizing allows payment, assigns `number`, freezes `customer_address`, `customer_email`, `customer_name`, `customer_phone`, `customer_shipping`, `customer_tax_exempt`, `customer_tax_ids`, creates an incomplete payment intent, generates the hosted page and PDF, and creates the default `invoice_payment` kept synchronized with `amount_remaining`.
- After finalization no amount- or customer-affecting field may change; corrections must use a credit note, or void → duplicate → reissue.
- Immutability exists to satisfy tax-compliance retention ("finalized invoices be retained—as they were finalized—for a legally required minimum time period").

**Automatic advancement & dated rules** (https://docs.stripe.com/invoicing/integration/automatic-advancement-collection, https://docs.stripe.com/billing/revenue-recovery/smart-retries):
- API-created invoices default `auto_advance=false`; `auto_advance` may only be updated while the invoice is `draft` or `open`; `paid`, `void` and `uncollectible` invoices always have it off.
- With automatic collection on, Stripe waits **1 hour** after a successful `invoice.created` webhook response before attempting payment, and waits **72 hours** if no successful response arrives before finalizing/sending.
- After each attempt `next_payment_attempt` is set from the current policy; `attempt_count` on `invoice.payment_failed` reports attempts made so far. For automations users `next_payment_attempt` appears on `invoice.updated` instead.
- Smart Retries policies are expressed as a number of tries within `1 week / 2 weeks / 3 weeks / 1 month / 2 months`; the recommended default is **8 tries within 2 weeks**. Custom schedules allow up to **3 retries**, each a number of days after the previous attempt. Changing settings affects only *future* retries, and after the final attempt no further attempts are made.
- Hard decline codes (`incorrect_number`, `lost_card`, `pickup_card`, `stolen_card`, `revocation_of_authorization`, `revocation_of_all_authorizations`, `authentication_required`, `highest_risk_level`, `transaction_not_allowed`) mean retries are *scheduled but do not execute* until a new payment method is detected; unexecuted retries create no Charge.
- Local payment method retries are separate and limited: ACH Direct Debit **2 retries / 40 days**, ACSS **1 / 30**, AU BECS **4 / 30**, Bacs **2 / 30**, NZ BECS **1 / 30**, SEPA **2 / 30**, all only for `insufficient_funds`-class retryable failures.
- Outcomes after exhaustion are configurable: cancel the billing relationship, mark it unpaid, or leave the invoice past due and open.

**Invoice payment / application rules** (https://docs.stripe.com/invoicing/apply-payments, https://docs.stripe.com/invoicing/partial-payments):
- A payment attaches only if its amount is ≤ the invoice's unpaid balance and it belongs to the same customer; partial application of one payment across invoices is forbidden; full coverage ⇒ `paid`.
- An invoice with `open` or `paid` payments cannot be voided or edited; with `open` payments it cannot be marked uncollectible. Canceling the associated PaymentIntent moves a non-default invoice payment to `canceled`.
- Overpayment credits the excess to the customer balance with transaction type `invoice_overpaid` and emits `invoice.overpaid`.
- Reopened invoices have automatic collection off by default; reminders then follow the configured days-past-due schedule from the original due date.

**Credit note rules** (https://docs.stripe.com/api/credit_notes/create, https://docs.stripe.com/invoicing/overview):
- Credit notes may be issued against `open`, `paid` (and via the API against `uncollectible`) invoices; they are the *only* sanctioned way to change a finalized amount. They may not be created for draft invoices.
- `pre_payment_amount` reduces the balance (not below zero); `post_payment_amount` = excess, and `refunds + credit_amount + out_of_band_amount` must equal it. Reducing the balance to zero moves the invoice to `paid`.
- Combined credit notes plus refunds on an invoice may never exceed the invoice amount; a `refund_amount` refunds the invoice's most recent payment and fails if that payment was already refunded or is too small (use `refunds` to link separately created refunds).
- Credit note status machine: `issued` → `void` only.

**Idempotency & errors** (https://docs.stripe.com/api/idempotent_requests, https://docs.stripe.com/api/errors):
- All state-changing tools accept an `idempotency_key` (≤255 chars, e.g. a V4 UUID). The first result (status code + body) is stored and replayed for 24 hours; reuse with different endpoint/parameters raises `idempotency_error`. Read tools take no key.
- Error envelope: `{error: {type, code, decline_code, message, param, doc_url, advice_code, payment_intent, payment_method}}`; types are `api_error`, `card_error`, `idempotency_error`, `invalid_request_error`; HTTP codes 200/400/401/402/403/404/409/424/429/500-504 per the documented summary.

# 6. Reference Data

Ship these tables from `get_reference_data`. Sets marked (+) are complete as defined by the source and are naturally short; decline codes, event types and currencies are curated to 10–20 entries.

**`invoice_status`** (+ source: https://docs.stripe.com/invoicing/overview)
| value | description | allowed actions |
|---|---|---|
| `draft` | The invoice isn't ready to use. All invoices start in `draft` status. | Edit any part; finalize; delete (if not subscription-linked) |
| `open` | The invoice is finalized and awaiting payment. | Send; edit limited elements; set paid/void/uncollectible; detach payments |
| `paid` | This invoice is paid (terminal). | Reopen by unapplying payments; detach payments |
| `void` | This invoice is canceled (terminal). | None |
| `uncollectible` | The customer is unlikely to pay; treat as bad debt. | Set void or paid |

**`collection_method`** (+): `charge_automatically` (attempt payment using the default source attached to the customer), `send_invoice` (email payment instructions to the customer).

**`credit_note_reason`** (+): `duplicate`, `fraudulent`, `order_change`, `product_unsatisfactory`.
**`credit_note_status`** (+): `issued`, `void`. **`credit_note_type`**: `pre_payment`, `post_payment`, `mixed`.
**`invoice_payment_status`** (+): `open` (incomplete, not credited), `paid` (complete and credited), `canceled`.
**`payment_intent_status`** (+): `requires_payment_method`, `requires_confirmation`, `requires_action`, `processing`, `requires_capture`, `succeeded`, `canceled`.
**`retry_window`** (+): `1_week`, `2_weeks`, `3_weeks`, `1_month`, `2_months`.

**`decline_code`** (curated 20 from https://docs.stripe.com/declines/codes; `hard=true` ⇒ needs a new payment method before a retry can execute)
| code | description | hard |
|---|---|---|
| `authentication_required` | Transaction requires authentication such as 3D Secure. | true |
| `authentication_not_handled` | Customer proceeded without performing the required authentication. | false |
| `card_velocity_exceeded` | Customer exceeded balance/credit/transaction limit on the card. | false |
| `do_not_honor` | Card declined for an unknown reason. | false |
| `expired_card` | The card has expired. | false |
| `fraudulent` | Stripe suspects fraud; do not report detail to the customer. | false |
| `generic_decline` | Unknown reason or blocked by Radar/Adaptive Acceptance. | false |
| `incorrect_cvc` | CVC number is incorrect. | false |
| `incorrect_number` | Card number is incorrect. | true |
| `insufficient_funds` | Card has insufficient funds. | false |
| `invalid_amount` | Amount is invalid or exceeds the allowed amount. | false |
| `invoice_not_creditable` | (desk-side) Credit note allocation exceeds the creditable amount. | — |
| `issuer_not_available` | Card issuer couldn't be reached. | false |
| `lost_card` | Card reported lost. | true |
| `not_permitted` | The payment isn't permitted. | false |
| `pickup_card` | Card can't be used for this payment (possibly lost/stolen). | true |
| `processing_error` | An error occurred while processing the card. | false |
| `stolen_card` | Card reported stolen. | true |
| `try_again_later` | Declined for an unknown reason; retry. | false |
| `withdrawal_count_limit_exceeded` | Exceeded balance or credit limit on the card. | false |

**`event_type`** (curated from https://docs.stripe.com/api/events/types and https://docs.stripe.com/billing/subscriptions/webhooks)
| type | emitted when | resulting status |
|---|---|---|
| `invoice.created` | Invoice created and ready to be finalized. | `draft` |
| `invoice.finalized` | Invoice successfully finalized and ready to be paid. | `open` |
| `invoice.finalization_failed` | Invoice couldn't be finalized; inspect `last_finalization_error`. | unchanged |
| `invoice.sent` | Invoice sent to the customer. | `open` |
| `invoice.paid` | Invoice successfully paid. | `paid` |
| `invoice.payment_failed` | A payment attempt failed; `attempt_count` reports attempts. | unchanged (`open`/`uncollectible`) |
| `invoice.payment_action_required` | Invoice requires customer authentication. | unchanged |
| `invoice.marked_uncollectible` | Invoice marked uncollectible. | `uncollectible` |
| `invoice.voided` | Invoice voided. | `void` |
| `invoice.deleted` | Draft invoice deleted. | deleted |
| `invoice.overpaid` | Invoice overpaid; excess credited to the balance. | `paid` |
| `invoice.updated` | Payment succeeded or failed (`paid` flips; status may remain `open`). | unchanged |
| `invoice.upcoming` | A few days prior to renewal. | unchanged |
| `invoice_payment.detached` | A payment detached from an invoice (last 30 days listable). | `open` |
| `payment_intent.created` / `payment_intent.succeeded` | Payment intent created / completed. | — |
| `credit_note.created` / `credit_note.voided` | Credit note issued / voided. | `issued` / `void` |

**`currency`** (curated; ISO-4217 lowercase, "Must be a supported currency", https://docs.stripe.com/api/invoices/object): `usd`, `eur`, `gbp`, `cad`, `aud`, `nzd`, `jpy`, `sgd`, `chf`, `sek`, `nok`, `dkk`, `mxn`, `brl`, `inr`, `hkd`.

**`local_payment_method_retry`** (+ https://docs.stripe.com/billing/revenue-recovery/smart-retries)
| method | retryable failure | max retries | max retry period | mandate |
|---|---|---|---|---|
| ACH Direct Debit | Insufficient funds | 2 | 40 days | ACH Direct Debit mandates |
| ACSS Direct Debit | Insufficient funds | 1 | 30 days | ACSS mandates |
| Australia BECS Direct Debit | Insufficient funds | 4 | 30 days | AU BECS mandates |
| Bacs Direct Debit | Insufficient funds | 2 | 30 days | Bacs mandates |
| New Zealand BECS Direct Debit | Insufficient funds | 1 | 30 days | NZ BECS mandates |
| SEPA Direct Debit | Insufficient funds | 2 | 30 days | SEPA mandates |

**Seeded customer roster** (implementation guidance): 12–16 customers across 3 currencies, each with 1–3 attached payment methods, a `invoice_settings.default_payment_method`, at least two customers flagged `delinquent`, and one card on the Stripe test decline numbers so `insufficient_funds`, `expired_card`, `authentication_required` (soft) and `stolen_card` (hard) can all be exercised.

# 7. Response Examples

All bodies below are quoted from the Stripe API reference pages cited inline (hyperlink wrappers removed from ids; field values otherwise verbatim).

**Invoice, newly created (`status:"draft"`)** — https://docs.stripe.com/api/invoices/object
```json
{
  "id": "in_1MtHbELkdIwHu7ixl4OzzPMv",
  "object": "invoice",
  "account_country": "US",
  "account_name": "Stripe Docs",
  "account_tax_ids": null,
  "amount_due": 0,
  "amount_paid": 0,
  "amount_overpaid": 0,
  "amount_remaining": 0,
  "amount_shipping": 0,
  "application": null,
  "attempt_count": 0,
  "attempted": false,
  "auto_advance": false,
  "automatic_tax": { "enabled": false, "liability": null, "status": null },
  "billing_reason": "manual",
  "collection_method": "charge_automatically",
  "created": 1680644467,
  "currency": "usd",
  "custom_fields": null,
  "customer": "cus_NeZwdNtLEOXuvB",
  "customer_address": null,
  "customer_email": "jennyrosen@example.com",
  "customer_name": "Jenny Rosen",
  "customer_phone": null,
  "customer_shipping": null,
  "customer_tax_exempt": "none",
  "customer_tax_ids": [],
  "default_payment_method": null,
  "default_source": null,
  "default_tax_rates": [],
  "description": null,
  "discounts": [],
  "due_date": null,
  "ending_balance": null,
  "footer": null,
  "from_invoice": null,
  "hosted_invoice_url": null,
  "invoice_pdf": null,
  "issuer": { "type": "self" },
  "last_finalization_error": null,
  "latest_revision": null,
  "lines": { "object": "list", "data": [], "has_more": false, "total_count": 0, "url": "/v1/invoices/in_1MtHbELkdIwHu7ixl4OzzPMv/lines" },
  "livemode": false,
  "metadata": {},
  "next_payment_attempt": null,
  "number": null,
  "on_behalf_of": null,
  "parent": null,
  "payment_settings": { "default_mandate": null, "payment_method_options": null, "payment_method_types": null },
  "period_end": 1680644467,
  "period_start": 1680644467,
  "post_payment_credit_notes_amount": 0,
  "pre_payment_credit_notes_amount": 0,
  "receipt_number": null,
  "shipping_cost": null,
  "shipping_details": null,
  "starting_balance": 0,
  "statement_descriptor": null,
  "status": "draft",
  "status_transitions": { "finalized_at": null, "marked_uncollectible_at": null, "paid_at": null, "voided_at": null },
  "subtotal": 0,
  "subtotal_excluding_tax": 0,
  "test_clock": null,
  "total": 0,
  "total_discount_amounts": [],
  "total_excluding_tax": 0,
  "total_taxes": [],
  "transfer_data": null,
  "webhooks_delivered_at": 1680644467
}
```

**Invoice line item** — https://docs.stripe.com/api/invoice-line-item/object
```json
{
  "id": "il_tmp_1Nzo1ZGgdF1VjufLzD1UUn9R",
  "object": "line_item",
  "amount": 1000,
  "currency": "usd",
  "description": "My First Invoice Item (created for API docs)",
  "discount_amounts": [],
  "discountable": true,
  "discounts": [],
  "livemode": false,
  "metadata": {},
  "parent": {
    "type": "invoice_item_details",
    "invoice_item_details": {
      "invoice_item": "ii_1NpHiK2eZvKYlo2C9NdV8VrI",
      "proration": false,
      "proration_details": { "credited_items": null },
      "subscription": null
    }
  },
  "period": { "end": 1696975413, "start": 1696975413 },
  "pricing": {
    "price_details": { "price": "price_1NzlYfGgdF1VjufL0cVjLJVI", "product": "prod_OnMHDH6VBmYlTr" },
    "type": "price_details",
    "unit_amount_decimal": "1000"
  },
  "quantity": 1,
  "quantity_decimal": "1",
  "taxes": []
}
```

**Invoice payment list (the `payments` shape returned with an invoice)** — https://docs.stripe.com/api/invoice-payment/object
```json
{
  "object": "list",
  "url": "/v1/invoice_payments",
  "has_more": false,
  "data": [
    {
      "id": "inpay_1M3USa2eZvKYlo2CBjuwbq0N",
      "object": "invoice_payment",
      "amount_paid": 2000,
      "amount_requested": 2000,
      "created": 1391288554,
      "currency": "usd",
      "invoice": "in_103Q0w2eZvKYlo2C5PYwf6Wf",
      "is_default": true,
      "livemode": false,
      "payment": { "type": "payment_intent", "payment_intent": "pi_103Q0w2eZvKYlo2C364X582Z" },
      "status": "paid",
      "status_transitions": { "canceled_at": null, "paid_at": 1391288554 }
    }
  ]
}
```

**Credit note (issued, pre-payment)** — https://docs.stripe.com/api/credit_notes/object
```json
{
  "id": "cn_1MxvRqLkdIwHu7ixY0xbUcxk",
  "object": "credit_note",
  "amount": 1099,
  "amount_shipping": 0,
  "created": 1681750958,
  "currency": "usd",
  "customer": "cus_NjLgPhUokHubJC",
  "customer_balance_transaction": null,
  "discount_amount": 0,
  "discount_amounts": [],
  "invoice": "in_1MxvRkLkdIwHu7ixABNtI99m",
  "lines": {
    "object": "list",
    "data": [
      {
        "id": "cnli_1MxvRqLkdIwHu7ixFpdhBFQf",
        "object": "credit_note_line_item",
        "amount": 1099,
        "description": "T-shirt",
        "discount_amount": 0,
        "discount_amounts": [],
        "invoice_line_item": "il_1MxvRlLkdIwHu7ixnkbntxUV",
        "livemode": false,
        "quantity": 1,
        "tax_rates": [],
        "taxes": [],
        "type": "invoice_line_item",
        "unit_amount": 1099,
        "unit_amount_decimal": "1099"
      }
    ],
    "has_more": false,
    "url": "/v1/credit_notes/cn_1MxvRqLkdIwHu7ixY0xbUcxk/lines"
  },
  "livemode": false,
  "memo": null,
  "metadata": {},
  "number": "C9E0C52C-0036-CN-01",
  "out_of_band_amount": null,
  "pdf": "https://pay.stripe.com/credit_notes/acct_1M2JTkLkdIwHu7ix/test_.../pdf?s=ap",
  "pre_payment_amount": 1099,
  "post_payment_amount": 0,
  "reason": null,
  "refunds": [],
  "shipping_cost": null,
  "status": "issued",
  "subtotal": 1099,
  "subtotal_excluding_tax": 1099,
  "total": 1099,
  "total_excluding_tax": 1099,
  "total_taxes": [],
  "type": "pre_payment",
  "voided_at": null
}
```

**Customer** — https://docs.stripe.com/api/idempotent_requests (Sample metadata use cases, Customer example)
```json
{
  "id": "cus_123456789",
  "object": "customer",
  "address": { "city": "city", "country": "US", "line1": "line 1", "line2": "line 2", "postal_code": "90210", "state": "CA" },
  "balance": 0,
  "created": 1483565364,
  "currency": null,
  "default_source": null,
  "delinquent": false,
  "description": null,
  "discount": null,
  "email": null,
  "invoice_prefix": "C11F7E1",
  "invoice_settings": { "custom_fields": null, "default_payment_method": null, "footer": null, "rendering_options": null },
  "livemode": false,
  "metadata": { "order_id": "6735" },
  "name": null,
  "next_invoice_sequence": 1,
  "phone": null,
  "preferred_locales": [],
  "shipping": null,
  "tax_exempt": "none"
}
```

**Error envelope and type semantics** — https://docs.stripe.com/api/errors
```
Attributes: code (nullablestring), decline_code (nullablestring), message (nullablestring),
param (nullablestring), payment_intent (nullableobject), type (enum: api_error | card_error |
idempotency_error | invalid_request_error), advice_code, charge, doc_url, network_advice_code,
network_decline_code, payment_method, payment_method_type, request_log_url, setup_intent, source
```
```
200 OK                          Everything worked as expected.
400 Bad Request                 The request was unacceptable, often due to missing a required parameter.
401 Unauthorized                No valid API key provided.
402 Request Failed              The parameters were valid but the request failed.
403 Forbidden                   The API key doesn't have permissions to perform the request.
404 Not Found                   The requested resource doesn't exist.
409 Conflict                    The request conflicts with another request (perhaps due to using the same idempotent key).
424 External Dependency Failed  The request couldn't be completed due to a failure in a dependency external to Stripe.
429 Too Many Requests           Too many requests hit the API too quickly. We recommend an exponential backoff of your requests.
500, 502, 503, 504              Server Errors
```
- `api_error` — "cover any other type of problem (e.g., a temporary problem with Stripe's servers), and are extremely uncommon."
- `card_error` — "the most common type of error you should expect to handle. They result when the user enters a card that can't be charged for some reason."
- `idempotency_error` — "occur when an `Idempotency-Key` is re-used on a request that does not match the first request's API endpoint and parameters."
- `invalid_request_error` — "arise when your request has invalid parameters."

**Status-transition table (implementation contract for advance/verify)** — https://docs.stripe.com/invoicing/integration/workflow-transitions
```
Start status  Endpoint                          Emitted webhook                End status
draft         DELETE /v1/invoices/:id           invoice.deleted                (Deleted)
draft         POST /v1/invoices/:id/finalize    invoice.finalized              open
open          POST /v1/invoices/:id/pay         invoice.paid                   paid
open          POST /v1/invoices/:id/pay         invoice.payment_failed         open
open          POST /v1/invoices/:id/send        invoice.sent                   open
open          POST /v1/invoices/:id/void        invoice.voided                 void
open          POST /v1/invoices/:id/mark_uncollectible  invoice.marked_uncollectible  uncollectible
uncollectible POST /v1/invoices/:id/pay         invoice.paid                   paid
uncollectible POST /v1/invoices/:id/pay         invoice.payment_failed         uncollectible
uncollectible POST /v1/invoices/:id/void        invoice.voided                 void
```