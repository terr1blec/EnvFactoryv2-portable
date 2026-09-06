# 1. Direction
**TownSquare** — a local-business event promotion environment in which the agent runs a single flagship in-store event through three real-world promotion channels (Facebook Pages/Events via the Graph API, WhatsApp Business via the Cloud API, and Nextdoor as the local-media channel via the Publish API) and tracks RSVPs and door check-in through a unified attendee ledger modeled on the Eventbrite Attendee/check-in API. It fills the gap of a **marketer-side, multi-channel local-event promotion workflow** — none of the existing environments cover promoting one event across owned social, messaging, and neighborhood channels with RSVP aggregation, WhatsApp template approval/quality limits, or venue-capacity/check-in dynamics (closest neighbors: FeedPulse is platform-side recommendation; DealFlow is CRM; ActivityBooking is a tours marketplace).

# 2. Overview
The agent is the owner of **Bloom & Barrel**, a plant shop + café in Maple Grove, promoting one free event — **"Succulent Night: Propagation Workshop + Tasting"** — over a 21-day window (day 0 → event night on day 21). The environment reproduces, end to end, the way a local business actually promotes an event in 2026:

- **Facebook** (Graph API, v25.0): create the Event on the business Page (`POST /{page-id}/events`), edit/cancel it, read the Event object's RSVP counts (`attending_count`, `maybe_count`, `interested_count`, `declined_count`, `noreply_count`), invite followers (`POST /{event-id}/invited`), publish Page posts (`POST /{page-id}/feed`), read post objects/insights, and boost a post (Marketing API "boost a post" flow: `object_story_id` ad creative + budgeted ad set).
- **WhatsApp** (Cloud API): manage the business phone number (`quality_rating`, `messaging_limit_tier`), create message templates (`POST /{waba-id}/message_templates`) that must pass review (`IN_REVIEW → APPROVED/REJECTED`), send template messages (`POST /{phone-number-id}/messages` with `type=template`), send free-form service messages only inside a 24-hour customer-service window, and observe per-message status webhooks (`sent/delivered/read/failed`).
- **Nextdoor** (Publish API) as the **local media channel**: create an event post (`POST /external/api/partner/v1/post/event/`), edit/delete it, and read back the `share_link` and neighborhood interaction metrics.
- **RSVP tracking** (unified ledger modeled on Eventbrite): every channel produces attendee records with `profile`, `status`, `checked_in`, `barcodes`, and `source_channel`; on event night the agent checks attendees in (Eventbrite check-in semantics) and must hit confirmed-RSVP and check-in-rate goals without blowing the promotion budget or tripping channel penalties.

The core loop is: create event → promote across channels over days → watch RSVPs accumulate (deduped across channels) → remind tactically → check in on event night → `declare_success`.

# 3. Entities

### 3.1 Business (static domain model)
Purpose: the local business whose event is being promoted; binds all channel credentials and the win-condition constants.
| field | type | constraints / default | description |
|---|---|---|---|
| business_id | string | pattern `bus_` + digits, set once | unique id |
| name | string | "Bloom & Barrel" | display name |
| category | string | enum: `RESTAURANT`, `RETAIL`, `SERVICES`, `GROCERY` | business category |
| address / city / state | string | 1-200 chars / 1-100 / 2-char code | venue street address |
| timezone | string | IANA (default `America/Los_Angeles`) | all event times are local |
| venue_capacity | integer | 60 | max unique attendees; exceeding it overbooks the event |
| promotion_budget_cents | integer | 25000 ($250) | total budget for boosts |
| facebook_page_id | string | FK to FacebookPage | linked Page |
| whatsapp_waba_id | string | FK | linked WhatsApp Business Account |
| whatsapp_phone_number_id | string | FK | sending phone number |
| nextdoor_profile_id | string | FK to NextdoorProfile | profile used to post (BUSINESS type) |
| eventbrite_event_id | string | FK to RsvpPage | canonical RSVP page id |

### 3.2 FacebookPage
Purpose: the Facebook Page the business owns; audience size drives organic reach. Modeled on the Graph API Page object (`GET /{page-id}?fields=id,name,about,category,fan_count`, Permissions: `pages_show_list`, `pages_read_engagement` — [Meta Pages API docs](https://developers.facebook.com/docs/pages-api/)).
| field | type | constraints / default | description |
|---|---|---|---|
| id | string | numeric string, set once | Page ID |
| name | string | | Page name |
| about | string | | short description |
| category | string | | e.g., "Shopping & Retail" |
| fan_count | integer | ≈ 1,480 | number of followers (drives organic reach) |
| city / state | string | | Page location |
| created_time | datetime | | |

### 3.3 FacebookEvent
Purpose: the promoted event; RSVP counts are the Facebook channel's contribution to the RSVP ledger. Fields follow the [Graph API Event object reference (v25.0)](https://developers.facebook.com/docs/graph-api/reference/event/).
| field | type | constraints / default | description |
|---|---|---|---|
| id | numeric string | set on create | event ID |
| name | string | required, max 100 chars | event name |
| description | string | | long-form description |
| category | enum | see Reference Data 6.1 | event category (e.g., `PARTIES`, `FOODS`, `GARDENING`) |
| start_time | string | ISO 8601, required | event start |
| end_time | string | ISO 8601 | event end |
| timezone | string | IANA | event timezone |
| place | dict | `{id, name, location{city, state, country, latitude, longitude}}` | venue place |
| location | string | | free-text location (used at creation) |
| cover | dict | `{source, offset_x, offset_y}` | cover photo |
| ticket_uri | string | | RSVP/ticket URL (links to Eventbrite page) |
| is_online | bool | default false | whether online event |
| online_event_setup | dict | `{third_party_url}` | required when is_online |
| is_page_owned | bool | true (created by Page) | |
| is_draft | bool | false at creation | draft vs published |
| is_canceled | bool | false | set true by cancel |
| guest_list_enabled | bool | | |
| can_guests_invite | bool | | |
| attending_count | int32 | ≥0 | people attending |
| maybe_count | int32 | ≥0 | people who may go |
| interested_count | int32 | ≥0 | people interested |
| declined_count | int32 | ≥0 | people who declined |
| noreply_count | int32 | ≥0 | invited, not replied |
| owner | dict | `{id, name}` | creating Page |
| created_time / updated_time | datetime | | |
| type | enum | `private`, `public`, `group`, `community` | privacy type |

### 3.4 FacebookPost
Purpose: Page feed posts that drive traffic to the event; organic reach decays over time. Fields from the [Graph API Post reference (v25.0)](https://developers.facebook.com/docs/graph-api/reference/post).
| field | type | constraints / default | description |
|---|---|---|---|
| id | token (Post ID) | set on create | post ID |
| message | string | | the post text |
| created_time | datetime | | |
| permalink_url | uri | | permanent URL |
| is_published | bool | true | |
| is_eligible_for_promotion | bool | | whether boostable |
| from | User\|Page | `{id, name}` | posting Page |
| shares | struct | `{count}` | share count |
| type | string | | object type |
| status_type | string | | e.g., `added_photos` |
| linked_event_id | string | FK to FacebookEvent | event this post promotes (own field) |

### 3.5 FacebookPromotion (boosted post)
Purpose: paid amplification of a post; modeled on the Facebook Marketing API "boost a post" flow (`POST /act_{ad_account_id}/adcreatives` with `object_story_id`, plus a budgeted ad set; metrics `impressions`, `reach`, `clicks`, `ctr`, `cpm`, `spend` — [Boost Existing Facebook Posts](https://developers.facebook.com/documentation/ads-commerce/marketing-api/ad-creative/partnership-ads/ads-creation/boost-existing-fb-post), [FB Business help: boosted posts](https://www.facebook.com/business/help/317083072148603)).
| field | type | constraints / default | description |
|---|---|---|---|
| id | numeric string | set on create | ad ID |
| post_id | FK | | the boosted post |
| ad_account_id | string | | billing ad account |
| status | enum | `ACTIVE`, `PAUSED`, `DELETED`, `ARCHIVED` | delivery status |
| budget_cents | integer | >0 | total budget |
| spent_cents | integer | 0→budget | accrued daily |
| start_time / end_time | datetime | | schedule |
| goal | enum | `engagement`, `link_clicks`, `event_responses`, `local_business_promotion` | objective |
| targeting | dict | `{geo_locations, age_min, age_max, interests[]}` | audience |
| metrics | dict | `{impressions, reach, clicks, ctr, cpm, spend, results}` | updated daily |

### 3.6 WhatsAppPhoneNumber
Purpose: the business WhatsApp number; quality rating and messaging limits gate broadcast capacity. Fields from the [WhatsApp Phone Numbers API](https://developers.facebook.com/documentation/business-messaging/whatsapp/reference/whatsapp-business-account/phone-number-management-api) (response example: `id, display_phone_number, verified_name, status, quality_rating, country_code, code_verification_status, account_mode, host_platform, messaging_limit_tier`).
| field | type | constraints / default | description |
|---|---|---|---|
| id | string | set once | phone number ID |
| display_phone_number | string | `+1 631-555-0199` | display number |
| verified_name | string | "Bloom & Barrel" | |
| status | enum | `CONNECTED`, `PENDING`, `FLAGGED`, `DEACTIVATED` | |
| quality_rating | enum | `GREEN`, `YELLOW`, `RED`, `UNKNOWN` | updated daily from complaints/blocks |
| country_code / country_dial_code | string | "US" / "1" | |
| code_verification_status | enum | `VERIFIED`, `NOT_VERIFIED` | |
| account_mode | enum | `SANDBOX`, `LIVE` | |
| host_platform | enum | `CLOUD_API` | |
| messaging_limit_tier | enum | `TIER_250`, `TIER_2K`, `TIER_10K`, `TIER_100K`, `TIER_UNLIMITED` | max unique users per moving 24h outside windows |
| throughput | dict | `{level}` | send rate |

### 3.7 WhatsAppContact
Purpose: an opted-in recipient; opt-in status and hidden complaint counters drive quality. (WhatsApp requires users to opt in before messaging — [Meta: Getting opt-in](https://developers.facebook.com/documentation/business-messaging/whatsapp/getting-opt-in).)
| field | type | constraints / default | description |
|---|---|---|---|
| wa_id | string | E.164 | WhatsApp user id |
| phone | string | `+1 ...` | display phone |
| first_name / last_name | string | | |
| opt_in_status | enum | `IN`, `OUT` | IN = consent to receive |
| segment | enum | `regulars`, `lapsed`, `event_attendees`, `new` | audience grouping (own data) |
| open_conversation_until | datetime \| null | null | 24h customer-service window expiry (set when contact messages in) |
| complaints_count | integer | hidden | blocks/spam reports (hidden) |
| last_message_at | datetime | | |

### 3.8 MessageTemplate
Purpose: pre-approved WhatsApp message templates; only APPROVED templates can be sent outside the 24h window. Fields/statuses from the [Meta Template fundamentals](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/overview) and template review docs.
| field | type | constraints / default | description |
|---|---|---|---|
| id | string | set on create | template ID |
| name | string | lowercase+underscores, ≤512 chars | |
| category | enum | `AUTHENTICATION`, `MARKETING`, `UTILITY` | |
| language | string | e.g., `en_US` | |
| parameter_format | enum | `positional` (default), `named` | |
| components | list | `[{type: HEADER\|BODY\|FOOTER\|BUTTONS, ...}]` | template content |
| status | enum | see Reference Data 6.3 | `IN_REVIEW → APPROVED/REJECTED` etc. |
| quality_rating | enum | `QUALITY_PENDING`, `HIGH`, `MEDIUM`, `LOW` | active-template rating |
| created_time | datetime | | |
| sent_count | integer | ≥0 | messages sent with it |

### 3.9 WhatsAppMessage
Purpose: each outbound message and its delivery lifecycle. Send response and status webhook shapes verbatim from the [Meta Messages API](https://developers.facebook.com/documentation/business-messaging/whatsapp/reference/whatsapp-business-phone-number/message-api) and [status messages webhook reference](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status).
| field | type | constraints / default | description |
|---|---|---|---|
| id | string | `wamid.HBg...` | message ID |
| to / recipient_id | string | E.164 | recipient |
| type | enum | `text`, `template`, `interactive` | |
| template | dict | `{name, language{code}, components[]}` | for template msgs |
| status | enum | `accepted`, `sent`, `delivered`, `read`, `failed` | advances with time |
| timestamp | string | unix | status trigger time |
| errors | list | `[{code, title, message, error_data}]` | present on failed |
| pricing | dict | `{billable, pricing_model, type, category}` | on sent/delivered/read |
| conversation | dict | `{id, expiration_timestamp, origin{type}}` | on sent |
| template_reviewed_sent | bool | | whether counted toward limit |

### 3.10 NextdoorProfile
Purpose: the identity used to post on Nextdoor. From the [Nextdoor /me/profiles API](https://developer.nextdoor.com/reference/me-copy.md).
| field | type | constraints / default | description |
|---|---|---|---|
| id | string | | profile ID |
| profile_type | enum | `NEIGHBOR`, `BUSINESS`, `AGENCY` | entity pages can't create event posts (business/neighbor can) |
| name | string | | display name |
| city / state | string | | |
| avatar_url | string | | |

### 3.11 NextdoorPost
Purpose: the local-media event listing. Request/response from the [Nextdoor Create event post API](https://developer.nextdoor.com/reference/create-event-post).
| field | type | constraints / default | description |
|---|---|---|---|
| post_share_id | string | set on create | unique post identifier |
| share_link | string | `https://nextdoor.com/p/{post_share_id}` | public URL |
| event | dict | `{title, description, startTime, endTime, coverPhoto, virtualEventLink}` | event payload |
| body_text | string | ≤8,192 bytes | post body |
| hashtag | string | no spaces | optional hashtag |
| media_attachments | list | ≤10 | media URLs |
| lat / lon | float | | geotag |
| status | enum | `LIVE`, `DELETED`, `FLAGGED`, `PENDING` | |
| neighborhood_name | string | | derived from geo |
| metrics | dict | `{comments_count, reactions_count, views}` | interaction metrics (from "Get your posts" API) |
| created_time | datetime | | |

### 3.12 Attendee (unified RSVP record)
Purpose: every confirmed RSVP from any channel, deduped, with event-day check-in state. Object shape verbatim from the [Eventbrite Attendee API](https://www.eventbrite.com/platform/docs/attendees) plus a `source_channel` field.
| field | type | constraints / default | description |
|---|---|---|---|
| id | string | | attendee ID |
| event_id | string | FK | canonical RSVP page id |
| order_id | string | | grouping (party) id |
| profile | dict | `{first_name, last_name, email, name, addresses{}}` | |
| quantity | integer | 1 | seats held |
| checked_in | bool | false→true | check-in state |
| status | string | `Attending`, `Checked In`, `Cancelled`, `Not Attending` | |
| barcodes | list | `[{status, barcode, checkin_type, checkin_method}]` | ticket barcodes |
| ticket_class_name | string | "General Admission" | |
| created / changed | datetime | | |
| source_channel | enum | `FACEBOOK`, `WHATSAPP`, `NEXTDOOR`, `WALK_IN` | where the RSVP came from (own field) |
| rsvp_status | enum | `confirmed`, `maybe`, `declined` | ledger status |
| fb_user_id / wa_id / email | string \| null | | dedupe keys |
| is_duplicate | bool | false | merged duplicate |

### 3.13 CampaignState (simulation state)
Purpose: time, budget, goals, and win conditions.
| field | type | constraints / default | description |
|---|---|---|---|
| day | integer | 0..21 | current day (event night = day 21) |
| is_active | bool | true | episode running |
| total_calls | integer | 0..200 | tool calls used |
| call_limit | integer | 200 | max calls |
| budget_cents | integer | 25000 | promotion budget |
| spent_cents | integer | 0 | accrued spend |
| goal_confirmed_rsvps | integer | 50 | unique confirmed RSVPs needed |
| goal_checkin_rate | float | 0.65 | checked_in / confirmed on event night |
| event_id / rsvp_page_id | FK | | active event + RSVP page |
| last_summary | dict | | per-day summary from advance_time |

# 4. Tools

All tools are prefixed by channel; parameter names follow the real APIs. Errors returned as `{error: {message, type, code}}`-style strings (Graph API error shape), or plain error strings for Nextdoor/Eventbrite.

### Facebook channel (Graph API)
1. **get_page(page_id)** — `GET /{page-id}?fields=id,name,about,category,fan_count`. Returns FacebookPage. Errors: `Invalid Page ID` (code 100).
2. **create_event(page_id, name, start_time, end_time, description, location, category, cover, ticket_uri, is_online, online_event_setup)** — `POST /{page-id}/events` (parameters per [Graph API Event creation](https://reintech.io/blog/managing-facebook-events-graph-api): name, start_time ISO 8601, end_time, description, location, ticket_uri, is_online, online_event_setup{third_party_url}). Creates FacebookEvent (`is_page_owned=true`, `is_draft=false`) and records `ticket_uri` → the Eventbrite RSVP page. Returns `{"id": "<event-id>"}`. Errors: `Invalid parameter` (100), `Permissions error` (200), `(#289) start_time must be in the future`.
3. **update_event(event_id, ...same params..., is_canceled)** — `POST /{event-id}` with only changed fields. Setting `is_canceled=true` marks the event canceled (win check fails). Returns `{"success": true}`. Errors: `Invalid event id`, `Event already canceled`.
4. **get_event(event_id, fields)** — `GET /{event-id}?fields=id,name,attending_count,maybe_count,interested_count,declined_count,noreply_count,is_canceled,is_draft,is_page_owned,start_time,end_time,category,cover,place,owner,description,ticket_uri,updated_time`. Returns FacebookEvent. Errors: `(#100) Invalid event id`.
5. **invite_to_event(event_id, users)** — `POST /{event-id}/invited?users=USER_ID1,USER_ID2` ([Graph API event management](https://developers.facebook.com/blog/post/560/)). Adds up to 20 users to the invite list (they start `noreply`, may later RSVP). Returns `true`. Errors: `Permissions error` (requires `rsvp_event`), `Users must be followers of the Page` (own rule).
6. **get_event_rsvps(event_id, rsvp_status)** — `GET /{event-id}/attending` (or `maybe`, `declined`, `noreply`) ([/event/attending reference](https://developers.facebook.com/docs/graph-api/reference/event/attending/)). Returns `{data: [{id, name, rsvp_status}]}` with `rsvp_status` ∈ `attending|unsure|declined|not_replied`. Errors: `Invalid event id`.
7. **publish_page_post(page_id, message, link, picture, published)** — `POST /{page-id}/feed` (Perm: `pages_manage_posts`; [Pages API getting started](https://developers.facebook.com/docs/pages-api/getting-started/)). Creates FacebookPost with `is_published=true` (or scheduled). Returns `{"id": "<post-id>"}`. Errors: `(#100) Invalid message`, `Permissions error`.
8. **get_post(post_id)** — `GET /{post-id}`. Returns FacebookPost (id, message, created_time, permalink_url, is_published, is_eligible_for_promotion, shares, from). Errors: `Invalid post id`.
9. **get_post_insights(post_id)** — Page post insights, modeled on the [Page Insights API](https://developers.facebook.com/docs/graph-api/reference/page/insights/) metrics (`post_impressions`, `post_impressions_unique`, `post_engaged_users`). Returns `{post_impressions, post_engaged_users, reactions_total}` (simulated from reach model). Errors: `Insights not available for post`.
10. **boost_post(post_id, budget_cents, duration_days, goal, min_age, max_age, geo_locations, interests)** — "Boost a post" flow via the Marketing API: creates ad creative from `object_story_id` and a budgeted ad set ([Boost Existing FB Posts](https://developers.facebook.com/documentation/ads-commerce/marketing-api/ad-creative/partnership-ads/ads-creation/boost-existing-fb-post); objectives per [FB Business help](https://www.facebook.com/business/help/317083072148603)). Requires `is_eligible_for_promotion` on the post and `budget_cents ≥ 1000` (≈ $10 daily minimum — [Ayrshare: FB requires min bid, ≥30h run](https://www.ayrshare.com/blog/facebook-ads-api-boosting-with-the-marketing-api/)). Reserves budget; returns `{"id": "<ad-id>", "status": "ACTIVE", "budget_cents": ..., "goal": ...}`. Errors: `Post not eligible for promotion`, `Insufficient budget`, `Budget must be at least $10`.

### WhatsApp channel (Cloud API)
11. **get_whatsapp_phone_number(phone_number_id)** — `GET /{phone-number-id}?fields=id,display_phone_number,verified_name,status,quality_rating,messaging_limit_tier,throughput` ([Phone Numbers API](https://developers.facebook.com/documentation/business-messaging/whatsapp/reference/whatsapp-business-account/phone-number-management-api)). Returns WhatsAppPhoneNumber. Errors: `Invalid phone number id`.
12. **create_message_template(waba_id, name, category, language, parameter_format, components)** — `POST /{waba-id}/message_templates` (common syntax per [Template fundamentals](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/overview)). Category must be `MARKETING`, `UTILITY`, or `AUTHENTICATION`; names are lowercase+underscores; body variables use `{{1}}` (positional) or `{{name}}` (named) with examples. Sets status `IN_REVIEW` (review up to 24h). Returns `{"id": "<template-id>"}`. Errors: `TAG_CONTENT_MISMATCH`, `INVALID_FORMAT`, `Template limit reached (100/hour)`.
13. **get_message_template(template_id, fields)** — `GET /{template-id}?fields=status` returns `{"status": "APPROVED", "id": "..."}` (verbatim from [Template fundamentals](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/overview)). Errors: `Invalid template id`.
14. **send_template_message(phone_number_id, to, template)** — `POST /{phone-number-id}/messages` with `messaging_product: "whatsapp", recipient_type: "individual", to, type: "template", template: {name, language{code}, components[]}` ([send-messages](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages)). Requires template `APPROVED`; recipient must be opted in; enforced against messaging tier (unique users per moving 24h outside windows). Returns send response `{messaging_product, contacts[{input, wa_id}], messages[{id}]}`. Creates WhatsAppMessage with status `accepted`. Errors: `(#131030) Recipient phone number not in allowed list`, `Template not approved`, `Messaging limit reached for this tier` (error 131049-style), `(#132000) Contact has not opted in`.
15. **send_text_message(phone_number_id, to, body)** — `POST /{phone-number-id}/messages` with `type: "text", text: {body, preview_url}`. Service messages are only allowed **inside** the 24h customer-service window ([send-messages, service messages](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages)). Errors: `Customer service window closed — use a template` (error 131045-style), `Opt-in required`.
16. **get_message_status(message_id)** — returns the status-webhook-shaped object `{id, status, timestamp, recipient_id, errors?, pricing?, conversation?}` ([status webhook reference](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status)). Status advances `accepted → sent → delivered → read` on advance_time; `failed` when undeliverable. Errors: `Message not found`.
17. **list_whatsapp_contacts(opt_in_status, segment)** — lists WhatsAppContacts with opt-in and segment filters. Read-only.

### Nextdoor channel (Publish API)
18. **get_nextdoor_profiles()** — `GET /me/profiles` ([reference](https://developer.nextdoor.com/reference/me-copy.md)). Returns `[{id, profile_type, name, ...}]`. Read-only.
19. **create_event_post(title, description, startTime, endTime, body_text, hashtag, media_attachments, lat, lon, coverPhoto, virtualEventLink)** — `POST /external/api/partner/v1/post/event/` with query params `event{title, description, startTime (required), endTime, coverPhoto, virtualEventLink}`, `body_text` (required, ≤8,192 bytes), `hashtag` (no spaces), `media_attachments` (≤10), `lat`, `lon` ([Create event post](https://developer.nextdoor.com/reference/create-event-post)). Scope `post:write`; entity/agency pages cannot create event posts (must be NEIGHBOR or BUSINESS profile). Returns `{"share_link": "https://nextdoor.com/p/{post_share_id}", "post_share_id": "..."}`. Errors: `Missing required parameter: event.startTime`, `Body text exceeds 8,192 characters`, `Media attachment limit is 10`, `Profile type AGENCY cannot create event posts`.
20. **edit_post(post_share_id, event, body_text, hashtag)** — edit an event post ([Edit a post](https://developer.nextdoor.com/reference/edit-a-post.md)). Returns updated post. Errors: `Post not found`, `Cannot edit flagged post`.
21. **delete_post(post_share_id)** — `DELETE` the post ([Delete a post](https://developer.nextdoor.com/reference/delete-a-post.md)). Returns success. Errors: `Post not found`.
22. **get_nextdoor_post(post_share_id)** — returns NextdoorPost with status and interaction metrics (`comments_count`, `reactions_count`, `views` — from [Get your posts with Publish API](https://developer.nextdoor.com/reference/get-your-profiles.md)). Errors: `Post not found`.

### RSVP tracking & event night (Eventbrite-modeled ledger)
23. **list_attendees(event_id, status)** — `GET /v3/events/{event_id}/attendees/` returning paginated `{pagination: {...}, attendees: [...]}` ([Eventbrite attendees](https://www.eventbrite.com/platform/docs/attendees)); `status` filter `attending | not_attending | unpaid`. Returns the unified ledger (all channels). Errors: `EVENT_NOT_FOUND`.
24. **checkin_attendee(event_id, attendee_id)** — Eventbrite check-in semantics: marks `checked_in=true`, `status="Checked In"`, `barcodes[0].status="used"`, records `checkin_type`/`checkin_method`. If venue is over capacity (confirmed > 60), check-in of excess attendees sets `status="Turned Away"` (own rule). Returns the Attendee object. Errors: `ATTENDEE_NOT_FOUND`, `ATTENDEE_ALREADY_CHECKED_IN`, `EVENT_OVER_CAPACITY`.
25. **get_rsvp_report()** — unified funnel: `{day, total_confirmed, total_unique, capacity, by_channel: {facebook: {attending, maybe, interested}, whatsapp: {replied_yes}, nextdoor: {registrations}}, duplicates_merged, expected_checkin_rate (forecast), budget_spent, whatsapp_quality, overbooked: bool}`. Read-only.

### Simulation control
26. **advance_time(days=1)** — advances the calendar; simulates one day of channel dynamics (see State & Rules). Returns `last_summary` with new RSVPs per channel, template status changes, quality updates, spend, and alerts. Errors: `Cannot advance past event day — check in attendees first` (if day + days > 21).
27. **declare_success()** — win check on event night: requires day == 21 and all checks (below). Returns SUCCESS/FAILURE message. Errors: none (returns failure detail).

# 5. State & Rules

### 5.1 Timeline
- Day 0 = campaign start; **day 21 = event night**. `advance_time(days)` advances `day`; when day reaches 21, promotion tools (posting, boosting, sending new WhatsApp broadcasts, editing Nextdoor posts) fail with `Event is today — promotion window closed`; RSVP intake ends and only `checkin_attendee`/`list_attendees`/`get_rsvp_report`/`declare_success` remain.
- Win conditions at `declare_success`: (a) unique confirmed RSVPs ≥ 50; (b) `checked_in / confirmed` ≥ 0.65; (c) `spent_cents ≤ budget_cents`; (d) WhatsApp `quality_rating != RED`; (e) Facebook event not `is_canceled`; (f) Nextdoor event post not `DELETED`/`FLAGGED`; (g) not overbooked (confirmed ≤ capacity 60) — overbooking causes check-in turn-aways and drops the check-in rate.

### 5.2 Facebook dynamics (hidden, discoverable)
- **Organic reach decay**: each post's daily reach = `base_reach × 0.55^(days_since_publish)`. `base_reach ≈ 0.08 × fan_count` for a post with an image + event link; a text-only post ≈ 0.05 × fan_count; a post without an event link ≈ 0.06 × fan_count.
- **Posting fatigue**: publishing > 2 posts/week reduces all subsequent `base_reach` by 20% each (cumulative), so blasting the feed backfires (grounded in real-world organic-reach decline, [FB Business: organic reach](https://www.facebook.com/business/help/317083072148603)).
- **RSVP conversion from posts**: readers click through to the event at ~3% and of those ~40% become `interested`, later converting to `attending` at 35–45% — the classic interested→attending funnel reflected in the Event counts.
- **Boost**: `boost_post` daily spend = `budget / (duration_days)` while ACTIVE; boosted reach ≈ 3–6× organic; `goal=event_responses` yields higher RSVP cost-efficiency than `engagement`. Ad goes `PAUSED` if budget exhausted, `ARCHIVED` after end date. Boost metrics update each `advance_time`.
- **Event invite edge**: invited followers who don't reply appear in `noreply_count`; they may later flip to attending/maybe/declined.

### 5.3 WhatsApp dynamics (hidden, discoverable)
- **Template lifecycle**: created → `IN_REVIEW` → (after ~24h simulated) `APPROVED` or `REJECTED`; REJECTED templates can be edited and resubmitted. APPROVED templates carry quality ratings (`QUALITY_PENDING → HIGH/MEDIUM/LOW`); if LOW persists ~7 days → `PAUSED` (can't send); persists → `DISABLED` ([Template fundamentals](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/overview), [WhatsApp template statuses](https://www.twilio.com/docs/whatsapp/tutorial/message-template-approvals-statuses)).
- **Messaging limits**: start `TIER_250`; after 2,000 delivered high-quality template messages (scaling path) → `TIER_2K`; automatic scaling to `TIER_10K → 100K → UNLIMITED` when ≥50% of current limit used in last 7 days **and** quality is high; RED quality freezes/demotes tiers; tier recheck happens in `advance_time` (Meta: "increases by one level within 6 hours" — [Messaging Limits](https://developers.facebook.com/documentation/business-messaging/whatsapp/messaging-limits)). Sending to unique users beyond the tier fails with a `failed` status (error 131049-style: "This message was not delivered to maintain healthy ecosystem engagement.").
- **Customer-service window**: a contact who replies to the business opens a 24h window (`open_conversation_until`); inside it, free-form `send_text_message` (reminders, follow-ups) is allowed and is free ([send-messages](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages)). Outside the window only approved templates work.
- **Quality & opt-in**: sending templates to `opt_in_status=OUT` contacts or too-frequent messaging (more than 1 reminder per contact per 48h) raises hidden `complaints_count`; daily quality = f(complaints, blocks); GREEN → YELLOW → RED over days; RED freezes tier and triggers `get_whatsapp_phone_number` to show `quality_rating: "RED"`.
- **Reply parsing**: template recipients may reply "Yes"/"Count me in"/"Interested" (or emoji) → recorded as confirmed RSVPs via `source_channel=WHATSAPP`; "No"/"Can't make it" → declined. Replies also open the service window (enabling reminders).

### 5.4 Nextdoor dynamics (hidden, discoverable)
- Event posts require `event.title`, `event.description`, `event.startTime` (the API lists only these as required — [Create event post](https://developer.nextdoor.com/reference/create-event-post)); missing `endTime` or empty `body_text` reduces visibility; posts with a complete description + hashtag + geotag reach more neighbors.
- Only NEIGHBOR or BUSINESS profiles can create event posts (AGENCY/entity pages cannot — documented).
- Repeated identical posts within 24h (spam-like) risk `FLAGGED → DELETED`; a deleted post counts against the win check.
- Registrations arrive when neighbors click the Eventbrite link in the description (~2–4% of views), `source_channel=NEXTDOOR`.
- `lat`/`lon` are rounded to 3 decimals (documented for the Search API) and posts are only eligible for local discovery within ~7 days ([Nextdoor search events](https://developer.nextdoor.com/reference/search-event-items)).

### 5.5 RSVP ledger & venue
- **Dedupe**: attendees are merged by normalized phone (`wa_id`) or email; ~30% of WhatsApp contacts also follow the Facebook Page, so raw per-channel sums overcount — `get_rsvp_report` shows `duplicates_merged` and `total_unique`.
- **Capacity**: unique confirmed RSVPs may not exceed venue_capacity 60; exceeding it sets `overbooked=true`, causes turn-aways at check-in (penalty to check-in rate).
- **No-show model** (hidden): check-in probability by source: FACEBOOK attending ≈ 0.75, FACEBOOK maybe ≈ 0.25, WHATSAPP yes ≈ 0.85, NEXTDOOR registration ≈ 0.60, WALK_IN ≈ 0.95. A WhatsApp reminder (service message, T-1 day) within the window lifts WHATSAPP show-rate by ~+0.10 and NEXTDOOR by ~+0.05; a second reminder inside 48h triggers complaints instead.

### 5.6 Cross-entity rules
- `create_event` requires the Page; `boost_post` requires a published post with `is_eligible_for_promotion=true`; `send_template_message` requires an APPROVED template and an opted-in recipient within the tier; `create_event_post` requires a BUSINESS/NEIGHBOR Nextdoor profile.
- Budget is shared: `spent_cents` accrues from active boosts only (WhatsApp template sends are priced per conversation in reality — for simulation, template conversations bill a nominal per-conversation cost that also accrues to spend when `marketing` category applies, per [WhatsApp pricing](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing)). Spending over budget blocks new `boost_post` calls (`Insufficient budget`).

# 6. Reference Data

### 6.1 Facebook event categories (verbatim enum from [Event reference](https://developers.facebook.com/docs/graph-api/reference/event/))
`CLASSIC_LITERATURE, COMEDY, CRAFTS, DANCE, DRINKS, FITNESS_AND_WORKOUTS, FOODS, GAMES, GARDENING, HEALTH_AND_MEDICAL, HEALTHY_LIVING_AND_SELF_CARE, HOME_AND_GARDEN, MUSIC_AND_AUDIO, PARTIES, PROFESSIONAL_NETWORKING, RELIGIONS, SHOPPING_EVENT, SOCIAL_ISSUES, SPORTS, THEATER, TV_AND_MOVIES, VISUAL_ARTS`

### 6.2 Facebook event type (privacy) enum
`private, public, group, community`

### 6.3 WhatsApp template statuses (verbatim from [Template fundamentals](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/overview) + Twilio)
`IN_APPEAL, PENDING, REJECTED, APPROVED, PAUSED, DISABLED, ARCHIVED, IN_REVIEW`

### 6.4 WhatsApp template categories
`AUTHENTICATION, MARKETING, UTILITY`

### 6.5 WhatsApp phone-number quality ratings (verbatim from [Phone Numbers API](https://developers.facebook.com/documentation/business-messaging/whatsapp/reference/whatsapp-business-account/phone-number-management-api))
`GREEN, YELLOW, RED, UNKNOWN`

### 6.6 WhatsApp messaging limit tiers (from [Messaging Limits](https://developers.facebook.com/documentation/business-messaging/whatsapp/messaging-limits))
`TIER_250 (new portfolios) → TIER_2K (scaling path: 2,000 delivered high-quality template messages / 30 days) → TIER_10K → TIER_100K → TIER_UNLIMITED (automatic scaling, ≥50% utilization + high quality, +1 level within 6h)`

### 6.7 WhatsApp contact list (seed, ~14 entries; `*` = hidden fields)
| wa_id | first_name | segment | opt_in_status | last_message_at | complaints* |
|---|---|---|---|---|---|
| +16315550101 | Maya | regulars | IN | day -3 | 0 |
| +16315550102 | Devon | regulars | IN | day -10 | 0 |
| +16315550103 | Priya | regulars | IN | day -1 | 1 |
| +16315550104 | Sam | lapsed | IN | day -60 | 0 |
| +16315550105 | Rosa | event_attendees | IN | day -90 | 2 |
| +16315550106 | Theo | lapsed | OUT | day -120 | 4 |
| +16315550107 | Lena | new | IN | day 0 | 0 |
| +16315550108 | Marcus | regulars | IN | day -5 | 0 |
| +16315550109 | Aisha | event_attendees | IN | day -70 | 1 |
| +16315550110 | Ben | lapsed | OUT | day -200 | 3 |
| +16315550111 | Nina | regulars | IN | day -2 | 0 |
| +16315550112 | Carl | new | IN | day 0 | 0 |
| +16315550113 | Zoe | regulars | IN | day -8 | 0 |
| +16315550114 | Eli | lapsed | IN | day -45 | 0 |

### 6.8 Nextdoor profile types (from [Nextdoor docs](https://developer.nextdoor.com/docs/account-profiles.md))
`NEIGHBOR, BUSINESS, AGENCY` (entity/agency pages cannot create event posts)

### 6.9 Nextdoor neighborhoods (seed)
`Maple Grove Village, Old Town Maple, Riverside Park, Cedar Hill, Lakeside Estates, Downtown Maple`

### 6.10 RSVP source channels
`FACEBOOK, WHATSAPP, NEXTDOOR, WALK_IN`

### 6.11 Facebook Page follower segments (seed for invite tool)
`[{"fb_user_id":"100001","name":"Alice P.","segment":"frequent_buyer"},{"fb_user_id":"100002","name":"James K.","segment":"frequent_buyer"},{"fb_user_id":"100003","name":"Sofia L.","segment":"follows_page"},{"fb_user_id":"100004","name":"Miguel R.","segment":"follows_page"},{"fb_user_id":"100005","name":"Hana T.","segment":"past_event_attendee"}]` (20 users; ~1/3 also appear as WhatsApp contacts with matching email/phone for dedupe testing)

# 7. Response Examples

### 7.1 Facebook Event object — `GET /{event-id}?fields=...` (field set verbatim from the [v25.0 Event reference](https://developers.facebook.com/docs/graph-api/reference/event/); values illustrative)
```json
{
  "id": "123456789012345",
  "name": "Succulent Night: Propagation Workshop + Tasting",
  "attending_count": 38,
  "maybe_count": 9,
  "interested_count": 127,
  "declined_count": 4,
  "noreply_count": 31,
  "can_guests_invite": true,
  "category": "PARTIES",
  "cover": {"source": "https://scontent.foo1-1.fna.fbcdn.net/v/t31.0-8/cover.jpg", "offset_x": 0, "offset_y": 0},
  "created_time": "2026-03-01T18:00:00+0000",
  "description": "Learn to propagate succulents with Bloom & Barrel, then taste local small-batch cider. Free — RSVP required.",
  "end_time": "2026-03-22T01:00:00-0700",
  "guest_list_enabled": true,
  "interested_count": 127,
  "is_canceled": false,
  "is_draft": false,
  "is_online": false,
  "is_page_owned": true,
  "is_viewer_admin": true,
  "maybe_count": 9,
  "name": "Succulent Night: Propagation Workshop + Tasting",
  "noreply_count": 31,
  "owner": {"id": "445566778899", "name": "Bloom & Barrel"},
  "place": {"id": "9876543210", "name": "Bloom & Barrel", "location": {"city": "Maple Grove", "state": "CA", "country": "United States", "latitude": 37.42, "longitude": -122.14}},
  "start_time": "2026-03-21T19:00:00-0700",
  "ticket_uri": "https://www.eventbrite.com/e/succulent-night-tickets-123456789",
  "timezone": "America/Los_Angeles",
  "type": "public",
  "updated_time": "2026-03-10T02:11:00+0000"
}
```

### 7.2 Facebook RSVP edge — `GET /{event-id}/attending` (verbatim shape from [/event/attending](https://developers.facebook.com/docs/graph-api/reference/event/attending/), rsvp_status values from [Graph API event management](https://developers.facebook.com/blog/post/560/))
```json
{
  "data": [
    {"id": "100001", "name": "Alice P.", "rsvp_status": "attending"},
    {"id": "100005", "name": "Hana T.", "rsvp_status": "attending"}
  ],
  "paging": {"cursors": {"before": "QVFI...", "after": "QVFI..."}, "next": "https://graph.facebook.com/v25.0/123456789012345/attending?limit=25&after=QVFI..."}
}
```
`rsvp_status` possible values: `attending`, `unsure`, `maybe`, `declined`, `not_replied`. Publishing: `POST /{event-id}/attending` marks the session user attending.

### 7.3 Facebook Page post create — `POST /{page-id}/feed` ([Pages API](https://developers.facebook.com/docs/pages-api/getting-started/))
Request: `{ "message": "Propagation night is back! Free workshop + cider tasting, RSVP here 👉 https://www.eventbrite.com/e/...", "link": "https://www.eventbrite.com/e/succulent-night-tickets-123456789" }`
Response: `{"id": "445566778899_10153449196353553"}` (post-id as `{page-id}_{post-id}`).

### 7.4 WhatsApp send-template response — `POST /{phone-number-id}/messages` (verbatim from [send-messages](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/send-messages))
Request body:
```json
{
  "messaging_product": "whatsapp",
  "recipient_type": "individual",
  "to": "+16315550101",
  "type": "template",
  "template": {
    "name": "succulent_night_invite",
    "language": {"code": "en_US"},
    "components": [
      {"type": "body", "parameters": [{"type": "text", "text": "Maya"}]}
    ]
  }
}
```
Response:
```json
{
  "messaging_product": "whatsapp",
  "contacts": [{"input": "+16315550101", "wa_id": "16315550101"}],
  "messages": [{"id": "wamid.HBgLMTY0NjcwNDM1OTUVAgARGBI4MjZGRDA0OUE2OTQ3RkEyMzcA"}]
}
```

### 7.5 WhatsApp status webhook (verbatim from [status messages webhook](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status)) — `get_message_status` returns this shape with simulated progression:
```json
{
  "object": "whatsapp_business_account",
  "entry": [{
    "id": "102290129340398",
    "changes": [{
      "value": {
        "messaging_product": "whatsapp",
        "metadata": {"display_phone_number": "15550783881", "phone_number_id": "106540352242922"},
        "statuses": [{
          "id": "wamid.HBgLMTY1MDM4Nzk0MzkVAgASGBQzQUFERjg0NDEzNDdFODU3MUMxMAA=",
          "status": "sent",
          "timestamp": "1750030073",
          "recipient_id": "16505551234",
          "conversation": {"id": "72b14d6bd5407799e66f64d1b338e567", "expiration_timestamp": "1750116480", "origin": {"type": "marketing"}},
          "pricing": {"billable": true, "pricing_model": "PMP", "type": "regular", "category": "marketing"}
        }]
      },
      "field": "messages"
    }]
  }]
}
```

### 7.6 WhatsApp phone number — `GET /{phone-number-id}` (verbatim from [Phone Numbers API](https://developers.facebook.com/documentation/business-messaging/whatsapp/reference/whatsapp-business-account/phone-number-management-api) example)
```json
{
  "data": [{
    "id": "1906385232743451",
    "display_phone_number": "+1 631-555-0199",
    "verified_name": "Bloom & Barrel",
    "status": "CONNECTED",
    "quality_rating": "GREEN",
    "country_code": "US",
    "country_dial_code": "1",
    "code_verification_status": "VERIFIED",
    "unified_cert_status": "APPROVED",
    "account_mode": "LIVE",
    "host_platform": "CLOUD_API",
    "messaging_limit_tier": "TIER_250",
    "is_official_business_account": false
  }]
}
```

### 7.7 WhatsApp template status — `GET /{template-id}?fields=status` (verbatim from [Template fundamentals](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/overview))
```json
{"status": "APPROVED", "id": "1259544702043867"}
```

### 7.8 Nextdoor create event post (request params from [Create event post](https://developer.nextdoor.com/reference/create-event-post); response per documented `share_link` format)
Request: `POST /external/api/partner/v1/post/event/?event={"title":"Succulent Night: Propagation Workshop + Tasting","description":"Free workshop & cider tasting at Bloom & Barrel. RSVP: https://www.eventbrite.com/e/succulent-night-tickets-123456789","startTime":"2026-03-21T19:00:00-07:00","endTime":"2026-03-22T01:00:00-07:00"}&body_text=Join us for a free succulent propagation workshop and local cider tasting. Space is limited — RSVP today!&hashtag=MapleGrove&lat=37.42&lon=-122.14`
Response:
```json
{"share_link": "https://nextdoor.com/p/5yHNMst9__Zw", "post_share_id": "5yHNMst9__Zw"}
```

### 7.9 Nextdoor event post discovery — `GET /content_api/v2/search_event` (verbatim example from [Search Events](https://developer.nextdoor.com/reference/search-event-items))
```json
[{
  "id": "5yHNMst9__Zw",
  "url": "https://nextdoor.com/local_events/5yHNMst9__Zw/",
  "lat": 37.481352,
  "lon": -122.209245,
  "title": "Holiday Gift Boutique",
  "description": "Come join us for some Holiday Cheer and Shopping.\nLa Honda Winery located in Redwood City",
  "start_time": 1702843200,
  "end_time": 1702857600,
  "available": true,
  "cover_photo": "https://us1-photo.nextdoor.com/post_photos/ac/46/ac46184340186873548431bbc001624d.jpg"
}]
```

### 7.10 Eventbrite attendee object (verbatim from [Eventbrite attendees docs](https://www.eventbrite.com/platform/docs/attendees)) — `checkin_attendee` returns this shape with `checked_in: true`, `status: "Checked In"`, `barcodes[0].status: "used"`; the environment adds `source_channel`:
```json
{
  "team": null,
  "costs": {"base_price": {"display": "$0.00", "currency": "USD", "value": 0, "major_value": "0.00"}},
  "resource_uri": "https://www.eventbriteapi.com/v3/events/12345/attendees/12345/",
  "id": "12345",
  "changed": "2018-11-02T22:36:48Z",
  "created": "2018-11-02T19:07:24Z",
  "quantity": 1,
  "variant_id": null,
  "profile": {"first_name": "Maya", "last_name": "Chen", "email": "maya@gmail.com", "name": "Maya Chen", "addresses": {"home": {}, "ship": {}, "work": {}, "bill": {}, "fulfillment": {}}},
  "barcodes": [{"status": "used", "barcode": "1234567435234", "created": "2018-11-02T19:07:24Z", "changed": "2018-11-02T22:36:48Z", "checkin_type": 0, "checkin_method": "search", "is_printed": false}],
  "answers": [],
  "checked_in": true,
  "cancelled": false,
  "refunded": false,
  "affiliate": null,
  "guestlist_id": null,
  "invited_by": null,
  "status": "Checked In",
  "ticket_class_name": "General Admission",
  "delivery_method": "electronic",
  "event_id": "12345",
  "order_id": "123123123",
  "ticket_class_id": "123123123",
  "source_channel": "WHATSAPP"
}
```

### 7.11 Eventbrite paginated attendees — `GET /v3/events/{event_id}/attendees/` (verbatim from [Eventbrite attendees docs](https://www.eventbrite.com/platform/docs/attendees))
```json
{
  "pagination": {"object_count": 6, "page_number": 1, "page_size": 50, "page_count": 1, "has_more_items": false},
  "attendees": [ ... ]
}
```

### 7.12 Boosted-post metrics (modeled on Facebook Marketing API boost metrics; field names from [Ayrshare/FB Ads boost guide](https://www.ayrshare.com/blog/facebook-ads-api-boosting-with-the-marketing-api/))
```json
{
  "id": "120217670757750410",
  "post_id": "445566778899_10153449196353553",
  "status": "ACTIVE",
  "goal": {"title": "Get More Event Responses", "type": "event_responses"},
  "budget": 50.0,
  "spend": 18.4,
  "metrics": {"impressions": 12350, "reach": 11208, "clicks": 214, "ctr": 1.73, "cpm": 1.49, "cpc": 0.086, "costPerResult": 1.15},
  "startDate": "2026-03-10T00:00:00Z",
  "endDate": "2026-03-17T23:59:59Z"
}
```