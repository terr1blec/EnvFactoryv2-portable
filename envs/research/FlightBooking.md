# Research Report: FlightBooking — A Complex Flight Booking Environment

---

## 1. Existing-Environment Analysis

Since this is the **first environment**, there are no existing systems to compare against. The gap is absolute — every domain is available and uncovered. Domain coverage analysis of the available set:

| Domain | Complexity Potential | Real-World API Richness | First-Environment Suitability |
|---|---|---|---|
| **Travel** (flight booking) | Very High | Amadeus, Travelport, Sabre, LiteAPI — multi-step flows, fare rules, state machines, payment lifecycle | ★★★★★ |
| Finance (stock trading) | High | Alpaca, Tradier, IBKR — order types, portfolio, margin | ★★★★ |
| Gaming (matchmaking) | Medium | PlayFab, Steam, AWS GameLift | ★★★ |
| Health | Very High (HIPAA) | FHIR, Epic — but regulatory complexity may overwhelm | ★★★ |
| Energy | Medium | Utility APIs, smart grid | ★★ |

**Conclusion**: Travel — specifically flight booking — is the richest domain for a first environment because:
- It has a **multi-step sequential workflow** (search → price → book → ticket → manage)
- It involves **multiple dependent entities** with lifecycles (aircraft, flights, offers, bookings, passengers, payments)
- Real APIs have **authentic complexity** (fare rules, fare classes, booking codes, EU passenger rights, time-sensitive pricing, ancillary upsells)
- It is **well-documented** with multiple real providers

---

## 2. Proposed Research Directions

### Candidate A: FlightBooking — A Full-Lifecycle Flight Booking System
- **Name**: `FlightBooking`
- **Domain**: `travel`
- **Value**: Covers search, pricing, booking, ticketing, ancillary services, and cancellation across airlines. Multi-step dependencies, fare rule constraints, payment lifecycle, and state machines make it ideal for complex agent evaluation.

### Candidate B: StockTrading — A Multi-Order-Type Trading Platform
- **Name**: `StockTrading`
- **Domain**: `finance`
- **Value**: Order types (market/limit/stop/OCO/OTO), portfolio management, margin rules. Less sequential dependency than flight booking.

### Candidate C: GameMatchmaking — A Player Matchmaking & Tournament System
- **Name**: `GameMatchmaking`
- **Domain**: `gaming`
- **Value**: Player skill tiers, matchmaking rules, tournament brackets. Narrower in scope than travel or finance.

### Commit

I commit to **FlightBooking**. Rationale: flight booking has the deepest chain of hard dependencies (you cannot prebook without verifying; you cannot book without prebooking; you cannot ticket without payment), the richest set of overlapping business rules (fare class restrictions, minimum stay, advance purchase, change/cancel penalties, EU261 passenger rights), and a natural state machine across multiple entities. This makes it the strongest test of an agent's ability to follow multi-step procedures, respect constraints, recover from errors, and manage cross-entity state.

---

## 3. Overview

**FlightBooking** simulates an airline flight booking platform. Users search for flights, select offers, verify prices, create bookings with passenger details, process payment, issue tickets, manage ancillaries, and handle cancellations or changes. The environment models a mid-sized airline operating a fleet of aircraft across major airports.

**Core Resources & Relationships:**
- **Aircraft** → fly **Flights** (scheduled departures)
- **Flights** have **FareClasses** (price buckets with rules)
- **FlightOffers** are priced itineraries (search results)
- **Bookings** contain **Passengers** and reference flight segments
- **Payments** are linked to bookings
- **AncillaryServices** (seats, bags) can be added to bookings
- **Tickets** are issued per passenger after payment

**Workflow**: `searchFlights` → `priceOffer` → `createBooking` → `addAncillaries` → `processPayment` → `issueTicket` → `manageBooking` (modify/cancel/refund)

---

## 4. Research Findings

### 4.1 Real-World Booking Flow (Amadeus, LiteAPI, Travelport)

The canonical booking flow across all major GDS providers is:

1. **Search** — Send origin, destination, dates, passengers. Returns flight offers with prices.
2. **Price/Verify** — Confirm fare availability and get guaranteed price. Returns updated pricing and fare rules.
3. **Prebook/Reserve** — Hold the offer with passenger details. Creates provider reservation. Returns prebook ID.
4. **Add Ancillaries** — Attach seats, bags, services. Updates total price.
5. **Pay** — Process payment via Stripe/payment gateway.
6. **Book/Confirm** — Finalize reservation. Returns booking reference (PNR).
7. **Ticket** — Issue e-ticket numbers per passenger.
8. **Manage** — Retrieve, modify, cancel, refund.

**Key insight**: Each step has a hard dependency on the previous. An offer has an expiration window (minutes). Prices change between steps. The `offerId` from search must be passed verbatim to downstream calls.

### 4.2 ATPCO Fare Rules (Categories 1–33)

Fare rules define the conditions attached to a fare. Key categories for complexity:

| Cat | Name | What it controls |
|---|---|:---|
| 1 | Eligibility | Passenger type, residency requirements |
| 2 | Day/Time | Days/times travel is permitted/restricted |
| 3 | Season | High/low season dates |
| 4 | Flight Application | Specific flights/flight numbers allowed or excluded |
| 5 | Advance Res/Ticketing | How far before departure you must book/ticket |
| 6 | Minimum Stay | Minimum days at destination |
| 7 | Maximum Stay | Maximum days at destination |
| 8 | Stopovers | Permitted/charged stopovers |
| 9 | Transfers | Transfer restrictions |
| 10 | Combinability | Can combine with other fares |
| 11 | Blackouts | Dates fare is not valid |
| 12 | Surcharges | Additional charges |
| 13 | Accompanied Travel | Must travel with another passenger |
| 14 | Travel Restrictions | Geography/route restrictions |
| 15 | Sales Restrictions | Where/when fare can be sold |
| 16 | Penalties | Change/cancel fees |
| 17 | HIP/CTM | Higher intermediate point checks |
| 18 | Ticket Endorsements | Restrictive endorsements |
| 19 | Children/Infants | Discounts |
| 20 | Tour/Tour Conductor | Package tour rules |
| 21 | Agent Discounts | Commission rules |
| 22 | Credit Card Surcharge | Fee for credit payment |
| 23 | Miscellaneous | Other rules |
| 24 | SITI/SOTO | Sale/issue locations |
| 25 | Fare By Rule | Custom rule-defined fares |
| 26 | Groups | Group booking rules |
| 27 | Frequent Flyer | Mileage accrual rules |
| 28 | Corporate/Convention | Corporate negotiated fares |
| 29 | Display Info | Display restrictions |
| 30 | Forbidden | Explicitly forbidden combinations |
| 31 | Voluntary Changes | Change rules/penalties |
| 32 | Voluntary Refunds | Refund rules/penalties |
| 33 | Taxes | Tax rules |

**For the environment**, categories 2 (Day/Time), 5 (Advance Purchase), 6 (Min Stay), 7 (Max Stay), 11 (Blackouts), 16 (Penalties), 31 (Changes), and 32 (Refunds) are the most impactful for agent complexity.

### 4.3 Fare Classes & Booking Codes

Standard booking codes (per IATA but airline-specific in practice):

| Code | Cabin | Meaning |
|---|---:|---|
| F, A | First | Full-fare and discounted First |
| J, C, D, I | Business | Full-fare to discounted Business |
| W, P | Premium Economy | Premium economy |
| Y, B, M, H | Economy (full) | Full-fare to moderately discounted |
| Q, K, V, L, S, N, T | Economy (discount) | Deeply discounted, restricted |
| O, G | Economy (ultra) | Ultra-low cost |

Each fare class has: cabin, refundable flag, changeable flag, advance purchase requirement, minimum stay, blackout dates, baggage allowance.

### 4.4 Booking State Machine

States from Travomatrix and real GDS systems:

```
PENDING → BOOKED → TICKETED → FLOWN
   ↓         ↓         ↓
FAILED    CANCELLED  REFUNDED
```

Status codes (Travelport uAPI): `HK` = confirmed, `HL` = waitlisted, `HX` = cancelled, `KK` = carrier confirmed, `NO` = no action, `NS` = no-show, `SC` = schedule change, `UC` = unable to confirm, `US` = unable to sell.

### 4.5 Payment Lifecycle

- Prebook creates a payment intent with an amount and `secretKey`
- Adding ancillaries creates a *new* payment intent with updated total (the old one is stale)
- Payment must be confirmed before booking can be finalized
- Booking finalization is idempotent (same prebookId → same booking returned)

### 4.6 EU261 Passenger Rights

For flights touching EU territory:
- Cancellation: compensation €250 (≤1500km), €400 (1500-3500km), €600 (>3500km)
- Long delay (>3 hours): same compensation tiers
- Exceptions: extraordinary circumstances (weather, ATC strikes, security risks)
- Care obligation: meals, accommodation, rerouting

### 4.7 Aircraft Types (IATA Equipment Codes)

| Code | Aircraft | Capacity | Range |
|---|---:|---|---|
| 320 | Airbus A320 | 150-180 | Medium |
| 321 | Airbus A321 | 185-236 | Medium |
| 333 | Airbus A330-300 | 277-440 | Long |
| 738 | Boeing 737-800 | 162-189 | Medium |
| 772 | Boeing 777-200ER | 314-396 | Long |
| 773 | Boeing 777-300ER | 388-550 | Long |
| 788 | Boeing 787-8 | 242-290 | Long |
| 789 | Boeing 787-9 | 290-330 | Long |
| 380 | Airbus A380 | 407-853 | Ultra-long |
| E75 | Embraer E175 | 78-88 | Short |

---

## 5. Entities

### 5.1 `Aircraft`
**Purpose**: Represents a physical aircraft in the airline fleet.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `aircraft_code` | String | IATA 3-char aircraft code | — | Unique identifier (e.g., "320", "738") |
| `model_name` | String | Max 100 chars | — | Manufacturer and model (e.g., "Airbus A320") |
| `capacity_total` | Integer | > 0, ≤ 900 | — | Total seats on the aircraft |
| `capacity_per_cabin` | Dict | Keys from Cabin enum | — | e.g., {"ECONOMY": 150, "BUSINESS": 24} |
| `range_km` | Integer | > 0 | — | Maximum flight range in km |

### 5.2 `Airport`
**Purpose**: Represents an airport with IATA code for routing.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `iata_code` | String | Exact 3 uppercase letters | — | IATA airport code (e.g., "JFK") |
| `name` | String | Max 200 chars | — | Full airport name |
| `city` | String | Max 100 chars | — | City location |
| `country` | String | ISO 3166-1 alpha-2 | — | Country code (e.g., "US") |
| `timezone` | String | Valid IANA tz | — | e.g., "America/New_York" |

### 5.3 `Airline`
**Purpose**: Represents an airline carrier operating flights.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `airline_code` | String | Exactly 2 uppercase letters | — | IATA airline code (e.g., "AA") |
| `name` | String | Max 100 chars | — | Full airline name |
| `alliance` | String? | One of "STAR_ALLIANCE", "ONEWORLD", "SKYTEAM", null | null | Airline alliance membership |
| `base_airport` | String | Must exist in Airports | — | Hub airport IATA code |

### 5.4 `Route`
**Purpose**: Defines a flyable connection between two airports.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `origin` | String | Must exist as Airport iata_code | — | Departure airport |
| `destination` | String | Must exist as Airport iata_code | — | Arrival airport |
| `distance_km` | Integer | > 0 | — | Great-circle distance |
| `typical_duration_min` | Integer | > 0 | — | Average flight time |
| `is_active` | Boolean | — | true | Whether route is currently operated |

**Constraint**: origin ≠ destination.

### 5.5 `Flight`
**Purpose**: A scheduled departure of a specific aircraft on a route at a date and time.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `flight_id` | String (UUID) | Auto-generated | — | Unique identifier |
| `flight_number` | String | Format: `##` or `###` or `####` | — | e.g., "AA100" |
| `airline_code` | String | Must exist in Airline | — | Operating carrier |
| `aircraft_code` | String | Must exist in Aircraft | — | Aircraft type operating the flight |
| `origin` | String | Must exist in Airport | — | Departure airport |
| `destination` | String | Must exist in Airport | — | Arrival airport |
| `departure_datetime` | DateTime | Future | — | Scheduled departure (local time at origin) |
| `arrival_datetime` | DateTime | > departure_datetime | — | Scheduled arrival (local time at destination) |
| `status` | String | Enum: "SCHEDULED", "BOARDING", "DEPARTED", "ARRIVED", "CANCELLED", "DELAYED" | "SCHEDULED" | Current flight status |
| `available_seats` | Dict | Keys are FareClass codes | — | e.g., {"Y": 50, "M": 20, "Q": 5} |

### 5.6 `FareClass`
**Purpose**: A price bucket/booking class on a flight defining rules and pricing.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `fare_class_code` | String | Single letter A-Z | — | e.g., "Y", "M", "Q" |
| `cabin` | String | Enum: "FIRST", "BUSINESS", "PREMIUM_ECONOMY", "ECONOMY" | — | Travel cabin class |
| `name` | String | Max 50 chars | — | e.g., "Economy Flex", "Economy Saver" |
| `base_price` | Decimal | ≥ 0 | — | Price before taxes/fees (in cents) |
| `currency` | String | ISO 4217, uppercase | "USD" | Currency code |
| `is_refundable` | Boolean | — | false | Whether fare can be refunded |
| `is_changeable` | Boolean | — | false | Whether fare can be changed |
| `change_fee` | Decimal | ≥ 0 if changeable | 0 | Fee to change booking |
| `cancellation_fee` | Decimal | ≥ 0 | 0 | Fee to cancel booking |
| `advance_purchase_days` | Integer | 0–365 | 0 | Minimum days before departure to book |
| `min_stay_days` | Integer | 0–365 | 0 | Minimum stay requirement (round trips) |
| `max_stay_days` | Integer | 0–365, > min_stay_days | 365 | Maximum stay |
| `included_bags` | Integer | ≥ 0 | 1 | Number of checked bags included |
| `eligible_for_upgrade` | Boolean | — | false | Whether upgrade is possible |
| `blackout_dates` | List[date] | — | [] | Dates this fare cannot be used |

### 5.7 `FlightOffer`
**Purpose**: A priced itinerary returned from a search, ready for verification and booking.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `offer_id` | String (UUID) | Auto-generated | — | Unique identifier, must be passed to downstream operations |
| `flight_id` | String | Must reference a Flight | — | The flight being offered |
| `fare_class_code` | String | Must reference a FareClass | — | Booking class for this offer |
| `total_price` | Decimal | > 0 | — | Total price including all fees and taxes |
| `base_price` | Decimal | ≥ 0 | — | Base fare portion |
| `taxes` | Decimal | ≥ 0 | — | Taxes |
| `fees` | Decimal | ≥ 0 | — | Carrier/service fees |
| `currency` | String | ISO 4217 | "USD" | Currency |
| `available_seats` | Integer | 0–9 (0 = sold out) | — | Seats available at this fare (max 9 per GDS convention) |
| `expires_at` | DateTime | — | — | Offer expiration timestamp (typically 5–30 minutes) |
| `fare_rules_summary` | Dict | — | — | Key rules: {refundable, changeable, change_fee, cancel_fee, advance_purchase, min_stay, max_stay, included_bags} |

### 5.8 `Passenger`
**Purpose**: A traveler on a booking.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `passenger_id` | String (UUID) | Auto-generated | — | Unique identifier |
| `first_name` | String | 1–100 chars | — | Given name(s) |
| `last_name` | String | 1–100 chars | — | Surname |
| `date_of_birth` | Date | Must be ≥ 0 and ≤ 120 years ago | — | Date of birth |
| `gender` | String | "M", "F", "X" | — | Gender |
| `passport_number` | String? | 5–20 alphanumeric | null | Passport number |
| `passport_expiry` | Date? | > today | null | Passport expiration |
| `nationality` | String? | ISO 3166-1 alpha-2 | null | Nationality country code |
| `email` | String? | Valid email | null | Contact email |
| `phone` | String? | Valid phone | null | Contact phone |
| `passenger_type` | String | "ADULT", "CHILD", "INFANT" | "ADULT" | Traveler type |
| `associated_adult_id` | String? | Required if type=INFANT | null | Adult passenger carrying infant |

**Constraints**: Infant count ≤ adult count. Children: 2–12 years. Infants: ≤ 2 years.

### 5.9 `Booking`
**Purpose**: A confirmed reservation. Central entity tying passengers, flights, and payment together.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `booking_id` | String (UUID) | Auto-generated | — | Unique identifier |
| `booking_reference` | String | 6 alphanumeric chars | — | Airline PNR/locator code (e.g., "ABC123") |
| `status` | String | Enum: "PENDING", "BOOKED", "TICKETED", "CANCELLED", "REFUNDED", "FAILED", "FLOWN" | "PENDING" | Current booking state |
| `offer_id` | String | Must reference a FlightOffer | — | The offer this booking originated from |
| `flight_id` | String | Must reference a Flight | — | The booked flight |
| `fare_class_code` | String | Must reference a FareClass | — | Booked fare class |
| `passenger_ids` | List[String] | ≥ 1, ≤ 9 | — | Passengers on this booking |
| `ancillary_ids` | List[String] | — | [] | Added ancillary services |
| `total_price` | Decimal | ≥ 0 | — | Total amount due/paid |
| `amount_paid` | Decimal | 0 ≤ amount_paid ≤ total_price | 0 | Amount already paid |
| `currency` | String | ISO 4217 | "USD" | Currency |
| `payment_id` | String? | Must reference a Payment | null | Associated payment |
| `ticket_numbers` | List[String] | — | [] | Issued e-ticket numbers |
| `created_at` | DateTime | — | now | Creation timestamp |
| `ticketing_deadline` | DateTime | — | — | Must ticket by this time (24h after booking or before departure, whichever is earlier) |
| `segment_status` | String | Enum: "HK", "KK", "HL", "HX", "SC", "NS" | "HK" | Per-segment GDS status code |

**State transitions**: PENDING → BOOKED (on payment confirmed) → TICKETED (on ticket issued) → FLOWN (flight completed). BOOKED → CANCELLED or TICKETED → REFUNDED. Any → FAILED.

### 5.10 `Payment`
**Purpose**: Tracks payment processing for a booking.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `payment_id` | String (UUID) | Auto-generated | — | Unique identifier |
| `booking_id` | String | Must reference a Booking | — | Associated booking |
| `amount` | Decimal | > 0 | — | Transaction amount |
| `currency` | String | ISO 4217 | "USD" | Currency |
| `status` | String | "PENDING", "REQUIRES_ACTION", "SUCCEEDED", "FAILED", "REFUNDED" | "PENDING" | Payment status |
| `payment_method` | String | "CREDIT_CARD", "DEBIT_CARD", "WALLET" | — | Method used |
| `stripe_secret_key` | String? | — | null | Payment intent secret for client-side confirmation |
| `transaction_id` | String? | — | null | Provider transaction reference |
| `created_at` | DateTime | — | now | Timestamp |
| `refunded_amount` | Decimal | 0 ≤ refunded_amount ≤ amount | 0 | Amount refunded if any |

### 5.11 `AncillaryService`
**Purpose**: An add-on product (seat, bag, meal, priority) attachable to a booking.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `ancillary_id` | String (UUID) | Auto-generated | — | Unique identifier |
| `service_type` | String | Enum: "SEAT", "BAGGAGE", "MEAL", "PRIORITY_BOARDING", "LOUNGE_ACCESS", "TRAVEL_INSURANCE" | — | Type of service |
| `description` | String | Max 200 chars | — | Human-readable description |
| `price` | Decimal | ≥ 0 | — | Price in cents |
| `currency` | String | ISO 4217 | "USD" | Currency |
| `is_chargeable` | Boolean | — | true | Whether this service costs extra |
| `segment_index` | Integer | ≥ 0 | 0 | Which flight segment this applies to |
| `passenger_id` | String | Must reference a Passenger | — | Which passenger this is for |
| `seat_number` | String? | Format: row-letter (e.g., "14A") | null | Specific seat assignment if type=SEAT |

### 5.12 `CancellationQuote`
**Purpose**: A quote showing what a passenger would get back if they cancel.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `quote_id` | String (UUID) | Auto-generated | — | Unique identifier |
| `booking_id` | String | Must reference a Booking | — | Associated booking |
| `refund_amount` | Decimal | ≥ 0 | — | Amount refundable after fees |
| `penalty_amount` | Decimal | ≥ 0 | — | Cancellation/change fee deducted |
| `is_eligible_for_refund` | Boolean | — | — | Whether any refund is possible |
| `expires_at` | DateTime | — | — | Quote validity (15 minutes) |
| `fare_rules_applied` | List[String] | — | — | Which rules determined this quote |

---

## 6. Tools

### 6.1 `search_flights`
**Purpose**: Search for available flights between airports on a given date. Returns priced offers.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `origin` | String | Yes | — | Origin IATA airport code |
| `destination` | String | Yes | — | Destination IATA airport code |
| `departure_date` | String (date) | Yes | — | YYYY-MM-DD format |
| `passengers` | Dict | Yes | — | `{adults: int, children: int, infants: int}` |
| `return_date` | String (date)? | No | null | YYYY-MM-DD for round trips |
| `cabin_class` | String? | No | null | Filter: "ECONOMY", "BUSINESS", "FIRST", "PREMIUM_ECONOMY" |
| `max_price` | Integer? | No | null | Maximum price per traveler (in cents) |
| `max_results` | Integer | No | 20 | Max offers to return (1–250) |
| `currency` | String | No | "USD" | ISO 4217 currency code |

**Behavior**: Validates airports exist, date is not in past, route is flyable. Builds offers from matching flights, applying fare class availability and pricing. Each offer gets an `offer_id`, `total_price` (base + taxes + fees), and `expires_at` (current time + random 5–30 minutes).

**Returns**: `List[FlightOffer]` — sorted by total_price ascending.

**Errors**:
| Code | Condition |
|---|---|
| `INVALID_AIRPORT` | Origin or destination not found |
| `NO_ROUTE` | No route exists between these airports |
| `PAST_DATE` | Departure date is before today |
| `TOO_MANY_PASSENGERS` | Total seated passengers > 9 |
| `INFANTS_EXCEED_ADULTS` | More infants than adults |

### 6.2 `price_offer`
**Purpose**: Verify a flight offer's current availability and get a guaranteed price snapshot with fare rules.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `offer_id` | String | Yes | — | The offer ID from search_flights |

**Behavior**: Looks up the offer. Checks if offer has expired (expires_at > now). Checks if flight still has available seats in the fare class. Returns updated pricing, fare rules, and a `changes` block if any pricing adjustments occurred since search. Simulates ±5% price fluctuation with 15% probability.

**Returns**: `{offer_id, flight_id, fare_class_code, total_price, base_price, taxes, fees, fare_rules, changes (nullable), expires_at (updated)}`

**Errors**:
| Code | Condition |
|---|---|
| `OFFER_EXPIRED` | Offer has expired and is no longer valid |
| `OFFER_NOT_FOUND` | Invalid offer_id |
| `SEATS_UNAVAILABLE` | Fare class is now sold out |

### 6.3 `create_booking`
**Purpose**: Reserve seats and create a booking with passenger details.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `offer_id` | String | Yes | — | Verified offer ID |
| `passengers` | List[Dict] | Yes | — | Array of passenger objects (see Passenger entity fields) |
| `contact_email` | String | Yes | — | Booking contact email |
| `contact_phone` | String? | No | null | Booking contact phone |

**Each passenger dict**: `{first_name, last_name, date_of_birth, gender, passenger_type, passport_number?, passport_expiry?, nationality?, email?, phone?, associated_adult_id?}`

**Behavior**:
1. Validates offer is still valid (not expired, seats available)
2. Validates all passenger data completeness and constraints
3. Validates fare class advance_purchase_days requirement
4. Checks ticketing deadline (24h after booking or 3h before departure, whichever earlier)
5. Creates Booking with status BOOKED, generates 6-char alphanumeric booking reference
6. Creates Payment with status PENDING
7. Decrements available_seats for the fare class on the flight
8. Returns booking details

**Returns**: `{booking_id, booking_reference, status, offer_id, flight_id, passengers, total_price, currency, ticketing_deadline, payment_id}`

**Errors**:
| Code | Condition |
|---|---|
| `OFFER_EXPIRED` | Offer expired before booking |
| `SEATS_UNAVAILABLE` | Fare class sold out |
| `INVALID_PASSENGER_DATA` | Missing required fields or validation failures |
| `ADVANCE_PURCHASE_NOT_MET` | Booking date too close to departure for this fare |
| `INFANT_WITHOUT_ADULT` | Infant passenger without associated adult |
| `TOO_MANY_PASSENGERS` | Total > 9 |

### 6.4 `get_available_ancillaries`
**Purpose**: List ancillary services available for a booking.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_id` | String | Yes | — | The booking ID |

**Behavior**: Returns seat maps (by aircraft type), baggage options (by fare class), meal choices, priority boarding, and lounge access options available for each passenger and segment.

**Returns**: `Dict` mapping segment_index → passenger_id → `List[AncillaryService]`

**Errors**:
| Code | Condition |
|---|---|
| `BOOKING_NOT_FOUND` | Booking ID invalid |
| `BOOKING_NOT_ACTIVE` | Booking is CANCELLED, REFUNDED, or FLOWN |

### 6.5 `add_ancillaries`
**Purpose**: Attach selected ancillary services to a booking (seats, bags, etc.).

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_id` | String | Yes | — | The booking ID |
| `ancillary_selections` | List[Dict] | Yes | — | `[{service_type, segment_index, passenger_id, seat_number?}]` |

**Behavior**: Validates each ancillary is available and not already taken. Adds services to booking. Updates total_price. Creates new payment intent if price changes.

**Returns**: `{booking_id, updated_total_price, ancillaries_added: int, payment_id (updated)}`

**Errors**:
| Code | Condition |
|---|---|
| `BOOKING_NOT_FOUND` | Booking ID invalid |
| `BOOKING_NOT_ACTIVE` | Booking not in BOOKED state |
| `SEAT_ALREADY_TAKEN` | Requested seat is occupied |
| `ANCILLARY_UNAVAILABLE` | Service no longer available |
| `INVALID_PASSENGER` | passenger_id not in booking |

### 6.6 `process_payment`
**Purpose**: Process payment for a booking.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_id` | String | Yes | — | The booking ID |
| `payment_method` | String | Yes | — | "CREDIT_CARD", "DEBIT_CARD", "WALLET" |
| `stripe_confirmation` | Dict? | No | null | Payment confirmation details (simulated) |

**Behavior**:
1. Validates booking is in BOOKED state
2. Validates payment hasn't already been processed
3. Simulates card processing (95% success rate)
4. On success: updates payment status to SUCCEEDED, sets amount_paid = total_price, updates booking status to BOOKED (confirmed)
5. On failure: sets payment status to FAILED, booking stays PENDING, available seats are NOT released (to simulate real hold logic)
6. Returns payment confirmation

**Returns**: `{payment_id, booking_id, status, amount, transaction_id, success}`

**Errors**:
| Code | Condition |
|---|---|
| `BOOKING_NOT_FOUND` | Invalid booking_id |
| `ALREADY_PAID` | Payment already processed |
| `BOOKING_EXPIRED` | Ticketing deadline has passed |
| `PAYMENT_FAILED` | Card declined or processing error |
| `PRICE_MISMATCH` | Amount paid doesn't match booking total |

### 6.7 `issue_ticket`
**Purpose**: Issue e-ticket numbers for all passengers on a confirmed booking.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_id` | String | Yes | — | The booking ID |

**Behavior**:
1. Validates booking is in BOOKED state and payment is SUCCEEDED
2. Generates 13-digit e-ticket numbers for each passenger (format: airline's IATA code + 10 digits + check digit)
3. Sets booking status to TICKETED
4. Sets ticketing timestamp

**Returns**: `{booking_id, status: "TICKETED", ticket_numbers: {passenger_id: ticket_number}, booking_reference}`

**Errors**:
| Code | Condition |
|---|---|
| `BOOKING_NOT_FOUND` | Invalid booking_id |
| `PAYMENT_NOT_CONFIRMED` | Payment hasn't succeeded |
| `ALREADY_TICKETED` | Tickets already issued |
| `TICKETING_DEADLINE_PASSED` | Can't ticket after deadline |

### 6.8 `get_booking`
**Purpose**: Retrieve full booking details and status.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_id` | String | Yes | — | Booking ID or booking reference |

**Behavior**: Returns full booking snapshot including all related entities (passengers, flight, payment, ancillaries, ticket numbers).

**Returns**: Full `Booking` object with nested entities.

**Errors**:
| Code | Condition |
|---|---|
| `BOOKING_NOT_FOUND` | Booking ID/reference not found |

### 6.9 `get_cancellation_quote`
**Purpose**: Get a quote showing refund value if the booking is cancelled.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_id` | String | Yes | — | The booking ID |

**Behavior**: Calculates refund amount based on:
1. Fare class refundability rules
2. Time until departure (closer to departure = higher penalty)
3. Whether ticket is issued vs not yet ticketed
4. EU261 consideration (if applicable — no extra here, just standard fare rules)
5. Ancillary services that are refundable

**Returns**: `CancellationQuote` with refund_amount, penalty_amount, breakdown.

**Errors**:
| Code | Condition |
|---|---|
| `BOOKING_NOT_FOUND` | Invalid booking ID |
| `BOOKING_ALREADY_CANCELLED` | Booking is already cancelled/refunded |
| `BOOKING_FLOWN` | Can't cancel a flown booking |

### 6.10 `cancel_booking`
**Purpose**: Cancel a booking and process refund.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_id` | String | Yes | — | The booking ID |
| `quote_id` | String | Yes | — | Cancellation quote ID (must be non-expired) |
| `confirm` | Boolean | Yes | — | Must be true to proceed |

**Behavior**:
1. Validates quote is not expired (15-min window)
2. Validates quote matches current booking state
3. Updates booking status to CANCELLED
4. If refundable: processes refund, creates payment refund record, sets booking status to REFUNDED
5. Releases seats back to flight availability
6. Cancels any associated ancillaries

**Returns**: `{booking_id, status, refund_amount, cancelled_ancillaries: int, booking_reference}`

**Errors**:
| Code | Condition |
|---|---|
| `BOOKING_NOT_FOUND` | Invalid booking ID |
| `QUOTE_EXPIRED` | Quote has expired, get a new one |
| `QUOTE_MISMATCH` | Quote doesn't match current booking state |
| `CONFIRMATION_REQUIRED` | confirm parameter not set to true |
| `ALREADY_CANCELLED` | Booking already cancelled |

### 6.11 `change_booking`
**Purpose**: Change the flight or fare class on an existing booking.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_id` | String | Yes | — | Existing booking ID |
| `new_offer_id` | String | Yes | — | New flight offer to change to |
| `passengers` | List[String] | Yes | — | Which passengers to change (all or subset) |

**Behavior**:
1. Validates booking is TICKETED or BOOKED
2. Validates fare class changeability rules
3. Calculates change fee (from original fare class rules)
4. Validates new offer is valid and has seats
5. Creates change transaction: old booking segments updated, new segments added
6. Processes price difference (refund or charge additional)
7. Updates booking reference if needed

**Returns**: `{booking_id, new_booking_reference?, change_fee, price_difference, status, new_flight_details}`

**Errors**:
| Code | Condition |
|---|---|
| `BOOKING_NOT_FOUND` | Invalid booking ID |
| `BOOKING_CANNOT_CHANGE` | Fare is non-changeable |
| `OFFER_EXPIRED` | New offer has expired |
| `CHANGE_FEE_UNPAID` | Change fee must be paid |

### 6.12 `list_bookings`
**Purpose**: List all bookings with optional filters.

**Parameters**:
| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `status` | String? | No | null | Filter by status ("BOOKED", "TICKETED", etc.) |
| `airline_code` | String? | No | null | Filter by airline |
| `date_from` | String? | No | null | Created after this date |
| `date_to` | String? | No | null | Created before this date |
| `limit` | Integer | No | 20 | Max results (1–100) |

**Behavior**: Returns bookings matching filters, sorted by created_at descending.

**Returns**: `List[BookingSummary]` (summary: booking_id, reference, status, flight_number, origin, destination, date, passenger_count, total_price)

---

## 7. Complexity Design

### Resource Lifecycles

**Flight lifecycle** (managed by environment, internal):
```
SCHEDULED → BOARDING → DEPARTED → ARRIVED
    ↓                                          
  CANCELLED / DELAYED (any state)
```

**Booking lifecycle** (managed by agent actions):
```
PENDING ──→ BOOKED ──→ TICKETED ──→ FLOWN (automatic after flight arrives)
   │            │           │
   │            │           └──→ REFUNDED (cancel after ticketing + refundable fare)
   │            │
   │            └──→ CANCELLED (cancel before ticketing, non-refundable or partial)
   │
   └──→ FAILED (payment failed after 3 retries, or ticketing deadline passed)
```

**Payment lifecycle**:
```
PENDING → REQUIRES_ACTION → SUCCEEDED
                              ↓
                           REFUNDED (on cancellation)
   ↓
FAILED
```

### Rules (Condition → Outcome Policies)

**R1 — Fare Class Advance Purchase**: If `booking_date - departure_date < fare_class.advance_purchase_days`, the offer is not bookable. Agent must select a different fare class or wait.

**R2 — Minimum Stay Enforcement**: On round-trip bookings, if `return_date - departure_date < fare_class.min_stay_days`, the booking is rejected. The agent must either extend the trip or choose a fare without minimum stay.

**R3 — Maximum Stay Enforcement**: On round-trip bookings, if `return_date - departure_date > fare_class.max_stay_days`, the booking is rejected.

**R4 — Blackout Dates**: If travel date falls within a fare class's blackout_dates, that fare cannot be used. Agent must pick another date or another fare class.

**R5 — Ticketing Deadline**: If `now > ticketing_deadline`, no ticket can be issued. The booking is automatically cancelled (with applicable penalties). Ticketing deadline = min(booking_created_at + 24h, departure_datetime - 3h).

**R6 — Offer Expiration**: Every `FlightOffer` has an `expires_at` field (5–30 minutes from creation). Any operation using an expired offer returns `OFFER_EXPIRED`. Agent must re-search.

**R7 — Price Fluctuation Simulation**: With 15% probability when calling `price_offer`, the price changes by ±5% from the search result. The `changes` block reports the delta. Agent must acknowledge the change to proceed.

**R8 — Payment Retry Limit**: If `process_payment` fails, the agent may retry up to 2 more times (3 total attempts). After 3 failures, the booking transitions to FAILED state and seats are released.

**R9 — Infant Constraints**: Infants (≤2 years) must be associated with an adult passenger. Number of infants cannot exceed number of adults. Infants do not have separate seats.

**R10 — Seat Selection Constraint**: Exit row seats require passenger age ≥ 15. Only one passenger per seat. Seats adjacent to minors (≤12) can only be assigned to their associated adults.

**R11 — EU261 Eligibility**: If a flight is cancelled or arrives >3 hours late and the route touches EU airspace, passengers are entitled to compensation: €250 (≤1500km), €400 (1500-3500km), €600 (>3500km). Exception for extraordinary circumstances (weather, ATC strikes, security risks — simulated with 20% probability).

**R12 — Non-Refundable Ancillaries**: Seat selection and priority boarding fees are non-refundable after ticketing. Bags and insurance may be refundable if cancelled before departure.

**R13 — Same-Airline Change Rule**: Changing to a different airline is not permitted on the same booking. Agent must cancel and rebook.

**R14 — Bundle Logic**: Some fare classes include specific ancillaries (e.g., "Economy Flex" includes 2 bags and free seat selection). Adding duplicate chargeable ancillaries that conflict with included ones is not allowed.

**R15 — Group Booking Constraints**: A single booking can have max 9 passengers total. For groups of 10+, agents would need to create multiple bookings (simulated limit).

### Dependencies (Cross-Entity Checks)

**D1 — Booking → Offer → Flight → Aircraft**: A booking must reference a valid offer. An offer must reference a valid flight. A flight must reference a valid aircraft. All must have matching details (origin, destination, dates).

**D2 — Booking → Payment → Ticket**: `issue_ticket` depends on `process_payment` succeeding first. No ticket can be issued without a successful payment.

**D3 — Ancillaries → Booking**: `add_ancillaries` can only be called on a BOOKED (not yet TICKETED) booking. After ticketing, ancillaries can only be modified through airline-specific rules.

**D4 — Cancellation → Quote**: `cancel_booking` requires a valid, non-expired `CancellationQuote` obtained via `get_cancellation_quote`. The quote must match the current booking state.

**D5 — Change → Offer → Price**: `change_booking` requires a new valid offer. The new offer's price determines whether additional payment or refund is due.

**D6 — Passenger → Booking → Payment**: All passengers must be linked to the booking before payment. After payment, new passengers cannot be added to an existing booking (would require cancel + rebook).

**D7 — Aircraft → Flight → Seat Availability**: Seat selection for a flight depends on the aircraft's seat map. Available seats are tracked per fare class. A seat once assigned cannot be reassigned to another passenger on the same flight.

**D8 — Booking → Flight Status → Cancellation Rules**: If the flight status is "CANCELLED" by the airline, cancellation penalties are waived (full refund). If the flight is on time and the passenger cancels, fare class penalties apply.

**D9 — Payment → Currency Consistency**: All payments for a booking must be in the same currency as the original offer.

**D10 — Ticketing → Booking State**: `issue_ticket` requires `payment.status == "SUCCEEDED"` AND `booking.status == "BOOKED"`. If either precondition fails, ticket issuance is rejected.

### Constraints (Field-Level Limits)

**C1 — Max Passengers per Booking**: 9 seated travelers (adults + children). Infants (lap children) are additional but ≤ adults.

**C2 — Min Passenger Age for Solo Travel**: Passengers under 12 must be accompanied by a passenger aged ≥15 on the same booking. Passengers under 2 cannot travel alone.

**C3 — Fare Class Availability Display**: `available_seats` is capped at 9 per GDS convention. If more than 9 seats are available, display shows 9. If ≤9, shows exact count.

**C4 — Price Precision**: All prices are in cents (integer). Display precision: 2 decimal places in major currency units (e.g., $123.45 = 12345 cents).

**C5 — Booking Reference Format**: 6-character alphanumeric (uppercase letters + digits), excluding ambiguous characters (I, O, Q, S, Z, 0, 1).

**C6 — Ticket Number Format**: 13 digits: 3-digit airline code (IATA numeric) + 10-digit serial number (leading zeros allowed) + check digit. Unique across all issued tickets.

**C7 — Advance Purchase Maximum**: Max 365 days before departure. You cannot book more than one year in advance.

**C8 — Offer Lifetime**: Minimum 5 minutes, maximum 30 minutes from creation. Offers cannot be refreshed — only re-searched.

**C9 — Cancellation Quote Lifetime**: 15 minutes from generation. After that, agent must request a new quote.

**C10 — Currency Restriction**: Only "USD", "EUR", "GBP", "JPY", "AUD", "CAD" are supported currencies.

**C11 — Name Length Limits**: `first_name` and `last_name` each max 100 characters. Combined max 200 characters.

**C12 — Infant vs Child Age Boundary**: On departure date, infant = 0–2 years inclusive. Child = 3–11 years inclusive. Adult = 12+ years. If a passenger turns 3 during a round trip, they must be booked as child for all segments.

---

## 8. Reference Data

### 8.1 Airports (20 entries)

| IATA Code | Name | City | Country | Timezone |
|---|---|---|---|---|
| JFK | John F. Kennedy International Airport | New York | US | America/New_York |
| LHR | London Heathrow Airport | London | GB | Europe/London |
| CDG | Charles de Gaulle Airport | Paris | FR | Europe/Paris |
| FRA | Frankfurt Airport | Frankfurt | DE | Europe/Berlin |
| DXB | Dubai International Airport | Dubai | AE | Asia/Dubai |
| SIN | Singapore Changi Airport | Singapore | SG | Asia/Singapore |
| HKG | Hong Kong International Airport | Hong Kong | HK | Asia/Hong_Kong |
| NRT | Narita International Airport | Tokyo | JP | Asia/Tokyo |
| LAX | Los Angeles International Airport | Los Angeles | US | America/Los_Angeles |
| ORD | O'Hare International Airport | Chicago | US | America/Chicago |
| SFO | San Francisco Intl Airport | San Francisco | US | America/Los_Angeles |
| MIA | Miami International Airport | Miami | US | America/New_York |
| AMS | Amsterdam Airport Schiphol | Amsterdam | NL | Europe/Amsterdam |
| BOM | Chhatrapati Shivaji Intl Airport | Mumbai | IN | Asia/Kolkata |
| SYD | Sydney Kingsford Smith Airport | Sydney | AU | Australia/Sydney |
| PEK | Beijing Capital International Airport | Beijing | CN | Asia/Shanghai |
| IST | Istanbul Airport | Istanbul | TR | Europe/Istanbul |
| DOH | Hamad International Airport | Doha | QA | Asia/Qatar |
| DEL | Indira Gandhi International Airport | Delhi | IN | Asia/Kolkata |
| BKK | Suvarnabhumi Airport | Bangkok | TH | Asia/Bangkok |

### 8.2 Airlines (10 entries)

| Code | Name | Alliance | Base Airport |
|---|---|---|---|
| AA | American Airlines | ONEWORLD | ORD |
| BA | British Airways | ONEWORLD | LHR |
| AF | Air France | SKYTEAM | CDG |
| LH | Lufthansa | STAR_ALLIANCE | FRA |
| EK | Emirates | None | DXB |
| SQ | Singapore Airlines | STAR_ALLIANCE | SIN |
| CX | Cathay Pacific | ONEWORLD | HKG |
| JL | Japan Airlines | ONEWORLD | NRT |
| QR | Qatar Airways | ONEWORLD | DOH |
| TK | Turkish Airlines | STAR_ALLIANCE | IST |

### 8.3 Aircraft Fleet (10 entries)

| Code | Model | Total Capacity | Economy | Premium Eco | Business | First | Range (km) |
|---|---|---|---|---|---|---|---|
| 320 | Airbus A320 | 180 | 150 | 0 | 30 | 0 | 6100 |
| 321 | Airbus A321 | 220 | 190 | 0 | 30 | 0 | 7400 |
| 333 | Airbus A330-300 | 300 | 235 | 0 | 65 | 0 | 11750 |
| 738 | Boeing 737-800 | 175 | 150 | 0 | 25 | 0 | 5436 |
| 772 | Boeing 777-200ER | 314 | 230 | 0 | 56 | 28 | 14260 |
| 773 | Boeing 777-300ER | 396 | 304 | 0 | 68 | 24 | 13650 |
| 788 | Boeing 787-8 | 242 | 182 | 0 | 42 | 18 | 13620 |
| 789 | Boeing 787-9 | 290 | 220 | 0 | 48 | 22 | 14140 |
| 380 | Airbus A380 | 555 | 400 | 0 | 100 | 55 | 14800 |
| E75 | Embraer E175 | 80 | 64 | 0 | 16 | 0 | 3704 |

### 8.4 Fare Classes (12 entries)

| Code | Cabin | Name | Base Price (USD) | Refundable | Changeable | Change Fee | Cancel Fee | Adv Purchase | Min Stay | Max Stay | Bags | Elig Upgrade |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| F | FIRST | First Full-Fare | 500000 | true | true | 0 | 0 | 0 | 0 | 365 | 3 | false |
| J | BUSINESS | Business Flex | 250000 | true | true | 0 | 0 | 0 | 0 | 365 | 2 | false |
| D | BUSINESS | Business Saver | 180000 | false | true | 5000 | 10000 | 3 | 0 | 60 | 2 | false |
| W | PREMIUM_ECONOMY | Premium Flex | 120000 | true | true | 3000 | 5000 | 0 | 0 | 365 | 2 | true |
| Y | ECONOMY | Economy Full-Fare | 80000 | true | true | 0 | 0 | 0 | 0 | 365 | 2 | true |
| B | ECONOMY | Economy Standard | 55000 | false | true | 7500 | 15000 | 0 | 0 | 90 | 1 | true |
| M | ECONOMY | Economy Flex | 42000 | false | true | 10000 | 20000 | 1 | 0 | 45 | 1 | false |
| H | ECONOMY | Economy Value | 32000 | false | false | 20000 | 25000 | 3 | 0 | 30 | 1 | false |
| Q | ECONOMY | Economy Saver | 25000 | false | false | 0 | 0 | 7 | 0 | 21 | 0 | false |
| K | ECONOMY | Economy Promo | 18000 | false | false | 0 | 0 | 14 | 3 | 14 | 0 | false |
| V | ECONOMY | Economy SuperSaver | 12000 | false | false | 0 | 0 | 21 | 7 | 7 | 0 | false |
| L | ECONOMY | Economy Lite | 8000 | false | false | 0 | 0 | 30 | 0 | 7 | 0 | false |

### 8.5 Routes (20 entries)

| Origin | Destination | Distance (km) | Duration (min) |
|---|---|---|---|
| JFK | LHR | 5548 | 420 |
| LHR | CDG | 348 | 60 |
| CDG | FRA | 449 | 75 |
| FRA | DXB | 4895 | 360 |
| DXB | SIN | 5846 | 420 |
| SIN | HKG | 2585 | 210 |
| HKG | NRT | 2962 | 240 |
| NRT | LAX | 8773 | 570 |
| LAX | SFO | 543 | 80 |
| SFO | ORD | 2963 | 240 |
| ORD | MIA | 1928 | 180 |
| MIA | JFK | 1738 | 165 |
| LHR | AMS | 370 | 65 |
| AMS | IST | 2193 | 195 |
| IST | DXB | 3040 | 260 |
| DOH | SIN | 6795 | 480 |
| BOM | BKK | 3014 | 210 |
| BKK | SIN | 1418 | 150 |
| SYD | SIN | 6281 | 480 |
| PEK | HKG | 1997 | 195 |

### 8.6 GDS Segment Status Codes (simplified set)

| Code | Meaning | Applicable Context |
|---|---|---|
| HK | Holding Confirmed | Flight segment is confirmed by carrier |
| KK | Carrier Confirmed | Confirmed with schedule details |
| HL | Waitlisted | Passenger is on waitlist |
| HX | Cancelled | Segment cancelled |
| SC | Schedule Change | Flight time changed by carrier |
| NS | No Show | Passenger didn't board |
| UC | Unable to Confirm | Cannot confirm or waitlist |

### 8.7 Blackout Dates Sample (per FareClass)

| Fare Class | Blackout Dates |
|---|---|
| K (Economy Promo) | Dec 15 – Jan 5 (holiday), Jul 1 – Jul 7 (summer peak) |
| V (Economy SuperSaver) | Dec 20 – Jan 3, Nov 20 – Nov 30 (Thanksgiving week) |
| L (Economy Lite) | Dec 15 – Jan 10, Jun 15 – Aug 25 (entire summer) |

---

## 9. Sources

| URL | What it contributed |
|---|---|
| `docs.liteapi.travel/docs/build-a-flight-booking-experience` | Complete booking flow: Search → Verify → Prebook → Extras → Pay → Book → Confirm. Hard dependencies between steps, offer expiration, payment lifecycle, price change handling. |
| `docs.liteapi.travel/reference/post_flights-prebooks` | Prebook API fields, payment intent creation, transactionId handling, servicesAttachable concept. |
| `developers.amadeus.com/self-service/category/flights/api-doc/flight-create-orders` | Flight Create Orders API — final booking step, booking reference generation, PNR creation. |
| `developers.amadeus.com/self-service/apis-docs/guides/developer-guides/resources/flights/` | Full Amadeus flight API ecosystem — Flight Offers Search, Flight Offers Price, Flight Create Orders, Seatmap Display, fares, multi-city search, passenger types, fare rules. |
| `github.com/amadeus4dev/amadeus-open-api-specification/blob/main/spec/json/FlightOffersSearch_v2_swagger_specification.json` | OpenAPI spec with all entity definitions: FlightSegment, FlightEndPoint, Price, Fee, Tax, TravelerInfo, SearchCriteria, FareRules, aircraft equipment codes, cabin restrictions. |
| `developer.travelport.com/docs/flights/guides/fare-rules-guide` | Fare rule types (long/short/structured), when to request rules, ATPCO categories, change/cancel penalties. |
| `atpco.net/single-blog/what-are-atpco-fare-rules-categories` | Full 33-category ATPCO fare rules framework explanation. |
| `travomatrix.mintlify.app/api/flights/booking/status` | Formal booking state machine: PENDING → BOOKED → TICKETED → CANCELLED → REFUNDED → FAILED → FLOWN. |
| `support.travelport.com/webhelp/uapi/Content/Air/Shared_Air_Topics/PNR_Status_Codes.htm` | Exhaustive list of GDS segment status codes (HK, KK, HL, HX, SC, NS, etc.) |
| `en.wikipedia.org/wiki/Fare_basis_code` | Fare basis code structure, booking class letters, fare construction, child/infant codes. |
| `nerdwallet.com/travel/learn/guide-airline-fare-classes` | Practical explanation of fare classes and booking codes (Y, B, M, H, Q, K, V, etc.) |
| `thepointsguy.com/guide/airline-fare-classes` | Fare class meaning, refundability, upgrade eligibility by booking code. |
| `europa.eu/youreurope/citizens/travel/passenger-rights/air/index_en.htm` | EU261 regulation: compensation tiers, cancellation/delay rights, extraordinary circumstances. |
| `en.wikipedia.org/wiki/Air_Passengers_Rights_Regulation` | EU261 legal framework, €250/€400/€600 compensation tiers by distance. |
| `flugzeuginfo.net/table_accodes_iata_en.php` | IATA aircraft equipment codes (320, 321, 333, 738, 772, 773, 788, 789, 380, etc.) |
| `www.iata.org/en/publications/directories/code-search` | Official IATA airline and airport code search. |
| `en.wikipedia.org/wiki/List_of_airline_codes` | Airline IATA two-letter codes and names. |
| `github.com/perewaripere/otaip` | Real OTA IP encoding: ATPCO fare rules (Cat 1-33), NUC/ROE, BSP reconciliation, ADM checks, IRROPS rebooking, EU261, void window enforcement — validated the complexity treatment. |
| `stackoverflow.com/questions/77102018/` | Amadeus ticketingAgreement options in Create Orders — ticketing deadline and agreement details. |
| `developers.amadeus.com/blog/tutorial-booking-engine-amadeus-flight-booking-api` | Tutorial confirming the 3-step flow: Search → Price → Create Order. |