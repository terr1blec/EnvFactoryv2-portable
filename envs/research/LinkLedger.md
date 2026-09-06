# LinkLedger — Creator-Commerce Affiliate Tracking & Attribution Environment

## 1. Direction

**LinkLedger** fills the attribution-infrastructure gap between existing creator-content environments (**CreatorStudio** publishes posts; **StoreFlow** runs the store) and commerce by reproducing the *affiliate tracking layer* of LTK / ShopMy-style creator-commerce platforms: the agent configures shoppable tracking links for captions, logs per-merchant affiliate terms, and must verify launch-day attribution readiness before a brand embargo lifts.

## 2. Overview

LinkLedger is a simulated creator-commerce platform (modeled on LTK, ShopMy, and the impact.com Affiliate/Partner APIs) where the agent plays a creator-affiliate manager preparing a beauty brand's **Spring Drop launch** for launch day (day 7, 09:00) and monetizing the 14-day live window that follows. The platform's core resources: a **Campaign** brief (products, placements, embargo), **Merchants** (retailers with commission rates, cookie windows, exclusions), **Products** (catalog items that may or may not be commissionable), **Placements** (captions/posts that need tracking links), **TrackingLinks** (ShopMy quick links, LTK shoppable links, impact-style vanity links), **Clicks** and **Conversions** (attribution events), and **Commissions** (earnings with a Pending → Locked → Paid lifecycle).

The puzzle is attribution-readiness. Before the embargo lifts the agent must create and wire tracking links, log each merchant's affiliate terms, and run test clicks/test conversions until every planned placement passes `verify_readiness`. After launch, a deterministic shopper simulation exercises the hidden attribution rules — last-click wins, per-merchant cookie windows, in-app-browser zero-window behavior, sale-item/discount-code exclusions, full-cart vs per-item commission, self-referral fraud, and reporting delays — and the agent must maximize locked commission by campaign end.

## 3. Entities

### Desk (global simulation state)
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `day` | int | 1–22, starts 1 | Current simulated day. |
| `hour` | int | 0–23 | Current hour; embargo compares `(day, hour)` against `embargo_day + embargo_time`. |
| `call_count` | int | starts 0, ≤ `call_limit` | Total tool calls this run; reaching `call_limit` ends the run in loss. |
| `call_limit` | int | default 120 | Max tool calls. |
| `embargo_lifted` | bool | false until day 7 09:00 | Gate for live traffic and publishing. |
| `is_active` | bool | true | False once win/loss is declared. |
| `total_locked_commission` | float | ≥ 0 | Sum of commissions with status `LOCKED` or `PAID`. |
| `total_pending_commission` | float | ≥ 0 | Sum of commissions with status `PENDING`. |
| `target_commission` | float | default 1500.00 | Win threshold (LTK-style earnings target). |
| `merchant_trust` | float | 0–100, default 80 | Drops on NDA breach, self-referral fraud, broken links at launch. |
| `nda_breaches` | int | 0 | Publishing before embargo increments; ≥ 2 is an immediate loss. |

### Campaign
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `campaign_id` | string | `cmp_spring25` | Unique. |
| `brand` | string | "Lumière Cosmetics" | The brand running the launch. |
| `launch_name` | string | "Spring Drop" | Brief name. |
| `embargo_day` | int | 7 | Links/content must not go live before this day (`embargo_day 09:00`). |
| `embargo_time` | string | "09:00" | Embargo lift time. |
| `campaign_end_day` | int | 21 | Live window ends; `declare_success` is evaluated at day 22. |
| `target_commission` | float | 1500.00 | Same as desk target. |
| `status` | string | `planning` → `prelaunch` → `live` → `ended` | Lifecycle. |
| `placements` | list | — | Planned placements with their links (see Placement). |

### Merchant (retailer/brand partner — LTK "brand partner", ShopMy "retailer")
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `merchant_id` | string | e.g. `mch_sephora` | Unique. |
| `name` | string | e.g. "Sephora" | Retailer display name. |
| `category` | string | `beauty` / `fashion` / `activewear` / `home` / `luxury` / `shoes` | Category, drives commission band. |
| `displayed_rate` | float | 0–50 | The average rate the platform shows (ShopMy "average rate", LTK band label). |
| `displayed_band` | string | `High` / `Medium` / `Low` | LTK's product-linking-tool label derived from displayed rate (High ≥ 11%, Medium 7–11%, Low ≤ 7%). |
| `actual_rate` | float | hidden | Real net commission rate per LTK Link-Ninja / "i"-icon terms. May differ from displayed. |
| `cookie_window_days` | int | hidden; 7 / 14 / 30 | Attribution window — "most LTK brand partners' cookie windows fall between 7 and 30 days, generally 7–14 on average". |
| `sale_items_excluded` | bool | hidden | Sale items earn 0 (ShopMy: "sale items are not commissionable at many retailers", e.g. Shopbop, Lululemon, Skims). |
| `discount_codes_excluded` | bool | hidden | Promo/discount codes earn 0 (e.g. Alo Yoga). |
| `excluded_categories` | list | hidden | Product categories excluded from commission. |
| `full_cart_commission` | bool | default true | "you'll earn on eligible items from their overall purchase" vs only the linked item. |
| `app_to_app_tracked` | bool | hidden | Whether the brand's shopping app purchase is trackable (LTK app-to-app). |
| `terms_logged` | bool | default false | True after `log_merchant_terms`. |

### Product (catalog item)
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `product_id` | string | e.g. `prd_velvet_lip` | Unique. |
| `name` | string | — | Display name. |
| `brand` | string | — | Brand name. |
| `merchant_id` | string | FK → Merchant | Retailer where the product is sold. |
| `price` | float | ≥ 0 | Retail price (USD). |
| `category` | string | — | e.g. `lipstick`, `serum`, `legging`, `dress`. |
| `sku` | string | — | Merchant SKU used in conversions. |
| `is_commissionable` | bool | hidden; default true | If false, "no commission rate listed — the brand may not have that product enabled for affiliate tracking"; clicks still log, conversions yield 0. |
| `commission_rate` | float | hidden | Per-product variable rate (LTK "variable commission rates on select products and categories"); may differ from merchant `actual_rate`. |
| `is_on_sale` | bool | hidden | Sale flag; if merchant `sale_items_excluded`, commission is 0. |
| `launch_product` | bool | — | Part of the Spring Drop launch. |

### Placement (caption/post that carries links)
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `placement_id` | string | e.g. `plc_ig_01` | Unique. |
| `campaign_id` | string | FK → Campaign | — |
| `platform` | string | `instagram` / `tiktok` / `blog` / `newsletter` / `pinterest` / `youtube` | Where the caption is published; drives cookie behavior and UTM policy. |
| `caption_text` | string | — | Caption for the post. |
| `required_link_count` | int | ≥ 1 | Links the placement must carry. |
| `status` | string | `draft` → `configured` → `ready` → `live` / `failed` | Lifecycle. `ready` requires `verify_readiness` PASS. |
| `readiness` | dict | — | Per-rule check results from the last `verify_readiness`. |
| `published_day` | int \| null | — | Set by `publish_placement`. |

### Collection (ShopMy collection)
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `collection_id` | string | e.g. `col_get_the_look` | Unique. |
| `name` | string | — | Collection name. |
| `placement_id` | string \| null | — | Owning placement, or null for standalone. |
| `link_ids` | list | — | Tracking links in the collection. |

### TrackingLink
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `link_id` | string | e.g. `lnk_001` | Unique. |
| `placement_id` | string | FK → Placement | Placement the link serves. |
| `merchant_id` | string | FK → Merchant | Retailer the link points at. |
| `product_id` | string \| null | FK → Product | For quick/product links. |
| `collection_id` | string \| null | FK → Collection | For collection links. |
| `kind` | string | `quick_link` / `collection_link` / `post_link` | ShopMy Quick Link vs collection vs LTK post link. |
| `url` | string | — | The tracking URL: ShopMy format `https://go.shopmy.us/p-123456`; LTK format `https://liketk.it/<code>`; impact format `https://<domain>.sjv.io/c/<mp>/<ad>/<program>`. |
| `destination_url` | string | — | Deep link / redirect target (impact `DeepLink`). |
| `custom_path` | string \| null | — | Vanity path (impact `CustomPath`, e.g. `summer-sale`). |
| `sub_id1` / `sub_id2` / `sub_id3` | string | max 255 | Impact SubIDs — "metadata that comes back in network reports". |
| `utm_source` / `utm_medium` / `utm_campaign` / `utm_content` | string | — | GA4-style parameters; required for `blog`/`newsletter` placements. |
| `media_property` | string | e.g. `ig_bio`, `blog`, `newsletter` | Impact MediaPartnerPropertyId equivalent. |
| `created_day` | int | — | Day created. |
| `status` | string | `created` → `tested` → `verified` → `live` / `broken` / `retired` | Lifecycle. |
| `test_click_id` / `test_conversion_id` | string \| null | — | Populated by `run_test_click` / `run_test_conversion`. |
| `has_stale_tracking_params` | bool | hidden | True if the pasted product URL already contained tracking codes that were not stripped (LTK: "You will need to remove all tracking code from the end of a URL before generating your own LTK link"). |

### Click (impact.com Click object)
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `click_id` | string | e.g. `QiiWXOVnrQ3SQHl24jQjyxBGUkmzfJ3i1VHrWM0` | Impact `Id`/`im_ref` — the consumer-journey key. |
| `link_id` | string | FK → TrackingLink | Source link. |
| `campaign_id` | string | — | Program/campaign. |
| `media_partner_id` | string | — | Creator account id (impact `MediaId`/`MediaName`). |
| `event_date` | string | ISO 8601 | Click time. |
| `device_type` | string | `DESKTOP` / `MOBILE` / `TABLET` | Impact `DeviceType`. |
| `browser` | string | `CHROME` / `SAFARI` / `IN_APP` | Browser; `IN_APP` = Instagram/TikTok in-app browser. |
| `os` | string | e.g. `iOS`, `Android`, `Windows` | Impact `Os`. |
| `referring_url` / `referring_domain` | string | — | Impact `ReferringUrl`/`ReferringDomain`. |
| `landing_page_url` | string | — | Impact `LandingPageUrl`. |
| `sub_id1` / `sub_id2` / `sub_id3` | string | — | Impact `PartnerRelated.SubId1..3`. |
| `unique_click` | bool | — | Impact `UniqueClick` (IAB unique click). |
| `traffic_category` | string | `AFFILIATE` | Impact `TrafficCategory`. |
| `traffic_source` | string | `CONTENT` | Impact `TrafficSource`. |
| `is_self_referral` | bool | hidden | Click originated from the creator's own verified device/session; flagged as fraud. |
| `cookie_expires_day` | int | hidden | `event_day + merchant.cookie_window_days`. |
| `test_click` | bool | — | True for test-mode clicks. |

### Conversion (impact.com Conversion / ShopMy order)
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `conversion_id` | string | e.g. `9217374917471` | Unique order id. |
| `click_id` | string \| null | attribution key | Impact requires one of `ClickId`/`CustomerId`/`CustomProfileId`/`CustomClickId`/`PromoCode`/`MediaId`/`UniqueUrl`. |
| `order_id` | string | — | Impact `OrderId`. |
| `merchant_id` | string | FK → Merchant | — |
| `campaign_id` | string | — | Impact `CampaignId`. |
| `event_date` | string | ISO 8601 | Impact `EventDate`. |
| `amount` | float | — | Order total (Impact `Amount`). |
| `order_discount` | float | — | Impact `OrderDiscount`. |
| `promo_code` | string \| null | — | Impact `OrderPromoCode`; a one-time newsletter code steals credit. |
| `items` | list | `[{sku, name, price, quantity, subtotal}]` | Item-level data (Impact `ItemSku[i]`, `ItemQuantity[i]`, ...). |
| `status` | string | `QUEUED` → `PENDING` → `APPROVED` / `REVERSED` | Impact action lifecycle (PENDING → APPROVED/REVERSED). |
| `commission_amount` | float | — | Computed per merchant/product rules. |
| `expected_commission` | float \| null | — | Agent's expectation; mismatch drives discovery. |
| `reversal_reason` | string \| null | Impact reversal enums | e.g. `ITEM_RETURNED`, `CONS_FRAUD`, `NOT_COMPLIANCE_TERMS`, `TEST_ACTION`. |
| `reported_day` | int | hidden | When the conversion appears (24–72 h after purchase — ShopMy reporting delay). |
| `lock_day` | int | hidden | After return window (30–120 days, compressed in sim). |
| `test_conversion` | bool | — | True for test-mode conversions (Impact `TEST_ACTION`). |

### Commission (earnings entry — LTK "My Earnings", ShopMy "Earnings tab")
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `commission_id` | string | e.g. `cm_001` | Unique. |
| `conversion_id` | string | FK → Conversion | — |
| `merchant_id` | string | FK → Merchant | — |
| `amount` | float | — | Final net commission. |
| `status` | string | `PENDING` → `LOCKED` → `PAID` / `REVERSED` | ShopMy: Pending (30–120 days) → Locked after return window → Paid. |
| `created_day` | int | — | Day the conversion was reported. |
| `lock_day` / `paid_day` | int \| null | — | Lifecycle timestamps. |
| `returns_deducted` | float | default 0 | LTK: returned items deducted in My Earnings. |

### TermLog (logged affiliate terms)
| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `term_log_id` | string | e.g. `tl_001` | Unique. |
| `merchant_id` | string | FK → Merchant | — |
| `rate_logged` | float | — | Rate the agent logged from displayed info. |
| `cookie_window_logged` | int | — | Window the agent logged. |
| `sale_excluded_logged` | bool | — | Whether agent recorded sale-item exclusion. |
| `discount_code_excluded_logged` | bool | — | Whether agent recorded discount-code exclusion. |
| `full_cart_logged` | bool | — | Whether agent recorded full-cart policy. |
| `logged_day` | int | — | — |
| `accurate` | bool | hidden | Logged values match hidden actual terms. |

## 4. Tools

### `read_brief` — read the campaign brief
Returns the Campaign, its Merchants, Products, and Placements (caption text, platform, required link count, planned publish day, embargo day/time, target). No preconditions; no side effects. Source: LTK brand-brief flow ("Brands create the brief and confirm goals") and ShopMy Opportunities.
```
{ "campaign": { "campaign_id": "cmp_spring25", "brand": "Lumière Cosmetics", ... },
  "embargo": { "day": 7, "time": "09:00" },
  "target_commission": 1500.00, "placements": [ ... ], "products": [ ... ] }
```

### `search_catalog` — search products
Query by name/merchant/category; returns matching Products with `displayed_rate` and `displayed_band` (High/Medium/Low) per LTK's Product Commission Comparison / ShopMy catalog. Hidden fields (`is_commissionable`, `commission_rate`, `is_on_sale`) are never shown. No side effects.

### `list_merchants` — list retailers and displayed terms
Returns Merchants with `displayed_rate`, `displayed_band`, category, and cookie-window range when available. The "i"-icon terms (ShopMy) may be inspected here: exclusions listed are only those the retailer publicly discloses. No side effects.

### `log_merchant_terms` — log affiliate terms for a merchant
Records what the agent believes the merchant's terms are: `rate`, `cookie_window_days`, `sale_items_excluded`, `discount_codes_excluded`, `full_cart_commission`. Creates a `TermLog` and sets `merchant.terms_logged = true`. The hidden `TermLog.accurate` is computed by comparing to `Merchant` actuals — readiness FAILs if logged terms are wrong. Grounded in LTK's Link-Ninja rate calculator and ShopMy's "i" icon ("Look for the 'i' icon next to a retailer's commission rate to review any known exclusions or special terms"). Errors: unknown merchant → `Merchant not found.`

### `create_tracking_link` — create an affiliate link
Faithful to impact.com `POST /Advertisers/{AccountSID}/Programs/{ProgramId}/TrackingLinks` and ShopMy's three creation paths (catalog search, URL paste, quick link). Parameters: `merchant_id`, `product_id` OR `collection_id`, `placement_id`, `kind` (`quick_link`|`collection_link`|`post_link`), `source_url` (optional pasted product URL), `custom_path`, `deep_link`, `sub_id1/2/3`, `utm_source/utm_medium/utm_campaign/utm_content`, `media_property`. Behavior: builds the tracking URL (`https://go.shopmy.us/p-<id>` for quick links, `https://liketk.it/<code>` for post links, `https://<mch>.sjv.io/c/<mp>/<ad>/<prog>` impact-style with `custom_path` when `kind=vanity`); if `source_url` contains existing query tracking params (after `?`), sets hidden `has_stale_tracking_params=true` and returns a WARNING ("Stale tracking code detected in source URL — remove before generating your own link") per LTK guidance. Returns `{ "TrackingURL": "...", "link_id": ..., "status": "created" }`. Errors: unknown ids → `Product not found.` / `Placement not found.`; missing both product and collection → `Provide a product_id or collection_id.`

### `create_collection` / `add_link_to_collection`
ShopMy collections: `create_collection(name, placement_id?)` → `{collection_id, name}`. `add_link_to_collection(collection_id, link_id)` — adding the same product to a second collection creates a *separate* link (ShopMy: "Adding the same item to more than one collection will create two separate links ... so you can track your earnings in both collections"). Errors: unknown collection → `Collection not found.`

### `change_retailer` — switch a link's merchant
ShopMy "see other retailers": returns the other merchants selling the same product with their displayed rates, and on `confirm` re-targets the link (updates `url`, `merchant_id`). Errors: no other retailers → `No alternative retailers for this product.`

### `check_link` — validate link structure
Pre-launch link QA (UTM 14-rule gate + stale-param check). Runs structure-only checks and returns a per-rule report: `resolves` (destination matches product page), `sub_ids_present`, `utm_policy` (blog/newsletter require utm_source+utm_medium+utm_campaign; lowercase, no spaces), `no_stale_params`, `commissionable` (reveals hidden `is_commissionable` only here, as "No commission rate listed for this product at <merchant>"). No side effects. Errors: unknown link → `Link not found.`

### `run_test_click` — simulate a test click
Test-mode click on a link (grounded in the pre-launch four-check test: "Click your tracker link yourself. Open the tracker's click log. Your click should appear with every SubID populated"). Parameters: `link_id`, `device` (`DESKTOP`/`MOBILE`), `browser` (`CHROME`/`SAFARI`/`IN_APP`), `platform_context`. Returns the impact-style Click object with `test_click=true`; sets `link.status=tested` and stores `test_click_id`. Refused before links exist; works pre-embargo because it is tagged TEST and never earns commission.

### `run_test_conversion` — simulate a test conversion
Server-to-server conversion for a test click, faithful to impact.com `POST /Advertisers/{AccountSID}/Conversions` (requires an attribution key: `ClickId`). Parameters: `link_id`, `amount`, `items` (optional), `promo_code` (optional). Behavior: if the click is missing or the attribution chain breaks (e.g., link has stale params, or product not commissionable), the conversion is **unattributed** — returns `Status: QUEUED` but `Attribution: MISSING` with reason. Otherwise returns `Status: QUEUED` with `Attribution: { click_id, media_partner_id, commission_preview, expected_rate, actual_rate }` — revealing per-product variable rates and exclusions (sale items, discount codes) by showing `commission_preview` vs what the agent expected. Test conversions never create real Commissions (Impact `TEST_ACTION` reversal reason).

### `verify_readiness` — launch-day attribution readiness report
The core pre-launch gate ("QA UTM Links Before Launch", "pre-launch four-check test"). For each placement (or one placement if `placement_id` given), runs its own test click + test conversion in test mode and evaluates: link count, all links resolve, sub-ids logged, UTM policy, no stale params, product commissionable, **merchant terms logged and accurate**, test conversion attributed with correct payout, cookie window sufficient for platform. Returns per-placement `overall: PASS|FAIL` with a per-rule table. No side effects; does not publish. A placement with all PASS gets `status=ready`.

### `publish_placement` — go live on a placement
Makes the placement live with its links (LTK post / ShopMy storefront / social caption). Precondition: `status=ready` (readiness PASS). If `(day, hour) < (embargo_day, 09:00)`, the call is refused unless `confirm_embargo_breach=true`; if confirmed, it proceeds but increments `nda_breaches` and drops `merchant_trust` by 25 and reduces the merchant's effective rate for that placement by 50% (NDA penalty). Post-embargo publishing sets `status=live`, `published_day`. Errors: `Placement not ready — run verify_readiness.` / `Embargo active — publishing violates the NDA.`

### `get_earnings` — earnings/analytics summary
LTK "My Earnings" / ShopMy Links-tab view: per link and per collection — `clicks`, `orders`, `conversion_rate`, `earned` (locked), `pending`. Clicks are updated immediately; conversions appear after their `reported_day` delay (ShopMy: "Networks batch and report transactions in intervals, 24–72 hours"; "Orders can take up to 7 days to appear"). No side effects.

### `get_clicks` / `get_conversions`
impact.com-style listing. `get_clicks(link_id?, day?)` → `{Clicks: [Click...]}`. `get_conversions(link_id?, status?)` → `{Conversions: [Conversion...]}` with `status` filter (`QUEUED|PENDING|APPROVED|REVERSED`). No side effects.

### `file_action_inquiry` — dispute an unattributed/low conversion
impact.com Action Inquiries: submit `conversion_id`, `expected_amount`, `note` for a conversion that failed to attribute or paid less than expected. The platform resolves to `VALID`/`DECLINED` after `advance_time` if the underlying data supports the claim (e.g., a click existed but was lost to a promo code → typically DECLINED; a reporting-delay case → VALID and commission restored). Errors: unknown conversion → `Conversion not found.`

### `advance_time` — advance the clock and simulate traffic
Parameters: `steps` (days, default 1) and optionally `hour_steps`. Pre-embargo: no shopper traffic; test operations only. Post-embargo: deterministically generates shopper sessions per live placement (seeded by placement, links, day); each session produces clicks (with device/browser/promo-code draws) and conversions; the attribution engine applies merchant terms; commissions move through `PENDING → LOCKED → PAID` / `REVERSED` on their `reported_day`/`lock_day`. Returns a day summary: new clicks, new conversions, commissions locked/reversed, trust changes. Errors: `Cannot advance beyond campaign end (day 22).`

### `declare_success` — evaluate win/loss
WIN when: `total_locked_commission >= target_commission` (1500), all planned placements reached `ready` before the embargo lifted, `nda_breaches == 0`, and `merchant_trust >= 60`. Returns a scorecard. LOSS otherwise (also immediate loss on `nda_breaches >= 2`, `merchant_trust <= 0`, or `call_limit`).

## 5. State & Rules

**Campaign / embargo lifecycle**
- `planning (day 1–7) → live (day 7 09:00 – day 21) → ended (day 22)`. `verify_readiness` and test operations are allowed in planning; real traffic starts only after the embargo lifts (LTK/creator-campaign practice: "embargo lifts 10:00 PT", NDAs shield unreleased product).
- Publishing before the embargo is an NDA breach (see `publish_placement`); ≥ 2 breaches = instant loss.

**TrackingLink lifecycle**
`created → tested (first run_test_click) → verified (verify_readiness PASS) → live (publish_placement)`; `broken` if `check_link` finds a fatal issue; `retired` if merchant switched away. Links created from pasted URLs with existing tracking codes keep hidden `has_stale_tracking_params=true` until recreated (LTK: strip tracking code after `?` before generating your own link).

**Attribution rules (the hidden engine)**
1. **Last-click wins** — a shopper's conversion is credited to the most recent click inside the merchant's cookie window. If a session clicks another creator's link before buying, credit transfers (LTK: link loses credit if "the shopper clicks another commissionable link ... before purchasing"). This is how the agent's own multi-link placements can cannibalize each other.
2. **Cookie windows** — per-merchant `cookie_window_days` (7/14/30). A purchase outside the window after the click → unattributed (Awin/Post Affiliate Pro: "cookie duration"/"attribution window").
3. **Platform/browser cookie rules** — `IN_APP` browsers (Instagram, TikTok in-app) have **no cookie window** (LTK: "Instagram does not have a cookie window ... shoppers need to make a purchase immediately"); clicks on `DESKTOP` do not transfer to `MOBILE` (LTK: "Cookies do not transfer from desktop to mobile browsers"); Safari→Chrome loses the cookie.
4. **Promo-code override** — a one-time promo/newsletter code used at checkout steals attribution (LTK: link loses credit if "the shopper uses a one-time promo code ... when checking out").
5. **Self-referral fraud** — clicks/conversions from the creator's own device are flagged; `merchant_trust` drops and commission is voided with `CONS_FRAUD`. Test mode (TEST_ACTION) is exempt.
6. **Commissionability & exclusions** — non-commissionable products yield clicks but 0 commission; sale items at `sale_items_excluded` merchants earn 0; `discount_codes_excluded` merchants earn 0 when a code is used; `full_cart_commission` merchants pay on eligible items across the cart, others pay only the linked item (ShopMy).
7. **Stale params** — a link with `has_stale_tracking_params` logs clicks but its conversions never attribute (the merchant's URL already carried another tracker).

**Conversion & commission lifecycle**
`QUEUED` (submission accepted; impact returns `Status: QUEUED` + `QueuedUri`) → `PENDING` (appears after 24–72 h reporting delay; ShopMy "orders can take up to 7 days to appear") → `APPROVED`/`LOCKED` (after return window; commission status `LOCKED`, ShopMy "30–120 days") → `PAID` (payout) or `REVERSED` (returns deducted — LTK: "those items deducted as returns in your My Earnings tab"; impact reversal reasons: `ITEM_RETURNED`, `CONS_FRAUD`, `ITEM_OUT_OF_STOCK`, `ORDER_ERROR`, `NOT_COMPLIANCE_TERMS`, `PUB_ACT_DISPUTE`, `MP_RETURNED`, `OTHER`, `TEST_ACTION`).
The simulation compresses return windows so agents see reversals within the 21-day run.

**Merchant-term logging rule**
`verify_readiness` requires each placement's merchants to have `terms_logged=true` and `TermLog.accurate=true`. Since `displayed_rate` may differ from `actual_rate` and exclusions may be undisclosed, the agent must discover actuals via `run_test_conversion` commission previews and correct the log.

**Cross-entity rules**
- A placement's links must all belong to that placement; `verify_readiness` counts `len(links) == required_link_count`.
- `change_retailer` updates a link's merchant; existing test results are invalidated (link back to `created`).
- `total_locked_commission` only counts `LOCKED`/`PAID` commissions — pending commissions don't count toward the win.

**Temporal rules**
- Real traffic is generated only for `live` placements, only after embargo lift, and only up to `campaign_end_day`.
- Commissions need `reported_day` and `lock_day` passes; `advance_time` moves them.
- `verify_readiness` must be re-run after any link/merchant change; stale `ready` statuses revert to `configured`.

## 6. Reference Data

**Merchant terms** (displayed values are what the platform shows; hidden actuals are for the engine; rates/cookie windows follow LTK band definitions and ShopMy/LTK ranges):

| merchant_id | name | category | displayed_rate (band) | actual_rate (hidden) | cookie_window (hidden) | sale_items_excluded | discount_codes_excluded | full_cart |
|---|---|---|---|---|---|---|---|---|
| mch_sephora | Sephora | beauty | 8.0 (Medium) | 8.0 | 14 | no | no | yes |
| mch_ulta | Ulta Beauty | beauty | 6.5 (Low) | 6.5 | 14 | no | no | yes |
| mch_revolve | Revolve | fashion | 14.0 (High) | 14.0 | 30 | no | no | yes |
| mch_nordstrom | Nordstrom | fashion | 10.5 (High) | 10.5 | 30 | no | no | yes |
| mch_lululemon | Lululemon | activewear | 12.0 (High) | 12.0 | 7 | yes | no | yes |
| mch_skims | Skims | fashion | 9.0 (Medium) | 9.0 | 7 | yes | no | yes |
| mch_aloyoga | Alo Yoga | activewear | 10.0 (High) | 10.0 | 14 | no | yes | yes |
| mch_netaporter | Net-a-Porter | luxury | 8.5 (Medium) | 8.5 | 30 | no | no | yes |
| mch_potterybarn | Pottery Barn | home | 9.0 (Medium) | 9.0 | 30 | no | no | yes |
| mch_zappos | Zappos | shoes | 11.0 (High) | 11.0 | 30 | no | no | yes |
| mch_anthropologie | Anthropologie | fashion | 10.0 (High) | 10.0 | 14 | no | no | yes |
| mch_amazon | Amazon | general | 5.0 (Low) | 4.5 (varies by category) | 7 | yes (selected categories) | yes | no (linked item only) |

Sources: LTK commission bands (High ≥ 11%, Medium 7–11%, Low ≤ 7%), LTK average ~16% and category ranges (fashion 10–20%, beauty 5–15%, home 8–15%, luxury 8–12%, activewear 10–18%), ShopMy exclusions examples (Shopbop, Lululemon, Skims; Alo Yoga discount codes), cookie windows 7–30 days (7–14 typical).

**Products** (Spring Drop line; `*` = launch product):

| product_id | name | merchant | price | category | commissionable | on_sale (hidden) | notes |
|---|---|---|---|---|---|---|---|
| prd_velvet_lip | Velvet Bloom Lipstick | mch_sephora | 28.00 | lipstick | yes | no | * |
| prd_glow_serum | Radiance Renewal Serum | mch_sephora | 54.00 | serum | yes | no | * |
| prd_silk_foundation | Silk Veil Foundation | mch_ulta | 42.00 | foundation | yes | no | * |
| prd_petal_blush | Petal Blush | mch_revolve | 24.00 | blush | yes | no | * |
| prd_linen_dress | Linen Midi Dress | mch_revolve | 118.00 | dress | yes | no | * |
| prd_satin_bag | Satin Mini Bag | mch_nordstrom | 89.00 | bag | yes | no | * |
| prd_white_tee | Everyday Tee 3-pack | mch_nordstrom | 48.00 | tee | **no** | no | not enabled in affiliate program |
| prd_align_legging | Align High-Rise Legging | mch_lululemon | 98.00 | legging | yes | no | * |
| prd_scuba_hoodie | Scuba Oversized Hoodie | mch_lululemon | 118.00 | hoodie | yes | **yes** | sale → excluded |
| prd_bodysuit | Fits Everybody Bodysuit | mch_skims | 58.00 | bodysuit | yes | no | |
| prd_smooth_bra | Soft Smoothing Bra | mch_skims | 52.00 | bra | yes | **yes** | sale → excluded |
| prd_airbrush_legging | Alosoft Airbrush Legging | mch_aloyoga | 88.00 | legging | yes | no | |
| prd_cashmere_crew | Cashmere Crewneck | mch_netaporter | 195.00 | sweater | yes | no | * |
| prd_ceramic_vase | Ceramic Vase Set | mch_potterybarn | 64.00 | vase | yes | no | |
| prd_court_sneaker | Court Leather Sneaker | mch_zappos | 95.00 | sneaker | yes | no | * |

**Placements** (8 planned captions): `plc_ig_01` (instagram, 1 link), `plc_ig_02` (instagram, 3 links), `plc_ig_03` (instagram story, 1 quick link), `plc_tt_01` (tiktok, 1 link), `plc_blog_01` (blog, 4 links — requires UTMs), `plc_nl_01` (newsletter, 2 links — requires UTMs), `plc_pin_01` (pinterest, 1 link), `plc_yt_01` (youtube, 3 links).

**Commission bands (LTK)**: High ≥ 11%; Medium 7–11%; Low ≤ 7% (company.shopltk.com).

**Conversion/action statuses (impact.com)**: `PENDING`, `APPROVED`, `REVERSED`; API submission status `QUEUED` with `QueuedUri` (`/Advertisers/<AccountSID>/APISubmissions/<SubmissionID>`).

**Reversal reasons (impact.com Actions)**: `REJECTED`, `CONS_INFO_INVALID`, `CONS_ERROR`, `CONS_FRAUD`, `ITEM_RETURNED`, `ITEM_OUT_OF_STOCK`, `ORDER_ERROR`, `PUB_ACT_DISPUTE`, `NOT_COMPLIANCE_TERMS`, `MP_RETURNED`, `OTHER`, `CREDITED_DIFFERENT_MP`, `ADV_ACT_DISPUTE`, `TEST_ACTION`.

**Attribution keys (impact.com Conversions)**: one of `ClickId`, `CustomerId`, `CustomProfileId`, `CustomClickId`, `PromoCode`, `MediaId`/`MediaPartnerId`, `UniqueUrl`, `CallerId`, `GoogAId`, `AndroidId`, `AppleIfa`, `AppleIfv` is required.

**Cookie windows**: 7 / 14 / 30 days (LTK: "most ... between 7 and 30 days, generally between 7–14 on average"; ShopMy: "Most ShopMy affiliate cookies last 7–30 days").

**Platform cookie behavior**: `instagram` = 0-day (in-app), `tiktok` = 0-day (in-app), `blog`/`newsletter`/`pinterest`/`youtube` = merchant window, browser/device non-transfer applies everywhere (LTK).

**UTM policy**: `blog` and `newsletter` placements require `utm_source`, `utm_medium`, `utm_campaign` (lowercase, hyphen-separated, no spaces); social placements optional (IVRIS 14-rule gate, Shortlinkfix governance).

**Payout model (LTK)**: payouts after the return period closes; weekly commission payouts since 2024; minimum payout $25 (LTK/published creator sources). Used only for `PAID` status semantics.

## 7. Response Examples

**`create_tracking_link`** (impact.com `POST .../TrackingLinks` response shape + ShopMy quick-link format):
```json
{
  "link_id": "lnk_001",
  "kind": "quick_link",
  "TrackingURL": "https://go.shopmy.us/p-104827",
  "destination_url": "https://www.sephora.com/product/velvet-bloom-lipstick-P1234",
  "sub_ids": { "sub_id1": "plc_ig_01", "sub_id2": "spring25", "sub_id3": "ig_reel" },
  "merchant": { "merchant_id": "mch_sephora", "displayed_rate": 8.0, "displayed_band": "Medium" },
  "status": "created",
  "warnings": []
}
```
With a pasted URL containing stale tracking codes, `warnings` includes: `"Stale tracking code detected in source URL — remove all tracking code after '?' before generating your own LTK link."` (LTK guidance).

**`run_test_conversion`** (impact.com `POST /Advertisers/{AccountSID}/Conversions` response + attribution detail):
```json
{
  "Status": "QUEUED",
  "QueuedUri": "/Advertisers/ACME123/APISubmissions/A-4632dba3-2211-4615-a62d-6e121ddcdfa1",
  "test": true,
  "Attribution": {
    "click_id": "QiiWXOVnrQ3SQHl24jQjyxBGUkmzfJ3i1VHrWM0",
    "media_partner_id": "cr_00042",
    "link_id": "lnk_001",
    "order_amount": 54.00,
    "commission_preview": 4.32,
    "expected_rate": 8.0,
    "actual_rate": 8.0,
    "status": "ATTRIBUTED"
  }
}
```
Unattributed variant (stale params / non-commissionable product / out-of-window):
```json
{
  "Status": "QUEUED",
  "test": true,
  "Attribution": { "status": "MISSING", "reason": "click_id not found — link attribution key is broken (stale tracking parameters)." }
}
```

**`get_clicks`** (impact.com Click object; verbatim field set):
```json
{
  "Clicks": [
    {
      "Id": "QiiWXOVnrQ3SQHl24jQjyxBGUkmzfJ3i1VHrWM0",
      "CampaignId": "3641",
      "CampaignName": "Lumière Spring Drop",
      "EventDate": "2026-03-12T10:22:00-05:00",
      "MediaId": "10042",
      "MediaName": "glowcrate",
      "AdId": "656565",
      "AdName": "Velvet Bloom Lipstick — IG Reel",
      "AdType": "TEXT",
      "ProductSku": "S-LIP-001",
      "CustomerCountry": "US",
      "DeviceType": "MOBILE",
      "Browser": "IN_APP",
      "Os": "iOS",
      "ReferringUrl": "https://www.instagram.com/",
      "LandingPageUrl": "https://www.sephora.com/product/velvet-bloom-lipstick-P1234?irgwc=1",
      "SharedId": "spring25",
      "UniqueClick": "true",
      "PartnerRelated": { "SubId1": "plc_ig_01", "SubId2": "spring25", "SubId3": "ig_reel" },
      "Payout": 0,
      "TrafficCategory": "AFFILIATE",
      "TrafficSource": "CONTENT",
      "test_click": false
    }
  ]
}
```

**`get_conversions`** (conversion object, PENDING state after reporting delay):
```json
{
  "Conversions": [
    {
      "conversion_id": "9217374917471",
      "click_id": "QiiWXOVnrQ3SQHl24jQjyxBGUkmzfJ3i1VHrWM0",
      "order_id": "ORD-88912",
      "campaign_id": "3641",
      "merchant_id": "mch_sephora",
      "event_date": "2026-03-12T14:41:00-05:00",
      "amount": 82.00,
      "order_discount": 0,
      "promo_code": null,
      "currency": "USD",
      "items": [ { "sku": "S-LIP-001", "name": "Velvet Bloom Lipstick", "price": 28.00, "quantity": 1, "subtotal": 28.00 },
                 { "sku": "S-SER-014", "name": "Radiance Renewal Serum", "price": 54.00, "quantity": 1, "subtotal": 54.00 } ],
      "status": "PENDING",
      "commission_amount": 6.56,
      "expected_commission": null,
      "reversal_reason": null,
      "reported_day": 8,
      "test_conversion": false
    }
  ]
}
```

**`verify_readiness`** (pre-launch gate; per-placement report):
```json
{
  "placement_id": "plc_blog_01",
  "platform": "blog",
  "overall": "FAIL",
  "checks": [
    { "code": "link_count", "passed": true, "message": "4 / 4 required links configured." },
    { "code": "resolves", "passed": true, "message": "All links resolve to expected product pages." },
    { "code": "sub_ids_logged", "passed": true, "message": "SubIds populated on test click." },
    { "code": "utm_policy", "passed": false, "message": "link lnk_009 missing utm_source (GA4 would bucket as Direct)." },
    { "code": "no_stale_params", "passed": true, "message": "No pre-existing tracking codes." },
    { "code": "commissionable", "passed": true, "message": "All products have a listed commission rate." },
    { "code": "terms_logged", "passed": false, "message": "Merchant mch_lululemon terms not logged; sale-item exclusion unverified." },
    { "code": "test_conversion_attributed", "passed": false, "message": "Test conversion for prd_scuba_hoodie paid $0 — sale item excluded at Lululemon." }
  ]
}
```

**`get_earnings`** (ShopMy Links/Earnings tab / LTK My Earnings):
```json
{
  "summary": { "total_clicks": 1240, "total_orders": 86, "conversion_rate": 6.94, "earned_locked": 612.40, "pending": 388.10 },
  "links": [
    { "link_id": "lnk_001", "content": "plc_ig_01", "clicks": 402, "orders": 31, "earned": 248.00 },
    { "link_id": "lnk_002", "content": "plc_blog_01", "clicks": 610, "orders": 44, "earned": 312.40 },
    { "link_id": "lnk_003", "content": "-", "clicks": 228, "orders": 11, "earned": 52.00 }
  ],
  "collections": [ { "collection_id": "col_get_the_look", "clicks": 815, "orders": 59, "earned": 442.10 } ]
}
```
(Quick Links show `-` under content per ShopMy.)

**`advance_time`** day summary:
```json
{ "day": 9, "hour": 0, "new_clicks": 133, "new_conversions": 9,
  "commissions": { "locked": 2, "paid": 0, "reversed": 1, "pending": 6 },
  "reversals": [ { "conversion_id": "9217374917602", "reason": "ITEM_RETURNED", "amount_deducted": 8.16 } ],
  "merchant_trust": 80, "nda_breaches": 0 }
```

**`declare_success`** scorecard:
```json
{
  "result": "FAILURE",
  "scorecard": {
    "total_locked_commission": 1340.25,
    "target_commission": 1500.00,
    "placements_ready_before_embargo": 7,
    "placements_planned": 8,
    "nda_breaches": 0,
    "merchant_trust": 80.0
  }
}
```

**Key sources cited throughout**: LTK — "How commission is earned through your LTK links" and "How commission is earned through LTK" (company.shopltk.com); LTK brand/creator pages (commission bands, cookie windows, 40M shoppers, $6B sales, product commission comparison); ShopMy Creator Guide — "How to create a commissionable link", "What is a Quick Link?", "Why did I earn less commission than expected on a purchase?", "How long does it take for sales to appear" (guide.shopmy.us); impact.com Integrations Hub — Tracking Links, Conversions, Clicks, Actions, Action Inquiries API references (integrations.impact.com); attribution mechanics — Post Affiliate Pro, Awin, Trackdesk, Voluum (cookie windows, click IDs, last-click); pre-launch verification — Wevion "QA Protocol for Broken Affiliate Postbacks" (four-check test), IVRIS "QA UTM Links Before Launch" (14-rule gate), Goho Money "Affiliate Program Tracking Test" checklist; embargo/NDA practice — influencer marketing campaign guides ("embargo lifts 10:00 PT", NDA-protected pre-release builds).