1. **Direction**
   `CalendarGuard` — the executive chief-of-staff member of `VitaConcierge`: a single signed-in coordinator's calendar-conflict solver, trip-policy/budget gate, booking-clearance authority, atomic calendar-itinerary lifecycle, and client/assistant briefing hub for case `USR-2026-309`. It fills the coordination gap between already-decided peer facts (rail/hotel manifest, dining/delivery dossier, drift rules, weather/transfer advisory) and the principal's calendar and communications.

2. **Overview**
   Operator: coordinator `CON-SH-04`, signed in as the executive chief-of-staff at Horizon Executive Mobility & Life Concierge, Asia/Shanghai (`UTC+8`), currency CNY, opening instant `2026-09-24T01:00:00Z` (09:00 local). One connected workflow: mirror the peer-owned facts for Dr. Lin Wei's `2026-09-25` trip, run the `3200.00 CNY` budget + dietary/safety/distance policy gate, grant clearance, detect calendar overlaps and transfer-buffer shortfalls, commit the whole five-block itinerary atomically, and dispatch Dr. Lin's briefing; the correction workflow re-grants clearance on new evidence, supersedes the itinerary revision, and issues a revised briefing. Scope excludes creating or editing rail/hotel inventory, menus, tables, deliveries, dossiers, or preference rules — all of those arrive as read-only mirrored facts with `source_system` + `source_ref`. Real-world grounding: Google Calendar API v3 for event/FreeBusy mechanics and iCalendar RFC 5545 / iTIP RFC 5546 for revision and cancellation identity; the budget cap, clearance, and briefing semantics are simulator-local business adaptations because no vendor API performs corporate travel clearance or executive briefing dispatch.

3. **Entities**
   - **TripCase** — one case per principal/trip date; keys `case_ref = "USR-2026-309"`, `coordinator_ref = "CON-SH-04"`, `trip_date = "2026-09-25"`, `timezone = "Asia/Shanghai"`, `currency = "CNY"`, `budget_cap = 3200.00`, `workspace = "/concierge/2026-09-25/USR-2026-309/"`. Holds the mirrored peer facts as read-only evidence snapshots, each with `source_system` (`TransitStayHub`, `LocalLifeBox`, `PrefMemoryHub`, `GeoChronoEngine`), `source_ref`, and `version_digest`. Owned by CalendarGuard; peer facts are never mutated here.
   - **CostLine** (child of TripCase) — `line_ref` (e.g. `RAIL-G7307`, `HOTEL-HTL-WESTLAKE-12`, `DINING-DIN-LAKESIDE-05`, `DELIVERY-PHM-HZ-03`), `category` (`rail|hotel|dining|delivery`), `amount` (decimal, minor-unit precision), `currency = CNY`, `status` (`confirmed` required for counting). Opening case total once mirrored: 117.00 + 1180.00 + 560.00 + 96.00 = **1953.00 CNY**, leaving 1247.00 CNY headroom.
   - **PolicyGateResult** — immutable evaluation record: `gate_ref`, `case_ref`, evaluated evidence digests, per-check outcomes from a closed check-code set, `verdict` (`passed|failed`), `blocking_check_codes[]`, `evaluated_at`. Superseded by re-evaluation, never edited.
   - **BookingClearance** — the authorising artefact: `clearance_ref`, `case_ref`, `scope` (covered cost lines + itinerary content digest + peer evidence digests), `status` (`granted|revoked|expired`), `granted_at`, `grant_basis` (gate_ref + policy digest), `revoked_at`, `revocation_reason`. Bound to one evidence digest; a changed peer fact or policy digest makes it stale (equivalent to revoked for commit purposes). Issued only by a passed gate.
   - **CalendarBlock** — one calendar event in the itinerary set. Fields follow the documented Google Event resource shape: `block_ref` (local id), `iCalUID` (stable across revisions), `sequence` (integer, incremented per revision, per RFC 5545 §3.8.7.4), `status` (`confirmed|tentative|cancelled`), `summary`, `location`, `start`/`end` (`dateTime` RFC 3339 with `+08:00`, `timeZone` `Asia/Shanghai`; end boundary is **exclusive**), `transparency` (`opaque|transparent`), `visibility`, `category` (`rail|transfer|checkin|dinner|delivery|hotel`), `source_system` + `source_ref` (provenance of the mirrored fact). CalendarGuard-owned lifecycle metadata only.
   - **ItineraryCommit** — atomic revision bundle: `commit_ref`, `case_ref`, `revision` (1, 2, …), `clearance_ref`, `block_refs[]`, `content_digest`, `status` (`committed|superseded`), `committed_at`, `superseded_by`, `supersede_reason`. There is at most one `committed` revision per case.
   - **BriefingDispatch** — `dispatch_ref`, `case_ref`, `revision` (must equal the committed revision), `audience` (`client|assistant|concierge`), `channel` (`email|sms|chat`), `recipient_ref`, `subject`, `body`, `sent_at`, `status` (`sent|superseded|failed`) with an idempotency key of (`case_ref`, `revision`, `audience`, `channel`).
   - **ConciergeNote** — append-only internal note: `note_ref`, `case_ref`, `author_ref = CON-SH-04`, `body` (non-empty, bounded), `created_at`, optional `revision` reference. Never dispatched to the client.

4. **Tools**
   Coordinator-only; no login/session/token/password/`acting_as` parameter anywhere; the operator identity is the seeded coordinator `CON-SH-04`. Local names below are the ones fixed by the ecosystem brief.

   - **check_calendar_conflicts** — inputs: `case_ref`, the proposed block set (category, start, end, location, transparency) and/or a mirrored-itinerary reference, plus the GeoChronoEngine advisory digest carrying the 68-minute `HGH-EAST`→`POI-HZ-SUMMIT` transfer and `+15 min` weather buffer. Reads the coordinator's existing calendar for the enquiry window (source analogue: FreeBusy query, half-open `[start, end)` intervals) and returns overlaps, buffer shortfalls, and timezone/date anomalies without writing anything.
   - **verify_trip_policy_gate** — inputs: `case_ref`, mirrored itinerary + dossier facts, budget cap and the active policy/dietary evidence digests. Evaluates: budget total vs `3200.00 CNY`; currency conformity; zero-chili / zero-shellfish verification present; rail First Class/Quiet Car/Window; hotel non-smoking floor ≥ 10 and ≤ 2.5 km from `POI-HZ-SUMMIT`; rail arrival `11:36 ≤ 12:22` bound; delivery arrival `18:00` = 30 min before the `18:30` dinner; evidence completeness. Emits `PolicyGateResult` (`passed`/`failed` + blocking check codes). No clearance is implied.
   - **grant_booking_clearance** — requires `case_ref` and a `passed` gate whose evidence digests still match the current mirrored facts; refuses on failed/stale gate, missing cost lines, non-CNY amounts, or over-cap totals. Emits a `BookingClearance` bound to that digest.
   - **revoke_booking_clearance** — inputs: `clearance_ref` + reason. Marks `revoked`; subsequent commit of the covered revision is refused and an already-committed itinerary for that clearance is flagged as requiring re-clearance before any briefing.
   - **commit_calendar_itinerary** — atomically creates the whole block set for `case_ref` revision N under a live clearance: all five blocks (`rail 10:48–11:36`, `transfer 11:36–12:44` at the 68-minute weather-buffered duration, `checkin` at `13:30`, `delivery 18:00` at the hotel desk, `dinner 18:30–…`, `hotel` overnight `2026-09-25 → 2026-09-26`) or none. Refuses: no/revoked/stale clearance; a revision that is not strictly greater than the current one; duplicate `iCalUID`; unresolvable conflicts; any block starting before `current_time`. Source analogue for the write: `events.insert` (per-event creation), with preconditions analogous to ETag/`If-Match` on update (412) — the all-or-nothing guarantee is a local adaptation because the API's batch endpoint is not atomic.
   - **supersede_calendar_itinerary** — replaces the committed revision with revision N+1 in one operation: requires a fresh live clearance for the new evidence, a `supersede_reason`, and increased `sequence` on retained `iCalUID`s; prior blocks become `cancelled` (source analogue: iTIP `METHOD:CANCEL` with higher `SEQUENCE`, and Google `events.delete` which yields `status: cancelled`), the prior `ItineraryCommit` becomes `superseded`, and any briefing for the prior revision becomes `superseded` (a revised briefing must be sent). Partial supersede, in-place block edits, and reuse of a cancelled `iCalUID` are refused.
   - **send_client_briefing** — inputs: `case_ref`, `revision`, `audience` (`client|assistant`), `channel` (`email|sms|chat`), body. Allowed only for the currently committed revision with live clearance; idempotent per (`case_ref`,`revision`,`audience`,`channel`); refuses for superseded revisions, unknown revisions, in-progress drafts, or empty body. Source analogue: `events.insert` with `sendUpdates` (`all|externalOnly|none`, default `externalOnly`) and attendees — CalendarGuard's dispatch record is a local envelope, not an email API.
   - **post_concierge_note** — appends an internal note against `case_ref` (optionally referencing a revision); no client dispatch, no state change to clearance or itinerary.
   - Supporting read capabilities Draft should keep minimal: read back the current `ItineraryCommit` and its blocks, and read clearance status/briefing dispatch status (needed to "observe the completed state" and to recover from revocation). Omit generic event CRUD, attendee management, recurrence, and ACL endpoints.

5. **State & Rules**
   - **Lifecycle.** `TripCase` evidence mirrored → `PolicyGateResult` `passed` → `BookingClearance` `granted` → `ItineraryCommit` revision 1 `committed` → `BriefingDispatch` `sent`. Correction branch: new peer evidence → gate re-run → new clearance → revision 2 `committed` + revision 1 `superseded` → revised briefing `sent`, prior briefing `superseded`. Opening state at `2026-09-24T01:00:00Z`: no gate result, no clearance, no committed block, no dispatch; peer facts arrive only as mirrored evidence when the operator supplies them.
   - **Budget rule (sourced from the case brief).** Count only `confirmed` cost lines in CNY: sum must be `≤ 3200.00`. Non-CNY or missing-amount lines are a blocking failure, not a conversion. The opening plan totals `1953.00`, so the check passes with `1247.00` remaining; any added line that pushes the total past the cap fails the gate and no clearance can be granted until the plan changes. Totals are never rounded per line and re-summed differently — sum the exact minor-unit amounts.
   - **Policy/dietary rule.** A `passed` gate requires affirmative evidence that the dining venue is zero-chili and zero-shellfish for the active (post-`2026-06-15`) dietary rule; the allergen result must cite the LocalLifeBox verification, not a coordinator assertion alone. Also required: `First Class` + Quiet Car + Window on the solo rail segment; hotel non-smoking floor ≥ 10 and ≤ 2.5 km from `POI-HZ-SUMMIT`; delivery arrival exactly 30 minutes before dinner (`18:00` for `18:30`); coffee-free electrolyte/stomach-care pack as the delivered item.
   - **Timing rule (sourced from the weather/transfer math).** `HGH-EAST`→`POI-HZ-SUMMIT` = 38 min base + 15 min rain buffer + 15 min station exit = 68 min; the latest acceptable `HGH-EAST` arrival is `12:22` local for the `13:30` check-in. `G7307` (arrive `11:36`) satisfies it; `G7315` (arrive `12:40`) does not and must be refused downstream, not "fixed" in CalendarGuard. If the check-in moves earlier or the rail posts a delay, the bound is recomputed by GeoChronoEngine and the old clearance/briefing become stale — CalendarGuard must not silently keep the old revision valid.
   - **Conflict rule.** Intervals are half-open: overlap iff `start_a < end_b && start_b < end_a`; touching endpoints (rail end `11:36`, transfer start `11:36`) are not conflicts. Opaque blocks at different locations require a transfer block at least as long as the current advisory ETA (68 min); a shorter block is `INSUFFICIENT_TRANSFER_BUFFER`, not a warning. All comparisons normalise to `+08:00`; a supplied timestamp whose offset/`timeZone` contradicts `Asia/Shanghai` (or a `2026-09-26` value used where `2026-09-25` was intended) is a correctable input error that blocks the gate/commit and must not be coerced silently. Google Calendar has no server-side conflict detection beyond busy windows, so buffer logic is a local adaptation layered on FreeBusy semantics.
   - **Clearance scoping and staleness.** A clearance covers exactly one case, one evidence digest, one policy digest, and the named cost lines. Any change to a mirrored fact (new itinerary manifest, changed amount, altered menu verification, revised bound) invalidates the digest match; the next commit/briefing must re-run the gate and re-grant. Revocation is explicit and reversible only by a new `grant_booking_clearance`.
   - **Atomicity and idempotency.** Commit and supersede are all-or-nothing; a failure leaves the previous committed revision intact and creates no partial blocks. Repeated calls with the same case/revision/digest return the existing commit or dispatch rather than duplicating blocks or resending briefings. Only one `committed` revision may exist per case at any time.
   - **Corrections (explicit coverage).** Wrong clock/timezone input → gate/commit refused, operator re-runs with corrected `+08:00` values; wrong case or principal reference in a peer fact → digest/identity mismatch, refusal, re-mirror; clearance revoked after commit → itinerary flagged `clearance_revoked`, no new briefing until re-clearance (and no retroactive rewriting of the block history); briefed-but-wrong revision → supersede then re-send, never edit a sent dispatch; unsent/partial draft → commit can be abandoned only before it succeeds, and abandoning creates no calendar blocks.
   - **Authority boundary.** Mirror-only: CalendarGuard never changes rail, hotel, dining, delivery, dossier, or preference records; it reports the deficiency to be corrected upstream (e.g., rebook to an earlier service) rather than editing those facts itself.
   - **Unknowns / open for Draft.** Google's exact pagination and FreeBusy range limits, whether to seed one unrelated pre-existing calendar block to make conflict detection non-vacuous, and the concrete note/briefing length bounds are unresolved or local choices.

6. **Reference Data**
   - **Check codes** (closed set used by `PolicyGateResult`): `BUDGET_CAP`, `CURRENCY_UNIT`, `EVIDENCE_COMPLETE`, `DIETARY_SAFETY`, `RAIL_CLASS_RULE`, `HOTEL_RULE`, `TIMING_FEASIBILITY`, `DELIVERY_LEAD_TIME`, `CLEARANCE_ACTIVE`, `INSUFFICIENT_TRANSFER_BUFFER`. Needed so a failed gate names its refusal reason.
   - **Block categories:** `rail`, `transfer`, `checkin`, `dinner`, `delivery`, `hotel` — the six members of the one atomic itinerary set; needed to detect missing blocks (e.g., no transfer block ⇒ timing failure).
   - **Dispatch vocabulary:** `audience ∈ {client, assistant}`, `channel ∈ {email, sms, chat}`; `status ∈ {sent, superseded, failed}`. Mirrors the "client/assistant multi-channel dispatch" responsibility.
   - **Google `transparency` values:** `opaque` (busy, default) and `transparent` (free). Only `opaque` blocks participate in conflict detection; all six opening blocks should be `opaque` except any deliberately informational buffer.
   - **Google `status` values:** `confirmed`, `tentative`, `cancelled` — `cancelled` is produced by delete/supersede, matching RFC 5545 `STATUS:CANCELLED`.
   - **Case reference and amount values** come from the shared brief (USR-2026-309, CON-SH-04, 3200.00 cap, 1953.00 plan total); they are inputs here, not a re-derived catalogue. Peer merchant/rail/hotel identifiers (`G7307`, `HTL-WESTLAKE-12`, `DIN-LAKESIDE-05`, `PHM-HZ-03`, `POI-HZ-SUMMIT`) are referenced as opaque `source_ref` values and must not be re-validated against a second catalogue.

7. **Response Examples**
   Verified **source** shapes (Google Calendar API v3; iCalendar RFC 5545/iTIP RFC 5546). Field shapes only — these do not establish opening records; CalendarGuard creates nothing at 09:00 local.

   Event resource as returned by `events.insert` / `events.get` (trimmed; Google supplies defaults for `status`, `transparency`, `visibility`, `sequence`, and `reminders` when omitted):
   ```json
   {
     "kind": "calendar#event",
     "etag": "\"3345678901234567\"",
     "id": "6q7o8h3v1f2a9b0c",
     "status": "confirmed",
     "htmlLink": "https://www.google.com/calendar/event?eid=...",
     "created": "2026-09-24T01:05:12.000Z",
     "updated": "2026-09-24T01:05:12.123Z",
     "summary": "G7307 SHA-HQ -> HGH-EAST",
     "location": "Shanghai Hongqiao Station",
     "creator": {"email": "con-sh-04@horizon.example"},
     "organizer": {"email": "con-sh-04@horizon.example", "self": true},
     "start": {"dateTime": "2026-09-25T10:48:00+08:00", "timeZone": "Asia/Shanghai"},
     "end": {"dateTime": "2026-09-25T11:36:00+08:00", "timeZone": "Asia/Shanghai"},
     "transparency": "opaque",
     "visibility": "private",
     "iCalUID": "g7307-usr-2026-309-20260925@horizon.example",
     "sequence": 0,
     "attendees": [{"email": "lin.wei@example.com", "responseStatus": "needsAction"}],
     "reminders": {"useDefault": false, "overrides": [{"method": "popup", "minutes": 30}]},
     "extendedProperties": {"private": {"case_ref": "USR-2026-309", "source_system": "TransitStayHub"}}
   }
   ```
   Note: `end.dateTime` is exclusive; `sequence` starts at `0`; `iCalUID` is stable across revisions while `id` is per-event.

   FreeBusy response (source of the busy windows used before any write):
   ```json
   {
     "kind": "calendar#freeBusy",
     "timeMin": "2026-09-25T00:00:00+08:00",
     "timeMax": "2026-09-26T00:00:00+08:00",
     "calendars": {
       "con-sh-04@horizon.example": {
         "busy": [{"start": "2026-09-25T09:00:00+08:00", "end": "2026-09-25T09:30:00+08:00"}],
         "errors": [],
         "needsAction": false
       }
     }
   }
   ```

   Precondition failure on a stale-revision update (documented error envelope; useful analogue for refusing supersede/commit against an outdated digest):
   ```json
   {"error": {"code": 412, "message": "Precondition Failed",
     "errors": [{"domain": "global", "reason": "conditionNotMet", "message": "Precondition Failed"}]}}
   ```

   iTIP cancellation excerpt used as the semantic model for supersede (same `UID`, higher `SEQUENCE`, `STATUS:CANCELLED`):
   ```
   METHOD:CANCEL
   BEGIN:VEVENT
   UID:g7307-usr-2026-309-20260925@horizon.example
   SEQUENCE:1
   DTSTAMP:20260924T013000Z
   STATUS:CANCELLED
   END:VEVENT
   ```

   **Local (unverified) shapes.** CalendarGuard's own `PolicyGateResult`, `BookingClearance`, `ItineraryCommit`, `BriefingDispatch`, and `ConciergeNote` JSON, plus list pagination and error envelopes, are simulator-local and left to Draft; the established business fields and consequences are fixed in Entities and State & Rules above (cap `3200.00`, plan total `1953.00`, `12:22` bound, 68-minute transfer, `+15 min` weather buffer, AHK/`Asia/Shanghai` timestamps, revision/sequence and clearance-digest rules).

   Sources relied on (from knowledge of public documentation; no live retrieval in this run): Google Calendar API v3 reference — Events (`insert`, `get`, `list`, `patch`, `update`, `delete`, `instances`), FreeBusy (`freeBusy.query`), and ETag/precondition notes; RFC 5545 (iCalendar: `UID`, `SEQUENCE`, `DTSTAMP`, `STATUS`, `TRANSP`, `LAST-MODIFIED`); RFC 5546 (iTIP `METHOD:REQUEST/CANCEL/REPLY`); RFC 4791 (CalDAV `If-Match` preconditions). The `3200.00 CNY` cap, clearance model, gate check codes, and briefing dispatch are business rules from the shared VitaConcierge brief, not vendor behaviour.