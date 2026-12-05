## 1. Direction

**GuestList** — the registration coordinator's roster of record for the two Kettler Hall forum meetings. It fills the gap between the published schedule (SessionBoard) and the caterer/venue: nothing in the catalogue holds *who is attending*, their dietary and accessibility statements, capacity/waitlist placement, or a citable headcount confirmation taken as of a stated local cut-off.

## 2. Overview

GuestList is the roster of record inside the ConferenceTeam ecosystem for the 2026 Watershed Practice Forum (Kettler Hall, Bloomington, Indiana; America/Indiana/Indianapolis, EDT/UTC−4 in August 2026). One signed-in operator — the registration coordinator — mirrors SessionBoard's published session record (session reference, schedule version, meeting kind, local time, room, places), registers or waitlists invitees who arrive through AttendeePortal or by coordinator entry, keeps versioned dietary and accessibility statements, and issues the citable **headcount confirmation reference** with its frozen participant list that VenueBook reads and CateringDesk orders against.

Verified source basis: **Eventbrite API v3** (public developer documentation, "Attendees", "Orders", "Ticket Classes" and "Events" reference pages at `eventbrite.com/platform/api`) supplies the roster/attendee record shape, attendee-status vocabulary, custom-question answers, ticket-class `quantity_total`/`quantity_sold` capacity model, the event `start`/`end` timezone triple, and the `continuation`-token pagination envelope. Two consequential gaps are stated rather than papered over: (a) Eventbrite v3 documents **no public endpoint that creates an attendee, an order or a waitlist entry** — all registration writes here are simulator-local coordinator operations whose resulting record matches the documented attendee shape; (b) Eventbrite exposes no waitlist resource in its public API, so waitlist ordering and the "as-of cut-off" headcount confirmation are simulation constructs built on documented capacity semantics. Scope excludes money (registrations are free — no amount, tax or fee is modelled), ticket barcodes/check-in, email delivery, and any publishing of schedule content (that is SessionBoard's and AttendeePortal's surface).

## 3. Entities

**SessionMirror** — the coordinator's recorded read of one SessionBoard published session; the only precondition for any roster write.
`mirror_id`; `session_reference` (shared cited reference); `schedule_version_number` (the published version read — the shared "session reference and schedule version" pair); `meeting_kind` (closed set); `title`; `local_date`; `start_local_time`; `end_local_time`; `time_zone` = `America/Indiana/Indianapolis`; `start_at_utc`/`end_at_utc` (derived, EDT = UTC−4 for 6–7 Aug 2026); `room_name` (may be absent on a version published before the room pin — SessionBoard's opening version 1 has no room or speaker pinned); `places` (integer registration capacity taken from the published entry: 40 for the keynote block, 20 for the roundtable); `places_held` (integer reserved places not registrable — see State & Rules R2); `session_status` (`SCHEDULED` / `CANCELLED` as published); `recorded_at`; `is_voided`; `void_reason_code`; `prior_reads` (earlier reads of the same session, kept so a re-mirror is visible as a re-read, not an edit).

**Registration** — one person's place, waitlist position or withdrawal in one meeting. Ownership: GuestList only; the reference is local (AttendeePortal mirrors it for the invitee's own status read).
`registration_reference` (local, stable); `session_reference`; `schedule_version_number` pinned at registration; `full_name`; `email` (matching key for duplicates); `organisation` (optional); `role` (closed set: `SPEAKER`/`PANELIST`/`INVITEE`/`STAFF`/`PRESS`); `status` (`CONFIRMED`/`WAITLISTED`/`WITHDRAWN`/`VOIDED`); `waitlist_position` (integer, present only while `WAITLISTED`); `registered_at`; `source` (`PORTAL_SELF_SERVICE`/`COORDINATOR_ENTRY`); `source_reference` (optional opaque AttendeePortal request reference — not a shared cited reference); `withdrawn_at`, `withdrawal_reason_code`, `void_reason_code`; `current_statement_version_number`.

**ParticipantStatement** — immutable numbered version of one registrant's dietary and accessibility declaration, so "a changed dietary request" is a new version rather than an overwrite.
`registration_reference`; `statement_version_number`; `supersedes_statement_version_number`; `dietary_code` (closed set); `accessibility_code` (closed set); `note`; `change_reason_code`; `recorded_at`. Corrections that touch identity (`full_name`, `email`, `role`) belong to the registration header and are recorded on the event trail, not inside a statement version.

**HeadcountConfirmation** — the citable artefact the ecosystem's shared references name as *headcount confirmation reference*; immutable once issued.
`headcount_confirmation_reference`; `session_reference`; `meeting_kind`; `schedule_version_number` (informational — the confirmation rests on the session reference, not on a schedule version); `confirmed_count` (integer); `waitlisted_count` (integer, at issue); `places` and `places_held` (capacity snapshot at issue); `as_of_local` (e.g. `2026-07-20T12:00:00`); `as_of_at_utc`; `cut_off_note`; `roster_revision_at_issue` (integer — see R7); `status` (`CURRENT`/`SUPERSEDED`/`VOIDED`); `supersedes_headcount_confirmation_reference`; `superseded_by_headcount_confirmation_reference`; `issued_at`; `void_reason_code`; `lines[]` — the frozen participant list, one row per confirmed registrant: `registration_reference`, `full_name`, `role`, `dietary_code`, `accessibility_code`, `statement_version_number`.

**RegistrationEvent** — append-only audit row: `event_reference`, `event_kind`, `registration_reference`, `session_reference`, `headcount_confirmation_reference` (where applicable), `occurred_at`, `reason_code`, `note`, `changed_fields`.

## 4. Tools

Registration **writes** have no documented Eventbrite endpoint (see Overview); their field semantics follow the documented attendee/ticket-class model. Reads and pagination follow Eventbrite v3.

- **`get_reference_data`** — the closed code sets, forum constants and cut-off/availability rules every write validates against, before any call.
- **`record_session_mirror`** — records the coordinator's read of a SessionBoard published session (`session_reference`, `schedule_version_number`, `meeting_kind`, `title`, `local_date`, `start_local_time`, `end_local_time`, `room_name`, `places`, `places_held`, `session_status`) with the derived UTC instants. Effect: creates or re-reads the mirror (earlier read preserved in `prior_reads`); increments nothing else. Refusals: unknown meeting kind, unknown time zone, `end` not after `start`, `places` ≤ 0, `places_held` ≥ `places`, or a re-read naming a schedule version older than the one already mirrored without a reason code.
- **`list_session_mirrors`** — discovery by `meeting_kind`, `session_reference`, `local_date`, `include_voided`; returns the mirrored sessions with places, held places, confirmed/waitlisted counts and whether a current headcount confirmation exists.
- **`void_session_mirror`** — retires a mirror recorded against the wrong session or the wrong published version (`reason_code`, `note`) so the corrected mirror can be recorded; the voided row and its registrations stay readable.
- **`register_attendee`** — registers a person against a current mirror (`session_reference`, `full_name`, `email`, `role`, `dietary_code`, `accessibility_code`, `source`, `source_reference`). Effect: allocates `registration_reference`, records statement version 1, then sets `CONFIRMED` when a place is available or `WAITLISTED` with the next position; bumps the session's roster revision. Refusals: no current mirror for the session, mirrored `session_status` = `CANCELLED`, an active (`CONFIRMED`/`WAITLISTED`) registration already exists for that email on that session, a code outside a closed set, missing `email`/`full_name`, or a `PORTAL_SELF_SERVICE` call without `source_reference`.
- **`get_registration`** — one registration with its statement version chain, waitlist position, status history and event trail; the read the invitee's portal and the coordinator use.
- **`list_registrations`** — discovery by `session_reference`, `status`, `role`, `search` (name/email fragment), with continuation paging.
- **`correct_participant_statement`** — appends a new statement version (`registration_reference`, `expected_statement_version_number`, `dietary_code`, `accessibility_code`, `change_reason_code`, `note`) plus optional header corrections for name/email/role. Effect: the current statement changes, the roster revision bumps, and any current headcount confirmation for that session is reported stale (R7). Refusals: version mismatch (someone corrected first), code outside the closed set, or a registration that is `WITHDRAWN`/`VOIDED`.
- **`withdraw_registration`** — the invitee or coordinator ends a place (`registration_reference`, `reason_code`, `note`). Effect: status `WITHDRAWN`, place freed, the next waitlisted registration reported as promotable; the row and its statements stay readable. Refusals: already `WITHDRAWN`/`VOIDED`.
- **`promote_waitlisted_registration`** — moves one `WAITLISTED` registration to `CONFIRMED` when a place is free (operator decision; no automatic promotion). Refusals: no available place, registration not `WAITLISTED`, mirrored session `CANCELLED`.
- **`void_registration`** — retires a mis-keyed registration (wrong session, wrong person, duplicate of an earlier row) with `reason_code`; frees any place it held and keeps the row as evidence.
- **`get_participant_list`** — the participant-list read VenueBook's coordinator uses for an affected booking: for a `session_reference`, returns `confirmed_count`, `places`, `places_held`, `available_places`, `waitlisted_count`, and the line rows (`registration_reference`, `full_name`, `role`, `dietary_code`, `accessibility_code`, statement version) with an optional status filter (`CONFIRMED`/`WAITLISTED`). Live roster, not a frozen snapshot.
- **`issue_headcount_confirmation`** — issues the citable reference (`session_reference`, `as_of_local`, `cut_off_note`). Effect: evaluates the roster as of the cut-off (R6), freezes `lines[]` and counts, marks the prior current confirmation `SUPERSEDED`, and bumps the confirmation numbering. Refusals: cut-off later than the environment's current instant, cut-off earlier than the mirror read, no current mirror, mirrored `session_status` = `CANCELLED`, or zero confirmed participants at the cut-off.
- **`get_headcount_confirmation`** — the read VenueBook and CateringDesk cite: frozen lines and counts, `as_of_local` with its UTC instant, `status`, supersession links, and a `stale` flag comparing `roster_revision_at_issue` with the session's current roster revision.
- **`list_headcount_confirmations`** — discovery by `session_reference`, `status`, `as_of_local` range.
- **`void_headcount_confirmation`** — retires a confirmation issued against the wrong session or the wrong cut-off (`reason_code`, `note`); a voided confirmation is not citable and a replacement must be issued.

## 5. State & Rules

**R1 — Mirror before roster.** No registration, promotion, correction, withdrawal or confirmation exists without a current (non-voided) `SessionMirror` for that `session_reference`. A re-read of a newer published schedule version updates the mirror's `schedule_version_number`, time and room; registrations, statements and already-issued confirmations stay valid, because the confirmation rests on the session reference (brief: "the auditorium block, the Room 214 hold, the headcount of 18, the 12:00 catering order and the 09:00 keynote all stay valid" when rail is rebooked).

**R2 — Places and waitlist.** `available_places = places − places_held − confirmed_count`. `register_attendee` yields `CONFIRMED` when `available_places ≥ 1`, otherwise `WAITLISTED` at position `max(waitlist_position) + 1`. Waitlist order is FIFO by `registered_at`, then `registration_reference`. *Brief reconciliation, Draft must own it:* the brief states 18 confirmed against 20 places **and** that the invitee "joins the roundtable waitlist because the 20 places are taken". Both hold only if the two remaining places are reserved for the non-registering roundtable participants — the keynote speaker and the practitioner panelist — i.e. `places_held = 2` on the roundtable mirror. This is a **simulation fixture choice**, not an Eventbrite rule and not stated by the brief; it is the only reconciliation that keeps the confirmed count at 18 (the catering lunch count) while honouring the documented waitlist outcome, and it matches the brief's separate treatment of "the speaker's VEGETARIAN line" outside the 18 lunches. Draft must seed it explicitly (a `places_held` value or an equivalent reserved-place record) rather than lowering `places` or raising the confirmed count. The keynote mirror carries `places = 40`, `places_held = 0`.

**R3 — Duplicates.** One active registration per email per session, case-insensitive on the email local part plus domain. A `WITHDRAWN` or `VOIDED` prior row does not block a fresh registration, which gets a new reference; the old row stays readable.

**R4 — Codes.** `meeting_kind`, `dietary_code`, `accessibility_code` and `role` are closed vocabularies from the shared code sets; free text is never stored in a code field. Mapping note: in Eventbrite these values would be custom-question `answers` on the attendee; here they are typed codes, and a code outside the set is a refusal, not a normalisation.

**R5 — Session cancellation.** Mirroring `session_status = CANCELLED` blocks new registrations and promotions and blocks issuing a new confirmation; it does not erase registrations, statements or confirmations already issued. A later re-read showing `SCHEDULED` restores registrability. A headcount confirmation for a cancelled session is reported as not usable by `get_headcount_confirmation` (its `status` stays as issued, with the session cancellation surfaced), and Draft may add a coded void reason.

**R6 — As-of evaluation.** `confirmed_count` and `lines[]` are evaluated at the stated cut-off, not at issue time: include registrations `CONFIRMED` with `registered_at ≤ as_of_at_utc` and no withdrawal or void with `occurred_at ≤ as_of_at_utc`; each line carries the statement version current at that instant. The cut-off must satisfy `mirror.recorded_at ≤ as_of_at_utc ≤ current_time` — a cut-off later than the current instant is refused (no future-dated counts), and a cut-off before the coordinator had mirrored the session is refused. *Timing consequence for Draft:* the brief's example cut-off is `2026-07-20T12:00:00` local (16:00Z) while the shared opening instant is 10:00 local (14:00Z), so that example is only issuable once the environment clock has passed 12:00 local; the environment must not accept a future cut-off, and the operator may instead issue with the actual cut-off instant.

**R7 — Staleness and supersession.** Each session has a monotonically increasing `roster_revision`, bumped by every registration, statement correction, withdrawal, promotion and void. A headcount confirmation freezes `roster_revision_at_issue`; when the session's current revision is higher, `get_headcount_confirmation` returns `stale: true` and the coordinator issues a new confirmation, which marks the earlier one `SUPERSEDED` and links both directions. The earlier confirmation's lines never change. A dietary-only change keeps `confirmed_count` at 18 but changes a frozen line, so a superseding confirmation is still required — this is how a changed dietary request reaches CateringDesk while the count, the room and the schedule stay valid.

**R8 — Withdrawal vs void.** `WITHDRAWN` is a real attendee decision (frees a place, promotion candidate named); `VOIDED` is a coordinator correction of a mis-keyed row (wrong session, wrong person, duplicate). Both are terminal for that row and both are reversible only by recording a new registration, never by editing history.

**R9 — No erasure.** Statements, confirmations and events are append-only. `void_headcount_confirmation` changes citable status, not content; a corrected count is a new confirmation reference.

**R10 — Clock, zone and units.** All local times carry `America/Indiana/Indianapolis` and a paired UTC instant (EDT, UTC−4 for 6–8 Aug 2026: 09:00 → 13:00Z, 12:00 → 16:00Z, 12:30 → 16:30Z, 13:30 → 17:30Z). Quantities are integer people; no currency, fee or tax is modelled. Scenario choices (labelled, not sourced): explicit promotion instead of automatic waitlist promotion; one headcount confirmation per session at a time being `CURRENT`; free-text `organisation` optional.

## 6. Reference Data

**Closed code sets (shared facts — implement the full documented sets, not subsets):**
| Set | Values |
|---|---|
| meeting_kind | KEYNOTE, ROUNDTABLE, BRIEFING |
| dietary_code | NONE, VEGETARIAN, VEGAN, GLUTEN_FREE, NUT_FREE |
| accessibility_code | NONE, STEP_FREE, WHEELCHAIR_SPACE, SIGN_INTERPRETER |
| participant_role | SPEAKER, PANELIST, INVITEE, STAFF, PRESS |

**GuestList-local code sets (simulation, Draft may rename but must keep closed):**
| Set | Representative values |
|---|---|
| registration_status | CONFIRMED, WAITLISTED, WITHDRAWN, VOIDED |
| registration_source | PORTAL_SELF_SERVICE, COORDINATOR_ENTRY |
| statement_change_reason_code | INITIAL_STATEMENT, DIETARY_CHANGED, ACCESSIBILITY_CHANGED |
| withdrawal_reason_code | WITHDRAWN_BY_INVITEE, NO_LONGER_ATTENDING, MEETING_CANCELLED |
| void_reason_code | MIS_KEYED_SESSION, MIS_KEYED_IDENTITY, DUPLICATE_REGISTRATION, WRONG_CUTOFF |
| confirmation_status | CURRENT, SUPERSEDED, VOIDED |

**Forum constants:** forum name *2026 Watershed Practice Forum*; dates 6–7 August 2026; venue Kettler Hall, Bloomington, Indiana, USA; time zone `America/Indiana/Indianapolis`; keynote Friday 7 Aug 09:00–10:00, Kettler Auditorium, 40 places; practitioner roundtable Friday 7 Aug 12:30–13:30, Room 214, 20 places with 2 reserved (`places_held = 2`).

**Prerequisite opening data (not a catalogue):** the roundtable `SessionMirror` recorded from SessionBoard's opening published version (session reference, 20 places, 12:30–13:30 local) plus **18 `CONFIRMED` INVITEE registrations** with statement version 1 each; no headcount confirmation yet. Representative participant values so the caterer's dietary lines are exercisable: `VEGETARIAN`, `VEGAN`, `GLUTEN_FREE`, `NUT_FREE`, `NONE`, with accessibility mostly `NONE` and one or two `WHEELCHAIR_SPACE`/`STEP_FREE`. The **keynote mirror is not an opening fact** — the coordinator records it (40 places) before the invitee's keynote registration can be accepted. Dr. Lena Kowalski's own `VEGETARIAN` requirement is a SpeakerDesk visit fact, not a GuestList registration; GuestList must not invent a registration for her.

## 7. Response Examples

Verified **Eventbrite API v3** shapes (from the public "Attendees", "Ticket Classes" and "Events" reference pages at `eventbrite.com/platform/api`; abbreviated, and field presence may differ slightly by account/version — treat enums and nullability as documented-but-partial). These are the source for GuestList's roster and capacity records; GuestList's own record/list/error JSON is Draft's to design.

Attendee list with `continuation` pagination and custom-question `answers` (the dietary/accessibility analogue):
```json
{
  "pagination": {
    "object_count": 18, "page_number": 1, "page_size": 50, "page_count": 1,
    "continuation": "eyJwYWdlIjoyfQ==", "has_more_items": false
  },
  "attendees": [
    {
      "id": "1987654321",
      "created": "2026-07-14T15:02:11Z",
      "changed": "2026-07-14T15:02:11Z",
      "ticket_class_id": "556677",
      "ticket_class_name": "Roundtable participant",
      "quantity": 1,
      "order_id": "99001122",
      "profile": {
        "name": "Marta Reyes", "email": "marta.reyes@example.org",
        "first_name": "Marta", "last_name": "Reyes",
        "job_title": null, "company": null, "cell_phone": null
      },
      "answers": [
        {"question_id": "7001", "attendee_id": "1987654321", "value": "VEGETARIAN", "question": "Dietary requirement"},
        {"question_id": "7002", "attendee_id": "1987654321", "value": "STEP_FREE", "question": "Accessibility requirement"}
      ],
      "status": "attending",
      "event_id": "334455",
      "cancelled": false,
      "refunded": false,
      "checked_in": false,
      "guest_id": null
    }
  ]
}
```
Documented attendee `status` values include `attending`, `not_attending`, `unpaid`, `checked_in` (partial recall — Draft should not copy this vocabulary; GuestList's own statuses are R2/R8's). `null` fields are documented as present-and-nullable.

Ticket-class capacity, the source of `places`/`places_held` semantics (`quantity_total` minus `quantity_sold`; Eventbrite has no held/reserved count, so `places_held` is GuestList-local):
```json
{
  "pagination": {"object_count": 2, "page_number": 1, "page_size": 50, "page_count": 1, "continuation": null, "has_more_items": false},
  "ticket_classes": [
    {"id": "556677", "name": "Roundtable participant", "free": true, "donation": false,
     "quantity_total": 20, "quantity_sold": 18, "hidden": false, "on_sale_status": "AVAILABLE",
     "sales_start": "2026-06-01T13:00:00Z", "sales_end": null},
    {"id": "556678", "name": "Keynote seat", "free": true, "donation": false,
     "quantity_total": 40, "quantity_sold": 0, "hidden": false, "on_sale_status": "AVAILABLE",
     "sales_start": "2026-06-01T13:00:00Z", "sales_end": null}
  ]
}
```

Event timezone triple — the documented pattern GuestList copies for local/UTC pairs (`America/Indiana/Indianapolis` is EDT/UTC−4 in August 2026):
```json
{
  "id": "334455",
  "name": "Practitioner Roundtable",
  "capacity": 20,
  "capacity_is_custom": true,
  "start": {"timezone": "America/Indiana/Indianapolis", "local": "2026-08-07T12:30:00", "utc": "2026-08-07T16:30:00Z"},
  "end":   {"timezone": "America/Indiana/Indianapolis", "local": "2026-08-07T13:30:00", "utc": "2026-08-07T17:30:00Z"}
}
```

Error envelope (approximate; Eventbrite v3 returns a `status_code` with an `error` code and human-readable `error_description` — exact codes unverified, so GuestList's refusal codes are Draft's own):
```json
{"status_code": 400, "error": "BAD_REQUEST", "error_description": "One or more parameters are missing or invalid."}
```

**Unverified / not claimable:** no public Eventbrite endpoint creates attendees, orders or waitlist entries, and no documented waitlist resource or headcount-confirmation concept exists — GuestList's registration writes, waitlist ordering, roster revision and as-of cut-off confirmation are simulation adaptations built on documented capacity and attendee semantics. The brief's "20 places are taken" against 18 confirmed is reconciled by `places_held = 2` (R2), a fixture choice Draft must make explicitly; if Draft instead leaves both places registrable, the invitee would be `CONFIRMED` and the brief's waitlist outcome would be violated.