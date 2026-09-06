# ClaimsFile — Claims-Administration Workspace

## 1. Direction

**ClaimsFile** is a claims-administration workspace where adjusters organize **field photos, signed forms, and file notes by claim number**, with tagging, search, and bulk-filing. It fills the document-centric gap between claims *intake/status* and claims *payments*: the workspace layer that exists in every real claims platform but is rarely modeled on its own.

The environment is a faithful fusion of two documented, real-world systems:
- **Guidewire ClaimCenter Cloud API** — claim lifecycle, notes, and documents semantics (`docs.guidewire.com/cloud/cc/202503/cloudapibf`, `docs.guidewire.com/cloud/cc/202503/apiref`)
- **Appian Connected Claims Workspace + Create Claim API + Upload Claim Document API** — the workspace feature surface (Documents tab, public/private visibility, claim tags, comment tagging, bulk update) and the intake/upload API contracts (`docs.appian.com/suite/help/26.7/cc-25.4.1.2`)

## 2. Overview

ClaimsFile models the core loop of claims administration: a **Claim** (identified by claim number) is the parent object; **Documents** (field photos, signed forms, estimates, letters) and **Notes** (free-form file notes) are always attached to it. Documents carry metadata (name, type, status, author, MIME, visibility) with contents optionally stored; Notes carry body, subject, topic, confidentiality, and **tags**. Claims carry **tags**, an assigned adjuster, flag, and a lifecycle (`draft → open → closed → reopened`). The workspace adds three capabilities on top of these resources: **search** (claims-v2 search, keyword search over documents and notes), **tagging** (claim tags and comment tags), and **bulk operations** (file many documents to a claim at once, bulk-update documents, bulk-update claims). Reference data (document types, note topics, statuses, closed outcomes, reopen reasons, tag catalog) is exposed through a typelist metadata endpoint.

The single most important rule, taken verbatim from Guidewire: *"Documents cannot exist on their own. They must be attached to a parent object… ClaimCenter documents are always attached to claims."* (Guidewire, Overview of documents). Everything in this environment flows from that: claims are created first, then documents and notes are filed to them.

## 3. Entities

### 3.1 Claim
**Purpose**: The parent container and organizing key; every document and note belongs to exactly one claim, addressed by claim number.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | server-assigned, e.g. `cc:37` | Resource identifier (Guidewire ids are `cc:N` style). |
| `claim_number` | string | unique, readonly | Public claim number. Draft numbers start with `999`, open numbers with `000` in base config (Guidewire, FNOL process). e.g. `000-12-345678`. |
| `status` | enum | `draft`, `open`, `closed`, `reopened`; default `open` | Claim lifecycle state (Guidewire FNOL process; GET /claims response shows `Open`, `Closed`, `Reopened`). |
| `title` | string | required | Claim title (Appian Create Claim API `title`). |
| `loss_type` | enum | LossType code, e.g. `auto`, `property`, `liability` | Type of loss (Guidewire `lossType`). |
| `loss_date` | date | required | Date of loss (Guidewire `lossDate`; Appian `lossDate`). |
| `loss_description` | text | required | Free-text loss description (Guidewire `lossDescription`; Appian `lossDescription`). |
| `reported_date` | datetime | server-set | When the claim was reported (Guidewire `reportedDate`). |
| `policy_number` | string | conditional (Appian: cannot combine with `claimType` in create) | Policy the claim is filed against (Guidewire `policyNumber`). |
| `claim_type` | enum | ClaimType code | Claim category code (Appian Create Claim API `claimType`, conditional). |
| `insured` | object | `{id, display_name}` | Named insured (Guidewire `insured{id,displayName}`). |
| `assigned_adjuster` | object | nullable; `null` while `draft` (Guidewire: draft claims are not assigned) | Assigned adjuster (Guidewire `assignedAdjuster`). |
| `assigned_group` | string | nullable | Group the claim routes to, e.g. `Auto1 - TeamA` (Guidewire claims-v2 `assignedGroup`). |
| `loss_location` | object | `{address_line1, address_line2, city, state, postal_code, country}` | Loss address (Appian Create Claim API `lossAddress*` fields). |
| `loss_amount` | object | `{currency, amount}` | Estimated loss amount (Appian Create Claim API `lossAmountCurrency`/`lossAmount`). |
| `total_incurred` / `total_paid` | decimal | default `0.00` | Financial totals shown on claims lists (Guidewire GET /claims response). |
| `flagged` | boolean | default `false` | Adjuster flag statement present (Guidewire claims-v2 `flagged`). |
| `tags` | string[] | default `[]` | Claim tags, manageable from the Summary view (Appian Workspace: "update the claim's data, assignees, watchers, and tags"). |
| `created_date` | datetime | server-set | Guidewire `createdDate`. |
| `closed_date` | date | nullable, set by close | Guidewire `closedDate`. |

### 3.2 Document
**Purpose**: A file in the claim file — field photo, signed form, estimate, letter, etc. Metadata lives on the Document; contents are optional (Guidewire: *"Documents can exist… with metadata but no contents… Documents cannot exist… with contents but no metadata"*).

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | server-assigned | e.g. `doc:11-31` (Guidewire docUID-style). |
| `claim_id` | string | required | Parent claim; documents are always attached to a claim. |
| `name` | string | required | Document name (Guidewire POST documents `name`). |
| `type` | enum | DocumentType code, required | Document type typecode (Guidewire `type` from `DocumentType`; Appian Document Type `API_CODE`). |
| `status` | enum | DocumentStatusType code, required; default `draft` | `draft`, `final` (Guidewire `status`; a `final` document cannot carry `pendingDocUID`). |
| `author` | string | optional | Metadata author (Guidewire: Document holds "author, MIME type, and status"). |
| `mime_type` | string | required when content uploaded | e.g. `image/jpeg`, `application/pdf`; unsupported MIME uploads error (Guidewire). |
| `content` | binary | optional | File contents; uploaded via FormData `content` part (Guidewire). |
| `doc_uid` | string | optional; mutually exclusive with `pending_doc_uid` | DMS identifier for already-stored documents (Guidewire docUID). |
| `pending_doc_uid` | string | optional; cannot combine with `doc_uid`, `content`, `dms=true`, or `status=final` | Pending-storage identifier (Guidewire pendingDocUID). |
| `dms` | boolean | default `false` | Whether the document is managed by a DMS (Guidewire). |
| `visibility` | enum | `public`, `private`; default `public` | "View public documents and private documents that you have access to" (Appian Workspace Documents tab). |
| `uploaded_date` | datetime | server-set | "document type, date, and the user who uploaded" (Appian Documents tab). |
| `uploaded_by` | object | server-set | Uploader user. |
| `size_bytes` | int | optional | File size when content stored. |

### 3.3 Note
**Purpose**: A free-form file note on a claim — *"a free-form record of the actions or thinking of a user or process"* (Guidewire, Notes). Notes are taggable, which gives the workspace its comment-tagging capability.

| Field | Type | Constraints / Default | Description |
|---|---|---|---|
| `id` | string | server-assigned | Guidewire note id, e.g. `cc:101`. |
| `claim_id` | string | required | Parent claim (Guidewire: "a note can be attached to a claim"). |
| `body` | text | **required** (Guidewire: "The only field required for a note is body") | The note text. |
| `subject` | string | nullable | Optional subject (Guidewire). |
| `topic` | enum | NoteTopicType code; default `general` | Note topic type (Guidewire: default `general`). |
| `confidential` | boolean | default `false` | Whether the note is confidential (Guidewire). |
| `security_type` | enum | NoteSecurityType code; nullable | The note's security type (Guidewire). |
| `related_to` | object | nullable `{id, type}` | Child object the note relates to — Exposure, ClaimContact, service request (Guidewire `relatedTo`). |
| `tags` | string[] | default `[]` | Internal, hidden tags for comments, e.g. `investigation`, `coverage`, `settlement` (Appian comment tagging). |
| `author` | object | server-set | Creating user. |
| `created_time` / `updated_time` | datetime | server-set | Timestamps. |

### 3.4 Tag
**Purpose**: A workspace-level label vocabulary. Tags are applied to **claims** (Appian: claims have tags) and **notes** (Appian: comments have internal tags). The tag catalog is a reference table and can be listed with usage counts.

| Field | Type | Constraints | Description |
|---|---|---|---|
| `name` | string | unique, lowercase code | e.g. `investigation`, `coverage`, `settlement` (Appian examples). |
| `scope` | enum | `claim`, `note`, `all` | Which entity the tag is valid for. |
| `description` | string | optional | Display text. |
| `usage_count` | int | computed | Number of claims/notes carrying the tag (for filtering). |

### 3.5 User (adjuster)
**Purpose**: Lightweight identity for `assigned_adjuster`, `uploaded_by`, and `author`. Seed with the documented example `Andy Applegate` and group `Auto1 - TeamA` (Guidewire claims-v2 response examples).

| Field | Type | Constraints | Description |
|---|---|---|---|
| `id` | string | unique | e.g. `demo_sample:1` (Guidewire id style). |
| `display_name` | string | required | e.g. `Andy Applegate`. |
| `group` | string | optional | e.g. `Auto1 - TeamA` (Guidewire `assignedGroup`). |

## 4. Tools

All tools use JSON:API-style envelopes as documented by Guidewire (`{"data":{"attributes":{...}}}` for requests; `{"data": [...]}` or `{"data": {...}}` for responses; list endpoints return `data`, `total`, `pageNumber`, `pageSize`). Error bodies carry an `errorCode` plus `userMessage` (Guidewire style) and/or Appian error codes (`MISSING_REQUIRED_FIELD`, `INVALID_CODE`, `DATA_INTEGRITY_VIOLATION`, `DATABASE_LENGTH_VIOLATION`).

**Selected surface: 22 tools.** Excluded as peripheral to the document workspace: payments/reserves, exposures, service requests, activities, FNOL wizard multi-step submission, claim archiving, contact management, and policy lifecycle.

### 4.1 Claim operations

**1. `create_claim`** — Core use case: claims intake (FNOL).
- Parameters: `title` (string, req), `loss_date` (date, req), `loss_description` (text, req), `loss_location` (object, req: `address_line1` req, `address_line2` opt, `city` req, `state` req, `postal_code` req, `country` req), `loss_amount` (object, req: `currency` req, `amount` req), `related_parties` (array of `{entity_type, name, role_types[], phone_number?, email?}`, req), `policy_number` (string, conditional), `claim_type` (code, conditional), `loss_type` (code, opt).
- Behavior: Creates a claim. Per Appian Create Claim API contract (`ccm-claim-create`), required fields are validated; `claimType` and `policyNumber` cannot both be sent; a `policyNumber` that does not match a seeded policy, or a `state` that does not match `country`, raises `DATA_INTEGRITY_VIOLATION`. A complete claim is created **open** and routed/assigned (Appian: FNOL routes claims to the adjuster queue).
- Returns: the created claim (status `open`, claim number `000-…`). Errors: 400 with Appian error codes; 404 policy not found (Guidewire FNOL "Policy not found").

**2. `get_claim`** — Verify a claim by id or number.
- Parameters: `claim_id` (string, req; accepts `cc:N` or claim number).
- Returns: full claim (Guidewire GET /claims/{claimId} shape). Errors: 404 not found.

**3. `list_claims`** — Browse/filter claims.
- Parameters: `status` (enum), `claim_number` (string), `policy_number` (string), `loss_date_from` (date), `loss_date_to` (date), `tag` (string), `adjuster` (string), `page_size` (int, default 25), `page_number` (int, default 1).
- Behavior: Guidewire GET /claims filter surface (`status`, `policyNumber`, `claimNumber`, `lossDateFrom`, `lossDateTo`, `pageSize`, `pageNumber`) plus workspace filters `tag`/`adjuster` (Appian Claims page filters). Returns paginated claims list, sorted by claim number.
- Returns: `{data: [claim summary], total, pageNumber, pageSize}`.

**4. `search_claims`** — Find claims by identifiers/names.
- Parameters: `claim_number` (string), `policy_number` (string), `first_name` (string), `last_name` (string), `company_name` (string), `name_search_type` (code, default `claimant`), `tax_id` (string).
- Behavior: Guidewire POST `/claim/v1/search/claims-v2`. At least one of `claimNumber`, `policyNumber`, `firstName`+`lastName`, `companyName`, `taxId` must be provided; `companyName` cannot be combined with `firstName`/`lastName`. Searching with no parameters returns the documented error message: `Please specify Claim #, Policy #, any Contact field, Assigned To Group, Assigned To User, Created By, Cat #, VIN or License Plate`. `name_search_type` ∈ `addinsured`, `any`, `claimant`, `insured` (ClaimSearchNameSearchType).
- Returns: `{count, data:[{attributes:{adjusterName, assignedGroup, claimId, claimNumber, claimants[], flagged, insuredName, lossDate, paid, policyNumber, remainingReserves, status}}]}` (Guidewire claims-v2 shape).

**5. `update_claim`** — Update assignee, flag, tags, description.
- Parameters: `claim_id` (req), `assigned_adjuster` (string id), `flagged` (bool), `tags` (string[]), `title` (string), `loss_description` (text).
- Behavior: PATCH semantics; modeled on the Appian Summary tab ("update the claim's data, assignees, watchers, and tags"). `tags` replaces the full tag set.
- Returns: updated claim.

**6. `close_claim`** — Lifecycle: close.
- Parameters: `claim_id` (req), `closed_outcome` (code: `completed`, `duplicate`).
- Behavior: Guidewire POST `/claim/v1/claims/{claimId}/close`; body `{"data":{"attributes":{"closedOutcome":{"code":"completed"}}}}`. Sets status `closed` and `closed_date`. (Guidewire's base-config rule that a claim cannot close with open exposures is noted but not modeled — exposures are out of scope.)
- Errors: 422/400 if the claim is not open/reopened.

**7. `reopen_claim`** — Lifecycle: reopen.
- Parameters: `claim_id` (req), `note` (string, opt), `reason` (code: `mistake`, `paymentdenied`, `supplemental_loss`, `new_information`).
- Behavior: Guidewire POST `/claim/v1/claims/{claimId}/reopen`; body may include `note` (string) and `reason` from `ClaimReopenedReason` (`mistake`, `paymentdenied` documented). Sets status `reopened`.

### 4.2 Document operations

**8. `upload_document`** — File a photo/form to a claim.
- Parameters: `claim_id` (req), `name` (req), `type` (DocumentType code, req), `status` (DocumentStatusType code, default `draft`), `content` (binary, opt), `mime_type` (string, required with content), `author` (opt), `doc_uid` (opt), `pending_doc_uid` (opt), `dms` (bool, default false), `visibility` (enum, default `public`).
- Behavior: Guidewire POST `/claim/v1/claims/{claimId}/documents` (FormData `metadata` + `content`; also accepts metadata-only JSON). Appian Upload Claim Document API contract: path `ccm-claim-upload-document/<claimId>/<documentType>`, header `Content-Type: binary`, optional `Appian-Document-Name`. Validations (Guidewire): `content` without `metadata` → error; unsupported MIME → error; both `docUID`+`pendingDocUID` → error; `docUID`/`pendingDocUID` with `content` → error; `dms=true` with `pendingDocUID` → error; `status=final` with `pendingDocUID` → error.
- Returns: created Document. Errors: 400 `MISSING_REQUIRED_FIELD`/`INVALID_CODE`/`DATA_INTEGRITY_VIOLATION` (invalid claim id).

**9. `list_documents`** — Claim's documents tab.
- Parameters: `claim_id` (req), `type` (code), `status` (code), `visibility` (enum), `uploaded_by` (string).
- Behavior: Guidewire claim documents listing; Appian Documents tab ("document type, date, and the user who uploaded… public and private documents").
- Returns: `{data: [document summaries]}`.

**10. `get_document`** — Fetch document metadata (+ content if stored).
- Parameters: `document_id` (req), `include_content` (bool, default false).
- Returns: full Document; content returned when stored and `include_content=true`.

**11. `update_document`** — Correct/advance metadata.
- Parameters: `document_id` (req), `name`, `type` (code), `status` (code; `draft → final`), `visibility`, `doc_uid`, `pending_doc_uid`.
- Behavior: PATCH semantics; docUID changes supported (Guidewire: "Cloud API also supports the ability to change docUIDs in PATCHes"). The `final` + `pendingDocUID` conflict is enforced on update too.

### 4.3 Note operations

**12. `create_note`** — Take a file note.
- Parameters: `claim_id` (req), `body` (text, **req**), `subject` (opt), `topic` (code, default `general`), `confidential` (bool, default false), `security_type` (code), `related_to` (`{id, type}`, opt), `tags` (string[], default `[]`).
- Behavior: Guidewire POST `/claim/v1/claims/{claimId}/notes` — the only required field is `body`; `topic` defaults to `general`; `confidential` defaults to `false`. `tags` implements Appian comment tagging ("Internal, hidden tags for comments that allow filtering").
- Returns: created Note.

**13. `list_notes`** — Claim's file notes.
- Parameters: `claim_id` (req), `include_body` (bool, default **false** — Guidewire: list endpoints omit `body` by default because of payload size; use `?fields=body`), `topic` (code), `tag` (string), `author` (string).
- Returns: `{data: [notes without body unless requested]}`.

**14. `get_note`** — Retrieve one note with body.
- Parameters: `note_id` (req).
- Behavior: Guidewire GET `/common/v1/notes/{noteId}`; returns `body` by default (per docs, this endpoint returns the `body` field).

**15. `update_note`** — Correct a note.
- Parameters: `note_id` (req), `body`, `subject`, `topic`, `confidential`, `tags`.
- Returns: updated Note.

### 4.4 Tag operations

**16. `list_tags`** — Browse the tag catalog.
- Parameters: `scope` (enum: `claim`, `note`, `all`; default `all`), `search` (substring on name).
- Behavior: Returns tag catalog with usage counts — supports the Appian filtering-by-tag behavior. Also discoverable through `get_typelist("ClaimTag")`.
- Returns: `{data: [{name, scope, description, usage_count}]}`.

### 4.5 Search operations

**17. `search_documents`** — Keyword search across claim files.
- Parameters: `query` (text, opt), `claim_number` (string, opt), `claim_id` (opt), `type` (code), `status` (code), `visibility` (enum), `page_size`/`page_number`.
- Behavior: Workspace keyword search over document name/type, filterable by claim; Appian Workspace keyword search + filters.
- Returns: `{data: [document summaries], total}`.

**18. `search_notes`** — Keyword search across file notes.
- Parameters: `query` (text, opt), `claim_number` (opt), `claim_id` (opt), `topic` (code), `tag` (string), `author` (string), `page_size`/`page_number`.
- Behavior: Searches note body/subject; tag filter supports Appian comment-tag filtering. Body snippets returned.
- Returns: `{data: [{id, claim_id, claim_number, subject, topic, body_snippet, tags, author, created_time}], total}`.

### 4.6 Bulk operations

**19. `bulk_file_documents`** — Bulk-filing: file many photos/forms to one claim in a single call.
- Parameters: `claim_id` (req), `documents` (array of upload objects: `{name, type, status?, content?, mime_type?, visibility?}`, 1–100), `default_visibility` (enum, default `public`).
- Behavior: The core "bulk-filing" capability. Each item follows the `upload_document` contract (Appian Upload Claim Document API per-document semantics), executed as a batch on the workspace (Appian Workspace bulk update behavior; Box claims-evidence bulk upload pattern). Per-item validation failures do not roll back the batch.
- Returns: `{data: {filed: [{document_id, name, claim_id}], failures: [{index, name, error_code, message}]}}`.

**20. `bulk_update_documents`** — Bulk-update document metadata.
- Parameters: `document_ids` (string[], req), `updates` (`{type?, status?, visibility?}`).
- Behavior: Appian bulk-update pattern applied to documents (set type/status/visibility across a selection).
- Returns: `{data: {updated: [document ids], failures: [{document_id, error}]}}`.

**21. `bulk_update_claims`** — Bulk-update claims.
- Parameters: `claim_ids` (string[], req), `updates` (`{assigned_adjuster?, tags?, flagged?, title?}`).
- Behavior: Appian bulk update — "select and edit multiple claims at once. Modify the claim details like the assigned group or user, priority, due date, watchers, and more."
- Returns: `{data: {updated: [claim ids], failures: [...]}}`.

### 4.7 Reference operations

**22. `get_typelist`** — Retrieve reference/typecode data.
- Parameters: `typelist_name` (enum: `DocumentType`, `DocumentStatusType`, `NoteTopicType`, `NoteSecurityType`, `ClaimStatus`, `ClaimClosedOutcomeType`, `ClaimReopenedReason`, `ClaimSearchNameSearchType`, `LossType`, `ClaimTag`), `include_retired` (bool, default false).
- Behavior: Guidewire Common API GET `/common/v1/typelists/{typelistName}` — returns non-retired typecodes by default; `?includeRetired=true` adds retired ones; typekey filters are documented but only used here for `DocumentType` (no filter params exposed).
- Returns: `{data: [{code, name, description, priority, sort_order, retired}]}`.

## 5. State & Rules

**Claim lifecycle** (Guidewire FNOL process; Closing claims; Reopening):
1. `draft` — saved but not yet in adjudication; claim number starts `999`; **not assigned** to any user; cannot be closed. (Seeded demo claims show this state.)
2. `open` — enough information to enter adjudication; claim number starts `000`; assigned to an adjuster; created by `create_claim`.
3. `closed` — set only by `close_claim`; records `closed_date` and `closed_outcome`.
4. `reopened` — set by `reopen_claim` (requires `closed`); requires a `reason`/`note`. A reopened claim can be closed again.
5. Transitions allowed: `open → closed`, `closed → reopened`, `reopened → closed`, `draft → open` (system). Any other transition is rejected.

**Claim number rules** (Guidewire FNOL process): draft numbers start with `999`; open numbers start with `000`; numbers are unique and read-only after creation.

**Document rules** (Guidewire, Overview of documents + POSTing documents):
- A document **must** be attached to a claim at creation; it cannot exist standalone, and it cannot have contents without metadata.
- Metadata-only documents are allowed (physical paper tracked by the insurer, or documents already in the DMS referenced by `doc_uid`).
- `doc_uid` and `pending_doc_uid` are mutually exclusive; neither may be set when `content` is uploaded; `pending_doc_uid` cannot be set with `dms=true` or with `status=final`.
- `status` transitions: `draft → final` (final documents are the executed/approved record).
- Unsupported MIME types are rejected at upload.

**Note rules** (Guidewire, Creating claim notes):
- `body` is the only required field; `topic` defaults to `general`; `confidential` defaults to `false`.
- Notes are attached to the parent claim by default; `related_to` may point at a child object (Exposure/ClaimContact/service request) when present.
- List endpoints omit `body` by default (potentially-large endpoint); `get_note` returns it.

**Tagging rules** (Appian Workspace + comment tagging):
- Claims and notes carry tags; tags must exist in the `ClaimTag` reference table (new tags can be added to the catalog by an admin-style `list_tags`-visible mechanism — in this environment tags are seeded and editable via `update_claim`/`update_note` which replace the full set).
- Tags are internal (not shown to insureds) — Appian: "Internal, hidden tags for comments."

**Bulk rules** (Appian Workspace bulk update):
- Bulk operations are atomic per item, not per batch: failures are reported per item without rolling back successful items.

**Search rules** (Guidewire, Searching for active and archived claims):
- `search_claims` requires at least one identifier (`claimNumber` | `policyNumber` | `firstName`+`lastName` | `companyName` | `taxId`); `companyName` cannot be combined with person-name fields; empty searches are rejected with the documented message.
- `name_search_type` default is `claimant`.

**Cross-entity rule**: closing a claim in base-config Guidewire is blocked while open exposures exist; this environment scopes to documents/notes, so `close_claim` requires only that status is `open` or `reopened`. The exposure rule is documented here as intentionally out of scope.

## 6. Reference Data

Seed ~15 claims (mix of `open`/`closed`/`reopened`/one `draft` with a `999-` number), 6 adjusters (including `Andy Applegate`, group `Auto1 - TeamA`), and representative documents/notes. Lookup tables:

**DocumentType** (Guidewire `DocumentType` typelist; `letter_received` is documented in POSTing documents; the rest are representative of the typelist and of Appian's Document Type reference table, e.g. `Address Proof`):

| code | name |
|---|---|
| `letter_received` | Letter Received (documented) |
| `letter_sent` | Letter Sent |
| `email_received` | Email Received |
| `email_sent` | Email Sent |
| `photo` | Field Photo |
| `estimate` | Repair Estimate |
| `invoice` | Invoice |
| `signed_form` | Signed Form |
| `proof_of_loss` | Proof of Loss |
| `police_report` | Police Report |
| `medical_report` | Medical Report |
| `memo` | Memo |
| `notice` | Notice |
| `other` | Other |

**DocumentStatusType** (Guidewire): `draft`, `final` (Document schema: "such as draft or approved").

**NoteTopicType** (Guidewire CC AppGuide: "typecodes with names like First notice of loss, Coverage, and Medical issues, Litigation, Denial, and General"): `first_notice_of_loss`, `coverage`, `medical_issues`, `litigation`, `denial`, `general`.

**NoteSecurityType** (Guidewire; `public` documented in note example): `public`, `private`, `confidential`, `internal`.

**ClaimStatus** (Guidewire FNOL + GET /claims): `draft`, `open`, `closed`, `reopened`.

**ClaimClosedOutcomeType** (Guidewire Closing claims: "such as `completed` or `duplicate`"): `completed`, `duplicate`, `settled`, `withdrawn`.

**ClaimReopenedReason** (Guidewire Reopening: "such as `mistake` or `paymentdenied`"): `mistake`, `paymentdenied`, `supplemental_loss`, `new_information`.

**ClaimSearchNameSearchType** (Guidewire): `addinsured`, `any`, `claimant`, `insured`.

**LossType** (Guidewire business-line-metadata uses codes like `GL`/`PR`; representative): `auto`, `property`, `liability`, `workers_comp`, `marine`, `other`.

**ClaimTag** (Appian comment tagging examples `investigation`, `coverage`, `settlement` + representative workspace tags):

| name | scope | description |
|---|---|---|
| `investigation` | note | Investigation notes (Appian example) |
| `coverage` | note | Coverage analysis notes (Appian example) |
| `settlement` | note | Settlement discussions (Appian example) |
| `follow_up` | claim, note | Needs follow-up |
| `payment` | claim, note | Payment-related |
| `subrogation` | claim, note | Recovery/subrogation |
| `litigation` | claim, note | In litigation |
| `medical` | claim, note | Medical/injury |
| `fraud_review` | claim, note | SIU/fraud review |
| `salvage` | claim, note | Salvage recovery |

**MIME types allowed at upload**: `image/jpeg`, `image/png`, `image/heic`, `application/pdf`, `application/msword`, `application/vnd.openxmlformats-officedocument.wordprocessingml.document`, `text/plain`.

**Users**: Andy Applegate (Auto1 - TeamA), Maria Chen (Auto1 - TeamA), David Ortiz (Property TeamB), Priya Nair (Property TeamB), Sam Whitfield (SIU), Janet Kim (FNOL Intake).

## 7. Response Examples

All shapes below are reproduced from the cited sources with example values filled in.

**GET /claims (list)** — Guidewire GET /claims response contract (api-evangelist ClaimCenter Postman collection), paginated:
```json
{
  "data": [
    {
      "id": "cc:33",
      "claimNumber": "000-12-345678",
      "status": "Open",
      "lossType": "auto",
      "lossDate": "2024-03-29",
      "lossDescription": "Rear-end collision at intersection",
      "reportedDate": "2024-03-29T19:48:24.983Z",
      "policyNumber": "4775949863-02",
      "insured": { "id": "cc:101", "displayName": "Bill Kinman" },
      "assignedAdjuster": { "id": "demo_sample:1", "displayName": "Andy Applegate" },
      "totalIncurred": 1321.30,
      "totalPaid": 1034.58,
      "exposures": [],
      "createdDate": "2024-03-29T13:36:33.161Z",
      "closedDate": null
    }
  ],
  "total": 1,
  "pageNumber": 1,
  "pageSize": 25
}
```
(Shape from the "Claims list returned" response in the Guidewire ClaimCenter Postman collection; values illustrative.)

**POST /claim/v1/claims/cc:102/notes (create note)** — Guidewire Creating claim notes, verbatim contract:
```json
{
  "data": {
    "attributes": {
      "body": "The insured's last name, Cahill, is pronounced 'KAH-hill', not 'KAY-hill'.",
      "confidential": false,
      "securityType": { "code": "public" },
      "subject": "Pronunciation note",
      "topic": { "code": "general" },
      "tags": ["coverage", "follow_up"]
    }
  }
}
```
(`body` required; `topic` default `general`; `confidential` default `false` — Guidewire Creating claim notes. `tags` is the Appian comment-tagging addition.)

**POST /claim/v1/claims/cc:102/documents (upload document)** — Guidewire POSTing documents, verbatim contract:
```
POST /claim/v1/claims/cc:102/documents
METADATA: { "data": { "attributes": {
  "name": "Property Assessment Report",
  "status": { "code": "draft" },
  "type": { "code": "letter_received" }
} } }
CONTENTS: <contents of "Property Assessment Report.pdf" file>
```
(Documents with content already in the DMS instead send `"docUID": "doc:11-31"` and no content; physical paper tracked without content sends metadata only with `"status": {"code": "final"}`.)

**POST /claim/v1/search/claims-v2 (search claims)** — Guidewire Searching for active and archived claims, verbatim response example:
```json
{
  "count": 1,
  "data": [
    {
      "attributes": {
        "adjusterName": "Andy Applegate",
        "assignedGroup": "Auto1 - TeamA",
        "claimId": "cc:50",
        "claimNumber": "235-53-425891",
        "claimants": ["Bill Kinman"],
        "flagged": true,
        "futurePayments": { "amount": "0.00", "currency": "usd" },
        "insuredName": "Bill Kinman",
        "lossDate": "2021-02-28T00:00:00.000Z",
        "paid": { "amount": "0.00", "currency": "usd" },
        "policyNumber": "4775949863-02",
        "remainingReserves": { "amount": "0.00", "currency": "usd" },
        "status": { "code": "open", "name": "Open" }
      }
    }
  ]
}
```
Request minimum payload (verbatim): `{ "data": { "attributes": { "policyNumber": "54-123456" } } }`. Empty search error (verbatim): `Please specify Claim #, Policy #, any Contact field, Assigned To Group, Assigned To User, Created By, Cat #, VIN or License Plate`.

**POST /claim/v1/claims/{claimId}/close** — Guidewire Closing claims, verbatim:
```json
{ "data": { "attributes": { "closedOutcome": { "code": "completed" } } } }
```
**POST /claim/v1/claims/{claimId}/reopen** — verbatim request body: `None`; optional body: `{"data":{"attributes":{"note":"string","reason":{"code":"mistake"}}}}`.

**GET /common/v1/typelists/{typelistName}** — Guidewire Typelist metadata pattern (shape generalized from the endpoint docs):
```json
{
  "data": [
    { "code": "letter_received", "name": "Letter Received", "description": "Letter received from a party", "priority": -1, "sortOrder": 1, "retired": false },
    { "code": "photo", "name": "Field Photo", "description": "Photograph taken during the field inspection", "priority": -1, "sortOrder": 2, "retired": false }
  ]
}
```

**Appian error envelope** — used by `create_claim` / `upload_document` / `bulk_file_documents` (Appian Upload Claim Document API Possible Responses):
```json
{
  "status": 400,
  "errorCode": "INVALID_CODE",
  "message": "The field that had an invalid value will be provided",
  "field": "documentType"
}
```
Codes: `MISSING_REQUIRED_FIELD`, `INVALID_CODE`, `DATA_INTEGRITY_VIOLATION`, `DATABASE_LENGTH_VIOLATION` (Appian Create Claim API). Guidewire system errors use `{"status": 400, "errorCode": "com.guidewire.pl.modules.rest.framework.v1.exceptions.OperationNotCurrentlyAllowedException", "userMessage": "The operation is not currently allowed for this resource"}` (documented in Searching for active and archived claims).

**bulk_file_documents response** (workspace batch; per-item failure semantics from Appian error codes):
```json
{
  "data": {
    "filed": [
      { "document_id": "doc:11-31", "name": "IMG_2041_front.jpg", "claim_id": "cc:33" },
      { "document_id": "doc:11-32", "name": "Signed_Proof_of_Loss.pdf", "claim_id": "cc:33" }
    ],
    "failures": [
      { "index": 2, "name": "IMG_2043.heic", "error_code": "DATA_INTEGRITY_VIOLATION", "message": "Unsupported MIME type" }
    ]
  }
}
```

## Source Citations

- Guidewire Cloud API Documentation / ClaimCenter API reference — https://docs.guidewire.com/cloud/cc/202503/apiref/
- Guidewire ClaimCenter Cloud API Consumer Guide (Business Flow Guide) — https://docs.guidewire.com/cloud/cc/202507/cloudapibf
- Overview of documents — https://docs.guidewire.com/cloud/cc/202503/cloudapibf/cloudAPI/topics/141-Framework/02_documents/c_overview-of-documents.html
- POSTing documents — https://docs.guidewire.com/cloud/cc/202503/cloudapibf/cloudAPI/topics/141-Framework/02_documents/c_POSTing-documents.html
- Notes — https://docs.guidewire.com/cloud/cc/202511/cloudapibf/cloudAPI/topics/141-Framework/03_notes/c_notes.html
- Creating claim notes — https://docs.guidewire.com/cloud/is/202603/cloudapibf/cloudAPI/Framework/notes/c_creating-notes-ClaimCenter.html
- The FNOL process in ClaimCenter — https://docs.guidewire.com/cloud/cc/202507/cloudapibf/cloudAPI/topics/111-CCFNOL/01-executing-FNOL/c_the-FNOL-process-in-ClaimCenter.html
- Closing claims / Reopening — https://docs.guidewire.com/cloud/cc/202411/cloudapibf/cloudAPI/topics/111-CCFNOL/02-claims/c_closing_claims.html
- Searching for active and archived claims — https://docs.guidewire.com/cloud/cc/202503/cloudapibf/cloudAPI/topics/111-CCFNOL/02-claims/c_searching-for-active-and-archived-claims.html
- Typelist metadata — https://docs.guidewire.com/cloud/cc/202507/cloudapibf/cloudAPI/topics/141-Framework/11_typelist-metadata/c_typelist_metadata.html
- Document schema / DocumentType / DocumentStatusType — https://docs.guidewire.com/cloud/cc/202511/apiref/generated/Common%20API/schemas/Document/
- Guidewire ClaimCenter Postman Collection (response bodies for GET /claims, GET /claims/{claimId}, POST /fnol) — https://github.com/api-evangelist/guidewire/blob/main/collections/guidewire-claimcenter.postman_collection.json
- Appian Connected Claims Overview — https://docs.appian.com/suite/help/26.6/cc-25.4.1.2/cc-connected-claims-overview.html
- Appian Connected Claims Workspace Overview — https://docs.appian.com/suite/help/26.6/cc-25.4.1.2/cc-workspace-overview.html
- Appian Create Claim API — https://docs.appian.com/suite/help/26.7/cc-25.4.1.2/cc-setup-create-claim-via-api.html
- Appian Upload Claim Document API — https://docs.appian.com/suite/help/26.6/cc-25.4.1.2/cc-setup-upload-claim-document-via-api.html