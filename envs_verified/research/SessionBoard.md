1. **Direction**
Build **SessionBoard**, the program manager's versioned schedule of record for the 2026 Watershed Practice Forum at Kettler Hall (Bloomington, Indiana). It fills the ecosystem's missing middle: a stable, citable session identity plus numbered public schedule versions that pin the peer-owned speaker-visit and room-booking references, and that move, cancel and reinstate meetings without erasing any earlier version.

2. **Overview**
One signed-in operator (the program manager) maintains the forum schedule for 6–7 August 2026: two meetings in the opening case — the keynote (KEYNOTE, Fri 7 Aug, 09:00–10:00, Kettler Auditorium, 40-seat block) and the practitioner roundtable (ROUNDTABLE, Fri 7 Aug, 12:30–13:30, Room 214, 20 places). The operator records the peer references the ecosystem hands over (the SpeakerDesk **visit reference** and the VenueBook **room booking reference**, each with the small mirrored display facts peers need), pins them to the two meetings, publishes numbered public schedule versions, and afterwards moves, cancels, reinstates or corrects one meeting while the other stays valid.

Verified source grounding: the semantics of "stable identifier + monotonically increasing revision + cancelled status + never-edited published snapshot" are taken from **iCalendar / iTIP (RFC 5545, RFC 5546)**, the iCalendar publishing extensions (**RFC 7986**), CalDAV collection-change semantics (**RFC 4791 §5.3.4 getctag**, conditional requests per **RFC 7232**), and the **schema.org Event vocabulary** (`eventStatus`, `previousStartDate`, `location`/`Place.maximumAttendeeCapacity`, `eventSchedule`). Public-schedule field naming also follows the published **Sessionize Web API v2 "Sessions" view** shape (`id`, `title`, `startsAt`, `endsAt`, `roomId`, `room`, `speakers`). No live documentation was reachable in this run (no web tools); RFC facts below are high confidence, the Sessionize field list is medium confidence and is used only as naming precedent, never as a required envelope.

Scope and exclusions: SessionBoard owns the **schedule of record and its published versions only**. It does not own room inventory, capacities or booking lines (VenueBook), the visit's windows/codes (SpeakerDesk), registrations, waitlists or headcounts (GuestList), catering orders (CateringDesk), or invitee self-service (AttendeePortal). It never edits a peer fact; it mirrors the reference and the few display values the ecosystem explicitly hands it (room name, capacity, delivery address, speaker display name).

3. **Entities**
*(Field sets are the consequential ones established by the ecosystem brief and the sources above; local status catalogs, ID formats and state layout are left to Draft.)*

- **Meeting / Session (schedule-of-record identity).** One scheduled forum meeting. Carries `session_reference` — the stable, citable identifier the ecosystem lists as a shared cited reference (GuestList mirrors it, VenueBook's session mirror names it, AttendeePortal reads it in the published schedule) — plus `meeting_kind` (shared closed set), `current_revision_number`, lifecycle `session_status`, and creation/update stamps. The reference is never reissued for a different meeting (RFC 5545 §3.8.4.7 UID semantics: an identifier persists across revisions and is not reused). Owned by SessionBoard; the display detail lives only on revisions.
- **Session revision (immutable numbered snapshot).** The only carrier of schedule detail: `revision_number`, `revision_status`, `supersedes_revision_number`, `recorded_at`/`dtstamp`-equivalent, `local_date`, `start_local_time`, `end_local_time`, `time_zone` (America/Indiana/Indianapolis), derived `start_at_utc`/`end_at_utc`, `title`, optional `public_summary`, optional internal note (never public), `room_booking_reference` + mirrored `room_name`/`room_capacity` (both nullable before the pin), `visit_reference` + mirrored `speaker_display_name` + `visit_version_read` (nullable), optional `places` (published place count), `change_type`, `change_reason_code`, `change_summary`, and on a move the previous local date/time/room (the `previousStartDate` analogue). End is **non-inclusive** and must be later than start; duration and end are mutually exclusive alternatives (RFC 5545 §3.6.1, §3.8.2.2). Cancelled revisions carry a cancellation reason code and note and keep the reference readable (RFC 5545 §3.8.1.11 `STATUS:CANCELLED`).
- **Visit mirror (peer read).** `visit_reference`, `visit_version_number` read, `speaker_display_name`, optional dietary/accessibility codes *as read*, `visit_standing` as recorded by the operator, `received_at`, plus a void/correction trail. It is evidence of a read, not a lock: a later visit revision (e.g., a 22:15 rail arrival) does **not** invalidate the pinned session (RFC 5545: same UID, higher SEQUENCE — consumers holding the UID need no new schedule publication for an unrelated peer change).
- **Room-booking mirror (peer read).** `room_booking_reference`, `booking_version_number` read, room `room_code`/`room_name`, `capacity`, `delivery_address`, the booked window lines (local date, start, end), `booking_status`, `received_at`, with correction/void. Room facts are VenueBook's; SessionBoard keeps the display copy it was handed and never changes a room.
- **Published schedule version (immutable public snapshot).** `schedule_version_number` (monotonic), `published_at`, `supersedes_schedule_version_number`, publication status (current / superseded-by n), and one **schedule entry** per session: `session_reference`, `revision_number` snapshotted, `meeting_kind`, local date/time (and offset), `room_name`, `places`, `speaker_display_name`, `entry_status` (scheduled / cancelled), public title/summary. Entries are frozen: a later correction produces a new version, never an edit (RFC 7986 published-calendar + iTIP ordering: a revision is ordered by an increasing sequence number, and the previously published snapshot remains readable).
- **Session event (append-only audit).** Event kind (revision recorded, peer reference recorded/corrected/voided, version published, version superseded), session reference, revision number, schedule version number, occurred-at, reason code, note, changed fields.

4. **Tools**
Source endpoints do not exist for this member (it is an ecosystem-defined desk, not a vendor product), so the following are the workflow capabilities SessionBoard must expose; names/signatures are Draft's. Two documented constraints shape them: **optimistic concurrency** on every write (a caller supplies the expected session revision or expected schedule version, as ETag/`If-Match` does in CalDAV, RFC 4791 / RFC 7232), and **publication is a separate act** from the write (iTIP: the component revision and the message that carries it are distinct).

Discovery and reads
- Reference data read: shared meeting kinds, session statuses, change types, reason codes, the forum window and the time-zone/offset rule, so no write is made from a guessed code.
- Session discovery: by kind, local date, status, `visit_reference`, `room_booking_reference`, published/unpublished.
- Session read: identity, status, current revision, full revision chain with supersession links, the peer mirrors it relies on, and the schedule version in which it is currently published (null if unpublished) — this is the **session record** VenueBook mirrors for an affected booking, so it must name speaker display name, room name, meeting kind, local start/end and the schedule version.
- Frozen revision read: one exact revision, for proving what the schedule said earlier.
- Published version read / version history: a numbered version's entries, and the list of published versions with supersession links.
- Public schedule read: public-safe projection of the current published version (or an explicitly requested version), with meeting kind, local time and offset, room name, places, entry status, and no internal notes, no unpublished revisions, no peer references required to be exposed. It returns the `schedule_version_number` the reader can cite ("reads schedule version 2"), and a reader that holds an older number must be able to see that a newer version exists (supersession pointer — the `getctag` role).

Writes
- Record visit reference: mirror the SpeakerDesk visit reference with the speaker display name and the version read; refuse a duplicate active mirror for the same visit and require a coded correction path for a mis-keyed one.
- Record room-booking reference: mirror the VenueBook room booking reference with room name, capacity, delivery address and booked window lines; same duplicate/correction discipline.
- Correct / void peer mirror: retire a mis-keyed mirror row (wrong booking reference, another speaker's visit) while keeping it readable, so the corrected fact can be recorded in its place and repinned.
- Pin session references: attach the visit reference and/or room-booking reference to one meeting, producing the next session revision; validates kind/date/room/places/overlap rules below; no effect on any published version until publication.
- Move session: change local date/time and/or the pinned room booking reference, appending a revision that records the previous date/time/room and a reason code; a room change is only expressible by pointing at a room booking reference the venue coordinator has already confirmed/revised.
- Cancel session: append a cancellation revision with reason code and note; the reference stays resolvable and the meeting still appears in the next published version as cancelled.
- Reinstate session: append a further revision restoring a scheduled status (and, if needed, new time/room), which is how a cancellation is recovered without erasing it.
- Correct session: repair a mis-keyed detail (wrong kind, date, time, title, places) as a correction-typed revision, explicitly distinct from a program move.
- Preview schedule version: read-only validation of what publishing would produce — unpinned room, unpinned visit, mirrored visit standing withdrawn/unknown, session outside the mirrored booked window, published places above mirrored capacity, room overlap between two live sessions, the same visit pinned to two overlapping sessions, no change since the current version — returning coded findings.
- Publish schedule version: allocate the next number, snapshot every session's current revision into immutable entries, and mark the previous version superseded-by.
- Optional (Draft may omit): schedule a new meeting (the BRIEFING kind in the shared code set makes this plausible), and withdraw a published version that should never have been public — if included, withdrawal must be a readable marker plus a superseding publication, never a deletion.

5. **State & Rules**
Sourced semantics (high confidence, RFC 5545/5546/7986/4791, schema.org Event):
- **Stable identity, numbered revisions.** A session keeps one identifier across its life; each significant revision is ordered by a monotonically increasing number; a revision never edits its predecessor. Cancellation is a status on a new revision, not a deletion; reinstatement is a further revision with a higher number and a scheduled/confirmed status (iCalendar `SEQUENCE` + `STATUS`; schema.org `eventStatus`). The previously published snapshot stays readable forever.
- **Local time with a zone, UTC derived.** Times are local wall-clock with `TZID=America/Indiana/Indianapolis`; the UTC instant is derived from the zone (EDT, UTC−4 on 6–8 August 2026). A revision that changes the local time without changing the offset must not silently change the UTC instant, and vice versa; both are stored per revision.
- **Half-open, non-inclusive end.** A session occupies [start, end); `end` must be later than `start`; a session cannot both carry an end time and a duration. Overlap tests (room conflict, speaker conflict) use this interval semantics (RFC 5545 VEVENT/VFREEBUSY).
- **Room is a reference plus a display copy.** iCalendar's `LOCATION` is only free text; structured location/resources were added later (RFC 9073 `LOCATION-TYPE`/`RESOURCE`). SessionBoard therefore pins the VenueBook `room_booking_reference` as the authoritative pointer and keeps the handed-over room name/capacity/address only as display copy. A room change is only confirmable in VenueBook; SessionBoard can never invent or alter a room.
- **Speaker identity vs display name.** The visit reference is the identity; the speaker's name is display text recorded beside it (the same split as iCalendar `UID` vs `SUMMARY`, or `ATTENDEE` address vs `CN`). This is why the session record can "name the speaker" while the citable fact remains SpeakerDesk's reference.
- **Publication is versioned and citable.** A published schedule version is an immutable snapshot with a monotonic number and a supersession pointer; a consumer that read version n can detect that version n+1 exists (CalDAV `getctag` role). Readers cite the number they read.

Simulator/ecosystem rules (marked as local policy, not vendor behaviour):
- **What publishing requires.** Every session in a published version has a `meeting_kind`, a local date inside the forum window (6–7 August 2026), a start and end, and — for the case at hand — both a room-booking pin and a visit pin; a session with an unpinned room or an unpinned speaker is a blocking finding in the preview (the ecosystem's step 4 pins both to both meetings before version 2 exists).
- **Unpublished revisions are not public.** Session revisions recorded after a publication are invisible to the public read until the next publication. This is the "unsent draft" surface for this member: a mis-pin made before publishing is fixed by another revision and never reaches the public, so no wrong version has to be published first.
- **A published version is never edited.** A wrong room, wrong time, wrong speaker name or wrong places value in a published version is corrected by a new session revision plus a superseding published version that names the version it replaces; the old version stays readable and marked superseded. Publishing an unchanged schedule is refused ("no change since version n") rather than consuming a number.
- **Peer changes that do not touch the session.** A visit revision (later arrival, changed dietary or accessibility code) or a changed headcount/catering fact does **not** invalidate the published version and does not require republication: the schedule pins the visit reference, not a version. This is the documented basis for the ecosystem's alternate path (rail change → 22:15 arrival → travel and visit revised, while "the 09:00 keynote" and the published schedule stay unchanged).
- **Peer evidence that stops standing.** If the mirrored visit standing becomes withdrawn, or the mirrored room booking is released, the pinned revision is no longer citable: the preview reports the finding, no new published version may name a withdrawn visit, and the operator must either repin (a different visit/booking reference) or cancel the session, then publish a superseding version. Immutable peer evidence is retired or replaced by a new reference, never force-dispatched.
- **Room window containment.** A session's window must lie inside the booked window of the pinned room booking line for that local date, using the mirrored booking lines; a move outside it requires the venue coordinator to revise the booking first and the operator to repin the revised booking reference. (Local policy derived from the VenueBook → SessionBoard handoff, which fixes room, capacity and the service window.)
- **Places versus capacity.** The published place count is a program-side allotment that must not exceed the mirrored room capacity (schema.org puts `maximumAttendeeCapacity` on the Place, i.e. the venue owns capacity); the number of *registered* participants is GuestList's and is never stored here. Opening case values: roundtable 20 places, auditorium block 40.
- **Conflict rules.** Two live sessions in the same pinned room may not overlap; one visit reference may not be pinned to two overlapping live sessions (speaker double-booked). Conflicts block publication and block a move that creates them, naming the conflicting session.
- **Correction versus move.** A mis-keyed date/time/kind is a `CORRECTION` revision; a deliberate programme change is a `MOVE` with a reason code; cancellation and reinstatement are their own types. Every revision records its type and reason so the audit reads correctly later.
- **Mistaken identity/reference inputs.** A visit mirror recorded against another speaker's visit, or a room booking mirror keyed from a wrong reference, is voided (readable as voided) and replaced; any session revision that pinned the wrong mirror is corrected by a further revision, and any published version carrying the wrong name/reference is superseded.
- **Time discipline.** Publication and revision timestamps are at or after the shared `initial_time` (2026-07-20T14:00:00Z = 10:00 local); no future-dated publication is invented, and the forum sessions themselves remain legitimately future.
- **Peer-field observation (not a SessionBoard blocker).** The ecosystem states the headcount is "as of 20 July 12:00 local", i.e. 16:00Z, two hours after the shared opening instant (14:00Z). That cut-off belongs to GuestList, and SessionBoard neither consumes nor validates it; flagging it here so the peer member can settle its own clock semantics.
- **Unknown / left to Draft.** Whether opening schedule version 1 already carries both meetings' times and places (the ecosystem states only that version 1 has "no speaker or room pinned", and that version 2 is what creates the record everyone reads). Recommended reading: version 1 publishes both meetings with their session references and planned local times/places but no pins, so GuestList can mirror session references from version 1 and version 2 adds speaker and room. Also left open: whether a schedule version can be withdrawn, whether the keynote publishes 40 places, and the exact status vocabulary mapping (SCHEDULED/CANCELLED locally vs iCalendar CONFIRMED/TENTATIVE/CANCELLED).

6. **Reference Data**
- **Meeting kind** (shared closed set, fixed input): `KEYNOTE`, `ROUNDTABLE`, `BRIEFING`. SessionBoard validates every session's kind against it; `BRIEFING` is unused in the opening case.
- **Session status**: a small closed set for the session record (scheduled / cancelled, plus a tentative value if Draft maps to iCalendar's `CONFIRMED`/`TENTATIVE`/`CANCELLED`); the published entry status is scheduled/cancelled.
- **Change types**: `PIN`, `MOVE`, `CORRECTION`, `CANCELLATION`, `REINSTATEMENT`, `PLACES_CHANGE`.
- **Reason codes** (representative): `SPEAKER_REQUEST`, `PROGRAMME_REVISION`, `ROOM_CHANGE`, `VISIT_WITHDRAWN`, `ROOM_BOOKING_RELEASED`, `MIS_KEYED`, `RAIL_TIMETABLE_CHANGE` (used by peers; SessionBoard only needs it if it records a reason for repinning).
- **Calendar constants**: time zone `America/Indiana/Indianapolis` (EDT, UTC−4 across 6–8 Aug 2026); forum window 6–7 August 2026; the local↔UTC offset rule.
- **Prerequisite peer data (not seed catalogs)**: at least one active **visit reference** with the speaker display name (SpeakerDesk) and one active **room booking reference** with room name, capacity, delivery address and booked window lines (VenueBook) must be recorded before the two meetings can be pinned and version 2 published. These arrive only by the operator recording what the peer desk issued; a seeded example is not a closed eligibility list, and SessionBoard must accept a corrected or additional peer reference the same way.
- **Opening record required by the shared facts**: one published schedule version (version 1) containing the keynote and roundtable meetings with no visit or room pin, published no later than the shared opening instant; no other session, no version 2.

7. **Response Examples**
Documented source shapes only; SessionBoard's own record, list, pagination and error JSON is a local adaptation and is left to Draft.

**iCalendar VEVENT — stable UID, revision ordering, local time with TZID, non-inclusive end, cancelled status (RFC 5545 §3.6.1, §3.8.2.1–2, §3.8.1.11, §3.8.4.7, §3.8.7.4; RFC 5546 ordering for REQUEST/CANCEL):**
```
BEGIN:VEVENT
UID:watershed-2026-roundtable@kettler.example.edu
DTSTAMP:20260720T140000Z
DTSTART;TZID=America/Indiana/Indianapolis:20260807T123000
DTEND;TZID=America/Indiana/Indianapolis:20260807T133000
SUMMARY:Watershed Practice Forum - Practitioner Roundtable
LOCATION:Kettler Hall\, Room 214
STATUS:CONFIRMED
SEQUENCE:1
END:VEVENT
```
Cancellation of the same meeting (same `UID`, higher `SEQUENCE`, `STATUS:CANCELLED`; iTIP carries it as `METHOD:CANCEL`):
```
BEGIN:VEVENT
UID:watershed-2026-roundtable@kettler.example.edu
DTSTAMP:20260720T150000Z
DTSTART;TZID=America/Indiana/Indianapolis:20260807T123000
DTEND;TZID=America/Indiana/Indianapolis:20260807T133000
SUMMARY:Watershed Practice Forum - Practitioner Roundtable
LOCATION:Kettler Hall\, Room 214
STATUS:CANCELLED
SEQUENCE:2
END:VEVENT
```

**schema.org Event JSON-LD — status, previous start date retained on a move, room capacity on the Place (schema.org Event / Place):**
```json
{
  "@context": "https://schema.org",
  "@type": "Event",
  "name": "Watershed Practice Forum - Keynote",
  "startDate": "2026-08-07T09:00:00-04:00",
  "endDate": "2026-08-07T10:00:00-04:00",
  "eventStatus": "https://schema.org/EventScheduled",
  "previousStartDate": "2026-08-07T08:30:00-04:00",
  "location": {
    "@type": "Place",
    "name": "Kettler Auditorium",
    "maximumAttendeeCapacity": 40
  }
}
```

**Sessionize Web API v2 published-schedule shape (medium confidence — naming precedent only; not required by SessionBoard):** `GET https://sessionize.com/api/v2/{eventId}/view/Sessions` returns date groups whose `sessions[]` carry a stable string `id`, `title`, `description`, `startsAt`/`endsAt` (ISO-8601 local), `isServiceSession`, `isPlenary`, `roomId` and `room` (display name), and `speakers[]` with `id`/`name`. This is the closest public precedent for "session id + room name + ISO start/end + named speaker" and supports keeping the room name as display text beside a reference.

**Unverified for this member:** there is no vendor API for SessionBoard; the peer references it pins are ecosystem-defined, and their exact wire form belongs to SpeakerDesk and VenueBook. Local envelopes, error codes, pagination and ID formats remain Draft's, constrained only by the rules above.