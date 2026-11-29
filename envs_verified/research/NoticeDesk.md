1. **Direction** — Build **NoticeDesk**, the course office's result-notice and delivery-evidence desk at Northbridge Evening School. It fills the one gap the EveningSchool ecosystem leaves open: every existing member stops at a recorded, citable result; none owns the learner's consented notice channel, the outbound RESULT/CORRECTION notice, the provider delivery receipt, or the learner's private read of her own notices.

2. **Overview** — One signed-in course-office staff operator works NoticeDesk. She mirrors ResultBook's published gradebook-entry versions and RosterDesk's roster versions, keeps each learner's notice channel and destination-bound consent, drafts a RESULT or CORRECTION notice pinned to one exact result-entry version, submits it to the messaging/email provider, records the provider's delivery evidence, resends after an undelivered attempt, and voids a notice sent to the wrong learner or on a stale basis. She cannot create, edit or withdraw a result: the entry version and outcome code are copied from ResultBook and only cited.

The send/receipt mechanics are grounded in **Twilio Programmable Messaging** (Message resource and its documented `status` values and error-code dictionary, API v2010-04-01) and in the **Postmark** and **SendGrid** message/bounce/event documentation for the email channel, with **RFC 3464** delivery-status notifications and **RFC 5321 §4.2.3** enhanced status codes as the provider-neutral fallback vocabulary. Because the two channels have separate documented vocabularies, NoticeDesk's single delivery-status catalog is a **simulator adaptation** — it is not any one vendor's exact API, and no vendor endpoint is reproduced. The confidentiality boundary is grounded in **FERPA, 34 CFR Part 99**: grades are not directory information (§99.3), so a result may be disclosed to the eligible student herself but not to a third party without prior written consent (§99.30).

Scope: one learner's notice chain per result-entry version, two channels, delivery evidence, consent gating, correction and void paths, and a learner-scoped read. Excluded: result creation and amendment (ResultBook), assessment (GradingDesk), enrollment and identity (RosterDesk), and any general marketing or bulk-messaging capability.

3. **Entities**

- **CourseOfficeOperator** — the single signed-in staff identity that owns every write: `staff_reference`, `display_name`, `staff_role` = `COURSE_OFFICE`, `time_zone` = `America/New_York`. No tool accepts an operator identity from the caller.
- **LearnerRosterMirror** — read-only local copy of one RosterDesk roster version for the term, supplying the learner identity and the institutional destination: `learner_reference`, `learner_display_name`, `institutional_email`, `term_code`, `section_reference`, `course_code`, `section_code`, `enrollment_status`, `tutor_reference`, `roster_version_number`, `issued_at`, `is_governing`. A newer mirrored version supersedes an older one; the notice cites the version it read.
- **ResultEntryMirror** — read-only local copy of one ResultBook gradebook-entry version, the sole basis a notice may cite: `result_entry_reference`, `version_number`, `learner_reference`, `assignment_reference`, `assignment_version_number`, `assignment_title`, `outcome_code` (`PASS`|`FAIL`|`INCOMPLETE`), `total_points_awarded`, `max_points`, `entry_standing` (`CURRENT`|`SUPERSEDED`|`VOID`), `supersedes_version_number`, `source_decision_reference`, `published_at` (UTC instant). ResultBook's own field names are not fixed by the shared brief; NoticeDesk needs exactly these facts and Draft may rename them, but must not invent an outcome vocabulary beyond the shared `PASS`/`FAIL`/`INCOMPLETE`.
- **NoticeChannel** — the learner's own destination on one channel, owned here because no member of this ecosystem owns learner contact consent: `channel_reference`, `learner_reference`, `channel_type` (`EMAIL`|`SMS`), `destination` (addr-spec or E.164), `destination_source` (`ROSTER_INSTITUTIONAL_EMAIL`|`LEARNER_SUPPLIED`), `channel_status` (`ACTIVE`|`RETIRED`), `evidence_reference`, `recorded_at`, `retired_at`, `retirement_reason_code`.
- **NoticeConsent** — the only evidence permitting a send, bound to the exact destination it was given for (mirroring the destination/consent split in MemberRoster and the double-opt-in practice behind RFC 8058 unsubscribe semantics): `consent_reference`, `learner_reference`, `channel_type`, `consented_destination`, `consent_source`, `evidence_reference`, `consented_at`, `consent_status` (`ACTIVE`|`WITHDRAWN`), `withdrawn_at`, `withdrawn_reason_code`, `supersedes_consent_reference`. Consent never travels with a changed destination.
- **Notice** — the citable outbound notice, one standing notice per (`learner_reference`, `assignment_reference`, `result_entry_reference` + `version_number`, `notice_type`): `notice_reference`, `notice_type` (`RESULT`|`CORRECTION`), `status` (`DRAFT`|`SUBMITTED`|`SENT`|`DELIVERED`|`UNDELIVERED`|`FAILED`|`VOID`), pinned `result_entry_reference`/`version_number`/`outcome_code`/`entry_published_at`, `assignment_reference`, `assignment_version_number`, `assignment_title`, `template_code`, `subject`, `body`, `personal_note`, `chosen_channel_reference`, `chosen_destination`, `consent_reference_used`, `roster_version_cited`, `corrected_notice_reference`, `superseded_result_entry_reference`/`version_number`, `created_at`, `sent_at`, `voided_at`, `void_reason_code`, `void_note`. Content is frozen at first successful submission; a sent notice is never edited.
- **NoticeDeliveryAttempt** — append-only provider evidence, one row per submission: `attempt_reference`, `notice_reference`, `attempt_number`, `channel_type`, `destination_used`, `provider_message_reference`, `provider_status_raw`, `attempt_status` (`QUEUED`|`SENT`|`DELIVERED`|`UNDELIVERED`|`FAILED`), `failure_code`, `failure_detail`, `enhanced_status_code`, `segments`, `submitted_at`, `last_receipt_at`, `receipt_source` (`PROVIDER_CALLBACK`|`OPERATOR_RECORDED_READ`). This is the only record that a notice reached, bounced or failed.
- **NoticeEvent** — append-only audit row for every consequential write (mirror ingest, channel/consent change, draft, send, receipt, resend, void, suppression), so a misdirected disclosure and a corrected notice stay defensible.
- **SuppressedSend** — the refused-send record: `notice_reference` (or draft), `attempted_at`, `blocking_reason_code`, so the operator learns a refusal reason from a read as well as from an error.

4. **Tools** — capabilities the workflow needs; local names, signatures and envelopes are Draft's choice.

Upstream ingest (the only way a result or roster fact enters the desk):
- Mirror a ResultBook gradebook-entry version, including a later superseding version, with standing, supersession link and publication instant. A mirror write for a version already present with identical facts is idempotent; a contradicting re-write is refused.
- Mirror a RosterDesk roster version for the learner and term, superseding the earlier mirror. A caller-supplied mirror cannot assert an enrollment standing or institutional email that contradicts the version it claims to copy (Draft should require the version number and issued instant to be supplied together).

Channel and consent:
- Register a learner notice channel (type, destination, source, evidence reference), superseding or retiring an earlier destination for the same channel type.
- Record consent for one channel bound to that channel's current destination, with source and evidence reference.
- Withdraw consent for one channel or all channels, effective from the recorded instant; the learner's delivered notices remain readable.
- Read the learner's notice profile: identity mirror, channels, consent rows with their destinations, and her notices.

Notice lifecycle:
- Create a draft RESULT or CORRECTION notice pinned to one result-entry version, choosing a channel; the subject and body are rendered from the named template plus the mirrored result facts, plus an optional short personal note.
- Correct an unsent draft (pinned version, channel, note, subject/body within template limits) and discard an unsent draft; neither consumes a notice reference visible to the learner.
- Submit a draft: freezes content, mints a provider message reference, records attempt 1 as `QUEUED`, and returns the notice reference the course office and tutor cite. Refusals are listed in State & Rules.
- Record delivery evidence for a submitted attempt; the only route by which a notice becomes `SENT`, `DELIVERED`, `UNDELIVERED` or `FAILED`.
- Resend after an `UNDELIVERED`/`FAILED` attempt, on the same consented channel or another consented channel, as a new numbered attempt on the same notice.
- Void a notice sent to the wrong learner, on a stale result version, on the wrong channel, or in duplicate, keeping its content and every receipt readable; the void never deletes evidence of a disclosure that already happened.
- Read one notice in full (frozen content, pinned entry version, every attempt with destination actually used and every receipt, void record) and list notices by learner, assignment, result-entry version, type, status, channel or delivery state.
- Read **notice delivery standing** for a learner + assignment + result-entry version: whether a standing notice exists, its type, channel, current attempt status, delivery receipt instant, or the precise reason none stands. This is the handoff read the course office and the tutor use to see that the recorded result has been notified.
- Learner-scoped read: for one `learner_reference`, return only that learner's notices in a learner-safe projection (type, outcome code, assignment title, sent local date, masked destination, delivery state, correction links), with no provider references, no consent records, no other learner's data, and no operator-only fields.
- Audit read of NoticeEvents, and a reference-data read of the catalogs, templates, time-zone rule and current clock.

5. **State & Rules**

*Sourced constraints.* Grades are not directory information under FERPA 34 CFR §99.3, and disclosure of education records to a third party requires the student's prior written consent (§99.30); a notice therefore goes only to a destination recorded as the learner's own, and a third-party destination is refused rather than merely warned. Twilio documents that a send to a recipient who has opted out fails with error 21610 and that an invalid `To` number fails with 21211; Postmark/SendGrid and RFC 3464 document hard bounce, inactive recipient, mailbox full and transient failure as distinct outcomes with diagnostic status codes. NoticeDesk therefore keeps failure reasons separate from delivery success and never treats "submitted" as "delivered."

*Simulator choices (proposed, Draft may refine within the shared contract).*
- **Send preconditions** — a submit succeeds only when: the draft's pinned result-entry version is mirrored and its `entry_standing` is `CURRENT`; the entry's `published_at` is at or before the current instant (no future-dated result is notified, and no clock-skew tolerance is introduced); the learner's mirrored enrollment for the entry's term/section is `ACTIVE` or `COMPLETED`; an `ACTIVE` consent row exists whose `channel_type` and `consented_destination` match an `ACTIVE` channel's current destination; and no standing non-void notice already exists for the same learner + assignment + entry version + notice type.
- **Refusal codes** — `RESULT_ENTRY_NOT_MIRRORED`, `RESULT_ENTRY_SUPERSEDED`, `RESULT_ENTRY_VOID`, `RESULT_NOT_YET_PUBLISHED`, `ENROLMENT_NOT_ACTIVE`, `NO_CONSENT`, `CONSENT_WITHDRAWN`, `CHANNEL_RETIRED`, `DESTINATION_MISMATCH` (consent bound to a destination the channel no longer holds), `DUPLICATE_NOTICE`, `THIRD_PARTY_DESTINATION`, `CORRECTION_WITHOUT_PRIOR_VERSION`. Each refusal writes a `SuppressedSend` row and leaves the draft intact.
- **Correction path** — when ResultBook publishes a superseding entry version, the mirrored earlier version becomes `SUPERSEDED`. A delivered RESULT notice on the earlier version remains readable but stops being the standing notice of record; the course office then sends a CORRECTION notice that must cite the new `CURRENT` version and name the earlier notice and entry version it corrects, and whose outcome code may differ. A draft still pinned to the superseded version can no longer be submitted and must be re-pinned or discarded. A delivered notice is never edited, and no path silently upgrades a notice to a new result version.
- **Basis changes after send** — if a notice is already `DELIVERED` and its entry version is later voided, the notice stays delivered and readable; the void is recorded on the entry mirror and the operator must issue a CORRECTION notice against whatever version now stands, or record that none does.
- **Attempt monotonicity** — receipts append; a receipt whose provider occurrence instant predates the attempt's `submitted_at` is refused. `DELIVERED` is terminal for an attempt; a later `UNDELIVERED` for the same attempt is refused unless recorded as an explicit correction with a reason code. A notice's standing status is derived from its highest-numbered non-void attempt.
- **Consent change semantics** — changing a channel's destination does not carry the old consent; the next submit fails `DESTINATION_MISMATCH` until new consent is recorded. Withdrawing consent blocks new submits and resends on that channel but never removes a delivered notice from the learner's read. Consent withdrawal is the only do-not-contact mechanism; there is no separate suppression flag.
- **Void semantics** — void reason codes `WRONG_LEARNER`, `WRONG_RESULT_VERSION`, `WRONG_CHANNEL`, `DUPLICATE`, `MISDIRECTED_DISCLOSURE`, `CONTENT_ERROR`. Voiding does not undo a delivery; a `MISDIRECTED_DISCLOSURE` void keeps the delivery receipt as evidence of the disclosure and permits a corrected notice for the right learner. A voided notice stops satisfying "the result was notified."
- **Temporal convention** — every stored instant is timezone-aware UTC; every local display, and every "was this published before we notified" comparison shown to the operator, uses `America/New_York` (EDT, UTC−4) for the Summer 2026 term (2026-07-06 to 2026-08-28). Opening instant 2026-07-20T22:00:00Z = 2026-07-20 18:00 local.
- **Content constraint (policy, not vendor fact)** — the notice body carries the outcome code, assignment title and version label and points, not the tutor's free-text feedback, keeping the disclosure to the minimum needed to tell the learner the result. Personal note capped (e.g. 500 characters). Draft should treat this as a local template rule.
- **Unresolved / for Draft** — the exact ResultBook wire field names and whether a result entry carries points; whether a channel needs an explicit verification round-trip before it is `ACTIVE` (real double opt-in exists but adds a step the brief does not require); whether a notice gets its own numbered revision chain (the design above deliberately uses frozen-content + numbered attempts + void-and-reissue instead).

6. **Reference Data**

- **Channel types**: `EMAIL`, `SMS` — needed to pick a destination and to scope consent.
- **Notice types** (shared, fixed): `RESULT`, `CORRECTION`.
- **Result codes** (shared, fixed): `PASS`, `FAIL`, `INCOMPLETE` — copied, never chosen by this desk.
- **Notice status** (local): `DRAFT`, `SUBMITTED`, `SENT`, `DELIVERED`, `UNDELIVERED`, `FAILED`, `VOID`.
- **Attempt status** (local, normalized from Twilio `queued`/`sent`/`delivered`/`undelivered`/`failed` and from Postmark/SendGrid/RFC 3464 outcomes): `QUEUED`, `SENT`, `DELIVERED`, `UNDELIVERED`, `FAILED`.
- **Failure codes** (normalized; source code in parentheses): `INVALID_DESTINATION` (Twilio 21211; SMTP 5.1.1), `UNKNOWN_DESTINATION` (Twilio 30005; Postmark 406 inactive recipient), `DESTINATION_UNREACHABLE` (Twilio 30003), `MESSAGE_BLOCKED` (Twilio 30004/30007), `LANDLINE_DESTINATION` (Twilio 30006), `MAILBOX_FULL` (SMTP 4.2.2/5.2.2; Postmark 422 soft bounce), `RECIPIENT_OPTED_OUT` (Twilio 21610), `TRANSIENT_PROVIDER_FAILURE` (RFC 3464 Action=delayed, 4.x.x), `UNKNOWN_ERROR` (Twilio 30008). Only these values may appear on a receipt.
- **Consent sources**: `LEARNER_SIGNED_REQUEST`, `ENROLMENT_FORM`, `WRITTEN_INSTRUCTION`. **Withdrawal reasons**: `LEARNER_REQUEST`, `CHANNEL_CLOSED`, `PREFERS_OTHER_CHANNEL`.
- **Void reasons**: as listed in State & Rules.
- **Templates**: `RESULT_NOTICE_V1`, `CORRECTION_NOTICE_V1` with placeholders for learner display name, assignment title, assignment version label, outcome code, points, term/section code, local publication date and school name.
- **Prerequisite records**: Maya Chen `NS-2026-00417` in DATA-110-EN section 01, tutor Daniel Ortiz, assignment `A3` at `A3-v1`, term `2026SUMMER` — all read from the RosterDesk and AssignmentBoard facts already carried by the ecosystem; NoticeDesk holds no result entry at the opening instant (shared fact) and therefore no notice. Maya's institutional email address is not fixed by the shared facts, so Draft must not hard-code one: either seed one `ACTIVE` EMAIL channel plus one `ACTIVE` consent as private prerequisite data (recommended, so the completed workflow is reachable in three calls), or require the operator to register the channel and consent first; additional channels always require registration. These seeded values are local prerequisites, not a closed eligibility catalog.

7. **Response Examples** — No web access this run; the provider shapes below are reproduced from the published documentation named above and are the *provider's* resources, not NoticeDesk's envelope. Local record/list/pagination/error JSON is unverified by any source and is left to Draft.

Twilio Message resource (POST `/2010-04-01/Accounts/{AccountSid}/Messages.json` response, abbreviated; `num_segments` is documented as a string and `date_created` in RFC 2822 form):

```json
{
  "sid": "SMa1b2c3d4e5f6470891a2b3c4d5e6f70",
  "account_sid": "AC00000000000000000000000000000000",
  "to": "+12035550142",
  "from": "+12035550100",
  "body": "Northbridge Evening School: A3 Cleaning a Public Dataset result PASS...",
  "status": "queued",
  "num_segments": "1",
  "direction": "outbound-api",
  "date_created": "Mon, 20 Jul 2026 22:05:11 +0000",
  "date_sent": null,
  "date_updated": "Mon, 20 Jul 2026 22:05:11 +0000",
  "error_code": null,
  "error_message": null
}
```

Documented `status` values include `queued`, `sending`, `sent`, `delivered`, `undelivered`, `failed`, `accepted`, `scheduled`, `canceled`; a failed send carries `error_code` (e.g. `21610`, `30003`, `30005`) and `error_message`.

Postmark send response (POST `/email`) and a bounce object, abbreviated:

```json
{"ErrorCode": 0, "Message": "OK", "MessageID": "0a1b2c3d-4e5f-6789-abcd-ef0123456789", "SubmittedAt": "2026-07-20T22:05:11.0000000Z", "To": "maya.chen@example.edu"}
```

```json
{"ID": 42, "Type": "HardBounce", "TypeCode": 1, "Details": "smtp;550 5.1.1 The email account that you tried to reach does not exist", "Email": "maya.chen@example.edu", "BouncedAt": "2026-07-20T22:05:13Z", "Inactive": true, "CanActivate": false, "MessageID": "0a1b2c3d-4e5f-6789-abcd-ef0123456789", "Description": "The server was unable to deliver your message"}
```

SendGrid event-webhook entry and an RFC 3464 per-recipient DSN block, showing the two vocabularies the local failure catalog normalizes:

```json
[{"email": "maya.chen@example.edu", "timestamp": 1784582713, "event": "bounce", "sg_message_id": "abc123.filter0001", "reason": "550 5.1.1 user unknown", "status": "5.1.1", "type": "bounce"}]
```

```
Final-Recipient: rfc822; maya.chen@example.edu
Action: failed
Status: 5.1.1
Diagnostic-Code: smtp; 550 5.1.1 user unknown
Last-Attempt-Date: Mon, 20 Jul 2026 22:05:13 +0000
```