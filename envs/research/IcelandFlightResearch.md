# 1. Direction

A **flight-research workspace** (no booking) that faithfully reproduces the Amadeus Self-Service air APIs — Flight Offers Search, Flight Offers Price, Flight Price Analysis, Fare Search Analytics, and Airport & City Search — to compare **West Michigan → Keflavík (KEF)** routings for the **September 8–16, 2026** Iceland photo trip, layered with FAA/TSA photo-gear and airline baggage-allowance lookups and evaluated **against the saved trip plan** from `IcelandPhotoTripPlanner`. It fills the gap left by `IcelandPhotoTripPlanner` (which plans *when/where* to shoot but has no way to buy, compare, or time the flights) and by `HillCountryWeekend` (which books lodging/tastings but has no fare-timing or carry-on-gear research surface).

# 2. Overview

The workspace models a research-only pre-booking workflow for one traveler flying **GRR (Gerald R. Ford Intl) ⇄ KEF** with a round trip departing **2026-09-08** and returning **2026-09-16** (workspace clock: **2026-07-15**). Core resources: **Airports** (discovered via Amadeus `reference-data/locations`), **FlightOffers** (returned by Amadeus `shopping/flight-offers` and re-priced by `shopping/flight-offers/pricing`), **PriceMetrics** and **FareSearchStats** (Amadeus analytics for fare timing), **SavedFlightOptions** (workspace compare list), the seeded **TripPlan** (a read-only snapshot of the planned Iceland photo itinerary, structurally compatible with `IcelandPhotoTripPlanner`'s `TripWindow`/`ItineraryEntry`), and **GearItems / TsaItemRules / AirlineBaggagePolicies / PackingList** for photo-gear logistics. Flight research tools reproduce the Amadeus HTTP contract (request parameters, response envelope, `dictionaries`, error body) verbatim; the workspace layer adds saving/comparing options, fare-timing verdicts, flight-vs-plan fit, and gear-to-allowance checks. **No booking endpoints are exposed** (`POST /v1/booking/flight-orders` is explicitly out of scope).

# 3. Entities

Field names are snake_case in the entity layer; the **Response Examples** section shows the verbatim camelCase JSON keys of the underlying APIs and should be treated as the wire contract.

### 3.1 `Airport` — Amadeus Airport & City Search location record
Purpose: discover valid origin/destination/hub IATA codes for every flight and analytics tool; identifier source for `search_flight_offers`, `get_price_metrics`, `get_fare_search_stats`.
- `id` string — Amadeus location id, `"A" + IATA` for airports, `"C" + code` for cities (e.g., `AGRR`, `CREK`).
- `sub_type` string — `AIRPORT` or `CITY`.
- `name` string — display name (e.g., `GERALD R FORD INTL`).
- `detailed_name` string — long name.
- `time_zone_offset` string — e.g., `-05:00`.
- `iata_code` string — 3-letter IATA code.
- `geo_code` dict — `{latitude, longitude}`.
- `address` dict — `{city_name, city_code, country_name, country_code, state_code, region_code}`.
- `analytics` dict — `{travelers: {score}, searches: {score}}` (0–100 each).

### 3.2 `FlightOffer` — Amadeus Flight Offers Search offer
Purpose: the core research artifact; one priced round-trip candidate with full segment detail, fare breakdown, and baggage inclusions.
- `id` string — positional offer id within the latest search (`"1"`, `"2"`, …).
- `source` string — `"GDS"`.
- `instant_ticketing_required` boolean.
- `non_homogeneous` boolean.
- `one_way` boolean — false for this round-trip surface.
- `last_ticketing_date` date — fare validity; `price_flight_offer` refuses after this date.
- `number_of_bookable_seats` int.
- `itineraries` list[dict] — outbound + return; each `{duration: "PT13H55M", segments: [...]}`.
  - `segments[]` dict — `{departure: {iata_code, terminal, at}, arrival: {iata_code, terminal, at}, carrier_code, number, aircraft: {code}, operating: {carrier_code}, duration, id, number_of_stops, blacklisted_in_eu}`.
- `price` dict — `{currency, total, base, fees: [{amount, type}], grand_total}` (amounts as strings).
- `pricing_options` dict — `{fare_type: ["PUBLISHED"], included_checked_bags_only}`.
- `validating_airline_codes` list[string].
- `traveler_pricings` list[dict] — `{traveler_id, fare_option, traveler_type, price, fare_details_by_segment: [{segment_id, cabin, fare_basis, class, included_checked_bags: {quantity, weight, weight_unit}}]}`.

### 3.3 `PriceMetric` — Amadeus Flight Price Analysis row
Purpose: historical min/max fare for the route per departure date; input to fare-timing verdicts.
- `type` string — `"price-metrics"`.
- `amount` dict — `{min, max}` (strings, currency from request).
- `quartile_ranking` string — `FIRST|SECOND|THIRD|FOURTH` (FIRST = current price sits in the cheapest quartile of the historical range).
- `departure_date` date.

### 3.4 `FareSearchStat` — Amadeus Fare Search Analytics row
Purpose: demand signal (how many users searched this route/date on a given day).
- `type` string — `"fare-search"`.
- `origin` / `destination` string — IATA codes.
- `departure_date` date — the flight date researched.
- `analytics` dict — `{searches: {score: 0–100, quantile: FIRST..FOURTH}}`.
- `date` date — the day the searches occurred.

### 3.5 `SavedFlightOption` — workspace compare-list row
Purpose: persist a flight candidate with status and notes so it survives later searches; input to `compare_flight_options`.
- `id` string — e.g., `opt-1`.
- `offer_id` string — originating FlightOffer id.
- `label` string — user label, e.g., `"Delta via DTW (best arrival)"`.
- `status` string — `candidate|alternate|rejected`.
- `notes` string.
- `saved_at` timestamp.
- `snapshot` dict — the full FlightOffer snapshot taken at save time (so saved options are stable).

### 3.6 `TripPlan` / `TripPlanEntry` — seeded saved plan (compatible with IcelandPhotoTripPlanner)
Purpose: read-only reference of the saved Iceland photo trip; the "against the saved trip plan" comparison target.
- `TripPlan` = `{id, title, start_date, end_date, status: "planned", score, score_components, conflicts, site_ids, notes, created_at}`.
- `TripPlanEntry` = `{id, window_id, site_id, purpose, start_time, end_time, sun_event, notes}` where `purpose` ∈ `aurora|golden_hour|seabirds|volcanic` and `site_id` references a PhotoSite id from `IcelandPhotoTripPlanner` (e.g., `grotta`, `kirkjufell`, `skogafoss`).

### 3.7 `GearItem` — photo-gear catalog row
Purpose: the traveler's kit; input to `check_gear_against_flight` and `build_packing_list`.
- `id` string (e.g., `spare-battery-np-fz100`).
- `name` string.
- `category` string — `camera_body|lens|battery|powerbank|tripod|monopod|storage|filter|accessory`.
- `weight_kg` float — for allowance weight checks.
- `dimensions_cm` list[float] — longest three axes, for carry-on fit checks; null where not applicable.
- `battery_wh` float — watt-hours for installed/spare lithium; null for non-battery items.
- `battery_installed` boolean — true when the item is a device with the battery inside (camera body), false for loose spares.
- `quantity` int — default 1.
- `notes` string.

### 3.8 `TsaItemRule` — TSA What Can I Bring row
Purpose: authoritative carry-on/checked disposition per camera item.
- `item_name` string.
- `carry_on` string — `allowed|prohibited|restricted`.
- `checked` string — `allowed|prohibited|restricted`.
- `restriction_text` string — the special rule.
- `source` string — `https://www.tsa.gov/travel/security-screening/whatcanibring`.

### 3.9 `AirlineBaggagePolicy` — airline allowance row
Purpose: per-airline, per-fare-class allowance used by gear checks and packing.
- `airline_code` string (IATA, e.g., `FI`, `DL`).
- `airline_name` string.
- `fare_class` string (e.g., `Economy Standard`, `Basic Economy`).
- `route_type` string — `international`.
- `personal_item` dict — `{included, size_cm, weight_kg}`.
- `carry_on` dict — `{included, size_cm, weight_kg}`.
- `checked` dict — `{included, pieces_max, weight_kg, size_cm_max_linear, fee_usd}`.
- `source` string (airline baggage page URL).

### 3.10 `PackingListEntry` — output of `build_packing_list`
- `bag` string — `personal_item|carry_on|checked`.
- `gear_item_id`, `name`, `quantity`, `weight_kg`.
- `status` string — `ok|exceeds_allowance|needs_airline_approval|prohibited`.
- `rule_note` string.

# 4. Tools

All Amadeus-backed tools reproduce the official HTTP contract; the workspace tools are app-layer state over them. Error contract for Amadeus-backed tools is the standard envelope `{"errors": [{"status", "code", "title", "detail"}]}`.

**Flight search surface (Amadeus Self-Service):**

1. **`search_airports(keyword, sub_type="AIRPORT,CITY", country_code=null, page_limit=10, page_offset=0)`** — *Discover valid identifiers.* GET `/v1/reference-data/locations?keyword=&subType=&countryCode=&page[limit]=&page[offset]=` (Amadeus Airport & City Search). Returns `meta` + `data[]` Airport records. Unknown/empty keyword returns `count: 0` with empty `data`. Errors: 400 (missing keyword), 429.

2. **`search_flight_offers(origin_location_code, destination_location_code, departure_date, return_date, adults=1, travel_class=null, non_stop=false, currency_code="USD", max_price=null, max=20)`** — *Core search.* GET `/v2/shopping/flight-offers?…` (Amadeus Flight Offers Search v2). `originLocationCode`/`destinationLocationCode` must be IATA codes from `search_airports`; `departureDate`/`returnDate` `YYYY-MM-DD`; `travelClass` ∈ `ECONOMY|PREMIUM_ECONOMY|BUSINESS|FIRST`; `nonStop` boolean; `currencyCode`; `maxPrice` numeric; `max` caps offers. Replaces the workspace "latest search" envelope. Returns `{meta:{count,links}, data:[FlightOffer], dictionaries:{locations, aircraft, currencies, carriers}}`. Errors: 400 (invalid IATA or date format, e.g., code 477 `INVALID DATA FORMAT`), 401/403, 429, 500/503. Seeded to return realistic GRR→KEF routings (DL via DTW, UA via EWR, FI via ORD, DL via JFK, plus one low-fare late-arrival option) for the fixed Sept 8–16 pair.

3. **`get_flight_offer(offer_id)`** — *Verify/read.* Returns the FlightOffer for `offer_id` from the latest search envelope (workspace retrieval; Amadeus returns all offers in one call, so no source GET-by-id exists). Refusal `not_found` if the id is no longer in the latest search.

4. **`price_flight_offer(offer_id)`** — *Confirm current fare without booking.* POST `/v1/shopping/flight-offers/pricing` (Amadeus Flight Offers Price) with the selected offer; the environment validates `now ≤ last_ticketing_date` first (refusal `fare_expired` otherwise). Returns `{data:{type:"flight-offers-pricing", flightOffers:[…], bookingRequirements:{travelerRequirements, creditCardDetailsRequired}}, dictionaries}`. No booking is created.

5. **`get_price_metrics(origin_iata_code, destination_iata_code, departure_date, currency_code="USD")`** — *Fare timing.* GET `/v1/analytics/itinerary-price-metrics?…` (Amadeus Flight Price Analysis). Returns `{meta:{currency,links}, data:[PriceMetric]}` — one row per departure date in the analysis window starting at `departureDate` (up to ~30 rows), each with `amount.min/max` and `quartileRanking`. Refusal for past dates.

6. **`get_fare_search_stats(origin_iata_code, destination_iata_code, departure_date)`** — *Fare timing (demand).* GET `/v1/analytics/fare-searches?…` (Amadeus Fare Search Analytics). Returns `{meta, data:[FareSearchStat]}` — search volume per day for the target flight date.

**Saved options (workspace layer):**

7. **`save_flight_option(offer_id, label, status="candidate", notes="")`** — *Advance state.* Snapshots the offer from the latest search into a `SavedFlightOption`. Refusal if `offer_id` unknown in latest search.
8. **`list_saved_flights()`** — *Verify/read.* Returns all `SavedFlightOption`s (with snapshots) in save order.
9. **`get_saved_flight(option_id)`** — *Verify/read.* Single option; refusal `not_found`.
10. **`update_saved_flight(option_id, label=null, status=null, notes=null)`** — *Recovery/state.* Updates fields; `status` must be `candidate|alternate|rejected`.
11. **`remove_saved_flight(option_id)`** — *Recovery.* Deletes the option.
12. **`compare_flight_options(option_ids)`** — *Decision.* Side-by-side table for saved options: price grand total + currency, airlines, stops, total duration outbound/return, KEF arrival time, GRR departure time, checked bag included, carry-on allowance, and `evaluate_flight_against_plan` fit per leg. Requires ≥2 option ids; refusal otherwise.

**Against the saved trip plan:**

13. **`get_trip_plan()`** — *Read context.* Returns the seeded planned TripWindow (2026-09-08→2026-09-16) with its nested itinerary entries, in the same shape as `IcelandPhotoTripPlanner.list_plan`. Read-only; no plan mutation tools.
14. **`evaluate_flight_against_plan(offer_id)`** — *Decision.* Computes per-leg fit vs. the saved plan: **outbound** requires `arrival_KEF + 2.0h` (customs, rental car) ≤ start of the first itinerary entry on/after the arrival date; **inbound** requires `last entry end + 3.0h check-in` ≤ KEF departure time. Returns `fit: ok|tight|conflict` per leg and `overall`.

**Fare timing verdict (workspace layer over Amadeus analytics):**

15. **`evaluate_fare_timing(offer_id)`** — *Decision.* Combines the offer's `price.grand_total` with `get_price_metrics` (position within `min–max` for the matching departure date, quartile mapping FIRST≤25 %…FOURTH>75 %) and `get_fare_search_stats` (demand score/quantile) into `verdict: excellent|good|average|expensive` plus a human recommendation and `days_to_departure`. Refusal if the offer is expired.

**Photo-gear logistics:**

16. **`list_gear_items(category=null)`** — *Discover.* Returns the seeded photo-kit catalog, optionally filtered by category.
17. **`get_gear_item(gear_item_id)`** — *Read.* Single GearItem; refusal `not_found`.
18. **`get_tsa_item_rule(item_name)`** — *Lookup.* Returns the TSA What Can I Bring row for a camera item (carry_on/checked disposition + restriction text). Unknown item refusal `not_found`.
19. **`get_lithium_battery_rules()`** — *Lookup.* Returns the FAA Pack Safe lithium-battery rule set (spare batteries carry-on only; ≤100 Wh; 101–160 Wh max 2 with airline approval; >160 Wh prohibited; terminal protection; installed devices powered off in checked).
20. **`list_airline_baggage_policies(airline_codes=null)`** — *Lookup.* All seeded `AirlineBaggagePolicy` rows, optionally filtered by airline.
21. **`get_airline_baggage_policy(airline_code, fare_class=null)`** — *Lookup.* Policy for one airline (and fare class; null returns the airline's default standard fare). Refusal `not_found`.
22. **`check_gear_against_flight(offer_id, gear_item_ids)`** — *Decision.* Computes a disposition per item against the **binding** (strictest) carry-on limit among the offer's carriers plus TSA/FAA rules: `carry_on_ok | must_check | needs_airline_approval | prohibited | exceeds_allowance`, each with a `reason` and `rule_source` citation.
23. **`build_packing_list(offer_id, gear_item_ids)`** — *Decision/verify.* Distributes gear into `personal_item | carry_on | checked` bags honoring the binding allowances and battery rules, totals bag weights, and flags over-limit or prohibited items with suggested actions.
24. **`list_origin_airports()`** — *Discover.* West Michigan airport options (GRR primary; MKG, AZO, LAN alternates) with drive-time context, establishing the origin surface.

**Representative excluded source operations** (peripheral for a fixed-route research workspace): Amadeus `POST /v1/booking/flight-orders` (booking — explicitly out of scope), `GET /v1/shopping/flight-destinations` (inspiration search — route is fixed), `POST /v1/shopping/availability/flight-availabilities` (seat availability — covered by `numberOfBookableSeats`), Flight Choice Prediction, Airport On-Time Performance, Nearest Airport (`reference-data/locations/airports` — West Michigan origins are seeded), Check-in Links, and the OAuth token endpoint (the environment authenticates implicitly).

# 5. State & Rules

- **Latest-search envelope.** `search_flight_offers` replaces the workspace's flight-offer set; offer ids (`"1"`, `"2"`, …) resolve only against the latest search. `get_flight_offer` and `price_flight_offer` refuse `not_found` for stale ids.
- **Saved-option stability.** `save_flight_option` snapshots the full FlightOffer at save time; saved options remain readable after newer searches replace the envelope. Status enum `candidate|alternate|rejected`.
- **Fare validity.** `price_flight_offer` refuses (`fare_expired`) when the workspace clock (2026-07-15) is after the offer's `lastTicketingDate`; this is the temporal gate for `evaluate_fare_timing` too.
- **Fare-timing verdict.** `evaluate_fare_timing` maps `quartileRanking` FIRST/SECOND → favorable, THIRD/FOURTH → unfavorable; `position_pct = (total − min)/(max − min)`; demand score ≥70 with quantile THIRD/FOURTH → "high demand — prices likely rising". Verdicts: `excellent` (≤ FIRST quartile), `good` (≤ SECOND), `average`, `expensive` (> THIRD/FOURTH).
- **Flight-vs-plan fit.** Outbound fit rule: `arrival_KEF + 2.0h ≤ first entry start`; inbound: `last entry end + 3.0h ≤ departure_KEF`. `tight` when the buffer is <1h, else `ok`; any violated leg ⇒ `conflict` overall.
- **Gear dispositions.** Spare lithium batteries (`battery_wh>0`, `battery_installed=false`) are **always** `carry_on_ok`-only when ≤100 Wh (FAA forbids spares in checked); 100<Wh≤160 ⇒ `needs_airline_approval` (max 2, carry-on); >160 ⇒ `prohibited`. Devices with installed batteries (camera body) are `carry_on_ok` and may also be checked only when powered off/protected. Any item whose largest dimension exceeds the binding carry-on size ⇒ `must_check` (tripod/monopod). Power banks can never be checked; a power bank that cannot fit carry-on ⇒ `exceeds_allowance` conflict.
- **Binding allowance.** For a multi-carrier itinerary the binding carry-on limit is the strictest size/weight among the offer's carriers; checked rules come from the fare's `includedCheckedBags` (from `travelerPricings`) overridden by the validating carrier's policy table.
- **Immutability.** The TripPlan is seeded and read-only here (plan edits live in `IcelandPhotoTripPlanner`); gear catalog, TSA rules, airline policies, and airport/carrier reference data are static.
- **Time.** Fixed clock 2026-07-15; flight times in local airport offsets (`America/Detroit` −04:00 in Sept EDT for GRR/DTW, `Atlantic/Reykjavik` +00:00 for KEF); all times in `at` fields are source-format local times with offset.

# 6. Reference Data

### 6.1 Airports (seeded `search_airports` records; Amadeus Airport & City Search shape)
| id | sub_type | name | city | country | state | lat | lng | tz |
|---|---|---|---|---|---|---|---|---|
| AGRR | AIRPORT | GERALD R FORD INTL | GRAND RAPIDS | US | MI | 42.88083 | -85.52278 | -05:00 |
| AMKG | AIRPORT | MUSKEGON COUNTY | MUSKEGON | US | MI | 43.16948 | -86.23820 | -05:00 |
| AAZO | AIRPORT | KALAMAZOO/BATTLE CREEK INTL | KALAMAZOO | US | MI | 42.23488 | -85.55207 | -05:00 |
| ALAN | AIRPORT | CAPITAL REGION INTL | LANSING | US | MI | 42.77870 | -84.58740 | -05:00 |
| AORD | AIRPORT | CHICAGO O'HARE INTL | CHICAGO | US | IL | 41.97420 | -87.90730 | -06:00 |
| ADTW | AIRPORT | DETROIT METRO WAYNE COUNTY | DETROIT | US | MI | 42.21620 | -83.35540 | -05:00 |
| AMSP | AIRPORT | MINNEAPOLIS-ST PAUL INTL | MINNEAPOLIS | US | MN | 44.88480 | -93.22230 | -06:00 |
| AEWR | AIRPORT | NEWARK LIBERTY INTL | NEWARK | US | NJ | 40.68950 | -74.17450 | -05:00 |
| AJFK | AIRPORT | JOHN F KENNEDY INTL | NEW YORK | US | NY | 40.64130 | -73.77810 | -05:00 |
| ABOS | AIRPORT | BOSTON LOGAN INTL | BOSTON | US | MA | 42.36560 | -71.00960 | -05:00 |
| AKEF | AIRPORT | KEFLAVIK INTL | KEFLAVIK | IS | — | 63.98500 | -22.60560 | +00:00 |
| CREK | CITY | REYKJAVIK | REYKJAVIK | IS | — | 64.14660 | -21.94260 | +00:00 |
| ACPH | AIRPORT | COPENHAGEN KASTRUP | COPENHAGEN | DK | — | 55.61800 | 12.65600 | +01:00 |

### 6.2 Carriers (`dictionaries.carriers`)
| code | name |
|---|---|
| FI | ICELANDAIR |
| DL | DELTA AIR LINES |
| UA | UNITED AIRLINES |
| AA | AMERICAN AIRLINES |
| OG | PLAY |
| SK | SCANDINAVIAN AIRLINES |

### 6.3 Photo gear catalog (`list_gear_items`)
| id | name | category | weight_kg | dimensions_cm | battery_wh | installed |
|---|---|---|---|---|---|---|
| camera-a7iv | Sony α7 IV body | camera_body | 0.70 | 13×10×8 | 16.4 | true |
| lens-16-35 | Sony FE 16-35mm f/2.8 GM II | lens | 0.55 | 11×11×10 | — | — |
| lens-24-70 | Sony FE 24-70mm f/2.8 GM II | lens | 0.70 | 12×12×10 | — | — |
| lens-70-200 | Sony FE 70-200mm f/4 G II | lens | 0.79 | 15×15×15 | — | — |
| battery-spare | Spare NP-FZ100 battery | battery | 0.08 | — | 16.4 | false |
| powerbank-20k | Anker PowerCore 20000 mAh | powerbank | 0.35 | 15×6×3 | 74.0 | false |
| tripod-carbon | Carbon-fiber tripod (collapsed) | tripod | 1.40 | 55×10×10 | — | — |
| monopod | Carbon monopod | monopod | 0.50 | 62×5×5 | — | — |
| cfexpress-160 | CFexpress Type A 160 GB | storage | 0.01 | 2×2×0.4 | — | — |
| sd-128 | SDXC 128 GB V90 | storage | 0.00 | 3×2×0.2 | — | — |
| filter-cpl | 82 mm circular polarizer | filter | 0.06 | 8×8×0.5 | — | — |
| filter-nd | 82 mm 10-stop ND | filter | 0.07 | 8×8×0.5 | — | — |
| cleaning-kit | Lens cleaning kit | accessory | 0.09 | — | — | — |
| raincover | Camera rain cover | accessory | 0.06 | — | — | — |
| cube-insert | Camera cube insert | accessory | 0.25 | 30×20×15 | — | — |

### 6.4 TSA What Can I Bring rows (`get_tsa_item_rule`)
| item | carry_on | checked | restriction_text |
|---|---|---|---|
| Camera | allowed | allowed | — |
| Camera lens | allowed | allowed | — |
| Camera batteries (spare, lithium) | restricted | prohibited | Spare lithium batteries must be in carry-on; ≤100 Wh typical limit |
| Power bank / portable charger | restricted | prohibited | Spare lithium-ion; carry-on only |
| Tripod | allowed | allowed | Carry-on only if it fits size limits; otherwise check |
| Monopod | allowed | allowed | Carry-on only if it fits size limits |
| Memory cards | allowed | allowed | — |
| Film (undeveloped) | restricted | allowed | X-rays can damage high-ISO film; request hand inspection |
| Drone | restricted | restricted | Spare batteries carry-on only; device powered off if checked |
| Camera light | allowed | allowed | — |
| Lithium battery 101–160 Wh | restricted | prohibited | Max 2 spares, airline approval, carry-on |
| Lithium battery >160 Wh | prohibited | prohibited | Forbidden in passenger baggage |

### 6.5 Airline baggage policies (`list_airline_baggage_policies`)
| airline | fare_class | personal_item (cm) | carry_on (cm / kg) | checked |
|---|---|---|---|---|
| FI | Economy Light | 40×30×15 | not included (55×40×20 / 10) | not included (23 kg fee) |
| FI | Economy Standard | 40×30×15 | included (55×40×20 / 10) | 1 × 23 kg included |
| FI | Economy Flex | 40×30×15 | included (55×40×20 / 10) | 1 × 23 kg included |
| FI | Saga | 40×30×15 | included (55×40×20 / 10) | 2 × 23 kg included |
| DL | Basic Economy (intl) | under seat | included (56×35×23) | not included (fee ~$75) |
| DL | Main Cabin (intl) | under seat | included (56×35×23) | 1 × 23 kg included |
| UA | Basic Economy (intl) | under seat | included (56×35×23) | not included (fee ~$75) |
| UA | Economy (intl) | under seat | included (56×35×23) | 1 × 23 kg included |
| AA | Basic Economy (intl) | under seat | included (56×35×23) | not included (fee ~$75) |
| AA | Main Cabin (intl) | under seat | included (56×35×23) | 1 × 23 kg included |
| OG | Play Basic | 40×30×15 | not included (50×40×20 / 10) | not included (23 kg fee) |
| OG | Play Plus | 40×30×15 | included (50×40×20 / 10) | 1 × 23 kg included |

### 6.6 Saved trip plan (seeded; read-only)
`TripPlan`: id `w-20260908`, title `Iceland in September`, start `2026-09-08`, end `2026-09-16`, status `planned`, score `74`, score_components `{aurora: 68, seabirds: 12, golden_hour: 84, weather: 60, calendar: 100}`, site_ids `[grotta, thingvellir, gullfoss, seljalandsfoss, skogafoss, reynisfjara, jokulsarlon, kirkjufell, arnarstapi, hallgrimskirkja]`.
Itinerary entries (times `+00:00`):
| id | site | purpose | start | end | sun_event |
|---|---|---|---|---|---|
| entry-1 | grotta | golden_hour | 09-09 19:30 | 09-09 21:00 | golden_hour_evening |
| entry-2 | grotta | aurora | 09-09 22:30 | 09-10 00:00 | astronomical_twilight_begin |
| entry-3 | gullfoss | golden_hour | 09-10 18:30 | 09-10 20:00 | golden_hour_evening |
| entry-4 | seljalandsfoss | golden_hour | 09-11 07:00 | 09-11 08:30 | golden_hour_morning |
| entry-5 | reynisfjara | aurora | 09-11 22:00 | 09-11 23:30 | astronomical_twilight_begin |
| entry-6 | jokulsarlon | golden_hour | 09-12 18:00 | 09-12 20:00 | golden_hour_evening |
| entry-7 | kirkjufell | golden_hour | 09-13 19:00 | 09-13 20:30 | golden_hour_evening |
| entry-8 | arnarstapi | golden_hour | 09-14 18:00 | 09-14 19:30 | golden_hour_evening |
| entry-9 | skogafoss | golden_hour | 09-15 18:30 | 09-15 20:00 | golden_hour_evening |
| entry-10 | hallgrimskirkja | golden_hour | 09-16 07:00 | 09-16 08:30 | golden_hour_morning |

### 6.7 West Michigan origin airports (`list_origin_airports`)
| iata | name | drive from Grand Rapids | note |
|---|---|---|---|
| GRR | Gerald R. Ford International | ~25 min | primary; daily ORD/DTW/EWR feed |
| MKG | Muskegon County | ~50 min | limited service |
| AZO | Kalamazoo/Battle Creek Intl | ~55 min | limited service |
| LAN | Capital Region Intl (Lansing) | ~70 min | limited service |

# 7. Response Examples

### 7.1 `search_flight_offers` — Amadeus Flight Offers Search v2 contract (verbatim keys)
```json
{
  "meta": {
    "count": 2,
    "links": {
      "self": "https://test.api.amadeus.com/v2/shopping/flight-offers?originLocationCode=GRR&destinationLocationCode=KEF&departureDate=2026-09-08&returnDate=2026-09-16&adults=1&currencyCode=USD"
    }
  },
  "data": [
    {
      "type": "flight-offer",
      "id": "1",
      "source": "GDS",
      "instantTicketingRequired": false,
      "nonHomogeneous": false,
      "oneWay": false,
      "lastTicketingDate": "2026-09-01",
      "numberOfBookableSeats": 9,
      "itineraries": [
        {
          "duration": "PT13H55M",
          "segments": [
            {
              "departure": { "iataCode": "GRR", "terminal": "1", "at": "2026-09-08T15:40:00" },
              "arrival": { "iataCode": "DTW", "terminal": "2", "at": "2026-09-08T16:35:00" },
              "carrierCode": "DL", "number": "3947",
              "aircraft": { "code": "CR9" },
              "operating": { "carrierCode": "DL" },
              "duration": "PT0H55M", "id": "1", "numberOfStops": 0, "blacklistedInEU": false
            },
            {
              "departure": { "iataCode": "DTW", "terminal": "2", "at": "2026-09-08T18:40:00" },
              "arrival": { "iataCode": "KEF", "at": "2026-09-09T07:05:00" },
              "carrierCode": "DL", "number": "202",
              "aircraft": { "code": "752" },
              "operating": { "carrierCode": "DL" },
              "duration": "PT6H25M", "id": "2", "numberOfStops": 0, "blacklistedInEU": false
            }
          ]
        },
        {
          "duration": "PT14H10M",
          "segments": [
            {
              "departure": { "iataCode": "KEF", "at": "2026-09-16T16:35:00" },
              "arrival": { "iataCode": "DTW", "at": "2026-09-16T19:20:00" },
              "carrierCode": "DL", "number": "203",
              "aircraft": { "code": "752" },
              "operating": { "carrierCode": "DL" },
              "duration": "PT6H45M", "id": "3", "numberOfStops": 0, "blacklistedInEU": false
            },
            {
              "departure": { "iataCode": "DTW", "terminal": "2", "at": "2026-09-16T21:00:00" },
              "arrival": { "iataCode": "GRR", "terminal": "1", "at": "2026-09-16T21:55:00" },
              "carrierCode": "DL", "number": "3948",
              "aircraft": { "code": "CR9" },
              "operating": { "carrierCode": "DL" },
              "duration": "PT0H55M", "id": "4", "numberOfStops": 0, "blacklistedInEU": false
            }
          ]
        }
      ],
      "price": {
        "currency": "USD",
        "total": "1048.20",
        "base": "698.00",
        "fees": [
          { "amount": "49.20", "type": "SUPPLIER" },
          { "amount": "301.00", "type": "TICKETING" }
        ],
        "grandTotal": "1048.20"
      },
      "pricingOptions": { "fareType": ["PUBLISHED"], "includedCheckedBagsOnly": true },
      "validatingAirlineCodes": ["DL"],
      "travelerPricings": [
        {
          "travelerId": "1",
          "fareOption": "STANDARD",
          "travelerType": "ADULT",
          "price": {
            "currency": "USD", "total": "1048.20", "base": "698.00",
            "fees": [
              { "amount": "49.20", "type": "SUPPLIER" },
              { "amount": "301.00", "type": "TICKETING" }
            ]
          },
          "fareDetailsBySegment": [
            {
              "segmentId": "1", "cabin": "ECONOMY", "fareBasis": "KUA0R6NA", "class": "K",
              "includedCheckedBags": { "quantity": 1, "weight": 23, "weightUnit": "KG" }
            },
            {
              "segmentId": "2", "cabin": "ECONOMY", "fareBasis": "KUA0R6NA", "class": "K",
              "includedCheckedBags": { "quantity": 1, "weight": 23, "weightUnit": "KG" }
            }
          ]
        }
      ]
    }
  ],
  "dictionaries": {
    "locations": {
      "GRR": { "cityCode": "GRR", "countryCode": "US" },
      "DTW": { "cityCode": "DTW", "countryCode": "US" },
      "KEF": { "cityCode": "REK", "countryCode": "IS" }
    },
    "aircraft": { "CR9": "CANADAIR REGIONAL JET 900", "752": "BOEING 757-200" },
    "currencies": { "USD": "US DOLLAR" },
    "carriers": { "DL": "DELTA AIR LINES" }
  }
}
```

### 7.2 `price_flight_offer` — Amadeus Flight Offers Price contract (abridged)
```json
{
  "data": {
    "type": "flight-offers-pricing",
    "flightOffers": [
      {
        "type": "flight-offer",
        "id": "1",
        "source": "GDS",
        "instantTicketingRequired": false,
        "nonHomogeneous": false,
        "oneWay": false,
        "lastTicketingDate": "2026-09-01",
        "numberOfBookableSeats": 9,
        "itineraries": [ ],
        "price": { "currency": "USD", "total": "1048.20", "base": "698.00", "fees": [ ], "grandTotal": "1048.20" },
        "pricingOptions": { "fareType": ["PUBLISHED"], "includedCheckedBagsOnly": true },
        "validatingAirlineCodes": ["DL"],
        "travelerPricings": [ ]
      }
    ],
    "bookingRequirements": {
      "travelerRequirements": [
        {
          "travelerId": "1",
          "specialTravelerIds": [],
          "documentRequirements": {
            "identityDocuments": "SEEK_MANAGEMENT",
            "travelDocuments": "SEEK_MANAGEMENT"
          }
        }
      ],
      "creditCardDetailsRequired": false
    }
  },
  "dictionaries": { }
}
```

### 7.3 `get_price_metrics` — Amadeus Flight Price Analysis contract (verbatim)
```json
{
  "meta": {
    "currency": "USD",
    "links": {
      "self": "https://test.api.amadeus.com/v1/analytics/itinerary-price-metrics?originIataCode=GRR&destinationIataCode=KEF&departureDate=2026-09-08&currencyCode=USD"
    }
  },
  "data": [
    {
      "type": "price-metrics",
      "amount": { "min": "896.40", "max": "1235.00" },
      "quartileRanking": "FIRST",
      "departureDate": "2026-09-08"
    },
    {
      "type": "price-metrics",
      "amount": { "min": "905.10", "max": "1290.75" },
      "quartileRanking": "SECOND",
      "departureDate": "2026-09-09"
    },
    {
      "type": "price-metrics",
      "amount": { "min": "922.00", "max": "1312.40" },
      "quartileRanking": "THIRD",
      "departureDate": "2026-09-10"
    }
  ]
}
```

### 7.4 `get_fare_search_stats` — Amadeus Fare Search Analytics contract (verbatim)
```json
{
  "meta": {
    "links": {
      "self": "https://test.api.amadeus.com/v1/analytics/fare-searches?originIataCode=GRR&destinationIataCode=KEF&departureDate=2026-09-08"
    }
  },
  "data": [
    {
      "type": "fare-search",
      "origin": "GRR",
      "destination": "KEF",
      "departureDate": "2026-09-08",
      "analytics": { "searches": { "score": 71, "quantile": "THIRD" } },
      "date": "2026-07-14"
    },
    {
      "type": "fare-search",
      "origin": "GRR",
      "destination": "KEF",
      "departureDate": "2026-09-08",
      "analytics": { "searches": { "score": 63, "quantile": "SECOND" } },
      "date": "2026-07-13"
    }
  ]
}
```

### 7.5 `search_airports` — Amadeus Airport & City Search contract (verbatim)
```json
{
  "meta": { "count": 1, "links": { "self": "https://test.api.amadeus.com/v1/reference-data/locations?keyword=GRAND&subType=AIRPORT,CITY&page%5Blimit%5D=10" } },
  "data": [
    {
      "type": "location",
      "subType": "AIRPORT",
      "name": "GERALD R FORD INTL",
      "detailedName": "GERALD R FORD INTL",
      "id": "AGRR",
      "self": { "href": "https://test.api.amadeus.com/v1/reference-data/locations/AGRR", "methods": ["GET"] },
      "timeZoneOffset": "-05:00",
      "iataCode": "GRR",
      "geoCode": { "latitude": 42.88083, "longitude": -85.52278 },
      "address": {
        "cityName": "GRAND RAPIDS", "cityCode": "GRR",
        "countryName": "UNITED STATES OF AMERICA", "countryCode": "US",
        "stateCode": "MI", "regionCode": "NAMER"
      },
      "analytics": { "travelers": { "score": 62 }, "searches": { "score": 73 } }
    }
  ]
}
```

### 7.6 Amadeus error envelope (all Amadeus-backed tools)
```json
{
  "errors": [
    {
      "status": 400,
      "code": 477,
      "title": "INVALID DATA FORMAT",
      "detail": "departureDate: This field must be filled, in yyyy-MM-dd format"
    }
  ]
}
```

### 7.7 `get_lithium_battery_rules` — FAA Pack Safe (workspace table; source https://www.faa.gov/hazmat/packsafe/lithium-batteries)
```json
{
  "source": "FAA Pack Safe: Batteries Carried by Airline Passengers",
  "rules": [
    { "rule": "spare_batteries_carry_on_only", "text": "Spare (uninstalled) lithium-ion and lithium-metal batteries, including power banks, must be carried in carry-on baggage only." },
    { "rule": "wh_up_to_100", "text": "Lithium-ion batteries 100 Wh or less may be carried in carry-on in a quantity reasonable for personal use." },
    { "rule": "wh_101_to_160", "text": "Lithium-ion batteries 101-160 Wh: up to two spares per passenger in carry-on with airline approval; never in checked baggage." },
    { "rule": "wh_over_160", "text": "Lithium-ion batteries over 160 Wh are forbidden in passenger carry-on and checked baggage." },
    { "rule": "terminal_protection", "text": "Spare batteries must be protected from short circuit: keep in original packaging, tape terminals, or use separate bags." },
    { "rule": "installed_devices", "text": "Devices with installed batteries may go in checked baggage only if completely powered off and protected from accidental activation; damaged or recalled batteries are forbidden." }
  ]
}
```

### 7.8 `get_airline_baggage_policy` — Icelandair Economy Standard (source https://www.icelandair.com/help/baggage/)
```json
{
  "airline_code": "FI",
  "airline_name": "Icelandair",
  "fare_class": "Economy Standard",
  "route_type": "international",
  "personal_item": { "included": true, "size_cm": "40 x 30 x 15", "weight_kg": null },
  "carry_on": { "included": true, "size_cm": "55 x 40 x 20", "weight_kg": 10 },
  "checked": { "included": true, "pieces_max": 1, "weight_kg": 23, "size_cm_max_linear": 158, "fee_usd": 0 }
}
```

### 7.9 `evaluate_flight_against_plan` (workspace)
```json
{
  "offer_id": "1",
  "outbound": {
    "departure_grr": "2026-09-08T15:40:00-04:00",
    "arrival_kef": "2026-09-09T07:05:00+00:00",
    "first_plan_entry": { "id": "entry-1", "site_id": "grotta", "purpose": "golden_hour", "start_time": "2026-09-09T19:30:00+00:00" },
    "arrival_buffer_hours": 2.0,
    "ready_time": "2026-09-09T09:05:00+00:00",
    "fit": "ok"
  },
  "inbound": {
    "departure_kef": "2026-09-16T16:35:00+00:00",
    "last_plan_entry": { "id": "entry-10", "site_id": "hallgrimskirkja", "purpose": "golden_hour", "end_time": "2026-09-16T08:30:00+00:00" },
    "checkin_buffer_hours": 3.0,
    "must_leave_by": "2026-09-16T13:35:00+00:00",
    "fit": "ok"
  },
  "overall": "fit"
}
```

### 7.10 `evaluate_fare_timing` (workspace)
```json
{
  "offer_id": "1",
  "current_total": "1048.20",
  "departure_date": "2026-09-08",
  "days_to_departure": 55,
  "price_metrics": { "min": "896.40", "max": "1235.00", "quartile_ranking": "THIRD", "position_pct": 63 },
  "demand": { "score": 71, "quantile": "THIRD", "signal": "moderate demand" },
  "verdict": "average",
  "recommendation": "Current fare sits in the third quartile of the 12-month range for this departure date with moderate search demand. Historical metrics for GRR-KEF show the cheapest fares (FIRST quartile) in the 6-8 weeks before departure; watch for a price drop or compare the Icelandair via-ORD option before committing."
}
```

### 7.11 `check_gear_against_flight` (workspace)
```json
{
  "offer_id": "1",
  "carriers": ["DL"],
  "binding_carry_on": { "airline_code": "DL", "size_cm": "56 x 35 x 23", "weight_kg": null },
  "items": [
    {
      "gear_item_id": "battery-spare",
      "name": "Spare NP-FZ100 battery",
      "disposition": "carry_on_ok",
      "reason": "Spare lithium-ion battery at 16.4 Wh is under 100 Wh; FAA requires spare batteries in carry-on and prohibits them in checked baggage.",
      "rule_source": "FAA Pack Safe / TSA What Can I Bring"
    },
    {
      "gear_item_id": "tripod-carbon",
      "name": "Carbon-fiber tripod (55 cm collapsed)",
      "disposition": "must_check",
      "reason": "Collapsed length 55 cm exceeds the binding carry-on dimension of 35 cm; tripods are permitted in checked baggage.",
      "rule_source": "TSA What Can I Bring / carrier carry-on size"
    }
  ]
}
```

### 7.12 `build_packing_list` (workspace)
```json
{
  "offer_id": "1",
  "bags": [
    { "bag": "carry_on", "weight_kg": 6.31, "limit_kg": null, "items": [
        { "gear_item_id": "camera-a7iv", "name": "Sony α7 IV body", "quantity": 1, "weight_kg": 0.70, "status": "ok", "rule_note": "Installed 16.4 Wh battery; carry-on" },
        { "gear_item_id": "lens-24-70", "name": "Sony FE 24-70mm f/2.8 GM II", "quantity": 1, "weight_kg": 0.70, "status": "ok", "rule_note": "" },
        { "gear_item_id": "battery-spare", "name": "Spare NP-FZ100 battery", "quantity": 3, "weight_kg": 0.24, "status": "ok", "rule_note": "FAA: spare lithium carry-on only" },
        { "gear_item_id": "powerbank-20k", "name": "Anker PowerCore 20000 mAh", "quantity": 1, "weight_kg": 0.35, "status": "ok", "rule_note": "74 Wh; carry-on only" }
      ]
    },
    { "bag": "checked", "weight_kg": 2.69, "limit_kg": 23, "items": [
        { "gear_item_id": "tripod-carbon", "name": "Carbon-fiber tripod", "quantity": 1, "weight_kg": 1.40, "status": "ok", "rule_note": "Exceeds carry-on length; checked" }
      ]
    }
  ],
  "flags": []
}
```

---

**Sources cited inline throughout:** Amadeus Self-Service API — Flight Offers Search (`GET /v2/shopping/flight-offers`), Flight Offers Price (`POST /v1/shopping/flight-offers/pricing`), Flight Price Analysis (`GET /v1/analytics/itinerary-price-metrics`), Fare Search Analytics (`GET /v1/analytics/fare-searches`), Airport & City Search (`GET /v1/reference-data/locations`) — https://developers.amadeus.com/self-service/category/air/api-doc/… ; FAA Pack Safe: Batteries Carried by Airline Passengers — https://www.faa.gov/hazmat/packsafe/lithium-batteries ; TSA What Can I Bring — https://www.tsa.gov/travel/security-screening/whatcanibring ; Icelandair baggage — https://www.icelandair.com/help/baggage/ ; carrier carry-on dimensions and transatlantic checked-bag rules — Delta/United/American published baggage policies; IATA airport/carrier codes; trip-plan structure aligned to the `IcelandPhotoTripPlanner` sketch (`TripWindow`, `ItineraryEntry`, `list_plan` shape).