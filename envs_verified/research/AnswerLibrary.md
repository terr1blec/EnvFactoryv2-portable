1. **Direction**
   **AnswerLibrary** — the knowledge editor's versioned published-answer library for Palmetto Process Supply support: the missing upstream half of the HelpDesk workflow that lets an agent find a *published, approved, applicable* prior answer and pin the exact answer reference + version a ticket cites.

2. **Overview**
   The operator is the signed-in knowledge editor at Palmetto Process Supply (Charleston, SC; America/New_York, UTC-4; `initial_time` 2026-07-20T14:00:00+00:00). Two connected workflows: (a) **curation** — draft an answer against one product code and one or more symptom tags, record applicability notes, submit it for editorial approval, publish it as an immutable numbered version, and revise/retire/withdraw it later without erasing what agents already cited; (b) **citation** — a support agent searches only published answers by product, symptom and free text, reads the exact version, and confirms that this version is currently published and applicable to the customer's part/serial, so TicketBoard can cite "answer reference + version".
   Scope boundary: this member owns no conversations, tickets, customers, priorities, deadlines or customer-specific commitments. It stores no case or citation-of-record; it only answers "is this answer version citable for this product/serial, and what superseded it". Multiple locales/translations, attachments/media and scheduled future publishing are out of scope.

   **Source grounding and its limits.** The versioning and search mechanics are grounded in **Zendesk Guide API v2 (Help Center API)** reference documentation — *Articles*, *Article Revisions*, *Article Search* — which I rely on from knowledge of the published docs; no live documentation fetch was possible in this run, so field sets are stated as documented-with-uncertainty rather than quoted. Zendesk's article object has a stable numeric article id, a `draft` boolean, `label_names`, HTML `body`, `locale`, `section_id`, `published_at`, and a revisions sub-resource. Zendesk does **not** expose a product/symptom applicability model or an editorial approval state, and saving an edit to a published Zendesk article updates the live article in place. Because agents must cite *one exact approved version*, this member deliberately **adapts** Zendesk semantics into immutable published versions plus a staged draft/approval gate; those parts are marked as simulator adaptations, not vendor behavior.

3. **Entities**

   **Answer (knowledge answer record)** — the stable, human-facing unit the editor curates and agents cite.
   - `answer_ref` — stable local display reference (e.g. `KB-0117`). Analogous to Zendesk's stable numeric article `id`; both are stable across revisions. Distinct from ticket, conversation, message and customer identifiers (shared fact).
   - `title` (string, required), `locale` (string, default `en-us`; single-locale in this scope).
   - `product_code` (required; one product from the product catalog — the local analogue of Zendesk's `section_id` placement, adaptation).
   - `symptom_tag_codes` (array, at least one, from the closed symptom catalog).
   - `applicability` — local structured note: `models[]`, `serial_prefixes[]`, `batch_lots[]`, `exclusions` (free text), plus a short free-text applicability note. Required to be non-empty before approval (adaptation; no Zendesk equivalent).
   - `body` (HTML/markdown-safe steps and explanation; Zendesk `body` is HTML).
   - `status` (derived from the version chain): `draft | in_review | approved | published | retired | withdrawn`.
   - `current_published_version` (integer or null), `author_id` (knowledge editor), `created_at`, `updated_at` (UTC ISO 8601).
   - Zendesk-documented analogues on the article object: `id`, `title`, `body`, `locale`, `draft`, `outdated`, `label_names`, `section_id`, `author_id`, `created_at`, `updated_at`, `edited_at`, `published_at` (null while draft).

   **AnswerVersion** — immutable snapshot once published; the citable unit.
   - Identity is the pair (`answer_ref`, `version_number`), `version_number` a 1-based integer increasing by one. Zendesk analogue: article revisions have their own `id` and a `draft` flag under `/articles/{id}/revisions`; the local pair is what TicketBoard cites (Zendesk revision `id` is not reused as the citation key — adaptation).
   - Content snapshot: `title`, `body`, `product_code`, `symptom_tag_codes`, `applicability` — frozen at publish.
   - `change_note` (required for version ≥ 2 and for any publish after a return).
   - Approval: `approval_state` (`draft | in_review | approved | returned`), `approved_by`, `approved_at`, `review_note`; `return_reason` when returned.
   - Lifecycle stamps: `published_at` (nullable), `superseded_at` + `superseded_by_version` (nullable), `retired_at` + `retirement_reason` (nullable), `withdrawn_at` + `withdrawal_reason` (nullable), `reinstated_at` (nullable).
   - Audit is carried by the version chain plus these stamps; no separate event stream is required, but every transition records actor and timestamp.

   **Product** — reference record: `product_code`, `name`, `category`, `status`. Answers and applicability scopes point at it; there is no answer without a product.

   **SymptomTag** — closed local vocabulary: `code`, `label`, `description`. One answer may carry several.

   Relationships: one Answer → many AnswerVersions (exactly one may be published at a time, or none); Answer.product_code → Product; Answer.symptom_tag_codes → SymptomTag. Applicability narrows, never widens, what a version covers.

4. **Tools**
   Discovery (agent-facing, published-only surface):
   - **Search published answers** by free-text `query` plus optional `product_code`, `symptom_tag_codes`, `updated_after`; returns only currently published versions with a snippet. Grounded in Zendesk `GET /api/v2/help_center/articles/search.json?query=…&locale=en-us` (optional label/locale filters), which returns results with `id`, `title`, `snippet`, `locale`, `result_type`, `html_url`. Draft, in-review, returned, retired and withdrawn versions must never appear.
   - **List answers** for the editor: filter by `status`, `product_code`, `symptom_tag_codes`; includes unpublished drafts and retired/withdrawn records. Analogous to `GET /api/v2/help_center/articles` (Zendesk lists drafts to permitted agents), but the status filter is local.
   - **Get answer**: header, current published version number, status, and a compact version summary (numbers, states, published/superseded/retired stamps).
   - **List answer versions**: full chain with per-version state, change note, approval stamps and supersession pointer.
   - **Verify answer version** (citation check, adaptation): given `answer_ref` + `version_number` and the caller-stated `product_code` and optional `serial_or_batch`, return `citable` (boolean), `standing` (`published_current | published_superseded | retired | withdrawn | draft_not_citable`), `superseded_by_version`, and `applicable` + `applicability_reason`. Refuses nothing; returns `citable: false` with reason so the agent can re-cite correctly. This is the read that lets a ticket citation be re-checked after the library changes.
   - **Get reference data**: products, symptom tags, applicability scope types. Prerequisite for drafting and for interpreting a search result.

   Curation writes:
   - **Create answer draft**: `title`, `product_code`, `symptom_tag_codes[]`, `applicability`, `body`, optional `change_note` → new `answer_ref` and version 1 in `draft`. Refused if product unknown, symptom code outside the catalog, or required fields missing.
   - **Update answer draft**: edits only a version in `draft` or `returned`; a `returned` version edit moves it back to `draft`. Refused on approved/published/superseded/retired versions.
   - **Discard answer draft**: deletes an answer whose only version is an unpublished draft; refused once any version has been published (use retire/withdraw instead).
   - **Submit answer for review**: `draft → in_review`; requires complete product, ≥1 symptom tag, applicability and body.
   - **Approve answer version**: `in_review → approved`, recording `approved_by`, `approved_at`, `review_note`. Approval is version-specific and does not carry forward.
   - **Return answer for rework**: `in_review → returned` with `return_reason`; the version becomes editable again.
   - **Publish answer version**: `approved → published`; stamps `published_at`, sets `current_published_version`, and in the same action supersedes the previously published version (`superseded_at`, `superseded_by_version`). Refused if the version is not approved, or if content changed after approval.
   - **Start answer revision**: opens version *n+1* in `draft`, copied from the currently published version, requiring `change_note`; does not alter the published version while the revision is being written.
   - **Retire answer**: reason required; current published version gets `retired_at`; answer status `retired`; remains readable for audit.
   - **Reinstate answer**: reason required; restores a retired or withdrawn answer's most recent published version to published **only if** no later version has been published since; otherwise refused (a corrected revision must be published instead).
   - **Withdraw published version**: reason required; the published version was wrong (bad product tag, unsafe instruction, wrong serial scope). Answer becomes `withdrawn` with no current published version; earlier superseded versions are **not** silently restored; recovery is a corrected revision or an explicit reinstate.

   Peripheral CRUD (delete article, translation/locale management, attachments, author administration, permission groups) is intentionally excluded.

5. **State & Rules**
   - **Citable = approved + published + current + applicable.** Only the current published version of an answer is citable for a new reply. Superseded, retired, withdrawn, draft, in-review and returned versions resolve as non-citable with a reason and, where relevant, a replacement version. (Shared workflow rule "only published versions are citable" — AnswerLibrary enforces it; the case-side record stays in TicketBoard.)
   - **One published version at a time.** Publish is atomic: new version becomes current, previous published version becomes superseded. Two simultaneously published versions of one answer are invalid.
   - **Immutability.** Published version content (title, body, product, symptom tags, applicability) can never be edited. Corrections are new revisions. Zendesk's in-place live edit is explicitly not reproduced (adaptation, see Overview).
   - **Approval is per version and invalidated by edits.** Editing after approval is impossible; a returned or revised version must be re-approved. There is no inherited approval.
   - **Approval gate is local editorial policy, not vendor behavior.** The signed-in knowledge editor may both author and approve (single-operator scope); the gate exists to keep unapproved content out of agent search and citation, not to model separation of duties.
   - **Draft isolation.** Draft/in-review/returned content never appears in published search and never resolves as citable; a partially written revision leaves the published version untouched and citable.
   - **Applicability is a hard constraint.** A version covers only the listed product plus optional model/serial-prefix/batch scopes, subject to its exclusions. If a customer's part falls outside the scope, `verify_answer_version` returns `applicable: false` even when the version is published and current — the agent must not cite it. Narrowing applicability in a new version does not retroactively invalidate the older citation's standing, but the older version is superseded and thus non-citable for new replies; verify reports both facts separately.
   - **Retirement vs withdrawal.** Retire = the answer is no longer valid advice (product discontinued, superseded by a different answer). Withdraw = this published version was wrong and must stop being cited immediately. Both keep all evidence readable; neither deletes versions.
   - **Correction/recovery coverage.** (a) Wrong draft content → update or discard before publish. (b) Wrong content already published → withdraw, then start a corrected revision and publish it. (c) Wrongly retired or wrongly withdrawn with unchanged content → reinstate, permitted only when no later version has been published. (d) Wrong product/symptom tag on a published version → new revision with corrected tags; the old version remains visible as superseded. (e) Mistaken version number in a citation → verify returns the actual chain so the agent re-cites. (f) A published version can never be edited into a "correct" state under the same number; there is no path that rewrites history.
   - **Temporal rules.** All timestamps stored UTC ISO 8601 and displayed in America/New_York; `created_at`, `approved_at`, `published_at`, `superseded_at`, `retired_at`, `withdrawn_at` are set once and never rewritten. No scheduled/future publishing and no expiry dates in this scope (unknown/unneeded). AnswerLibrary sets no response deadlines; business-hour deadlines belong to TicketBoard.
   - **No customer coupling.** Answers cannot hold a customer, conversation, ticket, price or commitment field; the library is product/symptom knowledge only. The shared identifiers (organization/account/contact/conversation/message/ticket) are never stored or assumed equal to `answer_ref`.
   - **Opening state constraints.** Seeded records must predate `2026-07-20T14:00:00+00:00`; no citation, revision or retirement attributable to the 10:00 inbound message may pre-exist.

6. **Reference Data**
   Prerequisite lookups, small and stable; they let an editor tag an answer and an agent interpret a result.

   Products (representative, ~6): `TF-12` PTFE flange gasket kit (sealing); `PX-40` centrifugal pump seal kit (rotating equipment); `HV-200` hydraulic hose assembly (fluid power); `VB-8` ball valve, 2-inch (valves); `CB-3` conveyor belt splice kit (material handling); `FL-90` filter cartridge (filtration). Statuses active/discontinued — a discontinued product is a normal reason to retire an answer.

   Symptom tags (closed local catalog, ~8): `leak`, `premature_wear`, `wrong_fit`, `seal_failure`, `corrosion`, `noise_vibration`, `installation_error`, `documentation_mismatch`.

   Applicability scope types: `model`, `serial_prefix`, `batch_lot`, `exclusion` (free text). Representative values: serial prefix `TF12-2025-`, batch lot `LOT-24H`; exclusion "not for steam service above 150 psi".

   Suggested seed shape (Draft decides final values): one published answer with a superseded version behind it (e.g. `KB-0117`, product `TF-12`, tags `leak` + `wrong_fit`, version 3 current, versions 1–2 superseded) — the realistic match for a "failed replacement part" message; one answer in `in_review`; one retired answer for a discontinued product; all stamped before the opening instant. These are opening records, not evidence of any later citation.

7. **Response Examples**
   Documented Zendesk Guide API v2 shapes, compressed to the consequential fields. Optional/uncertain keys are marked; the local simulator's own JSON envelopes, list pagination and error bodies are left to Draft.

   Article (from `POST/PUT/GET /api/v2/help_center/articles`, `{"article": {…}}`):
   ```json
   {"article": {
     "id": 360003209354,
     "title": "Gasket kit leaks at the flange after replacement",
     "body": "<p>…</p>",
     "locale": "en-us",
     "draft": false,
     "outdated": false,
     "label_names": ["leak", "wrong_fit"],
     "section_id": 456,
     "author_id": 123,
     "created_at": "2026-05-04T13:12:07Z",
     "updated_at": "2026-07-02T09:41:55Z",
     "edited_at": "2026-07-02T09:41:55Z",
     "published_at": "2026-05-04T13:20:00Z"
   }}
   ```
   `draft` defaults to true on creation in the documented API; `published_at` is null for drafts. `label_names` is a string array; `body` is HTML. (Fields `permission_group_id`, `user_segment_id`, `content_tag_ids`, `position`, `promoted` exist in the API but are not used here.)

   Article revisions (`GET /api/v2/help_center/articles/{id}/revisions`):
   ```json
   {"count": 2, "revisions": [
     {"id": 1002, "article_id": 360003209354, "title": "…", "body": "<p>…</p>",
      "locale": "en-us", "draft": false, "author_id": 123,
      "created_at": "2026-07-02T09:41:55Z", "updated_at": "2026-07-02T09:41:55Z"}
   ]}
   ```
   Revisions are ordered newest-first in the documented response; each carries its own `id` and `draft` flag. The local model keeps a `version_number` integer instead of reusing the revision `id` as the citation key.

   Article search (`GET /api/v2/help_center/articles/search.json?query=leak&locale=en-us`):
   ```json
   {"count": 1, "page": 1, "page_count": 1, "per_page": 20,
    "next_page": null, "previous_page": null,
    "results": [
      {"id": 360003209354, "result_type": "article", "locale": "en-us",
       "title": "Gasket kit leaks at the flange after replacement",
       "snippet": "…leaks at the flange within 24 hours…",
       "html_url": "https://<subdomain>.zendesk.com/hc/en-us/articles/360003209354",
       "draft": false, "label_names": ["leak", "wrong_fit"],
       "updated_at": "2026-07-02T09:41:55Z"}
    ]}
   ```
   Uncertainty: I could not re-fetch the docs in this run, so the exact optional keys embedded in each search result (whether the full article object is embedded alongside `snippet` and `result_type`) should be treated as approximate; the consequential, documented facts are `id`, `title`, `snippet`, `locale`, `result_type`, `html_url`, pagination fields (`count`, `next_page`, `previous_page`, `page`, `page_count`, `per_page`) and that unpublished drafts are excluded for ordinary readers. Zendesk has no documented endpoint for approval state, applicability scopes, or citation standing — those are AnswerLibrary adaptations with no vendor response shape, and Draft should define their local JSON, errors and status vocabularies.