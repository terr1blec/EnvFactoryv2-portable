# Hill Country Weekend — Texas Hill Country Lodging + Winery Reservation Environment

## 1. Direction
A destination-booking environment for researching and reserving a late-August (Fri–Sun) Texas Hill Country weekend in and around Fredericksburg, TX: Fredericksburg-area lodging (Expedia Rapid–style hotel booking), Wine Road 290 winery tasting reservations (Tock-style prepaid experiences), and the 290 Wine Shuttle hop-on/hop-off pass — all aggregated into one trip plan. This is the first environment in the catalogue, filling the travel/leisure domain with a coherent *research → book → verify → cancel* loop across three real booking systems.

## 2. Overview
The environment models the real ecosystem a traveler uses to plan a Fredericksburg weekend:
- **Lodging** is booked through an Expedia **Rapid**-style hotel API: `GET /v3/properties/availability` → price-check → `POST /v3/itineraries` → `GET /v3/itineraries/{id}` (retrieve) and cancel. Itineraries carry an `itinerary_id` and per-room confirmation numbers (source: [Expedia Group Developer Hub — Rapid Lodging](https://developers.expediagroup.com/rapid/lodging/booking/multi-room-type)).
- **Winery tastings** are booked Tock-style: each winery offers priced **experiences** (varieties `PREPAID`, `DEPOSIT`, `RESERVATION`, `EVENT`), with optional **add-ons**, automatic **fees**, cents-based pricing, an 8-character `confirmation_code`, and a `PartyState` lifecycle (`EXPECTED → ARRIVED → SEATED → LEFT`, plus `CANCELLED`/`NO_SHOW`) (source: [Tock Reservation Data Model](https://api.exploretock.com/docs/latest/reservation.html) and [swagger](https://api.exploretock.com/docs/latest/reservation.swagger.json)).
- **Transport** is the real [290 Wine Shuttle](https://290wineshuttle.com/shuttle-service): hop-on/hop-off from Inn on Barons Creek, Saturdays 11am–6pm (also Fri/Sun), pickups every 15 minutes, $49.99 all-day pass, optional $5 merchandise collection, full refund if cancelled ≥24h before (cutoff 11am Friday for Saturday).
- **Trip** is the environment's aggregation layer: one weekend plan (check-in/check-out, party size, patron) that references the lodging itinerary, winery reservations, and shuttle pass so an agent can plan and verify the whole stay.

All entities, fields, rules, and response shapes below trace to the cited real sources; where the environment standardizes a cross-provider default (e.g., a 48-hour winery cancellation policy), it is labeled as such.

## 3. Entities

### 3.1 `patron` (guest) — from [Tock Patron](https://api.exploretock.com/docs/latest/reservation.html#tocktix.external.Patron) and [Tock Guest Data Model](https://api.exploretock.com/docs/latest/guest_profile.html)
Identifies the traveler across all bookings. Unique email.
| field | type | constraints | default | description |
|---|---|---|---|---|
| `id` | uint64 | system-generated | — | unique patron id (Tock `Patron.id`) |
| `email` | string | required, unique | — | no two patrons share an email |
| `first_name` | string | required | — | Tock `Patron.firstName` |
| `last_name` | string | required | — | Tock `Patron.lastName` |
| `phone` | string | optional | — | Tock `Patron.phone`, without country code |
| `phone_country_code` | string | optional | — | e.g. `"+1 US"` |
| `zip_code` | string | optional | — | Tock `Patron.zipCode` |
| `iso_country_code` | string | optional | `"US"` | Tock `Patron.isoCountryCode` |

### 3.2 `property` (lodging) — Expedia-style property; real Fredericksburg-area names from [Visit Fredericksburg lodging pages](https://www.visitfredericksburgtx.com/hotels-lodging/) and [TripAdvisor/Booking.com listings]
| field | type | constraints | default | description |
|---|---|---|---|---|
| `property_id` | string | required, unique | — | Expedia `property_id` (e.g. `"19"` in Rapid examples) |
| `name` | string | required | — | e.g. Hangar Hotel, Hoffman Haus, Carter Creek Winery Resort & Spa |
| `property_type` | enum | hotel / bed_and_breakfast / winery_resort / cabin / motel | — | Visit Fredericksburg categories |
| `address` | string | required | — | real address where known (e.g. Main Street B&B 337 E Main St) |
| `city` | string | required | — | Fredericksburg / Johnson City / Stonewall |
| `zip_code` | string | required | — | 78624 (Fredericksburg), 78636 (Johnson City), 78671 (Stonewall) |
| `star_rating` | number 1–5 | optional | — | Rapid `star_rating` |
| `amenities` | string[] | optional | [] | pool, breakfast_included, pet_friendly, parking, wifi (Rapid `amenities`) |
| `resort_fee_usd` | int | optional | 0 | e.g. Carter Creek's documented daily **$25 Resort Amenity Fee** ([cartercreek.com terms](https://www.cartercreek.com/accommodations/hotel-terms-and-conditions)) |
| `weekend_min_stay` | int | optional | 1 | e.g. 2-night minimum for Fri/Sat at B&Bs and winery resorts |
| `cancellation_cutoff_hours` | int | default 48 | 48 | environment-standardized lodging cancellation notice |
| `description` | string | required | — | marketing copy distilled from property sites |

### 3.3 `room_rate` (bookable room/rate) — from Expedia Rapid `rooms[].rates[]`
| field | type | constraints | description |
|---|---|---|---|
| `room_id` | string | unique per property | Rapid `rooms[].id` (e.g. `"212410677"`) |
| `room_name` | string | — | e.g. "Luxe Room", "Deluxe King Villa" |
| `bed_groups` | string[] | — | e.g. ["1 King Bed"], ["2 Queen Beds"] (Rapid `bed_groups[].description`) |
| `sleeps` | int | 1–8 | derived from bed configuration |
| `rate_id` | string | unique per room | Rapid `rates[].id` (e.g. `"236167773"`) |
| `rate_name` | string | — | e.g. "Standard Rate", "B&B Package" |
| `status` | enum | available / price_changed / sold_out | Rapid `rates[].status` |
| `available_rooms` | int | ≥0 | Rapid `rates[].available_rooms` |
| `refundable` | bool | — | Rapid `rates[].refundable` |
| `nightly_rate_cents` | uint64 | >0 | per-night price in cents (Rapid prices in currency base units; environment keeps cents for consistency with Tock) |
| `cancel_penalties` | object[] | — | Rapid `cancel_penalties` (see §5) |
| `merchant_of_record` | enum | expedia / property | Rapid `merchant_of_record` |

### 3.4 `lodging_itinerary` (booking) — from Expedia Rapid `POST /v3/itineraries` and Manage Booking
| field | type | constraints | description |
|---|---|---|---|
| `itinerary_id` | string | unique, system-generated | numeric string like `"7069459818327"` (Rapid create-booking response) |
| `property_id` | string | FK → property | — |
| `checkin` | date | required | Rapid `checkin` |
| `checkout` | date | required | Rapid `checkout` |
| `rooms` | object[] | required | per-room `{room_id, rate_id, given_name, family_name, traveler_reference}` |
| `traveler` | object | required | `{email, first_name, last_name}` |
| `status` | enum | booked / held / cancelled | Rapid itinerary status |
| `confirmation_numbers` | string[] | set on book | per-room property confirmation numbers (Rapid Manage Booking) |
| `totals` | object | required | `{billable_currency: "USD", room_total_cents, tax_cents, resort_fee_cents, grand_total_cents}` (Rapid returns totals in `billable_currency`) |
| `cancel_penalties` | object[] | — | applicable at cancel time |
| `created_timestamp_ms` | uint64 | — | created time |
| `links` | object | — | `{retrieve: {method: "GET", href: "/v3/itineraries/{id}?token=..."}}` |

### 3.5 `winery` — real Wine Road 290 wineries from [wineroad290.com/wineries](https://wineroad290.com/wineries/) and [Visit Fredericksburg Wineries](https://www.visitfredericksburgtx.com/things-to-do/wineries/)
| field | type | constraints | description |
|---|---|---|---|
| `winery_id` | string | unique | e.g. `"grape-creek"` |
| `name` | string | — | real names (Becker Vineyards, Grape Creek Vineyards, Signor Vineyards, Messina Hof Hill Country, …) |
| `region` | enum | highway_290 / downtown / hye / stonewall / johnson_city | Wine Road 290 + urban tasting rooms |
| `address` | string | optional | real where verified (Becker: 464 Becker Farms Rd; shuttle departs 308 S Washington St) |
| `features` | string[] | — | from Wine Road 290 filter set: `290_shuttle_stop`, `working_estate`, `dog_friendly`, `21+_only`, `under_21_allowed`, `full_service_restaurant`, `sparkling_tastings`, `on_site_lodging`, `private_barrel_tastings`, `winery_tours`, `cheese_trays` |
| `tasting_fee_avg_usd` | int | — | shuttle FAQ: **tastings average $22** ([290wineshuttle.com](https://290wineshuttle.com/shuttle-service)) |
| `booking_system` | enum | tock / cellarpass / walk_in | most Wine Road 290 wineries reserve through Tock; environment books the `tock` ones |
| `description` | string | — | distilled from winery marketing copy |

### 3.6 `tasting_experience` — from [Tock PurchasedExperience / ExperienceVariety](https://api.exploretock.com/docs/latest/reservation.html#tocktix.external.reservation.PurchasedExperience)
| field | type | constraints | description |
|---|---|---|---|
| `id` | uint64 | unique per winery | Tock `PurchasedExperience.id` |
| `winery_id` | string | FK → winery | — |
| `name` | string | — | e.g. "Estate Tour & Barrel Tasting", "Reserve Tasting", "Sparkling Flight & Bites" |
| `amount_cents` | uint64 | ≥0 | Tock `amountCents` (Becker reserve tasting ≈ $25/person; Grape Creek tastings $18–$35; Taste & Tour +$35) |
| `variety` | enum | RESERVATION / PREPAID / DEPOSIT / EVENT | Tock `ExperienceVariety` |
| `duration_minutes` | int | 45–120 | typical seated tasting/tour lengths |
| `min_party_size` / `max_party_size` | int | 1–12 | e.g. Grape Creek estate tour min group of 4 ([heathfamilybrands.com](https://heathfamilybrands.com/grape-creek-vineyards/)) |
| `time_slots` | time[] | per service day | Tock-style availability (e.g. 10:15, 11:30, 12:45, 14:00, 15:15) |
| `cancellation_policy` | enum | flexible_48h / non_refundable | environment-standardized per experience tier |
| `description` | string | — | marketing copy |

### 3.7 `winery_reservation` — faithful subset of [Tock Reservation](https://api.exploretock.com/docs/latest/reservation.html)
| field | type | description |
|---|---|---|
| `id` | uint64 | unique reservation id |
| `business` | object | `{id, name, domain_name, locale: "en-us", currency_code: "USD", time_zone: "America/Chicago"}` (Tock `Business`) |
| `date_time` | string | start time in business TZ, 24h `"HH:MM"` (Tock `dateTime`) |
| `party_size` | int32 | Tock `partySize` |
| `experience` | object | Tock `PurchasedExperience` |
| `option` | object[] | add-ons (e.g. cheese plate, charcuterie) — Tock `PurchasedOption` |
| `fee` | object[] | automatic fees (e.g. large-party fee) — Tock `PurchasedFee` |
| `subtotal_cents`, `tax_rate`, `tax_cents`, `service_charge_cents`, `gratuity_cents` | int/float | Tock receipt fields |
| `total_price_cents` | int32 | Tock `totalPriceCents` |
| `net_amount_paid_cents` | int32 | Tock `netAmountPaidCents` |
| `amount_due_cents` | int32 | `totalPriceCents − netAmountPaidCents` |
| `created_timestamp`, `last_updated_timestamp`, `service_date_timestamp` | uint64 | ms since Unix epoch |
| `is_cancelled` | bool | no modifications after cancel (Tock rule) |
| `owner_patron`, `diner_patron` | object | Tock `Patron`; normally identical |
| `party_state` | enum | EXPECTED / ARRIVED / SEATED / LEFT / NO_SHOW / CANCELLED (Tock `PartyState`) |
| `sequence_id` | uint32 | increments on each edit |
| `confirmation_code` | string | **always 8 characters** (Tock), absent for walk-ins |
| `payment` | object[] | `{amount, payment_type: CREDIT_CARD|PAY_ON_SITE|TOCK_GIFT_CARD, processor_id}` (Tock `TockPayment`) |
| `refund` | object[] | `{amount, status: COMPLETE|DEFERRED|ERROR}` (Tock `Refund`) |
| `question` | object[] | checkout questions `{name, response[]}` |

### 3.8 `shuttle_pass` — from [290 Wine Shuttle](https://290wineshuttle.com/shuttle-service)
| field | type | constraints | description |
|---|---|---|---|
| `booking_id` | string | unique | pass confirmation (peek.com-style booking) |
| `service_day` | enum | friday / saturday / sunday | Saturday 11am–6pm; Fun Friday 11am–4pm; Sippin' Sunday 12pm–5pm |
| `service_date` | date | must be Fri/Sat/Sun | — |
| `party_size` | int | adults+children ≥10 | kids 10+ need their own pass |
| `price_cents` | uint64 | 4999 | all-day pass $49.99 |
| `merchandise_collection` | bool | optional | +$5.00 (500 cents) service |
| `status` | enum | confirmed / cancelled | — |
| `cancelled_refund_cents` | uint64 | 0 or full | full refund if cancelled ≥24h before (cutoff 11am Friday for Saturday) |
| `boarding_location` | string | const | "Inn on Barons Creek, 308 S Washington St, Fredericksburg, TX 78624" |

### 3.9 `trip` (environment aggregation layer)
| field | type | description |
|---|---|---|
| `trip_id` | string | unique, environment-generated |
| `patron_email` | string | owner |
| `checkin_date`, `checkout_date` | date | the Fri–Sun weekend |
| `party_size` | int | from Tock `partySize` pattern |
| `lodging_itinerary_id` | string | linked after `book_lodging` |
| `winery_reservations` | string[] | confirmation codes linked after `book_winery_reservation` |
| `shuttle_booking_id` | string | linked after `book_shuttle_pass` |
| `created_timestamp_ms` | uint64 | — |

## 4. Tools (18 total; every tool discovers an identifier, advances state, verifies an effect, or recovers)

### Research & discovery
1. **`get_weather_outlook(date)`** — planning context for late-August heat. Returns expected high/low, conditions, heat guidance (highs 90–93°F early Aug falling to ~90°F late Aug; lows ~70°F; occasional 100°F; schedule outdoor activities early/late; afternoon thunderstorm chance) ([weatherspark.com/m/7158/8](https://weatherspark.com/m/7158/8/Average-Weather-in-August-in-Fredericksburg-Texas-United-States), [stayonera.com](https://stayonera.com/travel-to-fredericksburg/best-time-to-go-to-fredericksburg-tx/)).
2. **`search_wineries(region?, feature?, shuttle_stop_only?)`** — lists Wine Road 290 wineries with features ([wineroad290.com/wineries](https://wineroad290.com/wineries/)). Returns `winery[]`.
3. **`get_winery(winery_id)`** — full winery detail + its `tasting_experience[]` (ids needed for booking).
4. **`search_lodging(checkin, checkout, occupancy, city?)`** — Expedia Rapid availability: `GET /v3/properties/availability` style; returns properties with `rooms[].rates[]` including `status`, `available_rooms`, `refundable`, `nightly_rate_cents`, `cancel_penalties`, and a `price_check` link/pointer ([Rapid multi-room example](https://developers.expediagroup.com/rapid/lodging/booking/multi-room-type)).
5. **`get_property(property_id)`** — property detail incl. `resort_fee_usd`, `weekend_min_stay`, `amenities`, `description`.
6. **`get_shuttle_info(service_date)`** — returns day type (Fri/Sat/Sun), times, price $49.99, boarding location, stops (15 wineries), kids/dog rules ([290wineshuttle.com](https://290wineshuttle.com/shuttle-service)).

### Winery booking (Tock-style)
7. **`check_winery_availability(experience_id, date, party_size)`** — returns open `time_slots` for that experience/date (Tock availability pattern; parties >8 should arrange reservations in advance per shuttle guidance).
8. **`book_winery_reservation(patron_email, experience_id, date, time, party_size, options?, payment_type?, trip_id?)`** — creates a Tock-style reservation: computes `subtotal_cents` (experience × party size + options), applies tax (e.g. 8.25% Gillespie County sales tax) and service fees, charges card or sets `PAY_ON_SITE`, sets `party_state=EXPECTED`, returns full reservation JSON with 8-char `confirmation_code`.
9. **`cancel_winery_reservation(confirmation_code)`** — marks `is_cancelled=true`, `party_state=CANCELLED`, issues `refund` per experience `cancellation_policy` (full refund if ≥48h before service date; non-refundable tier returns 0), sets `refund.status` (COMPLETE/DEFERRED).

### Lodging booking (Expedia Rapid-style)
10. **`check_lodging_price(property_id, room_id, rate_id, checkin, checkout, occupancy)`** — price-check step; verifies rate still available and returns locked price + `book` token; errors if `price_changed`/`sold_out` ([Rapid Price Check](https://developers.expediagroup.com/rapid/lodging/booking/multi-room-type)).
11. **`book_lodging(patron_email, property_id, room_id, rate_id, checkin, checkout, occupancy, traveler_details, trip_id?)`** — `POST /v3/itineraries`: creates `lodging_itinerary` with `itinerary_id` (numeric string), per-room `confirmation_numbers`, `status=booked`, totals incl. resort fee; returns `{links: {retrieve}, itinerary_id}`.
12. **`retrieve_lodging(itinerary_id)`** — Manage Booking retrieve: returns full itinerary (status, confirmation numbers, check-in/out, totals in `billable_currency`) ([Manage Booking API](https://developers.expediagroup.com/rapid/lodging/manage-booking/about-mg-booking-api)).
13. **`cancel_lodging(itinerary_id, room_id?)`** — cancel booking/room; computes `cancel_penalties` owed (free if ≥48h before check-in, else 1-night penalty); sets `status=cancelled`; returns refund summary.

### Shuttle booking
14. **`book_shuttle_pass(patron_email, service_date, party_size, merchandise_collection?, trip_id?)`** — books all-day pass ($49.99/pp, +$5 merchandise service); returns pass with `booking_id`, `status=confirmed`.
15. **`cancel_shuttle_pass(booking_id)`** — full refund if now < 24h before service start (cutoff 11am Friday for Saturday); else 0.

### Trip management
16. **`create_trip(patron_email, checkin_date, checkout_date, party_size)`** — creates weekend trip container; validates dates (Fri–Sun, late-August window), 2-night B&B minimums; returns `trip_id`.
17. **`get_trip(trip_id)`** — returns trip with all linked reservations (lodging itinerary, winery confirmations, shuttle pass) and running totals.
18. **`list_patron_reservations(patron_email)`** — all bookings for a patron across winery/lodging/shuttle (verify-effects and recovery path, e.g., after losing a confirmation code).

**Excluded as redundant/peripheral** (per instructions): Tock's guest-profile ingest, webhooks, exports, gift-card/loyalty/discount machinery, Dashboard admin ops (`serverName`, `visitTag`, `table` assignment, `walkinId`), feedback; Expedia's property-content bulk feeds, typeahead, hold/resume, hard change, credit-card recapture, B2B booking context, vacation-rental/Vrbo flows, loyalty points; shuttle event/bachelorette private tours; restaurant, distillery, and brewery booking (out of scope).

## 5. State & Rules

### Winery reservation lifecycle ([Tock PartyState](https://api.exploretock.com/docs/latest/reservation.html#tocktix.external.reservation.PartyState))
`EXPECTED` (on book) → `ARRIVED` → `SEATED` → `LEFT`. Terminal states: `CANCELLED` (via cancel tool) and `NO_SHOW` (after service date passes without arrival). **No modifications after cancellation** (Tock rule). `sequence_id` starts at 0 and increments on each edit; `last_updated_timestamp` updates on every state change.
- Pricing: experience price applies **per guest** (× `party_size`), options per unit; money in cents; `amount_due_cents = total_price_cents − net_amount_paid_cents`.
- Payment types: `CREDIT_CARD`, `PAY_ON_SITE` (Tock allows deferring collection to the venue), `TOCK_GIFT_CARD` ([PaymentType](https://api.exploretock.com/docs/latest/reservation.html#tocktix.external.reservation.PaymentType)).
- Cancellation (environment-standardized, labeled in reference data per experience): `flexible_48h` → full refund if cancelled ≥48h before `service_date`; `non_refundable` → 0 refund (tour/barrel tastings, EVENT experiences). Refunds: `status` `COMPLETE` immediately, or `DEFERRED` if within 24h of service; `ERROR` on invalid payment.
- Capacity rule: a time slot has fixed seats per experience; booking consumes `party_size` seats; `NO_SHOW` releases no seats.
- 21+ rule: `21+_only` wineries reject parties containing minors (TABC); shuttle boarding requires children ≥10 ([290wineshuttle.com](https://290wineshuttle.com/shuttle-service)).

### Lodging lifecycle ([Expedia Rapid Manage Booking](https://developers.expediagroup.com/rapid/lodging/manage-booking/about-mg-booking-api))
`booked` → (retrieve reflects property-initiated changes) → `cancelled` after cancel. `status` also `held` only if the environment used hold/resume (not implemented → always `booked`).
- Pricing: per-night rate × nights + taxes + `resort_fee_usd` × nights (e.g. Carter Creek's $25/night resort fee, [cartercreek.com](https://www.cartercreek.com/accommodations/hotel-terms-and-conditions)); totals reported in `billable_currency` USD.
- Minimum stay: `weekend_min_stay=2` for Fri check-in at B&Bs and winery resorts (documented B&B weekend practice; e.g. [fbglodging.com](https://www.fbglodging.com/) 2-night weekend stays).
- Cancellation: free if cancelled ≥48h before check-in; after cutoff, penalty = 1 night's room rate per `cancel_penalties`; `retrieve_lodging` reflects latest status.
- Availability: `rate.status` must be `available` at price-check; `available_rooms` decrements on booking; booking with `available_rooms=0` → `sold_out` error.
- Occupancy: bed configuration must satisfy `occupancy ≤ sleeps`; multi-room itineraries up to 8 rooms (Rapid multi-room limit).

### Shuttle rules ([290 Wine Shuttle](https://290wineshuttle.com/shuttle-service))
- Service days/times: **Saturday 11am–6pm** (primary, pickups every 15 min), Fun Friday 11am–4pm (single 11am pickup), Sippin' Sunday 12pm–5pm (single noon pickup). Boarding: Inn on Barons Creek, 308 S Washington St.
- Price: $49.99 all-day pass; tastings not included (avg $22); optional merchandise collection +$5.
- Refund: full refund for cancellations made ≥24h in advance; cancellation cutoff for Saturday service is **11am Friday**.
- TABC rule: shuttle may refuse/drop off guests deemed intoxicated; wineries cannot serve intoxicated guests.

### Trip & cross-entity rules
- Trip spans Fri–Sun; `party_size` must match across linked bookings (agent consistency check, reported in `get_trip`).
- A winery on the shuttle route should be booked with shuttle timing in mind (shuttle arrives each stop every 15 min; shuttle FAQ recommends "making winery reservations in route order" for groups ≥8).
- Late-August heat guidance: winery visits best before ~14:00 or after ~18:00; environment surfaces heat advisories in `get_weather_outlook` output ([stayonera.com](https://stayonera.com/travel-to-fredericksburg/best-time-to-go-to-fredericksburg-tx/)).
- Booking horizon: reservations require `service_date`/`checkin` in the future; late-August target window is the last full weekend of August (e.g., Fri Aug 28–Sun Aug 30).

## 6. Reference Data

### 6.1 Wineries (Wine Road 290 + downtown; features from [wineroad290.com](https://wineroad290.com/wineries/))
| winery_id | name | region | features (subset) | tasting fee avg |
|---|---|---|---|---|
| becker-vineyards | Becker Vineyards | stonewall | working_estate, 290_shuttle_stop, cheese_trays, winery_tours | $22 |
| grape-creek | Grape Creek Vineyards | highway_290 | working_estate, 290_shuttle_stop, full_service_restaurant, winery_tours, on_site_lodging | $25 |
| heath-sparkling | Heath Sparkling Wines | highway_290 | sparkling_tastings, 290_shuttle_stop, cheese_trays | $25 |
| invention-vineyards | Invention Vineyards | highway_290 | working_estate, 290_shuttle_stop, winery_tours | $20 |
| signor-vineyards | Signor Vineyards | highway_290 | working_estate, under_21_allowed, cheese_trays | $20 |
| messina-hof | Messina Hof Hill Country | highway_290 | on_site_lodging, 290_shuttle_stop, under_21_allowed | $18 |
| texas-wine-collective | Texas Wine Collective | highway_290 | 290_shuttle_stop, under_21_allowed, private_barrel_tastings | $20 |
| texas-heritage-vineyard | Texas Heritage Vineyard | highway_290 | 290_shuttle_stop, dog_friendly, full_service_restaurant | $20 |
| slate-theory | Slate Theory Winery | highway_290 | 290_shuttle_stop, dog_friendly | $22 |
| fat-ass-ranch | Fat Ass Ranch & Winery | highway_290 | 290_shuttle_stop, under_21_allowed | $20 |
| k-estate | K Estate Vineyards | highway_290 | working_estate, full_service_restaurant, private_barrel_tastings | $25 |
| carter-creek | Carter Creek Winery Resort & Spa | johnson_city | on_site_lodging, full_service_restaurant, winery_tours | $20 |
| ron-yates | Ron Yates | hye | working_estate, cheese_trays | $18 |
| hilmy-cellars | Hilmy Cellars | highway_290 | working_estate, dog_friendly | $18 |
| narrow-path | Narrow Path | highway_290 | working_estate, cheese_trays | $20 |
| fbg-winery | Fredericksburg Winery | downtown | urban, under_21_allowed, dog_friendly | $15 |

### 6.2 Tasting experiences (real names/prices; prices from [oursweetadventures.com](https://www.oursweetadventures.com/best-wineries-in-fredericksburg-tx/), [winetraveler.com](https://www.winetraveler.com/winery/grape-creek-vineyards/), [290winetours.com](https://290winetours.com/tours-and-pricing/))
| winery | experience | amount | variety | cancel |
|---|---|---|---|---|
| Becker Vineyards | Estate Winery Tasting | $20 | RESERVATION | flexible_48h |
| Becker Vineyards | Reserve Tasting (4 reserve wines) | $25 | PREPAID | flexible_48h |
| Grape Creek | Hill Country Tasting | $18 | RESERVATION | flexible_48h |
| Grape Creek | Premium Tasting | $35 | PREPAID | flexible_48h |
| Grape Creek | Cellar & Estate Tour with Barrel Tasting | $45 | PREPAID | non_refundable |
| Heath Sparkling | Sparkling Flight & Bites | $35 | PREPAID | flexible_48h |
| Invention Vineyards | Guided Estate Tasting | $25 | PREPAID | flexible_48h |
| Signor Vineyards | Hill Country Chic Tasting | $25 | RESERVATION | flexible_48h |
| Messina Hof | Hill Country Tasting | $15 | RESERVATION | flexible_48h |
| Texas Wine Collective | Collective Tasting Flight | $22 | RESERVATION | flexible_48h |
| K Estate | Chef's Paired Tasting (4 wines + bites) | $40 | PREPAID | flexible_48h |
| Slate Theory | Vineyard View Tasting | $25 | RESERVATION | flexible_48h |

### 6.3 Lodging properties (real names; categories from [Visit Fredericksburg](https://www.visitfredericksburgtx.com/hotels-lodging/))
| property_id | name | type | city | weekend min stay | resort fee |
|---|---|---|---|---|---|
| hangar-hotel | Hangar Hotel | hotel | Fredericksburg | 1 | 0 |
| hoffman-haus | Hoffman Haus | bed_and_breakfast | Fredericksburg | 2 | 0 |
| barons-creekside | Barons Creekside | hotel | Fredericksburg | 1 | 0 |
| inn-on-barons-creek | Inn on Barons Creek | hotel | Fredericksburg | 1 | 0 |
| main-street-bnb | Main Street Bed and Breakfast (337 E Main St) | bed_and_breakfast | Fredericksburg | 2 | 0 |
| the-winchester-lodge | The Winchester Lodge | cabin | Fredericksburg | 2 | 0 |
| country-inn-cottages | Country Inn Cottages | cabin | Fredericksburg | 2 | 0 |
| behr-house | Behr House Bed and Breakfast (1348 Royal Oaks Loop) | bed_and_breakfast | Fredericksburg | 2 | 0 |
| emigrants-inn | Emigrant's Inn | hotel | Fredericksburg | 1 | 0 |
| fredericksburg-inn-suites | Fredericksburg Inn & Suites | hotel | Fredericksburg | 1 | 0 |
| carter-creek-resort | Carter Creek Winery Resort & Spa | winery_resort | Johnson City | 2 | $25/night |
| messina-hof-lodging | Messina Hof Hill Country Resort | winery_resort | Fredericksburg | 2 | 0 |

Room/rate reference (sample, Expedia-shape): each property ships 2–4 rooms (e.g., "Deluxe King", "Luxe Room 2 Queens", "Cottage Suite"), 1–3 rates each, nightly rates in late August from ~$180 (hotel/motel) to ~$320 (winery resort Friday peak; [kayak.com Carter Creek pricing](https://www.kayak.com/Johnson-City-Hotels-Carter-Creek-Winery-Resort-Spa.6073672.ksp)), B&Bs from ~$235/night ([booking.com](https://www.booking.com/bed-and-breakfast/city/us/fredericksburg-texas.html)).

### 6.4 Shuttle schedule (verbatim from [290wineshuttle.com](https://290wineshuttle.com/shuttle-service))
- Saturday: 11am–6pm, departures every 15 min, 15 winery/distillery stops.
- Fun Friday: 11am–4pm, one 11am pickup.
- Sippin' Sunday: 12pm–5pm, one noon pickup.
- Price $49.99/person; merchandise collection $5; tastings extra (avg $22); kids ≥10 need own pass; dogs <25 lbs allowed.

### 6.5 Late-August weather (for `get_weather_outlook`)
- Highs 93°F (early Aug) falling to 90°F (late Aug); rarely below 84°F or above 98°F; lows ~70°F ([weatherspark.com](https://weatherspark.com/m/7158/8/Average-Weather-in-August-in-Fredericksburg-Texas-United-States)).
- Summer highs mid-90s, occasionally 100°F; hot and dry; schedule outdoor activities early/late ([hillcountrypremier.com](https://www.hillcountrypremier.com/what-is-the-weather-like-in-the-texas-hill-country/), [stayonera.com](https://stayonera.com/travel-to-fredericksburg/best-time-to-go-to-fredericksburg-tx/)).
- Gillespie County burn-ban possible (check before fire pits at rentals; [visitfredericksburgtx.com](https://www.visitfredericksburgtx.com/hotels-lodging/bed-breakfasts/)).

## 7. Response Examples

### 7.1 `book_winery_reservation` — Tock-shaped reservation (verbatim field set from [Tock Reservation swagger](https://api.exploretock.com/docs/latest/reservation.swagger.json); values illustrative)
```json
{
  "reservation": {
    "id": 441203,
    "business": {
      "id": 291, "name": "Grape Creek Vineyards", "domainName": "grapecreek",
      "locale": "en-us", "currencyCode": "USD", "timeZone": "America/Chicago"
    },
    "dateTime": "13:15",
    "partySize": 2,
    "experience": {
      "id": 88121, "name": "Cellar & Estate Tour with Barrel Tasting",
      "amountCents": 9000, "posSku": "GC-TOUR", "variety": "PREPAID"
    },
    "option": [ { "id": 312, "name": "Cheese Tray", "amountCents": 1800, "posSku": "GC-CHZ" } ],
    "fee": [],
    "subtotalCents": 19800,
    "taxRate": 0.0825, "taxCents": 1634,
    "serviceChargeCents": 0, "gratuityCents": 0,
    "totalPriceCents": 21434,
    "discount": [], "compAmountCents": 0,
    "netAmountPaidCents": 21434, "amountDueCents": 0,
    "createdTimestamp": 1785931200000,
    "lastUpdatedTimestamp": 1785931200000,
    "serviceDateTimestamp": 1786996800000,
    "transferredOut": false, "isCancelled": false,
    "ownerPatron": { "id": 90211, "email": "a.guest@gmail.com", "firstName": "Alex", "lastName": "Guest", "zipCode": "78701", "isoCountryCode": "US" },
    "dinerPatron": { "id": 90211, "email": "a.guest@gmail.com", "firstName": "Alex", "lastName": "Guest", "zipCode": "78701" },
    "sequenceId": 0,
    "confirmationCode": "VK4X2M8P",
    "partyState": "EXPECTED",
    "payment": [ { "id": 7701, "amount": 21434, "paymentType": "CREDIT_CARD", "processorId": "pi_3P…", "processorFeeCents": 640, "tockFeeCents": 640 } ],
    "refund": [],
    "question": [ { "name": "Arrival mode", "response": ["290 Wine Shuttle"] } ]
  }
}
```

### 7.2 `cancel_winery_reservation` — refund object per [Tock Refund](https://api.exploretock.com/docs/latest/reservation.html#tocktix.external.reservation.Refund)
```json
{ "reservation": { "id": 441203, "isCancelled": true, "partyState": "CANCELLED",
    "sequenceId": 1, "lastUpdatedTimestamp": 1785936000000,
    "refund": [ { "id": 5510, "amount": 21434, "isDispute": false, "status": "COMPLETE", "processorId": "re_3P…", "processorFeeRefundedCents": 640, "tockFeeRefundedCents": 640 } ] } }
```

### 7.3 `search_lodging` — Expedia Rapid availability shape (verbatim from [Rapid multi-room example](https://developers.expediagroup.com/rapid/lodging/booking/multi-room-type))
```json
[ { "property_id": "carter-creek-resort", "status": "available",
    "rooms": [ { "id": "212410677", "room_name": "Deluxe King Villa",
        "rates": [ { "id": "236167773", "status": "available", "available_rooms": 22,
            "refundable": true, "merchant_of_record": "expedia",
            "bed_groups": { "37321": { "id": "37321", "description": "1 King Bed" } },
            "cancel_penalties": [],
            "links": { "price_check": { "method": "GET", "href": "/v3/properties/carter-creek-resort/rooms/212410677/rates/236167773?token=…" } } } ] } ],
    "links": { "price_check_multi_room": { "method": "POST", "href": "/v3/properties/carter-creek-resort/rooms?token=…" } },
    "score": 603 } ]
```

### 7.4 `book_lodging` — Expedia Rapid create-booking response (verbatim shape from [Rapid multi-room example](https://developers.expediagroup.com/rapid/lodging/booking/multi-room-type); environment adds totals)
```json
{ "links": { "retrieve": { "method": "GET", "href": "/v3/itineraries/7069459818327?token=REhZ…" } },
  "itinerary_id": "7069459818327" }
```
Environment-side stored itinerary (returned by `retrieve_lodging`, modeled on Rapid Manage Booking): `{ "itinerary_id": "7069459818327", "property_id": "carter-creek-resort", "checkin": "2026-08-28", "checkout": "2026-08-30", "status": "booked", "rooms": [ { "id": "212410677", "confirmation_number": "CC-8842113", "room_id": "212410677", "status": "booked", "rates": { "id": "236167773", "status": "available", "totals": { "room_total": 64000, "tax": 5280, "resort_fee": 5000, "grand_total": 74280, "billable_currency": "USD" } } } ] }`

### 7.5 `book_shuttle_pass` — pass confirmation (modeled on [peek.com booking](https://book.peek.com/s/47aef7cc-3a4e-45db-911b-273b8ad8229a/xNMM) flow + shuttle policy)
```json
{ "booking_id": "SH-29A7C", "service_day": "saturday", "service_date": "2026-08-29",
  "party_size": 2, "price_cents": 9998, "merchandise_collection": true, "merchandise_fee_cents": 500,
  "status": "confirmed", "boarding_location": "Inn on Barons Creek, 308 S Washington St, Fredericksburg, TX 78624",
  "service_hours": "11:00–18:00", "pickup_frequency_minutes": 15,
  "refund_policy": "Full refund if cancelled >= 24h in advance; Saturday cutoff 11:00 Friday" }
```

### 7.6 `get_trip` — aggregated weekend plan
```json
{ "trip_id": "TRIP-A1B2C3", "patron_email": "a.guest@gmail.com",
  "checkin_date": "2026-08-28", "checkout_date": "2026-08-30", "party_size": 2,
  "lodging": { "itinerary_id": "7069459818327", "property": "Carter Creek Winery Resort & Spa", "status": "booked", "grand_total_cents": 74280 },
  "winery_reservations": [ { "confirmation_code": "VK4X2M8P", "winery": "Grape Creek Vineyards", "experience": "Cellar & Estate Tour with Barrel Tasting", "date_time": "2026-08-29T13:15", "party_state": "EXPECTED", "total_price_cents": 21434 } ],
  "shuttle": { "booking_id": "SH-29A7C", "service_date": "2026-08-29", "status": "confirmed", "total_cents": 10498 },
  "trip_total_cents": 106212 }
```