## 1. Direction
AdmissionDesk — the attraction box office for the TravelClub's Toronto weekend (18–20 September 2026). It fills the gap that the club's trip case records a coordinator's *request* for an attraction visit (`TripDesk.request_admission_order` takes `order_reference`, `order_status`, `party_size`, `amount_usd`, `payment_reference`, `payment_status`, `refund`) while nobody yet owns the timed-entry inventory, the admission order, the confirmation/credential, or the box office's own payment request to MemberWallet.

## 2. Overview
The operator is the box-office clerk of one Toronto attraction that sells **timed-entry admission** in CAD. Two connected workflows run here: (a) **inventory → held order → paid confirmation**, where the clerk checks a visit window's remaining places, holds places for a party keyed by the trip-case reference carried from TripDesk, asks MemberWallet to authorize the saved method in USD, records the wallet's answer, and confirms the order with a confirmation number and admission credential; and (b) **change, correction and cancellation**, where a party-size or visit-window change re-prices and re-requests the difference, a window move reissues a replacement order the coordinator can see in TripDesk, and a cancellation releases places and raises the refund request.

Source basis: no public API specification exists for a single attraction's box office, so this environment is a **business-model adaptation**, not a vendor endpoint set. The verifiable public anchors used are (i) **Eventbrite API v3** (`/v3/events/{id}/ticket_classes/`, `/v3/orders/`), whose documented ticket-class and order money shapes are the closest public spec for timed ticket pricing, capacity counts and an order with gross/fee/tax money objects (Eventbrite developer docs, from memory — no web access this run); (ii) **Stripe API v1** authorization/capture/refund semantics (`capture_method`, `requires_capture`/`succeeded`, partial refunds) as the pattern MemberWallet exposes; (iii) ISO 4217 currency codes, ISO 8601 timestamps and the IANA `America/Toronto` zone. **Tessitura Web API / TNEW** is the venue-box-office analogue (performances, price types, seat/admission allocations, orders, payments) but I cannot verify its exact resource and field names offline, so nothing below depends on them.

Scope: one attraction, its visit windows and price catalog, admission orders, confirmations, and its own payment/refund requests. Excluded: the member wallet itself (MemberWallet), the trip case (TripDesk), travel reservations (BookingDesk), and any rail/flight/lodging offer.

## 3. Entities

**Attraction** — the single venue the box office sells for: `attraction_id`, name, address (Toronto, Ontario), timezone `America/Toronto`, selling currency `CAD`, admission mode `timed_entry`. Scenario choice: the venue name and address are Draft's to fix; the currency/timezone facts follow the setting.

**VisitSlot (timed-entry window)** — one sellable arrival window: `slot_id`, `attraction_id`, `service_date` (local date), `arrival_start_local` / `arrival_end_local` (e.g. 11:00–11:30), `capacity` (places, integer), `places_held`, `places_confirmed`, `status` (`open` | `closed`), `closed_reason`. Relationship: one slot → many admission orders; places available = `capacity − places_held − places_confirmed`. Capacity-per-window is standard museum/attraction timed-entry practice; the numeric capacity is a simulator value.

**AdmissionPrice (price type)** — the published CAD price catalog: `price_code`, `label`, `age_min`/`age_max`, `unit_price_cad` (integer **minor units**, i.e. cents, per Eventbrite's `cost.value` convention), `price_version`, `effective_from`, `status`. Relationship: order lines reference a `price_code`; a republished catalog is a new `price_version`, and an order keeps the version it priced from.

**AdmissionOrder** — the box office's record for one party's visit, keyed to the coordinator's case: `order_reference`, `trip_case_reference` (the TripDesk `case_id`, opaque here), `member_reference`, `holder_name`, `attraction_id`, `slot_id`, `service_date`, `arrival_start_local`/`arrival_end_local`, `lines[]` (`price_code`, `quantity`, `unit_price_cad`, `line_total_cad`, `price_version`), `party_size` (sum of line quantities), `currency` (`CAD`), `total_cad` (minor units), `amount_usd`, `conversion_rate` (0.73) and `conversion_basis` ("documented CAD→USD rate as of 2026-07-20", peer-published by MemberWallet), `status`, `hold_expires_at`, `confirmation_number`, `credential` (`barcode`/`qr_payload`, issued at confirmation), `payment_request_references[]`, `payment_reference`, `payment_status`, `refund`, `supersedes_order_reference` / `replacement_order_reference`, `corrections[]` (reasoned revisions), `created_at`, `updated_at`. Only `trip_case_reference`, `member_reference`, `party_size`, `service_date`, `amount_usd` and the payment/refund statuses are consumed by TripDesk; everything else is local.

**PaymentRequest** — AdmissionDesk's own record of each ask to MemberWallet and of the answer: `request_reference`, `order_reference`, `kind` (`charge` | `additional_charge` | `refund`), `member_reference`, `payment_method_reference`, `amount_usd`, `currency` (`USD`), `source_amount_cad`, `source_currency` (`CAD`), `requesting_party` (`AdmissionDesk`), `external_reference` (= `order_reference`), `trip_case_reference`, `capture_method` (`manual`), `requested_at`, `status`, `payment_reference`, `amount_authorized_usd`, `decline_reason`, `refund_reference`. The money itself lives in MemberWallet (`authorize_payment`, `capture_payment`, `create_refund`); this record holds only the ask and the answer.

**OrderEvent** — append-only audit of each order: `event_reference`, `order_reference`, `type` (created/held, payment_requested, payment_authorized, payment_declined, confirmed, amended, reissued, corrected, cancelled, expired, refund_recorded), `at`, `actor`, `detail`, `from_status`, `to_status`.

## 4. Tools
Source endpoints are unavailable; these are workflow capabilities. Local names, signatures, defaults and envelopes are Draft's. All writes key off `order_reference` or `slot_id`; TripDesk's case reference is the cross-member join key.

Inventory and discovery
- **Reference-data read** — return closed vocabularies (order statuses, payment statuses, cancellation policy codes), the CAD price catalog and version, the documented CAD→USD rate with its effective date, the venue timezone, and the slot inventory.
- **Publish visit slots** — create timed-entry windows for a service date with capacity and arrival intervals; refuse overlapping windows for the same date or non-positive capacity. Effect: sellable inventory exists.
- **Close / reopen a visit slot** — set `closed` with a reason (private event, closure) so new holds and confirmations against it are refused while existing confirmed orders stay readable.
- **List / get visit slot** — resolve a slot by date or id and read `capacity`, `places_held`, `places_confirmed`, remaining places and status, so the clerk can check a party fits before holding.
- **List admission orders** — filter by `trip_case_reference`, status, service date or slot, to find a party's order or a lapsed hold.

Core lifecycle
- **Create admission order (hold)** — inputs: `trip_case_reference`, `member_reference`, `holder_name`, `slot_id`, admission `lines` (price code + quantity), `payment_method_reference`. Preconditions: slot `open`, service date not past relative to `current_time`, remaining places ≥ party size, no other active order for the same trip case and slot. Effect: order in `held`, lines priced from the current price catalog, `total_cad` and `amount_usd` computed, `hold_expires_at` set, places held on the slot. Refusals: closed slot, insufficient capacity (return remaining places), unknown/retired price code, past window, duplicate active order.
- **Request admission payment** — inputs: `order_reference`, `payment_method_reference` (must be the method the coordinator selected; a different method requires a fresh selection from TripDesk), `amount_usd`. Effect: `payment_requested`; issues MemberWallet an authorization ask with `requesting_party=AdmissionDesk`, `external_reference=order_reference`, `trip_case_reference`, `amount` in USD, `source_amount`/`source_currency` CAD, `capture_method=manual`; returns a `request_reference`. Refuses if the hold has lapsed, the order is already confirmed or cancelled, or an authorization is already outstanding.
- **Record payment result** — inputs: `request_reference`, `status` (`authorized` | `declined` | `captured` | `failed`), `payment_reference`, `amount_authorized_usd`, `decline_reason`. Effect: on success the order carries the payment reference and `payment_status`, eligible for confirmation; on decline the order becomes `payment_failed`, the hold and its places stay until `hold_expires_at`, and a retry on the **same** method is allowed.
- **Confirm admission order** — precondition: order `held`/`payment_requested` with an authorized (or captured) payment and a hold that has not lapsed. Effect: `confirmed`, `confirmation_number` and admission `credential` issued, held places become confirmed places. Refusals: no authorized payment, lapsed hold, slot closed since the hold, already confirmed.
- **Change admission order (in place)** — change the admission mix/party size (and holder name) on a not-yet-cancelled order while the slot still has places for any increase. Effect: re-price from the order's price version, append a reasoned revision; an increase raises an `additional_charge` payment request that must be authorized before the change is `confirmed`, a decrease raises a refund request for the difference.
- **Reissue admission order (window/date move)** — move a party to a different `slot_id`/service date when the target has places. Effect: original marked `replaced` with `replacement_order_reference` set, places released on the original slot, new order issued (new `order_reference`, priced at the current catalog) with a new payment request for any positive difference and a refund for any negative difference; TripDesk's readback then shows the replacement reference.
- **Correct admission order** — repair non-price transcription errors: mis-keyed `trip_case_reference`/`member_reference`, misspelt holder name, a wrong party composition that keeps the same total, a mis-recorded wallet answer reference. Effect: append-only revision with reason; never silently rewrites a confirmed total or moves the visit window (that is a reissue).
- **Cancel admission order** — reason required. Effect: `cancelled`, places released, refund request raised for the captured/authorized amount under the cancellation policy; a known-wrong order is cancelled, never confirmed.
- **Record refund result** — inputs: `request_reference` (or refund reference), `status` (`succeeded` | `pending` | `failed`), `refund_reference`, failure reason. Effect: closes the money side of a cancellation or downward change; TripDesk's `refund` field reads from here.
- **Expire admission hold** — release a lapsed hold's places and mark the order `expired` so capacity is sellable again; refuses to expire a confirmed or already-cancelled order.
- **Get admission order** — full readback: lines, totals in CAD and USD with the conversion basis, status, hold expiry, confirmation number, credential, payment/refund references, revision and replacement chain, events.
- **Admission status readback for TripDesk** — by `trip_case_reference` (and optional order reference): returns exactly the values `TripDesk.request_admission_order` records — `order_reference`, `order_status`, `replacement_order_reference`, `venue`, `visit_date`, `party_size`, `amount_usd`, `payment_reference`, `payment_status`, `refund`.

Omitted deliberately: a full price-catalog authoring suite, seat-level map, gate/scan endpoints, reseller and admin endpoints.

## 5. State & Rules

**Lifecycle (simulator proposal).** `held → payment_requested → confirmed → (replaced | cancelled)`; `held → expired`; `payment_requested → payment_failed → (payment_requested retry | expired | cancelled)`. Only `confirmed` orders carry a confirmation number and credential. Every transition appends an `OrderEvent`.

**Capacity.** `places_held + places_confirmed ≤ capacity` at hold time, at confirmation, and at any in-place party increase. Release happens on expiry, cancellation, and reissue of the original. `closed` slots accept no new holds, confirmations or moves but keep existing confirmed orders readable. Timed-entry capacity and per-window arrival intervals are the attraction's own inventory rule; the numeric capacity is a simulator value.

**Temporal.** `current_time` starts at 2026-07-20T14:00:00+00:00 (= 10:00 America/Toronto). Windows on 18–20 September 2026 are future and legitimately sellable; no order may be created for a window whose arrival start has passed. Hold TTL is **30 minutes** from `created_at` (simulator choice; no source fixes it) — a lapsed hold cannot be paid or confirmed and must be re-held.

**Currency and conversion.** List prices are CAD in minor units; the wallet charge is USD. `amount_usd = round(total_cad_minor / 100 × 0.73, 2)` using the documented rate "1 CAD = 0.73 USD as of 20 July 2026" published by MemberWallet. Rounding is half-up to the cent (simulator choice). The rate is a **peer-owned value**: AdmissionDesk records the rate and date it used on the order and must not publish or change it. If the rate has been superseded by a later MemberWallet version, a new order prices with the current published rate and keeps its own basis recorded.

**Payment authority.** The only instrument is the saved method the coordinator selected and TripDesk carried into the case; AdmissionDesk may retry the same method but cannot substitute another without a fresh coordinator selection. Confirmation requires an authorized-or-captured payment; a declined authorization leaves the order unconfirmed with the decline reason and payment reference readable. Capture is MemberWallet's action; AdmissionDesk records the status it reads back. Caller assertions cannot override a recorded decline or a recorded confirmation.

**Correction and replacement.** Mis-keyed case/member references, holder names and payment references are corrected by append-only revision. A wrong party size that changes money goes through change (with the delta charged or refunded), and a wrong visit window goes through reissue (new order reference, original `replaced`, capacity released) — the TripDesk `replacement_order_reference` field exists exactly for that path. An order that can no longer be honoured (slot closed, payment declined past the hold, coordinator declines the change) is cancelled or expired, never forced to `confirmed`.

**Cancellation policy (simulator choice, labelled).** Cancellation at least 24 hours before the arrival-window start releases places and refunds the full authorized/captured amount; inside 24 hours the order is cancelled but no refund is due. Real attraction policies vary; this is a local policy code, not a vendor rule.

**Unknowns left to Draft.** Exact status vocabularies, hold TTL value, capacity numbers, refund window, order/confirmation number formats and the credential payload are local design choices; no public specification for a single attraction's box office was found, so no wire envelope is asserted.

## 6. Reference Data
Needed because orders price from a published catalog and must fit a real window; peer-owned values are marked.

| Price code | Label | Ages | Unit price (CAD minor units) |
|---|---|---|---|
| ADULT | Adult | 18–64 | 3800 |
| SENIOR | Senior | 65+ | 3000 |
| YOUTH | Youth | 13–17 | 2800 |
| CHILD | Child | 3–12 | 1900 |
| INFANT | Infant | 0–2 | 0 |

`price_version` e.g. `2026-07-01`, effective 2026-07-01; values are scenario choices consistent with Toronto attraction pricing.

| slot_id | service_date | arrival window (America/Toronto) | capacity | status |
|---|---|---|---|---|
| S-20260919-1100 | 2026-09-19 | 11:00–11:30 | 40 | open |
| S-20260919-1130 | 2026-09-19 | 11:30–12:00 | 40 | open |
| S-20260919-1400 | 2026-09-19 | 14:00–14:30 | 40 | open |
| S-20260920-1030 | 2026-09-20 | 10:30–11:00 | 40 | open |

Opening inventory is published price catalog + open windows only; **no admission orders exist at `initial_time`** (TripDesk's case likewise holds no admission order). Peer-owned reference values read but not authored here: documented rate 1 CAD = 0.73 USD (MemberWallet, effective 2026-07-20), the member's saved `payment_method_reference` and `member_reference` (MemberWallet via TripDesk), and the trip-case reference, party size and visit date requested by the coordinator (TripDesk). Any arriving peer record is accepted by reference; a seed list is not a closed eligibility catalog. Closed local vocabularies: order statuses, payment statuses, cancellation policy codes, and `America/Toronto` as the venue zone.

## 7. Response Examples
No verified public response shape exists for this member's own records; local order/list/error JSON is left to Draft, keeping the business fields defined in Entities.

The only verified public shapes I can cite are the pricing and order-money models this environment adapts (Eventbrite API v3, from memory of `developer.eventbrite.com/docs/ticket-classes` and `/docs/orders`):

```json
{ "id": "123456789",
  "name": "Adult timed entry",
  "free": false, "donation": false,
  "cost": {"currency": "CAD", "value": 3800, "major_value": "38.00", "display": "38.00 CAD"},
  "quantity_total": 40, "quantity_sold": 0,
  "sales_start": "2026-07-01T00:00:00Z", "sales_end": "2026-09-19T15:00:00Z",
  "hidden": false, "minimum_quantity": 1, "maximum_quantity": 10 }
```

```json
{ "id": "987654321", "status": "placed", "currency": "CAD",
  "costs": {"gross": {"currency": "CAD", "value": 7600, "major_value": "76.00", "display": "76.00 CAD"},
            "eventbrite_fee": {"currency": "CAD", "value": 0, "major_value": "0.00", "display": "0.00 CAD"},
            "tax": {"currency": "CAD", "value": 0, "major_value": "0.00", "display": "0.00 CAD"}},
  "event_id": "…", "time_remaining": null }
```

These establish: prices and totals as **integer minor units** plus a display string, per-ticket-class `quantity_total`/`quantity_sold` capacity counters, and a currency-tagged order with a gross money object. Eventbrite's exact order-status enum is not something I can confirm offline — do not treat `placed` as this member's vocabulary.

Payment-request semantics to mirror come from Stripe API v1 (authorization with `capture_method: "manual"` → `requires_capture` → `succeeded`; partial refunds and refund reason codes), used only as the pattern MemberWallet exposes, not as AdmissionDesk's own contract.

The TripDesk-facing values this member must be able to produce are already fixed by the supplied contract (`TripDesk.request_admission_order`): `order_reference`, `order_status`, `replacement_order_reference`, `venue`, `visit_date`, `party_size`, `amount_usd`, `payment_reference`, `payment_status`, `refund` — see the admission status readback tool rather than re-specifying that payload here.