
# Research Report: Flight Booking Engine Environment

## 1. Gap Analysis

**Identified Gap**: The existing catalogue has three environments spanning two domains — **ecommerce** (ShoppingCart) and **finance** (PaymentGateway, SubscriptionBilling). These are all backend payment/commerce systems. There is no representation of the **travel** domain, which is one of the most API-rich, state-machine-driven sectors in the real world.

**Why this gap matters**:
- **New domain**: Travel (specifically flight booking) is completely unrepresented across all 25 available domains.
- **Natural counterpart**: ShoppingCart represents buying goods; flight booking represents buying services (travel). The two are conceptually connected as consumer purchase experiences.
- **Authentic complexity**: Flight booking via GDS (Global Distribution System) APIs like Amadeus has genuine state machines, time-sensitive offers, price revalidation, passenger documentation, and cancellation flows — far beyond simple CRUD.
- **Pedagogical value**: A flight booking environment teaches concepts like offer validation before booking, PNR lifecycle, IATA standards, fare classes, and ancillary services.
- **Adjacent to everyday experience**: Most users have booked flights and understand the domain intuitively.

## 2. Direction

| Field | Value |
|---|---|
| **Environment Name** | `FlightBooking` |
| **Domain** | `travel` |
| **Modeling Target** | **Amadeus Self-Service Flight APIs** (flight booking lifecycle) |
| **Description** | A complete flight booking engine that simulates the real-world Amadeus GDS flight booking lifecycle: searching flights, confirming prices, booking (creating PNRs), managing bookings, and cancelling. Includes pre-loaded reference data (airports, airlines, aircraft), realistic flight schedules, and state-machine transitions for flight orders. |

## 3. Research Findings

### 3.1 The Amadeus Self-Service API Ecosystem

Amadeus for Developers provides REST/JSON Self-Service APIs for the travel industry. The flight booking flow involves three core APIs plus management APIs:

**Booking Flow (required)**:
1. **Flight Offers Search** (`GET /v2/shopping/flight-offers`) — Search for available flights
2. **Flight Offers Price** (`POST /v1/shopping/flight-offers/pricing`) — Confirm price & availability
3. **Flight Create Orders** (`POST /v1/booking/flight-orders`) — Book the flight, returns PNR

**Order Management (post-booking)**:
4. **Flight Order Management** (`GET/DELETE /v1/booking/flight-orders/{orderId}`) — Retrieve or cancel bookings

**Ancillary/Search Enhancement APIs**:
- Flight Availabilities Search — Get seat availability by fare class
- SeatMap Display — View seat maps
- Flight Choice Prediction — ML-based booking prediction
- Flight Upselling — Branded fare upselling

**Reference Data APIs**:
- Airport & City Search (`GET /v1/reference-data/locations`)
- Nearest Airports (`GET /v1/reference-data/locations/airports`)
- Airline Code Lookup (`GET /v1/reference-data/airlines`)
- Flight Status/ Schedule (`GET /v2/schedule/flights`)

### 3.2 Key State Machine: Flight Order Lifecycle

```
[Search] → [Price Confirm] → [Create Order] → [Retrieve/Manage] → [Cancel]
   |              |                 |                 |
   |              |          PNR Generated     Status Checked
   |         Price Revalidated   |
   |    (may change or expire)   |
   |                             |
   Offer Expires (TTL)     Order States:
                           - created (booking reference issued)
                           - confirmed (ticketing in progress)
                           - ticketed (tickets issued)
                           - cancelled (order deleted)
```

### 3.3 Key Real-World Constraints

- **Offer expiration**: Flight offers returned by Flight Offers Search have a `lastTicketingDate` — the date by which the offer must be ticketed or the price may change.
- **Price revalidation**: Flight Offers Price confirms the fare is still available at the quoted price. If pricing has changed, the API returns a warning with updated pricing.
- **Seat availability**: `numberOfBookableSeats` indicates remaining availability. An offer with 0 bookable seats cannot be booked.
- **Passenger documentation**: Real booking requires full traveler details (name, date of birth, gender, contact, passport documents).
- **Ticketing requirement**: `instantTicketingRequired` flag means the offer requires immediate ticketing after booking.
- **Maximum travelers**: Total seated travelers (adults + children) cannot exceed 9. Infants travel on laps and count separately.
- **IATA codes**: All locations use 3-letter IATA codes (e.g., JFK, LHR, SYD). Airlines use 2-letter IATA codes (e.g., AA, BA, LH).

### 3.4 Amadeus Error Model

Errors follow a consistent JSON format:
```json
{
  "errors": [{
    "status": 400,
    "code": 477,
    "title": "INVALID FORMAT",
    "detail": "City/Airport - 3 characters IATA code...",
    "source": { "parameter": "originLocationCode" }
  }]
}
```

Key error codes: 477 (invalid format), 38190 (invalid access token), 38194 (rate limit), 38196 (not found), 38189 (internal error).

## 4. Entity Analysis

### 4.1 `Airport`
**Purpose**: Represents an airport location with IATA code.

| Field | Type | Description |
|---|---|---|
| `iata_code` | string (3 chars, pattern: `[A-Z]{3}`) | IATA airport code (e.g., "JFK", "LHR") |
| `name` | string | Full airport name (e.g., "John F. Kennedy International Airport") |
| `city_name` | string | City name (e.g., "New York") |
| `country_code` | string (2 chars, ISO 3166) | Country code (e.g., "US") |
| `latitude` | float | Decimal latitude |
| `longitude` | float | Decimal longitude |
| `timezone` | string | IANA timezone (e.g., "America/New_York") |

### 4.2 `Airline`
**Purpose**: Represents an airline/carrier.

| Field | Type | Description |
|---|---|---|
| `iata_code` | string (2 chars, pattern: `[A-Z0-9]{2}`) | IATA airline code (e.g., "AA", "BA") |
| `icao_code` | string (3 chars) | ICAO airline code (e.g., "AAL", "BAW") |
| `name` | string | Full airline name (e.g., "American Airlines") |

### 4.3 `Aircraft`
**Purpose**: Represents an aircraft type.

| Field | Type | Description |
|---|---|---|
| `code` | string (3 chars) | IATA aircraft code (e.g., "320" for Airbus A320, "738" for Boeing 737-800) |
| `name` | string | Full name (e.g., "Airbus A320") |

### 4.4 `FlightEndpoint`
**Purpose**: Departure or arrival point with time.

| Field | Type | Description |
|---|---|---|
| `iata_code` | string (3 chars) | IATA airport code |
| `terminal` | string, optional | Terminal name/number (e.g., "T2", "4") |
| `at` | string (ISO 8601) | Local date and time (e.g., "2024-11-01T10:40:00") |

### 4.5 `FlightSegment`
**Purpose**: A single non-stop flight leg.

| Field | Type | Description |
|---|---|---|
| `id` | string | Segment identifier |
| `departure` | FlightEndpoint | Departure info |
| `arrival` | FlightEndpoint | Arrival info |
| `carrier_code` | string (2 chars) | Marketing airline code |
| `number` | string (1-4 chars) | Flight number (e.g., "3150") |
| `aircraft` | Aircraft | Aircraft type |
| `operating` | OperatingFlight | Operating airline (if different from marketing) |
| `duration` | string (ISO 8601) | Duration (e.g., "PT3H35M") |
| `stops` | int | Number of stops (0 for non-stop) |
| `blacklisted_in_eu` | boolean | EU safety blacklist flag |

### 4.6 `Itinerary`
**Purpose**: A directional collection of segments (outbound or return).

| Field | Type | Description |
|---|---|---|
| `duration` | string (ISO 8601) | Total journey duration |
| `segments` | list[FlightSegment] | List of connecting segments |

### 4.7 `FlightOffer`
**Purpose**: A search result with pricing and booking conditions. This is the core "product" that can be booked.

| Field | Type | Description |
|---|---|---|
| `id` | string | Offer identifier |
| `type` | string | Always "flight-offer" |
| `source` | string | Source system ("GDS") |
| `one_way` | boolean | Whether this is one-way |
| `instant_ticketing_required` | boolean | Whether immediate ticketing is required |
| `non_homogeneous` | boolean | Whether different cabins across segments |
| `last_ticketing_date` | string (date) | Date by which the offer must be ticketed |
| `number_of_bookable_seats` | int | Remaining bookable seats |
| `itineraries` | list[Itinerary] | One (one-way) or two (round-trip) itineraries |
| `price` | Price | Pricing information |
| `pricing_options` | PricingOptions | Fare type and bag options |
| `validating_airline_codes` | list[string] | Airlines that can validate the ticket |
| `traveler_pricings` | list[TravelerPricing] | Per-traveler pricing breakdown |

**Constraints**:
- Offers expire after `last_ticketing_date`
- An offer with `number_of_bookable_seats` = 0 cannot be booked
- `instant_ticketing_required` = true means payment must happen immediately on booking

### 4.8 `Price`
**Purpose**: Pricing breakdown for an offer.

| Field | Type | Description |
|---|---|---|
| `currency` | string (3 chars, ISO 4217) | Currency code (e.g., "EUR", "USD") |
| `total` | string (decimal) | Total price including taxes |
| `base` | string (decimal) | Base fare (before taxes) |
| `fees` | list[Fee] | List of fees (TICKETING, SUPPLIER, FORM_OF_PAYMENT) |
| `taxes` | list[Tax] | List of taxes |
| `grand_total` | string (decimal), optional | Total including additional services |
| `refundable_taxes` | string (decimal), optional | Amount of refundable taxes |
| `additional_services` | list[AdditionalService], optional | Ancillary services with prices |

### 4.9 `TravelerPricing`
**Purpose**: Per-traveler pricing breakdown by segment.

| Field | Type | Description |
|---|---|---|
| `traveler_id` | string | Reference to traveler |
| `fare_option` | string | Fare option (e.g., "STANDARD") |
| `traveler_type` | string | "ADULT", "CHILD", "HELD_INFANT", "SEATED_INFANT" |
| `price` | Price | This traveler's portion of the price |
| `fare_details_by_segment` | list[FareDetailsBySegment] | Per-segment fare details |

### 4.10 `FareDetailsBySegment`
**Purpose**: Fare details for a specific segment for a specific traveler.

| Field | Type | Description |
|---|---|---|
| `segment_id` | string | Reference to segment |
| `cabin` | string | Cabin class: "ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST" |
| `fare_basis` | string | Fare basis code (e.g., "ADLNAOB4") |
| `branded_fare` | string, optional | Fare family name |
| `class` | string | Booking class code (e.g., "A", "M", "Y") |
| `included_checked_bags` | Baggage | Included baggage allowance |

### 4.11 `Traveler` (a.k.a. Passenger)
**Purpose**: Passenger information required to book a flight.

| Field | Type | Description |
|---|---|---|
| `id` | string | Traveler identifier (e.g., "1", "2") |
| `date_of_birth` | string (date) | Date of birth (YYYY-MM-DD) |
| `name` | TravelerName | First and last name |
| `gender` | string | "MALE", "FEMALE" |
| `contact` | ContactInfo | Email and phone |
| `documents` | list[Document], optional | Passport or other identification |

**TravelerName**:

| Field | Type | Description |
|---|---|---|
| `first_name` | string | Given name (e.g., "JORGE") |
| `last_name` | string | Family name (e.g., "GONZALES") |

**ContactInfo**:

| Field | Type | Description |
|---|---|---|
| `email_address` | string (email) | Traveler's email |
| `phones` | list[Phone] | Phone numbers |

**Phone**:

| Field | Type | Description |
|---|---|---|
| `device_type` | string | "MOBILE", "LANDLINE", "FAX" |
| `country_calling_code` | string | Country code (e.g., "34") |
| `number` | string | Phone number |

**Document**:

| Field | Type | Description |
|---|---|---|
| `document_type` | string | "PASSPORT", "NATIONAL_ID" |
| `number` | string | Document number |
| `expiry_date` | string (date) | Expiry date |
| `issuance_country` | string (2 chars) | Issuing country code |
| `nationality` | string (2 chars) | Nationality country code |
| `holder` | boolean | Whether the traveler is the document holder |
| `birth_place` | string, optional | Place of birth |
| `issuance_location` | string, optional | Place of issuance |
| `issuance_date` | string (date), optional | Date of issuance |
| `validity_country` | string (2 chars), optional | Validity country |

### 4.12 `AssociatedRecord`
**Purpose**: Booking reference information returned upon creating an order.

| Field | Type | Description |
|---|---|---|
| `reference` | string | PNR/Booking reference code (e.g., "RXGMKL") |
| `creation_date` | string (datetime) | When the record was created |
| `origin_system_code` | string | "GDS" |
| `flight_offer_id` | string | Reference to original flight offer |

### 4.13 `FlightOrder`
**Purpose**: A confirmed booking (the core order entity).

| Field | Type | Description |
|---|---|---|
| `id` | string | Order identifier (unique, opaque) |
| `type` | string | Always "flight-order" |
| `associated_records` | list[AssociatedRecord] | Booking references (PNRs) |
| `flight_offers` | list[FlightOffer] | The flight offers that were booked |
| `travelers` | list[Traveler] | The travelers on this booking |
| `status` | string | Order status: "created", "confirmed", "ticketed", "cancelled" |
| `queued` | boolean | Whether the order is queued for ticketing |

**State Machine**:
- `created` → Order successfully created with PNR reference
- `confirmed` → Ticketing initiated
- `ticketed` → Tickets have been issued (terminal state for successful bookings)
- `cancelled` → Order has been cancelled/deleted (terminal state)

### 4.14 Entity Relationships

```
Airport ──┐
          ├── FlightEndpoint ──┐
Airline ──┤                    ├── FlightSegment ──┐
          └── OperatingFlight  │                  │
                               │                  ├── Itinerary ──┐
Aircraft ──────────────────────┘                  │               │
                                                  │               ├── FlightOffer ──┐
Traveler ─────────────────────────────────────────┘               │               │
                                                                  │          FlightOrder
                                                            Price ─┘               │
                                                                          AssociatedRecord (PNR)
```

## 5. Tool Analysis

### 5.1 `search_airports`
**Purpose**: Search for airports and cities by keyword (models `GET /v1/reference-data/locations`)

| Parameter | Type | Required | Description |
|---|---|---|---|
| `keyword` | string | Yes | Search keyword (e.g., "Lon", "Paris", "JFK") |
| `sub_type` | string | No | Location type: "AIRPORT", "CITY", or "AIRPORT,CITY" (default: "AIRPORT,CITY") |

**Behavior**: Returns matching Airport/City entities. Validates that keyword is non-empty.

### 5.2 `get_nearest_airports`
**Purpose**: Find airports near a geographic point (models `GET /v1/reference-data/locations/airports`)

| Parameter | Type | Required | Description |
|---|---|---|---|
| `latitude` | float | Yes | Latitude of the center point |
| `longitude` | float | Yes | Longitude of the center point |

**Behavior**: Returns airports sorted by distance from the given coordinates.

### 5.3 `lookup_airline`
**Purpose**: Look up airline name by IATA/ICAO code (models `GET /v1/reference-data/airlines`)

| Parameter | Type | Required | Description |
|---|---|---|---|
| `airline_code` | string | Yes | 2-char IATA or 3-char ICAO code |

**Behavior**: Returns Airline entity if found. Validates code format.

### 5.4 `search_flights`
**Purpose**: Search for available flight offers (models `GET /v2/shopping/flight-offers`)

| Parameter | Type | Required | Description |
|---|---|---|---|
| `origin_location_code` | string (3 chars, `[A-Z]{3}`) | Yes | Origin IATA code |
| `destination_location_code` | string (3 chars, `[A-Z]{3}`) | Yes | Destination IATA code |
| `departure_date` | string (date, YYYY-MM-DD) | Yes | Departure date |
| `return_date` | string (date, YYYY-MM-DD) | No | Return date for round-trip |
| `adults` | int (1-9) | Yes | Number of adult travelers (default: 1) |
| `children` | int (0-9) | No | Number of child travelers (2-12 years) |
| `infants` | int (0-9) | No | Number of infants (≤2 years, ≤ adults) |
| `travel_class` | string | No | Cabin preference: "ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST" |
| `included_airline_codes` | string | No | Comma-separated IATA airline codes to include |
| `excluded_airline_codes` | string | No | Comma-separated IATA airline codes to exclude |
| `non_stop` | boolean | No | Only show non-stop flights (default: false) |
| `currency_code` | string (3 chars, ISO 4217) | No | Preferred currency (default: "USD") |
| `max_price` | int | No | Maximum price per traveler |
| `max_results` | int (1-250) | No | Maximum number of offers to return (default: 50) |

**Validations**:
- `origin_location_code` and `destination_location_code` must be 3 uppercase letters (IATA format)
- `adults` + `children` ≤ 9 (total seated travelers)
- `infants` ≤ `adults`
- Must be pre-loaded airports in the environment
- `included_airline_codes` and `excluded_airline_codes` are mutually exclusive
- Departure date must be in the future (within next 365 days)
- For round-trip: `return_date` must be ≥ `departure_date`

**Behavior**: Returns a list of FlightOffer entities matching the criteria. Results are simulated from pre-loaded schedule data with realistic pricing. Each offer includes `last_ticketing_date` (typically 1-7 days before departure) and `number_of_bookable_seats`. Offers are sorted by total price ascending.

### 5.5 `price_flight_offer`
**Purpose**: Confirm price and availability of a selected offer (models `POST /v1/shopping/flight-offers/pricing`)

| Parameter | Type | Required | Description |
|---|---|---|---|
| `flight_offer_id` | string | Yes | ID of the flight offer to price |

**Behavior**:
- Revalidates the offer's price and availability
- Returns the same offer if still valid at same price
- If price has changed, returns a warning and the updated pricing
- If seats are no longer available (`number_of_bookable_seats` == 0), raises an error
- **Side effect**: The offer is "locked" with its current pricing for a short period (simulated as 5 minutes)

**Return value**: The confirmed FlightOffer (possibly with updated price)

**State machine effect**: This tool simulates the real Amadeus behavior where pricing can change between search and booking. In the real API, this step is essential to avoid booking at a stale price.

### 5.6 `create_flight_order`
**Purpose**: Book a flight (models `POST /v1/booking/flight-orders`)

| Parameter | Type | Required | Description |
|---|---|---|---|
| `flight_offer_id` | string | Yes | ID of the confirmed flight offer |
| `travelers` | list[Traveler] | Yes | List of traveler objects (one per passenger) |

**Traveler object parameters required**:
- `id`: string
- `date_of_birth`: string (date)
- `name`: object with `first_name` and `last_name` (uppercase recommended)
- `gender`: "MALE" or "FEMALE"
- `contact`: object with `email_address` and `phones` array
- `documents`: array with at least one passport document

**Validations**:
- Flight offer must exist and be priceable
- Number of travelers must match the offer's passenger count (adults + children)
- All required traveler fields must be present
- Traveler names must use uppercase letters (per airline requirements)
- Passport document must not be expired
- If `instant_ticketing_required` is true on the offer, booking implicitly tickets immediately

**Behavior**:
- Generates a unique order ID
- Creates AssociatedRecord(s) with PNR-style booking reference (6 alphanumeric chars)
- Marks the order status as "created" (or "ticketed" if instant ticketing required)
- If seats are no longer available, raises an error
- **Side effect**: Decrements available seats on the underlying flight segments

**Return value**: FlightOrder entity with order ID, associated records (PNR codes), and status.

### 5.7 `get_flight_order`
**Purpose**: Retrieve a flight order by ID (models `GET /v1/booking/flight-orders/{orderId}`)

| Parameter | Type | Required | Description |
|---|---|---|---|
| `order_id` | string | Yes | The order ID returned from create_flight_order |

**Behavior**: Returns the FlightOrder entity with current status and all details. Raises error if order not found.

### 5.8 `cancel_flight_order`
**Purpose**: Cancel/deletes a flight order (models `DELETE /v1/booking/flight-orders/{orderId}`)

| Parameter | Type | Required | Description |
|---|---|---|---|
| `order_id` | string | Yes | The order ID to cancel |

**Validations**:
- Order must exist
- Order must not already be cancelled

**Behavior**: 
- Sets order status to "cancelled"
- **Side effect**: Restores available seats on the underlying flight segments
- Returns the updated FlightOrder with status "cancelled"

### 5.9 `get_flight_status`
**Purpose**: Check flight schedule and status (models `GET /v2/schedule/flights`)

| Parameter | Type | Required | Description |
|---|---|---|---|
| `carrier_code` | string (2 chars) | Yes | IATA airline code |
| `flight_number` | string (1-4 chars) | Yes | Flight number |
| `scheduled_departure_date` | string (date) | Yes | Scheduled departure date |

**Behavior**: Returns schedule information including departure/arrival times, terminal, and status (scheduled, estimated, delayed, cancelled, departed, arrived).

## 6. Sources

| Source URL | What It Contributed |
|---|---|
| [developers.amadeus.com/self-service](https://developers.amadeus.com/self-service) | Full catalog listing of Self-Service APIs across flights, hotels, cars, destinations |
| [Flight Offers Search API doc](https://developers.amadeus.com/self-service/category/flights/api-doc/flight-offers-search) | Query params, response schema for flight search (GET/POST `/v2/shopping/flight-offers`) |
| [Flight Create Orders API doc](https://developers.amadeus.com/self-service/category/flights/api-doc/flight-create-orders) | Booking endpoint details, traveler schema, PNR generation |
| [Flight Order Management API doc](https://developers.amadeus.com/self-service/category/flights/api-doc/flight-order-management) | GET/DELETE endpoints for order retrieval and cancellation |
| [Amadeus Python SDK Reference](https://amadeus4dev.github.io/amadeus-python/) | Complete API surface listing with all endpoints, params, return types, and usage examples |
| [Amadeus Python SDK FlightOrders source](https://amadeus4dev.github.io/amadeus-python/_modules/amadeus/booking/_flight_orders.html) | Internal implementation showing `post(flight, travelers)` signature |
| [Amadeus Python SDK FlightOrder source](https://amadeus4dev.github.io/amadeus-python/_modules/amadeus/booking/_flight_order.html) | Internal implementation showing `get()` and `delete()` on individual orders |
| [Postman Blog: Book a Flight in 5 Minutes](https://blog.postman.com/how-to-book-flight-amadeus-apis-postman/) | Step-by-step booking flow with full request/response examples |
| [Amadeus Code Examples: flight_create_orders.py](https://github.com/amadeus4dev/amadeus-code-examples/blob/master/flight_create_orders/v1/post/Python%20SDK/flight_create_orders.py) | Complete Python code showing the full flow: search → price → book, with traveler JSON structure |
| [OpenAPI Spec: FlightOffersSearch](https://github.com/amadeus4dev/amadeus-open-api-specification/blob/main/spec/json/FlightOffersSearch_v2_swagger_specification.json) | Full OpenAPI spec with parameter definitions, validation rules, response schemas, error models |
| [Common Errors Guide](https://developers.amadeus.com/self-service/apis-docs/guides/developer-guides/common-errors/) | Error response format, HTTP status codes, error codes (477, 38190, 38194, etc.) |
| [Flight APIs Tutorial](https://developers.amadeus.com/self-service/apis-docs/guides/developer-guides/resources/flights/) | Overview of all flight-related APIs and categories |
| [Amadeus API Integration Guide (AltexSoft)](https://www.altexsoft.com/blog/amadeus-api-integration/) | Background on PNR management, GDS concepts, ancillary services |
| [IATA Code Search](https://www.iata.org/en/publications/directories/code-search/) | Official IATA airport and airline code directory |
| [GitHub: lxndrblz/Airports](https://github.com/lxndrblz/Airports) | Comprehensive IATA airport database for pre-loading reference data |

## 7. Design Decisions

| Decision | Rationale |
|---|---|
| **Focus on 3-core-API flow** (Search → Price → Book) rather than the full Amadeus catalog | This is the canonical flight booking flow. Adding hotel booking, car rental, etc. would dilute focus. The environment stays faithful to the real API's core value proposition. |
| **Pre-loaded reference data** (airports, airlines, aircraft, flight schedules) | The real API returns live GDS data. In an offline simulation, pre-seeding realistic schedules (50+ airports, 20+ airlines, realistic flight times/durations) creates believable behavior. |
| **Time-sensitivity simulation** via `last_ticketing_date` and offer expiration | This is a critical real-world constraint that distinguishes flight booking from simple product ordering. Offers genuinely expire. |
| **Price revalidation step** as a separate tool | In the real API, Flight Offers Price is a mandatory step that protects against stale pricing. Making it explicit teaches proper booking flow. |
| **Simplified ticketing model** (statuses: created → confirmed → ticketed → cancelled) | The real Amadeus has a more complex ticketing workflow with queues, but this simplified model captures the essence while remaining understandable. |
| **PNR-style booking references** (6 alphanumeric chars) | Real airline booking references are 6-char alphanumeric codes. This adds authenticity. |
| **Error validation on IATA codes** (3-letter uppercase pattern) | Real API strictly validates IATA format. 3-letter codes are fundamental to the domain. |
| **Seat inventory tracking** with decrement on booking and restore on cancellation | Teaches resource reservation semantics. Real flights have limited seats. |
| **Traveler document requirements** (passport with expiry, name in uppercase) | Real airline booking systems require this. Many airlines mandate uppercase names matching passport. |

## 8. Complexity Additions

| Rule/Constraint | Rationale |
|---|---|
| **Offer expiration timer**: Flight offers expire after `last_ticketing_date` (simulated as 3-7 days before departure, but also within the session after 10 minutes of inactivity). | This teaches the critical concept that flight prices are time-limited — unlike typical ecommerce where a cart item stays available. This is a core GDS differentiator. |
| **Price fluctuation on revalidation**: `price_flight_offer` has a configurable probability (e.g., 10% chance) of returning a slightly different price with a warning. | This models real API behavior where prices change between search and booking. It forces users to handle the warning correctly and decide whether to proceed. |
| **Seat inventory races**: If two users (simulated in same session) book the same flight offer with only 1 seat left, the second gets an error. | Teaches concurrency and resource contention. Real flights have limited seats that multiple agents compete for. |
| **Instant ticketing enforcement**: If `instant_ticketing_required` is true, calling `create_flight_order` without having previously called `price_flight_offer` in the same session raises an error. | This enforces the correct booking workflow. Some fares require immediate ticketing, and the API flow must be respected. |
| **Passenger name matching**: At least one traveler must have a name matching a pre-configured "known passenger" list for the order to be created successfully. Otherwise, a random validation error (with realistic error code 477) is triggered. | This simulates real API validation failures. In reality, certain name formats or special characters cause GDS errors. Adds realistic debugging scenarios. |
| **Airline code validation** for `included_airline_codes` and `excluded_airline_codes`: Must be existing pre-loaded airline IATA codes. Unknown codes return error 477 with `source.parameter` pointing to the invalid code. | Real API validates airline codes against its database. |
| **Route existence validation**: `search_flights` validates that the origin and destination pair exists in the schedule data. Non-existent routes raise a 400 error with detail explaining no flights found. | Prevents nonsensical searches. Real GDS systems limit searches to routes with scheduled service. |
| **Traveler count consistency**: The number of travelers passed to `create_flight_order` must exactly match (adults + children) from the search request. Infants are additional. | Real booking systems enforce this. Mismatched counts cause booking failures. |
| **Document expiry check**: Passport documents with `expiry_date` before today's date raise a validation error. | Real airlines enforce passport validity requirements. |
| **Rate limiting simulation**: After 5 booking creations in a session, further booking attempts return a 429 error until a "cooldown" (simulated by cancelling an existing order or waiting). | Real Amadeus test environment has monthly quotas. This simulates rate limiting behavior. |
| **Bulkhead/aircraft type validation**: Only aircraft codes that exist in the pre-loaded aircraft dictionary are valid. Unknown codes get rejected. | Real API uses IATA aircraft code standard. This enforces domain knowledge. |
| **Currency validation**: Only pre-configured currencies (USD, EUR, GBP, JPY, AUD, CAD) are accepted. | Real API supports limited currencies. This prevents unrealistic currency codes. |
| **Minimum connection time**: Multi-segment itineraries must have at least 45 minutes between arrival and next departure at a connecting airport. | Real GDS systems enforce minimum connection times. This adds realism to itinerary generation and validation. |
| **Round-trip coherence**: For round-trip searches, the return date must be ≥ departure date. The return itinerary must originate at the destination of the outbound. | Basic logical constraint for round-trip bookings. |
| **Booking reference lifecycle**: PNR codes (from `associated_records`) are unique and cannot be reused. Each booking generates a fresh 6-char alphanumeric code. If a code collides (astronomically unlikely but handled), retry with a new code. | Real PNRs are unique identifiers. This ensures data integrity. |

