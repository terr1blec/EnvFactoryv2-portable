1. **Direction**
DesignLibrary is the design studio's asset-and-export desk: the designer catalogues client projects, keeps versioned editable assets, locates the right asset for a client project, requests a PDF/PNG export of one named revision and checks the export result, leaving behind the asset revision + completed export reference + format + file checksum that ProposalDesk cites. It fills the "where does the cited draft asset and its export come from" gap in the DesignStudio chain (InquiryDesk → **DesignLibrary** → ProposalDesk → SignoffDesk → StudioFloor → InvoiceDesk).

2. **Overview**
Operator: a designer at Northlight Studio, Providence, Rhode Island, on Monday 20 July 2026 (America/New_York, EDT, UTC−4; studio hours 09:00–17:30; opening instant 2026-07-20T14:00:00Z = 10:00 local). One connected workflow: *catalogue/find the client project's editable asset → save or inspect its current revision → request an export in the proposal's format → record/check the renderer result → hand the completed export reference, asset revision number, format and SHA-256 checksum downstream.* A second, narrower workflow is the correction path: supersede a wrong or stale export (mistyped revision, wrong format, bad file, or a newer asset revision) and request a replacement, while the superseded/failed exports stay readable.

**Source basis and limitation.** No web access this run, so all source detail comes from my knowledge of two public specifications, used *separately* and never blended into one vendor contract:
- **Figma REST API** (figma.com/developers/api; unversioned REST surface, "Get file versions", "Get file" with `version`, "Render images", "Get file nodes") — grounds *asset revision* semantics: opaque version ids, immutable historical versions, server-side render of a chosen version, temporary image URLs, `format` enum `jpg|png|svg|pdf`, `scale` 0.01–4 default 1, response `{"err": …, "images": {nodeId: url|null}}`.
- **Canva Connect API v1** (canva.dev/docs/connect; "Create design export job", "Get design export job", "List designs") — grounds *export job* semantics: asynchronous job with `status` `in_progress|success|failed`, `urls` on success, `error {code, message}` on failure, and cursor-paginated design search.

DesignLibrary itself is a **simulator-local composition**, not any vendor's endpoint set: Figma-grounded revisions + Canva-grounded export jobs + studio policy. Exact Canva job envelope key names and its public error-code list were not re-verified this run and are marked uncertain below.

**Scope / exclusions.** In scope: client projects, assets, asset revisions, export requests and their lifecycle, export history readback. Out of scope (owned by peers, and never needed here): proposals and fee lines, signature envelopes, production scheduling, invoices, inquiry qualification, payments. DesignLibrary does not authenticate clients, does not run a renderer in real time, and has **no draft concept** — an export request is a real request the moment it is made.

3. **Entities**

- **ClientProject** (studio-local catalogue record; the designer's own filing unit, not an InquiryDesk record)
  - `project_reference` — studio-assigned identifier (e.g. `PRJ-1042`); stable, quoted by assets.
  - `client_business_name`, `contact_name` — display copies; DesignLibrary owns them here and never asserts anything about the inquiry.
  - `project_type` — from the closed studio catalogue (see Reference Data); not a Figma/Canva concept.
  - `status` — `active | archived`.
  - `created_at` — ISO-8601 instant with `-04:00` offset.
  - Relationship: one project → many assets. Opening fixture: exactly one project for the local business named in the inquiry (the brief does not name that business; Draft picks the name), no exports anywhere.

- **Asset** (the "editable asset" a designer locates; analogous to one Figma *file* — Figma REST API identifies files by an alphanumeric file key and exposes their version history)
  - `asset_reference` — studio-assigned identifier (e.g. `AST-2211`).
  - `project_reference` — owning ClientProject (one project per asset; assets are not shared across projects).
  - `name` / `title`, `asset_type` (closed catalogue).
  - `current_revision_number` — integer, the newest saved revision.
  - `status` — `editable | archived`.
  - `created_at`, `updated_at`.
  - Relationship: one asset → many **AssetRevisions** → many **ExportRequests**.

- **AssetRevision** (immutable snapshot; grounds: Figma file versions are immutable, addressable by id, with `created_at`, `label`, `description`, `user`, and can be rendered later)
  - `revision_number` — sequential integer per asset starting at 1. **Adaptation:** Figma version ids are opaque strings and are *not* sequential; the studio's numbering is local, and it is deliberately a different numbering scheme from proposal revisions (shared fact).
  - `asset_reference`, `created_at`, `created_by` (designer name), `change_note` (the studio analogue of Figma's version `label`/`description`).
  - `status` — `current | superseded`; derived, never edited: exactly one revision of an editable asset is `current`.
  - Optional local `source_checksum` (SHA-256 of the editable source snapshot) may be stored as content identity; not required by the workflow and not part of the downstream handoff.

- **ExportRequest** (studio record wrapping a Canva-style asynchronous export job)
  - `export_reference` — studio-assigned (e.g. `EXP-0007`); this is the job id the operator quotes.
  - `asset_reference`, `asset_revision_number` — the exact revision rendered (mandatory; never "whatever is current").
  - `format` — `pdf | png` (studio closed catalogue; the shared facts limit delivery to PDF or PNG even though Figma offers `jpg|png|svg|pdf` and Canva offers `pdf|jpg|png|pptx|gif|mp4`).
  - `scale` — optional, PNG only, default 1 (Figma documents 0.01–4; the studio's accepted band is 0.5–4 — local choice).
  - `status` — `pending | completed | failed | superseded`.
  - `requested_at`, `requested_by`, `completed_at` (null while pending/failed).
  - On completion: `file_name`, `file_size_bytes` (>0), `file_checksum` (SHA-256 hex, 64 chars), `download_url` (temporary, Canva/Figma-style expiring URL).
  - On failure: `error` `{code, message}` — `code` from the studio catalogue; Canva documents an `error {code, message}` object but no authoritative public enum I can cite, so the code list is **local**.
  - Supersession links: `superseded_by` (export reference) and `supersede_reason`.

4. **Tools** (names, signatures and envelopes are Draft's; the capabilities and their preconditions/effects are the contract)

Discovery / readback
- **get_reference_data** — return the closed catalogues: export formats, asset types, export statuses, export error codes, plus studio constants (studio timezone/hours, opening instant). Needed to validate a format or asset type before a write.
- **list_client_projects** — filter by client name fragment and `status`; returns projects with asset counts. Purpose: locate the client project without knowing its reference.
- **get_client_project** — one project with its asset list (reference, name, type, current revision number, latest export status). Purpose: confirm the project before creating an asset.
- **search_assets** — free-text query across asset name, client business name and project type, plus `asset_type`/`status` filters; returns matches with current revision number and whether a citable completed export exists. Analogous to Canva "List designs" `query` + `continuation` cursor search; pagination shape is Draft's.
- **get_asset** — asset header, current revision, revision count, and the latest export per format. Purpose: the designer's "is this the editable asset for that client project, and is there already a usable export?" check.
- **list_asset_revisions** — all revisions newest first with number, `created_at`, `created_by`, `change_note`, `status`.
- **get_asset_revision** — one revision by number: the readback of the pair the proposal will cite (revision number, status, whether its exports are still citable).
- **get_export** — one export by reference: status, revision number, format, scale, timestamps, `download_url`/`file_checksum`/`file_size_bytes` when completed, `error` when failed, supersession links. This is the "check the export result" operation (Canva `GET /v1/exports/{exportId}`).
- **list_asset_exports** — all exports for an asset (optionally one revision), newest first, **including** `failed` and `superseded` ones with reasons. Canva exposes export-job listing for a design; the exact envelope is Draft's.

Writes
- **create_client_project** — inputs `client_business_name`, `contact_name`, `project_type`. Effect: project `active` with a new `project_reference`. Refusals: blank business name; `project_type` outside the catalogue; a second `active` project with the same business name and type.
- **create_asset** — inputs `project_reference`, `name`, `asset_type`, `change_note`. Effect: asset `editable` with **revision 1** created in the same operation (an asset never exists without a current revision). Refusals: unknown or archived project; type outside catalogue; blank name.
- **save_asset_revision** — inputs `asset_reference`, `change_note`. Effect: appends revision N+1 with a fresh `created_at`, marks revision N `superseded`, updates `current_revision_number`, and **cascades**: every `pending` or `completed` export of revisions ≤ N becomes `superseded` with reason "asset revised". Refusals: archived asset; blank change note. (Figma analogue: a new version is added to the file's version history; earlier versions remain retrievable.)
- **archive_asset** — sets `status` `archived`. Effect: new revisions and new export requests refused; all revisions and exports remain readable. **restore_asset** returns it to `editable`. (Both are lifecycle writes; drop one if the surface is tight.)
- **request_asset_export** — inputs `asset_reference`, `asset_revision_number` (required), `format`, optional `scale`. Effect: a new export in `pending` with `requested_at` = now, `requested_by` = operator. Refusals: unknown asset/revision; revision not the asset's `current` revision; archived asset; format outside `{pdf,png}`; `scale` supplied for `pdf` or outside 0.5–4. Source analogy: Figma renders a named file version on request; Canva creates an asynchronous export job returning `in_progress`.
- **record_export_result** — the simulator's stand-in for the renderer callback/webhook (peer environments use the same pattern, e.g. `record_payment_result`). Inputs `export_reference` plus either completion facts (`file_name`, `file_size_bytes`, `file_checksum`, `download_url`, `completed_at`) or failure facts (`error_code` from the catalogue, `error_message`). Effect: `pending → completed` or `pending → failed`. Refusals: export not `pending`; `completed_at` earlier than `requested_at`; malformed checksum; non-positive size; missing URL on completion; checksum/URL supplied on failure.
- **supersede_export** — inputs `export_reference`, `reason`. Effect: `pending|completed|failed → superseded`, link recorded; used for a mistyped revision, wrong format, known-bad file, or a failure recorded against the wrong reference. Refusals: already `superseded`. A replacement is always a **new** export request.
- **verify_export_checksum** — inputs `export_reference`, `checksum`. Effect: compares against the recorded `file_checksum`, returns match/mismatch (peer pattern: `verify_source_checksum`, `verify_result_checksum`). Refusals: export not `completed`. This is the "check the export result" integrity read.

5. **State & Rules**

*Revision lifecycle.* Revisions are append-only; `revision_number` is assigned sequentially per asset and never reused or reordered. Saving N+1 is the only way to supersede N; nothing edits a revision in place. An archived asset keeps its full revision history.

*Export lifecycle.* `pending → completed` or `pending → failed` (via `record_export_result`); any of `pending|completed|failed → superseded` (explicit `supersede_export`, or the cascade when a newer asset revision is saved). `superseded` is terminal. `failed` is terminal **for that export reference** — a retry is always a new `export_reference`, and the failed one stays inspectable.

*Citation eligibility (the DesignLibrary → ProposalDesk handoff).* An export may be carried into a proposal only when all hold: `status = completed`; its `asset_revision_number` equals the asset's `current_revision_number` at the time of citation; `format ∈ {pdf, png}`; and `file_checksum`, `file_size_bytes` and `completed_at` are present. Pending, failed and superseded exports expose no citable checksum. DesignLibrary owns these values; ProposalDesk copies them and owes nothing back — no peer obligation is created by a completed export.

*Input constraints.* `format` and `asset_type` are closed catalogues; `scale` is PNG-only with default 1 and studio band 0.5–4 (Figma's documented 0.01–4 is wider — the studio narrows it). `asset_revision_number` is mandatory on every export request: defaulting to "current" is prohibited precisely because a newer revision silently invalidates the citation.

*Temporal rules.* All instants are ISO-8601 with `-04:00` (America/New_York, EDT) on 20 July 2026; the opening instant is 10:00 local. `completed_at ≥ requested_at`; a completion stamped before its request is refused, not silently accepted. Export URLs are temporary (Figma and Canva both return expiring download URLs); the exact TTL is **unknown/unverified here** and must not be made consequential — the durable facts are the checksum, size and completion time.

*Correction coverage.* (a) Wrong revision or format requested → `supersede_export` that export, request again. (b) Renderer returned a wrong or corrupted file → `supersede_export`, request again; the original export is never deleted or overwritten. (c) Failure recorded in error against the wrong reference → supersede it and re-request. (d) Asset changed after a good export → the cascade supersedes the old export; a new export of the new current revision is required before the proposal can cite anything. (e) Mistyped client/project on a new asset → archive the misfiled asset and create a correct one in the right project; assets are not re-parented. There is no in-place edit of a completed or failed export.

*Exclusions and unknowns.* No drafts (export requests are immediate, so "unsent draft" correction does not apply here); no node/page-level export selection (the studio exports the whole revision — an adaptation, since Figma's render endpoint requires node `ids`); no real rendering, so `record_export_result` must record an observed outcome, not an invented one. Canva's public export error-code enum and job-envelope key names are unverified; the studio code list is local.

6. **Reference Data**

- **Export formats** (studio closed set, fixed by the shared fact "design exports are delivered as PDF or PNG"): `pdf` — print-ready document, the default cited in proposals; `png` — raster image at the requested scale. Needed by `request_asset_export` validation and by the proposal citation.
- **Asset types** (studio-local catalogue, not a Figma/Canva concept): `logo_lockup`, `brand_guidelines`, `packaging`, `web_banner`, `social_kit`, `print_flyer`. Needed to file and search assets.
- **Export statuses**: `pending`, `completed`, `failed`, `superseded` (first three map to Canva `in_progress|success|failed`; `superseded` is studio-local and required by the correction workflow).
- **Export error codes** (local; Canva supplies `error.code` but no citable public enum): `render_timeout`, `unsupported_content`, `render_engine_error`, `output_too_large`, `source_unavailable`.
- **Prerequisite data**: one `active` ClientProject for the inquiry's local business (name chosen by Draft — the brief does not name it) and one `editable` asset on it at revision 1 with a change note, plus zero export requests and zero superseded exports. These are the designer's starting materials; nothing else from another environment is required, and no export, proposal, envelope, schedule or invoice exists at the opening instant.
- **Peer-owned records** (arrive only through the operator quoting them, never seeded as eligibility facts): proposal revision numbers and fee totals belong to ProposalDesk and are never stored or derived here.

7. **Response Examples**

Documented source shapes, reproduced from the specifications named above (no web re-verification this run):

Figma — Render images (`GET /v1/images/:file_key?ids=1:2&format=png&scale=2&version=<version_id>`), documented shape; note `err` is null on success, per-node values are `null` when a node fails to render, and URLs are temporary:
```json
{ "err": null, "images": { "1:2": "https://figma-alpha-api.s3.us-west-2.amazonaws.com/images/…" } }
```
Error form: `{ "status": 400, "err": "Invalid format" }`.

Figma — Get file versions (`GET /v1/files/:file_key/versions`), documented shape; version `id` is an opaque string, not a sequence (hence the studio's separate sequential `revision_number`); whether this endpoint paginates is not relied on here:
```json
{ "versions": [ { "id": "1234567890", "created_at": "2026-07-20T14:05:00Z",
  "label": "v2 — logo lockup", "description": "Tightened spacing",
  "user": { "id": "…", "handle": "designer", "img_url": "…" } } ] }
```

Canva Connect — Create/Get design export job (`POST /v1/exports`, `GET /v1/exports/{exportId}`), shape from memory of the v1 docs, **moderate confidence**: the job is wrapped and status moves `in_progress → success|failed`; on success a `urls` array, on failure an `error` object:
```json
{ "job": { "id": "…", "status": "in_progress" } }
{ "job": { "id": "…", "status": "success", "urls": [ { "url": "https://export-download.canva.com/…" } ] } }
{ "job": { "id": "…", "status": "failed", "error": { "code": "…", "message": "…" } } }
```

Local DesignLibrary record/list/pagination/error envelopes, and the exact key names of the export job, are **left to Draft** — the consequential fields are fixed in Entities and State & Rules: `export_reference`, `asset_revision_number`, `format`, `status ∈ {pending, completed, failed, superseded}`, `requested_at`, `completed_at`, `file_checksum` (SHA-256), `file_size_bytes`, `download_url`, `error {code, message}`, `superseded_by`, `supersede_reason`. No shared wire contract was supplied for this member, so no payload is copied or replaced.