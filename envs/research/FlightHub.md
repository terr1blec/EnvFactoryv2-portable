## 1. Existing-Environment Analysis

**This is the first environment — no existing environments exist to compare against.** 

The available domains are: *general, resource, social_media, finance, academic, legal, health, business, security, ip, code, energy, environment, agriculture, travel, film, gaming.*

Since this is a greenfield design, I evaluated which domain provides the richest real-world API foundation for layered complexity. The **travel** domain stands out because:
- It has battle-tested, mature APIs (Amadeus GDS, Sabre, Travelport, Expedia Rapid) with decades of production use
- It involves multiple entity types with complex lifecycles (flight offers, orders, travelers, ancillaries, payments)
- It has natural state machines (search → price → book → ticket → cancel/change)
- It supports rich cross-entity dependencies (inventory availability ↔ pricing, traveler documents ↔ booking, payment ↔ ticketing)
- The domain is universally understood, making it ideal for the first environment
- No existing travel environment exists

## 2. Proposed Research Directions

### Candidate A: FlightHub — Flight Booking & Reservation System
**Domain:** travel  
A flight booking engine inspired by the Amadeus GDS APIs. Covers flight search, fare pricing, order creation with traveler details, ancillaries (baggage, seats), order management (retrieve, cancel), and ticketing.

### Candidate B: StayHub — Hotel Reservation System
**Domain:** travel  
A hotel booking platform inspired by Expedia Rapid and Amadeus Hotel APIs. Covers property search, room/rate shopping with live availability, price checking, booking with payment, cancellation policies (tiered, non-refundable date ranges), hold-and-resume, and hard changes.

### Candidate C: TravelCore — Unified Trip Booking Platform
**Domain:** travel  
A combined flight + hotel booking system where users can search and book flights, hotels, or package both. Adds complexity of cross-product dependencies (e.g., booking a hotel requires a valid flight itinerary, or vice versa).

### COMMITTED DIRECTION: FlightHub
**Domain:** travel

**Why FlightHub wins:**
- **Richer state machine**: Flights have a more nuanced lifecycle than hotels — offers expire, prices change between search and booking, tickets must be issued after booking, ancillaries (baggage, seats) are per-traveler-per-segment.
- **More entities with deeper nesting**: FlightOffer → multiple itineraries → multiple segments → multiple travelers → multiple ancillary services. This nesting creates natural complexity.
- **Strict timing constraints**: Connection times, ticketing deadlines, advance purchase requirements, departure/arrival timezone handling.
- **Real-world criticality**: Pricing discrepancies between search and booking must be surfaced; offers are time-sensitive and expire; inventory can sell out between steps. These are realistic, not arbitrary.
- **First-mover advantage**: Travel is a rich, underexplored domain in this environment set, and FlightHub provides the strongest foundation.

## 3. Overview

**FlightHub** is a flight booking platform that allows users to search for flights, confirm pricing, add ancillary services (checked bags, seat selection), create bookings with traveler information and payment, manage orders (retrieve, cancel, ticket), and handle exceptions like offer expiry, price changes, and inventory loss.

The core workflow mirrors the real-world Amadeus GDS flow:
1. **Search** → Find available flight offers by origin/destination/dates/travelers
2. **Price** → Validate a selected offer against live inventory; recalculate price; add ancillaries
3. **Book** → Create a flight order with traveler details, documents, contact info, and payment
4. **Manage** → Retrieve order details, cancel bookings, view history
5. **Ticket** → Issue e-tickets for confirmed orders

**Core resources:**
- **FlightOffer** — A search result containing one or more itineraries, each with segments, pricing per traveler, and fare details. Offers are time-sensitive and expire.
- **FlightOrder** — A confirmed booking with PNR/record locator, linked travelers, payment status, and ticketing state.
- **Traveler** — Personal details, contact info, and travel documents (passport, visa) for each passenger.
- **AncillaryService** — Additional services like checked baggage and seat assignments.
- **Payment** — Payment details including card brand, amount, currency.

## 4. Research Findings

### API Workflow (from Amadeus Documentation)

**Phase 1 — Flight Offers Search (GET /v2/shopping/flight-offers)**
- Query params: `originLocationCode`, `destinationLocationCode`, `departureDate`, `returnDate`, `adults` (1-9), `children` (0-9), `infants` (0-9, ≤ adults), `travelClass` (ECONOMY, PREMIUM_ECONOMY, BUSINESS, FIRST), `includedAirlineCodes`, `excludedAirlineCodes`, `nonStop`, `currencyCode`, `maxPrice`, `max`
- Returns array of `FlightOffer` objects. Each offer has: `id`, `source`, `instantTicketingRequired`, `nonHomogeneous`, `lastTicketingDateTime`, `itineraries[]`, `price`, `travelerPricings[]`
- Each itinerary has `segments[]` with `departure` (iataCode, terminal, at), `arrival` (iataCode, terminal, at), `carrierCode`, `number`, `aircraft.code`, `operating.carrierCode`, `duration`, `stops[]`
- Price contains: `currency`, `total`, `base`, `fees[]`, `taxes[]`, `refundableTaxes`, `grandTotal`, `billingCurrency`

**Phase 2 — Flight Offers Price (POST /v1/shopping/flight-offers/pricing)**
- Accepts a flight-offer array (must reuse exact JSON from search — never reconstruct)
- Optional: `additionalServices` (chargeableCheckedBags.quantity, chargeableSeat), `payments` (brand)
- Revalidates availability, recalculates fare, validates ancillaries, returns updated pricing
- Returns `bookingRequirements` (emailRequired, mobilePhoneRequired, etc.)

**Phase 3 — Flight Create Orders (POST /v1/booking/flight-orders)**
- Requires: priced flight-offer, traveler array with personal details
- Traveler fields: `id`, `dateOfBirth`, `name` (firstName, lastName), `gender`, `contact` (emailAddress, phones[] with deviceType, countryCallingCode, number), `documents[]` (documentType, number, expiryDate, issuanceCountry, nationality, holder)
- Returns: flight-order with `id` (record locator), `associatedRecords[]`, `flightOffers[]`, `travelers[]`

**Phase 4 — Flight Order Management**
- GET /v1/booking/flight-orders/{orderId} — Retrieve order status and details
- DELETE /v1/booking/flight-orders/{orderId} — Cancel order
- POST /v1/booking/flight-orders/{orderId}/ticketing — Issue e-tickets

**Key constraints from Amadeus errors:**
- Total seated travelers (adults + children) ≤ 9
- Infants ≤ adults (infants travel on adult laps)
- `includedAirlineCodes` and `excludedAirlineCodes` are mutually exclusive
- Offers expire — `lastTicketingDateTime` must be respected
- Pricing must happen before booking — cannot use search pricing directly

### State Machine (from Amadeus Quick Connect and industry sources)

**FlightOffer lifecycle:**
```
SEARCHED → PRICED → EXPIRED
              ↓
           BOOKED → TICKETED
              ↓
           CANCELLED
```

**FlightOrder states:**
- `CREATED` — Order created but not yet ticketed
- `CONFIRMED` — Booking confirmed with airline (PNR issued)
- `TICKETED` — E-tickets issued
- `CANCELLED` — Booking cancelled
- `REFUNDED` — Cancelled with refund processed

### Ancillary Services
- **Checked baggage**: `chargeableCheckedBags.quantity` (number of bags)
- **Seat selection**: `chargeableSeatNumber` (e.g., "8A")
- Ancillaries are per-traveler, attached to `travelerPricings`
- Seat and bag availability is validated during pricing
- Modifying ancillaries requires re-pricing

### Payment Processing (from Expedia Rapid)
- Payment types: `customer_card`, `virtual_card`, `corporate_card`, `affiliate_collect`
- Required: card number, security code, expiration month/year, billing contact (given_name, family_name, email, phone, address)
- Strong Customer Authentication (SCA) compliance possible
- `tax_registration_number` required for INR/BRL bookings

### Cancellation Policies (from Expedia Rapid, adapted for flights)
- `cancel_penalties` array with `start`, `end`, and penalty type (amount, nights, percent)
- `nonrefundable_date_ranges` for dates that are always non-refundable
- Tiered penalties possible (different penalty amounts for different time windows)
- `refundable` flag: true/false/partially_refundable
- `cancel_refund` object shows refund amount upon cancellation

## 5. Entities

### Airport
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `code` | string | Regex: `[A-Z]{3}`, required | — | IATA airport code (e.g., "JFK") |
| `name` | string | max 100 chars, required | — | Full airport name |
| `city` | string | max 50 chars, required | — | City name |
| `country` | string | ISO 3166-1 alpha-2, required | — | Country code |
| `timezone` | string | IANA timezone, required | — | e.g., "America/New_York" |

### Airline
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `code` | string | Regex: `[0-9A-Z]{2}`, required | — | IATA airline code (e.g., "AA") |
| `name` | string | max 100 chars, required | — | Full airline name |
| `alliance` | string | enum: "STAR_ALLIANCE", "ONEWORLD", "SKYTEAM", "NONE" | "NONE" | Airline alliance |

### FlightOffer
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `id` | string | Auto-generated, unique | — | Offer identifier |
| `source` | string | enum: "GDS", "NDC" | "GDS" | Source of the offer |
| `instant_ticketing_required` | boolean | — | false | Whether ticket must be issued immediately |
| `non_homogeneous` | boolean | — | false | Whether travelers may be on different fare classes |
| `last_ticketing_date_time` | datetime | ISO 8601 | — | Deadline by which ticket must be issued |
| `itineraries` | array of Itinerary | min 1, max 2 | — | One-way (1) or round-trip (2) itineraries |
| `price` | Price | required | — | Pricing information |
| `traveler_pricings` | array of TravelerPricing | min 1, max 9 | — | Per-traveler pricing breakdown |
| `created_at` | datetime | Auto | — | When the offer was generated |
| `expires_at` | datetime | Auto (last_ticketing_date_time) | — | When the offer expires |

### Itinerary
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `id` | string | Auto-generated | — | Itinerary identifier |
| `duration` | string | ISO 8601 duration | — | Total journey time (e.g., "PT8H30M") |
| `segments` | array of Segment | min 1 | — | Flight segments composing the itinerary |

### Segment
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `id` | string | Auto-generated | — | Segment identifier |
| `carrier_code` | string | Regex: `[0-9A-Z]{2}` | — | Marketing airline IATA code |
| `flight_number` | string | max 4 chars | — | Flight number (e.g., "212") |
| `operating_carrier_code` | string | Regex: `[0-9A-Z]{2}` | — | Operating airline (may differ from marketing) |
| `departure_iata` | string | Regex: `[A-Z]{3}` | — | Departure airport code |
| `departure_terminal` | string | max 3 chars | — | Departure terminal |
| `departure_at` | datetime | ISO 8601 | — | Scheduled departure time (local) |
| `arrival_iata` | string | Regex: `[A-Z]{3}` | — | Arrival airport code |
| `arrival_terminal` | string | max 3 chars | — | Arrival terminal |
| `arrival_at` | datetime | ISO 8601 | — | Scheduled arrival time (local) |
| `duration` | string | ISO 8601 duration | — | Segment flight time |
| `aircraft_code` | string | Regex: `[a-zA-Z0-9]{3}` | — | IATA aircraft type code |
| `stops` | array of Stop | max 5 | [] | Intermediate stops (if any) |
| `co2_emissions` | array of Co2Emission | — | — | Carbon emissions data |

### Stop
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `iata_code` | string | Regex: `[A-Z]{3}` | — | Stop airport code |
| `duration` | string | ISO 8601 duration | — | Layover duration |
| `arrival_at` | datetime | ISO 8601 | — | Arrival time at stop (local) |
| `departure_at` | datetime | ISO 8601 | — | Departure time from stop (local) |

### Price
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `currency` | string | ISO 4217, required | "USD" | Currency code |
| `base` | string | Decimal, ≥ 0 | — | Fare without taxes/fees |
| `total` | string | Decimal, ≥ 0 | — | Total with taxes and fees |
| `grand_total` | string | Decimal, ≥ 0 | — | Total including ancillaries |
| `fees` | array of Fee | — | [] | Applicable fees (TICKETING, FORM_OF_PAYMENT, SUPPLIER) |
| `taxes` | array of Tax | — | [] | Applicable taxes |
| `refundable_taxes` | string | Decimal, ≥ 0 | "0.00" | Amount of refundable taxes |
| `billing_currency` | string | ISO 4217 | — | Currency used for billing |

### Fee
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `amount` | string | Decimal, ≥ 0 | — | Fee amount |
| `type` | string | enum: "TICKETING", "FORM_OF_PAYMENT", "SUPPLIER" | — | Fee category |

### Tax
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `amount` | string | Decimal, ≥ 0 | — | Tax amount |
| `code` | string | max 5 chars | — | Tax code (e.g., "MX", "YQ") |

### TravelerPricing
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `traveler_id` | string | Must reference a Traveler | — | References a traveler in the order |
| `traveler_type` | string | enum: "ADULT", "CHILD", "HELD_INFANT", "SEATED_INFANT" | — | Type of traveler |
| `fare_option` | string | enum: "STANDARD", "FLEXIBLE", "CORPORATE" | "STANDARD" | Fare type selected |
| `associated_adult_id` | string | Required if HELD_INFANT | — | Adult traveler this infant is associated with |
| `price` | Price | required | — | This traveler's portion of the price |
| `fare_details_by_segment` | array of FareDetail | min 1 | — | Per-segment fare breakdown |
| `additional_services` | AdditionalServices | — | — | Selected ancillaries (bags, seats) |

### FareDetail
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `segment_id` | string | Must reference a Segment | — | The segment this fare applies to |
| `cabin` | string | enum: "ECONOMY", "PREMIUM_ECONOMY", "BUSINESS", "FIRST" | "ECONOMY" | Cabin class |
| `fare_basis` | string | max 8 chars | — | Fare basis code (e.g., "Y26NR") |
| `class` | string | Regex: `[A-Z]` | — | Booking class code (e.g., "Y", "M", "B") |
| `is_allocated` | boolean | — | false | Whether seat is allocated |
| `allotment_details` | string | — | — | Allotment information |

### AdditionalServices
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `chargeable_checked_bags` | ChargeableBag | — | — | Paid baggage information |
| `chargeable_seat_number` | string | max 3 chars | — | Selected seat number (e.g., "8A") |

### ChargeableBag
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `quantity` | integer | min 0, max 9 | 0 | Number of checked bags |

### Traveler
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `id` | string | Auto-generated | — | Traveler identifier |
| `date_of_birth` | date | ISO 8601 date | — | Date of birth |
| `first_name` | string | max 50 chars, required | — | Given name |
| `last_name` | string | max 50 chars, required | — | Family name |
| `gender` | string | enum: "MALE", "FEMALE" | — | Gender |
| `email_address` | string | email format | — | Contact email |
| `phones` | array of Phone | min 0, max 3 | — | Contact phone numbers |
| `documents` | array of TravelDocument | min 0, max 3 | — | Travel documents (passport, visa) |

### Phone
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `device_type` | string | enum: "MOBILE", "LANDLINE", "FAX" | "MOBILE" | Phone type |
| `country_calling_code` | string | max 5 chars | — | Country code (e.g., "1", "44") |
| `number` | string | max 20 chars | — | Phone number |

### TravelDocument
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `document_type` | string | enum: "PASSPORT", "VISA", "ID_CARD", "KNOWN_TRAVELER" | "PASSPORT" | Document type |
| `number` | string | max 30 chars | — | Document number |
| `issuance_country` | string | ISO 3166-1 alpha-2 | — | Issuing country |
| `nationality` | string | ISO 3166-1 alpha-2 | — | Nationality |
| `expiry_date` | date | ISO 8601 date | — | Expiration date |
| `birth_place` | string | max 100 chars | — | Place of birth |
| `issuance_date` | date | ISO 8601 date | — | Date issued |
| `holder` | boolean | — | true | Whether the traveler is the document holder |

### FlightOrder
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `id` | string | Auto-generated, unique | — | Order/booking identifier |
| `record_locator` | string | 6 alphanumeric chars | — | PNR/airline record locator |
| `status` | string | enum: see state machine | "CREATED" | Current order status |
| `flight_offers` | array of FlightOffer | min 1 | — | The flight offers booked |
| `travelers` | array of Traveler | min 1, max 9 | — | Travelers on the booking |
| `payments` | array of Payment | min 1 | — | Payment information |
| `queued_for_ticketing` | boolean | — | false | Whether ticketing has been requested |
| `ticket_numbers` | array of string | — | [] | E-ticket numbers (after ticketing) |
| `creation_date_time` | datetime | ISO 8601, auto | — | When the order was created |
| `cancellation_info` | CancellationInfo | — | — | Cancellation details (if cancelled) |

### Payment
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `type` | string | enum: "CUSTOMER_CARD", "VIRTUAL_CARD", "CORPORATE_CARD", "AFFILIATE_COLLECT" | "CUSTOMER_CARD" | Payment method |
| `brand` | string | enum: "VISA", "MASTERCARD", "AMEX", "DINERS", "DISCOVER" | — | Card brand |
| `number` | string | min 13, max 19 chars | — | Masked card number (last 4 digits stored) |
| `expiration_month` | string | Regex: `(0[1-9]\|1[0-2])` | — | Expiration month |
| `expiration_year` | string | Regex: `20[2-9][0-9]` | — | Expiration year (e.g., "2027") |
| `billing_contact` | BillingContact | required | — | Billing address details |

### BillingContact
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `given_name` | string | max 50 chars | — | Cardholder first name |
| `family_name` | string | max 50 chars | — | Cardholder last name |
| `email` | string | email format | — | Cardholder email |
| `phone` | Phone | — | — | Cardholder phone |
| `address` | Address | required | — | Billing address |

### Address
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `line_1` | string | max 100 chars | — | Street address line 1 |
| `line_2` | string | max 100 chars | "" | Street address line 2 |
| `city` | string | max 50 chars | — | City |
| `state_province_code` | string | max 10 chars | — | State or province code |
| `postal_code` | string | max 10 chars | — | Postal/ZIP code |
| `country_code` | string | ISO 3166-1 alpha-2 | — | Country code |

### CancellationInfo
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `cancelled_at` | datetime | — | — | When the order was cancelled |
| `reason` | string | max 200 chars | — | Cancellation reason |
| `refund_amount` | string | Decimal, ≥ 0 | "0.00" | Refund amount processed |
| `refund_currency` | string | ISO 4217 | "USD" | Refund currency |
| `penalty_amount` | string | Decimal, ≥ 0 | "0.00" | Cancellation penalty charged |

### CancelPenalty
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `start` | datetime | ISO 8601 | — | Penalty window start |
| `end` | datetime | ISO 8601 | — | Penalty window end |
| `amount` | string | Decimal, ≥ 0 | — | Fixed penalty amount (if type=amount) |
| `nights` | integer | min 0 | — | Nights penalty (if type=nights) |
| `percent` | string | regex: `\d{1,3}%` | — | Percent penalty (if type=percent) |
| `currency` | string | ISO 4217 | "USD" | Penalty currency |

### Co2Emission
| Field | Type | Constraints | Default | Description |
|-------|------|-------------|---------|-------------|
| `weight` | integer | ≥ 0 | — | CO2 weight |
| `weight_unit` | string | enum: "KG", "LB" | "KG" | Unit of measurement |
| `cabin` | string | enum: TravelClass values | — | Cabin class for this emission calculation |

## 6. Tools

### search_flights
**Parameters:**
| Name | Type | Required | Default | Description |
|------|------|----------|---------|-------------|
| `origin` | string | Yes | — | IATA origin airport/city code (e.g., "JFK") |
| `destination` | string | Yes | — | IATA destination code (e.g., "LHR") |
| `departure_date` | string (date) | Yes | — | Departure date (YYYY-MM-DD) |
| `return_date` | string (date) | No | — | Return date for round-trip |
| `adults` | integer | No | 1 | Number of adults (1-9) |
| `children` | integer | No | 0 | Number of children (0-9) |
| `infants` | integer | No | 0 | Number of infants (0-9, must not exceed adults) |
| `travel_class` | string | No | — | Cabin class filter: ECONOMY, PREMIUM_ECONOMY, BUSINESS, FIRST |
| `airline_codes` | string | No | — | Comma-separated IATA airline codes to include |
| `excluded_airline_codes` | string | No | — | Comma-separated IATA airline codes to exclude |
| `non_stop` | boolean | No | false | Only show non-stop flights |
| `currency_code` | string | No | "USD" | Preferred currency (ISO 4217) |
| `max_price` | number | No | — | Maximum price per traveler |
| `max_results` | integer | No | 50 | Maximum number of offers to return |

**Behavior:** Searches for available flight offers based on criteria. Returns expired-dated offers with pricing and availability. Offers have a `last_ticketing_date_time` after which they cannot be used for booking.

**Returns:** List of FlightOffer objects with full itinerary, segment, and pricing details.

**Errors:** `INVALID_IATA_CODE` (400), `INVALID_DATE` (400), `TRAVELER_LIMIT_EXCEEDED` (400), `ORIGIN_DESTINATION_SAME` (400), `INCOMPATIBLE_FILTERS` (400, e.g., include + exclude airline), `NO_OFFERS_FOUND` (404)

---

### price_flight_offer
**Parameters:**
| Name | Type | Required | Default | Description |
|------|------|----------|---------|-------------|
| `offer_id` | string | Yes | — | ID of a flight offer returned by search |
| `traveler_ids` | array of string | Yes | — | IDs of travelers who will be on this booking |
| `additional_services` | object | No | — | Ancillary services per traveler (see below) |
| `payment_brand` | string | No | — | Card brand for payment validation (e.g., "VISA") |

**additional_services structure (per traveler):**
```
{
  "traveler_id": "1",
  "chargeable_checked_bags": 1,
  "chargeable_seat_number": "8A"
}
```

**Behavior:** Validates a selected flight offer against live inventory. Recalculates pricing (base fare, taxes, fees, grand total). Validates ancillary availability and adds costs. Returns updated pricing and booking requirements. If the price has changed from search, surfaces the new price. If inventory is lost, returns an error.

**Returns:** Updated FlightOffer with recalculated Price, and `booking_requirements` (email_required, mobile_phone_required, documents_required).

**Errors:** `OFFER_EXPIRED` (410), `PRICE_CHANGED` (409, includes new pricing), `INVENTORY_LOST` (410), `ANCILLARY_UNAVAILABLE` (422, specifies which ancillary), `TRAVELER_MISMATCH` (400), `INVALID_OFFER` (400)

---

### create_booking
**Parameters:**
| Name | Type | Required | Default | Description |
|------|------|----------|---------|-------------|
| `offer_id` | string | Yes | — | ID of a priced flight offer |
| `travelers` | array of Traveler | Yes | — | Full traveler details (name, DOB, gender, contact, documents) |
| `payment` | Payment | Yes | — | Payment details |
| `affiliate_reference_id` | string | No | — | Unique ID to prevent duplicate bookings |

**Behavior:** Creates a confirmed flight booking. Validates that the offer is still valid (not expired, not already booked). Validates traveler details (documents required based on route, DOB consistent with traveler type). Processes payment. Generates a PNR/record locator. Returns the FlightOrder.

**Returns:** FlightOrder with `id`, `record_locator`, `status: "CONFIRMED"`, traveler details, flight offer details, and links for manage/cancel.

**Errors:** `OFFER_EXPIRED` (410), `PRICE_CHANGED` (409), `INVENTORY_LOST` (410), `INVALID_TRAVELER_DETAILS` (422), `DOCUMENT_EXPIRED` (422), `PAYMENT_FAILED` (402), `DUPLICATE_BOOKING` (409, same affiliate_reference_id), `INVALID_PAYMENT` (400)

---

### get_order
**Parameters:**
| Name | Type | Required | Default | Description |
|------|------|----------|---------|-------------|
| `order_id` | string | Yes | — | Flight order ID |

**Behavior:** Retrieves the current state of a flight order, including status, traveler details, pricing, ancillaries, and cancellation info.

**Returns:** Complete FlightOrder.

**Errors:** `ORDER_NOT_FOUND` (404)

---

### list_orders
**Parameters:**
| Name | Type | Required | Default | Description |
|------|------|----------|---------|-------------|
| `status` | string | No | — | Filter by status |
| `traveler_email` | string | No | — | Filter by traveler email |
| `page` | integer | No | 1 | Page number |
| `per_page` | integer | No | 20 | Results per page |

**Behavior:** Lists flight orders with optional filtering and pagination.

**Returns:** Paginated list of FlightOrder summaries.

**Errors:** None

---

### cancel_order
**Parameters:**
| Name | Type | Required | Default | Description |
|------|------|----------|---------|-------------|
| `order_id` | string | Yes | — | Flight order ID |
| `reason` | string | No | — | Cancellation reason |

**Behavior:** Cancels a flight order. Calculates refund amount based on cancellation policy (refundable vs non-refundable fare, penalty windows). Updates order status to CANCELLED. Processes refund if applicable.

**Returns:** Updated FlightOrder with `status: "CANCELLED"` and `cancellation_info`.

**Errors:** `ORDER_NOT_FOUND` (404), `ORDER_ALREADY_CANCELLED` (400), `ORDER_ALREADY_TICKETED` (400, may have different cancellation rules), `CANCELLATION_WINDOW_PASSED` (400)

---

### ticket_order
**Parameters:**
| Name | Type | Required | Default | Description |
|------|------|----------|---------|-------------|
| `order_id` | string | Yes | — | Flight order ID |

**Behavior:** Issues e-tickets for a confirmed booking. Validates that the order is in CONFIRMED status (not already ticketed, not cancelled). Generates ticket numbers. Updates status to TICKETED.

**Returns:** Updated FlightOrder with `status: "TICKETED"` and `ticket_numbers`.

**Errors:** `ORDER_NOT_FOUND` (404), `ORDER_NOT_CONFIRMED` (400), `ALREADY_TICKETED` (400), `TICKETING_DEADLINE_PASSED` (400), `PAYMENT_NOT_SETTLED` (402)

---

### modify_ancillaries
**Parameters:**
| Name | Type | Required | Default | Description |
|------|------|----------|---------|-------------|
| `order_id` | string | Yes | — | Flight order ID |
| `traveler_id` | string | Yes | — | Traveler to modify ancillaries for |
| `additional_services` | object | Yes | — | New ancillary selections |

**Behavior:** Modifies ancillary services (bags, seat) for a traveler on an existing order. If the order is already ticketed, this may trigger a re-issue. Price differences are calculated and charged/refunded as applicable.

**Returns:** Updated FlightOrder with recalculated pricing.

**Errors:** `ORDER_NOT_FOUND` (404), `ORDER_CANCELLED` (400), `ANCILLARY_UNAVAILABLE` (422), `PRICE_CHANGED` (409)

---

## 7. Complexity Design

### Resource Lifecycles and State Machines

**FlightOrder State Machine:**
```
              ┌───────────────────────────────────┐
              │                                   │
              ▼                                   │
         ┌─────────┐     ticket_order()     ┌──────────┐
  create │         │ ──────────────────────► │          │
  ──────►│CONFIRMED│                        │ TICKETED │
         │         │ ◄────────────────────── │          │
         └────┬────┘    modify_ancillaries() └──────────┘
              │                                      │
              │ cancel_order()                       │ cancel_order()
              ▼                                      ▼
         ┌──────────┐                          ┌──────────┐
         │CANCELLED │                          │CANCELLED │
         └──────────┘                          └──────────┘
                                                     │
                                                     │ (if refundable)
                                                     ▼
                                                ┌──────────┐
                                                │ REFUNDED │
                                                └──────────┘
```

**FlightOffer Lifecycle:**
```
         ┌──────────┐     price_flight_offer()     ┌────────┐
 search  │          │ ──────────────────────────►  │        │
────────►│ SEARCHED │                              │ PRICED │
         │          │ ◄──────────────────────────  │        │
         └────┬─────┘   (offer expires)            └───┬────┘
              │                                        │
              │ (expires)                               │ (used in create_booking)
              ▼                                        ▼
         ┌──────────┐                            ┌──────────┐
         │ EXPIRED  │                            │ CONSUMED │
         └──────────┘                            └──────────┘
```

### Rules (Condition → Outcome Policies)

1. **Offer Expiry Rule**: When a FlightOffer's `last_ticketing_date_time` has passed, it cannot be used for `price_flight_offer()` or `create_booking()`. The system rejects with OFFER_EXPIRED. This models real GDS offer windows.

2. **Pricing Guarantee Rule**: The price from `search_flights()` is indicative only. After `price_flight_offer()`, if the total has changed by more than 5% (or any amount if instant_ticketing_required), the system returns PRICE_CHANGED with the new price. The user must explicitly accept the new price before booking.

3. **Traveler Composition Rule**: Infants (≤2 years) must not exceed adults, since infants travel on an adult's lap. Children (2-11) require their own seat. The total seated passengers (adults + children) must not exceed 9. Violating these in `create_booking()` returns TRAVELER_LIMIT_EXCEEDED.

4. **Document Validity Rule**: For international flights, each traveler must have a valid passport with at least 6 months validity beyond the return date. If a traveler's document expires before this threshold, `create_booking()` returns DOCUMENT_EXPIRED with details of which traveler and document.

5. **Ticketing Deadline Rule**: If `instant_ticketing_required` is true on a FlightOffer, `ticket_order()` must be called immediately after booking. The system enforces that ticketing happens within the `last_ticketing_date_time` window, or the booking may be auto-cancelled by the airline.

6. **Cancellation Penalty Tiering Rule**: Cancellation penalties follow the CancelPenalty array. Multiple penalty windows can exist with different penalties (fixed amount, nights, or percentage). The system calculates refunds based on when the cancellation occurs relative to these windows. If a cancellation happens within a 100% penalty window, no refund is issued.

7. **Non-Refundable Date Range Rule**: Certain dates (e.g., holidays) may be designated as non-refundable date ranges. Even if the overall fare is refundable, charges for nights falling within non-refundable date ranges are never refunded upon cancellation.

8. **Payment Brand Restriction Rule**: Some airlines/carriers impose card brand restrictions. If the payment brand provided during `create_booking()` is not accepted by the operating carrier, the system returns PAYMENT_FAILED with details.

9. **Affiliate Reference Idempotency Rule**: If the same `affiliate_reference_id` is used for two `create_booking()` calls, the second call returns DUPLICATE_BOOKING with a link to the existing order. This prevents accidental double-bookings from network retries.

10. **Minimum Connection Time Rule**: When a FlightOffer has multiple segments, the system validates that the layover time between arrival and next departure at a connecting airport meets the minimum connection time (e.g., 45 minutes domestic, 90 minutes international). If violated, the offer is invalidated.

### Dependencies (Cross-Entity Checks)

1. **Offer → Search Dependency**: A FlightOffer can only be priced if it came from a search that hasn't expired. The offer ID references the original search context, which has a validity window.

2. **Pricing → Offer Dependency**: `price_flight_offer()` requires the FlightOffer to be in SEARCHED state. Once PRICED, the same offer cannot be re-priced — a fresh search is needed. This prevents stale pricing cycles.

3. **Booking → Pricing Dependency**: `create_booking()` requires the offer to have been through `price_flight_offer()` first. Using a raw search offer returns INVALID_OFFER. This enforces the real-world requirement to validate pricing before booking.

4. **Booking → Traveler Dependency**: Each traveler referenced in `create_booking()` must have complete details. For international itineraries, passport documents are required. For domestic itineraries, only government ID is needed. The system checks route requirements against traveler documents.

5. **Booking → Payment Dependency**: Payment must be processed successfully before the booking is confirmed. If payment fails after traveler validation, the booking is not created and the inventory is not consumed.

6. **Ticket → Booking Dependency**: `ticket_order()` requires the order to be in CONFIRMED status. If not yet confirmed, or if already ticketed, the operation fails. Ticketing can only happen once per order.

7. **Cancellation → State Dependency**: Different rules apply based on order state. A CONFIRMED order may have different cancellation penalties than a TICKETED order (ticketed orders may incur additional change/cancel fees from the airline). The system checks the current state before calculating penalties.

8. **Ancillary Modification → Repricing Dependency**: Adding or removing ancillaries requires re-pricing via the pricing engine. The system must validate seat availability and bag allowance before accepting changes.

9. **Traveler → Infant Dependency**: If a traveler type is HELD_INFANT (infant on lap), `associated_adult_id` must reference a valid ADULT traveler in the same booking. The system enforces this pairing.

10. **Airline Inclusion/Exclusion Mutual Exclusivity**: The `airline_codes` and `excluded_airline_codes` parameters in `search_flights()` cannot be used together. If both are provided, INCOMPATIBLE_FILTERS is returned.

### Constraints (Field-Level / Structural Limits)

1. **Maximum Passengers**: Total seated passengers (adults + children) ≤ 9. Infants do not count toward this limit but must not exceed adults.

2. **Maximum Infants**: Infants ≤ Adults (each infant must be on an adult's lap).

3. **Maximum Flight Offers Per Search**: max_results capped at 250, default 50.

4. **Maximum Segments Per Itinerary**: 8 segments per itinerary direction (e.g., 8 outbound + 8 return = 16 total). This prevents excessively complex multi-stop trips.

5. **Maximum Stops Per Segment**: 5 stops (technical stops, change of gauge).

6. **Offer Pricing Validity Window**: A priced offer is valid for 30 minutes by default. After that, it must be re-priced.

7. **Currency Constraints**: All pricing within a single order must be in the same currency. Mixed-currency bookings are not supported.

8. **Minimum Age Constraints**: Adults must be ≥ 12 years on departure date. Children are 2-11. Infants are ≤ 2. The system validates DOB against these thresholds.

9. **Booking Window**: Flights cannot be booked more than 365 days in advance or less than 2 hours before departure.

10. **Maximum Ancillary Bags Per Traveler**: 3 checked bags maximum per traveler (typical airline limit).

## 8. Reference Data

### Airlines (IATA codes)
| Code | Name | Alliance |
|------|------|----------|
| AA | American Airlines | ONEWORLD |
| DL | Delta Air Lines | SKYTEAM |
| UA | United Airlines | STAR_ALLIANCE |
| BA | British Airways | ONEWORLD |
| LH | Lufthansa | STAR_ALLIANCE |
| EK | Emirates | NONE |
| SQ | Singapore Airlines | STAR_ALLIANCE |
| CX | Cathay Pacific | ONEWORLD |
| AF | Air France | SKYTEAM |
| KL | KLM Royal Dutch Airlines | SKYTEAM |
| JL | Japan Airlines | ONEWORLD |
| NH | All Nippon Airways | STAR_ALLIANCE |
| TK | Turkish Airlines | STAR_ALLIANCE |
| QR | Qatar Airways | ONEWORLD |
| EY | Etihad Airways | NONE |
| AC | Air Canada | STAR_ALLIANCE |
| QF | Qantas | ONEWORLD |
| IB | Iberia | ONEWORLD |
| AZ | ITA Airways | SKYTEAM |
| FR | Ryanair | NONE |
| U2 | easyJet | NONE |
| WN | Southwest Airlines | NONE |
| AS | Alaska Airlines | ONEWORLD |
| B6 | JetBlue Airways | NONE |
| F9 | Frontier Airlines | NONE |
| NK | Spirit Airlines | NONE |

### Major Airports (IATA codes)
| Code | Name | City | Country | Timezone |
|------|------|------|---------|----------|
| JFK | John F. Kennedy Intl | New York | US | America/New_York |
| LGA | LaGuardia Airport | New York | US | America/New_York |
| EWR | Newark Liberty Intl | Newark | US | America/New_York |
| LAX | Los Angeles Intl | Los Angeles | US | America/Los_Angeles |
| ORD | O'Hare Intl | Chicago | US | America/Chicago |
| DFW | Dallas/Fort Worth Intl | Dallas | US | America/Chicago |
| MIA | Miami Intl | Miami | US | America/New_York |
| ATL | Hartsfield-Jackson | Atlanta | US | America/New_York |
| SFO | San Francisco Intl | San Francisco | US | America/Los_Angeles |
| SEA | Seattle-Tacoma Intl | Seattle | US | America/Los_Angeles |
| BOS | Logan Intl | Boston | US | America/New_York |
| IAD | Washington Dulles Intl | Washington | US | America/New_York |
| DEN | Denver Intl | Denver | US | America/Denver |
| LAS | Harry Reid Intl | Las Vegas | US | America/Los_Angeles |
| MCO | Orlando Intl | Orlando | US | America/New_York |
| LHR | Heathrow | London | GB | Europe/London |
| LGW | Gatwick | London | GB | Europe/London |
| CDG | Charles de Gaulle | Paris | FR | Europe/Paris |
| FRA | Frankfurt Airport | Frankfurt | DE | Europe/Berlin |
| AMS | Amsterdam Schiphol | Amsterdam | NL | Europe/Amsterdam |
| DXB | Dubai Intl | Dubai | AE | Asia/Dubai |
| SIN | Changi Airport | Singapore | SG | Asia/Singapore |
| NRT | Narita Intl | Tokyo | JP | Asia/Tokyo |
| HKG | Hong Kong Intl | Hong Kong | HK | Asia/Hong_Kong |
| ICN | Incheon Intl | Seoul | KR | Asia/Seoul |

### Aircraft Types (IATA codes)
| Code | Model | Typical Capacity |
|------|-------|-----------------|
| 320 | Airbus A320 | 150-180 |
| 321 | Airbus A321 | 185-236 |
| 330 | Airbus A330 | 250-440 |
| 350 | Airbus A350 | 300-440 |
| 380 | Airbus A380 | 500-850 |
| 737 | Boeing 737 | 85-215 |
| 747 | Boeing 747 | 300-550 |
| 777 | Boeing 777 | 300-550 |
| 787 | Boeing 787 Dreamliner | 240-330 |
| E75 | Embraer E175 | 76-88 |
| E90 | Embraer E190 | 96-114 |
| CRJ | Bombardier CRJ900 | 76-90 |
| DH4 | De Havilland Dash 8 Q400 | 68-78 |

### Travel Classes
| Value | Display Name | Typical Amenities |
|-------|-------------|-------------------|
| ECONOMY | Economy | Standard seat, meal service |
| PREMIUM_ECONOMY | Premium Economy | Extra legroom, upgraded meals |
| BUSINESS | Business Class | Lie-flat seats, lounge access |
| FIRST | First Class | Suite, fine dining, priority service |

### Payment Brands
| Brand | Supported Currencies | Typical Surcharge |
|-------|---------------------|-------------------|
| VISA | All | 0% |
| MASTERCARD | All | 0% |
| AMEX | All | 2-3% |
| DINERS | Major currencies | 2-4% |
| DISCOVER | USD, CAD | 0% |

### Document Types
| Type | Description | Required For |
|------|-------------|-------------|
| PASSPORT | Government-issued passport | All international flights |
| VISA | Entry visa for destination | Routes to visa-required countries |
| ID_CARD | National identity card | Domestic flights and EU intra-region |
| KNOWN_TRAVELER | TSA PreCheck / Global Entry | US domestic/selected international |

## 9. Sources

| URL | Contribution |
|-----|-------------|
| [developers.amadeus.com](https://developers.amadeus.com/self-service/category/flights) | Amadeus Flight API suite overview — established the overall flight APIs ecosystem |
| [github.com/amadeus4dev/amadeus-open-api-specification](https://github.com/amadeus4dev/amadeus-open-api-specification/blob/main/spec/json/FlightOffersSearch_v2_swagger_specification.json) | Complete OpenAPI spec for Flight Offers Search — provided all entity definitions, constraints, parameters, and responses for FlightOffer, FlightSegment, Price, TravelerPricing, Fee, Tax, and related objects |
| [github.com/amadeus4dev/amadeus-code-examples](https://github.com/amadeus4dev/amadeus-code-examples/blob/master/flight_create_orders/v1/post/Python%20SDK/flight_create_orders.py) | Python SDK example for Flight Create Orders — showed complete booking flow with Traveler object structure (name, DOB, gender, contact, documents) |
| [developers.amadeus.com/.../flight-create-orders](https://developers.amadeus.com/self-service/category/flights/api-doc/flight-create-orders) | Flight Create Orders API doc — endpoint details for creating flight orders with travelers and ancillaries |
| [developers.amadeus.com/.../flight-order-management](https://developers.amadeus.com/self-service/category/flights/api-doc/flight-order-management) | Flight Order Management API — retrieve, cancel, and manage existing orders |
| [developers.amadeus.com/.../common-errors](https://developers.amadeus.com/self-service/apis-docs/guides/developer-guides/common-errors/) | Common errors guide — all error codes, HTTP status codes, error response structure |
| [oneclicktraveltech.com/.../amadeus-flight-pricing-api](https://oneclicktraveltech.com/centerofexcellence/aqc/amadeus-flight-pricing-api) | Flight Offers Pricing API integration guide — detailed pricing flow, ancillary handling (chargeableCheckedBags, chargeableSeatNumber), payment validation, booking requirements |
| [developers.expediagroup.com/.../rapid](https://developers.expediagroup.com/docs/rapid) | Expedia Rapid API overview — payment processing, billing contact structure, SCA compliance |
| [developers.expediagroup.com/.../shopping](https://developers.expediagroup.com/rapid/lodging/shopping/about-shopping-api) | Shopping API details — occupancy limits, loyalty points, commission incentives, strikethrough pricing, refundability options (refundable, non_refundable, partially_refundable) |
| [developers.expediagroup.com/.../cancellation-policies](https://developers.expediagroup.com/rapid/lodging/shopping/constructing-cancellation-policies) | Comprehensive cancellation policy construction — cancel_penalties with amount/nights/percent types, nonrefundable_date_ranges, tiered penalties, free cancellation windows, partial refund examples |
| [developers.expediagroup.com/.../booking](https://developers.expediagroup.com/rapid/lodging/booking/about-booking-api) | Booking API details — booking link expiration, tax IDs for INR/BRL, sanctions screening |
| [developers.expediagroup.com/.../hold-resume](https://developers.expediagroup.com/rapid/lodging/booking/hold-resume) | Hold and Resume — 2-step booking model state machine, holdable flag, auto-rollback |
| [developers.expediagroup.com/.../hard-change](https://developers.expediagroup.com/rapid/lodging/manage-booking/hard-change) | Hard Change API — date changes, room type changes, occupancy changes, amount_owed vs refund, penalty calculation, commit flow |
| [developers.expediagroup.com/.../handle-booking-reqs](https://developers.expediagroup.com/rapid/lodging/reference/handle-booking-reqs) | Booking request handling best practices — affiliate_reference_id for idempotency, network timeout handling, retrieve-after-create pattern |
| [en.wikipedia.org/wiki/List_of_airline_codes](https://en.wikipedia.org/wiki/List_of_airline_codes) | IATA airline codes reference — confirmed codes for major carriers (AA, DL, UA, BA, LH, EK, etc.) |
| [developers.amadeus.com/.../faq](https://developers.amadeus.com/self-service/apis-docs/guides/developer-guides/faq/) | API FAQ — rate limits (429), quota limits, token management |