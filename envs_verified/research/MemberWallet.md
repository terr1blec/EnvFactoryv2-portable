1. **Direction** — MemberWallet: the TravelClub finance administrator's wallet desk for the club's Buffalo→Toronto member trips, holding the member's saved-method tokens, the club's documented CAD→USD rate, and every payment authorization, capture, void and refund the booking desk and attraction box office request. It fills the money-record gap in the TravelClub chain: the offers (RailFinder/AirOffers/StayFinder), the accepted itinerary (TripDesk) and the reservations (BookingDesk) all exist, but nothing yet owns "what was authorized against which saved card, what was actually charged in USD, and what came back as a refund".

2. **Overview** — One signed-in operator: the club's finance administrator. Two connected workflows. (a) **Wallet upkeep**: resolve a member's wallet by the member reference TripDesk already uses, register/attach a tokenized saved method, mark it default, freeze or revoke a lost or expired card, and publish or correct the club's documented CAD→USD rate that the coordinator multiplies provider CAD offers by. (b) **Charge lifecycle**: the booking desk (for the accepted itinerary) and the attraction box office (for an admission order) ask for a USD amount against a saved-method reference and an external reference; MemberWallet creates a payment record, authorizes or declines it, captures it (or leaves a hold that can be voided), and refunds all or part of a captured charge when BookingDesk cancels a rail reservation or the club recovers an overcharge. Readback is by payment reference and by trip case, so TripDesk can show reservation references, USD amounts, payment status and the saved method used.

Source basis: the card-payment lifecycle is grounded in the **Stripe API Reference** (Payment Intents, Payment Methods, Refunds, Errors, Idempotent requests, and the FX Quotes API), which documents authorization→capture→refund semantics, integer minor-unit amounts, ISO-4217 currencies, idempotency keys, decline codes and refund-reason enums. This run had **no live documentation access**; the semantics below are stated from that public reference, and the API is versioned by date stamp (e.g. `2024-06-20`) — the exact pinned version is not verified here. Stripe is used as the behavioural source only; MemberWallet is not Stripe and no Stripe endpoint is claimed for the club-specific parts (documented rate versions, wallet keyed by TripDesk's member reference, per-trip summary). Where Stripe's model would produce a different shape from the peer contract (`status` plus `decline_reason`), that is flagged as an adaptation.

Exclusions, once: no PAN/CVC storage or raw card data at all (token-only, PCI scope stays with the payment page/PSP); no 3-D Secure / SCA challenge flow, no issuer arbitration, no settlement, payout, bank reconciliation or ledger posting (LedgerBooks-style double entry is out of scope); no member identity ownership (TripDesk owns the member, budget, document clearance and arrival deadline — MemberWallet neither knows nor enforces the budget); no offer, reservation or admission-order ownership; no live FX quoting (the rate is the club's documented policy value, not a market quote).

3. **Entities**

- **Wallet** — MemberWallet's record for one club member's money side, keyed by the opaque `member_reference` that TripDesk supplies on the handoff. Purpose: group saved methods and payments. Fields: member_reference (join key, not owned here), holder display name (for statement/billing only, not an identity of record), charge currency `usd` (fixed for this club), default_payment_method_reference (nullable), saved method list, created_at. Stripe mapping: Customer (`cus_…`) — a local analogy, not a claimed equivalence for identity. Opening prerequisite: the member's wallet exists with the one saved-method reference the trip case already carries.
- **PaymentMethod** — a saved-method token. Fields: `payment_method_reference` (opaque token; Stripe form `pm_…`), wallet/member_reference, type (`card` — the only type the club saves), card brand (`visa|mastercard|amex|discover`), last4, exp_month (1–12), exp_year, funding (`credit|debit|prepaid`), issuer country (ISO 3166-1 alpha-2), billing name and postal code, status (`active|frozen|lost|stolen|expired|revoked`), is_default, attached_at, revoked_at, replaced_by_reference (nullable), revoked_reason. **No PAN, no CVC, no full expiry beyond month/year** — Stripe's PaymentMethod object is likewise tokenized and returns only brand/last4/exp/funding/country/checks. `expired` is derived: a method whose (exp_year, exp_month) is before the authorization instant (Stripe declines such a card with `expired_card`).
- **ConversionRate** — the club's documented CAD→USD rate as a versioned policy record, not a live quote. Fields: rate_reference, from_currency `cad`, to_currency `usd`, rate (decimal, opening value **0.73**), effective_from (**2026-07-20**, the shared fact's date), published_at (≤ shared initial_time 2026-07-20T14:00:00Z), published_by, status (`published|superseded|withdrawn`), supersedes/superseded_by, note. Only CAD→USD is documented; the inverse must not be invented. Stripe's FX Quotes API (from_currency/to_currency) is the behavioural analog, but it issues one-off quotes — the club rate is a standing policy version, which is a **simulator adaptation**.
- **Payment** — one authorization/charge MemberWallet owns. Fields: `payment_reference` (Stripe `pi_…` analog), requesting_party (`booking_desk|admission_desk` — the peers are requesters, not callers), external_reference (the booking authorization reference or the admission order reference), trip_case_reference (for TripDesk's readback), member_reference, payment_method_reference (the saved token actually used), amount (integer, **USD minor units**, i.e. cents), currency (`usd`), source_amount and source_currency (nullable; the provider CAD minor-unit total when the requester states it), conversion_rate_reference and conversion_rate (nullable together with source fields), capture_method (`automatic|manual`), status, amount_captured (integer cents), amount_refunded (integer cents), last_payment_error {code, decline_code, message} (nullable), description, requester_reference_list (the reservation references the requester sent, kept as reconciliation metadata — not a MemberWallet record), idempotency_key, created_at, authorized_at, captured_at, canceled_at, cancellation_reason.
- **Refund** — a refund against a captured Payment. Fields: `refund_reference` (Stripe `re_…` analog), payment_reference, amount (integer USD cents), currency `usd`, reason (`duplicate|fraudulent|requested_by_customer` — Stripe's closed enum), reason_detail (free text, where the club's actual basis goes: cancelled rail under the fare rule, schedule-change refund, overcharge correction), requester_request_reference (the booking desk's own request reference, reconciliation only), status (`pending|succeeded|failed|canceled`), failure_reason (nullable), created_at, settled_at (nullable). Refunds never exceed the captured amount and are append-only; a wrong refund is corrected by canceling a still-pending refund, never by editing a succeeded one.

Relationship summary: Wallet 1—N PaymentMethod; Wallet 1—N Payment; Payment N—1 PaymentMethod (by token); Payment 1—N Refund; Payment N—1 ConversionRate (only when a CAD basis was supplied). Each Payment references exactly one requester record (booking authorization or admission order) and may cover several reservation references.

4. **Tools** — capabilities and grounded behaviour; local names, signatures, defaults and envelopes are Draft's.

Discovery and wallet upkeep:
- **Resolve a wallet** by member_reference, returning saved methods (with status, brand/last4/expiry, default flag) and a short payment summary. Source analog: retrieve a Customer with its attached PaymentMethods (Stripe: `GET /v1/customers/:id`, `GET /v1/payment_methods?customer=`).
- **Register a saved method**: attach an already-tokenized method (token produced outside MemberWallet) to the member's wallet, validating brand, exp_month/exp_year, last4 and funding; optionally mark default. Refusals: token already attached to another wallet, unusable expiry, missing last4/brand. Source: `POST /v1/payment_methods/:id/attach`.
- **Set the default saved method** for the wallet — the reference the coordinator sees and the trip leader is expected to use. Source: update the customer's `invoice_settings.default_payment_method`.
- **Freeze / revoke a saved method** with a reason (`lost|stolen|frozen|expired|replaced`) and an optional replacement token: blocks all new authorizations on that token, leaves existing payments and refunds readable and refundable to the original method. Source: `POST /v1/payment_methods/:id/detach` plus local status.
- **Read the documented rate** (current published version, with effective_from and status) so the coordinator can convert CAD offers to USD. Source analog: Stripe FX Quotes — adaptation noted above.
- **Publish a new rate version** (supersedes the prior, which stays readable) and **withdraw a rate version** published in error when no payment depends on it, restoring the prior published version. Local policy operations; refusal when payments already cite the version being withdrawn.
- **Reference data read** for the closed vocabularies below.

Charge lifecycle:
- **Authorize a payment** — the core write. Inputs: member_reference, payment_method_reference, amount (USD cents), currency, requesting_party, external_reference, optional trip_case_reference, optional source CAD amount/currency, capture_method (`automatic` default for the club's immediate purchases, `manual` for a hold), description, idempotency_key. Effects: creates the Payment, validates the token belongs to the wallet and is `active`, not expired at the authorization instant, and the currency is `usd`; on success returns the payment_reference, the amount authorized and status `succeeded` (automatic capture) or `requires_capture` (hold). On failure the record persists with status `requires_payment_method` and `last_payment_error` carrying the code/decline_code. Refusals/errors: unknown member or token, token owned by another wallet, revoked/frozen/lost/stolen token, expired card, amount ≤ 0 or non-integer, unsupported currency, reused idempotency key with different parameters. Source: `POST /v1/payment_intents` with confirm, `capture_method`, `payment_method`, `metadata`, `Idempotency-Key`.
- **Capture an authorization** — full or partial capture up to the authorized amount; only from `requires_capture`; sets amount_captured and status `succeeded`; the uncaptured remainder is released. Refuses on already-captured/canceled payments (`payment_intent_unexpected_state`-style conflict). Source: `POST /v1/payment_intents/:id/capture` with `amount_to_capture`.
- **Cancel (void) an uncaptured authorization** with a reason — the correction path when the amount, method or external reference is wrong before capture, or when the coordinator declines a schedule change. Refuses after capture and directs the operator to a refund. Source: `POST /v1/payment_intents/:id/cancel`.
- **Correct a payment's reconciliation fields** — description, external_reference and requester reference list, and the amount while the payment is still unconfirmed/un-captured. Never rewrites a captured amount or a settled refund; those need cancel-then-reauthorize or a refund. Source: `POST /v1/payment_intents/:id` (metadata/description are mutable; amount only before confirmation).
- **Create a refund** — full or partial against a captured payment, with reason from the closed enum plus free-text reason_detail and the requester's request reference. Refuses amount > (amount_captured − amount_refunded), refunds against uncaptured or canceled payments (`charge_already_refunded` / `amount_too_large`-style errors), and non-USD currency. Source: `POST /v1/refunds` with `payment_intent`, `amount`, `reason`, `metadata`.
- **Cancel a pending refund** (optional recovery) — only while status is `pending`; a succeeded refund cannot be reversed. Source: `POST /v1/refunds/:id/cancel`.
- **Read one payment** by payment_reference — amount, amount_captured, amount_refunded, method token + brand/last4, conversion basis, status, last_payment_error, nested refunds, timestamps. Source: `GET /v1/payment_intents/:id`.
- **List payments** filtered by member_reference, external_reference, trip_case_reference, requesting_party, status, created_from/created_to, limit/offset — this is how the trip leader and coordinator recover the reference for a case without storing it. Source: `GET /v1/payment_intents?customer=&limit=` plus local filters.
- **List refunds** for a payment or by requester request reference, with status — closes the reconciliation loop for `record_refund_result`. Source: `GET /v1/refunds?payment_intent=`.
- **Trip payment summary** for a trip_case_reference: total authorized, captured, refunded, net USD, per-payment statuses and the saved method used — the coordinator-facing readback that TripDesk mirrors (local adaptation; no Stripe endpoint).

Peer-field mapping (stated once): BookingDesk sends `authorization_reference`/reservation references as external_reference + requester_reference_list, `method_reference` as payment_method_reference, `amount_usd` as amount; MemberWallet answers with `payment_reference`, `status`, `amount_authorized_usd` and `decline_reason`; refund answers carry `refund_reference` and `status` for `record_refund_result`. TripDesk reads `payment_reference`/`payment_status`/saved method through the summary and payment reads; AdmissionDesk's order reference is the external_reference of its own payment. MemberWallet cannot police which method TripDesk authorized — it validates only wallet ownership and method status, and records who asked.

5. **State & Rules**

- **Status model** (Stripe PaymentIntent vocabulary): `requires_payment_method → requires_confirmation → requires_capture (manual) | processing | succeeded`; terminal `canceled`. **Stripe has no `declined` status** — a declined confirmation leaves the intent at `requires_payment_method` with `last_payment_error.{code, decline_code, message}`. The peer contract's `decline_reason` is therefore an **adaptation**: MemberWallet must expose the decline code (e.g. `expired_card`, `card_declined`, `lost_card`) and Draft must reconcile its own status vocabulary with BookingDesk's `record_wallet_result.status` values rather than inventing a fourth state silently.
- **Currency and amounts**: charges are USD only, integers in minor units (cents) — Stripe's documented convention. Provider prices are CAD; the club's documented rate converts them for comparison and, when the requester supplies the CAD basis, for the charge record. Arithmetic: `usd_cents = round_half_up(cad_cents × 0.73)` and the payment stores the rate_reference used. A requester-stated CAD basis that does not reconcile with the published rate version is refused or flagged — **simulator policy**, since Stripe performs no such check; Draft chooses refuse vs. flag but must record the rate version either way.
- **Rate versioning and time scope**: 1 CAD = 0.73 USD as of 2026-07-20 is the opening published version (effective_from 2026-07-20, published no later than 2026-07-20T14:00:00Z). Later versions supersede it for new authorizations; existing payments keep the version they recorded. Withdrawing a rate version is allowed only when no payment cites it. The inverse rate is not documented and must not be derived into a second published row.
- **Authorization evidence and refusals**: an authorization is permitted only for an `active`, unexpired token in the named member's wallet, in `usd`, with a positive integer amount and a non-empty external_reference. Decline mapping is a **simulator choice** built on Stripe's decline-code catalogue: expired card → `expired_card`; finance-frozen method → `do_not_honor`; lost/stolen → `lost_card`/`stolen_card`; revoked token → `card_declined`. Declined attempts persist as readable records so finance and the trip leader can see why a purchase failed and retry on another saved method (which requires a new authorization from TripDesk, per the shared contract).
- **Capture and hold expiry**: a manual authorization may be captured at most once, fully or partially; the remainder is released. An uncaptured authorization is automatically canceled after **7 days** (Stripe's documented auto-cancel of uncaptured PaymentIntents) with cancellation_reason `automatic` — a real temporal hazard for a trip booked in July/August for 18–20 September 2026: an old hold cannot be captured at travel time and must be re-authorized. Captures after expiry are refused.
- **Refund rules**: only against captured amounts; cumulative refunds ≤ amount_captured; multiple partial refunds allowed; `reason` limited to `duplicate|fraudulent|requested_by_customer`, with the club basis (fare rule, schedule change, overcharge) in reason_detail. Refund statuses `pending|succeeded|failed|canceled`; a failed refund leaves the amount available to retry; a succeeded refund is final and cannot be canceled or edited. Refunds go back to the token that paid; a revoked or closed card still receives the refund record with its failure reason.
- **Idempotency**: every create-style call (authorize, capture, refund) accepts an idempotency key; replaying the same key with the same parameters returns the original record and never double-charges or double-refunds; replaying it with different parameters is an error (`idempotency_error`). Stripe retains keys for 24 hours — an **unknown beyond that window**, so Draft should treat key retention as a stated local policy rather than an eternal guarantee.
- **Correction and recovery paths**: wrong amount or reference before capture → cancel and re-authorize, or correct while unconfirmed; wrong reference after capture → correct description/external_reference only, money unchanged; overcharge after capture → refund the difference; canceled trip → full refund within the fare rule's refundable amount computed by BookingDesk, not by MemberWallet; duplicate authorization → idempotent replay, or void the duplicate if it was a genuinely separate attempt. MemberWallet never edits a settled money fact.
- **Ownership boundaries**: MemberWallet does not enforce the member's USD budget, arrival deadline or document clearance (TripDesk), does not compute fare/rate cancellation entitlements (BookingDesk applies the provider rule and states the refund amount), and does not own reservation, offer or admission-order records — only references to them.
- **Time**: all timestamps are absolute instants; the club office operates in America/New_York but records UTC instants. Opening state is 2026-07-20T14:00:00Z; no clock skew, and no future-dated authorization or refund is processed early.

6. **Reference Data** — prerequisite lookups, representative values only.

| Table | Representative entries | Needed by |
|---|---|---|
| Currencies | `usd` (charge currency, ISO 4217), `cad` (provider source currency) | authorize, conversion |
| Payment statuses | `requires_payment_method`, `requires_capture`, `processing`, `succeeded`, `canceled` | authorize/capture/cancel/readback |
| Capture methods | `automatic`, `manual` | authorize (immediate purchase vs. hold) |
| Saved-method statuses | `active`, `frozen`, `lost`, `stolen`, `expired`, `revoked` | register/freeze/authorize gates |
| Card brands | `visa`, `mastercard`, `amex`, `discover` | register/readback display |
| Decline codes | `expired_card`, `card_declined`, `insufficient_funds`, `lost_card`, `stolen_card`, `do_not_honor`, `incorrect_cvc`, `processing_error` | decline branch and `decline_reason` |
| Refund reasons | `duplicate`, `fraudulent`, `requested_by_customer` (detail in free text) | create refund |
| Refund statuses | `pending`, `succeeded`, `failed`, `canceled` | refund readback |
| Requesting parties | `booking_desk`, `admission_desk` | payment attribution |
| Conversion rate | CAD→USD `0.73`, effective_from `2026-07-20`, status `published` | coordinator comparison, charge conversion |

Prerequisite opening data (not a fixture catalogue): one wallet for the member reference the trip case carries, with **one active default card token** (representative shape: `pm_…`, brand `visa`, funding `credit`, exp 08/2028, country `US`) whose exact reference must equal the `payment_method_reference` TripDesk holds at opening — a cross-member consistency requirement, values left to Draft. A second, expiring-during-travel card is an optional local addition that exercises the decline path; it must not contradict any shared fact. The rate row is fixed by the shared fact (0.73 as of 20 July 2026). Mutable peer-owned references (member reference, booking authorization reference, admission order reference, trip case reference) arrive on the handoff, not as seeded eligibility data.

7. **Response Examples** — reconstructed from the public Stripe API Reference (Payment Intents, Refunds, Payment Methods, Errors); no live verification this run, and Stripe versions fields by API date stamp, so exact presence can differ. Amounts are integer minor units, timestamps Unix seconds, currency lowercase ISO 4217. Local record/list/pagination/error envelopes are Draft's.

Authorization held for capture (`capture_method: manual`), with club metadata carrying the peer references:
```json
{
  "id": "pi_3PqXaK2eZvKYlo2C1",
  "object": "payment_intent",
  "amount": 129900,
  "amount_capturable": 129900,
  "amount_received": 0,
  "capture_method": "manual",
  "currency": "usd",
  "customer": "cus_Q1a2b3c4",
  "payment_method": "pm_1PqXaK2eZvKYlo2C9",
  "status": "requires_capture",
  "description": "TravelClub booking, trip case TC-2026-09-014",
  "metadata": {
    "trip_case_reference": "TC-2026-09-014",
    "booking_authorization_reference": "BA-2026-09-014-1",
    "requester_request_reference": "PR-0007"
  },
  "latest_charge": "ch_3PqXaK2eZvKYlo2C1",
  "cancellation_reason": null,
  "created": 1784642400
}
```
Declined attempt — note there is **no `declined` status**; the intent stays `requires_payment_method` and carries `last_payment_error`:
```json
{
  "id": "pi_3PqXb12eZvKYlo2C2",
  "object": "payment_intent",
  "amount": 129900,
  "amount_capturable": 0,
  "amount_received": 0,
  "capture_method": "automatic",
  "currency": "usd",
  "payment_method": "pm_1PqXaK2eZvKYlo2C9",
  "status": "requires_payment_method",
  "last_payment_error": {
    "type": "card_error",
    "code": "expired_card",
    "decline_code": "expired_card",
    "message": "Your card has expired.",
    "payment_method": { "id": "pm_1PqXaK2eZvKYlo2C9", "card": { "brand": "visa", "last4": "4242", "exp_month": 8, "exp_year": 2026 } }
  },
  "created": 1784643000
}
```
Partial refund with the enum reason and club detail in metadata:
```json
{
  "id": "re_3PqXaK2eZvKYlo2C7",
  "object": "refund",
  "amount": 45000,
  "currency": "usd",
  "payment_intent": "pi_3PqXaK2eZvKYlo2C1",
  "charge": "ch_3PqXaK2eZvKYlo2C1",
  "reason": "requested_by_customer",
  "status": "succeeded",
  "metadata": { "reason_detail": "RailFinder schedule change; fare rule RF-ECON refundable 65%", "requester_request_reference": "RF-0003" },
  "created": 1784900000
}
```
Saved method (tokenized; no PAN or CVC returned):
```json
{
  "id": "pm_1PqXaK2eZvKYlo2C9",
  "object": "payment_method",
  "type": "card",
  "customer": "cus_Q1a2b3c4",
  "card": { "brand": "visa", "last4": "4242", "exp_month": 8, "exp_year": 2028, "funding": "credit", "country": "US" },
  "billing_details": { "name": "Club member", "address": { "postal_code": "14202", "country": "US" } },
  "created": 1784550000
}
```
Error object (request-level failure, e.g. refund above the remaining captured amount):
```json
{
  "error": {
    "type": "invalid_request_error",
    "code": "amount_too_large",
    "message": "Refund amount exceeds the refundable amount on this payment.",
    "param": "amount"
  }
}
```
Card errors instead use `"type": "card_error"` with `code`/`decline_code`; state conflicts use `"code": "payment_intent_unexpected_state"`; idempotency misuse uses `"type": "idempotency_error"`.

Unresolved / left to Draft: the exact pinned Stripe API version and any field-presence differences; the peer-status mapping for declines; whether a mismatched CAD basis is refused or merely flagged; idempotency retention policy; whether a pending-refund cancel is exposed as its own tool; and the concrete opening token values that must match TripDesk's stored saved-method reference.