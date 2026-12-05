1. **Direction** — Build **RosterDesk**, the registrar-owned roster of record for Northbridge Evening School's Summer 2026 evening term: adult learner identity, active enrollment in a term section, and the section's tutor assignment, issued as a numbered, citable roster version that HandInBox and GradingDesk must read. The catalogue has membership rosters (MemberRoster, ClubRoster, WalkerRoster) and employer onboarding (StaffRecords) but no academic *enrollment of record* with term → course → section → tutor and a version a submission desk and an assessor can bind to; that is the gap.

2. **Overview**

   One signed-in operator — the Northbridge registrar — maintains the school's learner identity records and their enrollment in evening-term sections, assigns the tutor who owns each section, and issues numbered, immutable roster versions. Two connected workflows use it: (a) the learner hands work in against her own learner reference and the submission desk must confirm she is actively enrolled in the section for that assignment's term; (b) the assigned tutor opens the grading queue and must confirm, at a specific roster version, that he is the tutor of record for that learner in that section before recording an assessment. Corrections (mis-keyed name, wrong section, duplicate identity, wrong tutor) and withdrawals are handled append-only, so an earlier cited version stays readable while a newer one supersedes it.

   **Source basis and limitation.** RosterDesk is a local registrar desk, not a vendor product, and no vendor endpoint is being reproduced. Its vocabulary and semantics are grounded in the two public roster standards for education systems: **1EdTech (IMS Global) OneRoster 1.2** (REST binding; `users`, `orgs`, `courses`, `classes`, `enrollments`, `academicSessions`; closed role and status vocabularies) and **1EdTech LTI 1.3 Names and Role Provisioning Services (NRPS) 2.0** (context-scoped membership read with role URIs and Active/Inactive/Deleted membership status). Learner-education-record access limits follow **FERPA** (20 U.S.C. § 1232g; 34 CFR Part 99, esp. § 99.31(a)(1) school officials with legitimate educational interest, § 99.30 prior written consent for disclosure). Institutional SIS products (Ellucian Banner Student, Oracle PeopleSoft Campus Solutions, Workday Student) hold the same business facts, but their field contracts and endpoint names are **not verified here** and are deliberately not claimed.

   **Scope.** Learner identity, tutor identity, term/course/section reference data, section tutor assignment, enrollment standing, numbered roster versions and their audit trail. **Excluded:** assignments, rubrics and due dates (AssignmentBoard); extensions (ExtensionDesk); submissions, attachments and lateness (HandInBox); marks, feedback and assessment decisions (GradingDesk); gradebook entries and results (ResultBook); notices, consented contact channels and delivery evidence (NoticeDesk). RosterDesk holds **no** grade, submission, extension, result, notice, consent or delivery data.

3. **Entities**

   **Learner** — one adult person on the school's roster; owns the stable `learner_reference` that every other member cites (the shared contract's roster/learner key). Fields: `learner_reference` (string, issued once, immutable, never reused; shared fact: Maya Chen = `NS-2026-00417`), `given_name`, `family_name`, `middle_name` (nullable), `display_name`, `date_of_birth` (date, nullable, staff-only — not in any peer projection), `institutional_email` (nullable; an identity attribute only — it is **not** a consent record and **not** a notice destination, which belongs to NoticeDesk), external/prior identifier values (the OneRoster `userIds[] {type, identifier}` / `userMasterIdentifier` analogue, used for duplicate detection), `identity_status` (closed: `ACTIVE`, `MERGED`, `RETIRED`), `merged_into_learner_reference` (nullable; set when `MERGED`), `created_at`, `updated_at` (timezone-aware instants). OneRoster models the learner as a `user` whose `role` is `student` and whose `identifier` carries the institution's own human-readable id — the exact mapping for `NS-2026-00417` (1EdTech OneRoster 1.2 REST specification, `users` resource).

   **Tutor** — the staff assessor of record (shared fact: Daniel Ortiz). Fields: `tutor_reference`, `given_name`, `family_name`, `display_name`, `staff_status` (`ACTIVE`/`INACTIVE`), `created_at`, `updated_at`. Source-faithful modelling treats a tutor as a `user` with role `teacher` (OneRoster) / LIS `Instructor` (NRPS); a locally separate staff record is an acceptable adaptation as long as the role vocabulary stays closed.

   **Term** — the academic session the enrollment belongs to. Fields: `term_code` (shared fact: the Summer 2026 evening term, 2026-07-06 to 2026-08-28), `title`, `session_type` (`TERM`, with `SEMESTER`/`SCHOOL_YEAR`/`GRADING_PERIOD` available in the source vocabulary), `start_date`, `end_date` (**local calendar dates**, not instants), `parent_term_code` (nullable), `status`. OneRoster types `academicSessions.startDate`/`endDate` as dates and `dateLastModified` as a datetime; that date/instant split is preserved.

   **Course** — `course_code` (`DATA-110-EN`), `title` (`Practical Data Analysis`), `subject_code`, `status`. Courses are term-independent in the source model; the section binds them to a term.

   **Section** — the teachable class, the unit a tutor is assigned to. Fields: `section_reference`, `course_code`, `term_code`, `section_code` (`01`), `title`, `class_type` (`SCHEDULED`; source vocabulary also allows `HOMEROOM`), `location` (nullable), `status`. A section belongs to exactly one course and one term.

   **SectionTutorAssignment** — the tutor-of-record fact, **owned at section level, not per learner** (source-faithful: OneRoster models teachers as `enrollments` on the `class` with `role: teacher` and a `primary` flag; NRPS returns instructors as memberships of the same course context). Fields: `assignment_reference`, `section_reference`, `tutor_reference`, `assignment_role` (`PRIMARY`, `ASSISTING`), `effective_from` (instant), `effective_to` (nullable instant), `record_status` (`ACTIVE`/`SUPERSEDED`/`WITHDRAWN`), `reason_code`, `supersedes_assignment_reference`, `recorded_at`. Exactly one `PRIMARY` assignment is in force for a section at any instant; assisting tutors may exist but never become the tutor of record.

   **Enrollment** — one learner in one section for one term; the fact HandInBox and GradingDesk rely on. Fields: `enrollment_reference`, `learner_reference`, `section_reference`, `term_code`, `enrollment_status` (closed local catalog `ACTIVE`/`WITHDRAWN`/`COMPLETED`), `status_effective_at` (instant), `enrolled_on` (local date, within the term window), `ended_on` (nullable local date), `record_status` (`ACTIVE`/`SUPERSEDED`/`RETIRED`), `reason_code`, `recorded_at`. Unique per (`learner_reference`, `section_reference`); a learner may hold enrollments in more than one section of the term. **Do not conflate** `record_status` with `enrollment_status`: OneRoster's `status` (`active`/`tobedeleted`) is a record-lifecycle/delta-sync flag, whereas institutional registration standing is a separate institution-defined catalog (OneRoster 1.2, `status` on every resource).

   **RosterVersion** — the numbered, immutable, citable snapshot peers read. Fields: `learner_reference`, `term_code`, `version_number` (positive integer, monotonic per learner per term), `issued_at` (instant), `supersedes_version_number` (nullable), `change_reason`, and the frozen snapshot: learner `display_name` and `identity_status`; for each enrollment in the term — `enrollment_reference`, `course_code`, `section_reference`, `section_code`, `tutor_reference`, `tutor_display_name`, `enrollment_status`, `status_effective_at`. A version is never edited; a consequential change issues the next number. The read that peers cite is the pair (`learner_reference`, `version_number`); the read that tells a peer it is stale is the same pair returned alongside the learner's current `version_number`.

   **RosterEvent** — append-only audit row for every consequential write: `audit_reference`, `occurred_at` (instant), `local_time`, `actor`, `subject_reference` (learner/section/tutor), `event_kind`, `reason_code`, `changed_fields` (before → after), `resulting_roster_version` (nullable), `note`.

4. **Tools**

   No vendor endpoint is reproduced, so these are capabilities with established information requirements; local names, signatures, defaults and envelopes are Draft's.

   - **Reference data read** — return the closed catalogs below (terms, courses, sections, tutors, role codes, enrollment statuses, identity statuses, reason codes, event kinds), the date/instant rule and the timezone rule, before any write.
   - **Register learner** — create a `Learner` and issue `learner_reference`; creates no enrollment, no consent, no contact channel. Refuses a duplicate existing learner with the same external identifier or name-plus-identifier pair (offer merge instead).
   - **Correct learner identity** — append-only correction of name fields, `date_of_birth` or identifier values, with a mandatory `reason_code`, the expected current `updated_at` (optimistic check) and the resulting roster version noted. Refuses a value that would collide with another live learner reference/identifier. A name correction issues a new roster version because `display_name` appears in the snapshot; a correction to a field absent from the snapshot must not alter any already-issued version's content.
   - **Merge duplicate learners** — resolve a duplicate identity: survivor + duplicate + reason; the duplicate's `identity_status` becomes `MERGED` and its reference keeps resolving to the survivor on every read, while the survivor's enrollments/versions govern. Refuses self-merge and merging across an already-merged chain.
   - **Split merged learner** — recovery for a wrong merge: restore the duplicate's own identity and enrollments and clear the redirect, keeping both the merge and the split auditable.
   - **Open enrollment** — enroll a learner into a section for a term, recording `enrolled_on` and initial `enrollment_status` (`ACTIVE`), and issuing roster version 1 for that learner's term. Preconditions/refusals: learner exists and is `ACTIVE` (not merged/retired); section exists and belongs to the named term; `enrolled_on` lies within the term window; no live enrollment already exists for that learner and section; the section has a primary tutor in force (otherwise the version's tutor is null and the peer read says so — an explicit "no tutor of record" outcome, not a silent pass).
   - **Change enrollment status** — move `ACTIVE` → `WITHDRAWN` (learner drop) or `ACTIVE` → `COMPLETED` (after the term end date), or reinstate `WITHDRAWN` → `ACTIVE` as a correction, with `status_effective_at`, `reason_code` and a new roster version. Refuses a status outside the closed catalog and a completion date before the term end. Withdrawal retires nothing: the enrollment and all versions stay readable.
   - **Correct enrollment** — fix a mistaken section or term reference on a live enrollment (mis-keyed reference), issuing a new version and preserving the prior one. Refuses a section from a different term than the enrollment's term.
   - **Assign section tutor** — set or replace the `PRIMARY` tutor (or add an `ASSISTING` tutor) for a section with `effective_from` and `reason_code`; supersedes the prior assignment and **re-derives a new roster version for every learner actively enrolled in that section**, because the tutor is a section fact. Refuses an `INACTIVE`/unknown tutor and a second simultaneous `PRIMARY`.
   - **Get learner roster (peer read)** — keyed by `learner_reference` (+ `term_code` where the learner holds more than one term's record): return the learner's current `version_number`, `issued_at`, identity status, and each enrollment line (course, section, tutor of record, enrollment status, status effective instant), plus a derived `active_for_assessment`/`active_for_submission`-style boolean that is strictly `enrollment_status = ACTIVE` **and** the term contains the query instant. RosterDesk states the fact; HandInBox and GradingDesk apply their own rules on top of it.
   - **Get roster version** — exact-version read for a cited (`learner_reference`, `version_number`), returning the frozen snapshot verbatim plus `superseded_by_version_number` and the learner's current version so the caller can see it is stale. Refuses an unknown version number (it must not silently return the current one).
   - **Check tutor assignment** — the grading gate: given `learner_reference`, `tutor_reference`, `term_code`, `course_code`/`section_reference` and optionally a cited `version_number`, answer whether that tutor is the tutor of record for that learner's section at that version, returning the version actually checked and a `cited_version_stale` flag. A caller citing an old version after a tutor reassignment gets `authorized: false`/stale rather than a pass.
   - **List / search learners** — discovery by name fragment, `learner_reference`, external identifier, section, or identity/enrollment status, optionally including merged references and showing the redirect target.
   - **List section roster** — the tutor's bulk read: the section's actively enrolled learners with each learner's current roster version, so the tutor can open the grading queue without already holding ids.
   - **List roster events** — append-only audit read by subject, event kind and instant window.

   Out of scope as tools: creating grades, submissions, extensions, results or notices; changing any of those; editing an issued version.

5. **State & Rules**

   - **Identity.** `learner_reference` is issued once, is immutable, is never reused, and **remains resolvable after a merge** (it redirects to the survivor). It is the shared handoff key: the ecosystem's "roster reference" and "learner reference" are the same value, and Maya Chen's is `NS-2026-00417`. A merged reference resolving to a survivor must never be re-issued to a different person.
   - **Structure.** Term → course → section, with a section belonging to exactly one course and one term; enrollment links one learner to one section of the term; at most one live enrollment per (learner, section). Tutor of record is a section fact with exactly one `PRIMARY` assignment in force at any instant; assisting tutors are recorded but are never the tutor of record.
   - **Versioning.** Every consequential change (identity correction affecting the snapshot, enrollment opened/status-changed/section-corrected, primary tutor reassigned) issues the next `version_number` for that learner in that term, superseding — never overwriting — the previous one. Superseded versions stay readable verbatim with the tutor and status as at issue. A caller may cite any issued version; a citation of a non-current version is answered as stale, never silently upgraded. Draft may instead scope version numbers per enrollment provided peers can still cite an exact version and detect staleness; the ecosystem's "the same roster version" requirement is the binding constraint.
   - **Tutor consequence.** Because the tutor is assigned to the section, a tutor reassignment changes the roster version of *every* active learner in that section; an assessor who read the earlier version must re-read before grading. This is the intended "replacement/re-check" path for a wrong tutor assignment: correct the section assignment (new version), do not edit a learner's frozen snapshot.
   - **Enrollment standing.** `ACTIVE` is the only standing under which a peer should treat the learner as enrolled for that section; `WITHDRAWN` and `COMPLETED` keep the record and history readable but are not "enrolled now". Status changes are effective-dated (`status_effective_at`); a status change must not rewrite an earlier version's recorded status. Reinstatement after a mis-keyed withdrawal is a new version with a reason code, not a deletion.
   - **Term and time.** All deadline-style comparisons elsewhere in the ecosystem use America/New_York local time (shared fact: EDT, UTC-4, on Monday 20 July 2026, opening instant `2026-07-20T22:00:00Z` = 18:00 local). RosterDesk stores instants timezone-aware (RFC 3339 with offset) and stores term/section/enrollment **dates** as local calendar dates (ISO 8601 `YYYY-MM-DD`), matching OneRoster's date-typed `startDate`/`endDate`. RosterDesk computes no submission, extension or grading deadlines.
   - **Correction coverage.** Supported correction paths: wrong name (identity correction + new version); wrong section or term on an enrollment (enrollment correction + new version); duplicate person created twice (merge, with the losing reference still resolving, plus split as recovery); wrong tutor (supersede the section assignment, which re-derives learner versions); wrong enrollment status (status change or reinstate with reason); mis-keyed learner reference supplied by a peer (answer by redirecting merged references and refusing unknown ones — never fuzzy-match a near-identical reference to a different learner). Immutable snapshots are never edited to fix a mistake; they are superseded.
   - **Access.** Staff (registrar, tutor, course office) read full identity, version chains and audit. A learner-scoped read returns only that learner's own roster fact and version, and must not expose other learners in the section — the FERPA legitimate-interest/minimal-projection basis (20 U.S.C. § 1232g; 34 CFR § 99.31(a)(1)). RosterDesk holds no consent and no delivery destination, so it cannot authorize contact; NoticeDesk does.
   - **Refusal invariants** (each returned as a coded refusal, not a silent success): unknown or merged-but-unresolvable reference; section/term mismatch; duplicate live enrollment; inactive or unknown tutor; second simultaneous primary tutor; status value outside the closed catalog; completion before term end; enrollment date outside the term window; edit of an issued version; merge of a learner into itself; identity/identifier collision.
   - **Caller assertions.** A peer asserting "Maya is active and Daniel is her tutor" cannot override RosterDesk's recorded state; the peer read returns RosterDesk's own values and version, and a caller citing a version that never existed is refused.
   - **Simulator vs source.** The enrollment status catalog (`ACTIVE`/`WITHDRAWN`/`COMPLETED`), the reason-code catalog, version numbering and reference formats are **local choices**; OneRoster supplies only the `active`/`tobedeleted` record-status vocabulary, and institutional registration codes are institution-defined. Whether Northbridge treats enrollment status as FERPA directory information is **unknown** and must not be assumed.
   - **Opening state (fixed).** At `2026-07-20T22:00:00Z`: Maya Chen `NS-2026-00417` exists and is `ACTIVE`; she has a live `ACTIVE` enrollment in `DATA-110-EN` section `01` for the Summer 2026 evening term; Daniel Ortiz is the `PRIMARY` tutor of that section; a roster version exists for Maya at a number and instant at or before the opening instant (nothing later). No submission, grade, result or notice state is implied by these facts.

6. **Reference Data**

   **Term (needed to scope enrollment and to tell a peer which term's roster is cited).**

   | term_code | title | type | start_date | end_date | status |
   |---|---|---|---|---|---|
   | 2026-SU-EVE | Summer evening term 2026 | TERM | 2026-07-06 | 2026-08-28 | ACTIVE |
   | 2026-SP-EVE | Spring evening term 2026 *(optional, for prior-term lookups)* | TERM | 2026-01-20 | 2026-05-08 | CLOSED |

   **Course / section (needed to bind an enrollment and to derive the tutor).**

   | course_code | title | section_code | section_reference | primary tutor | term_code |
   |---|---|---|---|---|---|
   | DATA-110-EN | Practical Data Analysis | 01 | (local id) | Daniel Ortiz | 2026-SU-EVE |
   | DATA-110-EN | Practical Data Analysis | 02 *(optional, filter exercise)* | (local id) | (other tutor) | 2026-SU-EVE |

   **Role codes (closed; needed for the learner/instructor distinction peers read).** `LEARNER` (OneRoster `student`; LIS `…/membership#Learner`), `TUTOR` (OneRoster `teacher`; LIS `…/membership#Instructor`). `PRIMARY`/`ASSISTING` for section tutor assignment.

   **Enrollment status (closed, local).** `ACTIVE`, `WITHDRAWN`, `COMPLETED` — with the rule that only `ACTIVE` means "enrolled now". Kept strictly distinct from the record-status values `active`/`tobedeleted`.

   **Identity status (closed, local).** `ACTIVE`, `MERGED`, `RETIRED`.

   **Reason codes (closed, local; each write selects one).** `IDENTITY_CORRECTION`, `MIS_KEYED_REFERENCE`, `WRONG_SECTION`, `WRONG_TERM`, `DUPLICATE_IDENTITY`, `WRONG_MERGE_SPLIT`, `TUTOR_REASSIGNED`, `TUTOR_ASSIGNMENT_CORRECTED`, `LEARNER_WITHDREW`, `TERM_COMPLETED`, `ENROLLMENT_REINSTATED`.

   **Event kinds (closed, local).** `LEARNER_REGISTERED`, `IDENTITY_CORRECTED`, `LEARNERS_MERGED`, `LEARNER_SPLIT`, `ENROLLMENT_OPENED`, `ENROLLMENT_STATUS_CHANGED`, `ENROLLMENT_CORRECTED`, `TUTOR_ASSIGNED`, `ROSTER_VERSION_ISSUED`.

   **Fixed rules.** Timezone America/New_York (EDT, UTC-4 on 2026-07-20); term/section/enrollment dates are local calendar dates; instants are timezone-aware RFC 3339; `learner_reference` format `NS-<year>-<5 digits>` (shared fact `NS-2026-00417`). The illustrative second term/section/tutor exist only to make list/search filters exercisable and must not contradict the shared facts.

   **Prerequisite data for the reachable workflow:** the term 2026-SU-EVE, course DATA-110-EN, section 01, tutor Daniel Ortiz with an active PRIMARY assignment, and Maya's active enrollment at roster version 1. Nothing else is required to reach the ecosystem's completed workflow.

7. **Response Examples**

   These are **verified source shapes** from the public specifications, included to fix the vocabularies, nesting and null/omitted distinctions RosterDesk's peer projection should respect. They are **not** the simulator's envelope: RosterDesk's own record, list, pagination and error JSON is Draft's, since no RosterDesk vendor API was verified.

   *OneRoster 1.2 REST `academicSessions` — dates are date-typed, `parent`/`schoolYear` are `GUIDRef` objects or null:*

   ```json
   {
     "sourcedId": "term-2026su-eve",
     "status": "active",
     "dateLastModified": "2026-05-01T14:03:00.000Z",
     "title": "Summer evening term 2026",
     "type": "term",
     "startDate": "2026-07-06",
     "endDate": "2026-08-28",
     "parent": null,
     "schoolYear": { "href": "https://sis.example/ims/oneroster/v1p2/academicSessions/sy-2026", "sourcedId": "sy-2026", "type": "academicSession" }
   }
   ```

   *OneRoster 1.2 REST `users` — `identifier` carries the institution's own id (the `NS-2026-00417` analogue); `userIds`/`userMasterIdentifier` support duplicate resolution:*

   ```json
   {
     "sourcedId": "usr-maya-chen",
     "status": "active",
     "dateLastModified": "2026-07-06T13:00:00.000Z",
     "enabledUser": true,
     "orgs": [{ "href": "https://sis.example/ims/oneroster/v1p2/orgs/org-northbridge", "sourcedId": "org-northbridge", "type": "org" }],
     "role": "student",
     "givenName": "Maya",
     "familyName": "Chen",
     "middleName": null,
     "identifier": "NS-2026-00417",
     "email": null,
     "sms": null,
     "phone": null,
     "username": null,
     "userIds": [{ "type": "sourcedId", "identifier": "NS-2026-00417" }],
     "userMasterIdentifier": "NS-2026-00417",
     "grades": [],
     "password": null,
     "agents": []
   }
   ```

   *OneRoster 1.2 REST `enrollments` — `role` is the closed `student|teacher` vocabulary and `primary` only means anything for a teacher row:*

   ```json
   {
     "sourcedId": "enr-maya-data110-01",
     "status": "active",
     "dateLastModified": "2026-07-06T13:00:00.000Z",
     "class": { "href": "https://sis.example/ims/oneroster/v1p2/classes/cls-data110-01", "sourcedId": "cls-data110-01", "type": "class" },
     "school": { "href": "https://sis.example/ims/oneroster/v1p2/orgs/org-northbridge", "sourcedId": "org-northbridge", "type": "org" },
     "user": { "href": "https://sis.example/ims/oneroster/v1p2/users/usr-maya-chen", "sourcedId": "usr-maya-chen", "type": "user" },
     "role": "student",
     "primary": false,
     "beginDate": "2026-07-06",
     "endDate": "2026-08-28"
   }
   ```

   *LTI NRPS 2.0 membership container — the tutor appears as a membership of the same course context with the `Instructor` role URI and an explicit `status`:*

   ```json
   {
     "id": "https://sis.example/lti/nrps/contexts/cls-data110-01/memberships",
     "context": {
       "id": "cls-data110-01",
       "label": "DATA-110-EN 01",
       "title": "Practical Data Analysis — Section 01",
       "type": ["http://purl.imsglobal.org/vocab/lis/v2/course#CourseOffering"]
     },
     "memberships": [
       {
         "status": "Active",
         "user_id": "usr-maya-chen",
         "roles": ["http://purl.imsglobal.org/vocab/lis/v2/membership#Learner"],
         "name": "Maya Chen",
         "given_name": "Maya",
         "family_name": "Chen",
         "lis_person_sourcedid": "NS-2026-00417"
       },
       {
         "status": "Active",
         "user_id": "usr-daniel-ortiz",
         "roles": ["http://purl.imsglobal.org/vocab/lis/v2/membership#Instructor"],
         "name": "Daniel Ortiz",
         "given_name": "Daniel",
         "family_name": "Ortiz",
         "lis_person_sourcedid": "<tutor reference>"
       }
     ]
   }
   ```

   **Marked unknowns for Draft.** (i) Exact OneRoster query-parameter spelling for filtering, field projection, sorting, `limit`/`offset` paging and `dateLastModified`-based delta sync is not verified here — preserve the *semantics* (closed status filter, field projection, paged reads, delta by last-modified) without claiming the parameter names. (ii) NRPS paging is via HTTP `Link` `rel="next"`; the exact companion parameters and the requiredness/optionality of `email` on a membership are not verified. (iii) Banner/PeopleSoft/Workday field contracts are unverified and unclaimed. (iv) RosterDesk's own record/list/version/error envelopes, id formats and opening fixture values beyond the shared facts are Draft's to define.