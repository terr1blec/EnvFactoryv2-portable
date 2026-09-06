# SampleDesk — PR Sample-Request & Outreach Tracking Environment

## 1. Direction
**SampleDesk** fills the missing "outreach/sample-request" gap in the catalogue: an environment where the agent plays a content creator / product reviewer who **emails brand PR contacts to request product samples and tracks each request's status** through the full outreach lifecycle (draft → sent → opened → replied → approved → shipped → received → published). No existing environment models email outreach + request tracking — DealFlow is CRM/sales, StoreFlow is e-commerce fulfillment, ActivityBooking is travel booking; none simulate emailing a contact and tracking a request's response/shipping status.

## 2. Overview
The agent is a product-review creator running a **30-day sample-request campaign** ("Spring Review Season"). They research brands and their PR contacts in a media database (contact profile, role, brand, category interests — modeled on Muck Rack's contact database and GRIN's `CONTACT`/`BRAND` objects), pick products from brand catalogs (`PRODUCT`), and **compose and send a request email** (Prowly-style pitch with subject line, body, personalization tokens). Email delivery and engagement are tracked with a SendGrid-style event model (`processed`, `delivered`, `opened`, `clicked`, `bounced`, `spamreport`). Each request then advances through an Aspire-style status machine: the brand **accepts / edits / rejects** the request; accepted requests become orders that are **shipped and tracked** (GRIN order/fulfillment), the agent **confirms receipt and shipping details**, and finally **publishes a review** (GRIN `CONTENT`) that earns Earned Media Value (EMV). Hidden mechanics the agent must discover: per-contact responsiveness profiles, email deliverability/spam-trigger rules, personalization sensitivity, follow-up timing (3-day rule, max 2 follow-ups), brand sample-stock limits, who pays shipping, and sender-reputation effects. Success requires **≥ 4 published reviews, total EMV ≥ 30,000, reputation ≥ 70, and budget spend ≤ $600 by day 30**.

Core resources and their relations: `Campaign` groups `SampleRequest`s; a `SampleRequest` links one `Contact` (at a `Brand`) to one `Product` and is carried by one or more `Email`s; `Email`s generate `EmailEvent`s and `Reply`s; a received sample produces one `ContentPiece` (review) that yields EMV.

## 3. Entities

### Campaign
Purpose: the container for an outreach effort with goal, budget, and deadline. Modeled on GRIN's campaign/activation ("Campaign Work Room… manage progress including different shipment statuses, fulfillment statuses") and Prowly's campaign concept ("assign the email to a campaign").
| field | type | constraints / default | description |
|---|---|---|---|
| `campaign_id` | string | prefix `cmp_`, immutable | Unique identifier. |
| `name` | string | 1–255 chars, required | Internal campaign name. |
| `status` | string | `planned` (default) → `active` → `completed`/`aborted` | Lifecycle state. |
| `start_date` | date | ISO 8601, day 1 | Campaign start. |
| `end_date` | date | ISO 8601, default start + 30 days | Deadline; reviews published after this do not count toward goals. |
| `goal_reviews` | integer | ≥1, default 4 | Required published reviews by `end_date`. |
| `goal_emv` | float | ≥0, default 30000 | Required total Earned Media Value. |
| `budget` | float | >0, default 600.00 | Total spend cap (shipping fees + production costs). |
| `budget_spent` | float | ≥0, computed | Sum of shipping fees paid + production costs. |
| `reputation` | float | 0–100, starts 80 | Sender reputation; affects deliverability and reply rates. |
| `total_emv` | float | ≥0, computed | Sum of published content EMV. |

### Brand
Purpose: the company whose PR team is being emailed. Modeled on GRIN `BRAND` (Fivetran GRIN connector table list) and Aspire product catalogs ("brands can set collections… max items, max product value").
| field | type | constraints / default | description |
|---|---|---|---|
| `brand_id` | string | prefix `brd_`, immutable | Unique identifier. |
| `name` | string | 1–255 chars, unique | Brand name (e.g., "Lumina Skincare"). |
| `category` | string | from reference `Category` table | Industry segment. |
| `website` | string | URL, nullable | Public site. |
| `sample_policy` | string | from reference `SamplePolicy` table | Public policy, e.g. `reviews_only`, `gifting_open`, `paid_partnerships_only`, `influencer_threshold`. |
| `min_followers` | integer | ≥0, hidden | Minimum audience size the brand requires; requests from smaller creators are auto-declined. *(hidden)* |
| `covers_shipping` | boolean | hidden | If true brand pays the shipping fee; otherwise the requester's budget is charged. *(hidden)* |
| `response_speed` | integer | hidden, 1–5 days | Median reply latency in days. *(hidden)* |
| `is_active` | boolean | default true | Whether brand accepts sample requests. |

### Contact
Purpose: a PR/communications person at a brand. Modeled on GRIN `CONTACT` + `CONTACT_ADDRESS` (contact record with "all contact information, recent activities, including email conversations… shipping address based on the address recorded within the influencer's contact profile"), Muck Rack journalist profiles, and Prowly media contacts with personalization properties.
| field | type | constraints / default | description |
|---|---|---|---|
| `contact_id` | string | prefix `con_`, immutable | Unique identifier. |
| `brand_id` | string | FK to Brand, required | Employer. |
| `first_name` / `last_name` | string | 1–100 chars | Name (usable in `{{first_name}}` token). |
| `email` | string | valid email | PR contact address. |
| `title` | string | e.g. "PR Manager", "Communications Lead" | Role. |
| `city` / `country` | string | free text / ISO alpha-2 | Location (usable in tokens). |
| `categories` | list[string] | from `Category` table, ≤3 | Topics they cover (e.g., ["Skincare","Beauty"]). |
| `email_quality_score` | string | `high`/`medium`/`low`, hidden | Deliverability prediction; `low` → high bounce risk. *(hidden)* |
| `response_probability` | float | 0.15–0.75, hidden | Base reply chance. *(hidden)* |
| `personalization_sensitivity` | float | 0.0–1.0, hidden | How much correct tokens boost reply chance. *(hidden)* |
| `notes` | string | max 5000 chars | Shared relationship notes; may hint at preferences. |
| `last_pitched_at` | date | nullable | Avoid re-pitching same contact within 7 days (Muck Rack: "exclude those you've already pitched within the last seven days"). |

### Product
Purpose: the sample being requested. Modeled on GRIN `PRODUCT` / `PRODUCT_VARIANT` and Aspire's catalog with inventory ("If an item is out of stock, during the approval process, you can decide to reject").
| field | type | constraints / default | description |
|---|---|---|---|
| `product_id` | string | prefix `prd_`, immutable | Unique identifier. |
| `brand_id` | string | FK to Brand | Owning brand. |
| `name` | string | 1–255 chars | Product name (usable in `{{product_name}}` token). |
| `category` | string | from `Category` table | Segment. |
| `retail_price` | float | >0 | Retail value in USD. |
| `emv_base` | float | ≥0 | Estimated media value multiplier for a review of this product (higher for hero products). |
| `release_date` | date | nullable | New products may be prioritized by PR teams. |
| `sample_stock` | integer | 0–30, hidden | Remaining sample units; request consumes 1; 0 → auto-decline. *(hidden)* |
| `is_active` | boolean | default true | Whether the product is on the sample catalog. |

### SampleRequest
Purpose: **the tracked request status entity** — the heart of the environment. Lifecycle modeled on Aspire's product request workflow ("creators select their products and submit their requests → 'Review Order Request' → Accept / Edit / Reject… order processing starts… products in transit") combined with GRIN `ORDER` (create order marked paid 100% discounted, fulfillment, "track the status of each order").
| field | type | constraints / default | description |
|---|---|---|---|
| `request_id` | string | prefix `req_`, immutable | Unique identifier. |
| `campaign_id` | string | FK to Campaign | Owning campaign. |
| `contact_id` | string | FK to Contact | Who was emailed. |
| `product_id` | string | FK to Product | Sample requested. |
| `status` | string | see State & Rules | The tracked status. |
| `initial_email_id` | string | FK to Email, nullable | First email on the thread. |
| `expected_emv` | float | ≥0 | Projected EMV if the review is published (product `emv_base` × contact value). |
| `shipping_fee` | float | ≥0 | Charged to budget if brand does not cover shipping. |
| `shipping_address` | dict | `{street, city, zip, country}` nullable | Must be confirmed before shipment (GRIN: shipping address recorded in contact profile). |
| `sample_condition` | string | `excellent`/`good`/`defective`, nullable | Reported on receipt; `defective` halves review quality. *(partial hidden: condition rolls at receipt)* |
| `deadline` | date | default = approval + 14 days | Brand's implied deadline to publish; missing it hurts reputation. |
| `created_at` / `updated_at` | datetime | ISO 8601 | Timestamps. |

### Email
Purpose: a request/follow-up message to a contact. Modeled on Prowly email pitch statuses (`sent`, `pending`, `scheduled`, `rejected`, `draft`) and Muck Rack pitch recipient statuses (`Sent`, `Unsent`, `Scheduled`, `Opened`, `Clicked`, `Unknown`, `Issue`, `Unsubscribed`).
| field | type | constraints / default | description |
|---|---|---|---|
| `email_id` | string | prefix `eml_`, immutable | Unique identifier. |
| `request_id` | string | FK to SampleRequest, nullable | Thread owner. |
| `contact_id` | string | FK to Contact | Recipient. |
| `subject` | string | 1–150 chars, required | Subject line; **locked after first send on the thread** (Prowly: "you can't edit the From field or the Subject line — this helps to keep your follow-up messages in the same email thread"). |
| `body` | string | max 10,000 chars | Message body; may contain personalization tokens. |
| `personalization_tokens` | list[string] | subset of reference `PersonalizationToken` | Tokens used, e.g. `["{{first_name}}","{{brand_name}}","{{product_name}}"]`. |
| `link_count` | integer | ≥0, computed | Number of URLs in body. |
| `has_attachment` | boolean | default false | Whether a media kit attachment is included. |
| `status` | string | see State & Rules | Email lifecycle status. |
| `is_follow_up` | boolean | default false | True for follow-ups. |
| `follow_up_number` | integer | default 0 | 0 = initial, 1 = first follow-up, 2 = second. |
| `scheduled_at` | datetime | nullable | For scheduled sends. |
| `sent_at` / `opened_at` / `clicked_at` / `replied_at` | datetime | nullable | Event timestamps. |
| `sg_message_id` | string | nullable | SendGrid-style message id returned at send. |

### EmailEvent
Purpose: delivery/engagement event log per email, mirroring SendGrid Event Webhook events. Cite: SendGrid Event Webhook Reference — events `processed`, `dropped`, `delivered`, `deferred`, `bounce`, `open`, `click`, `spam report`, `unsubscribe`.
| field | type | constraints / default | description |
|---|---|---|---|
| `event_id` | string | prefix `evt_`, immutable | Unique identifier. |
| `email_id` | string | FK to Email | Parent message. |
| `event_name` | string | enum: `processed`,`dropped`,`delivered`,`deferred`,`bounce`,`open`,`click`,`spamreport`,`unsubscribe` | Event type (SendGrid names). |
| `timestamp` | datetime | ISO 8601 | When it happened. |
| `reason` | string | nullable | e.g. "500 unknown recipient", "spam filter". |
| `url` | string | nullable | Destination URL for `click`. |

### Reply
Purpose: inbound replies from the PR contact. Modeled on Prowly's Replies tab ("you can find the replies under Emails… actual responses can be found in the Replies tab") and Muck Rack replies.
| field | type | constraints / default | description |
|---|---|---|---|
| `reply_id` | string | prefix `rpl_`, immutable | Unique identifier. |
| `email_id` | string | FK to Email | Message replied to. |
| `request_id` | string | FK to SampleRequest | Thread owner. |
| `from_email` | string | valid email | Sender. |
| `body` | string | max 10,000 chars | Reply text (visible to agent). |
| `type` | string | `positive` / `negative` / `question` / `auto` | Classified intent. |
| `received_at` | datetime | ISO 8601 | Timestamp. |

### ContentPiece
Purpose: the final deliverable — a published review of a received sample. Modeled on GRIN `CONTENT` / `CONTENT_STAT` (Fivetran tables) and GRIN's "you'll see when content is being posted… posts, stories, and videos."
| field | type | constraints / default | description |
|---|---|---|---|
| `content_id` | string | prefix `cnt_`, immutable | Unique identifier. |
| `request_id` | string | FK to SampleRequest | Source sample. |
| `product_id` | string | FK to Product | Reviewed product. |
| `platform` | string | `blog`/`youtube`/`instagram`/`tiktok` | Where published (platform multiplier applies to EMV). |
| `title` | string | 1–255 chars | Review title. |
| `status` | string | `planned` → `published` | Publish state. |
| `quality_score` | float | 0–1, computed | `0.6 + 0.4 * content_effort - defect_penalty` (defective sample −0.35). |
| `estimated_reach` | integer | ≥0 | Audience reached. |
| `emv` | float | ≥0, computed | `retail_price × emv_base × platform_multiplier × quality_score`. |
| `published_at` | datetime | nullable | Set on publish. |

## 4. Tools

### create_campaign
Creates a `Campaign`; sets `status=planned`, `reputation=80`. Precondition: none. Return: Campaign. Errors: `InvalidGoal`, `InvalidBudget`, `DateRangeInvalid` (end ≤ start). *(Based on Prowly campaign assignment and GRIN campaign workroom.)*

### search_contacts
Media-database search over contacts. Filters: `brand_id`, `title`, `category`, `city`, `country`, `min_email_quality` (public only), `q` (name free-text). Return: paginated contact summaries (id, name, title, brand, city, categories, `last_pitched_at`). Errors: `InvalidFilter`. *(Muck Rack media database search; Prowly Media Database.)*

### get_contact
Full contact profile incl. notes, relationship history (`last_pitched_at`, past requests + their statuses), and public fields. *(GRIN contact record: "track record of all contact information, recent activities, including email conversations"; Muck Rack journalist profile.)*

### list_brands / get_brand
Brand catalog incl. `sample_policy`, `website`, `category`, active flag. Errors: `BrandNotFound`.

### list_products / get_product
Product catalog for a brand (`category`, `retail_price`, `emv_base`, `release_date`, `is_active`). Errors: `BrandNotFound`, `ProductNotFound`. *(GRIN PRODUCT; Aspire product catalog.)*

### create_request
Registers a `SampleRequest` (`status=draft`) linking contact + product; creates an `Email` draft in the same call. Precondition: contact and product exist, product `is_active`, contact not pitched in last 7 days. Errors: `ContactNotFound`, `ProductNotFound`, `RecentlyPitched`, `ProductInactive`, `DuplicateRequest` (same contact+product already open).

### compose_email
Drafts/updates an `Email`: subject, body, tokens, attachments, optional `scheduled_at`. Validates and returns Prowly-style "suggestions for sending" (red = must-fix, yellow = optional): e.g. missing subject, no personalization, **spam-trigger words found** (red), >4 links (yellow), no CTA (yellow), no signature (yellow). Errors: `MissingSubject`, `UnknownToken`, `BodyTooLong`. *(Prowly: AI "suggestions for sending" — "Issues highlighted in red should be solved before proceeding… yellow suggestions for improvement… green checkmarks.")*

### send_email
Sends a draft/scheduled email: sets `status=sent`, returns `sg_message_id`; creates a `processed` event. If scheduled for the future, requires time to pass. Errors: `EmailNotDraft`, `EmailBouncedBeforeSend`, `CampaignInactive`. After send, engagement events appear over time via `advance_time`.

### get_email_activity
SendGrid-style activity lookup for one email. Returns message summary `{from_email, msg_id, subject, to_email, status, opens_count, clicks_count, last_event_time}` plus the ordered `events[]` (processed/delivered/open/click/bounce/spamreport…). Errors: `EmailNotFound`. *(SendGrid Email Activity API — Filter all messages and Filter messages by ID.)*

### check_replies
Lists `Reply`s for an email or request, with `type` classification. Errors: `EmailNotFound`, `RequestNotFound`. *(Prowly Replies tab.)*

### reply_to_email
Sends an outbound reply inside a thread when the contact asked a question (e.g., "please share your media kit / audience size"). Keeps From/Subject; increments no follow-up counter. Errors: `NoQuestionPending`, `ThreadClosed`.

### send_follow_up
Sends a follow-up email on an existing request thread. Preconditions (from Prowly/Muck Rack guidance): **≥3 days since the last email** ("A happy medium followed by many PR pros is three days from the first media pitch to the follow-up email"), **≤2 follow-ups per thread** ("Sending any more than two follow-ups… becomes counterproductive"), From/Subject **locked** to the thread's original values, and the agent should not use the literal phrase "follow up" (Muck Rack: "Avoid using the words 'follow up.' Think of a different phrase like 'in case you missed it'"). Errors: `TooSoonToFollowUp`, `MaxFollowUpsReached`, `ThreadResolved`, `ReadOnlySubject`.

### confirm_shipping
After a positive reply / approval, the agent confirms the shipping address for the sample. Missing/invalid fields (no street, no zip, no country) cause shipment delay (+2 days) or loss (10% chance), mirroring GRIN's "shipping address will be based on the address recorded within the influencer's contact profile." Errors: `RequestNotApproved`, `InvalidAddress`.

### mark_sample_received
Records receipt of the shipped sample and rolls the hidden `sample_condition` (`excellent`/`good`/`defective`). Errors: `NotYetShipped`, `RequestNotApproved`.

### publish_review
Creates a `ContentPiece` (`platform`, `title`), sets `status=published`, computes `quality_score`, `emv`, adds to campaign `total_emv`, charges production cost ($40), and raises reputation. Preconditions: sample received, `campaign.date <= end_date`. Errors: `SampleNotReceived`, `DeadlinePassed`, `BudgetExceeded`, `DuplicateReview`.

### withdraw_request
Cancels a request not yet approved (Aspire: reject moves the creator back; the requester can also resubmit). Errors: `RequestResolved`, `RequestNotFound`.

### advance_time
Advances simulated time by `days` (integer, 1–7). Triggers email event progression (delivery → open → click), reply arrivals per contact latency/probability, brand approval/ship decisions, shipment transit completion. Errors: `InvalidDelta`, `CampaignEnded`.

### get_dashboard
Campaign metrics: sent/opened/clicked/replied/approved/shipped/received/published counts, `total_emv`, `budget_spent`, `reputation`, funnel per status, and per-request list. *(Muck Rack Pitch Analytics key metrics: Total Emails Sent, Unopened Emails, Open Rate, Click Through Rate, Bounce Rate; GRIN reporting dashboard.)*

## 5. State & Rules

### 5.1 Email lifecycle (Muck Rack statuses + SendGrid events)
`draft` → `scheduled` → `sent` → `delivered` → `opened` → `clicked` (optional) → `replied` (on reply). Terminal/error states: `bounced`, `dropped`, `spamreport`, `issue`, `unsubscribed`.
- **Statuses** are Muck Rack's: `Sent` ("successfully sent"), `Scheduled`, `Opened`, `Clicked`, `Unknown` ("sent but unable to determine open/click" — some contacts' clients block tracking), `Issue` ("not successfully delivered"), `Unsubscribed`. *(Muck Rack Pitch Status & Analytics.)*
- **Events** are SendGrid's: `processed`, `dropped`, `delivered`, `deferred`, `bounce`, `open`, `click`, `spamreport`, `unsubscribe`. *(SendGrid Event Webhook Reference.)*
- Only sent emails produce analytics; drafts/scheduled have none (Muck Rack note).

### 5.2 SampleRequest lifecycle (Aspire request workflow + GRIN order)
```
draft → sent → awaiting_reply → replied_positive → approved → sample_shipped → sample_received → review_published
                                  ├─ replied_negative → declined (terminal)
                                  ├─ question → paused (agent must reply_to_email)
                                  ├─ no_response (7+ days, ≤2 follow-ups used) → expired (terminal)
approved → withdrawn (agent) / declined (brand: out-of-stock, policy mismatch)
sample_shipped → lost_in_transit (10% if shipping address incomplete) → expired
```
- After a positive reply the request moves to `approved` once the brand's review step passes — modeling Aspire's "Review Order Request" where the brand can **Accept / Edit / Reject** ("If you reject an order for whatever reason, the creator moves back to the previous step where they can submit a new order"). The environment simulates the brand side; edits come back as a `question` reply (e.g., "we can only send the travel size").
- `approved → sample_shipped` happens automatically after the brand's hidden `response_speed` + processing; `sample_shipped → sample_received` after transit (2–4 days) and the agent's `mark_sample_received`.
- **Approval gating (hidden)**: brand auto-declines if `sample_stock == 0`, if requester's audience < `min_followers`, or if `sample_policy` forbids reviews-only requests.

### 5.3 Follow-up rules (Prowly + Muck Rack)
- Wait **≥3 days** between emails on a thread (Prowly: "three days from the first media pitch to the follow-up email").
- **Max 2 follow-ups** per thread (Prowly: "Sending any more than two follow-ups to your original PR pitch email becomes counterproductive").
- **From and Subject are locked** after the first send (Prowly).
- Follow-up before 3 days: −5 reputation, and reply chance decreases (annoyance).
- Using the literal phrase "follow up" in a follow-up reduces reply chance; "in case you missed it" phrasing is neutral/positive (Muck Rack coach guidance).

### 5.4 Deliverability & spam mechanics (SendGrid + Prowly)
At send, compute delivery outcome from subject/body signals. Spam-trigger words (reference table) in subject, ALL-CAPS, ≥2 spam words, >5 links, or attachment in a cold email raise the probability of `spamreport`/`bounce`/`issue`. Sender `reputation` also modulates deliverability ("risky contacts… can decrease your sender reputation, negatively impact delivery rates… or even result in your email address being blacklisted" — Prowly). Contacts with hidden `email_quality_score = low` bounce more often. Outcomes are rolled on `send_email`/`advance_time`.

### 5.5 Personalization (Prowly)
Available tokens: `{{first_name}}`, `{{last_name}}`, `{{role}}`, `{{brand_name}}`, `{{product_name}}`, `{{category}}`, `{{city}}`, `{{country}}`, `{{greeting}}`. Using the contact's correct first name + the target brand/product in the body multiplies open/reply probability by the contact's hidden `personalization_sensitivity` (1.0–1.5×). An unknown/blank token renders as a blank space (Prowly fallback semantics) and slightly reduces reply chance. Mass-pitching the identical body to >3 different contacts in one day costs −2 reputation each additional send (Prowly: "Avoid mass pitching… Launching mass email campaigns can also affect email deliverability and your reputation as a sender").

### 5.6 Budget & economics
- Shipping fee $12.50 per shipped sample, charged to campaign budget **unless** the brand's hidden `covers_shipping` is true.
- Production cost $40 per published review.
- EMV per review = `product.retail_price × product.emv_base × platform_multiplier × quality_score`; platform multipliers: blog 8, youtube 12, instagram 6, tiktok 10 (fictionalized EMV/AVE concept — cf. Cision AVE, GRIN ROI reporting).
- Budget overspend blocks further sends/publishes (`BudgetExceeded`).

### 5.7 Reputation
Starts at 80. Decreases: spam report −8, bounce −3, follow-up before 3 days −5, third follow-up −10, mass pitch (after 3rd identical send) −2 each, unsubscribed −6. Increases: published review +5, positive exchange +1. Reputation <60 lowers all open/reply probabilities; reputation ≥75 is required at end.

### 5.8 Temporal rules
- Replies arrive mostly days 1–5 after send (hidden per-contact latency); brands ship 2–5 days after approval; transit 2–4 days.
- No reply after 7 days and all follow-ups used → `expired`.
- `end_date` cutoff: reviews published after day 30 don't count; `advance_time` past end date ends the campaign.

## 6. Reference Data

### Categories
Skincare, Beauty, Coffee & Tea, Outdoor Gear, Consumer Electronics, Snacks & Food, Home Fragrance, Fitness, Supplements, Apparel, Home Goods, Pet Care.

### Brands (10)
| brand_id | name | category | sample_policy | covers_shipping | response_speed | min_followers |
|---|---|---|---|---|---|---|
| brd_001 | Lumina Skincare | Skincare | reviews_only | false | 2 | 0 |
| brd_002 | BrewWorks Coffee | Coffee & Tea | gifting_open | true | 1 | 0 |
| brd_003 | NorthPeak Outdoor | Outdoor Gear | influencer_threshold | false | 4 | 10000 |
| brd_004 | PixelGadget | Consumer Electronics | paid_partnerships_only | false | 3 | 25000 |
| brd_005 | TerraBites Snacks | Snacks & Food | gifting_open | true | 2 | 0 |
| brd_006 | Solace Candles | Home Fragrance | reviews_only | false | 5 | 0 |
| brd_007 | Kinetik Fitness | Fitness | influencer_threshold | false | 3 | 5000 |
| brd_008 | Verde Botanicals | Beauty | gifting_open | true | 1 | 0 |
| brd_009 | ArcLight Audio | Consumer Electronics | paid_partnerships_only | false | 4 | 50000 |
| brd_010 | DailyDose Vitamins | Supplements | reviews_only | false | 2 | 0 |

### Contacts (12; hidden fields listed for implementer)
| contact_id | brand_id | first/last | title | email | city | categories | response_probability | personalization_sensitivity | email_quality |
|---|---|---|---|---|---|---|---|---|---|
| con_001 | brd_001 | Maya Chen | PR Manager | maya@luminaskincare.com | New York | Skincare, Beauty | 0.65 | 0.8 | high |
| con_002 | brd_001 | Dan Okafor | Communications Lead | dan@luminaskincare.com | Los Angeles | Skincare | 0.30 | 0.4 | high |
| con_003 | brd_002 | Lena Fischer | Founder & PR | lena@brewworks.coffee | Seattle | Coffee & Tea | 0.70 | 0.9 | high |
| con_004 | brd_003 | Tom Reyes | Brand Partnerships | tom@northpeak.com | Denver | Outdoor Gear | 0.35 | 0.6 | medium |
| con_005 | brd_004 | Priya Nair | PR Specialist | priya@pixelgadget.com | San Francisco | Consumer Electronics | 0.40 | 0.7 | high |
| con_006 | brd_005 | Sam Whitfield | Marketing & PR | sam@terrabites.com | Austin | Snacks & Food | 0.55 | 0.5 | high |
| con_007 | brd_006 | Grace Liu | Owner | grace@solacecandles.com | Portland | Home Fragrance | 0.25 | 0.3 | low |
| con_008 | brd_007 | Aisha Rahman | PR Manager | aisha@kinetikfitness.com | Chicago | Fitness | 0.45 | 0.6 | high |
| con_009 | brd_008 | Marco Silva | Influencer Relations | marco@verdebotanicals.com | Miami | Beauty | 0.60 | 0.8 | high |
| con_010 | brd_009 | Julia Kwan | Head of Comms | julia@arclightaudio.com | Toronto | Consumer Electronics | 0.20 | 0.5 | high |
| con_011 | brd_010 | Nate Brooks | PR Coordinator | nate@dailydose.vitamins | Boulder | Supplements | 0.50 | 0.7 | medium |
| con_012 | brd_002 | Erin Hall | Media Contact | erin@brewworks.coffee | Seattle | Coffee & Tea | 0.15 | 0.2 | medium |

### Products (16)
| product_id | brand_id | name | category | retail_price | emv_base | sample_stock |
|---|---|---|---|---|---|---|
| prd_001 | brd_001 | Lumina Glow Serum | Skincare | 48.00 | 8 | 20 |
| prd_002 | brd_001 | Lumina Night Cream | Skincare | 62.00 | 10 | 12 |
| prd_003 | brd_002 | Single-Origin Roast Box | Coffee & Tea | 29.00 | 6 | 25 |
| prd_004 | brd_002 | Pour-Over Starter Kit | Coffee & Tea | 55.00 | 9 | 8 |
| prd_005 | brd_003 | Summit 3-Season Tent | Outdoor Gear | 349.00 | 14 | 5 |
| prd_006 | brd_003 | TrailStride Hiking Boots | Outdoor Gear | 149.00 | 9 | 10 |
| prd_007 | brd_004 | PixelGadget Smart Watch | Consumer Electronics | 199.00 | 12 | 6 |
| prd_008 | brd_004 | PixelGadget Earbuds Pro | Consumer Electronics | 129.00 | 8 | 10 |
| prd_009 | brd_005 | Chili-Mango Snack Packs | Snacks & Food | 12.00 | 4 | 30 |
| prd_010 | brd_006 | Cedar & Sage Candle | Home Fragrance | 32.00 | 5 | 15 |
| prd_011 | brd_007 | Kinetik Resistance Bands | Fitness | 39.00 | 5 | 18 |
| prd_012 | brd_007 | Kinetik Yoga Mat Pro | Fitness | 79.00 | 7 | 9 |
| prd_013 | brd_008 | Verde Botanical Facial Oil | Beauty | 44.00 | 7 | 14 |
| prd_014 | brd_009 | ArcLight Noise-Cancel Headphones | Consumer Electronics | 299.00 | 15 | 4 |
| prd_015 | brd_010 | DailyDose Multivitamin | Supplements | 24.00 | 5 | 22 |
| prd_016 | brd_010 | DailyDose Sleep Gummies | Supplements | 19.00 | 4 | 18 |

### Spam-trigger words (subject/body scan)
`free`, `urgent`, `100%`, `guarantee`, `act now`, `limited time`, `winner`, `cash`, `no cost`, `double your`, `risk-free`, `click here`, ALL-CAPS words, `!!!`. Each hit raises spam/bounce risk (≥2 hits in subject → +35% chance of `spamreport`/`issue`).

### PersonalizationToken
`{{first_name}}`, `{{last_name}}`, `{{role}}`, `{{brand_name}}`, `{{product_name}}`, `{{category}}`, `{{city}}`, `{{country}}`, `{{greeting}}` — all resolve from the Contact/Product/Brand of the thread (Prowly token list, adapted).

### SamplePolicy
`reviews_only`, `gifting_open`, `influencer_threshold`, `paid_partnerships_only`.

### Email status enum (Muck Rack)
`Sent`, `Unsent`, `Scheduled`, `Opened`, `Clicked`, `Unknown`, `Issue`, `Unsubscribed`.

### Email event enum (SendGrid)
`processed`, `dropped`, `delivered`, `deferred`, `bounce`, `open`, `click`, `spamreport`, `unsubscribe`.

### Platform EMV multipliers
blog 8, youtube 12, instagram 6, tiktok 10.

## 7. Response Examples

### get_email_activity — verbatim shape from SendGrid Email Activity API (Filter all messages)
The environment returns this exact message-summary contract, with `status` one of `processed`/`delivered`/`not_delivered` and the `events` array following SendGrid's Filter messages by ID shape:
```json
{
  "messages": [
    {
      "from_email": "reviewer@samplechannel.com",
      "msg_id": "14c5d75ce93.dfd.64b469.filter0001",
      "subject": "Sample request: Lumina Glow Serum review for my channel",
      "to_email": "maya@luminaskincare.com",
      "status": "delivered",
      "opens_count": 1,
      "clicks_count": 0,
      "last_event_time": "2025-04-03T14:22:11Z",
      "events": [
        { "event_name": "processed", "processed": "2025-04-03T13:01:00Z" },
        { "event_name": "delivered", "processed": "2025-04-03T13:02:44Z" },
        { "event_name": "open", "processed": "2025-04-03T14:22:11Z", "is_unique": true }
      ]
    }
  ]
}
```
*Source: SendGrid "Filter all messages" (https://docs.sendgrid.com/api-reference/email-activity/filter-all-messages) and "Filter messages by ID" event examples; bounce example `{"email":"alex@example.com","timestamp":1513299569,"event":"bounce","reason":"500 unknown recipient","status":"5.0.0","type":"bounce"}` from the Event Webhook Reference informs `reason` values.*

### create_request → SampleRequest (draft)
```json
{
  "request_id": "req_1001",
  "campaign_id": "cmp_001",
  "contact_id": "con_001",
  "product_id": "prd_001",
  "status": "draft",
  "initial_email_id": "eml_2001",
  "expected_emv": 384.0,
  "shipping_fee": 12.5,
  "shipping_address": null,
  "deadline": null,
  "created_at": "2025-04-03T09:00:00Z"
}
```

### send_email → Email (sent)
```json
{
  "email_id": "eml_2001",
  "request_id": "req_1001",
  "contact_id": "con_001",
  "subject": "Sample request: Lumina Glow Serum review for my channel",
  "status": "sent",
  "is_follow_up": false,
  "follow_up_number": 0,
  "sg_message_id": "14c5d75ce93.dfd.64b469.filter0001",
  "sent_at": "2025-04-03T13:01:00Z",
  "suggestions": [
    { "severity": "green", "message": "Subject line present" },
    { "severity": "green", "message": "Personalized with 2 tokens" },
    { "severity": "yellow", "message": "Consider adding a clear call-to-action" }
  ]
}
```

### get_request → SampleRequest (approved) with thread
```json
{
  "request_id": "req_1001",
  "status": "approved",
  "contact_id": "con_001",
  "product_id": "prd_001",
  "emails": [
    { "email_id": "eml_2001", "subject": "Sample request: Lumina Glow Serum review for my channel", "status": "replied", "opened_at": "2025-04-03T14:22:11Z", "replied_at": "2025-04-05T10:04:00Z" },
    { "email_id": "eml_2003", "subject": "Sample request: Lumina Glow Serum review for my channel", "status": "sent", "is_follow_up": true, "follow_up_number": 1 }
  ],
  "replies": [
    { "reply_id": "rpl_301", "email_id": "eml_2001", "from_email": "maya@luminaskincare.com", "type": "question", "body": "Hi! Happy to send the Glow Serum — could you confirm your shipping address and audience size?", "received_at": "2025-04-05T10:04:00Z" }
  ],
  "shipping_address": { "street": "88 Canal St", "city": "New York", "zip": "10002", "country": "US" },
  "shipping_fee": 0.0,
  "expected_emv": 384.0,
  "updated_at": "2025-04-06T11:30:00Z"
}
```

### publish_review → ContentPiece
```json
{
  "content_id": "cnt_401",
  "request_id": "req_1001",
  "product_id": "prd_001",
  "platform": "youtube",
  "title": "I tested Lumina Glow Serum for 2 weeks — honest review",
  "status": "published",
  "quality_score": 0.92,
  "estimated_reach": 18400,
  "emv": 5299.2,
  "published_at": "2025-04-15T18:00:00Z"
}
```
*(EMV = 48 × 8 × 12 × 0.92 = 4239.4 rounded to 4239.4 — implementer should compute from the formula; sample shown for shape.)*

### get_dashboard → campaign summary
```json
{
  "campaign_id": "cmp_001",
  "day": 22,
  "status": "active",
  "funnel": { "sent": 9, "opened": 7, "clicked": 3, "replied": 5, "approved": 4, "shipped": 3, "received": 2, "published": 2, "declined": 1, "expired": 2 },
  "total_emv": 8100.4,
  "goal_emv": 30000.0,
  "goal_reviews": 4,
  "published_reviews": 2,
  "budget_spent": 255.0,
  "budget": 600.0,
  "reputation": 78,
  "open_rate": 0.78,
  "click_through_rate": 0.43,
  "bounce_rate": 0.11
}
```
*(Metrics mirror Muck Rack Pitch Analytics key metrics: Total Emails Sent, Open Rate, Click Through Rate, Bounce Rate.)*

### Search results for contacts (search_contacts)
```json
{
  "contacts": [
    { "contact_id": "con_001", "first_name": "Maya", "last_name": "Chen", "title": "PR Manager", "brand_name": "Lumina Skincare", "city": "New York", "categories": ["Skincare", "Beauty"], "last_pitched_at": null },
    { "contact_id": "con_009", "first_name": "Marco", "last_name": "Silva", "title": "Influencer Relations", "brand_name": "Verde Botanicals", "city": "Miami", "categories": ["Beauty"], "last_pitched_at": "2025-03-28" }
  ],
  "total": 2
}
```