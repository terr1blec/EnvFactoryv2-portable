# MapFlow — A Google Maps Platform Location Services Environment

## 1. Existing-Environment Analysis

### Covered Domains
| Domain | Environments | Coverage |
|--------|-------------|----------|
| **Academic** | LearnHub (Canvas LMS) | Full |
| **Agriculture** | CropCycle | Full |
| **Business** | DealFlow (Salesforce CRM), StoreFlow (Shopify e-commerce) | Full |
| **Code** | DevPlatform, RepoManager (GitHub) | Full |
| **Energy** | GridFlow (DERM) | Full |
| **Film** | CinemaPro | Full |
| **Finance** | PaymentGate/PaymentGateway/PaymentHub/PaymentProcessing (Stripe), SubManager/SubscriptionManagement (Stripe Billing) | **Oversaturated** |
| **Gaming** | GameStore (Steamworks) | Full |
| **Health** | HealthBridge (FHIR EHR) | Full |
| **IP** | DnsManager (Route 53 DNS) | Full |
| **Legal** | DocketPro | Full |
| **Resource** | BucketManager (S3), CloudFrontCDN, CloudInfraManager (EC2), CloudInfrastructure, CloudVM | Full |
| **Security** | IAManager (AWS IAM) | Full |
| **Social Media** | SocialConnect (X/Twitter) | Full |
| **Travel** | FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, CarRental, CarRentalLegacy, RailConnect, TrainBooking, TravelGuard, ActivityBooking, CorporateTravelBooking | **Oversaturated** |

### Key Gaps Found
1. **Maps / Geospatial / Location Services** — No geocoding, places search, directions/routes, elevation, or time zone APIs exist anywhere in the catalogue. This is a foundational service layer that other environments (travel, logistics, delivery) would naturally depend on.
2. **AI/ML APIs** — No OpenAI, Anthropic, or model-serving API.
3. **Communication Platforms** — No Twilio, SendGrid, or Slack-like API.
4. **Analytics Platforms** — No Google Analytics or Mixpanel equivalent.
5. **Music/Audio Streaming** — No Spotify API.

**Committed Direction:** **Maps / Geospatial / Location Services** — modeled on the **Google Maps Platform** web service APIs. This is the largest unfilled gap, provides a rich multi-API surface (Geocoding, Places, Routes, Elevation, Time Zone), is completely distinct from all existing environments, and is well-documented with real OpenAPI specs and developer guides.

---

## 2. Overview

**MapFlow** is a geospatial and location services platform modeled on Google Maps Platform's core web service APIs. It enables developers to:

- **Geocode** addresses into geographic coordinates and reverse-geocode coordinates into addresses
- **Search for places** by text query or by proximity to a location
- **Get detailed place information** including ratings, reviews, hours, photos, and accessibility data
- **Compute routes** between locations with multiple travel modes
- **Get elevation data** for points or paths on the Earth's surface
- **Look up time zone information** for any coordinate

### Core Resources & Relationships

```
ApiKey (1) ──► Project (1) ──► Usage Quota
      │
      ├──► GeocodingRequest ──► GeocodingResult (address ↔ coordinates)
      │
      ├──► PlaceSearchRequest ──► Place[] (search results)
      │                              ├──► PlacePhoto
      │                              └──► PlaceReview
      │
      ├──► PlaceDetailsRequest ──► Place (full details)
      │
      ├──► AutocompleteRequest ──► Suggestion[] (predictions)
      │
      ├──► RoutesRequest ──► Route[] (directions)
      │                         ├──► RouteLeg
      │                         └──► RouteStep
      │
      ├──► ElevationRequest ──► ElevationResult[]
      │
      ├──► TimeZoneRequest ──► TimeZoneResult
      │
      └──► RoadsRequest ──► SnappedPoint[] (snap-to-road)
```

All requests are authenticated via **API key**. Results are conceptual (not truly geographic) — the simulation uses a reference dataset of places, addresses, and routes to produce deterministic, realistic responses. Every API has rate limits and quota tracking.

---

## 3. Research Findings

### Sources Consulted
1. **Google Maps Platform official documentation** — [developers.google.com/maps/documentation](https://developers.google.com/maps/documentation)
2. **Geocoding API OpenAPI spec** — [api-evangelist/google-maps](https://raw.githubusercontent.com/api-evangelist/google-maps/main/openapi/google-maps-geocoding-api.yml) — Documents all request/response schemas including address components, geometry, viewport bounds, plus codes, and status codes
3. **Places API (New) OpenAPI spec** — [api-evangelist/google-maps](https://raw.githubusercontent.com/api-evangelist/google-maps/main/openapi/google-maps-places-api.yml) — Documents Place, Review, Photo, OpeningHours, SearchTextRequest, SearchNearbyRequest, AutocompleteRequest schemas
4. **Routes API overview** — [developers.google.com/maps/documentation/routes/overview](https://developers.google.com/maps/documentation/routes/overview) — Covers ComputeRoutes, ComputeRouteMatrix, travel modes, waypoints, field masks
5. **Elevation API overview** — [developers.google.com/maps/documentation/elevation/overview](https://developers.google.com/maps/documentation/elevation/overview) — Covers positional and path-based elevation, max 512 coordinates
6. **Time Zone API overview** — [developers.google.com/maps/documentation/timezone/overview](https://developers.google.com/maps/documentation/timezone/overview) — Covers location+timetamp → timezone ID, name, UTC offset, DST offset
7. **Places API (New) Place Details** — [developers.google.com/maps/documentation/places/web-service/place-details](https://developers.google.com/maps/documentation/places/web-service/place-details) — Documents field masks, required parameters, response structure
8. **Places API (New) Text Search** — [developers.google.com/maps/documentation/places/web-service/text-search](https://developers.google.com/maps/documentation/places/web-service/text-search) — Documents textQuery, locationBias, locationRestriction, priceLevels, openNow, minRating

### Key Design Decisions from Real APIs

- **API Key Authentication**: All requests are authenticated via `X-Goog-Api-Key` header or `key` query parameter. The environment tracks consumption against per-key quota limits.
- **Field Masking**: The Places API requires an `X-Goog-FieldMask` header to specify which fields to return. This reduces cost and response size. Missing field mask returns an error.
- **Pagination**: Places text/nearby search returns `nextPageToken` for pagination. Tokens expire after a short window.
- **Idempotency**: The Routes API supports idempotency keys for safe retries.
- **Status Codes**: Geocoding returns `OK`, `ZERO_RESULTS`, `OVER_DAILY_LIMIT`, `OVER_QUERY_LIMIT`, `REQUEST_DENIED`, `INVALID_REQUEST`, `UNKNOWN_ERROR`.
- **Session Tokens**: Autocomplete uses session tokens to group query+selection phases into a discrete session for billing.

---

## 4. Entities

### 4.1 ApiKey
**Purpose**: Authenticate all API requests and track usage/quota consumption.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `api_key` | string | Prefix `key_`, 1-64 chars | auto | Unique API key identifier |
| `project_id` | string | FK to Project | — | Owning project |
| `key_value` | string | 39-40 alphanumeric chars, read-only on creation | auto | The actual API key string (shown only once) |
| `restrictions` | dict | nullable | null | Application/API/IP restrictions |
| `is_active` | boolean | — | true | Whether key can authenticate requests |
| `created_at` | string (ISO 8601) | — | auto | Creation timestamp |

### 4.2 Project
**Purpose**: Top-level container for API keys, usage quotas, and billing.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `project_id` | string | Prefix `proj_` | auto | Unique project identifier |
| `name` | string | 1-200 chars, unique | — | Project display name |
| `daily_quota_used` | integer | ≥0 | 0 | Total API calls today |
| `daily_quota_limit` | integer | 1-100000 | 2500 | Max calls per day |
| `created_at` | string (ISO 8601) | — | auto | Creation timestamp |

### 4.3 GeocodingResult
**Purpose**: Output of forward geocoding (address → coordinates) and reverse geocoding (coordinates → address). Contains address components, geometry, and place ID.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `formatted_address` | string | max 1024 chars | — | Human-readable address |
| `place_id` | string | Prefix `ChIJ` | — | Unique place identifier |
| `latitude` | float | -90 to 90 | — | Latitude in decimal degrees |
| `longitude` | float | -180 to 180 | — | Longitude in decimal degrees |
| `location_type` | string | `ROOFTOP`, `RANGE_INTERPOLATED`, `GEOMETRIC_CENTER`, `APPROXIMATE` | — | Precision of the geocode |
| `viewport_southwest_lat` | float | — | — | Viewport southwest corner latitude |
| `viewport_southwest_lng` | float | — | — | Viewport southwest corner longitude |
| `viewport_northeast_lat` | float | — | — | Viewport northeast corner latitude |
| `viewport_northeast_lng` | float | — | — | Viewport northeast corner longitude |
| `address_components` | list[dict] | max 20 components | — | List of {long_name, short_name, types} objects |
| `plus_code_global` | string | nullable | — | Global plus code (e.g., `849VCWC8+R9`) |
| `plus_code_compound` | string | nullable | — | Compound plus code |
| `partial_match` | boolean | — | false | Whether match was partial |

### 4.4 Place
**Purpose**: A point of interest, establishment, or geographic feature returned by the Places API.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `place_id` | string | Prefix `ChIJ` | — | Unique place identifier |
| `display_name` | string | max 256 chars | — | Localized place name |
| `display_name_language` | string | BCP-47 tag | — | Language of display name |
| `types` | list[string] | max 10 types | — | Place type categories |
| `primary_type` | string | — | — | Most significant type |
| `national_phone_number` | string | max 20 chars, nullable | — | Phone in national format |
| `international_phone_number` | string | max 20 chars, nullable | — | Phone in international format |
| `formatted_address` | string | max 1024 chars | — | Full human-readable address |
| `short_formatted_address` | string | max 256 chars | — | Short address |
| `latitude` | float | -90 to 90 | — | Latitude |
| `longitude` | float | -180 to 180 | — | Longitude |
| `rating` | float | 1.0-5.0, nullable | — | Average user rating |
| `user_rating_count` | integer | ≥0 | 0 | Number of ratings |
| `google_maps_uri` | string | URL, nullable | — | Google Maps page URL |
| `website_uri` | string | URL, nullable | — | Place's website |
| `price_level` | string | `FREE`, `INEXPENSIVE`, `MODERATE`, `EXPENSIVE`, `VERY_EXPENSIVE`, nullable | — | Price category |
| `business_status` | string | `OPERATIONAL`, `CLOSED_TEMPORARILY`, `CLOSED_PERMANENTLY` | `OPERATIONAL` | Current business status |
| `utc_offset_minutes` | integer | -720 to +840 | — | UTC offset in minutes |
| `open_now` | boolean | — | — | Whether currently open |
| `weekday_descriptions` | list[string] | max 7 | — | Opening hours per day |
| `dine_in` | boolean | — | false | Supports dine-in |
| `takeout` | boolean | — | false | Supports takeout |
| `delivery` | boolean | — | false | Supports delivery |
| `curbside_pickup` | boolean | — | false | Supports curbside pickup |
| `reservable` | boolean | — | false | Accepts reservations |
| `serves_breakfast` | boolean | — | false | Serves breakfast |
| `serves_lunch` | boolean | — | false | Serves lunch |
| `serves_dinner` | boolean | — | false | Serves dinner |
| `serves_beer` | boolean | — | false | Serves beer |
| `serves_wine` | boolean | — | false | Serves wine |
| `serves_vegetarian` | boolean | — | false | Vegetarian options |
| `wheelchair_accessible_entrance` | boolean | — | false | Wheelchair accessible entrance |
| `wheelchair_accessible_parking` | boolean | — | false | Wheelchair accessible parking |
| `wheelchair_accessible_restroom` | boolean | — | false | Wheelchair accessible restroom |
| `wheelchair_accessible_seating` | boolean | — | false | Wheelchair accessible seating |
| `ev_charging_stations` | boolean | — | false | Has EV charging stations |
| `plus_code_global` | string | nullable | — | Global plus code |
| `plus_code_compound` | string | nullable | — | Compound plus code |

### 4.5 PlaceReview
**Purpose**: A user-submitted review for a place.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `review_id` | string | Prefix `rev_` | auto | Review identifier |
| `place_id` | string | FK to Place | — | Associated place |
| `author_name` | string | 1-100 chars | — | Reviewer display name |
| `author_uri` | string | URL, nullable | — | Reviewer profile URL |
| `author_photo_uri` | string | URL, nullable | — | Reviewer photo URL |
| `rating` | float | 1.0-5.0 | — | Star rating |
| `text` | string | max 5000 chars, nullable | — | Review text |
| `original_text` | string | nullable | — | Original language text |
| `publish_time` | string (ISO 8601) | — | auto | When published |
| `relative_time_description` | string | max 100 chars | — | e.g. "a month ago" |

### 4.6 PlacePhoto
**Purpose**: A photo associated with a place.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `photo_reference` | string | Prefix `photo_` | auto | Reference for fetching photo |
| `place_id` | string | FK to Place | — | Associated place |
| `width_px` | integer | 1-4800 | — | Maximum width |
| `height_px` | integer | 1-4800 | — | Maximum height |
| `author_name` | string | nullable | — | Photographer name |
| `author_uri` | string | nullable | — | Photographer URI |

### 4.7 Route
**Purpose**: A calculated route between origin and destination.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `route_id` | string | Prefix `rte_` | auto | Route identifier |
| `distance_meters` | integer | ≥0 | — | Total distance |
| `duration_seconds` | integer | ≥0 | — | Total duration without traffic |
| `duration_in_traffic_seconds` | integer | ≥0, nullable | — | Duration with traffic |
| `polyline_encoded` | string | max 10000 chars | — | Encoded polyline path |
| `travel_mode` | string | `DRIVE`, `WALK`, `BICYCLE`, `TRANSIT`, `TWO_WHEELER` | — | Mode of transport |
| `legs` | list[dict] | max 10 legs | — | Array of RouteLeg objects |
| `toll_info` | dict | nullable | — | Estimated toll costs |
| `warnings` | list[string] | — | [] | Route warnings |

### 4.8 RouteLeg
**Purpose**: A leg of a route between two waypoints.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `distance_meters` | integer | ≥0 | — | Leg distance |
| `duration_seconds` | integer | ≥0 | — | Leg duration |
| `start_address` | string | max 1024 chars | — | Human-readable start |
| `end_address` | string | max 1024 chars | — | Human-readable end |
| `start_location_lat` | float | -90 to 90 | — | Start latitude |
| `start_location_lng` | float | -180 to 180 | — | Start longitude |
| `end_location_lat` | float | -90 to 90 | — | End latitude |
| `end_location_lng` | float | -180 to 180 | — | End longitude |
| `steps` | list[dict] | — | — | Array of RouteStep objects |

### 4.9 ElevationResult
**Purpose**: Elevation data for a specific point.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `latitude` | float | -90 to 90 | — | Point latitude |
| `longitude` | float | -180 to 180 | — | Point longitude |
| `elevation_meters` | float | — | — | Elevation in meters above sea level |
| `resolution_meters` | float | ≥0 | — | Data point resolution |

### 4.10 TimeZoneResult
**Purpose**: Time zone information for a coordinate.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `time_zone_id` | string | IANA timezone ID | — | e.g. `America/New_York` |
| `time_zone_name` | string | max 100 chars | — | Localized name, e.g. "Eastern Daylight Time" |
| `dst_offset_seconds` | integer | — | 0 | DST offset from UTC |
| `raw_offset_seconds` | integer | — | — | Standard offset from UTC |
| `total_offset_seconds` | integer | — | — | Total offset (raw + DST) |

### 4.11 SnappedPoint
**Purpose**: A GPS point snapped to the nearest road.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `original_index` | integer | ≥0 | — | Index in the original request |
| `latitude` | float | -90 to 90 | — | Snapped point latitude |
| `longitude` | float | -180 to 180 | — | Snapped point longitude |
| `place_id` | string | nullable | — | Place ID of nearest road |
| `snapped_distance_meters` | float | ≥0 | — | Distance from original to snapped point |

### 4.12 AutocompleteSuggestion
**Purpose**: A place or query prediction from autocomplete.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| `place_id` | string | nullable | — | Place ID (if place prediction) |
| `text` | string | max 500 chars | — | Full prediction text |
| `main_text` | string | max 256 chars | — | Primary text (e.g., place name) |
| `secondary_text` | string | max 256 chars | — | Secondary text (e.g., address) |
| `types` | list[string] | — | [] | Place types |
| `distance_meters` | integer | nullable | — | Distance from origin |
| `is_query_prediction` | boolean | — | false | Whether query prediction |

---

## 5. Tools

### 5.1 Project & Key Management

#### `create_project`
Creates a new project with daily quota limit. Returns Project.
- **Parameters**: `name` (string, required), `daily_quota_limit` (integer, default 2500)
- **Errors**: `DuplicateProjectName` if name already used, `InvalidQuotaLimit` if < 1 or > 100000

#### `get_project`
Returns project details and current quota usage.
- **Parameters**: `project_id` (string, required)

#### `list_projects`
Returns all projects.
- **Parameters**: none

#### `create_api_key`
Creates a new API key under a project. Returns the ApiKey with the key_value shown only once.
- **Parameters**: `project_id` (string, required), `restrictions` (dict, optional)
- **Errors**: `ProjectNotFound`, `MaxApiKeysExceeded` (max 10 per project)

#### `list_api_keys`
Lists all API keys for a project (without secret values).
- **Parameters**: `project_id` (string, required)

### 5.2 Geocoding

#### `geocode_address`
**Forward geocoding**: Converts a human-readable address into geographic coordinates.
- **Parameters**:
  - `address` (string, optional) — The street address to geocode
  - `components` (string, optional) — Component filter like `country:US|postal_code:94043`
  - `region` (string, optional) — ccTLD region code for biasing (e.g., `us`)
  - `language` (string, optional) — BCP-47 language code
  - `bounds` (string, optional) — Viewport bias as `lat,lng|lat,lng`
- **Behavior**: Searches the reference address database for matching addresses. Supports component filtering and region biasing. Returns at most 1 result per query.
- **Return value**: `GeocodingResult` with status `OK`, or status `ZERO_RESULTS` if not found
- **Errors**: `InvalidRequest` if neither address nor components provided, `OverQueryLimit` if daily quota exceeded

#### `reverse_geocode`
**Reverse geocoding**: Converts geographic coordinates into a human-readable address.
- **Parameters**:
  - `latitude` (float, required) — Latitude
  - `longitude` (float, required) — Longitude
  - `result_type` (string, optional) — Pipe-separated address types to filter (e.g., `street_address|route`)
  - `location_type` (string, optional) — Filter by precision: `ROOFTOP`, `RANGE_INTERPOLATED`, `GEOMETRIC_CENTER`, `APPROXIMATE`
  - `language` (string, optional)
- **Behavior**: Looks up the nearest address in the reference database. Supports type filtering.
- **Return value**: `GeocodingResult` with status `OK`, or `ZERO_RESULTS`
- **Errors**: `InvalidRequest` if lat/lng out of range, `OverQueryLimit`

#### `geocode_place_id`
Gets the address for a Place ID.
- **Parameters**: `place_id` (string, required), `language` (string, optional)
- **Return value**: `GeocodingResult`
- **Errors**: `PlaceNotFound`, `InvalidRequest`

### 5.3 Places Search

#### `search_places_text`
**Text Search**: Returns a list of places matching a text query (e.g., "pizza in New York").
- **Parameters**:
  - `text_query` (string, required) — Natural language search text, max 500 chars
  - `included_type` (string, optional) — Restrict to a specific place type (e.g., `restaurant`)
  - `language_code` (string, optional) — BCP-47 language
  - `region_code` (string, optional) — CLDR region code
  - `rank_preference` (string, default `RELEVANCE`) — `RELEVANCE` or `DISTANCE`
  - `max_result_count` (integer, default 10, max 20)
  - `location_bias` (dict, optional) — `{circle: {center: {lat, lng}, radius}}` or `{rectangle: {low: {lat, lng}, high: {lat, lng}}}`
  - `location_restriction` (dict, optional) — Same structure as bias, but restricts results to within the region
  - `price_levels` (list[string], optional) — Filter by `INEXPENSIVE`, `MODERATE`, `EXPENSIVE`, `VERY_EXPENSIVE`
  - `open_now` (boolean, optional) — Only return places open now
  - `min_rating` (float, optional) — Minimum rating 0.0-5.0
  - `strict_type_filtering` (boolean, default false) — If true, only exact type matches
- **Behavior**: Searches the reference places database. Supports location biasing/restriction, price filtering, rating filtering, and open-now filtering. Returns paginated results.
- **Return value**: `{places: [Place...], next_page_token: string|null}`
- **Errors**: `InvalidRequest` if text_query empty, `OverQueryLimit`

#### `search_places_nearby`
**Nearby Search**: Returns places near a specified location.
- **Parameters**:
  - `included_types` (list[string], optional) — Place types to include
  - `excluded_types` (list[string], optional) — Place types to exclude
  - `included_primary_types` (list[string], optional)
  - `max_result_count` (integer, default 10, max 20)
  - `rank_preference` (string, default `POPULARITY`) — `POPULARITY` or `DISTANCE`
  - `location_restriction` (dict, required) — `{circle: {center: {lat, lng}, radius: meters}}`
  - `language_code` (string, optional)
  - `region_code` (string, optional)
- **Behavior**: Searches places within the specified circle. Type filtering narrows results.
- **Return value**: `{places: [Place...], next_page_token: string|null}`
- **Errors**: `InvalidRequest` if no location_restriction, `OverQueryLimit`

#### `get_place_details`
Returns detailed information about a place by place_id.
- **Parameters**:
  - `place_id` (string, required) — The place ID
  - `language_code` (string, optional)
  - `region_code` (string, optional)
  - `fields` (list[string], optional) — Specific fields to return (field mask). If omitted, returns all fields.
- **Behavior**: Returns the full Place object. Field masking controls which fields are populated.
- **Return value**: `Place`
- **Errors**: `PlaceNotFound`, `InvalidRequest`

#### `get_place_photo`
Returns a photo for a place.
- **Parameters**:
  - `place_id` (string, required)
  - `photo_reference` (string, required)
  - `max_height_px` (integer, optional, 1-4800)
  - `max_width_px` (integer, optional, 1-4800)
  - `skip_http_redirect` (boolean, default false)
- **Behavior**: Returns a photo URL or redirect URL for the specified photo. If dimensions specified, returns the photo resized to fit within the given dimensions (preserving aspect ratio).
- **Return value**: `{photo_uri: string}` with a short-lived URL, or binary image bytes
- **Errors**: `PhotoNotFound`, `InvalidRequest`

#### `autocomplete_places`
Returns place and query predictions based on a partial input string.
- **Parameters**:
  - `input` (string, required) — Partial text to autocomplete, max 500 chars
  - `location_bias` (dict, optional)
  - `location_restriction` (dict, optional)
  - `included_primary_types` (list[string], optional)
  - `included_region_codes` (list[string], optional)
  - `language_code` (string, optional)
  - `region_code` (string, optional)
  - `origin` (dict, optional) — `{latitude, longitude}` — used for distance calculation
  - `input_offset` (integer, optional) — Cursor position in input
  - `include_query_predictions` (boolean, default true)
  - `session_token` (string, optional) — Groups requests for billing
- **Behavior**: Returns predictions that match the input text. Supports type restriction, region restriction, and location biasing.
- **Return value**: `{suggestions: [{place_prediction: {...}|query_prediction: {...}}...]}`
- **Errors**: `InvalidRequest` if input empty

### 5.4 Routes & Directions

#### `compute_route`
Computes a route between an origin and destination.
- **Parameters**:
  - `origin` (dict, required) — `{address: string}` or `{place_id: string}` or `{latitude, longitude}`
  - `destination` (dict, required) — Same structure as origin
  - `waypoints` (list[dict], optional) — Intermediate points, max 10
  - `travel_mode` (string, default `DRIVE`) — `DRIVE`, `WALK`, `BICYCLE`, `TRANSIT`, `TWO_WHEELER`
  - `routing_preference` (string, optional) — `TRAFFIC_AWARE`, `TRAFFIC_AWARE_OPTIMAL`
  - `departure_time` (string ISO 8601, optional) — For traffic-aware routing
  - `alternatives` (boolean, default false) — Whether to return alternative routes
  - `language_code` (string, optional)
  - `region_code` (string, optional)
  - `units` (string, default `METRIC`) — `METRIC` or `IMPERIAL`
  - `avoid` (list[string], optional) — Features to avoid: `tolls`, `highways`, `ferries`, `indoor`
  - `optimize_waypoint_order` (boolean, default false) — Reorder waypoints optimally
- **Behavior**: Computes a route using the reference street/route network. Supports intermediate waypoints, traffic-aware estimates, and feature avoidance.
- **Return value**: `{routes: [Route...]}` — each Route contains legs, steps, polyline, duration, distance
- **Errors**: `NoRouteFound`, `InvalidRequest`, `OverQueryLimit`

#### `compute_distance_matrix`
Computes travel distance and time for a matrix of origins and destinations.
- **Parameters**:
  - `origins` (list[dict], required) — Array of origin points, max 25
  - `destinations` (list[dict], required) — Array of destination points, max 25
  - `travel_mode` (string, default `DRIVE`)
  - `routing_preference` (string, optional)
  - `departure_time` (string ISO 8601, optional)
  - `language_code` (string, optional)
  - `region_code` (string, optional)
  - `units` (string, default `METRIC`)
  - `avoid` (list[string], optional)
- **Behavior**: Returns a matrix of distances and durations for all origin-destination pairs.
- **Return value**: `{rows: [{elements: [{status, distance_meters, duration_seconds, duration_in_traffic_seconds}]}]}`
- **Errors**: `InvalidRequest`, `MaxElementsExceeded` (max 625 elements)

### 5.5 Elevation

#### `get_elevation`
Returns elevation data for one or more points.
- **Parameters**:
  - `locations` (list[dict], required) — Array of `{latitude, longitude}` points, max 512
  - `path` (boolean, default false) — If true, treats locations as a sampled path
  - `samples` (integer, optional) — Number of samples along path (required if path=true, max 512)
- **Behavior**: For non-path requests, returns elevation at each specified point. For path requests, samples elevation along the path connecting all points.
- **Return value**: `{results: [{latitude, longitude, elevation_meters, resolution_meters}...], status: string}`
- **Errors**: `InvalidRequest`, `OverQueryLimit`

### 5.6 Time Zone

#### `get_time_zone`
Returns time zone information for a coordinate at a given date/time.
- **Parameters**:
  - `latitude` (float, required)
  - `longitude` (float, required)
  - `timestamp` (integer, required) — Unix epoch seconds — used to determine DST
  - `language` (string, optional) — For localized time zone name
- **Behavior**: Looks up the time zone at the specified coordinate. The timestamp determines whether DST is in effect.
- **Return value**: `{time_zone_id, time_zone_name, dst_offset_seconds, raw_offset_seconds, total_offset_seconds, status: string}`
- **Errors**: `InvalidRequest`, `OverQueryLimit`

### 5.7 Roads

#### `snap_to_roads`
Snaps GPS coordinates to the nearest road.
- **Parameters**:
  - `points` (list[dict], required) — Array of `{latitude, longitude}` points, max 100
  - `interpolate` (boolean, default false) — Whether to interpolate between snapped points
- **Behavior**: Snaps each point to the nearest road segment. If interpolate=true, returns points along the road path between snapped points.
- **Return value**: `{snapped_points: [{original_index, latitude, longitude, place_id}...]}`
- **Errors**: `InvalidRequest`, `OverQueryLimit`

### 5.8 Quota & Status

#### `get_quota_usage`
Returns current API call count and remaining quota for a project or key.
- **Parameters**: `project_id` (string, optional), `api_key` (string, optional)
- **Return value**: `{total_today, remaining, limit, reset_time}`

#### `get_api_status`
Returns the current status/health of the API.
- **Parameters**: none
- **Return value**: `{status: "OK"|"DEGRADED"|"DOWN", version: string}`

---

## 6. State & Rules

### 6.1 API Key Lifecycle
```
KEY CREATED (active=true, key_value shown once)
    │
    ├──► KEY DEACTIVATED (active=false) — can be reactivated
    │
    ├──► KEY DELETED (removed permanently)
    │
    └──► KEY EXPIRED (if expiration set)
```

### 6.2 Response Status Code Rules (Geocoding)
| Status | Trigger |
|--------|---------|
| `OK` | Geocode succeeded |
| `ZERO_RESULTS` | Address/coordinates not found in reference data |
| `OVER_DAILY_LIMIT` | Project has exceeded its daily quota |
| `OVER_QUERY_LIMIT` | Rate limit exceeded (per-second throttle) |
| `REQUEST_DENIED` | API key is inactive or missing |
| `INVALID_REQUEST` | Required parameters missing or invalid |
| `UNKNOWN_ERROR` | Internal system error |

### 6.3 Rate Limiting Rules
- **Default rate**: 25 requests per second per API key
- **Daily quota**: Configurable per project (default 2,500 requests/day, can be increased up to 100,000)
- **Quota reset**: At midnight UTC
- When exceeded: Returns `OVER_QUERY_LIMIT` (per-second) or `OVER_DAILY_LIMIT` (daily)

### 6.4 Places Type Filtering Rules
- `included_types` and `excluded_types` are mutually exclusive with `included_primary_types` and `excluded_primary_types` within the same request
- If `strict_type_filtering` is true with Text Search, only places whose primary type exactly matches `included_type` are returned
- Location restriction is **required** for Nearby Search; optional for Text Search
- Max 20 results per page; paginate with `next_page_token` (token expires after ~2 minutes)

### 6.5 Route Computation Rules
- Origin and destination can be specified as: address string, place_id, or lat/lng coordinates
- Waypoints increase computation cost; max 10 intermediate waypoints
- If `optimize_waypoint_order` is true, waypoints are reordered for optimal routing
- Travel modes restrict the road/path network used:
  - `DRIVE` — uses road network
  - `WALK` — uses pedestrian paths
  - `BICYCLE` — uses bike-friendly roads
  - `TRANSIT` — uses public transit routes
  - `TWO_WHEELER` — uses motorcycle-accessible roads

### 6.6 Elevation Rules
- Max 512 locations per request
- For path queries (`path=true`), `samples` parameter is **required**
- Results are in meters above mean sea level
- Resolution indicates the maximum distance (in meters) between data points

### 6.7 Time Zone Rules
- Timestamp must be a Unix epoch time (seconds since 1970-01-01 00:00:00 UTC)
- The timestamp determines whether DST is in effect; different timestamps at the same location may return different `dst_offset` values
- Time zone names are localized if `language` parameter is provided

### 6.8 Roads Rules
- Max 100 points per request
- Points should represent GPS breadcrumbs (noisy coordinates)
- Snapping returns the nearest road; distance between snap and original is included in response
- If `interpolate=true`, additional points are generated along the road between snapped points

### 6.9 Field Masking (Places API)
All Places search/detail endpoints require or support field masking via the `X-Goog-FieldMask` header:
- If a field mask is **required** (Place Details) and omitted, the API returns an error
- Only fields requested in the field mask are populated in the response
- Using `*` returns all fields but costs more (discouraged in production)

---

## 7. Reference Data

### 7.1 Place Types (for filtering/searching)
| Type | Description |
|------|-------------|
| `restaurant` | Sit-down dining |
| `cafe` | Coffee/tea shop |
| `bakery` | Bakery |
| `bar` | Bar or pub |
| `night_club` | Night club |
| `fast_food` | Fast food restaurant |
| `supermarket` | Grocery store |
| `shopping_mall` | Shopping center |
| `department_store` | Department store |
| `clothing_store` | Clothing retailer |
| `electronics_store` | Electronics retailer |
| `home_goods_store` | Home furnishings |
| `pharmacy` | Pharmacy |
| `hospital` | Medical hospital |
| `doctor` | Doctor's office |
| `dentist` | Dental clinic |
| `physiotherapist` | Physical therapy |
| `park` | Public park |
| `museum` | Museum |
| `art_gallery` | Art gallery |
| `library` | Public library |
| `movie_theater` | Cinema |
| `concert_hall` | Music venue |
| `amusement_park` | Theme park |
| `aquarium` | Aquarium |
| `zoo` | Zoo |
| `airport` | Airport |
| `bus_station` | Bus station |
| `train_station` | Train station |
| `taxi_stand` | Taxi stand |
| `subway_station` | Subway/metro station |
| `parking` | Parking facility |
| `gas_station` | Gas station |
| `electric_vehicle_charging_station` | EV charging |
| `hotel` | Hotel |
| `lodging` | Lodging/accommodation |
| `campground` | Campground/RV park |
| `bank` | Bank |
| `atm` | ATM |
| `post_office` | Post office |
| `police` | Police station |
| `fire_station` | Fire station |
| `school` | School |
| `university` | University/college |
| `place_of_worship` | Religious site |
| `cemetery` | Cemetery |
| `city_hall` | Municipal building |
| `courthouse` | Courthouse |
| `embassy` | Embassy |
| `local_government_office` | Government office |
| `tourist_attraction` | Point of interest |
| `travel_agency` | Travel agency |
| `real_estate_agency` | Real estate |
| `car_rental` | Car rental |
| `car_dealer` | Car dealership |
| `car_repair` | Auto repair |
| `car_wash` | Car wash |
| `hair_care` | Hair salon/barber |
| `spa` | Spa/wellness |
| `gym` | Fitness center |
| `stadium` | Sports stadium |
| `sports_complex` | Sports facility |
| `campground` | Campsite |
| `laundry` | Laundry service |
| `storage` | Self-storage |
| `moving_company` | Moving service |
| `veterinary_care` | Vet clinic |
| `pet_store` | Pet supply store |
| `animal_shelter` | Animal shelter |
| `accounting` | Accounting service |
| `lawyer` | Legal service |
| `insurance_agency` | Insurance |
| `painter` | Painting contractor |
| `plumber` | Plumbing service |
| `electrician` | Electrical service |
| `roofing_contractor` | Roofing contractor |
| `landscaper` | Landscaping service |
| `moving_company` | Moving service |
| `locksmith` | Locksmith |
| `funeral_home` | Funeral services |
| `church` | Church |
| `hindu_temple` | Hindu temple |
| `mosque` | Mosque |
| `synagogue` | Synagogue |

### 7.2 Sample Places (20 entries)
| Place ID | Name | Type | Lat | Lng | Address | Rating |
|----------|------|------|-----|-----|---------|--------|
| `ChIJaXQRs6lZwokRY6EFpJnhNNE` | Googleplex | `tourist_attraction` | 37.4220 | -122.0841 | 1600 Amphitheatre Pkwy, Mountain View, CA 94043 | 4.5 |
| `ChIJN1t_tDeuEmsRUsoyG83frY4` | Sydney Opera House | `tourist_attraction` | -33.8568 | 151.2153 | Bennelong Point, Sydney NSW 2000 | 4.7 |
| `ChIJd8BlQ2BZwokRAFUEcm_qrcA` | Empire State Building | `tourist_attraction` | 40.7484 | -73.9857 | 350 5th Ave, New York, NY 10118 | 4.6 |
| `ChIJ2Z2idB66j4ARI43TG-9RoCQ` | Computer History Museum | `museum` | 37.4145 | -122.0771 | 1401 N Shoreline Blvd, Mountain View, CA 94043 | 4.6 |
| `ChIJkR8FdQNB0VQRm64T_lv1g1g` | Café de Flore | `cafe` | 48.8540 | 2.3325 | 172 Boulevard Saint-Germain, 75006 Paris | 4.2 |
| `ChIJrZRDEZ0bMjkRZ0R1gPh_j_k` | Tsukiji Outer Market | `supermarket` | 35.6654 | 139.7707 | 4-16-2 Tsukiji, Chuo City, Tokyo 104-0045 | 4.3 |
| `ChIJj61dQgK6j4AR4GeTYWZsKWw` | Golden Gate Bridge | `tourist_attraction` | 37.8199 | -122.4783 | Golden Gate Bridge, San Francisco, CA 94129 | 4.7 |
| `ChIJn8mZ9oBawokR2R3rBTtKGDU` | Fenway Park | `stadium` | 42.3467 | -71.0972 | 4 Jersey St, Boston, MA 02215 | 4.6 |
| `ChIJVSJzYhBQuYgR3-QBj21W4OU` | British Museum | `museum` | 51.5194 | -0.1270 | Great Russell St, London WC1B 3DG | 4.6 |
| `ChIJ3S-JXmauEmsRUcIaWtf4MzE` | Bondi Beach | `park` | -33.8915 | 151.2747 | Bondi Beach, NSW 2026 | 4.5 |
| `ChIJW-T2Wt7G1moR8fB0M7K6wB0` | Shibuya Crossing | `tourist_attraction` | 35.6595 | 139.7004 | 2-1 Dogenzaka, Shibuya City, Tokyo 150-0043 | 4.4 |
| `ChIJKxnCbFhZwokRtetDqG70UuE` | Stanford University | `university` | 37.4275 | -122.1697 | 450 Serra Mall, Stanford, CA 94305 | 4.6 |
| `ChIJAVkDPdOAhYAR2GJMJqxpck4` | Colosseum | `tourist_attraction` | 41.8902 | 12.4923 | Piazza del Colosseo, 00184 Roma RM | 4.7 |
| `ChIJLU7jZCluEmsRjCyLJMEPqUs` | Taronga Zoo | `zoo` | -33.8434 | 151.2414 | Bradleys Head Rd, Mosman NSW 2088 | 4.5 |
| `ChIJRYI78jRZwokRsGbxkQTNMHE` | San Francisco International Airport | `airport` | 37.6213 | -122.3790 | SFO, San Francisco, CA 94128 | 4.2 |
| `ChIJr1gE1ZBUK4cR5DgzqXj-iKs` | Louvre Museum | `museum` | 48.8606 | 2.3376 | 75001 Paris, France | 4.6 |
| `ChIJV3U-UCu3j4ARVGwBYSmlcPI` | Disneyland Park | `amusement_park` | 33.8121 | -117.9190 | 1313 Disneyland Dr, Anaheim, CA 92802 | 4.6 |
| `ChIJv6k4YJC3j4AR_sXhQUO5FBs` | Griffith Observatory | `tourist_attraction` | 34.1184 | -118.3004 | 2800 E Observatory Rd, Los Angeles, CA 90027 | 4.7 |
| `ChIJR0B0Mx64j4ARQGMZf_eB3Hc` | Alcatraz Island | `tourist_attraction` | 37.8267 | -122.4230 | San Francisco, CA 94133 | 4.5 |
| `ChIJfwBzHAmhYw8RxhqSrf3uY6s` | Taj Mahal | `tourist_attraction` | 27.1751 | 78.0421 | Dharmapuri, Forest Colony, Tajganj, Agra, UP 282001 | 4.7 |

### 7.3 Sample Addresses for Geocoding (20 entries)
| Address | Lat | Lng | Place ID | Location Type |
|---------|-----|-----|----------|--------------|
| 1600 Amphitheatre Parkway, Mountain View, CA | 37.4220 | -122.0841 | ChIJaXQRs6lZwokRY6EFpJnhNNE | ROOFTOP |
| 1 Infinite Loop, Cupertino, CA 95014 | 37.3318 | -122.0294 | ChIJKcWZ5gBNrJQRDSfIUbRbMlE | ROOFTOP |
| 350 5th Ave, New York, NY 10118 | 40.7484 | -73.9857 | ChIJd8BlQ2BZwokRAFUEcm_qrcA | ROOFTOP |
| 10 Downing Street, London SW1A 2AA | 51.5034 | -0.1275 | ChIJw4I7NmkFdkgRbyR8Vgl9vUY | ROOFTOP |
| 221B Baker Street, London NW1 6XE | 51.5238 | -0.1580 | ChIJhXJ4lGsFdkgRmC8WKANMXpI | ROOFTOP |
| 1 Rue de Rivoli, 75001 Paris | 48.8592 | 2.3417 | ChIJLbM-VGBu5kcRWY2tsXPBuek | ROOFTOP |
| Potsdamer Platz 1, 10785 Berlin | 52.5095 | 13.3763 | ChIJhRdbh9VRqEcRjVXQmS6w6cA | ROOFTOP |
| Via della Conciliazione 44, 00193 Roma | 41.9029 | 12.4570 | ChIJT38TsyliLRMRehDs94p1E7M | ROOFTOP |
| 1 Harbour St, Sydney NSW 2000 | -33.8560 | 151.2123 | ChIJi4lZ_lauEmsRfbNYW8dyS6Q | ROOFTOP |
| 1251 Avenue of the Americas, New York, NY 10020 | 40.7580 | -73.9810 | ChIJial_Jl9ZwokRN9YV8f8F_z0 | ROOFTOP |
| 1-1-2 Oshiage, Sumida City, Tokyo 131-8634 | 35.7101 | 139.8107 | ChIJd8SXfGGdGGARihV4W1a8ByU | ROOFTOP |
| 233 S Wacker Dr, Chicago, IL 60606 | 41.8789 | -87.6359 | ChIJmXALu0wsDogRwVTuWtW9IOI | ROOFTOP |
| 1 Market St, San Francisco, CA 94105 | 37.7937 | -122.3965 | ChIJx6oRPOF_j4AR4z25_VnKJEA | ROOFTOP |
| 1100 Congress Ave, Austin, TX 78701 | 30.2747 | -97.7413 | ChIJLw1pScOrRIYRfR0i3lTlDUI | ROOFTOP |
| 4 Pennsylvania Plaza, New York, NY 10001 | 40.7505 | -73.9967 | ChIJI1rZ8hZYwokRv3UJ2VNG-hY | ROOFTOP |
| 3200 Point Dr, Marina del Rey, CA 90292 | 33.9800 | -118.4459 | ChIJl2kMEQe-woARBvMQOBTchYI | ROOFTOP |
| Praca dos Tres Poderes, Brasilia | -15.8002 | -47.8623 | ChIJi3L8Z4G6WpQR_B0rLbjq9WY | ROOFTOP |
| 1 Raffles Place, Singapore 048616 | 1.2840 | 103.8508 | ChIJU1LyIYYT2jERjL6kPCnPXAE | ROOFTOP |
| Corniche Rd, Abu Dhabi | 24.4820 | 54.3586 | ChIJ3Wly9rMvXz4RkAI4wFysbFc | APPROXIMATE |
| 86-60 Queens Blvd, Queens, NY 11373 | 40.7370 | -73.8610 | ChIJ-zxzqMxhwokR-KBIQxkqbt0 | ROOFTOP |

### 7.4 IANA Time Zone IDs (for Time Zone API)
| Zone ID | UTC Offset (std) | DST Offset | Countries |
|---------|-----------------|-----------|-----------|
| `America/New_York` | -300 min | +60 min | US (East) |
| `America/Chicago` | -360 min | +60 min | US (Central) |
| `America/Denver` | -420 min | +60 min | US (Mountain) |
| `America/Los_Angeles` | -480 min | +60 min | US (Pacific) |
| `America/Anchorage` | -540 min | +60 min | US (Alaska) |
| `Pacific/Honolulu` | -600 min | 0 min | US (Hawaii) |
| `America/Toronto` | -300 min | +60 min | Canada (Eastern) |
| `America/Vancouver` | -480 min | +60 min | Canada (Pacific) |
| `America/Sao_Paulo` | -180 min | +60 min | Brazil |
| `Europe/London` | 0 min | +60 min | UK |
| `Europe/Paris` | +60 min | +60 min | France, Germany, Italy, Spain |
| `Europe/Helsinki` | +120 min | +60 min | Finland, Estonia |
| `Europe/Moscow` | +180 min | 0 min | Russia (Moscow) |
| `Asia/Dubai` | +240 min | 0 min | UAE |
| `Asia/Kolkata` | +330 min | 0 min | India |
| `Asia/Bangkok` | +420 min | 0 min | Thailand, Vietnam |
| `Asia/Shanghai` | +480 min | 0 min | China, Singapore |
| `Asia/Tokyo` | +540 min | 0 min | Japan, Korea |
| `Asia/Seoul` | +540 min | 0 min | South Korea |
| `Australia/Sydney` | +600 min | +60 min | Australia (Eastern) |
| `Pacific/Auckland` | +720 min | +60 min | New Zealand |
| `America/Mexico_City` | -360 min | +60 min | Mexico |
| `Africa/Cairo` | +120 min | +60 min | Egypt |
| `Africa/Johannesburg` | +120 min | 0 min | South Africa |

### 7.5 Sample Route Distances (for Route Computation)
| Origin | Destination | Distance (km) | Duration (min) | Mode |
|--------|------------|---------------|---------------|------|
| San Francisco, CA | Los Angeles, CA | 559 | 320 | DRIVE |
| San Francisco, CA | Los Angeles, CA | 559 | 350 | DRIVE + traffic |
| New York, NY | Boston, MA | 306 | 200 | DRIVE |
| New York, NY | Washington, DC | 362 | 240 | DRIVE |
| London, UK | Paris, France | 454 | 390 | DRIVE |
| Paris, France | Berlin, Germany | 1050 | 600 | DRIVE |
| Tokyo, Japan | Osaka, Japan | 510 | 360 | DRIVE |
| San Francisco, CA | Mountain View, CA | 62 | 50 | DRIVE |
| San Francisco, CA | Mountain View, CA | 62 | 60 | DRIVE + traffic |
| San Francisco, CA | Mountain View, CA | 62 | 280 | TRANSIT |
| San Francisco, CA | Mountain View, CA | 60 | 240 | BICYCLE |
| Sydney, Australia | Bondi Beach | 7 | 20 | DRIVE |
| New York, NY | Times Square | 0.5 | 5 | WALK |
| Paris, France | Versailles | 20 | 35 | DRIVE |

### 7.6 Sample Elevation Values
| Location | Lat | Lng | Elevation (m) |
|----------|-----|-----|---------------|
| Death Valley, CA | 36.5323 | -116.9325 | -86 |
| New Orleans, LA | 29.9511 | -90.0715 | 2 |
| Amsterdam, Netherlands | 52.3676 | 4.9041 | 5 |
| London, UK | 51.5074 | -0.1278 | 11 |
| New York, NY | 40.7128 | -74.0060 | 10 |
| San Francisco, CA | 37.7749 | -122.4194 | 16 |
| Denver, CO | 39.7392 | -104.9903 | 1609 |
| Mount Whitney, CA | 36.5785 | -118.2920 | 4421 |
| Denver, CO | 39.7392 | -104.9903 | 1609 |
| Mexico City, Mexico | 19.4326 | -99.1332 | 2240 |
| La Paz, Bolivia | -16.5000 | -68.1500 | 3640 |
| Lhasa, Tibet | 29.6500 | 91.1000 | 3650 |
| Mount Everest | 27.9881 | 86.9250 | 8848 |
| Dead Sea, Israel | 31.5000 | 35.5000 | -430 |
| Tokyo, Japan | 35.6762 | 139.6503 | 40 |
| Sydney, Australia | -33.8688 | 151.2093 | 31 |
| Quito, Ecuador | -0.1807 | -78.4678 | 2850 |
| Kathmandu, Nepal | 27.7172 | 85.3240 | 1400 |
| Mariana Trench | 11.3500 | 142.2000 | -10924 |
| Lake Tahoe, CA | 39.0968 | -120.0324 | 1897 |

---

### References

1. **Google Maps Platform Documentation** — [developers.google.com/maps/documentation](https://developers.google.com/maps/documentation) — Primary source for all API behavior, parameters, and schemas.
2. **Geocoding API OpenAPI Specification** — [github.com/api-evangelist/google-maps](https://raw.githubusercontent.com/api-evangelist/google-maps/main/openapi/google-maps-geocoding-api.yml) — Forward/reverse geocoding request/response schemas, status codes, address components.
3. **Places API (New) OpenAPI Specification** — [github.com/api-evangelist/google-maps](https://raw.githubusercontent.com/api-evangelist/google-maps/main/openapi/google-maps-places-api.yml) — Place, Review, Photo, Search, Autocomplete schemas (200+ place types, field masking, location biasing).
4. **Routes API Overview** — [developers.google.com/maps/documentation/routes/overview](https://developers.google.com/maps/documentation/routes/overview) — ComputeRoutes method, travel modes, waypoints, field masks, traffic-aware routing.
5. **Elevation API Overview** — [developers.google.com/maps/documentation/elevation/overview](https://developers.google.com/maps/documentation/elevation/overview) — Positional and path-based elevation requests, max 512 coordinates.
6. **Time Zone API Overview** — [developers.google.com/maps/documentation/timezone/overview](https://developers.google.com/maps/documentation/timezone/overview) — Location + timestamp → timezone ID, UTC offset, DST offset.
7. **Place Details (New)** — [developers.google.com/maps/documentation/places/web-service/place-details](https://developers.google.com/maps/documentation/places/web-service/place-details) — Field masking required, full Place object schema.
8. **Text Search (New)** — [developers.google.com/maps/documentation/places/web-service/text-search](https://developers.google.com/maps/documentation/places/web-service/text-search) — Text query, location bias, location restriction, price filters, open-now filter.
9. **Nearby Search (New)** — [developers.google.com/maps/documentation/places/web-service/nearby-search](https://developers.google.com/maps/documentation/places/web-service/nearby-search) — Circle-based location restriction, type filtering, rank preference.