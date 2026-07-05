# RailConnect — A GDS-Inspired Rail Booking Platform

## 1. Existing-Environment Analysis

### Domains Currently Covered (Travel)

| Environment | Sub-domain | Coverage |
|---|---|---|
| **CarRental** | Vehicle rental | Search, price, book, manage, cancel/modify, voucher. Covers suppliers, locations, ACRISS vehicle codes, coverage options, special equipment, driver/age rules, mileage, fuel policies. |
| **FlightHub** | Air travel | Search, price (with live inventory check), ancillaries (bags, seats), book, ticket, manage/cancel. Covers GDS/NDC offers, traveler composition limits, document validity, payment brand restrictions, penalty tiers. |
| **HotelBooking** | Hotel accommodation | Search by destination/hotel, check rates (with BOOKABLE/RECHECK types), book rooms with paxes, manage/cancel/modify, voucher. Covers board types, cancellation policies, occupancy limits, multi-room. |
| **TravelGuard** | Travel insurance | Search plans, quote (underwriting), bind/issue, manage (cooling-off cancellation), claims lifecycle. Covers age-based surcharges, destination risk zones, CFAR windows, pre-existing conditions. |

### Identified Gaps

1. **Rail/Passenger Train Booking** — No rail environment exists despite rail being a major travel mode alongside air and car. Rail has unique complexities absent from flight or hotel systems: variable-fare families with different exchange/refund rules, mandatory vs. optional seat reservations, railcards/discount cards, multi-operator journeys, time-of-day pricing (peak/off-peak), and compartment-based seating layouts (e.g., Russian rail berths).

2. **Multi-modal / Package Travel** — No environment combines transport modes or components (flight+hotel+car+rail+insurance).

3. **Ground Transport / Transfers** — No environment for taxi, rideshare, shuttle, or private transfer booking (complements CarRental and airport pickup scenarios).

4. **Cruise Booking** — A structurally distinct domain with cabins, ports of call, shore excursions, and dining packages.

5. **Vacation Rentals** — Short-term rentals (Airbnb-style) differ from hotels in host/guest model, cleaning fees, and review systems.

### Why Rail is the Best Gap to Fill

Rail is the most **natural counterpart** to FlightHub (both are point-to-point passenger transport) and **adjacent** to HotelBooking and CarRental (multi-modal trip planning). Real-world GDS APIs exist (Sabre Rail, Trainline, Rail Europe) with deep documented complexity. Rail booking presents **unique challenges** not found in the existing environments: multi-tier fare families with different change/refund penalties, mandatory-vs-optional seat reservations, railcard discounts, time-of-day restrictions (peak/off-peak), and ticket delivery methods (eTicket, mobile, station collection).

---

## 2. Proposed Research Directions

### Direction A: RailConnect — GDS-Inspired Multi-Operator Rail Booking Platform
**Domain:** Travel
**Description:** A comprehensive rail booking system inspired by Sabre Rail Web Services, Trainline's Global API, and real-world rail operator systems (Amtrak, Deutsche Bahn, Eurostar, SNCF, Trenitalia, UK National Rail). Users search train schedules and fares, compare fare families (Advance/Off-Peak/Anytime, Sparpreis/Flexpreis, Value/Flex), select seats with interactive car/compartment maps, book with passenger details and railcard discounts, manage tickets (change, cancel/refund with penalty tiers), and handle ticket delivery (eTicket, mobile, station collection). Enforces real-world constraints: fare-specific refund penalties, seat reservation mandatory/optional rules per train type, railcard validity conditions (time-of-day minimum fares, companion rules), and cross-border ticketing limitations.

### Direction B: CruiseConnect — Cruise Booking Platform
**Domain:** Travel
**Description:** A cruise booking system with cabin selection, itinerary/port-of-call browsing, shore excursions, beverage/dining packages, and passenger manifests.

### Direction C: GroundConnect — Ground Transportation Booking Platform
**Domain:** Travel
**Description:** A taxi/rideshare/private transfer booking system with zone-based pricing, surge pricing, vehicle types, airport pickup coordination, and multi-stop trips.

### Commitment: RailConnect

**Why RailConnect:**
- **Largest gap.** Rail is the most significant missing mode of travel. No existing environment covers it.
- **Natural counterpart** to FlightHub (both transport passengers from A to B) and adjacent to HotelBooking and CarRental (forming multi-modal trips).
- **Rich complexity** unmatched by the other candidates: fare families with refund/exchange penalties, mandatory vs. optional seat reservations, time-of-day restrictions, railcards, multi-operator interlining, and multiple ticket delivery methods.
- **Well-documented real-world foundation.** Sabre Rail Web Services documentation (1.12.0), Trainline Partner Solutions, and individual operator fare rules provide concrete, authoritative data to model.
- **Distinct state machine.** The rail booking lifecycle (search → fare selection → seat selection → book → ticket → post-sale exchange/refund) differs meaningfully from the flight and hotel booking flows in the existing environments.

---

## 3. Overview

RailConnect is a GDS-inspired multi-operator rail booking platform. It aggregates schedules, fares, and seat availability from multiple rail carriers (modeled on Amtrak, Deutsche Bahn, Eurostar, SNCF, Trenitalia, Italo, and UK National Rail operators) and allows agents and OTAs to search, price, book, ticket, and manage rail reservations.

**Core Resources:**
- **Station** — Geographic location with IATA-style station codes
- **Operator** — Rail carrier with IATA codes (2V for Amtrak, 2C for SNCF, etc.)
- **Train** — Service with number, type (high-speed, regional, night), and amenities
- **Segment** — Single train journey from one station to another at a specific time
- **Journey** — A complete trip (one or more segments, possibly with changes)
- **FareClass** — A fare family (e.g., Value, Flex, Sparpreis, Flexpreis, Advance, Anytime) with specific rules
- **Offer** — A specific price-quoted combination of journey + fare class + passenger type
- **SeatMap** — Interactive car/compartment layout with available seats
- **Railcard / DiscountCard** — Loyalty or discount card affecting pricing
- **Traveler** — Passenger with name, age, contact, and optional railcard
- **Booking** — Confirmed reservation before ticketing
- **Ticket** — Issued travel document (eTicket, mobile ticket, etc.)
- **BookingOrder** — Full order lifecycle encompassing booking, tickets, and post-sale state

**Lifecycle:** Search (Station→Station) → Compare Offers → Select Fare Class → Add Passengers (with Railcards) → Select Seats (optional or mandatory) → Create Booking (reservation on hold) → Issue Ticket (eTicket) → Post-Sale (Change/Exchange or Cancel/Refund)

---

## 4. Research Findings

### 4.1 GDS & Aggregator Architecture

**Sabre Rail Web Services** (source: developer.sabre.com) provides SOAP-based rail booking for multiple vendors:
- Vendors identified by IATA codes: 2C (SNCF), 2V (Amtrak), RR (Russian Rail), 8X (RENFE), 2D (SJ), 3Y (Trainline), 6X (BENE)
- Core services: RailShop (search + fare quoting), RailManageBooking (create/modify/cancel reservations), RailManageTicket (issue/void tickets), RailManageAfterSales (exchange/refund), RailReservationRead (retrieve order), RailCancel
- Station codes are vendor-specific (e.g., FRPLY = Paris Gare de Lyon for SNCF; 2000000 = Moscow for RR)
- Locations are hierarchical: city-level code (FRPAR) vs. station-level code (FRPLY)
- Times treated as station local time; no timezone transmission
- ResponseType="Schedule" returns timetable with basic pricing; ResponseType="Fares" returns full pricing and seat maps
- Passenger types have quantities; child/adult differentiation via PassengerType codes
- Seat maps show Car → Compartment → Place with availability per Russian Rail

**Trainline Partner Solutions** (source: thetrainline.com) provides REST APIs covering 270+ carriers in 45 countries:
- Station URN format: `urn:trainline:generic:loc:<code>`
- Journeys include departure/arrival times, duration, number of changes, CO2 emission (grams)
- Supports split ticketing for UK routes
- Ticket delivery: mobile ticket (QR code), PDF eTicket, station collection
- Railcard/discount card support per passenger

### 4.2 Fare Families (Across Operators)

| Operator | Fare Family | Changeable | Refundable | Seat Selection |
|---|---|---|---|---|
| **Amtrak** | Value | No (non-changeable) | 75% refund (25% penalty) | No (Coach) |
| **Amtrak** | Flex | Yes, no fee | Full refund | No (Coach) |
| **Amtrak** | Sale | No | 50% refund | No |
| **Amtrak** | Business (non-Acela) | Yes, no fee | Full refund | Yes |
| **DB** | Super Sparpreis | No | No refund | Optional (€4.50) |
| **DB** | Sparpreis | No (voucher refund -€10 fee) | Voucher minus €10 | Optional |
| **DB** | Flexpreis | Yes, free before travel day | Full refund (or -€30 after validity starts) | Optional |
| **Eurostar** | Standard | Yes, no fee ≤1hr before | Refundable -€25 fee (≥7 days) | After booking (free) |
| **Eurostar** | Plus | Yes, no fee ≤1hr before | Refundable -€25 fee (≥7 days) | Yes (free) |
| **Eurostar** | Premier | Yes, no fee ≤48hr after | Full refund ≤48hr after | Yes (free) |
| **Trenitalia Frecce** | Economy | Yes (20% fee + fare diff) | 80% refund (20% penalty) | Yes (free) |
| **Trenitalia Frecce** | Flex | Yes (no fee) | 80% refund (20% penalty) | Yes (free) |
| **Italo** | Low Cost | Yes (60% fee, ≥72hr) | No refund | Yes (free) |
| **Italo** | Economy | Yes (20% fee) | 40% refund (50% fee) | Yes (free) |
| **Italo** | Flex | Yes (no fee) | 80% refund (20% fee) | Yes (free) |
| **UK National Rail** | Advance | Yes (€10 fee + fare diff) | Non-refundable | Yes (free with booking) |
| **UK National Rail** | Off-Peak / Super Off-Peak | Yes (no fee, time restricted) | Fully refundable (pre-departure) | Optional |
| **UK National Rail** | Anytime | Yes (no fee) | Fully refundable | Optional |

### 4.3 Seat Reservation Rules

| Train Type | Reservation | Fee |
|---|---|---|
| TGV InOui (France) | Mandatory | Included in ticket (pass holders: €6-35) |
| Eurostar | Mandatory | Included in ticket |
| AVE (Spain) / Renfe LD | Mandatory | Included (pass holders: €10-35) |
| Frecciarossa (Trenitalia) | Mandatory | Included |
| Italo | Mandatory | Included |
| ICE (DB) | Optional (recommended) | €4.50-€5.90 (2nd class) |
| Night trains (NightJet) | Mandatory (per accommodation) | Included in sleeper price |
| UK National Rail (most services) | Optional (free with Advance) | Free with Advance tickets |
| Regional trains (most EU) | Not available | N/A |

### 4.4 Railcards & Discounts

| Railcard | Territory | Discount | Conditions |
|---|---|---|---|
| BahnCard 25/50 | Germany | 25%/50% off Flexpreis | Also 25% off Sparpreis |
| 16-25 Railcard | UK | 1/3 off | £12 min fare before 10am weekdays |
| Senior Railcard | UK | 1/3 off | Off-peak only |
| Two Together Railcard | UK | 1/3 off | Both named holders travel together |
| Carte Avantage Jeune (SNCF) | France | 30% off | Age 12-27 |
| Carte Avantage Senior (SNCF) | France | 30% off | Age 60+ |
| Carte Avantage Famille (SNCF) | France | 30% off | With children |
| CartaFRECCIA | Italy | Points/loyalty | Free membership |
| Italo Più | Italy | Points/loyalty | Free membership |
| Amtrak Guest Rewards | USA | Points | Tier-based (Member/Select/Select Plus/Executive) |

### 4.5 Ticket Delivery Methods

- **eTicket (ETK)** — Print-at-home PDF with barcode
- **Mobile Ticket (TKD)** — QR code displayed on mobile device
- **Station Collection (TKV)** — Collect from ticket machine/kiosk using reference code
- **Home Delivery** — Physical ticket mailed (legacy, rare)
- **Onboard** — Purchased from conductor (higher fare)

### 4.6 Key Operational States

**Booking → Ticket Lifecycle:**
- PENDING → CONFIRMED (after payment) → TICKETED (after ticket issuance)
- CONFIRMED → CANCELLED (before ticketing, full/partial refund)
- TICKETED → REFUNDED (after ticketing, penalty applies)
- TICKETED → EXCHANGED (reissued to different train/time)
- CONFIRMED → AMENDED (seat/ancillary changes)

---

## 5. Entities

### Station
- **Purpose:** Represents a railway station with unique code, used as origin/destination for journeys.
- **Fields:**
  - `code` (string, required) — Station code (e.g., FRPLY for Paris Gare de Lyon, 2000000 for Moscow). Format varies by vendor. Max 20 chars.
  - `name` (string, required) — Full station name (e.g., "Paris Gare de Lyon")
  - `city_code` (string, optional) — City-level code (e.g., FRPAR for Paris). Multiple stations can share a city code.
  - `country_code` (string, required) — ISO 3166-1 alpha-2 country code
  - `timezone` (string, required) — IANA timezone (e.g., "Europe/Paris"). All departure/arrival times use station local time.
  - `latitude` (float, optional) — Decimal latitude
  - `longitude` (float, optional) — Decimal longitude
  - `active` (boolean, default=true) — Whether station is currently operational

### Operator
- **Purpose:** A rail carrier that runs trains and sells tickets.
- **Fields:**
  - `code` (string, required) — IATA-style operator code (e.g., 2V for Amtrak, 2C for SNCF, RR for Russian Rail, 3Y for Trainline aggregator)
  - `name` (string, required) — Full operator name (e.g., "Amtrak", "Deutsche Bahn")
  - `country_code` (string, required) — Home country
  - `active` (boolean, default=true) — Whether operator is active on platform

### Train
- **Purpose:** A specific scheduled train service with number, type, and amenities.
- **Fields:**
  - `id` (string, auto-generated) — Unique identifier
  - `train_number` (string, required) — Operator's train number (e.g., "6601", "018Щ")
  - `operator_code` (string, required) — FK to Operator
  - `train_type` (string, required) — Enum: HIGH_SPEED, REGIONAL, INTERCITY, NIGHT, SLEEPER
  - `name` (string, optional) — Service brand name (e.g., "TGV InOui", "ICE", "Acela Express", "NightJet")
  - `amenities` (list of strings, optional) — e.g., ["WIFI", "BAR", "POWER_OUTLETS", "RESTAURANT", "BICYCLE_STORAGE"]

### Segment
- **Purpose:** A single leg of a journey — one train departing one station and arriving at another.
- **Fields:**
  - `id` (string, auto-generated) — Unique identifier
  - `train_id` (string, required) — FK to Train
  - `origin_station_code` (string, required) — FK to Station
  - `destination_station_code` (string, required) — FK to Station
  - `departure_date_time` (string, required) — ISO 8601 departure (local station time)
  - `arrival_date_time` (string, required) — ISO 8601 arrival (local station time)
  - `duration_minutes` (integer, required) — Journey duration
  - `co2_emission_grams` (integer, optional) — Carbon footprint per passenger
  - `reservation_required` (boolean, required) — Whether seat reservation is mandatory
  - `reservation_fee` (float, default=0) — Fee for optional seat reservation (if reservation_required=false, this is the optional fee)
  - `mileage_km` (integer, optional) — Route distance in kilometers
  - `train_type` (string, derived) — Inherited from Train

### Journey
- **Purpose:** A complete trip from origin to destination, possibly involving multiple segments (changes/transfers).
- **Fields:**
  - `id` (string, auto-generated) — Unique identifier
  - `origin_station_code` (string, required) — Overall origin
  - `destination_station_code` (string, required) — Overall destination
  - `segment_ids` (list of strings, required) — Ordered list of Segment IDs forming this journey
  - `number_of_changes` (integer, derived) — len(segments) - 1
  - `total_duration_minutes` (integer, derived) — Sum of segment durations + minimum change times
  - `departure_date_time` (string, derived) — First segment departure
  - `arrival_date_time` (string, derived) — Last segment arrival

### FareClass
- **Purpose:** A fare family with specific rules for changes, refunds, and seat selection.
- **Fields:**
  - `code` (string, required) — Fare class code (e.g., "VALUE", "FLEX", "SPARPREIS", "FLEXPREIS", "ADVANCE", "ANYTIME", "ECONOMY")
  - `name` (string, required) — Display name (e.g., "Value", "Sparpreis")
  - `operator_code` (string, required) — FK to Operator (fare classes are operator-specific)
  - `service_class` (string, required) — Enum: STANDARD, FIRST, BUSINESS, PREMIUM, SLEEPER
  - `change_allowed` (boolean, required) — Whether changes are permitted
  - `change_fee_type` (string, required) — Enum: NONE, FIXED_FEE, PERCENTAGE_FEE, NOT_ALLOWED
  - `change_fee_value` (float, default=0) — Fee amount or percentage
  - `refund_allowed` (boolean, required) — Whether refunds are permitted
  - `refund_type` (string, required) — Enum: FULL, PERCENTAGE, VOUCHER, NOT_ALLOWED
  - `refund_value` (float, default=0) — Percentage refunded (e.g., 75 means 75% refunded, 25% penalty) or voucher percentage
  - `refund_fee` (float, default=0) — Fixed fee deducted from refund
  - `seat_selection_included` (boolean, default=false) — Whether seat selection is free
  - `seat_selection_fee` (float, default=0) — Fee to select a seat if not included
  - `time_restricted` (boolean, default=false) — Whether fare has time-of-day restrictions
  - `time_restriction_description` (string, optional) — e.g., "Not valid before 09:30 Monday-Friday"
  - `advance_booking_required` (boolean, default=false) — Whether must be booked before travel day
  - `advance_booking_max_days` (integer, default=0) — How far in advance bookable (e.g., 12 weeks for UK Advance)

### Offer
- **Purpose:** A specific price-quoted combination of a journey, fare class, passenger composition, and railcards.
- **Fields:**
  - `id` (string, auto-generated) — Unique offer identifier
  - `journey_id` (string, required) — FK to Journey
  - `fare_class_code` (string, required) — FK to FareClass
  - `operator_code` (string, required) — FK to Operator
  - `passenger_type` (string, required) — Enum: ADULT, CHILD (age 6-14), INFANT (0-5), SENIOR, YOUTH
  - `passenger_count` (integer, required) — Number of passengers for this offer
  - `base_price` (float, required) — Base fare per passenger in operator's currency
  - `discount_amount` (float, default=0) — Railcard/promotion discount per passenger
  - `total_price` (float, required) — Total price for all passengers (base_price * count - discount_amount)
  - `currency` (string, required) — ISO 4217 currency code
  - `reservation_fee` (float, default=0) — Fee for seat reservation (if mandatory or optional and selected)
  - `railcard_applied` (string, optional) — Railcard code if used
  - `availability_count` (integer, default=0) — Remaining tickets at this fare
  - `status` (string, required) — Enum: AVAILABLE, LIMITED, SOLD_OUT
  - `created_at` (string, required) — ISO 8601 timestamp
  - `expires_at` (string, required) — ISO 8601 timestamp (offer expiry, typically 30 min)

### SeatMap
- **Purpose:** Interactive layout of a train's cars, compartments, and individual seats/places for a specific segment.
- **Fields:**
  - `id` (string, auto-generated) — Unique identifier
  - `segment_id` (string, required) — FK to Segment
  - `cars` (list of Car objects, required) — Array of car layouts

**Car sub-object:**
  - `car_number` (string, required) — Car/coach number (e.g., "09")
  - `car_type` (string, required) — e.g., "К" (compartment), "OPEN" (open saloon), "SLEEPER"
  - `service_class` (string, required) — STANDARD, FIRST, BUSINESS
  - `compartments` (list of Compartment objects, optional) — For compartment-style trains

**Compartment sub-object:**
  - `compartment_number` (string, optional) — e.g., "1", "2"
  - `available` (boolean, required) — Whether compartment has any free places
  - `places` (list of Place objects, required) — Individual seats/berths

**Place sub-object:**
  - `place_number` (string, required) — Seat/berth number (e.g., "10", "M5")
  - `available` (boolean, required) — Whether this specific seat is available
  - `position` (string, optional) — Enum: WINDOW, AISLE, LOWER, UPPER, MIDDLE
  - `features` (list of strings, optional) — e.g., ["TABLE", "POWER_OUTLET", "EXTRA_LEGROOM"]

### Railcard / DiscountCard
- **Purpose:** A discount or loyalty card that provides fare reductions.
- **Fields:**
  - `code` (string, required) — Unique code (e.g., "BAHNCARD25", "RAILCARD_16_25", "SENIOR", "CARTE_AVANTAGE_JEUNE")
  - `name` (string, required) — Display name
  - `provider_operator_code` (string, required) — Issuing operator
  - `discount_percentage` (float, required) — Discount percentage (e.g., 33.33 for 1/3 off)
  - `applicable_area` (string, required) — Enum: DOMESTIC, INTERNATIONAL, BOTH
  - `eligible_ages_min` (integer, default=0) — Minimum age for holder
  - `eligible_ages_max` (integer, default=200) — Maximum age for holder
  - `min_fare` (float, default=0) — Minimum fare after discount (e.g., £12 for 16-25 Railcard before 10am)
  - `peak_time_restricted` (boolean, default=false) — Whether restricted during peak times
  - `companion_required` (boolean, default=false) — Whether another named holder must travel
  - `active` (boolean, default=true) — Whether card is currently valid

### Traveler
- **Purpose:** A passenger on a rail booking.
- **Fields:**
  - `id` (string, auto-generated) — Unique identifier
  - `first_name` (string, required) — Given name (max 50 chars)
  - `last_name` (string, required) — Family name (max 50 chars)
  - `date_of_birth` (string, required) — ISO 8601 date
  - `age_category` (string, derived) — Enum: INFANT (0-5), CHILD (6-14), ADULT (15-59), SENIOR (60+)
  - `email` (string, optional) — Contact email
  - `phone` (string, optional) — Phone number
  - `railcard_code` (string, optional) — FK to Railcard (if applicable)
  - `railcard_number` (string, optional) — Card identification number
  - `loyalty_program_code` (string, optional) — e.g., "AMTRAK_GUEST_REWARDS", "BAHNCARD"
  - `loyalty_number` (string, optional) — Loyalty account number

### Booking
- **Purpose:** A confirmed rail reservation before ticket issuance ("reservation on hold" in GDS terms).
- **Fields:**
  - `id` (string, auto-generated) — Unique identifier
  - `status` (string, required) — Enum: PENDING, CONFIRMED, AMENDED, CANCELLED, EXPIRED
  - `offer_id` (string, required) — FK to Offer
  - `journey_id` (string, required) — FK to Journey
  - `travelers` (list of Traveler objects, required) — Array of travelers (1-9)
  - `selected_seats` (list of selected-seat objects, optional) — Array of {segment_id, traveler_id, car_number, place_number}
  - `selected_ancillaries` (list of ancillary objects, optional) — e.g., [{type: "BICYCLE", quantity: 1}, {type: "PET", details: "small dog"}]
  - `total_price` (float, required) — Confirmed total
  - `currency` (string, required) — ISO 4217 currency
  - `payment_status` (string, required) — Enum: UNPAID, PAID, REFUNDED, PARTIALLY_REFUNDED
  - `payment_method` (string, optional) — Enum: CREDIT_CARD, DEBIT_CARD, CORPORATE_BILL
  - `payment_last_four` (string, optional) — Last 4 digits of card
  - `ticket_delivery_method` (string, required) — Enum: ETICKET, MOBILE_TICKET, STATION_COLLECTION
  - `ticket_delivery_reference` (string, optional) — Collection reference code (for STATION_COLLECTION)
  - `affiliate_reference_id` (string, optional) — Client idempotency key
  - `created_at` (string, required) — ISO 8601 timestamp
  - `confirmed_at` (string, optional) — ISO 8601 timestamp of confirmation
  - `cancelled_at` (string, optional) — ISO 8601 timestamp of cancellation
  - `refund_amount` (float, default=0) — Amount refunded
  - `penalty_amount` (float, default=0) — Cancellation penalty charged

### Ticket
- **Purpose:** An issued electronic ticket (eTicket or mobile ticket) for a booking.
- **Fields:**
  - `id` (string, auto-generated) — Unique ticket identifier
  - `booking_id` (string, required) — FK to Booking
  - `ticket_number` (string, required) — Operator ticket number (format varies: e.g., "TG-XXXXXXXXXX")
  - `status` (string, required) — Enum: ISSUED, VOIDED, EXCHANGED, REFUNDED
  - `traveler_id` (string, required) — FK to Traveler
  - `segment_ids` (list of strings, required) — Segments this ticket covers
  - `fare_class_code` (string, required) — Fare class
  - `car_number` (string, optional) — Assigned car
  - `place_number` (string, optional) — Assigned seat/berth
  - `ticket_url` (string, optional) — URL to PDF eTicket or QR code
  - `issued_at` (string, required) — ISO 8601 timestamp of issuance
  - `exchange_info` (dict, optional) — If exchanged: {exchange_fee, new_ticket_id, old_ticket_id}

### BookingOrder
- **Purpose:** Full order view combining booking, tickets, and post-sale operations (analogous to FlightHub's FlightOrder).
- **Fields:**
  - `id` (string, auto-generated) — Unique identifier
  - `booking_id` (string, required) — FK to Booking
  - `ticket_ids` (list of strings, optional) — FK to Ticket(s)
  - `status` (string, required) — Enum: BOOKING_PENDING, BOOKING_CONFIRMED, TICKETED, AMENDED, CANCELLED, REFUNDED, EXCHANGED, PARTIALLY_REFUNDED
  - `creation_date_time` (string, required) — ISO 8601 timestamp
  - `cancellation_info` (dict, optional) — {cancelled_at, reason, refund_amount, penalty_amount}

---

## 6. Tools

### search_journeys
**Description:** Search for available train journeys between two stations on a given date and time. Returns matching journey options with fare class availability and pricing. Supports one-way and round-trip. Offers expire after 30 minutes.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `origin_code` | string | — | Origin station code (e.g., "FRPLY", "NYP") |
| `destination_code` | string | — | Destination station code |
| `departure_date` | string | — | Departure date (YYYY-MM-DD) |
| `return_date` | string | — | Optional return date for round-trip |
| `time_from` | string | "00:00" | Earliest departure time (HH:MM) |
| `time_to` | string | "23:59" | Latest departure time (HH:MM) |
| `adults` | integer | 1 | Number of adult passengers (1-9) |
| `children` | integer | 0 | Number of children aged 6-14 (0-9) |
| `infants` | integer | 0 | Number of infants aged 0-5 (0-9) |
| `seniors` | integer | 0 | Number of seniors aged 60+ (0-9) |
| `operator_codes` | list | — | Filter by operator codes |
| `train_types` | list | — | Filter e.g., ["HIGH_SPEED", "INTERCITY"] |
| `max_changes` | integer | 3 | Maximum number of train changes (0-5) |
| `fare_class_codes` | list | — | Filter by specific fare class codes |
| `currency` | string | "EUR" | ISO 4217 currency code |
| `max_results` | integer | 50 | Maximum results to return (capped at 200) |

**Return:** List of Offer objects (with embedded Journey, Segment, and FareClass details) sorted by total_price ascending.

**Errors:**
- `INVALID_ORIGIN_DESTINATION` — One or both station codes not found or inactive
- `NO_JOURNEYS_FOUND` — No available journeys matching criteria
- `NO_OPERATOR_SERVICE` — Operator does not serve the requested route
- `INVALID_DATE` — Departure date must be within next 12 months
- `MAX_CHANGES_EXCEEDED` — No routes found within the specified change limit
- `DEPARTURE_IN_PAST` — Departure date/time is in the past

### get_journey_details
**Description:** Retrieve full details for a specific journey, including all segments, operator info, train amenities, CO2 emissions, and fare class availability with pricing per passenger type.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `journey_id` | string | — | Journey identifier from search results |

**Return:** Journey object with embedded Segments, Trains, and per-FareClass pricing breakdown.

**Errors:**
- `JOURNEY_NOT_FOUND` — Journey ID does not exist
- `JOURNEY_EXPIRED` — Journey is no longer available (departure passed)

### get_offer_details
**Description:** Get detailed pricing for a specific offer, including fare rules (change/refund conditions), railcard eligibility, and seat reservation requirements.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `offer_id` | string | — | Offer identifier |
| `railcard_code` | string | — | Optional railcard code to check pricing with discount |
| `include_seat_map` | boolean | false | Whether to include seat availability for segments |

**Return:** Full Offer details with FareClass rules, railcard discount calculation (if applicable), and optionally SeatMap for each segment.

**Errors:**
- `OFFER_NOT_FOUND` — Offer ID does not exist
- `OFFER_EXPIRED` — Offer has expired (30-min window)
- `FARE_CLASS_UNAVAILABLE` — Fare class is sold out for this journey
- `RAILCARD_NOT_ELIGIBLE` — Railcard cannot be applied to this fare class

### get_seat_map
**Description:** Retrieve the interactive seat map for a specific segment, showing car layout, compartment structure, and individual seat/berth availability.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `segment_id` | string | — | Segment to view seats for |
| `fare_class_code` | string | — | Service class/class code to filter seats by |

**Return:** SeatMap object with cars, compartments (if applicable), and individual place availability.

**Errors:**
- `SEGMENT_NOT_FOUND` — Segment does not exist
- `SEAT_MAP_UNAVAILABLE` — Operator does not provide seat maps for this train type
- `RESERVATION_NOT_REQUIRED` — Seat reservation is not available or not needed on this segment
- `SERVICE_CLASS_UNAVAILABLE` — Requested service class not available on this train

### check_price_availability
**Description:** Re-check live pricing and seat availability for an offer. Extends offer expiry by 15 minutes on success. If price changed ≤10%, returns updated pricing with warning. If price changed >10% or inventory lost, returns significant change error.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `offer_id` | string | — | Offer to re-check |
| `passenger_count` | integer | — | Override passenger count for re-pricing |
| `railcard_code` | string | — | Apply different railcard |

**Return:** Updated offer pricing, fare availability count, and new expiry timestamp.

**Errors:**
- `OFFER_EXPIRED` — Offer can no longer be checked
- `PRICE_INCREASED_SIGNIFICANTLY` — Price changed >10% from original offer (returns new pricing)
- `INVENTORY_LOST` — Fare class no longer has availability
- `TRAIN_DISRUPTION` — Service disruption affecting this journey

### create_booking
**Description:** Create a confirmed rail booking. Validates offer validity, traveler details (name, DOB, age category consistency), railcard eligibility, seat selection availability, and ticket delivery method. Creates a reservation with status CONFIRMED. Supports idempotency via affiliate_reference_id.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `offer_id` | string | — | Valid offer identifier |
| `travelers` | list | — | Array of Traveler objects |
| `selected_seats` | list | — | Optional: [{segment_id, traveler_id, car_number, place_number}] |
| `ancillaries` | list | — | Optional: [{type: "BICYCLE", quantity: 1}, {type: "PET"}] |
| `ticket_delivery_method` | string | "MOBILE_TICKET" | ETICKET, MOBILE_TICKET, or STATION_COLLECTION |
| `payment_method` | string | "CREDIT_CARD" | Payment method |
| `credit_card` | dict | — | {number, holder_name, expiry_month, expiry_year, cvv, brand} |
| `affiliate_reference_id` | string | — | Idempotency key |

**Return:** Booking object with status CONFIRMED, booking ID, total price, and confirmation timestamp.

**Errors:**
- `OFFER_EXPIRED` — Offer is no longer valid
- `OFFER_ALREADY_BOOKED` — Offer has already been converted to a booking
- `INVALID_TRAVELER_DETAILS` — Missing required traveler fields or inconsistent age category
- `TRAVELER_AGE_MISMATCH` — Traveler age does not match age category declared in offer
- `RAILCARD_INELIGIBLE` — Railcard conditions not met (age, time, companion)
- `SEAT_UNAVAILABLE` — Selected seat(s) no longer available
- `SEAT_RESERVATION_MANDATORY` — No seats selected but segment requires reservation
- `DELIVERY_METHOD_UNSUPPORTED` — Operator does not support requested delivery method
- `PAYMENT_FAILED` — Payment authorization failed
- `CARD_BRAND_NOT_ACCEPTED` — Card brand not accepted by operator
- `DUPLICATE_BOOKING` — affiliate_reference_id already used for a different successful booking
- `TICKET_LIMIT_REACHED` — Maximum number of travelers per booking exceeded (9)

### get_booking
**Description:** Retrieve full details of an existing booking, including traveler list, selected seats, pricing, and current status.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `booking_id` | string | — | Booking ID or confirmation reference |

**Return:** Full Booking object.

**Errors:**
- `BOOKING_NOT_FOUND` — Booking ID does not exist

### list_bookings
**Description:** List bookings with optional filters. Supports pagination.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `status` | string | — | Filter by booking status |
| `traveler_email` | string | — | Filter by traveler email |
| `operator_code` | string | — | Filter by operator |
| `date_from` | string | — | Booking creation date start |
| `date_to` | string | — | Booking creation date end |
| `page` | integer | 1 | Page number |
| `per_page` | integer | 20 | Results per page (max 100) |

**Return:** Paginated list of booking summaries.

### issue_tickets
**Description:** Issue eTickets for a confirmed booking. Transitions status from CONFIRMED to TICKETED. Generates ticket numbers and ticket URLs (QR code/PDF). Validates the ticketing deadline has not passed. If seat selection is mandatory and not yet performed, returns error.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `booking_id` | string | — | Booking to ticket |
| `delivery_email` | string | — | Email address to send tickets (if delivery method is MOBILE_TICKET or ETICKET) |

**Return:** List of Ticket objects with ticket numbers, status ISSUED, and download URLs.

**Errors:**
- `BOOKING_NOT_CONFIRMED` — Booking must be in CONFIRMED status to ticket
- `BOOKING_ALREADY_TICKETED` — Tickets already issued
- `TICKETING_DEADLINE_PASSED` — Ticketing window has closed
- `SEATS_NOT_SELECTED` — Seat selection required before ticketing (mandatory reservation segment)
- `DELIVERY_METHOD_FAILED` — Unable to deliver tickets to specified email

### cancel_booking
**Description:** Cancel a confirmed or ticketed booking. Calculates refund penalty based on fare class rules and time until departure. For CONFIRMED (pre-ticketing) bookings, follows fare class refund rules. For TICKETED bookings, different (usually stricter) rules apply. Supports simulate mode for penalty preview.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `booking_id` | string | — | Booking to cancel |
| `reason` | string | — | Optional cancellation reason |
| `simulate` | boolean | false | If true, returns penalty estimate without cancelling |

**Return:** {refund_amount, penalty_amount, currency, status (if not simulate)}

**Errors:**
- `BOOKING_NOT_FOUND` — Booking does not exist
- `BOOKING_ALREADY_CANCELLED` — Booking is already cancelled
- `BOOKING_ALREADY_REFUNDED` — Booking/order is already refunded
- `NON_REFUNDABLE_FARE` — Fare class does not permit refunds (e.g., Super Sparpreis, Advance)
- `NO_REFUND_AFTER_DEPARTURE` — Refund not available after departure for this fare class
- `CANCELLATION_WINDOW_CLOSED` — Refund deadline has passed

### change_booking
**Description:** Modify an existing booking by changing date, time, or seats. Cannot change origin/destination or operator (requires cancellation and rebook). Uses fare class change rules to calculate additional fee or refund.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `booking_id` | string | — | Booking to change |
| `new_offer_id` | string | — | New offer for the same route segment (new date/time) |
| `new_seats` | list | — | Optional new seat selections |
| `reason` | string | — | Reason for change |

**Return:** Updated Booking with recalculated pricing, change fee, and new status (AMENDED).

**Errors:**
- `BOOKING_NOT_FOUND` — Booking does not exist
- `CHANGE_NOT_ALLOWED_FOR_FARE` — Fare class does not permit changes
- `CHANGE_WINDOW_CLOSED` — Change deadline has passed (e.g., within 1hr of departure for Eurostar Standard)
- `ROUTE_CHANGE_NOT_ALLOWED` — Origin or destination cannot be changed
- `NEW_OFFER_EXPIRED` — The selected new offer has expired
- `SEATS_UNAVAILABLE_ON_NEW_TRAIN` — Requested seats not available on new service
- `FARE_DIFFERENCE_REQUIRED` — Additional payment needed (returns price difference)

### modify_ancillaries
**Description:** Add or remove ancillaries on an existing booking (bicycle reservation, pet travel). Validates availability and recalculates pricing. If ticketed, may trigger re-issuance.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `booking_id` | string | — | Booking to modify |
| `ancillaries` | list | — | [{type, quantity, operation: "ADD"/"REMOVE"/"SET"}] |

**Return:** Updated Booking with new pricing.

**Errors:**
- `BOOKING_NOT_FOUND`
- `ANCILLARY_UNAVAILABLE`
- `ANCILLARY_NOT_SUPPORTED_ON_ROUTE`

### generate_voucher
**Description:** Generate a travel itinerary/voucher document for a confirmed booking. Includes full journey details, traveler names, seat assignments, fare class, pricing, and QR code reference.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| `booking_id` | string | — | Booking to generate voucher for |
| `format` | string | "JSON" | JSON or PDF |

**Return:** Voucher object or URL to PDF.

---

## 7. Complexity Design

### 7.1 Lifecycle and State Machines

**Booking Lifecycle States:**
```
OFFER (search) → PENDING (pricing) → CONFIRMED (payment received) → TICKETED (tickets issued)
                                                                   → AMENDED (changed after confirmation)
                                                                   → CANCELLED (before ticketing, refund depends on fare)
                                                                   → REFUNDED (after ticketing, penalty depends on fare)
```

**Ticket Lifecycle States:**
```
ISSUED → VOIDED (cancelled before validation)
       → EXCHANGED (reissued to different train, old ticket linked to new)
       → REFUNDED (cancelled after issuance)
```

**Change Window State Machines (per fare class):**
- **Flex (Amtrak/Eurostar Premier):** Full flexibility — can change/refund up to departure (or even 48hrs after for Premier)
- **Value (Amtrak)/Standard (Eurostar):** Change allowed ≤1hr before departure; refund allowed ≥7 days before with fee
- **Advance (UK)/Sparpreis (DB):** Change allowed with £10/€10 fee before departure; no refund (except voucher for Sparpreis)
- **Low Cost (Italo):** Change allowed ≥72hr before with 60% fee; no refund
- **Super Sparpreis (DB):** No change, no refund — completely non-refundable

### 7.2 Rules (Condition → Outcome Policies)

**Rule R1 — Fare-Specific Refund Penalty Tiers**
Each fare class defines strict refund/change rules. A Value fare (Amtrak) incurs a 25% penalty if cancelled before departure; a Flex fare is fully refundable. An Advance ticket (UK) cannot be refunded at all (except for train cancellation). The system must apply the correct penalty based on fare class and time until departure, not a single universal policy.

**Rule R2 — Seat Reservation Mandate**
On mandatory-reservation trains (TGV, Eurostar, AVE, Frecciarossa, Italo), a booking cannot be confirmed or ticketed without seat selection. On optional-reservation trains (most DB ICE, UK National Rail regional), seat selection is optional but may be recommended during peak hours. The system enforces per-segment reservation_required flag.

**Rule R3 — Railcard Time-of-Day Minimum Fare**
The 16-25 Railcard (UK) offers 1/3 off most fares but imposes a £12 minimum fare on journeys starting between 04:30-09:59 Monday-Friday. If the discounted fare falls below £12, the discount is reduced so the final fare is exactly £12. This rule does not apply on public holidays or in July/August. The system must validate both time and date.

**Rule R4 — Railcard Companion Requirement**
The Two Together Railcard (UK) requires that both named cardholders travel together on the same itinerary. If only one cardholder is in the booking or the named companion is not present, the discount is invalid and must be removed. The system checks that at least two travelers have the same card linked.

**Rule R5 — Peak/Off-Peak Time Restrictions**
Off-Peak fares (UK) prohibit travel during morning peak (typically 04:30-09:30 arriving in London zone) and evening peak (16:00-19:00 departing London). If a journey segment falls within peak times, an Off-Peak fare is invalid and the system must enforce a different fare class or prevent booking.

**Rule R6 — Cross-Border Journey Limitations**
Amtrak does not support cross-border journeys via GDS systems (e.g., USA→Canada). The system must reject booking attempts for routes crossing unsupported borders per operator limitations.

**Rule R7 — Ticket Delivery Method Constraints**
Some operators do not support all delivery methods. Amtrak supports eTicket and station collection but not mobile QR in all markets. Italian operators strongly prefer mobile/PDF. Station collection requires a valid reference code and may have a pickup deadline (e.g., 1 hour before departure). The system validates per-operator availability.

**Rule R8 — Instant Cancellation Window**
DB allows free cancellation of any digital ticket within 3 hours (180 minutes) of purchase, regardless of fare class (even non-refundable Super Sparpreis). The system must store creation timestamp and check against this 3-hour window before applying ordinary fare rules.

**Rule R9 — No-Show Policy**
All fares are non-refundable and non-changeable after departure. A "no-show" (passenger does not board and does not cancel before departure) forfeits 100% of the ticket value regardless of fare class. The system enforces this by checking departure time against current time.

**Rule R10 — Child/Infant Discount Rules**
Children aged 6-14 receive 50% off adult fares (UK, Amtrak). Infants (0-5) travel free without a seat on most operators (no seat reservation), but on mandatory-reservation trains a child ticket (with seat) must be purchased if the infant requires a seat. Children aged 6-14 must have a seat on mandatory-reservation services.

### 7.3 Dependencies (Cross-Entity Checks)

**D1 — Offer Validity Chain (create_booking)**
Before creating a booking, the system must verify: (a) offer_id exists and is not expired (<30 min), (b) journey_id from offer is still active (train not cancelled), (c) fare_class_code from offer still has availability (availability_count > 0), (d) offer has not been previously converted to a booking. If any link in this chain fails, booking is rejected.

**D2 — Railcard Eligibility against Traveler (create_booking)**
When a traveler provides a railcard_code, the system must verify: (a) traveler's age is within railcard eligible_ages_min/max range, (b) if companion_required=true, at least two travelers share this railcard, (c) if peak_time_restricted=true and departure is during peak, min_fare applies, (d) railcard is active and issued by the operator serving this route. Failure on any check removes the discount.

**D3 — Seat Availability Dependency (create_booking)**
When selected_seats are provided: (a) each seat must be available on the SeatMap for the matching segment, (b) no two travelers can share the same seat on the same segment, (c) if a segment has reservation_required=true, at least one seat per traveler must be selected. If seats become unavailable between search and booking, the booking fails with SEAT_UNAVAILABLE.

**D4 — Payment Authorization Dependency (create_booking)**
The system must validate: (a) card brand is accepted by the operator (some operators exclude AMEX or DINERS), (b) card number passes Luhn check, (c) expiry date is in the future, (d) CVV is 3-4 digits. If payment fails, booking is not created (status remains PENDING but not persisted unless idempotency key is used).

**D5 — Change Allowance Chain (change_booking)**
Before allowing a change: (a) fare_class_code must have change_allowed=true, (b) current time must be before change deadline (e.g., ≤1hr before departure for Eurostar Standard), (c) new_offer must be valid and have the same origin/destination stations, (d) if seat changes are requested, new seats must be available. If any check fails, change is rejected.

**D6 — Refund Eligibility Chain (cancel_booking)**
Before calculating refund: (a) booking must not be already cancelled/refunded, (b) if ticketed, ticket must be in ISSUED status (not already EXCHANGED or REFUNDED), (c) refund must be permitted by fare class rules given time until departure, (d) if 3-hour instant cancellation window applies (DB rule), use full refund instead of standard fare rules. The chain determines the exact penalty.

**D7 — Ticketing Dependency (issue_tickets)**
Before issuing tickets: (a) booking must be in CONFIRMED status (not PENDING, not already TICKETED), (b) if any segment has reservation_required=true, seats must have been selected for all travelers on those segments, (c) ticketing deadline (if any, e.g., last_ticketing_date_time) must not have passed, (d) payment must have been successfully processed. If any fails, ticket issuance is blocked.

### 7.4 Constraints (Field-Level or Structural Limits)

**C1 — Maximum Travelers per Booking**
Maximum 9 passengers per booking (enforced across all operators). This is a real-world constraint: Amtrak limits self-service to 8 (phone can exceed); most European operators cap at 9.

**C2 — Maximum Changes per Journey**
Maximum 3 changes (transfers) per journey search. Journeys requiring 4+ changes are not returned by search_journeys.

**C3 — Advance Booking Horizon**
Tickets cannot be booked more than 12 months (365 days) in advance of departure date. Some fare families have shorter horizons (Advance tickets typically 12 weeks).

**C4 — Station Collection Deadline**
For STATION_COLLECTION delivery, tickets must be collected no later than 1 hour before departure. After this deadline, collection reference expires and the ticket is void.

**C5 — Booking Window for Advance Fares**
Advance fares (UK) are available from 12 weeks before departure up to 10 minutes before departure. Outside this window, only Off-Peak or Anytime fares are available.

**C6 — Currency Constraint**
All prices within a single booking must be in the same currency. Cross-currency bookings are not supported (must be split into separate bookings per currency).

**C7 — Infant-to-Adult Ratio**
Infants (0-5) cannot exceed the number of adults in a booking. Each infant must be accompanied by at least one adult (age 15+).

**C8 — Child Age Validation**
Children (age 6-14) must have age properly verified against date_of_birth and departure date. Children turning 15 on the travel date must be booked as ADULT, not CHILD.

**C9 — Name Change Restriction**
After ticketing, traveler names cannot be changed on non-flexible fares. Even on flexible fares, name changes may incur fees and require operator intervention (cannot be self-service).

**C10 — Minimum Connection Time**
Between segments (changes), a minimum connection time is enforced: 15 minutes for same-station changes, 30 minutes for different-station changes within the same city, 60 minutes for cross-city changes. Journey offers violating minimums are filtered out.

**C11 — Offer Expiry Hard Limit**
All offers expire exactly 30 minutes after creation (or after last check_price_availability refresh). After expiry, the offer cannot be booked, checked, or used in any operation. The system strictly enforces this timestamp.

**C12 — Bicycle/Pet Limitations**
Bicycle reservations are limited to 1 per traveler and require a specific bike storage space. Pet travel is limited to small animals in carriers and may be prohibited on certain trains (e.g., Eurostar). Not all segments support ancillaries.

---

## 8. Reference Data

### 8.1 Station Reference (20 entries)

| Code | Name | City Code | Country | Timezone |
|---|---|---|---|---|
| FRPLY | Paris Gare de Lyon | FRPAR | FR | Europe/Paris |
| FRPDG | Paris Gare du Nord | FRPAR | FR | Europe/Paris |
| FRLPD | Lyon Part Dieu | FRLYS | FR | Europe/Paris |
| FRMRS | Marseille Saint-Charles | FRMRS | FR | Europe/Paris |
| DEBHF | Berlin Hauptbahnhof | DEBER | DE | Europe/Berlin |
| DEFDH | Frankfurt (Main) Hbf | DEFRA | DE | Europe/Berlin |
| DEMUC | München Hbf | DEMUC | DE | Europe/Berlin |
| DEHAM | Hamburg Hbf | DEHAM | DE | Europe/Berlin |
| ITRME | Roma Termini | ITROM | IT | Europe/Rome |
| ITMIL | Milano Centrale | ITMIL | IT | Europe/Rome |
| ITFRS | Firenze Santa Maria Novella | ITFLR | IT | Europe/Rome |
| GBLHS | London St Pancras Int'l | GBLON | GB | Europe/London |
| GBEUS | London Euston | GBLON | GB | Europe/London |
| GBLBG | London Paddington | GBLON | GB | Europe/London |
| ESBUC | Madrid Chamartín | ESMAD | ES | Europe/Madrid |
| ESBCN | Barcelona Sants | ESBCN | ES | Europe/Madrid |
| NYP | New York Penn Station | NYC | US | America/New_York |
| WAS | Washington Union Station | WAS | US | America/New_York |
| CHI | Chicago Union Station | CHI | US | America/Chicago |
| LAX | Los Angeles Union Station | LAX | US | America/Los_Angeles |

### 8.2 Operator Reference (10 entries)

| Code | Name | Country | IATA Code |
|---|---|---|---|
| AMTRAK | Amtrak | US | 2V |
| SNCF | SNCF (French National Railway) | FR | 2C |
| DB | Deutsche Bahn | DE | (via Trainline) |
| EUROSTAR | Eurostar International | GB/FR/BE | (via Trainline) |
| TRENITALIA | Trenitalia (Frecce) | IT | (via Trainline) |
| ITALO | Italo NTV | IT | (via Trainline) |
| RENFE | Renfe Operadora | ES | 8X |
| SJ | SJ AB | SE | 2D |
| RR | Russian Railways (RZD) | RU | RR |
| BENE | BENE (Belgian Rail) | BE | 6X |

### 8.3 FareClass Reference (15 entries)

| Code | Operator | Service Class | Change | Refund | Seat Selection |
|---|---|---|---|---|---|
| VALUE | AMTRAK | STANDARD | No | 75% refund (25% penalty) | Not included |
| FLEX | AMTRAK | STANDARD | Yes, no fee | Full refund | Not included |
| SALE | AMTRAK | STANDARD | No | 50% refund | Not included |
| SUPER_SPARPREIS | DB | STANDARD | No | No refund | Optional (€4.50) |
| SPARPREIS | DB | STANDARD | No (voucher -€10) | Voucher minus €10 | Optional (€4.50) |
| FLEXPREIS | DB | STANDARD | Yes, free before validity | Full refund (or -€30) | Optional (€4.50) |
| STANDARD | EUROSTAR | STANDARD | Yes, no fee ≤1hr | Refund -€25 (≥7 days) | After booking (free) |
| PLUS | EUROSTAR | STANDARD_PLUS | Yes, no fee ≤1hr | Refund -€25 (≥7 days) | Yes (free) |
| PREMIER | EUROSTAR | PREMIUM | Yes, no fee ≤48hr after | Full refund ≤48hr after | Yes (free) |
| ECONOMY | TRENITALIA | STANDARD | Yes (20% fee) | 80% refund (20% penalty) | Yes (free) |
| FLEX_TRENITALIA | TRENITALIA | STANDARD | Yes, no fee | 80% refund (20% penalty) | Yes (free) |
| LOW_COST | ITALO | STANDARD | Yes (60% fee, ≥72hr) | No refund | Yes (free) |
| ECONOMY_ITALO | ITALO | STANDARD | Yes (20% fee) | 40% refund (50% penalty) | Yes (free) |
| FLEX_ITALO | ITALO | STANDARD | Yes, no fee | 80% refund (20% fee) | Yes (free) |
| ADVANCE | UK_NATIONAL | STANDARD | Yes (£10 fee) | No refund | Yes (free) |

### 8.4 Railcard Reference (10 entries)

| Code | Name | Operator | Discount | Min Fare | Age Range | Notes |
|---|---|---|---|---|---|---|
| BA_25 | BahnCard 25 | DB | 25% | 0 | All | 25% off Flexpreis and Sparpreis |
| BA_50 | BahnCard 50 | DB | 50% | 0 | All | 50% off Flexpreis only |
| RC_16_25 | 16-25 Railcard | UK_NATIONAL | 33.33% | £12 | 16-25 | 1/3 off; £12 min before 10am weekdays |
| RC_SENIOR | Senior Railcard | UK_NATIONAL | 33.33% | £12 | 60+ | Off-peak only |
| RC_TWO_TOGETHER | Two Together Railcard | UK_NATIONAL | 33.33% | £12 | 16+ | Both holders travel together |
| RC_FAMILY | Family & Friends Railcard | UK_NATIONAL | 33.33% | £1 | Adult+Child | 1/3 off adults, 60% off kids |
| CA_JEUNE | Carte Avantage Jeune | SNCF | 30% | 0 | 12-27 | Valid on TGV InOui/Intercités |
| CA_SENIOR | Carte Avantage Senior | SNCF | 30% | 0 | 60+ | Valid on TGV InOui/Intercités |
| CA_FAMILLE | Carte Avantage Famille | SNCF | 30% | 0 | Adult+Child | With children under 18 |
| AGR_MEMBER | Amtrak Guest Rewards Member | AMTRAK | Points | 0 | All | Earn 2 points per $1 |

### 8.5 Train Type Reference

| Type Code | Display Name | Reservation | Examples |
|---|---|---|---|
| HIGH_SPEED | High-Speed Train | Mandatory | TGV, ICE, AVE, Frecciarossa, Italo, Eurostar, Acela |
| INTERCITY | InterCity Train | Optional | IC, EC, InterCity, Northeast Regional |
| REGIONAL | Regional/Local Train | Not available | RE, RB, TER, Regional, S-Bahn |
| NIGHT | Night Train (seated) | Mandatory | NightJet seated, AutoTrain |
| SLEEPER | Sleeper Train | Mandatory (per berth) | NightJet couchette/sleeper, California Zephyr sleeper |

### 8.6 Sample Journey Data

| Origin | Destination | Operator | Duration | Changes | Fare Classes Available |
|---|---|---|---|---|---|
| FRPLY (Paris) | FRLPD (Lyon) | SNCF | 2h06m | 0 | STANDARD, PREMIER |
| FRPDG (Paris) | GBLHS (London) | EUROSTAR | 2h16m | 0 | STANDARD, PLUS, PREMIER |
| DEBHF (Berlin) | DEMUC (München) | DB | 4h00m | 0 | SUPER_SPARPREIS, SPARPREIS, FLEXPREIS |
| ITRME (Rome) | ITMIL (Milan) | TRENITALIA | 2h55m | 0 | ECONOMY, FLEX_TRENITALIA |
| ITRME (Rome) | ITMIL (Milan) | ITALO | 3h00m | 0 | LOW_COST, ECONOMY_ITALO, FLEX_ITALO |
| NYP (NYC) | WAS (Washington) | AMTRAK | 2h45m | 0 | VALUE, FLEX, SALE |
| GBLHS (London) | FRPDG (Paris) | EUROSTAR | 2h16m | 0 | STANDARD, PLUS, PREMIER |
| GBEUS (London) | GBLBG (London Paddington) | UK_NATIONAL | 15m | 1 | ADVANCE, ANYTIME |
| FRPLY (Paris) | ITMIL (Milan) | SNCF + TRENITALIA | 6h55m | 1 | STANDARD (TGV to Turin), ECONOMY (Turin-Milan) |
| DEBHF (Berlin) | FRPDG (Paris) | DB + SNCF | 8h30m | 1 | SPARPREIS + STANDARD |

---

## 9. Sources

| URL | Contribution |
|---|---|
| `https://files.developer.sabre.com/doc/providerdoc/rail/RailServicesDescription_v1.12.0.html` | Sabre Rail Web Services — core reference for GDS rail booking architecture: RailShop, RailManageBooking, RailManageTicket, RailManageAfterSales, RailReservationRead, RailCancel services; vendor-specific handling (SNCF 2C, Amtrak 2V, RZD RR, RENFE 8X, SJ 2D, Trainline 3Y); station codes, timezone handling, fare class codes (BUS/LEI), seat maps with Car→Compartment→Place hierarchy, availability details, CO2 emission data, passenger type quantities |
| `https://www.altexsoft.com/blog/rail-booking-integration/` | Market overview of European rail distribution, comparison with aviation GDS model, challenges of multi-operator integration, rail ticket types by country |
| `https://www.thetrainline.com/solutions/api` | Trainline Global API — 270 carriers, 45 countries, station URN format, mobile eTicket delivery, split ticketing for UK, railcard support |
| `https://www.amtrak.com/guide-to-fares` | Amtrak fare structure: Value (75% refund, 25% penalty), Flex (full refund, changeable), Sale (50% refund), Business class rules, private room cancellation tiers |
| `https://www.prnewswire.com/news-releases/amtrak-customers-now-benefit-from-more-flexible-and-affordable-fares-301970572.html` | Amtrak simplified fare structure announcement (Oct 2023): Flex vs Value vs Sale breakdown |
| `https://int.bahn.de/en/offers/saver-fare-flexible-fare/flexible-fare` | DB Flexpreis rules: cancellation free before 1st validity day, €30 fee after, BahnCard discounts (25%/50%), City-Ticket integration, children travel free |
| `https://int.bahn.de/en/booking-information/exchanges-refunds` | DB Sparpreis/Super Sparpreis cancellation: €10 fee for Sparpreis voucher refund, no refund for Super Sparpreis, 3-hour instant cancellation window for all digital tickets |
| `https://www.eurostar.com/us-en/travel-info/travel-planning/eurostar-fares-and-fees` | Eurostar fare classes: Standard, Plus, Premier — exchange/refund rules per class, boarding guarantee for Premier, lounge access, seat selection policies |
| `https://www.nationalrail.co.uk/tickets-railcards-and-offers/ticket-types/advance-tickets/` | UK Advance tickets: non-refundable, changeable for £10 fee + fare diff, 12-week booking horizon, 50% child discount, 1/3 Railcard discount |
| `https://www.nationalrail.co.uk/tickets-railcards-and-offers/ticket-types/anytime-tickets/` | UK Anytime tickets: fully flexible, any train, any time, fully refundable before departure |
| `https://www.16-25railcard.co.uk/about-the-railcard/using-your-railcard/` | 16-25 Railcard: £12 minimum fare before 10am weekdays, excluded in July/August, 1/3 off Standard Anytime/Off-Peak/Advance |
| `https://www.italotreno.com/en/the-train/fares` | Italo fare families: Flex (80% refund, 20% fee), Economy (40% refund, 50% fee), Low Cost (no refund, 60% change fee ≥72hr) |
| `https://www.trenitalia.com/en/html/trenitalia/Info_Tariffe_en_LeFrecce.html` | Trenitalia Frecce fares: Economy (20% change fee, 80% refund minus 20%), refund before departure only |
| `https://www.sbb.ch/en/offers/seat-reservations` | Seat reservation rules: mandatory on TGV, optional on most SBB services, reservation fees, bicycle reservations |
| `https://trainfyi.com/guides/seat-reservation-guide/` | Comprehensive guide to mandatory vs optional seat reservations by European train type (TGV, Eurostar, AVE, Frecciarossa, Italo, ICE, NightJet, regional) |
| `https://www.italiarail.com/train-travel-basics/what-seating-trains` | European train seating: compartment vs open-saloon cars, seat numbering conventions, directional seating |
| `https://help.omio.com/hc/en-us/articles/360019143454-Italo` | Italo fare change/refund specifics: Love Italy (non-changeable/non-refundable) through Flex (change up to 3min before, 80% refund minus 20%) |
| `https://www.wanderu.com/blog/amtrak-fare-types-guide/` | Amtrak fare comparison table: Value vs Flex vs Sale vs Business, seat selection availability per fare, Guest Rewards point earnings |
| `https://www.thetravel.com/amtrak-increases-value-fare-cancellation-penalty-fee-starting-from-april-13/` | Amtrak Value fare penalty increase from 25% to 30% (April 2026) |
| `https://help.eurostar.com/faq/us-en/question/Can-I-choose-my-seat` | Eurostar seat selection: free after booking for Standard, included for Plus/Premier; not available on SNAP bookings |
| `https://www.ricksteves.com/travel-tips/transportation/trains/reservations` | Practical guide to European train seat reservations — most trains don't require them but high-speed and night trains do |