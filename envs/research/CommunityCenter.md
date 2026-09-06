# Community Center Fall Registration & Schedule — MINDBODY Public API v6 (Recreation/Class Registration Environment)

## 1. Direction
A registration-and-schedule environment for a community center's **fall class catalog**, reproducing the **MINDBODY Public API v6** (the real, publicly documented, writable API used by studios and community centers for class registration, recurring class schedules, events with capacity, and waitlists). It fills the gap of a *writable* recreation-registration environment: browse the fall catalog → find the fall **Salsa Series** (a recurring `ClassSchedule`) → watch **Saturday Salsa Social** event slots fill (`TotalBooked` vs `MaxCapacity`) → sign up for the series and grab social slots before they sell out.

## 2. Overview
The environment is a faithful reproduction of the MINDBODY Public API v6 surface needed to run a community center's fall registration season (base URL `https://api.mindbodyonline.com`, version prefix `/public/v6/`) [source: official OpenAPI "Mindbody Public API v6" — 148 operations across 11 tags: Appointment, Class, Client, Cross Site, Enrollment, Payroll, Pick A Spot, Sale, Site, Staff, User Token; api-evangelist/mindbody profile + apis.io mirror of the vendor-published spec]. Core resources: **Sites/Locations** (where the center operates), **Programs/SessionTypes/ClassDescriptions** (the fall catalog), **ClassSchedules** (recurring series such as Salsa Series Fall), **Classes** (each dated meeting of a series, with `MaxCapacity`/`TotalBooked`), **Events** (one-off socials such as Saturday Salsa Social, with capacity), **Clients** (participants), **Visits** (bookings), and **WaitlistEntries**. Authentication is a MINDBODY-issued **API-Key** header + **SiteId** header for reads, plus a staff **AccessToken** (`IssueUserToken`) required for write operations; `request.*` query parameters, `Limit` (default 100) / `Offset` (default 0) pagination, and the `PaginationResponse` wrapper are preserved exactly [source: apis.io OpenAPI excerpt of `mindbody-client-api-openapi.yml`, generated from the official MINDBODY Python SDK; developers.mindbodyonline.com/PublicDocumentation/V6].

## 3. Entities
Field names, types, and defaults are copied from the MINDBODY v6 models. Verbatim sources: `public-api-v6-class-example.json`, `public-api-v6-class-schedule-example.json`, `public-api-v6-client-example.json`, `public-api-v6-add-client-to-class-request/response-example.json` (api-evangelist/mindbody, mirroring the official spec) and the OpenAPI excerpt captured from apis.io.

### 3.1 Site
The tenant a client and API key are scoped to; returned by `GET /public/v6/site/sites`. Minimal documented fields used by the core flows:
- `id` (int) — unique site id; supplied in the `SiteId` request header.
- `name` (string) — e.g. "Maplewood Community Center".
- `description`, `phone`, `email`, `website_url`, `full_address`, `currency_code` (string, default `"USD"`), `tax_rate` (float), `latitude`, `longitude`, `logo_url`.

### 3.2 Location
A venue/room at the center; returned by `GET /public/v6/site/locations` and embedded in Class/Event/Client payloads. [verbatim Location example]
- `id` (int) — location id.
- `name` (string), `address`, `address2`, `city`, `state_prov_code`, `postal_code`, `country` (string).
- `phone`, `phone_extension` (string).
- `latitude`, `longitude` (float).
- `description`, `business_description` (string).
- `has_classes` (bool), `site_id` (int), `tax1`…`tax5` (float), `additional_image_urls` (string[]), `average_rating` (float), `total_number_of_ratings` (int), `total_number_of_deals` (int), `amenities` (object[]).

### 3.3 Program
A catalog bucket (e.g. Dance, Fitness); returned by `GET /public/v6/site/programs` and embedded in ClassDescription. [verbatim ClassDescription example]
- `id` (int), `name` (string), `schedule_type` (string|null), `cancel_offset` (int), `content_formats` (string[]), `pricing_relationships` (object|null).

### 3.4 SessionType
A service type (e.g. "Salsa Series", "Social"); returned by `GET /public/v6/site/sessiontypes`. [verbatim]
- `id` (int), `name` (string), `default_time_length` (int), `staff_time_length` (int), `num_deducted` (int), `program_id` (int), `category`, `category_id` (int), `subcategory`, `subcategory_id` (int), `type` (string|null), `online_description` (string), `available_for_add_on` (bool).

### 3.5 ClassDescription
A catalog offering (e.g. "Salsa Series – Fall"); returned by `GET /public/v6/class/classdescriptions`. [verbatim]
- `id` (int), `name` (string), `description`, `notes`, `prereq` (string), `image_url`, `last_updated` (date-time), `active` (bool).
- `level` (object: `id`, `name`, `description`).
- `program` (Program), `session_type` (SessionType).
- `category`, `category_id`, `subcategory`, `subcategory_id`.

### 3.6 ClassSchedule
A recurring series (the salsa series); returned by `GET /public/v6/class/classschedules`. [verbatim ClassSchedule example]
- `id` (int) — schedule id used to fetch/register into the series.
- `classes` (Class[]), `clients` (Client[]).
- `course` (object: `id`, `name`, `description`, `notes`, `start_date`, `end_date`, `location`, `organizer` (Staff), `program`, `image_url`).
- `semester_id` (int), `is_available` (bool).
- `class_description` (ClassDescription).
- `day_sunday`…`day_saturday` (bool) — recurrence days.
- `allow_open_enrollment` (bool), `allow_date_forward_enrollment` (bool).
- `start_time`, `end_time` (time), `start_date`, `end_date` (date) — series window (Fall season).
- `staff` (Staff), `location` (Location), `frequency_type` (string, e.g. `"Weekly"`), `frequency_interval` (int).

### 3.7 Class
A single dated meeting of a schedule; returned by `GET /public/v6/class/classes`. Capacity is the source of truth for "slots fill". [verbatim Class example]
- `id` (int) — class id used in AddClientToClass.
- `class_schedule_id` (int).
- `class_description` (ClassDescription), `staff` (Staff), `location` (Location), `resource` (object: `id`, `name`).
- `visits` (Visit[]), `clients` (Client[]).
- `max_capacity` (int), `web_capacity` (int), `total_booked` (int), `total_signed_in` (int), `total_booked_waitlist` (int), `web_booked` (int).
- `semester_id` (int), `is_canceled` (bool), `substitute` (bool), `active` (bool), `is_waitlist_available` (bool), `is_enrolled` (bool), `hide_cancel` (bool), `is_available` (bool).
- `start_date_time`, `end_date_time`, `last_modified_date_time` (date-time).
- `booking_window` (object: `start_date_time`, `end_date_time`, `daily_start_time`, `daily_end_time`).
- `booking_status` (string enum: `PaymentRequired`, `Booked`, `LateCancelled`, `Cancelled`…), `virtual_stream_link`, `wait_list_size` (int), `class_notes` (string).

### 3.8 Event
A dated social/event (the Saturday Salsa Social); returned by `GET /public/v6/event/events`. Model mirrors the Class capacity semantics in the v6 Event schema [source: MINDBODY v6 Event service docs, developers.mindbodyonline.com/PublicDocumentation/V6].
- `id` (int) — event id used in AddClientToEvent.
- `class_description` (ClassDescription), `location` (Location), `staff` (Staff), `booking_window` (BookingWindow).
- `max_capacity` (int), `total_booked` (int), `web_capacity` (int), `web_booked` (int), `total_booked_waitlist` (int), `web_booked_waitlist` (int).
- `is_waitlist_available` (bool), `wait_list_size` (int), `hide_cancel` (bool).
- `start_date_time`, `end_date_time` (date-time).
- `booking_status` (string enum), `image_url`, `external_id` (string).
- `day_sunday`…`day_saturday` (bool), `start_time`, `end_time` (time), `frequency_type` (string), `frequency_interval` (int).

### 3.9 Staff
An instructor (e.g. the salsa teacher); returned by `GET /public/v6/staff/staff`. [verbatim Class example Staff object]
- `id` (int), `first_name`, `last_name`, `display_name`, `name`, `email`, `bio` (string).
- `address`, `city`, `state`, `country`, `postal_code` (string).
- `home_phone`, `mobile_phone`, `work_phone` (string), `is_male` (bool).
- `image_url`, `appointment_instructor`, `class_teacher`, `class_assistant`, `class_assistant2`, `independent_contractor`, `always_allow_double_booking` (bool), `sort_order` (int), `employment_start`, `employment_end` (date-time), `provider_ids` (string[]), `staff_settings`, `emp_id` (string), `availabilities`/`unavailabilities`/`appointments` (object[]).

### 3.10 Client
A participant (household member); returned by `GET /public/v6/client/clients`, created by `POST /public/v6/client/addclient`. [verbatim Client example]
- `id` (string) — the RSSId used in all booking calls; `unique_id` (int) — alternate ID; `UniqueId`/`unique_client_id` takes precedence when both supplied.
- `first_name`, `middle_name`, `last_name`, `email`, `gender` (string).
- `mobile_phone`, `home_phone`, `work_phone`, `work_extension` (string).
- `address_line1`, `address_line2`, `city`, `state`, `postal_code`, `country` (string).
- `birth_date` (date-time), `is_company`, `is_prospect` (bool), `status` (string, default `"Active"`), `account_balance` (float).
- `creation_date`, `first_appointment_date`, `first_class_date`, `last_modified_date_time` (date-time).
- `liability` (object: `agreement_date`, `is_released`, `released_by`), `liability_release` (bool).
- `notes`, `red_alert`, `yellow_alert` (string), `photo_url`.
- `emergency_contact_info_name/email/phone/relationship` (string).
- `send_account_emails`, `send_account_texts`, `send_promotional_emails`, `send_promotional_texts`, `send_schedule_emails`, `send_schedule_texts` (bool).
- `home_location` (Location), `client_type` (object: `id`, `name`), `active` (bool), `action` (string enum `"None"`), `sales_reps`, `custom_client_fields`, `client_indexes`, `client_relationships`, `prospect_stage`, `membership_icon`, `mobile_provider`, `locker_number`, `referred_by`, `last_formula_notes` (varied).

### 3.11 Visit
A booking record returned by `AddClientToClass`, `GetClassVisits`, and `GET /public/v6/client/clientvisits`. [verbatim AddClientToClass response]
- `id` (int), `class_id` (int), `client_id` (string), `start_date_time`, `end_date_time` (date-time).
- `appointment_id` (int), `appointment_gender_preference`, `appointment_status` (string).
- `late_cancelled` (bool), `location_id` (int), `make_up` (bool), `name` (string), `service_id` (int), `service_name` (string), `product_id` (int), `signed_in` (bool), `staff_id` (int), `web_signup` (bool).
- `action` (string enum `"None"`), `cross_regional_booking_performed` (bool), `site_id` (int), `waitlist_entry_id` (int|null — present when the booking was actually a waitlist placement).

### 3.12 WaitlistEntry
A spot on a class/event waitlist; returned by `GET /public/v6/class/waitlistentries` and `GET /public/v6/event/eventwaitlistentries`. [source: v6 Waitlist model]
- `id` (int), `class_id`/`event_id` (int), `client` (Client), `client_id` (string), `created_date_time` (date-time), `service_id` (int), `web_submission` (bool).

### 3.13 PaginationResponse
Every list endpoint returns this wrapper [source: OpenAPI response schemas, e.g. `GetActiveClientMembershipsResponse` example `PaginationResponse: {}` plus domain array]. Documented pagination metadata fields: `total_results` (int), `page_version` (int), `requested_limit` (int, default 100), `requested_offset` (int, default 0).

## 4. Tools
All tools map 1:1 to real MINDBODY Public API v6 operations. Conventions preserved: `GET` reads use `request.*` query params; `POST` writes take a JSON body and require an `Authorization: Bearer <AccessToken>` header; every request sends `API-Key` and `SiteId` headers; errors return `400/401/403/404/500` with a JSON error body [source: OpenAPI excerpt + v6 docs]. 24 tools, all serving discover → register → verify → recover use cases.

### Authentication & discovery
1. **issue_user_token** — `POST /public/v6/usertoken/issue`. Body: `{Username, Password}` (staff credentials). Returns `{AccessToken, TokenType, ExpiresIn}`. Required before any write. (UserToken tag)
2. **revoke_user_token** — `POST /public/v6/usertoken/revoke`. Body: `{AccessToken}`. Invalidates the token (security/recovery).
3. **get_sites** — `GET /public/v6/site/sites`. Returns the tenant site; discovers the valid `SiteId` header value. (Site tag)
4. **get_locations** — `GET /public/v6/site/locations`. Params: `request.site_ids`, `request.limit`, `request.offset`. Lists center venues/rooms.
5. **get_programs** — `GET /public/v6/site/programs`. Params: `request.program_ids`, `request.schedule_type`, `request.limit`, `request.offset`. Lists catalog buckets (Dance, Fitness…).
6. **get_session_types** — `GET /public/v6/site/sessiontypes`. Params: `request.program_ids`, `request.limit`, `request.offset`. Lists session types (Salsa Series, Social…).
7. **get_staff** — `GET /public/v6/staff/staff`. Params: `request.staff_ids`, `request.staff_credentials`, `request.location_ids`, `request.limit`, `request.offset`. Discovers instructors (salsa teacher ids).

### Catalog & schedule
8. **get_class_descriptions** — `GET /public/v6/class/classdescriptions`. Params: `request.program_ids`, `request.staff_ids`, `request.location_ids`, `request.start_class_date_time`, `request.end_class_date_time`, `request.limit`, `request.offset`. Returns the fall catalog offerings (ClassDescription[]).
9. **get_class_schedules** — `GET /public/v6/class/classschedules`. Params: `request.class_schedule_ids`, `request.location_ids`, `request.program_ids`, `request.staff_ids`, `request.start_date`, `request.end_date`, `request.limit`, `request.offset`. Returns the recurring series (the Salsa Series) with its recurrence pattern.
10. **get_classes** — `GET /public/v6/class/classes`. Params: `request.class_ids`, `request.class_schedule_ids`, `request.location_ids`, `request.program_ids`, `request.staff_ids`, `request.start_date_time`, `request.end_date_time`, `request.client_id`, `request.hide_canceled_classes`, `request.limit`, `request.offset`. Returns dated class meetings with live capacity (`max_capacity`, `total_booked`, `is_waitlist_available`).
11. **get_events** — `GET /public/v6/event/events`. Params: `request.event_ids`, `request.location_ids`, `request.program_ids`, `request.staff_ids`, `request.start_date_time`, `request.end_date_time`, `request.client_id`, `request.limit`, `request.offset`. Returns the Saturday Socials with their capacity (`max_capacity`, `total_booked`).

### Registration (writes — require staff AccessToken)
12. **add_client** — `POST /public/v6/client/addclient`. Body: Client fields (`FirstName`, `LastName`, `Email`, `MobilePhone`, `BirthDate`, `SendAccountEmails`, `SendAccountTexts`, `SendPromotionalEmails`, `SendScheduleEmails`, `SendScheduleTexts`, `ClientType`, …). Returns the created Client (id assigned).
13. **update_client** — `POST /public/v6/client/updateclient`. Body: `ClientId` + updatable fields. Returns the updated Client.
14. **add_client_to_class** — `POST /public/v6/class/addclienttoclass`. Body (verbatim): `ClientId`, `ClassId`, `Test` (bool, default false), `RequirePayment` (bool, default true), `Waitlist` (bool, default false), `SendEmail` (bool, default true), `WaitlistEntryId` (int|null), `ClientServiceId` (int|null), `CrossRegionalBooking` (bool, default false), `CrossRegionalBookingClientServiceSiteId` (int|null), `UniqueId` (int|null). Books a client into a class meeting; if full and `Waitlist=true`, places on the waitlist and returns a Visit with `WaitlistEntryId`. Returns the Visit.
15. **add_client_to_event** — `POST /public/v6/event/addclienttoevent`. Body: `ClientId`, `EventId`, `Test`, `SendEmail`, `Waitlist`, `ClientServiceId`, `CrossRegionalBooking`, `CrossRegionalBookingClientServiceSiteId`. Books a Saturday Social slot; returns the Event (updated capacity) — waitlist placement when full. (v6 Event service)
16. **add_client_to_enrollment** — `POST /public/v6/enrollment/addclienttoenrollment`. Body: `ClientId`, `ClassId` (the series/class schedule id), `Test`, `RequirePayment`, `Waitlist`, `SendEmail`, `ClientServiceId`, `StartDate`, `CrossRegionalBooking`, `CrossRegionalBookingClientServiceSiteId`, `UniqueId`. Enrolls a participant in the whole Fall Salsa Series (books the course). (v6 Enrollment service)
17. **get_enrollments** — `GET /public/v6/enrollment/enrollments`. Params: `request.enrollment_ids`, `request.class_schedule_ids`, `request.location_ids`, `request.program_ids`, `request.staff_ids`, `request.start_date`, `request.end_date`, `request.limit`, `request.offset`. Lists enrollable courses (the Salsa Series appears here with remaining seats).

### Verification
18. **get_class_visits** — `GET /public/v6/class/clients`. Params: `request.class_id`, `request.class_schedule_id`, `request.client_id`, `request.start_date_time`, `request.end_date_time`, `request.limit`, `request.offset`. Returns the roster (`ClassVisits`: Visit[]) for a class — verifies a booking landed.
19. **get_client_visits** — `GET /public/v6/client/clientvisits`. Params: `request.client_id`, `request.start_date`, `request.end_date`, `request.limit`, `request.offset`. Returns a participant's visit history across classes/events.
20. **get_clients** — `GET /public/v6/client/clients`. Params: `request.client_ids`, `request.search_text`, `request.first_name`, `request.last_name`, `request.email`, `request.limit`, `request.offset`. Finds an existing participant by email/name (discover `ClientId`).
21. **get_waitlist_entries** — `GET /public/v6/class/waitlistentries`. Params: `request.class_ids`, `request.class_schedule_ids`, `request.client_ids`, `request.waitlist_entry_ids`, `request.limit`, `request.offset`. Returns WaitlistEntry[] — verifies waitlist position.
22. **get_event_waitlist_entries** — `GET /public/v6/event/eventwaitlistentries`. Params: `request.event_ids`, `request.client_ids`, `request.waitlist_entry_ids`, `request.limit`, `request.offset`. Returns EventWaitlistEntry[] for socials.

### Recovery
23. **remove_client_from_class** — `POST /public/v6/class/removeclientfromclass`. Body: `ClientId`, `ClassId`, `Test`, `SendEmail`, `LateCancel` (bool), `CrossRegionalBooking`, `CrossRegionalBookingClientServiceSiteId`, `UniqueId`. Cancels a class booking (frees a slot → next waitlist entry promoted). Returns the updated Class.
24. **remove_client_from_event** — `POST /public/v6/event/removeclientfromevent`. Body: `ClientId`, `EventId`, `Test`, `SendEmail`. Cancels a social booking. Returns the updated Event.
25. **remove_from_waitlist** — `POST /public/v6/class/removefromwaitlist`. Body: `ClientId`, `ClassId`, `WaitlistEntryId`, `Test`, `SendEmail`. Removes a waitlist entry (class or event).

**Excluded as redundant/peripheral** (present in the source API, out of scope): the full Sale/Checkout service (cart, `CheckoutShoppingCart`), Appointment service, Pick-A-Spot, Payroll, Cross-Site identity, membership/pass endpoints (`GetActiveClientMemberships`), most Client reporting endpoints (`GetClientAccountBalances`, contracts, formula notes, direct debit, duplicates, reward transactions), Site configuration endpoints (activation codes, resources, relationships), Staff admin writes (`AddStaff`, `UpdateStaff`), `CancelSingleClass`/`UpdateClientVisit` (front-desk staff ops), and the Webhooks API.

## 5. State & Rules
- **Auth gating**: reads require `API-Key` + `SiteId` headers; writes additionally require `Authorization: Bearer <AccessToken>` from `issue_user_token`. `Test=true` on a write validates without persisting (sandbox semantics). `revoke_user_token` invalidates the token.
- **Capacity**: a class/event books while `total_booked < max_capacity`. When full: `add_client_to_class`/`add_client_to_event` with `Waitlist=true` and `is_waitlist_available=true` creates a waitlist entry (response Visit carries `waitlist_entry_id`); with `Waitlist=false` (or `is_waitlist_available=false`) the call fails. `web_booked`/`web_capacity` bound online channel bookings the same way.
- **Payment**: `booking_status = PaymentRequired` means the booking needs a paid service or `RequirePayment=false`. If `RequirePayment=true` and the client has no applicable service/pass and no payment source, the booking is rejected.
- **Waitlist promotion**: when `remove_client_from_class`/`remove_client_from_event` frees a slot, the first waitlist entry is auto-booked (position 0), consuming capacity; a freed slot is never left open while a waitlist exists.
- **Recurrence**: a `ClassSchedule` (Salsa Series) generates `Class` meetings per `frequency_type` (e.g. `Weekly`) / `frequency_interval` across `start_date`..`end_date` on the `day_*` flags; `allow_date_forward_enrollment` permits booking future meetings, `allow_open_enrollment` permits mid-series signup.
- **Booking window**: bookings only within `booking_window` (start/end datetime and daily start/end); outside → rejected. Canceled classes (`is_canceled=true`) cannot be booked.
- **Enrollment vs single class**: enrolling in the Salsa Series via `add_client_to_enrollment` books all future meetings in the window; a client cannot hold both an enrollment and duplicate single-class visits for the same meeting (idempotent — duplicate returns existing visit).
- **Identity**: `UniqueId`/`unique_client_id` takes precedence over `ClientId` when both are provided; a client's `id` (RSSId) is the canonical booking key.
- **Cross-regional**: `cross_regional_booking=true` may use a service from an org sibling site (`cross_regional_booking_client_service_site_id`); disallowed across unrelated sites.
- **Cancellation**: `late_cancel=true` on remove marks the visit `late_cancelled`; refund/penalty rules are out of scope (no Sale service).
- **Pagination**: `request.limit` defaults 100, `request.offset` defaults 0; every list response wraps items in a `PaginationResponse` object.

## 6. Reference Data
Seeded fall-season content for the "Maplewood Community Center" tenant (SiteId 1). All values are realistic MINDBODY-shaped records.

**Locations (4)**: Studio A – Main Building (id 101), Community Hall (102), Dance Annex (103), Gymnasium (104).

**Programs (10)**: Dance (1), Fitness (2), Music (3), Arts & Crafts (4), Kids & Teens (5), Senior Programs (6), Cooking (7), Language (8), Technology (9), Special Events (10).

**SessionTypes (10)**: Salsa Series (101, 75 min), Bachata Series (102, 75), Merengue 101 (103, 60), Social Dance (104, 180), Drop-In Zumba (105, 60), Yoga (106, 60), Water Aerobics (107, 45), Pottery (108, 120), Guitar Group (109, 60), Teen Hip-Hop (110, 60).

**Staff (10)**: Rosa Delgado (id 501, salsa), Mateo Cruz (502, bachata/musicality), Elena Vasquez (503, merengue), Jasmine Lee (504, zumba), Marcus Webb (505, yoga), Priya Patel (506, water aerobics), Sam Okafor (507, pottery), Diego Fuentes (508, guitar), Aaliyah Brown (509, teen hip-hop), Tom Nguyen (510, front desk/manager).

**ClassDescriptions (12)**: Salsa Series – Fall (1001, Program Dance, SessionType 101, Level Beginner), Salsa Series – Fall Intermediate (1002), Bachata Basics (1003), Merengue 101 (1004), Salsa On2 Intensive (1005), Saturday Salsa Social (1006, Program Special Events, SessionType 104), Zumba Drop-In (1007), Morning Yoga Flow (1008), Water Aerobics (1009), Pottery Wheel Basics (1010), Guitar Group – Beginner (1011), Teen Hip-Hop (1012).

**ClassSchedules (10)** — the fall season runs **Sep 8 – Oct 31, 2025** (Tuesdays/Thursdays/Saturdays):
- Salsa Series – Fall: id 2001, ClassDescription 1001, Staff 501, Location 103, DayTuesday=true, Weekly, StartTime 19:00, EndTime 20:30, StartDate 2025-09-09, EndDate 2025-10-28, AllowOpenEnrollment=false, AllowDateForwardEnrollment=true.
- Salsa Series – Fall (Thu evening): id 2002, DayThursday, 19:00–20:30.
- Salsa Series – Fall Intermediate: id 2003, Staff 502, DayTuesday, 20:45–22:15.
- Bachata Basics: id 2004, Staff 502, DayThursday, 20:45–22:00.
- Merengue 101: id 2005, Staff 503, DaySaturday, 11:00–12:00.
- Salsa On2 Intensive: id 2006, Staff 501, DaySaturday, 12:30–14:30.
- Zumba Drop-In: id 2007, Staff 504, DayMonday/Wednesday, 18:00–19:00.
- Morning Yoga Flow: id 2008, Staff 505, DayMonday/Wednesday/Friday, 07:00–08:00.
- Water Aerobics: id 2009, Staff 506, DayMonday/Wednesday/Friday, 09:30–10:15.
- Teen Hip-Hop: id 2010, Staff 509, DayThursday, 17:00–18:00.

**Classes (instances, id 3001+; capacity/max shown as booked/max)**:
- 3001 Salsa Series 2025-09-09 19:00 (20/24), 3002 2025-09-16 (21/24), 3003 2025-09-23 (22/24), 3004 2025-09-30 (24/24, waitlist 3), 3005 2025-10-07 (23/24), 3006 2025-10-14 (24/24, waitlist 1), 3007 2025-10-21 (18/24), 3008 2025-10-28 (15/24).
- 3010 Salsa Intermediate 2025-09-09 (10/16); 3020 Bachata Basics 2025-09-11 (12/20); 3030 Zumba 2025-09-08 (18/20).

**Events — Saturday Salsa Social (capacity 40; slots fill across the season)**:
- 4001 Sat 2025-09-13 21:00–23:30 (38/40, waitlist 2) ← nearly full
- 4002 Sat 2025-09-20 21:00–23:30 (40/40, waitlist 5) ← sold out
- 4003 Sat 2025-09-27 21:00–23:30 (35/40)
- 4004 Sat 2025-10-04 21:00–23:30 (29/40)
- 4005 Sat 2025-10-11 21:00–23:30 (22/40)
- 4006 Sat 2025-10-18 21:00–23:30 (12/40)

**Clients (pre-seeded)**: 1001 Carmen Ortiz (carmen.ortiz@example.com, enrolled 3001), 1002 David Kim, 1003 Fatima Al-Sayed (waitlist 3004), 1004 Greg Miller, 1005 Hannah Chen, 1006 Isabella Rossi, 1007 Jamal Wright, 1008 Karen Liu, 1009 Luis Herrera, 1010 Maya Patel. All `status=Active`, `liability_release=true`.

## 7. Response Examples
Verbatim from the official MINDBODY v6 models (api-evangelist/mindbody examples mirroring the vendor spec; captured via jsDelivr before quota).

**GET /public/v6/class/classes — one Class (verbatim shape, values trimmed)**
```json
{
  "ClassScheduleId": 2001,
  "Visits": [],
  "Clients": [],
  "Location": { "Id": 103, "Name": "Dance Annex", "Address": "123 Market St", "City": "San Francisco",
                "PostalCode": "94110", "StateProvCode": "CA", "SiteID": 1, "HasClasses": true },
  "Resource": { "Id": 103, "Name": "Dance Annex" },
  "MaxCapacity": 24,
  "WebCapacity": 24,
  "TotalBooked": 20,
  "TotalSignedIn": 0,
  "TotalBookedWaitlist": 0,
  "WebBooked": 18,
  "SemesterId": 1,
  "IsCanceled": false,
  "Substitute": false,
  "Active": true,
  "IsWaitlistAvailable": true,
  "IsEnrolled": false,
  "HideCancel": false,
  "Id": 3001,
  "IsAvailable": true,
  "StartDateTime": "2025-09-09T19:00:00",
  "EndDateTime": "2025-09-09T20:30:00",
  "LastModifiedDateTime": "2025-09-01T08:00:00Z",
  "ClassDescription": {
    "Active": true,
    "Description": "Learn the fundamentals of salsa: basic step, cross-body lead, and turns.",
    "Id": 1001,
    "ImageURL": "https://example.mindbodyonline.com/resource/salsa.jpg",
    "LastUpdated": "2025-08-01T10:00:00Z",
    "Level": { "Id": 1, "Name": "Beginner", "Description": "No experience needed" },
    "Name": "Salsa Series - Fall",
    "Notes": "Wear comfortable shoes. Partners rotate.",
    "Prereq": "",
    "Program": { "Id": 1, "Name": "Dance", "ScheduleType": null, "CancelOffset": 10, "ContentFormats": [], "PricingRelationships": null },
    "SessionType": { "Id": 101, "Name": "Salsa Series", "DefaultTimeLength": 75, "StaffTimeLength": 75,
                     "NumDeducted": 1, "ProgramId": 1, "Category": "Dance", "CategoryId": 1 },
    "Category": "Dance", "CategoryId": 1, "Subcategory": "Latin", "SubcategoryId": 2
  },
  "Staff": { "Id": 501, "FirstName": "Rosa", "LastName": "Delgado", "Email": "rosa@maplewoodcc.org",
             "ClassTeacher": true, "IsMale": false, "State": "CA" },
  "BookingWindow": { "StartDateTime": "2025-08-25T00:00:00Z", "EndDateTime": "2025-10-28T23:59:00Z",
                     "DailyStartTime": "2025-01-01T00:00:00Z", "DailyEndTime": "2025-01-01T23:59:00Z" },
  "BookingStatus": "PaymentRequired",
  "WaitListSize": 0,
  "ClassNotes": "Session 1 of 8."
}
```

**GET /public/v6/class/classschedules — Salsa Series schedule (verbatim shape, key recurrence fields)**
```json
{
  "Classes": [],
  "Clients": [],
  "Course": { "Id": 2001, "Name": "Salsa Series - Fall", "Description": "8-week beginner salsa series",
              "Notes": "", "StartDate": "2025-09-09T00:00:00Z", "EndDate": "2025-10-28T00:00:00Z",
              "Location": { "Id": 103, "Name": "Dance Annex" },
              "Organizer": { "Id": 501, "FirstName": "Rosa", "LastName": "Delgado" },
              "Program": { "Id": 1, "Name": "Dance" }, "ImageUrl": "https://example.mindbodyonline.com/resource/salsa.jpg" },
  "SemesterId": 1,
  "IsAvailable": true,
  "ClassDescription": { "Id": 1001, "Name": "Salsa Series - Fall", "Program": { "Id": 1, "Name": "Dance" } },
  "DaySunday": false, "DayMonday": false, "DayTuesday": true, "DayWednesday": false,
  "DayThursday": false, "DayFriday": false, "DaySaturday": false,
  "AllowOpenEnrollment": false, "AllowDateForwardEnrollment": true,
  "StartTime": "2025-09-09T19:00:00", "EndTime": "2025-09-09T20:30:00",
  "StartDate": "2025-09-09T00:00:00Z", "EndDate": "2025-10-28T00:00:00Z",
  "Staff": { "Id": 501, "FirstName": "Rosa", "LastName": "Delgado" },
  "Location": { "Id": 103, "Name": "Dance Annex" },
  "FrequencyType": "Weekly",
  "FrequencyInterval": 1
}
```

**POST /public/v6/class/addclienttoclass — request (verbatim) and response**
Request body:
```json
{ "ClientId": "1011", "ClassId": 3004, "Test": false, "RequirePayment": true,
  "Waitlist": true, "SendEmail": true, "WaitlistEntryId": null,
  "ClientServiceId": null, "CrossRegionalBooking": false,
  "CrossRegionalBookingClientServiceSiteId": null, "UniqueId": null }
```
Response (Visit; note `WaitlistEntryId` — this booking was placed on the waitlist because class 3004 is full):
```json
{
  "Visit": {
    "AppointmentId": 0, "AppointmentGenderPreference": "None", "AppointmentStatus": "None",
    "ClassId": 3004, "ClientId": "1011",
    "StartDateTime": "2025-09-30T19:00:00", "EndDateTime": "2025-09-30T20:30:00",
    "Id": 90042, "LastModifiedDateTime": "2025-09-10T14:30:00Z",
    "LateCancelled": false, "LocationId": 103, "MakeUp": false, "Name": "Salsa Series - Fall",
    "ServiceId": 0, "ServiceName": "", "ProductId": 0, "SignedIn": false,
    "StaffId": 501, "WebSignup": true, "Action": "None",
    "CrossRegionalBookingPerformed": false, "SiteId": 1, "WaitlistEntryId": 777123
  }
}
```

**GET /public/v6/event/events — Saturday Salsa Social (documented Event shape; capacity shows the slot pressure)**
```json
{
  "PaginationResponse": { "TotalResults": 6, "PageVersion": 1, "RequestedLimit": 100, "RequestedOffset": 0 },
  "Events": [
    { "Id": 4001, "ClassDescription": { "Id": 1006, "Name": "Saturday Salsa Social", "Program": { "Id": 10, "Name": "Special Events" } },
      "Location": { "Id": 102, "Name": "Community Hall" },
      "Staff": { "Id": 501, "FirstName": "Rosa", "LastName": "Delgado" },
      "MaxCapacity": 40, "TotalBooked": 38, "WebCapacity": 40, "WebBooked": 35,
      "TotalBookedWaitlist": 2, "WebBookedWaitlist": 2,
      "IsWaitlistAvailable": true, "WaitListSize": 2, "HideCancel": false,
      "StartDateTime": "2025-09-13T21:00:00", "EndDateTime": "2025-09-14T00:00:00",
      "BookingStatus": "PaymentRequired",
      "ImageURL": "https://example.mindbodyonline.com/resource/social.jpg" }
  ]
}
```

**POST /public/v6/usertoken/issue — authentication (documented UserToken service)**
Request body: `{ "Username": "frontdesk@maplewoodcc.org", "Password": "••••••••" }`
Response: `{ "AccessToken": "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9...", "TokenType": "Bearer", "ExpiresIn": 86400 }`

**Error body (documented v6 ApiError)** — e.g. booking a full class with `Waitlist=false`:
```json
{ "Message": "This class is full. Please join the waitlist.", "ErrorCode": 1004 }
```

**GET /public/v6/client/clients — Client (verbatim shape, trimmed)**
```json
{ "PaginationResponse": { "TotalResults": 1, "PageVersion": 1, "RequestedLimit": 100, "RequestedOffset": 0 },
  "Clients": [ { "Id": "1011", "UniqueId": 1011, "FirstName": "Carmen", "LastName": "Ortiz",
                 "Email": "carmen.ortiz@example.com", "MobilePhone": "+14155550123",
                 "AddressLine1": "123 Market St", "City": "San Francisco", "State": "CA",
                 "PostalCode": "94110", "Country": "US", "Status": "Active",
                 "AccountBalance": 0.0, "CreationDate": "2025-08-15T09:00:00Z",
                 "Liability": { "AgreementDate": "2025-08-15T09:00:00Z", "IsReleased": true, "ReleasedBy": 1 },
                 "LiabilityRelease": true, "Active": true, "Action": "None",
                 "SendAccountEmails": true, "SendPromotionalEmails": true, "SendScheduleEmails": true,
                 "HomeLocation": { "Id": 103, "Name": "Dance Annex" },
                 "ClientType": { "Id": 1, "Name": "Participant" } } ] }
```
