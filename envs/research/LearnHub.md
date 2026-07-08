## 1. Existing-Environment Analysis

**Covered domains and their systems:**

| Domain | Systems | Count |
|--------|---------|-------|
| travel | ActivityBooking, CarRental, CarRentalLegacy, CorporateTravelBooking, FlightBooking, FlightHub, HotelBooking, HotelBookingLegacy, RailConnect, TrainBooking, TravelGuard | 11 |
| finance | PaymentGate, PaymentGateway, PaymentHub, PaymentProcessing, SubManager, SubscriptionManagement | 6 |
| resource | BucketManager, CloudFrontCDN, CloudInfraManager, CloudInfrastructure, CloudVM | 5 |
| security | IAManager | 1 |
| code | DevPlatform | 1 |
| energy | GridFlow | 1 |
| film | CinemaPro | 1 |
| gaming | GameStore | 1 |
| health | HealthBridge | 1 |
| ip | DnsManager | 1 |
| social_media | SocialConnect | 1 |

**Domains with ZERO coverage:** academic, agriculture, business, environment, legal

The most prominent coverage gap is the **academic** domain. While there is a health domain (HealthBridge/FHIR), a code domain (DevPlatform/GitHub), and a gaming domain (GameStore/Steamworks), there is no Learning Management System (LMS) environment. This is a significant omission — LMS platforms represent one of the most widely used API ecosystems in the world, with rich entity lifecycles, complex state machines, cross-entity dependencies, and regulatory constraints (FERPA, accreditation rules, academic integrity).

## 2. Proposed Research Directions

### Candidate A — LearnHub (LMS / Canvas API)
**Domain:** academic
**What:** A Learning Management System modeled on the Instructure Canvas REST API. Core resources: Users, Courses, Terms, Sections, Enrollments, Assignments, Assignment Groups, Submissions, Grading, Rubrics.

### Candidate B — CropManage (Farm Management / Farmbrite API)
**Domain:** agriculture
**What:** A farm management system for crops, livestock, fields, harvests, inventory, equipment, and tasks.

### Candidate C — EnvTracker (Environmental Compliance / EPA APIs)
**Domain:** environment
**What:** Emissions monitoring, air quality tracking, compliance reporting, facility management.

### Commit to: **LearnHub**
**Why:** The Canvas LMS API is exceptionally well-suited for a benchmark environment because:
1. **Rich entity ecosystem**: Users, Courses, Terms, Sections, Enrollments (5 types × 7 states), Assignments (with due/lock/unlock dates, submission types, grading types), Assignment Groups (with drop rules and weights), Submissions (with attempts, grades, comments), Rubrics, Assignment Overrides, Peer Reviews, Moderated Grading.
2. **Complex state machines**: Course lifecycle (unpublished↔available→completed→deleted), Enrollment lifecycle (invited→active/rejected→completed/inactive), Submission lifecycle (unsubmitted→submitted→graded→pending_review).
3. **Cross-entity dependencies**: Enrollments depend on Courses, Sections, Users; Assignments depend on Courses, Assignment Groups; Submissions depend on Assignments, Enrollments, Users; Assignment Overrides must target valid Sections/Groups/Students uniquely.
4. **Temporal constraints**: Due dates must be between unlock and lock dates; enrollments can be restricted to course date ranges; grading periods create time-bounded grade calculations.
5. **Regulatory/rule complexity**: Grading post policies (manual vs. automatic), moderated grading workflows, anonymous grading, peer review flows, late/missing submission policies.
6. **Fills a domain gap**: Completely uncovered domain (academic) with no overlap with any existing environment.

## 3. Overview

**LearnHub** is a Learning Management System (LMS) platform modeled on the Instructure Canvas REST API. It allows users (students, teachers, TAs, administrators, observers) to interact with course content through a structured academic workflow.

**Core resources and their relationships:**
- **Terms** define academic periods (Fall 2025, Spring 2026) with start/end dates.
- **Courses** are the central container — they belong to a Term, contain Assignments and Assignment Groups, have enrolled Users, and follow a lifecycle (unpublished → available → completed → deleted).
- **Sections** sub-divide courses for separate meeting times or locations.
- **Users** are individuals who can have multiple Enrollments in different Courses.
- **Enrollments** link Users to Courses with a role (Student, Teacher, TA, Designer, Observer) and a state (invited, active, rejected, completed, inactive, deleted).
- **Assignment Groups** categorize assignments with optional weight and drop rules (drop lowest/highest, never-drop).
- **Assignments** define tasks with due dates, submission types (online upload, text entry, URL, etc.), grading types (points, percentage, letter grade, pass/fail), and lock/unlock dates.
- **Submissions** represent student work with attempts, scores, grades, and a workflow (unsubmitted, submitted, graded, pending_review).
- **Assignment Overrides** provide differentiated due/lock/unlock dates for specific Sections, Groups, or individual Students.

## 4. Research Findings

### Enrollment Lifecycle (Canvas API)
Canvas supports these enrollment states: `active`, `invited`, `creation_pending`, `deleted`, `rejected`, `completed`, `inactive`. When created, the default state is `invited` (student must accept). Setting `enrollment_state=active` skips the invitation. The destroy endpoint supports `task` parameter: `conclude`, `delete`, `inactivate`/`deactivate`. Reactivation is via PUT `reactivate`.

### Assignment Constraints (Canvas API)
Assignments have mandatory temporal ordering: `unlock_at` < `due_at` < `lock_at`. Submission types include `online_upload`, `online_text_entry`, `online_url`, `media_recording`, `student_annotation`, `online_quiz`, `none`, `on_paper`, `discussion_topic`, `external_tool`. Grading types: `pass_fail`, `percent`, `letter_grade`, `gpa_scale`, `points`, `not_graded`. Points possible is required for non-`not_graded` types.

### Assignment Group Rules (Canvas API)
Assignment Groups support a `rules` object with `drop_lowest` (int), `drop_highest` (int), and `never_drop` (list of assignment IDs). When combined, drop rules require at least (drop_lowest + drop_highest + 1) scored assignments to take effect. Group weights allow percentage weighting of final grade: `(percentage_A × weight_A) + (percentage_B × weight_B) + ... = final_percentage`. If a group has no graded items, its weight is redistributed proportionally.

### Submissions (Canvas API)
Workflow states: `submitted`, `unsubmitted`, `graded`, `pending_review`. The `grade_matches_current_submission` flag is `false` if the student has resubmitted since last grading. Submissions track attempt numbers. Late submissions are flagged with `late: true`. The `posted_grade` parameter accepts points (float), percentage (e.g., "40%"), letter grade ("A-"), or pass/fail.

### Course Lifecycle (Canvas API)
Course states: `unpublished`, `available`, `completed`, `deleted`. The update endpoint accepts an `event` parameter: `claim` (unpublish — fails if students have received graded submissions), `offer` (publish), `conclude` (read-only for participants), `delete` (complete removal), `undelete` (recovery attempt).

### Assignment Overrides (Canvas API)
Overrides can target `student_ids` (adhoc), `group_id`, or `course_section_id`. At most one target type per override. Students can only be in one adhoc override per assignment. Override dates (`due_at`, `unlock_at`, `lock_at`) can be set or cleared (set to null). When updating, all previously overridden values must be supplied to retain them.

### Moderated Grading (Canvas API)
Assignments support `moderated_grading` with `grader_count`, `final_grader_id`, `grader_comments_visible_to_graders`, `graders_anonymous_to_graders`, `graders_names_visible_to_final_grader`. Provisional grades are created by graders, and the final grader selects the definitive grade.

## 5. Entities

### User
**Purpose:** Represents a person in the system (student, teacher, TA, admin, observer).

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| user_id | string | Auto-generated prefix `usr_` | auto | Unique identifier |
| first_name | string | 1-100 chars | — | Given name |
| last_name | string | 1-100 chars | — | Family name |
| email | string | Valid email format, unique | — | Email address (also login) |
| timezone | string | Valid IANA timezone | "America/New_York" | User's timezone |
| is_admin | boolean | — | false | Whether user has admin privileges |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### Term
**Purpose:** Defines an academic period (semester, quarter, trimester) with enrollment dates.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| term_id | string | Auto-generated prefix `trm_` | auto | Unique identifier |
| name | string | 1-255 chars, unique | — | e.g., "Fall 2025" |
| start_at | string | ISO 8601 datetime | — | When the term starts |
| end_at | string | ISO 8601 datetime, after start_at | — | When the term ends |
| enrollment_visibility | string | `open`, `closed`, `future` | "open" | Whether enrollments can be made |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### Course
**Purpose:** The central container for all learning activities.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| course_id | string | Auto-generated prefix `crs_` | auto | Unique identifier |
| name | string | 1-255 chars | "Unnamed Course" | Course name |
| course_code | string | 1-100 chars, unique per account | — | Short code (e.g., "CS101") |
| term_id | string | FK to Term | null | Academic term |
| state | string | `unpublished`, `available`, `completed`, `deleted` | "unpublished" | Lifecycle state |
| start_at | string | ISO 8601 datetime | null | Course start date (requires `restrict_enrollments_to_course_dates`) |
| end_at | string | ISO 8601 datetime, after start_at | null | Course end date |
| restrict_enrollments_to_course_dates | boolean | — | false | Whether enrollments respect course dates |
| apply_assignment_group_weights | boolean | — | false | Whether to weight final grade by groups |
| hide_final_grades | boolean | — | false | Hide totals in student grades |
| public_syllabus | boolean | — | false | Make syllabus public |
| default_view | string | `feed`, `modules`, `syllabus`, `assignments` | "feed" | Home page default view |
| time_zone | string | IANA timezone | null | Course-specific timezone |
| account_id | string | — | "default" | Owning account |
| created_at | string | ISO 8601 | auto | Creation timestamp |
| concluded_at | string | ISO 8601, nullable | null | When course was concluded |

### Section
**Purpose:** Sub-division of a course for separate meeting times or locations.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| section_id | string | Auto-generated prefix `sec_` | auto | Unique identifier |
| course_id | string | FK to Course | — | Parent course |
| name | string | 1-255 chars | — | Section name (e.g., "Section A") |
| start_at | string | ISO 8601 datetime | null | Section-specific start date |
| end_at | string | ISO 8601 datetime | null | Section-specific end date |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### Enrollment
**Purpose:** Links a User to a Course with a specific role and lifecycle state.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| enrollment_id | string | Auto-generated prefix `enr_` | auto | Unique identifier |
| user_id | string | FK to User | — | The enrolled user |
| course_id | string | FK to Course | — | The course |
| section_id | string | FK to Section, nullable | null | Specific section |
| type | string | `StudentEnrollment`, `TeacherEnrollment`, `TaEnrollment`, `ObserverEnrollment`, `DesignerEnrollment` | "StudentEnrollment" | Enrollment role |
| state | string | `invited`, `active`, `rejected`, `completed`, `inactive`, `deleted` | "invited" | Enrollment workflow state |
| limit_privileges_to_section | boolean | — | false | Restrict to own section |
| start_at | string | ISO 8601 datetime | null | Enrollment start |
| end_at | string | ISO 8601 datetime | null | Enrollment end |
| associated_user_id | string | FK to User, nullable | null | For Observer enrollment: student being observed |
| current_score | float | 0.0-100.0, computed | null | Current computed score |
| current_grade | string | Computed from grading scheme | null | Current letter grade |
| final_score | float | 0.0-100.0, computed | null | Final computed score |
| final_grade | string | Computed from grading scheme | null | Final letter grade |
| last_activity_at | string | ISO 8601 | auto | Last activity timestamp |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### AssignmentGroup
**Purpose:** Categorizes assignments with optional weight and drop rules.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| group_id | string | Auto-generated prefix `grp_` | auto | Unique identifier |
| course_id | string | FK to Course | — | Parent course |
| name | string | 1-255 chars | — | Group name (e.g., "Homework") |
| position | integer | 1+ | — | Display ordering |
| group_weight | float | 0.0-100.0 | 0 | Weight percentage for final grade |
| drop_lowest | integer | 0+ | 0 | Number of lowest scores to drop |
| drop_highest | integer | 0+ | 0 | Number of highest scores to drop |
| never_drop | list[string] | List of assignment IDs | [] | Assignment IDs never to drop |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### Assignment
**Purpose:** A task or activity within a course that students complete and get graded on.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| assignment_id | string | Auto-generated prefix `asn_` | auto | Unique identifier |
| course_id | string | FK to Course | — | Parent course |
| group_id | string | FK to AssignmentGroup | — | Parent assignment group |
| name | string | 1-255 chars | — | Assignment name |
| description | string | Max 65536 chars | "" | HTML description |
| points_possible | float | >= 0.0, required if grading_type != "not_graded" | 100 | Maximum points |
| grading_type | string | `points`, `percentage`, `letter_grade`, `gpa_scale`, `pass_fail`, `not_graded` | "points" | Grading strategy |
| submission_types | list[string] | Subset of: `online_upload`, `online_text_entry`, `online_url`, `media_recording`, `student_annotation`, `none`, `on_paper`, `discussion_topic`, `external_tool` | ["online_text_entry"] | Allowed submission methods |
| allowed_extensions | list[string] | Only if submission_types includes online_upload | [] | e.g., ["pdf","docx"] |
| due_at | string | ISO 8601, must be after unlock_at if set and before lock_at if set | null | Due date/time |
| unlock_at | string | ISO 8601, must be before due_at if set | null | When assignment becomes available |
| lock_at | string | ISO 8601, must be after due_at if set | null | When assignment becomes unavailable |
| published | boolean | — | false | Whether visible to students |
| position | integer | 1+ | — | Order within group |
| allowed_attempts | integer | -1 (unlimited) or 1+ | -1 | Submission attempts allowed |
| only_visible_to_overrides | boolean | — | false | Whether assignment uses differentiated assignments |
| omit_from_final_grade | boolean | — | false | Exclude from grade calculation |
| peer_reviews | boolean | — | false | Enable peer reviews |
| automatic_peer_reviews | boolean | — | false | Auto-assign peer reviews |
| moderated_grading | boolean | — | false | Enable moderated grading |
| grader_count | integer | 1-10, only if moderated | 2 | Number of provisional graders |
| final_grader_id | string | FK to User, only if moderated | null | Final grader |
| anonymous_grading | boolean | — | false | Hide student identity from graders |
| created_at | string | ISO 8601 | auto | Creation timestamp |
| updated_at | string | ISO 8601 | auto | Last update timestamp |

### AssignmentOverride
**Purpose:** Provides differentiated due/lock/unlock dates for specific students, sections, or groups.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| override_id | string | Auto-generated prefix `ovr_` | auto | Unique identifier |
| assignment_id | string | FK to Assignment | — | Parent assignment |
| student_ids | list[string] | List of User IDs, mutually exclusive with group_id and section_id | null | Adhoc target students |
| group_id | string | FK to group set, requires assignment to be a group assignment | null | Target group |
| section_id | string | FK to Section | null | Target section |
| title | string | Required if student_ids set, 1-255 chars | — | Override title |
| due_at | string | ISO 8601, nullable | null | Overridden due date |
| unlock_at | string | ISO 8601, nullable | null | Overridden unlock date |
| lock_at | string | ISO 8601, nullable | null | Overridden lock date |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### Submission
**Purpose:** Represents a student's work on an assignment, including attempts, scores, and grading.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| submission_id | string | Auto-generated prefix `sub_` | auto | Unique identifier |
| assignment_id | string | FK to Assignment | — | Parent assignment |
| user_id | string | FK to User | — | The student |
| attempt | integer | 1+ | 1 | Attempt number |
| body | string | Max 65536 chars | null | Text submission content |
| url | string | Valid URL | null | URL submission |
| submission_type | string | `online_text_entry`, `online_url`, `online_upload`, `media_recording`, `student_annotation` | null | How submitted |
| workflow_state | string | `unsubmitted`, `submitted`, `graded`, `pending_review` | "unsubmitted" | Current status |
| score | float | >= 0.0, <= points_possible | null | Raw score |
| grade | string | Depends on grading_type | null | Display grade (letter/percentage) |
| grade_matches_current_submission | boolean | — | true | False if resubmitted since grading |
| grader_id | string | FK to User, nullable | null | Who graded |
| graded_at | string | ISO 8601 | null | When graded |
| submitted_at | string | ISO 8601 | null | When submitted |
| late | boolean | — | false | Submitted after due date |
| late_policy_status | string | `late`, `missing`, `extended`, `none`, null | null | Late/missing status |
| seconds_late_override | integer | 0+ | null | Manual seconds-late override |
| excused | boolean | — | false | Assignment excused |
| posted_grade | string | Only used in grade submission | null | When grading, the grade to post |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### SubmissionComment
**Purpose:** A comment on a submission by a grader or student.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| comment_id | string | Auto-generated prefix `cmt_` | auto | Unique identifier |
| submission_id | string | FK to Submission | — | Parent submission |
| author_id | string | FK to User | — | Who wrote the comment |
| comment | string | Max 65536 chars | — | Comment text |
| attempt | integer | null or 1+ | null | Which attempt this relates to |
| created_at | string | ISO 8601 | auto | Creation timestamp |
| edited_at | string | ISO 8601 | null | Last edit timestamp |

### Rubric
**Purpose:** A scoring guide for evaluating submissions against criteria.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| rubric_id | string | Auto-generated prefix `rub_` | auto | Unique identifier |
| course_id | string | FK to Course | — | Owning course |
| title | string | 1-255 chars | — | Rubric name |
| criteria | list[dict] | JSON, each with id, description, points, ratings[] | — | Assessment criteria |
| created_at | string | ISO 8601 | auto | Creation timestamp |

### GradingPeriod
**Purpose:** Time-bounded grading windows that isolate grade calculations.

| Field | Type | Constraints | Default | Description |
|-------|------|------------|---------|-------------|
| period_id | string | Auto-generated prefix `grd_` | auto | Unique identifier |
| title | string | 1-255 chars | — | e.g., "Midterm Period" |
| start_date | string | ISO 8601 date | — | Period start |
| end_date | string | ISO 8601 date, after start_date | — | Period end |
| weight | float | 0.0-100.0 | null | Optional period weight |
| is_closed | boolean | — | false | Whether grades can be changed |

## 6. Tools

### User Tools

**create_user**
- Parameters: `first_name` (string), `last_name` (string), `email` (string), `timezone` (string, default "America/New_York"), `is_admin` (boolean, default false)
- Behavior: Creates a new user. Email must be unique and valid format. Returns the created User object.
- Returns: User object
- Errors: `EmailAlreadyExists`, `InvalidEmail`, `InvalidTimezone`

**get_user**
- Parameters: `user_id` (string)
- Behavior: Returns user details.
- Returns: User object
- Errors: `UserNotFound`

**list_users**
- Parameters: `page` (int, default 1), `per_page` (int, default 20, max 100)
- Behavior: Paginated list of all users.
- Returns: List of User objects

### Term Tools

**create_term**
- Parameters: `name` (string), `start_at` (string, ISO 8601), `end_at` (string, ISO 8601, after start_at), `enrollment_visibility` (string, default "open")
- Behavior: Creates a term. Name must be unique.
- Returns: Term object
- Errors: `TermNameAlreadyExists`, `InvalidDateRange`

**get_term**
- Parameters: `term_id` (string)
- Returns: Term object
- Errors: `TermNotFound`

**list_terms**
- Parameters: `page`, `per_page`
- Returns: List of Term objects

### Course Tools

**create_course**
- Parameters: `name` (string, default "Unnamed Course"), `course_code` (string), `term_id` (string, nullable), `start_at` (string, nullable), `end_at` (string, nullable), `restrict_enrollments_to_course_dates` (bool, default false), `apply_assignment_group_weights` (bool, default false), `hide_final_grades` (bool, default false), `public_syllabus` (bool, default false), `default_view` (string, default "feed"), `time_zone` (string, nullable)
- Behavior: Creates a course in "unpublished" state. Validates term exists if provided. Start/end dates ignored unless restrict_enrollments_to_course_dates is true.
- Returns: Course object
- Errors: `TermNotFound`, `InvalidDateRange`

**get_course**
- Parameters: `course_id` (string)
- Returns: Course object
- Errors: `CourseNotFound`

**update_course**
- Parameters: `course_id` (string), plus all optional Course fields
- Behavior: Updates mutable fields. Supports `event` parameter: `claim` (unpublish — fails if graded submissions exist), `offer` (publish), `conclude`, `delete`, `undelete`. Changing from published to unpublished is blocked if any student has received a graded submission.
- Returns: Course object
- Errors: `CourseNotFound`, `InvalidTransition`, `GradedSubmissionsExist`

**list_courses**
- Parameters: `state` (string, optional filter), `enrollment_type` (string, optional), `term_id` (string, optional), `page`, `per_page`
- Returns: List of Course objects

### Section Tools

**create_section**
- Parameters: `course_id` (string), `name` (string), `start_at` (string, nullable), `end_at` (string, nullable)
- Behavior: Creates a section. Name must be unique within the course.
- Returns: Section object
- Errors: `CourseNotFound`, `SectionNameAlreadyExists`

**get_section**
- Parameters: `section_id` (string)
- Returns: Section object
- Errors: `SectionNotFound`

**list_sections**
- Parameters: `course_id` (string), `page`, `per_page`
- Returns: List of Section objects

### Enrollment Tools

**enroll_user**
- Parameters: `course_id` (string), `user_id` (string), `type` (string, default "StudentEnrollment"), `section_id` (string, nullable), `enrollment_state` (string, default "invited", allowed: `active`, `invited`, `inactive`), `limit_privileges_to_section` (bool, default false), `associated_user_id` (string, nullable, only for ObserverEnrollment), `start_at` (string, nullable), `end_at` (string, nullable)
- Behavior: Creates an enrollment. If the course has restrict_enrollments_to_course_dates and the enrollment_state is "active", validates current date is within course date range. If type is ObserverEnrollment and associated_user_id is provided, validates the target user exists and is enrolled in the course. Only one TeacherEnrollment is allowed per course unless it's a team-teaching scenario. Cannot enroll a user already enrolled with the same type in the same course/section.
- Returns: Enrollment object
- Errors: `CourseNotFound`, `UserNotFound`, `SectionNotFound`, `EnrollmentAlreadyExists`, `CourseDatesInactive`, `InvalidEnrollmentType`, `InvalidTransition`, `ObserverTargetNotFound`

**get_enrollment**
- Parameters: `enrollment_id` (string)
- Returns: Enrollment object
- Errors: `EnrollmentNotFound`

**list_enrollments**
- Parameters: `course_id` (string, optional), `user_id` (string, optional), `section_id` (string, optional), `type` (string, optional), `state` (list[string], optional), `page`, `per_page`
- Behavior: Lists enrollments. If no state filter, returns active and invited by default.
- Returns: List of Enrollment objects

**update_enrollment**
- Parameters: `enrollment_id` (string), `task` (string: `conclude`, `delete`, `inactivate`, `deactivate`)
- Behavior: Conclude: marks as completed (can still view). Delete: hard-deletes. Inactivate/Deactivate: user in roster but cannot participate. Can also reactivate via `reactivate` task. Concluded enrollments cannot be reactivated.
- Returns: Enrollment object
- Errors: `EnrollmentNotFound`, `InvalidTransition`, `CannotReactivateConcluded`

**accept_enrollment_invitation**
- Parameters: `enrollment_id` (string)
- Behavior: Transitions enrollment from "invited" to "active". Requires the caller to be the invited user.
- Returns: Success confirmation
- Errors: `EnrollmentNotFound`, `InvalidState`, `NotAuthorized`

**reject_enrollment_invitation**
- Parameters: `enrollment_id` (string)
- Behavior: Transitions enrollment from "invited" to "rejected".
- Errors: `EnrollmentNotFound`, `InvalidState`

### AssignmentGroup Tools

**create_assignment_group**
- Parameters: `course_id` (string), `name` (string), `position` (int, default last+1), `group_weight` (float, default 0), `drop_lowest` (int, default 0), `drop_highest` (int, default 0), `never_drop` (list[string], default [])
- Behavior: Creates an assignment group. Name must be unique per course. If `apply_assignment_group_weights` is not enabled on the course, group_weight is stored but has no effect. Validates that never_drop IDs reference actual assignments in this group (or will exist later).
- Returns: AssignmentGroup object
- Errors: `CourseNotFound`, `GroupNameAlreadyExists`, `InvalidDropRule`

**get_assignment_group**
- Parameters: `group_id` (string)
- Returns: AssignmentGroup object with assignments list
- Errors: `GroupNotFound`

**update_assignment_group**
- Parameters: `group_id` (string), plus mutable fields
- Behavior: Updates fields. If altering drop rules, validates at least (drop_lowest + drop_highest + 1) assignments exist in the group before rule takes effect.
- Returns: AssignmentGroup object
- Errors: `GroupNotFound`, `InvalidDropRule`

**delete_assignment_group**
- Parameters: `group_id` (string)
- Behavior: Deletes the group. All assignments in the group become orphaned (group reference set to null).
- Errors: `GroupNotFound`

**list_assignment_groups**
- Parameters: `course_id` (string), `include` (list[string], optional: `assignments`), `page`, `per_page`
- Returns: List of AssignmentGroup objects

### Assignment Tools

**create_assignment**
- Parameters: `course_id` (string), `group_id` (string), `name` (string), `description` (string, default ""), `points_possible` (float, default 100), `grading_type` (string, default "points"), `submission_types` (list[string], default ["online_text_entry"]), `allowed_extensions` (list[string], default []), `due_at` (string, nullable), `unlock_at` (string, nullable), `lock_at` (string, nullable), `published` (bool, default false), `allowed_attempts` (int, default -1), `only_visible_to_overrides` (bool, default false), `omit_from_final_grade` (bool, default false), `peer_reviews` (bool, default false), `automatic_peer_reviews` (bool, default false), `moderated_grading` (bool, default false), `grader_count` (int, default 2), `final_grader_id` (string, nullable), `anonymous_grading` (bool, default false)
- Behavior: Creates an assignment. Validates temporal ordering: unlock_at < due_at < lock_at. If moderated_grading: grader_count must be >= 1, grader_count must be <= (active instructor count - 1) or max 10, and final_grader_id must reference a valid active instructor. If anonymous_grading is true, moderated_grading must also be true. Online submission types require at least one allowed extension if online_upload is included.
- Returns: Assignment object
- Errors: `CourseNotFound`, `GroupNotFound`, `InvalidDateOrder`, `InvalidGradingType`, `InvalidSubmissionType`, `ModeratedGradingConfigError`, `FinalGraderNotFound`, `InvalidExtension`, `NotPublishedIfOverrides`

**get_assignment**
- Parameters: `assignment_id` (string)
- Returns: Assignment object (with computed score statistics if available)
- Errors: `AssignmentNotFound`

**update_assignment**
- Parameters: `assignment_id` (string), plus mutable fields
- Behavior: Submissions already exist: cannot change `submission_types` (fails with `SubmissionsExistError`). Can change due/lock/unlock dates. If publishing and `only_visible_to_overrides` is true, at least one override must exist.
- Returns: Assignment object
- Errors: `AssignmentNotFound`, `SubmissionsExistError`, `InvalidDateOrder`, `NoOverridesForVisibility`

**delete_assignment**
- Parameters: `assignment_id` (string)
- Behavior: Deletes the assignment and all associated submissions and overrides.
- Errors: `AssignmentNotFound`

**list_assignments**
- Parameters: `course_id` (string), `group_id` (string, optional), `search_term` (string, optional), `bucket` (string, optional: `past`, `overdue`, `undated`, `ungraded`, `unsubmitted`, `upcoming`, `future`), `page`, `per_page`
- Returns: List of Assignment objects

### AssignmentOverride Tools

**create_assignment_override**
- Parameters: `assignment_id` (string), `student_ids` (list[string], nullable), `group_id` (string, nullable), `section_id` (string, nullable), `title` (string, required if student_ids set), `due_at` (string, nullable), `unlock_at` (string, nullable), `lock_at` (string, nullable)
- Behavior: Exactly one of student_ids/group_id/section_id must be provided. Student IDs must each identify a user with an active student enrollment not already targeted by another adhoc override for this assignment. Group_id requires the assignment to be a group assignment (has group_category_id). Section_id must be active and not already targeted. Temporal ordering enforced.
- Returns: AssignmentOverride object
- Errors: `AssignmentNotFound`, `InvalidTarget`, `DuplicateTarget`, `NotGroupAssignment`, `InvalidDateOrder`

**get_assignment_override**
- Parameters: `override_id` (string)
- Returns: AssignmentOverride object
- Errors: `OverrideNotFound`

**update_assignment_override**
- Parameters: `override_id` (string), plus mutable fields
- Behavior: All previously overridden values must be supplied if they are to be retained. Omitting a date removes that override. Target set cannot be changed for group/section overrides.
- Returns: AssignmentOverride object
- Errors: `OverrideNotFound`, `InvalidDateOrder`

**delete_assignment_override**
- Parameters: `override_id` (string)
- Behavior: Deletes the override.
- Errors: `OverrideNotFound`

**list_assignment_overrides**
- Parameters: `assignment_id` (string), `page`, `per_page`
- Returns: List of AssignmentOverride objects

### Submission Tools

**submit_assignment**
- Parameters: `assignment_id` (string), `user_id` (string), `submission_type` (string), `body` (string, nullable), `url` (string, nullable), `file_ids` (list[string], nullable)
- Behavior: Creates/updates a submission. Validates: user is actively enrolled as student in the course, assignment is published and not locked, submission_type is allowed for this assignment, submission is within unlock/lock window. If assignment has online_upload and file_ids, validates files are valid. If past due_at, sets late=true. Increments attempt number on resubmission.
- Returns: Submission object
- Errors: `AssignmentNotFound`, `NotEnrolled`, `AssignmentLocked`, `InvalidSubmissionType`, `AssignmentNotPublished`, `DueDatePassedWithNoAttempts`, `FileNotFound`

**get_submission**
- Parameters: `assignment_id` (string), `user_id` (string), `include` (list[string], optional: `submission_history`, `submission_comments`, `rubric_assessment`)
- Returns: Submission object
- Errors: `SubmissionNotFound`

**list_submissions**
- Parameters: `assignment_id` (string), `page`, `per_page`, `include`
- Returns: List of Submission objects

**grade_submission**
- Parameters: `assignment_id` (string), `user_id` (string), `posted_grade` (string — points/percentage/letter/pass_fail), `excuse` (bool, default false), `late_policy_status` (string, nullable), `seconds_late_override` (int, nullable), `rubric_assessment` (dict, optional)
- Behavior: Grades a submission. posted_grade format depends on assignment grading_type. Points: must be <= points_possible unless extra credit. Percentage: "40%" = 40% of points_possible. Letter grade: requires grading scheme. Pass/fail: only "pass"/"complete" (100%) or "fail"/"incomplete" (0%). Sets workflow_state="graded". If the submission was previously submitted and has a new attempt, sets grade_matches_current_submission=false and returns a warning. Rubric assessment must match rubric criteria.
- Returns: Submission object
- Errors: `SubmissionNotFound`, `InvalidGrade`, `NoGradingScheme`, `PassFailValueError`, `RubricMismatch`

**add_submission_comment**
- Parameters: `assignment_id` (string), `user_id` (string), `comment` (string), `attempt` (int, nullable)
- Behavior: Adds a comment to a submission. If submission is not graded yet, comment is still recorded.
- Returns: SubmissionComment object
- Errors: `SubmissionNotFound`

### Grading Tools

**compute_grades**
- Parameters: `course_id` (string)
- Behavior: Recalculates scores for all active student enrollments. For weighted: `sum(group_score × group_weight) / sum(active_group_weights) × 100`. For unweighted: `(total_earned_points / total_possible_points) × 100`. Applies assignment group drop rules. Updates current_score and current_grade on each enrollment. Returns summary.
- Errors: `CourseNotFound`

**get_grading_period_scores**
- Parameters: `course_id` (string), `user_id` (string), `grading_period_id` (string)
- Behavior: Returns scores scoped to a specific grading period (only assignments whose due_at falls within the period).
- Errors: `GradingPeriodNotFound`

## 7. Complexity Design

### Resource Lifecycles and State Machines

**Course State Machine:**
```
unpublished ──[offer]──→ available ──[conclude]──→ completed
    ↑                       │                        │
    └────[claim]←───────────┘                        │
    (only if no graded submissions exist)            │
                                                     │
unpublished ──[delete]──→ deleted ←──[delete]────────┘
available ──[delete]──→ deleted
completed ──[undelete]──→ available (admin only)
deleted ──[undelete]──→ available (admin only, if recently deleted)
```

**Enrollment State Machine:**
```
invited ──[accept]──→ active ──[conclude]──→ completed
   │                    │                        │
   ├──[reject]──→ rejected                    cannot reactivate
   │                    │
   │              [inactivate]──→ inactive
   │                    │              │
   │              [delete]──→ deleted   └──[reactivate]──→ active
   │
   └──[delete]──→ deleted
```

**Submission State Machine:**
```
unsubmitted ──[submit]──→ submitted ──[grade]──→ graded
                              │                      │
                              ├──[resubmit]──→ submitted (new attempt)
                              │                 (grade_matches=false)
                              │
                              └──[unsubmit]──→ unsubmitted
                                                      
graded ──[resubmit]──→ submitted (new attempt, grade retained until regraded)
submitted ──[mark as pending_review]──→ pending_review
```

### Rules

**R1 — Late Submission Policy Enforcement:** When a student submits after the assignment's due_at, the system automatically marks the submission as late (`late=true`). If the course has a late penalty policy configured, the system deducts a fixed percentage per day late (e.g., 5% per day, max 50%) and records it. The original score and the adjusted score are both stored in the submission.

**R2 — Missing Submission Auto-Grading:** When a teacher computes grades for a course, any assignment with a due_at in the past that has no submission from an enrolled student is automatically assigned a score of 0 and marked as "missing" (`late_policy_status="missing"`). This only applies if the assignment is published and not excused for that student.

**R3 — Assignment Group Drop Rule Enforcement:** When computing grades, if an assignment group has `drop_lowest=2`, the system must have at least 3 scored assignments in that group before any drop occurs. The dropped score is the lowest, considering assignments with a score (ignoring ungraded ones). If `drop_highest=1` is also set, the highest is also dropped. Never-drop assignments are always included. The system first drops highest, then lowest, respecting never_drop.

**R4 — Course Conclude Validation:** A course can only be concluded (moved to "completed") if all active enrollments are first concluded or deleted. Additionally, any assignments with unposted grades must be posted before conclusion.

**R5 — Moderated Grading Workflow:** When moderated grading is enabled on an assignment, provisional graders submit grades but the final grade is not visible to students until the final grader publishes it. The final grader can only publish once at least `grader_count` provisional grades have been submitted. The final grader sees all provisional grades and can select one or set a new grade.

**R6 — Anonymous Grading Identity Reveal:** If anonymous_grading is enabled, grader identities are hidden from students and from other graders. Once the final grade is posted, grader identities are revealed to students after a configurable delay (default: immediately for final graders, after grades are posted for provisional graders).

**R7 — Peer Review Allocation:** When peer_reviews is enabled and automatic_peer_reviews is true, the system assigns each student exactly 2 submissions to review (or as configured). A student cannot be assigned to review their own submission. Reviews are due at the assignment's peer review due date (set via `peer_review[due_at]`). Late peer reviews are tracked separately.

**R8 — Grading Period Isolation:** If a course has grading periods, when computing grades for a specific period, only assignments whose due_at falls within that period's date range are included. If `totals_for_all_grading_periods_option` is false, the course total score only reflects the current grading period's assignments.

**R9 — Course Restriction to Term Dates:** When `restrict_enrollments_to_course_dates` is true on a Course and the current date is before `start_at`, enrollments with state "active" are not allowed — they must remain "invited" until the course starts. When the current date passes `end_at`, all student enrollments automatically transition to "completed".

### Dependencies

**D1 — Enrollment depends on Course state:** A user can only be enrolled in a course with state "available" or "unpublished". If a course is "completed" or "deleted", new enrollments are blocked. Enrolling with `enrollment_state=active` requires the course to be "available".

**D2 — Assignment depends on Course and Group:** A valid Assignment must reference an existing Course and an existing AssignmentGroup within that Course. The AssignmentGroup must belong to the same Course. The user must have Teacher enrollment in the course to create/update assignments.

**D3 — Submission depends on Assignment, User, and Enrollment:** A submission can only be created if: the Assignment exists and is published; the User exists; there is an active (or invited) StudentEnrollment linking that User to the Assignment's Course; and the current time is between unlock_at and lock_at (unless lock_at is null).

**D4 — Assignment Override target validation:** An override targeting `student_ids` must reference users who are actively enrolled as students in the course. No student can belong to more than one adhoc override per assignment. An override targeting `section_id` must reference a section that belongs to the assignment's course. An override targeting `group_id` requires the assignment to have a group_category_id set (indicating it's a group assignment).

**D5 — Grade calculation requires scored submissions:** Computing a student's grade for an assignment group requires at least one submission with a score in that group. The system cannot compute a percentage for a group with zero scored items; such a group is excluded from weighted grade calculations and its weight is redistributed proportionally.

**D6 — Course unpublish restriction:** A course cannot be unpublished (event=claim) if any student has received a graded submission for any assignment in the course. This prevents grades from being hidden after they've been revealed.

**D7 — Assignment group weight total validation:** When course `apply_assignment_group_weights` is true, the sum of all group weights must be between 0 and 100. If the sum is less than 100, the remaining weight is treated as unassigned. If the sum exceeds 100, the system warns but still accepts it (grades are computed proportionally within the defined weights).

### Constraints

**C1 — Name Length Limits:** Course names (1-255), assignment names (1-255), user names (1-100 each for first/last), group names (1-255), section names (1-255). All enforced at creation and update.

**C2 — Submission File Extension Binding:** If an assignment has `submission_types` including "online_upload" and `allowed_extensions` is set (e.g., ["pdf", "docx"]), any submission of type "online_upload" must have file extensions matching the allowed list exactly. Case-insensitive comparison.

**C3 — Assignment Temporal Ordering:** `unlock_at` (if set) < `due_at` (if set) < `lock_at` (if set). All three must be consistent when set. If `lock_at` is set without `due_at`, the assignment becomes inaccessible after lock_at regardless of due date.

**C4 — Override Uniqueness:** No two overrides on the same assignment can target the same section, the same group, or overlapping student_ids. This prevents ambiguity in differentiated assignments.

**C5 — Enrollment Role Limits:** At most one TeacherEnrollment per user per course-section pair. A user can have multiple enrollment types in the same course (e.g., Student and Observer) but only one of each type per course-section.

**C6 — Moderated Grader Count:** The `grader_count` for moderated assignments must be >= 1 and <= (number of active instructors in the course - 1) with a maximum of 10. If there is only 1 active instructor, `grader_count` must be 1 and that instructor must be the final grader.

**C7 — Assignment Points Allocation:** `points_possible` must be >= 0. For pass_fail assignments, scores can only be 0 or points_possible. For letter_grade assignments, the grading scheme must be defined on the account/course.

**C8 — Grading Period Date Non-Overlap:** Grading periods within the same course cannot overlap in date ranges. Each period must be strictly sequential: period A's end_date < period B's start_date.

**C9 — Concurrent Changes on Course:** When a course modification is in progress (e.g., publishing an assignment group update), no other modifications on the same course are permitted until the first completes. This prevents race conditions in grade recalculation.

**C10 — Submission Attempt Cap:** If `allowed_attempts` is set to a positive integer N, the student cannot submit more than N attempts. Once the cap is reached, further submissions are rejected with a `MaxAttemptsReached` error.

## 8. Reference Data

### Grading Schemes (Letter Grade Standard)

| Min % | Max % | Grade | GPA Value |
|-------|-------|-------|-----------|
| 93.0 | 100.0 | A | 4.0 |
| 90.0 | 92.99 | A- | 3.7 |
| 87.0 | 89.99 | B+ | 3.3 |
| 83.0 | 86.99 | B | 3.0 |
| 80.0 | 82.99 | B- | 2.7 |
| 77.0 | 79.99 | C+ | 2.3 |
| 73.0 | 76.99 | C | 2.0 |
| 70.0 | 72.99 | C- | 1.7 |
| 67.0 | 69.99 | D+ | 1.3 |
| 60.0 | 66.99 | D | 1.0 |
| 0.0 | 59.99 | F | 0.0 |

### Sample Academic Terms

| Name | Start | End |
|------|-------|-----|
| Fall 2024 | 2024-09-01 | 2024-12-20 |
| Spring 2025 | 2025-01-15 | 2025-05-10 |
| Summer 2025 | 2025-06-01 | 2025-08-15 |
| Fall 2025 | 2025-09-01 | 2025-12-20 |
| Spring 2026 | 2026-01-14 | 2026-05-09 |

### Submission Type Permutations

| Type | Description | Additional Constraints |
|------|-------------|----------------------|
| online_upload | File upload | Requires allowed_extensions |
| online_text_entry | Rich text entry | Body max 65536 chars |
| online_url | URL submission | Must be http/https |
| media_recording | Audio/video | Requires media comment |
| student_annotation | Annotate a document | Requires annotatable_attachment_id |
| none | No submission | Used for grade-only items |
| on_paper | Physical submission | No online submission |
| discussion_topic | Forum post | Links to a discussion |
| external_tool | LTI tool launch | Requires tool configuration |

### Valid IANA Timezones (Sample)

`America/New_York`, `America/Chicago`, `America/Denver`, `America/Los_Angeles`, `America/Anchorage`, `Pacific/Honolulu`, `America/Phoenix`, `America/Indiana/Indianapolis`, `Europe/London`, `Europe/Paris`, `Asia/Tokyo`, `Australia/Sydney`, `Asia/Shanghai`, `Asia/Kolkata`, `America/Sao_Paulo`, `Africa/Cairo`

### Valid File Extensions (for allowed_extensions)

`pdf`, `doc`, `docx`, `ppt`, `pptx`, `xls`, `xlsx`, `txt`, `rtf`, `csv`, `jpg`, `jpeg`, `png`, `gif`, `bmp`, `svg`, `mp3`, `mp4`, `mov`, `avi`, `zip`, `tar`, `gz`, `html`, `css`, `js`, `py`, `java`, `cpp`, `c`, `h`, `rb`, `php`, `sql`, `md`, `json`, `xml`

## 9. Sources

- **Canvas LMS REST API Documentation (Instructure Developer Portal)** — Primary source for entity definitions, field constraints, and API endpoints for courses, assignments, submissions, enrollments, assignment groups, overrides, and grading. Extracted from https://developerdocs.instructure.com/services/canvas/resources/courses, /assignments, /submissions, /enrollments, /assignment_groups
- **Canvas LMS Community — Assignment Group Weighting Guide** — Provided the exact formula for weighted grade calculation: `(percentage_A × weight_A) + (percentage_B × weight_B) + ... = final_percentage`, plus redistribution rules for groups with no graded items. Extracted from https://community.instructure.com/en/kb/articles/660669
- **Canvas LMS Community — Assignment Group Drop Rules** — Documentation on drop_lowest, drop_highest, and never_drop behavior including the requirement that at least (drop_lowest + drop_highest + 1) scored assignments must exist for the rule to take effect. Extracted from https://community.instructure.com/en/kb/articles/660670
- **Canvas LMS REST API — Enrollments API** — Detailed enrollment state machine: invited → active/rejected, active → completed/inactive/deleted, inactive → active via reactivate. From https://canvas.instructure.com/doc/api/enrollments.html and https://developerdocs.instructure.com/services/canvas/resources/enrollments
- **Canvas LMS — Assignment Groups API** — Definition of GradingRules object, AssignmentGroup object with position, group_weight, rules fields. From https://documentation.instructure.com/doc/api/assignment_groups.html
- **Canvas LMS — Submission Workflow States** — States: unsubmitted, submitted, graded, pending_review; grade_matches_current_submission flag; late policy tracking. From the Submissions API documentation.
- **University of Wisconsin — Student Enrollment Status Definitions** — Clarification that inactive status means previously enrolled but since dropped, vs. completed (course finished). From https://kb.wisconsin.edu/dle/90087