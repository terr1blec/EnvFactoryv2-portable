# FlightBooking — Amadeus-Inspired Flight Booking Environment

## 1. Direction

A flight booking environment that faithfully reproduces the Amadeus Self-Service flight booking API's core workflow (search, price, book, manage, cancel). This fills the gap of an uncovered **travel** domain and provides a natural counterpart and adjacent system to StripePayments (payments are part of the booking lifecycle) and to GitHubIssues/TMDB (booking has state machines, audit trails, and reference data lookups).

## 2. Overview

The environment lets an agent act as an online travel agency or booking platform. It manages the full lifecycle of flight reservations: searching for available flight offers, confirming live pricing, creating bookings (flight orders) with traveler details, retrieving existing orders, and canceling unticketed orders. Core resources are **FlightOffer** (a search result with schedule, fare, and availability), **FlightOrder** (a confirmed booking with PNR/reference), **Traveler** (passenger info attached to an order), **Airport** (reference data), and **Airline** (reference data). Offers are ephemeral and have a `lastTicketingDate` deadline; orders move through a state machine (CREATED → CONFIRMED → TICKETED / CANCELLED). A hidden price-change mechanic means offers can reprice between search and booking, forcing the agent to use the price-confirmation step.

**Sources:** Amadeus Flight Offers Search API [1], Flight Offers Price API [2], Flight Create Orders API [3], Flight Order Management API [4], Airport & City Search API [5], Airline Code Lookup API [6].

## 3. Entities

### 3.1 Airport
**Purpose:** Reference data for airports used as origin/destination in flight searches and segments.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `iata_code` | string | Exactly 3 uppercase alphanumeric, unique | — | IATA airport code (e.g., "LHR", "JFK"). Primary identifier. |
| `name` | string | 1–100 chars | — | Full airport name (e.g., "London Heathrow Airport"). |
| `city_name` | string | 1–100 chars | — | City where airport is located (e.g., "London"). |
| `country_code` | string | ISO 3166-1 alpha-2, 2 chars | — | Country code (e.g., "GB", "US"). |
| `latitude` | float | -90.0 to 90.0 | — | Airport latitude in decimal degrees. |
| `longitude` | float | -180.0 to 180.0 | — | Airport longitude in decimal degrees. |
| `timezone_offset` | string | Pattern like "+01:00" | — | UTC offset string. |

**Source:** Amadeus Airport & City Search API response schema [5].

### 3.2 Airline
**Purpose:** Reference data for airlines operating flights.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `iata_code` | string | Exactly 2 uppercase alphanumeric, unique | — | IATA airline designator (e.g., "BA", "AA", "IB"). |
| `name` | string | 1–200 chars | — | Full airline name (e.g., "British Airways"). |
| `icao_code` | string | Exactly 3 uppercase alphanumeric, nullable | null | ICAO three-letter code (e.g., "BAW"). |

**Source:** Amadeus Airline Code Lookup API response [6].

### 3.3 FlightOffer
**Purpose:** A search result representing a bookable flight itinerary with pricing and availability. These are ephemeral: derived from a search and not persisted across sessions unless explicitly priced and booked.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Pattern: `off_` + alphanumeric, auto-generated | — | Unique offer identifier within the session. |
| `source` | string | One of "GDS", "DIRECT" | "GDS" | Source system. |
| `instant_ticketing_required` | boolean | — | false | If true, the offer must be ticketed immediately upon booking. |
| `one_way` | boolean | — | false | Whether the itinerary is one-way (true) or round-trip (false). |
| `last_ticketing_date` | string | ISO 8601 date (YYYY-MM-DD) | — | Deadline by which the offer must be ticketed; after this date the fare is no longer valid. |
| `number_of_bookable_seats` | integer | 0–9 | — | Remaining bookable seats at this fare. Automatically decrements as other offers are booked. Reaches 0 = sold out. |
| `itineraries` | list[Itinerary] | 1–2 items | — | One itinerary for one-way, two for round-trip. |
| `price` | Price | — | — | Total price including base fare, taxes, and fees. |
| `validating_airline_codes` | list[string] | 1–5 items | — | Airline IATA codes that can validate (ticket) this offer. |
| `traveler_pricings` | list[TravelerPricing] | 1–9 items | — | Per-traveler pricing breakdown with fare details by segment. |

**Sub-object: Itinerary**
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `duration` | string | ISO 8601 duration (e.g., "PT3H35M") | — | Total journey duration. |
| `segments` | list[Segment] | 1+ items | — | Individual flight segments. |

**Sub-object: Segment**
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated | — | Segment identifier. |
| `departure` | object | — | — | `{iata_code, terminal (nullable), at (ISO 8601 datetime)}`. |
| `arrival` | object | — | — | `{iata_code, terminal (nullable), at (ISO 8601 datetime)}`. |
| `carrier_code` | string | 2-char IATA airline code | — | Marketing carrier. |
| `number` | string | Flight number | — | e.g., "3150". |
| `aircraft_code` | string | 3-char IATA aircraft type code | — | e.g., "320" for Airbus A320. |
| `operating_carrier_code` | string | 2-char IATA airline code | — | Operating carrier (may differ from marketing). |
| `duration` | string | ISO 8601 duration | — | Segment flight duration. |
| `number_of_stops` | integer | 0+ | 0 | Number of intermediate stops. |
| `blacklisted_in_eu` | boolean | — | false | EU safety blacklist flag. |

**Sub-object: Price**
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `currency` | string | ISO 4217, 3 chars | "EUR" | Currency code. |
| `total` | string | Decimal string | — | Total price including all taxes and fees. |
| `base` | string | Decimal string | — | Base fare before taxes/fees. |
| `fees` | list[Fee] | — | [] | Breakdown of additional fees. |
| `grand_total` | string | Decimal string | — | Grand total amount. |

**Sub-object: TravelerPricing**
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `traveler_id` | string | — | — | References a traveler (1, 2, ...). |
| `fare_option` | string | "STANDARD" | "STANDARD" | Fare option selected. |
| `traveler_type` | string | "ADULT", "CHILD", "SENIOR", "HELD_INFANT", "SEATED_INFANT", "YOUNG", "STUDENT" | "ADULT" | Passenger type. |
| `price` | Price | — | — | Per-traveler price. |
| `fare_details_by_segment` | list | — | — | Per-segment fare details (cabin, fare basis, booking class, included bags). |

**Source:** Amadeus Flight Offers Search API response `flight-offer` object [1].

### 3.4 FlightOrder
**Purpose:** A confirmed booking record, created after pricing and submitting traveler information. This is the persistent entity.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Auto-generated by system, URL-safe base64 pattern | — | Unique flight order ID. |
| `type` | string | Always "flight-order" | "flight-order" | Resource type discriminator. |
| `flight_offers` | list[FlightOffer] | 1+ items | — | The priced flight offers that were booked. |
| `travelers` | list[Traveler] | 1–9 items | — | Traveler information submitted at booking. |
| `associated_records` | list[AssociatedRecord] | 0+ | [] | Booking references from the GDS/airline. |
| `state` | string | One of: "CREATED", "CONFIRMED", "TICKETED", "CANCELLED" | "CREATED" | Current state of the order. |
| `ticketing_agreement` | object | nullable | null | `{option: "DELAY_TO_CANCEL"|"TICKET_IMMEDIATELY", delay: string (e.g., "6D")}`. |
| `queuing_office_id` | string | nullable | null | The Amadeus office ID for queue management. |
| `created_at` | string | ISO 8601 datetime, auto-set | — | Order creation timestamp. |
| `updated_at` | string | ISO 8601 datetime, auto-updated | — | Last modification timestamp. |
| `cancelled_at` | string | ISO 8601 datetime, nullable | null | Cancellation timestamp, set when state becomes CANCELLED. |

**Sub-object: AssociatedRecord**
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `reference` | string | 6-char alphanumeric | — | PNR/booking reference (e.g., "RXGMKL"). |
| `creation_date` | string | ISO 8601 datetime | — | When the PNR was created in the GDS. |
| `origin_system_code` | string | "GDS" | "GDS" | System that created the reference. |
| `flight_offer_id` | string | — | — | References the flight offer within the order. |

**Source:** Amadeus Flight Create Orders API response [3] and Flight Order Management API [4].

### 3.5 Traveler
**Purpose:** Personal and document information for a passenger on a booking.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | "1", "2", etc. | — | Traveler index within the order. |
| `date_of_birth` | string | ISO 8601 date (YYYY-MM-DD) | — | Traveler date of birth. |
| `name` | object | — | — | `{first_name, last_name}`. |
| `gender` | string | "MALE", "FEMALE" | — | Gender. |
| `contact` | object | — | — | `{email_address, phones: [{device_type, country_calling_code, number}]}`. |
| `documents` | list[Document] | 0+ | [] | Travel documents (passport, etc.). |

**Source:** Amadeus Flight Create Orders request body `travelers` array [3].

### 3.6 Location (search result)
**Purpose:** Result from airport/city search for autocomplete lookup.
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | Prefix `A` (airport) or `C` (city) + IATA code | — | e.g., "ALHR", "CLON". |
| `iata_code` | string | 3 uppercase chars | — | IATA location code. |
| `name` | string | — | — | Location name. |
| `subtype` | string | "AIRPORT", "CITY" | — | Location type. |
| `detailed_name` | string | — | — | e.g., "LONDON HEATHROW (LHR) United Kingdom". |

**Source:** Amadeus Airport & City Search API [5].

## 4. Tools

### 4.1 search_flight_offers
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `origin_location_code` | string | — | IATA airport/city code of origin (e.g., "MAD"). Required. |
| `destination_location_code` | string | — | IATA airport/city code of destination (e.g., "ATH"). Required. |
| `departure_date` | string | — | Departure date in YYYY-MM-DD. Required. |
| `return_date` | string | null | Return date for round-trip. If omitted, one-way. |
| `adults` | integer | 1 | Number of adult passengers (1–9). |
| `children` | integer | 0 | Number of children (0–8). |
| `max_results` | integer | 10 | Max flight offers to return (1–50). |
| `currency_code` | string | "EUR" | ISO 4217 currency code. |
| `non_stop` | boolean | false | If true, only return direct flights. |

**Behavior:** Searches the simulated GDS inventory and returns up to `max_results` FlightOffer objects matching the criteria. Each offer includes itineraries, segments, pricing, and traveler pricing breakdown. If origin/destination codes are invalid (not in the airports reference table), returns a 400 error. If no offers match, returns an empty list.

**Return value:** `{ "data": [FlightOffer, ...], "meta": { "count": int } }`

**Errors:** 400 (invalid IATA code, invalid date format, adults + children > 9), 500 (internal error).

**Source:** Amadeus Flight Offers Search API (GET /v2/shopping/flight-offers) [1].

### 4.2 price_flight_offer
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `flight_offer` | FlightOffer | — | The complete FlightOffer object (as returned by search) to confirm pricing for. Required. |
| `include` | string | null | Optional: "detailed-fare-rules" to include fare rules in response. |

**Behavior:** Revalidates the flight offer against live inventory. This is a critical step — the environment simulates a hidden price-check mechanism where the offer's price *may* change from the original search result if:
- 10% chance: the `total` price increases by 5–15% (simulating fare change)
- 5% chance: the offer is no longer bookable (`number_of_bookable_seats` becomes 0)
- Otherwise: the price is confirmed at the original amount

Returns the revalidated FlightOffer with updated price and availability.

**Return value:** `{ "data": { "type": "flight-offers-pricing", "flight_offers": [FlightOffer], "booking_requirements": { "required_documents": ["PASSPORT", "DATE_OF_BIRTH"], ... } } }`

**Errors:** 400 (invalid offer structure, missing type field), 500.

**Source:** Amadeus Flight Offers Price API (POST /v1/shopping/flight-offers/pricing) [2].

### 4.3 create_flight_order
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `flight_offers` | list[FlightOffer] | — | One or more priced flight offers (as returned by price_flight_offer). Required. |
| `travelers` | list[Traveler] | — | Traveler information array. At least one required. Each traveler must have: `id`, `date_of_birth`, `name` (first_name, last_name), `gender`, `contact` (email_address, phones). |
| `ticketing_agreement` | object | null | Optional: `{option: "DELAY_TO_CANCEL", delay: "6D"}` or `{option: "TICKET_IMMEDIATELY"}`. |
| `contacts` | list[Contact] | null | Optional agency contact info. |

**Behavior:** Creates a flight order (booking). Validates that:
- All flight offers have been priced (i.e., have valid price structure with `grand_total`)
- All required traveler fields are provided
- `number_of_bookable_seats` on each offer > 0 (can't book sold-out offers)
- The current date is before `last_ticketing_date` (can't book expired offers)

Upon success:
- Creates a FlightOrder with state = "CREATED"
- Generates 1–2 AssociatedRecord entries with 6-char alphanumeric PNR references
- Decrements `number_of_bookable_seats` on the source offers to prevent double-booking
- Sets `created_at` and `updated_at`

**Return value:** FlightOrder object (state = "CREATED").

**Errors:** 400 (missing required fields, expired offer, sold-out offer), 422 (traveler data validation).

**Source:** Amadeus Flight Create Orders API (POST /v1/booking/flight-orders) [3].

### 4.4 get_flight_order
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `flight_order_id` | string | — | The ID of the flight order to retrieve. Required. |

**Behavior:** Retrieves a FlightOrder by its ID, including current state and associated records.

**Return value:** FlightOrder object.

**Errors:** 404 (order not found).

**Source:** Amadeus Flight Order Management API (GET /v1/booking/flight-orders/{id}) [4].

### 4.5 cancel_flight_order
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `flight_order_id` | string | — | The ID of the flight order to cancel. Required. |

**Behavior:** Cancels an unticketed flight order. Precondition: order state must be "CREATED" or "CONFIRMED". If the order is already "TICKETED", cancellation is not allowed (the environment does not process ticket refunds). If already "CANCELLED", returns 400.

Upon success: sets state to "CANCELLED", sets `cancelled_at`, updates `updated_at`.

**Return value:** `{ "status": "CANCELLED", "flight_order_id": "..." }` (HTTP 200).

**Errors:** 400 (order is ticketed, already cancelled, or not found), 404 (order not found).

**Source:** Amadeus Flight Order Management API (DELETE /v1/booking/flight-orders/{id}) [4].

### 4.6 search_airports
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `keyword` | string | — | Search keyword (min 2 chars). Required. |
| `max_results` | integer | 10 | Max results (1–20). |

**Behavior:** Searches the airports reference data for matches by IATA code, city name, or airport name (case-insensitive prefix match).

**Return value:** `{ "data": [Location, ...] }` where each Location has `id`, `iata_code`, `name`, `subtype`, `detailed_name`.

**Errors:** 400 (keyword too short).

**Source:** Amadeus Airport & City Search API (GET /v1/reference-data/locations) [5].

### 4.7 lookup_airline
**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `airline_codes` | string | — | Comma-separated IATA airline codes (e.g., "BA,AA,IB"). Required. |

**Behavior:** Returns airline name and ICAO code for each provided IATA code.

**Return value:** `{ "data": [Airline, ...] }`.

**Errors:** 400 (invalid code format).

**Source:** Amadeus Airline Code Lookup API (GET /v1/reference-data/airlines) [6].

## 5. State & Rules

### 5.1 FlightOrder State Machine

```
                  ┌──────────┐
                  │  CREATED │ (booking confirmed, not ticketed)
                  └────┬─────┘
                       │
              ┌────────┴────────┐
              ▼                 ▼
        ┌──────────┐     ┌───────────┐
        │CONFIRMED │     │ CANCELLED │ (via cancel_flight_order)
        └────┬─────┘     └───────────┘
             ▼
        ┌──────────┐
        │ TICKETED │ (simulated: after ticketing deadline passes, or via an internal auto-ticketing rule)
        └──────────┘
```

- **CREATED → CANCELLED**: Allowed via `cancel_flight_order`.
- **CREATED → CONFIRMED**: Automatically after a configurable delay (simulating ticketing processing), or if `ticketing_agreement.option` is `"DELAY_TO_CANCEL"`, the order stays CREATED until the delay expires.
- **CONFIRMED → TICKETED**: Auto-transition after ticketing is processed (simulated after a configurable number of tool calls or time).
- **CONFIRMED → CANCELLED**: Allowed via `cancel_flight_order` if not yet ticketed.
- **TICKETED**: Terminal state. Cannot be cancelled via the API (in real Amadeus, ticket refunds require the consolidator [4]).

### 5.2 Cross-Entity Rules

1. **Offer Expiration**: A FlightOffer cannot be booked if the current simulated date is past its `last_ticketing_date`. Attempting to create an order with an expired offer returns 400.

2. **Seat Inventory**: Each offer has `number_of_bookable_seats` which decrements by the number of travelers each time a booking is made. Once it reaches 0, the offer is sold out and cannot be used for further bookings. This is enforced globally — if two agents try to book the same offer, the second will get an error if seats ran out.

3. **Price Revalidation Rule**: `create_flight_order` requires that `price_flight_offer` was called on the offer first. The order creation checks that the offer has the pricing structure (specifically `grand_total`). If an agent tries to book directly from `search_flight_offers` without pricing, it fails with error 400: "Offer must be priced before booking."

4. **Price Change Simulation**: `price_flight_offer` has a hidden 10% probability of returning a higher price than the original search result, and a 5% probability of reporting the offer as no longer available. The agent must handle this by either accepting the new price or re-searching.

5. **Traveler Capacity**: A single FlightOrder can contain 1–9 travelers. If the `adults` + `children` count from the original search doesn't match the number of traveler entries in the order creation request, a warning is returned (but the booking still proceeds).

### 5.3 Temporal Rules

1. **Offer Last Ticketing Date**: After `last_ticketing_date` (set at search time, typically 1–7 days from departure), the offer is invalid and cannot be booked.

2. **Ticketing Deadline**: Orders created with `ticketing_agreement = {option: "DELAY_TO_CANCEL", delay: "6D"}` have 6 days to be ticketed before auto-cancellation. In the environment, this is simulated as: after 5 subsequent tool calls, if the order is still CREATED, the environment auto-cancels it.

3. **Search Result Freshness**: Searches are stateless — each call to `search_flight_offers` generates fresh offers from the simulated inventory with current availability.

## 6. Reference Data

### 6.1 Airports Table (pre-seeded, ~20 entries)

| IATA Code | Name | City | Country | Lat | Lon | TZ Offset |
|---|---|---|---|---|---|---|
| MAD | Adolfo Suárez Madrid–Barajas Airport | Madrid | ES | 40.4936 | -3.5668 | +01:00 |
| BCN | Barcelona–El Prat Airport | Barcelona | ES | 41.2971 | 2.0785 | +01:00 |
| LHR | London Heathrow Airport | London | GB | 51.4700 | -0.4543 | +00:00 |
| CDG | Charles de Gaulle International Airport | Paris | FR | 49.0097 | 2.5479 | +01:00 |
| FRA | Frankfurt am Main Airport | Frankfurt | DE | 50.0333 | 8.5706 | +01:00 |
| AMS | Amsterdam Airport Schiphol | Amsterdam | NL | 52.3086 | 4.7639 | +01:00 |
| FCO | Leonardo da Vinci–Fiumicino Airport | Rome | IT | 41.8003 | 12.2389 | +01:00 |
| JFK | John F. Kennedy International Airport | New York | US | 40.6413 | -73.7781 | -05:00 |
| LAX | Los Angeles International Airport | Los Angeles | US | 33.9416 | -118.4085 | -08:00 |
| ORD | O'Hare International Airport | Chicago | US | 41.9742 | -87.9073 | -06:00 |
| ATL | Hartsfield–Jackson Atlanta International Airport | Atlanta | US | 33.6407 | -84.4277 | -05:00 |
| HND | Tokyo Haneda Airport | Tokyo | JP | 35.5494 | 139.7798 | +09:00 |
| SIN | Singapore Changi Airport | Singapore | SG | 1.3502 | 103.9940 | +08:00 |
| DXB | Dubai International Airport | Dubai | AE | 25.2532 | 55.3657 | +04:00 |
| GRU | São Paulo/Guarulhos International Airport | São Paulo | BR | -23.4255 | -46.4819 | -03:00 |
| SYD | Sydney Kingsford Smith Airport | Sydney | AU | -33.9399 | 151.1753 | +10:00 |
| NRT | Narita International Airport | Tokyo | JP | 35.7647 | 140.3864 | +09:00 |
| MUC | Munich Airport | Munich | DE | 48.3538 | 11.7861 | +01:00 |
| MIA | Miami International Airport | Miami | US | 25.7932 | -80.2906 | -05:00 |
| DEL | Indira Gandhi International Airport | Delhi | IN | 28.5562 | 77.1000 | +05:30 |

**Source:** IATA airport code database [7] and Amadeus test dataset [5].

### 6.2 Airlines Table (pre-seeded, ~15 entries)

| IATA Code | Name | ICAO Code |
|---|---|---|
| IB | Iberia | IBE |
| BA | British Airways | BAW |
| AF | Air France | AFR |
| LH | Lufthansa | DLH |
| KL | KLM Royal Dutch Airlines | KLM |
| AA | American Airlines | AAL |
| DL | Delta Air Lines | DAL |
| UA | United Airlines | UAL |
| EK | Emirates | UAE |
| QR | Qatar Airways | QTR |
| SQ | Singapore Airlines | SIA |
| NH | All Nippon Airways | ANA |
| AZ | ITA Airways | ITY |
| TK | Turkish Airlines | THY |
| VY | Vueling Airlines | VLG |

**Source:** IATA airline designator database [6].

### 6.3 Simulated Flight Schedules (generated dynamically by the environment)

The environment generates flight offers from a pre-defined route network and schedule table. The schedule table defines which routes operate, at what times, by which airlines, at base prices. Key routes include:

| Route | Carrier | Flight # | Dep Time | Arr Time | Duration | Base Price (EUR) |
|---|---|---|---|---|---|---|
| MAD→BCN | IB | 3001 | 07:00 | 08:05 | 1h05m | 45 |
| MAD→BCN | VY | 1005 | 14:30 | 15:35 | 1h05m | 38 |
| BCN→MAD | IB | 3002 | 09:00 | 10:05 | 1h05m | 45 |
| MAD→LHR | IB | 3160 | 09:30 | 11:00 | 2h30m | 85 |
| MAD→LHR | BA | 458 | 16:45 | 18:15 | 2h30m | 95 |
| LHR→MAD | BA | 459 | 07:15 | 10:45 | 2h30m | 95 |
| MAD→CDG | IB | 3400 | 06:50 | 09:00 | 2h10m | 75 |
| CDG→MAD | AF | 1300 | 10:30 | 12:40 | 2h10m | 80 |
| LHR→CDG | BA | 306 | 06:25 | 08:45 | 1h20m | 60 |
| CDG→LHR | AF | 1180 | 18:00 | 18:20 | 1h20m | 65 |
| LHR→JFK | BA | 177 | 18:30 | 21:00 | 7h30m | 350 |
| JFK→LHR | BA | 178 | 22:00 | 10:00+1 | 7h00m | 370 |
| MAD→JFK | IB | 6251 | 12:25 | 15:45 | 8h20m | 420 |
| JFK→MAD | IB | 6250 | 17:30 | 06:45+1 | 8h15m | 440 |
| AMS→FRA | KL | 1777 | 09:00 | 10:05 | 1h05m | 55 |
| FRA→AMS | LH | 1002 | 14:00 | 15:05 | 1h05m | 55 |
| SIN→NRT | SQ | 12 | 09:00 | 17:30 | 7h30m | 520 |
| NRT→SIN | SQ | 11 | 10:30 | 17:30 | 7h00m | 500 |
| DXB→LHR | EK | 29 | 09:55 | 14:15 | 7h20m | 380 |
| LHR→DXB | EK | 30 | 21:00 | 07:00+1 | 7h00m | 390 |
| ATL→LAX | DL | 410 | 08:00 | 10:10 | 4h10m | 180 |
| LAX→ATL | DL | 411 | 12:00 | 19:25 | 4h25m | 195 |

**Source:** Patterned on Amadeus Flight Offers Search test data [1] and typical airline route pricing.

---

## References

[1] Amadeus Flight Offers Search API. https://developers.amadeus.com/self-service/category/air/api-doc/flight-offers-search (Response schema: `flight-offer` object with itineraries, segments, price, travelerPricings).

[2] Amadeus Flight Offers Price API. https://developers.amadeus.com/self-service/category/air/api-doc/flight-offers-price (POST /v1/shopping/flight-offers/pricing, body: `{data: {type: "flight-offers-pricing", flightOffers: [...]}}`).

[3] Amadeus Flight Create Orders API. https://developers.amadeus.com/self-service/category/air/api-doc/flight-create-orders (POST /v1/booking/flight-orders, body: `{data: {type: "flight-order", flightOffers: [...], travelers: [...]}}`).

[4] Amadeus Flight Order Management API. https://developers.amadeus.com/self-service/category/flights/api-doc/flight-order-management (GET/DELETE /v1/booking/flight-orders/{id}).

[5] Amadeus Airport & City Search API. https://developers.amadeus.com/self-service/category/flights/api-doc/airport-and-city-search (GET /v1/reference-data/locations?subType=AIRPORT,CITY&keyword=...).

[6] Amadeus Airline Code Lookup API. https://developers.amadeus.com/self-service/category/flights/api-doc/airline-code-lookup (GET /v1/reference-data/airlines?airlineCodes=...).

[7] IATA Airport & Location Identifier Database. https://www.iata.org/en/publications/manuals/airline-airport-location-coding-databases/airport-location-identifier-database/ (Official IATA 3-letter airport codes).

[8] Amadeus Python SDK Flight Orders example. https://github.com/amadeus4dev/amadeus-code-examples/blob/master/flight_create_orders/v1/post/Python%20SDK/flight_create_orders.py (Complete booking flow with search → price → book).