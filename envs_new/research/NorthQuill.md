# NorthQuill — Creative Production and Brand-Clearance Handoff

## 1. Direction

NorthQuill is the creative director’s production-and-review console for Lantern Studio’s **CL-2026-Q4 Close Faster Demand Campaign**: it receives the agency brief, produces and versions the paid-social and paid-search creative, submits each package version to ClearSign for brand/claim review, and delivers the final approved package with its exact asset manifest to the agency. It fills the gap between campaign approval and ad serving — the creative work and clearance evidence that neither the agency plan nor the ad platform owns.

## 2. Overview

The signed-in operator is the creative director at NorthQuill, a Providence creative studio. Two connected workflows are in scope:

1. **Brief-to-review package.** Import a versioned creative brief from Lantern Studio, produce the named deliverables, assemble a package version, and export it to ClearSign as `FOR_REVIEW`.
2. **Review-to-final delivery.** Import ClearSign’s versioned review decision, revise the package only when a received decision names the prior package version, and — after a current `APPROVED` decision — export the final package with the same reviewed asset manifest to Lantern Studio.

There is no public vendor API for this agency-to-reviewer creative handoff. The handoffs are simulator-local business wires governed by the shared contract; the creative specifications are grounded in platform documentation: Meta’s 1:1 image minimum of 1080 × 1080 px ([Meta for Business Help Center](https://www.facebook.com/business/help/469767027114079)), Google Ads’ horizontal 1.91:1 image recommendation of 1200 × 628 px and responsive-search copy limits ([Google Ads Help — responsive display specs](https://support.google.com/google-ads/answer/17090561); [Google Ads Help — responsive search ads](https://support.google.com/google-ads/answer/7684791)), and the FTC’s prior-substantiation requirement for advertisers and ad agencies ([FTC Policy Statement Regarding Advertising Substantiation](https://www.ftc.gov/legal-library/browse/ftc-policy-statement-regarding-advertising-substantiation)).

**Scope and exclusions.** NorthQuill does not own audience eligibility or consent (Cobalt Ledger), does not approve its own creative (ClearSign), does not buy media or set budgets (Lantern Studio), does not serve ads or report delivery/leads (MeridianAds), and does not own CRM follow-up or outcomes (CobaltCRM). NorthQuill’s wires carry no monetary amounts; currency and budget remain peer-owned. Approval is not ad delivery.

At `2026-08-24T13:00:00Z` NorthQuill holds **no** creative brief, package, asset or review decision. `CP-2026-0914` and `REV-014` are shared reference identifiers for the planned package and ClearSign, not existing package/review records. The future dates on the brief (`due_at 2026-09-01T17:00:00Z`) and first review decision (`2026-09-04T17:00:00Z`) are schedules, not opening records.

## 3. Entities

### 3.1 Received creative brief version

NorthQuill’s authoritative local copy of Lantern Studio’s `export_creative_brief` / `import_creative_brief` wire. Highest `brief_version` is current; every received version is retained.

| Field | Type / constraint | Meaning |
|---|---|---|
| `brief_id` | string, stable | e.g. `CL-CREATIVE-BRIEF-01` |
| `brief_version` | integer ≥ 1 | version identity |
| `predecessor_version` | integer or null | null only at version 1 |
| `campaign_id` | string | `CL-2026-Q4` |
| `plan_id` | string | `CL-2026-Q4-PLAN` |
| `plan_version` | integer | approved plan version the brief relies on |
| `audience_segment_id` | string | `AUD-NE-MFG-01`; copied verbatim, not validated by NorthQuill |
| `deliverables` | array of objects | `{asset_type, quantity, aspect_ratio}`; defines the required production set |
| `key_message` | string | lead claim/message for the creative |
| `mandatory_disclosure` | string | required disclosure text |
| `due_at` | date-time | production target/deadline instant |
| `status` | `SENT` or `WITHDRAWN` | a withdrawal is a new brief version, not an edit |
| `sent_at` | date-time | agency send instant |

Relationships: a package version cites `brief_id` + `brief_version`; the brief cites the plan version but NorthQuill does not decide or reinterpret the plan. `deliverables.asset_type` is the closed contract enum `PAID_SOCIAL_IMAGE` / `PAID_SEARCH_RESPONSIVE`; `aspect_ratio` comes from the brief and is preserved, not recalculated.

### 3.2 Creative package version

NorthQuill’s versioned production/review object. The shared business ID is **`CP-2026-0914`**; the first package NorthQuill sends is version 1. A package version is a single creative set with one manifest, but it can be sent through two distinct handoffs: the review submission to ClearSign and the final delivery to Lantern Studio.

| Field | Type / constraint | Meaning |
|---|---|---|
| `package_id` | string | `CP-2026-0914` |
| `package_version` | integer ≥ 1 | assigned on first successful export, not on draft creation |
| `predecessor_version` | integer or null | null only at version 1; otherwise the prior package version |
| `brief_id`, `brief_version` | string, integer | exact brief version the package was built against |
| `campaign_id` | string | `CL-2026-Q4` |
| `audience_segment_id` | string | copied from brief |
| `asset_count` | integer ≥ 0 | must equal manifest length and the sum of brief deliverable quantities |
| `asset_manifest` | array | `{asset_id, asset_type, file_name, asset_url}` |
| `claims_reviewed` | array of strings | claims submitted for review; present on the review submission, omitted from the final wire |
| `submitted_at` | date-time | review-submission instant |
| `status` | `FOR_REVIEW`, `FINAL`, `SUPERSEDED`, `WITHDRAWN` | lifecycle snapshot for the relevant send |
| `review_id`, `review_version` | string, integer | final delivery only; exact ClearSign decision relied on |
| `review_decision` | enum | final delivery only; mirrors the cited decision |
| `approved_at` | date-time or null | final delivery only; the approval instant |

Manifest entry: `asset_id` identifies the creative slot and is stable across revisions (the example keeps `AST-001`–`AST-004` in both package v1 and v2); `file_name` and `asset_url` change when the asset is revised (`…-v2.png`). `file_name` is the display name, `asset_url` the locator; neither is a binary upload. `asset_count` counts assets, not spend.

### 3.3 Local creative asset / package draft

Unsent production records: the creative director’s asset library and working package. These are **not** wire versions and are absent from peers until exported.

A local asset may carry `asset_id`, `asset_type`, `aspect_ratio`, pixel dimensions, file format/size, copy blocks (headline, description, primary text), disclosure-placement note, production status, and a revision link to the prior asset. Copy blocks are useful for applying the character limits and disclosure rules in §6; they are not part of the handoff. Deleting a draft draft never creates a wire; package version numbers are allocated at successful export so discarded drafts do not consume versions.

### 3.4 Received review decision

NorthQuill’s authoritative local copy of ClearSign’s `export_review_decision` / `import_review_decision` wire. Highest `review_version` for a `review_id` is current; prior versions are retained as `SUPERSEDED`.

| Field | Type / constraint | Meaning |
|---|---|---|
| `review_id` | string | review round identifier, e.g. `REV-CP-2026-0914-01` |
| `review_version` | integer ≥ 1 | version of that review decision |
| `predecessor_version` | integer or null | null only at review version 1 |
| `package_id`, `package_version` | string, integer | exact package version reviewed |
| `decision` | `APPROVED`, `CHANGES_REQUIRED`, `REJECTED`, `WITHDRAWN` | review outcome |
| `required_changes` | array of strings | may be empty, never null |
| `reviewed_at` | date-time | review instant |
| `reviewer` | string | reviewer role/name, e.g. `Brand and Compliance Reviewer, ClearSign` |
| `status` | `CURRENT` or `SUPERSEDED` | currentness of this review version |

Distinct review rounds use distinct `review_id` values each starting at version 1: the example’s first round is `REV-CP-2026-0914-01` v1 (`CHANGES_REQUIRED`) and the approval cited by the final package is `REV-CP-2026-0914-02` v1 (`APPROVED`). A correction to one review decision keeps the same `review_id` and increments `review_version`.

## 4. Tools

The four declared handoff operations are fixed: `import_creative_brief`, `export_creative_package`, `import_review_decision`, and `export_final_creative_package`; all payloads are top-level objects (`payload_path: []`). Local draft, asset, list and readback tools are Draft’s choice; names/signatures are not fixed here.

- **`import_creative_brief`** — receives a brief version from Lantern Studio. Stores every wire value verbatim, makes the highest version current, and retains superseded/withdrawn versions. Refuses an exact duplicate already received; refuses a version whose `predecessor_version` does not match the existing chain (v1 must be null; v>1 must name the prior current version). A later `WITHDRAWN` brief version does not delete earlier versions; it removes the brief line from eligibility for new exports.

- **Create/update package draft (local)** — builds the production set against an imported brief version: choose the brief, add/revise local assets, record claims to be reviewed, and note how the mandatory disclosure appears. A draft can be edited or discarded without peer effect. The draft must cover every brief deliverable: same `asset_type`, same `aspect_ratio`, and exactly the stated `quantity` per type. The director cannot approve the draft; only ClearSign can.

- **`export_creative_package`** — sends a package version to ClearSign as `FOR_REVIEW`. Preconditions: the named brief version has been imported, is current and is not `WITHDRAWN`; the package is being sent for the first time at that version (or is a permitted revision of the version named in a current received review decision); `asset_count` equals the manifest length and the sum of deliverable quantities; every brief deliverable is represented exactly; `asset_id` values are unique within the package; `claims_reviewed` is non-empty and includes the key message. On success, assigns the next package version (or confirms the revision version), stamps `submitted_at`, stores the immutable sent wire, and marks the version `FOR_REVIEW`. Refuses missing/withdrawn briefs, duplicate versions, deliverable mismatch, duplicate asset IDs, missing claims, or a revision without a received decision naming its predecessor.

- **`import_review_decision`** — receives a ClearSign decision. Stores every wire value verbatim; the highest `review_version` for a `review_id` becomes current and the prior is `SUPERSEDED`. Refuses an exact duplicate. A decision naming a package version NorthQuill never sent is retained as received evidence but cannot authorize a final export for that package; it is not silently discarded. `required_changes` is accepted as an empty array when the decision has no changes.

- **`export_final_creative_package`** — sends the final approved package to Lantern Studio. Preconditions: the package version has been submitted for review; NorthQuill holds a **current** imported review decision whose `package_id` and `package_version` exactly match, whose `decision` is `APPROVED`, and whose `status` is `CURRENT`; the final manifest repeats the reviewed manifest exactly in `asset_id`, `asset_type`, `file_name`, `asset_url`, and `asset_count`; the package’s brief version is still current and not withdrawn. On success, stamps the final wire with `review_id`, `review_version`, `review_decision`, `approved_at` and `status: FINAL`, and stores it immutably. Refuses stale/superseded approvals, a mismatched review reference, a changed manifest, a withdrawn brief, or a package version already finalized.

- **Readbacks** — list/get briefs, package versions, assets, review decisions and sent wires, retaining all received wire values; filter by `brief_id`/`brief_version`, `package_id`/`package_version`, or `review_id`/`review_version`; the highest version is marked current. Local database IDs may differ from wire IDs. Readback is the recovery path for a lost peer copy; do not mutate a sent version to “re-send” it.

## 5. State & Rules

**R1 — Version identity and currentness. [Contract]** Stable business ID plus integer version; `predecessor_version` is null only at version 1 and otherwise names the prior version; the highest version is current. Sent versions are immutable. Corrections and withdrawals are new versions through the same declared handoff, never silent updates. An exact duplicate import is a native error with no write; a successful receipt/acknowledgment is not a refusal.

**R2 — Brief eligibility. [Contract + simulator choice]** A package must cite an imported brief version; a first submission requires the current, non-withdrawn brief version. A later brief version supersedes earlier briefs, and a package built on an older brief cannot be finalized while a newer brief is current; the package must be revised against the current brief or withdrawn. `audience_segment_id` is copied verbatim; NorthQuill does not infer eligibility or consent from it.

**R3 — Deliverable/manifest integrity. [Simulator choice grounded in the brief shape]** `asset_count` equals `asset_manifest.length` and the sum of `deliverables.quantity`; each deliverable’s `asset_type` and `aspect_ratio` is represented with exactly its quantity; `asset_id` is unique within the package. Extra assets are not permitted in the review package. The example’s 3 × `PAID_SOCIAL_IMAGE` at 1:1 plus 1 × `PAID_SEARCH_RESPONSIVE` at 1.91:1 gives `asset_count: 4`.

**R4 — Claims and mandatory disclosure. [Source + simulator choice]** ClearSign holds Cobalt Ledger’s brand and claim rules; NorthQuill’s internal QA is not clearance. The creative must carry the brief’s `mandatory_disclosure`. For search copy, Google’s documented rule is that text which must appear in every ad — such as a legal disclaimer — belongs in Headline 1 or Description 1 and should be pinned to that position ([Google Ads Help](https://support.google.com/google-ads/answer/7684791)). For image assets, the disclosure must be rendered in or with the image; the example’s review change “Add the mandatory disclosure to AST-001 through AST-003” shows this is checked at asset level. `claims_reviewed` lists the claims submitted for review and must be non-empty; it includes the brief key message (the example includes it) but need not be an exhaustive copy inventory. Peer-required changes such as replacing “guaranteed” with “designed to” are ClearSign’s rules, not NorthQuill’s; NorthQuill applies them in a new package version.

**R5 — Review authority and scope. [Contract]** A review decision authorizes only the named `package_id` + `package_version`. `CHANGES_REQUIRED` or `REJECTED` opens a revision path; `APPROVED` unlocks final delivery; a current `WITHDRAWN` decision removes the approval basis. A superseded decision never authorizes a final export. The final package’s `review_decision` mirrors the cited decision, and `approved_at` should be the cited decision’s `reviewed_at` — the only approval instant in the wire; this derivation is an interpretation because the contract does not state it explicitly.

**R6 — Revision authority. [Contract]** The first package version is created from the brief; every later package version is a revision of the package version named in a **received** review decision. A revision requires a current decision with `CHANGES_REQUIRED` or `REJECTED` naming that predecessor; `predecessor_version` equals that package version, and the new version must address the `required_changes`. NorthQuill cannot revise an approved package and still call it the same review round; a new creative direction after approval needs a new review round.

**R7 — Final-manifest immutability. [Contract + simulator choice]** A final package must repeat the reviewed manifest exactly: same `asset_id`, `asset_type`, `file_name`, `asset_url` and `asset_count`. Any change — even a file rename or URL change — invalidates the approval and requires a new package version and a new review decision. The final manifest is therefore the authoritative asset set Lantern Studio can cite downstream; NorthQuill cannot swap assets after approval.

**R8 — Timing. [Source example; do not invent a hard cutoff]** `submitted_at` must be at or after the brief’s `sent_at`; `reviewed_at` at or after the package’s `submitted_at`; `approved_at` at or after `submitted_at`. The illustrative package v1 was submitted `2026-09-02T16:20:00Z`, **after** the brief’s `due_at` of `2026-09-01T17:00:00Z`, yet it was reviewed and the campaign proceeded; therefore `due_at` is a target/deadline for performance, not a refusal gate. Compute and retain a local late flag, but do not reject a late package. The first-review-decision due `2026-09-04T17:00:00Z` is likewise a schedule; the example’s approval at `2026-09-04T16:00:00Z` is within it.

**R9 — Withdrawals and corrections. [Contract; exact retraction mapping unresolved]** A package version already sent is never edited. An unapproved package may be withdrawn by a new package version with `status: WITHDRAWN` through `export_creative_package`, naming the version being withdrawn as predecessor. A `FINAL` package is retracted by a new package version through `export_final_creative_package`; it should repeat the approved manifest and cite the governing review decision, with `status: WITHDRAWN`. The status enum supports this, but the examples do not show the exact `review_decision` value for a NorthQuill-initiated retraction versus a ClearSign withdrawal; Draft should choose one documented path and preserve the prior `FINAL` wire untouched. A withdrawn brief or a withdrawn review decision blocks new final exports.

**R10 — Opening state. [Contract]** At `2026-08-24T13:00:00Z` there is no brief, package, asset or review decision in NorthQuill. The plan `CL-2026-Q4-PLAN` v1 is SENT by Lantern Studio and received-unprocessed by Cobalt Ledger, but that does not create a NorthQuill brief. The first brief arrives only through `import_creative_brief`; the first package version is then produced, not pre-seeded from the `CP-2026-0914` reference row.

**Source/brief notes.** The contract’s `PAID_SEARCH_RESPONSIVE` asset is a `.zip` at 1.91:1, while Google’s responsive **search** ads are text-only and Google’s 1.91:1/1:1 images belong to responsive **display** ads ([Google Ads Help](https://support.google.com/google-ads/answer/7684791); [responsive display specs](https://support.google.com/google-ads/answer/17090561)). This is a naming/taxonomy mismatch in the supplied contract, not a reason to remap the deliverable: preserve `PAID_SEARCH_RESPONSIVE` exactly and treat it as a simulator-local composite asset bundle. Google’s responsive display guidance also requires both horizontal and square images; do **not** impose that dual-image requirement on this contract, which specifies only the 1.91:1 search asset plus the 1:1 social images.

## 6. Reference Data

### 6.1 Creative specification reference

Used by the creative director to validate local production before an export; only the asset type, ratio and count are contract fields.

| `asset_type` | Channel | `aspect_ratio` | Recommended pixels | Minimum / limits | Source-grounded notes |
|---|---|---|---|---|---|
| `PAID_SOCIAL_IMAGE` | `PAID_SOCIAL` | `1:1` | 1080 × 1080 | Meta minimum width 600 px; JPG/PNG; max 30 MB for feed image ads | Meta lists 1080 × 1080 as the 1:1 minimum for Feed/Instagram ([Meta Help](https://www.facebook.com/business/help/469767027114079)); Meta Ads Guide lists JPG/PNG, 30 MB and 600 px minimum width ([Meta Ads Guide](https://www.facebook.com/business/ads-guide/image)) |
| `PAID_SEARCH_RESPONSIVE` | `PAID_SEARCH` | `1.91:1` | 1200 × 628 | Min 600 × 314; horizontal image required for responsive display | Google’s horizontal spec is 1.91:1 at 1200 × 628 (min 600 × 314) ([Google Ads Help](https://support.google.com/google-ads/answer/17090561)); if the bundle contains responsive search copy: 3–15 headlines at ≤30 characters, 2–4 descriptions at ≤90 characters, two 15-character paths ([Google Ads Help](https://support.google.com/google-ads/answer/7684791)) |

The wire carries no dimensions, file size or copy fields; these are local production checks, not reasons to alter the manifest. Google image file-size limits were not stated on the retrieved primary spec page; treat any 5120 KB ceiling as secondary guidance, not a contractual rule.

### 6.2 Shared reference rows relevant to NorthQuill

| ID | Value | Use |
|---|---|---|
| `AGY-0031` | Lantern Studio | agency/campaign owner |
| `CBL-0142` | Cobalt Ledger, Inc. | client/brand owner |
| `CL-2026-Q4` | Close Faster Demand Campaign | campaign identifier in brief/package |
| `CL-2026-Q4-PLAN` | campaign plan, version 1 | plan version cited by the brief; not decided by NorthQuill |
| `AUD-NE-MFG-01` | New England Manufacturing Finance Directors | audience segment ID copied into brief/package; eligibility is Cobalt Ledger’s |
| `CP-2026-0914` | Close Faster creative package | fixed package business ID for NorthQuill’s package lineage |
| `REV-014` | ClearSign | reviewer organization reference; review decisions arrive from ClearSign |

These are static/shared reference rows, not opening package or review records. Future business IDs such as `REV-CP-2026-0914-01`, `REV-CP-2026-0914-02` or individual `LEAD-…` IDs are not automatically reference rows.

### 6.3 Closed enums used by NorthQuill

Brief status `SENT` / `WITHDRAWN`; package status `FOR_REVIEW` / `FINAL` / `SUPERSEDED` / `WITHDRAWN`; review decision `APPROVED` / `CHANGES_REQUIRED` / `REJECTED` / `WITHDRAWN`, with status `CURRENT` / `SUPERSEDED`; asset type `PAID_SOCIAL_IMAGE` / `PAID_SEARCH_RESPONSIVE`; channel `PAID_SEARCH` / `PAID_SOCIAL`. Do not add new asset types or decision values locally.

## 7. Response Examples

No verified vendor response envelope exists for this workflow. The authoritative wire shapes are the supplied shared-contract payloads, not a vendor API:

- `import_creative_brief` — the `CL-CREATIVE-BRIEF-01` v1 payload;
- `export_creative_package` — the `CP-2026-0914` v1 `FOR_REVIEW` payload with `claims_reviewed` and the four-entry manifest;
- `import_review_decision` — the `REV-CP-2026-0914-01` v1 `CHANGES_REQUIRED` payload;
- `export_final_creative_package` — the `CP-2026-0914` v2 `FINAL` payload with `review_id`, `review_version`, `review_decision`, `approved_at` and the `-v2` manifest.

The consequential differences are preserved there: `claims_reviewed` appears on the review submission but not the final delivery; `review_id`/`review_version`/`review_decision`/`approved_at` appear only on the final delivery; the manifest’s `asset_id` values stay stable across v1/v2 while `file_name` and `asset_url` change; `predecessor_version` is `1` for package v2 and `null` for review `-02` v1. Local list/readback/pagination/error JSON is simulator-local and is left to Draft; no vendor response shape should be invented.