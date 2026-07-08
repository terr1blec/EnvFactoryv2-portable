# 1. Existing-Environment Analysis

## Domains Covered

| Domain | Environments | Depth |
|---|---|---|
| **code** | DevPlatform (GitHub) | Deep — repos, branches, PRs, issues, workflows, releases, branch protection |
| **energy** | GridFlow (DERM) | Deep — solar, battery, EV charger, HVAC, DR programs, tariffs, dispatch |
| **film** | CinemaPro | Deep — movies, theatres, showtimes, seats, concessions, loyalty, orders |
| **finance** | PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement | Very deep — 6 environments covering Stripe payments + subscriptions |
| **health** | HealthBridge (FHIR EHR) | Deep — patients, practitioners, appointments, encounters, medications, observations, insurance, consent |
| **ip** | DnsManager (Route 53) | Deep — zones, records, health checks, DNSSEC, CIDR routing |
| **resource** | BucketManager (S3), CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM | Deep — object storage, CDN, EC2, VPC, snapshots |
| **security** | IAManager (AWS IAM) | Very deep — users, groups, roles, policies, simulation, cross-account |
| **social_media** | SocialConnect (Twitter/X) | Deep — posts, likes, follows, DMs, lists, spaces, compliance |
| **travel** | ActivityBooking, CarRental, CarRentalLegacy, CorporateTravelBooking, FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, RailConnect, TrainBooking, TravelGuard | Very deep — 11 travel environments covering flights, hotels, cars, rail, insurance, activities |

## Domain Coverage Gaps

| Domain | Coverage | Opportunity |
|---|---|---|
| **academic** | ❌ None | LMS, course management, research publishing |
| **agriculture** | ❌ None | Farm management, crop planning, equipment telemetry |
| **business** | ❌ None | CRM, ERP, project management, HR/payroll |
| **environment** | ❌ None | Emissions tracking, weather monitoring, environmental compliance |
| **gaming** | ❌ None | Game publishing, storefront, inventory items, game servers, matchmaking, workshop |
| **legal** | ❌ None | Contract lifecycle, e-signatures, case management, compliance |

# 2. Proposed Research Directions

## Candidate A: **GameStore** — Game Publishing & Distribution Platform (domain: **gaming**)

A Steam-like game distribution platform where developers publish games, players browse/purchase, manage inventories of virtual items, trade on a community market, submit workshop content, run dedicated game servers, and earn achievements/leaderboards. **This is the most completely unrepresented domain among all gaps.**

### Why this is the best choice:
- **Gaming is entirely uncovered** — no existing environment touches this domain.
- **Steamworks is a complex, real-world API** with dozens of interfaces (ISteamApps, IEconService, IGameServersService, IInventoryService, IPlayerService, ISteamMicroTxn, IStoreService, IWorkshopService, ISteamUserStats, ISteamLeaderboards) that model distinct sub-systems.
- **Natural complexity** — multiple entity lifecycles (app submission → review → released; item creation → inventory → market listing → trade; game server creation → online → offline → deletion), cross-entity dependencies (items require a published app; market listings require marketable items; bundles reference multiple apps), and constraints (app name uniqueness, pricing review gates, market fees, trading cooldowns).
- **Rich ecosystem** — storefront economics (pricing, discounts, bundles), virtual economy (item definitions, exchange recipes, promotions), community features (workshop UGC, reviews, wishlists), and infrastructure (game server hosting, matchmaking).
- **High recognizability** — agents familiar with Steam's store, inventory, and marketplace will find the domain intuitive while discovering new depths.

## Candidate B: **ContractFlow** — Contract Lifecycle Management (domain: **legal**)

DocuSign/Ironclad-style platform with contracts, templates, clause libraries, e-signatures (with notary/witness requirements), approval workflows, redlining, versioning, and compliance audits.

## Candidate C: **LearnHub** — Learning Management System (domain: **academic**)

Canvas/Moodle-style LMS with courses, assignments, enrollment, gradebooks, rubrics, discussion forums, quizzes, and calendar scheduling.

### Commitment: **GameStore** (domain: **gaming**)

GameStore will be a complete game publishing and distribution platform modeled on the Steamworks API ecosystem. The system will allow agents to create developer/publisher accounts, submit and publish game applications (and DLC, demos, soundtracks), configure store pages with pricing across regions, define virtual inventory items with exchange recipes, manage community market listings and trades, operate dedicated game servers, create workshops for user-generated content, and set up achievements/leaderboards.

# 3. Overview

**GameStore** is a digital game publishing and distribution platform (modeled on Valve's Steamworks). The platform connects game **Developers** (who publish content) with **Players** (who purchase, play, and engage with games and virtual items).

**Core resources and their relationships:**

- **Developer** (publisher account) owns **Apps** (games, DLC, demos, soundtracks)
- **Apps** have **Store Pages** (descriptions, images, tags, categories), **Packages** (entitlements that control who owns what), **Builds** (versioned game binaries with depots), and **Branches** (beta/testing channels)
- **Apps** also have **Achievements**, **Leaderboards**, and **Inventory Schemas** (definitions of virtual items)
- **Players** purchase **Apps** (creating **Licenses**), accumulate **Achievements**, submit **Reviews**, add items to **Wishlists**
- **Players** own **Inventory Items** (instances of item definitions), which can be **Traded** or listed on the **Community Market** as **MarketListings** with buy/sell orders
- **Developers** can run **Game Servers** (dedicated server instances) through **GSLTs** (Game Server Login Tokens)
- **Workshop** allows players to submit **UGC Items** (mods, maps, configurations) tied to an app
- **Sales & Discounts** are periodic events where app prices are reduced for a window

# 4. Research Findings

## 4.1 Application Management (ISteamApps)
- Apps are identified by a unique numeric **appID** (uint32). Types: game, dlc, demo, soundtrack, tool, video, hardware, series, application, mod.
- Partner API: `GetPartnerAppListForWebAPIKey` returns appIDs associated with a developer's Web API key, filterable by type (games, dlc, etc.).
- `SetAppBuildLive` sets a specific buildID live on a branch (e.g., "public" for default, or named beta branches).
- Apps have **depots** (content chunks that map to install directories), **builds** (versioned snapshots), and **branches** (named channels like "beta").
- Store presence lifecycle: draft → review (Valve审核) → approved → released. Pricing changes require review and a 30-day cooldown before discounts can be applied after a price increase.

## 4.2 Store & Pricing (IStoreService / Storefront API)
- Steam supports **37 currencies** across 4 regional pricing tiers.
- Public store API: `store.steampowered.com/api/appdetails?appids=X` returns name, description, images, price_overview, platforms, categories, genres, release_date, developers, publishers, DLC list, achievements, recommendations, requirements.
- **Price overview**: currency, initial price (in cents), final price (discounted), discount_percent.
- **Packages** (subIDs) are the purchasable entitlement objects. A game's standard package is auto-created with the app. Multiple packages can exist (e.g., Standard Edition, Deluxe Edition).
- **Bundles** combine multiple apps from one or more developers into a single purchase with a discount.
- **Demos** are separate apps of type "demo" that share depots with the full game.
- **Discounts**: can be scheduled (seasonal sales, daily deals, free weekends, free to keep). 30-day rule applies after release. After a price increase, no discounts can be scheduled for 30 days.
- **Minimum price thresholds**: base price must be >= $0.99 multi-variate conversion equivalent. Lowest possible transaction price is 50% of that floor.
- **Reviews**: players submit recommended/not-recommended with text, playtime at review time. Recent and overall score summaries.

## 4.3 Inventory Service & Economy (IInventoryService, IEconService, IEconMarketService)
- **Item definitions** (ItemDefs) are schema entries with: `itemdefid` (< 1,000,000), name, description, type (item, bundle, generator, playtimegenerator, tag_generator), icon_url, marketable (bool), tradable (bool), price, price_category, tags, background_color, name_color.
- **Bundles** in inventory: when a bundle-type item is granted, it expands into multiple constituent items via defined quantities and itemdef IDs.
- **Generators**: random drop from weighted item list. Can be chained.
- **Exchange recipes**: `exchange` field on itemdefs defines crafting recipes — consume materials (by itemdefid or tag), produce target item. Format: `"100,101;102x5"` means EITHER (item 100 + item 101) OR (5 of item 102).
- **Promotions**: items can be granted for owning another app, unlocking an achievement, playtime thresholds, or manual grant. `promo` field format: `"owns:440;ach:ACH_WIN_ONE_GAME;played:570/15"`.
- **Trade holds**: items have `market_tradable_restriction` and `market_marketable_restriction` (in days).
- **Inventory API**: `GetInventoryItemsWithDescriptions` returns assets (owned items) and descriptions (def metadata), with filter options for tradable/marketable only.
- **Trade history**: `GetTradeHistory` returns past trades with pagination.

## 4.4 Community Market (IEconMarketService)
- **Market listings**: players create sell offers at a price; buyers place buy orders.
- **Market data**: `market/itemordershistogram` returns the order book (buy/sell sides with prices and quantities). `market/priceoverview` returns lowest_sell, highest_buy. `market/pricehistory` returns historical price data.
- **Market fees**: Steam takes a percentage fee from each sale.
- **Item identification**: `market_hash_name` is the URL-safe item identifier. `name_id` is internal ID for market queries.

## 4.5 Game Servers (IGameServersService)
- **GSLTs** (Game Server Login Tokens): persistent accounts for dedicated servers. Created linked to an appID with a memo/description.
- `CreateAccount`: creates a GSLT. Returns steamID for the server account.
- `DeleteAccount`: deletes a GSLT.
- `GetAccountList`: lists all GSLTs for the authenticated partner.
- `QueryLoginToken`: checks validity of a token.
- `ResetLoginToken`: generates a new login token for an existing server account.
- `GetServerList`: queries online game servers by filter string.
- Limits: max 1,000 game server accounts per Steam account. Account must own the game.

## 4.6 Workshop (ISteamUGC, IPublishedFileService)
- **UGC Items**: user-generated content (mods, maps, items) associated with a parent appID.
- Items have: title, description, tags, preview image, content file(s), visibility (public, friends-only, private).
- Versioning: items can have multiple versions.
- Voting: up/down votes, user reviews on workshop items.

## 4.7 Achievements & Leaderboards (ISteamUserStats, ISteamLeaderboards)
- **Achievements**: defined per app. API: `GetPlayerAchievements`, `SetAchievement`, `GetSchemaForGame` returns achievement definitions with display names, descriptions, icons, hidden status.
- **Stats**: integer or float stats per app. `GetUserStatsForGame`, `SetStat`, `StoreStats`.
- **Leaderboards**: `FindOrCreateLeaderboard`, `SetLeaderboardScore`, `GetLeaderboardEntries`, `GetLeaderboardSortMethod` (Ascending/Descending), `GetLeaderboardDisplayType` (Numeric, TimeSeconds, TimeMilliseconds).

## 4.8 Microtransactions (ISteamMicroTxn)
- Allows in-game purchases processed through Steam Wallet.
- `InitTxn`: initiates a transaction. `FinalizeTxn`: completes it. `RefundTxn`: refunds a transaction.
- Supports recurring billing (subscriptions).

# 5. Entities

### Developer
The publisher/developer account that manages apps on the platform.
- `developer_id` (string, auto-generated prefix "dev_") — Unique developer identifier
- `name` (string, 1-200 chars) — Developer/publisher display name
- `email` (string, max 512 chars) — Contact email for submissions
- `website` (string, nullable) — Developer website URL
- `is_active` (boolean, default true) — Whether the account is active
- `created_at` (string, ISO 8601) — Account creation date

### App
A game, DLC, demo, soundtrack, or tool distributed on the platform. The primary content entity.
- `app_id` (integer, auto-increment uint32) — Unique app identifier (the appID)
- `developer_id` (string, FK to Developer) — Owning developer
- `name` (string, 1-200 chars) — App name (unique per developer)
- `type` (string, default "game") — "game", "dlc", "demo", "soundtrack", "tool", "video", "application"
- `short_description` (string, max 500 chars) — Store page tagline
- `detailed_description` (string, max 50000 chars) — Full HTML store description
- `about_the_game` (string, max 50000 chars) — "About" section
- `header_image_url` (string, nullable) — Store header capsule image URL
- `is_free` (boolean, default false) — Whether the app is free
- `status` (string, default "draft") — Lifecycle: "draft", "review_pending", "approved", "rejected", "released", "retired"
- `release_date` (string, ISO 8601, nullable) — Official release date
- `is_early_access` (boolean, default false) — Early Access flag
- `is_coming_soon` (boolean, default false) — Whether store page shows "Coming Soon"
- `platforms` (list[string], default ["windows"]) — Available platforms: "windows", "mac", "linux"
- `genres` (list[string]) — Genre tags from reference data
- `categories` (list[string]) — Category tags (Single-player, Multi-player, etc.)
- `required_age` (integer, default 0) — Minimum age rating (0 = all ages)
- `controller_support` (string, nullable) — "none", "partial", "full"
- `metacritic_score` (integer, nullable) — External review score
- `parent_app_id` (integer, nullable) — If DLC/soundtrack/demo, FK to parent App
- `created_at` (string, ISO 8601)
- `updated_at` (string, ISO 8601)

### Package
A purchasable entitlement on the store. A game may have multiple packages (Standard, Deluxe).
- `package_id` (integer, auto-increment) — Unique package ID
- `app_ids` (list[integer]) — Apps included in this package
- `name` (string, 1-200 chars) — Package display name
- `base_price_cents` (integer, >= 0) — Base price in USD cents (price floor: min multivariate conversion of $0.99)
- `final_price_cents` (integer, >= 0) — Current effective price after discount
- `discount_percent` (integer, 0-100, default 0) — Active discount percentage
- `is_auto_grant` (boolean, default false) — Whether package is automatically granted (for dev comp copies)
- `currency` (string, default "USD") — ISO 4217 currency code
- `status` (string, default "active") — "active", "disabled", "pending_review"
- `created_at` (string, ISO 8601)

### Build
A versioned snapshot of the game's content (binaries, assets).
- `build_id` (integer, auto-increment) — Unique build identifier
- `app_id` (integer, FK to App) — Parent app
- `build_number` (integer, auto-increment per app) — Sequential build number
- `description` (string, max 500 chars) — Build notes
- `depots` (list[dict]) — Array of {depot_id, depot_name, size_bytes}
- `status` (string, default "preview") — "preview", "live", "rolled_back"
- `created_at` (string, ISO 8601)

### Branch
A named channel that points to a specific build (e.g., "public", "beta", "beta_opt_in").
- `branch_name` (string) — Name of the branch (e.g., "public", "beta")
- `app_id` (integer, FK to App)
- `build_id` (integer, FK to Build) — Which build this branch serves
- `description` (string, max 500 chars) — Branch description shown to users
- `is_default` (boolean) — Whether this is the default branch

### StorePage
The store presence details for an app (extending App with marketing content).
- `app_id` (integer, FK to App, one-to-one)
- `developers` (list[string]) — Developer names displayed on store
- `publishers` (list[string]) — Publisher names displayed on store
- `supported_languages` (list[string]) — BCP47 language tags
- `pc_requirements_minimum` (string, max 20000 chars) — HTML minimum requirements
- `pc_requirements_recommended` (string, max 20000 chars) — HTML recommended requirements
- `mac_requirements_minimum` (string, nullable)
- `mac_requirements_recommended` (string, nullable)
- `linux_requirements_minimum` (string, nullable)
- `linux_requirements_recommended` (string, nullable)
- `legal_notice` (string, max 10000 chars, nullable) — Legal/eula text
- `website_url` (string, nullable) — Official website URL
- `support_email` (string, nullable) — Support contact email
- `support_url` (string, nullable)

### Player
A user account that browses, purchases, and plays games.
- `player_id` (string, auto-generated prefix "player_") — Unique player identifier
- `steam_id` (string, 17-digit numeric) — The 64-bit SteamID
- `username` (string, 1-32 chars, unique) — Display handle
- `avatar_url` (string, nullable) — Profile avatar URL
- `country_code` (string, ISO 3166-1 alpha-2, nullable) — Billing country
- `wallet_balance_cents` (integer, default 0) — Steam Wallet balance in cents
- `created_at` (string, ISO 8601)

### License
Records that a player owns a package.
- `license_id` (string, auto-generated prefix "lic_")
- `player_id` (string, FK to Player)
- `package_id` (integer, FK to Package)
- `grant_type` (string) — "purchase", "auto_grant", "gift", "free_weekend", "store_purchase"
- `granted_at` (string, ISO 8601)

### WishlistEntry
Records that a player wishes to be notified about an app.
- `player_id` (string, FK to Player)
- `app_id` (integer, FK to App)
- `added_at` (string, ISO 8601)

### Review
A player's recommendation of an app.
- `review_id` (string, auto-generated prefix "rev_")
- `player_id` (string, FK to Player)
- `app_id` (integer, FK to App)
- `recommended` (boolean) — True = recommended (thumbs up), false = not recommended (thumbs down)
- `review_text` (string, max 10000 chars)
- `playtime_at_review_minutes` (integer) — Player's playtime when review was written
- `helpful_count` (integer, default 0) — Upvotes other players gave
- `funny_count` (integer, default 0) — Funny votes
- `is_early_access` (boolean) — Whether review was written during EA period
- `created_at` (string, ISO 8601)
- `updated_at` (string, ISO 8601)

### AchievementDefinition
An achievement defined by a developer for an app.
- `achievement_id` (string, auto-generated prefix "ach_")
- `app_id` (integer, FK to App)
- `api_name` (string, 1-100 chars) — Internal name used by game to trigger
- `display_name` (string, 1-200 chars) — Player-facing name
- `description` (string, max 500 chars) — How to unlock
- `icon_url` (string, nullable) — Achieved icon
- `icon_gray_url` (string, nullable) — Locked icon
- `hidden` (boolean, default false) — Whether hidden until unlocked
- `global_unlock_percent` (float, computed) — Percentage of players who unlocked it

### PlayerAchievement
Records that a player unlocked an achievement.
- `player_id` (string, FK to Player)
- `achievement_id` (string, FK to AchievementDefinition)
- `unlocked` (boolean) — Whether unlocked
- `unlock_time` (string, ISO 8601, nullable) — When unlocked

### LeaderboardDefinition
A leaderboard defined by a developer for an app.
- `leaderboard_id` (integer, auto-increment) — Unique leaderboard identifier
- `app_id` (integer, FK to App)
- `name` (string, 1-128 chars) — Leaderboard name for API queries
- `sort_method` (string, default "descending") — "ascending" or "descending"
- `display_type` (string, default "numeric") — "numeric", "time_seconds", "time_milliseconds"
- `entry_count` (integer, computed) — Number of entries

### LeaderboardEntry
A player's score on a leaderboard.
- `entry_id` (string, auto-generated prefix "lbe_")
- `leaderboard_id` (integer, FK to LeaderboardDefinition)
- `player_id` (string, FK to Player)
- `score` (integer) — The numerical score
- `details` (string, max 256 chars, nullable) — Optional serialized details
- `ugc_handle` (string, nullable) — Optional UGC attachment
- `rank` (integer, computed) — Current rank on the leaderboard
- `submitted_at` (string, ISO 8601)

### ItemDefinition
Schema definition for a type of virtual item in a game's economy.
- `itemdef_id` (integer, 1-999999) — Unique item definition ID within the app
- `app_id` (integer, FK to App) — Owning game app
- `name` (string, 1-200 chars) — Item display name
- `description` (string, max 2000 chars) — Item description
- `display_type` (string, max 200 chars, nullable) — Type classification (e.g., "Weapon", "Tool")
- `type` (string, default "item") — "item", "bundle", "generator", "playtimegenerator", "tag_generator"
- `icon_url` (string, nullable) — 200x200 icon URL
- `icon_url_large` (string, nullable) — 2048x2048 large icon URL
- `marketable` (boolean, default false) — Whether can be sold on Community Market
- `tradable` (boolean, default false) — Whether can be traded between players
- `background_color` (string, 6-char hex, nullable) — UI background color
- `name_color` (string, 6-char hex, nullable) — UI name color (reflects rarity)
- `price_cents` (integer, >= 0, nullable) — Direct purchase price in cents
- `price_category` (string, nullable) — Preset price tier: "1", "2", "3", "4", "5", "6", "7"
- `bundle_contents` (string, nullable) — For bundle/generator: format "itemdefidxN;itemdefidyxM" for contents/weights
- `exchange_recipe` (string, nullable) — Crafting recipe: "mat1ID,mat2ID;mat3IDx5" format
- `promo_rules` (string, nullable) — Promotion rules: "owns:appid;ach:name;played:appid/minutes;manual"
- `tag_generators` (list[string], nullable) — Tag generator itemdef IDs
- `store_tags` (list[string], nullable) — Item store categorization tags
- `store_hidden` (boolean, default false) — Hide from item store
- `granted_manually` (boolean, default false) — Only grant via explicit AddPromoItem call
- `auto_stack` (boolean, default false) — Auto-stack identical items
- `purchase_limit` (integer, nullable) — Max owned per player
- `status` (string, default "active") — "active", "hidden_in_dev", "deprecated"

### InventoryItem
An instance of an item definition owned by a player.
- `item_instance_id` (string, auto-generated prefix "item_") — Unique instance identifier (equivalent to assetid)
- `app_id` (integer, FK to App)
- `player_id` (string, FK to Player)
- `itemdef_id` (integer, FK to ItemDefinition)
- `quantity` (integer, default 1) — Quantity if stackable
- `acquisition_timestamp` (string, ISO 8601) — When the player acquired this item
- `tradable_after` (string, ISO 8601, nullable) — When trade restriction lifts
- `marketable_after` (string, ISO 8601, nullable) — When market restriction lifts
- `is_in_trade_hold` (boolean, default false) — Whether pending trade hold
- `state` (string, default "normal") — "normal", "in_trade", "in_market_listing", "escrow"

### MarketListing
A sell or buy order on the Community Market.
- `listing_id` (string, auto-generated prefix "ml_")
- `item_instance_id` (string, FK to InventoryItem, nullable for buy orders)
- `player_id` (string, FK to Player) — Seller or buyer
- `listing_type` (string) — "sell_order" or "buy_order"
- `price_cents` (integer, >= 0) — Price per item in cents (Steam Wallet currency)
- `quantity` (integer, default 1) — Number of items for this price
- `status` (string, default "active") — "active", "filled", "cancelled", "expired"
- `steam_fee_cents` (integer, computed) — Platform fee
- `created_at` (string, ISO 8601)
- `filled_at` (string, ISO 8601, nullable)

### TradeOffer
A trade proposal between two players.
- `trade_id` (string, auto-generated prefix "to_")
- `sender_id` (string, FK to Player)
- `receiver_id` (string, FK to Player)
- `sender_items` (list[string]) — Item instance IDs offered by sender
- `receiver_items` (list[string]) — Item instance IDs offered by receiver
- `message` (string, max 500 chars, nullable)
- `status` (string, default "pending") — "pending", "accepted", "declined", "cancelled", "countered", "expired"
- `created_at` (string, ISO 8601)
- `responded_at` (string, ISO 8601, nullable)

### GameServer
A dedicated game server account (GSLT) registered by a developer.
- `server_id` (string, auto-generated prefix "gs_")
- `developer_id` (string, FK to Developer)
- `app_id` (integer, FK to App) — The game this server runs
- `memo` (string, 1-200 chars) — Descriptive label
- `login_token` (string, 32-char hex, generated on create) — GSLT token (shown only once)
- `status` (string, default "offline") — "offline", "online", "banned", "expired"
- `ip_address` (string, nullable) — Current IP if online
- `port` (integer, nullable) — Query port
- `player_count` (integer, default 0) — Current players online
- `max_players` (integer, default 32) — Server capacity
- `game_map` (string, nullable) — Current map name
- `server_name` (string, max 200 chars, nullable) — Server display name
- `last_online_at` (string, ISO 8601, nullable)
- `created_at` (string, ISO 8601)

### WorkshopItem
User-generated content item (mod, map, configuration) submitted by a player for an app.
- `item_id` (string, auto-generated prefix "ugc_")
- `app_id` (integer, FK to App) — Parent game
- `creator_id` (string, FK to Player)
- `title` (string, 1-200 chars) — Item title
- `description` (string, max 50000 chars) — Item description
- `preview_image_url` (string, nullable) — Thumbnail image
- `content_url` (string, nullable) — Item content download URL
- `tags` (list[string]) — User-defined tags
- `visibility` (string, default "public") — "public", "friends_only", "private"
- `version` (integer, default 1) — Version number; incremented on update
- `votes_up` (integer, default 0) — Upvotes count
- `votes_down` (integer, default 0) — Downvotes count
- `subscriber_count` (integer, default 0) — Number of subscribers
- `status` (string, default "published") — "published", "hidden", "removed"
- `created_at` (string, ISO 8601)
- `updated_at` (string, ISO 8601)

### SaleEvent
A periodic promotional discount event on the store.
- `sale_id` (string, auto-generated prefix "sale_")
- `name` (string, 1-200 chars) — Sale name (e.g., "Summer Sale 2025")
- `type` (string) — "seasonal", "themed_festival", "daily_deal", "weekend_deal", "free_weekend", "publisher_weekend"
- `app_ids` (list[integer]) — Participating apps
- `discount_percent` (integer, 0-100) — Discount to apply
- `start_time` (string, ISO 8601)
- `end_time` (string, ISO 8601)
- `status` (string, default "scheduled") — "scheduled", "active", "completed", "cancelled"

### Microtransaction
An in-game purchase processed through the platform wallet.
- `transaction_id` (string, auto-generated prefix "mtx_")
- `player_id` (string, FK to Player)
- `app_id` (integer, FK to App)
- `item_id` (string, nullable) — Item being purchased
- `amount_cents` (integer, > 0) — Amount charged to wallet
- `currency` (string, default "USD")
- `status` (string, default "initiated") — "initiated", "finalized", "refunded", "failed"
- `recurring` (boolean, default false) — Whether this is a recurring subscription
- `created_at` (string, ISO 8601)
- `finalized_at` (string, ISO 8601, nullable)

# 6. Tools

## Developer & App Management

### create_developer
Creates a new developer/publisher account. Validates name uniqueness.
- Parameters: name (string), email (string), website (string, optional)
- Returns: Developer object
- Errors: DeveloperNameAlreadyExists

### create_app
Creates a new application (game, DLC, demo, etc.) in "draft" status. Parent app required for DLC/demo/soundtrack. Name must be unique per developer.
- Parameters: developer_id (string), name (string), type (string, default "game"), parent_app_id (integer, optional), is_free (boolean, default false), platforms (list[string], default ["windows"]), genres (list[string]), categories (list[string]), required_age (integer, default 0)
- Returns: App object with auto-generated app_id
- Errors: AppNameAlreadyExists, DeveloperNotFound, ParentAppNotFound, InvalidAppType, InvalidPlatform

### get_app
Retrieves app details by app_id.
- Parameters: app_id (integer)
- Returns: App object with StorePage details
- Errors: AppNotFound

### update_app
Updates mutable fields of an app. Cannot change type or parent_app_id after creation. If changing from free to paid, validates at least one package exists with price > 0.
- Parameters: app_id (integer), name (string, optional), short_description (string, optional), detailed_description (string, optional), about_the_game (string, optional), header_image_url (string, optional), is_free (boolean, optional), platforms (list[string], optional), genres (list[string], optional), categories (list[string], optional), controller_support (string, optional), required_age (integer, optional)
- Returns: updated App object
- Errors: AppNotFound, AppNameAlreadyExists, AppNotInDraft, FreeToPaidRequiresPackage

### submit_app_for_review
Submits an app in "draft" status for review. Transitions status to "review_pending". Validates required store page fields are filled (short_description, detailed_description, header_image, at least one category, at least one genre, at least one screenshot URL via metadata).
- Parameters: app_id (integer)
- Returns: updated App with status "review_pending"
- Errors: AppNotFound, AppNotInDraft, IncompleteStorePage, MissingScreenshot

### approve_app
(Internal/platform operation) Moves app from "review_pending" to "approved".
- Parameters: app_id (integer)
- Returns: updated App
- Errors: AppNotFound, AppNotInReview

### reject_app
(Internal/platform operation) Rejects an app from review with a reason.
- Parameters: app_id (integer), reason (string, max 2000 chars)
- Returns: updated App with status "rejected"
- Errors: AppNotFound, AppNotInReview

### release_app
Releases an approved app. Sets status to "released", sets release_date to now. If is_coming_soon was true, sets it to false. Validates at least one package exists with base_price_cents >= 0.
- Parameters: app_id (integer)
- Returns: updated App
- Errors: AppNotFound, AppNotApproved, NoPackageConfigured, NoBuildOnDefaultBranch

### retire_app
Removes an app from sale. Sets status to "retired". Existing licenses remain valid.
- Parameters: app_id (integer)
- Returns: updated App
- Errors: AppNotFound, AppNotReleased

### list_apps
Lists apps for a developer with optional filters.
- Parameters: developer_id (string), type (string, optional), status (string, optional), page (integer, default 1), per_page (integer, default 20)
- Returns: {data: [App...], total: integer, has_more: boolean}

## Store & Packages

### create_package
Creates a new purchasable package tied to one or more apps. Base price must meet minimum threshold. Validates all app_ids exist and belong to the same developer (or are collaborative bundle).
- Parameters: developer_id (string), name (string), app_ids (list[integer]), base_price_cents (integer, >= 0), currency (string, default "USD"), is_auto_grant (boolean, default false)
- Returns: Package object
- Errors: DeveloperNotFound, AppNotFound, InvalidPriceBelowMinimum, AppsFromDifferentDevelopers, PackageNameAlreadyExists

### update_package_price
Updates the base price of a package. If price increases, applies 30-day discount cooldown. Cannot increase price within 30 days of release.
- Parameters: package_id (integer), base_price_cents (integer), currency (string)
- Returns: updated Package object
- Errors: PackageNotFound, InvalidPriceBelowMinimum, PriceIncreaseCooldownActive, RecentReleasePriceLock

### get_package
Returns package details by package_id.
- Parameters: package_id (integer)
- Returns: Package object
- Errors: PackageNotFound

### list_packages
Lists packages with optional filters.
- Parameters: app_id (integer, optional), developer_id (string, optional)
- Returns: [Package...]

## Builds & Branches

### create_build
Creates a new build for an app with depots. Build number auto-increments per app.
- Parameters: app_id (integer), description (string, optional), depots (list[dict] — {depot_name, size_bytes})
- Returns: Build object
- Errors: AppNotFound, DepotNameRequired

### set_branch_build
Sets which build a branch serves.
- Parameters: app_id (integer), branch_name (string), build_id (integer)
- Returns: updated Branch
- Errors: AppNotFound, BuildNotFound, BranchNotFound, BuildNotForThisApp

### create_branch
Creates a new named branch for an app pointing to an existing build.
- Parameters: app_id (integer), branch_name (string), build_id (integer), description (string, optional)
- Returns: Branch object
- Errors: AppNotFound, BuildNotFound, BranchNameAlreadyExists, ReservedBranchName

### list_branches
Lists all branches for an app.
- Parameters: app_id (integer)
- Returns: [Branch...]

### list_builds
Lists builds for an app.
- Parameters: app_id (integer), status (string, optional)
- Returns: [Build...]

## Store Page & Reviews

### update_store_page
Updates the store page marketing content for an app.
- Parameters: app_id (integer), developers (list[string], optional), publishers (list[string], optional), supported_languages (list[string], optional), pc_requirements_minimum (string, optional), pc_requirements_recommended (string, optional), mac_requirements_minimum (string, optional), mac_requirements_recommended (string, optional), linux_requirements_minimum (string, optional), linux_requirements_recommended (string, optional), legal_notice (string, optional), website_url (string, optional), support_email (string, optional), support_url (string, optional)
- Returns: updated StorePage
- Errors: AppNotFound

### submit_review
Submits a player review for an app. Player must own at least one package containing the app and have at least 5 minutes of playtime. Only one review per player per app (update existing).
- Parameters: player_id (string), app_id (integer), recommended (boolean), review_text (string, optional)
- Returns: Review object
- Errors: PlayerNotFound, AppNotFound, PlayerDoesNotOwnApp, InsufficientPlaytime

### update_review
Updates an existing review's text and/or recommendation.
- Parameters: review_id (string), recommended (boolean, optional), review_text (string, optional)
- Returns: updated Review
- Errors: ReviewNotFound, ReviewNotByPlayer

### list_reviews
Lists reviews for an app with filters.
- Parameters: app_id (integer), recommended (boolean, optional), sort (string, default "recent"), page (integer, default 1), per_page (integer, default 20)
- Returns: {data: [Review...], total: integer, summary: {positive, negative, total}}

### add_to_wishlist
Adds an app to a player's wishlist. Idempotent.
- Parameters: player_id (string), app_id (integer)
- Returns: WishlistEntry
- Errors: PlayerNotFound, AppNotFound, AppAlreadyWishlisted

### remove_from_wishlist
Removes an app from a player's wishlist.
- Parameters: player_id (string), app_id (integer)

### get_wishlist
Returns a player's wishlist.
- Parameters: player_id (string), page (integer, default 1), per_page (integer, default 20)
- Returns: [App...]

## Purchasing & Licensing

### purchase_package
Purchases a package for a player. Deducts wallet_balance_cents. Cannot purchase self's own games (dev accounts are separate). Creates a License. If app has is_free=true, price must be 0.
- Parameters: player_id (string), package_id (integer)
- Returns: {license: License, balance_remaining_cents: integer}
- Errors: PlayerNotFound, PackageNotFound, PackageDisabled, InsufficientWalletBalance, PlayerAlreadyOwnsPackage, DeveloperCannotPurchaseOwn

### grant_license
(Developer operation) Auto-grants a package to a player (for promo codes, comp copies). Package must be is_auto_grant or developer must own the package.
- Parameters: developer_id (string), player_id (string), package_id (integer)
- Returns: License
- Errors: DeveloperNotFound, PlayerNotFound, PackageNotFound, PackageNotAutoGrant, DeveloperDoesNotOwnPackage

### check_ownership
Checks if a player owns a specific app (has any package containing the app_id).
- Parameters: player_id (string), app_id (integer)
- Returns: {owned: boolean, packages: [Package...]}

## Achievements & Leaderboards

### define_achievement
Creates a new achievement definition for an app. api_name must be unique per app.
- Parameters: app_id (integer), api_name (string), display_name (string), description (string), hidden (boolean, default false), icon_url (string, optional), icon_gray_url (string, optional)
- Returns: AchievementDefinition
- Errors: AppNotFound, AchievementApiNameAlreadyExists

### list_achievements
Lists all achievement definitions for an app.
- Parameters: app_id (integer)
- Returns: [AchievementDefinition...]

### unlock_achievement
Unlocks an achievement for a player. Idempotent.
- Parameters: player_id (string), achievement_id (string)
- Returns: PlayerAchievement
- Errors: PlayerNotFound, AchievementNotFound, AppNotOwnedByPlayer

### get_player_achievements
Returns all achievements for a player for an app, with unlock status.
- Parameters: player_id (string), app_id (integer)
- Returns: [PlayerAchievement...]

### create_leaderboard
Creates a new leaderboard for an app.
- Parameters: app_id (integer), name (string), sort_method (string, default "descending"), display_type (string, default "numeric")
- Returns: LeaderboardDefinition
- Errors: AppNotFound, LeaderboardNameAlreadyExists

### set_leaderboard_score
Sets or updates a player's score on a leaderboard. Only stores if better (per sort_method direction).
- Parameters: player_id (string), leaderboard_id (integer), score (integer), details (string, optional)
- Returns: LeaderboardEntry with rank
- Errors: PlayerNotFound, LeaderboardNotFound, AppNotOwnedByPlayer

### get_leaderboard_entries
Returns top entries or friends' entries on a leaderboard.
- Parameters: leaderboard_id (integer), type (string, default "global"), player_id (string, optional, required if type="friends"), offset (integer, default 0), limit (integer, default 20)
- Returns: {data: [LeaderboardEntry...], total_entries: integer}

## Inventory & Economy

### define_item
Creates a new item definition for an app's inventory schema. itemdef_id must be unique per app (1-999999). Validates exchange recipe format if provided.
- Parameters: app_id (integer), itemdef_id (integer), name (string), description (string, optional), type (string, default "item"), icon_url (string, optional), icon_url_large (string, optional), marketable (boolean, default false), tradable (boolean, default false), price_cents (integer, optional), price_category (string, optional), bundle_contents (string, optional), exchange_recipe (string, optional), promo_rules (string, optional), background_color (string, optional), name_color (string, optional), auto_stack (boolean, default false), purchase_limit (integer, optional)
- Returns: ItemDefinition
- Errors: AppNotFound, ItemDefIdAlreadyExists, InvalidItemDefId, InvalidExchangeRecipe, InvalidBundleContents, InvalidPromoRules

### update_item_definition
Updates mutable fields of an item definition. Cannot change type once created.
- Parameters: app_id (integer), itemdef_id (integer), ... (same mutable fields as define_item)
- Returns: updated ItemDefinition
- Errors: ItemDefinitionNotFound, CannotChangeItemType

### get_item_definitions
Lists all item definitions for an app.
- Parameters: app_id (integer)
- Returns: [ItemDefinition...]

### grant_item
Grants one or more inventory items to a player. Resolves bundles and generators. Checks purchase_limit if set. Validates item belongs to an app the player owns. If promo_rules defined, checks requirements (app ownership, achievement).
- Parameters: developer_id (string), player_id (string), app_id (integer), itemdef_id (integer), quantity (integer, default 1)
- Returns: [InventoryItem...]
- Errors: DeveloperNotFound, PlayerNotFound, AppNotFound, ItemDefinitionNotFound, PlayerDoesNotOwnApp, PurchaseLimitExceeded, PromoRequirementsNotMet

### get_player_inventory
Returns all inventory items for a player for an app.
- Parameters: player_id (string), app_id (integer), tradable_only (boolean, default false), marketable_only (boolean, default false), page (integer, default 1), per_page (integer, default 50)
- Returns: {data: [InventoryItem...], descriptions: [ItemDefinition...], total: integer}

### exchange_items
Performs an item exchange/crafting recipe. Consumes material items and creates result items. Matches against the target item's exchange_recipe. Atomic: either fully succeeds or fully rolls back.
- Parameters: player_id (string), app_id (integer), target_itemdef_id (integer), material_item_instance_ids (list[string])
- Returns: [InventoryItem...] (newly crafted items)
- Errors: PlayerNotFound, AppNotFound, ItemDefinitionNotFound, MaterialItemsNotFound, RecipeNotMatched, MaterialsNotConsumed

### set_item_trade_marketable_dates
Sets the tradable_after and marketable_after timestamps on an item (typically set on grant).
- Parameters: player_id (string), item_instance_id (string), tradable_after (string, ISO 8601, optional), marketable_after (string, ISO 8601, optional)
- Errors: InventoryItemNotFound

## Community Market

### create_market_listing
Creates a sell order for an item on the Community Market. Item must be marketable, marketable_after must have passed (or be null). Calculates steam_fee. Item state becomes "in_market_listing".
- Parameters: player_id (string), item_instance_id (string), price_cents (integer)
- Returns: MarketListing
- Errors: PlayerNotFound, InventoryItemNotFound, ItemNotMarketable, MarketableRestrictionActive, PriceBelowMinimum, ItemAlreadyListed

### create_buy_order
Creates a buy order (standing offer to purchase) for an item type. Player cannot buy items they listed. Deducts wallet balance for max purchase.
- Parameters: player_id (string), app_id (integer), itemdef_id (integer), price_cents (integer), quantity (integer, default 1)
- Returns: MarketListing
- Errors: InsufficientWalletBalance, InvalidPrice, SelfTradeNotAllowed, PriceBelowMinimum

### cancel_market_listing
Cancels an active sell or buy order. For sell orders, item state returns to "normal". For buy orders, wallet balance is refunded.
- Parameters: listing_id (string), player_id (string)
- Returns: updated MarketListing with status "cancelled"
- Errors: MarketListingNotFound, ListingNotOwnedByPlayer, ListingNotActive

### get_market_item_price
Returns the current price overview for an item type on the market.
- Parameters: app_id (integer), itemdef_id (integer)
- Returns: {lowest_sell_cents: integer, highest_buy_cents: integer, volume_24h: integer}

### get_market_order_book
Returns the buy and sell order book depth for an item type.
- Parameters: app_id (integer), itemdef_id (integer)
- Returns: {sell_orders: [{price, quantity}...], buy_orders: [{price, quantity}...]}

## Trading

### create_trade_offer
Creates a trade offer between two players. Validates all items are tradable, not in market listings, tradable_after passed. Items' state becomes "in_trade". Cannot trade with self.
- Parameters: sender_id (string), receiver_id (string), sender_items (list[string] — item_instance_ids), receiver_items (list[string]), message (string, optional)
- Returns: TradeOffer (status "pending")
- Errors: SenderNotFound, ReceiverNotFound, ItemNotFound, ItemNotTradable, TradeRestrictionActive, ItemAlreadyInTradeOrMarket, SelfTradeNotAllowed, ItemBelongsToWrongUser

### accept_trade_offer
Accepts a pending trade offer. Transfers ownership of all items. Updates states. Creates a trade hold if any item has remaining trade restriction.
- Parameters: trade_id (string), receiver_id (string)
- Returns: TradeOffer with status "accepted"
- Errors: TradeOfferNotFound, TradeNotPending, TradeNotByReceiver, ItemsNoLongerAvailable

### decline_trade_offer
Declines a trade offer. Releases all items from "in_trade" state.
- Parameters: trade_id (string), receiver_id (string)
- Returns: TradeOffer with status "declined"

### cancel_trade_offer
Cancels a pending trade offer sent by the player. Releases all items.
- Parameters: trade_id (string), sender_id (string)
- Returns: TradeOffer with status "cancelled"

### get_trade_history
Returns trade history for a player with pagination.
- Parameters: player_id (string), max_trades (integer, default 30), start_after_time (string, optional), navigating_back (boolean, default false)
- Returns: {trades: [TradeOffer...], total: integer}

## Game Servers

### create_game_server
Creates a dedicated game server account (GSLT) for an app. Developer must own the app. Max 1,000 servers per developer.
- Parameters: developer_id (string), app_id (integer), memo (string)
- Returns: GameServer with login_token (shown once)
- Errors: DeveloperNotFound, AppNotFound, DeveloperDoesNotOwnApp, GameServerLimitExceeded

### delete_game_server
Deletes a game server account. Irreversible.
- Parameters: server_id (string), developer_id (string)
- Returns: {deleted: true}
- Errors: GameServerNotFound, ServerNotOwnedByDeveloper

### query_game_server
Queries the status of a game server.
- Parameters: server_id (string)
- Returns: GameServer with current status and player count
- Errors: GameServerNotFound

### reset_server_token
Generates a new login token for a game server. Invalidates the old one.
- Parameters: server_id (string), developer_id (string)
- Returns: {new_login_token: string}
- Errors: GameServerNotFound, ServerNotOwnedByDeveloper

### get_server_list
Queries game server list by app_id with optional filters.
- Parameters: app_id (integer), filter (string, optional — e.g., "map", "server_name"), limit (integer, default 100)
- Returns: [GameServer...]

### report_server_online
(Called by the server) Reports a game server as online with current metadata.
- Parameters: login_token (string), ip_address (string), port (integer), max_players (integer, optional), server_name (string, optional), game_map (string, optional)
- Returns: updated GameServer

## Workshop

### create_workshop_item
Creates a new workshop/UGC item for an app.
- Parameters: player_id (string), app_id (integer), title (string), description (string, optional), preview_image_url (string, optional), tags (list[string], optional), visibility (string, default "public")
- Returns: WorkshopItem
- Errors: PlayerNotFound, AppNotFound, PlayerDoesNotOwnApp, TitleTooLong

### update_workshop_item
Updates a workshop item's metadata. Increments version.
- Parameters: item_id (string), player_id (string), title (string, optional), description (string, optional), preview_image_url (string, optional), tags (list[string], optional), visibility (string, optional)
- Returns: updated WorkshopItem
- Errors: WorkshopItemNotFound, ItemNotOwnedByPlayer

### subscribe_to_workshop_item
Subscribes a player to a workshop item (adds to their download queue).
- Parameters: player_id (string), item_id (string)
- Errors: PlayerNotFound, WorkshopItemNotFound, ItemNotPublished

### vote_workshop_item
Upvotes or downvotes a workshop item. One vote per player per item. Toggle.
- Parameters: player_id (string), item_id (string), vote (boolean — true=up, false=down)
- Returns: updated WorkshopItem with new vote counts

### search_workshop
Searches workshop items for an app.
- Parameters: app_id (integer), query (string, optional), tags (list[string], optional), sort (string, default "subscribers"), page (integer, default 1), per_page (integer, default 20)
- Returns: {data: [WorkshopItem...], total: integer}

## Sales & Discounts

### create_sale_event
Creates a promotional sale event. Validates no overlapping active sales for same apps.
- Parameters: name (string), type (string), app_ids (list[integer]), discount_percent (integer, must be <= max_discount_for_price), start_time (string, ISO 8601), end_time (string, ISO 8601)
- Returns: SaleEvent
- Errors: AppNotFound, DiscountExceedsMaximum, OverlappingSale, StartTimeMustBeFuture, EndTimeAfterStart

### activate_sale
Activates a scheduled sale. Applies discounts to packages (updates final_price_cents).
- Parameters: sale_id (string)
- Returns: updated SaleEvent with status "active"

### end_sale
Ends an active sale early. Restores original prices.
- Parameters: sale_id (string)
- Returns: updated SaleEvent with status "completed"

### list_sales
Lists sale events with filters.
- Parameters: status (string, optional), type (string, optional), active_only (boolean, default false)
- Returns: [SaleEvent...]

## Microtransactions

### init_microtransaction
Initiates an in-game purchase. Reserves funds in player's wallet (pending).
- Parameters: player_id (string), app_id (integer), amount_cents (integer), item_id (string, optional), recurring (boolean, default false)
- Returns: Microtransaction with status "initiated"
- Errors: PlayerNotFound, AppNotFound, InsufficientWalletBalance, PlayerDoesNotOwnApp

### finalize_microtransaction
Finalizes an initiated transaction. Deducts funds from wallet.
- Parameters: transaction_id (string)
- Returns: Microtransaction with status "finalized"
- Errors: MicrotransactionNotFound, NotInInitiatedState

### refund_microtransaction
Refunds a finalized transaction. Credits wallet.
- Parameters: transaction_id (string)
- Returns: Microtransaction with status "refunded"
- Errors: MicrotransactionNotFound, NotInFinalizedState

# 7. Complexity Design

## Resource Lifecycles & State Machines

### App State Machine
```
draft ──► review_pending ──► approved ──► released ──► retired
                │                │
                ▼                ▼
            rejected         (directly from draft)
                │
                ▼
             draft (re-submit)
```
- From "draft": only submit_for_review is allowed
- From "review_pending": approve (→ approved) or reject (→ rejected → resubmitable to draft)
- From "approved": release_app (→ released)
- From "released": retire_app (→ retired)
- From "retired": no forward transitions (permanent)
- Transition restrictions: cannot edit store-critical fields (name, type, is_free) when status >= "review_pending"; can update marketing content up to "approved"

### InventoryItem State Machine
```
normal ◄──► in_trade
normal ◄──► in_market_listing
normal ──► escrow (after trade accept with restriction)
escrow ──► normal (after restriction expires)
```
- Items in "in_trade" cannot be listed on market
- Items in "in_market_listing" cannot be traded
- Items in "escrow" are held post-trade until restrictions lift

### GameServer State Machine
```
offline ◄──► online
offline ──► expired (token unused > 90 simulated days)
online ──► banned (via SetBanStatus)
offline ──► banned
```
- Only "offline" servers can be deleted
- "online" servers must report periodically via report_server_online
- "expired" tokens can be regenerated via reset_server_token

### SaleEvent State Machine
```
scheduled ──► active ──► completed
active ──► completed (early end)
scheduled ──► cancelled
```
- "active" applies discounts; "completed" restores prices
- Discounts apply to package.final_price_cents temporarily

## Rules (Condition → Outcome Policies)

### Rule 1: Pricing Cooldown After Increase
When a package's base price is increased, no discount can be applied (via SaleEvent) for 30 simulated days from the price change date. This models Steam's "30-day discount cooldown after price increase" policy. Attempting to schedule a sale during the cooldown period fails with `PriceIncreaseCooldownActive`.

### Rule 2: 30-Day Release Price Lock
A newly released app cannot have its base price increased for 30 simulated days after release. This protects consumer expectations around launch pricing. Attempting `update_package_price` with a higher price during the lockout fails with `RecentReleasePriceLock`.

### Rule 3: Maximum Discount Tiers
The maximum discount percentage for a package is tiered based on its base price:
- $0.99 base: max 50% discount
- $1.99 base: max 75% discount
- $4.99+ base: max 90% discount
This models Steam's minimum transaction price floor rules. Creating a sale with discount_percent exceeding the limit fails with `DiscountExceedsMaximum`.

### Rule 4: App Ownership Required for Items
A player can only be granted inventory items for an app they own (have a license for at least one package containing the app). This prevents granting items for games not in the player's library. `grant_item` checks `check_ownership` and fails with `PlayerDoesNotOwnApp`.

### Rule 5: Review Requires Playtime
To submit a review for an app, the player must have at least 5 minutes of simulated playtime. This prevents review bombing from non-players. `submit_review` reads a `playtime_minutes` attribute (maintained as a separate counter per player per app, settable via a `record_playtime` utility) and fails with `InsufficientPlaytime` if < 5 minutes.

### Rule 6: Only One Review Per Player Per App
If a player submits a second review for the same app, it overwrites the existing review. The `created_at` date is preserved from the original; `updated_at` is refreshed.

### Rule 7: Developer Cannot Purchase Own Games
A developer account trying to purchase a package they created is rejected with `DeveloperCannotPurchaseOwn`. This models that developers receive free comp copies and do not buy from the storefront.

### Rule 8: Trade Cooldown on New Items
Newly granted items have a default `tradable_after` of 7 simulated days and `marketable_after` of 7 simulated days from grant time. This models Steam's "new item trade restriction" period. These can be overridden in the item definition or by setting dates explicitly.

### Rule 9: Market Fee Deduction
When a sell order is filled, a platform fee (steam_fee) is calculated as a percentage of the sale price. The seller receives `price_cents - steam_fee_cents`. The fee percentage depends on the game (simulated: 15% for most games, 5% for CS:GO/Dota 2-like titles).

### Rule 10: Self-Trade Prevention
A player cannot trade with themselves (sender_id == receiver_id) or buy their own market listings.

### Rule 11: Concurrent Active Sale Prevention
An app cannot be part of two active sales simultaneously. Creating/activating a sale that overlaps an existing active sale for the same app fails with `OverlappingSale`.

### Rule 12: Exchange Recipe Atomicy
When exchange_items runs, all material items must be consumed and all result items created in a single atomic operation. If any material is missing or any step fails, the entire exchange is rolled back with no partial state changes.

## Dependencies (Cross-Entity Checks)

### Dependency 1: DLC Requires Parent App
An app of type "dlc", "demo", or "soundtrack" cannot be created or released without a valid, released parent_app_id. The parent app must exist and be in "released" status.

### Dependency 2: Build Branch Consistency
A build can only be set on a branch if the build belongs to the same app_id as the branch. Mixing builds between apps is forbidden.

### Dependency 3: Review Depends on App Ownership
A player can only review an app they own. `submit_review` first calls `check_ownership` which must return true.

### Dependency 4: Item Grant Depends on App Ownership
As described in Rule 4, granting items requires the target player to own the app. Additionally, if the item definition has promo_rules, those rules must be satisfied:
- `owns:X` — player must have license for app X
- `ach:NAME` — player must have unlocked achievement NAME in the same app
- `played:X/M` — player must have at least M minutes playtime in app X
- `manual` — item must be explicitly requested with itemdef_id

### Dependency 5: Market Listing Depends on Item State
An item can only be listed on the market if its state is "normal". If it's "in_trade", "in_market_listing", or "escrow", listing fails with `ItemAlreadyInTradeOrMarket`.

### Dependency 6: Delete Game Server Requires Offline State
A game server can only be deleted if status is "offline". Active servers must be taken offline first (via a simulated `set_server_offline` utility that only the server can call).

### Dependency 7: Delete App Requires No Active Dependents
An app in "released" or "retired" status cannot be deleted if it has child apps (DLC, demos, soundtracks) referencing it as parent_app_id. All child apps must first be retired or deleted.

### Dependency 8: Trade Offer Validation
When creating a trade offer, all items must:
- Belong to the player offering them
- Be in "normal" state
- Have tradable flag = true
- Have tradable_after timestamp passed (or null)

### Dependency 9: Sale Activation Checks
Before activating a sale, the system verifies that for each app in the sale, no overlapping sale exists. Also verifies that at least one app in the sale is released.

### Dependency 10: Package References App
A package cannot be deleted if any player has an active license for it (licenses referencing the package_id). The package's status can be set to "disabled" instead.

## Constraints (Field-Level or Structural Limits)

### Constraint 1: App Name Uniqueness Per Developer
App name must be unique within a developer's catalog. Case-insensitive comparison. Max 200 chars. Regex: `[a-zA-Z0-9_\-: ]+`.

### Constraint 2: ItemDef ID Range
Item definition IDs must be between 1 and 999,999 (exclusive of 1,000,000 and above, which are reserved for workshop-generated items).

### Constraint 3: Max Achievements Per App
An app can have at most 10,000 achievement definitions.

### Constraint 4: Max Leaderboards Per App
An app can have at most 2,000 leaderboard definitions.

### Constraint 5: Max Workshop Items Per Player Per App
A player can create at most 1,000 workshop items per app.

### Constraint 6: Max Game Servers Per Developer
A developer can have at most 1,000 game server accounts across all apps.

### Constraint 7: Price Minimum
The minimum base price for any package is the equivalent of $0.99 USD. The minimum possible transaction price (after max discount) is 50% of that floor, i.e., equivalent to $0.49 USD.

### Constraint 8: Review Text Length
Review text is limited to 10,000 characters. Titles are not supported (Steam reviews are titleless).

### Constraint 9: Item Bundle/Generator Depth
Bundles and generators cannot be nested more than 5 levels deep. A master generator → generator → item is allowed, but deeper nesting is rejected.

### Constraint 10: Max Items Per Trade
A trade offer can contain at most 100 items total (sum of both sides).

### Constraint 11: Max Package Apps
A package can contain at most 100 apps.

### Constraint 12: Wallet Maximum
A player's wallet_balance_cents cannot exceed 2,000,000,000 cents ($20M).

### Constraint 13: Sale Duration Limits
Seasonal sales last at most 14 days. Daily deals last exactly 24 hours. Weekend deals last exactly 72 hours. Themed festivals last at most 11 days. Free weekends last at most 96 hours.

### Constraint 14: Build Depot Name Requirements
Each depot in a build must have a non-empty name and size_bytes >= 0. At least one depot per build is required.

# 8. Reference Data

## Genres (10 entries)
| Genre Code | Display Name |
|---|---|
| action | Action |
| adventure | Adventure |
| casual | Casual |
| indie | Indie |
| rpg | RPG |
| simulation | Simulation |
| strategy | Strategy |
| sports | Sports |
| racing | Racing |
| horror | Horror |

## Categories (10 entries)
| Category Code | Display Name |
|---|---|
| single_player | Single-player |
| multi_player | Multi-player |
| pvp | PvP |
| co_op | Co-op |
| online | Online |
| steam_achievements | Steam Achievements |
| steam_cloud | Steam Cloud |
| steam_workshop | Steam Workshop |
| controller_support | Controller Support |
| vr_support | VR Support |

## Platforms (3 entries)
| Code | Name |
|---|---|
| windows | Windows |
| mac | Mac OS |
| linux | Linux / SteamOS |

## App Types (6 entries)
| Code | Description |
|---|---|
| game | Full Game |
| dlc | Downloadable Content |
| demo | Playable Demo |
| soundtrack | Soundtrack / Music |
| tool | Software / Tool |
| video | Video / Series |

## Currencies (10 entries for reference)
| Code | Name | Symbol |
|---|---|---|
| USD | US Dollar | $ |
| EUR | Euro | € |
| GBP | British Pound | £ |
| JPY | Japanese Yen | ¥ |
| BRL | Brazilian Real | R$ |
| RUB | Russian Ruble | ₽ |
| CNY | Chinese Yuan | ¥ |
| KRW | South Korean Won | ₩ |
| INR | Indian Rupee | ₹ |
| CAD | Canadian Dollar | C$ |

## Price Categories (7 predefined tiers)
| Category | USD Cents |
|---|---|
| 1 | 99 |
| 2 | 199 |
| 3 | 499 |
| 4 | 999 |
| 5 | 1999 |
| 6 | 2999 |
| 7 | 4999 |

## Item Types (5 entries)
| Type | Description |
|---|---|
| item | Standard inventory item |
| bundle | Expands into multiple items on grant |
| generator | Randomly selects one item from weighted list |
| playtimegenerator | Generator triggered by playtime |
| tag_generator | Applies tags to item instances |

## Sale Types (6 entries)
| Type | Max Duration |
|---|---|
| seasonal | 14 days |
| themed_festival | 11 days |
| daily_deal | 24 hours |
| weekend_deal | 72 hours |
| free_weekend | 96 hours |
| publisher_weekend | 72 hours |

## Controller Support Levels (3 entries)
| Value | Meaning |
|---|---|
| none | No controller support |
| partial | Partial controller support |
| full | Full controller support |

## Default Achievement Rate Examples (10 entries for global_unlock_percent)
| Achievement | Typical % |
|---|---|
| Started the game | 95.2 |
| Complete first level | 72.8 |
| Complete the game | 22.3 |
| Complete on hard difficulty | 8.7 |
| Collect all items | 3.1 |
| Speedrun under 1 hour | 1.2 |
| Multiplayer win | 45.6 |
| Reach max level | 15.4 |
| Find secret area | 12.9 |
| Complete all side quests | 5.8 |

# 9. Sources

| URL | What It Contributed |
|---|---|
| `partner.steamgames.com/doc/webapi` | Complete listing of Steamworks Web API interfaces — confirmed all major subsystems (IGameServersService, IEconService, ISteamMicroTxn, IStoreService, ISteamApps, IPlayerService, IWorkshopService, ISteamUserStats, ISteamLeaderboards) |
| `partner.steamgames.com/doc/store/pricing` | Pricing rules: 37 currencies, minimum price thresholds ($0.99 floor, 50% min transaction), 30-day discount cooldown after price increase, max discount tiers by base price, release price lock |
| `partner.steamgames.com/doc/store/application/dlc` | DLC app relationship: parent app required, DLC visibility rules |
| `partner.steamgames.com/doc/store/application/bundles` | Bundle mechanics: cross-developer bundles, package pricing |
| `partner.steamgames.com/doc/store/application/packages` | Package types: standard, deluxe, auto-grant |
| `partner.steamgames.com/doc/features/inventory/schema` | Item definition schema: itemdefid, type, bundle/gen format, exchange recipes (crafting), promo rules, pricing fields, marketable/tradable flags, drop limits, tag generators, auto_stack, purchase_limit |
| `partner.steamgames.com/doc/features/inventory/webfunctions` | Inventory web API methods: GetInventoryItemsWithDescriptions, exchange flow, grant flow |
| `partner.steamgames.com/doc/webapi/igameserversservice` | GSLT management: CreateAccount, DeleteAccount, GetAccountList, QueryLoginToken, ResetLoginToken, SetBanStatus, account limits (1,000 per developer) |
| `partner.steamgames.com/doc/features/microtransactions` | Microtransaction flow: InitTxn, FinalizeTxn, RefundTxn, recurring billing support |
| `partner.steamgames.com/doc/store/review_process` | Store review process: submission requirements, approval workflow |
| `steamapi.xpaw.me/IStoreService` | Store service API: GetAppList, GetAppInfo, GetDiscoveryQueue |
| `steamapi.xpaw.me/IEconService` | Economy service: GetAssetClassInfo, GetTradeHistory, GetInventoryItemsWithDescriptions, trade history pagination |
| `steamapi.xpaw.me/ISteamApps` | App management: GetAppBetas, GetAppBuilds, SetAppBuildLive, GetPartnerAppListForWebAPIKey, branch management |
| `steamapi.xpaw.me/ISteamUserStats` | Achievement/stats: GetPlayerAchievements, GetSchemaForGame, SetAchievement, leaderboards |
| `steamapi.xpaw.me/IGameServersService` | Detailed game server API: CreateAccount parameters (appid, memo), GetServerList with filter, IP queries |
| `partner.steamgames.com/doc/features/achievements` | Achievement definition: api_name, display_name, description, hidden, global_unlock_percent |
| `steamcommunity.com/market/itemordershistogram` (via search) | Market order book structure: buy/sell sides, price levels, quantities |
| `docs.steamapis.com/steam/inventory` | Inventory response shape: assets (list of owned items with appid, contextid, assetid, classid, instanceid, amount) and descriptions (resolved item metadata) |
| `stackoverflow.com/questions/69789860` | Community market endpoints: itemordershistogram, priceoverview, pricehistory |
| `partner.steamgames.com/doc/features/multiplayer/game_servers` | Game server architecture: Steam Game Servers, GSLT authentication, query protocol |
| `partner.steamgames.com/doc/features/workshop` | Workshop item lifecycle: create, update, versioning, tags, visibility levels |
| `partner.steamgames.com/doc/webapi/isteamapps` | Partner app listing: GetPartnerAppListForWebAPIKey with type_filter parameter |