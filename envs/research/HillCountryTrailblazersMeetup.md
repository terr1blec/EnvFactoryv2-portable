# 1. Direction

A **personal-smartphone environment that reproduces the Meetup GraphQL API** (the real platform Hill Country hiking clubs use to publish hikes and collect signups) scoped to one club — the **Hill Country Trailblazers** — so a member can browse the club's hike calendar, open hike details, **sign up for the Saturday Trailblazers Hill Country hike at Pedernales Falls State Park**, and verify or cancel their RSVP. It fills the gap for community-event **signup + calendar** (club/RSVP coordination), a domain absent from the existing set.

# 2. Overview

The environment models a hiker's smartphone acting as an OAuth-authenticated client of Meetup's GraphQL API (`https://api.meetup.com/gql-ext`, Bearer-token auth, 500-point/60s rate limit — [Meetup API Doc Introduction](https://www.meetup.com/graphql/), [api-evangelist/meetup](https://github.com/api-evangelist/meetup/blob/main/graphql/meetup-graphql.md)). Core resources: **Member** (the phone's owner, `self`), **Group** (the hiking club), **Event** (a scheduled hike, incl. the Pedernales Falls hike), **Venue** (state-park trailheads), **RSVP** (a member's signup for an event), and **Membership** (a member's status/role in the group). The club publishes recurring hikes via Meetup; the member browses them (calendar), reads details, and signs up via the `rsvp` mutation. All entity shapes and query/mutation field names below trace to Meetup's own GraphQL docs ([guide](https://www.meetup.com/graphql/guide/)) and the shipped GraphQL templates of the official `meetupr` R client ([rladies/meetupr](https://github.com/rladies/meetupr), [vignette](https://cran.r-project.org/web/packages/meetupr/vignettes/meetupr.html)).

# 3. Entities

### Member (`self` / RSVP / membership owner)
Authenticated user or any person. Purpose: identity of the phone owner and of other hikers.
Fields (from `get_self.graphql`, `get_event_rsvps.graphql`, [Meetup GraphQL guide](https://www.meetup.com/graphql/guide/)):
- `id` (string, required) — member id, e.g. `"1234"` (guide self example).
- `name` (string, required) — display name.
- `email` (string, nullable; only `self` returns it; other members' emails are `null` unless Pro email sharing — vignette: "Due to privacy settings, some member information may be limited").
- `bio` (string, default `""`).
- `member_url` (string) — profile URL (`memberUrl`).
- `member_photo` (object `{base_url}` nullable) — `memberPhoto { baseUrl }`.
- `organized_group_count` (int) — `organizedGroupCount`.
- `is_organizer`, `is_leader`, `is_member_plus_subscriber`, `is_pro_organizer` (boolean) — `self` only.
- `city`, `country`, `state` (string, nullable), `lat`, `lon` (float, nullable) — `self` only.
- `start_date` (datetime), `preferred_locale` (string, e.g. `"en-US"`) — `self` only.

### Group
The hiking club. Purpose: the container all hikes belong to; identified by unique `urlname`.
Fields (from `get_group.graphql`):
- `id` (string, required), `name` (string, required), `description` (string, markdown), `urlname` (string, required, unique — the slug after `meetup.com/`), `link` (string — group URL).
- `city` (string), `country` (string), `timezone` (string, e.g. `"America/Chicago"`), `founded_date` (datetime).
- `stats.member_count.all` (int) — total members.
- `organizer {id, name}` (object) — lead organizer.
- `key_group_photo.base_url` (string, nullable) — `keyGroupPhoto { baseUrl }`.
- `topic_category {id, name}` (object) — e.g. Outdoors & Adventure.
- `events.total_count` (int) — all events ever.

### Event
A scheduled hike on the club calendar. Purpose: the thing members browse and RSVP to.
Fields (from `get_group_events.graphql` fragment `eventFields` and guide event query):
- `id` (string, required), `title` (string, required), `description` (string, markdown), `event_url` (string — `eventUrl`, e.g. `https://www.meetup.com/hill-country-trailblazers/events/305912103/`).
- `created_time` (datetime), `status` (enum: `ACTIVE` | `PAST` | `CANCELLED` | `DRAFT` — the filter values used in `get_group.graphql`), `date_time` (ISO-8601 with offset, e.g. `"2025-02-19T19:00:00-07:00"` — guide), `duration` (ISO-8601 duration, e.g. `"PT2H"` — guide).
- `group {id, name, urlname}` (object).
- `venues[]` (list of Venue), `featured_event_photo.base_url` (string, nullable).
- `rsvps.total_count` (int) — total RSVPs; `rsvps.edges[].node.status` counts give going/waitlist breakdown (guide).
- `fee_settings` (object `{required: bool, amount: string, currency: string, accepts: string, refund_policy: {notes, days}}`, nullable) — free hikes have `required: false`.

### Venue
Meeting location of a hike (park/trailhead). Fields (from `get_group_events.graphql`): `id`, `name`, `address`, `city`, `state`, `postal_code`, `country`, `lat`, `lon`, `venue_type` (string).

### RSVP
A member's signup for an event. Purpose: the signup record the environment creates/updates.
Fields (from `get_event_rsvps.graphql` and migration guide RSVP type table: Ticket→RSVP, user→member, quantity→guestsCount):
- `id` (string, required — compound, e.g. `"1870061534!chp"` — guide).
- `member {id, name, bio, member_url, member_photo.base_url, organized_group_count}` (object).
- `guests_count` (int, default 0) — `guestsCount`.
- `status` (enum: `yes` | `no` | `waitlist` — Rsvp interface in [meetup-integration-manager](https://skillsmp.com/creators/armoin2018/ai-command-center/plugins-aicc-meetup-skills-ailey-soc-meetup); waitlist semantics per [meetup-api group thread](https://groups.google.com/g/meetup-api/c/IF743EyHZJU/m/EAo2RmwhpswJ)).

### Membership
A member's association with the club. Fields (from `get_group_members.graphql` and vignette): `id`, `name`, `member_url`, `member_photo.base_url`, plus membership `metadata {status, role, join_time, last_access_time}`. `status`: `ACTIVE` | `LEADER`; `role`: `ORGANIZER` | `COORGANIZER` | `MEMBER` (vignette output shows `LEADER/ORGANIZER`, `LEADER/COORGANIZER`, `ACTIVE/MEMBER`).

# 4. Tools

All tools are GraphQL operations against `api.meetup.com/gql-ext` ([guide auth/curl example](https://www.meetup.com/graphql/guide/)); the authenticated member is seeded as an `ACTIVE` member of the club.

| Tool | Core use case | Source operation |
|---|---|---|
| `get_self` | Establish who the phone owner is (member id, name, email) | `query { self {...} }` (`get_self.graphql`) |
| `find_groups` | Discover club identifiers by keyword/location | `groupSearch` (`find_groups.graphql`) |
| `get_group` | Club info by urlname | `groupByUrlname` (`get_group.graphql`) |
| `get_group_events` | **Calendar**: list hikes with status/date filters | `groupByUrlname.events(filter:{status, afterDateTime, beforeDateTime})` (`get_group_events.graphql`) |
| `get_event` | **Hike detail** (incl. Pedernales Falls hike) | `event(id)` (guide + `eventFields`) |
| `get_event_rsvps` | Verify signup: who is going/waitlist | `event(id).rsvps` (`get_event_rsvps.graphql`) |
| `get_group_members` | Club roster / find a hiker | `groupByUrlname.memberships` (`get_group_members.graphql`) |
| `get_my_events` | **Personal calendar**: events I'm involved in | `self.memberEvents(filter:{status})` (migration guide: hostedEvents/upcomingEvents/draftEvents → memberEvents with filters) |
| `set_rsvp` | **Sign up / change / cancel** for a hike | `rsvp` mutation, input `{eventId, response, guests}` (meetup-integration-manager: `rsvp create --event-id --response "yes" --guests 2`, `rsvp update --response "no"`) |

### Tool detail

**get_self()** → Member. Errors: `AUTH_REQUIRED`, `RATE_LIMITED`.

**find_groups(query: str, lat: float=0.0, lon: float=0.0, radius: float=1e8, max_results: int=1000)** → list of `{id, name, urlname, city, state, country, lat, lon, memberships_count, founded_date, timezone, join_mode, is_private, membership_status}`. `join_mode` ∈ `open`|`closed`|`approval` (vignette `joinMode`). Discovers the club's `urlname` (e.g. searching "hill country hiking").

**get_group(urlname: str)** → Group. Error `Group not found` when urlname invalid (vignette Common Issues).

**get_group_events(urlname: str, status: list[str]=["ACTIVE"], date_after: str|None=None, date_before: str|None=None, max_results: int=1000)** → list of Event (calendar rows). `status` values `ACTIVE`/`PAST`/`CANCELLED`/`DRAFT`; `date_after`/`date_before` are ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`, vignette) mapped to GraphQL `afterDateTime`/`beforeDateTime`.

**get_event(event_id: str)** → Event with `group`, `venues`, `rsvps.total_count`, `fee_settings`, `featured_event_photo` (guide event query).

**get_event_rsvps(event_id: str, response: str|None=None, max_results: int=1000)** → list of RSVP nodes; `response` ∈ `yes`|`no`|`waitlist` filters client-side (same filtering approach as `rsvp list --response`, per meetup-integration-manager).

**get_group_members(urlname: str, max_results: int=1000)** → list of Membership `{id, name, member_url, member_photo_base_url, status, role, join_time, last_access_time}`.

**get_my_events(status: list[str]=["UPCOMING"], max_results: int=1000)** → list of Event (member's calendar). `self.memberEvents(filter:{status})` per migration-guide rename table.

**set_rsvp(event_id: str, response: str="yes", guests: int=0)** → creates or updates the authenticated member's RSVP via `mutation rsvp(input: {eventId, response, guests})`; returns `{id, member{id,name}, status, guests_count}`. `response` ∈ `yes` | `no` (skill's `createRsvp`/`updateRsvp`). Behavior:
- `yes`: sign up; if event at capacity and waitlisting enabled, status becomes `waitlist` (per [RSVP-to-full-event thread](https://groups.google.com/g/meetup-api/c/IF743EyHZJU/m/EAo2RmwhpswJ): "Attempts to set RSVPs to 'waitlist' are treated as 'yeses'"; waitlist is assigned automatically when full). If full and waitlisting disabled → error.
- `no`: cancel/decline (idempotent).
- `guests` only valid with `yes` (vignette `guests_count`; skill `--guests 2`).
Errors: `Group not found`, `Event not found`, `RSVP closed` (event's rsvp close time passed), `Event is full` (no waitlist), `RATE_LIMITED`, `AUTH_REQUIRED`.

**Excluded (representative peripheral/admin operations from the source API):** `createEvent`/`editEvent`/`deleteEvent` and `createGroupEventPhoto`/`uploadImage` (organizer publishing workflows, guide "Publishing with GraphQL"); `proNetwork` queries, `eventRegistrationAnswers`, attendee email export (Meetup Pro network admin — guide "Collecting RSVP registration answers"); comments (removed from the current API — meetupr `get_event_comments` warning); `sendAnnouncement` (admin). The member user does not need these.

# 5. State & Rules

- **Group identity**: `urlname` is unique and is the canonical lookup key (`groupByUrlname`).
- **Event lifecycle** (`status`): `DRAFT` → `ACTIVE` (published/upcoming) → `PAST`; `CANCELLED` from any state (filter values in `get_group.graphql`). Environment seeds one `ACTIVE` Pedernales Falls hike (this Saturday), 3 more `ACTIVE` upcoming hikes, 2 `PAST`, 1 `CANCELLED`.
- **Temporal rules**: `date_time` is ISO-8601 with offset (`-05:00` for Central); `duration` is ISO-8601 (`PT4H`). `get_group_events` filters `afterDateTime`/`beforeDateTime` in UTC (`...Z`). Events sort ascending by `date_time`.
- **RSVP uniqueness & transitions**: exactly one RSVP per (event, member); `set_rsvp` upserts. Transitions: `yes`→`no`→`yes`; only a `yes` carries `guests_count`. Any transition recomputes the event's going/waitlist counts (`rsvps.total_count` and status breakdowns stay consistent).
- **Capacity & waitlist**: the event carries RSVP rules (capacity, waitlisting flag) — surfaced historically as `rsvp_rules` via `/2/events` ([meetup-api group](https://groups.google.com/g/meetup-api/c/IF743EyHZJU/m/EAo2RmwhpswJ)). Rule: when going count = capacity and waitlisting is on, a new `yes` is recorded as `waitlist`; a `no`/cancel frees a slot which the first waitlisted RSVP may claim (counts must reflect the move). When waitlisting is off, `yes` at capacity fails with `Event is full`.
- **Access control**: RSVPs require the authenticated member to be an `ACTIVE` member of the hosting group (seed the phone owner as a member; group joining is out of scope). `get_event_rsvps` may return limited member info per privacy settings (vignette).
- **Rate limiting**: 500 points/60 s; on exceed, response is `{"errors":[{"message":"Too many requests, please try again shortly.","locations":[...],"path":[...],"extensions":{"code":"RATE_LIMITED","consumedPoints":500,"resetAt":"..."}}],"data":null}` ([guide rate-limit section](https://www.meetup.com/graphql/guide/)).
- **Auth**: all operations require `Authorization: Bearer {token}`; missing/invalid token → `AUTH_REQUIRED` (vignette Common Issues; guide curl example).

# 6. Reference Data

### Venues (seed; all real Texas Hill Country parks)
| id | name | address | city | state | postal_code | country | lat | lon | venue_type |
|---|---|---|---|---|---|---|---|---|---|
| v1 | Pedernales Falls State Park | 2585 Park Road 6026 | Johnson City | TX | 78636 | us | 30.308054 | -98.257649 | park |
| v2 | Pedernales Falls Trailhead (Twin Falls) | 2585 Park Road 6026 | Johnson City | TX | 78636 | us | 30.3080 | -98.2481 | trailhead |
| v3 | Enchanted Rock State Natural Area | 16710 Ranch Rd 965 | Fredericksburg | TX | 78624 | us | 30.5066 | -98.8189 | park |
| v4 | McKinney Falls State Park | 5808 McKinney Falls Pkwy | Austin | TX | 78744 | us | 30.1794 | -97.7205 | park |
| v5 | Hamilton Pool Preserve | 24300 Hamilton Pool Rd | Dripping Springs | TX | 78620 | us | 30.3424 | -98.1269 | preserve |

(Pedernales Falls address/coords/fees verified: [TPWD Pedernales Falls](https://tpwd.texas.gov/state-parks/pedernales-falls); Twin Falls trailhead coords from TPWD trails points-of-interest table: 30.3080, -98.2481.)

### Trails at Pedernales Falls (reference table for hike descriptions; verbatim from [TPWD Trails Info](https://tpwd.texas.gov/state-parks/pedernales-falls/trails-info))
| trail_name | distance | hiking_time | difficulty |
|---|---|---|---|
| Hackenburg Loop | 1.6 mi | 1 hr | Moderate |
| Twin Falls Nature Trail | 0.5 mi | 30 min | Moderate |
| Pedernales Falls Trail System | 0.3–1.6 mi | 1 hr | Moderate |
| Cypress Mill Loop | 4.1 mi | 3.5 hrs | Moderate |
| Wolf Mountain Loop | 3.2 mi (5.5 mi round trip) | 3 hrs | Moderate |
| Jones Spring Trail | 2.6 mi | 1.5 hrs | Moderate |
| Juniper Ridge Trail | 9.7 mi | 6 hrs | Challenging |
| Madrone Trail | 4.3 mi | 2.5 hrs | Moderate |
| Horse Trail – North | 2.5 mi | 1.5 hrs | Easy |
| Horse Trail – South | 11.4 mi | 8 hrs | Moderate |

### Group
`id: "g-1001"`, `name: "Hill Country Trailblazers"`, `urlname: "hill-country-trailblazers"`, `city: "Austin"`, `country: "us"`, `timezone: "America/Chicago"`, `stats.member_count.all: 214`, `organizer: {id: "m-101", name: "Dana Whitfield"}`, `topic_category: {name: "Outdoors & Adventure"}`, `events.total_count: 156`.

### Events (seed)
| id | title | status | date_time | duration | venue | going/waitlist |
|---|---|---|---|---|---|---|
| e-7001 | **Saturday Trailblazers Hill Country hike at Pedernales Falls** | ACTIVE | next Saturday 08:00 -05:00 | PT4H | v1 | 17 going, 2 waitlist (capacity 20) |
| e-7002 | Wednesday Evening Wolf Mountain Loop | ACTIVE | +3 days 17:30 | PT3H | v1 | 8/0 (capacity 15) |
| e-7003 | Twin Falls Nature Trail & Falls Overlook | ACTIVE | +10 days 09:00 | PT1H30M | v2 | 11/0 (capacity 12) |
| e-7004 | Cypress Mill Loop River Crossing | ACTIVE | +17 days 08:30 | PT3H30M | v1 | 6/0 (capacity 12) |
| e-7005 | Juniper Ridge Challenge Ride/Hike | PAST | -7 days 07:00 | PT6H | v1 | 9/0 |
| e-7006 | Jones Spring History Hike | PAST | -14 days 09:00 | PT1H30M | v1 | 13/0 |
| e-7007 | (cancelled) Madrone Trail Scout | CANCELLED | +2 days 08:00 | PT2H30M | v1 | 4/0 |

The flagship event's description cites real park facts: "Follow the Pedernales River over layered limestone steps; $6 day-use fee (13+); park gates close 10 p.m.–8 a.m.; trails close in weather — call ahead" ([TPWD](https://tpwd.texas.gov/state-parks/pedernales-falls)).

### Members (seed roster, `get_group_members`)
`m-101` Dana Whitfield (LEADER/ORGANIZER, joined 2016-03-12), `m-102` Marco Reyes (LEADER/COORGANIZER), `m-103` Priya Nair, `m-104` Josh Brantley, `m-105` Elena Vasquez, `m-106` Sam Okafor, `m-107` Rachel Kim, `m-108` Tom Lindqvist, `m-109` Ana Delgado, `m-110` Chris Porter, `m-111` Ling Zhou, `m-112` Ben Hartman (ACTIVE/MEMBER). **The phone owner = `m-103` Priya Nair** (the authenticated `self`).

# 7. Response Examples

**`get_self` — verbatim success** ([guide](https://www.meetup.com/graphql/guide/)):
```json
{ "data": { "self": { "id": 1234, "name": "Cool Developer" } } }
```
Environment fixture (fields from `get_self.graphql`): `{ "data": { "self": { "id": "m-103", "name": "Priya Nair", "email": "priya.nair@example.com", "isOrganizer": false, "isLeader": false, "isMemberPlusSubscriber": false, "isProOrganizer": false, "bio": "Weekend hiker, loves Hill Country canyons.", "city": "Austin", "country": "us", "state": "TX", "lat": 30.2672, "lon": -97.7431, "startDate": "2019-04-02T15:00:00.000Z", "preferredLocale": "en-US", "memberUrl": "https://www.meetup.com/members/103" } } }`

**`get_event` — verbatim response shape** ([guide event query](https://www.meetup.com/graphql/guide/)):
```json
{ "data": { "event": {
  "title": "Testing API things 1",
  "eventUrl": "https://www.meetup.com/whiskey-wednesdays/events/305912103/",
  "description": "",
  "dateTime": "2025-02-19T19:00:00-07:00",
  "duration": "PT0S",
  "eventHosts": [ { "memberId": "246752233", "name": "Test" } ],
  "featuredEventPhoto": { "id": "495693322", "baseUrl": "https://secure-content.meetupstatic.com/images/classic-events/" },
  "group": { "id": "6622782", "name": "Whiskey Wednesdays", "urlname": "whiskey-wednesdays" },
  "rsvps": { "edges": [ { "node": { "id": "1870061534!chp", "member": { "name": "Vadim Vlasenko (test)" } } } ] }
} } }
```

**`get_event_rsvps` — verbatim RSVP edges** (guide RSVP example):
```json
{ "data": { "proNetwork": { "eventsSearch": { "totalCount": 12,
  "edges": [ { "node": { "id": "278461755", "rsvps": { "edges": [
    { "node": { "id": "1874780639!chp", "member": { "name": "test test (test)", "email": "email@meetup.com" } } } ] } } } ] } } } }
```
Environment fixture shaped by `get_event_rsvps.graphql` for the Pedernales hike: `{ "data": { "event": { "id": "e-7001", "title": "Saturday Trailblazers Hill Country hike at Pedernales Falls", "dateTime": "...T08:00:00-05:00", "rsvps": { "totalCount": 19, "edges": [ { "node": { "id": "rsvp-7001-m103!chp", "member": { "id": "m-103", "name": "Priya Nair", "bio": "Weekend hiker...", "memberUrl": "https://www.meetup.com/members/103", "memberPhoto": { "baseUrl": "..." }, "organizedGroupCount": 1 }, "guestsCount": 1, "status": "yes" } }, { "node": { "id": "rsvp-7001-m101!chp", "member": { "id": "m-101", "name": "Dana Whitfield" }, "guestsCount": 0, "status": "yes" } } ] } } } }`

**`get_group_events` — calendar row** (shape from `get_group_events.graphql` `eventFields` fragment; `rsvps` count via `rsvps(first:1){totalCount}`):
```json
{ "data": { "groupByUrlname": { "id": "g-1001", "name": "Hill Country Trailblazers", "events": { "totalCount": 4, "edges": [ { "node": {
  "id": "e-7001", "title": "Saturday Trailblazers Hill Country hike at Pedernales Falls",
  "eventUrl": "https://www.meetup.com/hill-country-trailblazers/events/e-7001/",
  "createdTime": "2025-05-01T14:30:00.000Z", "status": "ACTIVE", "dateTime": "2025-06-07T08:00:00-05:00", "duration": "PT4H",
  "description": "Follow the Pedernales River over layered limestone steps at Pedernales Falls State Park...",
  "group": { "id": "g-1001", "name": "Hill Country Trailblazers", "urlname": "hill-country-trailblazers" },
  "venues": [ { "id": "v1", "name": "Pedernales Falls State Park", "address": "2585 Park Road 6026", "city": "Johnson City", "state": "TX", "postalCode": "78636", "country": "us", "lat": 30.308054, "lon": -98.257649, "venueType": "park" } ],
  "rsvps": { "totalCount": 19 },
  "featuredEventPhoto": { "baseUrl": "https://secure-content.meetupstatic.com/images/classic-events/" },
  "feeSettings": { "required": false, "amount": "0", "currency": "USD", "accepts": "none", "refundPolicy": { "notes": "", "days": 0 } }
} } ] } } } }
```

**`set_rsvp` — mutation contract** (CLI from [meetup-integration-manager](https://skillsmp.com/creators/armoin2018/ai-command-center/plugins-aicc-meetup-skills-ailey-soc-meetup); GraphQL mutation + RSVP object fields per migration guide):
```
Mutation:   mutation rsvp(input: { eventId: "e-7001", response: "yes", guests: 1 }) { rsvp { id member { id name } status guestsCount } }
CLI form:   npm run rsvp create --event-id "e-7001" --response "yes" --guests 2
            npm run rsvp update --event-id "e-7001" --response "no"
Rsvp shape: { id, eventId, memberId, memberName, response: "yes" | "no" | "waitlist", guests, updated }
```

**Rate-limit error — verbatim** ([guide](https://www.meetup.com/graphql/guide/)):
```json
{ "errors": [ { "message": "Too many requests, please try again shortly.", "locations": [ { "line": 2, "column": 3 } ], "path": [ "event" ], "extensions": { "code": "RATE_LIMITED", "consumedPoints": 500, "resetAt": "2021-12-12T18:37:51.644Z" } } ], "data": null }
```

**Excluded admin mutation (reference only) — verbatim createEvent** ([guide](https://www.meetup.com/graphql/guide/)):
```json
mutation($input: CreateEventInput!) { createEvent(input: $input) { event { id } errors { message code field } } }
{ "data": { "createEvent": { "event": { "id": "278472065" }, "errors": [] } } }
```