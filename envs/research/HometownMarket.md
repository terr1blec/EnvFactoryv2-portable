# Hometown Market — Northeast Nebraska (vintage small-engine mowers around Norfolk & Hoskins)

## 1. Direction
A local-marketplace environment that reproduces the real discovery-and-contact stack Steven would use in northeast Nebraska: Facebook Marketplace classified listings, BigIron-style unreserved online farm auctions, and AuctionTime/TractorHouse (Sandhills Global) outdoor-power auction lots, plus Messenger-style seller chat — all scoped to vintage small-engine mowers around Norfolk/Hoskins, including the $40 Briggs & Stratton lead. As the first environment in the catalogue, it fills the entire **local commerce / classifieds / auctions** domain.

## 2. Overview
The environment is a single JSON API surface for a local marketplace client. Its core resource is the **listing** (a Facebook Marketplace "Item for Sale" post or an auction lot), each owned by a **user** (private seller, dealer, or auction house). Listings are discoverable through Craigslist-`sapi`-style search (`search_listings`) and auction browse (`browse_auctions`); engagement flows mirror the real platforms: **watchlist** (BigIron "Watch +"), **conversations** (Messenger webhook/Send-API shapes, with the Marketplace "Is this available?" quick reply), **inspection appointments** (FB Marketplace meetup arrangement — "arrange to inspect"), and **bidding** (BigIron hard bid vs. max bid with a 5-minute soft close). All entities, parameters, and rules below trace to real, citable sources.

## 3. Entities

### 3.1 `listing`
Purpose: a sellable item — either a Facebook Marketplace post or an auction lot summary. Field shapes are taken from FB Marketplace listing fields (title, price, condition, category, location, description, photos, delivery method, meetup preference — Elementor/How-to-Sell guide; FB Help) and Craigslist search-item semantics (price `0` = free; title/location/price/date).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | required, unique | — | Internal id, e.g. `lst_1042` |
| `source` | enum | `marketplace` \| `auction` | — | Which real surface the listing mirrors |
| `title` | string | 1..200 chars | — | Listing title (FB: "clear, short, descriptive"; keywords + brand + model) |
| `description` | string | — | `""` | FB description: measurements, materials, model numbers, flaws, pickup logistics |
| `price_cents` | int | ≥ 0 | — | `0` = free (Craigslist item `[3]` semantics) |
| `condition` | enum | see Reference Data §6.3 | `Used - Good` | FB Marketplace condition options |
| `category` | string | from §6.2 | — | e.g. `Lawn & Garden > Outdoor Power Equipment` |
| `brand` | string | nullable | — | Mower/engine make (BigIron "Make" facet; e.g. `Toro`, `Briggs & Stratton`) |
| `model` | string | nullable | — | e.g. `Model 8`, `Pony 42X` |
| `year` | int | nullable | — | Manufacture year (AuctionTime `year`) |
| `engine` | object | nullable | — | `{make, model, hp, runs: bool, notes}` — vintage small-engine focus (Briggs & Stratton model stamped on shroud/head) |
| `hours` | int | nullable | — | Meter hours (AuctionTime `hours`) |
| `location` | object | required | — | `{town, county, state: "NE", zip, lat, lon, distance_miles}` |
| `seller_id` | string | FK → user | — | Seller (FB: seller profile visible to buyers) |
| `posted_at` | datetime | required | — | ISO-8601 (Craigslist `posted_at_iso`) |
| `status` | enum | `active` \| `sold` \| `removed` | `active` | FB: mark "Sold" takes it off public view |
| `image_urls` | string[] | ≤ 10 | `[]` | FB allows up to 10 photos per listing |
| `url` | string | nullable | — | Canonical listing URL (Craigslist canonical `/d/{slug}/{postingId}.html`; BigIron `/Lots/{slug}`) |
| `meetup_preference` | enum | `Public meetup` \| `Door/porch pickup` \| `On-farm` \| `Call to arrange` | `Public meetup` | FB meetup preference (police safe-exchange zones recommended) |
| `delivery_method` | enum | `Local pickup` \| `Shipping` | `Local pickup` | FB delivery option |

### 3.2 `auction_lot`
Purpose: auction-specific extension of `listing` for BigIron/AuctionTime lots. All fields verbatim from BigIron lot cards (Aug 25 2026 auction page) and AuctionTime output schema.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `listing_id` | string | FK → listing | — | Links to the base listing |
| `auction_id` | string | required | — | BigIron auction slug, e.g. `Aug_25_2026_9A` |
| `lot_id` | string | required | — | BigIron `ID#` code, e.g. `KN6051`; AuctionTime lot reference |
| `listing_provider` | string | — | — | BigIron "Listing Provider", e.g. `Sullivan Auctioneers` |
| `opening_bid_cents` | int | ≥ 0 | — | Starting bid |
| `current_bid_cents` | int | ≥ 0 | — | BigIron shows current bid with bidder state: `$23,750 (Illinois)` |
| `bid_count` | int | ≥ 0 | 0 | AuctionTime `bidCount` |
| `min_increment_cents` | int | from §6.5 ladder | — | BigIron publishes per-auction "Bidding Increments" |
| `closing_at` | datetime | required | — | AuctionTime `auctionEndDate` |
| `soft_close_minutes` | int | 3–5 | 5 | BigIron: "*Last minute bids extend item close by 5 mins*" |
| `buyer_premium_pct` | number | — | 10 | BigIron lot card: `Buyer's Premium: 10%, Max: $1,000` |
| `buyer_premium_max_cents` | int | — | 100000 | BigIron premium cap |
| `lot_state` | enum | `upcoming` \| `open` \| `sold` \| `passed` | `open` | BigIron Open/Sold tabs; AuctionTime `ListingType=Auction` vs `Auction Results` |
| `high_bidder_state` | string | nullable | — | BigIron displays bidder state next to bid |
| `ring` | int | nullable | — | BigIron "Ring 1 / Ring 2" sale order |

### 3.3 `user`
Purpose: buyer/seller identity. FB Marketplace seller info (name, location, response rate/time, member since, ratings), BigIron "Listing Provider" / registered bidder.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | required | — | e.g. `usr_steven`, `usr_mark_hoskins` |
| `name` | string | required | — | Display name |
| `town` / `county` | string | required | — | e.g. Norfolk, Madison County |
| `role` | enum | `buyer` \| `seller` \| `both` | `both` | |
| `seller_type` | enum | `Private seller` \| `Dealer` \| `Auction house` | `Private seller` | FB private vs dealer; BigIron "Listing Provider" |
| `rating` | float | 0.0–5.0 | — | FB seller ratings |
| `response_rate_pct` | int | 0–100 | — | FB "responds to messages" indicator |
| `response_time_minutes` | int | ≥ 0 | — | FB "typically responds within ~1 hour" |
| `member_since` | date | required | — | |
| `is_verified` | bool | — | false | FB profile confirmation badge |

### 3.4 `conversation`
Purpose: one thread per buyer↔listing, Messenger-flavored (webhook `messaging` array semantics).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | required | — | e.g. `conv_301` |
| `listing_id` | string | FK → listing | — | |
| `buyer_id`, `seller_id` | string | FK → user | — | |
| `created_at` | datetime | required | — | |
| `last_message_at` | datetime | nullable | — | |
| `unread_count` | int | ≥ 0 | 0 | |
| `status` | enum | `open` \| `closed` | `open` | |

### 3.5 `message`
Purpose: a message in a thread; shape mirrors Messenger webhook `message` (`mid`, `text`, `quick_reply`) and Send API.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `mid` | string | required | — | Messenger message id format `mid.<epoch_ms>:<hash>` |
| `conversation_id` | string | FK | — | |
| `sender_id` | string | FK → user | — | |
| `text` | string | 1..2000 chars | — | Messenger text limit |
| `quick_reply_payload` | string | nullable | — | FB Marketplace pre-filled "Is this available?" |
| `sent_at` | datetime | required | — | Messenger `timestamp` (ms epoch) |
| `read_at` | datetime | nullable | — | Messenger `read` watermark |

### 3.6 `inspection`
Purpose: the "arrange to inspect" appointment. FB Marketplace meetup practice (agree time + place; public/safe-exchange zones) as a structured object.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | required | — | |
| `listing_id` | string | FK | — | |
| `requester_id` (buyer), `seller_id` | string | FK | — | |
| `proposed_at` | datetime | future, ≥ now + 1h | — | Meetup time |
| `location` | string | required | — | e.g. `Norfolk PD safe exchange zone, 1310 N 5th St` |
| `notes` | string | — | `""` | "It starts? Does it smoke?" etc. |
| `status` | enum | `pending` \| `confirmed` \| `declined` \| `cancelled` \| `completed` \| `expired` | `pending` | |
| `created_at` | datetime | required | — | |

### 3.7 `watchlist_item`
Purpose: BigIron "Watch +" / FB saved listings. (`user_id`, `listing_id`, `saved_at`; unique on `user_id`+`listing_id`.)

### 3.8 `bid`
Purpose: a placed bid. BigIron distinguishes "hard bid" (bid exactly the amount) from "Max Bid" (proxy bidding up to the amount).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `id` | string | required | — | |
| `lot_id` | string | FK → auction_lot | — | |
| `bidder_id` | string | FK → user | — | |
| `amount_cents` | int | ≥ current + increment | — | |
| `is_max_bid` | bool | — | false | BigIron "Max Bid checkbox on the bid screen" |
| `placed_at` | datetime | required | — | |
| `status` | enum | `winning` \| `outbid` \| `won` \| `lost` | `winning` | |

## 4. Tools

Selected public surface: **22 tools** (≤ 30). Sources for every parameter set: Craigslist `sapi.craigslist.org/web/v8/postings/search/full` query params; AuctionTime search URLs `?ListingType=Auction&Category=1170&State=NEBRASKA`; BigIron search/Refine-by facets; Purple Wave sort `ending_soonest`; Messenger Send API; FB Marketplace filters.

### Discovery
**`search_listings(query, category, condition, min_price, max_price, brand, town, radius_miles, source, sort, page)`** — Core "find vintage mowers" use case.
- Params: `query` (keyword, e.g. `briggs`), `category`, `condition`, `min_price`/`max_price` (ints, cents; Craigslist `min_price`/`max_price`), `brand`, `town` + `radius_miles` (Craigslist `postal` + `search_distance`; BigIron zip default 50–100 mi), `source` (`marketplace|auction|all`), `sort` (`newest|price_asc|price_desc|distance|ending_soonest`; Craigslist `sort=date|priceasc|pricedsc`, Purple Wave `ending_soonest`), `page`.
- Returns: Craigslist-sapi-shaped body — `{data:{totalResultCount, items:[...], cacheTs, cacheId, areas, decode}, pagination:{next_offset, cache_id, has_more}}` with per-item normalized `{posting_id, title, price_usd, price_label, location_label, posted_at_iso, url, image_urls, current_bid, bid_count, auction_end}`.
- Errors: `scope_mismatch` (resolved area ≠ requested town — caller must pass `town`+`radius_miles`), `unknown_category_id`, `success_empty`.

**`get_listing(listing_id)`** — Full detail for one listing; for auction lots includes lot card fields (current bid, premium, closing). Returns the `listing` object + `auction_lot` when `source=auction`. Errors: `not_found`.

**`get_categories()`** — Returns the category tree (§6.2) with live counts, mirroring BigIron's "Browse Categories" / Refine-by facet list (e.g. `Lawn & Garden Equipment (21)`) and FB Marketplace category browsing.

**`list_towns(county)`** — Returns northeast Nebraska towns (§6.1) with `zip`, `county`, `distance_from_norfolk_miles` — the zip/radius lookups that ground `search_listings` (BigIron "Zip Code based" nearby search; Craigslist `postal=`).

**`browse_auctions(category, state, ends_within_hours, sort)`** — Auction-only discovery mirroring AuctionTime search (`ListingType=Auction&Category=1170&State=NEBRASKA`) and BigIron upcoming auctions. Returns lot rows with `lot_id, title, manufacturer, model, year, current_bid, bid_count, auction_end_date, location, listing_url` (AuctionTime output schema). `sort` includes `ending_soonest`.

**`get_auction_lot(lot_id)`** — Full lot detail incl. `opening_bid_cents`, `current_bid_cents`, `min_increment_cents`, `closing_at`, `soft_close_minutes`, `buyer_premium_pct`, `buyer_premium_max_cents`, `high_bidder_state`, `lot_state`, and full description/photos.

**`get_bid_history(lot_id)`** — Bid list `[{amount_cents, bidder_state, is_max_bid, placed_at, status}]` (BigIron shows bidder states next to amounts).

**`get_seller(seller_id)`** — Seller profile (`name, town, seller_type, rating, response_rate_pct, response_time_minutes, member_since, is_verified`) + "More from this seller" active listings (BigIron "More from this seller" link; FB seller listings).

### Engagement
**`save_listing(listing_id)`** / **`unsave_listing(listing_id)`** — BigIron "Watch +" toggle; FB save. Errors: `not_found`, `already_saved`.

**`get_watchlist()`** — Watched list with current prices/status (BigIron "Your Watched list"; items bid on auto-added).

### Messaging (Messenger-shaped)
**`start_conversation(listing_id, message="Is this available?")`** — Creates the one thread for (buyer, listing) and sends the first message. `message` defaults to FB Marketplace's pre-filled **"Is this available?"**; `quick_reply_payload` set accordingly. Errors: `listing_sold`, `listing_removed`, `conversation_exists` (return existing thread). Returns conversation + created message.

**`send_message(conversation_id, text)`** — Send API semantics: `POST {recipient:{id}, message:{text}}` → returns `{recipient_id, message_id}` (Messenger Send API response). Errors: `message_too_long` (>2000 chars), `conversation_closed`.

**`list_conversations()`** — Threads with `listing_id`, other-party id/name, last message preview, `unread_count`, `last_message_at`.

**`get_messages(conversation_id, after_mid)`** — Returns messages as Messenger webhook events: `{object:"page", entry:[{id, time, messaging:[{sender:{id}, recipient:{id}, timestamp, message:{mid, text, quick_reply?}}]}]}`. `after_mid` supports incremental polling.

**`mark_read(conversation_id)`** — Sets `read_at` watermark (Messenger `read` event).

### Inspections ("arrange to inspect")
**`request_inspection(listing_id, proposed_at, location, notes)`** — Books a meetup; rules in §5.3. Errors: `listing_sold`, `listing_removed`, `invalid_time` (must be future, ≥ now+1h), `pending_exists` (one pending per buyer per listing).

**`list_inspections(status)`** — Buyer's inspection calendar; `status` filter optional.

**`cancel_inspection(inspection_id)`** — Buyer cancels pending/confirmed appointment; frees the slot.

**`complete_inspection(inspection_id)`** — Buyer marks the meetup done (inspection happened, item examined). Sets status `completed`; enables the §5.3 seller-sold transition.

### Auctions
**`place_bid(lot_id, amount_cents, as_max_bid=false)`** — Hard bid vs. Max Bid (BigIron bid screen checkbox). Enforces increments (§6.5), soft-close extension (bid within 1 minute of close extends close by 5 minutes — BigIron), and returns the new lot status (`current_bid`, `bid_count`, `closing_at`, `status: winning|outbid`). Errors: `lot_closed`, `bid_too_low` (below current + increment), `not_registered` (user must be a registered bidder — BigIron).

### Harness
**`elapse_time(hours)`** — Advances the simulated clock; fires pending seller replies, inspection confirmations/declines, auction soft-closes/ends, and listing sold transitions. (Simulation machinery; the reproduced APIs themselves expose only `posted_at`/`closing_at`/`auctionEndDate` timestamps.)

**Excluded as redundant/peripheral** (real operations intentionally not exposed): FB listing creation/editing/renewal/boost and shipping checkout; Craigslist posting; BigIron seller consignment, invoicing, payment (48 h), pickup scheduling (14 days) — surfaced only as informational fields/rules; Messenger media attachments; user registration/profile editing; report/block; review submission; bidder number issuance.

## 5. State & Rules

### 5.1 Listing lifecycle
- `listing.status`: `active → sold | removed`. Marketplace sellers mark "Sold" after payment+pickup (FB). `removed` = seller deleted or Commerce-Policy takedown.
- Auction `lot_state`: `upcoming → open → sold | passed`. BigIron auctions are **unreserved** ("no reserves, no seller buy backs"; from BigIron Help/Terms). A lot with no qualifying bid at close → `passed`.
- Temporal: marketplace listings show `posted_at`; renewal is not simulated (not a selected use case).

### 5.2 Auction rules (BigIron, verbatim)
- **Soft close**: "*Last minute bids extend item close by 5 mins*" — if a bid is received within 1 minute of an item's close, the close extends by the item's `soft_close_minutes` (3–5, stated on the item); repeats until no bids land in the final minute.
- **Increments**: bids must exceed the current bid by at least the published increment (§6.5).
- **Max bid**: proxy bidding — "the bidding system will bid for you up to the Max Bid amount... to keep you in the lead"; a higher max bid by another bidder can push you out ("It is possible you only pushed up a bidder who also set a maximum bid").
- **Buyer's premium**: `10%, Max: $1,000` added to the hammer price (verbatim lot-card field).
- **Post-sale** (informational): payment within 48 hours; pickup within 14 days; $25/day storage after removal date (BigIron Help).

### 5.3 Inspection rules
- `proposed_at` must be in the future (≥ now + 1 hour) — FB meetup arrangement realism.
- At most **one pending** inspection per buyer per listing (`pending_exists`).
- Seller response is simulated: within `response_time_minutes` of elapsed time the seller confirms (typical) or declines; a declined/cancelled request frees the slot.
- Once an inspection is `confirmed`, the listing detail shows "Interest from other buyers may exist" (FB: "If the item is waiting for pickup by someone else, let new people asking know").
- After `complete_inspection`, the seller marks the listing `sold` to that buyer (simulated event on next `elapse_time`), and it disappears from search (FB "takes it off public view and stops more messages").

### 5.4 Messaging rules
- Exactly one `conversation` per (buyer, listing); subsequent `start_conversation` returns the existing thread.
- First message defaults to the Marketplace quick reply **"Is this available?"** (`quick_reply_payload`).
- Messages ordered by `sent_at`; `get_messages(after_mid)` returns only newer messages; `mark_read` sets a read watermark per thread (Messenger `read` watermark semantics).
- Sellers reply after `response_time_minutes` of simulated time; scripted behaviors: price check/negotiation ("$40 firm", "Could do $35 cash"), scheduling ("Come look Saturday, it's in the shed off Highway 35"), decline-lowball, no-show.

### 5.5 Search semantics
- Filters: keyword matches title+description; `min_price`/`max_price` inclusive (Craigslist); `condition`/`brand`/`category` exact-match facets (BigIron Refine-by); `source` restricts marketplace vs auction.
- Geography: `town` + `radius_miles` resolve to a zip anchor and straight-line distance (Craigslist `postal` + `search_distance`; BigIron zip default 50–100 mi). Unknown town → `scope_mismatch` and empty result, retry with valid town.
- Sort: `newest` (Craigslist `date`), `price_asc`/`price_desc` (`priceasc`/`pricedsc`), `distance`, `ending_soonest` (Purple Wave sort).
- Sold/removed listings are excluded from search (BigIron Open/Sold tabs; FB sold hidden from public view).

### 5.6 Verification effects
Every tool that changes state returns enough to verify: `place_bid` → lot `current_bid`, `bid_count`, `status`; `send_message` → `message_id`; `request_inspection` → appointment with `status: pending`; `elapse_time` → observable status changes on subsequent reads.

## 6. Reference Data

### 6.1 Northeast Nebraska towns (20) — lookup for `town`, `radius_miles`, `postal`
Source: Wikipedia (Hoskins, Wayne County, pop. 267 at 2020 census; Norfolk, Madison County — northeast region's biggest city, ~26,000; madisoncountyne.gov), Wayne County gov site, plus standard NE ZIP geography (687xx band). Distances are approximate straight-line miles from Norfolk.

| Town | County | ZIP | miles from Norfolk |
|---|---|---|---|
| Norfolk | Madison | 68701 | 0 |
| Hoskins | Wayne | 68740 | 11 |
| Pierce | Pierce | 68767 | 16 |
| Madison | Madison | 68748 | 8 |
| Battle Creek | Madison | 68715 | 14 |
| Wayne | Wayne | 68787 | 21 |
| Stanton | Stanton | 68779 | 24 |
| Tilden | Madison | 68781 | 26 |
| Osmond | Pierce | 68765 | 26 |
| Plainview | Pierce | 68769 | 31 |
| Neligh | Antelope | 68756 | 33 |
| Creighton | Knox | 68729 | 44 |
| Saint Edward | Boone | 68660 | 45 |
| Albion | Boone | 68620 | 48 |
| Bloomfield | Knox | 68718 | 50 |
| Wausa | Knox | 68786 | 52 |
| Randolph | Cedar | 68771 | 54 |
| Columbus | Platte | 68601 | 55 |
| Hartington | Cedar | 68739 | 56 |
| O'Neill | Holt | 68763 | 57 |

### 6.2 Categories (~12)
Sourced from BigIron's actual category facet list (Aug 25 2026 auction page — counts shown) and FB Marketplace / Sandhills categories (real AuctionTime Category IDs).

| Category | Source |
|---|---|
| Lawn & Garden Equipment (21) | BigIron category facet |
| Rotary Mowers/Shredders (14) | BigIron category facet |
| Outdoor Power (→ Riding Lawn Mowers, Cat 1170) | AuctionTime/TractorHouse Category ID 1170 |
| Walk-Behind Lawn Mowers (Cat 1190) | AuctionTime Category ID 1190 |
| Tractors (Cat 4) | AuctionTime Category ID 4 |
| Farm Parts & Supplies | BigIron facet |
| Tractor Parts | BigIron facet |
| Power Units | BigIron facet |
| Generators | BigIron facet |
| Shop Supplies & Tools | BigIron facet |
| ATVs/UTVs/Motorcycles | BigIron facet |
| Lawn & Garden (FB top-level) | FB Marketplace |

### 6.3 Conditions (6) — FB Marketplace condition options
`New`, `Used - Like New`, `Used - Good`, `Used - Fair`, `Refurbished`, `Open box` (Elementor guide: "Options usually range from 'New' to 'Used (Fair)' or 'Used (Good)'"; FB Marketplace condition picker).

### 6.4 Brands (16) — mower/engine makes
From BigIron's real Make facet (Toro, Troy-Bilt, Craftsman, Simplicity, Honda, John Deere, Bush Hog...) plus vintage small-engine names common in FB Marketplace/farm-auction listings: `Briggs & Stratton`, `Tecumseh`, `Kohler`, `Honda`, `Toro`, `John Deere`, `Cub Cadet`, `Snapper`, `Lawn-Boy`, `Craftsman`, `Murray`, `Ariens`, `Jacobsen`, `Wheel Horse`, `Simplicity`, `Gravely`.

### 6.5 Briggs & Stratton vintage engine models (10) — the "small-engine mowers" vocabulary
Sourced from Briggs & Stratton support (model number stamped on shroud/head — "between the fins on the head you should find a number"; smokstak.com threads on Models 5S/6/9/14/19/23; oldminibikes.com ID guide).

| Engine | Notes |
|---|---|
| Model 5S | Early cast-iron air-cooled, ~1 hp, 1920s–30s |
| Model 6 | ~2 hp cast iron (DB 5751 "N"-equivalent) |
| Model 8 / 8C | 3 hp cast iron (8C common on reel mowers) |
| Model 9 | 4-cyl-era small engine family |
| Model 14 | ~4–5 hp cast iron |
| Model 19 | 6 hp cast iron |
| Model 23 | 8 hp cast iron (later "23A/B/C") |
| Model N | 2 hp aluminum, post-WWII |
| 60000 series | 3 hp aluminum flathead (1950s) |
| 80000 series | 4 hp aluminum flathead (1950s–60s) |

### 6.6 Bidding increment ladder (default) — BigIron publishes per-auction "Bidding Increments" tables (`bigiron.com/Auctions/Increments/{auctionId}`); the environment ships the standard farm-equipment ladder below as its default and can override per auction.
`$0–500: $25; 500–1,000: $50; 1,000–2,500: $100; 2,500–5,000: $250; 5,000–10,000: $500; 10,000–25,000: $1,000; 25,000–50,000: $2,500; 50,000–100,000: $5,000; >100,000: $10,000`.

### 6.7 Seed cast (buyer + sellers + the $40 lead)
- **Steven** (buyer, Norfolk, Madison County) — the environment user.
- Private sellers in Hoskins/Wayne/Norfolk; a Norfolk dealer; an auction house lot set (mirrors BigIron's real "2019 Troy-Bilt Pony 42x Lawn Mower" lot and AuctionTime's real "Riding Lawn Mowers in Norfolk/O'Neill, Nebraska" listings).
- **The $40 lead**: `lst_1042` — "Vintage Briggs & Stratton Model 8 cast iron engine — ran when parked", `price_cents: 4000`, condition `Used - Fair`, category `Lawn & Garden > Outdoor Power Equipment`, brand `Briggs & Stratton`, engine `{make: Briggs & Stratton, model: "Model 8", hp: 3, runs: false, notes: "Turns over, needs carb kit, fins clean"}`, location Hoskins, Wayne County (11 mi from Norfolk), source `marketplace`, posted 2 days ago, seller = "Mark H" (Hoskins), `meetup_preference: On-farm`.
- ~15 more seed listings spanning §6.4/§6.5 (reel mowers, Snapper/Cub Cadet riders, Tecumseh engines, a BigIron-style auction lot, an AuctionTime-style riding-mower lot closing this week) so `search_listings("mower")` and `search_listings("briggs")` return a realistic catalog.

## 7. Response Examples

### 7.1 Craigslist search JSON — verbatim normalized shape the environment reproduces (source: Browserless "Craigslist Search Listings" skill, documented from `sapi.craigslist.org/web/v8/postings/search/full`)
```json
{
  "city": "newyork",
  "category": "sss",
  "query": "guitar",
  "sort": "date",
  "postal_override": "10001",
  "search_distance_mi": 10,
  "total_results": 928,
  "resolved_area": { "areaId": 3, "name": "newyork", "url": "newyork.craigslist.org" },
  "listings": [
    {
      "posting_id": 7917100985,
      "title": "Guitar Transmitter Receiver Wireless",
      "price_usd": 30,
      "price_label": "$30",
      "location_label": "Long Island City",
      "subarea": "que",
      "category_id": 96,
      "cat3": "msg",
      "lat": 40.7436, "lon": -73.9584,
      "posted_at_epoch_seconds": 1780002029,
      "posted_at_iso": "2026-05-28T21:00:29Z",
      "slug": "long-island-city-guitar-transmitter",
      "url": "https://newyork.craigslist.org/que/msg/d/long-island-city-guitar-transmitter/7917100985.html",
      "housing": null
    }
  ],
  "pagination": { "next_offset": 360, "cache_id": "f4e3a8b9c1...", "cache_ts": 1780002837, "has_more": true }
}
```

### 7.2 Environment `search_listings` response (same shape, local data) — designed for the Draft agent
```json
{
  "city": "norfolk",
  "category": "sss",
  "query": "briggs",
  "sort": "date",
  "postal_override": "68701",
  "search_distance_mi": 50,
  "total_results": 3,
  "resolved_area": { "areaId": 1, "name": "norfolk", "url": "norfolk.craigslist.org" },
  "listings": [
    {
      "posting_id": 1042,
      "title": "Vintage Briggs & Stratton Model 8 cast iron engine - ran when parked",
      "price_usd": 40,
      "price_label": "$40",
      "location_label": "Hoskins (Wayne Co)",
      "subarea": "hoskins",
      "lat": 42.116, "lon": -97.306,
      "posted_at_iso": "2026-08-23T14:12:00-05:00",
      "url": "https://hometown.market/d/vintage-briggs-stratton-model-8/1042.html",
      "source": "marketplace",
      "condition": "Used - Fair",
      "engine": { "make": "Briggs & Stratton", "model": "Model 8", "hp": 3, "runs": false }
    }
  ],
  "pagination": { "next_offset": 20, "cache_id": "a1b2c3d4e5...", "cache_ts": 1785088800, "has_more": false }
}
```

### 7.3 AuctionTime output row — verbatim schema reproduced by `browse_auctions` (source: parseforge/auctiontime-scraper Output schema)
```json
{
  "imageUrl": "https://.../photo1.jpg",
  "title": "2019 Troy-Bilt Pony 42X Lawn Mower",
  "manufacturer": "TROY-BILT",
  "model": "PONY 42X",
  "year": "2019",
  "currentBidFormatted": "$1,150",
  "bidCount": 7,
  "auctionEndDate": "2026-08-25T09:00:00-05:00",
  "locationFormatted": "Oneill, Nebraska",
  "listingUrl": "https://www.auctiontime.com/listings/detail/...",
  "scrapedAt": "2026-08-24T08:00:00Z",
  "error": null
}
```

### 7.4 BigIron lot card — verbatim fields reproduced by `get_auction_lot` (source: bigiron.com "Aug 25, 2026 - No-Reserve Dealer & Farmer Auction" page)
```
2019 Troy-Bilt Pony 42x Lawn Mower
ID#KN6051
Listing Provider: Sullivan Auctioneers
Location: Bird Island, MN
Auction: Aug 25, 2026
Buyer's Premium: 10%, Max: $1,000
Closes: 63
$23,750 (Illinois)
*Last minute bids extend item close by 5 mins*
```
Auction information block (verbatim, reproduced in auction detail): "First 2 items close at 9:00 AM CDT each 2 items following closing at 1 minute intervals there after unless time extends. Each bid during the extension period extends the auction by 5 minutes. This is an unreserved online only internet auction event. Each piece will sell without reserve to the highest bidder."

### 7.5 Messenger message event — verbatim webhook payload reproduced by `get_messages` (source: Meta Messenger Platform webhook docs; shape confirmed by gulshan/webhook.d.ts gist)
```json
{
  "object": "page",
  "entry": [
    {
      "id": "PAGE_ID",
      "time": 1458692752478,
      "messaging": [
        {
          "sender": { "id": "USER_ID" },
          "recipient": { "id": "PAGE_ID" },
          "timestamp": 1458692752478,
          "message": {
            "mid": "mid.1457764197618:41d102a3e1ae206a38",
            "text": "hello, world!",
            "quick_reply": { "payload": "DEVELOPER_DEFINED_PAYLOAD" }
          }
        }
      ]
    }
  ]
}
```
`send_message` returns the Send API response shape: `{ "recipient_id": "USER_ID", "message_id": "mid.1457764197618:41d102a3e1ae206a38" }`.

### 7.6 Purple Wave output fields — verbatim schema informing `browse_auctions` rows (source: crawlerbros/purple-wave-scraper example)
`Item title`, `Make`, `Model`, `Year`, `Current bid usd`, `Sold price usd`, `State abbreviation`, `Source url` (inputs: Mode=search, Search query, Industry category=151, Auction timing=upcoming, Sort order=ending_soonest).

### 7.7 `place_bid` response (designed; BigIron rules)
```json
{
  "lot_id": "KN6051",
  "auction_id": "Aug_25_2026_9A",
  "current_bid_cents": 117500,
  "bid_count": 8,
  "min_increment_cents": 2500,
  "closing_at": "2026-08-25T09:05:00-05:00",
  "soft_close_extended": true,
  "status": "winning",
  "message": "Last minute bids extend item close by 5 mins"
}
```
Error examples: `{"error": "bid_too_low", "message": "Bid must exceed current bid by at least the increment.", "minimum_bid_cents": 120000}`; `{"error": "not_registered", "message": "You must be Signed In as a registered bidder to place a bid."}`.