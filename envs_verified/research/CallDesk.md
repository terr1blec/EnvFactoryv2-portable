## 1. Direction

**CallDesk** — the live-call intake member of the AdviceLine ecosystem: the handling adviser's console for opening a call record, capturing the caller's stated details, recording (or withdrawing) consent to store case information, recording the caller's confirmation of a contact number, and raising a callback request for the contact desk. It fills the gap that no other AdviceLine member can fill: every downstream act (identity resolution, notes, preferences, bookings, messages, handover) needs a first, evidenced record of *what the caller said and consented to on this call*.

## 2. Overview

Operator: a signed-in handling adviser on the afternoon shift (Millbrook, England; Europe/London = BST, UTC+1, at the shared instant 2026-07-20T14:00:00+00:00 = 15:00 local; shift ends 17:00 local). Two connected workflows: (a) **consent-and-capture** — open a call, record consent, capture stated name and number, record the caller's confirmation of a contact number, and record the CaseLink person/household/referral references the coordinator returns; (b) **callback request** — raise, submit, correct or cancel a callback request that the contact desk verifies and turns into a task.

Verified source product for call-record semantics: **Amazon Connect**, Amazon Connect Service API, version **2017-08-08** (`DescribeContact`, `GetContactAttributes`, `UpdateContactAttributes`, `StartTaskContact`, `SearchContacts`). Amazon Connect documents a contact record with `InitiationMethod`/`Channel`/endpoint/timestamp fields and a user-defined *contact attributes* string map — that is the closest real analogue of "a call record plus captured stated details".

Scope limits, stated once: Amazon Connect provides **no** consent-record, consent-withdrawal, stated-vs-verified-contact or callback-request-with-verification contract. Consent rules below are grounded in **UK GDPR Article 7** and the **ICO Guide to the GDPR (Consent)**, not in any vendor API; the callback request/verification handshake is a simulator-local adaptation of the supplied workflow. CallDesk implements none of: identity resolution (CaseLink), note storage (CaseNotes), preference versions (PreferenceBook), slot inventory/bookings (AppointmentDesk), channel verification, message threads or delivery receipts (ContactHub), or handover text (ShiftLog). CallDesk holds no appointment, note, preference or message data.

## 3. Entities

### 3.1 CallRecord (CallDesk-owned)
One record per call the adviser handles. Fields and constraints:
- `call_id` — local opaque identifier (each member keeps its own identifiers; CaseLink references are the shared keys).
- `direction` — `inbound` | `outbound_callback`. Source mapping: Amazon Connect `InitiationMethod` is a documented enum (`INBOUND`, `OUTBOUND`, `TRANSFER`, `QUEUE_TRANSFER`, `CALLBACK`, `API`, `DISCONNECT`, `MONITOR`); CallDesk only needs the inbound/callback members of that vocabulary (Amazon Connect API Reference 2017-08-08, `DescribeContact`).
- `channel` — `VOICE` only; Amazon Connect `Channel` vocabulary is `VOICE | CHAT | TASK`, of which only `VOICE` is in scope (same reference).
- `queue` — reference code; single queue `advice_line`.
- `handling_adviser_id` — reference to an adviser record; defaults to the signed-in operator.
- `started_at`, `ended_at` — instants. Source mapping: Amazon Connect `InitiationTimestamp` / `DisconnectTimestamp` are Unix-epoch **seconds**, with `DisconnectTimestamp` absent until the contact ends. CallDesk stores ISO-8601 with offset (UTC in storage, Europe/London for display); `ended_at` is absent while `state = in_progress`.
- `duration_seconds` — derived from the two timestamps; minutes are not the storage unit (AppointmentDesk records durations in minutes, CallDesk does not).
- `state` — `in_progress` | `completed` | `voided` (local catalog; terminal states `completed` and `voided`).
- `stated_name` — the caller's name in their own words, **unverified**.
- `stated_phone_raw` — the number as spoken ("07700 900123"); `stated_phone_e164` — normalised to E.164 ("+447700900123"). E.164 is the documented format for Amazon Connect voice endpoints (`CustomerEndpoint.Address`, `DestinationPhoneNumber`); UK national form → `+44` and leading `0` dropped is a **local normalisation adaptation**.
- `contact_confirmation` — `{e164, confirmed_at, confirmed_by: caller, method: verbal, adviser_id}` or absent. This is the caller's own confirmation recorded by the adviser (workflow step 7); it is **evidence, not verification**. CallDesk never holds a "verified" flag.
- `case_links` — current `person_reference`, `household_reference`, optional `referral_reference`: **opaque strings supplied by CaseLink**. Their format is peer-owned and unknown to this report; CallDesk must not parse, derive or match them.
- `consent_entries` — append-only list of ConsentRecord (3.2).
- `callback_request_ids` — the requests raised on this call.
- `disposition` — closed catalog code, required at completion (6.3).
- `client_token` — optional caller-supplied idempotency key for creation, mirroring Amazon Connect `ClientToken` on create APIs (`StartTaskContact`).
- `tags` — optional free-form string map (Amazon Connect `Tags` on contacts).

### 3.2 ConsentRecord (CallDesk-owned)
Append-only evidence of one consent decision on one call. UK GDPR Art. 7(1) requires the controller to be able to demonstrate that consent was given; ICO consent guidance recommends recording **who** consented, **when**, **how**, and **what they were told**, plus any later withdrawal or refusal. Fields: `consent_id`, `call_id`, `purpose` (closed catalog, 6.1), `decision` (`granted` | `refused` | `withdrawn`), `recorded_at`, `recorded_by` (adviser), `method` (`verbal` — the only supported method on a live call), `statement_version` (reference to the wording the caller heard, 6.2), `withdrawal_reason` (only when `decision = withdrawn`), `supersedes_consent_id` (set when a withdrawn/refused purpose is later re-granted). Current consent state per purpose = the latest entry for that purpose; no entry is ever mutated or deleted.

### 3.3 CallbackRequest (CallDesk-owned; executed by ContactHub)
A request the adviser raises for the contact desk. Fields: `callback_request_id`, `call_id`, `person_reference` (required before submission; CaseLink-supplied opaque reference), `referral_reference` (optional — a callback may be wanted before a referral is active), `channel` (`voice_call` | `sms`, closed catalog 6.4), `contact_number_e164` (copied from the call's `contact_confirmation`, never from `stated_phone_e164` alone), `consent_reference` (the granted ConsentRecord it relies on), `requested_time_note` (free text of the caller's stated wish) and optional `stated_earliest_time`, `urgency` (`routine` | `urgent`), `state` (`draft` | `submitted` | `cancelled`), `submitted_at`, `peer_reference` (optional; the contact desk's own reference recorded when it is known), `cancellation_reason` (6.5).

**Explicit non-field:** CallDesk stores no callback-window preference and no language/accessibility/contact-method preference. Those are PreferenceBook keys read fresh by AppointmentDesk and ContactHub. A `requested_time_note` is a quote of the caller, advisory only, and never authoritative for a booking or a callback schedule.

### 3.4 Adviser (reference record)
`adviser_id`, display name, role (`paid` | `volunteer`), shift (`morning` | `afternoon`). The signed-in operator is one adviser; the caller is the *subject* of records, never a caller of these tools.

## 4. Tools

Source mapping first, then the capability set. Amazon Connect operations used as the documented backbone (all Amazon Connect Service API 2017-08-08):
- `DescribeContact` — required `ContactId`, `InstanceId`; returns the contact object (timestamps, `InitiationMethod`, `Channel`, endpoints, `QueueInfo`, `AgentInfo`, `Tags`); `DisconnectTimestamp` absent while active.
- `GetContactAttributes` — required `InstanceId`, `InitialContactId`; returns `Attributes` as a `map<string,string>` of user-defined attributes only (system attributes are not returned).
- `UpdateContactAttributes` — required `InitialContactId`, `InstanceId`, `Attributes`; documented as **idempotent** and applicable only while the contact is **active** (so capture must happen during the call, not after it ends).
- `StartTaskContact` — required `InstanceId`, `ContactFlowId`, `Name` (1–512 chars); optional `Attributes`, `References` (a small bounded list), `PreviousContactId`, `RelatedContactId`, `ClientToken`, `Description`, `Tags`, and a `ScheduledTime` for scheduled tasks (**existence of `ScheduledTime` reported but not re-verified here — treat as uncertain**). Returns `{"ContactId": "..."}`.
- `SearchContacts` — required `InstanceId` plus a `TimeRange`; criteria-based filters (channel, initiation method, agent, queue), `MaxResults` + `NextToken` paging. Exact `MaxResults` cap not re-verified.

CallDesk capability set (names/signatures/response envelopes left to Draft; ~14–16 tools is the target):

**Discovery / readback**
1. Open-call list — filter by `state`, adviser, shift/date range, consent state, presence of a callback request; paged.
2. Call detail — the full record including consent entries, stated details, contact confirmation, current and historical case links, callback requests.
3. Call search by stated or confirmed number — explicitly framed as "prior calls where this number was stated/confirmed", returned for adviser context only, never as an identity match and never auto-linking.
4. Callback-request list — filter by `state`, `person_reference`, `referral_reference`, channel, requested date.
5. Callback-request detail — including cancellation reason and `peer_reference`.
6. Reference readback — consent purposes/statements, dispositions, channels, advisers (may be one combined tool).

**Core lifecycle writes**
7. Open call — direction, queue, adviser, optional `client_token`; `started_at` defaults to current time; refuses outside 09:00–17:00 Europe/London and refuses duplicate `client_token` replay.
8. Record consent — call, purpose, decision (`granted` | `refused`), statement version, method; appends a ConsentRecord; refuses on a completed/voided call, unknown purpose or missing statement version.
9. Withdraw consent — call, purpose, reason; appends a `withdrawn` entry and blocks/queues cancellation of any draft or submitted callback request relying on it.
10. Update stated details — correct `stated_name`, `stated_phone_raw` (re-normalising E.164), before completion; after completion only through the correction tool (12).
11. Record contact confirmation — the caller-confirmed E.164 number, timestamp, method; refuses if the number was not stated on this call unless the adviser marks it as newly stated (which updates the stated details in the same act).
12. Correct call record — reason required; may amend stated details, confirmation and case links; keeps before/after values; refuses silently re-pointing a *submitted* callback request.
13. Void call — reason required; terminal `voided`; excluded from all downstream handoff, retained for audit.
14. Link case references — person/household/optional referral references returned by CaseLink; **requires a granted `store_case_information` consent**; appends to `case_links` history.
15. Unlink / replace case reference — for mistaken identity; requires reason; keeps both references and timestamps.
16. Complete call — disposition required, sets `ended_at`; validates that consent decision exists where the disposition implies stored case information.
17. Raise callback request — call, channel, person reference, consent reference, requested-time note, urgency; creates `draft`; refuses without a granted consent and a caller-confirmed number.
18. Submit callback request — moves `draft` → `submitted`, stamps `submitted_at`, accepts an optional contact-desk reference; refuses without `person_reference`; idempotent on replay of the same request.
19. Cancel callback request — reason from the closed catalog; allowed from `draft` and `submitted` (a submitted one is cancelled, never silently deleted, so the contact desk can stop its task).
20. Delete draft callback request — only while `draft` and never submitted.

Draft should drop any of 6/11/15/20 if the tool budget binds, in that order, but must keep 1, 2, 7, 8, 9, 12, 14, 16, 17, 18, 19 to complete both workflows and both correction paths.

## 5. State & Rules

**Consent gate (mandated).** No case reference may be linked, and no callback request may be created or submitted, unless a `granted` ConsentRecord for the required purpose exists at the moment of the action. A later grant never retroactively validates an earlier storage or dispatch. A `refused` or `withdrawn` state blocks both. Basis: shared fact "callers must consent before case information is stored"; UK GDPR Art. 7(1) (demonstrable consent) and Art. 7(3) (withdrawal must be as easy as giving); ICO consent guidance (record who/when/how/what they were told). *Refusal handling is a simulator choice:* a call closed as `declined_consent` keeps the consent decision, disposition and call metadata, carries **no** case references and **no** callback request, and its stated name/number are not shared with any other member; the retention period for those fields is **unresolved — leave to Draft.**

**Consent evidence completeness.** A consent write must carry purpose, decision, method, statement version, adviser and timestamp; otherwise it is refused (analogue: Amazon Connect required parameters are rejected when absent). Consent is recorded **during** the call: Amazon Connect's documented constraint that `UpdateContactAttributes` applies only to an active contact is the reason capture cannot be back-filled after completion, and the simulator adopts that ordering rule.

**Withdrawal and re-grant.** Withdrawal is immediate and append-only. On withdrawal: any `draft` request is blocked and must be deleted or cancelled; any `submitted` request must be cancelled with reason `consent_withdrawn` so the contact desk stops its task; the case reference stays on the call for audit but the call is no longer a valid source for new downstream handoff. A re-grant creates a new ConsentRecord with `supersedes_consent_id`; the withdrawn entry remains readable.

**Stated vs confirmed vs verified.** Three distinct tiers, never collapsed: `stated_*` (caller's words, unverified), `contact_confirmation` (caller's own confirmation recorded by the adviser — evidence only), and *verified channel* which is **ContactHub's** state and never appears in CallDesk. A callback request must use the confirmed number; if the caller will not confirm the number, no callback request can be submitted.

**Time and hours.** Advice line open 09:00–17:00 Europe/London; 2026-07-20 is BST (UTC+1), so the shared instant 14:00Z is 15:00 local and shift end 17:00 local is 16:00Z. New call records are refused outside open hours. Timestamps are stored as ISO-8601 UTC and displayed local; `ended_at` must not precede `started_at`. A call already `in_progress` may be completed after 17:00 local on the same date (the adviser is finishing the live call); no new call, consent or callback request is started after close. No clock skew or early-processing tolerance is introduced.

**Callback request lifecycle.** `draft` → `submitted` → (`cancelled`); `draft` → `cancelled`/deleted. Submission preconditions: granted consent referenced, `person_reference` present, `contact_number_e164` from `contact_confirmation`, channel from the closed catalog. `submitted` is a request only — CallDesk holds no task, thread or receipt; the contact desk's verification result, delivery receipt and callback receipt are ContactHub's and are referenced by `peer_reference`/status only.

**Referral status is not CallDesk's.** CallDesk neither reads nor sets referral status and never books. When the case coordinator withdraws the referral in CaseLink, the adviser cancels the pending callback request with reason `referral_withdrawn` and does not recreate it. Because CallDesk stores no callback-window preference, a superseded preference cannot be replayed from CallDesk at all — that is PreferenceBook's and AppointmentDesk's guard, and CallDesk must not introduce a shadow copy that would undermine it.

**Caller assertions cannot override predecessor facts.** If a caller says an appointment is cancelled, a referral is withdrawn, or a message was received, CallDesk records only what was said (a disposition plus, where appropriate, a callback request for the owning desk) and must never record the downstream outcome as performed. Cancellation of an appointment is AppointmentDesk's act; referral status is CaseLink's.

**Corrections, mistakes and drafts.** Pre-completion edits are free except case links, which always require a reason. Post-completion corrections require a reason and retain before/after values (append-only history). Mistaken identity or a mistyped number: unlink the wrong CaseLink reference, relink with the correct one, and if a callback request was already **submitted** against the wrong person, cancel it (`wrong_person`) and raise a **new** request — a submitted request is never silently re-pointed, because the contact desk has already acted on the old payload. A record created in error is `voided` with a reason, not deleted, and is excluded from handoff. Unsent drafts (unsubmitted callback requests, incomplete calls) legitimately exist without any downstream effect and can be deleted or cancelled freely.

**Idempotency.** Creation of calls and callback requests accepts an optional client token, following Amazon Connect's `ClientToken` idempotency pattern; replaying a token returns the existing record rather than creating a duplicate.

## 6. Reference Data

**6.1 Consent purposes** (closed catalog; `store_case_information` is mandated by the shared facts, `callback_contact` is a **proposed local purpose** because the workflow requires a callback request to carry consent and callback contact is a distinct processing act):
| code | meaning | gates |
|---|---|---|
| `store_case_information` | caller agrees case information may be stored and shared with the advice-line members | case linking, call completion with a stored-case disposition |
| `callback_contact` | caller agrees to be contacted on the confirmed number about this case | callback request creation/submission |

**6.2 Consent statement versions** (the wording actually read to the caller; the version is recorded on every ConsentRecord):
| version | effective | summary |
|---|---|---|
| `CS-2026-01` | 2026-01-05 | "We will record your name, number and what we advise, and share it with the Millbrook advice team. You can withdraw this at any time." |
| `CS-2026-02` | 2026-06-01 | as above plus an explicit sentence about being contacted again on the confirmed number |

**6.3 Call dispositions** (closed catalog; representative subset): `advice_given`, `callback_requested`, `appointment_requested`, `referral_requested`, `declined_consent`, `wrong_number`, `caller_ended`, `transferred_out`, `duplicate_call`.

**6.4 Callback channels** (closed catalog): `voice_call`, `sms`. ContactHub verifies whichever channel is requested; CallDesk only requests.

**6.5 Cancellation reasons** (closed catalog): `referral_withdrawn`, `consent_withdrawn`, `caller_cancelled`, `duplicate`, `wrong_person`, `other`.

**6.6 Advisers** (representative): `A-104` Priya Raman (paid, afternoon), `V-207` Tom Beckett (volunteer, afternoon), `A-101` (shift lead, not required by CallDesk's own workflows).

**6.7 Telephone numbers.** Fixtures should use Ofcom's reserved drama range 07700 900000–07700 900999 (Ofcom "Numbers for drama" allocation), e.g. `+447700900123`; this avoids real subscriber numbers and gives a stable UK national→E.164 normalisation example.

**6.8 Peer-owned data, not a CallDesk catalog.** CaseLink person/household/referral references are opaque, mutable peer values that arrive only through the coordinator's resolution and are recorded by the adviser; they are not lookup codes and must not be seeded as a closed eligibility list. Opening CallDesk state should be **empty of call records** — the first call is created at the shared instant by the operator — with only the reference catalogs above (and the adviser/queue records) pre-seeded.

## 7. Response Examples

Minimal **verified** Amazon Connect shapes, for source fidelity only. CallDesk's own JSON envelopes, list shapes, pagination tokens and error bodies are **unverified** (no vendor API models them) and are left to Draft.

`DescribeContact` (contact record; epoch-second timestamps; `DisconnectTimestamp` absent while active) — Amazon Connect API Reference 2017-08-08:
```json
{"Contact": {
  "Arn": "arn:aws:connect:eu-west-2:111122223333:instance/aaaa-bbbb/contact/cccc-dddd",
  "Id": "cccc-dddd",
  "InitialContactId": "cccc-dddd",
  "InitiationMethod": "INBOUND",
  "Channel": "VOICE",
  "QueueInfo": {"Id": "queue-advice-line", "EnqueueTimestamp": 1784556000},
  "AgentInfo": {"Id": "agent-a104", "ConnectedToAgentTimestamp": 1784556012},
  "InitiationTimestamp": 1784556000,
  "LastUpdateTimestamp": 1784556230,
  "CustomerEndpoint": {"Type": "TELEPHONE_NUMBER", "Address": "+447700900123"},
  "SystemEndpoint": {"Type": "TELEPHONE_NUMBER", "Address": "+441234567890"},
  "Name": null,
  "Description": null,
  "Tags": {}
}}
```

`GetContactAttributes` — user-defined attributes only, `map<string,string>`:
```json
{"Attributes": {"stated_name": "J. Okafor", "consent.store_case_information": "granted"}}
```

`UpdateContactAttributes` request (idempotent; active contact only) returns HTTP 200 with an empty body:
```json
{"InstanceId": "aaaa-bbbb", "InitialContactId": "cccc-dddd",
 "Attributes": {"consent.store_case_information": "granted", "consent.statement_version": "CS-2026-02"}}
```

`StartTaskContact` response (the only field documented in the response):
```json
{"ContactId": "eeee-ffff"}
```

**Limitations recorded for Draft:** Amazon Connect contact attributes are string key/values with a documented total size limit (exact figure not re-verified); the `ScheduledTime` parameter on `StartTaskContact` and the `MaxResults` cap on `SearchContacts` are reported but not confirmed here. Nothing in Amazon Connect documents consent records, withdrawal, stated-vs-verified contact tiers or a callback request awaiting third-party verification — those are business/regulatory rules (UK GDPR Art. 7; ICO consent guidance) and simulator-local adaptations, and must be labelled as such rather than presented as vendor behaviour.