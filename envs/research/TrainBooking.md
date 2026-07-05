## 1. Existing-Environment Analysis

**Domain coverage:** The three existing environments — CarRental, FlightBooking, HotelBooking — all occupy the **travel** domain and are modeled on GDS/OTA paradigms (Amadeus, Sabre, Travelport). They form the classic "tripod" of travel booking — air, hotel, car — that every GDS supports. The coverage is thorough within this tripod.

**Gaps identified:**

| Gap Type | Candidate | Why It's a Gap |
|---|---|---|
| **Counterpart** | TrainBooking | Rail is the natural alternative to air travel (FlightBooking's counterpart). Major GDSs (Sabre, Travelport, Amadeus) all have rail modules. Rail has fundamentally different structural complexity from air: multi-leg journeys, station-based routing, separate ticket vs. reservation concepts, discount cards, rail passes. |
| **Adjacent system** | TravelInsurance | Insurance is sold alongside every travel booking (flights, hotels, cars). Has policy types, underwriting rules, age/destination/activity risk assessment. |
| **New domain** | Finance/Banking | No finance domain environment exists. Could model payment processing, trading, or lending. |
| **New domain** | Health | No health domain environment exists. Appointments, prescriptions, referrals. |

**Why TrainBooking stands out:** Among all candidates, rail booking offers the richest structural complexity beyond what the three existing environments already capture. FlightBooking models point-to-point air travel with fare classes, seatmaps, and ticketing. TrainBooking has all of that *plus* multi-operator journeys, stopovers, separate seat reservations (mandatory on some trains, optional on others), night train accommodations (couchettes/sleepers that combine transport + hotel), discount cards with percentage-off logic, rail passes (Eurail/Interrail) as an entirely different product category, cross-border routing, and onboard amenity selection — making it the most complex and compelling gap to fill.

---

## 2. Proposed Research Directions

**Candidate A: TrainBooking (Rail)** — European rail booking system with multi-segment journeys, station networks, fare types, discount cards, seat/berth reservations, rail passes, and after-sales management. **Domain: travel.**

**Candidate B: TravelInsurance** — Policy quoting, underwriting, purchase, cancellation, and claims system. **Domain: travel.**

**Candidate C: CruiseBooking** — Cabin selection, itinerary management, port excursions, dining assignments. **Domain: travel.**

### Committed Direction: `TrainBooking` in domain `travel`

**Rationale:**
1. **Structural complexity is highest.** Rail booking has elements of FlightBooking (point-to-point routing, fare classes, ticketing), HotelBooking (night train accommodation = transport + hotel), and CarRental (optional extras, discount cards) — all in one system. This creates the richest constraint surface for benchmark tasks.
2. **Real-world APIs are mature and documented.** Sabre Rail Web Services (production GDS), Rail Europe/ERA API (production), All Aboard (production GraphQL), Travelport uAPI Rail — all documented and usable as reference.
3. **Underserved in benchmarks.** Train/rail booking is almost entirely absent from existing tool-use benchmarks despite being a major travel sector (€40B+ European rail market, 270+ operators).
4. **Natural partner to FlightBooking.** Benchmarks can now offer flight-vs-train comparison tasks or multi-modal trip planning.

---

## 3. Overview

`TrainBooking` is a European rail ticket booking system modeled on the **Sabre Rail Web Services** and **All Aboard APIs** with influences from **Rail Europe (ERA)** and **Trainline**. It enables searching multi-operator train journeys between any two stations or cities in Europe, pricing and comparing fare options (including discount cards and rail passes), reserving seats or sleeping berths, creating bookings, issuing tickets, and managing after-sales (exchanges, refunds, cancellations).

**Core resources and their relationships:**
- **Station** → location nodes in a graph of ~18,000+ European stations
- **RailJourney** → a multi-segment trip from origin to destination (may include stopovers)
- **Segment** → a single train between two stops (atomic unit of travel)
- **Offer** → a priced, bookable fare on a segment (with refund/exchange conditions)
- **Passenger** → individual traveler (with optional discount cards, age info, documents)
- **Booking** → temporary hold on offers (expires unless converted to order)
- **Order** → confirmed purchase with issued tickets and resources
- **Ticket** → digital travel document (PDF, QR code, or collection reference)
- **RailPass** → Eurail/Interrail-style multi-day travel product
- **DiscountCard** → operator-specific discount cards (BahnCard, Carte Avantage, etc.)

---

## 4. Research Findings

### 4.1 Station Identification Systems
- **UIC codes** (7-digit): International standard for European railway stations. Begins with 2-digit country code (e.g., 80 = Germany, 87 = France, 83 = Italy). Examples: Hamburg Hbf = 8001071, Paris Gare de Lyon = 8778401.
- **IBNR codes**: Deutsche Bahn's internal station numbering system (e.g., 8002549 for Hamburg Hbf). Used in DB APIs.
- **EVA numbers**: DB-specific 7-digit identifiers for public transport stops.
- **Trainline stations DB**: Open dataset on GitHub with ~18,000+ stations mapped across UIC, SNCF, DB, and internal IDs.
- **City vs. station distinction**: Some APIs distinguish "city-level" locations (e.g., "Paris") from specific stations (e.g., "Paris Gare du Nord"). The All Aboard API maintains a "preferred locations" list of ~400 cities for user-friendly search.
- **Coordinate-based search**: Stations filterable by proximity to lat/lng.

### 4.2 RailShop / Journey Search (Sabre RailShopRQ, All Aboard getJourneys)
- **Search types**: AVAIL (standard search), SUBSCRIPTION_CARD (with discount card), GROUP (10+ passengers).
- **Response types**: Schedule (timetable only) or Fares (with pricing).
- **Parameters**: Origin, destination, departure date/time, passengers, journey type (SMART/comfort-optimized, NON_STOP/fastest, BLUEPRINT/pre-defined), via stopovers (with optional overnight duration), bicycles, dogs.
- **Max connections / transfers**: Typically 2-3.
- **Streaming searches**: All Aboard returns journeys progressively as routing resolves.
- **Planning period**: Bitfield-encoded availability for date ranges (hexadecimal string where each bit = 1 day available).

### 4.3 Offers and Pricing
- An **Offer** bundles: an **AdmissionPart** (right to travel = the fare) and optionally a **ReservationPart** (seat/berth reservation).
- Some connections can be traveled without a reservation (regional trains); others require one (high-speed TGV, Eurostar, night trains).
- **Fare types** per operator:
  - *SNCF*: Business Première, Prem's, Loisir, Avantage (Jeune/Senior/Adulte/Enfant), Liberté, Pro
  - *DB*: Flexpreis (flexible), Sparpreis (saver), Super Sparpreis (super saver)
  - *Eurostar*: Standard, Standard Premier, Business Premier
  - *ÖBB Nightjet*: Reclining seat, Couchette (4/6), Sleeper (1/2/3)
- **Fare attributes**: refundable (boolean), exchangeable (boolean), refundable after departure, exchangeable after departure, fee amounts, exchange limits, paymentImmediate, returnMandatory.
- **Price breakdown**: base fare + reservation fee + optional ancillaries.
- **Currency**: EUR default, but supports GBP, CHF, SEK, NOK, etc.
- **Discount cards** (per Rail Europe): BahnCard (DE, 25/50/100% discount), Carte Avantage Jeune/Senior/Adulte/Enfant (FR, ~30-60%), CartaFRECCIA (IT), Senior/Youth (ES), Swiss Half Fare Card (CH), Vorteilscard (AT), various UK Railcards.

### 4.4 Booking Lifecycle
1. **createBooking** → temporary hold on offer(s), returns booking with passenger requirements and expiration time
2. **updateBooking** → add passenger details (name, DOB, nationality, passport, contact info, travel cards)
3. **createOrder** → pre-books tickets (privileged operation, requires payment)
4. **finalizeOrder** → triggers ticket issuance
5. **Tickets generated** → PDFs, QR codes, or collection codes

**Booking expiration**: Typically 30-60 minutes if not converted to order.

### 4.5 Night Train Accommodation Types
- **Reclining seat**: Airline-style seat, cheapest option.
- **Couchette**: Padded bunk (4- or 6-berth compartment), pillow + blanket provided, shared toilet at end of car, passenger makes own bed. Available 1st and 2nd class.
- **Sleeper**: Proper bed with linen (1-, 2-, or 3-berth compartment), private washbasin, towel provided, attendant makes bed. Deluxe versions include private shower/toilet.
- **Gender options**: Some operators offer single-sex compartments or mixed (couples/families).
- **Numbering convention**: Non-consecutive berth numbers (e.g., 11 & 15 are upper/lower in same 2-berth sleeper; 11-16 are all same 6-berth couchette).

### 4.6 Rail Passes (Eurail / Interrail)
- **Global Pass**: 33 countries, 1st or 2nd class, flexible travel days (4/5/7/10/15 days within 1 or 2 months) or continuous (15/22 days, 1/2/3 months).
- **One Country Pass**: Single country exploration.
- **Youth/Senior discounts**: Youth (12-27) gets ~20% off; Senior (60+) gets ~10% off; Children (4-11) get free pass; Under 4 travel free.
- **Reservation requirement**: Pass holders still need paid seat reservations on high-speed and night trains (optional on regional trains).
- **Pass activation**: Must be activated within 11 months of purchase; can be mobile or paper.

### 4.7 After-Sales (Exchanges and Refunds)
- **Instant cancellation window**: DB offers 3-hour (180 min) post-purchase full refund window.
- **SNCF TGV INOUI**: Free exchange/cancel up to 7 days before departure; €19 fee per person 6 days to 30 min before; exchanges for same-day trains only after H-30; non-refundable after departure.
- **Eurostar**: Standard fares refundable 7+ days before (£25 fee), exchangeable up to H-1 (free, pay difference if higher fare); Premier refundable up to H+48.
- **DB fare hierarchy**: Super Sparpreis (non-refundable, non-exchangeable except 3h instant cancel), Sparpreis (cancellable with partial refund), Flexpreis (fully flexible).
- **Partially refundable items**: Some bookings allow refund of individual segments or offer parts while keeping others.
- **Voucher vs. monetary refund**: Some operators issue vouchers; others refund to original payment method.

### 4.8 Onboard Amenities and Ancillaries
- **Amenity categories**: WiFi, dining car/restaurant, bar/bistro, power sockets, quiet zone, business zone, bicycle storage, pet accommodation, disabled access.
- **Ancillaries** (bookable add-ons): breakfast, meal, insurance, extra luggage, bicycle transport, pet ticket, lounge access.
- **Place properties** (seat preferences): window/aisle, compartment type (quiet zone, family zone), gender preference for night trains.

### 4.9 Operators
- Major European rail operators (per Rail Europe, All Aboard, Trainline): SNCF (FR), DB (DE), Trenitalia (IT), Italo (IT), Renfe (ES), ÖBB (AT) — notably Nightjet, SBB (CH), NS (NL), Eurostar (UK/FR/BE/NL), Thalys (FR/BE/DE/NL), EuroCity, TGV Lyria (FR/CH), SJ (SE), Vy (NO), DSB (DK), VR (FI), PKP (PL), ČD (CZ), MÁV (HU), ZSSK (SK), SŽ (SI), HŽ (HR), BDZ (BG), CFR (RO), various UK operators (Avanti, LNER, GWR, ScotRail, etc.).
- **GDS IATA codes for rail vendors** (Sabre): 2C = SNCF, 2V = Amtrak, RR = Russian Rail, 8X = RENFE, 2D = SJ (Sweden), 3Y = Trainline, 6X = BENE (Belgium/Netherlands).

---

## 5. Entities

### 5.1 Station
**Purpose:** Represents a railway station or city-level location that can serve as a journey origin or destination.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| code | string | — | 7-digit string, must be unique | UIC station code (e.g., "8001071" for Hamburg Hbf) |
| name | string | — | 1-100 chars | Human-readable station name (e.g., "Paris Gare de Lyon") |
| city_name | string | — | 1-60 chars | City name (e.g., "Paris") |
| country_code | string | — | ISO 3166-1 alpha-2 | Country code (e.g., "FR", "DE", "IT") |
| is_city | boolean | false | — | Whether this is a city-level location (vs. specific station) |
| timezone | string | — | IANA timezone ID | Station's local timezone (e.g., "Europe/Paris") |
| latitude | float | — | -90 to 90 | Geographic latitude |
| longitude | float | — | -180 to 180 | Geographic longitude |
| address | string | null | max 200 chars | Street address of the station |
| eva_number | string | null | 7-digit string | DB EVA number if applicable (e.g., "8000105") |
| sncf_code | string | null | 8-digit string | SNCF code with checksum if applicable |

### 5.2 Operator
**Purpose:** A train operating company (e.g., SNCF, Deutsche Bahn, Trenitalia).

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| code | string | — | 2-5 chars, unique | Operator identifier (e.g., "SNCF", "DB", "TRENITALIA") |
| name | string | — | 1-100 chars | Full operating company name |
| country_code | string | — | ISO 3166-1 alpha-2 | Home country of the operator |
| gds_code | string | null | 2 chars | Sabre IATA vendor code (e.g., "2C" for SNCF) |

### 5.3 ServiceBrand
**Purpose:** Specific train service brand under an operator (e.g., TGV INOUI, Eurostar, Nightjet).

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| code | string | — | 1-20 chars | Service brand code (e.g., "TGV_INOUI", "EUROSTAR") |
| name | string | — | 1-100 chars | Brand name |
| operator_code | string | — | References Operator.code | The operator running this service |

### 5.4 RailSegment
**Purpose:** A single train between two stops — the atomic unit of travel. May include intermediate stations but no change of train.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| id | string | — | UUID | Unique segment identifier |
| train_number | string | — | 1-10 chars | Train number (e.g., "6601", "ICE947") |
| service_brand_code | string | — | References ServiceBrand.code | The service brand |
| operator_code | string | — | References Operator.code | Operating company |
| origin_station_code | string | — | References Station.code | Departure station |
| destination_station_code | string | — | References Station.code | Arrival station |
| departure_datetime | string | — | ISO 8601 datetime | Local departure time at origin station |
| arrival_datetime | string | — | ISO 8601 datetime | Local arrival time at destination station |
| duration_minutes | integer | — | > 0 | Journey duration in minutes |
| co2_emission_kg | float | null | > 0 | CO₂ emission in kg |
| amenities | list[string] | [] | — | Onboard amenity codes (e.g., "WIFI", "DINING", "POWER") |
| bicycles_allowed | boolean | false | — | Whether bicycles can be carried |
| dogs_allowed | boolean | false | — | Whether dogs/pets are allowed |

### 5.5 RailJourney
**Purpose:** A complete trip from origin to destination, composed of one or more segments (possibly with transfers or stopovers). This is what the user searches for.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| id | string | — | UUID | Unique journey identifier |
| status | string | — | LOADING, SUCCESS, ERROR | Whether routing was successful |
| origin_station_code | string | — | References Station.code | Origin of first segment |
| destination_station_code | string | — | References Station.code | Final destination |
| departure_datetime | string | — | ISO 8601 datetime | Departure time of first segment |
| arrival_datetime | string | — | ISO 8601 datetime | Arrival time of last segment |
| total_duration_minutes | integer | — | > 0 | Total journey time (including transfers) |
| transfers_count | integer | 0 | 0-5 | Number of train changes |
| segments | list[RailSegment] | — | non-empty | Ordered list of segments |
| journey_type | string | SMART | SMART, NON_STOP, BLUEPRINT | Type of journey optimization |

### 5.6 FareType
**Purpose:** A specific fare category offered by an operator (e.g., "Super Sparpreis", "Business Première", "Standard").

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| code | string | — | 1-30 chars, unique per operator | Operator-specific fare code (e.g., "SPAR") |
| name | string | — | 1-100 chars | Display name (e.g., "Saver Fare") |
| operator_code | string | — | References Operator.code | Which operator offers this fare |
| service_class | string | — | FIRST, SECOND, BUSINESS | Travel class |
| comfort_class | string | null | — | Operator-specific comfort level (e.g., "COMFORT", "STANDARD") |
| is_refundable | boolean | — | — | Whether full refund is possible (before penalties) |
| is_exchangeable | boolean | — | — | Whether exchange is possible |
| refund_penalty_percent | float | — | 0-100 | Percentage penalty for refund (e.g., 19 = €19 fixed) |
| exchange_penalty_percent | float | — | 0-100 | Percentage penalty for exchange |
| max_exchanges | integer | 0 | 0-10 | Number of exchanges allowed (0 = none) |
| instant_cancel_minutes | integer | 0 | 0-180 | Minutes after purchase for no-fee cancellation (0 = none) |

### 5.7 DiscountCard
**Purpose:** A discount card that a passenger can apply to receive reduced fares.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| code | string | — | 1-20 chars, unique | Card code (e.g., "AVANTAGE_JEUNE", "BAHNCARD_25") |
| name | string | — | 1-100 chars | Display name (e.g., "Carte Avantage Jeune") |
| operator_code | string | null | References Operator.code | Operator that issued this card (null = multi-operator) |
| discount_percent | float | — | 0-100 | Typical discount percentage |
| min_age | integer | null | 0-120 | Minimum age for eligibility |
| max_age | integer | null | 0-120 | Maximum age for eligibility |
| country_code | string | null | ISO 3166-1 alpha-2 | Country of issuance (null = international) |

### 5.8 Accommodation
**Purpose:** Describes the type of seating or sleeping accommodation available on a segment.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| type | string | — | SEAT, RECLINING, COUCHETTE_4, COUCHETTE_6, SLEEPER_1, SLEEPER_2, SLEEPER_3, DELUXE_SLEEPER | Accommodation category |
| description | string | null | max 200 chars | Human-readable description (e.g., "1-person sleeper cabin with washbasin") |
| max_occupancy | integer | — | 1-6 | Maximum passengers per compartment |
| has_washbasin | boolean | false | — | Whether the compartment has a private washbasin |
| has_shower | boolean | false | — | Whether the compartment has a private shower |
| bed_linen_included | boolean | true | — | Whether bed linen and towel are provided |
| is_private | boolean | false | — | Whether this is a private (not shared) compartment |

### 5.9 Offer
**Purpose:** A priced, bookable fare for a specific segment or set of segments, including optional seat/berth reservation and ancillaries.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| id | string | — | UUID | Unique offer identifier |
| segment_ids | list[string] | — | References RailSegment.id | Segments this offer covers |
| fare_type_code | string | — | References FareType.code | The fare type applied |
| accommodation_type | string | null | References Accommodation.type | Accommodation if applicable (null = seat only) |
| price_amount | integer | — | > 0 | Price in cents (e.g., 5000 = €50.00) |
| price_currency | string | "EUR" | ISO 4217 | Currency code |
| is_reservation_required | boolean | false | — | Whether seat/berth reservation is mandatory |
| reservation_price | integer | 0 | >= 0 | Reservation fee in cents, if separate from fare |
| refund_policy | string | — | freeform text | Human-readable refund/exchange conditions |
| flexibility_level | integer | 1 | 1-5 | Flexibility score (1 = non-refundable, 5 = fully flexible) |
| available_quantity | integer | — | >= 0 | Number of bookable seats at this fare |
| is_expired | boolean | false | — | Whether the offer has passed its validity window |
| expires_at | string | — | ISO 8601 datetime | Expiration timestamp (~30 min from creation) |
| created_at | string | — | ISO 8601 datetime | When the offer was generated |

### 5.10 Ancillary
**Purpose:** An optional add-on service that can be purchased alongside a ticket.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| code | string | — | 1-20 chars | Ancillary code (e.g., "BICYCLE", "BREAKFAST", "EXTRA_LUGGAGE") |
| name | string | — | 1-100 chars | Display name |
| type | string | — | LUGGAGE, MEAL, INSURANCE, BIKE, PET, ENTERTAINMENT, LOUNGE | Category |
| price_amount | integer | — | >= 0 | Price in cents |
| price_currency | string | "EUR" | ISO 4217 | Currency code |
| description | string | null | max 300 chars | Description of the service |
| max_quantity | integer | 1 | 1-10 | Max units purchasable per passenger |

### 5.11 Passenger
**Purpose:** A traveler on a booking, with personal details required for ticketing.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| id | string | — | UUID | Unique passenger identifier |
| type | string | — | ADULT, CHILD, INFANT, YOUTH, SENIOR | Passenger category |
| title | string | null | MR, MS, MRS, MISS, DR | Honorific title |
| first_name | string | — | 1-50 chars, uppercase | Given name |
| last_name | string | — | 1-50 chars, uppercase | Surname |
| date_of_birth | string | — | ISO 8601 date | Date of birth |
| nationality | string | null | ISO 3166-1 alpha-2 | Nationality code |
| country_residence | string | null | ISO 3166-1 alpha-2 | Country of residence |
| email | string | null | valid email, max 100 chars | Contact email |
| phone | string | null | max 30 chars | Contact phone |
| passport_number | string | null | max 20 chars | Passport/ID number |
| discount_card_code | string | null | References DiscountCard.code | Applied discount card |
| discount_card_number | string | null | max 30 chars | Card/membership number |
| is_contact_person | boolean | false | — | Whether this passenger is the booking contact |

### 5.12 Booking
**Purpose:** A temporary hold on selected offers before payment and confirmation. Expires if not converted to an order.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| id | string | — | UUID | Unique booking identifier |
| status | string | PENDING | PENDING, CONFIRMED, EXPIRED, CANCELLED | Lifecycle state |
| offer_ids | list[string] | — | References Offer.id | The selected offers (1-9) |
| passengers | list[Passenger] | — | 1-9 | Travelers on this booking |
| total_price_amount | integer | — | >= 0 | Total price in cents |
| total_price_currency | string | "EUR" | ISO 4217 | Currency |
| ticketing_fee_amount | integer | 0 | >= 0 | Service/ticketing fee in cents |
| terms_and_conditions | list[string] | [] | — | T&C lines from operator(s) |
| created_at | string | — | ISO 8601 datetime | Creation timestamp |
| expires_at | string | — | ISO 8601 datetime | Expiration timestamp |

### 5.13 Order
**Purpose:** A confirmed purchase with issued tickets. Final state of the booking lifecycle.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| id | string | — | UUID | Unique order identifier |
| booking_id | string | — | References Booking.id | Source booking |
| status | string | PREBOOKED | PREBOOKED, TICKETED, PARTIALLY_REFUNDED, REFUNDED, CANCELLED | Lifecycle state |
| reference | string | — | 6-20 alphanumeric | Customer-facing booking reference |
| total_price_amount | integer | — | >= 0 | Final charged amount in cents |
| total_price_currency | string | "EUR" | ISO 4217 | Currency |
| tickets | list[Ticket] | [] | — | Issued ticket documents |
| passengers | list[Passenger] | — | — | Final passenger details |
| created_at | string | — | ISO 8601 datetime | When order was created |
| finalized_at | string | null | ISO 8601 datetime | When tickets were issued |

### 5.14 Ticket
**Purpose:** A digital travel document issued for a passenger on a segment.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| id | string | — | UUID | Unique ticket identifier |
| order_id | string | — | References Order.id | Parent order |
| passenger_id | string | — | References Passenger.id | Ticket holder |
| segment_ids | list[string] | — | References RailSegment.id | Which segments this ticket covers |
| type | string | — | PDF_TICKET, QR_CODE, COLLECTION_CODE, MOBILE_PASS | Ticket format |
| download_url | string | null | URL | URL to download PDF ticket |
| qr_data | string | null | — | QR code payload for conductor scanning |
| collection_code | string | null | 6-20 chars | Code to collect ticket at station kiosk |
| issued_at | string | — | ISO 8601 datetime | When the ticket was issued |

### 5.15 RailPassProduct
**Purpose:** A Eurail/Interrail-style rail pass product that can be purchased instead of point-to-point tickets.

| Field | Type | Default | Constraints | Description |
|---|---|---|---|---|
| id | string | — | UUID | Unique pass product identifier |
| type | string | — | GLOBAL, ONE_COUNTRY | Pass scope |
| name | string | — | 1-100 chars | Product name (e.g., "Global Pass 5 days") |
| class | string | — | FIRST, SECOND | Travel class |
| country_code | string | null | ISO 3166-1 alpha-2 | Country for ONE_COUNTRY passes; null for GLOBAL |
| travel_day_count | integer | null | 1-15 | Number of travel days (null = continuous) |
| validity_days | integer | — | 15-92 | Days the pass is valid from activation |
| price_amount | integer | — | > 0 | Price in cents |
| price_currency | string | "EUR" | ISO 4217 | Currency |
| is_refundable | boolean | true | — | Whether pass can be refunded if unused |
| youth_discount_percent | float | 0 | 0-30 | Discount for youth passengers |
| senior_discount_percent | float | 0 | 0-30 | Discount for senior passengers |
| child_free | boolean | true | — | Whether children under 12 travel free |

---

## 6. Tools

### 6.1 search_stations
Searches available stations by name, city, country, or coordinates.

| Parameter | Type | Default | Description |
|---|---|---|---|
| query | string | null | Search by name/address (e.g., "Paris", "Berlin Hbf", "Milano Centrale") |
| country_code | string | null | Filter by ISO country code (e.g., "FR", "DE") |
| latitude | float | null | Search near this latitude (requires longitude) |
| longitude | float | null | Search near this longitude (requires latitude) |
| max_results | integer | 20 | Max results (1-100) |

**Behavior**: Returns stations matching the query, sorted by relevance. If coordinates are provided, includes distance ordering. Supports partial text matching on name and city name. Returns Station objects with all fields populated.

**Returns**: List of Station objects.

**Errors**: `INVALID_PARAMETER` — If latitude is provided without longitude (or vice versa).

### 6.2 search_journeys
Searches available train journeys between two locations on a given date.

| Parameter | Type | Default | Description |
|---|---|---|---|
| origin_station_code | string | — | Departure station code |
| destination_station_code | string | — | Arrival station code |
| departure_date | string | — | ISO 8601 date (YYYY-MM-DD) |
| departure_time | string | null | Preferred departure time (HH:MM); null = anytime |
| passengers | list[dict] | [{"type": "ADULT"}] | Passenger types: each has "type" (ADULT, CHILD, YOUTH, SENIOR) |
| journey_type | string | "SMART" | SMART (comfort-optimized), NON_STOP (fastest), BLUEPRINT (pre-defined) |
| via_station_codes | list[string] | [] | Stopover station codes; optional, with overnight durations via "duration_days" |
| max_transfers | integer | 3 | Maximum train changes (0-5) |
| bicycles | boolean | false | Filter to journeys allowing bicycles |
| dogs | boolean | false | Filter to journeys allowing dogs |
| currency | string | "EUR" | ISO 4217 currency for prices |
| max_results | integer | 10 | Max journeys returned (1-50) |

**Behavior**: Searches routes across the European rail network using a routing engine. Journeys may include multiple segments with transfers. Returns journey objects with segments and availability status. Availability information (whether tickets are on sale yet, price ranges) is included per segment collection.

**Returns**: List of RailJourney objects, each with segments and availability data.

**Errors**: `UNKNOWN_STATION` — origin or destination not found. `NO_ROUTE` — no routes exist between stations. `DATES_TOO_FAR` — date is outside the booking horizon (typically 6-12 months ahead). `INVALID_PASSENGER_COUNT` — total passengers must be 1-9.

### 6.3 get_journey_offers
Retrieves live pricing and fare options for a specific journey.

| Parameter | Type | Default | Description |
|---|---|---|---|
| journey_id | string | — | RailJourney.id to price |
| passengers | list[dict] | — | Passenger types and optional discount cards: each has "type", optional "age", optional "discount_card_code", optional "discount_card_number" |
| currency | string | "EUR" | ISO 4217 currency |

**Behavior**: Contacts operators for live fares and availability. Returns the journey with offers per segment collection (i.e., per logical leg). Each offer includes the fare type, price, flexibility level, refund/exchange conditions, reservation requirement and fee, accommodation options, and available ancillaries. The offer subset returned only includes fares that match the passenger types and discount cards specified.

**Returns**: RailJourney updated with offer data on each segment collection.

**Errors**: `JOURNEY_NOT_FOUND` — journey_id invalid. `OFFER_EXPIRED` — offers expired before retrieval. `INVALID_DISCOUNT_CARD` — discount card not valid for this route/operator/passenger age.

### 6.4 get_seatmap
Retrieves the seat/berth map for a specific offer and segment.

| Parameter | Type | Default | Description |
|---|---|---|---|
| offer_id | string | — | Offer.id to retrieve the seat map for |
| segment_id | string | — | RailSegment.id within the offer |

**Behavior**: Returns the coach layout with available seats, occupied seats, and blocked seats. For day trains: shows seat positions (window/aisle), coach number, row. For night trains: shows compartment types (couchette/sleeper), berth numbers, and availability per berth, including gender-segregated compartments if applicable. Only available on priced offers that include a reservation.

**Returns**: A seat map structure with coach/car details, compartments (for night trains), seats/berths with availability status, and any optional place properties (e.g., quiet zone, window preference).

**Errors**: `OFFER_NOT_FOUND` — offer_id invalid. `SEATMAP_NOT_AVAILABLE` — operator does not provide advance seat selection. `RESERVATION_NOT_MANDATORY` — seat selection not applicable for this train.

### 6.5 create_booking
Creates a temporary booking holding selected offers and passenger information.

| Parameter | Type | Default | Description |
|---|---|---|---|
| offer_ids | list[string] | — | List of Offer.id to book (must be from the same journey, 1-9 offers) |
| passengers | list[dict] | — | Passenger details: each must have type, first_name, last_name; optional age, date_of_birth, nationality, country_residence, email, phone, passport_number, is_contact_person, discount_card_code, discount_card_number |
| currency | string | "EUR" | ISO 4217 for display |

**Behavior**: Validates that all offers are still available (not expired, not sold out). Checks that passenger counts match offer availability (e.g., a 2-berth sleeper cannot have 3 passengers). Returns a Booking object with status PENDING, an expiration time (typically 30 min), the total price, ticketing fee, and a list of required passenger fields that still need to be completed.

**Returns**: Booking object with id, status, passengers, total_price, expires_at, ticketing_fee, requirements (which passenger fields are still needed), and terms_and_conditions.

**Errors**: `OFFER_EXPIRED` — one or more offers have expired. `OFFER_SOLD_OUT` — no availability remaining. `PASSENGER_MISMATCH` — passenger count or discount cards don't match those used when pricing. `MAX_OCCUPANCY_EXCEEDED` — too many passengers for accommodation type. `MISSING_REQUIRED_FIELD` — missing mandatory passenger detail.

### 6.6 update_booking
Updates passenger details and selects options (seat preferences, ancillaries) on a pending booking.

| Parameter | Type | Default | Description |
|---|---|---|---|
| booking_id | string | — | Booking.id to update |
| passengers | list[dict] | null | Updated passenger details — must include at least one passenger marked as is_contact_person with email and phone |
| seat_preferences | list[dict] | null | Seat/berth preferences per segment per passenger: e.g., [{"segment_id": "...", "passenger_id": "...", "seat_number": "11", "coach": "A", "preferences": {"window": true, "quiet_zone": true}}] |
| ancillaries | list[dict] | null | Ancillaries to add: e.g., [{"ancillary_code": "BICYCLE", "passenger_id": "..."}] |
| gift_card_code | string | null | Gift card to apply to the booking |

**Behavior**: Updates the booking in-place. If passenger details change after initial creation, returns the updated requirements list. Seat preferences are validated against the seat map. Ancillaries are validated for availability on the segments. Cannot be called after the booking has expired.

**Returns**: Updated Booking object.

**Errors**: `BOOKING_NOT_FOUND` — booking_id invalid. `BOOKING_EXPIRED` — booking has already expired. `INVALID_SEAT` — requested seat is occupied or doesn't exist. `ANCILLARY_NOT_AVAILABLE` — ancillary not available on these segments. `CONTACT_REQUIRED` — no passenger marked as contact.

### 6.7 create_order
Converts a booking into a confirmed order, pre-booking tickets.

| Parameter | Type | Default | Description |
|---|---|---|---|
| booking_id | string | — | Booking.id to confirm |

**Behavior**: Pre-books tickets with the operators. Creates an Order with status PREBOOKED. Reduces inventory. The order is not yet finalized (tickets not issued), but the offers are consumed and cannot be returned to inventory. This is a privileged operation (simulated).

**Returns**: Order object with id, status, reference, and total_price.

**Errors**: `BOOKING_NOT_FOUND` — booking_id invalid. `BOOKING_EXPIRED` — booking has expired. `BOOKING_ALREADY_CONFIRMED` — an order already exists for this booking. `PRICE_CHANGED` — the price has changed since the offer was created (rare, simulated). `OPERATOR_UNAVAILABLE` — operator system could not confirm.

### 6.8 finalize_order
Issues tickets for a pre-booked order.

| Parameter | Type | Default | Description |
|---|---|---|---|
| order_id | string | — | Order.id to finalize |

**Behavior**: Triggers ticket issuance with operators. Updates order status to TICKETED. Generates Ticket objects (PDF URLs, QR codes, or collection codes). After finalization, the booking reference is activated.

**Returns**: Updated Order object with tickets array populated.

**Errors**: `ORDER_NOT_FOUND` — order_id invalid. `ORDER_ALREADY_FINALIZED` — tickets already issued. `TICKETING_FAILED` — operator rejected ticketing.

### 6.9 get_booking
Retrieves a booking by ID.

| Parameter | Type | Default | Description |
|---|---|---|---|
| booking_id | string | — | Booking.id |

**Behavior**: Returns full booking details including passenger info, offers, prices, expiration time, and required remaining fields.

**Returns**: Booking object.

**Errors**: `NOT_FOUND` — booking_id invalid.

### 6.10 get_order
Retrieves an order and its tickets.

| Parameter | Type | Default | Description |
|---|---|---|---|
| order_id | string | — | Order.id |

**Behavior**: Returns the order with all issued tickets, passenger details, segments, and resources (PDF URLs, QR data).

**Returns**: Order object with tickets, passengers, journey details.

**Errors**: `NOT_FOUND` — order_id invalid.

### 6.11 cancel_booking
Cancels a pending booking before it's converted to an order.

| Parameter | Type | Default | Description |
|---|---|---|---|
| booking_id | string | — | Booking.id to cancel |

**Behavior**: Releases all held offers back to inventory. Sets status to CANCELLED. No charge. Cannot cancel a booking that has already been converted to an order (use refund/exchange flows instead).

**Returns**: Updated Booking with status CANCELLED.

**Errors**: `BOOKING_NOT_FOUND` — booking_id invalid. `BOOKING_ALREADY_ORDERED` — an order exists; use refund flow instead.

### 6.12 cancel_order
Cancels a ticketed order and processes refund according to fare rules.

| Parameter | Type | Default | Description |
|---|---|---|---|
| order_id | string | — | Order.id to cancel |
| item_ids | list[string] | null | Specific offer part IDs to refund (null = cancel entire order) |
| reason | string | "" | Cancellation reason (max 200 chars) |

**Behavior**: Evaluates the fare's refund policy for each offer part being refunded. Calculates refund amount based on: time until departure, fare refundability, applicable penalties. For multi-segment orders, supports partial refund (e.g., cancel one leg of a round trip). If within "instant cancel" window (3h for DB, 7 days for SNCF TGV INOUI), full refund applies. After finalization, some operators issue vouchers instead of monetary refunds. Updates order status (PARTIALLY_REFUNDED or REFUNDED).

**Returns**: Refund details including refund amount, refund type (MONETARY, VOUCHER, NONE), and remaining order items if partial.

**Errors**: `ORDER_NOT_FOUND` — order_id invalid. `NON_REFUNDABLE` — fare is non-refundable and outside instant cancel window. `ALREADY_DEPARTED` — train has departed and fare doesn't allow post-departure refund. `INVALID_ITEMS` — item_ids don't belong to this order.

### 6.13 exchange_offer
Exchanges a ticketed offer for a different departure.

| Parameter | Type | Default | Description |
|---|---|---|---|
| order_id | string | — | Order.id |
| offer_id | string | — | The original Offer.id being exchanged |
| new_journey_id | string | — | RailJourney.id of new journey |
| new_offer_ids | list[string] | — | Offer.id(s) on the new journey |
| passengers | list[dict] | — | Must match original passengers (names can't change) |

**Behavior**: Validates that the original fare allows exchanges and that the exchange is within the permitted time window (before departure, possibly up to H+30 for SNCF). Calculates price difference. If new price is higher, charges the difference. If lower, does not refund the difference (non-refundable exchange). Some fares have a max exchange count (e.g., 2 max for some SNCF fares). Updates order with new offers, generates new tickets, invalidates old ones.

**Returns**: Updated Order with new offer details, price difference charged, remaining exchange count.

**Errors**: `ORDER_NOT_FOUND` — order_id invalid. `EXCHANGE_NOT_ALLOWED` — fare does not permit exchanges. `EXCHANGE_LIMIT_REACHED` — max exchanges used. `TOO_LATE_FOR_EXCHANGE` — outside exchange window. `PASSENGER_MISMATCH` — passenger names differ.

### 6.14 search_rail_passes
Searches for available Eurail/Interrail pass products.

| Parameter | Type | Default | Description |
|---|---|---|---|
| passengers | list[dict] | — | Each with type (ADULT, YOUTH, SENIOR, CHILD), optional age |
| pass_type | string | null | GLOBAL or ONE_COUNTRY; null = both |
| country_code | string | null | For ONE_COUNTRY passes, which country |
| travel_days | integer | null | Preferred number of travel days (4, 5, 7, 10, 15) |
| travel_class | string | null | FIRST or SECOND; null = both |
| currency | string | "EUR" | ISO 4217 |

**Behavior**: Returns pass products that match the passenger ages and preferences. Calculates per-passenger prices based on age (youth/senior discounts apply). Includes child passes automatically when children are present (children 4-11 are free, under 4 need no pass).

**Returns**: List of RailPassProduct objects with per-passenger pricing.

**Errors**: `INVALID_PASSENGER_MIX` — cannot mix pass and non-pass on same order (simplified).

### 6.15 create_pass_order
Purchases a rail pass for one or more passengers.

| Parameter | Type | Default | Description |
|---|---|---|---|
| pass_product_id | string | — | RailPassProduct.id |
| passengers | list[dict] | — | Full passenger details (same as create_booking) |
| start_date | string | — | Activation date (ISO 8601, must be within 11 months) |
| currency | string | "EUR" | ISO 4217 |

**Behavior**: Validates passenger eligibility (age restrictions for youth/senior passes). Creates order and issues mobile pass (no separate ticketing step for passes). Pass is delivered as QR code or download URL.

**Returns**: Order object with pass tickets.

**Errors**: `PASS_NOT_FOUND` — pass_product_id invalid. `AGE_INELIGIBLE` — passenger doesn't meet age requirements for youth/senior discount. `INVALID_START_DATE` — activation date too far in the future or in the past.

### 6.16 list_operators
Lists all available rail operators in the system.

**Parameters**: None.

**Returns**: List of Operator objects.

### 6.17 list_discount_cards
Lists all available discount cards with eligibility rules.

| Parameter | Type | Default | Description |
|---|---|---|---|
| passenger_age | integer | null | Filter cards available for this age |
| country_code | string | null | Filter cards from this country |

**Behavior**: Returns discount cards filtered by age eligibility and country. Useful for showing the user which cards they can use.

**Returns**: List of DiscountCard objects.

---

## 7. Complexity Design

### 7.1 State Machine: Booking → Order → Ticket

```
                          +-----------+
                          |  PENDING  |  ← Booking created, holds offers
                          +-----+-----+
                                |
                  ┌─────────────┼─────────────┐
                  │             │             │
            expires_at     create_order   cancel_booking
                  │             │             │
                  ▼             ▼             ▼
            +---------+  +-----------+   +-----------+
            | EXPIRED |  | PREBOOKED |   | CANCELLED |
            +---------+  +-----+-----+   +-----------+
                              |
                      finalize_order
                              |
                              ▼
                        +-----------+
                        | TICKETED  |  ← Tickets issued, documents generated
                        +-----+-----+
                              |
                    ┌─────────┴──────────┐
                    │                    │
            cancel_order           exchange_offer
              (partial)              (partial)
                    │                    │
                    ▼                    ▼
            +------------------+  +-----------+
            | PARTIALLY_REFUND |  | TICKETED  |
            | or REFUNDED      |  | (updated) |
            +------------------+  +-----------+
```

### 7.2 State Machine: RailJourney Status

```
    LOADING  →  SUCCESS  (all segments found)
             →  ERROR    (some/all segments not found)
```

### 7.3 Rules

**R1 — Flexible fare vs. non-refundable fare resolution:** A passenger books a "Super Sparpreis" (non-refundable, non-exchangeable) on DB for €29.90, but within 3 hours of booking they realize they chose the wrong date. The system must recognize the 180-minute "instant cancellation" window that applies to all DB online purchases, even for nominally non-refundable fares, and process a full refund. After the window closes, no refund or exchange is possible unless the train is delayed 60+ minutes (European passenger rights).

**R2 — Discount card eligibility across borders:** A 26-year-old French passenger with a Carte Avantage Jeune (valid ages 12-27, issued by SNCF) searches for a Paris–Berlin journey. The first segment is TGV INOUI (SNCF, 30% discount with card), but the second segment is ICE (DB, which does not recognize Carte Avantage). The system must apply the SNCF discount only to the SNCF-operated segment, while the DB segment remains at full price, even though both tickets are on one journey.

**R3 — Night train gender policy:** A solo female traveler books a 6-berth couchette on an ÖBB Nightjet from Vienna to Hamburg. The system must offer the option of a women-only compartment (if available) or a mixed compartment, following the operator's gender accommodation policy. If only mixed is available, the system must inform the passenger and allow them to proceed or choose a different accommodation type (e.g., 1-berth sleeper at higher cost).

**R4 — Multi-operator exchange limitations:** A passenger has a TGV INOUI ticket (SNCF) that allows one exchange to another SNCF train. They attempt to exchange it for an OUIGO train (SNCF's low-cost brand). The system must check SNCF's special cross-brand exchange policy: the exchange is permitted but only if the new train is OUIGO (not other operators), and only one exchange is allowed, which then makes the ticket non-refundable.

**R5 — Pass seat reservation requirement:** A passenger with a 5-day Eurail Global Pass (2nd class) wants to take a TGV INOUI from Paris to Lyon. The system must identify that TGV INOUI requires a mandatory seat reservation even for pass holders, add the reservation fee (typically €10-20), and verify seat availability — whereas regional trains on the same route would not require a reservation.

**R6 — Partial refund on multi-segment order:** A passenger books a round trip (Paris→Lyon→Paris) on a flexible fare. After using the outbound, they decide to cancel the return. The system must evaluate each offer part independently: the used outbound is non-refundable (journey completed), the unused return is refundable with the applicable penalty. The refunded amount is calculated on the return fare only, not half of the total price.

**R7 — Child traveling with adult on rail pass:** Two adults with Eurail passes travel with a 5-year-old child. The child must travel free (child pass, no charge) but must be accompanied at all times by an adult with a valid pass. If only one adult is present with two children (ages 5 and 7), the 7-year-old can also travel on a free child pass, but if there are three children with one adult, the third child requires a separate youth pass. The system must validate the adult-to-child ratio.

**R8 — Bicycle policy across operators:** A passenger searches for a journey from Amsterdam to Copenhagen and indicates they have a bicycle. The system must only return journeys where all segments allow bicycles, and for each such journey, show the bicycle ancillary price (which varies by operator — some charge €10, others €15, some require advance booking with limited spaces). If one segment doesn't allow bicycles (e.g., a crowded peak-time ICE), that whole journey is excluded.

**R9 — "Best fare" rules with discount cards applied:** A 65-year-old passenger searches Paris–Marseille. The system finds two cheaper fare options: a Prem's ticket (€39, non-refundable, no discount card applicable) and a regular fare with Carte Avantage Senior (€49 after 30% discount, refundable). The system must show both options clearly, noting that the Prem's ticket is cheaper but non-flexible, while the Avantage fare offers exchangeability — and the system must accept whichever the passenger chooses, not auto-select the cheapest.

**R10 — Cross-border multi-carrier routing:** A passenger wants to go from London to Amsterdam. The system must route through either Eurostar (London–Brussels–Amsterdam) or the ferry+train alternative (London–Harwich–Hoek van Holland–Amsterdam). It must show both options with their respective prices, durations, and operators, even though they use completely different sets of operators and ticketing systems.

### 7.4 Dependencies

**D1 — Booking creation depends on valid, non-expired offers:** `create_booking` requires that the offer_ids parameter reference offers that (a) exist, (b) are not expired (`expires_at` in the past), and (c) still have `available_quantity > 0`. If any offer fails, the entire booking creation fails.

**D2 — Passenger count must match segment accommodation capacity:** When booking a night train with a 2-berth sleeper (type SLEEPER_2, max_occupancy = 2), the number of passengers assigned to that segment cannot exceed 2. If 3 passengers try to book this, `create_booking` fails with `MAX_OCCUPANCY_EXCEEDED`. Day train seats in 2nd class have no per-compartment limit (any number of seats can be booked in the same train up to total availability).

**D3 — Order creation depends on successful inventory deduction:** `create_order` must deduct inventory from the operator's system for each booked offer. If the operator system reports that the offer is no longer available (sold out in the milliseconds between pricing and ordering), the order fails and the booking remains in PENDING state (not consumed).

**D4 — Ticket issuance depends on passenger details completeness:** `finalize_order` validates that every passenger on the order has all required fields (as indicated by `booking.requirements`). Required fields vary by operator — Eurostar requires passport number for cross-Channel journeys; Deutsche Bahn does not. If required fields are missing, finalization fails with `MISSING_REQUIRED_FIELD`.

**D5 — Discount card validity depends on passenger age and route:** When a discount card is applied, the system must verify: (a) the passenger's age falls within the card's min_age / max_age range at time of travel, (b) the card is accepted by the operator for this route, and (c) the card number format is valid. If the card is invalid, the offer is repriced without the discount or fails.

**D6 — Exchange depends on original fare's exchange policy and remaining count:** `exchange_offer` first checks the FareType's `is_exchangeable` and the offer's flexibility level. It also tracks how many exchanges have already been performed on the order. If `max_exchanges` would be exceeded, the exchange is rejected.

**D7 — Seat selection depends on seat map and passenger-segment assignment:** A passenger can only select a seat/berth on a segment if: (a) the segment requires or allows seat selection (`is_reservation_required` or accommodation type is not null), (b) the seat/berth is not already occupied or blocked in the seat map, and (c) the seat/berth capacity allows the correct number of passengers (e.g., a 2-berth sleeper can only have 2 seat assignments).

### 7.5 Constraints

**C1 — Offer expiration time:** All offers expire 30 minutes after creation (`expires_at = created_at + 30 minutes`). After this point, the offer cannot be used for `create_booking` and must be re-priced via `get_journey_offers`.

**C2 — Price amounts in cents:** All monetary fields use integer cents (e.g., 5000 = €50.00) to avoid floating-point precision issues. Currency is tracked separately.

**C3 — Maximum passengers per booking:** 1-9 passengers (matching real operator limits). Groups of 10+ require group booking (not implemented in this scope).

**C4 — Exchange count limits per fare:** Flexible fares typically allow 1-2 exchanges; non-flexible fares allow 0. This is tracked per offer part.

**C5 — Booking horizon:** Maximum booking horizon is 12 months ahead of current date (some operators offer only 6 months). Searches for dates beyond the horizon return `DATES_TOO_FAR` error.

**C6 — Max transfers:** Journeys can have at most 5 transfers (train changes). Most user-facing APIs limit to 2-3.

**C7 — Min connection time:** Between segments, minimum connection time is 10 minutes for same-station transfers, 30 minutes for cross-station transfers within the same city (e.g., Paris Gare du Nord → Paris Gare de Lyon).

**C8 — Seat naming convention for night trains:** Berth numbers follow the European night train numbering scheme (non-consecutive: in a 6-berth couchette, berths 11-16 are in the same compartment; in a 2-berth sleeper, berths 11 & 15 are upper/lower). Seat selection must use this scheme.

**C9 — Age validation for passenger types:** ADULT = 18+ (or 12+ if traveling alone), YOUTH = 12-27 (for youth fares/passes), SENIOR = 60+ (for senior fares/passes), CHILD = 4-11, INFANT = 0-3. Infants under 4 travel free without a seat (on adult's lap).

---

## 8. Reference Data

### 8.1 Stations (20 entries)

| code | name | city_name | country | timezone | lat | lng |
|---|---|---|---|---|---|---|
| 8775100 | Paris Gare du Nord | Paris | FR | Europe/Paris | 48.8809 | 2.3553 |
| 8778401 | Paris Gare de Lyon | Paris | FR | Europe/Paris | 48.8448 | 2.3735 |
| 8739310 | Paris Gare Montparnasse | Paris | FR | Europe/Paris | 48.8404 | 2.3193 |
| 8711300 | Paris Gare de l'Est | Paris | FR | Europe/Paris | 48.8763 | 2.3592 |
| 8001071 | Hamburg Hbf | Hamburg | DE | Europe/Berlin | 53.5527 | 10.0067 |
| 8000105 | Frankfurt(M)Hbf | Frankfurt | DE | Europe/Berlin | 50.1070 | 8.6627 |
| 8000261 | München Hbf | Munich | DE | Europe/Berlin | 48.1402 | 11.5607 |
| 8011160 | Berlin Hbf | Berlin | DE | Europe/Berlin | 52.5251 | 13.3694 |
| 8303800 | Amsterdam Centraal | Amsterdam | NL | Europe/Amsterdam | 52.3790 | 4.9006 |
| 8800004 | London St Pancras | London | GB | Europe/London | 51.5300 | -0.1253 |
| 8300088 | Brussel-Zuid/Midi | Brussels | BE | Europe/Brussels | 50.8357 | 4.3366 |
| 8302100 | Rotterdam Centraal | Rotterdam | NL | Europe/Amsterdam | 51.9249 | 4.4687 |
| 8579127 | Milano Centrale | Milan | IT | Europe/Rome | 45.4858 | 9.2043 |
| 8579372 | Roma Termini | Rome | IT | Europe/Rome | 41.9005 | 12.5018 |
| 8300604 | Wien Hbf | Vienna | AT | Europe/Vienna | 48.1867 | 16.3758 |
| 8503000 | Zürich HB | Zurich | CH | Europe/Zurich | 47.3777 | 8.5403 |
| 7100000 | Berlin Ostbahnhof | Berlin | DE | Europe/Berlin | 52.5106 | 13.4346 |
| 8775800 | Lyon Part-Dieu | Lyon | FR | Europe/Paris | 45.7606 | 4.8595 |
| 7170000 | Madrid Puerta de Atocha | Madrid | ES | Europe/Madrid | 40.4069 | -3.6897 |
| 7100130 | Barcelona Sants | Barcelona | ES | Europe/Madrid | 41.3802 | 2.1407 |

### 8.2 Operators (8 entries)

| code | name | country | gds_code |
|---|---|---|---|
| SNCF | SNCF Voyageurs | FR | 2C |
| DB | Deutsche Bahn | DE | — |
| EUROSTAR | Eurostar International | GB | — |
| TRENITALIA | Trenitalia | IT | — |
| RENFE | Renfe Viajeros | ES | 8X |
| OBB | ÖBB (Austrian Federal Railways) | AT | — |
| SBB | Swiss Federal Railways | CH | — |
| NS | Nederlandse Spoorwegen | NL | 6X |

### 8.3 Service Brands (12 entries)

| code | name | operator_code |
|---|---|---|
| TGV_INOUI | TGV INOUI | SNCF |
| OUIGO | OUIGO | SNCF |
| INTERCITES | Intercités | SNCF |
| ICE | InterCityExpress | DB |
| IC | InterCity | DB |
| EC | EuroCity | DB |
| EUROSTAR | Eurostar | EUROSTAR |
| FRECCIAROSSA | Frecciarossa | TRENITALIA |
| FRECCIARGENTO | Frecciargento | TRENITALIA |
| AVE | AVE | RENFE |
| NIGHTJET | Nightjet | OBB |
| IC_NOTTE | InterCity Notte | TRENITALIA |

### 8.4 Fare Types (10 entries)

| code | name | operator_code | service_class | is_refundable | is_exchangeable | refund_penalty | max_exchanges |
|---|---|---|---|---|---|---|---|
| PREMS | Prem's | SNCF | SECOND | false | false | 100% | 0 |
| LOISIR | Loisir | SNCF | SECOND | true | true | €19/person | 1 |
| BUSINESS_PREMIERE | Business Première | SNCF | FIRST | true | true | 0% | unlimited |
| SUPER_SPAR | Super Sparpreis | DB | SECOND | false | false | 100% | 0 |
| SPAR | Sparpreis | DB | SECOND | true | true | varies | 1 |
| FLEX | Flexpreis | DB | SECOND | true | true | 0% | unlimited |
| STD | Standard | EUROSTAR | SECOND | true | true | €25 | 1 |
| STD_PREMIER | Standard Premier | EUROSTAR | FIRST | true | true | €25 | 1 |
| BUSINESS | Business Premier | EUROSTAR | FIRST | true | true | 0% | unlimited |
| FLEXIBLE | Flexible | all | any | true | true | varies by operator | 2 |

### 8.5 Discount Cards (8 entries)

| code | name | operator_code | discount_percent | min_age | max_age |
|---|---|---|---|---|---|
| AVANTAGE_JEUNE | Carte Avantage Jeune | SNCF | 30 | 12 | 27 |
| AVANTAGE_SENIOR | Carte Avantage Senior | SNCF | 30 | 60 | null |
| AVANTAGE_ADULTE | Carte Avantage Adulte | SNCF | 30 | 28 | 59 |
| AVANTAGE_ENFANT | Carte Avantage Enfant | SNCF | 60 | 4 | 11 |
| BAHNCARD_25 | BahnCard 25 | DB | 25 | null | null |
| BAHNCARD_50 | BahnCard 50 | DB | 50 | null | null |
| SENIOR_RAILCARD | Senior Railcard | EUROSTAR | 33 | 60 | null |
| YOUTH_RAILCARD | Youth Railcard | EUROSTAR | 33 | 12 | 27 |

### 8.6 Rail Pass Products (6 entries)

| id | type | name | class | travel_days | validity_days | price_cents | youth_discount | senior_discount |
|---|---|---|---|---|---|---|---|---|
| PASS_GLOBAL_4D | GLOBAL | Global Pass 4 days | SECOND | 4 | 30 | 21200 | 20 | 10 |
| PASS_GLOBAL_5D | GLOBAL | Global Pass 5 days | SECOND | 5 | 30 | 23900 | 20 | 10 |
| PASS_GLOBAL_7D | GLOBAL | Global Pass 7 days | SECOND | 7 | 30 | 28600 | 20 | 10 |
| PASS_GLOBAL_10D | GLOBAL | Global Pass 10 days | SECOND | 10 | 60 | 33500 | 20 | 10 |
| PASS_GLOBAL_15D | GLOBAL | Global Pass 15 days | SECOND | 15 | 60 | 41500 | 20 | 10 |
| PASS_GLOBAL_CONT_15 | GLOBAL | Continuous Pass 15 days | SECOND | null | 15 | 37000 | 20 | 10 |

### 8.7 Accommodation Types (8 entries)

| type | description | max_occupancy | has_washbasin | has_shower | bed_linen_included | is_private |
|---|---|---|---|---|---|---|
| SEAT | Standard seat (2nd class) | 1 | false | false | false | false |
| RECLINING | Reclining airline-style seat | 1 | false | false | false | false |
| COUCHETTE_6 | 6-berth couchette compartment | 6 | false | false | true | false |
| COUCHETTE_4 | 4-berth couchette compartment | 4 | false | false | true | false |
| SLEEPER_3 | 3-berth sleeper compartment | 3 | true | false | true | false |
| SLEEPER_2 | 2-berth sleeper compartment | 2 | true | false | true | true |
| SLEEPER_1 | Single sleeper compartment | 1 | true | false | true | true |
| DELUXE_SLEEPER | Deluxe sleeper with private shower | 2 | true | true | true | true |

### 8.8 Ancillaries (8 entries)

| code | name | type | price_cents | max_qty | description |
|---|---|---|---|---|---|
| BICYCLE | Bicycle transport | BIKE | 1200 | 1 | Transport a bicycle on the train |
| PET | Pet carriage | PET | 600 | 1 | Small pet in carrier (cat, small dog) |
| EXTRA_LUGGAGE | Extra checked luggage | LUGGAGE | 800 | 2 | Additional suitcase beyond standard allowance |
| BREAKFAST | Pre-ordered breakfast | MEAL | 950 | 1 | Continental breakfast served at seat (morning trains) |
| MEAL | Hot meal service | MEAL | 1950 | 1 | Hot meal with drink (lunch/dinner trains) |
| LOUNGE | Station lounge access | LOUNGE | 2900 | 1 | Access to DB/SNCF first-class lounges |
| WIFI_PREMIUM | Premium WiFi | ENTERTAINMENT | 450 | 1 | High-speed WiFi throughout journey |
| INSURANCE | Trip cancellation insurance | INSURANCE | 3500 | 1 | Covers cancellation for medical/emergency reasons |

---

## 9. Sources

| URL | What It Contributed |
|---|---|
| https://files.developer.sabre.com/doc/providerdoc/rail/RailServicesDescription_v1.12.0.html | Core reference for GDS-level rail booking workflows (RailShop, RailManageBooking, RailManageTicket, RailManageAfterSales, RailReservationRead, RailCancel, RailDictionary). Detailed XML examples for SNCF/Amtrak/RZD/RENFE/SJ. Provided vendor codes, class codes, seat map structure, and fare/offer/segment hierarchy. |
| https://docs.allaboard.eu/ | Modern GraphQL rail booking API reference. Provided journey lifecycle (search → offer → booking → order → ticket), passenger requirements, discount cards, ancillaries, place properties, stopover logic, planning period bitfields, pass bundles. |
| https://docs.allaboard.eu/ref/types | Complete GraphQL schema with all entity fields, mutation arguments, enum values. Used for passenger types, accommodation types, return conditions, flexibility levels, pricing (Money in cents). |
| https://raw.githubusercontent.com/bump-sh-examples/train-travel-api/refs/heads/main/openapi.yaml | RESTful booking API spec with stations, trips, bookings, payments. Used for payment flow patterns. |
| https://allaboard.eu/api-solution | Overview of All Aboard multi-operator routing, streaming, cache, 100% digital tickets. |
| https://github.com/trainline-eu/stations | Trainline's open station dataset showing UIC codes, SNCF codes, country mappings, coordinates. |
| https://help.raileurope.com/article/41348-booking-couchettes-sleeping-compartments | Night train accommodation types (sleeper vs couchette), berth numbering conventions, gender privacy options, private occupancy. |
| https://www.interrail.com/en/interrail-passes/global-pass | Eurail/Interrail pass product types, prices, travel days, validity periods, youth/senior/child discount structure. |
| https://help.raileurope.com/article/40782-understanding-train-ticket-types-and-prices | Fare types and flexibility levels across European operators. |
| https://www.sncf-connect.com/en-en/help/conditions | SNCF TGV INOUI exchange/refund policy details (7-day free window, €19 fee, H-30 same-day exchange, post-departure rules). |
| https://int.bahn.de/en/booking-information/exchanges-refunds | DB fare hierarchy (Super Sparpreis → Sparpreis → Flexpreis) with 3-hour instant cancellation window, refund rules for delays. |
| https://www.eurostar.com/uk-en/travel-info/travel-planning/eurostar-fares-and-fees | Eurostar fare classes (Standard, Standard Premier, Business Premier) with exchange/refund fee structures and boarding guarantee. |
| https://www.seat61.com/sleepers.htm | Comprehensive guide to European night train accommodation differences (sleeper vs couchette), practical details. |
| https://wiki.openstreetmap.org/wiki/Key:uic_ref | UIC station code format (7 digits, 2-digit country prefix), vs IBNR, vs EVA numbers. |
| https://help.raileurope.com/article/41615-using-railcards | Discount cards supported by Rail Europe: BahnCard, Carte Avantage, CartaFRECCIA, Senior/Youth, etc. |
| https://support.travelport.com/webhelp/uapi/Content/Rail/Rail_Shopping_and_Booking.htm | Travelport uAPI rail workflow with seat map, booking, cancel operations. Provided logging/logout pattern and session management. |
| https://www.raileurope.com/en-us/destinations/passes/european-rail-passes | Rail pass product categories and cross-operator coverage. |
| https://github.com/Eywek/tgvmax-bot/blob/master/backend/src/book/trainline.ts | Real-world Trainline API reverse-engineering showing search request/response structure, passenger IDs, card IDs, folder/trip/segment hierarchy. |
| https://docs.allaboard.eu/tickets/ | Journey search documentation: location datasets (18k+ stations, 400+ preferred), journey types (SMART/NON_STOP/BLUEPRINT), via stopovers, availability status, planning period bitfield encoding. |