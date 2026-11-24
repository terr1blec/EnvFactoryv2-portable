1. **Direction**
InterviewDesk — the HiringOffice employer hiring panel's interview-and-decision console for the Cedar Bench Kitchen evening line-cook vacancy (REQ-26-0142 / APP-3107 / SHORT-118). It fills the gap between ApplicationDesk's released shortlist and PlacementDesk's offer: nobody in the catalogue yet owns the appointment (proposed slots, confirmation, reschedule, cancellation, attendance) or the panel's advance/decline decision returned by application reference.

2. **Overview**
One signed-in operator — the employer's panel coordinator, working with the agency interview scheduler — receives the selected shortlist from ApplicationDesk, offers and confirms one interview slot for the panel, records attendance (including no-show), records the panel's decision (advance to offer or decline) with its reason and basis, and returns that decision to the recruiter keyed by `application_reference`. Corrections, supersessions, cancellations and candidate withdrawals leave an append-only trail; the desk never issues an offer, never changes pay, and never re-screens.

Source basis and limits (no live search this run; all sources from public documentation knowledge):
- Scheduling/appointment semantics are modelled on the **Calendly v2 API** (Scheduled Events, Invitees, Event Cancellation, No-Show marking, pagination/error envelopes). Confidence: high on object/field names, status vocabularies, cancellation body and pagination envelope; medium on the exact no-show path (`POST /invitees/{invitee_uuid}/mark_absent`) and on the full location-type list.
- Panel-decision semantics are modelled on the **Greenhouse Harvest API v1 scorecard resource** (`GET /v1/scorecards?application_id=…`, `overall_recommendation` vocabulary). Confidence: high on the enum and read-only nature; medium on filter parameter names.
- These are two separate real products used as evidence for two distinct concepts; nothing here is claimed to be one vendor's single API. Greenhouse exposes scorecards read-only, so the supersede/correct path is a **simulator adaptation**, as is the "advance to offer / decline" binary (Greenhouse's `overall_recommendation` is a five-value interviewer recommendation, not a hiring decision).

Scope/exclusions: no offers, pay, placements, employee records, screening decisions, requisition changes, candidate-facing surface, or outbound message delivery. Interviewer invitations are recorded as part of the confirmed appointment, not as delivered messages.

3. **Entities**
- **ShortlistHandoff** (intake record; created by the coordinator from ApplicationDesk's release, idempotent on `shortlist_reference`): `shortlist_reference` (e.g. SHORT-118), `application_reference` (APP-3107), `candidate_reference`, `requisition_reference` (REQ-26-0142), `requisition_version`, `submitted_resume_version`, `submitted_preference_version`, `candidate_full_name`, `candidate_phone`, `candidate_email`, `candidate_location`, `desired_shift`, `max_commute_minutes`, `min_hourly_rate`, `contact_method` (contact/preference values are the *submitted* versions only — the panel gets the public-safe contact facts, never the recruiter's private notes), `panel_note` (the one specific note the recruiter included, nullable), `included_note_references[]`, `released_at`, `received_at`, `case_status`. Business basis: the ecosystem brief's ApplicationDesk → InterviewDesk handoff ("only the selected shortlist reference and the application reference"; the panel sees no full preference history or private notes).
- **InterviewCase** (the panel's case for one application): `case_reference`, `application_reference`, `shortlist_reference`, `requisition_reference`, `status`, `opened_at`, `closed_at`, `close_reason_code`, `current_appointment_reference` (nullable), `decision_reference` (nullable).
- **InterviewSlot** (a proposed time the coordinator offers): `slot_reference`, `case_reference`, `starts_at` (ISO 8601 UTC), `ends_at` (ISO 8601 UTC), `local_starts_at` (America/Boise), `duration_minutes` (integer, default 60), `location_type`, `location_detail` (street address for `physical`, join URL otherwise), `proposed_by`, `proposed_at`, `slot_status` (proposed / confirmed / withdrawn / expired). Calendly analogue: an event type's duration plus a booked `start_time`/`end_time` pair, stored UTC.
- **InterviewAppointment** (the confirmed booking and its history): `appointment_reference`, `case_reference`, `application_reference`, `interview_stage_code`, `panel_members[]` (name + role, at least one), `timezone` (America/Boise), `starts_at`, `ends_at`, `location_type`, `location_detail`, `status`, `confirmed_at`, `confirmed_by`, `supersedes_appointment_reference` (nullable), `superseded_by` (nullable), `cancellation` (nullable object: `canceler_type` ∈ {host, candidate, agency}, `reason`, `cancelled_at`), `attendance` (nullable object: `attendance_code`, `recorded_at`, `recorded_by`, `note`), `created_at`, `updated_at`. Calendly analogue: `scheduled_event` with `status` active/canceled, `start_time`/`end_time` UTC, `location.type`, plus the invitee-level `cancellation{canceled_by, reason, canceler_type}` and `no_show`/`rescheduled` flags — rescheduling there produces a *new* booking linked to the old one, which is why the appointment carries a supersede chain rather than an in-place time edit.
- **PanelDecision** (the panel's outcome, the thing returned downstream): `decision_reference`, `application_reference`, `case_reference`, `appointment_reference`, `decision_code` (closed: `advance_to_offer` | `decline`), `reason_code`, `decision_note`, `decided_at` (UTC), `decided_on_local` (America/Boise date), `panel_members[]`, `recorded_by`, `recorded_at`, `status` (current | superseded | withdrawn), `supersedes_decision_reference`, `superseded_by`, `supersede_reason`. Greenhouse analogue: scorecard with `application_id`, `interview` name, `overall_recommendation`, `submitted_at`, `attributes[]` ratings — read-only in Harvest, hence the local supersede path.
- **InterviewEvent** (append-only audit): `event_reference`, `case_reference`, `application_reference`, `event_type`, `at` (UTC), `local_time`, `actor`, `reason`, `changed_fields`, `peer_reference`.

4. **Tools** (capabilities; local names/signatures/envelopes left to Draft)
Intake & discovery
- **get_reference_data** — closed vocabularies needed before any write: case/appointment statuses, `attendance_code`, `decision_code`, decline/supersede reason codes, `canceler_type`, `location_type`, `interview_stage_code`, panel roles, timezone default (America/Boise). Calendly's cancellation body requires a `reason` **and** a `canceler_type`; Greenhouse's `overall_recommendation` is a fixed enum — both justify keeping reason/canceler/decision values as closed catalogs rather than free text.
- **record_shortlist_handoff** — prerequisite intake from ApplicationDesk (fields above). Refuses a duplicate active handoff for the same `application_reference`, and refuses a handoff whose `requisition_reference`/version or application reference is missing.
- **get_shortlist_handoff**, **list_shortlist_handoffs** — resolve SHORT-118/APP-3107 and the cited versions; list filters: application_reference, requisition_reference, case_status, received_from/to, page/per_page.
Appointment lifecycle
- **request_interview** — create the case if absent and record one or more proposed slots: `application_reference` or `shortlist_reference`, `interview_stage_code`, `duration_minutes`, `panel_members[]`, `location_type`/`location_detail`, `proposed_slots[]` (start/end UTC or local + timezone), optional `panel_note`. Refuses slots in the past relative to current_time, slots outside 08:00–17:00 America/Boise Mon–Fri, overlapping panel-member commitments, and any case already closed or withdrawn.
- **confirm_interview** — confirm exactly one proposed slot, producing the appointment reference and freezing start/end/location/panel. Refuses an expired proposal, a second confirmation on the same case (a change must go through reschedule), a slot that now conflicts, or a case whose application has been withdrawn.
- **reschedule_interview** — supply new future slot(s) against the existing appointment; the old appointment becomes `superseded` with a link, the new one becomes current (mirrors Calendly rescheduling, where the earlier booking is retained with a `rescheduled` flag and linked to the replacement). Refuses reschedule after attendance is recorded or after the original start time.
- **cancel_interview** — cancel with `canceler_type` + `reason` (Calendly: `POST /scheduled_events/{uuid}/cancellation` with `{reason, canceler_type}`; the event persists with `status: "canceled"`). Cancelling does not delete the appointment, does not erase a recorded attendance, and does not by itself close the case.
- **correct_interview** — correct a mis-keyed time, timezone, location or panel list on a *current* appointment with a mandatory correction reason, keeping the prior values in the event trail. This is explicitly a simulator-local correction path: Calendly's API has no in-place edit of a booked event's start time (the sanctioned path there is reschedule), so the two operations must stay distinct in the surface.
- **record_interview_attendance** — `attendance_code` ∈ {attended, no_show_candidate, no_show_panel, not_held}, note, recorded_at. Refuses before the appointment's `starts_at`, on a cancelled or superseded appointment, and on a duplicate attendance record for the same appointment. Calendly analogue: invitee no-show marking plus the event's own status.
Decision lifecycle
- **record_panel_decision** — `application_reference`, `appointment_reference`, `decision_code` (advance_to_offer | decline), `reason_code`, `decision_note`, `decided_at`, `panel_members[]`. Preconditions: a current appointment whose `ends_at` ≤ current_time, attendance recorded (attended or either no-show), case not closed/withdrawn, no existing *current* decision (a re-decision goes through supersede). Effects: one current decision plus a supersession pointer, and a case status of decision_recorded.
- **supersede_panel_decision** — record a replacement decision with `supersede_reason`, retaining the earlier decision as `superseded` with a forward link. Adapts Greenhouse's read-only scorecard reality into a correction-capable local record.
- **record_application_withdrawal** — record the OpeningBoard/ApplicationDesk notice that the application was withdrawn or the case returned for re-screening: `application_reference`, `notice_type` (withdrawn | returned_for_rescreen), `notified_at`, `reason`, `peer_reference`. Blocks confirmation and decision recording, and requires the pending appointment to be cancelled explicitly (or cancels it as `canceler_type: candidate` with the notice as reason) so the trail shows who ended the appointment.
Readback
- **get_panel_decision** — read the current decision **by `application_reference`** (optionally a specific decision_reference or the full superseded chain), which is exactly how the recruiter/PlacementDesk consumes it.
- **get_interview** — one case/appointment with proposals, current appointment, supersede chain, cancellation, attendance, decision link, and the next permitted actions.
- **list_interviews** — filters: application_reference, shortlist_reference, status, attendance_code, decision_code, stage, from/to, page/per_page.
- **list_interview_events** — append-only trail per case or application.

5. **State & Rules**
- **Opening state**: InterviewDesk starts with no handoffs, cases, appointments or decisions. SHORT-118/APP-3107 only exist here after `record_shortlist_handoff`; the 2026-07-23 14:00 interview, the "advance to offer" decision and everything downstream must be created at the proper time, never seeded.
- **Clock and timezone**: current_time 2026-07-20T14:00:00+00:00 = 2026-07-20 08:00 MDT (America/Boise, UTC−6 in July). All stored instants are UTC; the Boise local rendering is derived, never asserted independently. No skew or future tolerance is introduced. The briefed interview of 2026-07-23 14:00 local = 2026-07-23T20:00:00Z.
- **Case lifecycle**: handoff recorded → case open → slots proposed → one confirmed → (reschedule chain) → attendance recorded → decision current → closed. A case can also close as withdrawn/returned without a decision, or cancelled with no decision. Closed cases are read-only except for readback.
- **One current appointment per case; one current decision per application.** A second confirmation or a second decision is refused in favour of the explicit reschedule/supersede path — the same discipline ApplicationDesk and ResultBook already use for versioned decisions.
- **Temporal preconditions** (simulator rules, all grounded in "attendance and outcomes are post-event facts"): proposals must start in the future; attendance cannot be recorded before `starts_at`; a panel decision cannot be recorded before `ends_at`; a no-show decision requires the no-show attendance code; nothing may be recorded against a cancelled, superseded or closed case.
- **Availability and double-booking**: a panel member cannot hold two confirmed appointments with overlapping [starts_at, ends_at); the same candidate cannot be double-booked. Overlap comparison is on UTC instants, so a DST or timezone mistake surfaces as a conflict rather than a silent double booking.
- **Cancellation vs correction vs reschedule**: cancellation preserves the booking with `status: canceled` and a canceler/reason; reschedule creates a linked replacement; correction fixes a mis-keyed value on the current appointment with a reason and an audit entry. A known-wrong start time must be correctable or reschedulable — never forced into attendance or a decision.
- **Withdrawal precedence**: a withdrawal notice for the application blocks new confirmations and blocks decision recording. If it arrives before a decision, the case closes with no decision (the recruiter closes APP-3107 in ApplicationDesk and no interview or offer follows). If it arrives after a decision, the decision stands unchanged as the panel's historical record and the case closes with the notice cited — InterviewDesk never rewrites a decision because a later preference change or offer withdrawal happened elsewhere (the 2026-07-30 day-shift preference change and the offer withdrawal are ApplicationDesk/PlacementDesk events).
- **Decision content boundary**: `decision_code` is only advance_to_offer or decline; pay, shift, start date and pre-start conditions are never set here (offer terms belong to PlacementDesk). `advance_to_offer` means "the panel recommends the recruiter proceed", not an offer.
- **Correction of mistaken identity/reference**: a handoff keyed to the wrong application reference is corrected by voiding that handoff (with reason, retained) and recording a new one; appointments and decisions already tied to the voided handoff are marked void/superseded, not deleted. Unsent/never-confirmed proposals are simply `withdrawn` or `expired` and never appear as appointments.
- **Expiry**: an unconfirmed proposal expires at its `starts_at`; expired proposals remain readable with `slot_status: expired` and cannot be confirmed.
- **Unknowns for Draft**: the exact local status catalog, ID formats, pagination and error envelopes, whether interview stage is required, and whether the panel-note passthrough is one note or a list.

6. **Reference Data**
Required lookups (source-grounded where noted, otherwise simulator catalogs derived from the two sources' vocabularies):
- `decision_code`: `advance_to_offer`, `decline`. (Greenhouse `overall_recommendation` values `definitely_recommend` / `yes` / `no` / `definitely_not` / `no_decision` document that a decision vocabulary is closed and enum-like; InterviewDesk's binary is a business choice from the brief.)
- `attendance_code`: `attended`, `no_show_candidate`, `no_show_panel`, `not_held`. (Calendly invitee no-show + event status.)
- `appointment_status`: `requested`, `confirmed`, `completed`, `no_show`, `cancelled`, `superseded`. (Calendly `active`/`canceled` plus invitee `no_show`/`rescheduled`.)
- `canceler_type`: `host`, `candidate`, `agency`. (Calendly `canceler_type` host/invitee.)
- `location_type`: `physical`, `phone`, `video_conference`, `custom`. (Calendly `location.type` values such as physical/zoom/google_conference/custom.)
- `interview_stage_code`: `practical_assessment`, `panel_interview`, `follow_up` — the briefed Cedar Bench Kitchen interview is a single `panel_interview` at the restaurant; stages exist so a practical plus panel round is expressible.
- Decline reason codes (simulator, employer-defined): `insufficient_line_cook_experience`, `food_handler_certification_missing`, `availability_mismatch`, `failed_practical`, `communication_concerns`, `candidate_no_show`, `candidate_withdrew`.
- `case_close_reason`: `decision_recorded`, `application_withdrawn`, `returned_for_rescreen`, `cancelled_no_decision`.
- Timezone: `America/Boise`; currency USD (only for reporting the submitted pay floor carried in the handoff, never for offer terms).
- Prerequisite data Draft must seed: none beyond these catalogs — every case record arrives through the handoff tool. The Cedar Bench Kitchen venue detail (restaurant address, Boise ID) may be seeded as a location suggestion so `location_type: physical` has a realistic value at the 2026-07-23 14:00 booking.

7. **Response Examples**
Two minimal, source-shaped examples. These are *evidence shapes*, not the simulator's envelopes; Draft should design local JSON from Entities/State & Rules rather than copying these, and must not import Calendly or Greenhouse fields the desk does not need.

Calendly v2 (documented shape; confidence high except where noted) — a cancelled scheduled event plus invitee cancellation/no-show facts:
```json
{
  "resource": {
    "uri": "https://api.calendly.com/scheduled_events/GBGBDCAADAEDCRZ2",
    "name": "Interview: Line Cook (Evening)",
    "status": "canceled",
    "start_time": "2026-07-23T20:00:00.000000Z",
    "end_time": "2026-07-23T21:00:00.000000Z",
    "location": { "type": "physical", "location": "Cedar Bench Kitchen, Boise, ID" },
    "created_at": "2026-07-20T15:04:11.000000Z",
    "updated_at": "2026-07-22T17:31:02.000000Z"
  }
}
```
Cancellation request body (documented): `{ "reason": "Panel conflict", "canceler_type": "host" }`; the invitee record then carries `"status": "canceled"` and `"cancellation": { "canceled_by": "...", "reason": "...", "canceler_type": "host" }`. Invitee-level flags `"rescheduled": true`, `"old_invitee": "<uri>"` document the reschedule-creates-a-new-booking behaviour; the no-show marker is exposed on the invitee (path and body medium confidence). Pagination envelope (documented): `{ "collection": [...], "pagination": { "count": 20, "next_page_token": "..." } }` with `count` ≤ 100. Error shape (documented): `{ "title": "...", "message": "...", "details": [{ "parameter": "...", "message": "..." }] }` with 400/404 status.

Greenhouse Harvest v1 (documented shape; confidence high on the enum, medium on filter names) — scorecard carrying the panel recommendation:
```json
{
  "id": 4117,
  "interview": "Line Cook Panel",
  "application_id": 3107,
  "submitted_at": "2026-07-23T22:10:00.000Z",
  "overall_recommendation": "yes",
  "overall_recommendation_notes": "Strong evening availability; food-handler card verified.",
  "attributes": [ { "name": "Line cook experience", "rating": "yes", "notes": "3 years" } ]
}
```
Harvest exposes scorecards for read (`GET /v1/scorecards?application_id=…`) and does not offer an update, so InterviewDesk's supersede-a-decision path is a labelled simulator adaptation, not a vendor capability. Because no source response for "return the decision by application reference" exists in either product, the local decision envelope, list/pagination and error JSON are left entirely to Draft; the established business fields and consequences are those in Entities and State & Rules above.