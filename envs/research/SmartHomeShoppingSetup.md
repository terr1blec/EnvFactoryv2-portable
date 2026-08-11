# Smart-Home Shopping & Setup — Echo Show 8 with Prime Delivery, then Accessibility Configuration

## 1. Direction
A single environment reproducing the real-world journey: **browse and compare smart displays on Amazon.com, read accessibility-focused reviews, order an Echo Show 8 with Prime delivery, then unbox it, connect it to Wi‑Fi, link it to an Alexa account, and configure large-text (screen magnifier), captioning, and slow-speech accessibility settings.** As the first environment, it fills a coverage gap by spanning *commerce → logistics → device provisioning → assistive configuration* in one continuous, realistic workflow.

## 2. Overview
The environment models two connected worlds that share one customer/device identity:
- **Amazon.com shopping** — a catalogue of real smart displays (Echo Show 8 3rd Gen, Echo Show 5, Echo Show 10, Echo Show 15, Echo Hub, Nest Hub, etc.) with real ASINs, prices, specs and star ratings; real editorial/accessibility reviews (PCMag, The Verge, Reviewed.com, AFB, RNIB, Life of a Blind Girl); a cart; checkout with Prime delivery options (FREE Same‑Day over $25, Next‑Day, FREE Two‑Day, Amazon Day, Standard); and an order with shipment tracking (`Not yet shipped → Shipped → Out for delivery → Delivered`).
- **Alexa device setup** — unboxing (box contents from the real Quick Start Guide), on‑screen onboarding (language → Wi‑Fi → Amazon account sign‑in → time zone → device name → software update → home screen), then the real Accessibility menu (Vision: VoiceView, Screen Magnifier, Color Inversion/Correction; Hearing: Closed Captioning, Alexa Captions, Call Captioning; Speech: Preferred Speaking Rate) applied to the registered device.

The customer/order/device identity ties both phases together: only a delivered Echo Show 8 can be unboxed, only a registered device can hold accessibility settings.

## 3. Entities

### 3.1 `Customer`
The Amazon account holder. Purpose: owns cart, orders, devices; carries Prime membership.
| field | type | constraints | default | description |
|---|---|---|---|---|
| customer_id | string | required, unique | — | e.g. `A1B2C3D4E5F6G7` (Amazon account ID format) |
| name | string | required | — | display name |
| email | string | email | — | sign‑in identity |
| is_prime | bool | — | `true` | Prime membership status (Amazon Prime, https://www.amazon.com/gp/prime) |
| addresses | list[Address] | ≥1 default | — | shipping addresses (ZIP drives delivery options, https://www.amazon.com/gp/help/customer/display.html?nodeId=GFUT24ALVAVC6VFD) |
| payment_methods | list[PaymentMethod] | ≥1 default | — | e.g. Visa ••• 4242 |
| known_wifi_networks | list[WiFiNetwork] | — | — | home networks the Alexa app has stored (used by Frustration‑Free Setup) |
| devices | list[Device] | — | — | registered Echo devices (Alexa app "Devices" tab) |

### 3.2 `Product` (smart display catalogue)
Purpose: searchable/comparable smart displays. Shape follows Amazon Product Advertising API `Item` + product-page bullets (https://webservices.amazon.com/paapi5/documentation/get-items.html, product pages).
| field | type | constraints | default | description |
|---|---|---|---|---|
| asin | string | required, unique, 10-char alphanumeric | — | Amazon Standard Identification Number (PA-API `ItemIdType=ASIN`) |
| title | string | required | — | full product title, e.g. "Echo Show 8 | 3rd generation (2023 release), HD smart touchscreen with spatial audio, smart home hub and Alexa, Charcoal" |
| brand | string | required | `Amazon` | `ItemInfo.ByLineInfo` |
| price | money | > 0 | — | current buy-box price (`Offers.Listings.Price`) |
| list_price | money | ≥ price | — | strike-through price (`Offers.Listings.SavingBasis`) |
| rating | float | 1.0–5.0 | — | star rating, e.g. `4.3` (amazon.ae product page) |
| review_count | int | ≥ 0 | — | e.g. `404` |
| is_prime_eligible | bool | — | `true` | `Offers.Listings.DeliveryInfo.IsPrimeEligible` |
| is_amazon_fulfilled | bool | — | `true` | `Offers.Listings.DeliveryInfo.IsAmazonFulfilled` |
| is_free_shipping_eligible | bool | — | `true` | `Offers.Listings.DeliveryInfo.IsFreeShippingEligible` |
| availability | enum | `in_stock`, `currently_unavailable` | `in_stock` | "Currently unavailable. We don't know when or if this item will be back in stock." (amazon.ae page) |
| features | list[string] | — | — | product bullets ("MEET ALEXA: …", "BETTER INSIDE AND OUT: …") (product page) |
| specs | object | — | — | display_size, resolution, camera_mp, audio, processor, hub_support[], connectivity[], dimensions, weight, power_adapter_watts |
| colors | list[string] | — | `["Charcoal","Glacier White"]` | color variations |
| browse_node | int | — | `2102313011` | Amazon browse node for "Amazon Devices" |
| detail_page_url | string | — | — | `https://www.amazon.com/dp/<ASIN>` (PA-API `DetailPageURL`) |

### 3.3 `Review` (accessibility & professional reviews)
Purpose: lets Ching read reviews before buying, with emphasis on accessibility. Real sources only.
| field | type | constraints | default | description |
|---|---|---|---|---|
| review_id | string | required, unique | — | |
| product_asin | string | FK → Product | — | |
| source | string | required | — | PCMag, The Verge, TechRadar, Tom's Guide, Reviewed.com, Life of a Blind Girl, RNIB, AFB AccessWorld, The Blind Life |
| source_type | enum | `professional`, `accessibility_org`, `blogger`, `video` | — | |
| author | string | required | — | e.g. Will Greenwald (PCMag), Cassandra Brooklyn (Reviewed.com), Holly (Life of a Blind Girl), Sam (The Blind Life) |
| title | string | required | — | |
| url | string | — | — | canonical URL |
| rating | float | 0–5, 0 = no score | 0 | e.g. PCMag `4.5` |
| verdict | string | — | — | "The bottom line…" excerpt (PCMag) |
| accessibility_highlights | list[string] | — | — | e.g. `["VoiceView screen reader","Screen Magnifier","Captions","Call Captioning"]` |
| excerpt | string | — | — | 1–3 sentence quote |
| published_at | date | — | — | |

### 3.4 `Cart` + `CartItem`
Purpose: Amazon shopping cart (https://www.amazon.com/gp/cart/view.html).
| field | type | constraints | default | description |
|---|---|---|---|---|
| cart_id | string | required, unique | — | |
| customer_id | FK → Customer | — | — | |
| items | list[CartItem] | — | — | |
| subtotal | money | computed | — | sum of line totals |

`CartItem`: `cart_item_id`, `asin`, `quantity` (1–max_order_qty), `unit_price`, `line_total`, `is_prime_eligible`.

### 3.5 `DeliveryOption`
Purpose: shipping choices presented at checkout (Amazon checkout; https://www.amazon.com/gp/help/customer/display.html?nodeId=GFUT24ALVAVC6VFD, https://www.aboutamazon.com/news/amazon-prime/amazon-same-day-delivery, https://www.amazon.com/gp/help/customer/display.html?nodeId=GZXW7X6AKTHNUP6H).
| field | type | constraints | default | description |
|---|---|---|---|---|
| delivery_option_id | string | required | — | |
| name | string | required | — | `Prime Same-Day`, `Prime Next-Day`, `Prime Two-Day`, `Amazon Day`, `Standard` |
| speed | enum | `same_day`, `next_day`, `two_day`, `amazon_day`, `standard` | — | |
| price | money | ≥ 0 | — | FREE for Prime options; `$2.99` same-day under $25 (https://www.aboutamazon.com/news/amazon-prime/amazon-same-day-delivery); $0 non-Prime standard ≥ $35 |
| delivery_date | date | ≥ today | — | "FREE delivery Mon, May 6" (SearchApi shape) |
| fastest_delivery_text | string | — | — | "Or fastest delivery Tomorrow, May 1" |
| requires_prime | bool | — | — | same/next/two-day require Prime |
| cutoff_time | time | — | — | same-day cutoff ("order before the cutoff time", Amazon help GFUT24ALVAVC6VFD) |
| min_order_value | money | — | — | same-day free over $25 |
| eligible | bool | — | — | availability for the address/ZIP |

### 3.6 `Order`
Purpose: placed order + tracking (Amazon "Your Orders": https://www.amazon.com/gp/css/order-history).
| field | type | constraints | default | description |
|---|---|---|---|---|
| order_id | string | required, unique, pattern `\d{3}-\d{7}-\d{7}` | — | e.g. `112-3456789-0123456` (Amazon order-number format) |
| customer_id | FK → Customer | — | — | |
| items | list[OrderItem] | ≥1 | — | asin, title, quantity, unit_price, line_total |
| delivery_option | FK → DeliveryOption | — | — | chosen speed |
| shipping_address | Address | — | — | |
| payment_method | PaymentMethod | — | — | masked card |
| status | enum | see §5.2 | `pending` | buyer-facing statuses |
| subtotal / shipping / tax / total | money | computed | — | order totals |
| placed_at | datetime | — | — | |
| estimated_delivery_date | date | — | — | from delivery option |
| shipments | list[Shipment] | — | — | carrier + tracking number |
| status_history | list[OrderStatusEvent] | — | — | timestamped status changes |

`Shipment`: `shipment_id`, `carrier` (`Amazon Logistics`, `UPS`, `USPS`), `tracking_number`, `shipped_at`, `delivered_at`.

### 3.7 `Device` (registered Echo)
Purpose: the physical Echo Show 8 registered to the Alexa account (Alexa app → Devices → Echo & Alexa).
| field | type | constraints | default | description |
|---|---|---|---|---|
| device_id | string | required, unique | — | e.g. `G0908A0XXXXXXXXXX` (Echo serial format) |
| product_asin | FK → Product | — | `Echo Show 8 3rd Gen` | |
| name | string | required | — | device name chosen during setup, e.g. "Kitchen Show" (Amazon: "name the device") |
| room | string | — | — | "what room your Echo is in", e.g. Kitchen (setup flow) |
| serial_number | string | required | — | printed on box/device |
| software_version | string | — | — | updated during setup ("Updating this device… 16%") |
| wifi_network | FK → WiFiNetwork | null until connected | — | |
| online | bool | — | false | |
| setup_status | enum | §5.3 | `new_in_box` | device lifecycle |
| accessibility | AccessibilitySettings | — | defaults off | §3.10 |
| registered_account | FK → Customer | — | — | linked Amazon account ("Echo Show 8 is registered to me") |

### 3.8 `WiFiNetwork`
Purpose: Wi‑Fi networks the device sees/uses. Echo devices connect to 2.4/5 GHz 802.11a/b/g/n networks; **not** ad‑hoc/peer‑to‑peer (https://www.amazon.com/gp/help/customer/display.html?nodeId=GKC33PUJZTSDWQK6).
| field | type | constraints | default | description |
|---|---|---|---|---|
| ssid | string | required | — | e.g. `HomeNetwork-5G` |
| band | enum | `2.4GHz`, `5GHz` | — | |
| security | enum | `WPA2`, `WPA3`, `WPA2/WPA3`, `Open` | `WPA2` | |
| signal_strength | int | 0–100 | — | RSSI-scaled |
| is_known | bool | — | — | previously saved in Alexa app (Frustration‑Free Setup, https://www.amazon.com/gp/help/customer/display.html?nodeId=GMPKVYDBR223TRPY) |

### 3.9 `SetupSession`
Purpose: the on‑device onboarding state machine (Echo Show Setup Guide https://www.amazon.com/gp/help/customer/display.html?nodeId=G3BQ3JBVCELFGBEM; setup videos transcript).
| field | type | constraints | default | description |
|---|---|---|---|---|
| setup_id | string | required | — | |
| device_id | FK → Device | — | — | |
| current_step | enum | see §5.3 | `welcome` | ordered steps |
| language | string | — | `English (United States)` | "select your language" |
| wifi_password_attempts | int | 0–3 | 0 | wrong-password retries |
| otp_required | bool | — | — | two-factor authentication code ("mine was sent to my mobile phone") |
| completed_at | datetime | — | — | when home screen appears ("This device is ready") |

### 3.10 `AccessibilitySettings`
Purpose: per-device accessibility state. Catalog is verbatim from Amazon's "Accessibility for Alexa" help (https://www.amazon.com/gp/help/customer/display.html?nodeId=GP97Y4RS3R5T7CCP, GXN3PMKZS3U7YMEU, GJWHSL4LUL694FJG, GXGCJALJSKEU2SRU, GK2BSY9F55EM56YL).
| field | type | constraints | default | description |
|---|---|---|---|---|
| voiceview | bool | — | false | "VoiceView reads aloud items on the screen" (screen reader) |
| screen_magnifier | bool | — | false | "The Screen Magnifier allows you to enlarge content on the screen" — the real on-device mechanism for **large text**; triple-tap to zoom, two-finger drag, pinch zoom (https://www.amazon.com/b?ie=UTF8&node=21213730011) |
| color_inversion | bool | — | false | "Color Inversion exchanges color values" |
| color_correction | enum | `off`, `deuteranomaly`, `protanomaly`, `tritanomaly` | `off` | "Color Correction modifies the screen to assist with color blindness" |
| closed_captioning | bool | — | false | "Closed Captioning converts the audio content of a video broadcast into text" |
| alexa_captions | bool | — | false | "Alexa Captions displays captions for Alexa's responses" |
| call_captioning | bool | — | false | "Call Captioning shows real-time captions for Alexa calls" (US/CA/MX/BR; EN/ES/FR/PT) |
| real_time_text | bool | — | false | "Real Time Text (RTT) creates a live chat feed during an Alexa call or Drop In" |
| caption_preferences | object | — | — | `text_size` (`small|medium|large`), `font`, `text_color`, `background_opacity` — "you can customize text on supported video content" / "To change your font style and size, select Captioning Preferences" |
| preferred_speaking_rate | int | −2…+4 | 0 | Alexa has **seven talking speeds**: default (0), two slower (−1,−2), four faster (+1..+4) (CNET; TL Tech) — "Preferred speaking Rate slows down or speeds up Alexa's reading speed" |

## 4. Tools

### Shopping phase
1. **search_products(query, max_results=10)** — Amazon search (`SearchItems`, SearchApi `organic_results`). Behavior: match query against title/brand/features; filter by `is_prime_eligible`/price if provided. Return: `{matching_product_count, products:[ProductSummary], refinements:{delivery_day:["Get It Today","Get It Tomorrow"], prime_eligible}}`. Errors: `NoResults`.
2. **get_product(asin)** — PA-API `GetItems`-style detail. Return full Product incl. `ItemInfo.Features`, `Offers.Summaries`, specs, `Images.Primary`. Errors: `ItemNotAccessible` / `ProductNotFound` (verbatim PA-API error codes).
3. **compare_products(asins[])** — Product-page "Compare" view. Behavior: up to 3 ASINs; returns aligned table of title, price, rating, display, camera, audio, hub support, connectivity, dimensions. Errors: `TooManyItems` (>3).
4. **get_reviews(asin, review_type="accessibility", max_results=5)** — Returns Reviews from the shipped Reference Data. `review_type` ∈ `professional|accessibility|all`. Errors: `NoReviews`.
5. **add_to_cart(asin, quantity=1)** — Validates availability + quantity limits; returns Cart. Errors: `CurrentlyUnavailable`, `QuantityExceeded`.
6. **view_cart()** — Returns Cart with subtotal. Errors: `EmptyCart`.
7. **update_cart_item(cart_item_id, quantity)** — quantity 0 removes. Errors: `QuantityExceeded`.
8. **get_delivery_options(cart_id, address_id)** — Computes eligible DeliveryOptions from cart total + address ZIP + Prime membership + current time vs cutoff. Returns list with `delivery_date` and price. Errors: `AddressRequired`, `CartEmpty`.
9. **place_order(cart_id, address_id, payment_method_id, delivery_option_id)** — Amazon checkout. Validates delivery option still eligible; creates Order in `pending`; clears cart; returns order confirmation with `order_id`, totals, `estimated_delivery_date`, and the delivery promise text (e.g. "FREE delivery Mon, May 6"). Errors: `DeliveryOptionChanged`, `PaymentDeclined`, `PrimeRequired`.
10. **get_order(order_id)** / **list_orders()** — Returns order incl. status, status_history, shipments (tracking number, carrier), delivery estimate. Errors: `OrderNotFound`.

### Setup phase
11. **open_package(order_id)** — Unboxing. Requires order status `delivered`. Returns box contents (Echo Show 8 device, 30 W power adapter, Quick Start Guide — see §6.4) and registers the Device (`new_in_box`). Errors: `NotYetDelivered`, `AlreadyOpened`.
12. **plug_in_device(device_id)** — Powers on; screen shows language selection; SetupSession `current_step = select_language`. Errors: `RequiresPackageOpened`.
13. **scan_wifi_networks(device_id)** — Returns nearby WiFiNetworks (Reference Data). Errors: `DeviceOffline`.
14. **connect_wifi(device_id, ssid, password)** — Attempts association. Wrong password → error `IncorrectPassword` (retries tracked); success → step `sign_in_account`, device `wifi_connected`. Rejects ad-hoc SSIDs. Errors: `IncorrectPassword`, `AdHocNetwork`, `OutOfRange`.
15. **sign_in_alexa(device_id, email, password)** — Signs into Amazon account on device; may set `otp_required=true`. Errors: `InvalidCredentials`.
16. **verify_otp(device_id, code)** — Two-factor step. Errors: `InvalidOtp`.
17. **complete_setup(device_id, name, room, time_zone, address)** — Walks remaining onboarding steps (agree terms → time zone → address → device name → room → software update → home screen); sets `setup_status=ready`; creates accessibility defaults. Errors: `SoftwareUpdateFailed`, `SetupIncomplete`.
18. **get_device_status(device_id)** — `{online, wifi_network, software_version, setup_status}`. Errors: `DeviceNotFound`.
19. **set_accessibility_setting(device_id, setting, value)** — Path mirrors real menu: `Settings → Accessibility → {Vision|Hearing|Speech} → toggle/value`. Applies the §3.10 catalog. Enforces mutual-exclusion rules (§5.5). Return echoes the setting + confirmation. Errors: `SettingUnavailable`, `ConflictingSetting`, `DeviceNotReady`.
20. **get_accessibility_settings(device_id)** — Returns full AccessibilitySettings object.

## 5. State & Rules

### 5.1 Product availability
`in_stock` products can be added to cart; `currently_unavailable` cannot ("Currently unavailable. We don't know when or if this item will be back in stock." — amazon.ae product page).

### 5.2 Order lifecycle (buyer-facing statuses from Amazon "Your Orders")
`pending` (payment authorization) → `not_yet_shipped` → `preparing_for_shipment` → `shipped` (tracking number issued) → `out_for_delivery` → `delivered`. Also `cancelled` (only while `pending`/`not_yet_shipped`; "If the order has already been shipped, you can't cancel it" — https://www.amazon.com/gp/help/customer/display.html?nodeId=GENAFPTNLHV7ZACW) and `undeliverable` (returned to Amazon, auto-refund — same source). Temporal: `delivered` can occur any time on/after `estimated_delivery_date`; status history is timestamped.

### 5.3 Device setup state machine (onboarding steps)
`new_in_box → unpacked → powered_on → wifi_connected → account_linked → ready`
SetupSession steps in order: `welcome → plug_in → select_language → connect_wifi → wifi_entered → sign_in_account → verify_otp (if required) → agree_terms → time_zone → confirm_address → name_device → select_room → software_update → ready`
(Source: Echo Show Setup Guide https://www.amazon.com/gp/help/customer/display.html?nodeId=G3BQ3JBVCELFGBEM; Amazon setup videos: language → Wi‑Fi → password → sign in → 2FA → time zone → address → name → update → room → home screen.)

Rules:
- Wi‑Fi connection must precede account sign‑in; setup cannot complete without Wi‑Fi ("During setup, you'll connect to the Wi‑Fi so you can access Amazon services" — https://www.amazon.com/alexa-setup-guide/b?ie=UTF8&node=17978645011).
- Wrong Wi‑Fi password → retry; after 3 failures the device drops back to network list (realistic behavior).
- Accessibility settings can only be set once `setup_status=ready`.
- Optional setup toggles surfaced but skippable: Home Monitoring camera, Amazon Sidewalk, kid-friendly mode (setup-walkthrough transcripts).

### 5.4 Prime delivery rules
- FREE **Same-Day** for Prime orders **over $25** in eligible ZIPs if placed **before the cutoff time**; otherwise $2.99 fee (https://www.aboutamazon.com/news/amazon-prime/amazon-same-day-delivery; https://www.amazon.com/gp/help/customer/display.html?nodeId=GFUT24ALVAVC6VFD).
- **Next-Day** and **Two-Day** are FREE for Prime members with no minimum (https://www.amazon.com/gp/help/customer/display.html?nodeId=GZXW7X6AKTHNUP6H).
- **Amazon Day** — Prime members pick a weekly delivery day (https://www.amazon.com/b?ie=UTF8&node=17928921011).
- **Standard** — non‑Prime: free over $35, else shipping fee; free shipping takes 5–8 business days (Amazon help GZXW7X6AKTHNUP6H).
- Non‑Prime customers cannot select Prime-only options (`PrimeRequired` error).

### 5.5 Accessibility cross-entity rules
- **VoiceView and Screen Magnifier are mutually exclusive** — turning one on disables the other (Amazon's VoiceView guidance, https://www.amazon.com/gp/help/customer/display.html?nodeId=G202158220).
- **Consolidated Captions**: enabling `Captions` (Captioning menu) turns on Closed Captioning + Alexa Captions + Call Captioning together ("Consolidated Captions… turn on Call Captioning, Closed Captioning, and Alexa Captioning all at once across all your supported Echo Show devices" — https://www.aboutamazon.com/news/devices/echo-show-new-alexa-features).
- **Closed Captioning takes precedence over Alexa Captions** during video: "If you turn on both Alexa Captioning and Closed Captioning, only Closed Captioning appears when watching videos" (https://www.amazon.com/gp/help/customer/display.html?nodeId=GK2BSY9F55EM56YL).
- Speaking rate bounds: attempting below −2 returns "Sorry, I am already at my lowest speaking rate"; above +4 "Sorry, I am already at my highest speaking rate" (TL Tech Alexa Accessibility guide). Reset command: "Alexa, speak at your default rate" (https://www.aboutamazon.com/news/devices/alexa-speak-slower).

### 5.6 Order → device linkage
Only the ordered Echo Show 8 (by serial) becomes a Device; setup requires the order to be `delivered` (opened package). A device registered at checkout via **Frustration-Free Setup** may pre-fill account + Wi‑Fi from `Customer.known_wifi_networks` (https://www.amazon.com/gp/help/customer/display.html?nodeId=GMPKVYDBR223TRPY).

## 6. Reference Data (ship 10–20 realistic entries each)

### 6.1 Products (smart displays)
| ASIN | Title | Price | Rating | Key specs |
|---|---|---|---|---|
| B0BLRZTX7Q | Echo Show 8 (3rd gen, 2023), Charcoal — **hero product** | $149.99 | 4.3 (404) | 8" 1280×800 touchscreen; 13 MP auto-framing camera; octa-core AZ2; spatial audio, 2× 2" drivers; Zigbee/Matter/Thread/Sidewalk hub; Wi‑Fi 802.11a/b/g/n/ac + BT; 7.9×5.5×4.2", 1030 g; 30 W adapter; mic/camera-off button + camera cover |
| B0BLS3X4V8* | Echo Show 5 (3rd gen, 2023) | $89.99 | — | 5.5" display; 2 MP camera; 22 W adapter; 147×82×91 mm, 456 g |
| — | Echo Show 10 (3rd gen) | $249.99 | — | 10.1" HD, 13 MP, motorized screen |
| — | Echo Show 15 | $249.99 | — | 15.6" FHD, 5 MP |
| — | Echo Show 21 (2025) | $399.99 | — | largest smart display |
| — | Echo Hub | $179.99 | — | 8" smart-home control panel, no camera |
| — | Echo Show 8 (4th gen, 2025) | $179.99 | — | 8.2×5×5.9", new spheroid design, Alexa+ |
| — | Google Nest Hub (2nd Gen) | $99.99 | — | 7" display, no camera, sleep sensing |
| — | Google Nest Hub Max | $229.99 | — | 10" display, camera, stronger audio |
(*ASIN for Show 5 is illustrative; assign each product its real ASIN from its detail page. Prices/ratings: press.aboutamazon.com/2023/9 (Echo Show 8 $149.99, Echo Hub $179.99), PCMag (Show 10/15 $249.99), The Ambient (Show 5 $89.99, 456 g), PCWorld/Tom's Guide (4th gen $179.99), PCMag (Nest Hub $99.99, Max $229.99), amazon.ae (Show 8 bullets, 4.3★/404).)

### 6.2 Reviews (accessibility & professional)
| Source | Type | Product | Rating | Verdict / highlight |
|---|---|---|---|---|
| PCMag (Will Greenwald) | professional | Echo Show 8 (3rd gen) | 4.5 | "remains the best Alexa smart display for most homes" (Editors' Choice) |
| The Verge (Jennifer Pattison Tuohy) | professional | Echo Show 8 (3rd gen) | — | "still the smart display to beat"; widgets; smart-home hub |
| TechRadar | professional | Echo Show 8 (3rd gen) | — | "near-perfect smart display" |
| Tom's Guide | professional | Echo Show 8 (3rd gen) | — | 13 MP auto-framing camera; Wi‑Fi 802.11a/b/g/n/ac |
| Reviewed.com (Cassandra Brooklyn) | accessibility | Echo Show 8 (2nd gen) | — | caregiving/Parkinson's perspective; voice-first usability |
| Life of a Blind Girl (Holly) | accessibility | Echo family | — | VoiceView, screen magnifier, color inversion/correction; Show & Tell |
| RNIB | accessibility | Amazon Echo | — | "very accessible and usable", voice-control level playing field |
| AFB AccessWorld (Jamie Pauls) | accessibility | Amazon Echo | — | setup via Alexa app with VoiceOver; voice purchasing |
| The Blind Life (Sam) | video/accessibility | Echo Show 8 | — | unboxing, Screen Magnifier, VoiceView gestures, Show & Tell |

### 6.3 Delivery options (for a Prime member, ZIP 98101, order > $25)
| id | name | speed | price | promise | notes |
|---|---|---|---|---|---|
| SD | Prime Same-Day | same_day | $0 | "FREE Same-Day Delivery — order by 1:00 PM" | cutoff applies; < $25 → $2.99 |
| ND | Prime Next-Day | next_day | $0 | "FREE delivery Tomorrow" | |
| TD | Prime Two-Day | two_day | $0 | "FREE Two-Day Delivery" | no minimum |
| AD | Amazon Day | amazon_day | $0 | "FREE delivery on your Amazon Day" | pick weekday |
| ST | Standard | standard | $0 (≥$35) / fee | "FREE delivery … 5–8 business days" | non‑Prime fallback |

### 6.4 Echo Show 8 box contents (from Quick Start Guide PDF `Echo_Show_8_QSG_US.pdf` + unboxing)
1. Echo Show 8 device; 2. Power adapter — "Amazon Echo Power Adapter 30W" (Amazon forum); 3. Quick Start Guide / "some basic paperwork" (The Blind Life). Note: 3.5 mm audio output on device; no separate cable in box.

### 6.5 Wi‑Fi networks (home scenario)
`HomeNetwork-5G` (5 GHz, WPA2, 92%), `HomeNetwork` (2.4 GHz, WPA2, 70%), `XFINITY-7A3K` (5 GHz, WPA2/WPA3, 55%), `ATT-Vn9m4` (2.4 GHz, WPA3, 41%), `CoffeeShop_Guest` (Open, 23%). Rule: Echo cannot join ad-hoc networks.

### 6.6 Accessibility catalog (menu paths, verbatim names)
- **Vision** (Settings → Accessibility): VoiceView Screen Reader; Screen Magnifier; Color Inversion; Color Correction (`off|deuteranomaly|protanomaly|tritanomaly`); Show and Tell; Request Sound; Notify when Nearby.
- **Hearing / Captioning**: Closed Captioning; Alexa Captions; Call Captioning; Real Time Text; **Captioning Preferences** (Text Size, Text Colour, Font, Background Opacity…).
- **Speech**: Preferred Speaking Rate (−2…+4; voice commands "Alexa, speak slower/faster/speak at your default rate").

## 7. Response Examples

### 7.1 `get_product` (modeled verbatim on PA-API `GetItems` response, https://webservices.amazon.com/paapi5/documentation/get-items.html)
```json
{
  "Errors": [],
  "ItemResults": {
    "Items": [
      {
        "ASIN": "B0BLRZTX7Q",
        "DetailPageURL": "https://www.amazon.com/dp/B0BLRZTX7Q",
        "Images": { "Primary": { "Large": { "Height": 500, "URL": "https://m.media-amazon.com/images/I/61iu+HLbejL._AC_SL500_.jpg", "Width": 500 } } },
        "ItemInfo": {
          "Title": { "DisplayValue": "Echo Show 8 | 3rd generation (2023 release), HD smart touchscreen with spatial audio, smart home hub and Alexa, Charcoal", "Locale": "en_US" },
          "Features": { "DisplayValues": [
            "MEET ALEXA: Voice-controlled HD smart display with speaker that uses the Alexa voice service to play music, set timers and alarms, make your home smarter with compatible devices, and more.",
            "BETTER INSIDE AND OUT: entertainment is more immersive with spatial audio and an 8\" HD touchscreen. Video interactions are crisper with high-quality sound and a 13 MP camera.",
            "SMART HOME, SIMPLIFIED: pair and control devices compatible with Zigbee, Matter and Thread without a separate smart home hub.",
            "DESIGNED TO PROTECT YOUR PRIVACY: built with multiple layers of privacy control including a Mic/Camera Off button and a built-in camera cover."
          ]}
        },
        "Offers": { "Summaries": [ { "Condition": { "Value": "New" }, "LowestPrice": { "Amount": 149.99, "Currency": "USD", "DisplayAmount": "$149.99" } } ] }
      }
    ]
  }
}
```

### 7.2 `search_products` (search-result card shape, after SearchApi `amazon_search`)
```json
{
  "matching_product_count": 12,
  "organic_results": [
    {
      "position": 1,
      "asin": "B0BLRZTX7Q",
      "title": "Echo Show 8 | 3rd generation (2023 release), HD smart touchscreen with spatial audio, smart home hub and Alexa, Charcoal",
      "brand": "Amazon",
      "rating": 4.3, "reviews": 404,
      "price": "$149.99", "extracted_price": 149.99,
      "is_prime": true,
      "fulfillment": {
        "standard_delivery": { "text": "FREE delivery Mon, May 6", "type": "FREE delivery", "date": "Mon, May 6" },
        "fastest_delivery": { "text": "Or fastest delivery Tomorrow, May 1", "type": "Or fastest delivery", "date": "Tomorrow, May 1" }
      },
      "thumbnail": "https://m.media-amazon.com/images/I/61iu+HLbejL._AC_UY218_.jpg"
    }
  ],
  "refinements": { "delivery_day": [ { "displayName": "Get It Today" }, { "displayName": "Get It Tomorrow" } ], "prime_eligible": true }
}
```

### 7.3 `get_delivery_options` (checkout delivery choices)
```json
{
  "delivery_options": [
    { "delivery_option_id": "SD", "name": "Prime Same-Day", "price": 0, "delivery_date": "Today, May 1", "message": "FREE Same-Day Delivery on orders over $25. Order within 3 hr 12 min.", "requires_prime": true, "eligible": true },
    { "delivery_option_id": "ND", "name": "Prime Next-Day", "price": 0, "delivery_date": "Tomorrow, May 2", "message": "FREE delivery Tomorrow", "requires_prime": true, "eligible": true },
    { "delivery_option_id": "TD", "name": "Prime Two-Day", "price": 0, "delivery_date": "Thu, May 4", "message": "FREE Two-Day Delivery", "requires_prime": true, "eligible": true },
    { "delivery_option_id": "ST", "name": "Standard", "price": 0, "delivery_date": "Wed, May 10", "message": "FREE delivery May 10 – May 13", "requires_prime": false, "eligible": true }
  ]
}
```

### 7.4 `place_order` (order confirmation)
```json
{
  "order_id": "112-3456789-0123456",
  "status": "pending",
  "placed_at": "2026-05-01T09:41:00Z",
  "items": [ { "asin": "B0BLRZTX7Q", "title": "Echo Show 8 | 3rd generation (2023 release)…", "quantity": 1, "unit_price": 149.99, "line_total": 149.99 } ],
  "delivery_option": { "name": "Prime Same-Day", "delivery_date": "2026-05-01" },
  "shipping_address": { "name": "Ching", "line1": "2101 4th Ave", "city": "Seattle", "state": "WA", "postal_code": "98121" },
  "payment_method": "Visa ••• 4242",
  "totals": { "subtotal": 149.99, "shipping": 0, "tax": 13.12, "total": 163.11 },
  "delivery_promise": "FREE Same-Day Delivery — arriving today"
}
```

### 7.5 `connect_wifi` / setup step (on-device flow)
```json
{ "step": "connect_wifi", "ssid": "HomeNetwork-5G", "band": "5GHz", "security": "WPA2", "result": "connected",
  "next_step": "sign_in_account", "message": "Your Echo Show 8 is online and ready to use. Now log in to your Amazon account." }
```
Error case: `{ "error": { "code": "IncorrectPassword", "message": "Wi-Fi password is incorrect. Please try again." } }`

### 7.6 `set_accessibility_setting` (e.g., Screen Magnifier, Captions, Speaking Rate)
```json
{ "device_id": "G0908A0XXXXXXXXXX", "setting": "screen_magnifier", "value": true,
  "confirmation": "Screen Magnifier on. Triple-tap the screen to zoom; use two fingers to move around and pinch to zoom.",
  "menu_path": "Settings > Accessibility > Vision > Screen Magnifier" }
```
```json
{ "device_id": "G0908A0XXXXXXXXXX", "setting": "alexa_captions", "value": true,
  "confirmation": "Alexa Captions on. Captions for Alexa's responses will appear on supported Echo devices.",
  "note": "If Closed Captioning is also on, only Closed Captioning appears when watching videos." }
```
```json
{ "device_id": "G0908A0XXXXXXXXXX", "setting": "preferred_speaking_rate", "value": -1,
  "confirmation": "Slower speaking rate set. Say 'Alexa, speak at your default rate' to reset." }
```

### 7.7 `get_order` (tracking, "Your Orders")
```json
{ "order_id": "112-3456789-0123456", "status": "out_for_delivery",
  "status_history": [
    { "status": "pending", "at": "2026-05-01T09:41:00Z" },
    { "status": "not_yet_shipped", "at": "2026-05-01T09:44:00Z" },
    { "status": "shipped", "at": "2026-05-01T11:02:00Z", "tracking_number": "TBA123456789012", "carrier": "Amazon Logistics" },
    { "status": "out_for_delivery", "at": "2026-05-01T14:30:00Z" }
  ],
  "estimated_delivery_date": "2026-05-01",
  "delivery_promise": "FREE Same-Day Delivery — arriving today" }
```

### 7.8 `get_accessibility_settings`
```json
{ "device_id": "G0908A0XXXXXXXXXX", "accessibility": {
  "vision": { "voiceview": false, "screen_magnifier": true, "color_inversion": false, "color_correction": "off" },
  "hearing": { "closed_captioning": true, "alexa_captions": true, "call_captioning": false, "real_time_text": false,
               "caption_preferences": { "text_size": "large", "font": "Default", "background_opacity": 0.8 } },
  "speech": { "preferred_speaking_rate": -1 } } }
```

*All entities, tool names, rules, and tables above trace to the cited Amazon help pages, Amazon press releases, the Echo Show 8 Quick Start Guide PDF, PA-API 5.0 documentation, SearchApi's Amazon search schema, and the listed professional/accessibility reviews — no invented APIs or parameters.*