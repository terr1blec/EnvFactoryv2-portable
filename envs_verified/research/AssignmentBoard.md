1. **Direction**
   `AssignmentBoard` — the tutor-side assignment publication desk for Northbridge Evening School (Summer 2026 evening term, DATA-110-EN section 01). It fills the "marking basis" gap in the supplied EveningSchool ecosystem: nothing else owns the numbered, frozen assignment version (file, rubric, base due date, submission window) that HandInBox binds a submission to and GradingDesk must cite.

2. **Overview**
   The operator is tutor Daniel Ortiz, signed in as the section's assignment publisher. He stages an assignment, attaches the brief file and rubric, sets the base due instant and submission window, and publishes numbered immutable versions; a later correction (wrong file, wrong rubric, wrong due date) is a new version that supersedes the earlier one, or a withdrawal with a coded reason when no replacement stands. HandInBox reads the published version to bind Maya Chen's `S-2026-0719-v2`, and GradingDesk reads the same version plus its rubric as the marking basis for `A3-v1` (due 2026-07-24 23:59 America/New_York). Scope: assignment identity, version chain, attachments with SHA-256, rubric, base due date, submission window, assignment status DRAFT/PUBLISHED/CLOSED. Explicitly excluded: learner identity and enrollment (RosterDesk), submissions and lateness labelling (HandInBox), extension approval and the learner's effective due instant (ExtensionDesk), grades/results (GradingDesk, ResultBook), notices (NoticeDesk).
   *Source basis and limitation:* no vendor publishes an API for "evening-school assignment publishing" as such, so this member is a **business-grounded local model**, not a vendor endpoint. The two authentic contracts used only as behavioural grounding are the **Google Classroom API v1 `courses.courseWork` resource and methods** (developers.google.com/classroom/reference/rest/v1/courses.courseWork) and the **Canvas LMS Assignments, Assignment Overrides and Rubrics REST APIs** (canvas.instructure.com/doc/api/assignments.html, /assignments_overrides.html, /rubrics.html), plus **1EdTech LTI Assignment and Grade Services 2.0** (line item `resourceId`, `scoreMaximum`, `startDateTime`, `endDateTime`) for the shape of a gradeable line item with a window and a maximum score. These are *patterns*, deliberately not blended into a claim that one product behaves like the other: Classroom keeps drafts editable and treats a published item as frozen, while Canvas updates a published assignment in place and models a per-student due date as an AssignmentOverride. This simulator chooses the Classroom-style frozen-version model plus Canvas-style unlock/lock window as an **adaptation**, and the local JSON wire is Draft's to define.

3. **Entities**

   **SectionReference** (read-only local reference, not enrollment)
   Purpose: tells the assignment which course/section it belongs to. Fields: `course_code` ("DATA-110-EN"), `section_code` ("01"), `course_title` ("Practical Data Analysis"), `term_code` ("SUMMER-2026"), `term_start_date`/`term_end_date` (2026-07-06 / 2026-08-28), `time_zone` ("America/New_York"). It holds no learners and no tutor-of-section fact — RosterDesk owns enrollment and tutor assignment; AssignmentBoard records only which tutor published.

   **Assignment** (stable identity)
   Purpose: the assignment the learner and tutor both name, e.g. A3. Fields: `assignment_ref` (stable, operator-supplied or minted; "A3"), `version_label` pattern `"<assignment_ref>-v<version_number>"` (the string the ecosystem cites: "A3-v1"), `section` (course_code + section_code), `title` ("Cleaning a Public Dataset"), `work_type` (closed code, default `ASSIGNMENT`), `publisher_staff_ref` (Daniel Ortiz's staff reference — a local record of who publishes, never an assertion about who is assigned to the section), `status` (`DRAFT` | `PUBLISHED` | `CLOSED`), `current_published_version_number` (null while DRAFT), `open_draft_version_number` (null when no draft is open), `latest_version_number`, `created_at`, `updated_at`.
   Relationships: one Assignment owns an ordered chain of AssignmentVersions; exactly one version may be open as a draft and at most one version is the current published marking basis.

   **AssignmentVersion** (numbered, frozen snapshot — the citable marking basis)
   Fields: `assignment_ref`, `version_number` (integer ≥ 1, monotonic, no gaps), `version_label`, `status` (`DRAFT` | `PUBLISHED` | `SUPERSEDED` | `WITHDRAWN` | `DISCARDED`), `title`, `instructions` (text), `due_at` (timezone-aware ISO-8601 instant carrying its America/New_York offset, e.g. `2026-07-24T23:59:00-04:00`; the **assignment's own base due date**, never an extension), `due_time_zone` ("America/New_York"), `submission_window_open_at` (nullable instant), `submission_window_close_at` (nullable instant), `max_points` (positive number, 2 dp), `grading_scheme` (closed code), `change_note`, `published_at`, `published_by`, `supersedes_version_number`, `superseded_by_version_number`, `withdrawn_at`, `withdrawal_reason_code`, `withdrawal_note`, `created_at`, `updated_at`.
   Immutability: once `PUBLISHED`, every content field above (including `due_at`, attachments and rubric) is frozen; only the lifecycle stamps (`superseded_by_version_number`, `withdrawn_at`, `withdrawal_reason_code`) may still be written by the supersession/withdrawal operations. This mirrors Classroom's documented refusal to patch a published coursework item (only DRAFT coursework is patchable) and is the reason a correction needs a new number.
   Relationship to downstream: HandInBox records the version a submission was received against; GradingDesk must cite the *current* published version plus its rubric.

   **RubricCriterion** (nested inside one version, 0..n)
   Fields: `criterion_ref`, `position`, `description`, `points` (≥ 0), `levels[]` each `{level_label, points, description}`. Source grounding: Classroom rubrics are a list of criteria with performance levels carrying points, and Canvas rubric criteria carry `points` plus `ratings[{description, points}]`. Local choice: the sum of criterion `points` must equal the version's `max_points` before publication, and criterion `levels` points must not exceed the criterion points.

   **AssignmentAttachment** (independently inspectable evidence)
   Purpose: the brief file, rubric sheet or starter dataset the tutor published, kept as its own record so a reader can check exactly what was attached to which version. Fields: `attachment_ref`, `assignment_ref`, `version_number`, `role_code` (`BRIEF` | `RUBRIC_SHEET` | `DATASET` | `TEMPLATE` | `OTHER`), `file_name`, `content_type`, `byte_size` (bytes, integer), `sha256` (lowercase 64-hex), `registered_at`. One version may hold several attachments. Only the attachment belonging to a draft version may be removed; a published version's attachments are frozen and a wrong file is corrected by publishing a new version. (Adapted from the "materials/driveFile" idea in Classroom coursework and from LTI AGS/file handling generally; the checksum fields are a simulator-local evidence model, not a vendor field.)

4. **Tools** (local names/signatures are Draft's; these are the required capabilities)
   - **Reference read.** Serve the closed code sets, the section catalog and the time-zone convention so a write can select legal values before it is attempted.
   - **Create assignment draft.** Inputs: `assignment_ref` (or mint), `course_code`, `section_code`, `title`, `work_type`. Effect: creates the Assignment in `DRAFT` with `version_number = 1` open for editing; no downstream read sees it. Refusal: `assignment_ref` already used for another section; unknown section; work type not in the closed set.
   - **Update draft version.** Inputs: `assignment_ref`, `version_number`, and any of title, instructions, `due_at`, `submission_window_open_at`, `submission_window_close_at`, `max_points`, `grading_scheme`, `change_note`. Effect: edits the open draft only. Refusal: version not in `DRAFT`; `due_at` not parseable as an offset-bearing instant; window open after close; window close before `due_at`; `max_points ≤ 0`; assignment `CLOSED` (reopen first). This is the only place a wrong due date or wrong max points may be typed, and only before publication.
   - **Set rubric criteria.** Inputs: `assignment_ref`, `version_number`, full ordered criteria list. Effect: replaces the draft's rubric. Refusal: version not `DRAFT`; criterion points sum ≠ `max_points`; a level's points exceed its criterion points.
   - **Attach assignment file.** Inputs: `assignment_ref`, `version_number`, `role_code`, `file_name`, `content_type`, `byte_size`, `sha256`. Effect: registers an AssignmentAttachment on the open draft and returns its `attachment_ref`. Refusal: version not `DRAFT`; malformed checksum or negative size; duplicate file name within the version. (Upload of bytes is out of scope; the tutor supplies the declared file facts, as the artifact-style members in this ecosystem do.)
   - **Remove draft attachment.** Inputs: `attachment_ref`. Effect: removes it from the open draft only. Refusal: attachment belongs to a published, superseded or withdrawn version.
   - **Verify attachment checksum.** Inputs: `attachment_ref`, `sha256` (recomputed). Effect: returns match/mismatch against the stored digest so a reader can prove the brief it holds is the one published. Refusal: unknown attachment.
   - **Discard draft.** Inputs: `assignment_ref`, `version_number`. Effect: status `DISCARDED`, the number is released and the next draft reuses it, so no gap appears in the chain; a never-published version 1 leaves the Assignment back in `DRAFT` with no citable basis. Refusal: version not `DRAFT`; version already published.
   - **Publish version.** Inputs: `assignment_ref`, `version_number`. Effect: freezes the draft as `PUBLISHED`, sets `published_at`/`published_by`, sets `current_published_version_number`, sets `superseded_by_version_number` and `superseded_at` on the previously current version (`SUPERSEDED`), sets the Assignment to `PUBLISHED`. Refusal: version not `DRAFT`; missing `due_at`; no attachment in role `BRIEF`; empty rubric or rubric total ≠ `max_points`; assignment `CLOSED`. (Publish-readiness must be answerable *before* the call, e.g. through the draft read, so a tutor is not surprised.)
   - **Open revision.** Inputs: `assignment_ref`, `copy_from_version_number` (default current published), `change_note`. Effect: opens `latest_version_number + 1` as `DRAFT`, copied from the cited published version, leaving the live basis untouched. Refusal: a draft is already open; source version unknown to this assignment.
   - **Withdraw published version.** Inputs: `assignment_ref`, `version_number`, `withdrawal_reason_code`, `withdrawal_note`. Effect: status `WITHDRAWN`, `withdrawn_at` set; the version stays fully readable but is no longer citable as a marking basis, and **no earlier version is silently restored**. Refusal: version not `PUBLISHED`; unknown reason code. Downstream (HandInBox/GradingDesk) must re-read the standing and pin a replacement.
   - **Set assignment status.** Inputs: `assignment_ref`, `status` (`CLOSED` | `PUBLISHED`). Effect: `PUBLISHED → CLOSED` stops any further submission for the assignment while the current published version remains the marking basis for work already received; `CLOSED → PUBLISHED` reopens it. Refusal: `CLOSED` requested while the assignment is `DRAFT` (nothing to close) or has no current published version; any attempt to set `DRAFT`.
   - **Get assignment.** Inputs: `assignment_ref`. Effect: header plus a compact version-chain map (numbers, statuses, labels, current basis) so a reader can choose what to open.
   - **List assignments / list versions.** Filters: section, status, title fragment, page/size; and per-assignment version status filter. Effect: discovery of the assignment to revise and the replacement to re-pin.
   - **Get assignment version.** Inputs: `assignment_ref`, `version_number`. Effect: the exact frozen content — instructions, `due_at` with offset, window, `max_points`, grading scheme, full rubric, attachment list with checksums, and why it is or is not the current basis.
   - **Get marking basis.** Inputs: `assignment_ref` (and optionally the version a submission is bound to). Effect: the single read HandInBox and GradingDesk use — the current published version and rubric, the base `due_at`, the submission window, the assignment status, plus a flag when the assignment is `DRAFT`/`CLOSED`/has no current version, and — when a bound version was superseded or withdrawn — what replaced it. It must state explicitly that the **effective** due instant is ExtensionDesk's fact and is not returned here.
   - **Verify version standing.** Inputs: `assignment_ref`, `version_number`. Effect: citable / not citable, the reason (draft, superseded, withdrawn, discarded, assignment closed), and the replacing version number, so a peer holding "A3-v1" learns whether to re-pin. (Recovery read analogous to a supersession-check in this ecosystem.)

5. **State & Rules**
   - **Statuses and legal transitions.** Assignment: `DRAFT → PUBLISHED` (first publish), `PUBLISHED → CLOSED`, `CLOSED → PUBLISHED`. Version: `DRAFT → PUBLISHED → SUPERSEDED | WITHDRAWN`; `DRAFT → DISCARDED`. No other transitions exist; nothing returns to `DRAFT` once published. *(Local model; the shared brief fixes the DRAFT/PUBLISHED/CLOSED vocabulary.)*
   - **Only a published, non-withdrawn version is a marking basis.** Drafts, discarded, superseded and withdrawn versions are readable but not citable — the direct expression of the ecosystem rule that "an older or draft assignment version cannot be used as the marking basis." A superseded version remains the *version a submission was received against*, which is HandInBox's fact, not a marking basis.
   - **Append-only correction.** Every correction to a published fact (title, instructions, `due_at`, window, `max_points`, grading scheme, rubric, attachment set) is published as a new numbered version that supersedes the previous one; the previous version stays readable with `superseded_by_version_number` set. There is no in-place edit of a published version. This is the Classroom-grounded pattern (only DRAFT coursework is patchable) adopted as the local rule; Canvas's in-place PUT is the deliberate contrast that we do **not** adopt.
   - **Withdrawal is not fallback.** Withdrawing a version makes it non-citable and never restores an earlier number; the recovery path is publish a replacement, or leave the assignment without a citable basis and let downstream refuse. Reason codes are required and closed.
   - **Base due date vs effective due date.** `due_at` on a version is the assignment's own deadline for everyone (2026-07-24 23:59 America/New_York = `2026-07-24T23:59:00-04:00`, i.e. `2026-07-25T03:59:00Z`). The learner's effective deadline (EXT-2026-0311 → 2026-07-27 23:59 America/New_York = `2026-07-28T03:59:00Z`) is ExtensionDesk's decision; AssignmentBoard must never store, infer or overwrite an extension, and must refuse any attempt to encode a per-learner deadline on a version. A per-learner due date in this ecosystem is an override owned elsewhere (Canvas models this as an AssignmentOverride; here it is ExtensionDesk).
   - **Time rules.** All deadline comparisons use America/New_York local calendar time; stored instants stay offset-bearing. The opening instant is 2026-07-20T22:00:00Z (18:00 EDT). `A3-v1` must therefore carry `published_at ≤ 2026-07-20T22:00:00Z` and `due_at = 2026-07-24T23:59:00-04:00`; the exact publication instant is a fixture choice, not a sourced fact. No clock skew and no future-event tolerance: an operation performed at the opening instant cannot claim a later effective time.
   - **Submission window.** `submission_window_open_at ≤ due_at ≤ submission_window_close_at` when all are set; either window bound may be omitted (Canvas treats `unlock_at`/`lock_at` as nullable). The window is advisory input to HandInBox; AssignmentBoard does not decide RECEIVED vs LATE — it only publishes the window and the base due date, and lateness with an approved extension is HandInBox's computation.
   - **Assignment CLOSED semantics.** Closing stops new submissions but keeps the current published version as the marking basis for work already received; a close on a `DRAFT` assignment is refused because there is no basis to close.
   - **Version numbering.** Monotonic per assignment, no gaps; a discarded draft releases its number; `version_label` is always `<assignment_ref>-v<version_number>`, matching the shared fact "A3-v1".
   - **Attachment immutability and evidence.** Attachments are bound to one version; a published attachment cannot be removed or replaced, and a wrong file is corrected by a new version plus a fresh attachment record. Checksum verification is a separate read so a tutor can prove the brief before grading against it.
   - **Rubric integrity.** Rubric total must equal `max_points` at publication, so a downstream rubric mark set cannot exceed the published maximum. The shared result codes PASS/FAIL/INCOMPLETE belong to GradingDesk/ResultBook; AssignmentBoard publishes a `grading_scheme` code but performs no assessment and no conversion between schemes.
   - **Unresolved, left to Draft:** (a) whether publishing a new version *after* a submission was received forces GradingDesk to re-grade against the new rubric or to refuse until it re-reads — the ecosystem says the current published version is the marking basis, but says nothing about retroactive rubric change; the safest simulator behaviour is that the new version becomes the basis and the previously bound version stays visible, with GradingDesk deciding refusal; (b) exact rubric editability on published work in Classroom is not relied on here; (c) whether `submission_window_close_at` is required for A3 is unspecified by the brief, so it may be omitted.

6. **Reference Data**
   Prerequisite records needed for a reachable workflow: the section `DATA-110-EN` / `01` in term `SUMMER-2026`, and the opening fixture assignment `A3` ("Cleaning a Public Dataset") already `PUBLISHED` at `A3-v1` with `due_at 2026-07-24T23:59:00-04:00`, a brief attachment and a rubric. Local fixture values for the attachment file name, checksum, rubric wording and `max_points` are Draft's to choose (nothing in the shared facts fixes them); the learner's own attachment `maya_chen_a3_v2.xlsx` belongs to HandInBox and must not appear here.

   | Set | Representative entries | Needed by |
   |---|---|---|
   | Assignment status | `DRAFT`, `PUBLISHED`, `CLOSED` (shared, fixed) | create, publish, close |
   | Version status | `DRAFT`, `PUBLISHED`, `SUPERSEDED`, `WITHDRAWN`, `DISCARDED` | publish, revise, withdraw, standing reads |
   | Work type | `ASSIGNMENT` (default), `SHORT_ANSWER_QUESTION`, `MULTIPLE_CHOICE_QUESTION` (Classroom's `workType` set, narrowed to what this desk uses) | create |
   | Grading scheme | `PASS_FAIL_INCOMPLETE` (default, matches the shared result codes), `POINTS` | draft header, rubric check |
   | Attachment role | `BRIEF`, `RUBRIC_SHEET`, `DATASET`, `TEMPLATE`, `OTHER` | attach, publish readiness |
   | Withdrawal reason | `WRONG_ATTACHMENT`, `WRONG_RUBRIC`, `WRONG_DUE_DATE`, `WRONG_INSTRUCTIONS`, `DUPLICATE_VERSION`, `ASSIGNMENT_CANCELLED` | withdraw |
   | Section catalog | `DATA-110-EN` / `01` / "Practical Data Analysis" / `SUMMER-2026` (2026-07-06 – 2026-08-28) | every write |
   | Time convention | `America/New_York` (EDT, UTC-4), ISO-8601 with offset | every write and read |
   | Representative A3 rubric (local fixture) | `CLEANLINESS` 10, `REPRODUCIBILITY` 10, `INTERPRETATION` 10, `PRESENTATION` 10 → `max_points` 40 | rubric set, publish check, GradingDesk |

7. **Response Examples**
   These are **documented source shapes** used only as grounding; they are not this member's wire contract, and the local record/list/error JSON is Draft's to define.

   Google Classroom API v1 `courses.courseWork` (published ASSIGNMENT item) — note the wall-clock `dueDate`/`dueTime` components with **no offset** (the zone is course-level), the `state` discriminator, and that only `DRAFT` items are patchable:
   ```json
   {
     "courseId": "1234",
     "id": "5678",
     "title": "Cleaning a Public Dataset",
     "description": "Clean the supplied extract and justify each transformation.",
     "state": "PUBLISHED",
     "workType": "ASSIGNMENT",
     "maxPoints": 40,
     "dueDate": {"year": 2026, "month": 7, "day": 24},
     "dueTime": {"hours": 23, "minutes": 59, "seconds": 0, "nanos": 0},
     "materials": [{"driveFile": {"driveFile": {"id": "abc123", "title": "a3_brief.pdf", "alternateLink": "https://drive.google.com/..."}}}],
     "creatorUserId": "9",
     "creationTime": "2026-07-13T13:05:00Z",
     "updateTime": "2026-07-13T13:05:00Z",
     "alternateLink": "https://classroom.google.com/c/.../a/...",
     "submissionModificationMode": "MODIFIABLE_UNTIL_TURNED_IN"
   }
   ```
   (Fields such as `scheduledTime`, `topicId`, `gradingPeriodId`, `assigneeMode`, `individualStudentsOptions` are omitted when unset; rubrics live in the separate `courses.courseWork.rubrics` collection.)

   Canvas LMS assignment — offset-bearing `due_at` plus nullable `unlock_at`/`lock_at` window, `points_possible`, `published`, and inline rubric with ratings:
   ```json
   {
     "id": 4,
     "name": "Cleaning a Public Dataset",
     "description": "<p>Clean the supplied extract…</p>",
     "created_at": "2026-07-13T13:05:00Z",
     "updated_at": "2026-07-13T13:05:00Z",
     "due_at": "2026-07-24T23:59:00-04:00",
     "unlock_at": "2026-07-13T00:00:00-04:00",
     "lock_at": null,
     "points_possible": 40,
     "grading_type": "pass_fail",
     "submission_types": ["online_upload"],
     "allowed_extensions": ["xlsx", "pdf"],
     "published": true,
     "muted": false,
     "has_submitted_submissions": true,
     "rubric": [
       {"id": "c1", "description": "Data cleaning completeness", "points": 10,
        "ratings": [{"id": "r1", "description": "Exemplary", "points": 10, "long_description": null}]}
     ],
     "rubric_settings": {"points_possible": 40, "free_form_criterion_comments": false}
   }
   ```
   LTI AGS 2.0 line item, for the "gradeable line item with a window and maximum score" shape: `{"id": "...", "label": "A3 Cleaning a Public Dataset", "scoreMaximum": 40, "resourceId": "A3", "tag": "ASSIGNMENT", "startDateTime": "2026-07-13T04:00:00Z", "endDateTime": "2026-07-25T03:59:00Z"}`.
   *Unverified/uncertain details:* whether Classroom permits adding or editing rubrics on an already-published coursework item, the precise resolution of Classroom `dueTime` against `course.timeZone` in every API surface, and Canvas's exact 422 error envelope are not asserted here; they are not needed for this member's workflows and are marked unknown rather than invented. No local wire example is supplied because no vendor contract governs it.