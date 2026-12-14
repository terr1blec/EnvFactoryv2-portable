## 1. Direction

**MeetingDesk** — the team lead's meeting desk for Ridgeline Project Office (Fort Collins, Colorado): meeting series, steering-meeting records, bookings with agenda citations, invitations and attendee responses, and issued minutes. It closes the last gap in the ProjectOffice chain: ChannelDesk owns the dated decision, TaskBoard owns the moved card, WikiSpace owns the published page version, but nothing currently owns the calendar booking, the invitations and responses, or the recorded minutes that let an operator show the Tamarack scope change was reviewed.

## 2. Overview

Operator: the signed-in **team lead** of Ridgeline Project Office (America/Denver; office hours 08:30–17:30 local, Mon–Fri; all amounts USD — no amounts arise here). Two connected workflows:

1. **Book the review.** Read the desk context and the steering-meeting record **MTG-118** (16 July 2026) whose issued minutes state the D‑7 scope change; check the office calendar for conflicts; then book the **Wednesday 22 July 2026 10:00 MDT sprint-planning review** for engagement **MP-2026** with the client approver **R. Sandoval** plus the delivery coordinator and the documentation editor, with agenda items citing task **MP-148**, decision **D‑7** and wiki page **Decision log v4**. The booking issues invitations that later carry accepted/declined/tentative/needs-action responses.
2. **Record the minutes.** After the meeting, record attendance against the invitations, the decisions discussed (by reference and shared state) and the action items, and issue an immutable numbered minutes version that supersedes or is withdrawn rather than edited.

Alternate path (shared brief): if the client withdraws TAM-SC-014, decision D‑7's standing becomes **SUSPENDED**; the 22 July booking is then a **re-baseline session** with the client's finance contact, not a change review — the same record type, a different purpose and different agenda citations, and MP‑148 does not move.

**Source basis and limitation.** This run has no web access, so nothing below is freshly re-verified online. Scheduling semantics are grounded in two publicly documented vendor contracts that I rely on from knowledge and name here rather than link: the **Google Calendar API v3** (`events` resource and `events.insert/patch/update/delete/instances/move`, plus `freeBusy`; developers.google.com/calendar/api/v3/reference) and, for attendance evidence, the **Google Meet REST API v2** (`conferenceRecords`, `participants`, `participantSessions`; developers.google.com/workspace/meet/api/reference/rest). Microsoft Graph's `event` resource, `calendar: getSchedule` and `meetingAttendanceReport` (learn.microsoft.com/graph/api/resources/event) are cited only as an alternative vocabulary — do not blend them with Google field names in one contract. Recurrence follows **RFC 5545 §3.8.5** (`RRULE`), and instants use **RFC 3339** date-time with offset. **Minutes have no vendor resource in any of these APIs** (Meet exposes read-only transcripts/recordings, Graph exposes read-only attendance reports), so the minutes record is a labelled simulator adaptation of meeting-minutes practice, not a vendor endpoint. Field names, enums and defaults below are documented vendor facts; meeting-reference minting, purpose codes, room catalogue, office-hours guard and the minutes model are local design.

**Scope and exclusions.** In scope: series and their recurrence, single bookings, agenda items with opaque peer citations, invitations and responses, reschedule/cancel, attendance and issued minutes, and the local mirror of a decision's standing. Out of scope: sending email (MailDesk), moving tasks or changing due dates (TaskBoard), publishing wiki versions (WikiSpace), decision state ownership (ChannelDesk), document filing (FileRoom), rooms/AV inventory beyond a static catalogue, and payroll or billing of meeting time.

## 3. Entities

**DeskContext** (single, read-only). Office identity "Ridgeline Project Office", `time_zone` `"America/Denver"`, office hours 08:30–17:30 Mon–Fri, signed-in operator (the team lead) with its stable user id, the office calendar id that bookings land on, and the meeting-reference prefix `MTG-`. Every booking is stamped with this organizer; no tool accepts a different organizer. (Local.)

**Contact** (staff and client directory). Stable `contact_id`, `display_name`, `email`, `organization`, `is_external`, `role_label` (e.g. "delivery coordinator", "documentation editor", "client approver"). Invitations must reference a contact id, never free text, so a mis-invited person is corrected by withdrawing one invitation and issuing another. Internal staff are colleagues; `is_external` drives external-only notification semantics (Google `sendUpdates: "externalOnly"`). (Local record; the external-only notion is documented Calendar behaviour.)

**MeetingSeries**. `series_id`, `name`, `engagement_code` (e.g. `MP-2026`), `kind` (see Reference Data), optional `recurrence` expressed as an RFC 5545 line (e.g. `RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=TH`), `default_duration_minutes`, `default_location`, attendee template (contact ids with REQUIRED/OPTIONAL), `status` (active/retired), `owner_contact_id`. A series is the template; it is not itself a booking. Google Calendar models the same idea as `recurrence` on an event plus a `recurringEventId` linking each occurrence to its series master; Microsoft Graph names the master `seriesMaster` and instances `occurrence`/`exception` — either vocabulary is acceptable, not both.

**Meeting** (the booking; owns `meeting_reference`). Fields: `meeting_reference` (`MTG-<n>`, minted at creation from a per-office counter and never reused), `series_id` (nullable for a one-off), `kind` (STEERING, SPRINT_PLANNING_REVIEW, RE_BASELINE, OTHER), `engagement_code`, `summary`, optional `description`, `start`/`end` as **local date + local time + `time_zone` "America/Denver" plus the derived UTC instant** (RFC 3339; July 2026 is MDT, UTC−6), `location` (room code or `VIRTUAL`), `organizer_contact_id`, `status` (**confirmed | tentative | cancelled** — the Google `Event.status` vocabulary), `sequence` (integer, starts at 0, incremented on every material revision, as in Google's `sequence`), `created_at`, `updated_at`, and, when cancelled, `cancelled_at` + `cancellation_reason`. A cancelled meeting keeps its reference, agenda and minutes readable — Google retains deleted/cancelled events as `status: "cancelled"` rather than removing them. No decision state, task state or wiki content is stored on the meeting beyond the opaque references carried by agenda items.

**AgendaItem**. `meeting_reference`, ordered `position`, `title`, `presenter_contact_id` (optional), and one or more **citations**: `{reference_kind, reference, version?}` where `reference_kind` ∈ TASK | DECISION | DOCUMENT | WIKI_PAGE and `reference` is the peer's own identifier exactly as carried by the operator (`MP-148`, `D-7`, the FileRoom document reference, the wiki page name/id). `version` is required for WIKI_PAGE (the shared workflow names "page version 4"), optional for DOCUMENT. Prior values of an edited or withdrawn item stay in the item's history. (Local record; the identifiers are peer-owned.)

**Invitation**. `meeting_reference`, `contact_id`, `role` (**ORGANIZER | REQUIRED | OPTIONAL**; OPTIONAL maps to Google `attendees[].optional`), `response` (**needsAction | accepted | tentative | declined** — the four Google `attendees[].responseStatus` values), `responded_at` (nullable), `response_comment` (nullable), optional `proposed_new_time` `{local_date, start_time, end_time, time_zone}` (nullable), `invitation_status` (**sent | withdrawn**), `invited_at`, `revision`. Responses are append-only history behind a current value; the organizer's own invitation is `accepted` at creation.

**MinutesRecord** (issued minutes). `meeting_reference`, `version` (integer from 1), `held` (boolean) and attendance lines `{contact_id, attendance: attended | absent | excused, joined_at?}`, `discussion` (free text), `decisions[]` `{decision_reference, summary, state}` with `state` from the shared set APPROVED / SUSPENDED / WITHDRAWN, `action_items[]` `{description, owner_contact_id, due_date, task_key?}`, `issued_at`, `issued_by_contact_id`, `status` (**issued | superseded | withdrawn**), `supersedes_version`, `superseded_by_version`, `withdrawal_reason`. Issued versions are immutable; correction is a new version citing the reason. (Simulator adaptation — no vendor minutes resource exists; attendance *evidence* could come from Meet `conferenceRecords.participants.participantSessions`, which are read-only and expire, so the minutes must be locally authored.)

**DecisionStandingMirror** (local mirror, not ownership). `decision_reference` (`D-7`), `state` (APPROVED | SUSPENDED | WITHDRAWN), `effective_date` (a Denver calendar date), `source_meeting_reference` (e.g. MTG-118), `recorded_at`, optional `note`. ChannelDesk owns the decision and its state; this record only holds the standing the team lead read and supplies, and it is what the booking guard consults. MeetingDesk never writes back to ChannelDesk and places no obligation on it.

## 4. Tools

Names, arguments and envelopes are Draft's; below are the capabilities the two workflows need and the documented semantics each rests on.

**Discover and read (needed before any write).**
- Read desk context: operator identity, `America/Denver`, office hours, office calendar id, meeting-reference prefix.
- Read reference data (purposes, statuses, roles, response codes, citation kinds, room catalogue, series catalogue, staff/client contacts).
- List / read meetings, filtered by engagement code, series, kind, status and date window; the read returns start/end in local time plus UTC, `status`, `sequence`, agenda items with citations, invitations with current response, and any issued minutes.
- Read one meeting series (recurrence line, default duration, default location, attendee template).
- List steering-meeting records (meetings of a STEERING series, newest first) so the team lead can find MTG-118 and read the decision it produced.
- Availability read: given a local date window, return busy blocks for the organizer and any requested room. This mirrors Google **`freeBusy`** (`timeMin`/`timeMax` required RFC 3339, `timeZone`, `items[].id` → `calendars[id].busy[].{start,end}`); Microsoft Graph's equivalent is `calendar: getSchedule` with its `availabilityView`. A booking is refused on a conflict.

**Write (each advances state and is refused when its precondition fails).**
- **Mirror the decision standing** read from ChannelDesk (reference, state, effective date, source meeting) so a change-review booking can be gated on APPROVED. Refuses a state outside the shared code set, or a reference already mirrored with a later `effective_date` in the other direction (out-of-order correction must be explicit).
- **Book a meeting**: one guarded write that creates the meeting, its invitations (guests `needsAction`, organizer `accepted`) and its ordered agenda items, and mints `meeting_reference`. Documented analogues: Google `events.insert` with `sendUpdates` (`all` / `externalOnly` / `none`) controlling guest notification, and `conferenceData.createRequest.requestId` as an idempotency token if duplicate submission must be suppressed; `attendees[].responseStatus` and `guestsCanModify` (default `false`), `guestsCanInviteOthers` (default `true`), `guestsCanSeeOtherGuests` (default `true`) are the documented attendee defaults.
- **Add / update / withdraw an agenda item**, keeping earlier text and citations in history; update is how a mis-keyed task key, decision reference or wiki version is corrected without cancelling the meeting.
- **Invite an attendee / withdraw an invitation**: adding issues a new invitation with `needsAction`; withdrawing sets `invitation_status: withdrawn` and keeps the record (Google models removal by dropping the attendee entry, but a booked meeting must stay auditable).
- **Record an attendee response** (`accepted | tentative | declined`, optional comment, optional proposed new time). Documented analogue: an attendee updating its own `responseStatus`; Graph exposes the same act as `event: accept / tentativelyAccept / decline` with `comment`, `proposedNewTime` and `sendResponse`. A proposed new time is recorded only; it does not move the meeting.
- **Correct an attendee response** that was recorded for the wrong person or the wrong verdict, preserving the prior value.
- **Reschedule a meeting**: new local date/time (and optionally room), reason, `sequence` incremented, guests re-notified and their responses reset to `needsAction` except the organizer; the reference is unchanged so citations stay valid.
- **Cancel a meeting**: sets `status: cancelled`, records instant and reason, keeps agenda, invitations and minutes readable; further responses are refused.
- **Correct meeting header facts** (wrong date/time, room, purpose, engagement code, mis-typed summary) with before/after retained and `sequence` incremented — the recovery path for a mis-keyed booking that should not be cancelled and re-created.
- **Record and issue minutes**: stage the minutes for a meeting that has already started, then issue an immutable numbered version; a later correction issues a superseding version with a stated reason, and withdrawal keeps the text readable.

Deliberately omitted: generic event CRUD mirrors, reminders/alarms, attachments, conference-data provisioning, RSVP notification resend loops, and any write into peer systems.

## 5. State & Rules

**Lifecycle.** `confirmed` (or `tentative` while a slot is held pending the client's answer) → optionally `cancelled`. Every material change increments `sequence` and appends a dated history entry; nothing is erased. Minutes run `draft → issued (v1, v2 …) → superseded | withdrawn`. Invitations run `sent → withdrawn`, with responses as an append-only chain behind a current value. (Status vocabulary documented; history model local.)

**Booking preconditions** (refusals): engagement code present; organizer is the signed-in team lead; start and end on the same local Denver date, within 08:30–17:30 Mon–Fri, end no later than 17:30; duration at least 15 minutes; start instant not earlier than the desk's current instant (no backdating — MTG-118 exists only as a fixture, not as a booking the operator can create); no overlap for the organizer and no overlap for the named room, per the availability read; every agenda citation carries the peer identifier exactly as supplied, with `version` required for WIKI_PAGE.

**Decision-standing gate.** Booking a `SPRINT_PLANNING_REVIEW` (a change review) requires a `DecisionStandingMirror` for the cited decision whose state is **APPROVED**; with SUSPENDED or WITHDRAWN the tool refuses that purpose and the operator books `RE_BASELINE` instead, citing the suspension and inviting the client's finance contact. A mirror recorded after the booking does not retroactively rewrite the booking's purpose; the operator must reschedule/correct it explicitly. This is local policy derived from the shared decision-state set and the brief's alternate path — ChannelDesk remains the owner of the state.

**Invitation and response rules.** A response may be recorded only against an existing, non-withdrawn invitation on a non-cancelled meeting; a declined or tentative response never blocks the booking but is visible on the standing read. Responses recorded for a contact who was not invited are refused (the fix is invite-then-record). A guest's proposed new time never changes `start`/`end`; only the organizer's reschedule does. Organizer responses cannot be set by a guest.

**Time and calendar semantics.** All case dates are America/Denver calendar dates, not instants: 16 July 2026 (decision), 17 July (letter), 20 July (effective date), 22 July (review), 31 July (revised due date). Store the zone, not a fixed offset, even though the July window is a constant UTC−6; render UTC instants in local time for the operator. Recurrence, when a booking is made against a series, uses an RFC 5545 `RRULE` line; a cancelled single occurrence of a series must remain visible as cancelled rather than vanish (Google keeps instances with `status: "cancelled"`). No clock skew, no future-event tolerance, and no reading of a future booking as having happened.

**Minutes rules.** Minutes may be staged only once the meeting's start instant has passed; attendance lines must correspond to invitations that existed at the meeting (a withdrawn invitation cannot be marked `attended`); every decision line carries a reference and one of the three shared states; issuing freezes the version; a correction issues version *n+1* naming the reason and leaving version *n* readable; minutes of a cancelled meeting may be issued only as a cancellation note. Minutes record decisions; they do not change a decision's standing.

**Correction coverage (mistaken identity, reference or time).** Wrong person invited → withdraw that invitation, invite the correct contact; response logged against the wrong person → correct the response, prior value retained; mis-keyed date/time/room/purpose/engagement code → header correction with before/after and `sequence` bump; wrong task key, decision reference or wiki version in an agenda item → item update with prior citation retained; booking made against a withdrawn or superseded decision → reschedule/correct purpose rather than cancel-and-recreate if the reference must survive, otherwise cancel and rebook under a new `meeting_reference`. Unsent invitations (booking staged but not confirmed) are simply absent from attendee response state.

**Peer boundaries.** MeetingDesk reads nothing back into ChannelDesk, TaskBoard or WikiSpace, and it does not verify that wiki page version 4 was published or that MP-148 is in Sprint 12 — those are peer-owned facts the operator carries. Caller assertions that contradict a known predecessor fact are refused: a change-review booking whose mirror says SUSPENDED, minutes claiming attendance by a withdrawn invitee, a response for a non-invited contact, or an agenda citation of a wiki page without a version.

**Unknowns / left to Draft.** Whether the 22 July review is a series occurrence or a one-off (the brief fixes only the date, time, purpose and participants); the meeting's duration and room; the meeting-reference value minted next (MTG-118 exists, but the next number must be minted, not assumed); and whether a mistaken cancellation is reversed by reinstatement or by a new booking.

## 6. Reference Data

**Meeting purposes / kinds** (closed, local): `STEERING`, `SPRINT_PLANNING_REVIEW`, `RE_BASELINE`, `OTHER`. Needed to gate the change-review booking and to name the alternate re-baseline session.

**Meeting statuses** (documented, Google `Event.status`): `confirmed`, `tentative`, `cancelled`.

**Invitation roles**: `ORGANIZER`, `REQUIRED`, `OPTIONAL` (OPTIONAL = Google `attendees[].optional`).

**Response codes** (documented, Google `attendees[].responseStatus`): `needsAction`, `accepted`, `tentative`, `declined`. If Draft instead grounds on Microsoft Graph, the equivalent closed set is `none`, `organizer`, `tentativelyAccepted`, `accepted`, `declined`, `notResponded` — use one set, not a blend.

**Decision states** (shared, supplied): `APPROVED`, `SUSPENDED`, `WITHDRAWN`.

**Citation kinds** (local): `TASK`, `DECISION`, `DOCUMENT`, `WIKI_PAGE`.

**Rooms** (local fixtures, three entries): `CANYON` (10 seats), `POUDRE` (6 seats), `VIRTUAL` (video bridge, no seat limit). Needed by the availability read and the room-conflict guard.

**Meeting series** (local fixtures, two entries): "Tamarack Utilities steering call" — engagement `MP-2026`, kind STEERING, `RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=TH`, 60 minutes, 14:00 local (the series MTG-118 belongs to; its own time is a local fixture, not a shared fact); "MP-2026 sprint review" — kind SPRINT_PLANNING_REVIEW, `RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=WE`, 60 minutes, 10:00 local.

**Contacts** (local fixtures): the signed-in team lead (operator, ORGANIZER), Nia Okafor (delivery coordinator, REQUIRED), the documentation editor (REQUIRED), the correspondence coordinator and records clerk (addressable, not invited in this case), **R. Sandoval, Tamarack Utilities — client approver (external, REQUIRED)**, and a Tamarack finance contact (external; name/address a local fixture for the re-baseline path). Client email addresses are fixtures; keep them consistent with MailDesk's client contact if one is seeded.

**Opening fixture** (recommended, consistent with the shared facts): meeting `MTG-118`, series "Tamarack Utilities steering call", kind STEERING, engagement `MP-2026`, status `confirmed`, held **2026-07-16**, local time a fixture, location `VIRTUAL`, invitations to the team lead (organizer), Nia Okafor, the documentation editor and R. Sandoval, and **minutes version 1 issued** stating the decision to move MP-148 to Sprint 12 with revised due date 2026-07-31 and client approver R. Sandoval, and that decision **D-7** was posted in the engagement channel at 16:05 MDT that day. This is the upstream record the team lead reads before booking; the decision's standing itself lives in ChannelDesk. No 22 July booking exists at open — the shared facts say no follow-up meeting is booked.

Peer-supplied identifiers (`MP-2026`, `TAM-SC-014`, `D-7`, `MP-148`) arrive through the operator or an agenda citation; MeetingDesk stores them opaquely and never mints them.

## 7. Response Examples

Verified-source shapes below are reproduced from the named public documentation as I know it; this run could not re-open the pages, so treat exact strings as documentation-derived rather than freshly captured. Local meeting/agenda/invitation/minutes JSON is deliberately left to Draft.

**Google Calendar API v3 — `events.insert` response (Event), minimal but with the consequential fields** (documented; `start.timeZone` is required unless `dateTime` carries an offset; `sequence` increments per revision; cancelled events persist with `status: "cancelled"`):

```json
{
  "kind": "calendar#event",
  "etag": "\"32...\"",
  "id": "abc123",
  "status": "confirmed",
  "htmlLink": "https://www.google.com/calendar/event?eid=...",
  "created": "2026-07-20T15:12:04.000Z",
  "updated": "2026-07-20T15:12:04.000Z",
  "summary": "MP-2026 sprint planning review",
  "description": "Scope change TAM-SC-014 / decision D-7",
  "creator": { "email": "teamlead@example.com", "self": true },
  "organizer": { "email": "teamlead@example.com", "self": true },
  "start": { "dateTime": "2026-07-22T10:00:00-06:00", "timeZone": "America/Denver" },
  "end":   { "dateTime": "2026-07-22T11:00:00-06:00", "timeZone": "America/Denver" },
  "iCalUID": "abc123@google.com",
  "sequence": 0,
  "attendees": [
    { "email": "r.sandoval@example.com", "displayName": "R. Sandoval", "responseStatus": "needsAction" },
    { "email": "nia.okafor@example.com", "responseStatus": "needsAction", "optional": false }
  ],
  "guestsCanInviteOthers": true,
  "guestsCanModify": false,
  "guestsCanSeeOtherGuests": true,
  "eventType": "default"
}
```

**Google Calendar API v3 — `freeBusy` request/response** (`timeMin`/`timeMax` are required RFC 3339; `timeZone` defaults to UTC; each calendar returns `busy` blocks and, on error, an `errors` array):

```json
{ "timeMin": "2026-07-22T08:30:00-06:00", "timeMax": "2026-07-22T17:30:00-06:00",
  "timeZone": "America/Denver", "items": [{ "id": "office-calendar" }, { "id": "room-canyon" }] }
```
```json
{ "kind": "calendar#freeBusy",
  "timeMin": "2026-07-22T14:30:00.000Z", "timeMax": "2026-07-22T23:30:00.000Z",
  "calendars": { "room-canyon": { "busy": [ { "start": "2026-07-22T17:00:00Z", "end": "2026-07-22T18:00:00Z" } ] } } }
```

**Google API error envelope** (documented shape; `reason` values such as `required`, `invalid`, `notFound`, `forbidden`, `conflict`, `rateLimitExceeded`; HTTP 410 with reason `deleted` for a removed resource):

```json
{ "error": { "code": 400, "message": "Invalid time zone", "status": "INVALID_ARGUMENT",
  "errors": [ { "domain": "global", "reason": "invalid", "message": "Invalid time zone" } ] } }
```

**Google Meet REST API v2 — attendance evidence** (read-only, adapted: participants and sessions, not an RSVP record; child resources carry `expireTime`):

```json
{ "participants": [
  { "name": "conferenceRecords/xyz/participants/p1",
    "signedinUser": { "user": "users/1", "displayName": "Nia Okafor" },
    "earliestStartTime": "2026-07-22T16:01:12Z", "latestEndTime": "2026-07-22T17:02:40Z" } ] }
```

**Not verified / left to Draft.** No vendor endpoint exists for authored minutes, agenda citations, purpose codes or meeting references, so local `Meeting`, `AgendaItem`, `Invitation`, `MinutesRecord` and `DecisionStandingMirror` JSON, list pagination and error codes are Draft's design, bounded by the fields and rules in §3–§5. If a Microsoft Graph vocabulary is preferred over Google's for attendee responses or availability, switch the whole surface (one provider), and do not present either as a joint contract.