## 1. Direction

**CrewMail** — a scoped internal-notice console for Kestrel Ridge Outdoor School that sends assignment, late-change, final-assignment and escalation notices against one exact published roster version and one exact staff reference, then records dated delivery evidence, the recipient's acceptance/decline (with overtime acknowledgement) and notice closure. It fills the communications gap the other four systems deliberately leave open: nothing in RosterRelay can prove *what was sent, to which exact person, when, and what came back*, nor retire a known-wrong notice.

## 2. Overview

The operator is Kestrel Ridge Outdoor School's communications coordinator in Bend, Oregon, working from 2026-10-05T16:00Z (09:00 America/Los_Angeles). Two connected workflows are in scope: (a) **replacement offer** — notice to the proposed replacement for the 16 October NIGHT HEALTH line vacated by the late StaffAtlas correction, carrying the OVERTIME reason, followed by delivery receipts and an acceptance with overtime acknowledgement; and (b) **late-change / closure** — notice to the affected health aide (JR-207, LEAVE effective 14 October 2026) plus, after approval, the final assignment confirmation to the replacement and closure of the late-change notice. An escalation notice covers the alternate path (decline, or refusal of the overtime exception), where the line stays VACANT.

Verified source semantics come from two public messaging APIs used as the wire/status model: **Twilio Programmable Messaging** (Message resource create + Message Status Callbacks; error codes 21610/21211/30003–30006) and **Twilio SendGrid v3 Mail Send + Event Webhook** (the *Twilio SendGrid API v3* documentation set). CrewMail's own records, its notice kinds, its acceptance/decline capture and closure rules are **simulator-local adaptations** — no vendor documents a "notice", an "acceptance with overtime acknowledgement", or a roster-version citation. Realtime discovery was unavailable in this run; all source statements below are from the named documentation, not from live retrieval.

Scope exclusions (once): no staff-directory ownership (no creating or amending people, consent, or status), no roster authoring/version minting, no approval decisions, no marketing/campaign sends, no voice/IVR, no cost computation (a cited overtime amount is displayed, never calculated), no multi-recipient broadcast lists beyond the single internal escalation address.

## 3. Entities

**ContactAuthorization** — *mirrored StaffAtlas claim*, owned by StaffAtlas, recorded in CrewMail as evidence for a send. Keyed by exact `staff_reference` + `channel`. Fields: `staff_reference` (exact opaque reference, e.g. `JR-207`; the only recipient identity — a display name is never sufficient), `display_name` (informational, as claimed; two records share "Jordan Reyes"), `channel` (`SMS` | `EMAIL`), `destination` (E.164 `+1XXXXXXXXXX` for SMS; RFC 5322 address for EMAIL), `consent` (`GRANTED` | `WITHDRAWN`), `status_claim` `{status: ACTIVE|LEAVE|INACTIVE, effective_from: local date}` — **informational attribution only, never used to gate a send**, `source_record_version` (opaque StaffAtlas record version), `observed_at`, `superseded_by` (newer authorization version for the same staff reference + channel). Immutable once recorded; corrections arrive as a new version that supersedes. Consent withdrawal is modelled on vendor opt-out: Twilio rejects sends to an unsubscribed recipient (error 21610, "Attempt to send to unsubscribed recipient", Programmable Messaging error dictionary), and SendGrid suppresses unsubscribed addresses (Event Webhook `dropped` with an unsubscribe reason).

**RosterPublicationCitation** — *mirrored RosterGrid/ApprovalGate claim*: what the coordinator read from the published roster. Fields: `version_id` (`AD-2026-v4`, `AD-2026-v5`; CrewMail never mints a roster version), `state` (`CANDIDATE` | `PUBLISHED` | `FINAL` | `VACANCY` — local vocabulary mapped from the handoff), `published_at`, `line[]`: `line_key` (stable local key derived from effective date + shift + role + site; exact format is Draft's), `effective_date` (local America/Los_Angeles date), `shift_code` `AM|PM|NIGHT`, `role_code` `LEAD|FIELD|HEALTH|KITCHEN|MAINT`, `site` (`Main Campus`), `starts_at`/`ends_at` (UTC instants; NIGHT 23:00→07:00 crosses midnight and belongs to its **start** date), `staff_reference` or `VACANT`, `proposed_replacement_reference`, `exception_reason` `OVERTIME|CERT_EXPIRY|NAMESAKE_CORRECTION`, optional `overtime_cost_usd` (decimal, USD, displayed only); `approval` `{decision_reference, decision: APPROVED|REFUSED, named_version_id, decided_at}` as a claim from ApprovalGate. Mirrored data is treated as a **claim**, not authority.

**Notice** — CrewMail-owned. Fields: `notice_reference` (local), `kind` (`ASSIGNMENT` | `LATE_CHANGE` | `FINAL_ASSIGNMENT` | `ESCALATION` | `CORRECTION`), `case_key` (the roster line change being discussed — for this run the 16 Oct NIGHT HEALTH change; a late-change notice to JR-207 and an assignment notice to the replacement share it), `recipient_staff_reference` (exact; for `ESCALATION`, the local internal escalation address instead), `cited_version_id`, `cited_lines[]` (subset of the citation's lines), `subject`/`body` (rendered text, storing the rendered form actually sent), `state` (see §5), `created_at`, `first_sent_at`, `closed_at`, `correction_of` (notice reference) and `superseded_by`.

**DeliveryAttempt** — one provider send under one notice, per channel/destination: `attempt_reference`, `notice_reference`, `channel`, `authorization_version_used`, `destination_snapshot` (frozen at send time — a later channel change never rewrites history), `provider_message_id` (Twilio `SM…` SID or SendGrid `X-Message-Id`), `accepted_at`, `state` (`QUEUED|SENT|DELIVERED|UNDELIVERED|FAILED`), and its ordered `events[]`.

**DeliveryEvent** — mirrored provider status: `event_reference` (`sg_event_id` equivalent / `MessageSid`+`MessageStatus`), `attempt_reference`, `status`, `occurred_at` (provider-reported instant, UTC), `error_code` (nullable; e.g. 30003 unreachable handset, 30005 unknown destination, 30006 landline/unreachable carrier), `source` (`STATUS_CALLBACK` | `EVENT_WEBHOOK`).

**RecipientResponse** — `response_reference`, `notice_reference`, `attempt_reference`, `staff_reference`, `decision` (`ACCEPTED` | `DECLINED`), `overtime_acknowledged` (boolean; required `true` when the cited line carries `OVERTIME`), `responded_at`, `channel`, `evidence_text` (transcribed reply / inbound message body reference), `recorded_at`.

## 4. Tools

Capabilities CrewMail must expose; names/signatures/envelopes are Draft's. Each is scoped — no unscoped listing.

1. **Record a contact authorization (StaffAtlas claim).** Required: exact `staff_reference`, channel, destination, consent, source record version, `observed_at`. Effect: appends a new authorization version and supersedes the prior one for that reference+channel. Refusals: missing/unparseable staff reference; SMS destination not E.164; channel not in the closed set. Precondition for any send. *Adaptation*: Twilio's `To` is required and E.164 (Messages create parameters); invalid numbers surface as error 21211 or 30005/30006.
2. **Read authorization for one staff reference.** Returns current and superseded versions. Used to distinguish JR-104 (FIELD) from JR-207 (HEALTH) by reference before any notice is composed — a display-name lookup is deliberately unsupported so the namesake cannot be misrouted.
3. **Record a roster publication citation (RosterGrid/ApprovalGate claim).** Required: `version_id`, state, published_at, and the cited lines. Refusal: unknown role/shift/reason code, or a line whose `starts_at` disagrees with its `effective_date` + shift window. Effect: makes the version citable by notices. A version may be re-recorded when state advances (candidate → published → final) or when a VACANCY version replaces it; the lineage is retained.
4. **Create a notice draft.** Required: kind, `case_key`, exact recipient `staff_reference` (or the escalation address), `cited_version_id`, `cited_lines[]` (each must exist in that citation). Effect: `DRAFT`; renders subject/body; **no provider call, no receipt, recipient never sees it**. Refusals: recipient given as a display name; version not recorded; cited line absent from version; `FINAL_ASSIGNMENT` against a version whose recorded approval names a different version; `ASSIGNMENT` against a citation whose line is not VACANT with the recipient as proposed replacement.
5. **Send a notice.** Preconditions: `DRAFT`/`QUEUED` notice, a current `GRANTED` authorization for the recipient's channel, and (for `LATE_CHANGE`) a send time before the earliest cited shift start in America/Los_Angeles. Effects: creates a `DeliveryAttempt` with provider message id and `QUEUED`/`SENT`; journaled so a retry of the same notice does not create a second attempt unless the prior attempt reached a terminal failure. Refusals: consent `WITHDRAWN` (mirrors vendor opt-out refusal 21610), superseded authorization with no current version, missing citation, terminal-failed prior attempt without an explicit retry, send after the affected shift start. **`accepted`/`queued`/`sent` is not delivery**: SendGrid returns `202 Accepted` with an empty body and only reports real outcome through the Event Webhook; Twilio `queued`/`sent` likewise precede `delivered`.
6. **Record a delivery event (status-callback / event-webhook mirror).** Required: attempt reference or provider message id, status, provider `occurred_at`, optional error code. Effects: appends the event and advances attempt state monotonically (`QUEUED → SENT → DELIVERED`; `→ UNDELIVERED|FAILED` terminal). Refusals: duplicate `event_reference` (no-op, not an error), any transition out of `DELIVERED`, any event with `occurred_at` earlier than the attempt's `accepted_at`, an unknown provider message id.
7. **Record the recipient's response.** Required: notice reference, attempt reference, `ACCEPTED`/`DECLINED`, `responded_at`, evidence text; `overtime_acknowledged` required `true` for acceptance of an `OVERTIME` line. Refusal: response on a `FAILED`/`UNDELIVERED` attempt; `responded_at` before `first_sent_at`; acceptance without overtime acknowledgement.
8. **Close a notice.** Precondition: the notice is in a terminal-capable state (delivered or evidenced, response recorded where the kind requires one). Effect: `CLOSED` with `closed_at`; the record and its attempts become read-only. Refusal: closing a notice with no delivery evidence at all, or a `FINAL_ASSIGNMENT` whose cited version is not recorded `FINAL`.
9. **Scoped reads.** Notice by reference; notices by `case_key`; notices by `staff_reference`; citation by `version_id`. (Analogue: Twilio's Messages list resource supports `To`/`From`/`DateSent` filters with pagination, page size capped — the mechanism that makes a scoped, paged read possible instead of a full dump.)

Excluded deliberately: templating/campaign tools, bulk personalizations, billing/usage, media attachments, inbound call handling.

## 5. State & Rules

**Lifecycle.** Notice: `DRAFT → QUEUED → SENT → DELIVERED → AWAITING_RESPONSE → ACCEPTED|DECLINED → CLOSED`; terminal failure paths `UNDELIVERED`, `FAILED`; retirement paths `VOID` (unsent draft, no attempt ever created) and `SUPERSEDED` (replaced by a `CORRECTION` notice). Attempt states are strictly monotonic. Escalation and late-change notices require no response, so they may close directly after delivery.

**Sourced facts vs. local choices.** Sourced: provider status vocabularies, the rule that acceptance-for-delivery is not proof of delivery, opt-out/unsubscribe refusals, E.164 `To`, `202 Accepted` semantics, event timestamps as epoch/provider instants. Local: every notice kind, `case_key`, acceptance/decline capture, closure precondition, the response deadline, and the send-before-shift-start rule. Flag all of these as adaptations in code comments so they are not mistaken for vendor behaviour.

**Recipient exactness and namesakes.** Recipient identity is the exact staff reference only. `JR-104` (FIELD) and `JR-207` (HEALTH) are distinct records with the same display name; CrewMail never resolves by name, never fans out to all matching names, and refuses a draft whose recipient is not a recorded exact reference. CrewMail does **not** judge role eligibility, credential validity or leave status for fitness — it sends the late-change notice *to* the health aide who is going on LEAVE. Eligibility is RosterGrid's/ApprovalGate's decision; CrewMail only enforces channel/consent validity and reference exactness.

**Effective dates and time.** All stored instants are UTC; all dates are local America/Los_Angeles (PDT, UTC-7) at the opening instant. The StaffAtlas correction (JR-207 LEAVE effective 14 October 2026) affects cited lines from 14 October onward; the 16 October NIGHT line runs 16 Oct 23:00 → 17 Oct 07:00 local, so it belongs to 16 October and is not excused by the later midnight. A `LATE_CHANGE` notice must be sent before the earliest cited line's local start; later sends are refused and must go out as a `CORRECTION`/`ESCALATION`-class notice that states it is after the fact. No clock skew or "future event tolerance" is modelled: a send at 2026-10-05T16:00Z for a 14 October line is ordinary and allowed; a send dated after 14 October 07:00 local is not.

**Version binding and the approval gate.** Every notice cites exactly one roster version and one or more of its lines, plus the exact staff reference — that triple is what matches later changes and withdrawals to the same case. `ASSIGNMENT` may cite a `PUBLISHED`/VACANCY-bearing version (AD-2026-v4 in this workflow). `FINAL_ASSIGNMENT` may only cite a version recorded `FINAL` whose approval claim names that exact version; an approval naming a different version, or a REFUSED decision, blocks the send and routes to `ESCALATION`. CrewMail does not approve, and does not re-derive the approval.

**Response evidence.** A response is captured for a notice, not for a bare phone number; it must post-date the send (a reply cannot precede the send) and must reference the attempt whose channel/destination it came from. An `ACCEPTED` response on a notice with an `OVERTIME` line requires explicit overtime acknowledgement — acceptance alone is insufficient. A notice whose only attempt ends `FAILED`/`UNDELIVERED` can never carry an acceptance: no delivery, no answer, mirroring the ecosystem rule that an undelivered notice is not acceptance. Conversely, a genuine inbound reply from the same destination after the send is itself evidence of receipt and may satisfy the receipt precondition even before the delivered callback lands (an inbound Twilio message carries `From` = the recipient's number). A delivery event arriving *after* a recorded acceptance does not invalidate the acceptance unless it is `FAILED`/`UNDELIVERED` — then the acceptance is flagged for review, not silently kept.

**Corrections and retirement.** Sent notices are immutable evidence; nothing is unsent. Coverage: (a) **wrong recipient reference** — void the draft if unsent, otherwise send a `CORRECTION` notice to the correct reference citing the erroneous notice, and mark the erroneous notice `SUPERSEDED` with the correction reference, retaining its attempts and receipts; (b) **wrong destination/channel** — record a new authorization version superseding the stale one, refuse further sends on the superseded version, and send the correction to the new destination under a **new** attempt; (c) **wrong roster version cited** — the notice keeps its citation, is barred from being treated as the final confirmation, and a correction citing the right version is issued; (d) **wrong effective date / late correction** — a notice sent before the corrected effective date stands, but affected-line content is re-issued as a correction once the correction is recorded; (e) **unsent drafts** — `VOID`, no receipt, absent from the recipient's experience, and excluded from closure counts. External claims may be superseded but never rewritten: an earlier authorization or citation keeps its recorded values.

**Deadline behaviour.** The final roster is due before 12 October 2026 07:00 local. The offer to the replacement carries a local response window (a simulator choice Draft should set and display, e.g. before 2026-10-09 17:00 local); when the window lapses with no `ACCEPTED`, no `FINAL_ASSIGNMENT` may be sent and the line escalates. **Unresolved:** the exact window length is a policy choice, not a source fact.

## 6. Reference Data

Closed catalogs CrewMail uses: channel `SMS|EMAIL`; consent `GRANTED|WITHDRAWN`; notice kind `ASSIGNMENT|LATE_CHANGE|FINAL_ASSIGNMENT|ESCALATION|CORRECTION`; delivery state `QUEUED|SENT|DELIVERED|UNDELIVERED|FAILED`; response `ACCEPTED|DECLINED`. Shared codes reused verbatim, not redefined: role `LEAD|FIELD|HEALTH|KITCHEN|MAINT`, shift `AM|PM|NIGHT` (AM 07:00–15:00, PM 15:00–23:00, NIGHT 23:00–07:00 local), staff status `ACTIVE|LEAVE|INACTIVE`, approval reason `OVERTIME|CERT_EXPIRY|NAMESAKE_CORRECTION`. Reference values for the workflow: site `Main Campus`; roster versions `AD-2026-v3` (draft), `AD-2026-v4` (next published, carries VACANT 16 Oct NIGHT HEALTH + proposed replacement + OVERTIME), `AD-2026-v5` (final candidate); line `2026-10-16 / NIGHT / HEALTH / Main Campus`.

Prerequisite mirrored data so the workflow is reachable without an upstream system: one contact authorization each for `JR-104` (FIELD, e.g. SMS) and `JR-207` (HEALTH, consent `GRANTED`, `status_claim` LEAVE effective 2026-10-14, current channel). The replacement's authorization (Sam Okafor's contact channel and consent) is **not fixed by the shared facts** and is recorded during the workflow as a claim; his exact staff reference is not supplied — treat any value (e.g. `JR-231`) as illustrative fixture and make it consistent across the run. Opening state: **no notices and no delivery receipts exist for this case**; a mirrored citation for a draft version may exist but must not include v4 or v5 as already published/approved, and no approval decision exists. Legitimate update path for all peer-owned data: a new claimed version recorded through tool 1 or 3, never an in-place edit; seed examples are not a closed eligibility catalog.

## 7. Response Examples

Documented source shapes (abridged, verified against the named documentation; not live-retrieved in this run).

**Twilio Programmable Messaging — create a Message** (`POST /2010-04-01/Accounts/{AccountSid}/Messages.json`, form-encoded `To` required E.164, `Body` required absent media, optional `StatusCallback`). `201 Created`; note string-typed numerics and nullable delivery fields:

```json
{
  "sid": "SM1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d",
  "account_sid": "ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
  "to": "+15415550142",
  "from": "+15415550100",
  "body": "AD-2026-v4: 16 Oct NIGHT HEALTH (23:00-07:00) ...",
  "status": "queued",
  "direction": "outbound-api",
  "num_segments": "1",
  "num_media": "0",
  "date_created": "Mon, 05 Oct 2026 16:04:11 +0000",
  "date_sent": null,
  "date_updated": "Mon, 05 Oct 2026 16:04:11 +0000",
  "price": null,
  "price_unit": "USD",
  "error_code": null,
  "error_message": null,
  "messaging_service_sid": null,
  "api_version": "2010-04-01",
  "uri": "/2010-04-01/Accounts/ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx/Messages/SM1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d.json"
}
```

**Twilio Message Status Callback** (form-encoded POST to `StatusCallback`; `ErrorCode` nullable):

```
MessageSid=SM1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d
MessageStatus=delivered
SmsSid=SM1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d
SmsStatus=delivered
AccountSid=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
From=+15415550100
To=+15415550142
ApiVersion=2010-04-01
ErrorCode=
```

**Twilio error refusal** (create message, `400`): `{"code": 21610, "message": "Attempt to send to unsubscribed recipient", "more_info": "https://www.twilio.com/docs/errors/21610", "status": 400}` — the vendor-level analogue of CrewMail's consent `WITHDRAWN` refusal.

**Twilio SendGrid v3 — Mail Send** (`POST /v3/mail/send`): success is `202 Accepted` with an empty body and an `X-Message-Id` response header; result is reported only via the Event Webhook. Validation error is `400` with `{"errors":[{"message":"...","field":"...","help":null}]}`.

**Twilio SendGrid Event Webhook** (batch array; `timestamp` is epoch seconds; `sg_event_id` is the dedupe key):

```json
[
  {"email":"sokafor@example.org","timestamp":1791216600,"sg_event_id":"ZTev...","sg_message_id":"14c5d75ce93.dfd.64b469.filter0001.16648.5515E0B88.0","event":"processed","smtp-id":"<14c5d75ce93.dfd.64b469@ismtpd-0001>"},
  {"email":"sokafor@example.org","timestamp":1791216631,"sg_event_id":"aQmL...","sg_message_id":"14c5d75ce93.dfd.64b469.filter0001.16648.5515E0B88.0","event":"delivered","smtp-id":"<14c5d75ce93.dfd.64b469@ismtpd-0001>"},
  {"email":"jreyes207@example.org","timestamp":1791216640,"sg_event_id":"kP0z...","sg_message_id":"...","event":"dropped","reason":"Unsubscribed Address","status":"5.1.1"}
]
```

**Unverified / left to Draft.** CrewMail's own JSON (notice, attempt, response, scoped list with pagination, error envelope) has no vendor counterpart — build it from §3/§5. Acceptance-with-overtime-acknowledgement and notice closure are local business constructs; Twilio/SendGrid expose only message status and event streams. Do not present a blended provider envelope as one API: CrewMail is a single console whose local records *reference* provider identifiers, and it should not claim a real Twilio/SendGrid deployment in its fixtures.