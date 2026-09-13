# Historical Theology Journal Manuscript Desk — Environment Specification

## 1. Direction

**Environment:** an **author-side manuscript submission and peer-review desk** for historical-theology journals — the author's own workspace inside a ScholarOne/Editorial-Manager-style manuscript system, where every journal-side event (editor invitation, submission receipt, decision letter with reviewer reports, revision deadline) arrives as a dated counterparty record.

**Gap filled:** this is the *submission-and-review half* of scholarly publishing — the pre-publication lifecycle (submission → double-blind review → revision → resubmission) — as opposed to the publication/retrieval half (Crossref/OA repositories) and opposed to editor-side triage systems. Existing tool ecosystems expose DOI metadata and journal content; nothing models the author's live dossier: version history, competing-interest disclosures, third-party permissions, and the hard dated windows of a themed issue and a revision round.

## 2. Overview

The environment is a single author's account at a historical-theology journal (modelled on *Church History: Studies in Christianity and Culture*, American Society of Church History / Cambridge — double-blind, Chicago 18th ed., 200-word abstract, 6,000–11,000 preferred / 12,000 hard word limit [churchhistory.org](https://www.churchhistory.org/information-for-contributors)).

Core resources and their relations:

- **author_account** owns exactly one author's **submissions** (the guidance's "this author's own submission record").
- A **submission** belongs to a **journal** and optionally to a **themed_issue** (a call for papers with a hard `submission_deadline`).
- A submission has an ordered chain of **manuscript_versions** (revision 0 = original, .R1, .R2 …), each containing **manuscript_files**; a submission has a list of **contributors**.
- Before submission, a **compliance_item** set and **competing_interest_disclosure** records must be satisfied; **permission_record** rows track third-party copyright clearance.
- Peer review progresses through **review_rounds**; each round produces **reviewer_reports** and culminates in a **decision** (letter, decision name, `revision_deadline`).
- A revision produces a **point_by_point_response** with per-comment items plus a new manuscript_version, which opens the next review round.
- **correspondence_message** rows and **editor_invitation** rows are the inbound counterparty records (invitations, receipts, decision letters, form/permission requests, reminders).

Behavioural model: ScholarOne Manuscripts Web Services (`developer.scholarone.com`, REST, XML default / JSON optional, `_type` query param [ScholarOne Overview](https://developer.scholarone.com/docs/overview-copy)) for submission/version/decision/correspondence semantics, and the OJS 3.3 REST API for submission/files/review-round semantics [OJS REST API 3.3](https://docs.pkp.sfu.ca/dev/api/ojs/3.3), with ICMJE disclosure and COPE publication-ethics rules supplying the policy layer.

---

## 3. Entities

### 3.1 `author_account`
**Purpose:** the signed-in author's own user record; supplies the metadata copied onto every submission and the ORCID that must validate.
*Source: ScholarOne `getPersonInfoBasic` / `getPersonInfoFull` (returns `personId`, `firstName`, `lastName`, `email`, `institution`, `department`, `phone`, ORCID) and `updatePersonProfile` (profile sync); ORCID record model.*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `person_id` | integer | read-only, server-assigned | — | Internal person identifier (ScholarOne example `68629402`). |
| `given_name` | string | 1–100 chars | — | ScholarOne `firstName`. |
| `family_name` | string | 1–100 chars | — | ScholarOne `lastName`. |
| `preferred_public_name` | string | ≤200 chars, nullable | null | Name for publication. |
| `primary_email` | string | RFC 5322 email, unique on site | — | Lookup key for `getPersonInfoBasic`. |
| `institution` | string | ≤255 chars | — | Primary affiliation. |
| `department` | string | ≤255 chars | `""` | ScholarOne `department`. |
| `country` | string | ISO 3166-1 alpha-2, from §6.9 | — | |
| `phone` | string | ≤40 chars | `""` | |
| `orcid` | string | regex `^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$`, nullable | null | e.g. `0000-0002-7069-0989`. |
| `orcid_validated` | boolean | read-only | `false` | ScholarOne `authorORCIDIdValidation`. |
| `roles` | array\<enum\> | values `AUTHOR`, `REVIEWER`, `EDITOR` | `["AUTHOR"]` | ScholarOne `personTypeName` / `userGroupId`. |
| `is_corresponding_default` | boolean | | `true` | Pre-fill for new submissions. |
| `created_date` / `last_modified` | datetime | ISO 8601, read-only | — | |

### 3.2 `journal`
**Purpose:** the counterparty venue record that fixes review model, length limits, style, and default revision window.

| field | type | constraints | default | description |
|---|---|---|---|---|
| `journal_id` | integer | read-only | — | |
| `name` | string | | — | e.g. `Church History: Studies in Christianity and Culture`. |
| `site_short_name` | string | `^[a-z0-9_]{3,30}$` | — | ScholarOne `site_name` (e.g. `web_svcs`, `salesdemoplusa`). |
| `digital_issn` | string | regex `^\d{4}-\d{4}$` | — | ScholarOne `journalDigitalIssn` (doc example `5678-1234`). |
| `publisher` | string | | — | |
| `society` | string | | — | Copyright assignee per the journal's contributor terms. |
| `review_model` | enum | `DOUBLE_BLIND`, `SINGLE_BLIND`, `OPEN` | `DOUBLE_BLIND` | Drives reviewer anonymisation and title-page separation. |
| `word_limit_hard` | integer | 1000–40000 | `12000` | Total words incl. endnotes; over → not considered. |
| `word_limit_preferred_min` | integer | | `6000` | |
| `word_limit_preferred_max` | integer | | `11000` | |
| `abstract_word_limit` | integer | | `200` | Abstract is required. |
| `subheading_count_min` / `subheading_count_max` | integer | | `3` / `7` | Roman-numeral section subheadings. |
| `style_guide` | string | | `Chicago Manual of Style, 18th ed.` | |
| `default_revision_window_days` | integer | 14–365 | `90` | Used when a decision omits an explicit window. |

### 3.3 `themed_issue`
**Purpose:** the call for papers the author is targeting; carries the hard submission deadline. *Source: journal CFPs (e.g. Open Theology open calls) and the ScholarOne submission custom question “Is this manuscript a candidate for a Special Issue?”.*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `issue_id` | integer | read-only | — | |
| `journal_id` | integer | FK | — | |
| `title` | string | ≤300 chars | — | e.g. `Reformation Memory and the Archive`. |
| `theme_description` | string | ≤4000 chars | — | Scope statement. |
| `guest_editor_names` | array\<string\> | ≥1 | `[]` | |
| `guest_editor_emails` | array\<string\> | emails | `[]` | |
| `submission_deadline` | date | ISO 8601 date | — | Hard CFP deadline. |
| `expected_publication_date` | date | ≥ submission_deadline | — | |
| `section_id` | integer | FK to journal sections | — | |
| `accepted_types` | array\<enum\> | subset of §6.1 | — | |
| `word_limit_max` | integer | | journal `word_limit_hard` | |
| `is_open` | boolean | computed: `today <= submission_deadline` | — | Fails `submit_for_peer_review` for that issue when false. |

### 3.4 `submission`
**Purpose:** the manuscript dossier. *Sources: OJS `POST/GET/PUT /submissions` (`stageId`, `status`, `submissionProgress`, `dateSubmitted`, `dateLastActivity`, `contextId`, `currentPublicationId`, `locale`); ScholarOne `getSubmissionInfoFull` (`submissionId`, `documentId`, `documentStatusName`, `abstractText`, `submissionTitle`, `submissionType`, `attributes`, `submissionFlags`, `transferSubId`, `submissionCustomQuestions`).*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `submission_ref` | integer | read-only, internal id | — | |
| `manuscript_number` | string | read-only, `^[A-Z]{2,6}-\d{2}-\d{4}$` | assigned at `submit_for_peer_review` | e.g. `CH-25-0142`; revisions append `.R1`. Mirrors ScholarOne `MN-22-0570-MJ`, `WRK4-25-Jul-0008`. |
| `journal_id` | integer | FK | — | |
| `themed_issue_id` | integer | FK, nullable | null | Non-null ⇒ deadline rules apply. |
| `external_submission_id` | string | nullable | null | From an `editor_invitation` (ScholarOne `externalSubmissionId`, e.g. `ERR-1634-08`). |
| `title` | string | 5–500 chars | — | |
| `abstract` | string | ≤ `journal.abstract_word_limit` words | — | OJS `abstract`. |
| `submission_type` | enum | §6.1 | `RESEARCH_ARTICLE` | ScholarOne `submissionType` (`Original Article`). |
| `section_ids` | array\<integer\> | ≥1, from §6.2 | — | |
| `keyword_attribute_ids` | array\<integer\> | from §6.3 | `[]` | OJS-style controlled vocab / ScholarOne `attributes`. |
| `language` | enum | §6.10 | `en_US` | OJS `locale`. |
| `stage_id` | integer | `1` Submission, `2` Review, `3` Copyediting, `4` Production | `1` | OJS `WORKFLOW_STAGE_*`. |
| `status` | integer | `1` QUEUED, `3` PUBLISHED, `4` DECLINED (OJS constants) | `1` | |
| `status_detail` | enum | §6.7 | `DRAFT` | Fine-grained workflow state. |
| `document_status_id` | integer | read-only | `1` | ScholarOne `documentStatusId` (`3` = Submitted). |
| `document_status_name` | string | read-only | `Draft` | ScholarOne `documentStatusName`. |
| `in_draft_flag` | boolean | | `true` | ScholarOne `inDraftFlag` — true until submitted. |
| `submission_progress` | integer | ≥0 | `1` | OJS semantics: `>0` = incomplete; `0` = ready for editorial consideration. |
| `current_round` | integer | ≥0 | `0` | Increments on each resubmission. |
| `date_started` | datetime | read-only | now | |
| `date_submitted` | datetime | read-only, nullable | null | OJS `dateSubmitted`. |
| `date_last_activity` | datetime | read-only | now | OJS `dateLastActivity`. |
| `revision_deadline` | date | nullable | null | Set from the decision. |
| `funding_statement` | string | ≤2000 chars | `""` | Custom question “Research Funding”. |
| `competing_interest_statement` | string | ≤2000 chars | `""` | Custom question “Do you have any conflict of interest?”. |
| `submission_flags` | array\<string\> | from §6.11 | `[]` | ScholarOne `submissionFlags` (`Special Attention Please;Second Opinion Required`). |
| `transfer_sub_id` | string | UUID, read-only | generated | ScholarOne `transferSubId` (tracking across sites). |
| `article_word_count` | integer | ≥0 | `0` | Counted from the Main Document; validated against limits. |

### 3.5 `manuscript_version`
**Purpose:** the immutable version chain — the guidance's “manuscript version history”. *Source: ScholarOne `getSubmissionVersions` (`documentId`, `revisionNumber`, `addedDate`, `submissionId`, `inDraftFlag`, `submissionStatus.decisionName`, `submissionStatus.documentStatusName`).*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `version_id` | integer | read-only | — | |
| `submission_ref` | integer | FK | — | |
| `document_id` | integer | read-only, unique | — | ScholarOne `documentId` (example `45167893`). |
| `revision_number` | integer | ≥0, immutable | `0` | `0` = original; `.R1` = first revision. |
| `revision_suffix` | string | `^(\.R\d+)?$` | `""` | Appended to `manuscript_number`. |
| `submission_number_latest` | string | | — | ScholarOne `submissionIdLatest`. |
| `submission_number_original` | string | | — | ScholarOne `submissionIdOriginal`. |
| `added_date` | datetime | read-only | now | Documented as **draft creation date, not submission date**. |
| `date_submitted` | datetime | nullable | null | |
| `in_draft_flag` | boolean | | `true` | |
| `is_current` | boolean | exactly one true per submission | `true` | |
| `decision_name` | enum | §6.5, nullable | null | Decision rendered on this version. |
| `document_status_name` | string | §6.7 | `Draft` | |

### 3.6 `manuscript_file`
**Purpose:** an attached file within a version. *Source: OJS `POST/GET/DELETE /submissions/{submissionId}/files` (`fileStage`, `genreId`, `name`, `mimetype`, `uploaderUserId`, `viewable`) and ScholarOne `submissionFiles` (`fileId`, `customerFileName`, `systemFileName`, `fileDesignation`, `docLink`).*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `file_id` | integer | read-only | — | ScholarOne `fileId` (example `1224899037`). |
| `document_id` | integer | FK to `manuscript_version` | — | |
| `file_designation` | enum | §6.4 | `MAIN_DOCUMENT` | ScholarOne `fileDesignation` (`Main Document`). |
| `customer_file_name` | string | ≤255 chars | — | Author-supplied name (e.g. `microbio_sample.pdf`). |
| `system_file_name` | string | read-only | — | ScholarOne `systemFileName` (`49952200_File000000_1224899037.pdf`). |
| `file_stage` | integer | `1` SUBMISSION, `2` REVIEW_REVISION, `3` COPYEDIT, `4` PRODUCTION, `5` PROOF | `1` | OJS `SUBMISSION_FILE_*`. |
| `mimetype` | string | `application/pdf`, `application/vnd.openxmlformats-officedocument.wordprocessingml.document`, `application/rtf`, `image/tiff`, `image/jpeg`, `application/zip`, `text/x-tex` | — | |
| `file_size_bytes` | integer | ≤ 52 428 800 (50 MB) | — | |
| `doc_link` | string | read-only, **time-limited pre-signed URL** | — | ScholarOne `docLink`; if the file is absent from storage only the name is returned (`getReviewFilesFull`). |
| `viewable` | boolean | | `true` | OJS `viewable`. |
| `uploader_person_id` | integer | FK | — | |
| `uploaded_date` | datetime | read-only | now | |

### 3.7 `contributor`
**Purpose:** author metadata carried on the submission (the guidance's “author metadata”). *Source: OJS publication `authors[]` (`givenName`, `familyName`, `affiliation`, `country`, `email`, `orcid`, `seq`, `includeInBrowse`, `preferredPublicName`) and ScholarOne `getAuthorInfoBasic` / `getAuthorInfoFull`.*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `contributor_id` | integer | read-only | — | |
| `document_id` | integer | FK | — | |
| `seq` | integer | ≥1, unique per document | — | OJS `seq` display order. |
| `given_name` / `family_name` | string | 1–100 chars | — | |
| `email` | string | email | — | |
| `affiliation` | string | ≤500 chars | — | OJS `affiliation`. |
| `department` | string | ≤255 chars | `""` | |
| `country` | string | ISO alpha-2, §6.9 | — | |
| `orcid` | string | ORCID regex or null | null | |
| `contribution_role` | enum | `AUTHOR`, `CO_AUTHOR`, `TRANSLATOR`, `VOLUME_EDITOR` | `AUTHOR` | |
| `is_corresponding` | boolean | exactly one true | — | |
| `include_in_browse` | boolean | | `true` | OJS `includeInBrowse`. |
| `has_approved_version` | boolean | must be true for all at submission | `false` | Custom question “Have your co-authors had an opportunity to review the manuscript…?”. |
| `disclosure_id` | integer | FK, nullable | null | Must be non-null for every contributor before submission. |

### 3.8 `competing_interest_disclosure`
**Purpose:** the declared competing-interest record (guidance: “declared competing-interest … details”). *Source: ICMJE Disclosure of Interest form (four disclosure domains: support for the work, commercial associations in the area, intellectual property, editor/board relationships) [icmje.org/disclosure-of-interest](https://www.icmje.org/disclosure-of-interest/); ScholarOne submission custom question “Conflict of Interest”; COI tracking tasks “Forms Tracking – COI” / “Track Conflict Forms”.*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `disclosure_id` | integer | read-only | — | |
| `submission_ref` | integer | FK | — | |
| `contributor_id` | integer | FK | — | One form per contributor. |
| `form_type` | string | fixed | `ICMJE_DISCLOSURE_OF_INTEREST` | |
| `overall_declaration` | enum | `NOTHING_TO_DISCLOSE`, `DISCLOSURES_PROVIDED` | — | |
| `support_for_work` | object | `{has_relationship: bool, entity_name, nature}` | `{false, null, null}` | ICMJE domain 1. |
| `area_interest_relationships` | array\<object\> | `{entity_name, relationship_type §6.12, nature, since_year}` | `[]` | ICMJE domain 2. |
| `intellectual_property` | object | `{patents: PLANNED\|PENDING\|ISSUED\|NONE, royalties: bool, note}` | `{NONE,false,""}` | ICMJE domain 3. |
| `editor_board_relationships` | array\<object\> | `{journal_name, role, person_name}` | `[]` | ICMJE domain 4. |
| `completed_date` | date | | — | |
| `is_complete` | boolean | read-only | `false` | True once `overall_declaration` and all applicable domains are answered. |
| `document_id` | integer | FK | — | The version the disclosure applies to. |

### 3.9 `permission_record`
**Purpose:** third-party copyright clearance tracking (guidance: “permissions details”). *Source: Church History contributor terms — “You must provide the editors with copies of letters of permission from copyright holders… Additional permissions may be required for the use of archival, interview, and privately held materials, as well as lengthy quotations from sources still in copyright. See the Chicago Manual of Style, 18th ed., ¶¶4.70–4.94”; author route via Copyright Clearance Center RightsLink or PLSclear [Taylor & Francis — using third-party material](https://authorservices.taylorandfrancis.com/publishing-your-research/writing-your-paper/using-third-party-material/).*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `permission_id` | integer | read-only | — | |
| `submission_ref` | integer | FK | — | |
| `material_label` | string | ≤100 chars | — | e.g. `Fig. 3`, `Epistle of Ignatius, trans. qu.` |
| `material_type` | enum | §6.13 | — | |
| `source_publication` | string | ≤500 chars | — | Journal/book the material came from. |
| `source_author` / `source_year` | string / integer | nullable | null | |
| `copyright_holder` | string | ≤500 chars | — | Person, archive, publisher, or institution. |
| `clearance_route` | enum | §6.14 | — | |
| `cc_license` | enum | nullable; §6.14 CC values | null | |
| `order_reference` | string | nullable | null | RightsLink/PLSclear order id. |
| `status` | enum | `NOT_REQUIRED`, `REQUESTED`, `GRANTED`, `DENIED`, `EXPIRED` | `REQUESTED` | |
| `date_requested` | date | | — | |
| `date_granted` | date | nullable | null | |
| `evidence_file_id` | integer | FK to `manuscript_file`, nullable | null | Scanned permission letter. |
| `required_by` | enum | `AT_PRODUCTION`, `WITH_REVISION` | `WITH_REVISION` | Camera-ready material + permission letters accompany the revised version. |

### 3.10 `compliance_item`
**Purpose:** the pre-submission/at-production checklist (ScholarOne `getChecklistById`) with its own due dates. *Source: ScholarOne checklist / task model — tasks carry `datetimeDue`, `datetimeStarted`, `datetimeCompleted`, `taskStatus` (`COMPLETED`, `OVERDUE`, `ANYTIME`), e.g. “Forms Tracking – COI” due 2023‑04‑25 for a submission dated 2023‑04‑20; custom questions confirmed sole submission, ethics, co-author approval.*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `item_id` | integer | read-only | — | |
| `submission_ref` | integer | FK | — | |
| `round` | integer | ≥0 | `0` | Production items attach to the accepted version. |
| `question_code` | enum | §6.8 | — | |
| `question_text` | string | ≤500 chars | — | Verbatim-style prompt. |
| `answer_type` | enum | `TYPE_CHECKBOX`, `TYPE_RADIO`, `TYPE_TEXT`, `TYPE_FILE` | `TYPE_CHECKBOX` | ScholarOne `answerType`. |
| `answer_value` | string \| boolean | nullable | null | |
| `status` | enum | `ANYTIME`, `OPEN`, `IN_PROGRESS`, `COMPLETED`, `OVERDUE`, `WAIVED` | `OPEN` | ScholarOne `taskStatus`. |
| `date_due` | datetime | nullable | null | |
| `date_completed` | datetime | nullable | null | |
| `blocks_submission` | boolean | | `true` | Blocks `submit_for_peer_review` when incomplete. |

### 3.11 `correspondence_message`
**Purpose:** the author's inbox of journal-side letters (guidance: “correspondence”, “counterparty records arriving as …”). *Source: ScholarOne `getDecisionCorrespondence` (`decisionFrom`, `decisionTo`, `decisionCc`, `decisionBcc`, `decisionSubject`, `decisionBody`, `decisionSentDate`) and the Notification Services payload (`eventDate`, `messageUUID`, `subscriptionType`).*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `message_id` | integer | read-only | — | |
| `message_uuid` | string | UUID, read-only | generated | ScholarOne `messageUUID`. |
| `thread_ref` | integer | FK to submission, nullable | null | |
| `document_id` | integer | FK, nullable | null | |
| `kind` | enum | §6.6 | — | |
| `direction` | enum | `INBOUND`, `OUTBOUND` | `INBOUND` | Author desk sees inbound letters and their own outbound replies. |
| `from_address` / `to_address` | string | email | — | |
| `cc_addresses` / `bcc_addresses` | array\<string\> | emails | `[]` | |
| `subject` | string | ≤500 chars | — | e.g. `CH: CH-25-0142.R1`. |
| `body_text` | string | ≤20000 chars | — | ScholarOne `decisionBody`. |
| `sent_date` | datetime | read-only | — | |
| `related_round` | integer | nullable | null | |
| `attachment_file_ids` | array\<integer\> | nullable | `[]` | |
| `requires_response` | boolean | | `false` | |
| `response_due_date` | date | nullable | null | |
| `is_read` | boolean | | `false` | |
| `read_date` | datetime | nullable | null | |

### 3.12 `editor_invitation`
**Purpose:** an editor's invitation to contribute to the themed issue — the counterparty record that seeds a submission. *Source: ScholarOne invited-stub-manuscript model (`getStubInfoFull` “retrieves the content of the corresponding invited stub manuscript”; “Invited Author Notification”, “Invited Author Response Notification”, “Invited Author is Auto-Declined Notification”); custom question “Is this manuscript a candidate for a Special Issue?”.*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `invitation_id` | integer | read-only | — | |
| `journal_id` | integer | FK | — | |
| `themed_issue_id` | integer | FK, nullable | null | |
| `invited_by_name` | string | — | — | Editor or guest editor. |
| `invited_by_email` | string | email | — | |
| `invited_title` | string | ≤300 chars | — | Working title suggested by the editor. |
| `invited_article_type` | enum | §6.1 | `RESEARCH_ARTICLE` | |
| `invitation_sent_date` | date | read-only | — | |
| `response_due_date` | date | ≤ `submission_deadline` | — | |
| `status` | enum | `PENDING`, `ACCEPTED`, `DECLINED`, `EXPIRED`, `CONVERTED_TO_SUBMISSION` | `PENDING` | |
| `decline_reason` | string | ≤1000 chars, nullable | null | |
| `stub_manuscript_number` | string | nullable, read-only | null | ScholarOne invited stub. |

### 3.13 `review_round`
**Purpose:** the current peer-review round and its dated reviewer assignments. *Source: OJS submission `reviewRounds[]` (`id`, `round`, `stageId`, `status`, `statusId`) and `reviewAssignments[]` (`dateDue`, `dateResponseDue`, `round`, `reviewRoundId`, `status`, `isCurrentUserAssigned`), with the rule that `reviewAssignments` “should only expose user-identifying information for editors and admins”.*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `review_round_id` | integer | read-only | — | |
| `submission_ref` | integer | FK | — | |
| `round` | integer | ≥1, increments per resubmission | — | |
| `stage_id` | integer | fixed `2` (Review) | `2` | |
| `status` | enum | `AWAITING_REVIEWERS`, `AWAITING_SCORES`, `COMPLETE`, `CANCELLED` | `AWAITING_REVIEWERS` | |
| `date_opened` | date | | — | |
| `date_closed` | date | nullable | null | |
| `review_assignments` | array\<object\> | see below | `[]` | Anonymised for the author. |
| `files_count` | integer | ≥0 | `0` | OJS `files.count`. |

`review_assignments[]` item: `assignment_id` (integer), `reviewer_label` (string, `Reviewer 1`…), `status` (`AWAITING_RESPONSE`, `ACCEPTED`, `DECLINED`, `COMPLETED`, `OVERDUE`), `date_response_due` (date), `date_due` (date), `date_completed` (date, nullable), `recommendation` (enum §6.15, nullable).

### 3.14 `reviewer_report`
**Purpose:** the anonymised report attached to a decision. *Source: ScholarOne `getReviewFilesFull` — “retrieves signed URLs for all files attached to decision letters, author responses, and reviewer reports”; scored answers from `recommendationDecisionCustomQuestions` (e.g. “Importance of work” → `4.0`, “Technical quality of work” → `5.0`).*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `report_id` | integer | read-only | — | |
| `submission_ref` / `review_round_id` | integer | FK | — | |
| `reviewer_label` | string | `^Reviewer \d+$` | — | Anonymised under `DOUBLE_BLIND`. |
| `recommendation` | enum | §6.15 | — | |
| `confidence` | enum | `HIGH`, `MEDIUM`, `LOW` | `MEDIUM` | |
| `comments_to_author` | string | ≤20000 chars | — | Visible to author. |
| `comments_to_editor` | string | nullable; **not returned to authors** | null | Confidential. |
| `scored_answers` | array\<object\> | `{question_name, answer_name, numeric_value}` | `[]` | |
| `attachment_file_id` | integer | nullable | null | |
| `date_completed` | date | | — | |

### 3.15 `decision`
**Purpose:** the decision record carried by a decision letter. *Source: ScholarOne `getDecisionCorrespondence` (`decisionBody`, `decisionFrom`, `decisionTo`, `decisionCc`, `decisionSubject`, `decisionSentDate`, `responseToDecision`, `responseToDecisionFiles`, `documentIdLatest`, `documentIdOriginal`) and `getSubmissionVersions` → `submissionStatus.decisionName`; decision vocabulary from *Church History* (Accept / Reject / Reject with option to revise and resubmit / Conditionally accept) and `setExternalRevisionFlag`, which “locks the ability to rescind a decision upon receiving a notification from the external system that a revision process has started”.*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `decision_id` | integer | read-only | — | |
| `submission_ref` | integer | FK | — | |
| `document_id` | integer | FK to the version decided on | — | |
| `review_round` | integer | ≥1 | — | |
| `decision_name` | enum | §6.5 | — | |
| `letter_body` | string | ≤20000 chars | — | Verbatim letter text. |
| `letter_from_address` / `letter_to_address` | string | email | — | |
| `letter_cc_addresses` | array\<string\> | emails | `[]` | |
| `subject` | string | ≤500 chars | — | Contains journal name + manuscript number. |
| `decision_sent_date` | datetime | read-only | — | |
| `revision_deadline` | date | nullable; required for revision decisions | null | |
| `revision_window_days` | integer | nullable | journal default | |
| `report_ids` | array\<integer\> | ≥1 unless desk reject | `[]` | |
| `is_rescindable` | boolean | read-only | `true` | False once a revision has started. |
| `rescinded` | boolean | | `false` | Editor may rescind for prior-publication breaches. |

### 3.16 `point_by_point_response`
**Purpose:** the author's itemised reply to reviewers, submitted with the revised manuscript. *Source: ScholarOne `responseToDecision` (“Thank you for the review. We have made the necessary revisions…”) and `responseToDecisionFiles` (`customerFileName` “Response Letter.pdf”, pre-signed `docLink`); the revise-and-resubmit convention that each reviewer comment is restated and answered individually.*

| field | type | constraints | default | description |
|---|---|---|---|---|
| `response_id` | integer | read-only | — | |
| `submission_ref` | integer | FK | — | |
| `from_document_id` | integer | FK to the version being revised | — | |
| `to_document_id` | integer | FK, nullable until resubmitted | null | |
| `submitted_date` | date | read-only | — | |
| `summary_of_changes` | string | ≤8000 chars; the revision cover letter | — | |
| `response_file_id` | integer | FK to `manuscript_file` | — | Designation `RESPONSE_TO_REVIEWERS`. |
| `items` | array\<object\> | ≥1; one per reviewer comment | — | See below. |
| `is_complete` | boolean | read-only; true when every report item is addressed | `false` | |

`items[]` item: `item_id` (integer), `reviewer_label` (string), `comment_text` (string), `response_text` (string, ≤5000 chars), `action` (enum `CHANGED`, `PARTIALLY_CHANGED`, `DISAGREE_WITH_RATIONALE`, `NOT_APPLICABLE`), `location_in_revised_manuscript` (string, e.g. `pp. 12–13, para. 2`).

---

## 4. Tools (29)

Every tool below either discovers a valid input/identifier, advances core state, verifies an effect, or is a required recovery path. Parameter notation: `name (type, default)`.

### Account & discovery

**1. `get_author_account`**
*Use case:* read this author's own record (guidance: “author accounts holding this author's own submission record”).
Parameters: none.
Behaviour: returns the authenticated author's `author_account`. *Mirrors ScholarOne `getPersonInfoBasic` / `getPersonInfoFull`, which accept a primary email address or person id and return basic/full person data.*
Returns: `{ author_account }`.
Errors: `401 unauthenticated`.

**2. `update_author_account`**
*Use case:* keep institutional affiliation and ORCID current so they flow onto new submissions.
Parameters: `institution (string, no default)`, `department (string, "")`, `country (string, ISO alpha-2)`, `orcid (string|null, null)`, `preferred_public_name (string|null, null)`, `phone (string, "")`.
Behaviour: patch semantics — omitted fields unchanged; validates ORCID checksum and returns `orcid_validated`. *Mirrors ScholarOne `updatePersonProfile` profile sync.*
Returns: updated `author_account`.
Errors: `400 invalid_orcid_format`, `400 unknown_country`.

**3. `get_journal_configuration`**
*Use case:* discover valid inputs before starting a submission — article types, sections, keyword/classification attributes, designated file types, and the configured checklist questions.
Parameters: `journal_id (integer, required)`, `include (array<enum>, ["sections","attributes","file_designations","checklist_questions"])`.
Behaviour: returns submission groups, sections, attribute/keyword vocabulary, file designations, and the active checklist question set. *Mirrors ScholarOne `getSubmissionConfigurationByJournal` (“submission groups, manuscript pages, statuses, types, detail groups with custom questions and answers, file designation attributes, and submission parameters”), `getAttributeListConfiguration`, `getCustomQuestionListConfiguration`.*
Returns: `{ journal, sections[], article_types[], attributes[], file_designations[], checklist_questions[] }`.
Errors: `404 journal_not_found`.

**4. `list_themed_issues`**
*Use case:* find the themed issue a manuscript can be submitted to and its deadline.
Parameters: `journal_id (integer, required)`, `only_open (boolean, true)`.
Behaviour: lists themed issues, each with `submission_deadline`, `days_remaining`, `is_open`.
Returns: `{ items[], items_max }`.
Errors: `404 journal_not_found`.

### Submission lifecycle

**5. `start_submission`**
*Use case:* “start a submission” — create the draft dossier.
Parameters: `journal_id (integer, required)`, `themed_issue_id (integer|null, null)`, `invitation_id (integer|null, null)`, `submission_type (enum, RESEARCH_ARTICLE)`, `title (string, "")`, `language (enum, en_US)`.
Behaviour: creates a draft (`in_draft_flag=true`, `submission_progress=1`); if `invitation_id` given, links it, copies `external_submission_id` from the invitation, and marks the invitation `CONVERTED_TO_SUBMISSION`; if `themed_issue_id` given and `is_open=false` → error. Instantiates the default compliance item set from `journal_configuration.checklist_questions`. *Mirrors OJS `POST /submissions` (draft, `submissionProgress: 1`) and ScholarOne draft/stub model.*
Returns: `{ submission, compliance_items[] }`.
Errors: `422 themed_issue_closed`, `403 invitation_not_yours`, `409 invitation_already_converted`.

**6. `update_submission_metadata`**
*Use case:* “attach the manuscript file with abstract and author metadata” (metadata half).
Parameters: `submission_ref (integer, required)`, `title (string, null)`, `abstract (string, null)`, `submission_type (enum, null)`, `section_ids (array<integer>, null)`, `keyword_attribute_ids (array<integer>, null)`, `language (enum, null)`, `funding_statement (string, null)`, `article_word_count (integer, null)`, `subheading_count (integer, null)`.
Behaviour: patch semantics; validates abstract word count ≤ `journal.abstract_word_limit`, title length, section/attribute ids against configuration, and `subheading_count` within [3,7]. *Mirrors OJS `PUT /submissions/{submissionId}` (all params optional; omitted params unchanged) and ScholarOne `answers` to submission custom questions.*
Returns: updated `submission` + `validation_warnings[]` (e.g. `word_count_above_preferred`).
Errors: `409 submission_already_submitted`, `422 abstract_too_long`, `422 invalid_section`, `422 invalid_attribute`.

**7. `upload_manuscript_file`**
*Use case:* “attach the manuscript file”.
Parameters: `submission_ref (integer, required)`, `file_designation (enum, MAIN_DOCUMENT)`, `file_name (string, required)`, `content_base64 (string, required)`, `mimetype (string, application/pdf)`, `file_stage (integer, 1)`.
Behaviour: stores the file against the current version's `document_id`, returns a `doc_link` pre-signed URL. Under `DOUBLE_BLIND`, the uploaded `MAIN_DOCUMENT` is scanned for author-name/affiliation strings present in `contributors` and returns a hard-blocking `422 identifying_information_present` unless `file_designation` is `TITLE_PAGE`. *Mirrors OJS `POST /submissions/{submissionId}/files` (multipart, `fileStage`, `genreId`, `name`, `uploaderUserId`) and ScholarOne `submissionFiles` / `docLink`.*
Returns: `{ file }`.
Errors: `413 file_too_large`, `415 unsupported_mimetype`, `422 identifying_information_present`, `409 submission_already_submitted`.

**8. `list_manuscript_files`**
*Use case:* verify what is attached before submitting.
Parameters: `submission_ref (integer, required)`, `file_stages (array<integer>, null)`, `document_id (integer, null)`.
Behaviour: lists files with designations; omits review attachments and discussion files. *Mirrors OJS `GET /submissions/{submissionId}/files` and its documented access rules: authors are restricted to `SUBMISSION_FILE_SUBMISSION`, `SUBMISSION_FILE_REVIEW_REVISION`, `SUBMISSION_FILE_COPYEDIT`, `SUBMISSION_FILE_PROOF`.*
Returns: `{ items[], items_max }`.
Errors: `403 not_assigned`.

**9. `delete_manuscript_file`** *(recovery)*
*Use case:* remove a wrongly uploaded or superseded file.
Parameters: `submission_ref (integer, required)`, `file_id (integer, required)`, `file_stage (integer, required)`.
Behaviour: deletes the file; refuses to delete the designated `MAIN_DOCUMENT` of a version that has already been submitted. `stageId` is required, exactly as documented for OJS file operations.
Returns: `{ deleted: true, file_id }`.
Errors: `404 file_not_found`, `409 cannot_delete_submitted_main_document`.

**10. `set_contributors`**
*Use case:* “author metadata” — the ordered author list with affiliations and ORCIDs.
Parameters: `submission_ref (integer, required)`, `contributors (array<object>, required)` where each item is `{seq, given_name, family_name, email, affiliation, department, country, orcid, contribution_role, is_corresponding, include_in_browse}`.
Behaviour: replaces the ordered list atomically; requires exactly one `is_corresponding=true`; revalidates ORCIDs. Adding a contributor creates a pending `compliance_item` (`COAUTHOR_APPROVAL`) and a pending `disclosure_id` slot for that contributor. *Mirrors OJS publication `authors[]` structure and ScholarOne `getAuthorInfoBasic` / `getAuthorInfoFull`.*
Returns: `{ contributors[] }`.
Errors: `422 multiple_corresponding_authors`, `422 invalid_orcid_format`, `422 duplicate_sequence`, `409 submission_already_submitted`.

**11. `record_competing_interests`**
*Use case:* declare competing interests (guidance: “declared competing-interest … details”).
Parameters: `submission_ref (integer, required)`, `contributor_id (integer, required)`, `overall_declaration (enum, NOTHING_TO_DISCLOSE)`, `support_for_work (object, {has_relationship:false})`, `area_interest_relationships (array, [])`, `intellectual_property (object, {patents:NONE,royalties:false})`, `editor_board_relationships (array, [])`.
Behaviour: upserts one disclosure per contributor; when all contributors have `is_complete=true`, marks `compliance_item(CONFLICT_OF_INTEREST)` and `compliance_item(FORMS_TRACKING_COI)` `COMPLETED`. *Mirrors the ICMJE four-domain disclosure form and ScholarOne's “Conflict of Interest” custom question + “Forms Tracking – COI / Forms Completion – COI” tasks.*
Returns: `{ disclosure, compliance_items[] }`.
Errors: `404 contributor_not_found`, `422 declaration_inconsistent` (disclosures provided but `NOTHING_TO_DISCLOSE` chosen).

**12. `record_permission`**
*Use case:* “permissions details” for third-party figures, archival material and long quotations.
Parameters: `submission_ref (integer, required)`, `material_label (string, required)`, `material_type (enum, required)`, `source_publication (string, required)`, `copyright_holder (string, required)`, `clearance_route (enum, RIGHTSLINK_CCC)`, `cc_license (enum|null, null)`, `order_reference (string|null, null)`, `status (enum, REQUESTED)`, `date_requested (date, today)`, `date_granted (date|null, null)`, `evidence_file_id (integer|null, null)`, `required_by (enum, WITH_REVISION)`.
Behaviour: creates/updates a permission record; `status=GRANTED` requires either `order_reference` or `evidence_file_id`; `clearance_route=CREATIVE_COMMONS` requires `cc_license`. Recomputed into the acceptance gate (all `required_by=WITH_REVISION` permissions must be `GRANTED` or `NOT_REQUIRED` before a revision can be resubmitted).
Returns: `{ permission, blockers[] }`.
Errors: `422 evidence_required_for_granted`, `422 license_required_for_cc_route`.

**13. `get_compliance_checklist`**
*Use case:* verify what must still be done before submission (`2023‑04‑20` submission ⇒ COI tracking due `2023‑04‑25`, the documented pattern).
Parameters: `submission_ref (integer, required)`, `round (integer, 0)`.
Behaviour: returns checklist items with `status`, `date_due`, `date_completed`, and `blocks_submission`; auto-flags `OVERDUE` when `date_due < now` and status is not `COMPLETED`/`WAIVED`.
Returns: `{ items[], all_blockers_resolved: boolean }`.
Errors: `404 submission_not_found`.

**14. `submit_for_peer_review`**
*Use case:* “submit it for peer review” — the state transition that freezes the draft.
Parameters: `submission_ref (integer, required)`.
Behaviour: gates on (a) every `blocks_submission` compliance item `COMPLETED`; (b) a `MAIN_DOCUMENT` file and — under `DOUBLE_BLIND` — a `TITLE_PAGE` file; (c) abstract present and within limit; (d) `article_word_count` within `word_limit_hard`; (e) every contributor with `has_approved_version=true` and a complete disclosure; (f) themed issue still open. On success: `in_draft_flag=false`, `submission_progress=0`, `document_status_name="Submitted"`, `document_status_id=3`, `date_submitted=now`, `manuscript_number` assigned (`CH-{YY}-{NNNN}`), `stage_id=2`, and a `SUBMISSION_RECEIPT` correspondence message is generated. *Mirrors OJS `submissionProgress` semantics (“After submission, it will be set to `0`, indicating it is ready for an editor's consideration”) and the ScholarOne `AUTHOR_SUBMIT_MANUSCRIPT_ORIG` event.*
Returns: `{ submission, receipt_message }`.
Errors: `422 checklist_incomplete` (with `blockers`), `422 missing_main_document`, `422 missing_title_page`, `422 abstract_required`, `422 word_limit_exceeded`, `422 disclosure_incomplete`, `422 themed_issue_closed`, `409 already_submitted`.

**15. `withdraw_submission`** *(recovery)*
*Use case:* author withdraws before a decision.
Parameters: `submission_ref (integer, required)`, `reason (string, required)`.
Behaviour: allowed while `status_detail ∈ {DRAFT, SUBMITTED, UNDER_REVIEW, REVISION_IN_PROGRESS}`; forbidden after acceptance (the author must contact the editor; post-acceptance withdrawal is a matter for the journal's ethics policy). Sets `status_detail=WITHDRAWN`, `status=4`, closes any open `review_round`, and records a `WITHDRAWAL_CONFIRMATION` message.
Returns: `{ submission }`.
Errors: `409 withdrawal_not_permitted_after_acceptance`, `409 already_decided`.

### Tracking & dated inventory

**16. `list_my_submissions`**
*Use case:* the author's own submission record list.
Parameters: `status_detail (array<enum>, null)`, `themed_issue_id (integer, null)`, `is_incomplete (boolean, null)`, `is_overdue (boolean, null)`, `search_phrase (string, null)`, `order_by (enum, date_submitted)`, `order_direction (enum, DESC)`, `count (integer, 20)`, `offset (integer, 0)`.
Behaviour: filters and paginates; `is_overdue` = any reviewer missed a deadline. Max `count` 100. *Mirrors OJS `GET /submissions` query parameters (`status`, `isIncomplete`, `isOverdue`, `assignedTo`, `orderBy` ∈ {`dateSubmitted`,`dateLastActivity`,`lastModified`,`title`}, `orderDirection`, `count` default 20 max 100, `offset`).*
Returns: `{ items[], items_max }`.

**17. `get_submission`**
*Use case:* read the full dossier (abstract includes HTML markup per OJS docs; `submissionProgress > 0` means incomplete).
Parameters: `submission_ref (integer, required)`.
Behaviour: returns submission, contributors, current version pointer, compliance summary, and the current round summary.
Returns: `{ submission, contributors[], current_version, review_round_summary, compliance_summary }`.
Errors: `403 not_assigned` (unpublished submissions only returned to assigned participants, editors and admins), `404 not_found`.

**18. `list_submission_versions`**
*Use case:* manuscript version history.
Parameters: `submission_ref (integer, required)`.
Behaviour: returns the version chain ordered by `revision_number`, each with `document_id`, `revision_suffix`, `added_date`, `date_submitted`, `in_draft_flag`, `decision_name`, `document_status_name`, `is_current`. *Mirrors ScholarOne `getSubmissionVersions` (`/api/s1m/v2/submissions/full/revisions/documentids`), which returns `documentId`, `revisionNumber`, `addedDate`, `submissionId`, `submissionStatus{decisionName, documentStatusId, documentStatusName, inDraftFlag, task}`.*
Returns: `{ items[], items_max }`.
Errors: `404 not_found`.

**19. `get_review_status`**
*Use case:* “the current peer-review round”.
Parameters: `submission_ref (integer, required)`.
Behaviour: returns the active round with anonymised `review_assignments` (`reviewer_label`, `date_response_due`, `date_due`, `status`) and `days_until_due` per assignment. *Mirrors OJS `reviewRounds` / `reviewAssignments`; enforces the documented rule that reviewer-identifying information is exposed only to editors/admins — this environment is the author view, so labels only.*
Returns: `{ review_round, days_until_round_due }`.
Errors: `404 no_review_round`, `403 reviewer_identity_restricted`.

**20. `get_dated_inventory`**
*Use case:* “dated inventory covering the themed issue's submission deadline, the current peer-review round, and the revision window”.
Parameters: `submission_ref (integer|null, null)`, `horizon_days (integer, 180)`.
Behaviour: unions all dated obligations into one sorted list: themed-issue `submission_deadline`; active `review_round` assignment `date_due`/`date_response_due`; `decision.revision_deadline` (revision window open/close); `compliance_item.date_due`; `editor_invitation.response_due_date`; each entry carries `date`, `kind`, `days_remaining` (negative = overdue), `is_overdue`, `blocks`.
Returns: `{ entries[], next_deadline }`.
Errors: none (returns empty `entries` for a submission with no obligations).

### Correspondence & counterparty records

**21. `list_correspondence`**
*Use case:* the inbox of journal-side letters.
Parameters: `kind (array<enum>, null)`, `submission_ref (integer|null, null)`, `requires_response_only (boolean, false)`, `unread_only (boolean, false)`, `sent_after (date|null, null)`, `order_direction (enum, DESC)`, `count (integer, 20)`, `offset (integer, 0)`.
Behaviour: returns message headers (`message_id`, `kind`, `subject`, `from_address`, `sent_date`, `requires_response`, `is_read`, `attachment_count`).
Returns: `{ items[], items_max }`.

**22. `get_correspondence`**
*Use case:* read a letter's full body and see its attachments (which may include reviewer reports).
Parameters: `message_id (integer, required)`, `mark_read (boolean, true)`.
Behaviour: returns `body_text`, addresses (incl. `decisionCc`/`decisionBcc`), attachments as `manuscript_file` stubs, and any linked `decision_id` / `editor_invitation_id`.
Returns: `{ message, attachments[], linked_decision_id, linked_invitation_id }`.
Errors: `404 not_found`.

**23. `get_decision_letter`**
*Use case:* read the decision, its reports, and the revision window.
Parameters: `submission_ref (integer, required)`, `document_id (integer|null, null)`, `include_reports (boolean, true)`.
Behaviour: returns the structured `decision` record (name, sent date, `letter_body`, `letter_from_address`/`letter_to_address`/`letter_cc_addresses`, `subject`, `revision_deadline`, `revision_window_days`, `is_rescindable`) plus, when requested, the reviewer reports. *Mirrors ScholarOne `getDecisionCorrespondence` element set plus `getReviewFilesFull`.*
Returns: `{ decision, reviewer_reports[] }`.
Errors: `404 decision_not_yet_rendered`.

**24. `list_reviewer_reports`**
*Use case:* read the anonymised reports for the active round (usable as the source for building the point-by-point response).
Parameters: `submission_ref (integer, required)`, `review_round (integer|null, null)`.
Behaviour: returns each report's `reviewer_label`, `recommendation`, `confidence`, `comments_to_author`, `scored_answers`, `date_completed` — never `comments_to_editor`.
Returns: `{ items[], items_max }`.
Errors: `403 reports_not_released`.

**25. `respond_to_editor_invitation`**
*Use case:* accept or decline an editor's invitation to the themed issue.
Parameters: `invitation_id (integer, required)`, `response (enum, required)` ∈ {`ACCEPT`, `DECLINE`}, `decline_reason (string|null, null)`.
Behaviour: `ACCEPT` returns a `stub_manuscript_number` and creates a linked draft submission skeleton (equivalent to calling `start_submission` with `invitation_id`); `DECLINE` requires a reason and sets `status=DECLINED`. Expired invitations (`response_due_date < now`) → `status=EXPIRED` on read. *Mirrors ScholarOne “Invited Author Response Notification” / “Invited Author is Auto-Declined Notification” and the invited stub manuscript.*
Returns: `{ invitation, created_submission_ref }`.
Errors: `409 invitation_expired`, `422 decline_reason_required`.

### Revision

**26. `start_revision`**
*Use case:* open the revision window in response to a revision decision.
Parameters: `submission_ref (integer, required)`, `decision_id (integer, required)`, `request_extension_days (integer|null, null)`.
Behaviour: allowed only when `decision_name ∈ {CONDITIONALLY_ACCEPT, MINOR_REVISION, MAJOR_REVISION, REJECT_AND_RESUBMIT}`; creates the next non-current `manuscript_version` (`revision_number = previous + 1`, `in_draft_flag=true`, `revision_suffix=".R{n}"`), sets `status_detail=REVISION_IN_PROGRESS`, `stage_id=2`, `revision_deadline = decision.revision_deadline`, and sets `decision.is_rescindable=false` — the documented lock: “the S1 system [locks] the ability to rescind a decision upon receiving a notification from the external system that a revision process has started”. Refuses if now > `revision_deadline` (a granted extension maybe recorded via `request_extension_days`). *Mirrors that lock plus OJS's guidance to “open a new round of review after an author has uploaded their revisions”.*
Returns: `{ version, revision_deadline, days_remaining }`.
Errors: `409 decision_not_revisable`, `409 revision_window_expired`, `409 revision_already_started`.

**27. `upload_revised_manuscript`**
*Use case:* “upload a revised manuscript”.
Parameters: `submission_ref (integer, required)`, `file_name (string, required)`, `content_base64 (string, required)`, `mimetype (string, application/pdf)`, `replaces_file_id (integer|null, null)`.
Behaviour: writes a `manuscript_file` with `file_stage=2` (`SUBMISSION_FILE_REVIEW_REVISION`) against the open revision's `document_id`; authors are not permitted to upload to that stage until revisions have been requested (documented OJS rule), and are no longer permitted to upload to stage 1 (`SUBMISSION_FILE_SUBMISSION`) once the submission is complete. Records the new `article_word_count`. *Mirrors OJS `POST /submissions/{submissionId}/files`.*
Returns: `{ file, validation_warnings[] }`.
Errors: `409 revision_window_not_open`, `422 word_limit_exceeded`, `422 permissions_outstanding` (blocking permission records still not `GRANTED`).

**28. `submit_point_by_point_response`**
*Use case:* “a point-by-point response to reviewers”.
Parameters: `submission_ref (integer, required)`, `summary_of_changes (string, required)`, `response_file_id (integer, required)`, `items (array<object>, required)` each `{reviewer_label, comment_text, response_text, action, location_in_revised_manuscript}`.
Behaviour: validates that every comment in the referenced round's released `reviewer_report`s has at least one matching item (matched by `reviewer_label` + comment text), and that `action=DISAGREE_WITH_RATIONALE` items carry a non-empty `response_text`. Stores a `point_by_point_response` and attaches the response file under the designated `RESPONSE_TO_REVIEWERS` file designation. *Mirrors ScholarOne `responseToDecision` + `responseToDecisionFiles` (“Response Letter.pdf”, pre-signed `docLink`) and the standard revise-and-resubmit convention.*
Returns: `{ response, unaddressed_comments[] }`.
Errors: `422 unaddressed_reviewer_comment`, `422 rationale_required`, `404 report_not_released`.

**29. `resubmit_revised_manuscript`**
*Use case:* close the revision loop and re-enter review.
Parameters: `submission_ref (integer, required)`.
Behaviour: requires the response object `is_complete`, a revised `MAIN_DOCUMENT` on the open version, and all `required_by=WITH_REVISION` permissions resolved. On success: `in_draft_flag=false`, `submission_progress=0`, `revision_deadline=null`, `is_current` moves to the new version, `current_round += 1`, a fresh `review_round` opens (`status=AWAITING_REVIEWERS`, `date_opened=now`), `status_detail=RESUBMITTED`, and a `SUBMISSION_RECEIPT` message confirms the new revision number. *Mirrors OJS's “open a new round of review after an author has uploaded their revisions” and the revision-number suffix convention (`MN-22-0570-MJ.R2`).*
Returns: `{ submission, new_review_round, revision_number }`.
Errors: `422 response_incomplete`, `422 revised_manuscript_missing`, `422 permissions_outstanding`, `409 revision_window_expired`.

### Representative source operations deliberately excluded

*OJS:* `/users`, `/contexts`, `/issues` (all verbs), `/announcements`, `/emailTemplates`, `/vocabs`, `/stats/*`, `/site`, `/themes`, `/backend` payment settings, `PUT /submissions/{id}/publications/{id}/publish|unpublish` (publishing is a journal-side act, outside the author dossier). *ScholarOne:* `getUADMetadata` (unusual-activity detection is editorial-side), `getExternalDocumentIdsFull`, `getStaffInfoFull`, `getEditorAssignmentsByDate`, `makeEditorAssignment`, `setStandardFlagsList`, `setCustomFlagsList`, `addExternalID`, `addNote`, `Relay API` (reviewer-suggestion relay), `getIDsByDate`, `updatePersonProfile`'s bulk profile-sync variants, and all ScholarOne *Conferences* operations. *Crossref:* `/works` retrieval and the XML deposit endpoint — the environment stops at accepted-for-production and does not register DOIs.

---

## 5. State & Rules

### 5.1 Submission state machine (`submission.status_detail`)
```
DRAFT ──submit_for_peer_review──► SUBMITTED ──► UNDER_REVIEW ──► DECISION_PENDING
  │                                  │                │                │
  │ withdraw                         │ withdraw       │ withdraw       │
  ▼                                  ▼                ▼                ▼
WITHDRAWN ◄──────────────────────────┴────────────────┴────────── (before decision)
                                                                     │
                          ┌──────────────────────────────────────────┤
                          ▼                    ▼                     ▼
                  ACCEPTED*            REVISION_REQUESTED       REJECTED
                  (CONDITIONALLY_       (MINOR/MAJOR/            (IMMEDIATE_REJECT,
                   ACCEPT, ACCEPT)       REJECT_AND_RESUBMIT)     REJECT)
                          │                    │
                          │             start_revision ──► REVISION_IN_PROGRESS
                          │                    │
                          │        upload_revised_manuscript
                          │        submit_point_by_point_response
                          │                    ▼
                          │              RESUBMITTED ──(new round)──► UNDER_REVIEW …
                          ▼
                    PRODUCTION  (copyright transfer, permission letters, camera-ready)
                          ▼
                     PUBLISHED
```
Derived from OJS `stageId`/`status`/`submissionProgress` semantics and ScholarOne `documentStatusName`/`inDraftFlag`.

*ACCENTED RULE:* `ACCEPT` and `CONDITIONALLY_ACCEPT` are distinct: `CONDITIONALLY_ACCEPT` still opens a revision window for “light revisions and the production of a production copy in conformity with all editorial guidelines, and the author's completion of the copyright transfer form”.

### 5.2 Version rules
- `revision_number` is monotonic and immutable; exactly one version has `is_current=true`.
- `manuscript_number` never changes; the display id is `{manuscript_number}{revision_suffix}` (`.R0` implied, `.R1`, `.R2`), matching documented ScholarOne ids such as `MN-22-0570-MJ.R2`.
- `manuscript_version.added_date` is the **draft creation date, not the submission date** — documented explicitly in `getSubmissionVersions`; `date_submitted` is a separate field.
- A `document_id` is unique per version; `documentIdOriginal` and `documentIdLatest` are derivable.

### 5.3 Review-round rules
- Round 1 opens at `submit_for_peer_review`; a new round opens at `resubmit_revised_manuscript` (each author revision triggers a new round — documented OJS guidance).
- `review_assignments[].date_response_due < date_due < round close`.
- `is_overdue` on a submission is true iff any assignment has `status=OVERDUE` (OJS `isOverdue`: “a reviewer has missed a deadline”).
- A decision other than `IMMEDIATE_REJECT` requires ≥1 `reviewer_report` in the round.
- Author view never exposes reviewer identity: `reviewer_label` only (OJS: “`reviewAssignments` should only expose user-identifying information for editors and admins”). Reviewer `comments_to_editor` are never returned.

### 5.4 Temporal rules
- **Themed-issue deadline:** `submit_for_peer_review` fails with `422 themed_issue_closed` when `now > themed_issue.submission_deadline`. `get_dated_inventory` surfaces it with `days_remaining`.
- **Revision window:** opened by `start_revision` from `decision.revision_deadline` (or `decision_sent_date + revision_window_days`, defaulting to `journal.default_revision_window_days`). All revision writes (`upload_revised_manuscript`, `submit_point_by_point_response`, `resubmit_revised_manuscript`) fail with `409 revision_window_expired` after the deadline. Typical windows (reference data §6.16): minor 30 days, major 90, reject-and-resubmit 180, conditionally-accept 21.
- **Compliance deadlines:** checklist items carry `date_due`; the ScholarOne pattern is submission `2023-04-20` → form items due `2023-04-25`. `status=OVERDUE` is computed, and overdue blocking items prevent `submit_for_peer_review`.
- **Reviewer deadlines:** author-visible as anonymised assignment dates; author cannot change them — only read `days_until_due`.
- **Invitation expiry:** `editor_invitation.status=EXPIRED` when `now > response_due_date`, matching the auto-decline notification.
- No back-dating: any supplied date earlier than `date_started` is rejected with `422 date_in_past`.

### 5.5 Cross-entity rules
1. **Submission gate** (`submit_for_peer_review`) requires: all blocking compliance items `COMPLETED`; `MAIN_DOCUMENT` present; `TITLE_PAGE` present under `DOUBLE_BLIND`; abstract present and ≤ limit; `article_word_count ≤ word_limit_hard`; every contributor has `has_approved_version=true` and a complete disclosure.
2. **Anonymity rule:** the `MAIN_DOCUMENT` must not contain contributor names/affiliations; a separate `TITLE_PAGE` carries them. Enforced at upload time.
3. **Permissions rule:** any `permission_record` with `required_by=WITH_REVISION` must reach `GRANTED` or `NOT_REQUIRED` before a revision can be resubmitted; `AT_PRODUCTION` records must be resolved before the accepted version leaves production.
4. **Response completeness:** `submit_point_by_point_response` must cover every comment in the round's released reports.
5. **Decision rescission:** once `start_revision` runs, `decision.is_rescindable=false`. The journal may still rescind acceptance if the manuscript was published or under consideration elsewhere, circulated publicly, or committed to a book prior to publication.
6. **Sole-submission confirmation:** the corresponding author must confirm the manuscript is not published elsewhere (in any language), not under consideration elsewhere, not circulated in a public electronic forum, and not scheduled to appear in a book prior to publication.
7. **Copyright:** on (conditional) acceptance, copyright is assigned to the society, and a `COPYRIGHT_TRANSFER` checklist item appears with its own due date.
8. **One live dossier per author identity:** `author_account.person_id` is the only writer of its submissions (`403 not_assigned` for anything else).

---

## 6. Reference Data

Ship these as seeded lookup tables. Each entry traces to the cited source.

### 6.1 Article types (`submission_types`) — 16 entries
`RESEARCH_ARTICLE` (Research Article) · `REVIEW_ESSAY` · `BOOK_REVIEW` · `BOOK_REVIEW_ESSAY` · `FORUM_CONTRIBUTION` · `SPECIAL_ISSUE_INTRODUCTION` · `RESEARCH_NOTE` · `ROUNDTABLE_RESPONSE` · `HISTORIOGRAPHICAL_ESSAY` · `METHODOLOGICAL_ESSAY` · `PRIMARY_SOURCE_TRANSLATION` · `DIGITAL_HUMANITIES_REPORT` · `DISSERTATION_ABSTRACT` · `MEMORIAL_NOTE` · `EDITORIAL` · `ERRATUM`
*Grounding:* ScholarOne `submissionType` example `Original Article` and the branch task “Branch on Manuscript Type”; the *Church History* notice distinguishing articles from book reviews; review-essay / roundtable conventions in historical-theology journals.

### 6.2 Journal sections (`sections`) — 14 entries
`Articles` · `Review Essays` · `Book Reviews` · `Forum` · `Notes and Documents` · `Church History in Global Perspective` · `From the Archives` · `Digital Humanities` · `Special Issue: Reformation Memory and the Archive` · `Special Issue: Christianity and Empire` · `Special Issue: Liturgy and Material Culture` · `Special Issue: Global Pentecostalisms` · `Roundtable` · `Memorials`
*Grounding:* OJS `sectionId`/`sectionIds` on submissions and publications; themed-issue CFPs in the domain (e.g. Open Theology open calls).

### 6.3 Keyword / classification attributes (`attributes`) — 18 entries
`Patristics (30–600)` · `Late Antiquity` · `Byzantine Christianity` · `Medieval Latin West` · `Medieval Greek East` · `Reformation — Lutheran` · `Reformation — Reformed` · `Radical Reformation / Anabaptism` · `Catholic Reform and Counter-Reformation` · `Early Modern Missions` · `American Religious History` · `Modern European Theology` · `Global Christianity` · `Pentecostal and Charismatic Studies` · `Ecumenical Movement` · `Liturgical Studies` · `History of Biblical Interpretation` · `Gender, Race and Christian Practice`
*Grounding:* ScholarOne `attributes` with `attributeTypeName` ∈ {`Keywords`, `Classification`}; the journal's stated scope (“all areas of the history of Christianity, including its non-Western expressions”).

### 6.4 File designations (`file_designations`) — 15 entries
`MAIN_DOCUMENT` (Main Document) · `TITLE_PAGE` · `ABSTRACT` · `FIGURE` · `TABLE` · `ILLUSTRATION` · `MAP` · `SUPPLEMENTARY_MATERIAL` · `RESPONSE_TO_REVIEWERS` · `PRODUCTION_COPY` · `LATEX_SOURCE` · `DATA_APPENDIX` · `PERMISSION_LETTER` · `CURRICULUM_VITAE` · `COPYRIGHT_TRANSFER_FORM`
*Grounding:* ScholarOne `fileDesignation` example `Main Document`; *Church History* requirement that “images and/or figures should not be embedded in your submitted manuscript; instead you should send them as separate files”; permission letters supplied with the revised version; camera-ready material at revision.

### 6.5 Decision names (`decision_names`) — 10 entries
`ACCEPT` · `CONDITIONALLY_ACCEPT` · `MINOR_REVISION` · `MAJOR_REVISION` · `REJECT_AND_RESUBMIT` · `REJECT_WITH_RESUBMISSION_OPTION` · `IMMEDIATE_REJECT` (desk reject) · `REJECT` · `TRANSFER_TO_ANOTHER_JOURNAL` · `WITHDRAWN_BY_AUTHOR`
*Grounding:* *Church History*'s four outcomes (Accept / Reject / Reject with option to revise and resubmit / Conditionally accept); ScholarOne `decisionName` example `Immediate Reject`; ScholarOne manuscript-transfer notification.

### 6.6 Correspondence kinds (`correspondence_kinds`) — 16 entries
`EDITOR_INVITATION` · `SUBMISSION_RECEIPT` · `ACKNOWLEDGEMENT_OF_RECEIPT` · `REVIEWER_INVITATION_COPY` · `DECISION_LETTER` · `REVIEWER_REPORT` · `REVISION_DEADLINE_NOTICE` · `REVISION_REMINDER` · `COMPETING_INTEREST_FORM_REQUEST` · `COPYRIGHT_FORM_REQUEST` · `PERMISSION_REQUEST` · `ETHICS_QUERY` · `PRODUCTION_QUERY` · `PROOF_NOTIFICATION` · `WITHDRAWAL_CONFIRMATION` · `EXTENSION_DECISION`
*Grounding:* ScholarOne “Decision Notifications”, “Task Status Notifications”, “System Event Notifications”, “Manuscript Submission Notification”, “Invited Author Notification”, “Invited Reviewer Notification”.

### 6.7 Workflow status names (`document_status_names`) — 18 entries
`Draft` · `Submitted` · `Forward to Admin` · `Admin Checklist` · `Assign Associate Editor` · `Select Reviewers` · `Invite Reviewers` · `Assign Reviewers` · `Awaiting Reviewer Scores` · `Required Reviews Complete` · `Make Recommendation` · `Make Decision` · `Revision Requested` · `Revision in Progress` · `Resubmitted` · `Production` · `Published` · `Withdrawn`
*Grounding:* ScholarOne task/`documentStatusName` vocabulary verbatim from the `getSubmissionInfoFull` sample (`Forward to Admin`, `Forward to EIC`, `Admin Checklist`, `Select Reviewers`, `Invite Reviewers`, `Assign Reviewers`, `Awaiting Reviewer Scores`, `Make Recommendation`, `Make Decision`, `Submitted`) and `getSubmissionVersions` (`Submitted`).

### 6.8 Compliance question codes (`compliance_questions`) — 12 entries
`CONFIRM_SOLE_SUBMISSION` — “Confirm that the manuscript has been submitted solely to this journal and is not published, in press, or submitted elsewhere.” · `CONFIRM_ETHICS` — “Confirm that all the research meets the ethical guidelines, including adherence to the legal requirements of the study country.” · `CONFLICT_OF_INTEREST` — “Do you have any conflict of interest?” · `RESEARCH_FUNDING` — “Is this article based on research that was funded entirely or partially by an outside source?” · `SPECIAL_ISSUE` — “Is this manuscript a candidate for a Special Issue?” · `COAUTHOR_APPROVAL` — “Have your co-authors had an opportunity to review the manuscript, and do they approve the version of the manuscript you are submitting?” · `COVER_IMAGES` — “Are any of the included images potential journal covers?” · `PRODUCTION_CHARGES` — “Do you want to pay for any production charges that you incur?” · `COPYRIGHT_TRANSFER` · `PERMISSION_LETTERS` · `ELIGIBLE_FOR_FEATURE` · `STYLE_COMPLIANCE_CHICAGO_18`
*Grounding:* verbatim question texts from the ScholarOne `getSubmissionInfoFull` sample response (`submissionCustomQuestions`), plus the *Church History* copyright-transfer and permission-letter requirements.

### 6.9 Countries (ISO 3166-1 alpha-2, subset) — 20 entries
`US`, `GB`, `CA`, `DE`, `FR`, `NL`, `BE`, `IT`, `ES`, `IE`, `CH`, `AT`, `SE`, `NO`, `DK`, `FI`, `PL`, `AU`, `NZ`, `ZA` (plus `BR`, `KE`, `NG`, `IN`, `KR`, `CN` as needed). *Grounding:* OJS author `country` field; ScholarOne `preferredPerson` country data.

### 6.10 Locales (`locales`) — 6 entries
`en_US` (locale_id `1`, United States English) · `en_GB` · `fr_CA` (locale_id `3`, French) · `zh_CN` (locale_id `2`, Simplified Chinese, Pinyin ordering) · `de_DE` · `nl_NL`
*Grounding:* OJS `locale`; ScholarOne `locale_id` enumerated as `1` US English, `2` Simplified Chinese (Pinyin ordering), `3` French.

### 6.11 Submission flags (`submission_flags`) — 10 entries
`Special Attention Please` · `Second Opinion Required` · `Ethics Review Needed` · `Permissions Pending` · `Word Limit Warning` · `Style Check Required` · `Themed Issue Candidate` · `Invited Submission` · `Transfer Candidate` · `Double Submission Query`
*Grounding:* ScholarOne `submissionFlags` example `Special Attention Please;Second Opinion Required`; `setStandardFlagsList` / `setCustomFlagsList`.

### 6.12 Competing-interest relationship types (`coi_relationship_types`) — 14 entries
`Nothing to disclose` · `Grant / research support` · `Consulting fee` · `Employment` · `Royalties` · `Stock or stock options` · `Honoraria for lectures` · `Travel/accommodation reimbursement` · `Patents — planned` · `Patents — pending` · `Patents — issued` · `Board membership` · `Editorial role at another journal` · `Expert testimony`
*Grounding:* the ICMJE Disclosure of Interest form's four domains (support for the work; commercial associations in the area; intellectual property; relationships with editors/boards) [icmje.org/disclosure-of-interest](https://www.icmje.org/disclosure-of-interest/); BMJ's instruction to complete the ICMJE COI form.

### 6.13 Third-party material types (`material_types`) — 12 entries
`FIGURE` · `TABLE` · `MAP` · `ILLUSTRATION` · `PHOTOGRAPH` · `LENGTHY_QUOTATION` · `ARCHIVAL_MATERIAL` · `MANUSCRIPT_REPRODUCTION` · `INTERVIEW_TRANSCRIPT` · `PRIVATELY_HELD_MATERIAL` · `LITURGICAL_TEXT` · `SCREENSHOT`
*Grounding:* *Church History*: figures/maps/tables; “copies of letters of permission from copyright holders or from the individual or institutional owners of uncopyrighted illustrations”; “additional permissions … for the use of archival, interview, and privately held materials, as well as lengthy quotations from sources still in copyright”; Chicago Manual of Style 18th ed. ¶¶4.70–4.94.

### 6.14 Clearance routes and licences (`clearance_routes`, `cc_licenses`) — 9 + 7 entries
Routes: `RIGHTSLINK_CCC` · `PLSCLEAR` · `PUBLISHER_DIRECT` · `SOCIETY_ARCHIVE` · `CREATIVE_COMMONS` · `PUBLIC_DOMAIN` · `AUTHOR_OWN` · `INSTITUTIONAL_LICENCE` · `ORPHAN_WORK_STATEMENT`
Licences: `CC-BY-4.0` · `CC-BY-NC-4.0` · `CC-BY-ND-4.0` · `CC-BY-SA-4.0` · `CC0-1.0` · `PUBLIC-DOMAIN-MARK` · `CUSTOM-WRITTEN-LICENCE`
*Grounding:* Taylor & Francis guidance — “use the Copyright Clearance Center's RightsLink® for journal content and PLSclear for book”; Springer Nature's equivalent RightsLink route.

### 6.15 Reviewer recommendation options (`review_recommendations`) — 9 entries
`ACCEPT_AS_IS` · `ACCEPT_WITH_MINOR_REVISIONS` · `MAJOR_REVISION` · `REJECT_AND_RESUBMIT` · `REJECT` · `UNABLE_TO_REVIEW` · `REVIEW_WITH_CONFIDENCE_HIGH` · `REVIEW_WITH_CONFIDENCE_MEDIUM` · `REVIEW_WITH_CONFIDENCE_LOW`
*Grounding:* ScholarOne recommendation custom questions and numeric scoring (`Importance of work` → `4.0`, `Technical quality of work` → `5.0`, scale item text “check one, place specific comments below”); OJS “Resubmit for Review” option for a new round.

### 6.16 Revision windows (`revision_windows`) — 5 entries
`CONDITIONALLY_ACCEPT`: 21 days · `MINOR_REVISION`: 30 days · `MAJOR_REVISION`: 90 days · `REJECT_AND_RESUBMIT`: 180 days · `DEFAULT`: 90 days
*Grounding:* ScholarOne `setExternalRevisionFlag` revision-process concept; typical journal revision windows; `journal.default_revision_window_days`.

### 6.17 Journals in the domain (`journals`) — 16 entries
*Church History: Studies in Christianity and Culture* (American Society of Church History / Cambridge) · *The Journal of Ecclesiastical History* (Cambridge) · *Harvard Theological Review* (Harvard Divinity School / Cambridge) · *Modern Theology* (Wiley) · *The Catholic Historical Review* (Catholic University of America Press) · *Theological Studies* (Sage) · *Journal of Early Christian Studies* (Johns Hopkins University Press) · *Church History and Religious Culture* (Brill) · *Zeitschrift für Kirchengeschichte* · *Revue d'histoire ecclésiastique* · *Anglican and Episcopal History* · *Journal of Global Christianity* · *Studies in Church History* (Ecclesiastical History Society / Cambridge) · *Reformation & Renaissance Review* (Taylor & Francis) · *Methodist History* · *Journal of Moravian History*
*Grounding:* domain journal listings and call-for-papers pages (e.g. ecclesiasticalhistorysociety.com; Open Theology calls for papers).

### 6.18 Research funders (`funders`) — 18 entries
*National Endowment for the Humanities* · *American Council of Learned Societies* · *John Simon Guggenheim Memorial Foundation* · *Fulbright Program* · *John Templeton Foundation* · *Lilly Endowment* · *The Andrew W. Mellon Foundation* · *Social Science Research Council* · *American Academy of Religion (Research Grant)* · *British Academy* · *The Leverhulme Trust* · *Deutsche Forschungsgemeinschaft (DFG)* · *European Research Council* · *Louisville Institute* · *Henry Luce Foundation* · *Institut für Europäische Geschichte (Mainz)* · *Herzog August Bibliothek (Wolfenbüttel) fellowship* · *Folger Shakespeare Library fellowship*
*Grounding:* *Church History*'s `RESEARCH_FUNDING` question (“funded entirely or partially by an outside source”); Crossref's Open Funder Registry is the canonical funder authority for this list.

---

## 7. Response Examples

### 7.1 Submission receipt (counterparty record) — the counterparty shape
ScholarOne **Manuscript Submission Notification**, delivered when an author submits; this is the contract the environment's submission-receipt message must reproduce. Payload sample verbatim from [ScholarOne — Manuscript Submission Notification](https://developer.scholarone.com/docs/manuscript-submission-notification.md):

```json
{
    "externalSubmissionId": "Unable to Display Letter Tag (##DOCUMENT_ID_EXTERNAL##)",
    "submissionTitle": "Cultural navigation through the hemispheric situation",
    "submissionId": "WRK4-25-Jul-0008",
    "documentId": "50925175",
    "documentStatusName": "Submitted",
    "systemEventName": "AUTHOR_SUBMIT_MANUSCRIPT_ORIG",
    "transferSubId": "5ed86a14-5326-487e-84ac-15bb7fbc12a81",
    "notificationServiceVersion": "V3",
    "siteName": "salesdemoplus",
    "journalName": "Sales Demo Plus",
    "subscriptionId": "1559937",
    "subscriptionName": "",
    "subscriptionType": "SYSTEM_EVENT",
    "eventDate": "2025-07-08T09:58:46Z",
    "messageUUID": "7c89a5d4-9fde-407e-80b8-0f25b7210a1d"
}
```
Documented element semantics: `externalSubmissionId` = “Identifier assigned to the manuscript by an external system (e.g., via ingestion)”; `submissionId` = “a unique, case-sensitive identifier assigned to each submitted manuscript”; `transferSubId` = “a unique identifier assigned to each submission, enabling tracking even when the submission is transferred across ScholarOne sites.”

**Environment mapping:** `submit_for_peer_review` returns
```json
{
  "submission": { "manuscript_number": "CH-25-0142", "document_status_name": "Submitted", "document_status_id": 3,
                  "in_draft_flag": false, "submission_progress": 0, "status_detail": "SUBMITTED",
                  "date_submitted": "2026-04-20T04:13:22Z", "transfer_sub_id": "5ed86a14-5326-487e-84ac-15bb7fbc12a81" },
  "receipt_message": { "message_id": 4021, "kind": "SUBMISSION_RECEIPT",
                       "subject": "CH: CH-25-0142", "from_address": "chhistadm@unc.edu",
                       "to_address": "author@example.edu", "sent_date": "2026-04-20T04:14:00Z",
                       "requires_response": false, "reply_by": null }
}
```

### 7.2 Full submission metadata (verbatim scholarone shape, trimmed)
`getSubmissionInfoFull` XML response. Verbatim excerpt (full element set documented; large blocks elided with `…`):

```xml
<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Response>
    <status>SUCCESS</status>
    <callId>e98bd355-a6d8-4481-bb6f-07787b653352</callId>
    <result xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:type="submissionFull">
        <abstractText>Droplet microfluidics has rapidly emerged as one of the key technologies …</abstractText>
        <archiveStatus>NORMAL</archiveStatus>
        <archiveStatusId>0</archiveStatusId>
        <attributes>
            <attribute>
                <attributeId>146731217</attributeId>
                <attributeName>microbiology</attributeName>
                <attributeTypeId>12317</attributeTypeId>
                <attributeTypeName>Keywords</attributeTypeName>
            </attribute>
            …
        </attributes>
        <authorFullName>Ham, Miss Soyoung</authorFullName>
        <authorORCIDId>0000-0002-7069-0989</authorORCIDId>
        <authorORCIDIdValidation>true</authorORCIDIdValidation>
        <authorPersonId>68629402</authorPersonId>
        <documentId>49952200</documentId>
        <documentIdLatest>49952200</documentIdLatest>
        <documentIdOriginal>49952200</documentIdOriginal>
        <inputIndex>0</inputIndex>
        <journalDigitalIssn>5678-1234</journalDigitalIssn>
        <journalName>Sales Demo Plus</journalName>
        <revisionNumber>0</revisionNumber>
        <submissionCustomQuestions>
            <answerType>TYPE_RADIO</answerType>
            <customQuestionId>162451</customQuestionId>
            <questionName>Special Issue</questionName>
            <questionStatus>ACTIVE</questionStatus>
            <questionText>Is this manuscript a candidate for a Special Issue?</questionText>
            <submissionCustomAnswer>
                <abbreviatedResponse></abbreviatedResponse>
                <answerId>429078</answerId>
                <answerName>No</answerName>
                <answerStatus>ACTIVE</answerStatus>
                <answerText>No</answerText>
            </submissionCustomAnswer>
        </submissionCustomQuestions>
        <submissionDate>2023-04-20T04:13:22Z</submissionDate>
        <submissionDateOriginal>2023-04-20T04:13:22Z</submissionDateOriginal>
        <submissionFiles>
            <customerFileName>S1M_microbio_sample.pdf</customerFileName>
            <docLink>https://clarivate-scholarone-prod-us-west-2-s1m-files.s3.us-west-2.amazonaws.com/docfiles/…?X-Amz-Signature=d3322463…</docLink>
            <fileDesignation>Main Document</fileDesignation>
            <fileId>1224899037</fileId>
            <systemFileName>49952200_File000000_1224899037.pdf</systemFileName>
        </submissionFiles>
        <submissionFlags>Special Attention Please;Second Opinion Required</submissionFlags>
        <submissionId>WRK4-23-Apr-0005</submissionId>
        <submissionIdLatest>WRK4-23-Apr-0005</submissionIdLatest>
        <submissionIdOriginal>WRK4-23-Apr-0005</submissionIdOriginal>
        <submissionStatus>
            <documentStatusId>3</documentStatusId>
            <documentStatusName>Submitted</documentStatusName>
            <inDraftFlag>false</inDraftFlag>
            <task>
                <datetimeCompleted>2023-04-20T05:15:01Z</datetimeCompleted>
                <datetimeDue>2023-05-20T05:13:22Z</datetimeDue>
                <datetimeStarted>2023-04-20T05:13:22Z</datetimeStarted>
                <taskId>434153959</taskId>
                <taskName>Admin Checklist</taskName>
                <taskStatus>COMPLETED</taskStatus>
                <taskStatusName>Complete Checklist</taskStatusName>
            </task>
            <task>
                <datetimeDue>2023-04-25T05:13:23Z</datetimeDue>
                <datetimeStarted>2023-04-20T05:13:23Z</datetimeStarted>
                <taskId>434153962</taskId>
                <taskName>Forms Tracking - COI</taskName>
                <taskStatus>OVERDUE</taskStatus>
                <taskStatusName>Track Conflict Forms</taskStatusName>
            </task>
        </submissionStatus>
        <submissionTitle>Droplet microfluidics for microbiology: techniques, applications and challenges</submissionTitle>
        <submissionType>Original Article</submissionType>
        <systemTransmittalDate>2023-04-20 00:13:22.471</systemTransmittalDate>
        <transferSubId>52722ec0-de1d-4f56-ac3f-3311ae18251c1</transferSubId>
        <transmissionDate>2023-04-20T04:13:22Z</transmissionDate>
    </result>
</Response>
```
Note the *relative date arithmetic the compliance engine must reproduce*: submission at `2023-04-20T05:13:22Z` ⇒ COI/packaging form items due `2023-04-25T05:13:23Z` (5 days), and a task left `OVERDUE` because `datetimeDue < now` with no `datetimeCompleted`. Source: [getSubmissionInfoFull sample API call](https://developer.scholarone.com/docs/getsubmissioninfofull-sample-api-call-copy.md).

### 7.3 Version history (documented element set)
`getSubmissionVersions` — `GET /api/s1m/v2/submissions/full/revisions/documentids?site_name=web_svcs&ids='88026'&_type=json`. Response elements and documented example values ([getSubmissionVersions](https://developer.scholarone.com/docs/get-submission-versions-copy.md) → actual doc path `/docs/getsubmissionversions-copy.md`):

| element | type | documented example |
|---|---|---|
| `status` | String | `SUCCESS` (one of `SUCCESS`, `FAILURE`, `MAINTENANCE`) |
| `callId` | String | `63631fe1-7378-4cc1-ab18-87c06c2eff58` |
| `profileCallId` | String | `111111` |
| `addedDate` | dateTime | `2022-02-16 12:29:11.822` — “the date when the document version was initially created … the draft creation date, not the submission date” |
| `documentId` | Integer | `45167893` |
| `inputIndex` | String | `MN-22-0570-MJ.R2` |
| `revisionNumber` | Integer | `0` |
| `submissionId` | String | `MN-22-0570-MJ` |
| `submissionStatus.decisionName` | String | `Immediate Reject` |
| `submissionStatus.documentStatusId` | Integer | `3` |
| `submissionStatus.documentStatusName` | String | `Submitted` |
| `submissionStatus.inDraftFlag` | Boolean | `false` |
| `submissionStatus.task` | Complex | child elements `datetimeCompleted`, `datetimeDue`, `datetimeStarted`, `taskId`, `taskName`, `taskStatus`, `taskStatusName` |

**Environment mapping for `list_submission_versions`:**
```json
{
  "status": "SUCCESS",
  "items": [
    { "version_id": 1, "document_id": 45167893, "revision_number": 0, "revision_suffix": "",
      "manuscript_number": "CH-25-0142", "added_date": "2026-03-02T12:29:11Z",
      "date_submitted": "2026-04-20T04:13:22Z", "in_draft_flag": false, "is_current": false,
      "decision_name": "MAJOR_REVISION", "document_status_name": "Required Reviews Complete" },
    { "version_id": 2, "document_id": 49952200, "revision_number": 1, "revision_suffix": ".R1",
      "manuscript_number": "CH-25-0142", "added_date": "2026-05-04T09:02:00Z",
      "date_submitted": "2026-06-30T18:41:05Z", "in_draft_flag": false, "is_current": true,
      "decision_name": null, "document_status_name": "Awaiting Reviewer Scores" }
  ],
  "items_max": 2
}
```

### 7.4 Decision letter with reviewer reports (documented element set)
`getDecisionCorrespondence` — `GET /api/s1m/v5/submissions/full/decisioncorrespondence/documentids?site_name=web_svcs&ids='88026'&_type=json`. Documented elements and example values ([getDecisionCorrespondence](https://developer.scholarone.com/docs/getdecisioncorrespondence-copy.md)):

| element | type | documented example / semantics |
|---|---|---|
| `decisionBody` | String | `1-Jan-2024\n\nThank you for your submission.\n\nBest regards,\n\nDr. Jane Doe\nEditor-in-Chief, Journal of Example Studies` |
| `decisionCc` | String | `soyer@test.edu` |
| `decisionBcc` | String | `test@testovic.com` |
| `decisionFrom` | String | `grammaticus@terra.com` |
| `decisionSentDate` | dateTime | `2023-08-17 19:43:06.846` |
| `decisionSubject` | String | `ES: ES-22-0573-MJ.R2` — “usually includes the journal name, manuscript ID, and a brief description of the decision” |
| `decisionTo` | String | `art.vandalay@test.com` |
| `documentId` | Integer | `49952200` |
| `documentIdLatest` | Integer | `49952200` |
| `documentIdOriginal` | Integer | `49952200` |
| `inputIndex` | Integer | `1` (zero-based) |
| `responseToDecision` | String | `Thank you for the review. We have made the necessary revisions and look forward to your feedback.` |
| `responseToDecisionFiles.customerFileName` | String | `Response Letter.pdf` |
| `docLink` | String | `https://clarivate-scholarone-...amazonaws.com/.../responsetodecisionletter3.doc?X-Amz-Signature=…` — “A time-limited, pre-signed URL to the original file attached by the author as their response to the decision letter.” |
| `submissionId` / `submissionIdLatest` / `submissionIdOriginal` | String | `WRK4-23-Apr-0005` |

**Environment mapping for `get_decision_letter`:**
```json
{
  "decision": {
    "decision_id": 77, "submission_ref": 142, "document_id": 45167893, "review_round": 1,
    "decision_name": "MAJOR_REVISION",
    "subject": "CH: CH-25-0142",
    "letter_from_address": "editor@artsci.edu",
    "letter_to_address": "author@example.edu",
    "letter_cc_addresses": ["coauthor@uni.edu"],
    "decision_sent_date": "2026-05-17T19:43:06Z",
    "letter_body": "Dear Dr. Author,\n\nTwo reviewers have now reported on your manuscript …",
    "revision_deadline": "2026-08-15", "revision_window_days": 90,
    "report_ids": [301, 302], "is_rescindable": true, "rescinded": false
  },
  "reviewer_reports": [
    { "report_id": 301, "review_round_id": 9, "reviewer_label": "Reviewer 1",
      "recommendation": "MAJOR_REVISION", "confidence": "HIGH",
      "comments_to_author": "The argument about patristic exegesis is compelling, but the distinction between …",
      "scored_answers": [ { "question_name": "Importance of work", "answer_name": "An important and novel contribution in its own field.", "numeric_value": 4.0 },
                          { "question_name": "Technical quality of work", "answer_name": "Done to the highest standards in the field. Only minor concerns.", "numeric_value": 5.0 } ],
      "attachment_file_id": 881, "date_completed": "2026-05-12" },
    { "report_id": 302, "review_round_id": 9, "reviewer_label": "Reviewer 2",
      "recommendation": "REJECT_AND_RESUBMIT", "confidence": "MEDIUM",
      "comments_to_author": "The archival base should be widened beyond the single consistory register …",
      "scored_answers": [ { "question_name": "Importance of work", "answer_name": "A useful contribution.", "numeric_value": 3.0 } ],
      "attachment_file_id": null, "date_completed": "2026-05-13" }
  ]
}
```
Note that `scored_answers` reproduces the ScholarOne `recommendationDecisionCustomQuestions` / `taskCustomQuestions` shape (`questionName`, `answerName`, `answerText`, `numericValue`) verbatim; `comments_to_editor` is deliberately absent from the author view.

### 7.5 Submission list (OJS verbatim response shape)
OJS 3.3 `GET /submissions` 200 sample, verbatim (trimmed to the envelope and one item's key fields; the full sample is in the spec at [docs.pkp.sfu.ca/dev/api/ojs/3.3](https://docs.pkp.sfu.ca/dev/api/ojs/3.3)):

```json
{
  "itemsMax": 0,
  "items": [
    {
      "_href": "string",
      "contextId": 0,
      "currentPublicationId": 0,
      "dateLastActivity": "string",
      "dateSubmitted": "string",
      "id": 0,
      "lastModified": "string",
      "locale": "string",
      "publications": [
        {
          "_href": "http://example.com",
          "abstract": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
          "authors": [
            {
              "affiliation": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
              "country": "string",
              "email": "string",
              "familyName": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
              "givenName": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
              "id": 0,
              "includeInBrowse": true,
              "orcid": "string",
              "preferredPublicName": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
              "publicationId": 0,
              "seq": 0,
              "submissionLocale": "string",
              "url": "string",
              "userGroupId": 0
            }
          ],
          "keywords": ["string"],
          "sectionId": 0,
          "status": 1,
          "submissionId": 0,
          "title": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
          "version": 0
        }
      ],
      "stageId": 1,
      "status": 1,
      "statusLabel": "string",
      "submissionProgress": 1,
      "urlAuthorWorkflow": "string",
      "urlEditorialWorkflow": "string",
      "urlPublished": "string",
      "urlWorkflow": "string"
    }
  ]
}
```
Note the localised-field pattern (`{ "en_US": …, "fr_CA": … }`) used for every text field, and `submissionProgress` = 1 while incomplete. Documented supplemental rules to reproduce: “`abstract` includes HTML markup”; “`submissionProgress` will be > 0 if the submission is incomplete”; “`stages`, `reviewRounds` and `reviewAssignments` should only be returned for participants assigned to the submission”; “`reviewAssignments` should only expose user-identifying information for editors and admins.”

### 7.6 File upload response (OJS verbatim shape)
OJS 3.3 `POST /submissions/{submissionId}/files`, 200 response, verbatim:

```json
{
  "_href": "http://example.com",
  "assocId": 0,
  "assocType": 0,
  "caption": "string",
  "copyrightOwner": "string",
  "createdAt": "string",
  "creator": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
  "credit": "string",
  "dateCreated": "string",
  "dependentFiles": [{}],
  "description": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
  "documentType": "string",
  "fileId": 0,
  "fileStage": 0,
  "genreId": 0,
  "id": 0,
  "language": "string",
  "locale": "string",
  "mimetype": "string",
  "name": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
  "path": "string",
  "publisher": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
  "revisions": [ { "documentType": "string", "fileId": 0, "mimetype": "string", "path": "string", "url": "string" } ],
  "source": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
  "sourceSubmissionFileId": 0,
  "sponsor": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
  "subject": { "en_US": "Filename", "fr_CA": "Nom de fichier" },
  "submissionId": 0,
  "terms": "string",
  "updatedAt": "string",
  "uploaderUserId": 0,
  "url": "string",
  "viewable": true
}
```
Documented access rules the environment must enforce: “Once a submission has been completed, authors are no longer allowed to upload to `SUBMISSION_FILE_SUBMISSION`. Authors are not allowed to upload to `SUBMISSION_FILE_REVIEW_REVISION` until revisions have been requested.” Also note `sourceSubmissionFileId`: “When a submission file is promoted from one stage to another, this property identifies the source file from which this file was promoted.”

### 7.7 Dated inventory (environment contract)
```json
{
  "entries": [
    { "kind": "THEMED_ISSUE_SUBMISSION_DEADLINE", "label": "Reformation Memory and the Archive",
      "date": "2026-06-30", "days_remaining": 11, "is_overdue": false, "blocks": true,
      "themed_issue_id": 4 },
    { "kind": "COMPLIANCE_ITEM_DUE", "label": "Track Conflict Forms (CONFLICT_OF_INTEREST)",
      "date": "2026-06-25", "days_remaining": 6, "is_overdue": false, "blocks": true,
      "item_id": 9932 },
    { "kind": "REVIEW_ASSIGNMENT_DUE", "label": "Reviewer 2 report (round 1)",
      "date": "2026-07-30", "days_remaining": 41, "is_overdue": false, "blocks": false,
      "review_round_id": 9, "assignment_id": 4412 },
    { "kind": "REVISION_WINDOW_CLOSE", "label": "CH-25-0142.R1 major revision",
      "date": "2026-08-15", "days_remaining": 57, "is_overdue": false, "blocks": true,
      "decision_id": 77 }
  ],
  "next_deadline": { "kind": "COMPLIANCE_ITEM_DUE", "date": "2026-06-25", "days_remaining": 6 }
}
```

### 7.8 Error envelope (applies to every tool)
```json
{
  "status": "FAILURE",
  "call_id": "63631fe1-7378-4cc1-ab18-87c06c2eff58",
  "error": {
    "code": "422",
    "error_key": "checklist_incomplete",
    "message": "The submission cannot be sent for peer review while required forms are outstanding.",
    "blockers": [
      { "item_id": 9932, "question_code": "CONFLICT_OF_INTEREST", "status": "OVERDUE", "date_due": "2026-06-25T05:13:23Z" },
      { "item_id": 9933, "question_code": "COAUTHOR_APPROVAL", "status": "OPEN", "date_due": null }
    ]
  }
}
```
The `status` ∈ {`SUCCESS`, `FAILURE`, `MAINTENANCE`} wrapper and `call_id` follow the ScholarOne response envelope (`<status>`, `<callId>`), which is present in every documented response; the `error_key` vocabulary is the environment's own normalisation of OJS HTTP codes (400/403/404/409/413/415/422) and the documented submission-integration error-code reference.

---

## Sources

- ScholarOne Manuscripts Web Services — Overview, Authentication, API index, `getSubmissionInfoFull`, `getSubmissionVersions`, `getDecisionCorrespondence`, `getReviewFilesFull`, `getChecklistById`, `getAuthorInfoFull`, `getStubInfoFull`, `setExternalRevisionFlag`, `updatePersonProfile`, `makeEditorAssignment`, `getSubmissionConfigurationByJournal`, `getAttributeListConfiguration`, `getCustomQuestionListConfiguration`, Notification Services (Decision, Task Status, System Event, Manuscript Submission, Invited Author, Invited Reviewer): https://developer.scholarone.com/docs/overview-copy and https://developer.scholarone.com/llms.txt
- Open Journal Systems 3.3 REST API (`/submissions`, `/submissions/{id}/files`, `/submissions/{id}/participants`, `/submissions/{id}/publications`, `/issues`, `WORKFLOW_STAGE_*` / `STATUS_*` / `SUBMISSION_FILE_*` constants): https://docs.pkp.sfu.ca/dev/api/ojs/3.3
- PKP Learning OJS — Review workflow and the rule to open a new review round after author revisions: https://docs.pkp.sfu.ca/learning-ojs/editorial-workflow/en/review
- *Church History: Studies in Christianity and Culture* — Information for Contributors (word limits, double-blind review, decision vocabulary, permissions, copyright transfer, 200-word abstract, 3–7 subheadings, Chicago 18th ed.): https://www.churchhistory.org/information-for-contributors
- ICMJE Disclosure of Interest form: https://www.icmje.org/disclosure-of-interest/ ; BMJ competing-interests policy (ICMJE form per author): https://authors.bmj.com/policies/competing-interests/
- Taylor & Francis — using third-party material (RightsLink / PLSclear routes): https://authorservices.taylorandfrancis.com/publishing-your-research/writing-your-paper/using-third-party-material/
- Crossref REST API (works/journals/members/funders/types endpoints, Open Funder Registry): https://www.crossref.org/documentation/retrieve-metadata/rest-api/
- Crossref content-registration (XML deposit, batch id, depositor) and metadata best practice for funders: https://www.crossref.org/documentation/register-maintain-records/direct-deposit-xml/https-post/
- ORCID API — read data on a record (works, employments, funding, peer reviews): https://info.orcid.org/documentation/api-tutorials/api-tutorial-read-data-on-a-record/
- COPE retraction and withdrawal guidance: https://publicationethics.org/guidance/guideline/retraction-guidelines
- Open Theology calls for papers (domain evidence for dated themed issues): https://www.degruyterbrill.com/journal/key/opth/html