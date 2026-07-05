# CinemaPro — Movie Theater Ticket Booking & Concessions Platform

## 1. Existing-Environment Analysis

All five existing environments sit in the **travel** domain and follow a **search → price → book → manage → cancel** lifecycle:

| Environment | Domain | Core Resources | Unique Complexity |
|---|---|---|---|
| **FlightHub** | travel | FlightOffer, FlightOrder, Traveler | Offer expiry, price changes, traveler composition, document validity, cancellation penalty tiers |
| **CarRental** | travel | VehicleOffer, RentalBooking, Driver | Young-driver surcharges, coverage hierarchy, equipment availability, fuel policies, one-way fees |
| **HotelBooking** | travel | Rate, Booking, Pax | BOOKABLE vs RECHECK rates, cancellation policy tiers, room occupancy limits, multi-room bookings |
| **RailConnect** | travel | Offer, Booking, Ticket, SeatMap | Fare families, railcard discounts, seat reservation, operator-specific rules, change vs refund policies |
| **TravelGuard** | travel | PolicyQuote, Policy, Claim | Age-based surcharges, destination risk zones, CFAR windows, pre-existing condition rules, claims lifecycle |

**What is covered**: The travel domain is saturated with booking systems for flights, hotels, cars, rail, and insurance.

**What is missing**:
1. **Domain diversity** — Every environment is travel. Domains like **film**, **finance**, **health**, **legal**, **gaming**, and **energy** are entirely untouched.
2. **Multi-component retail** — No environment combines tickets with add-on merchandise/concessions in a single order.
3. **Session-based inventory** — All existing systems use date-range inventory (check-in/check-out, departure/arrival). No system models fixed-time-slot inventory with seat-level specificity.
4. **Age-restricted admission** — No environment enforces admission policies based on content ratings or customer age.
5. **Seat-level pricing tiers** — No existing system charges different prices for different seats in the same class/area.

## 2. Proposed Research Directions

### Candidate A: **CinemaPro** (domain: **film**)
A movie theater ticket booking and concessions platform — search movies, view showtimes, select seats from an interactive seat map (with wheelchair, companion, love-seat types), choose ticket types (adult/child/senior), add concession combos, and complete the order with payment and loyalty integration. Covers session-based inventory with auditorium turnover constraints, MPAA rating enforcement, variable seat pricing (Value/Standard/Premium zones), premium format surcharges (IMAX/3D/Dolby), and order hold-timer expiration.

### Candidate B: **PayCore** (domain: **finance**)
A multi-tenant payment gateway and billing platform — merchant onboarding, authorization & capture, refunds & chargebacks, subscription billing, payout reconciliation, and dispute management. Adjacent to all existing booking systems that process payments but do so opaquely. Rich complexity around dual-message vs single-message processing, partial captures, settlement timing, and 3D Secure liability shift.

### Candidate C: **MediBook** (domain: **health**)
A healthcare appointment and insurance eligibility system — search providers by specialty/network, book time-slots, verify insurance coverage and prior authorization, manage the appointment lifecycle, and process copay/coinsurance payments.

### Committed Direction: **CinemaPro**

**Why**: 
- **Film** is a completely uncovered domain, while finance and health are massive domains that would require broader scope.
- Session-based inventory with seat-level pricing is a genuinely different complexity pattern from date-range inventory in travel systems.
- The real-world APIs (AMC Theatres API, Vista Digital Platform, MovieGlu) are well-documented and rich with realistic constraints — seat types (Normal, Wheelchair, Companion, LoveSeat), seat selection rules (no single-seat gaps), MPAA age enforcement (R-rated after 6pm for under-6), variable pricing (Sightline zones), premium format surcharges, combo bundling, order expiry timers, and loyalty points.
- The combination of ticket + concessions in a single order mirrors how real theaters operate, adding a retail/ancillary dimension absent from the existing travel environments.
- The seating complexity (sofa groups, wheelchair+companion pairs, gap rules) adds a spatial reasoning challenge that no existing environment provides.

---

## 3. Overview

**CinemaPro** is a movie theater booking platform inspired by the AMC Theatres API (v2/v3/v4), Vista Digital Platform, and MovieGlu APIs. It allows agents/consumers to:

1. **Discover** — Browse now-playing and coming-soon movies by theatre, location, date, genre, or attribute (IMAX, 3D, Dolby).
2. **Select** — View showtimes for a chosen movie+theatre+date, with premium format indicators and sell-by deadlines.
3. **Choose seats** — Load an interactive seat map showing seat types (Normal, Wheelchair, Companion, LoveSeatLeft, LoveSeatRight, Blocked, NotASeat) and availability status (Available, Reserved, Sold, Blocked). Select seats respecting spatial rules (no single-seat gaps, wheelchair+companion pairs, love-seat groups).
4. **Pick ticket types** — Each selected seat gets a ticket type (Adult, Child, Senior) with its own price, potentially modified by the seat's Sightline zone (Value/Standard/Premier).
5. **Add concessions** — Browse theatre-specific concession menu, choose combos (e.g., Large Popcorn + Large Drink), apply modifier groups (soda flavor), and choose delivery method (Express Pickup or Delivery-to-Seat).
6. **Pay & complete** — Add payment (credit card, loyalty points, gift card), review order with fees/taxes, and submit. Order has an expiry timer; refresh can extend it.
7. **Manage** — View order history, refund tickets/concessions (time-window dependent), swap seats on completed orders.

### Core Resources and Relationships

```
Theatre ── has ──> Screen (auditorium)
Screen ── has ──> SeatLayout (versioned, with rows/columns/seats)
Movie ── scheduled for ──> Showtime ── plays in ──> Screen (via seatLayoutId)
Showtime ── has ──> TicketPrice[] (by ticketTypeId × areaCategory)
Showtime ── has ──> SeatAvailability (live per-seat status)

Order ── contains ──> TicketItem[] ── each tied to ──> Seat + TicketType + TicketPrice
Order ── contains ──> ConcessionItem[] ── each tied to ──> ConcessionProduct + ModifierChoice[]
Order ── has ──> Payment[] (card, loyalty, gift)
Order ── has ──> status (Pending, InProgress, Submitted, Fulfilled, Refunded, Cancelled, Abandoned)

LoyaltyAccount ── has ──> LoyaltyCard (points balance, tier)
LoyaltyAccount ── can apply ──> Reward (free ticket, discount, concession)
```

---

## 4. Research Findings

### 4.1 The AMC Theatres API (developers.amctheatres.com)

**Authentication**: API key via `X-AMC-Vendor-Key` header. Resource families independently versioned.

**Order Flow (Reserved Seating)**:
1. `GET /v2/theatres?state=...` → pick a theatre
2. `GET /v2/movies/views/now-playing` → pick a movie
3. `GET /v2/theatres/{num}/showtimes/{date}?movie-id=...` → pick a showtime
4. `POST /v3/orders` → create an order (status: Pending)
5. `POST /v3/orders/{id}/products` → add tickets (seat row/column, ticket type code)
6. `POST /v3/orders/{id}/payments` → add payment
7. `POST /v3/orders/{id}/...` → commit/fulfill

**Order statuses**: `Pending`, `Submitted`, `Fulfilled`, `Errored`, `RefundInProgress`, `Refunded`, `PartiallyRefunded`, `Cancelled`, `Abandoned`

**Seating**: Seat types: `CanReserve`, `NotASeat`, `Blocked`, `Wheelchair`, `Companion`, `GeneralAdmission`, `NA`, `LoveSeatLeft`, `LoveSeatRight`. Seat tiers: `Regular` or `Premier` (for Sightline variable pricing). Availability per seat per showtime via `GET /v2/seating-layouts/{theatreNum}/{performanceNumber}`.

**Refunds**: Time-window constrained. `GET /v1/refund-windows` returns vendor lead times. Refund eligibility checked per line item via `GET /v1/orders/{token}/will-call-check`. Concessions can be refunded only before pickup/delivery. Self-service refunds available before showtime.

**Concessions**: Products organized by categories and groups. Combos have `_embedded.ComboComponents`. Modifier groups for optional/required choices (e.g., soda flavor). Delivery methods: Express Pickup or Delivery-to-Seat.

### 4.2 Vista Digital Platform (developer.vista.co)

**Seat types**: Normal, Sofa (SofaLeft/SofaRight/SofaMiddle), Wheelchair, Companion seat. Sofa groups must be purchased entirely.

**Seat selection rules** (Vista configurable, enforced in UI):
- No single-seat gap between selected seats
- No single-seat gap between selected and unavailable seats
- No single-seat gap between seat and aisle
- Cannot select companion seat without wheelchair seat
- Must select all seats within a sofa group

**Order expiry**: Orders have `expiresAt` timestamp. Expired orders are auto-cancelled; seats released. Can be manually extended via `ResetOrderExpiry`. Modifications to order auto-extend expiry.

**Ticket prices**: Each showtime has a list of ticket prices keyed by `ticketTypeId`, with price (incl/excl tax), booking fee, and restrictions (Member, MemberReward, MemberSubscriptionCard, Voucher, Discount). Default ticket price marked with `isDefault`.

**Loyalty**: Members can earn points and redeem for rewards. Redemption can use `MemberReward` restrictions on ticket prices.

### 4.3 MovieGlu (developer.movieglu.com)

**Endpoints**: `filmsNowShowing`, `filmsComingSoon`, `filmShowTimes`, `cinemaShowTimes`, `cinemasNearby`, `filmDetails`, `cinemaDetails`, `purchaseConfirmation` (deep link).

**Geo-based**: Results within 75-mile radius, sorted by distance.

### 4.4 MPAA Rating System & Theater Policies

**Ratings** (from MPA/CARA):
| Rating | Meaning | Admission Rules |
|---|---|---|
| G | General Audiences, all ages | None |
| PG | Parental Guidance suggested | None enforced |
| PG-13 | Parents cautioned for under 13 | None enforced (advisory) |
| R | Restricted | Under 17 needs parent/guardian (21+). Some chains bar under-6 after 6pm |
| NC-17 | No one 17 and under admitted | Strictly enforced |
| NR | Not Rated | Treated as R or at theatre's discretion |

**Real-world policies** (AMC, Regal, NCG):
- Children under 6 not allowed at R-rated movies after 6pm (NCG, AMC)
- ID required for R-rated tickets
- Guardian must be 21+, stays for entire movie
- Online/kiosk purchases for R films checked at theatre

### 4.5 Variable Seat Pricing (AMC Sightline)

| Tier | Location | Price vs Standard |
|---|---|---|
| Value Sightline | Front rows, select ADA seats | Lower price (requires loyalty membership) |
| Standard Sightline | Most seats | Traditional ticket price |
| Preferred Sightline | Middle of auditorium | Premium (+$1–$2) |

Applies to showtimes at 4pm+; not applicable on Discount Tuesdays. A-List members get Preferred at no extra cost.

### 4.6 Premium Format Surcharges

| Format | Typical Surcharge |
|---|---|
| IMAX | $5–$7 |
| Dolby Cinema | $5–$7 |
| 3D | $3–$5 |
| D-BOX (motion seats) | $4–$6 |
| RPX (Regal Premium) | $3–$5 |

### 4.7 Concession Combo Bundling

The AMC Concessions API reveals:
- **Combo components**: A combo product embeds `_embedded.ComboComponents` listing constituent items.
- **Modifier groups**: Required choices (e.g., soda flavor) via `_embedded.ModifierGroups`.
- **Up-sell groups**: `_embedded.UpsellGroup` for suggested add-ons (e.g., "add a candy for $2 more").
- **Delivery**: Tickets can be will-call/kiosk/mobile. Concessions can be Express Pickup (pre-order, pick up at counter) or Delivery-to-Seat (brought to auditorium at specified time).

### 4.8 Auditorium Turnover & Showtime Scheduling

- **Cleanup time**: Typically 12–18 minutes between showings (industry standard ~15 min).
- **Trailer duration**: 15–20 minutes of pre-show content before feature.
- **Session duration formula**: Session Start → Trailers → Feature → Cleanup.
- **Showtime staggering**: Theatres stagger start times across screens to manage lobby flow.

### 4.9 Loyalty Programs (AMC Stubs, Cinemark Movie Rewards, Landmark EXTRAS)

Common patterns:
- **Free tier**: Earn points per dollar spent (1 pt/$1). Redeem for tickets/concessions.
- **Paid tier**: Monthly fee ($10.99–$15). Get 1 free ticket/month, 20% off concessions, waived online fees.
- **Points expiry**: 12 months after last activity.
- **Reward types**: Free popcorn/drink (lower points), free ticket (higher points), combo bundles.
- **Earning**: Points not earned on gift card purchases, alcohol, or tax.

---

## 5. Entities

### 5.1 Movie
Represents a film with metadata.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique movie identifier |
| name | string | max 200 chars | — | Full movie title |
| sortable_name | string | max 200 chars | — | Sortable title (leading articles moved) |
| synopsis | string | max 2000 chars | — | Plot summary |
| genre | string | one of: ACTION, COMEDY, DRAMA, HORROR, SCI_FI, THRILLER, ROMANCE, ANIMATION, DOCUMENTARY, OTHER | — | Primary genre classification |
| mpaa_rating | string | one of: G, PG, PG-13, R, NC-17, NR | — | MPAA rating |
| rating_descriptors | string | max 500 chars | null | Content descriptors (e.g., "Sequences of intense violence, language throughout") |
| runtime_minutes | integer | min 1, max 600 | — | Feature film duration |
| release_date_utc | string (ISO 8601 date) | — | — | Public release date |
| distributor_code | string | max 20 chars | null | Distributor identifier |
| imdb_id | string | pattern: ^tt\d+$ | null | IMDb identifier |
| poster_url | string | URL | null | Movie poster image URL |
| trailer_url | string | URL | null | Movie trailer URL |
| has_scheduled_showtimes | boolean | — | false | Whether showtimes are currently scheduled |
| is_now_playing | boolean | — | false | Available in theatres now |
| is_coming_soon | boolean | — | false | Pre-release |
| active | boolean | — | true | Whether movie is active in the system |

### 5.2 Theatre
A physical cinema location.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique theatre identifier |
| name | string | max 150 chars | — | Theatre brand name |
| long_name | string | max 300 chars | — | Full theatre name with location details |
| slug | string | unique, max 100 chars | — | URL slug for the theatre |
| address_line_1 | string | max 200 chars | — | Street address |
| address_line_2 | string | max 200 chars | null | Suite/floor |
| city | string | max 100 chars | — | City name |
| state | string | max 50 chars | — | State/province code |
| postal_code | string | max 20 chars | — | ZIP/Postal code |
| country | string | ISO 3166-1 alpha-2 | "US" | Country code |
| latitude | float | min -90, max 90 | — | Geographic latitude |
| longitude | float | min -180, max 180 | — | Geographic longitude |
| timezone | string | IANA timezone | — | Theatre local timezone (e.g., "America/New_York") |
| utc_offset | string | pattern: ^[+-]\d{2}:\d{2}$ | — | UTC offset |
| phone_number | string | E.164 format | null | Guest services phone |
| is_closed | boolean | — | false | Whether theatre is permanently closed |
| market_id | string | max 50 chars | null | Geographic market identifier |
| brand | string | max 100 chars | null | Theatre sub-brand (e.g., "AMC Dine-In") |
| amenities | list of strings | max 50 items | [] | Feature flags: ["IMAX", "DOLBY_CINEMA", "REAL_D_3D", "D_BOX", "RESERVED_SEATING"] |

### 5.3 Screen (Auditorium)
A physical auditorium within a theatre.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique screen identifier |
| theatre_id | string | FK to Theatre | — | Parent theatre |
| screen_number | integer | min 1 | — | Local screen number/name |
| name | string | max 100 chars | null | Screen name (e.g., "Auditorium 1") |
| premium_format | string | one of: STANDARD, IMAX, DOLBY_CINEMA, REAL_D_3D, IMAX_3D, D_BOX, RPX | "STANDARD" | Premium format capability |
| is_allocated_seating | boolean | — | true | Whether seats can be pre-selected |
| seat_layout_id | string | FK to SeatLayout | — | Current active seat layout |
| accessibility_features | list of strings | [] | Wheelchair access, companion seating |

### 5.4 SeatLayout
Describes the physical seat arrangement of a screen. Versioned to track reconfigurations.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique layout identifier |
| screen_id | string | FK to Screen | — | Screen this layout belongs to |
| version_number | integer | min 1 | 1 | Incremented when seats are reconfigured |
| rows | integer | min 1, max 100 | — | Number of rows in grid |
| columns | integer | min 1, max 100 | — | Number of columns in grid |
| seats | list of Seat objects | — | — | All seats in the layout |
| created_at | string (ISO 8601) | — | — | Layout creation timestamp |

### 5.5 Seat
An individual position in a seat layout.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| row | integer | min 0 | — | Row index (0-based) |
| column | integer | min 0 | — | Column index (0-based) |
| seat_name | string | max 10 chars | — | Display name (e.g., "A1", "A2") |
| type | string | one of: CanReserve, NotASeat, Blocked, Wheelchair, Companion, GeneralAdmission, NA, LoveSeatLeft, LoveSeatRight | — | Type of position |
| seat_tier | string | one of: Value, Standard, Premier, "" | "Standard" | Sightline pricing tier (empty for non-seats) |
| wheelchair_linked_seat_id | string | null | — | If Companion, FK to linked Wheelchair seat ID |
| sofa_group_id | string | null | — | If LoveSeat, groups paired seats together |

### 5.6 Showtime
A specific screening of a movie in a screen at a date/time.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique showtime identifier |
| movie_id | string | FK to Movie | — | Movie being screened |
| screen_id | string | FK to Screen | — | Screen where it plays |
| theatre_id | string | FK to Theatre | — | Theatre (denormalized for convenience) |
| performance_number | integer | — | — | Radiant/back-end performance number |
| show_date_time_utc | string (ISO 8601) | — | — | Screening start (trailers included) in UTC |
| show_date_time_local | string (ISO 8601) | — | — | Screening start in theatre local time |
| sell_until_date_time_utc | string (ISO 8601) | — | — | Deadline for online ticket sales |
| trailer_duration_minutes | integer | min 0, max 45 | 15 | Pre-show trailer/ad content duration |
| cleanup_duration_minutes | integer | min 0, max 30 | 15 | Post-show cleanup buffer |
| feature_start_date_time_utc | string (ISO 8601) | computed | — | = show_date_time_utc + trailer_duration |
| feature_end_date_time_utc | string (ISO 8601) | computed | — | = feature_start + movie.runtime_minutes |
| is_allocated_seating | boolean | — | true | Whether this showtime supports seat selection |
| seat_layout_id | string | FK to SeatLayout | — | Layout used for this showtime (may differ from screen default) |
| status | string | one of: SCHEDULED, ON_SALE, SOLD_OUT, CANCELLED | "SCHEDULED" | Ticketing status |
| attributes | list of strings | [] | Premium format flags inherited from screen | |
| created_at | string (ISO 8601) | — | — | Record creation timestamp |

### 5.7 TicketType
A category of admission (Adult, Child, Senior) with pricing rules.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique ticket type identifier |
| code | string | unique, max 20 chars | — | Short code (e.g., "ADULT", "CHILD", "SENIOR") |
| name | string | max 100 chars | — | Display name |
| description | string | max 500 chars | null | Eligibility description |
| min_age | integer | min 0 | null | Minimum age to use this ticket (null = no minimum) |
| max_age | integer | min 0 | null | Maximum age (null = no maximum) |
| active | boolean | — | true | Whether ticket type is available |

### 5.8 TicketPrice
A specific price for a ticket type applied to a showtime and area category.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique price identifier |
| showtime_id | string | FK to Showtime | — | Showtime this price applies to |
| ticket_type_id | string | FK to TicketType | — | Ticket type (Adult, Child, Senior) |
| area_category_code | string | max 20 chars | "DEFAULT" | Sightline zone or area category (e.g., "VALUE", "STANDARD", "PREMIER") |
| price_including_tax | float | min 0 | — | Ticket price including tax |
| price_excluding_tax | float | min 0 | — | Ticket price before tax |
| tax_amount | float | min 0 | computed | Tax component |
| booking_fee_including_tax | float | min 0 | 0.0 | Online booking/convenience fee |
| is_default | boolean | — | false | Whether this is the default price for the showtime |
| restrictions | list of strings | [] | List of restriction types: "Member", "MemberReward", "Voucher", "Discount" | |
| reward_id | string | null | — | If MemberReward restriction, which reward enables this price |
| active | boolean | — | true | Whether this price is current |

### 5.9 ConcessionProduct
A food/beverage/concession item available at a theatre.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique product identifier |
| theatre_id | string | FK to Theatre | — | Theatre where available |
| name | string | max 200 chars | — | Product display name |
| description | string | max 1000 chars | null | Product description |
| category | string | max 100 chars | — | Category (e.g., "POPCORN", "DRINKS", "CANDY", "COMBO", "NACHOS") |
| group | string | max 100 chars | null | Sub-group (e.g., "LARGE_DRINKS") |
| price | float | min 0 | — | Price including tax |
| estimated_price_with_fees | float | min 0 | — | Price with estimated fees |
| tax | float | min 0 | — | Tax component |
| sku | string | max 50 chars | — | Stock keeping unit |
| prep_time_minutes | integer | min 0 | 5 | Estimated preparation time |
| is_combo | boolean | — | false | Whether this is a combo/bundle |
| combo_component_ids | list of strings | [] | — | If combo, IDs of constituent products |
| modifier_group_ids | list of strings | [] | — | Optional/required modifier groups |
| upsell_group_id | string | null | — | Upsell suggestion group |
| image_small_url | string (URL) | null | — | Small product image |
| image_large_url | string (URL) | null | — | Large product image |
| disabled_thru_date | string (ISO 8601) | null | — | If temporarily disabled, expiry of disablement |
| active | boolean | — | true | Whether product is available |

### 5.10 ConcessionModifierGroup
Required or optional choices for a concession product (e.g., soda flavor for a drink).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique modifier group identifier |
| name | string | max 100 chars | — | Group display name (e.g., "Choose your flavor") |
| is_required | boolean | — | true | Whether a selection is mandatory |
| max_selections | integer | min 1 | 1 | Maximum number of choices |
| options | list of ModifierOption | — | — | Available options |

### 5.11 ModifierOption
A specific choice within a modifier group.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique option identifier |
| modifier_group_id | string | FK to ConcessionModifierGroup | — | Parent group |
| name | string | max 100 chars | — | Option display name (e.g., "Coca-Cola", "Sprite") |
| price_adjustment | float | — | 0.0 | Additional price if this option is selected |
| sort_order | integer | min 0 | 0 | Display order |

### 5.12 Order
A pending, submitted, or completed purchase.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique order identifier |
| status | string | one of: Pending, InProgress, Submitted, Fulfilled, Errored, RefundInProgress, Refunded, PartiallyRefunded, Cancelled, Abandoned | "Pending" | Order lifecycle status |
| theatre_id | string | FK to Theatre | — | Theatre for this order |
| customer_email | string | max 200 chars | null | Contact email |
| customer_phone | string | E.164 | null | Contact phone |
| subtotal | float | min 0 | — | Sum of all item prices before tax/fees |
| tax | float | min 0 | — | Total tax amount |
| booking_fees | float | min 0 | — | Total convenience/booking fees |
| savings | float | min 0 | 0 | Discounts and waived fees |
| total | float | min 0 | — | Grand total (subtotal + tax + fees - savings) |
| paid | float | min 0 | 0 | Amount covered by payment tenders |
| expires_at | string (ISO 8601) | — | — | Timestamp when order auto-cancels |
| created_date_utc | string (ISO 8601) | — | — | Order creation timestamp |
| submitted_date_utc | string (ISO 8601) | null | — | Order submission/fulfillment timestamp |
| confirmation_url | string (URL) | null | — | URL for order confirmation page |
| loyalty_card_number | string | null | — | Associated loyalty card |
| amc_account_id | string | null | — | Associated account ID |

### 5.13 OrderLineItem
A single purchasable item within an order (polymorphic: ticket or concession).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique line item identifier |
| order_id | string | FK to Order | — | Parent order |
| line_number | integer | min 1 | — | Display line number |
| item_type | string | one of: TICKET, CONCESSION | — | Type of item |
| quantity | integer | min 1 | 1 | Quantity |
| unit_price | float | min 0 | — | Price per unit |
| total_price | float | min 0 | — | quantity × unit_price |
| ticket_type_id | string | null | — | If TICKET, FK to TicketType |
| showtime_id | string | null | — | If TICKET, FK to Showtime |
| seat_row | integer | null | — | If TICKET, selected seat row |
| seat_column | integer | null | — | If TICKET, selected seat column |
| seat_name | string | null | — | If TICKET, selected seat name |
| seat_tier | string | null | — | If TICKET, seat Sightline tier |
| premium_surcharge | float | 0 | — | If TICKET, premium format surcharge |
| concession_product_id | string | null | — | If CONCESSION, FK to ConcessionProduct |
| modifier_choices | list of strings | null | — | If CONCESSION, selected modifier option IDs |
| delivery_method | string | one of: EXPRESS_PICKUP, DELIVERY_TO_SEAT, THEATRE_PURCHASE | "EXPRESS_PICKUP" | Concession fulfillment method |
| delivery_time_id | string | null | — | If DELIVERY_TO_SEAT, selected delivery slot |
| is_refunded | boolean | — | false | Whether this line has been refunded |
| refunded_amount | float | null | — | Amount refunded if refunded |

### 5.14 Payment
A payment tender applied to an order.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique payment identifier |
| order_id | string | FK to Order | — | Parent order |
| line_number | integer | min 1 | — | Payment sequence number |
| type | string | one of: CREDIT_CARD, LOYALTY_POINTS, GIFT_CARD, STORED_VALUE | — | Payment method type |
| amount | float | min 0 | — | Amount tendered |
| card_type | string | one of: VISA, MASTERCARD, AMEX, DISCOVER | null | If CREDIT_CARD, card brand |
| last_four | string | pattern: ^\d{4}$ | null | Last 4 digits |
| token | string | null | — | Payment token (not raw card number) |
| gift_card_number | string | null | — | If GIFT_CARD, card number |
| loyalty_points_used | integer | null | — | If LOYALTY_POINTS, points redeemed |
| status | string | one of: AUTHORIZED, CAPTURED, REFUNDED, FAILED | "AUTHORIZED" | Payment processing status |
| created_at | string (ISO 8601) | — | — | Payment creation timestamp |

### 5.15 LoyaltyAccount
A customer's loyalty membership.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique account identifier |
| card_number | string | unique, max 20 chars | — | Loyalty card number |
| tier | string | one of: INSIDER, PREMIER, A_LIST | "INSIDER" | Membership tier |
| first_name | string | max 100 chars | — | Account holder first name |
| last_name | string | max 100 chars | — | Account holder last name |
| email | string | max 200 chars | — | Account email |
| phone | string | E.164 | null | Mobile phone number |
| points_balance | integer | min 0 | 0 | Current available points |
| points_earned_lifetime | integer | min 0 | 0 | Total points earned all time |
| status | string | one of: Active, Inactive, Closed | "Active" | Account status |
| is_earn_enabled | boolean | — | true | Whether account can earn points |
| is_redeem_enabled | boolean | — | true | Whether account can redeem points |
| favorite_theatre_id | string | FK to Theatre | null | Preferred theatre |
| birth_date | string (ISO 8601 date) | null | — | For birthday rewards |
| created_at | string (ISO 8601) | — | — | Account creation date |
| expires_at | string (ISO 8601) | null | — | Points expiry date (if applicable) |

### 5.16 Reward
A loyalty reward that can be redeemed.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique reward identifier |
| name | string | max 200 chars | — | Reward display name |
| description | string | max 500 chars | null | Description |
| type | string | one of: FREE_TICKET, DISCOUNTED_TICKET, FREE_CONCESSION, DISCOUNTED_CONCESSION, POINTS_MULTIPLIER | — | Reward type |
| points_cost | integer | min 0 | — | Points needed to redeem |
| ticket_type_id | string | null | — | If ticket reward, applicable ticket type |
| concession_product_id | string | null | — | If concession reward, applicable product |
| discount_percentage | float | null | — | If discount, percentage off |
| discount_amount | float | null | — | If fixed discount, amount off |
| applicable_tiers | list of strings | [] | Which loyalty tiers can use this | |
| active | boolean | — | true | Whether reward is currently available |

### 5.17 ConcessionDeliveryTime
A time slot for delivery-to-seat concession fulfillment.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| id | string | auto-generated | — | Unique slot identifier |
| showtime_id | string | FK to Showtime | — | Showtime for this delivery |
| delivery_date_time_utc | string (ISO 8601) | — | — | When items will be delivered |
| delivery_date_time_local | string (ISO 8601) | — | — | Local delivery time |
| available_slots | integer | min 0 | — | Remaining capacity for this time |
| is_default | boolean | — | false | Whether this is the default suggested time |

---

## 6. Tools

### 6.1 search_movies
Searches movies by criteria.

**Parameters**: `name` (string, optional), `view` (string, default "now_playing": one of "now_playing", "coming_soon", "advance", "all"), `genre` (string, optional), `mpaa_rating` (string, optional), `include_attributes` (list of strings, optional), `exclude_attributes` (list of strings, optional), `start_date` (ISO date, optional), `end_date` (ISO date, optional), `page` (int, default 1), `per_page` (int, default 20, max 100).

**Returns**: Paginated list of Movie objects.

**Errors**: `INVALID_DATE_RANGE`, `INVALID_VIEW`, `PAGE_OUT_OF_RANGE`.

### 6.2 search_theatres
Searches theatres by location or name.

**Parameters**: `latitude` + `longitude` (float, optional, pair required together), `radius` (int, default 50, max 100, miles), `state` (string, optional), `city` (string, optional), `name` (string, optional), `include_attributes` (list, optional), `page` (int, default 1), `per_page` (int, default 20, max 100).

**Returns**: Paginated list of Theatre objects with distance from query location.

**Errors**: `INVALID_COORDINATES`, `INVALID_RADIUS`.

### 6.3 get_movie_details
Retrieves full movie metadata including cast, crew, media, and similar movies.

**Parameters**: `movie_id` (string, required).

**Returns**: Movie with extended fields (cast, directors, media URLs, similar movies).

**Errors**: `MOVIE_NOT_FOUND`.

### 6.4 get_showtimes
Retrieves showtimes for a movie+theatre or movie+location combination.

**Parameters**: `movie_id` (string, required), `theatre_id` (string, optional, mutually exclusive with location), `latitude` + `longitude` (floats, optional, paired), `date` (ISO date, required), `radius` (int, default 50, if using location), `include_attributes` (list, optional), `exclude_attributes` (list, optional).

**Returns**: List of Showtime objects, each with links to screen info, seat layout ID, and available TicketPrice summaries.

**Errors**: `MOVIE_NOT_FOUND`, `THEATRE_NOT_FOUND`, `INVALID_DATE`, `NO_SHOWTIMES_FOUND`.

### 6.5 get_seat_layout
Retrieves the full seat layout grid for a showtime, including seat types, tiers, and current availability.

**Parameters**: `showtime_id` (string, required), `loyalty_card_number` (string, optional — enables Premier tier visibility).

**Returns**: SeatLayout object with all Seat objects, each containing `type`, `seat_tier`, `available` (boolean), `linked_wheelchair_seat` (if companion), `sofa_group_id` (if love-seat).

**Errors**: `SHOWTIME_NOT_FOUND`, `SHOWTIME_NO_ALLOCATED_SEATING`.

### 6.6 get_ticket_prices
Retrieves available ticket prices for a showtime, organized by ticket type and area category.

**Parameters**: `showtime_id` (string, required), `loyalty_card_number` (string, optional — reveals member-restricted prices).

**Returns**: List of TicketPrice objects with prices, booking fees, and restrictions.

**Errors**: `SHOWTIME_NOT_FOUND`.

### 6.7 create_order
Creates a new empty order for a theatre.

**Parameters**: `theatre_id` (string, required), `customer_email` (string, optional), `customer_phone` (string, optional), `loyalty_card_number` (string, optional).

**Returns**: Order object with `id`, `status: "Pending"`, `expires_at` (10 minutes from creation).

**Errors**: `THEATRE_NOT_FOUND`, `INVALID_LOYALTY_CARD`.

### 6.8 add_tickets_to_order
Adds ticket line items to an order, selecting seats and ticket types.

**Parameters**: `order_id` (string, required), `tickets` (list of dicts, required):
- `showtime_id`: string
- `seat_row`: integer
- `seat_column`: integer
- `ticket_type_id`: string
- `apply_reward_id`: string, optional (loyalty reward)

**Returns**: Updated Order object with added line items and recalculated totals.

**Errors**: `ORDER_NOT_FOUND`, `ORDER_EXPIRED`, `ORDER_WRONG_STATUS`, `SHOWTIME_NOT_FOUND`, `SEAT_UNAVAILABLE`, `SEAT_ALREADY_RESERVED`, `INVALID_TICKET_TYPE`, `TICKET_TYPE_RESTRICTION_NOT_MET`, `REWARD_INVALID`, `MAX_TICKETS_EXCEEDED`, `RATING_AGE_RESTRICTION_VIOLATED`, `SEAT_SELECTION_RULE_VIOLATED`.

### 6.9 add_concessions_to_order
Adds concession line items to an order.

**Parameters**: `order_id` (string, required), `concessions` (list of dicts, required):
- `product_id`: string
- `quantity`: integer (min 1, max 50)
- `modifier_choices`: list of modifier option IDs, optional
- `delivery_method`: "EXPRESS_PICKUP" or "DELIVERY_TO_SEAT", default "EXPRESS_PICKUP"
- `delivery_time_id`: string, required if DELIVERY_TO_SEAT

**Returns**: Updated Order object with added line items.

**Errors**: `ORDER_NOT_FOUND`, `ORDER_EXPIRED`, `ORDER_WRONG_STATUS`, `PRODUCT_NOT_FOUND`, `PRODUCT_UNAVAILABLE`, `INVALID_MODIFIER`, `MISSING_REQUIRED_MODIFIER`, `INVALID_DELIVERY_METHOD`, `DELIVERY_TIME_UNAVAILABLE`.

### 6.10 remove_line_item_from_order
Removes a line item from an in-progress order.

**Parameters**: `order_id` (string, required), `line_number` (integer, required).

**Returns**: Updated Order object with removed item and recalculated totals. Seats (if ticket) are released.

**Errors**: `ORDER_NOT_FOUND`, `ORDER_EXPIRED`, `ORDER_WRONG_STATUS`, `LINE_ITEM_NOT_FOUND`.

### 6.11 get_order
Retrieves full order details.

**Parameters**: `order_id` (string, required).

**Returns**: Order with all line items, payments, and status.

**Errors**: `ORDER_NOT_FOUND`.

### 6.12 list_orders
Lists orders with optional filters.

**Parameters**: `status` (string, optional), `customer_email` (string, optional), `theatre_id` (string, optional), `showtime_id` (string, optional), `date_from` (ISO date, optional), `date_to` (ISO date, optional), `page` (int, default 1), `per_page` (int, default 20, max 100).

**Returns**: Paginated list of Order summaries.

**Errors**: `INVALID_DATE_RANGE`, `PAGE_OUT_OF_RANGE`.

### 6.13 add_payment_to_order
Adds a payment tender to an order.

**Parameters**: `order_id` (string, required), `payment` (dict, required):
- `type`: "CREDIT_CARD", "LOYALTY_POINTS", or "GIFT_CARD"
- If CREDIT_CARD: `card_number` (string, Luhn-valid, min 13 max 19), `expiry_month` (MM), `expiry_year` (YYYY), `cvv` (3-4 digits), `card_holder_name` (string), `billing_zip` (string, optional)
- If LOYALTY_POINTS: `points_to_redeem` (integer)
- If GIFT_CARD: `gift_card_number` (string), `pin` (string, optional)

**Returns**: Updated Order with payment added and `paid` updated.

**Errors**: `ORDER_NOT_FOUND`, `ORDER_EXPIRED`, `ORDER_WRONG_STATUS`, `PAYMENT_ALREADY_EXISTS`, `INSUFFICIENT_LOYALTY_POINTS`, `INVALID_CARD_NUMBER`, `INVALID_CARD_EXPIRY`, `INVALID_CVV`, `CARD_DECLINED`, `INVALID_GIFT_CARD`, `GIFT_CARD_BALANCE_INSUFFICIENT`.

### 6.14 submit_order
Submits/finalizes the order, charging all payments and transitioning to "Submitted" (general admission) or "Fulfilled" (reserved seating already confirmed).

**Parameters**: `order_id` (string, required), `send_confirmation_email` (boolean, default true).

**Returns**: Order with status transitioned, confirmation URL, and barcode URL. Seats are permanently reserved.

**Errors**: `ORDER_NOT_FOUND`, `ORDER_EXPIRED`, `ORDER_WRONG_STATUS`, `ORDER_NO_PAYMENT`, `PAYMENT_FAILED`, `INSUFFICIENT_PAYMENT`, `SEAT_LOST` (if seats were taken since selection), `INVENTORY_LOST`.

### 6.15 refresh_order_expiry
Extends the expiry of an in-progress order.

**Parameters**: `order_id` (string, required).

**Returns**: Order with refreshed `expires_at` (reset to 10 minutes from now).

**Errors**: `ORDER_NOT_FOUND`, `ORDER_CANNOT_BE_EXTENDED` (wrong status, or past sell-by).

### 6.16 cancel_order
Cancels/abandons an in-progress order, releasing held seats.

**Parameters**: `order_id` (string, required).

**Returns**: Order with status "Cancelled" (if in progress) or refund-ineligible notification (if submitted).

**Errors**: `ORDER_NOT_FOUND`, `ORDER_ALREADY_FULFILLED` (use refund instead).

### 6.17 refund_order
Refunds all or part of a submitted/fulfilled order.

**Parameters**: `order_id` (string, required), `line_numbers` (list of integers, optional — if omitted, refund all), `reason` (string, optional), `self_service` (boolean, default true).

**Returns**: Refund summary with refunded amounts per line, convenience fee refund status, and updated order status.

**Errors**: `ORDER_NOT_FOUND`, `ORDER_NOT_REFUNDABLE`, `PAST_REFUND_WINDOW`, `LINE_ITEM_NOT_REFUNDABLE`, `LINE_ITEM_ALREADY_REFUNDED`, `CONCESSION_ALREADY_PICKED_UP`, `CONCESSION_FEE_CANNOT_REFUND`, `INVALID_REFUND_REASON`.

### 6.18 check_refund_eligibility
Checks whether order items can be refunded, with window status.

**Parameters**: `order_id` (string, required).

**Returns**: Per-line-item refund eligibility (refundable, self_service_refundable, picked_up, non_refundable_reason).

**Errors**: `ORDER_NOT_FOUND`.

### 6.19 get_concessions_for_theatre
Lists available concession products for a theatre.

**Parameters**: `theatre_id` (string, required), `category` (string, optional), `group` (string, optional).

**Returns**: List of ConcessionProduct objects with prices, modifier groups, combo components, and upsell group.

**Errors**: `THEATRE_NOT_FOUND`.

### 6.20 get_concession_delivery_times
Retrieves available delivery-to-seat time slots for a showtime.

**Parameters**: `showtime_id` (string, required).

**Returns**: List of ConcessionDeliveryTime objects with available slot counts.

**Errors**: `SHOWTIME_NOT_FOUND`.

### 6.21 get_loyalty_account
Looks up a loyalty account.

**Parameters**: `card_number` (string, optional, mutually exclusive with email), `email` (string, optional).

**Returns**: LoyaltyAccount with points balance and tier.

**Errors**: `LOYALTY_ACCOUNT_NOT_FOUND`, `INVALID_CREDENTIALS`.

### 6.22 get_loyalty_rewards
Lists available rewards for a loyalty account.

**Parameters**: `loyalty_card_number` (string, required), `showtime_id` (string, optional — filters by applicable showtime).

**Returns**: List of Reward objects with point costs and descriptions. Filtered by tier eligibility.

**Errors**: `LOYALTY_ACCOUNT_NOT_FOUND`.

### 6.23 apply_loyalty_reward_to_order
Applies a loyalty reward (e.g., free ticket coupon) to order line items.

**Parameters**: `order_id` (string, required), `reward_id` (string, required), `line_numbers` (list of integers, optional).

**Returns**: Updated Order with reward discounts reflected.

**Errors**: `ORDER_NOT_FOUND`, `ORDER_EXPIRED`, `REWARD_NOT_FOUND`, `INSUFFICIENT_POINTS`, `REWARD_NOT_APPLICABLE`.

### 6.24 get_showtime_ticket_availability
Quick availability summary for a showtime (no seat-level detail).

**Parameters**: `showtime_id` (string, required).

**Returns**: `total_seats`, `available_seats`, `sold_seats`, `blocked_seats`, `is_sold_out`, `sell_until_utc`.

**Errors**: `SHOWTIME_NOT_FOUND`.

### 6.25 generate_barcode
Generates a QR or Code 128 barcode for an order confirmation.

**Parameters**: `order_id` (string, required), `type` (string, default "qr": "qr" or "code128"), `height` (int, optional), `width` (int, optional).

**Returns**: Barcode image URL.

**Errors**: `ORDER_NOT_FOUND`, `ORDER_NOT_FULFILLED`.

---

## 7. Complexity Design

### 7.1 Resource Lifecycle & State Machines

**Order Lifecycle**:
```
                    ┌──────────────────────────────────────┐
                    │           ┌──> Cancelled              │
                    │           │ (user cancels             │
                    │           │  before submission)       │
                    │           │                           │
  Pending ──> InProgress ──> Submitted ──> Fulfilled       │
                    │         (GA tickets)  (seats locked)  │
                    │                           │           │
                    │         ┌──────────────────┤           │
                    │         │                  │           │
                    │    RefundInProgress   Errored          │
                    │         │                  │           │
                    │    Refunded/Partially   Abandoned      │
                    │    Refunded              (expired)     │
                    └──────────────────────────────────────┘
```

- **Pending**: Order created, no items added. Auto-abandons after 10 min.
- **InProgress**: Items added, seats held. Auto-cancels after expiry timer (10 min, refreshable).
- **Submitted**: Payment authorized, general admission tickets confirmed. Seats not yet locked (for non-allocated showings).
- **Fulfilled**: Payment captured, reserved seating tickets locked, barcodes generated, confirmation sent.
- **RefundInProgress**: Refund being processed.
- **Refunded/PartiallyRefunded**: All or some line items refunded.
- **Cancelled**: Order cancelled before fulfillment.
- **Abandoned**: Expired timeout, seats released, order cleaned up.
- **Errored**: Payment or inventory failure during submission.

**Seat Availability States** (per showtime):
```
Available ──> Held (by order InProgress) ──> Sold (order Fulfilled)
      │                                        │
      └── (released on expire/cancel)          └── (released on refund)
```

### 7.2 Rules

**R1 — MPAA Rating Enforcement**
When tickets are added for an R-rated movie, the system must verify the age of each ticket holder. Anyone under 17 requires an accompanying adult (21+) ticket on the same order. Children under 6 are not permitted at R-rated movies with showtimes after 6pm local time. For NC-17, no one under 17 is admitted regardless of supervision.

**R2 — Seat Selection Gap Rule**
When selecting consecutive seats in a row, the system must prevent leaving a single empty seat gap between selected seats, between selected seats and unavailable seats, or between selected seats and the aisle. If seats B4, B5, B6 are being selected in a row where B3 is also available, the gap pattern would be B3(available) + B4(selected) + B5(selected) + B6(selected) → this is acceptable because the gap is at the edge. But B4(selected) + B5(available) + B6(selected) would be blocked because a single seat (B5) is isolated between two selected seats.

**R3 — Wheelchair and Companion Seat Pairing**
A Companion-type seat can only be selected when the linked Wheelchair seat is also selected in the same order. Conversely, when a Wheelchair seat is selected, its linked Companion seat becomes available for selection but is not mandatory (the wheelchair patron may attend alone).

**R4 — LoveSeat / Sofa Group Integrity**
LoveSeatLeft and LoveSeatRight seats in a sofa group must be selected together — a single person cannot buy only the left or right half of a love seat. The entire sofa group must be purchased as a set.

**R5 — Premium Format Surcharge Stacking**
When a showtime has a premium format (IMAX, IMAX_3D, DOLBY_CINEMA, D_BOX), a per-ticket surcharge is added on top of the base ticket price. If a format is both 3D and IMAX, both surcharges apply. The surcharge is applied at the line-item level and is visible in the price breakdown.

**R6 — Sightline Tier Eligibility**
Value-tier seats require the customer to hold a loyalty account (any tier). Premier-tier seats can be booked at no extra cost by A-List tier members; other customers pay a premium. Sightline pricing only applies to showtimes at 4pm local time or later, and is not applicable on Discount Tuesdays.

**R7 — Order Expiry and Seat Release**
An in-progress order automatically expires after 10 minutes of inactivity. When expired, all held seats are released and the order is moved to Abandoned status. The customer can explicitly refresh the expiry (resets to 10 min). Any modification to the order (adding/removing items) auto-refreshes the timer. A timer cannot be extended past the showtime's `sell_until_date_time_utc`.

**R8 — Refund Window Constraint**
Tickets can only be refunded before the printed showtime (the `feature_start_date_time_utc`). After showtime starts, no refunds. Concessions can only be refunded if they haven't been picked up or delivered. Convenience/booking fees are non-refundable unless the entire order is cancelled before showtime.

**R9 — Discount Tuesday Pricing**
On Tuesdays (theatre local time), all ticket prices are overridden at a flat $5 rate, except premium format surcharges which still apply. Sightline tier pricing does not apply on Tuesdays. This only applies to standard ticket types (not special engagements or passes).

**R10 — Concession Combo Substitution**
When a combo/bundle product is ordered, the constituent items are automatically included. If the customer modifies the combo (e.g., upgrades the popcorn size), the price adjusts to reflect the difference. A modifier that is marked as required must have exactly `max_selections` choices selected before the item can be added to the order.

### 7.3 Dependencies

**D1 — Ticket-Seat-Showtime Consistency**
Every ticket line item must reference a valid seat that belongs to the showtime's seat layout, and that seat must be marked `available` at the time of addition. The system must verify the seat is in the correct screen for the showtime.

**D2 — Ticket Count vs. Seat Count**
The number of ticket line items for a given showtime in an order must exactly match the number of selected seats for that showtime. You cannot add 3 tickets to 2 seats, nor 2 tickets to 3 seats.

**D3 — Age-Based Ticket Type Eligibility**
A ticket type (Adult, Child, Senior) has age eligibility constraints. The system must validate that the person using the ticket meets the age criteria. For online orders, the customer must declare the age category and, for R/NC-17 rated movies, may be required to show ID at pickup.

**D4 — Loyalty Points Balance Check**
When adding a loyalty points payment, the system must verify that the account has sufficient points (including points already committed to any rewards applied to the order). The `points_remaining` after deducting reward costs must be enough to cover the points-payable portion of the order.

**D5 — Gift Card Balance Check**
When adding a gift card payment, the system must check that the gift card has sufficient remaining balance. If partial, the remaining balance must be covered by another payment method before the order can be submitted.

**D6 — Payment Total Match**
The sum of all payment amounts must exactly equal the order total (including tax and fees) before the order can be submitted. Overpayment or underpayment is not allowed.

**D7 — Showtime Sell-By Deadline**
Tickets cannot be added to an order if the current time is past the showtime's `sell_until_date_time_utc`. The order's expiry timer cannot be extended past this deadline.

**D8 — Auditorium Capacity for Concession Delivery**
The number of delivery-to-seat concession slots for a given time window is limited by auditorium capacity and kitchen bandwidth. The system must check that the selected `delivery_time_id` has `available_slots > 0` before adding a delivery-to-seat concession.

### 7.4 Constraints

**C1 — Maximum Tickets Per Order**
A single order cannot contain more than 15 tickets total, across all showtimes. This prevents bulk purchasing that would trigger group sales workflows.

**C2 — Maximum Tickets Per Showtime Per Order**
A single order cannot contain more than 10 tickets for the same showtime, to prevent a single order from clearing out an entire row.

**C3 — Maximum Concession Quantity Per Product**
A single concession product cannot be ordered more than 50 times in one order (e.g., 50 individual bottles of water). Combo products count as 1 toward this limit regardless of component count.

**C4 — Booking Fee Waiver**
Booking fees are automatically waived for orders associated with a loyalty account at the "Premier" tier or above. For "Insider" tier, booking fees are reduced by 50%. Non-members pay full fees.

**C5 — Same-Theatre Constraint**
All items in a single order must be for the same theatre. An order cannot contain tickets for Theatre A and concessions for Theatre B.

**C6 — Trailer Duration & Feature Start**
The actual movie feature start time is `show_date_time + trailer_duration_minutes`. The sell-by deadline is 15 minutes after feature start (the "15-minute grace" common in real theaters — allowing late arrivals but cutting off sales after the movie is well underway).

**C7 — Loyalty Points Earning Delay**
Points earned from ticket purchases are not available for redemption until 24 hours after the showtime has passed, preventing immediate recycling of points. Points earned from concession purchases are available after the theatre's local end-of-day.

**C8 — Points Expiration**
Loyalty points expire 12 months after the date they were earned, on a first-in-first-out basis. The system must track point issuance batches and apply the oldest points first when redeeming.

---

## 8. Reference Data

### 8.1 Movies

| Title | Genre | MPAA Rating | Runtime (min) | Release Date |
|---|---|---|---|---|
| Starfall: The Awakening | SCI_FI | PG-13 | 148 | 2026-06-19 |
| The Last Detective | THRILLER | R | 132 | 2026-06-12 |
| Ocean's Whisper | DRAMA | PG | 118 | 2026-05-29 |
| Laugh Factory 3 | COMEDY | PG-13 | 96 | 2026-06-26 |
| Midnight Coven | HORROR | R | 108 | 2026-06-05 |
| Dragon Realm | ANIMATION | G | 92 | 2026-06-12 |
| Circuit Breaker | ACTION | PG-13 | 135 | 2026-07-03 |
| Echoes of Tomorrow | SCI_FI | PG-13 | 142 | 2026-07-10 |
| The Art of Falling | ROMANCE | PG-13 | 104 | 2026-06-19 |
| Desert Storm | ACTION | R | 128 | 2026-05-22 |
| Pixel Perfect | COMEDY | PG | 88 | 2026-05-15 |
| Shadow Protocol | THRILLER | R | 140 | 2026-07-17 |
| The Cookie Thief | ANIMATION | G | 78 | 2026-06-05 |
| Among the Stars | DOCUMENTARY | G | 95 | 2026-05-08 |
| Neon Nights | DRAMA | R | 121 | 2026-07-24 |

### 8.2 Theatres

| Name | City | State | Amenities | Market |
|---|---|---|---|---|
| AMC Empire 25 | New York | NY | ["IMAX", "DOLBY_CINEMA", "REAL_D_3D", "RESERVED_SEATING"] | new-york-city |
| AMC Lincoln Square 13 | New York | NY | ["IMAX", "DOLBY_CINEMA", "RESERVED_SEATING"] | new-york-city |
| AMC Burbank 16 | Burbank | CA | ["IMAX", "REAL_D_3D", "D_BOX", "RESERVED_SEATING"] | los-angeles |
| AMC Century City 15 | Los Angeles | CA | ["DOLBY_CINEMA", "REAL_D_3D", "RESERVED_SEATING"] | los-angeles |
| AMC River East 21 | Chicago | IL | ["IMAX", "DOLBY_CINEMA", "REAL_D_3D", "RESERVED_SEATING"] | chicago |
| AMC Metreon 16 | San Francisco | CA | ["IMAX", "DOLBY_CINEMA", "REAL_D_3D", "D_BOX", "RESERVED_SEATING"] | san-francisco |
| AMC Georgetown 14 | Washington | DC | ["IMAX", "REAL_D_3D", "RESERVED_SEATING"] | washington-dc |
| AMC Boston Common 19 | Boston | MA | ["IMAX", "DOLBY_CINEMA", "REAL_D_3D", "RESERVED_SEATING"] | boston |
| AMC Houston 8 | Houston | TX | ["REAL_D_3D", "RESERVED_SEATING"] | houston |
| AMC Northpark 15 | Dallas | TX | ["IMAX", "DOLBY_CINEMA", "RESERVED_SEATING"] | dallas |
| AMC Southcenter 16 | Seattle | WA | ["IMAX", "REAL_D_3D", "RESERVED_SEATING"] | seattle |
| AMC Miami Lakes 13 | Miami | FL | ["REAL_D_3D", "RESERVED_SEATING"] | miami |

### 8.3 Ticket Types

| Code | Name | Min Age | Max Age | Description |
|---|---|---|---|---|
| ADULT | Adult | 13 | 64 | Standard adult admission |
| CHILD | Child | 2 | 12 | Child admission (ages 2-12) |
| SENIOR | Senior | 65 | null | Senior admission (ages 65+) |
| INFANT | Infant | 0 | 1 | Infant on lap (free, no seat) |

### 8.4 Seat Layout Example (Screen 1 — 7 rows × 9 columns)

A typical AMC-style layout with love seats in row 1 and wheelchair+companion in row 5:

| Row | Col1 | Col2 | Col3 | Col4 | Col5 | Col6 | Col7 | Col8 | Col9 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | NotASeat | LoveL-A8 | LoveR-A7 | LoveL-A6 | LoveR-A5 | LoveL-A4 | LoveR-A3 | LoveL-A2 | LoveR-A1 |
| 2 | NotASeat | Reserve-B8 | Reserve-B7 | Reserve-B6 | Reserve-B5 | Reserve-B4 | Reserve-B3 | Reserve-B2 | Reserve-B1 |
| 3 | NotASeat | Reserve-C8 | Reserve-C7 | Reserve-C6 | Reserve-C5 | Reserve-C4 | Reserve-C3 | Reserve-C2 | Reserve-C1 |
| 4 | NotASeat | Reserve-D8 | Reserve-D7 | Reserve-D6 | Reserve-D5 | Reserve-D4 | Reserve-D3 | Reserve-D2 | Reserve-D1 |
| 5 | Wheel-E8 | Comp-E7 | Reserve-E6 | Reserve-E5 | Reserve-E4 | Reserve-E3 | Reserve-E2 | Reserve-E1 | NotASeat |
| 6 | Reserve-F8 | Reserve-F7 | Reserve-F6 | Reserve-F5 | Reserve-F4 | Reserve-F3 | Reserve-F2 | Reserve-F1 | NotASeat |
| 7 | Reserve-G8 | Reserve-G7 | Reserve-G6 | Reserve-G5 | Reserve-G4 | Reserve-G3 | Reserve-G2 | Reserve-G1 | NotASeat |

Seat tier mapping: Row 1 = Premier (love seats), Rows 2-4 = Standard, Row 5 = Standard (with wheelchair), Rows 6-7 = Value (front rows are actually lower in number). Note: Row numbering convention varies — Seat A1 is at the back (love seats), G1 is at the front (value).

### 8.5 Premium Format Surcharges

| Format | Surcharge ($) |
|---|---|
| STANDARD | 0.00 |
| REAL_D_3D | 4.00 |
| IMAX | 6.00 |
| IMAX_3D | 9.00 |
| DOLBY_CINEMA | 5.00 |
| D_BOX | 5.00 |
| RPX | 4.00 |

### 8.6 Concession Products (Sample)

| Name | Category | Price ($) | Is Combo | Modifiers |
|---|---|---|---|---|
| Small Popcorn | POPCORN | 6.99 | false | — |
| Medium Popcorn | POPCORN | 8.49 | false | — |
| Large Popcorn | POPCORN | 9.99 | false | — |
| Small Soft Drink | DRINKS | 5.49 | false | Flavor (required, 1 max) |
| Medium Soft Drink | DRINKS | 6.49 | false | Flavor (required, 1 max) |
| Large Soft Drink | DRINKS | 7.49 | false | Flavor (required, 1 max) |
| Bottled Water | DRINKS | 4.99 | false | — |
| Nachos | NACHOS | 7.99 | false | Cheese type (required, 1 max) |
| Candy Box | CANDY | 4.99 | false | Candy type (required, 1 max) |
| Medium Combo | COMBO | 12.99 | true | Drink flavor (required, 1 max) |
| Large Combo | COMBO | 15.99 | true | Drink flavor (required, 1 max) |
| Kids' Pack | COMBO | 8.99 | true | — |

**Combo components**: Medium Combo = Medium Popcorn + Medium Soft Drink. Large Combo = Large Popcorn + Large Soft Drink. Kids' Pack = Small Popcorn + Small Soft Drink + Candy Box.

**Modifier options** (for Drink Flavor): Coca-Cola, Diet Coke, Sprite, Dr Pepper, Lemonade, Orange Fanta (all $0 price adjustment).

### 8.7 Loyalty Rewards

| Name | Type | Points Cost | Description |
|---|---|---|---|
| Free Small Popcorn | FREE_CONCESSION | 100 | Redeem for one small popcorn |
| Free Small Drink | FREE_CONCESSION | 100 | Redeem for one small soft drink |
| Free Standard Ticket | FREE_TICKET | 500 | Any standard 2D ticket before 4pm |
| Free Any Ticket (up to $13) | FREE_TICKET | 750 | Covers standard ticket, pay surcharge for premium |
| $5 Concession Credit | DISCOUNTED_CONCESSION | 200 | $5 off any concession purchase |
| 20% Off Ticket | DISCOUNTED_TICKET | 300 | 20% off one ticket, premium surcharge still applies |

### 8.8 MPAA Rating Policies

| Rating | Under 17 Policy | Under 6 Policy (R only) |
|---|---|---|
| G | No restrictions | No restrictions |
| PG | No restrictions | No restrictions |
| PG-13 | No restrictions (advisory) | No restrictions |
| R | Must be accompanied by parent/guardian 21+ | Not allowed after 6pm |
| NC-17 | Not admitted | Not admitted |
| NR | Treated as R | Treated as R |

---

## 9. Sources

| URL | Contribution |
|---|---|
| `https://developer.vista.co/digital-platform/seating/` | Seat types (Normal, Wheelchair, Companion, Sofa), seat selection rules (gap rule, sofa integrity, companion pairing), seat allocation modes, seat preview vs live mode, existing orders API |
| `https://developer.vista.co/digital-platform/` | Digital Platform overview, capabilities (films, showtimes, ticketing, seating, concessions, loyalty, payments) |
| `https://developer.vista.co/digital-platform/orders/expiry` | Order expiry concept, expiry configuration, auto-extend behavior, manually extending expiry, client expectations for handling expired orders |
| `https://developer.vista.co/openapi/digital-platform/openapi/ticket-prices/ocapiticketprices_getticketpricesforshowtime/` | Ticket price model with restrictions (Member, MemberReward, Voucher, Discount), booking fees, price including/excluding tax, quantity limits, default price flag |
| `https://developer.movieglu.com/` | Movie listing endpoints (now showing, coming soon), showtimes by cinema/film, geo-based search within 75 miles, cinema details, film metadata |
| `https://developers.amctheatres.com/` | API architecture (HAL, versioning by resource family), authentication via API key, order lifecycle (Create → Add Products → Add Payment → Fulfill), theatre/movie/showtime endpoints, seating layout types and tiers (Premier/Regular), concessions with combo components and modifier groups, refund windows and eligibility, loyalty (tiers, points, earn/redeem), barcode generation |
| `https://github.com/api-evangelist/amc-entertainment-holdings` | Reconstructed OpenAPI spec for AMC API (73 paths, 45 schemas), resource families and versions, sample JSON structures for movies/theatres/showtimes/orders/loyalty |
| `https://gist.github.com/ejoliet/922f8beb6430681cd78adb3373037db6` | Comprehensive LLM-friendly summary of all AMC API endpoints, parameter names, entity fields, error codes for refunds and fee waivers, complete attribute/concession/order/seating schemas |
| `https://en.wikipedia.org/wiki/Motion_Picture_Association_film_rating_system` | MPA film rating definitions (G, PG, PG-13, R, NC-17, NR), rating descriptors, trailer rating bands, history |
| `https://www.amctheatres.com/ratings-information` | AMC-specific R-rated policies (children under 6 not allowed after 6pm, ID requirements) |
| `https://www.npr.org/2023/02/07/1155011723/amc-theatres-ticket-prices-sightline` | AMC Sightline variable pricing (Value/Standard/Premier tiers), $5 Discount Tuesdays, A-List benefits, time-of-day applicability (4pm+) |
| `https://investor.amctheatres.com/news-events/press-releases/detail/32/` | Official AMC Sightline announcement with tier structure and eligible memberships |
| `https://www.amctheatres.com/faqs/movie-tickets` | FAQ on payment types, refund policy (before showtime), convenience fee non-refundability, special engagement pass restrictions |
| `https://tickets.mayacinemas.com/WSVistaWebClient/api-docs/creating-orders/ordering-concessions` | Vista Connect API concession ordering flow, parent sales/alternate items (soda flavors), pricing in cents, combo structures |
| `https://tickets.mayacinemas.com/WSVistaWebClient/api-docs/creating-orders/ticket-discounts` | Discount code application, member-only discounts, loyalty points cost for discounts, ticket type codes and area category codes |
| `https://tickets.mayacinemas.com/WSVistaWebClient/api-docs/payment/loyalty-points-payments` | Loyalty points payment balance, redemption rate, payable value calculation, points restriction by item class |
| `https://tickets.mayacinemas.com/WSVistaWebClient/api-docs/loyalty/member-authentication` | Loyalty auth methods (token-based vs legacy), JWT token flow, credential types supported |
| `https://help.vista.co/hc/en-nz/articles/4416512221081-Working-with-session-times` | Showtime session timing: trailer duration (15-20 min typical), interval duration, cleanup duration (15 min typical), session duration formula |
| `https://help.vista.co/hc/en-nz/articles/12116303258905-Configuring-a-seating-layout-in-Cinema-Manager` | Seating layout configuration in Vista Cinema Manager: how seats are structured per screen, row/column grid |
| `https://millfac.com/blog/movie-theater-cleaning-program` | Auditorium turnover details: 12-18 minute window between showings, 15-minute standard, seat inspection and cleaning protocol |
| `https://www.filmratings.com/` | Official MPA film ratings home, rating definitions and descriptors |
| `https://www.cinemark.com/cinemark-movie-rewards-faq/cinemark-movie-rewards-faq` | Loyalty program structure: free tier (Movie Fan) vs paid tier (Movie Club), earning rates, point expiry (12 months), points redemption for tickets and concessions |
| `https://xscapetheatres.com/rewards` | Loyalty points tables: 100 pts = popcorn, 200 = drink, 500 = ticket. Point earning structure (1 pt/$1). Tiered membership structure |
| `https://developer.vista.co/openapi/digital-platform/openapi/ticket-prices/ocapiticketprices_getticketpricesforshowtime/` | API reference for ticket price restrictions, member rewards, discount codes, voucher types |