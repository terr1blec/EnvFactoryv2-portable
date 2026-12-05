## 1. Direction

**DemoCalendar** — the appointment coordinator's demo-scheduling desk inside the SalesOffice ecosystem for Marlow Equipment (Spokane, WA): it publishes the office's demo appointment types and the coming week's America/Los_Angeles availability, books a showroom/virtual/site-survey demo against one opportunity reference and one contact reference, and records reschedules, cancellations, attendance and no-shows that DealDesk later relies on as demo evidence.

## 2. Overview

One signed-in operator (the appointment coordinator, working alongside the rep who supplies the references) publishes bookable inventory, then books and works demos. The two connected workflows are (a) *publish inventory → book a demo for an opportunity+contact, choosing the confirmation channel from the contactability facts already on file* and (b) *reschedule / cancel / record attendance or no-show, then answer whether one exact appointment reference is citable as the attended demo a deal rests on*.

**Source product/version.** The scheduling model is grounded in **Calendly API v2** (`https://api.calendly.com`, reference at developer.calendly.com/api-docs — *Event Types*, *Event Type Available Times*, *Scheduled Events*, *Invitees*, *Invitee No-Show*, *Cancellation*), which is the closest documented public contract for "appointment types with a duration and a location kind → bookable start times → a scheduled event with an invitee → cancellation object → no-show marking → reschedule linkage via `old_invitee`/`new_invitee`". Calendly has **no notion of an opportunity or a CRM contact record, and no operator-published slot inventory** (it derives availability from host availability schedules); those parts are labelled adaptations below.

**Scope and exclusions.** In scope: appointment types, availability windows, the booking of record with its opportunity/contact binding and frozen confirmation basis, reschedule chain, cancellation, attendance/no-show, audit trail, and the citable-evidence read DealDesk consumes. Out of scope: opportunity/account records (AccountBook), consent ownership and contactability computation (CampaignRoster — this desk only holds a received read), discount terms, approval bands, close-won and the handoff package (DealDesk), fulfillment cases (FulfillmentDesk), real outbound confirmation sending (channel is recorded, sending is simulated), real conferencing provisioning, and any external calendar sync.

## 3. Entities

### AppointmentType — the published demo product (source: Calendly *Event Type*)
Owned by this desk; published once and retired, never edited in place for duration. Fields: `appointment_type_reference` (local stable id; map to the source `uri`/`slug` for traceability), `name`, `duration_minutes` (integer minutes; source `duration`, with `duration_type: "fixed"` — Calendly's variable-duration `durations` list is not used), `location_kind` + `location_detail` (see Reference Data), `booking_method` (`"instant"` in source; a desk-level booking still requires an operator action here), `timezone: "America/Los_Angeles"`, `description`, `active` (source `active`), `published_at`, `retired_at`, `retirement_reason`. Consequential: duration and location kind are what every booking and every slot inherits.

### AvailabilityWindow — bookable capacity (local adaptation)
Not a Calendly resource. One window is a start instant of one appointment type, with a derived end instant (`start + duration_minutes`), an assigned host (the rep who will run the demo), and a room/location detail. Fields: `window_reference`, `appointment_type_reference`, `starts_at_utc`, `ends_at_utc`, `starts_at_local`, `ends_at_local`, `local_date`, `time_zone`, `duration_minutes`, `location_kind`, `location_detail`, `host_reference`/`host_email`/`host_name`, `window_status` (`open` | `booked` | `withdrawn`), `booking_reference` (set while `booked`), `published_at`, `withdrawn_at`, `withdrawal_reason`, `source_note`. All instants are stored in UTC and displayed in `America/Los_Angeles` (PDT, UTC−7 on the fixture date); this mirrors Calendly's `start_time` (UTC) in the API and the event type's `timezone` for display.

### DemoAppointment — the booking of record (source: Calendly *Scheduled Event* + *Invitee*)
One row per booked demo, carrying the source pair `scheduled_event` + `invitee` (Calendly models the meeting as a scheduled event and the customer as an invitee with `invitees_counter.limit` 1). Fields:
- identity/links: `appointment_reference` (local; maps to the source scheduled-event URI + invitee URI), `appointment_type_reference`, `window_reference`
- binding (local adaptation): `opportunity_reference`, `contact_reference`, `organization_reference` (carried through from the opportunity read), `host` (`event_memberships[]` user email/name)
- timing/location: `starts_at_utc`, `ends_at_utc`, `starts_at_local`, `ends_at_local`, `duration_minutes`, `time_zone`, `location_kind`, `location_detail` (source `location: {type, location}`; a virtual demo uses a locally issued join detail under `location_kind: "custom"`)
- confirmation basis (local adaptation): `confirmation_channel` (`email` | `phone`), `contactability_read_reference`, `contactability_read_at`, `contactable_channels_at_booking`
- status: `appointment_status` (`scheduled` | `rescheduled` | `cancelled`), plus `cancellation` `{cancelled_at, cancelled_by, canceller_type: "host" | "contact", reason_code, reason_text}` (source cancellation object), reschedule chain `supersedes_appointment_reference`, `replaced_by_appointment_reference`, and `rescheduled` boolean (source invitee `rescheduled`)
- attendance: `attendance_code` (`attended` | `no_show` | `not_held`), `attendance_recorded_at`, `attendance_note`, plus `attendance_history` for a corrected code
- audit: `meeting_note`, `created_at`, `updated_at`, `correction_history` (prior/new values + reason).

Source field names preserved where verified: `status` (`"active"`/`"canceled"`), `start_time`, `end_time`, `invitees_counter`, `event_memberships`, `location.type`/`location.location`, `cancellation.canceller_type`/`canceled_by`/`reason`, `no_show.created_at`/`no_show.created_by`, `rescheduled`, `old_invitee`/`new_invitee`.

### OpportunityReference — local mirror of the AccountBook opportunity (adaptation)
Received from the rep so a demo cannot be attached to the wrong account. Fields: `opportunity_reference`, `opportunity_version`, `organization_reference`, `contact_reference`, `stage`, `owner`, `estimate_usd` (informational only — this desk prices nothing), `source_reference`, `recorded_at`, `superseded_by`. Re-recording a later opportunity version replaces the current mirror but keeps earlier rows readable.

### ContactabilityRead — local mirror of CampaignRoster's read (adaptation)
Fields: `contact_reference`, `usable_channels` (subset of `["email","phone"]`), `email_consent`, `phone_consent`, `suppression_reasons` (e.g. `opted_out`, `do_not_contact`, `missing_destination`), `contact_email`, `contact_phone`, `source_reference`, `read_at`, `superseded_by`. Exactly one current read per contact reference; CampaignRoster owns consent, this desk only stores what it was told and can never write a consent value.

### AppointmentEvent — append-only audit
`event_reference`, `appointment_reference` / `window_reference` / `appointment_type_reference`, `event_type`, `occurred_at`, `occurred_at_local`, `actor`, `reason_code`, `note`, `changed_fields`, `prior_values`, `new_values`.

## 4. Tools

Capabilities below are what the workflows require; local names, signatures and response envelopes are left to Draft. Each write must be refused with a machine-readable reason code when a precondition fails.

**Discovery / configuration**
- `get_reference_data` — desk identity (Spokane office), current instant (`2026-07-20T16:00:00+00:00` = Mon 20 July 2026 09:00 PDT), time zone, office hours, and the closed catalogs (location kinds, statuses, cancellation/reschedule reason codes, attendance codes, confirmation channels, appointment-type catalog). Nothing may be written before the operator can read these.
- `list_appointment_types` — the published demo products with duration, location kind/detail and active flag (the rep's "read the published appointment types" step). Source analogue: Calendly `GET /event_types`.
- `publish_appointment_type` — publish a demo product (name, `duration_minutes`, `location_kind`, `location_detail`, description, host default). Refuse a duration ≤ 0, an unknown location kind, or a duplicate active name.
- `publish_availability_window` — publish bookable capacity for one appointment type: local date, local start time, optional repeat (count + interval), host, room/location detail. Refuse when the window is outside office hours (08:00–17:30 local, Mon–Fri), ends after 17:30, is not aligned to the type's duration, overlaps another window for the same host/room, or is in the past relative to the desk clock. Source analogue: Calendly availability schedules/rules, but published explicitly here (adaptation).
- `search_open_slots` — open, still-future windows filtered by local date window, appointment type, location kind and host, returned with both local and UTC start times and duration (the rep's "open Spokane local slots for the coming week"). Source analogue: Calendly `GET /event_type_available_times`, which returns `start_time` (UTC) + `status` + `invitees_remaining` and no end time (end is derived from the event type duration).
- `withdraw_availability_window` — retire a window published with a wrong time, type or host, keeping it readable. Refuse while the window is `booked`; the booking must first be rescheduled or cancelled.

**Upstream handoffs (received, not authored here)**
- `record_opportunity_reference` — record AccountBook's opportunity/contact/version facts for the opportunity a demo will be booked against; a later version supersedes the mirror.
- `record_contactability_read` — record CampaignRoster's read for one contact reference (`usable_channels`, consent flags, suppression, destinations, read instant). Idempotent per read; a later read supersedes the earlier one and never rewrites it.
- `get_contactability_read` — read the current mirror for a contact so the operator can see which channel a confirmation would use.

**Booking lifecycle**
- `book_demo` — book one open window as the appointment of record for an opportunity reference + contact reference. Preconditions: window `open` and start in the future; appointment type active; an opportunity mirror exists and its `contact_reference` equals the supplied contact; a current contactability read exists for that contact; at least one usable channel. Effect: appointment created with a new reference, frozen `confirmation_channel` (email if usable, otherwise phone), frozen contactability read, window → `booked`, audit event. Refusals: `window_not_open`, `window_in_past`, `type_retired`, `contact_not_on_opportunity`, `contactability_unknown`, `no_usable_confirmation_channel`, `window_already_booked`.
- `reschedule_demo` — move a `scheduled` appointment with no attendance recorded to another open future window of the same appointment type. Effect: a **new** appointment reference is created as the live booking; the original becomes `rescheduled` with `replaced_by_appointment_reference`; the new one carries `supersedes_appointment_reference`; the original window returns to `open`; the confirmation channel is re-derived from the current contactability read (so a withdrawn email consent switches the confirmation to phone); reason code mandatory. Refusals: `appointment_not_scheduled`, `attendance_already_recorded`, `target_window_not_open`, `type_mismatch`, `no_usable_confirmation_channel`. Source analogue: Calendly reschedule linking via `old_invitee`/`new_invitee` and the invitee `rescheduled` flag (Calendly performs the move; the two-record supersede chain is our adaptation of it).
- `cancel_demo` — cancel a `scheduled` appointment with reason code + free text and `canceller_type` (`host` | `contact`). Effect: `appointment_status: cancelled`, cancellation object stored, window returns to `open`, audit event. Refuse when attendance is already recorded (`attendance_already_recorded`) or the appointment is already cancelled/superseded.
- `record_attendance` — record what happened at a `scheduled` appointment: `attended`, `no_show`, `not_held`, with optional note. Only permitted at or after `starts_at_utc` (`appointment_not_started` otherwise). A mistaken code is corrected by recording again with a mandatory reason; the prior code moves to `attendance_history`. Source analogue: Calendly `POST /invitees/{uuid}/no_show` (and its removal) for the no-show case; `attended`/`not_held` are local codes.
- `correct_appointment` — fix a mis-keyed meeting note, confirmation channel, host or location detail on a live appointment with a mandatory reason, retaining prior values. **Time or duration is never corrected here — it must go through `reschedule_demo`; a wrong opportunity or contact binding is never re-pointed here — the appointment must be cancelled and re-booked**, so a demo can never silently move to another account.

**Readback / handoff**
- `get_appointment` — one appointment in full: type, opportunity/contact binding, local and UTC times, duration, location, confirmation channel and the contactability read it cited, cancellation, reschedule links, attendance history, corrections.
- `list_appointments` — queue and handover listing filtered by opportunity reference, contact reference, status, attendance code, appointment type, host and local date window.
- `get_appointment_standing` — the read DealDesk performs on one appointment reference: `citable_as_attended_demo` (true only when the appointment is the live booking, `appointment_status: scheduled` and `attendance_code: attended`) with `not_citable_reason` (`cancelled`, `rescheduled_superseded`, `no_show`, `not_held`, `attendance_not_recorded`, `unknown_reference`) and the opportunity/contact/type/time echo so DealDesk can bind terms to the demo that justified them.
- `list_appointment_events` — append-only trail for one appointment, window or appointment type.

## 5. State & Rules

**Clock and time zone.** Desk now is `2026-07-20T16:00:00+00:00` = Monday 20 July 2026 09:00 PDT (`America/Los_Angeles`, UTC−7). Office hours are 08:00–17:30 local, Monday–Friday; every window and every booking must start at or after 08:00 local and end at or before 17:30 local. Q3 2026 selling period (to 2026-09-30) bounds no rule here beyond "future" booking. Local display times and UTC instants are both stored; the local value is authoritative for the operator.

**Window lifecycle.** `open` → `booked` on `book_demo`; back to `open` on cancel or reschedule of the occupying booking; `open` → `withdrawn` only by `withdraw_availability_window` and never while `booked`. One window holds at most one live appointment (Calendly's `invitees_counter.limit: 1` semantics).

**Appointment lifecycle.** `scheduled` → `rescheduled` (superseded by a replacement) | `cancelled`; attendance is recorded on `scheduled` appointments only. Terminal combinations are immutable except through the explicit correction paths above. A superseded or cancelled appointment keeps its own reference readable forever and must never be re-activated; recovery is always a new booking or a reschedule that names it as superseded.

**Binding rule (adaptation, consequential).** A demo is booked against an opportunity reference *and* a contact reference that the recorded opportunity mirror says belongs to that opportunity; a mismatch is refused rather than corrected. Because DealDesk later refuses terms or a close citing a superseded opportunity version, this desk records the opportunity version it saw but asserts nothing about whether it is current.

**Confirmation-channel rule (adaptation of CampaignRoster's consent ownership).** The channel is derived at booking (and re-derived at reschedule) from the current contactability read: email if email is usable, otherwise phone if phone is usable, otherwise the booking is refused (`no_usable_confirmation_channel`). A contact with no email consent is still bookable with a phone confirmation. **A consent withdrawal recorded after booking does not cancel or change the appointment** — the appointment keeps the channel and the read it froze; only a later reschedule picks up the new read. This desk never writes a consent value; a `record_contactability_read` that arrives out of order is stored as a superseding read by `read_at`, and the earlier one stays readable.

**Attendance and no-show.** Attendance may be recorded only once the appointment has started. `no_show` and `not_held` are outcomes, not cancellations: the window stays `booked` (the capacity was consumed) and the opportunity stays open for a fresh booking. A corrected attendance code requires a reason and keeps the earlier code in history.

**Evidence rule (DealDesk handoff).** `get_appointment_standing` is citable only for a live, `scheduled`, `attended` appointment. A cancelled, rescheduled/superseded, `no_show` or `not_held` appointment — or one with no attendance recorded — returns `citable_as_attended_demo: false` with the reason, so DealDesk can refuse terms or a close and issue no handoff package. The appointment reference plus type, local start time and opportunity reference are the values DealDesk carries; this desk does not price, approve or close anything.

**Corrections and recovery coverage.** Mis-keyed meeting note / channel / host / location detail → `correct_appointment` with reason and retained prior values. Mis-keyed time or duration → `reschedule_demo`. Mis-keyed opportunity or contact → cancel with reason `wrong_reference`, then re-book (this is exactly the wrong-account case the binding rule guards). Mis-published window → `withdraw_availability_window` after freeing any booking. An unsent or unbooked window is simply `open`; a booking that was never made has no record, so a wrong-account or wrong-slot intention leaves nothing to clean up. Duplicate bookings → cancel the extra one with `duplicate_booking`. A caller/rep assertion that a demo "was attended" cannot contradict a recorded `no_show`; the only path is a reasoned attendance correction that leaves the original code visible.

**Simulator choices and unknowns.** Sourced: durations, location kinds and kinds' meaning, available-times granularity, cancellation object shape, no-show marking, reschedule linkage. Adapted (mark in code): explicit window inventory and `open`/`booked`/`withdrawn` states, opportunity/contact binding, contactability mirror, `attended`/`not_held` attendance codes, the two-record reschedule chain, refusal codes, the citable-evidence read. Unknown: Calendly's exact transition of a superseded invitee's `status` on reschedule, whether `no_show.created_by` is a user URI or a display name, and any server-side minimum booking notice — do not assert these; treat them as local choices and mark them.

## 6. Reference Data

**Published appointment types at opening** (the "week's demo availability is published but unbooked" state; no bookings, no opportunity references, no contactability reads exist at start):

| reference | name | duration_minutes | location_kind | location_detail |
|---|---|---|---|---|
| `aptype_showroom_demo` | Showroom demo | 60 | `physical` | Marlow Equipment showroom, 4208 E Sprague Ave, Spokane, WA 99202 |
| `aptype_virtual_demo` | Virtual demo | 30 | `custom` | Join link issued locally at booking time (no external conferencing) |
| `aptype_site_survey` | Site survey | 90 | `physical` | Customer site — address confirmed with the contact before the visit |

**Availability windows at opening** (Mon 20 – Fri 24 July 2026, `America/Los_Angeles`, all `open`, all unbooked): showroom demo at 13:00 and 15:00 on 20 July and 10:00, 13:00, 15:00 on 21–24 July; virtual demo at 09:00, 09:30, 10:00, 10:30 on 21–23 July; site survey at 14:00 on 23 July. (Representative fixture only — publish more through the normal tool.)

**Closed catalogs** (Draft may re-key names but must keep the sets closed):

| catalog | entries |
|---|---|
| `location_kind` | `physical`, `custom` (virtual/join detail issued locally) — Calendly's conferencing kinds (`zoom`, `microsoft_teams`) are not used because no integration exists |
| `appointment_status` | `scheduled`, `rescheduled`, `cancelled` |
| `window_status` | `open`, `booked`, `withdrawn` |
| `confirmation_channel` | `email`, `phone` |
| `canceller_type` | `host`, `contact` |
| `cancellation_reason_code` | `contact_requested`, `host_unavailable`, `duplicate_booking`, `wrong_reference`, `opportunity_lost`, `other` |
| `reschedule_reason_code` | `contact_requested`, `host_unavailable`, `wrong_slot_published`, `opportunity_timing_changed`, `other` |
| `attendance_code` | `attended`, `no_show`, `not_held` |
| `not_citable_reason` | `cancelled`, `rescheduled_superseded`, `no_show`, `not_held`, `attendance_not_recorded`, `unknown_reference` |

**Prerequisite data that arrives only through the workflow, not seeded:** the opportunity/contact mirror (from AccountBook via the rep) and the contactability read (from CampaignRoster). Seeding an opportunity or consent record would fabricate an upstream event; the desk opens with none. Static lookup codes above are legitimate fixtures; the window list is fixture inventory that must be genuinely `open`.

## 7. Response Examples

Verified Calendly API v2 shapes (developer.calendly.com/api-docs). These are source reference shapes only — local envelopes, pagination and errors are Draft's choice, and the opportunity/contact binding has no source counterpart.

**Event type** (`GET /event_types/{uuid}`) — `duration` in minutes, `duration_type`, `locations[]` with `kind` + `location`, and the display `timezone`:

```json
{"resource": {
  "uri": "https://api.calendly.com/event_types/ETAAAA",
  "name": "Showroom demo",
  "active": true,
  "slug": "showroom-demo",
  "booking_method": "instant",
  "duration": 60,
  "duration_type": "fixed",
  "kind": "solo",
  "timezone": "America/Los_Angeles",
  "locations": [{"kind": "physical",
                 "location": "Marlow Equipment showroom, 4208 E Sprague Ave, Spokane, WA 99202"}],
  "description_plain": "60-minute showroom demo of combi ovens and laundry lines.",
  "internal_note": null,
  "deleted_at": null,
  "created_at": "2026-07-06T18:12:44.123456Z",
  "updated_at": "2026-07-06T18:12:44.123456Z"
}}
```

**Event type available times** (`GET /event_type_available_times?event_type=…&start_time=…&end_time=…`) — UTC `start_time` only, with `status` and `invitees_remaining`; the end is derived from the type duration:

```json
{"collection": [
  {"status": "available", "invitees_remaining": 1, "start_time": "2026-07-20T20:00:00Z"},
  {"status": "available", "invitees_remaining": 1, "start_time": "2026-07-21T17:00:00Z"}
 ],
 "pagination": {"count": 2, "next_page": null, "next_page_token": null,
                "previous_page": null, "previous_page_token": null}}
```

**Scheduled event** (`GET /scheduled_events/{uuid}`) — `status` is `active`/`canceled`; `invitees_counter.limit` is the one-seat capacity; `cancellation` is `null` until cancelled:

```json
{"resource": {
  "uri": "https://api.calendly.com/scheduled_events/SEAAAA",
  "name": "Showroom demo — Ridgeline Hospitality Group",
  "status": "active",
  "start_time": "2026-07-21T17:00:00.000000Z",
  "end_time": "2026-07-21T18:00:00.000000Z",
  "event_type": "https://api.calendly.com/event_types/ETAAAA",
  "location": {"type": "physical",
               "location": "Marlow Equipment showroom, 4208 E Sprague Ave, Spokane, WA 99202"},
  "invitees_counter": {"active": 1, "limit": 1, "total": 1},
  "event_memberships": [{"user": "https://api.calendly.com/users/AAAA",
                         "user_email": "dana.whitfield@marloweq.example",
                         "user_name": "Dana Whitfield"}],
  "event_guests": [],
  "meeting_notes_plain": null,
  "meeting_notes_html": null,
  "cancellation": null,
  "created_at": "2026-07-20T16:41:09.881000Z",
  "updated_at": "2026-07-20T16:41:09.881000Z"
}}
```

**Invitee** (`GET /scheduled_events/{uuid}/invitees/{uuid}`) — `timezone` is the invitee's display zone, `rescheduled`/`old_invitee`/`new_invitee` carry the reschedule chain, `cancellation` and `no_show` are `null` until set:

```json
{"resource": {
  "uri": "https://api.calendly.com/scheduled_events/SEAAAA/invitees/BBBB",
  "event": "https://api.calendly.com/scheduled_events/SEAAAA",
  "name": "Maria Ortega",
  "email": "maria.ortega@ridgelinehospitality.example",
  "status": "active",
  "timezone": "America/Los_Angeles",
  "rescheduled": false,
  "old_invitee": null,
  "new_invitee": null,
  "cancel_url": "https://calendly.com/cancellations/BBBB",
  "reschedule_url": "https://calendly.com/reschedulings/BBBB",
  "text_reminder_number": null,
  "tracking": {"utm_campaign": "expo-2026", "utm_source": "badge-scan", "utm_medium": null,
               "utm_content": null, "utm_term": null, "salesforce_uuid": null},
  "cancellation": null,
  "no_show": null,
  "created_at": "2026-07-20T16:41:09.881000Z",
  "updated_at": "2026-07-20T16:41:09.881000Z"
}}
```

**Cancellation** (`POST /scheduled_events/{uuid}/cancellation`, body `{"reason": "…"}`) — `canceller_type` distinguishes host from invitee:

```json
{"resource": {"canceled_by": "Dana Whitfield",
              "canceller_type": "host",
              "reason": "Showroom closed for maintenance; contact rebooked for 23 July."}}
```

**No-show** (`POST /invitees/{uuid}/no_show` → `204 No Content`; the invitee then reports):

```json
{"resource": {"uri": "https://api.calendly.com/scheduled_events/SEAAAA/invitees/BBBB",
              "status": "active",
              "no_show": {"created_at": "2026-07-21T18:12:00.000000Z",
                          "created_by": "https://api.calendly.com/users/AAAA"}}}
```

**Limitation.** No public specification covers an opportunity-bound demo, an operator-published slot inventory, or an attendance-citable verdict; those records, list/pagination envelopes and error bodies are simulator-local and are left to Draft. `no_show.created_by`'s exact value shape and the superseded invitee's status after a reschedule are unverified — implement as a local choice and mark them.