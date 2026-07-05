# HotelBooking — Research Report

## 1. Existing-Environment Analysis

**Current coverage:** The only existing environment is **FlightHub** (travel domain), a flight booking platform inspired by the Amadeus GDS APIs. It covers flight search, pricing, ancillaries, booking creation with traveler/payment details, order retrieval, cancellation (with penalty tiers), and ticketing.

**Gaps identified:**

| Gap Type | Description |
|---|---|
| **Counterparts** | FlightHub books flights but provides no accommodation. The natural travel companion is hotel booking — travelers nearly always need both. |
| **Adjacent systems** | FlightHub's cancellations, price changes, document checks, and payment processing all have hotel equivalents with different rules — creating complementary complexity. |
| **Complexity gap** | Hotel booking has richer per-reservation complexity: multiple rooms per booking, meal plans (board types), rate class hierarchy (non-refundable vs refundable), cancellation policy structures with tiered windows and non-refundable date ranges, and occupancy-driven pricing. |
| **Domain coverage** | The only domain covered is travel. A hotel system still sits in travel but fills a major missing piece. |

## 2. Proposed Research Directions

### Direction A: HotelBooking (Travel — Accommodation)
A hotel booking platform inspired by the Hotelbeds (HBX Group) APItude and Expedia Rapid APIs. Users search hotels by destination/dates, browse room types with board options and rate plans, re-check rates when required, book with guest details and payment, and manage reservations (retrieve, cancel/modify, voucher generation). Real-world constraints include rate expiry, RECHECK vs BOOKABLE rate types, tiered cancellation policies with non-refundable date ranges, occupancy limits per room, children age rules, multi-room bookings, opaque rates, and source-market-based pricing.

### Direction B: CarRental (Travel — Ground Transportation)
A car rental booking platform. Users search vehicles by location/dates, select from vehicle categories with insurance options, provide driver license details, and manage bookings. Real complexity exists in insurance tiers, mileage policies, fuel policies, additional drivers, young-driver surcharges, and cross-border restrictions.

### Direction C: TravelInsurance (Travel — Protection)
A travel insurance policy management system. Users select coverage plans, add travelers, declare pre-existing conditions, purchase policies, and file claims. Complexity lies in coverage exclusions, policy tiers, age-based pricing, pre-existing condition rules, and claims adjustment workflows.

### Commitment: **HotelBooking**

**Why:** Hotel booking is the strongest choice because:

1. **Natural counterpart to FlightHub** — Together they form a complete travel booking ecosystem. The FlightHub user who finishes a flight search is the same user who needs a hotel.
2. **Richer and *different* complexity** — Hotel booking has complexity patterns distinct from flights: occupancy-driven pricing (price changes based on WHO stays, not just how many), meal plans (board types), rate class distinctions (BOOKABLE vs RECHECK), cancellation policies with both penalty windows AND non-refundable date ranges, multi-room bookings, and children age rules. This offers complementary challenge rather than just parallel challenge.
3. **Well-documented real APIs** — Hotelbeds (HBX Group) and Expedia Rapid both have public, thorough documentation with clear entity models, workflows, error codes, and business rules. The Hotelbeds certification process alone provides a rich set of real constraints.
4. **Supply-chain realism** — The three-step workflow (Availability → CheckRate [conditional] → Booking) with rate expiry, allotment tracking, and hotel-mandatory selling rates provides authentic operational complexity that a GDS-like flight system doesn't fully replicate.

## 3. Overview

HotelBooking is a hotel reservation platform inspired primarily by the **Hotelbeds (HBX Group) APItude Hotel Booking API** and secondarily by the **Expedia Group Rapid Lodging API**. It models the complete B2B hotel booking lifecycle:

1. **Search** — Post a request with destination, check-in/check-out dates, occupancy (rooms, adults, children with ages). Receive hotels with their room types and available rates (each identified by a `rateKey`).
2. **Re-check (conditional)** — Some rates have `rateType="RECHECK"`. These require a CheckRate call to refresh pricing and availability before booking. Rates with `rateType="BOOKABLE"` can proceed directly.
3. **Book** — Submit the rateKey(s) with guest details (holder + paxes per room), a client reference, and optional remarks. Receive a booking reference with CONFIRMED status.
4. **Manage** — Retrieve booking details, cancel (with penalty calculation), list bookings with filters, and generate vouchers.

**Core resources:**
- **Hotel** — A property with code, name, category (stars), location, and coordinates.
- **Room** — A room type within a hotel (e.g., Double Standard, Suite) with a room code.
- **Rate** — A specific rate for a room, identified by a `rateKey`. Has a price (net/selling), rate type (BOOKABLE/RECHECK), rate class (NOR/NRF), board type, cancellation policies, allotment, and payment type.
- **Booking** — A confirmed reservation with a unique reference, status, holder, room assignments with paxes, and payment info.
- **CancellationPolicy** — A penalty tier with amount and effective-from timestamp.

## 4. Research Findings

### 4.1 Workflow (from Hotelbeds)

The Hotelbeds booking process follows a strict three-step workflow:
1. **Availability** (`POST /hotels`): Request with stay dates, occupancies (rooms + adults + children + pax ages), hotel codes or geolocation. Response contains hotels with rooms and their rates.
2. **CheckRate** (`POST /checkrates`): Optional — required ONLY when `rateType="RECHECK"`. Returns updated pricing and rate comments. Up to 10 rateKeys per call.
3. **Booking** (`POST /bookings`): Confirms the reservation. Must include holder (name/surname), rooms with rateKeys and paxes, clientReference, optional remark, and tolerance (acceptable price variation). Response returns booking reference and status.

**Key constraints from certification:**
- Never repeat Availability after CheckRate or Booking (the workflow is linear, not circular)
- Up to 2,000 hotels per Availability call
- Up to 10 rateKeys per CheckRate call
- Booking confirmation timeout must be ≥60 seconds
- Never modify or parse the rateKey — it's an opaque string

### 4.2 Rate Types (Hotelbeds)

| Rate Type | Meaning | Action Required |
|---|---|---|
| `BOOKABLE` | Price is current; can book directly | Proceed to booking |
| `RECHECK` | Price may have changed; must call CheckRate first | Call CheckRate before booking |

### 4.3 Rate Classes (Hotelbeds)

| Rate Class | Meaning |
|---|---|
| `NOR` | Normal rate — standard cancellation rules |
| `NRF` | Non-refundable — full penalty on cancellation |
| `PROMO` | Promotional rate — special conditions |
| `PUB` | Public rate — publicly available pricing |
| `NEG` | Negotiated rate — specially agreed pricing |

### 4.4 Board Types (Meal Plans)

| Code | Name | Description |
|---|---|---|
| `RO` | Room Only | No meals included |
| `BB` | Bed & Breakfast | Breakfast included |
| `HB` | Half Board | Breakfast + Dinner |
| `FB` | Full Board | Breakfast + Lunch + Dinner |
| `AI` | All Inclusive | All meals + drinks + snacks |
| `SC` | Self Catering | No meals (kitchen available) |
| `UU` | Unknown/Unspecified | Board basis not specified |

### 4.5 Payment Types (Hotelbeds)

| Code | Meaning |
|---|---|
| `AT_WEB` | Pay at web — prepaid through the booking platform |
| `AT_HOTEL` | Pay at hotel — payment collected by the property |
| `DIRECT` | Direct payment to supplier |

### 4.6 Cancellation Policy Structure (from Expedia Rapid)

Cancellation policies combine:
- **`cancel_penalties`**: Array of penalty windows, each with a `start`/`end` date-time, and a penalty type (`amount`, `nights`, or `percent`) with value and currency.
- **`nonrefundable_date_ranges`**: Specific stay dates that are non-refundable from time of booking (takes precedence over `cancel_penalties`).

Penalty types:
- **Amount**: Fixed fee (e.g., 200 USD)
- **Nights**: Number of nights charged (e.g., 1 night)
- **Percent**: Percentage of total (e.g., 90%)

Tiered policies are supported — multiple penalty windows with increasing severity.

### 4.7 Pricing Models (Hotelbeds)

- **Net model**: Prices are net (wholesale). If `hotelMandatory=true`, the `sellingRate` must be respected; otherwise a markup can be added.
- **Commissionable model**: Commission is included in `sellingRate`. Prices are final.

### 4.8 Booking Statuses

From Hotelbeds API:
- `CONFIRMED` — Booking is confirmed
- `CANCELLED` — Booking has been cancelled

Additional statuses for the environment (extrapolated from real-world hotel systems):
- `PENDING` — Booking created but awaiting confirmation
- `CONFIRMED` — Successfully booked
- `AMENDED` — Booking has been modified after confirmation
- `CANCELLED` — Booking cancelled
- `NO_SHOW` — Guest did not arrive

### 4.9 Multi-Room Bookings (Hotelbeds)

Multiple rooms of the same type can be requested via `occupancy/@rooms`. Different room types or same type with different child ages require separate occupancy nodes. Each room must have at least one pax; the holder must be the lead passenger in the first room.

### 4.10 Children Rules (Hotelbeds)

Children must have their age specified. The availability response includes children ages for per-person pricing. Infants (under 2) may have different rules than children (2-12) or adults (12+).

### 4.11 Source Market (Hotelbeds)

The `sourceMarket` parameter in Availability requests allows market-specific pricing. Once requested, those prices must only be displayed to customers from that market.

### 4.12 Expedia Rapid Shopping/Price Check/Booking Flow

The Expedia flow mirrors Hotelbeds with some differences:
- Shopping returns availability with rates including `cancel_penalties` and `nonrefundable_date_ranges`
- Price Check confirms the rate is still valid before booking
- Booking creates an itinerary with guest information and payment
- Booking links expire after a short period
- Supports hold-and-resume for short-term inventory locks
- Supports multi-room bookings (max 8 rooms)

## 5. Entities

### Hotel
**Purpose:** Represents a property available for booking.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `code` | string | Required, unique, 1-5 digits | — | Hotelbeds hotel code (e.g., `297`) |
| `name` | string | Required, max 100 chars | — | Full hotel name |
| `category_code` | string | Required, pattern: `\d{1}[A-Z]{3}` | — | Category code (e.g., `4EST` = 4 Stars) |
| `category_name` | string | Required | — | Human-readable category (e.g., `4 STARS`) |
| `destination_code` | string | Required, 3-4 uppercase | — | Destination code (e.g., `PMI` for Majorca) |
| `destination_name` | string | Required | — | Destination name |
| `zone_code` | string | Optional | — | Zone code within destination |
| `zone_name` | string | Optional | — | Zone name |
| `latitude` | string | Optional, decimal | — | Latitude coordinate |
| `longitude` | string | Optional, decimal | — | Longitude coordinate |
| `currency` | string | Required, ISO 4217 | `EUR` | Default currency for pricing |
| `min_rate` | string | Optional, decimal | — | Minimum rate available |
| `max_rate` | string | Optional, decimal | — | Maximum rate available |

### Room
**Purpose:** A room type category within a hotel.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `code` | string | Required, pattern: `[A-Z0-9.]{3,10}` | — | Room code (e.g., `DBT.ST` = Double/Twin Standard) |
| `name` | string | Required, max 100 chars | — | Human-readable room name (e.g., `Double or Twin STANDARD`) |
| `hotel_code` | string | Required, FK to Hotel.code | — | The hotel this room belongs to |
| `characteristic_codes` | list[string] | Optional | — | Room characteristics (e.g., `236` = Air conditioning) |

### Rate
**Purpose:** A bookable rate for a specific room on specific dates. This is the core pricing entity.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `rate_key` | string | Required, unique, opaque | — | The rate key identifier — must NOT be parsed or modified |
| `hotel_code` | string | Required, FK to Hotel.code | — | Hotel code embedded in rate key |
| `room_code` | string | Required, FK to Room.code | — | Room type code embedded in rate key |
| `rate_class` | string | Required, enum: `NOR`, `NRF`, `PROMO`, `PUB`, `NEG` | `NOR` | Rate classification |
| `rate_type` | string | Required, enum: `BOOKABLE`, `RECHECK` | — | Whether rate needs re-check before booking |
| `net` | decimal | Required, >= 0 | — | Net price (wholesale) |
| `selling_rate` | decimal | Optional, >= 0 | — | Recommended selling price |
| `hotel_mandatory` | boolean | Optional | `false` | Whether selling_rate must be used |
| `allotment` | integer | Required, >= 0 | — | Available inventory count |
| `payment_type` | string | Required, enum: `AT_WEB`, `AT_HOTEL`, `DIRECT` | `AT_WEB` | Where/how payment is collected |
| `packaging` | boolean | Required | `false` | Whether this is an opaque rate (bundled with other products) |
| `board_code` | string | Required, enum: `RO`, `BB`, `HB`, `FB`, `AI`, `SC`, `UU` | — | Board/meal plan code |
| `board_name` | string | Required | — | Board plan name |
| `cancellation_policies` | list[CancellationPolicy] | Optional | — | Penalty tiers |
| `taxes` | list[TaxInfo] | Optional | — | Tax breakdown |
| `rooms` | integer | Required, >= 1 | 1 | Number of rooms this rate applies to |
| `adults` | integer | Required, >= 1 | — | Adult count this rate is for |
| `children` | integer | Required, >= 0 | 0 | Child count this rate is for |
| `children_ages` | list[integer] | Optional | — | Ages of children (0-17) |
| `promotions` | list[Promotion] | Optional | — | Promotional tags on the rate |
| `rate_comments_id` | string | Optional | — | ID for looking up rate comments in Content API |
| `rate_comments` | string | Optional | — | Rate comments (available in CheckRate response) |
| `checkin_date` | string | Required, ISO 8601 date | — | Check-in date |
| `checkout_date` | string | Required, ISO 8601 date | — | Check-out date |

### CancellationPolicy
**Purpose:** A single penalty tier within a rate's cancellation policy.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `amount` | decimal | Required, >= 0 | — | Penalty amount |
| `from` | string | Required, ISO 8601 timestamp | — | From when this penalty applies (local property time) |
| `hotel_amount` | decimal | Optional | — | Amount in hotel's local currency |
| `hotel_currency` | string | Optional, ISO 4217 | — | Hotel's local currency |

### TaxInfo
**Purpose:** Tax details for a rate.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `included` | boolean | Required | — | Whether tax is included in the net price |
| `amount` | decimal | Required, >= 0 | — | Tax amount |
| `currency` | string | Required, ISO 4217 | — | Currency |
| `type` | string | Required, enum: `TAX`, `TAXESANDFEES` | — | Tax type |
| `percent` | decimal | Optional | — | Tax percentage (if applicable) |
| `client_amount` | decimal | Optional | — | Amount in client's currency |
| `client_currency` | string | Optional, ISO 4217 | — | Client currency |

### Promotion
**Purpose:** A promotional tag or offer on a rate.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `code` | string | Required | — | Promotion code (e.g., `073`) |
| `name` | string | Required | — | Promotion name (e.g., `Non-refundable rate. No amendments permitted`) |
| `remark` | string | Optional | — | Additional remark |

### Booking
**Purpose:** A confirmed hotel reservation.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `reference` | string | Required, unique, auto-generated | — | Booking reference number |
| `status` | string | Required, enum: `PENDING`, `CONFIRMED`, `AMENDED`, `CANCELLED`, `NO_SHOW` | `PENDING` | Current booking status |
| `creation_date` | string | Required, ISO 8601 timestamp | — | When the booking was created |
| `holder` | dict | Required | — | Holder object with `name`, `surname` |
| `client_reference` | string | Required | — | Agency/client reference for the booking |
| `rooms` | list[BookedRoom] | Required, min 1 | — | The rooms booked |
| `total_net` | decimal | Required | — | Total net price |
| `total_selling_rate` | decimal | Optional | — | Total selling rate (commissionable model) |
| `pending_amount` | decimal | Optional | — | Amount still to be paid |
| `currency` | string | Required, ISO 4217 | — | Booking currency |
| `remark` | string | Optional, max 2000 chars | — | Booking remarks |
| `tolerance` | decimal | Optional | `0.00` | Acceptable price variation before rejection |
| `voucher` | dict | Optional | — | Generated voucher details |
| `cancellation_info` | dict | Optional | — | Cancellation details if cancelled |
| `modification_history` | list[ModificationEntry] | Optional | — | History of changes |

### BookedRoom
**Purpose:** A room assignment within a booking.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `rate_key` | string | Required | — | The rate key that was booked |
| `room_code` | string | Required | — | Room type code |
| `room_name` | string | Optional | — | Room type name |
| `board_code` | string | Required | — | Board type code |
| `board_name` | string | Optional | — | Board type name |
| `paxes` | list[Pax] | Required, min 1 per room | — | Guests assigned to this room |
| `hotel_code` | string | Required | — | Hotel code |

### Pax
**Purpose:** A guest/passenger in a booked room.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `room_id` | integer | Required | — | Room number within booking (1-based) |
| `type` | string | Required, enum: `AD`, `CH`, `IN` | `AD` | Passenger type (Adult, Child, Infant) |
| `name` | string | Required, max 50 chars | — | Given name |
| `surname` | string | Required, max 50 chars | — | Family name |
| `age` | integer | Required if type=CH or IN, 0-17 | — | Age of child/infant |

### Destination
**Purpose:** Reference data for geographic destinations.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `code` | string | Required, unique, 3-4 uppercase | — | Destination code (e.g., `PMI`) |
| `name` | string | Required | — | Destination name |
| `country_code` | string | Required, ISO 3166-1 alpha-2 | — | Country code |
| `timezone` | string | Required, IANA timezone | — | Timezone |

## 6. Tools

### 6.1 `search_hotels`
**Purpose:** Search for hotels and available rates by destination, dates, and occupancy.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `destination_code` | string | Yes* | — | Destination code (e.g., `PMI`). Mutually exclusive with `hotel_codes`. |
| `hotel_codes` | list[string] | Yes* | — | Specific hotel codes to search (max 2000). Mutually exclusive with `destination_code`. |
| `check_in` | string | Yes | — | Check-in date in YYYY-MM-DD |
| `check_out` | string | Yes | — | Check-out date in YYYY-MM-DD |
| `rooms` | integer | No | 1 | Number of rooms needed |
| `adults` | integer | No | 2 | Number of adults per room |
| `children` | integer | No | 0 | Number of children |
| `children_ages` | list[integer] | No | [] | Ages of each child (required if children > 0) |
| `source_market` | string | No | — | ISO 3166-1 alpha-2 country code for market-specific pricing |
| `currency` | string | No | `EUR` | ISO 4217 currency code |
| `nationality` | string | No | — | Guest nationality (ISO code) |
| `max_hotels` | integer | No | 2000 | Maximum hotels in response |
| `max_rates_per_room` | integer | No | 20 | Maximum rates per room returned |
| `min_category` | integer | No | — | Minimum hotel star rating (1-5) |
| `max_category` | integer | No | — | Maximum hotel star rating (1-5) |
| `min_rate` | decimal | No | — | Minimum rate filter |
| `max_rate` | decimal | No | — | Maximum rate filter |
| `board_codes` | list[string] | No | — | Filter by board types (e.g., `["BB", "HB"]`) |
| `room_codes` | list[string] | No | — | Filter by room codes (e.g., `["DBT.ST"]`) |
| `payment_type` | string | No | — | Filter by payment type: `AT_WEB`, `AT_HOTEL` |

**Behavior:** Posts an availability request. Returns hotels matching the criteria with their rooms and rates. Each rate includes a rate_key, pricing, cancellation policies, taxes, board info, and allotment. Rates may be `BOOKABLE` or `RECHECK` type.

**Return Value:** `SearchHotelsResult` — a list of hotels, each containing rooms with their rates, plus audit metadata (process time, server ID, token).

**Errors:**
- `DESTINATION_NOT_FOUND` — Destination code not recognized
- `HOTEL_NOT_FOUND` — Hotel code(s) not found
- `INVALID_OCCUPANCY` — Occupancy exceeds max (e.g., >8 rooms, >9 adults per room, children exceed adults)
- `INVALID_DATES` — Check-out is before or same as check-in, or dates in the past
- `MAX_HOTELS_EXCEEDED` — More than 2000 hotel codes provided
- `CHILDREN_AGES_REQUIRED` — Children specified but ages not provided
- `DATE_TOO_FAR` — Check-in more than 365 days in the future
- `MAX_STAY_EXCEEDED` — Stay longer than 30 nights

### 6.2 `check_rate`
**Purpose:** Re-evaluate pricing and availability for rates marked as `RECHECK`.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `rate_keys` | list[string] | Yes | — | Rate keys to check (max 10). Only for rates with `rateType=RECHECK` |
| `language` | string | No | `ENG` | Language for rate comments |

**Behavior:** Posts a checkrate request for the specified rate keys. Returns updated pricing, allotment, and detailed rate comments (including issues, facilities, etc.). After a successful check, the rate becomes effectively `BOOKABLE`.

**Return Value:** `CheckRateResult` — list of rates with updated pricing, cancellation policies, taxes, rate comments, and flag indicating whether each rate is still bookable.

**Errors:**
- `RATE_NOT_FOUND` — One or more rate keys not recognized
- `RATE_KEY_EXPIRED` — Rate key has expired (no longer bookable)
- `INVENTORY_LOST` — No allotment remaining for one or more rates
- `PRICE_CHANGED` — Price has changed (new pricing returned)
- `MAX_RATES_EXCEEDED` — More than 10 rate keys provided
- `RATE_TYPE_BOOKABLE` — Rate key is already BOOKABLE; no check needed

### 6.3 `create_booking`
**Purpose:** Confirm a hotel reservation.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `rate_keys` | list[dict] | Yes | — | List of rate key objects: `[{rate_key: string, rooms: integer, paxes: [...]}]` |
| `holder_name` | string | Yes | — | Holder given name (must match lead pax in first room) |
| `holder_surname` | string | Yes | — | Holder family name |
| `client_reference` | string | Yes | — | Unique agency reference (idempotency key) |
| `remark` | string | No | — | Booking remarks (max 2000 chars) |
| `tolerance` | decimal | No | `0.00` | Acceptable price increase (e.g., `2.00` = accept up to 2% or 2 currency unit increase) |

**Behavior:** Posts a booking confirmation request. Validates that rate keys are still valid (not expired, sufficient allotment). Checks that the holder matches the lead pax. Creates the booking with CONFIRMED status and returns the booking reference.

**Return Value:** `BookingConfirmation` — reference, status (`CONFIRMED`), holder, rooms with paxes, total net, total selling rate (if applicable), currency, creation date, cancellation policies applicable to this booking.

**Errors:**
- `RATE_KEY_EXPIRED` — Rate key no longer valid
- `INVENTORY_LOST` — No rooms available at this rate
- `PRICE_CHANGED` — Price has changed beyond tolerance
- `HOLDER_MISMATCH` — Holder name/surname does not match lead pax
- `MISSING_PAX` — A room has no paxes assigned
- `INVALID_PAX_TYPE` — Invalid passenger type (must be AD, CH, or IN)
- `CHILD_AGE_MISMATCH` — Child age doesn't match occupancy requested
- `DUPLICATE_BOOKING` — Same client_reference already used for a confirmed booking
- `BOOKING_TIMEOUT` — Supplier took too long to respond (>60s)
- `RATE_TYPE_RECHECK` — One or more rate keys are still RECHECK; call check_rate first
- `ROOM_CAPACITY_EXCEEDED` — More paxes than room allows for a specific room type
- `SUPPLIER_ERROR` — Upstream supplier returned an error

### 6.4 `get_booking`
**Purpose:** Retrieve booking details by reference.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_reference` | string | Yes | — | The booking reference returned from create_booking |
| `language` | string | No | `ENG` | Language for content |

**Behavior:** Returns full booking details including status, holder, rooms with paxes, pricing, cancellation policies, and modification history.

**Return Value:** Full `Booking` object with all fields populated.

**Errors:**
- `BOOKING_NOT_FOUND` — Reference not found
- `BOOKING_ACCESS_DENIED` — Reference exists but not accessible to this client

### 6.5 `list_bookings`
**Purpose:** List bookings with optional filters.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `status` | string | No | — | Filter by status (`CONFIRMED`, `CANCELLED`, etc.) |
| `client_reference` | string | No | — | Filter by client reference |
| `hotel_code` | string | No | — | Filter by hotel |
| `date_from` | string | No | — | Creation date start (YYYY-MM-DD) |
| `date_to` | string | No | — | Creation date end (YYYY-MM-DD) |
| `page` | integer | No | 1 | Page number |
| `per_page` | integer | No | 20 | Results per page (max 100) |

**Behavior:** Returns a paginated list of bookings matching the filters.

**Return Value:** `BookingListResult` — list of booking summaries (reference, status, holder name, check-in/out, hotel name, total, creation date) plus pagination metadata.

**Errors:**
- `INVALID_DATE_RANGE` — date_from after date_to

### 6.6 `cancel_booking`
**Purpose:** Cancel a booking (or simulate cancellation to preview penalties).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_reference` | string | Yes | — | Booking to cancel |
| `simulate` | boolean | No | `false` | If true, returns cancellation conditions without actually cancelling |

**Behavior:** Cancels the booking (or simulates cancellation). Calculates penalties based on the cancellation policies that applied at booking time, the current date, and the booking's stay dates. For each cancellation policy tier, checks if the current time is past the `from` timestamp (in the hotel's local timezone). The highest applicable penalty is charged.

**Return Value:** `CancellationResult` — cancellation status, refund amount, penalty amount, currency, and cancellation reference. In simulation mode, same data but booking remains CONFIRMED.

**Errors:**
- `BOOKING_NOT_FOUND` — Reference not found
- `BOOKING_ALREADY_CANCELLED` — Booking is already cancelled
- `BOOKING_IN_PAST` — Check-out date has passed (cannot cancel, must be handled by hotel)
- `BOOKING_NO_SHOW` — Booking is marked as no-show
- `CANCELLATION_NOT_ALLOWED` — Non-cancellable rate (NRF class with no refund)

### 6.7 `modify_booking`
**Purpose:** Modify an existing booking (e.g., change room, dates, or paxes).

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_reference` | string | Yes | — | Booking to modify |
| `rooms` | list[dict] | No | — | New room assignments (same structure as create_booking) |
| `holder_name` | string | No | — | Updated holder name |
| `holder_surname` | string | No | — | Updated holder surname |
| `remark` | string | No | — | Updated remark |

**Behavior:** Modifies the booking. Depending on what changes, the system may need to cancel and rebook (hard change) or update in place (soft change). Returns updated booking details.

**Return Value:** Updated `Booking` object (status may change to `AMENDED`).

**Errors:**
- `BOOKING_NOT_FOUND` — Reference not found
- `BOOKING_ALREADY_CANCELLED` — Booking is cancelled
- `MODIFY_NOT_ALLOWED` — Rate class NRF does not allow modifications
- `PRICE_CHANGED` — New pricing differs from original

### 6.8 `generate_voucher`
**Purpose:** Generate a booking voucher/confirmation document.

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `booking_reference` | string | Yes | — | Booking to generate voucher for |
| `format` | string | No | `JSON` | Voucher format (JSON or PDF stub) |

**Behavior:** Generates a voucher containing hotel information (name, address, phone), passenger information (holder name, pax names per room, children ages), booking information (reference, check-in/out, room types, board types, rate comments), and payment information.

**Return Value:** `Voucher` object with all information sections.

**Errors:**
- `BOOKING_NOT_FOUND` — Reference not found
- `BOOKING_NOT_CONFIRMED` — Booking is not in CONFIRMED status

## 7. Complexity Design

### Resource Lifecycle and State Machine

```
                create_booking
PENDING ──────────────────────► CONFIRMED
                                  │
                    ┌─────────────┼─────────────┐
                    │             │             │
              modify_booking  cancel_booking  [check-in]
                    │             │             │
                    ▼             ▼             ▼
               AMENDED       CANCELLED       [auto after
                    │                         check-out date]
                    │                         passes without
                    └──── cancel_booking ──►  check-in]
                    │                         |
                    └────────────►            NO_SHOW
```

**State transitions:**
- `PENDING → CONFIRMED`: Booking successfully created
- `CONFIRMED → AMENDED`: Booking modified after confirmation (same day or future dates)
- `CONFIRMED → CANCELLED`: Booking cancelled before check-out
- `AMENDED → CANCELLED`: Modified booking cancelled
- `CONFIRMED → NO_SHOW`: Check-out date passed without check-in or cancellation
- `CANCELLED`: Terminal state (no further transitions)

### Rules

**R1 — Rate Key Expiry & Freshness Rule**
A rate key returned by `search_hotels` is valid only for booking within a limited window. If too much time passes, the rate key expires and the system returns `RATE_KEY_EXPIRED`. The user must call `search_hotels` again to get fresh rates. This models real GDS/wholesaler behaviour where prices shift in real time.

**R2 — RECHECK Gates Booking**
If a rate has `rateType=RECHECK`, calling `create_booking` directly with that rate key is blocked. The user MUST call `check_rate` first, and only the rate keys returned by that `check_rate` response (now effectively BOOKABLE) can be used for booking. This mirrors Hotelbeds' actual two-step (or three-step) workflow where some suppliers require a fresh valuation.

**R3 — Non-Refundable Rate Lock**
Rates with `rateClass=NRF` (Non-Refundable) have cancellation policies where the first penalty tier's `from` timestamp is before the booking creation time. This means ANY cancellation incurs a 100% penalty — no refund is possible. The system enforces this by computing penalties relative to the `from` timestamps (already in the past) and the full amount being due.

**R4 — Promotional Rate Restrictions**
Rates with promotions (e.g., code `073` = "Non-refundable rate. No amendments permitted") also enforce that `modify_booking` fails with `MODIFY_NOT_ALLOWED`. The promotion code is checked during modifications, not just during cancellation.

**R5 — Source Market Lock**
If a `source_market` was used during `search_hotels`, the returned prices are only valid for that market. A subsequent `create_booking` must include guest nationality information that matches the source market, or the booking is rejected. This models real contractual restrictions where wholesalers get market-specific net rates.

**R6 — Opaque Rate Bundling Rule**
Rates with `packaging=true` (opaque rates) cannot be booked standalone. They must be bundled with another product (e.g., a flight from FlightHub, a transfer, or a car rental). If `create_booking` is called with only opaque rates and no companion booking reference, it fails with `OPAQUE_RATE_NOT_ALLOWED`.

**R7 — Cancellation Timezone Rule**
Cancellation penalty tiers' `from` timestamps are in the hotel's local timezone, not the user's. The system must look up the hotel's timezone (from Destination) and compute penalties relative to that local time. This matters when a guest in New York tries to cancel a booking in Bali at 3 PM EST, which might already be past the penalty threshold in Bali's timezone.

**R8 — Multi-Room Consistency Rule**
When booking multiple rooms in a single `create_booking` call, all rooms must be for the same hotel and within the same stay dates. Cross-hotel or cross-date booking in a single call is rejected. Individual rooms must each be booked separately in those cases.

**R9 — Children Age Validation Rule**
When children are included in an occupancy, their ages must be specified and consistent with the children count. Child paxes with type `CH` must have age between 2 and 17 (inclusive); `IN` (infant) must be 0-1 (inclusive). If ages are outside these ranges, `create_booking` returns `INVALID_PAX_TYPE`. Additionally, the number of infants must not exceed the number of adults in the same room.

### Dependencies

**D1 — Booking depends on search**
A `create_booking` call must use a `rate_key` that was originally returned by a `search_hotels` call. There is no "direct book by room code" operation. The system validates that the rate key format is recognized (even though it's opaque, the system tracks valid rate keys internally).

**D2 — CheckRate depends on Availability**
The `check_rate` call can only be made for rate keys that were returned in the last `search_hotels` response. You cannot invent or reuse rate keys from a different session. Rate keys carry an internal session token/identifier.

**D3 — Rate key lifecycle dependency**
A rate key has three stages: `CREATED` (returned by search), `CHECKED` (passed through check_rate), `BOOKED` (used in booking) or `EXPIRED`. Once a rate key is used in a successful booking, it cannot be reused for another booking. Once expired (timeout), it cannot be checked or booked.

**D4 — Holder must be Lead Pax**
The `holder` specified in `create_booking` must match the name and surname of the first pax listed in the first room. This enforces the real Hotelbeds certification requirement that "the holder name has to be the lead passenger included in the booking request."

**D5 — Cancellation references the booking's cancellation policies**
The `cancel_booking` tool does not re-query the rate for fresh cancellation policies. It uses the cancellation policies that were stored on the booking at the time of confirmation. This means the cancellation terms are locked at booking time — the supplier cannot change them retroactively.

**D6 — Voucher requires CONFIRMED status**
`generate_voucher` only works on bookings with status `CONFIRMED` or `AMENDED`. PENDING, CANCELLED, and NO_SHOW bookings return `BOOKING_NOT_CONFIRMED`.

**D7 — No-show detection depends on date comparison**
A booking automatically transitions to `NO_SHOW` if its `checkout_date` has passed and the booking is still in `CONFIRMED` status. This is evaluated when `get_booking` or `list_bookings` is called (lazy evaluation, not a background job).

### Constraints

**C1 — Maximum 2,000 hotels per search call**
The `hotel_codes` parameter in `search_hotels` accepts a maximum of 2,000 codes. Exceeding this returns `MAX_HOTELS_EXCEEDED`. This matches Hotelbeds' actual API limit.

**C2 — Maximum 10 rate keys per check_rate call**
The `check_rate` tool accepts a maximum of 10 rate keys. Exceeding this returns `MAX_RATES_EXCEEDED`.

**C3 — Maximum occupancy: 8 rooms, 9 adults per room, children ≤ adults per room**
A single `search_hotels` or `create_booking` call supports at most 8 rooms. Each room supports at most 9 adults. The number of children must not exceed the number of adults in the same room (infants are a separate count). This matches Expedia Rapid's 8-room limit and general industry norms.

**C4 — Maximum stay length: 30 nights**
The gap between `check_in` and `check_out` cannot exceed 30 nights. This matches Hotelbeds' actual restriction.

**C5 — Maximum lookahead: 365 days**
`check_in` cannot be more than 365 days in the future from the current simulation date.

**C6 — Minimum check-in: today or later**
`check_in` cannot be in the past relative to the simulation date.

**C7 — Rate key opacity constraint**
The system never exposes the structure or meaning of a rate key to the user. It is a treated as an opaque string that the user must pass from tool to tool without inspection or modification. Any attempt to parse or construct a rate key by the agent is considered invalid.

**C8 — Tolerance soft constraint**
The `tolerance` parameter in `create_booking` allows the user to specify an acceptable price increase margin (in currency units or percent). If the price increases more than this tolerance between check_rate and booking, the booking is rejected with `PRICE_CHANGED`. A tolerance of `0.00` means no price increase is accepted. This models real B2B hotel booking where prices can shift slightly between valuation and confirmation.

## 8. Reference Data

### 8.1 Destinations (15 entries)

| Code | Name | Country | Timezone |
|---|---|---|---|
| PMI | Majorca | ES | Europe/Madrid |
| BCN | Barcelona | ES | Europe/Madrid |
| MAD | Madrid | ES | Europe/Madrid |
| LON | London | GB | Europe/London |
| PAR | Paris | FR | Europe/Paris |
| ROM | Rome | IT | Europe/Rome |
| NYC | New York | US | America/New_York |
| MIA | Miami | US | America/New_York |
| LAX | Los Angeles | US | America/Los_Angeles |
| TYO | Tokyo | JP | Asia/Tokyo |
| BKK | Bangkok | TH | Asia/Bangkok |
| DXB | Dubai | AE | Asia/Dubai |
| SYD | Sydney | AU | Australia/Sydney |
| CPT | Cape Town | ZA | Africa/Johannesburg |
| RIO | Rio de Janeiro | BR | America/Sao_Paulo |

### 8.2 Hotels (12 entries)

| Code | Name | Category | Destination | Lat | Lng | Currency |
|---|---|---|---|---|---|---|
| 297 | Occidental Playa de Palma | 4EST / 4 STARS | PMI | 39.516336 | 2.749349 | EUR |
| 168 | Hotel Bella Playa | 3EST / 3 STARS | PMI | 39.521000 | 2.750100 | EUR |
| 264 | Palma Bay Hotel | 4EST / 4 STARS | PMI | 39.511200 | 2.746800 | EUR |
| 265 | Gran Meliá Victoria | 5EST / 5 STARS | PMI | 39.524100 | 2.753200 | EUR |
| 311 | Hostal Margarita | 2EST / 2 STARS | PMI | 39.518900 | 2.747600 | EUR |
| 77 | Hotel Arts Barcelona | 5EST / 5 STARS | BCN | 41.387400 | 2.192000 | EUR |
| 1067 | NH Collection Barcelona | 4EST / 4 STARS | BCN | 41.391500 | 2.165200 | EUR |
| 1070 | Barcelo Sants | 4EST / 4 STARS | BCN | 41.378900 | 2.140200 | EUR |
| 19460 | Grand Luxor Hotel | 5EST / 5 STARS | NYC | 40.758000 | -73.985500 | USD |
| 3424 | Hotel As Americas | 4EST / 4 STARS | RIO | -22.912000 | -43.230000 | BRL |
| 217516 | The Peninsula Tokyo | 5EST / 5 STARS | TYO | 35.676200 | 139.764000 | JPY |
| 824739 | Marina Bay Resort | 4EST / 4 STARS | CPT | -33.908100 | 18.410200 | ZAR |

### 8.3 Room Types (10 entries)

| Code | Name | Max Adults | Max Children | Description |
|---|---|---|---|---|
| DBT.ST | Double or Twin STANDARD | 2 | 1 | Standard double/twin room |
| DBT.SU | Double or Twin SUPERIOR | 2 | 1 | Superior double/twin room |
| DBL.DX | DOUBLE DELUXE | 2 | 2 | Deluxe double room |
| SGL.ST | SINGLE STANDARD | 1 | 0 | Single standard room |
| APT.C2 | APARTMENT CAPACITY 2 | 2 | 1 | Apartment for two persons |
| APT.C4 | APARTMENT CAPACITY 4 | 4 | 2 | Apartment for four persons |
| STE.ST | SUITE STANDARD | 2 | 2 | Standard suite |
| STE.JU | SUITE JUNIOR | 2 | 1 | Junior suite |
| FAM.RO | FAMILY ROOM | 2 | 3 | Family room with extra beds |
| BUN.RO | BUNGALOW | 4 | 2 | Bungalow accommodation |

### 8.4 Board Types (7 entries)

| Code | Name |
|---|---|
| RO | Room Only |
| BB | Bed & Breakfast |
| HB | Half Board |
| FB | Full Board |
| AI | All Inclusive |
| SC | Self Catering |
| UU | Unspecified |

### 8.5 Promotion Codes (6 entries)

| Code | Name |
|---|---|
| 042 | Special Offer |
| 073 | Non-refundable rate. No amendments permitted |
| 089 | Early Booking Discount |
| 091 | Last Minute Deal |
| 102 | Member Exclusive Rate |
| 115 | Long Stay Discount |

### 8.6 Hotel Categories (6 entries)

| Code | Name |
|---|---|
| 1EST | 1 STAR |
| 2EST | 2 STARS |
| 3EST | 3 STARS |
| 4EST | 4 STARS |
| 5EST | 5 STARS |
| 5GL | 5 GL (Grand Luxury) |

### 8.7 Payment Types (3 entries)

| Code | Description |
|---|---|
| AT_WEB | Pay online at booking time |
| AT_HOTEL | Pay at the hotel upon arrival |
| DIRECT | Direct billing to the agency |

## 9. Sources

| URL | Contribution |
|---|---|
| https://developer.hotelbeds.com/documentation/hotels/booking-api/ | Core Booking API overview, three-method workflow, final pricing model |
| https://developer.hotelbeds.com/documentation/hotels/booking-api/workflow/ | Detailed step-by-step workflow with request/response examples for Availability → CheckRate → Booking |
| https://github.com/APItudeProduct/openapi/blob/master/OpenAPI-Hotel-BookingAPI-3.0.yaml | Full OpenAPI spec with entity schemas, fields, constraints, enums, and examples |
| https://developer.hotelbeds.com/documentation/hotels/knowledge-base/best-practices/ | Rate type rules (RECHECK vs BOOKABLE), booking workflow constraints, error handling patterns |
| https://developer.hotelbeds.com/documentation/hotels/knowledge-base/certification-process/ | Certification checklist covering workflow, multi-room, children rules, source market, voucher requirements, opaque rates, cancellations |
| https://developer.hotelbeds.com/documentation/hotels/knowledge-base/pricing-models/ | Net vs Commissionable models, hotelMandatory, sellingRate attributes |
| https://developers.expediagroup.com/rapid/lodging/shopping/about-shopping-api | Shopping flow, occupancy limits, refundability (refundable/non-refundable/partially_refundable) |
| https://developers.expediagroup.com/rapid/lodging/shopping/constructing-cancellation-policies | Detailed cancellation policy structure: cancel_penalties (amount/nights/percent), nonrefundable_date_ranges, tiered policies, examples |
| https://developers.expediagroup.com/rapid/lodging/booking/about-booking-api | Booking link expiration, tax ID requirements, multi-room booking (max 8 rooms) |
| https://www.altexsoft.com/blog/hotelbeds-api-integration/ | Practical integration insights, sandbox limitations, authentication, content storage strategy |
| https://dmcquote.com/blog/post/hotel-meal-plans-guide-bb-hb-fb-ai | Board type definitions (RO, BB, HB, FB, AI, SC) |
| https://www.altexsoft.com/blog/hotel-room-types/ | Hotel room type classifications and standard industry codes |
| https://agenticbooking.org/reference/stay/spec | Booking state machine reference (REQUEST → AVAILABLE → HELD → BOOKED → CONFIRMED → ... → COMPLETED) |
| https://www.siteminder.com/r/hotel-room-types/ | Room type descriptions and standard categories |