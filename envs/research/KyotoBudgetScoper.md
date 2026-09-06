# 1. Direction

**KyotoBudgetScoper** — a research/scoping environment where Kevin, a US graduate student funding a post-sprint reward trip on student-loan-stretched money, researches a budget-friendly Kyoto itinerary: tea-ceremony workshop options within his price range (Viator Partner API `/products/search` + GetYourGuide `/tours`), capsule-hostel cost listings (Booking.com Demand API `/accommodations/search`), and a YNAB-style daily budget tracker that enforces his spending limits. This fills the gap that the travel domain only has **YborCityExcursionPlanner** (US domestic, same-day, parking/directions/dining) — nothing for international budget trip planning with activities + accommodation + personal-budget enforcement.

# 2. Overview

Kevin finished a coding sprint and wants to scope a one-week Kyoto trip as a reward. The environment composites **four real, publicly documented APIs** behind one persona:

- **Viator Partner API v2 (Basic Access)** — `POST /products/search`, `POST /search/freetext`, `GET /products/{product-code}`, `GET /availability/schedules/{product-code}`, `POST /exchange-rates`, `GET /destinations` (base URL `https://api.viator.com/partner`, auth `exp-api-key`, version header `Accept: application/json;version=2.0`) — the activities marketplace where Kevin filters Kyoto tea-ceremony products by his price range (source: [docs.viator.com/partner-api/technical/](https://docs.viator.com/partner-api/technical/), live-verified surface pinned in [chrischall/viator-mcp docs](https://github.com/chrischall/viator-mcp/blob/master/docs/VIATOR-API.md), plus [Viator Partner Resource Center — new product search](https://partnerresources.viator.com/travel-commerce/affiliate/search-api/)).
- **GetYourGuide Partner API** — `GET /1/tours`, `GET /1/tours/{tour_id}` with the `{_metadata, data}` envelope (base `https://api.getyourguide.com`, header `X-ACCESS-TOKEN`, required `currency` + `cnt_language` query params) — a second OTA listing the same workshops at different prices (source: [github.com/getyourguide/partner-api-spec](https://github.com/getyourguide/partner-api-spec) wiki *Getting-started* / *Making-a-booking*).
- **Booking.com Demand API v3.1/3.2** — `POST /accommodations/search` (plus `/accommodations/details`), returning the cheapest available product per accommodation, with per-night price filters (source: [developers.booking.com/demand/docs](https://developers.booking.com/demand/docs/open-api/demand-api/accommodations/accommodations/search), [v3.2 accommodation quick guide](https://developers.booking.com/demand/docs/accommodations/v3.2/accommodation-quick-guide), [accommodation pricing guide](https://developers.booking.com/demand/docs/accommodations/prices-accommodations)).
- **YNAB API v1 (current docs)** — `/plans`, `/plans/{plan_id}/months/{month}`, `/plans/{plan_id}/categories`, `/plans/{plan_id}/transactions`, `/plans/{plan_id}/scheduled_transactions`; the budget tracker holds Kevin's "Kyoto Trip" category group, funds it from ready-to-assign, and refuses over-assignment so his student-loan spending limit is never breached (source: [api.ynab.com](https://api.ynab.com), current endpoint reference).

Core resources and their relationships: **Destination** (Kyoto) anchors **Activities** (Viator products and GYG tours) and **Accommodations** (Booking.com capsule hotels); **Traveler** (Kevin) owns a **Plan** (YNAB) whose **CategoryGroup "Kyoto Trip"** holds **Categories** with `budgeted`/`activity`/`balance`; **Transactions** record the costs of chosen activities/hostels against those categories; the deterministic advisory **`plan_kyoto_budget_brief`** ties the research surfaces to the budget and returns a green/yellow/red student-loan-safe verdict.

# 3. Entities

## 3.1 Traveler
Persona anchor (environment-authored, analogous to `Customer` in SmartHomeShoppingSetup).
| field | type | constraints/default | description |
|---|---|---|---|
| `traveler_id` | string | required, unique | e.g. `kevin-01`. |
| `name` | string | default `Kevin` | Display name. |
| `occupation` | string | default `Graduate student (teaching assistant)` | Frames the budget persona. |
| `home_currency` | string | default `USD` | Currency for all display and YNAB amounts. |
| `trip_start` | string | `YYYY-MM-DD`, default `2026-06-08` | Fixed trip window (low-season June, budget-friendly). |
| `trip_end` | string | `YYYY-MM-DD`, default `2026-06-14` | Checkout date; `nights = trip_end - trip_start` = 6. |
| `daily_allowance_target` | float | default 50.00 | Reference target for the advisory; overridden by category balances. |

## 3.2 Destination
Reproduces `GET /destinations` taxonomy records for Kyoto (source: Viator technical docs; Kyoto's `d332-` URL prefix on [viator.com/tours/Kyoto/.../d332-118796P4](https://www.viator.com/tours/Kyoto/Tea-ceremony-experience-in-antique-kimonos-in-English/d332-118796P4); GYG Kyoto location id `96826` from [getyourguide.com/kyoto-l96826/](https://www.getyourguide.com/kyoto-l96826/kyoto-tea-ceremony-ju-an-at-jotokuji-temple-t186627/)).
| field | type | constraints/default | description |
|---|---|---|---|
| `destination_id` | integer | required; seeded `332` | Viator destination id for Kyoto (from the `d332-` URL segment). |
| `name` | string | `Kyoto` | Destination name. |
| `type` | string | `CITY` | Viator taxonomy type. |
| `parent_destination_id` | integer | seeded `298` | Kinki/Osaka region parent. |
| `lookup_id` | string | seeded `KIX` | Viator lookup code. |
| `destination_url` | string | `https://www.viator.com/Kyoto/d332-ttd` | Affiliate URL (use verbatim). |
| `default_currency_code` | string | `JPY` | Supplier-side currency. |
| `time_zone` | string | `Asia/Tokyo` | Local timezone. |
| `iata_codes` | list | `["KIX","ITM"]` | Nearby airports. |
| `languages` | list | `["ja","en"]` | Taxonomy languages. |
| `center` | dict | `{latitude: 35.0116, longitude: 135.7681}` | Coordinates. |
| `gyg_location_id` | integer | seeded `96826` | GetYourGuide location id for Kyoto. |

## 3.3 ViatorActivity (Viator ProductSummary + product detail)
Fields trace to the `POST /products/search` ProductSummary and `GET /products/{product-code}` detail (source: Viator technical docs).
| field | type | constraints/default | description |
|---|---|---|---|
| `product_code` | string | required, e.g. `293458P17`, `118796P4` | Viator product code. |
| `title` | string | required | Product title. |
| `description` | string | | Short/description text. |
| `images` | list | | `[{imageSource, caption, isCover, variants[{height,width,url}]}]`. |
| `reviews` | dict | | `{sources[], totalReviews, combinedAverageRating}`. |
| `duration` | dict | | `{fixedDurationInMinutes: int}` or range. |
| `confirmation_type` | string | `INSTANT` | Confirmation type. |
| `itinerary_type` | string | | e.g. `SMALL_GROUP`. |
| `pricing` | dict | | `{summary: {fromPrice, fromPriceBeforeDiscount}, currency}`. |
| `product_url` | string | | Affiliate URL (use verbatim). |
| `destinations` | list | | `[{ref, primary}]` — ref `332` primary for Kyoto. |
| `tags` | list | int[] | Tag ids (resolve via tags table). |
| `flags` | list | string[] | e.g. `FREE_CANCELLATION`, `LIKELY_TO_SELL_OUT`. |
| `inclusions`/`exclusions`/`additional_info` | list | detail only | Detail fields (kimono rental, wagashi, etc.). |
| `cancellation_policy` | dict | detail only | Free cancellation rules text. |
| `supplier` | dict | detail only | Supplier record. |
| `product_options` | list | detail only | Options (e.g., kimono add-on). |
| `status` | string | `ACTIVE` | Polymorphic product status. |

## 3.4 GetYourGuideTour (Tour + tour_options)
Fields trace to `GET /1/tours` and `GET /1/tours/{tour_id}` (source: GYG partner-api-spec wiki).
| field | type | constraints/default | description |
|---|---|---|---|
| `tour_id` | integer | required, e.g. `186627` | GYG tour id. |
| `title` | string | required | Tour title. |
| `abstract` | string | | Short description. |
| `bestseller` | boolean | | Bestseller flag. |
| `certified` | boolean | | Certified flag. |
| `overall_rating` | float | 0–5, e.g. 4.9 | Rating. |
| `number_of_ratings` | integer | | Rating count. |
| `pictures` | list | | `[{id, url, ssl_url, verified}]`. |
| `coordinates` | dict | | `{lat, long}`. |
| `price` | dict | | `{values: {amount: number}, description}` — amount in request `currency`. |
| `categories` | list | | `[{category_id, name}]`. |
| `locations` | list | | `[{location_id, type, name, english_name, country, coordinates}]`. |
| `url` | string | | GYG marketplace URL with partner attribution. |
| `durations` | list | | `[{duration, unit}]`. |
| `tour_options` | list | detail only | `[{option_id, title, description, meeting_point, duration, duration_unit, cond_language, questions, coordinates, price, free_sale}]`. |

## 3.5 AvailabilitySchedule (Viator)
Reproduces `GET /availability/schedules/{product-code}`; prices are in the **supplier currency (JPY)** and must be converted via `get_exchange_rate` (source: Viator technical docs).
| field | type | constraints/default | description |
|---|---|---|---|
| `product_code` | string | | The queried product. |
| `currency` | string | `JPY` | Supplier currency. |
| `bookable_items` | list | | `[{productOptionCode, seasons: [{startDate, endDate?, pricingRecords: [{daysOfWeek[], timedEntries[{startTime, unavailableDates[{date,reason}]}], pricingDetails[{pricingPackageType, minTravelers, ageBand, price{original{recommendedRetailPrice, partnerNetPrice, bookingFee, partnerTotalPrice}, special?}}]}]}]}]`. |
| `summary` | dict | | `{fromPrice}`. |
| `extra_charges_summary` | dict | optional | Extra charges. |

## 3.6 Accommodation (Booking.com search result + details)
Fields trace to `POST /accommodations/search` and `/accommodations/details` response shapes (source: Booking.com v3.2 quick guide and pricing guide).
| field | type | constraints/default | description |
|---|---|---|---|
| `id` | integer | required | Booking.com accommodation id (sandbox-style). |
| `name` | dict | | Localized name, e.g. `{"en-gb": "The Millennials Kyoto"}`. |
| `accommodation_type` | string | `capsule_hotel` for the seeded set | Booking.com type (canonical ids come from `/accommodations/constants`). |
| `currency` | dict | v3.2: `{accommodation, booker}` | Two-currency display. |
| `price` | dict | | `{book, total}` (search) — cheapest product per accommodation. |
| `products` | list | | `[{id, bundle, deal{discount_percentage, public_price, tags[]}, maximum_occupancy{adults, children, total}, number_available, policies{cancellation{free_cancellation_until, type}, ...}, price{base, book, extra_charges{conditional[], excluded[], included[]}, total}}]`. |
| `deep_link_url` | string | | `booking://hotel/{id}?...` or https redirect URL. |
| `checkin_checkout_times` | dict | details | `{checkin_from, checkin_to, checkout_from, checkout_to}`. |
| `location` | dict | details | `{address{en-gb}, city, coordinates, distance_from_center}`. |
| `review_score` | dict | details | `{review_score, review_count, review_score_word}`. |
| `accommodation_tax_note` | string | seeded | "An accommodation tax per person, per night is not included in the price and must be paid at the property" (Booking.com listing note for Kyoto capsule hotels). |

## 3.7 Plan (YNAB budget; current API calls it a *plan*)
Reproduces `GET /plans/{plan_id}` / `GET /plans` (source: [api.ynab.com](https://api.ynab.com) current docs; historically "budgets").
| field | type | constraints/default | description |
|---|---|---|---|
| `id` | string | UUID; also accepts `last-used`/`default` selectors | Plan id. |
| `name` | string | `Kevin's Budget` | Plan name. |
| `last_modified_on` | string | ISO8601 | Last change time. |
| `first_month` | string | `YYYY-MM-01` | Earliest budget month. |
| `last_month` | string | `YYYY-MM-01` | Latest budget month. |
| `date_format` | dict | `{format: "MM/DD/YYYY"}` | Date setting. |
| `currency_format` | dict | `{iso_code: "USD", decimal_digits: 2, decimal_separator: ".", symbol_first: true, group_separator: ",", currency_symbol: "$", display_symbol: true}` | Currency setting. |
| `accounts` | list | | Account[] (included when `include_accounts=true` or on detail). |
| `payees` | list | | Payee[]. |
| `category_groups` | list | | CategoryGroup[]. |
| `months` | list | | BudgetMonth[]. |
| `transactions` | list | | Transaction[]. |
| `scheduled_transactions` | list | | ScheduledTransaction[]. |
| `server_knowledge` | integer | | Delta cursor; increments on every change. |

## 3.8 Account (YNAB)
| field | type | constraints/default | description |
|---|---|---|---|
| `id` | string | UUID | Account id. |
| `name` | string | e.g. `Student Checking`, `Savings`, `Federal Student Loans` | Account name. |
| `type` | string | `checking`/`savings`/`other`/`creditCard` | Account type; the loan is `other` and `on_budget=false`. |
| `on_budget` | boolean | | Budget accounts vs. tracking. |
| `closed` | boolean | default false | Closed flag. |
| `note` | string/null | | Optional note. |
| `balance` | integer | milliunits | Current balance (e.g. `152350` = $152.35). |
| `cleared_balance`/`uncleared_balance` | integer | milliunits | Cleared/uncleared balances. |
| `transfer_payee_id` | string/null | | Payee used for transfers. |
| `debt_original_balance` | integer/null | milliunits | Loan: e.g. `-18500000` ($18,500). |
| `debt_interest_rates` | float/null | | Loan APR, e.g. `4.99`. |
| `debt_minimum_payments` | integer/null | milliunits | Monthly minimum, e.g. `25000` ($250). |
| `deleted` | boolean | | Deleted flag. |

## 3.9 CategoryGroup (YNAB)
| field | type | constraints/default | description |
|---|---|---|---|
| `id` | string | UUID | Group id. |
| `name` | string | e.g. `Inflow: Ready to Assign`, `Fixed Costs`, `Kyoto Trip` | Group name. |
| `hidden` | boolean | | Hidden flag. |
| `internal` | boolean | | True for the inflow group. |
| `deleted` | boolean | | Deleted flag. |
| `categories` | list | | Category[] (on `GET /categories`). |

## 3.10 Category (YNAB)
The core spending-limit object (source: YNAB docs — `budgeted`, `activity`, `balance`, `goal_type`, goal fields).
| field | type | constraints/default | description |
|---|---|---|---|
| `id` | string | UUID | Category id. |
| `category_group_id` | string | UUID | Parent group. |
| `category_group_name` | string | | Denormalized group name. |
| `name` | string | e.g. `Tea Ceremony Workshops` | Category name. |
| `hidden`/`internal` | boolean | | Flags. |
| `original_category_group_id` | string/null | | Set when hidden. |
| `note` | string/null | | Optional note. |
| `budgeted` | integer | milliunits | Amount assigned for the current month. |
| `activity` | integer | milliunits | Net spending this month (negative for spending). |
| `balance` | integer | milliunits | Available = `budgeted + activity` (+ carryover). |
| `goal_type` | string/null | `TBD` (Target Category Balance by Date) for trip categories | Goal type enum. |
| `goal_target` | integer/null | milliunits | Goal target, e.g. `80000` ($800 trip group). |
| `goal_target_month` | string/null | `2026-06-01` | Completion month. |
| `goal_under_funded` | integer/null | milliunits | Amount still needed to be on track. |
| `balance_formatted`/`budgeted_formatted`/`activity_formatted` | string | e.g. `$300.00` | Display strings. |
| `deleted` | boolean | | Deleted flag. |

## 3.11 BudgetMonth (YNAB)
Reproduces `GET /plans/{plan_id}/months/{month}` (source: YNAB docs).
| field | type | constraints/default | description |
|---|---|---|---|
| `month` | string | `YYYY-MM-01` or `current` | Budget month. |
| `note` | string/null | | Month note. |
| `income` | integer | milliunits | Inflow to Ready to Assign. |
| `budgeted` | integer | milliunits | Total assigned. |
| `activity` | integer | milliunits | Total spending (excluding inflow). |
| `to_be_budgeted` | integer | milliunits | Ready-to-assign remaining; **must never go negative**. |
| `age_of_money` | integer/null | | Age of Money. |
| `categories` | list | | Category[] with month-specific amounts. |
| `income_formatted`/`budgeted_formatted`/`activity_formatted`/`to_be_budgeted_formatted` | string | | Display strings. |
| `deleted` | boolean | | Deleted flag. |

## 3.12 Transaction (YNAB)
Reproduces `GET /plans/{plan_id}/transactions` and `POST /plans/{plan_id}/transactions` (source: YNAB docs).
| field | type | constraints/default | description |
|---|---|---|---|
| `id` | string | UUID | Transaction id. |
| `date` | string | `YYYY-MM-DD` | Transaction date (future dates not permitted except scheduled). |
| `amount` | integer | milliunits; **negative for spending** | e.g. `-28000` = -$28.00 tea ceremony. |
| `memo` | string/null | | Memo. |
| `cleared` | string | `cleared`/`uncleared`/`reconciled` | Cleared status. |
| `approved` | boolean | | Approval flag. |
| `flag_color` | string/null | e.g. `red` | Flag. |
| `account_id` | string | UUID | Account. |
| `payee_id`/`payee_name` | string | | Payee (name resolves/creates payees). |
| `category_id`/`category_name` | string | | Category; `null` + `subtransactions` for splits. |
| `import_id` | string/null | format `YNAB:{milliunit_amount}:{iso_date}:{occurrence}` | Import dedupe key. |
| `account_name` | string | | Denormalized. |
| `subtransactions` | list | | Split legs. |

## 3.13 Payee (YNAB)
| field | type | constraints/default | description |
|---|---|---|---|
| `id` | string | UUID | Payee id. |
| `name` | string | e.g. `Viator`, `GetYourGuide`, `Nine Hours Kyoto`, `Federal Student Loans` | Payee name. |
| `transfer_account_id` | string/null | | Set for transfer payees. |
| `deleted` | boolean | | Deleted flag. |

## 3.14 ScheduledTransaction (YNAB)
| field | type | constraints/default | description |
|---|---|---|---|
| `id` | string | UUID | Id. |
| `date_first`/`date_next` | string | `YYYY-MM-DD` | First/next occurrence. |
| `frequency` | string | e.g. `monthly` | Frequency enum. |
| `amount` | integer | milliunits | e.g. `-25000` student loan payment. |
| `memo`/`flag_color` | string | | Memo/flag. |
| `account_id`/`payee_id`/`category_id` | string | | References. |
| `payee_name`/`category_name`/`account_name` | string | | Denormalized. |
| `subtransactions` | list | | Split legs. |

## 3.15 ExchangeRate (Viator)
Reproduces `POST /exchange-rates` (source: Viator technical docs).
| field | type | constraints/default | description |
|---|---|---|---|
| `source_currency` | string | `USD` | Source. |
| `target_currency` | string | `JPY` | Target. |
| `rate` | float | seeded `156.0` | Units of target per 1 source (mid-2025 through 2026 USD/JPY has traded ≈153–163; see [wise.com history](https://wise.com/us/currency-converter/usd-to-jpy-rate/history), [x-rates.com](https://www.x-rates.com/average/?from=USD&to=JPY&amount=1&year=2025)). |
| `last_updated` | string | ISO8601 | Rate timestamp. |
| `expiry` | string | ISO8601 (~daily) | Cache-until; clients must re-request after expiry. |

# 4. Tools

All tools are named snake_case, follow the environment's refusal pattern (`{error: {code, message}}` or the API's native error shape), and never mutate state on refusal.

## Viator surface (base `https://api.viator.com/partner`, headers `exp-api-key`, `Accept: application/json;version=2.0`, `Accept-Language: en`)

### 4.1 `get_destination`
Reproduces `GET /destinations` filtered to Kyoto (332). Params: none. Behavior: returns the Destination taxonomy record plus `gyg_location_id`. Errors: none for the seeded destination; unknown lookup → `{code: 404}`.

### 4.2 `search_activities`
Reproduces `POST /products/search` (source: Viator technical docs; request/response pinned from the live-verified doc).
Params:
- `destination` (string, default `"332"`) — Viator destination id.
- `tags` (list[int]) — product tag ids (from tags table).
- `flags` (list[string]) — from `FREE_CANCELLATION`, `LIKELY_TO_SELL_OUT`, `PRIVATE_TOUR`, `NEW_ON_VIATOR`, `SKIP_THE_LINE`.
- `lowest_price` / `highest_price` (float) — inclusive price range in `currency`; this is how Kevin enforces "within my price range".
- `start_date` / `end_date` (`YYYY-MM-DD`) — activity window (must fall inside the trip window).
- `currency` (string, default `USD`).
- `sorting` (dict) — `{sort: DEFAULT|PRICE|TRAVELER_RATING|ITINERARY_DURATION|DATE_ADDED, order: ASCENDING|DESCENDING}`.
- `pagination` (dict) — `{start: int (1-based), count: int}`; count > 50 silently clamps to 50.

Behavior: returns `{products: [ViatorActivity...], totalCount}`. Errors (400): unknown sort → `{code: 400, message: "Unknown search sorting field"}`; unknown destination/flag; no auth → 401 `{code: 401, message: "Invalid API Key"}`. Read-only.

### 4.3 `search_freetext`
Reproduces `POST /search/freetext` for keyword search ("tea ceremony").
Params: `search_term` (required), `search_types` (default `["PRODUCTS"]`), `currency` (default USD), `product_filtering` (dict: `{destination, dateRange{from,to}, price{from,to}, rating{from,to}, durationInMinutes{from,to}, tags[], flags[]}`), `product_sorting` (dict), `pagination` `{start, count}` (count=50 accepted).
Behavior: returns per-type blocks `{products: {totalCount, results: [ViatorActivity...]}}`. Read-only.

### 4.4 `get_activity`
Reproduces `GET /products/{product-code}`. Params: `product_code` (required), `campaign_value` (optional). Behavior: full ViatorActivity detail incl. `inclusions`, `exclusions`, `cancellation_policy`, `supplier`, `product_options`, `reviews`. Errors: unknown code → 404. Read-only.

### 4.5 `get_activity_schedule`
Reproduces `GET /availability/schedules/{product-code}`. Params: `product_code` (required). Behavior: returns AvailabilitySchedule with **JPY** pricing (supplier currency); timed entries and `unavailableDates` show which start times are open on trip days. Errors: unknown product → 404. Read-only.

### 4.6 `get_exchange_rate`
Reproduces `POST /exchange-rates`. Params: `source_currencies` (default `["USD"]`), `target_currencies` (default `["JPY"]`). Behavior: returns `{rates: [{sourceCurrency, targetCurrency, rate, lastUpdated, expiry}]}`; values are cached in-environment until `expiry` (daily). Read-only.

## GetYourGuide surface (base `https://api.getyourguide.com/1`, header `X-ACCESS-TOKEN`, query `cnt_language` + `currency`)

### 4.7 `search_tours`
Reproduces `GET /tours` (source: GYG partner-api-spec wiki *Getting-started*; filters from the OpenAPI spec).
Params: `q` (default `"Kyoto tea ceremony"`), `currency` (default `USD`), `cnt_language` (default `en`), `prices` (list of 2 numbers, e.g. `[20, 50]`), `dates` (list of ISO datetimes), `ratings` (list), `categories`, `durations`, `flags`, `sortfield` (`DEFAULT|PRICE|RATING`), `sortdirection`, `limit` (default 10), `offset` (default 0).
Behavior: returns the GYG envelope `{_metadata: {descriptor, method, date, status, query, availableLanguages[], exchange: {rate, currency}, totalCount, limit, offset}, data: {tours: [GetYourGuideTour...]}}`. Read-only.

### 4.8 `get_tour`
Reproduces `GET /tours/{tour_id}?preformatted=home`. Params: `tour_id` (int), `currency`, `cnt_language`. Behavior: returns `{_metadata, data: {tours: [{...tour, tour_options: [...]}]}}` with bookable option prices and meeting points. Errors: unknown tour → 404. Read-only.

## Booking.com surface (base `https://demandapi.booking.com/3.1`, headers `Authorization: Bearer`, `X-Affiliate-Id`)

### 4.9 `search_accommodations`
Reproduces `POST /accommodations/search` (source: Booking.com Demand API search docs + v3.2 quick guide).
Params:
- `booker` (dict, required) — `{country: "us", platform: "desktop"}`.
- `checkin` / `checkout` (`YYYY-MM-DD`, required) — checkin within 500 days of today; checkout > checkin and ≤ 90 days after checkin.
- `guests` (dict, required) — `{number_of_adults: 1, number_of_rooms: 1}`.
- `city` (int) — Kyoto city id resolved internally from the seeded City reference table when the caller passes the convenience string `"Kyoto"`; the environment ships the numeric id from `/common/locations/cities`.
- `currency` (string, default `USD`).
- `accommodation_types` (list) — `["capsule_hotel"]` by default (canonical ids obtainable from `/accommodations/constants`).
- `extras` (list) — default `["products", "extra_charges"]`.
- `filters` (dict) — `{price: {minimum: float, maximum: float}}` (per-night, requires currency); also `payment`, `free_cancellation`, `review_score` filters.

Behavior: returns `{request_id, data: [Accommodation...]}` with the **cheapest available product** per accommodation, `currency {accommodation, booker}`, `price {book, total}`, `products[]` with `deal`, `policies`, and `extra_charges`. Errors: missing booker/checkin/guests → 400; price filter without currency → 400. Read-only.

### 4.10 `get_accommodation`
Reproduces `POST /accommodations/details`. Params: `accommodation_ids` (list[int], ≤ 100), `languages` (default `["en-gb"]`), `extras` (default `["review_score", "location", "facilities"]`). Behavior: full details: name, `accommodation_type`, `checkin_checkout_times`, `contacts`, `location`, `review_score`, `accommodation_tax_note`. Errors: unknown id → 404. Read-only.

## YNAB surface (base `https://api.ynab.com/v1`, header `Authorization: Bearer`; `plan_id` accepts `last-used` / `default`)

### 4.11 `get_plan`
Reproduces `GET /plans/{plan_id}` (full export). Params: `plan_id` (default `last-used`), `last_knowledge_of_server` (optional). Behavior: returns `{data: {plan: Plan, server_knowledge}, server_knowledge}` including accounts, payees, category_groups, categories, months, transactions, scheduled_transactions. Read-only.

### 4.12 `get_categories`
Reproduces `GET /plans/{plan_id}/categories`. Params: `plan_id`. Behavior: `{data: {category_groups: [{id, name, hidden, internal, deleted, categories: [Category...]}], server_knowledge}}`; amounts are for the current month. Read-only.

### 4.13 `get_month`
Reproduces `GET /plans/{plan_id}/months/{month}`. Params: `plan_id`, `month` (`YYYY-MM-01` or `current`). Behavior: `{data: {month: BudgetMonth}}` with per-category `budgeted/activity/balance`. Read-only.

### 4.14 `get_transactions`
Reproduces `GET /plans/{plan_id}/transactions`. Params: `plan_id`, `since_date`, `until_date`, `type` (`uncategorized`/`unapproved`). Behavior: `{data: {transactions: [Transaction...], server_knowledge}}`. Read-only.

### 4.15 `create_transaction`
Reproduces `POST /plans/{plan_id}/transactions` (source: YNAB docs, `SaveTransaction`).
Params: `plan_id`, `account_id` (required), `date` (`YYYY-MM-DD`, not future), `amount` (milliunits, **negative for spending**), `payee_name` (required unless payee_id), `category_id` (required), `memo`, `cleared` (default `cleared`), `approved` (default true), `flag_color`, `import_id`.
Behavior: creates the transaction, decrements the category's `balance` and month `activity`, increments `server_knowledge`, returns `{data: {transaction_ids, transaction, duplicate_import_ids, server_knowledge}}`. Errors: unknown category/account → 400/404; future date → 400. This is how Kevin logs a chosen tea ceremony or hostel against its category.

### 4.16 `update_category_budget`
Reproduces `PATCH /plans/{plan_id}/months/{month}/categories/{category_id}` (`SaveMonthCategory.budgeted`).
Params: `plan_id`, `month`, `category_id`, `budgeted` (milliunits). Behavior: sets the assigned amount for that month/category and returns `{data: {category, server_knowledge}}`. **Spending-limit rule**: if the assignment would make `to_be_budgeted < 0` for the month (i.e., Kevin tries to fund the Kyoto Trip beyond what ready-to-assign allows after his student loan payment and fixed costs), the call is refused with 400 `{error: {id, name: "Cannot budget more than available", detail: ...}}` and no state changes (YNAB's documented over-assignment refusal).

### 4.17 `get_scheduled_transactions`
Reproduces `GET /plans/{plan_id}/scheduled_transactions`. Params: `plan_id`. Behavior: `{data: {scheduled_transactions: [ScheduledTransaction...], server_knowledge}}` — surfaces Kevin's monthly student-loan payment. Read-only.

## Advisory (environment behavior, clearly labeled a suggestion — same pattern as `plan_saturday_stroll` in YborCityExcursionPlanner)

### 4.18 `plan_kyoto_budget_brief`
Params: `trip_start`/`trip_end` (default from Traveler), `selected_activity_codes` (list of Viator product codes and/or GYG tour ids), `selected_accommodation_id` (Booking id), `nights` (default 6). Behavior: computes, deterministically from the four surfaces + the YNAB plan:
- `nightly_rate_usd` = cheapest product `book` price of the selected accommodation converted at the seeded exchange rate;
- `activity_cost_usd` = fromPrice of each selected activity (converted if JPY) + GYG option price;
- `daily_allowance_usd` = `(Capsule Hostel + Daily Meals) category balances ÷ nights`;
- `projected_total_usd` = hostel nights + activities + daily allowance × nights + transport;
- verdict: `green` if projected ≤ remaining "Kyoto Trip" group balance and monthly funding plan ≤ discretionary income after the scheduled student-loan payment; `yellow` if within 10% over; `red` otherwise, with a message naming which category is over budget.

Return: `{trip_start, trip_end, nights, exchange_rate, nightly_rate, daily_allowance, per_day_table[], projected_total, available_balance, verdict, note: "suggestion"}`. Read-only.

# 5. State & Rules

## 5.1 Fixed scenario time (environment context)
- Simulated "today": **2026-05-20**. Trip window fixed: **2026-06-08 → 2026-06-14 (6 nights)**, low-season June.
- Seeded USD/JPY rate: **156.0** (within the real 2025–2026 trading range ≈153–163; see [wise.com history](https://wise.com/us/currency-converter/usd-to-jpy-rate/history), [x-rates.com 2025 average](https://www.x-rates.com/average/?from=USD&to=JPY&amount=1&year=2025)); `get_exchange_rate` expiry is daily and re-requests return the same pinned rate until expiry.

## 5.2 Kevin's spending-limit model (YNAB semantics, from api.ynab.com docs)
- All YNAB amounts are **milliunits** (amount × 1000); formatted variants (`budgeted_formatted` etc.) are returned for display.
- **Zero-based rule**: `to_be_budgeted = income − sum(budgeted)` must stay ≥ 0; `update_category_budget` that would make it negative is refused (400 "Cannot budget more than available") — this is the hard student-loan spending limit.
- **Category balance** = `budgeted + activity` for the month; `create_transaction` with a negative amount reduces `activity` and `balance`.
- **Student loan** is a tracking account (`on_budget=false`, `type=other`) with `debt_original_balance=-18500000`, `debt_interest_rates=4.99`, `debt_minimum_payments=25000`; a monthly `ScheduledTransaction` of `-25000` (frequency `monthly`, `date_next` 2026-06-01) posts on the first of each month and reduces ready-to-assign before trip funding.
- `server_knowledge` increments on every mutation (create/update/delete) and powers delta reads.
- Plan selectors: `plan_id` accepts the literal ids, `last-used`, or `default`.

## 5.3 Viator rules (from the technical docs / live-verified surface)
- Headers `exp-api-key`, `Accept: application/json;version=2.0`, `Accept-Language` (en) are required; missing version → 400.
- `POST /products/search`: destination filter must be `332` for Kyoto; `lowestPrice`/`highestPrice` are inclusive in the request currency; pagination `count` clamps to 50 (no 400); unknown `sort` → 400 "Unknown search sorting field"; sort enum `DEFAULT|PRICE|TRAVELER_RATING|ITINERARY_DURATION|DATE_ADDED`, order `ASCENDING|DESCENDING`; only `ACTIVE` products are returned; only the flags `FREE_CANCELLATION`, `LIKELY_TO_SELL_OUT`, `PRIVATE_TOUR`, `NEW_ON_VIATOR`, `SKIP_THE_LINE` are accepted.
- `GET /availability/schedules/{product-code}` prices are in the **supplier currency (JPY)** and must be converted through `get_exchange_rate`; timed entries expose `unavailableDates[{date, reason}]`.
- Affiliate `productUrl`/`destinationUrl` must be returned verbatim.

## 5.4 GetYourGuide rules (from partner-api-spec wiki)
- Every request requires `currency` and `cnt_language`; the `_metadata.exchange.rate` is the display-conversion rate.
- `prices` filter takes a two-element range in the request currency; `sortfield` ∈ `DEFAULT|PRICE|RATING`; `limit`/`offset` paginate.
- Tours are parent records; **options** are the bookable units (`GET /tours/{tour_id}` with `preformatted=home` returns `tour_options[]` with `free_sale`, `price.values.amount`). This environment is **research-only**: no booking endpoints are exposed (they are not in Basic access; the scoping exercise never books).

## 5.5 Booking.com rules (from Demand API docs)
- `checkin` within 500 days of today; `checkout` between 1 and 90 days after `checkin`.
- `booker.country` and `booker.platform` are required; `price` filter requires `currency` and is per-night inclusive.
- Default response returns the **cheapest available product** per accommodation; `products[].deal.public_price` is the discounted display price; `price.extra_charges.{included,excluded,conditional}` itemize taxes/fees, and `total = base + extra_charges` (pricing guide).
- Response `currency` is v3.2-style `{accommodation, booker}` when both are known.
- **Kyoto accommodation tax**: not included in the price and payable at the property (Booking.com listing note); Kyoto's city accommodation tax applies only to stays ≥ ¥20,000/night, so the seeded capsule hotels (≈¥3,000–11,000/night) are exempt — surfaced in `get_accommodation` as `accommodation_tax_note`.

## 5.6 Cross-surface rules
- Activity searches (`search_activities`, `search_tours`) default to windows inside the trip dates; the advisory refuses selections whose availability schedule shows `unavailableDates` on all trip days.
- The advisory only counts a hostel if `number_available > 0` for the trip nights.
- Any mutation tool leaves state unchanged on refusal (create_transaction, update_category_budget).

# 6. Reference Data

## 6.1 Kyoto tea-ceremony activities (seeded catalogue; prices as published on the cited pages, representative seed)
| code | title | duration | from_price USD | rating (reviews) | flags | source |
|---|---|---|---|---|---|---|
| GYG `186627` | Kyoto: Tea Ceremony Ju-An at Jotokuji Temple | 70 min | $28.00 | 4.9 (3,596) | FREE_CANCELLATION, LIKELY_TO_SELL_OUT | [getyourguide.com/kyoto-l96826/...t186627](https://www.getyourguide.com/kyoto-l96826/kyoto-tea-ceremony-ju-an-at-jotokuji-temple-t186627/) |
| Viator `293458P17` | Kimono Tea Ceremony Experience at Kyoto Oritsuruya, Nishiki | 120 min | $55.05 | 5.0 (40) | LIKELY_TO_SELL_OUT, FREE_CANCELLATION | [viator.com/tours/Kyoto/.../d332-293458P17](https://www.viator.com/tours/Kyoto/Kimono-Tea-Ceremony-Experience-at-Kyoto-Oritsuruya-NISHIKI/d332-293458P17) |
| Viator `118796P4` | A Unique Antique Kimono and Tea ceremony Experience in English | 90 min | $78.00 | 5.0 (75) | FREE_CANCELLATION | [viator.com/tours/Kyoto/.../d332-118796P4](https://www.viator.com/tours/Kyoto/Tea-ceremony-experience-in-antique-kimonos-in-English/d332-118796P4) |
| Veltra `191944` | Tea Ceremony in Kyoto Discover Japanese Culture (Uji classroom) | 90 min | $24.71 | 4.8 (local) | — | [veltra.com/en/asia/japan/kyoto/a/191944](https://www.veltra.com/en/asia/japan/kyoto/a/191944) |
| byFood `182` | Private Kyoto Tea Ceremony and Sweets Experience | 60 min | $77.79 | 5.0 (32) | FREE_CANCELLATION, PRIVATE_TOUR | [byfood.com/experiences/kyoto-tea-ceremony-and-sweets-experience-182](https://www.byfood.com/experiences/kyoto-tea-ceremony-and-sweets-experience-182) |
| Musement `491875` | Authentic Kyoto Tea Ceremony in Historic Machiya House | 90 min | $85.00 | — | — | [musement.com/us/kyoto/...-491875](https://www.musement.com/us/kyoto/kyoto-tea-and-kimono-ceremony-in-a-traditional-machiya-townhouse-491875/) |
| Jasumo `KOTO` | 45-Minute Japanese Tea Ceremony Experience (Tea Ceremony KOTO) | 45 min | ~$21 (¥3,335) | — | — | [jasumo.com/listing/45-minute-japanese-tea-ceremony-experience-in-kyoto](https://jasumo.com/listing/45-minute-japanese-tea-ceremony-experience-in-kyoto/) |
| Klook `93504` | Matcha Tea Ceremony Experience (Kyoto), Anko-an near Daitoku-ji | 70 min | ~$22 (¥3,500) | 5.0 (58) | — | [klook.com/en-US/activity/93504...](https://www.klook.com/en-US/activity/93504-matcha-ceremony-experience-kyoto-rental-kyoyo/) |
| Klook `120608` | Authentic Tea Ceremony by a renowned tea master (Uji) | 60 min | ~$25 (+¥1,000–2,000 tea-room fee) | 4.2 (201) | — | [klook.com/en-US/activity/120608...](https://www.klook.com/en-US/activity/120608-authentic-tea-ceremony-by-famous-tea-master-at-temple-in-kyoto/) |
| happytovisit `BB-Advisors` | Traditional Tea Ceremony Experience near Gojo Station | 60 min | $8.00 | — | — | [happytovisit.com/traditional-tea-ceremony-experience-in-kyoto](https://happytovisit.com/traditional-tea-ceremony-experience-in-kyoto/) |

## 6.2 Kyoto capsule hostels (seeded catalogue; prices from the cited sources, representative seed)
| accommodation_id | name | area | avg night (JPY) | avg night (USD @156) | rating | rooms | source |
|---|---|---|---|---|---|---|---|
| 1001 | Nine Hours Kyoto | Kyoto Station | ¥3,500 | ~$22 | 4.4 | — | [tsunagujapan.com](https://www.tsunagujapan.com/15-capsule-hotels-in-kyoto-for-under-5000-yen/), [japan-guide.com](https://www.japan-guide.com/e/e2025_capsule_hotels.html) |
| 1002 | The Millennials Kyoto | Shijo/Kawaramachi | ~¥11,000 | ~$71 avg | 4.6 | — | [booking.com capsule hotels Kyoto](https://www.booking.com/capsule-hotel/city/jp/kyoto.en-gb.html) |
| 1003 | First Cabin Kyoto Kawaramachi Sanjo | Shijo | ¥3,500 | ~$22 | 4.3 | 126 | [kyotohotelsjapan.net](https://www.kyotohotelsjapan.net/en/type/capsule-hotels-30/) |
| 1004 | First Cabin Kyoto Nijojo | Nijo | ¥3,000 | ~$19 (≈€17) | 4.2 | — | Booking/Reddit (First Cabin Nijojo ≈ ¥3,000) |
| 1005 | First Cabin Kyoto Karasuma (women-only) | Karasuma | ¥3,200 | ~$21 | 4.3 | — | [kyotohotelsjapan.net](https://www.kyotohotelsjapan.net/en/type/capsule-hotels-30/) |
| 1006 | Capsule Hotel Anshin Oyado Premier Kyoto Shijo Karasuma | Shijo Karasuma | ¥3,800–5,000 | ~$25–32 | 4.5 | 281 | [agoda.com](https://www.agoda.com/capsule-hotel-anshin-oyado-kyoto-shijo-karasuma/hotel/kyoto-jp.html), [kayak.com](https://www.kayak.com/Kyoto-Hotels-Capsule-Hotel-Anshin-Oyado-Premier-Kyoto-Shijo-Karasuma.3774988.ksp) |
| 1007 | Capsule Ryokan Kyoto | Higashiyama | ¥3,500 | ~$22 | 4.4 | — | [tripadvisor.com](https://www.tripadvisor.com/Hotels-g298564-c3-zff31-Kyoto_Kyoto_Prefecture_Kinki-Hotels.html), [thebrokebackpacker.com](https://www.thebrokebackpacker.com/best-capsule-hotels-in-kyoto-japan/) |
| 1008 | Glansit Kyoto Kawaramachi | Kawaramachi | ¥4,000 | ~$26 | 4.3 | — | [hotels-in-kyoto.com](https://www.hotels-in-kyoto.com/en/type/capsule-hotels-30/) |
| 1009 | CAPSULE HOTEL CONTINUE NijojoKita | Nijo | ~¥6,500 | $41.79 avg | 4.5 | — | [booking.com/hotel/jp/continue-nijojo-kita](https://www.booking.com/hotel/jp/continue-nijojo-kita.html) |
| 1010 | Capsule Resort Kyoto Square | Kyoto Station | ¥3,500 | ~$22 | 4.0 | — | [tripadvisor.com](https://www.tripadvisor.com/Hotels-g298564-c3-zff31-Kyoto_Kyoto_Prefecture_Kinki-Hotels.html) |
| 1011 | Comics & Capsule Hotel Comicap, Kyoto Shinkyogoku | Shinkyogoku | ¥2,800 | ~$18 | 4.2 | — | [tripadvisor.com](https://www.tripadvisor.com/Hotels-g298564-c3-zff31-Kyoto_Kyoto_Prefecture_Kinki-Hotels.html) |
| 1012 | Cabin Inn Kyoto Sanjo Kawaramachi | Sanjo | ¥3,000 | ~$19 | 4.1 | 150 | [kyotohotelsjapan.net](https://www.kyotohotelsjapan.net/en/type/capsule-hotels-30/) |
| 1013 | Utsuwa Designed Hostel | Shimogyo | ¥3,500 | ~$22 | 4.3 | — | [tripadvisor.com](https://www.tripadvisor.com/Hotels-g298564-c3-zff31-Kyoto_Kyoto_Prefecture_Kinki-Hotels.html) |
| 1014 | Centurion Cabin & Spa Kyoto Shijo | Shijo | ¥4,500 | ~$29 | 4.4 | — | [tripadvisor.com](https://www.tripadvisor.com/Hotels-g298564-c3-zff31-Kyoto_Kyoto_Prefecture_Kinki-Hotels.html) |
| 1015 | Amenity Hotel Kyoto | Higashiyama | ¥3,500 | ~$22 | 4.3 | — | [hotels-in-kyoto.com](https://www.hotels-in-kyoto.com/en/type/capsule-hotels-30/) |

## 6.3 YNAB seeded plan ("Kevin's Budget", id `6ee704d9-ee24-4c36-b1a6-cb8ccf6a216c`; USD; date format MM/DD/YYYY)
- **Accounts**: Student Checking (`on_budget=true`, balance `152350` = $152.35); Savings (`on_budget=true`, balance `2500000` = $2,500); Federal Student Loans (`on_budget=false`, `type=other`, `debt_original_balance=-18500000`, `debt_interest_rates=4.99`, `debt_minimum_payments=25000`).
- **Category groups** (seeded from the current YNAB docs shape):
  - `Inflow: Ready to Assign` (internal; month income `2200000` = $2,200 TA stipend).
  - `Fixed Costs` (hidden=false): Rent `budgeted 95000` ($950), Student Loan Payment `budgeted 25000` ($250), Utilities `budgeted 10000` ($100), Groceries `budgeted 30000` ($300).
  - `Kyoto Trip` (goal_type `TBD`, goal_target `80000` = $800, goal_target_month `2026-06-01`): Tea Ceremony Workshops `budgeted 8000` ($80, remaining $52 after one $28 deposit logged), Capsule Hostel (6 Nights) `budgeted 18000` ($180), Daily Meals (6 Days) `budgeted 30000` ($300 → $50/day), ICOCA & Local Transport `budgeted 6000` ($60), Attractions & Entrances `budgeted 10000` ($100), Souvenirs `budgeted 4000` ($40), Contingency `budgeted 4000` ($40). Group total assigned $800.
  - `Fun Money` (internal=false): `budgeted 10000` ($100).
- **Payees**: TA Stipend, Federal Student Loans, Rent, Utilities, Groceries, Viator, GetYourGuide, Nine Hours Kyoto, First Cabin Kyoto, Anshin Oyado, ICOCA Recharge, FamilyMart, 7-Eleven, Klook.
- **Scheduled transaction**: Student Loan Payment, `frequency=monthly`, `date_first=2026-05-01`, `date_next=2026-06-01`, `amount=-25000`, payee `Federal Student Loans`, category `Student Loan Payment`.
- **Months**: `2026-05-01` (current, `to_be_budgeted=45000` = $45.00) and `2026-06-01` (trip month).

# 7. Response Examples

## 7.1 `search_activities` — POST /products/search (success; shape from Viator technical docs, values seeded)
```json
{
  "products": [
    {
      "productCode": "293458P17",
      "title": "Kimono Tea Ceremony Experience at Kyoto Oritsuruya, Nishiki",
      "description": "Don a beautiful kimono and participate in a traditional tea ceremony in an elegant tea room...",
      "images": [
        { "imageSource": "SUPPLIER", "caption": "Tea ceremony at Nishiki", "isCover": true,
          "variants": [ { "height": 480, "width": 640, "url": "https://.../293458P17.jpg" } ] }
      ],
      "reviews": { "sources": ["VIATOR", "TRIPADVISOR"], "totalReviews": 40, "combinedAverageRating": 5.0 },
      "duration": { "fixedDurationInMinutes": 120 },
      "confirmationType": "INSTANT",
      "itineraryType": "SMALL_GROUP",
      "pricing": { "summary": { "fromPrice": 55.05, "fromPriceBeforeDiscount": 62.00 }, "currency": "USD" },
      "productUrl": "https://www.viator.com/tours/Kyoto/.../d332-293458P17?mcid=56757",
      "destinations": [ { "ref": "332", "primary": true } ],
      "tags": [ 21972, 29609 ],
      "flags": [ "LIKELY_TO_SELL_OUT", "FREE_CANCELLATION" ]
    }
  ],
  "totalCount": 4
}
```
Refusal (400): `{ "error": { "code": 400, "message": "Unknown search sorting field" } }` (verified live behavior).

## 7.2 `get_activity_schedule` — GET /availability/schedules/{product-code} (JPY supplier pricing)
```json
{
  "productCode": "293458P17",
  "currency": "JPY",
  "summary": { "fromPrice": 8590 },
  "bookableItems": [
    {
      "productOptionCode": "OPT1",
      "seasons": [
        {
          "startDate": "2026-04-01",
          "endDate": "2026-07-31",
          "pricingRecords": [
            {
              "daysOfWeek": [1, 2, 3, 4, 5, 6, 0],
              "timedEntries": [
                { "startTime": "10:00", "unavailableDates": [ { "date": "2026-06-10", "reason": "SOLD_OUT" } ] },
                { "startTime": "14:00", "unavailableDates": [] }
              ],
              "pricingDetails": [
                {
                  "pricingPackageType": "STANDARD",
                  "minTravelers": 1,
                  "ageBand": "ADULT",
                  "price": {
                    "original": {
                      "recommendedRetailPrice": 8590,
                      "partnerNetPrice": 7200,
                      "bookingFee": 0,
                      "partnerTotalPrice": 7200
                    },
                    "special": null
                  }
                }
              ]
            }
          ]
        }
      ]
    }
  ]
}
```

## 7.3 `get_exchange_rate` — POST /exchange-rates
```json
{
  "rates": [
    { "sourceCurrency": "USD", "targetCurrency": "JPY", "rate": 156.0,
      "lastUpdated": "2026-05-20T00:00:00Z", "expiry": "2026-05-21T00:00:00Z" }
  ]
}
```

## 7.4 `search_tours` — GET /1/tours (envelope from GYG partner-api-spec wiki, values seeded)
```json
{
  "_metadata": {
    "descriptor": "GetYourGuide AG",
    "method": "getTourByQueryAction",
    "date": "2026-05-20T12:21:43Z",
    "status": "OK",
    "query": "q=Kyoto tea ceremony&currency=USD&cnt_language=en&prices[]=20&prices[]=60",
    "availableLanguages": [ "en", "es", "fr", "de" ],
    "exchange": { "rate": 1, "currency": "USD" },
    "totalCount": 6,
    "limit": 10,
    "offset": 0
  },
  "data": {
    "tours": [
      {
        "tour_id": 186627,
        "tour_code": "deprecated",
        "cond_language": [ "en", "ja" ],
        "title": "Kyoto: Tea Ceremony Ju-An at Jotokuji Temple",
        "abstract": "Experience the genuine and traditional art of the Japanese tea ceremony at Ju-An at Jotokuji Temple...",
        "bestseller": true,
        "certified": true,
        "has_pick_up": false,
        "overall_rating": 4.9,
        "number_of_ratings": 3596,
        "pictures": [ { "id": 1, "url": "https://cdn.getyourguide.com/img/tour/186627.jpeg/[format_id].jpg", "ssl_url": "https://cdn.getyourguide.com/img/tour/186627.jpeg/[format_id].jpg", "verified": true } ],
        "coordinates": { "lat": 35.0036, "long": 135.7664 },
        "price": { "values": { "amount": 28 }, "description": "individual" },
        "categories": [ { "category_id": 27, "name": "Culture & History" } ],
        "locations": [ { "location_id": 96826, "type": "area", "name": "Kyoto", "english_name": "Kyoto", "country": "JP", "coordinates": { "lat": 35.0116, "long": 135.7681 } } ],
        "url": "https://www.getyourguide.com/kyoto-l96826/kyoto-tea-ceremony-ju-an-at-jotokuji-temple-t186627/?partner_id=8OXMHTJ&psrc=partner_api&currency=USD",
        "durations": [ { "duration": 70, "unit": "minute" } ]
      }
    ]
  }
}
```

## 7.5 `search_accommodations` — POST /accommodations/search (shape from Booking.com v3.2 quick guide, values seeded)
```json
{
  "request_id": "01k2m3js8k6rkgb09vehxcfbjy",
  "data": [
    {
      "id": 1001,
      "name": { "en-gb": "Nine Hours Kyoto" },
      "accommodation_type": "capsule_hotel",
      "currency": { "accommodation": "JPY", "booker": "USD" },
      "price": { "book": 22.4, "total": 22.4 },
      "deep_link_url": "https://www.booking.com/hotel/jp/nine-hours-kyoto.en-gb.html?aid=!AFFILIATE_ID!&checkin=2026-06-08&checkout=2026-06-14",
      "products": [
        {
          "id": "1001a_405384551_2_0_0",
          "bundle": null,
          "deal": { "discount_percentage": 3, "public_price": 23.1, "tags": ["mobile_rate"] },
          "maximum_occupancy": { "adults": 1, "children": null, "total": 1 },
          "number_available": 6,
          "policies": { "cancellation": { "free_cancellation_until": "2026-06-06T00:00:00+00:00", "type": "free_cancellation" } },
          "price": {
            "base": 21.0,
            "book": 22.4,
            "extra_charges": {
              "conditional": [],
              "excluded": [ { "charge": 0, "mode": "tax", "percentage": null, "total_amount": null, "unit_amount": null } ],
              "included": []
            },
            "total": 22.4
          }
        }
      ]
    }
  ]
}
```

## 7.6 `get_month` — GET /plans/{plan_id}/months/{month} (YNAB docs shape)
```json
{
  "data": {
    "month": {
      "month": "2026-06-01",
      "note": null,
      "income": 2200000,
      "budgeted": 1590000,
      "activity": -28000,
      "to_be_budgeted": 610000,
      "age_of_money": 42,
      "deleted": false,
      "income_formatted": "$2,200.00",
      "budgeted_formatted": "$1,590.00",
      "activity_formatted": "-$28.00",
      "to_be_budgeted_formatted": "$610.00",
      "categories": [
        {
          "id": "9f0f8c1a-...",
          "category_group_id": "kyoto-trip-group",
          "category_group_name": "Kyoto Trip",
          "name": "Tea Ceremony Workshops",
          "hidden": false,
          "internal": false,
          "budgeted": 8000,
          "activity": -28000,
          "balance": -20000,
          "budgeted_formatted": "$80.00",
          "activity_formatted": "-$28.00",
          "balance_formatted": "-$20.00"
        }
      ]
    }
  }
}
```

## 7.7 `create_transaction` — POST /plans/{plan_id}/transactions (YNAB docs shape)
Request body: `{ "transaction": { "account_id": "acc-checking", "date": "2026-06-09", "amount": -28000, "payee_name": "GetYourGuide", "category_id": "tea-ceremony-cat", "cleared": "cleared", "approved": true, "import_id": "YNAB:-28000:2026-06-09:1" } }`
```json
{
  "data": {
    "transaction_ids": [ "txn-101" ],
    "transaction": {
      "id": "txn-101",
      "date": "2026-06-09",
      "amount": -28000,
      "memo": null,
      "cleared": "cleared",
      "approved": true,
      "flag_color": null,
      "account_id": "acc-checking",
      "payee_id": "payee-gyg",
      "payee_name": "GetYourGuide",
      "category_id": "tea-ceremony-cat",
      "category_name": "Tea Ceremony Workshops",
      "account_name": "Student Checking",
      "amount_formatted": "-$28.00",
      "amount_currency": 1000,
      "subtransactions": []
    },
    "duplicate_import_ids": [],
    "server_knowledge": 203
  }
}
```

## 7.8 `update_category_budget` — PATCH /plans/{plan_id}/months/{month}/categories/{category_id}
Request body: `{ "category": { "budgeted": 50000 } }` → attempt to assign $50 to Daily Meals beyond available.
Refusal (spending-limit enforcement, YNAB error shape):
```json
{
  "error": {
    "id": "d14321e5-...",
    "name": "Cannot budget more than available",
    "detail": "Your assignment of $50.00 exceeds the $45.00 available in Ready to Assign for June 2026 after your student loan payment and fixed costs."
  }
}
```

## 7.9 `plan_kyoto_budget_brief` (advisory, environment behavior — labeled a suggestion)
```json
{
  "trip_start": "2026-06-08",
  "trip_end": "2026-06-14",
  "nights": 6,
  "exchange_rate": 156.0,
  "nightly_rate_usd": 22.4,
  "hostel_total_usd": 134.4,
  "activities": [
    { "code": "186627", "title": "Kyoto: Tea Ceremony Ju-An at Jotokuji Temple", "cost_usd": 28.0, "in_range": true }
  ],
  "daily_allowance_usd": 50.0,
  "per_day_table": [
    { "day": "2026-06-08", "hostel": 22.4, "meals": 50.0, "transport": 10.0, "activities": 0.0, "day_total": 82.4 }
  ],
  "projected_total_usd": 634.4,
  "available_balance_usd": 640.0,
  "verdict": "green",
  "note": "suggestion"
}
```