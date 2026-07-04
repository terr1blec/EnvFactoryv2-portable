# 1. Existing-Environment Analysis

## Covered Domains
- **Finance**: One environment — `PaymentProcessing` (a Stripe-like payment gateway). Covers customers, payment methods, payment intents, charges, refunds, and disputes with full lifecycle management, manual capture, partial refunds, dispute evidence, and auto-cancellation.

## Gap Analysis
| Gap Type | Finding |
|---|---|
| **Domain coverage** | Only **finance** is covered. Eleven domains are untouched: travel, health, legal, gaming, social_media, resource, agriculture, environment, energy, code, security, film, business, academic. |
| **Counterparts** | PaymentProcessing's most natural successor is a corporate travel booking system — the same way Stripe processes payments, travel management platforms (TravelPerk, SAP Concur) manage booking + approval + expense. No such system exists. |
| **Adjacent systems** | Payment-processing users typically also need: subscription management, invoicing, expense reporting, and travel booking. None of these exist. |
| **Complexity gap** | Existing PaymentProcessing has linear entity lifecycles (Customer → PaymentMethod → PaymentIntent → Charge → Refund/Dispute). The travel domain offers *multi-entity dependency chains* (itinerary segments depend on each other; booking depends on policy approval; cancellation penalties cascade). |

**Conclusion**: The travel domain is entirely uncovered and offers rich complexity through multi-segment bookings, policy enforcement, approval workflows, cancellation penalties, and fare class rules — making it the strongest gap to fill.

---

# 2. Proposed Research Directions

### Direction A — CorporateTravelBooking (Travel)
A corporate travel booking system where companies define travel policies, employees search and book flights/hotels, bookings require managerial approval, and itineraries combine multiple segments (flights + hotels) with cancellation/change rules based on fare class.

### Direction B — ClinicalTrialManagement (Health)
A clinical trial registry and management system with patient enrollment, trial phases (I–IV), adverse event reporting, blinding/unblinding, consent management, and regulatory submission deadlines.

### Direction C — SupplyChainManagement (Business/Resource)
A multi-tier supply chain with inventory, purchase orders, shipments, warehouse transfers, and vendor management — with lead times, backorders, and replenishment rules.

## Committed Direction: CorporateTravelBooking (Travel)

**Why**: 
1. **New domain** — Travel is completely absent from the current environment set.
2. **Natural counterpart** — Companies that process payments also book travel; the PaymentProcessing environment already handles payments, and a travel booking system would integrate naturally with it.
3. **Rich real-world APIs** — Amadeus, Sabre, Travelport, and TravelPerk provide well-documented APIs for flight/hotel search, booking, PNR management, and corporate travel policy enforcement.
4. **Multi-faceted complexity** — Unlike the linear lifecycle of PaymentProcessing, corporate travel booking involves: multi-segment itinerary dependencies, cascading cancellation/change penalties, travel policy budget limits per employee class, managerial approval workflows with escalation, fare class rules (refundable vs. nonrefundable), ticketing deadlines, and time-sensitive pricing.
5. **State machines** — Each booking segment can be in states like PENDING_CONFIRMATION, CONFIRMED, TICKETED, CHECKED_IN, BOARDED, CANCELLED, NO_SHOW, with different allowed transitions based on fare rules and timing.

---

# 3. Overview

**CorporateTravelBooking** is a simulated corporate travel management platform modeled on platforms like TravelPerk and SAP Concur. It allows companies to manage employee profiles, define travel policies, search for flights and hotel rooms from a GDS-like inventory, book them, manage approvals, and handle post-booking changes and cancellations.

**Core resources and their relationships:**
- **Company** → defines **TravelPolicy**(ies) and employs **Traveler**(s)
- **Traveler** → requests/book **Booking**(s) which contain **ItinerarySegment**(s)
- **ItinerarySegment** → is either a **FlightSegment** or a **HotelStay**
- **Booking** → when above policy budget threshold, spawns **ApprovalRequest**(s) routed to **Manager**
- **Cancellation/Change** → applies penalty rules based on **FareClass**, timing, and policy

---

# 4. Research Findings

## 4.1 GDS Flight Booking Flow (Amadeus)
The flight booking flow follows four steps:
1. **Flight Offers Search** (`GET/POST /v2/shopping/flight-offers`) — searches >500 airlines by origin/destination/date/passengers. Returns flight-offer objects with itineraries (segments), price (base + fees + grandTotal), traveler pricing, baggage allowances, and fare class.
2. **Flight Offers Price** (`POST /v1/shopping/flight-offers/pricing`) — confirms availability and final price. If the price changed, returns a warning with updated price.
3. **Flight Create Orders** (`POST /v1/booking/flight-orders`) — books the flight. Requires flight-offer + traveler details (name, DOB, gender, contact, passport documents). Returns a flight-order with `id` and `associatedRecords` containing `reference` (PNR/booking code, 6 alphanumeric chars) and `creationDate`.
4. **Flight Order Management** — retrieve order status, cancel orders.

Key observations:
- `instantTicketingRequired` flag: if true, ticket must be issued immediately
- `lastTicketingDate`: deadline to ticket before cancellation
- `numberOfBookableSeats`: max 9 per fare class (GDS convention)
- Fare classes: J/C/D/I (Business), W (Premium Eco), Y/B/M/H/Q/K/L/U/T/E (Economy variants)
- Branded fares (e.g., "LITE", "NOBAG", "STANDARD") bundle amenities differently

## 4.2 Hotel Booking Flow (Amadeus)
1. **Hotel Search** (`GET /v3/shopping/hotel-offers`) — by hotelIds or city, check-in/out dates, adults, rooms
2. **Hotel Create Orders** (`POST /v2/booking/hotel-orders`) — books with guest info, payment card. Returns `bookingStatus: "CONFIRMED"` with `confirmationNumber` from provider.

## 4.3 PNR (Passenger Name Record) Status Codes
GDS systems use standardized status codes for air segments:
- **HK** — Hold confirmed (the most common confirmed status)
- **KK** — Carrier confirmed
- **HL** — Hold waitlist
- **NN** — Requesting segment (need)
- **HX/XX** — Cancel segment
- **NO** — No show
- **SC** — Schedule change
- **CK** — Check-in (boarding pass issued)
- **UC** — Unable to confirm
- **SB** — Boarded standby

## 4.4 Corporate Travel Policy (TravelPerk/SAP Concur)
- **Policy rules**: Budget limits per trip, by cabin class (economy for domestic, business for international), preferred airlines, advance booking requirements (book at least 7 days ahead for best fare), weekend stay rules.
- **Approval workflows**: Two models — line-manager-based (auto-routes to the traveler's manager) and approver-based (designated approvers per cost center or department). Approval can happen pre-booking (Request → Approve → Book) or post-booking (Book → Approve).
- **Cost centers**: Track spend by department/project. Each cost center can have an approver and delegate.
- **24-hour risk-free cancellation**: US DOT requires airlines to allow cancellation within 24 hours of booking for full refund.
- **Change/cancel fees**: Vary by fare class. Basic/Blue Basic fares have change/cancel fees; flexible fares are changeable without fees (fare difference may apply).

## 4.5 Key Entities from Real APIs
**TravelPerk**: Users, Trips (contain travel dates, status, cost center), Bookings (flight, hotel, car, train, within a trip), Cost Centers, Invoices, Invoice Profiles.
**Amadeus**: FlightOffer (id, source, itineraries[], price, travelerPricings[]), Traveler (id, dateOfBirth, name, gender, contact, documents[]), FlightOrder (id, associatedRecords[{reference, creationDate}]).

---

# 5. Entities

### Company
**Purpose**: The organization using the travel platform. Owns policies and employs travelers.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Prefix: `comp_`, auto-generated | — | Unique identifier |
| name | string | Max 200 chars | — | Company legal name |
| default_currency | string | ISO 4217, 3 chars | `USD` | Default currency for cost display |
| advance_booking_days | integer | 0–365 | 0 | Minimum days before departure a booking must be made |
| require_approval_above | integer | ≥ 0 | 500 | Trip total (in cents) above which approval is required |
| created | datetime | Auto-set | — | Timestamp when company was registered |
| metadata | dict | Max 20 keys | {} | Arbitrary key-value data |

### Traveler
**Purpose**: An employee who travels on behalf of the company.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Prefix: `trav_`, auto-generated | — | Unique identifier |
| company_id | string | Foreign key → Company | — | Employer |
| manager_id | string | Foreign key → Traveler, nullable | null | This traveler's reporting manager (for approval routing) |
| first_name | string | Max 60 chars | — | Given name |
| last_name | string | Max 60 chars | — | Surname |
| email | string | Max 254 chars, valid email | — | Work email |
| phone | string | Max 20 chars | — | Contact phone |
| department | string | Max 100 chars | — | Department name (e.g., "Engineering") |
| cost_center | string | Max 50 chars | null | Cost center code |
| preferred_cabin | string | One of: economy, premium_economy, business, first | economy | Default cabin preference |
| loyalty_airline | string | IATA airline code, nullable | null | Preferred airline for loyalty benefits |
| loyalty_number | string | Max 20 chars, nullable | null | Frequent flyer number |
| role | string | One of: employee, manager, admin | employee | Authorization level |
| active | boolean | — | true | Whether traveler can book |
| created | datetime | Auto-set | — | When added to system |
| metadata | dict | Max 20 keys | {} | Arbitrary data |

### TravelPolicy
**Purpose**: Rules governing what and how travelers can book. Each company can have multiple policies (e.g., by department, role, or region).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Prefix: `pol_`, auto-generated | — | Unique identifier |
| company_id | string | Foreign key → Company | — | Owning company |
| name | string | Max 120 chars | — | Policy name (e.g., "Domestic Standard") |
| applicable_departments | list[string] | Max 20 departments, nullable | null | Restrict to specific departments; null = all |
| max_flight_amount_cents | integer | ≥ 0, nullable | null | Maximum allowed per flight segment (cents); null = unlimited |
| max_hotel_nightly_cents | integer | ≥ 0, nullable | null | Maximum per hotel night (cents); null = unlimited |
| allowed_cabins | list[string] | Items from: economy, premium_economy, business, first | [economy, premium_economy] | Cabin classes allowed under this policy |
| preferred_airlines | list[string] | Max 10 IATA airline codes, nullable | null | Airlines to prioritize; null = any |
| blacklisted_airlines | list[string] | Max 10 IATA airline codes, nullable | null | Airlines not allowed |
| advance_days_required | integer | 0–180 | 0 | Must book at least this many days before departure |
| weekend_stay_required | boolean | — | false | Policy requires a Saturday night stay for lowest fare |
| approval_threshold_cents | integer | ≥ 0 | 50000 | Trips exceeding this total require manager approval (in cents) |
| active | boolean | — | true | Whether policy is currently enforced |
| created | datetime | Auto-set | — | When policy was created |

### FlightSegment
**Purpose**: A single flight leg within a traveler's itinerary. Not a booking itself — represents a planned or booked flight.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Prefix: `flt_`, auto-generated | — | Unique identifier |
| booking_id | string | Foreign key → Booking, nullable | null | Booking this segment belongs to |
| status | string | One of: pending, confirmed, waitlisted, ticketed, checked_in, boarded, no_show, cancelled, schedule_changed | pending | Current GDS-style status |
| airline | string | IATA 2-letter code | — | Marketing airline (e.g., "AA", "BA") |
| flight_number | string | Pattern: [A-Z0-9]{1,4} | — | Flight number (e.g., "476") |
| departure_iata | string | 3-letter IATA code | — | Departure airport |
| arrival_iata | string | 3-letter IATA code | — | Arrival airport |
| departure_datetime | datetime | Must be in the future at creation | — | Scheduled departure (local time) |
| arrival_datetime | datetime | Must be after departure | — | Scheduled arrival (local time) |
| fare_class | string | One of: J, C, D, I, W, Y, B, M, H, Q, K, L, U, T, E | Y | Booking fare class |
| cabin | string | One of: economy, premium_economy, business, first | economy | Travel cabin |
| fare_name | string | Max 60 chars | STANDARD | Branded fare name (e.g., "LITE", "STANDARD", "FLEX") |
| refundable | boolean | — | false | Whether fare is refundable |
| changeable | boolean | — | false | Whether changes are allowed without penalty |
| base_price_cents | integer | ≥ 0 | — | Base fare before taxes/fees |
| tax_fees_cents | integer | ≥ 0 | 0 | Taxes and carrier-imposed fees |
| total_price_cents | integer | ≥ 0 | — | base_price + tax/fees |
| currency | string | ISO 4217, 3 chars | USD | Price currency |
| last_ticketing_date | date | nullable | null | Deadline to ticket before auto-cancel |
| instant_ticketing_required | boolean | — | false | Must ticket immediately on booking |
| pnr_reference | string | 6 alphanumeric chars, nullable | null | GDS booking reference code |
| ticket_number | string | Max 14 chars, nullable | null | E-ticket number once issued |
| created | datetime | Auto-set | — | When segment was created |
| updated | datetime | Auto-updated | — | Last modification timestamp |

### HotelStay
**Purpose**: A hotel reservation segment within a trip itinerary.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Prefix: `htl_`, auto-generated | — | Unique identifier |
| booking_id | string | Foreign key → Booking, nullable | null | Booking this stay belongs to |
| status | string | One of: pending, confirmed, cancelled, no_show, checked_in, checked_out | pending | Current booking status |
| hotel_name | string | Max 200 chars | — | Name of the hotel property |
| hotel_chain_code | string | 2-letter chain code (e.g., "CY" for Courtyard) | — | GDS chain code |
| hotel_property_id | string | Max 20 chars | — | Property ID within chain |
| check_in_date | date | — | — | Check-in date |
| check_out_date | date | Must be after check_in_date | — | Check-out date |
| room_type | string | Max 100 chars | Standard Room | Description of room |
| nightly_rate_cents | integer | ≥ 0 | — | Price per night |
| total_nights | integer | 1–30 | — | Number of nights |
| total_price_cents | integer | ≥ 0 | — | Total stay cost |
| currency | string | ISO 4217, 3 chars | USD | Price currency |
| confirmation_number | string | Max 20 chars, nullable | null | Hotel provider confirmation code |
| cancellation_policy | string | Max 500 chars | Free cancellation up to 24h before | Hotel's cancellation/penalty policy |
| created | datetime | Auto-set | — | When created |
| updated | datetime | Auto-updated | — | Last modification |

### Booking
**Purpose**: A container for one or more itinerary segments that represents a complete trip booking. This is the central entity.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Prefix: `bkg_`, auto-generated | — | Unique identifier |
| company_id | string | Foreign key → Company | — | Company that owns the booking |
| traveler_id | string | Foreign key → Traveler | — | Traveler who will travel |
| manager_id | string | Foreign key → Traveler, nullable | null | Manager who approved (set on approval) |
| status | string | One of: draft, pending_approval, approved, booked, in_progress, completed, cancelled, partially_cancelled | draft | Overall booking lifecycle status |
| total_price_cents | integer | ≥ 0 | — | Sum of all segment totals |
| currency | string | ISO 4217, 3 chars | USD | Booking currency |
| purpose | string | Max 500 chars | Business trip | Trip description |
| cost_center | string | Max 50 chars, nullable | null | Cost center to charge |
| approval_request_id | string | Foreign key → ApprovalRequest, nullable | null | Link to approval request if triggered |
| created | datetime | Auto-set | — | When booking was created |
| updated | datetime | Auto-updated | — | Last modification |
| metadata | dict | Max 20 keys | {} | Arbitrary data |

### ApprovalRequest
**Purpose**: Tracks the lifecycle of managerial approval when a booking exceeds the policy threshold or when policy requires pre-approval.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Prefix: `apr_`, auto-generated | — | Unique identifier |
| booking_id | string | Foreign key → Booking | — | Booking needing approval |
| requester_id | string | Foreign key → Traveler | — | Traveler requesting |
| approver_id | string | Foreign key → Traveler, nullable | null | Assigned approver |
| status | string | One of: pending, approved, rejected, escalated, withdrawn | pending | Approval lifecycle |
| reason | string | Max 1000 chars, nullable | null | Traveler's justification |
| rejection_reason | string | Max 500 chars, nullable | null | Why it was rejected |
| escalated_to_id | string | Foreign key → Traveler, nullable | null | Higher authority if escalated |
| created | datetime | Auto-set | — | When created |
| decided_at | datetime | nullable | null | When approved/rejected |
| expires_at | datetime | 72 hours from creation | — | Auto-expiry if no decision |

### Itinerary
**Purpose**: A read-only projection of a trip's segments grouped by date/order. Used for display and audit.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | Prefix: `itn_`, auto-generated | — | Unique identifier |
| booking_id | string | Foreign key → Booking | — | Parent booking |
| traveler_id | string | Foreign key → Traveler | — | Traveler |
| departure_date | date | — | — | Trip start date |
| return_date | date | — | — | Trip end date |
| total_segments | integer | ≥ 1 | — | Count of flight + hotel segments |
| total_cost_cents | integer | ≥ 0 | — | Sum of all segment costs |
| currency | string | ISO 4217, 3 chars | USD | Currency |
| status | string | Mirrors booking.status | — | Convenience status field |

---

# 6. Tools

### search_flights
**Parameters**: 
- `origin_iata` (string, required) — Departure airport code (3-letter IATA)
- `destination_iata` (string, required) — Arrival airport code
- `departure_date` (string, required) — Date in YYYY-MM-DD format
- `return_date` (string, optional) — Return date for round trips
- `adults` (integer, default: 1, min: 1, max: 9) — Number of adult passengers
- `cabin` (string, default: "economy") — One of: economy, premium_economy, business, first
- `non_stop` (boolean, default: false) — Only direct flights
- `max_results` (integer, default: 10, max: 50) — Max offers to return

**Behavior**: Searches a simulated GDS inventory of flights matching the criteria. Returns a list of `FlightOffer` objects (each with id, airline, flight_number, departure/arrival times, cabin, fare_class, price breakdown, refundability, changeability, last_ticketing_date, and number_of_bookable_seats). Offers are sorted by total price ascending.

**Returns**: List of flight offer objects (not stored — ephemeral search results).

**Errors**: `INVALID_IATA_CODE` if origin/destination not found; `NO_FLIGHTS_FOUND` if no matching flights; `DATES_IN_PAST` if departure_date is before current date; `INVALID_PASSENGER_COUNT` if adults < 1 or > 9.

### search_hotels
**Parameters**:
- `city_iata` (string, required) — City IATA code (3 letters)
- `check_in_date` (string, required) — Check-in date (YYYY-MM-DD)
- `check_out_date` (string, required) — Check-out date, must be after check-in
- `rooms` (integer, default: 1, min: 1, max: 5) — Number of rooms
- `adults` (integer, default: 1, min: 1, max: 6) — Adults per room
- `max_results` (integer, default: 10, max: 30) — Max offers

**Behavior**: Searches hotel availability by city. Returns list of `HotelOffer` objects (hotel name, chain code, property ID, room type, nightly rate, total, cancellation policy). Sorted by total price ascending.

**Returns**: List of hotel offer objects (ephemeral — not stored).

**Errors**: `INVALID_CITY_CODE`; `NO_HOTELS_FOUND`; `DATES_INVALID` if check_out <= check_in or dates in past.

### create_booking
**Parameters**:
- `company_id` (string, required) — Owning company
- `traveler_id` (string, required) — Traveler making the booking
- `segments` (list[dict], required) — Array of segment objects, each with:
  - `type` (string) — "flight" or "hotel"
  - For flights: `offer_id` (string, from search_flights), `fare_class` (string, optional)
  - For hotels: `offer_id` (string, from search_hotels)
- `purpose` (string, optional) — Trip description
- `cost_center` (string, optional) — Cost center code

**Behavior**: 
1. Validates company, traveler, and all segment offer IDs exist and are still bookable (seats available).
2. Checks applicable TravelPolicy rules: cabin allowance, max price per segment, preferred/blacklisted airlines, advance booking days, weekend stay requirement.
3. Computes total price from all segments.
4. If total > policy.approval_threshold_cents OR policy requires pre-approval, sets status to `pending_approval` and auto-creates an ApprovalRequest routed to the traveler's manager. Returns booking with approval_request_id.
5. Otherwise sets status to `booked`, assigns PNR references to flight segments (6-char alphanumeric), hotel confirmation numbers, and sets last_ticketing_date for flights as T-1 day before departure.
6. If `instant_ticketing_required` is true on any flight segment, auto-ticketing occurs (sets status to `ticketed`, generates ticket_number).

**Returns**: The created Booking object with all segments populated.

**Errors**: `COMPANY_NOT_FOUND`; `TRAVELER_NOT_FOUND`; `OFFER_EXPIRED` if an offer is no longer bookable; `POLICY_VIOLATION` with details (e.g., "Cabin class business not allowed by policy"); `TRAVELER_INACTIVE`; `UNMET_ADVANCE_BOOKING`; `SEGMENT_PRICE_EXCEEDS_POLICY_MAX`.

### create_booking_with_approval
**Parameters**:
- Same as `create_booking` plus:
- `approval_override` (boolean, default: false) — If true, forces `pending_approval` regardless of amount

**Behavior**: Identical to `create_booking` but if the booking would normally be auto-approved (under threshold), it still creates an ApprovalRequest when `approval_override=true`. Otherwise behaves identically.

**Returns**: Booking + ApprovalRequest objects.

**Errors**: Same as `create_booking`.

### approve_booking
**Parameters**:
- `approval_request_id` (string, required) — Approval request to act on
- `decision` (string, required) — "approved" or "rejected"
- `rejection_reason` (string, optional) — Required if decision is "rejected"
- `escalate` (boolean, default: false) — If true and approver wants to defer, escalates to higher authority

**Behavior**:
1. If approved: sets approval status to `approved`, booking status to `booked`, assigns PNR/confirmation numbers, handles ticketing deadlines.
2. If rejected: sets status to `rejected`, booking status remains `draft`, segments are released.
3. If escalated: sets status to `escalated`, sets `escalated_to_id` to the approver's manager (if any). If no higher manager, escalation is denied.

**Returns**: Updated ApprovalRequest and Booking.

**Errors**: `APPROVAL_NOT_FOUND`; `ALREADY_DECIDED`; `NOT_AUTHORIZED` if the acting user is not the assigned approver; `NO_ESCALATION_PATH` if escalation requested but no higher manager exists; `REJECTION_REASON_REQUIRED`.

### cancel_booking
**Parameters**:
- `booking_id` (string, required) — Booking to cancel
- `segment_ids` (list[string], optional) — Cancel only specific segments; null = cancel all
- `reason` (string, optional) — One of: "traveller_request", "schedule_change", "policy_violation"

**Behavior**:
1. Checks cancellation rules per segment fare class (refundable vs. nonrefundable, change/cancel fees).
2. If cancelling all segments: booking status → `cancelled`.
3. If cancelling some segments: booking status → `partially_cancelled`.
4. Computes penalties: nonrefundable fares forfeit base fare; refundable fares charge a cancellation fee based on how close to departure (0–24h: 100% penalty; 24h–7d: 50% of base; 7d+: no penalty if refundable).
5. Updates flight segment status to `cancelled` and releases inventory.
6. If any segments were ticketed, voids the ticket.

**Returns**: Updated Booking with segment statuses and a `cancellation_summary` dict showing refund amounts and penalties.

**Errors**: `BOOKING_NOT_FOUND`; `BOOKING_ALREADY_CANCELLED`; `SEGMENT_NOT_FOUND`; `CANCELLATION_WINDOW_CLOSED` for segments already flown; `INVALID_REASON`.

### change_flight
**Parameters**:
- `segment_id` (string, required) — Flight segment to change
- `new_offer_id` (string, required) — New flight offer from search_flights
- `reason` (string, optional) — Reason for change

**Behavior**:
1. Validates segment is changeable (fare class allows changes).
2. Validates new offer is on same route (same origin/destination) and same date or later.
3. Computes fare difference (new_total - old_total). If positive, traveler owes difference. If negative, may or may not be refunded depending on fare rules.
4. Applies change fee if applicable (non-changeable fares incur a penalty; changeable fares have no fee but fare difference applies).
5. Cancels old segment, creates new flight segment with same booking_id, status `confirmed`.
6. Updates booking total_price_cents.

**Returns**: Updated Booking with old segment cancelled and new segment added, plus a `change_summary` with fare difference, change fee, and net amount due.

**Errors**: `SEGMENT_NOT_FOUND`; `SEGMENT_NOT_CHANGEABLE`; `SEGMENT_ALREADY_FLOWN`; `INVALID_NEW_OFFER` if route doesn't match; `OFFER_EXPIRED`.

### retrieve_booking
**Parameters**:
- `booking_id` (string, required) — Booking to retrieve

**Behavior**: Returns the full Booking object with all associated segments (flight + hotel), approval request (if any), and computed totals.

**Returns**: Booking object (with nested segments and approval_request_id).

**Errors**: `BOOKING_NOT_FOUND`.

### list_bookings
**Parameters**:
- `company_id` (string, optional) — Filter by company
- `traveler_id` (string, optional) — Filter by traveler
- `status` (string, optional) — Filter by booking status
- `date_from` (string, optional) — Earliest departure date
- `date_to` (string, optional) — Latest departure date
- `limit` (integer, default: 20, max: 100) — Max results
- `offset` (integer, default: 0) — Pagination offset

**Behavior**: Lists bookings with filters and pagination, sorted by created date descending.

**Returns**: List of Booking objects (without full segment details; includes summary count).

**Errors**: None.

### manage_traveler
**Parameters**:
- `traveler_id` (string, required) — Traveler to update
- `first_name` (string, optional) — New first name
- `last_name` (string, optional) — New last name
- `email` (string, optional) — New email
- `phone` (string, optional) — New phone
- `department` (string, optional) — New department
- `cost_center` (string, optional) — New cost center
- `preferred_cabin` (string, optional) — New cabin preference
- `loyalty_airline` (string, optional) — New airline loyalty
- `loyalty_number` (string, optional) — New loyalty number
- `manager_id` (string, optional) — New manager
- `active` (boolean, optional) — Set active/inactive

**Behavior**: Updates traveler fields. If setting inactive and traveler has active bookings, fails with warning.

**Returns**: Updated Traveler object.

**Errors**: `TRAVELER_NOT_FOUND`; `HAS_ACTIVE_BOOKINGS` if deactivating with active bookings; `MANAGER_NOT_FOUND`; `DUPLICATE_EMAIL`.

### create_traveler
**Parameters**: first_name, last_name, email, phone (optional), department (optional), cost_center (optional), preferred_cabin (optional), manager_id (optional), company_id (required), role (default: "employee").

**Behavior**: Creates a new traveler for the given company. Auto-generates ID (prefix `trav_`).

**Returns**: Created Traveler.

**Errors**: `COMPANY_NOT_FOUND`; `MANAGER_NOT_FOUND`; `EMAIL_EXISTS`; `INVALID_ROLE`.

### update_travel_policy
**Parameters**:
- `policy_id` (string, required) — Policy to update
- Any policy field (optional) — Fields to change

**Behavior**: Updates the travel policy. Changes apply to new bookings only (existing bookings are grandfathered).

**Returns**: Updated TravelPolicy.

**Errors**: `POLICY_NOT_FOUND`; `INVALID_CABIN_LIST`; `INVALID_AIRLINE_CODE`.

### get_travel_policy
**Parameters**:
- `policy_id` (string, required) — Policy to retrieve
- `company_id` (string, optional) — If provided without policy_id, returns the applicable policy for the company

**Behavior**: Retrieves a specific policy or the effective policy for a company.

**Returns**: TravelPolicy object.

**Errors**: `POLICY_NOT_FOUND`.

### approve_booking (see above)

### cancel_booking (see above)

### ticket_segment
**Parameters**:
- `segment_id` (string, required) — Flight segment to ticket

**Behavior**: Issues an e-ticket for a confirmed flight segment. Requires `last_ticketing_date` not to have passed. Sets status to `ticketed`, generates a ticket number (13-digit format: 3-digit airline prefix + 10-digit serial).

**Returns**: Updated FlightSegment with ticket_number and status.

**Errors**: `SEGMENT_NOT_FOUND`; `SEGMENT_NOT_TICKETABLE` if not in `confirmed` status; `TICKETING_DEADLINE_PASSED`; `ALREADY_TICKETED`.

---

# 7. Complexity Design

## Resource Lifecycles and State Machines

### FlightSegment State Machine
```
                                  ┌──────────────────┐
                                  │     pending      │
                                  └────────┬─────────┘
                                           │ create_booking
                                           ▼
                                  ┌──────────────────┐
                         ┌───────│    confirmed     │◄──────────────┐
                         │       └────────┬─────────┘               │
                         │                │ ticket_segment          │
                         │                ▼                         │
                         │       ┌──────────────────┐               │
                         │       │    ticketed      │               │
                         │       └────────┬─────────┘               │
                         │                │ (departure day)         │
                         │                ▼                         │
                         │       ┌──────────────────┐               │
                         │       │   checked_in     │               │
                         │       └────────┬─────────┘               │
                         │                │ (flight departs)        │
                         │                ▼                         │
                         │       ┌──────────────────┐               │
                         │       │    boarded       │               │
                         │       └────────┬─────────┘               │
                         │                │                         │
                         │                ▼                         │
                         │       ┌──────────────────┐               │
                         │       │   completed      │               │
                         │       └──────────────────┘               │
                         │                                           │
                         │  cancel_booking / change_flight          │
                         └─────────────────or───────────────────────┘
                                           │
                                           ▼
                                  ┌──────────────────┐
                                  │    cancelled     │
                                  └──────────────────┘

Also from pending/confirmed: schedule_change → status stays confirmed but times/dates updated.
Also from confirmed/ticketed (no-show on day): → no_show
Waitlisted state: pending → waitlisted (if no seats) → confirmed (when seats free up) or cancelled
```

### Booking State Machine
```
draft ──(auto-approved)──► booked ──(all segments completed)──► completed
  │                           │
  │                           ├──(partial cancel)──► partially_cancelled
  │                           │
  │                           └──(full cancel)──► cancelled
  │
  └──(needs approval)──► pending_approval ──(approved)──► booked
                              │                │
                              ├──(rejected)────┘
                              │
                              └──(withdrawn)──► draft
```

### ApprovalRequest State Machine
```
pending ──(approved)──► approved
  │
  ├──(rejected)──► rejected
  │
  ├──(escalated)──► escalated ──(approved)──► approved
  │                     │
  │                     └──(rejected)──► rejected
  │
  ├──(withdrawn)──► withdrawn
  │
  └──(72h expiry)──► expired (auto-rejected)
```

### HotelStay State Machine
```
pending ──(booked)──► confirmed ──(check-in)──► checked_in ──(check-out)──► checked_out
  │                      │
  └──(cancelled)──► cancelled
                         │
                         └──(no-show)──► no_show
```

## Rules

**R1 — Policy enforcement on booking creation**: When `create_booking` is called, the system evaluates the applicable TravelPolicy against every segment. If any segment's cabin class is not in `allowed_cabins`, the booking is rejected with a `POLICY_VIOLATION` error specifying which segment and what rule was violated. The traveler sees the reason and must adjust their selection before retrying.

**R2 — Approval threshold triggers**: When a booking's `total_price_cents` exceeds the company's `require_approval_above` OR the applicable policy's `approval_threshold_cents` (whichever is lower), the booking is placed in `pending_approval` status instead of `booked`. An ApprovalRequest is automatically created and routed to the traveler's manager. The booking cannot proceed until the manager approves. This models the real-world scenario where a VP of Sales cannot book a $3,000 business-class ticket to Tokyo without their director's sign-off.

**R3 — Ticketing deadline enforcement**: Each flight segment has a `last_ticketing_date`. If a segment remains in `confirmed` status past this date, it is automatically cancelled (status → `cancelled`) and the inventory is released. If the booking has no remaining ticketed flights, the entire booking is cancelled. This models real GDS behavior where airlines release unpurchased inventory after the ticketing deadline.

**R4 — 24-hour risk-free cancellation window**: Per US DOT regulations modeled in the environment, any flight segment booked more than 7 days before departure can be cancelled within 24 hours of booking for a full refund with no penalty. After the 24-hour window, cancellation/change fees apply per fare rules. This creates a tactical decision for the agent: if plans are uncertain, act within the first 24 hours.

**R5 — Cascading cancellation penalties**: When a flight segment is cancelled:
- **Nonrefundable fares** (fare_name = "LITE", "NOBAG", "STANDARD" with refundable=false): Forfeit the entire base fare. Taxes/fees are refunded if carrier policy allows.
- **Refundable fares** (refundable=true): Forfeit a cancellation fee: 100% of base if cancelled within 24h of departure; 50% of base if 24h–7 days before departure; $0 if 7+ days before departure.
- **Partially used itineraries**: If one segment of a multi-segment itinerary is cancelled, the remaining segments may need re-pricing (a partial cancellation can break the fare marriage).

**R6 — Fare difference on changes**: When `change_flight` is called, the system computes the fare difference between the old and new flight. If the new fare is higher, the traveler must pay the difference. If the new fare is lower, the difference is forfeited (nonrefundable) or credited (refundable fares). Change fees stack on top of fare differences.

**R7 — Auto-escalation of approval**: If an ApprovalRequest remains `pending` for 72 hours after creation, it auto-expires (status → `expired`) and the booking returns to `draft`. If the requesting traveler wants to proceed, they must re-initiate. This prevents stale approvals from blocking the system.

**R8 — Manager cannot approve own booking**: If the traveler's manager_id equals the traveler's own ID (self-manager), or if the traveler is an admin/manager role, the approval request must still be routed, but an admin-level Traveler from the same company must approve. Prevents self-dealing on expense approvals.

**R9 — Schedule change re-accommodation**: If an airline changes a flight's schedule (a simulated event that can be triggered for testing), affected FlightSegments have their `status` set to `schedule_changed`. The traveler must either accept the new times (status back to `confirmed`) or cancel without penalty. This models real schedule change rules where passengers are entitled to a refund when the airline significantly changes departure/arrival times.

## Dependencies

**D1 — Traveler → Company existence**: No Traveler can be created or managed without a valid Company. When a Company is deleted (inactive), all its Travelers are deactivated and no new bookings can be made.

**D2 — Booking → Traveler active status**: A booking cannot be created for an inactive Traveler (`active=false`). This models real-world scenarios where terminated employees should not be able to book travel.

**D3 — Segment → Booking owned**: FlightSegments and HotelStays belong exclusively to a single Booking. They cannot be transferred between bookings. If a traveler wants to rebook on a different trip, the old segment must be cancelled (with penalties) and a new one created.

**D4 — ApprovalRequest → Booking lifecycle coupling**: An ApprovalRequest in `pending` status blocks the associated Booking from transitioning to `booked`. Rejecting the request transitions the Booking back to `draft` and releases all segment holds (reducing `numberOfBookableSeats` back to their original count). The Booking and ApprovalRequest are thus tightly coupled — one cannot exist without the other during the approval cycle.

**D5 — Flight segment → Fare class availability**: When `create_booking` or `change_flight` references a flight offer, the offer's `numberOfBookableSeats` at the requested fare class must be ≥ 1. The system decrements this counter on successful booking and increments on cancellation. If seats reach 0, the offer is no longer bookable. This enforces realistic inventory constraints.

**D6 — Hotel stay dates must align with trip**: When a Booking contains both flight segments and hotel stays, the hotel check-in date must be on or after the arrival date of the inbound flight, and check-out must be on or before the departure date of the outbound flight (for round trips). This ensures temporal coherence of the itinerary.

**D7 — Change preserves route and date proximity**: When `change_flight` is used, the new flight must serve the same origin and destination airports (not just the same city), and the new departure date must be within ±3 days of the original departure date. This prevents travelers from using a change to completely reroute their trip.

**D8 — Approval chain must form a valid hierarchy**: When creating an ApprovalRequest, the system verifies that the assigned approver (the traveler's manager) is a valid Traveler in the same company and has `role` of at least "manager". The escalation path traces up the manager chain: traveler → manager → manager's manager → ... up to admin. Circular references in the management chain are rejected.

## Constraints

**C1 — Maximum segments per booking**: A single booking cannot have more than 8 segments (flights + hotels combined). This models real GDS limits (Amadeus allows up to 6 origin-destination pairs in multi-city, Travelport up to ~10 segments). Prevents abuse and keeps itineraries manageable.

**C2 — Maximum trip duration**: A booking's combined duration (from earliest departure to latest arrival across all segments) cannot exceed 30 calendar days. This models typical corporate travel policy limits for a single trip authorization.

**C3 — Advance booking window**: Flight segments cannot be booked less than 2 hours before departure or more than 365 days before departure. Hotel stays cannot be booked more than 365 days in advance. This models real airline and hotel inventory release schedules.

**C4 — Hotel minimum/maximum stay**: A hotel stay must be at least 1 night and cannot exceed 30 nights per booking. This matches real hotel booking system constraints.

**C5 — Cabin downgrade restriction on change**: When using `change_flight`, the new flight's cabin must be the same or higher than the old flight's cabin. A traveler who booked business class cannot change to economy without cancelling and rebooking (which incurs full cancellation penalties on the original fare). This prevents policy circumvention.

**C6 — Price escalation cap on approval**: If a booking is in `pending_approval` status and the traveler attempts to `create_booking` again with a higher total price (by adding segments or upgrading cabin), the new total cannot exceed the old total by more than 20%. This prevents a traveler from getting partial approval and then inflating the cost.

**C7 — Active booking limit per traveler**: A single Traveler cannot have more than 3 bookings in `booked` or `in_progress` status at the same time (for overlapping dates) or more than 10 total active bookings. This models responsible corporate travel limits and prevents booking hoarding.

**C8 — PNR code uniqueness**: The 6-character PNR reference codes assigned to flight segments must be unique across the entire system and remain unique for at least 90 days after the segment's completion date. Codes use base-36 (A-Z, 0-9) with randomly generated sequences, avoiding profanity and similar-looking characters (0/O, 1/I/L).

**C9 — Currency consistency**: All segments within a single booking must use the same currency. If a search returns results in a different currency, the system converts at a simulated exchange rate. This prevents multi-currency confusion in a single booking.

**C10 — Single airline ticketing constraint**: All flight segments in a booking must be issued on a single airline ticket (same `validatingAirlineCode`). If segments from different airlines are booked, interline agreements must exist (simulated as a "codeshare" flag on the offer). This models real-world ticketing where a single e-ticket covers all segments of an itinerary.

---

# 8. Reference Data

## Airports (IATA codes) — 20 entries

| IATA | Airport Name | City | Country | Timezone |
|---|---|---|---|---|
| JFK | John F Kennedy International | New York | US | America/New_York |
| LHR | London Heathrow | London | GB | Europe/London |
| CDG | Charles de Gaulle | Paris | FR | Europe/Paris |
| NRT | Narita International | Tokyo | JP | Asia/Tokyo |
| SIN | Changi International | Singapore | SG | Asia/Singapore |
| DXB | Dubai International | Dubai | AE | Asia/Dubai |
| HKG | Hong Kong International | Hong Kong | HK | Asia/Hong_Kong |
| FRA | Frankfurt International | Frankfurt | DE | Europe/Berlin |
| SFO | San Francisco International | San Francisco | US | America/Los_Angeles |
| ORD | Chicago O'Hare | Chicago | US | America/Chicago |
| AMS | Amsterdam Schiphol | Amsterdam | NL | Europe/Amsterdam |
| SYD | Sydney Kingsford Smith | Sydney | AU | Australia/Sydney |
| ICN | Incheon International | Seoul | KR | Asia/Seoul |
| DEL | Indira Gandhi International | Delhi | IN | Asia/Kolkata |
| BKK | Suvarnabhumi | Bangkok | TH | Asia/Bangkok |
| PEK | Beijing Capital | Beijing | CN | Asia/Shanghai |
| MUC | Munich International | Munich | DE | Europe/Berlin |
| MAD | Madrid Barajas | Madrid | ES | Europe/Madrid |
| FCO | Leonardo da Vinci–Fiumicino | Rome | IT | Europe/Rome |
| LAX | Los Angeles International | Los Angeles | US | America/Los_Angeles |

## Airlines (IATA codes) — 20 entries

| IATA | ICAO | Airline Name | Country | Alliance |
|---|---|---|---|---|
| AA | AAL | American Airlines | US | oneworld |
| UA | UAL | United Airlines | US | Star Alliance |
| DL | DAL | Delta Air Lines | US | SkyTeam |
| BA | BAW | British Airways | GB | oneworld |
| LH | DLH | Lufthansa | DE | Star Alliance |
| AF | AFR | Air France | FR | SkyTeam |
| SQ | SIA | Singapore Airlines | SG | Star Alliance |
| EK | UAE | Emirates | AE | None |
| QR | QTR | Qatar Airways | QA | oneworld |
| CX | CPA | Cathay Pacific | HK | oneworld |
| JL | JAL | Japan Airlines | JP | oneworld |
| KE | KAL | Korean Air | KR | SkyTeam |
| NH | ANA | All Nippon Airways | JP | Star Alliance |
| IB | IBE | Iberia | ES | oneworld |
| AZ | AZA | ITA Airways | IT | SkyTeam |
| TK | THY | Turkish Airlines | TR | Star Alliance |
| KL | KLM | KLM Royal Dutch Airlines | NL | SkyTeam |
| AY | FIN | Finnair | FI | oneworld |
| VS | VIR | Virgin Atlantic | GB | SkyTeam |
| AC | ACA | Air Canada | CA | Star Alliance |

## Hotel Chains (GDS chain codes) — 10 entries

| Chain Code | Brand | Parent Company | Scale |
|---|---|---|---|
| CY | Courtyard by Marriott | Marriott | Midscale |
| MR | Marriott Hotels | Marriott | Upper Upscale |
| HI | Hilton Hotels | Hilton | Upscale |
| HH | Hampton by Hilton | Hilton | Upper Midscale |
| IC | InterContinental | IHG | Luxury |
| CP | Holiday Inn | IHG | Upper Midscale |
| HY | Hyatt Regency | Hyatt | Upscale |
| BC | Best Western | Best Western | Midscale |
| AC | Accor Hotels | Accor | Various |
| WW | Wyndham Worldwide | Wyndham | Various |

## Cabin Classes mapped to Fare Class Codes

| Cabin | Typical Fare Classes | Refundable Variants | Changeable Variants |
|---|---|---|---|
| economy | Y, B, M, H, Q, K, L, U, T, E | Y (full fare), B | Y, B, M |
| premium_economy | W, S, A | W | W, S |
| business | J, C, D, I | J, C | J, C, D |
| first | F, P, R | F, P | F, P |

## Simulated Exchange Rates (base: USD)

| Currency | Code | Rate per 1 USD |
|---|---|---|
| US Dollar | USD | 1.00 |
| Euro | EUR | 0.92 |
| British Pound | GBP | 0.79 |
| Japanese Yen | JPY | 149.50 |
| Singapore Dollar | SGD | 1.34 |
| Swiss Franc | CHF | 0.88 |
| Australian Dollar | AUD | 1.53 |
| Canadian Dollar | CAD | 1.36 |
| Thai Baht | THB | 35.80 |
| Indian Rupee | INR | 83.20 |

## Sample Flight Inventory — 10 routes

| Origin | Destination | Airline | Flight# | Dep | Arr | Cabin | FareClass | FareName | Base(USD) | Refundable | Changeable |
|---|---|---|---|---|---|---|---|---|---|---|---|
| JFK | LHR | BA | 178 | 21:00 | 09:00+1 | business | J | BUSINESS FLEX | 3200 | true | true |
| JFK | LHR | BA | 178 | 21:00 | 09:00+1 | economy | M | STANDARD | 680 | true | true |
| JFK | LHR | BA | 178 | 21:00 | 09:00+1 | economy | Q | LITE | 420 | false | false |
| SFO | NRT | UA | 837 | 11:00 | 14:00+1 | business | C | BUSINESS | 2800 | true | true |
| SFO | NRT | UA | 837 | 11:00 | 14:00+1 | economy | Y | FULL FLEX | 1200 | true | true |
| SFO | NRT | UA | 837 | 11:00 | 14:00+1 | economy | H | STANDARD | 850 | false | true |
| SIN | SYD | SQ | 221 | 07:30 | 16:55 | premium_economy | W | PREFERRED | 980 | true | true |
| SIN | SYD | SQ | 221 | 07:30 | 16:55 | economy | K | VALUE | 520 | false | false |
| CDG | JFK | AF | 8 | 10:00 | 12:30 | business | J | BUSINESS FLEX | 3400 | true | true |
| LHR | DXB | EK | 2 | 14:30 | 00:30+1 | first | F | FIRST SUITE | 5800 | true | true |

---

# 9. Sources

| URL | What It Contributed |
|---|---|
| https://developers.amadeus.com/self-service/apis-docs/guides/developer-guides/resources/flights/ | Full Amadeus flight API catalog: Flight Offers Search (GET/POST), Flight Offers Price, Flight Create Orders, Seatmap Display, Branded Fares Upsell — request/response structures, parameters, and booking flow |
| https://blog.postman.com/how-to-book-flight-amadeus-apis-postman/ | Step-by-step Amadeus booking tutorial showing the three-step flow (Search → Price → Book) with real JSON examples for each API call |
| https://context7.com/amadeus4dev/amadeus-open-api-specification/llms.txt | Consolidated Amadeus API spec with all endpoints: flight offers search, hotel search, hotel booking, flight booking, authentication, reference data — detailed request/response schemas |
| https://amadeus4dev.github.io/amadeus-python/_modules/amadeus/booking/_flight_orders.html | Python SDK source code for FlightOrders.post(), confirming the flight-offer + travelers request body structure |
| https://developers.perk.com/llms.txt | TravelPerk API documentation index: trips, bookings, users (SCIM), cost centers, invoices, approval processes |
| https://developers.perk.com/docs/rest-api | TravelPerk REST API base domain, invoice profiles, invoices, users, trips, bookings, cost centers |
| https://travelperk.com/en-us/travel-solutions/policies-approvals | TravelPerk policy enforcement and approval workflow: automated travel policies, in-app approvals, line-manager vs. approver-based models |
| https://developers.perk.com/docs/manage-approval-processes-through-scim | Two types of approval processes: line-manager-based and approvers-based, with SCIM integration for routing |
| https://www.altexsoft.com/blog/pnr-explained/ | Deep PNR explanation: mandatory elements (PRINT: Phone, Received from, Itinerary, Name, Ticketing), optional elements, lifecycle (data collection → CRS → PNR generation → reference assignment → updates → archiving), passive segments, synchronization |
| https://support.travelport.com/webhelp/uapi/Content/Air/Shared_Air_Topics/PNR_Status_Codes.htm | Complete GDS PNR status code table — 60+ codes (HK=confirmed, KK=carrier confirmed, HL=waitlist, HX=cancel, SB=standby boarded, etc.) |
| https://www.transportation.gov/individuals/aviation-consumer-protection/refunds | US DOT 24-hour refund rule — airlines must hold reservation for 24h or provide full refund if cancelled within 24h of booking |
| https://github.com/amadeus4dev/data-collection/blob/master/data/hotelchains.md | Amadeus hotel chain codes reference — chain codes like CY (Courtyard), MR (Marriott), HI (Hilton) |
| https://www.oag.com/airport-codes | OAG mega-hub airport code glossary for reference data |
| https://www.aviationhunt.com/airline-codes/ | Comprehensive IATA airline codes list with airline names, countries, and alliances |
| https://en.wikipedia.org/wiki/List_of_airline_codes | IATA/ICAO airline code mapping for reference data verification |
| https://www.concur.com/products/concur-request | SAP Concur Request: pre-travel approval workflows, policy compliance automation |
| https://help.sap.com/docs/CONCUR_REQUEST | SAP Concur Request approval flow: book-then-approve and approve-then-book models |
| https://www.altexsoft.com/blog/sabre-api-integration/ | Sabre GDS API integration: EnhancedAirBook, PassengerDetails, booking creation flow, PNR management |
| https://support.travelport.com/webhelp/uapi/uapi.htm | Travelport Universal API: air, hotel, car, rail booking with ancillary services, multi-leg itinerary management |
| https://www.altexsoft.com/blog/airline-ticketing/ | Airline ticketing process: e-ticket issuance, TST records, ticket numbers, voiding, exchanges |