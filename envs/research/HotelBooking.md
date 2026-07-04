# HotelBooking — Research Report

## 1. Existing-Environment Analysis

| Domain | Environments | Coverage |
|--------|-------------|----------|
| Travel | FlightBooking | One complex airline booking system covering search → pricing → booking → ancillaries → payment → ticketing → cancellation → change |
| All others (finance, health, legal, academic, resource, social_media, business, security, ip, code, energy, environment, agriculture, film, gaming) | None | Completely uncovered |

**Gap identified**: The travel domain has only **FlightBooking**. The natural counterpart — accommodation — is missing entirely. Travelers who book flights also need hotels. A HotelBooking environment fills this as an **adjacent system** (users operate both alongside each other), creating a coherent travel ecosystem.

---

## 2. Proposed Research Directions

### Candidate A: **HotelBooking** (travel domain)
A full hotel booking system modeled on the real-world **Hotelbeds Booking API** (a leading GDS/B2B hotel booking API). Covers property search, room availability by occupancy, multi-night pricing, board types, cancellation policies with tiered penalties, booking confirmation, modification, cancellation, and reconfirmation. Adds real-world complexity: length-of-stay pricing, minimum-night restrictions, non-refundable vs. flexible rates, multi-room bookings across different room types, tolerance-based price rechecking, and seasonal rate rules.

### Candidate B: **MedicalAppointment** (health domain)
A healthcare scheduling system based on FHIR Appointment/Slot/Schedule resources. Patient-provider matching, insurance verification, prior authorization, appointment types with varying durations, cancellation/no-show policies, and referral requirements.

### Candidate C: **CourseRegistration** (academic domain)
A university course registration system. Prerequisite chains, time conflict detection, waitlists with auto-enrollment, enrollment caps per section, holds/fees, and transcript generation.

**Commitment: HotelBooking**
Why: (1) Direct counterpart to FlightBooking — they share the same end-user workflow (search → price → book → manage), enabling a future multi-environment travel ecosystem. (2) Hotel pricing is genuinely more complex than flight pricing (LOS rules, occupancy-based pricing, board combinations, seasonal restrictions, tiered cancellation policies), offering a different complexity profile from FlightBooking. (3) The Hotelbeds API is an authentic, production-grade API with rich documentation, providing a solid real-world foundation.

---

## 3. Overview

**Name**: HotelBooking  
**Domain**: travel

The system simulates a **hotel booking platform** connected to a Global Distribution System (GDS). A user searches for hotels in a destination, reviews available rooms with different board and rate plans, gets price snapshots, books one or more rooms for one or more guests, manages the booking, modifies dates or boards, and cancels with penalty calculation.

**Core resources and relationships**:
- **Destination** → contains many **Hotels** (by zone/area)
- **Hotel** → offers multiple **RoomTypes**, each with many **RatePlans**
- **RatePlan** → a combination of **room type + board type + occupancy + cancellation policy + pricing rules**
- **RateOffer** → a priced, time-bound quote for a specific rate plan on specific dates
- **Booking** → one or more **BookedRooms**, each with **Guests**, referencing a rate offer at confirmation
- **CancellationQuote** → calculated penalty based on the cancellation policy tier triggered by the current date

**Lifecycle**: Search → (optional CheckRate) → Book → (optional Modify) → Cancel

---

## 4. Research Findings

### From the Hotelbeds Booking API (real-world foundation)

**Availability Search** (`POST /hotels`):
- Requires `stay` (checkIn, checkOut), `occupancies` (rooms, adults, children per room group), and either `hotels` (by code list, max 2000) or `geolocation` (lat/long + radius)
- Returns hotels with room codes, board codes, rate keys, net prices, allotment counts, cancellation policies (tiers with amounts and from-dates), taxes (included/excluded), promotions
- Rate `rateType` is either `BOOKABLE` (bookable immediately) or `RECHECK` (requires checkrate step)
- Rate `rateClass` can be `NOR` (normal), `NRF` (non-refundable), `PAQ` (package)
- Room codes follow patterns like `DBT.ST` (Double/Twin Standard), `JSU.C2` (Junior Suite Capacity 2), `SUI.WV` (Suite With Views)

**CheckRate** (`POST /checkrates`):
- Optional for BOOKABLE rates, **mandatory** for RECHECK rates
- Returns up-to-date price, rate breakdown (daily rates, discounts, supplements), cancellation policies, and **upselling** options (higher-category rooms at same hotel)

**Booking** (`POST /bookings`):
- Requires `holder` (name, surname), `rooms[]` (rateKey + paxes), `clientReference`
- Optional `tolerance` (percentage of price increase allowed between availability and booking, default 2%)
- If price changes beyond tolerance, booking fails with `PRODUCT_ERROR` ("Price has changed")
- Returns booking with `reference` (format: `XXX-YYYYYY`), `status` (CONFIRMED/CANCELLED), room-level status, cancellation policies on the confirmed rate

**Booking management**:
- **Detail** (`GET /bookings/{bookingId}`): full booking snapshot
- **List** (`GET /bookings`): filter by creation/check-in date range, status, hotel, destination, paginated
- **Change** (`PUT /bookings/{bookingId}`): update client reference, remarks, holder, check-in/out dates, board plans, passenger names, add/remove rooms (partial cancellation). Has `mode`: `SIMULATION` (preview costs) or `UPDATE` (apply changes)
- **Cancellation** (`DELETE /bookings/{bookingId}?cancellationFlag=CANCELLATION|SIMULATION`): simulate or execute. Returns cancellation reference. Applies the appropriate cancellation policy tier based on current date/time relative to policy deadlines

**Cancellation Policies**:
- Each rate has 1-3 `cancellationPolicy` entries: `{amount, from}` where `from` is the datetime after which that penalty applies
- Example: policy 1: 50% penalty from 14 days before check-in; policy 2: 100% penalty from 2 days before check-in
- NRF (non-refundable) rates have 100% penalty from the booking creation date

**Boards** (board types):
- RO: Room Only, BB: Bed & Breakfast, HB: Half Board, FB: Full Board, AI: All Inclusive, SC: Self Catering

**Payment Types**:
- `AT_WEB`: pay online at booking time
- `AT_HOTEL`: pay at the hotel (Liberate model)

### From hotel revenue management industry (complexity layer)

**Length-of-Stay (LOS) Pricing**:
- Real hotels adjust nightly rates based on total stay duration
- "Stay 3 nights, get 10% off" or "4 for 3" promotions
- Minimum stay restrictions: 2-night minimum on weekends, 3-night minimum on holiday periods, 7-night minimum during peak season

**Seasonal rate rules**:
- Rates vary by season (low, shoulder, high, peak)
- High season: higher base rates, stricter cancellation, minimum stays enforced
- Low season: discounts, flexible cancellation, no minimum stay

**Dynamic pricing reality**:
- Hotelbeds API returns final net prices, but real-world prices fluctuate based on demand, occupancy, and booking lead time
- The API's `tolerance` mechanism (default 2%) models this — prices can increase slightly between search and booking

**Occupancy-based pricing**:
- Same room costs differently for 1 adult vs. 2 adults vs. 2 adults + 1 child
- Children ages matter (different rates for ages 0-2, 3-12, 13+)

---

## 5. Entities

### Destination
- **Purpose**: Geographic grouping for hotels (city/area)
- Fields:
  - `destination_code` (string, PK) — 3-letter code (e.g., "PMI", "LON", "NYC")
  - `destination_name` (string) — Human-readable name (e.g., "Majorca", "London", "New York City")
  - `country_code` (string) — ISO 3166-1 alpha-2
  - `timezone` (string) — IANA timezone identifier

### Hotel
- **Purpose**: A property/establishment offering accommodations
- Fields:
  - `hotel_code` (integer, PK) — Internal hotel identifier
  - `name` (string) — Full hotel name
  - `destination_code` (string, FK→Destination)
  - `zone_code` (integer) — Area/zone code within destination
  - `zone_name` (string) — Zone name
  - `category_code` (string) — e.g., "3EST", "4EST", "5EST"
  - `category_name` (string) — e.g., "3 STARS", "4 STARS", "5 STARS"
  - `latitude` (float) — Decimal latitude
  - `longitude` (float) — Decimal longitude
  - `currency` (string, default="EUR") — ISO 4217 currency for pricing
  - `is_active` (boolean, default=True) — Whether the hotel is sellable
  - `min_rate` (float, nullable) — Minimum available rate across all rooms (computed)
  - `max_rate` (float, nullable) — Maximum available rate across all rooms (computed)

### RoomType
- **Purpose**: A category of room at a hotel (e.g., "Double or Twin STANDARD")
- Fields:
  - `room_code` (string, PK) — Internal room type code (e.g., "DBT.ST", "JSU.C2", "SUI.WV")
  - `hotel_code` (integer, FK→Hotel)
  - `name` (string) — Description of the room
  - `max_adults` (integer) — Maximum adult occupancy
  - `max_children` (integer) — Maximum child occupancy
  - `max_total_occupancy` (integer) — Total person limit
  - `is_active` (boolean, default=True)

### BoardType
- **Purpose**: Meal plan option (e.g., Room Only, Breakfast, Half Board)
- Fields:
  - `board_code` (string, PK) — Code (RO, BB, HB, FB, AI, SC)
  - `name` (string) — Full name ("Room Only", "Bed & Breakfast", etc.)
  - `description` (string) — What's included

### RatePlan
- **Purpose**: A pricing and rules configuration for a room+board+occupancy combination on specific dates
- Fields:
  - `rate_plan_id` (string, UUID, PK)
  - `hotel_code` (integer, FK→Hotel)
  - `room_code` (string, FK→RoomType)
  - `board_code` (string, FK→BoardType)
  - `rate_class` (string, enum: "NOR", "NRF", "PAQ") — Normal, Non-Refundable, Package
  - `rate_type` (string, enum: "BOOKABLE", "RECHECK") — Whether checkrate is mandatory
  - `base_net_price` (float) — Base nightly net price in hotel currency (for standard occupancy)
  - `currency` (string) — ISO 4217
  - `allotment` (integer) — Total room inventory allocated to this plan
  - `payment_type` (string, enum: "AT_WEB", "AT_HOTEL")
  - `is_packaging` (boolean, default=False) — Whether this rate is for packaging
  - `advance_purchase_min_days` (integer, default=0) — Minimum days before check-in to book
  - `advance_purchase_max_days` (integer, default=365) — Maximum days before check-in to book
  - `min_stay_nights` (integer, default=1) — Minimum length of stay
  - `max_stay_nights` (integer, default=90) — Maximum length of stay
  - `closed_on_arrival` (boolean, default=False) — Whether arrivals are blocked on this plan
  - `closed_on_departure` (boolean, default=False) — Whether departures are blocked on this plan
  - `stop_sale` (boolean, default=False) — Whether sales are suspended

### CancellationPolicy
- **Purpose**: A tier in a cancellation penalty schedule for a rate plan
- Fields:
  - `cancellation_policy_id` (string, UUID, PK)
  - `rate_plan_id` (string, FK→RatePlan)
  - `penalty_percent` (float) — Penalty as percentage of total booking value (0-100)
  - `from_days_before_checkin` (integer) — This tier applies when cancellation is made this many days before check-in (0 = at check-in day, -1 = after check-in, etc.)

### RateOffer
- **Purpose**: A time-bound, priced quote for a specific rate plan on specific dates for a specific occupancy
- Fields:
  - `offer_id` (string, UUID, PK)
  - `rate_plan_id` (string, FK→RatePlan)
  - `hotel_code` (integer) — Denormalized for quick access
  - `room_code` (string) — Denormalized
  - `board_code` (string) — Denormalized
  - `check_in` (string, date) — YYYY-MM-DD
  - `check_out` (string, date) — YYYY-MM-DD
  - `nights` (integer) — Computed length of stay
  - `num_rooms` (integer) — Number of rooms requested
  - `adults` (integer) — Adults per room
  - `children` (integer) — Children per room
  - `child_ages` (list of integers, nullable) — Ages if children present
  - `total_net` (float) — Total net price for all rooms × nights
  - `total_taxes` (float) — Total taxes
  - `total_gross` (float) — Total price with taxes
  - `currency` (string)
  - `rate_key` (string) — Compound key used for booking (matches Hotelbeds format)
  - `allotment_available` (integer) — Rooms still available at this rate
  - `cancellation_policies` (list of dicts) — Applicable penalty tiers (denormalized)
  - `expires_at` (string, ISO 8601) — Offer validity deadline
  - `is_recheck` (boolean) — Whether checkrate is needed before booking

### Guest
- **Purpose**: A person staying at the hotel
- Fields:
  - `guest_id` (string, UUID, PK)
  - `first_name` (string)
  - `last_name` (string)
  - `guest_type` (string, enum: "AD", "CH") — Adult or Child
  - `age` (integer, nullable) — Required for children
  - `email` (string, nullable)
  - `phone` (string, nullable)

### Booking
- **Purpose**: A confirmed hotel reservation
- Fields:
  - `booking_id` (string, UUID, PK)
  - `booking_reference` (string) — Unique locator (format: `XXX-YYYYYY`)
  - `status` (string, enum: "CONFIRMED", "CANCELLED", "PRE_CONFIRMED")
  - `holder_first_name` (string)
  - `holder_last_name` (string)
  - `client_reference` (string) — External reference max 20 chars
  - `remark` (string, max 2000 chars, nullable)
  - `hotel_code` (integer, FK→Hotel)
  - `check_in` (string, date)
  - `check_out` (string, date)
  - `total_net` (float)
  - `total_gross` (float)
  - `currency` (string)
  - `pending_amount` (float)
  - `created_at` (string, ISO 8601)
  - `modification_policies` (dict) — `{cancellation: bool, modification: bool}`
  - `cancellation_reference` (string, nullable) — Populated if cancelled

### BookedRoom
- **Purpose**: A specific room within a booking (one booking can have multiple rooms, possibly of different types)
- Fields:
  - `booked_room_id` (string, UUID, PK)
  - `booking_id` (string, FK→Booking)
  - `room_id` (integer) — Room number within the booking
  - `room_code` (string) — Room type booked
  - `room_name` (string) — Description
  - `board_code` (string)
  - `board_name` (string)
  - `status` (string, enum: "CONFIRMED", "CANCELLED")
  - `adults` (integer)
  - `children` (integer)
  - `supplier_reference` (string, nullable) — Hotel's confirmation number (arrives asynchronously)
  - `rate_key` (string) — The rate key used at booking
  - `rate_class` (string)
  - `net` (float) — Net price for this room
  - `selling_rate` (float, nullable) — If hotelMandatory model
  - `payment_type` (string)
  - `cancellation_policies` (list of dicts) — Confirmed penalty tiers
  - `guests` (list of guest objects) — Guests assigned to this room

### CancellationQuote
- **Purpose**: Pre-calculated penalty and refund for a booking cancellation
- Fields:
  - `quote_id` (string, UUID, PK)
  - `booking_id` (string, FK→Booking)
  - `is_simulation` (boolean)
  - `cancellation_policy_applied` (string) — Description of which tier was used
  - `penalty_amount` (float) — Total penalty in currency
  - `refund_amount` (float) — Amount refundable after penalty
  - `total_booking_value` (float) — Original booking total
  - `expires_at` (string, ISO 8601) — Quote validity (15 minutes)
  - `cancellation_fee_breakdown` (list) — Per-room penalty details

---

## 6. Tools

### search_hotels
- **Parameters**:
  - `destination_code` (string, required) — 3-letter destination code
  - `check_in` (string, required) — YYYY-MM-DD, must be in the future
  - `check_out` (string, required) — YYYY-MM-DD, must be after check_in
  - `occupancies` (list of dicts, required) — `[{rooms: int, adults: int, children: int, child_ages: [int]?}]`
  - `hotel_codes` (list of integers, optional) — Filter by specific hotels (max 100)
  - `min_category` (integer, optional, 1-5) — Minimum star rating
  - `max_category` (integer, optional, 1-5) — Maximum star rating
  - `board_codes` (list of strings, optional) — Filter by board type
  - `room_codes` (list of strings, optional) — Filter by room type
  - `min_rate` (float, optional) — Minimum total price filter
  - `max_rate` (float, optional) — Maximum total price filter
  - `currency` (string, default="EUR")
  - `max_results` (integer, default=20, max=50)
- **Behavior**: Validates destination exists, check-in is future, check-out > check-in, occupancies are valid (max 4 rooms per occupancy group, max 4 adults per room, max 3 children per room). Retrieves hotels and rate plans matching criteria. For each matching rate plan, computes the total price (base × nights × rooms, with LOS discounts if applicable). Returns RateOffer objects sorted by total_gross ascending. Simulates ±5% price fluctuation with 20% probability to model real API behavior.
- **Returns**: List of RateOffer objects
- **Errors**: `INVALID_DESTINATION`, `INVALID_DATES`, `INVALID_OCCUPANCY`, `NO_AVAILABILITY`

### check_rate
- **Parameters**:
  - `offer_id` (string, required)
- **Behavior**: Fetches the rate offer, re-validates allotment, re-calculates price (may fluctuate ±3% from original with 15% probability). Returns up-to-date pricing, confirmed cancellation policies, and **upselling options** (alternative higher-category rooms at same hotel with price difference). If the rate_type is RECHECK, this step is mandatory before booking.
- **Returns**: Updated RateOffer with `upselling_options` list (additional RateOffers for superior rooms)
- **Errors**: `OFFER_EXPIRED`, `ALLOTMENT_EXHAUSTED`, `PRICE_CHANGED`, `RECHECK_REQUIRED`

### create_booking
- **Parameters**:
  - `offer_id` (string, required) — Must be a valid, non-expired offer
  - `holder` (dict, required) — `{first_name: string, last_name: string}`
  - `rooms` (list of dicts, required) — `[{room_id: int, guests: [{first_name, last_name, type, age?}]}]`
  - `client_reference` (string, optional, max 20 chars)
  - `remark` (string, optional, max 2000 chars)
  - `tolerance` (float, optional, default=2.0) — Acceptable price increase percentage
- **Behavior**: Validates offer is not expired. Re-checks price; if price increased beyond tolerance, fails with PRICE_CHANGED. Validates room occupancy limits per guest composition. Creates Booking with status CONFIRMED. Reduces allotment for the rate plan. Returns full booking with reference.
- **Returns**: Booking object (with booking_reference, status="CONFIRMED")
- **Errors**: `OFFER_EXPIRED`, `ALLOTMENT_EXHAUSTED`, `PRICE_CHANGED` (if > tolerance), `INVALID_HOLDER`, `INVALID_GUESTS` (capacity exceeded), `STOP_SALE`, `BOOKING_FAILED`

### get_booking
- **Parameters**:
  - `booking_reference` (string, required) — Booking reference or booking_id
- **Behavior**: Retrieves full booking details including all BookedRooms, guests, rate info, cancellation policies, supplier references, payment status.
- **Returns**: Full Booking object with nested BookedRooms and Guests
- **Errors**: `BOOKING_NOT_FOUND`

### list_bookings
- **Parameters**:
  - `status` (string, optional, enum: "CONFIRMED", "CANCELLED", "ALL")
  - `destination_code` (string, optional)
  - `hotel_code` (integer, optional)
  - `check_in_from` (string, optional, date)
  - `check_in_to` (string, optional, date)
  - `created_from` (string, optional, date)
  - `created_to` (string, optional, date)
  - `from` (integer, default=1) — Pagination start
  - `to` (integer, default=20) — Pagination end
- **Behavior**: Returns paginated list of bookings matching filters, sorted by creation date descending.
- **Returns**: `{bookings: [Booking], from: int, to: int, total: int}`
- **Errors**: none

### modify_booking
- **Parameters**:
  - `booking_reference` (string, required)
  - `mode` (string, required, enum: "SIMULATION", "UPDATE")
  - `changes` (dict, optional) — Supported fields: `holder` (dict), `remark` (string), `client_reference` (string), `check_in` (string), `check_out` (string), `board_code` (string), `rooms_to_add` (list of occupancy+guest dicts), `rooms_to_remove` (list of room IDs), `updated_guests` (list of {room_id, guests})
- **Behavior**: Validates booking exists and is CONFIRMED. In SIMULATION mode, previews the cost changes (additional charges or refunds). In UPDATE mode, applies changes. Check-in/out changes and board changes re-price the stay. Adding rooms requires rate plan availability. Removing rooms (partial cancellation) triggers cancellation policy per room.
- **Returns**: Booking object with updated values and `modification_summary` (additional_charge, refund_amount)
- **Errors**: `BOOKING_NOT_FOUND`, `BOOKING_CANCELLED`, `MODIFICATION_NOT_ALLOWED`, `ALLOTMENT_EXHAUSTED`, `INVALID_CHANGE`

### cancel_booking
- **Parameters**:
  - `booking_reference` (string, required)
  - `flag` (string, required, enum: "SIMULATION", "CANCELLATION")
  - `room_ids` (list of integers, optional) — For partial cancellation
- **Behavior**: In SIMULATION mode, calculates penalties based on current date vs. cancellation policy tiers. Returns a CancellationQuote. In CANCELLATION mode, applies the cancellation — updates booking status to CANCELLED (or room status if partial), records cancellation reference, releases allotment. Full cancellation vs. partial (one or more rooms).
- **Returns**: CancellationQuote (simulation) or Booking with status CANCELLED (actual)
- **Errors**: `BOOKING_NOT_FOUND`, `BOOKING_ALREADY_CANCELLED`, `CANCELLATION_NOT_ALLOWED`

### get_supplier_confirmation
- **Parameters**:
  - `booking_reference` (string, required)
- **Behavior**: Retrieves supplier/hotel confirmation codes for booked rooms. In real Hotelbeds API, these arrive asynchronously after booking. This tool checks whether supplier references have been populated yet (may still be pending).
- **Returns**: `{booking_reference, rooms: [{room_id, supplier_confirmation_code: string|null}]}`
- **Errors**: `BOOKING_NOT_FOUND`

---

## 7. Complexity Design

### Resource Lifecycles and State Machines

**Booking State Machine**:
```
[CREATED] → CONFIRMED → [modified, extended] → CANCELLED
                ↓
           [CANCELLED] → (allotment released, cancellation ref created)
```

**BookedRoom State Machine**:
```
CONFIRMED → CANCELLED (via partial cancellation)
```

**RateOffer Lifecycle**:
```
Created at search → expires after configurable TTL (default 30 min) → if expired, cannot be booked
Can be refreshed via check_rate → new offer_id
```

### Rules (condition → outcome policies)

**R1 — Length-of-Stay Pricing Rule**: When the stay is 7+ nights, a 10% discount is applied to the nightly rate. When the stay is 14+ nights, a 15% discount applies. This models real hotel LOS discounting practices. Discounts are reflected in the RateOffer total_gross and cannot be combined with promotional rates (rateClass PAQ).

**R2 — Weekend Minimum Stay Rule**: For any check-in falling on a Thursday, Friday, or Saturday at hotels with category 4EST+ (4 stars and above), a minimum stay of 2 nights is enforced. For peak season dates (defined in a seasonal calendar), a 3-night minimum stay is enforced regardless of day of week.

**R3 — Non-Refundable Rate Enforcement**: If a booking was made on a RatePlan with rateClass "NRF", cancellation results in 100% penalty — no refund is issued even if the cancellation simulation shows a more lenient policy. NRF rates also do not permit any modifications (change of dates, board, or rooms). The `modification_policies.cancellation` and `modification_policies.modification` are both false for NRF bookings.

**R4 — Advance Purchase Deadline**: If a RatePlan has `advance_purchase_min_days > 0`, a booking can only be created when the number of days between "today" and check_in is >= that value. Attempting to book within the restriction window raises `ADVANCE_PURCHASE_VIOLATION`.

**R5 — Stop-Sale Override**: If a RatePlan's `stop_sale` flag is true, no search results or rate offers are generated for that plan regardless of allotment. This simulates hotels temporarily closing certain rate categories (e.g., during renovations or overbooking).

**R6 — Recheck Price Fluctuation**: For rate_type "RECHECK" rate plans, the price is guaranteed to fluctuate (±8% with 25% probability) between the search_hotels and check_rate steps. This models the real RECHECK behavior where suppliers provide tentative pricing that must be confirmed. If the user books without calling check_rate on a RECHECK rate, the booking fails with `RECHECK_REQUIRED`.

**R7 — Booking Tolerance Rejection**: When creating a booking, if the price since the last offer snapshot or check_rate has increased by more than `tolerance` percent (default 2.0%), the booking fails with PRICE_CHANGED. This mirrors the real Hotelbeds tolerance mechanism and forces the user to re-check the rate.

**R8 — Supplier Confirmation Delay**: After a booking is created, supplier_confirmation_code on BookedRoom is initially null. It becomes populated asynchronously after a simulated delay of 1-60 seconds. This models the real-world asynchronous reconfirmation process where hotels provide their internal confirmation numbers.

**R9 — Max Occupancy Enforcement**: A RoomType cannot accept more guests than `max_total_occupancy`. Children of age 0-2 are counted at 0.5 occupancy for capacity calculations (they can share a bed). Children aged 3+ count as full occupancy. This models real hotel occupancy rules.

**R10 — Same-Day Cancellation Rule**: Cancellations made on the check-in date or after (penalty tier `from_days_before_checkin = 0`) always incur the maximum penalty tier (100% for non-refundable rates; the highest penalty percent defined for refundable rates), regardless of the policy schedule. This models the industry practice of same-day/no-show full charge.

### Dependencies (cross-entity checks an operation must pass before it succeeds)

**D1 — Booking → RateOffer → RatePlan → Hotel validity chain**: create_booking validates that the offer's rate_plan_id belongs to an active hotel, active room type, active board type. If any parent entity is deactivated after the offer was created, booking fails with `PRODUCT_UNAVAILABLE`.

**D2 — Booking → Allotment consumption**: Each confirmed booking decrements the RatePlan's allotment by the number of rooms booked. If allotment reaches zero, subsequent search results for that plan show allotment_available = 0 and are filtered out. When a booking is cancelled, allotment is restored. This models real inventory management.

**D3 — Guest age → Rate validity**: If a booking includes children with ages, the system checks that the children's ages are compatible with the rate plan. Some rate plans may only accept children in specific age ranges. If ages are outside the allowed range for that plan, the booking fails with `CHILD_AGE_MISMATCH`.

**D4 — Modification → Rate Plan availability**: When modifying a booking to change dates (check_in/check_out) or board_code, the system must verify that the same rate plan is available for the new dates/board. If not, the modification fails. This simulates real-world rate plan availability per date range.

**D5 — Partial Cancellation → Remaining occupancy validity**: When removing a room from a multi-room booking, the remaining rooms must still meet any per-room minimum occupancy rules. If removing a room leaves other rooms over capacity, the cancellation is rejected.

**D6 — Multi-room booking → Same-rate-key validation**: When booking multiple rooms of the same type in a single booking, they must all share the same rate key. Rooms of different types require separate rate keys. This mirrors the Hotelbeds API constraint where a single rateKey can represent N rooms of the same type, but different types need separate rateKeys.

### Constraints (field-level or structural limits tighter than the real API)

**C1 — Search destination limit**: max 50 hotels returned per search, even if more match. Pagination is not supported for search.

**C2 — Occupancy limits**: max 4 rooms per occupancy group, max 4 adults per room, max 3 children per room, max 6 total persons per room.

**C3 — Stay duration**: check_out must be at most 30 days after check_in. This aligns with typical consumer booking horizons.

**C4 — Client reference length**: `client_reference` max 20 characters, alphanumeric only. Matches Hotelbeds API constraint.

**C5 — Booking remark length**: max 2000 characters. Matches Hotelbeds API.

**C6 — Offer TTL**: RateOffer expires 30 minutes after creation by search_hotels. After check_rate, a fresh offer expires in 15 minutes. This simulates real price volatility.

**C7 — Booking modification window**: A booking can only be modified if the modification is attempted at least 24 hours before check_in. Same-day modifications are not permitted. After check_in, no modifications or cancellations are possible (the stay has started).

**C8 — Search date horizon**: check_in must be within 365 days of "today". Dates beyond that return INVALID_DATES.

**C9 — Tolerance range**: The `tolerance` parameter in create_booking must be between 0.0 and 10.0 (percent). Values outside this range are clamped.

**C10 — Min children age**: Children must be ages 0-17 inclusive. A Guest with type "CH" and age ≥ 18 is rejected with INVALID_GUEST_AGE.

---

## 8. Reference Data

### Destinations (10 entries)
| Code | Name | Country |
|------|------|---------|
| PMI | Majorca | ES |
| LON | London | GB |
| NYC | New York City | US |
| PAR | Paris | FR |
| ROM | Rome | IT |
| BCN | Barcelona | ES |
| DXB | Dubai | AE |
| HKG | Hong Kong | HK |
| SYD | Sydney | AU |
| TOK | Tokyo | JP |

### Hotels (12 entries)
| Code | Name | Dest | Category | Zone | Lat | Lng |
|------|------|------|----------|------|-----|-----|
| 297 | Occidental Playa de Palma | PMI | 4EST | Playa de Palma | 39.516336 | 2.749349 |
| 265 | HM Jaime III | PMI | 4EST | Palma | 39.57301 | 2.642626 |
| 264 | Hesperia Mallorca Villamil | PMI | 5EST | Peguera | 39.537535 | 2.453104 |
| 77 | Barcelo Illetas Albatros | PMI | 4EST | Illetes | 39.542286 | 2.595543 |
| 101 | The Grand Hotel | LON | 5EST | Westminster | 51.5074 | -0.1278 |
| 102 | Budget Stay London | LON | 3EST | Kensington | 51.5014 | -0.1904 |
| 201 | Hotel du Centre | PAR | 4EST | Le Marais | 48.8566 | 2.3522 |
| 202 | Parisian Boutique | PAR | 4EST | Montmartre | 48.8867 | 2.3431 |
| 301 | Colosseum View | ROM | 4EST | Centro Storico | 41.8902 | 12.4922 |
| 302 | Trastevere Inn | ROM | 3EST | Trastevere | 41.8851 | 12.4696 |
| 401 | Barcelona Beach | BCN | 4EST | Barceloneta | 41.3874 | 2.1686 |
| 402 | Gothic Quarter Hostel | BCN | 2EST | Gothic Quarter | 41.3833 | 2.1765 |

### Room Types (10 codes)
| Code | Name | MaxAdults | MaxChildren | MaxTotal |
|------|------|-----------|-------------|----------|
| DBT.ST | Double or Twin STANDARD | 2 | 1 | 3 |
| DBT.SU | Double or Twin SUPERIOR | 2 | 2 | 3 |
| DBT.SU-VM | Double or Twin SUPERIOR FRONT SEA VIEW | 2 | 1 | 3 |
| DBT.SS | Double or Twin SIDE SEA VIEW | 2 | 1 | 3 |
| JSU.C2 | JUNIOR SUITE CAPACITY 2 | 2 | 1 | 3 |
| JSU.WV | JUNIOR SUITE WITH VIEWS | 2 | 2 | 4 |
| SUI.WV | SUITE WITH VIEWS | 2 | 2 | 4 |
| DBL.SU | DOUBLE SUPERIOR | 2 | 1 | 3 |
| DBL.PI-1 | DOUBLE PREMIUM WITH VIEW | 2 | 2 | 4 |
| APT.C2 | APARTMENT CAPACITY 2 | 2 | 2 | 4 |

### Board Types (6 entries)
| Code | Name | Description |
|------|------|-------------|
| RO | Room Only | No meals included |
| BB | Bed & Breakfast | Breakfast included daily |
| HB | Half Board | Breakfast and dinner included |
| FB | Full Board | Breakfast, lunch, and dinner included |
| AI | All Inclusive | All meals and selected drinks included |
| SC | Self Catering | No meals, kitchenette in room |

### Rate Plans (15 entries, sample)
| Hotel | Room | Board | Class | BasePrice | Allotment | MinStay | PaymentType |
|-------|------|-------|-------|-----------|-----------|---------|-------------|
| 297 | DBT.ST | HB | NRF | 137.62 | 96 | 1 | AT_WEB |
| 297 | DBT.ST | BB | NOR | 146.19 | 96 | 1 | AT_WEB |
| 297 | DBT.ST | HB | NOR | 152.91 | 96 | 1 | AT_WEB |
| 297 | DBT.ST | AI | NRF | 184.50 | 96 | 2 | AT_WEB |
| 297 | DBT.ST | AI | NOR | 205.00 | 96 | 2 | AT_WEB |
| 297 | DBT.SU | HB | NRF | 155.76 | 20 | 2 | AT_WEB |
| 297 | DBT.SU | BB | NOR | 166.35 | 20 | 1 | AT_WEB |
| 297 | JSU.C2 | HB | NRF | 166.35 | 20 | 2 | AT_WEB |
| 297 | JSU.C2 | BB | NOR | 178.12 | 20 | 1 | AT_WEB |
| 297 | APT.C2 | HB | NRF | 155.76 | 28 | 3 | AT_WEB |
| 265 | DBT.ST | BB | NOR | 165.82 | 27 | 1 | AT_WEB |
| 264 | DBL.SU | BB | NOR | 200.03 | 34 | 1 | AT_WEB |
| 264 | DBL.SU | HB | NOR | 263.19 | 35 | 1 | AT_WEB |
| 77 | DBT.SU | BB | NOR | 176.43 | 59 | 1 | AT_WEB |
| 77 | DBT.SU | HB | NOR | 212.56 | 59 | 1 | AT_WEB |

### Cancellation Policy Tiers (sample)
| RatePlan (Hotel-Room-Board) | FromDaysBefore | Penalty% |
|------------------------------|----------------|----------|
| 297-DBT.ST-HB (NRF) | 14 | 50 |
| 297-DBT.ST-HB (NRF) | 0 | 100 |
| 297-DBT.ST-BB (NOR) | 7 | 50 |
| 297-DBT.ST-BB (NOR) | 1 | 100 |
| 297-DBT.ST-HB (NOR) | 14 | 50 |
| 297-DBT.ST-HB (NOR) | 1 | 100 |
| 77-DBT.SU-BB (NOR) | 1 | 100 |
| 265-DBT.ST-BB (NOR) | 2 | 50 |

### Seasonal Calendar (peak periods with min-stay enforcement)
| Period Start | Period End | MinStay | Description |
|-------------|-----------|---------|-------------|
| 2025-06-01 | 2025-08-31 | 3 | Summer Peak |
| 2025-12-20 | 2026-01-05 | 3 | Christmas/New Year |
| 2025-03-28 | 2025-04-06 | 2 | Easter |
| 2025-10-31 | 2025-11-02 | 2 | Halloween weekend |
| 2026-02-13 | 2026-02-16 | 2 | Valentine's/Presidents' weekend |

---

## 9. Sources

| URL | Contribution |
|-----|-------------|
| https://developer.hotelbeds.com/documentation/hotels/booking-api/ | Core API structure: three main methods (Availability, CheckRate, Booking), two-step confirmation workflow, booking lifecycle |
| https://developer.hotelbeds.com/documentation/hotels/knowledge-base/glossary-terms/ | Definitions of Rate, RateKey, Offer, Supplement, Promotion, NRF, Liberate, Cancellation Policies, SellingRate, Opaque/Packaging |
| https://raw.githubusercontent.com/APItudeProduct/openapi/master/OpenAPI-Hotel-BookingAPI-3.0.yaml | Full OpenAPI spec: all schemas (ApiHotel, ApiRate, ApiRoom, ApiBooking, ApiCancellationPolicy), request/response examples, error codes (PRODUCT_ERROR, SYSTEM_ERROR, CONFIGURATION_ERROR), validation rules, tolerance mechanism |
| https://developers.booking.com/connectivity/docs/csv-los_pricing | Length-of-Stay pricing model (LOS) — specific pricing per length of stay and occupancy level |
| https://docs.oracle.com/en/industries/hospitality/opera-cloud/26.2/ocsuh/c_availability_restrictions.htm | Minimum stay restrictions (2-night min weekends, 3-night min holidays), arrival/departure controls, stop-sell mechanisms |
| https://travelfineprint.com/hotel-cancellation-policies-explained/ | Real-world cancellation policy tiers: free cancellation before cutoff, partial refund, non-refundable, deposit structures |
| https://www.prostay.com/blog/hotel-cancellation-policy/ | Industry benchmarks for cancellation policies, deposit structures, and typical penalty percentages |
| https://support.travelport.com/webhelp/GWS/Content/Overview/travel_processes/hotel_processes/transaction_flows/sample_hotel_transaction_flows.htm | GDS hotel transaction flow: index search → availability → booking → post-booking management |
| https://developer.hotelbeds.com/documentation/hotels/cache-api/file-specification/ | Contract structure (CCON, CNHA, CNPR, CNHF), rate codes, board codes, market restrictions |
| https://roompricegenie.com/length-of-stay-pricing-boosts-revenue/ | LOS pricing strategies, minimum stay dynamics, seasonal rate adjustments, real revenue management practices |