## 1. Existing-Environment Analysis

### What is already covered (both in domain: travel)

| Environment | Coverage |
|---|---|
| **FlightBooking** | Full airline booking lifecycle: search aircraft → routes → flights → fare offers → price verification → passenger creation → booking → ancillaries → payment → ticketing → cancellation → changes. Entities: Aircraft, Airport, Airline, Route, Flight, FareClass, FlightOffer, Passenger, Booking, Payment, AncillaryService, CancellationQuote. |
| **HotelBooking** | Full GDS-connected hotel booking lifecycle: destination search → hotel/room/rate discovery → priced quotes → booking → guest management → modifications (dates/board) → cancellation with tiered penalties → asynchronous supplier confirmations. Entities: Destination, Hotel, RoomType, BoardType, RatePlan, CancellationPolicy, RateOffer, Guest, Booking, BookedRoom, CancellationQuote. |

### Coverage gaps identified

1. **Counterpart gap** — The natural third pillar of travel is **Car Rental**. Flights get you there, hotels give you a place to stay, car rental lets you explore. Yet no car rental environment exists. It is the most glaring omission in the travel domain.

2. **Adjacent-system gaps** — Travel Insurance, Airport Transfers/Shuttles, Tour/Excursion booking, Trip Packaging (flight+hotel+car bundles), and Traveler Loyalty/Rewards are all adjacent but absent.

3. **Domain coverage gaps** — All existing environments are exclusively in **travel**. No environments exist for finance, energy, health, legal, business, security, gaming, or other available domains. This is a strategic gap, but an entirely new domain would lack the familiar touchpoints of the existing travel ecosystem.

4. **Complexity gaps within travel** — The existing environments are already quite sophisticated. However, car rental introduces unique complexities not present in flight or hotel booking: vehicle classification (ACRISS 4-character codes), insurance tiers (CDW/LDW/PAI/SLI), fuel policies (full-to-full vs. prepaid), mileage limitations, age-related surcharges, additional drivers, one-way drop fees, security deposits, and specialized equipment (child seats, GPS, ski racks, toll passes).

---

## 2. Proposed Research Directions

### Direction A: CarRental (Travel)
The natural third pillar of travel. Real-world APIs are mature and well-documented (Expedia Rapid Car API, Booking.com Car Rentals API, Travelport Universal API, SkyScanner Car Hire API). Unique complexities set it apart from flight and hotel booking.

### Direction B: UtilityBilling (Energy)
An energy utility management system with meters, tariffs, billing cycles, smart metering, consumption forecasting, and outage management. Domain is entirely new, offering fresh complexity. However, the API landscape is fragmented (Oracle Utilities, UtilityAPI) and less standardized than travel APIs.

### Direction C: ClinicScheduling (Health)
A healthcare provider scheduling system with practitioners, appointment slots, patient registration, insurance verification, telemedicine, and referral management. The FHIR-based APIs (Medplum, NHS Booking API) provide good standards, but regulatory and privacy requirements would dominate the complexity.

### Committed Direction: **CarRental**

**Rationale:**
- **Natural fit with existing environments** — car rental is the missing piece that completes the travel trio (flight, hotel, car). Agents operating FlightBooking and HotelBooking can seamlessly transition to a familiar booking lifecycle.
- **Rich, well-documented real-world APIs** — Expedia Group, Booking.com, Travelport, and Skyscanner all provide comprehensive car rental APIs with years of refinement. The ACRISS vehicle classification code system is an industry-wide standard.
- **Unique complexity dimensions** — Car rental introduces complexity axes absent from flight/hotel: vehicle categorization, insurance/waiver options, fuel policies, mileage models, age restrictions, multi-driver scenarios, one-way rentals, security deposits, and specialized equipment. This creates a rich design space.
- **Zero overlap** — No existing environment covers vehicles, depots, rental-specific pricing, or the unique operational rules of car rental.

---

## 3. Overview — CarRental

**What it does:** A car rental booking platform connected to a Global Distribution System (GDS). Users search for available vehicles at pickup locations, compare rental offers from multiple vendors with full price breakdowns, select optional extras (insurance, equipment, additional drivers), create bookings, manage existing reservations, and cancel with penalty calculations.

**Core resources and their relationships:**

```
Vendor (supplier) ── has many ──> Location (depot)
Vendor ── has many ──> VehicleClass (ACRISS-coded vehicle category)
VehicleClass ── available at ──> Location
VehicleClass + Location + DateWindow ── produces ──> RentalOffer
RentalOffer ── priced with ──> Rate (daily/weekly, mileage, fees, taxes)
RentalOffer ── can include ──> InsuranceOption, EquipmentExtra
RentalOffer ── booked as ──> Booking
Booking ── has ──> PrimaryDriver, AdditionalDriver(s)
Booking ── can have ──> EquipmentSelection(s), InsuranceSelection(s)
Booking ── produces ──> CancellationQuote
```

---

## 4. Research Findings

### 4.1 Real-World API Landscape

**Expedia Group Rapid Car API:**
- RESTful endpoints: `GET /cars/availability` → `GET /cars/{id}/details` → `POST /payments` → `POST /itineraries/car` → `GET /itineraries/{id}/car` → `DELETE /itineraries/{id}/car`
- Search parameters: pickup/dropoff time (ISO 8601), location (area radius + coords or airport code), driver_age, currency, country_code
- Returns: up to 200 cars, each with vendor info, ACRISS code, passenger/luggage counts, mileage tracking, fuel_level policy, insurance coverage breakdown, rate details (daily_rate, totals inclusive/exclusive, due_at_booking, strikethrough pricing), cancel_penalties, optional_extras, policies
- Insurance detail: included_collision_damage_waiver with deductible; supplemental insurance options
- Booking requires: payment_token, affiliate_reference_id, primary_driver info (name, phone, email), flight_details (optional), traveler_loyalty_member_id, requested_extras
- Manage: retrieve itinerary, cancel booking

**Booking.com Car Rentals API (v3.2 Beta):**
- Endpoints: `cars/search` → `cars/suppliers` → `cars/details` → `cars/availability` → `cars/terms-and-conditions` → `orders/preview` → `orders/create` → `orders/details/cars/live`
- Features: 45,000 locations, 200+ suppliers in 150 countries, depot coordinates/opening hours, structured legal terms, optional extras

**Travelport Universal API:**
- VehicleSearch → VehicleDetails → VehicleRules → VehicleCreateReservation
- Supports: age-based surcharge (DriverInfo @Age), rate variance check (@MandatoryRateMatch, @RateVariance), loyalty cards, flight arrival info, special requests, guarantee/credit card, pickup/dropoff at different locations
- Rules: PayNow/PayLater attributes, one-way drop charge, mandatory rate match with tolerance percentage

### 4.2 ACRISS Vehicle Classification System

The industry standard 4-character code:

| Position | Meaning | Examples |
|---|---|---|
| Char 1 — Category | Size/class | M=Mini, E=Economy, C=Compact, I=Intermediate, S=Standard, F=Fullsize, P=Premium, L=Luxury, O=Oversize, X=Special |
| Char 2 — Type | Body style | B=2-3 Door, C=2/4 Door, D=4-5 Door, W=Wagon, F=SUV, G=Crossover, V=Van, S=Sport, T=Convertible, P=Pickup |
| Char 3 — Transmission/Drive | Gear + drive | M=Manual 2WD, A=Auto 2WD, N=Manual 4WD, B=Auto 4WD, C=Manual AWD, D=Auto AWD |
| Char 4 — Fuel/AC | Fuel type + AC | R=Unspecified with AC, N=Unspecified no AC, D=Diesel AC, H=Hybrid, E=Electric, V=Petrol AC, Z=Petrol no AC |

Example: `IFAR` = Intermediate, SUV, Auto 2WD, Unspecified fuel with AC (e.g., Nissan Rogue).

**Elite categories** (N, H, J, R, G, U, W) denote higher-specification vehicles of similar size.

### 4.3 Rental Insurance Types

| Code | Name | What it covers |
|---|---|---|
| CDW | Collision Damage Waiver | Damage to rental vehicle (waives right to charge for collision damage, typically with deductible/excess) |
| LDW | Loss Damage Waiver | CDW + theft protection |
| SLI/ALI | Supplemental/Additional Liability Insurance | Damage/injury to others and property (third-party liability extension) |
| PAI | Personal Accident Insurance | Medical expenses for driver and passengers |
| PEI | Personal Effects Insurance | Theft of personal belongings from the rental car |
| TP | Theft Protection | Reduces theft-related excess |
| SCDW | Super CDW | Reduces CDW deductible to zero |
| Roadside | Roadside Assistance | Covers call-out fees for non-mechanical issues |

### 4.4 Fuel Policies

| Policy | Description |
|---|---|
| Full-to-Full | Pick up full, return full. Most common and fairest. |
| Full-to-Empty | Pick up full, pay for full tank upfront, return empty (no refund for unused fuel). |
| Same-to-Same | Return at same level as pickup (checked on paperwork). |
| Prepaid Fuel | Prepay for a full tank; no need to refill. |

### 4.5 Age and Driver Policies

- **Minimum age**: typically 21 (25 for some premium/luxury vehicles); 18 in NY and MI.
- **Young driver surcharge**: $15–$35/day for drivers under 25.
- **Maximum age**: some suppliers limit to 70–75 for certain vehicle categories.
- **Additional drivers**: 1-2 additional drivers allowed; fee of ~$10–$15/day, often capped per rental. Spouse may be free in some US states.
- **Age for additional drivers**: typically 25+ (or 21+ with surcharge).

### 4.6 Optional Extras / Special Equipment (ACRISS codes)

| Code | Item | Typical daily cost |
|---|---|---|
| ADD | Additional Driver | $10–$15/day |
| NAV / NVS | Navigation System (handheld / built-in) | $10–$15/day |
| CSB / CSI / CST | Child Seats (various age ranges) | $10–$15/day |
| SKR | Ski Rack | $5–$10/day |
| TOL | Toll Pass / Tag | $3–$10/day (plus usage) |
| WIF | Wi-Fi Access | $10–$15/day |
| CSR | Satellite/Digital Radio | $3–$5/day |
| SNP | Snow Packs | varies |
| CBF | Cross Border Fee Pass | flat fee |

### 4.7 Pricing and Fees Structures

- **Daily rate** — base cost per day (often decreases for longer rentals)
- **Weekly rate** — may be cheaper than 7× daily rate
- **Mileage**: Unlimited, Limited (e.g., 100 free miles/day, then $0.30–$0.60 per extra mile), or mileage package
- **One-way drop fee**: if dropoff location differs from pickup
- **After-hours fee**: picking up or dropping off outside business hours
- **Airport concession fee**: % added when renting at airport locations
- **Vehicle license fee**: varies by state/country
- **Security deposit hold**: $200–$500 on credit card (can be up to $3,000 for luxury/prestige)
- **Late return fee**: often an extra day's charge plus $12/day penalty
- **Refueling charge**: if car returned not full, charged at premium per-gallon rate

### 4.8 Cancellation Policies

- **Prepaid (Pay Now)**: Free cancellation up to 24–48 hours before pickup; after that, partial or no refund. Typical: 100% refund >24h, 50% 24-6h, 0% <6h or no-show.
- **Pay Later**: Generally free cancellation up to 48 hours or 24 hours before pickup.
- **Non-refundable rates**: Some deeply discounted rates are non-refundable from the moment of booking.

---

## 5. Entities

### Location
**Purpose:** Represents a physical depot/rental counter where vehicles can be picked up or dropped off.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| location_id | integer | PK, auto | — | Internal location identifier |
| location_code | string | 3-char alphanumeric | — | Supplier's location code (e.g., "LAS01") |
| name | string | Max 200 chars | — | Location name (e.g., "Las Vegas Airport") |
| address_line_1 | string | Max 100 chars | — | Street address |
| city | string | Max 50 chars | — | City |
| state_province | string | Max 50 chars, nullable | — | State or province |
| postal_code | string | Max 20 chars, nullable | — | Postal/ZIP code |
| country_code | string | ISO 3166-1 alpha-2 | — | Country code |
| latitude | float | -90 to 90 | — | Decimal latitude |
| longitude | float | -180 to 180 | — | Decimal longitude |
| location_type | string | enum: AIRPORT, CITY, RAIL_STATION, HOTEL | "CITY" | Type of location |
| airport_code | string | 3-letter IATA, nullable | — | Airport code if location_type=AIRPORT |
| vendor_code | string | FK to Vendor | — | Which vendor operates this location |
| opening_hours | string | Free-text | "09:00-17:00" | General opening hours description |
| is_active | boolean | — | true | Whether this location is currently in service |

### Vendor
**Purpose:** A car rental supplier/brand (Hertz, Avis, Enterprise, Sixt, etc.).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| vendor_code | string | 2-3 char code (PK) | — | IATA-like vendor code (e.g., "ZI" for Avis, "ZE" for Sixt) |
| name | string | Max 100 chars | — | Full vendor name |
| image_url | string | URL, nullable | — | Logo image URL |
| is_active | boolean | — | true | Whether vendor is currently bookable |

### VehicleClass
**Purpose:** A vehicle category defined by an ACRISS code, with standardized characteristics.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| acriss_code | string | 4-char uppercase (PK) | — | ACRISS classification code (e.g., "CFAR" = Compact, 4-5 Door, Auto, AC) |
| category | string | enum from ACRISS | — | First char: M, N, E, H, C, D, I, J, S, R, F, G, P, U, L, W, O, X |
| category_name | string | Max 50 chars | — | e.g., "Compact", "Intermediate", "Fullsize" |
| vehicle_type | string | enum from ACRISS | — | Second char: B, C, D, W, V, L, S, T, F, J, X, P, Q, Z, E, M, R, H, Y, N, G, K |
| type_name | string | Max 50 chars | — | e.g., "SUV", "Convertible", "Wagon/Estate" |
| transmission_drive | string | enum from ACRISS | — | Third char: M, N, C, A, B, D, Q, H, F |
| transmission_drive_name | string | Max 60 chars | — | e.g., "Manual 4WD", "Auto Unspecified Drive" |
| fuel_ac | string | enum from ACRISS | — | Fourth char: R, N, D, Q, H, I, E, C, L, S, A, B, M, F, V, Z, U, X |
| fuel_ac_name | string | Max 60 chars | — | e.g., "Petrol Air", "Diesel Air", "Electric", "Hybrid" |
| typical_passengers | integer | 1-15 | — | Maximum passenger count |
| typical_large_bags | integer | 0-6 | — | Large suitcase capacity |
| typical_small_bags | integer | 0-4 | — | Small suitcase capacity |
| min_doors | integer | 2-5 | — | Minimum number of doors |
| max_doors | integer | 2-5 | — | Maximum number of doors |
| is_elite | boolean | — | false | True if category is an "Elite" variant |

### InsuranceOption
**Purpose:** An insurance or damage waiver product that can be added to a rental.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| insurance_code | string | 5-char code (PK) | — | e.g., "CDW", "LDW", "SLI", "PAI", "SCDW", "TP" |
| name | string | Max 100 chars | — | Human-readable name |
| description | string | Max 500 chars | — | What it covers in detail |
| default_deductible | float | >= 0 | — | Standard excess/deductible amount in vendor's currency |
| zero_excess_deductible | float | >= 0, nullable | — | If Super/Zero Excess version exists, the reduced deductible |
| trip_rate | float | >= 0 | — | Cost per rental (not per day) |
| is_included_in_rate | boolean | — | false | Whether it's automatically included in the base rate |

### EquipmentExtra
**Purpose:** Optional physical equipment or service that can be added to a rental (child seat, GPS, ski rack, toll pass, etc.).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| equipment_code | string | 3-char code (PK) | — | ACRISS equipment code (e.g., "CSB", "NAV", "SKR", "TOL") |
| name | string | Max 100 chars | — | Descriptive name |
| description | string | Max 300 chars | — | Detailed description |
| daily_price | float | >= 0 | — | Cost per day or per rental |
| price_type | string | enum: PER_DAY, PER_RENTAL, FLAT | PER_DAY | How the price is charged |
| max_quantity_per_booking | integer | 1-10 | 1 | Maximum units of this extra that can be booked |

### RentalOffer
**Purpose:** A priced, bookable vehicle offer returned by search, containing vehicle, vendor, location, rate, and policy details.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| offer_id | string | UUID (PK) | — | Unique offer identifier |
| vehicle_class_code | string | FK to VehicleClass (acriss_code) | — | ACRISS code of the offered vehicle |
| vendor_code | string | FK to Vendor | — | Supplier providing this offer |
| pickup_location_id | integer | FK to Location | — | Pickup depot |
| dropoff_location_id | integer | FK to Location | — | Dropoff depot (can differ from pickup) |
| pickup_datetime | string | ISO 8601 | — | Scheduled pickup time |
| dropoff_datetime | string | ISO 8601 | — | Scheduled dropoff time |
| rental_days | integer | Min 1 | — | Computed rental duration in days (24h increments) |
| daily_rate | float | > 0 | — | Base daily rate (before discounts, in cents) |
| total_base_rate | float | >= 0 | — | Base rate × rental_days (in cents) |
| total_taxes_fees | float | >= 0 | — | All mandatory taxes, airport fees, surcharges (in cents) |
| total_inclusive | float | > 0 | — | Total payable including taxes/fees (in cents) |
| due_at_booking | float | >= 0 | — | Amount due at booking time (prepaid portion) |
| due_at_pickup | float | >= 0 | — | Amount due at counter (remaining) |
| currency | string | ISO 4217 | "USD" | Currency code |
| mileage_policy | string | — | "unlimited" | e.g., "unlimited", "100_miles_per_day" |
| mileage_extra_charge | float | >= 0, nullable | — | Cost per mile/km beyond included limit |
| mileage_extra_currency | string | ISO 4217, nullable | — | Currency for extra mileage charges |
| fuel_policy | string | enum: FULL_TO_FULL, FULL_TO_EMPTY, SAME_TO_SAME, PREPAID | FULL_TO_FULL | Fuel policy type |
| insurance_included | list of InsuranceOption codes | — | [{"CDW": {"deductible": 105000}}] | Insurance coverages included in base rate |
| insurance_supplemental | list of InsuranceOption | — | [] | Insurance coverages available as add-ons |
| available_extras | list of EquipmentExtra | — | [] | Optional equipment available for this offer |
| cancel_penalties | list of dict | — | [] | Cancellation penalty tiers [{hours_before_pickup: int, penalty_percent: float}] |
| strikethrough_total | float | nullable | — | Original total before discount for strikethrough display |
| is_recheck_required | boolean | — | false | Whether check_rate must be called before booking |
| offer_token | string | Max 200 chars | — | Opaque token from search, required for booking |
| expires_at | string | ISO 8601 | — | Offer validity deadline |

### Driver
**Purpose:** A person who will drive the rental vehicle (primary or additional).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| driver_id | string | UUID (PK) | — | Unique driver identifier |
| first_name | string | Max 50 chars | — | Given name |
| last_name | string | Max 50 chars | — | Surname |
| date_of_birth | string | YYYY-MM-DD | — | Date of birth (for age verification and surcharge calc) |
| age | integer | Computed | — | Age at time of rental (computed from DOB) |
| driver_license_number | string | Max 30 chars | — | Driver's license number |
| driver_license_country | string | ISO 3166-1 alpha-2 | — | Issuing country |
| email | string | Email, nullable | — | Contact email |
| phone | string | Max 20 chars, nullable | — | Contact phone |
| is_primary | boolean | — | false | Whether this is the primary driver |
| loyalty_member_id | string | Max 30 chars, nullable | — | Vendor loyalty program membership |

### Booking
**Purpose:** A confirmed rental car reservation.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| booking_id | string | UUID (PK) | — | Unique booking identifier |
| booking_reference | string | 8-char alphanumeric | — | Human-readable locator code |
| status | string | enum | RESERVED | RESERVED, CONFIRMED, ACTIVE, COMPLETED, CANCELLED, NO_SHOW |
| offer_id | string | FK to RentalOffer | — | The original offer that was booked |
| offer_token | string | — | — | Token used at booking |
| vendor_code | string | FK to Vendor | — | Rental supplier |
| pickup_location_id | integer | FK to Location | — | Pickup depot |
| dropoff_location_id | integer | FK to Location | — | Dropoff depot |
| pickup_datetime | string | ISO 8601 | — | Confirmed pickup time |
| dropoff_datetime | string | ISO 8601 | — | Confirmed dropoff time |
| primary_driver_id | string | FK to Driver | — | Primary renter |
| additional_driver_ids | list of string | FK to Driver, max 2 | [] | Additional authorized drivers |
| insurance_selections | list of dict | — | [] | Insurance options selected: [{code, price}] |
| equipment_selections | list of dict | — | [] | Equipment added: [{code, quantity, price}] |
| flight_details | dict, nullable | — | — | {airline_code, flight_number} for arrivals |
| total_base_rate | float | >= 0 | — | Base rate portion |
| total_insurance | float | >= 0 | — | Insurance add-ons total |
| total_equipment | float | >= 0 | — | Equipment extras total |
| total_taxes_fees | float | >= 0 | — | Taxes and mandatory fees |
| total_gross | float | > 0 | — | Grand total payable |
| amount_paid | float | >= 0 | — | Amount already paid |
| amount_due_at_pickup | float | >= 0 | — | Remaining balance due at counter |
| currency | string | ISO 4217 | "USD" | Currency |
| payment_method | string | enum: PREPAID, PAY_LATER | PAY_LATER | Payment timing |
| security_deposit_hold | float | >= 0 | — | Credit card authorization amount (in cents) |
| vendor_confirmation_id | string | Max 30 chars, nullable | — | Supplier's own confirmation number |
| affiliate_reference_id | string | Max 50 chars, nullable | — | External reference from booking partner |
| created_at | string | ISO 8601 | — | Booking creation timestamp |
| modified_at | string | ISO 8601, nullable | — | Last modification timestamp |

### CancellationQuote
**Purpose:** A preview of fees and refund for a cancellation.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| quote_id | string | UUID (PK) | — | Unique quote identifier |
| booking_id | string | FK to Booking | — | The booking to cancel |
| cancellation_fee | float | >= 0 | — | Total penalty charged |
| refund_amount | float | >= 0 | — | Amount to be refunded |
| total_paid | float | > 0 | — | Original amount paid |
| penalty_tier_applied | string | — | — | Which penalty tier was used (e.g., ">48h", "24-48h", "<24h") |
| policy_summary | string | Max 500 chars | — | Human-readable explanation |
| expires_at | string | ISO 8601 | — | Quote validity deadline (15 min) |

---

## 6. Tools

### search_vehicles
Search for available rental vehicles at a location for given dates.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| pickup_location | string | required | Location code (airport IATA, city code, or location_id) |
| dropoff_location | string | same as pickup | Dropoff location (for one-way rentals) |
| pickup_datetime | string (ISO 8601) | required | Pickup date and time |
| dropoff_datetime | string (ISO 8601) | required | Dropoff date and time |
| driver_age | integer | 30 | Age of primary driver (used for surcharge calculation) |
| vendor_codes | list of string | null | Filter to specific vendors (max 5) |
| acriss_category | string | null | Filter by vehicle category (first ACRISS char, e.g., "C", "I", "F") |
| vehicle_type | string | null | Filter by body type (second ACRISS char, e.g., "F" for SUV, "D" for sedan) |
| min_passengers | integer | null | Minimum passenger capacity |
| fuel_policy | string | null | Filter by fuel policy (FULL_TO_FULL, etc.) |
| mileage_policy | string | null | Filter by mileage (unlimited, limited) |
| max_daily_rate | integer (cents) | null | Maximum daily rate filter |
| currency | string | "USD" | Currency for pricing |
| max_results | integer | 50 | Max offers to return (1-200) |

**Behavior:**
1. Validate location codes, future dates, and time ordering (pickup < dropoff).
2. Compute rental days as ceil((dropoff - pickup) / 24h).
3. Find matching vehicles: filter by location availability, vendor, vehicle class criteria.
4. Calculate pricing: daily_rate × days, apply length-of-stay discounts if applicable (e.g., 10% off for 7+ days).
5. Apply driver_age surcharge: if age < 25, add young driver fee ($20-30/day).
6. Simulate ±3% price fluctuation with 15% probability (real API behavior).
7. Determine included insurance (CDW with standard deductible).
8. Compile up to max_results RentalOffer objects sorted by total_inclusive ascending.
9. Attach available extras and supplemental insurance options per offer.
10. Set expires_at = now + 30 minutes.

**Returns:** List of RentalOffer objects.

**Errors:** INVALID_LOCATION, DATES_IN_PAST, DROPOFF_BEFORE_PICKUP, RENTAL_TOO_LONG (>90 days), DRIVER_AGE_TOO_YOUNG (<18), DRIVER_AGE_TOO_OLD (>99), VENDOR_NOT_FOUND, NO_VEHICLES_AVAILABLE.

### get_vehicle_details
Get full details and policies for a specific offer.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| offer_id | string (UUID) | required | Offer from search_vehicles |

**Behavior:**
1. Fetch the full offer including all policies (fuel, mileage, deposit, cancellation, insurance breakdown).
2. Return enriched data: location hours of operation, all available optional extras with prices, all supplemental insurance options, detailed cancellation penalty tiers, security deposit amount required, accepted payment methods, any geographical restrictions.

**Returns:** Full detail view of RentalOffer with all policy sections populated.

**Errors:** OFFER_NOT_FOUND, OFFER_EXPIRED.

### check_rate
Re-validate pricing and availability before booking. Mandatory if is_recheck_required is true.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| offer_id | string (UUID) | required | Offer to re-check |

**Behavior:**
1. Re-validate inventory/availability with vendor (simulated: 10% chance of sellout).
2. Recalculate price with ±5% fluctuation (15% probability).
3. Update expiry timestamp.
4. Return refreshed offer.

**Returns:** Updated RentalOffer.

**Errors:** OFFER_NOT_FOUND, OFFER_SOLD_OUT, OFFER_EXPIRED.

### create_booking
Reserve the vehicle and create a confirmed booking.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| offer_id | string (UUID) | required | Valid, non-expired offer |
| primary_driver | dict (Driver fields) | required | Primary renter details (first_name, last_name, date_of_birth, driver_license_number, driver_license_country, email, phone) |
| additional_drivers | list of dict | [] | Additional driver details (same fields; max 2) |
| insurance_selections | list of string (codes) | [] | Selected supplemental insurance codes |
| equipment_selections | list of dict | [] | Selected extras: [{equipment_code, quantity}] |
| flight_details | dict | null | {airline_code: string, flight_number: string} for arrival information |
| loyalty_member_id | string | null | Vendor loyalty program ID |
| affiliate_reference_id | string | null | External booking reference (max 50 chars) |
| payment_type | string | "PAY_LATER" | PREPAID or PAY_LATER |
| tolerance | float | 2.0 | Acceptable price increase % (0.0-10.0) |

**Behavior:**
1. Validate offer is not expired.
2. Check rate: if price changed > tolerance%, fail with PRICE_CHANGED.
3. Validate driver age: if age < 21 (or < 25 for premium/luxury categories), fail or apply surcharge. If age < 18, fail.
4. Validate additional drivers meet age requirements (25+ or 21+ with surcharge).
5. Validate equipment availability and quantity limits.
6. Compute total: base + insurance selections + equipment + young driver fee + any one-way drop fee.
7. Compute security deposit amount (based on vehicle category: compact=$200, luxury=$1000+).
8. Generate booking_reference (8-char alphanumeric).
9. Reduce virtual inventory (decrement available count for this vehicle class at location).
10. Create Booking with status RESERVED.
11. Set amount_paid = due_at_booking if PREPAID, else 0.

**Returns:** Booking object with booking_reference.

**Errors:** OFFER_NOT_FOUND, OFFER_EXPIRED, PRICE_CHANGED, DRIVER_AGE_TOO_YOUNG, DRIVER_LICENSE_INVALID, ADDITIONAL_DRIVER_AGE_TOO_YOUNG, ADDITIONAL_DRIVERS_EXCEEDED, EQUIPMENT_NOT_AVAILABLE, EQUIPMENT_QUANTITY_EXCEEDED, INVALID_INSURANCE_SELECTION, VENDOR_REJECTED.

### get_booking
Retrieve full booking details.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| booking_reference | string | required | Booking reference code or booking UUID |

**Behavior:**
1. Look up booking by reference or UUID.
2. Return full booking with all details, primary driver, additional drivers, equipment, insurance, vendor confirmation.

**Returns:** Full Booking object.

**Errors:** BOOKING_NOT_FOUND.

### list_bookings
List bookings with optional filters.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| status | string | null | Filter by status (RESERVED, CONFIRMED, ACTIVE, COMPLETED, CANCELLED) |
| vendor_code | string | null | Filter by vendor |
| pickup_location | string | null | Filter by pickup location code |
| pickup_date_from | string (YYYY-MM-DD) | null | Min pickup date |
| pickup_date_to | string (YYYY-MM-DD) | null | Max pickup date |
| date_from | string (YYYY-MM-DD) | null | Created after this date |
| date_to | string (YYYY-MM-DD) | null | Created before this date |
| from | integer | 1 | Pagination start |
| to | integer | 20 | Pagination end (max 100) |

**Returns:** Paginated list of Booking summaries.

### modify_booking
Modify a booking (dates, location, equipment, insurance). Cannot change driver.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| booking_reference | string | required | Booking to modify |
| mode | string | "SIMULATION" | SIMULATION or UPDATE |
| changes | dict | required | Fields to change: {pickup_datetime?, dropoff_datetime?, pickup_location?, dropoff_location?, insurance_selections?, equipment_selections?} |

**Behavior:**
1. Validate booking exists and is in RESERVED or CONFIRMED status.
2. Validate modification is at least 24h before pickup.
3. SIMULATION: compute price difference without applying.
4. UPDATE: re-price with new parameters, apply any price difference charges/refunds, update booking.
5. Time changes that reduce rental may trigger partial cancellation penalties.
6. Location changes that become one-way may add drop fee.

**Returns:** Modified Booking (in UPDATE mode) or price difference summary (in SIMULATION mode).

**Errors:** BOOKING_NOT_FOUND, BOOKING_NOT_MODIFIABLE (ACTIVE or CANCELLED), MODIFICATION_TOO_LATE (<24h to pickup), INVALID_CHANGES.

### cancel_booking
Cancel a booking and process refund.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| booking_reference | string | required | Booking to cancel |
| mode | string | "SIMULATION" | SIMULATION or CANCELLATION |
| confirm | boolean | false | Must be true for CANCELLATION mode |

**Behavior:**
1. Look up booking.
2. Calculate penalty based on cancellation policy tiers using time until pickup:
   - >48h before pickup: 0% penalty (free cancellation)
   - 24-48h: 50% penalty
   - <24h: 100% penalty (or 50% for pay-at-counter non-prepad)
   - After pickup (no-show): 100% penalty
   - Prepaid non-refundable rates: 100% from booking time.
3. SIMULATION: return CancellationQuote without applying.
4. CANCELLATION: update status to CANCELLED, release inventory, record cancellation fee, compute refund, return final summary.

**Returns:** CancellationQuote (SIMULATION) or final CancellationQuote with refund processed (CANCELLATION).

**Errors:** BOOKING_NOT_FOUND, BOOKING_ALREADY_CANCELLED, BOOKING_ALREADY_COMPLETED, CONFIRMATION_REQUIRED.

### get_supplier_confirmation
Retrieve the vendor's confirmation number (simulated async).

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| booking_reference | string | required | Booking UUID or reference |

**Behavior:**
1. If vendor_confirmation_id already populated, return it.
2. If not, simulate async confirmation (1-30 sec delay modeled as a status check).
3. Return confirmation status (PENDING, CONFIRMED, or FAILED).

**Returns:** {booking_reference, vendor_confirmation_id (nullable), status}.

---

## 7. Complexity Design

### Resource Lifecycle

**Vehicle inventory lifecycle:**
```
AVAILABLE (pre-search)
  → included in search results as RentalOffer
  → offer expires (30 min) → AVAILABLE again
  → checked + booked → inventory decremented
  → booking CANCELLED → inventory restored
```

**Booking lifecycle:**
```
RESERVED (after create_booking, before pickup)
  → (payment processed if PREPAID)
  → CONFIRMED (vendor confirms, async)
  → ACTIVE (pickup time passed, car is rented)
  → COMPLETED (car returned)
  → CANCELLED (at any pre-ACTIVE stage via cancel_booking)
  → NO_SHOW (pickup time passed without action)
```

**State restrictions:**
- RESERVED → can modify, cancel, or await CONFIRMED
- CONFIRMED → can modify (dates/extras), cancel, or transition to ACTIVE after pickup time
- ACTIVE → cannot modify; can only complete or report incident (out of scope)
- CANCELLED → terminal state
- COMPLETED → terminal state

### Rules (Realistic Scenarios)

**R1 — Young Driver Surcharge Rule:**
When the primary driver's age is between 21 and 24 (inclusive), a young driver surcharge of $27/day (in USD) must be added to the daily rate. When age is 18-20, rental is restricted to economy/compact categories only, with a surcharge of $35/day. Drivers under 18 cannot rent any vehicle. Premium, Luxury, and Elite vehicles require driver age ≥ 25 with no surcharge; if age < 25, those categories are unavailable.

**R2 — Additional Driver Restrictions:**
A maximum of two additional drivers may be added per booking. Each additional driver under 25 incurs a young driver surcharge of $15/day. Spouse of the primary driver is free of additional-driver fee if added at the counter (but must still meet age requirements). Additional drivers must present a valid driver's license and be physically present at pickup.

**R3 — One-Way Drop Fee:**
When the dropoff location differs from the pickup location, a one-way drop fee is charged. This fee varies by distance tier: same city zone = $0 (e.g., two airport locations in same metro area), different city same region = $50 flat, different region = $150 flat, or mileage-based ($0.50/mile if distance > 200 miles). The fee is added to due_at_pickup and is non-refundable even on cancellation.

**R4 — Fuel Policy Enforcement:**
If the fuel policy is FULL_TO_FULL and the returned fuel level is less than full, a refueling charge applies at $8.00/gallon (premium rate vs. market). For FULL_TO_EMPTY, the prepaid fuel credit is non-refundable if the car is returned with less than 1/4 tank, but a small refund may apply if returned with more than 1/4 tank. SAME_TO_SAME policy expects the tank at the marked level; a $35 service fee plus refueling costs apply if below that level.

**R5 — Cancellation Tier Progression:**
- Cancellation more than 48 hours before pickup: 100% refund (free cancellation), no penalty.
- Cancellation between 24 and 48 hours before pickup: 50% penalty on total gross.
- Cancellation less than 24 hours before pickup: 100% penalty (no refund).
- After scheduled pickup time (no-show): 100% penalty, status set to NO_SHOW.
- Non-refundable ("Pay Now") rate: 100% penalty from moment of booking; no refund under any circumstance.
- Insurance add-ons: 100% refundable if cancelled before pickup (even on non-refundable rates).

**R6 — Maximum Rental Duration:**
Rental duration (pickup to dropoff) cannot exceed 90 consecutive days. Minimum rental duration is 24 hours (1 rental day). Some suppliers may enforce a 3-day minimum on certain vehicle categories (luxury, elite, specialty) or during peak seasons.

**R7 — Security Deposit Tiering:**
The security deposit (credit card hold) depends on vehicle category: Economy/Compact = $200, Intermediate/Standard = $300, Fullsize = $400, Premium = $500, Luxury/Elite = $1,000, Oversize/Special = $1,500. If the driver is under 25, the deposit is doubled. This amount is authorized on the renter's credit card and released upon safe return.

**R8 — Late Return Penalty:**
If the vehicle is returned more than 30 minutes late but less than 90 minutes late, an additional half-day rental charge applies. If 90+ minutes late, a full additional day is charged plus a $12 late-processing fee. Returns beyond 24 hours late may be treated as a new rental if inventory permits.

### Dependencies

**D1 — Offer Validity Check:**
`create_booking` must verify that the RentalOffer's `expires_at` is in the future. If expired, the booking is rejected with OFFER_EXPIRED. The caller must re-run `search_vehicles` to obtain a fresh offer.

**D2 — Price Recheck with Tolerance:**
Before `create_booking` finalizes, the system re-prices the offer using current rates. If the recalculated total exceeds the original `total_inclusive` by more than the specified tolerance percentage (default 2.0%), the booking fails with PRICE_CHANGED. The caller must accept the new price via `check_rate` or choose a different offer.

**D3 — Age-Gated Vehicle Access:**
`create_booking` must validate that the primary driver's age meets the minimum for the selected vehicle category. Luxury, Premium, and some Elite categories require age ≥ 25. If a 22-year-old books a Luxury vehicle, the booking is rejected with DRIVER_AGE_TOO_YOUNG for that category.

**D4 — Prepaid Payment Requirement:**
If the offer's payment type is PREPAID, `create_booking` requires the total `due_at_booking` to be paid upfront (simulated as a payment processing step). If payment fails, the booking is not created. If PAY_LATER, no upfront payment is collected.

**D5 — Insurance Dependency:**
CDW (Collision Damage Waiver) is always included in the base rate. If a driver selects SCDW (Super CDW) as supplemental, the original CDW deductible is reduced to zero. If the driver is under 25, they can only select CDW (SCDW not available). This is validated in `create_booking`.

**D6 — Vendor Confirmation (Async):**
After `create_booking` returns a Booking, the vendor confirmation may arrive asynchronously. The booking starts in RESERVED status and transitions to CONFIRMED only when `get_supplier_confirmation` returns a confirmation ID. Until then, the booking cannot be modified (but can be cancelled).

### Constraints

**C1 — Vehicle Inventory Limit:**
Each vehicle class at each location has a finite allotment (e.g., 5 units). Each booking decrements this allotment. When a booking is cancelled (pre-pickup), the allotment is restored. When allotment reaches 0, no further RentalOffers for that class at that location are returned by `search_vehicles`. This models real-world fleet limitations.

**C2 — Driver Age Range:**
Driver age must be 18-99. Ages 18-20 can only rent Economy (E, H) or Compact (C, D) categories. Ages 21-24 can rent up to Fullsize (F, G). Ages 25+ have no category restrictions. These are hard constraints enforced in both search (filtering) and booking (validation).

**C3 — Maximum Additional Drivers:**
A booking can have at most 2 additional drivers beyond the primary driver. This aligns with real-world supplier policies (Hertz, Avis, Enterprise all cap at 2).

**C4 — Equipment Quantity Limits:**
Child seats (any type): max 2 per booking. Navigation systems: max 1 per booking. Ski/snowboard racks: max 1 per booking. Wi-Fi: max 1 per booking. These limits prevent impossible equipment configurations.

**C5 — Offer Expiry:**
All RentalOffer objects expire 30 minutes after creation. Expired offers cannot be used in `create_booking`, `check_rate`, or `get_vehicle_details`. The agent must re-search.

**C6 — Search Result Limit:**
`search_vehicles` returns at most 200 offers per request (matching the real Expedia Car API limit). Pagination is not supported; the agent must refine filters to access different inventory.

**C7 — Modification Window:**
A booking can only be modified if the current time is at least 24 hours before the scheduled pickup time. This prevents last-minute changes that the vendor cannot process.

**C8 — Cancellation Quote Expiry:**
`CancellationQuote` objects expire 15 minutes after creation. The cancellation must be confirmed within that window or the quote must be regenerated.

**C9 — Price Fluctuation Simulation:**
To model real-world dynamic pricing:
- `search_vehicles` has 15% probability of applying ±3% fluctuation to the total.
- `check_rate` has 15% probability of applying ±5% fluctuation.
- `create_booking` re-prices based on current (simulated) rates; if > tolerance%, fails.
- These fluctuations simulate the reality of GDS live pricing vs. cached pricing.

**C10 — Cross-Border Restrictions:**
Some rental agreements do not permit taking vehicles across certain borders. If specified in the vehicle's rules, a CBF (Cross Border Fee Pass) extra must be purchased at booking to enable cross-border travel. This is validated at booking time if an equipment_selection includes CBF for a restricted route.

---

## 8. Reference Data

### 8.1 Vendors (10)

| Code | Name |
|---|---|
| ZI | Avis |
| ZE | Sixt |
| ZR | Hertz |
| ZN | Enterprise |
| ZL | National |
| ZC | Alamo |
| ZB | Budget |
| ZD | Dollar |
| ZT | Thrifty |
| ZE | Europcar |

### 8.2 Vehicle Classes — ACRISS Codes (20)

| Code | Category | Type | Trans | Fuel | Pass. | Bags (Lg/Sm) | Example Vehicle |
|---|---|---|---|---|---|---|---|
| ECMR | Economy | 2/4 Door | Manual | AC | 4 | 1/2 | Fiat Panda |
| EDAR | Economy | 4-5 Door | Auto | AC | 5 | 2/2 | Toyota Yaris |
| CCMR | Compact | 2/4 Door | Manual | AC | 4 | 2/2 | Ford Focus |
| CDAR | Compact | 4-5 Door | Auto | AC | 5 | 2/2 | Volkswagen Golf |
| IDAR | Intermediate | 4-5 Door | Auto | AC | 5 | 2/3 | Toyota Corolla |
| SDAR | Standard | 4-5 Door | Auto | AC | 5 | 2/3 | Hyundai Sonata |
| FDAR | Fullsize | 4-5 Door | Auto | AC | 5 | 3/3 | Toyota Camry |
| PDAR | Premium | 4-5 Door | Auto | AC | 5 | 3/3 | BMW 3 Series |
| LDAR | Luxury | 4-5 Door | Auto | AC | 5 | 3/3 | Mercedes-Benz E-Class |
| CFAR | Compact | SUV | Auto | AC | 5 | 2/2 | Nissan Kicks |
| IFAR | Intermediate | SUV | Auto | AC | 5 | 2/3 | Nissan Rogue |
| SFAR | Standard | SUV | Auto | AC | 5 | 3/3 | Ford Escape |
| FFAR | Fullsize | SUV | Auto | AC | 5-7 | 3/3 | Toyota Highlander |
| PFAR | Premium | SUV | Auto | AC | 5-7 | 3/3 | BMW X5 |
| SSAR | Standard | Sport | Auto | AC | 4 | 1/1 | Ford Mustang |
| STAR | Standard | Convertible | Auto | AC | 4 | 1/1 | Mazda MX-5 Miata |
| IVAR | — | Passenger Van | Auto | AC | 6+ | 3/4 | Dodge Grand Caravan |
| FVAR | — | Passenger Van | Auto | AC | 7+ | 4/4 | Ford Transit |
| XPAR | Special | Pickup (2dr) | Auto | AC | 4 | 2/1 | Ford F-150 |
| EDAR | Economy | 4-5 Door | Auto | Electric | 5 | 2/2 | Nissan Leaf |

*(Note: EDAR appears twice — once for petrol and once for electric, distinguished by the 4th ACRISS char. The electric variant would be EDAE or EDAC.)*

Let me correct: For electric, the 4th char is E or C. So electric economy auto: `EDAE`.

### 8.3 Locations (10)

| Code | Name | City | Country | Type | Airport |
|---|---|---|---|---|---|
| LAS01 | Las Vegas Airport | Las Vegas | US | AIRPORT | LAS |
| LAX01 | Los Angeles Airport | Los Angeles | US | AIRPORT | LAX |
| SFO01 | San Francisco Airport | San Francisco | US | AIRPORT | SFO |
| JFK01 | JFK Airport | New York | US | AIRPORT | JFK |
| MIA01 | Miami Airport | Miami | US | AIRPORT | MIA |
| ORL01 | Orlando Airport | Orlando | US | AIRPORT | MCO |
| CHI01 | Chicago O'Hare Airport | Chicago | US | AIRPORT | ORD |
| DTT01 | Detroit Metro Airport | Detroit | US | AIRPORT | DTW |
| LON01 | London Heathrow Airport | London | GB | AIRPORT | LHR |
| CDG01 | Paris Charles de Gaulle | Paris | FR | AIRPORT | CDG |

### 8.4 Insurance Options (8)

| Code | Name | Deductible | Trip Rate (USD) | Included? |
|---|---|---|---|---|
| CDW | Collision Damage Waiver | $1,050 | $0.00 | yes (base) |
| LDW | Loss Damage Waiver | $0 | $25.00 | no |
| SCDW | Super Collision Damage Waiver ($0 deductible) | $0 | $128.40 | no |
| SLI | Supplemental Liability Insurance | $34,000 limit | $0.00 | no |
| PAI | Personal Accident Insurance | $0 | $62.93 | no |
| TP | Theft Protection | $950 | $25.17 | no |
| RSP | Roadside Service Plan | $0 | $62.77 | no |
| TPP | Total Protection Plus | $0 | $138.50 | no |

### 8.5 Equipment Extras (12)

| Code | Name | Price Type | Price | Max Qty |
|---|---|---|---|---|
| ADD | Additional Driver | PER_DAY | $1,500 (cents) | 2 |
| NAV | Navigation System (handheld) | PER_DAY | $1,200 | 1 |
| CSB | Child Seat (9-18 kg) | PER_DAY | $1,300 | 2 |
| CSI | Child Seat (infant, 0-13 kg) | PER_DAY | $1,300 | 2 |
| CST | Child Seat (booster, 15-30 kg) | PER_DAY | $1,100 | 2 |
| SKR | Ski Rack | PER_DAY | $700 | 1 |
| SBR | Snow Board Rack | PER_DAY | $700 | 1 |
| TOL | Toll Pass | PER_DAY | $500 | 1 |
| WIF | Wi-Fi Hotspot | PER_DAY | $1,200 | 1 |
| CSR | Satellite Radio | PER_DAY | $400 | 1 |
| CBF | Cross Border Fee Pass | FLAT | $5,000 | 1 |
| SNP | Snow Pack (Tyres + Chains) | PER_RENTAL | $7,500 | 1 |

### 8.6 Cancellation Policy Tiers (by booking payment type)

**Prepaid (Pay Now) bookings:**
| Condition | Penalty |
|---|---|
| > 48 hours before pickup | 0% (full refund) |
| 24-48 hours before pickup | 50% |
| < 24 hours before pickup | 100% |
| No-show | 100% |
| Non-refundable rate | 100% always |

**Pay Later bookings:**
| Condition | Penalty |
|---|---|
| > 48 hours before pickup | 0% (no charge) |
| 24-48 hours before pickup | $50 flat fee |
| < 24 hours before pickup | 100% of first day's rate |
| No-show | 100% of first day's rate |

---

## 9. Sources

| Source | URL | Contribution |
|---|---|---|
| Expedia Group Rapid Car API — Overview, Shopping, Booking, Manage Booking | https://developers.expediagroup.com/rapid/cars | Core API flow: search → details → payment → booking → manage → cancel. Price breakdown structure, cancel_penalties, insurance fields, optional_extras, affiliate_reference_id, payment_token, primary driver schema, flight_details, loyalty_member_id. |
| Booking.com Car Rentals API — Overview | https://developers.booking.com/demand/docs/cars/overview | Search, look, and book flow. Availability checks, terms & conditions, order retrieval. Depot coordinates, supplier info, structured legal T&Cs. |
| AltexSoft — Car Rental APIs Integrations | https://www.altexsoft.com/blog/car-rental-apis-integrations-with-gdss-otas-and-tech-providers/ | Market overview of GDS (Sabre, Amadeus, Travelport), tech providers (CarTrawler, Smartcar), OTAs (Skyscanner, Priceline, DiscoverCars), direct suppliers (Hertz, Avis, Sixt, Europcar). Industry trends (carsharing, green vehicles). |
| ACRISS Car Classification System | https://www.acriss.org/car-codes/ | Full 4-character code breakdown: category (size/class), type (body style), transmission/drive, fuel type/AC. Elite categories, passenger van coding. Foundation for VehicleClass entity. |
| ACRISS Expanded Matrix | https://www.acriss.org/car-codes/expanded-matrix/ | Complete matrix of all valid codes per character position. Algorithm, pseudo-codes, selling guides. |
| ACRISS Optional Extras and Special Equipment | https://www.acriss.org/travel-industry/special-equipment/ | Standard ACRISS codes for child seats (CSB, CSI, CST), GPS (NAV, NVS), ski racks (SKR), toll passes (TOL), additional drivers (ADD), cross-border fees (CBF), Wi-Fi (WIF), etc. Used for EquipmentExtra entity. |
| ACRISS Coverages & Insurances | https://www.acriss.org/car-rental/coverages-and-insurances/ | CDW, LDW, SLI, PAI definitions, deductibles, and standard coverage descriptions. |
| Travelport Universal API — Vehicle Shopping and Booking | https://support.travelport.com/webhelp/uapi/Content/Vehicle/Vehicle_Shopping_and_Booking.htm | Vehicle search, matrix, details, rules, booking workflow. Modifiers, location types, participation levels. |
| Travelport Universal API — Creating Vehicle Bookings | https://support.travelport.com/webhelp/uapi/Content/Vehicle/Vehicle_Booking/Creating_Vehicle_Bookings.htm | Required booking data: BookingTraveler, VehicleDateLocation, LoyaltyCard, Vehicle details. Rate variance (MandatoryRateMatch, RateVariance), PayNow/PayLater, guarantee/credit card, age surcharge (DriverInfo @Age), one-way drop charge (DropOffCharge). |
| Avis Driver Age Requirements | https://www.avis.com/en/help/usa-faqs/age-requirements | Minimum age 21 (25+ no surcharge), underage surcharge $27/day for 21-24. Real-world age constraint data. |
| Enterprise Additional Driver Policy | https://www.enterprise.com/en/car-rental-faqs/us-general/additional-driver.html | Additional driver policies, max 2 additional drivers, age requirements. |
| Enterprise One-Way Drop Policy | https://www.enterprise.com/en/car-rental-faqs/us-general/car-rental-drop-charge.html | One-way rental drop fee explanation and typical costs. |
| Enterprise Security Deposit | https://www.enterprise.com/en/car-rental-faqs/us-deposits-and-payments/how-much-is-a-rental-car-deposit.html | Security deposit policies — typical $200-$500 hold for standard cars. |
| Car Rental Fuel Policies Guide | https://www.carrentalgateway.com/glossary/fuel-policy/ | Full-to-Full, Full-to-Empty, Same-to-Same, Prepaid fuel policy definitions. |
| Enterprise Cancellation Policy | https://www.enterprise.com/en/car-rental-faqs/us-reservations/change-cancel-reservation.html | Cancellation timing: >24h full refund, <24h prepaid penalty. No-show 100% charge. |
| Car Rental Late Return Fee | https://images.hertz.com/pdfs/ChargesExplained.pdf | Late return penalties: 30-min grace period, extra half-day at 30-90 min, full day at 90+ min, $12 late-processing fee. |