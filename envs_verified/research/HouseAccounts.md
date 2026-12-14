1. **Direction**
   HouseAccounts — the finance clerk's settlement desk for The Wickham Theater box office, posting ticket payments and refunds against TicketWindow order references and issuing its own refund confirmation reference with USD amount and status, plus correction and void history. It fills the ecosystem gap between "the box office decided to refund" and "the money was actually returned", which no existing environment covers for a performing-arts box office.

2. **Overview**
   One signed-in finance clerk works a settlement ledger keyed entirely by opaque upstream references: a ticket **order reference** (owned by TicketWindow) and, optionally, a **performance reference** (owned by StageCalendar) carried on the refund request. The clerk posts the order's captured payment(s), then — when the box office dispositions a moved or cancelled performance — records a refund request against that order, posts it, and receives back a HouseAccounts-issued **refund confirmation reference** with a status and confirmed USD amount. A readback per order (`payments − refunds = net settled`, `captured − refunded = remaining refundable`) is what the box office and the campaign reconciliation eventually see. Corrections and voids exist only before money leaves; a confirmed refund is immutable and can only be offset by a compensating record.

   **Source basis and limitation.** There is no public vendor API for an in-house nonprofit box-office settlement desk, and arts-ticketing vendors (Tessitura, Spektrix, AudienceView) do not publish refund object contracts. The verifiable primary sources are payment-processor refund APIs, and this report grounds HouseAccounts' refund semantics in **Stripe's Refund object and Create/Cancel refund endpoints** (Stripe API reference — Refunds, `/v1/refunds`; Idempotent requests), corroborated on status vocabulary and amount limits by **Square's Refunds API** (`POST /v2/refunds`, Refund object) and on asynchronous settlement by **Adyen's refunds / REFUND notification**. All local identifiers, the confirmation-reference format, the payment record, the settlement ledger and the "operator posts the processor outcome" flow are **simulator adaptations**, not vendor endpoints; the refund confirmation reference is *not* a Stripe `re_…` id and must not be presented as one.

   **Scope.** Payments and refunds for single-ticket orders only; no seats, dates, exchanges or fee decisions (TicketWindow), no consent or subscription tiers (PatronBook), no schedule versions (StageCalendar), no public listing (Playbill), no campaign sends or reconciliation (CampaignDesk). Partial refunds and multiple refunds per order are in scope because the move/cancel workflow may refund in more than one posting (e.g. ticket price and a separately stated facility fee), and because processors support them.

3. **Entities**

   - **Order payment (captured settlement entry).** Local record of money received against a TicketWindow **order reference**. Fields: `payment_reference` (HouseAccounts-issued, e.g. `PMT-2026-000123`; local, Draft chooses format), `order_reference` (opaque upstream string, required, stored verbatim — never parsed for meaning), `amount_cents` (integer, USD minor units, > 0), `currency` (fixed `USD`), `tender` (closed catalog: `card`, `cash`, `check`, `comp`), `processor_reference` (optional free text; the acquirer/card reference if the clerk has it), `status` (`authorized` | `captured` | `voided`), `captured_at`, `idempotency_key`. One order may have several payments (split tender); a `comp` tender carries zero money and is recorded as `amount_cents = 0` only if Draft needs comps — otherwise exclude comps entirely, since HouseAccounts only settles money. Grounding: a Stripe charge/PaymentIntent is captured once and reports `amount_captured` and `amount_refunded` (Stripe API reference — Payment Intents object); Square's payment is `COMPLETED` before a refund can be requested (Square Payments/Refunds API).

   - **Refund request → refund confirmation.** One record that starts as the box office's request and becomes the finance clerk's confirmation. Fields: `refund_reference`/confirmation reference (HouseAccounts-issued at posting, e.g. `RFC-2026-000007`; independent of the order reference and of any processor id), `order_reference` (required), `payment_reference` (the payment being reversed; required when the order has more than one captured payment, defaulted when it has exactly one), `amount_cents` (integer USD minor units; if omitted on request, defaults to the full remaining refundable amount — Stripe's documented default), `reason` (closed catalog `duplicate` | `fraudulent` | `requested_by_customer` — Stripe's `reason` enum), `basis` (local, **adaptation**: `performance_moved` | `performance_cancelled` | `other`, recording the box-office disposition the request came from; not a Stripe field), `status`, `requested_at`, `confirmed_at` (nullable until posted), `failure_reason` (nullable; Stripe documents e.g. `expired_or_canceled_card`, `lost_or_stolen_card`, `declined`), `idempotency_key`, and an append-only event trail. Grounding: Stripe Refund object fields `id`, `amount`, `charge`, `payment_intent`, `currency`, `created`, `reason`, `status`, `failure_reason` (Stripe API reference — Refunds).

   - **Refund status.** Closed vocabulary, from Stripe's `status` enum: `pending`, `requires_action`, `succeeded`, `failed`, `canceled`. Square's narrower set (`PENDING`, `APPROVED`, `REJECTED`, `FAILED`) is corroboration that refunds are status-tracked asynchronously, not an alternative catalog to mix in. For the box office's purposes Draft may collapse `requires_action` out (a theater box office has no SCA re-challenge flow) — if so, say so explicitly rather than silently renaming a source value.

   - **Settlement event (audit).** Append-only: `event_reference`, `occurred_at`, `entity` (`payment` | `refund`), `entity_reference`, `event_type` (`recorded` | `corrected` | `voided` | `posted` | `result_recorded`), `from_status`, `to_status`, `amount_cents_before/after`, `actor_note`. This is the correction/void history the responsibility line requires; it is local, not a processor concept.

   - **Performance reference** (optional attribute). If carried on the refund request, stored verbatim on the refund record only, so the clerk can answer "refunds posted for this performance reference". HouseAccounts never derives it from an order reference.

4. **Tools**

   Primary-source operations: `POST /v1/refunds` (create a refund; `amount` optional, defaults to the remaining refundable amount; `charge`/`payment_intent` identifies the payment; `reason` from the closed enum; `metadata`), `POST /v1/refunds/:id/cancel` (cancels a refund only while it is in `requires_action`), and idempotent request replay via `Idempotency-Key` (Stripe API reference — Refunds; Idempotent requests). These map to workflow capabilities below; local names/signatures are Draft's.

   - **Reference data read.** Returns tender types, refund reason codes, refund statuses, currency/minor-unit, refund-window parameter and idempotency-key retention. Needed before any posting.
   - **Record an order payment.** Inputs: order reference, USD amount, tender, optional processor reference, idempotency key. Effect: creates a `captured` payment with a HouseAccounts payment reference and a `recorded` event. Refusals: missing order reference; amount ≤ 0; non-USD; replay of an idempotency key already used for a *different* payload (Stripe returns a 409 `idempotency_error` when a key is reused with different parameters — adaptation: refuse).
   - **Correct a payment.** Fix a mis-keyed order reference or a mis-keyed amount while the payment is still `authorized` (not yet captured/settled). Effect: new value plus a `corrected` event retaining the prior values. Refusal: a captured payment is not editable — the remedy is a refund (Stripe: a refund is a separate object; the original charge is not mutated).
   - **Void a payment.** Only for `authorized` (uncaptured) payments — Stripe cancels uncaptured PaymentIntents; Square cancels `APPROVED` payments. Refusal after capture, pointing to the refund path.
   - **Get payment / list payments.** Read one payment; list by order reference, date range and status. Discovery for the refund path.
   - **Get order settlement.** Per-order readback: captured payments, refunds with their statuses, gross captured USD, refunded USD, net settled USD, remaining refundable USD. This is the readback the box office and campaign reconciliation rely on.
   - **Record a refund request.** Inputs: order reference, optional payment reference, optional amount (defaults to remaining refundable), reason code, local basis, optional performance reference, requested time. Effect: creates a `pending` refund with a HouseAccounts request/confirmation reference reserved and a `recorded` event. Refusals: no captured payment for the order; amount > remaining refundable; non-USD; request time before the payment's capture time.
   - **Correct a refund.** Amend amount/order reference/payment reference/reason while the refund is `pending` and not yet posted. Effect: new values plus a `corrected` event with before/after amounts.
   - **Void a refund.** Cancel a `pending` request that was never posted, or a `requires_action` refund if that status is modelled (Stripe's cancel-refund endpoint covers only the latter). Effect: `canceled` status, event recorded, amount released back into the order's remaining refundable. Refusal: a `succeeded` refund cannot be voided.
   - **Post a refund.** Inputs: refund reference, idempotency key. Effect: submits the amount, stamps `confirmed_at`, sets the outcome status (`succeeded`, or `pending`/`failed` if the desk models asynchronous settlement), and returns the confirmation reference with the confirmed USD amount. Replay of the same idempotency key returns the identical confirmation rather than a second refund (Stripe idempotency).
   - **Record a refund result.** For a posted refund still `pending`, record the settled outcome (`succeeded` | `failed` | `canceled`) with the processor/failure reason (Adyen's refund is asynchronous and can arrive as `refundFailed`; Square's as `FAILED`/`REJECTED`). A `failed` refund releases its amount back to remaining refundable; retrying means a *new* refund with a *new* idempotency key.
   - **Get refund / list refunds / list settlement events.** Read one refund with its event trail; list refunds by order reference, status, date and performance reference; read the append-only audit for an order.

   Periphery deliberately omitted: no seat/date/exchange tools, no fee calculation, no patron or consent reads, no campaign attribution, no refund *approval* workflow (the box office owns the decision; HouseAccounts records and settles).

5. **State & Rules**

   - **Money.** All amounts USD, held as integer minor units (cents); no floats. Displayed as `$1,234.56`. Stripe and Square both express refund amounts in the currency's smallest unit (`amount` integer; `amount_money { amount, currency }`).
   - **Order-scoped refund ceiling.** Cumulative non-`failed`/non-`canceled` refunds against an order may never exceed the order's captured payments; a refund exceeding the remaining refundable amount is refused (Stripe refuses a refund on a fully refunded charge with `charge_already_refunded`; Square refuses a refund amount greater than the payment). *Exact Stripe error code for a partial over-amount is unverified here — implement the refusal, don't quote the code.*
   - **Partial and repeated refunds.** Multiple refunds per payment are allowed up to the captured amount (Stripe; Square). Omitted amount on a request means "refund the full remaining refundable amount" (Stripe's documented default).
   - **Status lifecycle.** `pending → succeeded | failed | canceled`; `succeeded` is terminal; `failed` and `canceled` are terminal for that record, and recovery is a new refund record with a new idempotency key. `requires_action → canceled` is the only Stripe-documented cancellation path; if `requires_action` is modelled, state that cancellation is limited to it.
   - **Correction vs. void vs. offset.** Pre-posting: correct amount/keys, or void. Post-`succeeded`: neither editing nor voiding is permitted (processors do not mutate a completed refund). A refund issued for the wrong amount or the wrong order after success is remedied by recording a **compensating record** — a new payment against the order for an over-refund, or a new refund for an under-refund — with the erroneous refund left readable and cross-referenced. **Simulator choice**, grounded in processor immutability; label it as such.
   - **Duplicate-post protection.** Every posting (payment, refund) carries a caller-supplied idempotency key; a replay returns the original record, a reused key with different parameters is refused. Stripe retains idempotency keys for at least 24 hours and returns 409 `idempotency_error` on a mismatched replay — so keys are reference-data-scoped, not eternal.
   - **Predecessor consistency.** HouseAccounts holds the recorded payment; a refund request for an order with no captured payment, or for an amount above the recorded captured amount, is refused. A caller's stated amount cannot override the desk's own recorded capture total. Conversely, HouseAccounts must not assert seats, dates, exchange eligibility or campaign attribution.
   - **Time.** Stored UTC, presented America/New_York. `requested_at` and `confirmed_at` must not precede the payment's `captured_at`, and must not be in the future relative to the desk's current time (opening instant 2026-07-20T14:00:00+00:00 = 10:00 EDT). Confirmation time is HouseAccounts' own observation time, not a value supplied by the box office.
   - **Refund window.** A refund-window parameter (card networks commonly bound refunds at ~180 days from the charge; Stripe documents a 180-day limit for some payment methods) is reference data the desk checks and reports, not a hard rule invented here — **exact per-method duration unverified**; mark it a configurable parameter with its source caveat.
   - **Cancelled vs. moved performance.** Both arrive as refund requests; HouseAccounts treats them identically (full amount per order as stated by the box office) and never computes an exchange fee or a partial refund on its own. The `basis` attribute records which disposition produced the request, for reporting only.
   - **No opening refunds.** No refund exists at the opening instant (no performance has moved or been cancelled). **Open item for Draft:** whether the desk opens with posted payments for the already-on-sale preview/opening-night orders, or empty of payments. If it opens with payments, those order references must be fixtures agreed with TicketWindow; if it opens empty, the workflow's first HouseAccounts step is the clerk posting those order payments before any refund can be recorded. Either is reachable; the empty-payment opening plus a `record_order_payment` path is the safer single-member choice because it needs no cross-member fixture coupling.

6. **Reference Data**

   - **Tender types** (`card`, `cash`, `check`, `comp`): needed by `record_order_payment`; local catalog, modeled on ordinary box-office tender categories rather than a processor enum.
   - **Refund reason codes**: `duplicate`, `fraudulent`, `requested_by_customer` — Stripe's closed `reason` enum; used on the refund request and returned on the confirmation.
   - **Refund basis** (adaptation): `performance_moved`, `performance_cancelled`, `other` — local reporting attribute tied to the box-office disposition; explicitly not a processor field.
   - **Refund statuses**: `pending`, `requires_action`, `succeeded`, `failed`, `canceled` (Stripe). Square's `PENDING`/`APPROVED`/`REJECTED`/`FAILED` is cited only as corroboration, never mixed in.
   - **Failure reasons** (examples, not exhaustive): `expired_or_canceled_card`, `lost_or_stolen_card`, `declined` (Stripe `failure_reason`).
   - **Payment statuses**: `authorized`, `captured`, `voided` (local collapse of Stripe PaymentIntent states `requires_capture` / `succeeded` / `canceled`; Square `APPROVED` / `COMPLETED` / `CANCELED`).
   - **Currency**: `USD`, minor unit = cents (exponent 2). Fixed for the season; no FX, no CAD.
   - **Prerequisites**: TicketWindow order references (and, when supplied, StageCalendar performance references) are mutable peer-owned records that arrive only on the request handoff; HouseAccounts stores them verbatim and never mints them. Nothing else is prerequisite — the desk can open with reference data only.

7. **Response Examples**

   Verified source shapes (Stripe API reference — Refunds; Square Refunds API). These illustrate the fields Draft must preserve conceptually; the local confirmation object, its reference format and any list/pagination envelope are **unverified for this product** and are left to Draft.

   Stripe, refund succeeded (fields abridged to the consequential ones; amounts in cents):
   ```json
   {
     "id": "re_3MlXyZ...",
     "object": "refund",
     "amount": 4500,
     "charge": "ch_3MlXyZ...",
     "payment_intent": "pi_3MlXyZ...",
     "currency": "usd",
     "created": 1784894400,
     "reason": "requested_by_customer",
     "status": "succeeded",
     "failure_reason": null,
     "receipt_number": null,
     "metadata": {}
   }
   ```

   Stripe, refund not yet settled (asynchronous methods):
   ```json
   {
     "id": "re_3MlXyZ...",
     "object": "refund",
     "amount": 4500,
     "currency": "usd",
     "status": "pending",
     "pending_reason": "bank_debit_authorization",
     "failure_reason": null
   }
   ```

   Square, refund object (statuses differ from Stripe's — do not blend):
   ```json
   {
     "refund": {
       "id": "b27436d1-7f8e-5610-45c6-417ef71434b4",
       "location_id": "18YC4JDH91E1H",
       "transaction_id": " transaction_id ",
       "tender_id": "tender_id",
       "created_at": "2026-07-20T15:04:22Z",
       "reason": "Performance moved",
       "amount_money": { "amount": 4500, "currency": "USD" },
       "status": "PENDING",
       "payment_id": "b27436d1-7f8e-5610-45c6-417ef71434b4"
     }
   }
   ```
   (Square's field names/values above are the documented Refund object shape; the sample values are illustrative.)

   Documented refusals/behaviours to encode rather than invent envelopes for: refund on a fully refunded charge (`charge_already_refunded`, HTTP 400); refund amount above the payment's refundable balance (refused); cancel-refund accepted only in `requires_action`; idempotent replay returning the original response, and 409 `idempotency_error` when a key is reused with different parameters.

   **Unresolved for Draft:** local JSON for payments, order settlement readback, settlement events, list pagination and error objects is not sourced anywhere and must be designed as simulator-local, keyed by the TicketWindow order reference and HouseAccounts' own payment/refund references.