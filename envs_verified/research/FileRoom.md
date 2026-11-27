1. **Direction** — FileRoom: the records clerk's client-folder document registry for Ridgeline Project Office (Fort Collins, Colorado), filling the missing "document filed into a client engagement folder at a numbered, checksummed version" gap between the correspondence console that receives the signed letter and the channel/board/wiki members that must cite the filed document.

2. **Overview**
   One signed-in operator (the records clerk) works a folder tree per client engagement, records an incoming client document against the message and attachment references the correspondence coordinator hands over, files it as numbered, immutable document versions carrying SHA-256 checksum, page count, file size and received date, and serves the document reference plus folder path that the channel reply, the task card, the wiki block and the meeting agenda cite. The connected workflow is (a) **file the signed scope-change letter TAM-SC-014 into `Tamarack Utilities/MP-2026/Contracts/Scope changes` as document version 1** and (b) **keep that filing trustworthy afterwards** — correct a mis-keyed page count or received date, re-file a clearer scan as version 2 with version 1 still readable, move a misfiled document to the right folder, and void a document (for example when the client withdraws the letter) without losing the reference anyone already cited.

   **Basis and limitation.** No vendor product is named for this member, so no vendor API contract is being reproduced. The business basis is a records-management/ECM filing registry; the closest *documented* API semantics are Google Drive API v3 (files, folders via `parents`, monotonic `version`, `revisions` resources, `q` search, `fields` masking, `nextPageToken` pagination, and the standard error envelope), documented in Google's "Drive API v3 — Files and folders", "Manage file revisions", "Search for files and folders" and "Handle API errors" guides. Microsoft Graph driveItem/versions (`parentReference.path`, `file.hashes.sha256Hash`, numbered version labels with restore) is an equivalent documented basis and is **not** adopted here; nothing below mixes the two. Everything a records office needs and Drive does not model — page count, received date as an America/Denver calendar date, document type, a client letter reference, a stable document reference, an engagement-scoped folder path string, and an immutable version chain that never prunes — is a **local adaptation** and is labelled as such.

   **Scope.** Folders, documents, versions, version corrections, moves, voids, checksum verification and the read handoff. **Excluded:** the email thread itself (MailDesk owns message/thread/attachment references), the channel reply and decision messages (ChannelDesk), the board task (TaskBoard), the wiki page (WikiSpace), the meeting booking (MeetingDesk), and any approval of a scope change — FileRoom files and describes a document, it never decides that a change is approved or that work moves.

3. **Entities**

   - **ClientEngagement** — the client account whose folder tree this registry holds. Fields: `engagement_code` (the shared handle, e.g. `MP-2026`; validated uppercase-2-letters + hyphen + 4 digits), `client_name` (`Tamarack Utilities`), `engagement_name` (`Meter Portal Rollout`), `status` (`ACTIVE` | `CLOSED`), `created_at`. Owned locally; the code is the shared matching key and must be stored exactly as received. Opening: `Tamarack Utilities / MP-2026 / Meter Portal Rollout` exists and is `ACTIVE`; one or two other client engagements exist with their own folder trees so discovery by client name is a real search.
   - **ClientFolder** — a node in one engagement's tree. Fields: `folder_id`, `engagement_code`, `name`, `parent_folder_id` (null at the engagement root), `folder_path` (derived, slash-joined, unique per engagement, e.g. `Tamarack Utilities/MP-2026/Contracts/Scope changes`), `status` (`ACTIVE` | `ARCHIVED`), `created_at`. The **folder path is the value the clerk hands downstream** ("MP-2026 / Contracts / Scope changes"). Seeded standard structure per engagement: `<Client>/<Code>`, `.../Contracts`, `.../Contracts/Scope changes`, `.../Correspondence`, `.../Deliverables`, `.../Meetings`. Folders are reference data for filing; no folder-creation workflow is required by this case, though a create/archive capability is harmless.
   - **CorrespondenceReference** (mirrored, read-only peer fact) — the correspondence coordinator's handoff, recorded so that "FileRoom never guesses between the signed letter and the earlier unsigned draft" is enforceable inside one environment. Fields: `correspondence_reference` (local id), `message_reference` and `attachment_reference` (opaque MailDesk values, stored verbatim), `subject_label`, `sender_name`, `client_name`, `engagement_code`, `client_document_number` (`TAM-SC-014` as stated by the coordinator), `received_at` (instant, e.g. `2026-07-17T15:12:00-06:00`), `received_date` (the America/Denver calendar date, `2026-07-17`), `attachment_file_name` (`TAM-SC-014.pdf`), `attachment_content_type`, `attachment_size_bytes`, `handoff_note`, `recorded_at`, `supersedes_correspondence_reference` (used when a later message in the same thread corrects or withdraws the handoff). FileRoom never infers that an attachment is "the signed one"; the coordinator's handoff is the only admission ticket for a filing.
   - **DocumentRecord** — the registry's own document identity and what downstream members cite. Fields: `document_reference` (local, stable, resolvable after void), `engagement_code`, `folder_id` + `folder_path` (current location), `title` (e.g. `Scope change letter TAM-SC-014 — batch reconciliation to Sprint 12`), `document_type_code` (closed catalogue), `client_document_number` (`TAM-SC-014`), `document_date` (`2026-07-17`, date on the letter), `effective_date` (`2026-07-20`, optional), `status` (`DRAFT` | `FILED` | `VOID`), `current_version_number`, `current_version` summary (file name, content type, size, page count, checksum, received date, filed_at), `first_filed_at`, `filed_by`, `source_message_reference` / `source_attachment_reference` (from version 1), `supersedes_document_reference` (optional link to an earlier filed document this one replaces, e.g. a previously filed unsigned draft), `voided_at`, `void_reason_code`, `void_note`, `superseded_by_document_reference`, `created_at`. Only `FILED` documents appear in a folder listing and in the handoff read.
   - **DocumentVersion** — immutable; one per re-file. Fields: `document_reference`, `version_number` (1..n, contiguous, never reused), `file_name`, `content_type`, `size_bytes` (> 0), `page_count` (integer ≥ 1), `checksum_algorithm` (`SHA-256`), `checksum_value` (64 lowercase hex characters), `received_date` (America/Denver calendar date), `filed_at` (instant, America/Denver), `filed_by`, `filed_note`, `source_message_reference`, `source_attachment_reference`, `replaces_version_number` (null for version 1), `superseded_by_version_number` (set when a later version is added), `voided_at` / `void_reason_code` (version-level retirement only if a version itself is withdrawn; the document-level void is the normal path). A version's checksum, page count, size and received date are never edited in place.
   - **DocumentEvent** — append-only trail: `event_id`, `document_reference`, `event_type` (`DRAFT_REGISTERED`, `VERSION_ADDED`, `DOCUMENT_FILED`, `METADATA_CORRECTED`, `DOCUMENT_MOVED`, `CHECKSUM_VERIFIED`, `CHECKSUM_MISMATCH`, `DOCUMENT_VOIDED`, `DRAFT_DISCARDED`, `CORRESPONDENCE_RECORDED`), `occurred_at`, `actor`, `field_name`, `previous_value`, `new_value`, `note`.
   - **FolderListing** (derived, not stored) — for one folder: the `FILED` documents with title, type, `client_document_number`, current version number, page count, checksum, received date, filed_at, `document_reference`, and folder path; voided and draft documents are excluded from the listing but remain readable through `get_document`.

4. **Tools** — described as capabilities; local names, signatures, defaults and envelopes are Draft's choice.

   **Discovery / prerequisite reads**
   - Read the closed catalogues plus the clock context (America/Denver, current instant `2026-07-20T15:00:00Z` = 09:00 MDT) so every code and date is validated against one source.
   - List/search client engagements and their folders by client name or `engagement_code`, returning `folder_id` and `folder_path`, so the clerk can find `Tamarack Utilities/MP-2026/Contracts/Scope changes` without knowing an internal id.
   - Read one folder as a listing (documents currently filed, with current-version summaries) — the surface that must show the signed letter after step 2 and must *not* show it at 09:00 on 20 July.
   - Search documents across the registry by `engagement_code`, `folder_path` (exact or prefix), `document_type_code`, `client_document_number`, `status`, checksum value, `source_message_reference` / `source_attachment_reference`, and received-date window, with `limit`/`offset` and a total count. This is how the clerk confirms the letter is not yet filed and how duplicate scans are found.

   **Writes (the workflow)**
   - **Record the correspondence handoff** — accept the coordinator's `message_reference`, `attachment_reference`, `client_document_number`, sender, `received_at`, attachment file name/type/size and engagement code; store them verbatim; re-recording the same `message_reference` + `attachment_reference` is an idempotent refresh, and a later message that corrects or withdraws the handoff is recorded as a new `CorrespondenceReference` that supersedes the earlier one. Refuse when `engagement_code` is unknown, when `received_at` is later than the current instant, or when `received_date` does not equal the America/Denver calendar date of `received_at`.
   - **Register a document draft** — create the `DocumentRecord` in `DRAFT` against a recorded `attachment_reference`, with folder, title, `document_type_code`, `client_document_number`, `document_date`, `effective_date` and version-1 file facts (file name, content type, size, page count, checksum, received date). Refuse when the `attachment_reference` was never recorded for that engagement, when it is already attached to a different document, when the checksum is not 64 lowercase hex, when `page_count` < 1 or `size_bytes` ≤ 0, when the folder does not belong to the engagement, or when `document_date` is later than `received_date`.
   - **File the draft** — commit it to `FILED`, stamp `filed_at`, make it visible in the folder listing and in the handoff read, and emit `DOCUMENT_FILED`. Refuses when any required version-1 fact is missing, when the folder has since been archived, or when the same SHA-256 is already `FILED` in the same engagement (duplicate-scan refusal; the operator either files nothing or voids the duplicate).
   - **Add a document version (re-file)** — append version `n+1` with its own file name, size, page count, checksum, received date and source message/attachment references, set `superseded_by_version_number` on the previous version, and keep every earlier version readable. Refuses a checksum identical to the current version's (that is the same bytes, not a new version), a `received_date` earlier than version 1's, and any attempt to re-file onto a `VOID` document (register a new document instead).
   - **Correct a document version's descriptive facts** — page count and received date only (not checksum, size or file name), with a mandatory reason and an append-only before/after event.
   - **Correct document metadata** — title, `document_type_code`, `client_document_number`, `document_date`, `effective_date`, `filed_note`; every change is evented with before/after. Changing the checksum is refused and must go through a new version.
   - **Move a document** — change `folder_id`/`folder_path` within the same engagement (a misfiled scope change sitting in `Contracts` instead of `Contracts/Scope changes`), evented with the previous and new path; versions and their provenance are untouched.
   - **Discard a draft** — abandon an unfiled draft with a reason so it never appears in a listing; the draft's document reference is never handed downstream.
   - **Void a filed document** — retire a document that should not be relied on (filed in error, wrong engagement, duplicate scan, superseded by a signed version, client withdrew it, illegible scan) with `void_reason_code`, note and optional `superseded_by_document_reference`; the reference stays resolvable and every version stays readable, but the document leaves the folder listing and the handoff read.
   - **Verify a document version's checksum** — compare a supplied recomputation against the recorded value and report `MATCH` / `MISMATCH` with the recorded algorithm and value; on mismatch, emit `CHECKSUM_MISMATCH` and instruct re-filing rather than silently rewriting the stored value. (Adaptation: the registry stores the checksum the clerk supplies from the attachment metadata; it cannot hash bytes it never receives.)

   **Read handoff**
   - **Get one document** — full readback: engagement, folder path, status, current version, all versions with checksums/page counts/received dates, provenance references, supersession links, void metadata and event trail — the shape the channel reply, task card and wiki block cite.
   - **Get one document version** — one immutable version by `document_reference` + `version_number`, for a reader who must confirm the exact file and checksum.
   - **List document events** — audit trail by document, engagement or event type and time window.

5. **State & Rules**

   *Lifecycle.* `DRAFT` → `FILED` → `VOID`, with `DRAFT` also able to go to discarded (terminal, invisible). A `FILED` document gains versions but never loses them; `VOID` is terminal for that document reference and a replacement is registered under a new reference and linked through `superseded_by_document_reference`. (Local choice; Drive has no equivalent state machine — Drive only has `trashed`/`explicitlyTrashed`, which is a weaker, reversible flag and is **not** the model here.)

   *Numbering and immutability.* Versions start at 1 and increment by one; numbers are never reused and never renumbered. Each version's checksum, size, page count, file name and received date are immutable; corrections to page count/received date are permitted only as evented descriptive corrections, and any change of bytes requires a new version. Earlier versions stay readable after supersession and after document void. This is stricter than Drive, where `version` is a server-side monotonic counter and old `revisions` are pruned after roughly 30 days unless pinned (`keepForever`), with a bounded number of pinned revisions per file — the local registry must not inherit pruning. (Drive pruning and pin semantics: Google's "Manage file revisions" guide; the exact pinned-revision cap should be treated as approximate.)

   *What authorises a filing.* Only a recorded `CorrespondenceReference` for the same engagement authorises filing, and the version must cite that `attachment_reference`. The clerk files exactly the attachment the correspondence coordinator identified; the registry never selects among attachments, never infers "signed" from bytes or from a filename, and never accepts a caller assertion that contradicts a recorded handoff (for example a different attachment reference under the same `TAM-SC-014`, or a `received_at` that differs from the recorded message). A filing may carry `supersedes_document_reference` when the coordinator states the signed letter replaces an earlier unsigned draft; if that earlier draft was never filed, the link is simply absent — FileRoom does not invent a predecessor record.

   *Duplicate and identity rules.* SHA-256 is the identity of the bytes: the same checksum already `FILED` in the engagement is refused as a duplicate scan (an explicit acknowledge-and-file-anyway flag is a Draft decision, not a source rule). The signed letter and the unsigned 3 July draft necessarily have different checksums; the registry must not treat them as the same document, and must not decide which one is authoritative. `client_document_number` (`TAM-SC-014`) is the client's reference, not a key — two documents may not share it within an engagement while both are `FILED`.

   *Dates and time.* All case dates are America/Denver calendar dates: `received_date` = 2026-07-17 (from the 15:12 MDT message), `document_date` = 2026-07-17, `effective_date` = 2026-07-20, and filing happens at/after the opening instant 2026-07-20 09:00 MDT. `filed_at` is an instant rendered in MDT (`-06:00`). A `received_date` later than the current Denver calendar date is refused; `effective_date` may legitimately be in the future relative to filing and must not be rejected for that. No clock skew and no future-event tolerance is invented; the 16:40 MDT withdrawal in the alternate path is a *later* message on the same day, so it can only be recorded after 16:40 local, not at 09:00.

   *Correction and stale evidence.* If the coordinator later records a message that withdraws `TAM-SC-014` pending finance sign-off, the clerk's supported paths are: discard the unfiled draft (reason: client withdrew) so nothing is filed, or — if version 1 was already filed — void the document with reason `CLIENT_WITHDREW` and a note naming the superseding correspondence reference, keeping version 1 readable and the reference resolvable. FileRoom does not itself set the decision state to `SUSPENDED`; that is ChannelDesk's/board's fact, and FileRoom must not contradict it by continuing to present a withdrawn letter as current. A mis-keyed page count, a wrong received date, a wrong folder or a wrong `document_type_code` are all correctable with an event trail; a wrong *file* is only correctable by a new version. A mis-filed document belonging to another engagement is moved (same-engagement) or voided with `WRONG_ENGAGEMENT` and re-registered under the correct engagement — never edited across engagements.

   *Read scope.* Folder listings and the handoff read show only `FILED`, non-voided documents, at their current version. Historical reads (`get_document`, `get_document_version`, event listing) show drafts that were filed, voided documents and superseded versions. Voided document references must remain resolvable by anyone who already copied them into a channel reply, task card or wiki block — that is the whole point of keeping the reference stable.

   *Unknowns left to Draft.* Whether drafts are editable before filing (metadata update vs discard-and-recreate); whether a duplicate-checksum override exists; whether a reinstate path exists for a voided document (the shared workflow does not need one); retention/archival of `CLOSED` engagements; whether page count or checksum verification is mandatory at filing.

6. **Reference Data**

   - **Document type codes** (closed, local): `SCOPE_CHANGE_LETTER`, `CONTRACT`, `SOW`, `CHANGE_ORDER`, `MEETING_MINUTES`, `STATUS_REPORT`, `CLIENT_CORRESPONDENCE`, `DELIVERABLE`. Needed to type the filing (`SCOPE_CHANGE_LETTER` for TAM-SC-014) and to let a folder listing group by type.
   - **Document statuses** (closed): `DRAFT`, `FILED`, `VOID`. Folder statuses: `ACTIVE`, `ARCHIVED`.
   - **Void reason codes** (closed): `FILED_IN_ERROR`, `WRONG_ENGAGEMENT`, `DUPLICATE_SCAN`, `SUPERSEDED_BY_SIGNED_VERSION`, `CLIENT_WITHDREW`, `ILLEGIBLE_SCAN`.
   - **Content types** (closed, with extension hint): `application/pdf` (.pdf — the scope-change letter), `image/tiff` (.tif), `image/png` (.png), `application/vnd.openxmlformats-officedocument.wordprocessingml.document` (.docx).
   - **Checksum spec**: algorithm `SHA-256`, value 64 lowercase hex characters; the only accepted algorithm on a version.
   - **Engagements and folders** (prerequisite data): `Tamarack Utilities / MP-2026 / Meter Portal Rollout` with folders `Tamarack Utilities/MP-2026`, `.../Contracts`, `.../Contracts/Scope changes`, `.../Correspondence`, `.../Deliverables`, `.../Meetings`; plus one or two other client engagements with their own trees and a few already-filed documents, so that search and folder listing are exercised and "the signed letter is not in the folder" is demonstrable. The Tamarack `Contracts/Scope changes` folder must be **empty of TAM-SC-014 and of the unsigned 3 July draft** at opening — no letter filed.
   - **Shared values carried between members** (not FileRoom-owned, stored verbatim): `MP-2026` engagement code, `TAM-SC-014` letter reference, the MailDesk `message_reference` / `attachment_reference` pair for the 17 July 15:12 MDT message, and (in the alternate path) the 17 July 16:40 MDT withdrawal message. These arrive only through the correspondence handoff; a seeded example is not a licence to pre-file anything.

7. **Response Examples**

   The registry's own document/version/list/error envelopes are unverified local shapes and are left to Draft. The verified source shapes below come from **Google Drive API v3** (documented field lists for the File and Revision resources, and the "Handle API errors" guide) and are shown only to justify the field semantics FileRoom adapts (stable id, `parents`, monotonic `version`, per-revision `size`/`modifiedTime`, checksum only for stored binary content, error envelope, token pagination).

   Drive v3 File resource (abridged; `sha256Checksum` is output-only and populated only for binary content stored in Drive, not for Google-native or shortcut files — so a client PDF qualifies, a Google Doc would not):

   ```json
   {
     "kind": "drive#file",
     "id": "1Fz9TamarackSc014",
     "name": "TAM-SC-014.pdf",
     "mimeType": "application/pdf",
     "parents": ["0AJ_contracts_scope_changes"],
     "version": "3",
     "size": "184320",
     "md5Checksum": "9f2c1b0d5a6e4f7c8b9a0d1e2f3a4b5c",
     "sha256Checksum": "<hex digest>",
     "createdTime": "2026-07-20T15:04:11.000Z",
     "modifiedTime": "2026-07-20T15:04:11.000Z",
     "trashed": false,
     "webViewLink": "https://drive.google.com/file/d/1Fz9TamarackSc014/view"
   }
   ```

   Drive v3 `revisions.list` (abridged; revisions are pruned after ~30 days unless `keepForever` is set, which is why the local registry keeps its own immutable numbered versions):

   ```json
   {
     "kind": "drive#revisionList",
     "revisions": [
       {
         "kind": "drive#revision",
         "id": "0B2revisionOne",
         "mimeType": "application/pdf",
         "modifiedTime": "2026-07-20T15:04:11.000Z",
         "keepForever": true,
         "published": false,
         "originalFilename": "TAM-SC-014.pdf",
         "md5Checksum": "9f2c1b0d5a6e4f7c8b9a0d1e2f3a4b5c",
         "size": "184320"
       }
     ],
     "nextPageToken": null
   }
   ```

   Drive v3 error envelope (the shape that grounds FileRoom's "unknown or unavailable reference" refusals):

   ```json
   {
     "error": {
       "code": 404,
       "message": "File not found: 1Fz9TamarackSc014.",
       "errors": [
         {
           "domain": "global",
           "reason": "notFound",
           "message": "File not found: 1Fz9TamarackSc014.",
           "locationType": "parameter",
           "location": "fileId"
         }
       ],
       "status": "NOT_FOUND"
     }
   }
   ```

   Drive list pagination uses `pageSize` (max 1000), `nextPageToken` and a `fields` mask; FileRoom's own list responses should use `limit`/`offset` with a total count and are Draft's design.

   **Unresolved / flagged.** The hexadecimal encoding of Drive's `sha256Checksum` is not something I can confirm without the live reference page; FileRoom therefore fixes its own documented convention (64 lowercase hex SHA-256) and treats it as a local rule, not a Drive claim. Drive's exact pinned-revision cap and pruning window should be stated only as approximate if Code needs them. Everything about page count, received date, document type, letter reference, document reference, folder path string and the `DRAFT`/`FILED`/`VOID` lifecycle is a local adaptation with no vendor source.