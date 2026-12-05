1. **Direction** — **EventCalendar**, the Elmridge Running Club organizer's schedule-of-record. The RunningClub ecosystem already has the runner's log (RunnerLog) and the goal-and-summary desk (GoalBoard), but nothing publishes the dated club sessions, time trials and races that the coach must cite; EventCalendar is that upstream, organizer-owned schedule and the issuer of the event reference.

2. **Overview** — One signed-in operator, the club organizer, works a calendar of dated events: she stages a draft, publishes it as revision 1 (which issues the opaque `event_reference`), amends date, local start time, venue, session plan, distance or entry deadline as further numbered revisions, cancels and reinstates without deleting anything, closes race/time-trial entry, and serves a public-safe schedule plus a by-reference readback that the coach cites. The two connected workflows are (a) *publish the Thursday 23 July track session and the 4 October Elmridge Harvest 10K so the coach can cite them*, and (b) *amend or cancel one of those events and have the same reference resolve to the new state while every earlier revision stays readable*.
   Source basis and limitation: no vendor is supplied for this member, so the semantics are grounded in the published iCalendar/iTIP standards — **RFC 5545** (`VEVENT`: `UID`, `DTSTAMP`, `DTSTART;TZID=`, `LOCATION`, `SUMMARY`, `SEQUENCE`, `STATUS` of `TENTATIVE`/`CONFIRMED`/`CANCELLED`, `LAST-MODIFIED`) and **RFC 5546** (iTIP `REQUEST`/`CANCEL` methods, where each modification increments `SEQUENCE`, a `CANCEL` carries a higher `SEQUENCE` than the request it cancels, and a receiver must ignore any update whose `SEQUENCE` is not higher) — plus the documented shape of the **Google Calendar API v3 Events resource** (`events.insert/get/list/patch`, `status`, `sequence`, `start.dateTime` + `start.timeZone`, `location`, `etag`, `nextPageToken`, `showDeleted`, and the `404`/`410`/`412` error behaviour). EventCalendar is **not** a Google Calendar tenant and does not speak that wire format; field names below are grounding, not a contract. Registration deadline is a club race-entry business fact with no claimed vendor field (the nearest adjacent concept, Eventbrite v3 ticket-class `sales_end`, is a ticketing field and is deliberately not adopted).
   Scope exclusions: no entrants, entries, fees, payments, results, timings, reminders, coaching plans or member data live here; the organizer publishes the deadline only. No recurring-series expansion (see State & Rules, adaptation A1).

3. **Entities** — *(all names below are grounding/proposed; Draft owns final local models, ID allocation and status layout, subject to the fixed handoff key `event_reference`.)*

   **ClubEvent** — the schedule-of-record identity of one dated club session, time trial or race; owner of the event reference; never holds schedule detail itself, which lives on its revisions.
   - `event_reference` — opaque, short, human-quotable, unique club-wide; **issued at first publication only**, never re-issued, never changed by any revision, never reused for a different event (maps to RFC 5545 `UID` / Google `id`). Drafts have no event reference and therefore cannot be cited downstream.
   - `event_kind` — closed catalogue: `club_session` | `time_trial` | `race`.
   - `season_block_code` — reference to SeasonBlock (`SUM2026`, `AUT2026`).
   - `lifecycle_status` — proposed closed set `draft` | `published` | `cancelled` | `retired`. "Past" is **derived** from the current revision's start instant, never a status (adaptation, not a source vocabulary).
   - `current_revision_number` — integer ≥ 1 after publication; always the highest published revision (RFC 5546 `SEQUENCE` ordering).
   - `created_at_utc`, `updated_at_utc` — instants; rendered in America/New_York.

   **EventRevision** — one immutable published version; the only carrier of schedule detail.
   - `event_reference` + `revision_number` (unique pair), `published_at_utc`.
   - `revision_status` — `confirmed` | `cancelled` (optionally `tentative` if Draft wants a provisional publish); RFC 5545 `STATUS` restricted to the VEVENT vocabulary.
   - `local_date` (calendar date), `start_local_time` (HH:MM, 24-hour), `end_local_time` **or** `duration_minutes`; `time_zone` = `America/New_York` (IANA), `utc_offset` = `-04:00`. US daylight time ends 1 November 2026, so **every** date in the summer block and the 4 October race is EDT (UTC−4); the offset is a fixed attribute of this season, not a stored per-event choice.
   - `venue_code` (reference to Venue) + `location_detail` (nullable meeting point inside the venue) + rendered `location_text`.
   - `title` (RFC 5545 `SUMMARY` equivalent).
   - `session_focus` — nullable free text: the organizer's published plan for the session or route ("Track session — 8×400 m, spikes optional", "Easy 8K, Mill Pond loop"). This is the organizer's plan; the coach's *adjusted* workout is recorded in CoachDesk, not here.
   - `distance_km` — decimal ≥ 0, nullable; **required** for `time_trial` and `race`, optional for `club_session`. Kilometres only; no miles field, no conversion.
   - `registration_deadline_local` — nullable local date+time in the same zone; **must be strictly earlier than the start instant**; required for `race`, optional for `time_trial`, must be null for `club_session`. Derived read-only `registration_state` = `not_applicable` | `open` | `closed`, computed from the deadline against current local time — never an independently editable flag.
   - `public_notes` (nullable, safe for the public schedule) vs `organizer_notes` (nullable, internal, excluded from the public projection).
   - `reason_code` (closed catalogue), `change_summary` (short free text), `supersedes_revision_number` (null on revision 1).

   **EventActivity** — append-only audit row: `activity_kind` (`draft_created` | `draft_updated` | `draft_discarded` | `published` | `revised` | `cancelled` | `reinstated` | `registration_closed` | `retired`), `event_reference` (null for drafts), `revision_number` (null for drafts), `occurred_at_utc`, `reason_code`, `note`.

   **Venue** — reference data, organizer-maintained: `venue_code`, `name`, `street_address`, `municipality` (all "Elmridge, MA"), `facility_kind` (`track` | `road` | `trail` | `fairground`), `default_meeting_point`, `notes` (lights, parking, curfew).

   **SeasonBlock** — `code`, `name`, `start_date`, `end_date`, `typical_slots` (e.g. "Thu 18:30 track, Sat 08:00 long run").

4. **Tools** — capabilities the operator needs; local names, parameters, defaults and envelopes are Draft's. Each is an adaptation of the documented operations named in parentheses, executed against local state.

   *Discovery and reference*
   - Reference read: closed catalogues, venues, season blocks, the timezone/offset rule, unit rules and the deadline/registration rule in one call (no direct source endpoint; local equivalent of iCalendar component property registries).
   - List events by local date window, `event_kind`, lifecycle status and season block, with paging; excludes drafts and (by default) cancelled/retired rows unless asked (`events.list` with `timeMin`/`timeMax`/`showDeleted`/`pageToken`; Google's default `maxResults` is 250 and `orderBy=startTime` requires `singleEvents=true`, neither of which is binding here).
   - Get one event by `event_reference`: identity, lifecycle status, current revision number, the full current revision, and whether the start has passed. This is the call CoachDesk makes with the reference it cites; it must succeed for cancelled and retired events too, returning the cancelling revision (`events.get`; note that Google returns `404 notFound` for an unknown id and `410 gone` for a deleted one — EventCalendar never deletes, so only `not_found` applies).
   - List an event's revisions in descending `revision_number` with full per-revision snapshots and reason codes (iTIP `SEQUENCE` history).
   - Public-safe schedule read: date, local start time, title, `event_kind`, venue and location text, `distance_km`, `registration_deadline_local`, `registration_state`, `public_notes`, current revision number and lifecycle status only — no `organizer_notes`, no drafts, no cancelled rows unless explicitly requested.
   - Venue/slot conflict check (preview, no writes): given venue, local date, start time and duration, list overlapping non-cancelled, non-retired events at that venue (club practice; precedent in the ecosystem's venue-availability reads; not a vendor endpoint).

   *Draft stage (no event reference yet)*
   - Create a draft with kind, season block, title, local date, start local time, duration or end time, venue, location detail, session focus, distance, entry deadline, public and organizer notes. Refuses a start instant in the past, a deadline not strictly before start, a deadline on a `club_session`, or a missing distance on a `time_trial`/`race`.
   - Update a draft (same field set, same validations).
   - Discard a draft — removes an unsent draft; no event reference is consumed.

   *Publication and lifecycle*
   - Publish a draft: allocates the `event_reference`, creates revision 1 with `revision_status=confirmed`, stamps `published_at_utc`, refuses on the validations above and on a venue/time overlap with another live event (`events.insert`; iTIP `REQUEST` at `SEQUENCE:0`). Returns the reference the coach will cite.
   - Revise a published event: requires `expected_revision`; writes revision N+1 superseding N, with a `reason_code` and `change_summary`; the prior revision stays readable. Refuses a stale `expected_revision` (the Google `412 precondition failed` / iTIP "ignore lower SEQUENCE" equivalent) and returns the current revision and values; refuses date/time changes once the start has passed; re-validates deadline, distance and venue overlap (`events.patch`, iTIP `REQUEST` at `SEQUENCE:N+1`).
   - Cancel a published event: requires `expected_revision` and a cancellation reason code plus note; writes a new revision with `revision_status=cancelled`; identity, earlier revisions and the reference remain readable so CoachDesk and ReminderDesk see the cancellation (iTIP `CANCEL` with a higher `SEQUENCE`; explicitly **not** Google's `events.delete`, which removes the event and makes later reads fail with `410`).
   - Reinstate a cancelled event: requires `expected_revision`; writes a `confirmed` revision with a higher number; refuses when the event's current start has already passed unless the same call also moves it to a future date/time.
   - Close registration early: requires `expected_revision`; writes a revision whose `registration_deadline_local` becomes the current local instant (reason `ENTRY_CLOSED_EARLY`), preserving the original deadline in history; reopening is another revision setting a future deadline. Refused for `club_session` and for an already-past start. *(Simulation adaptation; no source field.)*
   - Retire an event: terminal, only when cancelled or already past; keeps the event and all revisions readable but removes it from the public schedule and from conflict checks.

   *Audit*
   - List activity rows by subject reference, activity kind and time window.

5. **State & Rules** — each stated once; `S` = grounded in a source standard, `A` = simulation adaptation/choice, `?` = unresolved.

   - **Publication gate (A/S).** A revision may be published only with kind, title, local date, start local time, a resolvable venue, and — for `time_trial`/`race` — `distance_km`; a `race` also needs `registration_deadline_local`. Publishing computes the start instant from `local_date` + `start_local_time` + `America/New_York` and **refuses a start at or before current time** (the initial instant is Mon 20 Jul 2026 10:00 EDT). Drafts are unsent local records: they carry no `event_reference`, are absent from every read the coach or public schedule makes, and discarding one leaves no published trace (S: iTIP publishes only on `REQUEST`; Google assigns `id` at insert).
   - **Reference identity (S).** `event_reference` is minted once at first publication and is immutable for the life of the event, across every revision, cancellation, reinstatement and retirement — the RFC 5545 `UID` rule. It is never reused for a different date, venue or kind of event; a mistakenly created duplicate gets its own reference and is then cancelled, not deleted.
   - **Revision ordering and staleness (S).** The effective schedule for an event is always its highest `revision_number`. Every mutating call carries `expected_revision`; a mismatch is refused with the current revision number and current values, and nothing is written (RFC 5546: a receiver must not apply an update whose `SEQUENCE` is not higher; Google's `If-Match`/`412` analogue). Two operators cannot fork an event into two "revision 2"s.
   - **Amendment vs cancellation (S/A).** Any schedule or content change — date, start time, duration, venue, location detail, title, session focus, distance, entry deadline, notes — is a new numbered revision with a `reason_code` and `change_summary`; earlier revisions stay readable forever. Cancellation is a *state of the current revision*, not a deletion: after cancellation `get`-by-reference must still resolve, must report `cancelled`, and must expose the cancelling revision's reason. Reinstatement is another revision; a cancelled event is never un-cancelled by rewriting history.
   - **Temporal boundaries (A).** A cancelled or retired event can never be a planning basis again unless reinstated with a future start. Once an event's start instant has passed, its date/time/venue may no longer be revised (late corrections to a past event are confined to cancellation and retirement); cancellation after the fact is allowed and is the normal path for a weather-stopped session. Registration deadline must be strictly before the start instant in every revision.
   - **Registration state (A).** `registration_state` is always derived: `not_applicable` when no deadline exists, `closed` when the deadline instant is at or before current time, else `open`. There is no independent open/closed flag that could contradict the published deadline; closing early is a visible revision (see Tools).
   - **Venue overlap (A).** Publication and date/time/venue revisions are refused when the proposed interval overlaps another `published` event at the same `venue_code`; a preview check exists so the organizer can see the clash before writing. Refusal is recoverable by changing venue or time, or by cancelling the other event first. No buffer beyond simple overlap is assumed — Draft may add one, but it must not silently permit an overlap.
   - **Correction coverage (A).** Mistaken inputs to cover explicitly: wrong year in `local_date` (e.g. 2027 for 2026) → date revision with `DETAIL_CORRECTION`/`RESCHEDULE_DATE`; wrong venue code → `VENUE_CHANGE`; wrong start time → `RESCHEDULE_TIME`; duplicated publication of the same session → `CANCELLATION_DUPLICATE` on the newer reference; publication of an event that should never have existed → `CANCELLATION_PUBLISHED_IN_ERROR`; a wrong event cited by mistake downstream is corrected by the citer, not by re-pointing this reference. An unsent draft that is wrong is simply updated or discarded.
   - **Season and target facts (fixed).** Summer block 20 July–30 August 2026; the next track session is Thursday 23 July 2026 at 18:30 at the Elmridge track; the time trial is Saturday 8 August 2026; the target race is the **Elmridge Harvest 10K on Sunday 4 October 2026**, whose reference GoalBoard's goal version cites. All dates are local America/New_York and, in this season, UTC−4.
   - **A1 — no recurrence expansion (A).** RFC 5545 would let a weekly track series be one `VEVENT` with `RRULE` and per-occurrence `RECURRENCE-ID` overrides; here each dated occurrence is published as its own ClubEvent so each carries its own stable `event_reference` for CoachDesk to cite. Consequence: an organizer cancelling "the rest of the series" cancels each occurrence individually.
   - **Downstream obligations this member does not enforce (boundary).** EventCalendar only publishes and serves; it does not know whether the coach cited it or whether a reminder went out. It must, however, keep a cancelled or revised event resolvable by the same reference so CoachDesk can refuse to cite a cancelled event and ReminderDesk can stop publishing a reminder for it.
   - **? Unresolved.** The concrete `event_reference` value for the Harvest 10K must equal the `target_event_reference` carried on GoalBoard's opening goal version; EventCalendar is the issuer, so its seed should use whatever value GoalBoard's fixture already cites (proposed format `EVT-2026-0004`) — a build-time alignment item, not a rule conflict. Also unresolved: whether Draft exposes a `tentative` publish state and whether `duration_minutes` or `end_local_time` is canonical (choose one; keep both consistent).

6. **Reference Data** — small, organizer-maintained; each table needs a few rows, not a fixture database.

   **Venue** (needed by publication, the conflict check, and every location readback; keeps `location_text` from drifting):

   | venue_code | name | address | facility_kind | default_meeting_point |
   |---|---|---|---|---|
   | TRACK-ELM | Elmridge High School Track | 45 Ridge Street, Elmridge, MA | track | North gate by the equipment shed |
   | COMMON-ELM | Elmridge Common | Main Street & Maple Avenue, Elmridge, MA | road | Bandstand |
   | MILLPOND | Mill Pond Loop | Mill Pond parking lot, Elmridge, MA | trail | Lot entrance kiosk |
   | FAIR-HARVEST | Elmridge Harvest Fairgrounds | 1200 County Road, Elmridge, MA | fairground | Grandstand steps |

   **SeasonBlock**: `SUM2026` "Summer session block" 2026-07-20 → 2026-08-30, typical slots "Thu 18:30 track, Sat 08:00 long run"; `AUT2026` "Autumn build to Harvest 10K" 2026-08-31 → 2026-10-04.

   **event_kind**: `club_session`, `time_trial`, `race` (closed; the three kinds the responsibility names).

   **Revision reason codes** (closed): `RESCHEDULE_DATE`, `RESCHEDULE_TIME`, `VENUE_CHANGE`, `ROUTE_CHANGE`, `SESSION_PLAN_UPDATE`, `ENTRY_DEADLINE_CHANGE`, `ENTRY_CLOSED_EARLY`, `DETAIL_CORRECTION`, `CANCELLATION_WEATHER`, `CANCELLATION_DUPLICATE`, `CANCELLATION_PUBLISHED_IN_ERROR`, `REINSTATEMENT`, `RETIREMENT`.

   **Prerequisite opening records** (published before the initial instant, each at revision 1 unless noted; references illustrative): `EVT-2026-0001` club_session Thu 2026-07-23 18:30–19:45 TRACK-ELM "Track session — 8×400 m"; `EVT-2026-0002` club_session Sat 2026-07-25 08:00 COMMON-ELM "Easy 8K social run" 8.0 km; `EVT-2026-0003` time_trial Sat 2026-08-08 09:00 MILLPOND 5.0 km, entry deadline Thu 2026-08-06 18:00; `EVT-2026-0004` race Sun 2026-10-04 09:00 FAIR-HARVEST "Elmridge Harvest 10K" 10.0 km, entry deadline Fri 2026-09-25 23:59 — **this is the reference GoalBoard's goal cites**; plus the remaining Thursday track sessions and Saturday long runs of `SUM2026` at the organizer's discretion. One draft (e.g. an unconfirmed August hill session) is legitimate opening state. At the initial instant no event has been revised, cancelled or retired.

7. **Response Examples** — **limitation:** no vendor API is assigned to this member, so there is no authoritative response envelope for EventCalendar's own wire shape; local record, list, pagination and error JSON are Draft's. The two verified shapes below are the *source* semantics EventCalendar's fields are grounded in; values are illustrative and must not be treated as seeded fixtures.

   *Google Calendar API v3 `events.get` — Events resource (documented shape):*
   ```json
   {
     "kind": "calendar#event",
     "etag": "\"3456...\"",
     "id": "abc123opaque",
     "status": "confirmed",
     "summary": "Track session — 8×400 m",
     "location": "Elmridge High School Track, 45 Ridge Street, Elmridge, MA",
     "start": { "dateTime": "2026-07-23T18:30:00-04:00", "timeZone": "America/New_York" },
     "end":   { "dateTime": "2026-07-23T19:45:00-04:00", "timeZone": "America/New_York" },
     "sequence": 1,
     "created": "2026-07-01T12:00:00.000Z",
     "updated": "2026-07-20T14:00:00.000Z"
   }
   ```
   Consequential details: `id` is stable across updates while `etag`/`updated` change; `status` is one of `confirmed`/`tentative`/`cancelled`; `sequence` is an integer incremented per modification; `start` carries both an offset-bearing `dateTime` and an IANA `timeZone` (a wall-clock time without a zone is not a valid start). Unknown id → `404 notFound`; deleted event → `410 gone`; failed `If-Match` precondition → `412 preconditionFailed`.

   *Google Calendar API v3 `events.list` — collection envelope (documented shape):* `kind: "calendar#events"`, `summary`, `timeZone`, `updated`, `items: [ …Events… ]`, and `nextPageToken` when more pages exist (default `maxResults` 250); `showDeleted` controls whether cancelled events appear.

   *RFC 5545 `VEVENT` — the property semantics the revision model mirrors (illustrative only):*
   ```
   BEGIN:VEVENT
   UID:evt-2026-0001@elmridgerunningclub
   DTSTAMP:20260720T140000Z
   DTSTART;TZID=America/New_York:20260723T183000
   DTEND;TZID=America/New_York:20260723T194500
   SUMMARY:Track session — 8×400 m
   LOCATION:Elmridge High School Track
   SEQUENCE:1
   STATUS:CONFIRMED
   LAST-MODIFIED:20260720T140000Z
   END:VEVENT
   ```
   `UID` never changes across revisions; `SEQUENCE` orders them; `STATUS:CANCELLED` (delivered via iTIP `CANCEL` with a higher `SEQUENCE`) marks the event cancelled **without removing the UID** — the reason EventCalendar cancels rather than deletes.