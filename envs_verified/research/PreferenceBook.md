## 1. Direction

**PreferenceBook** — the AdviceLine member that holds caller preferences as an explicit-key, versioned register keyed by the CaseLink person reference. It fills the gap left by every existing environment: nothing in the catalogue owns "which stated preference value is currently in force for this person", so downstream booking and contact decisions have no citable, supersedable source of truth.

## 2. Overview

The signed-in handling adviser at Millbrook Community Advice maintains one repeat caller's preferences during the afternoon shift of 20 July 2026 (15:00 local, BST). Two connected workflows: (a) **read-then-change** — the adviser reads the current version under each explicit key (`contact_method`, `language`, `accessibility`, `callback_window`, `message_handling`), then records the caller's changed value, which creates a new version and supersedes the prior one atomically; (b) **correction** — a version recorded against the wrong person, misheard, or recorded after the caller withdrew consent is retracted with a reason, restoring the previous genuine version (or leaving the key unstated), with both versions still readable in history.

**Source basis and limitation.** PreferenceBook is a fictional member of a fictional advice line; there is no vendor API to verify. The semantics are grounded in published standards rather than a product contract: HL7 FHIR R4 `Patient.communication` (`language` CodeableConcept + boolean `preferred`) and the `ContactPoint` datatype's `system` / `use` / `rank` fields for channel preference (HL7 FHIR R4 Patient and ContactPoint documentation); FHIR R4 REST versioning and "Managing Concurrency" (`meta.versionId`, `If-Match`, 412 precondition failure) for the version chain and stale-write guard; IETF BCP 47 / RFC 5646 for language tags; ISO 8601 for weekday numbering and local wall-clock times; the IANA time-zone database for `Europe/London`; UK GDPR / Data Protection Act 2018 (Arts. 5(1)(d) accuracy, 6 and 7 lawful basis/consent, 9 special-category data, 16 rectification) and the ICO's right-to-rectification guidance for the retraction/retention rules; Equality Act 2010 ss.20 and 29 for accessibility as a stated requirement. All wire shapes, identifiers and status catalogues are **simulator-local proposals**, not vendor endpoints.

**Scope and exclusions.** In scope: preference keys and their value schemas, version creation/supersession, drafts, retraction, withdrawal, current-only reads for downstream, and shift activity readback. Out of scope and explicitly not modelled here: identity resolution and referral status (CaseLink), consent capture and stated/confirmed contact numbers (CallDesk), contact-channel verification and message delivery (ContactHub), appointment booking (AppointmentDesk), note content (CaseNotes), handover text (ShiftLog). PreferenceBook stores **no contact numbers or email addresses** — it stores only which channel the caller prefers; the verified address itself belongs to ContactHub.

## 3. Entities

### PreferenceVersion (the core record)
One stated preference value under one explicit key for one person, at one position in that key's version chain. It is the sole source of truth for "which value is current".

- `preference_version_id` — local opaque identifier, issued on create (draft or effective).
- `person_reference` — the **CaseLink person reference**, copied verbatim as an opaque string. This is the shared business key; the member keeps no internal person record. Preferences are **per person, not per household** (the workflow states "CaseLink supplies the person reference that keys preferences"); a household-level need is recorded separately for each person.
- `preference_key` — one of the closed catalogue codes in Reference Data.
- `version_number` — positive integer, monotonic within `(person_reference, preference_key)`, starting at 1. Counts drafts and effective versions alike.
- `status` — `draft` | `current` | `superseded` | `withdrawn` | `retracted`. Invariant: **at most one `current` version per `(person_reference, preference_key)`**, or none.
- `value` — typed by the key's `value_type`: `single_enum` (string code), `multi_enum` (non-empty array of codes), `language_tag` (BCP 47 string), `local_time_window` (object: `days` ISO 8601 weekday numbers 1=Mon…7=Sun, `start` and `end` as `HH:MM` local wall clock, `time_zone` fixed `"Europe/London"`). Units: minutes precision on window bounds; no offsets stored inside the window.
- `value_display` — human-readable rendering, derived, for handover text.
- `recorded_at` — instant (UTC) the version was created; this is also its effective instant (no back- or future-dating; see State & Rules).
- `recorded_by_staff_id` — the signed-in adviser; the author and owner of drafts.
- `source_channel` — closed code: `phone_call` | `in_person` | `letter` | `email` | `interpreter_assisted`.
- `source_reference` — opaque free string pointing at the originating evidence (for example a CallDesk call record id or CaseNotes note id). PreferenceBook does not resolve or validate it; peer internal identifiers are never treated as shared keys.
- `consent_reference` — opaque string identifying the CallDesk consent record the adviser asserts covers this storage. Recorded as **asserted evidence**, not evaluated.
- `supersedes_version_id` — the immediately preceding non-draft version of the same chain (null for the first); set even when that predecessor ended as `withdrawn`.
- `superseded_by_version_id`, `status_changed_at`, `status_changed_by_staff_id`, `status_reason_code`, `status_reason_note` — filled on any terminal/transitional status change.
- `flags` — derived read-time annotations, notably `outside_advice_line_hours` for a callback window that falls wholly or partly outside 09:00–17:00 Europe/London.

A draft is the same record with `status = draft`: it is visible only to its author, affects no current read, and is hard-deleted when discarded (CaseNotes' discard-with-no-trace pattern).

### PreferenceEvent (append-only)
One row per state transition, for shift handover and for explaining why an earlier value was not used: `event_id`, `preference_version_id`, `person_reference`, `preference_key`, `event_type` (`version_recorded` | `version_superseded` | `draft_created` | `draft_updated` | `draft_applied` | `draft_discarded` | `version_withdrawn` | `version_retracted` | `version_restored`), `occurred_at`, `actor_staff_id`, `reason_code`, `reason_note`, `prior_version_id`, `resulting_version_id`. Never edited or deleted.

### PreferenceKey (reference/catalogue record)
`key_code`, `label`, `description`, `value_type`, allowed values or schema note, `multi_valued`, `booking_relevant`, `special_category_risk`, `key_status` (`active` | `retired`). Retired keys stay readable in history and in current reads of existing versions but cannot be used for new writes.

## 4. Tools

Names, argument names and envelopes are left to Draft; the required capabilities, preconditions and refusals are:

**Discovery / reference**
1. **Read reference data** — returns the closed key catalogue with value types, allowed values, `booking_relevant` and sensitivity flags, plus source channels, statuses, reason codes, the fixed time zone and the advice-line opening hours. Needed before any write so the adviser chooses valid values.
2. **List current preferences for a person** — optional `purpose` filter (`booking` returns only `booking_relevant` keys; `contact` returns channel/message keys). Returns exactly one row per key that has a `current` version, each with its `preference_version_id`, `version_number`, value, `recorded_at`, and derived flags; keys with no current version are reported as `not_stated` rather than omitted silently. **This is the read AppointmentDesk and ContactHub rely on**; it must never return `draft`, `superseded`, `withdrawn` or `retracted` rows. Unknown person references return an all-`not_stated` result, not an error (see State & Rules on unverifiable references).
3. **Get one version** — full readback of a version by id including status, chain links, status reason and event-derived history, so an adviser can justify why a value was or was not used.
4. **List preference history for a key** — all versions of one `(person_reference, preference_key)` newest first with statuses, actors, reasons and timestamps. Sufficient to reconstruct "what was current at 15:40" from the recorded transitions; no separate as-of tool is required.

**Effective writes**
5. **Record a preference** — inputs: `person_reference`, `preference_key`, typed `value`, `source_channel`, `source_reference`, `consent_reference`, `expected_current_version_id` (must equal the current version id, or be explicitly null when the key has no current version), optional `reason_code`/`reason_note`. Effect: creates a `current` version; if a current version existed it becomes `superseded` in the same operation, and the response names both ids. Refusals: unknown or retired key; value failing the key's schema; missing `consent_reference`; blank `person_reference`; `expected_current_version_id` mismatch (nothing written, actual current version returned); contact details supplied instead of a channel code.
6. **Create a preference draft** — same inputs as (5) minus the expected-current guard. Effect: a `draft` version owned by the signed-in adviser; current reads are unchanged. Used when the caller has not yet confirmed the change or the call is still in progress.
7. **Update a preference draft** — amend value, source or consent reference on the author's own open draft, including clearing a known-wrong value before it ever becomes current. Refuses drafts owned by another adviser or already applied/discarded.
8. **Discard a preference draft** — hard-deletes an unapplied draft (caller declined, key misheard, started in error); leaves no version, no event beyond the discard event, and no effect on current reads.
9. **Apply a preference draft** — `preference_version_id`, `expected_current_version_id`, optional reason. Effect: `draft` → `current` with the same supersession behaviour as (5). Refuses if the key's current version changed since the draft was created (stale guard), and refuses a draft whose author is not the signed-in adviser.
10. **Retract a version** — `preference_version_id`, `reason_code` from the correction catalogue, `reason_note`. Effect: the version becomes `retracted` and stops being current; the immediately preceding non-retracted version of the same chain, if any, returns to `current` (event `version_restored`), otherwise the key becomes `not_stated`. Refuses to retract a superseded version (the newer version must be retracted first), a draft (use discard), or without a reason code.
11. **Clear a preference (caller withdrawal)** — `person_reference`, `preference_key`, `expected_current_version_id`, `reason_code` (for example `caller_withdrew_preference`, `consent_withdrawn`). Effect: the current version becomes `withdrawn`, no current version remains, history stays readable. Refuses when there is no current version, or on stale-guard mismatch. Never fabricates a substitute value.

**Readback for handover**
12. **List preference activity** — filter by `person_reference`, `occurred_at` window, and event types. Returns the ordered events with version ids and reasons, so the shift lead can append "preferences changed by reference" to ShiftLog without copying values it does not own.
13. **List my drafts** — the signed-in adviser's open drafts, optionally by person, so a draft started earlier in the shift is finished or discarded before the 17:00 local handover.

## 5. State & Rules

**Uniqueness and current-ness.** Exactly one `current` version may exist per `(person_reference, preference_key)`; every write that creates a current version supersedes the previous one atomically. Current reads filter on `status = current` only. This is the member's whole contractual promise to AppointmentDesk and ContactHub ("the scheduler reads only current PreferenceBook versions"), and it is why a superseded callback window cannot be picked up for a later booking.

**Version chain.** `version_number` is monotonic per key per person; `supersedes_version_id` links each version to the immediately preceding non-draft version whatever its terminal status. Chain order is by `version_number`, never by client-supplied timestamps.

**Stale-write guard (sourced analogue, local implementation).** FHIR R4's concurrency rules (read the current `meta.versionId`, send `If-Match`, receive 412 when it no longer matches) are the model for `expected_current_version_id`: a write whose expected id no longer matches the actual current version is refused with no partial effect and returns the actual current version so the adviser can re-read and re-decide. Draft's local error code is its choice; the refusal behaviour is fixed.

**Effective time.** A version becomes current at `recorded_at` — there is no back-dating and no future-dating input, so no clock-skew or early-processing tolerance is needed. Timestamps are stored as instants and rendered in Europe/London; on 2026-07-20 the zone is BST (UTC+1), so the shared initial instant 2026-07-20T14:00:00+00:00 is **15:00 local**, and the afternoon shift ends at 17:00 local = 16:00Z. Callback windows are stored as local wall-clock times in the fixed zone, so the 25 October 2026 clock change does not shift a stored "09:00–12:00" window.

**Value validation (per key, see Reference Data).** Language tags must be syntactically valid BCP 47 (RFC 5646) and are normalised to canonical case (`en-GB`, `ur`, `pl`); the catalogue of common tags is a convenience, not a closed set, because languages cannot be enumerated. `accessibility` requires at least one code; "none" is not a value — the caller's "nothing needed" is expressed by clearing the key. Callback windows require a non-empty weekday subset, `start < end` within the same local day, and `HH:MM` bounds; a window falling outside 09:00–17:00 local is **accepted and flagged** `outside_advice_line_hours` rather than refused, because the adviser must be able to record what the caller actually said and the scheduler/contact desk needs to see the conflict. Any `contact_method` value carrying digits or an `@` is refused: PreferenceBook records the channel type, not the address, and verified contact details are ContactHub's.

**Lawful basis and consent boundary.** Recording preferences is storage of personal data; `accessibility` and `language` can amount to special-category data under UK GDPR Art. 9 (health, and interpreter need tied to a disability — the Equality Act 2010 s.20/s.29 duty to make reasonable adjustments is why the line captures it at all). Each effective version therefore carries a required `consent_reference` asserting the CallDesk consent record that covers storage (UK GDPR Arts. 6 and 7). PreferenceBook records the assertion and does not evaluate it, cannot see a later withdrawal, and owns no consent state; when the adviser learns consent was withdrawn, the local path is `clear_preference` with reason `consent_withdrawn` (unresolved integration gap: no live notification from CallDesk — Draft may keep this as an adviser-initiated correction).

**Correction and terminal paths.** A wrong value, wrong key, misheard value or wrong person reference is corrected by **retracting** the offending version with a reason code and recording the correct value under the correct key/person; retraction restores the predecessor only because the successor is being disavowed, never to "revive" a value the caller genuinely replaced. A version superseded by a later genuine change can only be reached after retracting that later version. Retracting the version recorded against the **wrong person reference** removes it from that person's current set and restores their own earlier value, while the correct person's record is created fresh — there is no cross-person move operation. A caller who says "no preference" is handled by **clearing**, which leaves a `withdrawn` version and no current value; a later stated value starts a new version that links to the withdrawn one. Drafts are the only records that can be destroyed outright, and only while unapplied.

**Unverifiable references (stated limitation).** PreferenceBook receives CaseLink references and cannot confirm that a person exists; a mistyped reference produces an orphan record. It therefore validates only that the reference is non-blank, returns `not_stated` (not an error) for references it has never seen, and surfaces the reference verbatim on every read and event so an orphan is visible and correctable. It must never infer identity from a name or number.

**Retention.** Superseded, withdrawn and retracted versions and all events are retained (UK GDPR Art. 5(1)(d) accuracy and the ICO right-to-rectification expectation that what changed and why stays demonstrable, Art. 16); storage limitation (Art. 5(1)(e)) applies to drafts, which are deleted on discard. No hard delete exists for effective versions.

**Boundaries with peers.** PreferenceBook does not verify a channel, does not hold a number or address, does not decide whether a referral is bookable, and does not book. It cannot retract a value a downstream member already used; the version ids it returns let the scheduler cite exactly what it read, and any remedy for a booking made on a later-superseded value belongs to AppointmentDesk's reschedule.

## 6. Reference Data

**Preference key catalogue (closed; 5 active keys).** Needs: every write and every current read.

| key_code | value_type | allowed values / schema | booking_relevant | note |
|---|---|---|---|---|
| `contact_method` | single_enum | `phone`, `sms`, `email`, `letter`, `textphone` | yes | channel type only, never a number or address; maps loosely to FHIR `ContactPoint.system` (`phone`/`sms`/`email`/`other`), `letter` has no FHIR equivalent |
| `language` | language_tag | BCP 47 tag, e.g. `en-GB`, `ur`, `pl`, `ro`, `bn`, `so` | yes | open vocabulary; catalogue entries are examples only |
| `accessibility` | multi_enum | `step_free_access`, `hearing_loop`, `large_print`, `easy_read`, `sign_language_interpreter`, `home_visit` | yes | at least one code; clear the key to mean "none needed" |
| `callback_window` | local_time_window | `days` ⊆ {1..7}, `start`/`end` `HH:MM`, `time_zone` `Europe/London` | yes | flagged when outside 09:00–17:00 local |
| `message_handling` | single_enum | `voicemail_ok`, `no_voicemail`, `no_messages` | no | simulator-local addition so the contact desk knows whether a message may be left; not required by the shared brief |

**Source channels (closed; 5).** `phone_call`, `in_person`, `letter`, `email`, `interpreter_assisted` — required on every effective version so the adviser can say how the caller stated it.

**Statuses (closed; 5).** `draft`, `current`, `superseded`, `withdrawn`, `retracted`.

**Reason codes (closed; 6).** Correction: `recorded_against_wrong_person`, `value_misheard`, `wrong_key`, `caller_did_not_say`. Withdrawal: `caller_withdrew_preference`, `consent_withdrawn`.

**Prerequisite data.** A CaseLink person reference for the caller (obtained in the same shift from the case coordinator) and the CallDesk consent reference for storing case information. Neither is a closed catalogue PreferenceBook owns; both are opaque strings supplied at write time. No seeded persons, preferences or histories are required — the opening state is "no versions recorded", and all records in this member are created through the tools above at 15:00 local or later.

## 7. Response Examples

**Limitation.** PreferenceBook has no vendor specification, so there is no verified response envelope, pagination shape or error body to reproduce. Draft defines those locally; the business fields and consequences above are what must survive.

**Verified source shape — HL7 FHIR R4 `Patient` (documented, used only to ground the semantics, not as our API).** FHIR R4 carries language preference as `Patient.communication.language` (CodeableConcept, required) with `preferred` (boolean, optional, 0..1) and channel preference via `ContactPoint` `system`, `use` and `rank` (positiveInt, 1 = highest preference), `period` optional:

```json
{
  "resourceType": "Patient",
  "id": "example-repeat-caller",
  "telecom": [
    { "system": "phone", "value": "01632 960123", "use": "home", "rank": 1 },
    { "system": "sms",   "value": "07700 900456", "use": "mobile", "rank": 2 }
  ],
  "communication": [
    { "language": { "coding": [ { "system": "urn:ietf:bcp:47", "code": "ur", "display": "Urdu" } ], "text": "Urdu" }, "preferred": true },
    { "language": { "coding": [ { "system": "urn:ietf:bcp:47", "code": "en-GB", "display": "English (Great Britain)" } ] }, "preferred": false }
  ]
}
```

Two consequential points taken from it: language preference is modelled as an explicitly flagged preferred value among several, and channel preference is ordered/typed rather than a free-text contact string — which is why PreferenceBook stores a channel **code** and leaves the number itself to ContactHub. Note that FHIR has no `letter` channel and no callback-window concept; those are simulator-local.

**Proposed local value shapes (unverified, for Draft to adopt or restyle).** `callback_window` as `{"days": [1,2,3,4,5], "start": "09:30", "end": "12:00", "time_zone": "Europe/London"}`; a current-read row as `{"preference_key": "callback_window", "preference_version_id": "...", "version_number": 2, "value": {...}, "value_display": "Mon–Fri 09:30–12:00", "recorded_at": "2026-07-20T14:12:00Z", "flags": {"outside_advice_line_hours": false}}`; a supersession result naming `superseded_version_id` alongside the new `preference_version_id`. These illustrate field meaning only; types, nullability, envelopes and error bodies remain Draft's decisions.