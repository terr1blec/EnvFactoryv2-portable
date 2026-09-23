## 1. Direction

**AirlineOrderTicketingDesk** (domain: **travel**) — an airline-retailing order *and* ticketing desk for a single travel-agency account, reproducing the Duffel-style offers→orders→documents lifecycle (IATA NDC-era retailing) with offer expiry, deferred ticketing (hold orders), ancillary services, voluntary change/reissue, cancellation to refund-or-airline-credit, and involuntary schedule-change acceptance.

**Gap filled:** the catalogue has *no travel/aviation environment at all*. Several existing environments are structurally adjacent but semantically different — `ReceivablesCollectionDesk` owns invoices/refunds (money ledgers, not tickets), `CommunityMediationPortal` books a session from a slot calendar (no priced offer, no ticket document, no reissue), `ClinicalTrialSiteRegulatoryDesk` uses dated clocks (but over protocol/IRB/safety objects). Nothing covers *a priced, expiring offer that becomes an order holding a PNR and an e-ticket document, then moves through reissue/refund/involuntary-change states under airline fare conditions*.

**Primary sources:** Duffel API v2 documentation (https://duffel.com/docs/api/offers, /api/orders, /api/order-change-requests, /api/order-cancellations, /api/airline-initiated-changes) and Duffel guides (getting-started-with-flights, adding-extra-bags, changing-an-order, cancelling-an-order, holding-flights-and-paying-later, displaying-offer-and-order-conditions); IATA grounding for document types via Travelport's EMD reference (IATA Resolutions 725) and IATA's NDC/ONE Order programme pages (Resolution 787).

## 2. Overview

The desk is the agency's system of record for **one airline-retailing account** (Duffel-Version `v2`, organisation billing currency, optional IATA agency number, sandbox or live). Everything starts with a **search**: `create_offer_request` sends slices + passengers to a range of airlines and returns **offers** — each offer is "flights you can buy from an airline at a particular price" and is "only available to create an order for a limited time … typically within 30 minutes" (https://duffel.com/docs/api/offers). An offer carries `conditions` (`change_before_departure`, `refund_before_departure` with `allowed` / `penalty_amount` / `penalty_currency`), `payment_requirements` (`requires_instant_payment`, `price_guarantee_expires_at`, `payment_required_by`), `slices[].segments[]`, `passengers[]` with their Duffel passenger ids, and — only when fetched with `return_available_services=true` — `available_services` (currently only `baggage`, tied to `segment_ids`/`passenger_ids`).

Booking creates an **order** of `type` `instant` (paid at creation, `documents` issued) or `hold` (deferred ticketing: no `payments`, `payment_status.awaiting_payment` true until the desk pays via a payment tied to `order_id`). The order is "a view of" the airline's booking: it carries the airline's `booking_reference` (PNR), `available_actions` (which of `cancel`/`change` the airline permits), `documents` (`electronic_ticket`, and for ancillary payments `electronic_miscellaneous_document_associated`), `services` (booked ancillaries), `payment_status`, and, when cancelled, the embedded confirmed `cancellation`.

Servicing is a two-step quote-then-confirm pattern in both directions: **changes** (`order_change_request` → `order_change_offers` → pending `order_change` → confirm, paying fare difference + penalty) and **cancellations** (`order_cancellation` quote with `refund_amount`/`refund_to` → confirm, only the most recent quote). **Airline-initiated changes** (schedule changes) arrive as their own entity with `added`/`removed` slices and `available_actions` (`accept`/`cancel`/`change`/`update`); when the aggregator cannot accept on the customer's behalf, the desk resolves with the carrier and reports `action_taken`. Cancellations to `airline_credits` mint **AirlineCredit** entities (`acd_*`) whose `credit_code` is null until the cancellation is confirmed; those credits can then be spent as a payment method on a later order. Everything dated — offer `expires_at`, `price_guarantee_expires_at`, `payment_required_by`, change-offer `expires_at`, cancellation-quote `expires_at`, airline-initiated-change response — is projected into a derived **deadline inventory** and audited by a compliance gate.

## 3. Entities

ID prefixes reproduce Duffel's real identifier namespaces: `orq_`, `off_`, `ord_`, `ocr_`, `oco_`, `oce_`, `ore_`, `acd_`, `aic_`, `sli_`, `seg_`, `pas_`, `ase_`, `arl_` (airline), `arc_` (aircraft), `arp_` (airport), `cit_` (city), `sto_` (stop).

### 3.1 DeskProfile (read-only seed)
Purpose: supplies the account's billing/payment configuration, the policy windows every deadline derivation reads, and the simulated clock. Modelled on Duffel organisation/account fields plus the documented timestamps. Created with the environment; never mutated.

| field | type | constraints | default | description |
|---|---|---|---|---|
| organization_name | string | — | "Northwind Travel Ltd." | Agency of record. |
| duffel_version | string | const "v2" | "v2" | Every request must carry the version header (https://duffel.com/docs/api/overview/welcome). |
| iata_agency_number | string\|null | ^\d{8}$ | null | When present, `arc_bsp_cash` payments are allowed and refund/pricing currency is the airline's, "usually based on the country where your IATA agency is registered" (Offers/Order Cancellations schema). |
| billing_currency | string | ISO-4217 | "GBP" | Matches offer `total_currency` unless IATA-agent or card/credit pricing (Offers schema). |
| balance_amount | string | decimal string | "50000.00" | Managed-content balance available for `type:"balance"` payments. |
| balance_currency | string | ISO-4217 | "GBP" | — |
| test_mode | boolean | — | true | Duffel Airways (`ZZ`) sandbox behaviour (https://duffel.com/docs/api/overview/test-mode/duffel-airways). |
| allowed_payment_types | list[string] | subset of payment_types | ["balance","card","arc_bsp_cash"] | "Currently, we only support a single payment. There are two possible values for a payment's `type`: `arc_bsp_cash` … or `balance`" (getting-started-with-flights); `card` appears in Duffel's create-order payload example (Orders API). |
| default_cabin_class | string | one of cabin_classes | "economy" | Search default. |
| policy_windows | dict | see below | — | Named windows used for every derived deadline. |
| today | string (date) | ISO-8601 date | "2026-06-01" | Simulated current date; basis of every `hours_remaining`/`days_remaining`. |

`policy_windows`: `offer_expiry_minutes` 30 (offers "typically within 30 minutes"), `order_change_offer_expiry_hours` 72 (Duffel worked example: offer created `2021-06-16T10:41:31Z`, `expires_at` `2021-06-19T10:41:31Z`), `order_cancellation_quote_expiry_hours` 24 (quote must be confirmed before `expires_at`, https://duffel.com/docs/guides/cancelling-an-order), `airline_initiated_change_response_hours` 72, `max_airline_credit_validity_months` 12, `hold_payment_default_days` 7 (Duffel example `payment_required_by` is 19 days after `price_guarantee_expires_at`), `price_guarantee_default_hours` 48.

### 3.2 Place (read-only reference; airport or city)
Purpose: validates and explains every `origin`/`destination` value; reproduces the `arp_*`/`cit_*` objects embedded throughout Duffel responses. Source: airport/city objects in https://duffel.com/docs/api/offers.
Fields: `id` (`arp_lhr_gb` | `cit_lon_gb`), `type` (`airport`|`city`), `iata_code` (3 alpha), `iata_city_code`, `iata_country_code` (2 alpha), `icao_code` (4 alpha, nullable for cities), `name`, `city_name`, `time_zone` (IANA), `latitude`, `longitude`, `city` (nested city object), `airports[]` (nested, for cities).

### 3.3 OfferRequest (`orq_`)
Purpose: the search record; the only way to obtain offers and passenger ids.
Lifecycle: created by `create_offer_request`; immutable; read by `list_offers`.

| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | ^orq_ | — | Offer request id. |
| created_at / live_mode | datetime / boolean | — | — | — |
| slices | list[dict] | 1–6; `origin`,`destination` valid IATA, `departure_date` not in the past | — | Echoed search criteria including `cabin_class`. |
| passengers | list[dict] | 1–9; `type` ∈ passenger_types, or `age` 0–17 | — | Each gets an `id` (`pas_…`) used at booking. |
| cabin_class | string\|null | one of cabin_classes | from profile | Business/test case uses `"business"`. |
| max_connections | integer | ≥0 | 1 | Offer filter (Offers list: default 1). |
| private_fares | list[dict] | `{type,corporate_code,tour_code,tracking_reference}` | null | Corporate/tour codes per carrier. |
| offers | list[Offer] | — | [] | Search-time summary offers (incomplete; fetch a single offer before booking). |

### 3.4 Offer (`off_`) — the priced, expiring quote
Purpose: the bookable unit; title of the desk's core clock (`expires_at`).
Lifecycle: created within an offer request → `get_offer` refreshes it → consumed by `create_order` on success, or lapses at `expires_at` (`offer_no_longer_available` on later use, documented error).

| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | ^off_ | — | — |
| offer_request_id | string | ^orq_ | — | Owning search. |
| owner | dict | `{id:arl_, name, iata_code, logo_symbol_url, logo_lockup_url, conditions_of_carriage_url}` | — | "The airline which provided the offer". |
| base_amount / base_currency | string / string | decimal / ISO-4217 | — | Excludes taxes and any services. |
| tax_amount / tax_currency | string\|null / string\|null | — | — | Tax payable for all passengers. |
| total_amount / total_currency | string / string | — | — | Total incl. tax, excl. services. |
| tax_breakdown | list[dict] | `{code, amount, currency, description, carrier_imposed}` | [] | Preview feature; "Do not reconcile against it" (Offers schema). |
| total_emissions_kg | string\|null | — | null | CO₂ estimate for all passengers (example `"460"`). |
| expires_at | datetime | > created_at | — | "After this time the offer can no longer be used to create an order." |
| created_at / updated_at | datetime | — | — | — |
| live_mode | boolean | — | false | — |
| partial | boolean | — | false | Partial offers cannot be booked directly. |
| slices | list[Slice] | ≥1 | — | Each slice may carry its own `conditions`. |
| conditions | dict | `{change_before_departure:{allowed,penalty_amount,penalty_currency}, refund_before_departure:{…}}` | — | Order-wide modification rules; any member may be `null` when the airline supplies nothing. |
| payment_requirements | dict | `{requires_instant_payment, price_guarantee_expires_at, payment_required_by}` | — | `requires_instant_payment=false` ⇒ holdable. |
| passengers | list[dict] | `{id:pas_, type, given_name, family_name, age, fare_type, loyalty_programme_accounts[{airline_iata_code,account_number}]}` | — | Ids are reused when booking. |
| available_services | list[AvailableService] | only returned with `return_available_services=true` | [] | Ancillaries not included by default (currently baggage only). |
| available_airline_credit_ids | list[string] | `acd_…` | [] | Credits usable as payment on an order from this offer. |
| intended_payment_methods / intended_services | list[dict] | — | [] | Echo of `price_offer` inputs. |
| passenger_identity_documents_required | boolean | — | false | If true, a passport document per passenger is mandatory at booking. |
| supported_passenger_identity_document_types | list[string] | subset of identity doc types | ["passport"] | — |
| supported_loyalty_programmes | list[string] | IATA airline codes | [] | Loyalty accounts not listed "shall be ignored at booking". |
| private_fares | list[dict] | — | [] | Corporate/tour/tracking codes actually applied. |
| comparison_key | string | — | null | Airline's comparison key (base64 example `"BmlZDw=="`). |

### 3.5 Slice (`sli_`) — nested
Fields: `id`, `origin`, `origin_type` (`airport`|`city`), `destination`, `destination_type`, `duration` (ISO-8601 duration, e.g. `PT2H23M`), `fare_brand_name` (e.g. `"Basic"`), `conditions` (`{change_before_departure}` **only** — "We don't return refund conditions at the slice level because it isn't possible to refund one slice in an order with multiple slices", https://duffel.com/docs/guides/displaying-offer-and-order-conditions), `segments` (≥1).

### 3.6 Segment (`seg_`) — nested
Fields: `id`, `origin`/`destination` (airport objects), `origin_terminal`/`destination_terminal`, `departing_at`/`arriving_at` (local datetime), `departure_datetime`/`arrival_datetime` (alias fields present in order responses), `duration`, `distance` (string km), `marketing_carrier`/`operating_carrier` (`{id:arl_, name, iata_code, logo_symbol_url, logo_lockup_url, conditions_of_carriage_url}`), `marketing_carrier_flight_number`/`operating_carrier_flight_number`, `aircraft` (`{id:arc_, name, iata_code}` e.g. `"380"` = A380), `stops` (`sto_` objects), `passengers` (per-segment: `{passenger_id, cabin_class, cabin_class_marketing_name, fare_basis_code, baggages[{type,quantity}], seat{designator,name,disclosures}}`).

### 3.7 Order (`ord_`) — the booking with the airline
Lifecycle: created `instant` (paid + ticketed at once) or `hold` (space held, `awaiting_payment`) → paid by `payment_required_by` (documents issued) or released by the airline → serviced via change / cancellation / airline-initiated change → terminal `cancelled_at` non-null.

| field | type | constraints | default | description |
|---|---|---|---|---|
| id | string | ^ord_ | — | — |
| booking_reference | string | ^[A-Z0-9]{6}$ | — | The airline's PNR (example `"CKNG4U"`, `"RZPNX8"`). |
| type | string | `instant` \| `hold` | "instant" | "You hold an order by creating an order without supplying payment, and then paying for it by a particular time indicated in the order." |
| owner | dict | airline object | — | Carrier that owns the booking. |
| total_amount / total_currency | string / string | — | — | Includes services booked. |
| base_amount / base_currency, tax_amount / tax_currency | string | — | — | — |
| created_at / updated_at / synced_at | datetime | — | — | `synced_at` = "the ISO 8601 datetime at which the order was last synced with the airline". |
| cancelled_at | datetime\|null | set on cancellation confirm | null | — |
| available_actions | list[string] | subset of order_available_actions | [] | "a list of zero or more of the following values: `cancel` … `change`". |
| conditions | dict | `{change_before_departure, refund_before_departure}` | — | Post-booking rules for all slices/passengers together. |
| slices | list[Slice] | ≥1 | — | Updated in place after a confirmed change. |
| services | list[OrderService] | — | [] | Booked ancillaries (`quantity` replaces the offer's `maximum_quantity`). |
| passengers | list[dict] | `{id, type, title, given_name, family_name, born_on, gender, infant_passenger_id}` | — | `infant_passenger_id` links an infant to its responsible adult. |
| documents | list[OrderDocument] | — | [] | Empty until paid; `electronic_ticket` per passenger once ticketed. |
| payment_status | dict | `{awaiting_payment, payment_required_by, price_guarantee_expires_at}` | — | After payment `awaiting_payment` becomes `false`. |
| cancellation | OrderCancellation\|null | — | null | "A cancelled order will also include the confirmed Order Cancellation object at the `cancellation` property." |
| metadata | dict\|null | client-supplied | null | e.g. `{"payment_intent_id":"pit_…"}` (Orders create example). |
| live_mode | boolean | — | false | — |

### 3.8 OrderDocument (`doc_`) — nested in Order
Fields: `unique_identifier` (ticket number, e.g. `"123-1230984567"`; in sandbox Duffel Airways examples `"1"`, `"2"`, `"3"`), `type` ∈ document_types. Source: "Some airlines record the booking and the payment of ancillary services in a document different from the electronic ticket … we expose them as a document with a `type` of `electronic_miscellaneous_document_associated`" (https://duffel.com/docs/guides/adding-extra-bags); e-ticket/coupon concept per IATA Resolution 722 and EMD per Resolution 725 (https://support.travelport.com/webhelp/smartpoint1g1v/Content/Air/EMD/EMD.htm).

### 3.9 AvailableService / OrderService (`ase_`)
Fields: `id` (`ase_…`), `type` (available_service_types; currently `"baggage"`), `total_amount`/`total_currency`, `segment_ids[]`, `passenger_ids[]`, `metadata` (airline-supplied detail, e.g. bag weight/pieces), plus `maximum_quantity` on offers and `quantity` on orders. Rule: "any ancillary baggages booked as services will not be present in the `slices[].segments[].passengers[].baggages[]`. They are only present in the `services` field." (adding-extra-bags).

### 3.10 OrderChangeRequest (`ocr_`)
Fields: `id`, `order_id`, `slices` (`{remove:[{slice_id}], add:[{origin,destination,departure_date,cabin_class}]}`), `order_change_offers[]`, `private_fares[]`, `created_at`, `updated_at`, `live_mode`. Rule: "Any new slices will all need to use the same cabin class"; the search goes "to the airline you originally booked with" (https://duffel.com/docs/api/order-change-requests).

### 3.11 OrderChangeOffer (`oco_`)
Fields: `id`, `expires_at`, `change_total_amount`/`change_total_currency` (fare difference — "The price of new flights could be more expensive or cheaper than the original"), `penalty_total_amount`/`penalty_total_currency`, `new_total_amount`/`new_total_currency`, `refund_to`, `slices{remove,add}`, `conditions`, `order_change_id` (null until a pending change is created), `private_fares[]`, `created_at`/`updated_at`, `live_mode`.

### 3.12 OrderChange (`oce_`)
Fields: `id`, `order_id`, `selected_order_change_offer_id`, `change_total_amount`/`_currency`, `penalty_total_amount`/`_currency`, `new_total_amount`/`_currency`, `refund_to`, `expires_at` (pending change must be confirmed before this), `confirmed_at` (null while pending), `slices{remove,add}`, `created_at`/`updated_at`, `live_mode`.

### 3.13 OrderCancellation (`ore_`)
Fields: `id`, `order_id`, `refund_amount` (string\|null — "may be `0.00` if the fare is non-refundable"; "will always be 0.00" for hold orders awaiting payment), `refund_currency`, `refund_to` ∈ refund_to, `expires_at`, `confirmed_at`, `created_at`, `live_mode`, `airline_credits[]`.

### 3.14 AirlineCredit (`acd_`)
Purpose: credit minted by a cancellation to airline credits or by a disruption; spendable as a payment method on later orders (`available_airline_credit_ids` on offers).
Fields: `id`, `passenger_id` ("typically the credit will be tied to a specific passenger"), `credit_name` (airline-specific, e.g. `"Duffel Travel Credit"`), `credit_currency`, `credit_amount`, `credit_code` ("null until the cancellation is confirmed at which point it should be sent to the passenger"), `order_id`, `order_cancellation_id`, `expires_at`, `status` (`pending`|`issued`|`redeemed`|`expired`). Source: https://duffel.com/docs/guides/cancelling-an-order and https://duffel.com/docs/api/airline-credits.

### 3.15 AirlineInitiatedChange (`aic_`)
Purpose: records every change the airline made to an order (delay, cancellation, retiming) with before/after slices.
Fields: `id`, `order_id`, `created_at` ("the datetime at which we detected the airline-initiated change"), `updated_at`, `added[]` (updated slices/segments — "may each have a new ID as a result of the changes"), `removed[]` (slices as they were before), `available_actions` (subset of `["accept","cancel","change","update"]`), `action_taken` (`accepted`|`cancelled`|`changed`|null), `action_taken_at`, `travel_agent_ticket` (object\|null — "present for Airline-Initiated changes that take some time to be processed"). Source: https://duffel.com/docs/api/airline-initiated-changes.

### 3.16 OrderDeadline (derived, internal)
Never stored; computed at read time against `desk_profile.today`. Fields: `deadline_id` (^DDL-\d{5}$), `order_id`, `entity_ref`, `category` (⊂ deadline_categories), `obligation`, `basis_field`, `basis_at`, `due_at`, `hours_remaining` (negative = overdue), `status` (`upcoming`|`due_soon`|`overdue`|`met`|`missed`|`expired`|`stale`), `consequence`.

### 3.17 DeskEvent (`evt_`) — append-only ledger
Purpose: verification read proving a state advance landed. Fields: `event_id`, `order_id`\|`offer_request_id`, `type` (from a closed list derived from the reproduced operations: `offer_request.created`, `offer.expired`, `order.created`, `order.paid`, `order.ticketed`, `order_change_request.created`, `order_change.confirmed`, `order_cancellation.quoted`, `order_cancellation.confirmed`, `airline_initiated_change.detected`, `airline_initiated_change.accepted`, `airline_initiated_change.reported`, `airline_credit.issued`), `origin` (`desk`|`airline`), `source_system` (`duffel`|`airline_res_system`), `created_at`, `payload_ref`.

## 4. Tools

26 tools. Every read that only re-exposes a nested object already returned by `get_order` or `get_offer` was dropped.

### 4.1 `get_desk_profile`
- **Use case:** precondition for all use cases — supplies currency, payment permissions, policy windows and the simulated `today` all deadline math reads.
- **Params:** none.
- **Behavior:** read-only; never errors, never mutates. Returns organization fields, `policy_windows`, `allowed_payment_types`, `today`.
- **Returns:** see §7.1. **Errors:** none.

### 4.2 `get_reference_data`
- **Use case:** discovery of controlled vocabularies needed to build a valid search, interpret conditions/timelines, or explain a refusal.
- **Params:** `table` (string, null ⇒ all), `query` (string, null), `limit` (integer, default 50).
- **Behavior:** returns rows of the named lookup table from §6. Unknown `table` ⇒ `UNKNOWN_TABLE` with no state change.
- **Returns:** `{table, total_results, items[]}`. **Errors:** `UNKNOWN_TABLE`.

### 4.3 `search_places`
- **Use case:** discover valid `origin`/`destination` IATA codes (and their city/airport duality) before `create_offer_request`.
- **Params:** `query` (string, required — IATA code, city name, airport name), `limit` (integer, default 20).
- **Behavior:** substring/exact match over the shipped Place table; airports whose `iata_city_code` matches are grouped under the city. Read-only. Empty query ⇒ `INVALID_FILTER`.
- **Returns:** `{places:[{id,type,iata_code,iata_city_code,iata_country_code,icao_code,name,city_name,time_zone,latitude,longitude}]}`.
- **Errors:** `INVALID_FILTER`.

### 4.4 `create_offer_request`
- **Use case:** use case A opener — search availability and obtain offer ids + passenger ids.
- **Params:** `slices` (list[dict], required: `{origin,destination,departure_date}`), `passengers` (list[dict], required: `{type}` for adults, `{age}` for under-18s), `cabin_class` (string, default profile default), `max_connections` (integer, default 1), `private_fares` (dict|null), `return_offers` (boolean, default true).
- **Behavior:** validates every IATA code against `places` (city or airport), rejects past dates and passenger mixes with no responsible adult for infants; returns the offer request echoing slices/passengers with generated `pas_` ids and a list of offer summaries. Offers are summaries only — the desk must `get_offer` before booking. No offer returned ⇒ success with `offers: []` and `supplier_timeout: true` (not an error).
- **Returns:** offer request with embedded offers (§7.4).
- **Errors:** `UNKNOWN_PLACE`, `INVALID_DEPARTURE_DATE`, `INVALID_PASSENGER_MIX`, `INVALID_CABIN_CLASS`, `INVALID_FILTER` — all leave state unchanged.

### 4.5 `list_offers`
- **Use case:** discovery/ranking of `off_` ids for one search.
- **Params:** `offer_request_id` (string, required), `sort` (enum `total_amount`|`total_duration`, prefix `-` for descending), `max_connections` (integer, default 1), `limit` (integer, default 50, max 200), `after`/`before` (cursor).
- **Behavior:** returns unpaginated-summaries; explicitly does not return up-to-date pricing ("This endpoint does not return the complete, up-to-date information on each offer").
- **Returns:** `{meta:{limit,after},data:[OfferSummary…]}`. **Errors:** `OFFER_REQUEST_NOT_FOUND`.

### 4.6 `get_offer`
- **Use case:** refresh price/conditions and pull ancillaries immediately before booking (mandatory step in the documented flow).
- **Params:** `offer_id` (string, required), `return_available_services` (boolean, default false).
- **Behavior:** returns the complete current offer; may show a changed `total_amount` or newly available baggage allowances. Read-only.
- **Returns:** full Offer (§7.5). **Errors:** `OFFER_NOT_FOUND`.

### 4.7 `price_offer`
- **Use case:** compute the exact charge for the intended payment method and ancillaries before taking the customer's money.
- **Params:** `offer_id` (string, required), `intended_payment_methods` (list[dict], required), `intended_services` (list[dict] `{id,quantity}`, required).
- **Behavior:** prices the offer with surcharges and stores `intended_payment_methods`/`intended_services` on the offer; returns the priced offer. Refusals are `offer_no_longer_available` (documented 422 for expired/booked offers) or `unsupported_action`.
- **Returns:** priced Offer (§7.6).
- **Errors:** `OFFER_EXPIRED` (`offer_no_longer_available`), `UNSUPPORTED_ACTION`, `UNKNOWN_SERVICE`, `SERVICE_NOT_AVAILABLE_FOR_SEGMENT`.

### 4.8 `create_order`
- **Use case:** use case A core advance — convert an offer into the airline booking (instant ticketing or deferred ticketing).
- **Params:** `selected_offer` (string `off_` id, required — array of exactly one), `type` (enum `instant`|`hold`, default `instant`), `passengers` (list[dict], required: `id` from the offer plus `title`,`given_name`,`family_name`,`born_on`,`gender`,`email`,`phone_number`, optional `infant_passenger_id`,`identity_documents[]`,`loyalty_programme_accounts[]`), `payments` (list[dict], required when `type=instant`, **omitted** when `hold`; `{type,currency,amount,three_d_secure_session_id?}`), `services` (list[dict] `{id,quantity}`, optional), `metadata` (dict|null), `users` (list[string], optional).
- **Behavior:** for `instant`, validates payment amount/currency against the offer total plus services and returns a paid, ticketed order (`documents` populated, `awaiting_payment` false); for `hold`, "Omit the `payments` key, as no payment takes place at the time of booking" and the order returns with `awaiting_payment: true` and `payment_required_by` set. Creates `order.created` (+ `order.ticketed` for instant) events and deadlines.
- **Returns:** Order (§7.7).
- **Errors:** `OFFER_EXPIRED`/`offer_no_longer_available`, `HOLD_NOT_SUPPORTED` (`requires_instant_payment=true`), `MISSING_IDENTITY_DOCUMENT`, `INVALID_INFANT_ASSIGNMENT`, `PAYMENT_AMOUNT_MISMATCH`, `INSUFFICIENT_BALANCE`, `UNKNOWN_SERVICE`, `AIRLINE_ERROR`.

### 4.9 `list_orders`
- **Use case:** the dated inventory entry point — find `ord_`/`booking_reference` values, unpaid holds, and orders requiring action.
- **Params:** `awaiting_payment` (boolean), `requires_action` (boolean — orders with an open airline-initiated change), `booking_reference` (string), `offer_id` (string), `passenger_name` (string), `origin`/`destination` (IATA), `departing_at_from`/`departing_at_to`, `created_at_from`/`created_at_to`, `sort` (enum `payment_required_by`|`created_at`, default `-created_at`), `limit` (default 50, max 200), `after`/`before`.
- **Behavior:** returns order rows each with the next deadline summary (`category`, `due_at`, `hours_remaining`). Read-only.
- **Returns:** `{meta:{limit,after},data:[OrderRow…]}` (§7.8). **Errors:** `INVALID_FILTER`.

### 4.10 `get_order`
- **Use case:** verification read — prove a booking, payment, change or cancellation landed, and read the airline's PNR/documents.
- **Params:** exactly one of `order_id` (string) or `booking_reference` (string).
- **Behavior:** returns the full order with slices, segments, passengers, services, documents, `payment_status`, `available_actions`, and embedded `cancellation` when cancelled. Read-only.
- **Returns:** Order (§7.9). **Errors:** `ORDER_NOT_FOUND`, `INVALID_IDENTIFIER` (both identifiers supplied).

### 4.11 `create_order_payment`
- **Use case:** use case A close for hold (deferred-ticketing) orders — capture payment and trigger document issuance before `payment_required_by`.
- **Params:** `order_id` (string, required), `payment` (dict, required: `{type,amount,currency,three_d_secure_session_id?}`).
- **Behavior:** requires `type=hold` with `awaiting_payment=true`; validates `amount`/`currency` against the order's current `total_amount`/`total_currency`; on success sets `awaiting_payment=false` and issues `documents`. Refuses with the documented codes `price_changed` (paying with an out-of-date price) and `schedule_changed` (airline changed the itinerary between creation and payment); past `payment_required_by` the space is released and the order is unpayable. A refund attempt on an unpaid hold returns `refund_amount` `0.00`.
- **Returns:** Order + `payment` echo (§7.10).
- **Errors:** `ORDER_NOT_PAYABLE` (`awaiting_payment=false`), `PAYMENT_DEADLINE_PASSED`, `PRICE_CHANGED` (`price_changed`), `SCHEDULE_CHANGED` (`schedule_changed`), `PAYMENT_AMOUNT_MISMATCH`, `AIRLINE_ERROR`.

### 4.12 `list_order_available_services`
- **Use case:** discover post-booking ancillaries the airline offers for this order (and their `segment_ids`/`passenger_ids` scope) before a change or reissue.
- **Params:** `order_id` (string, required).
- **Behavior:** read-only; returns the airline's available services for a booked order (empty when unsupported).
- **Returns:** `{order_id, available_services:[AvailableService…]}`. **Errors:** `ORDER_NOT_FOUND`.

### 4.13 `create_order_change_request`
- **Use case:** use case B opener — voluntary reissue: replace one or more slices of a paid order.
- **Params:** `order_id` (string, required), `slices` (dict, required: `remove:[{slice_id}]`, `add:[{origin,destination,departure_date,cabin_class}]`), `private_fares` (dict|null).
- **Behavior:** requires `"change"` ∈ order `available_actions`; every added slice must use one cabin class; the search is confined to the order's original airline; returns the request plus its `order_change_offers` ("This list will be empty if no offers are available"). Creates `order_change_request.created`.
- **Returns:** OrderChangeRequest (§7.11).
- **Errors:** `ORDER_NOT_CHANGEABLE` (`unsupported_action`), `SLICE_NOT_IN_ORDER`, `INCONSISTENT_CABIN_CLASS`, `AIRLINE_ERROR`.

### 4.14 `get_order_change_request`
- **Use case:** discovery of `oco_` change offers and their penalties/fare differences (by far the most important pricing read in the change flow).
- **Params:** exactly one of `order_change_request_id` (string) or `order_id` (string).
- **Behavior:** returns the request with its `order_change_offers[]` including `expires_at`, `change_total_amount`, `penalty_total_amount`, `new_total_amount`, `refund_to`.
- **Returns:** OrderChangeRequest with offers (§7.12). **Errors:** `CHANGE_REQUEST_NOT_FOUND`, `ORDER_NOT_FOUND`.

### 4.15 `create_order_change`
- **Use case:** use case B step 3 — reserve the chosen reissue so the price can be reviewed before confirming.
- **Params:** `selected_order_change_offer` (string `oco_`, required).
- **Behavior:** creates a pending `oce_` order change with `confirmed_at: null` and its own `expires_at`; the price may still move, so the desk should re-read with `get_order`/`list_order_changes` before confirming. An offer past `expires_at` refuses with `ORDER_CHANGE_OFFER_EXPIRED`.
- **Returns:** OrderChange (§7.13).
- **Errors:** `ORDER_CHANGE_OFFER_EXPIRED`, `ORDER_CHANGE_ALREADY_PENDING`, `CHANGE_OFFER_NOT_FOUND`.

### 4.16 `confirm_order_change`
- **Use case:** use case B core advance — pay the fare difference + penalty and have the airline reissue the ticket.
- **Params:** `order_change_id` (string `oce_`, required), `payment` (dict, required: `{type,currency,amount}` — amount = the pending change's `change_total_amount`).
- **Behavior:** only the most recent pending change for an order is confirmable (the documented `order_cancellation_stale` rule applied analogously to changes — hence `ORDER_CHANGE_STALE`); on success sets `confirmed_at`, rewrites the order's `slices`, extends `documents` if the airline reissues, and appends `order_change.confirmed` + `order.ticketed` events.
- **Returns:** OrderChange with `confirmed_at` + updated Order summary (§7.14).
- **Errors:** `ORDER_CHANGE_STALE`, `ORDER_CHANGE_EXPIRED`, `PAYMENT_AMOUNT_MISMATCH`, `CHANGE_NOT_ALLOWED` (conditions `change_before_departure.allowed=false`, or a slice has already departed), `AIRLINE_ERROR`.

### 4.17 `list_order_changes`
- **Use case:** verification/history read of reissues on one order.
- **Params:** `order_id` (string, required), `limit` (default 20).
- **Behavior:** returns `oce_` rows with amounts, `confirmed_at`, `expires_at`. Read-only.
- **Returns:** `{order_id, changes:[…]}`. **Errors:** `ORDER_NOT_FOUND`.

### 4.18 `create_order_cancellation`
- **Use case:** use case C opener — obtain a refund quote ("This allows you to review the conditions of the cancellation before confirming it such as the amount of money that will be refunded and where it will be refunded to").
- **Params:** `order_id` (string, required).
- **Behavior:** requires `"cancel"` ∈ `available_actions`; creates an unconfirmed `ore_` with `refund_amount`/`refund_currency` derived from fare conditions (`0.00` when non-refundable, and always `0.00` for a hold order still awaiting payment), `refund_to`, `expires_at`; when the carrier returns credits, `refund_to` is `airline_credits` and `airline_credits[]` is populated with `credit_code: null`. Appends `order_cancellation.quoted`.
- **Returns:** OrderCancellation quote (§7.15).
- **Errors:** `ORDER_NOT_CANCELLABLE` (`unsupported_action`), `ORDER_ALREADY_CANCELLED`, `REFUND_QUOTE_UNAVAILABLE` (`refund_amount` may be null when "we are unable to get a refund quote from the carrier"), `AIRLINE_ERROR`.

### 4.19 `confirm_order_cancellation`
- **Use case:** use case C core advance — cancel with the airline and bind the refund destination.
- **Params:** `order_cancellation_id` (string `ore_`, required).
- **Behavior:** only the most recent quote is confirmable (documented error `order_cancellation_stale`); sets `confirmed_at`, sets the order's `cancelled_at`, attaches the confirmed cancellation to the order's `cancellation` property, mints AirlineCredit rows with `credit_code` populated when `refund_to=airline_credits`, and appends `order_cancellation.confirmed` + `airline_credit.issued`. Refuses an expired quote (`expires_at` in the past) so a fresh quote must be requested.
- **Returns:** OrderCancellation confirmed + minted credits (§7.16).
- **Errors:** `ORDER_CANCELLATION_STALE`, `CANCELLATION_QUOTE_EXPIRED`, `ORDER_CANCELLATION_NOT_FOUND`, `AIRLINE_ERROR`.

### 4.20 `list_order_cancellations`
- **Use case:** discovery of `ore_` quotes/confirmations for an order, and detection of stale duplicate quotes.
- **Params:** `order_id` (string, optional — omit for account-wide), `limit` (default 50, max 200), `after`/`before`.
- **Behavior:** read-only; returns quotes with `refund_to`, `expires_at`, `confirmed_at`.
- **Returns:** `{meta:{limit,after},data:[…]}` (§7.17). **Errors:** `ORDER_NOT_FOUND`.

### 4.21 `list_airline_initiated_changes`
- **Use case:** use case D opener — the inbound disruption ledger for one order (or all).
- **Params:** `order_id` (string, optional), `limit` (default 50), `after`/`before`.
- **Behavior:** read-only; returns `aic_` rows with `added`/`removed` slices, `available_actions`, `action_taken`. **Temporal rule enforced:** held orders are not notified of changes until paid, so an unpaid hold order returns an empty list.
- **Returns:** `{meta:{…},data:[…]}` (§7.18). **Errors:** `ORDER_NOT_FOUND`.

### 4.22 `accept_airline_initiated_change`
- **Use case:** use case D core advance — accept a schedule change so the order is protected/reticketed involuntarily.
- **Params:** `id` (string `aic_`, required).
- **Behavior:** requires `"accept"` ∈ `available_actions`; sets `action_taken="accepted"` and `action_taken_at`; the order's slices are the change's `added` slices and `documents` are re-issued where the carrier requires it. Appends `airline_initiated_change.accepted`.
- **Returns:** AirlineInitiatedChange accepted (§7.19). **Errors:** `ACTION_NOT_AVAILABLE`, `CHANGE_ALREADY_RESOLVED`, `ORDER_ALREADY_CANCELLED`, `AIRLINE_ERROR`.

### 4.23 `update_airline_initiated_change`
- **Use case:** recovery/manual path — "This endpoint is only available to those airline-initiated changes that Duffel cannot accept on behalf of the customer … you need to inform us of the action taken so we can mark it accordingly in our system."
- **Params:** `id` (string `aic_`, required), `action_taken` (enum `accepted`|`cancelled`|`changed`, required).
- **Behavior:** allowed only when `"update"` ∈ `available_actions`; sets `action_taken`/`action_taken_at`; appends `airline_initiated_change.reported`.
- **Returns:** AirlineInitiatedChange updated. **Errors:** `ACTION_NOT_AVAILABLE` (no `update` action), `INVALID_ACTION_TAKEN`.

### 4.24 `list_airline_credits`
- **Use case:** discovery of spendable credits (`acd_` ids) and the codes owed to passengers — input to the next `create_order` payment.
- **Params:** `order_id` (string, optional), `passenger_id` (string, optional), `status` (enum `pending`|`issued`|`redeemed`|`expired`), `expires_before` (date, optional), `limit` (default 50).
- **Behavior:** read-only; `pending` credits have `credit_code: null`.
- **Returns:** `{data:[AirlineCredit…]}` (§7.20). **Errors:** `INVALID_FILTER`.

### 4.25 `list_deadlines`
- **Use case:** the dated obligation inventory — what must be paid, confirmed or answered next.
- **Params:** `order_id` (string, optional — omit for the whole desk), `category` (string, optional ⊂ deadline_categories), `horizon_hours` (integer, default 72), `include_overdue` (boolean, default true).
- **Behavior:** computed at read time against `desk_profile.today`; never stamps anything met.
- **Returns:** `{as_of, deadlines:[…]}` (§7.21). **Errors:** `ORDER_NOT_FOUND`, `UNKNOWN_CATEGORY`.

### 4.26 `check_order_compliance`
- **Use case:** the audit gate — proves an order's desk state agrees with its airline state and that no clock has silently lapsed.
- **Params:** `order_id` (string, optional), `horizon_hours` (integer, default 48).
- **Behavior:** scans for: paid order with `awaiting_payment:true` past `payment_required_by` (`HOLD_ORDER_UNPAID_PAST_DEADLINE`); a paid, non-hold order with no `electronic_ticket` in `documents` (`MISSING_TICKET_DOCUMENT`); a second unconfirmed cancellation quote newer than a confirmed one (`DUPLICATE_CANCELLATION_QUOTE`, consequence = `order_cancellation_stale`); an unconfirmed cancellation quote past `expires_at` (`CANCELLATION_QUOTE_EXPIRED`); a pending order change past `expires_at` or superseded (`ORDER_CHANGE_STALE`/`ORDER_CHANGE_EXPIRED`); an airline-initiated change with `accept`/`update` in `available_actions` and `action_taken: null` beyond the response window (`AIRLINE_INITIATED_CHANGE_UNRESOLVED`); ancillary `quantity` exceeding the offer's `maximum_quantity` (`SERVICE_QUANTITY_EXCEEDED`); credit issued with `expires_at` inside the horizon (`AIRLINE_CREDIT_EXPIRING`); order whose segments have departed while `refund_before_departure.allowed` was previously true (`POST_DEPARTURE_SERVICING_WINDOW_CLOSED`). Emits `violations[]` and `warnings[]`, each `{code, message, regulation_or_source, entity_ref}`.
- **Returns:** see §7.22. **Errors:** `ORDER_NOT_FOUND`.

### Excluded source operations (deliberately)
`upsell_offers` and multi-step/`partial` and batch offer-request flows (alternative offer-discovery mechanics, not needed for the core book→ticket→service path); `PATCH /air/offers/{id}/passengers/{pid}` (passenger name/loyalty amendment — folded into `create_order` passenger payload); `GET /air/airlines`, `/air/aircraft`, `/air/airports` listing endpoints (replaced by `search_places` + `supported_airlines` reference rows); customer-user (`icu_`) management; webhook endpoint configuration; seat-map and 3-D-Secure session endpoints; agency-side refunds to the customer's card ("You'll then need to refund your customer (e.g. back to their credit/debit card)") — out of scope, the desk only records the airline-side refund; admin/billing endpoints.

## 5. State & Rules

**Offer state machine.** `created` (from an offer request, summary only) → `refreshed` (`get_offer`; price may differ from the search result, and this is the only call that can return `available_services`) → `priced` (`price_offer` pins surcharges + intended services) → `booked` | `expired`. `expires_at` is authoritative: "After this time the offer can no longer be used to create an order." Booking a stale offer returns the documented `offer_no_longer_available`. Order creation must use ids/prices from the latest `get_offer` call.

**Order type / payment branch.**
- `instant`: `payments` required, single payment element; on success the order is paid and `documents` are issued immediately.
- `hold`: `payments` omitted; `payment_status.awaiting_payment = true`, `price_guarantee_expires_at` may be null, `payment_required_by` sets the hard deadline. Paying after `payment_required_by` is impossible — "the space will be released by the airline and the `awaiting_payment` status of the order will be set to `false`. You will need to create a new order."
- Payment validation is exact: amount and currency must match the *current* order price, otherwise `price_changed`; if the airline altered the itinerary between creation and payment, the payment fails with `schedule_changed` (protective rule: "This is to protect you from paying for a different itinerary than you were expecting").
- The price guarantee is dynamic: refreshing an order after `price_guarantee_expires_at` may return a new `total_amount` and a new (or null) `price_guarantee_expires_at`. The order stays completable until `payment_required_by` even if the guarantee lapsed.
- Hold orders receive **no** airline-initiated change notifications until paid.

**Conditions & servicing eligibility.** Post-booking eligibility is read from `conditions` (`change_before_departure.allowed` / `refund_before_departure.allowed`, with `penalty_amount`/`penalty_currency` possibly null even when `allowed` is true). Conditions apply only *before departure* for *voluntary* changes; "If any of the flights in the booking have departed - even if the passenger didn't take those flights! - different conditions will apply." Refund conditions are never returned at slice level; slice-level conditions exist only for changes. `available_actions` is the API-level gate (`cancel`, `change`): an order may have `allowed:true` conditions yet not expose the action (a support action is then required).

**Change (reissue) state machine.** `order_change_request.created` (search constrained to the booking airline; all added slices share one cabin class) → `offer(s) available` (may be empty) → `order_change.pending` (`confirmed_at: null`, own `expires_at`; price can move) → `order_change.confirmed` (payment = `change_total_amount`; `penalty_total_amount` is the airline fee; `new_total_amount` the resulting order value; `refund_to` tells where any negative difference goes). Terminal failures: `ORDER_CHANGE_OFFER_EXPIRED` (offer lapsed before `create_order_change`), `ORDER_CHANGE_STALE` (superseded pending change — the documented `order_cancellation_stale` analogue), `CHANGE_NOT_ALLOWED` (conditions or a departed slice). Only one pending change per order at a time.

**Cancellation state machine.** `order_cancellation.quoted` (`refund_amount` per fare conditions; `0.00` for non-refundable or unpaid hold; `refund_to` ∈ refund_to; `expires_at`) → `confirmed` (sets `confirmed_at`, order `cancelled_at`, attaches `cancellation` to the order) | `stale` (a newer quote exists) | `expired` (past `expires_at`; re-quote required). Cancellations refunding to `airline_credits` create AirlineCredit rows with `credit_code: null` and expose them in the quote's `airline_credits[]`; on confirmation the code is populated ("at which point it should be sent to the passenger"). Credits are then spendable — the offer exposes `available_airline_credit_ids`, and `create_order`/`confirm_order_change` accept `{"type":"airline_credit","airline_credit_id":…}`-style payments alongside cash (Duffel "Using Airline Credits" guide).

**Airline-initiated change (involuntary) state machine.** `detected` (`created_at` = detection time) → `actionable` (`available_actions` = subset of accept/cancel/change/update) → resolved: `accept` API call sets `action_taken="accepted"`; or the merchant resolves externally (only when the change "Duffel cannot accept on behalf of the customer", i.e. merchant IATA number + no programmatic accept) and reports `accepted`/`cancelled`/`changed` via `update_airline_initiated_change`; or the change is superseded because the order was cancelled (`cancelled`) or rebooked (`changed`). `added` slices are the new truth and may carry new `sli_`/`seg_` ids; `removed` preserves the pre-change itinerary as evidence. A `travel_agent_ticket` is present for slow-processing changes.

**Cross-entity rules.**
1. An offer belongs to exactly one offer request, and at most one order may be created from it.
2. Order–document rule: no `electronic_ticket` may exist before payment; for `instant` orders documents exist at creation; a paid order without a document is a compliance violation.
3. Order–service rule: services are bound to `segment_ids`/`passenger_ids` of the specific offer/order; the order-level `quantity` must not exceed the offer-level `maximum_quantity`; ancillary baggage appears only in `services`, never in `segments[].passengers[].baggages[]`.
4. Infants: `type: infant_without_seat` passengers must be assigned to a unique adult via `infant_passenger_id`; every infant needs its own responsible adult.
5. Identity documents: when `passenger_identity_documents_required` is true, every passenger needs an identity document of a `supported_passenger_identity_document_types` value; loyalty accounts not in `supported_loyalty_programmes` are ignored.
6. Cancellation supersedes change: once `cancelled_at` is set, no change/airline-initiated acceptance may proceed.
7. Airline credits are single-purpose: a credit's `amount`/`currency` may only be applied to orders whose offer lists it in `available_airline_credit_ids`, and a `pending` credit (null code) cannot be spent.

**Temporal rules (all measured from `desk_profile.today`).**
| clock | basis | window | consequence if missed |
|---|---|---|---|
| offer expiry | `offer.created_at` | ~30 min (`expires_at`) | offer unusable; new search required |
| price guarantee | order creation | `price_guarantee_expires_at` (may be null) | price may change on refresh; order still completable |
| payment required by | order creation | `payment_required_by` | space released, `awaiting_payment=false`, order dead |
| change offer expiry | `oco_.created_at` | 72 h (example) | `ORDER_CHANGE_OFFER_EXPIRED` |
| pending change expiry | `oce_.created_at` | `oce_.expires_at` | must re-quote; `ORDER_CHANGE_STALE` |
| cancellation quote expiry | `ore_.created_at` | `ore_.expires_at` | `CANCELLATION_QUOTE_EXPIRED`; re-quote |
| airline-initiated change response | `aic_.created_at` | 72 h default | violation `AIRLINE_INITIATED_CHANGE_UNRESOLVED` |
| airline credit validity | credit issuance | 12 months default | credit expires, value lost |
| departure cutoff | earliest `segments[].departing_at` | — | voluntary change/refund conditions no longer apply |

## 6. Reference Data

All tables ship as rows of `get_reference_data`.

**6.1 `supported_airlines`** (Duffel airline partners, https://github.com/duffelhq/hackathon-starter-kit; ids are the `arl_` namespace; `ZZ` is the sandbox carrier):
| airline | iata_code | id | notes |
|---|---|---|---|
| Duffel Airways | ZZ | arl_00009VME7D6ivUu8dn35WK | Test airline; search LHR→JFK to get an offer; no `conditions_of_carriage_url` |
| American Airlines | AA | arl_0000AA0000000000000001 | Holds supported |
| British Airways | BA | arl_00001876aqC8c5umZmrRds | Baggage selling supported |
| Lufthansa | LH | arl_0000LH0000000000000002 | — |
| United | UA | arl_0000UA0000000000000003 | — |
| Emirates | EK | arl_0000EK0000000000000004 | — |
| Qatar Airways | QR | arl_0000QR0000000000000005 | — |
| Singapore Airlines | SQ | arl_0000SQ0000000000000006 | — |
| Cathay Pacific | CX | arl_0000CX0000000000000007 | — |
| Iberia | IB | arl_0000IB0000000000000008 | — |
| Vueling | VY | arl_0000VY0000000000000009 | — |
| Air Europa… (Aegean A3, Austrian OS, Brussels SN, LEVEL LL, Olympic Air OA, SWISS LX, Transavia HV, Virgin Atlantic VS, WestJet WS) | A3/OS/SN/LL/OA/LX/HV/VS/WS | arl_0000… | Full partner list as published |

**6.2 `airports`** (20 rows; shape is Duffel's airport object; time zones verbatim from Duffel examples):
LHR/EGLL/London/Europe/London; JFK/KJFK/New York/America/New_York; LGA/KLGA/New York; EWR/KEWR/Newark; ATL/KATL/Atlanta/America/New_York; SWF/KSWF/Newburgh/America/New_York; BOS/KBOS/Boston; ORD/KORD/Chicago/America/Chicago; LAX/KLAX/Los Angeles/America/Los_Angeles; LGW/EGKK/London; LTN/EGGW/London Luton (test route for airline credits); STN/EGSS/London Stansted; MAD/LEMD/Madrid/Europe/Madrid; BCN/LEBL/Barcelona; AMS/EHAM/Amsterdam/Europe/Amsterdam; MUC/EDDM/Munich/Europe/Berlin; ZRH/LSZH/Zurich; DOH/OTHH/Doha/Asia/Qatar; SIN/WSSS/Singapore/Asia/Singapore; HKG/VHHH/Hong Kong/Asia/Hong_Kong; DXB/OMDB/Dubai/Asia/Dubai; YYZ/CYYZ/Toronto/America/Toronto. Each also ships its city row (`cit_`).

**6.3 `cabin_classes`**: `economy` ("Economy Basic" marketing name example), `premium_economy`, `business` ("Business" in the change example), `first`. Source: Offers schema `cabin_class` + cabin object.

**6.4 `passenger_types`**: `adult`, `child`, `infant_without_seat` (order passenger example), plus search-time `{age}` for under-18s.

**6.5 `order_types`**: `instant` (pay + ticket at creation), `hold` (deferred ticketing; `awaiting_payment`).

**6.6 `order_available_actions`**: `cancel` ("You can cancel the order"), `change` ("You can change the order"). Only these two are documented for orders.

**6.7 `airline_initiated_change_actions`**: `accept`, `cancel`, `change` (the three resolution verbs) and `update` ("means that you can use the update endpoint for an Airline-Initiated Change") — plus `action_taken` values `accepted`/`cancelled`/`changed`.

**6.8 `document_types`** (IATA-grounded: Resolution 722 e-ticket, Resolution 725 EMD — https://support.travelport.com/webhelp/smartpoint1g1v/Content/Air/EMD/EMD.htm):
| type | meaning | source |
|---|---|---|
| `electronic_ticket` | e-ticket issued per passenger (13-digit number) | Duffel Orders examples |
| `electronic_miscellaneous_document_associated` | EMD-A: flight-associated ancillary (bags, seats) | adding-extra-bags guide |
| `electronic_miscellaneous_document_standalone` | EMD-S: non-flight services (change fees, lounge) | Travelport EMD reference |

**6.9 `refund_to`** (7 documented values): `arc_bsp_cash`, `balance`, `card`, `voucher`, `awaiting_payment`, `airline_credits`, `original_form_of_payment`.

**6.10 `payment_types`**: `balance` (managed content), `arc_bsp_cash` (IATA agent using own airline relationships), `card`, `airline_credit` (credit as a payment method).

**6.11 `baggage_types`**: `checked` (allowance example `{type:"checked",quantity:1}`), `carry_on`.

**6.12 `available_service_types`**: `baggage` (supported: true — "The only available service currently supported is baggages"), with rows reserved for future types per the guide ("you'll be able to rely on the same flow but apply it to other available service types").

**6.13 `deadline_categories`** (with basis field, offset, and the documented consequence):
`offer_expiry` (offer.created_at, +30 min, offer unusable); `price_guarantee` (order.created_at, +48 h default, price may change); `payment_required_by` (order.created_at, +7 d default, space released); `order_change_offer_expiry` (`oco_.created_at`, +72 h, re-search); `order_change_confirmation` (`oce_.created_at`, +`expires_at`, re-quote/stale); `order_cancellation_quote_expiry` (`ore_.created_at`, +24 h, re-quote); `airline_initiated_change_response` (`aic_.created_at`, +72 h, unresolved change); `airline_credit_expiry` (credit issuance, +12 months, value lost).

**6.14 `error_codes`** (12+ rows, with the documented `code` strings and the desk's HTTP status):
`offer_no_longer_available` 422 (offer expired or already booked — documented on upsell-offers); `unsupported_action` 422 (airline/source doesn't support the action); `order_cancellation_stale` 409 (confirm only the most recent quote); `price_changed` 422 (hold payment with an out-of-date price); `schedule_changed` 422 (itinerary changed between booking and payment); `airline_error` 422; `order_not_found` 404; `offer_request_not_found` 404; `change_offer_not_found` 404; `order_not_changeable` 409; `order_not_cancellable` 409; `payment_deadline_passed` 409; `action_not_available` 409; `validation_error` 400; `invalid_filter` 400.

**6.15 `identity_document_types`**: `passport`, `tax_id`, `known_traveler_number`, `passenger_redress_number` (verbatim from the Offers schema `supported_passenger_identity_document_types`).

**6.16 `fare_types`**: `contract_bulk` (documented in the offer passenger example); plus rows marked airline-specific.

**6.17 `emd_types`**: `EMD-A` (associated — ASVC SSR, e.g. seats/bags, linked to the ET coupon), `EMD-S` (standalone — SVC segment, e.g. change fees, group deposits, lounge access), each with `rfic_required: true` and the "all coupons in an EMD must have the same RFIC" rule (Travelport).

**6.18 `aircraft_equipment`**: `380`/Airbus Industries A380, `773`/Boeing 777-300, `320`, `321`, `738`, `789`, `359`, `77W`, `E90` (verbatim `arc_` examples plus common IATA equipment codes).

## 7. Response Examples

Error envelope for all refusals (desk-normalised, carrying Duffel's documented `code` strings):
```json
{"error": {"code": 422, "type": "OFFER_EXPIRED",
  "duffel_code": "offer_no_longer_available",
  "message": "Offer off_00009htYpSCXrwaB9DnUm0 expired at 2026-06-01T09:42:14.545Z and can no longer be used to create an order.",
  "source": "https://duffel.com/docs/api/offers", "details": {"offer_id": "off_00009htYpSCXrwaB9DnUm0", "expires_at": "2026-06-01T09:42:14.545Z"}}}
```

### 7.1 `get_desk_profile`
```json
{"organization_name": "Northwind Travel Ltd.", "duffel_version": "v2", "iata_agency_number": null,
 "billing_currency": "GBP", "balance_amount": "50000.00", "balance_currency": "GBP",
 "test_mode": true, "default_cabin_class": "economy",
 "allowed_payment_types": ["balance", "card", "arc_bsp_cash"],
 "policy_windows": {"offer_expiry_minutes": 30, "order_change_offer_expiry_hours": 72,
   "order_cancellation_quote_expiry_hours": 24, "airline_initiated_change_response_hours": 72,
   "max_airline_credit_validity_months": 12, "hold_payment_default_days": 7,
   "price_guarantee_default_hours": 48},
 "today": "2026-06-01"}
```

### 7.2 `get_reference_data` (table=deadline_categories)
```json
{"table": "deadline_categories", "total_results": 8, "items": [
 {"category": "payment_required_by", "basis_field": "order.created_at", "offset": "+7 days",
  "consequence": "airline releases the space; awaiting_payment set to false; a new order is required",
  "source": "https://duffel.com/docs/guides/holding-flights-and-paying-later"},
 {"category": "airline_initiated_change_response", "basis_field": "aic_.created_at", "offset": "+72 hours",
  "consequence": "compliance violation AIRLINE_INITIATED_CHANGE_UNRESOLVED",
  "source": "https://duffel.com/docs/api/airline-initiated-changes"}]}
```

### 7.3 `search_places`
```json
{"places": [
 {"id": "arp_lhr_gb", "type": "airport", "iata_code": "LHR", "iata_city_code": "LON",
  "iata_country_code": "GB", "icao_code": "EGLL", "name": "Heathrow", "city_name": "London",
  "time_zone": "Europe/London", "latitude": 64.068865, "longitude": -141.951519},
 {"id": "cit_lon_gb", "type": "city", "iata_code": "LON", "iata_country_code": "GB",
  "name": "London",
  "airports": [{"id": "arp_lhr_gb", "iata_code": "LHR", "icao_code": "EGLL", "name": "Heathrow", "time_zone": "Europe/London"},
               {"id": "arp_lgw_gb", "iata_code": "LGW", "icao_code": "EGKK", "name": "Gatwick", "time_zone": "Europe/London"}]}]}
```

### 7.4 `create_offer_request` (offer summaries; verbatim-shaped)
```json
{"data": {"id": "orq_00009htyDGjIfajdNBZRlw", "created_at": "2026-06-01T09:12:14.545Z", "live_mode": true,
  "cabin_class": "business",
  "slices": [{"origin": "NYC", "destination": "ATL", "departure_date": "2026-06-11"},
             {"origin": "ATL", "destination": "NYC", "departure_date": "2026-06-18"}],
  "passengers": [{"id": "pas_00009hj8USM7Ncg31cBCL", "type": "adult"},
                 {"id": "pas_00009hj8USM7Ncg31cBCM", "type": "adult"},
                 {"id": "pas_00009hj8USM7Ncg31cBCN", "age": 1}],
  "offers": [
    {"id": "off_00009htYpSCXrwaB9DnUm0", "expires_at": "2026-06-01T09:42:14.545Z",
     "total_amount": "45.00", "total_currency": "GBP", "base_amount": "30.20", "tax_amount": "40.80",
     "owner": {"id": "arl_00001876aqC8c5umZmrRds", "name": "British Airways", "iata_code": "BA"},
     "slices": [{"id": "sli_00009htYpSCXrwaB9Dn123", "duration": "PT02H26M", "fare_brand_name": "Basic",
       "segments": [{"id": "seg_00009htYpSCXrwaB9Dn456", "marketing_carrier_flight_number": "1234",
         "operating_carrier_flight_number": "4321", "departing_at": "2026-06-11T16:38:02",
         "arriving_at": "2026-06-11T19:04:02", "duration": "PT02H26M", "distance": "424.2",
         "origin": {"id": "arp_lhr_gb", "iata_code": "LHR", "icao_code": "EGLL", "name": "Heathrow"},
         "destination": {"id": "arp_jfk_us", "iata_code": "JFK", "icao_code": "KJFK", "name": "John F. Kennedy International Airport"},
         "aircraft": {"id": "arc_00009UhD4ongolulWd91Ky", "name": "Airbus Industries A380", "iata_code": "380"}}]}]}]}}
```

### 7.5 `get_offer` (return_available_services=true; key fields, verbatim values)
```json
{"data": {"id": "off_00009htYpSCXrwaB9DnUm0", "created_at": "2026-06-01T09:12:14.545Z",
 "updated_at": "2026-06-01T09:12:14.545Z", "expires_at": "2026-06-01T09:42:14.545Z",
 "total_amount": "45.00", "total_currency": "GBP", "base_amount": "30.20", "base_currency": "GBP",
 "tax_amount": "40.80", "tax_currency": "GBP", "total_emissions_kg": "460",
 "tax_breakdown": [{"code": "GB", "amount": "26.00", "currency": "GBP", "carrier_imposed": false,
   "description": "UK Air Passenger Duty, an excise duty charged on each passenger departing from a UK airport, banded by distance and cabin."}],
 "conditions": {"refund_before_departure": {"allowed": true, "penalty_amount": "100.00", "penalty_currency": "GBP"},
                "change_before_departure": {"allowed": true, "penalty_amount": "100.00", "penalty_currency": "GBP"}},
 "payment_requirements": {"requires_instant_payment": false,
   "price_guarantee_expires_at": "2026-06-03T23:59:59Z", "payment_required_by": "2026-06-20T23:59:59Z"},
 "passenger_identity_documents_required": false,
 "supported_passenger_identity_document_types": ["passport"],
 "supported_loyalty_programmes": ["AF", "KL", "DL"],
 "partial": false, "live_mode": true,
 "available_airline_credit_ids": ["acd_00009htYpSCXrwaB9DnUm1"],
 "slices": [{"id": "sli_00009htYpSCXrwaB9Dn123", "fare_brand_name": "Basic", "ngs_shelf": 1,
   "conditions": {"priority_check_in": "true", "priority_boarding": "true", "advance_seat_selection": "true",
     "change_before_departure": {"allowed": true, "penalty_amount": "100.00", "penalty_currency": "GBP"}},
   "comparison_key": "BmlZDw==",
   "passengers": [{"passenger_id": "passenger_0", "fare_basis_code": "OXZ0RO", "cabin_class": "economy",
     "cabin_class_marketing_name": "Economy Basic",
     "cabin": {"name": "economy", "marketing_name": "Economy Basic",
       "amenities": {"wifi": {"available": "true", "cost": "free"}, "seat": {"type": "standard", "pitch": "32", "legroom": "standard"}}},
     "baggages": [{"type": "checked", "quantity": 1}]}]}],
 "passengers": [{"id": "pas_00009hj8USM7Ncg31cBCL", "type": "adult", "given_name": "Amelia",
   "family_name": "Earhart", "age": 14, "fare_type": "contract_bulk",
   "loyalty_programme_accounts": [{"airline_iata_code": "BA", "account_number": "12901014"}]}],
 "available_services": [{"id": "ase_00009UhD4ongolulWd9123", "type": "baggage", "total_amount": "15.00",
   "total_currency": "GBP", "maximum_quantity": 1,
   "segment_ids": ["seg_00009hj8USM7Ncg31cB456"], "passenger_ids": ["pas_00009hj8USM7Ncg31cBCLL"]}],
 "owner": {"id": "arl_00001876aqC8c5umZmrRds", "name": "British Airways", "iata_code": "BA"}}}
```

### 7.6 `price_offer` (surcharge + services folded into the total)
```json
{"data": {"id": "off_00009htYpSCXrwaB9DnUm0", "total_amount": "60.00", "total_currency": "GBP",
 "intended_payment_methods": [{"type": "card", "currency": "GBP", "amount": "60.00", "surcharge_amount": "0.00"}],
 "intended_services": [{"id": "ase_00009UhD4ongolulWd9123", "quantity": 1}],
 "payment_requirements": {"requires_instant_payment": true, "price_guarantee_expires_at": "2026-06-01T10:12:14Z",
   "payment_required_by": "2026-06-01T10:12:14Z"}}}
```

### 7.7 `create_order` — instant (verbatim-shaped, documents issued)
```json
{"data": {"id": "ord_0000A8L6Pqy4nZVh0nPdK4", "type": "instant", "booking_reference": "CKNG4U",
 "owner": {"id": "arl_00009VME7D6ivUu8dn35WK", "name": "Duffel Airways", "iata_code": "ZZ"},
 "created_at": "2026-06-01T09:40:25.456538Z", "live_mode": false,
 "base_amount": "6336.44", "base_currency": "GBP", "tax_amount": "1140.56", "tax_currency": "GBP",
 "total_amount": "7477.00", "total_currency": "GBP",
 "available_actions": ["change"],
 "conditions": {"refund_before_departure": {"allowed": false, "penalty_amount": null, "penalty_currency": null},
                "change_before_departure": {"allowed": false, "penalty_amount": null, "penalty_currency": null}},
 "payment_status": {"awaiting_payment": false, "payment_required_by": null, "price_guarantee_expires_at": null},
 "documents": [{"unique_identifier": "123-1230984567", "type": "electronic_ticket"},
               {"unique_identifier": "123-1230984568", "type": "electronic_ticket"},
               {"unique_identifier": "125-9988776655", "type": "electronic_miscellaneous_document_associated"}],
 "services": [{"id": "ase_00009UhD4ongolulWd9123", "type": "baggage", "quantity": 2,
   "total_amount": "30.00", "total_currency": "GBP",
   "segment_ids": ["seg_00009hj8USM7Ncg31cB456"], "passenger_ids": ["pas_00009hj8USM7Ncg31cBCLL"]}],
 "passengers": [{"id": "pas_0000A8L6LYhCn9xjBRTP60", "type": "adult", "title": "mr", "given_name": "Tony",
   "family_name": "Stark", "born_on": "1980-07-24", "gender": "m",
   "infant_passenger_id": "pas_0000A8L6LYhCn9xjBRTP62"}],
 "metadata": {"payment_intent_id": "pit_00009htYpSCXrwaB9DnUm2"}, "cancelled_at": null}}
```

### 7.8 `create_order` — hold (deferred ticketing; no payments supplied)
```json
{"data": {"id": "ord_00009hthhsUZ8W4LxQgkjo", "type": "hold", "booking_reference": "RZPNX8",
 "owner": {"id": "arl_0000AA0000000000000001", "name": "American Airlines", "iata_code": "AA"},
 "created_at": "2026-06-01T09:45:00.000Z",
 "total_amount": "220.00", "total_currency": "GBP",
 "available_actions": ["cancel", "change"],
 "documents": [],
 "payment_status": {"awaiting_payment": true, "price_guarantee_expires_at": "2026-06-03T23:59:59Z",
   "payment_required_by": "2026-06-20T23:59:59Z"},
 "deadlines_created": [
   {"deadline_id": "DDL-00001", "category": "payment_required_by", "due_at": "2026-06-20T23:59:59Z",
    "hours_remaining": 464.0, "status": "upcoming",
    "source": "https://duffel.com/docs/guides/holding-flights-and-paying-later"}]}}
```

### 7.9 `list_orders` (dated inventory rows)
```json
{"meta": {"limit": 50, "after": null}, "data": [
 {"id": "ord_00009hthhsUZ8W4LxQgkjo", "booking_reference": "RZPNX8", "type": "hold",
  "owner": {"name": "American Airlines", "iata_code": "AA"},
  "total_amount": "220.00", "total_currency": "GBP", "awaiting_payment": true,
  "available_actions": ["cancel", "change"], "documents_count": 0,
  "next_due": {"category": "payment_required_by", "due_at": "2026-06-20T23:59:59Z",
    "hours_remaining": 464.0, "is_overdue": false}},
 {"id": "ord_0000A8L6Pqy4nZVh0nPdK4", "booking_reference": "CKNG4U", "type": "instant",
  "owner": {"name": "Duffel Airways", "iata_code": "ZZ"},
  "total_amount": "7477.00", "total_currency": "GBP", "awaiting_payment": false,
  "available_actions": ["change"], "documents_count": 3, "requires_action": true,
  "next_due": {"category": "airline_initiated_change_response", "due_at": "2026-06-04T08:12:14Z",
    "hours_remaining": 71.2, "is_overdue": false}}]}
```

### 7.10 `create_order_payment` (hold → ticketed)
```json
{"data": {"payment": {"type": "balance", "amount": "220.00", "currency": "GBP",
   "created_at": "2026-06-02T11:00:00.000Z"},
 "order": {"id": "ord_00009hthhsUZ8W4LxQgkjo", "type": "hold", "booking_reference": "RZPNX8",
  "payment_status": {"price_guarantee_expires_at": "2026-06-03T23:59:59Z",
    "payment_required_by": "2026-06-20T23:59:59Z", "awaiting_payment": false},
  "documents": [{"unique_identifier": "123-1230984567", "type": "electronic_ticket"}]}},
 "errors": null}
```
Refusals (documented):
```json
{"error": {"code": 422, "type": "PRICE_CHANGED", "duffel_code": "price_changed",
  "message": "The order price is now 245.00 GBP; retrieve the order for the latest price before paying.",
  "details": {"order_id": "ord_00009hthhsUZ8W4LxQgkjo", "submitted_amount": "220.00", "current_amount": "245.00"}}}
{"error": {"code": 422, "type": "SCHEDULE_CHANGED", "duffel_code": "schedule_changed",
  "message": "The airline changed the itinerary between order creation and payment; resolve the airline-initiated change before paying.",
  "details": {"order_id": "ord_00009hthhsUZ8W4LxQgkjo", "airline_initiated_change_id": "aic_00001876aqC8c5umZmrRds"}}}
```

### 7.11 `create_order_change_request`
```json
{"data": {"id": "ocr_0000A8LBrykRxt3J1MGlcG", "order_id": "ord_0000A8L6Pqy4nZVh0nPdK4",
 "created_at": "2026-06-01T10:41:31.954687Z", "updated_at": "2026-06-01T10:41:31.954687Z", "live_mode": false,
 "slices": {"remove": [{"slice_id": "sli_0000A8L6Pqy4nZVh0nPdK6"}],
            "add": [{"origin": "ATL", "destination": "SWF", "departure_date": "2026-06-24", "cabin_class": "business"}]},
 "order_change_offers": [
   {"id": "oco_0000A8LBrynHnLJxA9b22K", "created_at": "2026-06-01T10:41:31.970983Z",
    "expires_at": "2026-06-04T10:41:31Z", "order_change_id": null, "live_mode": false,
    "refund_to": "original_form_of_payment",
    "penalty_total_amount": "25.00", "penalty_total_currency": "GBP",
    "change_total_amount": "50.00", "change_total_currency": "GBP",
    "new_total_amount": "25.00", "new_total_currency": "GBP",
    "slices": {"remove": [{"segments": [{"id": "seg_0000A8L6LZGIgg2EwHtQna", "marketing_carrier_flight_number": "9303",
        "departing_at": "2026-06-18T23:00:00", "arriving_at": "2026-06-19T01:23:00",
        "origin": {"id": "arp_atl_us", "iata_code": "ATL"}, "destination": {"id": "arp_swf_us", "iata_code": "SWF"}}]}],
      "add": [{"segments": [{"id": "seg_0000A8LBrymDrITD6r6BNY", "marketing_carrier_flight_number": "5901",
        "departing_at": "2026-06-24T23:00:00", "arriving_at": "2026-06-25T01:23:00"}]}]}}]}}
```

### 7.12 `get_order_change_request` (verbatim `order_change_offer` field set from the API reference)
```json
{"data": {"id": "ocr_0000A3bQP9RLVfNUcdpLpw", "order_id": "ord_0000A3bQ8FJIQoEfuC07n6",
 "created_at": "2026-06-01T10:12:14.545Z", "updated_at": "2026-06-01T10:12:14.545Z",
 "slices": {"remove": [{"slice_id": "xxx_00009hthhsUZ8W4LxQgkjo"}],
            "add": [{"origin": "LHR", "destination": "JFK", "departure_date": "2026-06-24", "cabin_class": "economy"}]},
 "order_change_offers": [{"id": "oco_0000A3vUda8dKRtUSQPSXw", "live_mode": false,
   "created_at": "2026-06-01T10:12:14.545Z", "expires_at": "2026-06-04T10:42:14.545Z",
   "order_change_id": "oce_0000A4QasEUIjJ6jHKfhHU",
   "penalty_total_amount": "10.50", "penalty_total_currency": "GBP",
   "change_total_amount": "90.80", "change_total_currency": "GBP",
   "new_total_amount": "35.50", "new_total_currency": "GBP",
   "refund_to": "original_form_of_payment",
   "conditions": {"refund_before_departure": {"allowed": true, "penalty_amount": "100.00", "penalty_currency": "GBP"},
                  "change_before_departure": {"allowed": true, "penalty_amount": "100.00", "penalty_currency": "GBP"}},
   "private_fares": [{"type": "corporate", "tracking_reference": "ABN:2345678", "tour_code": "578DFL", "corporate_code": "FLX53"}]}]}}
```

### 7.13 `create_order_change` (pending — `confirmed_at` null)
```json
{"data": {"id": "oce_0000A8LNLgZVCzBypYW5mC", "order_id": "ord_0000A8L6Pqy4nZVh0nPdK4",
 "created_at": "2026-06-01T12:50:09.386961Z", "updated_at": "2026-06-01T12:50:09.386961Z",
 "expires_at": "2026-06-04T12:50:09Z", "confirmed_at": null, "live_mode": false,
 "change_total_amount": "50.00", "change_total_currency": "GBP",
 "penalty_total_amount": "25.00", "penalty_total_currency": "GBP",
 "new_total_amount": "25.00", "new_total_currency": "GBP", "refund_to": "original_form_of_payment"}}
```

### 7.14 `confirm_order_change` (`confirmed_at` set)
```json
{"data": {"id": "oce_0000A8LNLgZVCzBypYW5mC", "order_id": "ord_0000A8L6Pqy4nZVh0nPdK4",
 "confirmed_at": "2026-06-01T13:14:25Z", "expires_at": "2026-06-04T12:50:09Z",
 "change_total_amount": "50.00", "change_total_currency": "GBP",
 "penalty_total_amount": "25.00", "penalty_total_currency": "GBP",
 "payment": {"type": "balance", "amount": "50.00", "currency": "GBP"},
 "order": {"id": "ord_0000A8L6Pqy4nZVh0nPdK4", "booking_reference": "CKNG4U",
   "available_actions": ["change"],
   "slices": [{"id": "sli_0000A8L6Pqy4nZVh0nPdK5", "duration": "PT2H23M",
     "segments": [{"id": "seg_0000A8L6LZGIgg2EwHtQnY", "departing_at": "2026-06-11T23:00:00"}]},
     {"id": "sli_0000A8LBrymDrITD6r6BNZ", "duration": "PT2H23M",
     "segments": [{"id": "seg_0000A8LBrymDrITD6r6BNY", "departing_at": "2026-06-24T23:00:00"}]}]}}}
```

### 7.15 `create_order_cancellation` (quote → airline credits)
```json
{"data": {"id": "ore_00009qzZWzjDipIkqpaUAj", "order_id": "ord_0000A8L6Pqy4nZVh0nPdK4",
 "created_at": "2026-06-01T15:48:11.642Z", "confirmed_at": null, "live_mode": false,
 "expires_at": "2026-06-02T15:48:11Z",
 "refund_amount": "90.80", "refund_currency": "GBP", "refund_to": "airline_credits",
 "airline_credits": [{"passenger_id": "pas_00009hj8USM7Ncg31cBCLL", "credit_name": "Duffel Travel Credit",
   "credit_currency": "GBP", "credit_amount": "90.80", "credit_code": null}]}}
```
Non-refundable fare shape (`refund_to: "original_form_of_payment"`, `refund_amount: "0.00"`; hold orders awaiting payment always `0.00`):
```json
{"data": {"id": "ore_00009qzZWzjDipIkqpaUAk", "order_id": "ord_00009hthhsUZ8W4LxQgkjo",
 "refund_amount": "0.00", "refund_currency": "GBP", "refund_to": "awaiting_payment", "airline_credits": []}}
```

### 7.16 `confirm_order_cancellation` (credits receive codes)
```json
{"data": {"id": "ore_00009qzZWzjDipIkqpaUAj", "order_id": "ord_0000A8L6Pqy4nZVh0nPdK4",
 "confirmed_at": "2026-06-01T16:51:43.114803Z", "expires_at": "2026-06-02T15:48:11Z",
 "refund_amount": "90.80", "refund_currency": "GBP", "refund_to": "airline_credits",
 "airline_credits": [{"id": "acd_0000AuiZQIN1qg4B78P79U", "passenger_id": "pas_00009hj8USM7Ncg31cBCLL",
   "credit_name": "Duffel Travel Credit", "credit_currency": "GBP", "credit_amount": "90.80",
   "credit_code": "1234567890123", "status": "issued", "expires_at": "2027-06-01"}],
 "order": {"id": "ord_0000A8L6Pqy4nZVh0nPdK4", "booking_reference": "CKNG4U",
   "cancelled_at": "2026-06-01T16:51:43.114803Z", "available_actions": []}}}
```
Stale-quote refusal (documented code):
```json
{"error": {"code": 409, "type": "ORDER_CANCELLATION_STALE", "duffel_code": "order_cancellation_stale",
  "message": "You can only confirm the most recent order cancellation you have created for this order.",
  "details": {"order_id": "ord_0000A8L6Pqy4nZVh0nPdK4", "latest_order_cancellation_id": "ore_00009qzZWzjDipIkqpaUAm"}}}
```

### 7.17 `list_order_cancellations`
```json
{"meta": {"limit": 50, "after": null}, "data": [
 {"id": "ore_00009qzZWzjDipIkqpaUAj", "order_id": "ord_00009hthhsUZ8W4LxQgkjo", "live_mode": false,
  "refund_to": "arc_bsp_cash", "refund_currency": "GBP", "refund_amount": "90.80",
  "created_at": "2026-04-11T15:48:11.642Z", "expires_at": "2026-04-12T15:48:11Z",
  "confirmed_at": "2026-04-11T16:51:43.114803Z"}]}
```

### 7.18 `list_airline_initiated_changes`
```json
{"meta": {"limit": 50, "after": null}, "data": [
 {"id": "aic_00001876aqC8c5umZmrRds", "order_id": "ord_0000A8L6Pqy4nZVh0nPdK4",
  "created_at": "2026-04-11T15:48:11.642Z", "updated_at": "2026-06-01T10:12:14.545Z",
  "available_actions": ["accept", "cancel", "change"],
  "action_taken": null, "action_taken_at": null, "travel_agent_ticket": null,
  "removed": [{"id": "sli_00009htYpSCXrwaB9Dn123", "origin_type": "airport",
    "origin": {"id": "arp_lhr_gb", "iata_code": "LHR"},
    "destination": {"id": "arp_jfk_us", "iata_code": "JFK"},
    "duration": "PT02H26M", "fare_brand_name": "Basic",
    "segments": [{"id": "seg_00009htYpSCXrwaB9Dn456", "departing_at": "2026-06-13T16:38:02",
      "arriving_at": "2026-06-13T16:38:02", "origin_terminal": "B", "destination_terminal": "5",
      "marketing_carrier_flight_number": "1234", "operating_carrier_flight_number": "4321",
      "passengers": [{"passenger_id": "passenger_0", "cabin_class": "economy",
        "cabin_class_marketing_name": "Economy Basic",
        "seat": {"designator": "14B", "name": "Exit row seat",
          "disclosures": ["Do not seat children in exit row seats",
                          "Do not seat passengers with special needs in exit row seats"]},
        "baggages": [{"type": "checked", "quantity": 1}]}]}]}],
  "added": [{"id": "sli_00009htYpSCXrwaB9Dn124", "origin_type": "airport",
    "segments": [{"id": "seg_00009htYpSCXrwaB9Dn457", "departing_at": "2026-06-13T19:10:02",
      "arriving_at": "2026-06-13T21:36:02"}]}]}]}
```
Unpaid hold order ⇒ temporal rule produces an empty list:
```json
{"meta": {"limit": 50, "after": null}, "data": [],
 "note": "Held orders are not notified of schedule changes until they have been paid (https://duffel.com/docs/guides/holding-flights-and-paying-later)."}
```

### 7.19 `accept_airline_initiated_change`
```json
{"data": {"id": "aic_00001876aqC8c5umZmrRds", "order_id": "ord_0000A8L6Pqy4nZVh0nPdK4",
 "available_actions": ["cancel", "change"], "action_taken": "accepted",
 "action_taken_at": "2026-06-01T10:12:14.545Z",
 "updated_at": "2026-06-01T10:12:14.545Z",
 "added": [{"id": "sli_00009htYpSCXrwaB9Dn124",
   "segments": [{"id": "seg_00009htYpSCXrwaB9Dn457", "departing_at": "2026-06-13T19:10:02"}]}],
 "order": {"id": "ord_0000A8L6Pqy4nZVh0nPdK4", "booking_reference": "CKNG4U",
   "documents": [{"unique_identifier": "123-1230984567", "type": "electronic_ticket"}]}}}
```

### 7.20 `list_airline_credits`
```json
{"data": [
 {"id": "acd_0000AuiZQIN1qg4B78P79U", "passenger_id": "pas_00009hj8USM7Ncg31cBCLL",
  "credit_name": "Duffel Travel Credit", "credit_amount": "90.80", "credit_currency": "GBP",
  "credit_code": "1234567890123", "status": "issued", "expires_at": "2027-06-01",
  "order_id": "ord_0000A8L6Pqy4nZVh0nPdK4", "order_cancellation_id": "ore_00009qzZWzjDipIkqpaUAj"},
 {"id": "acd_0000AuiZQIN1qg4B78P79V", "passenger_id": "pas_00009hj8USM7Ncg31cBCLM",
  "credit_name": "Duffel Travel Credit", "credit_amount": "90.80", "credit_currency": "GBP",
  "credit_code": null, "status": "pending", "expires_at": null,
  "order_id": "ord_00009hthhsUZ8W4LxQgkjo", "order_cancellation_id": "ore_00009qzZWzjDipIkqpaUAk"}]}
```

### 7.21 `list_deadlines`
```json
{"as_of": "2026-06-01", "deadlines": [
 {"deadline_id": "DDL-00001", "order_id": "ord_00009hthhsUZ8W4LxQgkjo", "category": "payment_required_by",
  "obligation": "Pay hold order before the airline releases the space",
  "basis_field": "payment_status.payment_required_by", "basis_at": "2026-06-20T23:59:59Z",
  "due_at": "2026-06-20T23:59:59Z", "hours_remaining": 464.0, "status": "upcoming",
  "entity_ref": "ord_00009hthhsUZ8W4LxQgkjo",
  "source": "https://duffel.com/docs/guides/holding-flights-and-paying-later"},
 {"deadline_id": "DDL-00002", "order_id": "ord_0000A8L6Pqy4nZVh0nPdK4",
  "category": "order_cancellation_quote_expiry", "obligation": "Confirm or discard cancellation quote",
  "basis_at": "2026-06-01T15:48:11.642Z", "due_at": "2026-06-02T15:48:11Z",
  "hours_remaining": 12.4, "status": "due_soon", "entity_ref": "ore_00009qzZWzjDipIkqpaUAj",
  "source": "https://duffel.com/docs/guides/cancelling-an-order"},
 {"deadline_id": "DDL-00003", "order_id": "ord_0000A8L6Pqy4nZVh0nPdK4",
  "category": "airline_initiated_change_response", "obligation": "Accept or resolve airline schedule change",
  "basis_at": "2026-06-01T10:12:14.545Z", "due_at": "2026-06-04T10:12:14.545Z",
  "hours_remaining": 70.2, "status": "upcoming", "entity_ref": "aic_00001876aqC8c5umZmrRds",
  "source": "https://duffel.com/docs/api/airline-initiated-changes"}]}
```

### 7.22 `check_order_compliance`
```json
{"as_of": "2026-06-01", "scope": {"order_id": "ord_00009hthhsUZ8W4LxQgkjo"},
 "violations": [
  {"code": "HOLD_ORDER_UNPAID_PAST_DEADLINE",
   "message": "Hold order ord_00009hthhsUZ8W4LxQgkjo passed payment_required_by 2026-06-20T23:59:59Z without payment; the airline has released the space and awaiting_payment is now false.",
   "regulation_or_source": "https://duffel.com/docs/guides/holding-flights-and-paying-later",
   "entity_ref": "ord_00009hthhsUZ8W4LxQgkjo"},
  {"code": "MISSING_TICKET_DOCUMENT",
   "message": "Paid order ord_0000A8L6Pqy4nZVh0nPdK4 has no document of type electronic_ticket.",
   "regulation_or_source": "https://duffel.com/docs/guides/holding-flights-and-paying-later",
   "entity_ref": "ord_0000A8L6Pqy4nZVh0nPdK4"}],
 "warnings": [
  {"code": "DUPLICATE_CANCELLATION_QUOTE",
   "message": "Two unconfirmed cancellation quotes exist for ord_0000A8L6Pqy4nZVh0nPdK4; only the most recent can be confirmed (order_cancellation_stale).",
   "regulation_or_source": "https://duffel.com/docs/api/order-cancellations",
   "entity_ref": "ore_00009qzZWzjDipIkqpaUAm"},
  {"code": "AIRLINE_CREDIT_EXPIRING",
   "message": "Airline credit acd_0000AuiZQIN1qg4B78P79U (code 1234567890123, 90.80 GBP) expires 2027-06-01 and has not been redeemed.",
   "regulation_or_source": "https://duffel.com/docs/api/airline-credits",
   "entity_ref": "acd_0000AuiZQIN1qg4B78P79U"},
  {"code": "POST_DEPARTURE_SERVICING_WINDOW_CLOSED",
   "message": "voluntary change/refund conditions no longer apply: a flight in ord_0000A8L6Pqy4nZVh0nPdK4 has departed (2026-06-11T23:00:00).",
   "regulation_or_source": "https://duffel.com/docs/guides/displaying-offer-and-order-conditions",
   "entity_ref": "sli_0000A8L6Pqy4nZVh0nPdK5"}]}
```