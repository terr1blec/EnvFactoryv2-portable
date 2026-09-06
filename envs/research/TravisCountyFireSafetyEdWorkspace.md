# 1. Direction
**TravisCountyFireSafetyEdWorkspace** — a Travis County Fire Marshal's Office public-education and community-risk-reduction planning environment: draft Fire Prevention Week / wildfire-preparedness campaign materials, coordinate school and community partners, and schedule open-house and demo events. It fills the **public-education/outreach** gap in the fire-safety domain: `TravisCountyFireCommRetrofit` covers the same county office's *technical procurement and pilot approval* (security), while no existing environment covers *fire-safety education planning*, campaign material drafting, or partner/event coordination for a fire agency.

# 2. Overview
The environment reproduces the **Travis County Fire Marshal's Office Community (Public) Education Section** workspace (per the office's "Public Outreach and Education" program: free workshops/presentations — Home Hardening, Emergency Preparedness, Wildfire 101, Firewise USA® Program; the SIZE Structure Ignition Zone Evaluation service; and partnership/tabling opportunities; contact (512) 854-4621, `fire.marshal@traviscountytx.gov`, 700 Lavaca Street Suite 1101 Austin TX 78701, Mon–Fri 8:00 am–4:00 pm, "please allow 2-5 business days for a response") ([traviscountytx.gov/fire-marshal/prevention/public-outreach-education](https://www.traviscountytx.gov/fire-marshal/prevention/public-outreach-education), [traviscountytx.gov/fire-marshal/wildland-fire](https://www.traviscountytx.gov/fire-marshal/wildland-fire), [traviscountytx.gov/fire-marshal/contact](https://www.traviscountytx.gov/fire-marshal/contact)).

An education coordinator plans **Campaigns** (e.g., Fire Prevention Week October 4–10, 2026, "Safe Charging Is a Superpower" per NFPA ([nfpa.org/events/fire-prevention-week](https://www.nfpa.org/events/fire-prevention-week))), drafts **Assets** (press releases, proclamations, flyers, social posts, tip sheets, lesson plans) on a **WordPress REST API–style** content workspace with the post statuses `draft → pending → publish` and automatic revisions ([developer.wordpress.org/rest-api/reference/posts](https://developer.wordpress.org/rest-api/reference/posts/)); fields inbound **OutreachRequests** (public education, partnership/tabling, SIZE evaluation) and **YouthReferrals** for the county's Youth Fire Intervention Program for ages 5–17 ([traviscountytx.gov/fire-marshal/prevention/safe](https://www.traviscountytx.gov/fire-marshal/prevention/safe)); coordinates **Partners** (school districts, libraries, HOAs, ESDs); and schedules **ProgramSessions** and **PublicEvents** (open houses, school visits, demo days, tabling) on a **Google Calendar API–style** calendar with attendee response statuses and free/busy availability checks ([developers.google.com/workspace/calendar/api/v3/reference/events](https://developers.google.com/workspace/calendar/api/v3/reference/events)). Planning follows USFA's *Public Fire Education Planning: A Five-Step Process* (risk analysis → partnerships → intervention strategy → implementation → evaluation) ([usfa.fema.gov/downloads/pdf/publications/fa-219.pdf](https://www.usfa.fema.gov/downloads/pdf/publications/fa-219.pdf)).

**Canonical flow:** `get_fire_prevention_week_theme` → `create_campaign` → `create_asset` (press release + social posts from NFPA templates) → `submit_asset`/`approve_asset` → `create_outreach_request` (school partner) → `review_outreach_request` → `check_availability` → `schedule_program_session` → `create_public_event` (open house/demo) → `complete_program_session` → `get_outreach_dashboard`.

# 3. Entities
All entities are modeled on authentic sources; citations are inline.

## 3.1 Campaign
Purpose: a seasonal outreach effort with theme, dates, target audiences, and status. Status follows the USFA five-step planning process (planning ≈ steps 1–2, active ≈ steps 3–4, complete ≈ step 5) ([USFA FA-219](https://www.usfa.fema.gov/downloads/pdf/publications/fa-219.pdf)).
- `campaign_id` (string, PK, e.g. `cmp-2026-fpw`) — unique key.
- `name` (string, required) — display name, e.g. "Fire Prevention Week 2026".
- `campaign_type` (string, required) — enum `fire_prevention_week | wildfire_preparedness | year_round_safety` (county runs FPW and wildfire programs; [safety-tips page](https://www.traviscountytx.gov/fire-marshal/prevention/safety-tips), [wildland-fire page](https://www.traviscountytx.gov/fire-marshal/wildland-fire)).
- `theme` (string, required) — NFPA campaign theme, e.g. "Charge Into Fire Safety™. Safe Charging Is a Superpower" ([nfpa.org/events/fire-prevention-week](https://www.nfpa.org/events/fire-prevention-week)).
- `fpw_year` (integer, default null) — set for `fire_prevention_week` campaigns.
- `start_date` / `end_date` (string YYYY-MM-DD, required) — campaign window; `end` after `start`.
- `key_messages` (list of string, default []) — campaign talking points.
- `target_audiences` (list of string, default []) — e.g. `families`, `k-5 students`, `older adults`, `homeowners`, `school staff`.
- `status` (string, derived) — enum `planning | active | complete`; computed from dates on read (active when today within window).
- `created_at` / `updated_at` (string, ISO datetime).

## 3.2 Asset
Purpose: a drafted campaign/outreach material. Reproduces the **WordPress REST API `post` resource** (title/content/excerpt with `raw`+`rendered`, slug, status, author, categories, tags, revisions) ([developer.wordpress.org/rest-api/reference/posts](https://developer.wordpress.org/rest-api/reference/posts/), [post-revisions](https://developer.wordpress.org/rest-api/reference/post-revisions/)).
- `asset_id` (integer, PK, e.g. 127) — server-assigned post ID.
- `campaign_id` (string, FK to Campaign).
- `asset_type` (string, required) — enum from the NFPA FPW toolkit: `press_release | proclamation | event_flyer | social_post | tip_sheet | lesson_plan | family_activity | coloring_sheet` ([nfpa.org/events/fire-prevention-week](https://www.nfpa.org/events/fire-prevention-week)).
- `title` (dict `{raw, rendered}`) — WordPress title object.
- `content` (dict `{raw, rendered, protected}`) — WordPress content object; `protected` false.
- `excerpt` (dict `{raw, rendered, protected}`) — WordPress excerpt object.
- `slug` (string) — URL slug.
- `status` (string) — WordPress post status enum `draft | pending | publish | trash` ([post-statuses](https://developer.wordpress.org/rest-api/reference/post-statuses/)).
- `type` (string) — `"post"` (WordPress type).
- `author` (string, FK to StaffMember).
- `categories` / `tags` (list of string).
- `link` (string) — public URL, e.g. `https://traviscountytx.gov/fire-marshal/prevention/news/<slug>`.
- `date`, `date_gmt`, `modified`, `modified_gmt` (string, ISO) — timestamps.
- `revisions` (list of `{id, modified, modified_gmt, author, title_raw, content_preview}`) — snapshot per update, newest first ([post-revisions](https://developer.wordpress.org/rest-api/reference/post-revisions/)).

## 3.3 Partner
Purpose: school and community partners the education section coordinates with (USFA Step 2: "Develop Community Partnerships", [FA-219](https://www.usfa.fema.gov/downloads/pdf/publications/fa-219.pdf)).
- `partner_id` (string, PK, e.g. `ptr-lago-vista-isd`).
- `name` (string, required) — e.g. "Lago Vista ISD", "Lago Vista Public Library".
- `partner_type` (string, required) — enum `school_district | school | library | senior_center | community_organization | homeowners_association | faith_organization | emergency_services_district | government`.
- `contact_name` / `contact_email` / `contact_phone` (string) — primary contact.
- `address` (string) — street address.
- `city` (string, default "Austin") — Travis County city.
- `esd_id` (string, nullable FK to ESD reference) — the Emergency Services District whose jurisdiction covers the site (campus jurisdiction matters for school visits; [Austin Fire look-up process](https://www.austintexas.gov/fire/public-safety-school-resources)).
- `audience_served` (string) — e.g. "K-5 students", "residents 55+".
- `status` (string) — enum `active | inactive | pending`; default `active`.
- `notes` (string, nullable).

## 3.4 OutreachRequest
Purpose: an inbound request for public education, partnership tabling, or a SIZE evaluation — the county's "Request Public Education" and "Partnership Opportunities" workflows ([public-outreach-education](https://www.traviscountytx.gov/fire-marshal/prevention/public-outreach-education), [zone-evaluation-request-form](https://www.traviscountytx.gov/fire-marshal/zone-evaluation-request-form)).
- `request_id` (string, PK, e.g. `OER-2026-0012`).
- `request_type` (string, required) — enum `public_education | partnership_tabling | size_evaluation | general`.
- `requester_name` / `requester_email` / `requester_phone` (string) — requester contact.
- `organization` (string) — requester's organization.
- `partner_id` (string, nullable FK to Partner).
- `program_id` (string, nullable FK to program catalog; required for `public_education`).
- `event_details` (string, nullable) — for `partnership_tabling`: event name, date, location.
- `preferred_dates` (list of string YYYY-MM-DD, default []) — requested dates (must be future).
- `estimated_audience` (integer, default 0).
- `size_evaluation_address` (string, nullable) — required for `size_evaluation` (SIZE is a property visit; [public-outreach-education](https://www.traviscountytx.gov/fire-marshal/prevention/public-outreach-education)).
- `status` (string) — enum `received | under_review | approved | declined | scheduled | delivered`; starts `received`.
- `received_at` (string, ISO) — intake timestamp.
- `response_due_at` (string, ISO) — `received_at` + 5 business days (office policy "please allow 2-5 business days for a response", [wildland-fire](https://www.traviscountytx.gov/fire-marshal/wildland-fire)).
- `decided_at` (string, ISO, nullable) — set on approve/decline.
- `notes` (string, nullable).

## 3.5 YouthReferral
Purpose: a referral into the county's **Youth Fire Intervention Program** — "a voluntary and non-punitive, one-on-one educational intervention program for youths 5-17 years old within Travis County" ([SAFE page](https://www.traviscountytx.gov/fire-marshal/prevention/safe)).
- `referral_id` (string, PK, e.g. `YFP-2026-003`).
- `youth_name` (string, required) — may be initials.
- `youth_age` (integer, required) — must be 5–17.
- `guardian_name` / `guardian_phone` / `guardian_email` (string) — guardian contact.
- `referral_source` (string, required) — enum `fire_service | school | parent_guardian | foster_group_home | law_enforcement_security | court` (referrals accepted from: Fire Service, Schools, Parents/Guardians, Foster/Group Homes, Law Enforcement/Security, Courts; [SAFE page](https://www.traviscountytx.gov/fire-marshal/prevention/safe)).
- `incident_description` (string) — circumstances of the fire-setting behavior.
- `risk_level` (string) — enum `low | moderate | high`.
- `topics` (list of string) — subset of `fire_dynamics | fire_safety_prevention | legal_consequences | decision_making | peer_influence` (Program Topics; [SAFE page](https://www.traviscountytx.gov/fire-marshal/prevention/safe)).
- `status` (string) — enum `received | contacted | session_scheduled | completed | closed`; starts `received`.
- `assigned_staff` (string, nullable FK to StaffMember).
- `notes` (string, nullable).

## 3.6 ProgramSession
Purpose: a scheduled delivery of a county workshop/presentation/service at a partner site.
- `session_id` (string, PK, e.g. `SES-2026-0041`).
- `program_id` (string, FK to program catalog).
- `request_id` (string, nullable FK to OutreachRequest; when set, request must be `approved`).
- `partner_id` (string, FK to Partner).
- `presenter` (string, FK to StaffMember) — the office presenter.
- `location` (string) — venue/address.
- `start_at` / `end_at` (string, ISO datetime, timezone America/Chicago).
- `format` (string) — enum `presentation | workshop` ("Presentations – a structured overview… Workshops – hands-on and interactive"; [public-outreach-education](https://www.traviscountytx.gov/fire-marshal/prevention/public-outreach-education)).
- `attendees_reached` (integer, default 0) — set on completion.
- `materials_distributed` (integer, default 0) — set on completion.
- `status` (string) — enum `scheduled | in_progress | completed | cancelled`; starts `scheduled`.
- `notes` (string, nullable).

## 3.7 PublicEvent
Purpose: an open-house/demo event on the education calendar. Reproduces the **Google Calendar API `events` resource** shape ([developers.google.com/workspace/calendar/api/v3/reference/events](https://developers.google.com/workspace/calendar/api/v3/reference/events)).
- `kind` (string) — `"calendar#event"`.
- `etag` (string) — server etag.
- `event_id` (string, PK, e.g. `evt_5m9q2c7p3r`).
- `status` (string) — Google Calendar status enum `confirmed | tentative | cancelled`.
- `htmlLink` (string) — calendar UI link.
- `created` / `updated` (string, RFC3339 datetime).
- `summary` (string) — title, e.g. "Fire Station 1 Open House — Smoke Alarm Demo Day".
- `description` (string, nullable).
- `location` (string, nullable).
- `event_type` (string, required) — enum `open_house | school_visit | community_tabling | demo_day` (fire departments host open houses, school visits, community events; [firerescue1 FPW guide](https://www.firerescue1.com/fire-prevention-week/fire-prevention-week-everything-you-need-to-know)); stored in `extendedProperties.private.tcEventType`.
- `start` / `end` (dict `{dateTime, timeZone}`, timeZone `America/Chicago`).
- `transparency` (string) — `opaque | transparent`.
- `visibility` (string) — `default | public | private`.
- `creator` / `organizer` (dict `{id, email, displayName, self}`).
- `attendees` (list of dict `{id, email, displayName, responseStatus, optional, resource}`) — partners/staff; `responseStatus` enum `needsAction | accepted | declined | tentative` (Google Calendar attendees schema).
- `reminders` (dict `{useDefault, overrides[]}`).
- `extendedProperties` (dict `{private, shared}`) — carries `tcEventType`, `campaignId`, `sessionId` (nullable FK to ProgramSession).
- `session_id` (string, nullable FK to ProgramSession) — links a school-visit event to the delivered session.

## 3.8 StaffMember
Purpose: education-section staff with approval capabilities and office hours.
- `staff_id` (string, PK, e.g. `STF-02`).
- `name` (string) — e.g. "K. Okafor".
- `title` (string) — enum `education_coordinator | public_information_officer | fire_inspector | community_outreach_specialist | wildland_fire_mitigation_specialist` (roles implied by the county's "Community (Public) Education personnel" within the Risk Reduction Section, [ESD page snippet](https://www.traviscountytx.gov/fire-marshal/esd)).
- `email` (string) — office email.
- `capabilities` (list of string) — e.g. `["approve_assets"]` for the Public Information Officer (only a PIO approves published campaign materials).
- `office_hours` (string) — `Monday - Friday 8:00 am - 4:00 pm` (county office hours; [contact page](https://www.traviscountytx.gov/fire-marshal/contact)).

## 3.9 ActivityLog
Purpose: append-only audit trail (same pattern as `TravisCountyFireCommRetrofit`).
- `id` (string, PK); `entity_type` (string); `entity_id` (string); `event` (string, e.g. `asset_submitted`, `request_approved`, `event_created`); `at` (string, ISO); `detail` (string, nullable).

# 4. Tools
All refusals are atomic (no state change). Common refusal keys: `NotFound` variants, `ValidationError`, `InvalidState`.

## Campaigns & assets (WordPress REST API style)
1. **list_campaigns** — `status` (string, default null). Read-only; returns campaigns (status computed from dates). No errors.
2. **get_campaign** — `campaign_id`. Returns the Campaign with derived status and linked asset counts. Refuses `CampaignNotFound`.
3. **create_campaign** — `name`, `campaign_type`, `theme`, `start_date`, `end_date`, `key_messages` (default []), `target_audiences` (default []). Validates end>start and required theme; creates with status `planning`. Refuses `ValidationError` (no campaign created).
4. **get_fire_prevention_week_theme** — `year` (default 2026). Returns the NFPA FPW theme block for that year (see Response Examples). Refuses `ThemeNotFound` for unknown years.
5. **list_asset_templates** — `asset_type` (default null). Read-only; returns NFPA FPW toolkit templates (title + body skeleton + suggested categories/tags per asset_type) ([nfpa.org FPW page](https://www.nfpa.org/events/fire-prevention-week)). Refuses `ValidationError` on unknown type.
6. **create_asset** — `campaign_id`, `asset_type`, `title` (default from template), `content` (default rendered template body with theme + key messages interpolated), `categories` (default []), `tags` (default []). Creates a WordPress-style post with status `draft`, author = current staff, `revisions.count=0`. Refuses `CampaignNotFound`, `UnknownAssetType`.
7. **get_asset** — `asset_id`. Returns the full Asset. Refuses `AssetNotFound`.
8. **update_asset** — `asset_id`, `title?`, `content?`, `excerpt?`, `slug?`, `categories?`, `tags?`. Applies changes, increments `modified`, and appends a revision snapshot. Only editable while `draft` or `pending`. Refuses `AssetNotFound`, `NotEditable` (publish/trash).
9. **submit_asset** — `asset_id`. Transitions `draft → pending` (WP "pending review"). Refuses `InvalidAssetState` unless draft.
10. **approve_asset** — `asset_id`, `reviewer` (staff_id). Transitions `pending → publish`; requires reviewer to have `approve_assets` capability (PIO). Refuses `NotPending`, `PioApprovalRequired`.
11. **reject_asset** — `asset_id`, `comment` (default null). Transitions `pending → draft` with comment logged. Refuses `NotPending`.
12. **list_assets** — `campaign_id?`, `asset_type?`, `status?`. Read-only list, newest first. Refuses `CampaignNotFound` when campaign filter unknown.
13. **get_asset_revisions** — `asset_id`. Returns the revision list. Refuses `AssetNotFound`.

## Partners
14. **list_partners** — `partner_type?`, `status?`. Read-only. No errors.
15. **get_partner** — `partner_id`. Refuses `PartnerNotFound`.
16. **create_partner** — `name`, `partner_type`, `contact_name`, `contact_email`, `contact_phone?`, `address?`, `city?`, `esd_id?`, `audience_served?`. Refuses `ValidationError`, `EsdNotFound` (unknown esd_id).
17. **update_partner** — `partner_id`, optional fields. Refuses `PartnerNotFound`.

## Requests & referrals
18. **create_outreach_request** — `request_type`, `requester_name`, `requester_email`, `requester_phone?`, `organization?`, `partner_id?`, `program_id?`, `event_details?`, `preferred_dates?`, `estimated_audience?`, `size_evaluation_address?`. Creates status `received`; sets `response_due_at = received_at + 5 business days` (office policy, [wildland-fire](https://www.traviscountytx.gov/fire-marshal/wildland-fire)); office hours `Mon–Fri 8:00–4:00` shown on the record. Refuses `ProgramRequired` (public_education without program_id), `SizeAddressRequired` (size_evaluation without address), `PastPreferredDate`, `PartnerNotFound`, `ProgramNotFound`.
19. **get_outreach_request** — `request_id`. Refuses `RequestNotFound`.
20. **list_outreach_requests** — `status?`, `request_type?`. Read-only. No errors.
21. **review_outreach_request** — `request_id`, `decision` (`approve|decline`), `notes?`. Moves `received/under_review → approved|declined`; sets `decided_at`. Refuses `RequestNotFound`, `AlreadyDecided`.
22. **create_youth_referral** — `youth_name`, `youth_age`, `guardian_name`, `guardian_phone`, `guardian_email?`, `referral_source`, `incident_description`, `topics?`, `risk_level?`. Creates status `received`. Refuses `AgeOutOfRange` (age not 5–17), `InvalidReferralSource` (source not in the county's accepted-source list, [SAFE page](https://www.traviscountytx.gov/fire-marshal/prevention/safe)).
23. **get_youth_referral** — `referral_id`. Refuses `ReferralNotFound`.
24. **list_youth_referrals** — `status?`, `referral_source?`. Read-only. No errors.
25. **update_youth_referral_status** — `referral_id`, `status` (`contacted|session_scheduled|completed|closed`), `notes?`. Enforces linear transitions `received→contacted→session_scheduled→completed` (or `closed` from any non-terminal). Refuses `ReferralNotFound`, `InvalidTransition`.

## Scheduling & delivery
26. **list_program_catalog** — `format?` (`presentation|workshop|service`). Read-only; returns the county program catalog (Reference Data). No errors.
27. **schedule_program_session** — `program_id`, `partner_id`, `presenter`, `start_at`, `end_at`, `request_id?`, `location?`, `format`. Creates status `scheduled`; when `request_id` given the request must be `approved` (sets request status `scheduled`); presenter must be free (free/busy, see 36); sessions must fall inside county office hours `Mon–Fri 8:00–4:00` and not on a county holiday. Refuses `ProgramNotFound`, `PartnerNotFound`, `PresenterBusy`, `RequestNotApproved`, `OutsideOfficeHours`, `HolidayNotAllowed`, `InvalidTimeRange`.
28. **get_program_session** — `session_id`. Refuses `SessionNotFound`.
29. **list_program_sessions** — `status?`, `program_id?`, `partner_id?`. Read-only. No errors.
30. **complete_program_session** — `session_id`, `attendees_reached`, `materials_distributed`. `scheduled → completed`, sets metrics; if linked request, sets request status `delivered`. Refuses `SessionNotFound`, `NotScheduled`.
31. **create_public_event** — `summary`, `event_type`, `start_dateTime`, `end_dateTime`, `timeZone` (default `America/Chicago`), `description?`, `location?`, `attendees?` (list of `{email, displayName}`), `session_id?`, `campaign_id?`. Creates Google-Calendar-style event status `confirmed` with creator/organizer = education section, `extendedProperties.private.tcEventType` set, attendees `responseStatus: needsAction`. Validates end>start and no county holiday (open houses may fall on weekends — no office-hour rule). Refuses `HolidayNotAllowed`, `InvalidTimeRange`, `EventConflict` (overlapping confirmed event at same location).
32. **get_public_event** — `event_id`. Refuses `EventNotFound`.
33. **list_public_events** — `status?`, `event_type?`. Read-only, ordered by start. No errors.
34. **update_public_event** — `event_id`, reschedule/rename fields. Revalidates holiday/time rules. Refuses `EventNotFound`, `HolidayNotAllowed`, `InvalidTimeRange`.
35. **cancel_public_event** — `event_id`. `confirmed/tentative → cancelled`. Refuses `EventNotFound`, `AlreadyCancelled`.
36. **check_availability** — `calendar_ids` (list of staff/venue ids), `time_min`, `time_max`. Returns Google **freebusy** response (`kind: calendar#freeBusy`, `calendars` → `busy[]`) ([developers.google.com/workspace/calendar/api/v3/reference/freebusy](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy)). Refuses `InvalidTimeRange`.
37. **invite_partner** — `event_id`, `partner_id`, `optional?` (default false). Adds attendee with `responseStatus: needsAction`; if partner already invited, refuses `AlreadyInvited`. Refuses `EventNotFound`, `PartnerNotFound`.
38. **get_outreach_dashboard** — no params. Read-only summary: counts per lifecycle for campaigns, assets, requests, referrals, sessions, events, next upcoming event, and `people_reached_ytd` (sum of completed-session attendees). No errors.

# 5. State & Rules
- **Campaign lifecycle (derived):** `planning` → `active` (today within `[start_date, end_date]`) → `complete` (today after `end_date`). Assets/events created for a campaign may only be scheduled inside its window.
- **Asset lifecycle (WordPress post statuses, [post-statuses](https://developer.wordpress.org/rest-api/reference/post-statuses/)):** `draft → pending → publish`, `pending → draft` (reject), `publish/trash` are locked against editing (`NotEditable`). Each `update_asset` appends a revision snapshot. Only the Public Information Officer (`approve_assets` capability) may approve; any other reviewer is refused `PioApprovalRequired`. Approving links the asset's public `link` for distribution.
- **OutreachRequest lifecycle:** `received → under_review → approved | declined`; `approved → scheduled` (when `schedule_program_session` links it) → `delivered` (when the session completes). Temporal rules: `response_due_at = received_at + 5 business days` (office policy "please allow 2-5 business days for a response", [wildland-fire](https://www.traviscountytx.gov/fire-marshal/wildland-fire)); requests accepted only with future preferred dates; SIZE evaluations require `size_evaluation_address` and are delivered as a property-visit session.
- **YouthReferral lifecycle:** `received → contacted → session_scheduled → completed`, with `closed` reachable from any non-terminal state. Hard gate: `youth_age` must be 5–17 and `referral_source` must be one of the county's accepted referral sources ([SAFE page](https://www.traviscountytx.gov/fire-marshal/prevention/safe)).
- **ProgramSession lifecycle:** `scheduled → in_progress → completed | cancelled`. A session linked to a request requires that request to be `approved` (`RequestNotApproved`). Sessions (presentations/workshops) must be inside county office hours `Mon–Fri 8:00 am–4:00 pm` (`OutsideOfficeHours`) and not on a county holiday; the presenter must have no conflicting calendar busy slot (`PresenterBusy`). Completion records `attendees_reached`/`materials_distributed` and marks the linked request `delivered`.
- **PublicEvent lifecycle (Google Calendar statuses):** `confirmed | tentative | cancelled`; end must be after start; events cannot be scheduled on county holidays (`HolidayNotAllowed`); overlapping confirmed events at the same location are refused (`EventConflict`). Open houses/demo days may be scheduled on weekends (stations host open houses; no office-hour gate). Attendee `responseStatus` starts `needsAction` and is advanced by `invite_partner`/acceptance simulation.
- **Cross-entity:** one `OutreachRequest` may back at most one `ProgramSession`; one `ProgramSession` may back at most one school-visit `PublicEvent` (via `session_id`). `people_reached_ytd` aggregates only `completed` sessions.
- **Temporal environment:** timezone `America/Chicago` throughout; the seeded "now" is July 15, 2026, so FPW 2026 (Oct 4–10) is a planning-stage campaign and wildfire season is active.

# 6. Reference Data
Ship as lookup tables; 10–20 entries each.

## 6.1 Program catalog (`program_id`, `name`, `format`, `duration_min`, `description`) — Travis County Fire Marshal's Office ([public-outreach-education](https://www.traviscountytx.gov/fire-marshal/prevention/public-outreach-education), [SAFE](https://www.traviscountytx.gov/fire-marshal/prevention/safe), [wildland-fire](https://www.traviscountytx.gov/fire-marshal/wildland-fire))
1. `prg-home-hardening` — Home Hardening — workshop — 90 — "step-by-step guidance on strengthening structures, managing vegetation" (roof/gutters, vents, siding, porch/deck, immediate zone 0-5 ft).
2. `prg-emergency-preparedness` — Emergency Preparedness — workshop — 90 — emergency action plan, household prep, practicing strategies.
3. `prg-wildfire-101` — Wildfire 101 — presentation — 60 — fuels, fire behavior, structure ignition, vocabulary.
4. `prg-firewise-usa` — Firewise USA® Program — presentation — 60 — neighborhood wildfire risk reduction steps.
5. `prg-size-evaluation` — SIZE (Structure Ignition Zone Evaluation) — service — 60 — on-property wildfire risk assessment with recommendations.
6. `prg-youth-fire-intervention` — Youth Fire Intervention Program — service — 60 — one-on-one intervention for youths 5–17 (Fire Dynamics; Fire Safety and Prevention; Legal Consequences; Decision Making; Peer Influence).
7. `prg-smoke-alarm-demo` — Smoke Alarm & Home Escape Demo — presentation — 45 — smoke alarm testing, placement, home escape planning.
8. `prg-community-preparedness-series` — Community Emergency Preparedness Series — workshop — 120 — three two-hour sessions: services overview, home risk assessment, Take 10 CPR, Stop the Bleed, fire extinguisher training, sheltering in place, evacuation tabletop ([Lake Travis Fire Rescue, Statesman](https://www.statesman.com/story/news/local/lake-travis-view/2019/11/07/lake-travis-fire-rescue-rolls-out-new-safety-programming/2345541007/)).

## 6.2 Fire Prevention Week themes (`year`, `dates`, `theme`) — NFPA ([nfpa.org/events/fire-prevention-week](https://www.nfpa.org/events/fire-prevention-week), [firerescue1 FPW guide](https://www.firerescue1.com/fire-prevention-week/fire-prevention-week-everything-you-need-to-know))
2026 — October 4-10 — "Charge Into Fire Safety™. Safe Charging Is a Superpower"; 2025 — October 5-11 — "Charge into Fire Safety™: Lithium-Ion Batteries in the Home"; 2024 — "Smoke Alarms: Make Them Work for You!"; 2023 — "Cooking Safety Starts with YOU. Pay Attention to Fire Prevention"; 2022 — "Fire Won't Wait, Plan Your Escape"; 2021 — "Learn the Sounds of Fire Safety"; 2020 — "Serve Up Fire Safety in the Kitchen"; 2019 — "Not Every Hero Wears a Cape. Plan and Practice Your Escape!"; 2018 — "Look. Listen. Learn."; 2017 — "Every Second Counts: Plan 2 Ways Out"; 2016 — "Don't Wait — Check the Date! Replace Smoke Alarms Every 10 Years"; 2015 — "Hear the Beep Where You Sleep".

## 6.3 Asset templates (`asset_type`, `name`, `suggested_categories`, `body_skeleton`) — NFPA FPW toolkit ([nfpa.org FPW page](https://www.nfpa.org/events/fire-prevention-week))
1. `press_release` — Sample press release template — `["public-education", "fire-prevention-week"]` — "AUSTIN, Texas — …"
2. `proclamation` — Sample proclamation template — `["public-education"]` — "WHEREAS, the week of October 4-10, 2026 is recognized as Fire Prevention Week…"
3. `event_flyer` — Customizable event flyer — `["events"]`.
4. `social_post` — Social media graphics and sample posts — `["social-media"]`.
5. `tip_sheet` — Fire Prevention Week tip sheet — `["safety-tips"]`.
6. `lesson_plan` — Adult/classroom lesson plan (30-min) — `["schools"]`.
7. `family_activity` — Family activity sheet — `["families"]`.
8. `coloring_sheet` — Kids coloring sheet — `["schools", "families"]`.

## 6.4 Travis County Emergency Services Districts (`esd_id`, `name`, `phone`, `city`) — [traviscountytx.gov/fire-marshal/esd](https://www.traviscountytx.gov/fire-marshal/esd)
1. `esd-1` Lago Vista (512) 267-3586; 2. `esd-2` Pflugerville (512) 251-2801; 3. `esd-3` Oak Hill (512) 288-5534; 4. `esd-4` Travis County Fire Control (512) 836-7566; 5. `esd-5` Manchaca (512) 282-7057; 6. `esd-6` Lake Travis Fire and Rescue (512) 266-2533; 7. `esd-8` Pedernales (512) 264-1476; 8. `esd-9` West Lake (512) 539-3400; 9. `esd-10` CE-Bar (512) 263-7390; 10. `esd-11` Travis County Fire Rescue (512) 243-3477; 11. `esd-12` Manor (512) 272-4995; 12. `esd-14` Volente (512) 258-1114.

## 6.5 School district partners (`partner_id`, `name`, `esd_id`) — real ISDs serving Travis County
1. `ptr-austin-isd` Austin ISD; 2. `ptr-round-rock-isd` Round Rock ISD; 3. `ptr-leander-isd` Leander ISD; 4. `ptr-pflugerville-isd` Pflugerville ISD (esd-2); 5. `ptr-manor-isd` Manor ISD (esd-12); 6. `ptr-del-valle-isd` Del Valle ISD; 7. `ptr-lake-travis-isd` Lake Travis ISD (esd-6); 8. `ptr-eanes-isd` Eanes ISD (esd-9); 9. `ptr-dripping-springs-isd` Dripping Springs ISD; 10. `ptr-lago-vista-isd` Lago Vista ISD (esd-1); 11. `ptr-coupland-isd` Coupland ISD.

## 6.6 Community partners (`partner_id`, `name`, `type`, `audience_served`) — real Central Texas organizations
1. `ptr-lago-vista-library` Lago Vista Public Library — library — all ages (hosted the fire truck "Touch a Truck" day, [tcesd1.org](https://www.tcesd1.org)); 2. `ptr-lake-travis-community-library` Lake Travis Community Library — library; 3. `ptr-westbank-library` Westbank Community Library District — library; 4. `ptr-lakeway-activity-center` Lakeway Activity Center — senior_center — residents 55+; 5. `ptr-steiner-ranch-poa` Steiner Ranch POA — homeowners_association — homeowners (hosted LTFR preparedness series, [Statesman](https://www.statesman.com/story/news/local/lake-travis-view/2019/11/07/lake-travis-fire-rescue-rolls-out-new-safety-programming/2345541007/)); 6. `ptr-apache-shores-poa` Apache Shores POA — homeowners_association; 7. `ptr-red-cross-cstx` American Red Cross Central & South Texas — community_organization; 8. `ptr-safe-kids-cstx` Safe Kids Central Texas (Dell Children's) — community_organization — families; 9. `ptr-tamfs` Texas A&M Forest Service — government; 10. `ptr-wildflower-center` Lady Bird Johnson Wildflower Center — community_organization — landowners (prescribed-burn education, [wildland-fire](https://www.traviscountytx.gov/fire-marshal/wildland-fire)); 11. `ptr-esd1-cert` Travis County ESD 1 CERT — community_organization — residents; 12. `ptr-capital-rotary` Rotary Club of Austin — faith/community_organization.

## 6.7 County-observed holidays (`holiday_id`, `name`, `date`) — standard federal/state holidays observed by Travis County offices
1. New Year's Day 2027-01-01; 2. MLK Day 2027-01-18; 3. Presidents' Day 2027-02-15; 4. Memorial Day 2027-05-31; 5. Juneteenth 2027-06-19 (observed); 6. Independence Day 2027-07-05 (observed); 7. Labor Day 2027-09-06; 8. Thanksgiving Day 2026-11-26; 9. Thanksgiving Friday 2026-11-27; 10. Christmas Day 2026-12-25.

## 6.8 Staff roster (`staff_id`, `name`, `title`, `capabilities`)
1. `STF-01` K. Okafor — education_coordinator — `["intake", "schedule"]`; 2. `STF-02` M. Delgado — public_information_officer — `["approve_assets"]`; 3. `STF-03` S. Whitfield — community_outreach_specialist — `["intake", "schedule"]`; 4. `STF-04` A. Chen — fire_inspector — `["present"]`; 5. `STF-05` J. Rivers — fire_inspector — `["present"]`; 6. `STF-06` R. Patel — wildland_fire_mitigation_specialist — `["present", "size_evaluation"]`.

# 7. Response Examples
Verbatim output shapes (adapted field names follow the cited APIs).

**get_fire_prevention_week_theme(2026)** — source: [nfpa.org FPW page](https://www.nfpa.org/events/fire-prevention-week) ("Use Your Charging Superpowers" messages, verbatim):
```json
{
  "year": 2026,
  "dates": "October 4-10, 2026",
  "theme": "Charge Into Fire Safety™. Safe Charging Is a Superpower",
  "focus": "Everyday charging habits that can help reduce the risk of lithium-ion battery fires and keep homes and communities safer. Plug in. Power up. Stay safe.",
  "key_messages": [
    "Use the cord and charger that came with your device or one approved by the manufacturer.",
    "Charge on a hard, flat surface like a table, desk, or bare floor.",
    "Unplug your device when it is fully charged.",
    "Charge large items like e-bikes, scooters, and power tools outside when possible. Do not block exits when charging.",
    "Stop using your device if it feels very hot, starts to swell, smells strange, leaks, smokes, or makes popping or hissing sounds.",
    "When on a plane, keep devices where you can see them while charging."
  ],
  "toolkit_resources": [
    "Printable Toolkit", "Digital & Social Media Toolkit",
    "Sample press release template", "Sample proclamation template",
    "Customizable event flyer", "Social media graphics and sample posts",
    "Fire Prevention Week tip sheet", "Family activity sheet",
    "Lesson plans", "Coloring sheet"
  ]
}
```

**create_asset(campaign_id=cmp-2026-fpw, asset_type=press_release)** — WordPress posts shape ([developer.wordpress.org/rest-api/reference/posts](https://developer.wordpress.org/rest-api/reference/posts/)):
```json
{
  "asset_id": 127,
  "campaign_id": "cmp-2026-fpw",
  "asset_type": "press_release",
  "date": "2026-07-15T10:00:00",
  "date_gmt": "2026-07-15T15:00:00",
  "modified": "2026-07-15T10:00:00",
  "modified_gmt": "2026-07-15T15:00:00",
  "slug": "travis-county-fire-marshal-announces-fire-prevention-week-2026",
  "status": "draft",
  "type": "post",
  "link": "https://traviscountytx.gov/fire-marshal/prevention/news/travis-county-fire-marshal-announces-fire-prevention-week-2026",
  "title": {
    "raw": "Travis County Fire Marshal's Office Urges Residents to 'Charge Into Fire Safety' This Fire Prevention Week",
    "rendered": "Travis County Fire Marshal's Office Urges Residents to 'Charge Into Fire Safety' This Fire Prevention Week"
  },
  "content": {
    "raw": "<p>AUSTIN, Texas — The Travis County Fire Marshal's Office reminds residents that Fire Prevention Week is October 4-10, 2026, and this year's theme is 'Charge Into Fire Safety: Safe Charging Is a Superpower.' Use the cord and charger that came with your device, charge on a hard flat surface, and unplug when fully charged.</p>",
    "rendered": "<p>AUSTIN, Texas — The Travis County Fire Marshal's Office reminds residents…</p>",
    "protected": false
  },
  "excerpt": { "raw": "", "rendered": "", "protected": false },
  "author": "STF-01",
  "categories": ["public-education", "fire-prevention-week"],
  "tags": ["lithium-ion-batteries", "safe-charging"],
  "revisions": { "count": 0 }
}
```

**approve_asset(asset_id=127, reviewer=STF-02)** — pending → publish:
```json
{
  "asset_id": 127,
  "status": "publish",
  "link": "https://traviscountytx.gov/fire-marshal/prevention/news/travis-county-fire-marshal-announces-fire-prevention-week-2026",
  "approved_by": { "staff_id": "STF-02", "title": "Public Information Officer" }
}
```

**create_outreach_request(request_type=public_education, program_id=prg-wildfire-101, partner_id=ptr-lago-vista-isd)** — source: county outreach/contact pages ([public-outreach-education](https://www.traviscountytx.gov/fire-marshal/prevention/public-outreach-education), [contact](https://www.traviscountytx.gov/fire-marshal/contact), [wildland-fire](https://www.traviscountytx.gov/fire-marshal/wildland-fire)):
```json
{
  "request_id": "OER-2026-0012",
  "request_type": "public_education",
  "requester_name": "Maria Gonzalez",
  "requester_email": "mgonzalez@lagovista.tx.schools",
  "requester_phone": "(512) 555-0148",
  "organization": "Lago Vista ISD",
  "partner_id": "ptr-lago-vista-isd",
  "program_id": "prg-wildfire-101",
  "preferred_dates": ["2026-09-24", "2026-10-01"],
  "estimated_audience": 90,
  "status": "received",
  "received_at": "2026-07-15T09:12:00-05:00",
  "response_due_at": "2026-07-22T09:12:00-05:00",
  "office_hours": "Monday - Friday 8:00 am - 4:00 pm",
  "office_contact": { "phone": "(512) 854-4621", "email": "fire.marshal@traviscountytx.gov", "address": "700 Lavaca Street, Suite 1101, Austin, TX 78701" }
}
```

**schedule_program_session(request_id=OER-2026-0012, presenter=STF-04, format=presentation)** — approved request → scheduled:
```json
{
  "session_id": "SES-2026-0041",
  "program": { "program_id": "prg-wildfire-101", "name": "Wildfire 101", "format": "presentation", "duration_min": 60 },
  "request_id": "OER-2026-0012",
  "partner": { "partner_id": "ptr-lago-vista-isd", "name": "Lago Vista ISD" },
  "presenter": { "staff_id": "STF-04", "name": "A. Chen", "title": "Fire Inspector" },
  "location": "Lago Vista High School Auditorium, 8033 Bar K Ranch Rd, Lago Vista, TX 78645",
  "start_at": "2026-09-24T09:30:00-05:00",
  "end_at": "2026-09-24T10:30:00-05:00",
  "format": "presentation",
  "attendees_reached": 0,
  "materials_distributed": 0,
  "status": "scheduled"
}
```

**create_public_event(summary=…, event_type=open_house, session_id=SES-2026-0041)** — Google Calendar events resource shape ([developers.google.com/workspace/calendar/api/v3/reference/events](https://developers.google.com/workspace/calendar/api/v3/reference/events)):
```json
{
  "kind": "calendar#event",
  "etag": "\"3412345678900000\"",
  "id": "evt_5m9q2c7p3r",
  "status": "confirmed",
  "htmlLink": "https://www.google.com/calendar/event?eid=evt_5m9q2c7p3r",
  "created": "2026-07-15T15:05:00.000Z",
  "updated": "2026-07-15T15:05:00.000Z",
  "summary": "Fire Station 1 Open House — Smoke Alarm Demo Day",
  "description": "Free open house at Travis County ESD 1 Station 1 (Lago Vista): smoke alarm demos, fire extinguisher training, and home escape planning for Fire Prevention Week.",
  "location": "20624 FM 1431, Lago Vista, TX 78645",
  "creator": { "email": "education@traviscountytx.gov", "displayName": "Travis County Fire Marshal Education Section", "self": true },
  "organizer": { "email": "education@traviscountytx.gov", "displayName": "Travis County Fire Marshal Education Section", "self": true },
  "start": { "dateTime": "2026-10-04T10:00:00-05:00", "timeZone": "America/Chicago" },
  "end": { "dateTime": "2026-10-04T14:00:00-05:00", "timeZone": "America/Chicago" },
  "transparency": "opaque",
  "visibility": "public",
  "attendees": [
    { "email": "partnerships@lagovista.lib.tx.us", "displayName": "Lago Vista Public Library", "responseStatus": "needsAction" },
    { "email": "info@tcesd1.org", "displayName": "Travis County ESD 1", "responseStatus": "needsAction" }
  ],
  "reminders": { "useDefault": true },
  "eventType": "default",
  "extendedProperties": { "private": { "tcEventType": "open_house", "campaignId": "cmp-2026-fpw", "sessionId": "SES-2026-0041" } }
}
```

**check_availability(calendar_ids=[staff/stf-04, staff/stf-01], time_min=2026-09-24T00:00:00-05:00, time_max=2026-09-24T23:59:59-05:00)** — Google freebusy response shape ([freebusy reference](https://developers.google.com/workspace/calendar/api/v3/reference/freebusy)):
```json
{
  "kind": "calendar#freeBusy",
  "timeMin": "2026-09-24T00:00:00-05:00",
  "timeMax": "2026-09-24T23:59:59-05:00",
  "calendars": {
    "staff/stf-04@traviscountytx.gov": {
      "busy": [
        { "start": "2026-09-24T08:00:00-05:00", "end": "2026-09-24T09:00:00-05:00" },
        { "start": "2026-09-24T13:00:00-05:00", "end": "2026-09-24T14:30:00-05:00" }
      ]
    },
    "staff/stf-01@traviscountytx.gov": { "busy": [] }
  }
}
```

**get_outreach_dashboard()**:
```json
{
  "campaigns": { "planning": 1, "active": 1, "complete": 0 },
  "assets": { "draft": 2, "pending": 1, "publish": 1, "trash": 0 },
  "requests": { "received": 3, "under_review": 1, "approved": 2, "declined": 0, "scheduled": 1, "delivered": 0 },
  "referrals": { "received": 2, "contacted": 1, "session_scheduled": 0, "completed": 1, "closed": 0 },
  "sessions": { "scheduled": 3, "in_progress": 0, "completed": 2, "cancelled": 0 },
  "events": { "confirmed": 2, "tentative": 1, "cancelled": 0 },
  "next_event": {
    "event_id": "evt_5m9q2c7p3r",
    "summary": "Fire Station 1 Open House — Smoke Alarm Demo Day",
    "start": { "dateTime": "2026-10-04T10:00:00-05:00", "timeZone": "America/Chicago" }
  },
  "people_reached_ytd": 1240,
  "office": {
    "phone": "(512) 854-4621",
    "email": "fire.marshal@traviscountytx.gov",
    "address": "700 Lavaca Street, Suite 1101, Austin, TX 78701",
    "hours": "Monday - Friday 8:00 am - 4:00 pm"
  }
}
```