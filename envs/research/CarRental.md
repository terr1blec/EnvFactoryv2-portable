# 1. Existing-Environment Analysis

The travel domain currently has two environments:

| Environment | Core Function | Coverage |
|---|---|---|
| **FlightHub** | Flight search, pricing, ancillaries, booking, ticketing, cancellation (Amadeus GDS). | Full lifecycle — search → price → book → ticket → cancel/manage. |
| **HotelBooking** | Hotel search by destination, rate-check, booking, voucher, cancellation (B2B hotel workflow). | Full lifecycle — search rates → check → book → modify/cancel → voucher. |

**Gaps identified:**

1. **Natural Third Pillar — Car Rental.** Flights + Hotels + Cars is the classic travel triad. Every major GDS (Amadeus, Travelport/Sabre) offers a car rental vertical alongside air and hotel. There is no car rental environment yet.

2. **Counterparts missing.** Both existing systems are search-and-book. Neither covers post-rental lifecycle items like pickup/dropoff logistics, fuel policy, mileage, insurance/waivers, additional drivers, young-driver surcharges, equipment extras (GPS, child seats), or cross-border restrictions — all core to car rental.

3. **Adjacent systems missing.** No ground transportation (trains, buses, transfers), no travel insurance, no activities/tours. Car rental is the most natural adjacency since it shares the same booking pattern (date/location/availability → offer → price → booking → cancellation) and the same distribution channels (GDSs).

4. **Complexity gap.** Car rental offers a *different* kind of complexity from flights and hotels — fewer price components but more *policy-driven* rules: age brackets with surcharges, fuel policies, mileage limits, insurance coverage tiers, one-way rental fees, equipment availability constraints, and credit card guarantee requirements.

# 2. Proposed Research Directions

## Direction A: CarRental — A GDS-inspired car rental booking platform
- **Domain:** travel
- **What it does:** Search for rental vehicles by location and dates, view detailed pricing with coverage options and equipment, create bookings with driver details and payment guarantee, manage reservations (retrieve, modify, add drivers/equipment, cancel).
- **Why valuable:** The natural third pillar after flights and hotels. Every major GDS (Amadeus Car Enterprise, Travelport Vehicle, Sabre Cars) has a car rental API. It introduces a different complexity model — policy-driven rules (age, fuel, mileage, insurance) rather than itinerary-driven complexity. It also integrates naturally with FlightHub (flight number + car pickup).

## Direction B: TravelInsurance — Ancillary insurance products for trip protection
- **Domain:** travel / finance
- **What it does:** Search for insurance policies covering trip cancellation, medical, baggage, and flight delays. Quote, bind, and manage policies.
- **Why valuable:** A natural add-on sold alongside flights and hotels; introduces actuarial complexity (risk scoring, coverage tiers, exclusion handling, claims).

## Direction C: RailBooking — Train ticket booking across operators
- **Domain:** travel
- **What it does:** Search train schedules between stations, book tickets with seat selection, manage reservations.
- **Why valuable:** Ground transportation adjacency with different pricing (dynamic vs fixed), class-of-service, and station geography.

## COMMITTED DIRECTION: CarRental

Car rental is chosen because:
- It is the most obvious counterpart — the third pillar after flights and hotels.
- It has well-documented GDS API specifications (Amadeus, Travelport, Sabre, Booking.com Demand API, Duffel, Expedia Rapid) that provide a real-world foundation.
- It introduces a fresh complexity model centered on *policy rules* (age, fuel, mileage, insurance) rather than the itinerary-segment model of flights or the room-rate model of hotels.
- It can wire into the existing travel ecosystem (airport codes, dates, travelers) without needing a new domain.

# 3. Overview

**CarRental** models a GDS-powered car rental booking platform. The core flow is:

1. **Search** for available vehicles by pickup/dropoff location (airport or city), pickup/return dates, driver age, and optional filters (car category, supplier, transmission).
2. **View details** on a specific offer — see pricing breakdown, included/excluded coverage (CDW/LDW/theft protection), fuel policy, mileage allowance, available equipment extras, and cancellation rules.
3. **Check availability** — re-price the offer in real time (pricing may change between search and booking).
4. **Book** — provide driver details, select coverage level, add equipment/additional drivers, provide a credit card for guarantee, and confirm. Returns a booking with a confirmation number.
5. **Manage** — retrieve, modify (change pickup location, add extras), or cancel the booking with applicable penalties.

**Core resources and their relationships:**
- A **Supplier** (rental company like Hertz, Avis, Enterprise) operates many **RentalLocations**.
- Each location has a **Fleet** of **Vehicle** types classified by **ACRISS** code (e.g., CDAR = Compact, 4-door, Automatic, Air-con).
- A **VehicleOffer** is a search result combining a vehicle, a time period, a supplier rate, and policy terms.
- A **RentalBooking** is the confirmed reservation tying a vehicle, driver(s), coverage, equipment, and payment together.

# 4. Research Findings

## GDS Car Rental APIs (Primary Authority Sources)

### Travelport Universal API — Vehicle Module
- **VehicleSearchAvailabilityReq/Res**: Search by pickup/dropoff location codes (IATA airport or city), pickup/return dates+times. Returns up to 10 availability options with status (Available / Call / Closed). Supports modifiers: car type, features, vendor, preferred currency, corporate discount numbers.
- **VehicleRulesReq/Res**: Get detailed rental terms for a specific vehicle/rate — mileage policy, fuel policy, deposit, insurance included, cross-border restrictions, driver requirements.
- **VehicleCreateReservationReq/Res**: Book the vehicle. Requires BookingTraveler, VehicleDateLocation, Vehicle details (supplier code, class, transmission), rate tokens (InventoryToken, RateToken). Supports: loyalty cards, guarantee (credit card), special requests, flight arrival info, additional drivers, equipment.
- **Key constraints**: Rate must be guaranteed or checked again at booking; rate match/variance (MandatoryRateMatch) can reject booking if price changed beyond a tolerance; Age surcharges determined by supplier, not GDS.

### Amadeus Cars & Transfers (Enterprise)
- Search by pickup/dropoff location (IATA codes, addresses, geo-coordinates, Google Place IDs). Returns offers with vehicle details, service provider, quotation, extra services, equipment, cancellation rules, methods of payment.
- Vehicle details: code (e.g., VAN), category (e.g., BU), description, seats, baggage capacity, image.
- Quotation: monetaryAmount, currencyCode, base amount, discount, fees (AIRPORT, etc.), total taxes.
- Extra services: code (EWT = extra wait time), itemId, quotation, isBookable, taxIncluded, includedInTotal.
- Equipment: code (BBS = baby stroller), similar structure.
- Cancellation rules: feeType (PERCENTAGE/AMOUNT), feeValue, metricType (DAYS/HOURS), metricMin/Max.
- Booking: passengers (firstName, lastName, title, contacts, billingAddress), payment (method, creditCard with vendorCode, expiryDate, cvv), extraServices, equipment, connected segment (flight info).

### Sabre Car Rental API
- Search by city/airport code, pick-up/return dates. Returns: vendor code, rate code, vehicle type (ACRISS), total charge, mileage allowance (UNL = unlimited, or numeric), additional day/hour rates, commission, guarantee indicator.
- Vehicle categories from the Sabre sample: ECAR (Economy), XXAR (Unknown/Intermediate).
- EnhancedVehBookRQ/RS: Book with booking traveler info, payment, special equipment.
- Modify Car Reservation API: retrieve/cancel/modify existing bookings.

### Booking.com Demand API — Cars (v3.2)
- **/cars/search**: Route (pickup/dropoff locations+times), driver age, booker country, language, currency. Returns search_token, offers, car.id.
- **/cars/availability**: Check live pricing with search_token + offer, returns full price breakdown, optional extras (products).
- **/cars/terms-and-conditions**: Damage excess/deposit amounts, accepted cards, driver/licence requirements, mileage rules, insurance/waivers.
- **/orders/preview**: Locks a booking snapshot. order_token expires in 15 minutes.
- **/orders/create**: Driver details (name, address, email, phone), booker details, payment (card with timing: pay_online_now / pay_at_pickup).
- **Key insight**: Search tokens expire after 90 minutes; order tokens expire after 15 minutes.

### Duffel Car API
- Quote → Booking flow. Booking schema: base_amount, total_amount, car (code=ACRISS, name, category, transmission, fuel, air_conditioning, max_passengers, baggage), driver, pickup/dropoff locations with opening hours, status (confirmed/cancelled), charges (insurance fee, one-way fee), conditions (cancellation policy, fuel policy), mileage, payment_type (postpaid/guarantee/prepaid), reference.
- Cancel booking: POST to /cars/bookings/{id}/actions/cancel.
- **Key entities**: CarBooking, CarQuote, Car (with ACRISS code), Driver, Location, Supplier.

## Car Classification (ACRISS Standard)

The ACRISS code is a 4-character standard:
| Position | Meaning | Example Values |
|---|---|---|
| 1 — Category | Size/price tier | M=Mini, E=Economy, C=Compact, I=Intermediate, S=Standard, F=Fullsize, P=Premium, L=Luxury, O=Oversize, X=Special |
| 2 — Type | Body style | B=2-3 door, C=2/4 door, D=4-5 door, W=Wagon, F=SUV, V=Passenger Van, S=Sport, T=Convertible, P=Pickup, G=Crossover |
| 3 — Transmission/Drive | Drivetrain | M=Manual 2WD, A=Auto 2WD, N=Manual 4WD, B=Auto 4WD, C=Manual AWD, D=Auto AWD |
| 4 — Fuel/AC | Fuel + AC | R=Petrol/AC, N=Petrol/No AC, D=Diesel/AC, Q=Diesel/No AC, H=Hybrid/AC, I=Hybrid Plug-in/AC, E=Electric, C=Electric |

Example: **CDAR** = Compact, 4-5 door, Auto 2WD, Petrol + AC. This is the most common rental car class.

## Rental Insurance / Coverage Types

| Coverage | Code | Description |
|---|---|---|
| Collision Damage Waiver | CDW | Waives repair cost for collision damage (excess/deductible applies) |
| Loss Damage Waiver | LDW | Like CDW but also covers theft |
| Super CDW/LDW | SCDW/SLDW | Reduced or zero deductible |
| Supplemental Liability Insurance | SLI/ALI | Third-party liability above statutory minimum |
| Personal Accident Insurance | PAI | Medical coverage for driver/passengers |
| Personal Effects Coverage | PEC | Covers theft of personal belongings |
| Roadside Assistance | RAP/RSN | Towing, flat tire, lockout, battery jump |

## Fuel Policies

| Policy | Pickup | Return | Best For |
|---|---|---|---|
| Full-to-Full (FTF) | Full tank | Full tank | Most transparent; you fill before return |
| Same-to-Same (STS) | Tank level X | Same level X | Short rentals; avoid refueling hassle |
| Full-to-Empty (FTE) | Full tank | Empty | Prepaid fuel; no need to refuel (but expensive) |
| Prepaid Fuel | Full tank | Any | Pay upfront for full tank at lower rate; no refund if returned full |

## Mileage Policies
- **Unlimited mileage**: No per-mile charge; most common in North America from major suppliers.
- **Limited mileage**: Daily allowance (e.g., 100-200 miles/day or 250 km/day); excess per mile/km charged.
- **Per-day/Per-rental**: Some European suppliers offer a total mileage cap for the rental period.

## Age Restrictions and Young Driver Surcharges
- **Typical minimum age**: 21 (US) / 18 (some US states) / 21 (Europe varies).
- **Young driver surcharge**: Applied to drivers aged 21-24 (sometimes up to 29). Surcharge can be $15-35/day.
- **Senior driver surcharge**: Some suppliers apply surcharge for drivers over 70.
- **License held**: Minimum 1 year (sometimes 2-3 years for premium/luxury vehicles).

## Additional Drivers
- Most rentals allow 1-3 additional drivers.
- Additional driver fee per day/person.
- Spouse/partner sometimes included free.
- All must be present at pickup with valid license.

## Common Equipment Extras (ACRISS Special Equipment Codes)
- **NAV** — Navigation system (handheld)
- **NVS** — Navigation system (built-in)
- **CSI** — Child seat infant (0-12mo/0-13kg)
- **CSB** — Child seat baby (1-3yr/9-18kg)
- **CST** — Child seat booster (4-7yr/15-30kg)
- **CBS** — Booster seat (<135cm/<12yr)
- **BBS** — Baby stroller/push chair
- **ADD** — Additional driver
- **SKR** — Ski rack
- **SNO** — Snow chains
- **WIF** — Wi-Fi access
- **TOL** — Toll payment tag/pass
- **CBF** — Cross-border fee pass
- **MCE** — Mobility service card EV

# 5. Entities

## Supplier
Represents a car rental company (vendor/brand).
| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| code | string | — | 2-3 uppercase alphanumeric | IATA/Supplier code (e.g., "ZE"=Hertz, "ZD"=Avis, "ZT"=Enterprise, "ZS"=Sixt) |
| name | string | — | max 100 chars | Full brand name |
| logo_url | string | null | URL format | Brand logo image URL |
| participation_level | string | "B" | enum: A, B, C, D | GDS participation level (A=full automation, B=automated, C=manual, D=no participation) |
| phone_number | string | null | E.164 format | Customer service phone |
| website | string | null | URL format | Company website |

## RentalLocation
A branch/desk where vehicles can be picked up or dropped off.
| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| code | string | — | 3-4 alphanumeric | Location code (e.g., "DFW01" for Dallas/Fort Worth terminal 1) |
| name | string | — | max 100 chars | Location description (e.g., "Dallas/Fort Worth Airport Terminal A") |
| supplier_code | string | — | FK → Supplier.code | Supplier operating this location |
| location_type | string | "AIRPORT" | enum: AIRPORT, CITY, DOWNTOWN, SUBURBAN, HOTEL, RAIL_STATION, OFF_AIRPORT | Counter location type |
| address_line | string | — | max 200 chars | Street address |
| city | string | — | max 100 chars | City name |
| country_code | string | — | ISO 3166-1 alpha-2 | Country |
| latitude | float | null | -90 to 90 | GPS latitude |
| longitude | float | null | -180 to 180 | GPS longitude |
| phone_number | string | null | E.164 | Location phone |
| opening_hours | dict | null | {mon_fri: {open, close}, sat, sun} | Regular operating hours in local time |
| airport_code | string | null | IATA 3-letter code (if airport) | Associated airport (e.g., "DFW") |
| shuttle_info | string | null | max 200 chars | "Shuttle to terminal" or "On-airport walking distance" |

## Vehicle
A car model/type available for rent, classified by ACRISS code.
| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| acriss_code | string | — | 4-alpha ACRISS code | Standard vehicle classification (e.g., "CDAR") |
| name | string | — | max 100 chars | Human-readable model description (e.g., "Toyota Corolla or similar") |
| category | string | — | ACRISS category (1st char) | M, N, E, H, C, D, I, J, S, R, F, G, P, U, L, W, O, X |
| type | string | — | ACRISS type (2nd char) | B, C, D, W, V, L, S, T, F, J, X, P, Q, Z, E, M, R |
| transmission | string | "A" | enum: M, A, N, B, C, D | M=Manual 2WD, A=Auto 2WD, N=Manual 4WD, B=Auto 4WD, C=Manual AWD, D=Auto AWD |
| fuel_type | string | "R" | ACRISS fuel code | R=Petrol AC, D=Diesel AC, H=Hybrid, E=Electric, ... |
| air_conditioning | boolean | true | — | Whether vehicle has AC |
| max_passengers | integer | 5 | 1-12 | Seatbelts / passenger capacity |
| doors | integer | 4 | 2-5 | Number of doors |
| large_bags | integer | 2 | 0-6 | Large suitcase capacity |
| small_bags | integer | 1 | 0-4 | Small bag/carryon capacity |
| image_url | string | null | URL | Representative image |
| supplier_code | string | — | FK → Supplier.code | Which supplier operates this vehicle type |

## VehicleOffer
A search-result object representing a bookable vehicle at a specific rate for specific dates at a specific location.
| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| id | string | auto | UUID | Unique offer identifier |
| supplier_code | string | — | FK → Supplier.code | Rental supplier |
| vehicle_acriss | string | — | FK → Vehicle.acriss_code | Vehicle class offered |
| pickup_location_code | string | — | FK → RentalLocation.code | Pickup branch |
| dropoff_location_code | string | — | FK → RentalLocation.code | Return branch |
| pickup_date_time | string | — | ISO 8601 | Pickup date+time |
| dropoff_date_time | string | — | ISO 8601 | Return date+time |
| status | string | "AVAILABLE" | AVAILABLE, CALL, CLOSED | Availability status |
| base_rate_amount | float | — | > 0 | Base rental price (before discounts/taxes/fees) |
| base_rate_period | string | "DAILY" | DAILY, WEEKLY, MONTHLY, TOTAL | Pricing period |
| currency | string | "USD" | ISO 4217 | Pricing currency |
| estimated_total_amount | float | — | ≥ 0 | Estimated total (base + fees + taxes) |
| discount_amount | float | 0 | ≥ 0 | Discount applied |
| fees | list | [] | array of {indicator, amount} | Fees: AIRPORT, CONCESSION, ENERGY, FACILITY |
| taxes | float | — | ≥ 0 | Total taxes |
| mileage_allowance | string | "UNL" | UNL, or integer+unit (e.g., "100 MI", "200 KM") | Mileage included |
| extra_mileage_charge | float | 0 | ≥ 0 | Per mile/km charge over allowance |
| fuel_policy | string | "FULL_FULL" | FULL_FULL, SAME_SAME, FULL_EMPTY, PREPAID | Fuel policy type |
| rate_guaranteed | boolean | true | — | Whether the rate is guaranteed (vs estimated) |
| pay_now | float | null | ≥ 0 | Amount due at booking (prepaid) |
| pay_later | float | null | ≥ 0 | Amount due at pickup |
| included_coverage | list | ["CDW"] | array of CoverageType codes | Insurance/waiver included in rate |
| deposit_required | float | null | ≥ 0 | Security deposit/hold amount |
| excess_amount | float | — | ≥ 0 | Standard deductible/excess in case of damage |
| created_at | string | auto | ISO 8601 | When the offer was generated |
| expires_at | string | auto | ISO 8601 | When the offer expires (search_token TTL ~90 min) |

## RateDetail
Detailed pricing breakdown and policy conditions for a specific offer (returned by get_vehicle_details).
| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| offer_id | string | — | FK → VehicleOffer.id | Parent offer |
| base_rate | float | — | ≥ 0 | Base rental rate for the period |
| currency | string | "USD" | ISO 4217 | Currency |
| additional_day_rate | float | null | ≥ 0 | Per extra day rate (if returning late) |
| additional_hour_rate | float | null | ≥ 0 | Per extra hour rate (if returning late) |
| drop_off_charge | float | 0 | ≥ 0 | One-way/different-dropoff fee |
| young_driver_surcharge | float | 0 | ≥ 0 | Daily surcharge if driver under 25 |
| additional_driver_fee | float | null | ≥ 0 | Per additional driver per day |
| equipment_prices | list | [] | array of {code, amount, currency, per_day} | Price per equipment item |
| coverage_options | list | [] | array of {code, name, amount, currency, per_day, excess} | Optional upgrade coverages available |
| cancellation_policies | list | [] | array of {fee_type, fee_value, metric_min, metric_max, metric_type} | Penalty rules (same structure as Amadeus) |
| mileage_policy | dict | — | {allowance, unit, extra_charge} | Detailed mileage rules |
| fuel_policy_description | string | — | max 500 chars | Human-readable fuel rules |
| driver_requirements | list | [] | [min_age, max_age, min_license_years, accepted_license_types] | Driver eligibility |
| cross_border_allowed | boolean | — | — | Whether cross-border travel is permitted |
| cross_border_countries | list | [] | array of country codes | Allowed countries if cross-border permitted |
| payment_methods_accepted | list | ["CREDIT_CARD"] | enum values | Accepted payment methods |

## CoverageType
An insurance/waiver product offered with a rental.
| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| code | string | — | 4-5 alpha | Code (CDW, LDW, SCDW, SLI, PAI, PEC, RAP) |
| name | string | — | max 100 chars | Display name |
| description | string | — | max 500 chars | What it covers |
| daily_rate | float | — | ≥ 0 | Price per day |
| total_rate | float | — | ≥ 0 | Total for rental period |
| excess_amount | float | — | ≥ 0 | Deductible/excess amount |
| is_included | boolean | false | — | Whether included in base rate |
| is_optional | boolean | true | — | Whether optional or mandatory |

## SpecialEquipment
An ancillary item (child seat, GPS, ski rack, etc.) that can be added to a booking.
| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| code | string | — | ACRISS equipment code | Standard code (e.g., "CSI", "NAV", "SKR", "ADD") |
| name | string | — | max 100 chars | Human-readable name (e.g., "Infant Child Seat") |
| description | string | null | max 500 chars | Details |
| daily_rate | float | — | ≥ 0 | Price per day |
| total_rate | float | — | ≥ 0 | Total for rental period |
| max_quantity | integer | 1 | 0-10 | Maximum orderable quantity |
| supplier_code | string | — | FK → Supplier.code | Which supplier offers it |
| location_code | string | null | FK → RentalLocation.code | Location-specific availability (null = all locations) |

## Driver
The primary renter/driver information.
| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| first_name | string | — | max 50 chars | Given name |
| last_name | string | — | max 50 chars | Family name |
| date_of_birth | string | — | ISO 8601 date | Date of birth (used for age check & surcharge) |
| email | string | — | valid email format | Contact email |
| phone | string | — | E.164 | Contact phone |
| address_line | string | — | max 200 chars | Street address |
| city | string | — | max 100 chars | City |
| country_code | string | — | ISO 3166-1 alpha-2 | Country |
| postal_code | string | null | max 20 chars | Postal/ZIP code |
| license_number | string | — | max 50 chars | Driver's license number |
| license_country | string | — | ISO 3166-1 alpha-2 | License issuing country |
| license_date_of_issue | string | — | ISO 8601 date | When license was issued (to check min holding period) |

## AdditionalDriver
An extra authorized driver on the rental.
| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| id | string | auto | UUID | Identifier |
| first_name | string | — | max 50 chars | Given name |
| last_name | string | — | max 50 chars | Family name |
| date_of_birth | string | — | ISO 8601 date | DOB for age check |
| license_number | string | — | max 50 chars | Driver's license |
| license_country | string | — | ISO 3166-1 alpha-2 | License country |

## RentalBooking
A confirmed reservation.
| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| id | string | auto | UUID | Unique booking ID |
| confirmation_number | string | auto | 6-10 alphanumeric | Supplier confirmation/locator code |
| status | string | "PENDING" | PENDING, CONFIRMED, AMENDED, CANCELLED, CHECKED_OUT, CLOSED | Booking lifecycle status |
| offer_id | string | — | FK → VehicleOffer.id | The offer that was booked |
| supplier_code | string | — | FK → Supplier.code | Rental supplier |
| pickup_location_code | string | — | FK → RentalLocation.code | Pickup branch |
| dropoff_location_code | string | — | FK → RentalLocation.code | Return branch |
| pickup_date_time | string | — | ISO 8601 | Scheduled pickup time |
| dropoff_date_time | string | — | ISO 8601 | Scheduled return time |
| vehicle_acriss | string | — | FK → Vehicle.acriss_code | Vehicle class booked |
| driver | Driver | — | — | Primary driver details |
| additional_drivers | list | [] | array of AdditionalDriver | Extra authorized drivers |
| selected_coverage | list | ["CDW"] | array of CoverageType codes | Coverage selected |
| equipment | list | [] | array of {code, quantity} | Equipment booked |
| total_amount | float | — | ≥ 0 | Total price confirmed |
| currency | string | "USD" | ISO 4217 | Billing currency |
| base_amount | float | — | ≥ 0 | Base rental rate |
| fees_and_taxes | float | — | ≥ 0 | Mandatory fees and taxes |
| coverage_cost | float | 0 | ≥ 0 | Cost of selected coverage upgrades |
| equipment_cost | float | 0 | ≥ 0 | Cost of equipment |
| young_driver_surcharge | float | 0 | ≥ 0 | Young driver surcharge applied |
| additional_driver_fee | float | 0 | ≥ 0 | Additional driver fees |
| drop_off_charge | float | 0 | ≥ 0 | One-way/different dropoff fee |
| mileage_policy | dict | — | — | Mileage policy at time of booking |
| fuel_policy | string | "FULL_FULL" | — | Fuel policy at time of booking |
| payment_type | string | "GUARANTEE" | GUARANTEE, PREPAID, POSTPAID | Payment type |
| credit_card_last_four | string | — | 4 digits | Masked card identifier |
| affiliate_reference_id | string | null | unique (idempotency key) | Client's unique reference to prevent duplicates |
| created_at | string | auto | ISO 8601 | Booking creation timestamp |
| modified_at | string | auto | ISO 8601 | Last modification timestamp |
| cancelled_at | string | null | ISO 8601 | Cancellation timestamp |
| cancel_reason | string | null | max 500 chars | Reason for cancellation |
| refund_amount | float | null | ≥ 0 | Amount refunded if cancelled |
| penalty_amount | float | null | ≥ 0 | Cancellation penalty |

# 6. Tools

## search_vehicles
Searches for available rental cars based on pickup/dropoff locations, dates, and driver details.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| pickup_location_code | string | — | IATA airport code or city code (mutually exclusive with pickup_latitude/longitude) |
| pickup_latitude | float | null | Pickup geo-coordinate latitude (alternative to code) |
| pickup_longitude | float | null | Pickup geo-coordinate longitude |
| pickup_radius | integer | 10 | Search radius in km/miles when using coordinates |
| dropoff_location_code | string | null | Dropoff code (same as pickup if null = same location) |
| pickup_date_time | string | — | ISO 8601 pickup datetime |
| dropoff_date_time | string | — | ISO 8601 return datetime |
| driver_age | integer | 30 | Driver age for pricing and eligibility |
| driver_country_code | string | "US" | ISO country code of driver's residence |
| supplier_codes | list | null | Comma-separated supplier codes to include (mutually exclusive with excluded_supplier_codes) |
| excluded_supplier_codes | list | null | Suppliers to exclude |
| vehicle_category | string | null | Filter by ACRISS category (1st char): E=Economy, C=Compact, I=Intermediate, S=Standard, F=Fullsize, P=Premium, L=Luxury |
| transmission | string | null | A=Auto, M=Manual |
| min_passengers | integer | null | Minimum passenger capacity |
| fuel_policy | string | null | Filter by fuel policy: FULL_FULL, SAME_SAME |
| mileage_type | string | null | UNLIMITED or LIMITED |
| currency | string | "USD" | ISO 4217 currency for pricing |
| max_results | integer | 50 | Max offers to return (capped at 200) |

**Behavior:** Queries the supplier inventory. Returns a list of VehicleOffer objects. Prices are estimates subject to change until confirmed. Offers have an expiry (typically 90 minutes). Validates that driver_age meets minimum requirements for the location/supplier.

**Returns:** List of VehicleOffer objects (simplified; full details retrieved separately).

**Errors:**
- `INVALID_LOCATION` — pickup_location_code not found
- `INVALID_DATE_RANGE` — dropoff before pickup, or rental shorter than 1 day / longer than 90 days
- `DRIVER_TOO_YOUNG` — driver_age below minimum for this market (default min 18)
- `NO_AVAILABILITY` — no vehicles found matching criteria
- `CURRENCY_NOT_SUPPORTED` — currency not valid for this market

## get_vehicle_details
Retrieves full pricing breakdown, policy conditions, coverage options, and available equipment for a specific offer.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| offer_id | string | — | ID of the VehicleOffer to inspect |
| language | string | "ENG" | Language for policy text content |

**Behavior:** Returns the full RateDetail for the offer — base rate, daily/hourly extra rates, fees (airport, concession, etc.), taxes, drop-off charge, young driver surcharge (if applicable), additional driver fee, available coverage upgrades (CDW, LDW, SCDW, SLI, PAI, PEC), available equipment (GPS, child seats, ski racks, etc.) with prices, cancellation penalty tiers, mileage policy details, fuel policy, driver requirements, cross-border restrictions, and accepted payment methods.

**Returns:** RateDetail object.

**Errors:**
- `OFFER_NOT_FOUND` — offer_id invalid or expired
- `OFFER_EXPIRED` — offer has passed its expires_at
- `INVENTORY_CHANGED` — availability status changed since search (e.g., from AVAILABLE to CLOSED)

## check_availability
Re-checks live pricing and availability for an offer, simulating a real-time inventory refresh.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| offer_id | string | — | ID of VehicleOffer |
| driver_age | integer | null | Override driver age for pricing recalculation |

**Behavior:** Re-queries the supplier for current pricing and availability. (Models the Travelport rate match / Booking.com availability check.) If the price changed ≤ 10%, returns updated pricing with a `PRICE_CHANGED` warning. If the price changed > 10%, returns `PRICE_CHANGED_SIGNIFICANTLY`. If inventory is lost, returns `NO_LONGER_AVAILABLE`. Extends the offer expiry by 15 minutes on success.

**Returns:** Updated VehicleOffer with fresh pricing and a `status_update` field indicating any changes.

**Errors:**
- `OFFER_NOT_FOUND` or `OFFER_EXPIRED`
- `NO_LONGER_AVAILABLE` — vehicle no longer bookable at this rate
- `PRICE_CHANGED_SIGNIFICANTLY` — price change > 10% (can still be booked but requires driver acknowledgement)

## create_booking
Confirms a reservation for the selected vehicle.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| offer_id | string | — | ID of the VehicleOffer to book |
| driver | Driver | — | Primary driver details (name, DOB, contact, license, address) |
| additional_drivers | list | null | Array of AdditionalDriver objects (max 3) |
| selected_coverage | list | ["CDW"] | Array of coverage codes (e.g., ["CDW", "SLI"]) |
| equipment | list | null | Array of {code, quantity} objects |
| payment_method | string | "CREDIT_CARD" | CREDIT_CARD, DEBIT_CARD, VOUCHER |
| credit_card | dict | — | {number, holder_name, vendor_code, expiry_date, cvv} |
| affiliate_reference_id | string | null | Unique client reference (idempotency key) |
| note | string | null | Special request / note for supplier (max 500 chars) |
| flight_number | string | null | Arriving flight number (for airport pickup synchronization) |

**Behavior:** Validates that the offer is still valid (unexpired, available). Validates driver eligibility (age, license holding period). Calculates total price including base rate, young driver surcharge (if driver < 25), additional driver fees, selected coverage upgrades, equipment costs, and any applicable drop-off charge. Processes the credit card as guarantee (pre-authorization hold). Creates the booking with status CONFIRMED. Generates a confirmation number. Supports idempotency via affiliate_reference_id.

**Returns:** RentalBooking object with confirmation_number and full breakdown.

**Errors:**
- `OFFER_EXPIRED` — offer no longer valid
- `INVENTORY_LOST` — vehicle no longer available
- `DRIVER_TOO_YOUNG` — driver below minimum age for this vehicle class
- `DRIVER_LICENSE_INVALID` — license_country not accepted or issue date too recent
- `INVALID_COVERAGE` — selected coverage combination invalid (e.g., CDW requires basic CDW to be present)
- `EQUIPMENT_UNAVAILABLE` — requested equipment not available at this location
- `ADDITIONAL_DRIVERS_EXCEEDED` — more than 3 additional drivers
- `PAYMENT_FAILED` — credit card declined or invalid
- `DUPLICATE_BOOKING` — affiliate_reference_id already used
- `CROSS_BORDER_NOT_ALLOWED` — dropoff in different country not permitted by supplier/policy

## get_booking
Retrieves the full details of an existing booking.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| booking_id | string | — | Booking UUID or confirmation_number |
| language | string | "ENG" | Language for policy text |

**Behavior:** Returns the full RentalBooking object with all details, including status, driver, pricing breakdown, coverage, equipment, cancellation info, and modification history.

**Returns:** RentalBooking.

**Errors:**
- `BOOKING_NOT_FOUND` — invalid booking_id

## list_bookings
Lists bookings with optional filters.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| status | string | null | Filter: PENDING, CONFIRMED, AMENDED, CANCELLED, CHECKED_OUT, CLOSED |
| supplier_code | string | null | Filter by supplier |
| pickup_location_code | string | null | Filter by pickup location |
| driver_email | string | null | Filter by driver email |
| date_from | string | null | Created after (ISO 8601 date) |
| date_to | string | null | Created before (ISO 8601 date) |
| affiliate_reference_id | string | null | Filter by client reference |
| page | integer | 1 | Page number |
| per_page | integer | 20 | Results per page (max 100) |

**Behavior:** Returns paginated list of RentalBooking summaries (with id, status, confirmation_number, dates, supplier, total_amount).

**Returns:** List of RentalBooking objects (summary fields only).

**Errors:** None.

## cancel_booking
Cancels a booking and calculates applicable penalties.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| booking_id | string | — | Booking to cancel |
| reason | string | null | Optional cancellation reason |
| simulate | boolean | false | If true, returns penalty estimate without cancelling |

**Behavior:** Calculates the cancellation penalty based on the stored cancellation_policies, comparing the current time against the pickup date/time. Applies the appropriate penalty tier (e.g., 100% if < 24h before pickup, 50% if 24-48h, 0% if > 48h). If simulate, returns the penalty and refund amounts without changing status. If not simulate, updates status to CANCELLED, records cancelled_at, refund_amount, penalty_amount, and reason. Cancellation releases the credit card hold.

**Returns:** {status, refund_amount, penalty_amount, currency, cancelled_at} (or simulated equivalents if simulate=true).

**Errors:**
- `BOOKING_NOT_FOUND`
- `BOOKING_ALREADY_CANCELLED` — booking already in CANCELLED status
- `BOOKING_CHECKED_OUT` — cannot cancel after vehicle has been checked out

## modify_booking
Modifies selected fields of an existing booking.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| booking_id | string | — | Booking to modify |
| dropoff_location_code | string | null | New dropoff location |
| dropoff_date_time | string | null | New return datetime |
| selected_coverage | list | null | New coverage selections |
| equipment | list | null | New equipment list (replaces existing) |
| additional_drivers | list | null | New additional driver list (replaces existing) |
| note | string | null | Updated special request |

**Behavior:** Validates the requested changes. If dropoff location or time changes, recalculates pricing (may add drop-off charge or extra day charges). If coverage changes, recalculates coverage cost differences. If extending duration, validates availability. Charges or credits the difference (component must handle refund logic). Updates status to AMENDED. Cannot change the vehicle class, pickup location, or pickup date/time (those require cancellation and rebook).

**Returns:** Updated RentalBooking with recalculated pricing and status AMENDED.

**Errors:**
- `BOOKING_NOT_FOUND` — invalid booking_id
- `BOOKING_CANCELLED` — cancelled bookings cannot be modified
- `BOOKING_CHECKED_OUT` — cannot modify after pickup
- `MODIFICATION_NOT_ALLOWED` — request to change pickup location/datetime or vehicle class
- `INVENTORY_UNAVAILABLE` — vehicle not available for extended period
- `INVALID_COVERAGE` — invalid coverage combination
- `EQUIPMENT_UNAVAILABLE` — equipment not available

## add_equipment
Adds equipment to an existing booking (convenience wrapper).

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| booking_id | string | — | Booking UUID |
| equipment | list | — | Array of {code, quantity} to add |
| replace_existing | boolean | false | If true, replaces all existing equipment. If false, appends. |

**Behavior:** Validates equipment availability at the booking's pickup location. Calculates additional cost. Updates the booking's equipment list and total amount.

**Returns:** Updated RentalBooking.

**Errors:**
- `BOOKING_NOT_FOUND` / `BOOKING_CANCELLED` / `BOOKING_CHECKED_OUT`
- `EQUIPMENT_UNAVAILABLE` — equipment not available at this location
- `QUANTITY_EXCEEDED` — more than max_quantity ordered

## generate_voucher
Generates a rent voucher/confirmation document for a confirmed booking.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| booking_id | string | — | Booking to generate voucher for |
| format | string | "JSON" | JSON or PDF |

**Behavior:** Compiles a voucher document containing: supplier name and location details, confirmation number, booked vehicle (with ACRISS code and description), pickup/return dates and times, driver details, coverage summary, equipment list, total price breakdown, fuel policy, mileage policy, cancellation policy summary, and any special notes. Returns the voucher in requested format.

**Returns:** Voucher document (JSON object or PDF stub URL).

**Errors:**
- `BOOKING_NOT_FOUND`
- `BOOKING_CANCELLED` — cannot generate voucher for cancelled booking

# 7. Complexity Design

## Resource Lifecycle / State Machine

```
[SEARCH] → VehicleOffer (AVAILABLE / CALL / CLOSED)
   ↓ (get_vehicle_details)
RateDetail
   ↓ (check_availability → re-price)
VehicleOffer (up-to-date)
   ↓ (create_booking)
[RentalBooking: PENDING → CONFIRMED]
   ↓ (modify_booking)
[RentalBooking: AMENDED]
   ↓ (pickup occurs — simulated)
[RentalBooking: CHECKED_OUT]
   ↓ (return occurs — simulated)
[RentalBooking: CLOSED]
   │
   └── cancel_booking ──→ [CANCELLED] (any state except CHECKED_OUT/CLOSED)
```

Rules for state transitions:
- **PENDING → CONFIRMED**: Payment guarantee successful, all validations pass.
- **CONFIRMED → AMENDED**: Modification applied successfully.
- **CONFIRMED/AMENDED → CANCELLED**: cancellation requested; penalty may apply.
- **CONFIRMED/AMENDED → CHECKED_OUT**: (simulated) pickup confirmed, rental in progress.
- **CHECKED_OUT → CLOSED**: (simulated) vehicle returned safely, rental complete.

## Rules

**R1 — Young Driver Surcharge**
When the driver's age (derived from date_of_birth relative to pickup_date_time) is between 18 and 24 (inclusive), the system automatically applies a young driver surcharge of $25/day (adjustable by supplier). This surcharge is calculated at check_availability and create_booking time. If the driver is under 18, the booking is rejected outright.

**R2 — Minimum License Holding Period**
If the driver's license issue date (license_date_of_issue) indicates the license has been held for fewer than 12 months at the time of pickup, additional eligibility checks are triggered: the vehicle category is restricted to Economy, Compact, or Intermediate (categories E, C, I). Luxury, Premium, and Oversize categories are blocked.

**R3 — Cross-Border Travel Restriction**
If dropoff_location_code is in a different country from pickup_location_code, the system checks whether the supplier allows cross-border travel. If cross_border_allowed is false, the booking is rejected. If true, a one-way/drop-off fee (drop_off_charge) is applied. Additionally, the coverage selected must include at least basic third-party liability valid in the dropoff country.

**R4 — Coverage Consistency**
The system enforces that insurance/waiver selections form a valid hierarchy. If the driver selects Super CDW (SCDW), basic CDW must already be included. If the driver selects LDW, CDW must also be included (the system automatically adds CDW if LDW is selected without it). SLI cannot be selected without at least basic CDW or LDW.

**R5 — Equipment Overlap Prevention**
Certain equipment may conflict: for example, NAV (handheld navigation) and NVS (built-in navigation) cannot both be rented for the same booking. Similarly, CSI (infant seat), CSB (baby seat), and CST (booster seat) — no more than two child seats per booking, and they must be for different age categories.

**R6 — Price Guarantee Window**
The total confirmed at create_booking is locked — the system guarantees the price from the moment the booking is created (status CONFIRMED). However, if the booking is modified (modify_booking), any price difference is calculated at current live rates, not at original booking rates. Cancellation penalties are based on the original total, not the modified total.

**R7 — Cancellation Penalty Tiers**
Cancellation penalties follow a time-based tier system stored in each offer's cancellation_policies:
- More than 48 hours before pickup: no penalty (100% refund minus any non-refundable fees).
- Between 24 and 48 hours before pickup: 50% of total amount is forfeited.
- Less than 24 hours before pickup: 100% of total amount is forfeited (no refund).
- No-show (checked-out but never returned): 100% forfeited plus any additional fees.
Prepaid bookings (pay_now > 0) may have stricter cancellation rules (as per supplier policy).

**R8 — Fuel Policy Enforcement**
If the fuel policy is FULL_FULL, the system requires a fuel deposit (included in the credit card pre-authorization amount). If the policy is FULL_EMPTY (prepaid fuel), the system adds the prepaid fuel cost to the total at booking time and no fuel deposit is needed. Returns with fuel level documentation are out of scope (simulated).

**R9 — Payment Guarantee Timing**
If payment_type is GUARANTEE, the credit card is pre-authorized (hold placed) but not charged at booking time. The hold amount equals the estimated_total_amount plus the deposit_required. If payment_type is PREPAID, the card is charged the total_amount at booking time. When cancel_booking is called with a GUARANTEE booking, the hold is released and any penalty amount may be charged separately.

**R10 — Loyalty Program Discount**
If a loyalty_programme_account_number is provided (by extending the Driver entity or as a booking parameter), the system validates it with the supplier. Valid members receive a 5-10% discount on the base_rate and may have additional benefits (free additional driver, upgraded vehicle category if available). Invalid or expired membership numbers are silently ignored.

## Dependencies

**D1 — Offer Validity Chain (search → details → booking)**
Before get_vehicle_details can succeed, the VehicleOffer must be in AVAILABLE status and not expired. Before check_availability can succeed, the offer must exist and not be expired. Before create_booking can succeed, the offer must have been re-validated (either implicitly or via check_availability within the last 15 minutes), or a fresh check_availability is triggered automatically.

**D2 — Location Cross-Reference**
Before search_vehicles can run with an airport code (e.g., "JFK"), the system must resolve the nearest RentalLocation for that airport. The system ships a lookup table mapping IATA airport codes → RentalLocation codes. If no mapping exists, the search returns NO_AVAILABILITY.

**D3 — Equipment Availability**
Before create_booking or add_equipment accepts an equipment code, it checks that the equipment is available at the booking's pickup_location_code (via the equipment's location_code or supplier-wide availability). Equipment with max_quantity=0 globally (e.g., seasonal items like SKR in summer in Florida) is rejected with EQUIPMENT_UNAVAILABLE.

**D4 — Coverage-Driver Age Interaction**
If the driver is under 21 (young driver), the system blocks selection of certain coverage types: SCDW (Super CDW) is not available to under-21 drivers. SLI coverage has a higher daily rate for drivers under 25. If the driver is over 70, LDW is mandatory (cannot be declined).

**D5 — Booking Modification Dependency on Pickup Status**
modify_booking checks the booking's current status. If CHECKED_OUT (simulating that the vehicle has been picked up), only add_equipment is permitted (can add equipment at pickup). If CLOSED, no modifications are allowed. If CANCELLED, no operations except get_booking and generate_voucher (which returns an error for cancelled bookings anyway) are permitted.

**D6 — Rate Match Consistency**
When create_booking is called, the system compares the current quoted rate against the rate in the offer. If the rate increased by more than 10%, the booking fails with PRICE_CHANGED_SIGNIFICANTLY (requiring the client to call check_availability and present the new price to the user). If the rate increased by ≤ 10%, the booking proceeds with the new price and a warning is returned. Rate decreases are always passed on to the customer.

**D7 — Idempotency Dependency**
create_booking checks affiliate_reference_id for uniqueness across all bookings. If a booking with the same affiliate_reference_id exists (regardless of status), the system returns that booking instead of creating a new one. This prevents duplicate charges when retrying after a network timeout.

## Constraints

**C1 — Maximum Rental Duration**
Rental period cannot exceed 90 days from pickup to dropoff. Minimum rental is 1 day (24 hours). For rentals shorter than 24 hours, an hourly rate applies (using additional_hour_rate).

**C2 — Maximum Additional Drivers**
No more than 3 additional drivers per booking (total including primary driver = max 4 authorized drivers).

**C3 — Maximum Equipment Quantity per Type**
Each equipment code has a max_quantity limit. Child seats (CSI, CSB, CST) max at 2 per booking. GPS units (NAV, NVS) max at 1 per booking. Ski racks (SKR) max at 1.

**C4 — Minimum Driver Age Per Vehicle Category**
- Economy (E), Compact (C), Intermediate (I): minimum age 18
- Standard (S), Fullsize (F): minimum age 21
- Premium (P), Luxury (L): minimum age 25
- Oversize (O), Special (X): minimum age 25
If driver_age is below the minimum for the selected category, the booking fails with DRIVER_TOO_YOUNG. The search already filters out categories the driver is too young for.

**C5 — Cross-Border Country Limit**
When cross-border is allowed, the number of countries the vehicle may be driven into is limited to the countries listed in cross_border_countries. The system does not enforce this at booking time but displays it prominently in the voucher. (Real-world: GPS monitoring or toll systems may catch violations.)

**C6 — Payment Card Brand Restrictions**
Some suppliers only accept certain card brands. VISA and MASTERCARD are universally accepted. AMEX may have a surcharge. DINERS and DISCOVER are accepted by some suppliers. The accepted list is returned in get_vehicle_details → payment_methods_accepted. If the provided card brand is not accepted, create_booking rejects with PAYMENT_FAILED.

**C7 — Currency Precision**
All monetary amounts are stored as floats with 2 decimal places (cent precision). Currency conversion is not supported — the offer's currency is the billing currency. If a client requests a different currency in search_vehicles, an estimated converted amount is shown but the actual booking is in the supplier's native currency.

**C8 — Equipment Daily Rate Proration**
Equipment is priced per day, matching the rental period. If the rental is 3 days and 4 hours, equipment for the extra 4 hours is charged at the daily_rate (no hourly proration for equipment). This matches real-world car rental practice.

# 8. Reference Data

## Suppliers (Rental Car Companies)

| Code | Name | Participation Level | Phone |
|---|---|---|---|
| ZE | Hertz | A | +1-800-654-3131 |
| ZD | Avis | A | +1-800-352-7900 |
| ZT | Enterprise | A | +1-800-261-7331 |
| ZR | Dollar | B | +1-800-800-4000 |
| ZC | Thrifty | B | +1-800-847-4389 |
| ZS | Sixt | A | +49-89-74444-444 |
| ZB | Budget | A | +1-800-527-0700 |
| ZN | National | A | +1-800-227-7368 |
| ZA | Alamo | A | +1-800-462-5266 |
| ZE | Europcar | A | +33-1-76-49-40-40 |

## Rental Locations (Airport)

| Code | Supplier Code | Airport Code | City | Country | Location Type | Name |
|---|---|---|---|---|---|---|
| JFK01 | ZE | JFK | New York | US | AIRPORT | Hertz JFK Terminal 4 |
| JFK02 | ZD | JFK | New York | US | AIRPORT | Avis JFK Terminal 1 |
| JFK03 | ZT | JFK | New York | US | AIRPORT | Enterprise JFK Terminal 4 |
| LAX01 | ZE | LAX | Los Angeles | US | AIRPORT | Hertz LAX Terminal B |
| LAX02 | ZD | LAX | Los Angeles | US | AIRPORT | Avis LAX Terminal 1 |
| LHR01 | ZE | LHR | London | GB | AIRPORT | Hertz LHR Terminal 3 |
| LHR02 | ZD | LHR | London | GB | AIRPORT | Avis LHR Terminal 5 |
| LHR03 | ZS | LHR | London | GB | AIRPORT | Sixt LHR Terminal 2 |
| CDG01 | ZE | CDG | Paris | FR | AIRPORT | Hertz CDG Terminal 2E |
| CDG02 | ZD | CDG | Paris | FR | AIRPORT | Avis CDG Terminal 2F |
| SFO01 | ZE | SFO | San Francisco | US | AIRPORT | Hertz SFO Terminal 3 |
| SFO02 | ZD | SFO | San Francisco | US | AIRPORT | Avis SFO Terminal 1 |
| ORD01 | ZE | ORD | Chicago | US | AIRPORT | Hertz ORD Terminal 5 |
| ORD02 | ZT | ORD | Chicago | US | AIRPORT | Enterprise ORD Terminal 2 |
| MIA01 | ZE | MIA | Miami | US | AIRPORT | Hertz MIA Terminal D |
| MIA02 | ZD | MIA | Miami | US | AIRPORT | Avis MIA Terminal E |
| BCN01 | ZS | BCN | Barcelona | ES | AIRPORT | Sixt BCN Terminal 1 |
| FRA01 | ZE | FRA | Frankfurt | DE | AIRPORT | Hertz FRA Terminal 1 |
| SYD01 | ZD | SYD | Sydney | AU | AIRPORT | Avis SYD Terminal 1 |
| NRT01 | ZE | NRT | Tokyo | JP | AIRPORT | Hertz NRT Terminal 1 |

## Vehicles (by ACRISS Code)

| ACRISS | Name | Category | Type | Trans | Fuel | AC | Pass | Doors | Large Bags | Small Bags |
|---|---|---|---|---|---|---|---|---|---|---|
| ECAR | Economy (Kia Rio or similar) | E | C | A | R | true | 5 | 4 | 2 | 1 |
| EDAR | Economy 4-door (Nissan Versa) | E | D | A | R | true | 5 | 4 | 2 | 1 |
| CDAR | Compact (Toyota Corolla) | C | D | A | R | true | 5 | 4 | 2 | 1 |
| IDAR | Intermediate (VW Jetta) | I | D | A | R | true | 5 | 4 | 3 | 2 |
| IFAR | Intermediate SUV (Ford Escape) | I | F | A | R | true | 5 | 4 | 3 | 2 |
| SDAR | Standard (Honda Accord) | S | D | A | R | true | 5 | 4 | 3 | 2 |
| FDAR | Fullsize (Chevrolet Malibu) | F | D | A | R | true | 5 | 4 | 3 | 2 |
| FFAR | Fullsize SUV (Chevrolet Tahoe) | F | F | A | R | true | 7 | 4 | 4 | 2 |
| PDAR | Premium (Chrysler 300) | P | D | A | R | true | 5 | 4 | 3 | 2 |
| LDAR | Luxury (Mercedes C-Class) | L | D | A | R | true | 5 | 4 | 3 | 2 |
| LFAR | Luxury SUV (BMW X5) | L | F | D | A | R | true | 5 | 4 | 3 | 2 |
| XSAR | Sport (Ford Mustang) | X | S | A | R | true | 4 | 2 | 1 | 1 |
| CDAV | Compact Auto Van (Kia Soul) | C | V | A | R | true | 5 | 4 | 2 | 2 |
| FVMR | Fullsize Passenger Van | F | V | M | R | true | 8 | 4 | 5 | 3 |
| CDAN | Compact No AC (Fiat 500) | C | D | A | N | false | 4 | 2 | 1 | 1 |
| ECMR | Economy Manual (VW Polo) | E | C | M | R | true | 5 | 4 | 2 | 1 |
| IDAH | Intermediate Hybrid (Toyota Prius) | I | D | A | H | true | 5 | 4 | 2 | 2 |
| FDAE | Fullsize Electric (Tesla Model 3) | F | D | A | E | true | 5 | 4 | 2 | 2 |
| PGAR | Premium Crossover (Audi Q5) | P | G | A | R | true | 5 | 4 | 3 | 2 |

## Coverage Types

| Code | Name | Description | Daily Rate | Excess | Included |
|---|---|---|---|---|---|
| CDW | Collision Damage Waiver | Waives damage repair costs up to full vehicle value | 0.00 | 1500.00 | true |
| LDW | Loss Damage Waiver | CDW + theft protection | 0.00 | 1000.00 | false |
| SCDW | Super CDW | CDW with reduced excess | 15.00 | 250.00 | false |
| SLD | Super LDW | LDW with reduced excess | 20.00 | 100.00 | false |
| SLI | Supplemental Liability Insurance | Third-party liability above statutory minimum | 12.00 | 0.00 | false |
| PAI | Personal Accident Insurance | Medical coverage for driver and passengers | 5.00 | 0.00 | false |
| PEC | Personal Effects Coverage | Coverage for theft of personal belongings | 3.00 | 200.00 | false |
| RAP | Roadside Assistance | Towing, lockout, flat tire, battery jump | 7.00 | 0.00 | false |

## Special Equipment (ACRISS Codes)

| Code | Name | Daily Rate | Max Qty | Description |
|---|---|---|---|---|
| NAV | GPS Navigation (Handheld) | 9.99 | 1 | Portable GPS unit with vehicle mount |
| NVS | GPS Navigation (Built-in) | 12.99 | 1 | In-dash premium navigation |
| CSI | Infant Child Seat (0-12mo) | 10.99 | 2 | Rearward-facing infant carrier |
| CSB | Baby Child Seat (1-3yr) | 10.99 | 2 | Forward-facing child seat |
| CST | Booster Seat (4-7yr) | 8.99 | 2 | Belt-positioning booster seat |
| CBS | Booster Cushion (>135cm) | 6.99 | 2 | Simple booster cushion |
| BBS | Baby Stroller | 11.99 | 1 | Foldable baby pushchair |
| ADD | Additional Driver | 13.50 | 3 | Extra authorized driver per day |
| SKR | Ski Rack | 14.99 | 1 | Roof-mounted ski/snowboard carrier |
| SNO | Snow Chains | 15.99 | 1 | Emergency snow traction devices |
| WIF | Wi-Fi Hotspot | 12.99 | 1 | In-car mobile Wi-Fi device |
| TOL | Toll Pass | 5.99 | 1 | Electronic toll collection device |
| CBF | Cross-Border Fee | 35.00 | 1 | One-time fee for cross-border travel permission |
| RSN | Roadside Assistance | 7.00 | 1 | Roadside assistance coverage card |

## Airport → RentalLocation Mapping (for search resolution)

| IATA Airport | Default Location Code | Nearby Locations |
|---|---|---|
| JFK | JFK01 | JFK02, JFK03 |
| LGA | JFK02 | (nearby JFK locations) |
| LAX | LAX01 | LAX02 |
| LHR | LHR01 | LHR02, LHR03 |
| CDG | CDG01 | CDG02 |
| SFO | SFO01 | SFO02 |
| ORD | ORD01 | ORD02 |
| MIA | MIA01 | MIA02 |
| BCN | BCN01 | — |
| FRA | FRA01 | — |
| SYD | SYD01 | — |
| NRT | NRT01 | — |

## Default Cancellation Policies (by Supplier)

| Supplier Code | Window From | Window To | Fee Type | Fee Value | Metric Type |
|---|---|---|---|---|---|
| ZE | 0 | 1 | PERCENTAGE | 100 | DAYS |
| ZE | 1 | 2 | PERCENTAGE | 50 | DAYS |
| ZE | 2 | 90 | PERCENTAGE | 0 | DAYS |
| ZD | 0 | 1 | PERCENTAGE | 100 | DAYS |
| ZD | 1 | 7 | PERCENTAGE | 50 | DAYS |
| ZD | 7 | 90 | PERCENTAGE | 0 | DAYS |
| ZT | 0 | 1 | PERCENTAGE | 100 | DAYS |
| ZT | 1 | 90 | PERCENTAGE | 0 | DAYS |
| ZS | 0 | 2 | PERCENTAGE | 100 | DAYS |
| ZS | 2 | 14 | PERCENTAGE | 50 | DAYS |
| ZS | 14 | 90 | PERCENTAGE | 0 | DAYS |

# 9. Sources

| Source | What It Contributed |
|---|---|
| [Amadeus Cars & Transfers API Tutorial](https://developers.amadeus.com/self-service/apis-docs/guides/developer-guides/resources/cars-transfers/) | Full search → offer → booking → cancellation flow with vehicle, quotation, extra services, equipment, cancellation rules, payment, service provider structures. |
| [Travelport Universal API — Vehicle Search](https://support.travelport.com/webhelp/uapi/Content/Vehicle/Vehicle_Search/Vehicle_Search.htm) | Search modifiers, availability status (Available/Call/Closed), rate guaranteed indicator, prepay/pay-now structures, ACRISS codes, inventory tokens, one-way rental handling. |
| [Travelport — Creating Vehicle Bookings](https://support.travelport.com/webhelp/uapi/Content/Vehicle/Vehicle_Booking/Creating_Vehicle_Bookings.htm) | Booking request fields: BookingTraveler, VehicleDateLocation, Vehicle, Guarantee, RateMatch/Variance, FlightArrivalInfo, PaymentInformation/Voucher, loyalty cards, special requests, age-override. |
| [Sabre Car Rental API Sample](https://gist.github.com/lingchn/f9ebead867ec63234001f60ae517f61b) | ACRISS vehicle types in real response (ECAR, XXAR), rate codes, vehicle charges (additional day/hour, mileage allowance UNL), total charge, vendor participation levels. |
| [Booking.com Demand API — Cars Tutorial](https://developers.booking.com/demand/docs/cars/3.2/cars-tutorial) | Complete search → availability → terms → preview → create order flow. Search token TTL (90 min), order token TTL (15 min), driver/booker details, payment timing (pay_online_now/pay_at_pickup). |
| [Duffel Car Bookings API](https://duffel.com/docs/api/v2/cars-booking) | Booking schema: ACRISS code, driver, mileage, charges, conditions, payment_type (postpaid/guarantee/prepaid), cancel booking endpoint. |
| [ACRISS Car Classification Matrix](https://www.acriss.org/car-codes/expanded-matrix/) | Complete 4-character ACRISS code specification: Category (M-X), Type (B-Z), Transmission/Drive (M-D + autonomous codes), Fuel/AC (R-Z, H, E, C). |
| [ACRISS Optional Extras & Equipment](https://www.acriss.org/travel-industry/special-equipment/) | Full list of standard equipment codes (NAV, CSI, CSB, CST, ADD, SKR, TOL, CBF, etc.) with descriptions. |
| [Expedia Rapid Car API](https://developers.expediagroup.com/rapid/cars) | Search by airport/coordinates with radius, driver_age field, payment tokenization flow, affiliate_reference_id for booking retrieval. |
| [AltexSoft — Car Rental APIs Overview](https://www.altexsoft.com/blog/car-rental-apis-integrations-with-gdss-otas-and-tech-providers/) | Market landscape: GDS providers (Sabre, Amadeus, Travelport), tech providers, OTAs, major supplier programs. |
| [ACRISS — Coverages & Insurances](https://www.acriss.org/car-hire/coverages-and-insurances/) | Insurance types: CDW, LDW, SLI, PAI, PEC, RAP definitions. |
| [Auto Europe — Rental Car Age Requirements](https://www.autoeurope.com/travel-tips/rental-car-age-requirements/) | Age requirement by country (18-25), young driver surcharge information. |
| [Booking.com — Car Rental Fuel Policies](https://www.booking.com/guides/article/cars/what-is-the-best-fuel-policy-for-my-rental.html) | Fuel policy types: Full-to-Full, Same-to-Same, Full-to-Empty, Prepaid. |