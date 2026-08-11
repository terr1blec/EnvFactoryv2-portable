# Ybor City Excursion Planner — Research Report & Environment Specification

## 1. Direction
An **excursion-planning environment** for a single real outing — Ching and Rosa's Saturday stroll in Ybor City, Tampa — that lets an agent (1) check live parking availability at real City-of-Tampa facilities, (2) time a short drive to the Columbia Restaurant with the Directions API shape, and (3) check table availability and reserve through the OpenTable booking flow. This fills the gap of a **vertically-integrated, geographically-specific "day-out" environment** (parking + routing + reservations) rather than any single horizontal API sandbox.

## 2. Overview
The environment reproduces three real-world API surfaces against one authentic destination: **Ybor City, Tampa, FL — the Columbia Restaurant** (OpenTable rid `40510`, 2117 East 7th Avenue; Florida's oldest restaurant, founded 1905, open 365 days, lunch daily 11am–4pm, dinner Sun–Thu 4–9pm and Fri–Sat 4–10pm — [OpenTable Columbia Restaurant - Ybor City page](https://www.opentable.com/columbia-restaurant-ybor-city)).

- **Parking** is modeled on the [City of Tampa "Parking/TampaParking" ArcGIS FeatureServer, layer 1 "Garages and Lots"](https://arcgis.tampagov.net/arcgis/rest/services/Parking/TampaParking/FeatureServer/1) (queryable, real fields such as `SPACENAME`, `TOTALSPOT`, `FULLRATE`, `ENTRANCE`), with live availability shaped on the [TomTom Parking Availability API](https://developer.tomtom.com/parking-availability-api/documentation/tomtom-orbis-maps/parking-availability-api/parking-availability) and the [ParkWhiz Availability Feed](https://developer.parkwhiz.com/availability_feed/).
- **Drive timing** is modeled on the [Google Maps Directions API (Legacy)](https://developers.google.com/maps/documentation/directions/get-directions) JSON response (`routes[].legs[].distance/duration`, optional `duration_in_traffic`), with OSRM's [route service](https://project-osrm.org/docs/v5.24.0/api/) as the documented alternative shape.
- **Reservations** are modeled on OpenTable's real mobile booking flow ([reverse-engineered request/response bodies](https://jonluca.substack.com/p/opentable)): `PUT /api/v3/restaurant/availability` → `POST /api/v1/reservation/<rid>/lock` → `POST /api/v1/reservation/<rid>` → `DELETE /api/v3/reservation/<rid>/<confirmation_number>`.

Core resources and their relationships: **ParkingFacility** (static inventory) has many **ParkingAvailabilityStatus** records (live, per-facility); a **Place** is a named origin/destination used by **get_directions** to produce a **DirectionsResult**; the **Restaurant** (Columbia, rid 40510) exposes **AvailabilitySlot**s which are locked and confirmed into a **Reservation**.

---

## 3. Entities

### 3.1 ParkingFacility
Static facility inventory. Source: [City of Tampa Garages and Lots FeatureServer schema (layer 1)](https://arcgis.tampagov.net/arcgis/rest/services/Parking/TampaParking/FeatureServer/1) — field aliases/domains copied from the layer's `fields` array; plus private Ybor lots from [Parkopedia's Ybor City listing](https://en.parkopedia.com/parking/neighborhood/Ybor-City-Tampa-FL/).

| field | type | constraints/default | description |
|---|---|---|---|
| `facility_id` | string(20) | unique; nullable | ArcGIS `FACILITYID` "Space Identifier" |
| `name` | string(100) | required | `SPACENAME` "Name", e.g. "Centro Ybor Garage" |
| `address` | string(250) | nullable | `FULLADDR` "Full Address", e.g. "1500 E 5th Ave" |
| `location_type` | enum | `Garage`\|`Lot`\|`On Street` (coded domain `ParkingSpaceLocation`) | `LOCDESC` |
| `access_type` | enum | `Public`\|`Private`\|`Permit`\|… (coded domain `AccessType`; default `Public`) | `ACCESSTYPE` |
| `total_spots` | int | ≥ 0, nullable | `TOTALSPOT` "Total Spots" |
| `daily_spots` | int | ≥ 0, nullable | `DAILY` "Daily Spots" |
| `monthly_spots` | int | ≥ 0, nullable | `MONTHLY` "Monthly Spots" |
| `full_rate` | string(150) | nullable | `FULLRATE` "Full Rate" coded domain, e.g. `"$2/HR, Daily Max $14"`, `"$3/HR, Daily Max $18"`, `"N/A"` |
| `per_hour` | string(50) | nullable | `PERHOUR` "Per Hour" |
| `max_rate` | string(50) | nullable | `MAXRATE` "Max Rate" |
| `event_rate` | string(50) | nullable | `EVENTRATE` "Event Rate" |
| `height` | string(50) | nullable | `HEIGHT` "Garage Height", e.g. `"7'6\""`, `"8'2\""` |
| `entrance` | string(300) | nullable | `ENTRANCE`, e.g. "Access from N 15th St or N 16th St" |
| `operational_days` | enum | `Sun-Sat`\|`Mon-Fri`\|`Sat-Sun`\|`Other` (domain `OperationalDays`) | `OPERDAYS` |
| `operational_hours` | enum | `24 Hours/Day`\|`6:00am-7:00pm`\|`8:30am-5:00pm`\|`Daylight`\|`Other` (domain `OperationalHours`) | `OPERHOURS` |
| `ev_station` | enum | `Yes`\|`No`\|null (domain `YesNo`) | `EVSTATION` "EV Charging Stations" |
| `disabled_spots` | int | ≥ 0, nullable | `DISABLEDSPOTS` "Diabled Spots" |
| `pay_type` | enum | `Card/Cash`\|`Card/Mobile Pay`\|`Card/Mobile Pay/Cash`\|`Mobile Pay`\|`N/A` (domain `ParkingPaymentType`) | `PAYTYPE` "Payment Type" |
| `status` | enum | `Active`\|`Inactive`\|`Unknown`; **default `Active`** (domain `Active/Inactive`) | `STATUS` |
| `latitude`, `longitude` | float | WGS84 | Converted from the layer's `SHAPE` point geometry (Web Mercator `102100/3857` → WGS84: `lng = x/111319.49`, `lat = atan(exp(y/6378137))*180/pi - 90`) |
| `last_update` | datetime | nullable | `LASTUPDATE` |

### 3.2 ParkingAvailabilityStatus
Live per-facility availability. Sources: [TomTom Parking Availability API response](https://developer.tomtom.com/parking-availability-api/documentation/tomtom-orbis-maps/parking-availability-api/parking-availability) (`statuses[].current`) and [ParkWhiz Availability Feed](https://developer.parkwhiz.com/availability_feed/) (`locations[]`, `last_updated`).

| field | type | constraints/default | description |
|---|---|---|---|
| `facility_id` | string | required | TomTom `parkingAvailability` id / ParkWhiz location id |
| `empty_spots` | int | 0 ≤ empty_spots ≤ total_spots | `statuses[].current.emptySpots` |
| `updated_at` | datetime (ISO8601 UTC) | required | `statuses[].current.updatedAt`, e.g. `"2021-12-12T11:29:00Z"` |
| `available` | bool | derived: `empty_spots > 0` | `statuses[].current.available` |
| `availability_trend` | enum | `filling`\|`steady`\|`emptying`\|`unknown` | `statuses[].current.availabilityTrend` (example value verbatim: `"emptying"`) |
| `spaces_available` | int | 0 ≤ spaces_available ≤ total_spots | ParkWhiz feed `locations[].spaces_available` — spots available in the upcoming hour |
| `last_updated` | datetime | feed-level | ParkWhiz `last_updated`, e.g. `"2018-04-26T17:50:17+00:00"` |

### 3.3 Place
Named location used as a Directions origin/destination. The Directions API accepts free-form addresses, `place_id:…`, or `lat,lng` ([Directions get-directions docs](https://developers.google.com/maps/documentation/directions/get-directions)); the environment ships a fixed `places` table so agents can address real Tampa spots by name.

| field | type | constraints | description |
|---|---|---|---|
| `id` | string | unique | e.g. `"tpa"`, `"union-station"` |
| `name` | string | required | display name, e.g. "Tampa Union Station" |
| `address` | string | required | street address, e.g. "601 N Nebraska Ave, Tampa, FL 33602" |
| `latitude`, `longitude` | float | WGS84 | for `origin=lat,lng` usage |

### 3.4 DirectionsResult (Route / Leg / Step)
Google Directions API (Legacy) response shape — [verbatim demo response](https://developers.google.com/maps/documentation/directions/start) and [get-directions reference](https://developers.google.com/maps/documentation/directions/get-directions).

| field | type | constraints | description |
|---|---|---|---|
| `status` | enum | `OK`\|`NOT_FOUND`\|`ZERO_RESULTS`\|`MAX_WAYPOINTS_EXCEEDED`\|`MAX_ROUTE_LENGTH_EXCEEDED`\|`INVALID_REQUEST`\|`OVER_QUERY_LIMIT`\|`REQUEST_DENIED`\|`UNKNOWN_ERROR` | top-level request status |
| `error_message` | string | present when status ≠ OK | human-readable error detail |
| `geocoded_waypoints` | array | | `{geocoder_status, place_id, types[], partial_match?}` per waypoint |
| `routes` | array | empty when ZERO_RESULTS | route objects, best first |

**Route**: `bounds {northeast{lat,lng}, southwest{lat,lng}}`, `copyrights` (string), `legs[]` (Leg), `overview_polyline {points}` (encoded polyline), `summary` (string), `warnings[]`, `waypoint_order[]` (int, zero-based).
**Leg**: `distance {text,value}` (meters/seconds numeric `value`), `duration {text,value}`, `duration_in_traffic {text,value}` (only when the request satisfies the traffic conditions: `mode=driving` + `departure_time` + no stopover waypoints), `start_address`, `end_address`, `start_location {lat,lng}`, `end_location {lat,lng}`, `steps[]`.
**Step**: `distance {text,value}`, `duration {text,value}`, `start_location`, `end_location`, `html_instructions`, `maneuver` (e.g. `"roundabout-right"`, `"turn-right"`, `"merge"`, `"keep-left"`), `polyline {points}`, `travel_mode` (`"DRIVING"`).

### 3.5 Restaurant
OpenTable restaurant profile. Primary record = Columbia Restaurant - Ybor City, rid **40510** ([OpenTable page](https://www.opentable.com/columbia-restaurant-ybor-city); rid also referenced as `rid=40510` in the Visit Tampa Bay listing). Field list merges the [unofficial OpenTable directory API record](https://github.com/sosedoff/opentable) with page-published attributes.

| field | type | constraints/default | description |
|---|---|---|---|
| `id` | int | unique; Columbia = 40510 | OpenTable rid |
| `name` | string | required | "Columbia Restaurant - Ybor City" |
| `address` | string | required | "2117 East 7th Avenue" |
| `city`, `state`, `area`, `postal_code`, `country` | string | | "Tampa", "FL", "Tampa", "33605", "US" |
| `phone` | string | | "(813) 248-4961" |
| `lat`, `lng` | float | | ≈ 27.9603, -82.4378 |
| `price` | int | 1–4 | price band id; Columbia = 3 |
| `price_band_name` | string | | "$31 to $50" |
| `rating` | float | 0–5 | Columbia: 4.7 |
| `review_count` | int | | Columbia: 19011 |
| `cuisines` | array | | ["Spanish", "Cuban"] |
| `dining_style` | string | | "Casual Dining" |
| `hours_of_operation` | string | | "Lunch Daily 11:00 am–4:00 pm Dinner Mon–Thu, Sun 4:00 pm–9:00 pm Fri, Sat 4:00 pm–10:00 pm" |
| `parking_details` | string | | "Free parking on the street or in one of our two private lots either directly across the street from the restaurant or directly behind the building." |
| `dress_code` | string | | "Casual Dress" (no sleeveless shirts on men in the dining room) |
| `neighborhood`, `cross_street` | string | | "Tampa", "21st Street" |
| `url`, `reserve_url`, `mobile_reserve_url` | string | | `http://www.columbiarestaurant.com/`, `http://www.opentable.com/single.aspx?rid=40510`, `http://mobile.opentable.com/opentable/?restId=40510` |

### 3.6 AvailabilitySlot
OpenTable timeslot object from `PUT /api/v3/restaurant/availability` — [verbatim shape](https://jonluca.substack.com/p/opentable).

| field | type | constraints | description |
|---|---|---|---|
| `date_time` | string | `yyyy-MM-ddTHH:mm` | e.g. `"2021-12-06T15:30"` |
| `available` | bool | | whether the slot is bookable |
| `redemption_tier` | string\|null | | e.g. `"GreatDeal"` |
| `dining_areas` | array | | `[{id, is_default_area, available_attributes[]}]` |
| `token` | string | JWT-like | per-slot flag token |
| `slot_hash` | string | **unique slot identifier** | used to lock the slot |
| `points` | int | | loyalty points value, e.g. 100 |
| `type` | string | | e.g. `"Standard"` |
| `attributes` | array | | e.g. `["default", "outdoor"]` |
| `price_amount` | number | | cover/premium amount, e.g. 0 |

### 3.7 Reservation
OpenTable reservation created via the lock + confirm endpoints — [verbatim lock response shape](https://jonluca.substack.com/p/opentable); cancellation path uses `confirmation_number` ([delete endpoint](https://jonluca.substack.com/p/opentable)).

| field | type | constraints | description |
|---|---|---|---|
| `id` | int | unique | numeric reservation id from lock response |
| `rid` | int | = 40510 | restaurant id |
| `confirmation_number` | string | unique; used in `DELETE /api/v3/reservation/<rid>/<confirmation_number>` | guest-facing confirmation |
| `date_time` | string | `yyyy-MM-ddTHH:mm` | locked seating time |
| `party_size` | int | 1–6 (Columbia online; >6 must call) | diner count |
| `status` | enum | `locked`\|`confirmed`\|`cancelled` | lifecycle state |
| `offer_lock_id` | string | | e.g. `"0"` |
| `credit_card_cancellation_policy` | object | | `{cancellable: bool, cancellation_cutoff_date: string}` |
| `occasions` | array | | `["birthday","anniversary","date","special_occasion","business_meal"]` |
| `lock_id` | string | required at confirm | the previously obtained lock id |
| `slot_availability_token` | string | required at confirm | from the chosen timeslot |
| `hash` | string | required at lock+confirm | slot hash from the chosen timeslot |
| `diner` | object | | `{diner_id, number (phone), notes, country_id ("US"), gpid, location{latitude, longitude}}` |

---

## 4. Tools
All tools return JSON; shapes and errors follow the cited real APIs.

### Parking (City of Tampa ArcGIS FeatureServer query)
**`query_parking_facilities(where="1=1", out_fields="*", order_by_fields=None, result_record_count=2000, return_geometry=True)`**
ArcGIS REST query on `FeatureServer/1` ([query contract](https://arcgis.tampagov.net/arcgis/rest/services/Parking/TampaParking/FeatureServer/1)): `where` is a SQL-ish expression (e.g. `SPACENAME LIKE '%Ybor%'` or `ACCESSTYPE='Public'`), `out_fields` comma-separated field names, `order_by_fields` e.g. `TOTALSPOT DESC`, `result_record_count` capped at `maxRecordCount=2000`. Returns the ArcGIS FeatureSet JSON: `{objectIdFieldName, globalIdFieldName, geometryType:"esriGeometryPoint", spatialReference{wkid:102100}, fields[], features[{attributes{}, geometry{x,y}}], exceededTransferLimit}`. Errors: 400 on invalid `where`/field name (`InvalidUrl`/`InvalidQuery` semantics of [OSRM/ArcGIS style codes](https://project-osrm.org/docs/v5.24.0/api/)).

### Live parking availability
**`check_parking_availability(facility_ids=[...])`**
Per [TomTom Parking Availability API](https://developer.tomtom.com/parking-availability-api/documentation/tomtom-orbis-maps/parking-availability-api/parking-availability) (`GET /maps/orbis/places/parkingAvailability.{ext}?parkingAvailability=<id>`, header `TomTom-Api-Version: 1`). Accepts one or more facility ids; returns `{"statuses":[{"current":{"emptySpots":int,"updatedAt":ISO8601,"available":bool,"availabilityTrend":enum}}], "parkingAvailability":"<id>"}` per facility. Error: `400`/`403` when id is unknown or access is denied (private-preview API).

**`get_parking_feed()`**
Per [ParkWhiz Availability Feed](https://developer.parkwhiz.com/availability_feed/) (`GET https://api.parkwhiz.com/v4/availability_feed/feed.json?client_id=&client_secret=`). Returns `{"locations":[{"id":"7503","spaces_available":0},...],"last_updated":"2018-04-26T17:50:17+00:00"}`. Semantics: availability window = nearest half-hour rounded down → +1 hour; a facility reports 0 when closed, only-event parking with no event, or sold out.

### Drive timing (Google Directions API (Legacy))
**`get_directions(origin, destination, mode="driving", departure_time=None, traffic_model="best_guess", units=None, alternatives=False, avoid=None, waypoints=None)`**
URL form `https://maps.googleapis.com/maps/api/directions/json?origin=…&destination=…&key=…` ([docs](https://developers.google.com/maps/documentation/directions/get-directions)). `origin`/`destination` accept `place_id:` prefixed ids, addresses, or `lat,lng`. `mode` ∈ {driving (default), walking, bicycling, transit}. `departure_time` = `now` or epoch seconds; for driving it must be now/future (never past) and enables `duration_in_traffic`. `traffic_model` ∈ {best_guess (default), pessimistic, optimistic} only valid with `departure_time`. `units` ∈ {metric, imperial}. `avoid` ∈ {tolls, highways, ferries} pipe-separated. `waypoints` = `|`-separated locations, `via:` prefix avoids stopover (≤25 total; `optimize:true` allowed). Returns `DirectionsResult` (Section 3.4); top-level `status` values per the documented status codes (Section 5.3). Errors surface as non-OK `status` (never HTTP errors).

### Restaurant directory (OpenTable)
**`get_restaurant(rid)`**
Returns a single Restaurant record (unofficial directory API `GET /api/restaurants/:id`, [reference](https://github.com/sosedoff/opentable)). Error: 404 unknown rid.
**`search_restaurants(name=None, city=None, state=None, zip=None, price=None, page=1, per_page=25)`**
`GET /api/restaurants` with at least one filter; `per_page` ∈ {5,10,15,25,50,100}. Returns `{"count":int,"per_page":int,"current_page":int,"restaurants":[…]}`.

### Reservations (OpenTable mobile booking flow)
**`get_restaurant_availability(rids=[...], date_time="YYYY-MM-DDTHH:mm", party_size=2, force_next_available="true", include_next_available=True, availability_token="", request_ticket="true", allow_pop=True, include_offers=True, request_premium="true", request_date_messages=True, request_attribute_tables="true")`**
`PUT https://mobile-api.opentable.com/api/v3/restaurant/availability` with `attribution.partnerId` = `"84"` ([verbatim request](https://jonluca.substack.com/p/opentable)). Returns the availability object (Section 6.7) including `timeslots[]` (AvailabilitySlot objects), `minPartySize`, `maxPartySize`, `maxDaysInAdvance`, `noTimesReasons`, `token`, `availabilityToken`.
**`lock_reservation(rid, date_time, party_size, hash, dining_area_id="1", table_attribute="default")`**
`POST /api/v1/reservation/<rid>/lock` with body `{partySize, dateTime, selectedDiningArea:{tableAttribute, diningAreaId}, hash, attribution:{partnerId:"84"}}` ([verbatim](https://jonluca.substack.com/p/opentable)). Returns lock `{id, rid, date, partySize, offerLockId, stripeKey, creditCardCancellationPolicy, occasions}`. Errors: 409-style slot-already-locked (modeled as `{error: "slot locked by another party"}`).
**`create_reservation(rid, lock_id, slot_availability_token, hash, party_size, date_time, diner_id, number, notes="", country_id="US", gpid=None, location=None, reward_tier="GreatDeal", dining_area_id="1", table_attribute="default", occasions=None)`**
`POST /api/v1/reservation/<rid>` with the full booking body ([verbatim](https://jonluca.substack.com/p/opentable)) including `optIns` block, `slotAvailabilityToken`, `lockId`, `selectedDiningArea`, `dateTime`, `number` (phone), `dinerId`, `location{latitude,longitude}`, `attribution`. Returns the confirmed Reservation (id + `confirmation_number`, status `confirmed`). Errors: invalid/missing `lockId` or `slotAvailabilityToken`.
**`cancel_reservation(rid, confirmation_number)`**
`DELETE /api/v3/reservation/<rid>/<confirmation_number>` ([verbatim endpoint](https://jonluca.substack.com/p/opentable)). Marks Reservation `cancelled`; returns success body. Error: 404 unknown confirmation number.

---

## 5. State & Rules

### 5.1 Parking
- Facility lifecycle: `status` ∈ `Active`/`Inactive`/`Unknown`, default `Active` ([STATUS domain](https://arcgis.tampagov.net/arcgis/rest/services/Parking/TampaParking/FeatureServer/1)). Inactive facilities appear in queries but return `null` availability.
- Availability invariants: `0 ≤ empty_spots ≤ total_spots`, `0 ≤ spaces_available ≤ total_spots`; `available = empty_spots > 0`. `availability_trend` ∈ {filling, steady, emptying, unknown} ([TomTom response](https://developer.tomtom.com/parking-availability-api/documentation/tomtom-orbis-maps/parking-availability-api/parking-availability)).
- Feed semantics: ParkWhiz availability is computed for the **upcoming hour** starting at the nearest half-hour rounded down, and the feed refreshes every **15 minutes**; facilities that are closed, event-only-with-no-event, or sold out report `spaces_available = 0` ([ParkWhiz docs](https://developer.parkwhiz.com/availability_feed/)).
- The environment simulates availability deterministically per facility and per simulated "now": Ybor garages trend `emptying` on Saturday evening; the Columbia customers-only lot (108 spots) is excluded from public availability queries but is returned in facility search (its `access_type` is effectively customers-only per [Parkopedia](https://en.parkopedia.com/parking/neighborhood/Ybor-City-Tampa-FL/)).
- **Reference table (parking facilities)** ships 12+ entries — real rows from the City of Tampa query and Parkopedia Ybor listings (Section 6.1).

### 5.2 Drive timing
- Default `mode=driving`. `duration_in_traffic` is returned **only when all** hold: mode is driving (or unspecified), a valid `departure_time` (now or future, never past) is supplied, and the request has **no stopover waypoints** (use `via:` prefix to influence the route without stopping) ([traffic conditions, get-directions](https://developers.google.com/maps/documentation/directions/get-directions)).
- `traffic_model` may only be set together with `departure_time`; `best_guess` default.
- Waypoint limit 25; `waypoint_order` returned only when `optimize:true`.
- Status codes ([Directions status codes](https://developers.google.com/maps/documentation/directions/get-directions)): `OK`; `NOT_FOUND` (origin/destination not found); `ZERO_RESULTS` (no route); `MAX_WAYPOINTS_EXCEEDED` (>25 waypoints); `MAX_ROUTE_LENGTH_EXCEEDED` (route too long); `INVALID_REQUEST` (missing required param); `OVER_QUERY_LIMIT`; `REQUEST_DENIED`; `UNKNOWN_ERROR`.
- Distance/duration `value` units: meters and seconds; `text` localized (imperial in the US unless `units=metric`).
- **Reference table (places)** ships 6+ real Tampa origins + the destination (Section 6.2).

### 5.3 Reservations (Columbia Restaurant on OpenTable)
- Party size: online reservations are for **1–6 guests** (`minPartySize`/`maxPartySize`; Columbia page: "Online reservations are available for parties of up to 6 guests"); parties larger than 6 must call (813) 248-4961 ([OpenTable page](https://www.opentable.com/columbia-restaurant-ybor-city)).
- Booking window: `maxDaysInAdvance = 42` days; availability returns `noTimesReasons` (e.g. `["NoTimesExist"]`) when empty ([availability response](https://jonluca.substack.com/p/opentable)).
- Service hours (Columbia): Lunch **daily 11:00–16:00**; Dinner **Mon–Thu/Sun 16:00–21:00**, **Fri/Sat 16:00–22:00**; open 365 days ([OpenTable page](https://www.opentable.com/columbia-restaurant-ybor-city)). Requests outside these windows → `noTimesReasons: ["NoTimesExist"]`.
- Saturday flamenco rules: **7:00 p.m. show** (Mon–Sat) dinner seatings at **5:30, 6:00 or 6:30 p.m.**; **9:30 p.m. show** (Fri/Sat only) seatings at **8:30 or 9:00 p.m.**; **$10 cover per person ages 12+**, collected at the restaurant, not at booking ([OpenTable page](https://www.opentable.com/columbia-restaurant-ybor-city)).
- Dress code: casual, but no sleeveless shirts on men in the dining room ([OpenTable page](https://www.opentable.com/columbia-restaurant-ybor-city)).
- Reservation lifecycle: `availability` (choose timeslot by `slot_hash` + `token`) → `lock` (`POST /lock` with hash; guarantees the slot; returns reservation `id` and `creditCardCancellationPolicy{cancellable, cancellationCutoffDate}`) → `confirm` (`POST /reservation/<rid>` with `lockId` + `slotAvailabilityToken` + diner details) → `cancel` (`DELETE …/<confirmation_number>`). A slot locked by someone else cannot be locked twice. Tokens are JWT-like flag payloads `{v,m,p,s,n}` ([token analysis](https://jonluca.substack.com/p/opentable)).
- Reservation `status` transitions: `locked` → `confirmed` → `cancelled`; only `confirmed` reservations can be cancelled.

### 5.4 Cross-entity planning rule (environment behavior, not from a single API)
For the "Saturday stroll" plan the environment exposes a deterministic aggregation: `departure_time = reservation_time − drive_duration − 15_min_parking_walk_buffer`, and it recommends the public facility nearest the Columbia (Centro Ybor Garage, 1149 spots, $2/hr daily-max $14 — [City of Tampa data](https://arcgis.tampagov.net/arcgis/rest/services/Parking/TampaParking/FeatureServer/1)). This advisory is computed from the three tools' outputs and is clearly labeled as a suggestion.

---

## 6. Reference Data
Seed tables the environment ships (all values trace to cited real sources).

### 6.1 Parking facilities (City of Tampa Garages & Lots + Parkopedia Ybor)
| facility_id | name | address | type | access | total_spots | full_rate | height | entrance | status | lat/lng |
|---|---|---|---|---|---|---|---|---|---|---|
| `c1` | Centro Ybor Garage | 1500 E 5th Ave | Garage | Public | 1149 | $2/HR, Daily Max $14 | 7'6" | Access from N 15th St or N 16th St | Active | 27.9618, -82.4426 |
| `c2` | Palm Fernando Garage | 2010 N 13th St | Garage | Public | 667 | $2/HR, Daily Max $14 | 8'2" | Access from E 8th Ave or E 9th Ave | Active | 27.9666, -82.4464 |
| `c3` | Twiggs Garage | 901 E Twiggs St | Garage | Public | 829 | $2/HR, Daily Max $14 | 6'7" | Access from E Twiggs St or N Brush St | Active | 27.9522, -82.4528 |
| `c4` | Fort Brooke Garage | 107 N Franklin St | Garage | Public | 2512 | $3/HR, Daily Max $18 | 6'8" | Access from E Whiting St, S Franklin St, or S Florida Ave | Active | 27.9510, -82.4575* |
| `c5` | Pam Iorio Garage | 301 Channelside Dr | Garage | Public | 1418 | $3/HR, Daily Max $18 | 8'2"/7'0" | Access from S Florida Ave or S Morgan St | Active | 27.9441, -82.4469* |
| `c6` | William F Poe Garage | 802 N Ashley Dr | Garage | Public | 905 | $3/HR, Daily Max $18 | 7'0" | Access from N Ashley Dr or W Cass St | Active | 27.9515, -82.4622* |
| `c7` | Tampa Convention Center Garage | 141 E Brorein St | Garage | Public | 443 | $3/HR, Daily Max $18 | 6'6" | Access from E Brorein St | Active | 27.9406, -82.4571* |
| `c8` | Scott Street Lot | 1301 N Morgan St | Lot | Public | 303 | $2/HR, Daily Max $14 | — | Access from N Jefferson St or N Morgan St | Active | 27.9581, -82.4592* |
| `y1` | Historic Ybor City Lot #3 | Ybor City | Lot | Public | 64 | Free | — | — | Active | ~27.960, -82.443 |
| `y2` | Historic Ybor City Lot #5 | Ybor City | Lot | Public | 68 | Free | — | — | Active | ~27.960, -82.444 |
| `y3` | Historic Ybor City Lot #6 | Ybor City | Lot | Public | 73 | Free | — | — | Active | ~27.960, -82.442 |
| `y4` | Columbia Restaurant Lot | 2117 E 7th Ave (across street/behind) | Lot | Customers only/Visitors only | 108 | Free (2 hrs) | — | — | Active | ~27.9603, -82.4378 |
| `y5` | Tropicana Lot | Ybor City | Lot | Public | 21 | — | — | — | Active | ~27.961, -82.441 |
| `y6` | 1605 N 15th St Garage | 1605 N 15th St | Garage | Public | — | — | — | Open 24/7, mobile pass | Active | ~27.961, -82.443 |

Sources: rows `c1`–`c8` are verbatim query results from [arcgis.tampagov.net …/FeatureServer/1/query](https://arcgis.tampagov.net/arcgis/rest/services/Parking/TampaParking/FeatureServer/1) (addresses, spot counts, rates, entrances); rows `y1`–`y6` from [Parkopedia Ybor City listings](https://en.parkopedia.com/parking/neighborhood/Ybor-City-Tampa-FL/) (names, spot counts, free/2-hr) and the [ParkMobile 1605 N 15th St Garage page](https://parkmobile.io/parking/locations/fl/tampa-parking/parking-lot/1605-n-15th-st-garage). `*` lat/lng derived from the FeatureServer Web Mercator geometry (conversion formula in §3.1); `~` approximate from street geography.

### 6.2 Places (drive origins/destination)
| id | name | address | lat/lng |
|---|---|---|---|
| `tpa` | Tampa International Airport (TPA) | 4100 George J Bean Pkwy, Tampa, FL 33607 | 27.9755, -82.5332 |
| `curtis-hixon` | Curtis Hixon Waterfront Park | 600 N Ashley Dr, Tampa, FL 33602 | 27.9511, -82.4612 |
| `union-station` | Tampa Union Station | 601 N Nebraska Ave, Tampa, FL 33602 | 27.9528, -82.4523 |
| `channelside` | Florida Aquarium / Channelside | 701 Channelside Dr, Tampa, FL 33602 | 27.9437, -82.4451 |
| `hyde-park` | Hyde Park Village | 1607 W Snow Ave, Tampa, FL 33606 | 27.9325, -82.4806 |
| `centro-ybor` | Centro Ybor Garage | 1500 E 5th Ave, Tampa, FL 33605 | 27.9618, -82.4426 |
| `columbia` | Columbia Restaurant - Ybor City | 2117 E 7th Ave, Tampa, FL 33605 | 27.9603, -82.4378 |

### 6.3 Restaurants
Single verified entry (the environment's destination):
- `id=40510`, name "Columbia Restaurant - Ybor City", address "2117 East 7th Avenue, Tampa, FL 33605", phone "(813) 248-4961", price band 3 "$31 to $50", rating 4.7, review_count 19011, cuisines ["Spanish","Cuban"], dining_style "Casual Dining", hours "Lunch Daily 11:00 am–4:00 pm Dinner Mon–Thu, Sun 4:00 pm–9:00 pm Fri, Sat 4:00 pm–10:00 pm", parking_details "Free parking on the street or in one of our two private lots either directly across the street from the restaurant or directly behind the building.", dress_code "Casual Dress", cross_street "21st Street", reserve_url `http://www.opentable.com/single.aspx?rid=40510` ([OpenTable page](https://www.opentable.com/columbia-restaurant-ybor-city); [Visit Tampa Bay rid=40510](https://www.visittampabay.com/listings/columbia-restaurant-ybor-city/2706/)).

### 6.4 Seed availability (a simulated Saturday)
Lunch slots 11:00–15:30 (30-min steps, `available:true`); dinner slots 16:00–21:00 on 30-min steps with flamenco seatings guaranteed at 17:30/18:00/18:30 (7 p.m. show) and 20:30/21:00 (9:30 p.m. show, Fri/Sat) — from the [OpenTable widget's 30-minute time steps and the flamenco seating rules](https://www.opentable.com/columbia-restaurant-ybor-city). 19:00 is the page's example peak slot ("Booked 202 times today" is the day-level counter).

### 6.5 Seed drive times (simulated, for agent expectations)
- union-station → columbia: ≈ 1.4 mi, ≈ 5 min (typical, `duration_in_traffic` ≈ 6 min Saturday early evening)
- curtis-hixon → columbia: ≈ 1.8 mi, ≈ 6 min
- tpa → columbia: ≈ 9.5 mi, ≈ 17 min (via I-275 / SR-618 Selmon)

---

## 7. Response Examples
Verbatim output contracts (trimmed where marked) that the environment must reproduce.

### 7.1 City of Tampa facility query (ArcGIS FeatureSet, trimmed — verbatim from the real FeatureServer)
```json
{
 "objectIdFieldName": "OBJECTID",
 "globalIdFieldName": "GlobalID",
 "geometryType": "esriGeometryPoint",
 "spatialReference": { "wkid": 102100, "latestWkid": 3857 },
 "fields": [
   { "name": "SPACENAME", "alias": "Name", "type": "esriFieldTypeString", "length": 100 },
   { "name": "FULLADDR", "alias": "Full Address", "type": "esriFieldTypeString", "length": 250 },
   { "name": "LOCDESC", "alias": "Location", "type": "esriFieldTypeString", "length": 50 },
   { "name": "TOTALSPOT", "alias": "Total Spots", "type": "esriFieldTypeSmallInteger" }
 ],
 "features": [
   {
     "attributes": {
       "SPACENAME": "Centro Ybor Garage",
       "FULLADDR": "1500 E 5th Ave",
       "LOCDESC": "Garage",
       "ACCESSTYPE": "Public",
       "TOTALSPOT": 1149,
       "FULLRATE": "$2/HR, Daily Max $14",
       "HEIGHT": "7'6\"",
       "ENTRANCE": "Access from N 15th St or N 16th St",
       "PAYTYPE": "Card/Mobile Pay/Cash",
       "STATUS": "Active"
     },
     "geometry": { "x": -9177435.851107724, "y": 3243831.2322053602 }
   }
 ],
 "exceededTransferLimit": true
}
```
Source: [arcgis.tampagov.net query response](https://arcgis.tampagov.net/arcgis/rest/services/Parking/TampaParking/FeatureServer/1/query?where=1%3D1&outFields=SPACENAME,FULLADDR,LOCDESC,ACCESSTYPE,TOTALSPOT,FULLRATE,HEIGHT,ENTRANCE,PAYTYPE,STATUS&f=pjson).

### 7.2 TomTom Parking Availability (verbatim from docs)
```json
{
  "statuses": [
    {
      "current": {
        "emptySpots": 1,
        "updatedAt": "2021-12-12T11:29:00Z",
        "available": true,
        "availabilityTrend": "emptying"
      }
    }
  ],
  "parkingAvailability": "00000000-0003-1d9a-0009-20d4467654e2"
}
```
Source: [TomTom Parking Availability API](https://developer.tomtom.com/parking-availability-api/documentation/tomtom-orbis-maps/parking-availability-api/parking-availability).

### 7.3 ParkWhiz Availability Feed (verbatim from docs)
```json
{
  "locations": [
    { "id": "7503", "spaces_available": 0 },
    { "id": "7505", "spaces_available": 0 },
    { "id": "7506", "spaces_available": 0 },
    { "id": "8514", "spaces_available": 0 },
    { "id": "4453", "spaces_available": 100 }
  ],
  "last_updated": "2018-04-26T17:50:17+00:00"
}
```
Source: [ParkWhiz Availability Feed](https://developer.parkwhiz.com/availability_feed/).

### 7.4 Google Directions (verbatim, trimmed — Disneyland → Universal Studios)
```json
{
   "geocoded_waypoints" : [
      { "geocoder_status" : "OK", "place_id" : "ChIJRVY_etDX3IARGYLVpoq7f68",
        "types" : ["bus_station","transit_station","point_of_interest","establishment"] },
      { "geocoder_status" : "OK", "partial_match" : true,
        "place_id" : "ChIJp2Mn4E2-woARQS2FILlxUzk", "types" : ["route"] }
   ],
   "routes" : [
      {
         "bounds" : { "northeast" : {"lat":34.1330949,"lng":-117.9143879},
                      "southwest" : {"lat":33.8068768,"lng":-118.3527671} },
         "copyrights" : "Map data ©2016 Google",
         "legs" : [
            {
               "distance" : { "text" : "35.9 mi", "value" : 57824 },
               "duration" : { "text" : "51 mins", "value" : 3062 },
               "end_address" : "Universal Studios Blvd, Los Angeles, CA 90068, USA",
               "end_location" : { "lat" : 34.1330949, "lng" : -118.3524442 },
               "start_address" : "Disneyland (Harbor Blvd.), S Harbor Blvd, Anaheim, CA 92802, USA",
               "start_location" : { "lat" : 33.8098177, "lng" : -117.9154353 },
               "steps" : [ { "distance":{"text":"0.6 km","value":615},
                             "duration":{"text":"2 mins","value":106},
                             "end_location":{"lat":39.8681019,"lng":-4.029378299999999},
                             "html_instructions":"Head <b>northwest</b> on <b>Av. de la Reconquista</b> toward <b>C. de la Diputación</b>",
                             "polyline":{"points":"quhrF`rqWCBQJUJm@PQFg@Ni@JeBh@}@XaD|@{@Vk@Ns@RUFoA^u@R_AXwA`@WHMBG@C?E?GAC?IC"},
                             "start_location":{"lat":39.862808,"lng":-4.0273727},
                             "travel_mode":"DRIVING" } ]
            }
         ],
         "overview_polyline" : { "points" : "knjmEnjunUbKCfEA?_@]@kMBeE@qIIoF@wH@eFFk@WOUI_@?u@j@k@`@EXLTZHh@Y`AgApAaCrCUd@cDpDuAtAoApA{YlZiBdBaIhGkFrDeCtBuFxFmIdJmOjPaChDeBlDiAdD}ApGcDxU}@hEmAxD}[tt@yNb\\yBdEqFnJqB~DeFxMgK~VsMr[uKzVoCxEsEtG}BzCkHhKWh@]t@{AxEcClLkCjLi@`CwBfHaEzJuBdEyEhIaBnCiF|K_Oz\\" },
         "summary" : "I-5 N and US-101 N",
         "warnings" : [],
         "waypoint_order" : []
      }
   ],
   "status" : "OK"
}
```
Source: [Directions API (Legacy) demo](https://developers.google.com/maps/documentation/directions/start) and [get-directions examples](https://developers.google.com/maps/documentation/directions/get-directions) (steps sample from the Toledo→Madrid example).

### 7.5 Tampa drive example (environment shape — follows the documented `departure_time` traffic contract)
Request: `origin=union-station&destination=columbia&departure_time=now&traffic_model=best_guess&mode=driving`
```json
{
  "geocoded_waypoints": [
    { "geocoder_status": "OK", "place_id": "…", "types": ["train_station","transit_station","point_of_interest"] },
    { "geocoder_status": "OK", "place_id": "…", "types": ["restaurant","point_of_interest","establishment"] }
  ],
  "routes": [
    {
      "bounds": { "northeast": {"lat":27.9622,"lng":-82.4378}, "southwest": {"lat":27.9528,"lng":-82.4523} },
      "legs": [
        {
          "distance": { "text": "1.4 mi", "value": 2253 },
          "duration": { "text": "5 mins", "value": 315 },
          "duration_in_traffic": { "text": "6 mins", "value": 348 },
          "start_address": "601 N Nebraska Ave, Tampa, FL 33602, USA",
          "end_address": "2117 E 7th Ave, Tampa, FL 33605, USA",
          "start_location": { "lat": 27.9528, "lng": -82.4523 },
          "end_location": { "lat": 27.9603, "lng": -82.4378 },
          "steps": [
            {
              "distance": { "text": "0.2 mi", "value": 322 },
              "duration": { "text": "1 min", "value": 45 },
              "end_location": { "lat": 27.9540, "lng": -82.4510 },
              "html_instructions": "Head <b>east</b> on <b>E Twiggs St</b> toward <b>N Nebraska Ave</b>",
              "maneuver": "depart",
              "polyline": { "points": "…" },
              "start_location": { "lat": 27.9528, "lng": -82.4523 },
              "travel_mode": "DRIVING"
            }
          ]
        }
      ],
      "overview_polyline": { "points": "…" },
      "summary": "E 7th Ave",
      "warnings": [],
      "waypoint_order": []
    }
  ],
  "status": "OK"
}
```
Contract basis: [get-directions traffic section](https://developers.google.com/maps/documentation/directions/get-directions) (`departure_time=now` + driving ⇒ `duration_in_traffic`; `traffic_model=best_guess` default).

### 7.6 OSRM route service (verbatim from docs — documented alternative shape)
```json
{
  "distance": 90.0,
  "duration": 300.0,
  "weight": 300.0,
  "weight_name": "duration",
  "geometry": {"type": "LineString", "coordinates": [[120.0, 10.0], [120.1, 10.0], [120.2, 10.0], [120.3, 10.0]]},
  "legs": [
    { "distance": 30.0, "duration": 100.0, "steps": [] },
    { "distance": 60.0, "duration": 200.0, "steps": [] }
  ]
}
```
Request: `GET /route/v1/driving/{lon,lat};{lon,lat}?overview=false`; top-level `code` values: `Ok`, `InvalidUrl`, `InvalidService`, `InvalidVersion`, `InvalidOptions`, `InvalidQuery`, `InvalidValue`, `NoSegment`, `TooBig`, `NoRoute`. Source: [OSRM v5.24 API docs](https://project-osrm.org/docs/v5.24.0/api/).

### 7.7 OpenTable availability (verbatim from the mobile API)
Request (`PUT https://mobile-api.opentable.com/api/v3/restaurant/availability`):
```json
{
  "forceNextAvailable": "true",
  "includeNextAvailable": true,
  "availabilityToken": "<jwt>",
  "dateTime": "2021-12-03T19:00",
  "requestTicket": "true",
  "allowPop": true,
  "attribution": { "partnerId": "84" },
  "partySize": 2,
  "includeOffers": true,
  "requestPremium": "true",
  "requestDateMessages": true,
  "rids": ["211123"],
  "requestAttributeTables": "true"
}
```
Response:
```json
{
  "dateTime": "2021-12-03T19:00",
  "availability": {
    "dateTime": "2021-12-03T19:00",
    "noTimesReasons": ["NoTimesExist"],
    "minPartySize": 2,
    "maxPartySize": 6,
    "maxDaysInAdvance": 42,
    "id": "211123",
    "timeslots": [],
    "dateMessages": [],
    "token": "eyJ2IjoyLCJtIjowLCJwIjowLCJzIjowLCJuIjowfQ",
    "hasPremiumTables": false,
    "availabilityToken": "eyJ2IjoyLCJtIjowLCJwIjowLCJzIjowLCJuIjowfQ"
  },
  "suggestedAvailability": ["... entry availability"],
  "experienceList": { "results": [] },
  "hasPremiumTables": false,
  "dayAvailability": {}
}
```
Timeslot object (verbatim):
```json
{
  "dateTime": "2021-12-06T15:30",
  "available": true,
  "redemptionTier": "GreatDeal",
  "diningAreas": [ { "id": "1", "isDefaultArea": true, "availableAttributes": ["default", "outdoor"] } ],
  "token": "<jwt>",
  "slotHash": "<hash>",
  "points": 100,
  "type": "Standard",
  "attributes": ["default", "outdoor"],
  "priceAmount": 0
}
```
Source: [JonLuca, "Building an OpenTable bot"](https://jonluca.substack.com/p/opentable).

### 7.8 OpenTable lock (verbatim)
Request (`POST /api/v1/reservation/<restaurant_id>/lock`):
```json
{
  "partySize": 2,
  "dateTime": "2021-12-06T15:30",
  "selectedDiningArea": { "tableAttribute": "default", "diningAreaId": "1" },
  "hash": "<hash>",
  "attribution": { "partnerId": "84" }
}
```
Response:
```json
{
  "id": "<numericIdOfReservation>",
  "rid": "19306",
  "date": "2021-12-06T15:30",
  "partySize": 2,
  "offerLockId": "0",
  "stripeKey": "pk_live_<STRIPEKEY>",
  "creditCardCancellationPolicy": {
    "cancellable": true,
    "cancellationCutoffDate": "2021-12-04T17:00"
  },
  "occasions": ["birthday", "anniversary", "date", "special_occasion", "business_meal"]
}
```
Source: [JonLuca, "Building an OpenTable bot"](https://jonluca.substack.com/p/opentable).

### 7.9 OpenTable restaurant directory record (verbatim from unofficial API)
```json
{
  "id": 40510,
  "name": "Columbia Restaurant",
  "address": "2117 E 7th Ave",
  "city": "Tampa",
  "state": "FL",
  "area": "Tampa / Central Florida West",
  "postal_code": "33605",
  "country": "US",
  "phone": "8132484961",
  "lat": 27.960263,
  "lng": -82.437756,
  "price": 3,
  "reserve_url": "http://www.opentable.com/single.aspx?rid=40510",
  "mobile_reserve_url": "http://mobile.opentable.com/opentable/?restId=40510",
  "image_url": "https://www.opentable.com/img/restimages/40510.jpg"
}
```
Shape source: [sosedoff/opentable API reference](https://github.com/sosedoff/opentable) (values for rid 40510 per the OpenTable page and Visit Tampa Bay listing).

### 7.10 Cancellation (verbatim endpoint, no documented body)
`DELETE /api/v3/reservation/<restaurant_id>/<confirmation_number>` — success returns HTTP 200/204 and marks the Reservation `cancelled`. Source: [JonLuca, "Building an OpenTable bot"](https://jonluca.substack.com/p/opentable).