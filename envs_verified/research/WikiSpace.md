1. **Direction** — Build **WikiSpace**, the documentation editor's wiki for Ridgeline Project Office: one space per engagement, pages made of ordered blocks, page comments, and numbered published page versions that downstream desks cite (page "Decision log" must reach version 4 naming decision D-7 and the filed letter). It fills the gap left by TaskBoard (task state) and MailDesk/FileRoom (evidence): nothing in the ecosystem currently owns an immutable, numbered, citable *narrative record* of a decision.

2. **Overview** — Operator: the documentation editor of Ridgeline Project Office, Fort Collins, Colorado (America/Denver). Core workflow: in space "MP-2026 Delivery" she opens page "Decision log" (currently version 3), stages a new version by adding one decision block for D-7 that cites letter TAM-SC-014's filed document reference, the #tamarack-meter-portal reply, task MP-148 and its post-move standing (Sprint 12, due 2026-07-31), adds a page comment noting the revised due date, and publishes **version 4**; MeetingDesk then cites "page version 4". A second, connected path covers the alternate case: when a later client message withdraws the letter, version 4 records decision state SUSPENDED with the unchanged task standing (Sprint 11, due 2026-07-24) instead of a new date.

   Grounding: the closest verifiable public contract is the **Atlassian Confluence Cloud REST API v2** (`/wiki/api/v2`) with page bodies in **Atlas Document Format (ADF)**, documented at developer.atlassian.com (Confluence Cloud REST API v2 reference; ADF reference; Confluence Cloud OAuth 2.0 / API-token auth pages). Confluence supplies spaces, pages, ordered content nodes, page comments and monotonic numbered page versions; ADF supplies the block node vocabulary. Two pieces are explicitly **simulator adaptations**: (a) Confluence has no "publish this draft as version N" verb — version numbers increment on content update, so WikiSpace models "publish" as an update whose `version.number` is base+1 and whose status moves `draft → current`; (b) Confluence has no withdraw-a-version endpoint — supersession/withdrawal of a published version is a local record, not a vendor operation. Scope exclusions: no blog posts, attachments/media, labels-as-workflow, page restrictions administration, or multi-space search beyond what the workflow needs; no task, mail, document, channel or meeting state (those stay with their owners).

3. **Entities** — Field names below are Confluence v2 names where the source is verified; local additions are marked.

   - **Space** — one wiki space per client engagement. `id` (string), `key` (string; Confluence space keys are unique, uppercase alphanumeric, letter-first, and are the human handle), `name`, `type` (`global` | `collaboration` | `knowledge`), `status` (`current` | `archived`), `homepageId`, `description{plain{value,representation}, view{...}}`, `_links.webui`. Opening record: space "MP-2026 Delivery" (key is a local choice, e.g. `MP2026DELIVERY`). Space `key` is *not* the shared engagement code MP-2026; the shared engagement handle is carried by the operator, and the space name/key mapping is local.
   - **Page** — a titled document inside one space. `id` (string), `title`, `spaceId`, `parentId` (+`parentType`), `status` (`current` | `draft` | `archived` | `trashed`), `authorId`, `ownerId`, `lastOwnerId`, `createdAt`, `position`, `version{number, message, minorEdit, authorId, createdAt}`, `body{atlas_doc_format{representation, value}}` (or `storage`), `_links{webui, editui, tinyui}`. Opening record: page "Decision log" under the space homepage, `status=current`, `version.number=3`.
   - **PageVersion** — an immutable numbered snapshot of a page: `number` (1-based, monotonic, never reused, never rewritten), `message` (the version change note; optional on write, but WikiSpace requires one because downstream cites the decision by version), `minorEdit`, `authorId`, `createdAt`, and the body as at that number. Version 3 must remain readable after version 4 exists; earlier bodies are never edited in place. [Confluence v2 "Page versions" endpoints]
   - **Block** — one top-level node of a page body, held in the page's body representation. Grounded in ADF: every node has `type`, optional `attrs`, optional `content` (ordered child nodes), and leaf text nodes have `text` + `marks`. ADF constrains which child types a node may contain (a `doc` contains block nodes; `bulletList`/`orderedList` contain `listItem`; `table` contains `tableRow` → `tableHeader`/`tableCell`), and `heading` carries `attrs.level`. WikiSpace's block list is the ordered `content` array of the ADF `doc` node; block ids and per-block CRUD are a **local adaptation** (ADF page bodies have no addressable block ids). The D-7 decision block is a local structured block whose rendered form is an ADF block node (e.g. a `table` or `panel` containing `paragraph`/`inlineCard` nodes) and whose data carries: `decision_reference` ("D-7"), `decision_state` (closed shared set APPROVED / SUSPENDED / WITHDRAWN), `decision_date` (2026-07-16), `workstream` (closed shared set METER / BILL / PORTAL), `effective_date` (2026-07-20), the task standing it records (`task_key` MP-148, target list, due date), and citations (filed document reference, channel reply reference).
   - **PageDraft** — local staging state for the next version: the page it belongs to, the `base_version` it was opened from, staged title, ordered blocks, and the intended version `message`. This corresponds to Confluence's `status=draft` page / editor draft, but the base-version pin and the "no label consumed until publish" rule are local.
   - **Comment** — a page comment (Confluence "footer comment"): `id`, `status`, `pageId`, `parentCommentId` (null for a top-level comment, set for a threaded reply), `authorId`, `createdAt`, `body{atlas_doc_format{...}}`, `_links.webui`. Inline comments (`/pages/{id}/inline-comments`, with marker/anchor properties and a resolution status) exist in the same API but are **out of scope** — the workflow's comment is a page-level note about the revised due date. Comments are not versioned: a comment stays visible across later page versions, and its text is not part of any version body.
   - **WikiEvent** — append-only audit record (draft opened, block added/changed/removed, comment added, version published, version withdrawn, draft discarded) with actor, instant and before/after. Local; Confluence exposes version history and comment history but no unified audit endpoint in v2.

4. **Tools** — capabilities the member must expose (names/signatures are Draft's choice; the source operation is named where verified):

   - **Discover the space and its pages** — `GET /spaces?keys={key}` and `GET /spaces/{id}/pages` (cursor pagination). Needed so the editor resolves "MP-2026 Delivery" to a space id before reading the Decision log page. Also list the space's pages to find "Decision log" by title.
   - **Read a page at its current version** — `GET /pages/{id}?body-format=atlas_doc_format`: returns title, status, `version.number`/`message`, and the block list. This is the read that establishes "Decision log is at version 3".
   - **List page versions / read one version** — `GET /pages/{id}/versions` (newest-first, cursor paginated) and `GET /pages/{id}/versions/{version-number}`. Needed to prove version 3 is still readable after version 4 and to let a peer check exactly what a cited version says.
   - **Open a draft from a version** — local, corresponding to a `status=draft` page: pins `base_version` (3), copies the current blocks, records the intended change message. Consumes no version number.
   - **Write blocks on the draft** — add one block (the D-7 decision block), update a block, remove a block, reorder by position. Validates ADF node shape (`type` legal at that position, `attrs.level` in range for `heading`, child types legal) and the closed shared code sets for `decision_state` and `workstream`.
   - **Update draft header / change message** — title and version `message` (e.g. "Added D-7 — MP-148 moved to Sprint 12, due 2026-07-31, per TAM-SC-014").
   - **Publish the draft as a numbered version** — the consequential write, mapped to `PUT /pages/{id}` with `{id, status:"current", title, spaceId, body{representation, value}, version:{number: base+1, message, minorEdit:false}}`. Documented refusals: **409 version conflict** if `version.number` is not current+1 (stale base — someone else published first), 400 on invalid ADF or illegal field combination, 403 without `write:page:confluence` / space permission. The response is the page object with the new `version.number` = 4; WikiSpace returns the stable citation handle (page id + version number, e.g. `DECISION-LOG@4`) that MeetingDesk cites.
   - **Add a page comment** — `POST /pages/{id}/footer-comments` with `{body{representation, value}, parentCommentId?}`; returns the comment with its id. Used for the note recording the revised due date, and for a threaded reply if a later correction needs one.
   - **Discard a draft** — local: throws away staged blocks and consumes no version number.
   - **Withdraw / supersede a published version** — local recovery path (no Confluence verb): mark version 4 superseded by a later published version, or withdrawn with a reason, so citations of `@4` read as stale while the body stays readable. Confluence's nearest real behaviours are reverting content (which creates a *new* version rather than editing the old one) and moving a page to `trashed`/`archived`; the citation-staleness semantics are the simulator's.
   - **Read audit/version events** — list the page's published versions with messages and the local event trail.

   Deliberately omitted: blog posts, attachments, page properties, labels CRUD, space administration, user search, inline comments, content search across spaces beyond page-title lookup.

5. **State & Rules**

   - **Version monotonicity and immutability** (sourced): each content publish creates version `n+1`; a version's body, message, author and timestamp never change afterwards. Version numbers are per page, start at 1, and are not reused after a withdrawal. [Confluence v2 page/version docs]
   - **Stale-base refusal** (sourced, 409): publishing is refused unless the submitted version number equals current+1; the editor must re-read. WikiSpace surfaces this as "Decision log changed since you opened the draft — reload version N and re-stage".
   - **Publish gate for the decision block** (simulator policy): publish is refused unless the staged version contains exactly one decision block for the cited `decision_reference` carrying a `decision_state` from APPROVED/SUSPENDED/WITHDRAWN, a `workstream` from METER/BILL/PORTAL, the decision date, and at least one citation (filed document reference and/or channel reply reference). When the state is **APPROVED**, the block must additionally carry the revised task standing (target list "Sprint 12", due 2026-07-31) and the 2026-07-20 effective date; when the state is **SUSPENDED**, it must carry a suspension reason and the *unchanged* standing ("Sprint 11", due 2026-07-24) and must not assert a new due date. When **WITHDRAWN**, it must cite the withdrawing evidence and assert no task change. The gate never computes or alters the board fact; it only checks that the block is complete for the state it claims.
   - **No recomputation of peer facts** (shared contract): the wiki records what TaskBoard shows; it holds no task state of its own and must not derive a due date from the letter date or the decision date. The operator carries MP-148, Sprint 12, 2026-07-31 (or Sprint 11 / 2026-07-24 on the suspended path).
   - **Dates** (shared): all case dates are America/Denver calendar dates stored as plain dates (decision 2026-07-16, letter 2026-07-17, effective 2026-07-20, revised due 2026-07-31). Only system timestamps (`createdAt`, `version.createdAt`, comment `createdAt`) are UTC instants rendered in MDT (UTC−6). No timezone shifting of case dates, no clock skew.
   - **Who may publish** (local policy mirroring Confluence permissions): only the documentation editor publishes a page version; other roles may read and comment. Commenting does not bump a page version and does not require a new version.
   - **Correction path**: a wrong published version is never edited; a new version (5) supersedes it with a message stating the reason, and `@4` becomes non-current but readable. A draft that has not been published can be corrected in place or discarded without consuming a number. A mistaken citation reference or mis-typed due date inside a published block is corrected the same way — new version, supersede note — and any peer holding `@4` sees it as superseded.
   - **Withdrawal path**: withdrawing version 4 makes `@4` stale for citation but leaves its body readable; it does not delete the page, comments or earlier versions. Page-level removal is only the `archived`/`trashed` status transition, and a trashed page's versions stop being citable.
   - **Alternate path (shared brief)**: when MailDesk records the 17 July 16:40 withdrawal, the editor publishes version 4 with decision state SUSPENDED and the unchanged task standing; the wiki does not assert a move to Sprint 12. The same public reads then show the old list and old due date plus a suspended decision record.
   - **Unknowns left to Draft**: whether a version is published directly (`PUT` with `status:"current"`) or via a `status:"draft"` page promoted later; exact citation handle format; whether withdrawn/superseded flags live on the version record or in a separate ledger.

6. **Reference Data** — lookup sets needed before writes (small, closed where the source closes them):

   - **Space type**: `global`, `collaboration`, `knowledge` (sourced). **Space status**: `current`, `archived` (sourced). WikiSpace uses one `global`, `current` space, "MP-2026 Delivery".
   - **Page status**: `current`, `draft`, `archived`, `trashed` (sourced; v2 accepts `current`/`draft` on create/update).
   - **Body representation**: `atlas_doc_format` (chosen), `storage` (alternative). Pick one; do not mix per write.
   - **ADF top-level block types usable in this workflow**: `paragraph`, `heading` (attrs.level 1–6), `bulletList`/`orderedList` (+`listItem`), `table` (+`tableRow`, `tableHeader`, `tableCell`), `panel`, `codeBlock`, `rule`, `blockCard`/`inlineCard` (for citation URLs) (sourced vocabulary; the subset is a local choice).
   - **Comment types**: footer (in scope), inline (excluded). Comment `status` and parent-threading via `parentCommentId`.
   - **Shared closed code sets** (from the brief, reused verbatim): decision states `APPROVED`, `SUSPENDED`, `WITHDRAWN`; workstreams `METER`, `BILL`, `PORTAL`. Client impact High/Medium/Low is a TaskBoard field and is not re-stored here except as free text in a citation if the editor quotes the card.
   - **Pagination defaults**: cursor-based `results` + `_links.next`, `limit` default 25, maximum 250 (sourced); page-size bounds for version and comment lists.
   - **Prerequisite data**: the space and the "Decision log" page at version 3 with prior decision blocks (D-6 and earlier, including a D-6 entry so version 3's history is plausible) must exist at 09:00 MDT 20 July 2026; version 4 must *not* exist, and no comment about the revised due date may pre-exist. Peer references (TAM-SC-014 document reference, channel reply reference) arrive only as operator-carried strings after their owners act.

7. **Response Examples** — Reconstructed from the Confluence Cloud REST API v2 reference (no live fetch in this run); field sets beyond those shown may exist, and exact `_links` paths vary by site. These are **source shapes**, not opening fixtures; the decision-block payload, comment text and citation handle are local and left to Draft.

   Space — `GET /wiki/api/v2/spaces?keys=MP2026DELIVERY`:
   ```json
   {"results":[{"id":"98306","key":"MP2026DELIVERY","name":"MP-2026 Delivery",
     "type":"global","status":"current","homepageId":"98307",
     "description":{"plain":{"value":"","representation":"plain"}},
     "_links":{"webui":"/spaces/MP2026DELIVERY"}}],
    "_links":{"base":"https://ridgeline.atlassian.net/wiki","next":null}}
   ```

   Page — `GET /wiki/api/v2/pages/98310?body-format=atlas_doc_format` (note `body` present only when a body-format is requested; `version.number` is the citation point):
   ```json
   {"id":"98310","status":"current","title":"Decision log","spaceId":"98306",
    "parentId":"98307","parentType":"page","position":0,
    "authorId":"557058:9c1f...","ownerId":"557058:9c1f...","lastOwnerId":null,
    "createdAt":"2026-07-09T16:20:00.000Z",
    "version":{"createdAt":"2026-07-16T22:10:00.000Z","message":"Added D-6",
      "number":3,"minorEdit":false,"authorId":"557058:9c1f..."},
    "body":{"atlas_doc_format":{"representation":"atlas_doc_format",
      "value":"{\"type\":\"doc\",\"version\":1,\"content\":[{\"type\":\"heading\",\"attrs\":{\"level\":1},\"content\":[{\"type\":\"text\",\"text\":\"Decision log\"}]}]}"}},
    "_links":{"webui":"/spaces/MP2026DELIVERY/pages/98310/Decision+log",
      "editui":"/pages/resumedraft.action?draftId=98310","tinyui":"/x/AbCdEf"}}
   ```

   Publish (update) — `PUT /wiki/api/v2/pages/98310`, request body; the documented stale-base refusal is **409**:
   ```json
   {"id":"98310","status":"current","title":"Decision log","spaceId":"98306",
    "body":{"representation":"atlas_doc_format","value":"{\"type\":\"doc\",...}"},
    "version":{"number":4,"message":"Added D-7 — MP-148 moved to Sprint 12, due 2026-07-31","minorEdit":false}}
   ```
   ```json
   {"errors":[{"status":409,"code":"CONFLICT","title":"Version conflict",
     "detail":"Page version must be greater than the current version."}]}
   ```

   Versions — `GET /wiki/api/v2/pages/98310/versions` (cursor pagination; bodies omitted unless requested):
   ```json
   {"results":[{"number":3,"message":"Added D-6","minorEdit":false,
      "authorId":"557058:9c1f...","createdAt":"2026-07-16T22:10:00.000Z"}],
    "_links":{"base":"https://ridgeline.atlassian.net/wiki",
      "next":"/wiki/api/v2/pages/98310/versions?cursor=eyJ...&limit=25"}}
   ```

   Comment — `POST /wiki/api/v2/pages/98310/footer-comments`:
   ```json
   {"id":"204810","status":"current","pageId":"98310","parentCommentId":null,
    "authorId":"557058:9c1f...","createdAt":"2026-07-20T16:05:00.000Z",
    "body":{"atlas_doc_format":{"representation":"atlas_doc_format",
      "value":"{\"type\":\"doc\",...}"}},
    "_links":{"webui":"/spaces/MP2026DELIVERY/pages/98310/Decision+log?focusedCommentId=204810"}}
   ```

   Limitations: v2 error codes commonly seen are 400, 401, 403, 404, 409 and 413, with the `{"errors":[{status,code,title,detail}]}` envelope above; the exact `code` strings for 400/403 and the version-withdrawal/archive status transitions are **unverified here** and should be treated as Draft's local error contract rather than quoted vendor codes.