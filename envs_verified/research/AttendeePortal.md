1. **Direction**

AttendeePortal — the invitee's own self-service view of the 2026 Watershed Practice Forum at Kettler Hall: one signed-in invitee reads the published schedule version, registers for or withdraws from a meeting, joins the waitlist when no place remains for her, states and corrects her own dietary and accessibility codes, and reads her own registration status. It fills the one seat every existing ConferenceTeam member lacks: the non-staff person the conference exists for, acting only on her own records.

2. **Overview**

The operator is a single invitee (an INVITEE, not staff) who signs into her own portal. Two connected workflows: (a) read the current published schedule version and act on it — register for the Friday keynote, join the roundtable waitlist because no place is available to her, or withdraw; (b) declare and later correct the dietary and accessibility codes carried on her registration, then read back her own standing. She never edits the schedule, never confirms a headcount, never orders catering, never books a room, rail or lodging, and never sees another invitee's record.

Business basis is the supplied ecosystem contract (shared facts, code sets and cited references are fixed inputs and are referenced here once, not redesigned). The closest documented public API for this shape is the **Eventbrite API v3** (`developer.eventbrite.com/docs`): ticket classes expose `quantity_total` / `quantity_sold` / `has_availability` / `on_sale_status`; attendees carry `status`, `profile` and per-question `answers`; lists use a `pagination` object with an opaque `continuation`; errors are JSON with `status_code`, `error`, `error_description`. Eventbrite's public API documents **no waitlist endpoint and no waitlist status value** — the waitlist is a UI feature — so waitlist admission, ordering and position are a simulation adaptation grounded in the brief, not vendor behaviour. Secondary analogue for the published-schedule read is the Sched.com public API (`sched.com/api`), which serves session times and venue/room strings; its field names are not relied on here. Exact local envelopes, identifiers and defaults are left to Draft.

Exclusions stated once: no payments or ticket prices, no barcode/check-in, no speaker or panelist administration, no roster maintenance for other invitees, no catering/room/travel action, no multi-user console.

3. **Entities**

**InviteeProfile** — the signed-in invitee's own account, owned here. Fields: local invitee/portal reference, display name, email, affiliation (e.g. a university or agency), account standing (active/closed). Identity precedes registration, so it is a local account rather than an Eventbrite-style profile captured inside an attendee object. One profile, many registrations; no tool may act for any other invitee.

**ScheduleMirror** — an immutable, numbered mirror of exactly one SessionBoard published schedule version. Fields: schedule version number (the shared cited schedule-version key), published local instant, and `meetings[]`, each carrying the shared **session reference**, meeting kind (KEYNOTE / ROUNDTABLE / BRIEFING), local start and end in America/Indiana/Indianapolis, room name (nullable while no room booking reference is pinned — version 1 is published with nothing pinned), and confirmed places (integer, nullable if the version states none). Optional opaque room booking reference may be mirrored for citation only. The portal never derives, edits or invents these values; it records what the program manager published. Only one version is current; superseded versions stay readable so a registration can cite the version it was made under.

**AvailabilityRead** — operator-recorded mirror of the registration coordinator's roster fact for one session reference: places, confirmed count, held count (places not open to invitee registration, e.g. panelist places), waitlist count, registration-open flag, waitlist-open flag, as-of local instant, and the roster/headcount reference it came from. The latest as-of read for a session governs every registration decision; older reads are retained for audit only. This is a simulation adaptation: Eventbrite exposes only `has_availability`/`quantity_sold`, and no public API exposes held places or waitlist position.

**Registration** — the invitee's own registration for one session, owned here for her self-service view. Fields: local registration reference, invitee reference, session reference, cited schedule version number, status (CONFIRMED / WAITLISTED / WITHDRAWN — local closed set), waitlist position (integer ≥ 1, present only while WAITLISTED and only when the roster read supplies it, else null), registered local instant, withdrawn local instant and optional withdrawal reason code (null unless withdrawn), current statement version reference. At most one active (CONFIRMED or WAITLISTED) registration per invitee per session reference. Withdrawal is terminal for that record; a later registration is a new record, never a reopened one.

**StatementVersion** — numbered dietary/accessibility declaration bound to one registration. Fields: version number, dietary code, accessibility code (both exactly from the shared closed sets, no free text), recorded local instant, superseded-by reference (null while current). The current version is what she sees and what the coordinator's participant list carries; earlier versions stay readable. Dietary and accessibility travel together in one declaration because both are per-participant facts the roundtable working lunch and the stage/room need; splitting them is a Draft choice.

4. **Tools** (workflow capabilities; local names/signatures/envelopes are Draft's)

- **Mirror a published schedule version** — precondition: a program manager's published version exists with its number and meetings. Inputs: version number, published instant, meetings with session reference, kind, local start/end, room name, confirmed places. Effect: a new immutable mirror; it becomes current, the previous one becomes readable-but-superseded. Refuse: duplicate version number, kind outside the shared catalogue, end not after start, session reference already present with a conflicting kind in the same version.
- **Read the current published schedule / a specific schedule version / list versions** — the discovery step; also the only source of meeting kind, local time, room and confirmed places. Reading a superseded version returns it flagged as superseded.
- **Mirror an availability read** — inputs: session reference, places, confirmed count, held count, waitlist count, registration-open and waitlist-open flags, as-of local instant, source roster reference. Effect: a new read that governs later decisions; must not contradict the schedule mirror (counts cannot exceed places). Refuse: as-of earlier than the latest read for that session, counts inconsistent, unknown session reference.
- **Register for a meeting** — inputs: session reference, cited schedule version number, dietary code, accessibility code. Preconditions/effects: the session reference must appear in the **current** published version and the cited version must be that current version; a governing availability read must exist; codes must be exact members of the shared sets; the invitee must have no active registration for that session. Decision: a place available and registration open → CONFIRMED; no place available (places − confirmed − held ≤ 0) and waitlist open → WAITLISTED; otherwise refuse with a coded reason (no places and no waitlist, registration closed, no availability read, unknown session, superseded schedule version, invalid code, duplicate registration). The tool must never mint a confirmed place the roster read does not support.
- **Withdraw a registration** — precondition: an active registration. Effect: status WITHDRAWN with local instant and optional reason code; terminal. It does not alter the mirrored availability read, because only the roster owner can change counts; the read is refreshed by a new availability read.
- **Record / correct the statement** — inputs: registration reference, dietary code, accessibility code. Effect: a new statement version supersedes the current one without erasing it; recorded local instant. Refuse: invalid code, withdrawn registration (a withdrawn registration carries no live statement — the invitee re-registers instead).
- **Read my registration / list my registrations** — the verification step: returns status, waitlist position, the meeting's current published time/room/kind beside the schedule version she registered under, and her current codes. Only her own records are reachable.
- **Read/update my profile** — name, email, affiliation; peripheral, keep minimal (no credential or consent administration in scope).
- **Reference data read** — the shared code sets and local status/reason catalogues.

5. **State & Rules**

*Opening state at 2026-07-20T14:00:00+00:00 (10:00 America/Indiana/Indianapolis, EDT, UTC−4):* her profile exists; schedule version 1 is mirrored with the keynote (Fri 7 Aug 09:00–10:00) and the roundtable (Fri 7 Aug 12:30–13:30), rooms unassigned because version 1 is published with nothing pinned; availability reads are mirrored for both sessions (roundtable places 20, confirmed 18, matching the shared fact that GuestList shows 18 confirmed of 20; keynote places 40 from the auditorium seat block); she has no registrations and no statement. Nothing downstream exists: no headcount confirmation, no catering order, no travel booking.

*Registration decision (stated once, applies to every registration).* Standing is decided only from (i) the current published schedule version, (ii) the latest availability read for that session, (iii) her own active registrations. No capacity, place, count or waitlist position is ever inferred or invented by the portal. A confirmed place exists only when the roster read shows `places − confirmed − held > 0` and registration is open; a waitlisted place exists only when that arithmetic is ≤ 0 and the waitlist is open; otherwise the request is refused with a code. Codes are matched exactly against the shared closed catalogues; near-misses (e.g. "vegetarian" lower-case, "STEP FREE") are refused, not normalized.

*Evidence freshness and correction.* A registration cites the schedule version current at the moment of registration; citing a superseded version is refused so the invitee re-reads (this covers the case where she had the old screen open). A later schedule version that **moves** a meeting does not invalidate her registration, because the session reference is unchanged — her status read shows the current time and room alongside the version she registered under. A later version that **cancels** a meeting leaves her registration readable but non-standing for attendance; the portal surfaces the cancellation from the schedule and offers withdrawal, and does not mint a new local status. A newer availability read governs future decisions; it cannot retroactively retract a place the roster owner already confirmed to her — the discrepancy is surfaced for the coordinator to resolve, and only a subsequent roster read plus her own withdrawal changes her record. Waitlist position is whatever the roster read says; when the read gives none, it is null rather than estimated.

*Statement correction.* Her dietary/accessibility declaration is superseded by a new version with a recorded instant; the earlier version stays readable. She cannot delete a declaration, and she cannot declare for anyone else. Whether the catering order already placed against the old code is revised is the caterer's act, out of scope here.

*Terminal paths.* Withdrawal is terminal for that registration; a fresh registration for the same session creates a new record. A withdrawn registration accepts no statement correction. Her account may be closed; closed accounts cannot register but can still read their own history.

*Identity and visibility.* The signed-in invitee is fixed by the session; no tool accepts another invitee's reference. She reads only public-safe schedule fields (kind, local time, room, confirmed places) and her own registrations, statements and counts — never other invitees' names, statement contents, roster internals, catering lines or travel data. Caller assertions cannot contradict a predecessor event: she cannot claim a confirmed place, a schedule version, a capacity or a session reference the mirrors do not show.

*Temporal rules.* All local times are America/Indiana/Indianapolis; instants are stored with offset so 20 July 10:00 local is 14:00Z. The forum runs 6–7 August 2026; the roundtable lunch is delivered 12:00 on 7 August, which the portal never books or confirms. Registration is possible only while the current published version lists the meeting and the availability read keeps registration open — no separate closing date is invented.

*Sourced vs. adapted.* Shared/fixed: code sets, roles, the forum dates, the 18-of-20 roundtable position, the two meetings and the cited-reference vocabulary. Vendor-sourced: the capacity/availability and per-question-answer model and the JSON error and pagination shapes (Eventbrite API v3). Simulated: waitlist admission, held places, waitlist position, and the local status set.

*Open brief ambiguity (reported, not resolved here).* The workflow says the invitee "joins the roundtable waitlist because the 20 places are taken", while the shared facts say 20 places with 18 confirmed — two places remain. A literal reading would confirm her for the roundtable, which would then exceed the 18-headcount confirmation the caterer orders against. Recommended resolution preserving every fixed fact: the two remaining places are **held** (the roundtable has a speaker and panelists within the 20), so the availability read is places 20, confirmed 18, held 2, registration open for invitees false-or-no-place, waitlist open — making the waitlist correct, the headcount of 18 and the 18-lunch order still valid. Draft should adopt that split (or an equivalent roster-read shape) rather than let the portal confirm a 19th place.

*Other items for Draft.* Whether the KEYNOTE's 40-seat block is treated as places for her keynote registration (recommended: yes, published confirmed places 40, so her keynote registration confirms); whether statements are per-registration or per-invitee (recommended per-registration); whether a registration draft stage is needed (recommended no — an unsent draft is absent from her list and from any count); and all local identifiers, envelopes and reason-code spellings.

6. **Reference Data**

| Catalogue | Entries (closed) | Used by |
|---|---|---|
| Meeting kind | KEYNOTE, ROUNDTABLE, BRIEFING | schedule mirror, registration eligibility |
| Dietary code | NONE, VEGETARIAN, VEGAN, GLUTEN_FREE, NUT_FREE | statement versions on registrations |
| Accessibility code | NONE, STEP_FREE, WHEELCHAIR_SPACE, SIGN_INTERPRETER | statement versions on registrations |
| Local registration status (local, not shared) | CONFIRMED, WAITLISTED, WITHDRAWN | her status read and decision logic |
| Local refusal reasons (local) | NO_PLACES_NO_WAITLIST, REGISTRATION_CLOSED, NO_AVAILABILITY_READ, UNKNOWN_SESSION, SUPERSEDED_SCHEDULE_VERSION, INVALID_CODE, DUPLICATE_REGISTRATION | registration refusals |
| Time zone | America/Indiana/Indianapolis (EDT, UTC−4) | every local time and instant |

Prerequisite data Draft must seed so one registration is reachable: her profile; mirrored schedule version 1 with the two meetings (rooms unassigned); availability reads for the two sessions; nothing else. The shared catalogue members above are fixed inputs — implement all of them, not a subset.

7. **Response Examples**

Verified source shapes (Eventbrite API v3 documentation, `developer.eventbrite.com/docs`), kept minimal and clearly not the local envelopes:

`GET /v3/events/{event_id}/ticket_classes/` — list with pagination:
```json
{
  "pagination": {"object_count": 1, "page_number": 1, "page_size": 50,
                 "page_count": 1, "has_more_items": false, "continuation": "opaque-token"},
  "ticket_classes": [
    {"id": "123", "event_id": "456", "name": "Roundtable", "free": true,
     "quantity_total": 20, "quantity_sold": 18, "has_availability": true,
     "on_sale_status": "AVAILABLE", "hidden": false,
     "sales_start": "2026-07-01T00:00:00Z", "sales_end": null,
     "minimum_quantity": 1, "maximum_quantity": 1}
  ]
}
```
Note the documented semantics: `has_availability` is true while `quantity_sold < quantity_total`, and nothing in the object can express places withheld from a given invitee or a waitlist — which is exactly why the portal's AvailabilityRead and waitlist are adaptations.

`GET /v3/events/{event_id}/attendees/{attendee_id}/`:
```json
{
  "id": "789", "order_id": "1001", "event_id": "456", "ticket_class_id": "123",
  "status": "ATTENDING", "cancelled": false, "refunded": false, "checked_in": false,
  "quantity": 1,
  "profile": {"name": "Lena Kowalski", "email": "l.kowalski@example.org",
              "first_name": "Lena", "last_name": "Kowalski"},
  "answers": [{"question_id": "55", "question": "Dietary requirement",
               "type": "dropdown", "answer": "VEGETARIAN"}],
  "created": "2026-07-20T14:05:00Z", "changed": "2026-07-20T14:05:00Z"
}
```
Documented attendee `status` values are ATTENDING, NOT_ATTENDING and CHECKED_IN; there is no waitlist status and no position field — the portal's CONFIRMED/WAITLISTED/WITHDRAWN set and position are simulation choices. Question types are documented per event question object (`GET /v3/events/{event_id}/questions/`), with `choices` for selection types; the exact type string list is not reproduced here.

Error shape (documented envelope; exact codes/messages unverified):
```json
{"status_code": 400, "error": "INVALID_REQUEST", "error_description": "<human-readable detail>"}
```

Local mirror, registration, statement, list and pagination JSON, plus the concrete waitlist/availability read fixture, are left to Draft; the established business fields and consequences are in Entities and State & Rules above.

Sources relied on: Eventbrite API v3 reference documentation (Ticket Class, Attendee, Order, Event Question, pagination and error sections) at `developer.eventbrite.com/docs`; Sched.com public API documentation (`sched.com/api`) for the published-session read analogue; the supplied ConferenceTeam brief for all business facts, code sets and cited references. No waitlist API behaviour is asserted for any vendor.