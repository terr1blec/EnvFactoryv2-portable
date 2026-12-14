## 1. Direction

**HandInBox** — the signed-in adult learner's own submission desk for Northbridge Evening School (Summer 2026 evening term), filling the gap in the EveningSchool ecosystem where the learner's hand-in act itself has no system of record: numbered submission versions with a checksummed attachment, a server-stamped receipt instant, a late verdict computed against the *current approved extension*, and a withdrawal path that keeps every earlier version inspectable for the tutor.

## 2. Overview

HandInBox is the learner-side portal operated by one signed-in adult learner, Maya Chen (learner reference `NS-2026-00417`, enrolled in `DATA-110-EN` Practical Data Analysis section 01, tutor Daniel Ortiz). It mirrors three upstream business facts — the roster enrollment (RosterDesk), the published assignment marking basis A3-v1 with its due instant, submission window and rubric (AssignmentBoard), and the extension decision EXT-2026-0311 APPROVED to 2026-07-27 23:59 local (ExtensionDesk) — then lets the learner stage an unsent draft, attach one file with its SHA-256 digest, submit it as the next numbered submission version with a receipt instant and a RECEIVED/LATE verdict, or withdraw a version with a coded reason. The tutor-facing handoff is the exact `submission_version_ref` with its attachment digest and late basis.

Verified source basis: **Canvas LMS API — Submissions, Files and Assignments/Assignment Overrides** (Canvas LMS REST API documentation, `POST /api/v1/courses/:course_id/assignments/:assignment_id/submissions`, `POST .../submissions/:user_id/files`, `PUT .../submissions/:user_id`, `POST /api/v1/courses/:course_id/assignments/:assignment_id/overrides`), and **Moodle Assignment (`mod_assign`) web services** — `mod_assign_get_submission_status`, `mod_assign_submit_for_grading`, `mod_assign_remove_submission`, `mod_assign_get_assignments` (Moodle Developer documentation, "Assignment" web service functions). No web access this run: both are cited from knowledge of their published documentation, and anything I could not recall exactly is flagged as unverified below.

Scope and exclusions (stated once): HandInBox owns submission cases, submission versions, attachments, drafts, the receipt instant and the late label, and the append-only submission event trail. It does **not** own learner identity or enrollment (RosterDesk), assignment publication, versions, rubric or due instant (AssignmentBoard), extension decisions (ExtensionDesk), assessment decisions, rubric marks or feedback (GradingDesk), gradebook entries (ResultBook), or learner notices (NoticeDesk). It holds no grades and never decides an extension, a replacement eligibility or a result.

Key adaptation to name explicitly: the ecosystem's extension carries **only a new due instant**, whereas Canvas models a per-student extension as an `AssignmentOverride` with `due_at` (and optionally its own `lock_at`). HandInBox therefore applies the extension to the *lateness* comparison only; the submission window (`unlock_at`/`lock_at` equivalent) still comes from the mirrored assignment version.

## 3. Entities

### LearnerAccount (signed-in learner)
The single authenticated subject that scopes every read and write; there is no caller-supplied learner identity in any write. Fields: `learner_ref` (e.g. `NS-2026-00417`), `display_name` ("Maya Chen"), `sign_in_email`, `account_status`, `created_at`, `last_signed_in_at`. No contact channel or notice destination — that is NoticeDesk's.

### RosterEnrollmentMirror (read-only mirror of RosterDesk)
The authorization fact: the learner may hand work in only for a roster reference that is active in the section the assignment belongs to, and the same version names the tutor GradingDesk will check. Fields: `roster_ref`, `roster_version` (integer, monotone), `learner_ref`, `course_code` (`DATA-110-EN`), `section_code` (`01`), `term_code` (Summer 2026), `term_start_date` `2026-07-06`, `term_end_date` `2026-08-28`, `tutor_staff_ref` (Daniel Ortiz), `enrollment_status` (`ACTIVE` / `SUSPENDED` / `WITHDRAWN` / `COMPLETED`), `effective_from`, `recorded_at`. Only the newest mirrored version governs; earlier versions stay readable.

### AssignmentBasisMirror (read-only mirror of AssignmentBoard)
The marking basis a submission is pinned to. Fields: `assignment_ref` (`A3`), `version_number` (`1`), `version_label` (`A3-v1`), `assignment_status` (`DRAFT` / `PUBLISHED` / `CLOSED`), `section` (`DATA-110-EN`/`01`), `title`, `due_at` (timezone-aware instant), `due_time_zone` (`America/New_York`), `submission_window_open_at`, `submission_window_close_at`, `max_points`, `rubric_criteria` (ordered `criterion_ref`, `position`, `description`, `points`), `attachments` (each `file_name`, `role_code`, `sha256`), `published_at`, `mirror_standing` (`CURRENT` / `SUPERSEDED` / `WITHDRAWN`), `recorded_at`. A mirror that is not `CURRENT`, or whose assignment status is `DRAFT`/`CLOSED`, cannot be the basis of a new submission.

### ExtensionDecisionMirror (read-only mirror of ExtensionDesk)
The decision that moves the due instant. Fields: `extension_ref` (`EXT-2026-0311`), `learner_ref`, `assignment_ref`, `status` (`REQUESTED` / `APPROVED` / `DECLINED` / `WITHDRAWN`), `original_due_at`, `new_due_at` (present only for `APPROVED`), `requested_at`, `decided_at`, `decided_by_staff_ref`, `reason_note`, `recorded_at`. Mirroring a later status for the same `extension_ref` replaces that extension's standing; the earlier standing remains in the event trail.

### SubmissionCase
One learner's submission history for one assignment, and the shared case key the tutor's desk names. Fields: `submission_ref` (`S-2026-0719`), `learner_ref`, `assignment_ref`, `latest_version_number`, `current_version_number` (nullable — null when the latest version is withdrawn), `created_at`, `updated_at`.

### SubmissionDraft
The learner's single unsent working copy for one assignment (never visible to the tutor). Fields: `draft_id`, `learner_ref`, `assignment_ref`, `assignment_version_number`, `note_to_tutor`, `attachment` (`file_name`, `content_type`, `byte_size`, `sha256`, optional `content_text` for small-file inspection), `created_at`, `updated_at`.

### SubmissionVersion
The immutable, numbered record the tutor grades against. Fields: `submission_version_ref` (`S-2026-0719-v2`), `submission_ref`, `version_number` (integer ≥ 1, dense), `learner_ref`, `assignment_ref`, `assignment_version_number` (`1`), `assignment_version_label` (`A3-v1`), `extension_ref_used` (nullable), `due_basis_at` (the effective due instant actually compared), `late_status` (`RECEIVED` / `LATE` / `WITHDRAWN`), `late_status_at_receipt`, `seconds_late` (integer ≥ 0, `0` when RECEIVED), `received_at` (server-stamped instant), `received_at_local` (America/New_York rendering), `attachment_ref`, `note_to_tutor`, `supersedes_version_number` (nullable), `is_replacement` (boolean), `withdrawn_at`, `withdrawal_reason_code`, `withdrawal_note`, `is_current` (derived), `created_at`.

### SubmissionAttachment
Independently inspectable evidence of exactly which file was handed in. Fields: `attachment_ref`, `submission_version_ref`, `file_name` (`maya_chen_a3_v2.xlsx`), `content_type`, `byte_size` (bytes, > 0), `sha256` (lowercase 64-hex), `content_text` (optional small-file preview), `recorded_at`. The digest is what a tutor or peer re-proves; it is never rewritten after submission.

### SubmissionEvent
Append-only trail per case: `event_ref`, `submission_ref`, `event_type` (`ROSTER_RECORDED`, `BASIS_RECORDED`, `EXTENSION_RECORDED`, `DRAFT_SAVED`, `DRAFT_DISCARDED`, `SUBMITTED`, `WITHDRAWN`, `LATE_STATUS_CHANGED`, `CHECKSUM_VERIFIED`), `submission_version_ref` (nullable), `occurred_at`, `summary`, `detail`. This is where a superseded late label or a discarded draft stays readable.

## 4. Tools

Mirror ingestion (the only route by which peer facts enter, each naming the peer reference and version):

- **record_roster_enrollment** — records a RosterDesk roster version: `roster_ref`, `roster_version`, `learner_ref`, `course_code`, `section_code`, `term_code`, `tutor_staff_ref`, `enrollment_status`, `effective_from`. Refuses a lower `roster_version` than already held (`STALE_ROSTER_VERSION`) and refuses a roster whose `learner_ref` is not the signed-in learner (`ROSTER_LEARNER_MISMATCH`). Effects: later submissions and reads use this version; a non-`ACTIVE` status blocks submission.
- **record_assignment_version** — records a published AssignmentBoard version: `assignment_ref`, `version_number`, `version_label`, `assignment_status`, `section`, `title`, `due_at`, `submission_window_open_at`, `submission_window_close_at`, `max_points`, `rubric_criteria`, `attachments`, `published_at`, `mirror_standing`. Refuses a `DRAFT` version as a basis (`BASIS_NOT_PUBLISHED`) — a draft may be recorded but can never be submitted against. Effects: the newest `CURRENT` version is the basis a draft must pin.
- **record_extension_decision** — records an ExtensionDesk decision: `extension_ref`, `assignment_ref`, `status`, `original_due_at`, `new_due_at`, `requested_at`, `decided_at`, `decided_by_staff_ref`, `reason_note`. Refuses `APPROVED` without `new_due_at` (`EXTENSION_DUE_MISSING`), refuses `new_due_at` earlier than the original due (`EXTENSION_SHORTENS_DUE`), and refuses a `decided_at` in the future. Effects: recomputes the late label and `due_basis_at`/`seconds_late` of every non-withdrawn version of the same learner+assignment against the new governing basis, appending a `LATE_STATUS_CHANGED` event that preserves the previous label.

Context reads:

- **get_learner_profile** — the signed-in learner, the governing roster enrollment mirror, the submission cases she has, and the current draft pointer.
- **get_submission_basis** — the single read a learner (or a checking tutor) uses: the current mirrored assignment version with `due_at`, window, `max_points`, rubric and attachment digests, the governing extension decision, the derived `effective_due_at`, and whether a new submission is currently permitted with the coded reason if not.
- **get_current_submission** — the current submission version with all handoff fields (`submission_version_ref`, `assignment_ref`, `assignment_version_number`, `learner_ref`, `received_at`, `late_status`, `due_basis_at`, `seconds_late`, attachment digest), or an explicit "none / latest version withdrawn" answer naming the withdrawn version.
- **list_submission_versions** — the ordered version history of the case, optionally including withdrawn versions, with per-version status, receipt instant and digest.
- **get_submission_version** — one exact version, including its attachment, its withdrawal record and the late-basis evidence it used.
- **get_submission_attachment** — one attachment's metadata, digest and optional content preview, so a tutor can look at the file it is about to assess.
- **get_submission_draft** — the unsent draft as the learner last left it.
- **list_submission_events** — the case's append-only trail.
- **get_reference_data** — closed code sets, the school time-zone convention, the local file-size limit, the default withdrawal reason codes, and the current local clock.

Learner writes:

- **save_submission_draft** — creates or replaces the unsent draft: `assignment_ref`, `assignment_version_number`, `note_to_tutor`, and the attachment fields `file_name`, `content_type`, `byte_size`, `sha256`, optional `content_text`. Refuses a malformed digest (`CHECKSUM_FORMAT_INVALID`), a zero or oversized file (`FILE_SIZE_INVALID`, `FILE_TOO_LARGE`), a missing file name or content type (`ATTACHMENT_INCOMPLETE`), and a basis that is not the current published version (`STALE_ASSIGNMENT_VERSION`). Effects: nothing reaches the tutor; no version number is consumed.
- **discard_submission_draft** — throws the draft away so a mistaken file or wrong basis never becomes a version.
- **check_submission_readiness** — validates the draft without submitting: returns the effective due instant, the would-be `late_status`, `seconds_late`, the version number it would take, the version it would replace, and every blocking code (`WINDOW_NOT_OPEN`, `WINDOW_CLOSED`, `ASSIGNMENT_CLOSED`, `ENROLLMENT_NOT_ACTIVE`, `STALE_ASSIGNMENT_VERSION`, `DRAFT_ATTACHMENT_MISSING`).
- **submit_assignment** — freezes the draft into the next numbered submission version: `assignment_ref` (the draft supplies the rest). Effects: mints `submission_version_ref`, stamps `received_at` from the environment clock (never from the caller), stores the attachment and its digest, computes `late_status` / `due_basis_at` / `seconds_late` from the governing extension, clears the draft, advances `current_version_number`, and appends a `SUBMITTED` event. Refusals as in `check_submission_readiness`, plus `NO_DRAFT`, and a refusal to submit against a `WITHDRAWN` basis (`BASIS_WITHDRAWN`).
- **withdraw_submission** — retires one of the learner's own versions: `assignment_ref`, `version_number`, `reason_code`, `note`. Refuses another learner's version (`NOT_YOUR_SUBMISSION`), an already withdrawn version (`VERSION_ALREADY_WITHDRAWN`), and a version number that does not exist (`VERSION_NOT_FOUND`). Effects: `late_status` becomes `WITHDRAWN`, `withdrawn_at`/`reason_code`/`note` set, the version stays fully readable and citable as history, and `current_version_number` becomes null when the withdrawn version was the latest. Withdrawal never restores an earlier version as current.
- **verify_submission_checksum** — compares a recomputed digest against the stored `sha256` of one submission version's attachment (`submission_version_ref`, `sha256`) and records the comparison; mismatch returns `CHECKSUM_MISMATCH` with both digests.

## 5. State & Rules

**Time and units.** All instants are stored timezone-aware; every deadline comparison is made in `America/New_York` local calendar time (shared convention). Opening instant is `2026-07-20T22:00:00Z` = 18:00 EDT. A3-v1 `due_at` = `2026-07-24T23:59:00-04:00`; EXT-2026-0311 `new_due_at` = `2026-07-27T23:59:00-04:00`; v2 `received_at` = `2026-07-20T17:42:00-04:00`. Byte sizes are bytes; digests are lowercase 64-hex SHA-256; `seconds_late` is a non-negative integer, `0` when the version is not late.

**Governing due instant (sourced rule, Canvas override analogue).** The effective due instant for a learner+assignment is `new_due_at` of the governing extension when that extension's current status is `APPROVED`; otherwise the mirrored assignment version's `due_at`. Governing extension = the most recently `decided_at` decision among distinct `extension_ref`s for that learner+assignment, with `extension_ref` as tiebreak; a later decision on the same `extension_ref` replaces its standing (so an approved extension later `WITHDRAWN` or `DECLINED` reverts the effective due to the assignment's `due_at`). This is the one place where a previously RECEIVED version can become LATE: Canvas's per-student `due_at` override changes the computed late flag in the same way, so HandInBox records the change as an event and never rewrites the version's `received_at`, attachment or digest.

**Late verdict.** `LATE` iff `received_at` > effective due instant; `RECEIVED` otherwise; `seconds_late = received_at − effective due instant` in seconds when late. `late_status_at_receipt` preserves the verdict computed at submission; `late_status` is the current verdict. `WITHDRAWN` overrides both and is terminal for that version. The shared catalog collapses Canvas's separate `workflow_state` (`submitted`) and `late` boolean into one status label — a declared adaptation; the `late` boolean remains derivable as `late_status == "LATE"`.

**Submission admissibility.** A submission is accepted only when all hold at the receipt instant: the signed-in learner's governing roster mirror is `ACTIVE` for the same course/section/term as the assignment basis; the mirrored assignment status is `PUBLISHED` (not `DRAFT`, not `CLOSED`); the draft's pinned `assignment_version_number` is the current published basis (`mirror_standing = CURRENT`); the draft carries exactly one attachment with a valid digest and byte size; and the receipt instant lies within `[submission_window_open_at, submission_window_close_at]`. Refusal is by code, never silent, and the draft survives a refusal.

**Window vs extension (conflict to avoid, not to weaken).** The shared contract gives the extension only a new due instant, so the window close still governs admissibility. Draft must therefore choose the A3-v1 fixture's `submission_window_close_at` at or after `2026-07-27T23:59:00-04:00` (the approved extension's due instant), otherwise the shared extension could never admit the replacement work the workflow requires. This is a fixture constraint, not a rule change.

**Version numbering and currency.** Version numbers are dense and start at 1; `S-2026-0719-v2` is `version_number = 2`. A new submission always takes `latest_version_number + 1`, cites `supersedes_version_number` = the previous latest, and sets `is_replacement = true`. Currency is monotone: `current_version_number` is the latest version if it is not `WITHDRAWN`, otherwise null. An earlier version is never current again, so a stale or wrong file cannot be graded by regression. (Moodle's `mod_assign_remove_submission` clears the current submission and leaves the student needing a new one; Canvas has no student-side withdrawal at all — the learner-visible withdraw path is a local adaptation, and the monotone-currency rule is a simulator choice, stated as such.)

**Correction coverage.** Unsent drafts are freely corrected and discarded. Recorded versions are immutable: a wrong file, wrong basis or wrong note is retired by `withdraw_submission` (reason code + note) and replaced by a new numbered version — never edited, never force-dispatched. A mistyped digest in a *submitted* version is likewise handled by withdrawal and resubmission, because the digest is the evidence the tutor relies on; only a draft digest is correctable in place. Receipt instants are server-stamped, so a wrong receipt time cannot be typed in; a version recorded at a wrong instant is withdrawn and resubmitted.

**Identity and reference mistakes.** Every write is scoped to the signed-in learner; a caller naming another `learner_ref` or another learner's roster reference is refused (`LEARNER_SCOPE_VIOLATION`). A submission pinned to a superseded or withdrawn assignment version is refused with the current version named (`STALE_ASSIGNMENT_VERSION`, `BASIS_WITHDRAWN`). A submission against a closed assignment is refused (`ASSIGNMENT_CLOSED`) even if the window would otherwise be open.

**Peer assertion limits.** HandInBox cannot assert anything upstream: it cannot publish an assignment, mint an extension decision, change an enrollment, or record a grade. Mirroring is versioned and append-only; a mirrored fact that contradicts a known predecessor (e.g. a roster version with a different learner, an `APPROVED` extension with no due instant) is refused rather than stored. HandInBox records no result, no notice and no delivery evidence — those are ResultBook's and NoticeDesk's, and HandInBox exposes the submission version they cite.

**Late-label recomputation and downstream effect.** When `record_extension_decision` changes the governing basis, existing versions' `late_status`, `due_basis_at` and `seconds_late` change and a `LATE_STATUS_CHANGED` event preserves the prior label. The tutor's read therefore always reflects the same extension standing GradingDesk reads, per the ecosystem's "neither HandInBox nor GradingDesk may approve or extend an extension".

**Unresolved / for Draft.** (a) The v1 receipt instant, file name and digest are not fixed by the brief — pick plausible pre-v2 values and mark them fixtures. (b) The A3-v1 window open/close instants are not fixed — pick a window that admits the extension (see above). (c) Canvas's exact checksum exposure is not documented in its File object (only `size`, `content-type` and similar); Moodle exposes `contenthash` as SHA-1. The SHA-256 digest here is the school's convention (matching AssignmentBoard), not a vendor field. (d) Whether a submission declaration must be accepted (Moodle's `acceptsubmissionstatement` on `mod_assign_submit_for_grading`) is optional local policy; if adopted, refusal code `DECLARATION_NOT_ACCEPTED`. (e) Local file-size cap and withdrawal reason catalog are simulator choices.

## 6. Reference Data

Needed because every write validates against closed sets and because the learner must know what a code means before submitting.

- **Submission status** (shared, closed): `RECEIVED`, `LATE`, `WITHDRAWN` — drives the tutor's read and the learner's own standing.
- **Extension status** (shared, closed): `REQUESTED`, `APPROVED`, `DECLINED`, `WITHDRAWN` — only `APPROVED` moves the effective due.
- **Assignment status** (shared, closed): `DRAFT`, `PUBLISHED`, `CLOSED` — only `PUBLISHED` admits a submission.
- **Mirror standing** (local, closed): `CURRENT`, `SUPERSEDED`, `WITHDRAWN`.
- **Withdrawal reason codes** (local; representative five): `WRONG_FILE`, `WRONG_ASSIGNMENT_VERSION`, `DUPLICATE_SUBMISSION`, `REPLACED_BY_NEW_VERSION`, `SUBMITTED_IN_ERROR`.
- **Accepted content types** (local; representative): `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, `application/pdf`, `text/csv`, `application/zip`, `application/x-ipynb+json`.
- **Time zone convention**: `America/New_York`, term `2026-07-06`–`2026-08-28`.
- **Prerequisite records** (not lookups): the governing roster mirror (Maya, `DATA-110-EN`/`01`, tutor Daniel Ortiz, `ACTIVE`), the A3-v1 basis mirror (due `2026-07-24T23:59:00-04:00`, max points, rubric criteria), and EXT-2026-0311 `APPROVED` to `2026-07-27T23:59:00-04:00`. These arrive only through the three `record_*` mirror tools; seeding them does not make them a closed eligibility catalog, and a later peer version legitimately replaces them.

## 7. Response Examples

Source shapes below are from the Canvas LMS API and Moodle `mod_assign` documentation as recalled; treat exact key spellings as verified-in-substance, and any field I flag as uncertain as unverified. Local record/list/pagination/error JSON is Draft's.

**Canvas Submission object** (returned by `POST /api/v1/courses/:course_id/assignments/:assignment_id/submissions` and `PUT .../submissions/:user_id`) — note the split between `workflow_state` and the `late`/`seconds_late` pair that HandInBox collapses into one status, and the nullable `url`/`body` for an upload submission:

```json
{
  "id": 1, "assignment_id": 1, "user_id": 1,
  "submitted_at": "2026-07-20T21:42:00Z",
  "attempt": 2,
  "body": null, "url": null,
  "submission_type": "online_upload",
  "workflow_state": "submitted",
  "late": false, "seconds_late": 0,
  "excused": false, "missing": false,
  "late_policy_status": null, "points_deductible": null,
  "grade": null, "score": null, "grade_matches_current_submission": true,
  "preview_url": "https://example.instructure.com/courses/1/assignments/1/submissions/1?preview=1",
  "attachments": [
    { "id": 7, "display_name": "maya_chen_a3_v2.xlsx", "filename": "maya_chen_a3_v2.xlsx",
      "content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      "size": 48213, "created_at": "2026-07-20T21:42:00Z", "url": "https://example.instructure.com/files/7/download" }
  ]
}
```

**Canvas file-upload handshake** for a submission (`POST .../submissions/:user_id/files`): step 1 returns either the file (already uploaded) or `{upload_url, upload_params}`; step 3 returns the File object. Canvas documents no SHA-256 (or md5) on the File object, which is why the digest is a local field:

```json
{ "upload_url": "https://upload.example.com/files", "upload_params": { "key": "…", "policy": "…", "signature": "…" } }
```

**Canvas AssignmentOverride** — the real analogue of an approved extension (per-student `due_at`); HandInBox mirrors only the due instant and keeps the window from the assignment:

```json
{ "id": 3, "assignment_id": 1, "title": "EXT-2026-0311", "student_ids": [1],
  "course_section_id": null, "group_id": null, "all_day": false, "all_day_date": null,
  "due_at": "2026-07-28T03:59:00Z", "unlock_at": null, "lock_at": null }
```

**Moodle `mod_assign_get_submission_status`** — the attempt/status/file shape HandInBox's version history mirrors (`status` values `new`/`draft`/`submitted`; `attemptnumber` is 0-based in Moodle, whereas our version numbers are 1-based and labelled `v1`/`v2`):

```json
{
  "lastattempt": {
    "submission": { "id": 11, "userid": 2, "attemptnumber": 1, "timecreated": 1784576520,
                    "timemodified": 1784576520, "status": "submitted", "groupid": 0, "assignment": 1, "latest": 1 },
    "submissiongroup": null,
    "plugins": [ { "type": "file", "name": "File submissions",
      "fileareas": [ { "area": "submission_files",
        "files": [ { "filename": "maya_chen_a3_v2.xlsx", "filepath": "/", "filesize": 48213,
                     "mimetype": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     "timemodified": 1784576520, "contenthash": "…" } ] } ] } ]
  },
  "feedback": null,
  "gradingstatus": "notgraded",
  "previousattempts": []
}
```

**Moodle `mod_assign_remove_submission` / `mod_assign_submit_for_grading`** return a general status plus a `warnings` array (`{"item":"", "itemid":0, "warningcode":"…", "message":"…"}`); HandInBox's refusals should follow the same shape of "status + coded warnings" rather than bare exceptions, and no local JSON is asserted as a vendor shape here.

Limitation to record: no Canvas or Moodle response documents a learner-side "withdraw this submitted attempt, keep it readable" operation with a coded reason, a server-stamped receipt instant separate from `submitted_at`, or a SHA-256 attachment digest. Those three are the ecosystem's declared adaptations, grounded in the shared brief and in Canvas's `late`/`seconds_late` computation and Moodle's attempt/status model, not in a vendor endpoint.