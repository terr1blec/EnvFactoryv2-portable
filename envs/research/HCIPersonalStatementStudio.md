# HCIPersonalStatementStudio — Specification

## 1. Direction
An environment where Kevin drafts, versions, and gets feedback on his HCI master's Personal Statement, with the MUSE study report and Kyoto field notes available as read-only source material he can quote from. It fills the gap left by existing environments: none combine a real document-editing API (Google Docs `v1`), a real version-history API (Google Drive `v3` revisions), and a real feedback API (Google Drive `v3` comments/replies + Docs suggestions) around a graduate-application artifact — PascApplicationWorkspace only does opaque essay versions and MemoirStudio only does Notion blocks.

## 2. Overview
Kevin is applying to HCI master's programs. The environment reproduces, faithfully, three Google Workspace APIs plus deterministic analysis helpers:

- **Google Docs API v1** — `documents.create`, `documents.get`, `documents.batchUpdate` (with `WriteControl`, `WriteMode SUGGEST`, `AcceptSuggestionRequest`/`RejectSuggestionRequest`) for creating and editing the statement document, whose `revisionId` is an opaque string that changes on every successful write (Google Docs API, https://developers.google.com/docs/api/reference/rest/v1/documents).
- **Google Drive API v3** — `revisions.list`/`revisions.get` for version history, and `comments.create/list/get/update/delete` + `replies.create` (with `action: resolve`/`reopen`) for anchored and unanchored feedback (Google Drive API, https://developers.google.com/workspace/drive/api/reference/rest/v3/comments and .../rest/v3/revisions).
- **Deterministic analysis** — a readability report implementing the standard Flesch Reading Ease, Flesch–Kincaid Grade Level, and Automated Readability Index formulas plus Hemingway-style prose flags, and a compliance report against the real UW HCDE Personal Statement instructions (two prompts, 600 words max each, answered in one document with `"Prompt 1"`/`"Prompt 2"` as HEADERS, name + page number at the top of each page; source: UW Graduate School program detail, https://apply.grad.uw.edu/portal/prog_detail_find_a_program?progid=0-J-HCDEE-00-26) and the Georgia Tech MS-HCI 1000-word Personal Statement (source: https://mshci.gatech.edu/admissions/requirements, deadline Feb 1 per https://mshci.gatech.edu/faqs).

Core resources: **Program** (target programs and prompts), **Statement** (the application artifact wrapping a **Document**), **Document/Body/Paragraph/TextRun** (the Docs content model), **Revision** (Drive version history with content snapshots), **Comment/CommentReply** (Drive feedback threads), **SuggestionThread** (Docs suggestions), and **SourceDocument/SourceSection/SourceQuote** (MUSE study report and Kyoto field notes). The canonical flow: `create_statement` → `apply_document_updates` (insert "Prompt 1"/"Prompt 2" headings, body paragraphs) → `get_source_document`/`search_source` → `insert_source_quote` → share with advisor → advisor `create_comment`/`create_suggestion` → Kevin `create_comment_reply` (resolve) / `accept_suggestion` → new `get_revision` → `get_compliance_report` → `submit_statement`.

## 3. Entities

### Program
Purpose: the HCI graduate program being applied to; carries prompts, word limits, formatting rules, and the deadline. (Real programs: UW HCDE MS and Georgia Tech MS-HCI.)

| field | type | constraints | default | description |
|---|---|---|---|---|
| program_id | string | enum `uw_hcde_ms`, `gt_mshci` | — | Program key; fixed at seed. |
| institution | string | — | — | University name: "University of Washington" / "Georgia Institute of Technology". |
| program_name | string | — | — | "MS in Human Centered Design & Engineering" / "MS in Human-Computer Interaction". |
| statement_type | string | — | — | `personal_statement` for both (UW's two-prompt Personal Statement; GT's Personal Statement). |
| application_deadline | string | date YYYY-MM-DD | — | 2027-01-13 (UW Autumn 2027, from UW program detail); 2027-02-01 (GT, "application deadline for August entry ... February 1 every year", https://mshci.gatech.edu/faqs). |
| document_rule | string | — | — | UW: "answer BOTH prompts in ONE document; separate answers with 'Prompt 1' and 'Prompt 2' HEADERS; name and page number at the top of each page" (UW program detail). GT: "concise, well-written document about your academic and research background" (https://mshci.gatech.edu/admissions/requirements). |
| statement_notes | string | — | — | GT: "Personal Statement (1000-word limit)" (https://mshci.gatech.edu/admissions/requirements). UW: "Due to the number of applications, we will not be able to look at portfolios." |

### ProgramPrompt
Purpose: one essay prompt within a Program. (UW HCDE has two, GT has one.)

| field | type | constraints | default | description |
|---|---|---|---|---|
| prompt_id | string | enum `uw_p1`, `uw_p2`, `gt_p1` | — | Stable prompt key. |
| program_id | string | FK → Program | — | Owning program. |
| header_text | string | must be exactly `Prompt 1`/`Prompt 2` for UW | — | The HEADER text the UW instructions require to separate answers. |
| instruction | string | — | — | Verbatim prompt text (see Reference Data; from https://apply.grad.uw.edu/portal/prog_detail_find_a_program?progid=0-J-HCDEE-00-26). |
| max_words | integer | > 0 | 600 (UW), 1000 (GT) | Word ceiling enforced by compliance; UW prompts are "(600 words maximum)". |

### User
Purpose: author of edits, comments, replies, and suggestions. (Real Google identity shape: Drive `User` {kind, displayName, photoLink, me, permissionId, emailAddress} — https://developers.google.com/workspace/drive/api/reference/rest/v3/comments.)

| field | type | constraints | default | description |
|---|---|---|---|---|
| user_id | string | enum `kevin_chen`, `priya_raman`, `maya_okafor` | — | Stable id. |
| display_name | string | — | — | Kevin Chen (applicant), Dr. Priya Raman (advisor), Maya Okafor (peer reviewer). |
| role | string | enum `applicant`, `advisor`, `peer_reviewer` | — | Drives which author is the document owner vs. commenter. |
| email_address | string | — | — | Email used on comment author records. |
| me | boolean | — | false | Drive `User.me`; true only for Kevin. |

### Statement
Purpose: the application-level artifact; owns the target program, the underlying Google Doc, and the lifecycle. (Environment-level wrapper; the document content itself lives in Document.)

| field | type | constraints | default | description |
|---|---|---|---|---|
| statement_id | string | UUID | — | Primary key. |
| program_id | string | FK → Program | — | Target program; fixed at creation. |
| document_id | string | FK → Document | — | The Google Doc backing the statement (created by `create_statement`). |
| applicant_name | string | — | — | "Kevin Chen"; must appear in the page header for UW compliance. |
| applicant_email | string | — | — | Kevin's email. |
| status | string | enum `drafting`, `in_review`, `ready`, `submitted` | `drafting` | Lifecycle: drafting → in_review (first open comment/suggestion exists) → ready (all compliance checks pass) → submitted (locked). |
| submitted_at | string | ISO 8601 | null | Set by `submit_statement`; thereafter the document is immutable. |
| created_at | string | ISO 8601 | — | Creation time. |
| updated_at | string | ISO 8601 | — | Bumped on any mutation. |

### Document
Purpose: the Google Docs API `Document` resource. Verbatim top-level fields from the REST reference (https://developers.google.com/docs/api/reference/rest/v1/documents): `documentId`, `title`, `tabs[]`, `revisionId`, `suggestionsViewMode`, `commentsViewMode`, `comments[]`, `suggestions[]`, `body`, `headers`, `footers`, `footnotes`, `documentStyle`, `lists`, `namedRanges`, `inlineObjects`, `positionedObjects`.

| field | type | constraints | default | description |
|---|---|---|---|---|
| document_id | string | output-only | — | "The ID of the document" (Docs `documentId`). |
| title | string | — | — | Document title set at `documents.create` ("Other fields in the request, including any provided content, are ignored" — https://developers.google.com/docs/api/reference/rest/v1/documents/create). |
| revision_id | string | opaque, changes on every write, valid ~24h | — | Docs `revisionId`: "not a sequential number but an opaque string"; used in `writeControl.requiredRevisionId` (Docs `documents` resource). |
| body | Body | — | — | Docs `Body`; `body.content` is the ordered `StructuralElement[]` list. |
| headers | dict | — | — | Docs `headers` map keyed by header id; UW compliance requires a header containing name + page number. |
| comments | list | output-only | — | Docs `CommentThread[]`; populated only when `commentsViewMode` requests comments. |
| suggestions | list | output-only | — | Docs `SuggestionThread[]`; populated only when the view mode includes suggestions. |
| suggestions_view_mode | string | enum `DEFAULT_FOR_CURRENT_ACCESS`, `SUGGESTIONS_INLINE`, `SUGGESTIONS_PREVIEW_WITHOUT_ACCEPTANCE` | — | Docs `SuggestionsViewMode`; "when editing a document, changes must be based on a document with SUGGESTIONS_INLINE". |

### Body / StructuralElement / Paragraph / ParagraphElement / TextRun
Purpose: the Docs content model (all from https://developers.google.com/docs/api/reference/rest/v1/documents).
- **Body**: `{content: [StructuralElement]}` — "Output only. The main body of the document."
- **StructuralElement**: `{startIndex, endIndex, paragraph?, sectionBreak?, table?, tableOfContents?}`.
- **Paragraph**: `{elements: [ParagraphElement], paragraphStyle, bullet?, ...}`.
- **ParagraphElement**: `{startIndex, endIndex, textRun?, autoText?, pageBreak?, columnBreak?, footnoteReference?, horizontalRule?, equation?, inlineObjectElement?, ...}`.
- **TextRun**: `{content: string, textStyle: TextStyle}` — content is the paragraph text including the trailing `\n` for paragraph ends.

### Revision
Purpose: one entry in the Drive version history. Verbatim Drive v3 `Revision` resource (https://developers.google.com/drive/api/reference/rest/v3/revisions): `{exportLinks, id, mimeType, kind, published, keepForever, md5Checksum, modifiedTime, publishAuto, publishedOutsideDomain, publishedLink, size, originalFilename, lastModifyingUser}`; `kind` is the fixed string `"drive#revision"`.

| field | type | constraints | default | description |
|---|---|---|---|---|
| revision_id | string | output-only | — | Drive revision `id` (different from Docs `revisionId`). |
| file_id | string | FK → Document | — | Document being versioned. |
| kind | string | always `drive#revision` | — | Resource kind discriminator. |
| mime_type | string | `application/vnd.google-apps.document` | — | Revision MIME type. |
| modified_time | string | RFC 3339 | — | "The last time the revision was modified". |
| last_modifying_user | User | — | — | "The user who last modified the revision"; null when not a logged-in user. |
| keep_forever | boolean | "at most 200 revisions of the file" can be kept | false | Whether to keep this revision forever; only settable for the head revision. |
| size | string | int64 | — | Content size in bytes. |
| content_snapshot | string | — | — | Environment-stored full document text at this revision so `get_revision` can restore/compare (mirrors "See file history" + "Restore this version" in Drive UI). |
| published | boolean | Docs editors only | false | Whether this revision is published. |

### Comment
Purpose: a Drive comment on the statement document (feedback). Verbatim Drive v3 `Comment` resource (https://developers.google.com/workspace/drive/api/reference/rest/v3/comments): `{replies[], mentionedEmailAddresses[], id, kind, createdTime, modifiedTime, resolved, anchor, author, deleted, htmlContent, content, quotedFileContent{mimeType,value}, assigneeEmailAddress}`; `kind` is the fixed string `"drive#comment"`.

| field | type | constraints | default | description |
|---|---|---|---|---|
| comment_id | string | output-only | — | The comment ID; used by `comments.get/update/delete`. |
| file_id | string | FK → Document | — | Document commented on. |
| kind | string | always `drive#comment` | — | Resource kind. |
| content | string | required on create | — | "The plain text content of the comment. This field is used for setting the content". |
| html_content | string | output-only | — | HTML-formatted content; absent on deleted comments. |
| anchor | string | JSON string | null | "A region of the document represented as a JSON string"; anchored comments carry `{"r": <revisionId>, "a": [...]}`; unanchored comments omit it (Google's "Manage comments and replies" guide). |
| quoted_file_content | dict | — | null | `{mimeType, value}` — "The file content to which the comment refers". |
| resolved | boolean | output-only | false | "Whether the comment has been resolved by one of its replies." |
| author | User | output-only | — | Comment author; email/permission id not populated. |
| created_time | string | RFC 3339 | — | Creation time. |
| modified_time | string | RFC 3339 | — | "The last time the comment or any of its replies was modified". |
| deleted | boolean | output-only | false | Deleted comments have no `content`/`htmlContent`. |
| replies | list | output-only | [] | `Reply[]` in chronological order. |
| assignee_email_address | string | output-only | null | Assigned user, if any. |

### CommentReply
Purpose: a reply in a comment discussion; also the mechanism that resolves/reopens comments. Verbatim Drive v3 `Reply` resource (https://developers.google.com/workspace/drive/api/reference/rest/v3/replies): `{id, kind, createdTime, modifiedTime, action, author, deleted, htmlContent, content}`; `action` — "The action the reply performed to the parent comment. Valid values are: none, resolve, reopen."

| field | type | constraints | default | description |
|---|---|---|---|---|
| reply_id | string | output-only | — | Reply ID. |
| comment_id | string | FK → Comment | — | Parent comment. |
| kind | string | always `drive#reply` | — | Resource kind. |
| content | string | — | null | Plain-text reply content. |
| html_content | string | output-only | — | HTML-formatted content. |
| action | string | enum `none`, `resolve`, `reopen` | `none` | What the reply did to the parent comment; `resolve` marks the comment `resolved: true` (Google "Manage comments and replies"). |
| author | User | output-only | — | Reply author. |
| created_time | string | RFC 3339 | — | Creation time. |
| modified_time | string | RFC 3339 | — | Last modified. |

### SuggestionThread
Purpose: a Docs suggestion (a proposed edit) created by running `batchUpdate` with `writeMode: SUGGEST`. Shape from the Docs `documents` resource `SuggestionThread` (`{suggestionId, createdTime, modifiedTime, lastModifyingUser, quotedText, suggestedText, status?}`; status is `OPEN | ACCEPTED | REJECTED`).

| field | type | constraints | default | description |
|---|---|---|---|---|
| suggestion_id | string | output-only | — | Suggestion ID; used by `AcceptSuggestionRequest`/`RejectSuggestionRequest`. |
| document_id | string | FK → Document | — | Owning document. |
| quoted_text | string | — | — | Original text the suggestion replaces. |
| suggested_text | string | — | — | Replacement text. |
| status | string | enum `OPEN`, `ACCEPTED`, `REJECTED` | `OPEN` | Lifecycle; accepted suggestions apply to the document and bump `revisionId`. |
| created_time | string | RFC 3339 | — | Creation time. |
| modified_time | string | RFC 3339 | — | Last modified. |
| last_modifying_user | User | — | — | Author of the suggestion. |

### SourceDocument
Purpose: read-only reference material Kevin draws on — the MUSE study report and the Kyoto field notes. (Environment-seeded reference content, not an API; content ties to the existing MuseumGuideUsabilitySession and KyotoBudgetScoper environments.)

| field | type | constraints | default | description |
|---|---|---|---|---|
| source_document_id | string | enum `muse_study_report`, `kyoto_field_notes` | — | Stable id. |
| title | string | — | — | e.g. "MUSE: Museum Guide Usability Study — Final Report". |
| kind | string | enum `study_report`, `field_notes` | — | Document kind. |
| author | string | — | — | "Kevin Chen". |
| description | string | — | — | One-line summary. |
| created_date | string | date | — | e.g. 2026-08-30 (report), trip dates 2026-06-08..14 (notes). |
| is_read_only | boolean | always true | true | Source documents cannot be edited; only quoted from. |

### SourceSection
Purpose: one quotable section/entry within a SourceDocument.

| field | type | constraints | default | description |
|---|---|---|---|---|
| section_id | string | e.g. `muse-findings-3`, `kyoto-2026-06-10` | — | Stable id. |
| source_document_id | string | FK → SourceDocument | — | Owning document. |
| order | integer | — | — | Display order. |
| heading | string | — | — | Section heading or date. |
| body | string | — | — | Quotable paragraph text. |
| word_count | integer | computed | — | Words in body. |
| keywords | list | — | [] | Search terms (e.g. `older adults`, `captioning`, `wayfinding`). |

### SourceQuote
Purpose: a record that a passage from a source section was inserted into the statement (evidence trail for the compliance report).

| field | type | constraints | default | description |
|---|---|---|---|---|
| quote_id | string | UUID | — | Primary key. |
| statement_id | string | FK → Statement | — | Owning statement. |
| section_id | string | FK → SourceSection | — | Quoted section. |
| text | string | non-empty | — | The inserted passage (verbatim from the section body). |
| start_index | integer | ≥ 0 | — | Document body index where the quote was inserted (Docs `Location.index`). |
| quoted_at | string | ISO 8601 | — | When `insert_source_quote` ran. |

## 4. Tools

All Google tools mirror the REST methods verbatim; error bodies use the Google error shape `{error: {code, message, status}}` (400/401/403/404/5xx per https://developers.google.com/docs/api/reference/rest/v1/documents/batchUpdate). Read-only tools never mutate state.

### Document lifecycle & editing (Google Docs API v1)

**create_statement**
- POST `/v1/documents` (`documents.create`) with `{title}` — "Other fields in the request, including any provided content, are ignored" (https://developers.google.com/docs/api/reference/rest/v1/documents/create).
- Parameters: `program_id` (string), `title` (string, default "HCI Personal Statement — Kevin Chen"), `applicant_name`, `applicant_email`.
- Behavior: creates the Document (empty body, initial `revisionId`) and the Statement wrapper in `drafting`; seeds the prompt headers and formatting note from the Program (no text is auto-inserted — the document is blank per the API).
- Returns: the created `Document` (`documentId`, `title`, `revisionId`, empty `body`).
- Errors: `INVALID_ARGUMENT` for an unknown `program_id`.

**get_document**
- GET `/v1/documents/{documentId}` (`documents.get`) with `includeTabsContent=true`, `suggestionsViewMode=SUGGESTIONS_INLINE`, `commentsViewMode=COMMENTS_VIEW_MODE_INCLUDED`.
- Parameters: `document_id`.
- Behavior: returns the full Document resource: `documentId`, `title`, `revisionId`, `body.content` (StructuralElements with paragraphs/text runs), `headers`, `comments`, `suggestions`, `documentStyle`.
- Returns: Document.
- Errors: `NOT_FOUND` for an unknown document id.

**apply_document_updates**
- POST `/v1/documents/{documentId}:batchUpdate` (`documents.batchUpdate`): "Each request is validated before being applied. If any request is not valid, then the entire request will fail and nothing will be applied" (https://developers.google.com/docs/api/reference/rest/v1/documents/batchUpdate).
- Parameters: `document_id`, `requests` (list of update request objects), `write_control` (dict, optional: `{write_mode: EDIT|SUGGEST, required_revision_id?}`).
- Supported request objects (real Docs `Request` union members): `insertText` `{location: {index}, text}`; `replaceAllText` `{containsText: {text, matchCase}, replaceText}`; `deleteContentRange` `{range: {startIndex, endIndex}}`; `updateTextStyle` `{range, textStyle: {bold, italic, underline, fontSize: {magnitude, unit: PT}}, fields}`; `createHeader` `{type: HEADER}`; `insertPageBreak` `{location}`; `acceptSuggestion` `{suggestionId}`; `rejectSuggestion` `{suggestionId}`.
- Behavior: applies the batch **atomically**; on success bumps `revision_id`; with `write_mode: SUGGEST` the updates become suggestions (no direct edit, no revision bump); with `required_revision_id` present, refuses if it is not the current revision ("If this is not the most recent revision of the document, the request is not processed and a 400 Bad Request error is returned", Docs `WriteControl`).
- Returns: `{documentId, replies[], writeControl, suggestionResponses[], commentUpdateState}`; replies map 1:1 to requests (empty for `insertText`; `replaceAllText` returns `{occurrencesChanged}`; `createHeader` returns `{headerId}`; suggestion responses carry `createdSuggestionIds[]`/`acceptedSuggestionIds[]`/`rejectedSuggestionIds[]`).
- Errors: `INVALID_ARGUMENT` (invalid request — nothing applied), `FAILED_PRECONDITION`/400 "revisionId mismatch", `NOT_FOUND`.

**get_statement**
- Environment aggregate (read-only). Parameters: `statement_id`.
- Returns: `{statement, program, prompts, document (latest), revisions (list), comments (all), suggestions (all), compliance_summary}`.

### Version history (Google Drive API v3 revisions)

**list_revisions**
- GET `/drive/v3/files/{fileId}/revisions` (`revisions.list`) with `pageSize`, `pageToken`. "The list of revisions returned by this method might be incomplete for files with a large revision history" (Drive v3 revisions reference).
- Parameters: `document_id`, `page_size` (default 100), `page_token`.
- Returns: `{kind: "drive#revisionList", revisions: [Revision], nextPageToken}`.
- Errors: `NOT_FOUND`.

**get_revision**
- GET `/drive/v3/files/{fileId}/revisions/{revisionId}` (`revisions.get`).
- Parameters: `document_id`, `revision_id`.
- Behavior: returns the Revision metadata plus the environment's `content_snapshot` for that revision (enables "compare with this version").
- Returns: Revision with `content_snapshot`.
- Errors: `NOT_FOUND`.

**set_revision_keep_forever**
- PATCH `/drive/v3/files/{fileId}/revisions/{revisionId}` (`revisions.update`, patch semantics). Drive rule: "This property can be set for at most 200 revisions of the file" (Drive v3 `Revision.keepForever`).
- Parameters: `document_id`, `revision_id`, `keep_forever` (boolean, default true).
- Behavior: pins a revision; refuses when 200 revisions are already pinned.
- Returns: updated Revision.
- Errors: `NOT_FOUND`, `INVALID_ARGUMENT` (limit reached).

### Feedback (Google Drive API v3 comments & replies)

**create_comment**
- POST `/drive/v3/files/{fileId}/comments?fields=*` (`comments.create`). The `fields` parameter is **mandatory** for the comments resource ("If you omit the fields parameter, the method returns an error", https://developers.google.com/workspace/drive/api/guides/manage-comments).
- Parameters: `document_id`, `content` (required), `anchor` (string, optional — JSON anchor `{"r": "<revision_id>", "a": [...]}` for anchored; omit for unanchored), `quoted_file_content` (dict `{mimeType: "text/plain", value}` optional).
- Behavior: creates the comment; anchored comments attach to a revision region; unanchored comments show in the "All Comments" view.
- Returns: the created Comment.
- Errors: `INVALID_ARGUMENT` (missing fields param / bad anchor), `NOT_FOUND`.

**list_comments**
- GET `/drive/v3/files/{fileId}/comments` (`comments.list`) with `includeDeleted`, `pageSize`, `pageToken`, `startModifiedTime`.
- Parameters: `document_id`, `include_deleted` (default false), `page_size`, `page_token`, `start_modified_time`.
- Returns: `{kind: "drive#commentList", comments: [Comment], nextPageToken}`.
- Errors: `NOT_FOUND`.

**get_comment**
- GET `/drive/v3/files/{fileId}/comments/{commentId}` (`comments.get`) with `includeDeleted`.
- Parameters: `document_id`, `comment_id`, `include_deleted`.
- Returns: Comment.
- Errors: `NOT_FOUND`.

**update_comment**
- PATCH `/drive/v3/files/{fileId}/comments/{commentId}` (`comments.update`, patch semantics).
- Parameters: `document_id`, `comment_id`, `content`.
- Behavior: replaces `content` only; `resolved` is read-only via this endpoint ("A comment can only be resolved by posting a reply to a comment", Google "Manage comments and replies").
- Returns: updated Comment.
- Errors: `NOT_FOUND`.

**delete_comment**
- DELETE `/drive/v3/files/{fileId}/comments/{commentId}` (`comments.delete`). "When a comment is deleted, Drive marks the comment resource as `deleted: true`. Deleted comments don't include the `htmlContent` or `content` fields."
- Parameters: `document_id`, `comment_id`.
- Returns: empty confirmation.
- Errors: `NOT_FOUND`.

**create_comment_reply**
- POST `/drive/v3/files/{fileId}/comments/{commentId}/replies` (`replies.create`).
- Parameters: `document_id`, `comment_id`, `content` (optional), `action` (enum `resolve`, `reopen`, or omitted for a plain reply).
- Behavior: appends a Reply; with `action: "resolve"` the parent comment becomes `resolved: true`; with `action: "reopen"` it becomes unresolved. Returns `{id, content, action, author, createdTime, modifiedTime}`.
- Errors: `NOT_FOUND`, `INVALID_ARGUMENT`.

**resolve_comment**
- Convenience wrapper over `create_comment_reply` with `action: "resolve"`; parameters `document_id`, `comment_id`, `content` (optional closing note). Returns the updated Comment with `resolved: true`.

**create_suggestion**
- POST `/v1/documents/{documentId}:batchUpdate` with `writeControl.writeMode = "SUGGEST"` — "SUGGEST: Applies all updates as suggestions" (Docs `WriteMode`).
- Parameters: `document_id`, `insert_text` (dict `{location: {index}, text}`), `required_revision_id` (optional).
- Behavior: records a SuggestionThread (`quotedText` = current text at the range, `suggestedText` = new text) in status `OPEN`; the document text is **not** changed and `revisionId` does **not** bump.
- Returns: `{documentId, replies: [{}], suggestionResponses: [{createdSuggestionIds: [...]}], commentUpdateState}`.
- Errors: `INVALID_ARGUMENT`, revision mismatch 400.

**accept_suggestion / reject_suggestion**
- POST `/v1/documents/{documentId}:batchUpdate` with `acceptSuggestion: {suggestionId}` / `rejectSuggestion: {suggestionId}` (real Docs Request members).
- Parameters: `document_id`, `suggestion_id`, `write_control.required_revision_id` (optional).
- Behavior: accepting applies the suggested text and bumps `revisionId`; rejecting discards it; the thread's status becomes `ACCEPTED`/`REJECTED` and `suggestionResponses[].acceptedSuggestionIds`/`rejectedSuggestionIds` report it.
- Errors: `NOT_FOUND` (unknown suggestion), `INVALID_ARGUMENT` (already resolved suggestion).

### Source material

**list_source_documents**
- Read-only. Returns `[{source_document_id, title, kind, author, description, section_count}]` for the MUSE study report and Kyoto field notes.

**get_source_document**
- Read-only. Parameters: `source_document_id`. Returns the SourceDocument with all SourceSections (`section_id`, `order`, `heading`, `body`, `word_count`, `keywords`).

**search_source**
- Read-only. Parameters: `query`, `source_document_id` (optional). Matches the query against headings, bodies, and keywords; returns `[{source_document_id, section_id, heading, snippet, word_count}]` ranked by keyword/exact match.

**insert_source_quote**
- Environment convenience over `apply_document_updates` (`insertText`) plus evidence logging.
- Parameters: `statement_id`, `section_id`, `location_index` (int, default: end of the matching prompt section), `citation` (string, optional — e.g. "— MUSE Study, Findings 3", inserted as a trailing italic line via `updateTextStyle`).
- Behavior: validates the section exists and the statement is not submitted; inserts the section `body` text at the given index; creates a SourceQuote record.
- Returns: `{quote_id, section_id, start_index, end_index, inserted_text_preview, reply: {}}`.
- Errors: `SECTION_NOT_FOUND`, `STATEMENT_SUBMITTED`, `INVALID_ARGUMENT` (index out of range).

### Analysis

**get_readability_report**
- Deterministic, read-only. Parameters: `document_id`, `range` (optional `{startIndex, endIndex}` to scope to one prompt section).
- Behavior: extracts plain text from the document body; computes: word count, sentence count (split on `.`, `!`, `?`), syllable count (vowel-group heuristic, as used by textstat-class libraries), characters; then:
  - **Flesch Reading Ease** = 206.835 − 1.015 × (words ÷ sentences) − 84.6 × (syllables ÷ words) (standard formula, used by Microsoft Word; e.g. https://en.wikipedia.org/wiki/Flesch–Kincaid_readability_tests)
  - **Flesch–Kincaid Grade Level** = 0.39 × (words ÷ sentences) + 11.8 × (syllables ÷ words) − 15.59
  - **Automated Readability Index (ARI)** = 4.71 × (characters ÷ words) + 0.5 × (words ÷ sentences) − 21.43 (the formula Hemingway Editor uses for its grade level)
  - Prose flags in the spirit of the Hemingway Editor app (https://hemingwayapp.com): counts of adverbs (words ending in `-ly`), passive-voice constructions (form of *be* + past participle), hard-to-read sentences (longer than 14 words), very hard-to-read sentences (longer than 30 words), and complex words (3+ syllables).
- Returns: `{word_count, character_count, sentence_count, syllables, avg_words_per_sentence, flesch_reading_ease, flesch_kincaid_grade_level, automated_readability_index, flags: {adverbs, passive_voice, hard_to_read, very_hard_to_read, complex_words}, interpretation}` where `interpretation` maps FRE bands (90–100 Very easy, 60–69 Plain English, 0–29 Very difficult).
- Errors: `NOT_FOUND`.

**get_compliance_report**
- Deterministic, read-only. Parameters: `statement_id`.
- Behavior: applies the Program's real rules. For UW HCDE (source: https://apply.grad.uw.edu/portal/prog_detail_find_a_program?progid=0-J-HCDEE-00-26): checks (1) the document contains headings `"Prompt 1"` and `"Prompt 2"` separating the answers; (2) a header exists containing the applicant's name and a page number; (3) each prompt section's word count ≤ 600; (4) at least one SourceQuote from the MUSE study or Kyoto field notes appears in Prompt 1 (the "describe an experience" prompt); (5) no open comments or suggestions remain. For GT MS-HCI (https://mshci.gatech.edu/admissions/requirements): (1) total word count ≤ 1000; (2) no open comments/suggestions. Also computes `days_to_deadline` from the Program `application_deadline`.
- Returns: `{program_id, days_to_deadline, deadline_passed, checks: [{rule, pass, detail}], ready_to_submit}`.
- Errors: `NOT_FOUND`.

**get_word_count**
- Read-only convenience. Parameters: `document_id`, `section` (enum `prompt_1`, `prompt_2`, `whole_document`). Returns `{word_count, max_words (from program prompt), within_limit}`. Word counting is client-side over the body text (the Docs API returns content; apps compute counts — cf. Docs "Tools > Word count").

**submit_statement**
- Environment lifecycle action. Parameters: `statement_id`.
- Behavior: preconditions — status not already `submitted`, and `get_compliance_report().ready_to_submit` is true. On success sets `status = submitted`, `submitted_at = now`; after submission all edits, comments, suggestions, and quotes are refused.
- Returns: `{statement_id, status: "submitted", submitted_at, submitted_revision_id}`.
- Errors: `STATEMENT_ALREADY_SUBMITTED`, `NOT_READY` (with the failing checks).

## 5. State & Rules

- **Document revision model** (Docs API): every successful `batchUpdate` in `EDIT` mode produces a new opaque `revisionId` (https://developers.google.com/docs/api/reference/rest/v1/documents). `writeControl.requiredRevisionId` enables optimistic concurrency: if the provided id is not the current revision, the call fails 400 and **nothing** is applied (Docs `WriteControl`). `revisionId` values are only guaranteed valid for 24 hours.
- **Atomicity**: `batchUpdate` is all-or-nothing — "If any request is not valid, then the entire request will fail and nothing will be applied" (https://developers.google.com/docs/api/reference/rest/v1/documents/batchUpdate).
- **Suggestions**: updates sent with `writeMode: SUGGEST` become SuggestionThreads (status `OPEN`); they do not change text or bump `revisionId`. A suggestion is applied only by `acceptSuggestion`, which bumps `revisionId`. Edits must be based on a document with `SUGGESTIONS_INLINE` (Docs `SuggestionsViewMode`).
- **Comments lifecycle** (Drive API): a comment can only be resolved by `replies.create` with `action: "resolve"`; it can be reopened with `action: "reopen"` (https://developers.google.com/workspace/drive/api/guides/manage-comments). `comments.update` cannot change `resolved`. Deleted comments lose `content`/`htmlContent`. The `fields` system parameter is mandatory for all comments methods except `delete`.
- **Anchored vs unanchored comments**: an anchored comment carries `anchor` as a JSON string containing the revision id `r` and region `a`; unanchored comments omit `anchor` (Google "Manage comments and replies"). Anchored comments are attached to a revision — so a comment anchored to an older revision is preserved by version history.
- **Revisions**: `keepForever` can be set on at most 200 revisions of a file (Drive v3 `Revision.keepForever`); revisions for Google Docs cannot be deleted ("You can only delete revisions for files with binary content ... Revisions for other files, like Google Docs or Sheets, and the last remaining file version can't be deleted", https://developers.google.com/workspace/drive/api/reference/rest/v3/revisions).
- **Statement lifecycle**: `drafting → in_review → ready → submitted`. `in_review` when ≥1 comment or suggestion is open; `ready` when `get_compliance_report().ready_to_submit` is true; `submitted` is terminal and locks the document (all mutation tools refuse). A statement may not be submitted after its Program's `application_deadline` (UW 2027-01-13; GT 2027-02-01).
- **Program compliance (UW HCDE)**: one document; answers separated by `"Prompt 1"` and `"Prompt 2"` as HEADERS; applicant name + page number at the top of each page; 600-word maximum per prompt (https://apply.grad.uw.edu/portal/prog_detail_find_a_program?progid=0-J-HCDEE-00-26). Prompt 1 ("Describe an experience on your resume/CV...") must reference at least one experience; the environment's proxy check is that Prompt 1 contains ≥1 inserted SourceQuote from the MUSE study report or Kyoto field notes.
- **Program compliance (GT MS-HCI)**: Personal Statement ≤ 1000 words (https://mshci.gatech.edu/admissions/requirements); no open comments/suggestions at submission.
- **Source material**: SourceDocuments are immutable and read-only; they can only be consumed via `insert_source_quote`, which logs a SourceQuote (a cross-entity evidence trail). Quotes do not count against the source document and cannot be created for a submitted statement.
- **Temporal rule**: deadlines are absolute dates; `get_compliance_report` and `submit_statement` compare against the environment clock and refuse after the deadline (`APPLICATION_DEADLINE_PASSED`).

## 6. Reference Data

### Program + ProgramPrompt (verbatim from real program pages)
| program_id | institution | deadline | prompt | instruction (verbatim) | max_words |
|---|---|---|---|---|---|
| uw_hcde_ms | University of Washington | 2027-01-13 | uw_p1 | "Describe an experience on your resume/CV and how it connects with critical issues in the area of Human Centered Design and Engineering. (600 words maximum)" | 600 |
| uw_hcde_ms | University of Washington | 2027-01-13 | uw_p2 | "What are your aspirations in the area of Human Centered Design and Engineering? (600 words maximum)" | 600 |
| gt_mshci | Georgia Institute of Technology | 2027-02-01 | gt_p1 | "Personal Statement (1000-word limit). Your statement of purpose should be a concise, well-written document about your academic and research background, as well as your motivation for pursuing the MS-HCI program." | 1000 |

(Sources: https://apply.grad.uw.edu/portal/prog_detail_find_a_program?progid=0-J-HCDEE-00-26; https://mshci.gatech.edu/admissions/requirements; https://mshci.gatech.edu/faqs.)

### Users
| user_id | display_name | role | email | me |
|---|---|---|---|---|
| kevin_chen | Kevin Chen | applicant | kevin.chen@student.example.edu | true |
| priya_raman | Dr. Priya Raman | advisor | p.raman@example.edu | false |
| maya_okafor | Maya Okafor | peer_reviewer | maya.okafor@example.edu | false |

### SourceDocument — muse_study_report (MUSE: Museum Guide Usability Study, Final Report, Kevin Chen, 2026-08-30)
| section_id | order | heading | body (abridged) | keywords |
|---|---|---|---|---|
| muse-intro | 1 | 1. Background and Motivation | This study evaluated a voice-only museum guide skill ("Rosa") on an Echo Show 8 with adults aged 50–89 at a community senior center, motivated by the observation that audio guides exclude visitors with low vision or limited dexterity. | older adults, voice, accessibility |
| muse-method | 2 | 2. Method | Twelve participants completed a scripted eight-item tour task in a quiet room. Each session was recorded and coded for recognition errors, recovery actions, and completion time. | usability test, method |
| muse-participants | 3 | 3. Participants | Participants were recruited from the David M. Barksdale Active Older Adult Center; ages 50–89 (median 72); four self-identified as hard of hearing; two used low-vision settings. | older adults, participants |
| muse-findings-1 | 4 | 4. Findings — Misrecognition | The most common failure was a documented confusable pair: participants said "exhibit" and the system heard "exit," triggering the wrong intent. Recovering required, on average, 1.8 reprompt cycles. | mishear, voice recognition |
| muse-findings-2 | 5 | 4. Findings — Captioning | With Alexa Captions enabled, task success rose from 67% to 92%; participants who were hard of hearing reported that captions "let me follow without asking for repeats." | captioning, hearing |
| muse-findings-3 | 6 | 4. Findings — Adaptive Listening | Extending the response window by six seconds reduced no-input timeouts by half, and participants over 75 spoke at a slower pace than the default window assumed. | adaptive listening, pacing |
| muse-recommendations | 7 | 5. Recommendations | Design for the confusable pairs up front: use a controlled "gallery" vocabulary, expose captions by default, and make the listening window adaptive rather than fixed. | recommendations, design |

### SourceDocument — kyoto_field_notes (Kyoto Field Notes, Kevin Chen, 2026-06-08..14)
| section_id | order | heading | body (abridged) | keywords |
|---|---|---|---|---|
| kyoto-2026-06-08 | 1 | June 8 — Arrival & capsule hotel | Checked into Nine Hours Kyoto, a capsule hotel near the station. The self-check-in kiosk had no English toggle visible until a staff member pressed a small button; two travelers ahead of me struggled with it. | wayfinding, kiosk, translation |
| kyoto-2026-06-09 | 2 | June 9 — Tea ceremony at Jotokuji Temple | The tea ceremony at Ju-An at Jotokuji Temple was led by a host who used gestures and a printed card, not speech, to guide us through each step. The silence made the sequence easy to follow. | tea ceremony, non-verbal |
| kyoto-2026-06-10 | 3 | June 10 — Kimono tea ceremony at Nishiki | During the kimono tea ceremony near Nishiki Market, the English audio guide on the provided tablet stopped mid-recording; guests looked to each other for what to do next. A simple caption track would have filled the gap. | captioning, audio guide |
| kyoto-2026-06-11 | 4 | June 11 — Fushimi Inari | At Fushimi Inari, the multilingual sign system used icons plus Japanese, English, and Chinese. Even without reading the text, the iconography carried the route; the same pattern failed at the ticket gate, where the IC-card reader gave no feedback until the gate opened. | signage, feedback |
| kyoto-2026-06-12 | 5 | June 12 — JR ticket machine | The JR ticket machine required choosing fare first, then route; visitors unfamiliar with the fare map pressed buttons in the wrong order. One traveler gave up and joined the staff line. | ticket machine, error recovery |
| kyoto-2026-06-13 | 6 | June 13 — Arashiyama | In the bamboo grove, crowds moved along a one-way path marked only by painted arrows on the ground; at the turn where arrows disappeared, people stopped and pulled out phones to check maps. | wayfinding, navigation |
| kyoto-2026-06-14 | 7 | June 14 — Reflection | Across the week, the most usable systems were the ones that gave continuous, low-stakes feedback: the tea ceremony's gestures, the temple's icon signage. The least usable were those that waited until a terminal error to speak. | reflection, feedback |

### Readability interpretation bands (Flesch Reading Ease, standard)
| FRE range | interpretation | typical audience |
|---|---|---|
| 90–100 | Very easy | 5th grade |
| 80–89 | Easy | 6th grade |
| 70–79 | Fairly easy | 7th grade |
| 60–69 | Plain English | 8th–9th grade |
| 50–59 | Fairly difficult | 10th–12th grade |
| 30–49 | Difficult | college |
| 0–29 | Very difficult | college graduate |

## 7. Response Examples

**create_statement → success** (shape = `documents.create` response, https://developers.google.com/docs/api/reference/rest/v1/documents):
```json
{
  "documentId": "1AbCdEfGhIjKlMnOpQrStUvWxYz",
  "title": "HCI Personal Statement — Kevin Chen",
  "tabs": [{"tabProperties": {"tabId": "tab-0", "title": "HCI Personal Statement — Kevin Chen", "index": 0, "nestingLevel": 0}}],
  "revisionId": "kix.initial_revision_0001",
  "suggestionsViewMode": "DEFAULT_FOR_CURRENT_ACCESS",
  "body": {"content": [{"startIndex": 0, "endIndex": 1, "paragraph": {"elements": [{"startIndex": 0, "endIndex": 1, "textRun": {"content": "\n", "textStyle": {}}}], "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"}}}]},
  "documentStyle": {"defaultHeaderId": null}
}
```

**apply_document_updates (insertText + createHeader) → success** (shape = `batchUpdate` response; `revisionId` bumped; reply for `insertText` is empty):
```json
{
  "documentId": "1AbCdEfGhIjKlMnOpQrStUvWxYz",
  "replies": [
    {},
    {"createHeader": {"headerId": "kix.header.0"}}
  ],
  "writeControl": {"writeMode": "EDIT", "requiredRevisionId": "kix.rev_after_write_0042"}
}
```

**apply_document_updates (replaceAllText) → reply with occurrencesChanged**:
```json
{"documentId": "1AbCdEfGhIjKlMnOpQrStUvWxYz", "replies": [{"replaceAllText": {"occurrencesChanged": 3}}]}
```

**create_suggestion (writeMode SUGGEST) → success** (Docs `SuggestionResponse`):
```json
{
  "documentId": "1AbCdEfGhIjKlMnOpQrStUvWxYz",
  "replies": [{}],
  "suggestionResponses": [{"createdSuggestionIds": ["sugg_9f8e7d"]}],
  "commentUpdateState": "NO_UPDATES_REQUESTED"
}
```

**accept_suggestion → success**:
```json
{
  "documentId": "1AbCdEfGhIjKlMnOpQrStUvWxYz",
  "replies": [{}],
  "suggestionResponses": [{"acceptedSuggestionIds": ["sugg_9f8e7d"]}],
  "commentUpdateState": "NO_UPDATES_REQUESTED"
}
```

**apply_document_updates → refusal (stale requiredRevisionId)**:
```json
{"error": {"code": 400, "message": "The document's revisionId does not match the required revision ID.", "status": "FAILED_PRECONDITION"}}
```

**create_comment → success** (shape = Drive `Comment`, https://developers.google.com/workspace/drive/api/reference/rest/v3/comments; anchored):
```json
{
  "replies": [],
  "mentionedEmailAddresses": [],
  "id": "AAAAfQb3F8E",
  "kind": "drive#comment",
  "createdTime": "2026-11-10T16:04:00.000Z",
  "modifiedTime": "2026-11-10T16:04:00.000Z",
  "resolved": false,
  "anchor": "{\"r\":\"kix.rev_after_write_0042\",\"a\":[{\"txt\":{\"o\":412,\"l\":37}}]}",
  "author": {"kind": "drive#user", "displayName": "Dr. Priya Raman", "me": false},
  "deleted": false,
  "htmlContent": "This is a strong opening — could you connect it back to the MUSE study's recommendation about adaptive listening?",
  "content": "This is a strong opening — could you connect it back to the MUSE study's recommendation about adaptive listening?",
  "quotedFileContent": {"mimeType": "text/plain", "value": "I first became interested in voice interfaces"},
  "assigneeEmailAddress": null
}
```

**create_comment_reply (action resolve) → success** (shape = Drive `Reply`):
```json
{
  "id": "AAAAfQb3F9z",
  "kind": "drive#reply",
  "createdTime": "2026-11-12T09:30:00.000Z",
  "modifiedTime": "2026-11-12T09:30:00.000Z",
  "action": "resolve",
  "author": {"kind": "drive#user", "displayName": "Kevin Chen", "me": true},
  "deleted": false,
  "htmlContent": "Done — added the adaptive-listening sentence from Findings 3.",
  "content": "Done — added the adaptive-listening sentence from Findings 3."
}
```

**list_revisions → success** (shape = Drive `revisionList`, https://developers.google.com/drive/api/reference/rest/v3/revisions):
```json
{
  "kind": "drive#revisionList",
  "revisions": [
    {"kind": "drive#revision", "id": "rev_0001", "mimeType": "application/vnd.google-apps.document", "modifiedTime": "2026-11-01T18:00:00.000Z", "lastModifyingUser": {"kind": "drive#user", "displayName": "Kevin Chen", "me": true}, "keepForever": false, "size": "1843"},
    {"kind": "drive#revision", "id": "rev_0002", "mimeType": "application/vnd.google-apps.document", "modifiedTime": "2026-11-10T15:12:00.000Z", "lastModifyingUser": {"kind": "drive#user", "displayName": "Kevin Chen", "me": true}, "keepForever": false, "size": "3412"}
  ],
  "nextPageToken": null
}
```

**get_readability_report → success** (deterministic output):
```json
{
  "document_id": "1AbCdEfGhIjKlMnOpQrStUvWxYz",
  "section": "prompt_1",
  "word_count": 486,
  "character_count": 2841,
  "sentence_count": 29,
  "syllables": 762,
  "avg_words_per_sentence": 16.8,
  "flesch_reading_ease": 58.4,
  "flesch_kincaid_grade_level": 10.2,
  "automated_readability_index": 11.6,
  "flags": {"adverbs": 7, "passive_voice": 4, "hard_to_read": 6, "very_hard_to_read": 1, "complex_words": 41},
  "interpretation": {"flesch_reading_ease": "Fairly difficult (10th-12th grade)", "note": "Undergraduate-level prose; graduate statements usually target Plain English (60-69)."}
}
```

**get_compliance_report → success (UW HCDE, not yet ready)**:
```json
{
  "program_id": "uw_hcde_ms",
  "days_to_deadline": 64,
  "deadline_passed": false,
  "checks": [
    {"rule": "Prompt 1 and Prompt 2 present as headers", "pass": true, "detail": "Heading 'Prompt 1' at index 11; heading 'Prompt 2' at index 517."},
    {"rule": "Name and page number in page header", "pass": true, "detail": "Header 'kix.header.0' contains 'Kevin Chen' and a page-number field."},
    {"rule": "Prompt 1 within 600 words", "pass": true, "detail": "486 / 600 words."},
    {"rule": "Prompt 2 within 600 words", "pass": false, "detail": "671 / 600 words — over by 71."},
    {"rule": "Prompt 1 cites a resume experience from source material", "pass": true, "detail": "SourceQuote muse-findings-3 inserted at index 412."},
    {"rule": "No open comments or suggestions", "pass": false, "detail": "1 open comment (AAAAfQb3F8E); 0 open suggestions."}
  ],
  "ready_to_submit": false
}
```

**submit_statement → refusal (NOT_READY)**:
```json
{"error": {"code": "NOT_READY", "message": "Prompt 2 exceeds the 600-word limit by 71 words; 1 comment is still open."}}
```