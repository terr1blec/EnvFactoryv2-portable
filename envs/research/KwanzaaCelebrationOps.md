# Kwanzaa Celebration Ops — Burbank Community Kwanzaa, Dec 27

## 1. Direction

An **event-operations environment** for planning a single real-world-style event — the *Burbank Community Kwanzaa Celebration* on **Sunday, December 27, 2026** (Kwanzaa Day 2 = **Kujichagulia**). It fills the gap left by ticketing-only environments by covering the full operational stack of a community event: the public event & ticketing core (Eventbrite v3 shapes), the candle-lighting program (Official Kwanzaa Website tradition), performer bookings (Bandsintown artist/event shapes), a vendor marketplace (Open Food Network enterprise/order-cycle shapes), municipal venue permits (City of Burbank special-event process), and a volunteer roster (VolunteerMatch Open Network connection model).

## 2. Overview

The environment is a REST API (`https://api.burbank-kwanzaa.org/v1`) that an event coordinator uses to plan one community Kwanzaa celebration. Its backbone reproduces the **Eventbrite v3** resource model — `Event`, `Venue`, `Organizer`, `TicketClass`, and ticket-availability — because Eventbrite is the real platform used to create, publish, and ticket such an event ([Eventbrite Platform Docs](https://www.eventbrite.com/platform/docs/introduction)). Around that backbone sit five operational workstreams, each reproducing a real source's data shapes:

- **Program/agenda** — a `candle_lighting` segment grounded in the *Official Kwanzaa Website*'s Candle Lighting section (mishumaa saba, kinara positions, lighting order) ([officialkwanzaawebsite.org/the-celebration.html](https://www.officialkwanzaawebsite.org/the-celebration.html)), plus performance segments (jazz trio, spoken word).
- **Performers** — artists and their performance events shaped exactly like the **Bandsintown v3 Public API** `ArtistData`/`EventData`/`VenueData`/`OfferData` models ([Bandsintown API Documentation PDF](https://cdn2.f-cdn.com/files/download/150465638/Bandsintown%20API%20Documentation.pdf)), with booking status modeled on Eventbrite's event lifecycle.
- **Vendors** — a marketplace of vendor enterprises shaped like **Open Food Network** enterprises, E2E permissions, and order cycles (the marketplace is an order cycle the community org coordinates; vendors are granted "permission to add to order cycle") ([OFN User Guide – API / Enterprise Permissions](https://guide.openfoodnetwork.org/basic-features/api), [OFN E2E permissions](https://github.com/openfoodfoundation/ofn-UserGuide/blob/master/basic-features/enterprise-profile/enterprise-to-enterprise-permissions-e2es.md)).
- **Permits** — the **City of Burbank** Special Event Process: the free Special Event Intake Form (due 90 days prior, emailed to `econdev@burbankca.gov`), park/facility reservation permits (3 months ahead max, 2 weeks/10 business days min, 4-hour/2-hour blocks, permit required for 25+ people per BMC 3-3-801), and insurance requirements ([City of Burbank Special Event Process](https://econdevburbank.com/choose-burbank/specialevents/), [Burbank Park Permits](https://www.burbankca.gov/web/parks-recreation/park-permits)).
- **Volunteers** — opportunities and sign-up connections shaped like the **VolunteerMatch Open Network API v3** (GraphQL `createConnection`), with attendee-style check-in ([vm-contrib/graphql README](https://github.com/volunteermatch/vm-contrib/tree/master/graphql), [VolunteerMatch best practices wiki](https://impactonline.atlassian.net/wiki/spaces/VONA/pages/1573781549)).

Everything in the environment (one Event, one Venue, one Marketplace order cycle, one volunteer opportunity) is fixed to the Burbank celebration; the tools mutate and read those resources.

## 3. Entities

### 3.1 Event — *source: Eventbrite v3 Event object* ([Eventbrite docs](https://www.eventbrite.com/platform/docs/events); verbatim field names from a real `GET /events/{id}/` response)

The Kwanzaa celebration itself: **"Burbank Community Kwanzaa Celebration"**, Dec 27, 2026, 3:00–8:00 PM America/Los_Angeles.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | auto | Event ID. |
| `name` | object `{html, text}` | `html` required | Event title. |
| `description` | object `{html, text}` | optional | Long description. |
| `url` | string(uri) | auto | Public event URL. |
| `start` | object `{timezone, local, utc}` | `timezone` = `America/Los_Angeles` | Start; must be future on create. |
| `end` | object `{timezone, local, utc}` | after `start` | End. |
| `created` / `changed` | string(datetime) | auto | Timestamps. |
| `capacity` | integer | default null | Max tickets; e.g. 250. |
| `capacity_is_custom` | boolean | default false | |
| `status` | enum `draft\|live\|started\|ended\|canceled` | default `draft` | Lifecycle (see State & Rules). |
| `currency` | string ISO 4217 | `USD` | Required on create. |
| `listed` | boolean | true | |
| `shareable` | boolean | true | |
| `online_event` | boolean | false | |
| `tx_time_limit` | integer | 480 | |
| `hide_start_date` / `hide_end_date` | boolean | false | |
| `locale` | string | `en_US` | |
| `is_locked` | boolean | false | |
| `privacy_setting` | string | `unlocked` | |
| `is_series` / `is_series_parent` | boolean | false | |
| `is_reserved_seating` | boolean | false | |
| `source` | string | `create_2.0` | |
| `is_free` | boolean | true for this event | |
| `version` | string | `3.0.0` | |
| `logo_id` | string | optional | |
| `organizer_id` | string | FK → Organizer | |
| `venue_id` | string | FK → Venue | |
| `category_id` | string | optional | e.g. `103` = Music. |
| `subcategory_id` | string | optional | |
| `format_id` | string | optional | e.g. `1` = Concert. |
| `resource_uri` | string(uri) | auto | `https://www.eventbriteapi.com/v3/events/{id}/` |

### 3.2 Venue — *source: Eventbrite v3 Venue object + City of Burbank Parks & Recreation facilities* ([Eventbrite venue expansion](https://www.eventbrite.com/platform/docs/events); [Burbank park permits](https://www.burbankca.gov/web/parks-recreation/park-permits))

The venue is **McCambridge Recreation Center / McCambridge Park, 1515 N. Glenoaks Boulevard, Burbank, CA 91504** (a real City of Burbank reservable facility).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | auto | Venue ID. |
| `name` | string | required | e.g. `McCambridge Recreation Center`. |
| `age_restriction` | enum | `AGE_RESTRICTION_ALL_AGES` | |
| `capacity` | integer | required | e.g. 200. |
| `address.address_1` | string | required | `1515 N. Glenoaks Boulevard`. |
| `address.address_2` | string | optional | |
| `address.city` | string | `Burbank` | |
| `address.region` | string | `CA` | |
| `address.postal_code` | string | `91504` | |
| `address.country` | string | `US` | |
| `address.latitude` / `address.longitude` | number | deprecated in source but present | 34.1932 / -118.3207. |
| `address.localized_address_display` | string | auto | |
| `address.localized_area_display` | string | auto | |
| `address.localized_multi_line_address_display` | string[] | auto | |
| `resource_uri` | string(uri) | auto | |
| `reservation_window_days_max` | integer | 90 | City rule: book no earlier than 3 months ahead. |
| `reservation_window_days_min` | integer | 10 | City rule: no later than 2 weeks/10 business days before. |
| `permit_block_hours` | integer | 4 (park) / 2 (facility) | City rule. |
| `insurance_required` | boolean | true | General liability required. |

### 3.3 Organizer — *source: Eventbrite v3 Organizer object* ([Automattic/eventbrite-api README](https://github.com/Automattic/eventbrite-api/blob/master/README.md))

| Field | Type | Description |
|---|---|---|
| `id` | string | Organizer ID. |
| `name` | string | e.g. `Burbank Community Kwanzaa Committee`. |
| `description` | string | |
| `logo` | object | |
| `url` | string | |
| `num_past_events` | integer | |
| `num_future_events` | integer | |
| `resource_uri` | string(uri) | |

### 3.4 TicketClass — *source: Eventbrite v3 Ticket Class* ([Eventbrite docs, `expand=ticket_classes` verbatim](https://www.eventbrite.com/platform/docs/events))

| Field | Type | Description |
|---|---|---|
| `resource_uri` | string(uri) | |
| `variant_id` | string\|null | |
| `name` | string | e.g. `General Admission (Free)`. |
| `description` | string\|null | |
| `donation` | boolean | |
| `free` | boolean | |
| `minimum_quantity` | integer | |
| `maximum_quantity` | integer\|null | |
| `maximum_quantity_per_order` | integer | 10 |
| `maximum_quantity_per_order_without_pending` | integer\|null | |
| `on_sale_status` | enum `AVAILABLE` | |
| `quantity_total` | integer | e.g. 250 |
| `quantity_sold` | integer | 0..quantity_total |
| `sales_start` | string(datetime) | |
| `sales_end` | string(datetime) | |
| `hidden` | boolean | |
| `include_fee` / `split_fee` / `hide_description` / `auto_hide` | boolean | |
| `variants` | array | |
| `has_pdf_ticket` | boolean | |
| `sales_channels` | string[] | `["online","atd"]` |
| `delivery_methods` | string[] | `["electronic"]` |
| `event_id` | string | |
| `id` | string | |

### 3.5 AgendaItem — *program segment; grounded in the Kwanzaa candle-lighting ceremony + Eventbrite `datetime-tz`*

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | auto | |
| `event_id` | string | FK → Event | |
| `title` | string | required | e.g. `Candle Lighting Ceremony — Kujichagulia`. |
| `segment_type` | enum `candle_lighting\|performance\|marketplace\|workshop\|community_meal\|announcement` | required | |
| `start` / `end` | object `{timezone, local, utc}` | within event start/end; `end` > `start` | Eventbrite `datetime-tz` shape. |
| `candle_principle` | string\|null | required iff `segment_type=candle_lighting` | The day's Nguzo Saba, e.g. `kujichagulia`. |
| `candles_lit` | string[] | computed for candle_lighting | Candle ids lit this day (see Reference Data). |
| `performer_id` | string\|null | required iff segment is a performance | FK → Performer. |
| `note` | string | optional | e.g. reading/script reference. |
| `sort_order` | integer | by `start` | |

### 3.6 Performer — *source: Bandsintown `ArtistData`* ([Bandsintown API Documentation](https://cdn2.f-cdn.com/files/download/150465638/Bandsintown%20API%20Documentation.pdf))

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | integer | auto | |
| `name` | string | required | |
| `url` | string(uri) | required | Bandsintown page. |
| `image_url` | string(uri) | required | |
| `thumb_url` | string(uri) | required | |
| `facebook_page_url` | string(uri) | required | |
| `mbid` | string | required | MusicBrainz ID. |
| `tracker_count` | integer | required | |
| `upcoming_event_count` | integer | required | |

### 3.7 PerformanceBooking — *source: Bandsintown `EventData` + Eventbrite event statuses*

A booked performance (jazz trio set / spoken-word set) is a Bandsintown-style event record with a booking status from the Eventbrite lifecycle.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | auto | e.g. `13722599`-style. |
| `artist_id` | string | FK → Performer.id | |
| `url` | string(uri) | | |
| `on_sale_datetime` | string(datetime) | | |
| `datetime` | string(datetime) | within event window | |
| `description` | string | | |
| `venue` | object `{name, latitude, longitude, city, region, country}` | | Bandsintown `VenueData`. |
| `offers` | array of `{type, url, status}` | `status` e.g. `available` | Bandsintown `OfferData`. Empty when no tickets. |
| `lineup` | string[] | required | e.g. `["Billy Childs Trio"]`. |
| `fee` | number(USD) | required | Contracted fee. |
| `booking_status` | enum `draft\|live\|started\|ended\|canceled` | default `draft` | Eventbrite lifecycle. |

### 3.8 VendorEnterprise — *source: Open Food Network enterprise* ([OFN user guide – package/profile types](https://guide.openfoodnetwork.org/basic-features/enterprise-profile/package-types), [OFN API](https://guide.openfoodnetwork.org/basic-features/api))

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | integer | auto | |
| `name` | string | required | |
| `description` | string | | |
| `owner_email` | string(email) | required | Primary user/owner. |
| `contact` | string | | |
| `address` | string | | |
| `longitude` / `latitude` | number | | |
| `package` | enum `producer\|hub` | required | Producer sells own goods; hub retails others'. |
| `visible` | boolean | false until approved | |

### 3.9 VendorContract — *source: Open Food Network enterprise-to-enterprise permission + order cycle membership* ([OFN E2E permissions](https://github.com/openfoodfoundation/ofn-UserGuide/blob/master/basic-features/enterprise-profile/enterprise-to-enterprise-permissions-e2es.md), [OFN order cycles](https://guide.openfoodnetwork.org/basic-features/shopfront/order-cycle/order-cycles-for-hubs))

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | auto | |
| `vendor_id` | integer | FK → VendorEnterprise | |
| `marketplace_id` | integer | FK → the coordinating hub enterprise | |
| `permission` | enum `add_to_order_cycle\|manage_products\|edit_profile\|add_to_inventory` | required | The 4 real OFN E2E permissions. |
| `granted_at` | string(datetime) | auto on approval | |
| `order_cycle_id` | integer\|null | set when scheduled | |
| `booth` | string | optional | Booth/space label, e.g. `B-07`. |
| `fee` | number(USD) | required | Booth fee. |
| `status` | enum `submitted\|approved\|scheduled\|active\|closed\|denied` | default `submitted` | Contract lifecycle (see State & Rules). |

### 3.10 OrderCycle (the Vendor Marketplace) — *source: Open Food Network order cycle* ([OFN order cycles](https://guide.openfoodnetwork.org/basic-features/shopfront/order-cycle/order-cycles-for-hubs); verbatim webhook payload in §7)

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | integer | auto | |
| `name` | string | required | e.g. `Kwanzaa Marketplace 2026`. |
| `coordinator_enterprise_id` | integer | FK; immutable after creation | The hub running it. |
| `open_at` | string(datetime) | < `close_at` | Marketplace opens. |
| `close_at` | string(datetime) | > `open_at` | Marketplace closes. |
| `incoming` | array `{enterprise_id, products[]}` | only enterprises with `add_to_order_cycle` permission | Suppliers. |
| `outgoing` | array | | Distributors. |
| `enterprise_fees` | array | | Coordinator/producer/distributor fees. |
| `tags` | string[] | | |
| `status` | enum `upcoming\|open\|closed` | derived from open/close | |

### 3.11 Permit — *source: City of Burbank Special Event Process* ([econdevburbank.com/choose-burbank/specialevents](https://econdevburbank.com/choose-burbank/specialevents/), [Burbank park permits](https://www.burbankca.gov/web/parks-recreation/park-permits), [Special Event Process form](https://www.burbankca.gov/documents/d/guest/20240320-special-event-process-form-001))

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | auto | e.g. `SE-2026-0142`. |
| `event_id` | string | FK → Event | |
| `permit_type` | enum `special_event_intake\|park_facility\|street_use\|fire_safety` | required | |
| `status` | enum `submitted\|under_review\|approved\|issued\|denied\|expired` | default `submitted` | |
| `submitted_at` | string(datetime) | auto | |
| `decision_at` | string(datetime)\|null | | |
| `size_class` | enum `small\|medium\|large` | Small 1–100 / Medium 101–500 / Large 501+ | From the City's event checklist. |
| `expected_attendees` | integer | required | |
| `layout_submitted` | boolean | false | Event layout required. |
| `traffic_plan_required` | boolean | false | If closing streets/sidewalks. |
| `fee` | number(USD) | per Burbank Fee Resolution | Intake is free; department permits have fees. |
| `fee_paid` | boolean | false | Check/credit card in person; no phone payments. |
| `insurance_required` | boolean | true | General liability; $1M aggregate for Public Works permits. |
| `valid_from` / `valid_to` | string(datetime)\|null | | Permit validity. |
| `notes` | string | | e.g. fire department inspection needed. |

### 3.12 VolunteerOpportunity — *source: VolunteerMatch Open Network* ([vm-contrib/graphql](https://github.com/volunteermatch/vm-contrib/tree/master/graphql), [VolunteerMatch best practices](https://impactonline.atlassian.net/wiki/spaces/VONA/pages/1573781549))

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | auto | |
| `title` | string | required | e.g. `Kwanzaa Celebration Volunteers – Burbank`. |
| `description` | string | | |
| `organization` | object | | |
| `location` | string | `1515 N. Glenoaks Blvd, Burbank` | |
| `volunteers_needed` | integer | required | e.g. 30. |
| `start_datetime` / `end_datetime` | string(datetime) | | |
| `deadline` | string(datetime) | | Sign-up deadline. |
| `status` | string | | |

### 3.13 VolunteerConnection — *source: VolunteerMatch `createConnection` + Eventbrite attendee check-in* ([VolunteerMatch best practices](https://impactonline.atlassian.net/wiki/spaces/VONA/pages/1573781549), [Eventbrite intro](https://www.eventbrite.com/platform/docs/introduction))

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | auto | |
| `volunteer_id` | string | required; volunteer must be a VM member | |
| `opportunity_id` | string | FK → VolunteerOpportunity | |
| `role` | string | optional | e.g. `Check-In Desk`. |
| `status` | enum `pending\|approved\|declined` | default `pending` | Set via nonprofit approval. |
| `created_at` | string(datetime) | auto | |
| `decided_at` | string(datetime)\|null | | |
| `checked_in` | boolean | false | Eventbrite-style attendee check-in. |

## 4. Tools

All tools are called against the environment; parameters mirror the cited APIs. Errors use HTTP-style codes: `400` bad params, `401` bad auth, `403` not permitted, `404` not found, `409` state conflict (e.g., publish without ticket class).

### Core event (Eventbrite v3 shapes)

| Tool | Params | Behavior / Return | Errors |
|---|---|---|---|
| `create_event` | `organization_id`, `name.html`, `description.html`, `start.timezone`, `start.utc`, `end.timezone`, `end.utc`, `currency`, `venue_id`, `organizer_id`, `category_id`, `format_id`, `capacity`, `online_event` | `POST /organizations/{id}/events/` creates a **draft** Event. Returns Event object; `id` is the new ID. | 400 unknown param, 401, 403, 404 |
| `get_event` | `event_id`, `expand[]` (`venue`, `organizer`, `category`, `ticket_classes`, `ticket_availability`) | `GET /events/{id}/`. Returns Event with requested expansions inline. | 404 |
| `list_events` | `organization_id`, `status` (`draft\|live\|started\|ended\|canceled`), `time_filter` (`past\|current_future\|all`), `page` | `GET /organizations/{id}/events/`. Returns `{events[], pagination}`. | 400 |
| `update_event` | `event_id`, event fields | `POST /events/{id}/`. Returns updated Event. | 400 |
| `publish_event` | `event_id` | `POST /events/{id}/publish/`. Fails **if the event has no ticket classes** (error names the missing `event.tickets.N.name`). Sets status `live`. | 409 |
| `cancel_event` | `event_id` | `POST /events/{id}/cancel/`. Status → `canceled`. | 409 |
| `create_ticket_class` | `event_id`, `name`, `free`, `donation`, `quantity_total`, `sales_start`, `sales_end`, `maximum_quantity_per_order` | `POST /events/{id}/ticket_classes/`. Returns TicketClass (`on_sale_status` `AVAILABLE`). | 400 |
| `list_ticket_classes` | `event_id` | `GET /events/{id}/ticket_classes/`. Returns TicketClass[]. | 404 |
| `get_ticket_availability` | `event_id` | Event expansion `ticket_availability`. Returns availability object (see §7). | 404 |
| `create_venue` | `name`, `capacity`, `age_restriction`, `address.*` | `POST /venues/`. Returns Venue. | 400 |
| `list_venues` | — | Returns seeded City of Burbank venues. | — |

### Program / candle-lighting agenda (Kwanzaa tradition)

| Tool | Params | Behavior / Return | Errors |
|---|---|---|---|
| `add_agenda_item` | `event_id`, `title`, `segment_type`, `start`, `end`, `candle_principle`, `performer_id`, `note` | Validates temporal rules (inside event window, `end>start`) and candle rules; appends item. Returns AgendaItem. | 400 (bad candle principle/segment), 409 (time conflict) |
| `list_agenda` | `event_id` | Returns AgendaItems ordered by `start`. | 404 |
| `update_agenda_item` | `agenda_item_id`, fields | Revalidates rules; returns updated item. | 400, 404 |
| `get_candle_lighting_plan` | `event_id`, `date` (default event date) | Returns the day's candle-lighting plan: for Dec 27 (Day 2), the candles to light (`black-umoja`, `red-1-kujichagulia`) and the ceremony item. | — |

### Performers (Bandsintown v3)

| Tool | Params | Behavior / Return | Errors |
|---|---|---|---|
| `search_artist` | `artist_name`, `app_id` | `GET /artists/{name}/?app_id=` → `ArtistData` (real lookup for the jazz trio / spoken-word artist). | 404 |
| `get_artist_events` | `artist_name`, `app_id`, `date` (`upcoming\|past\|all` or range `YYYY-MM-DD,YYYY-MM-DD`) | `GET /artists/{name}/events` → `EventData[]`. | 400 |
| `book_performer` | `artist_id`, `datetime`, `venue`, `lineup`, `fee`, `description` | Creates PerformanceBooking in `draft`. Returns booking with `offers` (status `available`) and `booking_status=draft`. | 400 |
| `update_booking_status` | `booking_id`, `status` (`draft\|live\|started\|ended\|canceled`) | Transitions booking lifecycle (see rules). Returns booking. | 409 |

### Vendor marketplace (Open Food Network)

| Tool | Params | Behavior / Return | Errors |
|---|---|---|---|
| `create_vendor_enterprise` | `name`, `description`, `owner_email`, `contact`, `address`, `longitude`, `latitude`, `package` | Auth by `X-Spree-Token`. Creates VendorEnterprise (`visible=false`). | 400, 401 |
| `grant_vendor_permission` | `vendor_id`, `permission` | Creates/updates VendorContract (status → `approved` on grant) — the OFN "permission to add to order cycle" workflow. Returns contract. | 404 |
| `create_order_cycle` | `name`, `coordinator_enterprise_id`, `open_at`, `close_at`, `tags` | Creates the marketplace OrderCycle (`status=upcoming`). Coordinator immutable after creation. | 400 |
| `add_vendor_to_order_cycle` | `vendor_id`, `order_cycle_id` | Requires the vendor to hold `add_to_order_cycle` permission; adds enterprise to `incoming` and sets contract `status=scheduled` with `order_cycle_id`. | 403 (no permission) |
| `open_order_cycle` / `close_order_cycle` | `order_cycle_id` | Flips `status` `upcoming→open`/`open→closed`; also flips all `scheduled` contracts to `active`/`closed`. | 409 |
| `list_vendors` | `status` filter | Returns VendorEnterprises + contracts. | — |

### Permits (City of Burbank)

| Tool | Params | Behavior / Return | Errors |
|---|---|---|---|
| `submit_special_event_intake` | `event_id`, `expected_attendees`, `layout_submitted`, `traffic_plan_required`, `contact_email` | Creates `special_event_intake` Permit; enforces 90-day deadline; no fee. Returns Permit (`submitted`). | 409 (less than 90 days before event) |
| `apply_park_permit` | `event_id`, `venue_id`, `start`, `end`, `group_size`, `insurance_proof` | Creates `park_facility` Permit; enforces reservation window (≤3 months ahead, ≥10 business days before) and block length (4h park / 2h facility); permit required if group ≥25 or hired services (BMC 3-3-801). | 409 (window/block violated) |
| `list_permits` | `event_id`, `permit_type`, `status` | Returns Permit[]. | 404 |
| `pay_permit_fee` | `permit_id`, `method` (`check\|credit_in_person`) | Marks `fee_paid=true` (over-the-phone payments not accepted). Returns Permit. | 400 |

### Volunteers (VolunteerMatch Open Network)

| Tool | Params | Behavior / Return | Errors |
|---|---|---|---|
| `create_volunteer_opportunity` | `title`, `description`, `volunteers_needed`, `location`, `start_datetime`, `end_datetime`, `deadline` | Creates VolunteerOpportunity. | 400 |
| `create_connection` | `volunteer_id`, `opportunity_id`, `role`, `comments` | VolunteerMatch `createConnection` mutation: records the sign-up; connection `status=pending`. Volunteer must be a member record. | 400 (over capacity), 404 |
| `approve_connection` | `connection_id`, `approved` (bool) | Nonprofit review → `approved` or `declined`; sets `decided_at`. | 404, 409 (already decided) |
| `list_roster` | `opportunity_id`, `status`, `checked_in` | Returns connections (the volunteer roster) with check-in flags. | — |
| `check_in_volunteer` | `connection_id` | Sets `checked_in=true` (Eventbrite attendee check-in concept). | 404, 409 (not approved) |

## 5. State & Rules

1. **Event lifecycle (Eventbrite):** `draft → live → started → ended`, plus `canceled` from `draft`/`live`. `publish_event` requires **at least one ticket class** — otherwise it fails with the Eventbrite argument error naming `event.tickets.N.name` ([Eventbrite API group thread](https://groups.google.com/g/eventbrite-api/c/6_GpiaFBIsQ); [create-events doc](https://www.eventbrite.com/platform/docs/create-events)). Created events start `draft`; `status` shifts to `started`/`ended` at `start`/`end` UTC.
2. **Ticket sales rule:** `quantity_sold` never exceeds `quantity_total`; `on_sale_status` is `AVAILABLE` while `quantity_sold < quantity_total` and now is within `[sales_start, sales_end]` (Eventbrite ticket class fields).
3. **Candle-lighting rule (Official Kwanzaa Website):** the kinara holds the mishumaa saba — one black candle (center, principle **Umoja**), three red candles (left of black: **Kujichagulia**, **Ujamaa**, **Kuumba**), three green candles (right of black: **Ujima**, **Nia**, **Imani**). "The black candle is lit first on the first day… the remaining candles are lit afterwards from left to right on the following days." The black candle is lit **every** night. On **Dec 27 (Day 2)** exactly two candles are lit: black + far-left red (Kujichagulia, the day's principle). A `candle_lighting` agenda item must set `candle_principle` to a principle valid for the event date and `candles_lit` is computed from the plan table ([officialkwanzaawebsite.org/the-celebration.html](https://www.officialkwanzaawebsite.org/the-celebration.html); lighting order cross-checked in [LoveToKnow](https://www.lovetoknow.com/celebrations/special-occasions/kwanzaa-candles)). The holiday runs **Dec 26–Jan 1**; the Karamu feast belongs to Dec 31, so Dec 27 food segments are "community dinner", never "Karamu" ([HISTORY.com](https://www.history.com/articles/kwanzaa-history)).
4. **Agenda temporal rules:** every agenda item's `[start, end]` must fall within the event's `[start, end]`; `end > start`; items are listed by `start`. Performance segments require `performer_id`.
5. **Booking lifecycle:** `draft → live → started → ended` (+ `canceled`); a booking can only be set `live` if its `datetime` is in the future and it has at least one offer. The offer status is Bandsintown's `available` ([Bandsintown API doc](https://cdn2.f-cdn.com/files/download/150465638/Bandsintown%20API%20Documentation.pdf)).
6. **Vendor contract lifecycle:** `submitted → approved (permission granted) → scheduled (added to order cycle) → active (order cycle open) → closed (order cycle closed)`, with `denied` from `submitted`. A vendor's products can appear on the marketplace **only after** `add_to_order_cycle` permission is granted (OFN rule: "the supplying enterprise must have granted the coordinating hub permission to add their products to an order cycle"). The order cycle coordinator is fixed once created; `open_at < close_at` ([OFN E2E permissions](https://github.com/openfoodfoundation/ofn-UserGuide/blob/master/basic-features/enterprise-profile/enterprise-to-enterprise-permissions-e2es.md), [OFN order cycles](https://guide.openfoodnetwork.org/basic-features/shopfront/order-cycle/order-cycles-for-hubs)).
7. **Permit temporal rules (City of Burbank):** the Special Event Intake Form must be submitted **≥ 90 days before** the event and is **free**; completed application + event layout emailed to `econdev@burbankca.gov`. Park/facility reservations may be made **no earlier than 3 months** before and **no later than 2 weeks (10 business days)** before; permits are issued for **4-hour (park)** or **2-hour (facility)** blocks. A permit is required for **any group of 25+ or hired outside services** (BMC 3-3-801). **General liability insurance** is required (city requires Additional Insured; Public Works permits need $1M aggregate). Permit fees come due once the application is reviewed and deemed complete; payment by check mail or check/credit in person — **no phone payments** ([econdevburbank.com/choose-burbank/specialevents/](https://econdevburbank.com/choose-burbank/specialevents/), [Burbank park permits](https://www.burbankca.gov/web/parks-recreation/park-permits), [Special Event Process form](https://www.burbankca.gov/documents/d/guest/20240320-special-event-process-form-001)).
8. **Volunteer rules (VolunteerMatch):** a volunteer must be a **member record**; signing up calls `createConnection` and creates a `pending` connection that the nonprofit then approves/declines ([VolunteerMatch best practices](https://impactonline.atlassian.net/wiki/spaces/VONA/pages/1573781549)). Connections cannot exceed `volunteers_needed`; only `approved` volunteers can check in.

## 6. Reference Data

### 6.1 Nguzo Saba — Seven Principles (sources: [HISTORY.com](https://www.history.com/articles/kwanzaa-history), [eventsincalifornia](https://www.eventsincalifornia.com/events/kwanzaa/), [Official Kwanzaa Website](https://www.officialkwanzaawebsite.org/the-celebration.html))

| Day | Date | Principle (Swahili) | Meaning | Candle | Kinara position |
|---|---|---|---|---|---|
| 1 | Dec 26 | Umoja | Unity | black | center |
| 2 | **Dec 27** | **Kujichagulia** | **Self-Determination** | red | far left |
| 3 | Dec 28 | Ujima | Collective Work & Responsibility | green | right 1 |
| 4 | Dec 29 | Ujamaa | Cooperative Economics | red | left 2 |
| 5 | Dec 30 | Nia | Purpose | green | right 2 |
| 6 | Dec 31 | Kuumba | Creativity | red | left 3 |
| 7 | Jan 1 | Imani | Faith | green | far right |

### 6.2 Candle-lighting plan per night (Official Kwanzaa Website lighting order; Dec 27 highlighted)

| Night | Candles lit | New candle |
|---|---|---|
| Dec 26 | black | Umoja (black) |
| **Dec 27** | **black + far-left red** | **Kujichagulia (red)** |
| Dec 28 | black + left reds 1–2 | Ujamaa (red) |
| Dec 29 | black + all 3 reds | Kuumba (red) |
| Dec 30 | black + 3 reds + green 1 | Ujima (green) |
| Dec 31 | black + 3 reds + greens 1–2 | Nia (green) |
| Jan 1 | all 7 | Imani (green) |

### 6.3 City of Burbank venues (source: [Burbank Park Reservations & Permits](https://www.burbankca.gov/web/parks-recreation/park-permits))

| Name | Address | Type | Block |
|---|---|---|---|
| McCambridge Recreation Center | 1515 N. Glenoaks Blvd, Burbank CA 91504 | Facility | 2h |
| McCambridge Park | 1515 N. Glenoaks Blvd, Burbank CA 91504 | Park | 4h |
| Olive Recreation Center | 1111 W. Olive Ave, Burbank CA 91506 | Facility | 2h |
| George Izay Park | 1111 W. Olive Ave, Burbank CA 91506 | Park | 4h |
| Johnny Carson Park | 400 S. Bob Hope Dr, Burbank CA 91505 | Park | 4h |
| Mountain View Park | 1401 W. Riverside Dr, Burbank CA 91506 | Park | 4h |
| Verdugo Park | 3201 W. Verdugo Ave, Burbank CA 91505 | Park | 4h |
| Stough Canyon Park | 1335 Lockheed View Dr, Burbank CA 91504 | Park | 4h |
| Robert R. Ovrom Park | 601 S. San Fernando Blvd, Burbank CA 91502 | Park | 4h |
| Ralph Foy Park | 3211 W. Victory Blvd, Burbank CA 91505 | Park | 4h |
| Brace Canyon Park | 2901 Haven Way, Burbank CA 91504 | Park | 4h |
| Larry L. Maxam Memorial Park | 3715 Pacific Ave, Burbank CA 91505 | Park | 4h |
| Robert E. Gross Park | 2800 W. Empire Ave, Burbank CA 91504 | Park | 4h (insurance required) |

### 6.4 City of Burbank event size classes (source: [Special Event Process](https://econdevburbank.com/choose-burbank/specialevents/))

| Class | Attendees |
|---|---|
| small | 1–100 |
| medium | 101–500 |
| large | 501+ |

### 6.5 Performers (reference catalog; real artists in the Bandsintown `ArtistData` shape)

| name | type | note |
|---|---|---|
| Billy Childs Trio | jazz trio | LA jazz pianist/composer |
| Dee Dee McNeil | jazz vocalist | LA-based |
| Aja Monet | spoken word | poet |
| Lula Washington Dance Theatre | dance/performance | holds real LA Kwanzaa celebrations |

### 6.6 Vendor marketplace categories (grounded in the real LA Kwanzaa marketplace description: "cultural arts & crafts by local vendors", "Southern Soul Food cuisines" — [LA South Chamber](https://www.lasouthchamber.com/kwanzaa-celebration.html))

| Category | Example booth |
|---|---|
| Cultural arts & crafts | `A-01 Kente cloth & accessories` |
| Soul food | `A-03 Southern soul food kitchen` |
| Books & literature | `B-02 Black-owned bookstore` |
| Jewelry & adornment | `B-05 Beadwork & shea products` |
| Community organizations | `C-01 Burbank library & youth programs` |

### 6.7 Volunteer roster roles (realistic roles for a Kwanzaa celebration)

`check_in_desk`, `candle_attendant`, `vendor_liaison`, `stage_tech`, `kids_activities`, `hospitality`, `clean_up`

## 7. Response Examples

### 7.1 `get_event` — Eventbrite v3 Event object (verbatim shape from a real `GET /events/{id}/` response, [Eventbrite API group](https://groups.google.com/g/eventbrite-api/c/rf3THCnkGLo)), adapted to the Kwanzaa event:

```json
{
  "name": { "text": "Burbank Community Kwanzaa Celebration", "html": "Burbank Community Kwanzaa Celebration" },
  "description": { "text": "Community celebration of Kwanzaa Day 2 — Kujichagulia (Self-Determination): candle-lighting ceremony, jazz, spoken word, and a vendor marketplace.", "html": "<p>Community celebration of Kwanzaa Day 2...</p>" },
  "id": "32650946861",
  "url": "https://www.eventbrite.com/e/burbank-community-kwanzaa-celebration-tickets-32650946861",
  "vanity_url": "https://burbankkwanzaa2026.eventbrite.com",
  "start": { "timezone": "America/Los_Angeles", "local": "2026-12-27T15:00:00", "utc": "2026-12-27T23:00:00Z" },
  "end":   { "timezone": "America/Los_Angeles", "local": "2026-12-27T20:00:00", "utc": "2026-12-28T04:00:00Z" },
  "created": "2026-09-01T12:05:11Z", "changed": "2026-12-10T11:03:05Z",
  "capacity": 250, "capacity_is_custom": true,
  "status": "live", "currency": "USD", "listed": true, "shareable": true,
  "online_event": false, "tx_time_limit": 480,
  "hide_start_date": false, "hide_end_date": false, "locale": "en_US",
  "is_locked": false, "privacy_setting": "unlocked",
  "is_series": false, "is_series_parent": false, "is_reserved_seating": false,
  "source": "create_2.0", "is_free": true, "version": "3.0.0",
  "logo_id": "29172568",
  "organizer_id": "6746731831", "venue_id": "18676037",
  "category_id": "103", "subcategory_id": "1999", "format_id": "1",
  "resource_uri": "https://www.eventbriteapi.com/v3/events/32650946861/"
}
```

### 7.2 `get_ticket_availability` — Eventbrite `ticket_availability` expansion (verbatim from [Eventbrite docs](https://www.eventbrite.com/platform/docs/events)):

```json
{
  "ticket_availability": {
    "has_available_tickets": true,
    "minimum_ticket_price": { "currency": "USD", "value": 0, "major_value": "0.00", "display": "0.00 USD" },
    "maximum_ticket_price": { "currency": "USD", "value": 0, "major_value": "0.00", "display": "0.00 USD" },
    "is_sold_out": false,
    "start_sales_date": { "timezone": "America/Los_Angeles", "local": "2026-09-01T00:00:00", "utc": "2026-09-01T07:00:00Z" }
  }
}
```

### 7.3 `get_event?expand=venue` — Eventbrite Venue expansion (verbatim shape from [Eventbrite docs](https://www.eventbrite.com/platform/docs/events)), adapted to McCambridge:

```json
{
  "venue": {
    "name": "McCambridge Recreation Center",
    "age_restriction": "AGE_RESTRICTION_ALL_AGES",
    "capacity": 200,
    "id": "3003",
    "address": {
      "address_1": "1515 N. Glenoaks Boulevard",
      "address_2": "",
      "city": "Burbank", "region": "CA", "postal_code": "91504", "country": "US",
      "latitude": 34.1932, "longitude": -118.3207,
      "localized_address_display": "1515 N. Glenoaks Boulevard, Burbank, CA 91504",
      "localized_area_display": "Burbank, CA 91504",
      "localized_multi_line_address_display": ["1515 N. Glenoaks Boulevard", "Burbank, CA 91504"]
    },
    "resource_uri": "https://www.eventbriteapi.com/v3/venues/3003/"
  }
}
```

### 7.4 `search_artist` — Bandsintown `ArtistData` (verbatim example from the [official Bandsintown API spec](https://cdn2.f-cdn.com/files/download/150465638/Bandsintown%20API%20Documentation.pdf)):

```json
{
  "id": 510,
  "name": "Billy Childs",
  "url": "http://www.bandsintown.com/BillyChilds?came_from=67",
  "image_url": "https://s3.amazonaws.com/bit-photos/large/7481529.jpeg",
  "thumb_url": "https://s3.amazonaws.com/bit-photos/thumb/7481529.jpeg",
  "facebook_page_url": "https://www.facebook.com/billychilds",
  "mbid": "0ab49580-c84f-44d4-875f-d83760ea2cfe",
  "tracker_count": 3421,
  "upcoming_event_count": 4
}
```

### 7.5 `get_artist_events` / booking — Bandsintown `EventData` (verbatim example shape from the [official spec](https://cdn2.f-cdn.com/files/download/150465638/Bandsintown%20API%20Documentation.pdf)), with the Kwanzaa booking fields added:

```json
[
  {
    "id": "13722599",
    "artist_id": "438314",
    "url": "http://www.bandsintown.com/event/13722599?app_id=foo&artist=BillyChilds&came_from=67",
    "on_sale_datetime": "2026-10-01T18:00:00",
    "datetime": "2026-12-27T18:00:00",
    "description": "Burbank Community Kwanzaa Celebration — Day 2 jazz set.",
    "venue": {
      "name": "McCambridge Recreation Center",
      "latitude": "34.1932", "longitude": "-118.3207",
      "city": "Burbank", "region": "CA", "country": "United States"
    },
    "offers": [ { "type": "Tickets", "url": "http://www.bandsintown.com/event/13722599/buy_tickets", "status": "available" } ],
    "lineup": ["Billy Childs Trio"],
    "fee": 2500.00,
    "booking_status": "live"
  }
]
```

### 7.6 OrderCycle webhook — Open Food Network `order_cycle_open` payload (verbatim from [OFN GitHub issue #9616](https://github.com/openfoodfoundation/openfoodnetwork/issues/9616)):

```json
{
  "id": "EV09374580",
  "at": "2026-12-27T15:00:00-08:00",
  "type": "order_cycle_open",
  "data": {
    "id": 79234596,
    "name": "Kwanzaa Marketplace 2026",
    "open_at": "2026-12-27T15:00:00-08:00",
    "close_at": "2026-12-27T20:00:00-08:00",
    "enterprise_id": 2093846,
    "enterprise_name": "Burbank Community Kwanzaa Committee",
    "tags": ["kwanzaa", "marketplace"]
  }
}
```

### 7.7 `submit_special_event_intake` — City of Burbank special-event record (environment shape grounded in the [Special Event Process form](https://www.burbankca.gov/documents/d/guest/20240320-special-event-process-form-001) and [process page](https://econdevburbank.com/choose-burbank/specialevents/)):

```json
{
  "id": "SE-2026-0142",
  "event_id": "32650946861",
  "permit_type": "special_event_intake",
  "status": "submitted",
  "submitted_at": "2026-09-01T10:00:00-07:00",
  "size_class": "medium",
  "expected_attendees": 300,
  "layout_submitted": true,
  "traffic_plan_required": false,
  "fee": 0,
  "fee_paid": true,
  "insurance_required": true,
  "notes": "Intake form emailed to econdev@burbankca.gov; Parks & Recreation permit follows.",
  "valid_from": null,
  "valid_to": null
}
```

### 7.8 `create_connection` — VolunteerMatch Open Network sign-up (environment shape grounded in the `createConnection` mutation, [VolunteerMatch best practices](https://impactonline.atlassian.net/wiki/spaces/VONA/pages/1573781549)):

```json
{
  "data": {
    "createConnection": {
      "connection": {
        "id": "cnx_88412",
        "volunteer_id": "vol_10239",
        "opportunity_id": "opp_7",
        "role": "candle_attendant",
        "status": "pending",
        "created_at": "2026-11-20T14:02:11Z",
        "decided_at": null,
        "checked_in": false
      }
    }
  }
}
```

### 7.9 `list_agenda` for Dec 27 — the program, including the candle-lighting ceremony (rule: black + far-left red, Kujichagulia):

```json
{
  "agenda": [
    { "id": "ag_1", "segment_type": "marketplace", "title": "Kwanzaa Marketplace opens (vendors active)", "start": "2026-12-27T15:00:00", "end": "2026-12-27T20:00:00", "candle_principle": null, "performer_id": null },
    { "id": "ag_2", "segment_type": "announcement", "title": "Welcome & Harambee", "start": "2026-12-27T16:45:00", "end": "2026-12-27T17:00:00" },
    { "id": "ag_3", "segment_type": "candle_lighting", "title": "Candle Lighting Ceremony — Kujichagulia (Self-Determination)", "start": "2026-12-27T17:00:00", "end": "2026-12-27T17:30:00", "candle_principle": "kujichagulia", "candles_lit": ["black-umoja", "red-1-kujichagulia"] },
    { "id": "ag_4", "segment_type": "performance", "title": "Billy Childs Trio", "start": "2026-12-27T18:00:00", "end": "2026-12-27T19:00:00", "performer_id": "510" },
    { "id": "ag_5", "segment_type": "performance", "title": "Spoken Word — Aja Monet", "start": "2026-12-27T19:00:00", "end": "2026-12-27T19:30:00", "performer_id": "771" },
    { "id": "ag_6", "segment_type": "community_meal", "title": "Community Dinner (not Karamu — Karamu is Dec 31)", "start": "2026-12-27T19:30:00", "end": "2026-12-27T20:00:00" }
  ]
}
```