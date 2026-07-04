# ActivityBooking — Tours & Activities Booking Environment

---

## 1. Existing-Environment Analysis

The three existing environments — **CarRental**, **FlightBooking**, and **HotelBooking** — all operate within the **travel domain** and cover identical booking lifecycle stages: search → price → book → manage → cancel. They share many structural patterns (offers with expiry, price recheck tolerances, penalty-tiered cancellation quotes, asynchronous supplier confirmations).

**Coverage gaps identified:**

| Dimension | Gap | Explanation |
|---|---|---|
| **Adjacent systems** | **Activities/Tours/Experiences** | Flights, hotels, and car rentals move travellers to a destination and house them — but what they *do* at the destination (tours, attractions, excursions) is the missing piece. Every hotel and flight booking naturally implies an activities companion. |
| **Counterparts** | Travel Insurance, Ground Transportation | Natural companions to existing systems, but narrower in scope. |
| **Complexity gap** | A more intricate variant of booking | Activities have unique complexity that raises the bar: age-band pricing (adult/child/infant/senior/youth), per-person vs. per-unit pricing, time-slot availability, weather-dependent cancellations, meeting-point management, voucher redemption, and operator-as-supplier async confirmations. |
| **Domain coverage** | All three systems are travel — but activities/experiences is a massive sub-domain | $250B+ global market with distinct operational patterns that none of the three existing environments model. |

---

## 2. Proposed Research Directions

### Direction A: **ActivityBooking** — Tours & Activities Marketplace (Chosen ✅)
**Domain:** travel
**Why this direction:** This is the clearest gap. Activities are the natural complement to flights, hotels, and car rentals — travellers book these *because* they're going somewhere. The domain has rich, well-documented APIs (Viator Partner API v2, GetYourGuide Partner API, Klook OCTO API, Expedia Rapid Activities API) with real complexity: age-band pricing, time-slot availability, per-unit pricing, weather-policy cancellations, meeting-point management, multilingual content, operator-side async confirmations, voucher redemption flows, and tiered cancellation policies. No existing environment models this.

### Direction B: **TravelInsurance** — Policy Booking & Claims
**Domain:** travel
**Why not chosen:** While a valid counterpart, insurance is narrower — fewer entity types, fewer tools, fewer interesting failure states. The interesting complexity (policy bundling, pre-existing condition exclusions, claim adjudication) is more legal/regulatory than operational.

### Direction C: **GroundTransport** — Taxi/Shuttle/Ride-Hailing Booking
**Domain:** travel
**Why not chosen:** Overlaps significantly with CarRental (vehicle types, pickup/dropoff locations, pricing). The unique complexity (dynamic surge pricing, driver dispatch, real-time tracking) is a different genre better suited to a real-time/dispatch environment.

### Commitment: **ActivityBooking** (PascalCase), domain: **travel**

---

## 3. Overview

**ActivityBooking** simulates a tours and activities marketplace (like Viator, GetYourGuide, or Klook) that connects travellers with local operators (suppliers). Users search for things to do at a destination, compare activities across different product options and time slots, select ticket quantities across age bands, book with optional passenger details, manage reservations, and cancel with policy-based penalty calculations.

**Core resources and their relationships:**

```
Destination (1) ──→ (N) Activity (product)
Activity (1) ──→ (N) ProductOption (tour grade / variant)
ProductOption (1) ──→ (N) TicketType (age band with pricing)
ProductOption (1) ──→ (N) AvailabilitySlot (date + time + capacity)
AvailabilitySlot (1) ──→ (N) Booking (reservation)
Booking (1) ──→ (N) Ticket (individual traveller tickets)
Booking (1) ──→ (1) Voucher (redemption document)
```

The environment models a **marketplace** pattern: the platform (us) aggregates products from multiple suppliers/operators. Some products confirm instantly (like hotel instant confirm); others are manual-confirmation where the operator must accept within a window.

---

## 4. Research Findings

### 4.1 Domain Structure

All major platforms (Viator, GetYourGuide, Klook, Expedia Activities) share a common hierarchy:

- **Destination** → city/region where activities operate
- **Activity** (Viator: "product") → a bookable experience (e.g., "Skip-the-Line Colosseum Tour")
- **ProductOption** (Viator: "tour grade") → a variant of the activity differing by language, duration, inclusions, or service level
- **TicketType** (Viator: "age band") → ADULT, CHILD, INFANT, SENIOR, YOUTH, TRAVELER (for unit pricing)
- **AvailabilitySlot** → a specific date + start time with remaining capacity

### 4.2 Pricing Models

Two fundamental pricing models exist across the industry:

| Model | How it works | Example |
|---|---|---|
| **Per-person** (PER_PERSON) | Price varies by age band × number of travellers. Each age band has its own unit price. | Colosseum tour: Adult $50, Child $25, Infant $0 |
| **Per-unit** (UNIT) | Price per group/vehicle/room regardless of occupants. Uses a single TRAVELER band. | Private boat charter: $190/group (up to 6 people) |

Unit types include: GROUP, ROOM, PACKAGE, VEHICLE, BIKE, BOAT, AIRCRAFT (Viator taxonomy).

### 4.3 Age Bands (Viator taxonomy)

| Band | Typical Age Range | Notes |
|---|---|---|
| ADULT | 18-60 (varies by product) | Max travellers per booking from this band |
| SENIOR | 60+ (varies) | Often same price as adult |
| YOUTH | 12-17 (varies) | Lower price tier |
| CHILD | 4-11 (varies) | Often 50% of adult price |
| INFANT | 0-3 (varies) | Often $0/free |
| TRAVELER | All ages | Used only for unit pricing |

Products define `startAge`/`endAge` per band. Passenger mix validation requires: (a) each traveller assigned a valid band by age, (b) total travellers within `minTravelersPerBooking`/`maxTravelersPerBooking`, (c) if `requiresAdultForBooking=true`, at least one adult/senior must be present.

### 4.4 Booking Confirmation Types

| Type | Behaviour |
|---|---|
| **Instant** (freesale) | Booking confirmed immediately. Voucher issued right away. |
| **Manual** (on-request) | Booking enters PENDING state. Supplier must accept/reject within a window (typically 48h). Customer only charged on confirmation. |
| **Instant-then-manual** | Available stock auto-confirms; if stock exhausted, falls back to manual request. |

### 4.5 Cancellation Policies

Three cancellation policy types (Viator taxonomy):

| Policy | Description |
|---|---|
| **Standard** (~85% of products) | Full refund if cancelled ≥24h before start time. 100% penalty if <24h. |
| **Custom** | Tiered refund percentages at different day ranges (e.g., 50% refund if 7-14 days, 25% if 3-6 days, 0% if <3 days). |
| **All Sales Final** (~10% of products) | No refund under any circumstance. |

Additional cancellation features:
- `cancelIfBadWeather` — whether weather triggers automatic refund
- `cancelIfInsufficientTravelers` — whether the operator cancelling due to low numbers triggers refund
- `refundEligibility` array — each tier has `dayRangeMin`, `dayRangeMax`, `percentageRefundable`, `startTimestamp`, `endTimestamp`

Cancellation workflow (Viator): GET `/bookings/cancel-reasons` → GET `/bookings/{ref}/cancel-quote` → POST `/bookings/{ref}/cancel`

### 4.6 Availability Management

- **Season-based schedules**: A product has seasons (date ranges), each with pricing records per day-of-week, per time slot.
- **Unavailable dates**: Special dates marked SOLD_OUT or CLOSED within a season.
- **Statuses** (Klook/OCTO): AVAILABLE, FREESALE (unlimited capacity), SOLD_OUT, LIMITED (<50% capacity), CLOSED.
- **Cutoff**: `utcCutoffAt` — the time by which booking must be confirmed for that slot. Bookings after cutoff go to next available slot or are rejected.

### 4.7 Extra Charges Paid in Destination

Some products have mandatory or optional charges paid locally (e.g., port fees, city taxes, equipment rentals). These are returned in `extraCharges` in availability check responses and must be displayed to customers.

### 4.8 Voucher & Redemption

Three redemption methods:
- **DIGITAL** — voucher scanned from mobile device (QR code / barcode)
- **PRINT** — paper voucher required
- **MANIFEST** — guest name on a list, no voucher needed

Viator supports delivery formats: PDF_URL, QRCODE, PKPASS.

### 4.9 Supplier Communication

- **Closed Loop Communication (CLC)**: When customer contact details are shared with the supplier, the supplier can contact travellers directly.
- **Modified-since endpoints**: Used to poll for supplier-initiated changes (cancellations, amendments) to existing bookings.
- **Supplier confirmation**: Some bookings get a supplier reference code asynchronously.

### 4.10 Real-World Error States

From API documentation and real-world behaviour:
- `TRAVELER_MISMATCH` — passenger mix doesn't fit product restrictions
- `SOLD_OUT` — no capacity remaining
- `PRICE_CHANGED` — price fluctuated between quote and booking (common: ±5-10%)
- `NOT_CANCELLABLE` — booking start time already passed
- `ALREADY_CANCELLED` — duplicate cancellation request
- `EXPIRED_HOLD` — booking hold timed out before confirmation

---

## 5. Entities

### Destination
**Purpose:** City/region where activities operate. Used for search and navigation.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| destination_code | string | PK, pattern: `^[A-Z]{3}\d{0,2}$` | — | Short destination code (e.g., "PAR", "NYC01") |
| name | string | max 100 chars | — | Display name (e.g., "Paris", "New York City") |
| country_code | string | ISO 3166-1 alpha-2 | — | Country |
| timezone | string | IANA timezone | — | Product times are in destination's local time |
| latitude | float | -90 to 90 | — | Centre point for geo-search |
| longitude | float | -180 to 180 | — | Centre point for geo-search |
| is_active | boolean | — | true | Whether destination is searchable |

### Supplier
**Purpose:** The tour operator / local company running the activity.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| supplier_code | string | PK, pattern: `^SUP\d{4}$` | — | Internal supplier code |
| name | string | max 200 chars | — | Company name |
| contact_email | string | nullable | null | Supplier contact for booking issues |
| phone | string | nullable | null | Supplier phone |
| cancellation_notification_email | string | nullable | null | Where to send cancellation notices |
| is_active | boolean | — | true | Whether supplier is currently selling |

### Activity (Product)
**Purpose:** A bookable experience — the core inventory item. E.g., "Skip-the-Line Eiffel Tower Tour."

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| activity_code | string | PK, pattern: `^[A-Z0-9]{6,12}$` | — | Unique product code (e.g., "EIFFEL1") |
| supplier_code | string | FK → Supplier | — | Who operates this activity |
| destination_code | string | FK → Destination | — | Primary destination |
| name | string | max 200 chars | — | Public title |
| short_description | string | max 500 chars | — | Teaser for search results |
| full_description | string | max 5000 chars | — | Detailed description |
| duration_minutes | integer | 1-43200 | — | Total duration in minutes |
| duration_type | string | enum: FIXED, FLEXIBLE, MULTI_DAY | FIXED | How duration works |
| language_guides | list of string | max 5 items | [] | Languages offered (BCP 47 codes) |
| inclusions | list of string | — | [] | What's included (e.g., "Hotel pickup", "Entrance fees") |
| exclusions | list of string | — | [] | What's excluded |
| meeting_point | string | nullable, max 500 chars | null | Where to meet (address/name) |
| meeting_point_lat | float | nullable | null | GPS latitude of meeting point |
| meeting_point_lng | float | nullable | null | GPS longitude of meeting point |
| pickup_available | boolean | — | false | Whether hotel pickup is offered |
| cancellation_policy_type | string | enum: STANDARD, CUSTOM, ALL_SALES_FINAL | STANDARD | Which policy template applies |
| cancel_if_bad_weather | boolean | — | false | Whether weather triggers refund |
| cancel_if_insufficient_travelers | boolean | — | false | Whether low sign-ups trigger refund |
| confirmation_type | string | enum: INSTANT, MANUAL, INSTANT_THEN_MANUAL | INSTANT | How bookings are confirmed |
| pricing_type | string | enum: PER_PERSON, UNIT | PER_PERSON | Per-person or per-unit pricing |
| unit_type | string | nullable, enum: GROUP, ROOM, PACKAGE, VEHICLE, BIKE, BOAT, AIRCRAFT | null | Required if pricing_type=UNIT |
| min_travelers_per_booking | integer | 1-999 | 1 | Minimum total pax to book |
| max_travelers_per_booking | integer | 1-999 | 20 | Maximum total pax per booking |
| requires_adult_for_booking | boolean | — | false | Whether at least one adult/senior required |
| extra_charges_summary | string | nullable, max 200 chars | null | Description of pay-in-destination charges |
| tags | list of string | max 20 items | [] | Category tags (e.g., "WALKING_TOUR", "MUSEUM") |
| rating | float | 0.0-5.0, nullable | null | Average traveller rating |
| review_count | integer | ≥0 | 0 | Number of reviews |
| is_active | boolean | — | true | Whether bookable |
| created_at | string | ISO 8601 | — | Creation timestamp |

### ProductOption (Tour Grade)
**Purpose:** A variant of the activity with a different start time, language, service level, or itinerary.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| option_code | string | PK, pattern: `^OPT[A-Z0-9]{4,8}$` | — | Option code (e.g., "OPTENGLISH") |
| activity_code | string | FK → Activity | — | Parent activity |
| name | string | max 200 chars | — | E.g., "English Guided Tour", "French Self-Guided" |
| description | string | max 2000 chars | — | What makes this option different |
| language | string | BCP 47 tag, nullable | null | Guide language for this option |
| default_option | boolean | — | false | Whether this is the default/primary option |
| is_active | boolean | — | true | Whether this option is sellable |

### TicketType (Age Band)
**Purpose:** Defines a pricing tier for a specific age category within a product option. Each option has 1-6 ticket types.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| ticket_type_id | string | PK, UUID | — | Unique identifier |
| option_code | string | FK → ProductOption | — | Parent option |
| age_band | string | enum: ADULT, SENIOR, YOUTH, CHILD, INFANT, TRAVELER | — | Age category |
| start_age | integer | 0-120 | — | Minimum age for this band (inclusive) |
| end_age | integer | 0-120 | — | Maximum age for this band (inclusive) |
| price_cents | integer | ≥0 | — | Unit price in minor currency unit (cents) |
| currency | string | ISO 4217 | USD | Currency |
| min_travelers_per_booking | integer | 0-999 | 0 | Minimum pax from this band per booking |
| max_travelers_per_booking | integer | 0-999 | 20 | Maximum pax from this band per booking |
| requires_adult_for_booking | boolean | — | false | If true, booking must include adult/senior |

### AvailabilitySlot
**Purpose:** A specific date and start time with remaining capacity for a product option.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| slot_id | string | PK, UUID | — | Unique identifier |
| option_code | string | FK → ProductOption | — | Parent option |
| local_date | string | YYYY-MM-DD | — | Calendar date in destination timezone |
| start_time | string | HH:MM format | — | Departure/start time (e.g., "09:00") |
| end_time | string | HH:MM format | — | Approximate end time |
| all_day | boolean | — | false | Whether this is all-day admission (no fixed start) |
| total_capacity | integer | ≥0 | — | Total spots available |
| remaining_capacity | integer | ≥0 | — | Spots still available |
| status | string | enum: AVAILABLE, FREESALE, SOLD_OUT, LIMITED, CLOSED | AVAILABLE | Availability status |
| utc_cutoff_at | string | ISO 8601, nullable | null | Last moment to book this slot (in UTC) |
| max_units_per_booking | integer | nullable | null | Max units in a single booking (unit-pricing products) |

### ActivityOffer
**Purpose:** A priced, bookable combination returned from search/availability check. Ephemeral — expires.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| offer_id | string | PK, UUID | — | Unique offer identifier |
| activity_code | string | FK → Activity | — | The activity |
| option_code | string | FK → ProductOption | — | The product option |
| slot_id | string | FK → AvailabilitySlot | — | The specific date/time slot |
| ticket_breakdown | list of dict | — | — | [{ticket_type_id, age_band, quantity, unit_price_cents, subtotal_cents}] |
| total_price_cents | integer | ≥0 | — | Sum of all ticket subtotals |
| total_tax_cents | integer | ≥0 | 0 | Taxes and fees |
| total_gross_cents | integer | ≥0 | — | Total price + taxes |
| currency | string | ISO 4217 | USD | Currency |
| extra_charges_cents | integer | ≥0 | 0 | Pay-in-destination charges |
| cancellation_policy_summary | dict | — | — | {type, description, tiers: [{from_days, refund_percent}]} |
| expires_at | string | ISO 8601 | — | Offer validity deadline |
| offer_token | string | — | — | Opaque token required for booking |

### Traveller
**Purpose:** A person on the booking. Each booking has 1 to N travellers, each assigned a ticket type.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| traveller_id | string | PK, UUID | — | Unique identifier |
| booking_id | string | FK → Booking | — | Parent booking |
| first_name | string | max 100 chars | — | Given name |
| last_name | string | max 100 chars | — | Surname |
| age | integer | 0-120 | — | Traveller's age (for age band validation) |
| ticket_type_id | string | FK → TicketType | — | Which ticket type assigned |
| passport_number | string | nullable, max 20 chars | null | Required for some activities |
| nationality | string | nullable, ISO alpha-2 | null | Required for some activities |
| contact_email | string | nullable | null | For CLC / supplier communication |
| contact_phone | string | nullable | null | For CLC / supplier communication |

### Booking
**Purpose:** A confirmed reservation for an activity on a specific date/time.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| booking_id | string | PK, UUID | — | Unique identifier |
| booking_reference | string | unique, pattern: `^BR-[A-Z0-9]{9}$` | — | Public-facing reference code |
| status | string | enum: PENDING, ON_HOLD, CONFIRMED, CANCELLED, REDEEMED, EXPIRED, FAILED | — | Current booking status |
| activity_code | string | FK → Activity | — | Booked activity |
| option_code | string | FK → ProductOption | — | Booked option |
| slot_id | string | FK → AvailabilitySlot | — | Booked date/time slot |
| offer_token | string | — | — | Token from the offer used |
| supplier_reference | string | nullable | null | Supplier's confirmation/reference code |
| total_price_cents | integer | ≥0 | — | Final total paid |
| currency | string | ISO 4217 | USD | Currency |
| contact_full_name | string | max 200 chars | — | Primary contact name |
| contact_email | string | max 200 chars | — | Primary contact email |
| contact_phone | string | nullable | null | Primary contact phone |
| special_requirements | string | nullable, max 2000 chars | null | Dietary, mobility, etc. |
| cancellation_reason | string | nullable | null | Why cancelled (if applicable) |
| refund_amount_cents | integer | nullable | null | Amount refunded if cancelled |
| voucher_qr_code | string | nullable | null | QR code value for redemption |
| voucher_document_url | string | nullable | null | URL to PDF voucher |
| utc_confirmed_at | string | ISO 8601, nullable | null | When booking was confirmed |
| utc_redeemed_at | string | ISO 8601, nullable | null | When voucher was scanned/redeemed |
| created_at | string | ISO 8601 | — | Creation timestamp |

### CancellationPolicyTier
**Purpose:** A tier within a cancellation policy defining refund rules.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| tier_id | string | PK, UUID | — | |
| activity_code | string | FK → Activity | — | Which activity this tier belongs to |
| from_days_before | integer | nullable | — | Days before start (inclusive) when this tier starts applying. null = no upper bound |
| to_days_before | integer | nullable | — | Days before start when this tier ends. null = 0 (day of) |
| refund_percent | float | 0.0-100.0 | — | Percentage of total that is refundable |

E.g., STANDARD policy: tier 1: from_days_before=null, to_days_before=1, refund_percent=100. Tier 2: from_days_before=1, to_days_before=null, refund_percent=0.

### CancellationQuote
**Purpose:** A temporary quote showing cancellation penalty before confirming cancellation.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| quote_id | string | PK, UUID | — | |
| booking_id | string | FK → Booking | — | |
| refund_amount_cents | integer | ≥0 | — | Amount to be refunded |
| penalty_amount_cents | integer | ≥0 | — | Fee deducted |
| tier_applied | string | — | — | Description of which tier was used |
| expires_at | string | ISO 8601 | — | Quote validity (15 min typical) |

---

## 6. Tools

### 6.1 search_activities
**Description:** Searches for available activities at a destination. Returns summarised results with from-prices, not full availability.

| Parameter | Type | Default | Description |
|---|---|---|---|
| destination_code | string | required | 3-letter destination code |
| check_in | string | required | Start date (YYYY-MM-DD) |
| check_out | string | null | End date (optional, for date range) |
| travellers | dict | required | {adults: int, children: int, infants: int, seniors: int, youths: int} |
| activity_codes | list | null | Filter to specific activities |
| tags | list | null | Filter by category tags |
| min_rating | float | null | Minimum traveller rating (1.0-5.0) |
| max_price_cents | integer | null | Maximum total price filter |
| duration_min | integer | null | Minimum duration in minutes |
| duration_max | integer | null | Maximum duration in minutes |
| confirmation_type | string | null | INSTANT, MANUAL, or null (any) |
| sort_by | string | PRICE | PRICE, RATING, DURATION |
| sort_order | string | ASCENDING | ASCENDING, DESCENDING |
| currency | string | USD | ISO 4217 |
| max_results | integer | 20 | 1-50 |

**Behaviour:** Validates destination exists, dates are in future. Finds matching active activities. Returns summary with `from_price_cents` (lowest per-person price for minimum bookable group) per activity. Includes rating, review count, tags. Does NOT return per-slot availability — that requires `check_availability`.

**Return:** List of summary objects: `{activity_code, name, short_description, duration_minutes, rating, review_count, tags, from_price_cents, currency, pricing_type, unit_type, confirmation_type, image_url, primary_option_code}`

**Errors:** INVALID_DESTINATION, INVALID_DATE, PAST_DATE, DATE_RANGE_TOO_LARGE (>365 days), INVALID_TRAVELLER_COUNT, INVALID_CURRENCY

### 6.2 get_activity_details
**Description:** Full details for a single activity, including options, ticket types, cancellation policy, inclusions/exclusions, meeting point.

| Parameter | Type | Default | Description |
|---|---|---|---|
| activity_code | string | required | Activity to fetch |
| locale | string | en | Language for descriptions |

**Behaviour:** Returns full Activity entity + all ProductOptions + all TicketTypes per option + CancellationPolicyTiers + tags.

**Return:** Full activity object with nested options, ticket types, policy tiers.

**Errors:** ACTIVITY_NOT_FOUND, ACTIVITY_INACTIVE

### 6.3 check_availability
**Description:** Real-time availability and pricing for a specific activity, option, date, and passenger mix. This is the critical pricing step — must be called before booking.

| Parameter | Type | Default | Description |
|---|---|---|---|
| activity_code | string | required | The activity |
| option_code | string | required | The product option |
| local_date | string | required | YYYY-MM-DD |
| travellers | list of dict | required | [{age_band: string, quantity: int}] — e.g., [{age_band: "ADULT", quantity: 2}, {age_band: "CHILD", quantity: 1}] |
| currency | string | USD | ISO 4217 |

**Behaviour:** 
1. Validates activity, option, and date exist.
2. Validates each traveller's age band is valid for this product option.
3. Validates total travellers within min/max per booking.
4. Checks `requiresAdultForBooking` constraint.
5. Finds available time slots for the requested date. If no time specified, returns all slots.
6. For each slot, computes total price: sum of (ticket_type.price_cents × quantity) per age band.
7. Simulates a real-time availability check (5% chance slot becomes SOLD_OUT, 15% chance price fluctuates ±5% from schedule).
8. Returns ActivityOffer objects.

**Return:** List of ActivityOffer objects: `{offer_id, slot_id, start_time, end_time, remaining_capacity, ticket_breakdown, total_price_cents, total_tax_cents, total_gross_cents, currency, extra_charges_cents, cancellation_policy_summary, expires_at, offer_token}`

**Errors:** ACTIVITY_NOT_FOUND, OPTION_NOT_FOUND, DATE_NOT_AVAILABLE, INVALID_AGE_BAND, TRAVELLER_MISMATCH, MIN_TRAVELLERS_NOT_MET, MAX_TRAVELLERS_EXCEEDED, ADULT_REQUIRED, SOLD_OUT, SLOT_CLOSED, PAST_CUTOFF, PRICE_CHANGED

### 6.4 hold_availability
**Description:** Temporarily holds availability and price for an offer while the user completes checkout. Optional but recommended.

| Parameter | Type | Default | Description |
|---|---|---|---|
| offer_id | string | required | The offer to hold |
| expiration_minutes | integer | 15 | Minutes to hold (max 30) |

**Behaviour:** Locks the offer for up to expiration_minutes. Prevents other bookings from consuming capacity for those specific ticket types. A maximum of 3 hold attempts per offer.

**Return:** `{hold_id, offer_id, expires_at, price_held_cents, currency}`

**Errors:** OFFER_EXPIRED, SOLD_OUT, HOLD_NOT_GRANTED, HOLD_LIMIT_REACHED

### 6.5 create_booking
**Description:** Creates a confirmed booking for an activity.

| Parameter | Type | Default | Description |
|---|---|---|---|
| offer_id | string | required | Valid, non-expired offer |
| travellers | list of dict | required | [{first_name, last_name, age, age_band, passport_number?, nationality?, email?, phone?}] |
| contact | dict | required | {full_name, email, phone?} |
| special_requirements | string | null | Max 2000 chars |
| hold_id | string | null | If coming from a hold |

**Behaviour:**
1. Validates offer is not expired.
2. Re-checks availability (simulated: 3% chance sellout since offer was created).
3. Re-checks price; if price increase > tolerance (default 2%), returns PRICE_CHANGED.
4. For each traveller: validates age against the assigned age band's start_age/end_age.
5. Validates all passenger mix rules (min/max per band, adult requirement, accompaniedBy).
6. For MANUAL confirmation products: creates booking in PENDING status.
7. For INSTANT confirmation: creates booking in CONFIRMED status, decrements slot capacity.
8. Generates booking_reference (BR-XXXXXXXXX).
9. Generates voucher (QR code + PDF URL) for confirmed bookings.
10. If supplier reference is needed (simulated 70% chance), returns it immediately; otherwise asynchronous.

**Return:** Full Booking object with booking_reference, status, voucher details.

**Errors:** OFFER_EXPIRED, OFFER_NOT_FOUND, PRICE_CHANGED, SOLD_OUT, TRAVELLER_AGE_MISMATCH, PASSENGER_MIX_INVALID, ADULT_REQUIRED, MIN_TRAVELLERS_NOT_MET, MAX_TRAVELLERS_EXCEEDED, INVALID_TRAVELLER_DATA, HOLD_EXPIRED, HOLD_MISMATCH, SUPPLIER_REJECTED (MANUAL only)

### 6.6 get_booking
**Description:** Retrieves full booking details by reference or ID.

| Parameter | Type | Default | Description |
|---|---|---|---|
| booking_reference | string | required | Reference code (BR-XXXXXXXXX) or UUID |

**Behaviour:** Returns full Booking + all Travellers + voucher details + status history.

**Errors:** BOOKING_NOT_FOUND

### 6.7 list_bookings
**Description:** List bookings with filters.

| Parameter | Type | Default | Description |
|---|---|---|---|
| status | string | null | Filter by status |
| destination_code | string | null | Filter by destination |
| activity_code | string | null | Filter by activity |
| date_from | string | null | Created after (YYYY-MM-DD) |
| date_to | string | null | Created before (YYYY-MM-DD) |
| travel_date_from | string | null | Travel date from |
| travel_date_to | string | null | Travel date to |
| limit | integer | 20 | Max results (1-100) |
| offset | integer | 0 | Pagination offset |

**Return:** List of booking summaries.

### 6.8 get_cancellation_quote
**Description:** Get a quote showing refund amount and penalty for cancelling.

| Parameter | Type | Default | Description |
|---|---|---|---|
| booking_reference | string | required | The booking to check |

**Behaviour:**
1. Looks up booking's activity's cancellation policy tiers.
2. Calculates days/hours remaining until start time.
3. Finds which tier applies.
4. If STANDARD: ≥24h → 100% refund, <24h → 0% refund.
5. If CUSTOM: checks refund_percent for matching day range tier.
6. If ALL_SALES_FINAL: 0% refund unless cancelIfBadWeather or cancelIfInsufficientTravelers applies (and conditions met).
7. Quote expires in 15 minutes.

**Return:** CancellationQuote object.

**Errors:** BOOKING_NOT_FOUND, BOOKING_ALREADY_CANCELLED, BOOKING_REDEEMED, PAST_TRAVEL_DATE (must contact support)

### 6.9 cancel_booking
**Description:** Cancel a booking with a valid quote and reason.

| Parameter | Type | Default | Description |
|---|---|---|---|
| booking_reference | string | required | Booking to cancel |
| quote_id | string | required | Valid non-expired cancellation quote |
| reason_code | string | required | One of the cancellation reason codes |
| confirm | boolean | required | Must be true |

**Behaviour:**
1. Validates quote exists and is not expired.
2. Validates reason_code is valid.
3. Updates booking status to CANCELLED.
4. Records cancellation_reason and refund_amount_cents.
5. Releases capacity back to the availability slot.
6. If PENDING (manual confirmation) booking: no charge has been made, refund = 0.

**Return:** `{booking_id, status: "CANCELLED", refund_amount_cents, cancellation_reference}`

**Errors:** BOOKING_NOT_FOUND, QUOTE_EXPIRED, QUOTE_INVALID, BOOKING_ALREADY_CANCELLED, BOOKING_REDEEMED, POST_TRAVEL (must contact support), INVALID_REASON_CODE

### 6.10 get_cancellation_reasons
**Description:** Returns the list of valid cancellation reason codes.

| Parameter | Type | Default | Description |
|---|---|---|---|
| — | — | — | No parameters |

**Return:** List of `{reason_code, reason_text}` pairs.

### 6.11 modify_booking
**Description:** Modify an existing booking (date/time change, passenger changes). Simulates cancel + rebook.

| Parameter | Type | Default | Description |
|---|---|---|---|
| booking_reference | string | required | |
| mode | string | SIMULATION | SIMULATION or UPDATE |
| new_option_code | string | null | Change to a different option |
| new_local_date | string | null | Change date |
| new_start_time | string | null | Change time slot |
| traveller_changes | list | null | Updated traveller details |
| new_special_requirements | string | null | |

**Behaviour:**
1. SIMULATION: calculates price delta, change fees, and availability.
2. UPDATE: cancels original (releasing capacity), creates new booking.
3. Non-refundable (ALL_SALES_FINAL) bookings cannot be modified.
4. Modifications must be ≥24h before start time.
5. If superseded by new cancellation policy on the product, the new policy applies.

**Return:** SIMULATION → `{current_total_cents, new_total_cents, change_fee_cents, difference_cents, is_possible}`. UPDATE → new Booking.

**Errors:** BOOKING_NOT_FOUND, NON_REFUNDABLE, PAST_MODIFICATION_WINDOW, OPTION_NOT_AVAILABLE, PRICE_CHANGED, SUPPLIER_REJECTED

### 6.12 get_supplier_confirmation
**Description:** Poll for async supplier confirmation on MANUAL-confirmation bookings.

| Parameter | Type | Default | Description |
|---|---|---|---|
| booking_reference | string | required | |

**Behaviour:** Returns current supplier confirmation state. Simulated: first call returns PENDING, subsequent calls (after simulated 10-60s delay) return CONFIRMED or REJECTED.

**Return:** `{booking_reference, status: PENDING|CONFIRMED|REJECTED, supplier_reference: string|null}`

**Errors:** BOOKING_NOT_FOUND, INSTANT_CONFIRMATION (not applicable)

### 6.13 list_destinations
**Description:** Get all supported destinations.

| Parameter | Type | Default | Description |
|---|---|---|---|
| country_code | string | null | Filter by country |
| search | string | null | Search by name |

**Return:** List of Destination objects.

### 6.14 get_tags
**Description:** Get all category/feature tags for filtering.

**Return:** List of `{tag_id, name, parent_tag_id}` objects in a hierarchy.

---

## 7. Complexity Design

### 7.1 Resource Lifecycles and State Machines

**Booking State Machine:**

```
                     ┌──────────────────────────────────────────┐
                     │                                          │
                     ▼                                          │
[PENDING] ──(supplier accepts)──► [CONFIRMED] ──(redeemed)──► [REDEEMED]
     │                              │
     │                              │
     ├──(supplier rejects)──► [FAILED]── (refund) ──► [CANCELLED]
     │                              │
     └──(timer expires)──► [EXPIRED]  ├──(cancelled with quote)──► [CANCELLED]
                                      │
                                      └──(travel date passed)── stays [CONFIRMED] but past
```

**AvailabilitySlot Capacity Lifecycle:**
```
[AVAILABLE/FREESALE] ──(booking confirmed)──► remaining_capacity -= quantity
     │                                              │
     │                                              ├── remaining_capacity = 0 → [SOLD_OUT]
     │                                              ├── remaining_capacity < 50% → [LIMITED]
     │                                              └── never changes → stays [AVAILABLE]
     │
     └──(date passes)──► slot is no longer queryable
```

**Offer (ephemeral) Lifecycle:**
```
Created by check_availability → expires_at timestamp → expires (no state changes)
Used once for booking or hold → invalidated
```

### 7.2 Rules

**R1 — Age band validation per product**
Each activity defines start/end ages per age band. A 5-year-old cannot be booked on a product whose CHILD band is 6-17. The system must assign each traveller to exactly one band based on numeric age. If the traveller's age doesn't fit any band, the booking is rejected with TRAVELLER_AGE_MISMATCH.

**R2 — Passenger mix constraints**
If `requiresAdultForBooking` is true for any age band (e.g., CHILD), the booking must include at least one ADULT or SENIOR traveller. If `minTravelersPerBooking` for a band is > 0, that band must have at least that many travellers. If `maxTravelersPerBooking` for a band is set, that band cannot exceed that count.

**R3 — Minimum/maximum total travellers**
`minTravelersPerBooking` and `maxTravelersPerBooking` on the Activity set absolute bounds. A single-person booking for a minimum-2 tour is rejected. A 25-person booking for a max-15 tour is rejected.

**R4 — Standard cancellation policy rule**
If the activity has STANDARD policy: ≥24 full hours before start time → 100% refund. Less than 24 hours → 0% refund. The 24h threshold is calculated in the supplier's local timezone.

**R5 — Custom cancellation policy tier matching**
For CUSTOM policies, the system finds the tier where the current time falls within the tier's day range (from_days_before to to_days_before before the activity start time). If no tier matches, default to 0% refund.

**R6 — All sales final with exceptions**
ALL_SALES_FINAL normally means 0% refund. EXCEPTION: if `cancelIfBadWeather=true` AND a weather cancellation flag is active (simulated: 10% chance products with this flag allow weather cancellation), then 100% refund is granted. EXCEPTION: if `cancelIfInsufficientTravelers=true` AND the operator cancelled due to low numbers, 100% refund.

**R7 — Price recheck on booking**
When `create_booking` is called with an offer, the system re-calculates the current price. If the new price exceeds the offer price by more than the tolerance (default 2.0%), the booking is rejected with PRICE_CHANGED. Tolerance is parameterizable per call (0.0-10.0%).

**R8 — Cutoff time enforcement**
Each availability slot has a `utc_cutoff_at`. If the current UTC time is past the cutoff, the slot cannot be booked. For FREESALE slots without a cutoff, booking is allowed up until start time minus 1 hour.

**R9 — Manual confirmation timeout**
MANUAL-confirmation bookings have a 48-hour window from creation for the supplier to accept/reject. If unreviewed after 48 hours, the booking auto-transitions from PENDING to EXPIRED, and capacity is released.

**R10 — Supplier cancellation or amendment**
Suppliers may cancel or change bookings after confirmation (simulated via `get_supplier_confirmation` returning REJECTED, or via a `modified_since` polling pattern). In these cases, the booking transitions to CANCELLED with full refund, and the customer must be notified.

### 7.3 Dependencies

**D1 — check_availability must precede create_booking**
A booking can only be created from a valid, non-expired offer returned by `check_availability`. Raw activity/option/date input without an offer token is rejected.

**D2 — hold must precede booking (if hold used)**
If a hold was created via `hold_availability`, the `create_booking` call must reference the hold_id. The booking system verifies the hold is still valid (not expired) and matches the same offer. If the hold expired, a new `check_availability` call is required.

**D3 — capacity check before confirmation**
Before confirming a booking, the system checks `remaining_capacity` on the AvailabilitySlot. The slot's capacity must be ≥ total travellers. For FREESALE slots, capacity is assumed infinite. Multiple concurrent bookings decrement capacity atomically; if two bookings race and one exhausts capacity, the second receives SOLD_OUT.

**D4 — cancellation quote before cancellation**
Cancelling requires a valid, non-expired CancellationQuote obtained via `get_cancellation_quote`. The quote must reference the same booking. Quotes expire after 15 minutes.

**D5 — reason code validity for cancellation**
The `reason_code` supplied to `cancel_booking` must be one of the codes returned by `get_cancellation_reasons`. Invalid codes are rejected.

**D6 — age validation before booking**
Each traveller's `age` must fall within the assigned ticket type's `start_age`-`end_age` range. If a CHILD ticket type covers ages 4-11, an 12-year-old receiving a CHILD ticket is rejected.

**D7 — post-travel cancellations not supported via API**
If the activity start time has already passed, `get_cancellation_quote` returns an error indicating the user must contact support. The API does not support post-travel cancellations.

### 7.4 Constraints

**C1 — Maximum booking window**
Activities can only be booked up to 365 days in advance. The `check_availability` endpoint rejects dates beyond this horizon.

**C2 — Minimum advance booking**
Products may define `advance_purchase_min_days` (typically 0-7). A request to book a slot that starts within this window is rejected (e.g., same-day booking for a tour requiring 24h notice).

**C3 — Maximum travellers per booking**
Hard cap of 50 travellers per booking across all age bands.

**C4 — Single booking per slot per traveller**
A given traveller cannot appear on more than one booking for the same slot (prevents capacity gaming). Enforced by traveller identity (name + age).

**C5 — Maximum 3 hold attempts per offer**
An offer can be held a maximum of 3 times across its lifetime. After the third hold expires, the offer is invalidated and a new `check_availability` call is required.

**C6 — Maximum quantity per ticket type per booking**
Each ticket type has a `maxTravelersPerBooking` limit. You cannot book 10 INFANT tickets if the limit is 5.

**C7 — Price lock on confirmed bookings**
Once a booking is CONFIRMED (instant confirmation) at a given price, the price is locked. No retroactive price changes. For PENDING (manual) bookings, the price is locked at confirmation time, not at creation time.

**C8 — Unit pricing bundles**
For UNIT-priced products (boat charter, private group), the price covers up to `max_travelers` people. Ordering more travellers than max requires a second unit (second booking). The unit price does not scale linearly with occupant count.

**C9 — Extra charges disclosure**
If an activity has `extra_charges_cents > 0`, these must be displayed to the customer before confirming the booking. Failure to include them in the checkout display (enforced at the environment level, not API-level) would be a policy violation.

**C10 — Voucher delivery timing**
For INSTANT_DELIVERY products, the voucher (QR + PDF) is returned immediately in `create_booking` response. For non-instant-delivery products, the voucher becomes available only after the booking is confirmed (which may be delayed for MANUAL products).

---

## 8. Reference Data

### Destinations (10 entries)

| Code | Name | Country | Timezone |
|---|---|---|---|
| PAR | Paris | FR | Europe/Paris |
| LON | London | GB | Europe/London |
| NYC | New York City | US | America/New_York |
| ROM | Rome | IT | Europe/Rome |
| DXB | Dubai | AE | Asia/Dubai |
| TOK | Tokyo | JP | Asia/Tokyo |
| SYD | Sydney | AU | Australia/Sydney |
| BCN | Barcelona | ES | Europe/Madrid |
| ATH | Athens | GR | Europe/Athens |
| BKK | Bangkok | TH | Asia/Bangkok |

### Suppliers (5 entries)

| Code | Name | Contact Email |
|---|---|---|
| SUP0001 | Parisian Excursions SARL | bookings@paris-excursions.fr |
| SUP0002 | London Heritage Tours Ltd | ops@londonheritage.co.uk |
| SUP0003 | Empire State Attractions Inc | reservations@empireattractions.com |
| SUP0004 | Colosseum & Roma SRL | info@colosseumroma.it |
| SUP0005 | Tokyo Discovery K.K. | tours@tokyodiscovery.jp |

### Activities (12 entries)

| Code | Name | Supplier | Destination | Duration | Pricing Type | Confirmation | Policy |
|---|---|---|---|---|---|---|---|
| EIFFEL1 | Skip-the-Line Eiffel Tower Tour | SUP0001 | PAR | 120 | PER_PERSON | INSTANT | STANDARD |
| LOUVRE1 | Louvre Museum Guided Tour | SUP0001 | PAR | 180 | PER_PERSON | INSTANT | STANDARD |
| THAMES1 | Thames River Dinner Cruise | SUP0002 | LON | 150 | PER_PERSON | INSTANT | CUSTOM |
| TOWER1 | Tower of London Beefeater Tour | SUP0002 | LON | 120 | PER_PERSON | MANUAL | STANDARD |
| STATUE1 | Statue of Liberty Express | SUP0003 | NYC | 240 | PER_PERSON | INSTANT | STANDARD |
| EMPIRE1 | Empire State Building Sunrise | SUP0003 | NYC | 90 | PER_PERSON | INSTANT | ALL_SALES_FINAL |
| COLOS1 | Colosseum Underground Tour | SUP0004 | ROM | 180 | PER_PERSON | INSTANT | STANDARD |
| VATICAN1 | Vatican Museums Skip-the-Line | SUP0004 | ROM | 210 | PER_PERSON | INSTANT | CUSTOM |
| FUJI1 | Mount Fuji Day Trip | SUP0005 | TOK | 660 | PER_PERSON | INSTANT | STANDARD |
| SUSHI1 | Tokyo Sushi Masterclass | SUP0005 | TOK | 180 | PER_PERSON | INSTANT | CUSTOM |
| BOATNYC1 | NYC Private Boat Charter | SUP0003 | NYC | 120 | UNIT (BOAT) | INSTANT | STANDARD |
| BIKEPAR1 | Paris Bike Tour - Hidden Gems | SUP0001 | PAR | 210 | PER_PERSON | INSTANT | STANDARD |

### Ticket Types — Example (EIFFEL1, option OPTENGLISH)

| Ticket Type ID | Age Band | Start Age | End Age | Price (cents) | Min | Max | Requires Adult |
|---|---|---|---|---|---|---|---|
| TT_EIFFEL1_ADT | ADULT | 18 | 99 | 5500 | 1 | 15 | false |
| TT_EIFFEL1_YTH | YOUTH | 12 | 17 | 4200 | 0 | 5 | true |
| TT_EIFFEL1_CHD | CHILD | 4 | 11 | 2800 | 0 | 5 | true |
| TT_EIFFEL1_INF | INFANT | 0 | 3 | 0 | 0 | 3 | true |

### Ticket Types — Example (BOATNYC1, option OPTDEFAULT, UNIT pricing)

| Ticket Type ID | Age Band | Start Age | End Age | Price (cents) | Min | Max | Notes |
|---|---|---|---|---|---|---|---|
| TT_BOAT1_TRV | TRAVELER | 0 | 120 | 19000 | 1 | 6 | Per unit (boat), up to 6 pax |

### Tags (15 entries)

| Tag ID | Name | Parent Tag ID |
|---|---|---|
| TAG_WALKING | Walking Tours | TAG_TOURS |
| TAG_BUS | Bus Tours | TAG_TOURS |
| TAG_BOAT | Boat Tours & Cruises | TAG_TOURS |
| TAG_FOOD | Food & Drink | null |
| TAG_MUSEUM | Museums | TAG_CULTURE |
| TAG_CULTURE | Cultural & Historical | null |
| TAG_ADVENTURE | Adventure | TAG_OUTDOOR |
| TAG_OUTDOOR | Outdoor Activities | null |
| TAG_KID | Kid-Friendly | null |
| TAG_SKIPLINE | Skip-the-Line | null |
| TAG_PRIVATE | Private Tour | null |
| TAG_NIGHT | Evening/Nightlife | null |
| TAG_FREECANCEL | Free Cancellation | null |
| TAG_SELLOUT | Likely To Sell Out | null |
| TAG_SPECIAL | Special Offer | null |

### Cancellation Reason Codes

| Reason Code | Text |
|---|---|
| CS.MEDICAL | Unexpected medical circumstances |
| CS.WRONG_DATE | Booked wrong tour date |
| CS.SUPPLIER_NO_SHOW | The guide or driver didn't show up |
| CS.CHEAPER | Chose a different/cheaper tour |
| CS.GLOBAL_EVENT | Significant global event |
| CS.CANCELLED_TRIP | I cancelled my entire trip |
| CS.DUPLICATE | Duplicate booking |
| CS.WEATHER | Weather |

### Cancellation Policy Tiers (examples)

**STANDARD (EIFFEL1):**
| From Days Before | To Days Before | Refund % |
|---|---|---|
| null | 1 | 100 |
| 1 | null (0) | 0 |

**CUSTOM (THAMES1):**
| From Days Before | To Days Before | Refund % |
|---|---|---|
| null | 14 | 100 |
| 14 | 7 | 50 |
| 7 | 3 | 25 |
| 3 | null (0) | 0 |

**ALL_SALES_FINAL (EMPIRE1):**
| From Days Before | To Days Before | Refund % |
|---|---|---|
| null | null | 0 |

---

## 9. Sources

| URL | Contribution |
|---|---|
| https://docs.viator.com/partner-api/technical/ | Primary reference for Viator Partner API v2 — endpoint structure, booking flow, hold mechanics, age bands, pricing, cancellation workflow, confirmation types, voucher delivery, availability schedules, product options, tour grades |
| https://partnerresources.viator.com/travel-commerce/technical-guide/ | Technical integration guide — ingestion model vs search model, destination hierarchy, product content, availability/pricing schedules, real-time availability checks, booking hold flow |
| https://partnerresources.viator.com/travel-commerce/merchant/cancellation-policies/ | Cancellation policy types (STANDARD, CUSTOM, ALL_SALES_FINAL), refund eligibility tiers, cancellation workflow, cancel reasons, post-travel cancellations, supplier-initiated cancellations |
| https://partnerresources.viator.com/travel-commerce/merchant/agebands-pax-mix/ | Age band definitions (ADULT, CHILD, INFANT, SENIOR, YOUTH, TRAVELER), passenger mix validation, requiresAdultForBooking, per-product age range variability |
| https://partnerresources.viator.com/travel-commerce/merchant/pricing/ | Per-person vs unit pricing models, pricingPackageType, recommendedRetailPrice, partnerNetPrice, bookingFee, special offers/discounts, currency conversion, low-margin products, extraCharges |
| https://partnerresources.viator.com/travel-commerce/glossary/ | Domain terminology — product, product option, bookable item, destination vs location vs attraction, voucher, freesale, manual confirmation, tags, tour grade |
| https://partnerresources.viator.com/travel-commerce/tags/ | Tag taxonomy — merchandising tags, quality tags, category tags, hierarchical tag structure with parentTagIds, search filtering by tags, tag update frequency |
| https://klook.gitbook.io/openapi/api-core-mandatory/products | Klook/OCTO product schema — fields (id, internalName, reference, locale, timeZone, allowFreesale, instantConfirmation, instantDelivery, availabilityRequired, availabilityType, redemptionMethod, deliveryFormats, deliveryMethods), options with units |
| https://klook.gitbook.io/openapi/api-core-mandatory/availability | Klook/OCTO availability — availability calendar vs availability check, statuses (AVAILABLE, FREESALE, SOLD_OUT, LIMITED, CLOSED), vacancies, capacity, utcCutoffAt, openingHours |
| https://klook.gitbook.io/openapi/api-core-mandatory/bookings | Klook/OCTO booking lifecycle — reservation (ON_HOLD), confirmation (CONFIRMED), cancellation workflow, statuses (ON_HOLD, EXPIRED, CONFIRMED, CANCELLED, PENDING, REDEEMED), voucher delivery, unit items, contact info, extend endpoint |
| https://partnerresources.viator.com/travel-commerce/merchant/pricing/ | Detailed pricing examples with markup model and commission model, special offer date windows, per-person tiered pricing (volume discounts), unit pricing with BOAT example |
| https://developers.expediagroup.com/rapid/activities | Expedia Rapid Activities API — activity/activity group/experience hierarchy, tickets, itinerary, categories/attributes, shopping flow (discover → search → price-check → book → manage), price_mismatch/sold_out error testing |
| https://partnerresources.viator.com/travel-commerce/managing-product-availability-data/ | Ingestion vs real-time search models, modified-since polling, cursor-based pagination, update frequency requirements |
| https://github.com/getyourguide/partner-api-spec | GetYourGuide Partner API OpenAPI specification — structure confirming same domain patterns (products, availability, bookings, vouchers) |
| https://partnerresources.viator.com/travel-commerce/certification/ | API certification requirements — booking flow validation, hold usage rules, pricing verification, cancellation workflow requirements |